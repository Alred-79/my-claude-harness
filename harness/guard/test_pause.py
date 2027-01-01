"""/pause."""
import json, os, subprocess, sys, time, unittest, unittest.mock
from testkit import HERE, TMP, data, pre, own_state, shown, guard, burst, route, pause


class Pause(unittest.TestCase):
    """/pause and /unpause: one flag for every chat; subagents wait at their next tool call (docs/specs/pause.md)."""

    HOW = ("Type /unpause in any chat that's free, or run `python3 ~/.claude/harness/guard/pause.py --unpause` in a terminal. "
           "A chat waiting on a paused agent can't take /unpause until you press Esc.")

    def setUp(self):
        self.state = own_state(self)
        self.now = time.time()

    def flag(self, text):
        with open(pause.flag_path(self.state), 'w') as f:
            f.write(text)

    def spawns(self, sid):
        with open(os.path.join(self.state, f'spawns-{sid}.json')) as f:
            return json.load(f)['spawns']

    def spawn(self, sid, child, age=600, stopped=False):
        """One entry in the session's spawn log, as route.py writes it."""
        path = os.path.join(self.state, f'spawns-{sid}.json')
        data = {'spawns': self.spawns(sid), 'counts': {}} if os.path.exists(path) else {'spawns': [], 'counts': {}}
        entry = {'parent': 'main', 'type': 'worker-sonnet', 'prompt': f'brief {child}', 't': self.now - age, 'save': False}
        if child:
            entry['child'] = child
        if stopped:
            entry['stopped'] = self.now
        data['spawns'].append(entry)
        with open(path, 'w') as f:
            json.dump(data, f)

    def prompt(self, text, sid='chat'):
        return route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': sid, 'prompt': text})

    def agent_call(self, tool='Agent', sid='chat', **extra):
        args = {'subagent_type': 'worker-sonnet', 'prompt': os.urandom(8).hex(), 'description': 'Fix it', 'model': 'sonnet'}
        return route.decide(pre(tool, sid, tool_input=args, **extra))

    def refused_for_pause(self, out):
        reason = (out or {}).get('hookSpecificOutput', {}).get('permissionDecisionReason', '')
        return 'paused' in reason

    def never(self, seconds):
        raise AssertionError('held')

    def hook(self, hook, state=None):
        env = dict(os.environ, CLAUDE_GUARD_STATE=state or self.state)
        run = subprocess.Popen([sys.executable, os.path.join(HERE, 'pause.py')], env=env, cwd=TMP, text=True,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        run.stdin.write(hook if isinstance(hook, str) else json.dumps(hook))
        run.stdin.close()
        return run

    # R1
    def test_typed_pause_sets_the_flag_and_counts_agents_without_the_model(self):
        self.spawn('s1', 'a1'), self.spawn('s1', 'a2'), self.spawn('s2', 'b1')
        self.spawn('s2', 'b2', stopped=True), self.spawn('s3', None)   # finished, and never started: not counted
        out = self.prompt('/pause')
        self.assertEqual(out, shown('Your /pause result: Paused 3 agents in 2 chats. ' + self.HOW))
        self.assertAlmostEqual(pause.since(), time.time(), delta=5)
        for other in ('/pauses', 'pause', 'why does /pause exist'):
            self.assertNotEqual((self.prompt(other) or {}).get('decision'), 'block', other)

    def test_one_agent_in_one_chat_reads_right(self):
        self.spawn('s1', 'a1')
        self.assertEqual(pause.pause(), 'Paused 1 agent in 1 chat. ' + self.HOW)

    def test_pause_twice_keeps_the_first_time(self):
        pause.pause(now=self.now - 300)
        out = pause.pause(now=self.now)
        self.assertTrue(out.startswith('Already paused since'), out)
        self.assertIn('/unpause', out)
        self.assertEqual(pause.since(now=self.now), self.now - 300)

    def test_the_script_clears_from_a_terminal_but_no_command_line_pauses(self):
        env = dict(os.environ, CLAUDE_GUARD_STATE=self.state)

        def run(*args):
            return subprocess.run([sys.executable, os.path.join(HERE, 'pause.py'), *args], env=env, cwd=TMP, capture_output=True,
                                  text=True, timeout=20, input='')
        pause.pause()
        done = run('--unpause')
        self.assertEqual((done.returncode, done.stdout.strip(), done.stderr), (0, 'Resumed 0 agents in 0 chats (paused 0 min).', ''))
        for args in (('--pause',), ('-m', 'pause'), ('--pause', '--unpause')):
            done = run(*args)
            self.assertNotEqual(done.returncode, 0, args)
            self.assertIsNone(pause.since(), args)
            self.assertFalse(os.path.exists(pause.flag_path(self.state)), args)

    # R2
    def test_a_subagent_waits_at_its_next_tool_call_until_the_flag_clears(self):
        pause.pause()
        sleeps = []
        def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 3:
                pause.unpause()
        pause.hold(pre('Bash', 's1', agent_id='a1', agent_type='worker-sonnet'), sleep=sleep)
        self.assertEqual(sleeps, [2, 2, 2])   # a cheap poll, not a busy loop
        pause.hold(pre('Bash', 's1', agent_id='a1'), sleep=self.never)   # cleared: no wait at all

    def test_a_main_chat_is_never_held(self):
        pause.pause()
        pause.hold(pre('Bash', 's1'), sleep=self.never)
        pause.hold(pre('Agent', 's1', tool_input={}), sleep=self.never)

    def test_the_hook_holds_a_real_subagent_call_and_lets_it_go(self):
        pause.pause()
        held = self.hook(pre('Bash', 's1', agent_id='a1'))
        main = self.hook(pre('Bash', 's1'))
        self.assertEqual(main.wait(timeout=10), 0)   # the main chat goes on at once
        time.sleep(3)
        self.assertIsNone(held.poll())
        pause.unpause()
        self.assertEqual(held.wait(timeout=10), 0)
        self.assertEqual((held.stdout.read(), held.stderr.read()), ('', ''))   # no decision: the call goes on as before
        for run in (held, main):
            run.stdout.close(), run.stderr.close()

    # R3
    def test_no_new_agent_starts_from_a_main_chat(self):
        pause.pause()
        for tool in ('Agent', 'Task', 'Workflow'):
            out = self.agent_call(tool)
            self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny', tool)
            reason = out['hookSpecificOutput']['permissionDecisionReason']
            self.assertIn('paused', reason)
            self.assertIn('/unpause', reason)
        self.assertFalse(os.path.exists(os.path.join(self.state, 'spawns-chat.json')))   # a refused spawn is not counted
        pause.unpause()
        self.assertIsNone(self.agent_call())

    def test_a_subagents_spawn_is_held_by_the_hook_not_refused(self):
        pause.pause()
        self.assertFalse(self.refused_for_pause(self.agent_call(agent_id='o1', agent_type='orchestrator')))

    def test_the_quick_prompt_does_not_lift_the_pause(self):
        self.prompt('/quick fix it')
        pause.pause()
        self.assertTrue(self.refused_for_pause(self.agent_call()))

    # R4
    def test_typed_unpause_clears_the_flag_and_says_how_long(self):
        self.spawn('s1', 'a1', age=40 * 60), self.spawn('s2', 'b1', age=40 * 60)
        pause.pause(now=self.now - 30 * 60)
        out = self.prompt('/unpause')
        self.assertEqual(out, shown('Your /unpause result: Resumed 2 agents in 2 chats (paused 30 min).'))
        self.assertIsNone(pause.since())
        self.assertFalse(os.path.exists(pause.flag_path(self.state)))
        for other in ('/unpaused', 'unpause'):
            self.assertNotEqual((self.prompt(other) or {}).get('decision'), 'block', other)

    def test_unpause_when_nothing_is_paused(self):
        self.assertEqual(self.prompt('/unpause'), shown('Your /unpause result: Nothing is paused.'))

    def test_a_long_pause_does_not_age_running_agents(self):
        self.spawn('s1', 'a1', age=3 * 3600)
        pause.pause(now=self.now - 3 * 3600 + 600)   # 10 min after it started
        route.decide({'hook_event_name': 'SubagentStop', 'session_id': 's1', 'agent_id': 'other'})   # a write while paused
        self.assertEqual(len(self.spawns('s1')), 1)
        pause.unpause(now=self.now)
        moved = self.spawns('s1')[0]
        self.assertAlmostEqual(moved['t'], self.now - 600, delta=1)
        self.assertTrue(route.running(moved, time.time()))   # it keeps its slot

    def test_a_spawn_held_during_the_pause_gets_a_fresh_start(self):
        pause.pause(now=self.now - 2 * 3600)
        self.spawn('s1', None, age=3600)   # recorded while paused, an hour ago, then held
        pause.unpause(now=self.now)
        self.assertAlmostEqual(self.spawns('s1')[0]['t'], self.now, delta=1)   # within START_GRACE for its SubagentStart

    # R6
    def test_a_pause_lapses_after_a_day(self):
        pause.pause(now=self.now - pause.LAPSE - 5)
        self.assertIsNone(pause.since(now=self.now))
        pause.hold(pre('Bash', 's1', agent_id='a1'), sleep=self.never)
        self.assertFalse(self.refused_for_pause(self.agent_call()))
        self.assertTrue(pause.unpause().startswith('Resumed'))   # the next /unpause clears it

    def test_the_usage_guard_resuming_its_runs_leaves_the_pause_set(self):
        pause.pause()
        burst.resume()   # burst.py keeps the runs it stopped in a file of its own
        self.assertIsNotNone(pause.since())

    def test_a_hold_ends_at_the_lapse(self):
        start = self.now
        pause.pause(now=start)
        times = iter([start + pause.LAPSE - 4, start + pause.LAPSE - 2, start + pause.LAPSE + 1])
        sleeps = []
        pause.hold(pre('Bash', 's1', agent_id='a1'), sleep=sleeps.append, clock=lambda: next(times))
        self.assertEqual(sleeps, [2, 2])

    # R7
    def test_a_bad_flag_holds_nothing(self):
        for text in ('', 'not json', '[]', '{}', '{"since": "x"}', '{"since": null}', json.dumps({'since': self.now + 3600})):
            self.flag(text)
            self.assertIsNone(pause.since(), text)
            pause.hold(pre('Bash', 's1', agent_id='a1'), sleep=self.never)
            self.assertFalse(self.refused_for_pause(self.agent_call(sid=f'bad{len(text)}')), text)

    @unittest.skipIf(os.geteuid() == 0, 'root reads any file')
    def test_an_unreadable_flag_holds_nothing(self):
        pause.pause()
        path = pause.flag_path(self.state)
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o600)
        self.assertIsNone(pause.since())
        pause.hold(pre('Bash', 's1', agent_id='a1'), sleep=self.never)

    def test_a_crash_holds_nothing_and_says_so(self):
        with unittest.mock.patch.object(pause, 'held', side_effect=RuntimeError('boom')):   # since() reads it too
            self.assertFalse(self.refused_for_pause(self.agent_call()))
            out = self.prompt('/pause')
        self.assertEqual(out['decision'], 'block')
        self.assertIn('Nothing is held', out['reason'])
        self.assertIsNone(pause.since())
        pause.pause()
        with unittest.mock.patch.object(pause, 'running', side_effect=RuntimeError('boom')):
            out = self.prompt('/unpause')
        self.assertEqual(out['decision'], 'block')
        self.assertIn('Nothing is held', out['reason'])
        self.assertIsNone(pause.since())
        os.makedirs(pause.flag_path(self.state))   # a folder where the flag goes: it cannot be written
        self.assertIn('Nothing is held', self.prompt('/pause')['reason'])
        self.assertIsNone(pause.since())

    def test_the_hook_fails_open_on_bad_input_or_state(self):
        pause.pause()
        not_a_dir = os.path.join(self.state, 'file')
        open(not_a_dir, 'w').close()
        for run in (self.hook('not json'), self.hook(pre('Bash', 's1', agent_id='a1'), state=not_a_dir)):
            self.assertEqual(run.wait(timeout=10), 0)
            self.assertEqual(run.stdout.read(), '')
            run.stdout.close(), run.stderr.close()

    def test_normal_prompts_and_the_prune_are_unchanged_by_a_bad_flag(self):
        before = self.prompt('hello there', sid='p1')
        self.flag('not json')
        self.assertEqual(self.prompt('hello there', sid='p2'), before)
        self.spawn('s1', 'a1', age=2 * 3600)   # past the router's hour
        route.decide({'hook_event_name': 'SubagentStop', 'session_id': 's1', 'agent_id': 'other'})
        self.assertEqual(self.spawns('s1'), [])


    # Review fixes: an agent cannot set or clear the pause, a held chat can be freed from a terminal, /unpause is not racy
    def agent_pre(self, tool, **args):
        return route.decide(pre(tool, 'chat', agent_id='sub1', tool_input=args))

    def refused_for_hold(self, out):
        return ((out or {}).get('hookSpecificOutput', {}).get('permissionDecision') == 'deny'
                and 'pause' in out['hookSpecificOutput']['permissionDecisionReason'])

    def test_a_subagent_cannot_run_pause_or_touch_the_flag(self):
        script = os.path.expanduser('~/.claude/harness/guard/pause.py')
        flag = os.path.expanduser('~/.claude/harness/guard/state/hold.json')
        for command in (f'python3 {script} --pause', f'python3 "{script}" --unpause', f'cd /x && python3 pause.py --pause',
                        f'echo \'{{"since": 1}}\' > {flag}', f'rm -f {flag}', f'python3 -c "import pause; pause.pause()"',
                        f'cat <<EOF > {flag}\n{{}}\nEOF',
                        'cd harness/guard && python3 -m pause --pause', 'python3 -m  pause', 'PYTHONPATH=/x python3 -m pause --pause',
                        'python3 -c "__import__(\'pause\').pause()"', 'python3 -c "import importlib; importlib.import_module(\'pause\')"',
                        'python3 -c "from pause import pause; pause()"', 'echo {} > state/HOLD.JSON',
                        'cp x $STATE/Hold.Json'):
            self.assertTrue(self.refused_for_hold(self.agent_pre('Bash', command=command)), command)
        for tool, key in (('Write', 'file_path'), ('Edit', 'file_path'), ('MultiEdit', 'file_path'),
                          ('NotebookEdit', 'notebook_path')):
            for path in (flag, os.path.join(self.state, 'hold.json'), os.path.join(self.state, '..', 'state', 'hold.json')):
                self.assertTrue(self.refused_for_hold(self.agent_pre(tool, **{key: path})), (tool, path))

    # R8: a slash command piped into claude is typed into the user's hooks like `claude -p "/pause"`
    def test_a_slash_command_piped_into_claude_is_refused_and_ordinary_pipes_are_not(self):
        for command in ('echo /pause | claude -p', "printf '/heavy' | claude -p --model x", 'echo "/unpause" | ~/.local/bin/claude -p',
                        'echo /pause | /opt/bin/claude'):
            self.assertTrue(burst.types_command(command, 'pause|heavy|unpause'), command)
        self.assertTrue(burst.types_heavy("printf '/heavy' | claude -p --model x"))
        self.assertFalse(burst.types_heavy('echo /pause | claude -p'))   # each command is asked for by name
        for command in ('echo hi | claude -p', 'grep /heavy notes.md', 'cat /pause.txt | less', 'echo /pause | tee notes.md',
                        'echo /pause | grep claude', 'claude -p < prompt.txt', 'echo /pause; claude -p'):
            self.assertFalse(burst.types_command(command, 'pause|heavy|unpause'), command)
        for ids in ({}, {'agent_id': 'sub1'}):   # /pause is refused by route.py, /heavy by the burst gate in guard.py
            with unittest.mock.patch.dict(os.environ, {'CLAUDE_MAIN_TOOLS': 'all'}):
                out = route.decide(pre('Bash', 'chat', tool_input={'command': 'echo /pause | claude -p'}, **ids))
                self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny', ids)
                self.assertIsNone(route.decide(pre('Bash', 'chat', tool_input={'command': 'echo hi | claude -p'}, **ids)))
            heavy = burst.gate(dict(hook_event_name='PreToolUse', tool_name='Bash', session_id='s', **ids,
                                    tool_input={'command': "printf '/heavy' | claude -p --model x"}), guard.once)
            self.assertIn('Only the user', heavy['hookSpecificOutput']['permissionDecisionReason'], ids)

    def test_a_subagent_cannot_type_pause_into_the_users_hooks_or_import_it_another_way(self):
        router = os.path.expanduser('~/.claude/harness/guard/route.py')
        for command in ('claude -p "/pause"', "claude -p '/unpause'", 'claude --model haiku -p /pause',
                        f'echo \'{{"hook_event_name": "UserPromptSubmit", "prompt": "/pause"}}\' | python3 {router}',
                        f'echo \'{{"prompt": "/unpause", "hook_event_name": "UserPromptSubmit"}}\' | python3 {router}',
                        'python3 -c "import os, pause; pause.pause()"', 'python3 -c "import sys,pause"',
                        'python3 -c "import runpy; runpy.run_path(\'pause.py\')"', 'python3 PAUSE.PY --unpause',
                        'python3 -c "import runpy; runpy.run_module(\'Pause\')"', 'python3 -M PAUSE'):
            self.assertTrue(self.refused_for_hold(self.agent_pre('Bash', command=command)), command)
        self.assertTrue(self.refused_for_hold(self.agent_pre('Agent', prompt='/pause', description='x')))
        for command in ('claude -p "review docs/specs/pause.md"', 'claude -p "summarise the pause spec"',
                        f'echo \'{{"hook_event_name": "UserPromptSubmit", "prompt": "hello"}}\' | python3 {router}',
                        'python3 -c "import os, sys"', "grep -rn '/pause' docs"):
            self.assertFalse(self.refused_for_hold(self.agent_pre('Bash', command=command)), command)

    # R1, R4, R8: a run that a program started cannot pause or unpause (as burst.typed ignores /heavy there)
    def test_an_unattended_run_cannot_type_pause_or_unpause(self):
        for env in ({'CLAUDE_UNATTENDED': '1'}, {'CLAUDE_UNATTENDED': 'read-only'}, {'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}):
            with unittest.mock.patch.dict(os.environ, env):
                # R8: blocked, so the unpause skill's `!` fallback never runs, and nothing changes
                out = self.prompt('/pause')
                self.assertEqual((out or {}).get('decision'), 'block', env)
                self.assertIn('cannot pause or unpause', out['reason'], env)
                self.assertIsNone(pause.since(), env)
                pause.pause()
                out = self.prompt('/unpause')
                self.assertEqual((out or {}).get('decision'), 'block', env)
                self.assertIn('cannot pause or unpause', out['reason'], env)
                self.assertIsNotNone(pause.since(), env)
                # R8: the unpause skill runs `!` whatever its argument, so any typed command is blocked, in any case
                for typed in ('/unpause now', '/pause please', '/unpause\n\nok', '/UNPAUSE', '/Pause'):
                    out = self.prompt(typed)
                    self.assertEqual((out or {}).get('decision'), 'block', (env, typed))
                    self.assertIn('cannot pause or unpause', out['reason'], (env, typed))
                    self.assertIsNotNone(pause.since(), (env, typed))
                for word in ('/pauses', '/pause-notes', '/unpaused'):   # other words are not the command
                    self.assertNotIn('cannot pause or unpause', str((self.prompt(word) or {}).get('reason')), (env, word))
                pause.unpause()
        with unittest.mock.patch.object(burst, 'unattended', return_value=True):   # a headless run found above the hook
            self.assertEqual(self.prompt('/pause')['decision'], 'block')
            self.assertIsNone(pause.since())
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_UNATTENDED': '', 'CLAUDE_CODE_ENTRYPOINT': 'cli'}):
            self.assertEqual(self.prompt('/pause')['decision'], 'block')   # the user, attended, still can
            self.assertIsNotNone(pause.since())
            self.assertEqual(self.prompt('/unpause')['decision'], 'block')
            self.assertIsNone(pause.since())
            pause.pause()
            self.assertIsNone(self.prompt('/unpause now'))   # attended, unchanged: falls through
            self.assertIsNotNone(pause.since())
            pause.unpause()

    # R8: the refusal covers the main chat's own calls too (quick mode, a headless run), not only an agent_id's
    def test_the_main_chat_cannot_set_or_clear_the_flag_either(self):
        flag = os.path.join(self.state, 'hold.json')
        script = os.path.expanduser('~/.claude/harness/guard/pause.py')
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_MAIN_TOOLS': 'all'}):
            for tool, args in (('Bash', {'command': f'python3 {script} --unpause'}), ('Bash', {'command': 'claude -p "/pause"'}),
                               ('Bash', {'command': f'echo {{}} > {flag}'}), ('Write', {'file_path': flag, 'content': '{}'}),
                               ('Edit', {'file_path': flag, 'old_string': 'a', 'new_string': 'b'})):
                out = route.decide(pre(tool, 'chat', tool_input=args))
                self.assertTrue(self.refused_for_hold(out), (tool, args))
            for tool, args in (('Bash', {'command': 'python3 harness/guard/tests.py Pause'}),
                               ('Write', {'file_path': os.path.join(self.state, 'other.json'), 'content': '{}'})):
                self.assertIsNone(route.decide(pre(tool, 'chat', tool_input=args)), (tool, args))

    def test_the_harnesss_own_flag_writes_do_not_pass_through_the_refusal(self):
        pause.pause(now=self.now)   # the typed command, in the router's process
        self.assertIsNotNone(pause.since())
        pause.unpause(now=self.now)
        pause.hold_for_usage(self.now + 3600, now=self.now)   # the usage hold at 95%, in the guard's process
        self.assertIsNotNone(pause.since())
        with unittest.mock.patch.object(pause, 'forges', side_effect=AssertionError('asked')):   # no tool call, so never asked
            self.assertEqual(self.prompt('/unpause')['decision'], 'block')
        self.assertIsNone(pause.since())

    def test_a_quoted_heredoc_that_only_writes_a_markdown_file_may_name_the_commands(self):
        body = 'Type /unpause to go on. The UserPromptSubmit hook reads /pause.\nSee hold.json and `claude "/pause"`.'
        for command in (f"cat > docs/pause.md <<'EOF'\n{body}\nEOF", f"cat >> notes.md <<'EOF'\n{body}\nEOF\n",
                        f'cat > "/w/a b/pause.md" <<"MD"\n{body}\nMD', f"cd '/w/a b' && cat >docs/x.md << 'EOF'\n{body}\nEOF"):
            self.assertIsNone(self.agent_pre('Bash', command=command), command)
        flag = pause.flag_path(self.state)
        for command in (f"cat > a.md <<'EOF'\n{body}\nEOF\npython3 pause.py --unpause",
                        f"cat > a.md <<'EOF'\nx\nEOF\nclaude -p /unpause\nEOF",
                        f'cat > a.md <<EOF\n$(claude -p "/unpause")\nEOF',
                        f"cat > a.md <<'EOF' | claude -p\n /unpause\nEOF",
                        f"cat <<'EOF' | claude -p > a.md\n /unpause\nEOF",
                        "claude -p <<'EOF'\n /unpause\nEOF", "bash <<'EOF'\npython3 pause.py --unpause\nEOF",
                        "cat > a.sh <<'EOF'\npython3 pause.py --unpause\nEOF",
                        "cat > >(claude -p).md <<'EOF'\n /unpause\nEOF", f"cat > {flag} <<'EOF'\n{{}}\nEOF",
                        "cat > a.md <<'EOF'; claude -p /unpause\nx\nEOF", "cat > a.md <<'EOF'\nclaude -p /unpause\n"):
            self.assertTrue(self.refused_for_hold(self.agent_pre('Bash', command=command)), command)

    def test_reading_and_searching_the_pause_code_is_not_pausing(self):
        code, flag = 'harness/guard/pause.py', 'harness/guard/state/hold.json'
        for command in (f"grep -rn 'hold.json' harness/guard/*.py", 'cd harness/guard && grep -n hold.json *.py',
                        f'grep -n "from pause import" harness/guard/*.py',
                        f"sed -n '/def forges/,/return False/p' {code} | grep hold.json",
                        f"sed -n '/^def /p;$p' {code} | grep -- --unpause",
                        f'cat {flag} 2>/dev/null || echo none', f'ls -la {flag}; echo "---"; grep -n hold.json {code}',
                        f'echo "== flag"; cat {flag}', f'git blame {code} | grep hold.json', f'git ls-files | grep hold.json',
                        f'grep -n hold.json {code} | sort -t: -k2,2 | uniq -c', f'grep -n hold.json {code} | cut -c1-200 | tr a b',
                        f'nl -ba {code} | grep hold.json', 'find . -name hold.json -type f -not -path "*/x/*"',
                        f'stat {flag}', f'jq . {flag}', f'grep -n "\\$STATE/hold.json" {code}', f'cat {flag} >/dev/null && true',
                        f'cat {flag} > /dev/null'):
            self.assertFalse(self.refused_for_hold(self.agent_pre('Bash', command=command)), command)
        for tool, args in (('Read', {'file_path': flag}), ('Grep', {'pattern': '/pause', 'path': code}),
                           ('LSP', {'filePath': flag, 'operation': 'hover'})):
            self.assertFalse(self.refused_for_hold(self.agent_pre(tool, **args)), tool)

    def test_a_read_joined_to_something_that_acts_is_still_refused(self):
        code, flag = 'harness/guard/pause.py', 'harness/guard/state/hold.json'
        router = 'harness/guard/route.py'
        for command in (f'cat {code} && python3 {code} --unpause', f'grep -n x {code}; claude -p "/pause"',
                        f'cat {code}\npython3 {code} --unpause', f'echo /pause | claude -p', 'python3 PAUSE.PY --UNPAUSE',
                        f'grep UserPromptSubmit events.json | grep /pause | python3 {router}',
                        f"echo 'python3 {code} --unpause' | bash", f'grep -- --unpause {code} | sh',
                        f'grep -l hold.json harness/guard/* | xargs rm', f'echo $(python3 {code} --unpause)',
                        f'echo "`python3 {code} --unpause`"', f'echo "\\\\$(python3 {code} --unpause)"',
                        f'cat <(python3 {code} --unpause)', f'(cat {flag}; rm {flag})', f'echo {{}} > {flag}',
                        f'echo {{}} >> {flag}', f'echo {{}} >| {flag}', f'echo {{}} >/dev/null > {flag}', f'cat x >/dev/nullx {flag}',
                        f'cat x >/dev/null/../../{flag}', f'cat {code} | tee {flag}', f'sort -o {flag} x', f'sort -ro {flag} x',
                        f'sort --output={flag} x', f'sort --compress-program=sh {flag}', f'uniq x {flag}',
                        f'find . -name hold.json -delete', f'find . -name hold.json -exec rm {{}} +',
                        f'find . -fprint {flag}', f'find * -name hold.json', f'sort * | grep hold.json',
                        f"sed -n '/x/,/y/w {flag}' {code}", f"sed -n '/x/p;e python3 {code} --unpause' {code}",
                        f"sed -n 1p -i '' {flag}",
                        f'sed -n "/a\\\\\\\\/p;/w hold.json.d/p" {code}', f"awk '{{print}}' x > {flag}", f'git blame --output={flag} {code}',
                        f'git -c core.pager=sh log -- {flag}', f'jq . x > {flag}', f'printf -v PATH x; grep hold.json x',
                        f'for f in {code}; do python3 $f --unpause; done', f'cp x harness/guard/state/HOLD.JSON',
                        f'PATH=. cat {flag}', f'cat {flag} & claude -p "/unpause"'):
            self.assertTrue(self.refused_for_hold(self.agent_pre('Bash', command=command)), command)
        for tool in ('LSPx', 'mcp__files__write_file'):
            self.assertTrue(self.refused_for_hold(self.agent_pre(tool, path=flag)), tool)

    def test_a_lone_dash_does_not_let_uniq_write_the_flag(self):
        for command in ('cd state && echo x | uniq - -d/../hold.json', 'echo x | uniq -- - -d/../hold.json',
                        'uniq -c -- -d/../hold.json', "uniq '-' -d/../hold.json"):
            self.assertTrue(self.refused_for_hold(self.agent_pre('Bash', command=command)), command)
        command = 'grep -n hold.json harness/guard/pause.py | sort | uniq -c'
        self.assertFalse(self.refused_for_hold(self.agent_pre('Bash', command=command)), command)

    def test_a_glob_in_a_sed_script_or_before_the_git_subcommand_is_refused(self):
        for command in ("sed -n 1,/*'\\'/*hold.json*/p x", 'sed -n /hold.json?/p x', 'git -C r* show hold.json',
                        'git --no-pager -C r? log -- hold.json', 'git -C . sho? hold.json'):
            self.assertTrue(self.refused_for_hold(self.agent_pre('Bash', command=command)), command)
        for command in ('grep -rn hold.json harness/guard/*.py', "sed -n '/hold.json*/p' harness/guard/*.py",
                        'git -C . log -- harness/guard/hold.json*'):
            self.assertFalse(self.refused_for_hold(self.agent_pre('Bash', command=command)), command)

    def test_the_flag_is_the_same_file_in_any_letter_case_and_under_any_path_key(self):
        upper = os.path.join(self.state, 'HOLD.JSON')
        for args in ({'file_path': upper}, {'file_path': os.path.join(self.state.upper(), 'Hold.Json')},
                     {'target_path': pause.flag_path(self.state)}, {'filePath': upper}, {'new_path': upper},
                     {'path': upper}, {'notebook_path': upper}):
            self.assertTrue(self.refused_for_hold(self.agent_pre('Write', **args)), args)
        for args in ({'file_path': os.path.join(self.state, 'other.json')}, {'content': upper}, {'target_path': 5},
                     {'file_path': os.path.join(self.state, 'hold.json.bak')}):
            self.assertIsNone(self.agent_pre('Write', **args), args)

    def test_the_refusal_leaves_the_user_paths_and_ordinary_work_alone(self):
        self.assertIsNone(self.agent_pre('Bash', command='git add harness/guard/pause.py && git status'))   # develop pause.py
        self.assertIsNone(self.agent_pre('Bash', command='python3 harness/guard/tests.py Pause'))
        self.assertIsNone(self.agent_pre('Edit', file_path=os.path.join(HERE, 'pause.py'), old_string='a', new_string='b'))
        self.assertIsNone(self.agent_pre('Read', file_path=os.path.join(self.state, 'hold.json')))
        self.assertIsNone(self.agent_pre('Write', file_path=os.path.join(self.state, 'other.json'), content='{}'))
        # typed commands are prompts, not tool calls: never refused
        self.assertEqual(self.prompt('/pause')['decision'], 'block')
        self.assertIsNotNone(pause.since())
        self.assertEqual(self.prompt('/unpause')['decision'], 'block')
        self.assertIsNone(pause.since())

    def test_the_hook_in_pause_py_still_holds_and_the_script_still_runs_from_a_terminal(self):
        pause.pause(now=self.now - 120)
        env = dict(os.environ, CLAUDE_GUARD_STATE=self.state)
        done = subprocess.run([sys.executable, os.path.join(HERE, 'pause.py'), '--unpause'], env=env, cwd=TMP,
                              capture_output=True, text=True, timeout=20)   # a human's shell has no hook in front of it
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        self.assertTrue(done.stdout.startswith('Resumed 0 agents in 0 chats (paused 2 min)'), done.stdout)
        self.assertIsNone(pause.since())

    def test_unpause_moves_the_spawn_times_before_it_clears_the_flag(self):
        self.spawn('s1', 'a1', age=3 * 3600)
        pause.pause(now=self.now - 3 * 3600 + 600)
        seen = []
        real = pause.shift

        def shift(*a, **kw):
            seen.append(pause.since() is not None)   # a SubagentStart in this gap must still see the pause
            return real(*a, **kw)
        with unittest.mock.patch.object(pause, 'shift', shift):
            pause.unpause(now=self.now)
        self.assertEqual(seen, [True])
        self.assertIsNone(pause.since())
        self.assertAlmostEqual(self.spawns('s1')[0]['t'], self.now - 600, delta=1)

    def test_unpause_clears_the_flag_even_if_moving_the_times_crashes(self):
        pause.pause(now=self.now - 600)
        with unittest.mock.patch.object(pause, 'shift', side_effect=RuntimeError('boom')):
            with self.assertRaises(RuntimeError):
                pause.unpause(now=self.now)
        self.assertIsNone(pause.since())
        self.assertFalse(os.path.exists(pause.flag_path(self.state)))
