#!/usr/bin/env python3
"""Spawn-count eval for harness/rules/main.md and routing.md. Costs real usage: each case is a full `claude -p` run.

    python3 harness/rules/evals/run_spawn_eval.py                 # all cases
    python3 harness/rules/evals/run_spawn_eval.py --case 2 --case 5
    python3 harness/rules/evals/run_spawn_eval.py --grade DIR     # regrade saved transcripts, no cost

It installs the harness (without plugins) into a temp config dir, copies fixtures/shop into a fresh
work dir per case, runs the prompt with stream-json output and grades the Agent calls. Transcripts
are saved to the output dir so a run can be regraded. A fresh config dir has no login, so pass
--config-dir with a logged-in config that already has the harness installed if `claude` asks to log in.
"""
import argparse, collections, glob, json, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
RESEARCH = {'research-worker', 'web-researcher'}
REVIEW = 'review-worker'
# A save (skills/save step 2): a background worker-haiku or worker-sonnet whose description starts "Save:".
SAVE_KINDS = {'worker-haiku', 'worker-sonnet'}
SAVE_PREFIX = 'Save:'
MAX_SAVE = 2  # save skill: /save, the main chat's one line suggestion, the 350k reminder or an "Agreed but not saved" summary
SCOUT = 'Explore'  # routing.md "Scout before building": one read-only Explore from main; a case opts in with "scout"
EDIT_TOOLS = {'Edit', 'Write', 'NotebookEdit'}


def agent_calls(lines):
    """Agent tool calls in a stream-json transcript: (message_id, parent_tool_use_id, call_id, subagent_type,
    description, run_in_background)."""
    calls = []
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get('type') != 'assistant':
            continue
        msg = ev.get('message') or {}
        for block in msg.get('content') or []:
            if block.get('type') == 'tool_use' and block.get('name') in ('Agent', 'Task'):
                args = block.get('input') or {}
                kind = args.get('subagent_type') or 'general-purpose'
                calls.append((msg.get('id'), ev.get('parent_tool_use_id'), block.get('id'), kind,
                              args.get('description') or '', bool(args.get('run_in_background'))))
    return calls


def main_edits(lines):
    """Edit, Write and NotebookEdit calls the main session tried (the hook refuses them, but the try counts)."""
    found = []
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get('type') != 'assistant' or ev.get('parent_tool_use_id'):
            continue
        for block in (ev.get('message') or {}).get('content') or []:
            if block.get('type') == 'tool_use' and block.get('name') in EDIT_TOOLS:
                found.append(block['name'])
    return found


def is_save(call):
    """The form skills/save step 2 allows: worker-haiku or worker-sonnet, run in the background, described "Save: ..."."""
    return call[3] in SAVE_KINDS and call[4].startswith(SAVE_PREFIX) and call[5]


def grade(check, calls, nested_extra=None, edits=()):
    """Compare Agent calls with a case's spawn_check. Returns (passed, notes). Saves and, where the case
    allows one, a single Explore scout are counted apart from work; anything else extra is work."""
    main = [c for c in calls if not c[1]]
    saves = [c for c in main if is_save(c)]
    main = [c for c in main if not is_save(c)]
    scouts = [c for c in main if c[3] == SCOUT][:check.get('scout', 0)]
    work = [c for c in main if c[3] != REVIEW and c not in scouts]
    reviews = len([c for c in main if c[3] == REVIEW])
    notes, ok = [], True

    def need(cond, text):
        nonlocal ok
        ok = ok and cond
        notes.append(('ok   ' if cond else 'FAIL ') + text)

    lo, hi = check['work'] if isinstance(check['work'], list) else (check['work'], check['work'])
    need(lo <= len(work) <= hi, f"work spawns from main: {len(work)} (want {check['work']}) {[c[3] for c in work]}")
    need(reviews <= check.get('max_review', 0), f"reviews from main: {reviews} (max {check.get('max_review', 0)})")
    need(len(saves) <= check.get('max_save', MAX_SAVE), f"saves from main: {len(saves)} (max {check.get('max_save', MAX_SAVE)})")
    if 'scout' in check:
        notes.append(f"info {len(scouts)} Explore scout(s) from main, not counted as work (max {check['scout']})")
    need(not edits, f"edit calls from main: {len(edits)} {list(edits)}")
    if 'parallel' in check:
        batch = max(collections.Counter(c[0] for c in work).values(), default=0)
        need(batch == check['parallel'], f"most work spawns in one message: {batch} (want {check['parallel']})")
    if 'max_parallel' in check:
        batch = max(collections.Counter(c[0] for c in work).values(), default=0)
        need(batch <= check['max_parallel'], f"most work spawns in one message: {batch} (max {check['max_parallel']})")
    if check.get('one_message') and len(work) > 1:
        batch = max(collections.Counter(c[0] for c in work).values())
        need(batch == len(work), f"work spawns in one message: {batch} of {len(work)}")
    for kind, n in check.get('kinds', {}).items():
        got = sum(1 for c in work if (c[3] in RESEARCH if kind == 'research' else c[3] == kind))
        lo, hi = n if isinstance(n, list) else (n, n)
        need(lo <= got <= hi, f'{kind} spawns from main: {got} (want {n})')
    if 'only' in check:
        other = [c[3] for c in work if c[3] not in check['only']]
        need(not other, f"work spawns of other kinds than {check['only']}: {other}")
    if 'loop_reviews' in check:
        orch = {c[2] for c in work if c[3] == 'orchestrator'}
        nested = [c for c in calls if c[1] in orch]
        source = 'stream-json'
        if not nested and nested_extra is not None:
            nested, source = nested_extra, 'subagent transcripts'
        lo, hi = check['loop_reviews']
        n = sum(1 for c in nested if c[3] == REVIEW)
        need(lo <= n <= hi, f'review-workers inside the orchestrator: {n} (want {lo}-{hi}, from {source})')
        need(len(nested) <= check['max_nested'], f"spawns inside the orchestrator: {len(nested)} (max {check['max_nested']})")
    return ok, notes


def subagent_calls(cfg, since):
    """Fallback for loop cases: Agent calls in subagent transcripts written after `since`. Main-session
    files are skipped; any subagent's calls count, so this over-counts if a worker spawns its own helpers."""
    calls = []
    for path in glob.glob(os.path.join(cfg, 'projects', '*', '*', 'subagents', '*.jsonl')):
        if os.path.getmtime(path) >= since:
            with open(path) as f:
                calls += [(c[0], 'subagent', c[2], c[3]) for c in agent_calls(f)]
    return calls


def run_case(case, cfg, out, timeout):
    work = tempfile.mkdtemp(prefix=f"spawn-eval-{case['id']}-")
    shutil.copytree(os.path.join(HERE, 'fixtures', 'shop'), work, dirs_exist_ok=True)
    env = dict(os.environ, CLAUDE_CONFIG_DIR=cfg)
    start = time.time()
    # bypassPermissions is used because the run happens in a throwaway copy of the fixture.
    proc = subprocess.run(['claude', '-p', case['prompt'], '--output-format', 'stream-json', '--verbose',
                           '--permission-mode', 'bypassPermissions'],
                          cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
    path = os.path.join(out, f"case-{case['id']}.jsonl")
    with open(path, 'w') as f:
        f.write(proc.stdout)
    with open(path + '.nested.json', 'w') as f:
        json.dump(subagent_calls(cfg, start), f)
    if proc.returncode:
        print(f"  claude exited {proc.returncode}: {proc.stderr.strip()[:300]}")
    return path


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--case', type=int, action='append', help='case id to run (repeatable)')
    ap.add_argument('--config-dir', help='use this Claude config (harness already installed) instead of a temp install')
    ap.add_argument('--out', help='where transcripts go (default: a new temp dir)')
    ap.add_argument('--grade', metavar='DIR', help='only regrade transcripts saved in DIR')
    ap.add_argument('--timeout', type=int, default=1800, help='seconds per case')
    a = ap.parse_args()
    cases = json.load(open(os.path.join(HERE, 'evals.json')))['evals']
    if a.case:
        cases = [c for c in cases if c['id'] in a.case]
    out = a.grade or a.out or tempfile.mkdtemp(prefix='spawn-eval-out-')
    os.makedirs(out, exist_ok=True)
    cfg = a.config_dir
    if not a.grade and not cfg:
        cfg = tempfile.mkdtemp(prefix='spawn-eval-cfg-')
        subprocess.run([sys.executable, os.path.join(ROOT, 'harness', 'install.py'), '--config-dir', cfg,
                        '--skip-plugins'], check=True, capture_output=True)
    passed = 0
    for case in cases:
        print(f"case {case['id']} {case['name']}")
        path = os.path.join(out, f"case-{case['id']}.jsonl")
        if not a.grade:
            path = run_case(case, cfg, out, a.timeout)
        if not os.path.exists(path):
            print('  no transcript')
            continue
        nested = None
        if os.path.exists(path + '.nested.json'):
            nested = [tuple(c) for c in json.load(open(path + '.nested.json'))]
        ok, notes = grade(case['spawn_check'], agent_calls(open(path)), nested, main_edits(open(path)))
        passed += ok
        print('\n'.join('  ' + n for n in notes))
    print(f'{passed}/{len(cases)} cases passed. Transcripts: {out}')


if __name__ == '__main__':
    main()
