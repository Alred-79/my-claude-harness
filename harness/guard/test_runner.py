"""The runner in tests.py, on a copy of it beside throwaway test files."""
import os, shutil, subprocess, sys, tempfile, textwrap, unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def case(body, name='Area'):
    return f'import os, time, unittest\nclass {name}(unittest.TestCase):\n' + textwrap.indent(textwrap.dedent(body), '    ')


PASSES = 'def test_one(self): pass\n'


class Runner(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        shutil.copy(os.path.join(HERE, 'tests.py'), self.dir)

    def put(self, name, text):
        with open(os.path.join(self.dir, name), 'w') as f:
            f.write(text)

    def run_them(self, *args):
        r = subprocess.run([sys.executable, os.path.join(self.dir, 'tests.py'), *args], capture_output=True, text=True,
                           timeout=120)
        return r.returncode, r.stdout + r.stderr

    def test_every_test_file_runs_and_the_totals_add_up(self):
        self.put('test_a.py', case(PASSES + 'def test_two(self): self.skipTest("x")\n'))
        self.put('test_b.py', case(PASSES))
        code, out = self.run_them()
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r'ok +test_a +2 run, 0 failed, 0 errors, 1 skipped')
        self.assertRegex(out, r'ok +test_b +1 run, 0 failed, 0 errors, 0 skipped')
        self.assertRegex(out, r'Total: 3 run, 0 failed, 0 errors, 1 skipped, [\d.]+s wall')

    def test_a_failure_and_an_error_show_and_exit_non_zero(self):
        self.put('test_a.py', case('def test_f(self): self.fail("told you")\ndef test_e(self): raise KeyError("boom")\n'))
        self.put('test_b.py', case(PASSES))
        code, out = self.run_them()
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r'FAIL +test_a +2 run, 1 failed, 1 errors')
        self.assertIn('told you', out)
        self.assertRegex(out, r'Total: 3 run, 1 failed, 1 errors')

    def test_a_file_that_crashes_fails_the_run(self):
        for crash in ('import nothing_of_that_name\n', case('def test_x(self): os._exit(0)\n')):
            with self.subTest(crash=crash):
                self.put('test_a.py', crash)
                code, out = self.run_them()
                self.assertEqual(code, 1, out)
                self.assertRegex(out, r'FAIL +test_a +crashed')

    def test_a_file_with_no_tests_fails_the_run(self):
        self.put('test_a.py', 'import unittest\n')
        self.put('test_b.py', case(PASSES))
        code, out = self.run_them()
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r'FAIL +test_a +ran no tests')

    def test_one_area_runs_on_its_own(self):
        self.put('test_a.py', case(PASSES + 'def test_two(self): pass\n', 'Alpha'))
        self.put('test_b.py', case('def test_f(self): self.fail()\n', 'Beta'))
        for args, ran in ((('a',), 2), (('test_a',), 2), (('Alpha',), 2), (('Alpha.test_one',), 1),
                          (('test_a.Alpha.test_two',), 1)):
            with self.subTest(args=args):
                code, out = self.run_them(*args)
                self.assertEqual(code, 0, out)
                self.assertIn(f'Total: {ran} run,', out)
                self.assertNotIn('test_b', out)

    def test_a_name_that_matches_nothing_is_an_error(self):
        self.put('test_a.py', case(PASSES))
        for name in ('Nope', 'Area.test_nope'):
            with self.subTest(name=name):
                code, out = self.run_them(name)
                self.assertNotEqual(code, 0, out)

    def test_files_run_side_by_side(self):
        body = '''
        def test_meet(self):
            here = os.path.dirname(os.path.abspath(__file__))
            open(os.path.join(here, '{mine}'), 'w').close()
            end = time.time() + 20
            while not os.path.exists(os.path.join(here, '{other}')):
                self.assertLess(time.time(), end, 'the other file never started')
                time.sleep(0.02)
        '''
        self.put('test_a.py', case(body.format(mine='a', other='b')))
        self.put('test_b.py', case(body.format(mine='b', other='a')))
        code, out = self.run_them('-j', '2')
        self.assertEqual(code, 0, out)

    def test_each_file_gets_a_state_folder_of_its_own(self):
        body = '''
        def test_state(self):
            state = os.environ['CLAUDE_GUARD_STATE']
            self.assertEqual(os.listdir(state), [])
            open(os.path.join(state, 'mine'), 'w').close()
            self.assertEqual(os.environ['CLAUDE_GUARD_PS'], os.devnull)
        '''
        self.put('test_a.py', case(body))
        self.put('test_b.py', case(body))
        code, out = self.run_them('-j', '1')
        self.assertEqual(code, 0, out)

    def test_a_slow_file_runs_in_parts_and_each_test_runs_once(self):
        note = 'def test_{n}(self): open(os.path.join(os.path.dirname(__file__), f"ran-{n}-{{os.getpid()}}"), "w").close()\n'
        self.put('test_record.py', case(''.join(note.format(n=n) for n in range(9))))
        code, out = self.run_them()
        self.assertEqual(code, 0, out)
        ran = [f.split('-')[1:] for f in os.listdir(self.dir) if f.startswith('ran-')]
        self.assertEqual(sorted(n for n, _ in ran), [str(n) for n in range(9)])
        self.assertEqual(len({pid for _, pid in ran}), 4)
        self.assertIn('test_record 4/4', out)
        self.assertRegex(out, r'Total: 9 run, .*\(1 files, ')

    def test_a_failure_in_one_part_fails_the_run_and_a_picked_test_is_not_split(self):
        self.put('test_record.py', case(''.join(f'def test_{n}(self): pass\n' for n in range(8))
                                        + 'def test_z(self): self.fail("told you")\n'))
        code, out = self.run_them()
        self.assertEqual(code, 1, out)
        self.assertIn('FAILED: test_record', out)
        self.assertRegex(out, r'Total: 9 run, 1 failed')
        code, out = self.run_them('Area.test_0')
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r'Total: 1 run,')
        self.assertNotIn('1/4', out)


if __name__ == '__main__':
    unittest.main()
