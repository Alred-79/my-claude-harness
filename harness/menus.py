#!/usr/bin/env python3
"""The skill cards and optional MCP tools of each installed agent.

Run after adding or removing skills or plugins:
    python3 <config dir>/harness/menus.py        (config dir = $CLAUDE_CONFIG_DIR or ~/.claude)

SKILLS is the one place that says when a worker opens a skill and which workers get it. Each worker's cards go into
harness/cards/<agent>.md, which guard/context.py adds when that worker starts. A card costs about 50 tokens; a skill's
text loads only when the agent reads it. Rule: one skill per job. Skills that are not installed are left out, so a
smaller install still works.
"""
import glob, json, os, re, shutil, sys

BUILDERS = 'engineering-worker worker-sonnet worker-opus'
CODERS = BUILDERS + ' frontend-worker data-worker'

# Skill, when to use it, how it fits with the others, which workers get its card.
# The main chat's own skills (save, brainstorming) are left out: they need the user. vercel-worker gets no cards: it
# reads logs and settings through its own MCP server, and no skill here fits that.
SKILLS = [
    # plan and design
    ('writing-plans', 'a multi-step change has a clear spec and no plan yet',
     'In an orchestrator\'s task the plan already exists. Whoever gets the plan in a brief carries it out.', BUILDERS),
    ('codebase-design', 'you must decide a module\'s interface or where a seam goes',
     'Comes before the code; test-driven-development then builds it.', BUILDERS),
    ('prototype', 'a design question is settled fastest by a throwaway build',
     'The code is discarded; build the real thing with test-driven-development.', BUILDERS + ' frontend-worker'),
    ('better-tools', 'choosing, replacing or upgrading a library or dev tool',
     'It proposes and checks live registries; making the change is a separate job.', BUILDERS + ' research-worker'),
    ('skill-sourcer', 'the need is an agent skill that is not installed here',
     'It finds and vets candidates; installing one is the user\'s decision.', 'research-worker'),
    # build
    ('test-driven-development', 'writing new behaviour whose result a test can check',
     'For something broken with an unknown cause, use fix-issue.', CODERS),
    ('fix-issue', 'something is broken, flaky or wrong and the cause is not proven',
     'For new behaviour, use test-driven-development.', CODERS),
    ('database-migrations', 'a schema or stored data changes',
     'Usually a job of its own, apart from the feature that needs it.', BUILDERS),
    ('frontend-design', 'building a page or component that does not exist yet',
     'For an existing interface, use revamp-ui.', 'frontend-worker'),
    ('revamp-ui', 'restyling an interface that already exists',
     'Hands 3D and motion to 3d-ui-optimizer.', 'frontend-worker'),
    ('3d-ui-optimizer', 'the work is 3D, WebGL, shaders, animation or the feel of one interaction',
     'For the look of a whole page, use revamp-ui or frontend-design.', 'frontend-worker'),
    ('writing-for-agents', 'writing or editing a prompt, a skill, CLAUDE.md or AGENTS.md',
     'For prose that people read, no skill is needed.', BUILDERS + ' data-worker writing-worker'),
    # check
    ('verification-before-completion', 'you are about to report that something works or is done',
     'Your own last step; it does not replace a fresh reviewer.',
     CODERS + ' writing-worker security-worker browser-worker'),
    ('statistician', 'a conclusion rests on comparing numbers, samples or groups',
     'Comes before adversarial-verify, which checks the finished claim.', BUILDERS + ' data-worker review-worker'),
    ('adversarial-verify', 'a finished claim, diff, plan or analysis will be relied on',
     'Comes last, best in a fresh worker that did not make the thing.', 'review-worker research-worker'),
    # security
    ('differential-review', 'reviewing a diff, branch or PR for security',
     'Start here for a change; semgrep and codeql scan a whole codebase.', 'security-worker'),
    ('semgrep', 'a codebase needs a static security scan',
     'The default scan; codeql goes deeper and takes longer.', 'security-worker'),
    ('codeql', 'data flow across files has to be traced',
     'Use after semgrep, when its patterns are not enough.', 'security-worker'),
    ('sarif-parsing', 'you have scan result files to read or merge',
     'Comes after semgrep or codeql.', 'security-worker'),
    # ship and explain
    ('productionize', 'working code must survive real traffic, failures and rollbacks',
     'Comes after the feature works. For cost, use cost-optimizer.', BUILDERS + ' review-worker'),
    ('cost-optimizer', 'cloud, LLM or data spend must be found or cut',
     'Reads code and config only. For reliability, use productionize.', BUILDERS),
    ('explain-changes', 'a reviewer must understand a change before it merges',
     'Explains one change; adversarial-verify can then audit its claims.', BUILDERS + ' writing-worker'),
]
ROUTER = 'orchestrator'  # gets every card, since it names the skills in its workers' briefs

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


def cards(agent, dirs, cfg):
    """The cards of the installed skills this agent gets; empty if it gets none."""
    rows, root = [], os.path.join(cfg, 'skills')
    for name, when, fits, workers in SKILLS:
        if name in dirs and (agent == ROUTER or agent in workers.split()):
            path = '' if dirs[name] == os.path.join(root, name) else f' (`{shown(dirs[name])}/SKILL.md`)'
            rows.append(f'- **{name}**{path}: Use when {when}. {fits}')
    if not rows:
        return ''
    head = ('The skills your workers can read. Name one in a brief when its card fits the step.' if agent == ROUTER else
            'Open a skill only when its card fits the step in front of you.')
    head += f' Its file is `{shown(root)}/<name>/SKILL.md`'
    if '/SKILL.md`): ' in '\n'.join(rows):
        head += ' unless the card gives a path (a `*` in one is a version folder: take the newest)'
    if agent != ROUTER:
        head += '. Paths inside a skill are relative to its folder'
    return f'## Skill cards\n\n{head}.\n\n' + '\n'.join(rows) + '\n'


def add_mcp_tools(text, agent, plugins):
    wanted = [MCP_TOOL[p] for p in AGENT_MCP.get(agent, [])
              if any(k.split('@')[0] == p for k in plugins)]
    m = re.search(r'^tools: (.*)$', text, flags=re.M)
    if not m or not wanted:
        return text
    tools = [t.strip() for t in m.group(1).split(',') if not t.strip().startswith('mcp__')]
    return text[:m.start(1)] + ', '.join(tools + wanted) + text[m.end(1):]


def regenerate(cfg, agents):
    """Write the cards and MCP tools of the named installed agents. Returns the skills with a card that are not installed."""
    dirs, plugins = skill_dirs(cfg), enabled_plugins(cfg)
    folder = os.path.join(cfg, 'harness', 'cards')
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    for agent in agents:
        path = os.path.join(cfg, 'agents', agent + '.md')
        if not os.path.exists(path):
            continue
        with open(path) as f:
            text = f.read()
        new = add_mcp_tools(text, agent, plugins)
        if new != text:
            with open(path, 'w') as f:
                f.write(new)
        own = cards(agent, dirs, cfg)
        if own:
            with open(os.path.join(folder, agent + '.md'), 'w') as f:
                f.write(own)
    return {s[0] for s in SKILLS} - set(dirs)


if __name__ == '__main__':
    cfg = config_dir()
    manifest = load_json(os.path.join(cfg, 'harness', 'manifest.json'), {})
    names = [os.path.splitext(os.path.basename(p))[0] for p in manifest.get('agents', [])]
    missing = regenerate(cfg, names)
    print(f'skill cards written for {len(names)} agents')
    if missing:
        print('no installed skill by these names, left out of the cards: ' + ' '.join(sorted(missing)), file=sys.stderr)
