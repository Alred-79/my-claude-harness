#!/usr/bin/env python3
"""Stop hook: after a run with subagents or many steps, a turn end gets a wrap-up while work still runs, or when work
finished in that turn. A save's turn gets none.

A wrap-up holds only what changed since the user's last message. A turn had work finish when a worker or background
task reported in it, or it started a subagent or made many tool calls. The run starts at the user's last prompt. It can
also start at an earlier prompt whose work was still going when the later one was sent. That start is remembered until
nothing is running. It asks once per turn end and fails open. A queued run (CLAUDE_UNATTENDED) is never asked because it
ends on its STATUS line.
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
ASK = 'This run used subagents or many steps and some work is in no wrap-up. Write one now and do not redo any work.'


def wrapup_rule(path=RULES):
    """The "## Wrap-up" section of rules/main.md, so the format is written down once."""
    try:
        with open(path) as f:
            return f.read().split('## Wrap-up\n', 1)[1].split('\n## ', 1)[0].strip()
    except (OSError, IndexError):
        return 'End with a short "## Wrap-up" of only what changed since my last message. '\
            'Leave out empty sections and copy the `Usage:` line as written.'


RUNNING = ' Background work is in flight ({n} task(s)). Say what it is doing under State now.'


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


# A list the save worker returned: a group of the list, then its first numbered item.
SAVE_LIST = re.compile(r'(?m)^[\s#*_>]*(Needs your call|Decided|Specs|Dropped|For later)[*_:]*\s*\n[\s*_>]*\d+[.)] ')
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


def is_save_turn(transcript, last_message):
    """Whether this turn is a save's, which ends on the save's own output instead of a wrap-up: the user typed /save or
    /compact yes, or answered a save list shown just before, or a save worker returned, or the turn shows a save list.
    A turn that also started another worker or made many tool calls is not one."""
    with open(transcript, errors='replace') as f:
        lines = f.readlines()
    calls, last_call, start, before = 0, None, None, ''
    saves = set()
    for line in lines:
        if '"agentId"' in line:
            try:
                worker = save_id(json.loads(line))
                if worker:
                    saves.add(worker)
            except ValueError:
                pass
    for line in reversed(lines):  # from the end back to what started this turn, then the turn before for its list
        try:
            entry = json.loads(line)
        except ValueError:
            continue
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
    if start is None:
        return False
    said = text_of(start['message'].get('content'))
    command = ' '.join(re.sub('<[^>]*>', ' ', said).split())  # `<command-name>/save</command-name>` and the like
    return bool(re.match(r'(?i)(save )?/save\b', command) or re.fullmatch(r'(?i)(compact )?/compact( compact)? yes ?[.!]?', command)
                or said.startswith('<task-notification') and 'Agent "Save:' in said
                or handback(start) and handback(start) in saves
                or last_call and is_save(last_call)
                or SAVE_LIST.search(before) or SAVE_LIST.search(last_message or ''))


def run_size(transcript, since=None):
    """(tool calls, subagents started, uuid of the first request, work after the last wrap-up, whether work finished
    in the last turn) since the prompt `since`, or since the user's last prompt when `since` is None or no longer in the
    transcript. The fourth is None before any wrap-up, else the tool calls since it other than the saves. The last is
    True when the start of the turn cannot be found, so that an unsure case is asked."""
    calls = agents = turn_calls = 0
    fresh = None
    first, found, finished = None, since is None, True
    saves = set()  # ids of save workers, whose hand-backs are not work
    handed = set()  # ids that handed back, so the task-notification that repeats the report is not new work
    with open(transcript, errors='replace') as f:
        for line in f:
            if '"user"' not in line and '"tool_use"' not in line and 'queued_command' not in line \
                    and not re.search('(?i)wrap-?up', line):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            saves.add(save_id(entry))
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
                    notified and 'Agent "Save:' not in note and not repeat)
                if entry['type'] == 'user' and (notified or origin(entry).get('kind') == 'peer'):  # starts a turn
                    turn_calls, finished = 0, False
                if report:  # a worker that reports, maybe after the wrap-up
                    finished = True
                    if fresh is not None:
                        fresh += 1
            elif entry.get('type') == 'assistant' and not entry.get('isSidechain'):
                for block in entry.get('message', {}).get('content') or []:
                    if isinstance(block, dict) and block.get('type') == 'text' and HEADING.search(block.get('text') or ''):
                        fresh = 0
                    elif isinstance(block, dict) and block.get('type') == 'tool_use':
                        calls += 1
                        turn_calls += 1
                        worker = block.get('name') in ('Agent', 'Task') and not is_save(block)
                        agents += worker
                        finished = finished or worker or turn_calls >= MANY_CALLS
                        if fresh is not None and block.get('name') != 'Skill' and not is_save(block):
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
    live = [t for t in tasks if not (t.get('type') == 'shell' and SERVER.search(t.get('command', '')))]
    running = bool(live or data.get('session_crons'))
    calls, agents, first, fresh, finished = run_size(data['transcript_path'], since or None)
    if running and since is None:  # a message the user sends now joins this run
        remember(path, first)
    elif not running and since is not None:
        os.remove(path)  # everything is done; whatever happens next starts a new run
    if data.get('stop_hook_active') or HEADING.search(data.get('last_assistant_message') or ''):
        return None
    if (not agents and calls < MANY_CALLS) or fresh == 0:  # nothing, or only a save, since the last wrap-up
        return None
    if not running and not finished:  # a chat turn: no work runs and none ended in it
        return None
    if is_save_turn(data['transcript_path'], data.get('last_assistant_message')):
        return None  # a save ends on its own output
    reason = ASK + ' ' + wrapup_rule() + (RUNNING.format(n=len(live) or 1) if running else '')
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
