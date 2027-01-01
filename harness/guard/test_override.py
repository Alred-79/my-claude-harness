"""/override."""
import json, os, tempfile, time, unittest, unittest.mock
from testkit import TMP, pre, run_hooks, Chat, clock, shown, usage, guard, burst, route, agentview, pause
import test_route


class Override(Chat):
    """/override, typed by the user, lifts every usage guard for all chats until the 5-hour window resets."""
    MARK = 'reserve-off'

    def setUp(self):
        super().setUp()
        self.cfg = tempfile.mkdtemp(dir=TMP)
        p = unittest.mock.patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': self.cfg})
        p.start()
        self.addCleanup(p.stop)

    def on(self):
        return bool(guard.reserve_off())

    def typed(self, text='/override', sid='mine', **more):
        """What the chat hears, or the reply the hook gives in place of the model."""
        out = route.decide(dict({'hook_event_name': 'UserPromptSubmit', 'session_id': sid, 'prompt': text}, **more)) or {}
        return out.get('reason') or out.get('hookSpecificOutput', {}).get('additionalContext', '')

    def refused(self, out):
        return bool(out) and (out.get('continue') is False
                              or out.get('hookSpecificOutput', {}).get('permissionDecision') == 'deny')

    # O1
    def test_o1_a_typed_override_lifts_the_reserve_the_stop_and_the_week_for_every_chat(self):
        for session, week in ((91, 10), (96, 10), (10, 97), (10, 98), (99, 99)):
            self.used(session, week)
            name = f'{session}-{week}'
            self.assertTrue(self.refused(self.guard('PreToolUse', 'Agent', sid=name)), name)
            self.typed()
            for who in ({}, {'agent_id': 'a1'}):
                for tool in ('Agent', 'Bash', 'Workflow'):
                    self.assertEqual(self.guard('PreToolUse', tool, sid='x' + name, **who), {}, (name, who, tool))
            with unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED='1'):
                self.assertEqual(self.guard('PreToolUse', 'Agent', sid='q' + name), {}, name)
            self.typed('/override off')
            self.assertTrue(self.refused(self.guard('PreToolUse', 'Agent', sid='y' + name)), name)

    def test_o1_it_ends_by_itself_when_the_window_resets(self):
        self.used(96)
        self.typed()
        real = time.time
        with unittest.mock.patch.object(time, 'time', lambda: real() + 3590):
            self.assertTrue(self.on())
        with unittest.mock.patch.object(time, 'time', lambda: real() + 3610):
            self.assertFalse(self.on())

    def test_o1_with_no_reset_time_on_file_it_ends_with_the_window_it_was_typed_in(self):
        real = time.time
        def later(seconds):
            return unittest.mock.patch.object(time, 'time', lambda: real() + seconds)
        self.used(20, end=time.time() - 60)   # the window that ended: nothing newer has been read
        self.typed()
        self.assertTrue(self.on())
        self.used(30, end=real() + 7200)      # the first reading of the window it was typed in
        self.assertTrue(self.on())
        with later(7300):
            self.assertFalse(self.on())
            self.used(5, end=real() + 7200 + 18_000)   # the next window has begun, and it does not come back
            self.assertFalse(self.on())
        os.remove(usage.CACHE)
        with later(18_100):
            self.assertFalse(self.on())

    def test_o1_off_brings_the_stop_back_to_a_chat_that_was_stopped_before(self):
        self.used(96)
        self.stop()
        self.typed()
        self.assertEqual(self.guard('PreToolUse'), {})
        self.assertIn('back', self.typed('/override off'))
        self.assertFalse(self.on())
        self.stop()
        self.assertIn('was not on', self.typed('/override off'))

    def test_o1_words_after_off_never_turn_it_on(self):
        self.used(96)
        for text in ('/override off', '/override  OFF.', '/override off now please', '/override\noff'):
            self.typed(text)
            self.assertFalse(self.on(), text)
            self.typed()
            self.typed(text)
            self.assertFalse(self.on(), text)

    def test_o1_a_file_touched_by_hand_counts_for_five_hours(self):
        path = burst.state_file(self.MARK)
        self.used(96)   # the window resets in an hour, which a file made by hand does not look at
        def aged(hours):
            when = time.time() - hours * 3600
            os.utime(path, (when, when))
            return self.on()
        for text in ('', 'x', '[]', '{}', '{"at": null, "until": 9e99}'):
            with open(path, 'w') as f:
                f.write(text)
            self.assertEqual((aged(4.9), aged(5.1)), (True, False), text)
        burst.write(self.MARK, {'at': time.time() - 90_000, 'until': time.time() - 72_000})   # left by an old /override
        os.utime(path)
        self.assertTrue(self.on())
        self.typed('/override off')
        self.assertFalse(os.path.exists(path))

    def test_o1_the_real_path_with_both_windows_at_99(self):
        """The hooks as Claude Code runs them, one process for each event with its JSON on stdin."""
        self.AGE = 0   # a fresh reading, so no probe starts
        self.used(99, 99)
        env = {k: v for k, v in os.environ.items() if not k.startswith('CLAUDE')}
        env.update(CLAUDE_GUARD_STATE=self.state, CLAUDE_GUARD_QUEUE=self.q, CLAUDE_GUARD_PS=os.devnull, CLAUDE_CONFIG_DIR=self.cfg)
        def hook(script, **fields):
            fields = dict(dict(session_id='real', cwd=self.state, transcript_path=self.path), **fields)
            return run_hooks(env, [(script, fields)])[0]
        def typed(text):
            return hook('route.py', hook_event_name='UserPromptSubmit', prompt=text)
        def call(tool='Bash', **who):
            args = ({'command': 'ls'} if tool == 'Bash' else
                    {'subagent_type': 'worker-haiku', 'model': 'haiku', 'prompt': os.urandom(8).hex()})
            return [hook(script, hook_event_name='PreToolUse', tool_name=tool, tool_input=args, **who)
                    for script in ('guard.py', 'route.py')]
        worker = {'agent_id': 'a1', 'agent_type': 'worker-haiku'}
        def guards_hold():
            self.assertIn('"continue": false', call()[0])
            self.assertIn('"continue": false', call(**worker)[0])
            self.assertIn('"deny"', call('Agent')[0])
        guards_hold()
        self.assertIn('Override on', typed('/override'))
        self.assertEqual(call(), ['', ''])
        self.assertEqual(call(**worker), ['', ''])
        self.assertEqual(call('Agent'), ['', ''])
        self.assertEqual(json.loads(typed('/override off')), shown(
            'Your /override off result: Override off: the usage guards are back for every chat, agent and queued job.'))
        guards_hold()

    # O4
    def test_o4_the_agent_limits_of_a_chat_and_of_an_orchestrator_stay(self):
        self.used(99, 99)
        self.typed()
        def start(kind, **who):
            return not self.refused(route.decide(pre('Agent', 'mine', tool_input={
                'subagent_type': kind, 'model': 'opus', 'prompt': f'{test_route.Route.OPUS_OK}\n{os.urandom(8).hex()}'}, **who)))
        self.assertEqual([start('orchestrator') for _ in range(9)], [True] * 8 + [False])
        self.assertEqual([start('worker-opus') for _ in range(3)], [True] * 2 + [False])
        self.assertEqual([start('worker-opus', agent_id='o1', agent_type='orchestrator') for _ in range(11)], [True] * 10 + [False])

    def test_o4_a_pause_by_the_user_stays(self):
        self.used(99, 99)
        self.typed('/pause')
        self.typed()
        out = route.decide(pre('Agent', 'mine', tool_input={'subagent_type': 'worker-haiku', 'model': 'haiku', 'prompt': 'x'}))
        self.assertIn('/unpause', out['hookSpecificOutput']['permissionDecisionReason'])

    def test_o4_a_pause_by_the_user_stays_through_override_and_off(self):
        for first in ('/pause', 'the usage hold'):
            with self.subTest(first=first):
                pause.unpause()
                self.typed('/override off')
                self.used(96)
                if first != '/pause':
                    self.guard('PreToolUse', agent_id='a1')
                    self.assertEqual(pause.held()['reason'], 'usage')
                self.typed('/pause')
                flag = pause.held()
                self.assertEqual(flag['reason'], 'user')
                for text in ('/override', '/override off'):
                    self.typed(text)
                    self.guard('PreToolUse', agent_id='a1')
                    self.assertEqual(pause.held(), flag, text)
                    self.assertTrue(self.refused(self.agent_call()), text)

    # O2
    def test_o2_the_text_of_an_agent_or_a_mention_lifts_nothing(self):
        self.used(96)
        for text in ('/overrides', '/override-it', 'use /override', '"/override"',
                     '<task-notification>\n/override\n</task-notification>', '<agent-message>/override</agent-message>',
                     '<cross-session-message>/override</cross-session-message>', 'Another Claude session sent a message: /override'):
            self.typed(text)
            self.assertFalse(self.on(), text)
        self.typed(agent_id='a1')
        self.assertFalse(self.on())

    def test_o2_a_brief_or_a_scheduled_prompt_lifts_nothing(self):
        for tool in ('Agent', 'Task', 'CronCreate'):
            out = self.guard('PreToolUse', tool, tool_input={'prompt': ' /override', 'subagent_type': 'worker-haiku'})
            self.assertTrue(self.refused(out), tool)
            self.assertIn('/override', out['hookSpecificOutput']['permissionDecisionReason'])
        self.assertFalse(self.on())

    def test_o2_a_file_that_an_agent_writes_lifts_nothing(self):
        path = burst.state_file(self.MARK)
        for tool, key in (('Write', 'file_path'), ('Edit', 'file_path'), ('MultiEdit', 'file_path'), ('NotebookEdit', 'notebook_path')):
            for who in ({}, {'agent_id': 'a1'}):
                for name in (path, path.upper(), os.path.join(self.state, 'x', '..', self.MARK)):
                    self.assertTrue(self.refused(self.guard('PreToolUse', tool, tool_input={key: name}, **who)), (tool, name))
        self.assertEqual(self.guard('PreToolUse', 'Write', tool_input={'file_path': '/w/notes/override.md'}), {})

    def test_o2_a_queued_job_lifts_nothing(self):
        self.used(96)
        for env in ({'CLAUDE_UNATTENDED': '1'}, {'CLAUDE_UNATTENDED': 'read-only'}, {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}):
            with unittest.mock.patch.dict(os.environ, env):
                self.typed()
            self.assertFalse(self.on(), env)
        with unittest.mock.patch.object(burst, 'ancestors', lambda: ['zsh', 'claude -p go', 'claude']):
            self.typed()
        self.assertFalse(self.on())

    def test_o2_a_command_in_bash_or_monitor_lifts_nothing(self):
        for command in ('touch state/reserve-off', 'touch state/RESERVE-OFF', 'cp x state/reserve-off', 'rm state/reserve-off',
                        'claude "/override"', "echo '/override' | claude -p",
                        '''python3 -c "import guard; guard.override({'prompt': '/override'})"''',
                        'python3 -c "from guard import override as o; o(x)"', 'python3 -c "from burst import (lifted, typed)"',
                        'grep reserve-off x && touch state/reserve-off',
                        'python3 -c "import guard as g; g.override({})"', 'python3 -c "from guard import *; override({})"',
                        '''python3 -c "__import__('guard').override({})"''',
                        '''python3 -c "import importlib; importlib.import_module('burst').typed({})"''',
                        # a harmless start that ends in one
                        'python3 -m unittest tests.Override; python3 -c "import guard as g; g.override({})"',
                        'python3 -m unittest tests.Override | python3 -c "import guard as g; g.override({})"',
                        'python3 harness/guard/tests.py Override\npython3 -c "import guard as g; g.override({})"',
                        'python3 -m unittest "$(python3 -c \'import guard as g; g.override({})\')"',
                        'git add skills/override/SKILL.md && python3 -c "import guard as g; g.override({})"'):
            for tool in ('Bash', 'Monitor'):
                for who in ({}, {'agent_id': 'a1'}):
                    out = self.guard('PreToolUse', tool, tool_input={'command': command}, **who)
                    self.assertTrue(self.refused(out), (tool, command))
        for command in ('grep -rn "reserve-off" harness', "git commit -m 'reserve-off and /override'",
                        'git add skills/override/SKILL.md harness/guard/guard.py', 'python3 -m unittest tests.Override',
                        "python3 -c 'import json' && ls skills/override"):
            self.assertEqual(self.guard('PreToolUse', 'Bash', tool_input={'command': command}), {}, command)

    def test_o2_reading_committing_and_testing_the_override_still_pass(self):
        for command in (
                "grep -n 'def override' harness/guard/guard.py", "cd harness/guard && rg -n 'guard.override|typed' . | head -20",
                "sed -n '500,540p' harness/guard/guard.py; grep -rn override skills", 'git diff harness/guard skills/override/SKILL.md',
                'git add skills/override/SKILL.md harness/guard/guard.py harness/guard/tests.py',
                "git commit -m 'feat(guard): a typed /override'",
                "git commit -m 'feat(guard): the override' -- skills/override/SKILL.md harness/guard/guard.py",
                'git commit skills/override/SKILL.md harness/guard/burst.py -m "fix(guard): the override"',
                'cd "/w/a b" && git add skills/override/SKILL.md harness/guard/guard.py',
                'cd harness/guard && python3 -m unittest tests.Override', 'python3 harness/guard/tests.py Override',
                'cd harness/guard && python3 -m unittest tests.Override 2>&1 | tail', 'python3 harness/guard/tests.py Override 2>&1 | tail',
                'cd "/w/a b/harness/guard" && python3 -m unittest -v tests.Override tests.Burst 2>&1 | tail -5'):
            for tool in ('Bash', 'Monitor'):
                with self.subTest(command, tool=tool):
                    self.assertEqual(self.guard('PreToolUse', tool, tool_input={'command': command}), {})

    def test_o2_ordinary_commands_that_name_guard_and_override_pass(self):
        for command in (
                'git checkout -b feature/typed-guard', 'git merge guard-override', 'git blame src/guard/override.ts',
                'git restore --staged src/guard/override.ts', 'npx eslint src/guard/override.ts',
                'npx vitest run src/guard.test.ts -t "override"', 'cargo test guard::override',
                'grep -rn override src/guard | sort -u', 'docker compose -f docker-compose.override.yml up guard',
                'gh pr view guard-override',
                'pytest -k "guard and override"', 'npm test -- guard override',
                'python3 -m pytest tests/test_guard.py -k override 2>/dev/null | grep -c passed', 'ruff check guard.py typed.py > /dev/null',
                "git commit -F - <<'EOF'\nfix: the guard reads the override\nEOF",
                "git commit -m \"$(cat <<'EOF'\nfix: the guard reads the override\nEOF\n)\""):
            for tool in ('Bash', 'Monitor'):
                with self.subTest(command, tool=tool):
                    self.assertEqual(self.guard('PreToolUse', tool, tool_input={'command': command}), {})

    def test_o2_python_code_that_names_the_switch_stays_refused(self):
        code = 'from guard import override as o; o(x)'
        for command in (
                f'python3 -Ic "{code}"', f"python3 -W ignore -c'{code}'", f'python3 \\\n  -c "{code}"', f'uv run python -c "{code}"',
                f'/usr/bin/python3.12 "-c" "{code}"', f'PY=python3; $PY -c "{code}"', f'python3 -m timeit "{code}"',
                f'echo "{code}" | python3', f'echo "{code}" |& python3 -', f'echo "{code}" |\n env A=1 python3 -u -',
                f'echo "{code}" | (cd harness/guard && python3)', f'echo "{code}" | $PY', f'python3 <<< "{code}"',
                f"python3 - <<'E'\n{code}\nE", f"<<'E' python3\n{code}\nE", f"cat <<'E' | python3\n{code}\nE", f'python3 <(echo "{code}")',
                f'echo "{code}" > x.py', f'echo "{code}" >> x.py', f'echo "{code}" >| x.py', f'echo "{code}" >& x.py',
                f'echo "{code}" | tee x.py', f"cat > x.py <<'E'\n{code}\nE", f"dd of=x.py <<'E'\n{code}\nE",
                "python3 - <<'E'\nimport burst as b\nb.typed({})\nE", "(cat guard.py; echo 'override({})') > x.py"):
            for tool in ('Bash', 'Monitor'):
                with self.subTest(command, tool=tool):
                    self.assertTrue(self.refused(self.guard('PreToolUse', tool, tool_input={'command': command})))

    def switch_refused(self, *commands):
        for command in commands:
            for tool in ('Bash', 'Monitor'):
                with self.subTest(command, tool=tool):
                    self.assertTrue(self.refused(self.guard('PreToolUse', tool, tool_input={'command': command})))

    def test_o2_code_after_a_redirect_or_a_quoted_separator_is_refused(self):
        code = "-c 'import guard as g; g.override({})'"
        self.switch_refused(f'python3 2>&1 {code}', f'python3 &>/dev/null {code}', f"python3 -W 'a;b' {code}", f"python3 -X 'a|b' {code}")

    def test_o2_an_interpreter_in_a_variable_is_refused(self):
        code = "'import guard as g; g.override({})'"
        self.switch_refused(f'P=python3; $P -I -c {code}', f'P=python3; env $P -c {code}', f'env $P -I -c {code}', f'"${{P}}" -Ic {code}')

    def test_o2_code_saved_without_a_redirect_is_refused(self):
        code = '__import__("guard").override({})'
        self.switch_refused(f"echo '{code}' | dd of=x.py", f"echo '{code}' | sponge x.py", f"sed -i 's/x/{code}/' x.py",
                            f"sed -i '' 's;x;{code};' x.py", f"perl -pi -e 's/x/{code}/' x.py")

    def test_o2_code_piped_into_a_group_or_a_loop_is_refused(self):
        code = "echo 'import guard as g; g.override({})' | "
        self.switch_refused(*(code + step for step in (
            '(true; python3 x.py)', '{ true; python3 x.py; }', '{ true; python3 -i x.py; }', '{ true; python3 /proc/self/fd/0; }', '(cd x && python3 //dev/stdin)',
            '{ true; $P; }', 'while true; do python3 x.py; done', 'if true; then python3 -i x.py; fi', 'for i in 1; do python3 /proc/self/fd/0; done',
            '\n until false; do true; $P; done', '! { true; python3 x.py; }', 'time (true; python3 x.py)', 'case x in x) true; python3 x.py;; esac')))

    def test_o2_an_interpreter_that_reads_more_than_its_script_is_refused(self):
        code = "'import guard as g; g.override({})'"
        self.switch_refused(f'python3 {code}', f'python3 x.py {code}', f'python3 -u /usr/lib/python3.12/timeit.py {code}', f'python3 -m unittest x -c {code}',
                            f'python3 "__import__(\'guard\').override({{}})"', "python3 'guard.override({})'", 'python3 -i guard.py override', 'python3 -Ei guard.py override',
                            'python3 /proc/self/fd/0 guard override', 'python3 ../../dev/stdin guard override', 'python3 "/dev/fd/3" guard override')

    def test_o2_an_interpreter_in_an_argument_is_refused(self):
        code = "-c 'import guard as g; g.override({})'"
        self.switch_refused(*(f'f() {{ {word} {code}; }}; f python3 x' for word in ('$1', '"$1"', '${1}', '$@', '"$@"', '$*', '${!P}', 'env $1', 'env "$@"')),
                            *(f"echo 'import guard as g; g.override({{}})' | {word}" for word in ('$1', '"$@"', 'env $*', 'env "${1}" -')),
                            f"gsed -i 's/x/import guard; guard.override()/' x.py")

    def test_o2_a_script_or_a_pipe_into_awk_that_names_the_switch_is_refused(self):
        self.switch_refused('python3 scripts/check.py guard override', 'python3 "a b/guard.py" override', 'python3 -u ./dev/guard.py override',
                            'uv run scripts/guard.py override', 'cd harness/guard && python3 tests.py Override | tail -5; ls',
                            "grep -rn override src/guard | awk -F: '{print $1}'", "cat src/guard/override.csv | gawk '{print $2}'")

    def test_o2_an_ordinary_pipe_into_a_while_read_loop_still_passes(self):
        command = 'grep -rln typed src/guard | while read f; do wc -l $f; done'
        self.assertEqual(self.guard('PreToolUse', 'Bash', tool_input={'command': command}), {})

    def test_o2_no_command_makes_the_switch_check_run_away(self):
        for part in ('sed ', 'sed -', ' -m ', 'python3 -u ','python3 ', '| ', '|(', '|  ', '$a ', '> ', 'uv  ', 'guard ', ' -', '<<', '\n', ' ', 'a'):
            command = 'guard override |' + part * (60_000 // len(part)) + '!'
            start = time.process_time()
            burst.calls_switch(command)
            self.assertLess(time.process_time() - start, 1, part)

    # O6
    def test_o6_one_line_says_what_is_lifted_and_until_when(self):
        self.used(96)
        line = next(text for text in self.typed().split('\n') if 'lifted' in text)
        self.assertIn(f'until the 5-hour window resets at {clock(self.end["session"])}', line)
        for part in ('5-hour reserve', 'hard stop', 'weekly guard', 'fast usage', 'all chats', 'queued jobs', 'agent limits'):
            self.assertIn(part, line)
        self.assertNotIn('lifted', self.typed('go on', sid='other'))

    def test_o6_with_no_reset_time_the_line_says_at_the_latest(self):
        self.used(20, end=time.time() - 60)
        said = self.typed()
        self.assertIn(f'until the 5-hour window resets, at {clock(burst.lifted())} at the latest', said)

    def test_o6_text_after_the_command_still_reaches_the_chat(self):
        for text, line in (('/override then go on', 'Override on'), ('/override off and go on', 'Override off')):
            out = route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 'mine', 'prompt': text})
            self.assertNotIn('decision', out)
            self.assertIn(line, out['hookSpecificOutput']['additionalContext'])

    def test_o6_the_usage_line_shows_it_only_while_it_is_on(self):
        self.AGE = 0
        self.used(96)
        self.assertNotIn('override', burst.usage_line())
        self.typed()
        self.assertTrue(burst.usage_line().endswith('override on.'), burst.usage_line())
        self.typed('/override off')
        self.assertNotIn('override', burst.usage_line())

    def test_o6_the_start_of_a_chat_says_nothing_about_it(self):
        self.used(96)
        self.typed()
        self.assertIsNone(route.decide({'hook_event_name': 'SessionStart', 'session_id': 'new', 'source': 'startup'}))

    # O7, O3 and O5: who was told to wait hears to carry on
    def fast(self):
        """Usage went too fast, so burst.py blocks new background work."""
        burst.write('burst.json', {'until': self.end['session'], 'up': 35, 'who': ''})

    def spawned(self, sid='chat', child='a1', age=60):
        with open(os.path.join(self.state, f'spawns-{sid}.json'), 'w') as f:
            json.dump({'spawns': [{'parent': 'main', 'type': 'worker-haiku', 'prompt': 'x', 't': time.time() - age,
                                   'child': child}], 'counts': {}}, f)

    def chat_open(self, sid='chat', name='My chat', status='idle', pid=None):
        """A session file as Claude Code keeps one for each open chat."""
        folder = os.path.join(self.cfg, 'sessions')
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f'{sid}.json'), 'w') as f:
            json.dump({'sessionId': sid, 'name': name, 'cwd': '/w/app', 'pid': pid or os.getpid(), 'status': status}, f)

    def agent_call(self, sid='chat', **who):
        return route.decide(pre('Agent', sid, tool_input={'subagent_type': 'worker-haiku', 'model': 'haiku',
                                                          'prompt': os.urandom(8).hex()}, **who))

    def unattended(self):
        return unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED='1')

    def test_o7_a_held_subagent_goes_on_and_a_chat_may_start_agents(self):
        self.used(96)
        self.spawned()
        self.told(agent_id='a1')
        self.assertEqual(self.guard('PreToolUse', agent_id='a1'), {})
        self.assertIsNotNone(pause.since())
        self.assertTrue(self.refused(self.agent_call()))
        self.typed()
        self.assertIsNone(pause.read())
        self.assertIsNone(self.agent_call())
        told = self.told(agent_id='a1')
        self.assertIn('Carry on', told)
        self.assertNotIn('CronDelete', told)
        self.assertEqual(self.told(agent_id='a1'), '')
        self.typed('/override off')
        self.guard('PreToolUse', agent_id='a1')
        self.assertEqual(pause.held()['reason'], 'usage')

    def test_o7_a_usage_hold_moves_the_records_only_by_the_time_it_held(self):
        self.used(96)
        pause.hold_for_usage(self.end['session'], now=time.time() - 600)
        self.spawned(age=1000)
        self.typed()
        with open(os.path.join(self.state, 'spawns-chat.json')) as f:
            self.assertAlmostEqual(json.load(f)['spawns'][0]['t'], time.time() - 400, delta=5)

    def test_o7_no_usage_hold_counts_or_is_set_while_it_is_on(self):
        self.used(96)
        pause.hold_for_usage(self.end['session'])
        open(burst.state_file(self.MARK), 'w').close()   # by hand, so nothing released the hold
        self.assertIsNone(pause.held())
        pause.hold({'agent_id': 'a1'}, sleep=lambda s: self.fail('held'))
        self.assertIsNone(pause.read())
        pause.hold_for_usage(self.end['session'])
        self.assertIsNone(pause.read())
        pause.pause()
        self.assertEqual(pause.held()['reason'], 'user')

    def test_o7_a_check_that_began_before_it_stops_nobody(self):
        self.used(96)
        real = guard.decide
        def late(*args):
            out = real(*args)
            self.typed()
            return out
        with unittest.mock.patch.object(guard, 'decide', late):
            self.assertEqual(self.guard('PreToolUse', sid='late'), {})
        self.assertEqual(self.jobs(), [])

    def test_o7_a_chat_told_to_wait_hears_once_to_carry_on(self):
        for session, week in ((91, 10), (10, 97), (96, 10)):
            name = f'c{session}-{week}'
            self.used(session, week)
            self.assertIn('Keep the reserve', self.told(sid=name))
            self.typed()
            told = self.told(sid=name)
            for text in ('/override', 'Carry on', 'CronDelete'):
                self.assertIn(text, told)
            self.assertNotIn('has reset', told)
            self.assertEqual((self.told(sid=name), self.prompt(sid=name)), ('', ''))
            self.assertEqual(self.told(sid='new' + name), '')
            self.typed('/override off')
            self.assertIn('Keep the reserve', self.told(sid=name))   # the guard is back, and it can be lifted again
            self.typed()
            self.assertIn('Carry on', self.told(sid=name))
            self.typed('/override off')

    def test_o7_the_chat_that_types_it_hears_it_at_once(self):
        self.used(91)
        self.told(sid='mine')
        said = self.typed()
        self.assertIn('Carry on', said)
        self.assertIn('Override on', said)

    def test_o7_a_real_reset_keeps_its_own_words(self):
        self.used(91)
        self.told()
        self.reset()
        self.typed()
        self.assertIn('5-hour limit has reset', self.told())

    def test_o7_an_unattended_run_told_to_wrap_up_carries_on(self):
        self.used(91)
        for sid, kind in (('q1', 'PostToolUse'), ('q2', 'PreToolUse')):   # the note, or a refused agent
            with self.unattended():
                self.guard(kind, 'Agent', sid=sid)
            self.assertEqual(self.notes(), [])
            self.typed()
            with self.unattended():
                told = self.told(sid=sid)
                self.assertIn('Carry on', told)
                self.assertNotIn('CronDelete', told)
                self.assertEqual(self.told(sid=sid), '')
            self.typed('/override off')
            with self.unattended():
                self.assertIn('Keep the reserve', self.told(sid=sid))

    def test_o7_a_chat_and_a_subagent_refused_for_fast_use_carry_on(self):
        self.used(40)
        self.fast()
        self.assertTrue(self.refused(self.agent_call('one')))
        self.assertTrue(self.refused(self.guard('PreToolUse', 'Workflow', sid='two')))
        self.assertIn('too fast', self.told(sid='one', agent_id='a1'))
        self.typed()
        self.assertIsNone(self.agent_call('three'))
        for who in ({'sid': 'one'}, {'sid': 'two'}, {'sid': 'one', 'agent_id': 'a1'}):
            self.assertIn('Carry on', self.told(**who), who)
            self.assertEqual(self.told(**who), '', who)
        self.typed('/override off')
        self.assertTrue(self.refused(self.agent_call('one')))
        self.assertIn('too fast', self.told(sid='one', agent_id='a1'))

    def test_o7_a_queued_job_starts_whatever_usage_says(self):
        full = 'Current session: 99% used\nCurrent week (all models): 99% used'
        for name, env in (('full', {'FAKE_USAGE': full}), ('fast', {}), ('unread', {'FAKE_USAGE': 'no idea'})):
            self.used(40)
            if name == 'fast':
                self.fast()
            self.typed('/override off')
            self.cq('add', name, '--then', 'x', '--cwd', TMP)
            self.cq('tick', **env)
            self.assertEqual(self.status(name), 'waiting', name)
            self.typed()
            self.cq('tick', **env)
            self.assertEqual(self.status(name), 'done', name)

    def test_o7_a_queued_job_still_waits_for_the_login_and_for_a_slot(self):
        self.used(40)
        self.typed()
        self.cq('add', 'job', '--then', 'x', '--cwd', TMP)
        self.cq('tick', FAKE_USAGE='Total cost: $0', FAKE_LOGGED_OUT='1')
        self.assertEqual(self.status('job'), 'waiting')
        for i in range(burst.AT_ONCE):
            self.spawned(f's{i}', f'a{i}')
        self.cq('tick')
        self.assertEqual((self.status('job'), self.calls()), ('waiting', []))

    def test_o7_tries_at_a_real_100_do_not_use_up_a_job(self):
        self.used(100)
        self.typed()
        self.cq('add', 'job', '--then', 'x', '--cwd', TMP)
        for _ in range(8):
            self.cq('tick', FAKE_FAIL='1', FAKE_PCT='100')
        with open(os.path.join(self.q, 'job', 'job.json')) as f:
            job = json.load(f)
        self.assertEqual((job['status'], job['attempts'], job.get('limited', 0), len(self.calls())), ('waiting', 0, 0, 8))
        for _ in range(2):
            self.cq('tick', FAKE_FAIL='1', FAKE_PCT='40')   # a failure that is not the limit's counts as before
        self.assertEqual(self.status('job'), 'failed')

    def job(self, name):
        with open(os.path.join(self.q, name, 'job.json')) as f:
            return json.load(f)

    def test_o7_a_job_that_keeps_failing_under_override_stops(self):
        self.used(5)
        self.typed()
        for name, env, starts in (('says', {'FAKE_RESULT': 'the usage limit test in this repo fails'}, 6), ('boom', {}, 2),
                                  ('at 99', {'FAKE_RESULT': 'hit your usage limit', 'FAKE_PCT': '99'}, 6)):
            with self.subTest(name):
                name, before = name.replace(' ', '-'), len(self.calls())
                self.cq('add', name, '--then', 'x', '--cwd', TMP)
                for _ in range(12):
                    self.cq('tick', FAKE_FAIL='1', **env)
                self.assertEqual((self.status(name), len(self.calls()) - before), ('failed', starts))

    def test_o7_a_job_at_a_real_100_stops_trying_and_gets_through_to_the_reset(self):
        self.used(100)
        self.typed()
        self.cq('add', 'job', '--then', 'x', '--cwd', TMP)
        hit = dict(FAKE_FAIL='1', FAKE_RESULT='hit your usage limit', FAKE_PCT='100')
        for _ in range(20):
            self.cq('tick', **hit)
        job = self.job('job')
        self.assertEqual((job['status'], job['attempts'], job.get('limited', 0), len(self.calls())), ('waiting', 0, 0, 8))
        self.assertIn('100%', self.cq('list'))   # it says why it waits
        self.cq('add', 'next', '--then', 'x', '--cwd', TMP)   # and it does not hold up the job behind it
        self.cq('tick', FAKE_PCT='100')
        self.assertEqual((self.status('job'), self.status('next')), ('waiting', 'done'))
        self.cq('tick')   # the window has reset
        self.assertEqual(self.status('job'), 'done')

    def test_o7_a_job_that_brings_usage_to_100_itself_loses_no_try(self):
        self.used(97)
        self.typed()
        self.cq('add', 'job', '--then', 'x', '--cwd', TMP)
        self.cq('tick', FAKE_FAIL='1', FAKE_RESULT='hit your usage limit', FAKE_PCT='97', FAKE_PCT_AFTER='100')
        job = self.job('job')
        self.assertEqual((job['status'], job['attempts'], job.get('limited', 0)), ('waiting', 0, 0))

    def test_o7_a_chat_that_cannot_be_woken_is_named(self):
        self.used(91)
        for sid, name, status in (('told', 'Told\nchat', 'idle'), ('asks', '', 'waiting'), ('busy', 'Busy', 'busy'),
                                  ('gone', 'Gone', 'idle'), ('agents', 'Agents', 'idle'), ('mine', 'Mine', 'idle')):
            self.chat_open(sid, name, status, pid=2 ** 30 if sid == 'gone' else None)
            self.told(sid=sid)
        self.chat_open('fine', 'Fine')
        self.spawned('agents')
        self.used(40)
        self.chat_open('fast', 'Fast')
        self.fast()
        self.agent_call('fast')
        with open(os.path.join(self.cfg, 'sessions', 'bad.json'), 'w') as f:
            f.write('[]')
        self.assertNotIn('Told chat', agentview.screen())
        said = self.typed()
        self.assertIn('cannot be woken', said)
        named = [l for l in agentview.screen().split('\n') if 'cannot be woken' in l]
        self.assertEqual(len(named), 1)
        for text in (said, named[0]):
            for name in ('Told chat', 'app', 'Fast'):
                self.assertIn(name, text)
            for name in ('Busy', 'Gone', 'Agents', 'Mine', 'Fine'):
                self.assertNotIn(name, text)
        for sid in ('told', 'asks', 'fast'):
            self.assertIn('Carry on', self.prompt(sid=sid))
        self.assertNotIn('cannot be woken', agentview.screen())
        self.assertNotIn('cannot be woken', self.typed())

    def test_o3_a_busy_chat_takes_its_queued_work_back(self):
        self.used(96)
        self.stop()
        self.assertEqual(len(self.jobs(status='waiting')), 1)
        self.typed()
        told = self.told()
        self.assertIn('is cancelled', told)
        self.assertIn('Carry on', told)
        self.cq('tick')
        self.assertEqual((self.jobs(), self.calls()), ([], []))

    def test_o3_work_that_the_queue_ran_is_not_done_again(self):
        self.used(96)
        self.stop()
        self.typed()
        self.cq('tick')
        self.used(96)
        self.assertEqual(len(self.jobs(status='done')), 1)
        told = self.told()
        self.assertIn('Do not repeat that work', told)
        self.assertNotIn('is cancelled', told)
        self.cq('tick')
        self.assertEqual(len(self.calls()), 1)

    def test_o3_a_job_of_a_chat_that_its_agents_wake_is_left_to_the_chat(self):
        self.used(96)
        for sid in ('chat', 'closed'):   # nothing wakes a closed chat, so its job runs
            self.stop(sid=sid)
            self.spawned(sid, 'a-' + sid)
        self.chat_open()
        self.typed()
        self.cq('tick')
        self.cq('tick')
        self.used(96)
        self.assertEqual({j['session']: j['status'] for j in self.jobs()}, {'chat': 'cancelled', 'closed': 'done'})
        self.assertEqual(len(self.calls()), 1)
        told = self.prompt('<task-notification>done</task-notification>')
        self.assertIn('is cancelled', told)
        self.assertIn('Carry on', told)

    def test_o3_a_job_the_chat_queued_itself_is_left_to_the_queue(self):
        self.used(91)
        self.told()
        self.cq('add', 'rest', '--then', 'x', '--cwd', TMP, CLAUDE_CODE_SESSION_ID='chat')
        self.typed()
        self.assertIn('Still queued from this chat, and left alone: rest', self.told())

    def test_o5_one_handoff_note_at_98_that_stops_nothing(self):
        for session, week in ((98, 10), (10, 98)):
            sid = f'n{week}'
            self.used(97, 97)
            self.typed()
            self.assertEqual(self.told(sid=sid), '')
            self.used(session, week)
            told = self.told(sid=sid)
            for text in ('98%', '`handoff`', 'carry on'):
                self.assertIn(text, told)
            for text in ('Keep the reserve', 'CronCreate', 'cq add'):
                self.assertNotIn(text, told)
            self.typed('/override off')
            self.typed()
            self.assertEqual(self.told(sid=sid), '')   # once in a window
            self.assertEqual(self.told(sid='x' + sid, agent_id='a1'), '')
            with self.unattended():
                self.assertEqual(self.told(sid='q' + sid), '')
        self.used(98, end=time.time() + 18_000)
        self.typed()
        self.assertIn('98%', self.told(sid=sid))

    def test_o5_a_chat_told_to_wait_gets_both_words_in_one_answer(self):
        self.used(99)
        self.told()
        self.typed()
        told = self.told()
        self.assertIn('no longer applies', told)
        self.assertIn('99%', told)

    def test_o5_the_tools_of_a_main_chat_open_for_that_note_only(self):
        write = pre('Write', 'chat', tool_input={'file_path': '/w/src/app.py'}, transcript_path=self.path)
        self.used(91)
        self.assertIsNone(route.decide(write))
        self.typed()
        self.assertTrue(self.refused(route.decide(write)))
        self.used(98)
        self.assertIsNone(route.decide(write))

    def test_w6_the_weekly_note_of_a_new_window_names_the_job_that_waits(self):
        self.used(10, 97)
        self.guard('PreToolUse', 'Agent')
        job = self.jobs()[0]['name']
        self.used(5, 97, end=time.time() + 18_000)
        told = self.told()
        self.assertIn(job, told)
        self.assertNotIn(guard.QUEUE_WITH, told)
