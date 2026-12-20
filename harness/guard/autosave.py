#!/usr/bin/env python3
"""PostToolUse and Stop hook: have the main chat save before it is compacted.

At ASK tokens it asks the main chat to run the `save` skill, and from REMIND it asks again for anything the user wrote
since the last save. It never holds a compaction up. Below ASK nothing happens, so a chat compacted after a long break at
a smaller size is not touched.
The size is the token usage of the last reply in the transcript; it leaves out the tool result that came after it.
Fails open: on any error it does nothing.
"""
import json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wrapup

ASK, REMIND = 350_000, 390_000  # tokens; install.py sets the window so that compaction comes at about 400,000
USAGE = ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens', 'output_tokens')
NOW = ('Run the `save` skill now for what was settled, reversed, parked or ruled out, and for work in progress, that is '
       'not in docs/ yet. If nothing is missing, carry on and do not mention this.')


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


def unsaved(path):
    """The uuid (or line number) of the user's latest message if no save was sent since, else None."""
    wrote = None
    with open(path, errors='replace') as f:
        for n, line in enumerate(f):
            if '"user"' not in line and 'queued_command' not in line and 'Save:' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if wrapup.is_prompt(e) or wrapup.typed_meanwhile(e):
                wrote = e.get('uuid') or n
            elif e.get('type') == 'assistant' and not e.get('isSidechain'):
                for b in e.get('message', {}).get('content') or []:
                    if isinstance(b, dict) and b.get('name') in ('Agent', 'Task') and wrapup.is_save(b):
                        wrote = None
    return wrote


def decide(hook, env=os.environ):
    event, session = hook.get('hook_event_name'), re.sub(r'[^\w-]', '', str(hook.get('session_id') or ''))[:100]
    if hook.get('agent_id') or env.get('CLAUDE_UNATTENDED') or not session:
        return None
    tokens = last_reply(hook['transcript_path'])
    path = os.path.join(wrapup.STATE, f'autosave-{session}.json')
    if tokens < ASK:
        if os.path.exists(path):
            os.remove(path)  # compacted since: start over
        return None
    try:
        with open(path) as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    level = REMIND if tokens >= REMIND else ASK
    if state.get('level') == ASK == level:
        return None  # asked already; skip reading the whole transcript at every step
    wrote = unsaved(hook['transcript_path'])
    if wrote is None or (state.get('level') == level and state.get('about') == wrote):
        return None
    os.makedirs(wrapup.STATE, exist_ok=True)
    with open(path, 'w') as f:
        json.dump({'level': level, 'about': wrote}, f)
    text = f'This chat is at about {tokens // 1000},000 tokens and is compacted at about 400,000. ' + NOW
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
