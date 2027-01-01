#!/usr/bin/env python3
"""Removes installs that agents leave in scratchpads (docs/specs/cleanup.md). `cq tick` calls sweep(), `cleanup.py
--list` shows what a sweep would do and changes nothing. It deletes, so whatever cannot be told keeps the folder."""
import collections, contextlib, fcntl, functools, glob, json, os, re, shutil, stat, subprocess, sys, time

import awake, burst, guard, route, usage

REAL = f'/private/tmp/claude-{os.getuid()}'
ROOT = REAL   # no environment variable changes this
TEMP = ('/private/tmp', '/private/var/folders', '/private/var/tmp')
LSOF = '/usr/sbin/lsof'
LIMIT = 20    # seconds after which a sweep starts no new work
NOTICE = 10   # seconds the notice still gets when the sweep used up LIMIT
WAIT = 15     # seconds ps and lsof get to answer
LIST_LIMIT = 20  # seconds --list gets to check folders after the transcripts are read
LIST_WALKED = 15    # seconds after its start when --list walks no further scratchpad
LIST_CHECKED = 65   # seconds after its start when --list reads no transcript and checks no folder any more
LIST_BUDGET = 90    # seconds after its start when --list starts no new work
LATE = 'not checked, out of time'
LOW, FULL = 25e9, 10e9
TRASH = '.harness-trash'
TESTS = ('CLAUDE_GUARD_STATE', 'CLAUDE_GUARD_QUEUE', 'CLAUDE_GUARD_PS', 'CLAUDE_AWAKE_PS')
LOCKS = ('package-lock.json', 'npm-shrinkwrap.json', 'yarn.lock', 'pnpm-lock.yaml', 'bun.lock', 'bun.lockb')
PYTHON = ('pyproject.toml', 'uv.lock', 'poetry.lock', 'Pipfile', 'setup.py')
KINDS = ('node_modules', '.venv', 'venv', '.next', 'target')
PRIVATE = ('.ssh', '.claude')   # a folder of KINDS that holds a folder of such a name stays, in any case of the letters
FINISHED = ('.package-lock.json', '.modules.yaml', '.yarn-integrity', '.yarn-state.yml')   # what npm, pnpm and yarn write last
IN_VENV = ('bin', 'lib', 'lib64', 'include', 'share', 'etc', 'man', 'pyvenv.cfg', '.gitignore', '.lock', 'CACHEDIR.TAG')
CACHED = ('.cache', '.vite', '.vite-temp')   # what tools write into node_modules after an install
# What cargo and Next put into their folders. Any other name keeps the folder, since a result or a note can lie there too.
TARGET = ('CACHEDIR.TAG', '.rustc_info.json', '.rustdoc_fingerprint.json', '.future-incompat-report.json', 'debug', 'release',
          'doc', 'package', '.DS_Store')   # `tmp` only when empty, see strange()
TRIPLE = re.compile(r'(x86_64|i[3-6]86|aarch64|arm\w*|thumb\w+|wasm32|wasm64|riscv\w+|powerpc\w*|mips\w*|s390x|sparc\w*|'
                    r'loongarch64)(-[a-z0-9_.]+){1,3}')
PROFILE = ('build', 'deps', 'examples', 'incremental', '.fingerprint')
BUILT = ('.d', '.rlib', '.rmeta', '.a', '.so', '.dylib', '.dll', '.exe', '.lib', '.pdb', '.wasm')
LOCK_FILES = ('.cargo-lock', '.cargo-build-lock', '.cargo-artifact-lock')
NEXT = ('BUILD_ID', 'build', 'cache', 'dev', 'diagnostics', 'lock', 'package.json', 'server', 'static', 'trace', 'turbopack',
        'types', '.DS_Store', 'app-path-routes-manifest.json', 'build-manifest.json', 'react-loadable-manifest.json',
        'routes-manifest.json', 'prerender-manifest.json', 'images-manifest.json', 'export-marker.json',
        'required-server-files.json', 'required-server-files.js', 'next-server.js.nft.json', 'next-minimal-server.js.nft.json')
SLACK = 60   # seconds a file may be newer than the record of the install
LOCKED = stat.UF_IMMUTABLE | stat.UF_APPEND | stat.SF_IMMUTABLE | stat.SF_APPEND
SID = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
# `<number or SID>/scratchpad` back to front, so that the search can jump from one fixed word to the next
BACK = re.compile(rb'daphctarcs(?:/\\?)+(\d+|[0-9a-f]{12}(?:-[0-9a-f]{4}){3}-[0-9a-f]{8})/')
AT_DIALOG = {'kind': 'interactive', 'entrypoint': 'cli', 'status': 'waiting', 'waitingFor': 'dialog open'}
RECORDS = (2, 1, 354)   # the oldest Claude Code seen to write promptedAt and sessionSince; 2.1.220 writes neither

clock = time.time
Folder = collections.namedtuple('Folder', 'path ino size newest why')


def free():
    """Bytes free where the temp folders are, or None: not a Mac, a test, or it cannot be read."""
    if sys.platform != 'darwin' or os.environ.get('CLAUDE_GUARD_STATE'):
        return None
    try:
        s = os.statvfs('/private/tmp')
    except OSError:
        return None
    return s.f_bavail * s.f_frsize


def home(*rest):
    return os.path.join(usage.STATE, 'cleanup', *rest)


def full():
    """Why no new work may start for lack of disk space, or None. A hook calls this, so it walks nothing."""
    space = free()
    if space is None or space >= FULL:
        return None
    size = awake.load(home('last')).get('bytes')
    took = f' Installs in temp folders take {size / 1e9:.1f} GB.' if usage.number(size) else ''
    do = f'List them with `python3 "{os.path.abspath(__file__)}" --list` and remove your own that are done.'
    if usage.number(size) and size < 1e9:
        do = 'That is too little to help, so other files have to go.'
    return (f'Only {space / 1e9:.1f} GB is free on this disk, under the {FULL / 1e9:.0f} GB floor, so new agents, headless runs, '
            f'test batches and queued jobs do not start.{took} {do}')


def printable(path):
    """Whether lsof and ps print this path as it is."""
    return all(32 <= ord(c) <= 126 and c not in '\\^' for c in path)


def shown(path):
    return ''.join(c if printable(c) else '?' for c in path)


def mine(s):
    return stat.S_ISDIR(s.st_mode) and s.st_uid == os.getuid()


def changed(s):
    """When it last changed. A folder's ctime moves with things that change nothing in it."""
    return s.st_mtime if stat.S_ISDIR(s.st_mode) else max(s.st_mtime, s.st_ctime)


# --- where to look and what is there

def scratchpads():
    """[(path, device)] of the scratchpads, each reached through real folders of this user on one volume."""
    try:
        root = os.lstat(ROOT)
    except OSError:
        return []
    if not mine(root):
        return []

    def folders(at, pattern):
        try:
            names = sorted(os.listdir(at))
        except OSError:
            return []
        found = []
        for name in names:
            if re.fullmatch(pattern, name):
                try:
                    s = os.lstat(os.path.join(at, name))
                except OSError:
                    continue
                if mine(s) and s.st_dev == root.st_dev:
                    found.append(os.path.join(at, name))
        return found
    tops = []
    for project in folders(ROOT, r'[^.].*'):
        tops += folders(project, r'\d+' if os.path.basename(project) == 's' else SID)
    return [(pad, root.st_dev) for top in tops for pad in folders(top, 'scratchpad')]


def finished(path):
    """(mtime, ctime) of the record of the last install in this node_modules or venv, or None: there is no record."""
    if os.path.basename(path) == 'node_modules':
        first, files = min, [os.path.join(path, name) for name in FINISHED]   # of two tools the older one: that keeps more
    else:
        first, files = max, glob.glob(os.path.join(glob.escape(path), 'lib', 'python*', 'site-packages', '*.dist-info', 'RECORD'))
        files = files or [os.path.join(path, 'pyvenv.cfg')]
    found = [os.lstat(file) for file in files if os.path.lexists(file)]
    found = [(s.st_mtime, s.st_ctime) for s in found if stat.S_ISREG(s.st_mode)]
    return tuple(map(first, zip(*found))) if found else None


def aim(link):
    """Where a symlink points, joined without following anything."""
    to = os.path.normpath(os.path.join(os.path.dirname(link), os.readlink(link)))
    return '/private' + to if to.startswith('/tmp/') else to


def strange(path):
    """Whether a `target` or `.next` holds a name its tool does not make. Looked at: its top, and for cargo the top of each
    profile folder, where a program that is run from there leaves its files. A program there is cargo's only beside its
    `.d` file. A `tmp` of cargo's counts only while it is empty."""
    def entries(*names):
        with os.scandir(os.path.join(path, *names)) as found:
            return list(found)

    def profile(*names):
        found = entries(*names)
        deps = {e.name for e in found if e.is_file(follow_symlinks=False)}
        return any(not (e.name in PROFILE or e.name.endswith('.dSYM') if e.is_dir(follow_symlinks=False) else
                        e.name == '.DS_Store' or e.name.endswith(BUILT) or e.name in LOCK_FILES
                        or e.stat(follow_symlinks=False).st_mode & 0o111 and e.name + '.d' in deps) for e in found)

    def cargo(*names):
        for e in entries(*names):
            if e.name in ('debug', 'release'):
                if profile(*names, e.name):
                    return True
            elif not names and TRIPLE.fullmatch(e.name) and e.is_dir(follow_symlinks=False):
                if cargo(e.name):
                    return True
            elif e.name == 'tmp' and e.is_dir(follow_symlinks=False):
                if entries(*names, e.name):
                    return True
            elif e.name not in TARGET:
                return True
        return False
    if os.path.basename(path) == 'target':
        return cargo()
    return any(e.name not in NEXT for e in entries())


def inside(path, dev, links=None):
    """One folder of a kind in KINDS, walked whole: its size, its newest change and why it must stay. Each symlink in it
    goes into `links` as (the link, where it points)."""
    why, size, newest, name = None, 0, 0, os.path.basename(path)
    node, venv = name == 'node_modules', name in ('.venv', 'venv')
    try:
        top = os.lstat(path)
        done = finished(path) if node or venv else None
        if done is None and (node or venv):
            why = 'its tool left no record of the install'
        newest, todo = top.st_mtime, [(path, False)]
        if name in ('target', '.next') and strange(path):
            why = 'a file in it is not from its tool'
        if top.st_dev != dev:
            why, todo = 'it is on another volume', []
        while todo:
            at, cache = todo.pop()
            with os.scandir(at) as entries:
                entries = list(entries)
            names = {entry.name.lower() for entry in entries}
            if '.git' in names or names >= {'head', 'objects', 'refs'}:
                why = 'a git repo lies inside it'
            if venv and at == path and not names <= set(map(str.lower, IN_VENV)):
                why = why or 'a file in it is not from its tool'
            for entry in entries:
                s = os.lstat(entry.path)
                newest, size = max(newest, changed(s)), size + (s.st_blocks or 0) * 512
                if s.st_flags & LOCKED:
                    why = 'an immutable file lies in it'
                if stat.S_ISLNK(s.st_mode) and links is not None:
                    links.append((entry.path, aim(entry.path)))
                if s.st_dev != dev:
                    why = 'part of it is on another volume'
                elif stat.S_ISDIR(s.st_mode):
                    if entry.name.lower() in PRIVATE:
                        why = 'a .ssh or .claude folder lies inside it'
                    todo.append((entry.path, cache or node and at == path and entry.name in CACHED))
                elif done and stat.S_ISREG(s.st_mode) and not cache and not (venv and entry.name.endswith('.pyc')) and (
                        s.st_mtime > done[0] + SLACK or s.st_nlink == 1 and s.st_ctime > done[1] + SLACK):
                    why = why or 'a file changed after the install'   # two tests: `cp -c -R` keeps the mtime and renews the ctime
    except OSError:
        return Folder(path, 0, size, newest, 'cannot read part of it')
    return Folder(path, top.st_ino, size, newest, why)


def walk(pad, dev):
    """(folders of the KINDS, newest change, whether all could be read)."""
    found, unread, links = [], [], []

    def go(at, git):
        newest = 0
        try:
            newest = os.lstat(at).st_mtime
            with os.scandir(at) as entries:
                entries = list(entries)
            for entry in entries:
                s = os.lstat(entry.path)
                if not stat.S_ISDIR(s.st_mode):
                    newest = max(newest, changed(s))
                    if stat.S_ISLNK(s.st_mode):
                        links.append((entry.path, aim(entry.path)))
                elif entry.name in KINDS and not git:
                    found.append(inside(entry.path, dev, links))
                    newest = max(newest, found[-1].newest)
                    if found[-1].why == 'cannot read part of it':   # its newest change may be missing too
                        unread.append(entry.path)
                elif s.st_dev == dev:
                    newest = max(newest, go(entry.path, git or entry.name == '.git'))
                else:
                    newest = max(newest, s.st_mtime)
        except (OSError, RecursionError):
            unread.append(at)
        return newest
    newest = go(pad, False)
    of = functools.cache(lambda path: project(path, pad).lower())   # it looks for `.git` all the way up to the scratchpad
    for link, to in links:   # an install stays when another project of this scratchpad links to it or to its project
        for i, folder in enumerate(found):
            own, at = of(folder.path), to.lower() + os.sep
            reaches = at.startswith(own + os.sep) and not link.lower().startswith(own + os.sep)   # `file:../lib`
            if not reaches and at.startswith(folder.path.lower() + os.sep):
                owner = next((f.path for f in found if link.startswith(f.path + os.sep)), link)
                reaches = of(owner) != own   # a project of its own within this one
            if reaches:
                found[i] = folder._replace(why=folder.why or 'another project reaches it through a link')
    return found, newest, not unread


def proof(path):
    """Whether a tool made this folder and can make it again."""
    name, beside = os.path.basename(path), os.path.dirname(path)

    def has(*names, at=beside):
        return any(os.path.isfile(os.path.join(at, n)) for n in names)
    if name == 'node_modules':
        return has('package.json', *LOCKS)
    if name in ('.venv', 'venv'):
        return has('pyvenv.cfg', at=path) and (has(*PYTHON) or bool(glob.glob(os.path.join(glob.escape(beside), 'requirements*.txt'))))
    if name == '.next':
        return has('package.json')
    return has('Cargo.toml') and has('CACHEDIR.TAG', at=path)


# --- reading what lies in an untrusted tree

def read(path, limit=-1):
    """What a plain file holds. A named pipe would hang an ordinary open, so anything else raises OSError."""
    with open(path, 'rb', opener=lambda name, flags: os.open(name, flags | os.O_NONBLOCK)) as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise OSError('not a plain file')
        return f.read(limit)


# --- git

def git(at, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_OPTIONAL_LOCKS='0', LC_ALL='C',   # no index refresh: a sweep changes no time in a clone
               GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='none')
    import copies   # it imports this module
    if args[0] not in copies.NO_CODE:   # a repo's config can name code, such as a filter that `status` runs
        env['GIT_CEILING_DIRECTORIES'] = copies.ceiling(at)
    return subprocess.run(['git', '-C', at, '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', *args], env=env,
                          capture_output=True, text=True, errors='replace', timeout=30)


def answers(at):
    """Whether git reads `at` itself as the top of a repo. It passes a damaged one by and would answer for the repo around it."""
    done = git(at, 'rev-parse', '--show-cdup')
    return done.returncode == 0 and not done.stdout.strip()


def tracked(path):
    """Why git keeps this folder, or None. Every repo above it is asked."""
    at = path
    while at != os.path.dirname(at):
        at = os.path.dirname(at)
        if not os.path.lexists(os.path.join(at, '.git')):
            continue
        try:   # the index may hold the path in another case than the disk
            done = answers(at) and git(at, 'ls-files', '-z', '--', ':(icase,literal)' + os.path.relpath(path, at))
        except (OSError, subprocess.SubprocessError):
            done = None
        if not done or done.returncode:
            return 'git cannot tell what it tracks'
        if done.stdout:
            return 'git tracks files in it'
    return None


def unlocked(beside):
    """R12: why the install there cannot surely be made again from its lockfiles, or None. package.json and each lockfile
    beside it have to pass, and the record of the install has to be covered."""
    locks = [n for n in LOCKS if os.path.lexists(os.path.join(beside, n))]
    if not locks:
        return 'no lockfile is beside it'
    try:
        for name in ['package.json', *locks]:
            what = name if name == 'package.json' else 'lockfile'
            asked = [git(beside, *args, '--', ':(literal)' + name) for args in
                     (('ls-files', '-v'), ('ls-files', '-c', '-i', '--exclude-standard'),
                      ('status', '--porcelain', '--ignore-submodules=all'))]
            if any(done.returncode for done in asked):
                return f'git cannot tell about its {what}'
            kept, ignored, changes = (done.stdout for done in asked)
            # `H` is a plain tracked file: a lower case letter or `S` means git was told not to look at it
            if not kept.startswith('H ') or os.path.islink(os.path.join(beside, name)):
                return f'git does not track its {what} as it is'
            if ignored:
                return f'its {what} is ignored'
            if changes:
                return f'its {what} has changes'
    except (OSError, subprocess.SubprocessError):
        return 'git cannot tell about its lockfile'
    return uncovered(beside)


def uncovered(beside):
    """R12: why the lockfile is not shown to rebuild what is installed, or None. Only npm and pnpm can show it."""
    modules = os.path.join(beside, 'node_modules')
    records = [n for n in FINISHED if os.path.lexists(os.path.join(modules, n))]

    def same(have, locked):
        return all(have.get(k) and have.get(k) == locked.get(k) for k in ('version', 'integrity')) and all(
            not entry.get('link') and entry['resolved'].startswith(('http://', 'https://')) for entry in (have, locked))
    try:
        if records == ['.package-lock.json']:
            name = 'npm-shrinkwrap.json'
            name = name if os.path.lexists(os.path.join(beside, name)) else 'package-lock.json'
            have, locked = (json.loads(read(os.path.join(*path)))['packages'] for path in ((modules, records[0]), (beside, name)))
            covered = bool(have) and all(same(entry, locked[key]) for key, entry in have.items())
        elif records == ['.modules.yaml']:
            have = read(os.path.join(modules, '.pnpm', 'lock.yaml'))
            covered = bool(have) and have == read(os.path.join(beside, 'pnpm-lock.yaml')) and b'file:' not in have and b'link:' not in have
        else:
            return 'there is no record of npm or pnpm alone'
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        covered = False
    return None if covered else 'its lockfile does not cover what is installed'


# --- who uses it

def processes():
    """The processes, each with its command AND its environment in `command`: macOS shows the Python of a venv as
    Python.app, with the venv only in __PYVENV_LAUNCHER__. An environment holds secrets, so this is never written or shown."""
    if os.environ.get('CLAUDE_AWAKE_PS') or os.environ.get('CLAUDE_GUARD_PS'):
        return awake.processes()   # a test: its fake list
    out = subprocess.run(['/bin/ps', '-axEww', '-o', 'pid=,ppid=,etime=,stat=,command='], capture_output=True, text=True,
                         errors='replace', timeout=WAIT, check=True).stdout
    now, rows = time.time(), (line.split(None, 4) for line in out.splitlines())
    return {int(r[0]): awake.Proc(int(r[1]), now - burst.seconds(r[2]), r[3], r[4]) for r in rows if len(r) == 5}


def jobs():
    """(folder, job.json as text) of the cq jobs that wait or run, or None: one cannot be read."""
    cq, found = guard.load_cq(), []
    try:
        names = os.listdir(cq.QUEUE)
    except FileNotFoundError:
        return found
    except OSError:
        return None
    for name in names:
        if cq.NAME.fullmatch(name) and os.path.isdir(cq.path(name)):
            try:
                job = cq.load(name)
                if job['status'] in ('waiting', 'running'):
                    with open(cq.path(name, 'job.json')) as f:
                        found.append((os.path.realpath(job['cwd']), f.read()))
            except FileNotFoundError:
                continue   # no job.json is no job
            except (OSError, ValueError):
                return None
    return found


class Late(Exception):
    """The time was up before the answer was whole, so there is none. Not an OSError: chats() takes that for an answer."""


def names(buffer):
    """The scratchpads named in a piece of a transcript, in any case and with `\\/` too."""
    low = buffer.lower()
    if b'scratchpad' not in low:
        return set()
    return {found[::-1].decode() for found in BACK.findall(low[::-1])}


def named(file, seen, deadline=None):
    """The scratchpads a transcript names. An unchanged file is not opened again, and of a grown one only what was added
    is read. Raises Late at the deadline, and then records nothing about the file."""
    s = os.stat(file)
    stamp, at, found = seen.get(file, (None, 0, set()))
    if stamp == (s.st_ino, s.st_size, s.st_mtime_ns):
        return found
    with open(file, 'rb') as f:
        s = os.fstat(f.fileno())
        if stamp and stamp[0] != s.st_ino or at > s.st_size:
            at, found = 0, set()
        f.seek(max(at - 300, 0))
        tail = b''
        while True:
            if deadline is not None and time.monotonic() > deadline:
                raise Late
            block = f.read(1 << 22)
            if not block:
                break
            found = found | names(tail + block)   # never into the recorded set
            tail = block[-300:]
        seen[file] = ((s.st_ino, s.st_size, s.st_mtime_ns), f.tell(), found)   # as before the read: a later write is seen
    return found


def never_asked(told, agents):
    """Whether a chat without a transcript sits at a dialog, was never asked anything and ran nothing. The missing transcript
    alone does not tell: a headless run and CLAUDE_CODE_SKIP_PROMPT_HISTORY leave none either."""
    version = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)', str(told.get('version')))
    if not version or tuple(map(int, version.groups())) < RECORDS or any(told.get(k) != v for k, v in AT_DIALOG.items()):
        return False
    if 'promptedAt' in told or 'sessionSince' in told or told['sessionId'] in agents:   # sessionSince: /clear gave it a new id
        return False
    # a message from another chat starts work without promptedAt, but the first tool makes `tasks` in the chat's temp folder
    own = glob.glob(os.path.join(glob.escape(ROOT), '*', glob.escape(told['sessionId'])))
    return all(name == 'started' for folder in own for name in os.listdir(folder))


def chats(table, seen, deadline=None, idle_too=False, unrecorded=None):
    """(ids of the chats that are not idle and the scratchpads they name, the earliest start of one that cannot be matched
    to any scratchpad: None when there is none, 0 when not even that is known). Raises Late at the deadline. With `idle_too`
    an idle chat counts like any other. A set given as `unrecorded` gets the pids of the chats that left no record."""
    top = os.path.join(route.config_dir(), 'sessions')
    used, since, recorded = set(), [], set()
    try:
        names = os.listdir(top)
        agents = {s['sid'] for s in burst.subagents()}
        projects = os.path.join(glob.escape(route.config_dir()), 'projects', '*')
        for name in names:
            if not name.endswith('.json'):
                continue
            told = awake.load(os.path.join(top, name))
            own = told['pid'] if isinstance(told.get('pid'), int) else None
            pid = own if own is not None else int(name[:-5]) if name[:-5].isdigit() else None
            at = told['startedAt'] / 1000 if usage.number(told.get('startedAt')) else None
            if pid is not None:
                if pid not in table or at is not None and table[pid].start > at + 5:
                    continue   # it is gone, or its pid was used again
                recorded.add(pid)
            sid = told.get('sessionId') if isinstance(told.get('sessionId'), str) else None
            if sid and told.get('status') == 'idle' and sid not in agents and not idle_too:
                continue
            files = glob.glob(os.path.join(projects, glob.escape(sid) + '.jsonl')) if sid else []
            if sid and not files and own is not None and never_asked(told, agents):
                continue
            if not files or own is None:
                since.append(at if at is not None else table[pid].start if pid in table else 0)
            if sid:
                used.add(sid.lower())
                files += glob.glob(os.path.join(projects, glob.escape(sid), 'subagents', '**', '*.jsonl'), recursive=True)
            for file in files:
                used |= named(file, seen, deadline)
    except OSError:
        return used, 0
    left = [pid for pid, p in table.items()   # a chat that left no record at all
            if pid not in recorded and pid != os.getpid() and burst.claude_args(p.command) is not None]
    if unrecorded is not None:
        unrecorded.update(left)
    since += [table[pid].start for pid in left]
    return used, min(since, default=None)


class Uses:
    """What runs now. The process list and lsof are read again when they are over 10 seconds old. After one of them gave
    no answer they are not asked again."""

    def __init__(self):
        self.seen, self.read, self.broken, self.in_busy = {}, None, False, set()   # in_busy: what R12 let go
        self.newest = {}   # scratchpad: its newest change when the sweep looked
        self.cwd_of = {}   # pid: its working folder, as lsof prints it
        self.deadline = None   # when transcripts are no longer read. Only --list has one

    def refresh(self, anew=False):
        if self.broken or not anew and self.read is not None and time.monotonic() - self.read < 10:
            return
        self.read = time.monotonic()
        try:
            self.table = processes()
        except (OSError, ValueError, subprocess.SubprocessError):
            self.table = {}
        self.open, self.cwds = self.lsof() if self.table else (None, None)
        self.broken = self.open is None

    def lsof(self):
        """(all paths that are open, the working folders among them), in lower case, or (None, None): no sound answer."""
        try:
            with subprocess.Popen([LSOF, '-n', '-P', '-w', '-u', str(os.getuid()), '-F', 'pfn'], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, errors='replace', cwd='/') as run:
                try:
                    out = run.communicate(timeout=WAIT)[0]
                finally:
                    run.kill()
        except (OSError, subprocess.SubprocessError):
            return None, None
        lines = out.splitlines()
        # it exits 1 when it only missed something. A whole answer also lists this process
        if run.returncode not in (0, 1) or f'p{os.getpid()}' not in lines or any(line[:1] not in ('p', 'f', 'n') for line in lines):
            return None, None
        pid, fd, names, cwds, self.cwd_of = None, None, set(), set(), {}
        for line in lines:
            if line[0] == 'p':
                pid = line[1:]
            elif line[0] == 'f':
                fd = line[1:]
            elif pid not in (str(os.getpid()), str(run.pid)):
                names.add(line[1:].lower())
                if fd == 'cwd':
                    cwds.add(line[1:].lower())
                    self.cwd_of[int(pid)] = line[1:]
        return names, cwds

    def chatting(self, pad):
        """Whether a chat that is not idle may use this scratchpad."""
        used, since = chats(self.table, self.seen, self.deadline)
        if used & set(os.path.relpath(pad, ROOT).lower().split(os.sep)):
            return True
        if since is None:
            return False
        newest = self.newest.get(pad)
        if newest is None:
            try:
                newest, readable = walk(pad, os.lstat(pad).st_dev)[1:]
            except OSError:
                return True
            if not readable:
                return True
        return newest >= since

    def busy(self, pad):
        self.refresh()
        return bool(self.table) and self.chatting(pad)

    def running(self, pad, project, *moved):
        """Why a process uses the project, or a folder in `moved`, or None."""
        if not self.table:
            return 'there is no process list'
        if self.open is None:
            return 'lsof gave no answer'
        forms = [f for path in (project, *moved) for f in (path, path[len('/private'):] if path.startswith('/private/') else path)]
        names = re.compile('(?:' + '|'.join(map(re.escape, forms)) + r')(?![\w.~+-])', re.I)
        lows, top = [f.lower() for f in forms], pad.lower()
        # a working folder anywhere in the scratchpad counts: from a sibling folder `../svc/x.js` reaches the project
        if any(n == f or n.startswith(f + os.sep) for f in lows for n in self.open) or any(
                c == top or c.startswith(top + os.sep) for c in self.cwds) or any(
                names.search(p.command) for pid, p in self.table.items() if pid != os.getpid()):
            return 'a process uses its project'
        return None

    def why(self, pad, project, busy_may=False):
        """Why this scratchpad or project is in use, or None. With `busy_may` a busy chat alone does not count (R12)."""
        self.refresh()
        if not self.table or self.open is None:
            return self.running(pad, project)
        held = jobs()
        if held is None:
            return 'a cq job cannot be read'
        low, ids = pad.lower(), os.path.relpath(pad, ROOT).split(os.sep)
        names = re.compile('(?<=/)' + re.escape(ids[-2]) + r'(?![\w-])', re.I)
        if any(cwd.lower() == low or cwd.lower().startswith(low + os.sep) or names.search(text) for cwd, text in held):
            return 'a cq job waits or runs in its scratchpad'
        if not busy_may and self.chatting(pad):
            return 'a chat that is not idle uses its scratchpad'
        return self.running(pad, project)

# --- may it go, and the delete

def project(path, pad):
    """The outermost git repo around the folder within its scratchpad, else the folder it is in."""
    at, found = os.path.dirname(path), os.path.dirname(path)
    while at == pad or at.startswith(pad + os.sep):
        if os.path.lexists(os.path.join(at, '.git')):
            found = at
        at = os.path.dirname(at)
    return found


def verdict(folder, pad, newest, readable, wait, uses):
    """Why this folder stays, or None: it may go."""
    if not proof(folder.path):
        return 'no proof that a tool can make it again'
    if not printable(folder.path):
        return 'its path has characters that lsof cannot print'
    if not readable:
        return 'cannot read part of the scratchpad'
    why = folder.why or tracked(folder.path)
    if why:
        return why
    around = project(folder.path, pad)
    if os.path.basename(folder.path) == 'node_modules' and uses.busy(pad):
        why = in_busy_chat(folder.path, pad, around, uses)
        return why and f'a chat that is not idle uses its scratchpad, and {why}'
    if clock() - newest < wait:
        return f'its scratchpad changed in the last {wait // 3600} hours'
    return uses.why(pad, around)


def in_busy_chat(path, pad, around, uses):
    """R12: why an install in the scratchpad of a busy chat stays, or None: it may go."""
    space = free()
    if space is None:
        return 'the free space cannot be read'
    if space >= LOW:
        return f'{LOW / 1e9:.0f} GB or more is free'
    try:
        newest, readable = walk(around, os.lstat(pad).st_dev)[1:]
    except OSError:
        readable = False
    if not readable:
        return 'its project cannot be read'
    if clock() - newest < 6 * 3600:
        return 'its project changed in the last 6 hours'
    why = unlocked(os.path.dirname(path)) or uses.why(pad, around, busy_may=True)
    if not why:
        uses.in_busy.add(path)
    return why


def reason(path, wait, uses):
    """Why a folder that may go is let go, for the log and --list."""
    if path in uses.in_busy:
        return 'busy chat, low space, project unused for 6 hours'
    return f'unused for {wait // 3600} hours'


def chain(path, pad):
    """(descriptor of ROOT, of the folder that holds `path`), walked down from ROOT without following a symlink. `path` lies
    in `pad`, a scratchpad."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    if not path.startswith(pad + os.sep) or os.path.normpath(path) != path or not pad.startswith(ROOT + os.sep):
        raise OSError('not in a place that is cleaned')
    root = at = os.open(ROOT, flags)
    try:
        dev = os.fstat(root).st_dev
        for name in os.path.relpath(path, ROOT).split(os.sep)[:-1]:
            below = os.open(name, flags, dir_fd=at)
            if at != root:
                os.close(at)
            at = below
            s = os.fstat(at)
            if not mine(s) or s.st_dev != dev:
                raise OSError('not a folder of this user on the same volume')
    except OSError:
        for fd in {root, at}:
            os.close(fd)
        raise
    return root, at


def trash(root):
    """A descriptor of the trash folder in `root`, or None: it is not a private folder of this user."""
    try:
        try:
            os.mkdir(TRASH, 0o700, dir_fd=root)
            os.chmod(TRASH, 0o700, dir_fd=root, follow_symlinks=False)
        except FileExistsError:
            pass
        fd = os.open(TRASH, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=root)
    except OSError:
        return None
    s = os.fstat(fd)
    if mine(s) and stat.S_IMODE(s.st_mode) == 0o700:
        return fd
    os.close(fd)
    return None


def remove(path):
    """Delete a tree in the trash. Folders without write permission get it first."""
    try:
        os.chmod(path, 0o700, follow_symlinks=False)
        for _, folders, _, fd in os.fwalk(path):
            for name in folders:
                s = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if stat.S_ISDIR(s.st_mode) and s.st_mode & 0o700 != 0o700:
                    os.chmod(name, stat.S_IMODE(s.st_mode) | 0o700, dir_fd=fd, follow_symlinks=False)
    except OSError:
        pass
    shutil.rmtree(path, ignore_errors=True)


def empty_trash():
    """Remove what a killed sweep left. Only an entry that is what its name says."""
    try:
        root = os.open(ROOT, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
    except OSError:
        return
    try:
        try:
            os.stat(TRASH, dir_fd=root, follow_symlinks=False)
        except OSError:
            return
        fd = trash(root)
        if fd is None or not shutil.rmtree.avoids_symlink_attacks:
            return
        try:
            for name in os.listdir(fd):
                s = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if stat.S_ISDIR(s.st_mode) and name.startswith(f'{s.st_dev}-{s.st_ino}-'):
                    remove(os.path.join(ROOT, TRASH, name))
        finally:
            os.close(fd)
    finally:
        os.close(root)


def record(path, size, reason):
    """The log line, written before the folder moves. Without it nothing is deleted."""
    log = home('log')
    if os.path.isfile(log) and os.path.getsize(log) > 1_000_000:
        os.replace(log, log + '.1')
    with open(log, 'a') as f:
        f.write(json.dumps({'time': time.time(), 'path': path, 'size': size, 'reason': reason}) + '\n')


def delete(folder, pad, wait, uses):
    """Why the install stayed after all or was only partly removed, or None: it is gone. It is checked again, moved aside in
    one step, compared, asked once more whether it runs, and removed."""
    if not shutil.rmtree.avoids_symlink_attacks:
        return 'the trash cannot be emptied safely by this Python'
    try:
        root, parent = chain(folder.path, pad)
    except OSError:
        return 'it cannot be reached without a symlink'
    bin_, name = None, os.path.basename(folder.path)
    try:
        bin_ = trash(root)
        if bin_ is None:
            return f'the trash folder {TRASH} is not a private folder of this user'
        found = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISDIR(found.st_mode) or found.st_ino != folder.ino:
            return 'something else is there now'
        dev = os.fstat(root).st_dev
        before = uses.newest.get(pad)   # file times only, never the clock
        if before is None:
            before, readable = walk(pad, dev)[1:]
            if not readable:
                return 'cannot read part of the scratchpad'
        again = inside(folder.path, dev)
        why = verdict(again, pad, again.newest, True, wait, uses)
        if why:
            return why
        around = project(folder.path, pad)
        newest, readable = walk(around, dev)[1:]
        if not readable:
            return 'its project cannot be read'
        if newest > before:
            return 'its project changed while it was checked'
        try:
            record(folder.path, folder.size, reason(folder.path, wait, uses))
        except OSError:
            return 'the log cannot be written'

        def kept(why):
            with contextlib.suppress(OSError):   # so that the log names no delete that did not happen
                record(folder.path, folder.size, 'not deleted: ' + why)
            return why
        left = os.fstat(parent)
        moved = f'{found.st_dev}-{found.st_ino}-{time.time_ns()}'
        held = 'held-' + moved   # empty_trash() never takes this name
        try:
            os.rename(name, held, src_dir_fd=parent, dst_dir_fd=bin_)
        except OSError as e:
            return kept(f'it could not be moved: {e.strerror or e}')
        try:
            got = os.stat(held, dir_fd=bin_, follow_symlinks=False)
            if (got.st_dev, got.st_ino) != (found.st_dev, found.st_ino):
                why = 'something else was there'
            else:
                uses.refresh(anew=True)
                why = uses.running(pad, around, os.path.join(ROOT, TRASH, held))
            if not why:
                os.rename(held, moved, src_dir_fd=bin_, dst_dir_fd=bin_)
        except Exception as e:   # whatever fails here must not leave it in the trash as held-
            why = f'it could not be moved: {getattr(e, "strerror", None) or type(e).__name__}'
        if why:
            try:
                try:
                    os.stat(name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    os.rename(held, name, src_dir_fd=bin_, dst_dir_fd=parent)
                else:
                    raise FileExistsError
            except OSError:
                return kept(f'{why}, and it is kept at {shown(os.path.join(ROOT, TRASH, held))}')
        with contextlib.suppress(OSError):
            os.utime(parent, ns=(left.st_atime_ns, left.st_mtime_ns))   # what a sweep removes is no change
        if why:
            return kept(f'{why}, so it was put back')
        remove(os.path.join(ROOT, TRASH, moved))
        if os.path.lexists(os.path.join(ROOT, TRASH, moved)):
            why = f'partly deleted: what is left is at {shown(os.path.join(ROOT, TRASH, moved))}'
            with contextlib.suppress(OSError):
                record(folder.path, folder.size, why)
            return why
    except OSError as e:
        return f'it could not be moved: {e.strerror or e}'
    finally:
        for fd in {bin_, parent, root} - {None}:
            os.close(fd)
    return None


# --- the sweep

def listing(low, limit):
    """The rows of --list: the scratchpads are walked, then the biggest folder is checked first. Counted from the start, the
    walk ends at LIST_WALKED seconds, and reading transcripts and checking at LIST_CHECKED. After the one time read of the
    transcripts the checks get at most `limit` seconds. What is left out is a row too, a scratchpad that was not walked
    with the size 0."""
    start = time.monotonic()
    wait, uses, found, rows = 3600 if low else 6 * 3600, Uses(), [], []
    uses.deadline = start + LIST_CHECKED
    walked = start + min(limit, LIST_WALKED)
    for pad, dev in sorted(scratchpads()):
        if time.monotonic() > walked:
            rows.append((pad, 0, LATE, False))
            continue
        folders, newest, readable = walk(pad, dev)
        uses.newest[pad] = newest
        found += [(folder, pad, newest, readable) for folder in folders]
    if found:
        uses.refresh()
        if uses.table:
            with contextlib.suppress(Late):   # a verdict that needs the rest raises it again
                chats(uses.table, uses.seen, uses.deadline)   # by far the slowest read, and cached from here on
    deadline = min(time.monotonic() + limit, uses.deadline)
    for folder, pad, newest, readable in sorted(found, key=lambda one: (-one[0].size, one[0].path)):
        why = LATE
        if time.monotonic() <= deadline:
            with contextlib.suppress(Late):   # no answer: it stays LATE
                why = verdict(folder, pad, newest, readable, wait, uses)
        rows.append((folder.path, folder.size, why or reason(folder.path, wait, uses), not why))
    return rows


def look(pads, low, deadline, starts=None, after=('', '')):
    """(rows, where it stopped or None, bytes of installs left). A row is (path, size, reason, whether it goes). Where it
    stopped is (scratchpad, the last folder looked at when not all were, else ''), and `after` is that of the sweep before.
    Before the time `starts` nothing is deleted: the log says what would have been."""
    wait, uses = 3600 if low else 6 * 3600, Uses()
    rows, stopped, left = [], None, 0

    def late():
        return time.monotonic() > deadline
    for pad, dev in pads:
        if late() and (rows or stopped):
            break
        found, newest, readable = walk(pad, dev)
        found.sort()
        uses.newest[pad] = newest
        done = after[1] if pad == after[0] else ''
        for i, folder in enumerate(found):
            if folder.path <= done:   # an earlier sweep looked at it
                left += folder.size
                continue
            if rows and late():
                left += sum(f.size for f in found[i:])
                last = found[i - 1].path if i else ''
                return rows, (pad, last) if last else stopped, left
            why = verdict(folder, pad, newest, readable, wait, uses)
            if not why and starts:
                why = f'not deleted: deleting starts {time.strftime("%Y-%m-%d %H:%M", time.localtime(starts))}'
                with contextlib.suppress(OSError):
                    record(folder.path, folder.size, why)
            elif not why:
                why = delete(folder, pad, wait, uses)
            rows.append((folder.path, folder.size, why or reason(folder.path, wait, uses), not why))
            left += folder.size if why else 0
        if uses.broken:
            break
        stopped = (pad, '')
    return rows, stopped, left


def sweep(dry=False):
    """One pass over the scratchpads, at most hourly unless space is low. With `dry` it only looks. The rows of look(), or of listing()."""
    if sys.platform != 'darwin' or ROOT == REAL and any(os.environ.get(name) for name in TESTS):
        return []   # a test never reaches the real folders
    space = free()
    low = space is not None and space < LOW
    if dry:
        return listing(low, LIST_LIMIT)
    os.makedirs(home(), exist_ok=True)
    with open(home('lock'), 'a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return []
        last = awake.load(home('last'))
        if not low and usage.number(last.get('at')) and clock() - last['at'] < 3600:
            return []
        stamp = {'at': clock(), 'bytes': last.get('bytes')}
        with contextlib.suppress(OSError):   # a full disk ends no sweep: only the log decides
            keep(home('last'), stamp)   # first, so that a sweep that fails is not tried at every tick
        empty_trash()
        lock.seek(0)
        pad, _, folder = lock.read().partition('\0')
        pads = sorted(scratchpads())
        # go on where the last one stopped: at the pad it did not finish, else after the one it did
        later = [p for p in pads if p[0] > pad or folder and p[0] == pad]
        pads = later + [p for p in pads if p not in later]
        deadline = time.monotonic() + LIMIT
        since = awake.load(home('since')).get('at')
        if not usage.number(since):
            since = clock()
            with contextlib.suppress(OSError):   # unwritten, it is new at every sweep, so the first day does not end
                keep(home('since'), {'at': since})
        starts = since + 86400
        rows, stopped, left = look(pads, low, deadline,starts if clock() < starts else None, (pad, folder))
        if stopped:
            with contextlib.suppress(OSError), open(home('lock'), 'w') as at:   # its own handle, so that closing it may fail too
                at.write('\0'.join(stopped))
        with contextlib.suppress(OSError):
            keep(home('last'), {**stamp, 'bytes': left})
        with contextlib.suppress(Exception):   # the notice never fails a sweep
            import offer
            offer.notice(max(deadline, time.monotonic() + NOTICE))
    return rows


def keep(path, value):
    with open(path, 'w') as f:
        json.dump(value, f)


def human(size):
    for unit in ('B', 'KB', 'MB'):
        if size < 1000:
            return f'{size:.0f} {unit}'
        size /= 1000
    return f'{size:.1f} GB'


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args != ['--list']:
        sys.exit('usage: cleanup.py --list   (it deletes nothing)')
    import offer
    end = time.monotonic() + LIST_BUDGET
    rows = sweep(dry=True)
    going, staying = [row for row in rows if row[3]], sorted((row for row in rows if not row[3]), key=lambda row: -row[1])
    for path, size, reason, goes in sorted(going + staying[:10], key=lambda row: -row[1]):
        print(f'{"goes " if goes else "stays"} {human(size):>9}  {shown(path)}  {reason}')
    if staying[10:]:
        print(f'{len(staying[10:])} more folder{"" if len(staying[10:]) == 1 else "s"}, {human(sum(r[1] for r in staying[10:]))}')
    pads = {pad for pad, _ in scratchpads()}
    folders = [row for row in rows if row[0] not in pads]
    missed = sum(row[2] == LATE for row in folders)

    def count(n, word):
        return f'{n} {word}{"" if n == 1 else "s"}'
    print(f'{len(folders)} folders, {human(sum(r[1] for r in rows))} in all, {len(going)} would go '
          f'({human(sum(r[1] for r in going))}), {count(missed, "folder")} and {count(len(rows) - len(folders), "scratchpad")} '
          f'not checked, out of time')
    offer.show(end)


if __name__ == '__main__':
    sys.modules['cleanup'] = sys.modules[__name__]   # so that copies.py gets this module and not a second one
    main()
