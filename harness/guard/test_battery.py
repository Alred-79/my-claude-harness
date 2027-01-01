#!/usr/bin/env python3
"""Low battery (docs/specs/keep-awake-lid.md, R16 to R20): the battery hold, its lift, queued jobs and /agentview. pmset,
ioreg and caffeinate are stand-ins, so nothing here reads this Mac's battery or lid."""
import contextlib, json, os, signal, subprocess, sys, tempfile, time, unittest
from unittest import mock

from tests import HERE, TMP, agentview
from test_awake import Case, BATTERY, MAINS
import awake, guard, pause

HOUR = 3600
SUB = {'hook_event_name': 'PreToolUse', 'session_id': 'A', 'agent_id': 'a1', 'tool_name': 'Read', 'tool_input': {}}
MAIN = {k: v for k, v in SUB.items() if k != 'agent_id'}


class Battery(Case):
    def flag(self):
        return pause.read(self.state)

    def low(self, percent=15):
        self.power(BATTERY.format(percent))

    def mains(self, percent=15):
        self.power(MAINS.format(percent))

    def held(self):
        return (pause.held(state=self.state) or {}).get('reason')

    def lid(self, shut):
        """A stand-in lid with the helper installed. The path of the heartbeat."""
        said = 'Yes' if shut else 'No'
        path = self.put(os.path.join(self.at, 'ioreg'), f'#!/bin/sh\necho \'  "AppleClamshellState" = {said}\'\n')
        os.chmod(path, 0o755)
        self.put(os.path.join(self.at, 'root', 'Library', 'PrivilegedHelperTools', 'local.claude-awake'), '')
        os.makedirs(os.path.join(self.at, 'home'), exist_ok=True)
        os.environ['CLAUDE_LID_FAKES'] = self.at   # Case's patch.dict puts the environment back
        return os.path.join(self.at, 'home', '.claude-awake-heartbeat')

    def unpaused(self):
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(self.state, 'hold.json'))

    def call(self, hook=SUB):
        """The real PreToolUse hook, as installed."""
        p = subprocess.Popen([sys.executable, os.path.join(HERE, 'pause.py')], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        p.stdin.write(json.dumps(hook))
        p.stdin.close()
        return p

    def finishes(self, p):
        p.wait(timeout=20)

    def waits(self, p):
        with self.assertRaises(subprocess.TimeoutExpired):
            p.wait(timeout=3)


class Hold(Battery):
    def test_r16_a_subagent_waits_on_low_battery_and_goes_on_at_mains(self):
        self.agent()
        self.low()
        p = self.call()
        self.waits(p)
        self.assertEqual(self.held(), 'battery')
        self.mains()
        self.finishes(p)
        self.assertIsNone(self.flag())

    def test_r16_a_main_chat_is_not_held_and_sets_nothing(self):
        self.low()
        self.finishes(self.call(MAIN))
        self.assertIsNone(self.flag())

    def test_r16_the_look_sets_it_only_while_jobs_are_live(self):
        self.low()
        awake.check()
        self.assertIsNone(self.flag())
        self.agent()
        self.assertFree()
        self.assertEqual(self.held(), 'battery')

    def test_r16_the_floor_is_35_with_the_lid_closed_and_25_open(self):
        self.agent()
        for shut, percent, reason in ((False, 25, None), (True, 35, None), (False, 24, 'battery'), (True, 34, 'battery')):
            self.unpaused()
            self.lid(shut)
            self.low(percent)
            awake.check()
            self.assertEqual(self.held(), reason, (shut, percent))

    def test_r16_the_mac_is_held_for_5_minutes_after_the_hold_begins(self):
        self.agent()
        for shut, percent in ((True, 34), (True, 30), (False, 24), (False, 20)):
            self.unpaused()
            beat = self.lid(shut)
            self.low(percent)
            self.assertHeld()
            self.assertEqual(self.held(), 'battery')
            self.assertTrue(os.path.exists(beat), (shut, percent))
            self.pause(since=time.time() - 290, reason='battery')
            self.assertHeld()
            self.pause(since=time.time() - 301, reason='battery')
            self.assertFree()
            self.assertFalse(os.path.exists(beat), (shut, percent))

    def test_r16_within_the_5_minutes_the_mac_sleeps_under_30_shut_or_20_open(self):
        self.agent()
        for shut, percent in ((True, 30), (False, 20)):
            self.unpaused()
            beat = self.lid(shut)
            self.low(percent)
            self.assertHeld()
            self.low(percent - 1)
            self.assertFree()
            self.assertFalse(os.path.exists(beat), (shut, percent))

    def test_r16_no_battery_or_an_unreadable_one_holds_nothing(self):
        self.agent()
        for text in ("Now drawing from 'AC Power'\n", '', 'none'):
            self.power(text)
            awake.check()
            self.assertIsNone(self.flag(), text)

    def test_r16_new_spawns_are_refused_with_the_reason(self):
        self.agent()
        self.low()
        awake.check()
        done = subprocess.run([sys.executable, os.path.join(HERE, 'route.py')], capture_output=True, text=True, timeout=30,
                              input=json.dumps({'hook_event_name': 'PreToolUse', 'session_id': 'A', 'tool_name': 'Agent',
                                                'tool_input': {'subagent_type': 'worker-sonnet', 'prompt': 'x',
                                                               'description': 'x'}}))
        self.assertIn('on low battery', done.stdout)

    def test_r16_a_standing_usage_hold_is_left_and_battery_follows_it(self):
        self.agent()
        self.low()
        self.pause(since=self.now - 60, reason='usage', until=self.now + HOUR)
        awake.check()
        self.assertEqual(self.held(), 'usage')
        pause.hold(SUB, self.state, sleep=lambda s: self.mains(), clock=lambda: self.now + 2 * HOUR)
        self.assertIsNone(self.flag())

    def test_r16_a_usage_hold_takes_over_a_battery_hold(self):
        self.low()
        pause.battery(self.now, self.state, live=True)
        self.assertEqual(pause.hold_for_usage(self.now + HOUR, self.now, self.state), 'usage')
        self.assertEqual(self.held(), 'usage')

    def test_r16_a_call_is_denied_before_the_hook_times_out(self):
        self.low()
        now = [self.now]

        def sleep(_):
            now[0] += pause.LAPSE
        with mock.patch('sys.stdout') as out:
            pause.hold(SUB, self.state, sleep=sleep, clock=lambda: now[0])
        self.assertIn('"deny"', ''.join(c.args[0] for c in out.write.call_args_list))
        self.assertEqual(self.held(), 'battery')


class Lift(Battery):
    def start(self):
        self.agent()
        self.low()
        awake.check()
        self.assertEqual(self.held(), 'battery')

    def test_r17_mains_lifts_it_with_no_command(self):
        self.start()
        self.mains()
        awake.check()
        self.assertIsNone(self.flag())

    def test_r17_a_charged_battery_lifts_the_hold(self):
        self.start()
        self.low(49)
        awake.check()
        self.assertEqual(self.held(), 'battery')
        self.low(50)
        self.assertIsNone(self.held())
        awake.check()
        self.assertIsNone(self.flag())
        self.low()
        awake.check()
        pause.unpause(state=self.state)
        self.low(49)
        awake.check()
        self.assertTrue(self.flag()['unpaused'])
        self.low(50)
        awake.check()
        self.assertIsNone(self.flag())
        self.low()
        awake.check()
        self.assertEqual(self.held(), 'battery')

    def test_r17_it_does_not_lapse_after_a_day(self):
        self.start()
        self.assertEqual(pause.held(self.now + 3 * pause.LAPSE, self.state)['reason'], 'battery')
        self.pause(since=self.now - 3 * pause.LAPSE, reason='battery')
        self.assertEqual(self.held(), 'battery')

    def test_r17_a_users_pause_is_never_set_changed_or_lifted(self):
        self.agent()
        self.low()
        self.pause(since=self.now - 60, reason='user')
        awake.check()
        self.assertEqual(self.flag(), {'since': self.now - 60, 'reason': 'user'})
        self.mains()
        awake.check()
        self.assertEqual(self.flag(), {'since': self.now - 60, 'reason': 'user'})

    def test_r17_pause_during_a_battery_hold_makes_it_the_users(self):
        self.start()
        self.assertIn('battery hold is now yours', pause.pause(state=self.state))
        self.mains()
        awake.check()
        self.assertEqual(self.held(), 'user')

    def test_r17_unpause_clears_it_and_it_stays_away_until_mains(self):
        self.start()
        self.assertIn('Resumed', pause.unpause(state=self.state))
        awake.check()
        self.assertIsNone(self.held())
        self.assertEqual(pause.unpause(state=self.state), 'Nothing is paused.')
        self.assertIsNone(self.held())
        pause.hold_for_usage(self.now + HOUR, self.now, self.state)
        pause.release(self.now + 2 * HOUR, self.state)
        awake.check()
        self.assertIsNone(self.held())
        self.mains()
        awake.check()
        self.low()
        awake.check()
        self.assertEqual(self.held(), 'battery')

    def test_r17_unpause_of_a_users_pause_on_low_battery_brings_no_hold(self):
        self.start()
        pause.pause(state=self.state)
        pause.unpause(state=self.state)
        awake.check()
        self.assertIsNone(self.held())


class Queue(Battery):
    def cq(self, *args):
        done = subprocess.run([sys.executable, os.path.join(HERE, 'cq'), *args], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def read_job(self, name):
        with open(os.path.join(self.q, name, 'job.json')) as f:
            return json.load(f)

    def run_job(self, name, *command, cwd=TMP):
        """`cq run`, and the pid of its process, which is ended with its group when the test is over."""
        said = self.cq('run', name, '--then', 'x', '--cwd', cwd, '--', *command)
        pid = self.read_job(name)['pid']
        if pid:
            def end():
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(pid, signal.SIGKILL)
            self.addCleanup(end)
        return said, pid

    def soon(self, done):
        until = time.time() + 10
        while not done() and time.time() < until:
            time.sleep(.05)
        return done()

    def ended(self, name):
        return self.soon(lambda: os.path.exists(os.path.join(self.q, name, 'exit')))

    def log(self, name):
        with open(os.path.join(self.q, name, 'command.log')) as f:
            return f.read()

    def test_r18_a_command_has_its_process_at_once_and_runs_when_power_is_back(self):
        self.low(39)
        ran = os.path.join(self.at, 'ran')
        said, pid = self.run_job('c', 'touch', ran)
        self.assertIn('waits for power', said)
        self.assertTrue(pid and guard.load_cq().alive(pid))
        cq = guard.load_cq()
        with mock.patch.object(cq, 'watch'), mock.patch.object(cq, 'run_claude') as claude:
            self.job('j')
            cq.run_next()
            claude.assert_not_called()
        self.assertFalse(os.path.exists(ran))
        self.assertEqual([self.read_job(n)['problem'] for n in 'cj'], ['waits for power'] * 2)
        self.assertIn('[waits for power]', self.cq('list'))
        self.low(40)
        self.assertTrue(self.ended('c'))   # with no tick
        self.assertTrue(os.path.exists(ran))
        self.assertIsNone(self.read_job('c')['problem'])

    def test_r18_a_command_that_waited_keeps_the_callers_environment_and_folder(self):
        self.low(39)
        here = tempfile.mkdtemp(dir=TMP)
        with mock.patch.dict(os.environ, {'CALLER_ONLY': 'from-the-caller'}):
            self.run_job('c', 'sh', '-c', 'echo "$CALLER_ONLY"; pwd -P', cwd=here)
        with open(os.path.join(self.q, 'c', 'job.json')) as f:
            self.assertNotIn('from-the-caller', f.read())
        self.mains()
        self.assertTrue(self.ended('c'))
        self.assertEqual(self.log('c').split(), ['from-the-caller', os.path.realpath(here)])

    def test_r18_a_command_gets_the_usual_signals(self):
        self.run_job('c', 'sh', '-c', 'yes | head -n 1')   # with SIGPIPE ignored, yes would report a broken pipe
        self.assertTrue(self.ended('c'))
        self.assertEqual(self.log('c'), 'y\n')

    def test_r18_a_command_whose_folder_is_gone_ends_and_does_not_wait_for_ever(self):
        self.low(39)
        here = tempfile.mkdtemp(dir=TMP)
        self.run_job('c', 'touch', 'made-here', cwd=here)
        os.rmdir(here)
        self.mains()
        self.assertTrue(self.ended('c'))
        self.assertIn('finished with exit code', guard.load_cq().ready(self.read_job('c')))
        self.assertIsNone(self.read_job('c')['problem'])
        self.assertHeld()   # the decision is now a queued job like any other (docs/specs/keep-awake.md)
        self.assertIn('1 queued job', awake.line())

    def test_r18_a_waiting_command_neither_holds_the_mac_nor_beats(self):
        beat = self.lid(shut=True)
        self.low(39)
        _, pid = self.run_job('c', 'claude', '-p', 'x')
        self.assertTrue(pid)
        self.ps(pid, 1, 'claude -p x')   # its command line names what it will run, which is no headless run yet
        self.assertFree()
        self.assertFalse(os.path.exists(beat))
        self.assertEqual(awake.line(), 'Mac may sleep: job c waits (waits for power).')

    def test_r18_a_command_that_starts_after_waiting_beats_with_no_tick(self):
        beat = self.lid(shut=True)
        self.low(39)
        self.run_job('c', 'sleep', '30')
        self.mains(80)
        self.assertTrue(self.soon(lambda: os.path.exists(beat)))
        self.assertIsNone(self.read_job('c')['problem'])
        self.assertIn('1 queued command', awake.line())

    def test_r18_a_removed_job_ends_its_waiting_process_and_never_runs(self):
        self.low(39)
        old, new = os.path.join(self.at, 'old'), os.path.join(self.at, 'new')
        _, pid = self.run_job('c', 'touch', old)
        self.assertTrue(pid)
        cq = guard.load_cq()
        self.cq('rm', 'c')
        self.run_job('c', 'touch', new)   # the same name again: the first process is not this job's
        self.assertTrue(self.soon(lambda: not cq.alive(pid)))
        _, second = self.read_job('c'), self.read_job('c')['pid']
        self.cq('rm', 'c')
        self.assertTrue(self.soon(lambda: not cq.alive(second)))
        self.mains()
        time.sleep(3)
        self.assertEqual((os.path.exists(old), os.path.exists(new)), (False, False))

    def test_r18_retry_of_a_waiting_command_leaves_it_waiting(self):
        self.low(39)
        _, pid = self.run_job('c', 'true')
        self.assertTrue(pid)
        self.cq('retry', 'c')
        self.assertTrue(self.soon(lambda: self.read_job('c')['problem'] == 'waits for power'))
        self.assertFree()

    def test_r18_a_job_waiting_for_power_does_not_hold_the_mac(self):
        self.low(35)
        self.job('j', problem='waits for power')
        self.assertFree()


class Silence(Battery):
    def test_r19_time_under_a_battery_hold_is_not_silence(self):
        self.agent()
        self.low()
        begun = self.now - 20 * HOUR
        self.pause(since=begun, reason='battery')
        awake.check()
        self.assertAlmostEqual(awake.silent_from(self.now), begun, delta=5)
        self.mains()
        awake.check()
        now = time.time()
        self.assertAlmostEqual(awake.silent_from(now), now - 20 * HOUR, delta=10)


class View(Battery):
    def test_r20_agentview_shows_the_battery_hold_and_why(self):
        self.agent()
        self.low()
        awake.check()
        self.assertIn('PAUSED on low battery', agentview.screen(state=self.state, projects=os.path.join(self.cfg, 'projects')))

    def test_r20_agentview_shows_why_a_queued_job_waits(self):
        self.job('j', problem='waits for power')
        self.low(35)
        self.assertIn('waits for power', awake.line())


if __name__ == '__main__':
    unittest.main()
