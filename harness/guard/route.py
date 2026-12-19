#!/usr/bin/env python3
"""PreToolUse hook: send work to the cheaper agent, and keep spawning bounded.

1. `general-purpose` (or no subagent_type) is rerouted to `all-skills-worker`: same tools, Sonnet, turn cap.
2. Web search/fetch from an Opus or Fable main thread is refused in favour of `web-researcher` (Sonnet).
3. The two web agents always run on Sonnet, whatever model the caller passed.
4. Agent calls are capped: subagents running at once per parent (RUNNING), spawns per orchestrator task
   (ORCHESTRATOR_SPAWNS), no orchestrator inside an orchestrator, and no second copy of a brief that is still running.
5. The main conversation discusses and commissions: it may use only MAIN_TOOLS, plus reading a skill's files and
   running a skill's scripts, and reading and writing plan-mode plans. Any other tool is refused with the worker to send it to. At the usage guard's soft limit,
   where no subagent may start, the limit is lifted so main can write its handoff note and queue the rest. CLAUDE_MAIN_TOOLS=all lifts this (rule 2 still applies); queue runs (CLAUDE_UNATTENDED) are exempt.

Running children are tracked per session. An allowed Agent call is recorded; SubagentStart binds it to the
child's agent_id (the oldest unbound call of that type, since no hook field names a child's parent) and
SubagentStop marks it done. A call that never starts stops counting after START_GRACE, and a child whose
SubagentStop never arrives stops counting after RUN_TTL. Nesting depth is left to Claude Code: three layers
below the main conversation by default (CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH changes it).
"""
import json, os, re, shlex, sys, time

RUNNING = {'main': 4, 'orchestrator': 4, 'other': 2}  # subagents running at once per parent (Anthropic: 3-5 in parallel)
ORCHESTRATOR_SPAWNS = 15  # spawns per orchestrator task: helpers, builders, up to 4 review rounds and their fixes
DUPLICATE_WINDOW = 600  # seconds a running identical spawn counts as a duplicate (bounds a missed SubagentStop)
START_GRACE = 300  # seconds an allowed spawn counts as running before its SubagentStart arrives
RUN_TTL = 3600  # seconds a started child counts as running if its SubagentStop never arrives

# Tools the main conversation keeps: delegating, steering, asking, skills (so /save runs) and plan mode.
MAIN_TOOLS = {'Agent', 'Task', 'SendMessage', 'TaskStop', 'TaskOutput', 'TaskCreate', 'TaskUpdate', 'TaskList',
              'TaskGet', 'TodoWrite', 'ToolSearch', 'AskUserQuestion', 'Skill', 'ExitPlanMode', 'EnterPlanMode'}
SEND_TO = {
    'Bash': '`worker-haiku` to run a command and report, or the worker doing the task',
    'Read': '`Explore` to find or read files and report, or the worker doing the task',
    'Grep': '`Explore`', 'Glob': '`Explore`',
    'Write': '`worker-haiku` for a small edit, `engineering-worker` for code, `writing-worker` for prose',
    'Edit': '`worker-haiku` for a small edit, `engineering-worker` for code, `writing-worker` for prose',
    'NotebookEdit': '`data-worker`',
    'WebSearch': '`web-researcher`', 'WebFetch': '`web-researcher`',
}
RETRY = 'retry:'  # a prompt that repeats a brief on purpose, after a run that ended without a report
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get('CLAUDE_GUARD_STATE') or os.path.join(HERE, 'state')


def main_model(transcript_path):
    with open(transcript_path, 'rb') as f:
        f.seek(0, os.SEEK_END)
        f.seek(max(0, f.tell() - 400_000))
        found = re.findall(rb'"model":"(claude-[a-z0-9-]+)', f.read())
    return found[-1].decode() if found else ''


def deny(reason):
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                   'permissionDecisionReason': reason}}


class SpawnLog:
    """The session's spawn log, read and written under a file lock so parallel Agent calls see each other."""

    def __init__(self, session):
        os.makedirs(STATE, exist_ok=True)
        self.path = os.path.join(STATE, 'spawns-' + re.sub(r'[^\w-]', '', str(session))[:100] + '.json')

    def __enter__(self):
        self.lock = open(self.path + '.lock', 'w')
        try:
            import fcntl
            fcntl.flock(self.lock, fcntl.LOCK_EX)
        except ImportError:  # no lock on Windows; the caps are then best effort
            pass
        try:
            with open(self.path) as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {'spawns': [], 'counts': {}}
        return self

    def __exit__(self, *exc):
        now = time.time()
        self.data['spawns'] = [s for s in self.data['spawns'] if not s.get('stopped') and now - s['t'] < RUN_TTL]
        with open(self.path + '.tmp', 'w') as f:
            json.dump(self.data, f)
        os.replace(self.path + '.tmp', self.path)
        self.lock.close()


def running(s, now):
    return not s.get('stopped') and now - s['t'] < (RUN_TTL if s.get('child') else START_GRACE)


def check_spawn(hook, kind, prompt, description=''):
    """The reason to deny this Agent call, or None after recording it as running."""
    session = hook.get('session_id')
    if not session:
        return None
    parent, parent_type = hook.get('agent_id') or 'main', hook.get('agent_type')
    tier = 'main' if parent == 'main' else 'orchestrator' if parent_type == 'orchestrator' else 'other'
    if parent_type == 'orchestrator' and kind == 'orchestrator':
        return ('You are the orchestrator, and an orchestrator never spawns another one. Do the split or the loop '
                'yourself: spawn the workers directly.')
    now, text = time.time(), ' '.join(str(prompt or '').split())
    save = tier == 'main' and str(description).startswith('Save:')  # the `save` skill's worker, beyond main's cap
    with SpawnLog(session) as log:
        mine = [s for s in log.data['spawns'] if s['parent'] == parent and running(s, now)]
        if tier == 'orchestrator' and log.data['counts'].get(parent, 0) >= ORCHESTRATOR_SPAWNS:
            return (f'This orchestrator has used its {ORCHESTRATOR_SPAWNS} spawns for this task. '
                    'Stop dispatching and return to main with what is done, the open items and your recommendation.')
        if not text.lower().startswith(RETRY):
            for s in mine:
                if s['type'] == kind and now - s['t'] < DUPLICATE_WINDOW and s['prompt'] == text:
                    return (f'Already delegated: a `{kind}` subagent you started {int(now - s["t"]) // 60} min ago '
                            'with the same prompt is still running. Wait for its report (you are notified '
                            'when it finishes) instead of spawning it again. If that run ended without a report, '
                            'start the prompt with "Retry:" to run it once more.')
        if save and any(s.get('save') for s in mine):
            return 'A save is already running. Hold the new entries and send them in the next save when it returns.'
        busy = len([s for s in mine if not s.get('save')])
        if busy >= RUNNING[tier] and not save:
            return (f'You already have {busy} subagents running, the most a {tier} parent may run at once. Wait until one reports back, then spawn this one, or add it to the brief '
                    'of a later worker.')
        log.data['spawns'].append({'parent': parent, 'type': kind, 'prompt': text, 't': now, 'save': save})
        log.data['counts'][parent] = log.data['counts'].get(parent, 0) + 1
    return None


def child_event(hook):
    """SubagentStart binds a child to the oldest waiting spawn of its type; SubagentStop marks it done."""
    session, child = hook.get('session_id'), hook.get('agent_id')
    if not session or not child:
        return
    now = time.time()
    with SpawnLog(session) as log:
        if hook['hook_event_name'] == 'SubagentStart':
            waiting = [s for s in log.data['spawns']
                       if not s.get('child') and s['type'] == hook.get('agent_type') and running(s, now)]
            if waiting:
                min(waiting, key=lambda s: s['t'])['child'] = child
        else:
            for s in log.data['spawns']:
                if s.get('child') == child:
                    s['stopped'] = now


def config_dir():
    return os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')


def real(path):
    return os.path.realpath(os.path.expanduser(str(path)))


def inside(path, root):
    """Whether realpath(path) is strictly below realpath(root), compared by path components."""
    if not path or not root:
        return False
    path, root = real(path), real(root)
    try:
        return path != root and os.path.commonpath([path, root]) == root
    except ValueError:
        return False


def plan_file(args):
    """Whether a file is a plan-mode plan under <config>/plans/ (plan mode writes its plan there)."""
    return inside(args.get('file_path', ''), os.path.join(config_dir(), 'plans'))


def skill_read(args):
    """Whether a Read targets a file under the installed skills root or CLAUDE_SKILL_DIR."""
    path = args.get('file_path', '')
    return (inside(path, os.path.join(config_dir(), 'skills'))
            or inside(path, os.environ.get('CLAUDE_SKILL_DIR', '')))


INTERPRETER = re.compile(r'(python[\d.]*|bash|sh|zsh)$')
CHAINING = (';', '&', '|', '`', '$(', '>', '<', '\n', '\r')


def skill_script(path):
    """Whether realpath(path) is a file in <config>/skills/<skill>/scripts/ or CLAUDE_SKILL_DIR/scripts/."""
    if not path:
        return False
    skill_dir = os.environ.get('CLAUDE_SKILL_DIR', '')
    if skill_dir and inside(path, os.path.join(skill_dir, 'scripts')):
        return True
    root = real(os.path.join(config_dir(), 'skills'))
    target = real(path)
    if not inside(target, root):
        return False
    parts = os.path.relpath(target, root).split(os.sep)
    return len(parts) >= 3 and parts[1] == 'scripts'


def skill_command(command):
    """Whether a Bash command is one simple command that runs a skill's script (directly or via an interpreter)."""
    command = str(command)
    if any(c in command for c in CHAINING):
        return False
    skill_dir = os.environ.get('CLAUDE_SKILL_DIR', '')
    try:
        words = shlex.split(command)
    except ValueError:
        return False
    for i, w in enumerate(words[:2]):  # only the executable can use the skill-dir variable; expand it by hand
        for var in ('${CLAUDE_SKILL_DIR}', '$CLAUDE_SKILL_DIR'):
            if var in w:
                if not skill_dir:
                    return False
                words[i] = w.replace(var, skill_dir)
    if not words:
        return False
    if INTERPRETER.match(os.path.basename(words[0])):
        words = words[1:]
        if not words or words[0].startswith('-'):
            return False
    return skill_script(words[0])


def skill_use(tool, args):
    """Whether main is only reading a skill's own files, running a skill's script (learn-ledger tutors in main),
    or reading and writing its plan-mode plan."""
    if tool in ('Read', 'Write', 'Edit') and plan_file(args):
        return True
    if tool == 'Read':
        return skill_read(args)
    if tool == 'Bash':
        return skill_command(args.get('command', ''))
    return False


def reserve_reached():
    """At the usage guard's soft limit no subagent may start, so main writes the handoff note and queues it itself."""
    try:
        sys.path.insert(0, HERE)
        import guard, usage
        return bool(guard.over(usage.cached(), guard.SOFT))
    except Exception:
        return False


def main_tool_limit(tool, args):
    """The reason the main conversation may not use this tool itself, or None."""
    if (tool in MAIN_TOOLS or skill_use(tool, args) or os.environ.get('CLAUDE_MAIN_TOOLS') == 'all'
            or os.environ.get('CLAUDE_UNATTENDED') or reserve_reached()):
        return None
    if tool.startswith('mcp__'):
        to = '`browser-worker` for browser tools, otherwise a worker whose tools include this server'
    else:
        to = SEND_TO.get(tool, 'a worker whose tools include it')
    return (f'The main chat discusses and commissions; it does not use {tool} itself. Send this to {to}, with a brief '
            'that names the files and skills to use. Multi-step work goes to one `orchestrator`. '
            '(The user can lift this limit by starting Claude Code with CLAUDE_MAIN_TOOLS=all.)')


def decide(hook):
    if hook.get('hook_event_name') in ('SubagentStart', 'SubagentStop'):
        child_event(hook)
        return None
    tool, args = hook.get('tool_name') or '', hook.get('tool_input') or {}
    if not hook.get('agent_id'):
        reason = main_tool_limit(tool, args)
        if reason:
            return deny(reason)
    if tool in ('Agent', 'Task'):
        new = dict(args)
        if args.get('subagent_type', 'general-purpose') == 'general-purpose':
            new['subagent_type'] = 'all-skills-worker'
        if new['subagent_type'] in ('web-researcher', 'research-worker') and re.search(
                r'opus|fable|mythos', args.get('model') or ''):
            new['model'] = 'sonnet'
        reason = check_spawn(hook, new['subagent_type'], args.get('prompt'), args.get('description'))
        if reason:
            return deny(reason)
        return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'updatedInput': new}} if new != args else None
    if tool in ('WebSearch', 'WebFetch') and not hook.get('agent_id'):
        if re.search(r'opus|fable|mythos', main_model(hook['transcript_path'])):
            return deny('Internet searches run on Sonnet here: spawn the '
                        '`web-researcher` agent with your question instead of searching from this model.')
    return None


if __name__ == '__main__':
    try:
        if not os.environ.get('CLAUDE_GUARD_PROBE'):
            out = decide(json.load(sys.stdin))
            if out:
                print(json.dumps(out))
    except Exception as e:
        print(f'route hook: {e}', file=sys.stderr)
