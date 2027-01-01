#!/usr/bin/env python3
"""Power comes back with the lid shut (docs/specs/keep-awake-lid.md, R17 and R18): no paused or queued work goes on before
the root helper holds the Mac. The real helper script runs against test_lid.py's stand-ins, so nothing here needs root or
changes a power setting."""
import contextlib, os, signal, subprocess, sys, threading, time, unittest
from unittest import mock

from tests import TMP, HERE
from test_awake import BATTERY, MAINS
from test_lid import Lid, SHUT, OPEN
import awake, guard, pause


class Waiting(Lid):
    def setUp(self):
        super().setUp()
        self.say('clamshell', SHUT)
        self.power(BATTERY.format(20))

    def mains(self):
        self.power(MAINS.format(80))

    def launchd_runs(self):
        """The helper, run from now on whenever there is a heartbeat and sleep is still on, as launchd would."""
        over = threading.Event()

        def watch():
            while not over.wait(.05):
                if os.path.exists(self.beat_path) and self.off() != '1':
                    self.say('now', str(int(time.time())))
                    subprocess.run(['/bin/sh', self.helper_path], capture_output=True, timeout=30)
        thread = threading.Thread(target=watch)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(over.set)

    def soon(self, done, wait=15):
        until = time.time() + wait
        while not done() and time.time() < until:
            time.sleep(.05)
        return done()

    def flag(self, ago=60):
        self.pause(since=self.now - ago, reason='battery')

    def subagent(self, sleep):
        """A subagent's tool call at the pause hook, from its start to its end."""
        pause.hold({'agent_id': 'a1'}, state=self.state, sleep=sleep)

    def read_job(self, name):
        return guard.load_cq().load(name)

    def command(self, name, *words):
        done = subprocess.run([sys.executable, os.path.join(HERE, 'cq'), 'run', name, '--then', 'x', '--cwd', TMP, '--',
                               *words], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        pid = self.read_job(name)['pid']

        def end():
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pid, signal.SIGKILL)
        self.addCleanup(end)

    def ran(self):
        """What the sleep setting was when the command ran, or None."""
        with contextlib.suppress(OSError), open(self.path('seen')) as f:
            return f.read().strip() or None

    def note_sleep(self, name='c'):
        self.command(name, 'cp', self.path('off'), self.path('seen'))

    @contextlib.contextmanager
    def queue(self):
        """The queue with usage and disk out of the way: gives cq and the sleep setting at each start of a Claude job."""
        cq, seen = guard.load_cq(), []

        def claude(job, why):
            seen.append(self.off())
            return True, False, '', 'DONE'
        with mock.patch.object(cq, 'watch'), mock.patch.object(cq, 'disk_full', return_value=None), \
                mock.patch.object(cq, 'has_room', return_value=True), mock.patch.object(cq, 'run_claude', claude):
            yield cq, seen


class Resumes(Waiting):
    def test_r17_power_returns_with_the_lid_shut_and_the_subagent_goes_on_held(self):
        self.agent()
        self.flag()
        self.launchd_runs()
        self.subagent(lambda seconds: self.mains())
        self.assertEqual(self.off(), '1')
        self.assertIsNone(pause.since(state=self.state))
        awake.check()
        self.assertBeat(True)

    def test_r18_a_queued_command_runs_with_the_mac_held(self):
        self.note_sleep()
        self.assertEqual(self.read_job('c')['problem'], 'waits for power')
        self.launchd_runs()
        self.mains()
        self.assertTrue(self.soon(self.ran))
        self.assertEqual(self.ran(), '1')

    def test_r18_a_queued_claude_job_starts_with_the_mac_held(self):
        self.job('j')
        self.launchd_runs()
        self.mains()
        with self.queue() as (cq, seen):
            cq.run_next()
        self.assertEqual(seen, ['1'])


class CannotHold(Waiting):
    def hot_or_dead(self, check):
        """`check` for each way the helper cannot hold: heat, or it does not run at all."""
        for name in ('heat', 'no run'):
            with self.subTest(name):
                if name == 'heat':
                    self.say('thermal', '2')
                    self.launchd_runs()
                check()
            self.doCleanups()
            self.setUp()

    def test_r17_a_subagent_stays_paused_until_the_lid_opens(self):
        def check():
            self.agent()
            self.flag()
            sleeps = []

            def sleep(seconds):
                sleeps.append(pause.since(state=self.state) is not None)
                self.mains()
                if len(sleeps) == 2:
                    self.say('clamshell', OPEN)
            self.subagent(sleep)
            self.assertEqual(sleeps, [True, True])
            self.assertEqual(self.off(), '0')
            self.assertIsNone(pause.since(state=self.state))
        self.hot_or_dead(check)

    def test_r18_a_command_stays_queued_until_the_lid_opens(self):
        def check():
            self.note_sleep()
            self.mains()
            self.assertFalse(self.soon(self.ran, wait=8))
            self.assertEqual(self.read_job('c')['problem'], 'waits for power')
            self.say('clamshell', OPEN)
            self.assertTrue(self.soon(self.ran))
        self.hot_or_dead(check)

    def test_r18_a_claude_job_stays_queued_until_the_lid_opens(self):
        def check():
            self.job('j')
            self.mains()
            with self.queue() as (cq, seen):
                cq.run_next()
                self.assertEqual(seen, [])
                self.assertEqual(self.read_job('j')['problem'], 'waits for power')
                self.say('clamshell', OPEN)
                cq.run_next()
            self.assertEqual(seen, ['0'])
        self.hot_or_dead(check)

    def test_r17_unpause_clears_it_at_once(self):
        self.flag()
        self.mains()
        self.assertIsNotNone(pause.since(state=self.state))
        pause.unpause(state=self.state)
        self.assertIsNone(pause.read(self.state))
        self.assertNotIn('disablesleep', self.log())


class TakenOver(Waiting):
    """A usage hold that took over a battery hold, and whose time has passed."""

    def taken_over(self, windows=1):
        self.flag(ago=7300)
        for ago in (7200, 3600)[-windows:]:
            pause.hold_for_usage(self.now - ago + 60, now=self.now - ago, state=self.state)
        self.assertEqual(pause.read(self.state)['reason'], 'usage')

    def test_r17_the_usage_hold_over_a_battery_hold_lifts_with_the_mac_held(self):
        self.agent()
        self.taken_over()
        self.mains()
        self.launchd_runs()
        self.subagent(lambda seconds: None)
        self.assertEqual(self.off(), '1')
        self.assertIsNone(pause.read(self.state))

    def test_r17_the_usage_hold_over_a_battery_hold_stays_until_the_lid_opens(self):
        for windows in (1, 2):   # a later window's hold takes over from the first
            with self.subTest(windows=windows):
                self.agent()
                self.taken_over(windows)
                self.mains()
                sleeps = []

                def sleep(seconds):
                    sleeps.append(pause.since(state=self.state) is not None)
                    self.assertLess(len(sleeps), 5)   # never wait out the whole LAPSE
                    if len(sleeps) == 2:
                        self.say('clamshell', OPEN)
                self.subagent(sleep)
                self.assertEqual(sleeps, [True, True])
                self.assertIsNone(pause.read(self.state))
            self.doCleanups()
            self.setUp()

    def test_r17_a_main_chats_call_does_not_lift_it_with_the_lid_shut(self):
        self.taken_over()
        pause.hold({}, state=self.state)
        self.assertEqual(pause.read(self.state)['reason'], 'usage')

    def test_r17_a_usage_hold_with_no_battery_hold_before_it_lifts_as_before(self):
        pause.hold_for_usage(self.now - 3540, now=self.now - 3600, state=self.state)
        self.assertIsNone(pause.since(state=self.state))

    def test_r17_unpause_clears_a_taken_over_hold_at_once(self):
        self.taken_over()
        self.mains()
        pause.unpause(state=self.state)
        self.assertIsNone(pause.read(self.state))


class Heartbeat(Waiting):
    def during(self, work):
        """Start `work` in a thread and give the thread once the heartbeat is there, with no helper to end the wait."""
        thread = threading.Thread(target=work)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.say, 'clamshell', OPEN)
        self.assertTrue(self.soon(lambda: os.path.exists(self.beat_path), wait=4))
        return thread

    def test_r17_a_check_during_a_subagents_wait_keeps_the_heartbeat(self):
        self.flag(ago=pause.AFTER + awake.GRACE)   # the 5 minutes of the battery hold are over
        self.mains()
        self.during(lambda: self.subagent(lambda seconds: None))
        self.nothing_live()
        self.assertBeat(True)

    def test_r18_a_check_during_a_commands_wait_keeps_the_heartbeat(self):
        self.note_sleep()
        self.mains()
        self.assertTrue(self.soon(lambda: os.path.exists(self.beat_path), wait=4))
        self.addCleanup(self.say, 'clamshell', OPEN)
        self.assertEqual(self.read_job('c')['problem'], 'waits for power')   # so no look counts it
        self.nothing_live()
        self.assertBeat(True)

    def test_r18_a_check_during_a_claude_jobs_wait_keeps_the_heartbeat(self):
        self.job('j')
        self.mains()
        with self.queue() as (cq, seen):
            thread = self.during(cq.run_next)
            self.nothing_live()
            self.assertBeat(True)
            self.say('clamshell', OPEN)
            thread.join()

    def test_r10_a_closed_lid_holds_for_live_work_and_lets_go_when_it_ends(self):
        self.mains()
        self.agent()
        awake.check()
        self.helper()
        self.assertEqual(self.off(), '1')
        self.nothing_live()
        self.helper()
        self.assertNormal()
        self.assertIn('pmset sleepnow', self.log())

    def test_r15_a_helper_with_a_stop_file_reads_as_not_set_up_and_holds_nothing_back(self):
        self.put(self.state_file('stop'), '')
        self.flag()
        self.mains()
        self.assertEqual(awake.lid_line(), 'Lid closed: not set up.')
        self.assertIsNone(pause.since(state=self.state))


if __name__ == '__main__':
    unittest.main()
