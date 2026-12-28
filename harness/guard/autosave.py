#!/usr/bin/env python3
"""UserPromptSubmit, PostToolUse and Stop hook: have the main chat save before it is compacted.

From ASK tokens every prompt the user types carries a reminder to run the `save` skill, until the chat compacts.
Worker reports carry none. A turn that passes ASK with no prompt is reminded once, at a tool call or its end, if the
user wrote anything since the list of the last save that went through was made. It never holds a compaction up. Below
ASK no reminder is sent.
The size is the token usage of the last reply in the transcript; it leaves out the tool result that came after it.
A typed prompt also carries one line when items wait for /save (`queued`), at any size.
Fails open: on any error it does nothing.
"""
import json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import guard, project, wrapup

ASK = 350_000  # tokens; install.py sets the window so that compaction comes at about 400,000
USAGE = ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens', 'output_tokens')
NOW = ('If this message answers a waiting save list, act on the answer. If a list is waiting and the message is about '
       'something else, do not reprint it, only mention it in one line. With no list waiting and something settled or in '
       'progress not in docs/, send a background save worker now, described `Save: <headline>`, briefed as the `save` '
       'skill says for a record. It records with `project.py --record ROOT HEADLINE` and queues what needs the user with '
       '`project.py --ask ROOT KIND TEXT`. You do not run /save yourself. If a save worker is already running or nothing '
       'is missing, carry on without mentioning this.')
# The same under hands off. A record keeps a waiting list out, so it goes on with one waiting.
NOW_OFF = ('If this message answers a waiting save list, act on the answer. Hands off is on: do not reprint or ask about any '
           'other waiting list or queue item, name it as waiting in the wrap-up and go on with the work. With something settled'
           + NOW.partition('and something settled')[2])


def last_reply(path):
    """Tokens in use at the main chat's last reply, read from the end of the transcript; 0 right after a compaction."""
    with open(path, 'rb') as f:
        size, want = f.seek(0, os.SEEK_END), 1 << 20
        while True:
            f.seek(max(0, size - want))
            lines = f.read().split(b'\n')
            for line in reversed(lines if want >= size else lines[1:]):
                if b'"compact_boundary"' not in line and b'"usage"' not in line:
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if e.get('isSidechain'):
                    continue
                if e.get('subtype') == 'compact_boundary':
                    return 0
                m = e.get('message') or {}
                if e.get('type') == 'assistant' and m.get('usage') and m.get('model') != '<synthetic>':
                    return sum(m['usage'].get(k) or 0 for k in USAGE)
            if want >= size:
                return 0
            want *= 4


def unsaved(path, saved=0):
    """The uuid (or line number) of the user's latest message if it came after `saved`, else None."""
    wrote = None
    with open(path, errors='replace') as f:
        for n, line in enumerate(f):
            if '"user"' not in line and 'queued_command' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if wrapup.is_prompt(e) or wrapup.typed_meanwhile(e):
                wrote = (e.get('uuid') or n) if (project.stamp(e) or saved + 1) > saved else None
    return wrote


def queued(hook, session):
    """The line on what waits for /save: at 5 items or any clash, once per chat and again when the count grows."""
    try:
        items = project.queue(project.project_root(hook['cwd']))['items']
        n, path = len(items), os.path.join(wrapup.STATE, f'queued-{session}')
        told = int(project.read(path)) if os.path.exists(path) else 0
        tell = n > told and (n >= 5 or any(i['kind'] == 'clash' for i in items))
        now = n if tell else min(n, told)  # follows the queue down, so the next growth is told
        if now != told:
            os.makedirs(wrapup.STATE, exist_ok=True)
            with open(path, 'w') as f:
                f.write(str(now))
        more = '. Hands off is on: ask nothing, name this as waiting in the wrap-up' if project.hands_off(session) else ''
        return f'{n} item{"s wait" if n > 1 else " waits"} for /save{more}' if tell else None
    except Exception:
        return None  # an unreadable queue must not cost the save reminder


def reminder(hook, session):
    """The save reminder due from ASK tokens on, or None."""
    event = hook.get('hook_event_name')
    tokens = last_reply(hook['transcript_path'])
    path = os.path.join(wrapup.STATE, f'autosave-{session}.json')
    if tokens < ASK:
        if os.path.exists(path):
            os.remove(path)  # compacted since: start over
        return None
    if event != 'UserPromptSubmit':
        # the mark says this chat was reminded already; skip reading the whole transcript at every step
        if os.path.exists(path) or unsaved(hook['transcript_path'], project.saved_at(hook['session_id'])) is None:
            return None
    os.makedirs(wrapup.STATE, exist_ok=True)
    open(path, 'w').close()
    return f'This chat is at about {tokens // 1000},000 tokens and is compacted at about 400,000. ' + (
        NOW_OFF if project.hands_off(session) else NOW)


def decide(hook, env=os.environ):
    event, session = hook.get('hook_event_name'), re.sub(r'[^\w-]', '', str(hook.get('session_id') or ''))[:100]
    if hook.get('agent_id') or env.get('CLAUDE_UNATTENDED') or not session:
        return None
    if event == 'UserPromptSubmit' and guard.is_report(hook.get('prompt')):
        return None
    text = reminder(hook, session)
    if event == 'UserPromptSubmit':
        text = '\n'.join(filter(None, (text, queued(hook, session))))
    if not text:
        return None
    if event == 'Stop':
        return {'decision': 'block', 'reason': text}
    return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': text}}


if __name__ == '__main__':
    try:
        out = decide(json.load(sys.stdin))
        if out:
            print(json.dumps(out))
    except Exception as e:
        print(f'autosave skipped: {e}', file=sys.stderr)
