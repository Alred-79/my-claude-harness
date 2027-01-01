#!/usr/bin/env python3
"""The finders of /wipe for caches, installs and temp folders (docs/specs/wipe.md R6-R8). Every tree is fake, in a temp
folder. Nothing is deleted by the code under test, and no real tool or process table is asked."""
import base64, collections, hashlib, json, os, plistlib, re, shutil, sys, tempfile, time, types, unicodedata, unittest
from unittest import mock

from tests import TMP, own_state
import cleanup

try:
    import wipe_finds
except ImportError:
    wipe_finds = None

DAY, HOUR = 86400, 3600
SID = '11111111-2222-3333-4444-555555555555'
OTHER = '99999999-2222-3333-4444-555555555555'
GIT = dict(GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t',
           GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)


def put(path, text='x'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text if isinstance(text, str) else json.dumps(text))
    return path


def stub_wipe():
    stub = types.ModuleType('wipe')
    stub.Item = collections.namedtuple('Item', 'kind path size why still command', defaults=(None,))
    stub.Kept = collections.namedtuple('Kept', 'path size why')
    return stub


def npm_app(at):
    """A node project with an install as npm leaves it. Returns the node_modules folder."""
    put(os.path.join(at, 'package.json'), {})
    put(os.path.join(at, 'node_modules', 'dep', 'index.js'))
    put(os.path.join(at, 'node_modules', '.package-lock.json'), {'packages': {'node_modules/dep': {}}})
    return os.path.join(at, 'node_modules')


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(wipe_finds, 'wipe_finds does not exist')
        self.state = own_state(self)
        base = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        self.addCleanup(shutil.rmtree, base, True)
        self.home, self.temp, self.cfg, self.q, self.at = (
            os.path.join(base, n) for n in ('home', 'claude-1', 'cfg', 'queue', 'at'))
        for folder in (self.home, self.temp, os.path.join(self.cfg, 'sessions'), self.q, self.at):
            os.makedirs(folder)
        self.ps_file, self.lsof_file = os.path.join(self.at, 'ps'), os.path.join(self.at, 'lsof.out')
        self.rows = []
        self.ps(1, '/sbin/launchd')
        put(self.lsof_file, 'p1\nn/\n')
        lsof = put(os.path.join(self.at, 'lsof'), f'#!/bin/sh\nif [ -s "{self.lsof_file}" ]; then cat "{self.lsof_file}"; echo p$PPID; fi\nexit 1\n')
        os.chmod(lsof, 0o755)
        for patch in (mock.patch.dict(os.environ, {'CLAUDE_GUARD_STATE': self.state, 'CLAUDE_GUARD_QUEUE': self.q,
                                                   'CLAUDE_CONFIG_DIR': self.cfg, 'CLAUDE_AWAKE_PS': self.ps_file}),
                      mock.patch.dict(sys.modules, {'wipe': stub_wipe()}),
                      mock.patch.object(cleanup, 'ROOT', self.temp), mock.patch.object(cleanup, 'LSOF', lsof),
                      mock.patch.object(wipe_finds.shutil, 'which', lambda name: '/bin/' + name)):
            patch.start()
            self.addCleanup(patch.stop)
        self.cron = ''
        self.later = 30 * DAY   # the scan's clock runs this far ahead: every file made now is old
        self.ran = []

    def world(self, **more):
        return types.SimpleNamespace(**dict(dict(
            home=self.home, temp=self.temp, state=self.state, config=self.cfg, temps=(self.temp,), projects=(), here=None,
            run=lambda *a, **k: self.ran.append(a), crontab=lambda: self.cron, now=time.time() + self.later), **more))

    def find(self, **more):
        items, kept = wipe_finds.find(self.world(**more))
        self.items = {i.path: i for i in items}
        self.kept = {k.path: k for k in kept}
        return self.items

    # --- the fake machine
    def ps(self, pid, command, age='10:00'):
        self.rows.append(f'{pid} 1 {age} S {command}')
        put(self.ps_file, '\n'.join(self.rows) + '\n')

    def opened(self, *paths, fd='3'):
        put(self.lsof_file, 'p2\n' + ''.join(f'f{fd}\nn{p}\n' for p in paths))

    def chat(self, sid=SID, status='busy', pid=900001, names=''):
        self.ps(pid, 'claude')
        put(os.path.join(self.cfg, 'sessions', f'{pid}.json'),
            {'pid': pid, 'sessionId': sid, 'startedAt': (time.time() - 599) * 1000, 'status': status})
        put(os.path.join(self.cfg, 'projects', 'p', f'{sid}.jsonl'), json.dumps({'text': f'work in {names} now'}) + '\n')

    def job(self, cwd):
        put(os.path.join(self.q, 'j', 'job.json'), {'name': 'j', 'then': 't', 'cwd': cwd, 'model': 'sonnet', 'max_turns': 1,
            'edits': False, 'created': time.time(), 'status': 'waiting', 'attempts': 0, 'after': None, 'command': None, 'pid': None})

    def h(self, *rest):
        return os.path.join(self.home, *rest)


class Caches(Case):
    def cache(self, *rest):
        put(self.h(*rest, 'a', 'blob'))
        return self.h(*rest)

    def test_r6_caches_are_offered_with_the_tools_own_command(self):
        npm = self.cache('.npm', '_cacache')
        pip = self.cache('Library', 'Caches', 'pip')
        brew = self.cache('Library', 'Caches', 'Homebrew', 'downloads')
        crates = self.cache('.cargo', 'registry', 'cache')
        items = self.find()
        self.assertEqual(set(items), {npm, pip, brew, crates})
        self.assertEqual({i.kind for i in items.values()}, {'cache'})
        self.assertEqual(items[npm].command[0], ['npm', 'cache', 'clean', '--force', '--cache', self.h('.npm')])
        self.assertEqual(items[pip].command[1]['PIP_CACHE_DIR'], pip)
        self.assertIsNone(items[brew].command)
        self.assertGreater(items[npm].size, 0)
        self.assertIsNone(items[npm].still())
        self.assertEqual(self.ran, [])

    def test_r6_without_the_tool_the_folder_goes_as_a_folder(self):
        pip = self.cache('Library', 'Caches', 'pip')
        with mock.patch.object(wipe_finds.shutil, 'which', lambda name: None):
            self.assertIsNone(self.find()[pip].command)

    def test_r6_the_pnpm_store_only_goes_through_pnpm(self):
        store = self.cache('Library', 'pnpm', 'store')
        self.assertEqual(self.find()[store].command[0][:3], ['pnpm', 'store', 'prune'])
        with mock.patch.object(wipe_finds.shutil, 'which', lambda name: None):
            self.assertNotIn(store, self.find())
        self.assertIn('pnpm cannot be run', self.kept[store].why)

    def test_r6_models_maven_profiles_and_app_data_are_never_offered(self):
        for rest in (('.m2', 'repository'), ('.cache', 'huggingface'), ('.cache', 'torch'), ('.cache', 'clip'),
                     ('Library', 'Caches', 'Google', 'Chrome'), ('Library', 'Caches', 'ms-playwright', 'mcp-chrome-ab12'),
                     ('Library', 'Caches', 'deno', 'location_data'), ('Library', 'pnpm', 'global'), ('Library', 'Caches', 'some.app')):
            self.cache(*rest)
        browser = self.cache('Library', 'Caches', 'ms-playwright', 'chromium-1187')
        deps = self.cache('Library', 'Caches', 'deno', 'remote')
        self.assertEqual(set(self.find()), {browser, deps})

    def test_r6_a_cache_stays_while_its_tool_runs(self):
        npx = self.cache('.npm', '_npx')
        pip = self.cache('Library', 'Caches', 'pip')
        self.ps(500, 'npm exec some-server')
        self.assertEqual(set(self.find()), {pip})
        self.assertIn('runs', self.kept[npx].why)

    def test_r6_a_tool_started_after_the_scan_keeps_the_cache(self):
        pip = self.cache('Library', 'Caches', 'pip')
        item = self.find()[pip]
        self.ps(500, '/usr/bin/python3 -m pip install x')
        self.assertIn('runs', item.still())

    def test_r6_a_cache_with_an_open_file_or_named_by_a_process_stays(self):
        pip = self.cache('Library', 'Caches', 'pip')
        brew = self.cache('Library', 'Caches', 'Homebrew', 'downloads')
        yarn = self.cache('Library', 'Caches', 'Yarn')
        self.opened(os.path.join(pip, 'a', 'blob'))
        self.ps(500, f'/usr/bin/tail -f {brew}/a/blob')
        self.ps(501, f'/usr/bin/x YARN_CACHE_FOLDER={yarn}')   # only in its environment
        self.assertEqual(set(self.find()), {yarn})

    def test_r6_no_lsof_answer_keeps_every_cache(self):
        self.cache('Library', 'Caches', 'pip')
        put(self.lsof_file, '')
        self.assertEqual(self.find(), {})

    def test_r5_a_symlinked_cache_is_not_offered_and_its_target_is_left(self):
        put(os.path.join(self.at, 'real', 'downloads', 'x'))
        os.makedirs(self.h('Library', 'Caches'))
        os.symlink(os.path.join(self.at, 'real'), self.h('Library', 'Caches', 'Homebrew'))
        os.symlink(os.path.join(self.at, 'real'), self.h('Library', 'Caches', 'pip'))
        self.assertEqual(self.find(), {})

    def test_r10_a_wipe_keep_marker_keeps_a_cache(self):
        pip = self.cache('Library', 'Caches', 'pip')
        brew = self.cache('Library', 'Caches', 'Homebrew', 'downloads')
        put(os.path.join(pip, 'a', '.wipe-keep'))
        put(self.h('Library', 'Caches', 'Homebrew', '.wipe-keep'))
        self.assertEqual(self.find(), {})
        self.assertNotIn(brew, self.items)


class Installs(Case):
    def app(self, *rest):
        at = self.h(*(rest or ('code', 'app')))
        put(os.path.join(at, 'src', 'index.js'))
        return npm_app(at)

    def venv(self, *rest):
        """A venv as `python -m venv` and pip leave it."""
        at = self.h(*rest)
        put(os.path.join(at, 'requirements.txt'), 'foo')
        venv = os.path.join(at, 'venv')
        put(os.path.join(venv, 'pyvenv.cfg'), 'home = /usr/bin')
        put(os.path.join(venv, '.gitignore'), '*')
        put(os.path.join(venv, 'bin', 'activate'), 'export VIRTUAL_ENV')
        put(os.path.join(venv, 'bin', 'Activate.ps1'))
        os.symlink('/usr/bin/python3', os.path.join(venv, 'bin', 'python3'))
        os.symlink('python3', os.path.join(venv, 'bin', 'python'))
        self.package(venv, 'foo', {'foo/__init__.py': 'a = 1', '../../../bin/foo': '#!python'})
        put(os.path.join(venv, 'lib', 'python3.12', 'site-packages', 'foo', '__pycache__', '__init__.cpython-312.pyc'))
        return venv

    def package(self, venv, name, files):
        site = os.path.join(venv, 'lib', 'python3.12', 'site-packages')
        rows = []
        for rel, text in {**files, f'{name}-1.dist-info/INSTALLER': 'pip'}.items():
            put(os.path.normpath(os.path.join(site, rel)), text)
            digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).decode().rstrip('=')
            rows.append(f'{rel},sha256={digest},{len(text)}')
        put(os.path.join(site, f'{name}-1.dist-info', 'RECORD'), '\n'.join(rows + [f'{name}-1.dist-info/RECORD,,']) + '\n')

    def test_r7_own_work_ordinary_installs_are_offered(self):
        venv, modules = self.venv('code', 'py'), self.app()
        put(os.path.join(modules, '@s', 'b', 'node_modules', 'c', 'i.js'))
        os.makedirs(os.path.join(modules, '.bin'))
        os.symlink('../dep/index.js', os.path.join(modules, '.bin', 'dep'))
        put(os.path.join(modules, '.cache', 'x'))
        put(os.path.join(modules, '.package-lock.json'), {'packages': {
            'node_modules/dep': {}, 'node_modules/@s/b': {}, 'node_modules/@s/b/node_modules/c': {}}})
        self.assertIsNone(wipe_finds.own_work(venv))
        self.assertIsNone(wipe_finds.own_work(modules))
        self.assertEqual(set(self.find()), {venv, modules})

    def test_r7_own_work_in_a_venv_keeps_it_however_new_the_record(self):
        for rel, text in (('lib/python3.12/site-packages/mywork.py', 'hand written'), ('bin/my_deploy.sh', 'mine'),
                          ('lib/python3.12/site-packages/foo/__init__.py', 'patched'), ('notes.txt', 'x')):
            with self.subTest(rel):
                venv = self.venv('code', rel.replace('/', '-'))
                put(os.path.join(venv, rel), text)
                soon = time.time() + 2
                os.utime(os.path.join(venv, 'lib', 'python3.12', 'site-packages', 'foo-1.dist-info', 'RECORD'), (soon, soon))
                self.assertTrue(wipe_finds.own_work(venv))
                self.assertNotIn(venv, self.find())

    def test_r7_own_work_in_node_modules_keeps_it(self):
        for rel in ('my-own-lib/index.js', 'loose.js', '@s/mine/i.js', 'dep/node_modules/mine/i.js', '.bin/script'):
            with self.subTest(rel):
                modules = self.app('code', rel.replace('/', '-'))
                put(os.path.join(modules, rel))
                self.assertTrue(wipe_finds.own_work(modules))
                self.assertNotIn(modules, self.find())

    def test_r7_own_work_pnpm_and_unknown_managers(self):
        modules = self.app()
        os.remove(os.path.join(modules, '.package-lock.json'))
        shutil.rmtree(os.path.join(modules, 'dep'))
        put(os.path.join(modules, '.modules.yaml'))
        put(os.path.join(modules, '.pnpm', 'dep@1', 'node_modules', 'dep', 'index.js'))
        os.symlink('.pnpm/dep@1/node_modules/dep', os.path.join(modules, 'dep'))
        put(os.path.join(modules, '.bin', 'dep'), '#!/bin/sh\nbasedir=$(dirname "$0")\n')
        self.assertIsNone(wipe_finds.own_work(modules))
        put(os.path.join(modules, 'mine', 'a.js'))
        self.assertTrue(wipe_finds.own_work(modules))
        yarn = self.app('code', 'yarn')
        put(os.path.join(yarn, '.yarn-integrity'))
        self.assertTrue(wipe_finds.own_work(yarn))

    def git(self, at, *args):
        import subprocess
        subprocess.run(['git', '-C', at, *args], env=dict(os.environ, **GIT), check=True, capture_output=True)

    def test_r7_a_quiet_projects_install_is_offered(self):
        modules = self.app()
        items = self.find()
        self.assertEqual(set(items), {modules})
        self.assertEqual(items[modules].kind, 'install')
        self.assertIsNone(items[modules].command)
        self.assertGreater(items[modules].size, 0)
        self.assertIsNone(items[modules].still())

    def test_r7_a_recently_edited_project_keeps_its_install(self):
        modules = self.app()
        self.later = 6 * DAY
        self.assertEqual(self.find(), {})
        self.assertIn('changed', self.kept[modules].why)

    def test_r7_an_edit_after_the_scan_is_caught(self):
        modules = self.app()
        item = self.find()[modules]
        soon = time.time() + self.later
        os.utime(self.h('code', 'app', 'src', 'index.js'), (soon, soon))
        self.assertIn('changed', item.still())

    def test_r7_a_change_inside_the_install_after_the_scan_is_caught(self):
        modules = self.app()
        item = self.find()[modules]
        put(os.path.join(modules, 'dep', 'new.js'))
        self.assertTrue(item.still())

    def test_r7_no_manifest_or_no_install_record_keeps(self):
        bare, unrecorded = self.app('code', 'bare'), self.app('code', 'unrecorded')
        os.remove(self.h('code', 'bare', 'package.json'))
        os.remove(os.path.join(unrecorded, '.package-lock.json'))
        self.assertEqual(self.find(), {})

    def test_r7_a_tracked_folder_is_kept(self):
        modules = self.app()
        app = self.h('code', 'app')
        self.git(app, 'init', '-q')
        self.git(app, 'add', '-f', 'node_modules/dep/index.js')
        free = self.app('code', 'free')
        self.assertEqual(set(self.find()), {free})
        self.assertIn('git', self.kept[modules].why)

    def test_r7_an_open_file_or_a_process_keeps(self):
        opened, named, sibling = self.app('code', 'opened'), self.app('code', 'named'), self.app('code', 'sibling')
        free = self.app('code', 'free')
        self.opened(os.path.join(opened, 'dep', 'index.js'))
        self.ps(500, f'node {self.h("code", "named")}/src/index.js')
        self.ps(501, 'node ../sibling/src/index.js')
        self.assertEqual(set(self.find()), {free})

    def test_r7_a_process_started_after_the_scan_is_caught(self):
        modules = self.app()
        item = self.find()[modules]
        self.ps(500, f'node {self.h("code", "app")}/src/index.js')
        self.assertIn('process', item.still())

    def test_r7_a_cq_job_keeps(self):
        self.app()
        free = self.app('code', 'free')
        self.job(self.h('code', 'app'))
        self.assertEqual(set(self.find()), {free})

    def test_r7_a_launch_agent_crontab_or_claude_config_naming_the_project_keeps(self):
        agent, cron, hook, mcp, free = (self.app('code', n) for n in ('agent', 'cron', 'hook', 'mcp', 'free'))
        put(self.h('Library', 'LaunchAgents', 'a.plist'),
            f'<?xml version="1.0"?><plist version="1.0"><dict><key>Program</key><string>{self.h("code", "agent")}/run</string></dict></plist>')
        self.cron = '0 * * * * cd ~/code/cron && ./run\n'
        put(os.path.join(self.cfg, 'settings.json'), {'hooks': {'Stop': [{'hooks': [{'command': '$HOME/code/hook/x.sh'}]}]}})
        put(self.h('.claude.json'), {'projects': {self.h('code', 'free'): {'mcpServers': {'m': {'args': [self.h('code', 'mcp')]}}}}})
        self.assertEqual(set(self.find()), {free})

    def test_r7_an_mcp_json_or_the_desktop_app_config_naming_a_project_keeps(self):
        own, other, desktop, free = (self.app('code', n) for n in ('own', 'other', 'desktop', 'free'))
        # its servers run in its folder, so their paths are relative to it
        put(self.h('code', 'own', '.mcp.json'), {'mcpServers': {'m': {'command': 'node', 'args': ['server.js']}}})
        put(self.h('code', 'free', '.mcp.json'), {'mcpServers': {}})
        put(self.h('code', 'tools', '.mcp.json'), {'mcpServers': {'m': {'command': '../other/run'}}})
        config = self.h('Library', 'Application Support', 'Claude', 'claude_desktop_config.json')
        put(config, {'mcpServers': {'m': {'command': self.h('code', 'desktop', 'run')}},
                     'preferences': {'last': self.h('code', 'free')}})
        self.assertEqual(set(self.find()), {free})
        for modules in (own, other, desktop):
            self.assertIn('names its project', self.kept[modules].why)
        for file in (config, self.h('code', 'tools', '.mcp.json')):
            with self.subTest(file):
                put(file, '{')
                self.assertEqual(self.find(), {})
                put(file, {})

    def test_r7_an_mcp_json_written_after_the_scan_is_caught(self):
        app = self.app()
        item = self.find()[app]
        put(self.h('code', 'app', '.mcp.json'), {'mcpServers': {'m': {'command': 'node'}}})
        self.assertIn('names its project', item.still())

    def test_r7_a_project_named_in_another_spelling_keeps_its_install(self):
        name = unicodedata.normalize('NFC', 'my caf\u00e9')
        app, free = self.app('code', name), self.app('code', 'free')
        other = unicodedata.normalize('NFD', name)
        spellings = {
            'tilde and backslash space': '~/code/my\\ caf\u00e9',
            'quotes around HOME': f'"$HOME"/code/"{name}"',
            'braces and single quotes': f"${{HOME}}/'code'/'{name}'",
            'another unicode form': f'$HOME/code/{other}',
            'another letter case': f'~/Code/{name.upper()}',
        }
        for told, path in spellings.items():
            with self.subTest(told):
                self.cron = f'0 * * * * cd {path} && ./run\n'
                self.assertEqual(set(self.find()), {free})
                self.assertIn('names its project', self.kept[app].why)
        self.cron = ''
        agent = self.h('Library', 'LaunchAgents', 'a.plist')
        with self.subTest('binary plist'):
            os.makedirs(os.path.dirname(agent))
            with open(agent, 'wb') as f:
                plistlib.dump({'ProgramArguments': ['/bin/sh', '-c', f'$HOME/code/{other}/run']}, f, fmt=plistlib.FMT_BINARY)
            self.assertEqual(set(self.find()), {free})
            os.remove(agent)
        with self.subTest('claude config'):
            put(os.path.join(self.cfg, 'settings.json'), {'hooks': {'Stop': [{'hooks': [{'command': self.h('code', name, 'x.sh')}]}]}})
            self.assertEqual(set(self.find()), {free})
        with self.subTest('cq job'):
            os.remove(os.path.join(self.cfg, 'settings.json'))
            self.job(self.home)
            told = os.path.join(self.q, 'j', 'job.json')
            with open(told) as f:
                job = json.load(f)
            put(told, dict(job, then=f'test ~/code/{other}'))
            self.assertEqual(set(self.find()), {free})
        self.assertTrue(os.path.isdir(app))

    def test_r7_what_cannot_be_read_keeps_every_install(self):
        self.app()
        self.cron = None
        self.assertEqual(self.find(), {})
        self.cron = ''
        put(self.h('.claude.json'), '{')
        self.assertEqual(self.find(), {})

    def test_r7_a_project_another_project_links_into_keeps_its_install(self):
        app, lib = self.app('code', 'app'), self.app('code', 'lib')
        os.symlink('../../lib', os.path.join(app, 'lib'))
        put(os.path.join(app, '.package-lock.json'), {'packages': {'node_modules/dep': {}, 'node_modules/lib': {'link': True}}})
        self.assertEqual(set(self.find()), {app})

    def test_r7_a_path_lsof_cannot_print_keeps_its_install(self):
        odd = [self.app('code', name) for name in ('caf\u00e9', 'a^b', 'a\\b')]
        free = self.app('code', 'free')
        self.assertEqual(set(self.find()), {free})
        for modules in odd:
            self.assertIn('lsof', self.kept[modules].why)

    def test_r7_a_link_in_another_letter_case_keeps_the_install(self):
        app, lib = self.app('code', 'app'), self.app('code', 'lib')
        os.symlink('../../LIB', os.path.join(app, 'lib'))
        put(os.path.join(app, '.package-lock.json'), {'packages': {'node_modules/dep': {}, 'node_modules/lib': {'link': True}}})
        self.assertEqual(set(self.find()), {app})

    def test_r7_a_link_in_a_bin_folder_of_home_keeps_the_install_it_points_into(self):
        hidden, plain, free = (self.app('code', n) for n in ('hidden', 'plain', 'free'))
        venv = self.venv('code', 'py')
        for folder, name, target in (
                (('.local', 'bin'), 'a', os.path.join(hidden, 'dep', 'index.js')),
                (('bin',), 'b', os.path.join(plain, 'dep', 'index.js')),
                # it ends outside the project: the first step is what points into the install
                (('.local', 'bin'), 'c', os.path.join(venv, 'bin', 'python'))):
            os.makedirs(self.h(*folder), exist_ok=True)
            os.symlink(target, self.h(*folder, name))
        self.assertEqual(set(self.find()), {free})

    def test_r7_an_install_under_another_kind_of_repo_stays(self):
        free = self.app('code', 'free')
        kept = []
        for kind in ('.hg', '.jj', '.svn', '.bzr'):
            kept.append(self.app('code', kind[1:], 'app'))
            os.makedirs(self.h('code', kind[1:], kind))
        self.assertEqual(set(self.find()), {free})
        for modules in kept:
            self.assertIn('git cannot tell', self.kept[modules].why)

    def test_r7_a_crontab_path_relative_to_home_keeps_its_install(self):
        app, free = self.app('code', 'app'), self.app('code', 'free')
        for line in ('cd code/app && ./run', './Code/app/run.sh', 'cd "code/app"; make', 'run --dir=code/app'):
            with self.subTest(line):
                self.cron = f'0 * * * * {line}\n'
                self.assertEqual(set(self.find()), {free})
        for line in ('cd code/app-two && ./run', '/opt/code/app/run', 'cd othercode/app'):
            with self.subTest(line):
                self.cron = f'0 * * * * {line}\n'
                self.assertEqual(set(self.find()), {app, free})

    def test_r7_only_the_walked_places_and_known_projects(self):
        hidden, library = self.app('.tool', 'app'), self.app('Library', 'x', 'app')
        media = self.app('Movies', 'app')
        cloud = self.app('OneDrive - Personal', 'app')
        plain = self.app('code', 'app')
        self.assertEqual(set(self.find()), {plain})
        self.assertEqual(set(self.find(projects=(self.h('.tool', 'app'),))), {plain, hidden})
        self.assertEqual(set(self.find(here=self.h('.tool', 'app', 'src'))), {plain, hidden})

    def test_r10_cloud_claude_backups_and_wipe_keep_are_never_offered(self):
        cloud = self.app('Library', 'CloudStorage', 'OneDrive-x', 'app')
        claude, backups = self.app('.claude', 'app'), self.app('backups', 'app')
        marked, above = self.app('code', 'marked'), self.app('held', 'app')
        put(os.path.join(marked, 'dep', '.wipe-keep'))
        put(self.h('held', '.wipe-keep'))
        known = tuple(os.path.dirname(p) for p in (cloud, claude, backups))
        self.assertEqual(self.find(projects=known), {})

    def test_r10_documents_synced_by_icloud_stay(self):
        modules = self.app('Documents', 'app')
        self.assertIn(modules, self.find())
        os.makedirs(self.h('Library', 'Mobile Documents', 'com~apple~CloudDocs', 'Documents'))
        self.assertEqual(self.find(projects=(self.h('Documents', 'app'),)), {})

    def test_r5_a_symlinked_install_or_project_is_not_offered(self):
        modules = self.app()
        os.makedirs(self.h('code', 'other'))
        put(self.h('code', 'other', 'package.json'), {})
        put(os.path.join(self.at, 'elsewhere', 'x'))
        os.symlink(os.path.join(self.at, 'elsewhere'), self.h('code', 'other', 'node_modules'))
        os.symlink(self.h('code', 'other'), self.h('code', 'alias'))
        self.assertEqual(set(self.find()), {modules})


class Links(Case):
    def test_r8_an_npm_link_from_an_install_into_a_temp_folder_keeps_it(self):
        scratch = os.path.join(self.temp, 'proj', SID, 'scratchpad')
        lib = os.path.join(scratch, 'mylib')
        kept, free = npm_app(lib), npm_app(os.path.join(scratch, 'free'))
        app = self.h('code', 'app')
        modules = npm_app(app)
        # npm link: the link lies inside the install of a project that is not in a temp folder
        os.symlink(lib, os.path.join(modules, 'mylib'))
        for inside in (modules, self.h('code', 'bad', 'node_modules')):   # one that passes the proof, one that does not
            with self.subTest(inside):
                if inside != modules:
                    os.remove(os.path.join(modules, 'mylib'))
                    os.makedirs(inside)
                    os.symlink(lib, os.path.join(inside, 'mylib'))
                self.find()
                self.assertIn(free, self.items)
                self.assertNotIn(kept, self.items)
                self.assertIn('link', self.kept[kept].why)


class Budgets(Case):
    """R3: a search that runs out of time keeps what it did not prove."""

    def past(self, cut):
        return dict(until=lambda phase: time.monotonic() - 1 if phase == cut else None)

    def test_r3_what_was_not_checked_in_time_is_kept_and_never_offered(self):
        chat = os.path.join(self.temp, 'proj', SID)
        put(os.path.join(chat, 'scratchpad', 'out.txt'))
        blobs = self.h('.npm', '_cacache')
        put(os.path.join(blobs, 'a', 'blob'))
        for phase, path in (('temp', chat), ('cache', blobs)):
            items = self.find(**self.past(phase))
            self.assertNotIn(path, items, phase)
            self.assertEqual(self.kept[path].why, wipe_finds.LATE, phase)

    def test_r3_a_link_sweep_cut_short_offers_no_installs(self):
        installs = []
        for name in ('one', 'two'):
            at = self.h('code', name)
            put(os.path.join(at, 'package.json'), {})
            put(os.path.join(at, 'node_modules', '.package-lock.json'), {'packages': {}})
            installs.append(os.path.join(at, 'node_modules'))
        self.assertLessEqual(set(installs), set(self.find()))
        with mock.patch.object(wipe_finds, 'symlinks', side_effect=cleanup.Late):
            items = self.find()
        for path in installs:
            self.assertNotIn(path, items)
            self.assertEqual(self.kept[path].why, wipe_finds.LATE)

    def test_r3_a_running_chats_folder_is_walked_last_and_costs_the_others_nothing(self):
        live, done = os.path.join(self.temp, 'proj', SID), os.path.join(self.temp, 'proj', OTHER)
        for at in (live, done):
            os.makedirs(os.path.join(at, 'scratchpad'))
        self.chat(SID)
        walked, real = [], wipe_finds.measure

        def measure(path, *args, **kwargs):
            walked.append(path)
            if path == live:   # it is too big for the time there is
                raise cleanup.Late()
            return real(path, *args, **kwargs)
        with mock.patch.object(wipe_finds, 'measure', measure):
            items = self.find()
        self.assertIn(done, items)
        self.assertNotIn(live, items)
        self.assertEqual(self.kept[live].why, 'a running chat uses it')
        self.assertLess(walked.index(done), walked.index(live))


class Temps(Case):
    def folder(self, sid=SID, project='proj'):
        """A chat folder with a loose file, which stays, and an install, which may go. Returns both folders."""
        at = os.path.join(self.temp, project, sid)
        put(os.path.join(at, 'scratchpad', 'out.txt'))
        return at, npm_app(os.path.join(at, 'scratchpad', 'app'))

    def test_r8_only_a_verified_install_goes_and_every_other_file_stays(self):
        at, modules = self.folder()
        numbered, other = self.folder('000000000001', 's')
        pad = os.path.join(at, 'scratchpad')
        for name in ('lancedb/x.lance', 'mongo/c.wt', 'vec/index.faiss', 'dataset.json.gz', 'model.nemo', 'creds.json',
                     'sa-key.json', 'mail.eml', 'ft/adapter_config.json', 'ft/w.safetensors', 'yolo/labels/a.txt', 'run.log',
                     'pgdata/PG_VERSION'):
            put(os.path.join(pad, name))
        items = self.find()
        self.assertEqual(set(items), {modules, other})
        self.assertEqual(items[modules].kind, 'temp')
        self.assertGreater(items[modules].size, 0)
        self.assertIsNone(items[modules].still())
        self.assertIn('stay', self.kept[at].why)
        self.assertIn(numbered, self.kept)

    def test_r8_a_chat_folder_with_no_file_goes_whole(self):
        at = os.path.join(self.temp, 'proj', SID)
        os.makedirs(os.path.join(at, 'scratchpad', 'empty'))
        items = self.find()
        self.assertEqual(set(items), {at})
        self.assertIsNone(items[at].still())
        put(os.path.join(at, 'scratchpad', 'empty', 'note'))
        self.assertTrue(items[at].still())

    def test_r8_an_install_that_fails_the_proof_stays(self):
        _, unlisted = self.folder()
        put(os.path.join(unlisted, 'mine', 'work.js'))
        _, orphan = self.folder(OTHER)
        os.remove(os.path.join(os.path.dirname(orphan), 'package.json'))
        self.assertEqual(self.find(), {})
        self.assertIn(unlisted, self.kept)
        self.assertIn(orphan, self.kept)

    def test_r8_what_is_not_a_chat_folder_is_left(self):
        put(os.path.join(self.temp, 'proj', 'notes', 'x'))
        put(os.path.join(self.temp, 'loose'))
        self.assertEqual(self.find(), {})

    def test_r8_a_running_chat_keeps_its_folder_idle_ones_too(self):
        for status in ('busy', 'idle'):
            with self.subTest(status):
                at, _ = self.folder()
                self.chat(status=status)
                self.assertEqual(self.find(), {})
                self.assertIn('chat', self.kept[at].why)

    def test_r8_a_chat_that_starts_after_the_scan_is_caught(self):
        _, modules = self.folder()
        item = self.find()[modules]
        self.chat(status='idle')
        self.assertIn('chat', item.still())

    def test_r8_a_folder_a_running_chat_names_is_kept(self):
        numbered, _ = self.folder('000000000001', 's')
        self.chat(sid=OTHER, names=f'{numbered}/scratchpad/x')
        self.assertEqual(self.find(), {})

    def test_r8_a_chat_that_cannot_be_told_counts_as_running(self):
        _, modules = self.folder()
        self.ps(500, 'claude', age='00:00')   # no session record, and started after every file was made
        self.working(500, self.at)            # in a folder that is not this temp folder's project
        time.sleep(1.1)
        self.assertEqual(set(self.find()), {modules})
        put(os.path.join(self.temp, 'proj', SID, 'scratchpad', 'out.txt'))
        self.rows[-1] = '500 1 10:00 S claude'   # ten minutes old, so the folder changed after its start
        put(self.ps_file, '\n'.join(self.rows) + '\n')
        self.assertEqual(self.find(), {})

    def working(self, pid, cwd):
        put(self.lsof_file, f'p{pid}\nfcwd\nn{cwd}\n')

    def unrecorded(self, cwd):
        """(chat folder, its install) of the project of `cwd`, of another one and a numbered one, all older than a claude
        with no record."""
        made = [self.folder(sid, project) for project, sid in (
            (re.sub('[^a-zA-Z0-9]', '-', cwd)[:200] + ('-1a2b' if len(cwd) > 200 else ''), SID),
            ('proj', OTHER), ('s', '000000000001'))]
        time.sleep(1.1)
        return made

    def test_r8_a_claude_with_no_record_keeps_its_project_and_numbered_folders(self):
        for told, cwd in (('short', self.h('code', 'My.app')), ('long name, cut with a hash', self.h('code', 'a' * 220))):
            with self.subTest(told):
                mine, other, numbered = self.unrecorded(cwd)
                self.ps(500, 'claude', age='00:00')
                self.working(500, cwd)
                self.assertEqual(set(self.find()), {other[1]})
                self.assertIn('chat', self.kept[mine[0]].why)
                self.assertIn('chat', self.kept[numbered[0]].why)
                shutil.rmtree(self.temp)
                del self.rows[1:]

    def test_r8_a_claude_with_no_record_and_no_sure_folder_keeps_every_temp_folder(self):
        for told, cwd in (('lsof tells none', None), ('not ascii', self.h('caf\u00e9')), ('escaped by lsof', self.h('caf\\xc3\\xa9'))):
            with self.subTest(told):
                self.unrecorded(self.h('code'))
                self.ps(500, 'claude -p hello', age='00:00')
                if cwd:
                    self.working(500, cwd)
                self.assertEqual(self.find(), {})
                del self.rows[1:]

    def test_r8_a_claude_with_no_record_started_after_the_scan_is_caught(self):
        mine, other, numbered = self.unrecorded(self.h('code'))
        items = self.find()
        self.ps(500, 'claude', age='00:00')
        self.working(500, self.h('code'))
        with mock.patch.object(cleanup.time, 'monotonic', lambda at=time.monotonic(): at + 60):
            self.assertIn('chat', items[mine[1]].still())
            self.assertIn('chat', items[numbered[1]].still())
            self.assertIsNone(items[other[1]].still())

    def test_r8_an_empty_process_table_keeps_everything(self):
        self.folder()
        put(self.ps_file, '')
        self.assertEqual(self.find(), {})

    def test_r8_nothing_changed_for_6_hours(self):
        self.folder()
        self.later = 5 * HOUR
        self.assertEqual(self.find(), {})
        self.later = 7 * HOUR
        self.assertEqual(len(self.find()), 1)

    def test_r8_a_file_changed_after_the_scan_is_caught(self):
        _, modules = self.folder()
        item = self.find()[modules]
        put(os.path.join(modules, 'dep', 'index.js'), 'longer than before')
        self.assertTrue(item.still())

    def test_r8_an_install_in_a_repo_of_any_kind_stays(self):
        at, free = self.folder()
        pad = os.path.join(at, 'scratchpad')
        for kind in ('.git', '.hg', '.jj', '.svn', '.bzr'):
            npm_app(os.path.join(pad, kind[1:], 'app'))
            put(os.path.join(pad, kind[1:], kind, 'config'))
        npm_app(os.path.join(pad, 'bare.git', 'app'))
        for name in ('HEAD', 'objects/x', 'refs/y'):
            put(os.path.join(pad, 'bare.git', name))
        self.assertEqual(set(self.find()), {free})

    def test_r8_an_open_file_keeps_its_install(self):
        _, modules = self.folder()
        self.opened(os.path.join(modules, 'dep', 'index.js'))
        self.assertEqual(self.find(), {})

    def test_r8_a_process_working_in_the_folder_keeps_it(self):
        (at, _), (_, free) = self.folder(), self.folder(OTHER)
        self.opened(os.path.join(at, 'scratchpad'), fd='cwd')
        self.assertEqual(set(self.find()), {free})

    def test_r8_a_cq_job_keeps_the_folder(self):
        (at, _), (_, free) = self.folder(), self.folder(OTHER)
        self.job(os.path.join(at, 'scratchpad'))
        self.assertEqual(set(self.find()), {free})

    def test_r8_what_a_link_from_outside_points_at_stays(self):
        at, modules = self.folder()
        app = os.path.dirname(modules)
        put(os.path.join(app, 'src', 'data'))
        os.makedirs(self.h('code'))
        for told, target in (('into the install', os.path.join(modules, 'dep')), ('into its project', os.path.join(app, 'src')),
                             ('in another letter case', os.path.join(app.upper(), 'SRC')), ('at a folder around it', at)):
            with self.subTest(told):
                os.symlink(target, self.h('code', 'link'))
                self.assertEqual(self.find(), {})
                self.assertIn('link', self.kept[modules].why)
                os.remove(self.h('code', 'link'))

    def test_r8_a_path_lsof_cannot_print_is_never_offered(self):
        at, free = self.folder()
        odd = [npm_app(os.path.join(at, 'scratchpad', name)) for name in ('caf\u00e9', 'a^b')]
        self.assertEqual(set(self.find()), {free})
        for path in odd:
            self.assertIn('lsof', self.kept[path].why)

    def test_r8_an_open_file_lsof_cannot_print_keeps_the_install_around_it(self):
        _, modules = self.folder()
        put(os.path.join(modules, 'dep', 'caf\u00e9.log'))
        item = self.find()[modules]
        self.opened(os.path.join(modules, 'dep', 'caf\\xc3\\xa9.log'))
        with mock.patch.object(cleanup.time, 'monotonic', lambda now=time.monotonic(): now + 60):
            self.assertIn('open', item.still())
        self.assertEqual(self.find(), {})

    def test_r5_a_symlink_is_never_followed_or_offered_by_itself(self):
        real = put(os.path.join(self.at, 'real', SID, 'x'))
        os.makedirs(os.path.join(self.temp, 'proj'))
        os.symlink(os.path.dirname(real), os.path.join(self.temp, 'proj', SID))
        os.symlink(os.path.join(self.at, 'real'), os.path.join(self.temp, 'linked'))
        self.assertEqual(self.find(), {})

    def test_r10_a_wipe_keep_marker_keeps_the_folder(self):
        at = self.folder()
        put(os.path.join(self.temp, 'proj', '.wipe-keep'))
        self.assertEqual(self.find(), {})


if __name__ == '__main__':
    unittest.main()
