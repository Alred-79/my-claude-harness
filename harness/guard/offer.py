"""Likely leftovers (docs/specs/cleanup.md): it lists them and tells of them. Nothing here deletes."""
import collections, os, pwd, shlex, stat, time

import awake, burst, cleanup, copies, invariants

BIG = 100_000_000   # for plain folders and caches. A repo copy is listed at any size: nothing else removes it
IDLE = 86400
LIMIT = 20   # seconds after which a list with no end of its own measures no further item
HINTS = 5    # seconds more that the hints of the printed rows get
SEARCH = 0.3   # the part of the time before the hints that the search for repos may take, so that measuring gets the rest
TOP = 20    # rows --list prints
CACHES = (   # (path in the home, what it is)
    (('.npm', '_cacache'), 'the download cache of npm'),
    (('.cache', 'uv'), 'the cache of uv'),
    (('.cache', 'pip'), 'the cache of pip'),
    (('Library', 'Caches', 'pip'), 'the cache of pip'),
    (('Library', 'Caches', 'Homebrew'), 'the download cache of Homebrew'),
    (('Library', 'Caches', 'ms-playwright'), 'the browsers of Playwright'),
    (('Library', 'Caches', 'Yarn'), 'the download cache of Yarn'),
    (('.cargo', 'registry', 'cache'), 'the crate archives of Cargo'),
)
YES = ('When the user says yes to a row, the main chat sends one worker that looks at that one item again (that nothing uses '
       'it or borrows from it, what is only there) and deletes it through the normal guards.')


def real_home():
    return pwd.getpwuid(os.getuid()).pw_dir


def under_test():
    return any(os.environ.get(name) for name in cleanup.TESTS)


def listable(path):
    """Whether this path may be in the list at all."""
    if os.path.realpath(path) != path or not cleanup.printable(path) or '.claude' in path.split(os.sep):
        return False
    own = (cleanup.usage.STATE, os.environ.get('CLAUDE_CONFIG_DIR'))
    return not any(copies.within(path, os.path.realpath(top)) for top in own if top)


def measure(path, dev, plain=False):
    """(bytes, newest change) of this folder of the user, or None: it cannot be read, part of it is on another volume, or
    with `plain` it is or holds a git repo. No file is opened."""
    size, newest, todo = 0, 0, [path]
    try:
        top = os.lstat(path)
        if not cleanup.mine(top) or top.st_dev != dev:
            return None
        while todo:
            at = todo.pop()
            newest = max(newest, os.lstat(at).st_mtime)
            with os.scandir(at) as entries:
                entries = list(entries)
            names = {entry.name for entry in entries}
            if plain and ('.git' in names or {'HEAD', 'objects', 'refs'} <= names):
                return None
            for entry in entries:
                s = os.lstat(entry.path)
                if s.st_dev != dev:
                    return None
                if stat.S_ISDIR(s.st_mode):
                    todo.append(entry.path)
                else:
                    size, newest = size + s.st_size, max(newest, cleanup.changed(s))
    except OSError:
        return None
    return size, newest


def blocked(path):
    """Whether the guard would stop the removal of this folder. It is only asked: nothing is run or written."""
    try:
        ctx = invariants.analyse({'tool_name': 'Bash', 'tool_input': {'command': 'rm -rf ' + shlex.quote(path)},
                                  'cwd': os.path.dirname(path)})
        return bool(ctx.deny or ctx.surface or ctx.own)
    except Exception:
        return True


def children(folder):
    """The folders directly in this one."""
    try:
        with os.scandir(folder) as entries:
            return sorted(entry.path for entry in entries if entry.is_dir(follow_symlinks=False))
    except OSError:
        return []


def around(path):
    """The folders around this path, the nearest first."""
    while path != os.path.dirname(path):
        path = os.path.dirname(path)
        yield path


def within_place(top, dev, repos, known, held):
    """The candidates of one place, the least deep first: its repos and folders. `known` is the repos in small letters,
    `held` how many of them each folder around them holds."""
    found = [(path, dev, None, 0, False) for path in repos if path.startswith(top + os.sep)]
    if top.startswith(cleanup.ROOT + os.sep):
        what = 'a folder in a scratchpad'
        paths = [] if os.path.lexists(os.path.join(top, '.git')) else children(top)
    else:
        what = 'a task folder in docs/work'
        paths = [path for task in children(top) for path in children(task)]
    for path in paths:
        low = path.casefold()   # macOS ignores case
        if low in known or any(at in known for at in around(low)):
            continue   # a repo, or part of one
        count = held[low]
        if count:
            found.append((path, dev, f'holds {count} repo {"copy" if count == 1 else "copies"}', BIG, False))
        else:
            found.append((path, dev, what, BIG, True))
    yield from sorted(found, key=lambda one: one[0].count(os.sep))


def caches():
    home = os.path.expanduser('~')
    if under_test() and home == real_home():
        return   # a test never reads the real caches
    for parts, what in CACHES:
        path = os.path.join(home, *parts)
        if os.path.lexists(path):
            yield path, os.lstat(home).st_dev, what, BIG, False   # a cache may hold checkouts


def candidates(here=None, unsearched=None, deadline=None):
    """(path, device, what it is or None for a repo, size floor, whether it may hold no repo) of all that may be listed:
    docs/work first, then the caches, then the scratchpads, so that a deadline leaves out the small things. With a list
    `unsearched` the search for repos ends at the deadline too: it names the places not searched, and nothing in them is
    given out."""
    try:
        repos = copies.find(here) if unsearched is None else copies.find(here, deadline, unsearched)
    except Exception:
        return   # without the repos no folder can be told from one
    places = [place for place in copies.places(here) if place[0] not in (unsearched or ())]
    known = {path.casefold() for path in repos}
    held = collections.Counter(at for path in known for at in around(path))
    pads = [place for place in places if place[0].startswith(cleanup.ROOT + os.sep)]
    for top, dev in (place for place in places if place not in pads):
        yield from within_place(top, dev, repos, known, held)
    yield from caches()
    for top, dev in pads:
        yield from within_place(top, dev, repos, known, held)


def items(deadline=None, here=None, unsearched=None):
    """([(bytes, path, what or None for a repo, newest change)], biggest first; how many were not measured, because no
    item is started after the deadline). With a list `unsearched` the search for repos gets only SEARCH of that time."""
    if cleanup.ROOT == cleanup.REAL and under_test():
        return [], 0
    found, missed, search_by = [], 0, deadline
    if unsearched is not None:
        now = time.monotonic()
        search_by = now + (deadline - now) * SEARCH
    for path, dev, what, floor, plain in candidates(here, unsearched, search_by):
        if not listable(path):
            continue
        if deadline is not None and time.monotonic() > deadline:
            missed += 1
            continue
        measured = measure(path, dev, plain)
        any_age = what is None or what.startswith('holds ')   # a copy is huge at any age
        if measured and measured[0] >= floor and (any_age or cleanup.clock() - measured[1] >= IDLE):
            found.append((measured[0], path, what, measured[1]))
    return sorted(found, key=lambda one: (-one[0], one[1])), missed


def total(rows, listed):
    """The size of these rows. What lies in a listed folder is counted with that folder only."""
    paths = {one[1] for one in listed}
    return cleanup.human(sum(one[0] for one in rows if not any(at in paths for at in around(one[1]))))


def not_searched(places):
    return f'{len(places)} place{"" if len(places) == 1 else "s"} not searched, out of time.'


def show(end=None):
    """Print the list. After `end` nothing new is started: the search and the sizes stop HINTS seconds before it."""
    if end is None:
        end = time.monotonic() + LIMIT + HINTS
    deadline, unsearched = end - HINTS, []
    found, missed = items(deadline, os.getcwd(), unsearched)   # the notice does not look where it is run from
    for number, (size, path, what, newest) in enumerate(found[:TOP], 1):
        hint = None
        if what is None:
            if time.monotonic() > end:
                what, hint = 'a git repo', 'not checked: out of time'
            else:
                what, hint = copies.hint(path)
        age = max(cleanup.clock() - newest, 0)   # a file may bear a time in the future
        old = f'{int(age // IDLE)} days' if age >= IDLE else f'{int(age // 3600)} hours'
        row = f'{number}. {cleanup.human(size)} | {path} | {what}, unchanged for {old}'
        if hint:
            row += f' | hint: {hint}'
        if blocked(path):
            row += ' | the guard blocks this, remove it yourself'
        print(cleanup.shown(row))
    if found[TOP:]:
        print(f'{len(found[TOP:])} more, {total(found[TOP:], found)} in all')
    late = f'{missed} not measured, out of time. ' if missed else ''
    if unsearched:
        late += f'{not_searched(unsearched)} '
    print(f'{len(found)} listed, {total(found, found)} in all. {late}These are hints, not proof. Nothing was deleted. {YES}')


def notice(deadline=None):
    """Tell of new leftovers, at most once a day."""
    last = awake.load(cleanup.home('offered.json'))
    at, told = last.get('at'), last.get('paths')
    told = set(told) if isinstance(told, list) else set()
    if cleanup.usage.number(at) and cleanup.clock() - at < IDLE:
        return
    unsearched = None if deadline is None else []
    found = [one for one in items(deadline, None, unsearched)[0] if cleanup.clock() - one[3] >= IDLE]
    if all(path in told for _, path, _, _ in found):
        return
    biggest = ', '.join(f'{path} ({cleanup.human(size)})' for size, path, _, _ in found[:3])
    text = (f'{len(found)} folder{"" if len(found) == 1 else "s"}, {total(found, found)} in all, look like leftovers. The biggest: '
            f'{biggest}. Run `python3 {shlex.quote(cleanup.__file__)} --list` to see them all. {YES} Under hands off only name '
            f'it in the wrap-up.')
    if unsearched:
        text += f' {not_searched(unsearched)}'
    with burst.locked(wait=2) as free:
        if not free:
            return   # the next sweep tries again
        burst.write('unsent.json', (burst.read('unsent.json', []) + [f'At {time.strftime("%H:%M")}: {text}'])[-10:])
    os.makedirs(cleanup.home(), exist_ok=True)
    cleanup.keep(cleanup.home('offered.json'), {'at': cleanup.clock(), 'paths': sorted(
        {one[1] for one in found} | {path for path in told if os.path.lexists(path)})})
    burst.notify(text)
