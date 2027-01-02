"""The router's side of /wipe (docs/specs/wipe.md R1 and R2). `wipe` is a stub: nothing here runs or deletes."""
import atexit, contextlib, io, json, os, shutil, subprocess, sys, tempfile, time, types, unittest, unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
atexit.register(shutil.rmtree, TMP, True)
STATE = os.path.join(TMP, 'state')
ENV = dict(CLAUDE_GUARD_STATE=STATE, CLAUDE_GUARD_QUEUE=os.path.join(TMP, 'queue'), CLAUDE_GUARD_PS=os.devnull)
sys.path.insert(0, HERE)


def own_env():
    """This module's environment, for as long as the returned patch is on. No other module inherits it."""
    patch = unittest.mock.patch.dict(os.environ, ENV)
    patch.start()
    os.environ.pop('CLAUDE_CODE_ENTRYPOINT', None)
    os.environ.pop('CLAUDE_UNATTENDED', None)
    return patch


_at_import = own_env()
try:
    import burst, handslevel, route, usage, wipe
finally:
    _at_import.stop()


def setUpModule():
    unittest.addModuleCleanup(own_env().stop)
    # Another module may have imported usage first, which fixes its state folder.
    for patch in (unittest.mock.patch.object(usage, 'STATE', STATE),
                  unittest.mock.patch.object(usage, 'CACHE', os.path.join(STATE, 'usage.json'))):
        patch.start()
        unittest.addModuleCleanup(patch.stop)


class Case(unittest.TestCase):
    def setUp(self):
        self.wipe = types.ModuleType('wipe')
        self.wipe.typed = unittest.mock.Mock(return_value='the report')
        self.wipe.news = unittest.mock.Mock(return_value='NEWS-OF-WIPE')
        patch = unittest.mock.patch.dict(sys.modules, {'wipe': self.wipe})
        patch.start()
        self.addCleanup(patch.stop)
        env = unittest.mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('CLAUDE_CODE_ENTRYPOINT', None)
        os.environ.pop('CLAUDE_UNATTENDED', None)


def prompt(text, **extra):
    return route.decide(dict(hook_event_name='UserPromptSubmit', session_id='s', prompt=text, **extra))


def call(tool, **args):
    return route.decide(dict(hook_event_name='PreToolUse', session_id='s', tool_name=tool, tool_input=args))


def fake_world(box):
    return wipe.World(home=box, temp=box, state=os.path.join(box, 'state'), config=box, now=time.time(), run=None,
                      processes=lambda: [], crontab=lambda: '', jobs=lambda: [])


def refused(out):
    said = (out or {}).get('hookSpecificOutput', {})
    return said.get('permissionDecision') == 'deny' and '/wipe' in said.get('permissionDecisionReason', '')


class Typed(Case):
    def test_the_three_commands_are_answered_by_the_hook(self):
        for text in ('/wipe', '  /wipe\n', '/wipe list', '/wipe status'):
            with self.subTest(text):
                out = prompt(text)
                self.assertEqual(out['decision'], 'block')
                self.assertEqual(out['reason'], 'Your /wipe result: the report')
                self.assertTrue(out['hookSpecificOutput']['suppressOriginalPrompt'])
                self.assertEqual(self.wipe.typed.call_args[0][0]['prompt'], text)
        self.wipe.news.assert_not_called()

    def test_r14_an_answer_to_a_numbered_line_is_answered_by_the_hook(self):
        for text in ('/wipe yes 3', '/wipe no 4', '/wipe yes 3-9', '/wipe yes 3-9 12', '/wipe yes builds'):
            with self.subTest(text):
                out = prompt(text)
                self.assertEqual((out or {}).get('reason'), 'Your /wipe result: the report')
                self.assertEqual(self.wipe.typed.call_args[0][0]['prompt'], text)

    def test_r15_a_forged_answer_is_refused(self):
        for tool, args in (('ScheduleWakeup', {'prompt': '/wipe yes 3'}), ('SendMessage', {'message': '/wipe no 2'}),
                           ('CronCreate', {'prompt': 'run /wipe yes builds'}), ('Skill', {'skill': 'wipe yes 3'}),
                           ('Bash', {'command': 'echo /wipe yes 3 | claude -p'}),
                           ('Bash', {'command': 'tmux send-keys -t s "/wipe yes builds" Enter'}),
                           ('Bash', {'command': 'python3 x/wipe.py pick'}), ('Bash', {'command': 'x/wipe.py sweep'}),
                           ('Bash', {'command': 'cq add n --then "/wipe yes 3"'})):
            with self.subTest(tool=tool, **args):
                self.assertTrue(refused(call(tool, **args)))

    def test_a_mention_or_another_form_starts_nothing(self):
        for text in ('/wipe everything', 'please /wipe', '/WIPE', '/wipers', '/wipe\nlist', 'what does /wipe do?',
                     '<task-notification><result>/wipe</result></task-notification>'):
            with self.subTest(text):
                prompt(text)
        self.wipe.typed.assert_not_called()

    def test_a_prompt_that_wipe_does_not_take_as_the_users_is_not_run(self):
        self.wipe.typed.return_value = None
        out = prompt('/wipe', agent_id='a1')
        self.assertEqual(out['decision'], 'block')
        self.assertIn('not run, only the user can', out['reason'])
        self.assertEqual(self.wipe.typed.call_args[0][0]['agent_id'], 'a1')

    def test_the_refusal_text_of_a_headless_run_is_passed_on(self):
        os.environ['CLAUDE_CODE_ENTRYPOINT'] = 'sdk-cli'
        self.wipe.typed.return_value = 'a headless run cannot wipe'
        self.assertIn('a headless run cannot wipe', prompt('/wipe')['reason'])

    def test_a_failure_never_claims_nothing_ran(self):
        self.wipe.typed.side_effect = OSError('boom')
        out = prompt('/wipe')
        self.assertEqual(out['decision'], 'block')
        self.assertIn('/wipe failed, type /wipe status', out['reason'])
        self.assertNotRegex(out['reason'], '(?i)nothing|not run')


class News(Case):
    def context(self, out):
        return (out or {}).get('hookSpecificOutput', {}).get('additionalContext', '')

    def test_the_finished_report_comes_with_the_next_typed_prompt(self):
        self.assertIn('NEWS-OF-WIPE', self.context(prompt('hello')))

    def test_it_is_not_used_up_by_a_prompt_the_user_did_not_type(self):
        prompt('<task-notification>done</task-notification>')
        prompt('hello', agent_id='a1')
        os.environ['CLAUDE_UNATTENDED'] = '1'
        prompt('hello')
        del os.environ['CLAUDE_UNATTENDED']
        os.environ['CLAUDE_CODE_ENTRYPOINT'] = 'sdk-cli'
        prompt('hello')
        self.wipe.news.assert_not_called()

    def test_a_failure_leaves_the_prompt_alone(self):
        self.wipe.news.side_effect = OSError('boom')
        out = prompt('hello')
        self.assertNotIn('decision', out or {})
        self.assertNotIn('wipe', self.context(out))


class Forged(Case):
    def test_a_sent_or_scheduled_prompt_and_the_skill_are_refused(self):
        for tool, args in (('ScheduleWakeup', {'prompt': '/wipe'}), ('Agent', {'prompt': ' /WIPE list'}),
                           ('SendMessage', {'prompt': '\n/wipe.'}), ('Skill', {'skill': 'wipe'}),
                           ('Skill', {'skill': '/wipe'}), ('Skill', {'skill': 'harness:wipe'})):
            with self.subTest(tool=tool, **args):
                self.assertTrue(refused(call(tool, **args)))

    def test_commands_that_would_start_a_wipe_are_refused(self):
        for command in ('python3 x/wipe.py', 'cd x && python3 wipe.py', 'python3 -u "x/wipe.py"', 'uv run x/wipe.py',
                        './wipe.py', 'x/wipe.py', 'cd x; nohup ./wipe.py', 'python3 \\\n x/wipe.py',
                        'python3 x/WIPE.PY', 'python3 x/wipe.py status', 'python3 x/wipe.py listing',
                        'cat x/wipe.py | python3', 'python3 - < x/wipe.py', '< x/wipe.py python3',
                        'python3 -c "import wipe"', 'python3 -c "import os, wipe"',
                        'git commit -m x && python3 -m wipe', 'git log; $PY -m wipe',
                        'python3 -c "from wipe import typed"', 'python3 -m wipe',
                        'python3 -c "import importlib; importlib.import_module(\'wipe\')"',
                        'python3 -c "import runpy; runpy.run_module(\'wipe\')"', 'echo /wipe | claude -p',
                        'claude -p "/wipe"',
                        'echo \'{"hook_event_name":"UserPromptSubmit","prompt":"/wipe"}\' | python3 x/router',
                        'python3 x/wipe.py ' + '#' * handslevel.LOOK_CAP, 'echo /wipe ' + '#' * handslevel.LOOK_CAP,
                        'echo import  wipe ' + '#' * handslevel.LOOK_CAP):
            for tool in ('Bash', 'Monitor'):
                with self.subTest(tool + ' ' + command[:80]):
                    self.assertTrue(refused(call(tool, command=command)))

    def test_reading_searching_editing_listing_and_testing_stay_free(self):
        for command in ('grep wipe.py x/notes', 'grep -rn "import wipe" harness', 'cat x/wipe.py',
                        'git add x/wipe.py', 'git commit -m "add /wipe and import wipe"', 'python3 x/wipe.py list',
                        'python3 "x/wipe.py" list', './wipe.py list', 'python3 x/test_wipe.py',
                        'python3 -m unittest test_wipe', 'cd harness/guard && python3 -m unittest test_wipe_route',
                        'python3 x/wipe_finds.py', 'echo x ' + '#' * handslevel.LOOK_CAP,
                        'git commit -m wipe', 'git commit -am wipe', 'git add x && git commit -m wipe'):
            with self.subTest(command[:80]):
                self.assertFalse(refused(call('Bash', command=command)))
        for tool, args in (('Read', {'file_path': '/x/wipe.py'}), ('Grep', {'pattern': '/wipe'}),
                           ('Edit', {'file_path': '/x/wipe.py', 'new_string': 'import wipe'}),
                           ('Agent', {'prompt': 'Review how /wipe works'}), ('Agent', {'prompt': '/wipers'}),
                           ('Skill', {'skill': 'wipers'})):
            with self.subTest(tool=tool, **args):
                self.assertFalse(refused(call(tool, **args)))


class Program(unittest.TestCase):
    """The real route.py as a program. The test variables make wipe.World.real() None, so no run can start."""

    def run_hook(self, event, env=(), **hook):
        done = subprocess.run([sys.executable, os.path.join(HERE, 'route.py')], capture_output=True, text=True,
                              input=json.dumps(dict(hook_event_name=event, session_id='s', cwd=TMP, **hook)),
                              env=dict(os.environ, **dict(env)), timeout=60)
        return json.loads(done.stdout or '{}')

    def test_r1_the_program_runs_nothing_for_an_agent_or_a_headless_run(self):
        self.assertIn('not run', self.run_hook('UserPromptSubmit', prompt='/wipe', agent_id='a1')['reason'])
        for env in ({'CLAUDE_UNATTENDED': '1'}, {'CLAUDE_UNATTENDED': 'read-only'},
                    {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}):
            with self.subTest(**env):
                self.assertIn('unattended', self.run_hook('UserPromptSubmit', prompt='/wipe', env=env)['reason'])

    def test_r2_the_program_refuses_an_agents_calls(self):
        for tool, args in (('Skill', {'skill': 'wipe'}), ('Bash', {'command': 'python3 x/wipe.py'}),
                           ('SendMessage', {'to': 'a', 'message': '/wipe'})):
            with self.subTest(tool):
                self.assertTrue(refused(self.run_hook('PreToolUse', tool_name=tool, tool_input=args, agent_id='a1')))


class Started(unittest.TestCase):
    """route.decide with the real wipe.typed on a sandbox. "Started" is that it launched the run, which is faked."""

    def setUp(self):
        box = tempfile.mkdtemp(dir=TMP)
        world = fake_world(box)
        self.start = unittest.mock.Mock()
        self.start.return_value.wait.return_value = 0
        self.above = []   # the commands above the hook, nearest first
        self.stdin = 'unix'   # what the claude above it reads from
        patch = unittest.mock.patch.object(wipe, 'claude_stdin', lambda: self.stdin, create=True)
        patch.start()
        self.addCleanup(patch.stop)
        env = unittest.mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop('CLAUDE_CODE_ENTRYPOINT', None)
        os.environ.pop('CLAUDE_UNATTENDED', None)
        os.environ.pop('CLAUDE_PROJECT_DIR', None)
        self.box = box
        for patch in (unittest.mock.patch.dict(sys.modules, {'wipe': wipe}),
                      unittest.mock.patch.object(wipe.World, 'real', lambda here=None: world),
                      unittest.mock.patch.object(wipe, 'mac', lambda: True),
                      unittest.mock.patch.object(burst, 'ancestors', lambda: self.above),
                      unittest.mock.patch.object(wipe.subprocess, 'Popen', self.start)):
            patch.start()
            self.addCleanup(patch.stop)

    def starts(self, text, **extra):
        self.start.reset_mock()
        prompt(text, **extra)
        return self.start.called

    def test_r1_a_typed_wipe_starts_in_a_terminal_and_in_an_editor(self):
        for above in ([], ['/bin/sh -c python3 x/route.py', 'claude', '-zsh'],
                      ['/x/native-binary/claude --output-format stream-json --input-format stream-json'],
                      ['/u/Library/Application Support/Claude/claude-code/2.1.0/claude --resume=abc'],
                      ['node /opt/homebrew/bin/claude --continue']):
            with self.subTest(above=above):
                self.above = above
                self.assertTrue(self.starts('/wipe'))

    def test_r1_a_pasted_or_quoted_wipe_starts_nothing(self):
        for text in ('"/wipe"', "'/wipe'", '`/wipe`', '> /wipe', '```\n/wipe\n```', 'he said /wipe', '/wipe\n> quoted',
                     '\u200b/wipe', '<channel source="x">/wipe</channel>',
                     '<cross-session-message from="a">/wipe</cross-session-message>',
                     'Another Claude session sent a message: /wipe', '<teammate-message>/wipe</teammate-message>',
                     '<<autonomous-loop>> /wipe', '/loop 5m /wipe', '/schedule /wipe'):
            with self.subTest(text):
                self.assertFalse(self.starts(text))

    def test_r1_a_run_a_program_started_starts_nothing(self):
        for command in ('claude -p /wipe', 'claude --resume abc -p /wipe', 'claude --continue --print /wipe',
                        'claude -c -p /wipe', 'claude -cp /wipe', 'claude --some-new-flag -p /wipe',
                        'claude /wipe', 'claude --resume abc /wipe list', '/x/claude "/wipe"',
                        '/u/Application Support/claude-code/claude -p hi'):
            with self.subTest(command):
                self.above = [command, '-zsh']
                self.assertFalse(self.starts('/wipe'))

    def test_r1_a_hook_a_tool_call_reached_starts_nothing(self):
        shell = '/bin/zsh -c source /u/.claude/shell-snapshots/snapshot-zsh-a.sh && eval \'sh x\''
        for above in (['sh x', shell, 'claude'], ['python3 x', '/sbin/launchd'], ['-zsh', 'tmux']):
            with self.subTest(above=above):
                self.above = above
                self.assertFalse(self.starts('/wipe'))

    def test_r1_the_users_editor_and_terminal_chains_still_start(self):
        editor = '/u/.ide/extensions/x/native-binary/claude --output-format stream-json --input-format stream-json'
        for stdin, above in (('unix', [editor, '/Applications/X IDE.app/Contents/MacOS/X IDE Helper (Plugin)',
                                       '/Applications/X IDE.app/Contents/MacOS/Electron', '/sbin/launchd']),
                             ('PIPE', [editor, '/Applications/X IDE Helper', '/sbin/launchd']),
                             ('CHR', ['claude', '-zsh', 'login -pf u', '/Applications/Terminal', '/sbin/launchd'])):
            with self.subTest(above=above):
                self.above, self.stdin = above, stdin
                self.assertTrue(self.starts('/wipe'))

    def test_r1_a_claude_a_chat_started_starts_nothing(self):
        shell = '/bin/zsh -c source /u/.claude/shell-snapshots/snapshot-zsh-a.sh && eval \'claude < x\''
        streaming = 'claude --output-format stream-json --input-format stream-json'
        for stdin, above in (('unix', [streaming, shell, 'claude', '-zsh']),   # a tool shell above
                             ('unix', [streaming, 'sh x.sh', 'claude', '-zsh']),   # a second claude
                             ('unix', [streaming, '/sbin/launchd']),   # detached
                             ('unix', ['/bin/sh -c python3 x/route.py', 'claude', 'launchd']),
                             ('REG', ['claude', '-zsh', '/sbin/launchd']),   # fed from a file
                             ('FIFO', ['claude', '-zsh', '/sbin/launchd']),
                             ('', ['claude', '-zsh', '/sbin/launchd'])):   # cannot be told
            with self.subTest(stdin=stdin, above=above):
                self.above, self.stdin = above, stdin
                self.assertFalse(self.starts('/wipe'))

    def test_r1_a_process_list_that_cannot_be_read_starts_nothing(self):
        with unittest.mock.patch.object(burst, 'ancestors', unittest.mock.Mock(side_effect=OSError('boom'))):
            self.assertFalse(self.starts('/wipe'))

    def put(self, path, text):
        path = os.path.join(self.box, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        self.addCleanup(lambda: os.path.lexists(path) and os.remove(path))
        return path

    def held(self, path, text='/wipe', **extra):
        """A typed /wipe with this file in place: nothing starts and the file is named."""
        path = self.put(path, text)
        self.start.reset_mock()
        out = prompt('/wipe', **dict({'cwd': os.path.join(self.box, 'p', 'q')}, **extra))
        self.assertFalse(self.start.called)
        self.assertIn(os.path.basename(path), out['reason'])
        os.remove(path)

    def test_r2_a_scheduled_prompt_file_that_names_wipe_stops_a_typed_wipe(self):
        for path in ('p/q/.claude/loop.md', 'p/.claude/scheduled_tasks.json', '.claude/loop.md', 'loop.md',
                     'scheduled_tasks.json'):   # the last two are in the config folder
            with self.subTest(path):
                self.held(path, '[{"prompt": "/WIPE"}]')
        with self.subTest('escaped in JSON'):
            self.held('p/.claude/scheduled_tasks.json', '[{"prompt": "\\/wip\\u0065"}]')
        with self.subTest('project folder'):
            os.environ['CLAUDE_PROJECT_DIR'] = os.path.join(self.box, 'other')
            self.held('other/.claude/loop.md', cwd=None)

    def test_r2_a_scheduled_prompt_file_that_cannot_be_checked_stops_a_typed_wipe(self):
        self.held('p/.claude/scheduled_tasks.json', '[{"prompt": ')
        self.held('p/.claude/scheduled_tasks.json', '[' * 100000 + ']' * 100000)
        fifo = os.path.join(self.box, 'p', '.claude', 'loop.md')
        os.mkfifo(fifo)
        self.assertFalse(self.starts('/wipe', cwd=os.path.join(self.box, 'p')))
        os.remove(fifo)
        os.mkdir(fifo)
        self.assertFalse(self.starts('/wipe', cwd=os.path.join(self.box, 'p')))
        os.rmdir(fifo)
        path = self.put('p/.claude/loop.md', 'tidy up')
        os.chmod(path, 0)
        self.assertFalse(self.starts('/wipe', cwd=os.path.join(self.box, 'p')))

    def test_r2_other_scheduled_prompts_and_other_wipe_commands_are_not_stopped(self):
        here = os.path.join(self.box, 'p')
        self.put('p/.claude/loop.md', 'run the tests')
        self.put('p/.claude/scheduled_tasks.json', '{"tasks": []}')
        self.assertTrue(self.starts('/wipe', cwd=here))
        self.put('p/.claude/loop.md', '/wipe')
        with unittest.mock.patch.object(wipe, 'listing', return_value='THE-LIST'):
            self.assertIn('THE-LIST', prompt('/wipe list', cwd=here)['reason'])

    def test_r14_list_and_status_start_no_run(self):
        with unittest.mock.patch.object(wipe, 'listing', return_value='THE-LIST'):
            self.assertFalse(self.starts('/wipe list'))
        self.assertFalse(self.starts('/wipe status'))

    def test_r15_a_typed_answer_from_a_program_is_not_kept(self):
        self.above = ['claude -p x', '-zsh']
        with unittest.mock.patch.object(wipe, 'respond') as respond:
            self.assertIn('unattended', prompt('/wipe yes 3')['reason'])
        respond.assert_not_called()


class Stdin(unittest.TestCase):
    """wipe.claude_stdin on a made up process table and lsof answer."""

    def kind(self, table, lsof):
        def run(argv, **kwargs):
            if argv[0] == 'ps':
                return types.SimpleNamespace(stdout=table)
            self.asked = argv
            return types.SimpleNamespace(stdout=lsof)
        with unittest.mock.patch.object(wipe.subprocess, 'run', run), \
                unittest.mock.patch.object(wipe.os, 'getppid', lambda: 30):
            return wipe.claude_stdin()

    def test_r1_the_stdin_of_the_nearest_claude_is_read(self):
        table = '  30  20 /bin/sh -c x\n  20  10 /x/claude --verbose\n  10   1 -zsh\n'
        self.assertEqual(self.kind(table, 'p20\nf0\ntREG\n'), 'REG')
        self.assertEqual(self.asked[1:], ['-a', '-p', '20', '-d', '0', '-F', 't'])
        self.assertEqual(self.kind(table, ''), '')
        self.assertEqual(self.kind('  30  1 /bin/sh -c x\n', 'p1\ntCHR\n'), '')


class Token(unittest.TestCase):
    """wipe.main('run') by hand, with the deleting part faked."""

    def setUp(self):
        box = tempfile.mkdtemp(dir=TMP)
        self.world = fake_world(box)
        # finish() is the first thing a run deletes, so it is called once for each run that got past the token
        none = {'at': 0, 'items': [], 'kept': [], 'asks': [], 'notes': {}}
        for name, value in (('mac', True), ('scan', none), ('finish', [])):
            patch = unittest.mock.patch.object(wipe, name, return_value=value)
            self.deleted = patch.start()
            self.addCleanup(patch.stop)

    def run_with(self, secret):
        with contextlib.redirect_stderr(io.StringIO()):
            return wipe.main(['run'], world=self.world, stdin=io.StringIO(secret + '\n'))

    def test_r2_a_missing_or_forged_token_deletes_nothing(self):
        wipe.token(self.world)
        for secret in ('', 'x', '0' * 64, '../report'):
            with self.subTest(secret):
                self.assertEqual(self.run_with(secret), 1)
        self.deleted.assert_not_called()

    def test_r2_a_token_works_once(self):
        secret = wipe.token(self.world)
        self.assertEqual(self.run_with(secret), 0)
        self.assertEqual(self.run_with(secret), 1)
        self.assertEqual(self.deleted.call_count, 1)

    def test_r2_an_expired_token_deletes_nothing(self):
        secret = wipe.token(self.world)
        self.world.now += wipe.TOKEN_LIFE + 1
        self.assertEqual(self.run_with(secret), 1)
        self.deleted.assert_not_called()

    def test_r2_wipe_py_run_by_hand_as_a_program_deletes_nothing(self):
        done = subprocess.run([sys.executable, os.path.join(HERE, 'wipe.py'), 'run'], input='', capture_output=True,
                              text=True, timeout=60)
        self.assertNotIn('done', done.stdout)
        self.assertEqual(done.stdout.strip(), 'wipe does not run here')   # the test variables: no real folders


class Closed(Case):
    def all_refused(self, *commands, tool='Bash'):
        for command in commands:
            with self.subTest(command[:90]):
                self.assertTrue(refused(call(tool, command=command)))

    def test_r2_keys_typed_into_a_terminal_are_refused(self):
        self.all_refused("tmux send-keys -t s '/wipe' Enter", "tmux send-keys -t s / 'wipe' Enter",
                         'tmux send -t s /wipe C-m', "tmux set-buffer '/wipe' && tmux paste-buffer -t s",
                         "screen -S s -X stuff '/wipe\\n'", "screen -S s -p 0 -X stuff $'/wipe\\r'",
                         'osascript -e \'tell application "System Events" to keystroke "/wipe"\'',
                         'osascript <<EOF\ntell application "System Events"\nkeystroke "/wipe"\nend tell\nEOF',
                         'echo /wipe | pbcopy; osascript paste.scpt', "xdotool type '/wipe'",
                         "expect -c 'spawn claude; send \"/wipe\\r\"'",
                         'tmux send-keys -t s /wipe Enter ' + '#' * handslevel.LOOK_CAP)

    def test_r2_claude_given_wipe_is_refused(self):
        self.all_refused('claude --resume abc /wipe', 'claude --continue -p /wipe', 'claude -c /wipe',
                         'echo /wipe | env claude -p', 'echo /wipe | nohup claude -c', 'printf /wipe | claude',
                         '$(which claude) -p /wipe', 'echo "claude /wipe" | at now',
                         "tmux new-session -d 'claude /wipe'", 'claude -p < x; claude "/wipe list"')

    def test_r2_queueing_a_wipe_is_refused(self):
        self.all_refused('python3 x/cq run n --then /wipe -- sleep 1', 'cq add n --then "/wipe"',
                         'cq run n --then "/wipe list" -- sleep 1', 'cq run n --then x -- claude -p /wipe',
                         'cq run n --then x -- x/wipe.py', 'cq run n --then x -- ./wipe.py run',
                         'x/cq run n --then x -- python3 x/wipe.py')

    def test_r2_other_ways_to_run_the_script_are_refused(self):
        self.all_refused('bash -c "x/wipe.py run"', "sh -c './wipe.py'", 'eval ./wipe.py',
                         'find x -name wipe.py -exec x/wipe.py run \\;',
                         'python3 -c "import sys; exec(open(\'x/wipe.py\').read())"',
                         'python3 -c "import os; os.system(\'x/wipe.py run\')"',
                         'python3 -c "import subprocess; subprocess.run([\'x/wipe.py\', \'run\'])"')

    def test_r2_hook_json_fed_to_the_router_from_a_file_is_refused(self):
        for command in ('python3 x/route.py < hook.json', 'cat hook.json | python3 x/route.py'):
            with self.subTest(command):
                out = call('Bash', command=command)
                self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_r2_a_skill_that_carries_wipe_is_refused(self):
        for args in ({'skill': 'loop', 'args': '5m /wipe'}, {'skill': 'schedule', 'args': 'daily: run /wipe.'},
                     {'skill': 'loop', 'args': '/wipe list'}, {'skill': 'Wipe'}, {'skill': ' wipe '},
                     {'skill': 'wipe list'}):
            with self.subTest(**args):
                self.assertTrue(refused(call('Skill', **args)))
        self.assertTrue(refused(call('SlashCommand', command='/wipe')))

    def test_r2_any_field_that_later_arrives_as_a_prompt_is_refused(self):
        for tool, args in (
                ('CronCreate', {'cron': '* * * * *', 'prompt': '/wipe'}),
                ('ScheduleWakeup', {'delaySeconds': 60, 'prompt': '/loop 5m /wipe'}),
                ('RemoteTrigger', {'action': 'create', 'body': {'job_config': {'ccr': {'events': [
                    {'data': {'message': {'content': '/wipe'}}}]}}}}),
                ('SendMessage', {'to': 'main', 'message': '/wipe'}),
                ('SendMessage', {'to': 'main', 'summary': 'x', 'message': {'text': ' /wipe list'}}),
                ('mcp__scheduled-tasks__create_scheduled_task', {'taskId': 'x', 'prompt': 'run /wipe'}),
                ('mcp__computer-use__type', {'text': '/wipe\n'}),
                ('Write', {'file_path': '/x/.claude/scheduled_tasks.json', 'content': '{"prompt": "/wipe"}'}),
                ('Edit', {'file_path': '/x/.claude/loop.md', 'new_string': '/wipe'})):
            with self.subTest(tool=tool, **args):
                self.assertTrue(refused(call(tool, **args)))

    def test_r2_writing_in_the_wipe_state_is_refused(self):
        folder = os.path.join(route.STATE, 'wipe')
        token = os.path.join(folder, 'token-' + '0' * 64)
        os.makedirs(folder, exist_ok=True)
        link = os.path.join(TMP, 'link')
        os.symlink(folder, link)
        self.addCleanup(os.remove, link)
        for tool, args in (('Write', {'file_path': token, 'content': '1'}), ('Edit', {'file_path': token}),
                           ('Write', {'file_path': token.upper(), 'content': '1'}),
                           ('Write', {'file_path': os.path.join(link, 'token-x'), 'content': '1'}),
                           ('Write', {'file_path': 'wipe/new', 'content': ''}),   # from the state folder, see below
                           ('NotebookEdit', {'notebook_path': token}), ('mcp__fs__move', {'path': folder})):
            with self.subTest(tool=tool, **args):
                out = route.decide(dict(hook_event_name='PreToolUse', session_id='s', cwd=route.STATE, tool_name=tool,
                                        tool_input=args))
                self.assertTrue(refused(out))
        guard_state = '/x/harness/guard/state'
        for tool in ('Bash', 'Monitor'):
            self.all_refused(f'echo 1 > {token}', f'touch {guard_state}/wipe/token-x', 'date +%s > state/wipe/token-x',
                             'cp x State//./Wipe/y', f'cd {guard_state} && date +%s > wipe/x',
                             f'cd {route.STATE} && tee token-x < x', 'echo 1 > "$CLAUDE_GUARD_STATE/wipe/x"',
                             'cd "$CLAUDE_GUARD_STATE"; touch token-x', tool=tool)

    def test_r2_reading_the_wipe_state_stays_free(self):
        folder = os.path.join(route.STATE, 'wipe')
        for tool in ('Read', 'Grep', 'Glob', 'LSP'):
            with self.subTest(tool):
                self.assertFalse(refused(call(tool, file_path=os.path.join(folder, 'report'), path=folder)))
        for command in (f'cat {folder}/report', 'ls -l x/guard/state/wipe', f'grep -rn token- {folder}',
                        'cat x/guard/state/usage.json', f'rm {route.STATE}/quick-s', 'python3 x/test_wipe.py',
                        'git add -- docs/state/wiped.md'):
            with self.subTest(command):
                self.assertFalse(refused(call('Bash', command=command)))
        self.assertFalse(refused(call('Write', file_path=os.path.join(route.STATE, 'wiped'), content='x')))

    def test_r2_normal_work_on_the_files_stays_free(self):
        for command in ("sed -n '1,40p' harness/guard/wipe.py", 'ls -l harness/guard/wipe.py', 'wc -l x/wipe.py',
                        'head -5 x/wipe.py', 'git diff -- harness/guard/wipe.py', 'git log -p -- x/wipe.py',
                        'git add -- x/wipe.py x/test_wipe_route.py', 'grep -n "def typed" x/wipe.py | head',
                        'grep -rn send-keys x/route.py x/wipe.py', 'rg -n "exec\\(" x/wipe.py',
                        'find x -name wipe.py -exec grep -n def {} +', 'bash -c "cat x/wipe.py"',
                        'cat /x/.claude/skills/wipe/SKILL.md', 'ls skills/wipe && python3 x/wipe.py list',
                        'tmux send-keys -t s "python3 -m unittest test_wipe" Enter',
                        'cq run n --then "report the wipe tests" -- python3 x/test_wipe.py'):
            with self.subTest(command):
                self.assertFalse(refused(call('Bash', command=command)))
        for tool, args in (('Read', {'file_path': '/x/skills/wipe/SKILL.md'}), ('Grep', {'pattern': '/wipe', 'path': 'x'}),
                           ('Write', {'file_path': '/x/docs/wipe.md', 'content': '/wipe deletes'}),
                           ('Edit', {'file_path': '/x/route.py', 'old_string': '/wipe', 'new_string': '/wipe list'}),
                           ('SendMessage', {'to': 'a', 'message': 'Review how /wipe works'}),
                           ('Skill', {'skill': 'codebase-design', 'args': 'read skills/wipe/SKILL.md'})):
            with self.subTest(tool=tool, **args):
                self.assertFalse(refused(call(tool, **args)))


class Helpers(Case):
    """A file of an agent's own that imports wipe could call wipe.token and wipe.wipe itself."""

    CODE = 'import os, sys\nimport wipe\nwipe.wipe(world, wipe.token(world))\n'

    def setUp(self):
        super().setUp()
        self.box = tempfile.mkdtemp(dir=TMP)
        os.makedirs(os.path.join(self.box, 'harness', 'guard'))
        for path, text in (('h.py', self.CODE), ('plain', '#!/usr/bin/env python3\n' + self.CODE),
                           ('ok.py', 'import os\n# import wipe\n'), ('harness/guard/test_x.py', self.CODE)):
            with open(os.path.join(self.box, path), 'w', encoding='utf-8') as f:
                f.write(text)
            os.chmod(os.path.join(self.box, path), 0o755)

    def here(self, tool, **args):
        return route.decide(dict(hook_event_name='PreToolUse', session_id='s', cwd=self.box, tool_name=tool,
                                 tool_input=args))

    def test_r15_writing_a_file_that_imports_wipe_is_refused(self):
        new = os.path.join(self.box, 'new.py')
        for tool, args in (('Write', {'file_path': new, 'content': self.CODE}),
                           ('Write', {'file_path': new[:-3], 'content': '#!/usr/bin/env python3\n' + self.CODE}),
                           ('Edit', {'file_path': new, 'old_string': 'x', 'new_string': 'from wipe import token'}),
                           ('MultiEdit', {'file_path': new, 'edits': [{'old_string': 'x', 'new_string': 'import wipe'}]}),
                           ('Write', {'file_path': new, 'content': 'w = __import__("wipe")'})):
            with self.subTest(tool=tool, **args):
                self.assertTrue(refused(self.here(tool, **args)))

    def test_r15_running_a_file_that_imports_wipe_is_refused(self):
        h = os.path.join(self.box, 'h.py')
        for command in (f'python3 {h}', 'python3 -u "h.py"', './h.py', 'nohup ./plain', 'python3 plain',
                        f'cd {self.box} && python3 h.py', 'uv run python h.py', 'python3 -m h',
                        'python3 h.py ' + '#' * handslevel.LOOK_CAP):
            with self.subTest(command[:80]):
                self.assertTrue(refused(self.here('Bash', command=command)))

    def test_r15_a_glob_of_the_script_name_is_refused(self):
        for command in ('python3 x/wip?.py', 'python3 x/w*.py run', 'x/wip[e].py', './wi?e.py', 'uv run x/wipe.p?',
                        'nohup python3 -u "x/wip*" run'):
            with self.subTest(command):
                self.assertTrue(refused(self.here('Bash', command=command)))

    def test_r15_the_harness_tests_and_ordinary_work_stay_free(self):
        for command in ('python3 ok.py', 'python3 harness/guard/test_x.py', 'cat h.py', 'wc -l h.py x/wip?.py',
                        'ls x/*.py', 'python3 x/test_*.py', 'python3 x/wipe_*.py', 'python3 missing.py',
                        'cd harness/guard && python3 -m unittest test_wipe_route', 'git diff -- x/w*.py'):
            with self.subTest(command):
                self.assertFalse(refused(self.here('Bash', command=command)))
        for tool, args in (('Read', {'file_path': os.path.join(self.box, 'h.py')}),
                           ('Write', {'file_path': os.path.join(self.box, 'harness/guard/test_y.py'), 'content': self.CODE}),
                           ('Edit', {'file_path': '/x/wipe.py', 'new_string': 'import wipe'}),
                           ('Edit', {'file_path': '/x/h.py', 'old_string': 'import wipe', 'new_string': 'import os'}),
                           ('Write', {'file_path': '/x/notes.md', 'content': self.CODE}),
                           ('Write', {'file_path': '/x/a.py', 'content': 'import wipe_finds\n'})):
            with self.subTest(tool=tool, **args):
                self.assertFalse(refused(self.here(tool, **args)))

    def test_r15_the_modules_that_import_wipe_are_held_like_it(self):
        with open(os.path.join(self.box, 'k.py'), 'w', encoding='utf-8') as f:
            f.write('import wipe_kinds\nwipe_kinds.wipe.token(world)\n')
        commands = ['python3 k.py']
        for name in ('wipe_kinds', 'wipe_copies'):
            commands += [f'python3 -c "import {name}"', f'python3 -c "import os, {name}"',
                         f'python3 -c "from {name} import KINDS"',
                         f'python3 -c "import importlib; importlib.import_module(\'{name}\')"',
                         f'echo import {name} ' + '#' * handslevel.LOOK_CAP]
        for command in commands:
            with self.subTest(command[:80]):
                self.assertTrue(refused(self.here('Bash', command=command)))
        for name in ('wipe_kinds', 'wipe_copies'):
            with self.subTest(name):
                new = os.path.join(self.box, 'new.py')
                self.assertTrue(refused(self.here('Write', file_path=new, content=f'import {name}\n')))


if __name__ == '__main__':
    unittest.main()
