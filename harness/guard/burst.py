#!/usr/bin/env python3
"""Stop background work from using up the 5-hour window before the user notices.

1. BURST points of the window used within SPAN (BURST_FABLE if Fable is in use): no new subagents, workflows, headless
   runs or queued jobs, and the headless runs already going are paused. A subagent inside a chat cannot be frozen, so it
   is asked to finish its step and report.
2. With AT_ONCE subagents and headless runs going, across all chats, the next one is refused until the user agrees.
3. A subagent or headless run going for longer than LONG is reported once. It is not stopped.
4. /heavy, typed by the user, lifts 1 and 2 until the window resets and resumes what was paused. guard.py's reserve stays.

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
AT_ONCE = 8
LONG = 1800                   # seconds
WINDOW = 5 * 3600
CHECK_EVERY = 30              # seconds between checks made from hooks
READING = 300                 # seconds a reading may be old for the usage line of a wrap-up
LOCK_WAIT = 5                 # seconds an Agent call or /heavy waits for a check that is running
PRICE = {'fable': (10, 50), 'opus': (5, 25), 'sonnet': (3, 15), 'haiku': (1, 5)}   # $ per million tokens in, out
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


def read(name, default=None):
    try:
        with open(state_file(name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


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
    """The mark if its window has not reset yet, else None."""
    mark = read(name)
    return mark if mark and time.time() < mark.get('until', 0) else None


def tripped():
    return None if in_force('heavy.json') else in_force('burst.json')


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


def unattended():
    """Whether this hook serves a run that a program started. Its environment may come from the chat it was started in,
    so the nearest `claude` above the hook is looked at too."""
    if os.environ.get('CLAUDE_UNATTENDED') or str(os.environ.get('CLAUDE_CODE_ENTRYPOINT', '')).startswith('sdk-'):
        return True
    try:
        return is_headless(next((c for c in ancestors() if claude_args(c) is not None), ''))
    except (OSError, subprocess.SubprocessError):
        return False


def same(a, b):
    return a['pid'] == b['pid'] and abs(a['start'] - b['start']) < 5


def subagents():
    """Running subagents of every chat, from the router's spawn logs."""
    import route
    now, found = time.time(), []
    for path in glob.glob(state_file('spawns-*.json')):
        if now - os.path.getmtime(path) < route.RUN_TTL:
            found += [s for s in (read(os.path.basename(path)) or {}).get('spawns', []) if route.running(s, now)]
    return found


# --- how fast the window is going

def rise(data):
    """Percentage points used in the last SPAN seconds of this window."""
    session = (data or {}).get('session') or {}
    now, end, pct = time.time(), session.get('resets_at'), usage.percent(data, 'session')
    if not end:
        return 0   # readings without a reset time may be from different windows
    seen = [s['pct'] for s in read('history.json', []) if now - s['at'] <= SPAN and abs(s['end'] - end) < 900]
    if end - WINDOW >= now - SPAN:
        seen.append(0)   # the window itself is younger than SPAN
    return pct - min(seen + [pct])


def usage_line(data=None):
    """The line for a wrap-up's State now, from the cached reading and the history (no probe), or ''. Whole percentages,
    local 24-hour times. Speed and projection need an earlier reading of this window 20 to 40 minutes back."""
    data = usage.cached() if data is None else data
    now = time.time()
    at = data.get('at') if isinstance(data, dict) else None
    if not isinstance(at, (int, float)) or now - at > READING:
        return ''

    def window(key):   # (percent, reset time or None), or None if unknown or reset since the reading
        w = data.get(key)
        if not isinstance(w, dict) or not isinstance(w.get('pct'), (int, float)):
            return None
        end = w.get('resets_at') if isinstance(w.get('resets_at'), (int, float)) else None
        return None if end and end <= now else (w['pct'], end)

    def clock(epoch):
        return time.strftime('%H:%M', time.localtime(epoch))

    parts, five, week = [], window('session'), window('week')
    if five:
        pct, end = five
        text = f'{pct:.0f}% of 5 hours'
        if end:
            try:
                near = [s for s in read('history.json', []) if 1200 <= at - s['at'] <= 2400 and abs(s['end'] - end) < 900]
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
    return f'Usage: {"; ".join(parts)}.' if parts else ''


def recent_spend():
    """Share of the last SPAN seconds' spend by folder, and whether Fable was used."""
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
                message, used = entry['message'], entry['message']['usage']
                model = next(m for m in PRICE if m in message['model'])
            except (ValueError, KeyError, TypeError, StopIteration):
                continue
            if at < since:
                continue
            fable = fable or model == 'fable'
            into, out = PRICE[model]
            seen[message.get('id')] = (os.path.basename(entry.get('cwd') or '') or 'unknown', (
                (used.get('input_tokens') or 0) * into + (used.get('cache_creation_input_tokens') or 0) * into * 1.25
                + (used.get('cache_read_input_tokens') or 0) * into * .1 + (used.get('output_tokens') or 0) * out))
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


def due():
    return time.time() - (read('watch.json') or {}).get('at', 0) > CHECK_EVERY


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
        if not in_force('heavy.json') and not in_force('burst.json') and up >= BURST:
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
        warned = (read('watch.json') or {}).get('long', [])
        jobs = [(r, 'A background run') for r in runs]
        jobs += [({'pid': s['child'], 'start': s['t']}, f'Subagent {s["type"]}') for s in subagents() if s.get('child')]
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


def typed(hook):
    """UserPromptSubmit: /heavy from the user. A headless run's prompt was written by a program, so it does not count."""
    if not re.match(r'/heavy(\s|$)', str(hook.get('prompt') or '').lstrip()) or unattended():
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


def types_heavy(command):
    return bool(re.search(r'/heavy\b', command.partition('UserPromptSubmit')[2])
                or any(re.search(r'["\'\s]/heavy\b', m.group(1))
                       for m in re.finditer(r'\bclaude["\']?(\s[^;|&]*)', command)))


def lifts(command):
    return bool(types_heavy(command)
                or re.search(r'\b(heavy|burst|paused)\.json\b', command)
                or re.search(r'\bkill\s+(-s\s*)?-?(SIG)?(CONT|18|19)\b', command))


# Text in a shell command that only mentions these things, such as notes about this guard. The lists name what is known to
# be harmless. A command with anything else in it is judged as a whole, so a form nobody thought of stays refused.

READERS = {'cat', 'echo', 'grep', 'head', 'ls', 'tail', 'wc'}   # can only print
SETUP = {'cd', 'mkdir', 'printf', 'test', '['}   # may stand beside them, but are not left out
GIT = {'add', 'commit', 'diff', 'log', 'show', 'status'}
DOCUMENT = re.compile(r'\.(md|html)["\']?$')   # what nobody runs
# One shell word. A variable only in double quotes, and without a subscript: zsh runs a $(...) it finds in one, quoted or not.
_PIECE = r"""'[^']*'|"(?:[^"\\$`]|\\[\s\S]|\$[A-Za-z_]\w*(?![\w\[]))*"|[^\s'"\\$`;&|<>(){}#!]"""
_WORD = rf'(?:{_PIECE})(?:{_PIECE}|#)*'
TOKEN = re.compile(rf"""[ \t]*(?:(?:2>&1|>&2)(?![^\s;|])|[12]?>>?[ \t]*(?P<file>{_WORD})"""
                   rf"""|<<[ \t]*(?P<q>['"])(?P<end>\w+)(?P=q)(?![^\s;|&>])|(?P<sep>&&|\|\||[;|\n])|(?P<word>{_WORD}))""")


def parse(command):
    """The pipelines of a command, each a list of simple commands, or None for shell syntax beyond the plainest."""
    command, at, found, line, here = command.rstrip(' \t'), 0, [], [], None
    now = {'words': [], 'files': [], 'body': None, 'start': 0}
    for _ in range(5000):
        ended = at >= len(command)
        token = None if ended else TOKEN.match(command, at)
        if not ended and not token:
            return None
        if ended or token['sep']:
            if line and not now['words']:
                return None   # a pipe that goes on in the next line
            line.append(dict(now, stop=at))
            if ended:
                return None if here else found + [line]
            if token['sep'] != '|':
                found.append(line)
                line = []
            at = token.end()
            if here and token['sep'] == '\n':
                end = re.compile(rf'^{here}$', re.M).search(command, at)
                if not end:
                    return None
                owner = next(c for p in reversed(found) for c in p if c['body'])
                owner['body'], at, here = (at, end.start()), end.end(), None
            now = {'words': [], 'files': [], 'body': None, 'start': at}
            continue
        if here and (token['end'] or '\n' in token[0]):
            return None   # two here-documents, or a line break in quotes, on which shells may differ
        at = token.end()
        if token['end']:
            here = now['body'] = token['end']
        elif token['file'] and token['file'] != '/dev/null':
            now['files'].append(token['file'])
        elif token['word']:
            now['words'].append(token['word'])
    return None


def git_prints(words):
    """Whether a git command only reads or commits: no --output=file, and nothing that could turn into it."""
    quoted = r"""'[^']*'|"(?:[^"\\$]|\\[\s\S])*\""""
    return words[1:2] and words[1] in GIT and not any(
        re.sub('["\']', '', w).startswith('--ou') or re.search(r'[$*?~[]', re.sub(quoted, '', w)) for w in words[2:])


def without_text(command):
    """The command without the parts that can only be text, or all of it if any part of it is not known to be harmless."""
    text = []
    for line in parse(command) or []:
        saves = not all(DOCUMENT.search(file) for c in line for file in c['files'])
        for c in line:
            words, name = c['words'], (c['words'] or [''])[0]
            if c['body']:
                start, stop = c['body']
                if saves or words != ['cat']:
                    return command
                text.append((start, stop))
            elif name in READERS or name == 'git' and git_prints(words):
                if saves:
                    return command   # it may copy a document this command wrote
                text.append((c['start'], c['stop']))
            elif name == 'printf' and re.match(r'["\']*[-$]', ' '.join(words[1:2])):
                return command   # printf -v sets a variable, such as PATH
            elif not (name in SETUP or all(re.match('[A-Z]=', w) for w in words) and (words or not c['files'])):
                return command
    for start, stop in sorted(text, reverse=True):
        command = command[:start] + ' ' + command[stop:]
    return command


def forges_heavy(tool, args):
    """Whether a tool call would lift the limits in the user's place: type /heavy, touch the marks or resume a paused run.

    It stops the shortcuts, not a program written to get around it: anything that runs as the user can write these files.
    """
    if tool == 'Bash':
        command = str(args.get('command'))
        try:
            return lifts(command) and lifts(without_text(command))
        except Exception:   # it looks like an attempt and could not be read
            return True
    if tool in ('Write', 'Edit', 'NotebookEdit'):
        path = os.path.realpath(os.path.expanduser(str(args.get('file_path') or args.get('notebook_path'))))
        return path.startswith(os.path.realpath(usage.STATE) + os.sep)
    return any(isinstance(v, str) and v.lstrip().startswith('/heavy') for k, v in args.items() if k == 'prompt')


def refusal(runs=None):
    """Why new background work may not start now, or None. `runs` is headless(), if the caller has it."""
    if in_force('heavy.json'):
        return None
    burst = in_force('burst.json')
    if burst:
        return (f'{burst["up"]:.0f}% of the 5-hour window went in 30 minutes'
                f'{" (by folder: " + burst["who"] + ")" if burst.get("who") else ""}, so new background work is blocked '
                f'until the window resets. {ASK}')
    going = len(subagents()) + len(headless() if runs is None else runs)
    if going >= AT_ONCE:
        return (f'{going} subagents and background runs are already going across all chats, and more than {AT_ONCE} needs '
                f'the user. Wait for one to finish, or ask. {ASK}')
    return None


def gate(hook, once):
    """The hook output for one tool call, or None. `once` is guard.once. Agent calls get their refusal() in route.py."""
    event, tool, args = hook.get('hook_event_name'), hook.get('tool_name') or '', hook.get('tool_input') or {}

    def out(**fields):
        return {'hookSpecificOutput': dict(hookEventName=event, **fields)}

    if event == 'PreToolUse' and forges_heavy(tool, args):
        more = (' If the command only mentions /heavy and does not use it, write that text with the Write or Edit tool.'
                if tool == 'Bash' else '')
        return out(permissionDecision='deny', permissionDecisionReason='Only the user can lift the usage limits, by '
                   'typing /heavy themselves. Ask them.' + more)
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
        reason = refusal()
        if reason:
            return out(permissionDecision='deny', permissionDecisionReason=reason)
    return None
