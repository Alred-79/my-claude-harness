"""The core of /wipe: what only a typed prompt starts, the one way anything gets deleted, and the report.

`wipe_finds` and `wipe_copies` say what may go. Nothing here trusts them: every delete goes through `gone()`, which
takes only a thing in the temp root, checks what is in it and that it did not change, and logs it first. No clean
command of a tool is ever run. Spec: docs/specs/wipe.md."""
import sys

if __name__ == '__main__':
    sys.dont_write_bytecode = True   # `wipe.py list` writes nothing outside the guard state

import collections, contextlib, fcntl, hashlib, importlib, json, os, re, secrets, shlex, shutil, stat, subprocess, time

import burst, cleanup, guard, route, usage

Item = collections.namedtuple('Item', 'kind path size why still command', defaults=(None,))
Kept = collections.namedtuple('Kept', 'path size why')

FINDERS = ('wipe_finds', 'wipe_copies')
VERBS = {'/wipe': 'run', '/wipe list': 'show', '/wipe status': 'status'}
CHILD = [sys.executable, os.path.abspath(__file__)]
WAIT = 8          # seconds the hook waits; it has 15 in all
TOKEN_LIFE = 60   # seconds
STDIN = ('CHR', 'PIPE', 'unix')   # a terminal or an editor's pipe, as lsof names them; a file or a fifo is fed by a program
# seconds after the start of the search by which each part of it has ended. What it did not reach stays
PHASES = {'cache': 25, 'walk': 30, 'install': 55, 'temp': 85, 'copy': 95}
DELETING = 240    # seconds after which no further thing is deleted
LATE = 'not checked in time'
SHOWN = 8         # lines of kept things in a report
TOP = 10          # items a list report names
LARGE = 100_000_000   # bytes from which a kept thing is written to the plan file
NOT_DELETED = '/wipe does not delete this kind'
LISTED = 'Caches and project installs are only listed. /wipe does not delete them.'
LOCKED = 3        # the exit code of a wipe or list that found another one running
RUNNING = 'A wipe or list is already running. /wipe status says which.'
UNTYPED = 'only a typed /wipe deletes'
OFFER = (f'For things that cannot be rebuilt, ask the chat to run `python3 {shlex.quote(cleanup.__file__)} --list`. '
         'It lists likely leftovers, and one is deleted only after you say yes to its row.')

# folder names nothing is deleted under, compared without case since the Mac's disk ignores it
NAMES = ('backups', '.claude')
PLACES = NAMES + ('.claude.json', '.ssh', '.aws', '.gnupg', '.config', '.docker', '.ollama', '.lmstudio', '.m2', 'huggingface')
# places below home; nothing in them goes, and nothing that holds them
HOME_PLACES = tuple(tuple(p.casefold().split('/')) for p in (
    'Library/CloudStorage', 'Library/Mobile Documents', 'Library/Application Support', 'Library/Containers',
    'Library/Group Containers', 'Library/Keychains', 'Library/Safari', 'Library/Mail', 'Library/Messages', 'Pictures',
    'Movies', 'Music', '.cache/torch', '.cache/clip'))
CLOUD = ('onedrive', 'dropbox', 'google drive')   # what their folders directly in home start with
REPOS = ('.git', '.hg', '.jj', '.svn', '.bzr')   # what marks a folder as a repo


def mac():
    return sys.platform == 'darwin'


def crontab():
    """The user's crontab, '' when there is none, None when it cannot be read."""
    try:
        done = subprocess.run(['crontab', '-l'], capture_output=True, text=True, timeout=10)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if done.returncode == 0:
        return done.stdout
    return '' if 'no crontab' in done.stderr else None


def known_projects():
    """The folders the harness has on record."""
    found = []
    with contextlib.suppress(OSError), open(os.path.join(usage.STATE, 'projects'), encoding='utf-8') as f:
        for line in f:
            with contextlib.suppress(ValueError):
                folder = json.loads(line)
                if isinstance(folder, str) and os.path.isabs(folder):
                    if os.path.basename(folder) == '.git':   # project.identity records a repo by its git folder
                        folder = os.path.dirname(folder)
                    if os.path.isdir(folder):
                        found.append(folder)
    return tuple(dict.fromkeys(found))


class World:
    """Everything a run may look at. Tests give their own."""

    def __init__(self, home, temp, state, config, temps, projects, here, run, crontab, now):
        self.home, self.temp, self.state, self.config = home, temp, state, config
        self.temps, self.projects, self.here = temps, projects, here
        self.run, self.crontab, self.now = run, crontab, now
        self.start = None

    def until(self, phase):
        """The monotonic time by which this part of the search has to end, or None: no search runs."""
        return None if self.start is None else self.start + PHASES[phase]

    @classmethod
    def real(cls, here=None):
        """This Mac's folders, or None: not a Mac, or a test."""
        if not mac() or any(os.environ.get(name) for name in cleanup.TESTS):
            return None
        return cls(os.path.realpath(os.path.expanduser('~')), cleanup.ROOT, usage.STATE, route.config_dir(), cleanup.TEMP,
                   known_projects(), here if here and os.path.isabs(here) else None, subprocess.run, crontab, time.time())


# --- what may go

def within(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def root_of(world, path):
    """The root of the run that `path` is strictly inside, or None."""
    for root in (world.temp, world.home):
        if path != root and within(path, root):
            return root
    return None


def synced(world, name):
    """Whether iCloud syncs `~/Documents` or `~/Desktop`. When that cannot be told, it does."""
    try:
        os.stat(os.path.join(world.home, 'Library', 'Mobile Documents', 'com~apple~CloudDocs', name))
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def refused(world, kind, path):
    """Why this path may not go whatever a finder says, or None. Reads names only, and for `.wipe-keep`."""
    if not os.path.isabs(path) or os.path.normpath(path) != path:
        return 'it is not inside a folder this run cleans'
    root = root_of(world, path)
    if root is None:
        return 'it is not inside a folder this run cleans'
    parts = os.path.relpath(path, root).split(os.sep)
    low = tuple(p.casefold() for p in parts)
    if set(low) & set(PLACES):
        return 'it is in a folder that is never cleaned'
    if root == world.home:
        if any(low[:len(place)] == place or place[:len(low)] == low for place in HOME_PLACES):
            return 'it is in a folder that is never cleaned, or holds one'
        if low[0].startswith(CLOUD):
            return 'it is synced to a cloud'
        if low[0] in ('documents', 'desktop') and synced(world, low[0].title()):
            return 'it is synced to a cloud'
        if len(parts) == 1 and not parts[0].startswith('.'):
            return 'it is a folder directly in the home folder'
    for ours in (world.state, world.config):
        if within(path, ours) or within(ours, path):
            return 'it is or holds the guard state or the config folder'
    fits = {'cache': root == world.home,
            'install': root == world.home and parts[-1] in cleanup.KINDS,
            'temp': root == world.temp and len(parts) > 1}
    if not fits.get(kind):
        return f'it is not where a thing of kind {kind} lies'
    above = path
    while above != os.path.dirname(above):
        above = os.path.dirname(above)
        if os.path.lexists(os.path.join(above, '.wipe-keep')):
            return 'a .wipe-keep file keeps it'
    return None


class Stays(Exception):
    pass


def reach(root, path):
    """(descriptor of `root`, of the folder that holds `path`), walked down without following a symlink."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    top = at = os.open(root, flags)
    try:
        dev = os.fstat(top).st_dev
        for name in os.path.relpath(path, root).split(os.sep)[:-1]:
            below = os.open(name, flags, dir_fd=at)
            if at != top:
                os.close(at)
            at = below
            s = os.fstat(at)
            if not cleanup.mine(s) or s.st_dev != dev:
                raise Stays('a folder on the way is not yours or is on another volume')
    except (OSError, Stays):
        for fd in {top, at}:
            os.close(fd)
        raise
    return top, at


def repo(names):
    """Whether these names in one folder, or the name of a folder, mark a repo: a bare one too."""
    low = {name.casefold() for name in names}
    return bool(low & set(REPOS)) or {'head', 'objects', 'refs'} <= low


def fingerprint(parent, name, dev, temp=False):
    """(every entry with what tells a change, bytes on disk) of `name` in the folder `parent`. Raises Stays when
    something in it may never go, and with `temp` when it holds a repo. No symlink is followed."""
    entries, disk = [], 0

    def no_repo(names):
        if temp and repo(names):
            raise Stays('it holds a repo')

    def add(relative, s):
        nonlocal disk
        if s.st_uid != os.getuid() or s.st_dev != dev:
            raise Stays('something in it is not yours or is on another volume')
        disk += s.st_blocks * 512
        entries.append((relative, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ino))

    def fail(error):
        raise error
    top = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not (stat.S_ISDIR(top.st_mode) or stat.S_ISREG(top.st_mode)):
        raise Stays('it is not a real file or folder')
    add('', top)
    no_repo([name])
    if stat.S_ISDIR(top.st_mode):
        for at, folders, files, fd in os.fwalk(name, dir_fd=parent, onerror=fail):
            no_repo(folders + files)
            for child in folders + files:
                s = os.stat(child, dir_fd=fd, follow_symlinks=False)
                if child.casefold() == '.wipe-keep' or (stat.S_ISDIR(s.st_mode) and child.casefold() in NAMES + cleanup.PRIVATE):
                    raise Stays(f'it holds {cleanup.shown(child)}')
                add(os.path.join(at[len(name):], child), s)   # the same under any name
    return sorted(entries), disk


def look(world, item):
    """(why the item may not go, its fingerprint now)."""
    try:
        # only a temp thing is ever deleted (spec R6-R8); `refused` holds a temp thing to the temp root
        why = refused(world, item.kind, item.path) or (NOT_DELETED if item.kind != 'temp' or item.command else None)
        if why:
            return why, None
        root, parent = reach(root_of(world, item.path), item.path)
        try:
            return None, fingerprint(parent, os.path.basename(item.path), os.fstat(root).st_dev,
                                     root_of(world, item.path) == world.temp)
        finally:
            for fd in {root, parent}:
                os.close(fd)
    except Stays as e:
        return str(e), None
    except OSError:
        return 'it is not there or cannot be reached without a symlink', None
    except Exception as e:   # such as a path that is no text
        return f'it could not be looked at: {type(e).__name__}', None


def scan(world, finders=None):
    """([(item, fingerprint)], the largest first; kept; what went wrong). Changes nothing."""
    found, kept, wrong = [], [], []
    world.start = time.monotonic()
    for find in finders if finders is not None else FINDERS:
        try:
            if isinstance(find, str):
                find = importlib.import_module(find).find
            items, stay = find(world)
        except Exception as e:   # one finder that fails stops no other
            wrong.append(f'A search for things to delete failed: {type(e).__name__}')
            continue
        kept.extend(stay)
        for item in items:
            why, seen = look(world, item)
            if why:
                kept.append(Kept(item.path, item.size, why))
            else:
                found.append((item, seen))
    found.sort(key=lambda pair: -pair[0].size)
    world.start = None
    return found, kept, wrong


# --- the one way anything goes

def log(item, note):
    os.makedirs(cleanup.home(), exist_ok=True)
    cleanup.record(item.path, item.size, note)


def gone(world, item, seen):
    """(why the item stayed or None, bytes removed). Every delete goes through here."""
    try:
        why, now = look(world, item)
        why = why or item.still()
        if why:
            return why, 0
        why, now = look(world, item)   # after still(), which takes its time
        if why:
            return why, 0
        if now[0] != seen[0]:
            return 'it changed since it was looked at', 0
        try:
            log(item, item.why)
        except OSError:
            return 'the log cannot be written', 0
        why, removed = move(world, item, now)
        if why:
            with contextlib.suppress(OSError):   # so that the log names no delete that did not happen
                log(item, 'not deleted: ' + why)
        return why, removed
    except Exception as e:   # one failure stops no other item
        return f'it failed: {type(e).__name__}', 0


def move(world, item, before):
    """Move it into the trash in one step, compare, and remove it there."""
    if not shutil.rmtree.avoids_symlink_attacks:
        return 'the trash cannot be emptied safely by this Python', 0
    root_path, name = root_of(world, item.path), os.path.basename(item.path)
    root, parent = reach(root_path, item.path)
    bin_ = None
    try:
        bin_ = cleanup.trash(root)
        if bin_ is None:
            return f'the trash folder {cleanup.TRASH} is not a private folder of yours', 0
        dev, left = os.fstat(root).st_dev, os.fstat(parent)
        found = os.stat(name, dir_fd=parent, follow_symlinks=False)
        moved = f'{found.st_dev}-{found.st_ino}-{time.time_ns()}'
        held = 'held-' + moved   # empty() never takes this name
        os.rename(name, held, src_dir_fd=parent, dst_dir_fd=bin_)
        try:
            why = None if fingerprint(bin_, held, dev)[0] == before[0] else 'it changed while it was moved'
            if not why:
                os.rename(held, moved, src_dir_fd=bin_, dst_dir_fd=bin_)
        except (OSError, Stays):
            why = 'it could not be checked after the move'
        if why:
            try:
                os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                os.rename(held, name, src_dir_fd=bin_, dst_dir_fd=parent)
                why += ', so it was put back'
            else:
                why += f', and it is kept as {held} in {cleanup.TRASH}'
        with contextlib.suppress(OSError):
            os.utime(parent, ns=(left.st_atime_ns, left.st_mtime_ns))   # what a wipe removes is no change
        if why:
            return why, 0
        discard(root_path, bin_, moved)
        try:
            os.stat(moved, dir_fd=bin_, follow_symlinks=False)
        except FileNotFoundError:
            return None, item.size
        return f'partly deleted, what is left is {moved} in {cleanup.TRASH}', 0
    finally:
        for fd in {bin_, parent, root} - {None}:
            os.close(fd)


def discard(root_path, bin_, name):
    if stat.S_ISDIR(os.stat(name, dir_fd=bin_, follow_symlinks=False).st_mode):
        cleanup.remove(os.path.join(root_path, cleanup.TRASH, name))
    else:
        os.unlink(name, dir_fd=bin_)


def empty(world):
    """Remove what a killed wipe had already moved aside for good. Only in the temp root, as every delete."""
    with contextlib.suppress(OSError):
        root = os.open(world.temp, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY)
        bin_ = None
        try:
            os.stat(cleanup.TRASH, dir_fd=root, follow_symlinks=False)
            bin_ = cleanup.trash(root)
            for name in os.listdir(bin_) if bin_ is not None else ():
                s = os.stat(name, dir_fd=bin_, follow_symlinks=False)
                if name.startswith(f'{s.st_dev}-{s.st_ino}-') and shutil.rmtree.avoids_symlink_attacks:
                    discard(world.temp, bin_, name)
        finally:
            for fd in {bin_, root} - {None}:
                os.close(fd)


# --- the state folder: lock, token, report

def state(world, *name):
    return os.path.join(world.state, 'wipe', *name)


@contextlib.contextmanager
def lock(world, what='wipe'):
    """Yields whether this process is the one wipe or list that runs. The lock file names which."""
    os.makedirs(state(world), exist_ok=True)
    with open(state(world, 'lock'), 'a') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        f.truncate(0)
        f.write(what)
        f.flush()
        yield True


def busy(world):
    """What runs now: 'wipe', 'list' or ''."""
    try:
        with open(state(world, 'lock')) as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return 'list' if f.read() == 'list' else 'wipe'
    except FileNotFoundError:
        return ''
    except OSError:
        return 'wipe'
    return ''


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
        with open(taken) as f:
            made = float(f.read())
        os.unlink(taken)
    except (OSError, ValueError):
        return False
    return -5 <= world.now - made <= TOKEN_LIFE


def save(world, name, text):
    os.makedirs(state(world), exist_ok=True)
    new = state(world, f'{name}.{os.getpid()}')
    with open(new, 'w', errors='replace') as f:
        f.write(text)
    os.replace(new, state(world, name))


def write_report(world, text):
    save(world, 'report', text)


def publish(world, text):
    write_report(world, text)
    with open(state(world, 'new'), 'w'):
        pass


def take(world):
    """The last report, or ''. It counts as shown."""
    try:
        with open(state(world, 'report')) as f:
            text = f.read()
    except OSError:
        return ''
    with contextlib.suppress(OSError):
        os.unlink(state(world, 'new'))
    return text


# --- the report

def free(world):
    s = os.statvfs(world.home)
    return s.f_bavail * s.f_frsize


def named(world, path):
    path = str(path)
    if within(path, world.home):
        path = '~' + path[len(world.home):]
    return cleanup.shown(path)


def per_kind(done, verb):
    return [f'{kind}: {len(sizes)} {verb}, {cleanup.human(sum(sizes))}' for kind, sizes in done.items()]


def left(world, kept):
    if not kept:
        return []
    late = sum(k.why == LATE for k in kept)
    top = sorted(kept, key=lambda k: -k.size)
    lines = ['Left, largest first:']
    lines += [f'  {cleanup.human(k.size)} {named(world, k.path)}: {cleanup.shown(k.why)}' for k in top[:SHOWN]]
    if len(top) > SHOWN:
        lines.append(f'  and {len(top) - SHOWN} more')
    if late:
        lines.append(f'{late} of these were {LATE} and are kept. The next run checks them again.')
    return lines


def plan_file(world, items, kept):
    """Write every item and every large kept thing, a line each."""
    rows = [(i.kind, i.size, i.path, i.why) for i in items]
    rows += [('kept', k.size, k.path, k.why) for k in sorted(kept, key=lambda k: -k.size) if k.size >= LARGE]
    save(world, 'plan', ''.join(
        f'{kind}\t{cleanup.human(size)}\t{named(world, path)}\t{cleanup.shown(why)}\n' for kind, size, path, why in rows))


def plan(world, finders=None):
    """The list report. Deletes nothing and writes only in the guard state."""
    with lock(world, 'list') as mine:
        if not mine:
            return RUNNING
        found, kept, wrong = scan(world, finders)
        items = [item for item, _ in found]
        plan_file(world, items, kept)
        would = collections.defaultdict(list)
        for item in items:
            would[item.kind].append(item.size)
        total = sum(map(sum, would.values()))
        lines = [f'/wipe list. Nothing was deleted. Would remove {cleanup.human(total)} in all.']
        lines += per_kind(would, 'to remove')
        lines += [f'  {cleanup.human(i.size)} {named(world, i.path)}' for i in items[:TOP]]
        lines.append(f'Every item is in {named(world, state(world, "plan"))}.')
        return '\n'.join(lines + left(world, kept) + wrong + [LISTED, OFFER])


def run_wipe(world, finders=None, secret=''):
    """Delete and report. UNTYPED, with nothing deleted, unless secret is the token of a typed /wipe."""
    if not claim(world, secret):   # here and not in main(), so that an import cannot go round it
        return UNTYPED
    with lock(world) as mine:
        if not mine:
            return RUNNING
        write_report(world, 'The last wipe did not finish. The cleanup log names what it was deleting.')
        empty(world)
        before = free(world)
        found, kept, wrong = scan(world, finders)
        done = collections.defaultdict(list)
        stop = time.monotonic() + DELETING
        for item, seen in found:
            why, removed = ('not reached in time', 0) if time.monotonic() > stop else gone(world, item, seen)
            if why:
                kept.append(Kept(item.path, item.size, why))
            else:
                done[item.kind].append(removed)
        lines = [f'/wipe done. Free space {before / 1e9:.1f} GB before, {free(world) / 1e9:.1f} GB after.']
        lines += per_kind(done, 'removed') or ['Nothing was removed.']
        return '\n'.join(lines + left(world, kept) + wrong + [LISTED, OFFER])


# --- the hooks and the command line

def users(hook):
    return not hook.get('agent_id') and not guard.is_report(hook.get('prompt'))


CLAUDE = re.compile(r'^(?:(?:\S*/)?(?:node|bun)\s+)?(?:/(?:(?! -).)*?/|\S*/)?claude(?=\s|$)')   # a path may hold spaces


def claude_stdin():
    """What the nearest claude above this hook reads from, as lsof names the type, or '' when it cannot be told."""
    try:
        table = subprocess.run(['ps', '-axo', 'pid=,ppid=,command='], capture_output=True, text=True, timeout=5).stdout
        rows = {int(r[0]): (int(r[1]), r[2]) for r in (line.split(None, 2) for line in table.splitlines()) if len(r) == 3}
        pid = os.getppid()
        while pid in rows:
            above, command = rows.pop(pid)
            if CLAUDE.match(command):
                out = subprocess.run([cleanup.LSOF, '-a', '-p', str(pid), '-d', '0', '-F', 't'], capture_output=True,
                                     text=True, timeout=5).stdout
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
        with open(file, encoding='utf-8-sig') as f:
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


def typed(hook):
    """What to tell the user for a typed /wipe command, or None: the prompt is no such command of the user's."""
    prompt = hook.get('prompt')
    verb = VERBS.get(prompt.strip()) if isinstance(prompt, str) else None
    if verb is None or not users(hook):
        return None
    if burst.unattended() or program_started():
        return '/wipe did not start: this run is unattended.'
    world = World.real(hook.get('cwd')) if mac() else None
    if world is None:
        return None
    file = scheduled(world, hook.get('cwd')) if verb == 'run' else None
    if file:
        return (f'/wipe did not start: {named(world, file)} names /wipe or cannot be checked, '
                'and a schedule can send its text as a prompt.')
    running = busy(world)
    if running:
        return f'A {running} is still running. /wipe status shows it when it is done.'
    if verb == 'status':
        return take(world) or 'No wipe has run yet.'
    secret = token(world) if verb == 'run' else ''
    os.makedirs(state(world), exist_ok=True)
    with open(state(world, 'error'), 'w') as errors:
        child = subprocess.Popen(CHILD + [verb] + ([world.here] if world.here else []), stdin=subprocess.PIPE,
                                 stdout=subprocess.DEVNULL, stderr=errors, cwd=os.sep, start_new_session=True, text=True)
    child.stdin.write(secret + '\n')
    child.stdin.close()
    try:
        code = child.wait(WAIT)
    except subprocess.TimeoutExpired:
        return '/wipe is still running. The report comes with your next prompt, or type /wipe status.'
    if code == LOCKED:
        return RUNNING
    if code:
        return f'/wipe failed. What it said is in {named(world, state(world, "error"))}.'
    return take(world)


def news(hook):
    """A finished report the user has not seen, once, else ''."""
    if not users(hook):
        return ''
    world = World.real()
    if world is None or not os.path.exists(state(world, 'new')) or burst.unattended():
        return ''
    return take(world)


def main(argv=None, world=None, finders=None, stdin=None):
    argv = sys.argv[1:] if argv is None else argv
    verb = argv[0] if argv else ''
    if verb not in ('list', 'show', 'run'):
        print('usage: wipe.py list')
        return 2
    here = argv[1] if len(argv) > 1 else os.getcwd() if verb == 'list' else None
    world = world or World.real(here)
    if world is None:
        print('wipe does not run here')
        return 0
    if verb == 'run':
        report = run_wipe(world, finders, (stdin or sys.stdin).readline().strip())
    else:
        report = plan(world, finders)
    if report == UNTYPED:
        print(report, file=sys.stderr)
        return 1
    if verb == 'list':
        print(report)
    elif report != RUNNING:
        publish(world, report)
    return LOCKED if report == RUNNING else 0


if __name__ == '__main__':
    sys.exit(main())
