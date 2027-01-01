#!/usr/bin/env python3
"""R9: no repo copy is deleted, and the large ones are listed. Each test builds tiny real repos in a sandbox."""
import os, shutil, subprocess, tempfile, time, types, unittest
from unittest import mock

import testkit  # noqa: F401  (test settings for the guard)
import wipe_copies

SID = '11111111-2222-3333-4444-555555555555'


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)


def git(at, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t',
               GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t')
    done = subprocess.run(['git', '-c', 'init.defaultBranch=main', '-c', 'protocol.file.allow=always', '-C', at, *args],
                          env=env, capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(f'git {args}: {done.stderr}')
    return done.stdout.strip()


def commit(at, name, text, message='c'):
    write(os.path.join(at, name), text)
    git(at, 'add', '-f', name)
    git(at, 'commit', '-qm', message)


class Listed(unittest.TestCase):
    def setUp(self):
        self.box = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.box)
        self.assertFalse(self.box.startswith('/private/tmp'))
        self.home, self.temp = os.path.join(self.box, 'home'), os.path.join(self.box, 'temp')
        self.original = os.path.join(self.home, 'proj')
        pad = os.path.join(self.temp, '-p', SID, 'scratchpad')
        os.makedirs(self.original)
        os.makedirs(pad)
        git(self.original, 'init', '-q')
        commit(self.original, 'a.txt', 'one\n')
        self.copies = [os.path.join(pad, 'clone'), os.path.join(self.original, 'docs', 'work', 'task', 'clone')]
        for copy in self.copies:
            git(self.box, 'clone', '-q', self.original, copy)
        self.world = types.SimpleNamespace(temp=self.temp, projects=[self.original], here=None)

    def find(self, large=1):
        with mock.patch.object(wipe_copies, 'LARGE', large, create=True):
            items, kept = wipe_copies.find(self.world)
        return items, {one.path: one for one in kept}

    def test_r9_a_clean_pushed_copy_is_never_an_item(self):
        self.assertEqual(self.find()[0], [])

    def test_r9_a_large_copy_is_listed_with_its_size(self):
        _, kept = self.find()
        self.assertEqual(sorted(kept), sorted(self.copies))
        for copy in self.copies:
            self.assertGreater(kept[copy].size, 0)
            self.assertIn('repo copy', kept[copy].why)

    def test_r9_a_small_copy_is_not_listed(self):
        self.assertEqual(self.find(large=10**9), ([], {}))

    def test_r9_a_bare_copy_is_listed(self):
        bare = os.path.join(os.path.dirname(self.copies[0]), 'bare.git')
        git(self.box, 'clone', '-q', '--bare', self.original, bare)
        self.assertIn(bare, self.find()[1])

    def test_r9_the_finder_runs_no_program_so_no_hook_filter_or_fsmonitor(self):
        with mock.patch('subprocess.Popen', side_effect=AssertionError('a program was started')) as started:
            self.find()
        started.assert_not_called()

    def test_r9_a_search_out_of_time_says_so(self):
        self.world.until = lambda phase: time.monotonic() - 1
        items, kept = self.find()
        self.assertEqual(items, [])
        self.assertEqual(kept[self.temp].why, wipe_copies.LATE)


if __name__ == '__main__':
    unittest.main()
