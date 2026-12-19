#!/usr/bin/env python3
"""Skill menus and optional MCP tools for each installed agent, and the index of every skill.

Run after adding or removing skills or plugins:
    python3 <config dir>/harness/menus.py        (config dir = $CLAUDE_CONFIG_DIR or ~/.claude)

A menu row costs about 25 tokens; a skill's text loads only when the agent reads it.
Rule: one skill per job. Where a row names two, the first is the default and the second
is the escalation, and the row says when to escalate.
Skills that are not installed are left out of the menu, so a smaller install still works.
"""
import glob, json, os, re, sys

VERIFY = ('Before saying it works or is done', 'verification-before-completion')
TDD = ('Build a feature or fix, test first', 'test-driven-development')
DEBUG = ('Bug, failing test or regression', 'fix-issue')

MENUS = {
    'engineering-worker': [
        TDD, DEBUG,
        ('Plan a multi-step change, then carry the plan out', 'writing-plans executing-plans'),
        ('Work in a separate worktree, then finish the branch', 'using-git-worktrees finishing-a-development-branch'),
        ('Ask for a code review, or act on one', 'requesting-code-review receiving-code-review'),
        ('Take working code to production', 'productionize'),
        ('Cost of a cloud or LLM setup', 'cost-optimizer'),
        ('Replace or upgrade a dependency', 'better-tools'),
        ('Explain a change you are shipping (escalate to microworld to watch a Python path run)',
         'explain-changes microworld'),
        ('Design a module or interface, or decide where a seam goes', 'codebase-design'),
        ('Write a schema or data migration', 'database-migrations'),
        ('Write or edit an agent skill', 'skill-creator'),
        VERIFY,
    ],
    'worker-sonnet': [TDD, DEBUG, ('Carry out a written plan', 'executing-plans'), VERIFY],
    'worker-opus': [
        DEBUG,
        ('Write an implementation plan', 'writing-plans'),
        ('Design a module or interface, or decide where a seam goes', 'codebase-design'),
        VERIFY,
    ],
    'frontend-worker': [
        ('New page, component or app', 'frontend-design'),
        ('Restyle an existing UI to an agreed taste level', 'revamp-ui'),
        ('3D, WebGL, shaders, animation and motion (leads; revamp-ui hands these over)', '3d-ui-optimizer'),
        TDD, DEBUG, VERIFY,
    ],
    'data-worker': [
        ('Statistics, tests, intervals, joins, leakage checks', 'statistician'),
        TDD, DEBUG, VERIFY,
    ],
    'writing-worker': [
        ('Explain a code change for readers', 'explain-changes'),
        VERIFY,
    ],
    'research-worker': [
        ('Find an existing agent skill for a need', 'skill-sourcer'),
        ('Find a better library or successor', 'better-tools'),
        ('Stress-test your own conclusions before you report', 'adversarial-verify'),
    ],
    'review-worker': [
        ('Verify a claim, answer, plan, analysis or diff', 'adversarial-verify'),
        ('Production readiness of a service', 'productionize'),
        ('An analysis or its statistics', 'statistician'),
    ],
    'security-worker': [
        ('Review a diff, branch or PR', 'differential-review'),
        ('Unsafe defaults, fail-open config, hardcoded secrets', 'insecure-defaults'),
        ('Dependencies and supply chain', 'supply-chain-risk-auditor'),
        ('Static scan with Semgrep', 'semgrep'),
        ('Easy-to-misuse APIs', 'sharp-edges'),
        ('GitHub Actions that run AI agents', 'agentic-actions-auditor'),
        VERIFY,
    ],
    'browser-worker': [('Check a deployed or preview UI before shipping', 'browser-qa'), VERIFY],
}

# The cards every worker gets (guard/context.py adds them): for each skill, when to use it and how it fits with the
# others, so it opens only the ones a step needs. Main-chat skills (save, brainstorming, learn-ledger) are left out: they need the user.
CARDS = {
    'Plan and design': [
        ('writing-plans', 'a multi-step change has a clear spec and no plan yet',
         'Comes before executing-plans. In an orchestrator\'s task the plan already exists.'),
        ('codebase-design', 'you must decide a module\'s interface or where a seam goes',
         'Comes before the code; test-driven-development then builds it.'),
        ('prototype', 'a design question is settled fastest by a throwaway build',
         'The code is discarded; build the real thing with test-driven-development.'),
        ('better-tools', 'choosing, replacing or upgrading a library or dev tool',
         'It proposes and checks live registries; making the change is a separate job.'),
        ('skill-sourcer', 'the need is an agent skill that is not in this index',
         'It finds and vets candidates; installing one is the user\'s decision.'),
    ],
    'Build': [
        ('test-driven-development', 'writing new behaviour whose result a test can check',
         'For something broken with an unknown cause, use fix-issue.'),
        ('fix-issue', 'something is broken, flaky or wrong and the cause is not proven',
         'For new behaviour, use test-driven-development.'),
        ('executing-plans', 'a written plan is yours to carry out',
         'Needs a plan from writing-plans or your brief.'),
        ('using-git-worktrees', 'the work must not touch the current checkout',
         'Ends with finishing-a-development-branch.'),
        ('database-migrations', 'a schema or stored data changes',
         'Usually a job of its own, apart from the feature that needs it.'),
        ('frontend-design', 'building a page or component that does not exist yet',
         'For an existing interface, use revamp-ui.'),
        ('revamp-ui', 'restyling an interface that already exists',
         'Hands 3D and motion to 3d-ui-optimizer.'),
        ('3d-ui-optimizer', 'the work is 3D, WebGL, shaders, animation or the feel of one interaction',
         'For the look of a whole page, use revamp-ui or frontend-design.'),
        ('skill-creator', 'creating an agent skill or measuring one with evals',
         'For the wording itself, use writing-for-agents.'),
        ('writing-for-agents', 'editing a prompt, a skill, CLAUDE.md or AGENTS.md',
         'For prose that people read, no skill is needed.'),
    ],
    'Check': [
        ('verification-before-completion', 'you are about to report that something works or is done',
         'Your own last step; it does not replace a fresh reviewer.'),
        ('statistician', 'a conclusion rests on comparing numbers, samples or groups',
         'Comes before adversarial-verify, which checks the finished claim.'),
        ('adversarial-verify', 'a finished claim, diff, plan or analysis will be relied on',
         'Comes last, in a fresh worker that did not make the thing.'),
        ('requesting-code-review', 'handing your finished change to a reviewer',
         'The reviewer uses adversarial-verify, or differential-review for security.'),
        ('receiving-code-review', 'you were given review findings to act on',
         'Check each finding before you change code.'),
        ('browser-qa', 'a deployed or preview UI needs checking in a browser',
         'Needs a worker with browser tools.'),
    ],
    'Security': [
        ('differential-review', 'reviewing a diff, branch or PR for security',
         'Start here for a change; the others in this group look at one kind of risk.'),
        ('semgrep', 'a codebase needs a static security scan',
         'The default scan; codeql goes deeper and takes longer.'),
        ('codeql', 'data flow across files has to be traced',
         'Use after semgrep, when its patterns are not enough.'),
        ('sarif-parsing', 'you have scan result files to read or merge',
         'Comes after semgrep or codeql.'),
        ('insecure-defaults', 'checking config for unsafe defaults, fail-open paths or hardcoded secrets',
         'For an API that invites misuse, use sharp-edges.'),
        ('sharp-edges', 'an API or config is easy to misuse in a dangerous way',
         'For settings that are already unsafe, use insecure-defaults.'),
        ('supply-chain-risk-auditor', 'judging the risk of the dependencies in use',
         'For finding a better library, use better-tools.'),
        ('agentic-actions-auditor', 'a GitHub Actions workflow runs an AI agent',
         'Covers the workflow files only.'),
    ],
    'Ship and explain': [
        ('productionize', 'working code must survive real traffic, failures and rollbacks',
         'Comes after the feature works. For cost, use cost-optimizer.'),
        ('cost-optimizer', 'cloud, LLM or data spend must be found or cut',
         'Reads code and config only. For reliability, use productionize.'),
        ('finishing-a-development-branch', 'the work is done, tests pass and the branch must be merged or closed',
         'Comes after the review.'),
        ('explain-changes', 'a reviewer must understand a change before it merges',
         'Explains one change. To watch code run, use microworld.'),
        ('microworld', 'a person wants to learn how one Python path behaves by playing with it',
         'A large build. For a short explanation, use explain-changes.'),
    ],
}

# MCP tools an agent gets only when the plugin that provides them is installed and enabled.
# An agent whose tools list names a missing server can fail to launch, so these are added at install time.
AGENT_MCP = {
    'frontend-worker': ['playwright'],
    'browser-worker': ['playwright'],
    'engineering-worker': ['playwright'],
    'data-worker': ['playwright'],
    'review-worker': ['playwright'],
    'web-researcher': ['context7', 'playwright'],
    'research-worker': ['context7', 'playwright'],
}
MCP_TOOL = {
    'playwright': 'mcp__plugin_playwright_playwright',
    'context7': 'mcp__plugin_context7_context7',
}

def footer(rows, lines):
    """How to read the paths in this menu. When to read a skill at all is in rules/subagent.md."""
    table = '\n'.join(lines)
    notes = ['`{a,b}` means one folder per name.'] if '{' in table else []
    if '*' in table:
        notes.append('A `*` is a version folder: take the newest.')
    notes.append('Paths inside a skill are relative to its folder.')
    if VERIFY in rows:
        notes.append('On anything but a trivial task, also read the verification one before you report.')
    return ' '.join(notes)


HEADING = '## Skills: read the one that fits before you start'


def config_dir():
    return os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def enabled_plugins(cfg):
    """Plugin key ('name@marketplace') -> install path, for installed and enabled plugins."""
    installed = load_json(os.path.join(cfg, 'plugins', 'installed_plugins.json'), {}).get('plugins', {})
    enabled = load_json(os.path.join(cfg, 'settings.json'), {}).get('enabledPlugins', {})
    out = {}
    for key, entries in installed.items():
        if enabled.get(key) and entries:
            out[key] = entries[0].get('installPath', '')
    return out


def skill_dirs(cfg):
    """Skill name -> folder, with plugin version folders replaced by *."""
    roots = [os.path.join(cfg, 'skills', '*', 'SKILL.md')]
    roots += [os.path.join(p, '**', 'SKILL.md') for p in enabled_plugins(cfg).values() if p]
    found = {}
    for pattern in roots:
        for f in sorted(glob.glob(pattern, recursive=True)):
            folder = os.path.dirname(f)
            m = re.match(r'(.*/plugins/cache/[^/]+/[^/]+/)[^/]+(/.*)?$', folder)
            found.setdefault(os.path.basename(folder), (m.group(1) + '*' + (m.group(2) or '')) if m else folder)
    return found


def shown(path):
    home = os.path.expanduser('~')
    return '~' + path[len(home):] if path.startswith(home + '/') else path


def index(dirs, cfg):
    """The text of skills-index.md: a card for every installed skill a worker can use."""
    out = ['# Skills index', '',
           'Open a skill only when its card fits the step in front of you. Its file is '
           f'`{shown(os.path.join(cfg, "skills"))}/<name>/SKILL.md` unless the card gives a path '
           '(a `*` in one is a version folder: take the newest).']
    for stage, cards in CARDS.items():
        rows = []
        for name, when, fits in cards:
            if name not in dirs:
                continue
            path = '' if dirs[name] == os.path.join(cfg, 'skills', name) else f' (`{shown(dirs[name])}/SKILL.md`)'
            rows.append(f'- **{name}**{path}: Use when {when}. {fits}')
        if rows:
            out += ['', f'## {stage}', ''] + rows
    return '\n'.join(out) + '\n'


def menu(rows, dirs, missing):
    lines = ['| When | Read |', '|---|---|']
    for when, names in rows:
        groups = {}
        for name in names.split():
            if name in dirs:
                groups.setdefault(os.path.dirname(dirs[name]), []).append(name)
            else:
                missing.add(name)
        cells = []
        for parent, group in groups.items():
            leaf = group[0] if len(group) == 1 else '{' + ','.join(group) + '}'
            cells.append(f'`{shown(parent)}/{leaf}/SKILL.md`')
        if cells:
            lines.append(f'| {when} | {" ".join(cells)} |')
    return lines


def add_mcp_tools(text, agent, plugins):
    wanted = [MCP_TOOL[p] for p in AGENT_MCP.get(agent, [])
              if any(k.split('@')[0] == p for k in plugins)]
    m = re.search(r'^tools: (.*)$', text, flags=re.M)
    if not m or not wanted:
        return text
    tools = [t.strip() for t in m.group(1).split(',') if not t.strip().startswith('mcp__')]
    return text[:m.start(1)] + ', '.join(tools + wanted) + text[m.end(1):]


def render(agent, text, dirs, plugins, missing):
    """Return the agent file text with MCP tools and the skills menu filled in."""
    text = add_mcp_tools(text, agent, plugins)
    text = re.sub(r'\n*' + re.escape(HEADING) + r'.*?(?=\n## |\Z)', '', text, count=1, flags=re.S).rstrip() + '\n'
    rows = MENUS.get(agent)
    if not rows:
        return text
    lines = menu(rows, dirs, missing)
    if len(lines) == 2:
        return text
    return text + f'\n{HEADING}\n\n' + '\n'.join(lines) + f'\n\n{footer(rows, lines)}\n'


def regenerate(cfg, agents):
    """Rewrite the named installed agents in place, and the skills index. Returns the set of skills not found."""
    dirs, plugins, missing = skill_dirs(cfg), enabled_plugins(cfg), set()
    with open(os.path.join(cfg, 'harness', 'skills-index.md'), 'w') as f:
        f.write(index(dirs, cfg))
    for agent in agents:
        path = os.path.join(cfg, 'agents', agent + '.md')
        if not os.path.exists(path):
            continue
        with open(path) as f:
            text = f.read()
        new = render(agent, text, dirs, plugins, missing)
        if new != text:
            with open(path, 'w') as f:
                f.write(new)
    return missing


if __name__ == '__main__':
    cfg = config_dir()
    manifest = load_json(os.path.join(cfg, 'harness', 'manifest.json'), {})
    names = [os.path.splitext(os.path.basename(p))[0] for p in manifest.get('agents', [])] or list(MENUS)
    missing = regenerate(cfg, names)
    print(f'menus written for {len(names)} agents')
    if missing:
        print('no installed skill by these names, left out of menus: ' + ' '.join(sorted(missing)), file=sys.stderr)
