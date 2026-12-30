#!/usr/bin/env python3
"""/pause and /unpause: hold every subagent in every chat at its next tool call, and let them go again.

One flag file, state/hold.json ({"since": <epoch>, "reason": "user" | "usage", "until": <epoch>}), for every chat on the
machine. A user hold is set by a typed /pause, a usage hold by guard.py at the hard 5-hour limit (hold_for_usage), which
lets go by itself at `until`, just after the reset (docs/specs/usage-hold.md). A flag with no reason is a user hold. route.py answers the typed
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
WINDOW = 5 * 3600 # the 5-hour window: a usage hold with no known reset lasts this long
AFTER = 180       # a usage hold ends this long after the reset, with the main chat's wake-up (guard.wake_time)


def flag_path(state=None):
    return os.path.join(state or STATE, 'hold.json')   # not burst.py's file of the runs it stopped


def number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def read(state=None):
    """The flag as {'since', 'reason'[, 'until']}, or None when it is missing or bad. No reason means a user hold."""
    try:
        with open(flag_path(state)) as f:
            flag = json.load(f)
        t, reason, until = flag.get('since'), flag.get('reason', 'user'), flag.get('until')
    except (OSError, ValueError, AttributeError):
        return None
    if not number(t):
        return None
    if reason == 'user':
        return {'since': t, 'reason': 'user'}
    if reason == 'usage' and number(until) and t < until <= t + WINDOW + AFTER + AHEAD:
        return {'since': t, 'reason': 'usage', 'until': until}
    return None


def lifted(state=None):
    """Whether the user's /override is on (burst.lifted): then no usage hold counts and none is set. A user hold stays."""
    try:
        sys.path.insert(0, HERE)
        import burst
        return bool(burst.lifted(state or STATE))
    except Exception:
        return False


def held(now=None, state=None):
    """The flag while it holds, else None: nothing set, a bad flag, a lapsed user hold, or a usage hold past `until` or
    lifted by /override."""
    now = time.time() if now is None else now
    flag = read(state)
    if (not flag or not now - LAPSE <= flag['since'] <= now + AHEAD
            or flag['reason'] == 'usage' and (now >= flag['until'] or lifted(state))):
        return None
    return flag


def since(now=None, state=None):
    """When the pause began, or None when nothing is paused, the flag is bad, or the pause has lapsed."""
    flag = held(now, state)
    return flag['since'] if flag else None


def hard():
    """The 5-hour mark of a usage hold, for the words."""
    try:
        sys.path.insert(0, HERE)
        import guard
        return guard.HARD['session']
    except Exception:
        return 95


def words(flag):
    """How a hold reads: 'paused by you since HH:MM' or 'paused at 95% usage until HH:MM'."""
    if flag['reason'] == 'usage':
        return f'paused at {hard()}% usage until {clock(flag["until"])}'
    return f'paused by you since {clock(flag["since"])}'


@contextlib.contextmanager
def locked(state=None, wait=True):
    """The flag's lock, giving True while it is held. Without `wait` it gives False when another holder has it. Fails
    open: when the lock file cannot be made it gives True with no lock, so /unpause still clears the flag."""
    try:
        lock = open(flag_path(state) + '.lock', 'w')
    except OSError:
        yield True
        return
    with lock:
        try:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:   # no lock on Windows
            pass
        except OSError:
            yield False
            return
        yield True


def write(flag, state=None):
    tmp = f'{flag_path(state)}.{os.getpid()}.tmp'
    try:
        os.makedirs(state or STATE, exist_ok=True)
        with open(tmp, 'w') as f:
            json.dump(flag, f)
        os.replace(tmp, flag_path(state))
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def let_go(flag, now, state=None):
    """Clear a usage hold past its time or lifted by /override, with the lock held: the spawn records move forward by the
    time it held, as on /unpause, and the flag goes even if that fails."""
    try:
        shift(flag['since'], max(flag['since'], min(now, flag['until'])), state)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(flag_path(state))


def release(now=None, state=None, wait=False):
    """Clear a usage hold whose time has passed or that /override lifted, once. Of hooks releasing at the same moment, the
    one that gets the lock does it, and the rest skip or find it gone. guard.override waits for the lock. Never raises."""
    now = time.time() if now is None else now
    def over(flag):
        return flag and flag['reason'] == 'usage' and (now >= flag['until'] or lifted(state))
    try:
        if not over(read(state)):   # no lock for the common case, nothing to release
            return
        with locked(state, wait) as mine:
            flag = read(state)
            if mine and over(flag):
                let_go(flag, now, state)
    except Exception:
        pass


def hold_for_usage(resets_at, now=None, state=None):
    """guard.py at the hard 5-hour limit: set a usage hold that ends AFTER past `resets_at`, or WINDOW from now when the
    reset is not known. A hold that stands is left alone, and a user hold of any age is never touched. Says which hold
    stands, read under the lock: 'user' or 'usage', or False when none does, as while /override is on."""
    now = time.time() if now is None else now
    until = resets_at + AFTER if number(resets_at) and now < resets_at <= now + WINDOW else now + WINDOW
    with locked(state):
        flag = read(state)
        if flag and flag['reason'] == 'user':
            return 'user' if held(now, state) is not None else False
        if lifted(state):   # typed since guard.py looked
            return False
        if flag and now < flag['until']:
            return 'usage'
        if flag:
            let_go(flag, now, state)   # an earlier window's hold, not yet released
        write({'since': now, 'reason': 'usage', 'until': until}, state)
    return 'usage'


# The first line of a here-document that writes a .md file: `cat >` or `>>`, a quoted delimiter, nothing else on the line.
DOC = re.compile(r'''(?:cd (?:"[^"$`\\\n]*"|'[^'\n]*'|[\w./~+-]+) && )?'''
                 r'''cat >>? ?(?:"[^"$`\\\n]*\.md"|'[^'\n]*\.md'|[\w./~+-]+\.md) << ?(['"])(\w+)\1''')


def writes_doc(command):
    """Whether the whole command is one such here-document, so its body is only text: the first line that is the delimiter
    is the last line. handslevel.forges lets the same form through."""
    first, _, rest = command.partition('\n')
    found = DOC.fullmatch(first)
    if not found:
        return False
    lines = rest.removesuffix('\n').split('\n')
    return lines[-1] == found[2] and found[2] not in lines[:-1]


def forges(tool, args):
    """Whether a tool call (from an agent or a main chat) would set or clear the pause in the user's place (route.py refuses it).

    The first defence is that pause.py has no --pause: only route.py, on a typed /pause, sets the flag. This is the second layer.
    Bash or Monitor, in any letter case: a command that types /pause or /unpause into the user's hooks (burst.types_command), runs this
    script with --unpause, runs or imports the module (`-m pause`, `import os, pause`, `__import__`, importlib, runpy) or names
    the flag file. Reading stays free: searches (burst.searches) and one git commit -m pass, and so does writing a
    .md file by here-document (writes_doc). Other tools: a prompt that
    starts with /pause or /unpause, or a write aimed at the flag file, in any letter case, under any argument whose name ends in
    path. It refuses the known ways in, not every way: anything that runs as the user can write the file."""
    if not isinstance(args, dict):
        return False
    if tool in ('Bash', 'Monitor'):
        command = str(args.get('command'))
        if writes_doc(command):
            return False
        sys.path.insert(0, HERE)
        import burst
        def has(pattern):   # any letter case: macOS opens PAUSE.PY as pause.py
            return re.search(pattern, command, re.I)
        return bool((burst.types_command(command, '(?:un)?pause') or has(r'\bhold\.json\b')
                     or has(r'\b(?:import|from)\s+(?:[\w.]+\s*,\s*)*pause\b') or has(r'-m\s*pause\b')
                     or (has(r'__import__|importlib|import_module|runpy|run_path|run_module') and has(r'\bpause\b'))
                     or (has(r'\bpause\.py\b') and has(r'--(?:un)?pause\b')))
                    and not burst.PLAIN.fullmatch(command) and not burst.searches(command))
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
        for s in route.live(spawns):   # an agent the user stopped, and those under it, no longer run
            if (s.get('child') and not s.get('stopped') and isinstance(s.get('t'), (int, float))
                    and ref - s['t'] < route.RUN_TTL):
                n += 1
                chats.add(path)
    return n, len(chats)


def clock(epoch):
    return time.strftime('%H:%M', time.localtime(epoch))


def pause(now=None, state=None):
    """Set the flag; the reply for /pause."""
    now = time.time() if now is None else now
    taken = ''
    with locked(state):
        flag = held(now, state)
        if flag and flag['reason'] == 'user':
            begun = flag['since']
            return f'Already paused since {clock(begun)} ({int((now - begun) // 60)} min). Type /unpause to continue.'
        old = None if flag else read(state)
        if old and old['reason'] == 'usage':
            let_go(old, now, state)   # a usage hold past its time goes first, with its own shift
        begun = flag['since'] if flag else now
        n, m = running(begun, state)   # counted first: a crash here leaves nothing set
        try:
            write({'since': begun, 'reason': 'user'}, state)   # a usage hold that stands becomes the user's
        except OSError as e:
            return f'Could not pause ({type(e).__name__}). Nothing is held.'
        if flag:
            taken = f'The hold at {hard()}% usage is now yours, so it stays after the reset. '
    return (f'Paused {plural(n, "agent")} in {plural(m, "chat")}. {taken}Type /unpause in any chat that\'s free, or run '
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
    with locked(state):   # not at the same time as a usage hold's own release, so the records move once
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
        flag = read(state) or {}
        end = min(now, flag['until'] if flag.get('reason') == 'usage' else begun + LAPSE)   # it stopped holding there
        end = max(end, begun)
        try:
            n, m = running(begun, state)
            shift(begun, end, state)   # first, while the flag still holds: a SubagentStart in between is not aged by the gap
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.remove(flag_path(state))   # cleared whatever happened above: a crash leaves nothing held
    return f'Resumed {plural(n, "agent")} in {plural(m, "chat")} (paused {int((end - begun) // 60)} min).'


def hold(hook, state=None, sleep=time.sleep, clock=time.time):
    """Wait while the pause holds, when the call comes from a subagent. Any call, a main chat's too, then clears a usage
    hold past its time, so the release needs no subagent."""
    now = clock()
    if hook.get('agent_id'):
        while since(now, state) is not None:
            sleep(POLL)
            now = clock()
    release(now, state)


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
