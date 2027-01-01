#!/usr/bin/env python3
"""The list of likely leftovers (offer.py). Every tree, home and scratchpad here is fake, in a temp folder."""
import contextlib, io, json, os, time, unittest
from unittest import mock

from test_cleanup import Case, HOUR, SID, git, put, tree
import burst, cleanup, copies, invariants, offer


class Offer(Case):
    def setUp(self):
        super().setUp()
        self.fake = os.path.join(self.at, 'home')
        os.makedirs(self.fake)
        for patch in (mock.patch.dict(os.environ, HOME=self.fake, XDG_CONFIG_HOME=self.fake),
                      mock.patch.object(offer, 'BIG', 200_000)):
            patch.start()
            self.addCleanup(patch.stop)
        self.cwd = os.path.join(self.at, 'cwd')   # --list looks in the folder it is run from: never the real one
        os.makedirs(self.cwd)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.cwd)
        self.ahead = 49 * HOUR

    def fill(self, folder, size=300_000):
        put(os.path.join(folder, 'data.bin'), 'x' * size)
        return folder

    def big(self, name, size=300_000):
        return self.fill(os.path.join(self.pad(), name), size)

    def copy(self, name='copy'):
        """A small clone with a file that is saved nowhere else."""
        origin = os.path.join(self.at, 'origin')
        put(os.path.join(origin, 'app.py'), 'code')
        self.repo(origin)
        to = os.path.join(self.pad(), name)
        git(self.at, 'clone', '-q', origin, to)
        put(os.path.join(to, 'mine.txt'), 'y')
        return to

    def fresh(self, path):
        """Every file and folder in it changed 3 hours ago."""
        late = time.time() + self.ahead - 3 * HOUR - 60
        for at, _, files in os.walk(path):
            for name in [at] + [os.path.join(at, file) for file in files]:
                os.utime(name, (late, late))
        return path

    def listing(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            offer.show()
        return out.getvalue()

    def numbered(self):
        return [line for line in self.listing().splitlines() if line[:1].isdigit() and '. ' in line[:5]]

    def row(self, path):
        found = [line for line in self.numbered() if f'| {path} |' in line]
        self.assertEqual(len(found), 1, self.listing())
        return found[0]

    def unlisted(self, path):
        self.assertNotIn(path, self.listing())


class Listing(Offer):
    def test_r14_biggest_first_with_numbers_and_a_total(self):
        small, large = self.big('a', 300_000), self.big('b', 900_000)
        first, second = self.numbered()
        self.assertTrue(first.startswith(f'1. 900 KB | {large} |'), first)
        self.assertTrue(second.startswith(f'2. 300 KB | {small} |'), second)
        said = self.listing()
        for words in ('2 listed, 1 MB in all', 'hints, not proof', 'Nothing was deleted', 'one worker'):
            self.assertIn(words, said)

    def test_r14_a_row_says_size_what_and_age(self):
        row = self.row(self.big('a'))
        self.assertEqual(row, f'1. 300 KB | {os.path.join(self.pad(), "a")} | a folder in a scratchpad, unchanged for 2 days')

    def test_r14_a_task_folder_of_docs_work_is_listed(self):
        top = os.path.join(self.at, 'proj')
        os.makedirs(os.path.join(top, '.git'))
        put(os.path.join(self.state, 'projects'), json.dumps(os.path.join(top, '.git')) + '\n')
        folder = self.fill(os.path.join(top, 'docs', 'work', 'task', 'out'))
        self.assertIn('a task folder in docs/work', self.row(folder))

    def test_r14_a_folder_with_a_change_within_a_day_is_not_listed(self):
        folder = self.big('a')
        late = time.time() + self.ahead - HOUR
        os.utime(os.path.join(folder, 'data.bin'), (late, late))
        self.unlisted(folder)

    def test_r14_a_small_folder_is_not_listed(self):
        self.unlisted(self.big('a', 1000))

    def test_r14_a_folder_that_holds_a_repo_is_listed_only_as_holding_it(self):
        folder = self.big('a')
        os.makedirs(os.path.join(folder, 'inner', '.git'))
        self.assertIn(f'| {folder} | holds 1 repo copy,', self.row(folder))

    def test_r14_a_folder_that_holds_a_bare_repo_is_not_listed(self):
        folder = self.big('a')
        for name in ('HEAD', 'objects', 'refs'):
            os.makedirs(os.path.join(folder, 'inner.git', name))
        self.unlisted(folder)

    def test_r14_a_cache_is_listed_from_the_size_floor(self):
        cache = self.fill(os.path.join(self.fake, '.npm', '_cacache'))
        small = self.fill(os.path.join(self.fake, '.cache', 'uv'), 1000)
        self.assertIn('the download cache of npm', self.row(cache))
        self.unlisted(small)

    def test_r14_docs_work_then_caches_then_scratchpads_and_the_rest_is_counted(self):
        self.big('a')
        cache = self.fill(os.path.join(self.fake, '.npm', '_cacache'))
        top = os.path.join(self.at, 'proj')
        os.makedirs(os.path.join(top, '.git'))
        put(os.path.join(self.state, 'projects'), json.dumps(os.path.join(top, '.git')) + '\n')
        work = self.fill(os.path.join(top, 'docs', 'work', 'task', 'out'))
        now, seen, measure = [0], [], offer.measure

        def slow(path, *args):
            seen.append(path)
            now[0] += offer.LIMIT * 0.75
            return measure(path, *args)
        with mock.patch.object(offer.time, 'monotonic', lambda: now[0]), mock.patch.object(offer, 'measure', slow):
            said = self.listing()
        self.assertEqual(seen, [work, cache])
        self.assertIn('1 not measured, out of time', said)

    def test_r14_a_test_never_reads_the_real_caches(self):
        cache = self.fill(os.path.join(self.fake, '.npm', '_cacache'))
        with mock.patch.object(offer, 'real_home', lambda: self.fake):
            self.unlisted(cache)

    def test_r14_a_row_the_guard_blocks_says_so(self):
        folder = self.big('a')
        with mock.patch.object(invariants, 'analyse', side_effect=RuntimeError):
            self.assertIn('the guard blocks this, remove it yourself', self.row(folder))

    def test_r14_a_claude_folder_and_the_guard_state_are_never_listable(self):
        ok = os.path.join(self.pad(), 'x')
        self.assertTrue(offer.listable(ok))
        self.assertFalse(offer.listable(os.path.join(self.pad(), '.claude', 'x')))
        self.assertFalse(offer.listable(ok + '\n'))
        with mock.patch.object(cleanup.usage, 'STATE', os.path.join(self.pad(), 'state')):
            self.assertFalse(offer.listable(os.path.join(self.pad(), 'state', 'x')))

    def test_r14_list_deletes_and_writes_nothing(self):
        self.big('a'), self.copy(), self.fill(os.path.join(self.fake, '.npm', '_cacache'))
        base = os.path.dirname(self.root)
        before = tree(base), tree(self.state)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cleanup.main(['--list'])
        self.assertIn('3 listed', out.getvalue())
        self.assertEqual((tree(base), tree(self.state)), before)

    def test_r13_a_repo_copy_of_any_size_is_listed_with_its_hint_and_stays(self):
        to = self.copy()
        before = tree(to)
        row = self.row(to)
        self.assertIn('a copy of ', row)
        self.assertIn('| hint: 1 uncommitted files', row)
        self.assertEqual(tree(to), before)


    def test_r14_a_repo_copy_is_listed_at_any_age_and_a_folder_is_not(self):
        folder, to = self.fresh(self.big('a')), self.fresh(self.copy())
        self.assertRegex(self.row(to), r'unchanged for 3 hours')
        self.unlisted(folder)

    def test_r14_a_folder_that_holds_repo_copies_is_one_row_at_any_age(self):
        box = os.path.join(self.pad(), 'box')
        for name in ('one', 'two'):
            os.makedirs(os.path.join(box, 'sub', name, '.git'))
        self.fill(box)
        self.fresh(box)
        self.assertIn(f'| {box} | holds 2 repo copies, unchanged for 3 hours', self.row(box))
        self.assertRegex(self.listing(), r'3 listed, 300 KB in all')   # what is inside the folder is counted once

    def test_r14_only_the_biggest_twenty_rows_are_printed_and_hinted(self):
        for n in range(22):
            self.big(f'f{n:02d}', 300_000 + n * 1000)
        hinted = self.copy()
        said = self.listing()
        self.assertEqual(len(self.numbered()), 20)
        self.assertRegex(said, r'3 more, 6\d\d KB in all')   # two folders and the small copy
        self.assertIn('23 listed', said)
        self.assertNotIn(hinted, said)

    def test_r14_no_hint_is_read_after_the_deadline(self):
        to = self.copy()
        with mock.patch.object(offer, 'LIMIT', -10), mock.patch.object(offer, 'items', lambda *_: (self.found, 0)), \
                mock.patch.object(copies, 'hint', side_effect=AssertionError):
            self.found = [(5, to, None, time.time())]
            self.assertIn('a git repo, unchanged for', self.row(to))
            self.assertIn('| hint: not checked: out of time', self.row(to))


    def test_r14_the_folder_it_is_run_from_is_listed_too_and_not_in_the_notice(self):
        task = self.fill(os.path.join(self.cwd, 'docs', 'work', 'task', 'out'))
        clone = os.path.join(self.cwd, 'docs', 'work', 'task', 'repo')
        os.makedirs(os.path.join(clone, '.git'))
        self.row(task)
        self.row(clone)
        offer.notice()
        self.assertEqual(burst.read('unsent.json', []), [])

    def test_r14_a_time_in_the_future_is_no_negative_age(self):
        with mock.patch.object(offer, 'items', lambda *_: ([(5, self.cwd, 'x', cleanup.clock() + 3 * HOUR)], 0)):
            self.assertIn('x, unchanged for 0 hours', self.row(self.cwd))


class Budget(Offer):
    def test_r14_list_budget_cuts_off_the_transcripts_and_the_search_and_shows_nothing_as_going(self):
        folder = os.path.join(self.app(), 'node_modules')
        to = self.copy()
        self.ps(900001, 'claude')
        put(os.path.join(self.cfg, 'sessions', '900001.json'),
            {'pid': 900001, 'sessionId': SID, 'startedAt': time.time() * 1000, 'status': 'busy'})
        put(os.path.join(self.cfg, 'projects', 'p', f'{SID}.jsonl'), '{}')
        now, names = [0], cleanup.names

        def slow(data):   # reading one block of a transcript takes 100 seconds
            now[0] += 100
            return names(data)
        out = io.StringIO()
        with mock.patch.object(cleanup.time, 'monotonic', lambda: now[0]), mock.patch.object(cleanup, 'names', slow), \
                contextlib.redirect_stdout(out):
            cleanup.main(['--list'])
        said = out.getvalue()
        self.assertRegex(said, rf'stays .*{folder}  not checked, out of time')
        self.assertNotRegex(said, r'(?m)^goes ')
        self.assertIn('0 would go', said)
        self.assertIn('1 folder and 0 scratchpads not checked', said)
        self.assertRegex(said, r'[1-9]\d* places? not searched, out of time')
        self.assertNotIn(to, said)

    def test_r14_list_budget_a_place_not_searched_lists_nothing_of_it_and_is_counted(self):
        self.big('a')
        to = self.copy()
        task = self.fill(os.path.join(self.cwd, 'docs', 'work', 'task', 'out'))
        unsearched = []
        self.assertEqual(copies.find(self.cwd, time.monotonic() - 1, unsearched), [])
        self.assertEqual(unsearched, [os.path.join(self.cwd, 'docs', 'work'), self.pad()])   # scratchpads are searched last
        cache = self.fill(os.path.join(self.fake, *offer.CACHES[0][0]))
        found = [path for path, *_ in offer.candidates(self.cwd, [], time.monotonic() - 1)]
        self.assertEqual(found, [cache])
        for path in (to, task):
            self.assertNotIn(path, found)

    def test_r14_list_budget_a_search_cut_off_leaves_time_to_measure_what_it_found(self):
        small = self.big('a')
        for n in range(40):
            os.makedirs(os.path.join(self.pad(), 'deep', str(n)))
        task = self.fill(os.path.join(self.cwd, 'docs', 'work', 'task', 'out'))
        cache = self.fill(os.path.join(self.fake, *offer.CACHES[0][0]))
        now, walk, pad = [0], os.walk, self.pad()

        def slow(top, *args, **kwargs):   # searching one folder of the scratchpad takes a second
            for step in walk(top, *args, **kwargs):
                now[0] += top == pad
                yield step
        out = io.StringIO()
        with mock.patch.object(time, 'monotonic', lambda: now[0]), mock.patch.object(os, 'walk', slow), \
                contextlib.redirect_stdout(out):
            offer.show(25)
        said = out.getvalue()
        for path in (task, cache):
            self.assertIn(f'| {path} |', said)
        self.assertNotIn(small, said)   # nothing of a place not searched to the end
        self.assertIn('1 place not searched, out of time', said)


class Notice(Offer):
    def test_r14_the_notice_leaves_a_repo_copy_of_under_a_day(self):
        self.fresh(self.copy())
        offer.notice()
        self.assertEqual(burst.read('unsent.json', []), [])

    def notices(self):
        return burst.read('unsent.json', [])

    def test_r14_the_notice_names_the_biggest_three_and_runs_no_git(self):
        paths = [self.big(name, size) for name, size in (('a', 300_000), ('b', 600_000), ('c', 500_000), ('d', 400_000))]
        with mock.patch.object(copies, 'git', side_effect=AssertionError), mock.patch.object(cleanup, 'git', side_effect=AssertionError):
            offer.notice()
        said, = self.notices()
        for words in ('4 folders', '2 MB','--list', 'one worker', 'hands off', 'wrap-up', *paths[1:]):
            self.assertIn(words, said)
        self.assertNotIn(paths[0], said)
        self.assertEqual(len(self.told), 1)

    def test_r14_the_notice_comes_once_a_day_and_only_for_new_items(self):
        self.big('a')
        offer.notice()
        self.big('b')
        offer.notice()
        self.assertEqual(len(self.notices()), 1, 'twice in a day')
        self.ahead += 25 * HOUR
        offer.notice()
        self.assertEqual(len(self.notices()), 2)
        self.ahead += 25 * HOUR
        offer.notice()
        self.assertEqual(len(self.notices()), 2, 'nothing new')

    def test_r14_the_notice_cuts_a_slow_search_off_and_says_so(self):
        small = self.big('a')
        for n in range(40):
            os.makedirs(os.path.join(self.pad(), 'deep', str(n)))
        cache = self.fill(os.path.join(self.fake, *offer.CACHES[0][0]))
        now, walk, pad = [0], os.walk, self.pad()

        def slow(top, *args, **kwargs):   # searching one folder of the scratchpad takes a second
            for step in walk(top, *args, **kwargs):
                now[0] += top == pad
                yield step
        with mock.patch.object(time, 'monotonic', lambda: now[0]), mock.patch.object(os, 'walk', slow):
            self.ahead += 25 * HOUR
            offer.notice(25)
        said, = self.notices()
        self.assertIn(cache, said)
        self.assertNotIn(small, said)   # nothing of a place not searched to the end
        self.assertIn('1 place not searched, out of time', said)

    def test_r14_the_notice_starts_no_item_after_the_deadline(self):
        self.big('a')
        offer.notice(time.monotonic() - 1)
        self.assertEqual(self.notices(), [])


if __name__ == '__main__':
    unittest.main()
