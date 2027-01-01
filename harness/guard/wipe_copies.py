"""R9 of docs/specs/wipe.md: the large repo copies under the scratchpads and docs/work folders are listed with their size.
None is ever an item. Nothing here deletes, moves or writes, and no program is run."""
import glob, os

import cleanup, wipe_finds

LARGE = 100 * 10**6   # bytes on disk from which a copy is worth a line
LATE = 'not checked in time'


def find(world):
    """([], kept): no item, and a line for every large repo copy."""
    from wipe import Kept, repo
    until = getattr(world, 'until', lambda phase: None)('copy')
    kept, seen = [], set()
    try:
        todo = [(top, top) for top in _tops(world)]
        while todo:
            at, top = todo.pop()
            if at in seen:
                continue
            seen.add(at)
            wipe_finds.in_time(until)
            try:
                with os.scandir(at) as entries:
                    entries = list(entries)
            except OSError:
                continue
            if at != top and repo([e.name for e in entries]):
                size = wipe_finds.measure(at, until=until)[0]
                if size >= LARGE:
                    kept.append(Kept(at, size, 'a repo copy, /wipe deletes none'))
                continue
            todo += [(e.path, top) for e in entries
                     if e.is_dir(follow_symlinks=False) and e.name.casefold() != '.git'
                     and (e.name not in cleanup.KINDS or os.path.lexists(os.path.join(e.path, '.git')))]
    except cleanup.Late:
        kept.append(Kept(world.temp, 0, LATE))
    return [], kept


def _tops(world):
    """The scratchpads of the temp folder and the docs/work of the projects."""
    pads = glob.glob(os.path.join(glob.escape(world.temp), '*', '*', 'scratchpad'))
    found = [pad for pad in sorted(pads) if wipe_finds.real(pad, world.temp)]
    for root in sorted({*world.projects, *([world.here] if world.here else [])}):
        root = os.path.realpath(root)
        work = os.path.join(root, 'docs', 'work')
        if wipe_finds.real(work, root):
            found.append(work)
    return found
