"""What /wipe may delete among tool caches, installs of quiet projects and temp folders of ended chats (docs/specs/wipe.md
R6-R8). It only reads. The core deletes, and asks each item's `still()` right before."""
import base64, csv, glob,hashlib, json, os, plistlib, re, shutil, stat, time, unicodedata

import burst, cleanup

HOUR, DAY = 3600, 86400
QUIET_PROJECT, QUIET_TEMP = 7 * DAY, 6 * HOUR
MARKER = '.wipe-keep'
LATE = 'not checked in time'
DEPTH, BUDGET = 8, 100_000   # how deep and over how many folders projects are looked for
UNWALKED = ('library', 'applications', 'movies', 'music', 'pictures', 'dropbox', 'google drive')
CLOUD = ('onedrive', 'icloud drive', 'dropbox', 'google drive')
# a folder with one of these is a repo, as is a bare git repo
REPOS = {'.git', '.hg', '.jj', '.svn', '.bzr'}

# (folder below home, the programs that use it, (argv, environment variable that names the folder) or None).
# `{}` in argv is the folder, `{parent}` the one above it.
CACHES = (
    ('.npm/_cacache', ('npm', 'npx'), (('npm', 'cache', 'clean', '--force', '--cache', '{parent}'), None)),
    ('.npm/_npx', ('npm', 'npx'), None),
    ('.npm/_prebuilds', ('npm', 'npx'), None),
    ('Library/Caches/pip', ('pip',), (('pip3', 'cache', 'purge'), 'PIP_CACHE_DIR')),
    ('Library/Caches/Homebrew/downloads', ('brew',), None),
    ('Library/Caches/Yarn', ('yarn',), (('yarn', 'cache', 'clean'), 'YARN_CACHE_FOLDER')),
    ('Library/pnpm/store', ('pnpm',), (('pnpm', 'store', 'prune', '--store-dir', '{}'), None)),
    ('Library/Caches/pnpm', ('pnpm',), None),
    ('.cache/uv', ('uv', 'uvx'), (('uv', 'cache', 'clean', '--cache-dir', '{}'), None)),
    ('Library/Caches/go-build', ('go',), (('go', 'clean', '-cache'), 'GOCACHE')),
    ('.cargo/registry/cache', ('cargo', 'rustc'), None),
    ('.cargo/registry/src', ('cargo', 'rustc'), None),
    ('.bun/install/cache', ('bun', 'bunx'), None),
    ('Library/Caches/bun', ('bun', 'bunx'), None),
    # only the browsers: beside them lie the profiles of automated browsers, with their sign ins
    *((f'Library/Caches/ms-playwright/{browser}-*', ('playwright',), None)
      for browser in ('chromium', 'chromium_headless_shell', 'firefox', 'webkit', 'ffmpeg')),
    # only the downloads: deno keeps the data of programs beside them
    *((f'Library/Caches/deno/{part}', ('deno',), None) for part in ('deps', 'remote', 'npm', 'gen', 'registries')),
    ('Library/Caches/node-gyp', ('node-gyp', 'npm'), None),
    ('Library/Caches/electron', ('electron-builder',), None),
    ('Library/Caches/typescript', ('tsserver',), None),
    ('Library/Caches/pipenv', ('pipenv',), None),
    ('.cache/node/corepack', ('corepack',), None),
    ('.cache/pkg', ('pkg',), None),
    ('.cache/prisma', ('prisma',), None),
)


def under(path, root):
    return path == root or path.startswith(root + os.sep)


def real(path, root):
    """A file or folder of this user below `root`, on its volume, with no symlink on the way."""
    try:
        s, top = os.lstat(path), os.lstat(root)
    except OSError:
        return False
    return (path != root and under(path, root) and os.path.realpath(path) == path and s.st_uid == os.getuid()
            and s.st_dev == top.st_dev and (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode)))


def synced(home):
    """The folders of home that iCloud Drive syncs."""
    cloud = os.path.join(home, 'Library', 'Mobile Documents', 'com~apple~CloudDocs')
    return [os.path.join(home, name) for name in ('Documents', 'Desktop') if os.path.lexists(os.path.join(cloud, name))]


def never(world, path, root):
    """Why R10 keeps this path, or None."""
    parts = path.lower().split(os.sep)
    if '.claude' in parts or 'backups' in parts:
        return 'it is under a .claude or backups folder'
    if any(under(path, at) for at in (world.state, world.config)):
        return 'it is Claude state or config'
    own = os.path.relpath(path, world.home).lower().split(os.sep)
    if under(path, world.home) and (own[:2] in (['library', 'cloudstorage'], ['library', 'mobile documents'])
                                    or own[0].startswith(CLOUD) or any(under(path, at) for at in synced(world.home))):
        return 'it is cloud synced'
    at = path
    while under(at, root):
        if os.path.lexists(os.path.join(at, MARKER)):
            return f'a {MARKER} file keeps it'
        at = os.path.dirname(at)
    return None


def budget(world, phase):
    """When this phase of the search has to end, or None: the run has no time limit."""
    return getattr(world, 'until', lambda phase: None)(phase)


def in_time(until):
    if until is not None and time.monotonic() > until:
        raise cleanup.Late()


def measure(path, skip=lambda at: False, newer=None, until=None):
    """(size, newest change, fingerprint, why it must stay or None) of a tree, walked without following a symlink.
    It stops at the first change after `newer`, and raises cleanup.Late after `until`."""
    size, newest, why, seen, todo = 0, 0, None, [], [path]
    try:
        device = os.lstat(path).st_dev
        while todo:
            at = todo.pop()
            in_time(until)
            s = os.lstat(at)
            newest = max(newest, cleanup.changed(s))
            if newer is not None and newest > newer:
                break
            size += s.st_blocks * 512
            seen.append((at, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ino))
            if os.path.basename(at) == MARKER:
                why = f'a {MARKER} file keeps it'
            if s.st_uid != os.getuid() or s.st_dev != device:
                why = 'part of it is of another user or volume'
            elif stat.S_ISDIR(s.st_mode):
                todo += [os.path.join(at, n) for n in os.listdir(at) if not skip(os.path.join(at, n))]
    except OSError:
        why = 'cannot read part of it'
    return size, newest, hashlib.sha1(repr(sorted(seen)).encode(errors='surrogateescape')).digest(), why


# --- own work in an install: a later install renews the record, so the times of the files prove nothing

UNVERIFIED = 'its install cannot be verified'
OWN = 'it holds a file or folder that no tool installed'
VENV_TOP = ('pyvenv.cfg', '.gitignore', '.lock', 'cachedir.tag', '.ds_store')
ACTIVATE = re.compile(r'(de)?activate(\.(csh|fish|bat|ps1|nu)|_this\.py)?|pydoc\.bat', re.I)
MACH_O = (b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe')


def own_work(path, until=None):
    """None when every file of the install in `path` is one a tool put there, else why it stays. A link is never
    followed. Raises cleanup.Late after `until`."""
    name = os.path.basename(path)
    try:
        if os.path.islink(path):
            return UNVERIFIED
        if name in ('.venv', 'venv'):
            return own_venv(path, until)
        if name == 'node_modules':
            return own_modules(path, until)
        if name in ('target', '.next'):
            return 'a file in it is not from its tool' if cleanup.strange(path) else None
        return UNVERIFIED
    except (OSError, ValueError, LookupError, TypeError, AttributeError, csv.Error):
        return UNVERIFIED


def entries(path, until):
    in_time(until)
    with os.scandir(path) as found:
        return list(found)


def own_venv(path, until):
    """Each file is in a RECORD with the hash given there, is compiled from one, or is what every venv holds."""
    listed = {}   # file: the hashes RECORD files give for it
    for record in glob.glob(os.path.join(glob.escape(path), 'lib', 'python*', 'site-packages', '*.dist-info', 'RECORD')):
        in_time(until)
        site = os.path.dirname(os.path.dirname(record))
        with open(record, newline='', encoding='utf-8') as f:
            for row in csv.reader(f):
                if row:
                    told = listed.setdefault(os.path.normpath(os.path.join(site, row[0])), set())
                    told.update(row[1:2])
    made = os.lstat(os.path.join(path, 'pyvenv.cfg')).st_mtime
    top, hashed, todo = os.path.join(path, ''), [], [path]
    while todo:
        at = todo.pop()
        parts = at[len(top):].split(os.sep) if at != path else []
        for entry in entries(at, until):
            full, name, s = entry.path, entry.name, entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(s.st_mode):
                todo.append(full)
            elif stat.S_ISLNK(s.st_mode):
                to = os.readlink(full)
                if not (full in listed or parts == ['bin'] and os.path.basename(to).startswith('python')
                        or not parts and name == 'lib64' and to == 'lib'):
                    return OWN
            elif not stat.S_ISREG(s.st_mode):
                return OWN
            elif full in listed:
                if listed[full] - {''}:
                    hashed.append(full)
            elif not (name.endswith('.pyc')
                      or not parts and name.lower() in VENV_TOP or name == '.DS_Store'
                      # an edit of an activate script, such as an exported key, is later than the venv
                      or parts == ['bin'] and ACTIVATE.fullmatch(name) and s.st_mtime <= made + cleanup.SLACK
                      or len(parts) == 3 and parts[::2] == ['lib', 'site-packages']
                      and name in ('_virtualenv.py', '_virtualenv.pth')
                      or parts == ['bin'] and re.fullmatch(r'pythonw?[\d.]*', name) and head(full) in MACH_O):
                return OWN
    for full in hashed:
        if not any(told and matches(full, told, until) for told in listed[full]):
            return 'an installed file was changed'
    return None


def head(path):
    with open(path, 'rb') as f:
        return f.read(4)


def matches(path, told, until):
    algorithm, _, digest = told.partition('=')
    if algorithm not in ('sha256', 'sha384', 'sha512'):
        return False
    found = hashlib.new(algorithm)
    with open(path, 'rb') as f:
        while chunk := f.read(1 << 20):
            in_time(until)
            found.update(chunk)
    return base64.urlsafe_b64encode(found.digest()).decode().rstrip('=') == digest.rstrip('=')


def own_modules(path, until):
    """For npm each package folder at each level is in its list. For pnpm the top holds only what pnpm makes. What lies
    inside a package cannot be verified."""
    marks = set(os.listdir(path))
    if marks & {'.yarn-integrity', '.yarn-state.yml'}:
        return UNVERIFIED
    if '.modules.yaml' in marks:
        return own_pnpm(path, until)
    with open(os.path.join(path, '.package-lock.json'), encoding='utf-8') as f:
        packages = set(json.load(f)['packages'])
    todo = [(path, 'node_modules/')]
    while todo:
        at, prefix = todo.pop()
        found = []   # (entry, its name as npm lists it)
        for entry in entries(at, until):
            name, folder = entry.name, entry.is_dir(follow_symlinks=False)
            if name == '.DS_Store' or at == path and name == '.package-lock.json' or folder and name in cleanup.CACHED:
                continue
            if name == '.bin' and folder:
                if not all(e.is_symlink() for e in entries(entry.path, until)):
                    return OWN
            elif name.startswith('@') and folder:
                found += [(e, f'{name}/{e.name}') for e in entries(entry.path, until) if e.name != '.DS_Store']
            else:
                found.append((entry, name))
        for entry, name in found:
            if prefix + name not in packages:
                return OWN
            if entry.is_symlink():
                continue
            if not entry.is_dir():
                return OWN
            inner = os.path.join(entry.path, 'node_modules')
            if os.path.isdir(inner) and not os.path.islink(inner):
                todo.append((inner, f'{prefix}{name}/node_modules/'))
    return None


def own_pnpm(path, until):
    def shim(entry):   # pnpm writes shell scripts into .bin
        if entry.is_symlink():
            return True
        with open(entry.path, 'rb') as f:
            told = f.read(4096)
        return told.startswith(b'#!/bin/sh') and b'basedir=' in told

    for entry in entries(path, until):
        name = entry.name
        if entry.is_symlink() or name == '.DS_Store':
            continue
        if entry.is_dir():
            if name == '.pnpm' or name in cleanup.CACHED:
                continue
            if name == '.bin' and all(map(shim, entries(entry.path, until))):
                continue
            if name.startswith('@') and all(e.is_symlink() or e.name == '.DS_Store' for e in entries(entry.path, until)):
                continue
        elif name == '.modules.yaml' or name.startswith('.pnpm-workspace-state'):
            continue
        return OWN
    return None


class Found:
    def __init__(self, item, kept):
        self.Item, self.Kept, self.items, self.kept = item, kept, [], []
        self.mcp = []   # the .mcp.json files the walk saw

    def late(self, path, size=0):
        self.kept.append(self.Kept(path, size, LATE))

    def offer(self, kind, path, why, check, command=None, until=None):
        """`check(anew)` is (why it stays or None, size, fingerprint), for the scan and again for `still()`."""
        try:
            in_time(until)
            reason, size, stamp = check(False)
        except cleanup.Late:
            self.late(path)
            return
        # lsof escapes such a path, so nothing open in it would be seen
        reason = reason or (None if cleanup.printable(path) else 'its path has characters that lsof cannot print')
        if reason:
            self.kept.append(self.Kept(path, size, reason))
            return

        def still():
            reason, _, now = check(True)
            return reason or (None if now == stamp else 'it changed since the scan')
        self.items.append(self.Item(kind, path, size, why, still, command))


# --- what runs

def unknown(uses, anew):
    uses.refresh(anew)
    if not uses.table:
        return 'there is no process list'
    return 'lsof gave no answer' if uses.open is None else None


def commands(uses):
    return [p.command for pid, p in uses.table.items() if pid != os.getpid()]


def is_open(names, path):
    low = path.lower()
    return any(under(name, low) for name in names)


def runs(command, tools):
    """Whether one of the first words, which are the program and not its environment, is one of the tools."""
    for word in [w for w in command.split()[:3] if '=' not in w]:
        stem = re.sub(r'(\.(c?js|rb|py)|-cli)+$', '', os.path.basename(word))
        if stem in tools or re.sub(r'[\d.]+$', '', stem) in tools:
            return True
    return False


# --- R6

def caches(world, uses, found):
    for pattern, tools, clean in CACHES:
        for path in sorted(glob.glob(os.path.join(glob.escape(world.home), *pattern.split('/')))):
            if os.path.isdir(path) and real(path, world.home):
                cache(world, uses, found, path, tools, clean)


def cache(world, uses, found, path, tools, clean):
    # an argument, not a value in the environment or an entry of PATH
    named = re.compile(r'(?<![=:\w])' + re.escape(path) + r'(?![\w.~+-])')

    until = budget(world, 'cache')

    def check(anew):
        size, _, stamp, why = measure(path, until=None if anew else until)
        why = never(world, path, world.home) or why or unknown(uses, anew)
        if not why and any(runs(c, tools) for c in commands(uses)):
            why = f'{tools[0]} runs'
        if not why and (is_open(uses.open, path) or any(named.search(c) for c in commands(uses))):
            why = 'a process uses it'
        # projects link into the pnpm store, and only pnpm knows which part none of them uses
        why = why or ('pnpm cannot be run to prune it' if prune and not command else None)
        return why, size, stamp

    prune = bool(clean) and clean[0][:3] == ('pnpm', 'store', 'prune')
    command = None
    if clean and shutil.which(clean[0][0]):
        argv = [word.replace('{parent}', os.path.dirname(path)).replace('{}', path) for word in clean[0]]
        command = (argv, dict(os.environ, **({clean[1]: path} if clean[1] else {})))
    why = 'download cache, only the unused part goes' if prune else 'download cache'
    found.offer('cache', path, why, check, command, until)


# --- R7

def repo_of(world, folder):
    """The outermost repo at or above `folder`, strictly below home, or None."""
    repo = None
    while under(folder, world.home) and folder != world.home:
        if os.path.lexists(os.path.join(folder, '.git')):
            repo = folder
        folder = os.path.dirname(folder)
    return repo


def other_repo(world, folder):
    """The `.hg` or the like of a repo at or above `folder`, up to home, or None."""
    while under(folder, world.home):
        for kind in sorted(REPOS - {'.git'}):
            if os.path.lexists(os.path.join(folder, kind)):
                return kind
        folder = os.path.dirname(folder)
    return None


def start_of(world, here):
    """The project that the folder the command was typed in belongs to."""
    at = here
    while under(at, world.home) and at != world.home:
        if any(os.path.isfile(os.path.join(at, n)) for n in ('package.json', 'Cargo.toml', *cleanup.PYTHON)):
            break
        at = os.path.dirname(at)
    return repo_of(world, here) or (at if at != world.home else here)


def walked(world):
    """(the rebuildable folders a tool made, every symlink seen on the way, every .mcp.json)."""
    installs, links, mcp, seen = set(), [], [], set()
    cloud = synced(world.home)
    # what is on PATH is in use, and .local is not walked. First, so that a cut walk has seen them
    bins = [os.path.realpath(os.path.join(world.home, *f.split('/'))) for f in ('.local/bin', 'bin')]
    starts = [*bins, world.home, *world.projects, *([start_of(world, world.here)] if world.here else [])]
    todo = [(os.path.normpath(at), 0) for at in starts]
    until = budget(world, 'walk')
    while todo and len(seen) < BUDGET:
        in_time(until)
        at, depth = todo.pop(0)
        if at in seen or not under(at, world.home) or os.path.realpath(at) != at:
            continue
        seen.add(at)
        try:
            with os.scandir(at) as entries:
                entries = list(entries)
        except OSError:
            continue
        for entry in entries:
            low = entry.name.lower()
            if low == '.mcp.json':
                mcp.append(entry.path)
            if entry.is_symlink():
                links += targets(entry.path)
            elif not entry.is_dir():
                continue
            elif entry.name in cleanup.KINDS:
                if cleanup.proof(entry.path):
                    installs.add(entry.path)
                else:   # it stays, and what it links to must too. find() sweeps the proven ones
                    links += symlinks(entry.path, until)
            elif not (low.startswith(('.', *CLOUD)) or low in UNWALKED or entry.path in cloud) and depth < DEPTH:
                todo.append((entry.path, depth + 1))
    return sorted(installs), links, mcp


def configured(world, mcp):
    """What LaunchAgents, the crontab and the Claude config run, as texts, or None: one of them cannot be read."""
    table = world.crontab()
    if table is None:
        return None
    texts = [table]
    try:
        for file in glob.glob(os.path.join(glob.escape(world.home), 'Library', 'LaunchAgents', '*.plist')):
            with open(file, 'rb') as f:
                texts += strings(plistlib.load(f))
        claude = {os.path.join(world.home, '.claude.json'), os.path.join(world.config, '.claude.json')}
        settings = {os.path.join(world.config, n) for n in ('settings.json', 'settings.local.json')}
        for file in claude | settings:
            if not os.path.lexists(file):
                continue
            with open(file) as f:
                told = json.load(f)
            # of these files only what runs something. `projects` in .claude.json names every project there ever was
            used = [told.get(k) for k in ('hooks', 'mcpServers', 'env', 'statusLine')]
            used += [p.get('mcpServers') for p in told.get('projects', {}).values()]
            texts += strings(used)
        desktop = os.path.join(world.home, 'Library', 'Application Support', 'Claude', 'claude_desktop_config.json')
        for file in (desktop, *mcp):
            if not os.path.lexists(file):
                continue
            with open(file) as f:
                servers = json.load(f).get('mcpServers')
            texts += strings(servers or [])
            if servers and file != desktop:   # a project's servers run in its folder and may name it from there
                folder = os.path.dirname(file)
                texts += [folder, *(os.path.normpath(os.path.join(folder, text)) for text in strings(servers))]
    except Exception:   # any file that makes no sense keeps everything
        return None
    return texts


def plain(text):
    """One spelling for the ways to write a path: no letter case, unicode form, quotes or backslashes."""
    folded = unicodedata.normalize('NFD', text).casefold()
    return re.sub(r'[\\\'"]', '', unicodedata.normalize('NFC', folded))


def strings(told):
    """Every text in what a plist or JSON file holds."""
    if isinstance(told, dict):
        told = [*told, *told.values()]
    if isinstance(told, list):
        return [text for value in told for text in strings(value)]
    return [told.decode(errors='replace') if isinstance(told, bytes) else str(told)]


def naming(world, project):
    """Whether a text names the project, however its path is written there."""
    home, path = plain(world.home), re.compile(re.escape(plain(project)) + r'(?![\w.~+-])')
    at_home = re.compile(r'\$\{home\}|\$home(?!\w)|(?<![\w./-])~(?:' + re.escape(os.path.basename(home)) + r')?(?![\w.~+-])')
    return lambda text: bool(path.search(at_home.sub(lambda _: home, plain(text))))


def in_use(world, uses, project, anew, mcp):
    why = unknown(uses, anew) or uses.running(project, project)
    if why:
        return why
    sibling = re.compile(r'\.\./' + re.escape(os.path.basename(project)) + r'(?![\w.~+-])', re.I)
    if any(sibling.search(c) for c in commands(uses)):
        return 'a process uses its project'
    held, named = cleanup.jobs(), naming(world, project)
    # cron starts in home, so its lines may name the project from there
    from_home = re.compile(r'(?<![\w./~-])(?:\./)?' + re.escape(plain(os.path.relpath(project, world.home))) + r'(?![\w.~+-])')
    if held is None:
        return 'a cq job cannot be read'
    if any(under(cwd.lower(), project.lower()) or any(map(named, strings(json.loads(text)))) for cwd, text in held):
        return 'a cq job waits or runs in its project'
    texts = configured(world, {*mcp, os.path.join(project, '.mcp.json')})   # its own may be newer than the scan
    if texts is None:
        return 'a LaunchAgent, crontab or Claude config cannot be read'
    if any(map(named, texts)) or from_home.search(plain(texts[0])):   # texts[0] is the crontab
        return 'a LaunchAgent, crontab or Claude config names its project'
    return None


def installs(world, uses, found, folders, links):
    device = os.lstat(world.home).st_dev
    until, changes = budget(world, 'install'), {}
    for path in folders:
        if real(path, world.home):
            install(world, uses, found, path, links, device, changes, until)


def unproven(path, device, until):
    """(why `path` is not an install that its tool can make again, or None; the folder as cleanup.inside tells it)."""
    folder = cleanup.inside(path, device)
    why = None if cleanup.proof(path) else 'nothing beside it can make it again'
    return why or cleanup.tracked(path) or folder.why or own_work(path, until), folder


def install(world, uses, found, path, links, device, changes, until):
    project = repo_of(world, os.path.dirname(path)) or os.path.dirname(path)
    reached = any(under(to.lower(), project.lower()) and not under(link, project) for link, to in links)
    other = other_repo(world, project)

    def rebuildable(at):
        return os.path.basename(at) in cleanup.KINDS and os.path.isdir(at) and cleanup.proof(at)

    def check(anew):
        # the cheap proofs first: the walk of the install is only for what may go, and for the size in the report
        why, newest = never(world, path, world.home), 0
        if not why and project == world.home:
            why = 'its project is the home folder'
        if not why and other:
            why = f'its project is under {other}, and git cannot tell what is tracked there'
        if not why and reached:
            why = 'another project reaches it through a link'
        if not why:
            newer = world.now - QUIET_PROJECT
            if anew or project not in changes:
                changes[project] = measure(project, rebuildable, newer, None if anew else until)[1::2]
            newest, unread = changes[project]
            why = 'its project changed in the last 7 days' if newest > newer else unread
        bad, folder = (why, cleanup.inside(path, device)) if why else unproven(path, device, None if anew else until)
        why = bad or in_use(world, uses, project, anew, found.mcp) or measure(path)[3]
        return why, folder.size, (folder.ino, folder.size, folder.newest, newest)

    found.offer('install', path, 'rebuildable, project quiet for 7 days', check, until=until)


# --- R8

def chat_folders(world):
    """[(path, chat id)] of `<project>/<session id>` and `s/<number>`."""
    found = []
    try:
        projects = sorted(os.listdir(world.temp))
    except OSError:
        return found
    for name in projects:
        at = os.path.join(world.temp, name)
        if not os.path.isdir(at) or not real(at, world.temp):
            continue
        try:
            chats = sorted(os.listdir(at))
        except OSError:
            continue
        for chat in chats:
            path = os.path.join(at, chat)
            if (re.fullmatch(cleanup.SID, chat) or name == 's' and chat.isdigit()) and os.path.isdir(path) and real(path, world.temp):
                found.append((path, chat))
    return found


IN_CHAT = 'a running chat uses it'


def may_hold(uses, pid, path):
    """Whether the claude process `pid`, which left no session record, may use this chat folder."""
    cwd = uses.cwd_of.get(pid)
    if not cwd or not cwd.isascii() or '\\' in cwd:   # its folder cannot be told for sure
        return True
    # Claude Code names a project's temp folder after its path, and cuts a long name short with a hash
    project, slug = os.path.basename(os.path.dirname(path)).lower(), re.sub('[^a-zA-Z0-9]', '-', cwd).lower()
    return project in ('s', slug) or len(slug) > 200 and project.startswith(slug[:200])


def ended(world, uses, path, chat, newest, anew):
    """Why this chat folder may belong to a chat that has not ended, or is in use, or None."""
    why = unknown(uses, anew)
    if why:
        return why
    try:
        if getattr(uses, 'chats_of', None) != uses.read:   # a fresh process list reads the chats afresh
            left = set()
            used, since = cleanup.chats(uses.table, uses.seen, idle_too=True, unrecorded=left)
            uses.chats = used, since, {s['sid'].lower() for s in burst.subagents()}, left
            uses.chats_of = uses.read
        used, since, agents, left = uses.chats
    except Exception:   # whatever the records hold, a chat that cannot be told counts as running
        return 'the running chats cannot be told'
    low = chat.lower()
    if (low in used or low in agents or any(may_hold(uses, pid, path) for pid in left)
            or any(low in c.lower() for c in commands(uses) if len(low) > 8)):
        return IN_CHAT
    if since is not None and newest >= since:
        return 'a running chat cannot be told from its chat'
    held = cleanup.jobs()
    if held is None:
        return 'a cq job cannot be read'
    named = re.compile('(?<=/)' + re.escape(chat) + r'(?![\w-])', re.I)
    if any(under(cwd.lower(), path.lower()) or named.search(text) for cwd, text in held):
        return 'a cq job waits or runs in it'
    names = re.compile(re.escape(path.removeprefix('/private')) + r'(?![\w.~+-])', re.I)
    if is_open(uses.cwds, path) or any(names.search(c) for c in commands(uses)):
        return 'a process uses it'
    if world.now - newest < QUIET_TEMP:
        return 'it changed in the last 6 hours'
    return None


def chat_installs(chat):
    """(the folders in the chat folder that an install can be in, whether it holds folders only). A repo is not looked
    into."""
    installs, bare = [], True
    for at, folders, files in os.walk(chat):
        names = {n.lower() for n in folders + files}
        if files or any(os.path.islink(os.path.join(at, n)) for n in folders):
            bare = False
        if names & REPOS or names >= {'head', 'objects', 'refs'}:
            bare = False
            folders[:] = []
            continue
        for name in [n for n in folders if n in cleanup.KINDS]:
            folders.remove(name)
            full = os.path.join(at, name)
            bare = False
            if not os.path.islink(full):
                installs.append(full)
    return sorted(installs), bare


def reached(links, part, chat):
    """Whether a link from outside reaches `part`: into the project of an install, or at a folder around it."""
    project = (part if part == chat else os.path.dirname(part)).lower()
    return any(under(to.lower(), project) and not under(link.lower(), project)
               or under(part.lower(), to.lower()) and not under(link, chat) for link, to in links)


def targets(link):
    """[(link, where it points)]: its first step and the end of the chain."""
    first = os.path.normpath(os.path.join(os.path.dirname(link), os.readlink(link)))
    return [(link, to) for to in {first, os.path.realpath(link)}]


def symlinks(root, until):
    """[(link, where it points)] of all below `root`. It is whole or it raises cleanup.Late."""
    links, todo = [], [root]
    while todo:
        in_time(until)
        try:
            with os.scandir(todo.pop()) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        links += targets(entry.path)
                    elif entry.is_dir(follow_symlinks=False):
                        todo.append(entry.path)
        except OSError:
            continue
    return links


def temps(world, uses, found, outside):
    """`outside`: the symlinks of the projects."""
    folders, until = chat_folders(world), budget(world, 'temp')
    try:
        links = list(outside) + symlinks(world.temp, until)
    except cleanup.Late:
        for path, _ in folders:
            found.late(path)
        return
    sized, running = [], []
    for path, chat in folders:
        # such a folder stays whatever it holds, and can hold most of the files: it is only sized, after the others
        if ended(world, uses, path, chat, 0, False) == IN_CHAT:
            running.append(path)
            continue
        try:
            sized.append((measure(path, until=until), path, chat))
        except cleanup.Late:
            found.late(path)
    for whole, path, chat in sorted(sized, key=lambda told: -told[0][0]):   # a cut budget then costs little
        try:
            in_time(until)
            temp(world, uses, found, path, chat, links, whole, until)
        except cleanup.Late:
            found.late(path, whole[0])
    for path in running:
        try:
            size = measure(path, until=until)[0]
        except cleanup.Late:
            size = 0
        found.kept.append(found.Kept(path, size, IN_CHAT))


def temp(world, uses, found, path, chat, links, whole, until):
    """Only a verified install goes, or the whole chat folder when it holds no file. Every other file stays."""
    def gone(newest, unread, anew):
        """Why nothing in the chat folder may go, or None."""
        why = never(world, path, world.temp) or (unread if unread == 'cannot read part of it' else None)
        return why or ended(world, uses, path, chat, newest, anew)

    size = whole[0]
    why = gone(whole[1], whole[3], False)
    if why:
        found.kept.append(found.Kept(path, size, why))
        return
    parts, bare = chat_installs(path)
    device, offered = os.lstat(world.temp).st_dev, len(found.items)
    for part in [path] if bare else parts:
        def check(anew, part=part):
            if anew:
                _, newest, _, unread = measure(path)
                why = gone(newest, unread, True)
            else:
                why = None
            size, _, stamp, unfit = whole if part == path and not anew else measure(part, until=None if anew else until)
            why = why or never(world, part, world.temp) or unfit
            why = why or ('a link from outside points at it' if reached(links, part, path) else None)
            # lsof escapes an odd name, so the file is not matched by itself: the printable start of its path still is
            why = why or ('a file in it is open' if is_open(uses.open, part) else None)
            if not why and part != path:
                why = unproven(part, device, None if anew else until)[0]
            return why, size, stamp
        found.offer('temp', part, 'empty folder or install of a chat that has ended', check, until=until)
    if not bare:
        rest = size - sum(item.size for item in found.items[offered:])
        found.kept.append(found.Kept(path, rest, 'its files stay, only a verified install goes'))


def find(world):
    from wipe import Item, Kept
    found, uses = Found(Item, Kept), cleanup.Uses()
    caches(world, uses, found)
    try:
        folders, links, found.mcp = walked(world)
    except cleanup.Late:   # a project that reaches into another one may be unseen: none of both kinds may go
        found.late(world.home)
        found.late(world.temp)
        return found.items, found.kept
    until = budget(world, 'install')
    try:
        for path in folders:
            links += symlinks(path, until)
    except cleanup.Late:   # a link inside an install may be unseen, so none of either kind may go
        for path in (*folders, world.temp):
            found.late(path)
        return found.items, found.kept
    installs(world, uses, found, folders, links)
    temps(world, uses, found, links)
    return found.items, found.kept
