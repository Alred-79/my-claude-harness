#!/usr/bin/env python3
"""PreToolUse hook on Bash: refuses a `git push` to github.com while an outgoing commit's author or committer email is
not a GitHub noreply address, or an annotated tag it sends has such a tagger. Main chat and subagents alike.

The command is read with lock.py's shell parser, following `cd`, `git -C`, subshells, `bash -c` and `eval`. Outgoing
means reachable from what is pushed and from no tracking ref of a github.com remote or of the target. For commits the
same command makes first (`git commit && git push`), the identity git would give them is checked, and the remotes,
config and exports it sets on the way are followed. A push inside a script
or a double-quoted `$(...)` is not seen, nor a tag the same command makes.
It runs git before the user approves the command, in a repo that may be hostile: see git_in.
Fails open: any error allows the call, and an allowed call prints nothing. The refusal never names an email.
"""
import json, os, re, subprocess, sys
from urllib.parse import urlsplit

import lock

NOREPLY = '@users.noreply.github.com'
TIMEOUT = 5  # seconds for one git call
DIR_FLAGS = ('-C', '--git-dir', '--work-tree')  # git's own options that pick the repo
VALUED = ('-o', '--push-option', '--receive-pack', '--exec')  # push options that take the next word
HOSTS = ('github.com', 'ssh.github.com', 'www.github.com')
KEYWORDS = {'if', 'elif', 'while', 'until'}  # lock.PREFIXES has the other shell keywords
MAKES_COMMITS = ('commit', 'merge', 'pull', 'rebase', 'cherry-pick', 'revert', 'am')
SWITCHES = ('checkout', 'switch')
SIMULATED = ('push', *MAKES_COMMITS, 'remote', 'config', *SWITCHES)  # the rest change what a later push or commit sees
MERGE_VALUED = ('-m', '-F', '-s', '-X', '--message', '--file', '--strategy', '--strategy-option')
PICK_VALUED = (*MERGE_VALUED, '--mainline', '--depth')
REBASE_VALUED = (*MERGE_VALUED, '-x', '--exec')
OPEN, CLOSE = '\x01open', '\x01close'  # stand-ins for a subshell's parentheses, which lock.parse drops
# Keys a repo's config could use to run a program, and no bare repo that was only come across.
SAFE = ('core.fsmonitor=false', 'core.sshCommand=false', 'core.hooksPath=/dev/null', 'log.showSignature=false',
        'safe.bareRepository=explicit')
# No lazy fetch from a promisor remote, no transport at all, no prompt, no index write.
QUIET = {'GIT_NO_LAZY_FETCH': '1', 'GIT_ALLOW_PROTOCOL': '', 'GIT_TERMINAL_PROMPT': '0', 'GIT_OPTIONAL_LOCKS': '0'}


def on_github(url):
    try:
        if '://' in url:
            parts = urlsplit(url)
            host, ssh = parts.hostname, parts.scheme == 'ssh'
        else:
            scp = re.match(r'(?:[^/@]+@)?([^/@:]+):', url)
            host, ssh = scp and scp[1], True
        if not host:
            return False
        if host.lower().rstrip('.') in HOSTS:
            return True
        if not ssh or not re.match(r'\w[\w.-]*$', host):
            return False
        r = subprocess.run(['ssh', '-G', host], capture_output=True, text=True, errors='replace', timeout=TIMEOUT,
                           stdin=subprocess.DEVNULL)  # an alias: ssh -G opens no connection, but it does run
        #                                                any `Match exec` in the user's own ssh config
        name = re.search(r'^hostname (.+)$', r.stdout, re.M)
        return r.returncode == 0 and bool(name) and name[1].lower().rstrip('.') in HOSTS
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def unknown(word):
    """The shell would expand it, so its value cannot be read here."""
    return '$' in word or '`' in word


def strip_heredocs(command):
    """lock.strip_heredocs, but the lines under a terminator that never comes are kept: they may be commands."""
    out, ends, held = [], [], []
    for line in command.split('\n'):
        if ends:
            held.append(lock.HEREDOC.sub('', line))
            if line.strip() == ends[0]:
                ends.pop(0)
                held = []
            continue
        out.append(lock.HEREDOC.sub('', line))
        ends = [m.group(1) or m.group(2) or m.group(3) for m in lock.HEREDOC.finditer(line)]
    return '\n'.join(out + held)


def prepare(command):
    """Joins continued lines, marks unquoted parentheses, and moves an unquoted `$(...)` ahead of the command that
    uses it, leaving `$` in its place."""
    text = strip_heredocs(command).replace('\\\n', '')
    out, opened, start, i = [], [], 0, 0  # start: where the current command begins in out
    while i < len(text):
        c, j = text[i], i + 1
        if c in '\'"':
            while j < len(text) and text[j] != c:
                j += 2 if c == '"' and text[j] == '\\' else 1
            j += 1
            out.append(text[i:j])
        elif c == '\\':
            j += 1
            out.append(text[i:j])
        elif c == '#' and (not i or text[i - 1] in ' \t\r\n;&|()<>'):
            j = text.find('\n', i)
            j = len(text) if j < 0 else j
        elif c == '(':
            opened.append((bool(i) and text[i - 1] == '$', start, len(out)))
            out += [' ; ', OPEN, ' ; ']
            start = len(out)
        elif c == ')' and opened:
            substitution, before, at = opened.pop()
            out += [' ; ', CLOSE, ' ; ']
            if substitution:
                inner = out[at:]
                del out[at:]
                out[before:before] = inner
                start = before + len(inner)
            else:
                start = len(out)
        else:
            out.append(';' if c == ')' else c)
            if c in ';&|)\n':
                start = len(out)
        i = j
    return ''.join(out)


def walk(command, here, env):
    """Yields (what, folder, git's options, the words after it, variables set for it) for every `gh repo create --push`
    and SIMULATED git command; returns the folder the command ends in. `env` holds what has been exported."""
    outer, dirs = [], []
    for words, _ in lock.parse(prepare(command)) or []:
        w = list(words)
        if w == [OPEN]:
            outer.append((here, list(dirs), dict(env)))
            continue
        if w == [CLOSE]:
            if outer:
                here, dirs, before = outer.pop()
                env.clear()
                env.update(before)
            continue
        local = {}  # `A=b git ...`
        while w:
            if re.match(r'^[A-Za-z_]\w*=', w[0]):
                key, value = w.pop(0).split('=', 1)
                local[key] = value
            elif w[0] in lock.PREFIXES or w[0] in KEYWORDS:
                w.pop(0)
            elif os.path.basename(w[0]) == 'timeout':
                w.pop(0)
                while w and (w[0].startswith('-') or re.match(r'^[\d.]+[smhd]?$', w[0])):
                    w.pop(0)
            else:
                break
        if not w:
            continue
        name = os.path.basename(w[0])
        if w[0] == 'export':
            env.update(a.split('=', 1) for a in w[1:] if '=' in a)
        elif w[0] == 'popd':
            here = dirs.pop() if dirs else here
        elif w[0] in ('cd', 'pushd'):
            if w[0] == 'pushd':
                dirs.append(here)
            rest = w[2:] if w[1:2] == ['--'] else w[1:]
            to = lock.expand(rest[0] if rest else '~')
            if unknown(to):
                pass  # most often the repo's own root or $PWD: stay
            elif to.startswith('-'):
                here = None  # unknown until an absolute cd
            elif os.path.isabs(to) or here:
                here = os.path.join(here or '', to)
        elif name in ('bash', 'sh', 'zsh'):
            args = iter(w[1:])
            for a in args:
                if a in ('-o', '+o'):
                    next(args, None)
                elif re.match(r'-[A-Za-z]*c[A-Za-z]*$', a):
                    yield from walk(next(args, ''), here, {**env, **local})
                elif not a.startswith('-'):
                    break  # a script file
        elif w[0] == 'eval':
            here = yield from walk(' '.join(w[1:]), here, env)
        elif name == 'git' and here:
            rest, repo = w[1:], []
            while rest and rest[0].startswith('-'):
                flag = rest.pop(0)
                if flag in DIR_FLAGS and rest:
                    value = rest.pop(0)
                    if not unknown(value):
                        repo += [flag, lock.expand(value)]
                elif flag.startswith(('--git-dir=', '--work-tree=')):
                    if not unknown(flag):
                        repo.append(flag)
                elif flag == '-c' and rest:
                    value = rest.pop(0)
                    if re.match(r'(user|author|committer)\.', value, re.I):
                        repo += [flag, value]
                elif flag == '--namespace' and rest:
                    rest.pop(0)
            if rest and rest[0] in SIMULATED:
                yield rest[0], here, repo, rest[1:], {**env, **local}
        elif name == 'gh' and w[1:3] == ['repo', 'create'] and here:
            args, source = iter(w[3:]), None
            for a in args:
                if a in ('-s', '--source'):
                    source = next(args, None)
                elif a.startswith(('--source=', '-s=')):
                    source = a.split('=', 1)[1]
            if source and ('--push' in w or '--push=true' in w):
                folder = here if unknown(source) else os.path.join(here, lock.expand(source))
                yield 'create', folder, [], [], {}
    return here


def read_args(args):
    """(flags, the remote and refspecs) of a push."""
    flags, plain, words = set(), [], iter(args)
    for a in words:
        if a == '--':
            plain += words
        elif a == '--repo':
            flags.add('--repo=' + next(words, ''))
        elif a in VALUED:
            next(words, None)
        elif a.startswith('--'):
            flags.add(a)
        elif a.startswith('-') and len(a) > 1:
            for i, c in enumerate(a[1:], 1):
                if c == 'o':  # -o takes the rest of the word, or the next one
                    if i == len(a) - 1:
                        next(words, None)
                    break
                flags.add('-' + c)
        else:
            plain.append(a)
    return flags, plain


def plain_args(args, valued=()):
    """The words that are neither flags nor the value of one."""
    plain, words = [], iter(args)
    for a in words:
        if a in valued:
            next(words, None)
        elif not a.startswith('-'):
            plain.append(a)
    return plain


def author_of(args):
    """The email in `git commit --author`, or None when there is none to read."""
    author, words = '', iter(args)
    for a in words:
        if a == '--author':
            author = next(words, '')
        elif a.startswith('--author='):
            author = a[9:]
        elif a in ('-m', '-F', '-C', '-c', '--message', '--file'):
            next(words, None)
    email = re.search(r'<([^<>]*)>', author)
    return email and email[1]


def remote_change(args):
    """(name, 'url' or 'pushurl', url) for `git remote add` and `set-url`, else None."""
    if args[:1] == ['add']:
        plain, key = plain_args(args[1:], ('-t', '-m')), 'url'
    elif args[:1] == ['set-url'] and '--delete' not in args:
        plain, key = plain_args(args[1:]), 'pushurl' if '--push' in args else 'url'
    else:
        return None
    return (plain[0], key, plain[1]) if len(plain) > 1 else None


def email_set(args):
    """(is --global, the email) for a `git config` that sets user.email, else None."""
    args = args[1:] if args[:1] == ['set'] else args
    flags = {a for a in args if a.startswith('-')}
    plain = [a for a in args if not a.startswith('-')]
    if flags - {'--local', '--global', '--replace-all', '--add'} or len(plain) != 2 or plain[0].lower() != 'user.email':
        return None
    return '--global' in flags, plain[1]


def repo_env(env):
    """The variables among `env` that pick the repo git reads."""
    return {k: lock.expand(env[k]) for k in ('GIT_DIR', 'GIT_WORK_TREE') if k in env and not unknown(env[k])}


def is_bare(folder):
    """Whether `folder` is itself a bare repo, not a work tree or a folder that only has the same names in it."""
    dot = os.path.join(folder, '.git')
    if os.path.isfile(dot) or os.path.exists(os.path.join(dot, 'HEAD')):
        return False
    if not all(os.path.isdir(os.path.join(folder, name)) for name in ('objects', 'refs')):
        return False
    head = os.path.join(folder, 'HEAD')
    if not os.path.isfile(head):
        return False
    with open(head, errors='replace') as f:
        return bool(re.match(r'ref:|([0-9a-f]{40}|[0-9a-f]{64})\s*$', f.read(100)))


def git_in(folder, repo, extra=None):
    """The one way git is run. A bare repo must be named (safe.bareRepository), so one the command is in gets
    --git-dir."""
    env = dict(os.environ, **QUIET, **(extra or {}))
    at = folder
    for flag, value in zip(repo, repo[1:]):
        if flag == '-C':
            at = os.path.join(at, value)
    if not env.get('GIT_DIR') and not any(a.startswith('--git-dir') for a in repo) and is_bare(at):
        repo = [*repo, '--git-dir', os.path.abspath(at)]
    options = [word for setting in SAFE for word in ('-c', setting)]

    def git(*a):
        try:
            r = subprocess.run(['git', *options, *repo, *a], cwd=folder, capture_output=True, text=True, errors='replace',
                               timeout=TIMEOUT, stdin=subprocess.DEVNULL, env=env)
        except (OSError, ValueError):   # a NUL byte or an over long word: git cannot be run with it, as a failed git
            return ''
        return r.stdout.strip() if r.returncode == 0 else ''
    return git


def bad_email(email):
    return not email.lower().endswith(NOREPLY)


def urls_of(git, remote):
    urls = [u for key in ('url', 'pushurl') for u in git('config', '--get-all', f'remote.{remote}.{key}').split('\n')]
    return urls + git('remote', 'get-url', '--push', '--all', remote).split('\n')  # with insteadOf applied


def fetches_github(git, remote):
    """Whether the remote's tracking refs mirror a github.com repo."""
    urls = git('remote', 'get-url', '--all', remote).split('\n') + [git('config', f'remote.{remote}.url')]
    return any(on_github(u) for u in urls)


def switched(git, sub, args, head, created):
    """HEAD as (commit, branch or '') after `git checkout` or `git switch`; `head` unchanged when the command restores
    files or its target cannot be read. Branches it makes are added to `created` as {name: commit}."""
    if '--' in args and args[-1] != '--':
        return head
    makes = ('-b', '-B') if sub == 'checkout' else ('-c', '-C', '--create', '--force-create')
    new, plain, words = '', [], iter(args)
    for a in words:
        if a in makes:
            new = next(words, '')
        elif not a.startswith('-'):
            plain.append(a)
    if len(plain) > 1 or not (plain or new):
        return head
    target = plain[0] if plain else 'HEAD'
    if head and target == 'HEAD':
        sha = head[0]
    else:
        sha = git('rev-parse', '--verify', '-q', '--end-of-options', target + '^{commit}')
    branch = target if target in created or git('rev-parse', '--verify', '-q', 'refs/heads/' + target) else ''
    sha = created.get(target, sha)
    if not sha:  # a branch only a remote has: git makes the local one
        found = [s for s in (git('rev-parse', '--verify', '-q', f'refs/remotes/{r}/{target}')
                             for r in git('remote').split()) if s]
        if len(found) != 1:
            return head
        sha, branch = found[0], target
        created[target] = sha
    if new:
        created[new], branch = sha, new
    return sha, branch


def matching(git, remote, created):
    """The local branches that have a branch of the same name on `remote`, as the commit the command leaves each one at."""
    def names(prefix):
        return {r[len(prefix):] for r in git('for-each-ref', '--format=%(refname)', prefix).split('\n') if r}
    both = (names('refs/heads/') | set(created)) & names(f'refs/remotes/{remote}/')
    return [created.get(n, 'refs/heads/' + n) for n in sorted(both)]


def commit_tips(git, args, changed, head, created):
    """What `git push <args>` sends, as (tips, tracking refs to leave out, tag patterns, commits whose tags follow),
    or None when nothing goes to github.com.
    `changed` holds the remote URLs the same command sets first, as {name: {'url' or 'pushurl': url}}; `head` and
    `created` are what it checks out first (see switched)."""
    flags, plain = read_args(args)
    if flags & {'-n', '--dry-run', '-d', '--delete'}:
        return None
    branch = head[1] if head else git('symbolic-ref', '-q', '--short', 'HEAD')
    remotes = git('remote').split()
    remotes += [r for r in changed if r not in remotes]
    named = plain[0] if plain else next((f[7:] for f in flags if f.startswith('--repo=')), '')
    remote = (named or git('config', f'branch.{branch}.pushRemote') or git('config', 'remote.pushDefault')
              or git('config', f'branch.{branch}.remote'))
    if not remote:
        remote = remotes[0] if len(remotes) == 1 else 'origin'
    def urls_after(r):
        new = changed.get(r)
        if not new:
            return urls_of(git, r)
        url = new.get('url') or git('config', f'remote.{r}.url')
        old = git('config', '--get-all', f'remote.{r}.pushurl').split('\n')
        return [url, *([new['pushurl']] if 'pushurl' in new else old)]

    if remote in remotes:
        urls, known = urls_after(remote), None if remote in changed else remote  # its refs mirror the old URL
    elif unknown(remote) and re.search(r'(^|[/@.])github\.com[:/]', remote):
        urls, known = ['https://github.com/'], None
    elif unknown(remote) or not re.search(r'[:/]|^\.\.?$', remote):  # neither a remote nor a URL: any of them
        urls, known = [u for r in remotes for u in urls_after(r)], None
    else:  # a URL given in place of a name
        urls = [remote]
        known = next((r for r in remotes if git('config', f'remote.{r}.url') == remote), None)
    if not any(on_github(u) for u in urls):
        return None

    tips, tags, refspecs = [], set(), plain[1:]
    mirror = '--mirror' in flags or git('config', '--bool', f'remote.{remote}.mirror') == 'true'
    if mirror:
        tips.append('--all')  # every ref
    elif flags & {'--all', '--branches'}:
        tips.append('--branches')
    if '--tags' in flags:
        tips.append('--tags')
    if mirror or '--tags' in flags:
        tags.add('refs/tags')
    if not tips and not refspecs:
        refspecs = [s for s in git('config', '--get-all', f'remote.{remote}.push').split('\n') if s]
        refspecs = refspecs or [':' if git('config', 'push.default') == 'matching' else 'HEAD']
    words = iter(refspecs)
    for spec in words:
        if spec == 'tag':
            spec = 'refs/tags/' + next(words, '')
        if spec.lstrip('+') == ':':  # the branches both sides have
            if known:
                tips += matching(git, known, created)
            else:  # no tracking refs say what the other side has
                tips.append('--branches')
            continue
        src = spec.lstrip('+').split(':')[0]  # empty for a delete
        if not src or src.startswith('^'):
            continue
        if '*' in src:
            tips.append('--glob=' + src)
            prefix = src.split('*')[0]
            if prefix.startswith('refs/tags/'):
                tags.add(prefix.rsplit('/', 1)[0])
            elif 'refs/tags/'.startswith(prefix):  # a broader glob takes in the tags too
                tags.add('refs/tags')
            continue
        if head:
            src = re.sub(r'^(HEAD|@)(?=$|[~^])', head[0], src)
        if not unknown(spec):
            ref = git('rev-parse', '--symbolic-full-name', '--verify', '-q', '--end-of-options', src)
            if ref.startswith('refs/tags/'):
                tags.add(ref)
        sha = created.get(src) or (not unknown(spec)
                                   and git('rev-parse', '--verify', '-q', '--end-of-options', src + '^{commit}'))
        tips.append(sha or (head[0] if head else git('rev-parse', '--verify', '-q', 'HEAD^{commit}')))  # likely HEAD
    followed = []
    if '--no-follow-tags' not in flags and ('--follow-tags' in flags
                                            or git('config', '--bool', 'push.followTags') == 'true'):
        followed = [t for t in tips if t and not t.startswith('--')]
        if any(t.startswith('--') for t in tips):
            tags.add('refs/tags')
    exclude = [r for r in remotes if r == known or fetches_github(git, r)]
    if not exclude and known is None:
        exclude = [r for r in remotes if r not in changed and any(on_github(u) for u in urls_of(git, r))]
    return [t for t in tips if t], [f'--remotes={r}' for r in exclude], tags, followed


def bad_tags(git, patterns, followed):
    """The annotated tags with a bad tagger email, among those matching `patterns` and those reachable from the
    `followed` commits."""
    form, lines = '--format=%(refname)%09%(taggeremail:trim)', []
    asks = [sorted(patterns)] if patterns else []
    if followed:
        asks.append([*[f'--merged={c}' for c in followed], 'refs/tags'])
    for ask in asks:
        try:
            lines += git('for-each-ref', form, *ask).split('\n')
        except (OSError, ValueError, subprocess.SubprocessError):
            pass  # what the other call finds still counts
    found = (line.partition('\t') for line in lines)  # a lightweight tag has no tagger
    return {ref for ref, _, email in found if email and bad_email(email)}


def common_dir(git):
    return git('rev-parse', '--path-format=absolute', '--git-common-dir')


def added_refs(git, folder, sub, args):
    """(commits a merge, rebase or pull brings in, object folders of other local repos that hold some of them)."""
    found, stores = [], []
    if sub == 'merge' and '--squash' not in args:
        found = plain_args(args, MERGE_VALUED)
    elif sub == 'rebase':
        onto = [b for a, b in zip(args, args[1:]) if a == '--onto'] + [a[7:] for a in args if a.startswith('--onto=')]
        found = onto[:1] or ([] if '--root' in args else plain_args(args, REBASE_VALUED)[:1])
    elif sub == 'pull' and '--squash' not in args:
        source, *specs = plain_args(args, PICK_VALUED) or ['']
        specs = [s.lstrip('+').split(':')[0] for s in specs]
        path = os.path.join(folder, lock.expand(source))
        if source in git('remote').split():
            found = [f'refs/remotes/{source}/{s}' for s in specs]
        elif specs and os.path.isdir(path):
            there = git_in(path, [])
            found = [there('rev-parse', '--verify', '-q', '--end-of-options', s + '^{commit}') for s in specs]
            stores = [there('rev-parse', '--path-format=absolute', '--git-path', 'objects')]
    return found, stores


def outgoing(what, folder, repo, args, made, env):
    """The commits and tags with a bad email that this push would send to github.com. `made` holds the SIMULATED commands that
    run before it."""
    git = git_in(folder, repo, repo_env(env))
    here = made and common_dir(git)
    changed = {}
    for sub, sub_folder, sub_repo, sub_args, sub_env in made:
        try:
            new = sub == 'remote' and remote_change(sub_args)
            if new and here and os.path.isdir(sub_folder) and common_dir(git_in(sub_folder, sub_repo, repo_env(sub_env))) == here:
                changed.setdefault(new[0], {})[new[1]] = new[2]
        except (OSError, ValueError, subprocess.SubprocessError):
            continue   # this step cannot be read; the push is still checked
    bad, added = set(), []
    head, created = None, {}  # what the command checks out before the push

    configured, stores = {}, []  # {is --global: user.email set by this command}
    for sub, sub_folder, sub_repo, sub_args, sub_env in made:
        try:
            setting = sub == 'config' and email_set(sub_args)
            if setting and setting[0]:
                configured[True] = setting[1]
            there = git_in(sub_folder, sub_repo, repo_env(sub_env))
            if not here or common_dir(there) != here:
                continue
            if setting and not setting[0]:
                configured[False] = setting[1]
            if sub in SWITCHES and there('rev-parse', '--absolute-git-dir') == git('rev-parse', '--absolute-git-dir'):
                head = switched(there, sub, sub_args, head, created)
            if sub not in MAKES_COMMITS:
                continue
            no_commit = sub == 'cherry-pick' and ('-n' in sub_args or '--no-commit' in sub_args)
            if no_commit:
                continue
            if sub == 'cherry-pick':  # the picked commits keep their authors and nothing under them comes along
                for ref in plain_args(sub_args, PICK_VALUED):
                    log = git('log', '--no-walk', '--no-show-signature', '--format=%H%x09%ae',
                              '--end-of-options', ref, '--')
                    bad.update(sha for sha, *emails in (l.split('\t') for l in log.split('\n') if l)
                               if any(bad_email(e) for e in emails))
            if not (sub in ('merge', 'pull') and '--squash' in sub_args):  # a squash makes no commit itself
                email = configured.get(False)
                if email is None and True in configured and not there('config', '--local', '--get', 'user.email'):
                    email = configured[True]
                if email is not None:
                    there = git_in(sub_folder, ['-c', f'user.email={email}', *sub_repo], repo_env(sub_env))
                for role in ('COMMITTER',) if sub == 'cherry-pick' else ('AUTHOR', 'COMMITTER'):
                    value = author_of(sub_args) if role == 'AUTHOR' and sub == 'commit' else None
                    if value is None:
                        value = sub_env.get(f'GIT_{role}_EMAIL')
                    if value is None:
                        ident = re.search(r'<([^<>]*)>', there('var', f'GIT_{role}_IDENT'))
                        value = ident and ident[1]
                    if value is not None and not unknown(value) and bad_email(value):
                        bad.add('next ' + here)  # not made yet: counts once per repo
            refs, objects = added_refs(git, sub_folder, sub, sub_args)
            stores += objects
            for ref in refs:  # one at a time: one that does not resolve is skipped
                sha = ref
                if not objects:
                    sha = git('rev-parse', '--verify', '-q', '--end-of-options', ref + '^{commit}')
                if sha:
                    added.append(sha)
        except (OSError, ValueError, subprocess.SubprocessError):
            continue

    if what == 'create':  # a new github repo gets all of HEAD that github does not have yet
        tip = head[0] if head else git('rev-parse', '--verify', '-q', 'HEAD^{commit}')
        public = [f'--remotes={r}' for r in git('remote').split() if fetches_github(git, r)]
        found = ([tip] if tip else []), public, set(), []
    else:
        found = commit_tips(git, args, changed, head, created)
    if found is None:
        return set()
    tips, exclude, tags, followed = found
    tips += added

    if tips:
        if stores:  # commits pulled from another local repo are read from its objects
            git = git_in(folder, repo, {**repo_env(env), 'GIT_ALTERNATE_OBJECT_DIRECTORIES': os.pathsep.join(stores)})
        log = git('log', '--no-show-signature', '--format=%H%x09%ae%x09%ce', *tips,
                  *(['--not', *exclude] if exclude else []), '--')
        for line in log.split('\n') if log else []:
            sha, *emails = line.split('\t')
            if any(bad_email(e) for e in emails):
                bad.add(sha)
    try:
        bad |= bad_tags(git, tags, followed)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass  # the bad commits found above still count
    return bad


def decide(hook):
    if hook.get('hook_event_name') != 'PreToolUse' or hook.get('tool_name') != 'Bash':
        return None
    command = (hook.get('tool_input') or {}).get('command')
    if not isinstance(command, str) or 'push' not in command:
        return None
    bad, made = set(), []
    command = lock.as_written(command)
    for what, folder, repo, args, env in walk(command, hook.get('cwd') or os.getcwd(), {}):
        if what not in ('push', 'create'):
            made.append((what, folder, repo, args, env))
            continue
        try:
            bad |= outgoing(what, folder, repo, args, made, env)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass  # this one cannot be read; the others still count
    if not bad:
        return None
    tags = sum(b.startswith('refs/tags/') for b in bad)
    counts = [(len(bad) - tags, 'commit'), (tags, 'tag')]
    what = ' and '.join(f'{n} outgoing {kind}{"s" * (n > 1)}' for n, kind in counts if n)
    retag = 'Recreate a refused tag with `git tag -f -a <tag> <tag>^{}`. ' if tags else ''
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny', 'permissionDecisionReason': (
        f'Push guard: {what} {"carries" if len(bad) == 1 else "carry"} an email that is not a GitHub noreply address. '
        'Set `git config --global user.email` to your noreply address (GitHub Settings, Emails), then rewrite the '
        "unpushed commits, for example `git rebase <upstream> --exec 'git commit --amend --no-edit --reset-author'`, "
        'and push again. For a branch never pushed use `--root` in place of `<upstream>`. Run the rewrite and the push '
        f"as separate commands. {retag}A repo-level user.email overrides the global one. If a commit is someone else's, "
        'ask the user instead.')}}


def main():
    try:
        out = decide(json.load(sys.stdin))
        if out:
            print(json.dumps(out))
    except Exception:
        pass


if __name__ == '__main__':
    main()
