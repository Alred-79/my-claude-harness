"""What the guard tests share. Importing it points the hooks at throwaway folders, so it comes before any hook module."""
import contextlib, datetime, glob, io, json, os, random, re, resource, shutil, signal, stat, subprocess, sys, tempfile, threading, time, unittest, unittest.mock, zoneinfo

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
os.environ['CLAUDE_GUARD_STATE'] = os.path.join(TMP, 'state')
os.environ['CLAUDE_GUARD_QUEUE'] = os.path.join(TMP, 'queue')
os.makedirs(os.environ['CLAUDE_GUARD_STATE'])
os.environ['CLAUDE_GUARD_PS'] = os.devnull   # never the real processes: the burst guard pauses what it finds
sys.path.insert(0, HERE)
import usage, guard, burst, route, context, project, wrapup, autosave, lock, agentview, pause, handoff, pushguard, handslevel


def data(session, week=10, resets=None):
    r = resets or time.time() + 3600
    return {'session': {'pct': session, 'resets_at': r}, 'week': {'pct': week, 'resets_at': r}}

def cpu():
    """CPU seconds used here and by the children that have ended, so a busy machine does not count."""
    c = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time() + c.ru_utime + c.ru_stime

def pre(tool, sid, **extra):
    return dict(hook_event_name='PreToolUse', tool_name=tool, session_id=sid, **extra)

def own_state(test):
    """A state folder for one test: the at-once limit counts the spawns of every session in it."""
    state = tempfile.mkdtemp(dir=TMP)
    for p in (unittest.mock.patch.object(usage, 'STATE', state), unittest.mock.patch.object(route, 'STATE', state),
              unittest.mock.patch.object(pause, 'STATE', state),
              unittest.mock.patch.object(usage, 'CACHE', os.path.join(state, 'usage.json'))):
        p.start()
        test.addCleanup(p.stop)
    return state

def run_hooks(env, calls):
    """What each (script, hook) prints, all started at the same moment as real processes."""
    runs = [(subprocess.Popen([sys.executable, os.path.join(HERE, script)], env=env, text=True, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE), json.dumps(hook)) for script, hook in calls]
    for run, hook in runs:
        run.stdin.write(hook)
        run.stdin.close()
    out = []
    for run, _ in runs:
        out.append(run.stdout.read())
        run.stdout.close(), run.wait()
    return out

@contextlib.contextmanager
def holding(path):
    """A lock file held by somebody else."""
    import fcntl
    with open(path, 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield

class QueueCase(unittest.TestCase):
    """Runs the real cq against a fake `claude`."""
    def setUp(self):
        self.q = tempfile.mkdtemp(dir=TMP)
        self.bin = tempfile.mkdtemp(dir=TMP)
        fake = os.path.join(self.bin, 'claude')
        open(fake, 'w').write(f'''#!{sys.executable}
import json, os, sys, time
pct_file = os.environ.get('FAKE_LOG', '') + '.pct'
out_file = os.environ.get('FAKE_LOG', '') + '.out'   # exists once the login is gone
if sys.argv[1] == 'auth':   # `claude auth status`: its exit code is 1 when nobody is logged in
    if os.environ.get('FAKE_AUTH_BROKEN'):
        sys.exit('no answer')
    out = bool(os.environ.get('FAKE_LOGGED_OUT')) or os.path.exists(out_file)
    print(json.dumps({{'loggedIn': not out, 'authMethod': 'none' if out else 'claude.ai'}}))
    sys.exit(1 if out else 0)
if sys.argv[2] == '/usage':
    pct = open(pct_file).read() if os.path.exists(pct_file) else os.environ.get('FAKE_PCT', '5')
    usual = 'Current session: %s%% used\\nCurrent week (all models): 10%% used' % pct
    if os.path.exists(out_file) and not os.environ.get('FAKE_KEEP_WINDOWS'):   # no login: a cost summary, no windows
        usual = 'Estimated cost:        $0.0000\\nTotal duration (API):  0s'
    print(json.dumps({{'result': os.environ.get('FAKE_USAGE', usual)}}))
else:
    open(os.environ['FAKE_LOG'], 'a').write(json.dumps([sys.argv[1:], os.environ.get('CLAUDE_UNATTENDED'),
        os.environ.get('CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS')]) + '\\n')
    fail = os.environ.get('FAKE_FAIL')
    if os.environ.get('FAKE_LOGOUT_AFTER'):
        open(out_file, 'w').close()
    if os.environ.get('FAKE_PCT_AFTER'):
        open(pct_file, 'w').write(os.environ['FAKE_PCT_AFTER'])
    if os.environ.get('FAKE_HANDOFF'):
        open(os.path.join(sys.argv[sys.argv.index('--add-dir') + 1], 'handoff.md'), 'w').write('left to do')
    time.sleep(float(os.environ.get('FAKE_SLEEP', 0)))
    reply = os.environ.get('FAKE_RESULT', 'boom' if fail else 'did it\\nSTATUS: DONE').replace('<LONE>', chr(0xd800))
    print(json.dumps({{'result': reply, 'is_error': bool(fail),
                      'terminal_reason': os.environ.get('FAKE_REASON', 'completed')}}))
    sys.exit(1 if fail else 0)
''')
        os.chmod(fake, 0o755)
        self.log = os.path.join(self.q, 'calls.log')
        self.env = dict(os.environ, CLAUDE_GUARD_QUEUE=self.q, CLAUDE_GUARD_STATE=tempfile.mkdtemp(dir=TMP), FAKE_LOG=self.log,
                        PATH=self.bin + os.pathsep + os.environ['PATH'])

    def cq(self, *args, **env):
        return subprocess.run([sys.executable, os.path.join(HERE, 'cq'), *args], env=dict(self.env, **env),
                              capture_output=True, text=True, timeout=30, check=True).stdout

    def status(self, name):
        return json.load(open(os.path.join(self.q, name, 'job.json')))['status']

    def calls(self):
        return [json.loads(l) for l in open(self.log)] if os.path.exists(self.log) else []

class JobCase(QueueCase):
    """Transcripts, and jobs that carry on the chat of one."""
    def transcript(self, *entries):
        with tempfile.NamedTemporaryFile('w', dir=TMP, suffix='.jsonl', delete=False) as f:
            f.write(''.join((e if isinstance(e, str) else json.dumps(e)) + '\n' for e in entries))
        return f.name

    def asked(self, text, **more):
        return dict({'type': 'user', 'origin': {'kind': 'human'}, 'message': {'content': text}}, **more)

    def replied(self, text):
        return {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': text}]}}

    def used_tool(self, name, refused=False, **args):
        """A tool call and its result."""
        call = os.urandom(4).hex()
        return [{'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'id': call, 'name': name, 'input': args}]}},
                {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': call, 'is_error': refused,
                                                          'content': 'TOOL OUTPUT'}]}}]

    def auto(self, name='auto-1', entries=(), **fields):
        """A waiting auto-job as guard.py queues it."""
        job = {'name': name, 'then': 'carry on', 'cwd': TMP, 'model': 'sonnet', 'max_turns': 30, 'edits': False,
               'created': time.time(), 'status': 'waiting', 'attempts': 0, 'after': None, 'command': None, 'pid': None,
               'auto': True, 'session': 'chat', 'transcript': self.transcript(*entries)}
        os.makedirs(os.path.join(self.q, name))
        with open(os.path.join(self.q, name, 'job.json'), 'w') as f:
            json.dump(dict(job, **fields), f)

    def prompt_for(self, *entries, **env):
        """The prompt a run of an auto-job with this transcript gets."""
        name = f'auto-{len(self.calls())}'
        self.auto(name, entries)
        self.cq('tick', **env)
        return self.calls()[-1][0][1]

    def result(self, name):
        with open(os.path.join(self.q, name, 'result.txt')) as f:
            return f.read()

class Chat(JobCase):
    """A chat near its limit: guard.py and route.py in this process, with their own state and queue."""
    def setUp(self):
        super().setUp()
        self.state = own_state(self)
        self.env['CLAUDE_GUARD_STATE'] = self.state
        self.probes = []
        for p in (unittest.mock.patch.object(burst, 'ancestors', lambda: ['zsh', 'claude --resume x']),
                  unittest.mock.patch.object(usage, 'refresh_in_background', lambda: self.probes.append(1)),
                  unittest.mock.patch.dict(os.environ, {'CLAUDE_GUARD_QUEUE': self.q, 'CLAUDE_GUARD_STATE': self.state,
                                                        'CLAUDE_CODE_ENTRYPOINT': 'cli', 'CLAUDE_UNATTENDED': '',
                                                        'CLAUDE_CODE_SESSION_ID': '', 'CLAUDE_PROJECT_DIR': ''})):
            p.start()
            self.addCleanup(p.stop)
        self.end = {'session': time.time() + 3600, 'week': time.time() + 90_000}
        self.path = self.transcript(self.asked('THE REQUEST'), self.replied('on it'))

    AGE = 3600   # seconds old the reading is: too old for the usage line, so these tests look at the reserve only

    def used(self, session, week=10, end=None):
        self.end['session'] = end or self.end['session']
        burst.write('usage.json', {'session': {'pct': session, 'resets_at': self.end['session']},
                                   'week': {'pct': week, 'resets_at': self.end['week']}, 'at': time.time() - self.AGE})

    def line_note(self):
        """What a prompt now says about usage, when the reading on file is fresh enough for that; else nothing."""
        line = burst.usage_line()
        return guard.LINE_FOR + line if line else ''

    def reset(self, session=5, week=10):
        """The 5-hour window ended and a new one began."""
        for name in self.notes():
            note = burst.read(name)
            note['limits'] = {k: time.time() - 1 for k in note['limits']}
            burst.write(name, note)
        self.used(session, week, time.time() + 18_000)

    def notes(self):
        return sorted(n for n in os.listdir(self.state) if n.startswith('note-'))

    def guard(self, event='PostToolUse', tool='Bash', sid='chat', **hook):
        """What guard.py prints for one event."""
        hook = dict(dict(hook_event_name=event, tool_name=tool, session_id=sid, transcript_path=self.path, cwd=TMP), **hook)
        with unittest.mock.patch.object(sys, 'stdin', io.StringIO(json.dumps(hook))), \
                contextlib.redirect_stdout(io.StringIO()) as said:
            guard.main()
        return json.loads(said.getvalue() or 'null') or {}

    def told(self, *args, **hook):
        return self.guard(*args, **hook).get('hookSpecificOutput', {}).get('additionalContext', '')

    def stop(self, **hook):
        """The stop message of a chat, or of a subagent if `agent_id` is given."""
        out = self.guard('PreToolUse', **hook)
        self.assertIs(out.get('continue'), False)
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        return out['stopReason']

    def prompt(self, text='go on', sid='chat'):
        out = route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': sid, 'prompt': text}) or {}
        self.assertEqual(out.get('hookSpecificOutput', {}).get('hookEventName', 'UserPromptSubmit'), 'UserPromptSubmit')
        return out.get('hookSpecificOutput', {}).get('additionalContext', '')

    def set_job(self, name, **fields):
        with open(os.path.join(self.q, name, 'job.json')) as f:
            job = json.load(f)
        with open(os.path.join(self.q, name, 'job.json'), 'w') as f:
            json.dump(dict(job, **fields), f)

    def jobs(self, **want):
        found = []
        for name in sorted(os.listdir(self.q)):
            if os.path.exists(os.path.join(self.q, name, 'job.json')):
                with open(os.path.join(self.q, name, 'job.json')) as f:
                    found.append(json.load(f))
        return [j for j in found if all(j.get(k) == v for k, v in want.items())]

@contextlib.contextmanager
def local_zone(zone):
    """This process's local time zone, for one block."""
    with unittest.mock.patch.dict(os.environ, TZ=zone):
        time.tzset()
        try:
            yield
        finally:
            os.environ.pop('TZ', None)
    time.tzset()

def clock(epoch):
    return time.strftime('%H:%M', time.localtime(epoch))

SPEC = ('# Login\n\nStatus: Agreed 2026-12-01\n\n## Requirements\n- R1. WHEN a password is wrong, THEN say so.\n'
        '- R2. WHEN five fail, THEN lock.\n- R3. WHEN locked, THEN mail the user.\n\n## Check results\n- R1: passed 2026-12-02\n')

class ProjectCase(unittest.TestCase):
    ENV = dict(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com', GIT_COMMITTER_NAME='t',
               GIT_COMMITTER_EMAIL='t@example.com', GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')

    def setUp(self):
        self.root, self.state = os.path.realpath(tempfile.mkdtemp(dir=TMP)), tempfile.mkdtemp(dir=TMP)
        patch = unittest.mock.patch.dict(os.environ, self.ENV, CLAUDE_GUARD_STATE=self.state, CLAUDE_CODE_SESSION_ID='S1')
        patch.start()
        self.addCleanup(patch.stop)
        for name in ('CLAUDE_PROJECT_DIR', 'CLAUDE_UNATTENDED'):
            os.environ.pop(name, None)
        self.transcript = os.path.join(tempfile.mkdtemp(dir=TMP), 't.jsonl')
        open(self.transcript, 'w').close()
        project.trust(self.root)

    def git(self, *args, cwd=None):
        return subprocess.run(['git', *args], cwd=cwd or self.root, check=True, capture_output=True, text=True).stdout

    def repo(self):
        self.git('init', '-q', '-b', 'main')
        project.trust(self.root)
        self.put('app.py', 'print(1)\n')
        self.git('add', 'app.py')
        self.git('commit', '-qm', 'start')

    def commit(self, headline):
        self.git('add', 'docs')
        self.git('commit', '-qm', headline)

    def put(self, name, text):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        return path

    def read(self, name):
        with open(os.path.join(self.root, name)) as f:
            return f.read()

    def doc(self, name, body=''):
        name = f'docs/{name}'
        return self.put(name, f'# Title\n\n{project.MARKERS[name]}\n\n{body}\n')

    def notes(self, spec=None, commit=True):
        """A project in the new layout."""
        self.doc('PROJECT.md', '## Decisions\n- Use SQLite for storage. Why: one user. (2026-12-01)\n- Not doing a mobile app: no demand. (2026-12-01)'
                               f'\n\n## Later\n{project.LATER}\n- Dark mode. Parked 2026-12-01: no demand.')
        self.doc('STATE.md', '## Now\n- The entry form.')
        if spec:
            self.put('docs/specs/login.md', spec)
        project.trust(self.root)
        if commit and os.path.exists(os.path.join(self.root, '.git')):
            self.commit('notes')

    def added(self, source='startup', start=None, waiting_only=False, session='S1', **env):
        out = project.decide({'hook_event_name': 'SessionStart', 'source': source, 'cwd': start or self.root, 'session_id': session},
                             env=env, waiting_only=waiting_only)
        return out and json.loads(out)['hookSpecificOutput']['additionalContext']

    def cli(self, *args, session='S1'):
        r = subprocess.run([sys.executable, project.__file__, *args], capture_output=True, text=True,
                           env={**os.environ, 'CLAUDE_CODE_SESSION_ID': session})
        self.assertEqual(r.stderr, '')
        return r.returncode, r.stdout

    # ---- a save, step by step
    def draft(self, *names, start=None, session='S1'):
        code, out = self.cli('--draft', start or self.root, *names, session=session)
        self.assertEqual(code, 0, out)
        self.lines = out.splitlines()
        return self.lines[0].split('draft: ')[1]

    def edit(self, at, name, text):
        """Change a copy in the draft: to a text, by a function, or None to delete it."""
        path = os.path.join(at, 'new', name)
        if text is None:
            return os.remove(path)
        if callable(text):
            old = self.read(path)
            text = text(old)
            self.assertNotEqual(text, old)
        self.put(path, text)

    def listed(self, items, headline, session, start=None):
        at = next(project.folder(r) for r in project.waiting(self.root) if r['session'] == session)
        self.put(os.path.join(at, 'list.md'), items)
        return self.cli('--ready', start or self.root, headline, session=session)

    def ready(self, items, headline='Save', session='S1', start=None):
        code, out = self.listed(items, headline, session, start)
        self.assertEqual(code, 0, out)
        self.shown = out.rstrip('\n')
        return self.shown

    def not_ready(self, items, headline='Save', session='S1'):
        code, out = self.listed(items, headline, session)
        self.assertEqual(code, 1, out)
        return out

    def apply(self, start=None, session='S1'):
        code, out = self.cli('--apply', start or self.root, session=session)
        self.assertEqual(code, 0, out)
        return out

    def simple(self, text='- task', items='1. x', **where):
        """A sealed save that adds one line to STATE.md."""
        if not os.path.exists(os.path.join(self.root, 'docs')):
            self.notes()
        at = self.draft('docs/STATE.md', **where)
        self.edit(at, 'docs/STATE.md', lambda t: t + text + '\n')
        self.ready(items, **where)
        return at

    # ---- the chat and the hook
    def entry(self, **entry):
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')
        with open(self.transcript, 'a') as f:
            f.write(json.dumps({'timestamp': now, 'uuid': os.urandom(4).hex(), **entry}) + '\n')

    def say(self, text, mid=None, session=None, **more):
        self.entry(type='assistant', message={'id': mid or os.urandom(4).hex(), 'content': [{'type': 'text', 'text': text}]}, **more)

    def type(self, text):
        self.entry(type='user', message={'role': 'user', 'content': text})

    def hook(self, env=None, **hook):
        r = subprocess.run([sys.executable, project.__file__], input=json.dumps({'cwd': self.root, **hook}), capture_output=True,
                           text=True, env={**os.environ, **(env or {})})
        return r.returncode, r.stdout, r.stderr

    def compact(self, said, trigger='manual', session='S1', cwd=None):
        return self.hook(hook_event_name='PreCompact', trigger=trigger, custom_instructions=said, session_id=session,
                         transcript_path=self.transcript, cwd=cwd or self.root)

ROOT = os.path.dirname(os.path.dirname(HERE))

def shown(reason):
    """What route.py answers to a typed command that did not fail: a first line that names what follows, with the typed
    prompt left out of the message."""
    return {'decision': 'block', 'reason': reason,
            'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'suppressOriginalPrompt': True}}
