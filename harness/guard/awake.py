#!/usr/bin/env python3
"""Keep the Mac awake while a turn or background work of any chat or the queue is live (docs/specs/keep-awake.md).

  awake.py            the async UserPromptSubmit, Stop, StopFailure and SubagentStart hook, and the Interrupt hook (Claude
                      Code ignores async there): its JSON on stdin, prints nothing, always exits 0
  awake.py --check    what a command job of cq runs when its command has ended
  awake.py --wait NAME COMMAND...
                      what a command job of cq starts as: it waits for power, then becomes the command
  awake_tool.py       the async PostToolUse and PostToolUseFailure hook. It calls check() only when no young hold is there

check() works out what is live and then starts, renews or ends one `caffeinate -i -t 600`. Nothing stays behind to watch
it: the next hook or queue tick looks again, and the time cap ends a hold that nobody renews. Each hold writes its own
pid as a file in state/awake/ before it becomes caffeinate, so a killed script leaves none unrecorded. Off a Mac, or
without caffeinate, all of this does nothing. System tools are called by full path, since the scheduler's PATH is short."""
import collections, contextlib, glob, json, os, re, shutil, signal, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import burst, guard, pause, route, usage
from awake_tool import RENEW   # a hold this old is replaced at the next check

CAP = 600        # seconds a hold lasts when nothing renews it
CONFIRM = 2      # seconds a new hold gets to show up
LOW = 20         # percent of battery under which the Mac may always sleep
FLOOR_SHUT = 35  # percent of battery under which jobs are paused, with the lid closed
FLOOR_OPEN = 25  # the same with it open
GRACE = 300      # seconds the Mac is still held after a battery hold begins, so that calls in flight can finish and save
GRACE_UNDER = 5  # percent under the floor at which it may sleep within them
START = 40       # percent of battery under which no queued job starts
WAITS_POWER = 'waits for power'
SETTLE = 15      # seconds the helper gets to hold a shut Mac before work goes on waiting
SETTLE_FAKED = 5
AHEAD = 360      # minutes within which a scheduled wake-up counts as a wait
LONGEST = pause.WINDOW + pause.AFTER + pause.AHEAD   # seconds a usage hold can last, as pause.read has it
SNAP = 'shell-snapshots/snapshot-'   # in the command of every shell that Claude Code starts
KEPT = ('workflow', 'teammate')      # the listed tasks that neither the process list nor a spawn log can ever show
OVER = {'completed', 'failed', 'killed', 'stopped', 'cancelled'}
Proc = collections.namedtuple('Proc', 'ppid start stat command')
Lid = collections.namedtuple('Lid', 'helper held heartbeat')


def clock():
    return time.time()


def binary():
    """The caffeinate to use, or None: do nothing at all. A test that names no stand-in never gets the real one."""
    if sys.platform != 'darwin':
        return None
    own = os.environ.get('CLAUDE_AWAKE_BIN')
    if own and os.access(own, os.X_OK):
        return own
    if any(os.environ.get(k) for k in ('CLAUDE_GUARD_STATE', 'CLAUDE_GUARD_QUEUE', 'CLAUDE_GUARD_PS')):
        return None
    return shutil.which('/usr/bin/caffeinate')


def folder(*rest):
    return os.path.join(usage.STATE, 'awake', *rest)


def modified(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


# --- what the machine says

def processes():
    fake = os.environ.get('CLAUDE_AWAKE_PS')
    if fake:
        with open(fake) as f:
            out = f.read()
    elif os.environ.get('CLAUDE_GUARD_PS'):
        return {}
    else:
        out = subprocess.run(['/bin/ps', '-axww', '-o', 'pid=,ppid=,etime=,stat=,command='], capture_output=True, text=True,
                             errors='replace', timeout=5, check=True).stdout
    now, rows = time.time(), (line.split(None, 4) for line in out.splitlines())
    return {int(r[0]): Proc(int(r[1]), now - burst.seconds(r[2]), r[3], r[4]) for r in rows if len(r) == 5}


def under(table, tops):
    """These processes and all below them."""
    kids, found, todo = collections.defaultdict(list), set(), list(tops)
    for pid, p in table.items():
        kids[p.ppid].append(pid)
    while todo:
        pid = todo.pop()
        if pid not in found:
            found.add(pid)
            todo += kids[pid]
    return found


def opened(pids, what):
    """{pid: the path of one descriptor}: '1' is standard output, 'cwd' the working folder."""
    if not pids:
        return {}
    out = subprocess.run(['/usr/sbin/lsof', '-a', '-d', what, '-Fn', '-p', ','.join(map(str, pids))], capture_output=True,
                         text=True, errors='replace', timeout=5).stdout
    found, pid = {}, None
    for line in out.splitlines():
        if line[:1] == 'p':
            pid = int(line[1:])
        elif line[:1] == 'n':
            found[pid] = line[1:]
    return found


def outputs(pids):
    """{pid: the file its standard output goes to}. A device such as /dev/null changes for others too."""
    return {pid: path for pid, path in opened(pids, '1').items() if os.path.isfile(path)}


def pmset(what):
    """`pmset -g <what>`, or '' if it cannot be read."""
    try:
        return subprocess.run([os.environ.get('CLAUDE_AWAKE_PMSET') or '/usr/bin/pmset', '-g', what], capture_output=True,
                              text=True, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return ''


_kept = None   # the reading of the check or line going on


@contextlib.contextmanager
def one_reading():
    """Under this the battery is read once, however often it is asked for."""
    global _kept
    _kept = []
    try:
        yield
    finally:
        _kept = None


def power():
    """(on mains, percent of battery or None)."""
    if _kept:
        return _kept[0]
    text = pmset('batt')
    percent = re.search(r'(\d+)%', text)
    now = "'AC Power'" in text, int(percent.group(1)) if percent else None
    if _kept is not None:
        _kept.append(now)
    return now


def supply():
    """(on mains, percent of battery), or None: not a Mac, no battery or it cannot be read, so nothing is held for it.
    A test that names no stand-in never reads the real one."""
    if sys.platform != 'darwin' or not os.environ.get('CLAUDE_AWAKE_PMSET') and any(
            os.environ.get(k) for k in ('CLAUDE_GUARD_STATE', 'CLAUDE_GUARD_QUEUE', 'CLAUDE_GUARD_PS')):
        return None
    mains, percent = power()
    return None if percent is None else (mains, percent)


def clamshell():
    """What ioreg says about the lid, or '': there is none to look at or it cannot be read."""
    if not lid():
        return ''
    fake = os.environ.get('CLAUDE_LID_FAKES')
    try:
        return subprocess.run([os.path.join(fake, 'ioreg') if fake else '/usr/sbin/ioreg', '-r', '-k', 'AppleClamshellState',
                               '-d', '4'], capture_output=True, text=True, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return ''


def said_yes(words, key):
    return bool(re.search(rf'"{key}"\s*=\s*Yes', words))


def floor():
    """The percent of battery under which jobs are paused. A lid that cannot be read counts as open."""
    return FLOOR_SHUT if said_yes(clamshell(), 'AppleClamshellState') else FLOOR_OPEN


def starved():
    """Whether no queued job may start: on battery under START."""
    now = supply()
    return bool(now) and not now[0] and now[1] < START


# --- the hold. Callers of start() and end() have the lock

def ours(pids):
    """Which of these recorded pids are holds of ours: the command is ours and began when its file was written."""
    if not pids:
        return set()
    out = subprocess.run(['/bin/ps', '-ww', '-o', 'pid=,etime=,command=', '-p', ','.join(map(str, pids))], capture_output=True,
                         text=True, errors='replace', timeout=5).stdout
    rows = [line.split(None, 2) for line in out.splitlines()]
    return {int(r[0]) for r in rows if len(r) == 3 and r[2].rstrip().endswith(f'{binary()} -i -t {CAP}')
            and abs(time.time() - burst.seconds(r[1]) - modified(folder(r[0]))) < 5}


def recorded():
    return [int(name) for name in (os.listdir(folder()) if os.path.isdir(folder()) else []) if name.isdigit()]


def holds():
    """The pids of our holds that run, newest first."""
    return sorted(ours(recorded()), key=lambda pid: modified(folder(str(pid))), reverse=True)


def end(pid):
    if pid in ours([pid]):
        with contextlib.suppress(OSError):
            os.kill(pid, 15)
    forget(pid)


def forget(pid):
    with contextlib.suppress(OSError):
        os.remove(folder(str(pid)))
    with contextlib.suppress(OSError):
        os.waitpid(pid, os.WNOHANG)   # one that this process started leaves no zombie


def start(caffeinate):
    """A new hold, once the system lists it. None if it does not show up in time, and then it is ended again."""
    run = subprocess.Popen(['/bin/sh', '-c', f': > "$0/$$"; exec "$1" -i -t {CAP}', folder(), caffeinate], start_new_session=True,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    until = time.monotonic() + CONFIRM
    while time.monotonic() < until and run.poll() is None:
        if run.pid in ours([run.pid]):
            listed = pmset('assertions')
            if not listed or f'pid {run.pid}(' in listed:
                run.returncode = 0   # left running on purpose, so Python need not warn; forget() reaps it
                return run.pid
        time.sleep(.02)
    run.kill()
    run.wait()
    forget(run.pid)
    return None


def act(caffeinate, hold):
    """Bring the holds in line: one that is young enough, or none. A new one is up before the old one goes."""
    going = holds()
    for pid in going[1:]:   # first, so that a script killed in a handover never leaves more than two
        end(pid)
    del going[1:]
    for pid in set(recorded()) - set(going):
        if time.time() - modified(folder(str(pid))) > 5:   # younger: it may be about to become caffeinate
            forget(pid)
    keep = going[:1] if hold else []
    if hold and (not going or time.time() - modified(folder(str(going[0]))) >= RENEW):
        new = start(caffeinate)
        keep = [new] if new else keep
    for pid in going:
        if pid not in keep:
            end(pid)


# --- the chats

def load(path):
    try:
        with open(path) as f:
            value = json.load(f)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, RecursionError):   # nested too deep is broken too
        return {}


def sessions(table):
    """({pid: its sessions file's content} of the chats that run, whether this Claude Code lists its chats at all)."""
    top = os.path.join(route.config_dir(), 'sessions')
    found = {}
    for told in map(load, glob.glob(os.path.join(glob.escape(top), '*.json'))):
        pid, at, sid = told.get('pid'), told.get('startedAt'), told.get('sessionId')
        if not (isinstance(pid, int) and isinstance(sid, str) and pid in table and usage.number(at)):
            continue
        if table[pid].start <= at / 1000 + 5:   # else the pid was used again
            found[pid] = told
    return found, os.path.isdir(top)


def owner(table, listed):
    """The claude process above this hook."""
    pid = os.getppid()
    while pid in table:
        if pid in listed or burst.claude_args(table[pid].command) is not None:
            return pid
        pid = table[pid].ppid
    return None


def runs_on(chat, table):
    p = table.get(chat.get('pid')) if isinstance(chat.get('pid'), int) else None
    return bool(p) and usage.number(chat.get('start')) and abs(p.start - chat['start']) < 5


def saved(table):
    """The chats as their last Stop left them, without those that are gone and whatever in a record makes no sense."""
    def listed(chat, key):
        return chat[key] if isinstance(chat.get(key), list) else []
    return {sid: {**chat, 'folder': str(chat.get('folder') or ''), 'crons': listed(chat, 'crons'),
                  'tasks': [t for t in listed(chat, 'tasks') if isinstance(t, dict) and t.get('type') in KEPT]}
            for sid, chat in load(folder('chats.json')).items() if isinstance(chat, dict) and usage.number(chat.get('at'))
            and (runs_on(chat, table) if chat.get('pid') else clock() - chat['at'] < 86400)}


def tasks(stop):
    """The background tasks a hook's input lists that still go on."""
    listed = stop.get('background_tasks')
    return [t for t in (listed if isinstance(listed, list) else []) if isinstance(t, dict) and t.get('status') not in OVER]


def note(chats, stop, pid, table):
    """Put a Stop on record, with only those tasks that no later look could see for itself. What it lists holds for
    its whole process, so an earlier session there (/clear) keeps no list."""
    for chat in chats.values():
        if pid and chat.get('pid') == pid:
            chat.update(tasks=[], crons=[])
    crons = stop.get('session_crons')
    chats[stop['session_id']] = {
        'pid': pid, 'start': table[pid].start if pid else None, 'at': clock(),
        'folder': os.path.splitext(str(stop.get('transcript_path') or ''))[0],
        'tasks': [{'type': kind} for kind in KEPT for t in tasks(stop) if t.get('type') == kind],
        'crons': [c.get('schedule') for c in (crons if isinstance(crons, list) else []) if isinstance(c, dict)]}


def newest(top, end=''):
    """When a file under this folder, with this ending, last changed."""
    return max([modified(os.path.join(at, f)) for at, _, files in os.walk(top) for f in files if f.endswith(end)], default=0)


def last_write(chat):
    """When anything under the chat's subagents folder last changed."""
    return newest(os.path.join(chat['folder'], 'subagents')) if chat.get('folder') else 0


def is_probe(command):
    """Whether this is the harness's own reading of the plan usage (usage.py). The process list has lost the quotes, so
    any other word after /usage means a prompt that only begins with it."""
    words = burst.claude_args(command) or []
    return words[:2] == ['-p', '/usage'] and (len(words) == 2 or words[2].startswith('-'))


def last_hold(now):
    """{'since', 'until'} of the usage hold that stands or was the last one, else None. Its flag goes at the first tool
    call after the lift, so check() keeps a copy. One lifted early ends at the first look that finds it over."""
    flag, kept = pause.read(usage.STATE) or {}, load(folder('paused.json'))
    if flag.get('reason') == 'battery' and not flag.get('unpaused') and flag['since'] <= now:
        return {'since': flag['since'], 'until': now, 'battery': True}   # no end of its own, so no limit on its length
    stands = (pause.held(now, usage.STATE) or {}).get('reason') == 'usage'
    if flag.get('reason') == 'usage' and (stands or kept.get('since') != flag['since']):
        kept = flag
    since, until = kept.get('since'), kept.get('until')
    if not (usage.number(since) and usage.number(until)):
        return None
    until = until if stands else min(until, now)
    if kept.get('battery'):
        return {'since': since, 'until': until, 'battery': True} if until > since else None
    return {'since': since, 'until': until} if 0 < until - since <= LONGEST else None


def remember(hold):
    """Keep that copy. If it is lost, the time under the hold counts as silence, and nothing else changes."""
    path = folder('paused.json')
    if hold and hold != load(path):
        with contextlib.suppress(OSError):
            os.makedirs(folder(), exist_ok=True)
            with open(folder('paused.tmp'), 'w') as f:
                json.dump(hold, f)
            os.replace(folder('paused.tmp'), path)


def silent_from(now):
    """The time to measure silence back from: now less the time under the last usage or battery hold. While one stands, that is the
    time it began. An hour after the lift it is now again: what is still silent then waits for nothing."""
    hold = last_hold(now)
    if not hold:
        return now
    until = min(hold['until'], now)
    return now - (until - hold['since']) if now - until < route.RUN_TTL else now


def turns(ref, table, listed, skip, prompted, notes):
    """(how many turns of open chats are live, the pids of all chats in a turn). A turn is a chat whose sessions file says
    busy, or the one whose prompt was just sent (`prompted`). `ref` is silent_from(). A usage probe is no turn."""
    live, busy = 0, set()
    for pid, told in listed.items():
        sid = told['sessionId']
        if pid in skip or 'T' in table[pid].stat or not (told.get('status') == 'busy' or sid == prompted):
            continue
        if is_probe(table[pid].command):
            continue
        busy.add(pid)
        top = os.path.join(glob.escape(os.path.join(route.config_dir(), 'projects')), '*', glob.escape(sid))
        at = told.get('statusUpdatedAt')
        wrote = max([at / 1000 if usage.number(at) else 0, *map(modified, glob.glob(top + '.jsonl')),
                     *map(newest, glob.glob(os.path.join(top, 'subagents')))])
        if sid == prompted or ref - wrote < route.RUN_TTL:
            live += 1
        else:
            notes.append('a turn shows no progress for an hour')
    return live, busy


def values(text, low, high):
    """The numbers one field of a cron expression stands for."""
    found = set()
    for part in text.split(','):
        span, _, step = part.partition('/')
        first, _, last = (f'{low}-{high}' if span == '*' else span).partition('-')
        found.update(range(int(first), int(last or (high if step else first)) + 1, int(step or 1)))
    return found


def due(schedule, now):
    """Whether a cron expression comes up within AHEAD minutes, in local time."""
    try:
        minute, hour, day, month, weekday = schedule.split()
        minutes, hours, days, months = values(minute, 0, 59), values(hour, 0, 23), values(day, 1, 31), values(month, 1, 12)
        weekdays = {d % 7 for d in values(weekday, 0, 7)}
    except (ValueError, AttributeError):
        return False
    for ahead in range(1, AHEAD + 1):
        t = time.localtime((now // 60 + ahead) * 60)
        by_day, by_weekday = t.tm_mday in days, (t.tm_wday + 1) % 7 in weekdays
        either = day[0] != '*' and weekday[0] != '*'   # cron takes either one when both are given
        if t.tm_min in minutes and t.tm_hour in hours and t.tm_mon in months and (
                by_day or by_weekday if either else by_day and by_weekday):
            return True
    return False


# --- what is live: (kind, whether it only waits for the usage reset). `notes` gets a line for what does not count

def queued(now, notes):
    """The live jobs, the pids of the commands that run (each has its own caffeinate) and of those that wait for power."""
    cq = guard.load_cq()
    found, commands, waiting = [], [], []
    with open(os.devnull, 'w') as null, contextlib.redirect_stderr(null):
        jobs = cq.jobs()
    ticking = any(job['status'] == 'running' for job in jobs) and cq.ticking()
    data, override, tick, low = usage.cached(), burst.lifted(), modified(folder('tick')), starved()
    for job in jobs:
        name, since, done = job['name'], job['created'], cq.path(job['name'], 'exit')
        if job['status'] == 'running' and ticking:
            found.append(('queued job', False))
            continue
        if job['status'] not in ('waiting', 'running'):
            continue
        if job['command']:
            if not os.path.exists(done) and job['pid'] and cq.alive(job['pid']):
                if job.get('problem') == WAITS_POWER:
                    waiting.append(job['pid'])
                    notes.append(f'job {name} waits ({WAITS_POWER})')
                else:
                    commands.append(job['pid'])
                continue
            since = max(since, modified(done))
        elif job['after']:
            if not os.path.exists(job['after']):
                continue
            since = max(since, modified(job['after']))
        problem = job.get('problem')
        problem = WAITS_POWER if low else None if problem == WAITS_POWER else problem
        if problem:
            notes.append(f'job {name} waits ({problem})')
        elif now - max(since, tick) >= route.RUN_TTL:
            notes.append(f'job {name} is stuck, no queue tick for an hour')
        elif data is None and now - since >= route.RUN_TTL:
            notes.append(f'job {name} is stuck, usage cannot be read')
        elif not override and usage.percent(data, 'week') >= cq.START_BELOW['week']:
            notes.append(f'job {name} waits for the weekly limit')
        else:
            found.append(('queued job', not override and bool(
                usage.percent(data, 'session') >= cq.START_BELOW['session'] or burst.tripped())))
    return found, commands, waiting


def agents(ref, is_open, notes):
    """(the subagents that run in open chats, the ids of all that started and did not stop). `ref` is silent_from(). When
    the flag of a usage hold goes, the router's start times move on by its length, so `ref` fits them only before that."""
    flagged = (pause.read(usage.STATE) or {}).get('reason') in ('usage', 'battery')
    found = [s for s in burst.subagents() if is_open(s['sid'])]
    seen = {(s['sid'], s.get('child'), s['t']) for s in found}
    for s in (started := [s for s in burst.subagents(within=route.IDLE_LOG) if is_open(s['sid'])]):
        if (s['sid'], s['child'], s['t']) in seen:
            continue
        if flagged and route.running(s, ref) or route.busy_on(s, [x for x in started if x['sid'] == s['sid']], ref):
            found.append(s)
        else:
            notes.append(f'agent "{route.names([s])}" shows no progress for an hour')
    return found, {s.get('child') for s in found + started}


def shells(now, table, chats, skip, notes):
    """(the live background shells of open chats, {pid: its chat's pid} of all that run). A command goes on under a usage
    hold, so its silence there is real and counts."""
    tops = {}
    for pid, p in table.items():
        if SNAP in p.command and pid not in skip and pid not in chats:
            up = p.ppid
            while up in table and up not in chats and SNAP not in table[up].command:
                up = table[up].ppid
            if up in chats:
                tops[pid] = up
    live = [pid for pid in tops if now - table[pid].start < route.RUN_TTL]
    old = [pid for pid in tops if pid not in live]
    try:
        files = outputs(sorted(under(table, old)))
    except (OSError, ValueError, subprocess.SubprocessError) as e:   # those that are live by age alone stay live
        notes.append(f'the output of older background shells could not be read ({type(e).__name__})')
        return live, tops
    for pid in old:
        if any(now - modified(files[p]) < route.RUN_TTL for p in under(table, [pid]) if p in files):
            live.append(pid)
        else:
            notes.append('a background shell has had no output for an hour')
    return live, tops


def headless(now, ref, table, skip, notes):
    """The `claude -p` runs that are live: younger than route.RUN_TTL, or with a transcript of their folder that still
    changes. For each, whether only the time under a usage hold makes it so. `ref` is silent_from()."""
    runs = [pid for pid, p in table.items() if pid not in skip and 'T' not in p.stat and burst.is_headless(p.command)]
    old = [pid for pid in runs if now - table[pid].start >= route.RUN_TTL]
    live = [False] * (len(runs) - len(old))
    try:
        at = opened(old, 'cwd')
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        notes.append(f'the folder of older headless runs could not be read ({type(e).__name__})')
        return live
    for pid in old:   # Claude Code names a project's folder after its path
        project = re.sub('[^a-zA-Z0-9]', '-', at.get(pid, ''))
        wrote = max(table[pid].start, newest(os.path.join(route.config_dir(), 'projects', project), '.jsonl') if project else 0)
        if ref - wrote < route.RUN_TTL:
            live.append(now - wrote >= route.RUN_TTL)
        else:
            notes.append('a headless run shows no progress for an hour')
    return live


def look(hook=None):
    """(what is live, why other work does not count, how many commands of the queue hold the Mac themselves). `hook` is a
    hook's input. Only a Stop lists the chat's tasks, so only a Stop is put on record."""
    now, table, notes = clock(), processes(), []

    def part(empty, work, *args):
        """One part that fails must not hide the others."""
        try:
            return work(*args)
        except Exception as e:
            notes.append(f'{getattr(work, "__name__", "a part")} could not be read ({type(e).__name__})')
            return empty
    listed, known = sessions(table)
    chats, own = saved(table), None
    told = hook if isinstance(hook, dict) and isinstance(hook.get('session_id'), str) else {}
    event = told.get('hook_event_name')
    if told:
        own = owner(table, listed)
    if event == 'Stop':
        note(chats, told, own, table)
        tmp = folder('chats.tmp')
        with open(tmp, 'w') as f:
            json.dump(chats, f)
        os.replace(tmp, folder('chats.json'))
    recorded_pids = {chat['pid'] for chat in chats.values() if runs_on(chat, table)}
    pids = set(listed) | recorded_pids
    if not known:
        pids |= {pid for pid, p in table.items() if burst.claude_args(p.command) is not None}
    open_sids = {told['sessionId'] for told in listed.values()} | {sid for sid, chat in chats.items() if runs_on(chat, table)}

    def is_open(sid):
        return not known or sid in open_sids
    flag = pause.held(now, usage.STATE)
    by_user, for_usage = (bool(flag) and flag['reason'] == reason for reason in ('user', 'usage'))
    ref = part(now, silent_from, now)

    found, commands, waiting = part(([], [], []), queued, now, notes)
    skip = under(table, commands + waiting)   # one that waits is no headless run, whatever its command line names
    running, started = part(([], set()), agents, ref, is_open, notes)
    live, tops = part(([], {}), shells, now, table, pids, skip, notes)
    found += [('background shell', False)] * len(live)
    prompted = told['session_id'] if event == 'UserPromptSubmit' else None
    busy = set()
    if not by_user:
        in_turn, busy = part((0, set()), turns, ref, table, listed, skip, prompted, notes)
        found += [('turn', for_usage)] * in_turn
    # a run in a turn is judged there, so that one process counts once
    found += [('headless run', for_usage and waited) for waited in part([], headless, now, ref, table, skip | busy | {own}, notes)]
    count = len(running)
    if event == 'SubagentStart' and not any(s['sid'] == told['session_id'] for s in running):
        count += 1   # the router's hook runs at the same time and may not have it on record yet
    if event == 'Stop':   # what it lists and this look does not see holds too, until the next look
        count += sum(t.get('type') == 'subagent' and str(t.get('id')) not in started for t in tasks(told))
        seen = sum(up == own for up in tops.values())
        found += [('background task', False)] * (sum(t.get('type') in ('shell', 'monitor') for t in tasks(told)) - seen)
    if not by_user:
        found += [('agent', for_usage)] * count
    for sid, chat in chats.items():
        if not is_open(sid):
            continue
        for task in chat.get('tasks') or []:
            if by_user:
                continue
            if ref - max(chat['at'], last_write(chat)) < route.RUN_TTL:
                found.append((task['type'], for_usage))
            else:
                notes.append(f'a {task["type"]} shows no progress for an hour')
        found += [('scheduled wake-up', True) for schedule in chat.get('crons') or [] if due(schedule, now)]
    return found, notes, len(commands)


def decide(found, notes):
    """(whether to hold, what it is for or why not)."""
    if not found:
        return False, '; '.join(dict.fromkeys(notes[:3])) or 'nothing is live'
    counts = collections.Counter(kind for kind, _ in found)
    what = ', '.join(f'{n} {kind}{"s" if n > 1 else ""}' for kind, n in counts.items())
    mains, percent = power()
    if not mains and percent is not None and percent < LOW:
        return False, f'the battery is at {percent}%, under {LOW}% ({what} live)'
    flag = pause.held(state=usage.STATE) or {}
    # on mains a battery hold still stands only until the helper holds a shut Mac, which needs the heartbeat
    if not mains and flag.get('reason') == 'battery' and (clock() - flag['since'] >= GRACE
                                                          or percent is not None and percent < floor() - GRACE_UNDER):
        return False, f'the battery is at {percent}%, so work waits for power ({what} live)'
    if not mains and all(waits for _, waits in found):
        return False, f'on battery, with only waits for the usage reset ({what})'
    return True, what


# --- a closed lid (docs/specs/keep-awake-lid.md). Only a root helper could hold it (harness/lid); we keep its heartbeat

def lid():
    """Where the helper, its record of a hold and the heartbeat are, or None: nothing to do with a closed lid."""
    fake = os.environ.get('CLAUDE_LID_FAKES')
    if sys.platform != 'darwin' or not fake and any(
            os.environ.get(k) for k in ('CLAUDE_GUARD_STATE', 'CLAUDE_GUARD_QUEUE', 'CLAUDE_GUARD_PS')):
        return None
    top, home = (os.path.join(fake, 'root'), os.path.join(fake, 'home')) if fake else ('/', os.path.expanduser('~'))
    return Lid(os.path.join(top, 'Library', 'PrivilegedHelperTools', 'local.claude-awake'),
               os.path.join(top, 'var', 'db', 'claude-awake', 'held'), os.path.join(home, '.claude-awake-heartbeat'))


def beat(found, notes, commands, hold):
    """Write the heartbeat or remove it. A command of the queue holds the Mac itself, but not a closed lid, so it counts."""
    paths = lid()
    if not paths or not os.path.isfile(paths.helper):
        return
    if commands:
        hold = decide(found + [('queued command', False)] * commands, notes)[0]
    with contextlib.suppress(OSError):
        if hold or waking():   # work that waits for the helper is in no look
            touch(paths.heartbeat)
        else:
            os.remove(paths.heartbeat)


def touch(path):
    with open(path, 'a'):
        pass
    os.utime(path)


def stopped(paths):
    """Whether install.sh or uninstall.sh told the helper never to hold."""
    return os.path.exists(os.path.join(os.path.dirname(paths.held), 'stop'))


def shut():
    """The paths of lid(), if the helper could hold and the lid is shut on a Mac that would sleep for it; else None."""
    paths = lid()
    if not paths or not os.path.isfile(paths.helper) or stopped(paths):
        return None
    words = clamshell()
    return paths if said_yes(words, 'AppleClamshellState') and said_yes(words, 'AppleClamshellCausesSleep') else None


def exposed():
    """Whether work that started now could be slept under. It does not wait, so it may be asked under a lock."""
    return bool(shut()) and not re.search(r'SleepDisabled\s+1', pmset('live'))


def waking():
    """Whether a ready() of any process is at work: each holds a shared lock until its work has started."""
    import fcntl
    try:
        with open(folder('waking'), 'a') as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        pass
    return False


@contextlib.contextmanager
def ready():
    """Give whether work may start, after giving the helper SETTLE seconds to hold a shut Mac. Start the work inside the
    block: until it ends, no check removes the heartbeat. Never call it under a lock, since it waits."""
    paths = shut()
    if not paths:
        yield True
        return
    import fcntl
    os.makedirs(folder(), exist_ok=True)
    with open(folder('waking'), 'a') as marker:
        fcntl.flock(marker, fcntl.LOCK_SH)
        until = time.monotonic() + (SETTLE_FAKED if os.environ.get('CLAUDE_LID_FAKES') else SETTLE)
        with contextlib.suppress(OSError):
            touch(paths.heartbeat)   # the helper runs when it changes
        while exposed() and time.monotonic() < until:
            time.sleep(.2)
            if not os.path.exists(paths.heartbeat):   # a check that looked just before us removed it
                with contextlib.suppress(OSError):
                    touch(paths.heartbeat)
        held = not exposed()
        if held:
            yield True
    if not held:
        yield False


def lid_line():
    """What /agentview says about a closed lid, if anything."""
    paths = lid()
    if not paths:
        return ''
    if not os.path.isfile(paths.helper) or stopped(paths):
        return 'Lid closed: not set up.'
    if not os.path.exists(paths.held) and re.search(r'SleepDisabled\s+1', pmset('live')):
        return 'Sleep is off by your own setting.'
    return ''


# --- the ways in

@contextlib.contextmanager
def locked(wait=10):
    import fcntl
    os.makedirs(folder(), exist_ok=True)
    with open(folder('lock'), 'w') as lock:
        until = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    raise TimeoutError('another check is still going')
                time.sleep(.02)
        yield


def check(hook=None, tick=False, looking=None):
    """Look at what is live and hold the Mac or let it go. `hook` is the input of a hook, `tick` says the queue's
    scheduler is at work. `looking` is called when the lock is ours, just before the look."""
    caffeinate = binary()
    if not caffeinate:
        return
    with locked(), one_reading():
        if tick:
            with open(folder('tick'), 'w'):
                pass
        if looking:
            looking()
        pause.battery(state=usage.STATE)   # first, so a hold that mains lifts is not in the look
        with contextlib.suppress(Exception):   # a record that makes no sense must not stop the look
            remember(last_hold(clock()))
        found, notes, commands = look(hook)
        # a main chat's turn or a wake-up is no job, so neither sets a battery hold
        if commands or any(kind not in ('turn', 'scheduled wake-up') for kind, _ in found):
            pause.battery(state=usage.STATE, live=True)
        hold = decide(found, notes)[0]
        act(caffeinate, hold)
        beat(found, notes, commands, hold)


def line():
    """What holds the Mac or why it may sleep, for /agentview. It starts and writes nothing."""
    if not binary():
        return ''
    with one_reading():
        found, notes, commands = look()
        hold, why = decide(found, notes)
    if not hold and commands:   # each has a caffeinate of its own (cq run)
        return (f'Mac kept awake by {commands} queued command{"s" if commands > 1 else ""}.'
                + (f' No other hold: {why}.' if found or notes else ''))
    if not hold:
        return f'Mac may sleep: {why}.'
    return f'Mac kept awake by {why}.' if holds() else f'Mac should stay awake for {why}. The next check starts the hold.'


def run_with_power(name, command):
    """What the process of a command job of cq starts as. It waits while no queued job may start, then becomes the command,
    with the same pid. It ends without running it once the job is gone or has another process."""
    cq = guard.load_cq()
    waited = False
    while True:
        low = starved()   # read before the lock, which hooks wait two seconds for
        with contextlib.nullcontext(False) if low else ready() as may:
            with cq.changing():
                try:
                    job = cq.load(name)
                except (OSError, ValueError):
                    return
                if job['pid'] != os.getpid():
                    return
                waited = waited or not may or job.get('problem') == WAITS_POWER
                problem = None if may else WAITS_POWER
                if job.get('problem') != problem:
                    cq.save({**job, 'problem': problem})
        if may:
            break
        time.sleep(1)
    if waited:   # hold the Mac and beat now, not at the next hook or tick
        with open(os.devnull, 'w') as null, contextlib.redirect_stderr(null), contextlib.suppress(Exception):
            check()
    for number in (signal.SIGPIPE, signal.SIGXFSZ):   # Python ignores these, and the command would inherit that
        signal.signal(number, signal.SIG_DFL)
    os.execv(command[0], command)


def main():
    if sys.argv[1:2] == ['--wait']:   # its output is the command's log, and a failure must show there
        return run_with_power(sys.argv[2], sys.argv[3:])
    with open(os.devnull, 'w') as null, contextlib.redirect_stdout(null), contextlib.redirect_stderr(null):
        try:
            if not binary():
                return
            if sys.argv[1:] == ['--check']:   # a very short command ends before cq has saved its job
                with contextlib.suppress(Exception), guard.load_cq().changing(wait=2):
                    pass
                return check()
            try:
                hook = json.load(sys.stdin)
            except ValueError:
                hook = None
            check(hook)
        except Exception:
            pass   # the hold runs out by itself


if __name__ == '__main__':
    sys.modules.setdefault('awake', sys.modules[__name__])   # so pause asks this copy, and shares its one reading
    main()
