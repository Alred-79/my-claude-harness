"""The table of kinds (docs/specs/wipe.md R4-R12). Tiny fixtures and a fake world.run only, but for real git on them:
no real tool, docker or wipe."""
import base64, contextlib, hashlib, io, json, os, shutil, socket, stat, subprocess, sys, time, unittest, unittest.mock

import wipe
import wipe_kinds
import test_wipe_copies
from test_wipe import DAY, Box, write

ROWS = {kind.id: kind for kind in wipe_kinds.KINDS}
# each folder is one database as its tool lays it out: not every file in it looks like a part of one
DATABASES = {
    'duck': ('a.duckdb', 'a.duckdb.wal'),
    'mysql': ('ibdata1', 'shop/t.ibd', '#innodb_redo/#ib_redo1', 'undo_001', 'binlog.000001'),
    'redis': ('appendonly.aof.manifest', 'appendonly.aof.1.incr.aof'),
    'chroma': ('chroma.sqlite3', '0a1b/data_level0.bin'),
    'vault': ('vault.dat', 'vault.dat-wal', 'vault.dat-shm'),
    'lancedb': ('t.lance/data/0.lance', 't.lance/_versions/1.manifest', 't.lance/_transactions/0.txn'),
    'dataset': ('data/0.lance', '_versions/1.manifest', '_transactions/0.txn'),
}


def databases(*top):
    return [write(os.path.join(*top, folder, name)) for folder, names in DATABASES.items() for name in names]


class Table(Box):
    kind_id = ''

    def setUp(self):
        super().setUp()
        self.kinds.beyond_links = wipe_kinds.beyond_links   # Box stands a stub in for the table

    def find(self):
        self.world.found = None
        return ROWS[self.kind_id].find(self.world)

    def found(self):
        return sorted(os.path.relpath(i.path, self.box) for i in self.find()[0])

    def delete(self, item):
        self.world.found = None
        return wipe.delete(self.world, ROWS[self.kind_id], item)

    def forged(self, path):
        self.world.found = None
        return ROWS[self.kind_id].check(self.world, wipe.Item(self.kind_id, path, 1, 'x', self.home))


class Builds(Table):
    kind_id = 'builds'

    def run_command(self, argv, **kwargs):
        return subprocess.run(argv, **kwargs) if argv[0] == 'git' else super().run_command(argv, **kwargs)

    def modules(self, app='code/app'):
        write(self.p(app, 'package.json'), '{}')
        write(self.p(app, 'node_modules', 'pkg', 'index.js'))
        write(self.p(app, 'node_modules', '.package-lock.json'), json.dumps({'packages': {'node_modules/pkg': {}}}))
        return self.p(app, 'node_modules')

    def venv(self):
        write(self.p('code/py/pyproject.toml'))
        site = self.p('code/py/.venv/lib/python3.12/site-packages')
        digest = base64.urlsafe_b64encode(hashlib.sha256(b'x').digest()).decode().rstrip('=')
        write(os.path.join(site, 'a.py'))
        write(os.path.join(site, 'a-1.dist-info', 'RECORD'), f'a.py,sha256={digest},1\na-1.dist-info/RECORD,,\n')
        write(self.p('code/py/.venv/pyvenv.cfg'))
        return self.p('code/py/.venv')

    def test_r5_listed_with_idle_time_and_deleted_when_picked(self):
        path = self.modules()
        venv = self.venv()
        self.world.now += 5 * DAY + 60
        items = self.find()[0]
        self.assertEqual(sorted(i.path for i in items), [path, venv])
        self.assertEqual([i.extra['idle_days'] for i in items], [5, 5])
        self.assertIsNone(self.delete(next(i for i in items if i.path == path)))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(ROWS['builds'].runs, 'pick')

    def test_r5_new_work_git_editor_or_chat_activity_ends_the_idle_time(self):
        self.modules()
        self.world.now += 9 * DAY + 60
        recent = self.world.now - 2 * DAY
        project = self.p('code/app')
        for file in (write(self.p('code/app/src.js')), write(self.p('code/.git/HEAD')),
                     write(os.path.join(self.config, 'projects', wipe_kinds.slug(project), 'a.jsonl'))):
            os.utime(file, (recent, recent))
            self.assertEqual(wipe_kinds.idle_days(self.world, project), 2, file)
            os.utime(file, (0, 0))
        spot = self.p('Library/Application Support/Cursor/User/workspaceStorage/h')
        os.utime(write(os.path.join(spot, 'workspace.json'), json.dumps({'folder': 'file://' + project})),
                 (recent, recent))
        self.assertEqual(wipe_kinds.idle_days(self.world, project), 2)

    def test_r5_own_work_stays(self):
        modules, venv = self.modules(), self.venv()
        mine = [write(os.path.join(modules, 'notes.txt'))]
        self.assertEqual(self.found(), ['home/code/py/.venv'])
        os.remove(mine[0])
        patched = os.path.join(venv, 'lib/python3.12/site-packages/a.py')
        write(patched, 'patched')
        self.assertEqual(self.found(), ['home/code/app/node_modules'])
        self.assertTrue(self.forged(venv))

    def test_r5_a_hand_patch_in_a_package_stays(self):
        path = self.modules()
        later = time.time() + 600
        os.utime(os.path.join(path, 'pkg', 'index.js'), (later, later))
        self.assertEqual(self.found(), [])

    def test_r5_a_link_in_node_modules_into_a_temp_folder_is_not_followed(self):
        path = self.modules()
        target = write(os.path.join(self.temp, 'elsewhere', 'keep'))
        os.makedirs(os.path.join(path, '.bin'))
        os.symlink(os.path.dirname(target), os.path.join(path, '.bin', 'tool'))
        items = self.find()[0]
        self.assertEqual([i.path for i in items], [path])
        self.assertLess(items[0].size, 100_000)
        self.assertIsNone(self.delete(items[0]))
        self.assertFalse(os.path.exists(path))
        self.assertTrue(os.path.exists(target))

    def test_r5_own_files_in_next_and_target_stay(self):
        write(self.p('code/web/package.json'))
        write(self.p('code/web/.next/BUILD_ID'))
        write(self.p('code/rs/Cargo.toml'))
        write(self.p('code/rs/target/CACHEDIR.TAG'))
        write(self.p('code/rs/target/debug/app.d'))
        self.assertEqual(self.found(), ['home/code/rs/target', 'home/code/web/.next'])
        write(self.p('code/web/.next/results.csv'))
        write(self.p('code/rs/target/debug/results.csv'))
        self.assertEqual(self.found(), [])

    def test_r5_no_proof_tracked_apps_and_hidden_folders_stay(self):
        self.modules('Applications/Tool.app/x')
        self.modules('.tool/app')
        write(self.p('code/bare/node_modules/pkg/index.js'))   # no manifest, no record
        tracked = self.modules('code/repo')
        subprocess.run(['git', 'init', '-q', self.p('code/repo')], check=True)
        subprocess.run(['git', '-C', self.p('code/repo'), 'add', '-f', 'node_modules/pkg/index.js'], check=True)
        self.assertEqual(self.found(), [])
        for path in (tracked, self.p('Applications/Tool.app/x/node_modules'), self.p('code'), self.p('code/bare')):
            self.assertTrue(self.forged(path), path)

    def test_r5_pnpm_install_goes_and_a_git_repo_inside_stays(self):
        write(self.p('code/app/package.json'))
        write(self.p('code/app/node_modules/.modules.yaml'))
        write(self.p('code/app/node_modules/.pnpm/a@1/node_modules/a/i.js'))
        os.symlink('.pnpm/a@1/node_modules/a', self.p('code/app/node_modules/a'))
        self.assertEqual(self.found(), ['home/code/app/node_modules'])
        write(self.p('code/app/node_modules/.pnpm/a@1/.git/HEAD'))
        self.assertEqual(self.found(), [])

    def test_r5_one_in_use_or_linked_from_a_sibling_stays(self):
        path = self.modules()
        self.procs = [wipe.Proc(7, 'node server.js', self.p('code/app'), ())]
        self.assertEqual(self.found(), [])
        self.assertEqual([k.path for k in self.find()[1]], [path])
        self.procs = []
        lib = self.modules('code/lib')
        os.symlink(self.p('code/lib'), os.path.join(path, 'lib'))   # file:../lib
        self.assertNotIn('home/code/lib/node_modules', self.found())
        self.assertTrue(os.path.isdir(lib))


    def test_r6_a_build_folder_inside_a_copy_is_not_offered_or_deleted(self):
        inside = [self.modules('code/app/docs/work/x/copy'), self.modules('code/app/Docs/Work/y')]
        self.assertEqual(self.found(), [])
        for path in inside:
            self.assertTrue(self.forged(path), path)
            self.assertTrue(self.delete(wipe.Item('builds', path, 1, 'x', self.home)), path)
            self.assertTrue(os.path.isdir(path))
        self.world.temp = self.p('tmp')   # a temp folder below home
        path = self.modules('tmp/chat/clone')
        self.assertTrue(self.forged(path))


class LongReport(Table):
    """The typed report over more rows than a hook can print."""

    kind_id = 'builds'
    run_command, modules = Builds.run_command, Builds.modules

    def setUp(self):
        super().setUp()

        def broken(world):
            raise PermissionError
        kinds = {'builds': ROWS['builds'], 'logs': ROWS['logs']._replace(find=broken)}
        patch = unittest.mock.patch.object(wipe, 'kinds', lambda: kinds)
        patch.start()
        self.addCleanup(patch.stop)

    def many(self, count=80):
        """count build folders, each one bigger than the one before."""
        paths = [self.modules(f'code/a-rather-long-project-name-{n:03}') for n in range(count)]
        for n, path in enumerate(paths):
            write(os.path.join(path, 'pkg', 'data'), 'a' * (n + 1) * 5000)
        return paths

    def report(self):
        self.world.found = None
        return wipe.wipe(self.world, wipe.token(self.world))

    def printed(self, text):
        return {int(line.split('.')[0]): line.split(', ')[0].split('. ', 1)[1]
                for line in text.splitlines() if line.split('.')[0].isdigit()}

    def pick(self, text):
        self.world.found = None
        return wipe.pick(self.world, wipe.token(self.world), wipe.numbers_in(text))

    def respond(self, verdict, text):
        """respond() with the child's pick run in this process."""
        def start(world, argv, lines, late='', record=None):
            wipe.pick(world, wipe.token(world), wipe.numbers_in(lines[0]))
            return wipe.take(world)
        self.world.found = None
        with unittest.mock.patch.object(wipe, 'start', start):
            return wipe.respond(self.world, verdict, wipe.numbers_in(text))

    def test_r19_any_number_of_unknown_numbers_keeps_every_shown_row_inside_the_answer(self):
        paths = self.many()
        self.report()
        wipe.take(self.world)
        for verdict in ('no', 'yes'):
            before = set(wipe.book(self.world)['shown'])
            answer = self.respond(verdict, '1-999')
            self.assertLess(len(answer), 9000, verdict)
            told = wipe.book(self.world)
            new = told['shown'] - before
            for path in paths:
                if told['by'].get(wipe.key_of({'path': path})) in new:
                    self.assertIn(f'{path}, ', answer, verdict)
            self.assertLessEqual(sum('of the numbers' in line for line in answer.splitlines()), 1, verdict)

    def test_r15_a_direct_command_line_list_changes_nothing_that_can_be_picked(self):
        old = self.modules('code/old')
        self.report()
        wipe.take(self.world)
        new = self.modules('code/never-shown')
        state = lambda: [wipe.load(self.world, name, kind) for name, kind in
                         (('shown.json', {}),)] + [wipe.book(self.world)['shown']]
        before = state()
        for argv in (['list'], ['list', 'keep']):
            self.world.found = None
            with unittest.mock.patch.object(sys, 'stdout', io.StringIO()) as out:
                self.assertEqual(0, wipe.main(argv, world=self.world, stdin=io.StringIO('\n')))
            self.assertIn(new, out.getvalue(), argv)
            self.assertEqual(before, state(), argv)
            self.assertFalse(os.path.exists(wipe.state(self.world, 'new')), argv)
        self.respond('yes', '2')
        self.respond('yes', '1')
        self.assertTrue(os.path.isdir(new))
        self.assertFalse(os.path.isdir(old))

    def test_r19_the_report_fits_and_shows_the_largest_first(self):
        paths = self.many()
        text = self.report()
        self.assertLess(len(text), 9000)
        self.assertIn('Not checked:', text)
        shown = list(self.printed(text).values())
        self.assertEqual(shown, paths[::-1][:len(shown)])
        self.assertIn(f'and {80 - len(shown)} more', text)

    def test_r14_yes_reaches_only_a_printed_row(self):
        paths = self.many()
        shown = self.printed(self.report())
        hidden = next(p for p in paths if p not in shown.values())
        number = wipe.book(self.world)['by'][wipe.key_of({'path': hidden})]
        self.assertNotIn(number, wipe.book(self.world)['shown'])
        self.assertEqual(wipe.picked(self.world, wipe.index(self.world), {number})[0], [])
        later = self.printed(self.pick('1-80'))
        self.assertTrue(os.path.isdir(hidden))
        self.assertEqual([p for p in paths if not os.path.isdir(p)], sorted(shown.values()))
        self.assertTrue(later and not set(later.values()) & set(shown.values()), 'the next ones come up')
        self.pick('1-80')
        self.assertEqual([p for p in paths if not os.path.isdir(p)], sorted([*shown.values(), *later.values()]))

    def test_r14_an_answered_no_makes_room(self):
        self.many()
        first = self.printed(self.report())
        wipe.respond(self.world, 'no', set(first))
        os.unlink(wipe.state(self.world, 'new'))
        second = self.printed(self.report())
        self.assertFalse(set(first) & set(list(second)[:10]), 'the others come first now')

    def test_r19_an_unread_report_and_a_new_list_fit_together(self):
        self.many()
        self.report()
        with unittest.mock.patch.object(wipe.World, 'real', lambda *a: self.world):
            wipe.main(['list', 'keep'], world=self.world, stdin=io.StringIO(wipe.token(self.world) + '\n'))
        text = wipe.status(self.world)
        self.assertLess(len(text), 9000)
        self.assertIn('freed as measured', text)
        self.assertEqual(wipe.book(self.world)['shown'],
                         {wipe.book(self.world)['by'][wipe.key_of({'path': p})] for p in self.printed(text).values()})


class Placeholders(Table):
    """A cloud placeholder is never read. UF_NODUMP stands in for SF_DATALESS, which only the system can set."""
    kind_id = 'builds'
    run_command, modules, venv = Builds.run_command, Builds.modules, Builds.venv

    def unread(self, path, call):
        """What call() returns with path a placeholder, having checked that nothing opened it."""
        os.chflags(path, stat.UF_NODUMP)
        try:
            with unittest.mock.patch.object(wipe, 'DATALESS', stat.UF_NODUMP), \
                    unittest.mock.patch('builtins.open', wraps=open) as opened:
                told = call()
            self.assertNotIn(path, [c.args[0] for c in opened.call_args_list])
            return told
        finally:
            os.chflags(path, 0)

    def test_r18_the_venv_proof_reads_no_placeholder(self):
        venv = self.venv()
        python = write(os.path.join(venv, 'bin', 'python3'))
        with open(python, 'wb') as f:
            f.write(wipe_kinds.MACH_O[0])
        site = os.path.join(venv, 'lib/python3.12/site-packages')
        self.assertEqual(self.found(), ['home/code/py/.venv'])
        for path in (os.path.join(site, 'a.py'), os.path.join(site, 'a-1.dist-info', 'RECORD'), python):
            self.assertEqual(self.unread(path, self.found), [], path)
            self.assertIn('cloud', self.unread(path, lambda: self.forged(venv)))

    def test_r18_the_node_proofs_read_no_placeholder(self):
        modules = self.modules()
        lock = os.path.join(modules, '.package-lock.json')
        self.assertEqual(self.unread(lock, self.found), [])
        write(os.path.join(modules, '.modules.yaml'))
        shim = write(os.path.join(modules, '.bin', 'tool'), '#!/bin/sh\nbasedir=x\n')
        self.assertEqual(self.unread(shim, self.found), [])

    def test_r18_every_reader_refuses_a_placeholder(self):
        path = write(self.p('a'))
        for read in (wipe_kinds.text_of, wipe_kinds.head, wipe_kinds.encrypted,
                     lambda p: wipe_kinds.matches(p, 'sha256=x')):
            with self.assertRaises(OSError):
                self.unread(path, lambda: read(path))

    def test_r18_a_placeholder_of_git_keeps_the_project_and_is_not_read(self):
        self.modules('code/repo')
        subprocess.run(['git', 'init', '-q', self.p('code/repo')], check=True)
        for path in (self.p('code/repo/.git/HEAD'), self.p('code/repo/.git/config')):
            self.assertEqual(self.unread(path, self.found), [], path)

    def test_r18_a_placeholder_in_the_git_folder_of_a_linked_worktree_keeps(self):
        main = self.p('code/main')
        write(os.path.join(main, 'a'))
        for args in (['init', '-q'], ['add', 'a'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'a'],
                     ['worktree', 'add', '-q', self.p('code/linked')]):
            subprocess.run(['git', '-C', main, *args], check=True)
        self.modules('code/linked')
        self.assertEqual(self.found(), ['home/code/linked/node_modules'])
        real = os.path.join(main, '.git')
        for path in (os.path.join(real, 'config'), os.path.join(real, 'worktrees', 'linked', 'index'),
                     os.path.join(real, 'worktrees', 'linked', 'HEAD')):
            self.assertEqual(self.unread(path, self.found), [], path)

    def test_r18_idle_time_reads_no_placeholder(self):
        self.modules()
        git = write(self.p('code/.git'), 'gitdir: elsewhere')
        self.world.now += 9 * DAY
        self.assertEqual(self.unread(git, lambda: wipe_kinds.idle_days(self.world, self.p('code/app'))), 0)


class OneLook(Table):
    def test_r9_a_scan_reads_the_process_list_once_and_a_delete_reads_it_again(self):
        for name in ('a', 'b', 'c'):
            write(self.p('.npm', name, 'x'))
        looks = []
        self.world.processes = lambda: looks.append(1) or []

        def find(world):
            for name in 'abc':
                wipe.used(world, self.p('.npm', name))
            return [], [], []
        self.kinds.KINDS = [wipe.Kind('k', 1, 'K', 'auto', 'x', find, lambda world, item: None)]
        wipe.scan(self.world)
        self.assertEqual(len(looks), 1)
        self.assertIsNone(wipe.delete(self.world, self.kinds.KINDS[0], wipe.Item('k', self.p('.npm', 'a'), 1, 'x')))
        self.assertGreater(len(looks), 1)


class Unread(Table):
    """A folder the search could not read keeps only what a link from it could really reach."""
    PLAIN = ('.npm/_cacache', '.npm/_prebuilds', 'Library/Caches/pip', 'Library/Caches/Homebrew/downloads',
             'Library/Caches/go-build', '.cargo/registry/cache', 'Library/Caches/node-gyp',
             'Library/Caches/Google/Chrome', 'Library/Caches/Firefox', 'Library/Caches/com.example.app.ShipIt',
             'Library/Caches/example-updater')
    LINKED = ('Library/pnpm/store', 'Library/Caches/pnpm', '.npm/_npx', 'go/pkg/mod', '.gradle/caches')

    def unenterable(self, name):
        """A folder that can be listed but not entered."""
        os.makedirs(self.p(name), exist_ok=True)
        os.chmod(self.p(name), 0o444)
        self.addCleanup(os.chmod, self.p(name), 0o700)
        self.world.found = None
        return self.p(name)

    def test_r3_r4_a_folder_that_cannot_be_entered_is_unread_and_the_walk_goes_on(self):
        write(self.p('elsewhere/sub/x'))
        write(self.p('code/app/package.json'), '{}')
        folder = self.unenterable('elsewhere')
        survey = self.world.survey()
        self.assertFalse(survey.complete)
        self.assertEqual(survey.unread, [folder])
        self.assertIn(self.p('code/app'), survey.projects)
        items = self.caches(self.PLAIN[:1])
        self.assertIsNone(self.delete(items[0]))

    def test_r3_r4_a_link_in_a_folder_that_cannot_be_entered_leaves_it_unread(self):
        os.makedirs(self.p('elsewhere'))
        os.symlink(write(self.p('.npm/_npx/blob')), self.p('elsewhere/made'))
        folder = self.unenterable('elsewhere')
        self.assertEqual(self.world.survey().unread, [folder])
        self.assertTrue(wipe.linked(self.world, self.p('.npm/_npx')))

    def test_r3_r4_a_folder_that_vanishes_mid_walk_is_skipped(self):
        write(self.p('elsewhere/gone/x'))
        real = os.scandir

        @contextlib.contextmanager
        def scandir(path):
            with real(path) as found:
                inside = list(found)
            if path == self.p('elsewhere'):
                shutil.rmtree(self.p('elsewhere/gone'))
            yield inside

        self.world.found = None
        with unittest.mock.patch.object(wipe.os, 'scandir', scandir):
            survey = self.world.survey()
        self.assertTrue(survey.complete)
        self.assertEqual(survey.unread, [])

    def locked(self, *parts):
        write(self.p(*parts, 'x'))
        os.chmod(self.p(*parts), 0)
        return self.p(*parts)

    def caches(self, paths):
        self.kind_id = 'caches'
        for path in paths:
            write(self.p(path, 'blob'))
        return self.find()[0]

    def test_r3_r4_a_plain_download_cache_goes_though_a_folder_is_refused(self):
        self.locked('elsewhere')
        items = self.caches(self.PLAIN)
        self.assertEqual(sorted(i.path for i in items), sorted(map(self.p, self.PLAIN)))
        for item in items:
            self.assertIsNone(self.delete(item), item.path)
            self.assertFalse(os.path.exists(item.path))

    def test_r3_r4_a_plain_download_cache_goes_though_the_search_hit_its_limit(self):
        with unittest.mock.patch.object(wipe, 'SEEN', 1):
            items = self.caches(self.PLAIN[:1])
            self.assertIsNone(self.delete(items[0]))
        self.assertFalse(os.path.exists(items[0].path))

    def test_r3_r4_a_cache_that_tools_link_into_stays_when_a_folder_is_refused(self):
        self.locked('elsewhere')
        self.assertEqual(self.caches(self.LINKED), [])
        for path in self.LINKED:
            self.assertTrue(self.delete(wipe.Item('caches', self.p(path), 1, 'x', self.home)), path)
            self.assertTrue(os.path.exists(self.p(path, 'blob')))

    def test_r3_r4_a_link_that_was_found_still_keeps_a_plain_cache(self):
        self.locked('elsewhere')
        write(self.p('.npm/_cacache/blob'))
        os.makedirs(self.p('code'))
        os.symlink(self.p('.npm/_cacache/blob'), self.p('code/made'))
        self.assertEqual(self.caches(()), [])
        self.assertTrue(self.delete(wipe.Item('caches', self.p('.npm/_cacache'), 1, 'x', self.home)))

    def test_r3_what_is_not_marked_stays_when_a_folder_is_refused(self):
        self.locked('elsewhere')
        self.world.found = None
        for path in ('.cache/uv', '.cache/huggingface/hub/models--a--b', 'Library/Caches/unknown',
                     '.unknown', '.Trash/old', '.Trash/node_modules', 'Downloads/a.dmg', 'Library/Caches/pip/http',
                     'Library/Logs', 'Library/Developer/Xcode/DerivedData/app-x',
                     'Library/Developer/Xcode/iOS DeviceSupport/17'):
            self.assertTrue(wipe.linked(self.world, self.p(path)), path)

    def test_r3_r9_a_log_goes_though_a_folder_is_refused(self):
        self.locked('elsewhere')
        self.kind_id = 'logs'
        log = write(self.p('Library/Logs/tool/a.log'))
        item, = self.find()[0]
        self.assertIsNone(self.delete(item))
        self.assertFalse(os.path.exists(log))

    def test_r3_r9_a_log_that_a_found_link_reaches_stays_when_a_folder_is_refused(self):
        self.locked('elsewhere')
        self.kind_id = 'logs'
        log = write(self.p('Library/Logs/tool/a.log'))
        os.makedirs(self.p('code'))
        os.symlink(log, self.p('code/latest'))
        self.assertEqual(self.found(), [])
        self.assertTrue(self.delete(wipe.Item('logs', log, 1, 'x', self.home)))
        self.assertTrue(os.path.exists(log))

    def test_r3_r9_xcode_build_data_stays_when_a_folder_is_refused(self):
        self.locked('elsewhere')
        self.kind_id = 'logs'
        write(self.p('Library/Developer/Xcode/DerivedData/app-x/a'))
        self.assertEqual(self.found(), [])

    def project(self, git=False):
        self.kind_id = 'builds'
        write(self.p('code/repo/app/package.json'), '{}')
        write(self.p('code/repo/app/node_modules/.package-lock.json'), json.dumps({'packages': {}}))
        if git:
            subprocess.run(['git', 'init', '-q', self.p('code/repo')], check=True)
        return self.p('code/repo/app/node_modules')

    def run_command(self, argv, **kwargs):
        return subprocess.run(argv, **kwargs) if argv[0] == 'git' else super().run_command(argv, **kwargs)

    def test_r3_r5_a_build_folder_goes_when_the_unread_folder_is_outside_its_project(self):
        path = self.project()
        self.locked('code/repo/other')   # beside the manifest's folder, and no git makes them one project
        item, = self.find()[0]
        self.assertIsNone(self.delete(item))
        self.assertFalse(os.path.exists(path))

    def test_r3_r5_a_build_folder_stays_when_its_own_project_has_an_unread_folder(self):
        for git, unread in ((False, 'code/repo/app/locked'), (True, 'code/repo/other')):
            path = self.project(git)
            locked = self.locked(unread)
            self.assertEqual(self.found(), [], unread)
            self.assertTrue(self.delete(wipe.Item('builds', path, 1, 'x', self.home)), unread)
            os.chmod(locked, 0o700)
            self.assertEqual(self.found(), [os.path.relpath(path, self.box)])

    def test_r3_r5_a_build_folder_stays_when_a_folder_above_its_project_is_unread(self):
        path = self.project()
        self.world.found = wipe.Survey([], [], [], [], False, [], [], [self.p('code')])
        self.assertTrue(wipe.linked(self.world, path))


class Caches(Table):
    kind_id = 'caches'

    def cache(self, *parts):
        write(self.p(*parts, 'blob'))
        return self.p(*parts)

    def test_r4_listed_caches_go(self):
        for parts in (('.npm', '_cacache'), ('Library', 'pnpm', 'store'), ('go', 'pkg', 'mod'),
                      ('Library', 'Caches', 'com.microsoft.VSCode.ShipIt'), ('Library', 'Caches', 'Google', 'Chrome')):
            self.cache(*parts)
        items = self.find()[0]
        self.assertEqual(len(items), 5)
        for item in items:
            self.assertIsNone(self.delete(item))
            self.assertFalse(os.path.exists(item.path))

    def test_r4_the_yarn_cache_is_never_deleted_nor_asked_about(self):
        path = self.cache('Library', 'Caches', 'Yarn')   # .pnp.js names its folders by path
        self.assertEqual(self.found(), [])
        self.assertTrue(self.delete(wipe.Item('caches', path, 1, 'x', self.home)))
        self.assertTrue(ROWS['unknown'].check(self.world, wipe.Item('unknown', path, 0, '')))
        self.assertTrue(os.path.exists(path))

    def test_r4_a_go_build_cache_with_a_fuzz_corpus_stays(self):
        path = self.cache('Library', 'Caches', 'go-build')
        write(os.path.join(path, 'fuzz', 'example.com', 'FuzzX', 'a1'))
        self.assertEqual(self.found(), [])
        self.assertEqual([k.path for k in self.find()[1]], [path])
        self.assertTrue(self.delete(wipe.Item('caches', path, 1, 'x', self.home)))
        self.assertTrue(os.path.exists(path))

    def test_r3_a_cache_with_a_credential_folder_inside_stays_and_is_told(self):
        path = self.cache('.npm', '_cacache')
        key = write(os.path.join(path, 'a', 'b', '.AWS', 'credentials'))
        self.assertEqual(self.found(), [])
        self.assertEqual([(k.path, k.why) for k in self.find()[1]], [(path, wipe.SECRET)])
        self.assertTrue(self.delete(wipe.Item('caches', path, 1, 'x', self.home)))
        self.assertTrue(os.path.exists(key))

    def test_r3_env_and_pem_files_a_package_ships_do_not_keep_a_cache(self):
        path = self.cache('.npm', '_cacache')
        for name in ('.env', 'ca.pem', '.config/x'):
            write(os.path.join(path, 'pkg', name))
        self.assertIsNone(self.delete(self.find()[0][0]))

    def test_r4_the_read_only_folders_of_the_go_mod_cache_go(self):
        self.cache('go', 'pkg', 'mod', 'a@v1')
        os.chmod(self.p('go/pkg/mod/a@v1/blob'), 0o444)
        os.chmod(self.p('go/pkg/mod/a@v1'), 0o555)
        item, = self.find()[0]
        self.assertIsNone(self.delete(item))
        self.assertEqual(os.listdir(self.bin()), [])
        self.assertFalse(os.path.exists(item.path))

    def test_r4_running_tools_open_apps_and_other_folders_stay(self):
        npm, shipit = self.cache('.npm', '_cacache'), self.cache('Library', 'Caches', 'com.microsoft.VSCode.ShipIt')
        chrome = self.cache('Library', 'Caches', 'Google', 'Chrome')
        self.procs = [wipe.Proc(7, 'node /x/bin/npm install', '', ()),
                      wipe.Proc(8, '/Applications/Visual Studio Code.app/Contents/MacOS/Electron', '', ()),
                      wipe.Proc(9, '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '', ())]
        self.assertEqual(self.found(), [])
        for path in (npm, shipit, chrome):
            self.assertTrue(self.forged(path))
        self.procs = []
        for path in (self.cache('Library', 'Application Support', 'Google', 'Chrome'), self.cache('.npm'),
                     self.cache('Library', 'Caches', 'ms-playwright')):
            self.assertTrue(self.forged(path), path)

    def test_r19_a_running_tools_cache_is_told_as_skipped(self):
        path = self.cache('.npm', '_cacache')
        self.procs = [wipe.Proc(7, 'node /x/bin/npm install', '', ())]
        self.assertEqual([(k.path, k.why) for k in self.find()[1]], [(path, 'npm runs')])

    def test_r3_a_tool_started_through_interpreter_flags_still_runs(self):
        self.cache('Library', 'Caches', 'pip')
        for command in ('python3 -I -m pip install x', '/x/bin/python3.12 -I -E -mpip install x',
                        'python -Impip install x', 'python3 -W ignore -m pip.__main__ install x',
                        '/x/Python.app/Contents/MacOS/Python -I -B -m pip wheel x',
                        '/a b/bin/python3 -I -u /x/bin/pip3 install x'):
            self.procs = [wipe.Proc(7, command, '', ())]
            self.assertEqual(self.found(), [], command)
        self.procs = [wipe.Proc(7, 'python3 -I -m http.server', '', ())]
        self.assertEqual(len(self.found()), 1)
        self.cache('.npm', '_cacache')
        self.procs = [wipe.Proc(7, 'node --no-warnings --trace-warnings /x/bin/npm-cli.js ci', '', ())]
        self.assertEqual(len(self.found()), 1, 'npm runs, pip does not')

    def test_r4_a_store_a_global_tool_links_into_stays(self):
        store = self.cache('Library', 'pnpm', 'store')
        os.makedirs(self.p('Library/pnpm/global'))
        os.symlink(os.path.join(store, 'blob'), self.p('Library/pnpm/global/tool'))
        self.assertEqual(self.found(), [])
        self.assertIn('link', self.find()[1][0].why)

    def test_r4_uv_is_only_pruned_by_uv(self):
        self.kind_id = 'uv'
        cache = self.cache('.cache', 'uv')
        with unittest.mock.patch.object(wipe_kinds.shutil, 'which', return_value='/x/uv'):
            item, = self.find()[0]
            self.assertIsNone(self.delete(item))
            self.assertEqual(self.ran[-1], ['/x/uv', 'cache', 'prune', '--cache-dir', cache])
            self.assertTrue(os.path.exists(cache))
            os.symlink(self.home, os.path.join(cache, 'out'))
            self.ran.clear()
            self.assertEqual(self.found(), [])
            self.assertTrue(self.delete(item))
            self.assertEqual(self.ran, [])

    def test_r19_a_pruned_uv_cache_is_reported_as_pruned_and_not_deleted(self):
        self.kind_id = 'uv'
        cache = self.cache('.cache', 'uv')
        old = write(os.path.join(cache, 'unused'))

        def run(argv, **kwargs):
            if 'prune' in argv:
                os.remove(old)
            return self.run_command(argv, **kwargs)
        self.world.run = run
        with unittest.mock.patch.object(wipe_kinds.shutil, 'which', return_value='/x/uv'), \
                unittest.mock.patch.object(wipe, 'kinds', lambda: {'uv': ROWS['uv']}), \
                unittest.mock.patch.object(wipe, 'sizeof', lambda world, path: 3e9 if os.path.exists(old) else 1e9):
            report = wipe.wipe(self.world, wipe.token(self.world))
        self.assertIn(f'  pruned {cache}, 2.0 GB removed, the rest stays', report)
        self.assertNotIn(f'deleted {cache}', report)

    def test_r4_uv_missing_keeps_its_cache(self):
        self.kind_id = 'uv'
        self.cache('.cache', 'uv')
        with unittest.mock.patch.object(wipe_kinds.shutil, 'which', return_value=None):
            self.assertEqual(self.found(), [])


class RepoCopies(unittest.TestCase):
    """The row of kind 3 over real tiny repos. The copy rules are tested in test_wipe_copies.py."""
    setUp, drop, repo, clone, world = (getattr(test_wipe_copies.Copies, n) for n in
                                       ('setUp', 'drop', 'repo', 'clone', 'world'))

    def only_copies(self):
        patch = unittest.mock.patch.object(wipe, 'kinds', lambda: {'copy': ROWS['copy']})
        patch.start()
        self.addCleanup(patch.stop)

    def test_r6_a_spare_copy_is_listed_only_and_nothing_deletes_it(self):
        row, world = ROWS['copy'], self.world()
        self.assertEqual((row.number, row.runs), (3, 'auto'))
        items, kept, asks = row.find(world)
        self.assertEqual((items, asks, [k.path for k in kept]), ([], [], [self.copy]))
        self.assertGreater(kept[0].size, 0)
        # an item left in an older index, or forged
        stale = wipe.Item('copy', self.copy, 1, 'x', self.home)
        self.assertIn('listed only', wipe.delete(world, row, stale))
        self.assertTrue(os.path.isdir(self.copy))

    def test_r6_the_list_shows_each_copy_with_size_and_reason_past_the_cut(self):
        self.only_copies()
        world = self.world()
        index = wipe.scan(world)
        index['kept'] = [{'kind': 'x', 'path': f'/p{n}', 'size': 0, 'why': 'y'} for n in range(30)] + index['kept']
        wipe.save(world, 'index.json', index)
        with unittest.mock.patch.object(wipe, 'scan', lambda *a, **k: wipe.index(world)):
            told = wipe.listing(world)
        line, = [line for line in told.splitlines() if self.copy in line]
        self.assertIn('GB, listed only', line)

    def test_r6_a_temp_folder_that_holds_a_copy_keeps_it(self):
        chat = os.path.join(self.temp, 'p', '12345678-1234-1234-1234-123456789abc')
        copy = self.clone(os.path.join(chat, 'scratchpad', 'copy'))
        write(os.path.join(chat, 'scratchpad', 'note'))
        world = self.world()
        items, kept, _ = ROWS['temp'].find(world)
        self.assertEqual((items, [k.path for k in kept]), ([], [chat]))
        for path in (chat, os.path.dirname(copy), copy):
            item = wipe.Item('temp', path, 1, 'x', self.temp)
            self.assertIn('listed only', wipe.delete(world, ROWS['temp'], item), path)
        self.assertTrue(os.path.isdir(copy))

    def test_r6_an_unknown_folder_that_holds_a_copy_deep_down_is_not_asked(self):
        folder = os.path.join(self.home, '.toy', 'stuff')
        copy = self.clone(os.path.join(folder, 'a', 'docs', 'work', 't1', 'copy'))
        item = wipe.Item('unknown', folder, 1, 'x')
        self.assertTrue(wipe.delete(self.world(), ROWS['unknown'], item))
        self.assertTrue(os.path.isdir(copy))

    def test_r6_the_row_keeps_a_copy_changed_lately(self):
        row, world = ROWS['copy'], self.world(later=0)
        items, kept, _ = row.find(world)
        self.assertEqual((items, [k.path for k in kept]), ([], [self.copy]))
        self.assertTrue(wipe.delete(world, row, wipe.Item('copy', self.copy, 1, 'x', self.home)))
        self.assertTrue(os.path.isdir(self.copy))

    def test_r6_no_kind_and_no_engine_call_deletes_a_copy(self):
        chat = os.path.join(self.temp, 'p', '12345678-1234-1234-1234-123456789abc')
        inside = self.clone(os.path.join(chat, 'scratchpad', 'copy'))

        def only_git(argv, **kwargs):   # no real docker or uv
            if argv[0] != 'git':
                raise OSError('not in a test')
            return subprocess.run(argv, **kwargs)
        world = self.world(run=only_git)
        for copy, root in ((self.copy, self.home), (inside, self.temp)):
            for kind in ROWS.values():
                item = wipe.Item(kind.id, copy, 1, 'x', root, {})
                self.assertTrue(wipe.delete(world, kind, item), (kind.id, copy))
        # the engine alone, as if a check let it through
        self.assertIn('repo', wipe.remove(world, self.temp, inside, lambda: None))
        self.assertIn('repo', wipe.remove(world, self.temp, chat, lambda: None))
        self.assertTrue(os.path.isdir(os.path.join(self.copy, '.git')))
        self.assertTrue(os.path.isdir(os.path.join(inside, '.git')))


class Docker(Table):
    """A fake docker: world.run answers, and SOCKETS points at a socket of the fixture."""
    kind_id = 'docker'
    DF = [('Images', '2.5GB (50%)'), ('Containers', '7GB (100%)'), ('Local Volumes', '9GB (100%)'),
          ('Build Cache', '500MB')]

    def setUp(self):
        super().setUp()
        self.envs, self.down, self.df = [], False, self.DF
        self.socket = os.path.join(self.home, '.docker', 'run', 'docker.sock')
        os.makedirs(os.path.dirname(self.socket))
        before = os.getcwd()
        os.chdir(os.path.dirname(self.socket))   # the name of a socket has a short limit
        try:
            with socket.socket(socket.AF_UNIX) as made:
                made.bind('docker.sock')
        finally:
            os.chdir(before)
        self.which = unittest.mock.Mock(return_value='/x/docker')
        for patch in (unittest.mock.patch.object(wipe_kinds, 'SOCKETS', ('~/.docker/run/docker.sock',), create=True),
                      unittest.mock.patch.object(wipe_kinds.shutil, 'which', self.which)):
            patch.start()
            self.addCleanup(patch.stop)

    def run_command(self, argv, **kwargs):
        self.ran.append(argv)
        self.envs.append(kwargs.get('env'))
        out = ''.join(json.dumps({'Type': kind, 'Reclaimable': size}) + '\n' for kind, size in self.df)
        return unittest.mock.Mock(returncode=1 if self.down else 0, stdout='' if self.down else out, stderr='')

    def pruned(self):
        return [argv[3:] for argv in self.ran if 'prune' in argv]

    def test_r8_old_unused_images_and_build_cache_are_pruned_by_docker_alone(self):
        item, = self.find()[0]
        self.assertEqual((item.path, item.size), (self.socket, 3_000_000_000))
        self.assertIsNone(self.delete(item))
        self.assertEqual(self.pruned(), [['image', 'prune', '--all', '--force', '--filter', 'until=24h'],
                                         ['builder', 'prune', '--all', '--force']])
        for argv in self.ran:
            self.assertEqual(argv[:3], ['/x/docker', '--host', 'unix://' + self.socket])
            self.assertFalse({'volume', 'container', 'system prune', '--volumes'} & {*argv, ' '.join(argv[3:5])})
        self.assertTrue(os.path.exists(self.socket))

    def test_r19_docker_is_reported_as_pruned_by_name_and_not_as_a_deleted_socket(self):
        def run(argv, **kwargs):
            done = self.run_command(argv, **kwargs)
            if 'builder' in argv:
                self.df = [('Images', '500MB (1%)'), ('Build Cache', '0B')]
            return done
        self.world.run = run
        with unittest.mock.patch.object(wipe, 'kinds', lambda: {'docker': ROWS['docker']}):
            report = wipe.wipe(self.world, wipe.token(self.world))
        self.assertIn('  pruned unused Docker images and build cache, 2.5 GB removed', report)
        self.assertNotIn(self.socket, report)

    def test_r8_never_a_remote_host(self):
        remote = {'DOCKER_HOST': 'tcp://far:2375', 'DOCKER_CONTEXT': 'far', 'BUILDX_BUILDER': 'far'}
        with unittest.mock.patch.dict(os.environ, remote):
            item, = self.find()[0]
            self.assertIsNone(self.delete(item))
        for env in self.envs:
            self.assertEqual({k: v for k, v in env.items() if k.startswith(('DOCKER_', 'BUILDX_'))},
                             {'BUILDX_BUILDER': 'default'})
        self.ran.clear()
        self.assertTrue(self.forged(write(self.p('far.sock'))))
        os.remove(self.socket)
        write(self.socket)   # a plain file where the socket was
        self.assertEqual(self.find(), ([], [], []))
        self.assertTrue(self.delete(item))
        self.assertEqual(self.ran, [])

    def test_r8_docker_not_installed_or_not_running_is_skipped_without_a_word(self):
        item, = self.find()[0]
        self.down = True
        self.assertEqual(self.find(), ([], [], []))
        self.assertTrue(self.delete(item))
        self.which.return_value = None
        self.down = False
        self.assertEqual(self.find(), ([], [], []))
        self.assertTrue(self.delete(item))
        os.remove(self.socket)
        self.assertEqual(self.find(), ([], [], []))
        self.assertEqual(self.pruned(), [])

    def test_r8_nothing_to_reclaim_lists_nothing(self):
        self.df = [('Images', '0B (0%)'), ('Build Cache', '0B'), ('Local Volumes', '9GB (100%)')]
        self.assertEqual(self.find(), ([], [], []))

    def test_r8_a_failed_prune_is_told(self):
        item, = self.find()[0]
        answer = self.world.run
        self.world.run = lambda argv, **kwargs: (unittest.mock.Mock(returncode=1, stdout='') if 'prune' in argv
                                                 else answer(argv, **kwargs))
        self.assertIn('could not prune', self.delete(item))


class Temps(Table):
    """Kind 4 is listed only (R7): whatever lies in a chat temp folder stays."""
    kind_id = 'temp'
    SID = '0123abcd-0000-1111-2222-333344445555'

    def chats(self):
        """An ended chat of each layout, two days old, with what a delete could take: files, installs, a repo, a
        database and a key."""
        chat = os.path.join(self.temp, '-proj', self.SID)
        files = [write(os.path.join(chat, 'scratchpad', *name.split('/'))) for name in (
            'a.log', 'app/node_modules/pkg/index.js', 'py/.venv/pyvenv.cfg', 'copy/.git/HEAD', 'work/app.db',
            'work/.env')]
        files.append(write(os.path.join(self.temp, 's', '42', 'f')))
        self.world.now += 2 * DAY
        return [chat, os.path.join(self.temp, 's', '42')], files

    def stay(self, files):
        self.assertEqual([p for p in files if not os.path.exists(p)], [])

    def test_r7_two_sweeps_and_a_typed_run_delete_nothing_in_a_chat_temp_folder(self):
        chats, files = self.chats()
        forged = [{'kind': 'temp', 'path': p, 'size': 1, 'why': 'x', 'root': self.temp} for p in chats + files]
        with unittest.mock.patch.dict(sys.modules, wipe_kinds=wipe_kinds), \
                unittest.mock.patch.object(wipe, 'claim', return_value=True):
            for _ in range(2):   # the first one only logs
                self.world.found = None
                wipe.sweep(self.world)
                self.world.now += 3700
            self.stay(files)
            index = wipe.index(self.world)
            wipe.save(self.world, 'index.json', {**index, 'at': self.world.now, 'items': forged})
            self.world.found = None
            wipe.wipe(self.world, 'x')
            self.stay(files)
            self.world.found = None
            done, failed = wipe.apply(self.world, {'items': list(forged), 'kept': [], 'asks': []}, forged)
        self.assertEqual((done, len(failed)), ([], len(forged)))
        self.stay(files)

    def test_r7_no_kind_deletes_a_forged_item_in_a_chat_temp_folder(self):
        chats, files = self.chats()
        for path in chats + files + [os.path.dirname(f) for f in files]:
            for kind in ROWS.values():
                self.world.found = None
                item = wipe.Item(kind.id, path, 1, 'x', self.temp, {})
                self.assertTrue(wipe.delete(self.world, kind, item), (kind.id, path))
        self.stay(files)

    def test_r19_500_temp_folders_and_500_copies_fit_what_a_hook_can_print(self):
        self.kinds.KINDS = [ROWS['temp'], ROWS['copy'], self.kind('installers', 7, 'typed'),
                            self.kind('models', 8, 'ask')]
        chats = [os.path.dirname(write(os.path.join(self.temp, '-proj', f'{n:08}-0000-1111-2222-333344445555', 'f')))
                 for n in range(500)]
        copies = [wipe.Item('copy', os.path.join(self.home, 'work', 'docs', 'work', 'task', f'copy-{n:03}'), n * 10**9,
                            'spare', self.home, {}) for n in range(500)]
        model = os.path.join(self.home, 'model')
        write(os.path.join(model, 'f'))
        self.asks = [wipe.Ask('key', model, 10**9, 'a model', 'space', 'download')]
        self.kept = []
        blocked = wipe.Kind('caches', 1, 'download caches', 'auto', 'x', unittest.mock.Mock(side_effect=PermissionError),
                            None)
        self.kinds.KINDS.append(blocked)
        size = lambda world, path: int(path.split(os.sep)[-1][:8]) * 10**9 if path in chats else 0
        with unittest.mock.patch.object(test_wipe_copies.wipe_copies, 'find', lambda world: (copies, [], [])), \
                unittest.mock.patch.object(wipe, 'sizeof', size), \
                unittest.mock.patch.object(wipe, 'used', lambda *a, **k: None):
            told = wipe.listing(self.world)
        self.assertLess(len(told), 9000)
        lines = told.splitlines()
        for paths in (chats, [c.path for c in copies]):
            shown = [line.split(': ')[0].strip() for line in lines if line.split(': ')[0].strip() in paths]
            self.assertEqual(shown, paths[:-11:-1])
        rest = sum(range(490))
        self.assertIn(f'  490 more temp files of ended chats, {wipe.gb(rest * 10**9)} in all', lines)
        self.assertIn(f'  490 more spare repo copies, {wipe.gb(rest * 10**9)} in all', lines)
        self.assertIn('Needs your answer:', lines)
        self.assertIn('Not checked:', lines)
        self.assertIn('  download caches: not checked: no permission', lines)

    def test_r7_a_running_chat_is_listed_with_why_and_other_folders_are_not(self):
        chat = os.path.dirname(write(os.path.join(self.temp, '-proj', self.SID, 'f')))
        write(os.path.join(self.temp, '-proj', 'notes', 'f'))
        write(os.path.join(self.config, 'sessions', '1.json'), json.dumps({'pid': 7, 'sessionId': self.SID}))
        self.procs = [wipe.Proc(7, 'claude', '', ())]
        self.world.now += 2 * DAY
        items, kept, _ = self.find()
        self.assertEqual((items, [k.path for k in kept]), ([], [chat]))
        self.assertNotIn('listed only', kept[0].why)


class Logs(Table):
    kind_id = 'logs'
    XCODE = 'Library/Developer/Xcode'

    def skipped(self):
        return {os.path.relpath(k.path, self.home): k.why for k in self.find()[1]}

    def delete_all(self):
        for item in self.find()[0]:
            self.assertIsNone(self.delete(item), item.path)

    def test_r9_a_folder_that_cannot_be_entered_does_not_stop_the_other_logs(self):
        log = write(self.p('Library/Logs/app.log'))
        write(self.p('Library/Logs/shut/sub/x.log'))
        write(self.p('Library/Logs/flat/x.log'))
        for name in ('shut', 'flat'):
            os.chmod(self.p('Library/Logs', name), 0o444)
            self.addCleanup(os.chmod, self.p('Library/Logs', name), 0o700)
        self.assertEqual([i.path for i in self.find()[0]], [log])
        self.assertEqual(self.skipped(), {'Library/Logs/shut': wipe_kinds.NO_ACCESS,
                                          'Library/Logs/flat': wipe_kinds.NO_ACCESS})

    def test_r19_a_kept_database_is_told_once_for_its_folder(self):
        for name in ('x.db', 'x.db-wal', 'app.log'):
            write(self.p('Library/Logs/a', name))
        self.assertEqual(self.skipped(), {'Library/Logs/a': wipe_kinds.DATA})

    def test_r3_credentials_deep_under_the_logs_folder_stay(self):
        kept = [write(self.p('Library/Logs/a/b', name)) for name in ('.aws/c.log', '.env', 'server.PEM')]
        write(self.p('Library/Logs/a/b/app.log'))
        self.assertEqual(self.found(), ['home/Library/Logs/a/b/app.log'])
        self.assertEqual(self.skipped(), {'Library/Logs/a/b/.aws': wipe.SECRET, 'Library/Logs/a/b': wipe.SECRET})
        for path in kept:
            self.assertTrue(self.forged(path), path)

    def test_r9_logs_and_leftovers_go_xcode_archives_and_the_diagnosticreports_folder_stay(self):
        gone = [write(self.p('Library/Logs/app.log')), write(self.p('Library/Logs/DiagnosticReports/a.ips'))]
        built, support = self.p(self.XCODE, 'DerivedData/App-x'), self.p(self.XCODE, 'iOS DeviceSupport/17.0')
        write(os.path.join(built, 'f'))
        write(os.path.join(support, 'f'))
        archive = write(self.p(self.XCODE, 'Archives/2027/a.xcarchive/Info.plist'))
        self.assertEqual(sorted(i.path for i in self.find()[0]), sorted(gone + [built, support]))
        self.delete_all()
        self.assertFalse(any(map(os.path.exists, gone + [built, support])))
        self.assertTrue(os.path.isdir(self.p('Library/Logs/DiagnosticReports')))
        self.assertTrue(os.path.exists(archive))
        for path in (archive, os.path.dirname(archive), self.p('Library/Logs/DiagnosticReports'),
                     self.p(self.XCODE, 'DerivedData'), self.p(self.XCODE, 'Archives/2027')):
            self.assertTrue(self.forged(path), path)
        self.assertEqual(ROWS['logs'].runs, 'auto')

    def test_r9_a_log_held_open_stays(self):
        path = write(self.p('Library/Logs/app.log'))
        self.procs = [wipe.Proc(7, 'server', '', (path,))]
        self.assertEqual(self.found(), [])
        self.assertIn('open', self.skipped()['Library/Logs/app.log'])
        self.assertTrue(os.path.exists(path))

    def test_r9_no_database_and_no_part_of_one_is_deleted(self):
        named = write(self.p('Library/Logs/a/x.db'))
        headed = write(self.p('Library/Logs/a/events'), 'SQLite format 3\x00')
        cluster = [write(self.p('Library/Logs/pg', n)) for n in ('PG_VERSION', 'base/1/2619')]
        level = [write(self.p('Library/Logs/level', n)) for n in ('CURRENT', 'MANIFEST-000001', '000003.log')]
        kept = [named, named + '-wal', named + '-shm', headed, headed + '-wal', headed + '-journal'] + cluster + level
        for path in kept:
            if not os.path.exists(path):
                write(path)
        write(self.p('Library/Logs/b/app.log'))
        self.assertEqual(self.found(), ['home/Library/Logs/b/app.log'])
        for path in kept:
            self.assertTrue(self.forged(path), path)
        self.delete_all()
        self.assertTrue(all(map(os.path.exists, kept)))

    def test_r9_a_folder_with_a_database_stays_whole(self):
        kept = databases(self.p('Library/Logs/app'))
        log = write(self.p('Library/Logs/other/app.log'))
        for path in kept:
            self.assertTrue(self.forged(path), path)
        self.delete_all()
        self.assertEqual([p for p in kept if not os.path.exists(p)], [])
        self.assertFalse(os.path.exists(log))

    def test_r9_a_database_in_the_logs_folder_itself_lets_only_logs_go(self):
        kept = [write(self.p('Library/Logs', n)) for n in ('chroma.sqlite3', '0a1b/data_level0.bin', 'undo_001')]
        gone = [write(self.p('Library/Logs', n)) for n in ('app.log', 'app/b.log', 'DiagnosticReports/a.ips')]
        self.delete_all()
        self.assertEqual([p for p in kept if not os.path.exists(p)], [])
        self.assertEqual([p for p in gone if os.path.exists(p)], [])

    def test_r9_a_cluster_in_the_logs_folder_itself_keeps_everything(self):
        kept = [write(self.p('Library/Logs', n)) for n in ('MANIFEST-000001', '000003.log', 'app/b.log')]
        self.assertEqual(self.found(), [])
        self.assertTrue(all(self.forged(p) for p in kept))

    def test_r9_a_cloud_placeholder_is_not_read_to_find_out(self):
        path = write(self.p('Library/Logs/app.log'))
        with unittest.mock.patch.object(wipe, 'dataless', lambda s: True), \
                unittest.mock.patch.object(wipe_kinds, 'data_head', side_effect=AssertionError('read')):
            self.assertEqual(self.forged(path), wipe.CLOUD_ONLY)

    def test_r9_a_running_xcode_keeps_its_leftovers(self):
        write(self.p(self.XCODE, 'DerivedData/App-x/f'))
        self.procs = [wipe.Proc(7, '/Applications/Xcode.app/Contents/MacOS/Xcode', '', ())]
        self.assertEqual(self.found(), [])

    def test_r9_a_folder_that_cannot_be_read_is_not_checked(self):
        folder = os.path.dirname(write(self.p('Library/Logs/locked/a.log')))
        os.chmod(folder, 0)
        self.assertIn('not checked', self.skipped()['Library/Logs/locked'])

    def test_r9_a_link_is_not_followed(self):
        target = write(os.path.join(self.temp, 'elsewhere', 'keep'))
        os.makedirs(self.p('Library/Logs'))
        os.symlink(os.path.dirname(target), self.p('Library/Logs/link'))
        write(self.p('Library/Logs/app.log'))
        self.assertEqual(self.found(), ['home/Library/Logs/app.log'])
        self.delete_all()
        self.assertTrue(os.path.exists(target))


class Installers(Table):
    kind_id = 'installers'

    def skipped(self):
        return {os.path.relpath(k.path, self.home): k.why for k in self.find()[1]}

    def test_r10_old_installers_in_downloads_go_and_nothing_else(self):
        gone = [write(self.p('Downloads', name)) for name in ('a.dmg', 'b.PKG', 'c.mpkg', 'd.xip')]
        stays = [write(self.p('Downloads', name)) for name in ('photo.jpg', 'sub/e.dmg', 'f.pkg/inside')]
        stays.append(write(self.p('Documents/g.dmg')))
        os.symlink(stays[-1], self.p('Downloads/link.dmg'))
        self.world.now += 31 * DAY
        self.assertEqual(sorted(i.path for i in self.find()[0]), gone)
        for item in self.find()[0]:
            self.assertIsNone(self.delete(item))
        self.assertFalse(any(map(os.path.exists, gone)))
        self.assertTrue(all(map(os.path.exists, stays + [self.p('Downloads/link.dmg')])))
        self.assertEqual(ROWS['installers'].runs, 'typed')

    def test_r10_the_30_days_count_from_the_date_added_not_the_file_date(self):
        os.utime(write(self.p('Downloads/a.dmg')), (0, 0))
        self.assertEqual(self.found(), [])
        self.world.now += 29 * DAY
        self.assertEqual(self.found(), [])
        self.world.now += 2 * DAY
        self.assertEqual(self.found(), ['home/Downloads/a.dmg'])

    def test_r10_an_unknown_date_added_stays(self):
        write(self.p('Downloads/a.dmg'))
        self.world.now += 31 * DAY
        with unittest.mock.patch.object(wipe_kinds, 'added', return_value=0):
            self.assertEqual(self.found(), [])

    def test_r10_an_encrypted_disk_image_stays(self):
        paths = [write(self.p('Downloads/new.dmg'), 'encrcdsa' + 'x' * 20),
                 write(self.p('Downloads/old.dmg'), 'x' * 20 + 'cdsaencr')]
        self.world.now += 31 * DAY
        self.assertEqual(self.found(), [])
        for path in paths:
            self.assertIn('encrypted', self.forged(path))

    def test_r10_a_cloud_placeholder_is_never_read(self):
        path = write(self.p('Downloads/a.dmg'))
        os.chflags(path, stat.UF_NODUMP)   # stands in for SF_DATALESS, which only the system can set
        self.world.now += 31 * DAY
        with unittest.mock.patch.object(wipe, 'DATALESS', stat.UF_NODUMP), \
                unittest.mock.patch('builtins.open', wraps=open) as opened:
            self.assertEqual(self.found(), [])
            self.assertTrue(self.forged(path))
        self.assertNotIn(path, [call.args[0] for call in opened.call_args_list])

    def test_r10_downloads_without_permission_is_not_checked(self):
        write(self.p('Downloads/a.dmg'))
        os.chmod(self.p('Downloads'), 0)
        self.assertIn('not checked', self.skipped()['Downloads'])


class Asked(Table):
    def setUp(self):
        super().setUp()
        self.kinds.KINDS = [ROWS['models'], ROWS['unknown']]   # the engine in this test knows only the real two
        patch = unittest.mock.patch.object(wipe_kinds, 'BIG', 1)
        patch.start()
        self.addCleanup(patch.stop)

    def manifest(self, name, *digits):
        """A made up Ollama model whose layers are the blobs of these digits."""
        for d in digits:
            write(self.blob(d))
        return write(self.p('.ollama/models/manifests/registry.test/library', name, '1b'),
                     json.dumps({'config': {'digest': 'sha256:' + digits[0] * 64},
                                 'layers': [{'digest': 'sha256:' + d * 64} for d in digits[1:]]}))

    def blob(self, digit):
        return self.p('.ollama/models/blobs/sha256-' + digit * 64)

    def asked(self):
        return {os.path.relpath(a.path, self.home): a for a in self.find()[2]}

    def answer(self, idx, path, verdict):
        row = next(r for r in idx['asks'] if r['path'] == path)
        return wipe.answer(self.world, verdict, wipe.book(self.world)['by'][wipe.key_of(row)])

    def typed(self):
        with unittest.mock.patch.object(wipe, 'claim', return_value=True):
            return wipe.wipe(self.world, 'x')


class Models(Asked):
    kind_id = 'models'

    def test_r11_each_downloaded_model_is_one_question_with_a_pro_and_a_con(self):
        write(self.p('.cache/huggingface/hub/models--org--tiny/blobs/a'))
        write(self.p('.cache/huggingface/hub/datasets--org--data/blobs/a'))
        write(self.p('.lmstudio/models/pub/lm/w.gguf'))
        write(self.p('.cache/lm-studio/models/pub/old/w.gguf'))
        write(self.p('.cache/whisper/base.pt'))
        write(self.p('.cache/torch/hub/checkpoints/net.pth'))
        self.manifest('toy', 'a', 'b')
        asked = self.asked()
        self.assertEqual(sorted(a.what for a in asked.values()), [
            'Hugging Face model org/tiny', 'LM Studio model pub/lm', 'LM Studio model pub/old',
            'Ollama model toy:1b', 'Torch model net.pth', 'Whisper model base.pt'])
        self.assertTrue(all(a.pro and a.con and a.size for a in asked.values()))
        self.assertEqual(len({a.key for a in asked.values()}), 6)
        self.assertEqual((ROWS['models'].number, ROWS['models'].runs), (8, 'ask'))
        self.assertEqual(self.find()[0], [])

    def test_r11_a_yes_deletes_and_a_no_is_remembered_and_never_asked_again(self):
        yes = os.path.dirname(write(self.p('.cache/huggingface/hub/models--org--yes/a')))
        no = write(self.p('.cache/whisper/no.pt'))
        idx = wipe.scan(self.world)
        self.assertEqual(len(wipe.question_lines(self.world, wipe.open_questions(self.world, idx))), 2)
        self.answer(idx, yes, 'yes')
        self.answer(idx, no, 'no')
        self.assertTrue(os.path.exists(yes))
        self.typed()
        self.assertFalse(os.path.exists(yes))
        self.assertTrue(os.path.exists(no))
        self.world.now += 40 * DAY
        self.world.found = None
        self.assertEqual(wipe.open_questions(self.world, wipe.scan(self.world)), [])
        self.typed()
        self.assertTrue(os.path.exists(no))

    def test_r11_ollama_blobs_another_model_uses_stay(self):
        gone = self.manifest('one', 'a', 'b', 'c')
        stays = self.manifest('two', 'd', 'b')
        item = self.item(gone)
        self.assertIsNone(self.delete(item))
        self.assertEqual([os.path.exists(p) for p in (gone, self.blob('a'), self.blob('c'))], [False] * 3)
        self.assertTrue(all(map(os.path.exists, (stays, self.blob('b'), self.blob('d')))))

    def item(self, path):
        row = next(a for a in self.find()[2] if a.path == path)
        return wipe.Item('models', row.path, row.size, row.what)

    def test_r11_an_unreadable_manifest_keeps_all_ollama_models(self):
        path = self.manifest('one', 'a', 'b')
        item = self.item(path)
        bad = self.p('.ollama/models/manifests/registry.test/library/bad/1b')
        for text in ('not json', json.dumps({'config': {'digest': 'sha256:../../x'}, 'layers': []}), '[]'):
            write(bad, text)
            self.assertEqual(self.find()[2], [], text)
            self.assertIn('cannot be read', {k.why for k in self.find()[1]}.pop())
            self.assertIn('cannot be read', self.delete(item))
        self.assertTrue(all(map(os.path.exists, (path, self.blob('a'), self.blob('b')))))

    def test_r11_a_blob_in_use_keeps_the_whole_model(self):
        path = self.manifest('one', 'a', 'b')
        item = self.item(path)
        self.procs.append(wipe.Proc(7, 'ollama runner --model ' + self.blob('b'), self.box, []))
        self.assertEqual(self.find()[2], [])
        self.assertIn('process', self.delete(item))
        self.assertTrue(all(map(os.path.exists, (path, self.blob('a'), self.blob('b')))))


class Unknown(Asked):
    kind_id = 'unknown'

    def test_r11_big_unknown_folders_are_asked_about(self):
        for path in ('Library/Caches/acme/data', '.cache/widget/data', '.toy/stuff/data'):
            write(self.p(path))
        write(self.p('.toy/a-file'))
        write(self.p('Documents/folder/data'))
        asked = self.asked()
        self.assertEqual(sorted(asked), ['.cache/widget', '.toy/stuff', 'Library/Caches/acme'])
        self.assertTrue(all(a.pro and a.con and not a.what for a in asked.values()))
        self.assertEqual((ROWS['unknown'].number, ROWS['unknown'].runs), (8, 'ask'))
        with unittest.mock.patch.object(wipe_kinds, 'BIG', 500_000_000):
            self.assertEqual(self.asked(), {})

    def test_r11_own_data_repos_and_known_places_are_never_asked_about(self):
        names = ('.git/HEAD', 'chats/a', 'history.jsonl', 'sessions/a', 'settings.json', 'credentials', 'config.json',
                 'a/b/Settings.toml', 'a/config')
        paths = [write(self.p('.toy', f'n{i}', name)) for i, name in enumerate(names)]
        paths += [write(self.p(path)) for path in (
            '.toy/bare/HEAD', '.toy/sessions/a', '.local/share/a', '.ollama/models/a', '.lmstudio/hub/a', '.ssh/keys/a',
            '.npm/_cacache/a', '.cache/uv/a', '.cache/huggingface/hub/a', 'Library/Caches/com.apple.x/a',
            'Library/Caches/Google/Chrome/a', 'Library/Caches/acme.ShipIt/a')]
        write(self.p('.toy/bare/objects/a'))
        write(self.p('.toy/bare/refs/a'))
        self.assertEqual(self.asked(), {})
        for path in paths:
            folder = os.path.join(self.home, *os.path.relpath(path, self.home).split(os.sep)[:2])
            self.assertTrue(self.forged(folder), folder)

    def test_r3_database_servers_vm_tools_and_docker_are_never_asked_about(self):
        paths = ('.postgres/data/main.sqlite', '.lima/colima/diffdisk', '.colima/default/a', '.orbstack/data/a',
                 '.tart/vms/a', '.minikube/machines/a', '.mongodb/data/a', 'Library/Caches/colima/a')
        for path in paths:
            write(self.p(path))
        self.assertEqual(self.asked(), {})
        for path in paths:
            self.assertTrue(self.forged(self.p(*path.split('/')[:3 if path.startswith('Library') else 2])), path)

    def test_r3_a_database_or_vm_disk_anywhere_inside_is_known_by_its_name(self):
        names = ('a.sqlite3', 'a.DB', 'a.db-wal', 'dump.rdb', 'a.ibd', 'PG_VERSION', 'ibdata1', 'WiredTiger',
                 'MANIFEST-000001', 'a.qcow2', 'Docker.raw', 'a.vmdk', 'a.img', 'a.sparsebundle/x', 'diffdisk',
                 'volumes/v/_data/x')
        for i, name in enumerate(names):
            write(self.p('.toy', f'n{i}', 'a/b/c/d', name))
        self.assertEqual(self.asked(), {})

    def test_r3_a_database_or_vm_disk_is_known_by_its_first_bytes(self):
        heads = (b'SQLite format 3\x00', b'QFI\xfb', b'KDMV', b'vhdxfile', b'REDIS0011', b'\0' * 8 + b'DUCK',
                 b'\0' * 510 + b'\x55\xaa', b'\0' * 1080 + b'\x53\xef')
        for i, data in enumerate(heads):
            with open(write(self.p('.toy', f'n{i}', 'blob')), 'wb') as f:
                f.write(data + b'\0' * 16)
        self.assertEqual(self.asked(), {})

    def test_r3_a_database_that_came_after_the_yes_keeps_the_folder(self):
        path = os.path.dirname(write(self.p('.cache/widget/data')))
        item = wipe.Item('unknown', path, 1, '')
        self.assertEqual(list(self.asked()), ['.cache/widget'])
        write(os.path.join(path, 'deep/er/still/main.sqlite'))
        self.assertIn('database', self.delete(item))
        self.assertTrue(os.path.exists(path))

    def test_r18_a_placeholder_in_an_unknown_folder_is_never_read(self):
        path = write(self.p('.toy/stuff/a/b/c/d/blob'))
        os.chflags(path, stat.UF_NODUMP)
        with unittest.mock.patch.object(wipe, 'DATALESS', stat.UF_NODUMP), \
                unittest.mock.patch('builtins.open', wraps=open) as opened:
            self.assertEqual(self.asked(), {})
            self.assertTrue(self.forged(self.p('.toy/stuff')))
        self.assertNotIn(path, [call.args[0] for call in opened.call_args_list])

    def test_r11_a_folder_that_cannot_be_read_is_not_checked(self):
        write(self.p('.toy/stuff/inner/a'))
        os.chmod(self.p('.toy/stuff/inner'), 0)
        self.assertEqual(self.asked(), {})
        self.assertIn('not checked', self.find()[1][0].why)

    def test_r11_a_haiku_sort_gives_words_and_never_a_delete(self):
        path = os.path.dirname(write(self.p('.cache/widget/data')))
        self.reply = json.dumps({'what': 'widget junk', 'pro': 'big', 'con': 'none', 'answer': 'yes', 'delete': True})
        wipe.sweep(self.world)
        self.world.now += 2 * DAY
        self.world.found = None
        wipe.sweep(self.world)
        self.typed()
        self.assertTrue(os.path.exists(path))
        self.assertEqual(wipe.load(self.world, 'rules.json', {}), {})
        idx = wipe.index(self.world)
        line = wipe.question_lines(self.world, wipe.open_questions(self.world, idx))[0]
        self.assertIn('widget junk', line)
        self.assertIn('Pro: big. Con: none.', line)

    def test_r11_a_yes_deletes_an_unknown_folder(self):
        path = os.path.dirname(write(self.p('.cache/widget/data')))
        idx = wipe.scan(self.world)
        wipe.question_lines(self.world, wipe.open_questions(self.world, idx))
        self.answer(idx, path, 'yes')
        self.typed()
        self.assertFalse(os.path.exists(path))


class Trash(Table):
    kind_id = 'trash'

    def skipped(self):
        return {os.path.relpath(k.path, self.home): k.why for k in self.find()[1]}

    def test_r12_what_went_into_the_trash_30_days_ago_goes(self):
        os.utime(write(self.p('old.txt')), (0, 0))
        os.makedirs(self.p('.Trash'))
        os.rename(self.p('old.txt'), self.p('.Trash/old.txt'))
        write(self.p('.Trash/folder/inner'))
        write(self.p('.Trash/.DS_Store'))
        self.world.now += 29 * DAY
        self.assertEqual(self.found(), [])
        self.world.now += 2 * DAY
        self.assertEqual(self.found(), ['home/.Trash/folder', 'home/.Trash/old.txt'])
        for item in self.find()[0]:
            self.assertIsNone(self.delete(item))
        self.assertEqual(os.listdir(self.p('.Trash')), ['.DS_Store'])
        self.assertEqual((ROWS['trash'].number, ROWS['trash'].runs), (9, 'typed'))

    def test_r3_credential_folders_in_the_trash_stay(self):
        kept = [write(self.p('.Trash', *parts)) for parts in (('.aws', 'c'), ('.GnuPG', 'c'), ('old', 'deep', '.ssh', 'c'))]
        link = self.p('.Trash/other/.kube')
        os.makedirs(os.path.dirname(link))
        os.symlink(self.box, link)
        self.world.now += 31 * DAY
        self.assertEqual(self.found(), [])
        for top in ('.aws', '.GnuPG', 'old', 'other'):
            self.assertTrue(self.delete(wipe.Item('trash', self.p('.Trash', top), 1, 'x', self.home)), top)
        self.assertTrue(all(map(os.path.lexists, [*kept, link])))

    def test_r12_an_unknown_date_added_stays(self):
        path = write(self.p('.Trash/a'))
        self.world.now += 31 * DAY
        with unittest.mock.patch.object(wipe_kinds, 'added', return_value=0):
            self.assertEqual(self.found(), [])
            self.assertIn('cannot be told', self.forged(path))

    def test_r12_a_link_stays_and_no_link_is_followed(self):
        target = write(os.path.join(self.temp, 'elsewhere', 'keep'))
        os.makedirs(self.p('.Trash/folder'))
        os.symlink(os.path.dirname(target), self.p('.Trash/folder/link'))
        os.symlink(os.path.dirname(target), self.p('.Trash/link'))
        self.world.now += 31 * DAY
        self.assertEqual(self.found(), ['home/.Trash/folder'])
        self.assertEqual(self.skipped(), {'.Trash/link': 'it is a link'})
        self.assertIsNone(self.delete(self.find()[0][0]))
        self.assertTrue(os.path.exists(target))
        self.assertTrue(os.path.islink(self.p('.Trash/link')))

    def test_r12_only_things_directly_in_the_trash_qualify(self):
        paths = [write(self.p('.Trash/folder/inner')), write(self.p('Documents/a'))]
        self.world.now += 31 * DAY
        for path in paths:
            self.assertEqual(self.forged(path), wipe_kinds.OTHER)

    def test_r12_a_trash_without_permission_is_not_checked(self):
        write(self.p('.Trash/a'))
        os.chmod(self.p('.Trash'), 0)
        self.assertIn('not checked', self.skipped()['.Trash'])
