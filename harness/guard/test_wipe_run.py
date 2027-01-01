#!/usr/bin/env python3
"""/wipe from end to end with the real finders, on a fake Mac in a temp folder. The tool runner is faked and the process
table and lsof are stand-ins, so nothing real is asked to clean."""
import os, sys, time, unittest, warnings
from unittest import mock

from test_wipe_copies import commit, git
from test_wipe_finds import OTHER, Case, put
import burst, cleanup, route, wipe, wipe_finds

HERE = os.path.dirname(os.path.abspath(__file__))
CHILD = '''import sys, time
sys.path.insert(0, {here!r})
import cleanup, wipe, wipe_finds

cleanup.ROOT, cleanup.LSOF = {temp!r}, {lsof!r}
wipe_finds.shutil.which = lambda name: None
world = wipe.World(home={home!r}, temp={temp!r}, state={state!r}, config={cfg!r}, temps=({temp!r},), projects=({proj!r},),
                   here=None, run=None, crontab=lambda: '', now=time.time() + {later})
sys.exit(wipe.main(sys.argv[1:], world=world))
'''


class Run(Case):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.dict(sys.modules, {'wipe': wipe}),   # Case stubs it for the finders' own tests
                      mock.patch.object(wipe_finds.shutil, 'which', lambda name: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.proj = self.h('proj')
        os.makedirs(self.proj)
        git(self.proj, 'init', '-q')
        commit(self.proj, 'a.txt', 'one\n')
        self.clone = os.path.join(self.proj, 'docs', 'work', 'task', 'clone')
        git(self.home, 'clone', '-q', self.proj, self.clone)
        put(self.h('app', 'package.json'), '{}')
        put(self.h('app', 'package-lock.json'), '{}')
        self.install = self.h('app', 'node_modules')
        put(os.path.join(self.install, 'dep', 'index.js'))
        put(os.path.join(self.install, '.package-lock.json'), {'packages': {'node_modules/dep': {}}})   # npm's record
        chat = os.path.join(self.temp, '-p', OTHER)
        self.plain = put(os.path.join(chat, 'notes.txt'))
        self.dirty = os.path.join(chat, 'scratchpad', 'dirty')
        os.makedirs(os.path.dirname(self.dirty))
        git(self.home, 'clone', '-q', self.proj, self.dirty)
        put(os.path.join(self.dirty, 'unsaved.txt'))

    def real_world(self, here=None):
        return wipe.World(home=self.home, temp=self.temp, state=self.state, config=self.cfg, temps=(self.temp,),
                          projects=(self.proj,), here=None, run=lambda *a, **k: self.ran.append(a), crontab=lambda: '',
                          now=time.time() + self.later)

    def temp_install(self):
        """An install in the temp folder of an ended chat."""
        at = os.path.join(self.temp, '-p', OTHER, 'scratchpad', 'web')
        put(os.path.join(at, 'package.json'), '{}')
        put(os.path.join(at, 'package-lock.json'), '{}')
        modules = os.path.join(at, 'node_modules')
        put(os.path.join(modules, 'dep', 'index.js'))
        put(os.path.join(modules, '.package-lock.json'), {'packages': {'node_modules/dep': {}}})
        return modules

    def wiped_and_listed(self, *stays):
        """Run a wipe with the shipped finders and then a list. `stays` are still there and both reports name them."""
        temporary = self.temp_install()
        world = self.real_world()
        with mock.patch.object(wipe_finds.shutil, 'which', lambda name: '/x/' + name):   # the clean commands exist
            listed = wipe.plan(world)
            report = wipe.run_wipe(world, secret=wipe.token(world))
        self.assertEqual(self.ran, [])
        self.assertFalse(os.path.exists(temporary), report)
        for path in stays:
            self.assertTrue(os.path.exists(path), f'{path}\n{report}')
            for told in (report, listed):
                self.assertRegex(told, r'\d+ [KMG]?B ~%s: /wipe does not delete this kind' % path[len(self.home):])

    def test_r6_caches_are_listed_and_neither_deleted_nor_cleaned(self):
        downloads = self.h('Library', 'Caches', 'Homebrew', 'downloads')
        npm = self.h('.npm', '_cacache')
        put(os.path.join(downloads, 'pkg.tar.gz'))
        put(os.path.join(npm, 'index'))
        self.wiped_and_listed(downloads, npm)
        for path in (os.path.join(downloads, 'pkg.tar.gz'), os.path.join(npm, 'index')):
            self.assertTrue(os.path.exists(path), path)

    def test_r7_an_idle_project_install_is_listed_and_stays(self):
        self.wiped_and_listed(self.install)

    def test_r3_r9_r12_r13_a_run_removes_exactly_the_idle_things_and_no_repo_copy(self):
        temporary = self.temp_install()
        world = self.real_world()
        report = wipe.run_wipe(world, secret=wipe.token(world))
        for gone in (temporary,):
            self.assertFalse(os.path.exists(gone), f'{gone}\n{report}')
        for stays in (self.proj, self.h('proj', 'a.txt'), self.install, self.h('app', 'package.json'), self.clone, self.dirty,
                      os.path.join(self.dirty, 'unsaved.txt'), self.plain):
            self.assertTrue(os.path.exists(stays), f'{stays}\n{report}')
        self.assertRegex(report, r'Free space [\d.]+ GB before, [\d.]+ GB after')
        with open(cleanup.home('log')) as f:
            logged = f.read()
        for gone in (temporary,):
            self.assertIn(gone, logged)
        for stays in (self.install, self.clone, self.dirty):
            self.assertNotIn(stays, logged)
        self.assertEqual(self.ran, [])

    def typed_here(self):
        """The hooks of a chat, with the sandbox as their Mac."""
        script = put(os.path.join(self.at, 'child.py'), CHILD.format(
            here=HERE, home=self.home, temp=self.temp, state=self.state, cfg=self.cfg, proj=self.proj,
            lsof=cleanup.LSOF, later=self.later))
        quiet = warnings.catch_warnings()   # a hook ends while its child runs on, which Popen warns about
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        warnings.filterwarnings('ignore', 'subprocess .* is still running', ResourceWarning)
        for patch in (mock.patch.object(wipe, 'CHILD', [sys.executable, script]),
                      mock.patch.object(wipe.World, 'real', self.real_world),
                      mock.patch.object(burst, 'unattended', lambda: False),
                      mock.patch.object(wipe, 'mac', lambda: True)):
            patch.start()
            self.addCleanup(patch.stop)
        return {'hook_event_name': 'UserPromptSubmit', 'prompt': '/wipe list', 'cwd': self.home}

    def test_r3_a_typed_list_answers_in_time_and_deletes_nothing(self):
        hook = self.typed_here()
        start = time.monotonic()
        said = route.decide(hook)
        self.assertLess(time.monotonic() - start, 15)
        self.assertIn('Nothing was deleted', str(said))
        for path in (self.clone, self.install, self.plain, self.dirty):
            self.assertTrue(os.path.exists(path), path)
        self.assertEqual(wipe.news({}), '')   # it was shown with the answer

    def test_r4_a_late_report_is_shown_once(self):
        hook = self.typed_here()
        with mock.patch.object(wipe, 'WAIT', 0):
            self.assertIn('still running', str(route.decide(hook)))
        deadline = time.monotonic() + 15
        world = self.real_world()
        while (wipe.busy(world) or not os.path.exists(wipe.state(world, 'new'))) and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertIn('Nothing was deleted', wipe.news({}))
        self.assertEqual(wipe.news({}), '')

    def test_r1_typed_starts_nothing_for_an_agent_a_report_or_an_unattended_run(self):
        hook = self.typed_here()
        with mock.patch('subprocess.Popen') as start:
            self.assertIsNone(wipe.typed(dict(hook, agent_id='a1', prompt='/wipe')))
            with mock.patch.object(wipe.guard, 'is_report', lambda prompt: True):
                self.assertIsNone(wipe.typed(dict(hook, prompt='/wipe')))
            with mock.patch.object(burst, 'unattended', lambda: True):
                self.assertIn('unattended', wipe.typed(dict(hook, prompt='/wipe')))
        start.assert_not_called()


if __name__ == '__main__':
    unittest.main()
