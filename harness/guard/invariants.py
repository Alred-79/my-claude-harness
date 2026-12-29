#!/usr/bin/env python3
"""PreToolUse hook for the invariants, main chat and subagents alike. It catches an agent's own mistakes, not an attacker.

Refused at every level: sweeping git (reset --hard, checkout ., stash, clean, add -A, commit -a and the like), git
worktree add, and a git commit whose staged diff, named paths or message hold a known secret pattern.
Always surface steps (push, publish, deploy, billable cloud creates, outward gh and MCP calls, a change to an ADR marked
`Invariant: yes`): the user is asked under hands on. Under hands off or CLAUDE_UNATTENDED=1 they are refused, and the
message says to list the step as waiting. Dry runs pass, though an npx or npm script one with a word below may not.

The rule for a command:
1. A part that holds no guarded word passes, however complex the command is.
2. Simple commands, alone or joined by && || ; | or a line end, are judged one by one, each in the folder a literal cd
   has reached. Quoted text and here document text do not count, but a $(...) or backtick that would run is read, and so
   is the command that bash -c, eval, a launcher (sudo, env, xargs, tmux), find -exec or a package runner (npx) starts.
3. A guarded step inside anything else (a loop, if, case, [[ ]], group, subshell, function, array or background form) is
   refused, and the agent is told to run it as its own command. Any git add, commit, checkout and the like counts there,
   even one that would pass alone.

Variables are not followed. A $VAR in the command name passes unless another word is a guarded one (push, merge, delete,
comment and the like). One in a git, gh,
package or cloud verb, or among the words of a git verb that can sweep, is not read. Neither is text piped into a shell,
eval of a variable, ssh, su, parallel, a git relocation (GIT_DIR) or an unknown launcher option. A form that is not read
is asked about in an attended main chat. For a subagent, under /quick and under hands off it is refused. The message gives a
form that passes, or says to report the step as open when much the same command comes back. A commit is refused when the
hook cannot tell its folder or read its files, when an earlier step of the command wrote one of them, or when the command
writes to a path that still holds a $.

Known limits. A command built only from variables passes. Text given to a shell through bash -c, env -S, watch, trap or a
here-string is read less strictly than eval: a variable that starts it is not refused. A command name built from braces or
a glob inside a compound command is not read. A HOME or PWD set again in the same command is read as the real one. Script
files are not read: a package runner command is guarded when any word holds deploy, publish or release or when its words
hold a whole FORCED entry, save the value of a DATA_OPTIONS option and a test file (deploy.test.ts). A make target is
judged by the same three words, a shell script by its name and a Python or Node script, module or manage.py command only when
it is named exactly deploy, publish or release. So a deploy inside a script with another name passes, and npx eslint src/deploy.ts is refused.
PowerShell is read with Unix shell rules.
MCP tools are judged by name: a server's tool that starts with a read verb and still changes something passes. So do
shell, git and gh aliases and git config set elsewhere, a deploy tool not listed here, SQL from a file or a pipe, gcloud
and az verbs not listed, a command run in a container (docker compose exec), curl and wget, git apply or
an unpacked archive over an ADR, a commit message file (-F), a file a build writes before a commit in the same command, and a write to a path it cannot tell when nothing in the command looks like an ADR.

Any error while reading a call exits 2 (unless the text holds no guarded word), and the hook is registered with onFailure
block.
"""
import fnmatch, glob, json, os, re, shlex, subprocess, sys, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
MATCHER = '^(Bash|Monitor|PowerShell|Edit|Write|MultiEdit|NotebookEdit|mcp__.*)$'
COMMANDS = ('Bash', 'Monitor', 'PowerShell')   # tools whose command field a shell runs
EDITS = ('Edit', 'Write', 'MultiEdit', 'NotebookEdit')
GIT_TIMEOUT = 5
MAX_DEPTH = 8
SCAN_FILES, SCAN_BYTES = 2000, 20_000_000

INTERPRETERS = re.compile(r'(?:python[\d.]*|pypy[\d.]*|node|nodejs|perl|ruby|php|lua|osascript|tclsh|pwsh)$', re.I)
PIPE_INTO = re.compile(r'(?:^|[^|])\|&?\(*$|>\(+$')   # an operator that feeds the next command
RUNNERS = {'npx', 'bunx', 'pnpx'}
RUNNER_VERBS = {'dlx', 'exec', 'x'}
RUNNER_VALUED = {'-p', '--package', '-w', '--workspace', '--prefix', '--cache', '--registry', '--userconfig', '-C', '--dir',
                 '--filter', '-F'}
RUNNER_BIN = {'firebase-tools': 'firebase', 'netlify-cli': 'netlify', 'aws-cdk': 'cdk', '@railway/cli': 'railway',
              '@changesets/cli': 'changeset', 'eas-cli': 'eas'}
FIND_WRITES = {'-fprint', '-fprint0', '-fprintf', '-fls'}
STRING_RUNNERS = {'su', 'runuser', 'ssh', 'parallel'}
SESSIONS = {'tmux', 'screen', 'script', 'flock'}   # they run a command given somewhere in their words
# eval "$(brew shellenv)" and its like only set up the shell.
SHELL_SETUP = re.compile(r'(?:\S*/)?(?:ssh-agent|brew|fnm|nodenv|rbenv|pyenv|direnv|mise|asdf|starship|zoxide|opam)\b[^|;&<>`$\n]*')

SECRETS = [('AWS access key', re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b')),
           ('GitHub token', re.compile(r'\bgh[pousr]_[A-Za-z0-9]{36,}')),
           ('GitHub token', re.compile(r'\bgithub_pat_[A-Za-z0-9_]{22,}')),
           ('Anthropic key', re.compile(r'\bsk-ant-[A-Za-z0-9_-]{20,}')),
           ('API key', re.compile(r'\bsk-[A-Za-z0-9_-]{32,}')),
           ('Slack token', re.compile(r'\bxox[abposr]-[A-Za-z0-9-]{10,}')),
           ('private key', re.compile(r'-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----')),
           ('Google API key', re.compile(r'\bAIza[0-9A-Za-z_-]{35}'))]

SWEEP_REASON = (' sweeps up or discards work that other agents in this copy may own, so it is refused at every level. '
                'Stage named paths only (git add -- <paths>, git commit -m <msg> -- <paths>). '
                'The user can run it themselves if they want it.')
WAITS = (' This waits for the user: skip it and list it as waiting, without asking. The user can run it themselves. Run any '
         'other steps of the command without it.')
CARRY_ON = (' Carry on: run these as separate commands, with names, paths and verbs written out in place of variables, '
            'eval, xargs or text piped into a shell.')
# What a subagent or a /quick chat is told instead: by the opaque() text, a form that passes. The first match counts.
ADVICE = [(re.compile(pattern), advice) for pattern, advice in (
    (r'^(?:ssh|su|runuser) running', 'no form of it passes, so report this step as open and go on with the rest'),
    (r'inline code', 'run the git, gh, package or cloud step as a command of its own, and keep the code for the rest'),
    (r'^text fed into (?:(?:ba|z|da|k|fi)?sh|source|\.),|command string|^eval', 'write out the command itself, as a '
     'command of its own'),
    (r'^text fed into', 'save the code to a file and run it by its path'),
    (r'pathspec', 'name the files one by one, with no wildcard'),
    (r'holding a variable that may|checked for an ADR|^a delete of', 'write the full path out, with no variable, brace or '
     '$(...), and name the files in place of a large folder'),
    (r'relocat|another folder|--config-env|autocorrect', 'leave out that setting or option, and use `git -C <folder>` or '
     '`cd <folder> && <command>`'),
    (r'too big to scan', 'commit fewer files at a time'),
    (r'^(?:xargs|find) ', 'name the files on the command line'),
    (r'launcher option|^rg --pre|^less -o|^git grep -O|an option the hook', 'write it without that option'),
    (r'', 'write names, paths and verbs out in place of variables, braces and $(...)'))]
NOT_HIDDEN = ' A push, publish, deploy, delete or send must not be hidden in a script or another form: report it as open.'
STOP_TRYING = (' This step was refused before. Do not try another form of it: report it as open. Carry on with the rest of '
               'your work.')
UNREAD_BYTES = 60_000   # past this the record of refused unreadable commands is cut to its newer half
IN_COMPOUND = ('a loop, if, case, [[ ]], group, subshell or background form, where the hook does not judge such a step. Run '
               'that step as its own command, with names and paths written out, and the rest without it.')

SWEEP_PATHS = {'.', './', ':', ':/', ':/.', '*', ':/*', ':(top)', '..', '../'}
GIT_VALUED = {'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--super-prefix', '--config-env', '--attr-source'}
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh', 'fish'}
# Launchers that run the command after them, with the options of theirs that take a value.
WRAPPERS = {'sudo': 'ughpCDrtUT', 'doas': 'uC', 'env': 'uCS', 'nice': 'n', 'nohup': '', 'time': 'fo', 'command': '',
            'builtin': '', 'exec': 'a', 'stdbuf': 'ioe', 'timeout': 'sk', 'caffeinate': 'wt', 'xargs': 'IinPLdEsa',
            'unbuffer': '', 'noglob': '', 'then': '', 'do': '', 'else': '', 'elif': '', 'if': '', 'while': '',
            'until': '', '!': '', '{': '', 'watch': 'nd', 'coproc': '',
            'parallel': 'jS', 'nocorrect': '', 'repeat': '', '-': '', 'doas': 'uC'}
# Their short options that take no value. Any other letter fails closed.
WRAPPER_FLAGS = {'sudo': 'AbEeHiKklnPSsVv', 'doas': 'nsL', 'env': 'i0v', 'time': 'plhavq', 'command': 'pvV',
                 'exec': 'cl', 'timeout': 'vfp', 'caffeinate': 'dimsu', 'xargs': '0oprtx', 'watch': 'begtxcpwr',
                 'unbuffer': 'p', 'parallel': 'kv'}
CHDIR = {'sudo': ('D', {'--chdir'}), 'env': ('C', {'--chdir'}), 'doas': ('C', set())}
# Their long options: (the ones that take a value, the ones that do not). Any other long option fails closed.
WRAPPERS_LONG = {
    'sudo': ({'--user', '--group', '--host', '--prompt', '--chdir', '--role', '--type', '--other-user', '--close-from',
              '--command-timeout', '--chroot'},
             {'--askpass', '--background', '--bell', '--edit', '--help', '--login', '--non-interactive',
              '--preserve-env', '--preserve-groups', '--remove-timestamp', '--reset-timestamp', '--shell', '--stdin',
              '--validate', '--version', '--list'}),
    'env': ({'--unset', '--chdir', '--split-string'},
            {'--ignore-environment', '--null', '--debug', '--help', '--version', '--default-signal', '--ignore-signal',
             '--block-signal', '--list-signal-handling'}),
    'nice': ({'--adjustment'}, {'--help', '--version'}),
    'nohup': (set(), {'--help', '--version'}),
    'time': ({'--format', '--output'}, {'--append', '--verbose', '--portability', '--quiet', '--help', '--version'}),
    'stdbuf': ({'--input', '--output', '--error'}, {'--help', '--version'}),
    'timeout': ({'--signal', '--kill-after'}, {'--preserve-status', '--foreground', '--verbose', '--help', '--version'}),
    'xargs': ({'--arg-file', '--delimiter', '--max-args', '--max-procs', '--max-chars', '--process-slot-var'},
              {'--null', '--no-run-if-empty', '--interactive', '--verbose', '--exit', '--open-tty', '--show-limits',
               '--eof', '--replace', '--max-lines', '--help', '--version'}),
    'watch': ({'--interval', '--equexit', '--shotsdir'},
              {'--differences', '--beep', '--errexit', '--chgexit', '--no-title', '--color', '--no-color', '--precise',
               '--exec', '--no-linewrap', '--help', '--version'}),
    'parallel': ({'--jobs', '--sshlogin', '--arg-file', '--delimiter', '--colsep', '--joblog', '--results', '--tmpdir',
                  '--workdir', '--timeout', '--retries', '--halt', '--delay', '--tagstring', '--env', '--basefile',
                  '--memfree', '--load', '--max-args', '--max-replace-args', '--nice', '--block'},
                 {'--keep-order', '--dry-run', '--verbose', '--tag', '--pipe', '--null', '--line-buffer', '--group',
                  '--ungroup', '--bar', '--progress', '--eta', '--no-notice', '--will-cite', '--help', '--version',
                  '--xargs', '--quote', '--shuf', '--lb'})}
GIT_ENV = {'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_COMMON_DIR'}
TREE_DIRS = 20000   # how many folders a folder delete is searched for an invariant ADR; past it, it surfaces
VENDORED = {'.git', 'node_modules', '.venv', 'venv', '.next', '__pycache__'}   # tool output: no project ADR lives there
MUTATING = {'deploy', 'publish', 'up', 'apply', 'destroy', 'create', 'delete', 'remove', 'rm', 'launch', 'put', 'upload',
            'scale', 'promote', 'rollback', 'redeploy', 'release', 'set', 'unset', 'add', 'attach', 'detach', 'replace',
            'patch', 'import', 'sync', 'cp', 'mv', 'start', 'stop', 'restart', 'install', 'upgrade', 'uninstall',
            'rollout', 'expose', 'edit', 'annotate', 'label', 'taint', 'drain', 'cordon', 'allocate', 'terminate',
            'purge', 'push', 'update', 'bootstrap', 'mb', 'rb'}
CLOUD = {'vercel', 'netlify', 'fly', 'flyctl', 'firebase', 'wrangler', 'railway', 'heroku', 'terraform', 'tofu', 'pulumi',
         'cdk', 'kubectl', 'helm', 'aws', 'gcloud', 'az', 'doctl', 'sam', 'serverless', 'sls', 'eb'}
CLOUD_LOCAL = {'config', 'configure', 'auth', 'login', 'logout', 'help', 'version', 'components', 'completion',
               'extension', 'plugins', 'plugin', 'emulators', 'dev'}
AWS_LOCAL = {'configure', 'login', 'logout', 'help', 'sso'}   # aws config is the AWS Config service
# An aws verb that only reads, or only sets up this machine. Any other surfaces.
AWS_READ = re.compile(r'(?:batch-)?(?:get|describe|list|check)-|(?:head|lookup|search|query|scan|filter|tail|wait|validate|'
                      r'estimate|simulate|preview|select|decode|download)(?:-|$)|(?:ls|presign|help|login|start-query|'
                      r'stop-query|assume-role|update-kubeconfig)$')
# Changing verbs of gcloud and az that MUTATING lacks, matched whole or before a hyphen (add-iam-policy-binding).
CLOUD_MORE = {'submit', 'enable', 'disable', 'reset', 'resize', 'suspend', 'resume', 'restore', 'assign', 'deallocate',
              'regenerate', 'renew', 'rotate', 'invoke', 'execute', 'call', 'failover', 'move', 'clone', 'cancel', 'grant',
              'revoke', 'swap', 'config-zip'}
AZ_RUNS = {('acr', 'build'), ('acr', 'run'), ('pipelines', 'run')}   # verbs that change something only in these groups
CLOUD_READ = re.compile(r'(?:list|describe|show|get|read|tail)(?:-|$)')
VERCEL_LOCAL = {'dev', 'ls', 'list', 'logs', 'inspect', 'whoami', 'login', 'logout', 'link', 'pull', 'env', 'help',
                'build', 'init', 'switch', 'teams', 'projects', 'project', 'domains', 'dns', 'certs', 'secrets', 'git',
                'integration', 'bisect', 'telemetry'}
# Of these, the ones with sub-verbs are local only for reading verbs (vercel domains buy is a purchase).
VERCEL_GROUPS = {'env', 'teams', 'projects', 'project', 'domains', 'dns', 'certs', 'secrets', 'git', 'integration'}
VERCEL_READ = {'ls', 'list', 'inspect', 'pull', 'help', 'switch'}
PUBLISH = {'npm': {'publish', 'unpublish'}, 'pnpm': {'publish'}, 'bun': {'publish'}, 'twine': {'upload'},
           'cargo': {'publish', 'yank'}, 'gem': {'push', 'yank'}, 'poetry': {'publish'}, 'uv': {'publish'},
           'flit': {'publish'}, 'hatch': {'publish'}}
DEPLOYERS = {'lerna': {'publish'}, 'changeset': {'publish'}, 'sst': {'deploy', 'remove'}, 'convex': {'deploy'},
             'eas': {'submit', 'update'}, 'supabase': {'deploy'}}   # supabase functions deploy
PUBLISH.update(DEPLOYERS)
BARE_PUBLISHERS = {'gh-pages', 'semantic-release', 'np'}   # they publish with no verb
# A word that says something ships. Only the word is matched: no script or file is read.
SHIPS = re.compile(r'deploy|publish|release', re.I)
SHIP_FILE = re.compile(r'(?:.*/)?(?:deploy|publish|release)(?:\.\w+)?$', re.I | re.S)   # a script with exactly that name
TEST_FILE = re.compile(r'\.(?:test|spec)\.\w+(?::\d+)*$', re.I)   # deploy.test.ts, deploy.spec.ts:12
DATA_OPTIONS = {'--name', '--mode', '--env', '--grep', '--testNamePattern'}   # the word after one names no script or tool
# Test runners: the options whose value picks tests by name, and flags of theirs that take no value.
TESTERS = {'vitest': {'-t', '--testNamePattern'}, 'mocha': {'-g', '--grep'}, 'playwright': {'-g', '--grep'}, 'pytest': {'-k'},
           'jest': {'-t', '--testNamePattern', '--testPathPattern', '--testPathPatterns'}}
TESTER_FLAGS = {'--', '--run', '--coverage', '--verbose', '--silent', '--ci', '--runInBand', '--headed', '-q', '-v', '-x', '-s'}
RUN_BY_NAME = re.compile(r'\S+\.(?:[cm]?[jt]sx?|py|sh|rb)', re.I)   # deploy.js: a test runner runs a file it is given
MAKES = {'make', 'gmake', 'just', 'rake'}
# Tools and first verbs a dry run lets through (rehearsal()), and tools that have no --dry-run or are held with one.
REHEARSE = {'kubectl': {'apply', 'create', 'delete', 'replace', 'patch', 'annotate', 'label', 'taint', 'set', 'scale',
                        'autoscale', 'expose', 'run', 'drain', 'cordon', 'uncordon'},
            'helm': {'install', 'upgrade', 'uninstall', 'rollback'}, 'wrangler': {'deploy'}, 'semantic-release': None}
NO_DRY = {'lerna', 'changeset', 'sst', 'np', 'gh-pages'}
FALSE = {'false', '0', 'no', 'none'}
DROPS = re.compile(r'\bdrop\s+(?:database|schema)\b', re.I)
# Forced database and push commands: the tool and the words that together are guarded, wherever they sit.
FORCED = [('prisma', 'migrate', 'deploy'), ('prisma', 'migrate', 'reset'), ('prisma', '--force-reset'),
          ('prisma', '--accept-data-loss'), ('drizzle-kit', 'push', '--force'), ('supabase', 'db', 'push'),
          ('amplify', 'push'), ('surge',), ('wrangler', 'd1', 'execute', '--remote')]
# Held as a word after any program: rails, rake, bundle exec, docker compose. A task may have a namespace (app:db:drop).
DB_TASK = re.compile(r'(?:\A(?:[\w-]+:)*)?db:(?:migrate:)?(?:drop|reset|purge|truncate_all)\S*')
INSTALL_VERBS = {'install', 'i', 'add', 'ci', 'remove', 'uninstall'}   # these only name packages
# Outward verbs, aliases included (gh 2.73 `<group> <verb> --help` ALIASES: pr/issue/release/repo/gist new, secret and
# variable remove; group aliases cs and rs).
GH = {'pr': {'create', 'new', 'merge', 'comment', 'review', 'close', 'edit', 'ready', 'reopen', 'lock', 'unlock',
             'update-branch'},
      'issue': {'create', 'new', 'comment', 'close', 'edit', 'delete', 'reopen', 'transfer', 'lock', 'unlock', 'pin',
                'unpin', 'develop'},
      'release': {'create', 'new', 'upload', 'delete', 'edit', 'delete-asset'},
      'repo': {'create', 'new', 'delete', 'edit', 'rename', 'archive', 'unarchive', 'fork', 'sync', 'deploy-key',
               'autolink'},
      'gist': {'create', 'new', 'delete', 'edit', 'rename'}, 'workflow': {'run', 'enable', 'disable'},
      'run': {'rerun', 'cancel', 'delete'}, 'ssh-key': {'add', 'delete'}, 'gpg-key': {'add', 'delete'},
      'secret': {'set', 'delete', 'remove'}, 'variable': {'set', 'delete', 'remove'}, 'label': {'create', 'edit', 'delete', 'clone'},
      'cache': {'delete'}, 'codespace': {'create', 'delete', 'edit', 'stop', 'rebuild'},
      'discussion': {'create', 'comment', 'close', 'delete', 'edit'}, 'ruleset': {'create', 'delete', 'edit'},
      'project': {'create', 'delete', 'edit', 'close', 'copy', 'link', 'item-add', 'item-create', 'item-edit',
                  'item-delete', 'item-archive', 'field-create', 'field-delete', 'unlink', 'mark-template'}}
GH_THIRD = {('codespace', 'ports'): {'visibility'}}   # gh codespace ports visibility 80:public makes a port public
# Tools whose --help as the last word only prints, and the first words it is known for.
HELPS = {**{tool: PUBLISH[tool] for tool in ('npm', 'pnpm', 'twine', 'cargo', 'gem', 'poetry', 'uv')}, 'yarn': {'publish'},
         'docker': {'push'}, 'gh': set(GH), 'kubectl': REHEARSE['kubectl'] | {'edit', 'rollout'},
         'helm': REHEARSE['helm'] | {'push'}, 'wrangler': {'deploy', 'publish', 'delete'}, 'terraform': {'apply', 'destroy'},
         'vercel': {'deploy', 'redeploy', 'promote', 'rollback', 'remove', 'rm'}}
# Verbs that can sweep: a word of theirs the hook cannot tell is not read. A commit is read on its own terms.
GIT_SWEEPERS = {'add', 'checkout', 'restore', 'reset', 'switch', 'stash', 'clean', 'rm', 'worktree', 'checkout-index',
                'read-tree'}
GIT_OUTWARD = {'push', 'send-email', 'send-pack', 'http-push', 'imap-send'}
MCP_OUTWARD = {'send', 'post', 'publish', 'deploy', 'delete', 'remove', 'trash', 'share', 'unshare', 'comment', 'reply',
               'forward', 'merge', 'upload', 'invite', 'tweet', 'transfer', 'push', 'redeploy', 'rollback', 'promote',
               'destroy', 'purge', 'revoke', 'submit'}
# Servers that drive a local or throwaway browser: nothing they do is judged.
MCP_BROWSERS = ('playwright', 'puppeteer', 'claude_preview', 'claude_browser', 'chrome_devtools')
# Servers that act on this machine or on the user's private pages: only an MCP_OUTWARD word surfaces.
MCP_PRIVATE = ('claude_docs', 'claude_in_chrome', 'computer_use', 'context7', 'codegraph', 'websearch', 'ccd_', 'claude_vscode',
               'visualize', 'easel', 'mcp_registry', 'scheduled_tasks', 'filesystem', 'memory', 'thinking')
# On any other server a tool surfaces unless its name says it reads.
MCP_READ = {'get', 'list', 'search', 'read', 'query', 'view', 'describe', 'check', 'count', 'find', 'fetch', 'download',
            'suggest', 'aggregate', 'filter', 'lookup', 'wait', 'guide', 'help', 'explain', 'explore', 'inspect',
            'ask', 'screenshot', 'whoami', 'authenticate', 'authentication'}
MCP_CHANGES = MCP_OUTWARD | MUTATING | {'write', 'mark', 'move', 'rename', 'save', 'insert', 'upsert', 'execute', 'enable',
                                        'disable', 'cancel', 'archive', 'approve', 'respond', 'buy', 'purchase'}
MCP_LOOKUPS = {'resolve-library-id'}   # docs lookups whose first word is no read verb
MCP_MAIL = ('mail', 'outlook')   # a draft on one of these servers, or with email in its name, is a mail draft
# After a read verb these are never a noun (get_and_delete). Others may be (get_comment), so they count only after a joiner.
MCP_VERBS = {'send', 'publish', 'delete', 'remove', 'unshare', 'redeploy', 'destroy', 'purge', 'revoke', 'submit'}
MCP_JOINERS = {'and', 'or', 'then'}
ARTIFACT_OUTWARD = {'delete', 'remove', 'trash', 'share', 'unshare', 'send', 'post', 'comment'}
WRITERS_ALL = {'tee', 'rm', 'unlink', 'truncate', 'mv', 'shred'}
WRITERS_LAST = {'cp', 'ln', 'install', 'rsync'}
# Programs that only read the files they name. Any other program, or git verb, naming an invariant ADR surfaces.
READ_ONLY = {'cat', 'head', 'tail', 'grep', 'egrep', 'fgrep', 'rg', 'wc', 'ls', 'stat', 'file', 'diff', 'cmp', 'md5',
             'md5sum', 'shasum', 'sha1sum', 'sha256sum', 'cksum', 'realpath', 'readlink', 'basename', 'dirname', 'test',
             '[', 'du', 'nl', 'od', 'hexdump', 'strings', 'echo', 'printf', 'jq', 'cut', 'comm', 'paste', 'join', 'tac',
             'rev', 'bat', 'less', 'more', 'cd', 'pushd', 'find'}
GIT_READ_ONLY = {'status', 'log', 'diff', 'show', 'blame', 'annotate', 'grep', 'ls-files', 'ls-tree', 'cat-file',
                 'rev-parse', 'add', 'commit', 'check-ignore', 'check-attr', 'shortlog', 'describe', 'rev-list',
                 'whatchanged', 'diff-tree', 'diff-index', 'diff-files', 'range-diff'}
ADR_WORD = re.compile(r'[^\s\'"=,:;()<>|&`]*decisions[^\s\'"=,:;()<>|&`]*', re.I)


def names_adr(words, ctx, base=None):
    """Surfaces a word that names an invariant ADR: the whole word, the text after its first = or a two character
    short option, and any piece holding "decisions" (after an =, a comma, inside code). A glob is matched. base: the
    folder git runs in, when it is known."""
    for w in words:
        if short(w) and 'decisions' in w.lower():   # a cluster can glue the path to any letter of it
            real(ctx, f'the short option cluster {w[:60]}, which may name an invariant ADR')
            continue
        found = ADR_WORD.findall(w)
        whole = [*([w] if not w.startswith('-') else []), *([w.split('=', 1)[1]] if '=' in w else []),
                 *(w[k:] for k in range(2, min(len(w), 256)) if short(w))]
        for p in dict.fromkeys([*whole, *found, *(f[2:] for f in found if short(f))]):
            if p and (p in found or not (('$' in p or (ctx.lost and not base)) and not ADR_WORD.search(p))):
                adr_target(p, ctx, base=base)


INVARIANT = re.compile(r'^[\s*_>#-]*invariant[\s*_]*:[\s*_]*yes\b', re.I | re.M)


class Unreadable(Exception):
    """The call could match and cannot be read: fail closed."""


class TooBig(Exception):
    """What a commit would hold is past the scan caps: it surfaces, never passes unscanned."""


class Ctx:
    def __init__(self, cwd, text=''):
        self.cwd, self.text = cwd, text
        self.deny, self.surface = [], []   # reasons; effect names
        self.unread = set()                # the effects that are only a form the hook does not read
        self.added = []                    # paths staged by git add earlier in the same command
        self.commits = []                  # (cwd, git globals, named paths, GIT_* environment)
        self.env = {}                      # GIT_* variables exported earlier in the command
        self.cmd_env = {}                  # GIT_* prefixes of the command being read
        self.own, self.compound = [], False   # guarded steps in a compound form, and whether one is being read
        self.old, self.dirs = None, []     # the folder before the last cd, and the pushd stack, as (cwd, lost)
        self.source = None                 # the first command of the pipe that feeds the one being read
        self.lost = False                  # a cd went somewhere the hook cannot tell, so cwd is unknown
        self.via = set()                   # launchers stripped from the command being read
        self.subs, self.done = [], set()   # the texts of $(...) and backticks, and the indexes already read
        self.written, self.literal = [], []   # files written from other files, and from text in the command itself
        self.blind = False                 # a file is written to a path that still holds a $
        self.adr = 'decision' in (cwd + text).lower()   # whether an unknown path may be an ADR

    def state(self):
        return self.cwd, self.lost, dict(self.env), self.old, self.dirs

    def restore(self, state):
        self.cwd, self.lost, self.env, self.old, self.dirs = state


def real(ctx, what):
    """An always surface step."""
    if ctx.compound:
        ctx.own.append(what)
    if what not in ctx.surface:
        ctx.surface.append(what)


def opaque(ctx, what):
    """A form the hook does not read. It surfaces too, but the agent is told how to carry on."""
    what = f'{what}, which the hook does not read'
    ctx.surface.append(what)
    ctx.unread.add(what)


# ---- shell reading
#
# prepare() marks what the shell takes as plain text, so a $ or { still in a word is one the shell expands:
# \x01 { and \x02 } and \x03 $, all quoted or escaped. \x05 stands before a quote, so a quoted ";" is a word, not an
# operator. $\x06<n>\x06 stands for the n-th $(...) or backtick text, and $\x06\x06 for a value nobody can tell.

MARKS = {'{': '\x01', '}': '\x02', '$': '\x03'}
UNKNOWN = '$\x06\x06'


def mark(text):
    return ''.join(MARKS.get(c, c) for c in text)


def unmark(text):
    return text.replace('\x01', '{').replace('\x02', '}').replace('\x03', '$')


def requote(word):
    """A word written so that a second read by the shell gives it back, with what is live in it still live."""
    return ''.join({'\x01': '\\{', '\x02': '\\}', '\x03': '\\$', '\n': "'\n'"}.get(c) or
                   (c if re.match(r'[\w${},.:/=@%+~\x06-]', c) else '\\' + c) for c in word) or "''"


RANGE = re.compile(r'(-?\d+|[A-Za-z])\.\.(-?\d+|[A-Za-z])(?:\.\.-?\d+)?')


def brace_words(word, limit=256, steps=4096):
    """The words a shell brace expansion makes of a word, depth first. Past limit words or steps it raises Unreadable:
    a cut short list could leave out the one spelling that builds a guarded word."""
    if '{' not in word:
        return [word]
    if len(word) > 4096:
        raise Unreadable('a brace expansion too big to read')
    todo, done = [re.sub(r'\$\{([^{}]*)\}', '$\x04\\1\x05', word)], []   # ${...} is no brace expansion
    while todo:
        steps -= 1
        if steps < 0 or len(done) > limit:
            raise Unreadable('a brace expansion too big to read')
        w = todo.pop(0)
        m = re.search(r'\{([^{}]*)\}', w)
        if not m:
            done.append(w.replace('\x04', '{').replace('\x05', '}'))
            continue
        body, r = m.group(1), RANGE.fullmatch(m.group(1))
        digits = r and r.group(1).lstrip('-').isdigit()
        if ',' in body:
            if body.count(',') + len(done) + len(todo) >= limit:   # checked before any alternative is built
                raise Unreadable('a brace expansion too big to read')
            alts = body.split(',')
        elif r and digits == r.group(2).lstrip('-').isdigit():
            lo, hi = (int(r.group(1)), int(r.group(2))) if digits else (ord(r.group(1)), ord(r.group(2)))
            step = 1 if hi >= lo else -1
            if abs(hi - lo) >= limit:
                raise Unreadable('a brace expansion too big to read')
            alts = [str(x) if digits else chr(x) for x in range(lo, hi + step, step)]
        else:   # {x}, or a form the shell leaves as it is
            todo.insert(0, w[:m.start()] + '\x01' + body + '\x02' + w[m.end():])
            continue
        todo[:0] = [w[:m.start()] + alt + w[m.end():] for alt in alts]
    return done


def arithmetic(text, i):
    """The index after the $((...)) that starts at i, or None when it is not one or runs a command inside."""
    depth = 0
    for j in range(i + 1, len(text)):
        depth += {'(': 1, ')': -1}.get(text[j], 0)
        if not depth:
            inner = text[i + 3:j - 1]
            return j + 1 if text[j - 1] == ')' and '$(' not in inner and '`' not in inner else None
    return None


def prepare(text, subs=None, i=0, mode=None):
    """Drops comments and here-document bodies, marks quoted text (above), and moves each $(...) and backtick text to
    subs. Returns the text and the bodies, each (body, whether its delimiter was unquoted, so the shell expands it),
    left as a \\x00<n> word after its <<. mode '<<': the text is such a body. mode ')': only find the ) that closes the
    $( before i, and return the index after it."""
    out, bodies, pending = [], [], []
    n, quote, boundary, parens, params = len(text), '<<' if mode == '<<' else None, True, 0, 0

    def sub(inner):
        if inner.strip() == 'pwd':
            return '${PWD}'
        if subs is None:
            return UNKNOWN
        subs.append(inner)
        return f'$\x06{len(subs) - 1}\x06'

    while i < n:
        c = text[i]
        if quote == "'":
            out.append(MARKS.get(c, c))
            quote = None if c == "'" else quote
            i += 1
            continue
        if c == '\\' and i + 1 < n:
            nxt = text[i + 1]
            i += 2
            if nxt == '\n':   # a line continuation
                continue
            boundary = False
            if nxt == '$' or (quote and nxt == '`'):
                out.append(MARKS.get(nxt, nxt))
            elif quote:
                out.append('\\' + MARKS.get(nxt, nxt))
            else:
                out.append(MARKS.get(nxt) or '\x05\\' + nxt)
            continue
        if quote is None and text.startswith("$'", i):   # ANSI-C quoting: read as the plain word it stands for
            word, i = ansi_c(text, i + 2)
            out.append('\x05' + shlex.quote(mark(word)))
            boundary = False
            continue
        if c == '$':
            boundary, nxt = False, text[i + 1:i + 2]
            end = arithmetic(text, i) if text.startswith('$((', i) else None
            if end:
                out.append(UNKNOWN)
                i = end
            elif nxt == '(':
                end = prepare(text, None, i + 2, ')')
                out.append(sub(text[i + 2:end - 1]))
                i = end
            elif nxt == '{':
                out.append('${')
                params += 1
                i += 2
            else:
                if quote or nxt != '"':   # $"..." is a plain quoted text
                    out.append('$' if re.match(r'[\w@*#?!$\x06-]', nxt) else '\x03')
                i += 1
            continue
        if c == '`':
            j = i + 1
            while j < n and text[j] != '`':
                j += 2 if text[j] == '\\' else 1
            if j >= n:
                raise Unreadable('an unclosed backtick')
            out.append(sub(re.sub(r'\\([`$\\])', r'\1', text[i + 1:j])))
            i, boundary = j + 1, False
            continue
        if c == '}' and params:
            params -= 1
            out.append(c)
            i, boundary = i + 1, False
            continue
        if quote:
            if c == '"' and quote == '"':
                quote = None
            out.append(MARKS.get(c, c))
            i += 1
            continue
        if boundary and c.isdigit() and text[max(0, i - 2):i] not in ('>&', '<&'):
            m = re.compile(r'\d+(?=[<>])').match(text, i)
            if m:   # a file descriptor number before a redirection is not a word
                i = m.end()
                continue
        was_boundary, boundary = boundary, c in ' \t\n;&|()<>'
        if c in '\'"':
            quote = c
            out.append('\x05' + c)
        elif c == '#' and was_boundary:
            while i < n and text[i] != '\n':
                i += 1
            boundary = True
            continue
        elif text.startswith('<<<', i):   # a here-string: its word stays in the text
            out.append('<<<')
            i += 3
            continue
        elif text.startswith('<<', i):
            # the delimiter is the whole shell word, quotes removed; any quoting turns substitutions off
            m = re.compile(r'<<(-?)[ \t]*((?:[^\s;&|()<>\'"\\]|\\.|\'[^\'\n]*\'|"[^"\n]*")+)').match(text, i)
            if m:
                raw = m.group(2)
                word = re.sub(r'\\(.)|\'([^\']*)\'|"([^"]*)"', lambda p: next(g for g in p.groups() if g is not None),
                              raw)
                pending.append((word, bool(m.group(1)), len(bodies)))
                bodies.append(('', not any(ch in raw for ch in '\'"\\')))
                out.append(f'<< \x00{len(bodies) - 1} ')
                i = m.end()
                continue
            out.append(c)
        elif c == '\n' and pending:
            out.append(c)
            i += 1
            for word, strip, index in pending:
                start, lines, ended = i, [], False
                while i < n and not ended:
                    j = text.find('\n', i)
                    j = n if j < 0 else j
                    line = text[i:j]
                    i = j + 1
                    ended = (line.lstrip('\t') if strip else line) == word
                    if not ended:
                        lines.append(line)
                bodies[index] = ('\n'.join(lines), bodies[index][1])
                if not ended:   # no terminator: the lines may be commands
                    i = start
                    break
            pending = []
            continue
        else:
            out.append(c)
            if c == '(':
                parens += 1
            elif c == ')':
                if mode == ')' and not parens:
                    return i + 1
                parens = max(0, parens - 1)
        i += 1
    if mode == ')' or quote in ("'", '"'):
        raise Unreadable('an unclosed $(' if mode == ')' else 'an unclosed quote')
    return ''.join(out), bodies


ANSI = {'a': '\a', 'b': '\b', 'e': '\x1b', 'E': '\x1b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v',
        '\\': '\\', "'": "'", '"': '"', '?': '?'}


def ansi_c(text, i):
    """The word a $'...' stands for, read from just after $' to its closing quote. Returns (word, index after it)."""
    out, n = [], len(text)
    while i < n:
        c = text[i]
        if c == "'":
            return ''.join(out), i + 1
        if c == '\\' and i + 1 < n:
            e = text[i + 1]
            m = re.compile(r'x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})|([0-7]{1,3})').match(text, i + 1)
            if e in ANSI:
                out.append(ANSI[e])
                i += 2
            elif m and (e in 'xuU' or e.isdigit()):
                out.append(chr(int(next(g for g in m.groups() if g), 8 if m.group(4) else 16) % 0x110000))
                i = m.end()
            elif e == 'c' and i + 2 < n:
                out.append(chr(ord(text[i + 2]) & 0x1f))
                i += 3
            else:
                out.append(text[i:i + 2])
                i += 2
            continue
        out.append(c)
        i += 1
    raise Unreadable("an unclosed $'...'")


# Operators as the shell reads them, longest first, so `;>` or `&&>` is an operator then a redirection.
OPS = re.compile(r'\|\||&&|;;&?|;&|\|&|&>>|&>|>>|>&|>\||>\(|<<<|<<-?|<&|<>|<\(|\||;|&|<|>|\(|\)|\n')


class Op(str):
    """An operator token. A quoted ";" is a plain str."""


def tokens(text):
    lex = shlex.shlex(text, posix=True, punctuation_chars='();<>|&\n')
    lex.whitespace, lex.whitespace_split, lex.commenters = ' \t\r', True, ''
    try:
        raw = list(lex)
    except ValueError as e:   # an unclosed quote
        raise Unreadable(str(e))
    out = []
    for tok in raw:   # shlex glues runs of punctuation into one word: split them back into operators
        if tok and all(ch in '();<>|&\n' for ch in tok):
            out += [Op(o) for o in OPS.findall(tok)]
        else:
            out.append(tok.replace('\x05', ''))
    return out


def run_subs(word, ctx, depth):
    """Reads the $(...) and backtick texts of a word, each once."""
    for index in map(int, re.findall('\\$\x06(\\d+)\x06', word)):
        if index not in ctx.done and index < len(ctx.subs):
            ctx.done.add(index)
            analyse_text(ctx.subs[index], ctx, depth + 1)


GROUP_OPENERS = {'{', 'while', 'until', 'for', 'if', 'select', 'case', '!', 'coproc'}
COMPOUND = (GROUP_OPENERS - {'!'}) | {'[[', 'function'}
COMPOUND_OPS = {'(', ')', '<(', '>(', '&', ';;', ';&', ';;&'}


def is_compound(toks):
    """Whether a text is more than simple commands joined by && || ; | or a line end."""
    return any(t in COMPOUND_OPS if isinstance(t, Op) else t in COMPOUND and (not k or isinstance(toks[k - 1], Op))
               for k, t in enumerate(toks))


def analyse_text(text, ctx, depth=0, stdin=False):
    """Reads a command text, each simple command in turn. stdin: the text runs with its standard input fed from a pipe
    or file, so every shell in it reads that."""
    if depth > MAX_DEPTH:
        raise Unreadable('nested too deep')
    before, command = ctx.state(), (ctx.cmd_env, ctx.via, ctx.compound)
    text, bodies = prepare(unmark(text), ctx.subs)
    for body, live in bodies:   # an unquoted here-document runs its $(...) and backticks, whatever command it feeds
        if live:
            run_subs(prepare(body, ctx.subs, mode='<<')[0], ctx, depth)
    segment, redirects, piped, fed, sticky, source = [], [], None, False, stdin, None
    toks, k = tokens(text) + [Op(';')], 0
    subshells, ctx.compound = [], ctx.compound or is_compound(toks)
    while k < len(toks):
        tok, op = toks[k], isinstance(toks[k], Op)
        k += 1
        if not op:
            run_subs(tok, ctx, depth)
            segment.append(tok)
        elif ('<' in tok or '>' in tok) and '(' not in tok:
            target = toks[k] if not isinstance(toks[k], Op) else ''
            run_subs(target, ctx, depth)
            if not (tok.endswith('&') and target.isdigit()):
                redirects.append((tok, target))
            k += 1 if target else 0
        else:
            if segment or redirects:
                seg_fed = sticky or fed or tok == '<('
                ctx.source = source
                simple(segment, redirects, bodies, ctx, depth, piped, seg_fed)
                if seg_fed and segment and segment[0] in GROUP_OPENERS:
                    sticky = True   # a fed group or loop: every command in it may read the input
            if tok.endswith('('):
                subshells.append(ctx.state())
            elif tok == ')' and subshells:   # a cd in a subshell ends with it
                ctx.restore(subshells.pop())
            if not (segment or redirects) and fed and tok in ('(', '\n'):   # a pipe into a subshell or the next line
                sticky = sticky or tok == '('
                continue
            source = (source if fed else list(segment)) if PIPE_INTO.search(tok) else None
            fed = bool(PIPE_INTO.search(tok))
            piped = echoed(segment) if fed else None
            segment, redirects = [], []
    ctx.cmd_env, ctx.via, ctx.compound = command
    if depth:   # it ran in a shell of its own
        ctx.restore(before)


def echoed(words):
    """What echo or printf with literal words writes to a pipe, or None."""
    name = os.path.basename(words[0]) if words else ''
    if name not in ('echo', 'printf'):
        return None
    args = [a for a in words[1:] if not (name == 'echo' and re.fullmatch(r'-[neE]+', a))]
    return '\n'.join(args).replace('\\n', '\n')


ASSIGN = re.compile(r'[A-Za-z_]\w*(?:\[[^]]*\])?\+?=')
DEFAULT = re.compile(r'\$\{\w+:?-([^{}$]*)\}')


def fill(word, ctx):
    """A word with ${x:-word} read as word, and the folder $(pwd) or $(git rev-parse --show-toplevel) gives."""
    def folder(m):   # $(pwd) and $(git rev-parse --show-toplevel)
        text = unmark(ctx.subs[int(m.group(1))]).strip()
        try:
            return m.group(0) if ctx.lost else ctx.cwd if text == 'pwd' else \
                git_run(ctx.cwd, [], text.split()[1:]).strip() if text == 'git rev-parse --show-toplevel' else m.group(0)
        except Unreadable:
            return m.group(0)
    return re.sub('\\$\x06(\\d+)\x06', folder, DEFAULT.sub(r'\1', word)) if '$' in word else word


def runner(rest, ctx, depth):
    """The words of the program a package runner starts, read like any command. npx -c gives a command string."""
    rest = list(rest)
    while rest and rest[0].startswith('-'):
        key, eq, value = rest.pop(0).partition('=')
        if key == '--':
            break
        if key in ('-c', '--call'):
            analyse_text(value if eq else (rest.pop(0) if rest else ''), ctx, depth + 1)
        elif key in RUNNER_VALUED and not eq:
            rest = rest[1:]
    if rest:
        package = re.sub(r'(?<=.)@[^/]*$', '', rest[0])   # vercel@latest is vercel
        rest[0] = RUNNER_BIN.get(package, package)
    return rest


def naming_words(args):
    """The words that can say what runs: all but the value of a DATA_OPTIONS option and a test file."""
    out, prev = [], ''
    for a in args:
        a = unmark(a)
        key = a.split('=', 1)[0]
        if key in DATA_OPTIONS:
            out.append(key)
        elif prev not in DATA_OPTIONS and not TEST_FILE.search(a):
            out.append(a)
        prev = a
    return out


def is_dry(args, name=''):
    """Whether --dry-run is on for a command of the tool `name`: read up to --, the last word on it wins. One that is
    turned off, misspelt, or followed by a value that is false or not known here does not count."""
    dry, prev, args = False, '', args[:args.index('--')] if '--' in args else args
    for a, after in zip(args, [*args[1:], '']):
        key, eq, value = a.partition('=')
        if key == '--dry-run' or (key == '--dryrun' and name == 'aws'):
            if eq:
                on = value == 'true' or (name in ('kubectl', 'helm') and value in ('client', 'server'))
            else:
                on = after.lower() not in FALSE and not (
                    '$' in after and (name in REHEARSE or name in ('npm', 'pnpm', 'yarn', 'bun')))
            taken = name in REHEARSE and prev[:1] == '-' and '=' not in prev and \
                prev not in ('--install', '--server-side', '--debug')   # it may be the value of the option before it
            dry = on and (dry or not taken)
        elif re.match(r'--?(?:no-?)?dry', key, re.I):   # --no-dry-run, --dryRun=false, npm's short --no-dry
            dry = False
        prev = a
    return dry and name not in NO_DRY


def rehearsal(name, args):
    """Whether a tool of REHEARSE only shows what one of its known verbs would do."""
    if name not in REHEARSE or not is_dry(args, name):
        return False
    verb = next((w for w, sure in verb_words(args, 1, marked=True) if sure), None)
    return REHEARSE[name] is None or (verb in REHEARSE[name] and not {'exec', 'pages'} & set(args))


def less_filters(name, args):
    """The words of a command less those that only pick tests for a test runner: npx vitest run publish, npm test -- -t deploy.
    The runner must come first. After an option not known here a plain word stays, since it may be that option's value."""
    at = next((j for j, a in enumerate(args) if a not in ('-y', '--yes', '--no-install')), len(args))
    tool, packages = name, name in ('npm', 'pnpm', 'yarn', 'bun')
    if name in RUNNERS or packages:
        tool, at = re.sub(r'(?<=.)@[^/]*$', '', ''.join(args[at:at + 1])), at + 1
    elif name.startswith('python') and args[:2] == ['-m', 'pytest']:
        tool, at = 'pytest', 2
    else:
        at = 0
    script = packages and tool == 'test'   # npm test may start any runner, so only the value of an option is dropped
    picks = set().union(*TESTERS.values()) if script else TESTERS.get(tool, ())
    if not picks:
        return args
    plain = not script and tool != 'mocha' and (tool != 'playwright' or args[at:at + 1] == ['test'])   # mocha runs its operands
    out, prev = args[:at], ''
    for a in args[at:]:
        key, eq, value = a.partition('=')
        if key in picks and eq and not RUN_BY_NAME.fullmatch(value):
            continue
        if a[:1] == '-':
            plain = plain and (bool(eq) or a in picks or a in TESTER_FLAGS)
        elif not RUN_BY_NAME.fullmatch(a) and '$' not in a and (prev in picks or plain):
            if prev in picks:
                out.pop()   # the option goes with its value, or the word after them would read as the value
            prev = ''
            continue
        out.append(a)
        prev = '' if eq else a
    return out


def only_help(name, args):
    """Whether the command ends in --help and so prints it: `gh pr create --help`, `git push --help`. Right after an option
    it may be that option's value, and a word that hands on what follows (exec, --) may give it to another program."""
    if args[-1:] != ['--help'] or any(c in unmark(' '.join(args)) for c in '${`'):
        return False
    if name == 'git':
        return len(args) == 2 and args[0][:1] != '-'
    return args[0] in HELPS.get(name, ()) and args[-2][:1] != '-' and not {'run', 'exec', 'x', 'dlx', '--'} & set(args)


def ship_words(name, args, ctx):
    """A package runner's command is guarded by any naming word that says it ships."""
    at = next((j for j, a in enumerate(args) if a not in ('-y', '--yes', '--no-install')), len(args))
    if name in RUNNERS and rehearsal(*(runner(args[at:at + 1], ctx, 0) or ['']), args[at + 1:]):
        return
    args = less_filters(name, args)
    word = next((a for a in naming_words(args) if SHIPS.search(a)), None)
    if word:
        real(ctx, f'{name} {word[:40]}')
    forced(args, ctx)


def forced(words, ctx):
    words = {re.sub(r'(?<=.)@[^/]*$|(?<=.)=.*', '', w) for w in naming_words(words)}   # prisma@5 is prisma
    for entry in FORCED:
        if words.issuperset(entry):
            real(ctx, ' '.join(entry))


def unwrap(words, ctx, depth):
    """Strips VAR=val prefixes and launchers. Returns the words of the command they run, or None when it went into a
    recursive read (env -S)."""
    while words:
        w = words[0]
        name = os.path.basename(w).lower()
        if ASSIGN.match(w):
            var(w, ctx.cmd_env, ctx, depth)
            words = words[1:]
            continue
        if name == 'function':
            words = words[2:]
            continue
        if name in RUNNERS:
            ship_words(name, words[1:], ctx)
            words = runner(words[1:], ctx, depth)
            continue
        if name in STRING_RUNNERS:
            opaque(ctx, f'{name} running a command string')
        if name in SESSIONS:
            for j, a in enumerate(words[1:], 1):
                if re.search(r'\s', a):
                    analyse_text(a, ctx, depth + 1)
                elif is_program(os.path.basename(a).lower()):
                    simple(words[j:], [], [], ctx, depth + 1)
                    break
            return None
        if name == 'trap':
            args = [a for a in words[1:] if a not in ('-p', '-l', '--')]
            if args:
                analyse_text(args[0], ctx, depth + 1)
            return None
        if name.startswith('=') and len(name) > 1:   # zsh: =cmd is the path of cmd
            words = [w[w.index('=') + 1:], *words[1:]]
            continue
        if name not in WRAPPERS:
            return words
        ctx.via.add(name)
        valued, rest = WRAPPERS[name], words[1:]
        if name == 'repeat' and rest:
            rest = rest[1:]   # the count
        chdir_short, chdir_long = CHDIR.get(name, ('', set()))
        while rest and rest[0].startswith('-') and len(rest[0]) > 1:
            opt = rest.pop(0)
            if opt == '--':
                break
            if opt.startswith('--'):
                long_valued, long_flags = WRAPPERS_LONG.get(name, (set(), set()))
                key = opt.split('=', 1)[0]
                if key not in long_valued and key not in long_flags:   # read on as if it took no value
                    opaque(ctx, f'{name} {key}: a launcher option the hook does not know')
                    continue
                if key in chdir_long:
                    opaque(ctx, f'{name} {key}, which runs the command in another folder')
                if name == 'env' and key == '--split-string':
                    split = opt.split('=', 1)[1] if '=' in opt else (rest.pop(0) if rest else '')
                    analyse_text(split + ' ' + ' '.join(requote(r) for r in rest), ctx, depth + 1)
                    return None
                if key in long_valued and '=' not in opt:
                    if not rest:
                        opaque(ctx, f'{name} {key} with no value: a launcher option the hook does not know')
                        return None
                    rest.pop(0)
                continue
            if name == 'nice' and opt[1:].isdigit():
                continue   # nice -5: the old way to give the adjustment
            for pos, ch in enumerate(opt[1:], 1):   # a short option group, letter by letter
                if ch in valued:
                    value = opt[pos + 1:] or (rest.pop(0) if rest else None)   # mid-group: the rest is its value
                    if value is None:
                        opaque(ctx, f'{name} -{ch} with no value: a launcher option the hook does not know')
                        return None
                    if ch == chdir_short:
                        opaque(ctx, f'{name} -{ch}, which runs the command in another folder')
                    if name == 'env' and ch == 'S':
                        analyse_text(value + ' ' + ' '.join(requote(r) for r in rest), ctx, depth + 1)
                        return None
                    break
                if ch not in WRAPPER_FLAGS.get(name, ''):   # read on as if it took no value
                    opaque(ctx, f'{name} -{ch}: a launcher option the hook does not know')
                    break
        if name == 'watch':   # it joins its words into one string for a shell
            analyse_text(' '.join(rest), ctx, depth + 1)
            return None
        if name == 'timeout' and rest:
            rest = rest[1:]   # the duration
        while name == 'env' and rest and re.match(r'[A-Za-z_]\w*=', rest[0]):
            var(rest[0], ctx.cmd_env, ctx, depth)
            rest = rest[1:]
        words = rest
    return words


# GIT_* settings that move nothing, and the ones that name a program, with the programs that do nothing.
GIT_PLAIN = re.compile(r'GIT_(?:TERMINAL_PROMPT|OPTIONAL_LOCKS|MERGE_AUTOEDIT|(?:AUTHOR|COMMITTER)_\w+)$')
EDITORS = {'GIT_PAGER', 'GIT_EDITOR', 'GIT_SEQUENCE_EDITOR', 'EDITOR', 'VISUAL', 'PAGER'}


def var(word, env, ctx, depth):
    name, value = word.split('=', 1)
    if name in EDITORS and value not in ('cat', 'true', ':', ''):   # git runs it as a command
        analyse_text(value, ctx, depth + 1)
    elif name in EDITORS or GIT_PLAIN.match(name):
        return
    if name.startswith('GIT_'):
        opaque(ctx, f'a {name} setting, which can relocate git')
    if name in GIT_ENV:
        env[name] = value


# Per interpreter: (letters that give inline code, letters that take a value, long options that give inline code, long
# options that take a value). Only options before the first operand count.
INLINE = {'python': ('c', 'WX', set(), set()), 'pypy': ('c', 'WX', set(), set()),
          'perl': ('eE', 'IMmlx0iCdD', set(), set()), 'ruby': ('e', 'IrCEF', set(), {'--encoding'}),
          'node': ('ep', 'r', {'--eval', '--print'}, {'--require', '--import', '--loader', '--input-type'}),
          'php': ('rf', 'cdzt', set(), set()), 'lua': ('e', 'l', set(), set()), 'osascript': ('e', 'l', set(), set())}


def interpreter_mode(name, args):
    """What an interpreter runs: ('inline', the code), ('module', name), ('script', path), or ('stdin', the operand or
    '') when no operand is there or it is '-', a /dev path, a digit, or not a script path."""
    base = re.sub(r'[\d.]+$', '', name)
    base = 'node' if base == 'nodejs' else base
    inline, valued, inline_long, valued_long = INLINE.get(base, ('ce', '', set(), set()))
    j = 0
    while j < len(args):
        a = args[j]
        if a == '--':
            j += 1
            break
        if a.startswith('--'):
            key = a.split('=', 1)[0]
            if key in inline_long:
                return 'inline', ' '.join(args[j:])
            j += 2 if key in valued_long and '=' not in a else 1
            continue
        if a.startswith('-') and len(a) > 1:
            for pos, ch in enumerate(a[1:], 1):
                if ch in inline:
                    return 'inline', ' '.join(args[j:])
                if ch == 'm' and base in ('python', 'pypy'):
                    return 'module', a[pos + 1:] or ''.join(args[j + 1:j + 2])
                if ch in valued:
                    j += 1 if pos == len(a) - 1 else 0   # the value is the next word
                    break
            j += 1
            continue
        break
    op = args[j] if j < len(args) else None
    if op is None or op == '-' or op.startswith('/dev/') or op.isdigit() or not ('.' in op or '/' in op):
        return 'stdin', op or ''
    return 'script', op


# Code that starts a program, and a guarded step spelled in it as a string or a list of words.
STARTS_PROGRAM = re.compile(r'subprocess|os\.system|popen|exec|spawn|child_process|\bsystem\b|`', re.I)
GUARDED_CODE = re.compile(
    r'\b(?:git|gh|npm|pnpm|yarn|bun|twine|cargo|gem|docker|podman|poetry|uv|' + '|'.join(sorted(CLOUD)) + r')\b.{0,80}?'
    r'\b(?:reset|checkout|restore|stash|clean|add|commit|switch|worktree|merge|comment|api|--prod|' +
    '|'.join(sorted(MUTATING - {'set', 'up', 'cp', 'mv', 'start'})) + r')\b', re.I | re.S)
# The words of a guarded step: outward ones, and git verbs that sweep, commit or reach out.
OUTWARD_WORDS = {'push', 'publish', 'unpublish', 'deploy', 'redeploy', '--prod'}
GIT_WORDS = (GIT_SWEEPERS - {'rm'}) | GIT_OUTWARD | {'commit', 'commit-tree', 'merge'}
# The verbs that make a command name built from a variable unreadable ("$X" merge 5).
BUILT_WORDS = (MUTATING - {'install', 'run', 'start'}) | GIT_SWEEPERS | GIT_OUTWARD | {'commit', 'merge', 'api', 'comment'}
# Text with none of these holds no guarded step, so a command the hook cannot split passes.
GUARDED_TEXT = re.compile(r'\b(?:git|gh|push|publish|unpublish|yank|upload|deploy|redeploy|semantic-release|gh-pages|eval|'
                          r'rm|docs|\w*decisions?\w*|' + '|'.join(sorted(CLOUD)) + r')\b', re.I)


def read_code(code, name, ctx):
    """Inline code is read as text: does it start a guarded step, or name an invariant ADR?"""
    code = unmark(code)
    starts = code.replace('`', ' ') if name.startswith(('python', 'pypy')) else code   # a backtick is no code in Python 3
    if STARTS_PROGRAM.search(starts) and GUARDED_CODE.search(code):
        opaque(ctx, f'{name} running inline code that may start a guarded step')
    names_adr(ADR_WORD.findall(code), ctx)


def manage(args, ctx):
    """A Django manage.py command named exactly deploy, publish or release."""
    if args and SHIP_FILE.match(args[0]) and '--help' not in args and not is_dry(args):
        real(ctx, f'manage.py {args[0]}')


def in_place(args):
    return any(a == '--in-place' or a.startswith('--in-place=') or (short(a) and 'i' in a) for a in args)


def guided_by_words(name, args):
    """Whether words this program is given by xargs or find -exec could make it a guarded step."""
    if name in ('sed', 'perl'):
        return in_place(args)
    if INTERPRETERS.match(name):
        return interpreter_mode(name, args)[0] == 'stdin'
    return name in SHELLS or name in ('eval', 'source', '.', 'dd') or name in WRITERS_ALL or name in WRITERS_LAST or \
        is_parsed(name)


def reaches_adr(source, ctx):
    """Whether the files a command lists (find, grep, ls, echo) may include an invariant ADR. Any other source, or one
    naming no path, may list anything in the working folder."""
    name, args = (os.path.basename(source[0]).lower(), source[1:]) if source else ('', [])
    patterns, roots = [], []
    if name == 'find':
        plain = [a for a in args if a not in ('-H', '-L', '-P', '-E', '-X', '-x', '-s', '-d')]
        end = next((j for j, a in enumerate(plain) if a.startswith('-') or a in ('(', '!')), len(plain))
        roots = plain[:end]
        patterns = [args[j + 1].lower() for j, a in enumerate(args[:-1]) if a in ('-name', '-iname') and
                    args[j - 1:j] not in (['!'], ['-not'])]
        if sum(a in ('-o', '-or') for a in args) >= len(patterns):   # a branch with no name may list anything
            patterns = []
    elif name in ('ls', 'echo', 'printf', 'grep', 'egrep', 'fgrep', 'rg'):
        roots = [a for a in args if not a.startswith('-') and
                 ('$' in a or name in ('ls', 'echo', 'printf') or os.path.exists(full_path(a, ctx)) or
                  ('/' in a and glob.glob(full_path(a, ctx))))]
    for root in roots or ['.']:
        full = full_path(root, ctx)
        if '$' in full or ctx.lost:
            if ctx.adr:
                return True
            continue
        for p in map(os.path.realpath, glob.glob(full) if any(c in full for c in '*?[') else [full]):
            if invariant_adr(p) or (os.path.isdir(p) and adr_under(p, patterns) is not False):
                return True
    return False


def guided(name, args, ctx, source, form):
    """A program given words nobody has read, by xargs or find -exec."""
    script = next((a for a in args if not a.startswith('-')), '') if name in SHELLS and any(
        short(a) and 'c' in a for a in args) else ''
    if script:   # a plain string, read as any other
        if GUARDED_CODE.search(script):
            opaque(ctx, f'{form} running {name} with a guarded step on words from its input')
        name = 'rm' if re.search(r'\b(?:rm|mv|cp|tee|sed|perl|truncate|shred)\b', script) else 'echo'
    if name in WRITERS_LAST or name == 'mv':
        dest = full_path(args[-1], ctx) if args and not re.search(r'[{$%]', args[-1]) else ''
        if not dest or ctx.lost or (os.path.isdir(dest) and any(invariant_adr(os.path.join(dest, n)) for n in
                                                                os.listdir(dest))):
            return opaque(ctx, f'{form} running {name} with words from its input')
    if name in WRITERS_ALL or name in ('sed', 'perl'):
        if guided_by_words(name, args) and reaches_adr(source, ctx):
            opaque(ctx, f'{form} running {name} on files that may include an invariant ADR (search a folder without one)')
    elif name not in WRITERS_LAST and guided_by_words(name, args):
        opaque(ctx, f'{form} running {name} with words from its input')


def is_program(name):
    """A program whose command line is judged, or that starts one."""
    return is_parsed(name) or name in SHELLS or name in RUNNERS or name in WRAPPERS or name in WRITERS_ALL or \
        name in WRITERS_LAST or name == 'eval' or bool(INTERPRETERS.match(name))


def is_parsed(name):
    return name in ('git', 'gh') or name.startswith('git-') or name in PACKAGE_TOOLS or name in CLOUD


def simple(words, redirects, bodies, ctx, depth, piped=None, fed=False):
    """Judges one simple command, as if it ran alone in the folder of ctx."""
    source = ctx.source
    words, redirects = [fill(w, ctx) for w in words], [(op, fill(t, ctx)) for op, t in redirects]
    ctx.cmd_env, ctx.via = {}, set()
    words = unwrap(words, ctx, depth)
    first = re.sub(r'\$\{[^}]*\}', '$', words[0]) if words else ''   # a / in ${x#a/b} is no folder
    name, args = os.path.basename(first).lower(), words[1:] if words else []
    here = [bodies[int(t[1:])] for op, t in redirects if op.startswith('<<') and t.startswith('\x00')]
    for op, target in redirects:
        if '>' in op:
            adr_target(target, ctx)
            typed = (name in ('echo', 'printf') and not any('$' in a for a in args)) or not name or (
                name == 'cat' and not [a for a in args if a != '-'] and here and not any(v and '$' in b for b, v in here))
            wrote(target, ctx, typed)
    if not words:
        return
    if '{' in ''.join(args):
        try:
            args = [w for a in args for w in brace_words(a)]
        except Unreadable as e:
            if is_parsed(name):
                opaque(ctx, f'{name} with {e}')
    fed = fed or any('<' in op for op, _ in redirects)
    reads = name in READ_ONLY or name in ('for', 'select', 'case', '[[') or \
        (name == 'sed' and args[:1] == ['-n'] and re.fullmatch(r'[\d,;p\x03]+', ''.join(args[1:2])))   # sed -n 1,20p
    if not reads and name not in WRITERS_ALL and name not in WRITERS_LAST and name not in ('dd', 'git') \
            and not name.startswith('git-'):
        names_adr(args, ctx)   # any other program that names an invariant ADR may write it
    if re.search(r'\s', words[0]) and words[0][0] not in '/.~$':
        opaque(ctx, f'`{words[0][:40]}` as a single word command string')
    built = words[0] not in ('[', '[[') and any(c in name for c in '{$*?[')
    low = {w.lower() for w in less_filters(name, args)}
    guarded = not reads and (low & OUTWARD_WORDS or (built and low & BUILT_WORDS) or (
        (built or name == 'git' or 'git' in low or name.startswith('git-')) and {name[4:], *low} & GIT_WORDS))
    if ctx.compound and (guarded or (not reads and 'docs/decisions' in ctx.text and any('$' in a for a in args))):
        ctx.own.append(unmark(re.sub('\\$\x06\\d*\x06', '$(...)', ' '.join(words)))[:80])
    task = next(filter(DB_TASK.fullmatch, naming_words(args)), None)
    if task and not reads and name != 'git' and not name.startswith('git-'):
        real(ctx, f'the database task {task[:40]}')
    if built:
        # A $VAR with no guarded word passes, and in a compound form so does a case pattern or a word of a test.
        if guarded or any(GUARDED_CODE.search(a) for a in args) or not (ctx.compound or re.fullmatch(r'[^{*?[]+', name)):
            opaque(ctx, f'the command name {words[0][:40]}, which is built when it runs')
        return
    name = unmark(name)
    if SHIPS.search(name) and ('/' in first or name.endswith('.sh')):   # a script run by its own name
        real(ctx, f'the script {name}')
    if name == 'rg' and any(a.split('=', 1)[0] in ('--pre', '--hostname-bin') for a in args):
        opaque(ctx, 'rg --pre or --hostname-bin, which runs a program')
    if name == 'less' and any((short(a) and ('o' in a or 'O' in a)) or lopt(a.lower(), '--log-file') for a in args):
        opaque(ctx, 'less -o, -O or --log-file, which writes a file')
    if 'xargs' in ctx.via:
        guided(name, args, ctx, source, 'xargs')
    elif only_help(name, words[1:]):   # as typed, before braces were expanded
        return
    if name in SHELLS or name in ('source', '.'):
        cgroup = name in SHELLS and any(
            a in ('--command',) or a.startswith('--command=') or
            (a[:1] in '-+' and not a.startswith('--') and len(a) > 1 and 'c' in a[1:]) for a in args)
        stdin, j = False, 0
        while j < len(args):
            a = args[j]
            if a == '--':
                j += 1
                break
            if a in ('-o', '+o', '-O', '+O', '--rcfile', '--init-file'):
                j += 2
                continue
            if a[:1] in ('-', '+') and len(a) > 1:
                stdin = stdin or (not a.startswith('--') and 's' in a[1:])
                j += 2 if not a.startswith('--') and ('o' in a or 'O' in a) else 1   # -euo pipefail
                continue
            break
        if cgroup:
            for text in [a.split('=', 1)[1] for a in args if a.startswith('--command=')] + args[j:j + 1]:
                analyse_text(text, ctx, depth + 1, fed)
            return
        op = args[j] if j < len(args) else None
        if fed and (stdin or op is None or op == '-' or op.startswith('/dev/') or op.isdigit()):
            if not here and not any(op == '<<<' for op, _ in redirects):   # else its text is read below
                opaque(ctx, f'text fed into {name}')
        elif op is not None and not stdin:   # a script file is not read, only its name; -n only checks its syntax
            noexec = 'noexec' in args[:j] or any(short(a) and 'n' in a for a in args[:j])
            settings = name in ('source', '.') and op.endswith('.env')   # source deploy.env only sets variables
            if SHIPS.search(os.path.basename(op)) and not noexec and not settings:
                real(ctx, f'{name} {os.path.basename(op)}')
            return
        for op, target in redirects:
            if op == '<<<':
                analyse_text(target, ctx, depth + 1)
        for text in [b for b, _ in here] + [piped or '']:
            analyse_text(text, ctx, depth + 1)
        return
    if INTERPRETERS.match(name):
        mode, code = interpreter_mode(name, args)
        path = unmark(code).replace('.', '/') if mode == 'module' else unmark(code)   # -m scripts.deploy is scripts/deploy.py
        if mode != 'inline' and SHIP_FILE.match(path) and '--help' not in args and not is_dry(args):
            real(ctx, f'{name} {os.path.basename(path)}')
        if mode == 'module' and code in PUBLISH:   # python -m twine upload is twine upload
            at = next(j for j, a in enumerate(args) if a == code or (short(a) and a.endswith('m' + code)))
            return simple([code, *args[at + 1:]], [], bodies, ctx, depth + 1)
        if mode == 'script' and os.path.basename(path) == 'manage.py':
            manage(args[args.index(code) + 1:], ctx)
        if mode == 'inline':
            read_code(code, name, ctx)
        elif mode == 'stdin' and fed:
            typed = [b for b, _ in here] + [t for op, t in redirects if op == '<<<'] + ([piped] if piped else [])
            for text in typed:
                read_code(text, name, ctx)
            if not typed:
                opaque(ctx, f'text fed into {name}')
        if name not in ('perl',):
            return
    if name == 'manage.py':
        manage(args, ctx)
    if name == 'eval':
        built = re.fullmatch('\\$\x06(\\d+)\x06', args[0]) if len(args) == 1 else None
        if not (built and SHELL_SETUP.fullmatch(ctx.subs[int(built.group(1))].strip())):
            if args and args[0].startswith('$'):
                opaque(ctx, 'eval of a text built when it runs')
            analyse_text(' '.join(args), ctx, depth + 1)
        return
    if name in ('cd', 'pushd', 'popd'):
        rest = [a for a in args if a not in ('-L', '-P', '-e', '-@', '-n', '--')]
        before = ctx.cwd, ctx.lost
        dest = os.path.expanduser(expand(rest[0], ctx.cwd)) if rest and name != 'popd' else None
        if name == 'popd' and ctx.dirs and not rest:
            (ctx.cwd, ctx.lost), ctx.dirs = ctx.dirs[-1], ctx.dirs[:-1]
        elif name == 'cd' and dest == '-' and ctx.old:
            ctx.cwd, ctx.lost = ctx.old
        elif dest is None or '$' in dest or dest.startswith(('-', '+')):
            ctx.lost = True   # an empty stack, pushd +1, a variable or a substitution: the folder is unknown
        elif os.path.isabs(dest) or not ctx.lost:
            ctx.cwd, ctx.lost = os.path.normpath(os.path.join(ctx.cwd, unmark(dest))), False
        if name == 'pushd':
            ctx.dirs = [*ctx.dirs, before]
        ctx.old = before
        return
    if name in ('declare', 'typeset', 'local', 'readonly', 'export'):
        for a in args:
            if ASSIGN.match(a):
                var(a, ctx.env, ctx, depth)
        return
    if name == 'find':
        if '-delete' in args and reaches_adr(words, ctx):
            opaque(ctx, 'find -delete where it may reach an invariant ADR (search a folder without one)')
        for j, a in enumerate(args):
            if a in FIND_WRITES and j + 1 < len(args):
                adr_target(args[j + 1], ctx)
                wrote(args[j + 1], ctx)
            if a in ('-exec', '-execdir', '-ok', '-okdir'):
                end = next((e for e in range(j + 1, len(args)) if args[e] in (';', '+')), len(args))
                inner = args[j + 1:end]
                ctx.via = set()
                started = unwrap(list(inner), ctx, depth) or ['']
                guided(os.path.basename(started[0]).lower(), started[1:], ctx, words, f'find {a}')
                simple(inner, [], bodies, ctx, depth + 1)
        return
    if is_parsed(name):   # what a verb slot holds must be plain to read
        slots = [w for w, sure in verb_words(gh_words(args) if name == 'gh' else args, 2, marked=True) if sure]
        held = next((w for w in slots[:2 if name in ('gh', 'aws') and slots[:1] != ['api'] else 1] if '$' in w), None)
        if held and name != 'git':
            opaque(ctx, f'{name} {held[:40]}, a verb built when it runs')
    if name in ('npm', 'pnpm', 'yarn', 'bun'):
        install = next((a for a in args if not a.startswith('-')), '') in INSTALL_VERBS
        dry = is_dry(args, name) and verb_words(args, 1)[:1] == ['publish'] and \
            [a for a in args if SHIPS.search(a)] == ['publish']   # a publish that only shows what it would do
        if not (install or dry):
            ship_words(name, args, ctx)
    # a runner verb may sit behind a global option's value (npm --prefix x exec, pnpm -C dir dlx)
    if name in ('npm', 'pnpm', 'yarn', 'bun'):
        deep = 3 if verb_words(args, 1)[:1] in (['workspace'], ['workspaces'], ['recursive']) else 1
        found = sorted((not sure, k, w) for k, (w, sure) in enumerate(verb_words(args, deep, marked=True)) if w in RUNNER_VERBS)
        verb = found[0][2] if found else None   # a sure verb first, since x may be a folder's name
        if verb:
            command = ctx.cmd_env, ctx.via
            simple(runner(args[args.index(verb) + 1:], ctx, depth), [], bodies, ctx, depth + 1)
            ctx.cmd_env, ctx.via = command
            if (verb, True) in verb_words(args, deep, marked=True):   # else x may be an option's value: read on
                return
    if name in ('pnpm', 'yarn', 'bun'):   # pnpm vercel deploy starts vercel, with no exec verb
        plain = [w for w, sure in verb_words(args, 3, marked=True) if sure]
        tool = plain[2 if plain[0] == 'workspace' else 0:][:1] if plain else []
        if tool and tool[0] in {*CLOUD, *RUNNER_BIN, *DEPLOYERS, *BARE_PUBLISHERS}:
            return simple(runner(args[args.index(tool[0]):], ctx, depth), [], bodies, ctx, depth + 1)
    if name in MAKES and '-n' not in args and not is_dry(args):
        target = next((a for a, before in zip(args, ['', *args]) if SHIPS.search(a) and '=' not in a and
                       not a.startswith('-') and before not in ('-C', '-f', '-I', '--directory', '--file')), None)
        if target:
            real(ctx, f'{name} {unmark(target)[:40]}')
    sql = [*args, *(re.sub(r'(?m)^\s*--.*', '', b) for b, _ in here)] if name == 'psql' else []   # less comment lines
    if name == 'dropdb' or any(DROPS.search(unmark(s)) for s in sql):
        real(ctx, 'dropping a database or schema')
    if any(name == entry[0] for entry in FORCED):
        forced([name, *args], ctx)
    if name == 'git':
        git(args, ctx, depth)
    elif name.startswith('git-') and len(name) > 4:   # git-push and the other dashed binaries are git
        git([name[4:], *args], ctx, depth)
    elif name in PUBLISH:
        args = own_words(name, args)
        verb = next((a for a in verb_words(args, 2) if a in PUBLISH[name]), None)
        if verb is None and name == 'npm' and any(len(a) >= 2 and 'publish'.startswith(a) for a in verb_words(args, 1)):
            verb = 'publish'   # npm takes an abbreviated verb
        if verb and not is_dry(args, name):
            real(ctx, f'{name} {verb}')
    elif name in BARE_PUBLISHERS:
        if not {'--help', '--version'} & set(args) and not rehearsal(name, args):
            real(ctx, name)
    elif name == 'yarn':
        if 'publish' in own_words(name, args) and not is_dry(args, name):
            real(ctx, 'yarn publish')
    elif name in ('docker', 'podman'):
        if 'push' in verb_words(args, 2) or ({'buildx', 'build'} & set(verb_words(args, 1)) and '--push' in args):
            real(ctx, f'{name} push')
    elif name in CLOUD:
        cloud(name, args, ctx)
    elif name == 'gh':
        gh(args, ctx)
    if name == 'dd':
        for a in args:
            if a.startswith('of='):
                adr_target(a[3:], ctx)
                wrote(a[3:], ctx)
    elif name == 'touch':
        for a in args:
            wrote(a, ctx, typed=True)
    elif name in WRITERS_ALL or (name in ('sed', 'perl') and in_place(args)):
        for j, a in enumerate(args):
            adr_target(a, ctx, tree=name == 'rm' or (name == 'mv' and j < len(args) - 1))
            if name == 'tee' and not a.startswith('-'):
                wrote(a, ctx)
        if name == 'mv':
            into(args, ctx)
    elif name in WRITERS_LAST and args:
        adr_target(args[-1], ctx)
        into(args, ctx, name)
        if name == 'rsync':   # --remove-source-files deletes the sources, and its options can name a file to write
            names_adr(args, ctx)
            for j, a in enumerate(args):   # a backup folder may take a file of an ADR's name
                if lopt(a, '--backup-dir'):
                    adr_target(a.split('=', 1)[1] if '=' in a else (args[j + 1] if j + 1 < len(args) else ''), ctx,
                               tree=True)
            if any(lopt(a, '--remove-source-files', '--remove-sent-files') for a in args):
                for a in args[:-1]:
                    if not a.startswith('-'):
                        adr_target(a, ctx, tree=True)


def full_path(path, ctx, base=None):
    return os.path.normpath(os.path.join(base or ctx.cwd, os.path.expanduser(unmark(expand(path, ctx.cwd)))))


def wrote(path, ctx, typed=False):
    """Notes a file the command writes, for a commit later in it. typed: its text stands in the command itself."""
    if path:
        ctx.blind = ctx.blind or '$' in expand(path, ctx.cwd)
        (ctx.literal if typed else ctx.written).append(full_path(path, ctx))


def into(args, ctx, name='mv'):
    """cp, mv, ln, install and rsync into a folder (the last word, or -t): the file each source lands on. A recursive
    cp or rsync merges a folder into what is there, so the landed folder is searched; a source ending in / lands its
    contents in the folder itself."""
    recursive = name in ('cp', 'rsync') and any(
        lopt(a, '--recursive', '--archive') or (short(a) and any(ch in a for ch in 'Rra')) for a in args)
    folder, sources, j = None, [], 0
    while j < len(args):
        a = args[j]
        if a in ('-t', '--target-directory') and j + 1 < len(args):
            folder, j = args[j + 1], j + 2
            continue
        if a.startswith('--target-directory='):
            folder = a.split('=', 1)[1]
        elif not a.startswith('-'):
            sources.append(a)
        j += 1
    if folder is None and len(sources) > 1:
        folder, sources = sources[-1], sources[:-1]
    if folder and os.path.isdir(full_path(folder, ctx)):
        for src in sources:
            if recursive and src.endswith('/'):
                adr_target(folder, ctx, tree=True)
                wrote(folder, ctx)
            else:
                landed = os.path.join(folder, os.path.basename(src.rstrip('/')))
                adr_target(landed, ctx, tree=recursive)
                wrote(landed, ctx)
    elif folder:
        wrote(folder, ctx)


# ---- git

def short(arg):
    return arg.startswith('-') and not arg.startswith('--') and len(arg) > 1


def lopt(arg, *names):
    """A long option as git reads it: any prefix of one of the names, with or without =value."""
    arg = arg.split('=', 1)[0]
    return len(arg) > 2 and arg.startswith('--') and any(n.startswith(arg) for n in names)


def expand(path, cwd):
    """The working folder and home spelled as variables, which the shell would fill in."""
    path = path.replace('$(pwd)', cwd)
    path = re.sub(r'\$(?:\{PWD\}|PWD)(?=[/\'"\s]|$)', lambda _: cwd, path)   # not $PWD[2] or $PWD:h (zsh)
    path = re.sub(r'^~\+(?=/|$)', lambda _: cwd, path)   # ~+ is the working folder
    return re.sub(r'\$(?:\{HOME\}|HOME)(?=[/\'"\s]|$)', '~', path)


def magic(p):
    """A pathspec's magic words and the path after them."""
    if not p.startswith(':'):
        return set(), p
    m = re.match(r':\(([^)]*)\)(.*)$', p, re.S)
    if m:
        return {w.strip().lower() for w in m.group(1).split(',')}, m.group(2)
    m = re.match(r':([/!^]*):?(.*)$', p, re.S)
    words = {'top' if c == '/' else 'exclude' for c in m.group(1)}
    return words, m.group(2)


def wide(p, base):
    """Whether a pathspec covers the whole tree or the folder the command runs in (or above it)."""
    if p in SWEEP_PATHS:
        return True
    words, rest = magic(expand(p, base))
    if 'exclude' in words:
        return False
    bare = re.sub(r'\[[^\]]*\]?|[*?]', '', rest)
    if not bare.strip('/') or os.path.normpath(bare) in ('.', '/'):
        return True   # empty, '.', or wildcards only (*, ?, [...])
    bare = rest.replace('*', '')
    if 'top' in words:
        return False
    full = os.path.normpath(os.path.join(base, os.path.expanduser(bare)))
    return full == base or base.startswith(full.rstrip(os.sep) + os.sep)


def sweeping(paths, base):
    excluded = [p for p in paths if 'exclude' in magic(p)[0]]
    return any(wide(p, base) for p in paths) or (excluded and len(excluded) == len(paths))


GIT_OUTWARD_VERBS = {'subtree': {'push'}, 'lfs': {'push'}, 'p4': {'submit'}, 'svn': {'dcommit', 'branch', 'tag'}}


# Config keys whose value git runs as a shell command (or a program it starts).
GIT_RUN_KEYS = re.compile(r'core\.(?:editor|pager|sshcommand|askpass|fsmonitor|alternaterefscommand)|sequence\.editor|'
                          r'pager\..+|diff\.external|diff\..+\.(?:textconv|command)|merge\..+\.driver|'
                          r'filter\..+\.(?:clean|smudge|process)|credential(?:\..+)?\.helper|gpg(?:\..+)?\.program|'
                          r'interactive\.difffilter|trailer\..+\.(?:command|cmd)|gpg\.ssh\.defaultkeycommand|core\.gitproxy|'
                          r'submodule\..+\.update|sendemail\..+|remote\..+\.(?:receivepack|uploadpack)|'
                          r'uploadpack\.packobjectshook|(?:diff|merge)tool\..+\.cmd|web\.browser|browser\..+\.cmd')
# Per verb: its options that take a command (git reads any long option prefix), and its short letter for one.
GIT_RUN_OPTS = {'rebase': ({'--exec'}, 'x'), 'difftool': ({'--extcmd'}, 'x'), 'clone': ({'--upload-pack'}, 'u'),
                'ls-remote': ({'--upload-pack'}, 'u'), 'fetch': ({'--upload-pack'}, ''), 'pull': ({'--upload-pack'}, ''),
                'archive': ({'--exec'}, ''), 'push': ({'--receive-pack', '--exec'}, ''),
                'filter-branch': ({'--tree-filter', '--index-filter', '--msg-filter', '--env-filter', '--commit-filter',
                                   '--parent-filter', '--tag-name-filter'}, '')}


def git_shell_strings(sub, rest):
    """The strings a git verb hands to a shell: rebase and difftool -x, options that take a command, submodule foreach
    and bisect run (their words joined, as git joins them)."""
    out, (opts, letters) = [], GIT_RUN_OPTS.get(sub, (set(), ''))
    for j, a in enumerate(rest):
        if a == '--':
            break
        nxt = rest[j + 1] if j + 1 < len(rest) else ''
        if lopt(a, *opts):
            out.append(a.split('=', 1)[1] if '=' in a else nxt)
        elif letters and short(a):
            for pos, ch in enumerate(a[1:], 1):
                if ch in letters:
                    out.append(a[pos + 1:] or nxt)
                    break
    words = [a for a in rest if not a.startswith('-')]
    if sub == 'submodule' and 'foreach' in words:
        after = rest[rest.index('foreach') + 1:]
        while after and after[0].startswith('-'):
            after = after[1:]
        out.append(' '.join(after))
    if sub == 'bisect' and words[:1] == ['run']:
        out.append(' '.join(requote(r) for r in rest[rest.index('run') + 1:]))
    return [o for o in out if o]


def dry_run(rest, valued):
    """Whether a git verb only shows what it would do: -n or --dry-run, the last word winning, read letter by letter
    up to a letter that takes a value (valued) and up to --."""
    dry = skip = False
    rest = rest[:rest.index('--')] if '--' in rest else rest
    for a, after in zip(rest, [*rest[1:], '']):
        if skip:   # the value of the option before
            skip = False
        elif lopt(a, '--dry-run', '--no-dry-run'):
            dry = not lopt(a, '--no-dry-run') and (a.partition('=')[2] or after).lower() not in FALSE
        elif short(a):
            letters = re.match(f'[^{valued}]*', a[1:]).group()
            dry, skip = dry or 'n' in letters, len(letters) == len(a) - 2
        else:
            skip = '=' not in a and lopt(a, '--exclude', '--repo', '--push-option', '--receive-pack', '--exec')
    return dry


def git(args, ctx, depth=0):
    if depth > MAX_DEPTH:
        raise Unreadable('nested too deep')
    globals_, aliases, i = [], {}, 0
    while i < len(args) and args[i].startswith('-'):
        a = args[i]
        if a[:2] in ('-C', '-c') and len(a) > 2:   # glued value
            args = [*args[:i], a[:2], a[2:], *args[i + 1:]]
            a = args[i]
        elif a.startswith('--') and '=' in a and a.split('=', 1)[0] in GIT_VALUED:
            args = [*args[:i], *a.split('=', 1), *args[i + 1:]]
            a = args[i]
        if a in GIT_VALUED and i + 1 < len(args):
            globals_ += [a, args[i + 1]]
            key = args[i + 1].split('=', 1)[0].lower() if a in ('-c', '--config-env') else ''
            if GIT_RUN_KEYS.fullmatch(key):   # a config value git runs as a shell command
                if a == '--config-env':
                    opaque(ctx, f'git --config-env {key}, a command read from the environment')
                elif '=' in args[i + 1]:
                    analyse_text(args[i + 1].split('=', 1)[1].lstrip('!'), ctx, depth + 1)
            if key == 'help.autocorrect':
                opaque(ctx, f'git {a} help.autocorrect, which runs the verb git guesses from a misspelled one')
            elif key.startswith('alias.') and a == '--config-env':
                opaque(ctx, 'git --config-env alias, an alias read from the environment')
            m = re.match(r'alias\.([^=]+)=(.*)$', args[i + 1], re.I | re.S) if a == '-c' else None
            if m:
                aliases[m.group(1).lower()] = m.group(2)
            i += 2
            continue
        globals_.append(a)
        i += 1
    if i >= len(args):
        return
    sub, rest = args[i].lower(), args[i + 1:]
    sub = 'add' if sub == 'stage' else sub   # git stage is git add
    if any(c in sub for c in '*?[{$'):
        return opaque(ctx, f'the git verb {sub[:40]} holding a wildcard, brace or variable')
    if sub in aliases:   # an alias set in this command
        value = aliases[sub]
        if value.startswith('!'):
            return analyse_text(value[1:] + ' ' + ' '.join(requote(r) for r in rest), ctx, depth + 1)
        try:
            return git([*globals_, *shlex.split(unmark(value)), *rest], ctx, depth + 1)
        except ValueError as e:
            raise Unreadable(str(e))
    for inner in git_shell_strings(sub, rest):   # strings git hands to a shell
        analyse_text(inner, ctx, depth + 1)
    shown = 'git ' + ' '.join([sub, *rest])[:60]
    if ctx.lost and (sub in ('add', 'commit', 'commit-tree') or any(lopt(a, '--continue') for a in rest)):
        ctx.deny.append(f'`{shown}`: an earlier cd in this command goes to a folder the hook could not tell, so it '
                        'could not read what this would stage or commit, and it is refused. cd to a plain path, and run '
                        'this as its own command.')
        return
    base, rooted = ctx.cwd, not ctx.lost
    for j, g in enumerate(globals_):
        if g == '-C' and j + 1 < len(globals_):
            to = os.path.expanduser(unmark(expand(globals_[j + 1], ctx.cwd)))
            base = os.path.normpath(os.path.join(base, to))
            rooted = rooted or os.path.isabs(to)
    env = {**ctx.env, **ctx.cmd_env}
    if sub not in GIT_READ_ONLY:
        names_adr(rest, ctx, base if rooted else None)
    if sub == 'grep' and any(lopt(a, '--open-files-in-pager') or (short(a) and 'O' in a and a[1] not in 'efABC')
                             for a in rest):
        opaque(ctx, 'git grep -O, which runs a pager program on the files')
    for j, a in enumerate(rest):   # diff, show and log write a file with --output
        if lopt(a, '--output'):
            adr_target(a.split('=', 1)[1] if '=' in a else (rest[j + 1] if j + 1 < len(rest) else ''), ctx,
                       base=base if rooted else None)
    if sub in ('add', 'commit', 'commit-tree') or any(lopt(a, '--continue') for a in rest):
        for g in globals_:
            if g in ('--git-dir', '--work-tree') or g.startswith(('--git-dir=', '--work-tree=')):
                opaque(ctx, f'a git relocation ({g.split("=", 1)[0]} on git {sub})')

    def sweep(what=None):
        ctx.deny.append(f'`{what or shown}`' + SWEEP_REASON)

    named_new = ('-b', '-B', '-c', '-C') if sub in ('checkout', 'switch') else ()   # git checkout -b "$NAME"
    built = next((a for j, a in enumerate(rest) if '$' in expand(a, base) and
                  not (j and rest[j - 1] in named_new)), None) if sub in GIT_SWEEPERS else None
    if built:   # a . or --hard could hide in it
        opaque(ctx, f'git {sub} {re.sub(chr(6), "", built)[:40]}, a word built when it runs')

    if sub == 'reset' and any(lopt(a, '--hard') for a in rest):
        return sweep()
    if sub == 'checkout':
        named = rest[rest.index('--') + 1:] if '--' in rest else [a for a in rest if not a.startswith('-')]
        if any(lopt(a, '--force') or (short(a) and 'f' in a.split('b')[0].split('B')[0]) for a in rest) \
                or any(wide(a, base) for a in rest if not a.startswith('-')) or sweeping(named, base):
            return sweep()
    if sub == 'switch' and any(lopt(a, '--force', '--discard-changes') or
                               (short(a) and 'f' in a.split('c')[0].split('C')[0]) for a in rest):
        return sweep()
    if sub == 'restore':
        paths, j = [], 0
        while j < len(rest):
            a = rest[j]
            if a in ('-s', '--source'):
                j += 2
                continue
            if a == '--':
                paths += rest[j + 1:]
                break
            if not a.startswith('-') or a.startswith('--pathspec-from-file'):
                paths.append(a)
            j += 1
        if not paths or sweeping(paths, base):
            return sweep()
    if sub == 'stash':
        verb = next((a for a in rest if a == '--' or not a.startswith('-')), None)
        if verb not in ('list', 'show'):
            return sweep()
    if sub == 'clean':
        if dry_run(rest, 'e'):
            return
        return sweep()
    flag = lambda long, letter: any(lopt(a, long) or (short(a) and letter in a) for a in rest)
    if sub == 'checkout-index' and flag('--force', 'f'):
        named = rest[rest.index('--') + 1:] if '--' in rest else [a for a in rest if not a.startswith('-')]
        if sweeping(named, base):
            return sweep()
    if (sub == 'checkout-index' and flag('--all', 'a') and flag('--force', 'f')) or \
            (sub == 'read-tree' and any(lopt(a, '--reset') for a in rest) and flag('-u', 'u')):
        return sweep()
    if sub == 'worktree' and next((a for a in rest if not a.startswith('-')), None) == 'add':
        ctx.deny.append('`git worktree add`: this harness uses no worktrees, so it is refused at every level. Work in '
                        'the one copy and stage named paths only. The user can run it themselves if they want it.')
        return
    if sub in ('add', 'push') and dry_run(rest, 'o' if sub == 'push' else 'U'):
        return
    if sub == 'add':
        paths, ended, force = [], False, False
        for a in rest:
            if not ended and lopt(a, '--pathspec-from-file'):
                opaque(ctx, f'git add {a.split("=", 1)[0]}, a pathspec read from a file')
            if not ended and (lopt(a, '--force') or (short(a) and 'f' in a)):
                force = True
            if not ended and a == '--':
                ended = True
            elif not ended and (a in ('-A', '--all', '-u', '--update', '--no-ignore-removal') or
                                (short(a) and ('A' in a or 'u' in a))):
                return sweep()
            elif not ended and lopt(a, '--all', '--update', '--no-ignore-removal'):
                return sweep()
            elif ended or not a.startswith('-'):
                paths.append(a)
        if sweeping(paths, base):
            return sweep()
        ctx.added += [(ctx.cwd, globals_, p, force) for p in paths]
    if sub == 'commit':
        paths, j = [], 0
        valued_long = ('--message', '--file', '--author', '--date', '--template', '--reuse-message', '--reedit-message',
                       '--fixup', '--squash', '--cleanup', '--trailer', '--pathspec-from-file')
        while j < len(rest):
            a = rest[j]
            if a == '--':
                paths += rest[j + 1:]
                break
            if lopt(a, '--all'):
                return sweep()
            if lopt(a, '--pathspec-from-file'):
                opaque(ctx, f'git commit {a.split("=", 1)[0]}, a pathspec read from a file')
                j += 1 if '=' in a else 2
                continue
            if (short(a) and a[1] == '$') or (a.startswith('--') and '$' in a.split('=', 1)[0]):
                opaque(ctx, 'git commit with an option built when it runs')
            if a.startswith('--'):
                j += 2 if a in valued_long else 1
                continue
            if short(a):
                for pos, ch in enumerate(a[1:], 1):
                    if ch == 'a':
                        return sweep()
                    if ch in 'mFCct':
                        if pos == len(a) - 1:
                            j += 1   # the value is the next word
                        break
                    if ch in 'Su':
                        break
                j += 1
                continue
            paths.append(a)
            j += 1
        if sweeping(paths, base):
            return sweep()
        ctx.commits.append((ctx.cwd, globals_, paths, env))
    if sub == 'commit-tree' or (sub in ('merge', 'rebase', 'cherry-pick', 'revert', 'am') and
                                any(lopt(a, '--continue') for a in rest)):
        ctx.commits.append((ctx.cwd, globals_, [], env))   # commits the index as it stands
    if sub in ('rm', 'checkout', 'restore', 'mv'):   # each writes or removes the named files
        named, j = [], 0
        while j < len(rest):
            if rest[j] in ('-s', '--source'):
                j += 2
                continue
            if not rest[j].startswith('-'):
                named.append(rest[j])
            j += 1
        if sub == 'rm' and sweeping(named, base):
            return sweep()
        if any(a.startswith('--pathspec-from-file') for a in rest):
            opaque(ctx, f'git {sub} --pathspec-from-file, a pathspec')
        for k, p in enumerate(named):
            if p.startswith(':') or any(c in p for c in '*?['):
                opaque(ctx, f'the git pathspec {p[:60]} with magic or a wildcard')
                continue
            adr_target(p, ctx, tree=not (sub == 'mv' and k == len(named) - 1), base=base if rooted else None)
    if sub in GIT_OUTWARD:
        real(ctx, f'git {sub}')
    verb = next((a for a in rest if a in GIT_OUTWARD_VERBS.get(sub, ())), None)   # any word: options take values
    if verb:
        real(ctx, f'git {sub} {verb}')


# ---- other tools

def verb_words(args, levels, marked=False):
    """The plain words that can hold a verb, up to the levels-th word that is surely a verb. A plain word right after
    an option (with no =) may be that option's value or the verb, so it is kept and not counted. Global option values
    so never push the verb out of reach. marked: (word, sure) pairs."""
    out, sure, prev = [], 0, ''
    for a in args:
        if sure >= levels:
            break
        if a.startswith('-') and a != '-':
            prev = a
            continue
        maybe = prev.startswith('-') and '=' not in prev and prev != '--'
        out.append((a, not maybe))
        sure += not maybe
        prev = a
    return out if marked else [w for w, _ in out]


def own_words(name, args):
    """A package manager's words less those it hands to a script: npm test -- --grep publish. ship_words reads those."""
    args = less_filters(name, args)
    end = args.index('--') if '--' in args and name in ('npm', 'pnpm', 'yarn', 'bun') else len(args)
    return args[:end] if any(sure for _, sure in verb_words(args[:end], 1, marked=True)) else args


def to_bucket(args):
    """Whether the words of a copy write to a bucket. Only a local path right after the last bucket reads from one."""
    last = max((j for j, a in enumerate(args) if re.match(r'(?:gs|s3)://', a)), default=None)
    if last is None:
        return any('$' in a for a in args)
    after = args[last + 1:last + 2]
    return not after or (after[0].startswith('-') and after != ['-'])


def cloud(name, args, ctx):
    if rehearsal(name, args):
        return
    words = [a for a in args if not a.startswith('-')][:4]
    if name == 'vercel':
        if args[:1] in (['--help'], ['-h'], ['--version'], ['-v']):
            return
        if not words or words[0].lower() not in VERCEL_LOCAL:
            real(ctx, 'vercel ' + (words[0] if words else 'deploy'))
        elif words[0].lower() in VERCEL_GROUPS and len(words) > 1 and words[1].lower() not in VERCEL_READ:
            real(ctx, f'vercel {words[0]} {words[1]}')
        return
    if name == 'aws':   # aws <service> <verb>
        sure = [w.lower() for w, ok in verb_words([a for a in args if not a.startswith('--no-') and a != '--debug'], 2,
                                                  marked=True) if ok]
        if len(sure) > 1 and sure[0] not in AWS_LOCAL and not AWS_READ.match(sure[1]) and not is_dry(args, name):
            real(ctx, f'aws {sure[0]} {sure[1]}')
        return
    marked = verb_words(args, 4, marked=True)
    words = [w for w, _ in marked]
    if name == 'az' and words[:2] == ['account', 'set']:   # picks the subscription on this machine
        return
    outward = lambda w: any(part in MUTATING or (part == 'run' and name in ('kubectl', 'fly', 'flyctl'))
                            for part in w.lower().split(':'))
    if name == 'firebase' and words[:1] and words[0].startswith('emulators:'):
        return
    if name == 'gcloud' and ('storage', 'rsync') in zip(words, words[1:]):
        if to_bucket(args[args.index('rsync') + 1:]) and not is_dry(args, name):
            real(ctx, 'gcloud storage rsync')
        return
    first = next((k for k, (w, sure) in enumerate(marked) if sure), None)
    if first is not None and (words[first].lower() in CLOUD_LOCAL or (name == 'helm' and words[first] == 'repo')) \
            and not any(outward(w) for w in words[:first]):
        return   # a local group, with no outward verb among the option values before it
    for k, (w, sure) in enumerate(marked):
        more = sure and name in ('gcloud', 'az')
        if more and CLOUD_READ.match(w):
            return   # what follows is a resource's name
        if outward(w) or (more and {w, w.split('-')[0]} & (MUTATING | CLOUD_MORE)) or \
                (name == 'az' and tuple(words[max(k - 1, 0):k + 1]) in AZ_RUNS):
            real(ctx, f'{name} {" ".join(words[:k + 1])}')
            return


GH_GROUPS = {'cs': 'codespace', 'rs': 'ruleset'}
PACKAGE_TOOLS = {'npm', 'pnpm', 'yarn', 'bun', 'docker', 'podman', 'twine', 'cargo', 'gem', 'poetry', 'uv', 'flit',
                 'hatch'}


def gh_words(args):
    return [a for j, a in enumerate(args) if not a.startswith('-') and
            (j == 0 or args[j - 1] not in ('-R', '--repo', '--hostname'))]


def brace_verb(word):
    """Whether a word in a verb slot holds a { outside a {{...}} template and before any =."""
    return '{' in re.sub(r'\{\{[^{}]*\}\}', '', word).split('=', 1)[0]


def gh(args, ctx):
    words = gh_words(args)
    words[:1] = [GH_GROUPS.get(w, w) for w in words[:1]]
    if len(words) >= 2 and words[1] in GH.get(words[0], ()):
        real(ctx, f'gh {words[0]} {words[1]}')
        return
    third = next((w for w in words[2:] if w in GH_THIRD.get(tuple(words[:2]), ())), None)   # past -c x and the like
    if third:
        real(ctx, f'gh {words[0]} {words[1]} {third}')
        return
    if words[:1] == ['api']:
        gh_api(args[args.index('api') + 1:], ctx)


GH_API_VALUED = {'-X': 'method', '--method': 'method', '-f': 'field', '-F': 'field', '--field': 'field',
                 '--raw-field': 'field', '--input': 'input', '-H': '', '--header': '', '-q': '', '--jq': '', '-t': '',
                 '--template': '', '--cache': '', '--hostname': '', '-p': '', '--preview': ''}
GH_API_FLAGS = 'i'   # the short options of gh api (2.73) that take no value


def gh_api(args, ctx):
    """gh api, options read with their values. The endpoint is the first operand; GraphQL only when it is graphql."""
    method, values, given_input, endpoint, j = None, [], False, None, 0
    while j < len(args):
        a = args[j]
        if a.startswith('-') and len(a) > 1 and a != '--':
            if a.startswith('--'):
                key, value = (a.split('=', 1) + [None])[:2]
                opts = [(key, value)]
            else:   # a short cluster, letter by letter: a valued letter takes the rest of the word
                opts, pos = [], 1
                while pos < len(a):
                    key = '-' + a[pos]
                    if key not in GH_API_VALUED and a[pos] not in GH_API_FLAGS:
                        opaque(ctx, f'gh api {key}, an option the hook does not read')
                        break
                    if key in GH_API_VALUED:
                        opts.append((key, a[pos + 1:] or None))
                        break
                    pos += 1
            for key, value in opts:
                kind = GH_API_VALUED.get(key)
                if kind is not None and value is None:
                    value, j = (args[j + 1] if j + 1 < len(args) else ''), j + 1
                if kind == 'method':
                    method = value
                elif kind == 'field':
                    values.append(value)
                elif kind == 'input':
                    given_input = True
        elif a != '--' and endpoint is None:
            endpoint = a
        j += 1
    if endpoint and endpoint.lstrip('/').startswith('$'):   # repos/$O/$R is fine, a whole endpoint in a variable is not
        opaque(ctx, f'gh api {endpoint[:40]}, an endpoint built when it runs')
    if endpoint == 'graphql':   # a read only when the query is on the command line and is no mutation
        query = [v.split('=', 1)[1] for v in values if v.startswith('query=')]
        if not query or given_input or any('=' in v and v.split('=', 1)[1].startswith('@') for v in values) or \
                any('$' in v for v in values) or any('mutation' in a.lower() for a in args) or \
                (method and method.upper() != 'POST' and method.upper() != 'GET'):
            real(ctx, 'gh api graphql')
        return
    if method is None and (values or given_input):
        method = 'POST'
    if method and method.upper() not in ('GET', 'HEAD'):
        real(ctx, f'gh api {method.upper()}')


def mcp(tool):
    """Whether an MCP tool is outward, by the words of its server's and its own name."""
    split = lambda text: re.findall(r'[a-z0-9]+', re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', text).lower())
    parts = tool.split('__')
    server, words = (parts[1], split('__'.join(parts[2:]))) if len(parts) > 2 else ('', split(tool))
    place = '_'.join(split(server))
    if 'artifact' in place:
        return bool(ARTIFACT_OUTWARD & set(words))
    if any(s in place for s in MCP_BROWSERS):
        return False
    mail_draft = 'draft' in words and (any(s in place for s in MCP_MAIL) or {'mail', 'email'} & set(words))
    if MCP_OUTWARD.isdisjoint(words) and (mail_draft or any(s in place for s in MCP_PRIVATE)):
        return False
    if any(s in place for s in MCP_PRIVATE):
        return True
    if '__'.join(parts[2:]) in MCP_LOOKUPS:
        return False
    while words and words[0] in split(server):   # notion-get-comments, slack_list_channels
        words = words[1:]
    if any(w in MCP_VERBS or (before in MCP_JOINERS and w in MCP_CHANGES) for before, w in zip(words, words[1:])):
        return True
    # the verb comes first (get_deployment), or last with no changing word (feature-flag-get-all)
    return not (words[:1] and words[0] in MCP_READ or (MCP_READ & set(words) and MCP_CHANGES.isdisjoint(words)))


def invariant_adr(full):
    """Whether a real path is an ADR marked Invariant: yes. Folder names are compared case-blind, as on macOS."""
    if not os.path.isfile(full):
        return False
    parts = full.lower().split(os.sep)
    if not any(parts[k] == 'decisions' and parts[k - 1] == 'docs' for k in range(1, len(parts) - 1)):
        return False
    with open(full, errors='replace') as f:
        head = ''.join(f.readline() for _ in range(10))
    return bool(INVARIANT.search(head))


def adr_under(folder, patterns=()):
    """Whether an invariant ADR sits anywhere in a folder (VENDORED folders aside), with a file or folder name on its way
    that matches a pattern when there are any: True, False, or None when the
    look reached TREE_DIRS folders or could not read one, which surfaces."""
    def named(path):
        parts = os.path.join(os.path.basename(folder), os.path.relpath(path, folder)).lower().split(os.sep)
        return not patterns or any(fnmatch.fnmatchcase(part, p) for part in parts for p in patterns)
    if os.path.basename(folder) in VENDORED:
        return False
    seen, failed = 0, []
    for d, dirs, names in os.walk(folder, onerror=failed.append):
        seen += 1
        if seen > TREE_DIRS:
            return None
        if 'decisions' in d.lower() and any(
                invariant_adr(os.path.join(d, n)) and named(os.path.join(d, n)) for n in names):
            return True
        dirs[:] = [x for x in dirs if x not in VENDORED]
    return None if failed else False


def adr_target(path, ctx, tree=False, base=None):
    """Surfaces a write to an invariant ADR, read through symlinks, $PWD and globs. tree: a folder counts too."""
    if not isinstance(path, str) or not path:
        return
    if '\x00' in path:
        raise Unreadable('a path holds a NUL byte')
    numbered = re.search(r'(?:^|/)\d{3,4}(?:-[^/]*)?\.md$', path)   # named like an ADR
    numbered = numbered or (tree and re.search(r'(?:^|/)docs/?$', path))   # or the folder that holds them
    if ctx.lost and not base and not os.path.isabs(os.path.expanduser(expand(path, ctx.cwd))):
        if ctx.adr or numbered:
            ctx.deny.append(f'A write to {path[:80]} after a cd to a folder the hook could not tell might reach an '
                            'invariant ADR, so it is refused. cd to a plain path, or use an absolute path, and run this '
                            'as its own command.')
        return
    base = base or ctx.cwd
    path = os.path.join(base, os.path.expanduser(expand(path, ctx.cwd)))
    if '$' in path:
        if ctx.adr or numbered or re.search(r'\$\{?(?:PWD|HOME)\b', path):
            opaque(ctx, f'a write to {path[-60:]}, a path holding a variable that may reach an invariant ADR')
        return
    try:
        spelled = [unmark(p) for p in brace_words(path)]
    except Unreadable:
        opaque(ctx, f'the brace expansion in {path[-60:]}, a path checked for an ADR')
        return
    for p in (q for one in spelled for q in (glob.glob(one) if any(c in one for c in '*?[') else [one])):
        full = os.path.realpath(p)
        found = invariant_adr(full) or (adr_under(full) if tree and os.path.isdir(full) else False)
        if found:
            real(ctx, f'a change to the invariant ADR {os.path.basename(full)}')
            return
        if found is None:
            opaque(ctx, f'a delete of {path[-60:]}, a folder too big to search for an invariant ADR')
            return



# ---- secrets

def secret_hits(text):
    """Labels of the patterns found, also with NUL bytes taken out, so a UTF-16 or UTF-32 file is read too."""
    texts = [text, text.replace('\x00', '')] if '\x00' in text else [text]
    return sorted({label for label, pattern in SECRETS for t in texts if pattern.search(t)})


def git_run(cwd, globals_, args, git_env=None):
    keep, i = [], 0
    while i < len(globals_):   # only the options that pick the repo
        if globals_[i] in ('-C', '--git-dir', '--work-tree') and i + 1 < len(globals_):
            keep += globals_[i:i + 2]
            i += 2
            continue
        if globals_[i].startswith(('--git-dir=', '--work-tree=')):
            keep.append(globals_[i])
        i += 1
    safe = ['-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'diff.external=']
    env = dict(os.environ, **(git_env or {}), GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0', GIT_NO_LAZY_FETCH='1')
    try:
        # bytes, decoded by hand: text mode would turn a \r in file content into a line break
        r = subprocess.run(['git', *safe, *keep, *args], cwd=cwd, capture_output=True, timeout=GIT_TIMEOUT,
                           stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unreadable(f'git: {e}')
    if r.returncode != 0:
        raise Unreadable('git: ' + (r.stderr.decode('utf-8', 'replace').strip().splitlines() or ['failed'])[-1][:200])
    return r.stdout.decode('utf-8', 'replace')


def read_paths(cwd, globals_, path, git_env=None, ignored=False, commit=False):
    """The text of a named path as git resolves it (globs, pathspec magic, a folder). ignored: git add -f, so files
    .gitignore names are listed too. commit: git commit <path>, which also takes the working copy of a file that is out
    of the index but still on disk, ignored or not. A path that still holds a variable or matches nothing raises
    Unreadable; past SCAN_FILES files or SCAN_BYTES bytes it raises TooBig."""
    path = os.path.expanduser(expand(path, cwd))
    if '$' in path:
        raise Unreadable(f'the path {path[:80]} holds a variable')
    path = unmark(path)
    listed = git_run(cwd, globals_, ['ls-files', '-z', '--full-name', '--cached', '--others',
                                     *([] if ignored else ['--exclude-standard']), '--', path], git_env)
    rels = [r for r in listed.split('\0') if r]
    if commit or not rels:
        removed = git_run(cwd, globals_, ['diff', '--cached', '--name-only', '-z', '--no-relative', '--no-renames',
                                          '--no-ext-diff', '--diff-filter=D', '--', path], git_env)
        rels += [r for r in removed.split('\0') if r]
    if not rels:
        raise Unreadable(f'the path {path[:80]} matches no file git knows')
    top = git_run(cwd, globals_, ['rev-parse', '--show-toplevel'], git_env).strip()
    rels = [r for r in dict.fromkeys(rels) if os.path.isfile(os.path.join(top, r))]   # one gone from disk has no text
    if len(rels) > SCAN_FILES:
        raise TooBig(f'{path[:80]} holds more than {SCAN_FILES} files')
    out, total = [], 0
    for rel in rels:
        with open(os.path.join(top, rel), 'rb') as fh:
            data = fh.read(SCAN_BYTES - total + 1)
        total += len(data)
        if total > SCAN_BYTES:
            raise TooBig(f'{path[:80]} holds more than {SCAN_BYTES} bytes')
        out.append(data.decode('utf-8', 'replace'))
    return '\n'.join(out)


def added_lines(diff):
    """The added lines of a unified diff. Only the lines from a `diff --git` to the first @@ are headers, so an added
    line that starts with ++ (shown as +++) is content. Lines end at \\n only, as git writes them, so a form feed or CR
    in file content cannot start a forged header."""
    out, header = [], False
    for line in diff.split('\n'):
        if line.startswith('diff --git '):
            header = True
        elif line.startswith('@@'):
            header = False
        elif not header and line.startswith('+'):
            out.append(line[1:])
    return '\n'.join(out)


def scan_commits(ctx):
    if ctx.blind:
        ctx.deny.append('`git commit`: the same command writes a file whose path the hook cannot tell, so what it would '
                        'commit cannot be scanned. Run the commit on its own, as a separate command.')
        return
    for cwd, globals_, paths, env in ctx.commits:
        try:
            # --no-relative: diff.relative would drop staged files outside the cwd from the scan
            diff = git_run(cwd, globals_, ['diff', '--cached', '--text', '--no-color', '--no-ext-diff', '--no-textconv',
                                           '--no-relative', '--no-renames', '-U0'], env)
            text = added_lines(diff) + '\n' + ctx.text   # the message, and any file text typed in the command
            for c, g, p, f in [(cwd, globals_, p, False) for p in paths] + ctx.added:
                full = c
                for j, option in enumerate(g):
                    full = full_path(g[j + 1], ctx, full) if option == '-C' else full
                full = full_path(p, ctx, full)
                if any(w == full or w.startswith(full + os.sep) for w in ctx.written):
                    raise Unreadable(f'an earlier step of the same command writes {p[:80]}')
                if full not in ctx.literal or os.path.exists(full):
                    text += '\n' + read_paths(c, g, p, env, f, p in paths)
        except TooBig as e:
            opaque(ctx, f'a commit too big to scan for secrets ({str(e)[:120]})')
            continue
        except (Unreadable, OSError) as e:
            ctx.deny.append(f'`git commit`: could not read what it would commit ({str(e)[:200]}), so it is refused. '
                            'Run the commit as its own command, once the files it names are there, with their paths '
                            'written out.')
            continue
        hits = secret_hits(text)
        if hits:
            ctx.deny.append(f'`git commit`: what it would commit looks like it holds a secret ({", ".join(hits)}). '
                            'Remove it, keep it in an ignored file or the environment, and commit again. Refused at '
                            'every level.')


# ---- the hook

def level_blocks(hook):
    """Whether surface effects are refused (hands off or unattended) rather than asked about."""
    import burst, handslevel
    return burst.unattended() or handslevel.hands_off(hook.get('session_id'))


def quick_on(hook):
    """Whether /quick is on in this chat. Any failure means it is not."""
    try:
        import route
        return os.path.exists(route.quick_mark(hook))
    except Exception:
        return False


def refused_before(hook, text):
    """Whether this agent was refused much the same unreadable command before. It notes this one too. A command is kept
    as the 40 lowest hashes of its words, so no text is stored. Two are the same step when half of all their words match."""
    who = f'{hook.get("session_id")}/{hook.get("agent_id") or "main"}'
    words = set(sorted({zlib.crc32(w.encode('utf-8', 'replace')) for w in re.findall(r'\w+', text)})[:40])
    try:
        import usage
        path, lines = os.path.join(usage.STATE, 'unread.jsonl'), []
        os.makedirs(usage.STATE, exist_ok=True)
        with open(path, 'a+b') as f:
            f.seek(0)
            lines = f.read().split(b'\n')
            f.write(json.dumps([who, sorted(words)]).encode() + b'\n')
        if os.path.getsize(path) > UNREAD_BYTES:
            with open(path, 'rb') as f:
                f.seek(-UNREAD_BYTES // 2, os.SEEK_END)
                kept = f.read().split(b'\n', 1)[-1]
            with open(path, 'wb') as f:
                f.write(kept)
        for line in lines:
            if line.startswith(f'[{json.dumps(who)},'.encode()):
                old = set(json.loads(line)[1])
                if len(old & words) * 2 >= len(old | words):
                    return True
    except Exception:   # the record only picks the wording
        pass
    return False


def carry_on(hook, text, unread):
    """What an agent is told about a command refused because the hook could not read it."""
    if refused_before(hook, text):
        return STOP_TRYING + NOT_HIDDEN
    advice = dict.fromkeys(next(a for pattern, a in ADVICE if pattern.search(what)) for what in unread)
    return ' Carry on: ' + '. Also '.join(advice) + '.' + NOT_HIDDEN


def analyse(hook):
    tool, args = hook['tool_name'], hook.get('tool_input')
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise Unreadable('tool_input is not an object')
    cwd = hook.get('cwd') or os.getcwd()
    if not isinstance(cwd, str):
        raise Unreadable('cwd is not a string')
    ctx = Ctx(cwd, str(args.get('command') if tool in COMMANDS else args))
    if tool in COMMANDS:
        command = args.get('command')
        if command is None:
            return ctx
        if not isinstance(command, str):
            raise Unreadable('command is not a string')
        try:
            analyse_text(command, ctx)
        except Unreadable:   # a text the hook cannot split
            if GUARDED_TEXT.search(command) or SHIPS.search(command) or DB_TASK.search(command) or 'decision' in cwd.lower() or \
                    any(all(w in command for w in entry) for entry in FORCED):
                raise
        if ctx.commits and not ctx.deny:
            scan_commits(ctx)
    elif tool in EDITS:
        path = args.get('notebook_path') if tool == 'NotebookEdit' else args.get('file_path')
        adr_target(mark(path) if isinstance(path, str) else path, ctx)
    elif tool.startswith('mcp__') and mcp(tool):
        real(ctx, f'the outward tool {tool}')
    return ctx


def check(hook):
    """('deny' or 'ask', reason), or None to let the call through. Raises on what it cannot read."""
    if not isinstance(hook, dict) or not isinstance(hook.get('tool_name'), str):
        raise Unreadable('no tool name')
    ctx = analyse(hook)
    if ctx.deny:
        return 'deny', ' '.join(dict.fromkeys(ctx.deny))
    blocked = bool(ctx.surface) and level_blocks(hook)
    real_step = not set(ctx.surface) <= ctx.unread
    if ctx.own and not (blocked and real_step):
        return 'deny', f'This did not run: `{"`, `".join(dict.fromkeys(ctx.own))}` sits inside {IN_COMPOUND}'
    if ctx.surface:
        effects = ', '.join(unmark(e) for e in dict.fromkeys(ctx.surface))
        if not real_step:
            if blocked or hook.get('agent_id') or quick_on(hook):
                return 'deny', f'This did not run, because the hook could not read it ({effects}).' + \
                    carry_on(hook, ctx.text, ctx.surface)
            return 'ask', f'The hook could not read this ({effects}), so it needs the user\'s yes.' + CARRY_ON
        if blocked:
            return 'deny', f'Always surface effect ({effects}).' + WAITS
        return 'ask', f'Always surface effect ({effects}): it needs the user\'s yes.'
    return None


def main():
    hook = None
    try:
        hook = json.loads(sys.stdin.read())
        got = check(hook)
    except Exception as e:   # fail closed: the call is refused when it cannot be read
        told = CARRY_ON
        if isinstance(hook, dict) and (hook.get('agent_id') or quick_on(hook)):
            told = (STOP_TRYING if refused_before(hook, str(hook.get('tool_input'))) else CARRY_ON) + NOT_HIDDEN
        print(f'invariants hook: could not check this call ({type(e).__name__}: {str(e)[:200]}), so it is refused.' + told,
              file=sys.stderr)
        sys.exit(2)
    if got:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': got[0],
                                                 'permissionDecisionReason': got[1]}}))
    sys.exit(0)


if __name__ == '__main__':
    main()
