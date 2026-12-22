#!/usr/bin/env python3
"""/pause and /unpause: hold every subagent in every chat at its next tool call, and let them go again.

One flag file, state/hold.json ({"since": <epoch>}), for every chat on the machine. route.py answers the typed
commands (pause() and unpause(); the command line has --unpause only, so no command pauses) and refuses a main chat's new agents while it is set. As a PreToolUse hook on every
tool, this script waits while the flag is set, reading it every POLL seconds, when the call comes from a subagent (the
hook input has an agent_id); a main chat returns at once. A pause lapses after LAPSE, inside the hook's timeout.
Everything fails open: a missing, unreadable or corrupt flag, or any error, holds nothing. Spec: docs/specs/pause.md."""
import contextlib, glob, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get('CLAUDE_GUARD_STATE') or os.path.join(HERE, 'state')
POLL = 2          # seconds between reads of the flag while held
LAPSE = 86400     # a pause older than this is ignored, so no hold reaches the hook's timeout (install.py)
AHEAD = 60        # a flag this far in the future is corrupt


def flag_path(state=None):
    return os.path.join(state or STATE, 'hold.json')   # not burst.py's file of the runs it stopped


def since(now=None, state=None):
    """When the pause began, or None when nothing is paused, the flag is bad, or the pause has lapsed."""
    now = time.time() if now is None else now
    try:
        with open(flag_path(state)) as f:
            t = json.load(f).get('since')
    except (OSError, ValueError, AttributeError):
        return None
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not now - LAPSE <= t <= now + AHEAD:
        return None
    return t


def forges(tool, args):
    """Whether a tool call from an agent would set or clear the pause in the user's place (route.py refuses it).

    The first defence is that pause.py has no --pause: only route.py, on a typed /pause, sets the flag. This is the second layer.
    Bash, in any letter case: a command that types /pause or /unpause into the user's hooks (burst.types_command), runs this
    script with --unpause, runs or imports the module (`-m pause`, `import os, pause`, `__import__`, importlib, runpy) or names
    the flag file. Reading stays free: one grep or one git commit -m passes, as in burst.forges_heavy. Other tools: a prompt that
    starts with /pause or /unpause, or a write aimed at the flag file, in any letter case, under any argument whose name ends in
    path. It refuses the known ways in, not every way: anything that runs as the user can write the file."""
    if not isinstance(args, dict):
        return False
    if tool == 'Bash':
        command = str(args.get('command'))
        sys.path.insert(0, HERE)
        import burst
        def has(pattern):   # any letter case: macOS opens PAUSE.PY as pause.py
            return re.search(pattern, command, re.I)
        return bool((burst.types_command(command, '(?:un)?pause') or has(r'\bhold\.json\b')
                     or has(r'\b(?:import|from)\s+(?:[\w.]+\s*,\s*)*pause\b') or has(r'-m\s*pause\b')
                     or (has(r'__import__|importlib|import_module|runpy|run_path|run_module') and has(r'\bpause\b'))
                     or (has(r'\bpause\.py\b') and has(r'--(?:un)?pause\b')))
                    and not burst.PLAIN.fullmatch(command))
    if tool in ('Read', 'Grep', 'Glob'):
        return False
    if any(k == 'prompt' and isinstance(v, str) and re.match(r'\s*/(?:un)?pause\b', v) for k, v in args.items()):
        return True   # a subagent told to type it, as burst.forges_heavy refuses /heavy
    flag = os.path.realpath(flag_path()).casefold()   # macOS: HOLD.JSON is hold.json
    for key, value in args.items():
        if isinstance(key, str) and key.lower().endswith('path') and isinstance(value, str):
            real = os.path.realpath(os.path.expanduser(value)).casefold()
            if real == flag or os.path.basename(real) == 'hold.json':
                return True
    return False


def plural(n, word):
    return f'{n} {word}' if n == 1 else f'{n} {word}s'


def running(ref, state=None):
    """(agents, chats): the subagents the router has running, counted at `ref`."""
    sys.path.insert(0, HERE)
    import route
    n, chats = 0, set()
    for path in glob.glob(os.path.join(state or STATE, 'spawns-*.json')):
        try:
            with open(path) as f:
                spawns = json.load(f).get('spawns', [])
        except (OSError, ValueError, AttributeError):
            continue
        for s in spawns:
            if (isinstance(s, dict) and s.get('child') and not s.get('stopped') and isinstance(s.get('t'), (int, float))
                    and ref - s['t'] < route.RUN_TTL):
                n += 1
                chats.add(path)
    return n, len(chats)


def clock(epoch):
    return time.strftime('%H:%M', time.localtime(epoch))


def pause(now=None, state=None):
    """Set the flag; the reply for /pause."""
    now = time.time() if now is None else now
    begun = since(now, state)
    if begun is not None:
        return f'Already paused since {clock(begun)} ({int((now - begun) // 60)} min). Type /unpause to continue.'
    n, m = running(now, state)   # counted first: a crash here leaves nothing set
    tmp = flag_path(state) + '.tmp'
    try:
        os.makedirs(state or STATE, exist_ok=True)
        with open(tmp, 'w') as f:
            json.dump({'since': now}, f)
        os.replace(tmp, flag_path(state))
    except OSError as e:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        return f'Could not pause ({type(e).__name__}). Nothing is held.'
    return (f'Paused {plural(n, "agent")} in {plural(m, "chat")}. Type /unpause in any chat that\'s free, or run '
            f'`python3 ~/.claude/harness/guard/pause.py --unpause` in a terminal. A chat waiting on a paused agent can\'t '
            f'take /unpause until you press Esc.')


def shift(begun, end, state=None):
    """Move the router's spawn records forward by the time spent paused, so the pause does not age running agents."""
    sys.path.insert(0, HERE)
    import route
    for path in glob.glob(os.path.join(state or STATE, 'spawns-*.json')):
        try:
            with route.locked_file(path + '.lock'):
                with open(path) as f:
                    data = json.load(f)
                for s in data.get('spawns', []):
                    if isinstance(s, dict) and isinstance(s.get('t'), (int, float)):
                        s['t'] = s['t'] + (end - begun) if s['t'] < begun else max(s['t'], end)
                with open(path + '.tmp', 'w') as f:
                    json.dump(data, f)
                os.replace(path + '.tmp', path)
        except (OSError, ValueError, AttributeError, TypeError):
            continue


def unpause(now=None, state=None):
    """Clear the flag; the reply for /unpause."""
    now = time.time() if now is None else now
    try:
        with open(flag_path(state)) as f:
            begun = json.load(f).get('since')
    except FileNotFoundError:
        return 'Nothing is paused.'
    except (OSError, ValueError, AttributeError):
        begun = None
    if isinstance(begun, bool) or not isinstance(begun, (int, float)) or begun > now + AHEAD:
        with contextlib.suppress(FileNotFoundError):
            os.remove(flag_path(state))
        return 'Nothing was paused (the flag was unreadable); it is cleared.'
    begun = min(begun, now)
    end = min(now, begun + LAPSE)   # a lapsed pause stopped holding at the lapse
    try:
        n, m = running(begun, state)
        shift(begun, end, state)   # first, while the flag still holds: a SubagentStart in between is not aged by the gap
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(flag_path(state))   # cleared whatever happened above: a crash leaves nothing held
    return f'Resumed {plural(n, "agent")} in {plural(m, "chat")} (paused {int((end - begun) // 60)} min).'


def hold(hook, state=None, sleep=time.sleep, clock=time.time):
    """Wait while the pause holds, when the call comes from a subagent."""
    if not hook.get('agent_id'):
        return
    while since(clock(), state) is not None:
        sleep(POLL)


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['--unpause']:   # a terminal's way out; no command line pauses, only a typed /pause
            print(unpause())
        elif sys.argv[1:]:
            print('Usage: pause.py --unpause. Pausing is done by typing /pause in a chat.')
            sys.exit(2)
        else:
            hook = json.load(sys.stdin)
            if isinstance(hook, dict):
                hold(hook)
    except Exception as e:   # fail open: a broken pause holds nothing
        if sys.argv[1:]:
            print(f'pause failed ({type(e).__name__}). Nothing is held.')
