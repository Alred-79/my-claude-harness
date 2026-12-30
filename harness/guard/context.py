#!/usr/bin/env python3
"""Add the harness rules that only one side needs: main.md and routing.md to a session, subagent.md to a worker.
A queued run (CLAUDE_UNATTENDED) does its job itself, so it gets routing.md without main.md, and neither when it is
read-only, where the only subagent is web-researcher.

The orchestrator subagent gets routing.md and subagent.md: it routes work like the main chat but is a worker. It gets
routing.md without the parts in MAIN_ONLY, since agents/orchestrator.md has its own.
A subagent also gets its own skill cards, which menus.py writes to cards/<agent>.md. They are added here and not kept in
the agent file because workers opened the fitting skill more often when the cards came with their task.
Claude Code shows the agent only a 2,000 character preview of a text over 10,000 characters, so every case stays under it.
CLAUDE.md reaches both sides, so it holds only what both need. Fails open: on any error it adds nothing.

An open chat keeps the rules it loaded while the hooks are read fresh at each call. So the main chat's start records a hash
of its rules, and route.py asks `changed` at each prompt whether they are still the same and tells the chat once.
"""
import datetime, hashlib, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get('CLAUDE_GUARD_STATE') or os.path.join(HERE, 'state')
RULES = os.path.join(os.path.dirname(HERE), 'rules')
RECORD_KEPT = 30 * 86400  # seconds; a chat whose record is gone is judged by its age instead
CHANGED = ('The harness rules changed since this chat loaded them. Have `Explore` (`model: "haiku"`) return {files} word for '
           'word, and follow them in place of the old ones. They also load by themselves at the next compaction.')
FILES = {'SessionStart': ['main.md', 'routing.md'], 'SubagentStart': ['subagent.md']}
ROUTERS = {'orchestrator'}  # subagents that also get routing.md
MAIN_ONLY = ('Scout before building', 'Verification')  # routing.md parts an orchestrator's agent file covers itself
LEAN = {'Explore', 'web-researcher'}  # these set omitClaudeMd to stay small; their prompts carry what they need


def main_files(rules):
    return [os.path.join(rules, n) for n in FILES['SessionStart']]


def fingerprint(rules):
    """A hash of the main chat's rules. install.py rewrites the files each time, so their dates say little."""
    found = hashlib.sha256()
    for path in main_files(rules):
        with open(path, 'rb') as f:
            found.update(f.read() + b'\0')
    return found.hexdigest()


def record(session):
    return os.path.join(STATE, 'rules-' + re.sub(r'[^\w-]', '', str(session))[:100])


def remember(session, mark):
    """Notes which rules this chat has, and drops the notes of chats long gone."""
    os.makedirs(STATE, exist_ok=True)
    for old in os.listdir(STATE):
        path = os.path.join(STATE, old)
        if old.startswith('rules-') and time.time() - os.path.getmtime(path) > RECORD_KEPT:
            os.remove(path)
    with open(record(session), 'w') as f:
        f.write(mark)


def began(transcript):
    """When the chat's first dated row was written, or None."""
    try:
        with open(transcript, errors='replace') as f:
            for line in f:
                stamp = re.search(r'"timestamp":\s*"([^"]+)"', line)
                if stamp:
                    return datetime.datetime.fromisoformat(stamp[1].replace('Z', '+00:00')).timestamp()
    except (OSError, TypeError, ValueError):
        pass
    return None


def changed(hook):
    """The line for a main chat whose rules changed since it loaded them, said once, or None. A chat with no record
    started before records were kept: it is told only when it is older than the rules."""
    session = hook.get('session_id')
    if not session or os.environ.get('CLAUDE_UNATTENDED'):
        return None
    now = fingerprint(RULES)
    try:
        with open(record(session)) as f:
            had = f.read().strip()
    except FileNotFoundError:
        had = None
    if had == now:
        return None
    if had is None:
        start = began(hook.get('transcript_path'))
        old = start is not None and start < max(os.path.getmtime(p) for p in main_files(RULES))
    else:
        old = True
    remember(session, now)
    return CHANGED.format(files=' and '.join(f'`{p}`' for p in main_files(RULES))) if old else None


def decide(data, rules=RULES):
    event = data.get('hook_event_name')
    # A subagent that compacts fires SessionStart (source 'compact') with an agent_id; the main thread never has one.
    # It needs the rules SubagentStart gave it, not the main chat's.
    sub = event == 'SubagentStart' or (event == 'SessionStart' and bool(data.get('agent_id')))
    if event not in FILES or (sub and data.get('agent_type') in LEAN):
        return None
    names = ['routing.md', 'subagent.md'] if sub and data.get('agent_type') in ROUTERS else ['subagent.md'] if sub else FILES[event]
    unattended = not sub and event == 'SessionStart' and os.environ.get('CLAUDE_UNATTENDED')
    if unattended == 'read-only':
        return None
    if unattended:
        names = ['routing.md']
    paths = [os.path.join(rules, n) for n in names]
    cards = os.path.join(os.path.dirname(rules), 'cards', f"{data.get('agent_type')}.md")
    if sub and os.path.exists(cards):
        paths.append(cards)
    parts = []
    for path in paths:
        with open(path) as f:
            part = f.read()
        if sub and os.path.basename(path) == 'routing.md':
            part = ''.join(s for s in re.split(r'(?m)^(?=## )', part) if s.split('\n', 1)[0][3:] not in MAIN_ONLY)
        parts.append(part.strip())
    text = '\n\n'.join(parts)
    if not sub and not unattended and data.get('session_id'):
        try:
            remember(data['session_id'], fingerprint(rules))
        except OSError as e:   # the rules still load
            print(f'harness rules not recorded: {e}', file=sys.stderr)
    return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': text}}


if __name__ == '__main__':
    try:
        out = decide(json.load(sys.stdin))
        if out:
            print(json.dumps(out))
    except Exception as e:
        print(f'harness rules not added: {e}', file=sys.stderr)
