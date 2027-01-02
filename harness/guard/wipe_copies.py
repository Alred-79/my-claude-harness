"""Spare repo copies made by agents (docs/specs/wipe.md R6): find and check them, so that they can be listed with
their size. Nothing deletes one. No git command here can run code from a copy's config.
"""
import os, re, stat, subprocess

import wipe
from wipe import DAY, Stays

CONFIG = re.compile(r'core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks)'
                    r'|remote\..*\.(url|fetch|pushurl|tagopt|prune|gh-resolved)|branch\..*\.(remote|merge|rebase|description|'
                    r'vscode-merge-base)|user\.(name|email)')


def git(run, gitdir, *args, data=None):
    """One plumbing call with no setting of the machine or the caller. Only a repo's own config is read."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='none',
               GIT_NO_REPLACE_OBJECTS='1', GIT_GRAFT_FILE=os.devnull, GIT_OPTIONAL_LOCKS='0', LC_ALL='C')
    argv = ['git', f'--git-dir={gitdir}', '-c', f'core.hooksPath={os.devnull}', '-c', 'core.fsmonitor=false', *args]
    done = run(argv, env=env, cwd=os.sep, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
    if done.returncode:
        raise Stays(f'not checked: git {args[0]} failed')
    return done.stdout


def lines(ids):
    return ''.join(f'{i}\n' for i in ids).encode()


# --- does it qualify

def in_work(world, path):
    """Whether agents work there: a temp folder, a docs/work folder of home, or anywhere outside home."""
    if not wipe.below(path, world.home) or wipe.under(path, world.temp):
        return True
    parts = path[len(world.home):].casefold().split(os.sep)
    return wipe.TRASH in parts or ('docs', 'work') in zip(parts, parts[1:])


def place(world, path):
    """The root a copy lies under. Stays for a path that is not where agents work."""
    if os.path.realpath(path) == path:
        if wipe.below(path, world.temp):
            if 'scratchpad' in os.path.relpath(path, world.temp).split(os.sep)[:-1]:
                return world.temp
        elif wipe.below(path, world.home):
            for project in world.survey().projects:
                parts = os.path.relpath(path, project).split(os.sep)
                if parts[:2] == ['docs', 'work'] and len(parts) > 3:
                    return world.home
    raise Stays('it is not where agents work')


def tree(path):
    """Every entry of a copy by relative path, parents first, with its lstat. Stays for what no copy may hold."""
    top = os.lstat(path)
    seen = {}

    def into(folder, rel):
        with os.scandir(folder) as entries:
            inside = sorted(entries, key=lambda e: e.name)
        if rel and rel != '.git' and wipe.BARE <= {e.name.casefold() for e in inside}:
            raise Stays('a repo is inside')
        for e in inside:
            at, name = os.path.join(rel, e.name), e.name.casefold()
            s = e.stat(follow_symlinks=False)
            low = at.casefold().split(os.sep)
            if s.st_uid != os.getuid() or s.st_dev != top.st_dev:
                raise Stays('part of it has another owner or volume')
            if wipe.dataless(s):
                raise Stays('it holds a cloud placeholder')
            if not (stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode) or stat.S_ISLNK(s.st_mode)):
                raise Stays('it holds a special file')
            if name == '.wipe-keep':
                raise Stays('a .wipe-keep file is inside')
            if name in wipe.MARKS and at != '.git':
                raise Stays('a repo is inside')
            if low[:2] == ['.git', 'modules']:
                raise Stays('it holds a submodule')
            if low[:2] == ['.git', 'worktrees'] and len(low) > 2:
                raise Stays('it has worktrees')
            if low == ['.git', 'commondir']:
                raise Stays('it is a linked worktree')
            if low[0] == '.git' and stat.S_ISLNK(s.st_mode) and low[1:2] != ['hooks']:
                raise Stays('a part of .git is a link')
            seen[at] = s
            if stat.S_ISDIR(s.st_mode):
                into(e.path, at)
    into(path, '')
    return seen


def config(run, gitdir):
    """The copy's own settings, all of them of kinds that run nothing."""
    file = os.path.join(gitdir, 'config')
    told = git(run, gitdir, 'config', '--file', file, '--null', '--list').decode(errors='surrogateescape')
    pairs = [entry.partition('\n')[::2] for entry in told.split('\0') if entry]
    for key, value in pairs:
        if not CONFIG.fullmatch(key) or key == 'core.bare' and value != 'false':
            raise Stays(f'its config sets {wipe.plain(key)}')
    return pairs


def objects_of(repo):
    """The git folder of a repo with a .git folder or of a bare one, else None."""
    for gitdir in (os.path.join(repo, '.git'), repo):
        if os.path.isdir(os.path.join(gitdir, 'objects')):
            return gitdir
    return None


def read(file):
    """The text of a file of another repo. A cloud placeholder is never read."""
    if wipe.dataless(os.stat(file)):
        raise Stays('a file to read is a cloud placeholder')
    with open(file, errors='surrogateescape') as f:
        return f.read()


def borrows(repo, path):
    """Whether another repo reads its git data from inside path."""
    gitdir = os.path.join(repo, '.git')
    if os.path.isfile(gitdir):
        there = read(gitdir).removeprefix('gitdir:').strip()
        return wipe.under(os.path.realpath(os.path.join(repo, there)), path)
    gitdir = objects_of(repo)
    if not gitdir:
        return False
    objects = os.path.join(gitdir, 'objects')
    try:
        told = read(os.path.join(objects, 'info', 'alternates')).splitlines()
    except FileNotFoundError:
        return False
    return any(wipe.under(os.path.realpath(os.path.join(objects, line)), path)
               for line in told if line and not line.startswith('#'))


def origins(path, pairs):
    """The remotes of the copy that are folders on this Mac."""
    for key, value in pairs:
        if key.startswith('remote.') and key.endswith('url'):
            value = value.removeprefix('file://')
            if value.startswith(('/', './', '../')):
                yield os.path.realpath(os.path.join(path, value))


def local(gitdir):
    """Whether no file git would read for the repo is only in the cloud: also through a link, a gitdir or commondir
    file and alternates."""
    todo, seen = [gitdir], set()
    while todo:
        at = os.path.realpath(todo.pop())
        if at in seen or not os.path.exists(at):
            continue
        seen.add(at)
        s = os.stat(at)
        if wipe.dataless(s):
            return False
        folder, name = os.path.split(at)
        if stat.S_ISDIR(s.st_mode):
            todo += [os.path.join(at, n) for n in os.listdir(at)]
        elif name in ('.git', 'commondir'):
            todo.append(os.path.join(folder, read(at).removeprefix('gitdir:').strip()))
        elif at.endswith(os.path.join(os.sep + 'objects', 'info', 'alternates')):
            objects = os.path.dirname(folder)
            todo += [os.path.join(objects, line) for line in read(at).splitlines() if line and not line.startswith('#')]
    return True


def original(world, path, candidates, commits):
    """A repo outside the places agents work that holds at least one commit of the copy."""
    for repo in dict.fromkeys(candidates):
        gitdir = objects_of(repo)
        if not gitdir or wipe.under(repo, path) or in_work(world, repo) or not local(gitdir):
            continue
        try:
            told = git(world.run, gitdir, 'cat-file', '--batch-check', data=lines(commits))
        except Stays:
            continue
        if any(line.split()[1:2] == [b'commit'] for line in told.splitlines()):
            return repo
    raise Stays('no original elsewhere on this Mac shares its history')


def outer(world, path):
    """Stays when a repo above path tracks it or a file in it, such as a submodule with its own .git."""
    at = path
    while at != os.sep:
        at = os.path.dirname(at)
        gitdir = os.path.join(at, '.git')
        if not os.path.lexists(gitdir):
            continue
        if not local(gitdir):
            raise Stays('an outer repo holds a cloud placeholder')
        if git(world.run, gitdir, f'--work-tree={at}', 'ls-files', '-z', '--',
               ':(icase,literal)' + os.path.relpath(path, at)):
            raise Stays('an outer repo tracks it')


def analyze(world, path):
    """(root, original) of a copy that qualifies and is not in use."""
    root = place(world, path)
    gitdir = os.path.join(path, '.git')
    if os.path.isfile(gitdir):
        raise Stays('it is a linked worktree or keeps its git folder elsewhere')
    if os.path.islink(gitdir) or not os.path.isdir(gitdir):
        raise Stays('it has no .git folder of its own')
    entries = tree(path)
    if world.now - max(s.st_mtime for s in entries.values()) < DAY:
        raise Stays('changed lately')
    pairs = config(world.run, gitdir)
    survey = world.survey()
    if not survey.complete:
        raise Stays('not checked: the walk of the disk was cut short')
    candidates = list(origins(path, pairs)) + survey.repos
    if os.path.lexists(os.path.join(gitdir, 'objects', 'info', 'alternates')):
        raise Stays('it borrows git data from another repo')
    if any(borrows(repo, path) for repo in dict.fromkeys(candidates) if repo != path):
        raise Stays('another repo borrows from it')
    told = git(world.run, gitdir, 'cat-file', '--batch-all-objects', '--batch-check')
    commits = [words[0] for words in map(str.split, told.decode().splitlines()) if words[1] == 'commit']
    found = original(world, path, candidates, commits)
    outer(world, path)
    why = wipe.used(world, path)
    if why:
        raise Stays(why)
    return root, found


def reason(error):
    if isinstance(error, Stays):
        return str(error)
    if isinstance(error, PermissionError):
        return 'not checked: no permission'
    return f'not checked ({type(error).__name__})'


def check(world, item):
    """None when the copy at item.path qualifies now, proven from the path alone."""
    try:
        analyze(world, item.path)
    except Exception as error:   # unknown keeps
        return reason(error)
    return None


def find(world):
    items, kept = [], []
    for path in world.survey().repos:
        if not in_work(world, path) or not wipe.below(path, world.home) and not wipe.below(path, world.temp):
            continue
        try:
            root, found = analyze(world, path)
        except Exception as error:
            kept.append(wipe.Kept(path, wipe.sizeof(world, path), reason(error)))
            continue
        items.append(wipe.Item('copy', path, wipe.sizeof(world, path), 'spare repo copy', root, {'original': found}))
    return items, kept, []
