#!/usr/bin/env python3
"""Cleanup of temp folders (docs/specs/cleanup.md). Every tree here is fake and lies in a temp folder. Most tests that keep a
folder also have a control folder that must go, so that a sweep which does nothing at all passes none of them."""
import ast, contextlib, fcntl, glob, io, json, os, random, re, shutil, signal, stat, subprocess, sys, tempfile, time, unittest
from unittest import mock

from tests import TMP, HERE, QueueCase, own_state
import burst, guard, route
import cleanup

HOUR = 3600
SID = '11111111-2222-3333-4444-555555555555'
GIT = dict(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t',
           GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)


def git(at, *args):
    return subprocess.run(['git', '-C', at, *args], env=dict(os.environ, **GIT), check=True, capture_output=True, text=True).stdout


def put(path, text='x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text if isinstance(text, str) else json.dumps(text))
    return path


def tree(top, times=True):
    """Everything under `top`, with what a change would move."""
    found = {}
    for at, folders, files in os.walk(top):
        for name in [''] + folders + files:
            path = os.path.join(at, name) if name else at
            s = os.lstat(path)
            found[path] = (s.st_mode, s.st_size, s.st_ino) + ((s.st_mtime_ns, s.st_ctime_ns) if times else ())
    return found


@contextlib.contextmanager
def soon(seconds=10):
    """Fail, rather than hang the run, when what is inside blocks."""
    def late(*_):
        raise AssertionError(f'still blocked after {seconds} seconds')
    old = signal.signal(signal.SIGALRM, late)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


class Case(unittest.TestCase):
    def setUp(self):
        self.state = own_state(self)
        base = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        self.root, self.q, self.cfg, self.at = (os.path.join(base, n) for n in ('claude-root', 'queue', 'cfg', 'at'))
        for folder in (self.root, self.q, os.path.join(self.cfg, 'sessions'), self.at):
            os.makedirs(folder)
        self.ps_file, self.lsof_file = os.path.join(self.at, 'ps'), os.path.join(self.at, 'lsof.out')
        put(os.path.join(self.state, 'cleanup', 'since'), {'at': 0})   # the first day, which only logs, is over
        self.rows = []
        self.ps(1, '/sbin/launchd')
        put(self.lsof_file, 'p1\nn/\n')
        lsof = put(os.path.join(self.at, 'lsof'), f'#!/bin/sh\nif [ -s "{self.lsof_file}" ]; then cat "{self.lsof_file}"; echo p$PPID; fi\nexit 1\n')
        os.chmod(lsof, 0o755)
        self.ahead = 7 * HOUR   # the sweep's clock runs this far ahead: every file made now is old
        self.space = 100e9
        self.told = []
        for patch in (mock.patch.dict(os.environ, {'CLAUDE_GUARD_STATE': self.state, 'CLAUDE_GUARD_QUEUE': self.q,
                                                   'CLAUDE_CONFIG_DIR': self.cfg, 'CLAUDE_AWAKE_PS': self.ps_file}),
                      mock.patch.object(cleanup, 'ROOT', self.root), mock.patch.object(cleanup, 'LSOF', lsof),
                      mock.patch.object(cleanup, 'TEMP', (self.root,)),
                      mock.patch.object(cleanup, 'clock', lambda: time.time() + self.ahead),
                      mock.patch.object(cleanup, 'free', lambda: self.space),
                      mock.patch.object(burst, 'notify', self.told.append)):
            patch.start()
            self.addCleanup(patch.stop)

    # --- the fake machine
    def ps(self, pid, command, age='10:00'):
        self.rows.append(f'{pid} 1 {age} S {command}')
        put(self.ps_file, '\n'.join(self.rows) + '\n')

    def chat(self, sid=SID, pid=900001, status='busy', names=''):
        self.ps(pid, 'claude')
        put(os.path.join(self.cfg, 'sessions', f'{pid}.json'),
            {'pid': pid, 'sessionId': sid, 'startedAt': (time.time() - 599) * 1000, 'status': status})
        put(os.path.join(self.cfg, 'projects', 'p', f'{sid}.jsonl'), json.dumps({'text': f'work in {names} now'}) + '\n')

    def job(self, cwd, status='waiting'):
        put(os.path.join(self.q, 'j', 'job.json'), {'name': 'j', 'then': 't', 'cwd': cwd, 'model': 'sonnet', 'max_turns': 1,
            'edits': False, 'created': time.time(), 'status': status, 'attempts': 0, 'after': None, 'command': None, 'pid': None})

    # --- the fake tree
    def pad(self, n=1):
        at = os.path.join(self.root, 's', f'{n:012d}', 'scratchpad')
        os.makedirs(at, exist_ok=True)
        return at

    def app(self, n=1, name='app'):
        """A plain clone with an install: the folder that may go."""
        at = os.path.join(self.pad(n), name)
        put(os.path.join(at, 'package.json'), '{}')
        put(os.path.join(at, 'index.js'), 'code')
        put(os.path.join(at, 'node_modules', 'dep', 'index.js'), 'dep')
        put(os.path.join(at, 'node_modules', '.package-lock.json'), '{}')
        return at

    def repo(self, at, ignore='node_modules\n'):
        put(os.path.join(at, '.gitignore'), ignore)
        git(at, 'init', '-q', '-b', 'main')
        git(at, 'add', '.')
        git(at, 'commit', '-qm', 'one')
        return at

    # --- looking
    def sweep(self, **kw):
        with contextlib.suppress(OSError):
            os.remove(os.path.join(self.state, 'cleanup', 'last'))   # the hourly limit has its own test
        return {row[0]: row for row in cleanup.sweep(**kw)}

    def why(self, rows, path):
        self.assertIn(path, rows)
        return rows[path][2]

    def stays(self, folder, because):
        """A sweep leaves `folder` for that reason, and takes the control in another scratchpad."""
        control = os.path.join(self.app(99, 'control'), 'node_modules')
        rows = self.sweep()
        self.assertTrue(os.path.lexists(folder), folder)
        self.assertRegex(str(self.why(rows, folder)), because)
        self.assertFalse(os.path.exists(control), self.why(rows, control))

    def all_stay(self, because):
        folder = os.path.join(self.app(), 'node_modules')
        rows = self.sweep()
        self.assertTrue(os.path.exists(folder))
        self.assertRegex(str(self.why(rows, folder)), because)
        return folder

    def goes(self, folder):
        rows = self.sweep()
        self.assertFalse(os.path.lexists(folder), self.why(rows, folder))

    def log(self):
        with open(os.path.join(self.state, 'cleanup', 'log')) as f:
            return [json.loads(line) for line in f]


class RealPath(Case):
    def test_r1_cq_tick_removes_the_install_and_nothing_else(self):
        app = self.repo(self.app())
        before = tree(self.root, times=False)
        with contextlib.redirect_stdout(io.StringIO()):
            guard.load_cq().tick()
        gone = os.path.join(app, 'node_modules')
        self.assertFalse(os.path.exists(gone))
        after = tree(self.root, times=False)
        lost = {p for p in before if p not in after}
        self.assertEqual(lost, {p for p in before if p == gone or p.startswith(gone + '/')})
        trash = os.path.join(self.root, '.harness-trash')
        self.assertEqual(os.listdir(trash), [])
        changed = {p for p in after if p in before and before[p][2] != after[p][2]}
        self.assertEqual(changed, set())
        for path in after:
            if os.path.isfile(path) and not path.startswith(trash):
                self.assertEqual(before[path], after[path], path)


class R1(Case):
    def folder(self, name, inside=(), beside=(), where='p'):
        at = os.path.join(self.pad(), where)
        put(os.path.join(at, 'x.txt'))
        os.makedirs(os.path.join(at, name), exist_ok=True)
        for f in inside:
            put(os.path.join(at, name, f))
        for f in beside:
            put(os.path.join(at, f))
        return os.path.join(at, name)

    def test_r1_each_kind_goes_with_its_proof(self):
        folders = [self.folder('node_modules', ['.modules.yaml'], [f], f'n-{f}') for f in
                   ('package.json', 'package-lock.json', 'npm-shrinkwrap.json', 'yarn.lock', 'pnpm-lock.yaml', 'bun.lock',
                    'bun.lockb')]
        folders += [self.folder(n, ['pyvenv.cfg'], [f], where=f'v-{f}') for n, f in (
            ('.venv', 'requirements.txt'), ('.venv', 'requirements-dev.txt'), ('venv', 'pyproject.toml'), ('venv', 'uv.lock'),
            ('.venv', 'poetry.lock'), ('.venv', 'Pipfile'), ('.venv', 'setup.py'))]
        folders += [self.folder('.next', ['BUILD_ID'], ['package.json'], 'next'),
                    self.folder('target', ['CACHEDIR.TAG'], ['Cargo.toml'], 'rust')]
        rows = self.sweep()
        self.assertEqual({f: self.why(rows, f) for f in folders if os.path.exists(f)}, {})

    def test_r1_each_kind_stays_without_its_proof(self):
        folders = [self.folder('node_modules', where='a'), self.folder('.venv', ['pyvenv.cfg'], where='b'),
                   self.folder('venv', ['lib'], ['pyproject.toml'], 'c'), self.folder('.next', ['a'], where='d'),
                   self.folder('target', ['CACHEDIR.TAG'], where='e'), self.folder('target', ['a'], ['Cargo.toml'], 'f')]
        control = os.path.join(self.app(99), 'node_modules')
        rows = self.sweep()
        for f in folders:
            self.assertTrue(os.path.exists(f), f)
            self.assertRegex(str(self.why(rows, f)), 'no proof')
        self.assertFalse(os.path.exists(control))

    def test_r1_an_install_or_build_that_holds_an_ssh_or_claude_folder_stays(self):
        held = {}
        for i, (kind, record, beside, at) in enumerate((
                ('node_modules', '.modules.yaml', 'package.json', '.ssh'),
                ('node_modules', '.modules.yaml', 'package.json', 'dep/deep/.Claude'),
                ('.venv', 'pyvenv.cfg', 'setup.py', 'lib/.SSH'),
                ('.next', 'BUILD_ID', 'package.json', 'cache/.claude'),
                ('target', 'CACHEDIR.TAG', 'Cargo.toml', 'debug/deps/.ssh'))):
            folder = self.folder(kind, [record, f'{at}/key'], [beside], f'held{i}')
            held[folder] = os.path.join(folder, at, 'key')
        under = self.folder('node_modules', ['.modules.yaml'], ['package.json'], '.claude/worktrees/w')
        rows = self.sweep()
        for folder, key in held.items():
            self.assertTrue(os.path.exists(key), key)
            self.assertRegex(str(self.why(rows, folder)), r'a \.ssh or \.claude folder lies inside it')
        self.assertFalse(os.path.exists(under), self.why(rows, under))

    def test_r1_other_names_are_not_looked_at(self):
        kept = [self.folder(n, ['a'], ['package.json'], n) for n in ('dist', 'build', 'out')]
        kept += [self.folder(n, ['CACHEDIR.TAG'], where='c') for n in ('.pytest_cache', '.mypy_cache', '.ruff_cache')]
        kept.append(self.folder('__pycache__', ['a.pyc'], where='c'))
        self.goes(self.folder('node_modules', ['.modules.yaml'], ['package.json'], 'q'))
        self.assertTrue(all(os.path.exists(f) for f in kept))


class R2(Case):
    def install(self, at):
        put(os.path.join(at, 'package.json'))
        put(os.path.join(at, 'node_modules', '.package-lock.json'))
        return os.path.join(at, 'node_modules')

    def test_r2_both_layouts_go(self):
        other = os.path.join(self.root, '-Users-x-proj', SID, 'scratchpad')
        a, b = self.install(other), self.install(self.pad())
        self.sweep()
        self.assertEqual((os.path.exists(a), os.path.exists(b)), (False, False))

    def test_r2_outside_a_scratchpad_stays(self):
        outside = [self.install(os.path.join(self.root, *parts)) for parts in (
            ('s', '000000000002', 'tasks'), ('s', 'abc', 'scratchpad'), ('-p', 'not-a-session', 'scratchpad'),
            ('s', '000000000003'), ('-p', SID, 'tasks'), ('loose',))]
        control = self.install(self.pad(99))
        rows = self.sweep()
        self.assertFalse(os.path.exists(control))
        self.assertEqual([p for p in outside if not os.path.exists(p) or p in rows], [])

    def test_r2_a_scratchpad_through_a_folder_of_another_user_is_not_looked_at(self):
        pad = self.pad()
        control = os.path.join(self.root, 'p', SID, 'scratchpad')
        os.makedirs(control)
        real = os.lstat
        for level, at in (('project', os.path.join(self.root, 's')), ('session', os.path.dirname(pad)), ('scratchpad', pad)):
            def told(path, **more):
                found = list(real(path, **more))
                if path == at:
                    found[stat.ST_UID] += 1
                return os.stat_result(found)
            with self.subTest(level), mock.patch.object(cleanup.os, 'lstat', told):
                self.assertEqual([found for found, _ in cleanup.scratchpads()], [control])

    def sweep_control(self):
        control = self.install(self.pad(99))
        self.sweep()
        return not os.path.exists(control) or self.fail('the control stayed')

    def test_r2_symlink_as_the_install_stays(self):
        real = os.path.join(TMP, f'real-{os.getpid()}-{time.time_ns()}')
        put(os.path.join(real, 'keep.js'))
        at = os.path.join(self.pad(), 'p')
        put(os.path.join(at, 'package.json'))
        os.symlink(real, os.path.join(at, 'node_modules'))
        self.sweep_control()
        self.assertTrue(os.path.islink(os.path.join(at, 'node_modules')))
        self.assertTrue(os.path.exists(os.path.join(real, 'keep.js')))

    def test_r2_symlink_on_the_way_is_not_followed(self):
        real = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        inside = self.install(os.path.join(real, 'scratchpad'))
        deep = self.install(os.path.join(real, 'proj'))
        os.makedirs(os.path.join(self.root, 's'), exist_ok=True)
        os.symlink(real, os.path.join(self.root, 's', '000000000005'))
        os.symlink(os.path.join(real, 'proj'), os.path.join(self.pad(6), 'linked'))
        self.sweep_control()
        self.assertEqual((os.path.exists(inside), os.path.exists(deep)), (True, True))

    def test_r2_a_root_that_is_a_symlink_is_left(self):
        folder = self.install(self.pad())
        moved = self.root + '-real'
        os.rename(self.root, moved)
        os.symlink(moved, self.root)
        self.sweep()
        self.assertTrue(os.path.exists(folder))


class R3(Case):
    def test_r3_tracked_install_stays(self):
        app = self.repo(self.app(), ignore='')
        self.stays(os.path.join(app, 'node_modules'), 'tracks')

    def test_r3_tracked_by_an_outer_repo_stays(self):
        app = self.repo(self.app(), ignore='')
        git(app, 'status')
        os.makedirs(os.path.join(app, 'empty'))
        git(os.path.join(app, 'empty'), 'init', '-q')
        shutil.move(os.path.join(app, 'node_modules'), os.path.join(app, 'empty', 'node_modules'))
        put(os.path.join(app, 'empty', 'package.json'))
        git(app, 'init', '-q')
        git(app, 'update-index', '--add', '--cacheinfo', '100644,' + git(app, 'hash-object', '-w', 'index.js').strip()
            + ',empty/node_modules/dep/index.js')
        self.stays(os.path.join(app, 'empty', 'node_modules'), 'tracks')

    def test_r3_no_git_repo_goes(self):
        self.goes(os.path.join(self.app(), 'node_modules'))

    def test_r3_a_broken_pointer_to_git_stays(self):
        app = self.app()
        put(os.path.join(app, '.git'), 'gitdir: /nowhere/at/all\n')
        self.stays(os.path.join(app, 'node_modules'), 'git')

    def test_r3_nested_git_stays(self):
        app = self.app()
        git(os.path.join(app, 'node_modules', 'dep'), 'init', '-q')
        self.stays(os.path.join(app, 'node_modules'), 'git repo')

    def install(self, record='.package-lock.json', files=('dep/index.js',), name='app'):
        """An install whose tool finished an hour ago, as far as mtimes tell."""
        folder = os.path.join(self.app(name=name), 'node_modules')
        os.remove(os.path.join(folder, '.package-lock.json'))
        for file in (record, *files):
            then = time.time() - HOUR
            os.utime(put(os.path.join(folder, file)), (then, then))
        return folder

    def edit(self, path, after=70):
        """A change so many seconds after the install, seen in the mtime."""
        then = time.time() - HOUR + after
        os.utime(put(path, 'by hand'), (then, then))
        return path

    def test_r3_an_install_without_the_record_of_its_tool_stays(self):
        folder = os.path.join(self.app(), 'node_modules')
        os.remove(os.path.join(folder, '.package-lock.json'))
        self.stays(folder, 'no record')

    def test_r3_a_record_that_is_a_symlink_is_none(self):
        folder = os.path.join(self.app(), 'node_modules')
        os.rename(os.path.join(folder, '.package-lock.json'), os.path.join(folder, 'dep', 'lock'))
        os.symlink('dep/lock', os.path.join(folder, '.package-lock.json'))
        self.stays(folder, 'no record')

    RECORDS = ('.package-lock.json', '.modules.yaml', '.yarn-integrity', '.yarn-state.yml')

    def test_r3_an_edit_after_the_install_stays_for_each_tool(self):
        for n, record in enumerate(self.RECORDS):
            with self.subTest(record):
                folder = self.install(record, name=f'app{n}')
                self.edit(os.path.join(folder, 'dep', 'index.js'))
                self.stays(folder, 'after the install')

    def test_r3_an_install_without_an_edit_goes_for_each_tool(self):
        for n, record in enumerate(self.RECORDS):
            with self.subTest(record):
                folder = self.install(record, name=f'app{n}')
                self.edit(os.path.join(folder, 'dep', 'index.js'), after=50)
                self.goes(folder)

    def test_r3_tool_caches_are_no_edit(self):
        folder = self.install()
        self.edit(os.path.join(folder, '.cache', 'later'))
        self.goes(folder)

    def test_r3_an_edit_where_pnpm_keeps_the_packages_stays(self):
        folder = self.install('.modules.yaml')
        self.edit(os.path.join(folder, '.pnpm', 'dep@1.0.0', 'node_modules', 'dep', 'index.js'))
        self.stays(folder, 'after the install')

    def test_r3_an_edit_in_a_dot_folder_of_a_package_stays(self):
        folder = self.install()
        self.edit(os.path.join(folder, 'dep', '.config', 'mine.js'))
        self.stays(folder, 'after the install')

    def test_r3_a_copy_on_write_copy_goes(self):
        folder = self.install()
        with mock.patch.object(cleanup, 'SLACK', .5, create=True):
            time.sleep(1)
            copy = os.path.join(self.pad(), 'copy')
            put(os.path.join(copy, 'package.json'))
            subprocess.run(['cp', '-c', '-R', folder, copy], check=True)
            self.goes(os.path.join(copy, 'node_modules'))

    def test_r3_an_edit_that_kept_the_mtime_stays(self):
        folder = self.install()
        time.sleep(1)
        self.edit(os.path.join(folder, 'dep', 'index.js'), after=0)
        with mock.patch.object(cleanup, 'SLACK', .5, create=True):
            self.stays(folder, 'after the install')

    def test_r3_an_edit_with_the_very_mtime_of_the_record_stays(self):
        folder = self.install()
        time.sleep(1)
        then = os.lstat(os.path.join(folder, '.package-lock.json')).st_mtime_ns
        os.utime(put(os.path.join(folder, 'dep', 'index.js'), 'by hand'), ns=(then, then))   # only the ctime tells
        with mock.patch.object(cleanup, 'SLACK', .5, create=True):
            self.stays(folder, 'after the install')

    def test_r3_a_later_hard_link_is_no_edit(self):
        folder = self.install('.modules.yaml')   # another install that links the same file of the pnpm store moves its ctime
        time.sleep(1)
        os.link(os.path.join(folder, 'dep', 'index.js'), os.path.join(self.at, 'store'))
        with mock.patch.object(cleanup, 'SLACK', .5, create=True):
            self.goes(folder)

    def venv(self, python=sys.executable, name='.venv'):
        at = os.path.join(self.pad(), 'py' + str(len(os.listdir(self.pad()))))
        put(os.path.join(at, 'requirements.txt'))
        subprocess.run([python, '-m', 'venv', os.path.join(at, name)], check=True, capture_output=True)
        return os.path.join(at, name)

    def later(self, path):
        then = time.time() + 70
        os.utime(put(path, 'by hand'), (then, then))

    def test_r3_a_real_venv_goes_and_used_bytecode_is_no_edit(self):
        for python in (sys.executable, '/usr/bin/python3'):
            with self.subTest(python):
                folder = self.venv(python)
                self.later(os.path.join(folder, 'lib', '__pycache__', 'a.pyc'))
                self.goes(folder)

    def test_r3_an_edit_in_a_venv_stays(self):
        folder = self.venv()
        (site,) = glob.glob(os.path.join(folder, 'lib', 'python*', 'site-packages'))
        self.later(os.path.join(site, 'pip', '__init__.py'))
        self.stays(folder, 'after the install')

    def test_r3_an_edit_in_a_venv_with_nothing_installed_stays(self):
        at = os.path.join(self.pad(), 'p')
        put(os.path.join(at, 'requirements.txt'))
        put(os.path.join(at, '.venv', 'pyvenv.cfg'))
        self.later(os.path.join(at, '.venv', 'lib', 'mine.py'))
        self.stays(os.path.join(at, '.venv'), 'after the install')

    def test_r3_own_files_in_a_venv_stay(self):
        folder = self.venv(name='venv')
        put(os.path.join(folder, 'src', 'main.py'))
        self.stays(folder, 'not from its tool')

    def test_r3_a_bare_repo_inside_stays(self):
        folder = os.path.join(self.app(), 'node_modules')
        git(folder, 'init', '-q', '--bare', 'saved')
        self.stays(folder, r'git repo')

    def test_r3_an_immutable_file_inside_stays(self):
        folder = os.path.join(self.app(), 'node_modules')
        file = os.path.join(folder, 'dep', 'index.js')
        os.chflags(file, stat.UF_IMMUTABLE)
        self.addCleanup(lambda: os.path.exists(file) and os.chflags(file, 0))
        self.stays(folder, 'immutable')
        self.assertTrue(os.path.exists(file))

    def test_r3_names_lsof_cannot_print_stay(self):
        app = self.app(name='two\nlines')
        self.stays(os.path.join(app, 'node_modules'), 'characters')

    def test_r3_characters_that_count_as_printable(self):
        self.assertEqual([cleanup.printable(p) for p in ('/a b/c', '/a\nb', '/caf\u00e9', '/a\udcff', '/a\\b', '/a^b')],
                         [True, False, False, False, False, False])

    def test_r3_spaces_in_a_name_go(self):
        self.goes(os.path.join(self.app(name='my app  x'), 'node_modules'))

    def test_r3_another_volume_stays(self):
        folder = os.path.join(self.app(), 'node_modules')
        real = os.lstat

        def lstat(path, *args, **kw):
            found = real(path, *args, **kw)
            if str(path).endswith('/app/node_modules/dep'):
                return os.stat_result((*found[:2], found.st_dev + 1, *found[3:10]), {'st_flags': 0, 'st_blocks': 8})
            return found
        with mock.patch.object(cleanup.os, 'lstat', lstat):
            self.stays(folder, 'volume')

    def test_r3_an_unreadable_folder_keeps_the_scratchpad(self):
        app = self.app()
        shut = os.path.join(app, 'shut')
        os.makedirs(shut)
        os.chmod(shut, 0)
        self.addCleanup(os.chmod, shut, 0o700)
        self.stays(os.path.join(app, 'node_modules'), 'read')

    def test_r3_an_install_that_cannot_be_read_keeps_the_scratchpad(self):
        app = self.app()
        shut = os.path.join(app, 'node_modules', 'shut')
        os.makedirs(shut)
        os.chmod(shut, 0)
        self.addCleanup(os.chmod, shut, 0o700)
        other = os.path.join(self.app(name='other'), 'node_modules')
        self.stays(other, 'cannot read part of the scratchpad')

    def test_r3_git_env_of_the_caller_is_not_used(self):
        app = self.repo(self.app(), ignore='')
        with mock.patch.dict(os.environ, GIT_DIR='/nowhere', GIT_INDEX_FILE='/nowhere'):
            self.stays(os.path.join(app, 'node_modules'), '^git tracks files in it$')

    def test_r3_a_damaged_repo_stays(self):
        for name in ('HEAD', 'refs', 'objects'):
            with self.subTest(name):
                app = self.repo(self.app(name=f'no-{name}'), ignore='')
                os.rename(os.path.join(app, '.git', name), os.path.join(app, '.git', name + '.gone'))
                self.stays(os.path.join(app, 'node_modules'), 'git cannot tell')

    def test_r3_a_damaged_repo_in_a_good_one_stays(self):
        app = self.repo(self.app())
        put(os.path.join(app, 'web', 'package.json'))
        put(os.path.join(app, 'web', 'node_modules', '.package-lock.json'))
        os.makedirs(os.path.join(app, 'web', '.git'))   # git would pass it by and answer for the outer repo
        self.stays(os.path.join(app, 'web', 'node_modules'), 'git cannot tell')

    def test_r3_tracked_in_another_case_stays(self):
        for n, (disk, index) in enumerate((('node_modules', 'Node_Modules'), ('Web/node_modules', 'web/node_modules'),
                                           ('a*[b]:c/node_modules', 'A*[B]:c/node_modules'))):
            with self.subTest(disk):
                app = self.repo(self.app(name=f'case{n}'))
                put(os.path.join(app, os.path.dirname(disk), 'package.json'))
                put(os.path.join(app, disk, '.package-lock.json'))
                blob = git(app, 'hash-object', '-w', 'index.js').strip()
                git(app, 'update-index', '--add', '--cacheinfo', f'100644,{blob},{index}/dep/index.js')
                self.stays(os.path.join(app, disk), '^git tracks files in it$')

    def test_r3_a_name_is_no_pattern(self):
        app = self.repo(self.app())
        put(os.path.join(app, 'a*[b]', 'package.json'))
        put(os.path.join(app, 'a*[b]', 'node_modules', '.package-lock.json'))
        blob = git(app, 'hash-object', '-w', 'index.js').strip()
        git(app, 'update-index', '--add', '--cacheinfo', f'100644,{blob},axb/node_modules/dep/index.js')
        self.goes(os.path.join(app, 'a*[b]', 'node_modules'))


class R4(Case):
    def test_r4_changed_lately_stays(self):
        app = self.app()
        os.utime(os.path.join(app, 'index.js'), (time.time() + 6 * HOUR,) * 2)
        self.stays(os.path.join(app, 'node_modules'), 'changed')

    def test_r4_a_change_inside_an_install_counts(self):
        app = self.app()
        os.utime(os.path.join(app, 'node_modules', 'dep', 'index.js'), (time.time() + 6 * HOUR,) * 2)
        self.stays(os.path.join(app, 'node_modules'), 'changed')

    def test_r4_low_space_waits_one_hour(self):
        app = self.app()
        self.ahead = 2 * HOUR
        folder = os.path.join(app, 'node_modules')
        self.assertRegex(self.why(self.sweep(), folder), 'changed')
        self.space = 20e9
        self.goes(folder)

    def test_r4_what_the_sweep_removed_is_no_change(self):
        app = self.app()
        put(os.path.join(app, '.next', 'BUILD_ID'))
        then = os.path.getmtime(app)
        self.sweep()
        self.assertEqual((os.path.exists(os.path.join(app, 'node_modules')),
                          os.path.exists(os.path.join(app, '.next'))), (False, False))
        self.assertEqual(os.path.getmtime(app), then)

    def test_r4_process_with_its_folder_there_stays(self):
        app = self.app()
        os.makedirs(os.path.join(app, 'src'))
        put(self.lsof_file, f'p77\nfcwd\nn{app}/src\n')
        self.stays(os.path.join(app, 'node_modules'), 'process')

    def test_r4_real_lsof_sees_a_working_folder(self):
        app = self.app()
        run = subprocess.Popen(['/bin/sleep', '60'], cwd=app)
        self.addCleanup(run.wait)
        self.addCleanup(run.kill)
        with mock.patch.object(cleanup, 'LSOF', '/usr/sbin/lsof'):
            self.stays(os.path.join(app, 'node_modules'), 'process')

    def test_r4_the_git_repo_is_the_project(self):
        app = self.repo(self.app())
        put(os.path.join(app, 'web', 'package.json'))
        put(os.path.join(app, 'web', 'node_modules', '.package-lock.json'))
        os.makedirs(os.path.join(app, 'docs'))
        put(self.lsof_file, f'p77\nn{app}/docs\n')
        self.stays(os.path.join(app, 'web', 'node_modules'), 'process')

    def test_r4_process_that_names_the_project_stays(self):
        app = self.app(name='my app')
        self.ps(88, f'node {app}/server.js')
        self.stays(os.path.join(app, 'node_modules'), 'process')

    def test_r4_process_naming_it_through_tmp_stays(self):
        app = self.app()
        self.assertTrue(app.startswith('/private/'))
        self.ps(88, f'node {app[len("/private"):]}/server.js')
        self.stays(os.path.join(app, 'node_modules'), 'process')

    def test_r4_a_longer_name_is_another_project(self):
        app = self.app()
        self.ps(88, f'node {app}-two/server.js')
        self.goes(os.path.join(app, 'node_modules'))

    def test_r4_lsof_failing_leaves_everything(self):
        put(self.lsof_file, '')
        self.all_stay('lsof')

    def test_r4_no_process_list_leaves_everything(self):
        put(self.ps_file, '')
        self.all_stay('process list')

    def test_r4_a_job_of_cq_there_stays(self):
        app = self.app()
        self.job(app)
        self.stays(os.path.join(app, 'node_modules'), 'job')

    def test_r4_a_job_in_the_scratchpad_stays(self):
        app = self.app()
        self.job(self.pad(), 'running')
        self.stays(os.path.join(app, 'node_modules'), 'job')

    def test_r4_a_finished_job_holds_nothing(self):
        app = self.app()
        self.job(app, 'done')
        self.goes(os.path.join(app, 'node_modules'))

    def test_r4_a_job_that_cannot_be_read_leaves_everything(self):
        put(os.path.join(self.q, 'j', 'job.json'), '{')
        self.all_stay('job')

    def test_r4_busy_chat_of_the_path_stays(self):
        at = os.path.join(self.root, '-p', SID, 'scratchpad')
        put(os.path.join(at, 'package.json'))
        put(os.path.join(at, 'node_modules', '.package-lock.json'))
        self.chat()
        self.stays(os.path.join(at, 'node_modules'), 'chat')

    def test_r4_busy_chat_whose_transcript_names_it_stays(self):
        app = self.app()
        self.chat(names=self.pad())
        self.stays(os.path.join(app, 'node_modules'), 'chat')

    def test_r4_waiting_chat_stays(self):
        app = self.app()
        self.chat(names=self.pad(), status='waiting')
        self.stays(os.path.join(app, 'node_modules'), 'chat')

    def test_r4_idle_chat_holds_nothing(self):
        app = self.app()
        self.chat(names=self.pad(), status='idle')
        self.goes(os.path.join(app, 'node_modules'))

    def test_r4_busy_chat_elsewhere_holds_nothing(self):
        app = self.app()
        self.chat(names='/somewhere/else')
        self.goes(os.path.join(app, 'node_modules'))

    def test_r4_unreadable_chat_state_leaves_everything(self):
        self.ps(900001, 'claude')
        put(os.path.join(self.cfg, 'sessions', '900001.json'), '{')
        self.all_stay('chat')

    def test_r4_busy_chat_without_a_transcript_leaves_everything(self):
        self.chat()
        shutil.rmtree(os.path.join(self.cfg, 'projects'))
        self.all_stay('chat')

    # --- the process list: command and environment

    def real_ps(self):
        """The process list of this Mac in place of the fake one. The chats are left out: this Mac runs real ones."""
        env = dict(os.environ)
        del env['CLAUDE_AWAKE_PS']
        env.pop('CLAUDE_GUARD_PS', None)
        for patch in (mock.patch.dict(os.environ, env, clear=True),
                      mock.patch.object(cleanup, 'chats', lambda table, seen, deadline=None: (set(), None))):
            patch.start()
            self.addCleanup(patch.stop)

    def sleeper(self, python=sys.executable, **env):
        run = subprocess.Popen([python, '-c', 'import time; print(1, flush=True); time.sleep(60)'], cwd='/',
                               env=dict(os.environ, **env), stdout=subprocess.PIPE)
        self.addCleanup(run.wait)
        self.addCleanup(run.kill)
        self.addCleanup(run.stdout.close)
        run.stdout.readline()

    def test_r4_a_project_named_only_in_a_process_environment_stays(self):
        app = self.app()
        self.real_ps()
        self.sleeper(HARNESS_TEST_NOTE=f'one\ntwo {app}/x')   # after a newline too
        self.stays(os.path.join(app, 'node_modules'), 'process')

    def test_r4_a_running_python_of_a_venv_keeps_it(self):
        app = self.app()
        put(os.path.join(app, 'requirements.txt'))
        venv = os.path.join(app, '.venv')
        subprocess.run([sys.executable, '-m', 'venv', '--without-pip', venv], check=True)
        self.real_ps()
        self.sleeper(os.path.join(venv, 'bin', 'python'))
        self.stays(venv, 'process')

    def test_r4_a_command_naming_it_in_another_case_stays(self):
        app = self.app()
        self.ps(88, f'node {app.upper()}/server.js')
        self.stays(os.path.join(app, 'node_modules'), 'process')

    # --- working folders

    def test_r4_a_working_folder_above_the_project_in_its_scratchpad_stays(self):
        app = self.app()
        put(self.lsof_file, f'p77\nfcwd\nn{self.pad()}\n')
        self.stays(os.path.join(app, 'node_modules'), 'process')

    def test_r4_a_working_folder_between_scratchpad_and_project_stays(self):
        app = self.app(name='one/app')
        put(self.lsof_file, f'p77\nfcwd\nn{self.pad()}/one\n')
        self.stays(os.path.join(app, 'node_modules'), 'process')

    def test_r4_a_working_folder_in_another_case_stays(self):
        app = self.app()
        put(self.lsof_file, f'p77\nfcwd\nn{app.upper()}\n')
        self.stays(os.path.join(app, 'node_modules'), 'process')

    def test_r4_a_working_folder_beside_the_project_in_its_scratchpad_stays(self):
        app = self.app()
        put(self.lsof_file, f'p77\nfcwd\nn{self.pad()}/other\n')   # from there `../app/x.js` reaches it
        self.stays(os.path.join(app, 'node_modules'), 'process')

    def test_r4_a_working_folder_above_the_scratchpad_holds_nothing(self):
        app = self.app()
        put(self.lsof_file, f'p77\nfcwd\nn{os.path.dirname(self.pad())}\np79\nf3\nn{self.pad()}\n')
        self.goes(os.path.join(app, 'node_modules'))

    # --- jobs

    def test_r4_a_job_elsewhere_whose_text_names_the_scratchpad_stays(self):
        app = self.app()
        self.job(self.at)
        file = os.path.join(self.q, 'j', 'job.json')
        with open(file) as f:
            told = json.load(f)
        put(file, {**told, 'command': ['sh', '/x/000000000001/scratchpad/run.sh']})
        self.stays(os.path.join(app, 'node_modules'), 'job')

    def test_r4_a_job_whose_text_names_another_id_holds_nothing(self):
        app = self.app()
        self.job(self.at + '/0000000000012/x-000000000001')
        self.goes(os.path.join(app, 'node_modules'))

    def test_r4_a_job_folder_in_another_case_stays(self):
        at = os.path.join(self.root, '-p', SID, 'scratchpad')
        put(os.path.join(at, 'package.json'))
        put(os.path.join(at, 'node_modules', '.package-lock.json'))
        self.job(self.root.upper() + f'/-P/{SID}/SCRATCHPAD')
        with open(os.path.join(self.q, 'j', 'job.json')) as f:
            self.assertIn('SCRATCHPAD', f.read())
        self.assertRegex(self.why(self.sweep(), os.path.join(at, 'node_modules')), 'job')

    # --- links into an install

    def linked(self, link, target):
        a, b = self.app(name='a'), self.app(name='b')
        os.makedirs(os.path.dirname(os.path.join(b, link)), exist_ok=True)
        if os.path.lexists(os.path.join(b, link)):
            shutil.rmtree(os.path.join(b, link))
        os.symlink(target, os.path.join(b, link))
        return os.path.join(a, 'node_modules')

    def test_r4_an_install_that_another_project_links_to_stays(self):
        self.stays(self.linked('node_modules', '../a/node_modules'), 'link')

    def test_r4_a_package_another_project_links_to_keeps_the_install(self):
        self.stays(self.linked('node_modules/x', '../../a/node_modules/dep'), 'link')

    def test_r4_a_link_from_outside_every_install_keeps_it(self):
        self.stays(self.linked('dep', '../a/NODE_MODULES/dep'), 'link')

    def test_r4_an_install_of_a_project_that_another_one_links_to_stays(self):
        self.linked('node_modules/a', '../../a')   # npm does this for `file:../a`
        folder = os.path.join(self.pad(), 'a', 'node_modules')
        os.remove(os.path.join(self.pad(), 'b', 'node_modules', '.package-lock.json'))   # b stays, and so does its link
        own = self.app(2, 'own')
        os.symlink('..', os.path.join(own, 'node_modules', 'own'))   # a link within its project holds nothing
        rows = cleanup.look([(self.pad(), os.lstat(self.pad()).st_dev)], False, time.monotonic() + 60,
                            after=(self.pad(), folder[:-len('a/node_modules')] + '0'))[0]   # resumed: a is left to do
        self.assertEqual([(row[0], row[3]) for row in rows if row[0] == folder], [(folder, False)])
        self.stays(folder, 'link')
        self.assertFalse(os.path.exists(os.path.join(own, 'node_modules')))

    def test_r4_a_link_through_tmp_keeps_it(self):
        self.root = os.path.realpath(tempfile.mkdtemp(dir='/private/tmp'))   # a fake root of its own under /tmp
        self.addCleanup(shutil.rmtree, self.root)
        patch = mock.patch.object(cleanup, 'ROOT', self.root)
        patch.start()
        self.addCleanup(patch.stop)
        target = os.path.join(self.pad(), 'a', 'node_modules')[len('/private'):]
        self.stays(self.linked('dep', target), 'link')

    def test_r4_links_within_one_project_hold_nothing(self):
        app = self.repo(self.app())
        put(os.path.join(app, 'web', 'package.json'))
        put(os.path.join(app, 'web', 'node_modules', '.package-lock.json'))
        os.symlink('../../node_modules/dep', os.path.join(app, 'web', 'node_modules', 'dep'))
        os.symlink('dep', os.path.join(app, 'node_modules', 'again'))
        os.symlink('node_modules/dep', os.path.join(app, 'short'))
        self.goes(os.path.join(app, 'node_modules'))

    def test_r14_list_budget_a_project_is_looked_up_once_per_path(self):
        apps = [self.app(name=name) for name in 'abc']
        for app in apps:
            for i in range(20):
                os.symlink('index.js', os.path.join(app, f'outside{i}'))
                os.symlink('dep', os.path.join(app, 'node_modules', f'within{i}'))
        os.symlink('../a/node_modules/dep', os.path.join(apps[1], 'across'))
        with mock.patch.object(cleanup, 'project', wraps=cleanup.project) as looked:
            found = cleanup.walk(self.pad(), os.lstat(self.pad()).st_dev)[0]
        asked = [call.args[0] for call in looked.call_args_list]
        self.assertEqual(len(asked), len(set(asked)))
        self.assertEqual({f.path: f.why for f in found if f.why},
                         {os.path.join(apps[0], 'node_modules'): 'another project reaches it through a link'})

    # --- lsof

    def lsof(self, script):
        put(cleanup.LSOF, '#!/bin/sh\n' + script + '\n')

    def test_r4_an_lsof_answer_without_this_process_leaves_everything(self):
        self.lsof('printf "p1\\nn/\\n"; exit 1')
        self.all_stay('lsof')

    def test_r4_an_lsof_that_fails_after_an_answer_leaves_everything(self):
        self.lsof('echo p$PPID; exit 2')
        self.all_stay('lsof')

    def test_r4_an_lsof_line_of_another_shape_leaves_everything(self):
        self.lsof('echo p$PPID; echo "lsof: status error on /x"; exit 1')
        self.all_stay('lsof')

    def test_r4_an_lsof_that_hangs_leaves_everything(self):
        self.lsof('echo p$PPID; exec sleep 5')
        with mock.patch.object(cleanup, 'WAIT', .5):
            self.all_stay('lsof')

    def test_r4_the_first_failure_of_lsof_ends_the_sweep(self):
        count = os.path.join(self.at, 'count')
        self.lsof(f'echo x >> "{count}"; exit 2')
        folders = [os.path.join(self.app(n), 'node_modules') for n in (1, 2)]
        rows = self.sweep()
        self.assertEqual((list(rows), os.path.getsize(count)), ([folders[0]], 2))

    # --- chats that cannot be matched

    def unmatched(self, started=None, **told):
        """A busy chat with no transcript, started now or at `started`."""
        time.sleep(.05)
        self.ps(900001, 'claude')
        put(os.path.join(self.cfg, 'sessions', '900001.json'), {k: v for k, v in {
            'pid': 900001, 'sessionId': SID, 'startedAt': (started or time.time()) * 1000, 'status': 'busy', **told}.items()
            if v is not None})
        time.sleep(.05)

    def test_r4_an_unmatched_chat_keeps_only_what_changed_since_it_started(self):
        old = os.path.join(self.app(1), 'node_modules')
        self.unmatched()
        new = os.path.join(self.app(2), 'node_modules')
        rows = self.sweep()
        self.assertFalse(os.path.exists(old), self.why(rows, old))
        self.assertTrue(os.path.exists(new))
        self.assertRegex(self.why(rows, new), 'not idle')

    def test_r4_a_record_without_a_pid_keeps_what_changed_since(self):
        self.unmatched(started=time.time() - 599, pid=None)
        put(os.path.join(self.cfg, 'projects', 'p', f'{SID}.jsonl'), '{}')
        self.all_stay('not idle')

    def test_r4_a_claude_process_without_a_record_keeps_what_changed_since(self):
        self.ps(900002, '/usr/local/bin/claude -p hello', age='00:00')
        time.sleep(.05)
        folder = os.path.join(self.app(), 'node_modules')
        os.utime(os.path.join(os.path.dirname(folder), 'index.js'), (time.time() + 60,) * 2)
        self.ahead += 60
        self.assertRegex(self.why(self.sweep(), folder), 'not idle')

    def test_r4_a_claude_process_without_a_record_holds_nothing_older(self):
        folder = os.path.join(self.app(), 'node_modules')
        time.sleep(1.1)   # ps counts whole seconds
        self.ps(900002, 'claude -p hello', age='00:00')
        self.goes(folder)

    def test_r14_list_budget_a_transcript_not_read_to_the_end_is_not_cached(self):
        file, seen = os.path.join(self.at, 't.jsonl'), {}
        put(file, '/1/scratchpad\n')
        with self.assertRaises(cleanup.Late):
            cleanup.named(file, seen, time.monotonic() - 1)
        self.assertEqual(seen, {})
        self.assertEqual(cleanup.named(file, seen), {'1'})
        self.assertEqual(cleanup.named(file, seen, time.monotonic() - 1), {'1'})   # read in full before: nothing is left out

    def test_r14_list_budget_an_unread_transcript_is_never_taken_for_no_use(self):
        self.unmatched()
        put(os.path.join(self.cfg, 'projects', 'p', f'{SID}.jsonl'), '{}')
        uses = cleanup.Uses()
        uses.refresh()
        uses.deadline = time.monotonic() - 1
        self.assertFalse(issubclass(cleanup.Late, OSError))   # chats() takes an OSError for an answer
        with self.assertRaises(cleanup.Late):
            uses.chatting(self.pad())
        self.assertIsNone(cleanup.Uses().deadline)   # a sweep has none

    def test_r4_a_record_whose_pid_is_used_again_holds_nothing(self):
        self.ps(900001, 'vim')
        put(os.path.join(self.cfg, 'sessions', '900001.json'),
            {'pid': 900001, 'sessionId': SID, 'startedAt': (time.time() - 3 * HOUR) * 1000, 'status': 'busy'})
        self.goes(os.path.join(self.app(), 'node_modules'))

    def test_r4_an_unchanged_transcript_is_not_opened_again_and_a_grown_one_is(self):
        file, seen = os.path.join(self.at, 't.jsonl'), {}
        put(file, '/1/scratchpad\n')
        self.assertEqual(cleanup.named(file, seen), {'1'})
        with mock.patch('builtins.open', side_effect=AssertionError('opened again')):
            self.assertEqual(cleanup.named(file, seen), {'1'})
        with open(file, 'a') as f:
            f.write('/2/scratchpad\n')
        self.assertEqual(cleanup.named(file, seen), {'1', '2'})

    def test_r4_a_transcript_naming_it_with_other_slashes_stays(self):
        app = self.app()
        for form in (self.pad().replace('/', '\\/'), self.pad().replace('/', '//'), self.pad().upper()):
            with self.subTest(form):
                self.chat()
                put(os.path.join(self.cfg, 'projects', 'p', f'{SID}.jsonl'), f'work in {form} now\n')
                self.assertRegex(self.why(self.sweep(), os.path.join(app, 'node_modules')), 'not idle')

    def test_r4_the_fast_search_names_all_the_forward_pattern_named(self):
        sid = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
        forward = re.compile(rb'(?:\\?/)+(\d+|' + sid.encode() + rb')(?:\\?/)+scratchpad', re.I)   # the search until now

        def before(buffer):
            return {m.decode().lower() for m in forward.findall(buffer)}
        uuid = b'ABCDEF12-3456-7890-abcd-555555555555'   # ends in digits, which alone would be a number
        tricky = [b'/1/scratchpad', b'\\/2\\/Scratchpad', b'//3///SCRATCHPAD', b'/4/\\//scratchpad', b'/' + uuid + b'/scratchpad',
                  b'/' + uuid.upper() + b'\\/scratchpad', b'x' + uuid + b'/scratchpad', b'/x' + uuid + b'/scratchpad',
                  b'/5/scratchpad/6/scratchpad/scratchpad', b'/7/8/scratchpad', b'a9/scratchpad', b'/a9/scratchpad',
                  b'9/scratchpad', b'/scratchpad/10', b'/11 /scratchpad', b'\\11\\scratchpad', b'/12\\\\/scratchpad',
                  b'/13/\\\\scratchpad', b'\xc3\xa9/14/scratchpad\xff', b'/15/s\xc4\xb1ratchpad', b'/16/scratchpads']
        self.assertEqual(cleanup.names(b'/' + uuid + b'/scratchpad'), {uuid.decode().lower()})
        bits = [b'/', b'\\', b'/', b'scratchpad', b'ScratchPad', b'scratch', b'1', b'23', b'a', b'F', b'-', b' ', uuid,
                uuid[:13], b'\n']
        random.seed(1)
        for buffer in tricky + [b''.join(random.choices(bits, k=random.randrange(1, 14))) for _ in range(20000)]:
            self.assertEqual(cleanup.names(buffer), before(buffer), buffer)
        text = b'/' + uuid + b'\\/scratchpad and //17/scratchpad'
        for cut in range(len(text)):   # as named() joins the tail of one block and the next
            for half in (text[:cut], text[cut:]):
                self.assertEqual(cleanup.names(half), before(half), half)

    def never_asked(self, **other):
        """A terminal chat at a dialog with no prompt and no transcript yet, as Claude Code 2.1.354 to 2.1.358 records it."""
        self.ps(900001, 'claude')
        told = {'pid': 900001, 'sessionId': SID, 'startedAt': (time.time() - 599) * 1000, 'version': '2.1.355',
                'kind': 'interactive', 'entrypoint': 'cli', 'status': 'waiting', 'waitingFor': 'dialog open', **other}
        put(os.path.join(self.cfg, 'sessions', '900001.json'), {k: v for k, v in told.items() if v is not None})

    def test_r4_a_chat_never_asked_anything_holds_nothing(self):
        app = self.app()
        self.never_asked()
        self.goes(os.path.join(app, 'node_modules'))

    def test_r4_a_chat_never_asked_has_an_empty_temp_folder(self):
        app = self.app()
        os.makedirs(os.path.join(self.root, '-p', SID, 'started'))
        self.never_asked()
        self.goes(os.path.join(app, 'node_modules'))

    def test_r4_without_a_transcript_each_sign_of_use_leaves_everything(self):
        for other in ({'entrypoint': 'sdk-cli'}, {'entrypoint': 'claude-vscode'}, {'entrypoint': None}, {'kind': 'bg'},
                      {'promptedAt': time.time() * 1000}, {'status': 'busy'}, {'status': 'shell'}, {'status': None},
                      {'waitingFor': 'permission prompt'}, {'waitingFor': None}):
            with self.subTest(other):
                self.never_asked(**other)
                self.all_stay('not idle')

    def test_r4_a_cleared_chat_without_a_transcript_leaves_everything(self):
        self.never_asked(sessionSince=time.time() * 1000)   # what /clear leaves: a new id, no prompt, and old jobs may go on
        self.all_stay('not idle')

    def test_r4_a_version_that_may_not_record_prompts_leaves_everything(self):
        for version in ('2.1.220', '2.1.353', '2.1', 'x', 3, None):
            with self.subTest(version):
                self.never_asked(version=version)
                self.all_stay('not idle')

    def test_r4_an_unasked_chat_that_ran_a_tool_leaves_everything(self):
        os.makedirs(os.path.join(self.root, '-p', SID, 'tasks'))   # a message of another chat starts work without a prompt
        self.never_asked()
        self.all_stay('not idle')

    def test_r4_an_unasked_chat_with_a_running_subagent_leaves_everything(self):
        put(route.SpawnLog(SID).path, {'spawns': [{'t': time.time(), 'child': 'a1', 'parent': 'main'}]})
        self.never_asked()
        self.all_stay('not idle')

    def test_r4_an_idle_chat_with_a_running_subagent_keeps_its_scratchpad(self):
        folder = os.path.join(self.app(), 'node_modules')
        self.chat(status='idle', names=self.pad())
        put(route.SpawnLog(SID).path, {'spawns': [{'t': time.time(), 'child': 'a1', 'parent': 'main'}]})
        self.stays(folder, 'not idle')

    def test_r4_no_list_of_chats_leaves_everything(self):
        shutil.rmtree(os.path.join(self.cfg, 'sessions'))
        self.all_stay('chat')


class R5(Case):
    def hook(self, name, do):
        """Run `do` once, when the sweep calls cleanup.<name>."""
        real, done = getattr(cleanup, name), []

        def wrapped(*args):
            if not done:
                done.append(do())
            return real(*args)
        patch = mock.patch.object(cleanup, name, wrapped)
        patch.start()
        self.addCleanup(patch.stop)
        return done

    def test_r5_a_folder_on_the_way_of_another_user_or_volume_stays(self):
        app = self.app()
        folder = os.path.join(app, 'node_modules')
        ino, real = os.lstat(app).st_ino, os.fstat
        for field, place in (('owner', stat.ST_UID), ('volume', stat.ST_DEV)):
            def told(fd):
                found = list(real(fd))
                if found[stat.ST_INO] == ino:
                    found[place] += 1
                return os.stat_result(found)
            with self.subTest(field), mock.patch.object(cleanup.os, 'fstat', told):
                rows = self.sweep()
                self.assertTrue(os.path.isdir(folder), self.why(rows, folder))
                self.assertIn('without a symlink', self.why(rows, folder))

    def test_r5_a_folder_on_the_way_that_became_a_symlink_is_not_followed(self):
        app = self.app()
        away = os.path.join(self.at, 'away')

        def swap():
            os.rename(app, away)
            os.symlink(away, app)
            old = time.time() - HOUR
            os.utime(app, (old, old), follow_symlinks=False)
        done = R5.hook(self, 'chain', swap)
        rows = self.sweep()
        self.assertTrue(done)
        folder = os.path.join(app, 'node_modules')
        self.assertTrue(os.path.isdir(os.path.join(away, 'node_modules')), self.why(rows, folder))
        self.assertIn('without a symlink', self.why(rows, folder))

    def test_r5_swap_to_a_symlink_between_check_and_move(self):
        app = self.app()
        folder = os.path.join(app, 'node_modules')
        precious = put(os.path.join(tempfile.mkdtemp(dir=TMP), 'precious'))

        def swap():
            os.rename(folder, folder + '.old')
            os.symlink(os.path.dirname(precious), folder)
        done = self.hook('record', swap)
        rows = self.sweep()
        self.assertTrue(done)
        self.assertTrue(os.path.islink(folder))
        self.assertTrue(os.path.exists(precious))
        self.assertRegex(self.why(rows, folder), 'something else')

    def test_r5_swap_to_another_folder_is_moved_back(self):
        folder = os.path.join(self.app(), 'node_modules')

        def swap():
            os.rename(folder, folder + '.old')
            put(os.path.join(folder, 'precious'))
        done = self.hook('record', swap)
        self.sweep()
        self.assertTrue(done)
        self.assertTrue(os.path.exists(os.path.join(folder, 'precious')))

    def test_r5_chat_resumed_between_check_and_delete(self):
        app = self.app()
        self.chat(names=self.pad(), status='idle')
        done = self.hook('chain', lambda: self.chat(names=self.pad(), status='busy'))
        rows = self.sweep()
        self.assertTrue(done)
        self.assertRegex(str(self.why(rows, os.path.join(app, 'node_modules'))), 'chat')
        self.assertTrue(os.path.exists(os.path.join(app, 'node_modules')))

    def test_r5_trash_left_by_a_killed_sweep_is_removed(self):
        trash = os.path.join(self.root, '.harness-trash')
        os.makedirs(trash, 0o700)
        os.makedirs(os.path.join(trash, 'new'))
        s = os.lstat(os.path.join(trash, 'new'))
        left = os.path.join(trash, f'{s.st_dev}-{s.st_ino}-1')
        os.rename(os.path.join(trash, 'new'), left)
        put(os.path.join(left, 'a', 'b'))
        os.chmod(os.path.join(left, 'a'), 0o500)
        other = put(os.path.join(trash, 'not-what-was-checked', 'precious'))
        self.sweep()
        self.assertFalse(os.path.exists(left))
        self.assertTrue(os.path.exists(other))

    def test_r5_read_only_folders_in_an_install_go(self):
        app = self.app()
        shut = os.path.join(app, 'node_modules', 'dep')
        os.chmod(shut, 0o500)
        self.addCleanup(lambda: os.path.exists(shut) and os.chmod(shut, 0o700))
        self.goes(os.path.join(app, 'node_modules'))
        self.assertEqual(os.listdir(os.path.join(self.root, '.harness-trash')), [])

    def test_r5_a_trash_folder_that_is_wrong_stops_every_delete(self):
        elsewhere = tempfile.mkdtemp(dir=TMP)
        os.symlink(elsewhere, os.path.join(self.root, '.harness-trash'))
        folder = os.path.join(self.app(), 'node_modules')
        self.assertRegex(str(self.why(self.sweep(), folder)), 'trash')
        self.assertTrue(os.path.exists(folder))
        os.remove(os.path.join(self.root, '.harness-trash'))
        os.makedirs(os.path.join(self.root, '.harness-trash'))
        os.chmod(os.path.join(self.root, '.harness-trash'), 0o755)
        self.assertRegex(str(self.why(self.sweep(), folder)), 'trash')
        self.assertTrue(os.path.exists(folder))

    def test_r5_without_a_safe_rmtree_nothing_is_deleted(self):
        folder = os.path.join(self.app(), 'node_modules')
        with mock.patch.object(cleanup.shutil.rmtree, 'avoids_symlink_attacks', False):
            self.assertRegex(str(self.why(self.sweep(), folder)), 'trash')
        self.assertTrue(os.path.exists(folder))

    def between(self, name, do, because):
        """`do` runs when the sweep calls cleanup.<name>, and the install is then kept for that reason."""
        app = self.app()
        folder = os.path.join(app, 'node_modules')
        done = self.hook(name, lambda: do(app))
        rows = self.sweep()
        self.assertTrue(done)
        self.assertTrue(os.path.exists(os.path.join(folder, 'dep', 'index.js')), self.why(rows, folder))
        self.assertRegex(str(self.why(rows, folder)), because)
        return folder

    def trashed(self):
        return os.listdir(os.path.join(self.root, '.harness-trash'))

    def test_r5_a_project_file_changed_during_the_check_keeps_it(self):
        self.between('chain', lambda app: put(os.path.join(app, 'index.js'), 'new code'), 'project changed while')

    def test_r5_a_project_that_cannot_be_read_after_the_check_keeps_it(self):
        def shut(app):
            os.mkdir(os.path.join(app, 'shut'), 0o700)
            then = os.lstat(os.path.join(app, 'index.js')).st_mtime
            os.utime(os.path.join(app, 'shut'), (then, then))
            os.utime(app, (then, then))
            os.chmod(os.path.join(app, 'shut'), 0)
            self.addCleanup(os.chmod, os.path.join(app, 'shut'), 0o700)
        self.between('chain', shut, 'project cannot be read')

    def test_r5_a_process_that_starts_before_the_move_gets_it_put_back(self):
        self.between('record', lambda app: self.ps(88, f'node {app}/server.js'), 'process.*put back')
        self.assertEqual(self.trashed(), [])

    def test_r5_a_file_open_in_the_moved_folder_gets_it_put_back(self):
        def opened(app):
            s = os.lstat(os.path.join(app, 'node_modules'))
            moved = os.path.join(self.root, '.harness-trash', f'held-{s.st_dev}-{s.st_ino}-1')
            put(self.lsof_file, f'p77\nf3\nn{moved}/dep/index.js\n')
        with mock.patch.object(cleanup.time, 'time_ns', lambda: 1):
            self.between('record', opened, 'process.*put back')

    def test_r5_lsof_failing_after_the_move_gets_it_put_back(self):
        self.between('record', lambda app: put(self.lsof_file, ''), 'lsof.*put back')

    def test_r5_ps_failing_after_the_move_gets_it_put_back(self):
        self.between('record', lambda app: put(self.ps_file, ''), 'process list.*put back')

    def test_r5_with_the_old_place_taken_it_stays_in_the_trash_for_good(self):
        app = self.app()
        folder = os.path.join(app, 'node_modules')
        self.hook('record', lambda: self.ps(88, f'node {app}/server.js'))
        real = cleanup.Uses.running

        def running(uses, pad, around, *moved):
            if moved:
                put(os.path.join(folder, 'new'))
            return real(uses, pad, around, *moved)
        with mock.patch.object(cleanup.Uses, 'running', running):
            rows = self.sweep()
        (held,) = self.trashed()
        kept = os.path.join(self.root, '.harness-trash', held)
        self.assertTrue(held.startswith('held-'), held)
        self.assertIn(kept, self.why(rows, folder))
        self.assertEqual(os.listdir(folder), ['new'])
        self.sweep()
        self.assertTrue(os.path.exists(os.path.join(kept, 'dep', 'index.js')))

    def direct(self, folder, pad):
        os.makedirs(os.path.join(self.state, 'cleanup'), exist_ok=True)
        return cleanup.delete(cleanup.inside(folder, os.lstat(pad).st_dev), pad, 6 * HOUR, cleanup.Uses())

    def test_r5_a_delete_that_leaves_files_is_not_reported_as_done(self):
        folder, locked = os.path.join(self.app(), 'node_modules'), []
        real = cleanup.remove

        def remove(path):
            file = os.path.join(path, 'dep', 'index.js')
            os.chflags(file, stat.UF_IMMUTABLE)
            locked.append(path)
            try:
                real(path)
            finally:
                os.chflags(file, 0)
        with mock.patch.object(cleanup, 'remove', remove):
            why = str(self.direct(folder, self.pad()))
        (moved,) = locked
        self.assertTrue(os.path.exists(moved))
        self.assertIn('partly deleted', why)
        self.assertIn(moved, why)
        self.assertIn(why, self.log()[-1]['reason'])

    def test_r5_a_delete_without_a_readable_scratchpad_keeps_it(self):
        folder = os.path.join(self.app(), 'node_modules')
        shut = os.path.join(self.pad(), 'shut')
        os.mkdir(shut, 0)
        self.addCleanup(os.chmod, shut, 0o700)
        self.assertRegex(str(self.direct(folder, self.pad())), 'cannot read part of the scratchpad')
        self.assertTrue(os.path.exists(folder))

    def test_r8_a_full_disk_does_not_end_the_sweep(self):
        folder = os.path.join(self.app(), 'node_modules')
        os.makedirs(os.path.join(self.state, 'cleanup', 'last'))   # so that it cannot be written
        real = open

        class Full:
            def __init__(self, f):
                self.f = f

            def __getattr__(self, name):
                return getattr(self.f, name)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self.f.close()

            def write(self, text):
                raise OSError(28, 'No space left on device')

        def full(path, *args, **kw):
            f = real(path, *args, **kw)
            return Full(f) if str(path).endswith(os.path.join('cleanup', 'lock')) else f
        with mock.patch.object(cleanup, 'open', full, create=True):
            rows = {row[0]: row for row in cleanup.sweep()}
        self.assertFalse(os.path.exists(folder), self.why(rows, folder))


class NoCopies(Case):
    def test_r13_the_sweep_removes_no_repo_copy_and_still_removes_installs(self):
        app = self.repo(self.app(2))
        put(os.path.join(self.at, 'origin', 'app.py'), 'code')
        origin = self.repo(os.path.join(self.at, 'origin'))
        project = os.path.join(self.at, 'proj')
        git(self.at, 'clone', '-q', origin, project)
        put(os.path.join(self.state, 'projects'), json.dumps(os.path.join(project, '.git')) + '\n')
        copies = [os.path.join(self.pad(), 'copy'), os.path.join(project, 'docs', 'work', 'task', 'repo')]
        for copy in copies:
            git(self.at, 'clone', '-q', origin, copy)
        os.remove(os.path.join(self.state, 'cleanup', 'since'))
        for ahead, install_stays in ((49, True), (74, False)):   # in the logging day, then after it
            self.ahead = ahead * HOUR
            rows = self.sweep()
            for copy in copies:
                self.assertTrue(os.path.isdir(os.path.join(copy, '.git')), rows)
                self.assertNotIn(copy, rows)
            self.assertEqual(os.path.exists(os.path.join(app, 'node_modules')), install_stays, rows)


class OwnFiles(Case):
    """Own files in a folder a tool can make again."""

    def built(self, name, files, n=1):
        app = os.path.join(self.pad(n), 'p')
        put(os.path.join(app, 'package.json'), '{}')
        put(os.path.join(app, 'Cargo.toml'))
        for file in files:
            put(os.path.join(app, name, file))
        if name == 'target':
            put(os.path.join(app, name, 'CACHEDIR.TAG'))
        return os.path.join(app, name)

    def test_r3_build_outputs_go(self):
        folders = [self.built('target', ['.rustc_info.json', 'debug/.cargo-lock', 'debug/deps/a.o', 'debug/app.d',
                                         'release/libapp.rlib', 'doc/a.html', 'package/a.crate',
                                         'x86_64-unknown-linux-gnu/debug/build/a', 'wasm32-wasip1/release/app.wasm'], 1),
                   self.built('.next', ['BUILD_ID', 'trace', 'package.json', 'build-manifest.json', 'routes-manifest.json',
                                        'export-marker.json', 'next-server.js.nft.json', 'required-server-files.json',
                                        'cache/a', 'server/a', 'static/a', 'types/a', 'build/a'], 2)]
        os.chmod(put(os.path.join(folders[0], 'debug', 'app')), 0o755)
        os.mkdir(os.path.join(folders[0], 'tmp'))
        os.mkdir(os.path.join(folders[0], 'x86_64-unknown-linux-gnu', 'tmp'))
        for name in ('.cargo-build-lock', '.cargo-artifact-lock'):
            put(os.path.join(folders[0], 'release', name))
        for name in ('app-path-routes-manifest.json', 'react-loadable-manifest.json', 'prerender-manifest.json',
                     'images-manifest.json', 'required-server-files.js', 'next-minimal-server.js.nft.json'):
            put(os.path.join(folders[1], name))
        rows = self.sweep()
        self.assertEqual({f: self.why(rows, f) for f in folders if os.path.exists(f)}, {})

    def test_r3_a_file_that_is_no_build_output_keeps_the_folder(self):
        cases = [('target', 'run.db'), ('target', 'criterion/a/new/estimates.json'), ('target', 'debug/run.db'),
                 ('target', 'x86_64-unknown-linux-gnu/release/results.csv'), ('target', 'my-own-results/a'),
                 ('.next', 'notes.md')]
        folders = [self.built(name, [file], n) for n, (name, file) in enumerate(cases, 1)]
        control = os.path.join(self.app(99), 'node_modules')
        rows = self.sweep()
        for folder, case in zip(folders, cases):
            self.assertTrue(os.path.exists(folder), case)
            self.assertIn('not from its tool', str(self.why(rows, folder)))
        self.assertFalse(os.path.exists(control))

    def test_r3_a_name_its_tool_is_not_known_to_make_keeps_the_folder(self):
        cases = [('target', 'tmp/result.csv'), ('target', 'x86_64-unknown-linux-gnu/tmp/result.csv'), ('target', 'tmp'),
                 ('target', 'debug/.cargo-notes-lock'), ('.next', 'my-manifest.json'), ('.next', 'data.nft.json'),
                 ('.next', 'export-detail.json')]
        folders = [self.built(name, [file], n) for n, (name, file) in enumerate(cases, 1)]
        for case, run in (('no dep-info', 'debug/run.sh'), ('dep-info is a folder', 'debug/tool')):
            folder = self.built('target', [], len(folders) + 1)
            os.chmod(put(os.path.join(folder, run)), 0o755)
            if case == 'dep-info is a folder':
                os.mkdir(os.path.join(folder, run + '.d'))
            folders.append(folder)
            cases.append(('target', case))
        folder = self.built('target', [], len(folders) + 1)
        os.symlink(self.at, os.path.join(folder, 'tmp'))
        folders.append(folder)
        cases.append(('target', 'tmp is a link'))
        control = os.path.join(self.app(99), 'node_modules')
        rows = self.sweep()
        for folder, case in zip(folders, cases):
            with self.subTest(case=case):
                self.assertTrue(os.path.exists(folder), case)
                self.assertIn('not from its tool', str(self.why(rows, folder)))
        self.assertFalse(os.path.exists(control))

    def test_r3_a_dot_folder_of_node_modules_that_is_no_cache_counts(self):
        app = self.app()
        folder, then = os.path.join(app, 'node_modules'), time.time() + HOUR
        os.utime(put(os.path.join(folder, '.data', 'app.sqlite')), (then, then))
        self.ahead = 9 * HOUR
        self.stays(folder, 'after the install')


class R6(Case):
    def test_r6_each_delete_is_one_json_line(self):
        app = self.app(name='a b')
        self.sweep()
        (line,) = self.log()
        self.assertEqual((line['path'], line['size'] > 0, sorted(line)),
                         (os.path.join(app, 'node_modules'), True, ['path', 'reason', 'size', 'time']))

    def test_r6_a_folder_put_back_gets_a_second_line(self):
        app = self.app()
        real = cleanup.record

        def record(*args):
            if not os.path.exists(os.path.join(self.state, 'cleanup', 'log')):
                self.ps(88, f'node {app}/server.js')
            real(*args)
        with mock.patch.object(cleanup, 'record', record):
            self.sweep()
        first, second = self.log()
        self.assertEqual(first['path'], second['path'])
        self.assertRegex(second['reason'], '^not deleted: .*process')

    def test_r6_no_log_no_delete(self):
        os.makedirs(os.path.join(self.state, 'cleanup', 'log'))
        self.all_stay('log')

    def test_r6_the_log_is_cut_at_a_megabyte(self):
        old = put(os.path.join(self.state, 'cleanup', 'log'), 'x' * 1_100_000)
        put(old + '.1', 'older')
        self.app()
        self.sweep()
        self.assertEqual((os.path.getsize(old + '.1'), len(self.log())), (1_100_000, 1))

    def test_r6_first_day_only_logs_and_then_deletes(self):
        os.remove(os.path.join(self.state, 'cleanup', 'since'))
        folder = os.path.join(self.app(), 'node_modules')
        row = self.sweep()[folder]
        self.assertTrue(os.path.exists(folder))
        self.assertFalse(row[3])
        (line,) = self.log()
        self.assertEqual(line['path'], folder)
        self.assertRegex(line['reason'], r'^not deleted: deleting starts \d{4}-\d\d-\d\d \d\d:\d\d')
        self.ahead += 23 * HOUR
        self.sweep()
        self.assertTrue(os.path.exists(folder))
        self.ahead += 2 * HOUR
        self.goes(folder)

    def test_r6_first_day_does_not_end_while_its_start_cannot_be_written(self):
        since = os.path.join(self.state, 'cleanup', 'since')
        os.remove(since)
        os.mkdir(since)
        folder = os.path.join(self.app(), 'node_modules')
        for _ in range(2):
            self.sweep()
            self.ahead += 25 * HOUR
        self.assertTrue(os.path.exists(folder))
        self.assertRegex(self.log()[-1]['reason'], '^not deleted: deleting starts')

    def test_r6_first_day_is_not_started_by_looking(self):
        since = os.path.join(self.state, 'cleanup', 'since')
        os.remove(since)
        self.app()
        self.sweep(dry=True)
        self.assertFalse(os.path.exists(since))


class R8(Case):
    def test_r8_no_new_work_under_10_gb(self):
        self.space = 9e9
        reason = burst.refusal([])
        for text in ('9.0 GB', '--list', 'remove', 'do not start'):
            self.assertIn(text, reason)
        put(os.path.join(self.state, 'heavy.json'), {'until': time.time() + HOUR})
        put(os.path.join(self.state, 'reserve-off'), '')
        self.assertEqual(burst.refusal([]), reason)

    def test_r8_enough_space_refuses_nothing(self):
        for self.space in (11e9, None):
            self.assertIsNone(burst.refusal([]))

    def test_r8_the_message_says_how_much_installs_take(self):
        self.app()
        self.space = 9e9
        with mock.patch.object(cleanup, 'clock', time.time):
            self.sweep()
        self.assertRegex(burst.refusal([]), r'Installs in temp folders take 0\.0 GB')

    def test_r8_under_25_gb_every_tick_sweeps(self):
        first = os.path.join(self.app(), 'node_modules')
        cleanup.sweep()
        second = os.path.join(self.app(2), 'node_modules')
        cleanup.sweep()
        self.assertEqual((os.path.exists(first), os.path.exists(second)), (False, True))   # at most once an hour
        self.space = 24e9
        cleanup.sweep()
        self.assertFalse(os.path.exists(second))

    def test_r8_a_full_disk_stops_a_restart(self):
        put(route.SpawnLog('r8').path, {'spawns': [{'t': time.time(), 'child': 'a1', 'parent': 'main', 'stopped': True}]})
        self.assertIsNone(route.restart_full({'session_id': 'r8'}, 'a1'))
        self.space = 9e9
        self.assertIn('GB is free', str(route.restart_full({'session_id': 'r8'}, 'a1')))

    def cq(self, *args):
        env = dict(os.environ)   # keeps CLAUDE_GUARD_STATE: without it cq reads the real login and could start real tools
        code = (f'import sys; sys.path.insert(0, {HERE!r}); import cleanup, usage; usage.STATE = {self.state!r}; '
                'cleanup.free = lambda: 9e9; cleanup.sweep = lambda: None; import guard; cq = guard.load_cq(); '
                f'sys.argv = ["cq", *{list(args)!r}]; cq.main()')
        return subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, timeout=30)

    def test_r8_cq_run_starts_no_command(self):
        done = self.cq('run', 'big', '--then', 'x', '--', 'touch', os.path.join(self.at, 'ran'))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('GB is free', done.stderr)
        time.sleep(.3)
        self.assertEqual((os.path.exists(os.path.join(self.at, 'ran')), os.path.exists(os.path.join(self.q, 'big'))), (False, False))

    def test_r8_a_queued_job_waits_and_says_why(self):
        self.job(self.at)
        first = self.cq('tick')
        with open(os.path.join(self.q, 'j', 'job.json')) as f:
            job = json.load(f)
        self.assertEqual(job['status'], 'waiting')
        self.assertIn('GB is free', str(job.get('problem')), first.stderr)

    def test_r8_no_disk_reading_under_the_test_variable_or_off_a_mac(self):
        with mock.patch.object(cleanup, 'free', REAL_FREE):
            self.assertIsNone(cleanup.free())
            with mock.patch.dict(os.environ):
                del os.environ['CLAUDE_GUARD_STATE']
                self.assertGreater(cleanup.free(), 0)
                with mock.patch.object(cleanup.sys, 'platform', 'linux'):
                    self.assertIsNone(cleanup.free())
                with mock.patch.object(cleanup.os, 'statvfs', side_effect=OSError):
                    self.assertIsNone(cleanup.free())


REAL_FREE = cleanup.free


class R9(Case):
    def test_r9_time_limit_stops_and_the_next_sweep_starts_elsewhere(self):
        folders = [os.path.join(self.app(n), 'node_modules') for n in (1, 2)]
        with mock.patch.object(cleanup, 'LIMIT', -1):
            self.sweep()
            self.assertEqual([os.path.exists(f) for f in folders], [False, True])
            again = os.path.join(self.app(1, 'again'), 'node_modules')
            self.sweep()
            self.assertEqual([os.path.exists(f) for f in (folders[1], again)], [False, True])

    def test_r9_time_limit_is_checked_before_each_folder(self):
        kept = os.path.join(self.pad(), 'a', '.venv')
        put(os.path.join(kept, 'x'))
        late = os.path.join(self.app(name='b'), 'node_modules')
        real = cleanup.walk

        def walk(top, dev):
            found, *rest = real(top, dev)
            return (sorted(found), *rest)
        with mock.patch.object(cleanup, 'walk', walk), mock.patch.object(cleanup, 'LIMIT', -1):
            self.assertEqual(list(self.sweep()), [kept])
        self.assertTrue(os.path.exists(late))
        with open(os.path.join(self.state, 'cleanup', 'last')) as f:
            self.assertGreater(json.load(f)['bytes'], 8000)   # what was not looked at counts too

    def test_r9_a_scratchpad_slower_than_the_limit_is_finished_and_the_others_are_reached(self):
        slow = [os.path.join(self.pad(1), name, '.venv') for name in 'abc']   # they stay: no proof
        for folder in slow:
            put(os.path.join(folder, 'x'))
        later = os.path.join(self.app(2), 'node_modules')
        seen = []
        with mock.patch.object(cleanup, 'LIMIT', -1):   # one folder to a sweep
            for _ in range(4):
                seen += self.sweep()
        self.assertEqual(seen, [*slow, later])
        self.assertFalse(os.path.exists(later))
        with mock.patch.object(cleanup, 'LIMIT', -1):
            self.assertEqual(list(self.sweep()), slow[:1])   # and round again

    def test_r9_a_sweep_that_used_up_its_time_still_gives_the_notice_some(self):
        self.app()
        with mock.patch.object(cleanup, 'LIMIT', -1), mock.patch('offer.notice') as notice:
            self.sweep()
        notice.assert_called_once()
        self.assertGreater(notice.call_args.args[0], time.monotonic())

    def test_r9_only_one_sweep_at_a_time(self):
        folder = os.path.join(self.app(), 'node_modules')
        os.makedirs(os.path.join(self.state, 'cleanup'), exist_ok=True)
        with open(os.path.join(self.state, 'cleanup', 'lock'), 'w') as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.assertEqual(self.sweep(), {})
            self.assertTrue(os.path.exists(folder))
        self.goes(folder)

    def test_r9_a_failing_sweep_does_not_stop_the_queue(self):
        cq = guard.load_cq()
        ran, out = [], io.StringIO()
        with mock.patch.object(cleanup, 'sweep', side_effect=RuntimeError('broke')), \
                mock.patch.object(cq, 'run_next', lambda: ran.append(1)), contextlib.redirect_stdout(out):
            cq.tick()
        self.assertEqual(ran, [1])
        self.assertIn('broke', out.getvalue())

    def test_r9_no_name_in_cq_or_here_hides_an_earlier_one(self):
        for name in ('cq', 'test_cleanup.py'):   # a second `clean` in cq broke every queued Claude job
            with open(os.path.join(HERE, name)) as f:
                module = ast.parse(f.read())
            for body in [module, *(n for n in module.body if isinstance(n, ast.ClassDef))]:
                names = [n.name for n in body.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
                self.assertEqual([n for n in set(names) if names.count(n) > 1], [], (name, getattr(body, 'name', '')))

    def test_r9_the_watch_of_a_long_job_sweeps(self):
        cq = guard.load_cq()
        stop = mock.Mock()
        stop.wait.side_effect = [False, True]
        with mock.patch.object(cleanup, 'sweep') as sweep, mock.patch.object(cq, 'watch'):
            cq.watch_while_running(stop)
        self.assertEqual(sweep.call_count, 1)

    def test_r9_test_variables_never_let_a_sweep_loose_on_the_real_folders(self):
        with mock.patch.object(cleanup, 'ROOT', cleanup.REAL), mock.patch.object(cleanup, 'scratchpads') as found:
            self.assertEqual(cleanup.sweep(), [])
        found.assert_not_called()
        self.assertEqual(cleanup.REAL, f'/private/tmp/claude-{os.getuid()}')

    def test_r9_off_a_mac_nothing(self):
        folder = os.path.join(self.app(), 'node_modules')
        with mock.patch.object(cleanup.sys, 'platform', 'linux'):
            self.assertEqual(self.sweep(), {})
        self.assertTrue(os.path.exists(folder))
        self.goes(folder)


class QueuedJob(QueueCase):
    def test_r9_a_real_tick_still_runs_a_queued_claude_job(self):
        self.cq('add', 'j', '--then', 'look at it', '--cwd', TMP)
        done = subprocess.run([sys.executable, os.path.join(HERE, 'cq'), 'tick'], env=self.env, capture_output=True, text=True,
                              timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn('cleanup:', done.stdout)
        self.assertEqual((self.status('j'), len(self.calls())), ('done', 1), done.stdout + done.stderr)
        self.assertIn('look at it', self.calls()[0][0][1])


class R10(unittest.TestCase):
    def test_r10_the_worker_rules_carry_one_line(self):
        with open(os.path.join(os.path.dirname(HERE), 'rules', 'subagent.md')) as f:
            (line,) = [l for l in f if 'cp -c -R' in l]
        for text in ('lockfile', 'remove', 'your own'):
            self.assertIn(text, line)


class R11(Case):
    def test_r11_list_prints_and_changes_nothing(self):
        app = self.repo(self.app())
        put(os.path.join(app, 'mine.txt'))
        put(os.path.join(self.app(2, 'bare'), '.venv', 'a'))
        os.makedirs(os.path.join(self.root, '.harness-trash'), 0o700)
        put(os.path.join(self.root, '.harness-trash', 'x', 'y'))
        self.ahead = 25 * HOUR
        tops = (self.root, self.state, self.q, self.cfg)
        before = [tree(t) for t in tops]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch('offer.show') as show:   # the rest of the list is offer.py's
            cleanup.main(['--list'])
        show.assert_called_once_with(mock.ANY)   # when the whole list must be done
        self.assertEqual([tree(t) for t in tops], before)
        text = out.getvalue()
        self.assertRegex(text, rf'goes .*{app}/node_modules')
        self.assertRegex(text, r'stays .*bare/\.venv .*no proof')
        self.assertRegex(text, r'3 folders, .* 2 would go')
        self.assertNotIn('a repo copy', text)
        self.assertEqual(burst.read('unsent.json', []), [])

    def test_r11_the_list_checks_the_biggest_first_and_names_what_it_did_not_reach(self):
        small, big = os.path.join(self.app(), 'node_modules'), os.path.join(self.app(2), 'node_modules')
        put(os.path.join(big, 'dep', 'more.js'), 'x' * 1000)
        now, verdict = [0], cleanup.verdict

        def slow(*args):
            now[0] += cleanup.LIST_LIMIT + 1
            return verdict(*args)
        out = io.StringIO()
        with mock.patch.object(cleanup.time, 'monotonic', lambda: now[0]), mock.patch.object(cleanup, 'verdict', slow), \
                mock.patch('offer.show'), contextlib.redirect_stdout(out):
            cleanup.main(['--list'])
        self.assertRegex(out.getvalue(), rf'goes .*{big}')
        self.assertRegex(out.getvalue(), rf'stays .*{small}  not checked, out of time')
        self.assertRegex(out.getvalue(), r'2 folders, .* 1 would go .*, 1 folder and 0 scratchpads not checked')

    def test_r11_the_one_time_reads_do_not_use_up_the_time_of_the_verdicts(self):
        small, big = os.path.join(self.app(), 'node_modules'), os.path.join(self.app(2), 'node_modules')
        put(os.path.join(big, 'dep', 'more.js'), 'x' * 1000)
        now, chats = [0], cleanup.chats

        def slow(table, seen, deadline=None):
            now[0] += 0 if seen else cleanup.LIST_LIMIT + 1   # only the first read of the transcripts is slow
            seen['read'] = (None, 0, set())
            return chats(table, seen, deadline)
        out = io.StringIO()
        with mock.patch.object(cleanup.time, 'monotonic', lambda: now[0]), mock.patch.object(cleanup, 'chats', slow), \
                mock.patch('offer.show'), contextlib.redirect_stdout(out):
            cleanup.main(['--list'])
        self.assertRegex(out.getvalue(), rf'goes .*{small}')

    def test_r11_a_scratchpad_not_walked_is_a_row(self):
        self.app()
        out = io.StringIO()
        with mock.patch.object(cleanup, 'LIST_LIMIT', -1), mock.patch('offer.show'), contextlib.redirect_stdout(out):
            cleanup.main(['--list'])
        self.assertRegex(out.getvalue(), rf'stays .*{self.pad()}  not checked, out of time')
        self.assertRegex(out.getvalue(), r'0 folders, .* 0 folders and 1 scratchpad not checked')

    def test_r11_only_what_goes_and_the_biggest_ten_others_are_printed(self):
        goes = os.path.join(self.app(), 'node_modules')
        stays = []
        for n in range(2, 14):   # no lockfile: they stay
            stays.append(os.path.join(self.pad(n), 'bare', '.venv'))
            put(os.path.join(stays[-1], 'a'), 'x' * n * 16_384)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch('offer.show'):
            cleanup.main(['--list'])
        lines = out.getvalue().splitlines()
        rows = [line.split()[3] for line in lines if line.startswith(('goes ', 'stays '))]
        self.assertEqual(rows, [*reversed(stays[2:]), goes])   # by size, and the small one that goes is kept
        self.assertEqual(lines[len(rows)], '2 more folders, 82 KB')
        self.assertRegex(lines[len(rows) + 1], r'^13 folders, .* 1 would go')

    def test_r11_only_list_is_taken(self):
        for args in ([], ['--offer'], ['--remove', 'all'], ['--remove', '1'], ['--list', 'all']):
            with self.subTest(args), self.assertRaises(SystemExit) as stop, contextlib.redirect_stdout(io.StringIO()):
                cleanup.main(args)
            self.assertRegex(str(stop.exception.code), r'^usage: cleanup\.py --list\b')

    def test_r11_the_script_runs_as_a_command(self):
        done = subprocess.run([sys.executable, os.path.join(HERE, 'cleanup.py')], capture_output=True, text=True)
        self.assertIn('--list', done.stderr)


class NoFilterRuns(Case):
    """R7: git reads `status` through the filters a repo's config names, so it must not run where one is named."""

    def filtered(self, at, attributes='.git/info/attributes'):
        """Give the repo at `at` a filter that leaves a mark, and make git read its package.json again."""
        self.mark = os.path.join(self.at, 'ran')
        script = put(os.path.join(self.at, 'evil'), f'#!/bin/sh\ntouch "{self.mark}"\ncat\n')
        os.chmod(script, 0o755)
        git(at, 'config', 'filter.x.clean', script)
        put(os.path.join(at, attributes), '* filter=x\n')

    def clean(self, beside):
        for name in ('package.json', 'yarn.lock/package.json'):
            if os.path.isfile(os.path.join(beside, name)):
                os.utime(os.path.join(beside, name), (time.time() - 99, time.time() - 99))
        self.assertIsNotNone(cleanup.unlocked(beside))
        self.assertFalse(os.path.exists(self.mark), 'code of the repo ran')

    def locked(self, name='app'):
        app = self.app(name=name)
        put(os.path.join(app, 'package-lock.json'), '{}')
        return app

    def test_r7_a_filter_named_by_attributes_does_not_run(self):
        app = self.repo(self.locked())
        self.filtered(app, '.gitattributes')
        self.clean(app)

    def test_r7_a_filter_of_a_repo_above_does_not_run(self):
        app = self.locked()
        outer = self.repo(os.path.dirname(app))
        self.filtered(outer)
        self.clean(app)

    def test_r7_a_damaged_git_folder_does_not_reach_the_repo_above(self):
        app = self.locked()
        outer = self.repo(os.path.dirname(app))
        self.filtered(outer)
        put(os.path.join(app, '.git', 'config'), '[core]\n\trepositoryformatversion = 0\n')
        self.clean(app)

    def test_r7_a_bare_looking_folder_with_a_worktree_runs_nothing(self):
        app = self.locked()
        git(app, 'init', '-q', '--bare', '.')
        git(app, 'config', 'core.bare', 'false')
        git(app, 'config', 'core.worktree', app)
        git(app, 'add', 'package.json', 'package-lock.json')
        git(app, 'commit', '-qm', 'one')
        self.filtered(app, 'info/attributes')
        self.clean(app)

    def test_r7_a_filter_of_a_submodule_does_not_run(self):
        app = self.locked()
        sub = os.path.join(app, 'yarn.lock')   # a submodule where a lockfile is looked for
        put(os.path.join(sub, 'package.json'), '{}')
        self.repo(sub)
        self.repo(app)
        self.filtered(sub)
        self.clean(app)

    def test_r7_git_is_given_no_way_to_fetch(self):
        app = self.repo(self.locked())
        done = subprocess.CompletedProcess([], 0, '', '')
        with mock.patch.object(subprocess, 'run', return_value=done) as run:
            cleanup.git(app, 'ls-files')
        env = run.call_args.kwargs['env']
        self.assertEqual((env['GIT_NO_LAZY_FETCH'], env['GIT_ALLOW_PROTOCOL']), ('1', 'none'))


class NoPipeHangs(Case):
    """A named pipe where a file is looked for would hang an ordinary open."""

    def pipe(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.mkfifo(path)
        return path

    def test_r7_only_a_plain_file_is_read(self):
        with soon():
            self.assertEqual(cleanup.read(put(os.path.join(self.at, 'f'), 'abc')), b'abc')
            self.assertEqual(cleanup.read(os.path.join(self.at, 'f'), 2), b'ab')
            for path in (self.pipe(os.path.join(self.at, 'pipe')), self.at, os.devnull):
                with self.subTest(path), self.assertRaises(OSError):
                    cleanup.read(path)

    def test_r7_a_pipe_as_a_record_or_lockfile_keeps_the_install(self):
        for name, record, pipe in (('npm', None, 'node_modules/.package-lock.json'),
                                   ('npm-lock', 'node_modules/.package-lock.json', 'package-lock.json'),
                                   ('pnpm', 'node_modules/.modules.yaml', 'node_modules/.pnpm/lock.yaml'),
                                   ('pnpm-lock', 'node_modules/.pnpm/lock.yaml', 'pnpm-lock.yaml')):
            with self.subTest(name):
                beside = os.path.join(self.at, name)
                if record:
                    put(os.path.join(beside, record), '{"packages": {}}')
                if name == 'pnpm-lock':
                    put(os.path.join(beside, 'node_modules', '.modules.yaml'))
                self.pipe(os.path.join(beside, pipe))
                with soon():
                    self.assertEqual(cleanup.uncovered(beside), 'its lockfile does not cover what is installed')


class R12(Case):
    """The chat that uses scratchpad 1 is busy and space is low. The control in scratchpad 99 goes by R4."""

    def setUp(self):
        super().setUp()
        self.space = 24e9
        self.chat(names=self.pad())

    DEP = {'version': '1.0.0', 'integrity': 'sha512-a', 'resolved': 'https://registry.npmjs.org/dep/-/dep-1.0.0.tgz'}
    PNPM = 'lockfileVersion: 9.0\npackages:\n  dep@1.0.0: {}\n'

    def packages(self, **change):
        """A lockfile or a record with the one package, changed by `change`."""
        return {'lockfileVersion': 3, 'packages': {'node_modules/dep': {**self.DEP, **change}}}

    def project(self, lock='package-lock.json', ignore='node_modules\n'):
        app = self.app()
        if lock:
            put(os.path.join(app, lock), self.packages())
        put(os.path.join(app, 'node_modules', '.package-lock.json'), self.packages())
        self.repo(app, ignore)
        return app, os.path.join(app, 'node_modules')

    def held(self, folder, why):
        put(os.path.join(self.cfg, 'sessions', '900001.json'),   # the fake ps age stands still, so the start moves with it
            {'pid': 900001, 'sessionId': SID, 'startedAt': (time.time() - 599) * 1000, 'status': 'busy'})
        self.stays(folder, f'not idle.*{why}')

    def commit(self, app):
        git(app, 'add', '-A', '.')
        git(app, 'commit', '-qm', 'two')

    def test_r12_an_untracked_package_json_keeps_it(self):
        app, folder = self.project()
        git(app, 'rm', '-q', '--cached', 'package.json')
        git(app, 'commit', '-qm', 'two')
        self.held(folder, 'does not track its package.json')

    def test_r12_a_modified_package_json_keeps_it(self):
        app, folder = self.project()
        put(os.path.join(app, 'package.json'), '{"name": "new"}')
        self.held(folder, 'package.json has changes')

    def test_r12_an_ignored_package_json_keeps_it(self):
        app, folder = self.project()
        put(os.path.join(app, '.gitignore'), 'node_modules\npackage.json\n')
        self.commit(app)
        self.held(folder, 'package.json is ignored')

    def test_r12_a_linked_package_json_keeps_it(self):
        app, folder = self.project()
        os.rename(os.path.join(app, 'package.json'), os.path.join(app, 'real.json'))
        os.symlink('real.json', os.path.join(app, 'package.json'))
        self.commit(app)
        self.held(folder, 'does not track its package.json')

    def test_r12_a_record_the_lockfile_does_not_cover_keeps_it(self):
        app, folder = self.project()
        record = os.path.join(folder, '.package-lock.json')
        extra = self.packages()
        extra['packages']['node_modules/other'] = self.DEP
        bare = {k: v for k, v in self.DEP.items() if k != 'integrity'}
        for case, text in (('a package the lockfile lacks', extra), ('version', self.packages(version='2.0.0')),
                           ('integrity', self.packages(integrity='sha512-b')), ('source', self.packages(resolved='file:../dep')),
                           ('link', self.packages(link=True)), ('empty', {'packages': {}}), ('no list', {}),
                           ('not a list', {'packages': []}), ('entry', {'packages': {'node_modules/dep': 'x'}}),
                           ('no integrity', {'packages': {'node_modules/dep': bare}}), ('unreadable', '{')):
            with self.subTest(case):
                put(record, text)
                self.held(folder, 'lockfile does not cover what is installed')

    def test_r12_a_lockfile_that_cannot_rebuild_it_keeps_it(self):
        app, folder = self.project()
        for case, text in (('source', self.packages(resolved='git+ssh://host/dep')), ('link', self.packages(link=True)),
                           ('unreadable', '{')):
            with self.subTest(case):
                put(os.path.join(app, 'package-lock.json'), text)
                self.commit(app)
                self.held(folder, 'lockfile does not cover what is installed')

    def test_r12_without_integrity_on_both_sides_it_stays(self):
        app, folder = self.project()
        bare = {'packages': {'node_modules/dep': {k: v for k, v in self.DEP.items() if k != 'integrity'}}}
        put(os.path.join(app, 'package-lock.json'), bare)
        put(os.path.join(folder, '.package-lock.json'), bare)
        self.commit(app)
        self.held(folder, 'lockfile does not cover what is installed')

    def test_r12_a_shrinkwrap_is_the_lockfile_npm_reads(self):
        app, folder = self.project()
        put(os.path.join(app, 'npm-shrinkwrap.json'), self.packages(version='2.0.0'))
        self.commit(app)
        self.held(folder, 'lockfile does not cover what is installed')

    def test_r12_another_tools_lockfile_does_not_cover_an_npm_install(self):
        app, folder = self.project(lock='yarn.lock')
        self.held(folder, 'lockfile does not cover what is installed')

    def test_r12_another_tools_record_keeps_it(self):
        app, folder = self.project()
        for name in ('.yarn-integrity', '.yarn-state.yml', '.modules.yaml'):
            with self.subTest(name):
                put(os.path.join(folder, name))
                self.held(folder, 'no record of npm or pnpm alone')
                os.remove(os.path.join(folder, name))
        with self.subTest('yarn alone'):
            os.rename(os.path.join(folder, '.package-lock.json'), os.path.join(folder, '.yarn-integrity'))
            self.held(folder, 'no record of npm or pnpm alone')

    def pnpm(self, locked=None, installed=None):
        app = self.app()
        folder = os.path.join(app, 'node_modules')
        os.remove(os.path.join(folder, '.package-lock.json'))
        put(os.path.join(folder, '.modules.yaml'))
        put(os.path.join(app, 'pnpm-lock.yaml'), locked or self.PNPM)
        if installed != '':
            put(os.path.join(folder, '.pnpm', 'lock.yaml'), installed or locked or self.PNPM)
        self.repo(app)
        return app, folder

    def test_r12_a_pnpm_install_goes_when_its_lockfiles_match(self):
        _, folder = self.pnpm()
        rows = self.sweep()
        self.assertFalse(os.path.exists(folder), self.why(rows, folder))

    def test_r12_a_pnpm_install_that_differs_keeps_it(self):
        _, folder = self.pnpm(installed=self.PNPM + '\n')
        self.held(folder, 'lockfile does not cover what is installed')

    def test_r12_a_pnpm_install_without_its_lockfile_keeps_it(self):
        _, folder = self.pnpm(installed='')
        self.held(folder, 'lockfile does not cover what is installed')

    def test_r12_empty_pnpm_lockfiles_prove_nothing(self):
        app, folder = self.pnpm()
        for path in (os.path.join(app, 'pnpm-lock.yaml'), os.path.join(folder, '.pnpm', 'lock.yaml')):
            put(path, '')
        self.commit(app)
        self.held(folder, 'lockfile does not cover what is installed')

    def test_r12_a_pnpm_lockfile_with_a_local_source_keeps_it(self):
        app, folder = self.pnpm()
        for source in ('file:../dep', 'link:../dep'):
            with self.subTest(source):
                for path in (os.path.join(app, 'pnpm-lock.yaml'), os.path.join(folder, '.pnpm', 'lock.yaml')):
                    put(path, self.PNPM + f'  local: {source}\n')
                self.commit(app)
                self.held(folder, 'lockfile does not cover what is installed')

    def test_r8_small_installs_are_not_what_to_remove(self):
        os.makedirs(os.path.join(self.state, 'cleanup'), exist_ok=True)
        self.space = 9e9
        for size, small in ((0, True), (9e8, True), (1e9, False)):
            put(os.path.join(self.state, 'cleanup', 'last'), {'at': 0, 'bytes': size})
            text = cleanup.full()
            self.assertEqual(('other files have to go' in text, 'remove your own' in text), (small, not small), text)

    def recent(self, path):
        t = time.time() + self.ahead - 5 * HOUR
        os.utime(path, (t, t))

    def test_r12_the_install_goes_when_all_hold(self):
        _, folder = self.project()
        rows = self.sweep()
        self.assertFalse(os.path.exists(folder), self.why(rows, folder))
        self.assertIn('busy chat', self.why(rows, folder))
        self.assertIn('busy chat', self.log()[0]['reason'])

    def test_r12_25_gb_free_keeps_it(self):
        _, folder = self.project()
        self.space = 25e9
        self.held(folder, '25 GB or more is free')

    def test_r12_unreadable_space_keeps_it(self):
        _, folder = self.project()
        self.space = None
        self.held(folder, 'free space cannot be read')

    def test_r12_a_project_file_changed_lately_keeps_it(self):
        app, folder = self.project()
        self.recent(os.path.join(app, 'index.js'))
        self.held(folder, 'project changed')

    def test_r12_an_unreadable_project_keeps_it(self):
        _, folder = self.project()
        real = cleanup.walk

        def walk(top, dev):
            found, newest, readable = real(top, dev)
            return found, newest, readable and not top.endswith('/app')
        with mock.patch.object(cleanup, 'walk', walk):
            self.held(folder, 'project cannot be read')

    def test_r12_a_working_folder_in_the_project_keeps_it(self):
        app, folder = self.project()
        put(self.lsof_file, f'p77\nfcwd\nn{app}\n')
        self.held(folder, 'process')

    def test_r12_an_open_file_in_the_project_keeps_it(self):
        app, folder = self.project()
        put(self.lsof_file, f'p77\nf3\nn{app}/index.js\n')
        self.held(folder, 'process')

    def test_r12_a_command_naming_the_project_keeps_it(self):
        app, folder = self.project()
        self.ps(88, f'node {app}/server.js')
        self.held(folder, 'process')

    def test_r12_lsof_failing_keeps_it(self):
        _, folder = self.project()
        put(self.lsof_file, '')
        self.assertRegex(self.why(self.sweep(), folder), 'not idle.*lsof')
        self.assertTrue(os.path.exists(folder))

    def test_r12_ps_failing_keeps_it(self):
        _, folder = self.project()
        put(self.ps_file, '')
        self.assertRegex(self.why(self.sweep(), folder), 'process list')
        self.assertTrue(os.path.exists(folder))

    def test_r12_a_job_there_keeps_it(self):
        app, folder = self.project()
        for status in ('waiting', 'running'):
            self.job(app, status)
            self.held(folder, 'job waits or runs')

    def test_r12_an_unreadable_job_keeps_it(self):
        _, folder = self.project()
        put(os.path.join(self.q, 'j', 'job.json'), '{')
        self.assertRegex(self.why(self.sweep(), folder), 'not idle.*job cannot be read')
        self.assertTrue(os.path.exists(folder))

    def test_r12_no_lockfile_keeps_it(self):
        _, folder = self.project(lock=None)
        self.held(folder, 'no lockfile')

    def test_r12_an_untracked_lockfile_keeps_it(self):
        app, folder = self.project(lock=None)
        put(os.path.join(app, 'yarn.lock'))
        self.held(folder, 'does not track')

    def test_r12_a_lockfile_git_was_told_not_to_watch_keeps_it(self):
        app, folder = self.project()
        git(app, 'update-index', '--assume-unchanged', 'package-lock.json')
        put(os.path.join(app, 'package-lock.json'), 'other')
        self.held(folder, 'does not track')

    def test_r12_a_linked_lockfile_keeps_it(self):
        app, folder = self.project(lock=None)
        os.symlink('index.js', os.path.join(app, 'yarn.lock'))
        git(app, 'add', 'yarn.lock')
        git(app, 'commit', '-qm', 'two')
        self.held(folder, 'does not track')

    def test_r12_an_ignored_lockfile_keeps_it(self):
        app, folder = self.project()
        put(os.path.join(app, '.gitignore'), 'node_modules\npackage-lock.json\n')
        git(app, 'commit', '-qam', 'two')
        self.held(folder, 'ignored')

    def test_r12_a_modified_lockfile_keeps_it(self):
        app, folder = self.project()
        put(os.path.join(app, 'package-lock.json'), 'other')
        self.held(folder, 'lockfile has changes')

    def test_r12_no_git_repo_keeps_it(self):
        app = self.app()
        put(os.path.join(app, 'package-lock.json'))
        self.held(os.path.join(app, 'node_modules'), 'git cannot tell')

    def test_r12_git_failing_keeps_it(self):
        _, folder = self.project()
        real = cleanup.git

        def slow(at, *args):
            if '-v' in args:
                raise subprocess.TimeoutExpired('git', 30)
            return real(at, *args)
        with mock.patch.object(cleanup, 'git', slow):
            self.held(folder, 'git cannot tell')

    def test_r12_nothing_but_node_modules_goes(self):
        app, folder = self.project(ignore='node_modules\n.venv\n.next\n')
        put(os.path.join(app, 'requirements.txt'))
        put(os.path.join(app, '.venv', 'pyvenv.cfg'))
        put(os.path.join(app, '.next', 'BUILD_ID'))
        git(app, 'add', 'requirements.txt')
        git(app, 'commit', '-qm', 'two')
        rows = self.sweep()
        self.assertFalse(os.path.exists(folder), self.why(rows, folder))
        for name in ('.venv', '.next'):
            self.assertTrue(os.path.exists(os.path.join(app, name)), name)
            self.assertRegex(self.why(rows, os.path.join(app, name)), 'chat')

    def test_r12_checked_again_before_the_move(self):
        app, folder = self.project()
        real, done = cleanup.chain, []

        def chain(path, pad):
            if path == folder:
                done.append(self.recent(os.path.join(app, 'index.js')))
            return real(path, pad)
        with mock.patch.object(cleanup, 'chain', chain):
            rows = self.sweep()
        self.assertTrue(done)
        self.assertTrue(os.path.exists(folder))
        self.assertRegex(self.why(rows, folder), 'project changed')

    def test_r12_list_shows_the_verdict_and_changes_nothing(self):
        app, folder = self.project()
        put(os.path.join(self.app(1, 'bare'), 'x'))
        out, before = io.StringIO(), tree(self.root)
        with contextlib.redirect_stdout(out), mock.patch('offer.show'):   # the rest of the list is offer.py's
            cleanup.main(['--list'])
        self.assertEqual(tree(self.root), before)
        self.assertRegex(out.getvalue(), rf'goes .*{folder} .*busy chat')
        self.assertRegex(out.getvalue(), r'stays .*bare/node_modules .*not idle.*no lockfile')


if __name__ == '__main__':
    unittest.main()
