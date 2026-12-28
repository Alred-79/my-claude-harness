#!/usr/bin/env python3
"""PreToolUse hook for the invariants, main chat and subagents alike. It catches an agent's own mistakes, not an attacker.

Refused at every level: sweeping git (reset --hard, checkout ., stash, clean, add -A, commit -a and the like), git
worktree add, and a git commit whose staged diff, named paths or message hold a known secret pattern.
Always surface steps (push, publish, deploy, billable cloud creates, outward gh and MCP calls, a change to an ADR marked
`Invariant: yes`): the user is asked under hands on. Under hands off or CLAUDE_UNATTENDED=1 they are refused, and the
message says to list the step as waiting.
A form the hook cannot read is treated the same way, and the message says how to write it so that it can be read.

How a command is judged. It is split as the shell would split it, and each simple command is judged as if it ran alone, in
the folder and with the variables the chain has reached. cd, pushd and popd are followed. Quoted text, comments and here
document text do not count, but a $(...) or backtick that would run is read. Also read are the command inside bash -c,
eval, trap, a launcher (sudo, env, timeout, xargs, watch, tmux and more), find -exec, a git alias or shell string given
in the command, and a package runner (npx, pnpm exec, yarn dlx). Those are judged by the program they start, so
npx eslint passes and npx vercel does not. Braces and $'...' are expanded. Dry runs pass.

Not read, so it surfaces: text piped or redirected into a shell; eval of a variable; ssh, su and parallel; a command name
or a git, gh, package or cloud verb built when it runs; GIT_DIR and its like; an unknown launcher option; a brace
expansion past the cap on a guarded program; inline code that seems to start a guarded step; find or xargs that writes or
deletes where an invariant ADR may be.
Refused, since a secret could slip by: a commit after a cd that cannot be followed, of a path git cannot find, or of a
file an earlier step of the same command wrote, unless its text stands in the command.

Known limits. Script files are not read and not judged by name, so ./deploy.sh, bash deploy.sh, npm run deploy and make
deploy pass. So do shell, git and gh aliases set elsewhere, a deploy tool that is not listed here, curl and wget, git
apply or an unpacked archive over an ADR, a commit message file (-F), a file a build writes before a commit in the same
command, and a write to a path it cannot tell when nothing in the command looks like an ADR.

Any error while reading a call exits 2, and the hook is registered with onFailure block.
"""
import fnmatch, glob, json, os, re, shlex, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
MATCHER = '^(Bash|Edit|Write|MultiEdit|NotebookEdit|mcp__.*)$'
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
DEPLOYERS = {'lerna': {'publish'}, 'changeset': {'publish'}, 'sst': {'deploy', 'remove'}, 'convex': {'deploy'},
             'eas': {'submit', 'update'}, 'supabase': {'deploy'}}   # supabase functions deploy
PUBLISH.update(DEPLOYERS)
BARE_PUBLISHERS = {'gh-pages', 'semantic-release', 'np'}   # they publish with no verb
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
# Verbs that can sweep: a word of theirs the hook cannot tell is not read. A commit is read on its own terms.
GIT_SWEEPERS = {'add', 'checkout', 'restore', 'reset', 'switch', 'stash', 'clean', 'rm', 'worktree', 'checkout-index',
                'read-tree'}
GIT_OUTWARD = {'push', 'send-email', 'send-pack', 'http-push', 'imap-send'}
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
        self.sets = []                     # all VAR=value prefixes of the command being read
        self.vars, self.lists = {}, {}     # what a shell variable holds (None: unknown); the words a for loop gives it
        self.old, self.dirs = None, []     # the folder before the last cd, and the pushd stack, as (cwd, lost)
        self.source = None                 # the first command of the pipe that feeds the one being read
        self.lost = False                  # a cd went somewhere the hook cannot tell, so cwd is unknown
        self.via = set()                   # launchers stripped from the command being read
        self.subs, self.done = [], set()   # the texts of $(...) and backticks, and the indexes already read
        self.written, self.literal = [], []   # files written from other files, and from text in the command itself
        self.adr = 'decision' in (cwd + text).lower()   # whether an unknown path may be an ADR

    def state(self):
        return self.cwd, self.lost, dict(self.vars), dict(self.env), self.old, self.dirs

    def restore(self, state):
        self.cwd, self.lost, self.vars, self.env, self.old, self.dirs = state


def real(ctx, what):
    """An always surface step."""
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


def analyse_text(text, ctx, depth=0, stdin=False):
    """Reads a command text, each simple command in turn. stdin: the text runs with its standard input fed from a pipe
    or file, so every shell in it reads that."""
    if depth > MAX_DEPTH:
        raise Unreadable('nested too deep')
    before, command = ctx.state(), (ctx.cmd_env, ctx.via, ctx.sets)
    text, bodies = prepare(unmark(text), ctx.subs)
    for body, live in bodies:   # an unquoted here-document runs its $(...) and backticks, whatever command it feeds
        if live:
            run_subs(prepare(body, ctx.subs, mode='<<')[0], ctx, depth)
    segment, redirects, piped, fed, sticky, source = [], [], None, False, stdin, None
    toks, k = tokens(text) + [Op(';')], 0
    subshells, cases, pattern = [], 0, False
    while k < len(toks):
        tok, op = toks[k], isinstance(toks[k], Op)
        k += 1
        if not op:
            run_subs(tok, ctx, depth)
        if pattern and tok != 'esac':   # the patterns of a case run nothing
            pattern = not (op and tok == ')')
        elif not op and tok == '[[':   # a test runs nothing, whatever && or ( it holds
            while k < len(toks) - 1 and toks[k] != ']]':
                run_subs(toks[k], ctx, depth)
                k += 1
            segment.append(tok)
        elif not op:
            pattern = False
            segment.append(tok)
            if tok == 'in' and segment[-3:-2] == ['case']:
                segment, cases, pattern = [], cases + 1, True
        elif tok == '(' and segment and re.fullmatch(r'\w+\+?=', segment[-1]):   # an array
            while k < len(toks) - 1 and toks[k] != ')':
                run_subs(toks[k], ctx, depth)
                k += 1
            segment[-1] += UNKNOWN
            k += 1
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
            elif tok == ')' and subshells:   # a cd or a variable set in a subshell ends with it
                ctx.restore(subshells.pop())
            pattern = bool(cases and tok.startswith((';;', ';&')))
            if not (segment or redirects) and fed and tok in ('(', '\n'):   # a pipe into a subshell or the next line
                sticky = sticky or tok == '('
                continue
            source = (source if fed else list(segment)) if PIPE_INTO.search(tok) else None
            fed = bool(PIPE_INTO.search(tok))
            piped = echoed(segment) if fed else None
            segment, redirects = [], []
    ctx.cmd_env, ctx.via, ctx.sets = command
    if depth:   # it ran in a shell of its own
        ctx.restore(before)


def echoed(words):
    """What echo or printf with literal words writes to a pipe, or None."""
    name = os.path.basename(words[0]) if words else ''
    if name not in ('echo', 'printf'):
        return None
    args = [a for a in words[1:] if not (name == 'echo' and re.fullmatch(r'-[neE]+', a))]
    return '\n'.join(args).replace('\\n', '\n')


ASSIGN = re.compile(r'([A-Za-z_]\w*)(?:\[[^]]*\])?(\+?)=')
VAR = re.compile(r'\$(?:\{(\w+)(?::?-([^{}$]*))?\}|([A-Za-z_]\w*))')


def fill(word, ctx):
    """A word with the variables the command itself sets filled in, and ${x:-word} as word when x is not one."""
    def one(m):
        name = m.group(1) or m.group(3)
        value = ctx.vars.get(name, m.group(2))
        if value is None and name in ctx.vars and name in ('PWD', 'HOME'):
            return UNKNOWN
        return m.group(0) if value is None else value
    def folder(m):   # $(pwd) and $(git rev-parse --show-toplevel)
        text = unmark(ctx.subs[int(m.group(1))]).strip()
        try:
            return m.group(0) if ctx.lost else ctx.cwd if text == 'pwd' else \
                git_run(ctx.cwd, [], text.split()[1:]).strip() if text == 'git rev-parse --show-toplevel' else m.group(0)
        except Unreadable:
            return m.group(0)
    return re.sub('\\$\x06(\\d+)\x06', folder, VAR.sub(one, word)) if '$' in word else word


def assign(word, ctx):
    """Records NAME=value for the commands after it. A value the shell may split, or that is built, is unknown."""
    m = ASSIGN.match(word)
    value = word[m.end():].replace('{', '\x01').replace('}', '\x02') if '$' not in word else None
    ctx.vars[m.group(1)] = None if value is None or m.end(1) + 1 != m.end() or re.search(r'\s', value) else value
    ctx.lists.pop(m.group(1), None)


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


def unwrap(words, ctx, depth):
    """Strips VAR=val prefixes and launchers. Returns the words of the command they run, or None when it went into a
    recursive read (env -S)."""
    while words:
        w = words[0]
        name = os.path.basename(w).lower()
        if ASSIGN.match(w):
            var(w, ctx.cmd_env, ctx, depth)
            ctx.sets.append(w)
            words = words[1:]
            continue
        if name == 'function':
            words = words[2:]
            continue
        if name in RUNNERS:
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
    """What an interpreter runs: ('inline', the code), ('module', name), ('script', path), or ('stdin', '') when no
    operand is there or it is '-', a /dev path, a digit, or not a script path."""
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
        return 'stdin', ''
    return 'script', op


# Code that starts a program, and a guarded step spelled in it as a string or a list of words.
STARTS_PROGRAM = re.compile(r'subprocess|os\.system|popen|exec|spawn|child_process|\bsystem\b|`', re.I)
GUARDED_CODE = re.compile(
    r'\b(?:git|gh|npm|pnpm|yarn|bun|twine|cargo|gem|docker|podman|poetry|uv|' + '|'.join(sorted(CLOUD)) + r')\b.{0,80}?'
    r'\b(?:reset|checkout|restore|stash|clean|add|commit|switch|worktree|merge|comment|api|--prod|' +
    '|'.join(sorted(MUTATING - {'set', 'up', 'cp', 'mv', 'start'})) + r')\b', re.I | re.S)
GUARDED_WORDS = (MUTATING - {'install', 'run', 'start'}) | GIT_SWEEPERS | GIT_OUTWARD | {'commit', 'merge', 'api', 'comment'}


def read_code(code, name, ctx):
    """Inline code is read as text: does it start a guarded step, or name an invariant ADR?"""
    code = unmark(code)
    if STARTS_PROGRAM.search(code) and GUARDED_CODE.search(code):
        opaque(ctx, f'{name} running inline code that may start a guarded step')
    names_adr(ADR_WORD.findall(code), ctx)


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
    """Judges one simple command, as if it ran alone in the folder and with the variables of ctx."""
    source = ctx.source
    texts = [*words, *(t for _, t in redirects)]
    loop = next((n for n in ctx.lists if any(re.search(rf'\$\{{?{n}\b', w) for w in texts)), None)
    if loop:   # in a for loop: once for each word it goes over
        values, cwd = ctx.lists.pop(loop), ctx.cwd
        for value in values:
            ctx.vars[loop] = value
            ctx.source = source
            simple(words, redirects, bodies, ctx, depth, piped, fed)
        ctx.lists[loop], ctx.vars[loop] = values, None
        ctx.lost = ctx.lost or (len(values) > 1 and ctx.cwd != cwd)
        return
    words, redirects = [fill(w, ctx) for w in words], [(op, fill(t, ctx)) for op, t in redirects]
    ctx.cmd_env, ctx.via, ctx.sets = {}, set(), []
    words = unwrap(words, ctx, depth)
    if words == []:
        for w in ctx.sets:   # nothing after them: they hold for the commands that follow
            assign(w, ctx)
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
    reads = name in READ_ONLY or name in ('for', 'select', '[[') or \
        (name == 'sed' and args[:1] == ['-n'] and re.fullmatch(r'[\d,;p\x03]+', ''.join(args[1:2])))   # sed -n 1,20p
    if not reads and name not in WRITERS_ALL and name not in WRITERS_LAST and name not in ('dd', 'git') \
            and not name.startswith('git-'):
        names_adr(args, ctx)   # any other program that names an invariant ADR may write it
    if re.search(r'\s', words[0]) and words[0][0] not in '/.~$':
        opaque(ctx, f'`{words[0][:40]}` as a single word command string')
    if re.fullmatch(r'"?\$[^{*?[]*(?:\{\w+\})?', name) and args and not any(
            '$' in a or a == '--prod' or a.lower() in GUARDED_WORDS or GUARDED_CODE.search(a) or 'push' in a for a in args):
        return   # "$PY" -m pytest: no program does a guarded step with these words
    if words[0] not in ('[', '[[') and any(c in name for c in '{$*?['):
        opaque(ctx, f'the command name {words[0][:40]}, which is built when it runs')
        return
    name = unmark(name)
    if name in ('for', 'select') and args:
        ctx.vars[args[0]] = None
        try:
            values = [w for a in args[2:] for w in brace_words(a)]
        except Unreadable:
            values = ['$']
        if args[1:2] == ['in'] and len(values) <= 20 and not any(re.search(r'[$\s]', v) for v in values):
            ctx.lists[args[0]] = values
        else:
            ctx.lists.pop(args[0], None)
        return
    if name in ('read', 'mapfile', 'readarray', 'getopts', 'unset') or (name == 'printf' and args[:1] == ['-v']):
        for a in args:
            if re.fullmatch(r'\w+', a):
                ctx.vars[a] = None
                ctx.lists.pop(a, None)
                if name == 'unset':
                    ctx.env.pop(a, None)
        return
    if name == 'rg' and any(a.split('=', 1)[0] in ('--pre', '--hostname-bin') for a in args):
        opaque(ctx, 'rg --pre or --hostname-bin, which runs a program')
    if name == 'less' and any((short(a) and ('o' in a or 'O' in a)) or lopt(a.lower(), '--log-file') for a in args):
        opaque(ctx, 'less -o, -O or --log-file, which writes a file')
    if 'xargs' in ctx.via:
        guided(name, args, ctx, source, 'xargs')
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
        elif op is not None and not stdin:   # a script file is not read, and its name says little
            return
        for op, target in redirects:
            if op == '<<<':
                analyse_text(target, ctx, depth + 1)
        for text in [b for b, _ in here] + [piped or '']:
            analyse_text(text, ctx, depth + 1)
        return
    if INTERPRETERS.match(name):
        mode, code = interpreter_mode(name, args)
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
    if name == 'eval':
        built = re.fullmatch('\\$\x06(\\d+)\x06', args[0]) if len(args) == 1 else None
        if not (built and SHELL_SETUP.fullmatch(ctx.subs[int(built.group(1))].strip())):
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
                assign(a, ctx)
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
        held = next((w for w in slots[:2 if name in ('gh', 'aws') else 1] if '$' in w), None)
        if held and name != 'git':
            opaque(ctx, f'{name} {held[:40]}, a verb built when it runs')
    # a runner verb may sit behind a global option's value (npm --prefix x exec, pnpm -C dir dlx)
    if name in ('npm', 'pnpm', 'yarn', 'bun'):
        deep = 3 if verb_words(args, 1)[:1] in (['workspace'], ['workspaces'], ['recursive']) else 1
        found = sorted((not sure, k, w) for k, (w, sure) in enumerate(verb_words(args, deep, marked=True)) if w in RUNNER_VERBS)
        verb = found[0][2] if found else None   # a sure verb first, since x may be a folder's name
        if verb:
            command = ctx.cmd_env, ctx.via, ctx.sets
            simple(runner(args[args.index(verb) + 1:], ctx, depth), [], bodies, ctx, depth + 1)
            ctx.cmd_env, ctx.via, ctx.sets = command
            if (verb, True) in verb_words(args, deep, marked=True):   # else x may be an option's value: read on
                return
    if name in ('pnpm', 'yarn', 'bun'):   # pnpm vercel deploy starts vercel, with no exec verb
        plain = [w for w, sure in verb_words(args, 3, marked=True) if sure]
        tool = plain[2 if plain[0] == 'workspace' else 0:][:1] if plain else []
        if tool and tool[0] in {*CLOUD, *RUNNER_BIN, *DEPLOYERS, *BARE_PUBLISHERS}:
            return simple(runner(args[args.index(tool[0]):], ctx, depth), [], bodies, ctx, depth + 1)
    if name == 'git':
        git(args, ctx, depth)
    elif name.startswith('git-') and len(name) > 4:   # git-push and the other dashed binaries are git
        git([name[4:], *args], ctx, depth)
    elif name in PUBLISH:
        verb = next((a for a in verb_words(args, 2) if a in PUBLISH[name]), None)
        if verb is None and name == 'npm' and any(len(a) >= 2 and 'publish'.startswith(a) for a in verb_words(args, 1)):
            verb = 'publish'   # npm takes an abbreviated verb
        if verb and '--dry-run' not in args:
            real(ctx, f'{name} {verb}')
    elif name in BARE_PUBLISHERS:
        if not {'--dry-run', '--help', '--version'} & set(args):
            real(ctx, name)
    elif name == 'yarn':
        if 'publish' in args and '--dry-run' not in args:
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
        if any(lopt(a, '--dry-run') or re.fullmatch(r'-[a-zA-Z]*n[a-zA-Z]*', a) for a in rest):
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
    if sub in ('add', 'push') and any(a in ('-n', '--dry-run') for a in (rest[:rest.index('--')] if '--' in rest else rest)):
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


def cloud(name, args, ctx):
    words = [a for a in args if not a.startswith('-')][:4]
    if name == 'vercel':
        if args[:1] in (['--help'], ['-h'], ['--version'], ['-v']):
            return
        if not words or words[0].lower() not in VERCEL_LOCAL:
            real(ctx, 'vercel ' + (words[0] if words else 'deploy'))
        elif words[0].lower() in VERCEL_GROUPS and len(words) > 1 and words[1].lower() not in VERCEL_READ:
            real(ctx, f'vercel {words[0]} {words[1]}')
        return
    marked = verb_words(args, 4, marked=True)
    words = [w for w, _ in marked]
    outward = lambda w: any(part in MUTATING or (part == 'run' and name in ('kubectl', 'fly', 'flyctl')) or
                            (name == 'aws' and part.startswith(AWS_PREFIXES)) for part in w.lower().split(':'))
    if name == 'firebase' and words[:1] and words[0].startswith('emulators:'):
        return
    first = next((k for k, (w, sure) in enumerate(marked) if sure), None)
    if first is not None and (words[first].lower() in CLOUD_LOCAL or (name == 'helm' and words[first] == 'repo')) \
            and not any(outward(w) for w in words[:first]):
        return   # a local group, with no outward verb among the option values before it
    for k, w in enumerate(words):
        if outward(w):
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


def read_paths(cwd, globals_, path, git_env=None, ignored=False):
    """The text of a named path as git resolves it (globs, pathspec magic, a folder). ignored: git add -f, so files
    .gitignore names are listed too. A path that still holds a variable or matches nothing raises Unreadable; past
    SCAN_FILES files or SCAN_BYTES bytes it raises TooBig."""
    path = os.path.expanduser(expand(path, cwd))
    if '$' in path:
        raise Unreadable(f'the path {path[:80]} holds a variable')
    path = unmark(path)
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
            text = added_lines(diff) + '\n' + ctx.text   # the message, and any file text typed in the command
            for c, g, p, f in [(cwd, globals_, p, False) for p in paths] + ctx.added:
                full = c
                for j, option in enumerate(g):
                    full = full_path(g[j + 1], ctx, full) if option == '-C' else full
                full = full_path(p, ctx, full)
                if any(w == full or w.startswith(full + os.sep) for w in ctx.written):
                    raise Unreadable(f'an earlier step of the same command writes {p[:80]}')
                if full not in ctx.literal or os.path.exists(full):
                    text += '\n' + read_paths(c, g, p, env, f)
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


def analyse(hook):
    tool, args = hook['tool_name'], hook.get('tool_input')
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise Unreadable('tool_input is not an object')
    cwd = hook.get('cwd') or os.getcwd()
    if not isinstance(cwd, str):
        raise Unreadable('cwd is not a string')
    ctx = Ctx(cwd, str(args.get('command') if tool == 'Bash' else args))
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
    if ctx.surface:
        effects, blocked = ', '.join(unmark(e) for e in dict.fromkeys(ctx.surface)), level_blocks(hook)
        if set(ctx.surface) <= ctx.unread:
            return ('deny', f'This did not run, because the hook could not read it ({effects}).' + CARRY_ON) if blocked \
                else ('ask', f'The hook could not read this ({effects}), so it needs the user\'s yes.' + CARRY_ON)
        if blocked:
            return 'deny', f'Always surface effect ({effects}).' + WAITS
        return 'ask', f'Always surface effect ({effects}): it needs the user\'s yes.'
    return None


def main():
    try:
        hook = json.loads(sys.stdin.read())
        got = check(hook)
    except Exception as e:   # fail closed: the call is refused when it cannot be read
        print(f'invariants hook: could not check this call ({type(e).__name__}: {str(e)[:200]}), so it is refused.' + CARRY_ON,
              file=sys.stderr)
        sys.exit(2)
    if got:
        print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': got[0],
                                                 'permissionDecisionReason': got[1]}}))
    sys.exit(0)


if __name__ == '__main__':
    main()
