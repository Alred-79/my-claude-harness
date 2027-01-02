"""The engine's delete and its in use checks (docs/specs/wipe.md R2, R3, R17). Fixtures only: no real folder, process
list, tool or wipe. `wipe_kinds` is a stub."""
import contextlib, importlib.util, json, os, plistlib, random, shutil, stat, subprocess, sys, tempfile, time, types
import unittest, unittest.mock

import testkit
import wipe

FIXTURES = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'fx'))
BASE = (FIXTURES if os.path.isdir(FIXTURES)
        else '/var/tmp' if os.path.realpath(tempfile.gettempdir()).startswith('/private/tmp') else None)
DAY = 86400


def write(path, text='x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)
    return path


class Box(unittest.TestCase):
    def setUp(self):
        self.box = os.path.realpath(tempfile.mkdtemp(dir=BASE))
        self.addCleanup(self.drop)
        self.home, self.temp, self.state = (os.path.join(self.box, n) for n in ('home', 'temp', 'state'))
        self.config = os.path.join(self.home, '.claude')
        for folder in (self.home, self.temp, self.state, self.config):
            os.makedirs(folder)
        self.ran, self.procs, self.cron, self.held = [], [], '', []
        self.battery = "Now drawing from 'AC Power'\n"
        self.items, self.asks, self.kept, self.why = [], [], [], None
        self.world = self.build()
        self.kinds = types.ModuleType('wipe_kinds')
        self.kinds.KINDS = [self.kind('caches', 1, 'auto'), self.kind('installers', 7, 'typed'),
                            self.kind('models', 8, 'ask')]
        for patch in (unittest.mock.patch.dict(sys.modules, wipe_kinds=self.kinds),
                      unittest.mock.patch.object(wipe.sys, 'platform', 'darwin'),
                      unittest.mock.patch.object(wipe.os, 'nice', lambda n: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def drop(self):
        for at, folders, _ in os.walk(self.box):
            for name in folders:
                with contextlib.suppress(OSError):
                    if not os.path.islink(os.path.join(at, name)):
                        os.chmod(os.path.join(at, name), 0o700)
        shutil.rmtree(self.box, True)

    def build(self):
        return wipe.World(home=self.home, temp=self.temp, state=self.state, config=self.config, now=time.time(),
                          run=self.run_command, processes=lambda: self.procs, crontab=lambda: self.cron,
                          jobs=lambda: self.held)

    def run_command(self, argv, **kwargs):
        self.ran.append(argv)
        out = self.battery if 'pmset' in argv[0] else getattr(self, 'reply', '{}')
        return unittest.mock.Mock(returncode=0, stdout=out, stderr='')

    def kind(self, ident, number, runs, **more):
        def find(world):
            mine = [i for i in self.items if i.kind == ident]
            return mine, list(self.kept) if number == 1 else [], list(self.asks) if runs == 'ask' else []
        return wipe.Kind(ident, number, ident.title(), runs, 'download it again', find,
                         lambda world, item: self.why, **more)

    def p(self, *parts):
        return os.path.join(self.home, *parts)

    def tree(self, *parts):
        """A folder with a file in it, below home."""
        path = self.p(*(parts or ('code', 'app', 'node_modules')))
        write(os.path.join(path, 'pkg', 'index.js'), 'a' * 100)
        return path

    def item(self, path, kind='caches', size=100):
        return wipe.Item(kind, path, size, 'rebuildable')

    def remove(self, path, root=None, still=lambda: None):
        return wipe.remove(self.world, root or self.home, path, still)

    def log(self):
        try:
            with open(os.path.join(self.state, 'wipe', 'log')) as f:
                return [json.loads(line) for line in f]
        except FileNotFoundError:
            return []

    def bin(self, root=None):
        return os.path.join(root or self.home, wipe.TRASH)


class Delete(Box):
    def test_r2_a_tree_is_removed_and_logged(self):
        path = self.tree()
        self.assertIsNone(self.remove(path))
        self.assertFalse(os.path.lexists(path))
        self.assertTrue(os.path.isdir(os.path.dirname(path)))
        self.assertEqual([], os.listdir(self.bin()))
        self.assertEqual(path, self.log()[0]['path'])

    def test_r2_a_single_file_is_removed(self):
        path = write(self.p('Downloads', 'a.dmg'))
        self.assertIsNone(self.remove(path))
        self.assertFalse(os.path.lexists(path))

    def test_r2_nothing_outside_the_roots_is_touched(self):
        outside = write(os.path.join(self.box, 'other', 'a'))
        sneaky = os.path.join(self.temp, 'p', '..', '..', 'other')
        for path, root in ((os.path.dirname(outside), self.home), (sneaky, self.temp), (self.home, self.home),
                           (os.path.dirname(outside), self.box), (self.temp, self.temp)):
            self.assertTrue(self.remove(path, root), path)
        self.assertTrue(os.path.exists(outside))

    def test_r2_a_link_on_the_way_is_not_followed(self):
        real = os.path.join(self.box, 'elsewhere')
        write(os.path.join(real, 'node_modules', 'a'))
        os.symlink(real, self.p('link'))
        self.assertTrue(self.remove(self.p('link', 'node_modules')))
        self.assertTrue(os.path.exists(os.path.join(real, 'node_modules', 'a')))

    def test_r2_a_link_as_the_item_stays_and_so_does_its_target(self):
        real = os.path.join(self.box, 'elsewhere')
        write(os.path.join(real, 'a'))
        os.makedirs(self.p('code'))
        os.symlink(real, self.p('code', 'node_modules'))
        self.assertTrue(self.remove(self.p('code', 'node_modules')))
        self.assertTrue(os.path.islink(self.p('code', 'node_modules')))
        self.assertTrue(os.path.exists(os.path.join(real, 'a')))

    def test_r2_a_link_inside_is_removed_without_its_target(self):
        real = os.path.join(self.box, 'elsewhere')
        write(os.path.join(real, 'a'))
        path = self.tree()
        os.symlink(real, os.path.join(path, 'out'))
        os.symlink(real, os.path.join(path, 'pkg', 'out'))
        self.assertIsNone(self.remove(path))
        self.assertTrue(os.path.exists(os.path.join(real, 'a')))

    def test_r2_a_read_only_folder_inside_is_still_emptied_and_one_outside_keeps_its_mode(self):
        real = os.path.join(self.box, 'elsewhere')
        os.makedirs(real)
        os.chmod(real, 0o500)
        path = self.tree()
        os.symlink(real, os.path.join(path, 'out'))
        os.chmod(os.path.join(path, 'pkg'), 0o500)
        self.assertIsNone(self.remove(path))
        self.assertFalse(os.path.lexists(path))
        self.assertEqual(0o500, os.stat(real).st_mode & 0o777)

    def test_r2_another_volume_or_owner_on_the_way_or_inside_keeps_it(self):
        path = self.tree()
        with unittest.mock.patch.object(wipe.os, 'getuid', lambda: os.stat(self.home).st_uid + 1):
            self.assertTrue(self.remove(path))
        self.assertTrue(os.path.exists(path))

    def test_r2_no_log_no_delete(self):
        path = self.tree()
        os.makedirs(os.path.join(self.state, 'wipe', 'log'))
        self.assertIn('log', self.remove(path))
        self.assertTrue(os.path.exists(os.path.join(path, 'pkg', 'index.js')))

    def test_r2_a_file_edited_after_it_was_looked_at_keeps_the_item(self):
        path = self.tree()

        def edit():
            write(os.path.join(path, 'pkg', 'index.js'), 'changed')
        self.assertIn('changed', self.remove(path, still=edit))
        self.assertTrue(os.path.exists(os.path.join(path, 'pkg', 'index.js')))
        self.assertIn('not deleted', self.log()[-1]['why'])

    def test_r2_a_file_added_while_it_was_moved_puts_it_back(self):
        path = self.tree()
        real = os.rename

        def rename(a, b, **fds):
            real(a, b, **fds)
            if str(b).startswith('held-'):
                write(os.path.join(self.bin(), b, 'new'))
        with unittest.mock.patch.object(wipe.os, 'rename', rename):
            self.assertIn('put back', self.remove(path))
        self.assertTrue(os.path.exists(os.path.join(path, 'new')))

    def test_r2_the_kind_s_reason_keeps_it(self):
        path = self.tree()
        self.assertEqual('no', self.remove(path, still=lambda: 'no'))
        self.assertTrue(os.path.exists(path))

    def test_r2_a_trash_that_is_a_link_or_open_to_others_deletes_nothing(self):
        path = self.tree()
        os.makedirs(os.path.join(self.box, 'away'))
        os.symlink(os.path.join(self.box, 'away'), self.bin())
        self.assertTrue(self.remove(path))
        os.unlink(self.bin())
        os.mkdir(self.bin())
        os.chmod(self.bin(), 0o777)
        self.assertTrue(self.remove(path))
        self.assertTrue(os.path.exists(path))

    def test_r2_only_what_its_name_says_is_emptied_from_the_trash(self):
        os.mkdir(self.bin(), 0o700)
        stray = write(os.path.join(self.bin(), '1-2-3', 'a'))
        held = write(os.path.join(self.bin(), 'held-x', 'a'))
        done = self.tree('done')
        s = os.stat(done)
        os.rename(done, os.path.join(self.bin(), f'{s.st_dev}-{s.st_ino}-7'))
        wipe.finish(self.world)
        self.assertEqual(['1-2-3', 'held-x'], sorted(os.listdir(self.bin())))
        self.assertTrue(os.path.exists(stray) and os.path.exists(held))

    def test_r2_what_another_tool_holds_in_the_temp_trash_is_left_and_not_told(self):
        os.mkdir(self.bin(self.temp), 0o700)
        held = write(os.path.join(self.bin(self.temp), 'held-1-2-3', 'a'))
        self.assertEqual(wipe.finish(self.world), [])
        self.assertTrue(os.path.exists(held))


@unittest.skipUnless(sys.platform == 'darwin', 'file flags and ACLs of macOS')
class Locked(Box):
    def lock(self, path, flag=stat.UF_IMMUTABLE):
        os.chflags(path, flag)
        self.addCleanup(lambda: os.path.lexists(path) and os.chflags(path, 0))

    def whole(self):
        path = self.tree()
        for n in range(5):
            write(os.path.join(path, f'd{n}', 'f'))
        return path, sorted(os.walk(path))

    def stays(self, path, before):
        self.assertIn('locked', self.remove(path) or '')
        self.assertIn('locked', wipe.used(self.world, path) or '')
        self.assertEqual(before, sorted(os.walk(path)))

    def test_r2_a_locked_file_or_folder_inside_leaves_the_whole_item(self):
        for at, flag in ((('pkg', 'index.js'), stat.UF_IMMUTABLE), (('d3', 'f'), stat.UF_APPEND),
                         (('d3',), stat.UF_IMMUTABLE)):
            path, before = self.whole()
            self.lock(os.path.join(path, *at), flag)
            self.stays(path, before)
            os.chflags(os.path.join(path, *at), 0)

    def test_r2_an_acl_that_denies_the_delete_leaves_the_whole_item(self):
        path, before = self.whole()
        file = os.path.join(path, 'pkg', 'index.js')
        subprocess.run(['/bin/chmod', '+a', 'everyone deny delete', file], check=True)
        self.addCleanup(subprocess.run, ['/bin/chmod', '-N', file], capture_output=True)
        self.stays(path, before)

    def test_r2_a_locked_side_file_keeps_the_database(self):
        db = write(self.p('code', 'x', 'a.db'))
        wal = write(db + '-wal')
        self.lock(wal)
        self.assertIn('locked', self.remove(db) or '')
        self.assertIn('locked', wipe.used(self.world, db) or '')
        self.assertTrue(os.path.exists(db) and os.path.exists(wal))

    def test_r19_a_database_with_a_link_for_a_side_file_is_not_deleted_and_called_skipped(self):
        db = write(self.p('code', 'x', 'a.db'))
        os.symlink(write(self.p('code', 'x', 'elsewhere')), db + '-wal')
        self.assertEqual(self.remove(db), 'a side file of it is a link')
        self.assertTrue(os.path.exists(db) and os.path.islink(db + '-wal'))

    def test_r18_only_a_database_takes_its_side_files_with_it(self):
        folder = self.tree('code', 'x', 'out')
        plain = write(self.p('code', 'x', 'notes'))
        sides = [write(path + end) for path in (folder, plain) for end in ('-wal', '-shm')]
        self.assertIsNone(self.remove(folder))
        self.assertIsNone(self.remove(plain))
        self.assertTrue(all(map(os.path.exists, sides)))
        self.assertIsNone(self.remove(sides[0]))   # a file of its own, not a part of a database

    def test_r18_a_database_of_any_name_takes_its_side_files(self):
        db = write(self.p('code', 'x', 'Cookies'), 'SQLite format 3\x00rest')
        wal = write(db + '-wal')
        self.assertIsNone(self.remove(db))
        self.assertFalse(os.path.exists(wal))

    def test_r2_a_delete_that_fails_part_way_is_not_reported_as_kept_whole(self):
        path = self.tree()
        with unittest.mock.patch.object(wipe.os, 'rmdir', side_effect=PermissionError(1, 'no')):
            told = self.remove(path)
        self.assertIn('partly deleted', told)
        self.assertIn(wipe.TRASH, told)


class InUse(Box):
    def used(self, path):
        return wipe.used(self.build(), path)

    def proc(self, command='x', cwd='/', files=()):
        return wipe.Proc(99999999, command, cwd, tuple(files))

    def test_r3_a_free_folder_is_not_in_use(self):
        self.assertIsNone(self.used(self.tree()))

    def test_r3_an_open_file_a_working_folder_or_a_command_naming_it_keeps_it_in_any_case(self):
        path = self.tree()
        for proc in (self.proc(files=[os.path.join(path, 'pkg', 'index.js').upper()]), self.proc(cwd=path.upper()),
                     self.proc(cwd=os.path.dirname(path)), self.proc(f'node {path.upper()}/pkg/index.js')):
            self.procs = [proc]
            self.assertIn('process', self.used(path) or '', proc)
        self.procs = [self.proc(f'node {path}2/x', cwd=self.p('other'))]
        self.assertIsNone(self.used(path))

    def scanned(self, paths, project, procs):
        """held_open as it was: every item against every process and every open file. The answers must stay these."""
        wanted = {x for path in paths for x in (path, os.path.realpath(path))}
        for proc in procs:
            if any(wipe.under(f, x) for f in (*proc.files, proc.cwd) if f for x in wanted):
                return 'a process has it open or works in it'
            text = wipe.spelled(wipe.plain(proc.command))
            if any(wipe.names(text, x) for x in wanted):
                return 'a process names it'
            if project and proc.cwd and wipe.under(proc.cwd, project):
                return 'a process works in its project'
        return None

    def test_r3_r18_looking_up_gives_the_answers_of_the_scan_over_every_process(self):
        composed, split = 'caf\u00e9', 'cafe\u0301'
        places = [self.home, self.home + os.sep, os.sep, self.p('a'), self.p('a', 'b'), self.p('a', 'b') + os.sep,
                  self.p('a', 'bc'), self.p('a', 'B', 'c'), self.p('A', 'b', 'c', 'd'), self.p('a', 'b '),
                  self.p(composed), self.p(composed, 'x'), self.p(split), self.p(split.upper(), 'x'),
                  self.p('stra\u00dfe'), self.p('STRASSE', 'x'), self.p('q"uote'), self.p('quote')]
        procs = [self.proc(files=[place], cwd='') for place in places]
        procs += [self.proc(cwd=place) for place in places]
        procs += [self.proc(f'node {place}', cwd='') for place in places]
        procs += [self.proc(f'node {place}/in.js', cwd=place) for place in places]
        procs += [self.proc(cwd='', files=['', places[-1]]), self.proc(f'x={self.p("a", "b")},y', cwd=self.p('a'))]
        pick, seen = random.Random(3), set()
        for _ in range(1500):
            some = pick.sample(procs, pick.randrange(5))
            paths = pick.sample(places, pick.randrange(1, 3))
            project = pick.choice([None, *places])
            expected = self.scanned(paths, project, some)
            seen.add(expected)
            for reading in (some, wipe.Reading(some)):
                self.assertEqual(wipe.held_open(self.world, paths, project, reading), expected, (paths, project, some))
        self.assertEqual(len(seen), 4, seen)   # every answer came up
        reading = wipe.Reading(procs)
        for path in places:   # and with one reading asked about everything
            for project in (None, os.path.dirname(path)):
                self.assertEqual(wipe.held_open(self.world, [path], project, reading),
                                 self.scanned([path], project, procs), (path, project))

    def test_r3_r18_a_list_of_processes_changed_in_place_is_looked_at_again(self):
        path, procs = self.p('a'), []
        self.assertIsNone(wipe.held_open(self.world, [path], procs=procs))
        procs.append(self.proc(files=[path]))
        self.assertTrue(wipe.held_open(self.world, [path], procs=procs))

    def test_r18_an_item_is_not_compared_with_every_open_file(self):
        procs = [self.proc(cwd=self.p('w', str(n)), files=[self.p('o', str(n), str(m)) for m in range(20)])
                 for n in range(20)]
        with unittest.mock.patch.object(wipe, 'under', wraps=wipe.under) as under:
            for n in range(30):
                wipe.held_open(self.world, [self.p('free', str(n))], self.p('free'), procs)
        self.assertLess(under.call_count, 30)

    def test_r18_one_reading_spells_each_command_once_for_all_items(self):
        reading = wipe.Reading([self.proc(f'node {self.p("c", str(n))}') for n in range(20)])
        with unittest.mock.patch.object(wipe, 'spelled', wraps=wipe.spelled) as spelled:
            for n in range(30):
                wipe.held_open(self.world, [self.p('free', str(n))], procs=reading)
        self.assertEqual(spelled.call_count, 20)

    def test_r14_a_reading_from_a_second_copy_of_the_engine_is_not_worked_out_again(self):
        """Run as a script the engine is __main__, and wipe_kinds imports a second copy with a class of its own."""
        spec = importlib.util.spec_from_file_location('wipe_again', wipe.__file__)
        again = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(again)
        reading = again.Reading([self.proc(files=[self.p('o', 'x')])])
        with unittest.mock.patch.object(wipe, 'places', wraps=wipe.places) as mine, \
                unittest.mock.patch.object(again, 'places', wraps=again.places) as theirs:
            for _ in range(30):
                self.assertIsNone(wipe.held_open(self.world, [self.p('free')], procs=reading))
            self.assertTrue(wipe.held_open(self.world, [self.p('o')], procs=reading))
        self.assertEqual((mine.call_count, theirs.call_count), (0, 1))

    def odd_survey(self, pick, places):
        links = [(pick.choice(places), pick.choice(places)) for _ in range(pick.randrange(9))]
        return wipe.Survey([], [], links, [], True, [], [], [])

    def odd_places(self):
        composed, split = 'caf\u00e9', 'cafe\u0301'
        return [os.sep, '/h', '/h/a', '/h/A', '/h/a/b', '/h/a/bc', '/h/a/B/c', '/h/a/b ', f'/h/{composed}',
                f'/h/{composed}/x', f'/h/{split}', f'/h/{split.upper()}/x', '/h/stra\u00dfe', '/h/STRASSE/x',
                '/h/l', '/h/l/in', '/t', '/t/a']

    def test_r3_r14_the_paths_that_reach_a_thing_through_links_are_those_of_the_loop_over_every_link(self):
        places, pick, grown = self.odd_places(), random.Random(14), 0
        for _ in range(4000):
            survey = self.odd_survey(pick, places)
            start = set(pick.sample(places, pick.randrange(1, 4)))
            wanted = set(start)
            for link, target in survey.links:   # as it was
                wanted |= {link + x[len(target):] for x in list(wanted) if wipe.under(x, target)}
            self.assertEqual(survey.also_linked(set(start)), wanted, (survey.links, start))
            grown += len(wanted) > len(start) + 1
        self.assertGreater(grown, 100)

    def test_r3_r14_a_link_from_elsewhere_is_found_as_by_the_loop_over_every_link(self):
        places, pick, seen = self.odd_places(), random.Random(15), set()
        for _ in range(4000):
            survey = self.odd_survey(pick, places)
            path = pick.choice(places)
            project, real = wipe.project_of(self.world, path), os.path.realpath(path)
            expected = any(not wipe.under(link, path)
                           and (wipe.under(target, real) or project and target.casefold() == project.casefold())
                           for link, target in survey.links)
            self.world.found = survey
            self.assertEqual(wipe.linked(self.world, path) is not None, bool(expected), (survey.links, path))
            seen.add(bool(expected))
        self.assertEqual(seen, {True, False})

    def test_r3_processes_that_cannot_be_told_keep_everything(self):
        path = self.tree()
        self.procs = None
        self.assertTrue(self.used(path))

    def test_r3_a_process_that_starts_before_the_move_ends_puts_it_back(self):
        path = self.tree()
        reads = []

        def processes():
            reads.append(1)
            held = [n for n in os.listdir(self.bin()) if n.startswith('held-')] if os.path.isdir(self.bin()) else []
            return [self.proc(files=[os.path.join(self.bin(), held[0], 'pkg')])] if held else []
        self.world = self.build()
        self.world.processes = processes
        self.assertIn('put back', self.remove(path, still=lambda: wipe.used(self.world, path)))
        self.assertTrue(os.path.exists(path))

    def test_r3_the_crontab_keeps_it_however_the_path_is_written(self):
        path = self.tree('code', 'my app', 'node_modules')
        name = os.path.basename(self.home)
        os.symlink(self.p('code'), self.p('via'))
        for line in (f'"{path}"', '~/code/my\\ app/node_modules/x', '$HOME/code/my\\ app', '${HOME}/code/MY APP/node_modules',
                     'cd code/my\\ app && make', f'~{name}/code/my\\ app', 'cd ~/via/my\\ app && npm start',
                     f'{self.home}/via/my\\ app/node_modules/.bin/x'):
            self.cron = f'0 * * * * {line}\n'
            self.assertIn('crontab', self.used(path) or '', line)
        self.cron = '0 * * * * ~/code/other\n'
        self.assertIsNone(self.used(path))

    def test_r3_a_name_through_a_link_outside_the_roots_keeps_it(self):
        """As /tmp/claude-1 names /private/tmp/claude-1: the link is in neither root, so no survey sees it."""
        path = self.tree('temp-like', 'my app', 'out dir')
        short = os.path.join(self.box, 'short')
        os.symlink(self.p('temp-like'), short)
        named = os.path.join(short, 'my app', 'out dir', 'pkg', 'index.js')
        quoted = named.replace(' ', '\\ ')
        self.procs = [self.proc(f'python3 {named}')]
        self.assertIn('names it', self.used(path) or '', 'process')
        self.procs = [self.proc(f'x PYTHONPATH=/nowhere:{named.upper()}')]
        self.assertIn('names it', self.used(path) or '', 'environment')
        self.procs = []
        self.cron = f'0 * * * * python3 {quoted}\n'
        self.assertIn('crontab', self.used(path) or '')
        self.cron = ''
        plist = self.p('Library', 'LaunchAgents', 'x.plist')
        os.makedirs(os.path.dirname(plist))
        with open(plist, 'wb') as f:
            plistlib.dump({'ProgramArguments': ['python3', named]}, f)
        self.assertIn('LaunchAgent', self.used(path) or '')
        os.unlink(plist)
        for file, told in ((os.path.join(self.config, 'settings.json'), {'hooks': {'x': named}}),
                           (self.p('code', '.mcp.json'), {'mcpServers': {'s': {'command': named}}})):
            write(file, json.dumps(told))
            self.assertIn('config', self.used(path) or '', file)
            os.unlink(file)
        self.held = [json.dumps({'cmd': ['python3', named]})]
        self.assertIn('job', self.used(path) or '')
        self.held = []
        self.assertIsNone(self.used(path))

    def test_r3_a_crontab_that_cannot_be_read_keeps_everything(self):
        self.cron = None
        self.assertTrue(self.used(self.tree()))

    def test_r3_a_launch_agent_or_claude_config_naming_it_keeps_it(self):
        path = self.tree('code', 'a&b', 'node_modules')
        plist = self.p('Library', 'LaunchAgents', 'x.plist')
        os.makedirs(os.path.dirname(plist))
        with open(plist, 'wb') as f:
            plistlib.dump({'ProgramArguments': ['node', path + '/x.js']}, f)
        self.assertTrue(self.used(path))
        os.unlink(plist)
        for file, told in ((os.path.join(self.config, 'settings.json'), {'hooks': {'x': path}}),
                           (self.p('.claude.json'), {'projects': {'p': {'mcpServers': {'s': {'command': path}}}}}),
                           (self.p('code', 'a&b', '.mcp.json'), {'mcpServers': {'s': {'args': ['node_modules/x']}}})):
            write(file, json.dumps(told).replace('&', '\\u0026'))
            self.assertTrue(self.used(path), file)
            os.unlink(file)
        self.assertIsNone(self.used(path))

    def test_r3_the_list_of_all_projects_in_the_claude_config_keeps_nothing(self):
        path = self.tree()
        write(self.p('.claude.json'), json.dumps({'projects': {os.path.dirname(path): {'mcpServers': {}}}}))
        self.assertIsNone(self.used(path))

    def test_r3_a_project_mcp_config_spelled_another_way_still_keeps_it(self):
        path = self.tree()
        for name in ('.MCP.json', '.mcp.j\u017fon'):   # the Mac opens either one as .mcp.json
            file = write(self.p('code', 'other', name),   # not the project's own, which is opened by its path
                         json.dumps({'mcpServers': {'s': {'command': path}}}))
            self.assertTrue(self.used(path), name)
            os.unlink(file)

    def test_r3_a_launch_agent_ending_in_capitals_still_keeps_it(self):
        path = self.tree()
        os.makedirs(self.p('Library', 'LaunchAgents'))
        with open(self.p('Library', 'LaunchAgents', 'x.PLIST'), 'wb') as f:
            plistlib.dump({'ProgramArguments': ['node', path + '/x.js']}, f)
        self.assertTrue(self.used(path))

    def test_r3_a_database_side_file_in_capitals_goes_only_with_its_database(self):
        write(self.p('code', 'x', 'a.db'))
        side = write(self.p('code', 'x', 'a.db-WAL'))
        self.assertIn('database', self.remove(side) or '')
        self.assertTrue(os.path.exists(side))

    def test_r3_a_dangling_plist_keeps_nothing_and_a_broken_one_keeps_everything(self):
        path = self.tree()
        os.makedirs(self.p('Library', 'LaunchAgents'))
        os.symlink(self.p('gone'), self.p('Library', 'LaunchAgents', 'a.plist'))
        self.assertIsNone(self.used(path))
        write(self.p('Library', 'LaunchAgents', 'b.plist'), 'not a plist')
        self.assertTrue(self.used(path))

    def test_r3_a_queued_job_naming_it_keeps_it(self):
        path = self.tree()
        self.held = [json.dumps({'cwd': os.path.dirname(path), 'cmd': ['make']})]
        self.assertIn('job', self.used(path))
        self.held = None
        self.assertTrue(self.used(path))

    def test_r3_a_link_from_elsewhere_keeps_the_folder_it_reaches(self):
        path = self.tree('code', 'lib', 'node_modules')
        os.makedirs(self.p('code', 'app', 'node_modules'))
        link = self.p('code', 'app', 'node_modules', 'lib')
        for to in ('../../lib', os.path.join(path, 'pkg')):   # `file:../lib`, and a link into it
            os.symlink(to, link)
            self.assertIn('link', self.used(path) or '', to)
            os.unlink(link)
        os.symlink('pkg', os.path.join(path, 'own'))
        self.assertIsNone(self.used(path))

    def test_r3_a_link_into_the_temp_root_from_a_project_s_install_keeps_it(self):
        target = os.path.join(self.temp, 'p', 'sid', 'lib')
        write(os.path.join(target, 'a'))
        os.makedirs(self.p('code', 'app', 'node_modules'))
        os.symlink(target, self.p('code', 'app', 'node_modules', 'lib'))
        self.assertIn('link', self.used(target))

    def test_r3_a_walk_that_was_cut_or_could_not_read_a_folder_keeps_everything(self):
        path = self.tree()
        os.makedirs(self.p('locked'))
        os.chmod(self.p('locked'), 0)
        self.assertFalse(self.build().survey().complete)
        self.assertTrue(self.used(path))
        os.chmod(self.p('locked'), 0o700)
        with unittest.mock.patch.object(wipe, 'SEEN', 2):
            self.assertTrue(self.used(path))

    def test_r3_the_walk_says_which_folders_it_did_not_read(self):
        for name in ('a', 'b', 'locked'):
            write(self.p(name, 'x'))
        os.chmod(self.p('locked'), 0)
        self.assertEqual(self.build().survey().unread, [self.p('locked')])
        os.chmod(self.p('locked'), 0o700)
        with unittest.mock.patch.object(wipe, 'SEEN', 4):   # home holds four: the next folder popped goes over
            unread = self.build().survey().unread
        self.assertEqual(sorted(unread), sorted(self.p(n) for n in ('.claude', 'a', 'b', 'locked')))

    def test_r3_r13_the_walk_limit_is_far_above_a_home_of_three_and_a_half_million_entries(self):
        self.assertGreaterEqual(wipe.SEEN, 10_000_000)   # at 2,000,000 the search was cut and nothing was freed

    def test_r3_never_places_are_kept(self):
        for parts in (('Library', 'CloudStorage', 'OneDrive', 'x'), ('Library', 'Application Support', 'b', 'x'),
                      ('.ssh', 'x'), ('.claude', 'projects', 'x'), ('.aws', 'x'), ('.config', 'x'), ('Pictures', 'x'),
                      ('OneDrive - Org', 'x'), ('code', 'Backups', 'x'), ('code',), ('Library',), ('.cache',),
                      ('Library', 'Caches'), ('Downloads',), (wipe.TRASH, 'x')):
            path = self.tree(*parts)
            self.assertTrue(self.used(path), parts)
            self.assertTrue(self.remove(path), parts)
            self.assertTrue(os.path.exists(path), parts)
        for path in (self.state, os.path.join(self.state, 'x'), self.temp, '/etc'):
            self.assertTrue(self.used(path), path)

    def test_r3_documents_synced_to_icloud_are_kept(self):
        path = self.tree('Documents', 'app', 'node_modules')
        self.assertIsNone(self.used(path))
        os.makedirs(self.p('Library', 'Mobile Documents', 'com~apple~CloudDocs', 'Documents'))
        self.assertIn('cloud', self.used(path))

    def test_r3_a_wipe_keep_file_keeps_the_folder_and_all_in_it(self):
        path = self.tree()
        write(os.path.join(path, 'pkg', '.Wipe-Keep'))
        self.assertIn('wipe-keep', self.remove(path))
        os.unlink(os.path.join(path, 'pkg', '.Wipe-Keep'))
        write(self.p('code', '.wipe-keep'))
        self.assertIn('wipe-keep', self.used(path))

    def test_r3_a_task_folder_with_an_undo_script_or_backup_is_kept(self):
        for name in ('undo.sh', 'settings.backup'):
            task = self.p('code', 'docs', 'work', name.replace('.', '-'))
            path = os.path.join(task, 'clone', 'node_modules')
            write(os.path.join(path, 'a'))
            write(os.path.join(task, name))
            self.assertIn('undo', self.used(path), name)
            self.assertIn('undo', self.remove(os.path.dirname(os.path.dirname(task))) or '', name)
            self.assertTrue(os.path.exists(path))

    def test_r3_a_repo_in_a_temp_folder_stays(self):
        for mark in ('.git', '.hg', '.jj', '.svn', '.bzr', '.sl', '_darcs', '.pijul', '.fslckout', '_FOSSIL_', 'CVS'):
            chat = os.path.join(self.temp, 'p', mark)
            write(os.path.join(chat, 'clone', mark, 'x'))
            self.assertIn('repo', self.remove(chat, self.temp) or '', mark)
        bare = os.path.join(self.temp, 'p', 'bare')
        for name in ('HEAD', 'objects/a', 'refs/a'):
            write(os.path.join(bare, 'r', name))
        self.assertIn('repo', self.remove(bare, self.temp))
        self.assertTrue(os.path.isdir(bare))

    def test_r3_a_running_chat_keeps_its_temp_folder(self):
        sid = '0' * 8 + '-1111-2222-3333-' + '4' * 12
        path = os.path.join(self.temp, '-x-app', sid)
        write(os.path.join(path, 'scratchpad', 'a'))
        self.assertIsNone(self.used(path))
        record = write(os.path.join(self.config, 'sessions', '77.json'), json.dumps({'pid': 77, 'sessionId': sid}))
        self.procs = [wipe.Proc(77, '/srv/a b/bin/claude', '/x/app', ())]
        self.assertIn('chat', self.used(path))
        self.assertIn('chat', self.used(os.path.join(path, 'scratchpad')))
        os.unlink(record)   # a chat that left no record, under a path with a space
        self.assertIn('chat', self.used(path))
        self.procs = [wipe.Proc(77, '/srv/a b/bin/claude', '/elsewhere', ())]
        self.assertIsNone(self.used(path))
        self.procs = [wipe.Proc(77, 'claude', '', ())]
        self.assertIn('chat', self.used(path))

    def test_r3_a_running_chat_or_its_worker_keeps_its_short_scratchpad(self):
        sid = '0' * 8 + '-1111-2222-3333-' + '4' * 12
        path = os.path.join(self.temp, 's', '123456')
        write(os.path.join(path, 'scratchpad', 'a'))
        write(os.path.join(self.config, 'sessions', '77.json'), json.dumps({'pid': 77, 'sessionId': sid}))
        self.procs = [wipe.Proc(77, 'claude', '/x/app', ())]
        project = os.path.join(self.config, 'projects', '-x-app')
        os.makedirs(project)
        self.assertIn('chat', self.used(path) or '', 'no transcript yet: whose folder it is cannot be told')
        write(os.path.join(project, sid + '.jsonl'), '{"text": "nothing of it"}\n')
        self.assertIsNone(self.used(path))
        worker = write(os.path.join(project, sid, 'subagents', 'agent-a1.jsonl'), '{"cwd": "/t/s/123456/scratchpad"}\n')
        self.assertIn('chat', self.used(path) or '', 'only its worker names it')
        os.chmod(os.path.dirname(worker), 0)
        self.assertIn('chat', self.used(path) or '', 'its workers cannot be listed')

    def test_r3_quiet_keeps_what_changed_lately(self):
        path = self.tree()
        self.assertIn('changed', wipe.used(self.world, path, quiet=DAY))
        self.world.now += 2 * DAY
        self.assertIsNone(wipe.used(self.world, path, quiet=DAY))


class CloudOnly(Box):
    """A placeholder is never read, and what hangs on it cannot be told."""
    def cloud(self, file, ask):
        """ask() while file is only in the cloud, and check that it was not opened."""
        marked, real, read = os.stat(file).st_ino, open, []

        def spy(path, *args, **kwargs):
            read.append(path)
            return real(path, *args, **kwargs)
        with unittest.mock.patch.object(wipe, 'dataless', lambda s: s.st_ino == marked), \
                unittest.mock.patch('builtins.open', spy):
            told = ask()
        self.assertNotIn(file, read)
        return told

    def test_r18_a_cloud_chat_record_or_transcript_keeps_the_temp_folder(self):
        path = os.path.join(self.temp, 's', 'ab12', 'x')
        write(path)
        record = write(os.path.join(self.config, 'sessions', '77.json'), json.dumps({'pid': 77, 'sessionId': 'one'}))
        transcript = write(os.path.join(self.config, 'projects', 'p', 'one.jsonl'), 'nothing of it')
        self.procs = [wipe.Proc(77, 'claude', '/elsewhere', ())]
        self.assertIsNone(wipe.used(self.world, path))
        for file in (record, transcript):
            self.assertIn('chat', self.cloud(file, lambda: wipe.used(self.build(), path)) or '', file)

    def test_r18_a_cloud_config_or_agent_keeps_everything(self):
        path = self.tree()
        plist = self.p('Library', 'LaunchAgents', 'x.plist')
        os.makedirs(os.path.dirname(plist))
        with open(plist, 'wb') as f:
            plistlib.dump({}, f)
        for file in (write(os.path.join(self.config, 'settings.json'), '{}'), plist):
            self.assertIn('cannot be read', self.cloud(file, lambda: wipe.used(self.build(), path)) or '', file)

    def test_r18_a_cloud_scheduled_prompt_counts_as_naming_wipe(self):
        prompt = write(self.p('prompt.md'), 'say hello')
        self.assertTrue(self.cloud(prompt, lambda: wipe.names_wipe(prompt)))

    def test_r18_cloud_state_files_are_not_read_or_written_over(self):
        numbers = write(wipe.state(self.world, 'numbers.json'), '{"by": {"k": 4}}')
        with self.assertRaisesRegex(OSError, 'cloud'):
            self.cloud(numbers, lambda: wipe.book(self.world))
        report = write(wipe.state(self.world, 'report'), 'told')
        self.assertNotIn('told', self.cloud(report, lambda: wipe.status(self.world)))
        secret = wipe.token(self.world)
        token = wipe.token_file(self.world, secret)
        self.assertFalse(self.cloud(token, lambda: wipe.claim(self.world, secret)))
        log = write(wipe.state(self.world, 'log'), '')
        path = self.tree()
        self.assertIn('log', self.cloud(log, lambda: self.remove(path)) or '')
        self.assertTrue(os.path.exists(path))

    def test_r18_a_cloud_job_file_means_the_jobs_cannot_be_told(self):
        job = write(self.p('queue', 'a', 'job.json'), '{"status": "done"}')
        cq = types.SimpleNamespace(QUEUE=self.p('queue'), NAME=unittest.mock.Mock(),
                                   path=lambda *parts: self.p('queue', *parts),
                                   load=unittest.mock.Mock(return_value={'status': 'done'}))
        with unittest.mock.patch.object(wipe.guard, 'load_cq', return_value=cq):
            self.assertEqual(wipe.real_jobs(), [])
            self.assertIsNone(self.cloud(job, wipe.real_jobs))
        self.assertEqual(cq.load.call_count, 1)


class OffMac(Box):
    def test_r18_a_database_and_its_side_files_go_as_one(self):
        db = write(self.p('code', 'x', 'a.db'))
        wal, shm = write(db + '-wal'), write(db + '-shm')
        self.assertIn('database', self.remove(wal))
        self.procs = [wipe.Proc(7, 'sqlite3', '', (wal,))]
        self.assertIn('a process', wipe.used(self.world, db))
        self.procs = []
        self.assertIsNone(self.remove(db))
        self.assertFalse(any(map(os.path.lexists, (db, wal, shm))))

    def test_r18_a_cloud_placeholder_is_never_opened_and_keeps_the_item(self):
        path = self.tree()
        marked = os.stat(os.path.join(path, 'pkg', 'index.js')).st_ino
        with unittest.mock.patch.object(wipe, 'dataless', lambda s: s.st_ino == marked), \
                unittest.mock.patch('builtins.open', side_effect=AssertionError('read')):
            self.assertIn('cloud placeholder', wipe.used(self.world, path))
        with unittest.mock.patch.object(wipe, 'dataless', lambda s: s.st_ino == marked):
            self.assertIn('cloud placeholder', self.remove(path))
        self.assertTrue(os.path.exists(os.path.join(path, 'pkg', 'index.js')))
        self.assertTrue(wipe.dataless(types.SimpleNamespace(st_flags=0x40000000)))

    def test_r18_apple_containers_suggestions_and_snapshots_are_never_deleted(self):
        for parts in (('Library', 'Containers', 'com.apple.x', 'Data'), ('Library', 'Group Containers', 'g', 'c'),
                      ('Library', 'Suggestions', 'a')):
            self.assertIn('never deleted', self.remove(self.tree(*parts)), parts)
        self.assertTrue(self.remove('/Volumes/.timemachine/x/2027.backup'))

    def test_r3_an_lsof_that_saw_less_than_everything_tells_nothing(self):
        mine = f'p{os.getpid()}'
        for code, lines, told in ((0, mine, True), (1, mine, True), (-9, mine, False), (0, 'p1', False)):
            lsof = unittest.mock.Mock(returncode=code, pid=2)
            lsof.communicate.return_value = (lines + '\n', '')
            with unittest.mock.patch.object(wipe.subprocess, 'Popen', return_value=lsof), \
                    unittest.mock.patch.object(wipe.subprocess, 'run', return_value=unittest.mock.Mock(stdout='5 vi\n')):
                self.assertEqual(told, wipe.real_processes() is not None, (code, lines))

    def test_r3_names_lsof_and_ps_escape_are_read_in_a_utf8_locale(self):
        told = (f'p{os.getpid()}\np5\nfcwd\nn/x/caf\\xc3\\xa9\nf3\nn/x/new\\nline\\there\nf4\n'
                'nn/x/a\\\\x41\nf5\nn/x/two\u2028lines\n')
        lsof = unittest.mock.Mock(returncode=0, pid=2)
        lsof.communicate.return_value = (told.replace('nn/x/a', 'n/x/a'), '')
        with unittest.mock.patch.object(wipe.subprocess, 'Popen', return_value=lsof) as opened_, \
                unittest.mock.patch.object(wipe.subprocess, 'run',
                                           return_value=unittest.mock.Mock(stdout='5 vi\n')) as ps:
            reading = wipe.real_processes()
        self.assertIsInstance(reading, wipe.Reading)   # else nothing is looked up once
        proc, = reading
        self.assertEqual(proc.cwd, '/x/caf\u00e9')
        self.assertEqual(proc.files, ('/x/new\nline\there', '/x/a\\x41', '/x/two\u2028lines'))
        for call in (opened_, ps):
            self.assertEqual(call.call_args.kwargs['env']['LC_ALL'], 'en_US.UTF-8')

    def test_r3_a_name_the_process_list_cannot_match_keeps_the_item(self):
        for name in ('new\nline', 'tab\there', 'zero\u200bwidth'):
            path = self.tree('code', name, 'node_modules')
            self.assertIn('cannot be told', wipe.held_open(self.world, [path], procs=[]) or '', name)
        self.assertIsNone(wipe.held_open(self.world, [self.tree('code', 'caf\u00e9', 'node_modules')], procs=[]))

    def test_r3_a_claude_under_a_path_with_a_space_is_a_chat(self):
        self.assertTrue(wipe.CLAUDE.match('/a/Application Support/Claude/claude-code/2.1/claude --resume x'))
        self.assertFalse(wipe.CLAUDE.match('/bin/cat /a/claude'.replace('/a/claude', '-n /a/claude')))

    def test_r13_the_walk_never_lists_the_folders_macos_asks_about(self):
        asked = [os.path.dirname(write(self.p(name, 'sub', 'f'))) for name in ('Downloads', 'Desktop', '.Trash')]
        real, seen = os.scandir, []

        def scandir(folder):
            seen.append(folder)
            return real(folder)
        with unittest.mock.patch.object(wipe.os, 'scandir', scandir):
            self.world.survey()
        self.assertIn(self.home, seen)
        self.assertFalse([f for f in seen if wipe.under(f, os.path.dirname(asked[0]))
                          or wipe.under(f, os.path.dirname(asked[1])) or wipe.under(f, os.path.dirname(asked[2]))])

    def test_r3_every_kind_of_repo_mark_keeps_a_temp_folder(self):
        for mark in ('.git', '.hg', '.jj', '.svn', '.bzr', '.sl', '_darcs', '.pijul', '.fslckout', '_FOSSIL_', 'CVS'):
            path = os.path.join(self.temp, 'p', mark.strip('._'))
            write(os.path.join(path, 'sub', mark, 'x'))
            self.assertIn('repo', self.remove(path, self.temp), mark)

    def test_r17_off_a_mac_nothing_is_deleted(self):
        path = self.tree()
        with unittest.mock.patch.object(wipe.sys, 'platform', 'linux'):
            self.assertTrue(self.remove(path))
            self.assertIsNone(wipe.World.real())
            self.items = [self.item(path)]
            wipe.sweep(self.world)
            wipe.sweep(self.world)
        self.assertTrue(os.path.exists(path))

    def test_r17_a_test_never_gets_the_real_world(self):
        self.assertIsNone(wipe.World.real())

    def test_r2_no_world_when_the_home_lies_in_the_temp_root(self):
        temp = f'/private/tmp/claude-{os.getuid()}'
        for home, real in ((temp, False), (temp + '/p/chat/home', False), (temp.upper() + '/h', False),
                           (temp + '-other', True), (self.home, True)):
            with unittest.mock.patch.object(wipe, 'TESTS', ()), \
                    unittest.mock.patch.object(wipe.os.path, 'expanduser', lambda path: home), \
                    unittest.mock.patch.object(wipe.os.path, 'realpath', lambda path: path):
                self.assertEqual(wipe.World.real() is not None, real, home)


if __name__ == '__main__':
    unittest.main()
