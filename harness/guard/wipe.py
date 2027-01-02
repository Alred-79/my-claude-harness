"""The engine of /wipe (docs/specs/wipe.md): what is never touched, what is in use, the one delete, the background
sweep and the typed run. The kinds of things are in wipe_kinds.py. Apart from cleanup.py, which deletes installs in
chat temp folders, nothing outside this file deletes a user's file.
"""
import sys

if __name__ == '__main__':
    sys.dont_write_bytecode = True

import bisect, collections, contextlib, ctypes, fcntl, functools, hashlib, heapq, importlib, itertools, json, os
import plistlib, re, secrets, stat, struct, subprocess, time, unicodedata

import burst, guard, route, usage

TRASH = '.harness-trash'   # in home and in the temp root, so that a move never crosses a volume
SEEN = 10_000_000          # entries the survey reads before it says it was cut
DATALESS = 0x40000000      # stat st_flags of a file that is only in the cloud
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
TESTS = ('CLAUDE_GUARD_STATE', 'CLAUDE_GUARD_QUEUE', 'CLAUDE_GUARD_PS', 'CLAUDE_AWAKE_PS')
MARKS = {'.git', '.hg', '.jj', '.svn', '.bzr', '.sl', '_darcs', '.pijul', '.fslckout', '_fossil_', 'cvs'}
BARE = {'head', 'objects', 'refs'}
BUILDS = ('node_modules', '.venv', 'venv', '.next', 'target')
MANIFESTS = ('package.json', 'pyproject.toml', 'Cargo.toml', 'requirements.txt', 'setup.py')
NEVER = tuple(tuple(p.split('/')) for p in (   # below home, in lower case
    'library/cloudstorage', 'library/mobile documents', 'library/application support', 'library/containers',
    'library/group containers', 'library/suggestions', 'library/keychains', 'library/mail', 'library/messages',
    'library/safari', 'library/cookies', 'library/preferences', 'library/launchagents', '.ssh', '.aws', '.gnupg',
    '.config', '.claude', '.kube', '.azure', '.docker', 'pictures', 'movies', 'music'))
KEY_FOLDERS = ('.ssh', '.aws', '.gnupg', '.kube', '.azure')   # nothing that holds one of these is deleted
NEVER_NAMES = ('backups', '.claude', *KEY_FOLDERS)
CLOUD = ('onedrive', 'dropbox', 'google drive')
# names that hold credentials wherever they lie, also in a chat temp folder
SECRETS = frozenset(n for parts in NEVER for n in parts if n.startswith('.')) | set(NEVER_NAMES)
SECRET = 'never deleted: it holds credentials or keys'
# generous on purpose: a file kept for nothing costs little, a lost key cannot be made again
SECRET_FILE = re.compile('|'.join((
    r'\.env.*|env\.(local|prod|production|dev|development|staging|test)|.*\.env',
    r'id_(rsa|dsa|ecdsa|ed25519|xmss)(?!.*\.pub$).*|.*[_-](rsa|dsa|ecdsa|ed25519)(_sk)?|identity',
    r'.*\.(pem|key|p12|pfx|ppk|keystore|jks|p8|pk8|der|gpg|pgp|asc|age|agekey|kdbx?|keytab|keychain(-db)?|ovpn|jwk|'
    r'mobileprovision|tfvars(\.json)?|tfstate|secrets?|token|creds?|credentials|kubeconfig)',
    r'\.netrc|_netrc|\.npmrc|\.pypirc|\.git-credentials|\.pgpass|pgpass\.conf|\.my\.cnf|\.mylogin\.cnf|\.s3cfg|\.boto|'
    r'\.htpasswd|\.dockercfg|\.dockerconfigjson|\.terraformrc|\.yarnrc(\.yml)?|\.databrickscfg|rclone\.conf|'
    r'\.vault[_-]pass(word)?(\.txt)?|vault[_-]pass(word)?(\.txt)?|kubeconfig([._-].*)?|.*[_-]kubeconfig(\.ya?ml)?|'
    r'hosts\.yml|auth\.json|(key|keys|sa)\.json|.*sa[_-]key\.json|master\.key|wallet\.dat|cookies(\.txt|\.json)?|'
    r'.*(rootkey|accesskeys)\.csv|local\.settings\.json|google-services\.json|googleservice-info\.plist',
    # a telling word, alone or in a data file: token.json is one, token.py and tokenizer.json are not
    r'(.*[._ -])?(secrets?|credentials?|creds|tokens?|api[_-]?keys?|access[_-]?keys?|secret[_-]?keys?|private[_-]?keys?|'
    r'passwords?|passwd|service[_-]?account([_-]?key)?|adminsdk|recovery[_-]?codes|backup[_-]?codes|keyfile)'
    r'(([_ -][^.]*)?|([._ -].*)?\.(json|ya?ml|toml|ini|cfg|conf|txt|csv|xml|env|properties|plist|dat|enc|pickle|pkl))',
)), re.DOTALL)
BACKUP = re.compile(r'([._ -](bak|backup|old|orig|original|save|saved|copy|tmp|swp|\d+)|~|\s)+$')


def secret(name):
    name = name.casefold()
    if name in SECRETS:
        return True
    if name.startswith('-'):   # a project's folder in the temp root is its path with dashes, so its words say nothing
        return False
    return any(SECRET_FILE.fullmatch(x) for x in (name, BACKUP.sub('', name)))

# pid is the process's own id; processes() returns None when they cannot be told
Proc = collections.namedtuple('Proc', 'pid command cwd files')
Item = collections.namedtuple('Item', 'kind path size why root extra', defaults=('', None))
Kept = collections.namedtuple('Kept', 'path size why kind', defaults=('',))
Ask = collections.namedtuple('Ask', 'key path size what pro con')
Kind = collections.namedtuple('Kind', 'id number name runs back find check act', defaults=(None,))
class Survey(collections.namedtuple('Survey', 'projects builds links repos complete mcp denied unread')):
    """What one walk found. Its links are indexed once by where they lead: asked per thing, a loop over every link
    costs items times links. The next walk is a new Survey with its own index."""
    @functools.cached_property
    def by_target(self):
        """Numbers of the links, as under() compares their targets: by target, by target without an ending slash, and
        by every folder above the target."""
        at, stem, above = (collections.defaultdict(list) for _ in range(3))
        for n, (_, target) in enumerate(self.links):
            target = target.casefold()
            at[target].append(n)
            stem[target.rstrip(os.sep)].append(n)
            for end in (i for i, c in enumerate(target) if c == os.sep):
                above[target[:end]].append(n)
        return at, stem, above

    def leading_to(self, path):
        """The numbers of the links whose target the path is at or under."""
        at, stem, _ = self.by_target
        path = path.casefold()
        yield from at.get(path, ())
        for end in (i for i, c in enumerate(path) if c == os.sep):
            yield from stem.get(path[:end], ())

    def also_linked(self, wanted):
        """wanted and every other way to spell it through the links, each link taken once and in their order."""
        todo = list({n for x in wanted for n in self.leading_to(x)})
        heapq.heapify(todo)
        queued = set(todo)
        while todo:
            n = heapq.heappop(todo)
            link, target = self.links[n]
            for new in {link + x[len(target):] for x in wanted if under(x, target)} - wanted:
                wanted.add(new)
                for later in self.leading_to(new):
                    if later > n and later not in queued:
                        queued.add(later)
                        heapq.heappush(todo, later)
        return wanted

    def reaching(self, real, project):
        """The links that lead to real or below it, or to the project itself."""
        at, _, above = self.by_target
        real = real.casefold()
        for n in (*at.get(real, ()), *above.get(real.rstrip(os.sep), ()),
                  *(at.get(project.casefold(), ()) if project else ())):
            yield self.links[n][0]
# in the trash, not yet judged. again: the kind's own check, when it asks the processes
Moved = collections.namedtuple('Moved', 'root path held before dev ino sides again', defaults=(None,))
BATCH = 100                # things moved aside before any is judged; a killed run leaves at most these
FRESH = 1.0                # seconds one reading of the processes serves plain files; see shares()


class Stays(Exception):
    """Why a thing is kept."""


# flags that stop a delete, also for the owner (0x80000 is SF_RESTRICTED)
FIXED = (stat.UF_IMMUTABLE | stat.UF_APPEND | stat.SF_IMMUTABLE | stat.SF_APPEND | stat.SF_NOUNLINK | 0x80000)


class AttrList(ctypes.Structure):
    _fields_ = [('bitmapcount', ctypes.c_ushort), ('reserved', ctypes.c_uint16),
                *((name, ctypes.c_uint32) for name in ('common', 'volume', 'folder', 'file', 'fork'))]


def acl_denies_delete(parent, name):
    """Whether the ACL of a thing in an open folder forbids deleting it or what is in it. Stays when it cannot be told."""
    call = getattr(ctypes.CDLL(None), 'getattrlistat', None)
    if not call:   # not a Mac
        return False
    wanted = AttrList(bitmapcount=5, common=0x00400000)   # ATTR_CMN_EXTENDED_SECURITY
    told = ctypes.create_string_buffer(8192)
    if call(parent, os.fsencode(name), ctypes.byref(wanted), told, ctypes.c_size_t(len(told)), ctypes.c_ulong(1)):
        raise Stays('cannot be checked: its permissions cannot be read')
    raw = told.raw
    offset, length = struct.unpack_from('=iI', raw, 4)
    if length < 44:
        return False
    at = 4 + offset   # a kauth_filesec: magic, owner, group, then the count, flags and entries of the ACL
    count = struct.unpack_from('=I', raw, at + 36)[0]
    for entry in range(0 if count == 0xFFFFFFFF else count):
        flags, rights = struct.unpack_from('=II', raw, at + 44 + 24 * entry + 16)
        if flags & 0xf == 2 and rights & (1 << 4 | 1 << 6):   # deny: delete, delete_child
            return True
    return False


def sides(path):
    """The side files of a database that are there. Beside anything else such a name is a thing of its own."""
    found = [path + end for end in ('-wal', '-shm') if os.path.isfile(path + end)]
    if not found or not os.path.isfile(path):
        return []
    if not path.casefold().endswith(('.db', '.db3', '.sqlite', '.sqlite3')):
        with opened(path) as f:
            if f.read(16) != b'SQLite format 3\x00':
                return []
    return found


def mac():
    return sys.platform == 'darwin'


def below(path, folder):
    """Whether path is strictly inside folder, ignoring case."""
    return path.casefold().startswith(folder.casefold().rstrip(os.sep) + os.sep)


def under(path, folder):
    return path.casefold() == folder.casefold() or below(path, folder)


def dataless(s):
    return bool(getattr(s, 'st_flags', 0) & DATALESS)


CLOUD_ONLY = 'it is only in the cloud'


def opened(path, mode='rb', **how):
    """Every read of a file goes through here: a cloud placeholder is never read (R18)."""
    if dataless(os.stat(path)):
        raise OSError(CLOUD_ONLY)
    return open(path, mode, **how)


def in_task(path):
    """Whether path is a task folder, docs/work/<task>."""
    return os.path.dirname(path).casefold().endswith(os.sep + os.path.join('docs', 'work'))


def holds_undo(names):
    return any('undo' in name or 'backup' in name for name in names)


def listed(folder):
    """The lower case names in a folder, none for one that is not there."""
    try:
        return {name.casefold() for name in os.listdir(folder)}
    except (FileNotFoundError, NotADirectoryError):
        return set()
    except OSError:
        raise Stays('not checked: a folder above it cannot be read') from None


def never(world, path):
    """Why a path may not be deleted whatever it holds, or None."""
    if not isinstance(path, str) or not os.path.isabs(path) or os.path.normpath(path) != path:
        return 'not a plain full path'
    try:
        for at in dict.fromkeys((path, os.path.realpath(path))):
            for folder, what in ((world.state, 'guard state'), (world.config, 'the config folder')):
                if under(at, folder) or below(folder, at):
                    return f'never deleted: {what}'
            root = next((r for r in (world.temp, world.home) if below(at, r)), None)
            if root is None:
                return 'outside the places wipe may clear'
            parts = tuple(at[len(root):].strip(os.sep).casefold().split(os.sep))
            if root == world.temp and any(map(secret, parts)):
                return SECRET
            if root == world.home:
                if len(parts) == 1 or len(parts) == 2 and parts[0] == 'library':
                    return 'never deleted: a top folder'
                if parts[0] == TRASH or any(parts[:len(n)] == n for n in NEVER) or set(parts) & set(NEVER_NAMES):
                    return 'never deleted: credentials, app data, chats, backups or own files'
                if parts[0].startswith(CLOUD):
                    return 'never deleted: a cloud synced folder'
                icloud = os.path.join(world.home, 'Library', 'Mobile Documents', 'com~apple~CloudDocs', parts[0])
                if parts[0] in ('documents', 'desktop') and os.path.isdir(icloud):
                    return 'never deleted: this folder is synced to the iCloud cloud'
            above = os.path.dirname(at)
            while under(above, root):
                if '.wipe-keep' in listed(above):
                    return 'a .wipe-keep file is above it'
                above = os.path.dirname(above)
            task = at
            while below(task, root):
                if in_task(task) and holds_undo(listed(task)):
                    return 'its task folder holds an undo script or backup'
                task = os.path.dirname(task)
    except Stays as why:
        return str(why)
    return None


def look(parent, name, path, repos=False, keys=False):
    """(what every entry is, the newest change) of one thing, without following a link. Stays for what may not go.
    repos: a repo or any credential inside keeps it. keys: a credential folder inside keeps it."""
    dev, uid = os.fstat(parent).st_dev, os.getuid()
    seen, newest = {}, [0.0]

    def one(parent, name, rel):
        s = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if s.st_uid != uid:
            raise Stays('another user owns part of it')
        if s.st_dev != dev:
            raise Stays('part of it is on another volume')
        if dataless(s):
            raise Stays('it holds a cloud placeholder')
        # before anything is removed, so that one locked entry never leaves a half deleted folder
        if getattr(s, 'st_flags', 0) & FIXED or acl_denies_delete(parent, name):
            raise Stays('it holds a locked file or folder')
        newest[0] = max(newest[0], s.st_mtime)
        if not stat.S_ISDIR(s.st_mode):
            seen[rel] = (s.st_ino, s.st_size, s.st_mtime_ns)
            return
        seen[rel] = (s.st_ino,)
        fd = os.open(name, DIR, dir_fd=parent)
        try:
            names = os.listdir(fd)
            lower = {n.casefold() for n in names}
            if '.wipe-keep' in lower:
                raise Stays('a .wipe-keep file is inside')
            if in_task(os.path.join(path, rel).rstrip(os.sep)) and holds_undo(lower):
                raise Stays('a task folder inside holds an undo script or backup')
            if repos and (lower & MARKS or BARE <= lower):
                raise Stays('a repo is inside')
            if repos and any(map(secret, names)) or keys and lower.intersection(KEY_FOLDERS):
                raise Stays(SECRET)
            for child in names:
                one(fd, child, os.path.join(rel, child))
        finally:
            os.close(fd)
    try:
        one(parent, name, '')
    except PermissionError:
        raise Stays('not checked: no permission') from None
    except (OSError, RecursionError) as error:
        raise Stays(f'cannot be checked ({type(error).__name__})') from None
    return seen, newest[0]


def reach(root, path):
    """An open folder that holds path, opened from root one name at a time so that no link is followed."""
    at = os.open(root, DIR)
    try:
        dev = os.fstat(at).st_dev
        for name in os.path.relpath(path, root).split(os.sep)[:-1]:
            deeper = os.open(name, DIR, dir_fd=at)
            os.close(at)
            at = deeper
            s = os.fstat(at)
            if s.st_uid != os.getuid() or s.st_dev != dev:
                raise Stays('a folder on the way has another owner or volume')
        if os.fstat(at).st_uid != os.getuid():
            raise Stays('a folder on the way has another owner')
    except BaseException:
        os.close(at)
        raise
    return at


def trash(root, make=True):
    """The open trash of a root: our own folder, closed to others, on the same volume."""
    at = os.open(root, DIR)
    try:
        if make:
            with contextlib.suppress(FileExistsError):
                os.mkdir(TRASH, 0o700, dir_fd=at)
                os.chmod(TRASH, 0o700, dir_fd=at)
        bin_ = os.open(TRASH, DIR, dir_fd=at)
        s = os.fstat(bin_)
        if s.st_uid != os.getuid() or stat.S_IMODE(s.st_mode) != 0o700 or s.st_dev != os.fstat(at).st_dev:
            os.close(bin_)
            raise Stays('the trash folder is not a private folder of ours')
        return bin_
    finally:
        os.close(at)


def clear(parent, name, dev):
    """Delete one thing of the trash through open folders. A link is removed, never followed."""
    s = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not stat.S_ISDIR(s.st_mode):
        os.unlink(name, dir_fd=parent)
        return
    if s.st_dev != dev:
        raise Stays('another volume is mounted inside')
    fd = os.open(name, DIR, dir_fd=parent)
    try:
        os.fchmod(fd, stat.S_IMODE(s.st_mode) | 0o700)
        with os.scandir(fd) as entries:
            found = [(e.name, e.is_dir(follow_symlinks=False)) for e in entries]
        for child, folder in found:
            if folder:
                clear(fd, child, dev)
            else:
                os.unlink(child, dir_fd=fd)
    finally:
        os.close(fd)
    os.rmdir(name, dir_fd=parent)


def rename_new(name, to, from_fd, to_fd):
    """A rename that fails instead of replacing what is there (renameatx_np with RENAME_EXCL)."""
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.renameatx_np(from_fd, os.fsencode(name), to_fd, os.fsencode(to), 4):
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))


@contextlib.contextmanager
def same_age(folder):
    """Our own move in or out does not make the open folder look lately changed."""
    s = os.fstat(folder)
    yield
    with contextlib.suppress(OSError):
        os.utime(folder, ns=(s.st_atime_ns, s.st_mtime_ns))


def forget(world, held):
    with contextlib.suppress(OSError):
        os.remove(state(world, held))


def put_back(world, root, held):
    """Move a thing a stopped run had not judged back to its place. None when done or there is nothing to do."""
    said = re.fullmatch(r'held-(\d+)-(\d+)-\d+', held)
    told = load(world, held, [])
    if not told and root == world.temp:   # cleanup.py gives what it is checking there such a name too
        return None
    path = told[1] if len(told) == 2 and told[0] == root and isinstance(told[1], str) else None
    where = f'a stopped run left it in {TRASH}/{held}'
    if path is None or not below(path, root):
        return Kept(os.path.join(root, TRASH, held), 0, f'{where}, where it was is not known')
    try:
        bin_ = trash(root, make=False)
        try:
            s = os.stat(held, dir_fd=bin_, follow_symlinks=False)
            if (s.st_dev, s.st_ino) != (int(said[1]), int(said[2])):
                return Kept(path, 0, f'{where}, and it is not what was moved')
            parent = reach(root, path)
            try:
                with same_age(parent):
                    rename_new(held, os.path.basename(path), bin_, parent)
            finally:
                os.close(parent)
        finally:
            os.close(bin_)
    except (OSError, Stays) as error:
        return Kept(path, 0, f'{where}, it cannot be put back ({type(error).__name__})')
    forget(world, held)
    log(world, path, 'put back after a stopped run')
    return None


def finish(world):
    """Delete what an earlier run had moved to the trash and judged, and put back what it had not judged. Only an
    entry whose name says which file it is. What stays in the trash is returned. The caller holds the lock."""
    left = []
    if not mac():
        return left
    for root in (world.home, world.temp):
        with contextlib.suppress(OSError, Stays):
            bin_ = trash(root, make=False)
            try:
                for name in os.listdir(bin_):
                    said = re.fullmatch(r'(\d+)-(\d+)-\d+', name)
                    if re.fullmatch(r'held-\d+-\d+-\d+', name):
                        why = put_back(world, root, name)
                        left += [why] if why else []
                    if not said:
                        continue
                    with contextlib.suppress(OSError, Stays):
                        s = os.stat(name, dir_fd=bin_, follow_symlinks=False)
                        if (s.st_dev, s.st_ino) == (int(said[1]), int(said[2])):
                            clear(bin_, name, s.st_dev)
            finally:
                os.close(bin_)
    return left


def state(world, *name):
    return os.path.join(world.state, 'wipe', *name)


def log(world, path, why):
    """Whether the line was written."""
    try:
        os.makedirs(state(world), exist_ok=True)
        file = state(world, 'log')
        if os.path.exists(file) and dataless(os.stat(file)):   # an append would fetch it
            return False
        with open(file, 'a') as f:
            f.write(json.dumps({'at': world.now, 'path': path, 'why': why}) + '\n')
        return True
    except OSError:
        return False


def seen(world, root, path, parent, name):
    return look(parent, name, path, repos=root == world.temp, keys=True)[0]


def move(world, root, parent, path, still):
    """Look at it and move it aside. The reason path stays, or Moved: settle() deletes it or puts it back."""
    name = os.path.basename(path)
    s = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if stat.S_ISLNK(s.st_mode):
        return 'it is a link'
    see = functools.partial(seen, world, root, path)
    before = see(parent, name)
    with_it = sides(path)
    for side in with_it:   # they go with it, so all of them must be able to
        if os.path.islink(side):   # remove() refuses a link, which after the database is gone is too late
            return 'a side file of it is a link'
        look(parent, os.path.basename(side), side)
    why = still()
    if why is None and see(parent, name) != before:
        why = 'it changed since it was looked at'
    if why:
        log(world, path, f'not deleted: {why}')
        return why
    if not log(world, path, 'deleting'):
        return 'the log cannot be written'
    bin_ = trash(root)
    try:
        held = f'held-{s.st_dev}-{s.st_ino}-{os.getpid()}'
        save(world, held, [root, path])   # where it was, for finish() after a stopped run
        with same_age(parent):
            os.rename(name, held, src_dir_fd=parent, dst_dir_fd=bin_)
    finally:
        os.close(bin_)
    return Moved(root, path, held, before, s.st_dev, s.st_ino, with_it)


def processes_now(world):
    try:
        return world.processes()
    except Exception:   # unknown keeps
        return None


def settle(world, moved, procs):
    """The reason a moved thing stays, or None when it is gone. procs was read after the move; a thing put back for
    its check was at its place since, so it is judged by a new reading."""
    root, path, held, before, dev, ino, _, again = moved
    name = os.path.basename(path)
    parent = reach(root, path)
    try:
        bin_ = trash(root, make=False)
        try:
            why, back = None, False
            if again and procs is not None:   # the kind's check needs it at its place
                try:
                    with same_age(parent):
                        rename_new(held, name, bin_, parent)
                    back = True
                    why = again()
                    if not why:
                        with same_age(parent):
                            os.rename(name, held, src_dir_fd=parent, dst_dir_fd=bin_)
                        back = False
                        with one_look(world):
                            procs = processes_now(world)
                except FileExistsError:
                    why = 'its check cannot be asked again'
            if not why:
                try:
                    same = seen(world, root, path, bin_, held) == before
                    why = (('processes cannot be told' if procs is None else
                            in_use(world, path, os.path.join(root, TRASH, held), procs)) if same
                           else 'it changed while it was moved')
                except Exception as error:   # unknown keeps
                    why = str(error) if isinstance(error, Stays) else unchecked(error)
            if why:
                try:
                    if not back:
                        with same_age(parent):
                            rename_new(held, name, bin_, parent)
                    why = f'{why}, put back'
                    forget(world, held)
                except FileExistsError:
                    why = f'{why}, something new is at its place so it is left in {TRASH}/{held}'
                log(world, path, f'not deleted: {why}')
                return why
            gone, n = f'{dev}-{ino}-{int(world.now)}', 0
            while os.path.lexists(os.path.join(root, TRASH, gone)):
                n += 1
                gone = f'{dev}-{ino}-{int(world.now) + n}'
            os.rename(held, gone, src_dir_fd=bin_, dst_dir_fd=bin_)
            forget(world, held)   # after: a run stopped here never leaves a held thing with no record
            try:
                clear(bin_, gone, dev)
            except (OSError, Stays, RecursionError) as error:   # the next run tries the rest again
                why = f'partly deleted, the rest is left in {TRASH}/{gone} ({type(error).__name__})'
                log(world, path, why)
                return why
        finally:
            os.close(bin_)
    finally:
        os.close(parent)
    return None


def refused(error):
    """Why a thing that could not be opened, moved or deleted stays."""
    if isinstance(error, Stays):
        return str(error)
    if isinstance(error, PermissionError):
        return 'not checked: no permission'
    return f'cannot be deleted ({type(error).__name__}: a link or a missing folder)'


def shares(world, moved):
    """Whether it may be judged by a reading taken for the thing before it: a plain file outside the temp root whose
    check asks no process. A folder, or anything of a chat, may be a running program's, so it gets its own."""
    if moved.again or moved.root == world.temp:
        return False
    try:
        return stat.S_ISREG(os.lstat(os.path.join(moved.root, TRASH, moved.held)).st_mode)
    except OSError:
        return False


def settle_all(world, batch):
    """A reason or None for each Moved, from readings of the processes, crontab and jobs taken after all of the moves.
    Each delete has a reading of its own, or one under FRESH seconds old that shares() allows."""
    told = []
    while len(told) < len(batch):
        with one_look(world):
            procs, until = processes_now(world), time.monotonic() + FRESH
            for n, moved in enumerate(batch[len(told):]):
                if n and (time.monotonic() >= until or not shares(world, moved)):
                    break
                try:
                    why = settle(world, moved, procs)
                except (Stays, OSError) as error:
                    why = refused(error)
                for side in moved.sides:   # a database and its two side files count as one
                    if why is None and os.path.isfile(side):
                        left = remove(world, moved.root, side, lambda: None)
                        why = left and f'deleted, but its side file stays: {left}'
                told.append(why)
    return told


def remove(world, root, path, still):
    """Delete one thing below home or the temp root. None when it is gone, else why it is not. still() is asked right
    before the move and gives a reason to keep. A repo in the temp root stays."""
    moved = set_aside(world, root, path, still)
    return settle_all(world, [moved])[0] if isinstance(moved, Moved) else moved


def set_aside(world, root, path, still):
    """The first half of remove(): the reason path stays, or Moved."""
    if not mac():
        return 'not on a Mac'
    if root not in (world.home, world.temp) or not isinstance(path, str) or not below(path, root):
        return 'outside the places wipe may clear'
    why = never(world, path)
    if why:
        return why
    if path.casefold().endswith(('-wal', '-shm')) and os.path.lexists(path[:-4]):
        return 'part of a database, which goes as one'
    try:
        parent = reach(root, path)
        try:
            return move(world, root, parent, path, still)
        finally:
            os.close(parent)
    except (Stays, OSError) as error:
        return refused(error)


# --- the machine

LSOF = '/usr/sbin/lsof'
CLAUDE = re.compile(r'^(?:(?:\S*/)?(?:node|bun)\s+)?(?:/(?:(?! -).)*?/|\S*/)?claude(?=\s|$)')   # a path may hold spaces


ESCAPE = re.compile(rb'\\(x[0-9a-f]{2}|[\\bfnrt])')
PLAIN_BYTE = {b'\\': b'\\', b'b': b'\b', b'f': b'\f', b'n': b'\n', b'r': b'\r', b't': b'\t'}


def unescaped(name):
    """A name as lsof prints it, back to the name on disk."""
    byte = lambda m: PLAIN_BYTE.get(m[1]) or bytes([int(m[1][1:], 16)])
    return ESCAPE.sub(byte, name.encode(errors='surrogateescape')).decode(errors='surrogateescape')


def real_processes():
    """Every process with its command, environment, folder and open files, or None. Never written or shown."""
    how = {'encoding': 'utf-8', 'errors': 'replace', 'env': {**os.environ, 'LC_ALL': 'en_US.UTF-8'}}
    try:
        ps = subprocess.run(['/bin/ps', '-axEww', '-o', 'pid=,command='], capture_output=True, timeout=15,
                            check=True, **how).stdout
        lsof = subprocess.Popen([LSOF, '-n', '-P', '-w', '-u', str(os.getuid()), '-F', 'pfn'], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, cwd=os.sep, **how)
        try:
            lines = lsof.communicate(timeout=15)[0].rstrip('\n').split('\n')   # a name may hold U+2028
        finally:
            lsof.kill()
    except (OSError, subprocess.SubprocessError):
        return None
    if lsof.returncode not in (0, 1) or f'p{os.getpid()}' not in lines or any(x[:1] not in ('p', 'f', 'n') for x in lines):
        return None   # it saw less than everything, or was killed
    folders, files, pid, fd = {}, collections.defaultdict(list), 0, ''
    for line in lines:
        tag, value = line[0], line[1:]
        if tag == 'p':
            pid = int(value)
        elif tag == 'f':
            fd = value
        elif fd == 'cwd':
            folders[pid] = unescaped(value)
        else:
            files[pid].append(unescaped(value))
    rows = (line.strip().partition(' ') for line in ps.split('\n'))
    return Reading(Proc(int(n), command.strip(), folders.get(int(n), ''), tuple(files.get(int(n), ())))
                   for n, _, command in rows if n.isdigit() and int(n) not in (os.getpid(), lsof.pid))


def real_crontab():
    try:
        done = subprocess.run(['/usr/bin/crontab', '-l'], capture_output=True, text=True, errors='replace', timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode == 0:
        return done.stdout
    return '' if 'no crontab' in done.stderr else None


def real_jobs():
    """The text of every waiting or running cq job, or None."""
    try:
        cq = guard.load_cq()
        try:
            names = os.listdir(cq.QUEUE)
        except FileNotFoundError:
            return []
        found = []
        for name in names:
            if cq.NAME.fullmatch(name) and os.path.isdir(cq.path(name)):
                if dataless(os.stat(cq.path(name, 'job.json'))):
                    return None
                job = cq.load(name)
                if job.get('status') in ('waiting', 'running'):
                    found.append(json.dumps(job))
        return found
    except (OSError, ValueError, AttributeError, ImportError):
        return None


class World:
    """Everything the engine reads from the machine. A test builds one over fixtures."""
    def __init__(self, home, temp, state, config, now, run, processes, crontab, jobs):
        self.home, self.temp, self.state, self.config, self.now = home, temp, state, config, now
        self.run, self.processes, self.crontab, self.jobs = run, processes, crontab, jobs
        self.found = None
        self.fresh = None   # the readers behind one_look()

    @classmethod
    def real(cls, here=None):
        """The machine itself, or None off a Mac, under the test variables and when home lies in the temp root, where
        a sweep would take home's caches for temp files."""
        if not mac() or any(os.environ.get(name) for name in TESTS):
            return None
        home, temp = os.path.realpath(os.path.expanduser('~')), f'/private/tmp/claude-{os.getuid()}'
        if under(home, temp):
            return None
        return cls(home=home, temp=temp,
                   state=os.path.realpath(usage.STATE), config=os.path.realpath(route.config_dir()), now=time.time(),
                   run=subprocess.run, processes=real_processes, crontab=real_crontab, jobs=real_jobs)

    def survey(self):
        """One bounded walk of home and the temp root, made once. complete is False when a folder could not be read
        or the walk hit its limit, and unread names those folders: see linked(). It skips Desktop, Downloads, media
        and cloud folders and most of Library, and still counts as complete. It does list Documents."""
        if self.found:
            return self.found
        projects, builds, links, repos, mcp, denied, unread = [], [], [], [], [], [], []
        complete, count = True, 0
        skip = {TRASH, '.trash', 'downloads', 'desktop', 'pictures', 'movies', 'music'}
        stack = [(self.home, False), (self.temp, False)]
        while stack:
            folder, built = stack.pop()
            try:
                with os.scandir(folder) as entries:
                    inside = list(entries)
                dev = os.lstat(folder).st_dev
            except FileNotFoundError:
                continue
            except OSError:
                denied.append(folder)
                unread.append(folder)
                complete = False
                continue
            count += len(inside)
            if count > SEEN:
                complete = False
                unread += [folder, *(left for left, _ in stack)]
                break
            lower = {e.name.casefold() for e in inside}
            if not built and (lower & MARKS or any(e.name in MANIFESTS for e in inside)):
                projects.append(folder)
                if lower & MARKS:
                    repos.append(folder)
            for e in inside:
                name = e.name.casefold()
                try:
                    if e.is_symlink():
                        os.readlink(e.path)   # realpath returns the link itself where it may not be read
                        links.append((e.path, os.path.realpath(e.path)))
                    elif name == '.mcp.json' and not built:
                        mcp.append(e.path)
                    elif e.is_dir(follow_symlinks=False):
                        if folder == self.home and (name in skip or name.startswith(CLOUD)):
                            continue
                        if folder == self.home and name == 'library':
                            stack.append((os.path.join(e.path, 'pnpm'), True))   # the rest is app data macOS guards
                            continue
                        s = e.stat(follow_symlinks=False)
                        if s.st_dev != dev or dataless(s):
                            continue
                        if e.name in BUILDS and not built:
                            builds.append(e.path)
                        stack.append((e.path, built or e.name in BUILDS))
                except FileNotFoundError:
                    continue
                except OSError:   # listed but not entered: what it holds stays unknown
                    if unread[-1:] != [folder]:
                        denied.append(folder)
                        unread.append(folder)
                    complete = False
        self.found = Survey(projects, builds, links, repos, complete, mcp, denied, unread)
        return self.found


def sizeof(world, path):
    """Bytes on disk, links not followed, 0 for what cannot be read."""
    total, stack = 0, [path]
    while stack:
        at = stack.pop()
        try:
            s = os.lstat(at)
            total += s.st_blocks * 512
            if stat.S_ISDIR(s.st_mode) and not dataless(s):
                stack += [os.path.join(at, name) for name in os.listdir(at)]
        except OSError:
            pass
    return total


# --- what is in use

def plain(text):
    """Text as a shell or a file system would take it: no case, no quoting marks."""
    text = unicodedata.normalize('NFD', text).casefold()
    for mark in '\\\'"':
        text = text.replace(mark, '')
    return unicodedata.normalize('NFC', text)


IN_TEXT = re.compile(r'/[^\s:=,;|&<>()]+')   # a path in a command, up to what may end it
followed = functools.lru_cache(maxsize=100_000)(os.path.realpath)   # every reading repeats the same commands


def spelled(text):
    """Plain text, then the same with each path in it followed through its links, so that /tmp/x also names
    /private/tmp/x. The link may lie anywhere. Only the start of a path is replaced, so a space after it is no harm."""
    return text + '\n' + IN_TEXT.sub(lambda m: plain(followed(m[0])), text)


def names(text, path):
    """Where plain text first names the path or something in it, or None."""
    return re.search(re.escape(plain(path)) + r'(?![\w.~+-])', text)


def project_of(world, path):
    """The folder that holds the thing, unless that is home or the temp root."""
    above = os.path.dirname(path)
    return None if above in (world.home, world.temp) else above


def places(pairs):
    """From (process number, path) in process order: the first process at each path, and the first below each folder,
    as under() compares them."""
    at, inside = {}, {}
    for n, path in pairs:
        path = path.casefold()
        at.setdefault(path, n)
        end = path.rfind(os.sep)
        while end >= 0 and path[:end] not in inside:   # a folder already there has all above it there too
            inside[path[:end]] = n
            end = path.rfind(os.sep, 0, end)
    return at, inside


class Reading(tuple):
    """One reading of the processes. What is asked of it is worked out once: a tuple cannot change, so none of that
    goes stale, and the next reading starts over."""
    @functools.cached_property
    def opened(self):
        return places((n, f) for n, proc in enumerate(self) for f in (*proc.files, proc.cwd) if f)

    @functools.cached_property
    def folders(self):
        return places((n, proc.cwd) for n, proc in enumerate(self) if proc.cwd)

    @functools.cached_property
    def commands(self):
        """Every command as names() reads it, end to end with a NUL between, and where each one starts."""
        texts = [spelled(plain(proc.command)) for proc in self]
        return '\0'.join(texts), list(itertools.accumulate((len(t) + 1 for t in texts[:-1]), initial=0))

    def first(self, found, folder):
        """The number of the first process in found, opened or folders, at or under folder; else len(self)."""
        at, inside = found
        folder = folder.casefold()
        return min(at.get(folder, len(self)), inside.get(folder.rstrip(os.sep), len(self)))

    def naming(self, path):
        """The number of the first process whose command names path or something in it, else len(self)."""
        text, starts = self.commands
        found = names(text, path)
        return bisect.bisect_right(starts, found.start()) - 1 if found else len(self)


def held_open(world, paths, project=None, procs=None):
    """Why a process keeps one of the paths, or None. The first process with a reason gives it."""
    procs = world.processes() if procs is None else procs
    if procs is None:
        return 'processes cannot be told'
    wanted = {x for path in paths for x in (path, os.path.realpath(path))}
    if any(unicodedata.category(c).startswith('C') for x in wanted for c in x):   # ps and lsof escape these
        return 'it cannot be told whether a process uses it: its name holds a control character'
    # a list may change, so it is read each time. Not isinstance: run as a script this file is loaded twice, as
    # __main__ and as wipe, and the reading of the one is not of the other's class
    reading = procs if hasattr(procs, 'naming') else Reading(procs)
    opens = min((reading.first(reading.opened, x) for x in wanted), default=len(reading))
    named = min((reading.naming(x) for x in wanted), default=len(reading))
    works = reading.first(reading.folders, project) if project else len(reading)
    first = min(opens, named, works)
    if first == len(reading):
        return None
    if first == opens:
        return 'a process has it open or works in it'
    return 'a process names it' if first == named else 'a process works in its project'


def may_name(world, sid, text):
    """Whether a transcript of the chat or of one of its workers holds the text, or that cannot be told."""
    def failed(error):
        if not isinstance(error, (FileNotFoundError, NotADirectoryError)):
            raise error

    wanted, main = text.encode(), False
    try:
        projects = os.path.join(world.config, 'projects')
        for folder in os.listdir(projects):
            own = os.path.join(projects, folder, sid)
            files = [os.path.join(at, name) for at, _, names in os.walk(own, onerror=failed)
                     for name in names if name.endswith('.jsonl')]
            for file in [own + '.jsonl', *files]:
                try:
                    with opened(file) as f:
                        main = main or file == own + '.jsonl'
                        if any(wanted in line for line in f):
                            return True
                except (FileNotFoundError, NotADirectoryError):
                    continue
    except OSError:
        return True
    return not main   # with no transcript of its own, nothing says the folder is another chat's


def chat_holds(world, path, procs, at=None):
    """Why a running chat keeps a thing in the temp root, or None. at: where the thing is now, when it was moved."""
    if not below(path, world.temp):
        return None
    parts = os.path.relpath(path, world.temp).split(os.sep)
    records, why = {}, 'a running chat may be using it'
    for name in listed(os.path.join(world.config, 'sessions')):
        with contextlib.suppress(OSError, ValueError, TypeError, KeyError):
            file = os.path.join(world.config, 'sessions', name)
            if dataless(os.stat(file)):   # it may be the record of any chat
                return why
            with opened(file, 'r') as f:
                told = json.load(f)
            records[int(told['pid'])] = str(told['sessionId'])
    for proc in procs:
        if not CLAUDE.match(proc.command):
            continue
        sid = records.get(proc.pid)
        if parts[0] == 's':   # short scratchpad folders name no project: only a transcript says whose one is
            if sid is None or len(parts) < 2 or may_name(world, sid, f's/{parts[1]}'):
                return why
        elif sid is not None:
            if sid in parts or len(parts) < 2 and os.path.isdir(os.path.join(at or path, sid)):
                return why
        else:   # a chat with no record: its folder says which project's temp folders it may use
            slug = re.sub('[^a-zA-Z0-9]', '-', proc.cwd).casefold()
            mine = parts[0].casefold()
            if not proc.cwd or mine == slug or len(slug) > 200 and mine.startswith(slug[:200]):
                return why
    return None


def configured(world, file):
    """The strings of a Claude config that can start something."""
    try:
        with opened(file, 'r', encoding='utf-8-sig') as f:
            told = json.load(f)
    except (FileNotFoundError, NotADirectoryError):
        return []
    parts = [told.get(key) for key in ('hooks', 'mcpServers', 'env', 'statusLine')]
    parts += [p.get('mcpServers') for p in (told.get('projects') or {}).values() if isinstance(p, dict)]
    return [text for part in parts if part for text in route.strings(part)]


def named_somewhere(world, path):
    """Why a scheduled thing, a config or a queued job that names it keeps it, or None."""
    project = project_of(world, path)
    mine = [path] + ([project] if project else [])
    wanted = set(mine) | {os.path.realpath(x) for x in mine}
    wanted = world.survey().also_linked(wanted)   # the same folder reached through a linked one
    own = {x for x in wanted if under(x, path) or under(x, os.path.realpath(path))}
    homes = re.compile(r'\$\{home\}|\$home(?!\w)|(?<![\w./-])~(?:%s)?(?![\w.~+-])'
                       % re.escape(plain(os.path.basename(world.home))))

    def says(texts, targets=wanted):
        text = spelled(homes.sub(lambda m: plain(world.home), plain('\n'.join(texts))))
        return any(names(text, x) for x in targets)

    cron = world.crontab()
    if cron is None:
        return 'the crontab cannot be read'
    near = [x[len(world.home) + 1:] for x in wanted if below(x, world.home)]
    if says([cron]) or any(re.search(r'(?<![\w./~-])(?:\./)?' + re.escape(plain(x)) + r'(?![\w.~+-])', plain(cron))
                           for x in near):
        return 'the crontab names it'
    agents = os.path.join(world.home, 'Library', 'LaunchAgents')
    try:
        for name in os.listdir(agents) if os.path.isdir(agents) else []:
            file = os.path.join(agents, name)
            if name.casefold().endswith('.plist') and os.path.exists(file):
                with opened(file) as f:
                    if says(route.strings(plistlib.load(f))):
                        return 'a LaunchAgent names it'
    except Exception:   # plistlib raises many kinds
        return 'a LaunchAgent cannot be read'
    try:
        files = [os.path.join(world.home, '.claude.json'), os.path.join(world.config, '.claude.json'),
                 os.path.join(world.config, 'settings.json'), os.path.join(world.config, 'settings.local.json'),
                 os.path.join(world.home, 'Library', 'Application Support', 'Claude', 'claude_desktop_config.json')]
        if says([text for file in files for text in configured(world, file)]):
            return 'a Claude hook or server config names it'
        above, project_files = os.path.dirname(path), set(world.survey().mcp)
        while below(above, world.home):
            project_files.add(os.path.join(above, '.mcp.json'))
            above = os.path.dirname(above)
        for file in project_files:
            texts = configured(world, file)
            if says(texts) or says([os.path.normpath(os.path.join(os.path.dirname(file), t)) for t in texts], own):
                return 'a project server config names it'
    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
        return 'a Claude config cannot be read'
    jobs = world.jobs()
    if jobs is None:
        return 'queued jobs cannot be told'
    for job in jobs:
        try:
            texts = list(route.strings(json.loads(job)))
        except (ValueError, RecursionError):
            texts = [job]
        if says(texts):
            return 'a queued or running job names it'
    return None


def linked(world, path):
    survey, project = world.survey(), project_of(world, path)
    if not survey.complete:   # a table that cannot say a link from there could not reach it keeps it
        spared = getattr(importlib.import_module('wipe_kinds'), 'beyond_links', None)
        if not (spared and spared(world, path, survey.unread)):
            return 'the look for links was cut short, so a link may reach it'
    real = os.path.realpath(path)
    if any(not under(link, path) for link in survey.reaching(real, project)):
        return 'a link from elsewhere reaches it'
    return None


def used(world, path, quiet=None):
    """Why a thing is in use or may not be touched, or None. quiet: keep what changed within that many seconds."""
    why = never(world, path)
    if why:
        return why
    try:
        parent = reach(world.temp if below(path, world.temp) else world.home, path)
        try:
            keys = not below(path, world.temp)   # a chat folder is taken apart around them
            newest = max(look(parent, os.path.basename(at), at, keys=keys)[1] for at in [path, *sides(path)])
        finally:
            os.close(parent)
    except Stays as stays:
        return str(stays)
    except OSError as error:
        return f'cannot be checked ({type(error).__name__})'
    if quiet and world.now - newest < quiet:
        return 'changed lately'
    procs = world.processes()
    if procs is None:
        return 'processes cannot be told'
    try:
        return in_use(world, path, None, procs)
    except Stays as stays:
        return str(stays)


def in_use(world, path, at, procs):
    """Why a process, a chat, a scheduled thing or a link keeps path, or None. It need not be there any more: at is
    where it was moved to."""
    paths = [path, path + '-wal', path + '-shm'] + ([at] if at else [])
    return (held_open(world, paths, project_of(world, path), procs) or chat_holds(world, path, procs, at)
            or named_somewhere(world, path) or linked(world, path))


# --- what was found: the index, and the numbers the user answers with

BACKGROUND = {'auto', 'ask', 'pick'}   # a typed kind lists folders macOS asks about
FIELDS = {'items': ('kind', 'path', 'why'), 'kept': ('kind', 'path', 'why'),
          'asks': ('kind', 'key', 'path', 'what', 'pro', 'con')}
LOW = 25e9           # under this much free space every tick sweeps
DAY = 86400
STALE = 3600         # seconds after which a typed /wipe looks at every kind again
ROOM = 8600          # characters of a report: a hook prints 10,000, and what is said around it fits in the rest
MORE = 150           # of them kept for the line that says how many more there are
ANSWER = 8900        # characters of a whole answer to a typed command, before what is said around it
UNTYPED = 'only a typed /wipe deletes'


def kinds():
    return {kind.id: kind for kind in importlib.import_module('wipe_kinds').KINDS}


def load(world, name, default):
    """A state file of ours, as untrusted text: the default unless it holds the same type."""
    try:
        with opened(state(world, name), 'r') as f:
            told = json.load(f)
    except (OSError, ValueError, RecursionError):
        return default
    return told if isinstance(told, type(default)) else default


def save(world, name, told):
    os.makedirs(state(world), exist_ok=True)
    part = state(world, f'{name}.{os.getpid()}')
    with open(part, 'w', errors='replace') as f:
        f.write(told if name == 'report' else json.dumps(told))
    os.replace(part, state(world, name))


@contextlib.contextmanager
def locked(world, name='lock', wait=False):
    """Whether the lock is ours."""
    os.makedirs(state(world), exist_ok=True)
    with open(state(world, name), 'a') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except OSError:
            yield False
            return
        yield True


def index(world):
    """What the last looks found, or None. A row of the wrong shape is dropped."""
    told = load(world, 'index.json', {})
    if not isinstance(told.get('items'), list):
        return None
    known = kinds()
    found = {'at': told['at'] if isinstance(told.get('at'), (int, float)) else 0}
    for part, texts in FIELDS.items():
        rows = told.get(part)
        found[part] = [r for r in (rows if isinstance(rows, list) else []) if isinstance(r, dict)
                       and all(isinstance(r.get(key), str) for key in texts) and r['kind'] in known
                       and isinstance(r.get('size'), (int, float))]
    notes = told.get('notes')
    found['notes'] = {k: str(v) for k, v in notes.items() if k in known} if isinstance(notes, dict) else {}
    return found


def key_of(row):
    return '\n'.join(('ask', row['key'], row['path']) if 'key' in row else ('pick', row['path']))


def book(world, new=(), shown=(), unshown=()):
    """{'by': {key: number}, 'shown': numbers}. A number is given once and never to another thing."""
    with locked(world, 'numbers.lock', wait=True):
        with contextlib.suppress(FileNotFoundError):   # unread numbers would be given again, so this raises
            opened(state(world, 'numbers.json')).close()
        told = load(world, 'numbers.json', {})
        by = {k: n for k, n in (told.get('by') or {}).items() if isinstance(n, int)}
        seen = {n for n in told.get('shown') or () if isinstance(n, int)}
        for row in new:
            by.setdefault(key_of(row), max([0, *by.values(), *seen]) + 1)
        seen = seen - set(unshown) | set(shown)
        save(world, 'numbers.json', {'by': by, 'shown': sorted(seen)})
    return {'by': by, 'shown': seen}


def kept_for(read, seconds):
    """read(), asked again once its last answer is that old."""
    at, told = float('-inf'), None

    def again():
        nonlocal at, told
        now = time.monotonic()
        if now - at >= seconds:
            at, told = now, read()
        return told
    return again


@contextlib.contextmanager
def one_look(world, seconds=float('inf')):
    """One reading of processes, crontab and jobs for all that asks within seconds: a whole find, or the checks of an
    apply before each move. One inside another reads the machine again, not the outer one's answers."""
    outer = world.processes, world.crontab, world.jobs, world.fresh
    world.fresh = world.fresh or outer[:3]
    world.processes, world.crontab, world.jobs = (kept_for(read, seconds) for read in world.fresh)
    try:
        yield
    finally:
        world.processes, world.crontab, world.jobs, world.fresh = outer


def stamp(world, path):
    """What the thing at path holds now, as one hash, or None when that cannot be told."""
    try:
        parent = reach(world.home, path)
        try:
            seen = look(parent, os.path.basename(path), path)[0]
        finally:
            os.close(parent)
    except (Stays, OSError):
        return None
    return hashlib.sha256(repr(sorted(seen.items())).encode()).hexdigest()


def scan(world, runs=None):
    """Ask the kinds what there is and keep it. runs: only those kinds, the rest stay as last found."""
    known = kinds()
    old = index(world) or {'at': world.now, 'items': [], 'kept': [], 'asks': [], 'notes': {}}
    new = {'at': world.now if runs is None or 'auto' in runs else old['at'], 'items': [], 'kept': [], 'asks': [],
           'notes': {}}
    for kind in known.values():
        rows = None
        if runs is None or kind.runs in runs:
            try:
                with one_look(world):
                    items, kept, asks = kind.find(world)
                rows = {'items': [dict(i._asdict(), kind=kind.id) for i in items],
                        'kept': [dict(k._asdict(), kind=kind.id) for k in kept],
                        'asks': [dict(a._asdict(), kind=kind.id) for a in asks]}
            except PermissionError:
                new['notes'][kind.id] = 'not checked: no permission'
            except Exception as error:   # one broken kind stops no other
                new['notes'][kind.id] = f'not checked ({type(error).__name__})'
        elif kind.id in old['notes']:
            new['notes'][kind.id] = old['notes'][kind.id]
        for part in FIELDS:
            new[part] += rows[part] if rows else [r for r in old[part] if r['kind'] == kind.id]
    if world.found and world.found.denied:
        new['notes'].update({path: 'not checked: no permission' for path in world.found.denied[:5]})
    for row in new['asks']:   # also the rows not looked for again: a yes is held against what is there now
        row['stamp'] = stamp(world, row['path'])
    book(world, new=new['asks'] + [r for r in new['items'] if known[r['kind']].runs == 'pick'])
    save(world, 'index.json', new)
    return new


# --- deleting what was found

def as_item(row):
    why = row['what'] if 'key' in row else row['why']
    return Item(row['kind'], row['path'], row['size'], why, row.get('root') or '', row.get('extra'))


def delete(world, kind, item):
    """None when it is gone, else why it stays."""
    got = start_delete(world, kind, item)
    return settle_all(world, [got])[0] if isinstance(got, Moved) else got


def start_delete(world, kind, item):
    """delete() up to its last reading: None, why it stays, or Moved. check() gives None for yes, else no or unknown,
    and both keep."""
    asked = []

    def check():
        read = world.processes

        def noted():
            asked.append(True)
            return read()
        world.processes = noted
        try:
            return kind.check(world, item)
        finally:
            world.processes = read

    def again():
        try:
            return kind.check(world, item)
        except Exception as error:   # unknown keeps
            return unchecked(error)

    try:
        # what deletes in place has no later reading, so this one is new
        with one_look(world) if kind.act else contextlib.nullcontext():
            why = check()
            if why:
                return why
            if kind.act:
                if not log(world, item.path, 'deleting'):
                    return 'the log cannot be written'
                return kind.act(world, item)
        root = item.root or next((r for r in (world.temp, world.home) if below(item.path, r)), '')
        got = set_aside(world, root, item.path, lambda: check() or used(world, item.path))
        return got._replace(again=again) if isinstance(got, Moved) and asked else got
    except Exception as error:   # unknown keeps
        return unchecked(error)


def unchecked(error):
    return 'not checked: no permission' if isinstance(error, PermissionError) else f'not checked ({type(error).__name__})'


PRUNES = ('uv', 'docker')   # their tool removes what is unused and the thing at path stays


def apply(world, idx, rows):
    """Delete the rows of the index. (items gone, Kept for what stays). The index forgets what is gone."""
    known, gone, done, failed = kinds(), set(), [], []
    batch = []   # (item, Moved) waiting

    def told(item, why):
        if why is None:
            gone.add(item.path)
            done.append(item)
        else:
            failed.append(Kept(item.path, item.size, why, item.kind))

    def flush():
        for (item, _), why in zip(batch, settle_all(world, [moved for _, moved in batch])):
            told(item, why)
        batch.clear()

    def whole(path):
        return path[:-4] if path.endswith(('-wal', '-shm')) else path

    with one_look(world, 2):
        for row in rows:
            kind, item = known[row['kind']], as_item(row)
            if item.kind in PRUNES:
                item = item._replace(extra={})   # its act notes what it removed
            mine = whole(item.path)   # one inside another, or parts of one database, are never aside together
            if kind.act or any(under(mine, whole(m.path)) or under(whole(m.path), mine) for _, m in batch):
                flush()
            if not kind.act and not os.path.lexists(item.path):
                gone.add(item.path)
                continue
            why = start_delete(world, kind, item)
            if isinstance(why, Moved):
                batch.append((item, why))
                if len(batch) >= BATCH:
                    flush()
            else:
                told(item, why)
        flush()
    for part in ('items', 'asks'):
        idx[part] = [r for r in idx[part] if r['path'] not in gone]
    save(world, 'index.json', idx)
    return done, failed


def free(world):
    disk = os.statvfs(world.home)
    return disk.f_bavail * disk.f_frsize


def low_battery(world):
    try:
        told = world.run(['/usr/bin/pmset', '-g', 'batt'], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return True
    charge = re.search(r'(\d+)%', told)
    return "'Battery Power'" in told and (not charge or int(charge[1]) < 30)


def haiku(world, asks):
    """One short look at each new unknown, from its name and size. Only words come back, and they delete nothing."""
    looks = load(world, 'looks.json', {})
    for row in [a for a in asks if not a['what'] and not looks.get(a['key'])][:3]:
        path = row['path']
        name = '~' + path[len(world.home):] if below(path, world.home) else os.path.basename(path)
        prompt = (f'On a Mac a folder named {json.dumps(name)} holds {int(row["size"])} bytes. From the name and size '
                  'only, reply with JSON {"what": "", "pro": "", "con": ""}: what it likely is, one pro and one con '
                  'of deleting it, a short sentence each.')
        try:
            told = world.run(['claude', '-p', prompt, '--model', 'haiku', '--tools', '', '--strict-mcp-config',
                              '--safe-mode', '--no-session-persistence'],   # no tools, hooks or saved chat
                             capture_output=True, text=True, timeout=60, cwd=os.sep).stdout
            said = json.loads(re.search(r'\{.*\}', told, re.S)[0])
            words = {k: ''.join(c for c in said[k] if c.isprintable())[:200] for k in ('what', 'pro', 'con')}
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, RecursionError):
            continue   # not stored, so the next sweep asks again
        looks[row['key']] = words
        save(world, 'looks.json', looks)


def code_digest(folder):
    """One digest of the files that decide what is deleted."""
    digest = hashlib.sha256()
    for name in ('wipe.py', 'wipe_kinds.py', 'wipe_copies.py'):
        with opened(os.path.join(folder, name)) as f:
            digest.update(f.read())
    return digest.hexdigest()


HERE = os.path.dirname(os.path.abspath(__file__))
CODE = code_digest(HERE)   # of what this process runs


def installed_code_is_ours():
    """Whether the files still are what CODE was taken from. Not when they cannot be read."""
    try:
        return code_digest(HERE) == CODE
    except OSError:
        return False


def sweep(world):
    """The background run: at most hourly unless the disk is low. The first one, and the first after the wipe code
    changed, only logs what it would delete."""
    if not mac():
        return
    with locked(world) as mine:
        if not mine:
            return
        os.nice(10)
        for name in ('wipe_kinds', 'wipe_copies'):   # now, so that an install cannot swap them in after the digest
            importlib.import_module(name)
        for kept in finish(world):
            log(world, kept.path, f'not deleted: {kept.why}')
        last = load(world, 'swept', {})   # an older version's marker is a bare number: it loads as {}
        at = last.get('at')
        if isinstance(at, float) and world.now - at < 3600 and free(world) >= LOW or low_battery(world):
            return
        found, known = scan(world, BACKGROUND), kinds()
        auto = [r for r in found['items'] if known[r['kind']].runs == 'auto']
        if last.get('code') == CODE and installed_code_is_ours():
            apply(world, found, auto)
        else:
            for row in auto:
                log(world, row['path'], f'would delete: {row["why"]}')
        haiku(world, found['asks'])
        save(world, 'swept', {'at': float(world.now), 'code': CODE})


# --- what the user is told, and what they answer

def gb(size):
    return f'{size / 1e9:.1f} GB'


def answered(rules, row):
    """'yes', 'no' or None. A yes holds only for the path it was given for and what was shown to be in it."""
    rule = rules.get(row['key'])
    if isinstance(rule, dict) and (rule.get('answer') == 'no' or
                                   rule.get('answer') == 'yes' and rule.get('path') == row['path']
                                   and row.get('stamp') and rule.get('stamp') == row['stamp']):
        return rule['answer']
    return None


def open_questions(world, idx):
    """The rows that wait for the user: asks with no answer, and every pick."""
    known, rules = kinds(), load(world, 'rules.json', {})
    return ([r for r in idx['asks'] if not answered(rules, r)] +
            [r for r in idx['items'] if known[r['kind']].runs == 'pick'])


def fit(pairs, room, more, most=None):
    """(lines, taken) of the (line, size) pairs: those that fit in room characters, at most `most`, and which they are.
    What does not fit becomes one last line, more(count, size)."""
    if len(pairs) <= (most or len(pairs)) and sum(len(line) + 1 for line, _ in pairs) <= room:
        return [line for line, _ in pairs], list(range(len(pairs)))
    taken, left = [], room - MORE
    for n, (line, _) in enumerate(pairs):
        if len(taken) != most and len(line) < left:
            taken.append(n)
            left -= len(line) + 1
        elif len(line) < room - MORE:   # one that could never fit does not hold back the rest
            break
    rest = [size for n, (_, size) in enumerate(pairs) if n not in set(taken)]
    return [pairs[n][0] for n in taken] + [more(len(rest), sum(rest))], taken


def set_aside_picks(world):
    """The keys of the picks the user answered no to. They are listed after the others."""
    told = load(world, 'later.json', [])
    return {k for k in told if isinstance(k, str)} if isinstance(told, list) else set()


def question_lines(world, rows, room=None, record=lambda mark: mark()):
    """One numbered line for each row that fits in room, the largest first. Only a printed number counts as shown.
    record: gets the call that marks them shown, to run once the lines are saved. None: they reach nobody."""
    known, looks = kinds(), load(world, 'looks.json', {})
    by, later = book(world, new=rows)['by'], set_aside_picks(world)
    rows = sorted(rows, key=lambda r: (key_of(r) in later, -r['size'], by[key_of(r)]))
    lines = []
    for row in rows:
        n = by[key_of(row)]
        if 'key' in row:
            told = looks.get(row['key'])
            what, pro, con = ((told.get(k) if isinstance(told, dict) else None) or row[k] or 'unknown'
                              for k in ('what', 'pro', 'con'))
            lines.append(f'{n}. {what}, {gb(row["size"])}, {row["path"]}. Pro: {pro}. Con: {con}. '
                         f'Get it back: {known[row["kind"]].back}. Type /wipe yes {n} or /wipe no {n}')
        else:
            extra = row.get('extra')
            idle = extra.get('idle_days', '?') if isinstance(extra, dict) else '?'
            lines.append(f'{n}. {row["path"]}, {gb(row["size"])}, idle {idle} days. Type /wipe yes {n}')
    lines, taken = fit(list(zip(lines, (r['size'] for r in rows))), ROOM if room is None else room,
                       lambda n, size: f'  and {n} more, {gb(size)} in all, listed once these are gone or answered')
    printed = [rows[n] for n in taken]

    def mark():
        # kept apart from the index, which a later sweep writes again
        save(world, 'shown.json', {**load(world, 'shown.json', {}),
                                   **{r['key']: r.get('stamp') for r in printed if 'key' in r}})
        book(world, shown=[by[key_of(r)] for r in printed])   # last: a failed save above leaves nothing shown
    if record:
        record(mark)
    return lines


def grouped(rows):
    """One (what, size, why) for each kind and reason among the (kind, path, size, why): these need no choice. A thing
    that is alone, or of no kind, is named by its path."""
    known, groups = kinds(), {}
    for row in rows:
        kind, path, _, why = row
        groups.setdefault((kind, why) if kind in known else path, []).append(row)
    return [(mine[0][1] if len(mine) == 1 else f'{known[mine[0][0]].name}, {len(mine)} items',
             sum(r[2] for r in mine), mine[0][3], len(mine)) for mine in groups.values()]


LISTED = ('copy', 'temp')   # kinds nothing deletes


def tail(world, idx, failed, used, record):
    """The questions, then what was skipped or not checked, in what is left of ROOM after used characters. The
    questions are fitted last, into what the other two leave."""
    rows = [(k.kind, k.path, k.size, k.why) for k in failed]
    rows += [(r['kind'], r['path'], r['size'], r['why']) for r in idx['kept'] if r['kind'] not in LISTED]
    skipped = fit([(f'  {what}{f", {gb(size)}" if n > 1 else ""}: {why}', size)
                   for what, size, why, n in grouped(rows)], 1500, lambda n, size: f'  and {n} more', most=20)[0]
    known, asks = kinds(), open_questions(world, idx)
    # what is listed only is the user's to delete: the biggest by name, the rest as a total, so all fit in a hook
    share = min(2800, max(1500, (ROOM - used - 2300 - 450 * len(asks)) // 2))   # fewer questions, longer lists
    for kind in LISTED:
        mine = sorted((r for r in idx['kept'] if r['kind'] == kind), key=lambda r: -r['size'])
        skipped += fit([(f'  {r["path"]}: {r["why"]}', r['size']) for r in mine], share,
                       lambda n, size: f'  {n} more {known[kind].name}, {gb(size)} in all', most=10)[0]
    notes = fit([(f'  {known[k].name if k in known else k}: {why}', 0) for k, why in idx['notes'].items()],
                800, lambda n, size: f'  and {n} more')[0]
    rest = (['Skipped:'] + skipped if skipped else []) + (['Not checked:'] + notes if notes else [])
    asked = question_lines(world, asks, ROOM - used - sum(len(line) + 1 for line in ['Needs your answer:', *rest]),
                           record)
    return (['Needs your answer:'] + asked if asks else []) + rest


def drop_unread(world, room=1500):
    """For a report about to replace the last one. The numbers of one never read are no longer shown. Its first lines,
    which say what was done, or nothing when it was read."""
    if not os.path.exists(state(world, 'new')):
        return []
    text = status(world)
    book(world, unshown=[int(n) for n in re.findall(r'^(\d+)\. ', text, re.M)])
    head = re.split(r'^(?:Needs your answer|Skipped|Not checked):$', text, maxsplit=1, flags=re.M)[0]
    return fit([(line, 0) for line in head.rstrip().splitlines()], room, lambda n, size: f'  and {n} more')[0]


def wipe(world, secret):
    """The typed run: every auto and typed kind, and each question answered yes."""
    if not claim(world, secret):
        return UNTYPED
    if not mac():
        return 'wipe does not run here'
    with locked(world, wait=True):   # a sweep ends first
        left = finish(world)
        before = free(world)
        old = index(world)   # with no sweep running it goes stale, and new caches and logs are not in it
        idx = scan(world, None if old is None or world.now - old['at'] > STALE else {'typed'})
        known, rules = kinds(), load(world, 'rules.json', {})
        rows = [r for r in idx['items'] if known[r['kind']].runs in ('auto', 'typed')]
        rows += [r for r in idx['asks'] if answered(rules, r) == 'yes']
        done, failed = apply(world, idx, rows)
        return report(world, idx, before, done, left + failed)


def pick(world, secret, numbers):
    """Delete the picked build folders behind numbers that were shown. Once: no rule is kept."""
    if not claim(world, secret):
        return UNTYPED
    if not mac():
        return 'wipe does not run here'
    with locked(world, wait=True):
        left = finish(world)
        before = free(world)
        idx = index(world) or scan(world)
        done, failed = apply(world, idx, picked(world, idx, numbers)[0])
        return report(world, idx, before, done, left + failed)


def picked(world, idx, numbers):
    """(pick rows, ask rows) behind the shown ones among numbers."""
    known, told = kinds(), book(world)
    shown = {key: n for key, n in told['by'].items() if n in told['shown']}
    rows = [r for r in idx['items'] if known[r['kind']].runs == 'pick' and shown.get(key_of(r)) in numbers]
    return rows, [r for r in idx['asks'] if shown.get(key_of(r)) in numbers]


def joined(world, idx, head, failed, room, record):
    """The head lines and the tail as one text within ROOM, less room characters already taken."""
    head = fit([(line, 0) for line in head], 1500, lambda n, size: f'  and {n} more')[0]
    return '\n'.join(head + tail(world, idx, failed, room + sum(len(line) + 1 for line in head), record))


def report(world, idx, before, done, failed):
    after = free(world)
    lines = [f'wipe: {gb(max(0, after - before))} freed as measured, about {gb(sum(i.size for i in done))} estimated. '
             f'{gb(before)} before, {gb(after)} after.']
    lines += [f'  deleted {what}, {gb(size)}' for what, size, _, _ in
              grouped([(i.kind, i.path, i.size, None) for i in done if i.kind not in PRUNES])]
    for i in (i for i in done if i.kind in PRUNES):
        removed = i.extra.get('removed')
        what = i.path if os.path.isdir(i.path) else kinds()[i.kind].name   # docker's path is its socket
        lines.append(f'  pruned {what}, ' + ('amount not measured' if removed is None else
                                             f'{gb(removed)} removed, the rest stays'))
    drop_unread(world)
    marks = []
    text = joined(world, idx, lines, failed, 0, marks.append)
    publish(world, text, marks)
    return text


def preview(world, kind, item):
    """Why delete() would keep it, as far as that can be told without touching it, or None. A kind that deletes by
    itself looks for users of its files there, so this does too. Docker's socket is no file that could be in use."""
    try:
        why = kind.check(world, item)
        if why or kind.act and not (os.path.isfile(item.path) or os.path.isdir(item.path)):
            return why
        return used(world, item.path)
    except Exception as error:   # unknown keeps
        return unchecked(error)


def listing(world, hook=False, used=0, record=lambda mark: mark()):
    """What /wipe would delete and what it would skip, from the same index. Deletes nothing.
    hook: a walk can outlast the hook, so a process of its own makes the list and publishes it.
    record: as in question_lines."""
    if hook:
        return start(world, ['list', 'keep'], [], f'Nothing was deleted. {indexed(world)} The full list comes with your '
                                                  'next prompt, or type /wipe status.', record)
    idx = scan(world)   # every kind: this walk is never inside the hook
    known, rules = kinds(), load(world, 'rules.json', {})
    rows = [r for r in idx['items'] if known[r['kind']].runs in ('auto', 'typed')]
    rows += [r for r in idx['asks'] if answered(rules, r) == 'yes']
    calm = World(world.home, world.temp, world.state, world.config, world.now, world.run,
                 functools.lru_cache(None)(world.processes), world.crontab, world.jobs)
    stop, would, failed = time.monotonic() + 5, [], []
    for row in rows:
        why = None
        if time.monotonic() < stop:   # a hook has seconds: the rest is checked later
            why = preview(calm, known[row['kind']], as_item(row))
        (failed if why else would).append(Kept(row['path'], row['size'], why, row['kind']))
    lines = [f'Nothing was deleted. /wipe would delete about {gb(sum(w.size for w in would))}, checking each again:']
    lines += [f'  {what}, {gb(size)}' for what, size, _, _ in
              grouped([(w.kind, w.path, w.size, None) for w in would if w.kind not in PRUNES])]
    lines += [f'  {w.path}, {gb(w.size)} at most, pruned and not deleted' for w in would if w.kind in PRUNES]
    return joined(world, idx, lines, failed, used, record)


def publish(world, text, marks=()):
    with locked(world, 'report.lock', wait=True):
        save(world, 'report', text)
        open(state(world, 'new'), 'w').close()
        for mark in marks:   # only now is the list saved
            mark()


def status(world):
    try:
        with opened(state(world, 'report'), 'r', errors='replace') as f:
            return f.read()
    except OSError:
        return 'No wipe has run yet.'


def answer(world, verdict, number):
    """Keep the user's yes or no to a question. A yes is deleted by the next typed /wipe."""
    idx, told = index(world), book(world)
    row = next((r for r in (idx['asks'] if idx else []) if told['by'].get(key_of(r)) == number), None)
    if row is None:
        return f'There is no question {number}.'
    if verdict == 'yes' and number not in told['shown']:
        return f'Question {number} was never shown. Type /wipe list first.'
    rules = load(world, 'rules.json', {})
    rules[row['key']] = {'answer': verdict, 'path': row['path'],
                         'stamp': load(world, 'shown.json', {}).get(row['key'])}
    save(world, 'rules.json', rules)
    then = 'The next /wipe deletes it.' if verdict == 'yes' else 'It stays and is not asked again.'
    return f'{number}. {row["what"] or row["path"]}: {verdict}. {then}'


def read_report(world, text):
    """text is printed, so it no longer waits. A report published since still does. Call under report.lock."""
    if status(world) == text:
        with contextlib.suppress(OSError):
            os.unlink(state(world, 'new'))


def users(hook):
    return not hook.get('agent_id') and not guard.is_report(hook.get('prompt'))


def news(hook, record=lambda done: done()):
    """For the user's next prompt: a new report, and once a day the questions they have not seen.
    record: gets the call that counts the text as shown, to run once it is printed."""
    if not users(hook):
        return ''
    world = World.real()
    if world is None or burst.unattended():
        return ''
    new, idx, unseen = os.path.exists(state(world, 'new')), index(world), []
    if idx and world.now - load(world, 'told.json', 0.0) >= DAY:
        told = book(world)
        unseen = [r for r in open_questions(world, idx) if 'key' in r and told['by'].get(key_of(r)) not in told['shown']]
    if not (new or unseen) or program_started():
        return ''
    text, parts, marks = status(world) if new else '', [], []
    if unseen:
        room = ROOM - (len(text) + 1 if new else 0)
        parts = ['wipe has a question:'] + question_lines(world, unseen, room, marks.append)

    def shown():   # a kill or a failed save on the way here shows it all again
        with locked(world, 'report.lock', wait=True):
            for mark in marks:
                mark()
            if unseen:   # after the marks, or a failed one would put the question off for a day
                save(world, 'told.json', float(world.now))
            if new:
                read_report(world, text)
    record(shown)
    return '\n'.join([text] * new + parts)


# --- only what the user types starts a delete

CHILD = [sys.executable, os.path.abspath(__file__)]
WAIT = 3          # seconds the hook waits for the report before its first line; it has 15 in all
TOKEN_LIFE = 60   # seconds
STDIN = ('CHR', 'PIPE', 'unix')   # a terminal or an editor's pipe, as lsof names them; a file or a fifo is fed by a program


def token_file(world, secret):
    return state(world, 'token-' + hashlib.sha256(secret.encode()).hexdigest())


def token(world):
    """A new one time secret. Only its hash is on disk."""
    os.makedirs(state(world), exist_ok=True)
    secret = secrets.token_hex(32)
    with open(token_file(world, secret), 'x') as f:
        f.write(repr(world.now))
    return secret


def claim(world, secret):
    """Whether the secret is a fresh token nobody used. It is used up."""
    if not secret:
        return False
    taken = token_file(world, secret) + f'.{os.getpid()}'
    try:
        os.rename(token_file(world, secret), taken)
        with opened(taken, 'r') as f:
            made = float(f.read())
        os.unlink(taken)
    except (OSError, ValueError):
        return False
    return -5 <= world.now - made <= TOKEN_LIFE


def claude_stdin():
    """What the nearest claude above this hook reads from, as lsof names the type, or '' when it cannot be told."""
    try:
        table = subprocess.run(['ps', '-axo', 'pid=,ppid=,command='], capture_output=True, text=True, timeout=5).stdout
        rows = {int(r[0]): (int(r[1]), r[2]) for r in (line.split(None, 2) for line in table.splitlines()) if len(r) == 3}
        pid = os.getppid()
        while pid in rows:
            above, command = rows.pop(pid)
            if CLAUDE.match(command):
                out = subprocess.run([LSOF, '-a', '-p', str(pid), '-d', '0', '-F', 't'], capture_output=True, text=True,
                                     timeout=5).stdout
                return next((line[1:] for line in out.splitlines() if line.startswith('t')), '')
            pid = above
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return ''


def program_started():
    """Whether a program, not the user, may be behind this hook. burst.unattended() lets through a claude with a flag
    it does not know before -p, and a hook that a tool call ran by hand, so this looks again and says yes when unsure."""
    try:
        above = burst.ancestors()
    except (OSError, subprocess.SubprocessError):
        return True
    if any('shell-snapshots/' in command for command in above):   # the shell of a Bash tool call, however far up
        return True
    found = [(n, m) for n, m in enumerate(map(CLAUDE.match, above)) if m]   # nearest first
    if len(found) != 1:   # a second claude started this one; with none above, a process above was detached from one
        return bool(above)
    (at, claude), = found
    parent = above[at + 1].split()[0] if above[at + 1:] else ''
    if os.path.basename(parent) == 'launchd':   # detached: whatever started it is gone
        return True
    if any(re.fullmatch(r'-[A-Za-z]*p[A-Za-z]*|--print', word) or word.lstrip('"\'').startswith('/wipe')
           for word in above[at][claude.end():].split()):
        return True
    return claude_stdin() not in STDIN


def names_wipe(file):
    """Whether a scheduled prompt file names /wipe, or cannot be checked. A missing file does neither."""
    try:
        if not stat.S_ISREG(os.stat(file).st_mode):   # before the open: a fifo would hold it
            return True
        with opened(file, 'r', encoding='utf-8-sig') as f:
            texts = [f.read()]
        if file.endswith('.json'):
            texts += route.strings(json.loads(texts[0]))
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError, RecursionError):
        return True
    return any('/wipe' in text.casefold() for text in texts)


def scheduled(world, cwd):
    """The first file of scheduled prompts that could have typed /wipe by itself, or None."""
    folders = [world.config]
    for folder in (cwd, os.environ.get('CLAUDE_PROJECT_DIR')):
        folder = os.path.abspath(folder) if isinstance(folder, str) and os.path.isabs(folder) else ''
        while folder:
            folders.append(os.path.join(folder, '.claude'))
            above = os.path.dirname(folder)
            folder = above if above != folder else ''
    files = (os.path.join(f, name) for f in dict.fromkeys(folders) for name in ('loop.md', 'scheduled_tasks.json'))
    return next(filter(names_wipe, files), None)


def take(world, record=lambda done: done()):
    """The last report. record: as in news."""
    text = status(world)

    def shown():
        with locked(world, 'report.lock', wait=True):
            read_report(world, text)
    record(shown)
    return text


def numbers_in(text):
    """The numbers of '3', '3-9 12' or 'builds', or None when a part is none of these."""
    found = set()
    for part in re.split(r'[\s,]+', text):
        span = re.fullmatch(r'(\d{1,6})(?:-(\d{1,6}))?', part)
        if part == 'builds':
            found.add(part)
        elif span and 0 <= int(span[2] or span[1]) - int(span[1]) < 1000:
            found.update(range(int(span[1]), int(span[2] or span[1]) + 1))
        else:
            return None
    return found


def start(world, argv, lines, late='/wipe is still running. The report comes with your next prompt, or type /wipe status.',
          record=lambda done: done()):
    """Run wipe.py in a process of its own. It gets a token on its stdin: without one it neither deletes nor marks a
    row as shown. The report, or late when it still runs. record: as in news."""
    os.makedirs(state(world), exist_ok=True)
    with open(state(world, 'error'), 'w') as errors:
        child = subprocess.Popen(CHILD + argv, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors,
                                 cwd=os.sep, start_new_session=True, text=True)
    child.stdin.write(''.join(f'{line}\n' for line in [token(world), *lines]))
    child.stdin.close()
    try:
        code = child.wait(WAIT)
    except subprocess.TimeoutExpired:
        return late
    if code:
        return f'/wipe failed. What it said is in {state(world, "error")}.'
    return take(world, record)


def indexed(world):
    """The last look in one sentence, from the index alone."""
    idx = index(world)
    if not idx:
        return 'There is no index yet, so it looks first.'
    known = kinds()
    size = sum(r['size'] for r in idx['items'] if known[r['kind']].runs in ('auto', 'typed'))
    return f'The index is {int((world.now - idx["at"]) // 60)} min old and lists about {gb(size)}.'


def resolve(world, verdict, numbers, record):
    """Keep the answers of /wipe yes or no. (answer lines, picked build numbers, last lines). record: as in news."""
    # a process of its own marks numbers as shown before its report was read
    if verdict == 'yes' and os.path.exists(state(world, 'new')):
        said = f'Nothing was done, as this report was not shown yet. Read it, then type that again.\n{take(world, record)}'
        return [], set(), [said]
    idx = index(world)
    rows = picked(world, idx, numbers)[0] if idx else []
    told = book(world)['by']
    picks = {told[key_of(r)] for r in rows}
    asks = {told.get(key_of(r)) for r in idx['asks']} if idx else set()
    others = numbers - picks
    lines = [answer(world, verdict, n) for n in sorted(others & asks)]
    unknown = len(others - asks)
    last = [f'Nothing listed has {unknown} of the numbers.'] if unknown else []
    if verdict == 'no':
        if rows:
            save(world, 'later.json', sorted(set_aside_picks(world) | {key_of(r) for r in rows}))
        lines += [f'{n}. It stays.' for n in sorted(picks)]
    return lines, picks, last


def respond(world, verdict, numbers, record=lambda done: done()):
    """/wipe yes and /wipe no: keep the answers, and delete the picked build folders. record: as in news."""
    if 'builds' in numbers:   # it could reach folders whose line was never printed
        return '`builds` is off, so nothing was changed. Type the numbers shown.'
    marks = []   # they take the lock, so they run after it
    with locked(world, 'report.lock', wait=True):   # no list is published between the unread check and what it covers
        lines, picks, last = resolve(world, verdict, numbers, marks.append)
    for mark in marks:
        record(mark)
    if verdict == 'yes' and picks:   # outside the lock: the run publishes its report
        last.append(start(world, ['pick'], [' '.join(map(str, sorted(picks)))], record=record))
    if lines:   # the report is never cut, so the answers take what it leaves
        lines = fit([(line, 0) for line in lines], ANSWER - sum(len(text) + 1 for text in last),
                    lambda n, size: f'  and {n} more answered')[0]
    return '\n'.join(lines + last) or 'Nothing shown has that number.'


def typed(hook, record=lambda done: done()):
    """What to tell the user for a typed /wipe command, or None: the prompt is no such command of the user's.
    record: as in news."""
    prompt = hook.get('prompt')
    said = re.fullmatch(r'/wipe(?: (list|status)| (yes|no) (.+))?', prompt.strip()) if isinstance(prompt, str) else None
    if said is None or not users(hook):
        return None
    verb, verdict = said[1], said[2]
    numbers = numbers_in(said[3]) if verdict else set()
    if numbers is None:
        return None
    if burst.unattended() or program_started():
        return '/wipe did not start: this run is unattended.'
    world = World.real() if mac() else None
    if world is None:
        return None
    if verb == 'status':
        return take(world, record)
    if verb == 'list':
        return listing(world, hook=True, record=record)
    if verdict != 'no':
        file = scheduled(world, hook.get('cwd'))
        if file:
            return f'/wipe did not start: {file} names /wipe or cannot be checked, and a schedule can send its text.'
    if verdict:
        return respond(world, verdict, numbers, record)
    line = f'/wipe started. {indexed(world)}'
    return f'{line}\n{start(world, ["run"], [], record=record)}'


def main(argv=None, world=None, stdin=None):
    argv = sys.argv[1:] if argv is None else argv
    verb = argv[0] if argv else ''
    if verb not in ('list', 'status', 'sweep', 'run', 'pick'):
        print('usage: wipe.py list|status')
        return 2
    world = world or World.real()
    if world is None:
        print('wipe does not run here')
        return 0
    if verb == 'sweep':
        sweep(world)
    elif argv == ['list', 'keep'] and claim(world, (stdin or sys.stdin).readline().strip()):   # the typed /wipe list
        with locked(world, wait=True):
            head = drop_unread(world)
            unread = '\n'.join(head) + '\n\n' if head else ''
            marks = []
            publish(world, unread + listing(world, used=len(unread), record=marks.append), marks)
    elif verb == 'list':   # run by hand, by anyone: it only prints
        print(listing(world, record=None))
    elif verb == 'status':
        print(status(world))
    else:
        read = (stdin or sys.stdin).readline
        secret = read().strip()
        said = wipe(world, secret) if verb == 'run' else pick(world, secret, numbers_in(read().strip()) or set())
        if said == UNTYPED:
            print(said, file=sys.stderr)
            return 1
        print(said)
    return 0


if __name__ == '__main__':
    sys.exit(main())
