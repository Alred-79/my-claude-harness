"""The edit lock."""
import json, os, subprocess, sys, tempfile, time, unittest, unittest.mock
from testkit import HERE, TMP, data, own_state, route, lock
import test_spawns


class EditLock(unittest.TestCase):
    """The cross-chat edit lock (docs/specs/cross-chat-lock.md): one chat at a time edits a repo or the config dir."""

    def setUp(self):
        self.base = tempfile.mkdtemp(dir=TMP)
        self.repo, self.cfg, self.locks = (os.path.join(self.base, n) for n in ('repo', 'cfg', 'locks'))
        for d in (os.path.join(self.repo, '.git'), self.cfg, os.path.join(self.base, 'elsewhere')):
            os.makedirs(d)
        self.state = own_state(self)
        for p in (unittest.mock.patch.object(lock, 'LOCKS', self.locks), unittest.mock.patch.object(lock, 'SCRATCH', ()),
                  unittest.mock.patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': self.cfg})):
            p.start()
            self.addCleanup(p.stop)
        os.environ.pop('CLAUDE_EDIT_LOCK', None)

    def hook(self, sid, tool, args, cwd=None, **extra):
        return lock.decide(dict(hook_event_name='PreToolUse', tool_name=tool, tool_input=args, session_id=sid,
                                cwd=cwd or self.repo, transcript_path=os.path.join(self.base, 'none.jsonl'), **extra))

    def write(self, sid, path, **extra):
        return self.hook(sid, 'Write', {'file_path': path, 'content': 'x'}, **extra)

    def bash(self, sid, command, cwd=None):
        return self.hook(sid, 'Bash', {'command': command}, cwd=cwd)

    def refused(self, out):
        return bool(out) and out['hookSpecificOutput']['permissionDecision'] == 'deny'

    def held(self):
        out = {}
        for name in os.listdir(self.locks) if os.path.isdir(self.locks) else []:
            if name.endswith('.json'):
                with open(os.path.join(self.locks, name)) as f:
                    d = json.load(f)
                out[d['root']] = d
        return out

    def test_first_edit_claims_and_another_chat_is_refused_with_the_holder_named(self):
        transcript = os.path.join(self.base, 't.jsonl')
        with open(transcript, 'w') as f:
            f.write(json.dumps({'type': 'user', 'message': {'role': 'user', 'content': 'old prompt'}}) + '\n')
            f.write(json.dumps({'type': 'user', 'message': {'role': 'user', 'content': 'Fix the  login\nbug please'}}) + '\n')
            f.write(json.dumps({'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': 'r'}]}}) + '\n')
        out = lock.decide(dict(hook_event_name='PreToolUse', tool_name='Edit', session_id='A', cwd=self.repo,
                               transcript_path=transcript, tool_input={'file_path': 'src/a.py'}))
        self.assertIsNone(out)
        held = self.held()[os.path.realpath(self.repo)]
        self.assertEqual((held['session'], held['task']), ('A', 'Fix the login bug please'))
        out = self.write('B', os.path.join(self.repo, 'b.py'))
        self.assertTrue(self.refused(out))
        reason = out['hookSpecificOutput']['permissionDecisionReason']
        lockfile = next(os.path.join(self.locks, n) for n in os.listdir(self.locks) if n.endswith('.json'))
        for part in (os.path.realpath(self.repo), 'Fix the login bug please', 'main chat', 'since ', 'last edit',
                     "Don't retry or work around this; report back so whoever started you waits, does other work, or asks the user.",
                     f'(The owner can free it with: rm {lockfile}, or start claude with CLAUDE_EDIT_LOCK=off.)'):
            self.assertIn(part, reason)
        self.assertNotIn('Do not', reason)
        self.assertEqual(self.held()[os.path.realpath(self.repo)]['session'], 'A')

    def test_workers_of_the_same_chat_share_the_claim_and_refresh_it(self):
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        path = next(os.path.join(self.locks, n) for n in os.listdir(self.locks) if n.endswith('.json'))
        with open(path) as f:
            d = json.load(f)
        d['last'] -= 600
        with open(path, 'w') as f:
            json.dump(d, f)
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'b'), agent_id='w1', agent_type='worker-sonnet'))
        self.assertIsNone(self.hook('A', 'NotebookEdit', {'notebook_path': os.path.join(self.repo, 'n.ipynb')},
                                    agent_id='o1', agent_type='orchestrator'))
        now = self.held()[os.path.realpath(self.repo)]
        self.assertGreater(now['last'], d['last'] + 500)
        self.assertEqual(now['since'], d['since'])

    def test_a_worker_claim_names_its_task_from_the_spawn_record(self):
        with open(os.path.join(self.state, 'spawns-A.json'), 'w') as f:
            json.dump({'spawns': [{'parent': 'main', 'type': 'worker-sonnet', 'prompt': 'Build the lock hook ' * 10,
                                   't': time.time(), 'child': 'w1'}], 'counts': {}}, f)
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w1', agent_type='worker-sonnet'))
        held = self.held()[os.path.realpath(self.repo)]
        self.assertEqual(held['agent_type'], 'worker-sonnet')
        self.assertTrue(held['task'].startswith('Build the lock hook'))
        self.assertLessEqual(len(held['task']), 80)
        reason = self.write('B', os.path.join(self.repo, 'b'))['hookSpecificOutput']['permissionDecisionReason']
        self.assertIn('worker-sonnet', reason)

    def test_a_stale_lock_is_taken_over(self):
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        path = next(os.path.join(self.locks, n) for n in os.listdir(self.locks) if n.endswith('.json'))
        with open(path) as f:
            d = json.load(f)
        d['last'] = time.time() - 31 * 60
        with open(path, 'w') as f:
            json.dump(d, f)
        self.assertIsNone(self.write('B', os.path.join(self.repo, 'b')))
        self.assertEqual(self.held()[os.path.realpath(self.repo)]['session'], 'B')
        self.assertTrue(self.refused(self.write('A', os.path.join(self.repo, 'a'))))

    def test_reading_and_read_only_bash_are_never_refused(self):
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        self.assertIsNone(self.hook('B', 'Read', {'file_path': os.path.join(self.repo, 'a')}))
        self.assertIsNone(self.hook('B', 'Grep', {'pattern': 'x', 'path': self.repo}))
        for command in ('git status && git log --oneline -3', 'ls -la 2>/dev/null', 'grep -rn mkdir . > /dev/null 2>&1',
                        'cat a | head -5', 'git diff --cached', 'python3 tests.py 2>&1 | tail -3', f'ls {self.repo}'):
            self.assertIsNone(self.bash('B', command), command)

    def test_outside_a_repo_and_scratch_are_never_locked(self):
        elsewhere = os.path.join(self.base, 'elsewhere', 'f.txt')
        self.assertIsNone(self.write('A', elsewhere))
        self.assertIsNone(self.write('B', elsewhere))
        self.assertIsNone(self.bash('B', 'touch f.txt', cwd=os.path.dirname(elsewhere)))
        self.assertEqual(self.held(), {})
        lock.SCRATCH = lock.DEFAULT_SCRATCH  # TMP is under /tmp or /var/folders, so this repo is scratch
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        self.assertIsNone(self.write('B', os.path.join(self.repo, 'a')))
        self.assertEqual(self.held(), {})

    def test_the_config_dir_is_one_lock_except_its_per_chat_folders(self):
        self.assertIsNone(self.write('A', os.path.join(self.cfg, 'settings.json')))
        self.assertIn(os.path.realpath(self.cfg), self.held())
        self.assertTrue(self.refused(self.write('B', os.path.join(self.cfg, 'harness', 'rules', 'main.md'))))
        for rel in ('projects/p/memory/MEMORY.md', 'plans/p.md', 'todos/t.json', 'backups/b/x', 'shell-snapshots/s',
                    'harness/guard/state/x.json', 'harness/guard/queue/j/job.json', 'harness/locks/x'):
            self.assertIsNone(self.write('B', os.path.join(self.cfg, rel)), rel)
        lockfile = next(os.path.join(self.locks, n) for n in os.listdir(self.locks) if n.endswith('.json'))
        self.assertIsNone(self.bash('B', f'rm {lockfile}', cwd=os.path.join(self.base, 'elsewhere')))
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        self.assertIsNone(self.bash('B', f'rm -f {self.locks}/*.json'))  # the escape works from inside the held repo

    def hook_on_a_held_repo(self):
        """(repo, said): the real hook on JSON, with no folder counted as scratch, and chat A holding the repo's lock."""
        env = dict(os.environ, CLAUDE_LOCK_DIR=self.locks, CLAUDE_GUARD_STATE=self.state)
        code = 'import sys; sys.path.insert(0, sys.argv[1]); import lock; lock.SCRATCH = (); lock.main()'
        def said(session, tool, **args):
            hook = {'hook_event_name': 'PreToolUse', 'session_id': session, 'tool_name': tool, 'tool_input': args,
                    'cwd': self.base}
            return subprocess.run([sys.executable, '-c', code, HERE], env=env, input=json.dumps(hook), text=True,
                                  capture_output=True, check=True).stdout
        self.assertEqual(said('A', 'Write', file_path=os.path.join(self.repo, 'a')), '')
        return self.repo, said

    def test_an_odd_target_does_not_skip_the_lock_on_the_others(self):
        repo, said = self.hook_on_a_held_repo()
        for odd in ('a\x00b', 'a\ud800b', '~\x00/x'):
            with self.subTest(odd):
                self.assertIn('"deny"', said('B', 'Bash', command=f'touch {odd} {repo}/b'))

    def test_a_lone_surrogate_name_in_a_held_repo_is_locked(self):   # Node writes it with U+FFFD in its place
        repo, said = self.hook_on_a_held_repo()
        odd = os.path.join(repo, 'a\ud800b')
        for tool, args in (('Bash', {'command': f'touch {odd}'}), ('Bash', {'command': f'echo x > {odd}'}),
                           ('Write', {'file_path': odd}), ('Edit', {'file_path': odd})):
            with self.subTest(tool=tool, args=args):
                self.assertIn('"deny"', said('B', tool, **args))

    def held_by_a(self):
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        return os.path.join(self.base, 'elsewhere')

    def test_bash_targets_come_from_what_is_written_not_from_the_cwd(self):
        away, repo = self.held_by_a(), self.repo
        for command in (f'echo x > {away}/out', f'rm {away}/x', f'cp {repo}/a {away}/a', f'ls && cd {away} && rm x',
                        f'mv {repo}/a {away}/b', f'rsync -a {repo}/ {away}/c', f'cp -t {away} {repo}/a', f'ln -s {repo}/a {away}/l',
                        f'install -m 644 {repo}/a {away}/i', f'echo x | tee {away}/log', f'sed -i "" s/a/b/ {away}/f',
                        f'rm {away}/x 2>&1', f'chmod +x {away}/s', f'truncate -s 0 {away}/t', f'cd {away} && touch n && git status',
                        f'git -C {away} status', f'cd {away}; mkdir d', 'git status', f'cd {away} && npm install',
                        f'perl -pi -e "s/a/b/" {away}/p'):
            self.assertIsNone(self.bash('B', command), command)
        for command in (f'cp {away}/a {repo}/z', f'cd {away} && cd {repo} && rm a', f'cd {away}; touch x; cd {repo}; touch y',
                        'rm a', 'echo x > out.txt', f'cp -t {repo} {away}/a', 'cd sub && rm x', f'ls; mv {away}/a b',
                        f'chmod -x {repo}/s', f'truncate -s 0 {repo}/t', f'sed -i.bak s/a/b/ {repo}/f', 'git add .',
                        f'ln -s {away}/a l', f'mkdir -m 755 {repo}/d', 'echo x | tee log', f'cd {away} && git -C {repo} commit',
                        f'perl -pi -e "s/a/b/" {repo}/p', 'ls | xargs rm', 'npm install'):
            self.assertTrue(self.refused(self.bash('B', command)), command)
        self.assertIsNone(self.bash('B', f'echo x > {away}/out', cwd=repo))

    def test_the_exempt_config_folders_apply_to_bash_targets_too(self):
        self.assertIsNone(self.write('A', os.path.join(self.cfg, 'settings.json')))
        for command in ('echo hi > plans/p', 'echo hi > projects/p/memory/x', 'touch todos/t', 'cp /etc/hosts backups/b'):
            self.assertIsNone(self.bash('B', command, cwd=self.cfg), command)
        self.assertTrue(self.refused(self.bash('B', 'echo hi > settings.json', cwd=self.cfg)))
        self.assertTrue(self.refused(self.bash('B', 'rm settings.json', cwd=self.cfg)))

    def test_read_only_git_and_help_commands_are_not_writes(self):
        self.held_by_a()
        for command in ('git branch', 'git branch --show-current', 'git branch -l', "git branch --list 'f*'", 'git branch -a',
                        'git branch -v', 'git branch -vv', 'git branch -r', 'git branch --contains abc', 'git branch --merged main',
                        'git tag', 'git tag -l', "git tag --list 'v*'", 'git tag -n5', 'git stash list', 'git stash show -p',
                        'git worktree list', 'git remote', 'git remote -v', 'git remote show origin', 'cp --help',
                        'pip install --help', 'git clone --help', 'npm install -h', 'rm -h', 'git commit -h'):
            self.assertIsNone(self.bash('B', command), command)
        for command in ('git branch newb', 'git branch -D old', 'git branch -m a b', 'git tag v1', 'git tag -a v1 -m x',
                        'git tag -d v1', 'git stash', 'git stash pop', 'git worktree add ../w', 'git remote add o url',
                        'git remote remove o', 'rsync -h a b', 'git branch --set-upstream-to=o/x'):
            self.assertTrue(self.refused(self.bash('B', command)), command)

    def test_heredoc_bodies_and_quoted_redirects_are_not_commands(self):
        away = self.held_by_a()
        body = 'if x > 0:\n    print(1)\ngit commit -m x\nrm -rf a'
        for opener in ("python3 - <<'EOF'", 'python3 - <<EOF', 'python3 - <<-EOF', 'python3 - <<"EOF"'):
            self.assertIsNone(self.bash('B', f'{opener}\n{body}\nEOF'), opener)
        for command in ("grep '>' f", 'grep ">>" f', 'echo "a > b"', "grep '>>' f | wc -l", 'git log --grep "a>b"'):
            self.assertIsNone(self.bash('B', command), command)
        self.assertTrue(self.refused(self.bash('B', f'cat > {self.repo}/f <<EOF\nhello\nEOF')))
        self.assertTrue(self.refused(self.bash('B', 'cat <<EOF\nx\nEOF\ntouch y')))
        self.assertIsNone(self.bash('B', f'cat > {away}/f <<EOF\ngit commit\nEOF'))

    def test_a_lock_dated_in_the_future_is_stale(self):
        self.held_by_a()
        path = next(os.path.join(self.locks, n) for n in os.listdir(self.locks) if n.endswith('.json'))
        for field in ('last', 'since'):
            with open(path) as f:
                d = json.load(f)
            d[field] = time.time() + 3600
            d['last' if field == 'since' else 'since'] = time.time()
            with open(path, 'w') as f:
                json.dump(d, f)
            self.assertIsNone(self.write('B', os.path.join(self.repo, 'b')), field)
            self.assertEqual(self.held()[os.path.realpath(self.repo)]['session'], 'B')
            self.assertTrue(self.refused(self.write('A', os.path.join(self.repo, 'a'))))
            with open(path, 'w') as f:
                json.dump(dict(d, session='A', last=time.time(), since=time.time()), f)
            self.assertTrue(self.refused(self.write('B', os.path.join(self.repo, 'b'))))
        with open(path) as f:
            d = json.load(f)
        d['last'] = time.time() + 30  # a little clock skew is not stale
        with open(path, 'w') as f:
            json.dump(d, f)
        self.assertTrue(self.refused(self.write('B', os.path.join(self.repo, 'b'))))

    def test_the_lock_folder_escape_skips_only_its_own_targets(self):
        self.held_by_a()
        self.assertIsNone(self.bash('B', f'rm -f {self.locks}/x.json'))
        self.assertTrue(self.refused(self.bash('B', f'rm {self.locks}/x && rm {self.repo}/f')))
        self.assertTrue(self.refused(self.bash('B', f'rm {self.locks}/x; touch f')))
        self.assertTrue(self.refused(self.bash('B', f'cp {self.locks}/x {self.repo}/y')))

    def test_a_git_repo_inside_the_config_dir_is_its_own_lock(self):
        inner = os.path.join(self.cfg, 'skills', 'mine')
        os.makedirs(os.path.join(inner, '.git'))
        self.assertIsNone(self.write('A', os.path.join(inner, 'SKILL.md')))
        self.assertIsNone(self.write('B', os.path.join(self.cfg, 'settings.json')))
        self.assertEqual(set(self.held()), {os.path.realpath(inner), os.path.realpath(self.cfg)})

    def test_bash_writes_find_their_folder(self):
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        away = os.path.join(self.base, 'elsewhere')
        for command in (f'cd {self.repo} && git commit -m x', f'git -C {self.repo} add .', f'echo hi > {self.repo}/f.txt',
                        f'cp /etc/hosts {self.repo}/z', f"sed -i '' s/a/b/ '{self.repo}/f'", f'mkdir -p {self.repo}/new',
                        f'cd {self.repo}; rm a', f'cat x | tee -a {self.repo}/log', f'git -C "{self.repo}" stash'):
            self.assertTrue(self.refused(self.bash('B', command, cwd=away)), command)
        for command in ('touch new.txt', 'git checkout -b x', 'rm -f a', 'mv a b', 'echo x >> notes.md', 'npm install'):
            self.assertTrue(self.refused(self.bash('B', command)), command)
        self.assertIsNone(self.bash('B', f'cd {self.repo} && git status', cwd=away))
        self.assertIsNone(self.bash('B', 'touch x', cwd=away))
        self.assertIsNone(self.bash('B', 'echo "unbalanced > quote', cwd=away))

    def test_session_end_releases_every_lock_of_that_chat(self):
        other = os.path.join(self.base, 'other')
        os.makedirs(os.path.join(other, '.git'))
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        self.assertIsNone(self.write('A', os.path.join(self.cfg, 'CLAUDE.md')))
        self.assertIsNone(self.write('C', os.path.join(other, 'c')))
        self.assertIsNone(lock.decide(dict(hook_event_name='SessionEnd', session_id='A', reason='other')))
        self.assertEqual({d['session'] for d in self.held().values()}, {'C'})
        self.assertIsNone(self.write('B', os.path.join(self.repo, 'b')))

    def test_main_chat_stop_releases_only_when_nothing_of_it_is_running(self):
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        spawns = os.path.join(self.state, 'spawns-A.json')
        def log(stopped):
            s = {'parent': 'main', 'type': 'worker-sonnet', 'prompt': 'x', 't': time.time() - 60, 'child': 'w1'}
            if stopped:
                s['stopped'] = time.time()
            with open(spawns, 'w') as f:
                json.dump({'spawns': [s], 'counts': {}}, f)
        def stop(**extra):
            lock.decide(dict(dict(hook_event_name='Stop', session_id='A', stop_hook_active=False, background_tasks=[]), **extra))
            return bool(self.held())
        log(stopped=False)
        self.assertTrue(stop())  # its worker is still running
        log(stopped=True)
        self.assertTrue(stop(background_tasks=[{'type': 'local_agent'}]))  # a background agent may still edit
        self.assertTrue(stop(agent_id='w1', agent_type='worker-sonnet'))  # not the main chat
        self.assertFalse(stop())

    def test_any_background_task_but_a_shell_or_monitor_holds_the_lock_at_stop(self):
        for task in ({'type': 'in_process_teammate'}, {'type': 'something_new'}, {}):
            self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
            lock.decide(dict(hook_event_name='Stop', session_id='A', background_tasks=[task]))
            self.assertTrue(self.held(), task)
            lock.decide(dict(hook_event_name='SessionEnd', session_id='A'))

    def test_a_background_shell_or_monitor_does_not_hold_the_lock_at_stop(self):
        for task in ({'type': 'shell', 'command': 'npm run dev'}, {'type': 'shell', 'command': 'sleep 99'}, {'type': 'monitor'}, {'type': 'Local_Bash'}, {'type': 'MONITOR'}):
            self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
            lock.decide(dict(hook_event_name='Stop', session_id='A', background_tasks=[task]))
            self.assertEqual(self.held(), {}, task)

    def spawn_log(self, session, *children):
        """Spawn records of running children (child id, stopped or not) for the session, as route.py keeps them."""
        spawns = [dict(parent='main', type='worker-sonnet', prompt='x', t=time.time() - 60, child=c,
                       **({'stopped': time.time()} if stopped else {})) for c, stopped in children]
        with open(os.path.join(self.state, f'spawns-{session}.json'), 'w') as f:
            json.dump({'spawns': spawns, 'counts': {}}, f)

    def stop(self, session='A', **extra):
        lock.decide(dict(dict(hook_event_name='Stop', session_id=session, background_tasks=[]), **extra))

    def sub_stop(self, child, session='A'):
        lock.decide(dict(hook_event_name='SubagentStop', session_id=session, agent_id=child, agent_type='worker-sonnet'))

    def test_the_last_subagent_to_finish_releases_a_lock_whose_main_chat_already_stopped(self):
        self.spawn_log('A', ('w1', False), ('w2', False))
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w1', agent_type='worker-sonnet'))
        self.stop()  # main ended its turn to wait: both workers still run, so the hold stays
        self.assertTrue(self.held())
        self.sub_stop('w1')  # route.py has not marked w1 stopped yet: hooks of one event run side by side
        self.assertTrue(self.held())  # w2 is still running
        self.spawn_log('A', ('w1', True), ('w2', False))
        self.sub_stop('w2')
        self.assertEqual(self.held(), {})
        self.assertIsNone(self.write('B', os.path.join(self.repo, 'b')))

    def agents_log(self, *records):
        """Spawn records of started agents. `ended` is the last row of each one's transcript."""
        spawns = []
        for r in records:
            path = os.path.join(self.base, r['child'] + '.jsonl')
            with open(path, 'w') as f:
                f.write(json.dumps(r.pop('ended')) + '\n')
            os.utime(path, (time.time() - 30, time.time() - 30))
            spawns.append(dict(dict(parent='main', type='worker-sonnet', prompt='x', t=time.time() - 60, log=path), **r))
        with open(os.path.join(self.state, 'spawns-A.json'), 'w') as f:
            json.dump({'spawns': spawns, 'counts': {}}, f)

    def test_a_stopped_agent_frees_the_lock_when_the_main_chat_stops(self):
        self.agents_log(dict(child='w1', ended=test_spawns.Spawns.STOPPED))
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w1', agent_type='worker-sonnet'))
        self.stop()
        self.assertEqual(self.held(), {})

    def test_a_stopped_agent_does_not_hold_the_lock_past_the_last_running_one(self):
        self.agents_log(dict(child='w1', ended=test_spawns.Spawns.STOPPED), dict(child='w2', ended=test_spawns.Spawns.CALL))
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w2', agent_type='worker-sonnet'))
        self.stop(background_tasks=[{'type': 'local_agent'}])
        self.assertTrue(self.held())
        self.sub_stop('w2')
        self.assertEqual(self.held(), {})

    def test_a_resumed_agent_holds_the_lock_again(self):
        self.agents_log(dict(child='w1', ended=test_spawns.Spawns.STOPPED, woke=time.time()))
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w1', agent_type='worker-sonnet'))
        self.stop()
        self.assertTrue(self.held())

    def test_a_running_child_of_a_stopped_agent_holds_the_lock(self):
        self.agents_log(dict(child='w1', ended=test_spawns.Spawns.STOPPED), dict(child='x1', parent='w1', ended=test_spawns.Spawns.CALL))
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='x1', agent_type='worker-sonnet'))
        self.stop()
        self.assertTrue(self.held())

    def test_a_subagent_finishing_does_not_release_while_the_main_chat_is_still_in_its_turn(self):
        self.spawn_log('A', ('w1', False))
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w1', agent_type='worker-sonnet'))
        self.sub_stop('w1')  # a foreground worker returns, and main goes on to its next call
        self.assertTrue(self.held())

    def test_a_main_chat_edit_after_its_stop_keeps_the_hold_until_its_next_stop(self):
        self.spawn_log('A', ('w1', False))
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w1', agent_type='worker-sonnet'))
        self.stop()
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a2')))  # a new turn of the main chat
        self.sub_stop('w1')
        self.assertTrue(self.held())
        self.spawn_log('A', ('w1', True))
        self.stop()
        self.assertEqual(self.held(), {})

    def test_a_subagent_stop_of_another_chat_or_without_a_lock_changes_nothing(self):
        self.spawn_log('A', ('w1', False))
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w1', agent_type='worker-sonnet'))
        self.stop()
        self.sub_stop('x1', session='B')
        self.assertTrue(self.held())
        self.sub_stop('w1', session='C')  # no lock of C, no error
        self.assertTrue(self.held())

    def test_an_agent_the_spawn_log_does_not_track_keeps_the_hold(self):
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        self.stop(background_tasks=[{'type': 'workflow'}])  # its agents have no spawn record
        self.sub_stop('wf1')  # one workflow agent ends, another may still run
        self.assertTrue(self.held())
        self.spawn_log('A', ('w1', False))
        self.stop(background_tasks=[{'type': 'workflow'}, {'type': 'local_agent'}])
        self.spawn_log('A', ('w1', True))
        self.sub_stop('w1')  # the tracked worker ends, the workflow may still run
        self.assertTrue(self.held())

    def test_a_spawn_that_never_bound_keeps_the_hold_past_the_start_grace(self):
        self.spawn_log('A', ('w1', False))
        with open(os.path.join(self.state, 'spawns-A.json')) as f:
            data = json.load(f)
        data['spawns'].append(dict(parent='main', type='fork', prompt='y', t=time.time() - route.START_GRACE - 100))
        with open(os.path.join(self.state, 'spawns-A.json'), 'w') as f:
            json.dump(data, f)
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w1', agent_type='worker-sonnet'))
        self.stop(background_tasks=[{'type': 'local_agent'}, {'type': 'local_agent'}])
        data['spawns'][0]['stopped'] = time.time()
        with open(os.path.join(self.state, 'spawns-A.json'), 'w') as f:
            json.dump(data, f)
        self.sub_stop('w1')  # the fork has no SubagentStart that matched its record, but it may still run
        self.assertTrue(self.held())

    def test_a_lock_a_worker_claims_after_the_main_chat_stopped_is_freed_when_it_ends(self):
        self.spawn_log('A', ('w2', False))
        self.stop(background_tasks=[{'type': 'local_agent'}])  # main holds nothing and waits for w2
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w2', agent_type='worker-sonnet'))
        self.spawn_log('A', ('w2', True))
        self.sub_stop('w2')
        self.assertEqual(self.held(), {})

    def test_a_new_spawn_by_the_main_chat_after_its_stop_keeps_the_hold(self):
        self.spawn_log('A', ('w1', False))
        self.stop(background_tasks=[{'type': 'local_agent'}])
        with open(os.path.join(self.state, 'spawns-A.json')) as f:
            data = json.load(f)
        data['spawns'][0]['stopped'] = time.time()
        data['spawns'].append(dict(parent='main', type='worker-sonnet', prompt='z', t=time.time() + 1, child='w3',
                                   stopped=time.time() + 1))  # a new turn delegates to a foreground worker
        with open(os.path.join(self.state, 'spawns-A.json'), 'w') as f:
            json.dump(data, f)
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a'), agent_id='w3', agent_type='worker-sonnet'))
        self.sub_stop('w3')  # main is in its turn again
        self.assertTrue(self.held())

    def test_background_tasks_that_are_not_a_list_count_as_busy(self):
        for tasks in ({'type': 'agent'}, 5, True, 'agent', ['agent']):
            self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
            self.stop(background_tasks=tasks)
            self.assertTrue(self.held(), tasks)
            self.sub_stop('w1')
            self.assertTrue(self.held(), tasks)

    def test_the_env_var_turns_it_off(self):
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_EDIT_LOCK': 'off'}):
            self.assertIsNone(self.write('B', os.path.join(self.repo, 'b')))

    def test_a_corrupt_lock_file_fails_open(self):
        self.assertIsNone(self.write('A', os.path.join(self.repo, 'a')))
        for name in os.listdir(self.locks):
            if name.endswith('.json'):
                with open(os.path.join(self.locks, name), 'w') as f:
                    f.write('{not json')
        self.assertIsNone(self.write('B', os.path.join(self.repo, 'b')))

    def test_the_script_prints_only_a_refusal_and_nothing_on_errors(self):
        env = dict(os.environ, CLAUDE_LOCK_DIR=self.locks, CLAUDE_CONFIG_DIR=self.cfg)
        code = 'import sys; sys.path.insert(0, sys.argv[1]); import lock; lock.SCRATCH = (); lock.main()'
        def run(stdin):
            r = subprocess.run([sys.executable, '-c', code, HERE], input=stdin, env=env, capture_output=True, text=True,
                               timeout=30)
            return r.returncode, r.stdout
        hook = lambda sid: json.dumps(dict(hook_event_name='PreToolUse', tool_name='Write', session_id=sid, cwd=self.repo,
                                           tool_input={'file_path': os.path.join(self.repo, 'a')}))
        self.assertEqual(run(hook('A')), (0, ''))
        code_, out = run(hook('B'))
        self.assertEqual(json.loads(out)['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertEqual(run('not json'), (0, ''))
        self.assertEqual(run(json.dumps({'hook_event_name': 'PreToolUse', 'tool_name': 'Write', 'tool_input': 5})), (0, ''))
