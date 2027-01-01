"""The core of /wipe. Everything runs on fixtures in a sandbox: no real folder, tool or wipe."""
import contextlib, io, json, os, shlex, shutil, sys, tempfile, time, unittest, unittest.mock, warnings

import testkit
import burst, cleanup, wipe

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = '/var/tmp' if os.path.realpath(tempfile.gettempdir()).startswith('/private/tmp') else None


def write(path, text='x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)
    return path


def read(path):
    with open(path) as f:
        return f.read()


def tree(root):
    """Every path below `root` with its size and time, to show that nothing changed."""
    found = []
    for at, folders, files in os.walk(root):
        for name in folders + files:
            path = os.path.join(at, name)
            s = os.lstat(path)
            found.append((path, s.st_size, s.st_mtime_ns))
    return sorted(found)


def finder(*items, kept=()):
    return lambda world: (list(items), list(kept))


class Box(unittest.TestCase):
    def setUp(self):
        self.box = os.path.realpath(tempfile.mkdtemp(dir=BASE))
        self.addCleanup(shutil.rmtree, self.box, True)
        self.home, self.temp, self.state = (os.path.join(self.box, n) for n in ('home', 'temp', 'state'))
        for folder in (self.home, self.temp, self.state):
            os.makedirs(folder)
        self.ran = []
        with contextlib.suppress(OSError):
            shutil.rmtree(cleanup.home())
        self.world = wipe.World(home=self.home, temp=self.temp, state=self.state,
                                config=os.path.join(self.home, '.claude'), temps=(self.temp,), projects=(), here=None,
                                run=self.run_command, crontab=lambda: '', now=time.time())

    def run_command(self, argv, **kwargs):
        self.ran.append(argv)
        return unittest.mock.Mock(returncode=0)

    def install(self, *parts):
        """An install in the temp root, the only place a thing is deleted."""
        path = os.path.join(self.temp, *(parts or ('project', 'sid', 'node_modules')))
        write(os.path.join(path, 'pkg', 'index.js'), 'a' * 100)
        return path

    def item(self, path, kind='temp',still=lambda: None, command=None, size=100):
        return wipe.Item(kind, path, size, 'rebuildable', still, command)

    def wipe(self, *items, kept=()):
        return wipe.run_wipe(self.world, [finder(*items, kept=kept)], wipe.token(self.world))

    def log(self):
        try:
            return [json.loads(line) for line in read(cleanup.home('log')).splitlines()]
        except FileNotFoundError:
            return []


class Delete(Box):
    def test_r5_an_offered_install_is_removed(self):
        path = self.install()
        self.wipe(self.item(path))
        self.assertFalse(os.path.lexists(path))
        self.assertTrue(os.path.isdir(os.path.dirname(path)))
        self.assertEqual([], os.listdir(os.path.join(self.temp, cleanup.TRASH)))

    def test_r5_nothing_outside_the_roots_is_touched(self):
        outside = os.path.join(self.box, 'other', 'node_modules')
        write(os.path.join(outside, 'a'))
        sneaky = os.path.join(self.temp, 'project', '..', '..', 'other', 'node_modules')
        report = self.wipe(self.item(outside), self.item(sneaky), self.item(self.home, 'cache'),
                           self.item(outside, 'cache', command=(['clean'], {})))
        self.assertTrue(os.path.exists(os.path.join(outside, 'a')))
        self.assertTrue(os.path.isdir(self.home))
        self.assertEqual([], self.ran)
        self.assertIn('not inside', report)

    def test_r5_a_symlink_on_the_way_is_not_followed(self):
        real = os.path.join(self.box, 'elsewhere')
        write(os.path.join(real, 'node_modules', 'a'))
        os.symlink(real, os.path.join(self.temp, 'link'))
        self.wipe(self.item(os.path.join(self.temp, 'link', 'node_modules')))
        self.assertTrue(os.path.exists(os.path.join(real, 'node_modules', 'a')))

    def test_r5_an_item_that_is_a_symlink_stays_and_so_does_its_target(self):
        real = os.path.join(self.box, 'elsewhere')
        write(os.path.join(real, 'a'))
        os.makedirs(os.path.join(self.temp, 'project'))
        link = os.path.join(self.temp, 'project', 'node_modules')
        os.symlink(real, link)
        self.wipe(self.item(link))
        self.assertTrue(os.path.islink(link))
        self.assertTrue(os.path.exists(os.path.join(real, 'a')))

    def test_r5_a_symlink_inside_an_item_is_removed_without_its_target(self):
        real = os.path.join(self.box, 'elsewhere')
        write(os.path.join(real, 'a'))
        path = self.install()
        os.symlink(real, os.path.join(path, 'out'))
        self.wipe(self.item(path))
        self.assertFalse(os.path.lexists(path))
        self.assertTrue(os.path.exists(os.path.join(real, 'a')))

    def test_r5_a_kind_only_takes_its_own_places(self):
        source = write(os.path.join(self.home, 'code', 'app', 'src', 'main.py'))
        loose = write(os.path.join(self.temp, 'project', 'f'))
        repo = write(os.path.join(self.home, 'code', 'repo', 'f'))
        self.wipe(self.item(os.path.dirname(source), 'install'), self.item(os.path.dirname(source), 'temp'),
                  self.item(os.path.dirname(loose), 'temp'), self.item(os.path.dirname(repo), 'copy'),
                  self.item(os.path.dirname(repo), 'other'))
        for path in (source, loose, repo):
            self.assertTrue(os.path.exists(path), path)

    def test_r5_temp_items_are_removed(self):
        chat = os.path.join(self.temp, 'project', 'sid')
        write(os.path.join(chat, 'a'))
        one = write(os.path.join(self.temp, 'project', 'other', 'big.log'))
        self.wipe(self.item(chat, 'temp'), self.item(one, 'temp'))
        self.assertFalse(os.path.lexists(chat))
        self.assertFalse(os.path.lexists(one))

    def test_r9_a_copy_item_is_never_deleted(self):
        paths = (os.path.join(self.temp, 'project', 'sid', 'clone'),
                 os.path.join(self.home, 'code', 'docs', 'work', 'task', 'clone'))
        for path in paths:
            write(os.path.join(path, 'a'))
        self.wipe(*[self.item(path, 'copy') for path in paths])
        for path in paths:
            self.assertTrue(os.path.exists(os.path.join(path, 'a')), path)

    def test_r9_a_temp_item_that_holds_a_repo_stays(self):
        bare = ('HEAD', 'objects/x', 'refs/x')
        cases = [(f'deep/{mark}/x',) for mark in ('.git', '.hg', '.jj', '.svn', '.bzr', '.GIT')]
        cases += [('deep/.git',), bare, tuple('deep/er/' + name for name in bare)]
        for number, files in enumerate(cases):
            with self.subTest(files=files):
                path = os.path.join(self.temp, 'project', f'sid{number}')
                for name in files:
                    write(os.path.join(path, name))
                report = self.wipe(self.item(path, 'temp'))
                self.assertTrue(os.path.exists(os.path.join(path, files[0])))
                self.assertIn('repo', report)

    def test_r9_a_temp_item_that_is_a_repo_folder_stays(self):
        path = os.path.join(self.temp, 'project', 'sid', '.git')
        write(os.path.join(path, 'config'))
        self.wipe(self.item(path, 'temp'))
        self.assertTrue(os.path.exists(os.path.join(path, 'config')))

    def test_r9_a_temp_item_with_only_part_of_a_bare_repo_goes(self):
        path = os.path.join(self.temp, 'project', 'sid')
        write(os.path.join(path, 'objects', 'x'))
        write(os.path.join(path, 'refs', 'x'))
        self.wipe(self.item(path, 'temp'))
        self.assertFalse(os.path.lexists(path))

    def test_r5_odd_names_are_removed_as_they_are(self):
        paths = [self.install(name, 'node_modules') for name in ('a b', 'two\nlines', '-rf')]
        bystander = write(os.path.join(self.temp, 'a', 'f'))
        report = self.wipe(*[self.item(p) for p in paths])
        self.assertEqual([False] * 3, [os.path.lexists(p) for p in paths])
        self.assertTrue(os.path.exists(bystander))
        self.assertLessEqual(len(report.splitlines()), 18)

    def test_r6_r7_a_cache_or_project_install_a_finder_offers_stays_and_no_command_runs(self):
        cache, modules = os.path.join(self.home, '.npm'), os.path.join(self.home, 'code', 'app', 'node_modules')
        for path in (cache, modules):
            write(os.path.join(path, 'a'))
        report = self.wipe(self.item(cache, 'cache'), self.item(modules, 'install'),
                           self.item(cache, 'cache', command=(['npm', 'cache', 'clean'], {'X': '1'})))
        for path in (cache, modules):
            self.assertTrue(os.path.exists(os.path.join(path, 'a')), path)
        self.assertEqual([], self.ran)
        self.assertEqual([], self.log())
        self.assertIn(wipe.NOT_DELETED, report)

    def test_r6_a_temp_item_with_a_command_stays_and_the_command_is_not_run(self):
        path = self.install()
        report = self.wipe(self.item(path, command=(['npm', 'cache', 'clean'], {})))
        self.assertTrue(os.path.exists(path))
        self.assertEqual([], self.ran)
        self.assertIn(wipe.NOT_DELETED, report)


class Never(Box):
    def stays(self, path, kind='install'):
        write(os.path.join(path, 'data'))
        if kind != 'temp':   # its own rule keeps it, not only that /wipe deletes no such kind
            self.assertIsNotNone(wipe.refused(self.world, kind, path), path)
        self.wipe(self.item(path, kind), self.item(path, kind, command=(['clean'], {})))
        self.assertTrue(os.path.exists(os.path.join(path, 'data')), path)
        self.assertEqual([], self.ran)

    def test_r10_a_wipe_keep_file_above_keeps_all_in_the_folder(self):
        write(os.path.join(self.home, 'code', '.wipe-keep'))
        self.stays(os.path.join(self.home, 'code', 'app', 'node_modules'))
        write(os.path.join(self.temp, 'project', '.wipe-keep'))
        self.stays(self.install(), 'temp')

    def test_r10_a_wipe_keep_file_inside_keeps_the_item(self):
        path = self.install()
        write(os.path.join(path, 'deep', '.wipe-keep'))
        self.stays(path, 'temp')

    def test_r10_backups_and_claude_folders_stay(self):
        self.stays(os.path.join(self.home, 'code', 'Backups', 'node_modules'))
        self.stays(os.path.join(self.home, '.claude', 'x', 'node_modules'))
        holds = os.path.join(self.temp, 'project', 'sid')
        write(os.path.join(holds, 'backups', 'a'))
        self.stays(holds, 'temp')

    def test_r10_an_install_that_holds_an_ssh_or_claude_folder_stays(self):
        for i, name in enumerate(('.ssh', '.SSH', '.claude', '.Claude')):
            path = self.install(f'p{i}', 'node_modules')
            key = write(os.path.join(path, 'pkg', 'deep', name, 'key'))
            self.stays(path, 'temp')
            self.assertTrue(os.path.exists(os.path.join(path, 'pkg', 'deep', name, 'key')), key)

    def test_r10_cloud_media_credentials_and_browser_data_stay(self):
        for parts in (('Library', 'CloudStorage', 'OneDrive-x', 'p', 'node_modules'), ('OneDrive', 'p', 'node_modules'),
                      ('Library', 'Mobile Documents', 'p', 'node_modules'), ('Pictures', 'p', 'node_modules'),
                      ('Library', 'Application Support', 'p', 'node_modules'), ('.ssh', 'p', 'node_modules'),
                      ('.m2', 'repository'), ('.cache', 'huggingface', 'hub')):
            self.stays(os.path.join(self.home, *parts), 'cache' if parts[0] in ('.m2', '.cache') else 'install')

    def test_r10_a_folder_that_holds_a_protected_one_stays(self):
        path = os.path.join(self.home, '.cache')
        write(os.path.join(path, 'torch', 'data'))
        self.assertIsNotNone(wipe.refused(self.world, 'cache', path))
        self.wipe(self.item(path, 'cache'))
        self.assertTrue(os.path.exists(os.path.join(path, 'torch', 'data')))

    def test_r10_documents_stay_when_icloud_syncs_them(self):
        os.makedirs(os.path.join(self.home, 'Library', 'Mobile Documents', 'com~apple~CloudDocs', 'Documents'))
        self.stays(os.path.join(self.home, 'Documents', 'app', 'node_modules'))

    def test_r10_the_case_of_a_name_does_not_open_a_synced_folder(self):
        os.makedirs(os.path.join(self.home, 'Library', 'Mobile Documents', 'com~apple~CloudDocs', 'Documents'))
        self.stays(os.path.join(self.home, 'documents', 'app', 'node_modules'))

    def test_r10_unsynced_documents_projects_are_kept_only_for_their_kind(self):
        path = os.path.join(self.home, 'Documents', 'app', 'node_modules')
        write(os.path.join(path, 'data'))
        self.assertIsNone(wipe.refused(self.world, 'install', path))
        self.assertIn(wipe.NOT_DELETED, self.wipe(self.item(path, 'install')))
        self.assertTrue(os.path.exists(os.path.join(path, 'data')))

    def test_r10_the_guard_state_and_config_folder_stay(self):
        self.world.state = os.path.join(self.home, 'h', 'state')
        self.world.config = os.path.join(self.home, 'h', 'config')
        self.stays(os.path.join(self.world.state, 'node_modules'))
        self.stays(os.path.join(self.world.config, 'node_modules'))
        self.stays(os.path.join(self.home, 'h'), 'cache')

    def test_r10_a_plain_folder_directly_in_home_stays(self):
        self.stays(os.path.join(self.home, 'stuff'), 'cache')


class Again(Box):
    def test_r11_the_finder_is_asked_right_before_the_delete(self):
        path = self.install()
        report = self.wipe(self.item(path, still=lambda: 'its tool is running'))
        self.assertTrue(os.path.exists(path))
        self.assertIn('its tool is running', report)

    def test_r11_a_thing_changed_between_scan_and_delete_stays(self):
        path = self.install()

        def edit():
            write(os.path.join(path, 'pkg', 'index.js'), 'edited')
        report = self.wipe(self.item(path, still=edit))
        self.assertEqual('edited', read(os.path.join(path, 'pkg', 'index.js')))
        self.assertIn('changed', report)

    def test_r11_a_change_between_the_check_and_the_move_is_put_back(self):
        path = self.install()
        rename = os.rename

        def late(src, dst, **kwargs):
            if src == 'node_modules':
                write(os.path.join(path, 'new'), 'new')
            return rename(src, dst, **kwargs)
        with unittest.mock.patch('os.rename', late):
            report = self.wipe(self.item(path))
        self.assertEqual('new', read(os.path.join(path, 'new')))
        self.assertIn('changed', report)
        self.assertEqual([], os.listdir(os.path.join(self.temp, cleanup.TRASH)))

    def test_r11_one_failure_does_not_stop_the_rest(self):
        first, second = self.install('a', 'node_modules'), self.install('b', 'node_modules')

        def broken():
            raise RuntimeError('boom')
        report = self.wipe(self.item(first, still=broken, size=500), self.item(second))
        self.assertTrue(os.path.exists(first))
        self.assertFalse(os.path.lexists(second))
        self.assertIn('RuntimeError', report)

    def test_r11_a_failing_delete_or_finder_does_not_stop_the_rest(self):
        first, path = self.install('a', 'node_modules'), self.install('b', 'node_modules')
        rename = os.rename

        def failing(src, dst, **kwargs):
            if src == 'node_modules' and os.fstat(kwargs['src_dir_fd']).st_ino == os.stat(os.path.dirname(first)).st_ino:
                raise OSError('no')
            return rename(src, dst, **kwargs)

        def dead(world):
            raise ValueError('bad')
        with unittest.mock.patch('os.rename', failing):
            report = wipe.run_wipe(self.world, [dead, finder(self.item(first, size=500), self.item(path))],
                                   wipe.token(self.world))
        self.assertTrue(os.path.exists(first))
        self.assertFalse(os.path.lexists(path))
        self.assertIn('ValueError', report)
        self.assertIn('OSError', report)

    def test_r11_only_one_wipe_runs_at_a_time(self):
        path = self.install()
        with wipe.lock(self.world) as mine:
            self.assertTrue(mine)
            report = self.wipe(self.item(path))
        self.assertTrue(os.path.exists(path))
        self.assertIn('already running', report)

    def test_r11_a_second_wipe_leaves_the_report_of_the_first_alone(self):
        path = self.install()
        wipe.write_report(self.world, 'first')
        secret = wipe.token(self.world)
        with wipe.lock(self.world):
            code = wipe.main(['run'], world=self.world, finders=[finder(self.item(path))], stdin=io.StringIO(secret))
        self.assertEqual(wipe.LOCKED, code)
        self.assertEqual('first', wipe.take(self.world))
        self.assertTrue(os.path.exists(path))

    def test_r11_an_item_a_finder_got_wrong_does_not_stop_the_rest(self):
        path = self.install()
        self.wipe(self.item(None), self.item(path))
        self.assertFalse(os.path.lexists(path))

    def test_r11_what_a_killed_wipe_left_in_the_trash_goes(self):
        def trashed(root):
            bin_ = os.path.join(root, cleanup.TRASH)
            os.mkdir(bin_, 0o700)
            write(os.path.join(bin_, 'made', 'a'))
            s = os.stat(os.path.join(bin_, 'made'))
            left = os.path.join(bin_, f'{s.st_dev}-{s.st_ino}-1')
            os.rename(os.path.join(bin_, 'made'), left)
            return left, write(os.path.join(bin_, 'held-1', 'a'))

        (left, other), (at_home, _) = trashed(self.temp), trashed(self.home)
        self.wipe()
        self.assertFalse(os.path.lexists(left))
        self.assertTrue(os.path.exists(other))
        self.assertTrue(os.path.exists(at_home))   # only what is in the temp root is deleted


class Log(Box):
    def test_r12_each_delete_is_logged_before_it_happens(self):
        paths = self.install('a', 'node_modules'), self.install('b', 'modules')
        seen = {}
        rename = os.rename

        def spy(src, dst, **kwargs):
            if src in ('node_modules', 'modules'):
                seen[src] = [line['path'] for line in self.log()]
            return rename(src, dst, **kwargs)
        with unittest.mock.patch('os.rename', spy):
            self.wipe(*map(self.item, paths))
        for path in paths:
            self.assertIn(path, seen[os.path.basename(path)])

    def test_r12_without_a_log_nothing_is_deleted(self):
        path = self.install()
        os.makedirs(cleanup.home('log'))
        report = self.wipe(self.item(path))
        self.assertTrue(os.path.exists(path))
        self.assertIn('log', report)


class Report(Box):
    def test_r3_list_changes_nothing_and_runs_nothing(self):
        path, cache = self.install(), os.path.join(self.home, '.npm')
        write(os.path.join(cache, 'a'))
        checked = unittest.mock.Mock(return_value=None)
        before = tree(self.home), tree(self.temp)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = wipe.main(['list'], world=self.world, finders=[finder(
                self.item(path, size=2_000_000_000, still=checked),
                self.item(cache, 'cache', command=(['npm'], {}), size=1_000_000_000))])
        self.assertEqual(0, code)
        self.assertEqual(before, (tree(self.home), tree(self.temp)))
        self.assertEqual(['lock', 'plan'], sorted(os.listdir(os.path.join(self.state, 'wipe'))))
        self.assertEqual([], self.ran)
        self.assertEqual([], self.log())
        self.assertIn('Would remove 2.0 GB in all', out.getvalue())
        self.assertIn(f'1.0 GB ~/.npm: {wipe.NOT_DELETED}', out.getvalue())
        self.assertIn('Nothing was deleted', out.getvalue())

    def test_r3_the_command_line_list_counts_the_folder_it_was_run_in(self):
        with unittest.mock.patch.object(wipe.World, 'real', return_value=None) as real, \
                contextlib.redirect_stdout(io.StringIO()):
            wipe.main(['list'])
        real.assert_called_once_with(os.getcwd())

    def test_r13_the_report_is_short_and_says_what_went_and_what_stayed(self):
        paths = [self.install(f'p{n}', 'node_modules') for n in range(20)]
        kept = [wipe.Kept(os.path.join(self.home, f'k{n}'), n * 10**9, 'a chat may run') for n in range(30)]
        report = self.wipe(*[self.item(p, size=10**9) for p in paths], kept=kept)
        lines = report.splitlines()
        self.assertLessEqual(len(lines), 16)
        self.assertRegex(lines[0], r'Free space [\d.]+ GB before, [\d.]+ GB after')
        self.assertIn('temp: 20 removed, 20.0 GB', report)
        self.assertIn('29.0 GB ~/k29: a chat may run', report)
        self.assertNotIn(self.home, report)

    def listed(self, *items, kept=()):
        report = wipe.plan(self.world, [finder(*items, kept=kept)])
        return report, read(wipe.state(self.world, 'plan'))

    def test_r13_the_list_names_the_ten_biggest_and_writes_every_item_to_a_file(self):
        items = [self.item(self.install(f'p{n:02}', 'node_modules'), size=(n + 1) * 10**9) for n in range(12)]
        kept = [wipe.Kept(os.path.join(self.home, 'big'), 10**9, 'a chat may run'),
                wipe.Kept(os.path.join(self.home, 'small'), 10, 'a process uses it')]
        report, written = self.listed(*items, kept=kept)
        named = [line for line in report.splitlines() if line.endswith('/node_modules')]
        self.assertEqual(10, len(named))
        self.assertIn(items[11].path, named[0])
        self.assertIn(wipe.state(self.world, 'plan'), report)
        for n in range(12):
            self.assertIn(f'temp\t{n + 1}.0 GB\t{items[n].path}\trebuildable\n', written)
        self.assertIn('kept\t1.0 GB\t~/big\ta chat may run\n', written)
        self.assertNotIn('small', written)

    def test_r13_both_reports_point_to_the_cleanup_offer_in_one_line(self):
        done = self.wipe(self.item(self.install('p1', 'node_modules')))
        listed, _ = self.listed(self.item(self.install('p2', 'node_modules')))
        for report in (done, listed):
            lines = [line for line in report.splitlines() if 'cleanup.py' in line]
            self.assertEqual(1, len(lines), report)
            self.assertIn(f'python3 {shlex.quote(cleanup.__file__)} --list', lines[0])
            self.assertIn('yes', lines[0])

    def test_r6_a_store_to_prune_is_listed_and_not_in_the_total(self):
        store = os.path.join(self.home, 'Library', 'pnpm', 'store')
        write(os.path.join(store, 'a'))
        prune = self.item(store, 'cache', command=(['pnpm', 'store', 'prune'], {}), size=7 * 10**9)
        big = [self.item(self.install(f'p{n}', 'node_modules'), size=8 * 10**9) for n in range(10)]
        report, written = self.listed(prune, *big)
        self.assertIn('Would remove 80.0 GB in all', report)
        self.assertNotIn('cache:', report)
        self.assertIn(f'  7.0 GB ~/Library/pnpm/store: {wipe.NOT_DELETED}', report)
        self.assertIn(f'kept\t7.0 GB\t~/Library/pnpm/store\t{wipe.NOT_DELETED}\n', written)

    def test_r11_a_list_holds_the_lock_and_says_it_is_the_one_running(self):
        seen = []

        def find(world):
            seen.append(wipe.busy(world))
            return [], []
        wipe.plan(self.world, [find])
        self.assertEqual(['list'], seen)
        self.assertEqual('', wipe.busy(self.world))

    def test_r11_a_wipe_says_it_is_the_one_running(self):
        seen = []

        def find(world):
            seen.append(wipe.busy(world))
            return [], []
        wipe.run_wipe(self.world, [find], wipe.token(self.world))
        self.assertEqual(['wipe'], seen)

    def test_r11_no_list_runs_beside_a_wipe(self):
        scanned = unittest.mock.Mock(return_value=([], []))
        out = io.StringIO()
        with wipe.lock(self.world), contextlib.redirect_stdout(out):
            code = wipe.main(['list'], world=self.world, finders=[scanned])
            shown = wipe.main(['show'], world=self.world, finders=[scanned])
        self.assertEqual((wipe.LOCKED, wipe.LOCKED), (code, shown))
        self.assertIn('already running', out.getvalue())
        scanned.assert_not_called()
        self.assertEqual('', wipe.take(self.world))

    def test_r11_no_wipe_runs_beside_a_list(self):
        path = self.install()
        with wipe.lock(self.world, 'list'):
            report = self.wipe(self.item(path))
        self.assertIn('already running', report)
        self.assertTrue(os.path.exists(path))


class Projects(Box):
    def test_r7_a_recorded_git_folder_stands_for_its_repo(self):
        app, plain = os.path.join(self.home, 'app'), os.path.join(self.home, 'plain')
        os.makedirs(os.path.join(app, '.git'))
        os.makedirs(plain)
        write(os.path.join(self.state, 'projects'), ''.join(
            json.dumps(entry) + '\n' for entry in (os.path.join(app, '.git'), plain, app,
                                                   os.path.join(self.home, 'gone', '.git'))))
        with unittest.mock.patch.object(wipe.usage, 'STATE', self.state):
            self.assertEqual((app, plain), wipe.known_projects())


class Token(Box):
    def run_child(self, secret, *items):
        with contextlib.redirect_stderr(io.StringIO()):
            return wipe.main(['run'], world=self.world, finders=[finder(*items)], stdin=io.StringIO(secret))

    def test_r2_without_a_token_nothing_is_deleted(self):
        path = self.install()
        self.assertNotEqual(0, self.run_child('', self.item(path)))
        self.assertNotEqual(0, self.run_child('forged', self.item(path)))
        self.assertTrue(os.path.exists(path))

    def test_r2_an_imported_run_without_a_token_deletes_nothing(self):
        path = self.install()
        find = [finder(self.item(path))]
        for secret in ((), ('',), ('forged',)):
            with self.subTest(secret=secret):
                report = wipe.run_wipe(self.world, find, *secret)
                self.assertTrue(os.path.exists(path))
                self.assertIn('only a typed /wipe', report)
        secret = wipe.token(self.world)
        self.assertIn('/wipe done', wipe.run_wipe(self.world, find, secret))
        path = self.install()
        wipe.run_wipe(self.world, [finder(self.item(path))], secret)
        self.assertTrue(os.path.exists(path))

    def test_r2_a_token_works_once(self):
        path = self.install()
        secret = wipe.token(self.world)
        self.assertNotIn(secret, str(os.listdir(os.path.join(self.state, 'wipe'))))
        self.assertNotEqual(0, self.run_child('forged', self.item(path)))
        self.assertEqual(0, self.run_child(secret, self.item(path)))
        self.assertFalse(os.path.lexists(path))
        path = self.install()
        self.assertNotEqual(0, self.run_child(secret, self.item(path)))
        self.assertTrue(os.path.exists(path))

    def test_r2_an_old_token_is_refused(self):
        path = self.install()
        secret = wipe.token(self.world)
        self.world.now += 61
        self.assertNotEqual(0, self.run_child(secret, self.item(path)))
        self.assertTrue(os.path.exists(path))


CHILD = '''import os, sys, time
sys.path.insert(0, {here!r})
import wipe

world = wipe.World(home={home!r}, temp={temp!r}, state={state!r}, config={home!r} + '/.claude', temps=({temp!r},),
                   projects=(), here=None, run=None, crontab=lambda: '', now=time.time())


def find(world):
    time.sleep({slow})
    return [wipe.Item('temp', {path!r}, 100, 'rebuildable', lambda: None, None)], []


sys.exit(wipe.main(sys.argv[1:], world=world, finders=[find]))
'''


class Typed(Box):
    def setUp(self):
        super().setUp()
        quiet = warnings.catch_warnings()   # a hook ends while its child runs on, which Popen warns about
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        warnings.filterwarnings('ignore', 'subprocess .* is still running', ResourceWarning)
        self.path = self.install()
        self.child(0)
        for patch in (unittest.mock.patch.object(wipe.World, 'real', lambda here=None: self.world),
                      unittest.mock.patch.object(burst, 'unattended', lambda: False),
                      unittest.mock.patch.object(wipe, 'mac', lambda: True)):
            patch.start()
            self.addCleanup(patch.stop)

    def child(self, slow):
        script = write(os.path.join(self.box, 'child.py'), CHILD.format(
            here=HERE, home=self.home, temp=self.temp, state=self.state, slow=slow, path=self.path))
        patch = unittest.mock.patch.object(wipe, 'CHILD', [sys.executable, script])
        patch.start()
        self.addCleanup(patch.stop)

    def test_r1_only_the_exact_command_starts(self):
        for prompt in ('wipe', '/wipe now', 'please /wipe', '/wipe\n/wipe', '/WIPE', '/wipe  list', '', None):
            self.assertIsNone(wipe.typed({'prompt': prompt}), prompt)
        self.assertTrue(os.path.exists(self.path))

    def test_r1_an_agent_or_a_report_starts_nothing(self):
        self.assertIsNone(wipe.typed({'prompt': '/wipe', 'agent_id': 'a1'}))
        with unittest.mock.patch.object(wipe.guard, 'is_report', lambda prompt: True):
            self.assertIsNone(wipe.typed({'prompt': '/wipe'}))
        self.assertTrue(os.path.exists(self.path))

    def test_r1_an_unattended_run_is_refused(self):
        with unittest.mock.patch.object(burst, 'unattended', lambda: True), \
                unittest.mock.patch('subprocess.Popen') as start:
            said = wipe.typed({'prompt': '/wipe'})
        self.assertIn('unattended', said)
        start.assert_not_called()

    def test_r14_off_a_mac_nothing_happens(self):
        with unittest.mock.patch.object(wipe, 'mac', lambda: False), unittest.mock.patch('subprocess.Popen') as start:
            self.assertIsNone(wipe.typed({'prompt': '/wipe'}))
        start.assert_not_called()

    def test_r4_the_typed_command_wipes_and_reports_once(self):
        said = wipe.typed({'prompt': '  /wipe\n', 'cwd': self.home})
        self.assertIn('temp: 1 removed', said)
        self.assertFalse(os.path.lexists(self.path))
        self.assertEqual('', wipe.news({'prompt': 'hello'}))
        self.assertIn('temp: 1 removed', wipe.typed({'prompt': '/wipe status'}))

    def test_r3_the_typed_list_deletes_nothing(self):
        said = wipe.typed({'prompt': '/wipe list'})
        self.assertIn('Nothing was deleted', said)
        self.assertTrue(os.path.exists(self.path))

    def test_r4_a_slow_wipe_is_reported_with_the_next_prompt(self):
        self.child(1.5)
        with unittest.mock.patch.object(wipe, 'WAIT', 0.2):
            said = wipe.typed({'prompt': '/wipe'})
            self.assertIn('still running', said)
            self.assertEqual('', wipe.news({'prompt': 'hello'}))
        deadline = time.time() + 20
        while not os.path.exists(os.path.join(self.state, 'wipe', 'new')) and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual('', wipe.news({'prompt': 'x', 'agent_id': 'a1'}))
        self.assertIn('temp: 1 removed', wipe.news({'prompt': 'hello'}))
        self.assertEqual('', wipe.news({'prompt': 'hello'}))

    def test_r11_status_says_which_one_is_running(self):
        for what in ('list', 'wipe'):
            with wipe.lock(self.world, what):
                self.assertIn(f'A {what} is still running', wipe.typed({'prompt': '/wipe status'}))

    def test_r4_status_before_any_wipe(self):
        self.assertIn('No wipe', wipe.typed({'prompt': '/wipe status'}))


class Real(unittest.TestCase):
    def test_r14_a_test_never_gets_the_real_world(self):
        with unittest.mock.patch.object(wipe, 'mac', lambda: True):
            self.assertIsNone(wipe.World.real())

    def test_r14_off_a_mac_there_is_no_world(self):
        with unittest.mock.patch.object(wipe, 'mac', lambda: False), unittest.mock.patch.dict(os.environ, clear=True):
            self.assertIsNone(wipe.World.real())


if __name__ == '__main__':
    unittest.main()
