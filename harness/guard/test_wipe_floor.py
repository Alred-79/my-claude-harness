"""The disk floor (docs/specs/wipe.md R16) and the background sweep the queue's timer starts (R13). The free space is
faked, and every cq here runs under the test variables, where wipe.py sweeps nothing."""
import json, os, subprocess, sys, tempfile, time, unittest, unittest.mock

from testkit import HERE, TMP, QueueCase, guard, own_state
import burst, route


def wait_for(path, text='', seconds=20):
    """What the file holds once `text` is in it, or '' when it never is."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with open(path) as f:
                held = f.read()
            if held and text in held:
                return held
        except OSError:
            pass
        time.sleep(.05)
    return ''


class Floor(unittest.TestCase):
    def setUp(self):
        self.state, self.space = own_state(self), 9e9
        patch = unittest.mock.patch.object(burst, 'free', lambda: self.space)
        patch.start()
        self.addCleanup(patch.stop)

    def test_r16_under_10_gb_new_work_is_refused_and_told_to_type_wipe(self):
        why = str(burst.refusal([]))
        self.assertIn('9.0 GB is free', why)
        self.assertIn('/wipe', why)
        self.space = 10e9
        self.assertIsNone(burst.refusal([]))

    def test_r16_a_disk_that_cannot_be_read_stops_nothing(self):
        self.space = None
        self.assertIsNone(burst.full())

    def test_r16_heavy_does_not_lift_the_floor(self):
        burst.write('heavy.json', {'until': time.time() + 600})
        self.assertIn('GB is free', str(burst.refusal([])))

    def test_r16_a_full_disk_stops_a_restart(self):
        os.makedirs(os.path.dirname(route.SpawnLog('r16').path), exist_ok=True)
        with open(route.SpawnLog('r16').path, 'w') as f:
            json.dump({'spawns': [{'t': time.time(), 'child': 'a1', 'parent': 'main', 'stopped': True}]}, f)
        self.assertIn('/wipe', str(route.restart_full({'session_id': 'r16'}, 'a1')))
        self.space = 11e9
        self.assertIsNone(route.restart_full({'session_id': 'r16'}, 'a1'))


class Reading(unittest.TestCase):
    def test_r16_no_disk_reading_under_the_test_variable_or_off_a_mac(self):
        with unittest.mock.patch.object(burst.sys, 'platform', 'darwin'), unittest.mock.patch.dict(os.environ):
            self.assertIsNone(burst.free())
            del os.environ['CLAUDE_GUARD_STATE']
            self.assertGreater(burst.free(), 0)
            with unittest.mock.patch.object(burst.os, 'statvfs', side_effect=OSError):
                self.assertIsNone(burst.free())
            with unittest.mock.patch.object(burst.sys, 'platform', 'linux'):
                self.assertIsNone(burst.free())


class Queued(QueueCase):
    def full_cq(self, *args):
        """cq on a disk with 9 GB free."""
        code = (f'import sys; sys.path.insert(0, {HERE!r}); import burst; burst.free = lambda: 9e9; import guard; '
                f'cq = guard.load_cq(); sys.argv = ["cq", *{list(args)!r}]; cq.main()')
        return subprocess.run([sys.executable, '-c', code], env=self.env, capture_output=True, text=True, timeout=30)

    def test_r16_cq_run_starts_no_command(self):
        ran = os.path.join(self.bin, 'ran')
        done = self.full_cq('run', 'big', '--then', 'x', '--cwd', TMP, '--', 'touch', ran)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('/wipe', done.stderr)
        time.sleep(.3)
        self.assertEqual((os.path.exists(ran), os.path.exists(os.path.join(self.q, 'big'))), (False, False))

    def test_r16_a_queued_job_waits_and_says_why(self):
        self.cq('add', 'held', '--then', 'x', '--cwd', TMP)
        done = self.full_cq('tick')
        with open(os.path.join(self.q, 'held', 'job.json')) as f:
            job = json.load(f)
        self.assertEqual((job['status'], self.calls()), ('waiting', []), done.stderr)
        self.assertIn('/wipe', str(job.get('problem')))

    def test_r13_tick_starts_wipe_sweep_which_sweeps_nothing_under_the_test_variables(self):
        self.cq('tick')
        log = os.path.join(self.env['CLAUDE_GUARD_STATE'], 'sweep.out')
        self.assertIn('wipe does not run here', wait_for(log, 'wipe'))


class Detached(unittest.TestCase):
    def test_r13_the_sweep_runs_in_its_own_session_and_is_not_waited_for(self):
        own_state(self)
        box = tempfile.mkdtemp(dir=TMP)
        slow, mark = os.path.join(box, 'slow.py'), os.path.join(box, 'mark')
        with open(slow, 'w') as f:
            f.write('import os, sys, time\ntime.sleep(3)\n'
                    f'open({mark!r}, "w").write(f"{{os.getsid(0) == os.getpid()}} {{sys.argv[1]}}")\n')
        cq = guard.load_cq()
        with unittest.mock.patch.object(cq, 'WIPE', slow):
            start = time.monotonic()
            cq.start_sweep()
            took = time.monotonic() - start
        self.assertLess(took, 2)
        self.assertFalse(os.path.exists(mark))
        self.assertEqual(wait_for(mark), 'True sweep')


if __name__ == '__main__':
    unittest.main()
