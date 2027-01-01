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
CHARGED = 50      # percent of battery that ends a battery hold though the Mac is not on mains


def flag_path(state=None):
    return os.path.join(state or STATE, 'hold.json')   # not burst.py's file of the runs it stopped


def number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def read(state=None):
    """The flag as {'since', 'reason'[, 'until'][, 'unpaused'][, 'from_battery']}, or None when it is missing or bad. No
    reason means a user hold. 'unpaused' marks a battery hold the user cleared: it holds nothing and keeps the next one
    away until the Mac has been on mains or read charged. 'from_battery' marks a usage hold that took over a battery
    hold: past `until` it still waits for a shut Mac to be held, as that one would."""
    try:
        with open(flag_path(state)) as f:
            flag = json.load(f)
        t, reason, until = flag.get('since'), flag.get('reason', 'user'), flag.get('until')
        mark = {'unpaused': True} if flag.get('unpaused') is True else {}
    except (OSError, ValueError, AttributeError):
        return None
    if not number(t):
        return None
    if reason == 'user':
        return {'since': t, 'reason': 'user'}
    if reason == 'usage' and number(until) and t < until <= t + WINDOW + AFTER + AHEAD:
        taken = {'from_battery': True} if flag.get('from_battery') is True else {}
        return {'since': t, 'reason': 'usage', 'until': until, **mark, **taken}
    if reason == 'battery':
        return {'since': t, 'reason': 'battery', **mark}
    return None


def supply():
    """awake.supply(), or None when it cannot be asked: nothing is held for the battery."""
    try:
        sys.path.insert(0, HERE)
        import awake
        return awake.supply()
    except Exception:
        return None


def lifts(power):
    """Whether this reading of supply() ends a battery hold: on mains, or charged while nothing looked."""
    return bool(power) and (power[0] or power[1] >= CHARGED)


def draining():
    power = supply()
    return bool(power) and not lifts(power)


def below_floor():
    power = supply()
    if not power or power[0]:
        return False
    import awake
    return power[1] < awake.floor()


def lifted(state=None):
    """Whether the user's /override is on (burst.lifted): then no usage hold counts and none is set. A user hold stays."""
    try:
        sys.path.insert(0, HERE)
        import burst
        return bool(burst.lifted(state or STATE))
    except Exception:
        return False


@contextlib.contextmanager
def sheltered(wait=False):
    """Give whether work that a battery hold held may go on without the Mac sleeping under it (awake.ready). With `wait`
    the root helper gets its time first, so never under a lock. It fails open, like the pause."""
    try:
        sys.path.insert(0, HERE)
        import awake
    except Exception:
        yield True
        return
    if wait:
        with awake.ready() as may:
            yield may
    else:
        yield not awake.exposed()


def held(now=None, state=None):
    """The flag while it holds, else None: nothing set, a bad flag, a lapsed user hold, a usage hold past `until` or
    lifted by /override, or a battery hold that was unpaused, or is on mains or reads charged with no shut Mac left to
    sleep under the work. A battery hold never lapses, nor does a usage hold past `until` that took one over: it goes
    once no shut Mac is left to sleep under the work."""
    now = time.time() if now is None else now
    flag = read(state)
    if not flag or flag['since'] > now + AHEAD:
        return None
    if flag['reason'] == 'battery':
        if flag.get('unpaused'):
            return None
        if draining():
            return flag
        with sheltered() as may:
            return None if may else flag
    if flag.get('from_battery') and now >= flag['until'] and not lifted(state):
        with sheltered() as may:
            return None if may else flag
    if flag['since'] < now - LAPSE or flag['reason'] == 'usage' and (now >= flag['until'] or lifted(state)):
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
    """How a hold reads: 'paused by you since HH:MM', 'paused at 95% usage until HH:MM' or
    'paused on low battery since HH:MM'."""
    if flag['reason'] == 'usage':
        return f'paused at {hard()}% usage until {clock(flag["until"])}'
    if flag['reason'] == 'battery':
        return f'paused on low battery since {clock(flag["since"])}'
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


def remember(since, until):
    """The length of a battery hold that ends, so the time under it is not taken for silence (awake.silent_from)."""
    try:
        sys.path.insert(0, HERE)
        import awake
        awake.remember({'since': since, 'until': until, 'battery': True})
    except Exception:
        pass


def let_go(flag, now, state=None):
    """Clear a usage or battery hold, with the lock held: the spawn records move forward by the time it held, as on
    /unpause, and the flag goes even if that fails. The mark of an unpaused battery hold held nothing, and a usage hold
    that carries it leaves it behind."""
    battery_hold = flag['reason'] == 'battery'
    open_ended = battery_hold or flag.get('from_battery')   # held until now, not only until `until`
    try:
        if not (battery_hold and flag.get('unpaused')):
            end = max(flag['since'], now if open_ended else min(now, flag['until']))
            shift(flag['since'], end, state)
            if open_ended:
                remember(flag['since'], end)
    finally:
        if flag.get('unpaused') and not battery_hold:
            write({'since': now, 'reason': 'battery', 'unpaused': True}, state)
        else:
            with contextlib.suppress(FileNotFoundError):
                os.remove(flag_path(state))


def release(now=None, state=None, wait=False, shelter=False):
    """Clear a usage hold whose time has passed or that /override lifted, once. Of hooks releasing at the same moment, the
    one that gets the lock does it, and the rest skip or find it gone. guard.override waits for the lock. One that took
    over a battery hold goes by its time only once a shut Mac is held (sheltered), and only with `shelter` does this wait
    for that. Never raises."""
    now = time.time() if now is None else now
    def over(flag):
        return flag and flag['reason'] == 'usage' and (now >= flag['until'] or lifted(state))
    try:
        flag = read(state)
        if not over(flag):   # no lock for the common case, nothing to release
            return
        gated = flag.get('from_battery') and not lifted(state)
        with sheltered(shelter) if gated else contextlib.nullcontext(True) as may:
            if not may:
                return
            with locked(state, wait) as mine:
                flag = read(state)
                if mine and over(flag):
                    let_go(flag, now, state)
    except Exception:
        pass


def battery(now=None, state=None, live=False, wait=False):
    """Set or lift the battery hold. On mains, charged, or with a battery that cannot be read, it lifts, and only mains or
    a charge clears the mark of an unpaused one. With `live` jobs and the battery under its floor it is set, unless
    another hold stands. A user's /pause is never set, changed or lifted here. A shut Mac must be held before it lifts
    (sheltered), and only with `wait` does this wait for that. Never raises."""
    now = time.time() if now is None else now
    try:
        flag = read(state)
        kind = (flag or {}).get('reason')
        if kind != 'battery' and not live and not (flag or {}).get('unpaused'):   # nothing to lift or set: no reading
            return
        power = supply()
        ends = lifts(power)
        if kind == 'battery' and (ends or not power and not flag.get('unpaused')):
            mark = flag.get('unpaused')   # it holds nothing back, so nothing waits for its end
            with contextlib.nullcontext(True) if mark else sheltered(wait) as may:
                if may:
                    with locked(state):
                        flag = read(state)
                        if flag and flag['reason'] == 'battery':
                            let_go(flag, now, state)
        elif ends and (flag or {}).get('unpaused'):
            with locked(state):
                flag = read(state)
                if flag and flag.pop('unpaused', None):
                    write(flag, state)
        elif live and kind != 'battery' and below_floor():
            with locked(state):
                if held(now, state) is None:
                    flag = read(state)
                    if flag and flag['reason'] == 'usage':
                        let_go(flag, now, state)
                        flag = read(state)
                    if not flag or flag['reason'] != 'battery':
                        write({'since': now, 'reason': 'battery'}, state)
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
        if flag and flag['reason'] == 'usage' and now < flag['until']:
            return 'usage'
        mark = {'unpaused': True} if flag and flag.get('unpaused') else {}
        taken = {}
        if flag:   # an earlier window's hold not yet released, or a battery hold, which the usage hold takes over
            if flag.get('from_battery') or flag['reason'] == 'battery' and not mark:
                taken = {'from_battery': True}
            let_go(flag, now, state)
        write({'since': now, 'reason': 'usage', 'until': until, **mark, **taken}, state)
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


# Reading and searching, for forges() alone: burst.searches, which the other guards share, with a few more read-only forms.
# A word may hold * or ?. In double quotes \$ and \` are one typed character, so nothing expands. /dev/null takes output.
_PART = r"""(?:[\w./:=,@%+~*?-]|'[^']*'|"(?:[^"$`\\!]|\\[^!\n])*")"""
_STEP = re.compile(r'[ \t]+|(?P<end>&&|\|\||\|(?!&)|;|\n)|(?:2>&1|[12]?> ?/dev/null)(?![^\s;&|])'
                   rf'|(?P<word>(?![=~]){_PART}+|~/{_PART}*)', re.ASCII)
_PRINTS = {'echo', 'true', 'nl', 'cut', 'tr', 'stat', 'jq'}   # none of their options writes a file or starts a program
_PLAIN_GLOB = {'grep', 'cat', 'head', 'tail', 'ls', 'wc'}    # nor do these, so a file a glob names like an option is safe
_ADDRESS = r'(?:\d+|\$|/(?:[^/\\\[\n]|\\.)*/)'
_PRINT = rf'{_ADDRESS}(?:,{_ADDRESS})?p'
_SED = re.compile(rf'{_PRINT}(?:; ?{_PRINT})*', re.ASCII)   # a sed script that only prints lines
_FIND = {'-name', '-iname', '-path', '-type', '-maxdepth', '-mindepth', '-newer', '-mtime', '-size', '-not', '-o', '-a', '-print'}
_SORT = re.compile(r'-[bdfghinruVz]*(?:[kt].*)?', re.ASCII)   # no -o, --output or --compress-program


def _only_reads(words):
    """Whether one step, its quotes taken off, starts no program and writes nothing."""
    name, rest = words[0], words[1:]
    options = [w for w in rest if w[:1] == '-']
    if name in _PRINTS:
        return True
    if name == 'sed':
        script = rest[1] if rest[:1] == ['-n'] and len(rest) > 1 else ''   # \\ is left out: in double quotes sed gets one \
        return bool(_SED.fullmatch(script)) and '\\\\' not in script and not any(w[:1] == '-' for w in rest[2:])
    if name == 'sort':
        return all(map(_SORT.fullmatch, options))
    if name == 'uniq':   # a second file name is written; after a lone - or --, one may start with a dash
        return len(options) == len(rest) and not {'-', '--'} & set(rest)
    if name == 'find':   # once the options start, a bare word is the value of the one before it
        first = next((i for i, w in enumerate(rest) if w[:1] == '-'), len(rest))
        return all(rest[i] in _FIND if rest[i][:1] == '-' else rest[i - 1] in _FIND - {'-not', '-o', '-a', '-print'}
                   for i in range(first, len(rest)))
    if name == 'git':
        rest = rest[1:] if rest[:1] == ['--no-pager'] else rest
        rest = rest[2:] if rest[:1] == ['-C'] else rest
        if rest[:1] in (['blame'], ['ls-files']):
            words = ['git', 'log', *rest[1:]]   # the same options write or run, so judged as git log
    import burst
    return burst._reads(words)


def _fixed(words):
    """How many leading words of a step must hold no unquoted * or ?: through a sed script, or the git subcommand."""
    if words[0] == 'sed':   # sed -n script
        return 3
    if words[0] != 'git':
        return 0
    at = 1 + (words[1:2] == ['--no-pager'])
    return at + (2 if words[at:at + 1] == ['-C'] else 0) + 1


def reads(command):
    """Whether the whole command only reads and prints, so naming the flag or the commands in it does nothing."""
    import burst, handslevel
    if len(command) > handslevel.LOOK_CAP:
        return False
    steps, at = [([], [])], 0   # each step: its words, and the places of those with an unquoted * or ?
    while at < len(command):
        m = _STEP.match(command, at)
        if not m:
            return False
        if m['end']:
            steps.append(([], []))
        elif m['word']:
            word = burst._QUOTED.sub(lambda q: q[2] if q[1] is None else q[1], m['word'])
            steps[-1][0].append(word)
            if re.search(r'[*?]', burst._QUOTED.sub('', m['word'])):
                steps[-1][1].append(len(steps[-1][0]) - 1)
        at = m.end()
    steps = [s for s in steps if s[0]]
    return (any(words[0] != 'cd' for words, _ in steps)
            and all(_only_reads(words) and (words[0] in _PLAIN_GLOB
                                            or not any(i < _fixed(words) or words[i][:1] in '-*?' for i in globs))
                    for words, globs in steps))


def forges(tool, args):
    """Whether a tool call (from an agent or a main chat) would set or clear the pause in the user's place (route.py refuses it).

    The first defence is that pause.py has no --pause: only route.py, on a typed /pause, sets the flag. This is the second layer.
    Bash or Monitor, in any letter case: a command that types /pause or /unpause into the user's hooks (burst.types_command), runs this
    script with --unpause, runs or imports the module (`-m pause`, `import os, pause`, `__import__`, importlib, runpy) or names
    the flag file. Reading stays free: what reads() proves read-only and one git commit -m pass, and so does writing a
    .md file by here-document (writes_doc). Read, Grep, Glob and LSP always pass. Other tools: a prompt that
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
                    and not burst.PLAIN.fullmatch(command) and not reads(command))
    if tool in ('Read', 'Grep', 'Glob', 'LSP'):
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
        elif flag and flag['reason'] == 'battery':
            let_go(flag, now, state)   # its time is moved on here, and the user's begins now, so it does not lapse early
            taken = 'The battery hold is now yours, so it stays after power is back. '
        begun = flag['since'] if flag and flag['reason'] == 'usage' else now
        n, m = running(begun, state)   # counted first: a crash here leaves nothing set
        try:
            write({'since': begun, 'reason': 'user'}, state)   # a usage hold that stands becomes the user's
        except OSError as e:
            return f'Could not pause ({type(e).__name__}). Nothing is held.'
        if flag and flag['reason'] == 'usage':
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
        flag = read(state) or {}
        if flag.get('reason') == 'battery' and flag.get('unpaused'):
            return 'Nothing is paused.'
        if isinstance(begun, bool) or not isinstance(begun, (int, float)) or begun > now + AHEAD:
            with contextlib.suppress(FileNotFoundError):
                os.remove(flag_path(state))
            return 'Nothing was paused (the flag was unreadable); it is cleared.'
        begun = min(begun, now)
        kind = flag.get('reason')
        end = min(now, flag['until'] if kind == 'usage' else now if kind == 'battery' else begun + LAPSE)   # it stopped there
        end = max(end, begun)
        try:
            n, m = running(begun, state)
            shift(begun, end, state)   # first, while the flag still holds: a SubagentStart in between is not aged by the gap
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.remove(flag_path(state))   # cleared whatever happened above: a crash leaves nothing held
        if kind == 'battery':
            remember(begun, end)
        # the mark: this battery hold, or one that is due now, stays away until the Mac is on mains or charged
        if draining() and (kind == 'battery' or flag.get('unpaused') or below_floor()):
            write({'since': now, 'reason': 'battery', 'unpaused': True}, state)
    return f'Resumed {plural(n, "agent")} in {plural(m, "chat")} (paused {int((end - begun) // 60)} min).'


def hold(hook, state=None, sleep=time.sleep, clock=time.time):
    """Wait while the pause holds, when the call comes from a subagent, which is a live job, so a low battery sets the
    hold here too. Any call, a main chat's too, then clears a usage hold past its time or a battery hold on mains, so the
    release needs no subagent. A hold that still stands after LAPSE of waiting denies the call: a hook that reaches its
    timeout (install.py) lets the call through."""
    now = begun = clock()
    sub = bool(hook.get('agent_id'))   # only a subagent waits for a shut Mac to be held: a main chat's call goes on
    if sub:
        battery(now, state, live=True, wait=True)
        while since(now, state) is not None:
            if now - begun >= LAPSE:
                print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                      'permissionDecisionReason': f'The harness is {words(read(state))}. This call did not run. '
                                                  'Send it again to keep waiting.'}}))
                break
            sleep(POLL)
            now = clock()
            release(now, state, shelter=True)
            battery(now, state, live=True, wait=True)
    release(now, state, shelter=sub)
    battery(now, state, wait=sub)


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
