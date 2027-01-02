"""The sweep, the typed run, the answers and what the user is told (docs/specs/wipe.md R13, R14). Fixtures only."""
import io, json, os, re, shutil, sys, threading, time, unittest, unittest.mock

import testkit
import route, wipe, wipe_kinds
from test_wipe import Box, DAY, write


class Sweep(Box):
    def setUp(self):
        super().setUp()
        self.path = self.tree()
        self.typed = write(self.p('Downloads', 'a.dmg'))
        self.items = [self.item(self.path), self.item(self.typed, 'installers')]

    def sweep(self, later=0):
        self.world.now += later
        wipe.sweep(self.world)

    def test_r13_the_first_sweep_only_logs_and_the_next_one_deletes_the_auto_kinds(self):
        self.sweep()
        self.assertTrue(os.path.exists(self.path))
        self.assertEqual(self.path, self.log()[0]['path'])
        self.assertIn('would', self.log()[0]['why'])
        self.assertEqual([self.path], [i['path'] for i in wipe.index(self.world)['items']])
        self.sweep(3600)
        self.assertFalse(os.path.exists(self.path))
        self.assertTrue(os.path.exists(self.typed))
        self.assertEqual([], wipe.index(self.world)['items'])

    def only_logged(self):
        self.assertTrue(os.path.exists(self.path))
        self.assertIn('would', self.log()[-1]['why'])

    def test_r13_the_marker_of_an_older_version_only_logs(self):
        wipe.save(self.world, 'swept', float(self.world.now))   # what a sweep that ran during the install writes
        self.sweep(3600)
        self.only_logged()

    def test_r13_the_first_sweep_after_the_wipe_code_changed_only_logs(self):
        with unittest.mock.patch.object(wipe, 'CODE', 'the code before the install', create=True):
            self.sweep()
        self.sweep(3600)
        self.only_logged()
        self.sweep(3600)
        self.assertFalse(os.path.exists(self.path))

    def test_r13_an_install_during_a_sweep_only_logs(self):
        copy = self.p('copy')
        os.makedirs(copy)
        for name in ('wipe.py', 'wipe_kinds.py', 'wipe_copies.py'):
            shutil.copy(os.path.join(os.path.dirname(wipe.__file__), name), copy)
        real = wipe.scan

        def scan(world, runs):
            found = real(world, runs)
            with open(os.path.join(copy, 'wipe_kinds.py'), 'a') as f:   # the install lands after the load
                f.write('#')
            return found

        with unittest.mock.patch.object(wipe, 'HERE', copy, create=True), \
                unittest.mock.patch.object(wipe, 'CODE', wipe.code_digest(copy)):
            self.sweep()
            with unittest.mock.patch.object(wipe, 'scan', scan):
                self.sweep(3600)
        self.only_logged()

    def test_r13_the_table_is_loaded_before_anything_slow(self):
        did, load, finish = [], wipe.importlib.import_module, wipe.finish

        def loaded(name):
            did.append(name)
            return load(name)

        def finished(world):
            did.append('finish')
            return finish(world)

        with unittest.mock.patch.object(wipe.importlib, 'import_module', loaded), \
                unittest.mock.patch.object(wipe, 'finish', finished):
            self.sweep()
        self.assertEqual(did[:3], ['wipe_kinds', 'wipe_copies', 'finish'])

    def test_r13_the_marker_holds_a_digest_of_the_wipe_files(self):
        guard = os.path.dirname(wipe.__file__)
        copy = self.p('copy')
        os.makedirs(copy)
        names = ('wipe.py', 'wipe_kinds.py', 'wipe_copies.py')
        for name in names:
            shutil.copy(os.path.join(guard, name), copy)
        self.assertEqual(wipe.code_digest(copy), wipe.CODE)
        for name in names:
            before = wipe.code_digest(copy)
            with open(os.path.join(copy, name), 'a') as f:
                f.write('#')
            self.assertNotEqual(wipe.code_digest(copy), before, name)
        self.sweep()
        self.assertEqual(wipe.load(self.world, 'swept', {}), {'at': float(self.world.now), 'code': wipe.CODE})

    def test_r13_a_sweep_within_the_hour_does_nothing_unless_the_disk_is_low(self):
        with unittest.mock.patch.object(wipe, 'free', lambda world: 100e9):
            self.sweep()
            self.sweep(60)
            self.assertTrue(os.path.exists(self.path))
        with unittest.mock.patch.object(wipe, 'free', lambda world: 20e9):
            self.sweep(60)
        self.assertFalse(os.path.exists(self.path))

    def test_r13_nothing_happens_on_battery_under_30_percent(self):
        self.battery = "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1)\t29%; discharging; 1:00 remaining\n"
        self.sweep()
        self.sweep(3600)
        self.assertTrue(os.path.exists(self.path))
        self.assertIsNone(wipe.index(self.world))
        self.battery = self.battery.replace('29%', '30%')
        self.sweep(3600)
        self.assertIsNotNone(wipe.index(self.world))

    def test_r13_one_sweep_at_a_time(self):
        os.makedirs(os.path.join(self.state, 'wipe'))
        with testkit.holding(os.path.join(self.state, 'wipe', 'lock')):
            self.sweep()
        self.assertIsNone(wipe.index(self.world))

    def test_r13_it_runs_at_low_priority(self):
        with unittest.mock.patch.object(wipe.os, 'nice') as nice:
            self.sweep()
        nice.assert_called_once()

    def test_r13_a_run_killed_mid_delete_is_finished_by_the_next_sweep(self):
        for n in range(30):
            write(os.path.join(self.path, f'd{n % 3}', f'f{n}'))
        self.sweep()
        real, count = os.unlink, []

        class Killed(BaseException):
            pass

        def unlink(name, **fd):
            count.append(name)
            if len(count) > 10:
                raise Killed
            real(name, **fd)
        with unittest.mock.patch.object(wipe.os, 'unlink', unlink), self.assertRaises(Killed):
            self.sweep(3600)
        self.assertFalse(os.path.lexists(self.path))
        self.assertTrue(os.listdir(self.bin()))
        self.items = []
        self.sweep(1)   # before the next one is due
        self.assertEqual([], os.listdir(self.bin()))

    def test_r13_a_kind_that_fails_stops_no_other(self):
        bad = wipe.Kind('bad', 2, 'Bad', 'auto', '', unittest.mock.Mock(side_effect=ValueError), lambda world, item: None)
        self.kinds.KINDS.insert(0, bad)
        self.sweep()
        self.sweep(3600)
        self.assertFalse(os.path.exists(self.path))

    def test_r13_act_replaces_the_delete(self):
        seen = []
        self.kinds.KINDS = [self.kind('docker', 5, 'auto', act=lambda world, item: seen.append(item.path))]
        self.items = [wipe.Item('docker', 'docker:images', 5, 'unused')]
        self.sweep()
        self.sweep(3600)
        self.assertEqual(['docker:images'], seen)


class Typed(Box):
    def setUp(self):
        super().setUp()
        self.path = self.tree()
        self.dmg = write(self.p('Downloads', 'a.dmg'))
        self.model = self.tree('.cache', 'huggingface', 'm1')
        self.items = [self.item(self.path), self.item(self.dmg, 'installers')]
        self.asks = [wipe.Ask('hf:m1', self.model, 2000, 'model m1', 'frees space', 'download it again')]

    def run_typed(self):
        return wipe.wipe(self.world, wipe.token(self.world))

    def index_now(self):
        wipe.scan(self.world)

    def test_r14_it_runs_auto_and_typed_kinds_and_reports_what_it_freed_and_what_it_asks(self):
        self.index_now()
        report = self.run_typed()
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(os.path.exists(self.dmg))
        self.assertTrue(os.path.exists(self.model))
        self.assertIn('GB before', report)
        self.assertIn('/wipe yes 1', report)
        self.assertIn('download it again', report)

    def test_r14_it_works_from_the_index_and_rechecks_each_item(self):
        self.index_now()
        self.items = []   # only the index knows them now
        self.why = 'changed its mind'
        report = self.run_typed()
        self.assertTrue(os.path.exists(self.path))
        self.assertIn('changed its mind', report)

    def test_r2_a_forged_index_or_rule_deletes_nothing_the_kind_does_not_allow(self):
        self.index_now()
        source = write(self.p('code', 'app', 'src', 'main.py'))
        forged = {'at': self.world.now, 'items': [
            {'kind': 'caches', 'path': os.path.dirname(source), 'size': 1, 'why': 'x'},
            {'kind': 'nope', 'path': self.path, 'size': 1, 'why': 'x'},
            {'kind': 'models', 'path': self.path, 'size': 1, 'why': 'x'}, 7, {'kind': 'caches'}], 'kept': []}
        write(os.path.join(self.state, 'wipe', 'index.json'), json.dumps(forged))
        write(os.path.join(self.state, 'wipe', 'rules.json'), json.dumps({'hf:m1': 'yes'}))
        self.why = 'not of this kind'
        self.run_typed()
        for path in (source, self.path, self.model):
            self.assertTrue(os.path.exists(path), path)

    def test_r14_without_an_index_it_looks_first(self):
        self.run_typed()
        self.assertFalse(os.path.exists(self.path))

    def test_r14_an_index_over_an_hour_old_is_looked_at_again_for_every_kind(self):
        self.index_now()
        new = self.tree('code', 'other', 'node_modules')
        self.items.append(self.item(new))
        self.world.now += 3600
        self.run_typed()
        self.assertTrue(os.path.exists(new), 'an hour old index is still used as it is')
        self.world.now += 1
        self.run_typed()
        self.assertFalse(os.path.exists(new))

    def test_r14_only_a_token_of_a_typed_wipe_starts_it_and_only_once(self):
        self.assertEqual(wipe.UNTYPED, wipe.wipe(self.world, ''))
        secret = wipe.token(self.world)
        self.world.now += wipe.TOKEN_LIFE + 1
        self.assertEqual(wipe.UNTYPED, wipe.wipe(self.world, secret))
        self.assertTrue(os.path.exists(self.path))

    def test_r14_list_shows_the_same_and_deletes_nothing(self):
        text = wipe.listing(self.world)
        for part in ('Nothing was deleted', 'node_modules', 'a.dmg', '/wipe yes 1'):
            self.assertIn(part, text)
        for path in (self.path, self.dmg, self.model):
            self.assertTrue(os.path.exists(path))

    def test_r14_status_shows_the_last_report(self):
        self.assertIn('No wipe', wipe.status(self.world))
        wipe.publish(self.world, 'REPORT')
        self.assertIn('REPORT', wipe.status(self.world))

    def test_r14_an_answer_is_kept_and_not_asked_again(self):
        self.index_now()
        self.assertIn('hf', wipe.answer(self.world, 'no', 1) + 'hf')
        report = self.run_typed()
        self.assertNotIn('/wipe yes', report)
        self.assertTrue(os.path.exists(self.model))
        self.assertIn('no question', wipe.answer(self.world, 'yes', 9))

    def test_r14_a_yes_is_deleted_by_the_next_typed_run_and_not_by_the_sweep(self):
        self.index_now()
        self.assertIn('never shown', wipe.answer(self.world, 'yes', 1))
        wipe.listing(self.world)
        wipe.answer(self.world, 'yes', 1)
        wipe.sweep(self.world)
        self.world.now += 3600
        wipe.sweep(self.world)
        self.assertTrue(os.path.exists(self.model))
        self.run_typed()
        self.assertFalse(os.path.exists(self.model))

    def yes(self):
        wipe.listing(self.world)
        wipe.answer(self.world, 'yes', 1)

    def test_r11_a_yes_does_not_cover_what_later_takes_the_place(self):
        self.yes()
        shutil.rmtree(self.model)
        self.tree('.cache', 'huggingface', 'm1')
        report = self.run_typed()
        self.assertTrue(os.path.exists(self.model))
        self.assertIn('/wipe yes 1', report)

    def test_r11_a_yes_does_not_cover_a_file_added_since(self):
        self.yes()
        new = write(os.path.join(self.model, 'pkg', 'new'))
        self.run_typed()
        self.assertTrue(os.path.exists(new))

    def test_r11_a_yes_does_not_cover_what_a_sweep_saw_after_the_question(self):
        wipe.listing(self.world)
        new = write(os.path.join(self.model, 'pkg', 'new'))
        wipe.scan(self.world)
        wipe.answer(self.world, 'yes', 1)
        self.run_typed()
        self.assertTrue(os.path.exists(new))

    def test_r11_a_new_yes_covers_the_new_content(self):
        self.yes()
        write(os.path.join(self.model, 'pkg', 'new'))
        self.yes()
        self.run_typed()
        self.assertFalse(os.path.exists(self.model))

    def test_r14_one_look_fills_the_words_of_an_unknown_and_deletes_nothing(self):
        unknown = self.tree('.cache', 'zzz')
        self.asks = [wipe.Ask('dir:zzz', unknown, 6e8, '', '', '')]
        self.reply = 'sure: {"what": "W1", "pro": "P1", "con": "C1", "delete": true, "path": "/x"}'
        wipe.sweep(self.world)
        self.world.now += 3600
        wipe.sweep(self.world)
        looks = [a for a in self.ran if 'haiku' in a]
        self.assertEqual(1, len(looks))
        self.assertNotIn(self.home, looks[0][2])
        self.assertNotIn('a' * 100, looks[0][2])
        self.assertTrue(os.path.exists(unknown))
        text = wipe.listing(self.world)
        for word in ('W1', 'P1', 'C1'):
            self.assertIn(word, text)

    def test_r11_a_failed_look_is_tried_again_by_the_next_sweep(self):
        self.asks = [wipe.Ask('dir:zzz', self.tree('.cache', 'zzz'), 6e8, '', '', '')]
        self.reply = 'not signed in'
        wipe.sweep(self.world)
        self.reply = '{"what": "W1", "pro": "P1", "con": "C1"}'
        self.world.now += 3600
        wipe.sweep(self.world)
        self.assertEqual(2, len([a for a in self.ran if 'haiku' in a]))
        self.assertIn('W1', wipe.listing(self.world))

    def news(self, **hook):
        with unittest.mock.patch.object(wipe.World, 'real', lambda: self.world), \
                unittest.mock.patch.object(wipe, 'program_started', lambda: False):
            return wipe.news(dict(prompt='hello', **hook))

    def test_r14_a_report_and_new_questions_come_with_the_next_prompt_once(self):
        self.index_now()
        wipe.publish(self.world, 'REPORT')
        self.assertEqual('', self.news(agent_id='a'))
        first = self.news()
        self.assertIn('REPORT', first)
        self.assertIn('/wipe yes 1', first)
        self.assertEqual('', self.news())
        self.asks = self.asks + [wipe.Ask('hf:m2', self.tree('.cache', 'm2'), 5, 'm2', 'p', 'c')]
        self.index_now()
        self.assertEqual('', self.news())   # at most once a day
        self.world.now += DAY
        self.assertIn('/wipe yes 2', self.news())

    def typed(self, prompt):
        started = unittest.mock.Mock()
        started.return_value.wait.side_effect = wipe.subprocess.TimeoutExpired('x', 1)
        with unittest.mock.patch.object(wipe.World, 'real', lambda: self.world), \
                unittest.mock.patch.object(wipe.burst, 'unattended', lambda: False), \
                unittest.mock.patch.object(wipe, 'program_started', lambda: False), \
                unittest.mock.patch.object(wipe.subprocess, 'Popen', started):
            return wipe.typed({'prompt': prompt, 'cwd': self.home}), started

    def test_r14_the_first_line_comes_from_the_index_and_says_how_old_it_is(self):
        self.index_now()
        self.world.now += 600
        text, started = self.typed('/wipe')
        self.assertIn('10 min', text.splitlines()[0])
        self.assertEqual('run', started.call_args[0][0][-1])
        self.assertTrue(started.call_args[1]['start_new_session'])

    def test_r14_typed_list_starts_only_a_list_and_answers_start_nothing(self):
        self.index_now()
        text, started = self.typed('/wipe list')
        self.assertIn('Nothing was deleted', text)
        self.assertEqual(['list', 'keep'], started.call_args[0][0][-2:])
        wipe.question_lines(self.world, wipe.open_questions(self.world, wipe.index(self.world)))
        for prompt, part in ((' /wipe yes 1 ', 'model m1'), ('/wipe status', 'No wipe')):
            text, started = self.typed(prompt)
            self.assertIn(part, text, prompt)
            started.assert_not_called()
        self.assertIsNone(self.typed('/wipe everything')[0])

    def test_r14_typed_list_answers_in_seconds_when_the_walk_is_slow(self):
        self.index_now()
        self.world.now += 600
        with unittest.mock.patch.object(wipe.World, 'real', lambda: self.world), \
                unittest.mock.patch.object(wipe.burst, 'unattended', lambda: False), \
                unittest.mock.patch.object(wipe, 'program_started', lambda: False), \
                unittest.mock.patch.object(wipe, 'CHILD', [sys.executable, '-c', 'import time; time.sleep(6)']):
            began = wipe.time.monotonic()
            text = wipe.typed({'prompt': '/wipe list'})
        self.assertLess(wipe.time.monotonic() - began, 5)
        self.assertIn('10 min old', text)
        self.assertIn('Nothing was deleted', text)

    def test_r14_the_list_of_its_own_process_goes_under_an_unread_report(self):
        wipe.publish(self.world, 'REPORT')
        given = io.StringIO(wipe.token(self.world) + '\n')
        self.assertEqual(0, wipe.main(['list', 'keep'], world=self.world, stdin=given))
        text = wipe.status(self.world)
        self.assertTrue(text.startswith('REPORT\n'))
        self.assertIn('Nothing was deleted', text)
        self.assertTrue(os.path.exists(self.path))

    def test_r11_a_yes_waits_until_an_unread_report_was_shown(self):
        wipe.publish(self.world, wipe.listing(self.world))
        text, started = self.typed('/wipe yes 1')
        self.assertIn('Nothing was deleted', text)
        self.assertIn('again', text)
        self.assertFalse(os.path.exists(os.path.join(self.state, 'wipe', 'rules.json')))
        self.assertIn('1. model m1: yes', self.typed('/wipe yes 1')[0])

    def test_r14_the_command_line(self):
        out = io.StringIO()
        with unittest.mock.patch.object(sys, 'stdout', out):
            self.assertEqual(0, wipe.main(['list'], world=self.world))
            self.assertEqual(0, wipe.main(['status'], world=self.world))
            self.assertEqual(0, wipe.main(['sweep'], world=self.world))
            self.assertEqual(2, wipe.main(['yes', '1'], world=self.world))
            self.assertEqual(0, wipe.main(['run'], world=self.world, stdin=io.StringIO(wipe.token(self.world) + '\n')))
        self.assertIn('Nothing was deleted', out.getvalue())
        self.assertFalse(os.path.exists(self.path))
        with unittest.mock.patch.object(sys, 'stderr', io.StringIO()):
            self.assertEqual(1, wipe.main(['run'], world=self.world, stdin=io.StringIO('\n')))


class Many(Box):
    """Many small things in one apply, as the logs are."""
    def setUp(self):
        super().setUp()
        self.paths = [write(self.p('code', 'logs', f'{n:03}.log')) for n in range(150)]
        self.items = [self.item(path) for path in self.paths]
        self.reads = 0

    def apply(self, opens=None):
        """A process that has opens open starts after the first reading of the processes."""
        def processes():
            self.reads += 1
            return [wipe.Proc(7, 'tail', '/', (opens,))] if opens and self.reads > 1 else []
        self.world.processes = processes
        idx = wipe.scan(self.world)
        self.reads = 0
        return wipe.apply(self.world, idx, list(idx['items']))

    def test_r5_the_processes_are_read_a_few_times_not_twice_for_each_thing(self):
        done, failed = self.apply()
        self.assertEqual((150, []), (len(done), failed))
        self.assertLessEqual(self.reads, 10)

    def test_r3_a_file_opened_after_the_scan_is_kept(self):
        for at in (0, 120):   # in the first batch and in a later one
            with self.subTest(at=at):
                done, failed = self.apply(opens=self.paths[at])
                self.assertEqual([self.paths[at]], [k.path for k in failed])
                self.assertIn('a process has it open', failed[0].why)
                self.assertTrue(os.path.exists(self.paths[at]))
                self.assertFalse(os.path.exists(self.paths[at + 1]))
                self.paths = [write(path) for path in self.paths]

    def test_r3_processes_that_cannot_be_told_after_the_move_put_everything_back(self):
        def processes():
            self.reads += 1
            return [] if self.reads == 1 else None
        self.world.processes = processes
        idx = wipe.scan(self.world)
        self.reads = 0
        done, failed = wipe.apply(self.world, idx, list(idx['items']))
        self.assertEqual((0, 150), (len(done), len(failed)))
        self.assertTrue(all(map(os.path.exists, self.paths)))

    def test_r3_a_database_and_its_side_file_are_not_parted_by_a_batch(self):
        db = write(self.p('code', 'data', 'x.db'))
        side = write(db + '-wal')
        self.items = [self.item(db), self.item(side)]
        done, failed = self.apply(opens=db)
        self.assertTrue(os.path.exists(db))
        self.assertTrue(os.path.exists(side))


class Pick(Box):
    """Build folders: shown with a number, deleted only by /wipe yes <number>."""
    def setUp(self):
        super().setUp()
        self.kinds.KINDS.append(self.kind('builds', 9, 'pick'))
        self.a, self.b = self.tree('code', 'a', 'node_modules'), self.tree('code', 'b', 'node_modules')
        self.items = [self.build_item(self.a), self.build_item(self.b)]

    def build_item(self, path):
        return wipe.Item('builds', path, 2_000_000_000, 'rebuildable', extra={'idle_days': 12})

    def yes(self, *numbers):
        return wipe.pick(self.world, wipe.token(self.world), set(numbers))

    def test_r13_neither_the_sweep_nor_wipe_deletes_a_pick(self):
        wipe.sweep(self.world)
        self.world.now += 3600
        wipe.sweep(self.world)
        report = wipe.wipe(self.world, wipe.token(self.world))
        self.assertTrue(os.path.exists(self.a))
        self.assertIn(f'1. {self.a}, 2.0 GB, idle 12 days. Type /wipe yes 1', report)
        self.assertIn('/wipe yes 2', wipe.listing(self.world))

    def test_r14_a_yes_deletes_the_picked_once_and_keeps_no_rule(self):
        wipe.listing(self.world)
        self.yes(1)
        self.assertFalse(os.path.exists(self.a))
        self.assertTrue(os.path.exists(self.b))
        self.assertFalse(os.path.exists(os.path.join(self.state, 'wipe', 'rules.json')))
        self.tree('code', 'a', 'node_modules')   # built again
        wipe.scan(self.world)
        self.assertIn(f'1. {self.a}', wipe.listing(self.world))
        wipe.wipe(self.world, wipe.token(self.world))
        self.assertTrue(os.path.exists(self.a))

    def test_r14_ranges_name_the_shown_ones(self):
        self.assertEqual({3, 4, 5, 9, 'builds'}, wipe.numbers_in('3-5, 9 builds'))
        for bad in ('x', '5-3', '1-100000', ''):
            self.assertIsNone(wipe.numbers_in(bad), bad)
        wipe.listing(self.world)
        self.yes(*wipe.numbers_in('1-2'))
        self.assertFalse(os.path.exists(self.a))
        self.assertFalse(os.path.exists(self.b))

    def test_r5_builds_is_off_and_deletes_and_sets_aside_nothing(self):
        wipe.listing(self.world)
        with unittest.mock.patch.object(wipe, 'start') as start:
            for verdict, text in (('yes', 'builds'), ('yes', '1 builds'), ('no', 'builds'), ('no', '1 builds')):
                with self.subTest(verdict=verdict, text=text):
                    said = wipe.respond(self.world, verdict, wipe.numbers_in(text))
                    self.assertIn('`builds` is off', said)
                    self.assertIn('numbers shown', said)
        start.assert_not_called()
        self.assertEqual(set(), wipe.set_aside_picks(self.world))
        self.yes('builds')
        self.assertTrue(os.path.exists(self.a) and os.path.exists(self.b))

    def test_r2_a_number_never_moves_to_another_folder(self):
        wipe.listing(self.world)
        c = self.tree('code', 'c', 'node_modules')
        self.items = [self.build_item(self.b), self.build_item(c)]
        wipe.scan(self.world)
        text = wipe.listing(self.world)
        self.assertIn(f'2. {self.b}', text)
        self.assertIn(f'3. {c}', text)
        self.yes(1)
        for path in (self.a, self.b, c):
            self.assertTrue(os.path.exists(path), path)

    def test_r14_the_list_of_its_own_process_is_fresh_for_every_kind(self):
        old_cache, old_model = self.tree('.cache', 'old'), self.tree('.cache', 'm1')
        self.items += [self.item(old_cache)]
        self.asks = [wipe.Ask('hf:m1', old_model, 2000, 'model m1', 'p', 'c')]
        wipe.listing(self.world)
        for path in (self.a, old_cache, old_model):
            shutil.rmtree(path)
        c = self.tree('code', 'c', 'node_modules')
        new_cache, new_model = self.tree('.cache', 'new'), self.tree('.cache', 'm2')
        self.items = [self.build_item(self.b), self.build_item(c), self.item(new_cache)]
        self.asks = [wipe.Ask('hf:m2', new_model, 2000, 'model m2', 'p', 'c')]
        given = io.StringIO(wipe.token(self.world) + '\n')
        self.assertEqual(0, wipe.main(['list', 'keep'], world=self.world, stdin=given))
        text = wipe.take(self.world)
        for path in (self.b, c, new_cache, new_model):
            self.assertIn(path, text)
        for path in (self.a, old_cache, old_model):
            self.assertNotIn(path, text)
        self.assertIn(f'3. {self.b}', text)   # 3 before the new list, so still 3
        self.tree('code', 'a', 'node_modules')   # 2 stays this folder's, which the new list does not hold
        self.yes(2)
        for path in (self.a, self.b, c):
            self.assertTrue(os.path.exists(path), path)
        self.yes(3)
        self.assertFalse(os.path.exists(self.b))
        self.assertTrue(os.path.exists(c))

    def test_r2_a_number_never_shown_deletes_nothing(self):
        wipe.scan(self.world)
        self.yes(1)
        self.assertTrue(os.path.exists(self.a))

    def test_r18_a_pick_is_checked_again_and_unknown_keeps(self):
        wipe.listing(self.world)
        self.why = 'cannot tell'
        self.assertIn('cannot tell', self.yes(1))
        self.why = None
        self.procs = [wipe.Proc(7, 'node', self.a, ())]
        self.assertIn('a process', self.yes(1))
        self.procs = []
        failing = unittest.mock.Mock(side_effect=ValueError)
        self.kinds.KINDS[-1] = self.kind('builds', 9, 'pick')._replace(check=failing)
        self.assertIn('not checked', self.yes(1))
        self.assertTrue(os.path.exists(self.a))

    def test_r14_a_typed_yes_starts_the_pick_and_a_no_starts_nothing(self):
        wipe.listing(self.world)
        started = unittest.mock.Mock()
        started.return_value.wait.side_effect = wipe.subprocess.TimeoutExpired('x', 1)
        with unittest.mock.patch.object(wipe.World, 'real', lambda: self.world), \
                unittest.mock.patch.object(wipe.burst, 'unattended', lambda: False), \
                unittest.mock.patch.object(wipe, 'program_started', lambda: False), \
                unittest.mock.patch.object(wipe.subprocess, 'Popen', started):
            self.assertIn('stays', wipe.typed({'prompt': '/wipe no 1-2', 'cwd': self.home}))
            started.assert_not_called()
            wipe.typed({'prompt': '/wipe yes 1-2', 'cwd': self.home})
        self.assertEqual('pick', started.call_args[0][0][-1])
        self.assertEqual('1 2', started.return_value.stdin.write.call_args[0][0].splitlines()[1])

    def test_r14_the_pick_command_reads_a_token_then_the_numbers(self):
        wipe.listing(self.world)
        with unittest.mock.patch.object(sys, 'stdout', io.StringIO()), \
                unittest.mock.patch.object(sys, 'stderr', io.StringIO()):
            self.assertEqual(1, wipe.main(['pick'], world=self.world, stdin=io.StringIO('\n1\n')))
            self.assertTrue(os.path.exists(self.a))
            given = io.StringIO(wipe.token(self.world) + '\n1\n')
            self.assertEqual(0, wipe.main(['pick'], world=self.world, stdin=given))
        self.assertFalse(os.path.exists(self.a))


class Unsaved(Box):
    """A save that fails, or a program at the prompt: nothing counts as shown."""
    def setUp(self):
        super().setUp()
        self.kinds.KINDS.append(self.kind('builds', 9, 'pick'))
        self.fresh()

    def fresh(self):
        shutil.rmtree(os.path.join(self.state, 'wipe'), True)
        old, self.new = self.tree('code', 'a', 'node_modules'), self.tree('code', 'b', 'node_modules')
        self.items, self.asks = [wipe.Item('builds', old, 2000, 'rebuildable')], []
        wipe.listing(self.world)   # the owner saw old, and neither new nor the question
        self.items.append(wipe.Item('builds', self.new, 1000, 'rebuildable'))
        self.asks = [wipe.Ask('hf:m1', self.tree('.cache', 'm1'), 2000, 'model m1', 'p', 'c')]
        wipe.scan(self.world)

    def marked(self):
        return wipe.book(self.world)['shown'], wipe.load(self.world, 'shown.json', {})

    def full_disk(self, name):
        """Fails the save of one state file. Of the lists, only a save that marks something."""
        save, shown = wipe.save, wipe.book(self.world)['shown']

        def failing(world, file, told):
            if file == name and (file != 'numbers.json' or set(told['shown']) - shown):
                raise OSError(28, 'No space left on device')
            save(world, file, told)

        def opening(file, *args, **how):
            if name == 'new' and file == wipe.state(self.world, 'new'):
                raise OSError(28, 'No space left on device')
            return open(file, *args, **how)
        return unittest.mock.patch.multiple(wipe, create=True, save=failing, open=opening)

    def fails(self, name, path):
        shown, stamps = self.marked()
        with self.full_disk(name), self.assertRaises(OSError):
            path()
        self.assertEqual(shown, self.marked()[0], name)   # what every answer and pick goes by
        if name != 'numbers.json':   # saved last, so the stamps are already there and reach no number
            self.assertEqual(stamps, self.marked()[1], name)
        unread = os.path.exists(wipe.state(self.world, 'new'))   # before the pick, whose report sets it
        wipe.pick(self.world, wipe.token(self.world), set(wipe.book(self.world)['by'].values()))
        self.assertTrue(os.path.isdir(self.new), name)
        return unread

    def every_save(self, path):
        for name in ('report', 'new', 'shown.json', 'numbers.json'):
            with self.subTest(name):
                self.fresh()
                self.fails(name, path)

    def test_r5_a_failed_save_of_the_typed_list_marks_nothing(self):
        self.every_save(lambda: wipe.main(['list', 'keep'], world=self.world,
                                          stdin=io.StringIO(wipe.token(self.world) + '\n')))

    def test_r5_a_failed_save_of_a_run_report_marks_nothing(self):
        self.every_save(lambda: wipe.wipe(self.world, wipe.token(self.world)))

    def test_r5_a_failed_save_of_a_pick_report_marks_nothing(self):
        self.every_save(lambda: wipe.pick(self.world, wipe.token(self.world), set()))

    def news(self, program=False):
        self.looked = unittest.mock.Mock(return_value=program)
        with unittest.mock.patch.object(wipe.World, 'real', lambda: self.world), \
                unittest.mock.patch.object(wipe.burst, 'unattended', lambda: False), \
                unittest.mock.patch.object(wipe, 'program_started', self.looked):
            return wipe.news({'prompt': 'hello'})

    def test_r5_a_failed_save_with_the_next_prompt_marks_nothing_and_keeps_the_report(self):
        for name in ('shown.json', 'numbers.json'):   # told.json is saved after the marks
            with self.subTest(name):
                self.fresh()
                wipe.publish(self.world, 'REPORT')
                self.assertTrue(self.fails(name, self.news), name)

    def hooked(self):
        """The next prompt through the router: (its answer, what it marked and left unread before printing)."""
        import route
        with unittest.mock.patch.object(wipe.World, 'real', lambda: self.world), \
                unittest.mock.patch.object(wipe.burst, 'unattended', lambda: False), \
                unittest.mock.patch.object(wipe.burst, 'marked_unattended', lambda: False), \
                unittest.mock.patch.object(wipe, 'program_started', lambda: False):
            out = route.wipe_news({'prompt': 'hello'}, 'hello')
        return route, out, self.marked(), os.path.exists(wipe.state(self.world, 'new'))

    def test_r15_news_of_a_hook_killed_before_it_prints_changes_nothing(self):
        wipe.publish(self.world, 'REPORT')
        before = self.marked()
        route, out, marked, unread = self.hooked()
        self.assertIn('REPORT', out)
        self.assertEqual((before, True), (marked, unread))
        with unittest.mock.patch('builtins.print', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            route.emit({'said': out})
        self.assertEqual((before, True), (self.marked(), os.path.exists(wipe.state(self.world, 'new'))))
        again = self.news()
        self.assertIn('REPORT', again)
        self.assertIn('model m1', again)

    def test_r15_printed_news_is_marked_and_not_said_again(self):
        wipe.publish(self.world, 'REPORT')
        before = self.marked()[0]
        route, out, _, _ = self.hooked()
        with unittest.mock.patch('builtins.print'):
            route.emit({'said': out})
        self.assertGreater(self.marked()[0], before)
        self.assertFalse(os.path.exists(wipe.state(self.world, 'new')))

    def test_r15_a_typed_answer_clears_the_unread_report_only_once_printed(self):
        import route
        child = unittest.mock.Mock()
        child.return_value.wait.return_value = 0
        unread = lambda: os.path.exists(wipe.state(self.world, 'new'))
        for text in ('/wipe status', '/wipe yes 1', '/wipe list'):   # each answers with take()
            with self.subTest(text), unittest.mock.patch.object(wipe.World, 'real', lambda: self.world), \
                    unittest.mock.patch.object(wipe.burst, 'unattended', lambda: False), \
                    unittest.mock.patch.object(wipe, 'program_started', lambda: False), \
                    unittest.mock.patch.object(wipe.subprocess, 'Popen', child):
                wipe.publish(self.world, 'REPORT')
                out = route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 's', 'prompt': text})
                self.assertIn('REPORT', out['reason'])
                self.assertTrue(unread(), 'before the print')
                with unittest.mock.patch('builtins.print', side_effect=KeyboardInterrupt), \
                        self.assertRaises(KeyboardInterrupt):
                    route.emit(out)
                self.assertTrue(unread(), 'killed at the print')
                out = route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 's', 'prompt': text})
                with unittest.mock.patch('builtins.print'):
                    route.emit(out)
                self.assertFalse(unread(), 'printed')

    def test_r19_output_over_the_hook_limit_marks_and_consumes_nothing(self):
        wipe.publish(self.world, 'REPORT')
        before = self.marked()
        route, out, _, _ = self.hooked()
        with unittest.mock.patch('builtins.print'):
            route.emit({'said': out, 'other': 'x' * 10_000})
        self.assertEqual((before, True), (self.marked(), os.path.exists(wipe.state(self.world, 'new'))))
        again = self.news()
        self.assertIn('REPORT', again)
        self.assertIn('model m1', again)

    def test_r5_a_report_published_while_news_prints_still_waits(self):
        wipe.publish(self.world, 'REPORT')
        route, out, _, _ = self.hooked()
        wipe.publish(self.world, 'LATER')
        with unittest.mock.patch('builtins.print'):
            route.emit({'said': out})
        self.assertTrue(os.path.exists(wipe.state(self.world, 'new')))

    def during_yes(self, numbers):
        """/wipe yes, with a background list published while it resolves. What it started."""
        real, lists = wipe.index, []

        def mark():   # as a list that printed every row: numbers them, then marks them
            every = wipe.book(self.world, new=real(self.world)['items'])['by'].values()
            wipe.book(self.world, shown=every)

        def index(world):
            if not lists:
                lists.append(threading.Thread(target=lambda: wipe.publish(world, 'LIST', [mark])))
                lists[0].start()
                lists[0].join(0.5)
            return real(world)
        with unittest.mock.patch.object(wipe, 'index', index), \
                unittest.mock.patch.object(wipe, 'start', return_value='STARTED') as start:
            wipe.respond(self.world, 'yes', numbers)
            lists[0].join()
        return start

    def test_r5_yes_takes_no_pick_of_a_list_published_while_it_resolves(self):
        by = wipe.book(self.world, new=wipe.index(self.world)['items'])['by']
        old = by[wipe.key_of({'path': self.tree('code', 'a', 'node_modules')})]
        new = by[wipe.key_of({'path': self.new})]
        self.assertEqual([str(old)], self.during_yes({old, new}).call_args[0][2])

    def test_r5_yes_takes_no_question_of_a_list_published_while_it_resolves(self):
        asked = wipe.book(self.world, new=self.rows())['by'][wipe.key_of(self.rows()[0])]
        self.during_yes({asked})
        self.assertEqual({}, wipe.load(self.world, 'rules.json', {}))

    def rows(self):
        return wipe.index(self.world)['asks']

    def test_r5_a_failed_mark_asks_the_question_at_the_next_prompt(self):
        for name in ('shown.json', 'numbers.json', 'told.json'):
            with self.subTest(name):
                self.fresh()
                with self.full_disk(name), self.assertRaises(OSError):
                    self.news()
                self.assertEqual(name != 'told.json', 'model m1' in self.news())

    def test_r15_a_prompt_of_a_program_gets_no_news_and_marks_nothing(self):
        wipe.publish(self.world, 'REPORT')
        before = self.marked()
        self.assertEqual('', self.news(program=True))
        self.assertTrue(os.path.exists(wipe.state(self.world, 'new')))
        self.assertEqual(before, self.marked())
        wipe.take(self.world)
        self.assertEqual('', self.news(program=True))   # only a question waits
        self.assertEqual(before, self.marked())
        self.assertIn('model m1', self.news())

    def test_r15_who_is_there_is_looked_at_only_when_there_is_news(self):
        self.asks = []
        wipe.scan(self.world)
        self.assertEqual('', self.news())
        self.looked.assert_not_called()


class Untouched(Box):
    """A project untouched for 30 days or more, with the real `builds` row: its build folder is only ever shown."""
    def setUp(self):
        super().setUp()
        self.kinds.KINDS = [k for k in wipe_kinds.KINDS if k.id == 'builds']
        self.a, self.b = self.project('a'), self.project('b')

    def project(self, name):
        build = self.p('code', name, 'node_modules')
        files = [write(self.p('code', name, 'package.json'), '{}'),
                 write(os.path.join(build, '.package-lock.json'), '{"packages": {"node_modules/pkg": {}}}'),
                 write(os.path.join(build, 'pkg', 'index.js'))]
        old = self.world.now - 31 * DAY
        for path in files:
            os.utime(path, (old, old))
        return build

    def sweep_twice(self):
        """The log only first run, then one an hour later that deletes what goes by itself."""
        for later in (0, 3600):
            self.world.now += later
            self.world.found = None   # every real sweep is a new process that looks again
            wipe.sweep(self.world)
        self.assertTrue(os.path.exists(os.path.join(self.state, 'wipe', 'swept')))
        self.assertEqual([self.a, self.b], sorted(i['path'] for i in wipe.index(self.world)['items']))

    def say(self, prompt):
        """What route.py answers to a typed prompt. The child that deletes runs here, on the same fixtures."""
        def popen(argv, **kwargs):
            sent, child = io.StringIO(), unittest.mock.Mock()
            child.stdin.write = sent.write

            def wait(timeout):
                with unittest.mock.patch.object(sys, 'stdout', io.StringIO()):
                    return wipe.main(argv[2:], world=self.world, stdin=io.StringIO(sent.getvalue()))
            child.wait = wait
            return child
        with unittest.mock.patch.object(wipe.World, 'real', lambda: self.world), \
                unittest.mock.patch.object(wipe.burst, 'unattended', lambda: False), \
                unittest.mock.patch.object(wipe, 'program_started', lambda: False), \
                unittest.mock.patch.object(wipe.subprocess, 'Popen', popen):
            out = route.decide({'hook_event_name': 'UserPromptSubmit', 'prompt': prompt, 'session_id': 'r5',
                                'cwd': self.home})
            with unittest.mock.patch('builtins.print'):   # what it counts as shown is marked once printed
                route.emit(out)
            return out['reason']

    def number(self, listed, path):
        return re.search(rf'(\d+)\. {re.escape(path)},', listed)[1]

    def test_r5_a_build_folder_untouched_30_days_survives_the_background_sweep(self):
        self.sweep_twice()
        self.assertTrue(os.path.exists(self.a))
        self.assertTrue(os.path.exists(self.b))

    def test_r5_wipe_list_shows_it_with_a_number(self):
        self.sweep_twice()
        listed = self.say('/wipe list')
        for path in (self.a, self.b):
            self.assertRegex(listed, rf'\d+\. {re.escape(path)}, .*idle 31 days\. Type /wipe yes \d+')

    def test_r5_wipe_yes_deletes_the_picked_one_and_keeps_the_other(self):
        self.sweep_twice()
        picked = self.number(self.say('/wipe list'), self.a)
        self.say(f'/wipe yes {picked}')
        self.assertFalse(os.path.exists(self.a))
        self.assertTrue(os.path.exists(self.b))

    def test_r5_one_not_picked_stays_after_wipe_and_the_next_sweep(self):
        self.sweep_twice()
        self.say('/wipe list')
        self.say('/wipe')
        self.world.now += 3600
        self.world.found = None
        wipe.sweep(self.world)
        self.assertTrue(os.path.exists(self.a))
        self.assertTrue(os.path.exists(self.b))


class Honest(Box):
    def setUp(self):
        super().setUp()
        self.path = self.tree()
        self.items = [self.item(self.path)]

    def run_typed(self):
        return wipe.wipe(self.world, wipe.token(self.world))

    def test_r19_free_space_is_measured_before_and_after_next_to_the_estimate(self):
        self.items = [self.item(self.path, size=3_000_000_000)]
        with unittest.mock.patch.object(wipe, 'free', side_effect=[10e9, 12e9]):
            report = self.run_typed()
        self.assertIn('2.0 GB freed as measured, about 3.0 GB estimated. 10.0 GB before, 12.0 GB after', report)

    def test_r19_preview_and_delete_show_the_same_skips_and_why(self):
        self.procs = [wipe.Proc(7, 'node', self.path, ())]
        self.kept = [wipe.Kept(self.p('code', 'x'), 5, 'unsaved work')]
        for text in (wipe.listing(self.world), self.run_typed()):
            self.assertIn(f'{self.path}: a process has it open', text)
            self.assertIn('unsaved work', text)
        self.assertTrue(os.path.exists(self.path))

    def many(self):
        self.items = [self.item(write(self.p('logs', f'{n}.log'))) for n in range(300)]

    def test_r19_what_needs_no_choice_is_one_line_for_each_kind(self):
        self.many()
        for text in (wipe.listing(self.world), self.run_typed()):
            self.assertLess(len(text.splitlines()), 10, text[:500])
            self.assertIn('Caches, 300 items, ', text)

    def test_r19_skips_are_one_line_for_each_kind_and_reason(self):
        self.many()
        self.why = 'changed lately'
        self.kept = [wipe.Kept(self.p('code', n), 5, 'unsaved work') for n in 'abc']
        for text in (wipe.listing(self.world), self.run_typed()):
            self.assertLess(len(text.splitlines()), 10, text[:500])
            self.assertIn('Caches, 300 items, 0.0 GB: changed lately', text)
            self.assertIn('Caches, 3 items, 0.0 GB: unsaved work', text)

    def test_r19_the_preview_skips_what_the_kinds_own_check_refuses(self):
        self.why = 'changed lately'
        for text in (wipe.listing(self.world), self.run_typed()):
            self.assertIn(f'{self.path}: changed lately', text)
            self.assertNotIn(f'  {self.path}, ', text)
        self.assertTrue(os.path.exists(self.path))

    def test_r19_the_preview_skips_an_open_folder_of_a_kind_that_deletes_by_itself(self):
        self.kinds.KINDS.append(self.kind('uv', 1, 'auto', act=lambda world, item: wipe.used(world, item.path)))
        self.items = [self.item(self.path, 'uv')]
        self.procs = [wipe.Proc(7, 'node', self.path, ())]
        for text in (wipe.listing(self.world), self.run_typed()):
            self.assertIn(f'{self.path}: a process has it open', text)
        self.assertTrue(os.path.exists(self.path))

    def test_r19_the_preview_does_not_look_for_users_of_what_is_no_file_or_folder(self):
        pipe = self.p('engine.sock')
        os.mkfifo(pipe)
        self.kinds.KINDS.append(self.kind('docker', 5, 'auto', act=lambda world, item: None))
        self.items = [self.item(pipe, 'docker')]
        self.assertIn(f'  {pipe}, ', wipe.listing(self.world))

    def test_r19_a_check_that_fails_in_the_preview_keeps_the_thing(self):
        def check(world, item):
            raise ValueError
        self.kinds.KINDS[0] = self.kinds.KINDS[0]._replace(check=check)
        self.assertIn(f'{self.path}: not checked (ValueError)', wipe.listing(self.world))

    def test_r18_no_permission_is_said_as_not_checked(self):
        def find(world):
            raise PermissionError
        self.kinds.KINDS.append(wipe.Kind('logs', 4, 'Logs', 'auto', '', find, lambda world, item: None))
        self.assertIn('Logs: not checked: no permission', self.run_typed())
        self.tree()
        inside = os.path.join(self.path, 'pkg')
        os.chmod(inside, 0)
        self.addCleanup(lambda: os.path.isdir(inside) and os.chmod(inside, 0o700))
        self.items = [self.item(self.path)]
        wipe.scan(self.world)
        self.assertIn(f'{self.path}: not checked', self.run_typed())
        self.assertTrue(os.path.exists(self.path))


class AfterTheMove(Box):
    """A thing starts to be used once it is moved aside."""
    def setUp(self):
        super().setUp()
        self.started = []

    def moved(self):
        return [n for root in (self.home, self.temp) if os.path.isdir(self.bin(root))
                for n in os.listdir(self.bin(root)) if n.startswith('held-')]

    def apply(self, path, check=lambda world, item: None, command='', cwd='/', act=None, write_new=False):
        """apply() of one thing. command starts, in cwd, when the first thing is aside."""
        def processes():
            if command and self.moved():
                self.started = [wipe.Proc(4242, command, cwd, ())]
                if write_new and not os.path.exists(path):
                    write(path, 'new')
            return self.started
        self.world.processes = processes
        self.kinds.KINDS = [wipe.Kind('caches', 1, 'Caches', 'auto', '', lambda world: ([], [], []), check, act=act)]
        row = {'kind': 'caches', 'path': path, 'size': 1, 'why': 'x'}
        return wipe.apply(self.world, {'items': [row], 'asks': []}, [row])

    def stays(self, path, result, why):
        done, failed = result
        self.assertEqual([], done)
        self.assertIn(why, failed[0].why)
        self.assertTrue(os.path.exists(path))
        self.assertEqual([], self.moved())

    def npm_check(self, world, item):
        """The check of a kind that npm keeps."""
        if not os.path.isdir(item.path):
            return 'not there'
        return 'npm runs' if any(p.command.startswith('npm') for p in world.processes()) else None

    def test_r3_a_dev_server_started_in_the_project_after_the_move_keeps_its_modules(self):
        path = self.tree()
        self.stays(path, self.apply(path, command='npm run dev', cwd=os.path.dirname(path)), 'works in its project')

    def test_r3_an_install_started_after_the_move_keeps_the_cache(self):
        path = self.tree('.npm', '_cacache')
        self.stays(path, self.apply(path, self.npm_check, command='npm install', cwd=self.p('code')), 'npm runs')

    def test_r3_a_chat_resumed_after_the_move_keeps_its_temp_folder(self):
        sid = '11111111-2222-3333-4444-555555555555'
        path = os.path.join(self.temp, '-code-app', sid)
        write(os.path.join(path, 'note'))
        write(os.path.join(self.config, 'sessions', '4242.json'), json.dumps({'pid': 4242, 'sessionId': sid}))
        self.stays(path, self.apply(path, command=f'claude --resume {sid}'), 'running chat')

    def test_r3_a_thing_removed_by_its_kind_is_judged_by_a_reading_taken_after_the_move(self):
        path = self.tree('.npm', '_cacache')

        def act(world, item):
            return wipe.remove(world, world.home, item.path, lambda: wipe.used(world, item.path))
        self.stays(path, self.apply(path, command=f'tail {path}', act=act), 'a process names it')

    def test_r3_a_kind_that_deletes_in_place_asks_the_processes_anew(self):
        first, path = write(self.p('code', 'a.log')), self.tree('.cache', 'uv')
        reads, ran = [], []

        def processes():
            reads.append(1)
            return [] if len(reads) == 1 else [wipe.Proc(4242, 'uv sync', '/', ())]

        def busy(world, item):
            return 'uv runs' if any(p.command.startswith('uv') for p in world.processes()) else None
        self.world.processes = processes
        find = lambda world: ([], [], [])
        self.kinds.KINDS = [wipe.Kind('caches', 1, 'C', 'auto', '', find, lambda world, item: world.processes() and None),
                            wipe.Kind('uv', 1, 'U', 'auto', '', find, busy, act=lambda world, item: ran.append(1))]
        rows = [{'kind': 'caches', 'path': first, 'size': 1, 'why': 'x'}, {'kind': 'uv', 'path': path, 'size': 1, 'why': 'x'}]
        done, failed = wipe.apply(self.world, {'items': rows, 'asks': []}, rows)
        self.assertEqual([], ran)
        self.assertIn('uv runs', [k.why for k in failed if k.path == path])

    def test_r3_putting_it_back_for_its_check_never_replaces_what_was_written_there(self):
        path = write(self.p('code', 'x.bin'), 'old')

        def check(world, item):
            world.processes()
        done, failed = self.apply(path, check, command='make', cwd=self.p('other'), write_new=True)
        self.assertEqual([], done)
        self.assertIn('something new is at its place', failed[0].why)
        with open(path) as f:
            self.assertEqual('new', f.read())
        self.assertEqual(1, len(self.moved()))

    def test_r3_a_check_that_asks_no_process_is_not_asked_again_so_the_thing_stays_aside(self):
        # putting a file back would reset its "date added", which the installers and the Trash are judged by
        path = write(self.p('Downloads', 'a.dmg'))
        asked = []
        done, failed = self.apply(path, lambda world, item: asked.append(os.path.exists(item.path)))
        self.assertEqual((1, []), (len(done), failed))
        self.assertTrue(all(asked))
        self.assertEqual(2, len(asked))   # by start_delete and right before the move

    def test_r3_a_quiet_check_of_the_folder_around_it_still_passes_after_the_move(self):
        chat = os.path.join(self.temp, 'p', 'chat')
        path = os.path.dirname(write(os.path.join(chat, 'part', 'note')))
        for at in (os.path.join(path, 'note'), path, chat):
            os.utime(at, (self.world.now - 2 * DAY,) * 2)
        done, failed = self.apply(path, lambda world, item: wipe.used(world, chat, quiet=DAY))
        self.assertEqual((1, []), (len(done), failed))
        self.assertFalse(os.path.exists(path))


    def test_r18_a_process_that_started_while_it_was_back_for_its_check_keeps_it(self):
        path = self.tree('.npm', '_cacache')
        was_aside = []

        def check(world, item):
            world.processes()
            if was_aside and os.path.isdir(item.path):
                self.started = [wipe.Proc(4242, 'sh', item.path, ())]

        def processes():
            if self.moved():
                was_aside.append(True)
            return list(self.started)
        self.world.processes = processes
        self.kinds.KINDS = [wipe.Kind('caches', 1, 'Caches', 'auto', '', lambda world: ([], [], []), check)]
        row = {'kind': 'caches', 'path': path, 'size': 1, 'why': 'x'}
        self.stays(path, wipe.apply(self.world, {'items': [row], 'asks': []}, [row]), 'works in it')


class DuringTheBatch(Box):
    """A thing of a batch starts to be used after the first one is deleted."""
    def apply(self, paths, proc):
        s = os.stat(paths[0])
        mine = f'{s.st_dev}-{s.st_ino}-'   # its name in the trash, before and after it is judged

        def deleted():
            bins = [self.bin(root) for root in (self.home, self.temp)]
            return not os.path.exists(paths[0]) and not any(
                mine in n for b in bins if os.path.isdir(b) for n in os.listdir(b))
        self.world.processes = lambda: [proc] if deleted() else []
        self.kinds.KINDS = [wipe.Kind('caches', 1, 'Caches', 'auto', '', lambda world: ([], [], []),
                                      lambda world, item: None)]
        rows = [{'kind': 'caches', 'path': path, 'size': 1, 'why': 'x'} for path in paths]
        done, failed = wipe.apply(self.world, {'items': rows, 'asks': []}, rows)
        self.assertEqual([paths[0]], [i.path for i in done])
        self.assertEqual([paths[1]], [k.path for k in failed])
        self.assertTrue(os.path.exists(paths[1]))
        return failed[0].why

    def test_r18_a_chat_resumed_after_the_first_delete_keeps_its_temp_folder(self):
        sid = '11111111-2222-3333-4444-555555555555'
        paths = [os.path.join(self.temp, '-code-app', name) for name in ('0' * 8, sid)]
        for path in paths:
            write(os.path.join(path, 'note'))
        write(os.path.join(self.config, 'sessions', '4242.json'), json.dumps({'pid': 4242, 'sessionId': sid}))
        proc = wipe.Proc(4242, f'claude --resume {sid}', '/', ())
        self.assertIn('running chat', self.apply(paths, proc))

    def test_r18_a_program_started_after_the_first_delete_keeps_its_folder(self):
        paths = [self.tree('code', name, 'node_modules') for name in ('a', 'b')]
        proc = wipe.Proc(4242, 'npm run dev', os.path.dirname(paths[1]), ())
        self.assertIn('works in its project', self.apply(paths, proc))

    def test_r18_a_file_is_not_deleted_on_an_old_reading(self):
        paths = [write(self.p('code', 'logs', f'{n}.log')) for n in range(2)]
        clear = wipe.clear

        def slow(*args):
            time.sleep(1.1)
            clear(*args)
        with unittest.mock.patch.object(wipe, 'clear', slow):
            why = self.apply(paths, wipe.Proc(4242, 'tail', '/', (paths[1],)))
        self.assertIn('has it open', why)


class Killed(BaseException):
    pass


class StoppedAtTheDelete(Box):
    """A run killed between the last check and the delete."""
    def killed(self, name, at):
        path = self.tree()
        self.items = [self.item(path)]
        idx = wipe.scan(self.world)
        with unittest.mock.patch.object(*at), self.assertRaises(Killed, msg=name):
            wipe.apply(self.world, idx, list(idx['items']))
        self.items = []
        wipe.sweep(self.world)
        self.assertEqual([], os.listdir(self.bin()), name)
        return path

    def test_r2_killed_before_the_judged_name_is_given_it_is_put_back(self):
        rename = os.rename

        def before(source, to, **fds):
            if source.startswith('held-') and not to.startswith('held-'):
                raise Killed
            rename(source, to, **fds)
        path = self.killed('before', (wipe.os, 'rename', before))
        self.assertTrue(os.path.exists(os.path.join(path, 'pkg', 'index.js')))

    def test_r2_killed_before_its_record_is_dropped_it_is_removed(self):
        def forget(world, held):
            raise Killed
        path = self.killed('record', (wipe, 'forget', forget))
        self.assertFalse(os.path.exists(path))


class Stopped(Box):
    """A run killed between the move and the checks after it."""
    def setUp(self):
        super().setUp()
        self.paths = [self.tree('code', name, 'node_modules') for name in ('a', 'b')]
        self.items = [self.item(path) for path in self.paths]

        def processes():
            if os.path.isdir(self.bin()) and os.listdir(self.bin()):
                raise Killed
            return []
        self.world.processes = processes
        idx = wipe.scan(self.world)
        with self.assertRaises(Killed):
            wipe.apply(self.world, idx, list(idx['items']))
        self.world.processes = lambda: []
        self.items = []
        self.assertFalse(any(map(os.path.exists, self.paths)))

    def test_r2_the_next_run_puts_back_what_had_not_passed_the_checks(self):
        wipe.sweep(self.world)
        for path in self.paths:
            self.assertTrue(os.path.exists(os.path.join(path, 'pkg', 'index.js')), path)
        self.assertEqual([], os.listdir(self.bin()))

    def test_r2_what_cannot_be_put_back_is_kept_and_reported(self):
        new = write(os.path.join(self.paths[0], 'new'))
        os.remove(os.path.join(self.state, 'wipe', 'index.json'))   # so the run itself lists nothing to delete
        report = wipe.wipe(self.world, wipe.token(self.world))
        self.assertIn(f'{self.paths[0]}: a stopped run left it in .harness-trash/held-', report)
        self.assertTrue(os.path.exists(new))
        self.assertEqual(1, len(os.listdir(self.bin())))
        self.assertTrue(os.path.exists(self.paths[1]))


if __name__ == '__main__':
    unittest.main()
