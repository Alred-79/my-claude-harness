"""The push guard."""
import json, os, subprocess, sys, tempfile, unittest, unittest.mock
from testkit import HERE, TMP, pre, own_state, run_hooks, ProjectCase, guard, route, pushguard


class PushGuard(unittest.TestCase):
    """A push to github.com is refused while an outgoing commit carries an email that is not a GitHub noreply one."""
    GOOD, BAD = '12345+someone@users.noreply.github.com', 'someone@example.com'
    URL = 'https://github.com/example/repo.git'

    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp(dir=TMP))
        self.repo, self.bare = os.path.join(self.base, 'repo'), os.path.join(self.base, 'bare.git')
        patch = unittest.mock.patch.dict(os.environ, ProjectCase.ENV)
        patch.start()
        self.addCleanup(patch.stop)
        self.git('init', '-q', '--bare', self.bare, cwd=self.base)
        self.git('init', '-q', '-b', 'main', self.repo, cwd=self.base)
        self.git('remote', 'add', 'origin', self.URL)        # what the hook reads
        self.git('config', 'remote.origin.pushurl', self.bare)   # where a push really goes

    def git(self, *args, cwd=None, **env):
        return subprocess.run(['git', *args], cwd=cwd or self.repo, check=True, capture_output=True, text=True,
                              env=dict(os.environ, **env)).stdout

    def commit(self, author=GOOD, committer=GOOD):
        self.git('commit', '-q', '--allow-empty', '-m', 'c', GIT_AUTHOR_EMAIL=author, GIT_COMMITTER_EMAIL=committer)

    def push(self, command='git push origin main', cwd=None):
        out = pushguard.decide(pre('Bash', 's1', tool_input={'command': command}, cwd=cwd or self.repo))
        if out is None:
            return None
        self.assertEqual(out['hookSpecificOutput']['permissionDecision'], 'deny')
        return out['hookSpecificOutput']['permissionDecisionReason']

    def refused(self, command='git push origin main', count=1, **kw):
        reason = self.push(command, **kw)
        self.assertIsNotNone(reason, command)
        self.assertIn(f'{count} outgoing commit', reason, command)
        return reason

    def test_an_odd_folder_does_not_skip_the_check_of_the_push(self):
        # the real script: `~` before a NUL byte once crashed the hook, so the push after it went unchecked
        self.commit(author=self.BAD)
        for command in ('cd ~\x00/x ; cd {0} && git push origin main', 'git -C ~\x00/x push ; git push origin main'):
            hook = pre('Bash', 's1', tool_input={'command': command.format(self.repo)}, cwd=self.repo)
            with self.subTest(command):
                self.assertIn('1 outgoing commit', run_hooks(dict(os.environ), [('pushguard.py', hook)])[0])

    def test_an_odd_value_in_an_earlier_step_does_not_skip_the_check_of_the_push(self):
        # the real script, on values git cannot be run with (or that Node hands bash as U+FFFD)
        self.commit(author=self.BAD)
        url, long = 'https://example.invalid/x', 'a' * 2_000_000   # too long for one argument or variable
        for odd in ('a\ud800b', 'a\x00b', long):
            for command in (f'git -C {odd} remote add x {url}', f'GIT_DIR={odd} git remote add x {url}',
                            f'git remote add x{odd} {url}'):
                hook = pre('Bash', 's1', tool_input={'command': command + ' ; git push origin main'}, cwd=self.repo)
                with self.subTest(command[:40]):
                    self.assertIn('1 outgoing commit', run_hooks(dict(os.environ), [('pushguard.py', hook)])[0])

    def test_a_lone_surrogate_in_a_folder_name_is_read_as_the_name_on_disk(self):
        # the real script: Node hands bash U+FFFD for a lone surrogate, so that is the folder the push runs in
        self.commit(author=self.BAD)
        os.rename(self.repo, os.path.join(self.base, 're\ufffdpo'))
        hook = pre('Bash', 's1', tool_input={'command': 'cd re\ud800po && git push origin main'}, cwd=self.base)
        self.assertIn('1 outgoing commit', run_hooks(dict(os.environ), [('pushguard.py', hook)])[0])

    def test_an_earlier_step_git_never_answers_does_not_skip_the_check_of_the_push(self):
        self.commit(author=self.BAD)
        slow = os.path.join(self.base, 'slow')
        self.git('init', '-q', slow, cwd=self.base)
        os.remove(os.path.join(slow, '.git', 'config'))
        os.mkfifo(os.path.join(slow, '.git', 'config'))   # git blocks on it, past the hook's time limit
        command = f'git -C {slow} remote add x https://example.invalid/x ; git push origin main'
        hook = pre('Bash', 's1', tool_input={'command': command}, cwd=self.repo)
        self.assertIn('1 outgoing commit', run_hooks(dict(os.environ), [('pushguard.py', hook)])[0])

    def test_o4_override_lifts_no_check_of_a_push(self):
        own_state(self)
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_CODE_ENTRYPOINT': 'cli', 'CLAUDE_UNATTENDED': ''}):
            route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 's1', 'prompt': '/override'})
        self.assertTrue(guard.reserve_off())
        self.commit(author=self.BAD)
        self.refused()

    def test_noreply_commits_pass(self):
        self.commit()
        self.assertIsNone(self.push())

    def test_a_personal_author_is_refused_without_naming_the_email(self):
        self.commit(author='someone@gmail.example.com')
        self.commit(author=self.BAD)
        self.commit()
        reason = self.refused(count=2)
        self.assertIn('git config --global user.email', reason)
        self.assertIn('--reset-author', reason)
        self.assertNotIn('example.com', reason)

    def test_a_bad_committer_alone_is_refused(self):
        self.commit(committer=self.BAD)
        self.refused()

    def test_a_remote_elsewhere_passes(self):
        self.commit(author=self.BAD)
        self.git('config', 'remote.origin.url', 'https://git.example.com/example/repo.git')
        self.assertIsNone(self.push())

    def test_which_urls_are_github(self):
        for url in (self.URL, 'http://user@github.com/o/r', 'git@github.com:o/r.git', 'ssh://git@github.com/o/r.git'):
            self.assertTrue(pushguard.on_github(url), url)
        for url in ('https://github.com.example.com/o/r', 'https://example.com/github.com/r', '/tmp/github.com/r',
                    'git@example.com:o/r.git', ''):
            self.assertFalse(pushguard.on_github(url), url)

    def test_a_github_pushurl_counts(self):
        self.commit(author=self.BAD)
        self.git('config', 'remote.origin.url', self.bare)
        self.git('config', 'remote.origin.pushurl', 'git@github.com:example/repo.git')
        self.refused()

    def test_a_new_branch_with_no_upstream_and_a_bare_push(self):
        self.commit()
        self.git('push', '-q', 'origin', 'main')
        self.git('checkout', '-q', '-b', 'topic')
        self.commit(author=self.BAD)
        for command in ('git push', 'git push -u origin topic', 'git push --set-upstream origin topic'):
            self.refused(command)

    def test_head_and_src_dst_refspecs(self):
        self.commit(author=self.BAD)
        for command in ('git push origin HEAD', 'git push -f origin +HEAD:other', 'git push origin main:refs/heads/x'):
            self.refused(command)

    def test_all_and_tags(self):
        self.commit()
        self.git('push', '-q', 'origin', 'main')
        self.git('checkout', '-q', '-b', 'side')
        self.commit(author=self.BAD)
        self.git('tag', 'v1')
        self.git('checkout', '-q', 'main')
        self.refused('git push --all origin')
        self.refused('git push origin --tags')
        self.refused('git push origin tag v1')
        self.assertIsNone(self.push('git push origin main'))

    def test_git_dash_c_and_chained_commands(self):
        self.commit(author=self.BAD)
        for command in ('git -C repo push', f'git -C "{self.repo}" push origin main', 'cd repo && git push origin main',
                        'cd repo; git push', 'false || git -C repo push -o ci.skip origin main',
                        'cd repo && git status && git push 2>&1 | tail -3', 'GIT_TRACE=0 timeout 60 git -C repo push'):
            self.refused(command, cwd=self.base)

    def test_the_default_remote_follows_git(self):
        self.commit(author=self.BAD)
        self.git('remote', 'add', 'elsewhere', self.bare)
        self.git('config', 'branch.main.remote', 'elsewhere')
        self.assertIsNone(self.push('git push'))
        self.git('config', 'branch.main.pushRemote', 'origin')
        self.refused('git push')

    def test_only_outgoing_commits_count(self):
        self.commit(author=self.BAD)
        self.git('push', '-q', 'origin', 'main')
        self.assertIsNone(self.push())
        self.commit()
        self.assertIsNone(self.push())

    def test_pushes_that_send_no_commits_and_non_pushes_pass(self):
        self.commit(author=self.BAD)
        for command in ('git status', 'git commit -m "git push"', 'echo git push', 'git stash push', 'git push --dry-run',
                        'git push origin --delete main', 'git push origin :main', "cat <<'E'\ngit push\nE"):
            self.assertIsNone(self.push(command), command)

    def test_what_it_cannot_read_fails_open(self):
        self.commit(author=self.BAD)
        for command in ('git push "unclosed', 'git -C nowhere push', 'git push\0', ''):
            self.assertIsNone(self.push(command), repr(command))
        self.assertIsNone(self.push(cwd=self.base))
        with unittest.mock.patch.object(pushguard.subprocess, 'run', side_effect=subprocess.TimeoutExpired('git', 1)):
            self.assertIsNone(self.push())

    OTHER = 'https://github.com/other/repo.git'

    def allowed(self, *commands, **kw):
        for command in commands:
            self.assertIsNone(self.push(command, **kw), command)

    def test_f1_a_commit_made_by_the_same_command_is_checked(self):
        self.commit()
        self.git('config', 'user.email', self.BAD)
        with unittest.mock.patch.dict(os.environ):
            os.environ.pop('GIT_AUTHOR_EMAIL', None)
            os.environ.pop('GIT_COMMITTER_EMAIL', None)
            for command in ('git commit -m x && git push', 'git add -A; git commit -m x; git push origin main',
                            'git pull --rebase && git push', 'git rebase main && git push',
                            'git cherry-pick abc && git push', 'git revert HEAD && git push', 'git am p && git push',
                            f'git -C "{self.repo}" commit -m x && git push'):
                self.refused(command)
            self.allowed('git push', 'git push && git commit -m x', 'git status && git push',
                         'git commit -m x && git push --dry-run', f'git -c user.email={self.GOOD} commit -m x && git push')
            other = os.path.join(self.base, 'other')
            self.git('init', '-q', other, cwd=self.base)
            self.allowed(f'git -C "{other}" commit -m x && git push')

    def test_f1_a_merged_ref_is_counted(self):
        self.commit()
        self.git('checkout', '-q', '-b', 'side')
        self.commit(author=self.BAD)
        self.git('checkout', '-q', 'main')
        self.git('config', 'user.email', self.GOOD)
        with unittest.mock.patch.dict(os.environ):  # so that the configured email is the one git would use
            os.environ.pop('GIT_AUTHOR_EMAIL', None)
            os.environ.pop('GIT_COMMITTER_EMAIL', None)
            self.refused('git merge --no-ff -m side side && git push')
            self.git('update-ref', 'refs/remotes/origin/side', 'side')
            self.allowed('git merge side && git push')

    def test_f2_backslash_newlines(self):
        self.commit(author=self.BAD)
        for command in ('git status && \\\n  git push', 'git \\\n push', 'git push \\\n  origin main'):
            self.refused(command)

    def test_f3_an_unknown_remote_refspec_or_folder_is_still_checked(self):
        self.commit(author=self.BAD)
        self.git('remote', 'set-url', 'origin', self.bare)
        self.git('config', '--unset', 'remote.origin.pushurl')
        self.git('remote', 'add', 'hub', self.URL)
        for command in ('git push "$REMOTE" main', 'R=hub; git push $R main', 'git push `echo hub` main',
                        'git push no-such-remote main', 'for r in hub; do git push $r main; done',
                        'git push $(echo hub) main'):
            self.refused(command)
        for command in ('git push hub "$B"', 'git push hub "${BRANCH:-main}"', 'git push hub no-such-branch',
                        'git push hub $(git branch --show-current)', 'cd "$DIR" && git push hub',
                        'cd "$(git rev-parse --show-toplevel)" && git push hub', 'cd $(pwd) && git push hub',
                        'git -C "$PWD" push hub', 'git -C $(git rev-parse --show-toplevel) push hub main',
                        'git --git-dir="$D" push hub'):
            self.refused(command)
        self.allowed('git push origin "$B"', 'git push hub :main', 'git push /tmp/elsewhere.git main')

    def test_f4_shell_strings_and_eval(self):
        self.commit(author=self.BAD)
        for command in ("bash -c 'git push'", 'sh -c "git push origin main"', 'zsh -c "git push"', 'bash -lc "git push"',
                        'eval "git push"', 'eval git push origin main'):
            self.refused(command)
        self.refused("bash -c 'cd repo && git push'", cwd=self.base)
        self.allowed("bash -c 'echo git push'", 'bash script.sh push')

    def test_f5_a_cd_in_a_subshell_ends_with_it(self):
        clean = os.path.join(self.base, 'clean')
        self.git('init', '-q', clean, cwd=self.base)
        self.commit(author=self.BAD)
        self.refused(f'(cd "{clean}" && ls) && git push')
        self.refused(f'x=$(cd "{clean}" && pwd); git push')
        self.refused('(git push)')
        self.allowed(f'(cd "{self.repo}" && git status) && git push', cwd=clean)
        self.refused(f'(cd "{self.repo}" && git push)', cwd=clean)
        self.refused('echo "a ) b (" && git push')

    def test_f6_other_github_hosts_and_ssh_aliases(self):
        fake = os.path.join(self.base, 'ssh')
        with open(fake, 'w') as f:
            f.write('#!/bin/sh\n[ "$2" = gh-work ] && echo "hostname github.com" || echo "hostname $2"\n')
        os.chmod(fake, 0o755)
        with unittest.mock.patch.dict(os.environ, PATH=self.base + os.pathsep + os.environ['PATH']):
            for url in ('ssh://git@ssh.github.com:443/o/r', 'git@ssh.github.com:o/r', 'https://www.github.com/o/r',
                        'https://github.com./o/r', 'git@github.com.:o/r', 'gh-work:o/r', 'git@gh-work:o/r.git',
                        'ssh://git@gh-work/o/r'):
                self.assertTrue(pushguard.on_github(url), url)
            for url in ('https://github.com.evil.example/o/r', 'git@github.com.evil.example:o/r',
                        'https://notgithub.com/o/r', 'git@notgithub.com:o/r', 'https://gh-work/o/r', 'ssh://-x/o/r'):
                self.assertFalse(pushguard.on_github(url), url)
        with unittest.mock.patch.object(pushguard.subprocess, 'run', side_effect=subprocess.TimeoutExpired('ssh', 1)):
            self.assertFalse(pushguard.on_github('gh-work:o/r'))

    def script(self, name):
        """An executable that only writes a marker file, and the marker's path."""
        path, marker = os.path.join(self.base, name), os.path.join(self.base, name + '.ran')
        with open(path, 'w') as f:
            f.write(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
        os.chmod(path, 0o755)
        return path, marker

    def test_h1_the_repo_config_runs_no_fsmonitor_or_hook(self):
        self.commit(author=self.BAD)
        fsmonitor, first = self.script('fsmonitor')
        _, second = self.script('reference-transaction')
        self.git('config', 'core.fsmonitor', fsmonitor)
        self.git('config', 'core.hooksPath', self.base)
        for marker in (first, second):
            if os.path.exists(marker):
                os.remove(marker)
        self.refused('git push origin main')
        self.assertFalse(os.path.exists(first))
        self.assertFalse(os.path.exists(second))

    def test_h1_a_promisor_remote_is_not_lazily_fetched(self):
        self.commit()
        program, marker = self.script('uploadpack')
        self.git('config', 'core.repositoryformatversion', '1')
        self.git('config', 'extensions.partialClone', 'evil')
        self.git('config', 'remote.evil.url', self.bare)
        self.git('config', 'remote.evil.promisor', 'true')
        self.git('config', 'remote.evil.uploadpack', program)
        with open(os.path.join(self.repo, '.git', 'refs', 'heads', 'gone'), 'w') as f:
            f.write('1' * 40 + '\n')
        for command in ('git push origin gone', 'git push --all origin'):
            self.push(command)
        self.assertFalse(os.path.exists(marker))

    def test_h1_every_git_call_is_hardened(self):
        self.commit(author=self.BAD)
        self.git('tag', '-a', '-m', 't', 'v1')
        real, calls = subprocess.run, []

        def record(argv, **kw):
            calls.append((argv, kw.get('env')))
            return real(argv, **kw)

        with unittest.mock.patch.object(pushguard.subprocess, 'run', record):
            self.push('git commit -m x && git push --follow-tags origin main')
        self.assertTrue(calls)
        for argv, env in calls:
            self.assertEqual(argv[0], 'git')
            for setting in ('core.fsmonitor=false', 'core.sshCommand=false', 'core.hooksPath=/dev/null',
                            'log.showSignature=false', 'safe.bareRepository=explicit'):
                self.assertIn(setting, argv)
            self.assertEqual([env.get(k) for k in ('GIT_NO_LAZY_FETCH', 'GIT_ALLOW_PROTOCOL', 'GIT_TERMINAL_PROMPT',
                                                   'GIT_OPTIONAL_LOCKS')], ['1', '', '0', '0'])

    def test_h1_bare_repos_are_still_read(self):
        self.commit(author=self.BAD)
        self.git('push', '-q', 'origin', 'main')  # pushurl is the local bare repo
        other = os.path.join(self.base, 'other')
        self.git('init', '-q', '-b', 'main', other, cwd=self.base)
        self.git('remote', 'add', 'origin', self.URL, cwd=other)
        self.git('commit', '-q', '--allow-empty', '-m', 'o', cwd=other,
                 GIT_AUTHOR_EMAIL=self.GOOD, GIT_COMMITTER_EMAIL=self.GOOD)
        self.no_env_ident(self.GOOD)
        self.git('config', 'user.email', self.GOOD, cwd=other)
        self.refused(f'git pull "{self.bare}" main && git push', cwd=other)
        self.git('remote', 'add', 'origin', self.URL, cwd=self.bare)
        self.refused('git push origin main', cwd=self.bare)
        self.refused(f'git -C "{self.bare}" push origin main', cwd=self.base)

    def two_branches(self):
        """A clean, checked out main and a branch `side` with one bad commit, nothing pushed."""
        self.commit()
        self.git('checkout', '-q', '-b', 'side')
        self.commit(author=self.BAD)
        self.git('checkout', '-q', 'main')

    def test_h2_matching_glob_and_mirror_refspecs(self):
        self.two_branches()
        self.allowed('git push origin :', 'git push origin +:')  # the remote has neither branch
        for command in ("git push origin 'refs/heads/*:refs/heads/*'", "git push origin '+refs/heads/s*'",
                        'git push --mirror origin'):
            self.refused(command)
        self.git('update-ref', 'refs/remotes/origin/side', 'main')
        for command in ('git push origin :', 'git push origin +:'):
            self.refused(command)
        self.git('checkout', '-q', 'side')
        self.allowed("git push origin 'refs/heads/m*:refs/heads/m*'")  # no fall back to HEAD
        self.git('checkout', '-q', 'main')
        self.git('update-ref', 'refs/other/x', 'side')
        self.git('branch', '-q', '-D', 'side')
        self.refused('git push --mirror origin')  # every ref, not only branches and tags

    def test_h2_configured_push_refspecs_and_mirror(self):
        self.two_branches()
        self.allowed('git push')
        self.git('config', 'remote.origin.push', 'refs/heads/side:refs/heads/side')
        self.refused('git push')
        self.refused('git push origin')
        self.allowed('git push origin main')
        self.git('config', '--unset', 'remote.origin.push')
        self.git('config', 'remote.origin.mirror', 'true')
        self.refused('git push')

    def test_h3_an_unterminated_heredoc_hides_nothing(self):
        self.commit(author=self.BAD)
        for command in ('echo $((1<<n))\ngit push', 'cat <<E\ntext\ngit push origin main',
                        'cat <<A <<B\nA\ngit push'):
            self.refused(command)
        self.allowed("cat <<'E'\ngit push\nE")

    def tag(self, name, email, at='HEAD'):
        self.git('tag', '-a', '-m', 't', name, at, GIT_COMMITTER_EMAIL=email)

    def test_h4_the_tagger_of_a_sent_tag(self):
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.tag('v1', self.BAD)
        self.tag('ok', self.GOOD)
        self.git('tag', 'light')
        for command in ('git push origin v1', 'git push origin refs/tags/v1', 'git push origin tag v1',
                        'git push origin v1:refs/tags/other', "git push origin 'refs/tags/*:refs/tags/*'",
                        'git push --tags origin', 'git push --follow-tags origin main', 'git push --follow-tags',
                        'git push --mirror origin'):
            reason = self.push(command)
            self.assertIsNotNone(reason, command)
            self.assertIn('1 outgoing tag', reason, command)
            self.assertNotIn(self.BAD, reason)
        self.allowed('git push', 'git push origin main', 'git push origin ok light')
        self.git('config', 'push.followTags', 'true')
        self.assertIn('1 outgoing tag', self.push('git push'))

    def test_h4_follow_tags_leaves_out_a_tag_it_would_not_send(self):
        self.two_branches()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.tag('v1', self.BAD, at='side')
        self.allowed('git push --follow-tags origin main')

    def test_h5_git_dir_from_a_prefix_or_export(self):
        self.commit(author=self.BAD)
        where = f'GIT_DIR="{self.repo}/.git"'
        for command in (f'{where} git push', f'export {where}; git push origin main',
                        f'{where} GIT_WORK_TREE="{self.repo}" git push'):
            self.refused(command, cwd=self.base)

    def test_f7_commits_public_on_another_github_remote_do_not_count(self):
        self.commit(author=self.BAD)
        self.git('remote', 'add', 'upstream', self.OTHER)
        self.git('update-ref', 'refs/remotes/upstream/main', 'HEAD')
        self.git('checkout', '-q', '-b', 'topic')
        self.commit()
        self.allowed('git push -u origin topic')
        self.git('remote', 'set-url', 'upstream', 'https://git.example.com/o/r.git')
        self.refused('git push -u origin topic')

    def test_f8_gh_repo_create_with_push(self):
        self.git('remote', 'remove', 'origin')
        self.commit(author=self.BAD)
        self.commit()
        for command in ('gh repo create x --private --source=. --push', 'gh repo create --source . --push',
                        'gh repo create x -s . --push'):
            self.refused(command)
        self.refused(f'gh repo create x --source="{self.repo}" --push', cwd=self.base)
        self.allowed('gh repo create x --source=.', 'gh repo create x --public', 'gh pr create --push')
        self.git('remote', 'add', 'upstream', self.OTHER)
        self.git('update-ref', 'refs/remotes/upstream/main', 'HEAD')
        self.allowed('gh repo create x --source=. --push')

    def test_f9_pushd_and_shell_keywords(self):
        self.commit(author=self.BAD)
        self.refused('pushd repo >/dev/null && git push', cwd=self.base)
        for command in ('if git push; then :; fi', 'while ! git push; do :; done', 'until git push; do :; done',
                        'if false; then :; elif git push; then :; fi', '! git push', 'time git push'):
            self.refused(command)
        self.allowed('pushd repo && popd && git push', cwd=self.base)

    def test_m1_a_branch_switched_to_by_the_same_command_is_the_one_checked(self):
        self.commit()
        self.git('push', '-q', 'origin', 'main')
        self.git('checkout', '-q', '-b', 'feat')
        self.commit()
        self.git('push', '-q', '-u', 'origin', 'feat')
        self.commit(author=self.BAD)
        self.git('checkout', '-q', 'main')
        for command in ('git checkout feat && git push', 'git switch feat && git push -u origin HEAD',
                        'git checkout -b new feat && git push -u origin new',
                        'git switch -c new feat && git push -u origin new', 'git checkout -q feat; git push origin @'):
            self.refused(command)
        self.allowed('git push', 'git checkout no-such-branch && git push', 'git checkout feat -- f && git push',
                     'git checkout -b new && git push -u origin new')
        self.git('checkout', '-q', 'feat')
        self.allowed('git checkout main && git push', 'git switch main && git push origin HEAD')
        self.refused('git checkout -b new && git push -u origin new')

    def test_m2_a_cherry_pick_without_a_commit_adds_no_picked_commit(self):
        self.commit()
        self.git('checkout', '-q', '-b', 'feat')
        self.commit(author=self.BAD)
        self.git('checkout', '-q', 'main')
        self.git('config', 'user.email', self.GOOD)
        with unittest.mock.patch.dict(os.environ):
            os.environ.pop('GIT_AUTHOR_EMAIL', None)
            os.environ.pop('GIT_COMMITTER_EMAIL', None)
            self.allowed('git cherry-pick -n feat && git commit -m x && git push',
                         'git cherry-pick --no-commit feat && git commit -m x && git push')
            self.refused('git cherry-pick feat && git push')

    def test_f10_the_message_covers_a_new_branch(self):
        self.commit(author=self.BAD)
        reason = self.refused()
        self.assertIn('--root', reason)
        self.assertIn('separate commands', reason)
        self.assertNotIn(self.BAD, reason)

    def no_env_ident(self, email=BAD):
        """git takes the configured email, which is `email`."""
        os.environ.pop('GIT_AUTHOR_EMAIL', None)  # setUp's patch.dict puts them back
        os.environ.pop('GIT_COMMITTER_EMAIL', None)
        self.git('config', 'user.email', email)

    def side(self):
        """A clean, pushed main and a branch `side` with one commit by a bad author."""
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.git('checkout', '-q', '-b', 'side')
        self.commit(author=self.BAD)
        self.git('checkout', '-q', 'main')

    def test_g1_a_remote_added_or_changed_by_the_same_command(self):
        self.git('remote', 'remove', 'origin')
        self.commit(author=self.BAD)
        for command in ('git remote add origin git@github.com:o/r.git && git branch -M main && git push -u origin main',
                        f'git remote add gh {self.URL} && git push gh main',
                        f'git remote add -f -t main origin {self.URL}; git push'):
            self.refused(command)
        self.allowed('git remote add origin https://git.example.com/o/r.git && git push origin main')
        self.git('remote', 'add', 'origin', 'https://git.example.com/o/r.git')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')  # public there, not on github
        for command in (f'git remote set-url origin {self.URL} && git push origin main',
                        f'git remote set-url --push origin {self.URL} && git push origin main',
                        f'git remote add gh {self.URL} && git push gh main'):
            self.refused(command)
        self.allowed('git push origin main', f'git push origin main && git remote set-url origin {self.URL}')
        other = os.path.join(self.base, 'other')
        self.git('init', '-q', other, cwd=self.base)
        self.allowed(f'git -C "{other}" remote add gh {self.URL} && git push gh main')
        self.git('remote', 'set-url', 'origin', self.URL)
        self.git('update-ref', '-d', 'refs/remotes/origin/main')
        self.allowed('git remote set-url origin https://git.example.com/o/r.git && git push origin main')

    def test_g2_git_config_earlier_in_the_command(self):
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.no_env_ident()
        for flag in ('', '--local '):
            self.allowed(f'git config {flag}user.email {self.GOOD} && git commit -m x && git push')
        self.refused(f'git config --global user.email {self.GOOD} && git commit -m x && git push')  # local wins
        self.git('config', '--unset', 'user.email')
        self.allowed(f'git config --global user.email {self.GOOD} && git commit -m x && git push')
        self.git('config', 'user.email', self.GOOD)
        for flag in ('', '--local '):
            self.refused(f'git config {flag}user.email {self.BAD} && git commit -m x && git push')
        self.allowed(f'git config --global user.email {self.BAD} && git commit -m x && git push',
                     'git config user.email && git commit -m x && git push')

    def test_g3_env_prefixes_and_exports(self):
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        for email, configured, check in ((self.GOOD, self.BAD, self.allowed), (self.BAD, self.GOOD, self.refused)):
            self.no_env_ident(configured)
            both = f'GIT_AUTHOR_EMAIL={email} GIT_COMMITTER_EMAIL={email}'
            for command in (f'{both} git commit -m x && git push', f'export {both}; git commit -m x && git push',
                            f'env {both} git commit -m x && git push'):
                check(command)
        self.no_env_ident(self.GOOD)
        self.allowed(f'GIT_AUTHOR_EMAIL={self.BAD} git status && git commit -m x && git push',
                     f'(export GIT_AUTHOR_EMAIL={self.BAD}); git commit -m x && git push',
                     'GIT_AUTHOR_EMAIL="$E" git commit -m x && git push')

    def test_g4_commit_author(self):
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.no_env_ident(self.GOOD)
        for flag in (f'--author="t <{self.BAD}>"', f'--author "t <{self.BAD}>"'):
            self.refused(f'git commit {flag} -m x && git push')
        self.allowed('git commit --author=someone -m x && git push',
                     f'git commit -m "--author=t <{self.BAD}>" && git push')
        self.no_env_ident()
        self.refused('git commit --author=someone -m x && git push')
        self.refused(f'git commit --author="t <{self.GOOD}>" -m x && git push')  # the committer is still bad

    def test_g5_cherry_pick_rebase_and_pull_refs(self):
        self.side()
        self.no_env_ident(self.GOOD)
        for command in ('git cherry-pick side && git push', 'git cherry-pick -x main..side && git push',
                        'git rebase side && git push', 'git rebase --onto side main && git push',
                        'git pull . side && git push', 'git pull --no-rebase . side && git push'):
            self.refused(command)
        self.allowed('git cherry-pick nope && git push', 'git rebase nope && git push', 'git pull . nope && git push',
                     'git cherry-pick --abort && git push')
        self.git('checkout', '-q', 'side')
        self.commit()
        self.git('checkout', '-q', 'main')
        self.allowed('git cherry-pick side && git push')  # only the picked commit, not what is under it
        self.git('checkout', '-q', '-b', 'by-committer')
        self.commit(committer=self.BAD)
        self.git('checkout', '-q', 'main')
        self.allowed('git cherry-pick by-committer && git push')  # the pick gets a new committer
        other = os.path.join(self.base, 'other')
        self.git('clone', '-q', self.repo, other, cwd=self.base)
        self.git('commit', '-q', '--allow-empty', '-m', 'c', cwd=other, GIT_AUTHOR_EMAIL=self.BAD,
                 GIT_COMMITTER_EMAIL=self.GOOD)
        self.refused(f'git pull "{other}" main && git push')  # commits this repo does not have yet
        self.git('update-ref', 'refs/remotes/elsewhere/side', 'side~')
        self.git('config', 'remote.elsewhere.url', 'https://git.example.com/o/r.git')
        self.refused('git pull elsewhere side && git push')

    def test_g6_a_squash_merge_takes_no_commits(self):
        self.side()
        self.no_env_ident(self.GOOD)
        self.allowed('git merge --squash side && git commit -m x && git push',
                     'git merge --message side main && git push')
        self.no_env_ident()
        self.allowed('git merge --squash side && git push')
        self.refused('git merge --squash side && git commit -m x && git push')

    def test_g7_a_url_push_excludes_only_github_tracking_refs(self):
        self.commit(author=self.BAD)
        self.git('remote', 'set-url', 'origin', 'https://gitlab.com/o/r.git')
        self.git('config', '--unset', 'remote.origin.pushurl')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.refused(f'git push {self.URL} main')
        self.git('remote', 'add', 'hub', self.OTHER)
        self.git('update-ref', 'refs/remotes/hub/main', 'HEAD')
        self.allowed(f'git push {self.URL} main')

    def test_g8_a_github_url_with_a_variable_in_it(self):
        self.git('remote', 'remove', 'origin')
        self.commit(author=self.BAD)
        for url in ('https://x-access-token:$TOKEN@github.com/o/r.git', 'git@github.com:$OWNER/r.git',
                    'https://github.com/$(whoami)/r.git', 'https://${T}@github.com/o/r'):
            self.refused(f'git push "{url}" main')
        self.allowed('git push "https://$TOKEN@gitlab.com/o/r.git" main', 'git push "git@notgithub.com:$O/r" main')

    def test_r1_a_pull_does_not_change_which_repo_the_push_reads(self):
        self.commit()
        other = os.path.join(self.base, 'other')
        self.git('clone', '-q', self.repo, other, cwd=self.base)
        self.git('commit', '-q', '--allow-empty', '-m', 'c', cwd=other, GIT_AUTHOR_EMAIL=self.BAD,
                 GIT_COMMITTER_EMAIL=self.GOOD)
        self.no_env_ident(self.GOOD)
        self.refused(f'git -C "{self.repo}" pull "{other}" main && GIT_DIR="{self.repo}/.git" git push origin main',
                     cwd=self.base)

    def test_r2_a_tab_in_a_tagger_email_does_not_open_the_guard(self):
        self.commit(author=self.BAD)
        head = self.git('rev-parse', 'HEAD').strip()
        body = f'object {head}\ntype commit\ntag v1\ntagger t <a\tb@example.com> 1700000000 +0000\n\nm\n'
        sha = subprocess.run(['git', 'hash-object', '-t', 'tag', '-w', '--stdin', '--literally'], cwd=self.repo,
                             input=body, check=True, capture_output=True, text=True).stdout.strip()
        self.git('update-ref', 'refs/tags/v1', sha)
        reason = self.push('git push --tags origin main')
        self.assertIsNotNone(reason)
        self.assertIn('1 outgoing commit and 1 outgoing tag', reason)

    def test_r2_a_failing_tag_check_keeps_the_bad_commits(self):
        self.commit(author=self.BAD)
        with unittest.mock.patch.object(pushguard, 'bad_tags', side_effect=subprocess.TimeoutExpired('git', 1)):
            self.refused('git push --tags origin main')

    def test_r3_push_default_matching_skips_a_local_only_branch(self):
        self.side()
        self.git('push', '-q', 'origin', 'main')
        self.git('config', 'push.default', 'matching')
        self.allowed('git push', 'git push origin', 'git push origin :')

    def test_r3_push_default_matching_checks_a_branch_both_sides_have(self):
        self.side()
        self.git('push', '-q', 'origin', 'main', 'side~1:refs/heads/side')
        self.allowed('git push origin main')
        self.git('config', 'push.default', 'matching')
        for command in ('git push', 'git push origin :'):
            self.refused(command)
        self.git('config', 'remote.origin.push', 'refs/heads/main')  # a configured refspec wins
        self.allowed('git push')

    def test_r3_matching_reads_a_branch_the_command_moves(self):
        self.side()
        self.git('push', '-q', 'origin', 'main')
        self.refused('git checkout -B main side && git push origin :')

    def test_r4_a_broad_glob_checks_tags(self):
        self.commit()
        self.git('tag', '-a', '-m', 'm', 'v1', GIT_COMMITTER_EMAIL=self.BAD)
        for command in ("git push origin 'refs/*:refs/*'", "git push origin 'refs/t*:refs/t*'"):
            reason = self.push(command)
            self.assertIsNotNone(reason, command)
            self.assertIn('1 outgoing tag', reason, command)
        self.allowed("git push origin 'refs/heads/*:refs/heads/*'")
        self.git('config', 'remote.origin.push', 'refs/*:refs/*')
        reason = self.push('git push origin')
        self.assertIsNotNone(reason)
        self.assertIn('1 outgoing tag', reason)

    def test_r5_a_work_tree_that_looks_bare_is_still_read(self):
        self.commit(author=self.BAD)
        for folder in (self.repo, os.path.join(self.repo, 'sub')):
            for name in ('objects', 'refs'):
                os.makedirs(os.path.join(folder, name))
            open(os.path.join(folder, 'HEAD'), 'w').close()
            self.refused(cwd=folder)

    def test_r6_a_tab_in_an_author_email_keeps_the_cherry_pick_check(self):
        self.commit()
        self.git('checkout', '-q', '-b', 'side')
        self.commit(author='a\tb@example.com')
        self.git('checkout', '-q', 'main')
        self.no_env_ident(self.GOOD)
        self.refused('git cherry-pick --allow-empty side && git push origin main')

    def test_r6_an_empty_dot_git_does_not_hide_a_bare_repo(self):
        self.commit(author=self.BAD)
        mirror = os.path.join(self.base, 'mirror.git')
        self.git('clone', '-q', '--bare', self.repo, mirror, cwd=self.base)
        self.git('--git-dir', mirror, 'remote', 'set-url', 'origin', self.URL)
        self.refused(cwd=mirror)
        os.mkdir(os.path.join(mirror, '.git'))
        self.refused(cwd=mirror)

    def test_r6_a_failing_merged_tag_call_keeps_the_bad_tags(self):
        self.commit()
        self.git('tag', '-a', '-m', 'm', 'v1', GIT_COMMITTER_EMAIL=self.BAD)
        real = pushguard.git_in(self.repo, [])

        def git(*a):
            if any(word.startswith('--merged=') for word in a):
                raise subprocess.TimeoutExpired('git', 1)
            return real(*a)
        self.assertEqual(pushguard.bad_tags(git, {'refs/tags'}, ['HEAD']), {'refs/tags/v1'})

    def test_the_script_refuses_and_is_silent_on_bad_input(self):
        def run(stdin):
            r = subprocess.run([sys.executable, os.path.join(HERE, 'pushguard.py')], input=stdin, capture_output=True,
                               text=True, timeout=30)
            return r.returncode, r.stdout, r.stderr
        self.commit(author=self.BAD)
        good = pre('Bash', 's1', cwd=self.repo, tool_input={'command': 'git push'})
        code, out, err = run(json.dumps(good))
        self.assertEqual((code, json.loads(out)['hookSpecificOutput']['permissionDecision'], err), (0, 'deny', ''))
        for bad in ('', 'not json', '[]', '{}', 'null', '5', json.dumps(dict(good, tool_input=5)),
                    json.dumps(dict(good, tool_input={'command': 7})), json.dumps(dict(good, cwd=5)),
                    json.dumps(dict(good, cwd='/nonexistent')), json.dumps(dict(good, tool_name='Write')),
                    json.dumps(dict(good, hook_event_name='PostToolUse'))):
            self.assertEqual(run(bad), (0, '', ''), bad)
