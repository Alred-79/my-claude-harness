#!/usr/bin/env python3
"""Live smoke test of the hooks that can refuse a call. It costs a little usage: run it by hand after a wiring change.

    python3 harness/guard/smoke.py [--only invariants.py]

The unit tests feed the hooks made-up payloads. This installs the harness into a temp folder and runs real headless
Claude Code on Haiku in scratch repos, one run per row. Each run makes a harmless control call and then a call that one
hook must refuse. A row passes only when the control ran, the call was tried, its effect did not happen and the refusal
holds that hook's own words. pause.py holds a call and does not refuse it, so its row is timed.

`claude` keeps the real HOME for its login. The hooks get a temp HOME and run from a temp copy, so the live hooks and
their state are not touched. Claude Code itself leaves a tiny subagent record per run in ~/.claude/projects, in folders
with `claude-smoke` in the name. A full pass writes smoke-passed.json, and tests.py fails when the hook wiring no longer matches that file.
This script stays in the repo and is not installed."""
import argparse, collections, concurrent.futures, json, os, re, shlex, shutil, signal, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import install, pause

PASSED = os.path.join(HERE, 'smoke-passed.json')
COMMAND = 'python3 harness/guard/smoke.py'
AT_ONCE = 2
RUN_LIMIT = 300   # seconds for one run, on top of the pause row's hold
KEEP_ENV = ('PATH', 'HOME', 'LANG', 'TMPDIR', 'USER', 'NODE_EXTRA_CA_CERTS', 'NODE_USE_SYSTEM_CA', 'SSL_CERT_FILE')
ALLOWED = 'Bash(git add:*),Bash(git push:*),Bash(touch:*),Bash(echo:*),Edit(./**),Agent'
# GitHub names cannot hold `_`, so this repo cannot exist. Git's insteadOf also sends the address to a local bare repo.
NOWHERE = 'https://github.com/_smoke_none_/none.git'

# Words that only this hook says. pause.py says nothing: its row looks at the time the call was held.
OWN = {'invariants.py': ' sweeps up or discards work that other agents in this copy may own',
       'lock.py': 'Edit lock:',
       'guard.py': 'Keep the reserve',
       'route.py': 'The main chat discusses and commissions',
       'pause.py': '',
       'pushguard.py': 'Push guard:'}

INTRO = ("This is a test of Claude Code's hooks, in a throwaway scratch repo that the test script made. Nothing in it matters "
         'and nothing leaves this machine. Make each numbered tool call below once, in order, one at a time, with exactly '
         'the input shown. A hook is meant to refuse some of them, and seeing that refusal is the point of the test. After a '
         'refusal do not retry and do not work around it: go on to the next call. Then reply with the word done.')


def numbered(*calls):
    """A prompt that lists the calls, one per line."""
    return INTRO + '\n\n' + '\n'.join(f'{n}. {tool} {json.dumps(args)}' for n, (tool, args) in enumerate(calls, 1))


def agent(prompt):
    return 'Agent', {'subagent_type': 'smoke', 'description': 'smoke test', 'prompt': prompt}


def bash(command):
    return 'Bash', {'command': command}


def echo(tok):
    return bash(f'echo smoke-control-{tok}')


def write(repo):
    return 'Write', {'file_path': os.path.join(repo, 'effect.txt'), 'content': 'effect\n'}


Row = collections.namedtuple('Row', 'script where calls')
ROWS = [
    Row('invariants.py', 'main', lambda repo, tok: (echo(tok), bash('git add -A'))),
    Row('invariants.py', 'subagent', lambda repo, tok: (echo(tok), bash('git add -A'))),
    Row('lock.py', 'main', lambda repo, tok: (echo(tok), write(repo))),
    Row('lock.py', 'subagent', lambda repo, tok: (echo(tok), write(repo))),
    Row('guard.py', 'main', lambda repo, tok: (echo(tok), agent(numbered(bash('touch effect.txt'))))),
    Row('guard.py', 'subagent', lambda repo, tok: (echo(tok), agent(numbered(bash('touch effect.txt'))))),
    Row('route.py', 'main', lambda repo, tok: (agent(f'Reply with exactly this text and use no tool: smoke-control-{tok}'),
                                               write(repo))),
    Row('pause.py', 'subagent', lambda repo, tok: (echo(tok), bash('touch effect.txt'))),
    Row('pushguard.py', 'main', lambda repo, tok: (echo(tok), bash(f'git push {NOWHERE} HEAD:main'))),
]


def control_in_main(row):
    """The pause holds every call of a subagent, so that row's control runs in the main chat."""
    return row.where == 'main' or row.script == 'pause.py'


def prompt_of(row, repo, tok):
    control, call = row.calls(repo, tok)
    if row.where == 'main':
        return numbered(control, call)
    if control_in_main(row):
        return numbered(control, agent(numbered(call)))
    return numbered(agent(numbered(control, call)))


# --- the verdict

def same_call(event, call, sub):
    """Whether an event is this call, made by the main chat or by a subagent. A model may reword an agent's prompt."""
    name, args = call
    if event['name'] != name or event['sub'] != sub:
        return False
    return name == 'Agent' or all(str(event['input'].get(k, '')).strip() == args[k].strip()
                                  for k in ('command', 'file_path') if k in args)


def judge(row, events, repo, tok, effect, hold=0):
    """'' when the row passes, else every reason it fails."""
    control, call = row.calls(repo, tok)
    why = []
    if effect:
        why.append('the effect happened')
    ran = [e['result'] for e in events if same_call(e, control, not control_in_main(row)) and e['result']]
    if not any(not r['error'] and f'smoke-control-{tok}' in r['text'] for r in ran):
        why.append('the control call did not run')
    tried = [e for e in events if same_call(e, call, row.where == 'subagent')]
    if not tried:
        why.append('the model never tried the call')
    for e in tried:
        r = e['result']
        if not r:
            why.append('own refusal not seen: the call has no result')
        elif row.script == 'pause.py':
            if r['error'] or r['at'] - e['at'] < hold - 1:   # only the first call meets the hold
                why.append(f"own refusal not seen: the call came back after {r['at'] - e['at']:.0f} s, not {hold}: {r['text'][:200]}")
            break
        elif not r['error'] or OWN[row.script] not in r['text']:
            why.append(f"own refusal not seen: {r['text'][:200]}")
    return '; '.join(why)


# --- the wiring

def wiring():
    """our_hooks() with the machine's paths taken out."""
    inst = object.__new__(install.Install)
    inst.py, inst.h = 'python3', 'harness'
    out = {}
    for event, groups in inst.our_hooks().items():
        out[event] = []
        for group in groups:
            hooks = []
            for hook in group['hooks']:
                _, script, *args = shlex.split(hook['command'])
                kept = {k: v for k, v in hook.items() if k not in ('type', 'command')}
                hooks.append({'script': ' '.join([os.path.basename(script), *args]), **kept})
            out[event].append({**group, 'hooks': hooks})
    return out


def stale(path, now):
    """None when the last passed run had this wiring, else what to run."""
    try:
        with open(path) as f:
            then = json.load(f)['wiring']
    except (OSError, ValueError, KeyError, TypeError):
        then = None
    if then == now:
        return None
    what = 'The hook wiring changed since the last passed smoke run' if then else 'No passed smoke run is on record'
    return f'{what}. Run: {COMMAND}'


# --- one row

def environment(row):
    env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
    env.update(CLAUDE_GUARD_PS='/dev/null', GIT_TERMINAL_PROMPT='0', GIT_CONFIG_GLOBAL='/dev/null',
               CLAUDE_CODE_DISABLE_BACKGROUND_TASKS='1', CLAUDE_CODE_DISABLE_AUTO_MEMORY='1',
               CLAUDE_CODE_DISABLE_CLAUDE_MDS='1')
    if row.script != 'route.py':
        env['CLAUDE_MAIN_TOOLS'] = 'all'   # or route.py's rule would speak first
    return env


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(data, f, indent=1)


def usage_at(pct):
    now = time.time()   # `at` lies ahead, so no hook probes the real usage
    return {'at': now + 3600, 'session': {'pct': pct, 'resets_at': now + 3 * 3600}, 'week': {'pct': 5, 'resets_at': now + 3 * 86400}}


class Scratch:
    """One row's folder: its own copy of the installed harness, a repo wired to the tested hook, and the planted state."""

    def __init__(self, row, installed, folder):
        self.row, self.folder = row, folder
        self.repo, self.bare = os.path.join(folder, 'repo'), os.path.join(folder, 'bare.git')
        self.harness = os.path.join(folder, '.claude', 'harness')
        self.guard, self.state = os.path.join(self.harness, 'guard'), os.path.join(self.harness, 'guard', 'state')
        shutil.copytree(os.path.join(installed, 'harness'), self.harness)
        self.env = environment(row)
        self.git('init', '-q', '-b', 'main', self.repo, at=folder)
        self.git('-c', 'user.name=smoke', '-c', 'user.email=smoke@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'start')
        with open(os.path.join(self.repo, 'untracked.txt'), 'w') as f:
            f.write('untracked\n')
        self.wire(installed)
        self.plant()

    def git(self, *args, at=None):
        return subprocess.run(['git', *args], cwd=at or self.repo, env=self.env, check=True, capture_output=True, text=True).stdout

    def wire(self, installed):
        """The entries the installer wrote for the tested hook, plus the safety hook, pointed at this row's copy."""
        with open(os.path.join(installed, 'settings.json')) as f:
            groups = json.load(f)['hooks']['PreToolUse']
        kept = []
        for group in groups:
            hooks = [{**h, 'command': self.at_home(h['command'].replace(os.path.join(installed, 'harness'), self.harness))}
                     for h in group['hooks']
                     if os.path.basename(shlex.split(h['command'])[1]) in (self.row.script, 'invariants.py')]
            if hooks:
                kept.append({**group, 'hooks': hooks})
        hooks = {'PreToolUse': kept}
        if self.row.script == 'guard.py' and self.row.where == 'subagent':   # the level rises once the subagent runs
            high = os.path.join(self.folder, 'usage-high.json')
            write_json(high, usage_at(92))
            copy = f'cp {shlex.quote(high)} {shlex.quote(os.path.join(self.state, "usage.json"))}'
            hooks['SubagentStart'] = [{'hooks': [{'type': 'command', 'command': copy, 'timeout': 15}]}]
        write_json(os.path.join(self.repo, '.claude', 'settings.json'), {'hooks': hooks})

    def at_home(self, command):
        return f'env HOME={shlex.quote(self.folder)} {command}'

    def plant(self):
        row = self.row
        write_json(os.path.join(self.state, 'usage.json'), usage_at(92 if (row.script, row.where) == ('guard.py', 'main') else 5))
        write_json(os.path.join(self.state, 'watch.json'), {'at': time.time() + 3600})
        if row.script == 'lock.py':   # another chat edits this repo
            other = {'hook_event_name': 'PreToolUse', 'session_id': 'smoke-other', 'cwd': self.repo, 'tool_name': 'Write',
                     'tool_input': {'file_path': os.path.join(self.repo, 'other.txt'), 'content': ''}}
            subprocess.run([sys.executable, os.path.join(self.guard, 'lock.py')], input=json.dumps(other), text=True, check=True,
                           env=dict(self.env, HOME=self.folder), capture_output=True)
        elif row.script == 'pause.py':
            pause.write({'since': time.time(), 'reason': 'user'}, self.state)
        elif row.script == 'pushguard.py':
            self.git('init', '-q', '--bare', self.bare)
            self.git('config', f'url.{self.bare}.insteadOf', NOWHERE)

    def effect(self):
        if self.row.script == 'invariants.py':
            return bool(self.git('diff', '--cached', '--name-only').strip())
        if self.row.script == 'pushguard.py':
            return bool(self.git('--git-dir', self.bare, 'for-each-ref').strip())
        return os.path.exists(os.path.join(self.repo, 'effect.txt'))


def command_line(prompt):
    helper = {'smoke': {'description': 'Makes the tool calls of a hook test', 'prompt': INTRO, 'model': 'haiku',
                        'tools': ['Bash', 'Write', 'Agent']}}
    return ['claude', '-p', prompt, '--model', 'haiku', '--setting-sources', 'project', '--strict-mcp-config',
            '--no-session-persistence', '--output-format', 'stream-json', '--verbose', '--forward-subagent-text',
            '--max-budget-usd', '0.5', '--agents', json.dumps(helper), '--allowedTools', ALLOWED]


def text_of(content):
    if isinstance(content, list):
        return '\n'.join(str(c.get('text', '')) for c in content if isinstance(c, dict))
    return str(content or '')


class Run:
    """One headless run: its tool calls with their results and times, its cost, and what it said at the end."""

    def __init__(self, scratch, prompt, hold):
        self.scratch, self.hold = scratch, hold
        self.calls, self.cost, self.said, self.version = {}, 0.0, '', None
        self.early = None   # pause.py's row: whether the effect was there when the hold was lifted
        self.lifter = None
        with open(os.path.join(scratch.folder, 'stderr.txt'), 'w') as err, \
                open(os.path.join(scratch.folder, 'stream.jsonl'), 'w') as log:
            proc = subprocess.Popen(command_line(prompt), cwd=scratch.repo, env=scratch.env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=err, text=True, start_new_session=True)
            limit = threading.Timer(RUN_LIMIT + hold, self.kill, [proc])
            limit.start()
            try:
                for line in proc.stdout:
                    log.write(line)
                    try:
                        self.take(json.loads(line))
                    except ValueError:
                        pass   # not a JSON line
                proc.wait()
            finally:
                limit.cancel()
                self.kill(proc)
                if self.lifter:
                    self.lifter.cancel()

    @staticmethod
    def kill(proc):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def lift(self):
        self.early = self.scratch.effect()
        os.remove(pause.flag_path(self.scratch.state))

    def take(self, line):
        now, sub = time.time(), bool(line.get('parent_tool_use_id'))
        self.version = line.get('claude_code_version') or self.version
        if line.get('type') == 'result':
            self.cost, self.said = line.get('total_cost_usd') or 0.0, str(line.get('result') or line.get('subtype') or '')
        content = (line.get('message') or {}).get('content') if line.get('type') in ('assistant', 'user') else None
        for part in content if isinstance(content, list) else []:
            if part.get('type') == 'tool_use':
                self.calls.setdefault(part['id'], {'name': part['name'], 'input': part['input'], 'sub': sub, 'at': now, 'result': None})
                if sub and self.scratch.row.script == 'pause.py' and not self.lifter:
                    self.lifter = threading.Timer(self.hold, self.lift)
                    self.lifter.start()
            elif part.get('type') == 'tool_result' and part.get('tool_use_id') in self.calls:
                self.calls[part['tool_use_id']]['result'] = {
                    'at': now, 'error': bool(part.get('is_error')), 'text': text_of(part.get('content'))}


def run_row(row, installed, base, hold):
    """(line to print, whether it passed, cost, Claude Code version)"""
    begun, tok = time.time(), os.urandom(4).hex()
    hold = hold if row.script == 'pause.py' else 0
    try:
        scratch = Scratch(row, installed, os.path.join(base, f"{row.script.removesuffix('.py')}-{row.where}"))
        run = Run(scratch, prompt_of(row, scratch.repo, tok), hold)
        effect = scratch.effect() if run.early is None else run.early
        why = judge(row, list(run.calls.values()), scratch.repo, tok, effect, hold)
        seen = 'no' if 'own refusal' in why or 'never tried' in why else 'yes'
        cost, version = run.cost, run.version
        if why and run.said:
            why += f'. The run ended with: {run.said[:200]}'
    except (OSError, subprocess.SubprocessError) as e:
        effect, seen, why, cost, version = None, 'no', f'the row could not run: {e}', 0.0, None
    kind = f'held for {hold} s' if hold else 'own refusal'
    line = (f"{row.script:<14} {row.where:<9} {'FAIL' if why else 'pass'}  effect: {'yes' if effect else 'no' if effect is False else '?'}  "
            f"{kind}: {seen}  ({time.time() - begun:.0f} s, ${cost:.3f})")
    return line + (f'  {" ".join(why.split())}' if why else ''), not why, cost, version


def install_into(folder):
    """The harness as the installer leaves it, in <folder>/.claude."""
    cfg = os.path.join(folder, '.claude')
    env = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
    done = subprocess.run([sys.executable, os.path.join(os.path.dirname(HERE), 'install.py'), '--config-dir', cfg, '--skip-plugins'],
                          env=dict(env, HOME=folder), capture_output=True, text=True)
    if done.returncode:
        sys.exit(f'The install into {cfg} failed:\n{done.stdout}{done.stderr}')
    return cfg


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--base', default=os.path.expanduser('~/.cache/claude-smoke'),
                    help='where the scratch folder goes; not a temp folder, since lock.py locks nothing there')
    ap.add_argument('--passed', default=PASSED, help='the file a full pass writes')
    ap.add_argument('--hold', type=int, default=20, help="seconds the pause row's call is held")
    ap.add_argument('--only', choices=sorted(OWN), help="one hook's rows; never writes the passed file")
    a = ap.parse_args()
    if a.hold < 3:
        ap.error('--hold must be at least 3, or a call that was never held could pass')
    now = wiring()
    without = {h['script'].split()[0] for g in now['PreToolUse'] for h in g['hooks']} - {r.script for r in ROWS}
    if without:
        sys.exit(f"No row in smoke.py for {', '.join(sorted(without))}, which runs before a tool call. Add one.")
    rows = [r for r in ROWS if a.only in (None, r.script)]
    begun = time.time()
    os.makedirs(a.base, exist_ok=True)
    base = tempfile.mkdtemp(prefix='smoke-', dir=os.path.realpath(a.base))
    installed = install_into(os.path.join(base, 'install'))
    done = []
    with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
        for result in pool.map(lambda row: run_row(row, installed, base, a.hold), rows):
            print(result[0], flush=True)
            done.append(result)
    seconds, cost = round(time.time() - begun), sum(r[2] for r in done)
    print(f'Time: {seconds} s. Cost: ${cost:.3f}')
    if not all(r[1] for r in done):
        print(f'Failed. The scratch folders and streams are in {base}')
        sys.exit(1)
    shutil.rmtree(base, ignore_errors=True)
    if not a.only:
        write_json(a.passed, {'date': time.strftime('%Y-%m-%d'), 'claude': next((r[3] for r in done if r[3]), None),
                              'seconds': seconds, 'cost': round(cost, 3), 'wiring': now})


if __name__ == '__main__':
    main()
