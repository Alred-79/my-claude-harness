#!/usr/bin/env python3
"""/agentview: one small screen of every running agent in every chat. A script: it makes no model call and changes nothing.

It reads the router's spawn logs (state/spawns-*.json) and the agents' own transcripts (projects/*/<chat>/subagents/),
prints the usage line, a warning only for what looks wrong (idle, blocked, going in circles, no real work), one row per
agent with its estimated finish, and at most three suggestions on what to cut or run on a cheaper model.
Rules and accepted gaps: docs/specs/agentview.md."""
import collections, glob, hashlib, json, os, re, shlex, statistics, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import burst, handoff, pause, route, usage

PROJECTS = os.path.join(os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude'), 'projects')
IDLE = 600            # R2: no activity for this long (seconds)
BLOCKED = 300         # R3: waiting this long on a permission prompt or a slot
BLOCKED_END = 900     # a spawn that never started is forgotten after this (it stops holding a slot at route.START_GRACE)
REPEATS = 3           # R4: the same action this many times with nothing changing
NO_WORK = 100_000     # R5: tokens
CLOSED = 1800         # R6: the chat's own transcript quiet this long
SUITE_RUNS = 3        # R6: more full-suite runs than this
HISTORY_DAYS, HISTORY_RUNS, MIN_SAMPLES = 14, 300, 3
CHANGES = ('Edit', 'Write', 'MultiEdit', 'NotebookEdit')
WAITS = ('Agent', 'Task', 'TaskOutput', 'SendMessage', 'Monitor', 'Workflow')   # waiting on these is not a prompt
REPORTS = ('SendMessage', 'Agent', 'Task')
READS = ('Read', 'Grep', 'Glob')
READ_ONLY_KINDS = ('review-worker', 'research-worker', 'web-researcher', 'Explore', 'adversarial-verifier', 'security-worker',
                   'claude-code-guide')
PLAIN_READS = {'cat', 'head', 'tail', 'less', 'grep', 'rg', 'ls', 'find', 'wc', 'pwd', 'echo'}   # R5: a Bash command of only these is no work
FIND_ACTS = ('-exec', '-execdir', '-ok', '-okdir', '-delete')
READ_ONLY_TASK = re.compile(r'^\s*(review|research)', re.I)   # a description that starts so marks a job that only reads
READ_ONLY = {'ls', 'cat', 'grep', 'rg', 'find', 'head', 'tail', 'wc', 'file', 'stat', 'pwd', 'tree', 'du', 'which'}
READ_GIT = {'log', 'diff', 'status', 'show', 'ls-files', 'blame'}
TEST_ARGS_SKIPPED = {'discover', 'test', 'run', '.', './...'}
WIDTH = 28


# --- reading the logs

def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def timestamp(text):
    """Epoch seconds from an ISO time, or None."""
    try:
        import datetime
        return datetime.datetime.fromisoformat(str(text).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def first_time(path):
    """When the transcript's first message was written, or None."""
    try:
        with open(path, 'rb') as f:
            for _, line in zip(range(15), f):
                if line.startswith((b'{"type":"api-request', b'{"type": "api-request')):
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get('type') in ('user', 'assistant') and timestamp(entry.get('timestamp')):
                    return timestamp(entry['timestamp'])
    except OSError:
        pass
    return None


def text_of(content):
    return content if isinstance(content, str) else json.dumps(content, sort_keys=True)


def parse(path):
    """What one transcript shows: model, tokens, tool calls in order (with their results), times, a closing report."""
    seen, actions, by_id, tokens, model, cwd, last, text_turn = set(), [], {}, 0, '', '', None, False
    first = context = None
    try:
        f = open(path, 'rb')
    except OSError:
        return None
    with f:
        for line in f:
            if line.startswith((b'{"type":"api-request', b'{"type": "api-request')):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict) or entry.get('type') not in ('user', 'assistant'):
                continue
            at = timestamp(entry.get('timestamp'))
            if at:
                first = first or at
                last = max(last or at, at)
            cwd = entry.get('cwd') or cwd
            message = entry.get('message') if isinstance(entry.get('message'), dict) else {}
            content = message.get('content')
            if entry['type'] == 'assistant':
                model = message.get('model') or model
                if message.get('id') not in seen:   # one reply can span several lines
                    seen.add(message.get('id'))
                    u = message.get('usage') or {}
                    tokens += handoff.count(u, handoff.SPENT)
                context = handoff.count(message.get('usage')) or context   # the latest reply's, as the handoff hook reads it
                blocks = content if isinstance(content, list) else []
                uses = [b for b in blocks if isinstance(b, dict) and b.get('type') == 'tool_use']
                for b in uses:
                    action = {'name': b.get('name') or '', 'input': b.get('input') if isinstance(b.get('input'), dict) else {},
                              'result': None, 'error': False, 'at': at}
                    actions.append(action)
                    by_id[b.get('id')] = action
                if uses:
                    text_turn = False
                elif any(isinstance(b, dict) and b.get('type') == 'text' and b.get('text') for b in blocks):
                    text_turn = True
            elif isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get('type') == 'tool_result' and b.get('tool_use_id') in by_id:
                        action = by_id[b['tool_use_id']]
                        action['result'], action['error'] = text_of(b.get('content')), bool(b.get('is_error'))
    return {'model': model, 'tokens': tokens, 'context': context, 'actions': actions, 'cwd': cwd, 'first': first,
            'last': last, 'closing': text_turn}


def plain_read(command):
    """True for a Bash command made only of plain reads (R5): cat, head, tail, less, grep, rg, ls, find, wc, pwd, echo, and
    git status, log, diff or show, alone or piped or chained, with no redirect. Anything else is work."""
    if '>' in command or '`' in command or '$(' in command:
        return False
    segments = [x for x in re.split(r'&&|\|\||;|\||\n', command) if x.strip()]
    for segment in segments:
        words = segment.split()
        if words[0] == 'git':
            if len(words) < 2 or words[1] not in ('status', 'log', 'diff', 'show'):
                return False
        elif words[0] not in PLAIN_READS or (words[0] == 'find' and any(w in FIND_ACTS for w in words)):
            return False
    return bool(segments)


def bash_work(action):
    """A Bash call that is not a plain read: a command that changes or runs something."""
    return action['name'] == 'Bash' and not plain_read(str(action['input'].get('command') or ''))


def read_only(kind, task):
    """True for an agent whose job is reading until it reports, so R5 and R6 do not apply to it."""
    return kind in READ_ONLY_KINDS or bool(READ_ONLY_TASK.match(str(task)))


def family(model):
    for name in ('opus', 'sonnet', 'haiku', 'fable'):
        if name in str(model).lower():
            return name
    return str(model).replace('claude-', '')[:6] or '?'


def where(sid, rest):
    """The first file at projects/*/<sid>/<rest>, or None."""
    found = glob.glob(os.path.join(PROJECTS_NOW[0], '*', sid, rest))
    return found[0] if found else None


PROJECTS_NOW = [PROJECTS]   # set by screen(), so that tests and the hook can point at another folder


def history(kind, now):
    """Durations (seconds) of the newest finished runs of this kind of agent in the last HISTORY_DAYS days."""
    metas = []
    for path in glob.glob(os.path.join(PROJECTS_NOW[0], '*', '*', 'subagents', 'agent-*.meta.json')):
        try:
            metas.append((os.path.getmtime(path), path))
        except OSError:
            pass
    metas.sort(reverse=True)
    found = []
    for mtime, path in metas[:HISTORY_RUNS * 4]:
        if now - mtime > HISTORY_DAYS * 86400 or len(found) >= HISTORY_RUNS:
            break
        meta = load(path)
        if not isinstance(meta, dict) or not meta.get('finished') or meta.get('agentType') != kind:
            continue
        log = path[:-len('.meta.json')] + '.jsonl'
        began = first_time(log)
        try:
            ended = os.path.getmtime(log)
        except OSError:
            continue
        if began and ended > began:
            found.append(ended - began)
    return found


# --- what each agent has been doing

def key_of(action):
    """What makes two actions 'the same': the command or edit plus what came back."""
    args, result = action['input'], hashlib.md5(str(action['result']).encode()).hexdigest()[:8]
    if action['name'] == 'Bash':
        return ('Bash', str(args.get('command') or '').strip(), result), str(args.get('command') or '').strip()
    if action['name'] in CHANGES:
        body = json.dumps(args, sort_keys=True)
        return (action['name'], body, result), f'{action["name"]} {os.path.basename(str(args.get("file_path") or args.get("notebook_path") or ""))}'
    return None, ''


def circles(actions):
    """(what, times) for the first action repeated REPEATS times with no successful file change between, or None."""
    counts = {}
    for action in actions:
        key, label = key_of(action)
        if key is None:
            continue
        if action['name'] in CHANGES and action['result'] is not None and not action['error']:
            counts = {}
            continue
        entry = counts.setdefault(key, [label, 0])
        entry[1] += 1
        if entry[1] >= REPEATS:
            return entry
    return None


def test_run(command):
    """None for a command that is no test run, else (whether it ran everything, which suite). A suite is told apart by
    the folder the command went to, so the same tests in two checkouts are not 'the same suite twice'."""
    for segment in re.split(r'&&|\|\||;|\||\n', command):
        try:
            words = shlex.split(segment)
        except ValueError:
            words = segment.split()
        words = [w for w in words if not re.match(r'^\d*>', w)]
        for i, w in enumerate(words):
            base = os.path.basename(w)
            tail = words[i + 1:]
            runner = (base in ('pytest', 'py.test', 'tests.py', 'jest', 'vitest')
                      or (base == 'unittest' and i and words[i - 1] == '-m')
                      or (base == 'test' and i and words[i - 1] in ('npm', 'yarn', 'pnpm', 'go', 'cargo'))
                      or (base == 'test' and i > 1 and words[i - 1] == 'run' and words[i - 2] in ('npm', 'yarn', 'pnpm')))
            if runner:
                narrowed = any(a in ('-k', '-m') or (not a.startswith('-') and a not in TEST_ARGS_SKIPPED) for a in tail)
                folder = re.search(r'\bcd\s+(\S+)', command)
                return (not narrowed, (folder.group(1) if folder else '', ' '.join(words[max(0, i - 2):])))
    return None


def reads(action):
    if action['name'] in READS:
        return True
    if action['name'] != 'Bash':
        return False
    words = str(action['input'].get('command') or '').split()
    if not words:
        return False
    return words[0] in READ_ONLY or (words[0] == 'git' and len(words) > 1 and words[1] in READ_GIT)


def plan_steps(info):
    """(done, total) of the plan file this orchestrator writes, or None."""
    for action in reversed(info['actions']):
        path = str(action['input'].get('file_path') or '')
        if action['name'] in ('Write', 'Edit', 'MultiEdit') and re.match(r'^plan-.*\.md$', os.path.basename(path)):
            if not os.path.isabs(path) and info['cwd']:
                path = os.path.join(info['cwd'], path)
            try:
                with open(path) as f:
                    lines = f.read().splitlines()
            except OSError:
                return None
            rows, table = [], False
            for line in lines:
                line = line.strip()
                if re.match(r'^\|[\s:|-]+\|$', line):
                    table = True
                elif table and line.startswith('|'):
                    cells = [c.strip().lower() for c in line.strip('|').split('|')]
                    rows.append(cells[-1].startswith('done'))
                elif table:
                    table = False
            return (sum(rows), len(rows)) if rows else None
    return None


# --- the screen

def clock(epoch):
    return time.strftime('%H:%M', time.localtime(epoch))


def short(text, n=WIDTH):
    text = ' '.join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + '~'


def tokens_text(n):
    return str(n) if n < 1000 else f'{n // 1000}k' if n < 1_000_000 else f'{n / 1_000_000:.1f}M'


def agents(now, state, paused=None):
    """One dict per running agent, from the spawn logs, with what its transcript shows."""
    found, children = [], {}
    ref = min(now, paused) if paused else now   # a held agent does not age out while paused
    for path in glob.glob(os.path.join(state, 'spawns-*.json')):
        sid = os.path.basename(path)[len('spawns-'):-len('.json')]
        try:
            if ref - os.path.getmtime(path) >= route.RUN_TTL:
                continue
        except OSError:
            continue
        for s in (load(path) or {}).get('spawns', []):
            if not isinstance(s, dict) or s.get('stopped') or not isinstance(s.get('t'), (int, float)):
                continue
            age = now - s['t']
            aid = s.get('child')
            if aid:
                children.setdefault((sid, s.get('parent')), []).append(aid)
                if ref - s['t'] >= route.RUN_TTL:
                    continue
                meta = load(where(sid, f'subagents/agent-{aid}.meta.json') or '') or {}
                if meta.get('finished'):
                    continue
                log = where(sid, f'subagents/agent-{aid}.jsonl')
                found.append({'sid': sid, 'id': aid, 'kind': meta.get('agentType') or s.get('type') or '?', 'meta': meta,
                              'start': s['t'], 'log': log, 'info': parse(log) if log else None,
                              'task': meta.get('description') or s.get('prompt') or aid})
            elif age < BLOCKED_END:   # never started: still within its grace, or a spawn that waits
                found.append({'sid': sid, 'id': None, 'kind': s.get('type') or '?', 'meta': {}, 'start': s['t'], 'log': None,
                              'info': None, 'task': s.get('prompt') or 'starting', 'unbound': True})
    for a in found:
        a['children'] = children.get((a['sid'], a['id']), []) if a['id'] else []
    return found


def activity(a, by_id, seen=()):
    """When this agent last did anything: its transcript, or any agent it started."""
    at = a.get('own') or a['start']
    for c in a['children']:
        if c in by_id and c not in seen:
            at = max(at, activity(by_id[c], by_id, seen + (a['id'],)))
    return at


def waiting_on_child(a, by_id):
    """True when a child this agent started is still running: waiting on it is not idling."""
    return any(c in by_id for c in a['children'])


def main_quiet(sid, now):
    found = glob.glob(os.path.join(PROJECTS_NOW[0], '*', f'{sid}.jsonl'))
    return now - os.path.getmtime(found[0]) if found else None


def screen(now=None, state=None, projects=None):
    now = time.time() if now is None else now
    state = state or usage.STATE
    PROJECTS_NOW[0] = projects or PROJECTS
    paused = pause.since(now, state)
    rows = agents(now, state, paused)
    for a in rows:
        info = a['info']
        a['own'] = max([x for x in (info and info['last'], a['log'] and os.path.getmtime(a['log'])) if x] or [a['start']])
        a['model'] = family((info and info['model']) or a['meta'].get('model'))
        a['tokens'] = info['tokens'] if info else 0
        a['actions'] = info['actions'] if info else []
    by_id = {a['id']: a for a in rows if a['id']}
    warnings, cuts, cheaper = [], [], []
    for a in rows:
        a['quiet'] = now - activity(a, by_id)
        name = short(a['task'])
        pending = next((x for x in reversed(a['actions']) if x['result'] is None), None)
        blocked = None
        if paused:   # every held agent would look idle or blocked
            pass
        elif a.get('unbound') and a['start'] and now - a['start'] >= BLOCKED:
            blocked = f'! blocked {int((now - a["start"]) // 60)} min  {name}  has waited to start (slot or approval)'
        elif pending and pending['name'] not in WAITS and a['quiet'] >= BLOCKED:
            blocked = f'! blocked {int(a["quiet"] // 60)} min  {name}  waiting on {pending["name"]} (approval or a long run)'
        if blocked:
            warnings.append(blocked)
        elif not paused and a['quiet'] >= IDLE and not a.get('unbound') and not (pending and pending['name'] in WAITS and waiting_on_child(a, by_id)):
            last = a['actions'][-1]['name'] if a['actions'] else 'nothing yet'
            warnings.append(f'! idle {int(a["quiet"] // 60)} min  {name}  last: {last}')
        loop = circles(a['actions'])
        if loop:
            warnings.append(f'! circles  {name}  {short(loop[0], 40)} x{loop[1]}, nothing changing')
        if (a['tokens'] > NO_WORK and not read_only(a['kind'], a['task']) and not any((x['name'] in CHANGES and not x['error']) or bash_work(x) for x in a['actions'])
                and not any(x['name'] in REPORTS for x in a['actions']) and not (a['info'] and a['info']['closing'])):
            warnings.append(f'! no real work  {name}  {tokens_text(a["tokens"])} tokens, no file changed, no report')
        # suggestions
        closed = main_quiet(a['sid'], now)
        if closed is not None and closed >= CLOSED and a['quiet'] >= IDLE:
            cuts.append((0, f'Cut: "{name}" (chat is closed, agent quiet {int(a["quiet"] // 60)} min) can be stopped.'))
        suites = collections.Counter(run[1] for run in (test_run(str(x['input'].get('command') or '')) for x in a['actions']
                                                        if x['name'] == 'Bash') if run and run[0])
        full = max(suites.values(), default=0)
        if full > SUITE_RUNS:
            cuts.append((1, f'Cut: "{name}" ran the full test suite {full} times; run only the tests it changed.'))
        calls = a['actions']
        if a['model'] == 'opus' and not read_only(a['kind'], a['task']) and len(calls) >= 10 and sum(map(reads, calls)) / len(calls) >= 0.7:
            cheaper.append((2, f'Cheaper: "{name}" is mostly reading ({sum(map(reads, calls))} of {len(calls)} calls); '
                               'Sonnet or Haiku would do.'))
    headless = burst.headless()
    # a spawn that never started stops holding a slot when the router frees it, even while its long wait is still reported
    slots = len([a for a in rows if not (a.get('unbound') and now - a['start'] >= route.START_GRACE)]) + len(headless)
    plan = burst.usage_line() or 'Usage: ?'
    out = [f'{plan}  Slots {slots}/{burst.AT_ONCE}']
    flag = paused and pause.held(now, state)
    if flag and flag['reason'] == 'usage':
        out.insert(0, f'PAUSED at {pause.hard()}% usage until {clock(flag["until"])}. It lifts by itself then, or type /unpause.')
    elif paused:
        out.insert(0, f'PAUSED by you since {clock(paused)} ({int((now - paused) // 60)} min). Type /unpause to continue.')
    if warnings:
        out += ['', 'Warnings'] + warnings
    if rows or headless:
        out += ['', f'{"chat":<16} {"task":<{WIDTH}} {"model":<6} {"min":>5} {"tok":>5}  done']
        for a in rows:
            info, elapsed = a['info'], now - a['start']
            cwd = (info and info['cwd']) or ''
            chat = f'{short(os.path.basename(cwd) or "?", 11)}#{a["sid"][:4]}'
            out.append(f'{chat:<16} {short(a["task"]):<{WIDTH}} {a["model"]:<6} {int(elapsed // 60):>4}m {tokens_text(a["tokens"]):>5}  '
                       + estimate(a, info, now, elapsed))
        for run in headless:
            out.append(f'{"headless":<16} {"claude -p, pid " + str(run["pid"]):<{WIDTH}} {"?":<6} {int((now - run["start"]) // 60):>4}m '
                       f'{"?":>5}  ?')
    else:
        out += ['', 'No agents running.']
    out += [line for _, line in sorted(cuts + cheaper)[:3]]
    return '\n'.join(out[:1] + out[1:])


def estimate(a, info, now, elapsed):
    """The 'done' column: an orchestrator by its plan steps, a worker by the median of similar past runs, else ?"""
    if a.get('unbound'):
        return 'starting' if now - a['start'] < BLOCKED else '?'
    if a['kind'] == 'orchestrator' and info:
        steps = plan_steps(info)
        if not steps:
            return '?'
        done, total = steps
        if done >= total:
            return f'now {done}/{total}'
        if not done:
            return f'? 0/{total}'
        return f'~{clock(now + elapsed * (total - done) / done)} {done}/{total}'
    past = history(a['kind'], now)
    if len(past) >= MIN_SAMPLES:
        median = statistics.median(past)
        if elapsed < median:
            return f'~{clock(a["start"] + median)}'
    return '?'


def main():
    try:
        print(screen())
    except Exception as e:   # a status screen must never be the thing that breaks
        print(f'agentview: could not read the logs ({type(e).__name__}).')


if __name__ == '__main__':
    main()
