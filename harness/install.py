#!/usr/bin/env python3
"""Install, update or remove the coding harness in a Claude Code config dir.

    ./install.sh                 install or update (safe to run again)
    ./install.sh --uninstall     undo everything this installer did
    options: --config-dir DIR (default $CLAUDE_CONFIG_DIR or ~/.claude), --skip-plugins

What it touches, all recorded in <config>/harness/manifest.json so uninstall can reverse it:
  agents/<name>.md            workers, the orchestrator, and agents nested in this repo's skills
  skills/<name>/              this repo's skills (without their evals) and the copies in skills/third-party/
  harness/                    guard hooks, job queue, skill-card generator, cheap-agent launcher, scheduler template,
                              and rules/ and cards/, which hooks add to sessions and workers
  settings.json               hooks, status line, autoCompactWindow, idleCompaction and skillOverrides merged in, after a backup
  CLAUDE.md                   one marked block: the working rules that sessions and workers both need
  plugins                     third-party plugins from harness/plugins.json, installed from their own sources;
                              a plugin this installer added that the list no longer names is uninstalled. The ones
                              marked "library" are installed switched off: their skills load nowhere by themselves
  harness/skill-library/      copies of the skills of those and some other local plugins, and of the claude.ai synced
                              skills, taken from the local plugin cache when present (never stored in this repo);
                              workers read them by path, so the main chat lists none of them
It never loads the scheduler; the summary says how to.
"""
import argparse, datetime, json, os, re, shlex, shutil, stat, subprocess, sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'harness'))
import menus  # noqa: E402

BEGIN = '<!-- coding-harness:begin (managed by mySkillsPublic install.py; edits inside are replaced) -->'
END = '<!-- coding-harness:end -->'
ABSENT = '__absent__'
MAIN_WINDOW = 433000  # Claude Code compacts about 33,000 below this, so at about 400,000
OLD_WINDOW = 400000  # what versions set that did not record it in the manifest
# The only skills the main chat loads itself (rules/main.md), so the only ones whose description it needs. The rest are
# listed by name only: it names them in a brief and the worker reads them by path. /<name> still runs any of them.
# /quick (or the words "quick question"), /think, /heavy, /override, /agentview, /pause, /unpause, /handsoff, /handson and /wipe are only ever typed by the user, so they need no card. grilling interviews the user (the
# installed loop-me runs it), so no worker gets it either.
MAIN_SKILLS = {'save', 'brainstorming', 'grilling', 'light'}
GUARD_FILES = ['guard.py', 'burst.py', 'route.py', 'context.py', 'project.py', 'wrapup.py', 'autosave.py', 'usage.py', 'statusline.py', 'lock.py', 'pushguard.py', 'agentview.py', 'slowburn.py', 'handoff.py', 'pause.py', 'handslevel.py', 'invariants.py', 'awake.py', 'awake_tool.py', 'reports.py', 'page.py', 'page.html', 'wipe.py', 'wipe_kinds.py', 'wipe_copies.py', 'cleanup.py', 'copies.py', 'cq',
               'tests.py', 'testkit.py',  # the test runner and what the test files share
               *sorted(f for f in os.listdir(os.path.join(REPO, 'harness', 'guard')) if f.startswith('test_') and f.endswith('.py'))]
RULE_FILES = ['shared.md', 'main.md', 'routing.md', 'subagent.md']
# Left by earlier versions: one rules file, the main rules' old name, the orchestrator launcher,
# the skill cards as one file, the old leftover list, the old wipe finds and their tests. The first run refuses a
# harness folder it did not make, so whatever has one of these names there was put there by the installer.
STALE_FILES = ['rules.md', 'rules/orchestrator.md', 'bin/claude-orchestrator', 'skills-index.md',
               *(f'guard/{name}.py' for name in ('offer', 'wipe_finds', 'test_offer', 'test_wipe_finds'))]
# What a hand install under <config>/guard/ ran before this harness (context.py and project.py are new here).
HAND_SCRIPTS = ['guard.py', 'route.py', 'wrapup.py']


def log(msg):
    print(msg, flush=True)


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def write_json(path, data):
    write_text(path, json.dumps(data, indent=2) + '\n')


def write_text(path, text):
    """Written whole or not at all, so an interruption never leaves the user's file cut short.

    A symlink stays one: its target is written. The file keeps its permissions, since settings can hold keys.
    """
    path = os.path.realpath(path)
    mode = stat.S_IMODE(os.stat(path).st_mode) if os.path.exists(path) else None
    if os.path.exists(path + '.tmp'):
        os.remove(path + '.tmp')
    with open(path + '.tmp', 'w', opener=lambda p, flags: os.open(p, flags, 0o666 if mode is None else 0o600)) as f:
        f.write(text)
    if mode is not None:
        os.chmod(path + '.tmp', mode)
    os.replace(path + '.tmp', path)


def copy_file(src, dst):
    """shutil.copy2, but readable by this user only until the copy has the permissions of the original."""
    if os.path.lexists(dst):
        os.remove(dst)
    with open(src, 'rb') as a, open(dst, 'wb', opener=lambda path, flags: os.open(path, flags | os.O_EXCL, 0o600)) as b:
        shutil.copyfileobj(a, b)
    shutil.copystat(src, dst)


def put_back(original, path):
    path = os.path.realpath(path)
    copy_file(original, path + '.tmp')
    os.replace(path + '.tmp', path)


def claude_cli(args, env):
    """Run a `claude plugin` command; None if it timed out."""
    try:
        return subprocess.run(args, capture_output=True, text=True, env=env, timeout=600)
    except subprocess.TimeoutExpired:
        return None


def is_default(cfg):
    """Whether this is ~/.claude. `claude` finds the user's login there only while CLAUDE_CONFIG_DIR is unset."""
    return os.path.abspath(os.path.expanduser(cfg)) == os.path.expanduser('~/.claude')


def child_env(cfg):
    """The environment for a `claude` child: it names the config dir unless that is the default one."""
    env = dict(os.environ)
    if is_default(cfg):
        env.pop('CLAUDE_CONFIG_DIR', None)
    else:
        env['CLAUDE_CONFIG_DIR'] = cfg
    return env


def why_failed(r):
    return 'timed out' if r is None else (r.stderr or r.stdout).strip()[:200]


def is_hand_installed(command, cfg):
    """Whether a hook command is one a hand install left: guard.py, route.py or wrapup.py, or `cat wrapup.md`, in <config>/guard.

    Matched by file name, not content, because older copies of the scripts differ from ours."""
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    guard = os.path.realpath(os.path.join(cfg, 'guard'))
    paths = [os.path.expanduser(os.path.expandvars(w)) for w in words]
    cat = len(words) == 2 and os.path.basename(words[0]) == 'cat'
    for path in paths:
        name, where = os.path.basename(path), os.path.realpath(os.path.dirname(path))
        if where == guard and (name in HAND_SCRIPTS or (cat and name == 'wrapup.md')):
            return True
    return False


def repo_skills():
    """Skill name -> source folder: this repo's own skills, then the copies in skills/third-party/."""
    out = {}
    own = os.path.join(REPO, 'skills')
    for root in (own, os.path.join(own, 'third-party')):
        for d in sorted(os.listdir(root)) if os.path.isdir(root) else []:  # an installed copy has no third-party/
            if os.path.isfile(os.path.join(root, d, 'SKILL.md')):
                out.setdefault(d, os.path.join(root, d))
    return out


def frontmatter_name(path):
    with open(path) as f:
        text = f.read()
    m = re.match(r'---\n(.*?)\n---', text, flags=re.S)
    n = m and re.search(r'^name:\s*(\S+)', m.group(1), flags=re.M)
    return n.group(1) if n else None


def repo_agents():
    """Agent name -> source file: agents/ plus agents nested in skill folders (Claude Code does not find those)."""
    out = {}
    for f in sorted(os.listdir(os.path.join(REPO, 'agents'))):
        if f.endswith('.md'):
            out[f[:-3]] = os.path.join(REPO, 'agents', f)
    for src in repo_skills().values():
        folder = os.path.join(src, 'agents')
        for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            name = frontmatter_name(os.path.join(folder, f))
            if name:  # files without frontmatter are prompt templates the skill reads by path
                out[name] = os.path.join(folder, f)
    return out


class Install:
    def __init__(self, cfg, skip_plugins):
        self.cfg = os.path.abspath(cfg)
        self.h = os.path.join(self.cfg, 'harness')
        self.skip_plugins = skip_plugins
        self.switch_off = []  # library plugins installed in this run: settings() turns them off
        self.py = shutil.which('python3') or sys.executable  # a stable path survives Python upgrades
        self.mpath = os.path.join(self.h, 'manifest.json')
        self.m = load_json(self.mpath, None)
        self.first = self.m is None
        if self.first:
            stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
            backup, n = os.path.join(self.cfg, 'backups', f'harness-{stamp}'), 1
            while os.path.exists(backup):  # never share one with an earlier run
                n += 1
                backup = os.path.join(self.cfg, 'backups', f'harness-{stamp}-{n}')
            self.m = {'version': 1, 'backup_dir': backup,
                      'skills': [], 'agents': [], 'replaced': {}, 'settings_prev': {}, 'settings_original': None,
                      'statusline_added': False, 'plugins_added': [], 'marketplaces_added': [],
                      'claude_md_created': False, 'overrides_added': []}
        self.backup = self.m['backup_dir']

    # ---- helpers
    def save(self):
        """Written after every change, so that an interrupted install can be rerun or uninstalled."""
        write_json(self.mpath, self.m)

    def keep_original(self, path):
        """Before first replacing a file or folder we did not create, move it into the backup dir."""
        saved = self.m['replaced'].get(path)
        if not os.path.lexists(path) or (saved and os.path.lexists(saved)):
            return
        rel = os.path.relpath(path, self.cfg)
        dest = os.path.join(self.backup, 'replaced', rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        self.m['replaced'][path] = dest
        self.save()  # recorded before the move; uninstall skips a record whose move never happened
        shutil.move(path, dest)
        log(f'  kept your existing {rel} in the backup dir')

    def hook_cmd(self, script):
        return f'"{self.py}" "{os.path.join(self.h, "guard", script)}"'

    def our_hooks(self):
        guard = {'type': 'command', 'command': self.hook_cmd('guard.py'), 'timeout': 15}
        route = {'type': 'command', 'command': self.hook_cmd('route.py'), 'timeout': 15}
        context = {'type': 'command', 'command': self.hook_cmd('context.py'), 'timeout': 15}
        project = {'type': 'command', 'command': self.hook_cmd('project.py'), 'timeout': 15}
        waiting = {**project, 'command': project['command'] + ' --waiting'}  # each hook's text is cut at 10,000 characters
        wrapup = {'type': 'command', 'command': self.hook_cmd('wrapup.py'), 'timeout': 15}
        autosave = {'type': 'command', 'command': self.hook_cmd('autosave.py'), 'timeout': 15}
        lock = {'type': 'command', 'command': self.hook_cmd('lock.py'), 'timeout': 15}  # one chat edits a repo at a time
        push = {'type': 'command', 'command': self.hook_cmd('pushguard.py'), 'timeout': 15}  # noreply emails only
        # keeps the Mac awake while a turn or background work is live; async where Claude Code allows it (docs/specs/keep-awake.md)
        awake = {'type': 'command', 'command': self.hook_cmd('awake.py'), 'timeout': 15, 'async': True}
        # no hook runs when the user answers a prompt; the end of the tool call is the first sign that the turn goes on
        awake_tool = {**awake, 'command': self.hook_cmd('awake_tool.py')}
        # /pause holds a subagent's tool call up to pause.LAPSE (24 h); the timeout outlasts it (docs/specs/pause.md R6)
        hold = {'type': 'command', 'command': self.hook_cmd('pause.py'), 'timeout': 90000}
        # stores each orchestrator's report and names, after compaction or resume, those the chat may not have seen
        reports = {'type': 'command', 'command': self.hook_cmd('reports.py'), 'timeout': 15}
        return{'PreToolUse': [{'matcher': '*', 'hooks': [guard]},
                               {'matcher': '*', 'hooks': [route]},  # every tool: route.py limits the main chat's tools
                               {'matcher': 'Edit|Write|MultiEdit|NotebookEdit|Bash', 'hooks': [lock]},
                               {'matcher': 'Bash', 'hooks': [push]},
                               # sweeping git, secrets in a commit, always surface effects; fails closed
                               {'matcher': '^(Bash|Monitor|PowerShell|Edit|Write|MultiEdit|NotebookEdit|mcp__.*)$',
                                'hooks': [{'type': 'command', 'command': self.hook_cmd('invariants.py'), 'timeout': 15,
                                           'onFailure': 'block'}]},
                               {'matcher': '*', 'hooks': [hold]}],
                'PostToolUse': [{'matcher': '*', 'hooks': [guard, autosave]}, {'matcher': '*', 'hooks': [awake_tool]}],
                'PostToolUseFailure': [{'matcher': '*', 'hooks': [awake_tool]}],
                'UserPromptSubmit': [{'hooks': [route, autosave]}, {'hooks': [awake]}],
                'SessionStart': [{'hooks': [context]}, {'hooks': [project]}, {'hooks': [waiting]},
                                 {'matcher': 'compact', 'hooks': [route]},   # a compacted subagent hears the level again
                                 {'matcher': 'compact|resume', 'hooks': [reports]}],
                # `/compact yes` saves first, so a crash or timeout there blocks it; automatic compaction never waits
                'PreCompact': [{'matcher': 'manual', 'hooks': [{**project, 'timeout': 120, 'onFailure': 'block'}]},
                               {'matcher': 'auto', 'hooks': [project]}],
                'SubagentStart': [{'hooks': [context, route]}, {'hooks': [awake]}],
                'SubagentStop': [{'hooks': [route]}, {'hooks': [lock]}, {'hooks': [reports]}],
                'Stop': [{'hooks': [autosave, wrapup]}, {'hooks': [lock]}, {'hooks': [awake]}, {'hooks': [reports]}],
                'StopFailure': [{'hooks': [awake]}],   # an API error ends the turn, and Stop does not run then
                # Stop does not run when the user interrupts. Claude Code ignores async on this event, so none is set
                'Interrupt': [{'hooks': [{k: v for k, v in awake.items() if k != 'async'}]}],
                'SessionEnd': [{'hooks': [lock]}]}

    # ---- steps
    def files(self):
        os.makedirs(os.path.join(self.h, 'guard', 'state'), exist_ok=True)  # scheduler log lives here
        for f in GUARD_FILES:
            dst = os.path.join(self.h, 'guard', f)
            shutil.copy2(os.path.join(REPO, 'harness', 'guard', f), dst)
            os.chmod(dst, 0o755)
        os.makedirs(os.path.join(self.h, 'launchd'), exist_ok=True)
        for f in ('menus.py', 'install.py', 'plugins.json', 'cheap-agent.md', 'launchd/local.claude-queue.plist.template'):
            shutil.copy2(os.path.join(REPO, 'harness', f), os.path.join(self.h, f))  # the installed install.py reads them too
        os.makedirs(os.path.join(self.h, 'lid'), exist_ok=True)  # a closed lid: the owner runs install.sh there with sudo
        for f in ('claude-awake.sh', 'local.claude-awake.plist', 'install.sh', 'uninstall.sh'):
            shutil.copy2(os.path.join(REPO, 'harness', 'lid', f), os.path.join(self.h, 'lid', f))
        os.makedirs(os.path.join(self.h, 'rules'), exist_ok=True)
        for f in RULE_FILES:
            with open(os.path.join(REPO, 'harness', 'rules', f)) as src:
                text = src.read().replace('{{HARNESS}}', self.h).replace('{{SKILLS}}', os.path.join(self.cfg, 'skills'))
            with open(os.path.join(self.h, 'rules', f), 'w') as dst:
                dst.write(text)
        for rel in STALE_FILES:
            if os.path.exists(os.path.join(self.h, rel)):
                os.remove(os.path.join(self.h, rel))
        os.makedirs(os.path.join(self.h, 'bin'), exist_ok=True)
        env = '' if is_default(self.cfg) else f'export CLAUDE_CONFIG_DIR="{self.cfg}"\n'
        self.cheap_launcher(env)
        with open(os.path.join(REPO, 'harness', 'launchd', 'local.claude-queue.plist.template')) as f:
            plist = f.read()
        path_env = os.pathsep.join(p for p in [os.path.dirname(shutil.which('claude') or ''), '/usr/local/bin',
                                               '/opt/homebrew/bin', '/usr/bin', '/bin'] if p)
        plist = (plist.replace('{{PYTHON}}', self.py).replace('{{CQ}}', os.path.join(self.h, 'guard', 'cq'))
                 .replace('{{PATH}}', path_env)
                 .replace('{{CONFIG_ENV}}', '' if is_default(self.cfg) else
                          f'\n    <key>CLAUDE_CONFIG_DIR</key><string>{self.cfg}</string>')
                 .replace('{{LOG}}', os.path.join(self.h, 'guard', 'state', 'scheduler.log')))
        with open(os.path.join(self.h, 'launchd', 'local.claude-queue.plist'), 'w') as f:
            f.write(plist)

    def cheap_launcher(self, env):
        """A low-cost chat session (about 3k tokens at first load). It loads no user settings, so it gets its prompt and tools as flags."""
        with open(os.path.join(REPO, 'harness', 'cheap-agent.md')) as f:
            _, head, body = f.read().split('---\n', 2)
        meta = dict(line.split(': ', 1) for line in head.splitlines())
        prompt = os.path.join(self.h, 'cheap-agent-prompt.md')
        with open(prompt, 'w') as f:
            f.write(body.lstrip())
        launcher = os.path.join(self.h, 'bin', 'cheap-agent')
        with open(launcher, 'w') as f:
            f.write('#!/bin/sh\n# Low-cost chat, about 3k tokens at first load: no user settings, hooks, plugins, MCP servers, skills or memory.\n'
                    f'{env}export CLAUDE_CODE_DISABLE_AUTO_MEMORY=1\n'
                    f'exec claude --model {meta["model"]} --system-prompt-file "{prompt}" \\\n'
                    f'  --tools "{meta["tools"].replace(" ", "")}" \\\n'
                    '  --setting-sources project --strict-mcp-config --disable-slash-commands "$@"\n')
        os.chmod(launcher, 0o755)

    def retire(self, kind, names, suffix=''):
        """Remove what an earlier version installed and this one no longer ships, putting back any file it replaced."""
        for name in [n for n in self.m[kind] if n not in names]:
            path = os.path.join(self.cfg, kind, name + suffix)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
            elif os.path.lexists(path):
                os.remove(path)
            self.m[kind].remove(name)
            self.save()  # struck first, as in uninstall, so a rerun never deletes a file it already put back
            saved = self.m['replaced'].get(path)
            if saved and os.path.lexists(saved):
                shutil.move(saved, path)
            self.m['replaced'].pop(path, None)
            self.save()

    def skills(self):
        root = os.path.join(self.cfg, 'skills')
        os.makedirs(root, exist_ok=True)
        wanted = repo_skills()
        self.retire('skills', wanted)
        for name, src in wanted.items():
            dst = os.path.join(root, name)
            if name not in self.m['skills']:
                self.keep_original(dst)
                self.m['skills'].append(name)
                self.save()
            if os.path.lexists(dst):
                shutil.rmtree(dst) if os.path.isdir(dst) and not os.path.islink(dst) else os.remove(dst)
            shutil.copytree(src, dst,
                            ignore=shutil.ignore_patterns('evals', '__pycache__', '.DS_Store'))
        log(f'  skills: {len(wanted)} installed')

    def agents(self):
        root = os.path.join(self.cfg, 'agents')
        os.makedirs(root, exist_ok=True)
        self.retire('agents', repo_agents(), '.md')
        for name, src in repo_agents().items():
            dst = os.path.join(root, name + '.md')
            if name not in self.m['agents']:
                self.keep_original(dst)
                self.m['agents'].append(name)
                self.save()
            with open(src) as f:
                text = f.read()
            with open(dst, 'w') as f:
                f.write(text.replace('{{HARNESS}}', self.h).replace('{{SKILLS}}', os.path.join(self.cfg, 'skills')))
        log(f'  agents: {len(self.m["agents"])} installed')

    def plugins(self):
        spec = load_json(os.path.join(REPO, 'harness', 'plugins.json'), {})
        claude = shutil.which('claude')
        if self.skip_plugins or not claude:
            log('  plugins: skipped' + ('' if claude else ' (claude CLI not on PATH)') +
                '; workers get cards only for skills that are present')
            return
        env = child_env(self.cfg)
        known = load_json(os.path.join(self.cfg, 'plugins', 'known_marketplaces.json'), {})
        for name, source in spec.get('marketplaces', {}).items():
            if name in known:
                continue
            added = self.m['marketplaces_added']
            if name not in added:
                added.append(name)  # recorded first: an interrupted add may still have happened
                self.save()
            r = claude_cli([claude, 'plugin', 'marketplace', 'add', source, '--scope', 'user'], env)
            if r is None or r.returncode != 0:
                log(f'  marketplace {name}: failed ({why_failed(r)})')
                if r is not None:
                    added.remove(name)
                    self.save()
        self.drop_unlisted(spec, claude, env)
        installed = load_json(os.path.join(self.cfg, 'plugins', 'installed_plugins.json'), {}).get('plugins', {})
        ok, failed = 0, []
        for p in spec.get('plugins', []):
            if p['id'] in installed:
                continue
            added = self.m['plugins_added']
            if p['id'] not in added:
                added.append(p['id'])
                self.save()
            r = claude_cli([claude, 'plugin', 'install', p['id'], '--scope', 'user'], env)
            if r is not None and r.returncode == 0:
                ok += 1
                if p.get('library'):
                    self.switch_off.append(p['id'])
            else:
                failed.append(p['id'])
                if r is not None:  # after a timeout it may be half installed, so uninstall still tries it
                    added.remove(p['id'])
                    self.save()
        log(f'  plugins: {ok} installed, {len(spec.get("plugins", [])) - ok - len(failed)} already present'
            + (f', failed: {" ".join(failed)} (rerun later; the harness works without them)' if failed else ''))

    def library(self):
        built = menus.build_library(self.cfg)
        log('  skill library: ' + (', '.join(f'{g} {n}' for g, n in sorted(built.items())) if built else
                                   'nothing to copy (no plugin cache or synced skills here); those skills are not offered'))

    def drop_unlisted(self, spec, claude, env):
        """Uninstall plugins an earlier run added that plugins.json no longer lists (superpowers is now copied in part)."""
        listed = {p['id'] for p in spec.get('plugins', [])}
        for pid in [p for p in self.m['plugins_added'] if p not in listed]:
            r = claude_cli([claude, 'plugin', 'uninstall', pid, '--scope', 'user'], env)
            if r is not None and r.returncode == 0:
                self.m['plugins_added'].remove(pid)
                self.save()
                log(f'  plugin {pid}: removed, no longer used')
            else:
                log(f'  plugin {pid}: no longer used, but removal failed ({why_failed(r)}); remove it with /plugin')

    def settings(self):
        path = os.path.join(self.cfg, 'settings.json')
        s = load_json(path, None) or {}
        prev, window = self.m['settings_prev'], s.get('autoCompactWindow', ABSENT)
        # On a rerun, change a value only while it is still the one set here. window_set is recorded once settings.json is
        # written, so without it an older version installed this, or a first run stopped. window_next is recorded just before
        # the write, so that the value of a run stopped in between is known as ours.
        merged = 'window_set' in self.m
        if (window == self.m['window_set'] if merged
                else window in (OLD_WINDOW, self.m.get('window_next'), prev.setdefault('autoCompactWindow', window))):
            s['autoCompactWindow'] = MAIN_WINDOW
            log(f'  settings.json: autoCompactWindow {MAIN_WINDOW}')
        else:
            log('  autoCompactWindow: kept yours')
        # idle compaction off; threshold compaction stays. idle_set says it was written, so a later change is the user's
        idle = s.get('idleCompaction', ABSENT)
        if not self.m.get('idle_set') and idle == prev.setdefault('idleCompaction', idle):
            s['idleCompaction'] = False
            log('  settings.json: idleCompaction false')
        if 'statusLine' not in s and not (merged and self.m['statusline_added']):
            s['statusLine'] = {'type': 'command', 'command': self.hook_cmd('statusline.py')}
            self.m['statusline_added'] = True
        elif self.m['statusline_added'] and os.path.join(self.h, 'guard') in json.dumps(s.get('statusLine', '')):
            s['statusLine']['command'] = self.hook_cmd('statusline.py')
        else:
            log('  status line: kept yours (the usage guard does not need it)')
        for pid in self.switch_off:  # just installed, so the user has not chosen anything for it yet
            if pid in s.get('enabledPlugins', {}):
                s['enabledPlugins'][pid] = False
                log(f'  settings.json: {pid} switched off; its skills are in harness/skill-library')
        overrides, added = s.setdefault('skillOverrides', {}), self.m.setdefault('overrides_added', [])
        for name in [n for n in added if n not in repo_skills()]:  # set by an earlier version for a skill now gone
            if overrides.get(name) == 'name-only':
                del overrides[name]
            added.remove(name)
        for name in sorted(set(repo_skills()) - MAIN_SKILLS):
            if name not in overrides:  # a choice the user already made wins
                overrides[name] = 'name-only'
                added.append(name)
        hooks = s.setdefault('hooks', {})
        strip_our_hooks(hooks, self.h)
        self.set_aside_copies(hooks)
        for event, groups in self.our_hooks().items():
            hooks.setdefault(event, []).extend(groups)
        self.m['window_next'] = MAIN_WINDOW
        self.save()  # what settings.json held before, recorded before it changes
        write_json(path, s)
        self.m['window_set'], self.m['idle_set'] = MAIN_WINDOW, True
        self.save()
        log('  settings.json: hooks and status line merged')

    def set_aside_copies(self, hooks):
        """Hooks that run a hand-installed copy of these scripts would run twice; uninstall puts them back."""
        replaced = self.m.setdefault('hooks_replaced', [])
        for event in list(hooks):
            kept = []
            for i, group in enumerate(hooks[event]):
                inner = group.get('hooks', [])
                copies = [h for h in inner if is_hand_installed(h.get('command', ''), self.cfg)]
                if not copies:
                    kept.append(group)
                    continue
                if [event, i, dict(group, hooks=copies)] not in replaced:  # a rerun after an interruption
                    replaced.append([event, i, dict(group, hooks=copies)])
                log(f'  settings.json: {event} hook on your own copy of the guard replaced (uninstall restores it)')
                if len(copies) < len(inner):
                    kept.append(dict(group, hooks=[h for h in inner if h not in copies]))
            hooks[event] = kept

    def snapshot(self):
        """On the first run, back up settings.json and CLAUDE.md before anything (plugin installs included) edits them."""
        if not self.first:
            return
        for name, key in (('settings.json', 'settings_original'), ('CLAUDE.md', 'claude_md_created')):
            path = os.path.join(self.cfg, name)
            exists = os.path.exists(path)
            self.m[key] = exists if key == 'settings_original' else not exists
            if exists:
                os.makedirs(self.backup, exist_ok=True)
                copy_file(path, os.path.join(self.backup, name))

    def claude_md(self):
        path = os.path.join(self.cfg, 'CLAUDE.md')
        text = open(path).read() if os.path.exists(path) else ''
        with open(os.path.join(self.h, 'rules', 'shared.md')) as f:
            rules = f.read().strip()
        block = f'{BEGIN}\n{rules}\n{END}'
        if BEGIN in text and END in text:
            text = text[:text.index(BEGIN)] + block + text[text.index(END) + len(END):]
        else:
            text = (text.rstrip() + '\n\n' if text.strip() else '') + block + '\n'
        write_text(path, text)
        log('  CLAUDE.md: rules block written')

    def run(self):
        try:
            self.steps()
        except KeyboardInterrupt:
            log('\nInstall interrupted. Run it again to finish, or with --uninstall to undo what was done.')
            sys.exit(130)

    def steps(self):
        log(f'Installing the coding harness into {self.cfg}')
        if self.first and os.path.isdir(self.h) and os.listdir(self.h):
            # uninstall deletes this folder, so it must not hold anything that is not ours
            sys.exit(f'{self.h} already exists and was not made by this installer; move it away and run again.')
        os.makedirs(self.h, exist_ok=True)
        self.snapshot()
        self.save()
        self.files()
        self.skills()
        self.agents()
        self.plugins()
        self.library()
        self.settings()
        self.claude_md()
        self.save()
        missing = menus.regenerate(self.cfg, self.m['agents'])
        if missing:
            log('  skill cards: no installed skill by these names, left out: ' + ' '.join(sorted(missing)))
        self.save()
        log(f'Done. Backup of what was there before: {self.backup}')
        if sys.platform == 'darwin':
            if not scheduler_runs(os.path.join(self.h, 'guard', 'cq')):
                log('Job queue scheduler (not loaded): cp '
                    f'"{os.path.join(self.h, "launchd", "local.claude-queue.plist")}" ~/Library/LaunchAgents/ '
                    '&& launchctl load ~/Library/LaunchAgents/local.claude-queue.plist')
        else:
            log(f'Job queue scheduler: run "{self.py} {os.path.join(self.h, "guard", "cq")} tick" from cron every 5 minutes')


def scheduler_runs(cq):
    """True if launchd has the queue job loaded and it runs this cq, not one from another config dir."""
    try:
        r = subprocess.run(['launchctl', 'list', 'local.claude-queue'], capture_output=True, text=True,
                           errors='replace', timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and f'"{cq}"' in r.stdout


def strip_our_hooks(hooks, harness_dir):
    """Remove hook entries whose command runs a script from this harness dir."""
    marker = os.path.join(harness_dir, 'guard') + os.sep
    for event in list(hooks):
        kept = []
        for group in hooks[event]:
            inner = [h for h in group.get('hooks', []) if marker not in h.get('command', '')]
            if inner:
                kept.append(dict(group, hooks=inner))
            elif not group.get('hooks'):
                kept.append(group)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]


def resume_paused(state):
    """Carry on the runs the usage guard paused, since the list of them goes with its state folder."""
    if not os.path.isdir(state):
        return
    try:
        sys.path.insert(0, os.path.join(REPO, 'harness', 'guard'))
        import burst, usage
        before, usage.STATE = usage.STATE, state
        try:
            with burst.locked(burst.LOCK_WAIT):
                burst.write('heavy.json', {'until': burst.window_end(None)})  # a chat still open must not pause them again
                burst.resume()
        finally:
            usage.STATE = before
    except Exception as e:
        log(f'  could not check for background runs the usage guard paused ({e}). `ps -axo pid,stat,command` shows them '
            'with state T; `kill -CONT <pid>` carries one on.')


def uninstall(cfg):
    cfg = os.path.abspath(cfg)
    h = os.path.join(cfg, 'harness')
    m = load_json(os.path.join(h, 'manifest.json'), None)
    if m is None:
        sys.exit(f'No harness manifest in {h}; nothing to uninstall.')
    log(f'Removing the coding harness from {cfg}')

    def save():
        write_json(os.path.join(h, 'manifest.json'), m)
    claude = shutil.which('claude')
    env = child_env(cfg)
    for pid in reversed(m['plugins_added']):
        if claude and claude_cli([claude, 'plugin', 'uninstall', pid, '--scope', 'user'], env) is None:
            log(f'  plugin {pid}: uninstall timed out; remove it with /plugin')
    for name in reversed(m['marketplaces_added']):
        if claude and claude_cli([claude, 'plugin', 'marketplace', 'remove', name], env) is None:
            log(f'  marketplace {name}: removal timed out; remove it with /plugin')
    # Each copy of ours is struck from the manifest before any original is put back, so that a rerun after an
    # interruption never deletes an original it already restored.
    for key, path_of in (('skills', lambda n: os.path.join(cfg, 'skills', n)),
                         ('agents', lambda n: os.path.join(cfg, 'agents', n + '.md'))):
        while m[key]:
            p = path_of(m[key][-1])
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p)
            elif os.path.lexists(p):
                os.remove(p)
            m[key].pop()
            save()
    for sub in ('skills', 'agents'):  # drop the folders if we left them empty
        try:
            os.rmdir(os.path.join(cfg, sub))
        except OSError:
            pass
    for path, saved in list(m['replaced'].items()):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.lexists(saved) and not os.path.lexists(path):
            shutil.move(saved, path)
        del m['replaced'][path]
        save()
    # settings.json: take out what we added; if nothing else changed, put the original bytes back
    spath = os.path.join(cfg, 'settings.json')
    s = load_json(spath, None)
    if s is not None:
        strip_our_hooks(s.get('hooks', {}), h)
        for event, i, group in m.get('hooks_replaced', []):
            groups = s.setdefault('hooks', {}).setdefault(event, [])
            if group not in groups:  # already put back by a run that stopped before the manifest was saved
                groups.insert(i, group)
        if not s.get('hooks'):
            s.pop('hooks', None)
        ours = m.get('window_set', OLD_WINDOW)
        set_here = {'autoCompactWindow': (ours, m.get('window_next', ours)), 'idleCompaction': (False,)}
        for key, value in m['settings_prev'].items():
            if s.get(key) not in set_here[key]:
                continue  # changed since: the user's
            if value == ABSENT:
                s.pop(key, None)
            else:
                s[key] = value
        if m['statusline_added'] and os.path.join(h, 'guard') in json.dumps(s.get('statusLine', '')):
            s.pop('statusLine', None)
        for pid in m['plugins_added']:
            s.get('enabledPlugins', {}).pop(pid, None)
        for name in m.get('overrides_added', []):
            if s.get('skillOverrides', {}).get(name) == 'name-only':
                s['skillOverrides'].pop(name)
        original = os.path.join(m['backup_dir'], 'settings.json')
        before = load_json(original, {}) if m['settings_original'] else {}
        for key in ('enabledPlugins', 'extraKnownMarketplaces', 'skillOverrides'):  # emptied by the plugin removals above
            if key in s and not s[key] and key not in before:
                s.pop(key)
        if m['settings_original'] and load_json(original, None) == s:
            put_back(original, spath)
        elif not m['settings_original'] and not s:
            os.remove(spath)
        else:
            write_json(spath, s)
        m['hooks_replaced'] = []  # put back; a rerun must not add them twice
        save()
    cpath = os.path.join(cfg, 'CLAUDE.md')
    if os.path.exists(cpath):
        text = open(cpath).read()
        if BEGIN in text and END in text:
            text = text[:text.index(BEGIN)].rstrip() + '\n' + text[text.index(END) + len(END):].lstrip('\n')
        text = text.strip()  # also when a rerun finds the block already gone
        original = os.path.join(m['backup_dir'], 'CLAUDE.md')
        if m['claude_md_created'] and not text:
            os.remove(cpath)
        elif os.path.exists(original) and open(original).read().strip() == text:
            put_back(original, cpath)
        else:
            write_text(cpath, text + '\n')
    queue = os.path.join(h, 'guard', 'queue')
    if os.path.isdir(queue) and os.listdir(queue):  # the user's job logs, results and handoff notes
        kept, n = os.path.join(m['backup_dir'], 'queue'), 1
        while os.path.exists(kept):
            n += 1
            kept = os.path.join(m['backup_dir'], f'queue-{n}')
        os.makedirs(m['backup_dir'], exist_ok=True)
        shutil.move(queue, kept)
        log(f'  queued jobs kept in {kept}')
    resume_paused(os.path.join(h, 'guard', 'state'))
    shutil.rmtree(h)  # takes harness/skill-library with it: copies, not originals
    log(f'Done. The backup dir is left in place: {m["backup_dir"]}')
    plist = os.path.expanduser('~/Library/LaunchAgents/local.claude-queue.plist')
    loaded = ''
    if os.path.exists(plist):
        with open(plist, errors='replace') as f:
            loaded = f.read()
    if sys.platform == 'darwin' and os.path.join(h, 'guard') + os.sep in loaded:  # not another dir's scheduler
        log('If you loaded the scheduler: launchctl unload ~/Library/LaunchAgents/local.claude-queue.plist '
            '&& rm ~/Library/LaunchAgents/local.claude-queue.plist')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--config-dir', default=os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude'))
    ap.add_argument('--skip-plugins', action='store_true', help='do not install third-party plugins')
    ap.add_argument('--uninstall', action='store_true')
    a = ap.parse_args()
    if a.uninstall:
        uninstall(a.config_dir)
    else:
        Install(a.config_dir, a.skip_plugins).run()


if __name__ == '__main__':
    main()
