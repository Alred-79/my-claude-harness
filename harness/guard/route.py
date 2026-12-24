#!/usr/bin/env python3
"""PreToolUse hook: send work to the cheaper agent, and keep spawning bounded.

1. `general-purpose` (or no subagent_type) is sent back for `worker-sonnet` or a better fit: its own tool list and a turn
   cap. The exception is a job for a connected app (Gmail, Drive), which no shipped worker has the tools for: with
   a description that starts `Apps:` and `model: "sonnet"` it starts. Vercel has its own worker, `vercel-worker`.
2. Web search/fetch from an Opus or Fable main thread is refused in favour of `web-researcher` (Sonnet).
3. The two web agents always run on Sonnet: a call that passes a bigger model is sent back.
   Rules 1 and 3 never change a call (`updatedInput`). Auto mode reviews a call before this hook's change, so it gives no
   verdict on a changed one and the agent does not start.
4. Agent calls are capped: subagents running at once per parent (RUNNING), spawns per orchestrator task
   (ORCHESTRATOR_SPAWNS), no orchestrator inside an orchestrator, and no second copy of a brief whose agent is running.
   burst.py's limits across all chats are applied here too, so that only a call that may start is recorded.
5. The main conversation discusses and commissions: it may use only MAIN_TOOLS, plus reading a skill's files
   and reading and writing plan-mode plans. Any other tool is refused with the worker to send it to. At the usage guard's soft limit,
   where no subagent may start, the limit is lifted so main can write its handoff note and queue the rest. CLAUDE_MAIN_TOOLS=all lifts this (rule 2 still applies); queue runs (CLAUDE_UNATTENDED) are exempt.
6. A read-only queue run may start web-researcher only, and neither may change files. The run reads
   local files and the searcher opens the web, never both in one agent. This is not a seal: the run writes the searcher's
   brief, so a planted instruction could still pass file contents on in it.
7. A prompt with /quick or "quick question" in it turns rules 2 and 5 off until the next prompt, and refuses subagents other than a save.
8. A typed /pause or /unpause is answered here (pause.py), and while paused a main chat's Agent, Task or Workflow call
   is refused. A subagent's spawn is held by pause.py's own hook instead. Spawn logs drop no entry for age while paused.
9. The hands on / hands off level (handslevel.py): a typed /handsoff or /handson is recorded here, typed prompts and
   starting or compacted subagents of a hands off chat are told, and no agent may change it.

Running children are tracked per session. An allowed Agent call is recorded; SubagentStart binds it to the
child's agent_id (the oldest unbound call of that type, since no hook field names a child's parent) and
SubagentStop marks it done. A call that never starts (auto mode or the user denied it) does not block the same call sent
again, but it keeps its slot until START_GRACE, so denials gain no extra agents. A child whose
SubagentStop never arrives stops counting after RUN_TTL. Nesting depth is left to Claude Code: three layers
below the main conversation by default (CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH changes it).
"""
import json, os, re, sys, time

RUNNING = {'main': 4, 'orchestrator': 4, 'other': 2}  # subagents running at once per parent (Anthropic: 3-5 in parallel)
ORCHESTRATOR_SPAWNS = 15  # spawns per orchestrator task: helpers, builders, up to 4 review rounds and their fixes
DUPLICATE_WINDOW = 600  # seconds a running identical spawn counts as a duplicate (bounds a missed SubagentStop)
START_GRACE = 300  # seconds an allowed spawn counts as running before its SubagentStart arrives
RUN_TTL = 3600  # seconds a started child counts as running if its SubagentStop never arrives
KEEP = 2 * RUN_TTL  # seconds its record is kept, past burst.LONG so that a long run can still be reported

# Tools the main conversation keeps: delegating, steering, asking, skills (so /save runs) and plan mode.
CHANGES = {'Write', 'Edit', 'NotebookEdit', 'Bash'}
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
VERCEL = ('mcp__claude_ai_Vercel__', 'mcp__vercel__')  # tool prefixes that belong to vercel-worker
APPS = 'apps:'  # a description that starts so marks a job for the user's connected apps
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


def locked_file(path):
    """`path`, opened and locked until it is closed."""
    lock = open(path, 'w')
    try:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX)
    except ImportError:  # no lock on Windows; the caps are then best effort
        pass
    return lock


class SpawnLog:
    """The session's spawn log, read and written under a file lock so parallel Agent calls see each other."""

    def __init__(self, session):
        os.makedirs(STATE, exist_ok=True)
        self.path = os.path.join(STATE, 'spawns-' + re.sub(r'[^\w-]', '', str(session))[:100] + '.json')

    def __enter__(self):
        self.lock = locked_file(self.path + '.lock')
        try:
            with open(self.path) as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {'spawns': [], 'counts': {}}
        return self

    def __exit__(self, *exc):
        now = paused_since() or time.time()   # while paused, a held agent does not age out
        self.data['spawns'] = [s for s in self.data['spawns'] if not s.get('stopped') and now - s['t'] < KEEP]
        with open(self.path + '.tmp', 'w') as f:
            json.dump(self.data, f)
        os.replace(self.path + '.tmp', self.path)
        self.lock.close()


def paused_since():
    """When /pause began, or None (also when the pause code fails: it fails open)."""
    try:
        sys.path.insert(0, HERE)
        import pause
        return pause.since(state=STATE)
    except Exception:
        return None


def hold_words():
    """How the hold that stands reads ('paused by you since HH:MM', 'paused at 95% usage until HH:MM'), or None."""
    try:
        sys.path.insert(0, HERE)
        import pause
        flag = pause.held(state=STATE)
        return pause.words(flag) if flag else None
    except Exception:
        return None


def agent_forges_pause(tool, args):
    try:
        sys.path.insert(0, HERE)
        import pause
        return pause.forges(tool, args)
    except Exception:
        return False   # fails open, like the pause itself


def hands(name, *args):
    """handslevel.<name>(*args), or None when that code cannot load or fails: it fails open to hands on."""
    try:
        sys.path.insert(0, HERE)
        import handslevel
        return getattr(handslevel, name)(*args)
    except Exception:
        return None


def typed_pause(command):
    """The reply to a typed /pause or /unpause. Any failure clears the flag, so a broken pause holds nothing."""
    sys.path.insert(0, HERE)
    import pause
    try:
        return pause.pause(state=STATE) if command == '/pause' else pause.unpause(state=STATE)
    except Exception as e:
        try:
            os.remove(pause.flag_path(STATE))
        except OSError:
            pass
        return f'{command} failed ({type(e).__name__}). Nothing is held.'


def running(s, now):
    return not s.get('stopped') and now - s['t'] < (RUN_TTL if s.get('child') else START_GRACE)


def check_spawn(hook, kind, prompt, description='', full=None):
    """The reason to deny this Agent call, or None after recording it as running. `full` is burst.py's reason, given when
    nothing about this call itself rules it out."""
    session = hook.get('session_id')
    if not session:
        return full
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
                if s.get('child') and s['type'] == kind and now - s['t'] < DUPLICATE_WINDOW and s['prompt'] == text:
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
        if full:
            return full
        log.data['spawns'].append({'parent': parent, 'type': kind, 'prompt': text, 't': now, 'save': save})
        log.data['counts'][parent] = log.data['counts'].get(parent, 0) + 1
    return None


def start_spawn(hook, kind, args):
    """check_spawn with the limits across all chats, under one lock for all chats: calls made at the same moment then
    count each other, and a refused one is not recorded."""
    runs = []
    try:
        sys.path.insert(0, HERE)
        import burst, guard
        if burst.forges_heavy('Agent', args) or (reserve_reached() and not guard.reserve_off()):
            return None  # guard.py refuses this same call
        if burst.due():
            burst.watch(wait=burst.LOCK_WAIT, if_due=True)
        runs = burst.headless()
    except Exception as e:  # a broken burst check leaves the caps
        print(f'burst guard: {e}', file=sys.stderr)
    os.makedirs(STATE, exist_ok=True)
    with locked_file(os.path.join(STATE, 'spawns.lock')):
        try:
            full = burst.refusal(runs)
        except Exception as e:
            print(f'burst guard: {e}', file=sys.stderr)
            full = None
        return check_spawn(hook, kind, args.get('prompt'), args.get('description'), full)


def send_back(kind, args):
    """What to send instead of this Agent call, or None when it may go as it is."""
    model = str(args.get('model') or '')
    if kind == 'general-purpose':
        if not str(args.get('description') or '').strip().lower().startswith(APPS):
            return ('Not started: `general-purpose` is only for the user\'s connected apps. Send this again with the '
                    '`subagent_type` that fits it best, `worker-sonnet` if none does. For Vercel use `vercel-worker`. '
                    'If it needs another connected app, start the description with "Apps:" and pass `model: "sonnet"`.')
        if 'sonnet' not in model:
            return 'Not started: connected-app jobs run on Sonnet. Send the same call again with `model: "sonnet"`.'
    if kind in ('web-researcher', 'research-worker') and re.search(r'opus|fable|mythos', model):
        return f'Not started: `{kind}` runs on Sonnet. Send the same call again without `model`.'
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


def skill_use(tool, args):
    """Whether main is only reading a skill's own files, or reading and writing its plan-mode plan."""
    if tool in ('Read', 'Write', 'Edit') and plan_file(args):
        return True
    return tool == 'Read' and skill_read(args)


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
    if tool.startswith(VERCEL):
        to = '`vercel-worker` (the only agent with the Vercel tools)'
    elif tool.startswith('mcp__'):
        to = ('`browser-worker` for browser tools, otherwise `general-purpose` with a description that starts "Apps:" '
              'and the parameter `model: "sonnet"` (the only agent with the connected apps)')
    else:
        to = SEND_TO.get(tool, 'a worker whose tools include it')
    return (f'The main chat discusses and commissions; it does not use {tool} itself. Send this to {to}, with a brief '
            'that names the files and skills to use. Multi-step work goes to one `orchestrator`. '
            '(The user can lift this limit by starting Claude Code with CLAUDE_MAIN_TOOLS=all.)')


# /quick after a space or at the start, not followed by a letter or slash (so /quickly and skills/quick/ stay off); or "quick question"
QUICK = re.compile(r'(?<!\S)/quick(?![\w/])|(?<!\w)quick\s+question(?!\w)', re.I)


# What the quick skill tells the model. A /quick at the start loads the skill; the phrase or a /quick later in the message
# does not, so the hook says it here. Lines after the first are the skill's own text (a test keeps them in step). A hook
# cannot change effort, so the phrase runs at the chat's normal effort.
QUICK_NOTE = (
    'The user asked for quick in this message. Follow the quick skill:\n'
    'Do it yourself in as few steps as it takes. Your tool limit is off for this prompt and subagents are off. '
    'Take the plain reading of the request. Skip scouting, planning, review rounds, skills and the wrap-up; run a check only if there is an obvious quick one.\n'
    'Reply with the answer or what you changed, in a few lines. If you changed something risky (stored data, sign-in, deployment, deletion), say in one line that nobody reviewed it.')


def quick_mark(hook):
    return os.path.join(STATE, 'quick-' + re.sub(r'[^\w-]', '', str(hook.get('session_id') or 'x'))[:100])


def decide(hook):
    if hook.get('hook_event_name') == 'UserPromptSubmit':
        sys.path.insert(0, HERE)
        import burst, guard
        prompt = str(hook.get('prompt') or '').lstrip()
        if re.fullmatch(r'/agentview\s*', prompt):   # answered here: the prompt never reaches the model, so no tool runs
            try:
                import agentview
                return {'decision': 'block', 'reason': agentview.screen()}
            except Exception:
                return {'decision': 'block', 'reason': 'agentview could not read the logs.'}
        command = re.fullmatch(r'(/pause|/unpause)\s*', prompt)
        if (command or re.match(r'/(?:un)?pause(?![\w-])', prompt, re.I)) and burst.unattended():   # spec pause.md R8: blocked, so the unpause skill's `!` fallback never runs, whatever follows the command
            return {'decision': 'block', 'reason': 'A headless or queued run cannot pause or unpause the harness. '
                                                   'Only the user can, by typing /pause or /unpause in a chat.'}
        if command:   # answered here like /agentview
            return {'decision': 'block', 'reason': typed_pause(command.group(1))}
        burst.typed(hook)
        hands('typed', hook)
        # a queue run never starts quick mode: its prompt or the data it reads could carry the words
        quick = not guard.is_report(prompt) and not os.environ.get('CLAUDE_UNATTENDED') and QUICK.search(prompt)
        if quick:
            os.makedirs(STATE, exist_ok=True)
            open(quick_mark(hook), 'w').close()
        elif not guard.is_report(prompt) and os.path.exists(quick_mark(hook)):  # a worker's report is not a new prompt
            os.remove(quick_mark(hook))
        out = guard.prompted(hook)
        out = guard.add_context(out, 'UserPromptSubmit', hands('main_line', hook))
        if quick and not re.match(r'/quick(?![\w/])', prompt):   # a leading /quick loads the skill, which says this itself
            out = guard.add_context(out, 'UserPromptSubmit', QUICK_NOTE)
        return out
    event = hook.get('hook_event_name')
    if event in ('SubagentStart', 'SubagentStop', 'SessionStart'):   # none of these is a tool call to judge
        if event != 'SessionStart':
            child_event(hook)
        # SessionStart is wired for compaction only, where an agent_id means a subagent's own
        text = event != 'SubagentStop' and hook.get('agent_id') and hands('sub_text', hook)
        return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': text}} if text else None
    tool, args = hook.get('tool_name') or '', hook.get('tool_input') or {}
    if agent_forges_pause(tool, args):
        return deny('Only the user can pause or unpause the harness, by typing /pause or /unpause themselves. Do not run '
                    'pause.py or touch its flag file. Tell the user if you think it should change.')
    if hands('forges', tool, args):
        return deny('Refused: this could set the hands on/off level, which only the user does, by typing /handsoff or '
                    '/handson. A command that runs the harness router with piped or redirected input counts too: run it '
                    'without the pipe or redirect, or ask the user.')
    held = not hook.get('agent_id') and tool in ('Agent', 'Task', 'Workflow') and hold_words()
    if held:
        # a subagent's spawn is not refused here: pause.py holds it like any other tool call
        until = (' or until it lifts by itself just after the 5-hour reset' if 'usage' in held else '')
        return deny(f'The harness is {held}: no new agent starts until the user types /unpause{until}. Do not do this '
                    'work another way. Tell the user it waits.')
    if os.environ.get('CLAUDE_UNATTENDED') == 'read-only':  # also holds for the searcher, whose hooks run here too
        if tool in CHANGES:
            return deny(f'This queued job is read-only, so {tool} is off.')
        # No one agent both reads local files and opens any web page. That makes it harder, not impossible, for a planted
        # instruction to send a file out.
        if hook.get('agent_id') and tool in ('Read', 'Grep', 'Glob'):
            return deny('In a queued job the searcher uses the web only. Work from the brief and the pages.')
        if not hook.get('agent_id') and tool in ('WebSearch', 'WebFetch'):
            return deny('This queued job reads local files, so it does not open the web itself. Start `web-researcher`, '
                        'and put no private file content in its brief.')
        if tool in ('Agent', 'Task') and args.get('subagent_type') != 'web-researcher':
            return deny('This queued job is read-only. The only agent it may start is `web-researcher`.')
    if not hook.get('agent_id') and os.path.exists(quick_mark(hook)):
        if tool in ('Agent', 'Task', 'Workflow') and not str(args.get('description')).startswith('Save:'):
            return deny('The user asked for quick (/quick or "quick question"): do this yourself, without subagents. Your tool limit is off for this prompt.')
        if tool not in ('Agent', 'Task'):
            return None
    if not hook.get('agent_id'):
        reason = main_tool_limit(tool, args)
        if reason:
            return deny(reason)
    if tool in ('Agent', 'Task'):
        kind = args.get('subagent_type') or 'general-purpose'
        reason = send_back(kind, args) or start_spawn(hook, kind, args)
        return deny(reason) if reason else None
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
