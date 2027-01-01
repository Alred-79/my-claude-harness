#!/usr/bin/env python3
"""/agentview: one small screen of every running agent in every chat, the ended orchestrators that need you and where
running ones overlap, and the jobs a limit held back. A script: it makes no model call, runs no git and changes nothing.

It reads the router's spawn logs (state/spawns-*.json) and the agents' own transcripts (projects/*/<chat>/subagents/),
prints the usage line, a warning only for what looks wrong (idle, blocked, going in circles, no real work), one row per
agent with its time left, and at most three suggestions on what to cut or run on a cheaper model. Then the ended
orchestrators of the last 24 hours that ask you something, and Overlaps (from their plans, docs/STATE.md and file modification times).
Last comes "Used most": what used this 5 hour window, or with `week` the weekly one, finished and idle agents too.
Rules and accepted gaps: docs/specs/agentview.md."""
import collections, fnmatch, functools, glob, hashlib, json, marshal, os, re, shlex, signal, stat, statistics, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import burst, handoff, pause, route, usage

PROJECTS = os.path.join(os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude'), 'projects')
IDLE = 600            # R2: no activity for this long (seconds)
BLOCKED = 300         # R3: waiting this long on a permission prompt or a slot
BLOCKED_END = 900     # a spawn that never started is forgotten after this (it stops holding a slot at route.START_GRACE)
LEFT = 38             # the columns for a row's indent, type and title
DEPTH = 3             # levels a row is indented past the top one
REPEATS = 3           # R4: the same action this many times with nothing changing
NO_WORK = 100_000     # R5: tokens
CLOSED = 1800         # R6: the chat's own transcript quiet this long
SUITE_RUNS = 3        # R6: more full-suite runs than this
HISTORY_DAYS, HISTORY_RUNS, MIN_SAMPLES = 14, 100, 10   # A7: past runs behind the time left
TEMP_PROJECTS = ('-private-tmp', '-private-var', '-tmp', '-var-folders')   # their runs are no past runs
CHANGES = ('Edit', 'Write', 'MultiEdit', 'NotebookEdit')
WAITS = ('Agent', 'Task', 'TaskOutput', 'SendMessage', 'Monitor', 'Workflow')   # waiting on these is not a prompt
REPORTS = ('SendMessage', 'Agent', 'Task')
READS = ('Read', 'Grep', 'Glob')
READ_ONLY_KINDS = ('review-worker', 'research-worker', 'web-researcher', 'Explore', 'security-worker',
                   'claude-code-guide')
PLAIN_READS = {'cat', 'head', 'tail', 'less', 'grep', 'rg', 'ls', 'find', 'wc', 'pwd', 'echo'}   # R5: a Bash command of only these is no work
FIND_ACTS = ('-exec', '-execdir', '-ok', '-okdir', '-delete')
READ_ONLY_TASK = re.compile(r'^\s*(review|research)', re.I)   # a description that starts so marks a job that only reads
READ_ONLY = {'ls', 'cat', 'grep', 'rg', 'find', 'head', 'tail', 'wc', 'file', 'stat', 'pwd', 'tree', 'du', 'which'}
READ_GIT = {'log', 'diff', 'status', 'show', 'ls-files', 'blame'}
TEST_ARGS_SKIPPED = {'discover', 'test', 'run', '.', './...'}
WIDTH = 28
DAY = 86400           # orchestrators whose transcript moved this recently
WALK_CAP = 20_000     # entries looked at in one repo's walk
WALK_WAIT = 0.3       # seconds for the owned twice check, every repo's walk and the owner check together
BRACE_CAP = 1000      # paths one `{a,b}` token expands to
OWN_CAP = 500         # owned entries kept from one plan, and paths tried while reading them is 4x this
OWNED_TOTAL = 2000    # owned entries kept across every running plan
DECISIONS_CAP = 1000  # entries looked at in one docs/decisions folder
SKIPPED = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', '.tox', '.mypy_cache', '.pytest_cache', '.cache',
           '.next', '.DS_Store'}   # never walked or listed, at any depth; docs/work neither
SKIPPED_TOP = {'dist', 'build', 'target'}   # build output, skipped only at the repo top
READ_CAP = 512_000    # bytes read from one plan or STATE.md file
PLAN_CAP = 65_536     # bytes of one plan Overlaps reads; a longer plan is skipped and Overlaps says cut short
ENTRY_CAP = 1024      # characters of one owned entry; a longer one is dropped and Overlaps says cut short
SHOWN = 5             # paths named on one Overlaps line
NAME_CAP = 60         # characters of one path on an Overlaps line, so five fit a wide terminal line
USED_ROWS, USED_UNDER = 10, 3   # Used most: top rows, and indented rows under one top row
OLD_LINES = 5         # Used most: this many replies in a row from before the window end the reading of a file
MOST = 10 ** 15       # a token count above this is damage
SERIAL = 32_000_000   # Used most: below this many bytes of transcripts no extra process starts
# Used most: USD per million tokens (input, 5 minute cache write, 1 hour cache write, cache read, output), read 2026-12-30
# from https://platform.claude.com/docs/en/about-claude/pricing. The newest of each family comes first.
PRICES = {
    **dict.fromkeys(('fable-5-2', 'mythos-5-2'), (8, 10, 16, .2, 40)),
    **dict.fromkeys(('fable-5-1', 'mythos-5-1'), (10, 12.5, 20, .25, 50)),
    **dict.fromkeys(('fable-5', 'mythos-5'), (10, 12.5, 20, 1, 50)),
    **dict.fromkeys(('opus-5-6', 'opus-5-5'), (4, 5, 8, .2, 20)),
    **dict.fromkeys(('opus-5', 'opus-4-8', 'opus-4-7', 'opus-4-6', 'opus-4-5'), (5, 6.25, 10, .5, 25)),
    **dict.fromkeys(('opus-4-1', 'opus-4'), (15, 18.75, 30, 1.5, 75)),
    **dict.fromkeys(('sonnet-5-6', 'sonnet-5-5'), (2, 2.5, 4, .1, 10)),
    'sonnet-5': (2, 2.5, 4, .2, 10),
    **dict.fromkeys(('sonnet-4-6', 'sonnet-4-5', 'sonnet-4'), (3, 3.75, 6, .3, 15)),
    'haiku-5-5': (.1, .125, .2, .01, .5),
    'haiku-4-5': (1, 1.25, 2, .1, 5)}
LONG_PROMPT = {'haiku-5-5': (100_000, (.5, .625, 1, .05, 2.5))}   # a request with a longer prompt pays these
FALLBACK = 'opus-5-6'   # the price of a model of no known family


# --- reading the logs

def open_file(path):
    """A regular file, open for bytes. OSError for any other: a FIFO named like a log must not block the screen."""
    f = open(path, 'rb', opener=lambda p, flags: os.open(p, flags | os.O_NONBLOCK))
    if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
        f.close()
        raise OSError('not a regular file')
    return f


def load(path):
    try:
        with open_file(path) as f:
            return json.load(f)
    except (OSError, ValueError, RecursionError):
        return None


def record(path):
    """An agent's meta.json as a dict, {} when it cannot be read. A text field that holds something else is left out."""
    meta = load(path)
    texts = ('agentType', 'description', 'model', 'parentAgentId')
    return {k: v for k, v in meta.items() if k not in texts or isinstance(v, str)} if isinstance(meta, dict) else {}


def timestamp(text):
    """Epoch seconds from an ISO time, or None."""
    try:
        import datetime
        return datetime.datetime.fromisoformat(str(text).replace('Z', '+00:00')).timestamp()
    except (ValueError, OverflowError):
        return None


def first_time(path):
    """When the transcript's first message was written, or None."""
    try:
        with open_file(path) as f:
            for _, line in zip(range(15), f):
                if line.startswith((b'{"type":"api-request', b'{"type": "api-request')):
                    continue
                try:
                    entry = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(entry, dict) and entry.get('type') in ('user', 'assistant') and timestamp(entry.get('timestamp')):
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
    said, broke = '', False   # the last text it wrote; it ended on an interrupt or an API error
    damaged = 0   # lines nested too deep to read
    try:
        f = open_file(path)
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
            except RecursionError:
                damaged += 1
                continue
            if not isinstance(entry, dict) or entry.get('type') not in ('user', 'assistant'):
                continue
            at = timestamp(entry.get('timestamp'))
            if at:
                first = first or at
                last = max(last or at, at)
            cwd = str(entry.get('cwd') or cwd)
            message = entry.get('message') if isinstance(entry.get('message'), dict) else {}
            content = message.get('content')
            if entry['type'] == 'assistant':
                model = str(message.get('model') or model)
                if str(message.get('id')) not in seen:   # one reply can span several lines
                    seen.add(str(message.get('id')))
                    n = handoff.count(message.get('usage'), handoff.SPENT)
                    tokens += n if n <= MOST else 0
                context = handoff.count(message.get('usage')) or context   # the latest reply's, as the handoff hook reads it
                blocks = content if isinstance(content, list) else []
                uses = [b for b in blocks if isinstance(b, dict) and b.get('type') == 'tool_use']
                for b in uses:
                    action = {'name': str(b.get('name') or ''), 'input': b.get('input') if isinstance(b.get('input'), dict) else {},
                              'result': None, 'error': False, 'at': at}
                    actions.append(action)
                    by_id[str(b.get('id'))] = action
                texts = [str(b['text']) for b in blocks if isinstance(b, dict) and b.get('type') == 'text' and b.get('text')]
                said = '\n'.join(texts) or said
                broke = bool(entry.get('isApiErrorMessage'))
                if uses:
                    text_turn = False
                elif any(isinstance(b, dict) and b.get('type') == 'text' and b.get('text') for b in blocks):
                    text_turn = True
            elif isinstance(content, list):
                if any(isinstance(b, dict) and str(b.get('text', '')).startswith('[Request interrupted') for b in content):
                    broke = True
                for b in content:
                    if isinstance(b, dict) and b.get('type') == 'tool_result' and str(b.get('tool_use_id')) in by_id:
                        action = by_id[str(b['tool_use_id'])]
                        action['result'], action['error'] = text_of(b.get('content')), bool(b.get('is_error'))
    return {'model': model, 'tokens': tokens, 'context': context, 'actions': actions, 'cwd': cwd, 'first': first,
            'last': last, 'closing': text_turn, 'said': said, 'broke': broke, 'damaged': damaged}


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
    return short(str(model).replace('claude-', ''), 6) or '?'


def where(sid, rest):
    """The first file at projects/*/<sid>/<rest>, or None."""
    found = glob.glob(os.path.join(PROJECTS_NOW[0], '*', sid, rest))
    return found[0] if found else None


PROJECTS_NOW = [PROJECTS]   # set by screen(), so that tests and the hook can point at another folder


def past_runs(now):
    """{kind: durations (seconds) of its newest HISTORY_RUNS finished runs} in the last HISTORY_DAYS days, by the stored
    agentType, without temp folder projects. One read serves every row of a screen."""
    metas = []
    for path in glob.glob(os.path.join(PROJECTS_NOW[0], '*', '*', 'subagents', 'agent-*.meta.json')):
        if path.split(os.sep)[-4].startswith(TEMP_PROJECTS):
            continue
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if now - mtime <= HISTORY_DAYS * 86400:
            metas.append((mtime, path))
    metas.sort(reverse=True)
    found = collections.defaultdict(list)
    for _, path in metas:
        meta = load(path)
        if not isinstance(meta, dict) or not meta.get('finished') or not isinstance(meta.get('agentType'), str):
            continue
        kind = meta['agentType']
        if len(found.get(kind, ())) >= HISTORY_RUNS:
            continue
        log = path[:-len('.meta.json')] + '.jsonl'
        began = first_time(log)
        try:
            ended = os.path.getmtime(log)
        except OSError:
            continue
        if began and ended > began:
            found[kind].append(ended - began)
    return dict(found)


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


def read_file(path):
    """Up to READ_CAP bytes of a regular file, or None. A FIFO, device or folder is never read, and opening never
    blocks."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except (OSError, ValueError, TypeError):
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        chunks, left = [], READ_CAP
        while left > 0:
            chunk = os.read(fd, left)
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
        return b''.join(chunks)
    except OSError:
        return None
    finally:
        os.close(fd)


def plan_steps(info):
    """(done, total) of the plan file this orchestrator writes, or None."""
    for action in reversed(info['actions']):
        path = str(action['input'].get('file_path') or '')
        if action['name'] in ('Write', 'Edit', 'MultiEdit') and re.match(r'^plan-.*\.md$', os.path.basename(path)):
            if not os.path.isabs(path) and info['cwd']:
                path = os.path.join(info['cwd'], path)
            data = read_file(path)
            if data is None:
                return None
            lines = data.decode('utf-8', 'replace').splitlines()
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


# --- the orchestrators of the last day: the Ended list and what runs for Overlaps

def notices(path):
    """{agent id: (status, epoch)}: the newest thing the parent transcript was told about each background agent."""
    found = {}
    try:
        with open_file(path) as f:
            for line in f:
                if b'<task-notification>' not in line or b'<status>' not in line:
                    continue
                try:
                    at = timestamp(json.loads(line).get('timestamp')) or 0
                except (ValueError, AttributeError, RecursionError):
                    continue
                for block in line.decode('utf-8', 'replace').split('<task-notification>')[1:]:
                    ids, _, rest = block.partition('<status>')
                    for aid in re.findall(r'<task-id>(\w+)</task-id>', ids):
                        found[aid] = (rest.partition('</status>')[0], at)
    except OSError:
        pass
    return found


def last_active(log, aid):
    """When this agent or any agent under it last wrote its transcript."""
    folder, children = os.path.dirname(log), collections.defaultdict(list)
    for path in glob.glob(os.path.join(glob.escape(folder), 'agent-*.meta.json')):
        meta = load(path)
        if isinstance(meta, dict) and meta.get('parentAgentId'):
            children[str(meta['parentAgentId'])].append(os.path.basename(path)[len('agent-'):-len('.meta.json')])
    newest, todo, seen = 0, [aid], set()
    while todo:
        one = todo.pop()
        if one in seen:
            continue
        seen.add(one)
        todo += children[one]
        try:
            newest = max(newest, os.path.getmtime(os.path.join(folder, f'agent-{one}.jsonl')))
        except OSError:
            pass
    return newest


def report_of(info):
    """The final report: what it handed back, else the text it closed on."""
    for action in reversed(info['actions']):
        if action['name'] == 'SubagentHandback':
            return str(action['input'].get('message') or '')
    return info['said'] if info['closing'] else ''


# An orchestrator reports to the chat, so it writes "the user" for you. A sentence asks when it names one of them and a
# clause of it has a word for asking, and that clause neither says no nor says it is done. In "Not pushed: needs your
# yes" the "not" is an aside. Code in backticks is left out, as `None` says no to nothing.
WHO = re.compile(r"(?i)\byour?s?\b|\bplease\b|\bthe user\b(?! (?:id|name|table|record|model|object|account)\b)")
ASK = re.compile(r"(?i)\b(?:a?wait(?:s|ing)?|need(?:s|ed)?|requir\w+|block(?:ed|s)?|approv\w+|decid\w+|decisions?"
                 r"|confirm\w*|pick|choose|open for|yes|ok(?:ay)?|go-ahead|call|sign)\b")
NO_ASK = re.compile(r"(?i)\b(?:no|not|nothing|none|never|without(?! your)|n/a)\b|n['’]t\b"
                    r"|(?<!be )\b(?:approved|confirmed|decided|signed|answered|got|gave|came)\b")
ASIDE = re.compile(r"(?i)^\W{0,6}(?:no|not)\b(?:(?!\byou|\buser)[^:,]){0,40}[:,]")
SENTENCE = re.compile(r'(?<=[.!?;])[*_]*\s+')          # "**Needs your yes.** I did not" is two sentences
CLAUSE = re.compile(r'(?i),\s+|\s(?=(?:and|but|so|because)\s)')
TICKED = re.compile(r'`[^`]*`')


def waits(sentence):
    s = ASIDE.sub('', TICKED.sub('', sentence))
    return bool(WHO.search(s)) and any(ASK.search(c) and not NO_ASK.search(c) for c in CLAUSE.split(s))


def verdict(report):
    """"asks" when the last lines of a final report ask the user something or wait for their yes, call or decision, else
    "". Handing back alone asks nothing."""
    lines = [x.strip().rstrip('*_)"\'` ') for x in re.sub(r'```.*?```', '', report, flags=re.S).splitlines() if x.strip()]
    return 'asks' if any(x.endswith('?') or any(map(waits, SENTENCE.split(x))) for x in lines[-12:]) else ''


def last_written(path):
    """When the user last wrote in this chat, 0 when never. A message typed while the chat was busy is a queued command.
    Notices and other agents' messages are queued too, so only origin kind "human" counts."""
    newest = 0
    try:
        with open_file(path) as f:
            for line in f:
                if b'"human"' not in line:   # spares the parse of nearly every line of a long chat
                    continue
                try:
                    entry = json.loads(line)
                    said = entry
                    if entry.get('type') == 'attachment' and entry['attachment'].get('type') == 'queued_command':
                        said = entry['attachment']
                    elif entry.get('type') != 'user':
                        continue
                    if said['origin']['kind'] == 'human':
                        newest = max(newest, timestamp(entry.get('timestamp')) or 0)
                except (ValueError, AttributeError, KeyError, TypeError, RecursionError):
                    continue
    except OSError:
        pass
    return newest


def tasks(now, paused):
    """One dict per orchestrator of the last day, newest first."""
    found, told = [], {}
    for log in glob.glob(os.path.join(PROJECTS_NOW[0], '*', '*', 'subagents', 'agent-*.jsonl')):
        try:
            mtime = os.path.getmtime(log)
            if now - mtime > DAY:
                continue
            meta = load(log[:-len('.jsonl')] + '.meta.json')
            if not isinstance(meta, dict) or meta.get('agentType') != 'orchestrator':
                continue
            info = parse(log)
            if not info:
                continue
            aid = os.path.basename(log)[len('agent-'):-len('.jsonl')]
            folder = os.path.dirname(os.path.dirname(log))   # projects/<project>/<chat>
            parent = (os.path.join(folder, 'subagents', f'agent-{meta["parentAgentId"]}.jsonl') if meta.get('parentAgentId')
                      else folder + '.jsonl')
            if parent not in told:
                told[parent] = notices(parent)
            status, at = told[parent].get(aid, ('', 0))
            last = info['last'] or mtime
            handed_back = bool(info['actions']) and info['actions'][-1]['name'] == 'SubagentHandback'
            dead = bool((status in ('failed', 'killed', 'stopped') and at >= last - 60) or info['broke']
                        or meta.get('stoppedByUser'))
            if dead:
                state = 'failed'
            elif handed_back or meta.get('finished'):
                state = 'done'
            elif paused or now - last_active(log, aid) < route.RUN_TTL:
                state = 'running'
            else:
                state = 'failed'   # it stopped writing over an hour ago without a report
            asks = '' if dead else verdict(report_of(info))   # a report it closed on counts, marked finished or not
            found.append({'sid': os.path.basename(folder), 'id': aid, 'task': meta.get('description') or aid, 'state': state,
                          'start': info['first'] or mtime, 'last': last, 'asks': asks, 'info': info, 'chat': folder + '.jsonl'})
        except Exception:
            continue
    return sorted(found, key=lambda t: -t['last'])


ENDED = 'Ended, needs a next step (not counted above)'


def ended_lines(rows, counted):
    """The ended orchestrators whose report asks the user something, until the user writes in that chat. `counted` holds
    (session, agent id) of the agents that have a row above."""
    out, wrote = [], {}
    for t in rows:
        if not t['asks'] or (t['sid'], t['id']) in counted:
            continue
        if t['chat'] not in wrote:
            wrote[t['chat']] = last_written(t['chat'])
        if wrote[t['chat']] <= t['last']:
            left = f'  {chat_name(t["sid"], [t])}  needs you  '
            out.append(left + short(t['task'], 100 - len(left)))
    return ['', ENDED] + out if out else []


# --- the jobs a limit on agents at once held back

HELD = 'Held by a limit, not sent'


def chat_cwd(sid):
    """The folder a chat works in, from the first lines of its own transcript, or ''."""
    try:
        with open_file(where_chat(sid)) as f:
            for _, line in zip(range(50), f):
                try:
                    cwd = json.loads(line).get('cwd')
                except (ValueError, AttributeError, RecursionError):
                    continue
                if isinstance(cwd, str) and cwd:
                    return cwd
    except (OSError, TypeError):
        pass
    return ''


def where_chat(sid):
    """The chat's own transcript, or None."""
    found = glob.glob(os.path.join(glob.escape(PROJECTS_NOW[0]), '*', f'{glob.escape(sid)}.jsonl'))
    return found[0] if found else None


def held_lines(now, cwds):
    """One row per held job of every chat (H3). `cwds` holds the folders already known by chat."""
    out = []
    for job in route.held_jobs():
        sid = job['chat']
        name = name_of(sid, cwds.get(sid) or chat_cwd(sid))
        left = f'  {clean(name):<16}  held-{job["id"]:<3} {span(max(0, now - job["t"])):>5}  '
        out.append(left + short(job['description'], 100 - len(left)))
    return ['', HELD] + out + ['  `drop held-<n>` at the start of a line of a message drops one.'] if out else []


# --- the plans those tasks wrote

def read_text(path):
    data = read_file(path)
    return None if data is None else data.decode('utf-8', 'replace')


def braces(token, cap=None):
    """(`a/{b,c}` as a/b and a/c in order, whether it was cut short). Parts are counted before they are built, so the
    built and pending paths together never pass `cap` (BRACE_CAP): a token that would expand past it stops there. A
    path over ENTRY_CAP is never built."""
    cap = BRACE_CAP if cap is None else cap
    if token.count('{') > 3:
        return ([token], False) if len(token) <= ENTRY_CAP else ([], True)
    done, todo, cut = [], [token], False
    while todo:
        text = todo.pop()
        found = re.search(r'\{([^{}]*,[^{}]*)\}', text)
        if not found:
            if len(text) > ENTRY_CAP:
                cut = True
            elif len(done) >= cap:
                return done, True
            else:
                done.append(text)
            continue
        if len(done) + len(todo) + found.group(1).count(',') + 1 > cap:
            return done, True
        head, tail = text[:found.start()], text[found.end():]
        if len(head) + len(tail) > ENTRY_CAP:
            cut = True
            continue
        for part in reversed(found.group(1).split(',')):
            if len(head) + len(part) + len(tail) > ENTRY_CAP:
                cut = True
            else:
                todo.append(head + part.strip() + tail)
    return done, cut


def owned(text):
    """(the backticked paths a plan lists as owned, whether any were lost to a limit). They sit in a table column headed
    Owns, under a heading about owned files, or on an `Owns:` line. OWN_CAP, running out of tries, BRACE_CAP and
    ENTRY_CAP each cut the list short."""
    cells, column, header, under = [], None, None, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('|'):
            row = [c.strip() for c in line.strip('|').split('|')]
            if re.match(r'^\|[\s:|-]+\|$', line):
                column = next((i for i, c in enumerate(header or []) if c.lower().startswith('own')), None)
            elif column is not None and column < len(row):
                cells.append(row[column])
            header = row
            continue
        column = header = None
        if line.startswith('#'):
            under = bool(re.match(r'#+\s*(owns\b|owned\b|files owned)', line, re.I))
        elif under or re.match(r'[-*\s]*(owns|owned files)\s*:', line, re.I):
            cells.append(line)
    paths, tries, cut = set(), 4 * OWN_CAP, False   # a capped plan keeps OWN_CAP entries, and overlaps() says cut short
    for cell in cells:
        for token in re.findall(r'`([^`]+)`', cell):
            if tries <= 0:
                return paths, True
            found, lost = braces(token, min(BRACE_CAP, tries))
            cut = cut or lost
            for path in found:
                tries -= 1
                if len(path) > ENTRY_CAP:
                    cut = True
                elif re.match(r'^[^\s\x00-]\S*$', path) and ('/' in path or '.' in path):
                    paths.add(path)
                    if len(paths) >= OWN_CAP:
                        return paths, True
    return paths, cut


def plans(info, cap=None):
    """{plan path: (project root, text)} for every plan this orchestrator wrote or edited that can still be read. A plan
    over `cap` bytes has None for its text."""
    found = {}
    for action in info['actions']:
        path = str(action['input'].get('file_path') or '')
        if action['name'] not in CHANGES or action['error'] or not path.endswith('.md'):
            continue
        path = os.path.normpath(os.path.join(info['cwd'] or '/', os.path.expanduser(path)))
        at = re.search(r'/docs/(plans/.*|work/(.*/)?plan[^/]*)\.md$', path)
        if not at:
            continue
        data = read_file(path)
        if data is not None:
            text = None if cap is not None and len(data) > cap else data.decode('utf-8', 'replace')
            found[os.path.realpath(path)] = (os.path.realpath(path[:at.start()] or '/'), text)
    return found


def specs(path, text):
    """The specs a plan cites, the one with the plan's own name first."""
    names = []
    for line in text.splitlines():
        if 'off limits' not in line.lower():
            names += [n for n in re.findall(r'\bspecs/([\w.-]+?)\.md\b', line) if n not in names]
    return sorted(names, key=lambda n: n != os.path.basename(path)[:-len('.md')])


# --- Overlaps: among running orchestrators only

# A repo's own config can make git run code, so nothing here runs git: the file system alone says what changed.

def repo_top(folder):
    """The nearest folder at or above this one that holds a .git entry, or None."""
    if not os.path.isdir(folder):
        return None
    while not os.path.lexists(os.path.join(folder, '.git')):
        above = os.path.dirname(folder)
        if above == folder:
            return None
        folder = above
    return folder


def changed(root, since, deadline=None):
    """(paths of a repo changed after `since`, whether the walk was cut short). A file counts by its own time. A
    folder whose own time is later, with nothing new directly inside, lost or renamed something (a delete, a rename,
    a copy that kept the old time), so it is listed as `folder/`. No symlink is followed. Skipped folders, nested
    repos and docs/work are not walked. An unreadable folder, WALK_CAP or the deadline cuts the walk short. The walk is
    breadth first, so a cut loses the deepest paths."""
    found, seen, cut = [], 0, False
    deadline = time.monotonic() + WALK_WAIT if deadline is None else deadline
    notes = os.path.join(root, 'docs', 'work')
    folders = collections.deque([root])
    while folders:
        folder = folders.popleft()
        if folder != root and os.path.lexists(os.path.join(folder, '.git')):
            continue
        try:
            # Known limit: any newer child explains the folder, skipped ones too (.git after a `git status`,
            # .DS_Store, node_modules, docs/work), so a delete or rename beside one is not seen.
            moved, explained = os.stat(folder, follow_symlinks=False).st_mtime > since, False
            with os.scandir(folder) as entries:
                for entry in entries:
                    seen += 1
                    if seen > WALK_CAP or time.monotonic() > deadline:
                        return found, True
                    try:
                        new = entry.stat(follow_symlinks=False).st_mtime > since
                        explained = explained or new
                        if entry.name in SKIPPED or entry.path == notes:
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if not (folder == root and entry.name in SKIPPED_TOP):
                                folders.append(entry.path)
                        elif new:
                            found.append(entry.path)
                    except FileNotFoundError:
                        explained = True   # gone while walked
            if moved and not explained:
                found.append(folder.rstrip('/') + '/')
        except FileNotFoundError:
            pass
        except OSError:
            cut = True   # unreadable: the walk goes on but cannot say it saw everything
    return found, cut


def covers(entry, path):
    """Whether an owned entry (a file, a folder or a pattern) takes in this path."""
    return path == entry or path.startswith(entry.rstrip('/') + '/') or fnmatch.fnmatchcase(path, entry)


def named(paths, root):
    shown = [short((p[len(root) + 1:] or './') if p.startswith(root + '/') else p, NAME_CAP) for p in sorted(paths)]
    return ', '.join(shown[:SHOWN]) + (f' (+{len(shown) - SHOWN} more)' if len(shown) > SHOWN else '')


def overlaps(rows):
    live = {}       # plan path -> (root, owned entries as absolute paths, specs)
    owner = {}      # plan path -> the task that wrote it, so one task's two plans are no overlap
    tops, started = {}, []   # folder -> repo top; (task, its repos or folders)

    def top(folder):
        if folder not in tops:
            tops[folder] = repo_top(folder)
        return tops[folder]

    capped, total = set(), 0   # plans skipped for PLAN_CAP or whose owned entries hit a limit
    for t in rows:
        if t['state'] != 'running':
            continue
        roots = set()
        try:
            for path, (root, text) in plans(t['info'], PLAN_CAP).items():
                roots.add(root)
                try:
                    if text is None:   # skipped, but still a plan, so its own file is not ownerless
                        capped.add(path)
                        live[path], owner[path] = (root, set(), []), id(t)
                        continue
                    found, cut = owned(text)
                    found = sorted(found)
                    keep = found[:max(0, OWNED_TOTAL - total)]
                    if cut or len(keep) < len(found):
                        capped.add(path)
                    total += len(keep)
                    entries = {os.path.normpath(os.path.join(root, os.path.expanduser(p))) for p in keep}
                    live[path] = (root, entries, specs(path, text))
                    owner[path] = id(t)
                except Exception:
                    continue
        except Exception:
            pass
        if t['info']['cwd']:
            roots.add(os.path.realpath(t['info']['cwd']))
        started.append((t, {top(r) or r for r in roots}))

    out = []
    deadline = time.monotonic() + WALK_WAIT   # one bound for the owned twice check, every repo's walk and owner check
    plan_names, late = sorted(live), False
    for i, a in enumerate(plan_names):
        for b in plan_names[i + 1:]:
            if owner[a] == owner[b]:
                continue
            who = f'({short(os.path.basename(a))}, {short(os.path.basename(b))})'
            if not late:   # past the deadline, later pairs go unchecked: the line that hit it said cut short
                both = set()
                for x in live[a][1]:
                    for y in live[b][1]:   # the deadline is checked on every match: one long pattern is slow to compile
                        if time.monotonic() > deadline:
                            late = True
                            break
                        if covers(x, y):
                            both.add(y)
                        elif time.monotonic() > deadline:
                            late = True
                            break
                        elif covers(y, x):
                            both.add(x)
                    if late:
                        break
                if both or late:
                    cut = late or a in capped or b in capped
                    out.append(f'owned twice  {named(both, live[a][0]) or "none seen"}  {who}'
                               f'{" (cut short)" if cut else ""}')
            if live[a][0] == live[b][0]:
                for name in sorted(set(live[a][2]) & set(live[b][2])):
                    out.append(f'same spec  docs/specs/{name}.md  {who}')
    entries = [e for _, owns, _ in live.values() for e in owns]
    for repo in sorted({r for _, roots in started for r in roots if top(r) == r}):
        files, cut = changed(repo, min(t['start'] for t, roots in started if repo in roots), deadline)
        cut = cut or bool(capped)   # an owned list that was cut short can leave owned files looking ownerless
        loose = []
        for p in files:
            if p in live or p == os.path.join(repo, 'docs', 'STATE.md'):
                continue
            seen = None   # True: an entry covers it, False: the deadline came first
            for e in entries:   # the deadline is checked on every match, as in the pair check
                if time.monotonic() > deadline:
                    seen = False
                    break
                if covers(e, p):
                    seen = True
                    break
            if seen is False:
                cut = True
                break
            if seen is None:
                loose.append(p)
        if loose or cut:
            out.append(f'no owner  {short(os.path.basename(repo))}: {named(loose, repo) or "none seen"}'
                       f'{" (walk cut short)" if cut else ""}')
    times = {}   # root -> ([(path, own time)], whether DECISIONS_CAP cut the decisions folder short)

    def stamps(root):
        if root not in times:
            found, cut = [], False
            try:
                found.append((os.path.join(root, 'docs', 'PROJECT.md'), os.path.getmtime(os.path.join(root, 'docs', 'PROJECT.md'))))
            except OSError:
                pass
            folder = os.path.join(root, 'docs', 'decisions')
            if os.path.isdir(folder) and not os.path.islink(folder):
                try:
                    with os.scandir(folder) as listing:
                        for n, entry in enumerate(listing):
                            if n >= DECISIONS_CAP:
                                cut = True
                                break
                            try:
                                found.append((entry.path, entry.stat(follow_symlinks=False).st_mtime))
                            except OSError:
                                pass
                except OSError:
                    cut = True
            times[root] = found, cut
        return times[root]

    for t, roots in started:
        for root in sorted(roots):
            found, cut = stamps(root)
            late = [path for path, when in found if when > t['start']]
            if late or cut:
                out.append(f'changed since "{short(t["task"])}" started  {named(late, root) or "none seen"}'
                           f'{" (cut short)" if cut else ""}')
    return ['', 'Overlaps'] + out if out else []


# --- Used most: what used the limits in this window (R8 to R14)

REPLY = re.compile(rb'\{[^{}\[\]\\]*"message":\{"model":"([^"\\]*)","id":"([^"\\]*)","type":"message","role":"assistant"')


@functools.lru_cache(None)
def price(model):
    """(the key in PRICES this model is counted at, whether it is listed itself)."""
    name = str(model).lower()
    for key in sorted(PRICES, key=len, reverse=True):
        if re.search(rf'{key}(?!\d|-\d{{1,2}}(?!\d))', name):   # opus-4 is not opus-4-9, but it is opus-4-20250514
            return key, True
    return next((key for key in PRICES if key.split('-')[0] in name), FALLBACK), False


def counts(usage):
    """(input, 5 minute cache write, 1 hour cache write, cache read, output, price factor) of one usage record. Some copies
    have zeros at the top and the real numbers in `iterations`, so the larger of the two counts."""
    def read(u):
        def n(source, key):
            value = source.get(key) if isinstance(source, dict) else 0
            if type(value) is int and value > MOST:
                raise ValueError('no real count')
            return value if type(value) is int and value > 0 else 0
        split = u.get('cache_creation')
        long = n(split, 'ephemeral_1h_input_tokens')
        brief = max(n(split, 'ephemeral_5m_input_tokens'), n(u, 'cache_creation_input_tokens') - long)
        return n(u, 'input_tokens'), brief, long, n(u, 'cache_read_input_tokens'), n(u, 'output_tokens')
    parts = usage.get('iterations')
    parts = [read(p) for p in parts if isinstance(p, dict)] if isinstance(parts, list) else []
    best = max(read(usage), tuple(map(sum, zip(*parts))) or (0,) * 5, key=sum)
    return (*best, (2 if usage.get('speed') == 'fast' else 1) * (1.1 if usage.get('inference_geo') == 'us' else 1))


def weight(model, fresh, brief, long, cached, output, factor=1):
    key = price(model)[0]
    limit, over = LONG_PROMPT.get(key, (0, None))
    prices = over if over and fresh + brief + long + cached > limit else PRICES[key]
    return factor * sum(n * p for n, p in zip((fresh, brief, long, cached, output), prices))


def reply(line, at):
    """(time, message id, model, counts, copied by a fork) of a transcript line with "usage" at `at`, or None when it is no
    reply. The text before the usage is not parsed when the line starts as replies do. ValueError: a damaged line."""
    entry, head = None, REPLY.match(line)
    if head:
        try:
            entry = json.loads(b'{"message":{' + line[at:])
            if 'context_management' in entry['message'] and 'type' in entry and 'timestamp' in entry:   # the message's own usage
                entry['message'].update(model=head[1].decode(), id=head[2].decode())
            else:
                entry = None
        except (ValueError, TypeError, KeyError):
            entry = None
    if entry is None:
        entry = json.loads(line)
    message = entry.get('message') if isinstance(entry, dict) and entry.get('type') == 'assistant' else None
    if not isinstance(message, dict) or not isinstance(message.get('usage'), dict):
        return None
    when = timestamp(entry.get('timestamp'))
    return when and (when, message.get('id'), str(message.get('model')), counts(message['usage']), bool(entry.get('forkedFrom')))


def joined(a, b):
    """Two copies of one message as (model, counts, forked): the largest of each count."""
    return a[0], tuple(map(max, a[1], b[1])), a[2] and b[2]


def scan(path, start, end):
    """({message id: (model, counts, forked)} written since `start`, damaged lines), or None for a file that cannot be read.
    It reads from the end and stops at the OLD_LINES-th reply in a row older than `start`, as a line can be out of order.
    A reply dated after `end` counts as damaged."""
    try:
        with open_file(path) as f:
            data = f.read()
    except OSError:
        return None
    found, bad, first, old, at = {}, set(), 0, 0, data.rfind(b'"usage"')   # first: where the lines of the window begin
    while at >= 0:
        if data[at - 1:at] == b'\\':   # inside a string
            at = data.rfind(b'"usage"', 0, at)
            continue
        begin, stop = data.rfind(b'\n', 0, at) + 1, data.find(b'\n', at)
        stop = len(data) if stop < 0 else stop
        try:
            got = reply(data[begin:stop], at - begin)
        except (ValueError, RecursionError, OverflowError):
            got = bad.add(begin)
        if got and got[0] < start:
            first, old = first if old else stop + 1, old + 1
            if old == OLD_LINES:
                break
        elif got and got[0] > end:
            bad.add(begin)
        elif got:
            first = old = 0
            mid = got[1] if got[1] and isinstance(got[1], str) else (path, begin)
            found[mid] = joined(found[mid], got[2:]) if mid in found else got[2:]
        at = data.rfind(b'"usage"', 0, begin)
    if data.count(b'\n', first) != data.count(b'}\n', first) or not data.endswith(b'\n'):   # a line that ends half way
        begin = first
        for line in data[first:].split(b'\n'):
            if line.strip() and not line.endswith(b'}'):
                try:
                    whole = isinstance(json.loads(line), dict)
                except (ValueError, RecursionError):
                    whole = False
                if not whole:
                    bad.add(begin)
            begin += len(line) + 1
    return found, sum(begin >= first for begin in bad)


def scan_into(out, todo, groups, start, end, parent):
    """A forked reader: take groups until none is left, then write what scan gives to `out`. It never returns. It holds none
    of the parent's files, and once a second it looks whether the parent is still there."""
    try:
        signal.signal(signal.SIGALRM, lambda *_: os.getppid() != parent and os._exit(1))
        signal.setitimer(signal.ITIMER_REAL, 1, 1)
        null = os.open(os.devnull, os.O_RDWR)
        for fd in range(3):
            os.dup2(null, fd)
        for low, high in zip((3, *sorted((out, todo))), (*sorted((out, todo)), 1024)):
            os.closerange(low + (low in (out, todo)), high)
        done = {}
        while taken := os.read(todo, 1):
            done.update((path, scan(path, start, end)) for path in groups[taken[0]])
        with open(out, 'wb') as f:
            f.write(marshal.dumps(done))
    finally:
        os._exit(0)


def scans(sizes, start, end):
    """{path: what scan gives}, over a few processes when there is much to read."""
    paths, found, readers = sorted(sizes, key=sizes.get, reverse=True), {}, {}
    if sum(sizes.values()) > SERIAL:
        groups, parent = [paths[i::32] for i in range(32)], os.getpid()
        todo, fill = os.pipe()
        os.write(fill, bytes(range(32)))   # each reader takes the next group from here
        os.close(fill)
        try:
            for _ in range(min(8, os.cpu_count() or 1)):
                come, out = os.pipe()
                try:
                    pid = os.fork()
                    if not pid:
                        scan_into(out, todo, groups, start, end, parent)
                    readers[pid] = come
                except OSError:   # no more processes: those that started read it all
                    os.close(come)
                    break
                finally:
                    os.close(out)
            for pid, come in readers.items():
                with open(come, 'rb', closefd=False) as f:
                    data = f.read()
                try:
                    found.update(marshal.loads(data))
                except (EOFError, ValueError, TypeError):
                    pass   # this reader died, so its files are read below
        finally:
            os.close(todo)
            for pid, come in readers.items():
                os.close(come)
                os.kill(pid, signal.SIGKILL)   # only when this was cut short: else it is over already
                os.waitpid(pid, 0)
    return {path: found[path] if path in found else scan(path, start, end) for path in paths}


def used_window(now, week):
    """(when the window began, the section's first line), from the cached reading."""
    key, length, name, last = (('week', 7 * DAY, 'weekly', '7 days') if week else ('session', burst.WINDOW, '5 hour', '5 hours'))
    end = ((usage.cached() or {}).get(key) or {}).get('resets_at')
    found = (burst.reading() or (None,) * 4)[3 if week else 2]
    if found and not end:
        return now - length, f'Used most in the last {last} ({found[0]:.0f}% used, reset time unknown)'
    if not end or not now < end <= now + length + 60:
        return now - length, f'Used most in the last {last} (?% used, no current reading of the limit)'
    return end - length, f'Used most this {name} window ({f"{found[0]:.0f}" if found else "?"}% used)'


def absent(error, path):
    """Whether nothing is there, which is normal. A link to something that is gone is there."""
    return isinstance(error, (FileNotFoundError, NotADirectoryError)) and not os.path.lexists(path)


def listing(folder, unread):
    """[(name, path, whether it is a plain file)] of a folder, without hidden names. A folder that is there and cannot be
    listed is added to `unread`."""
    try:
        with os.scandir(folder) as found:
            return [(e.name, e.path, e.is_file(follow_symlinks=False)) for e in found if not e.name.startswith('.')]
    except OSError as e:
        if not absent(e, folder):
            unread.append(folder)
        return []


def transcripts(root, unread):
    """The path of each chat's transcript and of each agent's transcript and record. Folders that cannot be listed go in
    `unread`. A chat with no `subagents` folder started no agent."""
    for _, project, plain in listing(root, unread):
        for name, path, plain in () if plain else listing(project, unread):
            if name.endswith('.jsonl'):
                yield path
            inner = [] if plain else listing(os.path.join(path, 'subagents'), unread)
            flows = [f for name, path, _ in inner if name == 'workflows' for f in listing(path, unread)]
            for files in (inner, *(listing(path, unread) for name, path, plain in flows if name.startswith('wf_') and not plain)):
                yield from (path for name, path, _ in files if name.startswith('agent-'))


def used_lines(now, week=False):
    """The section, or [] when nothing was used. A node is (chat folder, agent id, the folder of
    its workflow or ''), with the id '' for the main chat itself."""
    start, title = used_window(now, week)
    logs, metas, stats, lost, broken, unsaved, unread = {}, {}, {}, 0, 0, 0, []
    for path in transcripts(PROJECTS_NOW[0], unread):
        chat, _, name = path.rpartition(f'{os.sep}subagents{os.sep}')
        flow, aid = os.path.split(name)
        aid = aid[len('agent-'):]
        if path.endswith('.meta.json'):
            metas[chat, aid[:-len('.meta.json')], flow] = path
        elif path.endswith('.jsonl'):
            logs[(chat, aid[:-len('.jsonl')], flow) if chat else (path[:-len('.jsonl')], '', '')] = path
    for node, path in [*logs.items(), *((n, p) for n, p in metas.items() if n not in logs)]:
        try:
            found = os.stat(path)
        except OSError as e:
            if not absent(e, path):
                lost, broken = lost + (node in logs), broken + (node not in logs)
            continue
        if found.st_mtime >= start:
            if node in logs:
                stats[node] = found
            else:
                unsaved += 1   # a run in a temp folder or by a script leaves only its record
    read = scans({logs[n]: s.st_size for n, s in stats.items()}, start, now + 60)
    lost += sum(got is None for got in read.values())
    damaged = sum(got[1] for got in read.values() if got)

    best = {}   # message id -> (its rank, node, message): a copy counts once, in the first file that is no fork
    for node, s in stats.items():
        born = getattr(s, 'st_birthtime', s.st_ctime)
        for mid, message in (read[logs[node]] or ({},))[0].items():
            rank, old = (message[2], born, logs[node]), best.get(mid)
            if old:
                message = joined(old[2], message)
            best[mid] = (rank, node, message) if not old or rank < old[0] else (*old[:2], message)
    own, unlisted = {}, collections.Counter()
    for _, node, (model, n, _) in best.values():
        if sum(n[:5]):
            cost = weight(model, *n)
            mine = own.setdefault(node, [0, 0, collections.Counter()])
            mine[0] += cost
            mine[1] += sum(n[:5])
            mine[2][model] += cost
            if not price(model)[1]:
                unlisted[model] += cost

    records, above, todo = {}, {}, sorted(stats)
    known = {n[:2]: n for n in sorted({*logs, *metas}, reverse=True)}   # an agent outside a workflow comes before one inside
    while todo:   # the agents above one count too, even when they wrote nothing in this window
        node = todo.pop()
        if node not in records:
            records[node] = record(metas[node]) if node in metas else {}
            up = (node[0], records[node].get('parentAgentId') or '', node[2])
            up = up if up in logs or up in metas else known.get(up[:2])   # the same workflow first
            if up and up[1]:
                above[node] = up
                todo.append(up)
    for node in sorted(records):   # agents that name each other as parents: the circle is cut
        seen = {node}
        while node in above:
            if above[node] in seen:
                del above[node]
                break
            node = above[node]
            seen.add(node)

    def line_up(node):
        """This node and those above it, the top one last."""
        out = [node]
        while out[-1] in above:
            out.append(above[out[-1]])
        return out
    total = {}   # node -> [weight, tokens, last write, running], everything under it included
    for node in records:
        cost, tokens, _ = own.get(node, (0, 0, None))
        wrote = stats[node].st_mtime if node in stats else 0
        going = now - wrote <= IDLE and not (records[node].get('finished') or records[node].get('stoppedByUser'))
        for one in line_up(node):
            t = total.setdefault(one, [0, 0, 0, False])
            total[one] = [t[0] + cost, t[1] + tokens, max(t[2], wrote), t[3] or going]

    ups = {node: line_up(node) for node, t in total.items() if t[1]}
    broken += sum(1 for node in ups if node[1] and not records[node])
    everything = [sum(total[n][i] for n in ups if n not in above) for i in (0, 1)]
    order = sorted(ups, key=lambda n: (-round(total[n][0]), len(ups[n]), n))   # a parent comes before its children
    tops = [n for n in order if n not in above][:USED_ROWS]
    shown, under = set(tops), collections.Counter()
    for node in order:
        top = ups[node][-1]
        if node != top and above[node] in shown and under[top] < USED_UNDER and 100 * total[node][0] >= everything[0]:
            shown.add(node)
            under[top] += 1
    rest = [everything[i] - sum(total[n][i] for n in tops) for i in (0, 1)]
    exact = [100 * w / (everything[0] or 1) for w in [total[n][0] for n in tops] + [max(0, rest[0])]]
    share = [int(x) for x in exact]
    for i in sorted(range(len(exact)), key=lambda i: share[i] - exact[i])[:round(sum(exact)) - sum(share)]:
        share[i] += 1   # the largest remainders round up, so the shares add to 100
    shares = dict(zip(tops, share))

    def numbers(percent, tokens, model=''):
        size = f'{tokens / 1e9:.1f}B' if tokens >= 1e9 else tokens_text(tokens)
        return f'{f"{percent}%" if percent else "<1%":>7}  {size:>6}  {model:<6}  '

    def label(node):
        if node[1]:
            return type_of({'type': records[node].get('agentType')}), records[node].get('description') or 'no description'
        sid = os.path.basename(node[0])
        return 'main chat', name_of(sid, chat_cwd(sid))

    def rows(node, depth=0):
        """Its row, then the rows of the shown agents under it that are in the same part."""
        (kind, what), meta = label(node), records[node]
        models = own[node][2] if node in own else {}
        percent = shares[node] if node in shares else min(shares[ups[node][-1]], round(100 * total[node][0] / everything[0]))
        text = f'{"  " * depth}{short(kind, 12):<{max(14 - 2 * depth, len(short(kind, 12)) + 2)}}'
        out = [(numbers(percent, total[node][1], family(max(models, key=models.get) if models else meta.get('model') or '')),
                text + short(what, 68 - len(text)), span(max(0, now - total[node][2])))]
        for child in order:
            if child in shown and above.get(child) == node and total[child][3] == total[node][3]:
                out += rows(child, depth + 1)
        return out

    def ended(top):
        """The shown agents under a running row that ended, below a line that names the row."""
        out = [r for n in order if n in shown and n in above and ups[n][-1] == top and not total[n][3] and total[above[n]][3]
               for r in rows(n, 1)]
        return out and [(' ' * len(numbers(0, 0)), f'under {short(label(top)[1], 32)}, still running, counted above', ''), *out]

    notes = [f'No listed price for {short(m, 40)}, counted as {price(m)[0]}.' for m, _ in unlisted.most_common(3)]
    root = PROJECTS_NOW[0]
    if root in unread or not os.path.lexists(root):
        notes.append(f'Could not read: the projects folder{"" if root in unread else " (missing)"}, so no chat or agent is counted.')
    elif lost or damaged or broken or unread:
        notes.append('Could not read: ' + ', '.join(f'{n} {what}{"" if n == 1 else "s"}' for n, what in (
            (lost, 'transcript'), (damaged, 'damaged line'), (broken, 'agent record'), (len(unread), 'folder')) if n)
            + (f' (any chats or agents in {"it" if len(unread) == 1 else "them"} left out).' if unread else '.'))
    if unsaved:
        notes.append(f'Not counted: {unsaved} agent{"" if unsaved == 1 else "s"} with no saved transcript.')
    if not ups and not notes:
        return []
    out = [title, 'Estimates from tokens weighted by model price. Share of what this machine used.', *notes]
    for part, going in (('running now', True), ('finished, stopped or idle', False)):
        lines = [r for n in tops if total[n][3] == going for r in rows(n)]
        lines += [r for n in tops if total[n][3] and not going for r in ended(n)]
        if lines:
            wide = max(len(text) for _, text, _ in lines)
            out += ['', part, '  share  tokens  model   what' + ('' if going else f'{"ago":>{wide + 3}}')]
            out += [head + (text if going else f'{text:<{wide}}  {ago:>5}'.rstrip()) for head, text, ago in lines]
    if rest[1]:
        out += ['', numbers(share[-1], rest[1]) + 'everything not listed']
    return out


# --- the screen

def clock(epoch):
    return time.strftime('%H:%M', time.localtime(epoch))


def clean(text):
    """Text from a log or a file name, safe to print: each control or format character (newline, tab, ESC,
    C0, C1, DEL, bidi marks such as U+202E) becomes ?, so no name moves the cursor, colours or reorders the screen."""
    return ''.join(c if c == ' ' or c.isprintable() else '?' for c in str(text))


def short(text, n=WIDTH):
    text = ' '.join(clean(text).split())
    return text if len(text) <= n else text[:n - 1] + '~'


def tokens_text(n):
    return str(n) if n < 1000 else f'{n // 1000}k' if n < 1_000_000 else f'{n / 1_000_000:.1f}M'


def type_of(s):
    """The type a row starts with, from its spawn record."""
    kind = route.agent_type(s.get('type'))
    if s.get('save'):
        return 'save'
    if kind == 'orchestrator':
        return kind
    if kind in ('review-worker', 'security-worker'):
        return 'reviewer'
    if kind.startswith('worker-') or kind.endswith('-worker') or kind == 'web-researcher':
        return 'worker'
    return s.get('type') or '?'


def agent(s):
    """What one spawn record and its transcript show."""
    sid, aid = s['sid'], s.get('child')
    meta = record(where(sid, f'subagents/agent-{aid}.meta.json') or '') if aid else {}
    log = where(sid, f'subagents/agent-{aid}.jsonl') if aid else None
    return {'sid': sid, 'id': aid, 'type': type_of(s), 'kind': meta.get('agentType') or s.get('type') or '?', 'meta': meta,
            'parent': meta.get('parentAgentId') or s.get('parent') or 'main', 'start': s['t'], 'log': log,
            'info': parse(log) if log else None, 'unbound': not aid,
            'task': meta.get('description') or s.get('desc') or s.get('prompt') or aid or 'starting'}


def agents(now, state, paused=None):
    """(counted, held, waited) rows. Counted are the records the limit across all chats counts, so the rows cannot drift
    from it. Held are the agents a pause keeps past that. Waited are spawns too old to count that still have no agent."""
    counted = burst.subagents()
    seen = {(s['sid'], s.get('child'), s['t']) for s in counted}
    held, waited = [], []
    ref = min(now, paused) if paused else now   # a held agent does not age out while paused
    for path in glob.glob(os.path.join(state, 'spawns-*.json')):
        sid = os.path.basename(path)[len('spawns-'):-len('.json')]
        try:
            if ref - os.path.getmtime(path) >= route.IDLE_LOG:
                continue
            spawns = route.sound((load(path) or {}).get('spawns', []))
            for s in route.live(spawns):
                if (sid, s.get('child'), s['t']) in seen:
                    continue
                if paused and s['t'] <= ref and route.active(s, spawns, ref):
                    held.append({**s, 'sid': sid})
                elif not s.get('child') and not s.get('stopped') and BLOCKED <= now - s['t'] < BLOCKED_END:
                    waited.append({**s, 'sid': sid})
        except (OSError, AttributeError, KeyError, TypeError):
            continue   # a log that makes no sense gives no rows
    groups = [[agent(s) for s in g] for g in (counted, held, waited)]
    found = [a for g in groups for a in g]
    for a in found:
        under = [c for c in found if a['id'] and c['sid'] == a['sid'] and c['parent'] == a['id']]
        a['children'] = [c['id'] for c in under if c['id']]
        a['waiting'] = len([c for c in under if c not in groups[2]])
    return groups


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


def first_line(going):
    """The 5-hour and weekly use from the cached reading, and what runs against the limit across all chats."""
    found = burst.reading()
    five, week = found[2:] if found else (None, None)
    text = f'5h {five[0]:.0f}%' if five else '5h ?'
    if five and five[1]:
        text += f' (resets {clock(five[1])})'
    return f'{text}  week {f"{week[0]:.0f}%" if week else "?"}  all {going}/{burst.AT_ONCE}'


def screen(now=None, state=None, projects=None, week=False):
    now = time.time() if now is None else now
    state = state or usage.STATE
    PROJECTS_NOW[0] = projects or PROJECTS
    paused = pause.since(now, state)
    past = functools.lru_cache(None)(lambda: past_runs(now))   # read once, when a row first needs it
    counted, held, waited = agents(now, state, paused)
    rows = counted + held + waited
    for a in rows:
        info = a['info']
        a['written'] = os.path.getmtime(a['log']) if a['log'] else 0
        a['own'] = max([x for x in (info and info['last'], a['written']) if x] or [a['start']])
        a['model'] = family((info and info['model']) or a['meta'].get('model'))
        a['tokens'] = info['tokens'] if info else 0
        a['actions'] = info['actions'] if info else []
    by_id = {a['id']: a for a in rows if a['id']}
    warnings, cuts, cheaper = [], [], []
    for a in rows:
        a['quiet'] = now - activity(a, by_id)
        name = short(a['task'])
        if a['info'] and a['info']['damaged']:
            n = a['info']['damaged']
            warnings.append(f'! could not read  {name}  {n} damaged line{"" if n == 1 else "s"}')
        pending = next((x for x in reversed(a['actions']) if x['result'] is None), None)
        blocked = None
        if paused:   # every held agent would look idle or blocked
            pass
        elif a.get('unbound') and a['start'] and now - a['start'] >= BLOCKED:
            blocked = f'! blocked {int((now - a["start"]) // 60)} min  {name}  has waited to start (slot or approval)'
        elif pending and pending['name'] not in WAITS and a['quiet'] >= BLOCKED:
            blocked = f'! blocked {int(a["quiet"] // 60)} min  {name}  waiting on {short(pending["name"])} (approval or a long run)'
        if blocked:
            warnings.append(blocked)
        elif not paused and a['quiet'] >= IDLE and not a.get('unbound') and not (pending and pending['name'] in WAITS and waiting_on_child(a, by_id)):
            last = a['actions'][-1]['name'] if a['actions'] else 'nothing yet'
            warnings.append(f'! idle {int(a["quiet"] // 60)} min  {name}  last: {short(last)}')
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
    out = [first_line(len(counted) + len(headless))]
    try:
        import awake
        out += filter(None, [awake.line(), awake.lid_line()])
    except Exception:
        pass   # the screen never breaks on it
    flag = paused and pause.held(now, state)
    if flag and flag['reason'] == 'usage':
        out.insert(0, f'PAUSED at {pause.hard()}% usage until {clock(flag["until"])}. It lifts by itself then, or type /unpause.')
    elif flag and flag['reason'] == 'battery':
        out.insert(0, f'PAUSED on low battery since {clock(paused)}. It lifts when the Mac is on mains, or type /unpause.')
    elif paused:
        out.insert(0, f'PAUSED by you since {clock(paused)} ({int((now - paused) // 60)} min). Type /unpause to continue.')
    if burst.lifted(state):   # /override is on
        import guard
        out += filter(None, [guard.waiting_chats()])
    try:
        import slowburn
        warnings += slowburn.warnings(now, PROJECTS_NOW[0], {a['sid'] for a in counted} if not paused else set())
    except Exception:
        pass   # the screen never breaks on it
    if warnings:
        out += ['', 'Warnings'] + warnings
    ids, held_ids = ({(a['sid'], a['id']) for a in g if a['id']} for g in (counted, held))
    if counted or headless:
        out += ['', f'{"agent":<{LEFT}} {"model":<6} {"tok":>5} {"run":>5}  {"state":<14} left']
        for sid, group in by_chat(counted):
            out.append(heading(sid, group, state, now))
            out += [row_line(a, depth, lost and (sid, a['parent']) not in held_ids, now, past) for a, depth, lost in tree(group)]
        if headless:
            out.append('background')
        for run in headless:
            left = f'  {"background":<16}claude -p, pid {run["pid"]}'
            out.append(f'{left:<{LEFT}} {"?":<6} {"?":>5} {minutes(now - run["start"]):>5}  {"":<14} no estimate')
    else:
        out += ['', 'No agents running.']
    if held:
        out += ['', 'Paused, not counted']
        for sid, group in by_chat(held):
            out.append(chat_name(sid, group))
            out += [row_line(a, depth, lost and (sid, a['parent']) not in ids, now) for a, depth, lost in tree(group)]
    out += [line for _, line in sorted(cuts + cheaper)[:3]]
    day = []
    try:
        day = tasks(now, paused)
        out += ended_lines(day, ids | held_ids)
    except Exception:
        pass   # a section that cannot be read is left out
    try:
        cwds = {a['sid']: a['info']['cwd'] for a in rows if a['info'] and a['info']['cwd']}
        cwds.update((t['sid'], t['info']['cwd']) for t in day if t['info']['cwd'])
        out += held_lines(now, cwds)
    except Exception:
        pass
    try:
        out += overlaps(day)
    except Exception:
        pass
    try:
        used = used_lines(now, week)
        out += [''] + used if used else []
    except Exception as e:
        out += ['', f'Used most: could not be read ({type(e).__name__}).']
    return '\n'.join(out[:1] + out[1:])


def by_chat(rows):
    """(session, its rows oldest first), the chat with the oldest row first."""
    chats = {}
    for a in sorted(rows, key=lambda a: a['start']):
        chats.setdefault(a['sid'], []).append(a)
    return chats.items()


def chat_name(sid, group):
    cwd = next((a['info']['cwd'] for a in group if a['info'] and a['info']['cwd']), '')
    return name_of(sid, cwd)


def name_of(sid, cwd):
    return f'{short(os.path.basename(cwd) or "?", 11)}#{clean(sid[:4])}'


def heading(sid, group, state, now):
    spawns = (load(os.path.join(state, f'spawns-{sid}.json')) or {}).get('spawns', [])
    going = route.main_agents(spawns, now)
    heads = sum(1 for s in going if s.get('type') == 'orchestrator')
    return (f'{chat_name(sid, group)}  orchestrators {heads}/{route.ORCHESTRATORS_AT_ONCE}  '
            f'agents {len(going)}/{route.AGENTS_AT_ONCE}')


def tree(group):
    """(row, depth, parent missing) for one chat's rows, each once, every row under the one that started it."""
    at = {a['id']: i for i, a in enumerate(group) if a['id']}
    under, tops = {}, []
    for i, a in enumerate(group):
        if a['parent'] in at:
            under.setdefault(at[a['parent']], []).append(i)
        else:
            tops.append((i, a['parent'] != 'main'))
    seen, out = set(), []

    def walk(i, depth, lost):
        if i in seen:
            return
        seen.add(i)
        out.append((group[i], depth, lost))
        for c in under.get(i, []):
            walk(c, depth + 1, False)
    for i, lost in tops:
        walk(i, 0, lost)
    for i in range(len(group)):   # what is left hangs in a circle
        walk(i, 0, True)
    return out


def minutes(seconds):
    return f'{int(max(0, seconds) // 60)}m'


def row_line(a, depth, lost, now, past=None):
    info, elapsed = a['info'], max(0, now - a['start'])
    left = f'{"  " * (min(depth, DEPTH) + 1)}{short(a["type"], 15):<16}'
    mark = ' parent?' if lost else ''
    left += short(a['task'], LEFT - len(left) - len(mark)) + mark
    if a['unbound']:
        state = 'starting'
    elif a['waiting']:
        state = f'waiting on {a["waiting"]}'
    else:
        state = f'idle {minutes(now - max(a["start"], a["written"]))}'
    head = f'{left:<{LEFT}} {a["model"]:<6} {tokens_text(a["tokens"]):>5} {minutes(elapsed):>5}  '
    ahead = estimate(a, info, elapsed, past) if past else ''
    pad = max(len(state), min(14, 99 - len(head) - len(ahead)))   # a long 'left' takes the state's spare room
    line = f'{head}{state:<{pad}} {ahead}'.rstrip()
    return line if len(line) <= 100 else line[:99] + '~'


def span(seconds):
    m = int(seconds // 60)
    return f'{m}m' if m < 60 else f'{m // 60}h{m % 60:02}'


def time_left(runs, elapsed):
    """(what one row shows, whether it is a range), from the durations of past runs of its kind (A7)."""
    if len(runs) < MIN_SAMPLES:
        return 'no estimate', False
    if elapsed > statistics.quantiles(runs, n=10, method='inclusive')[8]:
        return 'longer than usual', False
    left = [run - elapsed for run in runs if run > elapsed]
    if len(left) < MIN_SAMPLES:
        return 'no estimate', False
    low, _, high = statistics.quantiles(left, n=4, method='inclusive')
    low, high = span(low), span(high)
    return f'{low[:-1] if low.endswith("m") and high.endswith("m") else low}-{high} left', True


def estimate(a, info, elapsed, past):
    """The 'left' column of a running row: how long it may still need, and an orchestrator's plan steps."""
    if a.get('unbound'):
        return 'no estimate'
    text, ranged = time_left(past().get(a['kind'], []), elapsed)
    if a['kind'] == 'orchestrator':
        if ranged:
            text = '~' + text   # rough
        steps = info and plan_steps(info)
        if steps:
            text += f', {steps[0]}/{steps[1]} steps'
    return text


def main():
    try:
        print(screen(week=sys.argv[1:] == ['week']))
    except Exception as e:   # a status screen must never be the thing that breaks
        print(f'agentview: could not read the logs ({type(e).__name__}).')


if __name__ == '__main__':
    main()
