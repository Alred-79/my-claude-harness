#!/usr/bin/env python3
"""PreToolUse hook for the invariants, main chat and subagents alike. It fails closed.

Every level: refuses sweeping git (reset --hard, checkout ., stash, clean, add -A, commit -a and the like), git worktree
add, and a git commit whose staged diff or named paths hold a known secret pattern.
Always surface effects (push, publish, deploy, billable cloud creates, outward gh and MCP calls, edits of an ADR marked
`Invariant: yes`): asks the user under hands on, refuses under hands off or in an unattended run.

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
It matches strings: a script file, an alias or function it cannot see (shell aliases, git config aliases), a variable
holding the command, a built up name, or a program that runs commands itself (python -c, make) gets past.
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
    r'xargs|parallel|flock|tmux|screen|declare|typeset|local|readonly)(?![\w-])|(?<![\w-])cd\s+-|GIT_\w*=|'
    r'(?:^|[\s;&|(])\.(?=\s)', re.I)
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
GIT_VALUED = {'-C', '-c', '--git-dir', '--work-tree', '--namespace', '--super-prefix', '--config-env'}
SHELLS = {'bash', 'sh', 'zsh', 'dash', 'ksh', 'fish'}
# Launchers that run the command after them, with the options of theirs that take a value.
WRAPPERS = {'sudo': 'ughpCDrtUT', 'doas': 'uC', 'env': 'uCS', 'nice': 'n', 'nohup': '', 'time': 'fo', 'command': '',
            'builtin': '', 'exec': 'a', 'stdbuf': 'ioe', 'timeout': 'sk', 'caffeinate': 'wt', 'xargs': 'IinPLdEsa',
            'unbuffer': '', 'noglob': '', 'then': '', 'do': '', 'else': '', 'elif': '', 'if': '', 'while': '',
            'until': '', '!': '', '{': '', 'watch': 'nd', 'npx': 'p', 'bunx': 'p', 'pnpx': 'p', 'coproc': '',
            'parallel': 'jS'}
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
GH = {'pr': {'create', 'merge', 'comment', 'review', 'close', 'edit', 'ready', 'reopen'},
      'issue': {'create', 'comment', 'close', 'edit', 'delete', 'reopen', 'transfer', 'lock', 'unlock', 'pin', 'unpin'},
      'release': {'create', 'upload', 'delete', 'edit', 'delete-asset'},
      'repo': {'create', 'delete', 'edit', 'rename', 'archive', 'unarchive', 'fork', 'sync', 'deploy-key'},
      'gist': {'create', 'delete', 'edit'}, 'workflow': {'run', 'enable', 'disable'}, 'run': {'rerun', 'cancel', 'delete'},
      'secret': {'set', 'delete', 'remove'}, 'variable': {'set', 'delete'}, 'label': {'create', 'edit', 'delete', 'clone'},
      'cache': {'delete'}, 'codespace': {'create', 'delete', 'edit'},
      'discussion': {'create', 'comment', 'close', 'delete', 'edit'}, 'ruleset': {'create', 'delete', 'edit'},
      'project': {'create', 'delete', 'edit', 'close', 'copy', 'link', 'item-add', 'item-create', 'item-edit',
                  'item-delete', 'item-archive', 'field-create', 'field-delete'}}
MCP_OUTWARD = {'send', 'post', 'publish', 'deploy', 'delete', 'remove', 'trash', 'share', 'unshare', 'comment', 'reply',
               'forward', 'merge', 'upload', 'invite', 'tweet', 'transfer', 'push', 'redeploy', 'rollback', 'promote',
               'destroy', 'purge', 'revoke', 'submit'}
MCP_CREATE_OUTWARD = {'pull', 'issue', 'release', 'repository', 'repo', 'gist', 'deployment', 'webhook', 'message',
                      'invite', 'event', 'events', 'page', 'pages'}
MCP_SCHEDULED = {'message', 'messages', 'email', 'post', 'tweet', 'send'}   # with schedule: sent later
ARTIFACT_OUTWARD = {'delete', 'remove', 'trash', 'share', 'unshare', 'send', 'post', 'comment'}
WRITERS_ALL = {'tee', 'rm', 'unlink', 'truncate', 'mv', 'shred'}
WRITERS_LAST = {'cp', 'ln', 'install', 'rsync'}
INVARIANT = re.compile(r'^[\s*_>#-]*invariant[\s*_]*:[\s*_]*yes\b', re.I | re.M)


class Unreadable(Exception):
    """The call could match and cannot be read: fail closed."""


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


def opaque(ctx, what):
    """A form the hook does not read: an always surface step, named."""
    ctx.surface.append(f'{what}, which the hook does not read')


# ---- shell reading

def prepare(text):
    """Drops comments and here-document bodies outside quotes, and turns backticks into $(...). Returns the text, the
    bodies, each left as a \\x00<n> word after its << so the reader can tell which command it feeds, and the indexes
    of the bodies whose delimiter was unquoted (the shell runs their substitutions)."""
    out, bodies, pending, live = [], [], [], []
    i, n, quote, tick = 0, len(text), None, False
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
            continue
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
        elif c == '#' and (i == 0 or text[i - 1] in ' \t\n;&|()'):
            while i < n and text[i] != '\n':
                i += 1
            continue
        elif text.startswith('<<<', i):   # a here-string: its word stays in the text
            out.append('<<<')
            i += 3
            continue
        elif text.startswith('<<', i):
            m = re.compile(r'<<(-?)[ \t]*(?:\'([^\'\n]*)\'|"([^"\n]*)"|(\\?)([\w.-]+))').match(text, i)
            if m:
                word = m.group(2) if m.group(2) is not None else m.group(3) if m.group(3) is not None else m.group(5)
                if m.group(5) is not None and not m.group(4):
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


def tokens(text):
    lex = shlex.shlex(text, posix=True, punctuation_chars='();<>|&\n')
    lex.whitespace, lex.whitespace_split, lex.commenters = ' \t\r', True, ''
    try:
        return list(lex)
    except ValueError as e:   # an unclosed quote
        raise Unreadable(str(e))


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


def analyse_text(text, ctx, depth=0):
    if depth > MAX_DEPTH:
        raise Unreadable('nested too deep')
    text, bodies, live = prepare(text.replace('\\\n', ''))
    bare = re.sub(r'[\'"\\]', '', text)
    if not any(p.search(t) for p in (PREFILTER, OPAQUE_PRE) for t in (text, bare)) and \
            not any(INTERP_PRE.search(t) for t in (text, bare) if '|' in t or '<' in t) and \
            not any(PREFILTER.search(b) for b in bodies):
        return
    for index in live:   # an unquoted here-document runs its $(...) and backticks, whatever command it feeds
        body = re.sub(r'`([^`]*)`', r'$(\1)', bodies[index])
        for inner in inner_substitutions(body):
            analyse_text(inner, ctx, depth + 1)
    segment, redirects, piped, fed = [], [], None, False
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
                simple(segment, redirects, bodies, ctx, depth, piped, fed or '<(' in tok)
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
        if name not in WRAPPERS:
            return words
        ctx.via.add(name)
        valued, rest = WRAPPERS[name], words[1:]
        while rest and rest[0].startswith('-') and len(rest[0]) > 1:
            opt = rest.pop(0)
            if opt == '--':
                break
            if opt.startswith('--'):
                long_valued, long_flags = WRAPPERS_LONG.get(name, (set(), set()))
                key = opt.split('=', 1)[0]
                if key not in long_valued and key not in long_flags:
                    opaque(ctx, f'{name} {key}: a launcher option the hook does not know')
                    return None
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
            if name == 'env' and opt.startswith('-S'):
                split = opt[2:] or (rest.pop(0) if rest else '')
                analyse_text(split + ' ' + ' '.join(shlex.quote(r) for r in rest), ctx, depth + 1)
                return None
            if opt[-1] in valued and rest:
                rest.pop(0)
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
    if re.search(r'\s', words[0]):
        opaque(ctx, f'`{words[0][:40]}` as a single word command string')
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
                        analyse_text(a, ctx, depth + 1)
            elif j < len(args):
                analyse_text(args[j], ctx, depth + 1)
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
        inline = any(a in ('--eval', '--print') or (short(a) and any(ch in a for ch in 'cemEr')) for a in args)
        if fed and not inline and stdin_code(args, lambda op: '.' in op or '/' in op):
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
    verb = next((a for a in args if not a.startswith('-')), None)
    if name in ('npm', 'pnpm', 'yarn', 'bun') and verb in RUNNER_VERBS:
        opaque(ctx, f'the package runner {name} {verb}')
        rest = args[args.index(verb) + 1:]
        while rest and rest[0].startswith('-'):
            rest = rest[1:]
        return simple(rest, [], bodies, ctx, depth + 1)
    if name == 'git':
        git(args, ctx, depth)
    elif name in PUBLISH:
        plain = [a for a in args if not a.startswith('-')]
        verb = next((a for a in plain[:3] if a in PUBLISH[name]), None)
        if verb is None and name == 'npm' and len(plain[0] if plain else '') >= 2 and 'publish'.startswith(plain[0]):
            verb = 'publish'   # npm takes an abbreviated verb
        if verb:
            ctx.surface.append(f'{name} {verb}')
    elif name == 'yarn':
        if 'publish' in [a for a in args if not a.startswith('-')]:
            ctx.surface.append('yarn publish')
    elif name in ('docker', 'podman'):
        plain = [a for a in args if not a.startswith('-')]
        if 'push' in plain[:2] or (plain[:1] in (['buildx'], ['build']) and '--push' in args):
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
        into(args, ctx)


def into(args, ctx):
    """cp, mv, ln, install and rsync into a folder (the last word, or -t): the file each source lands on."""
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
    if folder and os.path.isdir(os.path.join(ctx.cwd, os.path.expanduser(folder))):
        for src in sources:
            adr_target(os.path.join(folder, os.path.basename(src.rstrip('/'))), ctx)


# ---- git

def short(arg):
    return arg.startswith('-') and not arg.startswith('--') and len(arg) > 1


def lopt(arg, *names):
    """A long option as git reads it: any prefix of one of the names, with or without =value."""
    arg = arg.split('=', 1)[0]
    return len(arg) > 2 and arg.startswith('--') and any(n.startswith(arg) for n in names)


def expand(path, cwd):
    """The working folder and home spelled as variables, which the shell would fill in."""
    for v in ('$(pwd)', '${PWD}', '$PWD'):
        path = path.replace(v, cwd)
    return path.replace('${HOME}', '~').replace('$HOME', '~')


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
    bare = rest.replace('*', '')
    if not bare.strip('/') or os.path.normpath(bare) in ('.', '/'):
        return True   # empty, '.', or wildcards only
    if 'top' in words:
        return False
    full = os.path.normpath(os.path.join(base, os.path.expanduser(bare)))
    return full == base or base.startswith(full.rstrip(os.sep) + os.sep)


def sweeping(paths, base):
    excluded = [p for p in paths if 'exclude' in magic(p)[0]]
    return any(wide(p, base) for p in paths) or (excluded and len(excluded) == len(paths))


def git(args, ctx, depth=0):
    if depth > MAX_DEPTH:
        raise Unreadable('nested too deep')
    globals_, aliases, i = [], {}, 0
    while i < len(args) and args[i].startswith('-'):
        a = args[i]
        if a[:2] in ('-C', '-c') and len(a) > 2:   # glued value
            args = [*args[:i], a[:2], a[2:], *args[i + 1:]]
            a = args[i]
        if a in GIT_VALUED and i + 1 < len(args):
            globals_ += [a, args[i + 1]]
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
    if sub in aliases:   # an alias set in this command
        value = aliases[sub]
        if value.startswith('!'):
            return analyse_text(value[1:] + ' ' + ' '.join(shlex.quote(r) for r in rest), ctx, depth + 1)
        try:
            return git([*globals_, *shlex.split(value), *rest], ctx, depth + 1)
        except ValueError as e:
            raise Unreadable(str(e))
    shown = 'git ' + ' '.join([sub, *rest])[:60]
    if ctx.lost and (sub in ('commit', 'commit-tree') or any(lopt(a, '--continue') for a in rest)):
        ctx.deny.append(f'`{shown}`: an earlier cd in this command goes to a folder the hook could not tell, so it '
                        'could not read what this would commit, and it is refused. cd to a plain path and try again.')
        return
    base, rooted = ctx.cwd, not ctx.lost
    for j, g in enumerate(globals_):
        if g == '-C' and j + 1 < len(globals_):
            base = os.path.normpath(os.path.join(base, os.path.expanduser(globals_[j + 1])))
            rooted = rooted or os.path.isabs(os.path.expanduser(globals_[j + 1]))
    env = {**ctx.env, **ctx.cmd_env}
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
    if sub == 'worktree' and next((a for a in rest if not a.startswith('-')), None) == 'add':
        ctx.deny.append('`git worktree add`: this harness uses no worktrees, so it is refused at every level. Work in '
                        'the one copy and stage named paths only. The user can run it themselves if they want it.')
        return
    if sub == 'add':
        paths, ended = [], False
        for a in rest:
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
        ctx.added += [(ctx.cwd, globals_, p) for p in paths]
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
        if any(a.startswith('--pathspec-from-file') for a in rest):
            opaque(ctx, f'git {sub} --pathspec-from-file, a pathspec')
        for k, p in enumerate(named):
            if p.startswith(':') or any(c in p for c in '*?['):
                opaque(ctx, f'the git pathspec {p[:60]} with magic or a wildcard')
                continue
            adr_target(p, ctx, tree=not (sub == 'mv' and k == len(named) - 1), base=base if rooted else None)
    if sub in ('push', 'send-email'):
        ctx.surface.append(f'git {sub}')
    if sub in ('subtree', 'lfs') and [a for a in rest if not a.startswith('-')][:1] == ['push']:
        ctx.surface.append(f'git {sub} push')


# ---- other tools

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
    if not words or words[0].lower() in CLOUD_LOCAL or (name == 'helm' and words[0] == 'repo'):
        return
    for w in words:
        for part in w.lower().split(':'):
            if part in MUTATING or (part == 'run' and name in ('kubectl', 'fly', 'flyctl')) or \
                    (name == 'aws' and part.startswith(AWS_PREFIXES)):
                ctx.surface.append(f'{name} {" ".join(words[:words.index(w) + 1])}')
                return


def gh(args, ctx):
    words = [a for j, a in enumerate(args) if not a.startswith('-') and
             (j == 0 or args[j - 1] not in ('-R', '--repo', '--hostname'))]
    if len(words) >= 2 and words[1] in GH.get(words[0], ()):
        ctx.surface.append(f'gh {words[0]} {words[1]}')
        return
    if words[:1] != ['api']:
        return
    if 'graphql' in words[1:]:   # a read only when the query is on the command line and is no mutation
        values = [v for j, a in enumerate(args) for v in
                  ([args[j + 1]] if a in ('-f', '-F', '--field', '--raw-field') and j + 1 < len(args) else
                   [a[2:]] if re.match(r'-[fF].', a) else
                   [a.split('=', 1)[1]] if a.startswith(('--field=', '--raw-field=')) else [])]
        query = [v.split('=', 1)[1] for v in values if v.startswith('query=')]
        if not query or any(a == '--input' or a.startswith('--input=') for a in args) or \
                any('=' in v and v.split('=', 1)[1].startswith('@') for v in values) or \
                any('$' in v for v in values) or any('mutation' in a.lower() for a in args):
            ctx.surface.append('gh api graphql')
        return
    method = None
    for j, a in enumerate(args):
        if a in ('-X', '--method') and j + 1 < len(args):
            method = args[j + 1]
        elif a.startswith('-X') and len(a) > 2:
            method = a[2:]
        elif a.startswith('--method='):
            method = a.split('=', 1)[1]
    fields = any(a in ('-f', '-F', '--field', '--raw-field', '--input') or re.match(r'-[fF]\w', a) or
                 a.startswith(('--field=', '--raw-field=', '--input=')) for a in args)
    if method is None and fields:
        graphql = len(words) > 1 and words[1] == 'graphql'
        method = 'POST' if not graphql or any('mutation' in a for a in args) else 'GET'
    if method and method.upper() in ('POST', 'PUT', 'PATCH', 'DELETE'):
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
        return
    for p in (glob.glob(path) if any(c in path for c in '*?[') else [path]):
        full = os.path.realpath(p)
        found = invariant_adr(full) or (adr_under(full) if tree and os.path.isdir(full) else False)
        if found:
            ctx.surface.append(f'a change to the invariant ADR {os.path.basename(full)}')
            return
        if found is None:
            opaque(ctx, f'a delete of {path[-60:]}, a folder too big to search for an invariant ADR')
            return


# ---- secrets

def secret_hits(text):
    return sorted({label for label, pattern in SECRETS if pattern.search(text)})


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
        r = subprocess.run(['git', *safe, *keep, *args], cwd=cwd, capture_output=True, text=True, errors='replace',
                           timeout=GIT_TIMEOUT, stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unreadable(f'git: {e}')
    if r.returncode != 0:
        raise Unreadable('git: ' + (r.stderr.strip().splitlines() or ['failed'])[-1][:200])
    return r.stdout


def read_paths(cwd, globals_, path, git_env=None):
    """The text of a named path as git resolves it (globs, pathspec magic, a folder), within the caps. A path that
    still holds a variable or matches nothing cannot be read, so it raises Unreadable."""
    path = os.path.expanduser(expand(path, cwd))
    if '$' in path:
        raise Unreadable(f'the path {path[:80]} holds a variable')
    listed = git_run(cwd, globals_, ['ls-files', '-z', '--full-name', '--cached', '--others', '--exclude-standard',
                                     '--', path], git_env)
    rels = [r for r in listed.split('\0') if r]
    if not rels:
        raise Unreadable(f'the path {path[:80]} matches no file git knows')
    top = git_run(cwd, globals_, ['rev-parse', '--show-toplevel'], git_env).strip()
    out, total = [], 0
    for rel in rels[:SCAN_FILES]:
        f = os.path.join(top, rel)
        if total > SCAN_BYTES or not os.path.isfile(f):
            continue
        with open(f, 'rb') as fh:
            data = fh.read(SCAN_BYTES - total + 1)
        total += len(data)
        out.append(data.decode('utf-8', 'replace'))
    return '\n'.join(out)


def scan_commits(ctx):
    for cwd, globals_, paths, env in ctx.commits:
        try:
            diff = git_run(cwd, globals_, ['diff', '--cached', '--text', '--no-color', '--no-ext-diff', '--no-textconv',
                                           '-U0'], env)
            text = '\n'.join(l[1:] for l in diff.splitlines() if l.startswith('+') and not l.startswith('+++'))
            named = [(cwd, globals_, p) for p in paths] + ctx.added
            text += '\n' + '\n'.join(read_paths(c, g, p, env) for c, g, p in named)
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
            return 'deny', f'Always surface effect ({effects}).' + WAITS
        return 'ask', f'Always surface effect ({effects}): it needs the user\'s yes.'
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
