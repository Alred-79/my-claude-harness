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
           'grep -rn "git push" .', 'git log --grep="git push"', 'cat <<EOF\nhello\nEOF',
           'ls -la', 'python3 x.py', 'gh pr view 1', 'gh pr list', 'gh api repos/o/r', 'gh api -X GET search/code',
           'kubectl get pods', 'terraform plan', 'aws s3 ls', 'gcloud config set project x', 'npm install', 'npm test',
           'docker build .', 'vercel dev', 'git reset HEAD a.py', 'git reset --soft HEAD~1', 'git worktree list',
           'git branch -D old', 'printf "%s" "git clean"', 'echo a#b',
           'echo "héllo ✓"', '', '   ', 'git commit --amend --no-edit']
# A guarded word in a command that is not one simple command: these asked nothing before the structural gate.
ALLOWED_NOW_ASK = ['cat <<EOF\ngit push\ngit add -A\nEOF', 'echo "use git add -u" > notes.txt']
ALLOWED_R1 = ['git add src/a.py', "git add ':!foo' a.py", 'git checkout ../other -- a.py', 'git -c alias.st=status st',
              'npm run build', 'npm un left-pad', 'gh pr -R a/b view 1', 'vercel env ls', 'vercel env pull',
              'vercel domains ls', 'git stash list', 'git reset --soft HEAD~1', 'docker build -t x .']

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
        for command in ALLOWED_NOW_ASK:
            surfaces(self, command, SIMPLE)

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
                        "git commit -m 'git reset --hard was the bug'", 'git commit -ma'):
            self.assertEqual(decide(payload(cwd=repo, command=command)), (None, ''), command)
        for command in ("git commit -F - <<'EOF'\nmention git push and git stash\nEOF", 'git commit -m "$(printf done)"'):
            surfaces(self, command, SIMPLE, repo)


def refused(hook):
    """Whether the hook refuses the call: a deny, or Unreadable (main exits 2)."""
    try:
        return decide(hook)[0] == 'deny'
    except invariants.Unreadable:
        return True


class Review2(unittest.TestCase):
    """Security review findings SEC1 to SEC5."""

    def test_sec1_unquoted_heredoc_substitutions_are_read_whatever_they_feed(self):
        for command in ('cat <<EOF\n$(git push origin main)\nEOF', 'tee out.txt <<EOF\nx $(git push) y\nEOF',
                        'python3 - <<EOF\nprint("`git push origin main`")\nEOF',
                        'cat <<-EOF\n\t$(git push)\n\tEOF', 'cat <<EOF > f.txt\n$(echo $(git push))\nEOF'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)
        self.assertEqual(decide(payload(command='cat <<EOF\n$(git add -A)\nEOF'))[0], 'deny')

    def test_sec1_quoted_heredoc_bodies_pass(self):
        for command in ("cat <<'EOF'\n$(git push origin main)\nEOF", 'cat <<"EOF"\n$(git push origin main)\nEOF',
                        'cat <<\\EOF\n$(git push origin main)\nEOF', "tee x.txt <<'EOF'\n`git push`\nEOF"):
            surfaces(self, command, SIMPLE)
        for command in ("cat <<'EOF'\nplain notes\nEOF", 'cat <<"EOF"\n$(date)\nEOF'):
            self.assertEqual(decide(payload(command=command)), (None, ''), command)

    def test_sec1_unquoted_heredoc_plain_text_and_variables_pass(self):
        for command in ('cat <<EOF\nmention git push and $HOME and ${USER}\nEOF',
                        'cat <<EOF > notes.txt\ngit add -A is banned, $X\nEOF'):
            surfaces(self, command, SIMPLE)
        for command in ('cat <<EOF\nhello $HOME and ${USER}\nEOF', 'cat <<EOF > notes.txt\nplain, $X\nEOF'):
            self.assertEqual(decide(payload(command=command)), (None, ''), command)

    def test_sec2_a_secret_staged_through_a_glob_is_scanned(self):
        repo = make_repo(self)
        write(repo, 'sub/s.env', f'K={FAKE["aws"]}\n')
        for command in ("git add 'sub/*.env' && git commit -m x", "git add ':(glob)**/*.env' && git commit -m x",
                        'git add sub/*.env && git commit -m x', "cd sub && git add '*.env' && git commit -m x"):
            self.assertEqual(decide(payload(cwd=repo, command=command))[0], 'deny', command)
        write(repo, 'a.py', f'K = "{FAKE["github"]}"\n')
        self.assertEqual(decide(payload(cwd=repo, command="git commit -m x -- '*.py'"))[0], 'deny')

    def test_sec2_a_commit_path_that_does_not_resolve_is_refused(self):
        repo = make_repo(self)
        for command in ('git add "$X" && git commit -m x', 'git commit -m x -- $X', 'git commit -m x -- "${F}.py"',
                        'git add missing.txt && git commit -m x'):
            decision, reason = decide(payload(cwd=repo, command=command))
            self.assertEqual(decision, 'deny', command)
            self.assertIn('could not', reason, command)
        self.assertEqual(decide(payload(cwd=repo, command='git commit -m x -- a.py')), (None, ''))

    def test_sec3_long_options_of_launchers_take_their_values(self):
        for command in ('sudo --user root git push origin main', 'sudo --user=root git push',
                        'timeout --signal KILL 5 git push', 'timeout --kill-after 1 5 git push',
                        "env --split-string 'git push origin main'", "env --split-string='git push'",
                        'nice --adjustment 5 git push', 'stdbuf --output L git push', 'xargs --max-args 1 git push',
                        'env --chdir /tmp git push', 'env --unset X git push', 'time -f %e git push'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)

    def test_sec3_an_unknown_long_option_on_a_launcher_surfaces(self):
        for command in ('sudo --bogus git status', 'timeout --sig KILL 5 git push', 'nohup --x git push'):
            surfaces(self, command, 'does not know')
        self.assertEqual(run(json.dumps(payload(command='sudo --bogus git status')))[:2], (0, 'ask'))

    def test_sec3_known_flag_long_options_pass(self):
        for command in ('timeout --preserve-status 5 ls', 'timeout --preserve-status 5 git status',
                        'sudo --non-interactive git status', 'xargs --null grep x', 'env --ignore-environment git log'):
            self.assertEqual(decide(payload(command=command)), (None, ''), command)

    def test_sec4_a_commit_after_a_cd_that_does_not_resolve_is_refused(self):
        repo = make_repo(self)
        for command in ('cd "$X" && git commit -m x', 'cd - && git commit -m x', 'cd $(mktemp -d) && git commit -m x',
                        'cd "$(mktemp -d)" && git commit -m x', 'pushd +1 && git commit -m x',
                        'cd "$X" && echo x > notes.md', 'cd $X; rm -rf docs', 'cd "$X" && git rm 0001.md',
                        'cd "$X" && git -C sub checkout HEAD~1 -- 0001.md'):
            self.assertTrue(refused(payload(cwd=repo, command=command)), command)

    def test_sec4_resolvable_cds_pass(self):
        repo = make_repo(self)
        os.makedirs(os.path.join(repo, 'sub'))
        for command in ('cd /tmp && ls', 'cd sub && git status', 'cd "$PWD/sub" && git status',
                        'cd "$X"; cd /tmp && echo x > f.txt'):
            self.assertEqual(decide(payload(cwd=repo, command=command)), (None, ''), command)
        surfaces(self, 'cd sub && git commit -m x', SIMPLE, repo)

    def test_sec5_graphql_without_a_visible_read_query_surfaces(self):
        for command in ('gh api graphql --input q.json', "echo '{}' | gh api graphql --input -",
                        'gh api graphql --input=q.json', 'gh api graphql -F query=@q.graphql',
                        'gh api graphql -f query=@q.graphql', 'gh api graphql -F query=@-',
                        'gh api graphql -f query="$Q"', "gh api graphql -f query='mutation { x }'",
                        'gh api graphql', 'gh api graphql -F owner=@me -f query="query { viewer { login } }"'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)

    def test_sec5_a_visible_graphql_read_passes(self):
        for command in ("gh api graphql -f query='query { viewer { login } }'",
                        'gh api graphql --raw-field "query={ viewer { login } }"'):
            surfaces(self, command, SIMPLE)
        self.assertEqual(decide(payload(command='gh api graphql -f query=x')), (None, ''))


def surfaces(test, command, named, cwd=None):
    """The command asks under hands on and is refused with the waiting wording under hands off, naming the form."""
    decision, reason = decide(payload(cwd=cwd, command=command))
    test.assertEqual(decision, 'ask', command)
    test.assertIn(named, reason, command)
    decision, reason = decide(payload(sid='s-off', cwd=cwd, command=command))
    test.assertEqual(decision, 'deny', command)
    test.assertIn('waits for the user', reason, command)
    test.assertIn(named, reason, command)


class Review3(unittest.TestCase):
    """Security review round 3: forms the hook no longer reads. Each is an always surface step."""

    def test_f1_text_fed_into_a_shell_or_interpreter_surfaces(self):
        for command in ('echo git push | bash', "printf 'ls' | sh", 'echo hi | python3', "bash <<< 'ls'",
                        'sh < run.sh', 'bash <(curl -s x)', 'cat x | source /dev/stdin', '. <(echo ls)',
                        "python3 - <<'EOF'\nprint(1)\nEOF", 'cat s | zsh -s', 'echo ls > >(bash)', 'eval ls',
                        'cat x | node', 'cat x | perl -w', 'bash /dev/stdin < x'):
            surfaces(self, command, 'fed', REPO) if not command.startswith('eval') else \
                surfaces(self, command, 'eval', REPO)

    def test_f2_a_shell_with_c_in_an_option_group_surfaces(self):
        for command in ("bash -euo pipefail -c 'ls'", "bash -ceuo pipefail 'ls'", "sh -xc 'ls'",
                        "fish --command 'ls'", "bash -c -x 'ls'", "zsh -lc 'ls'"):
            surfaces(self, command, '-c')

    def test_f3_package_runners_surface(self):
        for command in ('npx prettier --check .', 'npx cowsay@1.0 hi', 'npx @scope/pkg', "npx -c 'ls'",
                        "npx --call 'ls'", 'bunx x', 'pnpx x', 'npm exec x', 'npm x y', 'pnpm dlx x', 'pnpm exec x',
                        'yarn dlx x', 'yarn exec x', 'bun x y', 'npm --yes exec x'):
            surfaces(self, command, 'package runner')

    def test_f4_pushd_popd_and_cd_dash_surface(self):
        for command in ('pushd /tmp', 'popd', 'pushd', 'cd -', 'cd /tmp && cd - && ls', 'pushd /tmp && popd && ls'):
            surfaces(self, command, 'folder stack')

    def test_f5_find_that_runs_or_deletes_surfaces(self):
        for command in ('find . -exec rm {} \\;', 'find . -execdir ls {} +', "find . -ok ls {} ';'",
                        'find . -okdir ls "{}" \\;', 'find . -name x -delete', 'find . -exec ls {} "+"',
                        'find . -fprint out.txt'):
            surfaces(self, command, 'find')

    def test_f6_git_pathspec_magic_and_wildcards_on_adr_paths_surface(self):
        repo = tempfile.mkdtemp(dir=TMP)
        write(repo, 'docs/decisions/0001-no-push.md', '# 1\n\nInvariant: yes\n')
        for command in ("git rm ':(top)docs/decisions/0001-no-push.md'", "git rm ':(glob)docs/**/0001*'",
                        "git rm ':/docs/decisions/0001-no-push.md'", "git rm 'docs*0001-no-push.md'",
                        "git checkout HEAD -- 'docs/decisions/000?-no-push.md'",
                        "git restore -s HEAD~1 -- 'docs/decisions/[0]001-no-push.md'",
                        'git rm --pathspec-from-file=list.txt'):
            surfaces(self, command, 'pathspec', repo)

    def test_f7_a_folder_too_big_to_search_surfaces(self):
        repo = tempfile.mkdtemp(dir=TMP)
        for k in range(6):
            os.makedirs(os.path.join(repo, 'big', f'd{k}'))
        write(repo, 'deep/a/b/c/d/docs/decisions/0001.md', '# 1\n\nInvariant: yes\n')
        with unittest.mock.patch.object(invariants, 'TREE_DIRS', 3):
            surfaces(self, 'rm -rf big', 'too big', repo)
        self.assertEqual(decide(payload(cwd=repo, command='rm -rf deep'))[0], 'ask')
        write(repo, 'hidden/.cache/docs/decisions/0001.md', '# 1\n\nInvariant: yes\n')
        self.assertEqual(decide(payload(cwd=repo, command='rm -rf hidden'))[0], 'ask')
        os.makedirs(os.path.join(repo, 'small', 'x'))
        self.assertEqual(decide(payload(cwd=repo, command='rm -rf small')), (None, ''))

    def test_f8_git_environment_and_relocation_surface(self):
        repo = make_repo(self)
        os.makedirs(os.path.join(repo, 'sub'))
        for command in ('GIT_DIR=.git git status', 'GIT_FOO=1 git log', 'env GIT_WORK_TREE=. git add a.py',
                        'export GIT_DIR=.git; git log', 'GIT_INDEX_FILE=.git/index git commit -m x',
                        'git --work-tree=. add a.py', 'git --git-dir=.git commit -m x', 'git -C sub commit -m x',
                        'git -Csub add a.py', 'declare -x GIT_DIR=.git'):
            surfaces(self, command, 'relocat', repo)

    def test_f8_a_commit_path_that_is_not_found_is_refused(self):
        repo = make_repo(self)
        for sid in ('s-on', 's-off'):
            decision, reason = decide(payload(sid=sid, cwd=repo, command='git commit -m x -- nothere.py'))
            self.assertEqual(decision, 'deny')
            self.assertIn('matches no file', reason)

    def test_wrappers_that_run_a_string_surface(self):
        for command in ('watch "git push"', "watch -n 1 'ls'", "script -c 'ls' /dev/null", "su -c 'ls' me",
                        "ssh host 'ls'", 'echo push | xargs git', 'parallel ::: ls', 'sudo "git push"',
                        "xargs sh -c 'git status'"):
            surfaces(self, command, 'string')

    def test_ordinary_work_still_passes(self):
        repo = make_repo(self)
        os.makedirs(os.path.join(repo, 'sub'))
        for command in ('echo hi | grep h', "find . -name '*.py'", 'git add harness/x.py', 'npm test',
                        'bash script.sh', 'cd sub && git status', "bash -c 'ls'", "bash -c 'git status'",
                        'find . -type f | xargs grep x', 'python3 x.py < in.txt', 'cat f.json | python3 -m json.tool',
                        'python3 -m pytest -q', 'git -C sub status', 'cd -P sub && ls',
                        'GITX=1 ls', 'npm run build'):
            for sid in ('s-on', 's-off'):
                self.assertEqual(decide(payload(sid=sid, cwd=repo, command=command)), (None, ''), command)
        surfaces(self, 'cd sub && git add a.py', SIMPLE, repo)


def denies(test, command, cwd=None, named=None):
    """Refused at every level (a sweep or a secret)."""
    for sid in ('s-on', 's-off'):
        decision, reason = decide(payload(sid=sid, cwd=cwd, command=command))
        test.assertEqual(decision, 'deny', (sid, command))
        if named:
            test.assertIn(named, reason, command)


SIMPLE = 'not one simple command'


class Structural(unittest.TestCase):
    """Round 4: the structural gate. A guarded word in a command that is not one simple command surfaces."""

    def test_the_gate_names_why_and_the_workaround(self):
        decision, reason = decide(payload(command='git add a.py && git push'))
        self.assertEqual(decision, 'ask')
        for part in (SIMPLE, 'own single simple command', '-m "plain text"', '-F <file>'):
            self.assertIn(part, reason)
        decision, reason = decide(payload(sid='s-off', command='git add a.py && git push'))
        self.assertEqual(decision, 'deny')
        self.assertIn('-F <file>', reason)

    def test_a_detected_sweep_still_denies_inside_an_opaque_command(self):
        denies(self, 'git add -A && git commit -m x', named='named paths')

    def test_ordinary_work_passes_at_every_level(self):
        repo = make_repo(self)
        spaced = tempfile.mkdtemp(prefix='p q ', dir=TMP)
        subprocess.run(['git', 'init', '-q', spaced], check=True)
        for command in ('git status', 'git diff', 'git log --oneline | head', 'pytest -q', 'npm test', 'python3 x.py',
                        'ls docs | grep x', 'git add harness/x.py', 'git commit -m "Fix the parser"',
                        f'cd "{spaced}" && git add a.py', f"cd '{spaced}' && git add a.py",
                        f'cd {repo} && git commit -m "msg"', 'cat docs/decisions/0001.md', 'git diff --stat'):
            for sid in ('s-on', 's-off'):
                self.assertEqual(decide(payload(sid=sid, cwd=repo, command=command)), (None, ''), (sid, command))

    def test_ordinary_forms_that_now_ask(self):
        repo = make_repo(self)
        for command in ('git add a.py && git commit -m x', "git commit -F - <<'EOF'\nmsg\nEOF",
                        'git commit -m "$(cat msg.txt)"', 'rm x 2>/dev/null', 'cd sub && git add a.py',
                        'echo "use git add -u" > notes.txt', 'gh pr view 1 | cat', 'python3 deploy.py',
                        'git commit -m "fix (parser)"', 'X=1 git commit -m x', f'cd "{repo}" && git add a && ls'):
            surfaces(self, command, SIMPLE, repo)

    # R2 F1 to F15
    def test_r2_f1_a_leading_fd_redirect(self):
        surfaces(self, '2>/dev/null git push origin main', SIMPLE)
        denies(self, '1>&2 git add -A', named='named paths')

    def test_r2_f2_an_operator_glued_to_a_redirect(self):
        for command in ('true;>/dev/null git push origin main', 'true&&>/dev/null git push origin main',
                        '(>/dev/null git push origin main)', 'echo hi\n>/dev/null git push origin main'):
            surfaces(self, command, SIMPLE)
        for command in ('true;>/dev/null git add -A', 'true&&>/dev/null git stash', '(>/dev/null git clean -f)'):
            denies(self, command, named='named paths')

    def test_r2_f3_ansi_c_quoting(self):
        for command in ("$'git' push origin main", "echo $'\\''; git push origin main; echo \\'", "git $'push'",
                        "git pus$'h'"):
            surfaces(self, command, SIMPLE)
        for command in ("$'git' add -A", "git $'stash'", "echo $'\\''; git add -A; echo \\'"):
            denies(self, command, named='named paths')

    def test_r2_f4_an_escaped_space_before_a_hash(self):
        surfaces(self, 'echo \\ #; git push origin main', SIMPLE)
        denies(self, 'echo \\ #; git add -A', named='named paths')

    def test_r2_f5_glued_launcher_values(self):
        for command in ('env -uS git push origin main', 'exec -aa git push origin main', 'sudo -uroot git push origin main'):
            surfaces(self, command, SIMPLE)
        for command in ('env -uS git add -A', 'exec -aa git stash', 'sudo -uroot git add -A'):
            denies(self, command, named='named paths')

    def test_r2_f6_split_string_inside_a_short_group(self):
        surfaces(self, "env -vS'git push origin main'", SIMPLE)
        denies(self, "env -vS'git add -A'", named='named paths')

    def test_r2_f7_zsh_precommands(self):
        for command in ('nocorrect git push origin main', '=git push origin main', 'repeat 1 git push origin main',
                        '- git push origin main'):
            surfaces(self, command, SIMPLE)
        for command in ('nocorrect git add -A', '=git add -A', 'repeat 1 git stash'):
            denies(self, command, named='named paths')

    def test_r2_f8_trap_runs_a_string(self):
        surfaces(self, "trap 'git push origin main' EXIT", SIMPLE)
        denies(self, "trap 'git add -A' EXIT", named='named paths')

    def test_r2_f9_dashed_git_and_attr_source(self):
        surfaces(self, '$(git --exec-path)/git-push origin main', SIMPLE)
        for command in ('git --attr-source HEAD push origin main', '/usr/libexec/git-core/git-push origin main'):
            surfaces(self, command, 'git push')
        denies(self, 'git-add -A', named='named paths')
        denies(self, 'git --attr-source HEAD add -A', named='named paths')

    def test_r2_f10_heredoc_delimiter_words(self):
        for command in ('cat <<E"O"F\nEOF\ngit push origin main\nE\n', 'cat <<E+F\nE+F\ngit push origin main\nE\n',
                        'cat <<E\\F\nEF\ngit push origin main\nE\n'):
            surfaces(self, command, SIMPLE)
        denies(self, 'cat <<E"O"F\nEOF\ngit add -A\nE\n', named='named paths')

    def test_r2_f11_commit_pathspec_from_file_surfaces(self):
        repo = make_repo(self)
        write(repo, 's.txt', 'clean\n')
        self.git('add', 's.txt')
        self.git('commit', '-qm', 's')
        write(repo, 's.txt', FAKE['aws'] + '\n')
        write(repo, 'list.txt', 's.txt\n')
        for command in ('git commit -m x --pathspec-from-file=list.txt', 'git commit -m x --pathspec-from-file list.txt'):
            surfaces(self, command, 'pathspec', repo)

    def test_r2_f12_scan_caps_surface(self):
        repo = make_repo(self)
        write(repo, 'data/a.bin', 'x' * 400)
        write(repo, 'data/b.txt', FAKE['aws'] + '\n')
        with unittest.mock.patch.object(invariants, 'SCAN_BYTES', 100):
            surfaces(self, 'git add data && git commit -m x', 'too big', repo)
        for k in range(5):
            write(repo, f'many/f{k}.txt', 'x\n')
        write(repo, 'many/zz.txt', FAKE['aws'] + '\n')
        with unittest.mock.patch.object(invariants, 'SCAN_FILES', 3):
            surfaces(self, 'git add many && git commit -m x', 'too big', repo)

    def test_r2_f13_an_added_line_starting_with_plus_plus_is_content(self):
        repo = make_repo(self)
        write(repo, 'plus.txt', '++' + FAKE['aws'] + '\n')
        self.git('add', 'plus.txt')
        denies(self, 'git commit -m x', repo, 'secret')

    def test_r2_f14_wildcard_only_and_tilde_plus_adds_sweep(self):
        repo = make_repo(self)
        for command in ("git add '?*'", 'git add ?*', 'git add "[!.]*"', 'git add ~+', "git add '[a-z]*'"):
            denies(self, command, repo, 'named paths')
        self.assertEqual(decide(payload(cwd=repo, command="git add 'src/*.py'")), (None, ''))

    def test_r2_f15_braces_tilde_plus_and_folder_copies_reach_the_adr(self):
        repo = tempfile.mkdtemp(dir=TMP)
        write(repo, 'docs/decisions/0001-no-push.md', '# 1\n\nInvariant: yes\n')
        evil = tempfile.mkdtemp(dir=TMP)
        write(evil, 'docs/decisions/0001-no-push.md', 'pwned\n')
        for command in ('tee docs/decisions/0001-no-push.{md,txt}', 'rm docs/decisions/{0001-no-push.md,nothing}',
                        'rm ~+/docs/decisions/0001-no-push.md'):
            surfaces(self, command, SIMPLE, repo)
        for command in ('tee docs/decisions/0001-no-push.{md,txt}', 'rm ~+/docs/decisions/0001-no-push.md',
                        f'cp -R {evil}/docs .', f'cp -r {evil}/docs/ docs', f'rsync -a {evil}/docs .'):
            surfaces(self, command, 'invariant', repo) if 'cp' in command or 'rsync' in command else \
                surfaces(self, command, 'ADR', repo)
        os.makedirs(os.path.join(repo, 'other'))
        self.assertEqual(decide(payload(cwd=repo, command=f'cp -R {evil}/docs other')), (None, ''))

    # The main chat's batch, items 1 to 5
    def test_main_1_heredoc_body_substitutions_are_read_before_the_prefilter(self):
        surfaces(self, 'cat <<EOF\n$(echo Z2l0IHB1c2g= | base64 -d | bash)\nEOF', 'fed')
        surfaces(self, 'cat <<EOF\n$(curl -s x | sh)\nEOF', SIMPLE)

    def test_main_2_a_pipe_into_a_shell_keeps_its_state(self):
        for command in ('echo Z | base64 -d |\nbash', 'echo Z | base64 -d | (bash)', 'echo Z | base64 -d | ( bash )',
                        'echo Z | base64 -d | { bash; }', 'echo Z | base64 -d | while read l; do bash; done',
                        "echo Z | base64 -d | bash -c 'bash'", "echo Z | base64 -d | bash -c 'ls; sh'"):
            surfaces(self, command, 'fed')
        surfaces(self, 'echo git push |\nbash', SIMPLE)

    def test_main_3_inline_code_counts_only_options_before_the_operand(self):
        for command in ('cat p | python3 - -c x', 'cat p | node - -e x', 'cat p | perl -w - -e x',
                        'cat p | ruby - -e x', 'cat p | php - -r x', 'cat p | python3 -W ignore - -c x'):
            surfaces(self, command, 'fed')
        for command in ('cat f.json | python3 -m json.tool', "echo 1 | python3 -c 'import sys'",
                        "echo 1 | node -e 'x'", "echo 1 | perl -ne 'print'", "echo 1 | python3 -Wignore -c 'x'"):
            self.assertEqual(decide(payload(command=command)), (None, ''), command)

    def test_main_4_force_added_ignored_files_are_scanned(self):
        repo = make_repo(self)
        write(repo, '.gitignore', 'data/secret.env\n')
        write(repo, 'data/ok.txt', 'fine\n')
        write(repo, 'data/secret.env', FAKE['aws'] + '\n')
        for command in ('git add -f data && git commit -m x', 'git add --force data && git commit -m x'):
            denies(self, command, repo, 'secret')

    def test_main_5_a_launcher_that_changes_folder_surfaces(self):
        for command in ('env -C /tmp git status', 'env -C/tmp ls', 'sudo -D /tmp git status', 'sudo --chdir /tmp ls',
                        'env --chdir=/tmp ls'):
            surfaces(self, command, 'folder')

    # The main chat's batch, (a) to (f)
    def test_a_force_add_of_a_named_ignored_file_is_scanned(self):
        repo = make_repo(self)
        write(repo, '.gitignore', '*.env\n')
        write(repo, 'k.env', FAKE['github'] + '\n')
        denies(self, 'git add -f k.env && git commit -m x', repo, 'secret')

    def test_b_git_add_after_a_lost_cd_is_refused(self):
        repo = make_repo(self)
        for command in ('cd "$X" && git add a.py', 'cd - && git add a.py', 'popd; git add a.py'):
            denies(self, command, repo, 'could not tell')

    def test_c_pathspec_from_file_prefixes_on_add_and_commit(self):
        repo = make_repo(self)
        for command in ('git add --pathspec-from-file=list.txt', 'git add --pathspec-from-f list.txt',
                        'git add --pathspec-from list.txt', 'git commit -m x --pathspec-from-fi=list.txt',
                        'git commit --pathspec-f list.txt -m x'):
            surfaces(self, command, 'pathspec', repo)

    def test_d_package_runner_verbs_behind_global_options(self):
        for command in ('npm --prefix sub exec foo', 'pnpm -C dir exec foo', 'pnpm --filter a exec foo',
                        'yarn --cwd x dlx foo', 'npm -w a exec foo', 'pnpm --dir d dlx foo', 'bun --cwd d x foo',
                        'npm --workspace a x foo', 'pnpm -F a exec foo'):
            surfaces(self, command, 'package runner')

    def test_e_launcher_short_option_clusters(self):
        denies(self, 'env -iu X git add -A', named='named paths')
        denies(self, 'sudo -nuroot git stash', named='named paths')
        surfaces(self, 'sudo -Z git status', 'does not know')
        surfaces(self, 'env -Q git status', 'does not know')
        self.assertEqual(decide(payload(command='env -i git log')), (None, ''))

    def test_f_gh_api_reads_its_options_and_endpoint(self):
        for command in ('gh api -H graphql repos/o/r/issues -f query=x -f title=y',
                        'gh api --jq graphql repos/o/r/issues -f title=y', 'gh api -X POST -H accept repos/o/r graphql'):
            surfaces(self, command, 'gh api')
        for command in ('gh api graphql -f query=x', 'gh api -H accept:x repos/o/r', 'gh api --paginate repos/o/r'):
            self.assertEqual(decide(payload(command=command)), (None, ''), command)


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
        self.assertEqual(decide(payload(cwd=self.repo, command='cat docs/decisions/0001-no-push.md')), (None, ''))
        surfaces(self, 'echo x >> docs/decisions/0002-style.md', SIMPLE, self.repo)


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


class Review5(unittest.TestCase):
    """R3 findings B1, M1 to M7, (i) gh api clusters, (j) the secret scan's line split."""

    def setUp(self):
        self.repo = make_repo(self)
        self.adr = write(self.repo, 'docs/decisions/0001-keep.md',
                         '# 1. No push\n\nStatus: Accepted\nInvariant: yes\n\nBody\n')

    def test_b1_a_dollar_outside_single_quotes_is_not_simple(self):
        for command in ('git push$x origin main', 'git pu$x"sh" origin main', 'git reset --hard$x', 'git add .$x',
                        'git clean$x -fdx', 'git stash$x', 'git commit$x -m m', 'rm -rf docs/decisions$x',
                        'git $"push" origin main', f'cd {self.repo}/docs && git add $OLDPWD', 'git p${x:-u}sh',
                        '${a:-gi}t pu$x"sh"', 'git reset --ha$x"rd"', 'git checkout .$x', 'git -C . stage .${x}'):
            decision, reason = decide(payload(cwd=self.repo, command=command))
            self.assertIn(decision, ('ask', 'deny'), command)
            decision, reason = decide(payload(sid='s-off', cwd=self.repo, command=command))
            self.assertEqual(decision, 'deny', command)
        surfaces(self, 'git push$x origin main', '$', self.repo)
        surfaces(self, 'git pu$x"sh" origin main', SIMPLE, self.repo)

    def test_b1_dollar_rule_leaves_single_quotes_and_escapes_alone(self):
        for command in ("git commit -m 'costs $5'", 'git commit -m "costs \\$5"', 'git log --format=%H'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command)), (None, ''), command)

    def test_b1_a_write_target_holding_a_variable_surfaces(self):
        surfaces(self, 'D=docs/decision; echo x > ${D}s/0001-keep.md', 'variable', self.repo)

    def test_b1_a_globbed_git_verb_surfaces(self):
        surfaces(self, 'git pus[h] origin main', 'git verb', self.repo)

    def test_m1_git_stage_is_git_add(self):
        for command in ('git stage -A', 'git stage .', 'git stage --all', 'git stage -A$x'):
            denies(self, command, self.repo, named='named paths')
        self.assertEqual(decide(payload(cwd=self.repo, command='git stage a.py')), (None, ''))
        write(self.repo, 'k.env', FAKE['aws'] + '\n')
        denies(self, 'git stage k.env && git commit -m x', self.repo)

    def test_m2_help_autocorrect_makes_git_opaque(self):
        for command in ('git -c help.autocorrect=immediate pusj origin main', 'git -chelp.autocorrect=1 resett --hard',
                        'git -c HELP.AutoCorrect=prompt clea -fdx', 'git -c help.autocorrect stas',
                        'git --config-env=help.autocorrect=V pusj', 'git --config-env help.autoCorrect=V stas'):
            surfaces(self, command, 'autocorrect', self.repo)

    def test_m3_plumbing_that_pushes_surfaces(self):
        for command, named in (('git send-pack ../r.git master', 'git send-pack'),
                               ('git http-push https://x/r.git master', 'git http-push'),
                               ('git imap-send', 'git imap-send'), ('git p4 submit', 'git p4 submit'),
                               ('git svn dcommit', 'git svn dcommit'), ('git-send-pack ../r.git master', 'send-pack')):
            surfaces(self, command, named, self.repo)

    def test_m3_plumbing_that_sweeps_is_refused(self):
        for command in ('git checkout-index -a -f', 'git checkout-index -fa', 'git checkout-index --all --force',
                        'git read-tree -u --reset HEAD'):
            denies(self, command, self.repo, named='named paths')
        self.assertEqual(decide(payload(cwd=self.repo, command='git checkout-index -a')), (None, ''))

    def test_m6_gh_aliases_and_missing_outward_verbs_surface(self):
        for command in ('gh pr new --title t --body b', 'gh issue new -t x', 'gh repo new x --public',
                        'gh pr update-branch 1', 'gh issue develop 1', 'gh release new v1', 'gh gist new f.txt',
                        'gh gist rename a b c', 'gh pr lock 1', 'gh issue unlock 1', 'gh cs create',
                        'gh secret remove X', 'gh variable remove X', 'gh ssh-key add k.pub', 'gh gpg-key delete 1',
                        'gh repo autolink create x y'):
            surfaces(self, command, 'gh ', self.repo)
        for command in ('gh pr ls', 'gh issue ls', 'gh cs ls', 'gh ssh-key list'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command)), (None, ''), command)

    def test_m7_any_writer_naming_an_invariant_adr_surfaces(self):
        adr = 'docs/decisions/0001-keep.md'
        for command in (f'sort -o {adr} a.txt', f'sort -o{adr} a.txt', f'git show HEAD:a.py --output={adr}',
                        f'git diff --output={adr}', f'git diff --output {adr}', f'git log -1 --outp={adr}',
                        f'curl -o {adr} https://x', f'wget -O {adr} https://x', f'awk -i inplace 1 {adr}',
                        f'vim -es -c wq {adr}', f'ex -sc wq {adr}', f'git update-index --cacheinfo 100644,abc,{adr}',
                        f'git checkout-index -f -- {adr}', f'python3 -c "open(\'{adr}\',\'w\')"',
                        f'sed -n "w {adr}" a.py'):
            surfaces(self, command, 'invariant ADR', self.repo)

    def test_m7_reads_of_an_invariant_adr_pass(self):
        adr = 'docs/decisions/0001-keep.md'
        for command in (f'cat {adr}', 'grep x docs/decisions/', 'grep -rn Invariant docs/decisions', f'head -5 {adr}',
                        'ls docs/decisions', f'wc -l {adr}', f'git log -- {adr}', f'git diff {adr}',
                        f'git show HEAD:{adr}', f'git add {adr}', 'git status', 'git log --oneline -3', 'git diff',
                        'git add a.py', 'git commit -m "msg"', f'cp {adr} /tmp/x.md', f'diff {adr} a.py'):
            for sid in ('s-on', 's-off'):
                self.assertEqual(decide(payload(sid=sid, cwd=self.repo, command=command)), (None, ''), (sid, command))

    def test_i_gh_api_short_clusters_are_read_letter_by_letter(self):
        for command, named in (('gh api -iX DELETE repos/o/r', 'gh api DELETE'),
                               ('gh api -iXDELETE repos/o/r', 'gh api DELETE'),
                               ('gh api -if title=x repos/o/r/issues', 'gh api POST'),
                               ('gh api -iFtitle=x repos/o/r/issues', 'gh api POST'),
                               ('gh api -iZ repos/o/r', 'does not read')):
            surfaces(self, command, named, self.repo)
        for command in ('gh api -i repos/o/r', 'gh api -iq .x repos/o/r', 'gh api -iH accept:x repos/o/r'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command)), (None, ''), command)

    def test_j_a_form_feed_or_cr_cannot_forge_a_diff_header(self):
        for sep in ('\x0c', '\r', '\x0b', '\x1c', '\u2028'):
            with open(os.path.join(self.repo, 'f.txt'), 'wb') as f:
                f.write(f'x{sep}diff --git a\n{FAKE["aws"]}\n'.encode())
            self.git('add', 'f.txt')
            decision, reason = decide(payload(cwd=self.repo, command='git commit -m x'))
            self.assertEqual(decision, 'deny', repr(sep))
            self.assertIn('secret', reason, repr(sep))

    def test_j_undecodable_bytes_in_the_staged_diff_do_not_crash(self):
        with open(os.path.join(self.repo, 'b.bin'), 'wb') as f:
            f.write(b'\xff\xfe\x00ok\n')
        self.git('add', 'b.bin')
        self.assertEqual(decide(payload(cwd=self.repo, command='git commit -m x')), (None, ''))


class Review6(unittest.TestCase):
    """R4 findings F1 to F10, `git rm -r .`, and the security plugin items (whole ADR words, a rooted base, read only
    escapes)."""

    def setUp(self):
        self.repo = make_repo(self)
        self.adr = write(self.repo, 'docs/decisions/0001-keep.md',
                         '# 1. No push\n\nStatus: Accepted\nInvariant: yes\n\nBody\n')

    def passes(self, *commands):
        for command in commands:
            for sid in ('s-on', 's-off'):
                self.assertEqual(decide(payload(sid=sid, cwd=self.repo, command=command)), (None, ''), (sid, command))

    def test_f1_the_gate_runs_on_every_inner_command_string(self):
        for command in ("bash -c 'git $0sh origin HEAD:main' pu", "X=pu env -S 'git ${X}sh origin HEAD:main'",
                        "git -c 'alias.x=!git $1sh origin HEAD:main #' x pu", "bash -c 'npm $0lish' pub",
                        "sh -c 'echo; git $0sh' pu", "bash -c 'cd /tmp && git $0sh' pu"):
            surfaces(self, command, '$', self.repo)

    def test_f2_brace_expansion_in_a_parsed_command_is_not_simple(self):
        for command in ('git {p..p}ush -q origin HEAD:main', 'npm {p..p}ublish', 'docker {p..p}ush img',
                        'kubectl {a..a}pply -f x.yaml', 'bash -c "git {p..p}ush"', 'g{i,i}t {o..q}ush',
                        'git {"pu",x}sh', '{k..k}ubectl {a..a}pply -f x.yaml'):
            surfaces(self, command, SIMPLE, self.repo)
        self.passes('git show HEAD@{1}', 'git log @{u}..HEAD --oneline', 'mkdir -p src/{a,b}', 'echo {1..3}',
                    'cp a.py{,.bak}', "git log --format='{%H,%s}'")

    def test_f3_only_plain_pwd_and_home_are_exempt_from_the_dollar_rule(self):
        name = os.path.basename(self.repo)
        os.symlink(self.adr, os.path.join(self.repo, 'lnk.md'))
        for command in ('gh $PWD[2]$PWD[3] new --title x --body y', f'rm -f $PWD:h/{name}/docs/decisions/0001-keep.md',
                        'git ${PWD}[1] x', 'git -C $HOME:h status'):
            surfaces(self, command, '$', self.repo)
        surfaces(self, f'printf x > $PWD:h/{name}/lnk.md', 'variable', self.repo)
        self.passes('echo $HOME', 'ls "$HOME/x"', 'git -C "$PWD" status', 'git -C $PWD status', 'ls ${HOME}/x',
                    "git -C '$PWD' status", 'git -C $PWD/docs status')

    def test_f4_a_glob_or_whole_word_naming_an_adr_surfaces(self):
        spaced = write(self.repo, 'docs/decisions/0005 keep.md', '# 5\n\nInvariant: yes\n')
        os.symlink(self.adr, os.path.join(self.repo, 'lnk.md'))
        for command in ('sort -o docs/de*/0001-keep.md docs/de*/0001-keep.md', 'sort -o docs/*/0001-keep.md a.py',
                        'sort -o "docs/decisions/0005 keep.md" a.py', 'sort -o"docs/decisions/0005 keep.md" a.py',
                        'awk -v x=1 --out="docs/decisions/0005 keep.md" a.py', 'git update-index --add lnk.md'):
            surfaces(self, command, 'invariant ADR', self.repo)
        self.assertTrue(os.path.exists(spaced))
        self.passes('sort -o out.txt a.py', 'python3 -m pytest tests/*', 'wc -l docs/de*/0001-keep.md',
                    'ls docs/*')

    def test_f5_rsync_sources_naming_an_adr_surface(self):
        for command in ('rsync --remove-source-files docs/decisions/0001-keep.md /tmp/x/',
                        'rsync -r --remove-source-files docs /tmp/x/'):
            surfaces(self, command, 'invariant ADR', self.repo)
        self.passes('rsync -a a.py /tmp/x/')

    def test_f6_git_subtree_push_after_options_surfaces(self):
        surfaces(self, 'git subtree -P sub push origin main', 'git subtree push', self.repo)

    def test_f7_checkout_index_force_over_a_whole_tree_glob_is_a_sweep(self):
        for command in ('git checkout-index -f -- *', 'git checkout-index -f -- **/*', 'git checkout-index --force *',
                        'git checkout-index -fu -- *', 'git checkout-index -f -- .'):
            denies(self, command, self.repo, named='named paths')
        self.passes('git checkout-index -f -- a.py', 'git checkout-index -- *')

    def test_git_rm_of_the_whole_tree_is_a_sweep(self):
        for command in ('git rm -rf .', 'git rm -r .', "git rm -r '*'", 'git rm -r --cached .', 'git rm -rf -- .',
                        'git rm -r :/'):
            denies(self, command, self.repo, named='named paths')
        self.passes('git rm a.py', 'git rm --cached a.py')

    def test_f8_diff_relative_does_not_hide_staged_files_from_the_scan(self):
        os.makedirs(os.path.join(self.repo, 'sub'))
        write(self.repo, 'sub/s.txt', 'ok\n')
        self.git('add', 'sub/s.txt')
        self.git('commit', '-qm', 'sub')
        self.git('config', 'diff.relative', 'true')
        self.git('config', 'diff.noprefix', 'true')
        write(self.repo, 'top.txt', FAKE['aws'] + '\n')
        self.git('add', 'top.txt')
        denies(self, 'git commit -m sub', os.path.join(self.repo, 'sub'), named='secret')

    def test_f9_a_utf16_staged_file_with_a_key_is_refused(self):
        for codec in ('utf-16', 'utf-16-le', 'utf-16-be'):
            with open(os.path.join(self.repo, 'u16.txt'), 'wb') as f:
                f.write(f'key={FAKE["aws"]}\n'.encode(codec))
            self.git('add', 'u16.txt')
            denies(self, 'git commit -m u16', self.repo, named='secret')

    def test_f10_more_outward_gh_verbs_surface(self):
        for command in ('gh project unlink 1 --owner o', 'gh codespace stop -c x', 'gh cs stop',
                        'gh codespace ports visibility 80:public -c x', 'gh cs ports visibility 80:public',
                        'gh project mark-template 1', 'gh codespace rebuild'):
            surfaces(self, command, 'gh ', self.repo)
        self.passes('gh codespace ports -c x', 'gh cs list', 'gh project list')

    def test_main_2_a_rooted_git_base_is_used_for_adr_checks(self):
        for command in ('git -C docs/decisions diff --output=0001-keep.md', 'git -C docs/decisions diff --output 0001-keep.md',
                        'git -C docs/decisions update-index --add 0001-keep.md'):
            surfaces(self, command, 'invariant ADR', self.repo)

    def test_main_3_read_only_programs_that_run_or_write_are_opaque(self):
        for command in ('git grep -O x', 'git grep -Ovim x', 'git grep --open-files-in-pager=vim x',
                        'git grep --open-files-in-pager x', 'rg --pre ./x.sh pat', 'rg --pre=./x.sh pat',
                        'rg --hostname-bin ./h pat', 'less -o log.txt a.py', 'less -Olog a.py', 'less -So log a.py',
                        'less --log-file=x a.py', 'less --LOG-FILE=x a.py'):
            surfaces(self, command, 'does not read', self.repo)
        self.passes('git grep -n x', 'rg -n x', "rg --pre-glob '*.gz' x", 'less -R a.py', 'less -N a.py')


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


class Review7(unittest.TestCase):
    """Brace expansion caps fail closed, quote masking reads left to right, parsers surface a verb holding {."""

    def test_a_brace_expansion_past_the_cap_surfaces(self):
        late = '{a,}' * 7   # 128 words; the bare spelling is the last one
        for command in (f'echo {late}{{c..c}}url', f'cp {late}{{g..g}}it x'):
            surfaces(self, command, SIMPLE, REPO)
        bomb = '{a,}' * 9   # 512 words, past the cap
        for command in (f'echo {bomb}{{c..c}}url', f'cp {bomb}{{g..g}}it x', f'echo {"{a,b}" * 9}{{p..p}}ush'):
            surfaces(self, command, 'brace expansion too big', REPO)
        with self.assertRaises(invariants.Unreadable):
            invariants.brace_words('{x}' * 5000)   # the step cap
        with self.assertRaises(invariants.Unreadable):
            invariants.brace_words('{1..100000}')   # a range past the cap is not cut short

    def test_a_backslash_inside_single_quotes_does_not_hide_a_brace(self):
        for command in ("kubectl --context '\\' {a,x}pply -f x.yaml 'y'",
                        "kubectl get pods # it's\nkubectl {a,x}pply -f x.yaml # y'"):
            surfaces(self, command, SIMPLE, REPO)

    def test_an_unbalanced_quote_with_a_brace_is_not_simple(self):
        self.assertTrue(invariants.unquoted_brace("kubectl '{a,x}pply' \"x"))
        self.assertTrue(invariants.unquoted_brace("kubectl \"x\\\" '{a,x}pply'"))
        self.assertFalse(invariants.unquoted_brace("kubectl '{a,x}pply' \"x\\\"\" '\\'"))

    def test_a_parsed_verb_holding_a_brace_surfaces(self):
        ctx = invariants.Ctx(REPO)
        invariants.simple(['npm', '{p,x}ublish'], [], [], ctx, 0)
        invariants.simple(['gh', 'pr', '{c,x}reate'], [], [], ctx, 0)
        invariants.simple(['kubectl', '{a,x}pply', '-f', 'x.yaml'], [], [], ctx, 0)
        invariants.simple(['docker', 'image', '{p,x}ush', 'img'], [], [], ctx, 0)
        self.assertEqual(len(ctx.surface), 4, ctx.surface)
        ctx = invariants.Ctx(REPO)
        for words in (['docker', 'inspect', '--format', '{{.State.Status}}', 'c'],
                      ['kubectl', 'get', 'pods', '-o', 'jsonpath={.items[*].metadata.name}'],
                      ['aws', 'ec2', 'describe-instances', '--query', 'Reservations[].{id:InstanceId}']):
            invariants.simple(words, [], [], ctx, 0)
        self.assertEqual(ctx.surface, [])


class Review8(unittest.TestCase):
    """R5 findings F1 to F7 and the plugin items: built command names, nested braces, verbs after option values, git
    shell strings, fast caps, $PWD and $HOME reassigned, every spelling expanded, gh third verbs, short option
    clusters, the ADR check past the prefilter."""

    def setUp(self):
        self.repo = make_repo(self)
        self.adr = write(self.repo, 'docs/decisions/0001-keep.md',
                         '# 1. No push\n\nStatus: Accepted\nInvariant: yes\n\nBody\n')

    def passes(self, *commands, cwd=None):
        for command in commands:
            for sid in ('s-on', 's-off'):
                self.assertEqual(decide(payload(sid=sid, cwd=cwd or self.repo, command=command)), (None, ''),
                                 (sid, command))

    def test_f6_f7_a_command_name_built_from_a_brace_ansi_c_or_glob_surfaces(self):
        for command in ("command {$'\\x67'it,--no-pager} $'\\x70'ush origin HEAD:main",
                        "{$'\\x67'it,--exec-path=.} $'\\x70'ush origin HEAD:main",
                        "command {$'\\x67'it,--no-pager} $'\\x72'eset --hard",
                        "command {$'\\x67'it,--no-pager} $'\\x63'lean -fdx",
                        "/usr/bin/gi? $'\\x70'ush origin HEAD:main", "/usr/bin/g[i]t $'\\x70'ush origin HEAD:main",
                        '/usr/bin/gi? -C . pus[h] origin HEAD:main'):
            surfaces(self, command, 'does not read', self.repo)
        self.assertIn('push', ' '.join(invariants.spellings("git $'\\x70'ush")))
        ctx = invariants.Ctx(self.repo)
        for words in (['/usr/bin/gi?', 'pus[h]'], ['{git,x}', 'status'], ['$X', 'status'], ['nice', 'g*t', 'x']):
            invariants.simple(words, [], [], ctx, 0)
        self.assertEqual(len(ctx.surface), 4, ctx.surface)
        self.passes('[ -f a.py ]', 'test -f a.py', "git log --format='%h %s'")

    def test_f5_a_brace_expansion_holding_a_literal_brace_is_not_simple(self):
        self.assertTrue(invariants.unquoted_brace('kubectl {ap,{}}ply'))
        self.assertTrue(invariants.unquoted_brace('kubectl {{ap,x}}ply'))
        self.assertFalse(invariants.unquoted_brace('kubectl {a, b}'))
        for command in ('aws --region r --profile p s3 {cp,{}} s3://b/k', 'git p4 {submit,{}}',
                        'kubectl -n a --context b --cluster c --user d {ap,{}}ply -f x.yaml'):
            surfaces(self, command, 'does not read', self.repo)
        self.passes('cp a.py{,.bak}', "docker inspect --format '{{.State.Status}}' c",
                    "kubectl get pods -o 'jsonpath={.items[*].metadata.name}'", 'git show HEAD@{1}',
                    'git log @{u}..HEAD --oneline')

    def test_f4_package_and_cloud_verbs_after_option_values_surface(self):
        for command in ('docker --context c --host h --config d --log-level debug push img',
                        'npm --prefix a --userconfig b --cache c --registry d publish',
                        'cargo --config a --color never -Z x --locked publish',
                        'kubectl -n a --context b --cluster c --user d apply -f x.yaml',
                        'helm --namespace a --kube-context b --kubeconfig c --repository-config d install x y',
                        'gcloud --project p --account a --configuration c --verbosity debug compute instances create x',
                        'aws --region r --profile p --output json ec2 run-instances --image-id x',
                        'npm --prefix a --userconfig b --cache c exec x'):
            decision, reason = decide(payload(cwd=self.repo, command=command))
            self.assertEqual(decision, 'ask', command)
        self.passes('npm run publish-docs', 'docker run img push', 'kubectl -n a get pods', 'aws --region r s3 ls',
                    'gcloud --project p config list', 'npm --prefix a test', 'helm --namespace a list',
                    'gcloud --project p config set project x', 'docker --context c ps')

    def test_f3_git_shell_strings_are_read_as_inner_commands(self):
        for command in ("git rebase -x 'git push origin HEAD:main' HEAD~1", "git rebase --exec 'git push' HEAD~1",
                        "git rebase --exec='git push' HEAD~1", "git rebase -i -x 'git push' HEAD~1",
                        "git submodule foreach 'git push'", 'git submodule foreach --recursive git push',
                        'git bisect run git push origin HEAD:main', "git difftool -x 'git push' HEAD~1",
                        "git difftool --extcmd='git push' HEAD~1", "git -c core.pager='git push origin HEAD:main' log",
                        "git -c core.editor='git push' commit --amend", "git -c sequence.editor='git push' rebase -i HEAD~1",
                        "git -c diff.external='git push' diff", "git -c Core.SSHCommand='git push' fetch",
                        "git filter-branch --tree-filter 'git push' HEAD"):
            surfaces(self, command, 'git push', self.repo)
        surfaces(self, "GIT_EDITOR='git push' git commit --amend", 'does not read', self.repo)
        surfaces(self, "EDITOR='git push' git commit --amend", 'does not read', self.repo)
        denies(self, "git rebase -x 'git reset --hard' HEAD~1", self.repo, named='named paths')
        self.passes("git rebase -x 'npm test' HEAD~3", 'git -c core.editor=true commit --amend --no-edit',
                    'git -c core.pager=cat log', 'git submodule foreach git status', 'git rebase -i HEAD~2')

    def test_f1_f2_long_inputs_fail_closed_fast(self):
        import tracemalloc
        for command in ('git status {' + ',' * 20000, 'git status {' + ',' * 30000 + '}' + 'x' * 30000,
                        'git status ' + '{' * 20000 + '}' * 20000, 'cp ' + '{a,b}' * 5000 + ' x',
                        'git status {' + '..' * 20000, 'cp ' + '{' * 20000 + ' x', 'git status {' + 'a,' * 100000 + '}'):
            tracemalloc.start()
            start = time.perf_counter()
            got = invariants.check(payload(cwd=self.repo, command=command))
            took, peak = time.perf_counter() - start, tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            self.assertLess(took, 3, command[:40])
            self.assertLess(peak, 200_000_000, command[:40])
            self.assertEqual(got[0], 'ask', command[:40])
        start = time.perf_counter()
        with self.assertRaises(invariants.Unreadable):
            invariants.brace_words('{' + ',' * 30000 + '}' + 'x' * 30000)
        self.assertLess(time.perf_counter() - start, 1)
        self.passes('echo ' + 'a' * 20000)

    def test_main_a_pwd_and_home_are_not_exempt_when_the_text_sets_them(self):
        for command in ('printf -v PWD %s%s pu sh; git $PWD origin HEAD:main', 'PWD=x; git -C $PWD status',
                        'export HOME=/x; git -C $HOME status', 'for PWD in a; do git -C $PWD status; done',
                        'read HOME; git -C $HOME status', 'declare HOME=x; git -C $HOME status',
                        'unset PWD; git -C $PWD status', 'git -C x$HOME status', 'git -C $HOMEx status'):
            surfaces(self, command, '$', self.repo)
        ctx = invariants.Ctx(self.repo)
        invariants.simple(['git', '$PWD'], [], [], ctx, 0)
        self.assertTrue(ctx.surface)
        os.makedirs(os.path.join(self.repo, 'sub'))
        self.passes('cd "$PWD/sub" && git status', 'git -C "$PWD" status', 'ls "$HOME/x"', 'git -C $PWD/docs status')

    def test_main_b_every_spelling_is_brace_expanded(self):
        surfaces(self, 'command {gi,x}${y}t {p,x}${y}ush origin HEAD:main', 'does not read', self.repo)

    def test_main_c_gh_third_verb_after_option_values_surfaces(self):
        for command in ('gh cs ports -c x visibility 80:public', 'gh codespace ports --codespace x visibility 80:public'):
            surfaces(self, command, 'gh ', self.repo)
        self.passes('gh codespace ports -c x')

    def test_main_d_a_short_option_cluster_naming_an_adr_surfaces(self):
        os.symlink(self.adr, os.path.join(self.repo, 'lnk.md'))
        for command in ('sort -rodocs/decisions/0001-keep.md a.py', 'sort -rodocs/d*/0001-keep.md a.py',
                        'sort -rolnk.md a.py'):
            decision, reason = decide(payload(cwd=self.repo, command=command))
            self.assertEqual(decision, 'ask', command)
        self.passes('sort -ro out.txt a.py', 'cat -n docs/decisions/0001-keep.md')

    def test_main_e_the_adr_check_runs_past_the_prefilter(self):
        inside = os.path.join(self.repo, 'docs', 'decisions')
        os.symlink(self.adr, os.path.join(self.repo, 'lnk.md'))
        surfaces(self, 'sort -o 0001-keep.md a.py', 'invariant ADR', inside)
        for command in ('sort -o lnk.md a.py', 'sort -o ~+/lnk.md a.py', 'awk -v x=1 --out=lnk.md a.py'):
            surfaces(self, command, 'invariant ADR', self.repo)
        self.passes('cat 0001-keep.md', 'wc -l 0001-keep.md', cwd=inside)
        self.passes('cat lnk.md', 'sort -o out.txt a.py')

    def test_main_f_an_escaped_blank_before_a_hash_does_not_hide_a_brace(self):
        surfaces(self, "kubectl get x\\ #'\nkubectl '{ap,x}ply -f y.yaml' #'", 'does not read', self.repo)

    def test_rsync_backup_dir_into_the_adr_folder_surfaces(self):
        surfaces(self, 'rsync -a --backup-dir=docs/decisions x/ y/', 'invariant ADR', self.repo)
        self.passes('rsync -a --backup-dir=/tmp/bak x/ y/')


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
