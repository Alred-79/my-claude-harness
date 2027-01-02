#!/usr/bin/env python3
"""PreToolUse hook: send work to the cheaper agent, and keep spawning bounded.

1. `general-purpose` (or no subagent_type) is sent back for `worker-sonnet` or a better fit: its own tool list and a turn
   cap. The exception is a job for a connected app (Gmail, Drive), which no shipped worker has the tools for: with
   a description that starts `Apps:` and `model: "sonnet"` it starts. Vercel has its own worker, `vercel-worker`.
2. Web search/fetch from an Opus or Fable main thread is refused in favour of `web-researcher` (Sonnet).
3. The two web agents always run on Sonnet: a call that passes another model than `sonnet` or `haiku`, or none, is
   sent back to pass `model: "sonnet"`. So is a `browser-worker` call that passes another model than those two.
   Rules 1 and 3 never change a call (`updatedInput`). Auto mode reviews a call before this hook's change, so it gives no
   verdict on a changed one and the agent does not start.
4. Agent calls are capped: subagents running at once per parent (RUNNING), spawns per orchestrator task
   (ORCHESTRATOR_SPAWNS), no orchestrator inside an orchestrator, and no second copy of a brief whose agent is running.
   One main chat runs at most ORCHESTRATORS_AT_ONCE `orchestrator` subagents at once and at most AGENTS_AT_ONCE agents that
   it started itself, those orchestrators included, "Retry:" included. Each chat is counted alone, and what its agents
   start counts toward neither. A save takes no slot. A started one keeps its slot past RUN_TTL while its transcript or a child's
   still changes within RUN_TTL. One that was interrupted (TaskStop) or ended on a usage limit, and what stopped with
   it, stop counting at once: no hook fires for that, so the end of its transcript is read. A child that works on after that stop still counts (live()).
   A main chat's SendMessage that would restart its own stopped agent is held to the same limits (restart_full).
   Only the main chat starts an orchestrator. One near its limit ends on a block that opens `HANDOFF: <plan path>`, and
   the main chat starts the next one from it, so a chain is one running agent and one slot.
   burst.py's limit across all chats (AT_ONCE) and its burst check are applied here too, so that only a call that may start is recorded.
5. The main conversation discusses and commissions: it may use only MAIN_TOOLS, plus reading a skill's files
   and reading and writing plan-mode plans. Any other tool is refused with the worker to send it to. At the usage guard's soft limit,
   where no subagent may start, the limit is lifted so main can write its handoff note and queue the rest. CLAUDE_MAIN_TOOLS=all lifts this (rule 2 still applies); queue runs (CLAUDE_UNATTENDED) are exempt.
6. A read-only queue run may start web-researcher only, and neither may change files. The run reads
   local files and the searcher opens the web, never both in one agent. This is not a seal: the run writes the searcher's
   brief, so a planted instruction could still pass file contents on in it.
7. A message with /quick as its first or last word, or "quick question" in it, lifts rules 2 and 5 for the reply to this
   message and no other, and refuses subagents other than a save. The reply is known by its prompt_id: a call without
   one keeps the limits. /quick alone is answered here and lifts nothing.
8. A typed /pause or /unpause is answered here (pause.py), and while paused a main chat's Agent, Task or Workflow call
   is refused. A subagent's spawn is held by pause.py's own hook instead. Spawn logs drop no entry for age while paused.
9. The hands on / hands off level (handslevel.py): a typed /handsoff or /handson is recorded here, typed prompts and
   starting or compacted subagents of a hands off chat are told, and no agent may change it.
10. An orchestrator's Bash command that reaches the network (curl, wget, nc, ssh to a remote host, an interpreter
   one-liner that opens a socket, /dev/tcp and so on) is refused in favour of `web-researcher`. Calls to localhost,
   127.0.0.1 and ::1 pass. Wrappers, quoting, sh -c, eval and substitutions are read through. A command the check cannot
   read, one longer than NET_CAP, or an error inside the check refuses. This is a nudge for inline commands, not a
   boundary: a script file the orchestrator writes and then runs is not read.
11. The main chat and orchestrators may not start `web-fetch`: they spawn `web-researcher`, which searches and reads.
   This holds under /quick and CLAUDE_MAIN_TOOLS=all too. Other workers keep `web-fetch` and their own web tools.
12. Every Agent or Task call that starts a harness agent passes `model`, picked by the parent for the task (MODEL_PICK).
   A missing, empty or non-string model is sent back. Harness agents are HARNESS_AGENTS: the files in agents/ and the
   two kept in skill folders, and so does Claude Code's `claude` (MODEL_DUE). Its other own agents (fork, Plan,
   claude-code-guide, statusline-setup, web-fetch) need none.
   The frontmatter pin stays only as a fallback.
13. An orchestrator whose brief names a project folder outside the working folders is told at its start that edits there
   raise a permission prompt and which setting stops that (folder_note). Nothing is refused for it.

14. A main chat's job that a limit on agents at once refused is noted (hold_job), and the user's next message names it to
   the model once (held_line). It leaves when it is sent, dropped or a day old. No hook sends it.
15. An Agent or Task call whose `model` is Opus, Fable or Mythos, of any type, needs a reason line in its prompt
   (opus_reason, OPUS_REFUSAL), checked against the spawn log or the user's typed prompts (note_choice). It fails open.
   While /heavy is on none is needed, and a stopped agent that had Opus only from it takes no message after (heavy_over).
   At the usage reserve no message restarts a stopped or interrupted agent, whoever sends it (reserve_over).

Running children are tracked per session. An allowed Agent call is recorded; SubagentStart binds it to the
child's agent_id (the oldest unbound call of that type, since no hook field names a child's parent) and
SubagentStop marks it done. A resumed agent starts again under its old id and gets its own record back. A call that never starts (auto mode or the user denied it) does not block the same call sent
again, but it keeps its slot until START_GRACE, so denials gain no extra agents. A child whose
SubagentStop never arrives stops counting after RUN_TTL. Nesting depth is left to Claude Code: three layers
below the main conversation by default (CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH changes it).
"""
import bisect, hashlib, itertools, json, os, re, stat, sys, time

RUNNING = {'orchestrator': 10, 'other': 2}  # subagents running at once per parent; a main chat's limits are the next two
ORCHESTRATORS_AT_ONCE = 8  # orchestrators one main chat runs at once
AGENTS_AT_ONCE = 10  # agents one main chat started itself, orchestrators included and saves not, at once
ORCHESTRATOR_SPAWNS = 15  # spawns per orchestrator task: helpers, builders, up to 4 review rounds and their fixes
DUPLICATE_WINDOW = 600  # seconds a running identical spawn counts as a duplicate (bounds a missed SubagentStop)
START_GRACE = 300  # seconds an allowed spawn counts as running before its SubagentStart arrives
RUN_TTL = 3600  # seconds a started child counts as running if its SubagentStop never arrives
KEEP = 2 * RUN_TTL  # seconds its record is kept, past burst.LONG so that a long run can still be reported
ENDED = 200  # records of ended agents a chat's log keeps, for the ones that are resumed
INTERRUPTED = '[Request interrupted by user'  # how the last row of a stopped agent's transcript starts
TAIL = 65536  # bytes read from the end of a transcript to find that row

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
CHROME = 'mcp__claude-in-chrome__'  # the user's own Chrome, which only general-purpose reaches
VERCEL = ('mcp__claude_ai_Vercel__', 'mcp__vercel__')  # tool prefixes that belong to vercel-worker
# Rule 12: every agent the harness ships, lowercased (a test keeps this equal to agents/ plus the one below).
HARNESS_AGENTS = frozenset({
    'browser-worker', 'data-worker', 'engineering-worker', 'explore', 'frontend-worker', 'orchestrator',
    'research-worker', 'review-worker', 'security-worker', 'vercel-worker', 'web-researcher', 'worker-haiku',
    'worker-opus', 'worker-sonnet', 'writing-worker',
    'hypothesis-investigator',   # skills/fix-issue/agents/, a brief the skill pastes, covered in case it is installed
})
WEB_AGENTS = ('web-researcher', 'research-worker')
MODEL_DUE = HARNESS_AGENTS | {'claude'}  # rule 12
MODEL_PICK = ('Not started: pass `model` for `{kind}`, picked by the task: `haiku` for a decided edit or lookup, '
              '`sonnet` by default, `opus` only with an `Opus:` reason line in the prompt. Send the same call again '
              'with it.')
OPUS_MODEL = re.compile(r'opus|fable|mythos')
OPUS_LINE = re.compile(r'^[ \t]*Opus:[ \t]*(retry|decision|guard-review|user)\b(.*)$', re.M)
OPUS_REFUSAL = ('Not started: `{model}` needs a reason that checks out. Pass `model: "sonnet"` instead, or put one of '
                'these lines in the prompt, on a line of its own without the dash:\n'
                '- Opus: retry "<description of the failed spawn>": <what was tried and how it failed>\n'
                '- Opus: decision: <what is unclear> | if wrong: <what it costs>\n'
                '- Opus: guard-review: <what the code deletes or guards>\n'
                '- Opus: user "<the user\'s words>"\n'
                'Fill the <...> parts in your own words. A retry names a Sonnet run of this chat that has ended. '
                'Only `review-worker` and `security-worker` may use guard-review.')
UNFILLED = re.compile('|'.join(map(re.escape, (   # only the placeholders the refusal and routing.md show
    '<description of the failed spawn>', '<what was tried and how it failed>', '<what is unclear>', '<what it costs>',
    '<what the code deletes or guards>', "<the user's words>", '<...>'))))
# A `user` quote is negated when one of these, any "n't" word or "instead of" is anywhere before the model name in its
# clause, outside the positive idioms of `excused`.
NEGATORS = frozenset(('not no never neither nor stop without avoid quit cannot dont doesnt didnt isnt arent aint cant wont '
                      'wouldnt shouldnt couldnt mustnt neednt').split())
OPUS_SAID_NO = ('Not started: the user said no to Opus, in the quoted words or in a later message, so `{model}` is refused. '
                'Pass `model: "sonnet"`, or the user types `use opus` again.')
# A later message takes an earlier yes back only with a negated clause that reads as an instruction: it starts, after
# LEAD words, with ORDER, and is no question.
LEAD = frozenset(('actually ok okay please pls and so but now also wait hey sorry claude then just yes oh well from on '
                  'going forward again make sure be').split())
ORDER = re.compile(r"(?:don'?t|never|stop|quit|avoid|without|use|run|spawn|start|switch|go|keep|send|put|launch|do not"
                   r"|let'?s not|i (?:don'?t|do not|never) want|i said (?:no|don'?t|do not|never|stop)"
                   r"|(?:can|could|would) you (?:please )?(?:stop|not)"
                   r"|you (?:shouldn'?t|should not|can'?t|cannot|must not|mustn'?t|may not|won'?t|will not|are not allowed))(?!\S)"
                   r"|no (?:(?:more|agents?|workers?|subagents?|on) )*(?=\S*(?:opus|fable|mythos))"
                   r"|not (?=\S*(?:opus|fable|mythos))")
# Words after "for" or "on" that name no job of its own, so the "no" is for everything.
NO_JOB = frozenset(('for on now the a an this that these those it anything any everything all rest of session chat moment today '
                    'time being more ever again please agents agent subagents workers worker work job jobs task tasks '
                    'stuff things anymore me my our cost costs money reason reasons budget').split())
RESERVE_OVER = ('Not sent: usage is at the reserve mark, and this message would restart a stopped agent. Wait for the '
                'reset, or let the user lift the reserve with /override.')
HEAVY_OVER = ('Not sent: this agent had Opus only because of /heavy, which has ended. Start a fresh one with '
              '`model: "sonnet"` and give it what is left to do.')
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


def unchecked(path):
    """Whether the path cannot be checked: it holds a NUL byte or a lone surrogate, which Node writes as U+FFFD while
    Python turns U+DC80 to U+DCFF into raw bytes. A missing, over long or looping path can be checked."""
    if re.search('[\ud800-\udfff]', path):
        return True
    try:
        os.lstat(os.path.expanduser(path))
    except ValueError:
        return True
    except OSError:
        pass
    return False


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
            self.data = {}
        if not (isinstance(self.data, dict) and isinstance(self.data.get('spawns'), list)
                and isinstance(self.data.get('counts'), dict)):
            self.data = {'spawns': [], 'counts': {}}
        for part in ('spawns', 'ended'):   # an odd record would break every later check of this chat
            kept = self.data.get(part)
            self.data[part] = sound(kept) if isinstance(kept, list) else []
        return self

    def __exit__(self, *exc):
        now = paused_since() or time.time()   # while paused, a held agent does not age out
        spawns, kept, ended = self.data['spawns'], [], self.data.get('ended') or []
        for s in spawns:
            if not s.get('stopped') and (now - s['t'] < KEEP or busy_on(s, spawns, now)):
                kept.append(s)
            elif s.get('child'):
                ended.append(dict(s, prompt=''))   # child_event gives it back if this agent is resumed
        self.data.update(spawns=kept, ended=ended[-ENDED:])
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
    """(the reply to a typed /pause or /unpause, whether it failed). Any exception clears the flag, so a broken pause holds
    nothing. A /pause that could not write returns normally, and is told by the user's hold not standing after it."""
    sys.path.insert(0, HERE)
    import pause
    try:
        if command == '/unpause':
            return pause.unpause(state=STATE), False
        text = pause.pause(state=STATE)
        return text, (pause.held(state=STATE) or {}).get('reason') != 'user'
    except Exception as e:
        try:
            os.remove(pause.flag_path(STATE))
        except OSError:
            pass
        return f'{command} failed ({type(e).__name__}). Nothing is held.', True


def answered(head, text):
    """The answer to a typed command, given in the model's place. Claude Code shows a block as a hook blocking the prompt,
    so `head` first names what follows, and the typed prompt is left out of the message."""
    return {'decision': 'block', 'reason': head + text,
            'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'suppressOriginalPrompt': True}}


def running(s, now):
    return not s.get('stopped') and now - s['t'] < (RUN_TTL if s.get('child') else START_GRACE)


def interrupted(s, limits=False):
    """Whether a started agent was stopped (TaskStop, Esc), for which no SubagentStop arrives: the last user or assistant
    row of its transcript is the interrupt marker, written after its last resume. When that cannot be told, it was not.
    With `limits`, one that ended on a usage limit counts too, as no SubagentStop arrives for that either. Another API
    error does not, since an agent may carry on after one by itself."""
    log = s.get('log')
    if not (s.get('child') and isinstance(log, str) and log):
        return False
    try:
        with open(log, 'rb') as f:
            start = max(0, f.seek(0, os.SEEK_END) - TAIL)
            f.seek(start)
            lines = f.read().split(b'\n')
            written = os.fstat(f.fileno()).st_mtime
        if written <= s.get('woke', 0):   # resumed, and the message that woke it is not written yet
            return False
        for line in reversed(lines[1:] if start else lines):   # the first may be cut off
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get('type') in ('user', 'assistant'):
                if limits and row.get('isApiErrorMessage') is True and row.get('error') == 'rate_limit':
                    return True
                content = row['message']['content']
                return (row['type'] == 'user' and isinstance(content, list) and bool(content)
                        and all(c.get('type') == 'text' for c in content) and content[0]['text'].startswith(INTERRUPTED))
    except Exception:
        pass
    return False


def sound(spawns):
    """The spawn records that make sense. An odd one in a log is skipped alone."""
    return [s for s in spawns if isinstance(s, dict) and isinstance(s.get('t'), (int, float))
            and all(isinstance(s.get(k), (str, type(None))) for k in ('child', 'parent'))]


def written(s):
    """When this agent's transcript last changed, 0 when that cannot be told."""
    try:
        return os.path.getmtime(s['log'])
    except (KeyError, TypeError, ValueError, OSError):
        return 0


def live(spawns):
    """The spawn records without the agents that were interrupted or ended on a usage limit and what stopped with them,
    spawns still waiting to start too. An agent under a stopped one works on, and counts with all under it, when its transcript changed or it was started after
    that stop. One that works on but writes nothing, as in a long command, is missed until its next row."""
    spawns = sound(spawns)
    gone = {s['child']: written(s) for s in spawns if interrupted(s, limits=True)}   # each stopped agent and when it stopped

    def ended(s):
        stop = gone.get(s.get('parent'))
        return stop is not None and max(s['t'], written(s)) <= stop
    found = True
    while found:
        found = {s['child']: gone[s['parent']] for s in spawns if s.get('child') and s['child'] not in gone and ended(s)}
        gone.update(found)
    return [s for s in spawns if s.get('child') not in gone and not ended(s)]


def busy_on(s, spawns, now):
    """Whether a started, unstopped child or any child under it wrote its transcript within RUN_TTL. A stat per
    transcript, never a read. A record with no transcript path, or any error, says no (fails open)."""
    try:
        todo, seen = [s], set()
        while todo:
            one = todo.pop()
            child = one.get('child') if isinstance(one, dict) else None
            if not child or one.get('stopped') or child in seen:
                continue
            seen.add(child)
            log = one.get('log')
            if isinstance(log, str) and log:
                try:
                    if now - os.path.getmtime(log) < RUN_TTL:
                        return True
                except OSError:
                    pass
            todo += [c for c in spawns if isinstance(c, dict) and c.get('parent') == child]
    except Exception:
        return False
    return False


def active(s, spawns, now):
    """Whether a spawn record counts as running, by its age or, past RUN_TTL, by what it or a child under it (in `spawns`,
    its chat's log) still writes."""
    return running(s, now) or busy_on(s, spawns, now)


NESTED_ORCHESTRATOR = ('Not started: only the main chat starts an orchestrator. Do the work with workers yourself. If you are '
                       'near your limit, end your turn on a block whose first line is `HANDOFF: <plan path>` and the '
                       'main chat starts the next one from it.')


def agent_type(name):
    """An agent type as compared here: a requested `subagent_type` or a hook's `agent_type`, trimmed and lowercased."""
    return str(name or '').strip().lower()


ORCHESTRATORS_FULL = ('Not started: this chat already runs {n} orchestrators and the limit is {cap} per chat. Running: {what}. '
                      'Wait until one finishes, then send it again.')
AGENTS_FULL = ('Not started: this chat already runs {n} agents that it started itself and the limit is {cap} per chat, '
               'orchestrators included. Running: {what}. Wait until one finishes, then send it again.')
IDLE_LOG = 86400  # seconds after which another chat's unwritten spawn log is skipped unread
HELD_FOR = 86400  # seconds a refused job stays noted
NAMED, NAME_LENGTH = 6, 40  # a refusal names at most this many running agents, each cut to this many characters


def names(spawns):
    """What these spawn records are doing, short enough for a refusal: their descriptions, or the type without one."""
    said = [' '.join(str(s.get('desc') or s.get('type') or 'agent').split()) for s in spawns]
    said = [n if len(n) <= NAME_LENGTH else n[:NAME_LENGTH - 3].rstrip() + '...' for n in said]
    more = len(said) - NAMED
    return ', '.join(said[:NAMED]) + (f' and {more} more' if more > 0 else '')


def is_main_agent(s, now, spawns=()):
    """Whether a spawn record is a running agent that a main chat started itself (not a save). A started one keeps its
    place past RUN_TTL while it or a child under it (in `spawns`, its chat's log) still writes its transcript."""
    return (isinstance(s, dict) and s.get('parent') == 'main' and not s.get('save')
            and isinstance(s.get('t'), (int, float)) and active(s, spawns, now))


def main_agents(spawns, now):
    """The running agents that a main chat started itself, from the spawn records of its own log."""
    spawns = sound(spawns)
    return [s for s in live(spawns) if is_main_agent(s, now, spawns)]


def main_full(kind, spawns, now):
    """Why a main chat with these spawn records may not have one more running agent of this type, or None."""
    going = main_agents(spawns, now)
    heads = [s for s in going if s.get('type') == 'orchestrator']
    if kind == 'orchestrator' and len(heads) >= ORCHESTRATORS_AT_ONCE:
        return ORCHESTRATORS_FULL.format(n=len(heads), cap=ORCHESTRATORS_AT_ONCE, what=names(heads))
    if len(going) >= AGENTS_AT_ONCE:
        return AGENTS_FULL.format(n=len(going), cap=AGENTS_AT_ONCE, what=names(going))
    return None


def run_of(records, to):
    """The record a message to `to` reaches: the agent with that id, else the latest one started with that name."""
    if not to:
        return None
    return (next((s for s in records if s.get('child') == to), None)
            or max((s for s in records if s.get('child') and s.get('name') == to), key=lambda s: s['t'], default=None))


def reserve_over(hook, to):
    """Why a message may not restart the stopped agent `to` at the usage reserve, or None. guard.py refuses only new
    agents there. Any error lets it through."""
    try:
        if not reserve_reached():
            return None
        import guard   # reserve_reached put HERE on the path
        if guard.reserve_off():
            return None
        with open(SpawnLog(hook.get('session_id')).path) as f:
            data = json.load(f)
        known = run_of(sound(data['spawns']) + sound(data.get('ended') or [])[::-1], to)
        if not known or not (known.get('stopped') or interrupted(known, limits=True)):
            return None
        return RESERVE_OVER
    except Exception:
        return None


def restart_full(hook, to):
    """Why a main chat's message may not restart its own stopped agent `to` now, or None. A running, unknown or unclear
    target goes through, and so does any error. It only reads the log, so two restarts sent at once may both pass."""
    try:
        with open(SpawnLog(hook.get('session_id')).path) as f:
            data = json.load(f)
        spawns, now = sound(data['spawns']), time.time()
        known = run_of(spawns + sound(data.get('ended') or [])[::-1], to)
        if (not known or known.get('parent') != 'main' or known.get('save')
                or not (known.get('stopped') or interrupted(known, limits=True))):
            return None
        reason = main_full(known.get('type'), spawns, now)
        if not reason:
            sys.path.insert(0, HERE)
            import burst
            runs = burst.headless()
            if len(burst.subagents()) + len(runs) >= burst.AT_ONCE:
                reason = burst.refusal(runs)
            reason = reason or burst.full()   # a full disk stops a restart as it stops a new agent (wipe.md R16)
        return reason
    except Exception:
        return None


def heavy_over(hook, to):
    """Why a message may not restart the stopped agent `to`, which had its Opus model only from a /heavy that has ended,
    or None. Any error lets it through."""
    try:
        with open(SpawnLog(hook.get('session_id')).path) as f:
            data = json.load(f)
        known = run_of(sound(data['spawns']) + sound(data.get('ended') or [])[::-1], to)
        if not known or not known.get('heavy') or not (known.get('stopped') or interrupted(known, limits=True)):
            return None
        sys.path.insert(0, HERE)
        import burst
        return None if burst.in_force('heavy.json') else HEAVY_OVER
    except Exception:
        return None


def running_count(hook):
    """One line with this chat's running count when one of its limits is close, else None. It only reads the log: SpawnLog
    would write it again and make it look fresh. Fails open."""
    try:
        with open(SpawnLog(hook.get('session_id')).path) as f:
            going = main_agents(json.load(f)['spawns'], time.time())
        heads = sum(s.get('type') == 'orchestrator' for s in going)
        if heads < ORCHESTRATORS_AT_ONCE - 1 and len(going) < AGENTS_AT_ONCE - 1:
            return None
        return (f'Running now in this chat: {heads} of {ORCHESTRATORS_AT_ONCE} orchestrators and {len(going)} of '
                f'{AGENTS_AT_ONCE} agents, those orchestrators included.')
    except Exception:
        return None


def rules_changed(hook):
    """context.py's line for a chat whose rules changed since it loaded them, or None. Fails open."""
    try:
        sys.path.insert(0, HERE)
        import context
        return context.changed(hook)
    except Exception:
        return None


# The notes of refused jobs, of all chats in one file. Whoever writes it holds spawns.lock.

def held_notes():
    """The notes no older than HELD_FOR. A broken file counts as empty, and an odd note as none."""
    try:
        with open(os.path.join(STATE, 'held-jobs.json')) as f:
            notes = json.load(f)
        return [n for n in notes if isinstance(n, dict) and isinstance(n.get('id'), int) and isinstance(n.get('chat'), str)
                and isinstance(n.get('description'), str) and isinstance(n.get('t'), (int, float))
                and abs(time.time() - n['t']) < HELD_FOR]
    except Exception:
        return []


def held_jobs():
    """The jobs of all chats that a limit on agents at once refused and that wait to be sent again."""
    return [{k: n[k] for k in ('id', 'chat', 'description', 't')} for n in held_notes()]


def keep_notes(notes):
    path = os.path.join(STATE, 'held-jobs.json')
    with open(path + '.tmp', 'w') as f:
        json.dump(notes, f)
    os.replace(path + '.tmp', path)


def one_line(description):
    return ' '.join(str(description or '').split())[:100]


def brief_hash(text):
    return hashlib.sha256(text.encode('utf-8', 'replace')).hexdigest()


def hold_job(hook, kind, text, description):
    """Note a main chat's job that a limit on agents at once refused, unless it is noted or nobody attends the run. `text`
    is its prompt with single spaces, of which only the hash is kept. Never raises: the refusal stands without a note."""
    try:
        sys.path.insert(0, HERE)
        import burst
        notes, chat, mark = held_notes(), str(hook.get('session_id')), brief_hash(text)
        if any(n['chat'] == chat and n.get('hash') == mark for n in notes) or burst.unattended():   # ps last
            return
        keep_notes(notes + [{'id': max((n['id'] for n in notes), default=0) + 1, 'chat': chat, 't': time.time(),
                             'description': one_line(description) or kind, 'hash': mark}])
    except Exception as e:
        print(f'held jobs: {e}', file=sys.stderr)


def job_sent(hook, text, description):
    """Take a job that starts now off the notes: the one with its prompt, or the chat's only one with its description."""
    try:
        notes, chat, mark = held_notes(), str(hook.get('session_id')), brief_hash(text)
        mine = [n for n in notes if n['chat'] == chat]
        sent = [n for n in mine if n.get('hash') == mark]
        if not sent:
            sent = [n for n in mine if n['description'] == one_line(description)]
        if len(sent) == 1:
            keep_notes([n for n in notes if n is not sent[0]])
    except Exception as e:
        print(f'held jobs: {e}', file=sys.stderr)


def held_line(hook, quick):
    """UserPromptSubmit: drop the jobs the user names with `drop held-<n>` at the start of a line, of any chat, and one
    line for the model with those and this chat's jobs not told yet, or None. Under /quick no agent may start, so the
    telling waits. Fails open."""
    try:
        sys.path.insert(0, HERE)
        import burst, guard
        if hook.get('agent_id') or guard.is_report(hook.get('prompt')) or not held_notes() or burst.unattended():   # ps last
            return None
        named = {int(i) for i in re.findall(r'^[ \t]*(?:please[ \t]+)?drop[ \t]+held-(\d{1,9})(?![\w-])',
                                            str(hook.get('prompt') or ''), re.I | re.M)}
        with locked_file(os.path.join(STATE, 'spawns.lock')):
            notes = held_notes()
            gone = [n for n in notes if n['id'] in named]
            notes = [n for n in notes if n['id'] not in named]
            new = [n for n in notes if n['chat'] == str(hook.get('session_id')) and not n.get('told') and not quick]
            if not gone and not new:
                return None
            for n in new:
                n['told'] = True
            keep_notes(notes)
        def say(some):
            return ', '.join(f'held-{n["id"]} ({n["description"]})' for n in some)
        said = [f'Dropped, as the user asked: {say(gone)}. Do not send it again.'] if gone else []
        if new:
            said.append(f'Refused earlier because too many agents were running, and not started since: {say(new)}. Send each '
                        'again if there is room and it is still wanted. The user drops one by writing '
                        f'`drop held-{new[0]["id"]}` at the start of a message.')
        return ' '.join(said)
    except Exception as e:
        print(f'held jobs: {e}', file=sys.stderr)
        return None


def chosen_path(session):
    """Where a chat's latest typed prompts that name an Opus model are kept, for the `Opus: user` line."""
    return os.path.join(STATE, 'opus-' + re.sub(r'[^\w-]', '', str(session))[:100] + '.json')


def chosen(session):
    try:
        with open(chosen_path(session)) as f:
            return [p for p in json.load(f) if isinstance(p, str)]
    except (OSError, ValueError, TypeError):
        return []


def around(prompt, marks, size=20000):
    """At most `size` characters of `prompt`: the text around each place in `marks`, as wide as fits, newest first."""
    marks = marks[-90:]   # 90 windows of the narrowest width still fit

    def cut(reach):
        spans = []
        for at in marks:
            a, b = max(0, at - reach), min(len(prompt), at + reach)
            if spans and a <= spans[-1][1]:
                spans[-1][1] = b
            else:
                spans.append([a, b])
        return '\n'.join(prompt[a:b] for a, b in spans)

    low, high = 100, max(100, len(prompt))
    while low < high:
        mid = (low + high + 1) // 2
        low, high = (mid, high) if len(cut(mid)) <= size else (low, mid - 1)
    return cut(low)


def note_choice(hook):
    """UserPromptSubmit: keep what the user typed around an Opus model's name. Never raises."""
    try:
        sys.path.insert(0, HERE)
        import burst, guard
        prompt, session = str(hook.get('prompt') or ''), hook.get('session_id')
        found = [m.start() for m in re.finditer(OPUS_MODEL.pattern, prompt, re.I)]
        if (not found or not session or hook.get('agent_id') or guard.is_report(prompt)
                or os.environ.get('CLAUDE_UNATTENDED') or burst.unattended()):   # ps last
            return
        os.makedirs(STATE, exist_ok=True)
        kept = (chosen(session) + [around(prompt, found)])[-20:]   # read before the open below empties the file
        with open(chosen_path(session), 'w') as f:
            json.dump(kept, f)
    except Exception as e:
        print(f'opus choice: {e}', file=sys.stderr)


def said_enough(text, words=3):
    """Whether a part of a reason line has real words in it. Dots and punctuation are none."""
    return sum(bool(re.search(r'[^\W_]', w)) for w in text.split()) >= words


def clause_words(text):
    """The words of `text`, for each the number of the clause it is in, and the clauses that end in "?"."""
    words, clauses, clause, asked = [], [], 0, set()
    for token in re.findall(r"[\w']+|[.!?;:,\n]", text.lower().replace('\u2019', "'")):
        if token in '.!?;:,\n':
            if token == '?':
                asked.add(clause)
            clause += 1
        elif token.strip("'"):
            words.append(token.strip("'"))
            clauses.append(clause)
    return words, clauses, asked


def excused(words, clauses, start, j):
    """Whether the negator at `j`, in the clause that starts at `start`, is part of an idiom that asks for something."""
    before = words[max(start, j - 2):j]
    after = [w for w, c in zip(words[j + 1:j + 3], clauses[j + 1:j + 3]) if c == clauses[j]]
    return (after[:1] == ['hesitate']
            or (words[j], after[:1]) in (('not', ['enough']), ('no', ['problem']))
            or after == ['stop', 'until']
            or words[j] == 'stop' and after[:1] == ['until'] and before[-1:] in (['not'], ["don't"], ['dont'])
            or before == ['if', 'sonnet']
            or before[-1:] == ['why'] and (j - start == 1
                                           or j - start == 2 and before[0] in ('so', 'and', 'but', 'ok', 'okay')))


def negators(words, clauses):
    """For each clause that has one, where its first negator is. A model named after it is refused."""
    first, start = {}, 0
    for j, word in enumerate(words):
        if clauses[j] != clauses[start]:
            start = j
        if ((word in NEGATORS or word.endswith("n't") or words[j:j + 2] == ['instead', 'of'])
                and clauses[j] not in first and not excused(words, clauses, start, j)):
            first[clauses[j]] = j
    return first


def told_no(words, clauses, asked, first, family, granted):
    """The last clause of a message that tells us not to use the model, or -1. A question or a complaint is none, nor
    is a "no for" or "no on" a job that shares no word with `granted`, what the user said yes in."""
    last = -1
    for at, word in enumerate(words):
        clause = clauses[at]
        if family not in word or clause == last or clause in asked or first.get(clause, at) >= at:
            continue
        a, b = bisect.bisect_left(clauses, clause), bisect.bisect_right(clauses, clause)
        while a < b and words[a] in LEAD:
            a += 1
        rest = words[at + 1:b]
        start = next((i for i, w in enumerate(rest) if w in ('for', 'on')), len(rest))
        job = set(rest[start:]) - NO_JOB
        if ORDER.match(' '.join(words[a:b])) and (not job or job & granted):
            last = clause
    return last


def typed_choice(quote, family, prompts):
    """True when the user typed `quote`, which names the model `family`, and did not take it back; False when they typed
    it with a no, or said no later (`told_no`); None when they never typed it.

    A word rule, no more. A question or complaint that names the model is no "no", and one that holds the quote
    ("how much does opus cost") reads as a choice."""
    said = clause_words(quote)[0]
    name = next((i for i, w in enumerate(said) if family in w), None)
    if name is None:
        return None
    stands, typed, granted = False, False, set(said)
    for prompt in prompts:
        words, clauses, asked = clause_words(prompt)
        first, found = negators(words, clauses), set()
        for i in range(len(words) - len(said) + 1):
            if words[i:i + len(said)] != said:
                continue
            typed = True
            if first.get(clauses[i + name], i + name) >= i + name:
                found.add(clauses[i + name])
        yes = max(found, default=-1)
        granted.update(w for w, c in zip(words, clauses) if c in found and w not in NO_JOB)
        no = told_no(words, clauses, asked, first, family, granted)
        if yes > no:
            stands = True
        elif no >= 0:
            stands = False
    return stands if typed else None


def opus_reason(kind, model, prompt, records, session, now):
    """Why this call may not run on `model`, an Opus one, or None when a line of its prompt gives a reason that checks
    out. `records` are the chat's spawn records, running and ended."""
    refusal = OPUS_REFUSAL
    for why, rest in OPUS_LINE.findall(str(prompt or '')):
        rest = rest.strip()
        if UNFILLED.search(rest):   # a format pasted as it is
            continue
        if why == 'retry':
            said = re.match(r'"(.*?)"[ \t]*:(.*)', rest)
            if not said or not said_enough(said[2]):
                continue
            tries = [s for s in records if s.get('desc') == one_line(said[1])]
            last = max(tries, key=lambda s: s['t'], default={})
            if (last.get('child') and 'sonnet' in str(last.get('model') or '')
                    and (last.get('stopped') or interrupted(last, limits=True) or not active(last, records, now))):
                return None
        elif why == 'decision':
            unclear, _, cost = rest.lstrip(':').partition('| if wrong:')
            if said_enough(unclear) and said_enough(cost):
                return None
        elif why == 'guard-review':
            if kind in ('review-worker', 'security-worker') and said_enough(rest.lstrip(':')):
                return None
        else:
            said = re.match(r'"(.*)"', rest)
            stands = said and typed_choice(said[1], OPUS_MODEL.search(model)[0], chosen(session))
            if stands:
                return None
            if stands is False:
                refusal = OPUS_SAID_NO
    return refusal.format(model=model)


def check_spawn(hook, kind, prompt, description='', full=None, at_once=False, model=None, name=None):
    """The reason to deny this Agent call, or None after recording it as running. `full` is burst.py's reason, given when
    nothing about this call itself rules it out, and `at_once` says that it is the limit across all chats."""
    session = hook.get('session_id')
    if not session:
        return full
    parent, parent_type = hook.get('agent_id') or 'main', agent_type(hook.get('agent_type'))
    kind = agent_type(kind) or 'general-purpose'
    tier = 'main' if parent == 'main' else 'orchestrator' if parent_type == 'orchestrator' else 'other'
    now, text = time.time(), ' '.join(str(prompt or '').split())
    # the `save` skill's worker, beyond the caps; an orchestrator never is one, whatever its label
    save = tier == 'main' and kind != 'orchestrator' and str(description).startswith('Save:')
    if kind == 'orchestrator' and tier != 'main':
        return NESTED_ORCHESTRATOR
    with SpawnLog(session) as log:
        # An agent's own children count against its own limit whatever became of the agents above it.
        spawns = sound(log.data['spawns'])
        model, by_heavy = str(model or '').strip().lower(), False
        try:   # rule 15; an error here lets the call through
            if OPUS_MODEL.search(model):
                why = opus_reason(kind, model, prompt, spawns + sound(log.data.get('ended') or []), session, now)
                if why:
                    sys.path.insert(0, HERE)
                    import burst
                    by_heavy = bool(burst.in_force('heavy.json'))
                    if not by_heavy:
                        return why
        except Exception as e:
            print(f'opus check: {e}', file=sys.stderr)
        mine = [s for s in spawns if s.get('parent') == parent and active(s, spawns, now)
                and not interrupted(s, limits=True)]
        if tier == 'orchestrator':
            left = ORCHESTRATOR_SPAWNS - log.data['counts'].get(parent, 0)
            if left <= 0:
                return (f'This orchestrator has used its {ORCHESTRATOR_SPAWNS} spawns for this task. Stop dispatching. If '
                        'work is left, end your turn on a HANDOFF block: its first line is `HANDOFF: <plan path>`, then '
                        'what is done, what is left and your recommendation.')
        if not text.lower().startswith(RETRY):
            for s in mine:
                if s.get('child') and s.get('type') == kind and now - s['t'] < DUPLICATE_WINDOW and s.get('prompt') == text:
                    return (f'Already delegated: a `{kind}` subagent you started {int(now - s["t"]) // 60} min ago '
                            'with the same prompt is still running. Wait for its report (you are notified '
                            'when it finishes) instead of spawning it again. If that run ended without a report, '
                            'start the prompt with "Retry:" to run it once more.')
        if save and any(s.get('save') for s in mine):
            return 'A save is already running. Hold the new entries and send them in the next save when it returns.'
        if tier != 'main' and len(mine) >= RUNNING[tier]:
            return (f'You already have {len(mine)} subagents running and the limit is {RUNNING[tier]}. Running: {names(mine)}. '
                    'Wait until one reports back, then spawn this one, or add it to the brief of a later worker.')
        if tier == 'main' and not save:
            reason = main_full(kind, spawns, now)
            if reason:
                hold_job(hook, kind, text, description)
                return reason
        if full:
            if at_once and tier == 'main':
                hold_job(hook, kind, text, description)
            return full
        log.data['spawns'].append({'parent': parent, 'type': kind, 'prompt': text, 't': now, 'save': save,
                                   'desc': one_line(description), 'model': model,
                                   **({'name': str(name)} if name else {}),
                                   **({'heavy': True} if by_heavy else {})})
        log.data['counts'][parent] = log.data['counts'].get(parent, 0) + 1
        if tier == 'main':
            job_sent(hook, text, description)
    return None


def start_spawn(hook, kind, args):
    """check_spawn with the limit across all chats, under one lock for all chats: calls made at the same moment then
    count each other, and a refused one is not recorded."""
    runs, at_once = [], False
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
            full = burst.refusal(runs, agent_type(hook.get('agent_type')) == 'orchestrator')
            if full:
                at_once = not burst.tripped()   # else it is fast use
                burst.refused(hook, guard.once)
        except Exception as e:
            print(f'burst guard: {e}', file=sys.stderr)
            full = None
        return check_spawn(hook, kind, args.get('prompt'), args.get('description'), full, at_once, args.get('model'),
                           args.get('name'))


def send_back(kind, args):
    """What to send instead of this Agent call, or None when it may go as it is."""
    model = args.get('model')
    model = model.strip().lower() if isinstance(model, str) else ''
    kind = agent_type(kind) or 'general-purpose'
    if kind == 'general-purpose':
        said = str(args.get('description') or '')
        labelled = said.strip().lower().startswith(APPS)
        said = said if labelled else f'Apps: {said.strip() or "<what the job does>"}'
        call = ('`subagent_type: "general-purpose"`, `model: "sonnet"`, '
                f'`description: {json.dumps(said, ensure_ascii=False)}`')
        if not labelled:
            return ('Not started: `general-purpose` is only for the user\'s connected apps. Send this again with the '
                    '`subagent_type` that fits it best, `worker-sonnet` if none does, and a `model` picked by the task. '
                    'For Vercel use `vercel-worker`. '
                    f'If it needs another connected app or the user\'s Chrome, send the same prompt with {call}.')
        if 'sonnet' not in model:
            return f'Not started: connected-app jobs run on Sonnet. Send the same prompt again with {call}.'
    # rule 3, and rule 12 for a missing model (a browser-worker without one gets MODEL_PICK below)
    if (kind in WEB_AGENTS or (kind == 'browser-worker' and model)) and not re.search(r'sonnet|haiku', model):
        return f'Not started: `{kind}` runs on Sonnet. Send the same call again with `model: "sonnet"`.'
    if kind in MODEL_DUE and not model:   # rule 12
        return MODEL_PICK.format(kind=kind)
    return None


def child_event(hook):
    """SubagentStart binds a child to the oldest waiting spawn of its type; SubagentStop marks it done. An agent that is
    resumed starts again under the same id: it gets its own record back, counted from now, and takes no waiting spawn.
    Returns the record a new child was bound to, or None."""
    session, child = hook.get('session_id'), hook.get('agent_id')
    if not session or not child:
        return None
    now, bound = time.time(), None
    with SpawnLog(session) as log:
        spawns = log.data['spawns']
        if hook['hook_event_name'] == 'SubagentStart':
            ended = log.data.get('ended') or []
            known = next((s for s in spawns + ended[::-1] if s.get('child') == child), None)
            if known:
                if known not in spawns:
                    log.data['ended'] = [s for s in ended if s.get('child') != child]
                    known.pop('stopped', None)
                    spawns.append(known)
                known.update(t=now, woke=now)
            else:
                waiting = [s for s in spawns
                           if not s.get('child') and agent_type(s.get('type')) == agent_type(hook.get('agent_type'))
                           and running(s, now)]
                if waiting:
                    alive = [id(s) for s in live(spawns)]   # a spawn of a stopped agent most likely never starts
                    bound = min(waiting, key=lambda s: (id(s) not in alive, s['t']))
                    bound['child'] = child
            try:
                import handoff
                record = known or bound
                if record:
                    record['log'] = handoff.own_transcript(hook) or record.get('log')  # it keeps a long orchestrator's slot
            except Exception:
                pass
        else:
            for s in log.data['spawns']:
                if s.get('child') == child:
                    s['stopped'] = now
    return bound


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


NO_PROMPT = ('bypassPermissions', 'dontAsk', 'auto')  # permission modes that do not ask the user about an edit
PATH_START = re.compile(r'(?<![^\s"\'`(\[{<=|,])(?:~/|/)(?=[^\s/])')  # an absolute or home path in a brief, no URL
PATHS_READ, PATH_WORDS = 200, 9  # paths looked at in a brief, and the words one may run over
FOLDERS_NAMED = 3  # project folders the note names
FOLDER_NOTE = ('Folder note: your brief names {what}, outside this session\'s working folders. Edits there, yours or a '
               'worker\'s, will raise a permission prompt unless the user already added it with /add-dir. Carry on, and say in '
               'your report that adding it to permissions.additionalDirectories in settings.json stops the prompts.')


def up(path):
    """`path` and every folder above it."""
    while path != os.path.dirname(path):
        yield path
        path = os.path.dirname(path)
    yield path


def ident(path):
    """What tells one existing file or folder from another, however its path is written."""
    found = os.stat(path)
    return found.st_dev, found.st_ino


def named_paths(text):
    """The absolute paths in a brief, each cut to the part that exists. A name may hold spaces, so each is tried with the
    words after it too and the deepest part found is taken."""
    for m in itertools.islice(PATH_START.finditer(text), PATHS_READ):
        words, best = text[m.start():m.start() + 4096].split(' ')[:PATH_WORDS], ''
        for n in range(1, len(words) + 1):
            path = os.path.expanduser(' '.join(words[:n]).rstrip('.,;:!?)]}>"\'`'))
            best = max(best, next((p for p in up(path) if os.path.exists(p)), ''), key=len)
        yield real(best)


def working_folders(hook):
    """The folders where edits raise no prompt, as far as the hook and the settings files tell. Raises when a settings
    file is there and cannot be read."""
    project = os.environ.get('CLAUDE_PROJECT_DIR') or hook['cwd']
    found = [hook['cwd'], project]
    for folder in (config_dir(), os.path.join(hook['cwd'], '.claude'), os.path.join(project, '.claude')):
        for name in ('settings.json', 'settings.local.json'):
            try:
                with open(os.path.join(folder, name), encoding='utf-8') as f:
                    added = json.load(f).get('permissions', {}).get('additionalDirectories', [])
            except (FileNotFoundError, NotADirectoryError):
                continue
            if not isinstance(added, list):
                raise ValueError(f'additionalDirectories in {name}')
            found += [os.path.join(project, os.path.expanduser(path)) for path in added]
    return found


def outside_projects(hook, text):
    """The project folders (.git or docs/PROJECT.md) a brief names a path in, outside the working folders and the config
    folder. Home and the folders above it are no project."""
    known = {ident(p) for p in working_folders(hook) + [config_dir()] if os.path.exists(p)}
    above_home, roots = {ident(p) for p in up(real('~'))}, []
    for path in dict.fromkeys(named_paths(text)):
        if any(ident(p) in known for p in up(path)):
            continue
        root = next((p for p in up(path) if os.path.exists(os.path.join(p, '.git'))
                     or os.path.exists(os.path.join(p, 'docs', 'PROJECT.md'))), None)
        if root and root not in roots and ident(root) not in above_home and root.isprintable() and '`' not in root:
            roots.append(root)
    return roots


def folder_note(hook, record):
    """What an orchestrator just bound to `record` is told about folders where edits raise a prompt, or ''. Says nothing
    when it cannot tell, when the session does not prompt, or on any error."""
    try:
        if (not record or record.get('type') != 'orchestrator' or not hook.get('cwd')
                or hook.get('permission_mode') in NO_PROMPT):
            return ''
        roots = outside_projects(hook, record['prompt'])
        import burst
        if not roots or burst.unattended():
            return ''
        more = len(roots) - FOLDERS_NAMED
        return FOLDER_NOTE.format(what=', '.join(f'`{r}`' for r in roots[:FOLDERS_NAMED])
                                  + (f' and {more} more' if more > 0 else ''))
    except Exception:
        return ''


def plan_file(args):
    """Whether a file is a plan-mode plan under <config>/plans/ (plan mode writes its plan there)."""
    return inside(args.get('file_path', ''), os.path.join(config_dir(), 'plans'))


def skill_read(args):
    """Whether a Read targets a file under the installed skills root or CLAUDE_SKILL_DIR."""
    path = args.get('file_path', '')
    return (inside(path, os.path.join(config_dir(), 'skills'))
            or inside(path, os.environ.get('CLAUDE_SKILL_DIR', '')))


def report_read(args):
    """Whether a Read targets a stored orchestrator report (reports.py): a regular *.md right inside <STATE>/reports."""
    path = str(args.get('file_path', ''))
    if not path or '..' in path.split(os.sep):
        return False
    path = real(path)
    return (path.endswith('.md') and os.path.dirname(path) == real(os.path.join(STATE, 'reports'))
            and os.path.isfile(path))


def memory_file(args, transcript):
    """Whether a file is this chat's own memory: a *.md right inside the memory/ folder next to its transcript, there or
    not yet, reached through no link. The transcript names the project, as a chat's cwd can move. A chat started in a
    subfolder or worktree of a git repo keeps its memory under the repo's folder instead, so it is refused."""
    path = args.get('file_path')
    if not (isinstance(path, str) and isinstance(transcript, str) and os.path.isabs(transcript)
            and transcript.endswith('.jsonl') and '..' not in transcript.split(os.sep)):
        return False
    projects, path = os.path.join(config_dir(), 'projects'), os.path.expanduser(path)
    folder, name = os.path.dirname(transcript), os.path.basename(path)
    own = os.path.basename(folder)
    if real(os.path.dirname(folder)) != real(projects) or not name.endswith('.md'):
        return False
    wanted = os.path.join(real(projects), own, 'memory', name)   # any link on the way makes real(path) differ
    if path not in (wanted, os.path.join(projects, own, 'memory', name)) or real(path) != wanted:
        return False
    try:
        found = os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return stat.S_ISREG(found.st_mode) and found.st_nlink == 1   # a hard link writes to its other name too


def skill_use(tool, args, transcript):
    """Whether main is only reading a skill's own files or a stored report, or reading and writing its plan-mode plan or
    its memory."""
    if tool in ('Read', 'Write', 'Edit') and (plan_file(args) or memory_file(args, transcript)):
        return True
    return tool == 'Read' and (skill_read(args) or report_read(args))


def reserve_reached():
    """At the usage guard's soft limit no subagent may start, so main writes the handoff note and queues it itself. While
    /override is on agents start, so main has its tools only from the mark of the last handoff note (guard.last_note)."""
    try:
        sys.path.insert(0, HERE)
        import guard, usage
        return bool(guard.over(usage.cached(), guard.LAST if guard.reserve_off() else guard.SOFT))
    except Exception:
        return False


def main_tool_limit(tool, args, transcript):
    """The reason the main conversation may not use this tool itself, or None."""
    if (tool in MAIN_TOOLS or skill_use(tool, args, transcript) or os.environ.get('CLAUDE_MAIN_TOOLS') == 'all'
            or os.environ.get('CLAUDE_UNATTENDED') or reserve_reached()):
        return None
    pick = 'a `model` picked by the task and '
    if tool.startswith(VERCEL):
        to = '`vercel-worker` (the only agent with the Vercel tools)'
    elif tool.startswith(CHROME):
        to = ('`general-purpose` with a description that starts "Apps:" and the parameter `model: "sonnet"` (the only agent '
              'with the user\'s signed in Chrome)')
        pick = ''
    elif tool.startswith('mcp__'):
        to = ('`browser-worker` for browser tools, otherwise `general-purpose` with a description that starts "Apps:" '
              'and the parameter `model: "sonnet"` (the only agent with the connected apps)')
    else:
        to = SEND_TO.get(tool, 'a worker whose tools include it')
    return (f'The main chat discusses and commissions; it does not use {tool} itself. Send this to {to}, with {pick}a brief '
            'that names the files and skills to use. Every task except a save and a single read-only lookup goes to one '
            '`orchestrator`. '
            '(The user can lift this limit by starting Claude Code with CLAUDE_MAIN_TOOLS=all.)')


# /quick only as the first or last word, punctuation after it allowed (a mid-sentence mention stays off); or "quick question"
QUICK = re.compile(r'\A\s*/quick[.,!?;:]*(?!\S)|(?<!\S)/quick[.,!?;:]*\s*\Z|(?<!\w)quick\s+question(?!\w)', re.I)


# What the quick skill tells the model. A /quick at the start loads the skill; the phrase or a /quick later in the message
# (or one with punctuation on it) does not, so the hook says it here. Lines after the first are the skill's own text (a test keeps them in step). A hook
# cannot change effort, so the phrase runs at the chat's normal effort.
QUICK_NOTE = (
    'The user asked for quick in this message. Follow the quick skill:\n'
    'Do it yourself in as few steps as it takes. Your tool limit is off for this message and subagents are off. '
    'Take the plain reading of the request. Skip scouting, planning, review rounds, skills and the wrap-up; run a check only if there is an obvious quick one.\n'
    'Reply with the answer or what you changed, in a few lines. If you changed something risky (stored data, sign-in, deployment, deletion), say in one line that nobody reviewed it.')


def quick_mark(hook):
    return os.path.join(STATE, 'quick-' + re.sub(r'[^\w-]', '', str(hook.get('session_id') or 'x'))[:100])


def quick_on(hook):
    """Whether this call belongs to the reply to a /quick message, whose prompt_id the mark holds. A new id always starts
    after a reply ends, so an old mark lifts nothing. A call with no id, or a mark that cannot be read, is not quick."""
    pid = hook.get('prompt_id')
    if not pid or not isinstance(pid, str):
        return False
    try:
        with open(quick_mark(hook), encoding='utf-8') as f:
            return f.read() == pid
    except (OSError, ValueError):
        return False


# Rule 10: an orchestrator does not open the web from Bash. The command is split into simple commands by a small
# tokenizer (one pass, no backtracking), and only the word in command position decides what a command is. Anything it
# cannot read is refused: an orchestrator that needs a page sends `web-researcher` (`model: "sonnet"`).
NET_CAP = 200_000   # longest Bash command read; a longer one is refused for an orchestrator
NET_DEPTH = 6       # sh -c, eval and find -exec read inside each other this deep; deeper is refused
NET_FRAMES = 64     # $( ( ` <( nested this deep is refused
NET_BUDGET = 2.0    # seconds one command's check may take; past it the command is refused (the hook times out at 15)
NET_REASON = ('An orchestrator does not open the web from Bash. Spawn `web-researcher` with `model: "sonnet"` and the '
              'question; local calls '
              'to localhost, 127.0.0.1 or ::1 are fine.')
NET_UNREAD = ('This orchestrator Bash command could not be checked for network use ({}), so it was refused. Write it '
              'with a plain command name, or spawn `web-researcher` with `model: "sonnet"` if it needs the web.')
WEB_FETCH_REASON = ('Not started: `web-fetch` is off for the main chat and orchestrators. Spawn `web-researcher` with `model: '
                    '"sonnet"`, the question and what you will do with the answer; it searches, reads the pages and reports the facts.')
LOCAL = {'localhost', '127.0.0.1', '::1'}
VAR, GLOB = '\x00', '\x01'   # left in a word by the tokenizer: an expansion it cannot know, a glob or brace character
PLAIN = re.compile(r'[^\s\'"\\$`;&|()<>{}*?\[#]+')   # a run of ordinary characters: one class, one quantifier
ASSIGN = re.compile(r'[A-Za-z_]\w{0,100}(?:\[[^\]]{0,100}\])?\+?=')
PROXY = re.compile(r'(?i)(?!no_)[a-z_]{0,30}proxy=')
DEV_NET = re.compile(r'(?i)/dev/(?:tcp|udp)/([^/\s\'"]{0,300})')
URL = re.compile(r'(?i)\b([a-z][a-z0-9+.-]{0,15})://[^\s\'"<>()`]{0,300}')
PORTS = re.compile(r'[0-9][0-9,-]{0,200}')
INTERP = re.compile(r'(?:python|pypy|perl|php|lua|tclsh)[0-9.]{0,6}|node|nodejs|deno|bun|ruby|luajit|osascript|rscript|groovy')
NET_CODE = re.compile(
    r'\b(?:urllib[0-9]?|requests|httpx|aiohttp|httplib[0-9]?|http\.client|socket|ftplib|smtplib|telnetlib|xmlrpc|'
    r'websockets?|pycurl|urlopen|fetch|axios|XMLHttpRequest|net/http|open-uri|LWP|HTTP::Tiny|IO::Socket|Net::\w{1,20}|'
    r'curl_init|fsockopen|stream_socket_client|Faraday|HTTParty|Mojo::UserAgent|curl|wget|ncat|netcat|nc|socat|telnet|'
    r'aria2c|lynx|w3m|ssh|scp|sftp|rsync|httpie|xh|ssl|imaplib|poplib|nntplib|open_connection|create_connection|'
    r'getaddrinfo|gethostbyname|grpc|paramiko|TCPSocket|UDPSocket|SSLSocket|RestClient|Typhoeus|Excon|EventSource|'
    r'URI\.open|Deno\.connect\w{0,10}|Bun\.connect)\b|\b(?:from|import)\s{1,10}http\b|'
    r'[\'"](?:node:)?(?:https?|net|dgram|tls|http2|dns|undici)[\'"]', re.I)
SOCAT_NET = re.compile(r'(?:tcp|udp|ssl|openssl|socks|proxy|sctp|dccp|ip)')
MODULE_NET = re.compile(r'(?i)socket|http|net|ur[il]|lwp|curl|request|fetch|ftp|smtp|telnet|undici|dns|tls|dgram|'
                        r'nntp|xmlrpc|yt_dlp|youtube_dl|gdown|huggingface')
# interpreter: (letters whose value is inline code, letters that take a value, of those the ones that load a module)
INTERP_OPTS = {'python': ('c', 'XWQ', ''), 'pypy': ('c', 'XWQ', ''), 'node': ('ep', 'r', 'r'), 'nodejs': ('ep', 'r', 'r'),
               'deno': ('e', '', ''), 'bun': ('e', 'r', 'r'), 'ruby': ('e', 'rICEF', 'r'), 'perl': ('eE', 'MmI', 'Mm'),
               'php': ('rBRE', 'dcz', ''), 'lua': ('e', 'l', 'l'), 'luajit': ('e', 'l', 'l'), 'osascript': ('e', 'l', ''),
               'rscript': ('e', '', ''), 'groovy': ('e', '', ''), 'tclsh': ('', '', '')}
SSH_OPTION = re.compile(r'(?i)\s*(?:proxycommand|proxyjump|localcommand|permitlocalcommand|hostname|include|'
                        r'knownhostscommand|remotecommand|match)\b')
SSH_FORWARD = re.compile(r'(?i)\s*(local|remote|dynamic)forward(?:\s*=\s*|\s+)(.*)', re.S)

RESERVED = {'!', '{', '}', 'if', 'then', 'else', 'elif', 'fi', 'do', 'done', 'while', 'until', 'esac'}
SHELLS = {'sh', 'bash', 'zsh', 'dash', 'ksh', 'mksh', 'ash', 'fish', 'csh', 'tcsh', 'rbash', 'yash', 'oksh', 'pdksh'}
# wrapper: (short options that take a value, long options that take one); the wrapped command follows them
WRAPPERS = {
    'env': ('uCP', {'--unset', '--chdir'}), 'command': ('', set()), 'builtin': ('', set()), 'exec': ('a', set()),
    'sudo': ('ugpChDrtUTR', {'--user', '--group', '--prompt', '--chdir', '--host', '--role', '--type', '--other-user',
                             '--close-from', '--command-timeout'}),
    'doas': ('uC', set()), 'nohup': ('', set()), 'time': ('', set()), 'nice': ('n', {'--adjustment'}),
    'timeout': ('sk', {'--signal', '--kill-after'}), 'gtimeout': ('sk', {'--signal', '--kill-after'}),
    'xargs': ('adEILnPs', {'--arg-file', '--delimiter', '--max-lines', '--max-args', '--max-procs', '--max-chars',
                           '--process-slot-var'}),
    'stdbuf': ('ioe', {'--input', '--output', '--error'}), 'gstdbuf': ('ioe', {'--input', '--output', '--error'}),
    'unbuffer': ('', set()), 'noglob': ('', set()), 'nocorrect': ('', set()), 'coproc': ('', set()),
    'setsid': ('', set()), 'caffeinate': ('tw', set()), 'arch': ('', set()), 'busybox': ('', set()), '-': ('', set()),
    # package runners: two-word keys are a tool and its subcommand
    'npx': ('p', {'--package'}), 'bunx': ('p', {'--package'}), 'bun x': ('p', {'--package'}),
    'npm exec': ('p', {'--package'}), 'pnpm dlx': ('', {'--package'}), 'pnpm exec': ('', set()),
    'yarn dlx': ('p', {'--package'}), 'yarn exec': ('', set()), 'pipx run': ('', {'--spec', '--python', '--pip-args', '--index-url'}),
    'poetry run': ('PC', {'--project', '--directory'}),
    'uv run': ('pw', {'--with', '--with-editable', '--with-requirements', '--python', '--project', '--directory',
                      '--package', '--extra', '--group', '--env-file', '--index', '--index-url', '--default-index',
                      '--extra-index-url', '--find-links', '--config-file', '--cache-dir'}),
    'uvx': ('pw', {'--with', '--with-editable', '--with-requirements', '--python', '--from', '--index', '--index-url',
                   '--extra-index-url', '--find-links', '--config-file', '--cache-dir'}),
    # tracers and runners whose next words are a command
    'strace': ('eopsuEabIXPOS', {'--output', '--user', '--env', '--attach', '--trace', '--signal', '--status'}),
    'ltrace': ('eopsuEanAlLxX', {'--output', '--user', '--library'}), 'dtruss': ('tpn', set()),
    'watch': ('n', {'--interval'}), 'parallel': ('aCdEIjLNnsS', {'--jobs', '--arg-file', '--colsep', '--delimiter',
                                                                 '--eof', '--max-args', '--max-lines', '--sshlogin'}),
    'script': ('tTIOBEo', {'--log-in', '--log-out', '--log-io', '--log-timing', '--echo', '--output-limit'}),
    'flock': ('wE', {'--timeout', '--conflict-exit-code'}),
}
# package tool: (its subcommands that run a command, mapped to the WRAPPERS key; its global options that take a value).
# Options before the subcommand are skipped; one unknown option may have taken a value, so the word after is tried too.
RUNNERS = {
    'uv': ({'run': 'uv run', 'tool run': 'uvx'}, {'--directory', '--project', '--python', '-p', '--cache-dir',
                                                  '--config-file', '--color', '--allow-insecure-host'}),
    'poetry': ({'run': 'poetry run'}, {'-C', '--directory', '-P', '--project'}),
    'pipx': ({'run': 'pipx run'}, set()),
    'npm': ({'exec': 'npm exec', 'x': 'npm exec'}, {'--prefix', '-C', '--workspace', '-w', '--userconfig', '--cache'}),
    'pnpm': ({'dlx': 'pnpm dlx', 'exec': 'pnpm exec'}, {'--dir', '-C', '--filter', '-F', '--workspace-dir'}),
    'yarn': ({'dlx': 'yarn dlx', 'exec': 'yarn exec'}, {'--cwd'}),
    'bun': ({'x': 'bun x'}, {'--cwd', '--config', '-c'}),
}
RUNNER_KEYS = {'npx', 'bunx', 'bun x', 'npm exec', 'pnpm dlx', 'pnpm exec', 'yarn dlx', 'yarn exec', 'pipx run',
               'poetry run', 'uv run', 'uvx'}
# a wrapper option whose value is shell text, which is read as a command
STRING_OPTS = {'npx': {'-c', '--call'}, 'npm exec': {'-c', '--call'}, 'pnpm dlx': {'-c', '--shell-mode'},
               'pnpm exec': {'-c', '--shell-mode'}, 'script': {'-c', '--command'}, 'flock': {'-c', '--command'}}
JOINED = {'watch', 'parallel'}   # these join the words that follow into one shell command
# network tool: (kind, short options that take a value, long options that take one, options refused, options whose
# value is a host to check). kind 'url': a call with no target is refused (its URLs come from elsewhere); 'host': no
# target is fine (help, listening); 'httpie': the first word after an optional METHOD is the URL; 'ssh': the first
# word is the host; 'copy': only host:path or scheme:// words are remote.
CURL = ('url', 'AbcCdDeEFHKmoPQrTtuUwxXyYz',
        {'--data', '--data-raw', '--data-binary', '--data-urlencode', '--data-ascii', '--json', '--header', '--output',
         '--request', '--user', '--user-agent', '--referer', '--cookie', '--cookie-jar', '--form', '--form-string',
         '--write-out', '--upload-file', '--max-time', '--connect-timeout', '--range', '--cert', '--key', '--cacert',
         '--capath', '--retry', '--retry-delay', '--retry-max-time', '--limit-rate', '--output-dir', '--unix-socket',
         '--abstract-unix-socket', '--interface', '--proxy-user', '--max-filesize', '--speed-limit', '--speed-time',
         '--continue-at', '--dump-header', '--trace', '--trace-ascii', '--stderr', '--variable', '--url-query',
         '--oauth2-bearer', '--aws-sigv4', '--expect100-timeout', '--keepalive-time', '--local-port', '--mail-from',
         '--mail-rcpt', '--quote', '--create-file-mode', '--etag-save', '--etag-compare', '--hsts', '--alt-svc',
         '--ciphers', '--engine', '--pass', '--pinnedpubkey', '--proto', '--proto-redir', '--tls-max', '--netrc-file'}
        | {'--url', '--config', '--resolve', '--connect-to', '--doh-url', '--dns-servers', '--proxy', '--preproxy',
           '--socks4', '--socks4a', '--socks5', '--socks5-hostname', '--proxy1.0'},
        {'-K', '--config', '--resolve', '--connect-to', '--doh-url', '--dns-servers'},
        {'-x', '--proxy', '--preproxy', '--socks4', '--socks4a', '--socks5', '--socks5-hostname', '--proxy1.0'})
WGET = ('url', 'OoaeiBPUtTwQlARDIX',
        {'--output-document', '--output-file', '--append-output', '--directory-prefix', '--user-agent', '--tries',
         '--timeout', '--wait', '--quota', '--level', '--accept', '--reject', '--domains', '--header', '--post-data',
         '--post-file', '--body-data', '--body-file', '--method', '--user', '--password', '--http-user',
         '--http-password', '--load-cookies', '--save-cookies', '--referer', '--limit-rate', '--bind-address',
         '--ca-certificate', '--certificate', '--private-key', '--exclude-domains', '--include-directories',
         '--exclude-directories', '--execute', '--input-file', '--config', '--base'},
        {'-e', '-i', '-B', '--execute', '--input-file', '--config', '--base'}, set())
HTTPIE = ('httpie', 'aAops', {'--auth', '--auth-type', '--output', '--print', '--style', '--session',
                              '--session-read-only', '--pretty', '--format-options', '--verify', '--cert', '--cert-key',
                              '--timeout', '--default-scheme', '--proxy', '--max-redirects', '--ssl', '--ciphers',
                              '--unix-socket'}, set(), {'--proxy'})
NC = ('host', 'IiMmOpqsTVwXxec', {'--proxy', '--proxy-type', '--proxy-auth', '--sh-exec', '--exec', '--lua-exec',
                                  '--source', '--source-port', '--wait', '--idle-timeout', '--output', '--hex-dump',
                                  '--allow', '--deny', '--max-conns'},
      {'-e', '-c', '--sh-exec', '--exec', '--lua-exec'}, {'-x', '--proxy'})
SSH = ('ssh', 'BbcDEeFIiJLlmOoPpQRSWw', set(), {'-F', '-S', '-D'}, {'-J'})   # -D opens a proxy to anywhere
ARITH_OP = re.compile(r'[-+*/%<>=!&|^~?:,]{1,3}')
FWD_PART = re.compile(r'\[[^\]]{0,100}\]|[^:]{1,300}')
NET_TOOLS = {
    'curl': CURL, 'curlie': CURL, 'wget': WGET, 'wget2': WGET,
    'http': HTTPIE, 'https': HTTPIE, 'httpie': HTTPIE, 'xh': HTTPIE, 'xhs': HTTPIE,
    'aria2c': ('url', 'doxsjkltTMi', set(), {'-i', '-T', '-M', '--input-file', '--torrent-file', '--metalink-file',
                                            '--conf-path'}, set()),
    'axel': ('url', 'nosHU', set(), set(), set()),
    'lynx': ('url', '', set(), set(), set()), 'w3m': ('url', 'oTIO', set(), set(), set()),
    'links': ('url', '', set(), set(), set()), 'elinks': ('url', '', set(), set(), set()),
    'nc': NC, 'ncat': NC, 'netcat': NC,
    'telnet': ('host', 'elnbSXk', set(), set(), set()),
    'ftp': ('host', 'P', set(), set(), set()), 'tftp': ('host', '', set(), set(), set()),
    'lftp': ('host', 'pucfe', set(), {'-c', '-f', '-e'}, set()), 'ncftp': ('host', 'uPp', set(), set(), set()),
    'ping': ('host', 'cisWtwIpSlmgQM', set(), set(), set()), 'ping6': ('host', 'cisWtwIpSlmgQM', set(), set(), set()),
    'traceroute': ('host', 'fmpqswzgiM', set(), set(), set()), 'mtr': ('host', 'cisaB', set(), set(), set()),
    'nmap': ('host', 'p', set(), set(), set()), 'dig': ('host', 'bfkpqty', set(), set(), set()),
    'nslookup': ('host', '', set(), set(), set()), 'host': ('host', 'cNRtW', set(), set(), set()),
    'whois': ('host', 'hp', set(), set(), set()),
    'ssh': SSH, 'mosh': ('ssh', 'p', {'--ssh', '--port'}, {'--ssh'}, set()),
    'sftp': ('ssh', 'BbcDFiJloPRSs', set(), {'-F', '-S'}, {'-J'}),
    'scp': ('copy', 'cFiJloPSD', set(), {'-F', '-S'}, {'-J'}),
    'rsync': ('copy', 'efBTM@', {'--rsh', '--rsync-path', '--filter', '--exclude', '--include', '--exclude-from',
                                 '--include-from', '--files-from', '--temp-dir', '--compare-dest', '--copy-dest',
                                 '--link-dest', '--backup-dir', '--suffix', '--chmod', '--chown', '--log-file',
                                 '--password-file', '--port', '--address', '--sockopts', '--timeout', '--contimeout',
                                 '--bwlimit', '--partial-dir', '--max-size', '--min-size', '--block-size',
                                 '--out-format', '--info', '--debug', '--iconv', '--usermap', '--groupmap'},
              set(), set()),
    'socat': ('socat', '', set(), set(), set()),
}


class Unsure(Exception):
    """The command could not be read safely (unbalanced quotes, deep nesting, an odd heredoc)."""


NET_DEADLINE = [float('inf')]   # time.monotonic() past which the check of one orchestrator command gives up


def over_budget():
    """Raises Unsure once the check has run past NET_BUDGET: a slow check would hit the hook timeout and fail open."""
    if time.monotonic() > NET_DEADLINE[0]:
        raise Unsure('took longer than the time budget')


class Cmd(list):
    """A simple command's words, plus what it reads on stdin: heredoc and here-string texts (`stdin`), whether a pipe
    feeds it and from which command (`piped`, `src`), whether a file or other unknown source does (`unknown`). Also
    its redirect targets after unquoting (`redirects`)."""
    def __init__(self):
        super().__init__()
        self.stdin, self.redirects, self.piped, self.src, self.unknown = [], [], False, None, False
        self.arith = False   # read inside (( )) or $(( ))


def stdin_text(cmd):
    """The text a command reads on stdin, or None when it cannot be known (a file, another command, the caller's)."""
    if not isinstance(cmd, Cmd) or cmd.unknown:
        return None
    parts = list(cmd.stdin)
    if cmd.piped:
        src = cmd.src
        k = 0
        while src is not None and k < len(src) and ASSIGN.match(src[k]):
            k += 1
        name = src[k].rsplit('/', 1)[-1] if src is not None and k < len(src) else ''
        if name in ('echo', 'printf') and not any(VAR in w for w in src):
            parts.append(' '.join(src[k + 1:]).replace(GLOB, ''))
        elif name == 'cat' and k + 1 == len(src) and not src.piped and not src.unknown and src.stdin:
            parts.extend(src.stdin)
        else:
            return None
    return '\n'.join(parts) if parts else None


ANSI_ESC = re.compile(r'\\(x[0-9a-fA-F]{1,2}|u[0-9a-fA-F]{1,4}|U[0-9a-fA-F]{1,8}|[0-7]{1,3}|c.|.)', re.S)
ANSI_ONE = {'a': '\a', 'b': '\b', 'e': '\x1b', 'E': '\x1b', 'f': '\f', 'n': '\n', 'r': '\r', 't': '\t', 'v': '\v'}


def ansi_c(body):
    """The text of a $'...' word: its escapes decoded, VAR for one that cannot be known (\\cX, a code out of range)."""
    def one(m):
        e = m.group(1)
        if e[0] in 'xuU' and len(e) > 1:
            k = int(e[1:], 16)
        elif e[0] in '01234567':
            k = int(e, 8)
        elif e[0] == 'c':
            return VAR
        else:
            return ANSI_ONE.get(e, e)
        return chr(k) if 0 < k <= 0x10FFFF else VAR
    return ANSI_ESC.sub(one, body)


def shell_commands(text, body=False, level=0):
    """The simple commands in `text`, each a Cmd of words with quoting removed, as a shell would split them. A word
    holds VAR where it expands something unknowable ($x, $(...)) and GLOB before a glob or brace character.
    Redirect targets and stdin texts are kept on the Cmd, not in its words. With `body`, the text is an unquoted heredoc
    body, and only the commands of its substitutions are returned. Linear in len(text) per heredoc level; raises Unsure
    when it cannot be read."""
    if level > NET_DEPTH:
        raise Unsure('heredocs nested too deep')
    over_budget()
    cmds, stack, heredocs = [], [], []
    st = {'words': Cmd(), 'word': [], 'has': False, 'redir': None, 'closer': None, 'arith': False, 'test': False,
          'pat': None, 'nr': None}
    mode, i, n, steps = 'hd' if body else 'top', 0, len(text), 0

    def end_word():
        if st['word'] or st['has']:
            w, redir = ''.join(st['word']), st['redir']
            if isinstance(redir, tuple):
                if VAR in w or GLOB in w:
                    raise Unsure('heredoc delimiter')
                heredocs.append((w, redir[1], st['words'], st['has']))   # any quoting keeps the body literal
            elif redir == 'here':
                if VAR in w:
                    st['words'].unknown = True
                else:
                    st['words'].stdin.append(w)
            elif redir:
                st['words'].redirects.append(w)
            else:
                words = st['words']
                words.append(w)
                nr = st['nr']   # where the first word that is not reserved is, so each check below is O(1)
                if w.replace(GLOB, '') == '[[' and (nr is None or nr >= len(words) - 1):
                    st['test'] = True   # && and || up to ]] belong to the test
                elif w == ']]':
                    st['test'] = False
                elif w == 'esac' and st['pat'] == len(words) - 1:
                    st['pat'] = None
                elif w == 'in' and len(words) >= 3 and words[-3] == 'case' and (nr is None or nr >= len(words) - 3):
                    st['pat'] = len(words)   # case patterns start here and run to )
                if nr is None and w not in RESERVED:
                    st['nr'] = len(words) - 1
            st['redir'] = None
        st['word'], st['has'] = [], False

    def end_cmd():
        end_word()
        if st['test']:
            raise Unsure('a [[ test with no ]]')
        done = st['words']
        done.arith = st['arith']
        if done or done.redirects:
            cmds.append(done)
        st['words'], st['redir'], st['test'], st['nr'] = Cmd(), None, False, None
        if st['pat'] is not None:
            st['pat'] = 0
        return done if done else None

    def push(closer, back, subst, arith=False, start=-1, pair=False):
        nonlocal st, mode
        if len(stack) >= NET_FRAMES:
            raise Unsure('nesting')
        stack.append((st, back, subst))
        # start: where the frame's text begins. pair: the second ( of (( or $((, which must close as ))
        st, mode = {'words': Cmd(), 'word': [], 'has': False, 'redir': None, 'closer': closer, 'arith': arith,
                    'test': False, 'pat': None, 'nr': None, 'start': start, 'pair': pair}, 'top'

    def pop():
        nonlocal st, mode
        end_cmd()
        st, mode, subst = stack.pop()
        if subst:
            st['word'].append(VAR)
            st['has'] = True

    def in_backticks():
        return st['closer'] == '`' or any(f[0]['closer'] == '`' for f in stack)

    def expands(k):
        nx = text[k + 1:k + 2]
        return bool(nx) and (nx.isalnum() or nx in '_{@*#?$!-')

    while i < n:
        steps += 1
        if steps & 4095 == 0:
            over_budget()
        c = text[i]
        if mode in ('dq', 'hd'):   # double quotes, or an unquoted heredoc body (where " is plain text)
            if c == '"' and mode == 'dq':
                mode, i = 'top', i + 1
            elif c == '\\' and i + 1 < n:
                nx = text[i + 1]
                if nx == '`' and in_backticks():
                    raise Unsure('an escaped backtick inside backticks')   # bash opens a nested substitution there
                if nx in ('$`\\' if mode == 'hd' else '$`"\\'):
                    st['word'].append(nx)
                elif nx != '\n':
                    st['word'].append('\\' + nx)
                i += 2
            elif c == '`':
                push('`', mode, True)
                i += 1
            elif c == '$' and text[i + 1:i + 2] == '(':
                arith = text[i + 2:i + 3] == '('
                push(')', mode, True, arith, i + 2 if arith else -1)   # $(( is arithmetic
                i += 2
            elif c == '$' and expands(i):
                st['word'].append(VAR)
                i += 1
            else:
                st['word'].append(c)
                i += 1
            continue
        m = PLAIN.match(text, i)
        if m:
            st['word'].append(m.group())
            i = m.end()
            continue
        if st['arith'] and (c in '\'"\n' or text.startswith(('<<<', '<(', '>(', "$'", '$"'), i)):
            raise Unsure('arithmetic that may be a command')   # bash runs $((...) ) as a command when it is not math
        if st['test'] and text.startswith(('&&', '||'), i):
            end_word()
            st['words'].append(text[i:i + 2])
            i += 2
            continue
        if st['pat'] is not None and c in '|()':   # a case pattern: its words are dropped at )
            end_word()
            if c == ')':
                del st['words'][st['pat']:]
                st['pat'] = None
                end_cmd()
            i += 1
            continue
        if c == '\\':
            if text[i + 1:i + 2] == '`' and in_backticks():
                raise Unsure('an escaped backtick inside backticks')   # bash opens a nested substitution there
            if i + 1 < n and text[i + 1] != '\n':
                st['word'].append(text[i + 1])
                st['has'] = True
            i += 2
        elif c == "'":
            j = text.find("'", i + 1)
            if j < 0:
                raise Unsure('quote')
            st['word'].append(text[i + 1:j])
            st['has'], i = True, j + 1
        elif c == '"':
            mode, st['has'], i = 'dq', True, i + 1
        elif c == '$':
            nx = text[i + 1:i + 2]
            if nx == "'":
                k = i + 2
                while k < n and text[k] != "'":
                    k += 2 if text[k] == '\\' else 1
                if k >= n:
                    raise Unsure('quote')
                st['word'].append(ansi_c(text[i + 2:k]))
                st['has'], i = True, k + 1
            elif nx == '"':
                mode, st['has'], i = 'dq', True, i + 2
            elif nx == '(':
                arith = text[i + 2:i + 3] == '('
                push(')', 'top', True, arith, i + 2 if arith else -1)   # $(( is arithmetic
                i += 2
            else:
                st['word'].append(VAR if expands(i) else '$')
                i += 1
        elif c == '`':
            if st['closer'] == '`':
                pop()
            else:
                push('`', 'top', True)
            i += 1
        elif c == '#' and not st['word'] and not st['has']:
            j = text.find('\n', i)
            i = n if j < 0 else j
        elif c in ' \t\r':
            end_word()
            i += 1
        elif c == '\n':
            end_cmd()
            i += 1
            for delim, dash, owner, quoted in heredocs:   # the bodies start on the next line
                lines = []
                while True:
                    if i >= n:
                        raise Unsure('heredoc')
                    j = text.find('\n', i)
                    line, i = text[i:n if j < 0 else j], n if j < 0 else j + 1
                    if (line.lstrip('\t') if dash else line) == delim:
                        break
                    lines.append(line)
                owner.stdin.append('\n'.join(lines))
                if not quoted:   # an unquoted body expands $(...) and `...`: those are commands
                    cmds.extend(shell_commands('\n'.join(x.lstrip('\t') if dash else x for x in lines), True,
                                               level + 1))
            heredocs.clear()
        elif c == ';' or text.startswith('||', i):
            end_cmd()
            if text.startswith((';;', ';&'), i):   # the end of a case branch: a pattern comes next
                st['pat'] = 0
                i += 3 if text.startswith(';;&', i) else 2
            else:
                i += 1 if c == ';' else 2
        elif c == '|':   # a pipe: the next command reads this one's output
            src = end_cmd()
            i += 2 if text[i + 1:i + 2] == '&' else 1
            st['words'].piped, st['words'].src = True, src
        elif c == '&':
            if text[i + 1:i + 2] == '>':
                end_word()
                i += 3 if text[i + 2:i + 3] == '>' else 2
                st['redir'] = 'file'
            else:
                end_cmd()
                i += 1
        elif c in '<>':
            if st['arith']:   # a shift or comparison inside (( )), not a redirect
                st['word'].append(c)
                i += 1
                continue
            if text[i + 1:i + 2] == '(':
                push(')', 'top', True)
                i += 2
                continue
            w, fd = ''.join(st['word']), None
            if w.isdigit() and not st['has']:   # 2>file: the digits name a file descriptor
                st['word'], fd = [], w
            end_word()
            if text.startswith('<<<', i):
                i, st['redir'] = i + 3, 'here'
            elif text.startswith('<<', i):
                dash = text[i + 2:i + 3] == '-'
                i, st['redir'] = i + 2 + dash, ('heredoc', dash)
            else:
                if c == '<' and fd in (None, '0'):
                    st['words'].unknown = True   # stdin from a file or descriptor
                j = i + 1
                while j < n and j - i < 3 and text[j] in '<>&|':
                    j += 1
                i, st['redir'] = j, 'file'
        elif c == '(':
            end_cmd()
            opener = not st['arith'] and text[i + 1:i + 2] == '('
            push(')', 'top', False, st['arith'] or opener, i + 1 if opener else -1,   # (( is arithmetic
                 st.get('start') == i)
            i += 1
        elif c == ')':
            if st['closer'] == ')':
                if st['pair'] and text[i + 1:i + 2] != ')':
                    raise Unsure('arithmetic that closes as a command')   # bash runs $(($x y) ) as a command
                pop()
            else:
                end_cmd()
            i += 1
        elif c == '{':
            if not st['word'] and not st['has'] and (i + 1 >= n or text[i + 1] in ' \t\n;'):
                st['word'].append('{')   # the reserved word, not a brace expansion
            else:
                st['word'].append(GLOB + '{')
            i += 1
        elif c in '*?[':
            st['word'].append(GLOB + c)
            i += 1
        else:   # } and anything PLAIN left out
            st['word'].append(c)
            i += 1
    if mode == 'dq' or stack:
        raise Unsure('unbalanced')
    if body:
        return cmds   # the body's own text is stdin, not a command
    end_cmd()
    return cmds


def local_host(value):
    """Whether a URL, host or host:port names only this machine (localhost, 127.0.0.1 or ::1)."""
    v = str(value).replace(GLOB, '').strip().lower()
    if not v or VAR in v:
        return False
    if '://' in v:
        v = v.split('://', 1)[1]
    cut = min([k for k in (v.find('/'), v.find('?'), v.find('#')) if k >= 0] or [len(v)])
    auth = v[:cut]
    if '\\' in auth:
        return False
    auth = auth.rsplit('@', 1)[-1]
    if auth.startswith('['):
        end = auth.find(']')
        if end < 0 or (auth[end + 1:] and not re.fullmatch(r':[0-9]{0,5}', auth[end + 1:])):
            return False
        host = auth[1:end]
    elif auth.count(':') > 1:
        host = auth
    else:
        host = auth.partition(':')[0]
    return host in LOCAL


def remote_urls(text):
    return any(m.group(1).lower() != 'file' and not local_host(m.group()) for m in URL.finditer(text))


def options(tool, args, spec):
    """(targets, refused) for a network tool's arguments: the words that name where it connects, and whether it used
    an option that is refused or sends it through a host that is not local."""
    _, short, long_, refuse, hosts = spec
    whole = tool in ('lynx', 'w3m', 'links', 'elinks')   # single-dash long options
    targets, i, extra = [], 0, False

    def value_ok(opt, value):
        if opt in refuse:
            return False
        if opt in hosts:
            return all(local_host(h.split(':', 1)[1] if tool in ('http', 'https', 'httpie', 'xh', 'xhs') and ':' in h
                                  and '//' in h.split(':', 1)[1] else h) for h in value.split(','))
        if opt == '--url':
            if value.startswith('@'):
                return False
            targets.append(value)
        if opt == '-o' and tool in ('ssh', 'scp', 'sftp') and SSH_OPTION.match(value):
            return False
        fwd = SSH_FORWARD.match(value) if opt == '-o' and tool in ('ssh', 'scp', 'sftp') else None
        if fwd:   # -o LocalForward="8080 host:80" is -L; DynamicForward is -D, a proxy to anywhere
            if fwd.group(1).lower() == 'dynamic':
                return False
            opt, value = '-L', re.sub(r'\s+', ':', fwd.group(2).strip())
        if tool in ('ssh', 'scp', 'sftp') and opt in ('-L', '-R', '-W') and (fwd or tool == 'ssh'):   # [bind:]port:host:hostport, or host:port for -W
            parts = FWD_PART.findall(value.replace(GLOB, ''))
            if opt == '-W':
                return len(parts) == 2 and local_host(parts[0])
            if len(parts) == 2 and '/' in parts[1]:
                return True   # forwards to a local socket file
            return len(parts) >= 3 and local_host(parts[-2])
        return True

    while i < len(args):
        a = args[i]
        if extra:
            targets.append(a)
            i += 1
            continue
        if a == '--':
            extra, i = True, i + 1
            continue
        if a.startswith('--'):
            name, eq, value = a.partition('=')
            if not eq and name in long_:
                value, i = (args[i + 1] if i + 1 < len(args) else ''), i + 1
            elif not eq and name in refuse:
                return targets, True
            if (eq or name in long_) and not value_ok(name, value):
                return targets, True
            i += 1
            continue
        if a.startswith('-') and len(a) > 1 and not (tool in ('http', 'https', 'httpie', 'xh', 'xhs') and a == '-'):
            if whole:
                if a.split('=', 1)[0] in ('-o', '-T', '-I', '-O'):
                    i += 1
                i += 1
                continue
            for k, ch in enumerate(a[1:]):
                if ch in short:
                    value = a[k + 2:]
                    if not value:
                        value, i = (args[i + 1] if i + 1 < len(args) else ''), i + 1
                    if not value_ok('-' + ch, value):
                        return targets, True
                    break
                if '-' + ch in refuse:
                    return targets, True
            i += 1
            continue
        targets.append(a)
        extra = spec[0] == 'ssh'   # after ssh's host, every word is the remote command
        i += 1
    return targets, False


def remote_form(a):
    """Whether a scp or rsync argument names a remote side (host:path, [v6]:path or scheme://)."""
    if '://' in a:
        return True
    colon = a.find(':')
    return colon > 0 and '/' not in a[:colon]


def tool_net(name, args, depth, raw):
    """Whether this network tool call reaches a host other than this machine."""
    spec = NET_TOOLS[name]
    kind = spec[0]
    if kind == 'socat':
        for a in args:
            if a.startswith('-') and a != '-':
                continue
            kind_, _, rest = a.partition(':')
            t = kind_.split(',', 1)[0].lower()
            if t in ('exec', 'system'):
                if net_text(rest, depth + 1, raw):
                    return True
            elif 'listen' in t or 'recv' in t or t.endswith('-l'):
                continue
            elif SOCAT_NET.match(t):
                if rest.startswith('['):
                    end = rest.find(']')
                    parts = [rest[:end + 1]] if end > 0 else ['']
                else:
                    parts = [p for p in re.split(r'[:,]', rest) if p and not p.isdigit() and '=' not in p]
                if not parts or not all(local_host(p) for p in parts):
                    return True
        return False
    targets, refused = options(name, args, spec)
    if refused:
        return True
    if kind == 'url':
        if not targets and args and all(a in ('--version', '--help', '-h', '-V') for a in args):
            return False   # only prints its version or help
        return not targets or not all(local_host(t) for t in targets)
    if kind == 'httpie':
        if targets and re.fullmatch(r'[A-Z]{3,10}', targets[0]):
            targets = targets[1:]
        if not targets:
            return True
        url = targets[0].replace(GLOB, '')
        return not (re.match(r':(?:[0-9/]|$)', url) or local_host(url))
    if kind == 'ssh':   # a local host's remote command runs here, so it is read as a command
        if not targets:
            return False
        return not local_host(targets[0]) or (len(targets) > 1 and net_text(' '.join(targets[1:]), depth + 1, raw))
    if kind == 'copy':
        remotes = [t for t in targets if remote_form(t.replace(GLOB, ''))]
        if remotes and any(a.split('=', 1)[0] in ('-e', '--rsh', '--rsync-path') or (a.startswith('-e') and name == 'rsync')
                           for a in args):
            return True
        return not all(local_host(t) for t in remotes)
    # host
    hosts = [t.lstrip('@') for t in targets if not t.startswith('+') and not PORTS.fullmatch(t)]
    return not all(local_host(h) for h in hosts)


def code_net(text):
    return bool(remote_urls(text) or NET_CODE.search(text))


PY_RUNNERS = {'cprofile', 'profile', 'pdb', 'trace', 'runpy', 'timeit'}   # python modules that run other code


def py_module(a, nxt):
    """The module a python short-option cluster runs (-m x, -Im x, -Imx), or None."""
    if not a.startswith('-') or a.startswith('--'):
        return None
    for p, ch in enumerate(a[1:]):
        if ch in 'cXWQ':   # inline code, or an option whose value is the rest
            return None
        if ch == 'm':
            return a[p + 2:] or nxt
    return None


def net_module(mod):
    return bool(MODULE_NET.search(mod)) or mod.split('.')[0].lower() in NET_TOOLS


def interp_net(name, args, cmd):
    """An interpreter: refused when its arguments carry a remote URL, it loads a network module (-r, -M, -l), its
    inline code opens the network, or the code it reads on stdin does. Stdin it cannot see raises Unsure."""
    joined = ' '.join(args)
    if remote_urls(joined):
        return True
    base = re.sub(r'[0-9.]+$', '', name)
    code, value, module = INTERP_OPTS.get(base, ('ce', '', ''))
    inline, k = False, 0
    while k < len(args):
        a = args[k]
        if a == '-':
            break
        if a.startswith('--'):
            opt, eq, val = a.partition('=')
            if opt in ('--eval', '--print', '--command'):
                inline = True
            elif opt in ('--require', '--import', '--loader', '--experimental-loader'):
                if not eq:
                    val, k = (args[k + 1] if k + 1 < len(args) else ''), k + 1
                if MODULE_NET.search(val):
                    return True
            k += 1
            continue
        if a.startswith('-') and len(a) > 1:
            ch = a[1]
            mod = py_module(a, args[k + 1] if k + 1 < len(args) else '') if base in ('python', 'pypy') else None
            if mod is not None:   # runs a module (-m x, -Im x); its arguments were checked for URLs above
                if net_module(mod):
                    return True
                if mod.split('.')[0].lower() in PY_RUNNERS:   # cProfile -m x, timeit "code": read what they run
                    for j in range(k + 1, len(args)):
                        inner = py_module(args[j], args[j + 1] if j + 1 < len(args) else '')
                        if inner is not None and net_module(inner):
                            return True
                    return code_net(joined)
                return inline and code_net(joined)
            if ch in module or ch in value:
                val = a[2:]
                if not val:
                    val, k = (args[k + 1] if k + 1 < len(args) else ''), k + 1
                if ch in module and MODULE_NET.search(val):
                    return True
            elif ch in code or a[-1] in code:
                if base in ('python', 'pypy'):
                    return code_net(joined)   # the words after -c are the code's own arguments
                inline = True
                if a[-1] in code:
                    k += 1   # the next word is the code
            k += 1
            continue
        if base in ('deno', 'bun') and a == 'eval':
            return code_net(joined)
        return inline and code_net(joined)   # a script file, or the inline code's arguments
    if inline:
        return code_net(joined)
    text = stdin_text(cmd)
    if text is None:
        raise Unsure('an interpreter reading code from stdin it cannot see')
    return code_net(text)


def after_wrapper(name, words, i):
    """Where the command a wrapper runs starts: an index, a string to read as a command (env -S), or None."""
    short, long_ = WRAPPERS[name]
    duration = name in ('timeout', 'gtimeout', 'flock', 'script')   # a duration or lock file comes first
    # a package runner's unknown option may take the next word as its value, so that word and the one after are
    # both tried as the command: a list of indexes is returned
    runner, unknown, tries = name in RUNNER_KEYS, False, []
    while i < len(words):
        w = words[i]
        if w == '--':
            return tries + [i + 1] if tries else i + 1
        if name in ('command', 'builtin') and w in ('-v', '-V'):
            return None   # only looks the name up
        if name == 'env' and (w.startswith('-S') or w.startswith('--split-string')):
            first = w[2:] if w.startswith('-S') else w.partition('=')[2]
            rest = words[i + 1:] if first else words[i + 2:]
            return ' '.join(([first] if first else words[i + 1:i + 2]) + rest)
        if w.partition('=')[0] in STRING_OPTS.get(name, ()):
            return w.partition('=')[2] if '=' in w else ' '.join(words[i + 1:])
        if w.startswith('--'):
            unknown = unknown or (runner and '=' not in w and w not in long_)
            i += 2 if ('=' not in w and w in long_) else 1
            continue
        if w.startswith('-') and len(w) > 1:
            if name == 'arch':
                i += 2 if w in ('-arch', '-e', '-d') else 1
                continue
            step = 1
            for k, ch in enumerate(w[1:]):
                if ch in short:
                    step = 1 if k + 2 < len(w) else 2
                    break
            unknown = unknown or (runner and step == 1 and not any(ch in short for ch in w[1:]))
            i += step
            continue
        if duration:
            duration, i = False, i + 1
            continue
        if unknown:   # this word may be the option's value: try it, and go on reading options after it
            if len(tries) >= 16:
                raise Unsure('too many unknown package runner options')
            tries.append(i)
            unknown, i = False, i + 1
            continue
        return tries + [i] if tries else i
    return tries or None


def check_words(words, depth, raw, start=0):
    """Whether one simple command opens the network, judged by its word in command position (from words[start])."""
    if depth > NET_DEPTH:
        raise Unsure('nested too deep')
    over_budget()
    i = start
    while i < len(words):
        w = words[i]
        if ASSIGN.match(w) or w in RESERVED:
            i += 1
            continue
        if w == 'function':   # function NAME { ... }: the body's commands follow
            i += 2
            continue
        if w.replace(GLOB, '') in ('[', '[['):
            return False   # the test command runs nothing; substitutions inside it are commands of their own
        if VAR in w or GLOB in w:
            if getattr(words, 'arith', False) and (ARITH_OP.fullmatch(w.replace(GLOB, '')) or   # * after a ( ) group
                                                   all(ARITH_OP.fullmatch(x.replace(GLOB, '')) for x in words[i + 1::2])):
                return False   # $(( $(wc -l < f) + 1 )): operands and operators, not a command
            raise Unsure('the command word is a variable, a substitution or a glob')
        name = w.rsplit('/', 1)[-1].lower()
        if name.startswith('=') and len(name) > 1:
            name = name[1:]   # zsh: =curl is the path of curl
        if name in RUNNERS:   # uv run, pnpm dlx and the like, after any global options
            subs, valued = RUNNERS[name]
            j = i + 1
            while j < len(words) and words[j].startswith('-') and words[j] != '--':
                j += 2 if words[j] in valued else 1
            for k in ((j, j + 1) if j > i + 1 else (j,)):   # an unknown option may have taken a value
                two = ' '.join(words[k:k + 2])
                if two in subs or (k < len(words) and words[k] in subs):
                    name, i = (subs[two], k + 1) if two in subs else (subs[words[k]], k)
                    break
                if k < len(words) and any(s.startswith(words[k] + ' ') for s in subs):   # uv tool -q run
                    m = k + 1
                    while m < len(words) and words[m].startswith('-') and words[m] != '--':
                        m += 2 if words[m] in valued else 1
                    if m < len(words) and words[k] + ' ' + words[m] in subs:
                        name, i = subs[words[k] + ' ' + words[m]], m
                        break
        if name in WRAPPERS:
            nxt = after_wrapper(name, words, i + 1)
            if isinstance(nxt, list):   # a package runner's unknown options: each place the command may start
                return any(check_words(words, depth + 1, raw, j) for j in nxt)
            if name == 'parallel' and any(a.split('=', 1)[0] in ('--sshlogin', '--slf', '--sshloginfile')
                                          or a.startswith('-S')
                                          for a in words[i + 1:nxt if isinstance(nxt, int) else len(words)]):
                return True   # runs its jobs on other hosts
            if isinstance(nxt, str):
                return net_text(nxt, depth + 1, raw)
            if nxt is None:
                return False
            if name in JOINED:
                return net_text(' '.join(words[nxt:]), depth + 1, raw)
            i = nxt
            continue
        args = words[i + 1:]
        if name in SHELLS:
            has_c, k, stdin = False, 0, False
            while k < len(args):
                a = args[k]
                if a == '--':
                    k += 1
                    break
                if a.startswith('--'):
                    k += 2 if a in ('--rcfile', '--init-file') else 1
                    continue
                if a[:1] in '-+' and len(a) > 1:
                    has_c = has_c or 'c' in a[1:]
                    if 's' in a[1:] and not has_c:
                        stdin = True   # the script comes from stdin
                        break
                    k += 2 if ('o' in a[1:] or 'O' in a[1:]) else 1
                    continue
                break
            if stdin or k >= len(args) or args[k] == '-':   # no script: it is read from stdin
                raise Unsure('a shell reading its script from stdin')
            return net_text(args[k], depth + 1, raw) if has_c else False
        if name == 'eval':
            return net_text(' '.join(args), depth + 1, raw)
        if name == 'su':
            for k, a in enumerate(args):
                if a in ('-c', '--command') and k + 1 < len(args):
                    return net_text(args[k + 1], depth + 1, raw)
                if a.startswith('--command='):
                    return net_text(a.partition('=')[2], depth + 1, raw)
            return False
        if name == 'find':
            seg = None
            for a in args:
                if seg is None:
                    if a in ('-exec', '-execdir', '-ok', '-okdir'):
                        seg = []
                elif a in (';', '+'):
                    if check_words(seg, depth + 1, raw):
                        return True
                    seg = None
                else:
                    seg.append(a)
            return bool(seg) and check_words(seg, depth + 1, raw)
        if INTERP.fullmatch(name):
            return interp_net(name, args, words)
        if name in NET_TOOLS:
            return tool_net(name, args, depth, raw)
        if name == 'openssl' and args[:1] in (['s_client'], ['s_time']):
            hosts = [args[k + 1] for k, a in enumerate(args[:-1]) if a in ('-connect', '-proxy')]
            return not hosts or not all(local_host(h) for h in hosts)
        return False
    return False


def net_text(text, depth, raw):
    """Whether shell text opens the network. Raises Unsure when it cannot be read."""
    if depth > NET_DEPTH:
        raise Unsure('nested too deep')
    if len(text) > NET_CAP:
        raise Unsure('longer than NET_CAP')
    if any(not local_host(m.group(1)) for m in DEV_NET.finditer(text)):
        return True   # bash's /dev/tcp/HOST/PORT and /dev/udp/HOST/PORT
    for words in shell_commands(text):
        for t in words.redirects:   # the same, written with quotes, backslashes or $'...' escapes
            m = DEV_NET.match(t.replace(GLOB, ''))
            if m and not local_host(m.group(1)):
                return True
            if t.startswith('/dev/') and VAR in t:
                raise Unsure('a /dev redirect target built from a variable')
        for w in words:
            if PROXY.match(w) and w.partition('=')[2] and not local_host(w.partition('=')[2]):
                return True   # http_proxy=... sends even a local call through another host
        if check_words(words, depth, raw):
            return True
    return False


def orchestrator_net(command):
    """The reason to refuse an orchestrator's Bash command because it opens the network, or None."""
    text = str(command or '')
    NET_DEADLINE[0] = time.monotonic() + NET_BUDGET
    try:
        return NET_REASON if net_text(text, 0, text) else None
    except Unsure as e:
        return NET_UNREAD.format(e)
    finally:
        NET_DEADLINE[0] = float('inf')


AFTER_PRINT = []   # what wipe counts as shown once emit has printed it
HOOK_LIMIT = 10_000   # characters; the host cuts a longer output, so its report was not shown


def emit(out):
    print(json.dumps(out))
    sys.stdout.flush()
    if len(json.dumps(out, ensure_ascii=False)) > HOOK_LIMIT:   # unescaped: \u codes are not what the user reads
        AFTER_PRINT.clear()
    while AFTER_PRINT:
        AFTER_PRINT.pop(0)()


def wipe_news(hook, prompt):
    """The report of a finished /wipe, for the next prompt the user types. wipe.news hands it out once, so a prompt the
    user did not type must not reach it. It looks at the process list itself, and only when a report waits."""
    AFTER_PRINT.clear()
    try:
        import burst, guard
        if hook.get('agent_id') or guard.is_report(prompt) or burst.marked_unattended():
            return None
        import wipe
        news = wipe.news(hook, AFTER_PRINT.append)
        return f'Show the user this report of their /wipe as it is:\n{news}' if news else None
    except Exception:
        return None


# What starts a wipe from a shell (spec wipe.md R2). `wipe.py list` only prints the plan, so it stays free.
WIPE_FILE = r'(?<![\w-])wipe\.py\b'
NOT_LIST = r"""(?!["']?[ \t]+["']?list(?![\w-]))"""
WIPE_PYTHON = r'\b(?:(?:python|pypy)[\d.]*|uvx|uv\s+run)\b'


# the command as a word, not a folder or file of that name
WIPE_SLASH = r'(?<![\w./~-])/wipe(?![\w/-]|\.\w)'
# programs that type keys into another program, and the bare word they would type
WIPE_TYPERS = (r'(?<![\w-])(?:send-keys|osascript|xdotool|cliclick|pexpect|sendline)(?![\w-])'
               r'|\bscreen\b[^\n]{0,200}?-X\s+(?:stuff|readbuf|paste)'
               r'|\btmux\b[^\n]{0,200}?\b(?:paste-buffer|set-buffer|load-buffer|send|pasteb|setb)\b|\bexpect\s+(?:-c\b|<<)')
WIPE_WORD = r'(?<![\w.-])/?wipe(?![\w./-])'
# tools whose text arrives later as a prompt of its own, so the command anywhere in it counts
SCHEDULERS = r'ScheduleWakeup|CronCreate|RemoteTrigger|SlashCommand|mcp__.*(?:schedul|cron|trigger|send_later|remind).*'
FILE_TOOLS = ('Read', 'Grep', 'Glob', 'Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'LSP')


def strings(value):
    """Every string in a tool's input, however deep."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from strings(item)


def only_looks(command):
    """Whether a shell command only reads, searches or writes a doc, with the exemptions of handslevel.forges."""
    import burst, handslevel, pause
    return bool(burst.PLAIN.fullmatch(command) or burst.searches(command) or handslevel.LOOKING.fullmatch(command)
                or pause.writes_doc(command))


def touches_wipe_state(tool, args, cwd):
    """Whether a tool call could write in the state folder of /wipe, where a file it made would pass as the token of a
    typed /wipe. It knows a path argument and the usual names of the folder in a shell command, not every way."""
    if tool in ('Read', 'Grep', 'Glob', 'LSP') or not isinstance(args, dict):
        return False
    if tool in ('Bash', 'Monitor'):
        command = str(args.get('command'))
        if only_looks(command):
            return False
        joined = command.replace('\\\n', '')
        folder = '|'.join(['guard/+state', 'CLAUDE_GUARD_STATE'] + [re.escape(p) for p in {STATE, real(STATE)}])
        return bool(re.search(r'state/+(?:\./+)*wipe(?![\w.-])', joined, re.I)
                    or re.search(folder, joined, re.I) and re.search(r'wipe|token-', joined, re.I))
    held = real(os.path.join(STATE, 'wipe')).casefold()
    for key, value in args.items():
        if str(key).lower().endswith('path') and isinstance(value, str):
            path = real(os.path.join(str(cwd or ''), os.path.expanduser(value))).casefold()
            if path == held or path.startswith(held + os.sep):
                return True
    return False


# A file of an agent's own that imports wipe could call wipe.token and wipe.wipe itself. The harness code and its tests
# import it, so a file in a harness/guard folder is not held.
WIPE_MODULE = r'wipe(?:_kinds|_copies)?'   # wipe.py and the modules that hold it and delete through it
IMPORTS_WIPE = re.compile(rf'(?:^|;)[ \t]*(?:from[ \t]+{WIPE_MODULE}[ \t]+import\b'
                          rf'|import[ \t]+(?:[\w.]+(?:[ \t]+as[ \t]+\w+)?[ \t]*,[ \t]*)*{WIPE_MODULE}(?![\w.]))'
                          rf'|(?:__import__|import_module|run_module)\(\s*["\']{WIPE_MODULE}["\']', re.M)


def own_code(path):
    return os.path.basename(path) == 'wipe.py' or os.path.dirname(real(path)).endswith('/harness/guard')


def writes_helper(args, cwd):
    """Whether a file tool puts an import of wipe in a Python file."""
    path = os.path.join(str(cwd or ''), str(args.get('file_path')))
    edits = args.get('edits')
    new = [args.get('content'), args.get('new_string')]
    new += [e.get('new_string') for e in edits if isinstance(e, dict)] if isinstance(edits, list) else []
    return not own_code(path) and any(isinstance(text, str) and (path.endswith('.py') or text.startswith('#!'))
                                      and IMPORTS_WIPE.search(text) for text in new)


def runs_helper(command, cwd):
    """Whether a shell command runs, under a python or by its path, a file that imports wipe, or a glob that the name
    wipe.py fits. It follows a leading cd only."""
    import fnmatch, handslevel
    command = command[:handslevel.LOOK_CAP].replace('\\\n', '')
    word = r"""[^\s"';&|<>()]"""
    moved = re.match(rf"""\s*cd[ \t]+["']?({word}+)""", command)
    base = os.path.join(str(cwd or ''), os.path.expanduser(moved[1]) if moved else '')
    under = (r'\b(?:uv[ \t]+run[ \t]+)?(?:(?:python|pypy)[\d.]*|uvx|uv[ \t]+run)(?:[ \t]+-\w+)*[ \t]+["\']?'
             rf'(?!-)({word}+)')
    by_path = r'(?:^|[;&|({])[ \t]*' + handslevel.BEFORE + rf"""["']?(?![-$])([^\s"';&|<>()=/]*/{word}+)"""
    for name in re.findall(under, command) + re.findall(by_path, command, re.M):
        last = os.path.basename(name).casefold()
        if re.search(r'[*?\[]', last) and fnmatch.fnmatchcase('wipe.py', last):
            return True
        path = os.path.join(base, os.path.expanduser(name))
        for file in (path, path + '.py'):   # .py for -m name
            try:
                if not os.path.isfile(file) or own_code(file):   # isfile before the open: a fifo would hold it
                    continue
                with open(file, encoding='utf-8', errors='replace') as f:
                    text = f.read(200_000)
            except (OSError, ValueError):
                continue
            if IMPORTS_WIPE.search(text) and (file.endswith('.py') or text.startswith('#!')):
                return True
    return False


def starts_wipe(tool, args, cwd=None):
    """Whether a tool call would start /wipe in the user's place: a prompt that starts with it, the wipe skill, or a shell
    command that types it into the user's hooks or claude, or runs or imports wipe.py, or a file that imports it.
    Reading, searching and editing stay free, with the exemptions of handslevel.forges. It refuses the known ways in,
    not every way."""
    if not isinstance(args, dict):
        return False
    if tool in ('Bash', 'Monitor'):
        import burst, handslevel
        command = str(args.get('command'))
        if only_looks(command):
            return False
        if runs_helper(command, cwd):
            return True
        joined = command.replace('\\\n', '')
        def has(pattern):
            return re.search(pattern, joined, re.I | re.M)
        if len(command) > handslevel.LOOK_CAP:
            joined = re.sub(r'[ \t]+', ' ', joined)
            return bool(has(WIPE_FILE) or has(r'/wipe(?![\w-])') or has(rf'\bimport {WIPE_MODULE}\b')
                        or has(WIPE_TYPERS) and has(WIPE_WORD))
        run = WIPE_FILE + NOT_LIST
        by_path = r"""["']?[^\s;&|<>"'({]*""" + run
        return bool(burst.types_command(joined, 'wipe')
                    or has(WIPE_TYPERS) and has(WIPE_WORD)
                    or has(r'(?<![\w./-])claude(?![\w./-])') and has(WIPE_SLASH)
                    or has(r'\bcq["\']?\s+(?:run|add)\b') and (has(WIPE_SLASH) or has(r'\s--\s+' + handslevel.BEFORE + by_path))
                    or has(r"""(?:-exec(?:dir)?|\b(?:ba|z|da)?sh\s+-\w*c|\beval)\s+["']?""" + handslevel.BEFORE + by_path)
                    or has(WIPE_PYTHON) and has(WIPE_FILE)
                    and has(r'\b(?:exec|execfile|system|popen|spawn\w*|execv\w*|subprocess\.\w+)\(')
                    or has(WIPE_PYTHON + r'[^;&|\n]{0,300}?' + run)
                    or has(r'(?:^|[;&|({]|\b(?:exec|then|do)\b)[^\S\n]*' + handslevel.BEFORE
                           + r"""["']?[^\s;&|<>"'({]*""" + run)
                    or has(run + r'[^;&\n]{0,300}?(?<!\|)\|(?!\|)[^;&|\n]{0,100}?' + WIPE_PYTHON)
                    or has(r"""<[ \t]*["']?[^\s;&|<>]{0,300}?""" + run + r'[^;&|\n]{0,300}?' + WIPE_PYTHON)
                    or has(rf'\b(?:import|from)\s+(?:[\w.]+\s*,\s*)*{WIPE_MODULE}(?![\w-])')
                    or has(r'(?<!\bgit commit )-m\s*wipe(?![\w-])')   # a commit message, not python's -m
                    or has(r'__import__|importlib|import_module|runpy|run_path|run_module') and has(rf'\b{WIPE_MODULE}\b'))
    if tool == 'Skill' and re.match(r'\s*/?(?:[\w.-]+:)?wipe(?![\w-])', str(args.get('skill')), re.I):
        return True
    if tool in FILE_TOOLS:   # the two files whose text a chat later runs as a prompt, and a helper that imports wipe
        if tool in ('Write', 'Edit', 'MultiEdit') and writes_helper(args, cwd):
            return True
        target = str(args.get('file_path'))
        return bool(tool not in ('Read', 'Grep', 'Glob', 'LSP')
                    and re.search(r'\.claude/(?:scheduled_tasks\.json|loop\.md)$', target, re.I)
                    and any(re.search(WIPE_SLASH, text, re.I) for text in strings(args)))
    if tool == 'Skill' or re.fullmatch(SCHEDULERS, str(tool), re.I):
        return any(re.search(WIPE_SLASH, text, re.I) for text in strings(args))
    return any(re.match(r'\s*/wipe(?![\w-])', text, re.I) for text in strings(args))


def decide(hook):
    if hook.get('hook_event_name') == 'UserPromptSubmit':
        sys.path.insert(0, HERE)
        import burst, guard
        prompt = str(hook.get('prompt') or '').lstrip()
        view = re.fullmatch(r'/agentview(\s+week)?\s*', prompt)
        if view:   # answered here: the prompt never reaches the model, so no tool runs
            try:
                import agentview
                return answered('Your /agentview screen:\n', agentview.screen(week=bool(view.group(1))))
            except Exception:
                return {'decision': 'block', 'reason': 'agentview could not read the logs.'}
        # spec wipe.md R14 and R15; answered here like /agentview
        if re.fullmatch(r'/wipe(?: (?:list|status|(?:yes|no)(?:[ ,]+(?:builds|\d+(?:-\d+)?))+))?', prompt.strip()):
            try:
                import wipe
                AFTER_PRINT.clear()
                text = wipe.typed(hook, AFTER_PRINT.append)
            except Exception:   # it may have started deleting before it failed
                return {'decision': 'block', 'reason': '/wipe failed, type /wipe status to see what it did.'}
            if text is None:
                return {'decision': 'block', 'reason': '/wipe was not run, only the user can run it, by typing it in a chat.'}
            return answered('Your /wipe result: ', text)
        command = re.fullmatch(r'(/pause|/unpause)\s*', prompt)
        if (command or re.match(r'/(?:un)?pause(?![\w-])', prompt, re.I)) and burst.unattended():   # spec pause.md R8: blocked, so the unpause skill's `!` fallback never runs, whatever follows the command
            return {'decision': 'block', 'reason': 'A headless or queued run cannot pause or unpause the harness. '
                                                   'Only the user can, by typing /pause or /unpause in a chat.'}
        if command:   # answered here like /agentview
            text, failed = typed_pause(command.group(1))
            return {'decision': 'block', 'reason': text} if failed else answered(f'Your {command.group(1)} result: ', text)
        if re.fullmatch(r'/quick[\s.,!?;:]*', prompt, re.I):   # no request in it, so there is nothing to lift the limits for
            if os.path.exists(quick_mark(hook)):
                os.remove(quick_mark(hook))
            return answered('Your /quick result: ', '/quick holds for one message, so type the request in the same message, '
                                                    'like `/quick what is in README.md?`. Nothing was lifted.')
        burst.typed(hook)
        lifted = guard.override(hook)
        if lifted and re.fullmatch(r'/override\s+off\W*', prompt, re.I):   # nothing else in it: answered here, like /unpause
            if guard.reserve_off():   # still on, so it could not be ended
                return {'decision': 'block', 'reason': lifted}
            return answered('Your /override off result: ', lifted)
        hands('typed', hook)
        note_choice(hook)
        # /quick counts for this message only, and never in a queue run: its prompt or the data it reads could carry the words
        quick = not guard.is_report(prompt) and not os.environ.get('CLAUDE_UNATTENDED') and QUICK.search(prompt)
        if quick:
            os.makedirs(STATE, exist_ok=True)
            pid = hook.get('prompt_id')
            pid = pid if isinstance(pid, str) else ''   # with no id the mark stays empty and lifts nothing
            with open(quick_mark(hook), 'w', encoding='utf-8') as f:
                f.write(pid)
        elif not guard.is_report(prompt) and os.path.exists(quick_mark(hook)):  # a worker's report is not a new prompt
            os.remove(quick_mark(hook))
        out = guard.prompted(hook)
        if lifted:
            out = guard.add_context(out, 'UserPromptSubmit', f'Tell the user in one line: {lifted}')
        for line in (hands('main_line', hook), rules_changed(hook), running_count(hook), held_line(hook, quick),
                     wipe_news(hook, prompt)):
            out = guard.add_context(out, 'UserPromptSubmit', line)
        if quick and pid and not re.match(r'/quick(?!\S)', prompt):   # a leading /quick loads the skill, which says this itself
            out = guard.add_context(out, 'UserPromptSubmit', QUICK_NOTE)
        return out
    event = hook.get('hook_event_name')
    if event in ('SubagentStart', 'SubagentStop', 'SessionStart'):   # none of these is a tool call to judge
        bound = child_event(hook) if event != 'SessionStart' else None
        # SessionStart is wired for compaction only, where an agent_id means a subagent's own
        text = event != 'SubagentStop' and hook.get('agent_id') and hands('sub_text', hook)
        text = '\n'.join(filter(None, (text, folder_note(hook, bound))))
        return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': text}} if text else None
    tool, args = hook.get('tool_name') or '', hook.get('tool_input') or {}
    # first: the checks below resolve paths, and one that raises would skip the rest of them
    if isinstance(args, dict) and any(str(k).lower().endswith('path') and isinstance(v, str) and unchecked(v)
                                      for k, v in args.items()):
        return deny(f'This path could not be checked, so {tool} is refused.')
    if agent_forges_pause(tool, args):
        return deny('Only the user can pause or unpause the harness, by typing /pause or /unpause themselves. Do not run '
                    'pause.py or touch its flag file. Tell the user if you think it should change.')
    if hands('forges', tool, args):
        return deny('Refused: this could set the hands on/off level, which only the user does, by typing /handsoff or '
                    '/handson. A command that runs the harness router with piped or redirected input counts too: run it '
                    'without the pipe or redirect, or ask the user.')
    if touches_wipe_state(tool, args, hook.get('cwd')):
        return deny('Refused: this could write in the state folder of /wipe, where a file can pass as a typed /wipe. Only '
                    'the harness writes there. Reading it stays free.')
    if starts_wipe(tool, args, hook.get('cwd')):
        return deny('Refused: this would start /wipe, which deletes files and only the user starts, by typing /wipe '
                    'themselves. Reading the script and `wipe.py list` stay free.')
    orchestrator = agent_type(hook.get('agent_type')) == 'orchestrator'
    if tool == 'Bash' and orchestrator:   # rule 10; an error here refuses, never allows
        try:
            reason = orchestrator_net(args.get('command'))
        except Exception:
            reason = NET_UNREAD.format('the check failed')
        if reason:
            return deny(reason)
    held = not hook.get('agent_id') and tool in ('Agent', 'Task', 'Workflow') and hold_words()
    if held:
        # a subagent's spawn is not refused here: pause.py holds it like any other tool call
        until = (' or until it lifts by itself just after the 5-hour reset' if 'usage' in held else
                 ' or until the Mac is on mains' if 'battery' in held else '')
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
            return deny('This queued job reads local files, so it does not open the web itself. Start `web-researcher` with '
                        '`model: "sonnet"`, and put no private file content in its brief.')
        if tool in ('Agent', 'Task') and agent_type(args.get('subagent_type')) != 'web-researcher':
            return deny('This queued job is read-only. The only agent it may start is `web-researcher`, with `model: "sonnet"`.')
    if (tool in ('Agent', 'Task') and agent_type(args.get('subagent_type')) == 'web-fetch'
            and (not hook.get('agent_id') or orchestrator)):   # rule 11, even under /quick
        return deny(WEB_FETCH_REASON)
    if tool == 'SendMessage':   # rule 15 for a restart, whoever sends it
        reason = heavy_over(hook, args.get('to')) or reserve_over(hook, args.get('to'))
        if reason:
            return deny(reason)
    if tool == 'SendMessage' and not hook.get('agent_id'):   # rule 4 for a restart, even under /quick
        reason = restart_full(hook, args.get('to'))
        if reason:
            return deny(reason)
    if not hook.get('agent_id') and quick_on(hook):
        if tool in ('Agent', 'Task', 'Workflow') and not str(args.get('description')).startswith('Save:'):
            return deny('The user asked for quick (/quick or "quick question"): do this yourself, without subagents. Your tool limit is off for this message.')
        if tool not in ('Agent', 'Task'):
            return None
    if not hook.get('agent_id'):
        reason = main_tool_limit(tool, args, hook.get('transcript_path'))
        if reason:
            return deny(reason)
    if tool in ('Agent', 'Task'):
        kind = agent_type(args.get('subagent_type')) or 'general-purpose'
        reason = send_back(kind, args) or start_spawn(hook, kind, args)
        return deny(reason) if reason else None
    if tool in ('WebSearch', 'WebFetch') and not hook.get('agent_id'):
        if re.search(r'opus|fable|mythos', main_model(hook['transcript_path'])):
            return deny('Internet searches run on Sonnet here: spawn the '
                        '`web-researcher` agent with `model: "sonnet"` and your question instead of searching from this model.')
    return None


if __name__ == '__main__':
    try:
        if not os.environ.get('CLAUDE_GUARD_PROBE'):
            out = decide(json.load(sys.stdin))
            if out:
                emit(out)
    except Exception as e:
        print(f'route hook: {e}', file=sys.stderr)
