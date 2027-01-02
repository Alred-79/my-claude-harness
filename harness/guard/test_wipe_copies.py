"""R6 of docs/specs/wipe.md: spare repo copies. Every fixture is a tiny real git repo in a folder of its own."""
import os, shutil, subprocess, sys, tempfile, time, unittest, unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wipe, wipe_copies

WORK = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
FIXTURES = os.path.join(WORK, 'fx')
DAY = 86400
ENV = dict({k: v for k, v in os.environ.items() if not k.startswith('GIT_')}, GIT_CONFIG_GLOBAL=os.devnull,
           GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t', GIT_COMMITTER_NAME='t',
           GIT_COMMITTER_EMAIL='t')


def git(at, *args):
    return subprocess.run(['git', '-C', at, *args], env=ENV, check=True, capture_output=True, text=True).stdout


def write(path, text='x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)
    return path


class Copies(unittest.TestCase):
    def setUp(self):
        if os.path.basename(os.path.dirname(WORK)) == 'work':
            os.makedirs(FIXTURES, exist_ok=True)
        base = FIXTURES if os.path.isdir(FIXTURES) else '/var/tmp'
        self.box = os.path.realpath(tempfile.mkdtemp(dir=base))
        self.addCleanup(self.drop)
        self.home, self.temp, self.state = (os.path.join(self.box, n) for n in ('home', 'temp', 'state'))
        for folder in (self.home, self.temp, self.state):
            os.makedirs(folder)
        platform = unittest.mock.patch.object(wipe.sys, 'platform', 'darwin')
        platform.start()
        self.addCleanup(platform.stop)
        self.original = self.repo(os.path.join(self.home, 'code', 'app'))
        self.copy = self.clone(os.path.join(self.original, 'docs', 'work', 't1', 'copy'))

    def drop(self):
        subprocess.run(['/bin/chmod', '-R', 'u+rwx', self.box], check=False)
        shutil.rmtree(self.box)

    def repo(self, path, text='one\n'):
        write(os.path.join(path, 'a.txt'), text)
        write(os.path.join(path, '.gitignore'), '*.log\nnode_modules\n')
        git(path, 'init', '-q', '-b', 'main')
        git(path, 'add', 'a.txt', '.gitignore')
        git(path, 'commit', '-q', '-m', 'first')
        return path

    def clone(self, to, source=None):
        os.makedirs(os.path.dirname(to), exist_ok=True)
        git(self.box, 'clone', '-q', source or self.original, to)
        return to

    def world(self, later=2 * DAY, run=subprocess.run):
        return wipe.World(home=self.home, temp=self.temp, state=self.state,
                          config=os.path.join(self.home, '.claude'), now=time.time() + later, run=run,
                          processes=lambda: [], crontab=lambda: '', jobs=lambda: [])

    def item(self, path=None):
        path = path or self.copy
        return wipe.Item('copy', path, 1, 'spare copy', self.home, None)

    def why(self, path=None, **more):
        return wipe_copies.check(self.world(**more), self.item(path))

    def keeps(self, words, path=None):
        why = self.why(path)
        self.assertIsNotNone(why)
        self.assertIn(words, why)

    def c(self, *parts):
        return os.path.join(self.copy, *parts)

    # --- what qualifies

    def test_r6_a_day_old_copy_in_a_task_folder_is_found(self):
        items, kept, asks = wipe_copies.find(self.world())
        self.assertEqual([(i.kind, i.path, i.root) for i in items], [('copy', self.copy, self.home)])
        self.assertEqual((kept, asks), ([], []))
        self.assertEqual(items[0].extra, {'original': self.original})
        self.assertGreater(items[0].size, 0)

    def test_r6_a_copy_in_a_scratchpad_is_found(self):
        pad = self.clone(os.path.join(self.temp, 'p', 's', 'scratchpad', 'c'))
        items = wipe_copies.find(self.world())[0]
        self.assertIn((pad, self.temp), [(i.path, i.root) for i in items])

    def test_r6_a_repo_elsewhere_is_not_a_copy(self):
        other = self.clone(os.path.join(self.home, 'code', 'other'))
        self.keeps('not where agents work', other)
        self.keeps('not where agents work', self.original)

    def test_r6_a_change_within_a_day_keeps(self):
        self.assertEqual(self.why(later=3600), 'changed lately')

    def test_r6_a_copy_without_shared_history_keeps(self):
        shutil.rmtree(self.copy)
        self.repo(self.copy, 'another history\n')
        self.keeps('no original')

    def test_r6_a_copy_whose_only_original_is_a_copy_keeps(self):
        second = self.clone(os.path.join(self.original, 'docs', 'work', 't2', 'c'), self.copy)
        git(second, 'commit', '-q', '--allow-empty', '-m', 'only here')
        shutil.move(self.original + '/.git', self.box + '/gone')
        write(os.path.join(self.original, 'package.json'), '{}')   # still a project the walk knows
        self.keeps('no original', second)

    # --- keep cases

    def test_r6_a_linked_worktree_keeps(self):
        tree = os.path.join(self.original, 'docs', 'work', 't2', 'tree')
        git(self.original, 'worktree', 'add', '-q', tree)
        self.keeps('linked worktree', tree)
        kept = wipe_copies.find(self.world())[1]
        self.assertIn(tree, [k.path for k in kept])

    def test_r6_a_copy_with_worktrees_of_its_own_keeps(self):
        git(self.copy, 'worktree', 'add', '-q', os.path.join(self.box, 'tree'))
        self.keeps('has worktrees')

    def test_r6_a_borrowed_copy_keeps(self):
        git(self.box, 'clone', '-q', '--shared', self.copy, os.path.join(self.home, 'code', 'borrower'))
        self.keeps('borrows')

    def test_r6_a_copy_that_borrows_keeps(self):
        write(self.c('.git', 'objects', 'info', 'alternates'), os.path.join(self.original, '.git', 'objects') + '\n')
        self.keeps('borrows')

    def test_r6_a_nested_repo_keeps(self):
        self.repo(self.c('lib', 'inner'))
        self.keeps('a repo is inside')

    def test_r6_a_nested_bare_repo_keeps(self):
        git(self.box, 'init', '-q', '--bare', self.c('inner.git'))
        self.keeps('a repo is inside')

    def test_r6_a_submodule_keeps(self):
        write(self.c('.git', 'modules', 'm', 'HEAD'))
        self.keeps('submodule')

    def test_r6_other_version_control_keeps(self):
        for mark in ('.hg', '.jj', '.svn', '.bzr', '.sl', '_darcs', '.pijul', '.fslckout', '_FOSSIL_', 'CVS'):
            path = write(self.c('sub', mark))
            self.keeps('a repo is inside')
            os.remove(path)

    def test_r6_a_partial_clone_keeps(self):
        git(self.copy, 'config', 'remote.origin.promisor', 'true')
        self.keeps('config sets remote.origin.promisor')

    def test_r6_a_config_that_could_run_code_keeps_and_runs_nothing(self):
        git(self.copy, 'config', 'core.fsmonitor', 'touch ' + os.path.join(self.box, 'ran'))
        self.keeps('config sets core.fsmonitor')
        self.assertFalse(os.path.exists(os.path.join(self.box, 'ran')))

    def test_r6_a_special_file_keeps(self):
        os.mkfifo(self.c('pipe'))
        self.keeps('special file')

    def test_r6_an_unreadable_part_keeps(self):
        os.mkdir(self.c('shut'), 0o000)
        self.keeps('permission')

    def test_r6_a_cloud_placeholder_keeps(self):
        write(self.c('cloud'), 'x' * 4242)
        with self.cloudy():
            self.keeps('cloud placeholder')

    def test_r6_a_task_folder_with_an_undo_script_keeps(self):
        write(os.path.join(self.copy, '..', 'undo.sh'))
        self.keeps('undo')

    def test_r6_a_wipe_keep_file_keeps(self):
        write(self.c('.wipe-keep'))
        self.keeps('.wipe-keep')

    def test_r6_an_original_only_in_the_cloud_is_never_read(self):
        write(os.path.join(self.original, '.git', 'cloud'), 'x' * 4242)
        with self.cloudy():
            self.keeps('no original')

    def cloudy(self):
        """A file of 4242 bytes stands for a cloud placeholder."""
        return unittest.mock.patch.object(wipe, 'dataless', lambda s: s.st_size == 4242)

    def test_r18_a_placeholder_alternates_of_another_repo_is_never_read(self):
        other = self.repo(os.path.join(self.home, 'code', 'other'), 'other\n')
        write(os.path.join(other, '.git', 'objects', 'info', 'alternates'), '#' * 4241 + '\n')
        with self.cloudy():
            self.keeps('cloud placeholder')

    def test_r18_a_placeholder_git_file_of_another_repo_is_never_read(self):
        write(os.path.join(self.home, 'code', 'linked', '.git'), 'gitdir: '.ljust(4242, 'x'))
        with self.cloudy():
            self.keeps('cloud placeholder')

    def test_r18_an_original_that_borrows_a_placeholder_is_never_read(self):
        store = os.path.join(self.box, 'store')
        git(self.box, 'init', '-q', '--bare', store)
        write(os.path.join(store, 'objects', 'cloud'), 'x' * 4242)
        write(os.path.join(self.original, '.git', 'objects', 'info', 'alternates'),
              os.path.join(store, 'objects') + '\n')
        with self.cloudy():
            self.keeps('no original')

    def test_r18_an_original_with_a_link_to_a_placeholder_is_never_read(self):
        write(os.path.join(self.box, 'elsewhere', 'cloud'), 'x' * 4242)
        os.symlink(os.path.join(self.box, 'elsewhere'), os.path.join(self.original, '.git', 'linked'))
        with self.cloudy():
            self.keeps('no original')

    def test_r18_a_placeholder_in_an_outer_repo_is_never_read(self):
        outer = self.repo(os.path.join(self.temp, 'p', 's', 'scratchpad', 'outer'), 'other\n')
        inner = self.clone(os.path.join(outer, 'inner'))
        write(os.path.join(outer, '.git', 'cloud'), 'x' * 4242)
        with self.cloudy():
            self.keeps('cloud placeholder', inner)

    def test_r6_a_failing_git_keeps(self):
        def broken(*args, **kwargs):
            raise OSError('no git')
        self.assertIn('not checked', self.why(run=broken))

    def test_r6_a_copy_an_outer_repo_tracks_keeps(self):
        git(self.original, 'add', 'docs/work/t1/copy')   # a gitlink, as a submodule with its own .git
        self.keeps('outer repo tracks it')

    def test_r6_a_scratchpad_copy_an_outer_repo_tracks_keeps(self):
        outer = self.repo(os.path.join(self.temp, 'p', 's', 'scratchpad', 'outer'))
        inner = self.clone(os.path.join(outer, 'inner'))
        git(outer, 'add', 'inner')
        self.keeps('outer repo tracks it', inner)


if __name__ == '__main__':
    unittest.main()
