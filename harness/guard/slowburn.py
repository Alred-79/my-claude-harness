"""Slow burn: a chat nobody has typed in for a long time that has spent a lot, is on course to, or has started many agents.
evaluate(path, now) reads only the transcripts, up to `now`, so it can be replayed at past times. Cost is tokens weighted
by list price (agentview.weight), so 1e6 is about one dollar."""
import glob, json, os, sys, time
from typing import NamedTuple, Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import burst, usage

# picked by replaying 7 days of local transcripts (docs/specs/agentview.md, Slow burn)
LONG = 2 * 3600         # nothing is flagged before this long since the last typed message
QUIET = 20 * 60         # with nothing running, a chat this quiet is finished
SPENT = 50_000_000      # cost that is a lot
PROJECTED = 200_000_000 # cost on course for that is worth a warning before SPENT is reached
MANY = 50               # agents started
RECENT = 30 * 60        # the rate is taken over this
HORIZON = 4 * 3600      # a rate is never projected further than this
CHECK_EVERY = 300       # seconds between the hook's looks at one chat
BLOCK = 1 << 20         # bytes of a transcript read at a time, from its end


class Flag(NamedTuple):
    since: float    # the last typed message
    age: float
    cost: float
    tokens: int
    ahead: float    # cost on course for, at the recent rate, by the reset or HORIZON from now
    agents: int


def answered(entry):
    """The user answered a question the model put, approved its plan, or refused a call and said why."""
    shown = entry.get('toolUseResult')
    if entry.get('type') != 'user':
        return False
    if isinstance(shown, dict):
        if 'afkTimeoutMs' in shown:   # the question timed out: nobody was there
            return False
        return 'answers' in shown and 'questions' in shown or 'plan' in shown and shown.get('isAgent') is False
    if not isinstance(shown, str):
        return False
    said = json.dumps((entry.get('message') or {}).get('content'))
    return shown.startswith('User rejected tool use') and ('the user said' in said or 'the user provided the following' in said)


def starts(entry):
    """Whether this entry is the user being there, which starts a new stretch."""
    import project, wrapup
    if not isinstance(entry, dict) or entry.get('isSidechain') or entry.get('entrypoint') == 'sdk-cli':
        return False
    if answered(entry):
        return True
    if not project.typed(entry):
        return False
    if entry.get('origin') or entry.get('type') == 'attachment':   # typed() has seen that it is the user's
        return True
    # no origin: a command the user typed, or a prompt a program or the harness wrote
    return not (entry.get('turnOrigin') == 'sdk' or entry.get('promptSource') in ('sdk', 'system')
                or entry.get('rowSource') in ('harness', 'recorded')
                or wrapup.text_of(entry['message'].get('content')) == 'Tool loaded.')


def lines_back(path):
    """The file's lines, last first, read a block at a time: the callers mostly stop near the end."""
    import agentview
    with agentview.open_file(path) as f:
        at, tail = f.seek(0, os.SEEK_END), []   # tail: the parts of a line whose start is not read yet, last part first
        while at:
            size = min(BLOCK, at)
            at -= size
            f.seek(at)
            lines = f.read(size).split(b'\n')
            if len(lines) > 1:
                lines[-1] = b''.join([lines[-1], *reversed(tail)])
                yield from reversed(lines[1:])
                tail = []
            tail.append(lines[0])
        yield b''.join(reversed(tail))


def entry_of(line):
    """(entry, its time) or (None, None)."""
    import agentview
    try:
        entry = json.loads(line)
        return entry, agentview.timestamp(entry.get('timestamp'))
    except (ValueError, AttributeError, RecursionError):
        return None, None


def started(path, now):
    """When the user was last there, or None."""
    for line in lines_back(path):
        if b'"user"' not in line and b'queued_command' not in line:
            continue
        if b'"tool_result"' in line and not any(k in line for k in (b'"answers"', b'User rejected', b'"isAgent"')):
            continue
        entry, at = entry_of(line)
        try:
            if at and at <= now and starts(entry):
                return at
        except (AttributeError, KeyError, TypeError):
            continue
    return None


def agent_logs(path):
    folder = os.path.join(glob.escape(path[:-len('.jsonl')]), 'subagents')
    return glob.glob(os.path.join(folder, '**', 'agent-*.jsonl'), recursive=True)


def written(path, now):
    """The time of the transcript's last row that has one, up to `now`. Claude Code also appends rows with none, so the
    file time is only a latest bound: a file that old is not read."""
    at = os.path.getmtime(path)
    if at <= now - QUIET:
        return at
    return next((t for _, t in map(entry_of, lines_back(path)) if t and t <= now), 0)


def spent(reads):
    """(cost, tokens) of what agentview.scan gave for several files. A message copied between files counts once."""
    import agentview
    found = {}
    for got in reads:
        for mid, message in (got or ({},))[0].items():
            found[mid] = agentview.joined(found[mid], message) if mid in found else message
    return (sum(agentview.weight(model, *n) for model, n, _ in found.values()),
            sum(sum(n[:5]) for _, n, _ in found.values()))


def evaluate(path, now, running=False, reset=None) -> Optional[Flag]:
    """The flag for the chat whose transcript is at `path`, as it was at `now`, or None. `running`: an agent of it runs."""
    import agentview
    try:
        since = started(path, now)
        if since is None or now - since < LONG:
            return None
        logs, last = [path], 0 if running else written(path, now)   # `running` needs no last row
        agents = 0
        for log in agent_logs(path):
            try:
                if os.path.getmtime(log) < since:
                    continue
                if not running:
                    last = max(last, written(log, now))
            except OSError:
                continue
            logs.append(log)
            first = agentview.first_time(log)
            agents += bool(first and since <= first <= now)
        if not running and now - last >= QUIET:
            return None
        cost, tokens = spent(agentview.scan(log, since, now + 60) for log in logs)
        recent = spent(agentview.scan(log, max(since, now - RECENT), now + 60) for log in logs)[0]
    except OSError:
        return None
    left = reset - now if reset and reset > now else HORIZON
    ahead = cost + recent / RECENT * min(left, HORIZON)
    if cost < SPENT and ahead < PROJECTED and agents < MANY:
        return None
    return Flag(since, now - since, cost, tokens, ahead, agents)


def week_reading(now):
    """(percent used, reset) from a reading of the last hour, or None."""
    data = usage.cached() or {}
    week = data.get('week') or {}
    pct, reset = week.get('pct'), week.get('resets_at')
    if pct and reset and now < reset <= now + 7 * 86400 + 60 and now - data.get('at', 0) < 3600:
        return pct, reset
    return None


def window_cost(root, start, now):
    """The cost of everything on this machine since `start`. This reads every transcript of the window."""
    import agentview
    sizes = {}
    for path in agentview.transcripts(root, []):
        try:
            found = os.stat(path)
        except OSError:
            continue
        if path.endswith('.jsonl') and found.st_mtime >= start:
            sizes[path] = found.st_size
    return spent(agentview.scans(sizes, start, now + 60).values())[0]


def chats(root, now, running):
    """The transcripts of the chats that moved lately or have an agent running."""
    import agentview
    last = {}
    for path in agentview.transcripts(root, []):
        if not path.endswith('.jsonl'):
            continue
        chat, sub, _ = path.partition(f'{os.sep}subagents{os.sep}')
        main = chat + '.jsonl' if sub else path
        try:
            last[main] = max(last.get(main, 0), os.path.getmtime(path))
        except OSError:
            pass
    return [p for p, at in last.items() if os.path.isfile(p) and (now - at < QUIET or sid_of(p) in running)]


def sid_of(path):
    return os.path.basename(path)[:-len('.jsonl')]


def span(seconds):
    import agentview
    text = agentview.span(seconds)
    return text[:-2] if text.endswith('h00') else text


def warnings(now, root, running):
    """/agentview's lines. `running` holds the chats with an agent running. The week is read only when one is flagged."""
    import agentview
    week, flagged = week_reading(now), []
    for path in chats(root, now, running):
        try:
            flag = evaluate(path, now, sid_of(path) in running, week and week[1])
        except Exception:   # one odd transcript never hides the others
            continue
        if flag:
            flagged.append((sid_of(path), flag))
    if not flagged:
        return []
    week_total = window_cost(root, week[1] - 7 * 86400, now) if week else 0
    out = []
    for sid, flag in sorted(flagged, key=lambda f: -f[1].cost):
        # spending from before this week's window is no part of its figure, so an older stretch gets tokens
        total = week_total if week and flag.since >= week[1] - 7 * 86400 else 0
        parts = [f'{share(week[0], flag.cost, total)} of the week' if total else f'{agentview.tokens_text(flag.tokens)} tokens']
        if flag.agents:
            parts.append(f'{started_text(flag.agents)} since your last message')
        if total and share(week[0], flag.ahead, total) != share(week[0], flag.cost, total):
            until = 'by the reset' if week[1] - now <= HORIZON else f'in the next {span(HORIZON)}'
            parts.append(f'on course for {share(week[0], flag.ahead, total)} {until}')
        elif not total and flag.cost < SPENT and flag.ahead >= PROJECTED:
            parts.append('on course to spend much more')
        out.append(f'! {agentview.name_of(sid, agentview.chat_cwd(sid))}  Unattended {span(flag.age)}: {", ".join(parts)}')
    return out


def share(pct, cost, total):
    value = pct * cost / total
    if value > 100:
        return 'over 100%'
    return f'about {value:.0f}%' if value >= 1 else 'under 1%'


def started_text(agents):
    return f'{agents} agent{"" if agents == 1 else "s"} started'


def claimed(name):
    """True for the one caller that makes the mark: tool calls run at once."""
    try:
        os.close(os.open(burst.state_file(name), os.O_CREAT | os.O_EXCL))
        return True
    except FileExistsError:
        return False


def note(hook):
    """The one note a chat's main thread gets per stretch once it is flagged, or ''. After a tool call, never blocking."""
    path = hook.get('transcript_path')
    if hook.get('agent_id') or os.environ.get('CLAUDE_UNATTENDED') or not isinstance(path, str):
        return ''
    name = 'slow-' + ''.join(c for c in str(hook.get('session_id')) if c.isalnum() or c in '-_')[:100] + '.json'
    state = burst.read(name)
    state = state if isinstance(state, dict) else {}
    at, now = state.get('at'), time.time()
    if isinstance(at, (int, float)) and 0 <= now - at < CHECK_EVERY:
        return ''
    state['at'] = now
    burst.write(name, state)
    flag = evaluate(path, now, running=True)   # a tool just ran
    if not flag or burst.unattended() or not claimed(f'{name[:-5]}.{int(flag.since * 1000)}.told'):   # ps before the mark
        return ''
    import agentview
    return (f'Slow burn: the user last typed here {span(flag.age)} ago. Since then {agentview.tokens_text(flag.tokens)} tokens '
            f'were spent and {started_text(flag.agents)}. Check that the work still serves their last ask, cut what does not, '
            'and mention the spending in your next wrap-up. Nothing is paused.')
