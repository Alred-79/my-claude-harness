#!/usr/bin/env python3
"""The repo copies, for the list only (docs/specs/cleanup.md R13): where they are and a hint about what each holds of its
own. The tool never deletes a copy and a hint is not proof. Also the gate that every git call of the cleanup goes through,
so that reading a repo runs no code of it (R7). Reading a copy writes nothing in it."""
import json, os, re, stat, subprocess, time

import cleanup, project

GIT = 'git'
# What a repo's .git/config may set. With any other key git does not run in it: so no include, fsmonitor, hooksPath,
# sshCommand, credential helper, diff or filter driver, core.worktree, excludesFile, sparse or partial clone.
CONFIG = re.compile(r'core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks)'
                    r'|remote\..*\.(url|fetch|pushurl|tagopt|prune|gh-resolved)|branch\..*\.(remote|merge|rebase|description|'
                    r'vscode-merge-base)|user\.(name|email)')
CACHES = {'.pytest_cache', '.mypy_cache', '.ruff_cache'}
# the copy's own settings and the user's cannot hide a change from git status, and nothing of the copy's is run
SET = ('core.fsmonitor=false', f'core.hooksPath={os.devnull}', 'core.commitGraph=false', 'core.untrackedCache=false',
       'core.trustctime=true', 'core.checkStat=default', 'core.fileMode=true', 'core.symlinks=true', 'core.ignoreStat=false',
       'core.autocrlf=false')
# The git commands that run nothing a repo's config names. Every other one goes through ceiling() first.
NO_CODE = ('config', 'ls-files', 'rev-parse')


def git(at, *args, allow='none', data=None, timeout=60):
    """One git call with no variable of the caller. `at` None runs it in / so that no repo's config counts. `allow` is the one
    transport it may use: `none` stops a lazy fetch also where GIT_NO_LAZY_FETCH is not known (git 2.39)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env.update(GIT_OPTIONAL_LOCKS='0', GIT_TERMINAL_PROMPT='0', GIT_ASKPASS='', GIT_NO_LAZY_FETCH='1', LC_ALL='C',
               GIT_ALLOW_PROTOCOL=allow, GIT_NO_REPLACE_OBJECTS='1', GIT_GRAFT_FILE=os.devnull, GCM_INTERACTIVE='never',
               GIT_SSH_COMMAND='ssh -oBatchMode=yes -oConnectTimeout=10')
    if at and args[0] not in NO_CODE:
        env['GIT_CEILING_DIRECTORIES'] = ceiling(at)
    command = [GIT] + [word for setting in SET for word in ('-c', setting)] + (['-C', at] if at else [])
    return subprocess.run(command + list(args), env=env, cwd='/', input=data or '', capture_output=True, encoding='utf-8',
                          errors='surrogateescape', timeout=timeout)


def out(at, *args, **more):
    done = git(at, *args, **more)
    if done.returncode:
        raise OSError(f'git {args[0]} failed')   # never its text: it can hold an address with a password
    return done.stdout


def settings(file):
    """{key: value} of a config file. git reads it without looking for a repo, so nothing it names runs."""
    return dict(entry.partition('\n')[::2] for entry in out(None, 'config', '--file', file, '--list', '-z').split('\0') if entry)


def ceiling(at):
    """For git that may run what a config names, run in `at`: the folder it must not reach. OSError unless every repo git
    can find there is a real folder with a plain config of CONFIG keys, so it names no filter."""
    level = os.path.realpath(at)

    def has(*names):
        return os.path.lexists(os.path.join(level, *names))
    while True:
        repos = [os.path.join(level, '.git')] if has('.git') else []
        if has('HEAD') and (has('objects') or has('commondir')):   # a bare repo: core.worktree lets it run filters
            repos.append(level)
        if repos:
            break
        if level == os.path.dirname(level):
            raise OSError('there is no repo to check')
        level = os.path.dirname(level)
    for repo in repos:
        file = os.path.join(repo, 'config')
        if (not stat.S_ISDIR(os.lstat(repo).st_mode) or os.path.lexists(os.path.join(repo, 'commondir'))
                or not stat.S_ISREG(os.lstat(file).st_mode) or not all(map(CONFIG.fullmatch, settings(file)))):
            raise OSError('git may run code there')
    top = os.path.dirname(level)
    if ':' in top:   # it would read as two folders
        raise OSError('git cannot be kept to that folder')
    return top


def within(path, top):
    """Whether `path` is `top` or lies under it, in any case of the letters. macOS ignores case, so two spellings can be one
    folder. A match must only ever keep something, never allow a delete."""
    low, above = path.casefold(), top.rstrip(os.sep).casefold()
    if low == above or low.startswith(above + os.sep):
        return True
    try:
        want = os.stat(top)
    except OSError:
        return False
    while True:   # the same folder by another name
        try:
            if os.path.samestat(os.stat(path), want):
                return True
        except OSError:
            pass
        if path == os.path.dirname(path):
            return False
        path = os.path.dirname(path)


def barred(path):
    """Whether this lies where nothing is deleted: under a `.claude` folder, the config dir or the guard state. A scratchpad
    is never meant."""
    if path.startswith(cleanup.ROOT + os.sep):
        return False
    return '.claude' in path.casefold().split(os.sep) or any(
        within(path, os.path.realpath(top)) for top in (cleanup.route.config_dir(), cleanup.usage.STATE))


# --- where the copies are

def known():
    """[(folder, shared git folder)] of the projects the harness knows."""
    try:
        lines = project.read(project.record_file()).splitlines()
    except FileNotFoundError:
        lines = []
    found = []
    for line in lines:
        entry = json.loads(line)
        if not isinstance(entry, str):
            raise ValueError('a project is not recorded as a path')
        common = entry if os.path.basename(entry) == '.git' else os.path.join(entry, '.git')
        found.append((os.path.dirname(entry) if common == entry else entry, common))
    return found + [(top, common) for common, top in project.bindings()]


def places(here=None):
    """[(folder, device)] where copies are looked for: the scratchpads and the docs/work of the known projects and of the
    folder `here`."""
    found = cleanup.scratchpads()
    try:
        dev = os.lstat(cleanup.ROOT).st_dev   # the trash is there, so nothing on another volume can be moved into it
        roots = sorted({root for root, _ in known()})
    except (OSError, ValueError):
        return found
    for root in roots + ([here] if here and here not in roots else []):   # `here` last: it is checked against the others
        work = os.path.join(root, 'docs', 'work')
        if barred(work) or root == here and any(within(work, top) for top, _ in found):   # nothing is looked at twice
            continue
        try:
            steps = [os.lstat(at) for at in (root, os.path.dirname(work), work)]
        except OSError:
            continue
        if os.path.realpath(work) == work and all(cleanup.mine(s) and s.st_dev == dev for s in steps):
            found.append((work, dev))
    return found


def find(here=None, deadline=None, unsearched=None):
    """The repo folders in the places, sorted: never a barred one, never the folder of a known project. What lies inside a
    listed one is not listed. The scratchpads are searched last. At the deadline the search ends, and the places not searched
    to the end are added to `unsearched`: what was found in them is not all."""
    try:
        roots = [os.path.realpath(root) for root, _ in known()]
    except (OSError, ValueError):
        roots = []   # places() then has only the scratchpads
    repos = set()
    tops = sorted((top for top, _ in places(here)), key=lambda top: top.startswith(cleanup.ROOT + os.sep))
    for i, top in enumerate(tops):
        for at, folders, files in os.walk(top):
            if deadline is not None and time.monotonic() > deadline:
                unsearched.extend(tops[i:])
                return sorted(repos)
            if (at != top and '.git' in folders + files and not barred(at)
                    and not any(within(at, root) and within(root, at) for root in roots)):
                repos.add(at)
                folders.clear()
            else:
                folders[:] = [name for name in folders if name != '.git' and (
                    name not in cleanup.KINDS or os.path.lexists(os.path.join(at, name, '.git')))]
    return sorted(repos)


# --- what a copy holds of its own

def rebuildable(path, rel, dev, seen):
    """Whether this untracked or ignored file can be made again."""
    parts = rel.split('/')
    for i, part in enumerate(parts):
        folder = os.path.join(path, *parts[:i + 1])
        if part in cleanup.KINDS and os.path.isdir(folder) and not os.path.islink(folder):
            if folder not in seen:
                seen[folder] = cleanup.proof(folder) and not cleanup.inside(folder, dev).why
            return seen[folder]
    if parts[-1] == '.DS_Store' or CACHES & set(parts[:-1]):
        return True
    if len(parts) > 1 and parts[-2] == '__pycache__' and parts[-1].endswith('.pyc'):
        return os.path.isfile(os.path.join(path, *parts[:-2], parts[-1].split('.')[0] + '.py'))
    return False


def names(found):
    return ', '.join(map(cleanup.shown, found[:3])) + (f' and {len(found) - 3} more' if len(found) > 3 else '')


def _linked_part(dot):
    """Why the .git folder leads somewhere else, or None."""
    def fail(error):
        raise error
    if os.path.lexists(os.path.join(dot, 'commondir')):
        return 'its .git holds commondir'
    for at, folders, files in os.walk(dot, onerror=fail):
        if any(os.path.islink(os.path.join(at, name)) for name in folders + files):
            return 'its .git holds a symlink'
    return None


def _unread(path):
    """Why `git status` must not run or would not see every change, or None."""
    if any(entry.startswith('160000 ') for entry in out(path, 'ls-files', '-s', '-z').split('\0')):
        return 'it has a submodule'
    # a lower case letter is assume unchanged, `S` is skip worktree
    if any(entry[:1].islower() or entry[:1] == 'S' for entry in out(path, 'ls-files', '-v', '-z').split('\0')):
        return 'git was told not to look at some of its files'
    listed = out(path, 'ls-files', '-z')
    said = out(path, 'check-attr', '--stdin', '-z', 'filter', 'ident', 'working-tree-encoding', data=listed).split('\0')
    if any(value not in ('unspecified', 'unset') for value in said[2::3]):
        return 'a filter or encoding changes files before git compares them'
    return None


def _origin_gone(path, url):
    """Whether the origin is a folder on this machine that is not there. Nothing on a network is asked."""
    if url.startswith('file://'):
        url = url[len('file://'):]
    elif '::' in url or re.match(r'[^/]+:', url):
        return False
    return not os.path.exists(os.path.join(path, url))


def _own(path, url):
    """What the copy holds that its origin may not, as a list of words."""
    dev, seen = os.lstat(path).st_dev, {}
    status = out(path, 'status', '--porcelain', '-z', '--no-renames', '--untracked-files=all', '--ignored=traditional',
                 '--ignore-submodules=all')
    files = sum(1 for entry in status.split('\0')
                if entry and not (entry[:2] in ('??', '!!') and rebuildable(path, entry[3:], dev, seen)))
    found = [f'{files} uncommitted files'] if files else []
    if not url:
        found.append('it has no origin')
    else:
        commits = int(out(path, 'rev-list', '--count', '--all', '--not', '--remotes=origin'))
        if commits:
            found.append(f'{commits} commits not in the origin')
        if _origin_gone(path, url):
            found.append('its origin is gone')
    worktrees = os.path.join(path, '.git', 'worktrees')
    if os.path.isdir(worktrees) and os.listdir(worktrees):
        found.append('it has a linked worktree')
    return found


def hint(path):
    """(what, hint) for one folder of find(), in plain words. A hint, not proof."""
    what = 'a git repo'
    dot = os.path.join(path, '.git')

    def not_checked(reason):
        return what, f'not checked: {reason}'
    try:
        if not cleanup.mine(os.lstat(dot)):
            return not_checked('its .git is not a real folder: a worktree, a submodule or a link')
        if linked := _linked_part(dot):
            return not_checked(linked)
        file = os.path.join(dot, 'config')
        try:
            if not stat.S_ISREG(os.lstat(file).st_mode):
                raise OSError('not a plain file')
            config = settings(file)
        except OSError:
            return not_checked('its config cannot be read')
        url = config.get('remote.origin.url')
        if url:   # whatever stands before an @ may be a password
            what = 'a copy of ' + cleanup.shown(re.sub(r'(?<=://).*@|^[^/]*:[^/]*@', '', url))
        for key in config:
            if not CONFIG.fullmatch(key):
                return not_checked(f'its config sets {cleanup.shown(key)}')
        if config.get('core.bare', 'false') != 'false':
            return not_checked('its config says it is a bare repo')
        if unread := _unread(path):
            return not_checked(unread)
        found = _own(path, url)
    except subprocess.TimeoutExpired:
        return not_checked('git did not answer in time')
    except (OSError, ValueError, subprocess.SubprocessError, RecursionError):
        return not_checked('git cannot read it safely')
    return what, ', '.join(found) or 'no uncommitted files, no commits missing from the origin at its last fetch'
