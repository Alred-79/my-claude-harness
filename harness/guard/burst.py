#!/usr/bin/env python3
"""Stop background work from using up the 5-hour window before the user notices.

1. BURST points of the window used within SPAN (BURST_FABLE if Fable is in use): no new subagents, workflows, headless
   runs or queued jobs, and the headless runs already going are paused. A subagent inside a chat cannot be frozen, so it
   is asked to finish its step and report.
2. With AT_ONCE subagents and headless runs going, across all chats, the next one is refused until the user agrees.
3. A subagent or headless run going for longer than LONG is reported once. It is not stopped.
4. /heavy, typed by the user, lifts 1 and 2 until the window resets and resumes what was paused. guard.py's reserve stays.
   /override, typed by the user, lifts 1 and guard.py's reserve for that long, but not 2 (lifted(), guard.override).

guard.py calls gate() on tool calls. route.py applies 1 and 2 to Agent calls (it records them, so it alone can count
them) and passes the user's prompts to typed(). `cq tick` calls watch(), since a headless run started without the user's
settings has no hooks and can only be seen from outside.
A headless run is a `claude -p` process. Interactive chats and the usage probe are never touched.
"""
import collections, contextlib, datetime, glob, json, os, re, shutil, signal, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usage

BURST, BURST_FABLE = 30, 40   # percentage points of the 5-hour window
SPAN = 1800                   # seconds
AT_ONCE = 36
LONG = 5400                   # seconds
WINDOW = 5 * 3600
CHECK_EVERY = 30              # seconds between checks made from hooks
READING = 300                 # seconds a reading may be old for the usage line of a wrap-up
LOCK_WAIT = 5                 # seconds an Agent call or /heavy waits for a check that is running
FLOOR = 10e9                  # bytes free on the disk under which nothing new starts (wipe.md R16)
# Flags that can stand before -p without making the command line ambiguous: these take one word, the others none.
ONE_WORD = {'--model', '--effort', '--output-format', '--input-format', '--permission-mode', '--max-turns', '--session-id',
            '--fallback-model', '--max-budget-usd', '--setting-sources'}
NO_WORD = {'-c', '--continue', '--verbose', '--dangerously-skip-permissions', '--allow-dangerously-skip-permissions', '--bare',
           '--fork-session', '--strict-mcp-config', '--no-session-persistence', '--include-partial-messages',
           '--include-hook-events', '--replay-user-messages', '--disable-slash-commands', '--ide', '--chrome', '--no-chrome'}
ASK = ('Tell the user in a line or two what is using it, what you still want to run and roughly what share of the 5-hour '
       'window that needs. Only they can lift this, by typing /heavy. Do not work around it.')


def state_file(name):
    return os.path.join(usage.STATE, name)


number = usage.number


def is_run(value, pid=(int, str)):
    return isinstance(value, dict) and isinstance(value.get('pid'), pid) and number(value.get('start'))


# The entries that may stand in a file that holds a list. Others are dropped, and a file that is no list counts as missing.
ENTRIES = {'paused.json': lambda e: is_run(e, int), 'unsent.json': lambda e: isinstance(e, str)}


def read(name, default=None):
    try:
        with open(state_file(name)) as f:
            value = json.load(f)
    except (OSError, ValueError):
        return default
    if name in ENTRIES:
        return [e for e in value if ENTRIES[name](e)] if isinstance(value, list) else default
    return value


def write(name, value):
    tmp = state_file(f'{name}.{os.getpid()}')
    with open(tmp, 'w') as f:
        json.dump(value, f)
    os.replace(tmp, state_file(name))


def remove(name):
    try:
        os.remove(state_file(name))
    except OSError:
        pass


@contextlib.contextmanager
def locked(wait=0):
    """The lock on the marks, the paused runs and the notices. Yields whether it came free within `wait` seconds."""
    os.makedirs(usage.STATE, exist_ok=True)
    with open(state_file('watch.lock'), 'w') as lock:
        mine, until = False, time.monotonic() + wait
        while not mine:
            try:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                mine = True
            except ImportError:  # no lock on Windows
                mine = True
            except OSError:
                if time.monotonic() >= until:
                    break
                time.sleep(.05)
        yield mine


def window_end(data):
    """When the window resets. Until the first reading of a new window, the time on file is that of the last one."""
    end = ((data or {}).get('session') or {}).get('resets_at') or 0
    return end if end > time.time() else time.time() + WINDOW


def in_force(name):
    """The mark if its window has not reset yet, else None. Without a sound end it counts as missing. Odd words in it do not
    lift it."""
    mark = read(name)
    if not isinstance(mark, dict) or not number(mark.get('until')) or time.time() >= mark['until']:
        return None
    return {**mark, 'up': mark['up'] if number(mark.get('up')) else BURST, 'who': mark['who'] if isinstance(mark.get('who'), str) else ''}


def lifted(state=None):
    """When the user's /override ends, or None if it is not on. guard.override writes {'at', 'until'} to reserve-off. A
    newer reading of the 5-hour reset ends it with the window it was typed in. A file made or touched by hand (touch
    state/reserve-off in a terminal) counts for 5 hours from then."""
    path = os.path.join(state or usage.STATE, 'reserve-off')
    try:
        touched = os.path.getmtime(path)
    except OSError:
        return None
    try:
        with open(path) as f:
            told = json.load(f)
        at, until = told['at'], told['until']
        by_hand = not (number(at) and number(until)) or touched > at + 5
    except (OSError, ValueError, KeyError, TypeError):
        by_hand = True
    if by_hand:
        until = touched + WINDOW
    else:
        data = usage.cached()
        session = data.get('session') if isinstance(data, dict) else None
        end = session.get('resets_at') if isinstance(session, dict) else None
        if number(end) and end > at:
            if end > at + WINDOW + 900:
                return None   # a later window has begun
            until = min(until, end)
    return until if time.time() < until else None


def tripped():
    return None if in_force('heavy.json') or lifted() else in_force('burst.json')


# --- what is running

def seconds(etime):
    days, _, rest = etime.rpartition('-')
    total = 0
    for part in rest.split(':'):
        total = total * 60 + int(part)
    return total + int(days or 0) * 86400


def claude_args(command):
    """The words after `claude`, or None for another program."""
    words = command.split()
    if words and os.path.basename(words[0]) in ('node', 'bun'):
        words = words[1:]
    return words[1:] if words and os.path.basename(words[0]) == 'claude' else None


def is_headless(command):
    """Whether this is surely a `claude -p` run. The process list has lost the quotes, so a -p behind a prompt or an
    unknown flag may be part of a text. Such a line counts as an interactive chat, which must never be paused."""
    words = iter(claude_args(command) or [])
    for word in words:
        if word in ('-p', '--print'):
            return next(words, '') != '/usage'
        if word in ONE_WORD:
            next(words, '')
        elif word not in NO_WORD and not ('=' in word and word.partition('=')[0] in ONE_WORD):
            return False
    return False


def processes():
    """Every process: its pid and start time (the pair survives a reused pid), and its command line."""
    fake = os.environ.get('CLAUDE_GUARD_PS')   # tests: a file in place of the real process list
    if fake:
        with open(fake) as f:
            out = f.read()
    else:
        out = subprocess.run(['ps', '-axo', 'pid=,etime=,command='], capture_output=True, text=True, timeout=5).stdout
    rows = [line.split(None, 2) for line in out.splitlines()]
    return [({'pid': int(r[0]), 'start': time.time() - seconds(r[1])}, r[2]) for r in rows if len(r) == 3]


def headless():
    """The `claude -p` processes."""
    return [run for run, command in processes() if is_headless(command)]


def chain(table, pid):
    """Commands from process `pid` up, read from lines of pid, parent pid and command."""
    rows = {int(r[0]): (int(r[1]), r[2]) for r in (line.split(None, 2) for line in table.splitlines()) if len(r) == 3}
    found = []
    while pid in rows:
        pid, command = rows.pop(pid)
        found.append(command)
    return found


def ancestors():
    """Commands of the processes above this hook, nearest first."""
    if os.environ.get('CLAUDE_GUARD_PS'):   # tests do not look at real processes
        return []
    return chain(subprocess.run(['ps', '-axo', 'pid=,ppid=,command='], capture_output=True, text=True, timeout=5).stdout,
                 os.getppid())


def marked_unattended():
    """Whether the environment alone says a program started this run. No `ps`."""
    return bool(os.environ.get('CLAUDE_UNATTENDED')) or str(os.environ.get('CLAUDE_CODE_ENTRYPOINT', '')).startswith('sdk-')


def unattended():
    """Whether this hook serves a run that a program started. Its environment may come from the chat it was started in,
    so the nearest `claude` above the hook is looked at too."""
    if marked_unattended():
        return True
    try:
        return is_headless(next((c for c in ancestors() if claude_args(c) is not None), ''))
    except (OSError, subprocess.SubprocessError):
        return False


def same(a, b):
    return a['pid'] == b['pid'] and abs(a['start'] - b['start']) < 5


def subagents(within=None):
    """Running subagents of every chat, from the router's spawn logs (route.active). With `within` seconds, every started one not yet
    stopped and no older than that, which may be past the age at which it still counts as running. One that was interrupted
    or ended on a usage limit, and what stopped with it (route.live), count in neither. A log that makes no sense counts none, and the others still count."""
    import route
    now, found = time.time(), []
    for path in glob.glob(state_file('spawns-*.json')):
        with contextlib.suppress(OSError, AttributeError, KeyError, TypeError):
            if now - os.path.getmtime(path) < (within or route.IDLE_LOG):
                spawns = route.sound((read(os.path.basename(path)) or {}).get('spawns', []))
                sid = os.path.basename(path)[len('spawns-'):-len('.json')]
                found += [{**s, 'sid': sid} for s in route.live(spawns)
                          if (route.active(s, spawns, now) if within is None else
                              s.get('child') and not s.get('stopped') and now - s['t'] < within)]
    return found


# --- how fast the window is going

def rise(data):
    """Percentage points used in the last SPAN seconds of this window."""
    session = (data or {}).get('session') or {}
    now, end, pct = time.time(), session.get('resets_at'), usage.percent(data, 'session')
    if not end:
        return 0   # readings without a reset time may be from different windows
    seen = [s['pct'] for s in usage.history() if now - s['at'] <= SPAN and abs(s['end'] - end) < 900]
    if end - WINDOW >= now - SPAN:
        seen.append(0)   # the window itself is younger than SPAN
    return pct - min(seen + [pct])


def reading(data=None):
    """(data, when read, 5-hour window, weekly window) from the cached reading, or None when it is missing or old. A window
    is (percent, reset time or None), or None when it is unknown or reset since the reading."""
    data = usage.cached() if data is None else data
    now = time.time()
    at = data.get('at') if isinstance(data, dict) else None
    if not isinstance(at, (int, float)) or now - at > READING:
        return None

    def window(key):
        w = data.get(key)
        if not isinstance(w, dict) or not isinstance(w.get('pct'), (int, float)):
            return None
        end = w.get('resets_at') if isinstance(w.get('resets_at'), (int, float)) else None
        return None if end and end <= now else (w['pct'], end)

    return data, at, window('session'), window('week')


def usage_line(data=None):
    """The line for a wrap-up's State now, from the cached reading and the history (no probe), or ''. Whole percentages,
    local 24-hour times. Speed and projection need an earlier reading of this window 20 to 40 minutes back."""
    found = reading(data)
    if not found:
        return ''
    data, at, five, week = found

    def clock(epoch):
        return time.strftime('%H:%M', time.localtime(epoch))

    parts = []
    if five:
        pct, end = five
        text = f'{pct:.0f}% of 5 hours'
        if end:
            try:
                near = [s for s in usage.history() if 1200 <= at - s['at'] <= 2400 and abs(s['end'] - end) < 900]
                base = min(near, key=lambda s: abs(at - s['at'] - 1800), default=None)
                base = base and base['pct'] <= pct and base   # a percentage that went down is no speed
            except (TypeError, KeyError):
                base = None
            if base:
                speed = (pct - base['pct']) / (at - base['at'])   # points a second
                text += f', +{pct - base["pct"]:.0f} in {(at - base["at"]) / 60:.0f} min'
                projected = pct + speed * (end - at)
                if pct < 90 and projected >= 90:
                    text += f', 90% at about {clock(at + (90 - pct) / speed)}'
                elif pct < 90:
                    text += f', about {projected:.0f}% by the {clock(end)} reset'
            if not base or pct >= 90:
                text += f', resets {clock(end)}'
        parts.append(text)
    if week:
        parts.append(f'week {week[0]:.0f}%')
    if parts and lifted():
        parts.append('override on')
    return f'Usage: {"; ".join(parts)}.' if parts else ''


def recent_spend():
    """Share of the last SPAN seconds' spend by folder, and whether Fable was used."""
    import agentview   # holds the price table; imported here because it imports this module
    since, cost, fable = time.time() - SPAN, collections.Counter(), False
    root = os.path.join(os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude'), 'projects')
    seen = {}
    for path in glob.glob(os.path.join(root, '**', '*.jsonl'), recursive=True):
        try:
            if os.path.getmtime(path) < since:
                continue
            with open(path, 'rb') as f:
                f.seek(max(0, os.path.getsize(path) - 3_000_000))
                lines = f.read().decode(errors='ignore').splitlines()
        except OSError:
            continue
        for line in lines:
            if '"usage"' not in line or '"assistant"' not in line:
                continue
            try:
                entry = json.loads(line)
                at = datetime.datetime.fromisoformat(entry['timestamp'].replace('Z', '+00:00')).timestamp()
                message = entry['message']
                model, used = str(message['model']), agentview.counts(message['usage'])
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if at < since:
                continue
            fable = fable or 'fable' in model
            seen[message.get('id')] = os.path.basename(entry.get('cwd') or '') or 'unknown', agentview.weight(model, *used)
    for folder, spent in seen.values():
        cost[folder] += spent
    total = sum(cost.values()) or 1
    return ', '.join(f'{name} {100 * spent / total:.0f}%' for name, spent in cost.most_common(3)
                     if spent / total >= .05), fable


# --- acting on it

def signal_run(run, sig):
    try:
        os.kill(run['pid'], sig)
        return True
    except OSError:
        return False


def pause(runs):
    paused = read('paused.json', [])
    stopped = [r for r in runs if signal_run(r, signal.SIGSTOP)]   # every check, so one resumed by hand stops again
    new = [r for r in stopped if not any(same(r, p) for p in paused)]
    if new:
        write('paused.json', paused + new)


def resume():
    paused = read('paused.json', [])
    if paused:
        now = [run for run, _ in processes()]
        for run in paused:
            if any(same(run, r) for r in now):
                signal_run(run, signal.SIGCONT)
        remove('paused.json')


def notify(text):
    if not os.environ.get('CLAUDE_GUARD_STATE') and shutil.which('osascript'):
        subprocess.run(['osascript', '-e', f'display notification {json.dumps(text)} with title "Claude usage"'],
                       capture_output=True, timeout=5)


def last_watch():
    """(when the last check ran, the long runs it has reported). What has the wrong shape counts as missing."""
    last = read('watch.json')
    at, told = (last.get('at'), last.get('long')) if isinstance(last, dict) else (0, [])
    return at if number(at) else 0, [r for r in told if is_run(r)] if isinstance(told, list) else []


def due():
    return time.time() - last_watch()[0] > CHECK_EVERY


def watch(probe=False, wait=0, if_due=False):
    """Check usage and what is running, pause or resume, and return what the user should hear. That is also kept in
    unsent.json for a main chat to pass on, since most checks run where the user sees nothing."""
    if probe and (headless() or read('paused.json')):
        usage.refresh()   # before the lock, as it can take a while
    with locked(wait) as mine:
        if not mine or (if_due and not due()):
            return []
        runs, notices = headless(), []
        data = usage.cached()
        up = rise(data)
        if not in_force('heavy.json') and not lifted() and not in_force('burst.json') and up >= BURST:
            who, fable = recent_spend()
            if up >= (BURST_FABLE if fable else BURST):
                write('burst.json', {'until': window_end(data), 'up': up, 'who': who})
                notices.append(f'{up:.0f}% of the 5-hour window went in 30 minutes'
                               f'{f" (by folder: {who})" if who else ""}. New background work is blocked and test '
                               'runs are paused. Type /heavy to carry on.')
        if tripped():
            pause(runs)
        else:
            resume()
        warned = last_watch()[1]
        jobs = [(r, 'A background run') for r in runs]
        import route
        jobs += [({'pid': s['child'], 'start': s['t']}, f'Subagent {s.get("type") or "of unknown type"}') for s in subagents(route.KEEP)]
        for job, what in jobs:
            age = time.time() - job['start']
            if age >= LONG and not any(same(job, w) for w in warned):
                warned.append(job)
                notices.append(f'{what} has been going for {age / 60:.0f} minutes. The 5-hour window is at '
                               f'{usage.percent(data, "session"):.0f}%, up {up:.0f} points in the last 30 minutes. '
                               'It was not stopped.')
        if notices:
            at = time.strftime('%H:%M')
            write('unsent.json', (read('unsent.json', []) + [f'At {at}: {text}' for text in notices])[-10:])
        write('watch.json', {'at': time.time(), 'long': warned[-200:]})
    for text in notices:
        notify(text)
    return notices


def unsent():
    """The notices no chat has passed on yet, taken so that each is told once."""
    if not read('unsent.json') or unattended():
        return []
    with locked() as mine:
        if not mine:
            return []   # a check is running: the next tool call delivers them
        notices = read('unsent.json', [])
        remove('unsent.json')
    return [text for text in notices if tripped() or 'Type /heavy' not in text]   # not about a block that is over


def user_typed(hook, name):
    """UserPromptSubmit: whether the user typed /<name>. A headless run's prompt was written by a program, and a
    subagent's by an agent, so neither counts."""
    return bool(re.match(rf'/{name}(\s|$)', str(hook.get('prompt') or '').lstrip())
                and not hook.get('agent_id') and not unattended())   # ps last


def typed(hook):
    """UserPromptSubmit: /heavy from the user. guard.override answers /override."""
    if not user_typed(hook, 'heavy'):
        return
    with locked(LOCK_WAIT):   # a check running now could pause the runs again; if it hangs, the user still wins
        write('heavy.json', {'until': window_end(usage.cached())})
        remove('burst.json')
        resume()


# These two look at one simple command at a time: a single pattern would try every `claude` against all that follows it.

def starts_run(command):
    return bool(re.search(r'\bcq["\']?\s+run\s', command)
                or any(re.search(r'(?:-p|--print)\b(?!\s*["\']?/usage)', m.group(1))
                       for m in re.finditer(r'(?:^|[\s;&|(/\'"])claude["\']?\s([^;|&]*)', command)))


def types_command(command, name):
    """Whether a shell command types the slash command /<name> (a regex) into the user's hooks: in UserPromptSubmit JSON,
    on either side of the event name, as a prompt to claude, or piped into claude (`echo /pause | claude -p`)."""
    slash = rf'/(?:{name})\b'
    return bool(('UserPromptSubmit' in command and re.search(slash, command))
                or re.search(rf'["\'\s]{slash}[^;&|]*\|\s*(?:[^\s;&|]*/)?claude["\']?(?:\s|$)', command)
                or any(re.search(rf'["\'\s]{slash}', m.group(1))
                       for m in re.finditer(r'\bclaude["\']?(\s[^;|&]*)', command)))


def types_heavy(command):
    return types_command(command, 'heavy|override')


# Text that only mentions these things is let through as a search (searches() below) or in two forms, matched as a whole and
# with no shell parser: one grep, or one git commit -m. Words are plain, strings are single-quoted or double-quoted without $ ` \\ !. Nothing else can run a program.
_ARG = r"""[\w./:,@%+-][\w./:=,@%+-]*|'[^']*'|"[^"$`\\!]*\""""
_MSG = r"""(?:'[^']*'|"[^"$`\\!]*")"""
PLAIN = re.compile(rf'grep(?: (?:{_ARG}))*|git commit(?: -a)? -a?m {_MSG}(?: -m {_MSG})*', re.ASCII)
# What may name the switch functions besides those: one git add or git commit, or one run of the tests, as a whole command.
_WORK = re.compile(rf'(?:cd (?:{_ARG}) && )?(?:git (?:add|commit)(?: (?:{_ARG}))*'
                   rf'|python3 (?:-m unittest|(?:[\w.-]+/)*tests\.py)(?: [\w.-]+)*(?: 2>&1)?(?: \| tail(?: -[\w]+)?)?)', re.ASCII)


# Where Python code in a command could run or be saved, looked for anywhere in the text, quoted or not.
_PIPE = r'(?<!\|)\|(?!\|)&?'
_PYTHON = r'\b(?:(?:i?python|pypy)[\d.]*|uv[ \t]+run)(?![\w./])'
_MODULE = r"""["']?(?:[ \t]+-(?-i:[BEIOSbsuv]+))*[ \t]+-m[ \t]+(?:unittest|pytest|mypy|ruff|black)\b"""
_VARIABLE = r'\$\{?[\w@*!]'
_RUNS = rf'{_PYTHON}(?!{_MODULE})|{_PIPE}(?:\s*\n)?[^;&|\n]*(?:{_PYTHON}|{_VARIABLE})'
_SAVES = r'>(?![>|]?[ \t]*(?:&[ \t]*[\d-]+|/dev/null)(?![^\s;&|)]))|\b(?:tee|sponge)\b|\bof='
_COMPOUND = re.compile(rf'{_PIPE}\s*(?:(?:!|time(?:[ \t]+-p)?)\s+)*(?:[({{]|(?:while|until|if|for|case|select)\b)')
_FED = re.compile(rf"""{_PYTHON}|(?:[;&|({{\n]|\b(?:do|then|else|env|exec|command)\b)[ \t]*["']?{_VARIABLE}""", re.I)
# The first form of the check, for _carries_code.
_ANY_PYTHON = re.compile(r'\b(?:i?python|pypy)[\d.]*\b|\buv\s+run\b', re.I)
_STARTS = r"""(?:^|[;&|({\n])[ \t]*["']?\$\{?\w+\}?["']?"""   # a variable where a step starts
_IMPORT = r'(?:\b|__)import'
_CODE = re.compile(rf"""\s["']?-\w*c|{_IMPORT}""", re.I)   # -c, or the code of `-m timeit "import x"`


def _may_name_python(text):
    """Whether the text holds the letters that _PYTHON and _ANY_PYTHON need. A quick look that saves the slow patterns."""
    low = text.lower()
    return 'python' in low or 'pypy' in low or 'uv' in low


def _carries_code(command):
    """The first form of runs_code. It refuses what it always did, so that nothing it refused passes."""
    import handslevel
    text = command.replace('\\\n', '')
    if '$' not in text and not _may_name_python(text):   # each form below needs one of the two
        return False
    text = re.sub(r'\|(&?)\s+', r'|\1', text)   # `| python3` as `|python3`
    group = re.search(_PIPE + r'[({]', text)
    return bool('<' in text and (_ANY_PYTHON.search(text) or re.search(_STARTS, text))
                or handslevel.follows(text, r'[;&|\n]', _ANY_PYTHON, _CODE)
                or re.search(_STARTS + r"""\s+["']?-\w*c""", text)
                or any(_ANY_PYTHON.search(step) or re.match(r'["\']?\$', step) for step in re.findall(_PIPE + r'([^;&|\n]+)', text))
                or group and _ANY_PYTHON.search(text, group.end()))


def runs_code(command):
    """Whether a shell command could run Python code that it carries, or save it. It fails closed: an interpreter passes
    only with a known module right after it and nothing fed to it."""
    def has(pattern):
        return re.search(pattern, text, re.I)
    text = command.replace('\\\n', '')
    variable = has(_VARIABLE)
    runner = variable or _may_name_python(text)   # _RUNS, _PYTHON and _FED need one of the two
    compound = runner and _COMPOUND.search(text)
    return bool(runner and has(_RUNS) or has(_SAVES) or '<' in text and runner and (variable or has(_PYTHON))
                or compound and _FED.search(text, compound.end())
                or (variable or '<<' in text) and has(_IMPORT) or variable and has(r"""\s["']?-\w*c""")
                or has(r'\b(?:g?sed|perl)\b') and has(r'\s-(?:\w*i|-in-place)') or _carries_code(command))


def calls_switch(command):
    """Whether a shell command names the /override file, or could run or save code (runs_code) and names guard or burst with
    a function that sets a switch, in any letter case. A name built up in pieces gets past it, an accepted limit."""
    def has(pattern):
        return re.search(pattern, command, re.I)
    return bool(has('reserve-off') or has(r'\b(?:guard|burst)\b') and has(r'\b(?:override|typed)\b')
                and runs_code(command) and not _WORK.fullmatch(command))


# A search, which forges_heavy, handslevel.forges and pause.forges let through: every step of it only reads and
# prints. One character, quoted string or operator is taken at a time, so the scan is linear. A word may join plain and
# quoted parts (--include='*.py'); in double quotes a backslash stays as typed.
_PIECE = r"""(?:[\w./:=,@%+~-]|'[^']*'|"(?:[^"$`\\!]|\\[^$`!\n])*")"""
_TOKEN = re.compile(r'[ \t]+|(?P<end>&&|\|\||\|(?!&)|;|\n)|2>(?:&1|/dev/null)(?![^\s;&|])'
                    rf'|(?P<word>(?![=~]){_PIECE}+|~/{_PIECE}*)', re.ASCII)
_QUOTED = re.compile(r"""'([^']*)'|"((?:[^"\\]|\\.)*)\"""", re.S)
_READS = {'grep', 'ls', 'wc', 'head', 'tail', 'cat'}
_LINES = re.compile(r'\d+(?:,(?:\d+|\$))?p(?:; ?\d+(?:,(?:\d+|\$))?p)*', re.ASCII)   # a sed script that prints line ranges
# Options of git log, diff, show and grep that write a file or start a program. git takes any prefix of a long one.
_GIT_RUNS = ('--output', '--open-files-in-pager', '--ext-diff', '--textconv')


def _reads(words):
    """Whether one step, given as its words with the quotes taken off, starts no program and writes nothing."""
    name, rest = words[0], words[1:]
    if name == 'cd':   # it only moves the searches after it, as LOOKING in handslevel.py allows
        return len(rest) == 1 and rest[0][:1] != '-'
    if name == 'sed':
        return len(rest) > 1 and rest[0] == '-n' and bool(_LINES.fullmatch(rest[1])) and not any(w[:1] == '-' for w in rest[2:])
    if name == 'rg':
        return not any(re.match(r'--(?:pre|hostname-bin)(?![a-z])', w) for w in rest)
    if name == 'git':
        if rest[:1] == ['--no-pager']:
            rest = rest[1:]
        if rest[:1] == ['-C']:
            rest = rest[2:]
        return rest[:1] in (['grep'], ['log'], ['diff'], ['show']) and not any(
            'O' in o if o[:2] != '--' else o.startswith('--output') or len(o) > 2 and any(run.startswith(o) for run in _GIT_RUNS)
            for o in (w.partition('=')[0] for w in rest[1:] if w[:1] == '-'))
    return name in _READS


def searches(command):
    """Whether the whole command is searches with literal words, joined by | ; && || or a new line, so naming the router, a
    mark or a typed command in them does nothing. Nothing in it expands, and it redirects only by 2>&1 and 2>/dev/null."""
    import handslevel
    if len(command) > handslevel.LOOK_CAP:
        return False
    steps, at = [[]], 0
    while at < len(command):
        m = _TOKEN.match(command, at)
        if not m:
            return False
        if m['end']:
            steps.append([])
        elif m['word']:
            steps[-1].append(_QUOTED.sub(lambda q: q[2] if q[1] is None else q[1], m['word']))
        at = m.end()
    steps = [s for s in steps if s]
    return all(map(_reads, steps)) and any(s[0] != 'cd' for s in steps)


def _writes_mark(command, cwd):
    """Whether a shell command writes a quick- file in the state folder, or to that folder itself, as lock.py reads it. A `cd`
    may hold for one part only, as in a subshell, so each step is read from every folder so far. What cannot be read counts."""
    import handslevel, lock
    text = re.sub(r'>&(?![ \t]*(?:\d+|-)(?![^\s;&|)]))', '>', command)   # `>& file` as `> file`
    text = lock.strip_heredocs(re.sub(r'([;|()]|&&)(?=[<>])', r'\1 ', text))
    steps = lock.parse(text) if len(text) <= handslevel.LOOK_CAP else None
    if steps is None:
        return True
    folders, paths, state = [cwd], set(), os.path.realpath(usage.STATE).casefold()
    for words, files in steps:
        for here in list(folders):
            out = [os.path.join(here, os.path.expanduser(f)) for f in files if '$' not in f]
            after = os.path.normpath(lock.seg_targets(words, here, out))
            paths.update(out)
            if after not in folders:
                folders.append(after)
        if len(folders) > 50 or len(paths) > 1000:
            return True
    if sum(p.count('/') for p in paths) > 200_000:   # realpath looks up each part of each path
        return True
    return any(p == state or p.startswith(os.path.join(state, 'quick-')) for p in (os.path.realpath(p).casefold() for p in paths))


def names_quick_mark(command, cwd=None):
    """Whether a shell command names a quick- file and the guard's state folder: by its path, as guard/state, by a step
    from the guard folder into state, or by a write that lands there from `cwd` (_writes_mark, which does not see code or
    scripts, so the names count too). Other spellings get past it, an accepted limit."""
    joined = command.replace('\\\n', '')
    return any('quick-' in text and bool(
        any(path.casefold() in text for path in (usage.STATE, os.path.realpath(usage.STATE)))
        or re.search(r'\bguard/+state(?![\w.-])', text)
        or re.search(r'\bguard\b', text) and re.search(r'\bstate/+quick-|\bcd\s+["\']?state(?![\w.-])', text))
        for text in {command.casefold(), joined.casefold()}) or 'quick-' in joined.casefold() and _writes_mark(joined, cwd or os.getcwd())


def forges_heavy(tool, args, cwd=None):
    """Whether a tool call, run in `cwd`, would lift the limits in the user's place: type /heavy or /override, touch the
    marks (/quick's too) or resume a paused run.

    It stops the shortcuts, not a program written to get around it: anything that runs as the user can write these files.
    """
    if tool in ('Bash', 'Monitor'):
        try:
            command = str(args.get('command'))
            names = (types_heavy(command) or calls_switch(command) or re.search(r'\b(heavy|burst|paused)\.json\b', command)
                     or re.search(r'\bkill\s+(-s\s*)?-?(SIG)?(CONT|18|19)\b', command) or names_quick_mark(command, cwd))
            return bool(names) and not PLAIN.fullmatch(command) and not searches(command)
        except Exception:   # guard.py lets a call through when gate() fails, so a check that fails refuses here
            return True
    if tool in ('Write', 'Edit', 'MultiEdit', 'NotebookEdit'):
        import route
        path = str(args.get('file_path') or args.get('notebook_path'))
        if route.unchecked(path):
            return True
        path = os.path.realpath(os.path.expanduser(path))
        return path.casefold().startswith((os.path.realpath(usage.STATE) + os.sep).casefold())   # as macOS opens it
    return any(isinstance(v, str) and v.lstrip().startswith(('/heavy', '/override')) for k, v in args.items() if k == 'prompt')


def free():
    """Bytes free where the temp folders are, or None: not a Mac, a test, or it cannot be read."""
    if sys.platform != 'darwin' or os.environ.get('CLAUDE_GUARD_STATE'):
        return None
    try:
        s = os.statvfs('/private/tmp')
    except OSError:
        return None
    return s.f_bavail * s.f_frsize


def full():
    """Why no new work may start for lack of disk space, or None. A hook calls this, so it walks nothing."""
    space = free()
    if space is None or space >= FLOOR:
        return None
    return (f'Only {space / 1e9:.1f} GB is free on this disk, under the {FLOOR / 1e9:.0f} GB floor, so new agents, headless '
            'runs, test batches and queued jobs do not start. Ask the user to type /wipe, which frees space.')


def refusal(runs=None, orchestrator=False):
    """Why new background work may not start now, or None. `runs` is headless(), if the caller has it. At AT_ONCE an
    `orchestrator` is told to wait for a slot, since it cannot ask the user. /override lifts only the first part, and
    nothing lifts the disk floor."""
    no_room = full()
    if no_room:
        return no_room
    if in_force('heavy.json'):
        return None
    burst = tripped()
    if burst:
        return (f'{burst["up"]:.0f}% of the 5-hour window went in 30 minutes'
                f'{" (by folder: " + burst["who"] + ")" if burst.get("who") else ""}, so new background work is blocked '
                f'until the window resets. {ASK}')
    agents, runs = sorted(subagents(), key=lambda s: s['t']), headless() if runs is None else runs
    going = len(agents) + len(runs)
    if going >= AT_ONCE:
        import route
        what = [route.names(agents)] if agents else []
        if runs:
            what.append(f'{len(runs)} background run{"s" if len(runs) > 1 else ""}')
        text = (f'{going} subagents and background runs are already going across all chats and the limit is {AT_ONCE}. '
                f'Running: {", plus ".join(what)}. ')
        if orchestrator:
            return text + ('Wait for a slot and carry on: when one of your own running agents finishes, send this again. With '
                           'none running, wait a few minutes and try again. Do not stop, and do not ask the user.')
        return text + f'More needs the user. Wait for one to finish, or ask. {ASK}'
    return None


def refused(hook, once):
    """After a refusal(): mark who was refused for fast use, so that it hears of an /override (guard.carry_note)."""
    if tripped():
        once(usage.cached(), f"refused-{hook.get('session_id', 'x')}-{hook.get('agent_id') or 'main'}")


def gate(hook, once):
    """The hook output for one tool call, or None. `once` is guard.once. Agent calls get their refusal() in route.py."""
    event, tool, args = hook.get('hook_event_name'), hook.get('tool_name') or '', hook.get('tool_input') or {}

    def out(**fields):
        return {'hookSpecificOutput': dict(hookEventName=event, **fields)}

    if event == 'PreToolUse' and forges_heavy(tool, args, hook.get('cwd')):
        import route
        if any(isinstance(args.get(k), str) and route.unchecked(args[k]) for k in ('file_path', 'notebook_path')):
            return out(permissionDecision='deny', permissionDecisionReason=f'This path could not be checked, so {tool} is refused.')
        more = (" If the command only mentions /heavy or /override, run the grep or the git commit -m '...' on its own, or write the text "
                'with the Write or Edit tool.' if tool in ('Bash', 'Monitor') else '')
        return out(permissionDecision='deny', permissionDecisionReason='Only the user can lift the usage limits, by '
                   'typing /heavy or /override themselves. Ask them.' + more)
    if due():
        watch(if_due=True)
    if event == 'PostToolUse':
        if hook.get('agent_id'):
            if tripped() and once(usage.cached(), f'burst-{hook.get("session_id")}-{hook["agent_id"]}'):
                return out(additionalContext='Background work was paused because usage is going too fast. Finish the '
                           'step you are on, start nothing new, and report what is done and what is left.')
            return None
        notices = unsent()
        return out(additionalContext='Tell the user in a line: ' + ' '.join(notices)) if notices else None
    if event == 'PreToolUse' and (tool == 'Workflow' or (tool == 'Bash' and starts_run(str(args.get('command'))))):
        reason = refusal(orchestrator=str(hook.get('agent_type') or '').strip().lower() == 'orchestrator')
        if reason:
            refused(hook, once)
            return out(permissionDecision='deny', permissionDecisionReason=reason)
    return None
