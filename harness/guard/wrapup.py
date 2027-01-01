#!/usr/bin/env python3
"""Stop hook: a wrap-up is asked for when an agent the main chat started finishes, and when a round of work ends.

An agent that finishes is asked about at the end of the turn its report arrived in, even while others still run
(unwrapped). One wrap-up covers all that reported in that turn. The report of a save, of a read-only lookup (LOOKUPS) and
one that ends on a HANDOFF block ask for none: a handed-on task is wrapped up when its last agent is done. Any other turn
end while work runs is a relay (a short status, an answer, a save list) and is never asked.

A round ends at a turn end with no background agent or shell task still in flight. A server left running on purpose,
a timer, a task whose status says it finished and a save worker do not count as in flight. A running monitor does.
The round must have had work: a subagent that is no save worker and no lookup, or many tool calls. Work must also have
finished in the last turn: a worker or background task reported in it, or it started a subagent or made many tool calls.
A save's turn gets none.

The round starts at the user's last prompt. It can also start at an earlier prompt whose work was still going when the
later one was sent. That start is remembered until nothing is running. Once a wrap-up is written it asks again only
after new work in the same round. A wrap-up holds only what changed since the user's last message. It fails open. A
queued run (CLAUDE_UNATTENDED) is never asked because it ends on its STATUS line.
"""
import json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get('CLAUDE_GUARD_STATE') or os.path.join(HERE, 'state')

MANY_CALLS = 15
# A server left running on purpose never finishes, so it does not count as work still in flight.
# Matched where a server is launched, so that `--start-epoch 3` or `--split dev` is not one.
SERVER = re.compile(r'''
      \b(npm|pnpm|yarn|bun|make)\b[^;&|]*?[\s:](dev|start|serve|watch|preview)(?![\w-])
    | \b(npx|next|nuxt|astro|remix|wrangler|netlify|vercel|ng|hugo|mkdocs|jekyll|firebase|webpack|cargo)\s+
      (dev|start|serve|server|watch|preview)(?![\w-])
    | (^|[;&|]\s*)serve\s
    | \b(http\.server|runserver|uvicorn|gunicorn|flask\s+run|rails\s+(s|server))(?![\w-])
    | \bvite(?![\w.-]|\s+build)
    | (?<!\S)--watch(?![\w-])
    | \b(node|nodemon|bun|deno|tsx|ts-node|python3?)\s+(\S*/)?server\.(js|ts|mjs|cjs|py)\b
''', re.X)
HEADING = re.compile(r'(?mi)^#{1,3}\s*wrap-?up\b')
RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules', 'main.md')
ASK = 'All work in this round has finished and some of it is in no wrap-up. Write one now and do not redo any work.'
ASK_ONE = ('An agent you started has finished and its report is in no wrap-up. Write one now that covers each agent that '
           'finished this turn, and do not redo any work.')
# Agent types that only read and answer. A round of only these (or a save) is a lookup, not a task, and gets no wrap-up.
LOOKUPS = frozenset({'Explore', 'web-researcher', 'web-fetch', 'claude-code-guide'})


def wrapup_rule(path=RULES):
    """The "## Wrap-up" section of rules/main.md, so the format is written down once."""
    try:
        with open(path) as f:
            return f.read().split('## Wrap-up\n', 1)[1].split('\n## ', 1)[0].strip()
    except (OSError, IndexError):
        return 'End with a short "## Wrap-up" of only what changed since my last message. '\
            'Leave out empty sections and copy the `Usage:` line as written.'


def usage_line(data):
    """The usage line for State now, or '': guard.py decides who gets it, and no failure stops the request."""
    try:
        import guard
        return guard.usage_note(data)
    except Exception as e:
        print(f'wrap-up usage line skipped: {e}', file=sys.stderr)
        return ''


def level_line(data):
    """The hands on / hands off level for State now, or '': no failure stops the request."""
    try:
        import handslevel
        return handslevel.wrapup_line(data)
    except Exception as e:
        print(f'wrap-up level skipped: {e}', file=sys.stderr)
        return ''


def text_of(content):
    if isinstance(content, list):
        content = ' '.join(b.get('text', '') for b in content if isinstance(b, dict) and b.get('type') == 'text')
    return ' '.join(str(content or '').split())


def is_prompt(entry):
    """A message the user sent, not a tool result, worker report, timer or compaction summary."""
    if entry.get('type') != 'user' or entry.get('isSidechain') or entry.get('isMeta') or entry.get('isCompactSummary'):
        return False
    if (entry.get('origin') or {'kind': 'human'}).get('kind') != 'human':
        return False
    content = entry.get('message', {}).get('content')
    if isinstance(content, list):
        return not any(isinstance(b, dict) and b.get('type') == 'tool_result' for b in content)
    return bool(content) and not content.startswith(('<local-command', '<task-notification'))


def typed_meanwhile(entry):
    """A message the user typed while the model was working: logged as an attachment, not as a prompt."""
    a = entry.get('attachment') or {}
    return (entry.get('type') == 'attachment' and not entry.get('isSidechain') and a.get('type') == 'queued_command'
            and (a.get('origin') or {}).get('kind') == 'human' and a.get('commandMode', 'prompt') == 'prompt')


def is_save(block):
    """The worker the `save` skill sends. A save on its own needs no wrap-up."""
    return str((block.get('input') or {}).get('description', '')).startswith('Save:')


def is_lookup(block):
    """A read-only lookup agent or the page worker (rules/main.md), which on its own is no task to wrap up."""
    given = block.get('input') or {}
    return given.get('subagent_type') in LOOKUPS or bool(PAGE_WORKER.match(str(given.get('description', ''))))


PAGE_WORKER = re.compile(r'Apps: page(?::|$)')   # not "Apps: page speed fix"


# A list the save worker returned: a group of the list, then its first numbered item.
SAVE_LIST = re.compile(r'(?m)^[\s#*_>]*(Needs your call|Decided|Specs|Dropped|For later)[*_:]*\s*\n[\s*_>]*\d+[.)] ')
# A report that is itself a save list, such as from a worker sent to return the list word for word: it opens on a group.
# Every newline is matched in one way only, so a long run of them stays linear.
LIST_REPORT = re.compile(r'\A[\s`#*_>]*(Needs your call|Decided|Specs|Dropped|For later)[*_:]*[ \t]*\r?\n'
                         r'(?:[ \t>]*\r?\n)*[ \t*_>]*\d+[.)] ')
SAVE_WORD = re.compile(r'(?i)\bsave\s+list\b')   # a call such as "Return the save list text", not "Finish the save shrink"
ANSWER = re.compile(r'(?i)^\W*(yes|no|ok|okay|sure|approve|deny|drop|explain)\b|\b\d{1,2}\b')


def origin(entry):
    return entry.get('origin') or (entry.get('attachment') or {}).get('origin') or {}


def handback(entry):
    """The id of the subagent whose final report this entry delivers, '' for a report with no id, or None for any other
    entry. A report is logged as a message from a peer."""
    o = origin(entry)
    return str(o.get('senderTaskId') or '') if o.get('handback') and not entry.get('isSidechain') else None


def save_id(entry):
    """The id of the save worker this tool result started, or None. A hand-back names its sender only by id."""
    r = entry.get('toolUseResult')
    if not isinstance(r, dict) or not str(r.get('description', '')).startswith('Save:'):
        return None
    return str(r['agentId']) if r.get('agentId') else None


def entries(lines):
    """The transcript lines that are JSON objects. Any other line is skipped, so one odd line cannot stop the check."""
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield entry


DELIVERED = 'report was delivered to you as a message'


def said(entry):
    """The text an entry delivers: a message's content, or the prompt of one that arrived while the model worked."""
    return (entry.get('message') or {}).get('content') or (entry.get('attachment') or {}).get('prompt')


def report_text(entry):
    """The text of the report a hand-back or task-notification delivers, '' when none is found."""
    o = origin(entry)
    if o.get('handbackReportText'):
        return str(o['handbackReportText'])
    content = said(entry)
    if isinstance(content, list):
        content = '\n'.join(b.get('text', '') for b in content if isinstance(b, dict) and b.get('type') == 'text')
    content = str(content or '')
    result = re.search('<result>(.*?)(</result>|\\Z)', content, re.S)
    return result[1] if result else content.split('The report follows:', 1)[1] if 'The report follows:' in content else ''


def called(lines):
    """The description of the Agent call that started each subagent, by its id, from the calls' tool results."""
    found = {}
    for entry in lines:
        r = entry.get('toolUseResult')
        if isinstance(r, dict) and r.get('agentId'):
            found[str(r['agentId'])] = str(r.get('description') or '')
    return found


# The summary of a notice from an agent that ended its turn while its own workers run. Its report comes later.
WAITS = re.compile(r'<summary>Agent ".*" is waiting on its own background work')
# A first person line near the end of a result that says its writer still waits. Waiting on the user does not count.
WAITING = re.compile(r'''(?imx)
      \bI('m|\ am|'ll|\ will)\s+(still\s+|now\s+)?wait(ing)?\b(?!\s+(for|on)\s+(you\b|your\b|the\ (user|owner)))
    | ^\W*(still\ )?waiting\ (for|on)\s+(?!you\b|your\b|the\ (user|owner))
    # "is still running" in a sentence that does not deny it, as "nothing of mine is still running" does
    | (^|[.!?]\s)((?!\b(nothing|none|no)\b|[.!?]\s).)*?\b(is|are)\ still\ (running|going)\b
''')
# How a tool result that left work running opens, by tool.
STARTED = {'Agent': r'Async agent launched.*?agentId: ([\w-]+)', 'Task': r'Async agent launched.*?agentId: ([\w-]+)',
           # The last two forms are a command that was moved there while it ran.
           'Bash': r'Command (?:running in background with |(?:did not complete within its \S+ timeout and )?'
                   r'was moved to the background \()ID: ([\w-]+)',
           'Monitor': r'Monitor started \(task ([\w-]+)'}


def outstanding(path, until):
    '''The ids of the work that the agent whose transcript is at `path` started and had no end for by `until`: agents,
    shell commands other than servers, and monitors. A transcript that cannot be read has none.'''
    calls, live = {}, set()
    try:
        with open(path, errors='replace') as f:
            lines = list(entries(f))
    except OSError:
        return live
    for entry in lines:
        if str(entry.get('timestamp') or '') > until:
            break
        content = (entry.get('message') or {}).get('content')
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get('type') == 'tool_use':
                calls[block.get('id')] = block
                continue
            call = calls.get(block.get('tool_use_id')) if block.get('type') == 'tool_result' else None
            if not call or block.get('is_error'):
                continue
            name, given, result = call.get('name'), call.get('input') or {}, text_of(block.get('content'))
            if name == 'TaskStop':
                live.discard(str(given.get('task_id')))
            elif name == 'SendMessage':
                if re.search(r'"success":\s*true', result) and re.search('queued for delivery|[Rr]esum', result):
                    to = re.search(r'"resumedAgentId":\s*"([\w-]+)"', result)
                    to = to[1] if to else str(given.get('to'))
                    if to != 'main':  # the parent never reports back to its child
                        live.add(to)
            elif name in STARTED:
                started = re.match(STARTED[name], result)
                if started and not (name == 'Bash' and SERVER.search(str(given.get('command') or ''))):
                    live.add(started[1])
        if origin(entry).get('handback'):  # every line of an agent's transcript is a sidechain, so not handback()
            live.discard(str(origin(entry).get('senderTaskId')))
        note = text_of(said(entry)) if entry.get('type') in ('user', 'attachment') else ''
        if note.startswith('<task-notification') and '<status>' in note and not WAITS.search(note.split('<result>', 1)[0]):
            told = re.search('<task-id>([^<]*)</task-id>', note)
            if told:
                live.discard(told[1].strip())
    return live


def paused(entry, transcript):
    '''Whether this task-notification only says that its agent ended a turn and has not finished: its summary or the
    harness says it waits, or its result says so and the agent's own transcript still has work outstanding.'''
    note = text_of(said(entry))
    if not note.startswith('<task-notification'):
        return False
    if WAITS.search(note.split('<result>', 1)[0]) or entry.get('resultEndsInWaitingNote') \
            or (entry.get('attachment') or {}).get('resultEndsInWaitingNote'):
        return True
    told = re.search(r'<task-id>\s*([\w-]+)\s*</task-id>', note)
    if not told or '<status>completed</status>' not in note or not WAITING.search(report_text(entry)[-600:]):
        return False
    own = os.path.join(os.path.splitext(transcript)[0], 'subagents', f'agent-{told[1]}.jsonl')
    return bool(outstanding(own, str(entry.get('timestamp') or '')))


def news(entry, transcript, saves, handed, described=None):
    """Whether this entry is the report of a worker that is no save: a hand-back, or a task-notification that names
    its agent, is no pause and does not only repeat a hand-back. A report of a worker whose call says "save
    list" (such as "Return the save list text") is a save's when it opens on a save list. `described` maps a worker's id to its call's description."""
    sender = handback(entry)
    note = text_of(said(entry))
    named = re.search(r'Agent "([^"]*)"', note) if note.startswith('<task-notification') else None
    what = (described or {}).get(sender, '') if sender is not None else named[1] if named else ''
    if SAVE_WORD.search(what) and LIST_REPORT.search(report_text(entry)):
        return False
    if sender is not None:
        return sender not in saves
    if paused(entry, transcript):
        return False
    told = re.search('<task-id>([^<]*)</task-id>', note)
    return bool(named) and not named[1].startswith('Save:') and not (told and told[1].strip() in handed and DELIVERED in note)


# A report that passes its task on: a line of it opens on `HANDOFF:` or is only that word, as a heading or bold too, and
# what follows does not open on "none".
HANDED_ON = re.compile(r'(?m)^[ \t#*>_`-]*(?:HANDOFF|Handoff)(?: block| BLOCK)?[*_`]*(?::|[ \t\r]*$)(?!\W*(?i:none)\b)')


def lookup_calls(entry):
    """The ids of the Agent calls in this entry that start a read-only lookup."""
    content = (entry.get('message') or {}).get('content')
    return {b['id'] for b in content if isinstance(b, dict) and b.get('type') == 'tool_use' and b.get('id')
            and b.get('name') in ('Agent', 'Task') and is_lookup(b)} if isinstance(content, list) else set()


def started_by(entry, calls):
    """The id of the agent this tool result started, when its call is one of `calls`, else None."""
    r, content = entry.get('toolUseResult'), (entry.get('message') or {}).get('content')
    if calls and isinstance(r, dict) and r.get('agentId') and isinstance(content, list) \
            and any(isinstance(b, dict) and b.get('tool_use_id') in calls for b in content):
        return str(r['agentId'])
    return None


def reporter(entry):
    """The id of the agent whose report this entry delivers, or None."""
    told = re.search('<task-id>([^<]*)</task-id>', text_of(said(entry)))
    return handback(entry) or (told[1].strip() if told else None)


def unwrapped(transcript):
    """Whether the last turn holds the report of an agent the main chat started, with no wrap-up after it. A save, a
    lookup and a report that hands its task on do not count. Reports delivered one after the other are one turn."""
    saves, handed, calls, lookups, described = set(), set(), set(), set(), {}
    due = answered = False
    with open(transcript, errors='replace') as f:
        for entry in entries(f):
            if entry.get('isSidechain'):
                continue
            if entry.get('type') == 'assistant':
                answered = True
                calls |= lookup_calls(entry)
                content = (entry.get('message') or {}).get('content')
                if any(isinstance(b, dict) and b.get('type') == 'text' and HEADING.search(b.get('text') or '')
                       for b in (content if isinstance(content, list) else [])):
                    due = False
                continue
            saves.add(save_id(entry))
            lookups.add(started_by(entry, calls))
            described.update(called([entry]))
            if handback(entry):
                handed.add(handback(entry))
            if answered and entry.get('type') == 'user' and (
                    is_prompt(entry) or origin(entry).get('kind') == 'peer'
                    or text_of(said(entry)).startswith('<task-notification')):
                due = answered = False
            if news(entry, transcript, saves, handed, described) and (reporter(entry) or '') not in lookups \
                    and not HANDED_ON.search(report_text(entry)):
                due = True
    return due


def saves_running(transcript):
    """How many save workers were started in the background and have not reported yet. A save call whose result is
    an error (held by route.py, denied, refused) never started, so it is not counted."""
    flagged, launched, done, anon = [], set(), set(), 0
    with open(transcript, errors='replace') as f:
        for entry in entries(f):
            if entry.get('isSidechain'):
                continue
            content = (entry.get('message') or {}).get('content')
            if entry.get('type') == 'assistant':
                flagged += [b.get('id') for b in content if isinstance(b, dict) and b.get('type') == 'tool_use'
                            and b.get('name') in ('Agent', 'Task') and is_save(b)
                            and (b.get('input') or {}).get('run_in_background') is True] if isinstance(content, list) else []
                continue
            failed = {b.get('tool_use_id') for b in content if isinstance(b, dict) and b.get('type') == 'tool_result'
                      and b.get('is_error') and b.get('tool_use_id')} if isinstance(content, list) else set()
            flagged = [i for i in flagged if i not in failed]
            r = entry.get('toolUseResult')
            if save_id(entry) and (r.get('isAsync') or r.get('status') == 'async_launched'):
                launched.add(save_id(entry))
            sender = handback(entry)
            note = text_of(content or (entry.get('attachment') or {}).get('prompt'))
            if sender and sender in launched:
                done.add(sender)
            elif note.startswith('<task-notification') and 'Agent "Save:' in note:
                told = re.search('<task-id>([^<]*)</task-id>', note)
                if told:
                    done.add(told[1].strip())
                else:
                    anon += 1
    return max(0, max(len(flagged), len(launched)) - len(done) - anon)


FINISHED = frozenset({'completed', 'complete', 'done', 'finished', 'failed', 'error', 'killed', 'stopped', 'cancelled',
                      'canceled'})


def readable(tasks):
    return isinstance(tasks, list) and all(isinstance(t, dict) for t in tasks)


def in_flight(tasks, transcript):
    """Whether a background agent, shell or monitor task still runs. A server, a timer, a finished task and a save are not."""
    if not readable(tasks):
        return True  # unsure, so no wrap-up
    agents = named_saves = 0
    for t in tasks:
        kind = str(t.get('type') or '').lower()
        if str(t.get('status') or '').lower() in FINISHED:
            continue
        if re.search('shell|bash', kind):
            if not SERVER.search(str(t.get('command') or '')):
                return True
        elif 'monitor' in kind:  # it waits on a job and wakes the chat when it fires
            return True
        elif re.search('agent|workflow|teammate', kind):
            if str(t.get('description') or '').startswith('Save:'):
                named_saves += 1
            else:
                agents += 1
    return agents > 0 and agents > max(0, saves_running(transcript) - named_saves)


def is_save_turn(transcript, last_message):
    """Whether this turn is a save's, which ends on the save's own output instead of a wrap-up: the user typed /save or
    /compact yes, or answered a save list shown just before, or a save worker returned, or the turn shows a save list.
    A turn that also started another worker or made many tool calls is not one, nor one that a worker other than a
    save reported in."""
    with open(transcript, errors='replace') as f:
        lines = list(entries(f))
    calls, last_call, start, before = 0, None, None, ''
    saves, handed = set(), set()
    for entry in lines:
        if save_id(entry):
            saves.add(save_id(entry))
        if handback(entry):
            handed.add(handback(entry))
    for entry in reversed(lines):  # from the end back to what started this turn, then the turn before for its list
        content = (entry.get('message') or {}).get('content')
        if entry.get('isSidechain'):
            continue
        if entry.get('type') == 'assistant':
            for block in reversed(content if isinstance(content, list) else []):
                if not isinstance(block, dict):
                    continue
                if start is None and block.get('type') == 'tool_use':
                    last_call, calls = last_call or block, calls + 1
                    if block.get('name') in ('Agent', 'Task') and not is_save(block) or calls >= MANY_CALLS:
                        return False
                elif start is not None and block.get('type') == 'text':
                    before = (block.get('text') or '') + '\n' + before
        elif entry.get('type') == 'user' and (is_prompt(entry) or text_of(content).startswith('<task-notification')
                                              or origin(entry).get('kind') == 'peer'):
            if start is not None:
                break
            start = entry
            if not is_prompt(entry) or not ANSWER.search(text_of(content)):
                break
    if start is None or news(start, transcript, saves, handed, called(lines)):
        return False
    said = text_of(start['message'].get('content'))
    command = ' '.join(re.sub('<[^>]*>', ' ', said).split())  # `<command-name>/save</command-name>` and the like
    return bool(re.match(r'(?i)(save )?/save\b', command) or re.fullmatch(r'(?i)(compact )?/compact( compact)? yes ?[.!]?', command)
                or said.startswith('<task-notification') and 'Agent "Save:' in said
                or handback(start) and handback(start) in saves
                or last_call and is_save(last_call)
                or SAVE_LIST.search(before) or SAVE_LIST.search(last_message or ''))


def run_size(transcript, since=None):
    """(tool calls, subagents started other than saves and lookups, uuid of the first request, work after the last
    wrap-up, whether work finished in the last turn) since the prompt `since`, or since the user's last prompt when `since` is None or no longer in the
    transcript. The fourth is None before any wrap-up, else the tool calls since it other than the saves and lookups. The last is
    True when the start of the turn cannot be found, so that an unsure case is asked."""
    calls = agents = turn_calls = 0
    fresh = None
    first, found, finished = None, since is None, True
    saves = set()  # ids of save workers, whose hand-backs are not work
    asked, lookups = set(), set()  # calls that start a lookup, and the agents they started
    handed = set()  # ids that handed back, so the task-notification that repeats the report is not new work
    with open(transcript, errors='replace') as f:
        for line in f:
            if '"user"' not in line and '"tool_use"' not in line and 'queued_command' not in line \
                    and not re.search('(?i)wrap-?up', line):
                continue
            entry = next(entries([line]), None)
            if entry is None:
                continue
            saves.add(save_id(entry))
            asked |= lookup_calls(entry)
            lookups.add(started_by(entry, asked))
            sender = handback(entry)
            if sender:
                handed.add(sender)
            if is_prompt(entry):
                turn_calls, finished = 0, False
                if since is None or entry.get('uuid') == since:
                    calls = agents = 0
                    fresh = None
                    first, found = entry.get('uuid'), True
            elif not found:
                continue
            elif entry.get('type') in ('user', 'attachment') and not entry.get('isSidechain'):
                attached = entry.get('attachment') or {}
                note = text_of(entry.get('message', {}).get('content') or attached.get('prompt'))
                told = re.search('<task-id>([^<]*)</task-id>', note)
                notified = (note.startswith('<task-notification')
                            or attached.get('commandMode') == 'task-notification')
                # The notification that only repeats a hand-back says so. A later one for that agent is news.
                repeat = told and told[1].strip() in handed and 'report was delivered to you as a message' in note
                report = sender not in saves if sender is not None else (
                    notified and 'Agent "Save:' not in note and not repeat and not paused(entry, transcript))
                if entry['type'] == 'user' and (notified or origin(entry).get('kind') == 'peer'):  # starts a turn
                    turn_calls, finished = 0, False
                if report:  # a worker that reports, maybe after the wrap-up
                    finished = True
                    if fresh is not None and (reporter(entry) or '') not in lookups:
                        fresh += 1
            elif entry.get('type') == 'assistant' and not entry.get('isSidechain'):
                for block in entry.get('message', {}).get('content') or []:
                    if isinstance(block, dict) and block.get('type') == 'text' and HEADING.search(block.get('text') or ''):
                        fresh = 0
                    elif isinstance(block, dict) and block.get('type') == 'tool_use':
                        calls += 1
                        turn_calls += 1
                        worker = block.get('name') in ('Agent', 'Task') and not is_save(block)
                        agents += worker and not is_lookup(block)
                        finished = finished or worker or turn_calls >= MANY_CALLS
                        if fresh is not None and block.get('name') != 'Skill' and not is_save(block) and not is_lookup(block):
                            fresh += 1
    if not found:
        return run_size(transcript)
    return calls, agents, first, fresh, finished


def open_run(session):
    """File holding the first prompt of a run that was still going at an earlier stop."""
    name = re.sub(r'[^\w-]', '', str(session or ''))[:100]
    return name and os.path.join(STATE, f'wrapup-{name}')


def remember(path, uuid):
    if not path or not uuid:
        return
    os.makedirs(STATE, exist_ok=True)
    for old in os.listdir(STATE):  # sessions that never finished
        p = os.path.join(STATE, old)
        if old.startswith('wrapup-') and time.time() - os.path.getmtime(p) > 7 * 86400:
            os.remove(p)
    with open(path, 'w') as f:
        f.write(uuid)


def decide(data):
    if os.environ.get('CLAUDE_UNATTENDED'):
        return None  # a queued run must end on its STATUS line, which cq reads
    tasks = data.get('background_tasks')
    if data.get('hook_event_name') != 'Stop' or tasks is None:
        return None  # None: an older Claude Code cannot say whether work is still running
    path = open_run(data.get('session_id'))
    since = None
    if path and os.path.exists(path):
        with open(path) as f:
            since = f.read().strip()
    running = in_flight(tasks, data['transcript_path'])
    calls, agents, first, fresh, finished = run_size(data['transcript_path'], since or None)
    if running:
        if since is None:  # a message the user sends now joins this run
            remember(path, first)
    elif since is not None:
        os.remove(path)  # everything is done; whatever happens next starts a new run
    if data.get('stop_hook_active') or HEADING.search(data.get('last_assistant_message') or ''):
        return None
    if readable(tasks) and unwrapped(data['transcript_path']):  # an agent finished, whether or not others still run
        return ask(ASK_ONE, data)
    if running:  # mid-round: a relay, not the end of the task
        return None
    if (not agents and calls < MANY_CALLS) or fresh == 0:  # nothing, or only a save, since the last wrap-up
        return None
    if not finished:  # a chat turn: no work ended in it
        return None
    if is_save_turn(data['transcript_path'], data.get('last_assistant_message')):
        return None  # a save ends on its own output
    return ask(ASK, data)


def ask(why, data):
    reason = why + ' ' + wrapup_rule()
    reason += level_line(data)
    line = usage_line(data)
    reason += f' {line}' if line else ''
    return {'decision': 'block', 'reason': reason}


if __name__ == '__main__':
    try:
        out = decide(json.load(sys.stdin))
        if out:
            print(json.dumps(out))
    except Exception as e:
        print(f'wrap-up check skipped: {e}', file=sys.stderr)
