#!/usr/bin/env python3
"""PreToolUse hook for the invariants, main chat and subagents alike. It fails closed.

Every level: refuses sweeping git (reset --hard, checkout ., stash, clean, add -A, commit -a and the like), git worktree
add, and a git commit whose staged diff or named paths hold a known secret pattern.
Always surface effects (push, publish, deploy, billable cloud creates, outward gh and MCP calls, edits of an ADR marked
`Invariant: yes`): asks the user under hands on, refuses under hands off or in an unattended run.

It reads the command as the shell would split it, following bash -c, eval, $(...), backticks, subshells, sudo, env and
VAR=val prefixes, and skips quoted text, here-documents and comments, so a message that only mentions a command passes.
It matches strings: a script, an alias, a variable holding the command or a built up name gets past.
Any error while reading a call exits 2, and the hook is registered with onFailure block.
"""
import json, os, re, shlex, subprocess, sys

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
    r'flit|hatch)(?![\w-])|decisions', re.I)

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
WRAPPERS = {'sudo': 'ughpCDrtUT', 'doas': 'uC', 'env': 'uCS', 'nice': 'n', 'nohup': '', 'time': '', 'command': '',
            'builtin': '', 'exec': 'a', 'stdbuf': 'ioe', 'timeout': 'sk', 'caffeinate': 'wt', 'xargs': 'IinPLdEsa',
            'unbuffer': '', 'noglob': '', 'then': '', 'do': '', 'else': '', 'elif': '', 'if': '', 'while': '',
            'until': '', '!': '', '{': '', 'watch': 'nd'}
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
PUBLISH = {'npm': {'publish', 'unpublish'}, 'pnpm': {'publish'}, 'bun': {'publish'}, 'twine': {'upload'},
           'cargo': {'publish', 'yank'}, 'gem': {'push', 'yank'}, 'poetry': {'publish'}, 'uv': {'publish'},
           'flit': {'publish'}, 'hatch': {'publish'}}
GH = {'pr': {'create', 'merge', 'comment', 'review', 'close', 'edit', 'ready', 'reopen'},
      'issue': {'create', 'comment', 'close', 'edit', 'delete', 'reopen', 'transfer', 'lock', 'unlock', 'pin', 'unpin'},
      'release': {'create', 'upload', 'delete', 'edit', 'delete-asset'},
      'repo': {'create', 'delete', 'edit', 'rename', 'archive', 'unarchive', 'fork', 'sync', 'deploy-key'},
      'gist': {'create', 'delete', 'edit'}, 'workflow': {'run', 'enable', 'disable'}, 'run': {'rerun', 'cancel', 'delete'},
      'secret': {'set', 'delete', 'remove'}, 'variable': {'set', 'delete'}, 'label': {'create', 'edit', 'delete', 'clone'},
      'cache': {'delete'}}
MCP_OUTWARD = {'send', 'post', 'publish', 'deploy', 'delete', 'remove', 'trash', 'share', 'unshare', 'comment', 'reply',
               'forward', 'merge', 'upload', 'invite', 'tweet', 'transfer', 'push', 'redeploy', 'rollback', 'promote',
               'destroy', 'purge', 'revoke', 'submit'}
MCP_CREATE_OUTWARD = {'pull', 'issue', 'release', 'repository', 'repo', 'gist', 'deployment', 'webhook', 'message',
                      'invite'}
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
        self.commits = []                  # (cwd, git globals, named paths)


# ---- shell reading

def prepare(text):
    """Drops comments and here-document bodies outside quotes, and turns backticks into $(...). Returns the text and
    the bodies, each left as a \\x00<n> word after its << so the reader can tell which command it feeds."""
    out, bodies, pending = [], [], []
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
        elif text.startswith('<<', i) and not text.startswith('<<<', i):
            m = re.compile(r'<<(-?)[ \t]*(?:\'([^\'\n]*)\'|"([^"\n]*)"|\\?([\w.-]+))').match(text, i)
            if m:
                word = m.group(2) if m.group(2) is not None else m.group(3) if m.group(3) is not None else m.group(4)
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
    return ''.join(out), bodies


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
    text, bodies = prepare(text.replace('\\\n', ''))
    if not PREFILTER.search(text) and not any(PREFILTER.search(b) for b in bodies):
        return
    segment, redirects = [], []
    toks = tokens(text) + [';']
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
                simple(segment, redirects, bodies, ctx, depth)
            segment, redirects = [], []
        else:
            for inner in inner_substitutions(tok):
                analyse_text(inner, ctx, depth + 1)
            segment.append(tok)
        k += 1


def unwrap(words, ctx, depth):
    """Strips VAR=val prefixes and launchers. Returns the words of the command they run, or None when it went into a
    recursive read (env -S)."""
    while words:
        w = words[0]
        name = os.path.basename(w).lower()
        if re.match(r'[A-Za-z_]\w*=', w):
            words = words[1:]
            continue
        if name not in WRAPPERS:
            return words
        valued, rest = WRAPPERS[name], words[1:]
        while rest and rest[0].startswith('-') and len(rest[0]) > 1:
            opt = rest.pop(0)
            if opt == '--':
                break
            if name == 'env' and opt.startswith('-S'):
                split = opt[2:] or (rest.pop(0) if rest else '')
                analyse_text(split + ' ' + ' '.join(shlex.quote(r) for r in rest), ctx, depth + 1)
                return None
            if not opt.startswith('--') and opt[-1] in valued and rest:
                rest.pop(0)
        if name == 'timeout' and rest:
            rest = rest[1:]   # the duration
        while name == 'env' and rest and re.match(r'[A-Za-z_]\w*=', rest[0]):
            rest = rest[1:]
        words = rest
    return words


def simple(words, redirects, bodies, ctx, depth):
    words = unwrap(list(words), ctx, depth)
    for op, target in redirects:
        if '>' in op:
            adr_target(target, ctx)
    if not words:
        return
    name, args = os.path.basename(words[0]).lower(), words[1:]
    if name in SHELLS:
        for idx, a in enumerate(args):
            if a.startswith('-') and not a.startswith('--') and 'c' in a[1:]:
                if idx + 1 < len(args):
                    analyse_text(args[idx + 1], ctx, depth + 1)
                return
            if not a.startswith('-') and not a.startswith('+'):
                break   # a script: not read
        for op, target in redirects:
            if op.startswith('<<') and target.startswith('\x00'):
                analyse_text(bodies[int(target[1:])], ctx, depth + 1)
        return
    if name == 'eval':
        analyse_text(' '.join(args), ctx, depth + 1)
        return
    if name == 'cd':
        dest = next((a for a in args if not a.startswith('-')), None)
        if dest and '$' not in dest:
            ctx.cwd = os.path.normpath(os.path.join(ctx.cwd, os.path.expanduser(dest)))
        return
    if name == 'git':
        git(args, ctx)
    elif name in PUBLISH:
        verb = next((a for a in args if not a.startswith('-')), '')
        if verb in PUBLISH[name]:
            ctx.surface.append(f'{name} {verb}')
    elif name == 'yarn':
        plain = [a for a in args if not a.startswith('-')]
        if plain[:1] == ['publish'] or plain[:2] == ['npm', 'publish']:
            ctx.surface.append('yarn publish')
    elif name in ('docker', 'podman'):
        plain = [a for a in args if not a.startswith('-')]
        if 'push' in plain[:2] or (plain[:1] == ['buildx'] and '--push' in args):
            ctx.surface.append(f'{name} push')
    elif name in CLOUD:
        cloud(name, args, ctx)
    elif name == 'gh':
        gh(args, ctx)
    if name in WRITERS_ALL or (name in ('sed', 'perl') and any(
            a == '--in-place' or (a.startswith('-') and not a.startswith('--') and 'i' in a) for a in args)):
        for a in args:
            adr_target(a, ctx)
    elif name in WRITERS_LAST and args:
        adr_target(args[-1], ctx)


# ---- git

def short(arg):
    return arg.startswith('-') and not arg.startswith('--') and len(arg) > 1


def git(args, ctx):
    globals_, i = [], 0
    while i < len(args) and args[i].startswith('-'):
        a = args[i]
        if a in GIT_VALUED and i + 1 < len(args):
            globals_ += [a, args[i + 1]]
            i += 2
            continue
        globals_.append(a)
        i += 1
    if i >= len(args):
        return
    sub, rest = args[i].lower(), args[i + 1:]
    shown = 'git ' + ' '.join([sub, *rest])[:60]

    def sweep(what=None):
        ctx.deny.append(f'`{what or shown}`' + SWEEP_REASON)

    if sub == 'reset' and '--hard' in rest:
        return sweep()
    if sub == 'checkout':
        if any(a in ('-f', '--force') or (short(a) and 'f' in a.split('b')[0].split('B')[0]) for a in rest) \
                or any(a in SWEEP_PATHS for a in rest):
            return sweep()
    if sub == 'switch' and any(a in ('-f', '--force', '--discard-changes') or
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
        if not paths or any(p in SWEEP_PATHS for p in paths):
            return sweep()
    if sub == 'stash':
        verb = next((a for a in rest if not a.startswith('-')), None)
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
            elif ended or not a.startswith('-'):
                paths.append(a)
        if any(p in SWEEP_PATHS for p in paths):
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
            if a == '--all':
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
        if any(p in SWEEP_PATHS for p in paths):
            return sweep()
        ctx.commits.append((ctx.cwd, globals_, paths))
    if sub in ('push', 'send-email'):
        ctx.surface.append(f'git {sub}')


# ---- other tools

def cloud(name, args, ctx):
    words = [a for a in args if not a.startswith('-')][:4]
    if name == 'vercel':
        if args[:1] in (['--help'], ['-h'], ['--version'], ['-v']):
            return
        if not words or words[0].lower() not in VERCEL_LOCAL:
            ctx.surface.append('vercel ' + (words[0] if words else 'deploy'))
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
    words = [a for a in args if not a.startswith('-')]
    if len(words) >= 2 and words[1] in GH.get(words[0], ()):
        ctx.surface.append(f'gh {words[0]} {words[1]}')
        return
    if words[:1] != ['api']:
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
    return bool(words & MCP_OUTWARD) or ('create' in words and bool(words & MCP_CREATE_OUTWARD))


def invariant_adr(path, cwd):
    if not isinstance(path, str) or not path or 'decisions' not in path or '$' in path:
        return False
    full = os.path.realpath(os.path.join(cwd, os.path.expanduser(path)))
    if 'decisions' not in full.split(os.sep)[:-1] or not os.path.isfile(full):
        return False
    parts = full.split(os.sep)
    if parts[parts.index('decisions') - 1] != 'docs':
        return False
    with open(full, errors='replace') as f:
        head = ''.join(f.readline() for _ in range(10))
    return bool(INVARIANT.search(head))


def adr_target(path, ctx):
    if invariant_adr(path, ctx.cwd):
        ctx.surface.append(f'a change to the invariant ADR {os.path.basename(path)}')


# ---- secrets

def secret_hits(text):
    return sorted({label for label, pattern in SECRETS if pattern.search(text)})


def git_run(cwd, globals_, args):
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
    env = dict(os.environ, GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0', GIT_NO_LAZY_FETCH='1')
    try:
        r = subprocess.run(['git', *safe, *keep, *args], cwd=cwd, capture_output=True, text=True, errors='replace',
                           timeout=GIT_TIMEOUT, stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        raise Unreadable(f'git: {e}')
    if r.returncode != 0:
        raise Unreadable('git: ' + (r.stderr.strip().splitlines() or ['failed'])[-1][:200])
    return r.stdout


def read_paths(cwd, globals_, path):
    """The text of a named path: a file, or the files under a folder, within the caps."""
    base = cwd
    for j, g in enumerate(globals_):
        if g == '-C' and j + 1 < len(globals_):
            base = os.path.join(base, globals_[j + 1])
    full = os.path.join(base, os.path.expanduser(path))
    files = [full] if os.path.isfile(full) else []
    for d, dirs, names in os.walk(full) if not files else ():
        dirs[:] = [x for x in dirs if x != '.git']
        files += [os.path.join(d, f) for f in names]
        if len(files) > SCAN_FILES:
            break
    out, total = [], 0
    for f in files[:SCAN_FILES]:
        if total > SCAN_BYTES or not os.path.isfile(f):
            continue
        with open(f, 'rb') as fh:
            data = fh.read(SCAN_BYTES - total + 1)
        total += len(data)
        out.append(data.decode('utf-8', 'replace'))
    return '\n'.join(out)


def scan_commits(ctx):
    for cwd, globals_, paths in ctx.commits:
        try:
            diff = git_run(cwd, globals_, ['diff', '--cached', '--no-color', '--no-ext-diff', '--no-textconv', '-U0'])
            text = '\n'.join(l[1:] for l in diff.splitlines() if l.startswith('+') and not l.startswith('+++'))
            named = [(cwd, globals_, p) for p in paths] + ctx.added
            text += '\n' + '\n'.join(read_paths(c, g, p) for c, g, p in named)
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
