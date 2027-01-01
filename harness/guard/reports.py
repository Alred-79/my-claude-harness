#!/usr/bin/env python3
"""Keeps each orchestrator's last report on disk, so one lost to compaction can be read again.

SubagentStop stores it at <state>/reports/<session>--<agent>.md, the latest stop winning. Stop marks it dealt with
(a `.done` file beside it) when the main chat's transcript shows its task-notification or hand-back carrying the
stored text, or a whole Read of the file, newer than the file and with no compaction after it. SessionStart (compact, resume) names the rest. Whenever
unsure it is named again. No model call, and no failure here may block or crash a stop."""
import datetime, html, json, os, re, sys, time

import handoff, route, wrapup

KEEP, KEEP_SECONDS = 50, 14 * 86400
NAMED = 5  # paths the note names
LONG = 200  # a shorter report must be all a delivery says, not only a piece of it
LATER = '\n\n--- Later reply, after a new message ---\n\n'


def folder():
    return os.path.join(route.STATE, 'reports')


def safe(ident):
    """An id as part of a file name. Runs of hyphens become one, so `--` only ever splits session from agent."""
    return re.sub('-+', '-', re.sub(r'[^\w-]', '', ident))[:100] if isinstance(ident, str) else ''


def done(path):
    return path[:-len('.md')] + '.done'


def remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def wakes(entry):
    """Whether this entry is a new message to the agent. A tool result, a harness nudge (isMeta, no origin) and a
    compaction summary are none."""
    if (entry.get('attachment') or {}).get('type') == 'queued_command':
        return True
    if entry.get('type') != 'user' or entry.get('isCompactSummary') or entry.get('isMeta') and not wrapup.origin(entry):
        return False
    content = (entry.get('message') or {}).get('content')
    return not any(isinstance(b, dict) and b.get('type') == 'tool_result'
                   for b in (content if isinstance(content, list) else []))


def odd(entry):
    """Whether a field that is read as a mapping is something else."""
    return not (all(isinstance(entry.get(k) or {}, dict) for k in ('message', 'attachment'))
                and isinstance(wrapup.origin(entry), dict))


def report_of(hook):
    """The message of the agent's last SubagentHandback call, else its last message. When a new message woke it after
    that call, the hand-back and then what it last said after each such message, so neither is lost."""
    found = earlier = None
    replies, text = [], ''  # text: what the agent last said since it was last woken
    before = {}  # {hand-back call id: what was found before it}, to undo a refused one
    try:
        with open(hook.get('agent_transcript_path') or handoff.own_transcript(hook), errors='replace') as f:
            for entry in wrapup.entries(f):
                if odd(entry):
                    continue
                if wakes(entry):
                    if found:
                        found, earlier, replies = None, found, []
                    elif earlier and text:
                        replies.append(text)
                    text = ''
                content = (entry.get('message') or {}).get('content')
                for block in content if isinstance(content, list) else []:
                    if not isinstance(block, dict):
                        continue
                    if block.get('type') == 'tool_result' and block.get('is_error') and block.get('tool_use_id') in before:
                        found = before.pop(block['tool_use_id'])
                    elif block.get('name') == 'SubagentHandback' and isinstance(block.get('input') or {}, dict):
                        before[block.get('id')] = found
                        found = (block.get('input') or {}).get('message') or found
                    elif block.get('type') == 'text' and entry.get('type') == 'assistant':
                        text = block.get('text') or text
    except (OSError, TypeError):
        pass
    last = str(hook.get('last_assistant_message') or '')
    if found or not earlier:
        return str(found or last)
    return LATER.join(str(part) for part in [earlier, *replies, last] if part)


def prune():
    with os.scandir(folder()) as found:
        kept = sorted(((e.stat().st_mtime, e.path) for e in found if e.name.endswith('.md')), reverse=True)
    for n, (at, path) in enumerate(kept):
        if n >= KEEP or time.time() - at > KEEP_SECONDS:
            remove(path)
            remove(done(path))


def store(hook):
    session, agent = safe(hook.get('session_id')), safe(hook.get('agent_id'))
    if hook.get('agent_type') != 'orchestrator' or not session or not agent:
        return
    text = report_of(hook)
    if not text:
        return
    os.makedirs(folder(), exist_ok=True)
    path = os.path.join(folder(), f'{session}--{agent}.md')
    with open(path + '.tmp', 'w', encoding='utf-8', errors='replace') as f:
        f.write(text)
    remove(done(path))
    os.replace(path + '.tmp', path)
    prune()


def dealt(path):
    """Whether the file as it is now was marked dealt with: its .done holds the mtime that was judged."""
    try:
        with open(done(path)) as f:
            return f.read() == repr(os.path.getmtime(path))
    except (OSError, ValueError):
        return False


def waiting(session):
    """{agent: path} of this chat's reports not dealt with, newest first."""
    session = safe(session)
    if not session or not os.path.isdir(folder()):
        return {}
    start = session + '--'
    paths = [os.path.join(folder(), n) for n in os.listdir(folder()) if n.startswith(start) and n.endswith('.md')]
    return {os.path.basename(p)[len(start):-len('.md')]: p
            for p in sorted(paths, key=os.path.getmtime, reverse=True) if not dealt(p)}


def when(entry):
    try:
        return datetime.datetime.fromisoformat(str(entry.get('timestamp')).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return 0


def plain(text):
    """A report as written or as delivered: the harness escapes some tags and may reflow lines."""
    return ' '.join(html.unescape(text).replace('<\\', '<').split())


def carries(part, delivered):
    """Whether one of the delivered texts is this stored part, or holds it when it is too long to be there by chance."""
    return any(part == text or len(part) >= LONG and part in text for text in delivered)


def shown(entry):
    """What this entry puts before the main chat's model: the (id, report text) it delivers, and the (call id, path) of
    each whole-file Read it asks for."""
    if entry.get('isSidechain'):
        return None, []
    if entry.get('type') == 'assistant':
        content = (entry.get('message') or {}).get('content')
        return None, [(b.get('id'), route.real((b.get('input') or {}).get('file_path'))) for b in content
                      if isinstance(b, dict) and b.get('type') == 'tool_use' and b.get('name') == 'Read'
                      and isinstance(b.get('input') or {}, dict) and not {'offset', 'limit'} & set(b.get('input') or {})
                      ] if isinstance(content, list) else []
    delivery = entry.get('type') == 'user' or (entry.get('attachment') or {}).get('type') == 'queued_command'
    if delivery and (wrapup.handback(entry) or wrapup.origin(entry).get('kind') == 'task-notification'):
        return (safe(wrapup.reporter(entry)), plain(wrapup.report_text(entry))), []
    return None, []


def succeeded(entry):
    """The call ids of the tool results in this entry that are no error."""
    content = (entry.get('message') or {}).get('content')
    return [b.get('tool_use_id') for b in content if isinstance(b, dict) and b.get('type') == 'tool_result'
            and not b.get('is_error')] if entry.get('type') == 'user' and isinstance(content, list) else []


def settle(hook):
    """Marks the reports the main chat has seen by the end of this turn."""
    left = waiting(hook.get('session_id'))
    if not left:
        return
    stored = {}  # {agent: (mtime, path, parts)}, the mtime read before the file so a newer file is never marked
    for agent, path in left.items():
        at = os.path.getmtime(path)
        with open(path, encoding='utf-8', errors='replace') as f:
            stored[agent] = at, route.real(path), [plain(part) for part in f.read().split(LATER)]
    seen, asked = set(), {}  # asked: {call id: (path, when)} of Reads with no result yet
    delivered = {}  # {agent: report texts delivered since the last compaction}
    with open(hook['transcript_path'], errors='replace') as f:
        for entry in wrapup.entries(f):
            if odd(entry):
                continue
            if entry.get('subtype') == 'compact_boundary':
                seen.clear()
                delivered.clear()
                asked.clear()
                continue
            delivery, reads = shown(entry)
            asked.update({call: (path, when(entry)) for call, path in reads})
            if delivery:
                agent, text = delivery
                delivered.setdefault(agent, set()).add(text)
                if agent in stored and when(entry) >= stored[agent][0] \
                        and all(carries(part, delivered[agent]) for part in stored[agent][2]):
                    seen.add(agent)
            for call in succeeded(entry):
                read, then = asked.pop(call, (None, 0))
                seen |= {a for a, (at, path, _) in stored.items() if path == read and then >= at}
    for agent in seen:
        with open(done(left[agent]), 'w') as f:
            f.write(repr(stored[agent][0]))


def note(hook):
    if hook.get('source') not in ('compact', 'resume') or hook.get('agent_id'):
        return ''
    paths = list(waiting(hook.get('session_id')).values())
    if not paths:
        return ''
    more = len(paths) - NAMED
    return ('Orchestrator reports this chat may not have seen. Read the ones you need:\n'
            + ', '.join(paths[:NAMED]) + (f' and {more} more in the same folder' if more > 0 else ''))


def run(hook):
    """What the hook prints."""
    try:
        event = hook.get('hook_event_name')
        if event == 'SubagentStop':
            store(hook)
        elif event == 'Stop':
            settle(hook)
        elif event == 'SessionStart':
            return note(hook)
    except Exception as e:  # a stop is never blocked for a report
        print(f'reports.py: {type(e).__name__}: {e}', file=sys.stderr)
    return ''


if __name__ == '__main__':
    try:
        text = run(json.load(sys.stdin))
    except ValueError:
        text = ''
    if text:
        print(text)
