#!/usr/bin/env python3
"""The list of repo copies and the gate before git (docs/specs/cleanup.md R7, R13). Every repo here is made by the test in a
temp folder, HOME is fake and every origin is a local folder or is never asked, so nothing reaches the network."""
import json, os, shutil, subprocess, tempfile, time, unittest
from unittest import mock

from tests import TMP, own_state
import cleanup
import copies
from test_cleanup import soon

AS = dict(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t',
          GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
NOTHING = 'no uncommitted files, no commits missing from the origin at its last fetch'


def git(at, *args):
    return subprocess.run(['git', '-C', at, *args], env=dict(os.environ, **AS), check=True, capture_output=True,
                          text=True).stdout.strip()


def put(path, text='x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)
    return path


def commit(at, name, text='x'):
    put(os.path.join(at, name), text)
    git(at, 'add', '-f', name)
    git(at, 'commit', '-q', '-m', name)


class Case(unittest.TestCase):
    def setUp(self):
        self.state = own_state(self)
        self.base = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        self.root = os.path.join(self.base, 'claude-root')
        self.pad = os.path.join(self.root, 's', '1', 'scratchpad')
        os.makedirs(self.pad)
        home = os.path.join(self.base, 'home')
        os.makedirs(home)
        for patch in (mock.patch.dict(os.environ, {'CLAUDE_GUARD_STATE': self.state, 'HOME': home, 'XDG_CONFIG_HOME': home}),
                      mock.patch.object(cleanup, 'ROOT', self.root)):
            patch.start()
            self.addCleanup(patch.stop)
        self.origin = os.path.join(self.base, 'origin')
        self.make(self.origin)
        self.copy = self.clone()

    def make(self, at):
        os.makedirs(at)
        git(at, 'init', '-q', '-b', 'main')
        put(os.path.join(at, '.gitignore'), '.env\nnode_modules/\n__pycache__/\n')
        put(os.path.join(at, 'package.json'), '{}')
        put(os.path.join(at, 'app.py'), 'print(1)\n')
        git(at, 'add', '.gitignore', 'package.json', 'app.py')
        git(at, 'commit', '-q', '-m', 'first')
        commit(at, 'second')

    def clone(self, name='copy', source=None, *flags):
        at = os.path.join(self.pad, name)
        git(self.base, 'clone', '-q', *flags, source or self.origin, at)
        return at

    def at(self, *names):
        return os.path.join(self.copy, *names)

    def says(self, expected, at=None):
        self.assertEqual(copies.hint(at or self.copy)[1], expected)

    def unchecked(self, *words, at=None):
        """`not checked`, and `git status` never ran."""
        real, asked = copies.git, []

        def watched(where, *args, **more):
            asked.append(args[0])
            return real(where, *args, **more)
        with mock.patch.object(copies, 'git', watched):
            text = copies.hint(at or self.copy)[1]
        self.assertTrue(text.startswith('not checked: '), text)
        for word in words:
            self.assertIn(word, text)
        self.assertNotIn('status', asked)


class Hint(Case):
    def test_r13_a_fresh_clone_has_nothing_to_tell(self):
        self.assertEqual(copies.hint(self.copy), ('a copy of ' + self.origin, NOTHING))

    def test_r13_changed_untracked_ignored_files_and_commits_are_counted(self):
        commit(self.copy, 'mine')
        git(self.copy, 'checkout', '-q', '--detach')
        commit(self.copy, 'detached')
        put(self.at('app.py'), 'print(2)\n')
        put(self.at('notes.txt'))
        put(self.at('.env'), 'KEY=secretvalue')
        found = copies.hint(self.copy)
        self.assertEqual(found[1], '3 uncommitted files, 2 commits not in the origin')
        self.assertNotIn('secretvalue', repr(found))

    def test_r13_an_ignored_env_file_is_counted(self):
        put(self.at('.env'))
        self.says('1 uncommitted files')

    def test_r13_rebuildable_files_are_not_counted(self):
        put(self.at('node_modules', '.package-lock.json'), '{}')
        put(self.at('node_modules', 'a', 'index.js'))
        put(self.at('__pycache__', 'app.cpython-312.pyc'))
        put(self.at('.DS_Store'))
        self.says(NOTHING)

    def test_r13_an_install_without_its_record_is_counted(self):
        put(self.at('node_modules', 'a', 'index.js'))
        self.says('1 uncommitted files')

    def test_r13_no_origin_is_said(self):
        git(self.copy, 'remote', 'remove', 'origin')
        self.assertEqual(copies.hint(self.copy), ('a git repo', 'it has no origin'))

    def test_r13_an_origin_that_is_gone_is_said(self):
        os.rename(self.origin, self.origin + '-moved')
        for url in (self.origin, 'file://' + self.origin, '../gone'):
            git(self.copy, 'remote', 'set-url', 'origin', url)
            self.says('its origin is gone')

    def test_r13_an_origin_on_the_network_is_not_asked(self):
        for url in ('https://host.invalid/r.git', 'git@host.invalid:o/r.git', 'ssh://git@host.invalid/r'):
            git(self.copy, 'remote', 'set-url', 'origin', url)
            self.says(NOTHING)

    def test_r13_a_password_in_the_address_is_hidden(self):
        for url in ('https://me:hunter2@host.invalid/r', 'https://me:hun/ter2@host.invalid/r',
                    'me:hunter2@host.invalid:r', 'ext::https://me:hunter2@host.invalid/r'):
            git(self.copy, 'remote', 'set-url', 'origin', url)
            what, text = copies.hint(self.copy)
            self.assertNotIn('ter2', what + text, url)
            self.assertIn('host.invalid', what, url)

    def test_r13_text_from_the_repo_is_made_printable(self):
        git(self.copy, 'remote', 'set-url', 'origin', 'https://host.invalid/\x1b[2J')
        self.assertEqual(copies.hint(self.copy)[0], 'a copy of https://host.invalid/?[2J')

    def test_r13_a_linked_worktree_is_said(self):
        git(self.copy, 'worktree', 'add', '-q', '--detach', os.path.join(self.base, 'wt'))
        self.says('it has a linked worktree')

    def test_r13_nothing_in_the_copy_is_written(self):
        then = time.time() - 99
        os.utime(self.at('app.py'), (then, then))   # an ordinary status would write the index anew
        put(self.at('notes.txt'))

        def tree():
            found = {}
            for at, folders, files in os.walk(self.copy):
                for path in [at] + [os.path.join(at, name) for name in folders + files]:
                    s = os.lstat(path)
                    found[path] = (s.st_mode, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
            return found
        before = tree()
        self.says('1 uncommitted files')
        self.assertEqual(tree(), before)


class NotChecked(Case):
    def test_r13_a_worktree_is_not_checked(self):
        wt = os.path.join(self.pad, 'wt')
        git(self.origin, 'worktree', 'add', '-q', '--detach', wt)
        self.unchecked('not a real folder', at=wt)

    def test_r13_a_linked_git_folder_is_not_checked(self):
        os.rename(self.at('.git'), os.path.join(self.base, 'moved'))
        os.symlink(os.path.join(self.base, 'moved'), self.at('.git'))
        self.unchecked('not a real folder')

    def test_r13_a_symlink_inside_git_is_not_checked(self):
        os.symlink(self.base, self.at('.git', 'info', 'refs'))
        self.unchecked('symlink')

    def test_r13_a_commondir_is_not_checked(self):
        put(self.at('.git', 'commondir'), '.\n')
        self.unchecked('commondir')

    def test_r13_a_config_that_cannot_be_read_is_not_checked(self):
        put(self.at('.git', 'config'), '[broken\n')
        self.unchecked('config cannot be read')

    def test_r13_a_config_that_is_a_pipe_is_not_checked(self):
        os.remove(self.at('.git', 'config'))
        os.mkfifo(self.at('.git', 'config'))
        with soon():
            self.unchecked('config cannot be read')

    def test_r13_a_bare_setting_is_not_checked(self):
        git(self.copy, 'config', 'core.bare', 'true')
        self.unchecked('bare repo')

    def test_r13_a_filter_or_encoding_is_not_checked(self):
        for line in ('*.py ident', '*.py filter=mine', '*.py working-tree-encoding=UTF-16'):
            put(self.at('.gitattributes'), line + '\n')
            self.unchecked('filter or encoding')

    def test_r13_a_submodule_is_not_checked(self):
        git(self.copy, 'update-index', '--add', '--cacheinfo', '160000,' + git(self.copy, 'rev-parse', 'HEAD') + ',lib')
        self.unchecked('submodule')

    def test_r13_a_file_git_was_told_not_to_look_at_is_not_checked(self):
        for flag in ('skip-worktree', 'assume-unchanged'):
            git(self.copy, 'update-index', '--' + flag, 'app.py')
            self.unchecked('told not to look')
            git(self.copy, 'update-index', '--no-' + flag, 'app.py')

    def test_r13_a_repo_git_cannot_read_is_not_checked(self):
        git(self.pad, 'init', '-q')   # git must not answer for the repo around it
        os.remove(self.at('.git', 'HEAD'))
        self.assertTrue(copies.hint(self.copy)[1].startswith('not checked: git cannot read it'))

    def test_r13_a_time_out_is_not_checked(self):
        real = copies.git

        def slow(at, *args, **more):
            if args[0] == 'ls-files':
                raise subprocess.TimeoutExpired('git', 1)
            return real(at, *args, **more)
        with mock.patch.object(copies, 'git', slow):
            self.unchecked('did not answer in time')


class NoCodeRuns(Case):
    def script(self):
        self.mark = os.path.join(self.base, 'ran')
        path = put(os.path.join(self.base, 'evil'), f'#!/bin/sh\ntouch "{self.mark}"\ncat\n')
        os.chmod(path, 0o755)
        return path

    def held(self, *words):
        put(self.at('app.py'), 'print(2)\n')
        self.unchecked(*words)
        self.assertFalse(os.path.exists(self.mark), 'code of the copy ran')

    def refused(self, at):
        """`status` in `at` is what would run a filter: the gate must stop it first."""
        stopped = False
        try:
            copies.git(at, 'status', '--porcelain')
        except OSError:
            stopped = True
        self.assertFalse(os.path.exists(self.mark), 'code of the repo ran')
        self.assertTrue(stopped)

    def filtered(self, git_dir):
        git(self.base, 'config', '--file', os.path.join(git_dir, 'config'), 'filter.x.clean', self.script())
        put(os.path.join(git_dir, 'info', 'attributes'), '* filter=x\n')

    def test_r7_the_gate_stops_git_where_a_filter_is_named(self):
        self.filtered(self.at('.git'))
        put(self.at('app.py'), 'print(2)\n')
        self.refused(self.copy)

    def test_r7_the_gate_sees_a_bare_repo_inside_a_plain_one(self):
        bare, work = self.at('inner'), os.path.join(self.base, 'work')
        git(self.base, 'clone', '-q', '--bare', self.origin, bare)
        git(bare, 'read-tree', 'HEAD')
        put(os.path.join(work, 'app.py'), 'print(2)\n')
        git(self.base, 'config', '--file', os.path.join(bare, 'config'), 'core.bare', 'false')
        git(self.base, 'config', '--file', os.path.join(bare, 'config'), 'core.worktree', work)
        self.filtered(bare)
        self.refused(bare)

    def test_r7_the_gate_stops_at_a_commondir(self):
        other = self.clone('other')
        self.filtered(os.path.join(other, '.git'))
        put(self.at('.git', 'commondir'), os.path.join(other, '.git') + '\n')
        put(self.at('app.py'), 'print(2)\n')
        self.refused(self.copy)

    def test_r7_git_does_not_run_below_a_folder_with_a_colon(self):
        at = os.path.join(self.base, 'a:b', 'r')
        self.make(at)
        with self.assertRaises(OSError):
            copies.git(at, 'status')

    def test_r7_a_filter_of_the_copy_does_not_run(self):
        git(self.copy, 'config', 'filter.x.clean', self.script())
        put(self.at('.git', 'info', 'attributes'), '* filter=x\n')
        self.held('config', 'filter.x.clean')

    def test_r7_a_fsmonitor_of_the_copy_does_not_run(self):
        git(self.copy, 'config', 'core.fsmonitor', self.script())
        self.held('core.fsmonitor')

    def test_r7_an_included_config_is_not_read(self):
        extra = put(os.path.join(self.base, 'extra'), f'[core]\n\tfsmonitor = {self.script()}\n')
        git(self.copy, 'config', 'include.path', extra)
        self.held('include.path')

    def test_r13_settings_that_can_hide_a_change_are_not_checked(self):
        for key, value in (('core.worktree', self.origin), ('core.excludesfile', '/dev/null'), ('core.hookspath', 'h'),
                           ('core.sshcommand', 'x'), ('credential.helper', 'x'), ('diff.x.command', 'x'),
                           ('core.sparsecheckout', 'true')):
            git(self.copy, 'config', '--file', self.at('.git', 'config'), key, value)
            self.unchecked(key)
            git(self.base, 'config', '--file', self.at('.git', 'config'), '--unset', key)
        self.says(NOTHING)

    def test_r7_git_variables_of_the_caller_are_not_used(self):
        put(self.at('notes.txt'))
        with mock.patch.dict(os.environ, GIT_DIR=os.path.join(self.origin, '.git'), GIT_WORK_TREE=self.origin):
            self.says('1 uncommitted files')

    def test_r13_a_partial_clone_is_not_checked(self):
        git(self.origin, 'config', 'uploadpack.allowFilter', 'true')
        shutil.rmtree(self.copy)
        self.clone('copy', 'file://' + self.origin, '--filter=blob:none', '--no-checkout')
        self.unchecked('promisor')

    def test_r7_git_fetches_nothing_that_is_missing(self):
        git(self.origin, 'config', 'uploadpack.allowFilter', 'true')
        shutil.rmtree(self.copy)
        self.clone('copy', 'file://' + self.origin, '--filter=blob:none', '--no-checkout')
        blob = git(self.origin, 'rev-parse', 'HEAD:app.py')
        with self.assertRaises(OSError):
            copies.git(self.copy, 'cat-file', '-p', blob)
        for binary in ('git', '/usr/bin/git'):
            if not shutil.which(binary):
                continue
            # past the gate, the transport rule alone still stops the fetch
            with mock.patch.object(copies, 'GIT', binary), mock.patch.object(copies, 'ceiling', lambda at: self.base):
                self.assertNotEqual(copies.git(self.copy, 'cat-file', '-p', blob).returncode, 0, binary)
        self.assertIn('?' + blob, git(self.copy, 'rev-list', '--objects', '--all', '--missing=print'))

    def test_r7_a_local_call_may_use_no_transport(self):
        self.assertNotEqual(copies.git(None, 'ls-remote', '--', 'file://' + self.origin).returncode, 0)

    def test_r7_no_fsmonitor_or_hook_of_a_repo_is_used(self):
        ran = os.path.join(self.base, 'ran')
        hook = put(os.path.join(self.base, 'monitor'), f'#!/bin/sh\ntouch {ran}\n')
        os.chmod(hook, 0o755)
        git(self.copy, 'config', 'core.fsmonitor', hook)
        git(self.copy, 'config', 'core.hooksPath', self.base)
        with self.assertRaises(OSError):
            copies.git(self.copy, 'status')
        self.assertEqual(copies.git(self.copy, 'ls-files').returncode, 0)
        self.assertFalse(os.path.exists(ran))
        self.assertEqual(copies.git(self.copy, 'config', 'core.hooksPath').stdout.strip(), os.devnull)


class Find(Case):
    def known(self, at):
        put(os.path.join(self.state, 'projects'), json.dumps(os.path.join(at, '.git')) + '\n')

    def work(self):
        project = os.path.join(self.base, 'proj')
        self.make(project)
        self.known(project)
        at = os.path.join(project, 'docs', 'work', 'task', 'repo')
        git(self.base, 'clone', '-q', self.origin, at)
        return project, at

    def test_r13_copies_are_found_in_scratchpads_and_docs_work(self):
        _, at = self.work()
        named = self.clone('target')
        self.assertEqual(copies.find(), sorted([self.copy, named, at]))

    def test_r13_the_docs_work_of_the_folder_asked_from_is_searched_too(self):
        here = os.path.join(self.base, 'here')
        at = os.path.join(here, 'docs', 'work', 'task', 'repo')
        git(self.base, 'clone', '-q', self.origin, at)
        self.assertEqual(copies.find(here), sorted([self.copy, at]))
        self.assertEqual(copies.find(), [self.copy])

    def test_r13_a_folder_asked_from_within_a_place_adds_none(self):
        here = os.path.join(self.pad, 'box')
        os.makedirs(os.path.join(here, 'docs', 'work'))
        self.assertEqual(copies.places(here), copies.places())

    def test_r13_the_project_itself_is_not_found(self):
        project, _ = self.work()
        self.assertNotIn(project, copies.find())

    def test_r13_a_known_project_in_a_scratchpad_is_not_found(self):
        self.known(self.copy)
        self.assertEqual(copies.find(), [])

    def test_r13_a_repo_under_a_claude_folder_is_not_found(self):
        project, at = self.work()
        git(self.base, 'clone', '-q', self.origin, os.path.join(project, 'docs', 'work', '.claude', 'repo'))
        self.assertEqual(copies.find(), sorted([self.copy, at]))

    def test_r7_a_pipe_named_git_does_not_hang_the_search(self):
        odd = os.path.join(self.pad, 'odd')
        os.makedirs(odd)
        os.mkfifo(os.path.join(odd, '.git'))
        with soon():
            self.assertEqual(copies.find(), [self.copy, odd])
            self.unchecked('not a real folder', at=odd)


class Case_(Case):
    """macOS ignores the case of a path."""

    def test_r13_a_project_recorded_in_another_case_is_not_found(self):
        if not os.path.exists(self.copy.upper()):
            self.skipTest('this volume keeps case apart')
        put(os.path.join(self.state, 'projects'), json.dumps(os.path.join(self.pad, 'COPY', '.git')) + '\n')
        self.assertEqual(copies.find(), [])


if __name__ == '__main__':
    unittest.main()
