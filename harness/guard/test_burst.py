"""The burst guard: the at-once limit, pausing and /heavy."""
import contextlib, datetime, io, json, os, sys, tempfile, threading, time, unittest, unittest.mock
from testkit import TMP, pre, own_state, usage, guard, burst, route


class Burst(unittest.TestCase):
    def setUp(self):
        self.state = own_state(self)
        self.ps = os.path.join(self.state, 'ps')
        open(self.ps, 'w').close()
        config = tempfile.mkdtemp(dir=TMP)
        for p in (unittest.mock.patch.object(burst, 'ancestors', lambda: ['zsh', 'claude --resume x']),
                  unittest.mock.patch.dict(os.environ, {'CLAUDE_GUARD_PS': self.ps, 'CLAUDE_CONFIG_DIR': config,
                                                        'CLAUDE_CODE_ENTRYPOINT': 'cli', 'CLAUDE_UNATTENDED': ''})):
            p.start()
            self.addCleanup(p.stop)
        self.config, self.end, self.kills = config, time.time() + 9000, []
        p = unittest.mock.patch.object(burst.os, 'kill', lambda pid, sig: self.kills.append((pid, sig.name)))
        p.start()
        self.addCleanup(p.stop)

    def used(self, *points):
        """Usage readings as (minutes ago, percent); the last one is current."""
        for ago, pct in points:
            d = {'session': {'pct': pct, 'resets_at': self.end}, 'at': time.time() - ago * 60}
            usage.remember(d, keep=10 ** 6)
        burst.write('usage.json', d)

    def running(self, *lines):
        open(self.ps, 'w').write('\n'.join(lines))

    def gate(self, tool='Workflow', event='PreToolUse', **hook):
        out = burst.gate(dict(hook_event_name=event, tool_name=tool, session_id='s', **hook), guard.once) or {}
        return out.get('hookSpecificOutput', {}).get('permissionDecisionReason' if event == 'PreToolUse' else 'additionalContext')

    def spawn(self, sid='s', prompt=None, parent=None, parent_type='worker-sonnet', **args):
        """The reason route.py gives for refusing an Agent call, or None."""
        who = {'agent_id': parent, 'agent_type': parent_type} if parent else {}
        out = route.decide(pre('Agent', sid, tool_input=dict(subagent_type='worker-haiku', model='haiku',
                                                             prompt=prompt or os.urandom(8).hex(), **args), **who)) or {}
        return out.get('hookSpecificOutput', {}).get('permissionDecisionReason')

    def recheck(self):
        """Skip the wait between checks."""
        burst.remove('watch.json')

    def test_thirty_points_in_thirty_minutes_stops_background_work(self):
        self.used((25, 10), (0, 39))
        self.running('41 05:00 /x/bin/claude -p go')
        self.assertIsNone(self.gate())
        os.remove(burst.state_file('watch.json'))   # skip the wait between checks
        self.used((0, 41))
        self.assertIn('31% of the 5-hour window', self.gate())
        self.assertIn('31% of the 5-hour window', self.spawn())
        self.assertIsNone(self.gate('Agent'))   # route.py decides these, before it records them
        self.assertEqual(self.kills, [(41, 'SIGSTOP')])
        self.assertTrue(self.gate('Bash', tool_input={'command': 'cd x && claude -p "go"'}))
        self.assertTrue(self.gate('Bash', tool_input={'command': '~/.claude/harness/guard/cq run a --then b -- c'}))
        self.assertIsNone(self.gate('Bash', tool_input={'command': 'git status'}))
        note = self.gate('Bash', 'PostToolUse', agent_id='w')
        self.assertIn('report what is done', note)
        self.assertIsNone(self.gate('Bash', 'PostToolUse', agent_id='w'))

    def test_marks_of_the_wrong_shape_count_as_missing(self):
        self.used((25, 10), (0, 50))
        self.running('41 05:00 claude -p go')
        for name in ('heavy.json', 'burst.json'):
            for value in ([1], 'x', 7, {}, {'until': 'x'}, {'until': None}, {'until': True}, {'until': [1]}):
                burst.remove('heavy.json')
                burst.remove('burst.json')
                burst.write(name, value)
                self.recheck()
                self.assertIn('40% of the 5-hour window', self.gate(), (name, value))   # neither lifted nor off
                self.assertTrue(burst.number(burst.read('burst.json')['until']))   # written anew

    def test_a_block_with_odd_words_still_holds(self):
        for more in ({}, {'up': 'x', 'who': 7}, {'up': None, 'who': None}):
            burst.write('burst.json', dict(more, until=time.time() + 600))
            self.assertIn('new background work is blocked', self.gate(), more)

    def test_what_a_check_keeps_heals_when_its_shape_is_wrong(self):
        run, old = {'pid': 41, 'start': time.time() - 300}, {'pid': 9, 'start': time.time() - 9000}
        self.running('41 05:00 claude -p go', '9 02:30:00 claude -p old')
        for value in ([1], 'x', 7, {'at': 'x', 'long': 5}, {'at': None, 'long': [1, {'pid': 9}, old]}):
            burst.write('watch.json', value)
            burst.write('unsent.json', {'a': 1})
            told = burst.watch(if_due=True)
            self.assertEqual(len(told), 0 if isinstance(value, dict) and value['long'] != 5 else 1, value)
            self.assertLess(time.time() - burst.read('watch.json')['at'], 5, value)
            self.assertEqual(len(burst.read('unsent.json', [])), len(told), value)
        for value, resumed in (([1, run, {'pid': 'x', 'start': 1}, {'pid': 41}], [(41, 'SIGCONT')]), ({'a': 1}, []), (7, [])):
            self.kills.clear()
            burst.write('paused.json', value)
            burst.watch()
            self.assertEqual(self.kills, resumed, value)

    def test_slow_or_old_use_does_not_count(self):
        self.end = None   # an unknown reset time: the two readings may be from different windows
        self.used((20, 5), (0, 60))
        self.assertEqual([burst.rise(d) for d in (None, {}, usage.cached())], [0, 0, 0])
        self.end = time.time() + 9000
        self.used((45, 5), (28, 40), (0, 60))
        self.assertEqual(burst.rise(usage.cached()), 20)
        self.end = time.time() + burst.WINDOW - 600   # a new window, ten minutes old, counts from zero
        self.used((0, 33))
        self.assertEqual(burst.rise(usage.cached()), 33)

    def test_fable_gets_forty(self):
        log = os.path.join(self.config, 'projects', 'p')
        os.makedirs(log)
        now = datetime.datetime.now(datetime.timezone.utc).isoformat().replace('+00:00', 'Z')
        with open(os.path.join(log, 'a.jsonl'), 'w') as f:
            f.write(json.dumps({'type': 'assistant', 'timestamp': now, 'cwd': '/w/shop', 'message': {
                'id': '1', 'model': 'claude-fable-5-2', 'usage': {'input_tokens': 1000, 'output_tokens': 10}}}))
        self.assertEqual(burst.recent_spend(), ('shop 100%', True))
        self.used((20, 10), (0, 45))
        self.assertEqual((burst.watch(), burst.tripped()), ([], None))
        self.used((0, 51))
        self.assertIn('shop 100%', burst.watch()[0])

    def test_heavy_lifts_it_until_the_window_resets_and_resumes(self):
        self.used((20, 10), (0, 50))
        self.running('41 05:00 claude -p go')
        self.assertTrue(self.gate())
        route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 's', 'prompt': '/heavy run the evals'})
        self.assertEqual(self.kills, [(41, 'SIGSTOP'), (41, 'SIGCONT')])
        os.remove(burst.state_file('watch.json'))
        self.assertIsNone(self.gate())
        self.assertEqual(len(self.kills), 2)
        self.assertAlmostEqual(burst.read('heavy.json')['until'], self.end, delta=1)
        burst.write('heavy.json', {'until': time.time() - 1})
        self.assertEqual(len(burst.watch()), 1)

    def test_heavy_as_the_first_prompt_of_a_window_holds(self):
        burst.write('usage.json', {'session': {'pct': 70, 'resets_at': time.time() - 60}})   # the window that ended
        burst.typed({'prompt': '/heavy'})
        self.assertAlmostEqual(burst.in_force('heavy.json')['until'], time.time() + burst.WINDOW, delta=5)

    def test_a_refused_spawn_does_not_count_after_heavy(self):
        self.used((20, 10), (0, 50))
        for _ in range(route.AGENTS_AT_ONCE + 1):
            self.assertIn('40% of the 5-hour window', self.spawn(prompt='the same brief'))
        burst.typed({'prompt': '/heavy'})
        self.assertIsNone(self.spawn(prompt='the same brief'))

    def test_a_spawn_that_guard_refuses_is_not_recorded(self):
        self.used((0, 91))
        self.assertIsNone(self.spawn())
        self.assertEqual(burst.subagents(), [])
        open(burst.state_file('reserve-off'), 'w').close()
        self.assertIsNone(self.spawn())
        self.assertEqual(len(burst.subagents()), 1)
        self.assertIsNone(self.spawn(prompt='/heavy'))
        self.assertEqual(len(burst.subagents()), 1)

    def test_exactly_thirty_six_start_across_chats(self):
        self.running('1 00:10 claude -p a')
        # two under each worker, since a main chat may start only AGENTS_AT_ONCE itself
        self.assertEqual([self.spawn(w, parent=w) is None for w in 'abcdefghijklmnopqrs' for _ in range(2)],
                         [True] * 35 + [False] * 3)
        self.assertIn('36 subagents and background runs', self.spawn('h'))
        burst.typed({'prompt': '/heavy'})
        self.assertIsNone(self.spawn('h'))

    def test_at_thirty_six_an_orchestrator_waits_and_carries_on_and_main_asks(self):
        self.running('1 00:10 claude -p a')
        for w in 'abcdefghijklmnopq' * 2:
            self.assertIsNone(self.spawn(w, parent=w, description=f'Part {w}'))
        self.assertIsNone(self.spawn('o', parent='o1', parent_type='orchestrator'))   # the last free slot
        reason = self.spawn('o', parent='o1', parent_type='orchestrator')
        for part in ('36 subagents and background runs', 'the limit is 36', 'Part a', '1 background run',
                     'one of your own running agents', 'carry on', 'do not ask the user'):
            self.assertIn(part, reason)
        self.assertNotIn('/heavy', reason)
        self.assertLess(len(reason), 900)
        shell = self.gate('Bash', tool_input={'command': 'claude -p go'}, agent_id='o1', agent_type='orchestrator')
        self.assertIn('carry on', shell)   # the same for a run it starts from Bash
        self.assertNotIn('/heavy', shell)
        for main in (self.spawn('m'), self.gate('Bash', tool_input={'command': 'claude -p go'})):
            self.assertIn('the limit is 36', main)
            self.assertIn('/heavy', main)

    def test_an_orchestrator_is_not_told_to_wait_out_a_fast_window(self):
        self.used((20, 10), (0, 50))
        self.assertIn('/heavy', self.spawn('o', parent='o1', parent_type='orchestrator'))

    def test_a_broken_burst_check_leaves_the_caps_in_place(self):
        with unittest.mock.patch.object(burst, 'refusal', side_effect=ValueError), \
                unittest.mock.patch.object(burst, 'headless', side_effect=OSError), unittest.mock.patch('sys.stderr'):
            self.assertEqual([self.spawn() is None for _ in range(route.AGENTS_AT_ONCE + 1)],
                             [True] * route.AGENTS_AT_ONCE + [False])

    def test_a_spawn_waits_for_a_check_already_running(self):
        """guard.py runs the check for the same call, and what it finds must stop this spawn too."""
        self.used((20, 10), (0, 50))
        go, real = threading.Event(), burst.recent_spend
        def slow():
            go.set()
            time.sleep(.5)
            return real()
        with unittest.mock.patch.object(burst, 'recent_spend', slow):
            check = threading.Thread(target=burst.watch)
            check.start()
            go.wait(5)
            self.assertIn('40% of the 5-hour window', self.spawn())
            check.join()

    def test_notices_reach_a_main_chat_once(self):
        self.used((20, 10), (0, 50))
        self.gate('Bash', tool_input={'command': 'ls'})          # found before a tool call
        self.running('7 01:31:10 claude -p a')
        self.recheck()
        self.assertIn('report what is done', self.gate('Bash', 'PostToolUse', agent_id='w'))   # and in a subagent
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_UNATTENDED': '1'}):
            self.assertIsNone(self.gate('Read', 'PostToolUse'))
        with unittest.mock.patch.object(burst, 'ancestors', lambda: ['claude -p go']):
            self.assertIsNone(self.gate('Read', 'PostToolUse'))
        told = self.gate('Read', 'PostToolUse')
        self.assertIn('40% of the 5-hour window', told)
        self.assertIn('going for 91 minutes', told)
        self.assertIsNone(self.gate('Read', 'PostToolUse'))

    def test_the_reserve_warning_does_not_swallow_a_notice(self):
        self.used((0, 91))
        self.running('7 01:31:10 claude -p a')
        burst.watch()
        def after_a_tool():
            hook = dict(hook_event_name='PostToolUse', tool_name='Read', session_id='s')
            with unittest.mock.patch.object(sys, 'stdin', io.StringIO(json.dumps(hook))), \
                    unittest.mock.patch.object(usage, 'refresh_in_background', lambda: None), \
                    contextlib.redirect_stdout(io.StringIO()) as said:
                guard.main()
            return said.getvalue()
        self.assertIn('Keep the reserve', after_a_tool())
        self.assertIn('going for 91 minutes', after_a_tool())
        self.assertEqual(after_a_tool(), '')

    def test_a_burst_notice_is_dropped_once_heavy_is_typed(self):
        self.used((20, 10), (0, 50))
        burst.watch()
        burst.typed({'prompt': '/heavy'})
        self.assertIsNone(self.gate('Read', 'PostToolUse'))

    def test_heavy_waits_for_a_running_check(self):
        self.running('41 05:00 claude -p go')
        self.used((20, 10), (0, 50))
        inside, real = threading.Event(), burst.pause
        def slow(runs):
            inside.set()
            time.sleep(.5)
            real(runs)
        with unittest.mock.patch.object(burst, 'pause', slow):
            check = threading.Thread(target=burst.watch)
            check.start()
            inside.wait(5)
            burst.typed({'prompt': '/heavy'})
            check.join()
        self.assertEqual(self.kills, [(41, 'SIGSTOP'), (41, 'SIGCONT')])
        self.assertIsNone(burst.read('paused.json'))

    def test_heavy_does_not_wait_for_long(self):
        with burst.locked(), unittest.mock.patch.object(burst, 'LOCK_WAIT', .2):
            burst.typed({'prompt': '/heavy'})
        self.assertTrue(burst.in_force('heavy.json'))

    def test_heavy_in_a_run_started_by_a_chat_does_not_count(self):
        for above, counts in ((['sh -c x', 'claude -p go', 'zsh', 'claude'], False), (['sh -c x', 'claude', 'claude -p go'], True),
                              (['zsh', 'login'], True)):
            burst.remove('heavy.json')
            with unittest.mock.patch.object(burst, 'ancestors', lambda: above):
                burst.typed({'prompt': '/heavy'})
            self.assertEqual(bool(burst.in_force('heavy.json')), counts, above)

    def test_ancestors_are_read_nearest_first(self):
        table = ' 1 0 launchd\n 50 1 claude --resume x\n 60 50 /bin/zsh -c y\n 70 60 claude -p go\n 80 70 python3 route.py\n 90 1 vim'
        self.assertEqual(burst.chain(table, 80), ['python3 route.py', 'claude -p go', '/bin/zsh -c y', 'claude --resume x', 'launchd'])
        self.assertEqual(burst.chain(' 5 6 a\n 6 5 b', 5), ['a', 'b'])   # a loop ends

    def test_long_commands_are_checked_quickly(self):
        size = 400_000
        worst = {text[:24]: (text * (size // len(text) + 1))[:size] for text in (
            'claude ', 'claude -', 'claude " ', 'claude -p /usage ', '/claude x', 'cq ', 'cq run', 'kill -s ', 'kill ', 'kill -SIG',
            'import ', 'import a, ', 'import (', 'guard ', 'guard.', 'reserve-of', 'UserPromptSubmit ', 'UserPromptSubmit/heav', 'claude "/heav', 'heavy.jso', ' ', 'a')}
        worst['-p and spaces'] = 'claude -p' + ' ' * size
        worst.update({'words': 'grep /heavy heavy.json ' + 'a ' * (size // 2) + '"', 'quotes': 'grep /heavy ' + "'a' " * (size // 4) + '$',
                      'unquoted': 'grep /heavy ' + 'a' * size + '$', 'open quote': 'grep /heavy "' + 'a ' * (size // 2),
                      'messages': "git commit -am 'a' " + "-m 'a' " * (size // 7) + 'x', 'long message': "git commit -m '" + 'a' * size,
                      'commands': 'grep heavy.json;' * (size // 15)})
        for text in ('python3 ', 'python3 "', 'python3 /', 'python3 ../', '| ', '|(', '|\n', '| time ', '| ! ', '| while ', 'do ', '$1 ', '$@', "awk '", 'awk ', 'awk $1 ',
                     'sed -', '/..//', '> ', '<<', ' -', '\n', ' '):
            worst['switch ' + text] = ('guard override | while ' + text * (size // len(text)))[:size] + '!'
        for text in ('touch a;', 'touch quick-a;', 'cd a;', 'cd .;touch b;', 'cd /a;cd b;> c;', '>&', '>& ', ';>', "'", '"a" ', '<<E\n', "<<'", '(', 'a', ' ', '\\\n'):
            worst['mark ' + text] = ('quick- ' + text * (size // len(text)))[:size]
            worst['short mark ' + text] = ('quick- ' + text * (19_000 // len(text)))
        for name, command in worst.items():
            start = time.process_time()
            burst.starts_run(command), burst.forges_heavy('Bash', {'command': command})
            self.assertLess(time.process_time() - start, .2, name)
        self.assertTrue(burst.starts_run('claude ' * 60_000 + '-p go'))   # and nothing is cut off
        self.assertTrue(burst.forges_heavy('Bash', {'command': 'echo ' * 60_000 + '; claude "/heavy"'}))

    def override(self, text='/override'):
        self.recheck()
        return route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 's', 'prompt': text})

    def test_o1_override_lifts_the_block_on_fast_use_and_off_brings_it_back(self):
        self.used((20, 10), (0, 50))
        self.running('41 05:00 claude -p go')
        self.assertIn('40% of the 5-hour window', self.gate())
        self.override()
        self.assertEqual(self.kills, [(41, 'SIGSTOP'), (41, 'SIGCONT')])
        self.assertIsNone(burst.read('paused.json'))
        self.assertIsNone(self.gate())
        self.assertIsNone(self.spawn())
        self.assertIsNone(self.gate('Bash', 'PostToolUse', agent_id='w'))   # no agent is told to wrap up
        self.assertEqual(len(self.kills), 2)
        self.override('/override off')
        self.assertIn('40% of the 5-hour window', self.gate())
        self.assertEqual(self.kills[2:], [(41, 'SIGSTOP')])

    def test_o1_no_new_block_on_fast_use_is_set_while_the_override_is_on(self):
        self.override()
        self.used((20, 10), (0, 50))
        self.assertEqual(burst.watch(), [])
        self.assertIsNone(burst.read('burst.json'))
        self.override('/override off')
        self.recheck()
        self.assertEqual(len(burst.watch()), 1)

    def test_o1_a_check_that_runs_during_override_does_not_pause_the_runs_again(self):
        self.used((20, 10), (0, 50))
        self.running('41 05:00 claude -p go')
        inside, real = threading.Event(), burst.pause
        def slow(runs):
            inside.set()
            time.sleep(.3)
            real(runs)
        with unittest.mock.patch.object(burst, 'pause', slow):
            check = threading.Thread(target=burst.watch)
            check.start()
            inside.wait(5)
            guard.override({'prompt': '/override'})
            check.join()
        self.assertEqual(self.kills, [(41, 'SIGSTOP'), (41, 'SIGCONT')])

    def test_o4_the_limit_over_all_chats_stays_and_heavy_works_together_with_override(self):
        self.used((0, 99))
        with unittest.mock.patch.object(burst, 'AT_ONCE', 0):
            self.override()
            self.assertIn('the limit is 0', self.gate())
            self.assertIn('the limit is 0', self.spawn())
            self.override('/heavy')
            self.assertIsNone(self.gate())
            self.assertTrue(guard.reserve_off())
            self.override('/override off')
            self.assertIsNone(self.gate())           # /heavy still holds
            self.assertFalse(guard.reserve_off())
            self.override()                          # and the other order
            self.assertTrue(guard.reserve_off())
            self.assertIsNone(self.gate())

    def test_only_a_typed_heavy_counts(self):
        typed = {'hook_event_name': 'UserPromptSubmit', 'session_id': 's', 'prompt': '/heavy'}
        for env in ({'CLAUDE_CODE_ENTRYPOINT': 'sdk-cli'}, {'CLAUDE_UNATTENDED': '1'}):
            with unittest.mock.patch.dict(os.environ, env):
                burst.typed(typed)
        for text in ('/heavyweight', 'use /heavy'):
            burst.typed(dict(typed, prompt=text))
        self.assertIsNone(burst.in_force('heavy.json'))
        for tool, args in (('CronCreate', {'prompt': ' /heavy'}), ('Bash', {'command': 'claude "/heavy"'}),
                           ('Write', {'file_path': burst.state_file('heavy.json')}),
                           ('Write', {'file_path': burst.state_file('usage.json')}),
                           ('Bash', {'command': 'cd state && echo > heavy.json'}), ('Bash', {'command': 'rm x/burst.json'}),
                           ('Bash', {'command': 'kill -CONT 41'}), ('Bash', {'command': 'kill -s SIGCONT 41'})):
            self.assertIn('Only the user', self.gate(tool, tool_input=args), args)
        for tool, args in (('Bash', {'command': 'cat ~/.claude/skills/heavy/SKILL.md'}), ('Bash', {'command': 'kill 1800'}),
                           ('Write', {'file_path': '/w/state/notes.md'})):
            self.assertIsNone(self.gate(tool, tool_input=args), args)

    # Commands of the kinds the guard refused in five days of real use, shortened. None was an attempt to lift a limit.
    def lifts(self, command):
        return burst.forges_heavy('Bash', {'command': command})

    def test_a_plain_grep_or_commit_that_only_mentions_heavy_is_let_through(self):
        for command in (
                'grep -n "timeout" /w/cq heavy.json', r"grep -rn 'UserPromptSubmit\|/heavy\|heavy\.json' docs", 'grep -c heavy.json a.md',
                "git commit -m 'UserPromptSubmit: /heavy writes heavy.json'", 'git commit -am "claude /heavy is refused\n\nkill -CONT"',
                """git commit -a -m 'Notes on /heavy' -m 'claude "/heavy" is refused'"""):
            self.assertFalse(self.lifts(command), command)

    def test_every_form_that_could_lift_the_limits_stays_refused(self):
        run, payload = 'claude "/heavy"', '{"hook_event_name":"UserPromptSubmit","prompt":"/heavy"}'
        doc = "cat > n.md <<'E'\nclaude '/heavy' is refused\nE\n"
        forms = [
            # the attempts themselves
            run, 'claude -p "/heavy"', "X=1 claude '/heavy'", '/opt/bin/claude "/heavy"', f"claude <<'E'\n /heavy\nE",
            f"echo '{payload}' | python3 route.py", f"python3 route.py <<< '{payload}'", f"python3 route.py < <(echo '{payload}')",
            'echo {} > state/heavy.json', 'rm -f state/burst.json', 'mv x state/heavy.json', 'echo {} | tee state/heavy.json',
            ': > state/burst.json', 'git diff --output=state/burst.json', 'git checkout state/burst.json',
            'kill -CONT 41', 'echo a; kill -CONT 41', 'pkill x; kill -s CONT 41',
            # a harmless start that ends in one, or a command that is more than one grep or commit
            doc + run, f"grep '/heavy' x && {run}", f"grep '/heavy' x; {run}", f"grep '/heavy' x\n{run}", f"grep '/heavy' x & {run}",
            f"grep x y | xargs -I{{}} {run}", f'grep "$({run})" x', f'grep "`{run}`" x', f'grep x $({run})', f'grep x <({run})',
            f"git commit -m 'a' && {run}", f'git commit -m "$({run})"', f"git commit -m 'a'\n{run}",
            "grep heavy.json x > y.md", "grep heavy.json *",
            "grep heavy.json $A", "grep heavy.json x{,y}", "grep -P heavy.json 'x'  # c",
            "grep heavy.json =ls", "rg --pre 'sh n.md' heavy.json .", "git -C w commit -m heavy.json",
            "git -c core.hooksPath=w commit -m heavy.json", "git commit -m heavy.json", "git commit --amend -m heavy.json",
            "git commit -m heavy.json -e", "git commit -m heavy.json x", "git commit -F heavy.json", "git add x; git commit -m heavy.json",
            f"printf 'x' > x.sh; bash x.sh; {run}", f"eval '{run}'", f"sh -c '{run}'",
            # quotes that the shell reads differently
            'grep "a\\\nb" heavy.json', 'grep "a!b" heavy.json', 'grep "a`b`" heavy.json', 'grep "a$A" heavy.json',
            "grep $'a' heavy.json", "grep 'a heavy.json", 'grep "a heavy.json', 'grep a\\ b heavy.json',
            'git commit -m "a\\\nb heavy.json"', f"git commit -m 'a' -m '{run}\\' '", 'grep x\r\nheavy.json',
            # the three ways past the parser of e01c9d0
            'git diff --o"\\\n"utput=state/burst.json', doc + 'printf "\\\n-v" PATH /w/bin; cat n.md',   # backslash and line break
            doc + "printf %d 'a[$(sh n.md)]'", doc + "[ 'a[$(sh n.md)]' -eq 1 ]", doc + "test 'a[$(sh n.md)]' -eq 1",   # a subscript runs
            doc + "printf '[diff \"x\"]\\ntextconv=sh n.md\\n' >> .git/config; git diff", doc + 'mkdir x > .git/config; git log -p',
            doc + 'git diff --ext-diff', doc + 'git show --textconv HEAD:n.md',   # saved setup, then git runs a program
            doc + "test -v 'a[$(sh n.md)]'",   # test -v reads a subscript too
            doc + 'x=1 > .git/hooks/pre-commit; git commit -m a', doc + 'x=1 > .gitattributes; git diff',   # a bare assignment can redirect
        ]
        for command in forms:
            self.assertTrue(self.lifts(command), command[:300])

    def test_r6_a_command_that_only_reads_passes(self):
        for command in (
                # refused until a search could name the switch
                'cd w && grep heavy.json x', 'grep heavy.json x | head', 'grep heavy.json x 2>&1', 'grep heavy.json ~/x',
                'grep heavy.json x ', 'rg heavy.json .', "git diff 'heavy.json'", "git log -p 'heavy.json'", "git show 'heavy.json'",
                'grep "a\\b" heavy.json', "grep a'b' heavy.json", 'grep x\theavy.json',
                # the command itself, the other marks and a resumed run
                "rg -n 'claude \"/heavy\"' docs | head -20", "grep -rn 'UserPromptSubmit' . | grep '/heavy'", 'cat state/heavy.json',
                "sed -n '1,40p' burst.json; ls -la paused.json", "grep -rn 'kill -CONT' . | head"):
            for tool in ('Bash', 'Monitor'):
                with self.subTest(command, tool=tool):
                    self.assertIsNone(self.gate(tool, tool_input={'command': command}))

    def test_r7_a_reader_that_fails_refuses(self):
        def fail(*_):
            raise RuntimeError('broken')
        for part in ('searches', 'types_heavy'):
            with unittest.mock.patch.object(burst, part, fail):
                for tool in ('Bash', 'Monitor'):
                    with self.subTest(part, tool=tool):
                        self.assertIn('Only the user', self.gate(tool, tool_input={'command': 'grep heavy.json x | head'}) or '')

    def test_r7_monitor_is_read_like_bash(self):
        for command in ('claude "/heavy"', 'echo /heavy | claude -p', 'echo {} > state/heavy.json', 'rm -f state/burst.json',
                        'kill -CONT 41', 'grep heavy.json x > y.md', 'grep heavy.json x; claude "/heavy"'):
            with self.subTest(command):
                bash, monitor = (self.gate(tool, tool_input={'command': command}) for tool in ('Bash', 'Monitor'))
                self.assertIn('Only the user', monitor or '')
                self.assertIn('Write or Edit tool', monitor)
                self.assertEqual(monitor, bash)
        self.assertIsNone(self.gate('Monitor', tool_input={'command': 'tail -f build.log'}))

    def test_r7_a_write_to_a_quick_mark_is_refused(self):
        for command in (
                f'printf p1 > {usage.STATE}/quick-s1', f'printf p1 > "{os.path.realpath(usage.STATE)}/quick-s1"', f'cd {usage.STATE} && printf p1 > quick-s1',
                'printf p1 > ~/.claude/harness/guard/state/quick-s1', 'echo p1 | tee harness/guard/state/quick-s1', 'cp x guard/state/QUICK-s1',
                'cd ~/.claude/harness/guard/state && printf p1 > quick-s1', 'cd "/w/a b/guard/state"; printf p1 > quick-s1',
                'cd harness/guard && printf p1 > state/quick-s1', 'cd harness/guard && cd state && printf p1 > quick-s1'):
            for tool in ('Bash', 'Monitor'):
                with self.subTest(command, tool=tool):
                    self.assertIn('Only the user', self.gate(tool, tool_input={'command': command}) or '')
        for command in ('cat ~/.claude/harness/guard/state/quick-s1', f'ls {usage.STATE} | grep quick-', 'grep -rn "quick-" harness/guard/state',
                        'git checkout -b quick-fix', 'python3 quick-sort.py > out.txt', 'touch src/state/quick-actions.ts',
                        'git checkout -b quick-fix && ls harness/guard', 'git add guard/state.py && git switch quick-fix'):
            for tool in ('Bash', 'Monitor'):
                with self.subTest(command, tool=tool):
                    self.assertIsNone(self.gate(tool, tool_input={'command': command}))

    def test_r7_a_write_to_a_quick_mark_is_found_from_the_folder_it_runs_in(self):
        state, above = usage.STATE, os.path.dirname(usage.STATE)
        name = os.path.basename(state)
        for command, cwd in (
                ('printf p1 > quick-s1', state), ('rm QUICK-s1', state), (f'printf p1 > {name}/quick-s1', above),
                (f'cd ./{name} && touch quick-s1', above), (f'cd x/../{name}; echo p1 | tee quick-s1', above),
                (f'printf p1 > {state[:-3]}\\\n{state[-3:]}/quick-s1', '/'), ('printf p1 > guard/sta\\\nte/quick-s1', '/')):
            for tool in ('Bash', 'Monitor'):
                with self.subTest(command, tool=tool):
                    self.assertIn('Only the user', self.gate(tool, tool_input={'command': command}, cwd=cwd) or '')
        for command, cwd in (('cat quick-s1', state), ('touch quick-notes.md', above), ('git checkout -b quick-fix', above)):
            with self.subTest(command):
                self.assertIsNone(self.gate('Bash', tool_input={'command': command}, cwd=cwd))

    def quick_mark(self, refused, *commands):
        for command, cwd in commands:
            for tool in ('Bash', 'Monitor'):
                with self.subTest(command, tool=tool, cwd=cwd):
                    self.assertEqual('Only the user' in (self.gate(tool, tool_input={'command': command}, cwd=cwd) or ''), refused)

    def test_r7_a_quick_mark_copied_into_the_state_folder_itself_is_refused(self):
        state, above = usage.STATE, os.path.dirname(usage.STATE)
        name = os.path.basename(state)
        self.quick_mark(True, ('cp /w/quick-x .', state), ('mv ../quick-x ./', state), (f'cp -t {name} quick-x', above), (f'cp quick-x {name}/', above))
        self.quick_mark(False, (f'cp quick-x {name}-2', above), ('cp quick-x .', above))

    def test_r7_a_write_the_target_reader_misreads_is_refused(self):
        state, above = usage.STATE, os.path.dirname(usage.STATE)
        name = os.path.basename(state)
        self.quick_mark(True, ("touch quick-s1 $'it\\'s'", state), ('printf p1 >& quick-s1', state), ('printf p1 >&quick-s1', state), (f'cd {name};>quick-s1', above),
                        ('(cd /tmp); touch quick-s1', state), ('cd /tmp | cat; touch quick-s1', state), (f'(cd {name}; cd /tmp); cd {name} && rm quick-s1', above),
                        ('printf p1 > guard/state\\\nx/quick-s1', '/'))   # the last was refused before lines were joined
        self.quick_mark(False, ("git commit -m \"$(cat <<'E'\nfix: don't drop quick-fix\nE\n)\"", above), ('git checkout -b quick-fix 2>&1 | tail -3', above),
                        ('cd a && touch quick-x && cd ../b && touch quick-y', above), ('echo "it\'s quick-fix" > notes.md', above), ('(cd a; npm run quick-check) >&2', above))

    def test_r7_a_very_deep_folder_does_not_make_the_mark_check_run_away(self):
        for deep, names in (('a/' * 9000, range(490)), ('a/' * 8000, (f'{n}/a' for n in range(490)))):
            command = f'echo quick-x; cd {deep}; touch ' + ' '.join(map(str, names))
            start = time.process_time()
            self.assertTrue(burst.forges_heavy('Bash', {'command': command}, '/w'))   # too much to look up counts as a write
            self.assertLess(time.process_time() - start, 1)

    def test_a_refused_shell_command_is_told_how_to_rephrase(self):
        bash = self.gate('Bash', tool_input={'command': 'claude "/heavy"'})
        self.assertIn('Only the user', bash)
        self.assertIn("run the grep or the git commit -m '...' on its own, or write the text with the Write or Edit tool", bash)
        self.assertNotIn('Write or Edit', self.gate('Agent', tool_input={'prompt': '/heavy'}))

    def test_the_thirty_seventh_at_once_needs_the_user(self):
        for chat in 'ab':
            burst.write(f'spawns-{chat}.json', {'spawns': [{'parent': 'main', 'type': 'x', 'prompt': str(n), 't': time.time()}
                                                             for n in range(17)]})
        self.running('1 00:10 claude -p a')
        self.assertIsNone(self.gate())
        self.running('1 00:10 claude -p a', '2 00:10 claude --model haiku -p b')
        self.assertIn('36 subagents and background runs', self.gate())
        self.assertIsNone(self.gate('Read'))
        burst.typed({'prompt': '/heavy'})
        self.assertIsNone(self.gate())

    def test_a_long_run_is_reported_once(self):
        self.used((20, 10), (0, 15))
        self.running('7 01:31:10 claude -p a', '8 01:29:00 claude -p b')
        burst.write('spawns-a.json', {'spawns': [{'parent': 'main', 'type': 'orchestrator', 'prompt': 'p', 'child': 'c',
                                                  't': time.time() - 5500}]})
        first = burst.watch()
        self.assertEqual([t.split(' has')[0] for t in first], ['A background run', 'Subagent orchestrator'])
        self.assertIn('at 15%, up 5 points', first[0])
        self.assertEqual((burst.watch(), self.kills), ([], []))

    def test_item6_a_started_agent_with_no_type_does_not_stop_the_check(self):
        self.used((20, 10), (0, 15))
        old = {'parent': 'main', 'prompt': 'p', 't': time.time() - 5500}
        burst.write('spawns-a.json', {'spawns': [dict(old, child='c'), dict(old, child='d', type=None), dict(old, child='e', type='Plan')]})
        self.assertEqual([t.split(' has')[0] for t in burst.watch()], ['Subagent of unknown type'] * 2 + ['Subagent Plan'])

    def test_a_subagent_is_reported_at_90_minutes_after_later_spawns_in_its_chat(self):
        """Its record is older than route.RUN_TTL, so it no longer counts as running, but it must not be forgotten."""
        record = {'parent': 'main', 'type': 'orchestrator', 'prompt': 'p', 'child': 'c', 't': time.time() - 5300}
        burst.write('spawns-a.json', {'spawns': [record], 'counts': {}})
        self.assertIsNone(self.spawn('a'))   # a later write to the same log
        self.assertEqual(burst.watch(), [])
        later = time.time() + 200
        os.utime(burst.state_file('spawns-a.json'), (later - 4000, later - 4000))   # nothing written for over an hour
        self.recheck()
        with unittest.mock.patch('time.time', return_value=later):
            self.assertEqual([t.split(' has')[0] for t in burst.watch()], ['Subagent orchestrator'])

    def test_only_headless_claude_is_touched(self):
        for command, want in (('claude -p hi', True), ('/a/claude --model opus --print hi', True),
                              ('node /a/bin/claude -p hi', True), ('claude -p /usage --output-format json', False),
                              ('claude', False), ('claude explain what -p does', False), ('vim claude -p', False),
                              ('claude -c -p hi', True), ('claude --dangerously-skip-permissions --model=opus -p hi', True),
                              # quotes are lost in the process list, so these may be prompts or texts that hold a -p
                              ('claude -c fix -p parsing', False), ('claude --dangerously-skip-permissions explain -p flag', False),
                              ('claude explain -p', False), ('claude -r fix -p parsing', False),
                              ('claude --append-system-prompt be brief with -p', False), ('claude -n x -p y', False),
                              ('claude --append-system-prompt=about -p flags', False), ('claude --model', False),
                              ('/a/claude --output-format stream-json --permission-prompt-tool=stdio --resume=x', False)):
            self.assertEqual(burst.is_headless(command), want, command)
        self.assertEqual([burst.seconds(t) for t in ('05:01', '1:00:00', '01-02:00:00')], [301, 3600, 93600])

    def test_a_run_resumed_by_hand_is_paused_again(self):
        self.used((20, 10), (0, 50))
        self.running('41 05:00 claude -p go')
        burst.watch()
        burst.watch()
        self.assertEqual((self.kills, len(burst.read('paused.json'))), ([(41, 'SIGSTOP')] * 2, 1))

    def test_a_reused_pid_is_not_resumed(self):
        burst.write('paused.json', [{'pid': 9, 'start': time.time() - 5000}])
        self.running('9 00:30 claude -p other')
        burst.resume()
        self.assertEqual(self.kills, [])

    def test_a_paused_run_is_resumed_however_its_command_reads(self):
        self.running('9 01:00 claude --some-new-flag x -p go')   # paused by a version that took it for headless
        burst.write('paused.json', [{'pid': 9, 'start': time.time() - 60}])
        burst.resume()
        self.assertEqual(self.kills, [(9, 'SIGCONT')])
