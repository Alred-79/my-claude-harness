#!/usr/bin/env python3
"""PreToolUse, Stop and SessionEnd hook: one chat at a time edits a git repo or the config dir.

The first edit (Edit, Write, MultiEdit, NotebookEdit, or a Bash command that clearly writes) claims the folder: the
nearest ancestor with `.git`, else the config dir for a path under it. Another chat's edit there is refused with the
holder named. Workers of the same chat share the claim, since their hook input carries the main chat's session_id.
Reading, paths outside a repo, the scratchpad and the config dir's per-chat folders are never locked.

Released at SessionEnd, at a main-chat Stop with no subagent or background task still running, or after STALE seconds
without an edit by the holder. Escapes: CLAUDE_EDIT_LOCK=off, or delete the lock file (the lock folder is never locked).
Fails open: any error allows the call, and an allowed call prints nothing. No subprocess.
"""
import hashlib, json, os, re, shlex, sys, tempfile, time

STALE = 30 * 60  # seconds without an edit by the holder before anyone may take the lock over
HERE = os.path.dirname(os.path.abspath(__file__))
LOCKS = os.environ.get('CLAUDE_LOCK_DIR') or os.path.join(os.path.dirname(HERE), 'locks')
DEFAULT_SCRATCH = ('/tmp', '/private/tmp', '/var/folders', '/private/var/folders')
SCRATCH = DEFAULT_SCRATCH
# Folders under the config dir that Claude Code or the harness write for one chat or project: never locked.
EXEMPT = ('projects', 'plans', 'todos', 'backups', 'shell-snapshots', 'statsig', 'ide',
          'harness/guard/state', 'harness/guard/queue', 'harness/locks')
EDITS = {'Edit': 'file_path', 'Write': 'file_path', 'MultiEdit': 'file_path', 'NotebookEdit': 'notebook_path'}
GIT_WRITES = {'commit', 'add', 'checkout', 'reset', 'rm', 'mv', 'stash', 'merge', 'rebase', 'restore', 'switch', 'apply',
              'cherry-pick', 'revert', 'pull', 'clean', 'am', 'init', 'clone', 'worktree', 'tag', 'branch', 'commit-tree', 'remote'}
PACKAGERS = {'npm', 'pnpm', 'yarn', 'pip', 'pip3', 'uv', 'bun'}
PACKAGE_WRITES = {'install', 'i', 'add', 'uninstall', 'remove', 'ci', 'update', 'upgrade'}
PREFIXES = {'sudo', 'then', 'do', 'else', '{', '!', 'command', 'exec', 'time', 'nohup', 'env', '$', '`'}


def config_dir():
    return os.path.realpath(os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude'))


def under(path, root):
    """Whether path is root or below it (both already real)."""
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def root_of(path):
    """The folder a path's lock is held on, or None when the path is never locked."""
    p = os.path.realpath(os.path.expanduser(path))
    cfg = config_dir()
    if any(under(p, os.path.realpath(s)) for s in SCRATCH) or under(p, os.path.realpath(LOCKS)):
        return None
    if any(under(p, os.path.join(cfg, rel)) for rel in EXEMPT):
        return None
    if any(under(p, os.path.join(HERE, rel)) for rel in ('state', 'queue')):
        return None
    d = p
    while True:
        if os.path.exists(os.path.join(d, '.git')) or d == cfg:
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


HEREDOC = re.compile(r"""(?<!<)<<(?!<)-?[ \t]*(?:'([^']+)'|"([^"]+)"|\\?([\w.-]+))""")
OPS = set(';&|()<>')
KEEPS_H = ('rsync', 'chown', 'chgrp', 'chmod', 'ln')  # where -h is a real option, not help
OPERAND_WRITERS = {'rm', 'rmdir', 'mkdir', 'touch', 'chmod', 'chown', 'chgrp', 'truncate', 'tee'}
DEST_WRITERS = {'cp', 'mv', 'rsync', 'install', 'ln'}
VALUED = {'mkdir': r'^-m$|^--mode$', 'touch': r'^-[tdr]$|^--(date|reference)$', 'truncate': r'^-[sr]$|^--(size|reference)$',
          'sed': r'^-\w*[ef]$|^--(expression|file)$', 'perl': r'^-\w*[eE]$'}
BRANCH_WRITE, BRANCH_LIST = set('dDmMcCuft'), ('--list', '--contains', '--no-contains', '--merged', '--no-merged',
                                               '--points-at', '--sort', '--format', '--column')
TAG_WRITE = set('asufmFd')


def strip_heredocs(command):
    """The command without its heredoc markers and bodies (a body is text, not commands)."""
    out, ends = [], []
    for line in command.split('\n'):
        if ends:
            if line.strip() == ends[0]:
                ends.pop(0)
            continue
        out.append(HEREDOC.sub('', line))
        ends = [m.group(1) or m.group(2) or m.group(3) for m in HEREDOC.finditer(line)]
    return '\n'.join(out)


def parse(command):
    """The command's simple commands as (words, redirect targets), split at ; & | ( ) and newlines, or None when it does
    not parse. A quoted `>` is a word, not a redirect."""
    text, i = strip_heredocs(command), 0
    n = len(text)
    segs, words, reds, pending = [], [], [], None

    def end():
        nonlocal words, reds, pending
        if words or reds:
            segs.append((words, reds))
        words, reds, pending = [], [], None

    while i < n:
        c = text[i]
        if c in ' \t\r':
            i += 1
        elif c == '\n':
            end()
            i += 1
        elif c == '#':
            while i < n and text[i] != '\n':
                i += 1
        elif c in OPS:
            j = i
            while j < n and text[j] in OPS:
                j += 1
            op, i = text[i:j], j
            if set(op) <= set(';&|()'):
                end()
            elif not op.endswith('('):
                pending = op
        else:
            buf, quoted = [], False
            while i < n and text[i] not in ' \t\r\n' and text[i] not in OPS:
                ch = text[i]
                if ch in '\'"':
                    quoted, j = True, i + 1
                    while j < n and text[j] != ch:
                        if ch == '"' and text[j] == '\\' and j + 1 < n:
                            j += 1
                        buf.append(text[j])
                        j += 1
                    if j >= n:
                        return None
                    i = j + 1
                elif ch == '\\':
                    buf.append(text[i + 1] if i + 1 < n and text[i + 1] != '\n' else '')
                    i += 2
                else:
                    buf.append(ch)
                    i += 1
            word = ''.join(buf)
            if not quoted and word.isdigit() and i < n and text[i] in '<>':
                continue  # the 2 of 2>/dev/null
            if pending:
                if '>' in pending and not pending.endswith('&') and not word.startswith('/dev/'):
                    reds.append(word)
                pending = None
            else:
                words.append(word)
    end()
    return segs


def operands(args, valued=None):
    """The words that are not options (`--` ends them; an option matching `valued` takes the next word)."""
    out, skip, opts = [], False, True
    for a in args:
        if skip:
            skip = False
        elif opts and a == '--':
            opts = False
        elif opts and a.startswith('-') and a != '-':
            skip = bool(valued and re.match(valued, a))
        else:
            out.append(a)
    return out


def option(args, short, long):
    """The value of `-t DIR` / `--target-directory=DIR`-style option, or None."""
    for i, a in enumerate(args):
        if a == short or a == long:
            return args[i + 1] if i + 1 < len(args) else None
        if a.startswith(long + '='):
            return a.split('=', 1)[1]
    return None


def git_read_only(sub, a):
    opts = [x for x in a if x.startswith('-')]
    words = [x for x in a if not x.startswith('-')]
    short = set(''.join(x[1:] for x in opts if not x.startswith('--')))
    if sub == 'stash':
        return bool(a) and a[0] in ('list', 'show')
    if sub == 'worktree':
        return bool(a) and a[0] == 'list'
    if sub == 'remote':
        return not words or words[0] in ('show', 'get-url')
    if sub == 'branch':
        write = short & BRANCH_WRITE or any(x.startswith(('--delete', '--move', '--copy', '--force', '--track', '--set-upstream',
                                                          '--unset-upstream', '--edit-description')) for x in opts)
        listing = 'l' in short or any(x.startswith(BRANCH_LIST) for x in opts)
        return not write and (listing or not words)
    if sub == 'tag':
        write = short & TAG_WRITE or any(x.startswith(('--delete', '--annotate', '--sign', '--force', '--message', '--file',
                                                      '--local-user')) for x in opts)
        listing = short & set('lnv') or any(x.startswith(BRANCH_LIST + ('--verify', '--points-at')) for x in opts)
        return not write and (bool(listing) or not words)
    return False


def seg_targets(words, here, out):
    """Adds to `out` the paths one simple command writes (relative ones resolved against `here`), and returns the
    folder the next command runs in. Reads, `--help`, and paths the command only reads are not targets."""
    resolve = lambda p: os.path.join(here, os.path.expanduser(p))
    w = list(words)
    while w and (w[0] in PREFIXES or re.match(r'^[A-Za-z_]\w*=', w[0])):
        w.pop(0)
    piped = bool(w) and w[0] == 'xargs'
    if piped:
        w.pop(0)
        while w and w[0].startswith('-'):
            w.pop(0)
    if not w:
        return here
    name, args = os.path.basename(w[0]), w[1:]
    if name == 'cd':
        if not args:
            return os.path.expanduser('~')
        return here if args[0].startswith('-') or '$' in args[0] else resolve(args[0])
    if '--help' in args or ('-h' in args and name not in KEEPS_H):
        return here
    picks = []
    if name in OPERAND_WRITERS:
        picks = operands(args, VALUED.get(name))
        if name in ('chown', 'chgrp'):
            picks = picks[1:]
        elif name == 'chmod':
            picks = [a for a in args if not re.match(r'^-[RvfhHLPc]+$|^--', a)][1:]
        if piped and not picks:
            picks = ['.']
    elif name in ('sed', 'perl') and any(re.match(r'^-\w*i', a) or a.startswith('--in-place') for a in args):
        picks = [a for a in operands(args, VALUED[name]) if a]
        if not any(re.match(VALUED[name], a) for a in args):
            picks = picks[1:]  # the first is the script
    elif name in DEST_WRITERS:
        tdir = option(args, '-t', '--target-directory')
        ops = operands(args, r'^-t$|^--target-directory$')
        if tdir:
            picks = [tdir]
        elif name == 'install' and ('-d' in args or '--directory' in args):
            picks = ops
        elif len(ops) > 1:
            picks = ops[-1:]
        elif name == 'ln' and ops:
            picks = ['.']
    elif name == 'dd':
        picks = [a[3:] for a in args if a.startswith('of=')]
    elif name in ('unzip', 'patch'):
        picks = [option(args, '-d', '--directory') or '.']
    elif name == 'git':
        rest, there = list(args), here
        while rest and rest[0].startswith('-'):
            if rest[0] in ('-C', '-c') and len(rest) > 1:
                if rest[0] == '-C' and '$' not in rest[1]:
                    there = os.path.join(there, os.path.expanduser(rest[1]))
                rest = rest[2:]
            else:
                rest = rest[1:]
        if rest and rest[0] in GIT_WRITES and not git_read_only(rest[0], rest[1:]):
            out.append(there)
    elif name in PACKAGERS and args and args[0] in PACKAGE_WRITES:
        picks = ['.']
    out += [resolve(p) for p in picks if p and '$' not in p and '`' not in p and not re.match(r'^[^/]*:', p)]
    return here


def bash_targets(command, cwd):
    """The paths a shell command writes: redirect targets, the operands of rm/touch/mkdir/tee/sed -i and the like, only
    the destination of cp/mv/rsync/install/ln, and the working folder (after any `cd`, or `git -C DIR`) for git and
    package managers. Relative paths resolve against the folder the `cd`s so far lead to. Exotic writes (python -c,
    scripts, variables) are not caught."""
    out, here = [], cwd
    for words, reds in parse(command) or []:
        out += [os.path.join(here, os.path.expanduser(r)) for r in reds if '$' not in r]
        here = seg_targets(words, here, out)
    return out


def targets(hook):
    tool, args, cwd = hook.get('tool_name'), hook.get('tool_input') or {}, hook.get('cwd') or os.getcwd()
    if tool in EDITS:
        path = args.get(EDITS[tool])
        return [os.path.join(cwd, os.path.expanduser(path))] if isinstance(path, str) and path else []
    if tool == 'Bash':
        return bash_targets(str(args.get('command') or ''), cwd)
    return []


def lock_path(root):
    return os.path.join(LOCKS, hashlib.sha1(root.encode()).hexdigest()[:16] + '.json')


def read(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) and isinstance(d.get('last'), (int, float)) else None
    except (OSError, ValueError):
        return None


def save(path, data):
    fd, tmp = tempfile.mkstemp(dir=LOCKS, prefix='.tmp-')
    with os.fdopen(fd, 'w') as f:
        json.dump(data, f)
    os.replace(tmp, path)


def all_locks():
    """Held under one flock for all chats, so two first edits at once cannot both claim."""
    os.makedirs(LOCKS, exist_ok=True)
    f = open(os.path.join(LOCKS, '.lock'), 'w')
    try:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX)
    except ImportError:  # no lock on Windows: best effort
        pass
    return f


def spawns(session):
    """The session's spawn records from route.py's state, or []."""
    import route
    name = 'spawns-' + re.sub(r'[^\w-]', '', str(session))[:100] + '.json'
    try:
        with open(os.path.join(route.STATE, name)) as f:
            return route, json.load(f).get('spawns') or []
    except (OSError, ValueError, AttributeError):
        return route, []


def task(hook):
    """A short description of the claimer's task, from what is already stored. Never raises."""
    try:
        if hook.get('agent_id'):
            route, log = spawns(hook.get('session_id'))
            for s in log:
                if s.get('child') == hook['agent_id']:
                    return str(s.get('prompt') or '')[:80]
            return ''
        with open(hook['transcript_path'], 'rb') as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 65536))
            lines = f.read().splitlines()
        for line in reversed(lines):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            content = (d.get('message') or {}).get('content') if d.get('type') == 'user' else None
            if isinstance(content, list):
                content = ' '.join(c.get('text', '') for c in content if isinstance(c, dict) and c.get('type') == 'text')
            text = ' '.join(str(content or '').split())
            if text and not text.startswith('<'):
                return text[:80]
    except Exception:
        pass
    return ''


def fresh(held, now):
    """Whether the holder's claim still stands: edited within STALE, and not dated in the future (a clock set ahead or a
    hand-edited file would otherwise never free)."""
    since = held.get('since')
    if held['last'] > now + 60 or (isinstance(since, (int, float)) and since > now + 60):
        return False
    return now - held['last'] < STALE


def refusal(root, held, path):
    now = time.time()
    who = held.get('agent_type') or 'main chat'
    what = f', task "{held["task"]}"' if held.get('task') else ''
    since = time.strftime('%H:%M', time.localtime(held.get('since') or held['last']))
    ago = int((now - held['last']) // 60)
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny', 'permissionDecisionReason': (
        f'Edit lock: {root} is being edited by another Claude chat ({who}{what}, since {since}, last edit {ago} min ago). '
        "Don't retry or work around this; report back so whoever started you waits, does other work, or asks the user. "
        f'(The owner can free it with: rm {path}, or start claude with CLAUDE_EDIT_LOCK=off.)')}}


def claim(hook):
    session, paths = hook.get('session_id'), targets(hook)
    roots = sorted({r for r in (root_of(p) for p in paths) if r})
    if not session or not roots:
        return None
    now = time.time()
    with all_locks():
        held = {r: read(lock_path(r)) for r in roots}
        for r in roots:
            h = held[r]
            if h and h.get('session') != session and fresh(h, now):
                return refusal(r, h, lock_path(r))
        for r in roots:
            h = held[r]
            if h and h.get('session') == session and fresh(h, now):
                h['last'] = now
            else:
                h = {'root': r, 'session': session, 'agent_type': hook.get('agent_type') or 'main chat',
                     'task': task(hook), 'since': now, 'last': now}
            save(lock_path(r), h)
    return None


def release(session):
    with all_locks():
        for name in os.listdir(LOCKS):
            path = os.path.join(LOCKS, name)
            if name.endswith('.json') and (read(path) or {}).get('session') == session:
                os.remove(path)


def busy(hook):
    """Whether the main chat still has a subagent or background task running."""
    if hook.get('background_tasks'):
        return True
    route, log = spawns(hook.get('session_id'))
    now = time.time()
    return any(route.running(s, now) for s in log)


def decide(hook):
    if os.environ.get('CLAUDE_EDIT_LOCK') == 'off':
        return None
    event, session = hook.get('hook_event_name'), hook.get('session_id')
    if event == 'PreToolUse':
        return claim(hook)
    if event == 'SessionEnd' and session:
        release(session)
    elif event == 'Stop' and session and not hook.get('agent_id') and not busy(hook):
        release(session)
    return None


def main():
    try:
        out = decide(json.load(sys.stdin))
        if out:
            print(json.dumps(out))
    except Exception:
        pass


if __name__ == '__main__':
    main()
