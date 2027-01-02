#!/usr/bin/env python3
"""Offline tests for invariants.py: python3 <this folder>/test_invariants.py  (no model calls, no network)."""
import io, json, os, resource, shutil, subprocess, sys, tempfile, time, unittest, unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
TMP = tempfile.mkdtemp()
STATE = os.path.join(TMP, 'state')
os.makedirs(STATE)
ENV = dict(CLAUDE_GUARD_STATE=STATE, CLAUDE_GUARD_PS=os.devnull, CLAUDE_CODE_ENTRYPOINT='cli', CLAUDE_UNATTENDED='')
sys.path.insert(0, HERE)
with unittest.mock.patch.dict(os.environ, ENV):   # put back, so no other module inherits it
    import invariants, usage  # noqa: E402


def setUpModule():
    # Another module may have imported usage first, which fixes its state folder, so both are set for these tests only.
    for patch in (unittest.mock.patch.dict(os.environ, ENV), unittest.mock.patch.object(usage, 'STATE', STATE),
                  unittest.mock.patch.object(usage, 'CACHE', os.path.join(STATE, 'usage.json'))):
        patch.start()
        unittest.addModuleCleanup(patch.stop)


SCRIPT = os.path.join(HERE, 'invariants.py')
# Fixtures are built by joining parts, so this file itself holds no secret a scan would find.
FAKE = {'aws': 'AKIA' + 'Q' * 16, 'github': 'gh' + 'p_' + 'a1' * 18, 'github_pat': 'github' + '_pat_' + 'B' * 30,
        'anthropic': 'sk-' + 'ant-' + 'api03-' + 'x' * 30, 'openai': 'sk-' + 'proj' + 'Z' * 40,
        'slack': 'xo' + 'xb-' + '1234567890-abcdef', 'google': 'AI' + 'za' + 'S' * 35,
        'key': '-----BEGIN ' + 'RSA PRIVATE' + ' KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----'}


def payload(tool='Bash', sid='s-on', cwd=None, **tool_input):
    return {'hook_event_name': 'PreToolUse', 'session_id': sid, 'tool_name': tool, 'cwd': cwd or REPO,
            'tool_input': tool_input}


def child_cpu():
    """CPU seconds used by the children that have ended, so a busy machine does not count."""
    c = resource.getrusage(resource.RUSAGE_CHILDREN)
    return c.ru_utime + c.ru_stime


def run(stdin, env=None):
    """The hook as Claude Code runs it: JSON on stdin. Returns (exit code, decision or None, reason or stderr)."""
    r = subprocess.run([sys.executable, SCRIPT], input=stdin, capture_output=True, text=True, timeout=180,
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
            'git stash save wip', 'git stash -u', 'git stash pop', 'git clean -fd', 'git add -A',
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
           'echo "héllo ✓"', '', '   ', 'git commit --amend --no-edit', 'git clean -n', 'git clean -nfd', 'git add -n .',
           'git push --dry-run', 'cat <<EOF\ngit push\ngit add -A\nEOF', 'echo "use git add -u" > notes.txt']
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
# Review round 1: options before the verb and verb prefixes (F6), package runners, find -exec (F7),
# here-strings, pipes and options before -c (F8), billable or outward verbs (F9).
SURFACE_R1 = ['npm --registry x publish', 'npm publ', 'npm pu', 'gh pr -R a/b create', 'gh -R a/b pr create',
              'gh --repo a/b pr create', 'yarn workspace a npm publish', 'npx vercel deploy', 'npx vercel',
              'bunx vercel --prod', 'pnpm dlx vercel deploy', 'npx -y wrangler deploy', 'find . -exec git push \\;',
              "bash <<< 'git push'", "echo 'git push' | bash",
              "echo 'git push' | sh -s", "bash -c -x 'git push'", "bash -o errexit -c 'git push'",
              'vercel domains buy x', 'vercel domains add x', 'vercel dns add x', 'vercel env add X', 'vercel env rm X',
              'gh codespace create', 'docker build --push .', 'git subtree push', 'git lfs push']

# Deploys through scripts: judged by the script or file name alone, never by what the file holds.
SURFACE_SCRIPTS = ['npm run deploy', 'npm run-script deploy', 'npm run deploy:prod', 'npm --prefix web run deploy',
                   'npm run -w api deploy', 'npm run --silent publish', 'npm run --workspaces release',
                   'npm --loglevel silent run deploy', 'pnpm deploy', 'pnpm run deploy', 'pnpm --filter web deploy',
                   'pnpm -w run release', 'pnpm -w deploy', 'pnpm -r deploy', 'yarn deploy', 'yarn run release',
                   'yarn workspace web deploy', 'yarn workspaces foreach -A run deploy', 'bun run deploy',
                   'bun run scripts/deploy.ts', 'bun deploy', 'cd web && npm run deploy', 'bash -c "npm run deploy"',
                   'npm run release-notes', 'npm run publish-docs', 'bash deploy.sh', 'sh scripts/deploy.sh', 'zsh publish.sh',
                   'bash -euo pipefail scripts/release.sh', 'bash "$DIR/deploy.sh"', './deploy.sh',
                   './scripts/release.sh', './release-notes.sh', 'source deploy.sh', '. ./deploy.sh', 'sudo ./deploy.sh',
                   'echo y | bash deploy.sh', 'prisma migrate deploy', 'npx prisma migrate deploy',
                   'npx -y prisma@5 migrate deploy', 'pnpm prisma migrate deploy', 'pnpm exec prisma migrate deploy',
                   'pnpm dlx prisma migrate deploy', 'yarn prisma migrate deploy', 'yarn run prisma migrate deploy',
                   'yarn dlx prisma migrate deploy', 'bun prisma migrate deploy', 'bun run prisma migrate deploy',
                   'bunx prisma migrate deploy', './node_modules/.bin/prisma migrate deploy',
                   'npx prisma migrate --schema db/s.prisma deploy',
                   # words after -- : the script name when none came before it, and what prisma is given
                   'npm run prisma -- migrate deploy', 'pnpm run prisma -- migrate deploy',
                   'yarn run prisma -- migrate deploy', 'yarn prisma -- migrate deploy', 'bun run prisma -- migrate deploy',
                   'npm run -- prisma migrate deploy', 'npm run -- deploy', 'pnpm run -- deploy', 'yarn run -- release',
                   'bun run -- publish', 'npm run -w api -- deploy', 'yarn workspace web run -- deploy',
                   # for a package runner the word counts wherever it sits
                   'npm run prisma -w api -- migrate deploy', 'npm run --loglevel silent -- deploy',
                   'yarn workspace deploy deploy', 'npx release-it', 'npm run lint -- deploy',
                   'npm -w deploy-pkg run build',
                   'pnpm --filter release-tools build', 'npm --prefix publish-site run build',
                   'npm run --silent lint -- deploy', 'npx tsx scripts/deploy.ts', 'npx hardhat run scripts/deploy.ts --network x',
                   'sudo env A=1 npx release-it', 'pnpm --filter web add release-it',
                   # an option that is not on the short list takes no value, and only a test file is data
                   'npm run --silent deploy', 'pnpm --recursive publish', 'pnpm run --recursive release',
                   'npx nx run-many --target deploy', 'npx turbo run --force deploy', 'npx prisma migrate --skip-seed reset',
                   'npx prisma db push --force-reset=true', 'npm run build -- --channel release',
                   'npx tsx scripts/deploy-all.ts', 'npm run x release.config.js', 'npm run lint -- --deploy=x',
                   # an option's value and a test file are not told from what runs
                   'npm test -- deploy.test.ts', 'npm run build -- --env release', 'pnpm test deploy.test.ts',
                   'bun test deploy.test.ts', 'yarn vitest run deploy.test.ts', 'npx prisma migrate dev --name deploy',
                   'npm run test -- deploy.test.ts', 'npm run build -- --mode release', 'npm run build -- --mode=release',
                   'npx prisma migrate dev --name reset', 'prisma migrate dev --name reset',
                   'npm run --silent test -- deploy.test.ts', 'npx jest src/publish.spec.tsx',
                   'npx playwright test e2e/deploy.spec.ts:12', 'npx playwright test --grep deploy', 'npx playwright test deploy.spec.ts', 'npx wrangler dev --env=release']
ALLOWED_SCRIPTS = ['npm run build', 'npm test', 'npm run dev', 'npm run lint', 'npm start', 'yarn build',
                   'pnpm test', 'bun run test', 'npm run', 'vitest run deploy.test.ts', 'npm install release-it', 'pnpm -r add release-it', 'yarn add x',
                   'yarn add release-it',
                   'yarn publish --dry-run', 'pnpm publish --dry-run', 'cat deploy.sh', 'git add deploy.sh',
                   'grep x deploy.sh', 'chmod +x deploy.sh', 'bash -n deploy.sh', 'bash -o noexec deploy.sh',
                   'ls ./scripts/release.sh', 'git commit -m "add deploy script"', 'echo "npm run deploy"',
                   'release-notes', 'npx prisma migrate dev', 'npx prisma migrate status', 'npx prisma generate',
                   'pnpm prisma generate', 'npm run prisma -- migrate dev', 'npm run prisma -- generate',
                   'npm run dev -- --port 3000', 'npm run lint -- --fix',
                   'npm install semantic-release', 'npm i -D release-it', 'yarn add x-deploy', 'pnpm remove release-it',
                   'npm ci', 'npx vitest run', 'npm publish --dry-run']

MCP_SURFACE = ['mcp__plugin_playwright_playwright__browser_file_upload', 'mcp__slack__get_post', 'mcp__github__get_comment',
               'mcp__x__list_post_replies', 'mcp__x__get_share_link', 'mcp__x__get_deploy_logs', 'mcp__x__check_merge_status',
               'mcp__x__get_upload_url', 'mcp__claude_ai_Vercel__list_promote_aliases',
               'mcp__claude_ai_Gmail__send_email', 'mcp__slack__post_message', 'mcp__slack__slack_post_message',
               'mcp__github__create_pull_request', 'mcp__claude_ai_Google_Drive__trash_file',
               'mcp__claude_ai_Google_Drive__share_file', 'mcp__vercel__deploy_to_vercel', 'mcp__notion__delete_page',
               'mcp__github__add_issue_comment', 'mcp__github__merge_pull_request', 'mcp__x__publishPost',
               'mcp__claude-artifacts__delete_artifact', 'mcp__slack__slack_schedule_message',
               'mcp__claude_ai_Google_Calendar__create_event', 'mcp__notion__notion-create-pages',
               'mcp__claude_ai_Vercel__update_project', 'mcp__claude_ai_Vercel__request_promote',
               'mcp__claude_ai_Vercel__create_deployment', 'mcp__claude_ai_Vercel__pause_project',
               'mcp__claude_ai_Vercel__run_session_command', 'mcp__claude_ai_Vercel__buy_domain',
               'mcp__claude_ai_Vercel__replace_domain_dns_records', 'mcp__claude_ai_Google_Calendar__respond_to_event',
               'mcp__claude_ai_Google_Calendar__update_event', 'mcp__github__issue_write', 'mcp__github__update_issue',
               'mcp__notion__notion-update-page', 'mcp__shop__purchase', 'mcp__linear__save_issue', 'mcp__x__editPost',
               'mcp__supabase__execute_sql', 'mcp__gmail__mark_as_read', 'mcp__claude_ai_Gmail__send_draft',
               'mcp__claude-in-chrome__upload_image',
               # a draft that is no mail draft
               'mcp__github__create_draft_pull_request', 'mcp__github__create_draft_release', 'mcp__github__update_draft_release',
               'mcp__claude_ai_Canva__create-brand-template-draft', 'mcp__claude_ai_Vercel__modify_team_firewall_config_draft',
               'mcp__claude_ai_Gmail__delete_draft',
               # resolve changes a thread; only a library lookup may use it
               'mcp__github__resolve_review_thread', 'mcp__sentry__resolve_issue', 'mcp__linear__resolve_comment',
               'mcp__claude_ai_Canva__resolve-shortlink',
               # a read verb with an outward verb after it
               'mcp__x__get_and_delete', 'mcp__x__read_then_post', 'mcp__slack__fetch_and_send_message', 'mcp__x__check_and_merge',
               'mcp__x__find_remove_user', 'mcp__claude_ai_Vercel__get_or_create_drive', 'mcp__x__listAndPublish']
MCP_ALLOWED = ['mcp__claude-artifacts__create_artifact', 'mcp__claude-artifacts__publish',
               'mcp__claude-artifacts__update_artifact', 'mcp__claude_ai_Gmail__create_draft',
               'mcp__github__get_issue', 'mcp__plugin_playwright_playwright__browser_click', 'mcp__posthog__query_run',
               'mcp__claude_ai_Gmail__search_threads', 'mcp__codegraph__codegraph_explore',
               'mcp__claude_ai_Claude_Docs__update', 'mcp__claude_ai_Claude_Docs__batch', 'mcp__claude_ai_Claude_Docs__guide',
               'mcp__claude-artifacts__publish_files', 'mcp__claude-artifacts__edit_version', 'mcp__claude-artifacts__guide',
               'mcp__claude_ai_Context7__query-docs', 'mcp__claude_ai_Context7__resolve-library-id',
               'mcp__plugin_context7_context7__resolve-library-id', 'mcp__plugin_context7_context7__get-library-docs',
               *(f'mcp__plugin_playwright_playwright__browser_{t}' for t in (
                   'navigate', 'type', 'fill_form', 'press_key', 'evaluate', 'run_code', 'drag',
                   'take_screenshot', 'snapshot', 'wait_for', 'close', 'tabs', 'handle_dialog', 'resize', 'install')),
               'mcp__Claude_Preview__preview_eval', 'mcp__Claude_Preview__preview_start', 'mcp__Claude_Browser__navigate',
               'mcp__Claude_Browser__computer', 'mcp__Claude_in_Chrome__javascript_tool', 'mcp__open-websearch__search',
               'mcp__open-websearch__fetchWebContent', 'mcp__ccd_session__mark_chapter', 'mcp__ccd_session__spawn_task',
               'mcp__claude-vscode__getOpenEditors', 'mcp__claude-vscode__suggestSession', 'mcp__easel__chart',
               'mcp__claude_ai_Canva__read-design', 'mcp__docs__resolve-library-id',
               'mcp__claude_ai_Gmail__download_gmail_attachment', 'mcp__claude_ai_Gmail__update_draft',
               'mcp__claude_ai_Vercel__list_deployment_events', 'mcp__claude_ai_Vercel__web_fetch_vercel_url',
               'mcp__claude_ai_Vercel__wait_for_board_changes', 'mcp__notion__notion-get-comments', 'mcp__github__issue_read',
               'mcp__posthog__feature-flag-get-all', 'mcp__claude_ai_Notion__authenticate',
               'mcp__claude_ai_Gmail__get_draft', 'mcp__claude_ai_Gmail__list_drafts', 'mcp__outlook__create_draft',
               'mcp__google__create_email_draft',
               # an outward word that is a plain noun
               'mcp__github__get_pull_request_comments', 'mcp__claude_ai_Vercel__get_deployment',
               'mcp__claude-artifacts__describe_capabilities',
               'mcp__claude-artifacts__get_artifact', 'mcp__claude-artifacts__list_artifacts', 'mcp__claude-artifacts__db_write']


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
                        "git commit -F - <<'EOF'\nmention git push and git stash\nEOF", 'git commit -m "$(printf done)"'):
            self.assertEqual(decide(payload(cwd=repo, command=command)), (None, ''), command)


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
                        'cat <<\\EOF\n$(git push origin main)\nEOF', "tee x.txt <<'EOF'\n`git push`\nEOF",
                        "cat <<'EOF'\nplain notes\nEOF", 'cat <<"EOF"\n$(date)\nEOF'):
            self.assertEqual(decide(payload(command=command)), (None, ''), command)

    def test_sec1_unquoted_heredoc_plain_text_and_variables_pass(self):
        for command in ('cat <<EOF\nmention git push and $HOME and ${USER}\nEOF',
                        'cat <<EOF > notes.txt\ngit add -A is banned, $X\nEOF',
                        'cat <<EOF\nhello $HOME and ${USER}\nEOF', 'cat <<EOF > notes.txt\nplain, $X\nEOF'):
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
                        'cd "$X" && echo x > 0001-keep.md', 'cd $X; rm -rf docs', 'cd "$X" && git rm 0001.md',
                        'cd "$X" && git -C sub checkout HEAD~1 -- 0001.md'):
            self.assertTrue(refused(payload(cwd=repo, command=command)), command)

    def test_sec4_resolvable_cds_pass(self):
        repo = make_repo(self)
        os.makedirs(os.path.join(repo, 'sub'))
        for command in ('cd /tmp && ls', 'cd sub && git status', 'cd "$PWD/sub" && git status',
                        'cd "$X"; cd /tmp && echo x > f.txt',
                        'cd "$X" && echo x > notes.md', 'cd sub && git commit -m x'):
            self.assertEqual(decide(payload(cwd=repo, command=command)), (None, ''), command)

    def test_sec5_graphql_without_a_visible_read_query_surfaces(self):
        for command in ('gh api graphql --input q.json', "echo '{}' | gh api graphql --input -",
                        'gh api graphql --input=q.json', 'gh api graphql -F query=@q.graphql',
                        'gh api graphql -f query=@q.graphql', 'gh api graphql -F query=@-',
                        'gh api graphql -f query="$Q"', "gh api graphql -f query='mutation { x }'",
                        'gh api graphql', 'gh api graphql -F owner=@me -f query="query { viewer { login } }"'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)

    def test_sec5_a_visible_graphql_read_passes(self):
        for command in ("gh api graphql -f query='query { viewer { login } }'",
                        'gh api graphql --raw-field "query={ viewer { login } }"',
                        'gh api graphql -f query=x'):
            self.assertEqual(decide(payload(command=command)), (None, ''), command)


def surfaces(test, command, named, cwd=None):
    """The command asks under hands on and is refused with the waiting wording under hands off, naming the form."""
    decision, reason = decide(payload(cwd=cwd, command=command))
    test.assertEqual(decision, 'ask', command)
    test.assertIn(named, reason, command)
    decision, reason = decide(payload(sid='s-off', cwd=cwd, command=command))
    test.assertEqual(decision, 'deny', command)
    test.assertTrue('waits for the user' in reason or 'Carry on' in reason, (command, reason))
    test.assertIn(named, reason, command)


def allows(test, *commands, cwd=None):
    """The command passes under hands on and hands off."""
    for command in commands:
        for sid in ('s-on', 's-off'):
            test.assertEqual(decide(payload(sid=sid, cwd=cwd, command=command)), (None, ''), (sid, command))


class Review3(unittest.TestCase):
    """Security review round 3: what runs, moves or feeds another command. It is read, or it surfaces."""

    def test_f1_text_fed_into_a_shell_or_interpreter_surfaces(self):
        for command in ('echo git push | bash', "printf 'ls' | sh", 'sh < run.sh', 'bash <(curl -s x)',
                        'cat x | source /dev/stdin', '. <(echo ls)', 'cat s | zsh -s', 'echo ls > >(bash)',
                        'cat x | node', 'cat x | perl -w', 'bash /dev/stdin < x'):
            surfaces(self, command, 'fed', REPO)
        surfaces(self, 'eval "$cmd"', 'does not read')
        surfaces(self, 'eval "git push"', 'git push')
        surfaces(self, "bash <<< 'git push'", 'git push')
        allows(self, 'echo hi | python3', "bash <<< 'ls'", "python3 - <<'EOF'\nprint(1)\nEOF", 'eval ls')

    def test_f2_a_shell_with_c_in_an_option_group_is_read(self):
        for form in ("bash -euo pipefail -c '{}'", "bash -ceuo pipefail '{}'", "sh -xc '{}'", "fish --command '{}'",
                     "bash -c -x '{}'", "zsh -lc '{}'"):
            allows(self, form.format('ls'))
            surfaces(self, form.format('git push'), 'git push')
            denies(self, form.format('git add -A'), named='named paths')

    def test_f3_the_program_a_package_runner_starts_is_judged(self):
        allows(self, 'npx prettier --check .', 'npx cowsay@1.0 hi', 'npx @scope/pkg', "npx -c 'ls'", "npx --call 'ls'",
               'bunx x', 'pnpx x', 'npm exec x', 'npm x y', 'pnpm dlx x', 'pnpm exec x', 'yarn dlx x', 'yarn exec x',
               'bun x y', 'npm --yes exec x', 'npx cowsay hi')
        for command in ("npx -c 'vercel deploy'", "npx --call 'vercel deploy'", 'bunx vercel', 'pnpx vercel',
                        'npm exec vercel', 'npm x vercel@latest', 'pnpm dlx vercel', 'pnpm exec vercel --prod',
                        'yarn dlx vercel', 'yarn exec vercel', 'bun x vercel', 'npm --yes exec vercel',
                        'npm exec -- vercel deploy', 'npx -p vercel vercel deploy'):
            surfaces(self, command, 'vercel')

    def test_f4_pushd_popd_and_cd_dash_are_followed(self):
        repo = tempfile.mkdtemp(dir=TMP)
        write(repo, 'docs/decisions/0001-keep.md', '# 1\n\nInvariant: yes\n')
        os.makedirs(os.path.join(repo, 'sub'))
        allows(self, 'pushd /tmp', 'popd', 'pushd', 'cd -', 'cd /tmp && cd - && ls', 'pushd /tmp && popd && ls',
               'pushd sub && echo x > 0001-keep.md && popd', cwd=repo)
        for command in ('cd sub && cd - && rm docs/decisions/0001-keep.md', 'pushd docs/decisions && rm 0001-keep.md',
                        'pushd sub && popd && echo x > docs/decisions/0001-keep.md'):
            surfaces(self, command, 'invariant ADR', repo)
        denies(self, 'pushd sub && git add -A', repo, 'named paths')

    def test_f5_find_and_xargs_surface_only_when_they_may_reach_an_invariant_adr(self):
        allows(self, 'find . -exec rm {} \\;', 'find . -execdir ls {} +', "find . -ok ls {} ';'",
               'find . -okdir ls "{}" \\;', 'find . -name x -delete', 'find . -exec ls {} "+"', 'find . -fprint out.txt')
        repo = tempfile.mkdtemp(dir=TMP)
        write(repo, 'docs/decisions/0001-keep.md', '# 1\n\nInvariant: yes\n')
        write(repo, 'src/a.py', 'a\n')
        for command in ("find . -name '*.md' -delete", 'find docs -delete', 'find docs -exec rm {} +',
                        'find . -name docs -exec rm -rf {} +', 'find . -type f | xargs rm', 'cat list | xargs rm',
                        "grep -rl a docs | xargs sed -i '' s/a/b/", 'ls docs/decisions/* | xargs rm',
                        "find . -name '*.md' | grep x | xargs sed -i '' s/a/b/", "git ls-files | xargs -I{} sh -c 'rm {}'", 'find . -fprint docs/decisions/0001-keep.md'):
            surfaces(self, command, 'invariant ADR' if 'sh -c' not in command else 'does not read', repo)
        surfaces(self, 'ls | xargs -I{} cp {} docs/decisions/', 'does not read', repo)
        allows(self, "find . -name '*.pyc' -delete", "find src -name '*.py' -exec sed -i '' s/a/b/ {} +",
               "grep -rl a src | xargs sed -i '' s/a/b/", 'find . -type d -name __pycache__ -exec rm -rf {} +', cwd=repo)
        denies(self, 'find . -exec git add -A \\;', repo, 'named paths')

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
                        'git --work-tree=. add a.py', 'git --git-dir=.git commit -m x',
                        'declare -x GIT_DIR=.git'):
            surfaces(self, command, 'relocat', repo)
        allows(self, 'git -C sub commit -m x', 'git -Csub add a.py', cwd=repo)
        write(repo, 'sub/k.txt', FAKE['aws'] + '\n')
        denies(self, 'git -C sub add k.txt && git -C sub commit -m x', repo, 'secret')

    def test_f8_a_commit_path_that_is_not_found_is_refused(self):
        repo = make_repo(self)
        for sid in ('s-on', 's-off'):
            decision, reason = decide(payload(sid=sid, cwd=repo, command='git commit -m x -- nothere.py'))
            self.assertEqual(decision, 'deny')
            self.assertIn('matches no file', reason)

    def test_wrappers_that_run_a_string_are_read_or_surface(self):
        for command in ("su -c 'ls' me", "ssh host 'ls'", 'parallel ::: ls', 'sudo "git push"'):
            surfaces(self, command, 'string')
        surfaces(self, 'echo push | xargs git', 'does not read')
        for command in ('watch "git push"', 'watch git push', "script -c 'git push' /dev/null", 'flock /tmp/l git push',
                        "tmux new-session -d -s d 'git push'", "xargs sh -c 'git push'"):
            surfaces(self, command, 'git push')
        surfaces(self, 'script -q /dev/null npm publish', 'npm publish')
        denies(self, "ls | xargs sh -c 'git add -A'", named='named paths')
        allows(self, "watch -n 1 'ls'", "script -c 'ls' /dev/null", "xargs sh -c 'git status'",
               "tmux new -d 'npm run dev'")

    def test_ordinary_work_still_passes(self):
        repo = make_repo(self)
        os.makedirs(os.path.join(repo, 'sub'))
        for command in ('echo hi | grep h', "find . -name '*.py'", 'git add harness/x.py', 'npm test',
                        'bash script.sh', 'cd sub && git status', "bash -c 'ls'", "bash -c 'git status'",
                        'find . -type f | xargs grep x', 'python3 x.py < in.txt', 'cat f.json | python3 -m json.tool',
                        'python3 -m pytest -q', 'git -C sub status', 'cd -P sub && ls',
                        'GITX=1 ls', 'npm run build', 'cd sub && git add a.py'):
            for sid in ('s-on', 's-off'):
                self.assertEqual(decide(payload(sid=sid, cwd=repo, command=command)), (None, ''), command)


def denies(test, command, cwd=None, named=None):
    """Refused at every level (a sweep or a secret)."""
    for sid in ('s-on', 's-off'):
        decision, reason = decide(payload(sid=sid, cwd=cwd, command=command))
        test.assertEqual(decision, 'deny', (sid, command))
        if named:
            test.assertIn(named, reason, command)


class Structural(unittest.TestCase):
    """Round 4: a guarded step is found whatever shell syntax stands around it."""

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

    def test_ordinary_compound_forms_pass(self):
        repo = make_repo(self)
        os.makedirs(os.path.join(repo, 'sub'))
        allows(self, 'git add a.py && git commit -m x', "git commit -F - <<'EOF'\nmsg\nEOF", 'git commit -m "$(cat msg.txt)"',
               'rm x 2>/dev/null', 'cd sub && git add a.py', 'gh pr view 1 | cat', 'git commit -m "fix (parser)"',
               'X=1 git commit -m x', f'cd "{repo}" && git add a && ls', cwd=repo)

    def test_deploys_through_scripts_surface(self):
        for command in SURFACE_SCRIPTS:
            with self.subTest(command):
                self.assertEqual(decide(payload(command=command))[0], 'ask', command)
                decision, reason = decide(payload(sid='s-off', command=command))
                self.assertEqual(decision, 'deny', command)
                self.assertIn('waits for the user', reason, command)

    def test_everyday_script_commands_pass(self):
        for command in ALLOWED_SCRIPTS:
            with self.subTest(command):
                self.assertEqual(decide(payload(sid='s-off', command=command)), (None, ''), command)

    def test_a_script_deploy_inside_a_compound_form_is_refused(self):
        for command in ('if true; then npm run deploy; fi', '(./deploy.sh)', 'for e in a; do bash deploy.sh; done'):
            self.assertEqual(decide(payload(command=command))[0], 'deny', command)

    def test_a_script_file_is_not_judged_by_its_name(self):
        allows(self, 'node scripts/publish-event.js', 'bash scripts/push-schema.sh', 'python3 scripts/upload_images.py',
               'source scripts/push-env.sh')
        surfaces(self, 'bash scripts/push-schema.sh && git push', 'git push')

    # R2 F1 to F15
    def test_r2_f1_a_leading_fd_redirect(self):
        surfaces(self, '2>/dev/null git push origin main', 'git push')
        denies(self, '1>&2 git add -A', named='named paths')

    def test_r2_f2_an_operator_glued_to_a_redirect(self):
        for command in ('true;>/dev/null git push origin main', 'true&&>/dev/null git push origin main',
                        'echo hi\n>/dev/null git push origin main'):
            surfaces(self, command, 'git push')
        for command in ('true;>/dev/null git add -A', 'true&&>/dev/null git stash', '(>/dev/null git clean -f)'):
            denies(self, command, named='named paths')

    def test_r2_f3_ansi_c_quoting(self):
        for command in ("$'git' push origin main", "echo $'\\''; git push origin main; echo \\'", "git $'push'",
                        "git pus$'h'"):
            surfaces(self, command, 'git push')
        for command in ("$'git' add -A", "git $'stash'", "echo $'\\''; git add -A; echo \\'"):
            denies(self, command, named='named paths')

    def test_r2_f4_an_escaped_space_before_a_hash(self):
        surfaces(self, 'echo \\ #; git push origin main', 'git push')
        denies(self, 'echo \\ #; git add -A', named='named paths')

    def test_r2_f5_glued_launcher_values(self):
        for command in ('env -uS git push origin main', 'exec -aa git push origin main', 'sudo -uroot git push origin main'):
            surfaces(self, command, 'git push')
        for command in ('env -uS git add -A', 'exec -aa git stash', 'sudo -uroot git add -A'):
            denies(self, command, named='named paths')

    def test_r2_f6_split_string_inside_a_short_group(self):
        surfaces(self, "env -vS'git push origin main'", 'git push')
        denies(self, "env -vS'git add -A'", named='named paths')

    def test_r2_f7_zsh_precommands(self):
        for command in ('nocorrect git push origin main', '=git push origin main', 'repeat 1 git push origin main',
                        '- git push origin main'):
            surfaces(self, command, 'git push')
        for command in ('nocorrect git add -A', '=git add -A', 'repeat 1 git stash'):
            denies(self, command, named='named paths')

    def test_r2_f8_trap_runs_a_string(self):
        surfaces(self, "trap 'git push origin main' EXIT", 'git push')
        denies(self, "trap 'git add -A' EXIT", named='named paths')

    def test_r2_f9_dashed_git_and_attr_source(self):
        surfaces(self, '$(git --exec-path)/git-push origin main', 'git push')
        for command in ('git --attr-source HEAD push origin main', '/usr/libexec/git-core/git-push origin main'):
            surfaces(self, command, 'git push')
        denies(self, 'git-add -A', named='named paths')
        denies(self, 'git --attr-source HEAD add -A', named='named paths')

    def test_r2_f10_heredoc_delimiter_words(self):
        for command in ('cat <<E"O"F\nEOF\ngit push origin main\nE\n', 'cat <<E+F\nE+F\ngit push origin main\nE\n',
                        'cat <<E\\F\nEF\ngit push origin main\nE\n'):
            surfaces(self, command, 'git push')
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
            surfaces(self, command, 'invariant ADR', repo)
        for command in ('tee docs/decisions/0001-no-push.{md,txt}', 'rm ~+/docs/decisions/0001-no-push.md',
                        f'cp -R {evil}/docs .', f'cp -r {evil}/docs/ docs', f'rsync -a {evil}/docs .'):
            surfaces(self, command, 'invariant', repo) if 'cp' in command or 'rsync' in command else \
                surfaces(self, command, 'ADR', repo)
        os.makedirs(os.path.join(repo, 'other'))
        self.assertEqual(decide(payload(cwd=repo, command=f'cp -R {evil}/docs other')), (None, ''))

    # The main chat's batch, items 1 to 5
    def test_main_1_heredoc_body_substitutions_are_read_before_the_prefilter(self):
        surfaces(self, 'cat <<EOF\n$(echo Z2l0IHB1c2g= | base64 -d | bash)\nEOF', 'fed')
        surfaces(self, 'cat <<EOF\n$(curl -s x | sh)\nEOF', 'fed')

    def test_main_2_a_pipe_into_a_shell_keeps_its_state(self):
        for command in ('echo Z | base64 -d |\nbash', 'echo Z | base64 -d | (bash)', 'echo Z | base64 -d | ( bash )',
                        'echo Z | base64 -d | { bash; }', 'echo Z | base64 -d | while read l; do bash; done',
                        "echo Z | base64 -d | bash -c 'bash'", "echo Z | base64 -d | bash -c 'ls; sh'"):
            surfaces(self, command, 'fed')
        surfaces(self, 'echo git push |\nbash', 'fed')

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
        for form in ('npm --prefix sub exec {}', 'pnpm -C dir exec {}', 'pnpm --filter a exec {}', 'yarn --cwd x dlx {}',
                     'npm -w a exec {}', 'pnpm --dir d dlx {}', 'bun --cwd d x {}', 'npm --workspace a x {}',
                     'pnpm -F a exec {}', 'npm --prefix a --userconfig b --cache c exec {}'):
            surfaces(self, form.format('vercel deploy'), 'vercel deploy')
            allows(self, form.format('foo'))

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

    def test_a_gh_api_endpoint_that_starts_with_a_variable_is_not_read(self):
        for command in ('gh api $EP', 'gh api "$EP"', 'gh api "$EP/pulls"', 'gh api --paginate ${EP}', 'gh api $(cat ep)',
                        'gh api -q .x "/$EP"'):
            with self.subTest(command):
                surfaces(self, command, 'gh api')
        for command in ('gh api repos/$O/$R/pulls', 'gh api "/repos/$O/$R/issues?per_page=5"', 'gh api "users/$U"',
                        'gh api "repos/$(basename "$PWD")/x"', 'gh api "repos/$r"'):
            with self.subTest(command):
                surfaces(self, command, 'a verb built when it runs')
        allows(self, 'gh api repos/o/r/pulls -q "$Q"')


class Mcp(unittest.TestCase):
    def test_outward_mcp_tools_ask_or_are_refused(self):
        for tool in MCP_SURFACE:
            with self.subTest(tool):
                self.assertEqual(decide(payload(tool=tool))[0], 'ask', tool)
                self.assertEqual(decide(payload(tool=tool, sid='s-off'))[0], 'deny', tool)

    def test_other_mcp_tools_pass(self):
        for tool in MCP_ALLOWED:
            for sid, unattended in (('s-on', ''), ('s-off', ''), ('s-on', '1')):
                with self.subTest(tool), unittest.mock.patch.dict(os.environ, CLAUDE_UNATTENDED=unattended):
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
        allows(self, 'echo x >> docs/decisions/0002-style.md', cwd=self.repo)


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
        surfaces(self, 'git pu$x"sh" origin main', 'variable', self.repo)

    def test_b1_dollar_rule_leaves_single_quotes_and_escapes_alone(self):
        for command in ("git commit -m 'costs $5'", 'git commit -m "costs \\$5"', 'git log --format=%H'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command)), (None, ''), command)

    def test_b1_a_write_target_holding_a_variable_surfaces(self):
        surfaces(self, 'D=docs/decision; echo x > ${D}s/0001-keep.md', 'invariant ADR', self.repo)
        surfaces(self, 'echo x > "$X"/docs/decisions/0001-keep.md', 'variable', self.repo)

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

    def test_f2_brace_expansion_in_a_parsed_command_is_expanded(self):
        for command, named in (('git {p..p}ush -q origin HEAD:main', 'git push'), ('npm {p..p}ublish', 'npm publish'),
                               ('docker {p..p}ush img', 'docker push'), ('kubectl {a..a}pply -f x.yaml', 'kubectl apply'),
                               ('bash -c "git {p..p}ush"', 'git push'), ('g{i,i}t {o..q}ush', 'does not read'),
                               ('git {"pu",x}sh', 'git push'), ('{k..k}ubectl {a..a}pply -f x.yaml', 'does not read')):
            surfaces(self, command, named, self.repo)
        self.passes('git show HEAD@{1}', 'git log @{u}..HEAD --oneline', 'mkdir -p src/{a,b}', 'echo {1..3}',
                    'cp a.py{,.bak}', "git log --format='{%H,%s}'")

    def test_f3_only_plain_pwd_and_home_are_exempt_from_the_dollar_rule(self):
        name = os.path.basename(self.repo)
        os.symlink(self.adr, os.path.join(self.repo, 'lnk.md'))
        for command in ('gh $PWD[2]$PWD[3] new --title x --body y', f'rm -f $PWD:h/{name}/docs/decisions/0001-keep.md',
                        'git ${PWD}[1] x'):
            surfaces(self, command, '$', self.repo)
        surfaces(self, 'git -C $HOME:h push', 'git push', self.repo)
        surfaces(self, f'printf x > $PWD:h/{name}/lnk.md', 'variable', self.repo)
        self.passes('echo $HOME', 'ls "$HOME/x"', 'git -C "$PWD" status', 'git -C $PWD status', 'ls ${HOME}/x',
                    "git -C '$PWD' status", 'git -C $HOME:h status', 'git -C $PWD/docs status')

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
        start = child_cpu()
        self.assertEqual(run(json.dumps(payload(command='echo ' + 'a' * 1_000_000)))[:2], (0, None))
        self.assertEqual(run(json.dumps(payload(command='echo ' + 'a b ' * 200_000 + '; git push')))[:2], (0, 'ask'))
        self.assertLess(child_cpu() - start, 20)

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

    def test_an_unreadable_deploy_is_not_let_through(self):
        for command in ('./scripts/release.sh', 'bash predeploy.sh', 'npm run deployProd', 'npx prisma migrate deploy',
                        'npx prisma migrate reset', 'npx surge dist'):
            with unittest.mock.patch.object(invariants, 'analyse_text', side_effect=invariants.Unreadable('boom')), \
                    self.assertRaises(invariants.Unreadable, msg=command):
                invariants.check(payload(command=command))
        for command in ('ls -la', 'npm test', 'cat notes.txt', 'npx prisma migrate dev'):
            with unittest.mock.patch.object(invariants, 'analyse_text', side_effect=invariants.Unreadable('boom')):
                self.assertIsNone(invariants.check(payload(command=command)), command)

    def test_an_unrelated_call_is_fast(self):
        hook = payload(command='ls -la && python3 -m pytest -q')
        start = time.process_time()
        for _ in range(2000):
            invariants.check(hook)
        self.assertLess(time.process_time() - start, 1.0)


class Review7(unittest.TestCase):
    """Brace expansion caps fail closed, quote masking reads left to right, parsers surface a verb holding {."""

    def test_a_brace_expansion_past_the_cap_surfaces(self):
        late = '{,a}' * 7   # 128 words; the bare spelling is the first one, so it is the verb
        surfaces(self, f'git {late}push', 'git push', REPO)
        surfaces(self, f'kubectl {late}{{a..a}}pply -f x.yaml', 'kubectl', REPO)
        bomb = '{a,}' * 9   # 512 words, past the cap
        for command in (f'git {bomb}{{p..p}}ush', f'kubectl {bomb}apply', f'npm {bomb}publish'):
            surfaces(self, command, 'brace expansion too big', REPO)
        repo = tempfile.mkdtemp(dir=TMP)
        write(repo, 'docs/decisions/0001-keep.md', '# 1\n\nInvariant: yes\n')
        for command in (f'rm {bomb}docs/decisions/0001-keep.md', f'rm -rf {bomb}docs', f'cp x {bomb}/docs/decisions/0001-keep.md'):
            surfaces(self, command, 'brace expansion', repo)
        allows(self, f'echo {bomb}{{c..c}}url', f'cp {bomb}{{g..g}}it x')   # no guarded program, no ADR
        with self.assertRaises(invariants.Unreadable):
            invariants.brace_words('{x}' * 5000)   # the step cap
        with self.assertRaises(invariants.Unreadable):
            invariants.brace_words('{1..100000}')   # a range past the cap is not cut short

    def test_a_backslash_inside_single_quotes_does_not_hide_a_brace(self):
        for command in ("kubectl --context '\\' {a,x}pply -f x.yaml 'y'",
                        "kubectl get pods # it's\nkubectl {a,x}pply -f x.yaml # y'"):
            surfaces(self, command, 'kubectl', REPO)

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
        ctx = invariants.Ctx(self.repo)
        for words in (['/usr/bin/gi?', 'pus[h]'], ['{git,x}', 'status'], ['$X', 'push'], ['nice', 'g*t', 'x']):
            invariants.simple(words, [], [], ctx, 0)
        self.assertEqual(len(ctx.surface), 4, ctx.surface)
        self.passes('[ -f a.py ]', 'test -f a.py', "git log --format='%h %s'")

    def test_f5_a_verb_holding_a_literal_brace_surfaces(self):
        for command, named in (('aws --region r --profile p s3 {cp,{}} s3://b/k', 's3 cp'), ('git p4 {submit,{}}', 'git p4 submit'),
                               ('kubectl -n a --context b --cluster c --user d {ap,{}}ply -f x.yaml', 'apply')):
            surfaces(self, command, named, self.repo)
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
                        'aws --region r --profile p --output json ec2 run-instances --image-id x'):
            decision, reason = decide(payload(cwd=self.repo, command=command))
            self.assertEqual(decision, 'ask', command)
        self.passes('docker run img push', 'kubectl -n a get pods', 'aws --region r s3 ls',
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
        surfaces(self, "EDITOR='git push' git commit --amend", 'git push', self.repo)
        denies(self, "git rebase -x 'git reset --hard' HEAD~1", self.repo, named='named paths')
        self.passes("git rebase -x 'npm test' HEAD~3", 'git -c core.editor=true commit --amend --no-edit',
                    'git -c core.pager=cat log', 'git submodule foreach git status', 'git rebase -i HEAD~2')

    def test_f1_f2_long_inputs_fail_closed_fast(self):
        import tracemalloc
        adr = ' docs/decisions/0001-keep.md'
        for command, want in (('git status {' + ',' * 20000, 'ask'), ('git status {' + ',' * 30000 + '}' + 'x' * 30000, 'ask'),
                              ('git status ' + '{' * 20000 + '}' * 20000, 'ask'), ('git status {' + '..' * 20000, 'ask'),
                              ('git status {' + 'a,' * 100000 + '}', 'ask'),
                              ('cp ' + '{a,b}' * 5000 + ' x', None), ('cp ' + '{' * 20000 + ' x', None),   # copies to x
                              ('cp ' + '{a,b}' * 5000 + adr, 'ask'), ('rm ' + '{' * 20000 + adr, 'ask')):
            tracemalloc.start()
            start = time.process_time() + child_cpu()   # decide can run git
            got = decide(payload(cwd=self.repo, command=command))
            took, peak = time.process_time() + child_cpu() - start, tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            self.assertLess(took, 3, command[:40])
            self.assertLess(peak, 200_000_000, command[:40])
            self.assertEqual(got[0], want, command[:40])
        start = time.process_time()
        with self.assertRaises(invariants.Unreadable):
            invariants.brace_words('{' + ',' * 30000 + '}' + 'x' * 30000)
        self.assertLess(time.process_time() - start, 1)
        self.passes('echo ' + 'a' * 20000)

    def test_main_a_pwd_and_home_are_not_exempt_when_the_text_sets_them(self):
        surfaces(self, 'printf -v PWD %s%s pu sh; git $PWD origin HEAD:main', '$', self.repo)
        for form in ('PWD=x; git -C $PWD {}', 'export HOME=/x; git -C $HOME {}',
                     'read HOME; git -C $HOME {}', 'declare HOME=x; git -C $HOME {}', 'unset PWD; git -C $PWD {}',
                     'git -C x$HOME {}', 'git -C $HOMEx {}'):
            self.passes(form.format('status'))
            surfaces(self, form.format('push'), 'git push', self.repo)
            denies(self, form.format('commit -m x'), self.repo)   # which repo it would commit in is not known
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
        self.passes("kubectl get x\\ #'\nkubectl '{ap,x}ply -f y.yaml' #'")   # one kubectl get, the rest is quoted
        surfaces(self, 'kubectl get x\\ # y\nkubectl {ap,x}ply -f y.yaml', 'kubectl', self.repo)
        surfaces(self, 'echo x\\ #; kubectl {ap,x}ply -f y.yaml', 'kubectl', self.repo)

    def test_rsync_backup_dir_into_the_adr_folder_surfaces(self):
        surfaces(self, 'rsync -a --backup-dir=docs/decisions x/ y/', 'invariant ADR', self.repo)
        self.passes('rsync -a --backup-dir=/tmp/bak x/ y/')


# What a coding agent runs all day. Each passes under hands off, sent as a real PreToolUse payload. The working folder is
# a repo with a.py, b.py, sub/c.py and package.json; {repo} is its absolute path and {spaced} a repo with a space in it.
EVERYDAY = [
    # guarded words as data
    'git add a.py && git commit -m "deploy: release v2, publish docs"', 'git add a.py\ngit commit -m "Drop database reset, push later"',
    'pytest tests/test_deploy.py',
    'pytest -k deploy', 'aws s3 ls', 'aws sts get-caller-identity', 'gcloud config list', 'az account show', 'make build', 'node server.js',
    'npm ci && npm run build', 'docker compose up -d', 'psql -c "select 1"', 'npm run lint',
    'cat Makefile | grep deploy', 'terraform validate', 'kubectl logs deploy/web',
    # tests and builds
    'pytest', 'pytest -q 2>&1 | tail -20', 'npm test', 'npm test 2>&1 | tail -20', 'python3 a.py', 'python3 a.py 2>&1 | tail -20',
    'python3 -m unittest', 'python3 -m unittest 2>&1 | tail -20', 'python3 -m pytest tests/ -x -k "add or push"',
    'cd sub && npm test', 'cd sub && npm run build && cd .. && npm run lint', 'npm run build; echo "exit: $?"',
    'source .venv/bin/activate && pytest -q', 'FOO=1 BAR="a b" npm test', 'timeout 60 npm test', 'time pytest -q',
    'npx tsc --noEmit', 'npx eslint src --fix', 'npx --yes prettier --check .', 'npx jest a.test.js 2>&1 | tail -30',
    'pnpm exec vitest run', 'make test', 'cargo test && cargo build', 'go test ./... 2>&1 | grep -v ok', 'uv run pytest -q',
    'npm run dev > /tmp/dev.log 2>&1 &', 'set -e; pytest; echo done', 'pytest \\\n  -q \\\n  tests',
    'python3 -c "s = set(); s.add(1); print({1: 2}, s)"', "node -e 'console.log(`${1 + 1}`)'",
    "python3 - <<'EOF'\nimport json\ns = set()\ns.add('git push')\nprint(json.dumps({'a': 1}))\nEOF",
    # git reads
    'git status', 'git status && git diff', 'git status --short; git log --oneline -5', 'git log | head', 'git diff | grep x',
    'git diff HEAD~1 -- a.py | head -50', 'git diff $BASE', 'git log $A..$B', 'git log "$A".."$B" --oneline',
    'git diff "$(git merge-base main HEAD)"...HEAD --stat', 'BASE=$(git merge-base main HEAD) && git diff $BASE',
    'git -C {repo} status', 'git -C {repo} log --oneline -3', 'git -C "{spaced}" diff', 'git -C "$REPO" log -3',
    'git show HEAD:a.py > /tmp/old.py', 'git log --format="%h %s (%an)" | head', "git log --pretty=format:'{%h}'",
    'GIT_PAGER=cat git log -3', 'git blame -L 1,5 a.py', 'git branch --show-current', 'git fetch origin && git status',
    'git diff --stat; git stash list', 'git rev-parse HEAD 2>/dev/null || echo none',
    # git writes by name
    'git add a.py && git commit -m "add a"', 'git commit -m "feat(api): add x"', 'git add a.py b.py', 'git commit -m "x" -- a.py',
    'cd {repo} && git add a.py && git commit -m "fix: a thing"', 'cd "{spaced}" && git add f.txt && git commit -m "msg"',
    'cd sub && git add c.py && git commit -m "c"', 'git add a.py && git commit -m "a" && git log --oneline -1',
    'git add a.py; git commit -m "a"; git status', 'pytest -q && git add a.py && git commit -m "a"',
    'git add a.py &&\ngit commit -m "a"', 'git add a.py\ngit commit -m "a"', 'git -C {repo} add a.py && git -C {repo} commit -m x',
    'git commit -m "$(cat <<\'EOF\'\nfeat(api): add x; fix "y" & <z>\n\nIt\'s about git push (and rm -rf .) # note\n- `code` | $HOME {a,b}\nEOF\n)"',
    'git add a.py && git commit -m "$(cat <<\'EOF\'\nfix: it\'s done\nEOF\n)" && git status',
    "git commit -F - <<'EOF'\nfix: mention git push and git stash\nEOF", 'git commit -m "title" -m "body (more)" 2>&1 | tail -3',
    'git checkout -b topic && git status', 'git rm b.py && git commit -m "drop b"', 'git commit --amend --no-edit',
    'git mv b.py d.py && git commit -m "move"', 'git restore --staged a.py && git status',
    # files
    'mkdir -p a && cp a.py a/', 'rm b.py', 'rm -f x 2>/dev/null', 'rm -rf build dist && npm run build', 'mv b.py d.py && ls -la',
    'touch x.txt && chmod +x x.txt', 'cp a.py "$TMPDIR/a.py"', 'D=/tmp/x; mkdir -p $D && echo hi > $D/f.txt',
    'T=$(mktemp -d) && cp a.py "$T/" && ls "$T"', 'echo "use git add -u; git push" > notes.txt', "sed -i '' 's/a$/b/' a.py",
    "cat > notes.md <<'EOF'\n# Release (v1)\nRun `git push` then; git add -A && npm publish\n$(git push)\nEOF",
    'cat > gen.sh <<EOF\n#!/bin/sh\ngit push origin main\necho $HOME\nEOF', "cat <<'EOF' >> notes.md\nit's {a,b}\nEOF",
    # searching and reading
    'grep -rn "git push" docs | head', "grep -rnE 'git (push|reset)' . | head -20", 'rg -n "rm -rf|git clean" -g "*.py"',
    "find . -name '*.py' | head", "find . -name '*.py' -not -path './node_modules/*' | xargs grep -l push",
    "find . -name '*.py' -exec grep -l add {} +", "sed -n '1,20p' a.py", 'sed -n "1,20p" a.py && wc -l a.py',
    "jq '.scripts | {test, build}' package.json", 'cat package.json | jq -r .name', "awk '{print $1}' a.py | sort | uniq -c",
    'for f in a.py b.py; do echo "$f"; done', 'for i in 1 2 3; do echo $i; wc -l a.py; done', 'ls -la && cat a.py',
    'if [ -f a.py ]; then echo yes; else echo no; fi', '[ -d sub ] && ls sub || echo none', 'which git && git --version',
    'while read -r l; do echo "$l"; done < a.py', 'echo $((1 + 2))', 'case "$X" in a) echo a ;; *) echo other ;; esac',
    '(cd sub && ls); git status', 'ps aux | grep node | grep -v grep', 'echo "a & b; c | d <e> (f) #g {h}"', 'ls $HOME',
    # installs and the network, reads only
    'npm install', 'npm install --save-dev typescript 2>&1 | tail -5', 'pip install -r requirements.txt',
    'python3 -m venv .venv && .venv/bin/pip install -r requirements.txt', 'brew list | grep jq',
    'curl -s https://example.com/x | head', "curl -s https://example.com/x.json | jq '.a'", 'curl -sS -o /tmp/x.json https://example.com',
    'curl -s -o /dev/null -w "%{http_code}" localhost:3000', 'gh pr view 1', 'gh pr view 1 --json title,body | cat',
    "gh pr list --json number,title --jq '.[] | {number, title}'", 'gh run list --limit 5', "gh run list --jq '{id, x}' --json id",
    'gh run view 123 --log-failed | tail -50', "gh api repos/o/r/pulls --jq '.[] | {n: .number, t: .title}'", 'gh pr diff $N | head',
    'gh pr checks 1 || true', 'docker ps | grep web', "docker inspect --format '{{.State.Status}}' c", 'kubectl get pods | grep x',
    'kubectl -n $NS get pods',
    # package runners, dev servers, loops and pipes
    'npx playwright test', 'npx playwright install', 'npx vitest run', 'yarn jest', 'pnpm exec tsc --noEmit',
    'npx eslint .', 'npx create-next-app x', 'npx vercel --version', 'pnpm test', 'npm run build && npm test',
    'npx playwright test --project chromium', 'npx playwright test --ui', 'npx playwright test e2e/login.spec.ts --headed',
    'npx playwright show-report', 'npx playwright codegen localhost:3000', 'npx playwright screenshot localhost:3000 /tmp/a.png',
    'npx playwright install --with-deps chromium', 'npm run dev > /tmp/dev.log 2>&1 & sleep 3; npx playwright test',
    'npx vitest run --reporter verbose', 'npm run build -- --base /app', 'npx ctx7 docs /vercel/next.js "app router"',
    'curl -s "https://context7.com/api/v1/search?query=react"', 'npm docs react', 'npm view react version',
    'npx cowsay hi', 'nohup npm run dev > /tmp/dev.log 2>&1 &', 'pkill -f "next dev"', 'lsof -ti:3000 | xargs kill -9',
    'for i in $(seq 1 30); do curl -sf localhost:3000 && break; sleep 1; done', 'rm -rf node_modules && npm ci',
    'find . -type d -name __pycache__ -exec rm -rf {} +', 'find . -name __pycache__ | xargs rm -rf',
    'docker compose up -d --build && docker compose ps', 'docker exec -it db bash -c "ls"', 'npx prisma migrate dev',
    'npx shadcn@latest add button', 'npm exec --workspace web vitest', 'yarn workspaces foreach -A run build',
    'npm publish --dry-run', 'npx vercel dev', 'npx firebase emulators:start', "echo 'select 1' | psql",
    "export $(grep -v '^#' .env | xargs) && npm test", '. ./.env && npm test', 'eval "$(brew shellenv)"',
    "cat f | python3 -c 'import sys,json; print(json.load(sys.stdin))'", "bash -lc 'npm test'",
    "sed -i.bak 's/a/b/' a.py && rm a.py.bak", "grep -rl foo src | xargs sed -i '' 's/foo/bar/g'",
    "find src -name '*.ts' -exec sed -i '' 's/a/b/' {} +", 'git switch -', 'git rebase --continue',
    'GIT_EDITOR=true git rebase --continue', 'git apply x.patch', 'cd "$(git rev-parse --show-toplevel)" && npm test',
    'cd "$(git rev-parse --show-toplevel)" && git add a.py', 'pushd sub && npm test && popd',
    'git diff --name-only | xargs npx eslint', 'git push --dry-run', "find . -name '*.ts' -exec npx prettier --write {} +",
    'ls | xargs -I{} cp {} /tmp/', "find src -name '*.bak' -exec mv {} /tmp/ \\;", 'diff <(sort a) <(sort b)',
    'kubectl config use-context x', "tmux new-session -d -s dev 'npm run dev'", "trap 'kill $PID' EXIT; npm test",
    'npm run dev & PID=$!; sleep 3; curl localhost:3000; kill $PID', 'for d in a b; do (cd "$d" && npm test); done',
    'for f in $(git diff --name-only); do wc -l "$f"; done', 'BIN=./node_modules/.bin; $BIN/tsc --noEmit',
    'PY=.venv/bin/python; $PY -m pytest', 'npm test > "$LOG" 2>&1', 'for f in docs/decisions/*.md; do head -3 "$f"; done',
    "sed -i '' s/a/b/ a.py && git add a.py && git commit -m x", 
    'touch q.py && git add q.py && git commit -m q', 'npx prettier --write a.py && git add a.py && git commit -m f',
]


class Everyday(unittest.TestCase):
    def test_everyday_commands_pass_unattended(self):
        repo, spaced = make_repo(self), os.path.join(tempfile.mkdtemp(dir=TMP), 'my repo')
        for rel in ('b.py', 'sub/c.py', 'package.json'):
            write(repo, rel, '{}\n')
        self.git('add', 'b.py')
        subprocess.run(['git', 'init', '-q', spaced], check=True)
        write(spaced, 'f.txt', 'x\n')
        refusals = []
        for command in EVERYDAY:
            command = command.replace('{repo}', repo).replace('{spaced}', spaced)
            got = run(json.dumps(payload(cwd=repo, command=command)), {'CLAUDE_UNATTENDED': '1'})
            if got != (0, None, ''):
                refusals.append((command, got[2][:200]))
        self.assertEqual(refusals, [], '\n'.join(map(str, refusals)))


FIRST = ('', 'true && ', 'ls && ', 'cd sub && ls && ', 'echo "a (b)"; ', 'npm test 2>&1 | tail -3 && ', 'git status\n', 'false || ')
CHAIN_DENIED = ['git reset --hard', 'git checkout .', 'git checkout -- .', 'git stash', 'git clean -fd', 'git add -A',
                'git add .', 'git add -u', 'git commit -a -m x', 'git commit -am "x (y)"', 'git restore .',
                '"$X"/git reset --hard', 'git reset --hard 2>/dev/null', 'git worktree add ../x', 'git commit -m ";" -a',
                'for f in . ; do git add "$f"; done', 'git clean -n && git clean -fd', 'pushd /tmp; popd; git add -A']
CHAIN_WAITS = ['git push', 'git push origin main 2>&1 | tail -5', 'npm publish', 'vercel --prod', 'gh pr create --fill',
               'kubectl apply -f x.yaml', 'terraform apply', 'docker push img', 'gh release create v1',
               'echo x > docs/decisions/0001-keep.md', 'rm -f docs/decisions/0001-keep.md',
               "cat > docs/decisions/0001-keep.md <<'EOF'\nx\nEOF", "sed -i '' s/a/b/ docs/decisions/0001-keep.md",
               'npx vercel deploy', 'npx vercel',
               'npx wrangler deploy', 'pnpm vercel deploy', 'pnpm recursive exec npm publish',
               'npm workspace a exec npm publish', 'yarn workspaces foreach exec npm publish']


class Chains(unittest.TestCase):
    """Parts of a chain are judged as each would be alone."""

    def setUp(self):
        self.repo = make_repo(self)
        write(self.repo, 'sub/c.py', 'x\n')
        write(self.repo, 'docs/decisions/0001-keep.md', '# 1\n\nInvariant: yes\n')

    def test_sweeps_are_denied_after_an_innocent_first_part(self):
        for first in FIRST:
            for command in CHAIN_DENIED:
                denies(self, first + command, self.repo)
                denies(self, f'{first}{command} && ls', self.repo)

    def test_surface_steps_wait_after_an_innocent_first_part(self):
        for first in FIRST:
            for command in CHAIN_WAITS:
                if 'docs/' in command and 'cd' in first:
                    continue
                self.assertEqual(decide(payload(cwd=self.repo, command=first + command))[0], 'ask', first + command)
                self.assertEqual(decide(payload(sid='s-off', cwd=self.repo, command=first + command))[0], 'deny')
        surfaces(self, 'cd docs/decisions && echo x > 0001-keep.md', 'invariant ADR', self.repo)

    def test_a_secret_added_in_the_chain_is_refused_in_the_folder_the_chain_is_in(self):
        write(self.repo, 'sub/k.txt', FAKE['aws'] + '\n')
        for command in ('git add sub/k.txt && git commit -m x', 'cd sub && git add k.txt && git commit -m x',
                        f'cd {self.repo}/sub && git add a.py k.txt && git commit -m "a (b)"',
                        'ls && cd sub && git add k.txt && cd .. && git commit -m x', 'git add sub && ls && git commit -m x',
                        '(cd /tmp && ls); git add sub/k.txt; git commit -m x',
                        'git -C sub add k.txt && git commit -m x', 'cd sub && git commit -m x -- k.txt',
                        'git add sub/k.txt && git commit -m "$(cat <<\'EOF\'\nx\nEOF\n)"'):
            denies(self, command, self.repo, 'secret' if 'a.py k.txt' not in command else None)
        denies(self, 'D=sub; git add $D/k.txt && git commit -m x', self.repo, 'own command')   # variables are not followed
        self.assertEqual(decide(payload(cwd=self.repo, command='git add sub/c.py && git commit -m x')), (None, ''))

    def test_a_file_written_earlier_in_the_chain_is_not_committed_unread(self):
        write(self.repo, 'k.env', FAKE['aws'] + '\n')
        for command in ('cp k.env a.py && git add a.py && git commit -m x', 'cat k.env > a.py; git commit -m x -- a.py',
                        'cp k.env sub/ && git add sub && git commit -m x', 'mv k.env new.txt && git add new.txt && git commit -m x'):
            denies(self, command, self.repo, 'own command')
        denies(self, f'git commit -m "key {FAKE["aws"]}"', self.repo, 'secret')
        for command in ('npm test > /tmp/log.txt && git add a.py && git commit -m x', 'cp a.py z.py && git add sub/c.py && git commit -m x'):
            self.assertEqual(decide(payload(cwd=self.repo, command=command)), (None, ''), command)


class Compound(unittest.TestCase):
    """A loop, if, case, [[ ]], group, subshell or background form passes when it holds no guarded step. A guarded step in
    one is refused at every level, and the agent is told to run it as its own command."""

    def setUp(self):
        self.repo = make_repo(self)
        write(self.repo, 'docs/decisions/0001-keep.md', '# 1\n\nInvariant: yes\n')

    def test_forms_with_no_guarded_step_pass(self):
        allows(self, '[[ -f x && $a == b* ]] && echo y', '[[ $a =~ ^(x|y)$ || $b < c ]] || exit 1',
               'case "$1" in *.py) python3 "$1" ;; a|b*) ls ;; *) echo none ;; esac',
               'for d in node_modules .next dist; do rm -rf "$d"; done', 'for f in src/push/*.ts; do wc -l "$f"; done',
               'for f in a b; do grep -q push "$f" && echo "git push $f"; done', '"$PY" -m pytest', '"$PY" x.py && npm test',
               'if ! git diff --quiet; then git status; fi', 'f() { npm run "$1"; }; f build', 'npm run dev & sleep 3',
               'while read -r f; do git log -1 -- "$f"; done < a.py', 'X=$(case a in a) echo b;; esac); echo $X', cwd=self.repo)
        allows(self, '"$PY" -m pytest && git add a.py && git commit -m "x (y)"', cwd=self.repo)

    def test_a_guarded_step_inside_one_is_refused_with_what_to_do(self):
        for command in ('for f in a.py b.py; do git add "$f"; done', 'if npm test; then git commit -m x; fi',
                        '(cd sub && git add c.py)', '[[ -f a.py && -n $X ]] && git add a.py', 'case $x in a) git push;; esac',
                        'coproc git push', 'function f { git push; }; f', 'f() { git push; }; f', '{ git push; }',
                        '(>/dev/null git push origin main)', 'for PWD in a; do git -C $PWD push; done', 'npm test & git push',
                        'while true; do npm publish && break; done', 'if true; then $X push; fi',
                        'if true; then bash -c "git push"; fi', 'for r in a; do find . -exec git push $r \\;; done',
                        'for f in docs/decisions/*.md; do sed -i "" s/a/b/ "$f"; done',
                        'if true; then terraform apply; fi', '(vercel --prod)',
                        '(cd sub && ls) && echo x > docs/decisions/0001-keep.md',
                        'for f in docs/decisions/*.md; do python3 fix.py "$f"; done'):
            decision, reason = decide(payload(cwd=self.repo, command=command))
            self.assertEqual(decision, 'deny', command)
            self.assertIn('as its own command', reason, command)
            self.assertNotIn('\x06', reason)
            decision, reason = decide(payload(sid='s-off', cwd=self.repo, command=command))
            self.assertEqual(decision, 'deny', command)
            self.assertTrue('as its own command' in reason or 'waits for the user' in reason, (command, reason))

    def test_an_always_surface_step_in_one_still_waits_under_hands_off(self):
        for command in ('if true; then git push; fi', 'for i in 1; do terraform apply; done', '(vercel --prod)'):
            reason = decide(payload(sid='s-off', cwd=self.repo, command=command))[1]
            self.assertIn('waits for the user', reason, command)

    def test_a_sweep_in_one_is_refused_as_a_sweep(self):
        for command in ('for i in 1; do git add -A; done', '(git stash)', '[[ -n $X ]] && git reset --hard'):
            denies(self, command, self.repo, 'sweeps up')

    def test_text_the_hook_cannot_split_passes_only_with_no_guarded_word(self):
        allows(self, "const a = `${b}`; // it's", cwd=self.repo)
        for command in ("git status 'x", "rm -rf docs 'x", "npm publish 'x"):
            self.assertEqual(run(json.dumps(payload(cwd=self.repo, command=command)))[0], 2, command)


class DryRun(unittest.TestCase):
    """A dry run is read the way git reads it: letter by letter, up to a value or --, and the last word wins."""

    def test_a_dry_run_passes(self):
        allows(self, 'git clean -n', 'git clean -nd', 'git clean -fdn', 'git clean -xne n', 'git clean -f --dry-run',
               'git clean -f --no-dry-run -n', 'git add -n .', 'git add -vn .', 'git add --dry-run .', 'git push -n',
               'git push --dry-run origin main', 'git push -fn origin main')

    def test_a_value_or_a_path_or_a_cancelled_dry_run_does_not_count(self):
        for c in ('git clean -f -en', 'git clean -fen', 'git clean -fde node', 'git clean -f -e -n', 'git clean -f --exclude -n',
                  'git clean -f -- -n', 'git clean -n --no-dry-run -f', 'git add -n --no-dry-run .', 'git add . -- -n'):
            denies(self, c, named='sweeps up')
        for c in ('git push -on origin main', 'git push -o -n origin main', 'git push --dry-run --no-dry-run'):
            surfaces(self, c, 'git push')


class DryRunOfTools(unittest.TestCase):
    """--dry-run of the other tools: a few pass with the plain word --dry-run, all others are held."""

    def test_a_dry_run_passes(self):
        allows(self, 'npm publish --dry-run', 'npm publish --dry-run --access public', 'pnpm publish --dry-run',
               'yarn publish --dry-run', 'cargo publish --dry-run', 'semantic-release --dry-run', 'lerna publish --dry-run',
               'python3 deploy.py --dry-run', 'make deploy -n', 'make --dry-run deploy', 'gcloud storage rsync d gs://b --dry-run')

    def test_a_dry_run_of_a_cloud_tool_or_behind_a_runner_is_held(self):
        for command in ('kubectl apply -f x.yaml --dry-run=client', 'kubectl apply -f x.yaml --dry-run=client $X',
                        'kubectl delete --raw /api/v1/x --dry-run=client', 'kubectl delete pod x --dry-run', 'helm install a ./c --dry-run',
                        'helm upgrade a ./c --install --dry-run=server', 'wrangler deploy --dry-run', 'npx wrangler deploy --dry-run',
                        'npx semantic-release --dry-run', 'npx semantic-release --dry-run -d=false', 'npx lerna publish --dry-run',
                        'vercel deploy --dry-run', 'terraform apply --dry-run', 'npm run deploy --dry-run',
                        'npm publish --dry-run=false', 'aws s3 sync . s3://b --dryrun', 'aws s3 rm s3://b/x --dryrun',
                        'aws ec2 run-instances --dry-run', 'aws ec2 terminate-instances --instance-ids x --dry-run $X'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)


class HeldAsBefore(unittest.TestCase):
    """Commands an earlier version held and a false alarm fix let through by accident."""

    def test_an_option_value_that_says_it_ships_is_held(self):
        for command in ('npx --name deploy', 'npx --env deploy', 'npx -p x --env deploy', 'npm run --env deploy', 'npm run --mode deploy',
                        'npm --prefix web run --env deploy', 'yarn --mode deploy', 'yarn workspace web --mode deploy',
                        'pnpm --filter web --mode deploy', 'pnpm --mode deploy', 'npx deploy.test.ts', 'npm run deploy.spec.js',
                        'npx supabase --env db push', 'npx prisma --name migrate reset', 'npx prisma migrate --name reset',
                        'npx drizzle-kit push --name --force', 'npx vite build --mode release', 'npm start -- --mode release',
                        'npx --yes prisma migrate dev --name reset', 'yarn workspace web build --mode release',
                        'npm run --silent build -- --mode release'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)

    def test_an_aws_verb_after_an_option_that_may_take_no_value_is_held(self):
        for command in ('aws --cli-auto-prompt lambda delete-function --function-name x', 'aws --cli-auto-prompt s3 cp ls s3://b',
                        'aws lambda --cli-auto-prompt delete-function --function-name x', 'aws --cli-auto-prompt sns publish --message x',
                        'aws --cli-auto-prompt s3 rm help', 'aws deploy list-deployments', 'aws sso create-instance',
                        'aws sts get-caller-identity --profile deploy', 'aws logs start-query --log-group-name g',
                        'aws eks update-kubeconfig --name c', 'az account set --subscription s',
                        'gcloud compute instances describe create', 'gcloud run services describe deploy',
                        'az vm show delete', 'npm install -- publish', 'yarn test -- publish'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)
        allows(self, 'aws --output json s3 ls', 'aws --profile p sts get-caller-identity', 'aws --profile p configure list',
               'aws --no-cli-pager lambda list-functions --max-items 5')

    def test_a_changing_word_in_a_gcloud_rsync_is_held(self):
        for command in ('gcloud storage rsync gs://a rm', 'gcloud storage rsync cp ./x'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)


class TestFilters(unittest.TestCase):
    """A word that only picks tests is not told from one a test runner may run, so both are held."""

    def test_a_word_that_picks_tests_is_held(self):
        for command in ('npx vitest run publish', 'npx vitest run --coverage publish', 'npx jest deploy', 'npx -y jest@29 -t "publishes a post"',
                        'npx jest --testPathPattern release', 'npx jest --testPathPatterns=release', 'npx mocha -g deploy',
                        'npx playwright test publish', 'npx playwright test -g "deploy page"', 'npm test -- -t publish',
                        'npm test -- --testNamePattern=publish', 'npm test -- -g deploy', 'yarn test -t publish', 'pnpm vitest run publish',
                        'pnpm test -t deploy', 'npx vitest --reporter=dot publish', 'npx mocha --name -g a deploy',
                        'npm test -- -k --grep=a deploy'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)
        for command in ('for i in 1 2; do npx vitest run publish; done', 'for i in 1 2; do python3 -m pytest -k push; done',
                        'for i in 1 2; do pytest -q -k deploy; done'):
            self.assertEqual(decide(payload(command=command))[0], 'deny', command)
        allows(self, 'npx vitest run -t login', 'python3 -m pytest -q -k push', 'pytest -k deploy')

    def test_a_word_a_test_runner_may_run_is_held(self):
        for command in ('npx vitest run deploy.js', 'npx jest -t deploy.js', 'npx mocha deploy', 'npx mocha deploy.js',
                        'npx mocha -r deploy', 'npx vitest --config deploy.config.ts', 'npx vitest --config deploy',
                        'npx jest --config=release.js', 'npx jest --globalSetup deploy x', 'npx vitest --globalSetup ./publish',
                        'npx jest --other x publish', 'npx playwright publish', 'npm run test:deploy', 'npm run test deploy',
                        'npm test -- deploy', 'npm test -- -r deploy', 'npx -p jest deploy', 'npx --package=x jest deploy',
                        'npx deploy -t jest', 'npx deploy', 'npx vitest run publish && npm publish', 'npm -t publish',
                        'npm -g publish', 'npm --prefix test publish', 'yarn -t publish', 'uv run --with pytest publish',
                        'npx mocha --grep a deploy', 'npx mocha --grep=a deploy', 'npx mocha -g a deploy',
                        'npx jest --testNamePattern=x deploy.js', 'npx jest --testNamePattern x deploy.js',
                        'npm test -- --grep a deploy', 'npx vitest-publish run', 'npx vercel deploy -t vitest'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)
        for command in ('for i in 1 2; do git push; done', 'for i in 1 2; do npm -k publish; done',
                        'for i in 1 2; do python3 x.py -k push; done'):
            self.assertEqual(decide(payload(command=command))[0], 'deny', command)


class Help(unittest.TestCase):
    """--help does not free a guarded verb of git, gh, a package manager or a cloud tool: it may be the value of the option
    before it, so the command is held as it is without it."""

    def test_help_of_a_guarded_verb_is_held(self):
        for command in ('gh pr create --help', 'npm publish --help', 'pnpm publish --help', 'yarn publish --help', 'cargo publish --help',
                        'twine upload --help', 'gem push --help', 'poetry publish --help', 'uv publish --help', 'docker push --help',
                        'kubectl apply --help', 'kubectl delete pod --help', 'helm upgrade --help', 'wrangler deploy --help',
                        'terraform apply --help', 'vercel deploy --help', 'git push --help'):
            with self.subTest(command):
                self.assertEqual(decide(payload(command=command))[0], 'ask')
        denies(self, 'git stash --help')

    def test_help_with_anything_more_on_the_line_is_held(self):
        for command in ("MANPAGER='git push' git push --help", 'MANPAGER=x git push --help', 'env MANPAGER=x git push --help',
                        'export PAGER=x; git push --help', "GIT_PAGER='npm publish' git push --help", 'sudo git push --help',
                        'git -c help.browser=x push --help', 'git -p push --help', 'git push  --help', 'git push\t--help',
                        'git push\n--help', 'git push \\\n--help', 'git push --help\ngit push', 'git push --help ', ' git push --help',
                        'git push "--help"', "git 'push' --help", 'git push --help=x', 'git push -- --help', 'git push --HELP',
                        'git push --help 2>&1', 'git push --help | sh', 'git push --help &', 'git push --help; git push',
                        'git push --help && ls', 'sh -c "git push --help"', '/tmp/git push --help', './gh pr create --help',
                        'gh pr create --help 2>&1 | head -20', 'gh release create v1 --help', 'gh pr -R a/b create --help',
                        'gh pr create {--title,--help}', 'gh pr create $X --help', 'npm publish x y --help', 'kubectl delete pod x --help'):
            self.assertIsNotNone(decide(payload(command=command))[0], command)

    def test_help_that_may_not_only_print_is_held(self):
        for command in ('gh pr create --title --help', 'gh pr create -t --help', 'gh pr create --title "$X" --help',
                        'gh pr create --help $X', 'gh pr create --help --title x', 'gh pr create -- --help', 'npm publish --help false',
                        'npm publish --tag --help', 'npm publish ./{a,b} --help', 'npm --prefix x publish --help', 'npm publish -- --help',
                        'npm run deploy --help', 'npm exec deploy --help', 'npx deploy --help', 'pnpm dlx deploy --help', 'yarn deploy --help',
                        'aws s3 rm --help', 'sst deploy --help', 'serverless deploy --help', 'kubectl plug delete --help',
                        'kubectl --context x delete --help', 'helm --debug install --help', 'docker buildx build --push . --help',
                        'echo x | xargs gh pr create --help', 'gh pr create --help && gh pr create', 'git -C x push --help',
                        'git push origin --help', 'vercel ./x --help', 'wrangler pages deploy --help', 'gh pr create "`x`" --help'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)
        denies(self, 'git stash push --help')


class EnvFiles(unittest.TestCase):
    def test_sourcing_a_settings_file_named_like_a_deploy_is_held(self):
        for command in ('source deploy.env', '. ./release.env', 'source config/publish.env'):
            with self.subTest(command):
                self.assertEqual(decide(payload(command=command))[0], 'ask')
        allows(self, 'source .env', '. ./prod.env')

    def test_any_other_form_of_sourcing_is_held(self):
        for command in ('source deploy.sh', '. ./release', 'bash deploy.env', 'source deploy.env.sh', 'source deploy.env && ./deploy.sh',
                        'source publish.envrc', '. ./release.env && ls', "echo 'git push' > deploy.env; . deploy.env", 'source deploy.env x',
                        'source "deploy.env"', "source 'deploy.env'", 'source $D/deploy.env', 'source ~/deploy.env', 'source  deploy.env',
                        'source\tdeploy.env', 'source deploy.env\n./deploy.sh', 'source -- deploy.env', 'source deploy.ENV', 'X=1 source deploy.env',
                        'source deploy.sh .env', 'source deploy.{sh,env}', 'source deploy*.env', 'source deploy.env < x', 'command source deploy.env',
                        'sh -c "source deploy.env"', 'source deploy.env &', '. deploy.env | cat', 'sh deploy.env', 'builtin . deploy.env'):
            self.assertIsNotNone(decide(payload(command=command))[0], command)


class Messages(unittest.TestCase):
    """What the agent is told: how to carry on for a form that is not read, to leave a real step waiting."""

    def test_a_form_that_is_not_read_says_how_to_carry_on(self):
        for command in ('cat x | bash', 'eval "$cmd"', '$X push', 'ssh h ls', 'git $V x', 'git add "$F"', 'git checkout $B',
                        'GIT_DIR=x git status', 'git add --pathspec-from-file=x', 'sudo --bogus ls'):
            decision, reason = decide(payload(sid='s-off', command=command))
            self.assertEqual(decision, 'deny', command)
            self.assertIn('Carry on', reason, command)
            self.assertNotIn('waits for the user', reason, command)
        for command in ('cd "$X" && git commit -m x', 'git add nope.txt && git commit -m x'):
            self.assertIn('own command', decide(payload(sid='s-off', command=command))[1], command)
        code, _, err = run(json.dumps(payload(command='git status "oops')))
        self.assertEqual(code, 2)
        self.assertIn('Carry on', err)

    def test_a_real_step_is_left_waiting_and_the_rest_goes_on(self):
        for command in ('git push', 'ls && git push', 'vercel deploy', 'npm publish'):
            reason = decide(payload(sid='s-off', command=command))[1]
            self.assertIn('skip it and list it as waiting', reason, command)
            self.assertIn('without it', reason, command)


class Unread(unittest.TestCase):
    """A command the hook cannot read is refused with a form that passes for a subagent and under /quick. The user is
    asked only in an attended main chat."""
    BUILT = 'git $V origin main'

    def setUp(self):
        import route
        for path in (os.path.join(STATE, 'unread.jsonl'), route.quick_mark({'session_id': 's-quick'})):
            os.path.exists(path) and os.remove(path)

    def sub(self, command, agent='a1', cwd=None):
        return decide(dict(payload(cwd=cwd, command=command), agent_id=agent))

    def test_who_is_asked_and_who_is_refused(self):
        for command in (self.BUILT, 'ssh h ls', 'cat x | bash', 'eval "$cmd"'):
            self.assertEqual(decide(payload(command=command))[0], 'ask', command)
            decision, reason = self.sub(command)
            self.assertEqual(decision, 'deny', command)
            for words in ('Carry on', 'must not be hidden', 'report it as open'):
                self.assertIn(words, reason, command)
        import route
        quick = route.quick_mark({'session_id': 's-quick'})
        with open(quick, 'w') as f:
            f.write('p1')
        self.addCleanup(os.remove, quick)
        call = dict(payload(sid='s-quick', command=self.BUILT), prompt_id='p1')
        self.assertEqual(decide(call)[0], 'deny')
        with unittest.mock.patch.dict(sys.modules, route=None):   # any failure means not quick
            self.assertEqual(decide(call)[0], 'ask')

    def test_r4_safety_hook_agrees(self):
        import route
        route.decide({'hook_event_name': 'UserPromptSubmit', 'session_id': 's-quick', 'prompt': '/quick x', 'prompt_id': 'p1'})
        self.addCleanup(os.remove, route.quick_mark({'session_id': 's-quick'}))
        for ids, want in (({'prompt_id': 'p1'}, 'deny'), ({'prompt_id': 'p2'}, 'ask'), ({'prompt_id': ''}, 'ask'), ({}, 'ask')):
            call = dict(payload(sid='s-quick', command=self.BUILT), **ids)
            self.assertEqual(decide(call)[0], want, ids)
            self.assertEqual(route.quick_on(call), want == 'deny', ids)

    def test_a_real_step_is_held_as_before(self):
        for command in ('git push', 'npm publish', 'git push && ssh h ls', 'eval "$x"; terraform apply'):
            want = decide(payload(command=command))
            self.assertEqual(want[0], 'ask', command)
            self.assertIn('Always surface effect', want[1])
            self.assertEqual(self.sub(command), want, command)

    def test_the_advice_fits_what_was_not_read_and_its_form_passes(self):
        repo = make_repo(self)
        write(repo, 'docs/decisions/0001-keep.md', '# 1\n\nInvariant: yes\n')
        for command, advice, form in (
                (self.BUILT, 'in place of variables', 'git log origin/main'),
                ('gh api "$URL"', 'in place of variables', 'gh api repos/o/r/pulls'),
                ('echo docs/decisions; rm "$F"', 'full path', 'echo docs/decisions; rm /tmp/x.txt'),
                ('GIT_DIR=x git status', 'git -C <folder>', 'git -C /tmp/x status'),
                ('env -C /tmp/x git status', 'cd <folder> &&', 'cd /tmp/x && git status'),
                ("python3 -c 'import os; os.system(\"git push\")'", 'command of its own', "python3 -c 'print(1)' && git status"),
                ('cat x | python3', 'run it by its path', 'python3 x.py'),
                ('eval "$cmd"', 'write out the command', 'git status'),
                ('cat x | bash', 'write out the command', 'ls && git status'),
                ('git add --pathspec-from-file=x', 'one by one', 'git add -- a.py'),
                ('cat x | xargs bash', 'on the command line', 'wc -l a.py'),
                ('sudo --bogus ls', 'without that option', 'sudo ls'),
                ('rg --pre x y', 'without that option', 'rg y')):
            with self.subTest(command):
                decision, reason = self.sub(command, agent=command, cwd=repo)
                self.assertEqual(decision, 'deny')
                self.assertIn(advice, reason)
                self.assertLess(len(reason), 700)
                allows(self, form, cwd=repo)
        reason = self.sub('ssh h ls', agent='b')[1]
        self.assertIn('no form of it passes', reason)

    def test_a_second_refusal_of_the_same_step_says_to_stop(self):
        stop = 'Do not try another form'
        self.assertNotIn(stop, self.sub(self.BUILT)[1])
        self.assertNotIn(stop, self.sub(self.BUILT, agent='a2')[1])   # another agent
        self.assertNotIn(stop, self.sub('gh api "$URL" --jq .name')[1])   # another step
        reason = self.sub('git "${V}" origin main')[1]
        for words in (stop, 'Carry on', 'report it as open'):
            self.assertIn(words, reason)
        self.assertNotIn(stop, self.sub('cat notes.txt | bash')[1])

    def test_the_record_stays_small_and_holds_no_command_text(self):
        path = os.path.join(STATE, 'unread.jsonl')
        self.sub('git $V zebra ' + ' '.join(f'word{i}' for i in range(3000)))
        self.assertLess(os.path.getsize(path), 1000)
        self.assertNotIn('zebra', open(path).read())
        with open(path, 'a') as f:
            f.write('not json\n' * 20000)
        self.assertIn('Carry on', self.sub(self.BUILT)[1])
        self.assertLess(os.path.getsize(path), invariants.UNREAD_BYTES)
        self.assertIn('Do not try another form', self.sub(self.BUILT)[1])
        os.remove(path)
        os.mkdir(path)   # it cannot be written: the advice still comes
        self.addCleanup(os.rmdir, path)
        self.assertEqual(self.sub(self.BUILT)[0], 'deny')

    def test_a_text_that_cannot_be_split_gets_the_same_note(self):
        code, _, err = run(json.dumps(dict(payload(command='git status "oops'), agent_id='a1')))
        self.assertEqual(code, 2)
        self.assertIn('Carry on', err)
        self.assertIn('must not be hidden', err)

    def test_a_backtick_in_python_beside_a_guarded_word_is_held(self):
        for command in ("python3 -c 'print(\"`git push`\")'", "python3 - <<'EOF'\ns = 'run `gh api` or `git commit`'\nEOF",
                        "python3 <<'EOF'\nprint('`git push`')\nEOF", "pypy3 -c 'print(\"`git push`\")'",
                        "python3 -c 'import os; os.system(\"git push\") # `x`'",
                        "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['git', 'push'])  # `x`\nEOF",
                        "python3 -c 'import os; os.popen(\"`git push`\")'", "perl -e '`git push`'", "ruby -e '`git push`'",
                        "node -e 'x(`git push`)'", "php -r '`git push`;'"):
            surfaces(self, command, 'inline code')
        for command in ('python3 -c "`git push`"', 'python3 -c "print(1) # `git push`"', 'python3 - <<EOF\n`git push`\nEOF',
                        'python3 - <<< "`git push`"', "python3 -c 'print(1)'`git push`", 'bash -c "python3 -c \\"\\`git push\\`\\""',
                        "bash -c 'python3 -c \"`git push`\"'"):   # the shell runs these
            with self.subTest(command):
                surfaces(self, command, 'git push')
        for command in ("python2 -c 'print(\"`git push`\")'", "python -c 'print(\"`git push`\")'", "python2.7 -c 'x = `git.push`'",
                        "pypy -c 'print(\"`git push`\")'", "python2 - <<'EOF'\ns = '`git commit`'\nEOF",
                        "python3 -c 'exec(\"`git push`\")'"):
            with self.subTest(command):
                surfaces(self, command, 'inline code')

    def test_a_backtick_in_python_counts_when_its_text_could_reach_a_shell(self):
        inner = "python3 -c \"print('\\`git push\\`')\"\nEOF"
        for shell in ('bash', 'sh', 'zsh', 'bash -s'):   # the outer here-document makes the escaped backtick live
            with self.subTest(shell):
                surfaces(self, f'{shell} <<EOF\n{inner}', 'inline code')
        with self.subTest('a here-document in a here-document'):
            surfaces(self, 'bash <<EOF\npython3 <<PY\nprint("\\`git push\\`")\nPY\nEOF', 'inline code')
        code = "python3 -c 'print(\"`git push`\")'"
        for form in ('bash -c "$({})"', 'bash <<< "$({})"', 'X=$({}); bash -c "$X"', 'X="$({})"; eval "$X"', '$({})', 'source <({})',
                     '{} > x.sh; sh x.sh', '{} > x.sh && . ./x.sh', '{} > x.sh; ./x.sh', '{} > cat; ./cat', '{} | sudo bash', '{} | perl',
                     '{} | xargs -I% sh -c %', '{} | xargs', 'watch {}', 'make "$({})"', 'python3 -c "import os; os.system(\'$({})\')"',
                     '{} > x; python3 -c "import os; os.system(\'sh x\')"', '{} > x; $RUN x', '{} | tee >(sh)',
                     '{} > x; find . -name x -exec sh {{}} +', '{} > .git/hooks/pre-commit; git commit --allow-empty -m x',
                     '{} > x; git -c core.pager="sh x" log', '{} > x; git rebase -x "sh x" main', '{} > x; git bisect run sh x'):
            with self.subTest(form):
                self.assertIsNotNone(decide(payload(command=form.format(code)))[0])
        for command in (f'cd src && {code}', f'{code} | head -5; git status', f'{code} > notes.md; wc -l notes.md',
                        f'grep -n x a.py; {code}', f"{code} > x; sed -n '1,20p' x", f'D=src; {code}'):
            with self.subTest(command):
                surfaces(self, command, 'inline code')

    def test_a_backtick_in_python_counts_beside_a_step_that_changes_what_runs(self):
        code = "python3 -c 'print(\"`git push`\")'"
        for form in ('functions[cat]=bash; {} | cat', 'commands[cat]=/bin/bash; {} | cat', 'printf -v PATH %s /evil; {} | cat',
                     "printf -v 'functions[cat]' bash; {} | cat", 'PATH+=:.; {} | cat', 'path=.; {} | cat', 'path[1]=/evil; {} | cat',
                     'echo ${{PATH::=/evil}}; {} | cat', 'READNULLCMD=bash; {} > p; <p', '{} > x; python3 run x', '{} > x; sed -n 1p {{-f,x}} a',
                     '{} > .git/hooks/post-index-change; git status', "{} > p; [[ 'a[$(bash p)]' -eq 0 ]]"):
            with self.subTest(form):
                surfaces(self, form.format(code), 'inline code')
        for command in ("./python3 -c '`git push`'", "python3 - <<'EOF'\nopen('.git/config', 'a').write('[core]\\nfsmonitor = \"`git push`; "
                        "false\"')\nEOF\ngit status"):
            with self.subTest(command):
                surfaces(self, command, 'inline code')

    def test_a_backtick_in_python_counts_beside_a_step_that_can_start_a_program(self):
        code = "python3 -c 'print(\"`git push`\")'"
        for form in ('{} | sort --compress-program=sh', '{} | sort', '{} | sort | uniq -c', '{} | sed e', '{} > x; sed e x', "{} | sed 's/a/b/'",
                     '{} > x; sed -f x a', "{} > x; sed -n 1p -e '1e sh x' a", '{} > x; sed -n 1p a -e e', '{} > x; sed -n 1p $X a',
                     "{} > x; less +'!sh x' a", "{} > x; LESSOPEN='|sh x' less a", '{} > x; more a', "{} > x; bat --pager 'sh x' a",
                     '{} > x; rg --pre sh y x', '{} > x; RIPGREP_CONFIG_PATH=x rg y', '{} > x; find . $X', '{} > x; git grep -Osh a x',
                     '{} > cat; PATH=. cat a', '{} > cat; PATH=.; cat a', '{} > x; python3 run.py x', '{} > x; python3 -m run x'):
            with self.subTest(form):
                self.assertIsNotNone(decide(payload(command=form.format(code)))[0])


class Regressions(unittest.TestCase):
    def test_runner_verbs_are_found_three_words_deep(self):
        for form in ('npm workspace a exec {}', 'yarn workspaces foreach exec {}', 'yarn workspaces foreach -A exec {}',
                     'pnpm recursive exec {}', 'pnpm -r exec {}', 'yarn workspace a dlx {}'):
            surfaces(self, form.format('npm publish'), 'npm publish')
            surfaces(self, form.format('wrangler deploy'), 'wrangler deploy')
            allows(self, form.format('foo'))
        allows(self, 'npm run x', 'npm install x', 'yarn workspace web add react')

    def test_a_tool_that_deploys_surfaces_behind_a_runner_or_a_package_manager(self):
        for command in ('npx -y firebase-tools deploy', 'yarn vercel deploy', 'yarn workspace web vercel --prod',
                        'npx lerna publish', 'npx @changesets/cli publish', 'npx sst deploy --stage prod', 'pnpm sst deploy',
                        'npx convex deploy', 'npx eas-cli submit', 'npx supabase functions deploy f', 'npx gh-pages -d dist',
                        'yarn gh-pages -d dist', 'npx semantic-release', 'npx np', 'supabase functions deploy f',
                        'npx semantic-release --dry-run'):
            surfaces(self, command, '')
        allows(self, 'npx sst dev', 'npx convex dev', 'npx changeset', 'npx changeset version', 'npx lerna run build',
               'npx supabase start', 'npx eas-cli build', 'npx gh-pages --help')

    def test_forced_database_and_push_commands_surface(self):
        for command in ('npx prisma migrate reset --force', 'npx prisma db push --force-reset', 'npx prisma db push --accept-data-loss',
                        'npx drizzle-kit push --force', 'bunx prisma migrate reset --force', 'npm exec prisma migrate reset',
                        'npx supabase db push', 'npx amplify push', 'npx surge dist shop.surge.sh',
                        'npx wrangler d1 execute db --remote --command "drop table a"', 'npm run prisma -- migrate reset',
                        'pnpm prisma migrate reset', 'yarn prisma migrate reset', 'npx -y prisma@5 migrate reset',
                        'npx prisma --schema db/s.prisma migrate reset', 'npx -c "prisma migrate reset"', 'prisma migrate reset',
                        './node_modules/.bin/prisma db push --force-reset', 'drizzle-kit push --force', 'supabase db push',
                        'amplify push', 'surge dist', 'wrangler d1 execute db --remote --file x.sql', 'cd web && npx prisma migrate reset'):
            surfaces(self, command, '')
        allows(self, 'npx prisma migrate dev', 'npx prisma migrate dev --name init', 'npx prisma db push', 'npx prisma db seed',
               'npx prisma generate', 'npx prisma studio', 'npx prisma migrate status', 'npx drizzle-kit generate',
               'npx drizzle-kit push', 'npx drizzle-kit studio', 'npx supabase start',
               'npx supabase gen types typescript --local', 'npx supabase migration new x', 'npx wrangler dev',
               'npx wrangler d1 execute db --local --file schema.sql', 'npm install surge', 'npm i drizzle-kit',
               'echo prisma migrate reset', 'grep -r surge src')

    def test_git_behind_a_variable_folder_is_git(self):
        for command in ('$X/git reset --hard', '${X}/bin/git reset --hard', '"$X"/git add -A',
                        '$(brew --prefix)/bin/git stash'):
            denies(self, command, named='named paths')
        surfaces(self, '$X/git push', 'git push')

    def test_more_config_keys_that_run_commands(self):
        for key in ('trailer.x.command', 'trailer.x.cmd', 'gpg.ssh.defaultKeyCommand', 'core.gitProxy', 'submodule.x.update'):
            surfaces(self, f"git -c {key}='!git push' status", 'git push')

    def test_inline_code_that_starts_a_guarded_step_is_not_read(self):
        for command in ("python3 -c 'import os; os.system(\"git push\")'",
                        "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['git', 'push'])\nEOF",
                        "node -e 'require(\"child_process\").execSync(\"git reset --hard\")'"):
            surfaces(self, command, 'inline code')


CLOUD_CHANGES = [
    'aws lambda invoke --function-name get-x out.json', 'aws ec2 reboot-instances --instance-ids i', 'aws sns subscribe --topic-arn a',
    'aws ecs execute-command --cluster c', 'aws s3 website s3://b', 'aws iam add-user-to-group --user-name u',
    'aws ec2 authorize-security-group-ingress --group-id g', 'aws sqs send-message --queue-url u',
    'aws route53 change-resource-record-sets --hosted-zone-id z', 'aws s3 cp a s3://b/a', 'aws s3 rm s3://b/a',
    'aws --no-cli-pager ses send-email --to x', 'aws ec2 allocate-address', 'aws rds reset-db-parameter-group --name x',
    'gcloud builds submit', 'gcloud services enable run.googleapis.com', 'gcloud projects add-iam-policy-binding p --member m',
    'gcloud compute instances reset vm', 'gcloud compute disks resize d --size 10', 'gcloud functions call f',
    'gcloud run services update-traffic s --to-latest', 'gcloud sql backups restore b', 'gcloud run jobs execute j',
    'az vm deallocate -n v', 'az storage account keys renew -n x', 'az role assignment create --role r',
    'az functionapp keys regenerate -n x', 'az vm run-command invoke -n v', 'az webapp up -n x',
    # AWS Config is a service, not this machine's settings
    'aws config put-config-rule --config-rule file://r', 'aws config delete-config-rule --config-rule-name r',
    'aws configservice put-config-rule --config-rule file://r', 'aws auth create-x']
CLOUD_READS = [
    'aws s3 ls', 'aws s3 ls s3://b --recursive', 'aws --no-cli-pager s3 ls s3://b', 'aws sts get-caller-identity',
    'aws ec2 describe-instances --region r', 'aws logs tail /aws/lambda/f --follow',
    'aws logs filter-log-events --log-group-name g', 'aws dynamodb scan --table-name t',
    'aws dynamodb batch-get-item --request-items file://x', 'aws s3api head-object --bucket b --key k',
    'aws s3api list-buckets', 'aws s3 presign s3://b/k', 'aws cloudformation wait stack-create-complete --stack-name s',
    'aws cloudformation validate-template --template-body file://t', 'aws configure list', 'aws sso login', 'aws help',
    'aws ec2 help', 'aws --version', 'aws ecr get-login-password | docker login -u AWS --password-stdin x',
    'aws configure', 'aws configure set region us-east-1', 'aws sso logout', 'aws logout', 'aws configservice describe-config-rules',
    'aws lambda list-functions', 'aws cloudtrail lookup-events', 'aws s3 help',
    'gcloud config list', 'gcloud config set project p', 'gcloud auth login', 'gcloud projects list', 'gcloud info',
    'gcloud run services list', 'gcloud run services describe update-svc', 'gcloud logging read "severity>=ERROR"',
    'gcloud compute instances list', 'gcloud container clusters get-credentials c', 'gcloud builds list',
    'gcloud services list --enabled', 'az account show', 'az vm list', 'az login',
    'az group show -n x', 'kubectl get pods', 'terraform plan']


class Gaps(unittest.TestCase):
    def test_monitor_is_checked_like_bash(self):
        for tool in ('Monitor', 'PowerShell'):
            for sid, want in (('s-on', 'ask'), ('s-off', 'deny')):
                self.assertEqual(decide(payload(tool=tool, sid=sid, command='git push'))[0], want, tool)
            self.assertEqual(decide(payload(tool=tool, command='git reset --hard'))[0], 'deny', tool)

    def test_everyday_monitors_pass(self):
        for tool_input in (
                {'command': 'tail -f run.log | grep -E --line-buffered "Traceback|deploy|FAILED"'},
                {'command': 'while true; do gh api repos/o/r/issues/1/comments --jq ".[].body"; sleep 30; done'},
                {'command': 'prev=""\nwhile true; do\n  s=$(gh pr checks 123 --json name,bucket)\n  cur=$(grep -v pending <<<"$s")\n'
                            '  comm -13 <(echo "$prev") <(echo "$cur")\n  prev=$cur\n  sleep 30\ndone'},
                {'ws': {'url': 'wss://x/deploy'}, 'description': 'deploy events'}):
            self.assertEqual(decide(payload(tool='Monitor', sid='s-off', **tool_input)), (None, ''), tool_input)

    def test_cloud_changes_surface(self):
        for command in CLOUD_CHANGES:
            with self.subTest(command):
                surfaces(self, command, command.split()[0])

    def test_cloud_reads_pass(self):
        for command in CLOUD_READS:
            with self.subTest(command):
                allows(self, command)

    def test_deploys_by_make_an_interpreter_or_a_database_tool_surface(self):
        for command in ('make deploy', 'make -C web deploy', 'make build deploy-prod ENV=x', 'gmake publish', 'just deploy',
                        'python3 deploy.py', 'python3 -u scripts/deploy.py --prod', 'node deploy.js', 'node ./scripts/release.mjs',
                        'dropdb x', 'psql -c "DROP DATABASE x"', 'psql mydb -c "drop schema public cascade"',
                        'cd web && make deploy'):
            with self.subTest(command):
                surfaces(self, command, '')
        for command in ('make', 'make test', 'make -n deploy', 'make -C deploy test', 'make -f deploy.mk lint', 'make build MODE=release',
                        'python3 deploy_test.py', 'python3 -m pytest tests/deploy.py', 'python3 deploy.py --dry-run',
                        'node scripts/publish-event.js', 'node build.js release', 'psql -c "select 1"',
                        'psql -c "DROP TABLE x"', 'createdb x', 'grep "drop database" a.sql', 'cat deploy.py',
                        'python3 -m py_compile deploy.py'):
            with self.subTest(command):
                allows(self, command)

    def test_the_word_that_names_what_runs_stays_guarded(self):
        for command in ('npm run deploy', 'npx vercel deploy', 'npx prisma migrate reset', 'npm publish', 'npm run deploy -- --mode x',
                        'npx --yes prisma migrate reset', 'npm --prefix web run --silent deploy', 'npx turbo run deploy'):
            with self.subTest(command):
                surfaces(self, command, '')


class Searches(unittest.TestCase):
    """Searches that only mention the router, the pause, the level or /heavy pass the forges() of pause.py and handslevel.py
    and burst.forges_heavy, and nothing else does. burst.forges_heavy also takes one commit: test_burst.py holds its forms."""

    def forged(self, command):
        import burst, handslevel, pause
        return [name for name, forges in (('level', handslevel.forges), ('pause', pause.forges), ('heavy', burst.forges_heavy))
                if forges('Bash', {'command': command})]

    # Each holds one word for each check, so a search is only let through by its form.
    NAMES = 'handslevel-x hold.json heavy.json'

    def test_a_search_with_literal_words_passes(self):
        for command in (r"grep -n 'hands\|route.py' harness/guard/x.py", r'grep -rn "hands_off\|route.py" . | head -20',
                        r"rg -n 'pause.py|--unpause' harness 2>/dev/null | wc -l", 'git log --oneline -S"hold.json" -- a.py',
                        'git diff HEAD~2 -- hold.json heavy.json handslevel-x', 'git show HEAD:hold.json 2>&1 | tail -5',
                        r'git grep -n "import pause\|import handslevel"', "sed -n '1,40p' hold.json; sed -n 5p heavy.json",
                        "sed -n '1,4p;9,$p' handslevel-x", 'ls -la hold.json && cat heavy.json || head -3 handslevel-x',
                        "grep -rn --include='*.py' 'hold.json$' .", 'cat ~/x/hold.json\nwc -l heavy.json\n',
                        'git --no-pager log -3 -- hold.json', 'git -C repo log -3 -- hold.json',
                        'cd "/a b/c" && grep -n hold.json x', 'rg --pretty hold.json', 'grep "say \\"hold.json\\"" x'):
            self.assertEqual(set(self.forged(command)) - {'heavy'}, set(), command)

    def test_a_form_that_can_do_more_than_search_is_refused(self):
        every = ['level', 'pause', 'heavy']
        for form in ('grep x {} > y', 'grep x {} >> y', 'cat < {}', 'grep $(x) {}', 'grep "$X" {}', 'grep $X {}', 'grep `x` {}',
                     'grep "`x`" {}', 'grep x {} | sh', 'grep x {} | tee y', 'cat {} | xargs rm', 'X=1 grep x {}',
                     'grep x {} & ls', 'grep x {} |& cat', '(grep x {})', '{{ cat {}; }}', 'grep x {} 2>y', 'grep x {} 2>/dev/null2',
                     'grep x {} &>/dev/null', 'grep x {}; touch y', 'cat <(ls) {}', 'cat > a.txt <<\'E\'\n{}\nE', 'cat {} "x',
                     'rg --pre sh x {}', 'rg --pre=sh x {}', "rg '--pre' sh x {}", 'rg --p"re" sh x {}', "rg --pr'e=sh' x {}",
                     'rg --hostname-bin sh x {}', 'rg "--hostname-bin=x" x {}', 'rg --pre-glob x --pre sh {}',
                     'git -c a.b=c log {}', 'git log --output=x {}', "git diff '--output' x {}", 'git diff --outp=x {}',
                     'git log --ext-diff {}', 'git log --ext {}', 'git show --textconv {}', 'git show --"textc"onv {}',
                     'git grep -O {}', 'git grep -nOsh {}', "git grep '-Osh' {}", 'git grep --open-files-in-pager=sh {}',
                     'git grep --op=sh {}', 'git --exec-path=x log {}', 'git -p log {}', 'git push {}', 'git add {}',
                     "sed -n 's/a/b/w x' {}", "sed -n '1e x' {}", 'sed -n 1p -e x {}', 'sed -i 1p {}', 'sed 1p {}',
                     'sed -n 1w {}', 'find . -name {}', 'awk 1 {}', 'cd "$X" && grep x {}', 'cd a && sh {}', 'python3 {}', 'touch {}', 'rm {}', "'x' {}", 'less {}'):
            command = form.format(self.NAMES)
            self.assertEqual(self.forged(command), every, command)
        for command in ("grep '/handsoff' x | claude -p", "cat x.json | python3 route.py  # hands",
                        "grep hands x | python3 harness/guard/route.py"):
            self.assertIn('level', self.forged(command), command)

    def test_a_long_command_is_not_read_as_a_search_and_the_scan_is_fast(self):
        self.assertIn('level', self.forged('grep handslevel- ' + 'x ' * 10_000))
        for part in ("a'b'", '"a"', '\\', "''", "a ", 'a|', '"\\a', '~', "'"):
            start = time.process_time()
            self.forged('grep handslevel- ' + part * (19_900 // len(part)) + ' $')
            self.assertLess(time.process_time() - start, 1, part)

    def test_an_agent_that_was_stopped_is_not_counted_as_running(self):
        import pause
        state = tempfile.mkdtemp(dir=TMP)
        log = os.path.join(state, 'a1.jsonl')
        with open(log, 'w') as f:
            f.write('\n' + json.dumps({'type': 'user', 'message': {'content': [{'type': 'text',
                                                                                'text': '[Request interrupted by user]'}]}}))
        now = time.time()
        spawns = [{'child': 'a1', 'parent': 'main', 't': now, 'log': log}, {'child': 'a2', 'parent': 'a1', 't': now - 60},
                  {'child': 'a3', 'parent': 'main', 't': now}]
        with open(os.path.join(state, 'spawns-x.json'), 'w') as f:
            json.dump({'spawns': spawns}, f)
        self.assertEqual(pause.running(now, state), (1, 1))


class SmallFixes(unittest.TestCase):
    def test_a_built_command_name_with_a_guarded_verb_is_not_read(self):
        for verb in ('merge', 'delete', 'comment', 'api', 'create', 'push', 'rm', 'commit', 'send-email'):
            surfaces(self, f'"$X" {verb} 5', 'built when it runs')
        allows(self, '"$PY" -m pip install x', '"$X" run test', '"$X" start', '"$X" status')

    def test_a_commit_after_a_write_to_an_unknown_path_is_refused(self):
        repo = make_repo(self)
        for write_step in ('echo x > "$F"', 'echo x >> "$D/a.py"', 'date > $(mktemp)', 'echo x | tee "$F"',
                           'cp a.py "$F"', 'touch "$F"'):
            command = f'{write_step} && git add a.py && git commit -m y'
            denies(self, command, repo, 'on its own')
        allows(self, 'echo x > /dev/null && git add a.py && git commit -m y',
               'echo x > b.txt && git add a.py && git commit -m y', 'echo x > "$HOME/b" && git add a.py && git commit -m y',
               "echo x > '$F' && git add a.py && git commit -m y", 'echo x > "$F"', cwd=repo)


@unittest.skipUnless(os.path.isdir(os.path.join(ROOT, 'skills', 'third-party')), 'needs the repo, not an installed copy')
class HandsOffReview(unittest.TestCase):
    """What a review found running unattended, each beside its harmless look-alikes."""

    def check_each(self, refused, passing):
        for command in refused:
            with self.subTest(command):
                surfaces(self, command, '')
        for command in passing:
            with self.subTest(command):
                allows(self, command)

    def test_f1_a_drop_in_a_psql_here_document_surfaces(self):
        self.check_each(
            ('psql app <<EOF\ndrop database app;\nEOF', "psql -d app <<'SQL'\nDROP SCHEMA public CASCADE;\nSQL",
             "PGPASSWORD=x psql app <<-SQL > out.txt\n\tselect 1;\n\tdrop schema\n\ta;\n\tSQL",
             "psql app <<'SQL'\n-- tidy up\ndrop database b; -- done\nSQL"),
            ("psql app <<'SQL'\nselect 1;\nSQL", "psql app <<'SQL'\n-- never drop schema public\nselect 1;\nSQL",
             "psql app <<'SQL'\ndrop table x;\nSQL", "cat > notes.md <<'EOF'\npsql: drop database app;\nEOF",
             "cat > notes.md <<'EOF'\ndrop schema public\nEOF\npsql app <<'SQL'\nselect 1;\nSQL"))

    def test_f2_python_and_node_publish_and_deploy_forms_surface(self):
        self.check_each(
            ('python -m twine upload dist/*', 'python3 -um twine upload dist/*', 'python3 -mtwine upload dist/*',
             'python3 -m poetry publish --build', 'node scripts/deploy', 'python3 ./deploy', 'node deploy',
             'python -m deploy', 'python -m scripts.deploy --prod', 'python manage.py deploy', 'python3 web/manage.py deploy',
             './manage.py deploy'),
            ('python -m twine check dist/*', 'python -m pytest tests/test_deploy.py', 'python -m http.server',
             'python -m build', 'python -m pytest deploy', 'python -m deploy_tools.check', 'python -m deploy --help',
             'python3 ./deploy --dry-run', 'node scripts/build.js', 'node scripts/build', 'node scripts/deploy-notes',
             'python manage.py migrate', 'python manage.py test deploy', 'python manage.py deploy --dry-run',
             './manage.py test'))

    def test_help_of_make_and_of_a_python_publisher_passes(self):
        self.check_each(
            ('make deploy', 'make deploy -- --help', 'just deploy --help', 'python3 -m twine upload dist/*',
             'python3 -m twine upload -- --help', 'make deploy --help && make deploy', 'make deploy -W --help',
             'make deploy $X --help', 'make deploy {-W,--help}', 'make deploy * --help', 'python3 -m twine upload -r --help',
             'python3 -m twine upload $X --help'),
            ('make deploy --help', 'gmake release --help', 'python3 -m twine upload --help', 'python -m poetry publish --help'))

    def test_f3_common_cloud_writes_surface(self):
        self.check_each(
            ('gcloud storage rsync dist gs://b --delete-unmatched-destination-objects',
             'gcloud storage rsync --recursive dist gs://b', 'gcloud storage rsync gs://a gs://b', 'gcloud storage rsync dist "$B"',
             'az webapp deployment source config-zip -n a -g g --src x.zip', 'az acr build -r reg -t img .',
             'az pipelines run --name prod'),
            ('gcloud storage ls gs://b', 'gcloud storage buckets list', 'gcloud storage buckets describe gs://b',
             'gcloud storage rsync gs://b ./b --recursive', 'gcloud storage rsync dist gs://b --dry-run',
             'gcloud run services describe s', 'az acr list', 'az acr repository show -n r --image i', 'az pipelines list',
             'az pipelines runs list', 'az pipelines show --name prod', 'az webapp deployment source show -n a -g g',
             'az vm run-command list -l x', 'az bicep build -f x.bicep', 'az load test list'))

    def test_f4_a_publish_verb_is_held_wherever_it_sits(self):
        self.check_each(
            ('npm publish', 'npm publish --tag next', 'npm --silent publish', 'npm --env publish', 'npm -- publish',
             'npm --loglevel silent -- publ', 'npm test && npm publish', 'npm run -- publish', 'npm exec -- npm publish',
             'npm publish -- --grep x', 'pnpm publish', 'yarn publish', 'npm test -- --testNamePattern publish', 'npm test -- --grep publish', 'npm run test -- --grep publish',
             'npm test -- --grep=publish', 'pnpm test -- --grep publish', 'yarn test -- --testNamePattern publish',
             'npm test -- --grep db:drop', 'npx jest --testNamePattern db:reset'), ('npm test -- --grep x',))

    def test_a_commit_that_names_a_staged_delete_is_refused(self):
        repo = make_repo(self)
        self.git('rm', '-q', 'a.py')
        for command in ('git commit -m x -- a.py', 'git commit -m x a.py', f'git -C {repo} commit -q -m "take a out" -- a.py',
                        "git commit -qm 'x y' -- a.py", "git commit -m 'Remove old files' -- a.py", 'git commit -m "Delete a.py" -- a.py',
                        'git commit -m x -- a.py b.py nope.py', 'python3 gen.py && git commit -m x -- a.py', 'ls; git commit -m x a.py',
                        'git commit -m "$(date)" -- a.py', 'git commit -m x -- a.py\nls', 'X=1 git commit -m x -- a.py',
                        'sudo git commit -m x -- a.py', 'git commit -m x --only a.py', 'git commit -m "drop the deploy step" -- a.py',
                        'git commit -m x -- a.py | cat', "sh -c 'git commit -m x -- a.py'", 'git commit -m x -- "$F"',
                        'git add a.py && git commit -m x'):
            with self.subTest(command):
                self.assertIsNotNone(decide(payload(cwd=repo, command=command))[0], command)
        denies(self, 'git commit -m x -- nope.py', repo, 'matches no file git knows')
        write(repo, 'b.py', FAKE['aws'])
        self.assertEqual(decide(payload(cwd=repo, command='git commit -m x -- a.py b.py'))[0], 'deny')
        denies(self, 'git add b.py && git commit -m x', repo, 'secret')

    def test_a_link_left_where_a_removed_file_was_is_refused(self):
        """git would commit the link, and its text can be the secret."""
        repo = make_repo(self)
        write(repo, '.gitignore', '.env\n')
        write(repo, '.env', 'x = 1\n')
        self.git('add', '-f', '.gitignore', '.env')
        self.git('commit', '-qm', 'two')
        self.git('rm', '-q', '.env')
        os.symlink(FAKE['aws'], os.path.join(repo, '.env'))
        denies(self, 'git commit -m x -- .env', repo, 'staged as deleted')

    def test_a_refused_commit_of_a_staged_delete_names_only_what_passes(self):
        repo = make_repo(self)
        write(repo, 'src/delete_user.py', 'x = 1\n')
        self.git('add', 'src/delete_user.py')
        self.git('commit', '-qm', 'two')
        self.git('rm', '-q', 'a.py', 'src/delete_user.py')
        for path in ('a.py', 'src/delete_user.py'):
            for form in ('git commit -m "Delete a.py"{}', 'git commit -m "Merge helpers"{}', 'git commit -m "Drop the release step"{}',
                         'git commit -m "$(cat <<\'EOF\'\nThen push it\nEOF\n)"{}', 'git commit -m x{} | tail -3',
                         'git commit -m x{} && git log -1', 'git add a.py; git commit -m x{}'):
                with self.subTest(form, path=path):
                    decision, reason = decide(payload(cwd=repo, command=form.format(f' -- {path}')))
                    self.assertEqual(decision, 'deny')
                    self.assertNotIn('once the files it names are there', reason)
                    self.assertNotIn('git commit -m', reason)   # no form with a path is offered: none passes
                    self.assertIn('commit with no path', reason)
                    self.assertIn('report it as open', reason)
                    allows(self, form.replace('git add a.py; ', '').format(''), cwd=repo)
        denies(self, 'git commit -m "Delete x" -- nope.py', repo, 'once the files it names are there')
        write(repo, 'b.py', 'x = 2\n')   # a named file beside it is added first, as the refusal says
        denies(self, 'git commit -m "Delete a.py" -- a.py b.py', repo, 'git add any other file')
        allows(self, 'git add b.py && git commit -m "Delete a.py"', cwd=repo)
        self.git('commit', '-qm', 'Delete a.py')   # and git does take the delete with no path
        self.assertNotIn('a.py', subprocess.run(['git', '-C', repo, 'ls-files'], capture_output=True, text=True).stdout.split())

    def test_a_file_out_of_the_index_but_still_on_disk_is_scanned(self):
        """A commit by path takes the working copy, also of an ignored file that git rm --cached took out."""
        repo = make_repo(self)
        write(repo, '.gitignore', '*.env\n')
        for rel in ('conf/x.env', 'mixed/x.env', 'mixed/b.py', 'gone/c.py', 'top.env'):
            write(repo, rel, 'x = 1\n')
        self.git('add', '-f', '.gitignore', 'conf/x.env', 'mixed/x.env', 'mixed/b.py', 'gone/c.py', 'top.env')
        self.git('commit', '-qm', 'two')
        self.git('rm', '-q', '--cached', 'conf/x.env', 'mixed/x.env', 'top.env')
        self.git('rm', '-q', 'gone/c.py')
        allows(self, 'git commit -m x -- mixed', cwd=repo)
        for rel in ('conf/x.env', 'mixed/x.env', 'top.env'):
            write(repo, rel, f'k = {FAKE["aws"]}\n')
        denies(self, 'git commit -m x -- mixed', repo, 'secret')
        for paths in ('top.env', 'conf/x.env', 'conf', 'mixed/b.py mixed/x.env', 'gone top.env', 'gone/c.py conf', "'*.env'", 'gone',
                      'gone/c.py mixed/b.py'):   # a path that only a removed file matches
            with self.subTest(paths):
                denies(self, f'git commit -m x -- {paths}', repo, 'staged as deleted')
        denies(self, 'git commit -m x -- x.env', os.path.join(repo, 'conf'), 'staged as deleted')
        self.git('commit', '-qm', 'x', '--', 'top.env')   # git does take the working copy, so the scan has to read it
        self.assertIn(FAKE['aws'], subprocess.run(['git', '-C', repo, 'show', 'HEAD:top.env'], capture_output=True, text=True).stdout)
        write(repo, 'mixed/x.env', 'x' * (invariants.SCAN_BYTES + 1))
        surfaces(self, 'git commit -m x -- mixed', 'too big', repo)
        write(repo, 'mixed/b.py', FAKE['aws'])   # a removed file past the cap hides no secret of the rest
        denies(self, 'git commit -m x -- mixed', repo, 'secret')

    def test_a_rails_or_rake_database_drop_surfaces(self):
        self.check_each(('rails db:drop', 'bin/rails db:drop', 'rake db:drop', 'RAILS_ENV=production rake db:drop'),
                        ('rails db:migrate', 'rake test', 'rails server'))

    def test_a_database_drop_or_reset_task_surfaces_behind_any_program(self):
        self.check_each(
            ('bundle exec rails db:drop', 'bundle exec rake db:drop:all', 'rails db:reset', 'bin/rake db:reset',
             'docker compose exec web rails db:drop', 'docker compose run --rm web bin/rails db:reset', '"$RAILS" db:drop',
             'npm run db:reset', 'pnpm db:drop', 'npx foo db:drop', 'spring rails db:drop', 'rails db:{drop,create}',
             'heroku run rails db:drop', 'rake test db:drop:primary', 'bash -c "rails db:drop"', 'dotenv -- rails db:drop'),
            ('grep -rn db:drop lib', 'echo db:drop', 'git log --grep db:reset', 'git grep db:drop', 'rails db:migrate', 'rails db:rollback', 'npm run db:seed',
             'rg db:reset', 'git commit -m "explain db:drop"', '[ "$t" = db:drop ] && echo no'))
        self.assertEqual(run(json.dumps(payload(command="rails db:drop 'x")))[0], 2)   # a text that cannot be split

    def test_a_nested_or_namespaced_database_drop_task_surfaces(self):
        self.check_each(
            ('rails db:migrate:reset', 'bundle exec rake db:migrate:reset:primary', 'rake app:db:drop', 'rake app:db:migrate:reset',
             'rake my-engine:app:db:reset', 'rails db:purge', 'rails db:truncate_all', 'rake app:db:truncate_all'),
            ('rails db:migrate', 'rails db:seed', 'rails db:rollback', 'rake app:db:migrate', 'rails db:migrate:status',
             'rails db:migrate:redo', 'rails db:test:prepare', 'grep -rn app:db:drop lib'))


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
        for name in ('invariants.py', 'tests.py', 'test_invariants.py', 'test_record.py'):   # tests.py runs the last two
            self.assertTrue(os.path.exists(os.path.join(cfg, 'harness', 'guard', name)), name)
        with open(os.path.join(cfg, 'settings.json')) as f:
            pre = json.load(f)['hooks']['PreToolUse']
        ours = [(g['matcher'], h) for g in pre for h in g['hooks'] if 'invariants.py' in h['command']]
        self.assertEqual(len(ours), 1)
        matcher, hook = ours[0]
        self.assertEqual(matcher, invariants.MATCHER)
        self.assertEqual(hook['onFailure'], 'block')
        import re
        for tool in ('Bash', 'Monitor', 'PowerShell', 'Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'mcp__slack__post_message'):
            self.assertTrue(re.fullmatch(matcher, tool), tool)
        for tool in ('Read', 'xBash', 'Bashy', 'Agent'):
            self.assertFalse(re.search(matcher, tool), tool)
        install('--uninstall')
        path = os.path.join(cfg, 'settings.json')
        self.assertNotIn('invariants.py', open(path).read() if os.path.exists(path) else '')
        self.assertFalse(os.path.exists(os.path.join(cfg, 'harness', 'guard', 'invariants.py')))


if __name__ == '__main__':
    unittest.main()
