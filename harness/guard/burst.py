#!/usr/bin/env python3
"""Stop background work from using up the 5-hour window before the user notices.

1. BURST points of the window used within SPAN (BURST_FABLE if Fable is in use): no new subagents, workflows, headless
   runs or queued jobs, and the headless runs already going are paused. A subagent inside a chat cannot be frozen, so it
   is asked to finish its step and report.
2. With AT_ONCE subagents and headless runs going, across all chats, the next one is refused until the user agrees.
3. A subagent or headless run going for longer than LONG is reported once. It is not stopped.
4. /heavy, typed by the user, lifts 1 and 2 until the window resets and resumes what was paused. guard.py's reserve stays.

guard.py calls gate() on tool calls, `cq tick` calls watch() (a headless run started without the user's settings has no
hooks, so it can only be seen from outside), and route.py passes the user's prompts to typed().
A headless run is a `claude -p` process. Interactive chats and the usage probe are never touched.
"""
import collections, datetime, glob, json, os, re, shutil, signal, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usage

BURST, BURST_FABLE = 30, 40   # percentage points of the 5-hour window
SPAN = 1800                   # seconds
AT_ONCE = 8
LONG = 1800                   # seconds
WINDOW = 5 * 3600
CHECK_EVERY = 30              # seconds between checks made from hooks
PRICE = {'fable': (10, 50), 'opus': (5, 25), 'sonnet': (3, 15), 'haiku': (1, 5)}   # $ per million tokens in, out
STARTS_RUN = re.compile(r'(?:^|[\s;&|(/\'"])claude["\']?\s[^;|&]*?(?:-p|--print)\b(?!\s*["\']?/usage)|\bcq["\']?\s+run\s')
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


def window_end(data):
    return ((data or {}).get('session') or {}).get('resets_at') or time.time() + WINDOW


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


def is_headless(command):
    words = command.split()
    if words and os.path.basename(words[0]) in ('node', 'bun'):
        words = words[1:]
    if not words or os.path.basename(words[0]) != 'claude':
        return False
    for i, word in enumerate(words[1:], 1):
        if word in ('-p', '--print'):
            return words[i + 1:i + 2] != ['/usage']
        if not word.startswith('-') and not words[i - 1].startswith('-'):
            return False   # a prompt: an interactive chat whose text may hold a -p
    return False


def headless():
    """The `claude -p` processes: pid and start time (the pair survives a reused pid)."""
    fake = os.environ.get('CLAUDE_GUARD_PS')   # tests: a file in place of the real process list
    out = open(fake).read() if fake else subprocess.run(
        ['ps', '-axo', 'pid=,etime=,command='], capture_output=True, text=True, timeout=5).stdout
    found = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and is_headless(parts[2]):
            found.append({'pid': int(parts[0]), 'start': time.time() - seconds(parts[1])})
    return found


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
    now, end, pct = time.time(), session.get('resets_at') or 0, usage.percent(data, 'session')
    seen = [s['pct'] for s in read('history.json', []) if now - s['at'] <= SPAN and abs(s['end'] - end) < 900]
    if end and end - WINDOW >= now - SPAN:
        seen.append(0)   # the window itself is younger than SPAN
    return pct - min(seen + [pct])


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
        now = headless()
        for run in paused:
            if any(same(run, r) for r in now):
                signal_run(run, signal.SIGCONT)
        remove('paused.json')


def notify(text):
    if not os.environ.get('CLAUDE_GUARD_STATE') and shutil.which('osascript'):
        subprocess.run(['osascript', '-e', f'display notification {json.dumps(text)} with title "Claude usage"'],
                       capture_output=True, timeout=5)


def watch(probe=False):
    """Check usage and what is running, pause or resume, and return what the user should hear."""
    os.makedirs(usage.STATE, exist_ok=True)
    with open(state_file('watch.lock'), 'w') as lock:
        try:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:  # no lock on Windows
            pass
        except OSError:
            return []
        runs, notices = headless(), []
        if probe and (runs or read('paused.json')):
            usage.refresh()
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
        write('watch.json', {'at': time.time(), 'long': warned[-200:]})
    for text in notices:
        notify(text)
    return notices


def typed(hook):
    """UserPromptSubmit: /heavy from the user. A headless run's prompt was written by a program, so it does not count."""
    prompt = str(hook.get('prompt') or '').lstrip()
    if (not re.match(r'/heavy(\s|$)', prompt) or os.environ.get('CLAUDE_UNATTENDED')
            or str(os.environ.get('CLAUDE_CODE_ENTRYPOINT', '')).startswith('sdk-')):
        return
    os.makedirs(usage.STATE, exist_ok=True)
    write('heavy.json', {'until': window_end(usage.cached())})
    remove('burst.json')
    resume()


def forges_heavy(tool, args):
    """Whether a tool call would lift the limits in the user's place: type /heavy, touch the marks or resume a paused run.

    It stops the shortcuts, not a program written to get around it: anything that runs as the user can write these files.
    """
    if tool == 'Bash':
        command = str(args.get('command'))
        return bool(re.search(r'\bclaude["\']?\s[^;|&]*["\'\s]/heavy\b|UserPromptSubmit.*/heavy\b', command, re.S)
                    or re.search(r'\b(heavy|burst|paused)\.json\b', command)
                    or re.search(r'\bkill\s+(-s\s*)?-?(SIG)?(CONT|18|19)\b', command))
    if tool in ('Write', 'Edit', 'NotebookEdit'):
        path = os.path.realpath(os.path.expanduser(str(args.get('file_path') or args.get('notebook_path'))))
        return path.startswith(os.path.realpath(usage.STATE) + os.sep)
    return any(isinstance(v, str) and v.lstrip().startswith('/heavy') for k, v in args.items() if k == 'prompt')


def gate(hook, once):
    """The hook output for one tool call, or None. `once` is guard.once."""
    event, tool, args = hook.get('hook_event_name'), hook.get('tool_name') or '', hook.get('tool_input') or {}

    def out(**fields):
        return {'hookSpecificOutput': dict(hookEventName=event, **fields)}

    if event == 'PreToolUse' and forges_heavy(tool, args):
        return out(permissionDecision='deny', permissionDecisionReason='Only the user can lift the usage limits, by '
                   'typing /heavy themselves. Ask them.')
    notices = []
    if time.time() - (read('watch.json') or {}).get('at', 0) > CHECK_EVERY:
        notices = watch()
    burst = tripped()
    if event == 'PostToolUse':
        if hook.get('agent_id'):
            if burst and once(usage.cached(), f'burst-{hook.get("session_id")}-{hook["agent_id"]}'):
                return out(additionalContext='Background work was paused because usage is going too fast. Finish the '
                           'step you are on, start nothing new, and report what is done and what is left.')
        elif notices:
            return out(additionalContext='Tell the user in a line: ' + ' '.join(notices))
        return None
    agent = tool in ('Agent', 'Task', 'Workflow')
    if event != 'PreToolUse' or in_force('heavy.json') or not (
            agent or (tool == 'Bash' and STARTS_RUN.search(str(args.get('command'))))):
        return None
    if burst:
        return out(permissionDecision='deny', permissionDecisionReason=f'{burst["up"]:.0f}% of the 5-hour window went '
                   f'in 30 minutes{" (by folder: " + burst["who"] + ")" if burst.get("who") else ""}, so new background '
                   f'work is blocked until the window resets. {ASK}')
    going = len(subagents()) + len(headless())
    if going >= AT_ONCE:
        return out(permissionDecision='deny', permissionDecisionReason=f'{going} subagents and background runs are '
                   f'already going across all chats, and more than {AT_ONCE} needs the user. Wait for one to finish, or '
                   f'ask. {ASK}')
    return None
