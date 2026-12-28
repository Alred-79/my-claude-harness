#!/usr/bin/env python3
"""PreToolUse hook for the invariants, main chat and subagents alike. It fails closed.

Every level: refuses sweeping git (reset --hard, checkout ., stash, clean, add -A, commit -a and the like), git worktree
add, and a git commit whose staged diff or named paths hold a known secret pattern.
Always surface effects (push, publish, deploy, billable cloud creates, outward gh and MCP calls, edits of an ADR marked
`Invariant: yes`): asks the user under hands on, refuses under hands off or in an unattended run.

The structural gate runs first, on the raw text. If a guarded word appears anywhere in it (git push, reset, checkout,
restore, stash, clean, add, commit, switch, worktree, send-email, gh, curl, wget, rm, publish and deploy words, or a
decisions/ path) and the command is not one simple command, the call is an always surface step. One simple command has
none of | ; & newline $( backtick < > ( ) { } $' ~+ ~- and no line continuation, and its first word is not a precommand,
wrapper, shell, interpreter, VAR=value or a name built when it runs. The one exception is a leading
`cd <literal absolute path> &&` before one simple command. The message names the guarded word and the reason, and tells
the model to run each guarded step as its own single simple command, with a commit message given as -m "plain text" or
-F <file>. A sweep or secret the parser below finds still denies at every level.

It reads the command as the shell would split it, following a plain bash -c STRING, $(...), backticks, subshells, sudo,
env and VAR=val prefixes, git -c alias.<name> set in the same command, and GIT_DIR and export for the secret scan. It
skips quoted text, here-documents and comments, so a message that only mentions a command passes, but reads the $(...)
and backticks of an unquoted here-document. A commit path git cannot resolve, and a commit or relative write after a cd
it cannot follow, are refused. It reads an ADR path through symlinks and without regard to case.
Forms it does not read are always surface steps, named in the message (fail closed, since parsing them failed review
after review): text fed into a shell or interpreter (pipe, <, <<, <<<, <(...), >(...)), eval, a shell with c in any
other option group or --command, package runners (npx, bunx, pnpx, npm/pnpm/yarn/bun exec, x, dlx), pushd, popd, cd -,
find -exec/-execdir/-ok/-okdir/-delete/-fprint/-fls, a git pathspec with magic, a wildcard or --pathspec-from-file on a
path checked for an ADR, a folder delete too big to search, any GIT_* assignment, -C/--git-dir/--work-tree on git add
or commit, a launcher option it does not know, wrappers that run a string (watch, script, su, ssh, parallel and more),
xargs feeding a shell or checked command, and a single word command string. It still reads them as best it can, so a
sweep or secret inside is still refused.
A $ outside single quotes (plain $PWD and $HOME aside, not $PWD[2] or $PWD:h) makes a command not simple when it holds
a guarded word, a word the parser reads (git, gh, rm, writers, cloud tools), or a guarded word once quotes, $
expansions and brace expansions are taken out. An unquoted {a,b} or {x..y} in a command holding a parsed word other
than a path only writer (cp, mv, tee and the like, whose paths the ADR check expands) is not simple either. A brace
expansion past 256 words or 4096 steps surfaces, and so does a gh, package or cloud tool verb holding a {. The gate
runs on every command string the parser reads inside another (bash -c, env -S, eval, trap, a ! alias, $(...)). A
write path holding a variable surfaces. Any program or git verb outside a short read only list that names an invariant
ADR (the whole word, after =, a comma, inside code or glued to an option, a glob matched) surfaces, and so does an rsync
source. git stage is git add, -c help.autocorrect and a wildcard or brace in the git verb are not read, and send-pack,
http-push, imap-send, p4 submit, svn dcommit and subtree push surface. git rm and checkout-index -f over the whole tree
are sweeps. git grep -O, rg --pre and --hostname-bin, and less -o, -O and --log-file are not read. The commit scan
ignores diff.relative and renames and reads UTF-16 text.
A command name built from a brace, glob or $ is not read and surfaces, and the gate decodes $'...' and brace expands
every spelling. A nested brace like {ap,{}} counts. Package and cloud verbs are looked for past global option values.
git strings run by a shell (rebase -x, difftool -x, submodule foreach, bisect run, filter-branch filters, upload-pack,
and -c keys such as core.editor, core.pager or diff.external) are read as inner commands. A command past 16 KB holding
a { or a guarded word surfaces before any expansion. $PWD and $HOME are exempt only at a word start and only when the
text never names them bare. A short option cluster naming decisions surfaces, and a word naming an invariant ADR
(a symlink, a name inside docs/decisions) is read past the prefilter. rsync --backup-dir is checked.
Not read: git apply, tar -x, unzip and git checkout-index -f -- <folder> over an ADR, checkout-index --stdin, GNU sed
e, git notes push and other git verbs not listed above.
It matches strings: a script file, an alias or function it cannot see (shell aliases, git config aliases, gh aliases),
git config set in an earlier call (help.autocorrect), a command built with no guarded or parsed word in its text, or a
program that runs commands itself (python -c, make) gets past.
Any error while reading a call exits 2, and the hook is registered with onFailure block.
"""
import glob, json, os, re, shlex, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
MATCHER = '^(Bash|Edit|Write|MultiEdit|NotebookEdit|mcp__.*)$'
EDITS = ('Edit', 'Write', 'MultiEdit', 'NotebookEdit')
GIT_TIMEOUT = 5
MAX_DEPTH = 8
SCAN_FILES, SCAN_BYTES = 2000, 20_000_000

# Words that may run something outward or sweeping. Anything without one passes untouched.
PREFILTER = re.compile(
    r'(?<![\w-])(?:git|npm|pnpm|yarn|bun|twine|cargo|gem|docker|podman|vercel|netlify|fly|flyctl|firebase|wrangler|'
    r'railway|heroku|terraform|tofu|pulumi|cdk|kubectl|helm|aws|gcloud|az|doctl|sam|serverless|sls|eb|gh|poetry|uv|'
    r'flit|hatch|tee|rm|unlink|truncate|mv|shred|cp|ln|install|rsync|sed|perl|dd)(?![\w-])|decisions|>', re.I)
# Forms the hook does not read: a command with one of these words is read so it can be surfaced.
OPAQUE_PRE = re.compile(
    r'(?<![\w-])(?:bash|sh|zsh|dash|ksh|fish|eval|source|npx|bunx|pnpx|pushd|popd|find|watch|script|su|runuser|ssh|'
    r'xargs|parallel|flock|tmux|screen|declare|typeset|local|readonly|trap|nocorrect|repeat|sudo|doas|env|rg|less)'
    r'(?![\w-])|'
    r'(?<![\w-])cd\s+-|GIT_\w*=|(?<![\w-])git-\w|(?:^|[\s;&|(])=\w|'
    r'(?:^|[\s;&|(])\.(?=\s)', re.I)
GLOB_PRE = re.compile(r'[*?[]')   # a glob may name an ADR with no word "decisions" in it
INTERPRETERS = re.compile(r'(?:python[\d.]*|pypy[\d.]*|node|nodejs|perl|ruby|php|lua|osascript|tclsh|pwsh)$', re.I)
INTERP_PRE = re.compile(r'(?<![\w-])(?:python[\d.]*|pypy[\d.]*|node|nodejs|perl|ruby|php|lua|osascript|tclsh|pwsh)'
                        r'(?![\w-])', re.I)
PIPE_INTO = re.compile(r'(?:^|[^|])\|&?\(*$|>\(+$')   # an operator that feeds the next command
RUNNERS = {'npx', 'bunx', 'pnpx'}
RUNNER_VERBS = {'dlx', 'exec', 'x'}
STRING_RUNNERS = {'watch', 'script', 'su', 'runuser', 'ssh', 'parallel', 'flock', 'tmux', 'screen'}
FIND_RUN = {'-exec', '-execdir', '-ok', '-okdir', '-delete', '-fprint', '-fprint0', '-fprintf', '-fls'}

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
WAITS = ' This waits for the user: skip it and list it as waiting, without asking. The user can run it themselves.'

SWEEP_PATHS = {'.', './', ':', ':/', ':/.', '*', ':/*', ':(top)', '..', '../'}
GIT_VALUED = {'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--super-prefix', '--config-env', '--attr-source'}
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh', 'fish'}
# Launchers that run the command after them, with the options of theirs that take a value.
WRAPPERS = {'sudo': 'ughpCDrtUT', 'doas': 'uC', 'env': 'uCS', 'nice': 'n', 'nohup': '', 'time': 'fo', 'command': '',
            'builtin': '', 'exec': 'a', 'stdbuf': 'ioe', 'timeout': 'sk', 'caffeinate': 'wt', 'xargs': 'IinPLdEsa',
            'unbuffer': '', 'noglob': '', 'then': '', 'do': '', 'else': '', 'elif': '', 'if': '', 'while': '',
            'until': '', '!': '', '{': '', 'watch': 'nd', 'npx': 'p', 'bunx': 'p', 'pnpx': 'p', 'coproc': '',
            'parallel': 'jS', 'nocorrect': '', 'repeat': '', '-': '', 'doas': 'uC'}
# Their short options that take no value. Any other letter fails closed.
WRAPPER_FLAGS = {'sudo': 'AbEeHiKklnPSsVv', 'doas': 'nsL', 'env': 'i0v', 'time': 'plhavq', 'command': 'pvV',
                 'exec': 'cl', 'timeout': 'vfp', 'caffeinate': 'dimsu', 'xargs': '0oprtx', 'watch': 'begtxcpwr',
                 'npx': 'yq', 'bunx': '', 'pnpx': '', 'unbuffer': 'p', 'parallel': 'kv'}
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
    'npx': ({'--package', '--call', '--cache', '--registry', '--userconfig', '--prefix', '--workspace'},
            {'--yes', '--no', '--quiet', '--ignore-existing', '--no-install', '--help', '--version', '--workspaces',
             '--include-workspace-root'}),
    'bunx': ({'--package'}, {'--bun', '--silent', '--verbose', '--help'}),
    'pnpx': ({'--package'}, {'--yes', '--silent', '--help'}),
    'parallel': ({'--jobs', '--sshlogin', '--arg-file', '--delimiter', '--colsep', '--joblog', '--results', '--tmpdir',
                  '--workdir', '--timeout', '--retries', '--halt', '--delay', '--tagstring', '--env', '--basefile',
                  '--memfree', '--load', '--max-args', '--max-replace-args', '--nice', '--block'},
                 {'--keep-order', '--dry-run', '--verbose', '--tag', '--pipe', '--null', '--line-buffer', '--group',
                  '--ungroup', '--bar', '--progress', '--eta', '--no-notice', '--will-cite', '--help', '--version',
                  '--xargs', '--quote', '--shuf', '--lb'})}
GIT_ENV = {'GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_COMMON_DIR'}
TREE_DIRS = 2000   # how many folders a folder delete is searched for an invariant ADR; past it, it surfaces
MUTATING = {'deploy', 'publish', 'up', 'apply', 'destroy', 'create', 'delete', 'remove', 'rm', 'launch', 'put', 'upload',
            'scale', 'promote', 'rollback', 'redeploy', 'release', 'set', 'unset', 'add', 'attach', 'detach', 'replace',
            'patch', 'import', 'sync', 'cp', 'mv', 'start', 'stop', 'restart', 'install', 'upgrade', 'uninstall',
            'rollout', 'expose', 'edit', 'annotate', 'label', 'taint', 'drain', 'cordon', 'allocate', 'terminate',
            'purge', 'push', 'update', 'bootstrap', 'mb', 'rb'}
CLOUD = {'vercel', 'netlify', 'fly', 'flyctl', 'firebase', 'wrangler', 'railway', 'heroku', 'terraform', 'tofu', 'pulumi',
         'cdk', 'kubectl', 'helm', 'aws', 'gcloud', 'az', 'doctl', 'sam', 'serverless', 'sls', 'eb'}
CLOUD_LOCAL = {'config', 'configure', 'auth', 'login', 'logout', 'help', 'version', 'components', 'completion',
               'extension', 'plugins', 'plugin', 'emulators', 'dev'}
AWS_PREFIXES = ('create-', 'delete-', 'put-', 'run-', 'terminate-', 'update-', 'start-', 'stop-', 'modify-', 'attach-',
                'detach-', 'register-', 'deregister-', 'deploy', 'publish')
VERCEL_LOCAL = {'dev', 'ls', 'list', 'logs', 'inspect', 'whoami', 'login', 'logout', 'link', 'pull', 'env', 'help',
                'build', 'init', 'switch', 'teams', 'projects', 'project', 'domains', 'dns', 'certs', 'secrets', 'git',
                'integration', 'bisect', 'telemetry'}
# Of these, the ones with sub-verbs are local only for reading verbs (vercel domains buy is a purchase).
VERCEL_GROUPS = {'env', 'teams', 'projects', 'project', 'domains', 'dns', 'certs', 'secrets', 'git', 'integration'}
VERCEL_READ = {'ls', 'list', 'inspect', 'pull', 'help', 'switch'}
PUBLISH = {'npm': {'publish', 'unpublish'}, 'pnpm': {'publish'}, 'bun': {'publish'}, 'twine': {'upload'},
           'cargo': {'publish', 'yank'}, 'gem': {'push', 'yank'}, 'poetry': {'publish'}, 'uv': {'publish'},
           'flit': {'publish'}, 'hatch': {'publish'}}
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
MCP_OUTWARD = {'send', 'post', 'publish', 'deploy', 'delete', 'remove', 'trash', 'share', 'unshare', 'comment', 'reply',
               'forward', 'merge', 'upload', 'invite', 'tweet', 'transfer', 'push', 'redeploy', 'rollback', 'promote',
               'destroy', 'purge', 'revoke', 'submit'}
MCP_CREATE_OUTWARD = {'pull', 'issue', 'release', 'repository', 'repo', 'gist', 'deployment', 'webhook', 'message',
                      'invite', 'event', 'events', 'page', 'pages'}
MCP_SCHEDULED = {'message', 'messages', 'email', 'post', 'tweet', 'send'}   # with schedule: sent later
ARTIFACT_OUTWARD = {'delete', 'remove', 'trash', 'share', 'unshare', 'send', 'post', 'comment'}
WRITERS_ALL = {'tee', 'rm', 'unlink', 'truncate', 'mv', 'shred'}
WRITERS_LAST = {'cp', 'ln', 'install', 'rsync'}
# Programs that only read the files they name. Any other program, or git verb, naming an invariant ADR surfaces.
READ_ONLY = {'cat', 'head', 'tail', 'grep', 'egrep', 'fgrep', 'rg', 'wc', 'ls', 'stat', 'file', 'diff', 'cmp', 'md5',
             'md5sum', 'shasum', 'sha1sum', 'sha256sum', 'cksum', 'realpath', 'readlink', 'basename', 'dirname', 'test',
             '[', 'du', 'nl', 'od', 'hexdump', 'strings', 'echo', 'printf', 'jq', 'cut', 'comm', 'paste', 'join', 'tac',
             'rev', 'bat', 'less', 'more', 'cd'}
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
            ctx.surface.append(f'the short option cluster {w[:60]}, which may name an invariant ADR')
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
    def __init__(self, cwd):
        self.cwd = cwd
        self.deny, self.surface = [], []   # reasons; effect names
        self.added = []                    # paths staged by git add earlier in the same command
        self.commits = []                  # (cwd, git globals, named paths, GIT_* environment)
        self.env = {}                      # GIT_* variables exported earlier in the command
        self.cmd_env = {}                  # GIT_* prefixes of the command being read
        self.lost = False                  # a cd went somewhere the hook cannot tell, so cwd is unknown
        self.via = set()                   # launchers stripped from the command being read
        self.hint = ''                     # told to the model with a surface or deny


def opaque(ctx, what):
    """A form the hook does not read: an always surface step, named."""
    ctx.surface.append(f'{what}, which the hook does not read')


# ---- the structural gate: runs first, on the raw text, before any prefilter or parse

# Words of a guarded step, matched anywhere, case blind, between non word characters (so git-push and $'push' count).
GUARDED = re.compile(
    r'(?<![A-Za-z0-9_])(push|reset|checkout|restore|stash|stage|clean|add|commit|switch|worktree|send-email|gh|curl|wget|rm|'
    r'publish|unpublish|deploy|redeploy|upload|yank|vercel)(?![A-Za-z0-9_])|'
    r'(?<![A-Za-z0-9_-])(decisions)(?=/)|(?<=/)(decisions)(?![A-Za-z0-9_-])', re.I)
NOT_SIMPLE = [('|', 'a pipe'), (';', 'a ;'), ('&', 'an & or &&'), ('\n', 'more than one line'), ('\r', 'a CR'),
              ('$(', 'a $(...)'), ('`', 'a backtick'), ('<', 'a < or here-document'), ('>', 'a redirection'),
              ('(', 'a ('), (')', 'a )'), ('{', 'a {'), ('}', 'a }'), ("$'", "a $'...'"), ('~+', 'a ~+'),
              ('~-', 'a ~-')]
# First words that run what follows them, or a string: a command led by one is never simple.
PRECOMMANDS = {'sudo', 'doas', 'env', 'timeout', 'nice', 'ionice', 'nohup', 'stdbuf', 'xargs', 'time', 'command',
               'builtin', 'exec', 'eval', 'trap', 'nocorrect', 'noglob', 'repeat', 'coproc', 'function', 'source', '.',
               'watch', 'ssh', 'su', 'runuser', 'script', 'parallel', 'flock', 'tmux', 'screen', 'caffeinate',
               'unbuffer', 'chronic', 'setsid', 'chroot', 'nsenter', 'unshare', 'strace', 'ltrace', 'npx', 'bunx',
               'pnpx', 'uvx', 'pipx', 'direnv', 'dotenv', 'if', 'then', 'else', 'elif', 'fi', 'while', 'until', 'for',
               'do', 'done', 'case', 'esac', 'select', '!', '[[', '-', 'alias', 'fc', 'declare', 'typeset', 'local',
               'readonly', 'export', 'let'}
CD_PREFIX = re.compile(r'[ \t]*cd[ \t]+(?:"(/[A-Za-z0-9 /._-]*)"|\'(/[A-Za-z0-9 /._-]*)\'|(/[A-Za-z0-9/._-]*))'
                       r'[ \t]*&&[ \t]*')
GATE_HINT = (' Run each guarded step as its own single simple command, with no pipes, &&, ;, redirections, $ '
             'variables, $( or here-documents, and write a commit message with -m "plain text" or -F <file>.')


def not_simple(text):
    """Why a command is not one simple command, or None. Characters are checked on the raw text, quotes and all."""
    m = CD_PREFIX.match(text)
    if m:   # one exception: cd to a plain absolute path, then one simple command
        text = text[m.end():]
    if '\\\n' in text:
        return 'a \\ line continuation'
    for chars, why in NOT_SIMPLE:
        if chars in text:
            return why
    if unquoted_dollar(text):
        return DOLLAR_WHY
    words = text.split()
    if not words:
        return None
    first = re.sub(r'[\'"\\]', '', words[0])
    name = os.path.basename(first).lower() if first not in ('.', '-') else first
    if name in PRECOMMANDS or name in SHELLS or INTERPRETERS.match(name) or name.startswith('='):
        return f'it starts with {name}, which runs what follows it'
    if re.match(r'[A-Za-z_]\w*=', first):
        return 'it starts with a VAR=value setting'
    if any(c in first for c in '$*?['):
        return 'its command name is built when it runs'
    return None


DOLLAR_WHY = 'a $ variable or expansion'
EXPANSION = r'\$(?:\{[^}]*\}|[A-Za-z_]\w*|[0-9@*#?$!-])'
DEFAULT_WORD = re.compile(r'\$\{[#!]?\w*(?:\[[^]]*\])?:?[-=+?]([^}]*)\}')   # ${x:-word} stands for word when x is unset


# The parser fills these in, only at the start of a word and when a /, a closing quote or the end of the word follows
# (zsh reads $PWD[2] and $PWD:h), and only when the text never names PWD or HOME bare (an assignment, export, read,
# for, declare, printf -v, unset and the like could set them).
KNOWN_VARS = re.compile(r'(?:^|(?<=[\s="\']))\$(?:\{(?:PWD|HOME)\}|(?:PWD|HOME))(?=/|["\']?(?:\s|$))')
SETS_KNOWN = re.compile(r'(?<![$\w])(?<!\$\{)(?:PWD|HOME)(?!\w)')


def unquoted_dollar(text):
    """Whether a $ stands outside single quotes and is not escaped, so the shell expands it. $PWD and $HOME, which the
    parser reads as the folder and home, do not count unless the text may set them."""
    known = KNOWN_VARS if not SETS_KNOWN.search(text) else re.compile(r'(?!)')
    quote, i = None, 0
    while i < len(text):
        c = text[i]
        if quote == "'":
            quote = None if c == "'" else quote
        elif c == '\\':
            i += 1
        elif c == '$' and known.match(text, i):
            i = known.match(text, i).end()
            continue
        elif c == '$':
            return True
        elif c == '"':
            quote = None if quote == '"' else '"'
        elif c == "'" and quote is None:
            quote = "'"
        i += 1
    return False


ANSI_QUOTED = re.compile(r"\$'(?:\\.|[^'\\])*'", re.S)
UNQUOTE = re.compile(r"\$'|[\'\"\\]")


def spellings(text):
    """The raw text, and the words it can stand for once $'...' is decoded, quotes, backslashes and $ expansions are
    taken out (an expansion with a default value left as that value), and each of those brace expanded."""
    decoded = ANSI_QUOTED.sub(lambda m: ansi_c(m.group(0), 2)[0], text)
    out = []
    for t in dict.fromkeys([text, decoded]):
        out += [t, UNQUOTE.sub('', t), UNQUOTE.sub('', re.sub(EXPANSION, '', t)),
                UNQUOTE.sub('', re.sub(EXPANSION, '', DEFAULT_WORD.sub(r'\1', t)))]
    out = list(dict.fromkeys(out))
    if '{' in text:
        out += [' '.join(w for word in t.split() for w in brace_words(word)) for t in out if '{' in t]
    return out


RANGE = re.compile(r'(-?\d+|[A-Za-z])\.\.(-?\d+|[A-Za-z])(?:\.\.-?\d+)?')
GATE_CAP = 16384   # a longer command holding a { or a guarded word surfaces before any expansion
# Parsed words whose brace expansions are only paths, which the ADR check expands itself.
BRACE_PATH_WORDS = {'tee', 'unlink', 'truncate', 'mv', 'shred', 'cp', 'ln', 'install', 'rsync', 'sed', 'perl', 'dd',
                    'decisions'}


def brace_words(word, limit=256, steps=4096):
    """The words a shell brace expansion makes of a word, depth first. Past limit words or steps it raises Unreadable:
    a cut short list could leave out the one spelling that builds a guarded word."""
    todo, done = [word], []
    while todo:
        steps -= 1
        if steps < 0 or len(done) > limit:
            raise Unreadable('a brace expansion too big to read')
        w = todo.pop(0)
        m = re.search(r'\{([^{}]*)\}', w)
        if not m:
            done.append(w.replace('\x01', '{').replace('\x02', '}'))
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
    return done or [word]


QUOTED = re.compile(r"\\.|\$'(?:\\.|[^'\\])*'|'[^']*'|\"(?:\\.|[^\"\\])*\"", re.S)


def brace_group(text):
    """Whether text holds a {...} group, at any depth, with a comma at its own level or a body that is a range. An
    unquoted blank ends a word, and with it every open group. One pass, no backtracking."""
    stack = []   # per open group: [start index, comma seen, .. seen]
    for i, c in enumerate(text):
        if c in ' \t\n':
            stack = []
        elif c == '{':
            stack.append([i, False, False])
        elif c == ',' and stack:
            stack[-1][1] = True
        elif c == '.' and stack and text[i - 1] == '.':
            stack[-1][2] = True
        elif c == '}' and stack:
            start, comma, dots = stack.pop()
            if comma or (dots and (i - start > 80 or RANGE.fullmatch(text[start + 1:i]))):
                return True   # a long body with .. counts without a look, so no pass is quadratic
    return False


def unquoted_brace(text):
    """Whether a brace expansion ({a,b}, {x..y}, nested or not) stands outside quotes, so the shell expands it. Quotes
    and escapes are masked in one left to right pass, and a quote in a comment opens nothing. A quote left unbalanced
    counts every brace in the text."""
    out, i, n = [], 0, len(text)
    while i < n:
        m = QUOTED.match(text, i)
        if m:
            out.append('Q' * len(m.group(0)))
            i = m.end()
            continue
        c = text[i]
        if c in '\'"':
            return brace_group(text)   # unbalanced
        if c == '#' and (i == 0 or text[i - 1] in ' \t\n;&|()<>'):
            end = text.find('\n', i)
            end = n if end < 0 else end
            out.append(text[i:end])   # a comment: left visible, its quotes open nothing
            i = end
            continue
        out.append(c)
        i += 1
    return brace_group(''.join(out))


def gate(text, ctx):
    """A guarded word in a command that is not one simple command, or a $ expansion in a command that holds a guarded
    word or one the parser reads: an always surface step."""
    if len(text) > GATE_CAP and ('{' in text or GUARDED.search(UNQUOTE.sub('', text))):
        opaque(ctx, f'a command longer than {GATE_CAP} characters holding a {{ or a guarded word ({text[:60]})')
        ctx.hint = GATE_HINT
        return
    try:
        spelled = spellings(text)
    except Unreadable as e:   # past the expansion cap: never a partial list
        opaque(ctx, f'{e} ({text[:60]})')
        ctx.hint = GATE_HINT
        return
    m = next((m for t in spelled for m in [GUARDED.search(t)] if m), None)
    if m:
        word, why = next(g for g in m.groups() if g), not_simple(text)
    else:
        found = [m.group(0) for t in spelled for m in PREFILTER.finditer(t) if m.group(0) != '>']
        if found and unquoted_dollar(text):
            word, why = found[0], DOLLAR_WHY
        else:   # a brace expansion can build a verb, so only path-only writers keep theirs
            word = next((w for w in found if w.lower() not in BRACE_PATH_WORDS), None)
            if not word or not unquoted_brace(text):
                return
            why = 'a brace expansion'
    if why:
        ctx.surface.append(f'a guarded step ({word.lower()}) in a command that is {SIMPLE_WORDS} ({why}), which the '
                           'hook does not read')
        ctx.hint = GATE_HINT


SIMPLE_WORDS = 'not one simple command'


# ---- shell reading

def prepare(text):
    """Drops comments and here-document bodies outside quotes, and turns backticks into $(...). Returns the text, the
    bodies, each left as a \\x00<n> word after its << so the reader can tell which command it feeds, and the indexes
    of the bodies whose delimiter was unquoted (the shell runs their substitutions)."""
    out, bodies, pending, live = [], [], [], []
    i, n, quote, tick, boundary = 0, len(text), None, False, True
    while i < n:
        c = text[i]
        if quote == "'":
            out.append(c)
            quote = None if c == "'" else quote
            i += 1
            continue
        if c == '\\' and i + 1 < n:
            out.append(text[i:i + 2])
            i += 2
            boundary = False
            continue
        if quote is None and text.startswith("$'", i):   # ANSI-C quoting: read as the plain word it stands for
            word, i = ansi_c(text, i + 2)
            out.append(shlex.quote(word))
            boundary = False
            continue
        if quote is None and boundary and c.isdigit() and text[max(0, i - 2):i] not in ('>&', '<&'):
            m = re.compile(r'\d+(?=[<>])').match(text, i)
            if m:   # a file descriptor number before a redirection is not a word
                i = m.end()
                continue
        was_boundary, boundary = boundary, quote is None and c in ' \t\n;&|()'
        if quote == '"':
            if c == '"':
                quote = None
            if c == '`':
                out.append(')' if tick else '$(')
                tick = not tick
            else:
                out.append(c)
            i += 1
            continue
        if c in '\'"':
            quote = c
            out.append(c)
        elif c == '`':
            out.append(' ) ' if tick else ' $( ')
            tick = not tick
        elif c == '#' and was_boundary:
            while i < n and text[i] != '\n':
                i += 1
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
                if not any(ch in raw for ch in '\'"\\'):
                    live.append(len(bodies))
                pending.append((word, bool(m.group(1)), len(bodies)))
                bodies.append('')
                out.append(f'<< \x00{len(bodies) - 1} ')
                i = m.end()
                continue
            out.append(c)
        elif c == '\n' and pending:
            out.append(c)
            i += 1
            for word, strip, index in pending:
                lines, ended = [], False
                while i < n:
                    j = text.find('\n', i)
                    j = n if j < 0 else j
                    line = text[i:j]
                    i = j + 1
                    if (line.lstrip('\t') if strip else line) == word:
                        ended = True
                        break
                    lines.append(line)
                if not ended:   # no terminator: the lines may be commands
                    out.append('\n'.join(lines) + '\n')
                bodies[index] = '\n'.join(lines)
            pending = []
            continue
        else:
            out.append(c)
        i += 1
    return ''.join(out), bodies, live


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


def tokens(text):
    lex = shlex.shlex(text, posix=True, punctuation_chars='();<>|&\n')
    lex.whitespace, lex.whitespace_split, lex.commenters = ' \t\r', True, ''
    try:
        raw = list(lex)
    except ValueError as e:   # an unclosed quote
        raise Unreadable(str(e))
    out = []
    for tok in raw:   # shlex glues runs of punctuation into one word: split them back into operators
        out += OPS.findall(tok) if is_op(tok) else [tok]
    return out


def is_op(tok):
    return bool(tok) and all(ch in '();<>|&\n' for ch in tok)


def inner_substitutions(word):
    """The texts inside $(...) in a word."""
    found, i = [], word.find('$(')
    while i >= 0:
        depth, j = 1, i + 2
        while j < len(word) and depth:
            depth += {'(': 1, ')': -1}.get(word[j], 0)
            j += 1
        found.append(word[i + 2:j - 1] if not depth else word[i + 2:])
        i = word.find('$(', j)
    return found


GROUP_OPENERS = {'{', 'while', 'until', 'for', 'if', 'select', 'case', '!', 'coproc'}


def names_known_adr(text, cwd):
    """Whether a word of the text, or a piece of it after an =, a comma, a colon or a short option letter, is a path
    to an invariant ADR with no "decisions" in it (a symlink, or a name from inside docs/decisions), so the prefilter
    must not skip the ADR check."""
    for w in re.split(r'[\s;&|()<>]+', text):
        if len(w) > 4096:
            continue
        pieces = [w, *re.split(r'[=,:]', w)[1:], *(w[k:] for k in range(2, len(w)) if short(w))]
        for p in pieces:
            full = os.path.join(cwd, os.path.expanduser(expand(p, cwd))) if p else ''
            if full and os.path.isfile(full) and invariant_adr(os.path.realpath(full)):
                return True
    return False


def analyse_text(text, ctx, depth=0, stdin=False):
    """stdin: the text runs with its standard input fed from a pipe or file, so every shell in it reads that."""
    if depth > MAX_DEPTH:
        raise Unreadable('nested too deep')
    gate(text, ctx)   # every command string, the top level and each one inside it (bash -c, env -S, eval, an alias)
    text, bodies, live = prepare(text.replace('\\\n', ''))
    for index in live:   # an unquoted here-document runs its $(...) and backticks, whatever command it feeds
        body = re.sub(r'`([^`]*)`', r'$(\1)', bodies[index])
        for inner in inner_substitutions(body):
            analyse_text(inner, ctx, depth + 1)
    bare = re.sub(r'[\'"\\]', '', text)
    if not stdin and not any(p.search(t) for p in (PREFILTER, OPAQUE_PRE, GLOB_PRE) for t in (text, bare)) and \
            not any(INTERP_PRE.search(t) for t in (text, bare) if '|' in t or '<' in t) and \
            not any(PREFILTER.search(b) for b in bodies) and not names_known_adr(bare, ctx.cwd):
        return
    segment, redirects, piped, fed, sticky = [], [], None, False, stdin
    toks = tokens(text) + [';']
    for k in range(len(toks) - 3, -1, -1):   # an unquoted $(pwd) splits into four words: one again
        if toks[k:k + 4] == ['$', '(', 'pwd', ')']:
            toks[k:k + 4] = ['$(pwd)']
    k = 0
    while k < len(toks):
        tok = toks[k]
        if is_op(tok) and ('<' in tok or '>' in tok) and not any(ch in tok for ch in ';()\n'):
            target = toks[k + 1] if k + 1 < len(toks) and not is_op(toks[k + 1]) else ''
            if not (tok.endswith('&') and target.isdigit()):
                redirects.append((tok, target))
            k += 2 if target else 1
            continue
        if is_op(tok):
            if segment or redirects:
                seg_fed = sticky or fed or tok == '<('
                simple(segment, redirects, bodies, ctx, depth, piped, seg_fed)
                if seg_fed and segment and segment[0] in GROUP_OPENERS:
                    sticky = True   # a fed group or loop: every command in it may read the input
            elif fed and tok in ('(', '\n'):   # a pipe into a subshell or the next line keeps feeding it
                sticky = sticky or tok == '('
                k += 1
                continue
            fed = bool(PIPE_INTO.search(tok))
            piped = echoed(segment) if fed else None
            segment, redirects = [], []
        else:
            for inner in inner_substitutions(tok):
                analyse_text(inner, ctx, depth + 1)
            segment.append(tok)
        k += 1


def echoed(words):
    """What echo or printf with literal words writes to a pipe, or None."""
    name = os.path.basename(words[0]) if words else ''
    if name not in ('echo', 'printf'):
        return None
    args = [a for a in words[1:] if not (name == 'echo' and re.fullmatch(r'-[neE]+', a))]
    return '\n'.join(args).replace('\\n', '\n')


def unwrap(words, ctx, depth):
    """Strips VAR=val prefixes and launchers. Returns the words of the command they run, or None when it went into a
    recursive read (env -S)."""
    while words:
        w = words[0]
        name = os.path.basename(w).lower()
        if re.match(r'[A-Za-z_]\w*=', w):
            var(w, ctx.cmd_env, ctx)
            words = words[1:]
            continue
        if name == 'function':
            words = words[2:]
            continue
        if name in RUNNERS:
            opaque(ctx, f'the package runner {name}')
        if name in STRING_RUNNERS:
            opaque(ctx, f'{name} running a command string')
        if name == 'trap':
            opaque(ctx, 'trap running a string')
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
                    analyse_text(split + ' ' + ' '.join(shlex.quote(r) for r in rest), ctx, depth + 1)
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
                        analyse_text(value + ' ' + ' '.join(shlex.quote(r) for r in rest), ctx, depth + 1)
                        return None
                    break
                if ch not in WRAPPER_FLAGS.get(name, ''):   # read on as if it took no value
                    opaque(ctx, f'{name} -{ch}: a launcher option the hook does not know')
                    break
        if name == 'timeout' and rest:
            rest = rest[1:]   # the duration
        while name == 'env' and rest and re.match(r'[A-Za-z_]\w*=', rest[0]):
            var(rest[0], ctx.cmd_env, ctx)
            rest = rest[1:]
        words = rest
    return words


def var(word, env, ctx):
    name, value = word.split('=', 1)
    if name.startswith('GIT_'):
        opaque(ctx, f'a {name} setting, which can relocate git')
    if name in GIT_ENV:
        env[name] = value


# Per interpreter: (letters that give inline code or a module, letters that take a value, long options that give
# inline code, long options that take a value). Only options before the first operand count.
INLINE = {'python': ('cm', 'WX', set(), set()), 'pypy': ('cm', 'WX', set(), set()),
          'perl': ('eE', 'IMmlx0iCdD', set(), set()), 'ruby': ('e', 'IrCEF', set(), {'--encoding'}),
          'node': ('ep', 'r', {'--eval', '--print'}, {'--require', '--import', '--loader', '--input-type'}),
          'php': ('rf', 'cdzt', set(), set()), 'lua': ('e', 'l', set(), set()), 'osascript': ('e', 'l', set(), set())}


def interp_stdin(name, args):
    """Whether an interpreter reads its code from stdin: no inline code before the first operand, and that operand is
    missing, '-', a /dev path, a digit, or not a script path."""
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
                return False
            j += 2 if key in valued_long and '=' not in a else 1
            continue
        if a.startswith('-') and len(a) > 1:
            for pos, ch in enumerate(a[1:], 1):
                if ch in inline:
                    return False
                if ch in valued:
                    j += 1 if pos == len(a) - 1 else 0   # the value is the next word
                    break
            j += 1
            continue
        break
    op = args[j] if j < len(args) else None
    return op is None or op == '-' or op.startswith('/dev/') or op.isdigit() or not ('.' in op or '/' in op)


def stdin_code(args, script_like):
    """Whether a shell or interpreter reads its code from stdin: no script operand, '-', a /dev path or a digit."""
    op = next((a for a in args if not (a[:1] in '-+' and len(a) > 1)), None)
    return op is None or op == '-' or op.startswith('/dev/') or op.isdigit() or not script_like(op)


def simple(words, redirects, bodies, ctx, depth, piped=None, fed=False):
    ctx.cmd_env, ctx.via = {}, set()
    words = unwrap(list(words), ctx, depth)
    for op, target in redirects:
        if '>' in op:
            adr_target(target, ctx)
    if not words:
        return
    name, args = os.path.basename(words[0]).lower(), words[1:]
    fed = fed or any('<' in op for op, _ in redirects)
    if name not in READ_ONLY and name not in WRITERS_ALL and name not in WRITERS_LAST and name not in ('dd', 'git') \
            and not name.startswith('git-'):
        names_adr(args, ctx)   # any other program that names an invariant ADR may write it
    if re.search(r'\s', words[0]):
        opaque(ctx, f'`{words[0][:40]}` as a single word command string')
    if words[0] not in ('[', '[[') and any(c in expand(words[0], ctx.cwd) for c in '{$*?['):
        opaque(ctx, f'the command name {words[0][:40]}, which is built when it runs')
        return
    if name == 'rg' and any(a.split('=', 1)[0] in ('--pre', '--hostname-bin') for a in args):
        opaque(ctx, 'rg --pre or --hostname-bin, which runs a program')
    if name == 'less' and any((short(a) and ('o' in a or 'O' in a)) or lopt(a.lower(), '--log-file') for a in args):
        opaque(ctx, 'less -o, -O or --log-file, which writes a file')
    if 'xargs' in ctx.via and (name in SHELLS or name in RUNNERS or name in ('eval', 'source', '.') or
                               INTERPRETERS.match(name) or PREFILTER.fullmatch(name)):
        opaque(ctx, f'xargs running {name} with words from its input as a command string')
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
            if a[:1] in '-+' and len(a) > 1:
                stdin = stdin or (not a.startswith('--') and 's' in a[1:])
                j += 1
                continue
            break
        if cgroup:
            if not (args[:1] == ['-c'] and j == 1):   # anything but a plain `-c STRING` is not read
                opaque(ctx, f'{name} run with -c in an option group')
                for a in args:
                    if not a.startswith(('-', '+')):
                        analyse_text(a, ctx, depth + 1, fed)
            elif j < len(args):
                analyse_text(args[j], ctx, depth + 1, fed)
            return
        if fed and (stdin or stdin_code(args[j:], lambda op: True)):
            opaque(ctx, f'text fed into {name}')
        elif j < len(args) and not stdin:
            return   # a script: not read
        for op, target in redirects:
            if op == '<<<':
                analyse_text(target, ctx, depth + 1)
            elif op.startswith('<<') and target.startswith('\x00'):
                analyse_text(bodies[int(target[1:])], ctx, depth + 1)
        if piped:
            analyse_text(piped, ctx, depth + 1)
        return
    if INTERPRETERS.match(name):
        if fed and interp_stdin(name, args):
            opaque(ctx, f'text fed into {name}')
        if name not in ('perl',):
            return
    if name == 'eval':
        opaque(ctx, 'eval of a built string')
        analyse_text(' '.join(args), ctx, depth + 1)
        return
    if name in ('cd', 'pushd', 'popd'):
        opts = [a for a in args if a in ('-L', '-P', '-e', '-@', '-n')]
        rest = [a for a in args if a not in opts and a != '--']
        if name != 'cd' or rest[:1] == ['-']:
            opaque(ctx, f'{name}{" -" if name == "cd" else ""} (the folder stack), after which the folder is unknown')
        dest = rest[0] if rest and name != 'popd' else None
        dest = os.path.expanduser(expand(dest, ctx.cwd)) if dest else None
        if dest is None or '$' in dest or dest.startswith(('-', '+')):
            ctx.lost = True   # popd, cd -, pushd +1, a variable or a substitution: the folder is unknown
        elif os.path.isabs(dest) or not ctx.lost:
            ctx.cwd, ctx.lost = os.path.normpath(os.path.join(ctx.cwd, dest)), False
        return
    if name in ('declare', 'typeset', 'local', 'readonly'):
        for a in args:
            if re.match(r'[A-Za-z_]\w*=', a):
                var(a, ctx.env, ctx)
        return
    if name in ('export', 'unset'):
        for a in args:
            if name == 'export' and '=' in a:
                var(a, ctx.env, ctx)
            elif name == 'unset':
                ctx.env.pop(a, None)
        return
    if name == 'find':
        for a in dict.fromkeys(a for a in args if a in FIND_RUN):
            opaque(ctx, f'find {a}, which runs a command or writes files')
        for j, a in enumerate(args):
            if a in ('-exec', '-execdir', '-ok', '-okdir'):
                end = next((e for e in range(j + 1, len(args)) if args[e] in (';', '+', '\\;')), len(args))
                simple(args[j + 1:end], [], bodies, ctx, depth + 1)
        return
    plain = [a for a in args if not a.startswith('-')]
    if name in PACKAGE_TOOLS or name in CLOUD or name == 'gh':   # a verb holding { may be built by a brace expansion
        slots = (gh_words(args)[:1] if gh_words(args)[:1] == ['api'] else gh_words(args)[:3]) if name == 'gh' else \
            verb_words(args, 2 if name == 'aws' else 4 if name in CLOUD else 3)
        held = next((w for w in slots if brace_verb(w)), None)
        if held:
            opaque(ctx, f'{name} {held[:40]}, a verb holding a brace')
    # a runner verb may sit behind a global option's value (npm --prefix x exec, pnpm -C dir dlx)
    verb = next((a for a in verb_words(args, 1) if a in RUNNER_VERBS), None)
    if name in ('npm', 'pnpm', 'yarn', 'bun') and verb:
        opaque(ctx, f'the package runner {name} {verb}')
        rest = args[args.index(verb) + 1:]
        while rest and rest[0].startswith('-'):
            rest = rest[1:]
        return simple(rest, [], bodies, ctx, depth + 1)
    if name == 'git':
        git(args, ctx, depth)
    elif name.startswith('git-') and len(name) > 4:   # git-push and the other dashed binaries are git
        git([name[4:], *args], ctx, depth)
    elif name in PUBLISH:
        verb = next((a for a in verb_words(args, 2) if a in PUBLISH[name]), None)
        if verb is None and name == 'npm' and any(len(a) >= 2 and 'publish'.startswith(a) for a in verb_words(args, 1)):
            verb = 'publish'   # npm takes an abbreviated verb
        if verb:
            ctx.surface.append(f'{name} {verb}')
    elif name == 'yarn':
        if 'publish' in [a for a in args if not a.startswith('-')]:
            ctx.surface.append('yarn publish')
    elif name in ('docker', 'podman'):
        if 'push' in verb_words(args, 2) or ({'buildx', 'build'} & set(verb_words(args, 1)) and '--push' in args):
            ctx.surface.append(f'{name} push')
    elif name in CLOUD:
        cloud(name, args, ctx)
    elif name == 'gh':
        gh(args, ctx)
    if name == 'dd':
        for a in args:
            if a.startswith('of='):
                adr_target(a[3:], ctx)
    elif name in WRITERS_ALL or (name in ('sed', 'perl') and any(
            a == '--in-place' or (a.startswith('-') and not a.startswith('--') and 'i' in a) for a in args)):
        for j, a in enumerate(args):
            adr_target(a, ctx, tree=name == 'rm' or (name == 'mv' and j < len(args) - 1))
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
    if folder and os.path.isdir(os.path.join(ctx.cwd, os.path.expanduser(expand(folder, ctx.cwd)))):
        for src in sources:
            if recursive and src.endswith('/'):
                adr_target(folder, ctx, tree=True)
            else:
                adr_target(os.path.join(folder, os.path.basename(src.rstrip('/'))), ctx, tree=recursive)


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


GIT_OUTWARD = {'push', 'send-email', 'send-pack', 'http-push', 'imap-send'}
GIT_OUTWARD_VERBS = {'subtree': {'push'}, 'lfs': {'push'}, 'p4': {'submit'}, 'svn': {'dcommit', 'branch', 'tag'}}


# Config keys whose value git runs as a shell command (or a program it starts).
GIT_RUN_KEYS = re.compile(r'core\.(?:editor|pager|sshcommand|askpass|fsmonitor|alternaterefscommand)|sequence\.editor|'
                          r'pager\..+|diff\.external|diff\..+\.(?:textconv|command)|merge\..+\.driver|'
                          r'filter\..+\.(?:clean|smudge|process)|credential(?:\..+)?\.helper|gpg(?:\..+)?\.program|'
                          r'interactive\.difffilter|sendemail\..+|remote\..+\.(?:receivepack|uploadpack)|'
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
        out.append(' '.join(shlex.quote(r) for r in rest[rest.index('run') + 1:]))
    return [o for o in out if o]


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
            return analyse_text(value[1:] + ' ' + ' '.join(shlex.quote(r) for r in rest), ctx, depth + 1)
        try:
            return git([*globals_, *shlex.split(value), *rest], ctx, depth + 1)
        except ValueError as e:
            raise Unreadable(str(e))
    for inner in git_shell_strings(sub, rest):   # strings git hands to a shell
        analyse_text(inner, ctx, depth + 1)
    shown = 'git ' + ' '.join([sub, *rest])[:60]
    if ctx.lost and (sub in ('add', 'commit', 'commit-tree') or any(lopt(a, '--continue') for a in rest)):
        ctx.deny.append(f'`{shown}`: an earlier cd in this command goes to a folder the hook could not tell, so it '
                        'could not read what this would stage or commit, and it is refused. cd to a plain path and '
                        'try again.')
        return
    base, rooted = ctx.cwd, not ctx.lost
    for j, g in enumerate(globals_):
        if g == '-C' and j + 1 < len(globals_):
            to = os.path.expanduser(expand(globals_[j + 1], ctx.cwd))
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
            if g in ('-C', '--git-dir', '--work-tree') or g.startswith(('--git-dir=', '--work-tree=')):
                opaque(ctx, f'a git relocation ({g.split("=", 1)[0]} on git {sub})')

    def sweep(what=None):
        ctx.deny.append(f'`{what or shown}`' + SWEEP_REASON)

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
        ctx.surface.append(f'git {sub}')
    verb = next((a for a in rest if a in GIT_OUTWARD_VERBS.get(sub, ())), None)   # any word: options take values
    if verb:
        ctx.surface.append(f'git {sub} {verb}')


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


def cloud(name, args, ctx):
    words = [a for a in args if not a.startswith('-')][:4]
    if name == 'vercel':
        if args[:1] in (['--help'], ['-h'], ['--version'], ['-v']):
            return
        if not words or words[0].lower() not in VERCEL_LOCAL:
            ctx.surface.append('vercel ' + (words[0] if words else 'deploy'))
        elif words[0].lower() in VERCEL_GROUPS and len(words) > 1 and words[1].lower() not in VERCEL_READ:
            ctx.surface.append(f'vercel {words[0]} {words[1]}')
        return
    marked = verb_words(args, 4, marked=True)
    words = [w for w, _ in marked]
    outward = lambda w: any(part in MUTATING or (part == 'run' and name in ('kubectl', 'fly', 'flyctl')) or
                            (name == 'aws' and part.startswith(AWS_PREFIXES)) for part in w.lower().split(':'))
    first = next((k for k, (w, sure) in enumerate(marked) if sure), None)
    if first is not None and (words[first].lower() in CLOUD_LOCAL or (name == 'helm' and words[first] == 'repo')) \
            and not any(outward(w) for w in words[:first]):
        return   # a local group, with no outward verb among the option values before it
    for k, w in enumerate(words):
        if outward(w):
            ctx.surface.append(f'{name} {" ".join(words[:k + 1])}')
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
        ctx.surface.append(f'gh {words[0]} {words[1]}')
        return
    third = next((w for w in words[2:] if w in GH_THIRD.get(tuple(words[:2]), ())), None)   # past -c x and the like
    if third:
        ctx.surface.append(f'gh {words[0]} {words[1]} {third}')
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
    if endpoint == 'graphql':   # a read only when the query is on the command line and is no mutation
        query = [v.split('=', 1)[1] for v in values if v.startswith('query=')]
        if not query or given_input or any('=' in v and v.split('=', 1)[1].startswith('@') for v in values) or \
                any('$' in v for v in values) or any('mutation' in a.lower() for a in args) or \
                (method and method.upper() != 'POST' and method.upper() != 'GET'):
            ctx.surface.append('gh api graphql')
        return
    if method is None and (values or given_input):
        method = 'POST'
    if method and method.upper() not in ('GET', 'HEAD'):
        ctx.surface.append(f'gh api {method.upper()}')


def mcp(tool):
    parts = tool.split('__')
    server, name = (parts[1], '__'.join(parts[2:])) if len(parts) > 2 else ('', tool)
    words = set(re.split(r'[^a-z0-9]+', re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', name).lower()))
    if 'artifact' in server.lower():
        return bool(words & ARTIFACT_OUTWARD)
    return bool(words & MCP_OUTWARD) or ('create' in words and bool(words & MCP_CREATE_OUTWARD)) or \
        ('schedule' in words and bool(words & MCP_SCHEDULED))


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


def adr_under(folder):
    """Whether an invariant ADR sits anywhere in a folder (git's own .git folder aside): True, False, or None when the
    look reached TREE_DIRS folders or could not read one, which surfaces."""
    seen, failed = 0, []
    for d, dirs, names in os.walk(folder, onerror=failed.append):
        seen += 1
        if seen > TREE_DIRS:
            return None
        if 'decisions' in d.lower() and any(invariant_adr(os.path.join(d, n)) for n in names):
            return True
        dirs[:] = [x for x in dirs if x != '.git']
    return None if failed else False


def adr_target(path, ctx, tree=False, base=None):
    """Surfaces a write to an invariant ADR, read through symlinks, $PWD and globs. tree: a folder counts too."""
    if not isinstance(path, str) or not path:
        return
    if '\x00' in path:
        raise Unreadable('a path holds a NUL byte')
    if ctx.lost and not base and not os.path.isabs(os.path.expanduser(expand(path, ctx.cwd))):
        ctx.deny.append(f'A write to {path[:80]} after a cd to a folder the hook could not tell might reach an invariant '
                        'ADR, so it is refused. cd to a plain path, or use an absolute path, and try again.')
        return
    base = base or ctx.cwd
    path = os.path.join(base, os.path.expanduser(expand(path, ctx.cwd)))
    if '$' in path:
        opaque(ctx, f'a write to {path[-60:]}, a path holding a variable that may reach an invariant ADR')
        return
    try:
        spelled = braces(path)
    except Unreadable:
        opaque(ctx, f'the brace expansion in {path[-60:]}, a path checked for an ADR')
        return
    for p in (q for one in spelled for q in (glob.glob(one) if any(c in one for c in '*?[') else [one])):
        full = os.path.realpath(p)
        found = invariant_adr(full) or (adr_under(full) if tree and os.path.isdir(full) else False)
        if found:
            ctx.surface.append(f'a change to the invariant ADR {os.path.basename(full)}')
            return
        if found is None:
            opaque(ctx, f'a delete of {path[-60:]}, a folder too big to search for an invariant ADR')
            return


def braces(word, limit=256):
    """The words a shell brace expansion {a,b} makes of a word. A {1..3} range, or more than limit words, raises
    Unreadable."""
    if len(word) > 4096 and '{' in word:
        raise Unreadable('a word too long to brace expand')
    for i, c in enumerate(word):
        if c != '{':
            continue
        depth, parts, start = 0, [], i + 1
        for j in range(i, len(word)):
            if word[j] == '{':
                depth += 1
            elif word[j] == '}':
                depth -= 1
                if depth == 0:
                    parts.append(word[start:j])
                    break
            elif word[j] == ',' and depth == 1:
                parts.append(word[start:j])
                start = j + 1
        else:
            return [word]   # no closing brace: a literal {
        if len(parts) == 1:
            if '..' in parts[0]:
                raise Unreadable('a {x..y} range')
            continue   # {x} with no comma is literal
        out = []
        for part in parts:
            for tail in braces(part + word[j + 1:], limit):   # the tail's own braces expand in the recursion
                out.append(word[:i] + tail)
                if len(out) > limit:
                    raise Unreadable('too many words')
        return out
    return [word]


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


def read_paths(cwd, globals_, path, git_env=None, ignored=False):
    """The text of a named path as git resolves it (globs, pathspec magic, a folder). ignored: git add -f, so files
    .gitignore names are listed too. A path that still holds a variable or matches nothing raises Unreadable; past
    SCAN_FILES files or SCAN_BYTES bytes it raises TooBig."""
    path = os.path.expanduser(expand(path, cwd))
    if '$' in path:
        raise Unreadable(f'the path {path[:80]} holds a variable')
    listed = git_run(cwd, globals_, ['ls-files', '-z', '--full-name', '--cached', '--others',
                                     *([] if ignored else ['--exclude-standard']), '--', path], git_env)
    rels = list(dict.fromkeys(r for r in listed.split('\0') if r))
    if not rels:
        raise Unreadable(f'the path {path[:80]} matches no file git knows')
    if len(rels) > SCAN_FILES:
        raise TooBig(f'{path[:80]} holds more than {SCAN_FILES} files')
    top = git_run(cwd, globals_, ['rev-parse', '--show-toplevel'], git_env).strip()
    out, total = [], 0
    for rel in rels:
        f = os.path.join(top, rel)
        if not os.path.isfile(f):
            continue
        with open(f, 'rb') as fh:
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
    for cwd, globals_, paths, env in ctx.commits:
        try:
            # --no-relative: diff.relative would drop staged files outside the cwd from the scan
            diff = git_run(cwd, globals_, ['diff', '--cached', '--text', '--no-color', '--no-ext-diff', '--no-textconv',
                                           '--no-relative', '--no-renames', '-U0'], env)
            text = added_lines(diff)
            named = [(cwd, globals_, p, False) for p in paths] + ctx.added
            text += '\n' + '\n'.join(read_paths(c, g, p, env, f) for c, g, p, f in named)
        except TooBig as e:
            opaque(ctx, f'a commit too big to scan for secrets ({str(e)[:120]})')
            continue
        except (Unreadable, OSError) as e:
            ctx.deny.append(f'`git commit`: could not read what it would commit ({str(e)[:200]}), so it is refused. '
                            'Fix that and try again, or the user can run it themselves.')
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


def analyse(hook):
    tool, args = hook['tool_name'], hook.get('tool_input')
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise Unreadable('tool_input is not an object')
    cwd = hook.get('cwd') or os.getcwd()
    if not isinstance(cwd, str):
        raise Unreadable('cwd is not a string')
    ctx = Ctx(cwd)
    if tool == 'Bash':
        command = args.get('command')
        if command is None:
            return ctx
        if not isinstance(command, str):
            raise Unreadable('command is not a string')
        analyse_text(command, ctx)
        if ctx.commits and not ctx.deny:
            scan_commits(ctx)
    elif tool in EDITS:
        path = args.get('notebook_path') if tool == 'NotebookEdit' else args.get('file_path')
        adr_target(path, ctx)
    elif tool.startswith('mcp__') and mcp(tool):
        ctx.surface.append(f'the outward tool {tool}')
    return ctx


def check(hook):
    """('deny' or 'ask', reason), or None to let the call through. Raises on what it cannot read."""
    if not isinstance(hook, dict) or not isinstance(hook.get('tool_name'), str):
        raise Unreadable('no tool name')
    ctx = analyse(hook)
    if ctx.deny:
        return 'deny', ' '.join(dict.fromkeys(ctx.deny))
    if ctx.surface:
        effects = ', '.join(dict.fromkeys(ctx.surface))
        if level_blocks(hook):
            return 'deny', f'Always surface effect ({effects}).' + WAITS + ctx.hint
        return 'ask', f'Always surface effect ({effects}): it needs the user\'s yes.' + ctx.hint
    return None


def main():
    try:
        hook = json.loads(sys.stdin.read())
        got = check(hook)
    except Exception as e:   # fail closed: the call is refused when it cannot be read
        print(f'invariants hook: could not check this call ({type(e).__name__}: {str(e)[:200]}), so it is refused.',
              file=sys.stderr)
        sys.exit(2)
    if got:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': got[0],
                                                 'permissionDecisionReason': got[1]}}))
    sys.exit(0)


if __name__ == '__main__':
    main()
