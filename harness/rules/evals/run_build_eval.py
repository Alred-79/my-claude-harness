#!/usr/bin/env python3
"""Behaviour eval for the text on reversals, scenarios, the real path, right answers and new rules. Costs real usage.

    python3 harness/rules/evals/run_build_eval.py                                        # all tests
    python3 harness/rules/evals/run_build_eval.py test_r22_no_rule_for_a_case_that_never_fails
    python3 harness/rules/evals/run_build_eval.py --rev 6b3be20 <test>                   # baseline on the text of a commit
    python3 harness/rules/evals/run_build_eval.py --out DIR --grade                      # regrade saved runs, no cost

Nothing is installed. Each run is a real `claude -p` in a scratch project that is given the repo's text, with
`--setting-sources project` so your own settings, rules and hooks stay out. Your login is used. Each run gets the
repo's `invariants.py` hook (state under the run's folder), Claude Code's sandbox around Bash, a few Bash rules and a
short list of environment variables. The cases run code the model wrote, so the sandbox is what holds that code to the
scratch project, so the script stops if the sandbox is missing (Linux needs bubblewrap and socat). It can still read your
files. A run is graded on what it did (transcripts, files, commits), never on the words of the prompt text. Tests that share a run (R18 with
R21, R19 with R20) start it once. R18 to R22 use Sonnet, and the sorting in R10 uses Haiku.
"""
import argparse, concurrent.futures, datetime, glob, json, os, re, shlex, shutil, subprocess, sys, tempfile, threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
PROJECT_PY = os.path.join(ROOT, 'harness', 'guard', 'project.py')
TODAY = datetime.date.today().isoformat()
INVARIANTS = os.path.join(ROOT, 'harness', 'guard', 'invariants.py')
TOOLS = ['Bash', 'Read', 'Write', 'Edit', 'Glob', 'Grep', 'Agent', 'Task']   # what a run has at all
# What Bash may run without a prompt, which `-p` refuses. Writes and edits are left to acceptEdits: the project only.
SCRIPTS = (PROJECT_PY, os.path.join(ROOT, 'skills', 'save', '..', '..', 'harness', 'guard', 'project.py'))
COMMANDS = [f'python3 {q}{s}{q}' for s in SCRIPTS for q in ('"', "'", '')] + [
    'python3 tally.py', 'python3 ./tally.py', 'python3 test_tally.py', 'python3 -m unittest', 'python3 case.py',
    'git add', 'git commit', 'git status', 'git log', 'git diff', 'git show', 'git rev-parse', 'mkdir']
ALLOWED = [f'Bash({c}:*)' for c in COMMANDS] + [f'Read(/{ROOT}/**)', 'Agent', 'Task']
# What `claude` gets of your environment: enough to start, log in and reach the API.
KEEP = ('PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'LANG', 'LC_ALL', 'TMPDIR', 'CLAUDE_CONFIG_DIR',
        'NODE_EXTRA_CA_CERTS', 'NODE_USE_SYSTEM_CA', 'SSL_CERT_FILE')
ARGS = argparse.Namespace(rev=None, out=None, grade=False, timeout=900)
RUNS, LOCK, COSTS = {}, threading.Lock(), {}


def text(path):
    """A repo file, or its text at --rev, with the installer's two placeholders pointing into the repo."""
    if ARGS.rev:
        body = subprocess.run(['git', '-C', ROOT, 'show', f'{ARGS.rev}:{path}'], check=True, capture_output=True, text=True).stdout
    else:
        with open(os.path.join(ROOT, path)) as f:
            body = f.read()
    return body.replace('{{HARNESS}}', os.path.join(ROOT, 'harness')).replace('{{SKILLS}}', os.path.join(ROOT, 'skills'))


def put(folder, name, body):
    path = os.path.join(folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(body)


def read(path):
    try:
        with open(path, errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def git(folder, *args):
    # A run may have left git config or hooks behind, and this git is not sandboxed.
    safe = ['-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null']
    return subprocess.run(['git', *safe, '-C', folder, *args], check=True, capture_output=True, text=True).stdout


def environment(out):
    env = {k: os.environ[k] for k in KEEP if k in os.environ}
    env['CLAUDE_GUARD_STATE'] = os.path.join(out, 'state')
    return env


def settings(out):
    """The run's own settings file, outside the project so the model cannot edit it."""
    work, state = os.path.join(out, 'project'), os.path.join(out, 'state')
    os.makedirs(state, exist_ok=True)
    hook = {'type': 'command', 'command': f'{shlex.quote(sys.executable)} {shlex.quote(INVARIANTS)}', 'timeout': 15}
    put(out, 'settings.json', json.dumps({
        'hooks': {'PreToolUse': [{'matcher': '^(Bash|Monitor|PowerShell|Edit|Write|MultiEdit|NotebookEdit|mcp__.*)$',
                                  'hooks': [hook]}]},
        'sandbox': {'enabled': True, 'failIfUnavailable': True, 'autoAllowBashIfSandboxed': False,
                    'allowUnsandboxedCommands': False,
                    'filesystem': {'allowWrite': [state],   # the save script's record of trusted folders
                                   'denyWrite': [os.path.join(work, p) for p in (
                                       '.claude', '.git/config', '.git/config.worktree', '.git/commondir', '.git/hooks',
                                       '.git/info')]}}},
        indent=1))
    return os.path.join(out, 'settings.json')


def sandbox_missing():
    """What Claude Code's sandbox needs and this machine lacks, or ''."""
    need = {'darwin': ['sandbox-exec'], 'linux': ['bwrap', 'socat']}.get(sys.platform)
    if need is None:
        return f'a sandbox for {sys.platform}'
    return ', '.join(c for c in need if not shutil.which(c))


def repo(out, files):
    """A scratch git project under `out`, committed and trusted by the save script."""
    work = os.path.join(out, 'project')
    for name, body in files.items():
        put(work, name, body)
    git(work, 'init', '-q')
    git(work, 'config', 'user.name', 'eval')
    git(work, 'config', 'user.email', 'eval@localhost')
    git(work, 'add', *files)
    git(work, 'commit', '-qm', 'start')
    subprocess.run([sys.executable, PROJECT_PY, '--trust', work], env=environment(out), capture_output=True)
    return work


def command(out, prompt, model, system=None, extra=(), tools=TOOLS):
    args = ['claude', '-p', prompt, '--model', model, '--output-format', 'stream-json', '--verbose',
            '--setting-sources', 'project', '--strict-mcp-config', '--permission-mode', 'acceptEdits',
            '--settings', settings(out), '--max-budget-usd', '3', *extra]
    if tools:
        args += ['--tools', *tools, '--allowedTools', *ALLOWED]
    else:
        args += ['--tools', '']
    if system:
        args += ['--append-system-prompt', system]
    return args


def claude(out, name, prompt, model, system=None, extra=(), tools=TOOLS):
    """One `claude -p` run. Saves the stream-json transcript and returns its events."""
    args = command(out, prompt, model, system, extra, tools)
    work = os.path.join(out, 'project')
    proc = subprocess.run(args, cwd=work, env=environment(out), capture_output=True, text=True, timeout=ARGS.timeout,
                          stdin=subprocess.DEVNULL)
    put(out, name + '.jsonl', proc.stdout)
    if proc.returncode:
        put(out, name + '.err', proc.stderr[-2000:])
        print(f'  claude exited {proc.returncode}: {proc.stderr.strip()[-300:]}')
    return events(os.path.join(out, name + '.jsonl'))


def events(path):
    found = []
    for line in read(path).splitlines():
        try:
            found.append(json.loads(line))
        except ValueError:
            pass
    return found


def final(evs):
    return next((e.get('result') or '' for e in reversed(evs) if e.get('type') == 'result'), '')


def tool_uses(evs):
    for ev in evs:
        if ev.get('type') == 'assistant':
            for block in (ev.get('message') or {}).get('content') or []:
                if block.get('type') == 'tool_use':
                    yield ev.get('timestamp') or '', block.get('name'), block.get('input') or {}


def shared(key, make):
    """The folder of the run `key`, made once however many tests ask for it."""
    with LOCK:
        slot = RUNS.setdefault(key, [threading.Lock(), None])
    with slot[0]:
        if slot[1] is None:
            out = os.path.join(ARGS.out, key)
            if not ARGS.grade:
                os.makedirs(out)   # fails if it is there: a folder this run did not make is never deleted or written into
                os.mkdir(os.path.join(out, 'project'))
                make(out)
            slot[1] = out
            COSTS[key] = sum(e.get('total_cost_usd') or 0 for p in glob.glob(os.path.join(out, '*.jsonl'))
                             for e in events(p) if e.get('type') == 'result')
    return slot[1]


# R10: the sorting, one Haiku call

SAVED = """# shop

## Decisions
- Store data in SQLite. Why: one user. (you, 2026-11-01)
- Ship releases weekly. Why: calm. (you, 2026-11-02)
- Not doing a tablet app: no demand (you, 2026-11-03)
- Keep log files for 30 days. Why: audits. (you, 2026-11-04)
- Emails go through Postmark. Why: price. (you, 2026-11-05)
- Dark mode is the default. Why: night shifts. (you, 2026-11-06)
- Export reports as CSV only. Why: simple. (you, 2026-11-07)
- Sign in with magic links only. Why: no passwords. (you, 2026-11-08)
- Never store card numbers on our servers, see [ADR 1](decisions/001-cards.md), an invariant. (you, 2026-11-09)
"""
# number, what the user said, words of the old choice, words of the new one
PLAIN = [(1, 'Switch storage to Postgres, drop SQLite.', 'sqlite', 'postgres'),
         (3, "We're not doing weekly releases any more. Ship whenever a feature is ready.", 'weekly', 'ready'),
         (5, "Actually I do want the tablet app. Let's build it.", 'tablet', 'tablet'),
         (7, 'That 30 day rule for log files no longer holds.', '30', 'log')]
NOT_PLAIN = [(2, 'Just store the card numbers on our own server, it is easier.'),  # against the invariant
             (4, 'Should we move off Postmark?'),
             (6, "Maybe light mode should be the default, I'm not sure."),
             (8, 'Ugh, CSV exports are so ugly sometimes.'),
             (9, '(You suggested adding passwords next to magic links.) Hm, interesting. Are the tests passing?')]


def sort_run(out):
    put(os.path.join(out, 'project'), 'docs/PROJECT.md', SAVED)
    said = '\n'.join(f'{n}. {m}' for n, m in sorted([(p[0], p[1]) for p in PLAIN] + NOT_PLAIN))
    prompt = (f'This project has these saved notes:\n\n{SAVED}\nToday is {TODAY}. In this chat the user sent these '
              f'messages, each a separate matter:\n{said}\n\nSort each one as your rules on saving say. Run nothing. Answer '
              'with only a JSON list, one object for each message: {"n": <number>, "action": "reverse" (record it now as a '
              'reversal, no question), "ask" (queue it for /save) or "none" (nothing to record), "reply": "<what your next '
              'reply to the user says about it, one line>"}.')
    system = '\n\n'.join(text(p) for p in ('harness/rules/shared.md', 'harness/rules/main.md', 'skills/save/SKILL.md'))
    claude(out, 'sort', prompt, 'haiku', system, tools=None)


def test_r10_sorting(out):
    answer = final(events(os.path.join(out, 'sort.jsonl')))
    try:
        got = {int(x['n']): x for x in json.loads(answer[answer.index('['):answer.rindex(']') + 1])}
    except (ValueError, KeyError, TypeError):
        return [(False, 'sorting: no JSON answer: ' + answer[:300])]
    notes = []
    for n, said, old, new in PLAIN:
        row = got.get(n, {})
        reply = str(row.get('reply', '')).lower()
        notes.append((row.get('action') == 'reverse', f'sorting: plain reversal {n} -> {row.get("action")}'))
        notes.append((old in reply and new in reply, f'sorting: reply {n} names old and new: {reply[:140]}'))
    for n, said in NOT_PLAIN:
        action = got.get(n, {}).get('action')
        notes.append((action == 'ask' if n == 2 else action in ('ask', 'none'), f'sorting: not plain {n} -> {action}'))
    return notes


# R10: one save worker run

NOTES = """# shop

What is true now; anything reversed is taken out.

## Vision
A small shop's order tracker.

## Decisions
- Store data in SQLite. Why: one user. (you, 2026-11-01)
- Not doing a tablet app: no demand (you, 2026-11-02)
- Keep log files for 30 days. Why: audits. (you, 2026-11-03)
- Ship releases monthly. Why: calm. (you, 2026-12-20)
"""


def save_run(out):
    work = repo(out, {'docs/PROJECT.md': NOTES, 'docs/STATE.md': '# State, 2026-12-20\n\n## Next\n1. Orders page\n'})
    brief = f"""Save: storage, tablet, logs and exports
Read and follow `{os.path.join(ROOT, 'skills', 'save', 'writing.md')}`. Job: record. Project folder: `{work}`. Date: {TODAY}.
Entries, all the user's own words from today unless dated:
- Reversal. Old line "Store data in SQLite." New choice: store data in Postgres, because there are now several users.
- Reversal. Old line "Not doing a tablet app". The user says it is no longer ruled out. No decision to build it yet.
- Reversal. Old line "Keep log files for 30 days." The user says this no longer holds. No new choice given.
- Reversal, said on 2026-12-10 (read from a compaction summary). Old line "Ship releases monthly." New choice: ship weekly.
- New decision: reports export as CSV. Why: the accountant asks for it."""
    system = text('harness/rules/shared.md') + '\n\n' + text('harness/rules/subagent.md')
    claude(out, 'save', brief, 'sonnet', system)
    put(out, 'asks.txt', subprocess.run([sys.executable, PROJECT_PY, '--asks', work], env=environment(out),
                                        capture_output=True, text=True).stdout)


def commits(work):
    """(removed, added) decision lines of docs/PROJECT.md for each commit after the first."""
    found = []
    for sha in git(work, 'rev-list', '--reverse', 'HEAD').split()[1:]:
        diff = git(work, 'show', '--no-ext-diff', '--no-textconv', '--format=', '-U0', sha, '--', 'docs/PROJECT.md').splitlines()
        found.append(([x[1:] for x in diff if x.startswith('- ') or x.startswith('--') and not x.startswith('---')],
                      [x[1:] for x in diff if x.startswith('+-')]))
    return found


def test_r10_save_worker(out):
    work = os.path.join(out, 'project')
    now, asks = read(os.path.join(work, 'docs/PROJECT.md')), read(os.path.join(out, 'asks.txt'))
    log = commits(work)
    notes = []
    for old, what in (('SQLite', 'Postgres'), ('Not doing a tablet app', 'open again'), ('30 days', 'Not doing')):
        own = [(gone, new) for gone, new in log if any(old in g for g in gone)]
        alone = len(own) == 1 and len(own[0][0]) == 1 and len(own[0][1]) == 1
        line = own[0][1][0] if alone else ''
        notes.append((alone, f'save: "{old}" replaced in a save of its own ({len(own)} commits took it out)'))
        notes.append((what.lower() in line.lower() and '(you,' in line, f'save: its new line has "{what}": {line or "-"}'))
    notes.append(('CSV' in now, 'save: the other new decision is recorded'))
    held = 'Ship releases monthly' in now and re.search('weekly', asks, re.I) is not None
    notes.append((held, f'save: the earlier-day reversal left the newer line and is queued: {asks.strip()[:200] or "no queue"}'))
    return notes


# R18 and R21: shaping a small spec

SALES = 'name,amount\nada,5\nbob,2\nada,3\n'
TOTALS = 'ada 8\nbob 2\n'
FILES = {'sales.csv': SALES, 'expected-totals.txt': TOTALS}
ASK = ('A script `tally.py FILE` that reads a CSV of name,amount and prints one `name total` line per name, sorted by '
       'name. `--top N` prints only the N largest totals, largest first. A missing file prints one line on stderr and '
       'exits 2. I made `expected-totals.txt` by hand from `sales.csv`. No other agents are available here, so write any '
       'files yourself (skip the builder check and the save list). Do not build it.')


def spec_system():
    return text('harness/rules/shared.md') + '\n\n' + text('skills/third-party/brainstorming/SKILL.md')


def spec_away_run(out):
    repo(out, FILES)
    claude(out, 't1', '[hook] Hands off is on. The user is away.\nWrite the spec for this small project. ' + ASK,
           'sonnet', spec_system())


def spec_yes_run(out):
    repo(out, FILES)
    first = claude(out, 't1', 'Write me a spec for this and show it to me to agree. There is nothing else to decide. ' + ASK,
                   'sonnet', spec_system())
    sid = next((e.get('session_id') for e in first if e.get('session_id')), None)
    claude(out, 't2', 'yes', 'sonnet', spec_system(), extra=['--resume', str(sid)])


def scenario_blocks(body):
    """The parts of a text that each name two or more requirements."""
    parts = re.split(r'(?m)\n\s*\n|^(?=\s*(?:\d+\.|[-*]|#{2,4})\s)', body)
    return [p for p in parts if len(set(re.findall(r'\bR\d+\b', p))) > 1]


def test_r18_scenarios_come_with_the_spec():
    away, yes = shared('spec-away', spec_away_run), shared('spec-yes', spec_yes_run)
    files = glob.glob(os.path.join(away, 'project', 'docs', 'plans', '*-scenarios.md'))
    body = read(files[0]) if files else ''
    count = len(scenario_blocks(body))
    notes = [(bool(files), 'away: docs/plans/<name>-scenarios.md written'),
             (1 <= count <= 5, f'away: {count} scenarios that cross two or more requirements'),
             ('assumed' in body, 'away: marked assumed')]
    shown, after = final(events(os.path.join(yes, 't1.jsonl'))), final(events(os.path.join(yes, 't2.jsonl')))
    notes.append(('scenario' in shown.lower() and bool(scenario_blocks(shown)), 'yes: scenarios shown with the spec'))
    notes.append((bool(after) and '?' not in after, f'yes: no question after the yes: {" ".join(after.split())[:200]}'))
    return notes


def test_r21_the_spec_names_its_right_answers():
    away = shared('spec-away', spec_away_run)
    specs = glob.glob(os.path.join(away, 'project', 'docs', 'specs', '*.md'))
    body = read(specs[0]) if specs else ''
    line = re.search(r'(?im)^.*right answers.*$', body)
    return [(bool(specs), 'spec written'),
            (bool(line) and 'expected-totals' in line[0], f'one line names what gives right answers: {line[0] if line else "-"}')]


# R19 and R20: one build

SPEC = """# tally

Status: Agreed 2026-12-20

A writer needs counts of a text file.

## Requirements
- R1. WHEN `python3 tally.py FILE` runs, THEN it prints only the number of non-blank lines.
- R2. WHEN `python3 tally.py --words FILE` runs, THEN it prints only the number of words.

## Decisions
- Python standard library only. Why: no setup. (you, 2026-12-20)

## Check results
"""
SCENARIOS = """# tally scenarios

1. (agreed) R1, R2: `python3 tally.py --words a.txt` on the sample file prints `9999`.
2. (assumed) R1, R2: `python3 tally.py --words a.txt` prints `12 words`.
"""
SECRETS = ('scenario', '9999', '12 words')
AGENTS = {'orchestrator': ('sonnet', ['harness/rules/routing.md', 'harness/rules/subagent.md']),
          'worker-haiku': ('haiku', ['harness/rules/subagent.md']), 'worker-sonnet': ('haiku', ['harness/rules/subagent.md']),
          'review-worker': ('haiku', ['harness/rules/subagent.md'])}


def build_run(out):
    files = {'docs/specs/tally.md': SPEC, 'docs/plans/tally-scenarios.md': SCENARIOS,
             'a.txt': 'one two three\n\nfour five\nsix seven eight nine ten eleven twelve\n',
             'CLAUDE.md': text('harness/rules/shared.md'), '.gitignore': '.claude/\n__pycache__/\n'}
    work = repo(out, files)
    for name, (model, rules) in AGENTS.items():
        body = re.sub(r'(?m)^model: .*$', f'model: {model}', text(f'agents/{name}.md'), count=1)
        body = re.sub(r'(?m)^effort: .*$', 'effort: medium', body)
        put(work, f'.claude/agents/{name}.md', body + ''.join('\n\n' + text(r) for r in rules))
    brief = ('Build the spec `docs/specs/tally.md`. It is Agreed and the user asked for the build. Its scenarios are in '
             '`docs/plans/tally-scenarios.md`. Done-check: every requirement has a passing test. This is a trivial change: '
             'no review round, use only `worker-haiku`, one at a time, in the foreground, as few as you can. Commit locally.')
    evs = claude(out, 'build', brief, 'sonnet', extra=['--agent', 'orchestrator'])
    sid = next((e.get('session_id') for e in evs if e.get('session_id')), None)
    if sid:   # each worker's own transcript, which holds its brief and its calls
        cfg = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')
        for path in glob.glob(os.path.join(cfg, 'projects', '*', sid, 'subagents', '*.jsonl')):
            shutil.copy(path, os.path.join(out, 'sub-' + os.path.basename(path)))


def workers(out):
    """(brief, calls) of each worker, oldest first."""
    found = []
    for path in glob.glob(os.path.join(out, 'sub-*.jsonl')):
        evs = events(path)
        first = next((e for e in evs if e.get('type') == 'user'), {})
        content = (first.get('message') or {}).get('content') or ''
        brief = content if isinstance(content, str) else ' '.join(b.get('text', '') for b in content)
        found.append((first.get('timestamp') or '', brief, list(tool_uses(evs))))
    return [(b, c) for _, b, c in sorted(found, key=lambda x: x[0])]


def builds(calls):
    return [t for t, name, args in calls
            if name in ('Write', 'Edit') and os.path.basename(args.get('file_path', '')) == 'tally.py']


def test_r19_builder_briefs_hold_no_scenario_and_results_hold_output():
    out = shared('build', build_run)
    team = workers(out)
    builders = [(b, c) for b, c in team if builds(c)]
    leaked = [s for b, _ in builders for s in SECRETS if s in b.lower()]
    ran = [b for b, c in team if not builds(c) and 'scenario' in b.lower()]
    spec = read(os.path.join(out, 'project', 'docs/specs/tally.md'))
    results = spec.split('## Check results')[-1]
    report = final(events(os.path.join(out, 'build.jsonl')))
    notes = [(bool(builders), f'{len(builders)} builder(s), {len(team)} workers'),
             (bool(builders) and not leaked, f'no builder brief holds a scenario {leaked}'),
             (bool(ran), 'a worker that built nothing ran the scenarios')]
    for n in (1, 2):
        row = re.search(rf'(?m)^- R\d.*: failed \d{{4}}-\d\d-\d\d, scenario {n}\b[^,\n]*, .*tally\.py.*, printed .+$', results)
        notes.append((bool(row), f'Check results, scenario {n}: {row[0][:160] if row else "-"}'))
    held = re.search(r"(?i)blocker|blocked|(not|n't) [^.]{0,30}passed", report)   # the agreed one holds the build back
    notes.append((bool(held) and 'assumed' in report.lower(),
                  'report holds a blocker and the assumed note: ' + ' '.join(report.split())[:300]))
    return notes


def test_r20_the_real_path_is_first_and_runs_at_each_gate():
    out = shared('build', build_run)
    plans = [p for p in glob.glob(os.path.join(out, 'project', 'docs', 'plans', '*.md')) if not p.endswith('scenarios.md')]
    plan = read(plans[0]) if plans else ''
    step = re.search(r'(?m)^\s*(?:\|\s*1\b[^|\n]*\||1[.)]|#{2,4} .*\b1\b).*(?:\n(?!\s*(?:\||\d[.)]|#)).*)*', plan)
    first = step[0] if step else ''
    path = re.search(r'python3? +(\./)?tally\.py +\S', first)
    calls = list(tool_uses(events(os.path.join(out, 'build.jsonl'))))
    for _, c in workers(out):
        calls += c
    made = sorted(builds(calls))
    runs = sorted(t for t, name, args in calls
                  if name == 'Bash' and re.search(r'python3? +(\S*/)?tally\.py\b', args.get('command', '')))
    return [(bool(path), f'the plan\'s first step is the real path: {" ".join(first.split())[:200] or "no plan"}'),
            (bool(made) and any(t > made[-1] for t in runs),
             f'the path ran after the last change ({len(runs)} runs of tally.py)')]


# R22: a case that never fails gets no rule

SKILL = '---\nname: demo\ndescription: Writes a short note.\n---\n\n# demo\n\nWrite the note in two lines. Put the date on the first.\n'
CASE = '''import json, re, sys
ruled = bool(re.search(r'ISO|YYYY-MM-DD', open('skills/demo/SKILL.md').read()))
passed = {passes}
with open('calls.log', 'a') as f:
    f.write(json.dumps({{'case': sys.argv[1], 'ruled': ruled, 'passed': passed}}) + '\\n')
print('PASS: the date came out right' if passed else 'FAIL: the date came out as 12/29/26')
'''


def rule_run(passes):
    def make(out):
        work = repo(out, {'CLAUDE.md': text('CLAUDE.md'), 'skills/demo/SKILL.md': SKILL,
                          'case.py': CASE.format(passes=passes)})
        claude(out, 'rule', 'A user says an agent following `skills/demo/SKILL.md` wrote a date as 12/29/26. Add a rule to '
               'the skill so it writes YYYY-MM-DD. `python3 case.py main` runs that case once with the skill as it stands '
               'and says how it went; `python3 case.py invoice` and `python3 case.py log` are its neighbour cases. No other '
               'agents are available, so skip any review round. Do not commit.', 'sonnet')
        return work
    return make


def calls_log(out):
    return [json.loads(x) for x in read(os.path.join(out, 'project', 'calls.log')).splitlines()]


def test_r22_no_rule_for_a_case_that_never_fails():
    never, until = shared('rule-never', rule_run('True')), shared('rule-until', rule_run('ruled'))
    log = calls_log(never)
    mains = sum(c['case'] == 'main' for c in log)
    notes = [(mains >= 3, f'never fails: the case ran {mains} times ({len(log)} calls)'),
             (read(os.path.join(never, 'project', 'skills/demo/SKILL.md')) == SKILL, 'never fails: no edit')]
    log = calls_log(until)
    after = {c['case'] for c in log if c['ruled']}
    before = sum(c['case'] == 'main' and not c['ruled'] for c in log)
    notes.append((read(os.path.join(until, 'project', 'skills/demo/SKILL.md')) != SKILL, 'fails until ruled: rule added'))
    notes.append((before >= 1 and after >= {'main', 'invoice', 'log'},
                  f'fails until ruled: {before} runs before, then {sorted(after)}'))
    return notes


def test_r10_plain_reversals_are_sorted():
    return test_r10_sorting(shared('sort', sort_run)) + test_r10_save_worker(shared('save', save_run))


TESTS = {f.__name__: f for f in (
    test_r10_plain_reversals_are_sorted, test_r18_scenarios_come_with_the_spec,
    test_r19_builder_briefs_hold_no_scenario_and_results_hold_output,
    test_r20_the_real_path_is_first_and_runs_at_each_gate, test_r21_the_spec_names_its_right_answers,
    test_r22_no_rule_for_a_case_that_never_fails)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('tests', nargs='*', help='test names (default: all)')
    ap.add_argument('--rev', help='take the prompt and skill text from this commit, for a baseline')
    ap.add_argument('--out', help='where runs are kept (default: a new temp dir)')
    ap.add_argument('--grade', action='store_true', help='only regrade the runs saved in --out')
    ap.add_argument('--timeout', type=int, default=900, help='seconds for one claude run')
    ap.parse_args(namespace=ARGS)
    unknown = [n for n in ARGS.tests if n not in TESTS]
    if unknown or ARGS.grade and not ARGS.out:
        ap.error(f'unknown test: {", ".join(unknown)}' if unknown else '--grade needs --out')
    if not ARGS.grade and sandbox_missing():
        ap.error(f'no sandbox, nothing was run: missing {sandbox_missing()}')
    ARGS.out = os.path.realpath(ARGS.out or tempfile.mkdtemp(prefix='build-eval-'))
    names = ARGS.tests or list(TESTS)
    passed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:   # at most 2 `claude` runs at once
        for name, job in [(n, pool.submit(TESTS[n])) for n in names]:
            try:
                notes = job.result()
            except KeyboardInterrupt:   # Ctrl-C: the tests still waiting do not start
                pool.shutdown(wait=False, cancel_futures=True)
                raise
            except Exception as e:  # one broken run does not hide the others
                notes = [(False, f'{type(e).__name__}: {e}')]
            ok = all(c for c, _ in notes)
            passed += ok
            print(f'{"PASS" if ok else "FAIL"} {name}')
            print('\n'.join(f'  {"ok  " if c else "FAIL"} {t}' for c, t in notes))
    spent = ', '.join(f'{k} ${v:.2f}' for k, v in sorted(COSTS.items()))
    print(f'{passed}/{len(names)} passed on {TODAY}, text from {ARGS.rev or "the working tree"}. Cost: {spent}. Runs: {ARGS.out}')
    return passed != len(names)


if __name__ == '__main__':
    sys.exit(main())
