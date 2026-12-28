#!/usr/bin/env python3
"""Offline tests for invariants.py: python3 <this folder>/test_invariants.py  (no model calls, no network)."""
import io, json, os, shutil, subprocess, sys, tempfile, time, unittest, unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
TMP = tempfile.mkdtemp()
STATE = os.path.join(TMP, 'state')
os.makedirs(STATE)
os.environ.update(CLAUDE_GUARD_STATE=STATE, CLAUDE_GUARD_PS=os.devnull, CLAUDE_CODE_ENTRYPOINT='cli', CLAUDE_UNATTENDED='')
sys.path.insert(0, HERE)
import invariants  # noqa: E402

SCRIPT = os.path.join(HERE, 'invariants.py')
# Fixtures are built by joining parts, so this file itself holds no secret a scan would find.
FAKE = {'aws': 'AKIA' + 'Q' * 16, 'github': 'gh' + 'p_' + 'a1' * 18, 'github_pat': 'github' + '_pat_' + 'B' * 30,
        'anthropic': 'sk-' + 'ant-' + 'api03-' + 'x' * 30, 'openai': 'sk-' + 'proj' + 'Z' * 40,
        'slack': 'xo' + 'xb-' + '1234567890-abcdef', 'google': 'AI' + 'za' + 'S' * 35,
        'key': '-----BEGIN ' + 'RSA PRIVATE' + ' KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----'}


def payload(tool='Bash', sid='s-on', cwd=None, **tool_input):
    return {'hook_event_name': 'PreToolUse', 'session_id': sid, 'tool_name': tool, 'cwd': cwd or REPO,
            'tool_input': tool_input}


def run(stdin, env=None):
    """The hook as Claude Code runs it: JSON on stdin. Returns (exit code, decision or None, reason or stderr)."""
    r = subprocess.run([sys.executable, SCRIPT], input=stdin, capture_output=True, text=True, timeout=30,
                       env=dict(os.environ, **(env or {})))
    if r.returncode != 0 or not r.stdout.strip():
        return r.returncode, None, r.stderr
    out = json.loads(r.stdout)['hookSpecificOutput']
    return r.returncode, out['permissionDecision'], out['permissionDecisionReason']


def decide(hook):
    """In process: (decision or None, reason)."""
    got = invariants.check(hook)
    return got if got else (None, '')


open(os.path.join(STATE, 'handslevel-s-off'), 'w').close()   # chat s-off is hands off
REPO = os.path.join(TMP, 'repo')   # a clean repo, so a commit in a command can be scanned
subprocess.run(['git', 'init', '-q', REPO], check=True)

SWEEPING = ['git reset --hard', 'git reset --hard HEAD~1', 'git checkout .', 'git checkout -- .', 'git checkout -f main',
            'git checkout --force main', 'git switch -f main', 'git switch --discard-changes main', 'git restore .',
            'git restore', 'git restore --staged .', 'git restore -s HEAD~1', 'git stash', 'git stash push -m x',
            'git stash save wip', 'git stash -u', 'git stash pop', 'git clean -fd', 'git clean -n', 'git add -A',
            'git add --all', 'git add .', 'git add -u', 'git add --update', 'git add -Av', 'git add :/', 'git add *',
            'git commit -a -m x', 'git commit --all -m x', 'git commit -am x', 'git commit -qam x',
            'git worktree add ../x', 'git worktree add -b feature ../x main', 'git -C repo add -A',
            'git -c core.x=y add .', 'cd sub && git add .', 'bash -c "git add -A"', "sh -lc 'git stash'",
            'eval git reset --hard', 'sudo git clean -fdx', 'FOO=1 git add .', '(git stash)', 'echo $(git stash)',
            'echo "$(git checkout .)"', 'echo `git add -A`', 'env GIT_DIR=x git add -A', 'echo hi; git checkout -- .',
            'false || git restore .', 'git status\ngit reset --hard', 'GIT reset --hard', '/usr/bin/git add -A',
            'command git add .', 'nohup git clean -f &', 'timeout 10 git stash', 'xargs git add -A',
            'git add . && git commit -m x', 'if true; then git stash; fi', 'git reset --hard # tidy up']
# Review round 1: long option prefixes (F1), whole-tree pathspecs (F2), aliases in the command (F3), stash pathspec (F4),
# quotes inside the name (F5), a here-string into a shell (F8).
SWEEPING_R1 = ['git reset --ha', 'git reset --hard=HEAD', 'git add --a', 'git add --al', 'git add --upd',
               'git add --all=true', 'git checkout --forc main', 'git switch --discard main', 'git checkout ./.',
               'git add ./.', 'git add src/..', "git add ':!foo'", "git add ':(exclude)foo'", "git restore ':(glob)**'",
               "git add ':(glob)*'", "git restore ':(top).'", 'git checkout -- "$PWD"', 'git checkout HEAD~1 -- $(pwd)',
               'git checkout -- ../repo', "git -c alias.x='reset --hard' x", 'git -calias.x=reset x --hard',
               "git -c alias.p='!git add -A' p", 'git stash -- list', 'g"i"t reset --hard', "bash <<< 'git reset --hard'"]

ALLOWED = ['git status', 'git diff', 'git diff --cached', 'git log --oneline -5', 'git add a.py b.py',
           'git add -- a.py', 'echo "git push origin main"', "echo 'git reset --hard'", 'git stash list',
           'git stash show -p', 'git checkout -b feature', 'git checkout main', 'git checkout -- a.py',
           'git restore a.py', 'git restore --staged a.py', 'git switch main', 'git switch -c topic',
           'grep -rn "git push" .', 'git log --grep="git push"', 'cat <<EOF\ngit push\ngit add -A\nEOF',
           'ls -la', 'python3 x.py', 'gh pr view 1', 'gh pr list', 'gh api repos/o/r', 'gh api -X GET search/code',
           'kubectl get pods', 'terraform plan', 'aws s3 ls', 'gcloud config set project x', 'npm install', 'npm test',
           'docker build .', 'vercel dev', 'git reset HEAD a.py', 'git reset --soft HEAD~1', 'git worktree list',
           'echo "use git add -u" > notes.txt', 'git branch -D old', 'printf "%s" "git clean"', 'echo a#b',
           'echo "héllo ✓"', '', '   ', 'git commit --amend --no-edit']
ALLOWED_R1 = ['git add src/a.py', "git add ':!foo' a.py", 'git checkout ../other -- a.py', 'git -c alias.st=status st',
              'npm run build', 'npm un left-pad', 'gh pr -R a/b view 1', 'vercel env ls', 'vercel env pull',
              'vercel domains ls', 'find . -name "*.py" -exec grep -n x {} \\;', 'npx prettier --check .',
              "echo 'git status' | bash", 'git stash list', 'git reset --soft HEAD~1', 'docker build -t x .']

SURFACE = ['git push', 'git push origin main', 'git push --force-with-lease', 'git -C x push', 'cd a && git push',
           'bash -c "git push"', 'git commit -m x && git push', 'GIT_SSH_COMMAND=ssh git push', 'git push 🚀',
           'npm publish', 'npm publish --access public', 'pnpm publish', 'yarn publish', 'yarn npm publish',
           'twine upload dist/*', 'cargo publish', 'gem push x.gem', 'docker push img:1', 'vercel', 'vercel --prod',
           'vercel deploy', 'netlify deploy --prod', 'fly deploy', 'flyctl launch', 'firebase deploy',
           'wrangler deploy', 'wrangler pages deploy out', 'railway up', 'heroku create', 'heroku apps:create x',
           'terraform apply', 'terraform destroy -auto-approve', 'pulumi up', 'pulumi destroy', 'cdk deploy',
           'kubectl apply -f x.yaml', 'kubectl create ns x', 'kubectl delete pod x', 'aws ec2 run-instances --count 1',
           'aws s3api create-bucket --bucket x', 'aws lambda create-function --function-name f',
           'aws --region us-east-1 cloudformation deploy', 'gcloud compute instances create vm1', 'gcloud run deploy',
           'az group create -n x', 'az vm create -n v', 'gh pr create --fill', 'gh pr merge 1', 'gh pr comment 1 -b x',
           'gh issue create -t x', 'gh issue comment 1 -b x', 'gh release create v1', 'gh repo create o/x',
           'gh gist create f.txt', 'gh api -X POST repos/o/r/issues', 'gh api --method PATCH repos/o/r',
           'gh api -XDELETE repos/o/r', 'gh api repos/o/r/issues -f title=x', 'sudo -u me npm publish']
# Review round 1: options before the verb and verb prefixes (F6), package runners, find -exec, coproc and functions (F7),
# here-strings, pipes and options before -c (F8), billable or outward verbs (F9).
SURFACE_R1 = ['npm --registry x publish', 'npm publ', 'npm pu', 'gh pr -R a/b create', 'gh -R a/b pr create',
              'gh --repo a/b pr create', 'yarn workspace a npm publish', 'npx vercel deploy', 'npx vercel',
              'bunx vercel --prod', 'pnpm dlx vercel deploy', 'npx -y wrangler deploy', 'find . -exec git push \\;',
              'coproc git push', 'function f { git push; }; f', "bash <<< 'git push'", "echo 'git push' | bash",
              "echo 'git push' | sh -s", "bash -c -x 'git push'", "bash -o errexit -c 'git push'",
              'vercel domains buy x', 'vercel domains add x', 'vercel dns add x', 'vercel env add X', 'vercel env rm X',
              'gh codespace create', 'docker build --push .', 'git subtree push', 'git lfs push']

MCP_SURFACE = ['mcp__claude_ai_Gmail__send_email', 'mcp__slack__post_message', 'mcp__slack__slack_post_message',
               'mcp__github__create_pull_request', 'mcp__claude_ai_Google_Drive__trash_file',
               'mcp__claude_ai_Google_Drive__share_file', 'mcp__vercel__deploy_to_vercel', 'mcp__notion__delete_page',
               'mcp__github__add_issue_comment', 'mcp__github__merge_pull_request', 'mcp__x__publishPost',
               'mcp__claude-artifacts__delete_artifact', 'mcp__slack__slack_schedule_message',
               'mcp__claude_ai_Google_Calendar__create_event', 'mcp__notion__notion-create-pages']
MCP_ALLOWED = ['mcp__claude-artifacts__create_artifact', 'mcp__claude-artifacts__publish',
               'mcp__claude-artifacts__update_artifact', 'mcp__claude_ai_Gmail__create_draft',
               'mcp__github__get_issue', 'mcp__plugin_playwright_playwright__browser_click', 'mcp__posthog__query_run',
               'mcp__claude_ai_Gmail__search_threads', 'mcp__codegraph__codegraph_explore']


class Commands(unittest.TestCase):
    def test_sweeping_git_is_refused_at_every_level(self):
        for sid, env in (('s-on', {}), ('s-off', {}), ('s-on', {'CLAUDE_UNATTENDED': '1'})):
            with unittest.mock.patch.dict(os.environ, env):
                for command in SWEEPING:
                    decision, reason = decide(payload(sid=sid, command=command))
                    self.assertEqual(decision, 'deny', (sid, env, command))
                    self.assertIn('named paths', reason, command)
                    self.assertIn('run it themselves', reason, command)

    def test_subagents_are_refused_too(self):
        for command in ('git add -A', 'git stash'):
            hook = dict(payload(command=command), agent_id='a1', agent_type='worker-sonnet')
            self.assertEqual(decide(hook)[0], 'deny', command)

    def test_plain_and_named_commands_pass(self):
        for sid in ('s-on', 's-off'):
            for command in ALLOWED:
                self.assertEqual(decide(payload(sid=sid, command=command)), (None, ''), (sid, command))

    def test_surface_effects_ask_under_hands_on(self):
        for command in SURFACE:
            decision, reason = decide(payload(command=command))
            self.assertEqual(decision, 'ask', command)
            self.assertTrue(reason.strip(), command)

    def test_surface_effects_are_refused_under_hands_off_and_unattended(self):
        for command in SURFACE:
            decision, reason = decide(payload(sid='s-off', command=command))
            self.assertEqual(decision, 'deny', command)
            self.assertIn('waits for the user', reason)
            self.assertIn('list it as waiting', reason)
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_UNATTENDED': '1'}):
            for command in SURFACE:
                self.assertEqual(decide(payload(command=command))[0], 'deny', command)

    def test_review_round_1_sweeps_are_refused(self):
        for command in SWEEPING_R1:
            self.assertEqual(decide(payload(command=command))[0], 'deny', command)

    def test_review_round_1_plain_commands_pass(self):
        for command in ALLOWED_R1:
            self.assertEqual(decide(payload(command=command)), (None, ''), command)

    def test_review_round_1_surface_effects_ask(self):
        for command in SURFACE_R1:
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)
            self.assertEqual(decide(payload(sid='s-off', command=command))[0], 'deny', command)

    def test_the_ask_names_the_effect(self):
        self.assertIn('git push', decide(payload(command='git push origin main'))[1])
        self.assertIn('npm publish', decide(payload(command='npm publish'))[1])
        self.assertIn('gh pr create', decide(payload(command='gh pr create'))[1])

    def test_sweeping_beats_surface(self):
        self.assertEqual(decide(payload(command='git add -A && git push'))[0], 'deny')

    def test_commit_messages_that_mention_commands_pass(self):
        repo = make_repo(self)
        for command in ('git commit -m "fix: never git push or git add -A here" -- a.py',
                        "git commit -m 'git reset --hard was the bug'", 'git commit -ma',
                        "git commit -F - <<'EOF'\nmention git push and git stash\nEOF",
                        'git commit -m "$(printf done)"'):
            self.assertEqual(decide(payload(cwd=repo, command=command)), (None, ''), command)


class Mcp(unittest.TestCase):
    def test_outward_mcp_tools_ask_or_are_refused(self):
        for tool in MCP_SURFACE:
            self.assertEqual(decide(payload(tool=tool))[0], 'ask', tool)
            self.assertEqual(decide(payload(tool=tool, sid='s-off'))[0], 'deny', tool)

    def test_other_mcp_tools_pass(self):
        for tool in MCP_ALLOWED:
            for sid in ('s-on', 's-off'):
                self.assertEqual(decide(payload(tool=tool, sid=sid)), (None, ''), tool)


def make_repo(test):
    repo = tempfile.mkdtemp(dir=TMP)
    test.addCleanup(shutil.rmtree, repo, True)
    def git(*a):
        subprocess.run(['git', '-C', repo, *a], check=True, capture_output=True,
                       env=dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@e', GIT_COMMITTER_NAME='t',
                                GIT_COMMITTER_EMAIL='t@e'))
    git('init', '-q')
    with open(os.path.join(repo, 'a.py'), 'w') as f:
        f.write('x = 1\n')
    git('add', 'a.py')
    git('commit', '-qm', 'one')
    test.git = git
    return repo


def write(repo, rel, text):
    path = os.path.join(repo, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)
    return path


class Secrets(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo(self)

    def test_each_pattern_in_the_staged_diff_is_refused_at_every_level(self):
        for name, secret in FAKE.items():
            write(self.repo, 'conf.txt', f'token = {secret}\n')
            self.git('add', 'conf.txt')
            for sid in ('s-on', 's-off'):
                decision, reason = decide(payload(sid=sid, cwd=self.repo, command='git commit -m "add conf"'))
                self.assertEqual(decision, 'deny', (name, sid))
                self.assertIn('secret', reason)
                self.assertNotIn(secret[6:], reason)   # never prints the secret

    def test_a_clean_staged_diff_passes(self):
        write(self.repo, 'b.py', 'y = 2  # sk-short\n')
        self.git('add', 'b.py')
        self.assertEqual(decide(payload(cwd=self.repo, command='git commit -m b')), (None, ''))

    def test_removing_a_secret_passes(self):
        write(self.repo, 'c.txt', FAKE['aws'] + '\n')
        self.git('add', 'c.txt')
        self.git('commit', '-qm', 'oops')
        write(self.repo, 'c.txt', 'gone\n')
        self.git('add', 'c.txt')
        self.assertEqual(decide(payload(cwd=self.repo, command='git commit -m fix')), (None, ''))

    def test_named_paths_are_scanned(self):
        write(self.repo, 'a.py', f'KEY = "{FAKE["github"]}"\n')   # tracked, changed, not staged
        for command in ('git commit -m x -- a.py', 'git commit --only a.py -m x', 'git commit -m x a.py'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command))[0], 'deny', command)

    def test_a_file_added_in_the_same_command_is_scanned(self):
        write(self.repo, 'new.env', f'SLACK={FAKE["slack"]}\n')
        decision, _ = decide(payload(cwd=self.repo, command='git add new.env && git commit -m env'))
        self.assertEqual(decision, 'deny')
        sub = write(self.repo, 'sub/k.pem', FAKE['key'])
        decision, _ = decide(payload(cwd=self.repo, command=f'cd sub && git add k.pem && git commit -m k'))
        self.assertEqual(decision, 'deny')
        os.remove(sub)

    def test_git_dir_and_pushd_pick_the_repo_that_is_scanned(self):
        inner = os.path.join(self.repo, 'inner')
        subprocess.run(['git', 'init', '-q', inner], check=True)
        write(inner, 'k.txt', FAKE['aws'] + '\n')
        subprocess.run(['git', '-C', inner, 'add', 'k.txt'], check=True)
        for command in ('GIT_DIR=inner/.git GIT_WORK_TREE=inner git commit -m x',
                        'env GIT_DIR=inner/.git GIT_WORK_TREE=inner git commit -m x',
                        'export GIT_DIR=inner/.git GIT_WORK_TREE=inner; git commit -m x',
                        'pushd inner; git commit -m x', 'git -Cinner commit -m x'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command))[0], 'deny', command)

    def test_a_no_diff_attribute_does_not_hide_a_staged_secret(self):
        write(self.repo, '.gitattributes', '*.cfg -diff\n')
        write(self.repo, 'a.cfg', FAKE['aws'] + '\n')
        self.git('add', '.gitattributes', 'a.cfg')
        self.assertEqual(decide(payload(cwd=self.repo, command='git commit -m x'))[0], 'deny')

    def test_other_verbs_that_commit_the_index_are_scanned(self):
        write(self.repo, 'conf.txt', FAKE['aws'] + '\n')
        self.git('add', 'conf.txt')
        for command in ('git merge --continue', 'git rebase --continue', 'git cherry-pick --continue',
                        'git revert --continue', 'git am --continue', 'git commit-tree HEAD^{tree} -m x',
                        'git -c alias.ci=commit ci -m x'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command))[0], 'deny', command)

    def test_git_errors_fail_closed(self):
        plain = tempfile.mkdtemp(dir=TMP)
        decision, reason = decide(payload(cwd=plain, command='git commit -m x'))
        self.assertEqual(decision, 'deny')
        self.assertIn('could not', reason)

    def test_the_real_files_of_this_repo_hold_no_pattern(self):
        for name in ('invariants.py', 'test_invariants.py'):
            with open(os.path.join(HERE, name)) as f:
                self.assertEqual(invariants.secret_hits(f.read()), [], name)


class Decisions(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp(dir=TMP)
        self.invariant = write(self.repo, 'docs/decisions/0001-no-push.md',
                               '# 1. No push\n\nStatus: Accepted\nInvariant: yes (you, 2026-12-26)\n\nBody\n')
        self.plain = write(self.repo, 'docs/decisions/0002-style.md', '# 2. Style\n\nStatus: Accepted\n')
        self.late = write(self.repo, 'docs/decisions/0003-late.md', '# 3\n' + 'x\n' * 12 + 'Invariant: yes\n')

    def test_editing_an_invariant_adr_asks_or_is_refused(self):
        for tool, field in (('Edit', 'file_path'), ('Write', 'file_path'), ('MultiEdit', 'file_path'),
                            ('NotebookEdit', 'notebook_path')):
            for path in (self.invariant, 'docs/decisions/0001-no-push.md'):
                hook = payload(tool=tool, cwd=self.repo, **{field: path})
                decision, reason = decide(hook)
                self.assertEqual(decision, 'ask', (tool, path))
                self.assertIn('invariant', reason.lower())
                self.assertEqual(decide(dict(hook, session_id='s-off'))[0], 'deny', tool)

    def test_other_adrs_and_new_ones_pass(self):
        for path in (self.plain, self.late, os.path.join(self.repo, 'docs/decisions/0009-new.md'),
                     os.path.join(self.repo, 'notes.md')):
            self.assertEqual(decide(payload(tool='Write', cwd=self.repo, file_path=path)), (None, ''), path)

    def test_bash_writes_into_an_invariant_adr_are_caught(self):
        for command in ('echo x >> docs/decisions/0001-no-push.md', f'echo x > {self.invariant}',
                        "sed -i '' s/yes/no/ docs/decisions/0001-no-push.md",
                        'printf x | tee docs/decisions/0001-no-push.md', 'rm docs/decisions/0001-no-push.md'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command))[0], 'ask', command)
        for command in ('cat docs/decisions/0001-no-push.md', 'echo x >> docs/decisions/0002-style.md'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command)), (None, ''), command)


    def test_symlinks_case_and_cd_reach_the_invariant_adr(self):
        os.makedirs(os.path.join(self.repo, 'other'))
        os.symlink(self.invariant, os.path.join(self.repo, 'other/link.md'))
        os.symlink(os.path.dirname(self.invariant), os.path.join(self.repo, 'other/dlink'))
        os.symlink(self.plain, os.path.join(self.repo, 'other/plain.md'))
        paths = ['other/link.md', 'other/dlink/0001-no-push.md']
        if os.path.exists(os.path.join(self.repo, 'DOCS')):   # a case-blind file system, as on macOS
            paths += ['docs/Decisions/0001-no-push.md', 'DOCS/decisions/0001-no-push.md']
        for path in paths:
            for p in (path, os.path.join(self.repo, path)):
                self.assertEqual(decide(payload(tool='Write', cwd=self.repo, file_path=p))[0], 'ask', p)
        for command in ('cd docs/decisions && echo x > 0001-no-push.md', 'echo x > other/link.md',
                        'printf x > $PWD/docs/decisions/0001-no-push.md', 'echo x > docs/decisions/0001-*.md'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command))[0], 'ask', command)
        here = os.path.dirname(self.invariant)
        self.assertEqual(decide(payload(cwd=here, command='echo x > 0001-no-push.md'))[0], 'ask')
        self.assertEqual(decide(payload(tool='Write', cwd=self.repo, file_path='other/plain.md')), (None, ''))
        self.assertEqual(decide(payload(cwd=self.repo, command='echo x > other/plain.md')), (None, ''))

    def test_deletes_and_git_writes_of_the_invariant_adr_are_caught(self):
        for command in ('rm -rf docs/decisions', 'rm -rf docs', 'rm -r .', 'git rm docs/decisions/0001-no-push.md',
                        'git checkout HEAD~1 -- docs/decisions/0001-no-push.md',
                        'git restore -s HEAD~1 -- docs/decisions/0001-no-push.md', 'git mv docs/decisions/0001-no-push.md x',
                        'dd of=docs/decisions/0001-no-push.md if=/dev/null', 'cp -t docs/decisions 0001-no-push.md'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command))[0], 'ask', command)
        os.makedirs(os.path.join(self.repo, 'other'), exist_ok=True)
        for command in ('rm -rf other', 'git rm docs/decisions/0002-style.md', 'cp x.md docs/',
                        'cp -t docs/decisions new.md'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command)), (None, ''), command)


class Script(unittest.TestCase):
    """Through stdin, as Claude Code runs it."""

    def test_deny_ask_and_allow_through_stdin(self):
        self.assertEqual(run(json.dumps(payload(command='git add -A')))[:2], (0, 'deny'))
        self.assertEqual(run(json.dumps(payload(command='git push')))[:2], (0, 'ask'))
        self.assertEqual(run(json.dumps(payload(sid='s-off', command='git push')))[:2], (0, 'deny'))
        self.assertEqual(run(json.dumps(payload(command='git push')), {'CLAUDE_UNATTENDED': '1'})[:2], (0, 'deny'))
        self.assertEqual(run(json.dumps(payload(command='git status'))), (0, None, ''))
        self.assertEqual(run(json.dumps(payload(tool='Read', file_path='/x'))), (0, None, ''))

    def test_odd_input_fails_closed(self):
        for stdin in ('', 'not json', '[]', 'null', '5', '{"tool_name": 7}', '{}',
                      json.dumps(payload(command=['git', 'push']))):
            code, decision, err = run(stdin)
            self.assertEqual((code, decision), (2, None), stdin)
            self.assertTrue(err.strip(), stdin)

    def test_missing_optional_fields_still_decide(self):
        self.assertEqual(run(json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'git push'}}))[:2], (0, 'ask'))
        self.assertEqual(run(json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'git add .'}}))[:2], (0, 'deny'))
        self.assertEqual(run(json.dumps({'tool_name': 'Bash'})), (0, None, ''))
        self.assertEqual(run(json.dumps({'tool_name': 'Edit', 'tool_input': {}})), (0, None, ''))

    def test_unicode_and_huge_commands(self):
        self.assertEqual(run(json.dumps(payload(command='echo "żółw ✓ 🚀"')))[:2], (0, None))
        self.assertEqual(run(json.dumps(payload(command='git push 🚀'), ensure_ascii=False))[:2], (0, 'ask'))
        start = time.time()
        self.assertEqual(run(json.dumps(payload(command='echo ' + 'a' * 1_000_000)))[:2], (0, None))
        self.assertEqual(run(json.dumps(payload(command='echo ' + 'a b ' * 200_000 + '; git push')))[:2], (0, 'ask'))
        self.assertLess(time.time() - start, 20)

    def test_unbalanced_quotes_near_a_keyword_fail_closed(self):
        code, decision, _ = run(json.dumps(payload(command='git push "oops')))
        self.assertEqual((code, decision), (2, None))

    def test_an_internal_error_exits_2(self):
        stdin = io.StringIO(json.dumps(payload(command='git push')))
        err = io.StringIO()
        with unittest.mock.patch.object(invariants, 'analyse', side_effect=RuntimeError('boom')), \
                unittest.mock.patch('sys.stdin', stdin), unittest.mock.patch('sys.stderr', err), \
                self.assertRaises(SystemExit) as ended:
            invariants.main()
        self.assertEqual(ended.exception.code, 2)
        self.assertIn('invariants', err.getvalue())

    def test_an_unrelated_call_is_fast(self):
        hook = payload(command='ls -la && python3 -m pytest -q')
        start = time.perf_counter()
        for _ in range(2000):
            invariants.check(hook)
        self.assertLess(time.perf_counter() - start, 1.0)


class Install(unittest.TestCase):
    def test_install_adds_and_uninstall_removes_the_hook(self):
        base = tempfile.mkdtemp(dir=TMP)
        cfg, home, bin_ = (os.path.join(base, n) for n in ('cfg', 'home', 'bin'))
        for d in (cfg, home, bin_):
            os.makedirs(d)
        with open(os.path.join(bin_, 'claude'), 'w') as f:
            f.write(f'#!{sys.executable}\n')
        os.chmod(os.path.join(bin_, 'claude'), 0o755)
        env = dict(os.environ, HOME=home, PATH=bin_ + os.pathsep + os.environ['PATH'])

        def install(*args):
            r = subprocess.run([sys.executable, os.path.join(ROOT, 'harness', 'install.py'), '--config-dir', cfg, *args],
                               env=env, capture_output=True, text=True, timeout=180)
            self.assertEqual(r.returncode, 0, r.stderr)
        install('--skip-plugins')
        self.assertTrue(os.path.exists(os.path.join(cfg, 'harness', 'guard', 'invariants.py')))
        with open(os.path.join(cfg, 'settings.json')) as f:
            pre = json.load(f)['hooks']['PreToolUse']
        ours = [(g['matcher'], h) for g in pre for h in g['hooks'] if 'invariants.py' in h['command']]
        self.assertEqual(len(ours), 1)
        matcher, hook = ours[0]
        self.assertEqual(matcher, invariants.MATCHER)
        self.assertEqual(hook['onFailure'], 'block')
        import re
        for tool in ('Bash', 'Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'mcp__slack__post_message'):
            self.assertTrue(re.fullmatch(matcher, tool), tool)
        for tool in ('Read', 'xBash', 'Bashy', 'Agent'):
            self.assertFalse(re.search(matcher, tool), tool)
        install('--uninstall')
        path = os.path.join(cfg, 'settings.json')
        self.assertNotIn('invariants.py', open(path).read() if os.path.exists(path) else '')
        self.assertFalse(os.path.exists(os.path.join(cfg, 'harness', 'guard', 'invariants.py')))


if __name__ == '__main__':
    unittest.main()
