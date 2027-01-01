"""The usage hold."""
import contextlib, json, os, subprocess, sys, tempfile, threading, time, unittest, unittest.mock
from testkit import HERE, TMP, data, pre, own_state, run_hooks, guard, burst, route, pause


class UsageHold(unittest.TestCase):
    """At 95% of the 5 hour window the subagents of every chat are held by the /pause hold, and go on just after the reset
    (docs/specs/usage-hold.md)."""

    def setUp(self):
        self.state = own_state(self)
        self.now = time.time()
        self.resets = self.now + 1800

    def at(self, session=96, week=10, resets='x'):
        d = data(session, week, self.resets)
        if resets != 'x':
            d['session']['resets_at'] = resets
        return d

    def sub(self, tool='Bash', sid='chat', agent='a1', **extra):
        return pre(tool, sid, agent_id=agent, **extra)

    def flag(self):
        try:
            with open(pause.flag_path(self.state)) as f:
                return json.load(f)
        except OSError:
            return None

    def write_flag(self, flag):
        with open(pause.flag_path(self.state), 'w') as f:
            f.write(flag if isinstance(flag, str) else json.dumps(flag))

    def never(self, seconds):
        raise AssertionError('held')

    def spawn(self, sid, child, t):
        path = os.path.join(self.state, f'spawns-{sid}.json')
        with open(path, 'w') as f:
            json.dump({'spawns': [{'parent': 'main', 'type': 'worker-sonnet', 'prompt': 'x', 't': t, 'child': child}],
                       'counts': {}}, f)

    def spawn_t(self, sid):
        with open(os.path.join(self.state, f'spawns-{sid}.json')) as f:
            return json.load(f)['spawns'][0]['t']

    def held(self, hook=None):
        """Whether pause.py's hook would hold a subagent's call now."""
        sleeps = []
        def sleep(seconds):
            sleeps.append(seconds)
            raise StopIteration
        with contextlib.suppress(StopIteration):
            pause.hold(hook or self.sub(), sleep=sleep)
        return bool(sleeps)

    def stopped(self, out):
        return (out or {}).get('continue') is False

    def spawn_call(self, prompt='p', sid='chat'):
        return route.decide(pre('Agent', sid, tool_input={'subagent_type': 'worker-sonnet', 'prompt': prompt,
                                                             'description': 'd', 'model': 'sonnet'}))

    def typed(self, text):
        return route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 'chat', 'prompt': text})

    # R1
    def test_hard_sets_a_usage_hold_that_ends_three_minutes_after_the_reset(self):
        self.assertIsNone(guard.decide(self.sub(), self.at(), False))   # the subagent is not stopped: the call goes on
        flag = self.flag()
        self.assertEqual((flag['reason'], flag['until']), ('usage', self.resets + 180))
        self.assertAlmostEqual(flag['since'], self.now, delta=5)
        self.assertTrue(self.held(self.sub(agent='a2', sid='other-chat')))   # every subagent in every chat, at its next call

    def test_a_main_chat_still_gets_its_one_stop(self):
        out = guard.decide(pre('Bash', 'chat'), self.at(), False)
        self.assertTrue(self.stopped(out))
        self.assertEqual(self.flag()['reason'], 'usage')
        self.assertIsNone(guard.decide(pre('Bash', 'chat'), self.at(), False))

    def test_a_subagent_never_gets_the_stop_while_the_hold_applies(self):
        for n in range(3):
            self.assertFalse(self.stopped(guard.decide(self.sub(agent=f'w{n}'), self.at(), False)), n)
        out = guard.decide(self.sub('Agent'), self.at(), False)   # a new agent is still refused
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')

    def test_below_hard_nothing_is_held(self):
        guard.decide(self.sub(), self.at(94), False)
        self.assertIsNone(self.flag())

    def test_unattended_runs_and_reserve_off_are_unchanged(self):
        out = guard.decide(self.sub(), self.at(), True)
        self.assertTrue(self.stopped(out))
        self.assertIsNone(self.flag())
        open(os.path.join(self.state, 'reserve-off'), 'w').close()
        burst.write('usage.json', self.at())
        self.assertIsNone(guard.reserve(self.sub(), False))
        self.assertIsNone(self.flag())

    def test_the_real_hooks_in_parallel_set_one_hold_and_stop_only_the_main_chat(self):
        burst.write('usage.json', dict(self.at(), at=time.time()))   # fresh: no probe starts
        env = dict(os.environ, CLAUDE_GUARD_STATE=self.state, CLAUDE_GUARD_PS=os.devnull, CLAUDE_CODE_ENTRYPOINT='cli',
                   CLAUDE_UNATTENDED='', CLAUDE_GUARD_QUEUE=tempfile.mkdtemp(dir=TMP))
        hook = dict(hook_event_name='PreToolUse', tool_name='Read', session_id='chat', transcript_path=os.devnull, cwd=TMP)
        out = run_hooks(env, [('guard.py', dict(hook, agent_id=f'w{n}')) for n in range(6)] + [('guard.py', hook)])
        self.assertEqual(['"continue": false' in o for o in out], [False] * 6 + [True], out)
        self.assertEqual(self.flag()['reason'], 'usage')
        held = subprocess.Popen([sys.executable, os.path.join(HERE, 'pause.py')], env=env, cwd=TMP, text=True,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        held.stdin.write(json.dumps(dict(hook, agent_id='w0')))
        held.stdin.close()
        time.sleep(2.5)
        self.assertIsNone(held.poll())
        pause.unpause()
        self.assertEqual(held.wait(timeout=10), 0)
        self.assertEqual((held.stdout.read(), held.stderr.read()), ('', ''))
        held.stdout.close(), held.stderr.close()

    # R2
    def test_a_main_chat_is_never_held_by_a_usage_hold(self):
        guard.decide(self.sub(), self.at(), False)
        pause.hold(pre('Bash', 'chat'), sleep=self.never)
        pause.hold(pre('Agent', 'chat', tool_input={}), sleep=self.never)

    # R3
    def test_the_hold_lets_go_at_the_release_time_and_shifts_the_spawns_once(self):
        since, until = self.now - 3000, self.now + 3
        self.spawn('s1', 'a1', since - 600)
        self.write_flag({'since': since, 'reason': 'usage', 'until': until})
        times = iter([until - 2, until - 1, until + 1])
        sleeps = []
        pause.hold(self.sub(), sleep=sleeps.append, clock=lambda: next(times))
        self.assertEqual(sleeps, [2, 2])
        self.assertIsNone(self.flag())
        self.assertAlmostEqual(self.spawn_t('s1'), since - 600 + (until - since), delta=1)

    def test_a_hold_past_its_time_holds_nothing_even_before_it_is_cleared(self):
        self.write_flag({'since': self.now - 600, 'reason': 'usage', 'until': self.now - 1})
        self.assertIsNone(pause.since())
        self.assertIsNone(self.spawn_call())

    def test_any_call_clears_a_hold_past_its_time_without_a_subagent(self):
        since = self.now - 3000
        self.spawn('s1', 'a1', since - 600)
        self.write_flag({'since': since, 'reason': 'usage', 'until': self.now - 10})
        pause.hold(pre('Bash', 'chat'), sleep=self.never)
        self.assertIsNone(self.flag())
        self.assertAlmostEqual(self.spawn_t('s1'), since - 600 + 2990, delta=1)

    def test_an_unknown_reset_holds_five_hours(self):
        guard.decide(self.sub(), self.at(resets=None), False)
        flag = self.flag()
        self.assertAlmostEqual(flag['until'] - flag['since'], 5 * 3600, delta=1)

    def test_parallel_releases_shift_once_and_never_crash(self):
        since, t = self.now - 3000, self.now - 3600
        self.spawn('s1', 'a1', t)
        self.write_flag({'since': since, 'reason': 'usage', 'until': self.now - 5})
        env = dict(os.environ, CLAUDE_GUARD_STATE=self.state)
        runs = [subprocess.Popen([sys.executable, os.path.join(HERE, 'pause.py')], env=env, cwd=TMP, text=True,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(8)]
        for n, run in enumerate(runs):
            run.stdin.write(json.dumps(pre('Bash', 'chat', **({'agent_id': f'w{n}'} if n % 2 else {}))))
            run.stdin.close()
        for run in runs:
            self.assertEqual(run.wait(timeout=20), 0)
            self.assertEqual((run.stdout.read(), run.stderr.read()), ('', ''))
            run.stdout.close(), run.stderr.close()
        self.assertIsNone(self.flag())
        self.assertAlmostEqual(self.spawn_t('s1'), t + 2995, delta=1)
        errors = []
        self.spawn('s1', 'a1', t)
        self.write_flag({'since': since, 'reason': 'usage', 'until': self.now - 5})
        def release():
            try:
                pause.hold(pre('Bash', 'chat'), sleep=self.never)
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=release) for _ in range(8)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual((errors, self.flag()), ([], None))
        self.assertAlmostEqual(self.spawn_t('s1'), t + 2995, delta=1)

    # R4
    def test_the_usage_hold_never_replaces_a_user_hold(self):
        pause.pause(now=self.now - 60)
        before = self.flag()
        self.assertFalse(self.stopped(guard.decide(self.sub(), self.at(), False)))   # held by the user's pause instead
        self.assertEqual(self.flag(), before)
        pause.hold(pre('Bash', 'chat'), sleep=self.never)
        self.assertEqual(self.flag(), before)

    def test_a_user_pause_standing_at_95_does_not_spend_the_windows_mark(self):
        pause.pause(now=self.now - 60)
        guard.decide(self.sub(), self.at(), False)   # held by the user's pause, no usage flag written
        self.assertEqual(self.flag()['reason'], 'user')
        self.typed('/unpause')
        self.assertIsNone(self.flag())
        self.assertFalse(self.stopped(guard.decide(self.sub(), self.at(), False)))
        self.assertEqual(self.flag()['reason'], 'usage')   # the next call at 95% sets the hold

    def test_the_mark_follows_the_hold_set_not_a_later_read_of_the_flag(self):
        data = self.at()
        real = pause.hold_for_usage
        def then_the_user_pauses(*a, **k):   # another chat types /pause after the lock is released
            out = real(*a, **k)
            pause.pause(now=self.now)
            return out
        with unittest.mock.patch.object(pause, 'hold_for_usage', then_the_user_pauses):
            self.assertTrue(guard.usage_hold(data))
        self.assertTrue(os.path.exists(guard.mark(data, 'usage-hold')))   # the usage hold was set: the mark stays spent
        os.remove(guard.mark(data, 'usage-hold'))
        pause.unpause()
        pause.pause(now=self.now - 60)
        def then_the_user_unpauses(*a, **k):
            out = real(*a, **k)
            pause.unpause()
            return out
        with unittest.mock.patch.object(pause, 'hold_for_usage', then_the_user_unpauses):
            self.assertTrue(guard.usage_hold(data))
        self.assertFalse(os.path.exists(guard.mark(data, 'usage-hold')))   # the user's hold stood: the mark is unspent

    def test_typing_pause_makes_a_usage_hold_the_users(self):
        guard.decide(self.sub(), self.at(), False)
        since = self.flag()['since']
        out = self.typed('/pause')
        self.assertEqual(out['decision'], 'block')
        self.assertIn('yours', out['reason'])
        self.assertEqual(self.flag(), {'since': since, 'reason': 'user'})
        later = self.resets + 600
        self.assertEqual(pause.since(now=later), since)   # the reset passes and it still holds
        pause.hold(pre('Bash', 'chat'), sleep=self.never, clock=lambda: later)
        self.assertEqual(self.flag()['reason'], 'user')

    # R5
    def test_unpause_clears_a_usage_hold_and_the_window_does_not_set_it_again(self):
        guard.decide(self.sub(), self.at(), False)
        out = self.typed('/unpause')
        self.assertTrue(out['reason'].startswith('Your /unpause result: Resumed'), out)
        self.assertIsNone(self.flag())
        self.assertFalse(self.stopped(guard.decide(self.sub(agent='a9'), self.at(), False)))
        self.assertIsNone(self.flag())
        guard.decide(self.sub(agent='a9'), self.at(resets=self.now + 18000), False)   # the next window sets it again
        self.assertEqual(self.flag()['reason'], 'usage')

    # R6
    def test_at_the_weekly_hard_mark_no_hold_and_the_stop_stays(self):
        out = guard.decide(self.sub(), self.at(week=98), False)
        self.assertTrue(self.stopped(out))
        self.assertIsNone(self.flag())

    # R7
    def test_a_bad_usage_flag_holds_nothing(self):
        for flag in ({'since': self.now, 'reason': 'usage'}, {'since': self.now, 'reason': 'usage', 'until': 'x'},
                     {'since': self.now, 'reason': 'usage', 'until': True}, {'since': self.now, 'reason': 'usage', 'until': self.now - 9},
                     {'since': self.now, 'reason': 'usage', 'until': self.now + 3 * 86400}, {'since': self.now, 'reason': 'other'},
                     {'since': self.now, 'reason': None}, {'since': self.now, 'reason': 5}):
            self.state = own_state(self)   # each flag alone, since a main chat may start only 10 agents at once
            self.write_flag(flag)
            self.assertIsNone(pause.since(), flag)
            pause.hold(self.sub(), sleep=self.never)
            self.assertIsNone(self.spawn_call(str(flag), sid=f'bad{hash(str(flag))}'), flag)

    def test_a_flag_without_a_reason_is_a_user_hold(self):
        self.write_flag({'since': self.now - 60})
        self.assertTrue(self.held())
        pause.hold(pre('Bash', 'chat'), sleep=self.never, clock=lambda: self.now + 6 * 3600)   # no release time to pass
        self.assertEqual(self.flag(), {'since': self.now - 60})

    def test_an_error_while_setting_holds_nothing_and_keeps_the_stop(self):
        with unittest.mock.patch.object(pause, 'hold_for_usage', side_effect=RuntimeError('boom')):
            self.assertTrue(self.stopped(guard.decide(self.sub(), self.at(), False)))
        self.assertIsNone(self.flag())
        os.makedirs(pause.flag_path(self.state))   # a folder where the flag goes: it cannot be written
        self.assertTrue(self.stopped(guard.decide(self.sub(agent='a2'), self.at(), False)))
        os.rmdir(pause.flag_path(self.state))
        self.assertFalse(self.stopped(guard.decide(self.sub(agent='a3'), self.at(), False)))   # tried again, and set
        self.assertEqual(self.flag()['reason'], 'usage')

    def test_a_corrupt_flag_is_replaced_by_the_usage_hold(self):
        self.write_flag('not json')
        self.assertFalse(self.stopped(guard.decide(self.sub(), self.at(), False)))
        self.assertEqual(self.flag()['reason'], 'usage')

    def test_a_crash_in_the_release_holds_nothing(self):
        self.write_flag({'since': self.now - 600, 'reason': 'usage', 'until': self.now - 1})
        with unittest.mock.patch.object(pause, 'shift', side_effect=RuntimeError('boom')):
            pause.hold(self.sub(), sleep=self.never)
        self.assertIsNone(pause.since())
        self.assertIsNone(self.flag())

    # R8
    def test_a_refused_spawn_names_the_reason(self):
        guard.decide(self.sub(), self.at(), False)
        reason = self.spawn_call()['hookSpecificOutput']['permissionDecisionReason']
        self.assertIn(f'paused at 95% usage until {pause.clock(self.resets + 180)}', reason)
        self.assertIn('/unpause', reason)
        pause.unpause()
        pause.pause()
        reason = self.spawn_call('q')['hookSpecificOutput']['permissionDecisionReason']
        self.assertIn('paused by you', reason)
