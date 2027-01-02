"""The table of /wipe (docs/specs/wipe.md R1): what each kind is, how it is proven and who runs it. wipe.py deletes
what is found, except that a kind with an `act` deletes through it: uv, Docker and Ollama models. A check proves from
the path alone that a thing is of its kind, since the index is untrusted."""
import base64, collections, csv, ctypes, fnmatch, functools, glob, hashlib, importlib, json, os, re, shutil, stat
import struct, subprocess, urllib.parse

import wipe

DAY = 86400
SLACK = 60   # seconds a file may be newer than the record of the install
GONE = 'it is not there'
OTHER = 'not a thing of this kind'
CLOUD_ONLY, opened = wipe.CLOUD_ONLY, wipe.opened


def text_of(path):
    with opened(path, 'r', encoding='utf-8') as f:
        return f.read()


def entries(path):
    with os.scandir(path) as found:
        return list(found)


def home_parts(world, path):
    """The names from home down to the path, or () when it is not a plain path below home."""
    if not isinstance(path, str) or os.path.normpath(path) != path or not wipe.below(path, world.home):
        return ()
    return tuple(os.path.relpath(path, world.home).split(os.sep))


def sift(world, kind, paths, check, why, told=None):
    """(items, kept) of the paths: those the check knows as its kind, split by whether one is in use. told: gets what
    the check keeps as a database or a credential, for told_kept()."""
    items, kept = [], []
    for path in paths:
        said = check(world, wipe.Item(kind, path, 0, why))
        if said is None:
            size, busy = wipe.sizeof(world, path), wipe.used(world, path)
            if busy:
                kept.append(wipe.Kept(path, size, busy))
            else:
                items.append(wipe.Item(kind, path, size, why, world.home))
        elif told is not None and said in (DATA, wipe.SECRET):
            told.setdefault((os.path.dirname(path), said), []).append(path)
        elif kind in ('caches', 'uv') and said != OTHER:   # such as a running tool
            kept.append(wipe.Kept(path, wipe.sizeof(world, path), said))
    return items, kept


def told_kept(world, told):
    """One Kept for each folder and reason. told: {(folder, why): the paths kept there}."""
    return [wipe.Kept(folder, sum(wipe.sizeof(world, p) for p in paths), why)
            for (folder, why), paths in sorted(told.items())]


# --- kind 2: build folders of projects

BUILD = 'a build folder its tool can make again'
LOCKS = ('package-lock.json', 'npm-shrinkwrap.json', 'yarn.lock', 'pnpm-lock.yaml', 'bun.lock', 'bun.lockb')
PYTHON = ('pyproject.toml', 'uv.lock', 'poetry.lock', 'Pipfile', 'setup.py')
NODE_RECORDS = ('.package-lock.json', '.modules.yaml')   # what npm and pnpm write last
CACHED = ('.cache', '.vite', '.vite-temp')   # what tools write into node_modules after an install
VENV_TOP = ('pyvenv.cfg', '.gitignore', '.lock', 'cachedir.tag', '.ds_store')
ACTIVATE = re.compile(r'(de)?activate(\.(csh|fish|bat|ps1|nu)|_this\.py)?|pydoc\.bat', re.I)
MACH_O = (b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe')
# what cargo and Next put into their folders: any other name can be a result or a note of the user's
TARGET = ('CACHEDIR.TAG', '.rustc_info.json', '.rustdoc_fingerprint.json', '.future-incompat-report.json', 'doc',
          'package', '.DS_Store')
TRIPLE = re.compile(r'(x86_64|i[3-6]86|aarch64|arm\w*|thumb\w+|wasm32|wasm64|riscv\w+|powerpc\w*|mips\w*|s390x|sparc\w*|'
                    r'loongarch64)(-[a-z0-9_.]+){1,3}')
PROFILE = ('build', 'deps', 'examples', 'incremental', '.fingerprint')
BUILT = ('.d', '.rlib', '.rmeta', '.a', '.so', '.dylib', '.dll', '.exe', '.lib', '.pdb', '.wasm',
         '.cargo-lock', '.cargo-build-lock', '.cargo-artifact-lock', '.DS_Store')
NEXT = ('BUILD_ID', 'build', 'cache', 'dev', 'diagnostics', 'lock', 'package.json', 'server', 'static', 'trace',
        'turbopack', 'types', '.DS_Store', 'app-path-routes-manifest.json', 'build-manifest.json',
        'react-loadable-manifest.json', 'routes-manifest.json', 'prerender-manifest.json', 'images-manifest.json',
        'export-marker.json', 'required-server-files.json', 'required-server-files.js', 'next-server.js.nft.json',
        'next-minimal-server.js.nft.json')


def proof(path):
    """Whether a tool made this folder and can make it again."""
    name, beside = os.path.basename(path), os.path.dirname(path)

    def has(*names, at=beside):
        return any(os.path.isfile(os.path.join(at, n)) for n in names)
    if name == 'node_modules':
        return has('package.json', *LOCKS) and has(*NODE_RECORDS, at=path)
    if name in ('.venv', 'venv'):
        return has('pyvenv.cfg', at=path) and (
            has(*PYTHON) or bool(glob.glob(os.path.join(glob.escape(beside), 'requirements*.txt'))))
    if name == '.next':
        return has('package.json')
    return name == 'target' and has('Cargo.toml') and has('CACHEDIR.TAG', at=path)


def strange(path):
    """Whether a `target` or `.next` holds a name its tool does not make."""
    if os.path.basename(path) == '.next':
        return any(e.name not in NEXT for e in entries(path))

    def profile(at):
        found = entries(at)
        deps = {e.name for e in found if e.is_file(follow_symlinks=False)}
        return any(not (e.name in PROFILE or e.name.endswith('.dSYM') if e.is_dir(follow_symlinks=False) else
                        e.name.endswith(BUILT) or e.stat(follow_symlinks=False).st_mode & 0o111
                        and e.name + '.d' in deps) for e in found)

    def cargo(at, top):
        for e in entries(at):
            folder = e.is_dir(follow_symlinks=False)
            if folder and e.name in ('debug', 'release'):
                if profile(e.path):
                    return True
            elif folder and top and TRIPLE.fullmatch(e.name):
                if cargo(e.path, False):
                    return True
            elif folder and e.name == 'tmp':
                if entries(e.path):
                    return True
            elif e.name not in TARGET:
                return True
        return False
    return cargo(path, True)


def install_record(path):
    """(mtime, ctime) of the record of the last install, or None."""
    if os.path.basename(path) == 'node_modules':
        pick, files = min, [os.path.join(path, name) for name in NODE_RECORDS]
    else:
        pick, files = max, glob.glob(os.path.join(glob.escape(path), 'lib', 'python*', 'site-packages',
                                                  '*.dist-info', 'RECORD'))
    found = [(s.st_mtime, s.st_ctime) for s in map(os.lstat, filter(os.path.isfile, files))]
    return tuple(map(pick, zip(*found))) if found else None


def changed_inside(path):
    """Why a walk of an install or build folder keeps it: a repo, an immutable file, a file edited after the install."""
    name = os.path.basename(path)
    installed = name in ('node_modules', '.venv', 'venv')
    done = install_record(path) if installed else None
    if installed and done is None:
        return 'its tool left no record of the install'
    todo = [(path, False)]
    while todo:
        at, cache = todo.pop()
        found = entries(at)
        names = {e.name.casefold() for e in found}
        if '.git' in names or wipe.BARE <= names:
            return 'a git repo lies inside it'
        for e in found:
            s = e.stat(follow_symlinks=False)
            if wipe.dataless(s):   # own_work reads only after this walk
                return CLOUD_ONLY
            if s.st_flags & (stat.UF_IMMUTABLE | stat.SF_IMMUTABLE):
                return 'an immutable file lies in it'
            if stat.S_ISDIR(s.st_mode):
                todo.append((e.path, cache or at == path and e.name in CACHED))
            elif done and stat.S_ISREG(s.st_mode) and not cache and not e.name.endswith('.pyc'):
                # `cp -c -R` keeps the mtime and renews the ctime
                if s.st_mtime > done[0] + SLACK or os.lstat(e.path).st_nlink == 1 and s.st_ctime > done[1] + SLACK:
                    return 'a file changed after the install'
    return None


def own_work(path):
    """None when every file of the folder is one a tool put there, else why it stays."""
    try:
        why = changed_inside(path)
        if why:
            return why
        name = os.path.basename(path)
        if name in ('target', '.next'):
            return 'a file in it is not from its tool' if strange(path) else None
        own = own_modules if name == 'node_modules' else own_venv
        return None if own(path) else 'it holds a file that no tool installed'
    except (OSError, ValueError, LookupError, TypeError, AttributeError, RecursionError, csv.Error):
        return 'its install cannot be verified'


def own_venv(path):
    """Each file is in a RECORD with the hash given there, is compiled from one, or is what every venv holds."""
    listed = {}
    for record in glob.glob(os.path.join(glob.escape(path), 'lib', 'python*', 'site-packages', '*.dist-info', 'RECORD')):
        site = os.path.dirname(os.path.dirname(record))
        for row in csv.reader(text_of(record).splitlines()):
            if row:
                listed.setdefault(os.path.normpath(os.path.join(site, row[0])), set()).update(row[1:2])
    made = os.lstat(os.path.join(path, 'pyvenv.cfg')).st_mtime
    todo = [path]
    while todo:
        at = todo.pop()
        parts = [] if at == path else os.path.relpath(at, path).split(os.sep)
        for e in entries(at):
            name, s = e.name, e.stat(follow_symlinks=False)
            if stat.S_ISDIR(s.st_mode):
                todo.append(e.path)
            elif stat.S_ISLNK(s.st_mode):
                to = os.readlink(e.path)
                if not (e.path in listed or parts == ['bin'] and os.path.basename(to).startswith('python')
                        or not parts and name == 'lib64' and to == 'lib'):
                    return False
            elif not stat.S_ISREG(s.st_mode):
                return False
            elif e.path in listed:
                if listed[e.path] - {''} and not any(matches(e.path, told) for told in listed[e.path] if told):
                    return False
            elif not (name.endswith('.pyc') or not parts and name.lower() in VENV_TOP or name == '.DS_Store'
                      # an edit of an activate script, such as an exported key, is later than the venv
                      or parts == ['bin'] and ACTIVATE.fullmatch(name) and s.st_mtime <= made + SLACK
                      or len(parts) == 3 and parts[::2] == ['lib', 'site-packages']
                      and name in ('_virtualenv.py', '_virtualenv.pth')
                      or parts == ['bin'] and re.fullmatch(r'pythonw?[\d.]*', name) and head(e.path) in MACH_O):
                return False
    return True


def head(path):
    with opened(path) as f:
        return f.read(4)


def matches(path, told):
    algorithm, _, digest = told.partition('=')
    if algorithm not in ('sha256', 'sha384', 'sha512'):
        return False
    with opened(path) as f:
        found = hashlib.file_digest(f, algorithm)
    return base64.urlsafe_b64encode(found.digest()).decode().rstrip('=') == digest.rstrip('=')


def own_modules(path):
    """For npm each package folder at each level is in its list. For pnpm the top holds only what pnpm makes. What lies
    inside a package is only checked by its date."""
    marks = set(os.listdir(path))
    if marks & {'.yarn-integrity', '.yarn-state.yml'}:
        return False
    if '.modules.yaml' in marks:
        return own_pnpm(path)
    packages = set(json.loads(text_of(os.path.join(path, '.package-lock.json')))['packages'])
    todo = [(path, 'node_modules/')]
    while todo:
        at, prefix = todo.pop()
        found = []   # (entry, its name as npm lists it)
        for e in entries(at):
            folder = e.is_dir(follow_symlinks=False)
            if e.name == '.DS_Store' or at == path and e.name == '.package-lock.json' or folder and e.name in CACHED:
                continue
            if e.name == '.bin' and folder:
                if not all(b.is_symlink() for b in entries(e.path)):
                    return False
            elif e.name.startswith('@') and folder:
                found += [(x, f'{e.name}/{x.name}') for x in entries(e.path) if x.name != '.DS_Store']
            else:
                found.append((e, e.name))
        for e, name in found:
            if prefix + name not in packages or not (e.is_symlink() or e.is_dir()):
                return False
            inner = os.path.join(e.path, 'node_modules')
            if not e.is_symlink() and os.path.isdir(inner) and not os.path.islink(inner):
                todo.append((inner, f'{prefix}{name}/node_modules/'))
    return True


def own_pnpm(path):
    def shim(e):   # pnpm writes shell scripts into .bin
        if e.is_symlink():
            return True
        with opened(e.path) as f:
            told = f.read(4096)
        return told.startswith(b'#!/bin/sh') and b'basedir=' in told

    for e in entries(path):
        if e.is_symlink() or e.name in ('.DS_Store', '.modules.yaml') or e.name.startswith('.pnpm-workspace-state'):
            continue
        if not (e.is_dir() and (e.name == '.pnpm' or e.name in CACHED or e.name == '.bin' and all(map(shim, entries(e.path)))
                or e.name.startswith('@') and all(x.is_symlink() or x.name == '.DS_Store' for x in entries(e.path)))):
            return False
    return True


def repo_above(world, path):
    """The nearest folder at or above path, below home, that holds a .git, or None."""
    while wipe.below(path, world.home):
        if os.path.lexists(os.path.join(path, '.git')):
            return path
        path = os.path.dirname(path)
    return None


def beyond_links(world, path, unread):
    """Whether no link in the folders the search did not read could matter to path (R3): a plain download cache, a
    log, or a build folder whose own project was all read. Anything else could be linked to from there."""
    parts = home_parts(world, path)
    if updater(parts) or any(c.plain and '/'.join(parts) == c.folder for c in CACHES):
        return True
    if parts[:2] == ('Library', 'Logs') and len(parts) > 2:
        return True
    if not parts or not build_place(world, path):
        return False
    project = repo_above(world, os.path.dirname(path)) or os.path.dirname(path)
    return not any(wipe.under(at, project) or wipe.under(project, at) for at in unread)


def tracked(world, path):
    """Why git keeps this folder, or None. Every repo above it is asked."""
    at = repo_above(world, os.path.dirname(path))
    while at:
        try:   # git would read a placeholder, and so download it, also in a linked worktree's real git folder
            local = importlib.import_module('wipe_copies').local(os.path.join(at, '.git'))
        except (OSError, wipe.Stays, ValueError):
            local = False
        if not local:
            return 'git cannot tell what it tracks'
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_OPTIONAL_LOCKS='0', GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='none')
        try:   # fsmonitor would run a command from the repo's config
            done = world.run(['git', '-c', 'core.fsmonitor=false', '-C', at, 'ls-files', '-z', '--',
                              ':(icase,literal)' + os.path.relpath(path, at)],
                             capture_output=True, text=True, errors='replace', timeout=20, env=env)
        except (OSError, subprocess.SubprocessError):
            return 'git cannot tell what it tracks'
        if done.returncode:
            return 'git cannot tell what it tracks'
        if done.stdout:
            return 'git tracks files in it'
        at = repo_above(world, os.path.dirname(at))
    return None


def build_place(world, path):
    """Whether path is a build folder of a project, not one of an installed app or tool, nor one where agents work: it
    could lie in a spare copy there, and nothing in a copy is deleted."""
    parts = home_parts(world, path)
    return (len(parts) > 1 and parts[-1] in wipe.BUILDS and not parts[0].startswith('.')
            and parts[0] not in ('Library', 'Applications')
            and not any(p.endswith('.app') or p in wipe.BUILDS for p in parts[:-1])
            and not importlib.import_module('wipe_copies').in_work(world, path))


def build_check(world, item):
    path = item.path
    if not build_place(world, path) or os.path.islink(path) or not os.path.isdir(path):
        return OTHER
    return ('no proof that a tool can make it again' if not proof(path)
            else tracked(world, path) or own_work(path))


def slug(path):
    """The name Claude gives the transcripts of a folder."""
    return re.sub('[^a-zA-Z0-9]', '-', path)


def newest(paths):
    found = 0.0
    for path in paths:
        try:
            found = max(found, os.lstat(path).st_mtime)
        except OSError:
            pass
    return found


def idle_days(world, project):
    """Whole days since anything happened in the project: its own files, git, an editor or a chat."""
    files, todo = [], [project]
    while todo:
        try:
            for e in entries(todo.pop()):
                if e.is_dir(follow_symlinks=False):
                    if e.name not in wipe.BUILDS and e.name != '.git':
                        if wipe.dataless(e.stat(follow_symlinks=False)):
                            return 0
                        todo.append(e.path)
                else:
                    files.append(e.path)
        except OSError:
            return 0   # unknown is not idle
    repo = repo_above(world, project)
    if repo:
        git = os.path.join(repo, '.git')
        if os.path.isfile(git):   # a linked worktree
            try:
                git = os.path.join(repo, text_of(git).partition(':')[2].strip())
            except (OSError, ValueError):
                return 0
        files += [os.path.join(git, *n) for n in (('index',), ('HEAD',), ('logs', 'HEAD'))]
    for editor in ('Code', 'Cursor'):
        for told in glob.glob(os.path.join(glob.escape(world.home), 'Library', 'Application Support', editor,
                                           'User', 'workspaceStorage', '*', 'workspace.json')):
            try:
                folder = urllib.parse.unquote(urllib.parse.urlparse(json.loads(text_of(told))['folder']).path)
            except (OSError, ValueError, LookupError, TypeError, AttributeError):
                continue
            if wipe.under(folder, project):
                files += [e.path for e in entries(os.path.dirname(told))]
    files += glob.glob(os.path.join(glob.escape(world.config), 'projects', slug(project), '*.jsonl'))
    return max(0, int((world.now - newest(files)) // DAY))


def build_find(world):
    items, kept = sift(world, 'builds', filter(lambda p: build_place(world, p), world.survey().builds),
                       build_check, BUILD)
    return [i._replace(extra={'idle_days': idle_days(world, os.path.dirname(i.path))}) for i in items], kept, []


# --- kind 1: download caches

CACHE = 'download cache'
# Only caches: never a profile, cookies, history or app data. plain: tools copy out of it and never link into it
# (R3). Leave it unset when unsure. brew links into its downloads only from inside its own cache. Yarn v1's cache has
# no row: Plug'n'Play projects name its folders by path in .pnp.js, which no link search sees.
Cache = collections.namedtuple('Cache', 'folder tools plain', defaults=(False,))   # folder is below home
PLAIN = True
NPM = ('npm', 'npx')
CACHES = (
    Cache('.npm/_cacache', NPM, PLAIN), Cache('.npm/_npx', NPM), Cache('.npm/_prebuilds', NPM, PLAIN),
    Cache('Library/Caches/pip', ('pip',), PLAIN), Cache('Library/Caches/Homebrew/downloads', ('brew',), PLAIN),
    Cache('Library/pnpm/store', ('pnpm',)),
    Cache('Library/Caches/pnpm', ('pnpm',)), Cache('Library/Caches/go-build', ('go',), PLAIN),
    Cache('go/pkg/mod', ('go',)), Cache('.cargo/registry/cache', ('cargo', 'rustc'), PLAIN),
    Cache('.gradle/caches', ('gradle', 'gradlew')),
    Cache('Library/Caches/node-gyp', ('node-gyp', 'npm'), PLAIN),
    Cache('Library/Caches/Google/Chrome', ('Google Chrome',), PLAIN),
    Cache('Library/Caches/Firefox', ('firefox',), PLAIN),
)
UPDATERS = ('.ShipIt', '-updater')   # what an app's updater leaves in Library/Caches, all plain


def updater(parts):
    return len(parts) == 3 and parts[:2] == ('Library', 'Caches') and parts[2].endswith(UPDATERS)


def squash(text):
    return re.sub('[^a-z0-9]', '', text.casefold())


def abbreviates(short, name):
    """Whether short could stand for the app name: same first letter and its letters in order, as vscode does."""
    letters = iter(name)
    return bool(short and name) and short[0] == name[0] and all(c in letters for c in short)


INTERPRETER = re.compile(r'(^|/)(python|node|ruby|bun)[\d.]*(\s|$)', re.I)   # a path may hold spaces


def running(world, tools=(), app=None):
    """Why a running tool or an open app keeps its cache, or None."""
    procs = world.processes()
    if procs is None:
        return 'processes cannot be told'
    wanted = {squash(t) for t in tools}
    for proc in procs:
        apps = [squash(a) for a in re.findall(r'/([^/]+)\.app/', proc.command)]
        given = proc.command.split()
        if INTERPRETER.search(proc.command):   # flags may stand before the tool, as in -I -m pip or -Impip
            given = [re.sub(r'^-[A-Za-z]*?m|\.__main__$', '', w) for w in given]
        else:
            given = given[:3]
        words = [re.sub(r'(\.(c?js|rb|py)|-cli|[\d.]+)+$', '', os.path.basename(w)) for w in given if '=' not in w]
        if wanted & {*map(squash, words), *apps} or 'gradle' in tools and 'GradleDaemon' in proc.command:
            return f'{tools[0]} runs'
        if app and (app in squash(proc.command) or any(a in app or abbreviates(app, a) for a in apps)):
            return 'its app is open'
    return None


def cache_check(world, item):
    parts = home_parts(world, item.path)
    if not parts or os.path.islink(item.path) or not os.path.isdir(item.path):
        return OTHER
    for cache in CACHES:
        if '/'.join(parts) == cache.folder:
            if cache.folder == 'Library/Caches/go-build' and os.path.lexists(os.path.join(item.path, 'fuzz')):
                return 'it holds the Go fuzz corpus, which cannot be downloaded again'
            return running(world, cache.tools)
    if updater(parts):
        stem = parts[2].removesuffix('.ShipIt').removesuffix('-updater')
        return running(world, app=squash(stem.rsplit('.', 1)[-1]))
    return OTHER


def cache_find(world):
    paths = [os.path.join(world.home, cache.folder) for cache in CACHES]
    for ending in UPDATERS:
        paths += sorted(glob.glob(os.path.join(glob.escape(world.home), 'Library', 'Caches', '*' + ending)))
    return *sift(world, 'caches', paths, cache_check, CACHE), []


def uv_cache(world):
    return os.path.join(world.home, '.cache', 'uv')


def tool(name, home):
    """The program, also where a timer's short PATH does not look."""
    more = [os.path.join(home, '.local', 'bin'), os.path.join(home, '.cargo', 'bin'), '/opt/homebrew/bin',
            '/usr/local/bin']
    return shutil.which(name, path=os.pathsep.join([os.environ.get('PATH', os.defpath), *more]))


def uv_check(world, item):
    """uv links from environments into its cache and from its cache elsewhere, so only uv may clear it."""
    if item.path != uv_cache(world) or os.path.islink(item.path) or not os.path.isdir(item.path):
        return OTHER
    if not tool('uv', world.home):
        return 'uv is not there to prune it'
    inside = os.path.realpath(item.path)
    for at, folders, files in os.walk(item.path, onerror=raise_):
        for name in folders + files:
            path = os.path.join(at, name)
            if os.path.islink(path) and not wipe.under(os.path.realpath(path), inside):
                return 'a link in it leads out of it'
    return running(world, ('uv', 'uvx'))


def raise_(error):
    raise error


def uv_prune(world, item):
    why = uv_check(world, item) or wipe.used(world, item.path)
    if why:
        return why
    before = wipe.sizeof(world, item.path)
    done = world.run([tool('uv', world.home), 'cache', 'prune', '--cache-dir', item.path],
                     capture_output=True, text=True, timeout=600)
    if done.returncode:
        return 'uv could not prune it'
    if item.extra is not None:   # for the report
        item.extra['removed'] = max(0, before - wipe.sizeof(world, item.path))
    return None


def uv_find(world):
    return *sift(world, 'uv', [uv_cache(world)], uv_check, 'download cache, uv removes the unused part'), []


# --- kind 4: temp files of ended chats

SID = re.compile(r'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}')
TEMP_LISTED = 'listed only: wipe deletes nothing in a chat temp folder'


def chat_folder(world, path):
    """The temp folder of one chat that holds path, or None: <temp>/<project>/<session id> or <temp>/s/<digits>."""
    if not isinstance(path, str) or os.path.normpath(path) != path or not wipe.below(path, world.temp):
        return None
    parts = os.path.relpath(path, world.temp).split(os.sep)
    if len(parts) < 2 or not (parts[1].isdigit() if parts[0] == 's' else SID.fullmatch(parts[1])):
        return None
    return os.path.join(world.temp, *parts[:2])


def temp_check(world, item):
    return TEMP_LISTED


def temp_find(world):
    """Each chat temp folder is told with its size, and why it counts as in use when it does. Nothing may delete in
    one."""
    kept = []
    for chat in sorted(glob.glob(os.path.join(glob.escape(world.temp), '*', '*'))):
        if chat_folder(world, chat) and os.path.isdir(chat) and not os.path.islink(chat):
            size = wipe.sizeof(world, chat)
            kept.append(wipe.Kept(chat, size, f'{wipe.gb(size)}, {wipe.used(world, chat, quiet=DAY) or TEMP_LISTED}'))
    return [], kept, []


# --- kind 3: spare repo copies

def copies(name):
    """A function of wipe_copies, loaded only when it is asked for."""
    return lambda world, *item: getattr(importlib.import_module('wipe_copies'), name)(world, *item)


def listed(size):
    return f'{wipe.gb(size)}, listed only: a repo that borrows from it may lie in a folder wipe does not search'


def copy_find(world):
    """Spare copies are told with their size. Nothing may delete one."""
    items, kept, _ = copies('find')(world)
    return [], kept + [wipe.Kept(i.path, i.size, listed(i.size)) for i in items], []


def copy_check(world, item):
    return listed(item.size)


# --- kind 5: Docker

DOCKER = 'unused Docker images over a day old and unused build cache, at most'
SOCKETS = ('~/.docker/run/docker.sock', '/var/run/docker.sock')   # local ones only, never a remote host
PRUNES = (('image', 'prune', '--all', '--force', '--filter', 'until=24h'), ('builder', 'prune', '--all', '--force'))


def sockets(world):
    """The real path of each local socket Docker can be reached on."""
    for told in SOCKETS:
        path = os.path.realpath(told.replace('~', world.home, 1))
        try:
            if stat.S_ISSOCK(os.stat(path).st_mode):
                yield path
        except FileNotFoundError:
            pass


def docker(world, socket, *args, timeout=60):
    """What Docker answers on the local socket, or None when it is not installed, not running or fails."""
    program = tool('docker', world.home)
    if not program:
        return None
    env = {k: v for k, v in os.environ.items() if not k.startswith(('DOCKER_', 'BUILDX_'))}
    env['BUILDX_BUILDER'] = 'default'   # `builder prune` can go to buildx, whose chosen builder may be remote
    try:
        done = world.run([program, '--host', 'unix://' + socket, *args], capture_output=True, text=True,
                         timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def reclaimable(world, socket):
    """Bytes of unused images and build cache, or None when Docker does not answer. Volumes are never counted."""
    told = docker(world, socket, 'system', 'df', '--format', '{{json .}}')
    if told is None:
        return None
    total = 0.0
    for row in map(json.loads, told.splitlines()):
        if row['Type'] in ('Images', 'Build Cache'):
            number, unit = re.match(r'([\d.e+]+)([kMGT]?)B', row['Reclaimable']).groups()
            total += float(number) * 1000 ** ' kMGT'.index(unit or ' ')
    return int(total)


def docker_check(world, item):
    if item.path not in sockets(world):
        return OTHER
    return None if reclaimable(world, item.path) is not None else 'Docker does not answer'


def docker_find(world):
    socket = next(sockets(world), None)
    size = socket and reclaimable(world, socket)
    return [wipe.Item('docker', socket, size, DOCKER)] if size else [], [], []


def docker_prune(world, item):
    """Docker removes what it counts as unused. Volumes and containers are never named."""
    before = reclaimable(world, item.path)
    for args in PRUNES:
        if docker(world, item.path, *args, timeout=600) is None:
            return 'Docker could not prune'
    if item.extra is not None and before is not None:   # for the report
        try:
            after = reclaimable(world, item.path)
        except (ValueError, KeyError, AttributeError):   # pruned, and the amount stays unknown
            after = None
        if after is not None:
            item.extra['removed'] = max(0, before - after)
    return None


# --- kinds 6 and 7: logs, Xcode leftovers, installers

LOG = 'a log or crash report'
LOG_ENDS = ('.log', '.ips', '.crash', '.diag', '.panic', '.hang', '.spin')
LEFTOVER = 'Xcode makes it again'
XCODE = ('Library/Developer/Xcode/DerivedData/*', 'Library/Developer/Xcode/* DeviceSupport/*')   # never Archives
INSTALLER = 'an installer that arrived over 30 days ago'
INSTALLERS = ('.dmg', '.pkg', '.mpkg', '.xip')
NO_ACCESS = 'not checked: no permission'


def fits(world, path, *patterns):
    """Whether path is no link and matches one of the patterns below home, name by name."""
    parts = home_parts(world, path)
    return bool(parts) and not os.path.islink(path) and any(
        len(parts) == len(names) and all(map(fnmatch.fnmatchcase, parts, names))
        for names in (p.split('/') for p in patterns))


def inside(folder, kept):
    """The entries of a folder. One that may not be read goes into kept."""
    try:
        return sorted(entries(folder), key=lambda e: e.name)
    except (FileNotFoundError, NotADirectoryError):
        return []
    except PermissionError:
        kept.append(wipe.Kept(folder, 0, NO_ACCESS))
        return []


def matching(world, kept, pattern):
    """The paths that fit the pattern, no link followed."""
    found = [world.home]
    for name in pattern.split('/'):
        found = [e.path for at in found if not os.path.islink(at) for e in inside(at, kept)
                 if fnmatch.fnmatchcase(e.name, name) and not e.is_symlink()]
    return found


def log_check(world, item):
    path = item.path
    if fits(world, path, *XCODE):
        return running(world, ('Xcode', 'xcodebuild'))
    if home_parts(world, path)[:2] != ('Library', 'Logs') or os.path.islink(path) or not os.path.isfile(path):
        return OTHER
    if wipe.dataless(os.lstat(path)):   # before anything reads it
        return CLOUD_ONLY
    if any(map(wipe.secret, home_parts(world, path)[2:])):
        return wipe.SECRET
    top, at = os.path.join(world.home, 'Library', 'Logs'), os.path.dirname(path)
    while wipe.below(at, top):
        if database(at) or holds_database(at, os.listdir(at)):
            return DATA
        at = os.path.dirname(at)
    # the logs folder itself is not kept whole for one stray database: only what is plainly a log goes then
    names = os.listdir(top)
    if cluster(names) or database(path) or not path.lower().endswith(LOG_ENDS) and holds_database(top, names):
        return DATA
    return None


def log_find(world):
    kept, paths = [], []
    todo = matching(world, kept, 'Library/Logs')
    while todo:
        folder = todo.pop()
        for e in inside(folder, kept):
            try:
                s = e.stat(follow_symlinks=False)
            except PermissionError:   # listed but not entered: nothing in it can be checked
                kept.append(wipe.Kept(folder, 0, NO_ACCESS))
                break
            except OSError:   # gone
                continue
            if not stat.S_ISDIR(s.st_mode):
                paths.append(e.path)
            elif not wipe.dataless(s):   # listing a cloud folder downloads it
                todo.append(e.path)
    told = {}
    items, busy = sift(world, 'logs', sorted(paths), log_check, LOG, told=told)
    built = [path for pattern in XCODE for path in matching(world, kept, pattern)]
    more = sift(world, 'logs', built, log_check, LEFTOVER)
    return items + more[0], kept + busy + more[1] + told_kept(world, told), []


def added(path):
    """When the thing arrived in its folder (macOS "date added"), or 0 when that cannot be told."""
    wanted = wipe.AttrList(bitmapcount=5, common=0x10000000)   # ATTR_CMN_ADDEDTIME
    told = ctypes.create_string_buffer(32)
    call = getattr(ctypes.CDLL(None), 'getattrlist', None)
    nofollow = ctypes.c_uint(1)
    if not call or call(os.fsencode(path), ctypes.byref(wanted), told, ctypes.c_size_t(len(told)), nofollow):
        return 0
    length, seconds, _ = struct.unpack_from('=Iqq', told.raw)
    return seconds if length >= 20 else 0


def encrypted(path):
    """Whether a disk image has the header or the trailer of an encrypted one."""
    with opened(path) as f:
        first = f.read(8)
        f.seek(max(0, f.seek(0, os.SEEK_END) - 8))
        return first == b'encrcdsa' or f.read(8) == b'cdsaencr'


def month_old(world, path):
    """None when the thing arrived 30 days ago or more, else why it stays."""
    when = added(path)
    if not when:
        return 'when it arrived cannot be told'
    return None if world.now - when >= 30 * DAY else 'it arrived lately'


def installer_check(world, item):
    path = item.path
    if not fits(world, path, 'Downloads/*') or not path.lower().endswith(INSTALLERS) or not os.path.isfile(path):
        return OTHER
    if wipe.dataless(os.lstat(path)):   # before anything reads it
        return CLOUD_ONLY
    why = month_old(world, path)
    if why or not path.lower().endswith('.dmg'):
        return why
    try:
        return 'it is an encrypted disk image' if encrypted(path) else None
    except OSError:
        return 'it cannot be read'


def installer_find(world):
    kept = []
    paths = matching(world, kept, 'Downloads/*')
    items, busy = sift(world, 'installers', paths, installer_check, INSTALLER)
    return items, kept + busy, []


# --- kind 9: the Trash

TRASHED = 'it went into the Trash over 30 days ago'


def trash_check(world, item):
    path = item.path
    if not fits(world, path, '.Trash/*') or os.path.basename(path) == '.DS_Store':
        return OTHER
    return month_old(world, path)


def trash_find(world):
    kept, paths = [], []
    for folder in matching(world, kept, '.Trash'):
        for e in inside(folder, kept):
            if e.is_symlink():   # remove() refuses a link, so it is told rather than offered
                kept.append(wipe.Kept(e.path, 0, 'it is a link'))
            else:
                paths.append(e.path)
    items, busy = sift(world, 'trash', paths, trash_check, TRASHED)
    return items, kept + busy, []


# --- kind 8: downloaded models and unknown folders, each asked about once

MANIFEST = '.ollama/models/manifests/*/*/*/*'
MODELS = (('.cache/huggingface/hub/models--*', 'Hugging Face'), ('.lmstudio/models/*/*', 'LM Studio'),
          ('.cache/lm-studio/models/*/*', 'LM Studio'), ('.cache/whisper/*.pt', 'Whisper'),
          ('.cache/torch/hub/checkpoints/*', 'Torch'), (MANIFEST, 'Ollama'))
DIGEST = re.compile('sha256:[0-9a-f]{64}')
UNREAD = 'an Ollama manifest cannot be read, so all Ollama models stay'


def ollama_refs(world):
    """{manifest: the blobs it names} for every Ollama manifest, or None when one of them cannot be read."""
    models = os.path.join(world.home, '.ollama', 'models')
    top = os.path.join(models, 'manifests')
    refs, stack = {}, [top] if os.path.lexists(top) else []
    try:
        while stack:
            at = stack.pop()
            s = os.lstat(at)
            if wipe.dataless(s):
                return None
            if stat.S_ISDIR(s.st_mode):
                stack += [e.path for e in entries(at) if e.name != '.DS_Store']
                continue
            if not stat.S_ISREG(s.st_mode):
                return None
            told = json.loads(text_of(at))
            digests = [told['config']['digest'], *(layer['digest'] for layer in told['layers'])]
            if not all(isinstance(d, str) and DIGEST.fullmatch(d) for d in digests):
                return None
            refs[at] = {os.path.join(models, 'blobs', d.replace(':', '-')) for d in digests}
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None
    return refs


def unshared(refs, manifest):
    """The blobs that are there and that no other manifest names."""
    others = set().union(*(blobs for other, blobs in refs.items() if other != manifest))
    return sorted(b for b in refs[manifest] - others if os.path.lexists(b))


def model_label(world, path):
    if os.path.basename(path) == '.DS_Store':
        return None
    return next((label for pattern, label in MODELS if fits(world, path, pattern)), None)


def model_name(label, parts):
    if label == 'Hugging Face':
        return parts[-1].removeprefix('models--').replace('--', '/', 1)
    if label == 'LM Studio':
        return '/'.join(parts[-2:])
    return ':'.join(parts[-2:]) if label == 'Ollama' else parts[-1]


def models_check(world, item):
    label = model_label(world, item.path)
    if not label:
        return OTHER
    if not os.path.lexists(item.path):
        return GONE
    if label != 'Ollama':
        return None
    refs = ollama_refs(world)
    if refs is None:
        return UNREAD
    if item.path not in refs:
        return OTHER
    return 'one of its blobs is a link' if any(map(os.path.islink, refs[item.path])) else None


def first_use(world, paths):
    return next(filter(None, (wipe.used(world, p) for p in paths)), None)


def blob_check(world, blob):
    """Why a blob stays once its manifest is gone, or None."""
    refs = ollama_refs(world)
    if refs is None:
        return UNREAD
    if any(blob in blobs for blobs in refs.values()):
        return 'another model names it'
    return wipe.used(world, blob)


def models_delete(world, item):
    """An Ollama model is its manifest and the blobs only it names: all are looked at before the first one goes."""
    def still():
        return models_check(world, item) or wipe.used(world, item.path)
    if model_label(world, item.path) != 'Ollama':
        return wipe.remove(world, world.home, item.path, still)
    refs = ollama_refs(world)
    if refs is None or item.path not in refs:
        return UNREAD
    blobs = unshared(refs, item.path)
    why = first_use(world, [item.path, *blobs]) or wipe.remove(world, world.home, item.path, still)
    if why:
        return why
    left = [wipe.remove(world, world.home, blob, lambda: blob_check(world, blob)) for blob in blobs]
    return next((f'the model is gone but a blob stays: {why}' for why in left if why), None)


def models_find(world):
    kept, asks = [], []
    paths = sorted(p for pattern, _ in MODELS for p in matching(world, kept, pattern))
    refs, unread = ollama_refs(world), False
    for path in paths:
        why = models_check(world, wipe.Item('models', path, 0, ''))
        if why == UNREAD:
            unread = True
        if why:
            continue
        label = model_label(world, path)
        files = [path, *unshared(refs, path)] if label == 'Ollama' else [path]
        size, busy = sum(wipe.sizeof(world, f) for f in files), first_use(world, files)
        if busy:
            kept.append(wipe.Kept(path, size, busy))
            continue
        parts = home_parts(world, path)
        asks.append(wipe.Ask('model:' + '/'.join(parts), path, size,
                             f'{label} model {model_name(label, parts)}', 'frees its space',
                             'downloading it again takes time, and one made on this Mac is lost'))
    if unread:
        kept.append(wipe.Kept(os.path.join(world.home, '.ollama', 'models'), 0, UNREAD))
    return [], kept, asks


BIG = 500_000_000   # a smaller unknown folder is not worth a question
UNKNOWN = ('.*/*', 'Library/Caches/*')
# hidden home folders that hold models, programs' own data or what is already thrown away
NOT_ASKED = ('.ollama', '.lmstudio', '.local', '.trash', wipe.TRASH)
KNOWN = tuple(tuple(p.casefold().split('/')) for p in (
    *(cache.folder for cache in CACHES),
    'Library/Caches/Yarn',   # never deleted, so never asked about (see CACHES)
    *('.cache/' + name for name in ('uv', 'huggingface', 'lm-studio', 'whisper', 'torch'))))
PERSONAL = re.compile(r'chat|conversation|history|session|setting|credential|transcript|^config(\..*)?$|'
                      r'^auth\.json$|^\.env|^\.wipe-keep$')
OWN = 'its names say it holds a repo, chats, settings or credentials'
DATA = 'it holds a database, a VM disk or Docker volumes'
# hidden or cache folders of database servers and of tools that keep VM disks or container volumes, without the dot
DATA_TOOLS = frozenset(
    'postgres postgresql pgdata mysql mariadb mongodb redis cassandra couchdb elasticsearch opensearch influxdb neo4j '
    'clickhouse dynamodb surrealdb lima colima docker orbstack rd rancher finch podman containers multipass vagrant '
    'vagrant.d minikube k3d kind crc tart utm qemu vfkit virtualbox vmware parallels android boot2docker'.split())
DATA_NAME = re.compile(
    r'\.(sqlite3?|db3?|sql|mdb|accdb|realm|rdb|aof|ibd|frm|myd|myi|wt|ldb|lmdb|mdbx|duckdb|fdb|dbf|kdbx|qcow2?|vmdk|'
    r'vdi|vhdx?|raw|img|hdd|hds|sparseimage|sparsebundle|utm|vmwarevm|pvm|vbox|wal|lance)(-wal|-shm|-journal)?$|'
    r'^(pg_version|ibdata\d*|wiredtiger.*|manifest-\d+|diffdisk|basedisk|datadisk|disk|volumes|'
    r'_versions|_latest\.manifest|appendonly\.aof\.manifest)$')
CLUSTER = re.compile(r'pg_version|manifest-\d+')
# the first bytes of SQLite, qcow, VMDK, VHD, VDI and Redis files and of a Postgres dump
DATA_HEAD = (b'SQLite format 3\x00', b'QFI\xfb', b'KDMV', b'COWD', b'vhdxfile', b'conectix', b'<<< ', b'REDIS0', b'PGDMP')


def personal(name):
    return name.casefold() in wipe.MARKS or bool(PERSONAL.search(name.casefold()))


def data_head(path):
    """Whether the file starts as a database or a disk does, whatever it is called."""
    with opened(path) as f:
        told = f.read(1082)
    return (told.startswith(DATA_HEAD) or told[8:12] == b'DUCK'
            or told[510:512] == b'\x55\xaa'        # a raw disk with a partition table
            or told[1080:1082] == b'\x53\xef')     # a raw ext disk without one


def cluster(names):
    """Whether a folder with these names is a database kept as many files, as Postgres and LevelDB do."""
    return any(CLUSTER.fullmatch(n.casefold()) for n in names)


def database(path):
    """Whether the thing is a database or a part of one by its name or first bytes, or cannot be told. A cloud
    placeholder is not read."""
    name = os.path.basename(path).casefold()
    for end in ('-wal', '-shm', '-journal'):
        if name.endswith(end) and os.path.lexists(path[:-len(end)]):
            return True
    if DATA_NAME.search(name):
        return True
    try:
        s = os.lstat(path)
        if not stat.S_ISREG(s.st_mode) or wipe.dataless(s):   # opening a fifo would wait for a writer
            return False
        return headed(path, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    except OSError:
        return True


@functools.lru_cache(maxsize=100_000)
def headed(path, *_as_it_was):
    """data_head, read once for a file that did not change: every item of a folder asks about all beside it."""
    return data_head(path)


def holds_database(folder, names):
    """Whether anything directly in the folder is a database or a part of one, so that the folder stays whole."""
    return cluster(names) or any(database(os.path.join(folder, n)) for n in names)


def holds_own(folder):
    """Why what lies in the folder means it is not to be asked about, or None. Personal names count three levels deep,
    databases, disks and placeholders at any depth."""
    todo = [(folder, 1)]
    while todo:
        at, depth = todo.pop()
        found = entries(at)
        if depth <= 3 and (wipe.BARE <= {e.name.casefold() for e in found} or any(personal(e.name) for e in found)):
            return OWN
        for e in found:
            if e.name.casefold() == '.git':   # a repo, such as a spare copy, however deep
                return OWN
            s = e.stat(follow_symlinks=False)
            if wipe.dataless(s):
                return CLOUD_ONLY
            if DATA_NAME.search(e.name.casefold()):
                return DATA
            if stat.S_ISDIR(s.st_mode):
                todo.append((e.path, depth + 1))
            elif stat.S_ISREG(s.st_mode) and data_head(e.path):
                return DATA
    return None


def unknown_check(world, item):
    path = item.path
    if not fits(world, path, *UNKNOWN) or not os.path.isdir(path):
        return OTHER
    parts = home_parts(world, path)
    low = tuple(p.casefold() for p in parts)
    if low[0] in NOT_ASKED or low[-1].startswith('com.apple') or parts[-1].endswith(UPDATERS):
        return OTHER
    if any(low[:len(known)] == known[:len(low)] for known in KNOWN):
        return 'another kind looks after it'
    why = wipe.never(world, path)
    if why:
        return why
    if any(map(personal, parts)):
        return OWN
    if any(p.lstrip('.') in DATA_TOOLS for p in low):
        return DATA
    if wipe.dataless(os.lstat(path)):   # listing a cloud folder downloads it
        return CLOUD_ONLY
    try:
        return holds_own(path)
    except PermissionError:
        return NO_ACCESS
    except OSError:
        return 'it cannot be read'


def unknown_find(world):
    kept, asks = [], []
    tops = [e for e in inside(world.home, kept) if e.name.startswith('.') and e.name.casefold() not in NOT_ASKED
            and e.is_dir(follow_symlinks=False)]
    paths = [e.path for top in tops for e in inside(top.path, kept)] + matching(world, kept, 'Library/Caches/*')
    for path in sorted(set(paths)):
        why = unknown_check(world, wipe.Item('unknown', path, 0, ''))
        if why == NO_ACCESS:
            kept.append(wipe.Kept(path, 0, why))
        if why:
            continue
        size = wipe.sizeof(world, path)
        if size < BIG:
            continue
        busy = wipe.used(world, path)
        if busy:
            kept.append(wipe.Kept(path, size, busy))
        else:
            asks.append(wipe.Ask('unknown:' + '/'.join(home_parts(world, path)), path, size, '', 'frees its space',
                                 'what it holds is not known and may be lost'))
    return [], kept, asks


KINDS = [
    wipe.Kind('models', 8, 'downloaded models', 'ask', 'download the model again', models_find, models_check,
              act=models_delete),
    wipe.Kind('unknown', 8, 'large unknown folders', 'ask', 'it may not come back', unknown_find, unknown_check),
    wipe.Kind('trash', 9, 'old things in the Trash', 'typed', 'nothing brings it back', trash_find, trash_check),
    wipe.Kind('logs', 6, 'logs, crash reports and Xcode leftovers', 'auto', 'not needed, Xcode builds its own again',
              log_find, log_check),
    wipe.Kind('installers', 7, 'installers in Downloads', 'typed', 'download the installer again',
              installer_find, installer_check),
    wipe.Kind('caches', 1, 'download caches', 'auto', 'the tool downloads it again', cache_find, cache_check),
    wipe.Kind('uv', 1, 'uv cache', 'auto', 'uv downloads it again', uv_find, uv_check, act=uv_prune),
    wipe.Kind('copy', 3, 'spare repo copies', 'auto', 'nothing deletes it', copy_find, copy_check),
    wipe.Kind('docker', 5, 'unused Docker images and build cache', 'auto', 'pull or build the image again',
              docker_find, docker_check, act=docker_prune),
    wipe.Kind('temp', 4, 'temp files of ended chats', 'auto', 'nothing deletes it', temp_find, temp_check),
    wipe.Kind('builds', 2, 'project build folders', 'pick', 'install or build the project again',
              build_find, build_check),
]
