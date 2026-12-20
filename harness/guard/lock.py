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
WRITERS = {'rm', 'rmdir', 'mv', 'cp', 'mkdir', 'touch', 'tee', 'ln', 'chmod', 'chown', 'truncate', 'rsync', 'install',
           'patch', 'unzip', 'dd'}
GIT_WRITES = {'commit', 'add', 'checkout', 'reset', 'rm', 'mv', 'stash', 'merge', 'rebase', 'restore', 'switch', 'apply',
              'cherry-pick', 'revert', 'pull', 'clean', 'am', 'init', 'clone', 'worktree', 'tag', 'branch', 'commit-tree'}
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


def segments(command):
    """The command's simple commands as word lists, split at ; & | ( ) and newlines, or None when it does not parse."""
    try:
        lex = shlex.shlex(command.replace('\n', ' ; '), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return None
    out = [[]]
    for t in toks:
        if t and set(t) <= set(';&|()'):
            out.append([])
        else:
            out[-1].append(t)
    return [w for w in out if w]


def redirects(words):
    """The files a simple command redirects its output to (not /dev/*, not a >&N copy)."""
    return [words[i + 1] for i, t in enumerate(words[:-1])
            if set(t) <= set('<>&|') and '>' in t and not t.endswith('&') and not words[i + 1].startswith('/dev/')]


def writes(words):
    """Whether one simple command clearly writes files."""
    if redirects(words):
        return True
    w = [x for x in words if not (set(x) <= set('<>&|'))]
    while w and (w[0] in PREFIXES or re.match(r'^[A-Za-z_]\w*=', w[0])):
        w.pop(0)
    if w and w[0] == 'xargs':
        w.pop(0)
        while w and w[0].startswith('-'):
            w.pop(0)
    if not w:
        return False
    name = os.path.basename(w[0])
    if name in WRITERS:
        return True
    if name in ('sed', 'perl') and any(re.match(r'^-\w*i', x) or x.startswith('--in-place') for x in w[1:]):
        return True
    if name == 'git':
        rest = w[1:]
        while rest and rest[0].startswith('-'):
            rest = rest[2:] if rest[0] in ('-C', '-c') else rest[1:]
        return bool(rest) and rest[0] in GIT_WRITES
    return name in PACKAGERS and len(w) > 1 and w[1] in PACKAGE_WRITES


def bash_writes(command):
    """Whether a shell command clearly writes files. Exotic writes (python -c, scripts, variables) are not caught."""
    return any(writes(w) for w in segments(command) or [])


def bash_targets(command, cwd):
    """Folders a writing command may touch: cwd (unless it starts with `cd`), each `cd` and `git -C` dir, redirect
    targets and every absolute or ~ path in it."""
    segs = segments(command) or []
    out, here = ([] if segs and segs[0][0] == 'cd' else [cwd]), cwd
    for w in segs:
        if w[0] == 'cd' and len(w) > 1:
            here = os.path.join(here, os.path.expanduser(w[1]))
            out.append(here)
        out += [os.path.join(here, os.path.expanduser(w[i + 1])) for i, t in enumerate(w[:-1]) if t == '-C']
        out += [os.path.join(here, os.path.expanduser(t)) for t in redirects(w)]
        out += [t for t in w if t.startswith(('/', '~'))]
    return out


def targets(hook):
    tool, args, cwd = hook.get('tool_name'), hook.get('tool_input') or {}, hook.get('cwd') or os.getcwd()
    if tool in EDITS:
        path = args.get(EDITS[tool])
        return [os.path.join(cwd, os.path.expanduser(path))] if isinstance(path, str) and path else []
    if tool == 'Bash':
        command = str(args.get('command') or '')
        return bash_targets(command, cwd) if bash_writes(command) else []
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


def refusal(root, held, path):
    now = time.time()
    who = held.get('agent_type') or 'main chat'
    what = f', task "{held["task"]}"' if held.get('task') else ''
    since = time.strftime('%H:%M', time.localtime(held.get('since') or held['last']))
    ago = int((now - held['last']) // 60)
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny', 'permissionDecisionReason': (
        f'Edit lock: {root} is being edited by another Claude chat ({who}{what}, since {since}, last edit {ago} min ago). '
        'Do not retry or work around this. Report back so your orchestrator waits, does other work, or asks the user. '
        f'The lock frees when that chat ends or finishes its task, or after {STALE // 60} min without edits. '
        f'Escape: delete {path} or start claude with CLAUDE_EDIT_LOCK=off.')}}


def claim(hook):
    session, paths = hook.get('session_id'), targets(hook)
    locks = os.path.realpath(LOCKS)
    if hook.get('tool_name') == 'Bash' and any(under(os.path.realpath(os.path.expanduser(p)), locks) for p in paths):
        return None  # the escape, `rm <lock folder>/...`, works from any folder
    roots = sorted({r for r in (root_of(p) for p in paths) if r})
    if not session or not roots:
        return None
    now = time.time()
    with all_locks():
        held = {r: read(lock_path(r)) for r in roots}
        for r in roots:
            h = held[r]
            if h and h.get('session') != session and now - h['last'] < STALE:
                return refusal(r, h, lock_path(r))
        for r in roots:
            h = held[r]
            if h and h.get('session') == session and now - h['last'] < STALE:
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
