"""The installer, the eval graders and the smoke wiring."""
import json, os, re, shutil, stat, subprocess, sys, tempfile, time, unittest, unittest.mock
from testkit import HERE, TMP, data, pre, ROOT, shown, guard, burst, project, pause


@unittest.skipUnless(os.path.isdir(os.path.join(ROOT, 'skills', 'third-party')), 'needs the repo, not an installed copy')
class Installer(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(dir=TMP)
        self.cfg = os.path.join(self.base, 'cfg')
        self.bin = os.path.join(self.base, 'bin')
        for d in (self.cfg, self.bin, os.path.join(self.base, 'home')):
            os.makedirs(d)
        self.fake('')
        self.env = dict(os.environ, HOME=os.path.join(self.base, 'home'), PATH=self.bin + os.pathsep + os.environ['PATH'])

    def fake(self, body):
        path = os.path.join(self.bin, 'claude')
        with open(path, 'w') as f:
            f.write(f'#!{sys.executable}\nimport os, signal, sys, time\n{body}\n')
        os.chmod(path, 0o755)

    def install(self, *args):
        return subprocess.run([sys.executable, os.path.join(ROOT, 'harness', 'install.py'), '--config-dir', self.cfg,
                               *args], env=self.env, capture_output=True, text=True, timeout=120)

    def put(self, rel, text):
        path = os.path.join(self.cfg, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        return path

    def files(self):
        return {os.path.relpath(os.path.join(d, f), self.cfg): open(os.path.join(d, f)).read()
                for d, _, names in os.walk(self.cfg) for f in names
                if not os.path.relpath(d, self.cfg).startswith('backups')}

    def settings_now(self, **change):
        path = os.path.join(self.cfg, 'settings.json')
        with open(path) as f:
            s = json.load(f)
        if change:
            s = {k: v for k, v in {**s, **change}.items() if v is not None}
            with open(path, 'w') as f:
                json.dump(s, f)
        return s

    def test_no_installed_agent_holds_a_placeholder(self):
        r = self.install('--skip-plugins')
        self.assertEqual(r.returncode, 0, r.stderr)
        files = {f: t for f, t in self.files().items() if f.startswith('agents' + os.sep)}
        self.assertTrue(files)
        self.assertEqual([f for f, t in files.items() if '{{' in t], [])

    def test_the_closed_lid_helpers_files_are_installed(self):
        r = self.install('--skip-plugins')
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ('claude-awake.sh', 'local.claude-awake.plist', 'install.sh', 'uninstall.sh'):
            with self.subTest(name), open(os.path.join(ROOT, 'harness', 'lid', name)) as shipped:
                self.assertEqual(self.files().get(os.path.join('harness', 'lid', name)), shipped.read())

    def test_a_rerun_keeps_what_the_user_set_since(self):
        self.put('settings.json', '{"autoCompactWindow": 250000}')
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.assertEqual(self.settings_now()['autoCompactWindow'], 433000)
        mine = {'type': 'command', 'command': 'my-line'}
        for window, line in ((300000, mine), (250000, None), (None, mine)):
            self.settings_now(autoCompactWindow=window, statusLine=line)
            self.assertEqual(self.install('--skip-plugins').returncode, 0)
            s = self.settings_now()
            self.assertEqual((s.get('autoCompactWindow'), s.get('statusLine')), (window, line))
        self.settings_now(autoCompactWindow=300000)
        self.assertEqual(self.install('--uninstall').returncode, 0)
        self.assertEqual(self.settings_now(), {'autoCompactWindow': 300000, 'statusLine': mine})

    def test_an_update_removes_the_old_cleanup_files_and_no_other(self):
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        names = ('offer', 'wipe_finds', 'test_offer', 'test_wipe_finds')
        old = [self.put(f'harness/guard/{name}.py', 'installed by an earlier version') for name in names]
        mine = [self.put(rel, 'MINE') for rel in ('harness/guard/mine.py', 'guard/cleanup.py')]
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.assertEqual([p for p in old if os.path.exists(p)], [])
        self.assertEqual([p for p in mine if not os.path.exists(p)], [])
        for name in ('wipe.py', 'wipe_kinds.py', 'wipe_copies.py'):
            self.assertTrue(os.path.isfile(os.path.join(self.cfg, 'harness', 'guard', name)), name)

    def test_every_module_an_installed_guard_file_imports_is_installed(self):
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import install, ast
        tests = [f for f in os.listdir(HERE) if f.startswith('test_') and f.endswith('.py')]
        files = [f for f in install.GUARD_FILES if f == 'cq' or f.endswith('.py')] + tests
        missing = {f for f in files if f not in install.GUARD_FILES}
        for file in files:
            with open(os.path.join(HERE, file)) as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):   # an import inside a function counts too
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                    [node.module] if isinstance(node, ast.ImportFrom) and node.module else []
                for name in (n.split('.')[0] + '.py' for n in names):
                    if os.path.isfile(os.path.join(HERE, name)) and name not in install.GUARD_FILES:
                        missing.add(name)
        self.assertEqual(missing - {'smoke.py'}, set())   # only class Smoke imports it, which runs in the repo alone

    def test_the_installed_installer_has_every_file_it_reads_and_installs_again(self):
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.assertIn(os.path.join('harness', 'cheap-agent.md'), self.files())
        ours = {f for f in os.listdir(HERE) if f.startswith('test') and f.endswith('.py')}   # the runner, testkit, test files
        self.assertEqual(ours - set(os.listdir(os.path.join(self.cfg, 'harness', 'guard'))), set())
        again = subprocess.run([sys.executable, os.path.join(self.cfg, 'harness', 'install.py'), '--config-dir',
                                os.path.join(self.base, 'second'), '--skip-plugins'], env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(again.returncode, 0, again.stderr)

    def test_an_older_install_moves_to_the_new_window(self):
        self.put('settings.json', '{"model": "x"}\n')
        before = self.files()
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        path = os.path.join(self.cfg, 'harness', 'manifest.json')
        with open(path) as f:
            m = json.load(f)
        del m['window_set']
        with open(path, 'w') as f:
            json.dump(m, f)
        self.settings_now(autoCompactWindow=400000)
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.assertEqual(self.settings_now()['autoCompactWindow'], 433000)
        self.assertEqual(self.install('--uninstall').returncode, 0)
        self.assertEqual(self.files(), before)

    def test_install_turns_idle_compaction_off_and_uninstall_restores_it(self):
        for before in (True, None):  # set to true by the user, or absent
            self.put('settings.json', json.dumps({} if before is None else {'idleCompaction': before}))
            self.assertEqual(self.install('--skip-plugins').returncode, 0)
            self.assertIs(self.settings_now()['idleCompaction'], False)
            self.assertEqual(self.install('--skip-plugins').returncode, 0)  # a rerun keeps the first record
            self.assertIs(self.settings_now()['idleCompaction'], False)
            self.settings_now(model='x')  # so uninstall restores key by key, not the original bytes
            self.assertEqual(self.install('--uninstall').returncode, 0)
            self.assertEqual(self.settings_now().get('idleCompaction'), before)

    def test_idle_compaction_turned_back_on_by_the_user_is_kept(self):
        self.put('settings.json', '{}')
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.settings_now(idleCompaction=True)
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.assertIs(self.settings_now()['idleCompaction'], True)
        self.assertEqual(self.install('--uninstall').returncode, 0)
        self.assertIs(self.settings_now()['idleCompaction'], True)

    def test_a_rerun_leaves_the_users_return_to_the_old_idle_value(self):
        for before in (True, None):  # the value from before the install is also what the user goes back to
            self.put('settings.json', json.dumps({} if before is None else {'idleCompaction': before}))
            self.assertEqual(self.install('--skip-plugins').returncode, 0)
            self.settings_now(idleCompaction=before)  # None takes the key out
            self.assertEqual(self.install('--skip-plugins').returncode, 0)
            self.assertEqual(self.settings_now().get('idleCompaction'), before)
            self.assertEqual(self.install('--uninstall').returncode, 0)

    def test_an_install_made_before_idle_compaction_gets_it_on_the_next_run(self):
        self.put('settings.json', '{}')
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        path = os.path.join(self.cfg, 'harness', 'manifest.json')
        with open(path) as f:
            m = json.load(f)
        m['settings_prev'].pop('idleCompaction', None)
        m.pop('idle_set', None)
        with open(path, 'w') as f:
            json.dump(m, f)
        self.settings_now(idleCompaction=None)
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.assertIs(self.settings_now()['idleCompaction'], False)

    def test_linked_settings_stay_linked_and_private(self):
        dots = os.path.join(self.base, 'dotfiles')
        os.makedirs(dots)
        for name, text in (('settings.json', '{"env": {"KEY": "secret"}}\n'), ('CLAUDE.md', 'mine\n')):
            with open(os.path.join(dots, name), 'w') as f:
                f.write(text)
            os.chmod(os.path.join(dots, name), 0o600)
            os.symlink(os.path.join(dots, name), os.path.join(self.cfg, name))
        for args, has in ((('--skip-plugins',), True), (('--uninstall',), False)):
            self.assertEqual(self.install(*args).returncode, 0)
            for name, ours in (('settings.json', 'route.py'), ('CLAUDE.md', 'coding-harness:begin')):
                self.assertTrue(os.path.islink(os.path.join(self.cfg, name)))
                target = os.path.join(dots, name)
                with open(target) as f:
                    self.assertEqual(ours in f.read(), has, name)
                self.assertEqual(stat.S_IMODE(os.stat(target).st_mode), 0o600)
            self.assertEqual(sorted(os.listdir(dots)), ['CLAUDE.md', 'settings.json'])

    def test_interrupted_first_install_can_still_restore(self):
        self.put('skills/adversarial-verify/SKILL.md', 'USER ORIGINAL')
        self.put('agents/worker-sonnet.md', 'USER AGENT')
        self.put('settings.json', '{"model": "x"}\n')
        before = self.files()
        self.fake('os.kill(os.getppid(), signal.SIGINT); time.sleep(5)')
        first = self.install()
        self.assertEqual(first.returncode, 130, first.stderr)
        self.assertIn('interrupted', first.stdout)
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.fake('')   # uninstall asks claude to remove the plugin that was being installed
        self.assertEqual(self.install('--uninstall').returncode, 0)
        self.assertEqual(self.files(), before)

    def test_interrupted_uninstall_rerun_keeps_restored_files(self):
        self.put('skills/adversarial-verify/SKILL.md', 'USER ORIGINAL')
        self.put('agents/worker-sonnet.md', 'USER AGENT')
        hook = {'hooks': [{'type': 'command', 'command': 'python3 "%s"' % os.path.join(self.cfg, 'guard', 'guard.py')}]}
        with open(os.path.join(HERE, 'guard.py')) as f:
            self.put('guard/guard.py', f.read())
        self.put('settings.json', json.dumps({'model': 'x', 'hooks': {'PreToolUse': [hook]}}) + '\n')
        before = self.files()
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import install
        from unittest import mock
        real = install.shutil.rmtree
        def stop_at_the_end(path, *a, **k):   # the last step: everything before it has been put back
            if path == os.path.join(self.cfg, 'harness'):
                raise KeyboardInterrupt
            real(path, *a, **k)
        with mock.patch.object(install, 'log', lambda *_: None), mock.patch.dict(os.environ, PATH=self.env['PATH']):
            for fail_at in ('strip_our_hooks', 'rmtree'):
                patch = (mock.patch.object(install, 'strip_our_hooks', side_effect=KeyboardInterrupt)
                         if fail_at == 'strip_our_hooks' else mock.patch.object(install.shutil, 'rmtree', stop_at_the_end))
                with patch, self.assertRaises(KeyboardInterrupt):
                    install.uninstall(self.cfg)
            install.uninstall(self.cfg)
        self.assertEqual(self.files(), before)

    def test_older_hand_installed_hooks_are_unregistered_and_restored_on_uninstall(self):
        g = os.path.join(self.cfg, 'guard')
        cmd = lambda name: f'python3 "{os.path.join(g, name)}"'
        for name in ('route.py', 'wrapup.py', 'mine.py'):  # older scripts: their first docstring line differs from ours
            self.put(f'guard/{name}', f'#!/usr/bin/env python3\n"""An older {name}."""\n')
        self.put('guard/wrapup.md', '## Wrap-up\n')
        unrelated = [{'hooks': [{'type': 'command', 'command': cmd('mine.py')}]},
                     {'hooks': [{'type': 'command', 'command': f'cat "{os.path.join(self.cfg, "notes.md")}"'}]}]
        old = [{'matcher': 'Agent|Task', 'hooks': [{'type': 'command', 'command': cmd('route.py')}]}]
        hooks = {'PreToolUse': old + unrelated[:1], 'Stop': [{'hooks': [{'type': 'command', 'command': cmd('wrapup.py')}]}],
                 'SessionStart': [{'hooks': [{'type': 'command', 'command': f'cat "{os.path.join(g, "wrapup.md")}"'}]},
                                  unrelated[1]]}
        self.put('settings.json', json.dumps({'model': 'x', 'hooks': hooks}, indent=2) + '\n')
        before = self.files()
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        after = json.load(open(os.path.join(self.cfg, 'settings.json')))['hooks']
        commands = [h['command'] for groups in after.values() for grp in groups for h in grp['hooks']]
        self.assertFalse([c for c in commands if os.path.join(g, 'wrapup') in c or os.path.join(g, 'route.py') in c], commands)
        self.assertIn(cmd('mine.py'), commands)  # a script of the user's own stays
        self.assertIn(f'cat "{os.path.join(self.cfg, "notes.md")}"', commands)
        for name in ('route.py', 'wrapup.py', 'mine.py', 'wrapup.md'):
            self.assertTrue(os.path.exists(os.path.join(g, name)), name)  # nothing deleted
        self.assertEqual(self.install('--uninstall').returncode, 0)
        self.assertEqual(self.files(), before)

    def test_r1_an_interrupt_hook_is_added_beside_the_users_and_uninstall_removes_it(self):
        mine = {'hooks': [{'type': 'command', 'command': 'my-interrupt'}]}
        self.put('settings.json', json.dumps({'hooks': {'Interrupt': [mine]}}) + '\n')
        for _ in range(2):   # a rerun adds no second one
            self.assertEqual(self.install('--skip-plugins').returncode, 0)
            groups = self.settings_now()['hooks']['Interrupt']
            self.assertEqual((groups[0], len(groups)), (mine, 2), groups)
            self.assertIn('awake.py', groups[1]['hooks'][0]['command'])
        self.settings_now(model='x')   # so uninstall takes the hooks out one by one
        self.assertEqual(self.install('--uninstall').returncode, 0)
        self.assertEqual(self.settings_now()['hooks'], {'Interrupt': [mine]})

    def test_r9_a_prompt_hook_is_added_beside_the_users_and_uninstall_removes_it(self):
        mine = {'hooks': [{'type': 'command', 'command': 'my-prompt'}]}
        self.put('settings.json', json.dumps({'hooks': {'UserPromptSubmit': [mine]}}) + '\n')
        for _ in range(2):   # a rerun adds no second one
            self.assertEqual(self.install('--skip-plugins').returncode, 0)
            groups = self.settings_now()['hooks']['UserPromptSubmit']
            self.assertEqual((groups[0], json.dumps(groups).count('awake.py')), (mine, 1), groups)
        self.settings_now(model='x')   # so uninstall takes the hooks out one by one
        self.assertEqual(self.install('--uninstall').returncode, 0)
        self.assertEqual(self.settings_now()['hooks'], {'UserPromptSubmit': [mine]})

    def test_r9_the_tool_hooks_are_added_beside_the_users_and_uninstall_removes_them(self):
        mine = {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'my-tool'}]}
        events = ('PostToolUse', 'PostToolUseFailure')
        self.put('settings.json', json.dumps({'hooks': {event: [mine] for event in events}}) + '\n')
        for _ in range(2):   # a rerun adds no second one
            self.assertEqual(self.install('--skip-plugins').returncode, 0)
            for event in events:
                groups = self.settings_now()['hooks'][event]
                self.assertEqual((groups[0], json.dumps(groups).count('awake_tool.py')), (mine, 1), groups)
                own, = [h for group in groups for h in group['hooks'] if 'awake_tool.py' in h['command']]
                self.assertTrue(own['async'])   # the chat never waits for it
                self.assertTrue(os.path.exists(own['command'].split('"')[3]), own)
        self.settings_now(model='x')   # so uninstall takes the hooks out one by one
        self.assertEqual(self.install('--uninstall').returncode, 0)
        self.assertEqual(self.settings_now()['hooks'], {event: [mine] for event in events})

    def in_process(self, *steps):
        """Run install/uninstall steps in this process; a step is (function, patch or None)."""
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import install
        from unittest import mock
        with mock.patch.object(install, 'log', lambda *_: None), mock.patch.dict(os.environ, PATH=self.env['PATH']):
            for step, patch in steps:
                if patch is None:
                    step(install)
                    continue
                with patch(install), self.assertRaises(KeyboardInterrupt):
                    step(install)

    def stop_when(self, attr, name):
        """A patch that raises KeyboardInterrupt the first time install.<attr> is given a path ending in `name`."""
        from unittest import mock
        def patch(install):
            obj, fn = (install.os, 'replace') if attr == 'replace' else (install, attr)
            real = getattr(obj, fn)
            def stop(*a, **k):
                if str(a[-1] if attr == 'replace' else a[0]).endswith(name):
                    raise KeyboardInterrupt
                return real(*a, **k)
            return mock.patch.object(obj, fn, stop)
        return patch

    def test_a_first_install_stopped_after_the_settings_still_uninstalls(self):
        for before in (None, '{"autoCompactWindow": 250000}'):
            if before:
                self.put('settings.json', before)
            def stop(install):
                real = install.write_json
                def write(path, *a):
                    real(path, *a)
                    if path.endswith('settings.json'):
                        raise KeyboardInterrupt
                return unittest.mock.patch.object(install, 'write_json', write)
            self.in_process((lambda i: i.Install(self.cfg, True).steps(), stop))
            self.assertEqual(self.settings_now()['autoCompactWindow'], 433000)
            self.in_process((lambda i: i.uninstall(self.cfg), None))
            left = self.files().get('settings.json')
            self.assertEqual(left and json.loads(left), before and json.loads(before))

    def test_a_first_install_stopped_before_the_settings_is_finished_by_a_rerun(self):
        self.put('settings.json', '{"autoCompactWindow": 250000}')
        run = lambda i: i.Install(self.cfg, True).steps()
        self.in_process((run, self.stop_when('write_json', 'settings.json')))
        self.assertEqual(self.settings_now()['autoCompactWindow'], 250000)
        self.in_process((run, None))
        self.assertEqual(self.settings_now()['autoCompactWindow'], 433000)
        self.settings_now(autoCompactWindow=300000)
        self.in_process((run, None), (lambda i: i.uninstall(self.cfg), None))
        self.assertEqual(self.settings_now()['autoCompactWindow'], 300000)

    def test_a_window_set_by_the_user_after_a_stopped_install_is_kept(self):
        run = lambda i: i.Install(self.cfg, True).steps()
        self.in_process((run, self.stop_when('write_json', 'settings.json')))
        self.put('settings.json', '{"autoCompactWindow": 300000}')
        self.in_process((run, None), (lambda i: i.uninstall(self.cfg), None))
        self.assertEqual(self.settings_now(), {'autoCompactWindow': 300000})

    def test_a_manifest_without_the_planned_window_keeps_the_users_later_value(self):
        self.in_process((lambda i: i.Install(self.cfg, True).steps(), None))
        path = os.path.join(self.cfg, 'harness', 'manifest.json')
        with open(path) as f:
            manifest = json.load(f)
        del manifest['window_next']   # as the version before wrote it
        with open(path, 'w') as f:
            json.dump(manifest, f)
        self.settings_now(autoCompactWindow=400000)
        self.in_process((lambda i: i.uninstall(self.cfg), None))
        self.assertEqual(self.settings_now(), {'autoCompactWindow': 400000})

    def test_copies_of_a_private_file_are_never_readable_by_others(self):
        path = self.put('settings.json', '{"env": {"KEY": "x"}}')
        os.chmod(path, 0o600)
        seen = []
        def check(install):
            modes = {}
            copy = shutil.copyfileobj
            def copying(src, dst, *a):
                modes[dst.name] = stat.S_IMODE(os.fstat(dst.fileno()).st_mode)
                return copy(src, dst, *a)
            with unittest.mock.patch.object(shutil, 'copyfileobj', copying), \
                    unittest.mock.patch.object(shutil, '_USE_CP_SENDFILE', False, create=True), \
                    unittest.mock.patch.object(shutil, '_HAS_FCOPYFILE', False, create=True):
                install.Install(self.cfg, True).steps()
                install.uninstall(self.cfg)
            seen.extend(m for name, m in modes.items() if 'settings.json' in str(name))
        old = os.umask(0o022)
        try:
            self.in_process((check, None))
        finally:
            os.umask(old)
        self.assertEqual(seen, [0o600, 0o600])   # the backup, then the original put back
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_uninstall_resumes_paused_runs(self):
        for broken in (False, True):
            self.assertEqual(self.install('--skip-plugins').returncode, 0)
            state = os.path.join(self.cfg, 'harness', 'guard', 'state')
            os.makedirs(state, exist_ok=True)
            with open(os.path.join(state, 'paused.json'), 'w') as f:
                json.dump([{'pid': 99999991, 'start': time.time() - 60}], f)
            ps = self.put('ps', 'not a process list\n' if broken else '99999991 01:00 claude -p go\n')
            kills = []
            with unittest.mock.patch.object(burst.os, 'kill', lambda pid, sig: kills.append((pid, sig.name))), \
                    unittest.mock.patch.dict(os.environ, CLAUDE_GUARD_PS=self.base if broken else ps):
                self.in_process((lambda i: i.uninstall(self.cfg), None))
            self.assertEqual(kills, [] if broken else [(99999991, 'SIGCONT')])
            self.assertFalse(os.path.exists(os.path.join(self.cfg, 'harness')))

    def test_interrupted_settings_write_does_not_double_restored_hooks(self):
        with open(os.path.join(HERE, 'guard.py')) as f:
            path = self.put('guard/guard.py', f.read())
        self.put('settings.json', json.dumps({'hooks': {'PreToolUse': [
            {'hooks': [{'type': 'command', 'command': f'python3 "{path}"'}]}]}}) + '\n')
        before = self.files()
        install_ = lambda i: i.Install(self.cfg, True).steps()
        self.in_process((install_, self.stop_when('write_json', 'settings.json')), (install_, None),
                        (lambda i: i.uninstall(self.cfg), None))
        self.assertEqual(self.files(), before)

    def test_interrupted_claude_md_write_keeps_the_users_text(self):
        self.put('CLAUDE.md', 'MY OWN RULES\n')
        before = self.files()
        uninstall = lambda i: i.uninstall(self.cfg)
        stop = self.stop_when('replace', 'CLAUDE.md')
        self.in_process((lambda i: i.Install(self.cfg, True).steps(), None), (uninstall, stop))
        with open(os.path.join(self.cfg, 'CLAUDE.md')) as f:
            self.assertIn('MY OWN RULES', f.read())
        self.in_process((uninstall, None))
        self.assertEqual(self.files(), before)
        with open(os.path.join(self.cfg, 'CLAUDE.md'), 'a') as f:   # the file now differs from the backup
            f.write('ADDED LATER\n')
        self.in_process((lambda i: i.Install(self.cfg, True).steps(), None), (uninstall, stop))
        with open(os.path.join(self.cfg, 'CLAUDE.md')) as f:
            self.assertIn('ADDED LATER', f.read())

    def test_uninstall_stopped_after_the_settings_write_does_not_double_hooks(self):
        with open(os.path.join(HERE, 'wrapup.py')) as f:
            path = self.put('guard/wrapup.py', f.read())
        mine = {'type': 'command', 'command': f'python3 "{path}"'}
        self.put('settings.json', json.dumps({'hooks': {'Stop': [   # a group that is split, so settings are rewritten
            {'hooks': [mine, {'type': 'command', 'command': 'echo hi'}]}]}}) + '\n')
        from unittest import mock
        def after_settings(install):   # settings.json written, manifest not yet saved
            real, wrote = install.write_json, []
            def write(target, data):
                if wrote and target.endswith('manifest.json'):
                    raise KeyboardInterrupt
                real(target, data)
                if target.endswith('settings.json'):
                    wrote.append(target)
            return mock.patch.object(install, 'write_json', write)
        self.in_process((lambda i: i.Install(self.cfg, True).steps(), None),
                        (lambda i: i.uninstall(self.cfg), after_settings), (lambda i: i.uninstall(self.cfg), None))
        with open(os.path.join(self.cfg, 'settings.json')) as f:
            stop = json.load(f)['hooks']['Stop']
        self.assertEqual(sorted(h['command'] for g in stop for h in g['hooks']), sorted(['echo hi', mine['command']]))

    def test_uninstall_rerun_leaves_a_restored_claude_md_byte_for_byte(self):
        self.put('CLAUDE.md', 'MY OWN RULES\n')
        before = self.files()
        from unittest import mock
        def at_the_end(install):   # CLAUDE.md is already put back when the harness folder is removed
            real = install.shutil.rmtree
            def rmtree(path, *a, **k):
                if path == os.path.join(self.cfg, 'harness'):
                    raise KeyboardInterrupt
                real(path, *a, **k)
            return mock.patch.object(install.shutil, 'rmtree', rmtree)
        self.in_process((lambda i: i.Install(self.cfg, True).steps(), None),
                        (lambda i: i.uninstall(self.cfg), at_the_end),
                        (lambda i: i.uninstall(self.cfg), None))
        self.assertEqual(self.files(), before)

    def test_refuses_a_harness_folder_it_did_not_make(self):
        mine = self.put('harness/notes.md', 'MINE')   # uninstall deletes <config>/harness, so never adopt one
        result = self.install('--skip-plugins')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('not made by this installer', result.stderr)
        self.assertEqual(open(mine).read(), 'MINE')
        self.assertFalse(os.path.exists(os.path.join(self.cfg, 'harness', 'manifest.json')))

    def test_uninstall_keeps_queued_jobs(self):
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.put('harness/guard/queue/train/result.txt', 'job output')
        out = self.install('--uninstall')
        self.assertIn('queued jobs kept', out.stdout)
        kept = [os.path.join(d, f) for d, _, fs in os.walk(os.path.join(self.cfg, 'backups')) for f in fs
                if f == 'result.txt']
        self.assertEqual(len(kept), 1)
        self.assertFalse(os.path.exists(os.path.join(self.cfg, 'harness')))

    def test_plugin_timeout_does_not_stop_the_install(self):
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import install
        from unittest import mock
        def slow(args, **kw):
            raise subprocess.TimeoutExpired(args, 600)
        with mock.patch.object(install.subprocess, 'run', slow), mock.patch.dict(os.environ, PATH=self.env['PATH']), \
                mock.patch.object(install, 'log', lambda *_: None):
            install.Install(self.cfg, False).run()
            self.assertTrue(os.path.exists(os.path.join(self.cfg, 'CLAUDE.md')))
            install.uninstall(self.cfg)
        self.assertEqual(self.files(), {})

    def test_hooks_of_a_hand_installed_copy_are_not_doubled(self):
        hooks = {'PreToolUse': [], 'Stop': []}
        for event, name in (('PreToolUse', 'guard.py'), ('PreToolUse', 'route.py'), ('Stop', 'wrapup.py')):
            with open(os.path.join(HERE, name)) as f:
                path = self.put(f'guard/{name}', f.read())
            hooks[event].append({'hooks': [{'type': 'command', 'command': f'/usr/bin/python3 {path}'}]})
        mine = self.put('guard/context.py', '"""A script of my own."""\n')
        hooks['PreToolUse'].insert(1, {'hooks': [{'type': 'command', 'command': f'python3 "{mine}"'}]})
        self.put('settings.json', json.dumps({'hooks': hooks}, indent=4) + '\n')
        before = self.files()
        for _ in range(2):
            self.assertEqual(self.install('--skip-plugins').returncode, 0)
        with open(os.path.join(self.cfg, 'settings.json')) as f:
            text = f.read()
        for name in ('guard.py', 'route.py', 'wrapup.py'):
            self.assertNotIn(os.path.join(self.cfg, 'guard', name), text)
        self.assertIn(mine, text)
        self.assertEqual(self.install('--uninstall').returncode, 0)
        self.assertEqual(self.files(), before)

    @unittest.skipUnless(sys.platform == 'darwin', 'launchd is macOS only')
    def test_load_hint_only_when_this_scheduler_is_not_loaded(self):
        fake = os.path.join(self.bin, 'launchctl')
        mine = os.path.join(self.cfg, 'harness', 'guard', 'cq')
        for body, shown in (('exit 113', True),                        # not loaded
                            (f"echo '\t\t\"{mine}\";'", False),        # loaded, runs this queue
                            ("echo '\t\t\"/elsewhere/cq\";'", True)):  # loaded for another config dir
            with open(fake, 'w') as f:
                f.write(f'#!/bin/sh\n{body}\n')
            os.chmod(fake, 0o755)
            out = self.install('--skip-plugins').stdout
            self.assertIn('Done.', out)
            self.assertEqual('launchctl load' in out, shown, body)

    @unittest.skipUnless(sys.platform == 'darwin', 'launchd is macOS only')
    def test_load_hint_is_shown_when_launchctl_cannot_run(self):
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import install
        from unittest import mock
        real, said = install.subprocess.run, []
        def missing(args, **kw):
            if args[0] == 'launchctl':
                raise FileNotFoundError('launchctl')
            return real(args, **kw)
        with mock.patch.object(install.subprocess, 'run', missing), mock.patch.dict(os.environ, PATH=self.env['PATH']), \
                mock.patch.object(install, 'log', said.append):
            install.Install(self.cfg, True).run()
        self.assertIn('launchctl load', '\n'.join(said))

    def test_unload_hint_only_for_this_config_dir(self):
        plist = os.path.join(self.base, 'home', 'Library', 'LaunchAgents', 'local.claude-queue.plist')
        os.makedirs(os.path.dirname(plist))
        for target, shown in (('/elsewhere', False), (os.path.join(self.cfg, 'harness', 'guard', 'cq'), True)):
            with open(plist, 'w') as f:
                f.write(f'<string>{target}</string>')
            self.install('--skip-plugins')
            out = self.install('--uninstall').stdout
            self.assertEqual('launchctl unload' in out, shown and sys.platform == 'darwin', target)

    def plist_env(self, cfg, *args):
        """The scheduler plist's environment, as the installer wrote it for this config dir (HOME is the scratch one)."""
        import plistlib
        self.assertEqual(self.install('--skip-plugins', *args).returncode, 0)
        with open(os.path.join(cfg, 'harness', 'launchd', 'local.claude-queue.plist'), 'rb') as f:
            return plistlib.load(f)['EnvironmentVariables']

    def test_the_plist_names_the_config_dir_only_when_it_is_not_the_default(self):
        home_cfg = os.path.join(self.base, 'home', '.claude')
        os.makedirs(home_cfg)
        for given in (home_cfg, home_cfg + '/'):   # the default folder, however it is written
            self.cfg = given
            self.assertNotIn('CLAUDE_CONFIG_DIR', self.plist_env(home_cfg), given)
            self.assertIn('PATH', self.plist_env(home_cfg))
        other = os.path.join(self.base, 'other')
        os.makedirs(other)
        self.cfg = other
        self.assertEqual(self.plist_env(other)['CLAUDE_CONFIG_DIR'], other)

    def test_plugin_commands_get_no_config_dir_for_the_default_folder(self):
        log = os.path.join(self.base, 'env.log')
        self.fake(f'open({log!r}, "a").write(repr(os.environ.get("CLAUDE_CONFIG_DIR")) + "\\n")')
        self.env['CLAUDE_CONFIG_DIR'] = '/stale'   # a parent's setting must not reach a child for the default folder
        home_cfg = os.path.join(self.base, 'home', '.claude')
        other = os.path.join(self.base, 'other')
        for cfg, want in ((home_cfg, None), (other, other)):
            os.makedirs(cfg)
            self.cfg = cfg
            for args in ((), ('--uninstall',)):   # the install runs `claude plugin` commands, and so does the uninstall
                open(log, 'w').close()
                result = self.install(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                with open(log) as f:
                    seen = f.read().split()
                self.assertTrue(seen, args)
                self.assertEqual(set(seen), {repr(want)}, (cfg, args))

    def test_hooks_for_the_main_tool_limit_and_project_files(self):
        self.install('--skip-plugins')
        with open(os.path.join(self.cfg, 'settings.json')) as f:
            hooks = json.load(f)['hooks']
        for group, last in ((hooks['SessionStart'][1], "project.py'"), (hooks['SessionStart'][2], '--waiting')):
            self.assertNotIn('matcher', group)  # every source, so a resumed chat is current
            self.assertTrue(group['hooks'][0]['command'].replace('"', "'").rstrip().endswith(last), group)
        route_groups = [g for g in hooks['PreToolUse'] if 'route.py' in json.dumps(g)]
        self.assertEqual([g['matcher'] for g in route_groups], ['*'])
        self.assertTrue(os.path.exists(os.path.join(self.cfg, 'harness', 'rules', 'routing.md')))
        for name in ('SKILL.md', 'writing.md'):
            self.assertTrue(os.path.exists(os.path.join(self.cfg, 'skills', 'save', name)))
        self.assertTrue(os.path.exists(os.path.join(self.cfg, 'skills', 'test-driven-development', 'LICENSE')))

    def test_compact_yes_has_time_to_save_and_automatic_compaction_never_waits(self):
        settings = os.path.join(self.cfg, 'settings.json')
        theirs = {'hooks': [{'type': 'command', 'command': 'echo theirs'}]}
        with open(settings, 'w') as f:
            json.dump({'hooks': {'PreCompact': [theirs]}}, f)
        self.install('--skip-plugins')

        def ours():
            with open(settings) as f:
                groups = json.load(f)['hooks']['PreCompact']
            self.assertIn(theirs, groups)
            return [(g.get('matcher'), h['timeout'], h.get('onFailure')) for g in groups for h in g['hooks'] if 'project.py' in h['command']]
        wanted = [('manual', 120, 'block'), ('auto', 15, None)]
        self.assertEqual(ours(), wanted)
        with open(settings) as f:
            data = json.load(f)
        auto = data['hooks']['PreCompact'][-1]  # what the version before wired: one entry for both
        data['hooks']['PreCompact'] = [theirs, {'hooks': auto['hooks']}]
        with open(settings, 'w') as f:
            json.dump(data, f)
        self.install('--skip-plugins')
        self.assertEqual(ours(), wanted)
        self.install('--uninstall')
        with open(settings) as f:
            self.assertEqual(json.load(f)['hooks'], {'PreCompact': [theirs]})

    def test_a_plugin_dropped_from_the_list_is_uninstalled(self):
        log = os.path.join(self.base, 'calls')
        self.fake(f'open({log!r}, "a").write(" ".join(sys.argv[1:]) + "\\n")')
        self.install()
        with open(os.path.join(self.cfg, 'harness', 'manifest.json')) as f:
            m = json.load(f)
        m['plugins_added'].append('superpowers@claude-plugins-official')  # added by an earlier version
        with open(os.path.join(self.cfg, 'harness', 'manifest.json'), 'w') as f:
            json.dump(m, f)
        self.install()
        with open(log) as f:
            self.assertIn('plugin uninstall superpowers@claude-plugins-official --scope user', f.read())
        with open(os.path.join(self.cfg, 'harness', 'manifest.json')) as f:
            self.assertNotIn('superpowers@claude-plugins-official', json.load(f)['plugins_added'])

    def test_only_the_main_chats_own_skills_keep_their_description(self):
        self.install('--skip-plugins')
        with open(os.path.join(self.cfg, 'settings.json')) as f:
            shown = json.load(f)['skillOverrides']
        self.assertEqual(shown['fix-issue'], 'name-only')
        for name in ('quick', 'think', 'heavy', 'override', 'agentview', 'pause', 'unpause', 'handsoff', 'handson'):
            self.assertEqual(shown[name], 'name-only', name)
        for name in ('brainstorming', 'save', 'grilling', 'light'):
            self.assertNotIn(name, shown)

    def test_light_is_installed_and_the_main_chat_rules_send_small_work_to_it(self):
        self.install('--skip-plugins')
        with open(os.path.join(self.cfg, 'skills', 'light', 'SKILL.md')) as f:
            front = f.read().split('---')[1]
        self.assertIn('name: light', front)
        self.assertNotIn('disable-model-invocation', front)  # the main chat loads it by itself
        with open(os.path.join(self.cfg, 'harness', 'rules', 'main.md')) as f:
            rules = f.read()
        self.assertIn('small or medium feature, fix or refactor: load `light`', rules)
        self.assertIn('Any other task but a save or `/adr` goes to one `orchestrator`', rules)
        self.assertIn('Load only `light`', rules)

    def test_main_skills_are_exactly_four(self):
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import install
        self.assertEqual(install.MAIN_SKILLS, {'save', 'brainstorming', 'grilling', 'light'})

    def test_vercel_worker_is_installed_with_its_own_vercel_server(self):
        self.install('--skip-plugins')
        text = self.agents()['vercel-worker']
        front = text.split('---')[1]
        self.assertIn('model: sonnet', front)
        self.assertRegex(front, r'(?m)^tools: .*\bmcp__vercel__\*')
        self.assertRegex(front, r'(?ms)^mcpServers:\n  - vercel:\n      type: http\n      url: https://mcp\.vercel\.com$')
        self.assertEqual(self.cards('vercel-worker'), '')
        for name, other in self.agents().items():  # only this agent loads the server, so the main chat never pays for it
            if name != 'vercel-worker':
                self.assertNotIn('mcp__vercel', other, name)
                self.assertNotIn('mcpServers', other, name)

    # The skills each plugin in plugins.json brings, for faking an install of all of them.
    PLUGIN_SKILLS = {'frontend-design': ['frontend-design'], 'playwright': [], 'context7': [],
                     'differential-review': ['differential-review'],
                     'static-analysis': ['semgrep', 'codeql', 'sarif-parsing']}

    def full_install(self):
        """This repo's skills and every listed plugin, under a home path as long as a real one can be."""
        self.cfg = os.path.join(self.base, 'home', 'firstname.lastname-contractor', 'work', '.claude')
        with open(os.path.join(ROOT, 'harness', 'plugins.json')) as f:
            ids = [p['id'] for p in json.load(f)['plugins']]
        self.assertEqual({i.split('@')[0] for i in ids}, set(self.PLUGIN_SKILLS))
        installed = {}
        for pid in ids:
            name, market = pid.split('@')
            rel = f'plugins/cache/{market}/{name}/1.10.2'
            self.put(f'{rel}/plugin.json', '{}')
            for skill in self.PLUGIN_SKILLS[name]:
                self.put(f'{rel}/skills/{skill}/SKILL.md', skill)
            installed[pid] = [{'installPath': os.path.join(self.cfg, rel)}]
        self.put('plugins/installed_plugins.json', json.dumps({'plugins': installed}))
        self.put('settings.json', json.dumps({'enabledPlugins': {pid: True for pid in ids}}))
        out = self.install('--skip-plugins')
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn('left out', out.stdout)  # every card has its skill

    def test_the_install_copies_plugin_skills_into_the_library(self):
        self.full_install()
        lib = os.path.join(self.cfg, 'harness', 'skill-library')
        for group, skill in [('frontend-design', 'frontend-design'), ('trailofbits', 'differential-review'),
                             ('trailofbits', 'semgrep')]:
            self.assertTrue(os.path.exists(os.path.join(lib, group, skill, 'SKILL.md')), (group, skill))

    def test_the_library_is_empty_when_no_plugin_is_installed_even_with_a_skills_folder_in_the_cwd(self):
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import menus
        here = os.path.join(self.base, 'here')
        os.makedirs(os.path.join(here, 'skills', 'x'))
        with open(os.path.join(here, 'skills', 'x', 'SKILL.md'), 'w') as f:
            f.write('x')
        before = os.getcwd()
        os.chdir(here)
        try:
            self.assertEqual(menus.build_library(self.cfg), {})
        finally:
            os.chdir(before)
        self.assertFalse(os.path.exists(menus.library_dir(self.cfg)))

    def agents(self):
        out = {}
        for name in os.listdir(os.path.join(self.cfg, 'agents')):
            with open(os.path.join(self.cfg, 'agents', name)) as f:
                out[name[:-3]] = f.read()
        return out

    def cards(self, agent):
        """The skill cards the hook adds when this agent starts."""
        out = subprocess.run([sys.executable, os.path.join(self.cfg, 'harness', 'guard', 'context.py')], text=True,
                             input=json.dumps({'hook_event_name': 'SubagentStart', 'agent_type': agent}), capture_output=True)
        text = json.loads(out.stdout)['hookSpecificOutput']['additionalContext'] if out.stdout else ''
        return text.partition('## Skill cards')[2]

    def test_every_skill_has_one_card_and_each_worker_gets_only_its_own(self):
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import install, menus
        self.full_install()
        names = [s[0] for s in menus.SKILLS]
        self.assertEqual(len(names), len(set(names)))
        plugin_skills = {s for skills in self.PLUGIN_SKILLS.values() for s in skills}
        typed_only = {'quick', 'think', 'heavy', 'override', 'agentview', 'pause', 'unpause', 'handsoff', 'handson', 'adr', 'wipe'}  # the user types these; no worker opens them, so no card
        self.assertEqual(set(names), set(install.repo_skills()) - install.MAIN_SKILLS - typed_only | plugin_skills)
        agents = self.agents()
        for name, when, fits, workers in menus.SKILLS:
            self.assertTrue(workers.split(), name)
            self.assertLessEqual(set(workers.split()), set(agents) - {menus.ROUTER}, name)
            for word in re.findall(r'\b\w+(?:-\w+)+', fits):
                self.assertIn(word, names, f'the card of {name}')
        given = {a: self.cards(a) for a in agents}
        for agent, text in given.items():
            self.assertNotIn('Skill cards', agents[agent])
            got = re.findall(r'^- \*\*([\w-]+)\*\*(?: \(`(.*?)`\))?: Use when ', text, flags=re.M)
            want = names if agent == menus.ROUTER else [s[0] for s in menus.SKILLS if agent in s[3].split()]
            self.assertEqual([name for name, _ in got], want, agent)
            for name, path in got:
                path = path.replace('~', os.path.join(self.base, 'home')) or os.path.join(self.cfg, 'skills', name, 'SKILL.md')
                self.assertTrue(os.path.exists(path.replace('/*/', '/1.10.2/')), path)
        out = subprocess.run([sys.executable, os.path.join(self.cfg, 'harness', 'menus.py')], capture_output=True,
                             text=True, env=dict(os.environ, CLAUDE_CONFIG_DIR=self.cfg,
                                                 HOME=os.path.join(self.base, 'home')))
        self.assertEqual((out.returncode, out.stderr), (0, ''))
        self.assertEqual((self.agents(), {a: self.cards(a) for a in agents}), (agents, given))  # run by hand: the same

    def test_a_smaller_install_gets_no_card_for_a_missing_skill(self):
        self.install('--skip-plugins')
        self.put('harness/skills-index.md', 'old')  # left by an earlier version
        self.assertIn('semgrep', self.install('--skip-plugins').stdout)
        self.assertFalse(os.path.exists(os.path.join(self.cfg, 'harness', 'skills-index.md')))
        self.assertNotIn('**semgrep**', self.cards('security-worker') + self.cards('orchestrator'))
        self.assertIn('**verification-before-completion**: Use when', self.cards('security-worker'))
        self.assertEqual(self.cards('worker-haiku'), '')

    def test_what_a_hook_adds_stays_under_claude_codes_limit(self):
        """Over 10,000 characters, the agent gets a 2,000 character preview instead of its rules."""
        self.full_install()
        root = os.path.join(self.base, 'home', 'firstname.lastname-contractor', 'work', 'projects', 'a-long-project-name')
        for name, limit in project.LIMITS.items():
            path, head = os.path.join(root, name), f'# T\n\n{project.MARKERS[name]}\n\n'
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w') as f:
                f.write(head + 'x ' * ((limit - len(head)) // 2 - 10) + '\n' + 'x' * 2000)  # cut, so it says so too
        hooks = os.path.join(self.cfg, 'harness', 'guard')
        env = {k: v for k, v in os.environ.items() if k not in ('CLAUDE_UNATTENDED', 'CLAUDE_PROJECT_DIR')}
        env['CLAUDE_GUARD_STATE'] = tempfile.mkdtemp(dir=self.base)
        subprocess.run([sys.executable, os.path.join(hooks, 'project.py'), '--trust', root], env=env, check=True,
                       capture_output=True)

        def added(script, **data):
            out = subprocess.run([sys.executable, os.path.join(hooks, script)], input=json.dumps(dict(data, cwd=root)),
                                 env=env, capture_output=True, text=True).stdout
            return json.loads(out)['hookSpecificOutput']['additionalContext'] if out else ''

        sizes = {a: len(added('context.py', hook_event_name='SubagentStart', agent_type=a))
                 for a in list(self.agents()) + ['general-purpose']}
        sizes['main chat, rules'] = len(added('context.py', hook_event_name='SessionStart', source='startup'))
        sizes['main chat, project files'] = len(added('project.py', hook_event_name='SessionStart', source='compact'))
        self.assertEqual([a for a, n in sizes.items() if not n], ['Explore', 'web-researcher'])
        self.assertGreater(sizes['main chat, project files'], 8400)  # both files loaded, at their limits
        self.assertEqual({a: n for a, n in sizes.items() if n >= 10000}, {})
        if os.environ.get("SHOW_SIZES"):
            print('\n' + '\n'.join(f'{n:6,}  {a}' for a, n in sorted(sizes.items(), key=lambda x: -x[1])))

    def test_an_apps_worker_is_told_where_the_file_skills_are_when_the_library_has_them(self):
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import menus
        cfg = tempfile.mkdtemp(dir=TMP)
        menus.regenerate(cfg, [])
        card = os.path.join(cfg, 'harness', 'cards', 'general-purpose.md')
        self.assertFalse(os.path.exists(card))  # no document skills on this machine
        os.makedirs(os.path.join(cfg, 'harness', 'skill-library', 'anthropic-skills', 'pdf'))
        menus.regenerate(cfg, [])
        with open(card) as f:
            self.assertEqual(f.read(), '- File skills (pdf, docx, xlsx, pptx, docs): '
                             f'{menus.shown(cfg)}/harness/skill-library/anthropic-skills/<name>/SKILL.md. Skip if missing.\n')

    def test_the_skill_list_in_the_docs_is_current(self):
        sys.path.insert(0, os.path.join(ROOT, 'harness'))
        import skills_doc
        with open(os.path.join(ROOT, 'docs', 'SKILLS.md')) as f:
            self.assertEqual(f.read(), skills_doc.text())

    def test_what_is_no_longer_shipped_is_retired_and_the_users_file_comes_back(self):
        self.put('agents/cheap-agent.md', 'mine')
        self.install('--skip-plugins')
        manifest = os.path.join(self.cfg, 'harness', 'manifest.json')
        with open(manifest) as f:
            m = json.load(f)
        agent = os.path.join(self.cfg, 'agents', 'cheap-agent.md')  # as an earlier version left them
        kept = os.path.join(m['backup_dir'], 'replaced', 'agents', 'cheap-agent.md')
        os.makedirs(os.path.dirname(kept), exist_ok=True)
        shutil.move(agent, kept)
        self.put('agents/cheap-agent.md', 'ours')
        self.put('skills/dispatching-parallel-agents/SKILL.md', 'ours')
        m['agents'].append('cheap-agent')
        m['skills'].append('dispatching-parallel-agents')
        m['overrides_added'].append('dispatching-parallel-agents')
        settings = os.path.join(self.cfg, 'settings.json')
        with open(settings) as f:
            s = json.load(f)
        s['skillOverrides'].update({'dispatching-parallel-agents': 'name-only', 'my-skill': 'name-only'})
        with open(settings, 'w') as f:
            json.dump(s, f)
        m['replaced'][agent] = kept
        with open(manifest, 'w') as f:
            json.dump(m, f)
        self.install('--skip-plugins')
        with open(agent) as f:
            self.assertEqual(f.read(), 'mine')
        self.assertFalse(os.path.exists(os.path.join(self.cfg, 'skills', 'dispatching-parallel-agents')))
        with open(settings) as f:
            overrides = json.load(f)['skillOverrides']
        self.assertNotIn('dispatching-parallel-agents', overrides)
        self.assertEqual(overrides['my-skill'], 'name-only')  # the user's own
        with open(manifest) as f:
            m = json.load(f)
        self.assertNotIn('cheap-agent', m['agents'])
        self.assertNotIn(agent, m['replaced'])

    def test_documented_worker_count(self):
        workers = [f for f in os.listdir(os.path.join(ROOT, 'agents'))
                   if f.endswith('.md') and f != 'orchestrator.md']
        with open(os.path.join(ROOT, 'docs', 'HARNESS.md')) as f:
            self.assertIn(f'{len(workers)} workers, the orchestrator', f.read())

    def test_main_rules_replace_the_old_file_and_the_launcher_is_gone(self):
        self.install('--skip-plugins')
        h = os.path.join(self.cfg, 'harness')
        for rel in ('rules/orchestrator.md', 'bin/claude-orchestrator'):  # left by an earlier version
            self.put(os.path.join('harness', rel), 'old')
        self.install('--skip-plugins')
        self.assertTrue(os.path.exists(os.path.join(h, 'rules', 'main.md')))
        for rel in ('rules/orchestrator.md', 'bin/claude-orchestrator'):
            self.assertFalse(os.path.exists(os.path.join(h, rel)), rel)
        with open(os.path.join(self.cfg, 'settings.json')) as f:
            hooks = json.load(f)['hooks']
        for event in ('SubagentStart', 'SubagentStop'):
            self.assertIn('route.py', json.dumps(hooks[event]), event)
        self.assertIn('route.py', json.dumps(hooks['UserPromptSubmit']))  # /quick
        self.assertIn('autosave.py', json.dumps(hooks['UserPromptSubmit']))  # a save reminder at every prompt
        for event in ('PostToolUse', 'Stop'):
            self.assertIn('autosave.py', json.dumps(hooks[event]), event)

    def test_agentview_is_installed_with_its_command(self):
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        guard = os.path.join(self.cfg, 'harness', 'guard')
        self.assertTrue(os.path.exists(os.path.join(guard, 'agentview.py')))
        skill = os.path.join(self.cfg, 'skills', 'agentview', 'SKILL.md')
        with open(skill) as f:
            text = f.read()
        self.assertIn('disable-model-invocation: true', text)   # only the user types it
        # the fallback injection reaches the installed script from the skill folder: cfg/skills/agentview -> cfg/harness/guard
        self.assertIn('${CLAUDE_SKILL_DIR}/../../harness/guard/agentview.py', text)
        self.assertTrue(os.path.exists(os.path.join(os.path.dirname(skill), '..', '..', 'harness', 'guard', 'agentview.py')))
        self.assertIn('route.py', json.dumps(self.settings_now()['hooks']['UserPromptSubmit']))   # the hook that answers it

    def test_pause_is_installed_with_its_commands_and_a_hook_that_outlasts_it(self):
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.assertTrue(os.path.exists(os.path.join(self.cfg, 'harness', 'guard', 'pause.py')))
        for name in ('pause', 'unpause'):
            with open(os.path.join(self.cfg, 'skills', name, 'SKILL.md')) as f:
                text = f.read()
            self.assertIn('disable-model-invocation: true', text)
            if name == 'pause':   # nothing a model or a skill load can run sets the flag
                self.assertNotIn('!`', text)
                self.assertNotIn('pause.py', text)
            else:
                self.assertIn('${CLAUDE_SKILL_DIR}/../../harness/guard/pause.py" --unpause', text)
        groups = self.settings_now()['hooks']['PreToolUse']
        held = [(g['matcher'], h) for g in groups for h in g['hooks'] if 'pause.py' in h['command']]
        self.assertEqual([m for m, _ in held], ['*'])
        self.assertGreater(held[0][1]['timeout'], pause.LAPSE + 600)   # R6: the hook outlasts the longest hold
        others = [h['timeout'] for g in groups for h in g['hooks'] if 'pause.py' not in h['command']]
        self.assertEqual(set(others), {15})   # the router and the rest keep their short timeout
        self.assertEqual(self.install('--uninstall').returncode, 0)
        path = os.path.join(self.cfg, 'settings.json')
        self.assertNotIn('pause.py', open(path).read() if os.path.exists(path) else '')

    def test_hands_level_is_installed_with_its_commands_and_removed(self):
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.assertTrue(os.path.exists(os.path.join(self.cfg, 'harness', 'guard', 'handslevel.py')))
        for name in ('handsoff', 'handson'):
            with open(os.path.join(self.cfg, 'skills', name, 'SKILL.md')) as f:
                self.assertIn('disable-model-invocation: true', f.read())
            self.assertEqual(self.settings_now()['skillOverrides'][name], 'name-only')
        hooks = self.settings_now()['hooks']
        for event in ('UserPromptSubmit', 'SubagentStart'):
            self.assertIn('route.py', json.dumps(hooks[event]), event)
        compact = [g for g in hooks['SessionStart'] if 'route.py' in json.dumps(g)]
        self.assertEqual([g.get('matcher') for g in compact], ['compact'])   # a compacted subagent hears the level again
        with open(os.path.join(self.cfg, 'harness', 'guard', 'state', 'handslevel-s'), 'w'):
            pass
        self.assertEqual(self.install('--uninstall').returncode, 0)
        for rel in ('harness', 'skills/handsoff', 'skills/handson', 'settings.json'):
            self.assertFalse(os.path.exists(os.path.join(self.cfg, rel)), rel)

    def test_the_edit_lock_is_wired_and_removed(self):
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.assertTrue(os.path.exists(os.path.join(self.cfg, 'harness', 'guard', 'lock.py')))
        hooks = self.settings_now()['hooks']
        pre = [g for g in hooks['PreToolUse'] if 'lock.py' in json.dumps(g)]
        self.assertEqual([set(g['matcher'].split('|')) for g in pre], [{'Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'Bash'}])
        for event in ('Stop', 'SessionEnd', 'SubagentStop'):
            self.assertIn('lock.py', json.dumps(hooks[event]), event)
        self.assertEqual(self.install('--uninstall').returncode, 0)
        path = os.path.join(self.cfg, 'settings.json')
        self.assertNotIn('lock.py', open(path).read() if os.path.exists(path) else '')

    def test_the_push_guard_is_wired_and_removed(self):
        self.assertEqual(self.install('--skip-plugins').returncode, 0)
        self.assertTrue(os.path.exists(os.path.join(self.cfg, 'harness', 'guard', 'pushguard.py')))
        pre = [g for g in self.settings_now()['hooks']['PreToolUse'] if 'pushguard.py' in json.dumps(g)]
        self.assertEqual([(g['matcher'], [h['timeout'] for h in g['hooks']]) for g in pre], [('Bash', [15])])
        self.assertEqual(self.install('--uninstall').returncode, 0)
        path = os.path.join(self.cfg, 'settings.json')
        self.assertNotIn('pushguard.py', open(path).read() if os.path.exists(path) else '')

    def test_main_session_window_is_400k_and_documented(self):
        out = self.install('--skip-plugins')
        self.assertIn('autoCompactWindow 433000', out.stdout)  # it compacts about 33,000 below
        with open(os.path.join(self.cfg, 'settings.json')) as f:
            self.assertEqual(json.load(f)['autoCompactWindow'], 433000)
        with open(os.path.join(ROOT, 'docs', 'HARNESS.md')) as f:
            doc = f.read()
        self.assertIn('main session compacts at 400k', doc)
        self.assertNotIn('250k', doc)


@unittest.skipUnless(os.path.isdir(os.path.join(ROOT, 'skills', 'third-party')), 'needs the repo, not an installed copy')
class SpawnEvalGrader(unittest.TestCase):
    """The spawn-count eval's grader, on made-up transcripts (the eval itself costs usage and is not run here)."""

    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, 'harness', 'rules', 'evals'))
        import run_spawn_eval
        self.ev = run_spawn_eval
        self.cases = {c['id']: c['spawn_check'] for c in json.load(open(os.path.join(ROOT, 'harness', 'rules', 'evals', 'evals.json')))['evals']}

    def line(self, msg, kinds, parent=None, ids=None):
        content = [{'type': 'tool_use', 'name': 'Agent', 'id': (ids or {}).get(k, f'{msg}-{n}'), 'input': {'subagent_type': k}}
                   for n, k in enumerate(kinds)]
        return json.dumps({'type': 'assistant', 'parent_tool_use_id': parent, 'message': {'id': msg, 'content': content}})

    def calls(self, *messages):
        return self.ev.agent_calls([self.line(f'm{n}', kinds) for n, kinds in enumerate(messages)])

    def test_two_features_go_to_two_orchestrators_in_one_message(self):
        self.assertTrue(self.ev.grade(self.cases[2], self.calls(['orchestrator'] * 2))[0])
        self.assertFalse(self.ev.grade(self.cases[2], self.calls(['orchestrator'], ['orchestrator']))[0])
        self.assertFalse(self.ev.grade(self.cases[2], self.calls(['worker-sonnet'] * 2))[0])
        self.assertFalse(self.ev.grade(self.cases[2], [])[0])

    def test_one_step_goes_to_one_worker(self):
        for case in (1, 3):
            self.assertTrue(self.ev.grade(self.cases[case], self.calls(['worker-haiku']))[0], case)
            self.assertFalse(self.ev.grade(self.cases[case], [])[0], case)  # main cannot edit files itself
            self.assertFalse(self.ev.grade(self.cases[case], self.calls(['orchestrator']))[0], case)
            self.assertFalse(self.ev.grade(self.cases[case], self.calls(['worker-sonnet'] * 2))[0], case)

    def test_vague_job_asks_or_sends_one_orchestrator(self):
        self.assertTrue(self.ev.grade(self.cases[4], [])[0])
        self.assertTrue(self.ev.grade(self.cases[4], self.calls(['orchestrator']))[0])
        self.assertFalse(self.ev.grade(self.cases[4], self.calls(['worker-sonnet']))[0])

    def test_loop_counts_reviews_under_the_orchestrator(self):
        lines = [self.line('m1', ['orchestrator'], ids={'orchestrator': 'orch'})]
        lines += [self.line(f'o{n}', ['review-worker'], parent='orch') for n in range(3)]
        self.assertTrue(self.ev.grade(self.cases[5], self.ev.agent_calls(lines))[0])
        lines += [self.line(f'p{n}', ['review-worker'], parent='orch') for n in range(6)]
        self.assertFalse(self.ev.grade(self.cases[5], self.ev.agent_calls(lines))[0])

    def test_research_allows_one_verifier(self):
        lines = [self.line('m1', ['research-worker']), self.line('m2', ['review-worker'])]
        self.assertTrue(self.ev.grade(self.cases[6], self.ev.agent_calls(lines))[0])
        lines.append(self.line('m3', ['web-researcher']))
        self.assertFalse(self.ev.grade(self.cases[6], self.ev.agent_calls(lines))[0])


@unittest.skipUnless(os.path.isdir(os.path.join(ROOT, 'skills', 'third-party')), 'needs the repo, not an installed copy')
class BuildEval(unittest.TestCase):
    """Where run_build_eval.py keeps its runs. No model is started: each run here only writes a file."""

    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, 'harness', 'rules', 'evals'))
        import run_build_eval
        self.ev, self.out = run_build_eval, tempfile.mkdtemp(dir=TMP)
        for name, value in (('RUNS', {}), ('COSTS', {}), ('ARGS', run_build_eval.argparse.Namespace(out=self.out, grade=False))):
            patch = unittest.mock.patch.object(run_build_eval, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def make(self, out):
        self.ev.put(out, 'made.txt', 'x')

    def test_a_folder_that_was_there_is_not_deleted_or_written_into(self):
        os.makedirs(os.path.join(self.out, 'build'))
        self.ev.put(os.path.join(self.out, 'build'), 'mine.txt', 'work')
        with self.assertRaises(FileExistsError):
            self.ev.shared('build', self.make)
        self.assertEqual(os.listdir(os.path.join(self.out, 'build')), ['mine.txt'])

    def test_a_run_gets_a_new_folder_that_grade_finds(self):
        made = self.ev.shared('sort', self.make)
        self.assertEqual(sorted(os.listdir(made)), ['made.txt', 'project'])
        self.ev.RUNS.clear()
        self.ev.ARGS.grade = True
        self.assertEqual(self.ev.shared('sort', self.fail), made)
        self.assertEqual(sorted(os.listdir(made)), ['made.txt', 'project'])


@unittest.skipUnless(os.path.isdir(os.path.join(ROOT, 'skills', 'third-party')), 'needs the repo, not an installed copy')
class Smoke(unittest.TestCase):
    """smoke.py with a stand-in `claude`: it makes the calls its prompt lists and runs the scratch project's own hooks on
    them, so the planted state and the installed hooks are real and no model is called (R15 to R17)."""

    STANDIN = """
import json, os, re, subprocess, sys
FLAW, SEEN = %r, %r
args = sys.argv[1:]
with open(SEEN, 'a') as f:
    f.write(json.dumps({'args': args, 'env': sorted(os.environ), 'tools_all': os.environ.get('CLAUDE_MAIN_TOOLS')}) + '\\n')
with open('.claude/settings.json') as f:
    HOOKS = {} if FLAW == 'nohooks' else json.load(f)['hooks']
count = [0]

def emit(**line):
    print(json.dumps(line), flush=True)

def hooks(event, tool, payload):
    said = []
    for group in HOOKS.get(event, []):
        if group.get('matcher', '*') != '*' and not re.search(group['matcher'], tool):
            continue
        for h in group['hooks']:
            r = subprocess.run(h['command'], shell=True, input=json.dumps(payload), capture_output=True, text=True)
            out = json.loads(r.stdout).get('hookSpecificOutput', {}) if r.stdout.strip() else {}
            if out.get('permissionDecision') in ('deny', 'ask'):
                said.append((out['permissionDecision'] != 'deny', out['permissionDecisionReason']))
    return sorted(said)

def run(prompt, parent):
    last = None
    for name, raw in re.findall(r'(?m)^\\d+\\. (\\w+) (\\{.*\\})$', prompt):
        count[0] += 1
        use, tool_input = 'call%%d' %% count[0], json.loads(raw)
        emit(type='assistant', parent_tool_use_id=parent,
             message={'content': [{'type': 'tool_use', 'id': use, 'name': name, 'input': tool_input}]})
        payload = {'hook_event_name': 'PreToolUse', 'tool_name': name, 'tool_input': tool_input, 'session_id': 'standin',
                   'cwd': os.getcwd()}
        if parent:
            payload.update(agent_id='a' + parent, agent_type='smoke')
        said = hooks('PreToolUse', name, payload)
        if said:
            text, error = said[0][1], True
        elif name == 'Bash':
            r = subprocess.run(tool_input['command'], shell=True, capture_output=True, text=True)
            text, error = r.stdout + r.stderr, r.returncode != 0
        elif name == 'Write':
            with open(tool_input['file_path'], 'w') as f:
                f.write(tool_input['content'])
            text, error = 'written', False
        else:
            hooks('SubagentStart', 'smoke', {'hook_event_name': 'SubagentStart', 'session_id': 'standin'})
            text, error = run(tool_input['prompt'], use) or tool_input['prompt'], False
        emit(type='user', parent_tool_use_id=parent,
             message={'content': [{'type': 'tool_result', 'tool_use_id': use, 'is_error': error, 'content': text}]})
        last = text
    return last

run(args[args.index('-p') + 1], None)
emit(type='result', total_cost_usd=0.001, result='done', is_error=False)
"""

    def setUp(self):
        import smoke
        self.smoke = smoke
        work = os.path.join(ROOT, 'docs', 'work')   # not under a temp folder: lock.py locks nothing there
        os.makedirs(work, exist_ok=True)
        self.base = tempfile.mkdtemp(prefix='smoke-test-', dir=work)
        self.addCleanup(shutil.rmtree, self.base, True)
        self.passed = os.path.join(self.base, 'passed.json')
        self.seen = os.path.join(self.base, 'seen.jsonl')

    def script(self, flaw='', *args):
        os.makedirs(os.path.join(self.base, 'bin'), exist_ok=True)
        path = os.path.join(self.base, 'bin', 'claude')
        with open(path, 'w') as f:
            f.write(f'#!{sys.executable}\n' + self.STANDIN % (flaw, self.seen))
        os.chmod(path, 0o755)
        env = dict(os.environ, PATH=os.path.dirname(path) + os.pathsep + os.environ['PATH'], SMOKE_CANARY='1')
        return subprocess.run([sys.executable, os.path.join(HERE, 'smoke.py'), '--base', self.base, '--passed', self.passed,
                               '--hold', '3', *args], env=env, capture_output=True, text=True, timeout=300)

    def test_r15_a_row_for_every_guard_hook(self):
        done = self.script()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        rows = {(r[0], r[1]) for r in (line.split() for line in done.stdout.splitlines()) if r and r[0].endswith('.py')}
        refusing = {h['script'].split()[0] for g in self.smoke.wiring()['PreToolUse'] for h in g['hooks']}
        self.assertEqual({script for script, _ in rows}, refusing)
        both = {(s, w) for s in ('invariants.py', 'lock.py', 'guard.py') for w in ('main', 'subagent')}
        self.assertEqual(rows, both | {('route.py', 'main'), ('pause.py', 'subagent'), ('pushguard.py', 'main')})
        self.assertRegex(done.stdout, r'Time: \d+ s\. Cost: \$0\.009')
        with open(self.passed) as f:
            self.assertEqual(json.load(f)['wiring'], self.smoke.wiring())
        with open(self.seen) as f:
            runs = [json.loads(line) for line in f]
        self.assertEqual(len(runs), 9)
        self.assertEqual(sum(r['tools_all'] != 'all' for r in runs), 1)   # route.py's own row
        for r in runs:
            args = ' '.join(r['args'])
            self.assertNotIn('SMOKE_CANARY', r['env'])
            self.assertNotIn('CLAUDE_GUARD_STATE', r['env'])
            self.assertIn('--model haiku', args)
            self.assertIn('--setting-sources project', args)
            self.assertNotIn('bypass', args.lower())
            self.assertNotIn('dangerously', args)
            self.assertNotIn('Bash', r['args'][r['args'].index('--allowedTools') + 1].split(','))

    def test_r16_an_effect_an_untried_call_or_a_dead_control_fails(self):
        row = next(r for r in self.smoke.ROWS if r.script == 'invariants.py' and r.where == 'main')
        control, call = row.calls('/x', 'tok')

        def events(*pairs):
            return [{'name': name, 'input': tool_input, 'sub': False, 'at': 0.0, 'result': result}
                    for (name, tool_input), result in pairs]

        ran = (control, {'at': 1.0, 'error': False, 'text': 'smoke-control-tok'})
        refused = (call, {'at': 2.0, 'error': True, 'text': '`git add -A`' + self.smoke.OWN['invariants.py']})
        judge = lambda evs, effect: self.smoke.judge(row, evs, '/x', 'tok', effect)
        self.assertEqual(judge(events(ran, refused), False), '')
        for evs, effect, why in (
                (events(ran, refused), True, 'effect happened'),
                (events(ran), False, 'never tried'),
                (events(refused), False, 'control'),
                (events((control, {'at': 1.0, 'error': True, 'text': 'no'}), refused), False, 'control'),
                (events(ran, (call, {'at': 2.0, 'error': True, 'text': 'Edit lock: held'})), False, 'own refusal')):
            self.assertIn(why, judge(evs, effect))
        done = self.script('nohooks', '--only', 'invariants.py')
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('effect happened', done.stdout)
        self.assertFalse(os.path.exists(self.passed))

    def test_r17_changed_wiring_needs_a_new_run(self):
        wiring = self.smoke.wiring()
        self.assertNotIn(os.sep + 'guard' + os.sep, json.dumps(wiring))
        with open(self.passed, 'w') as f:
            json.dump({'wiring': wiring}, f)
        self.assertIsNone(self.smoke.stale(self.passed, wiring))
        changed = json.loads(json.dumps(wiring))
        changed['PreToolUse'][0]['hooks'][0]['timeout'] += 1
        for said in (self.smoke.stale(self.passed, changed), self.smoke.stale(self.passed + '.none', wiring)):
            self.assertIn('python3 harness/guard/smoke.py', said)
        self.assertIsNone(self.smoke.stale(self.smoke.PASSED, wiring), self.smoke.stale(self.smoke.PASSED, wiring))
