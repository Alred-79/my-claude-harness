#!/usr/bin/env python3
"""Add the harness rules that only one side needs: main.md and routing.md to a session, subagent.md to a worker.
A queued run (CLAUDE_UNATTENDED) does its job itself, so it gets routing.md without main.md, and neither when it is
read-only, where the only subagent is web-researcher.

The orchestrator subagent gets routing.md and subagent.md: it routes work like the main chat but is a worker.
A subagent also gets its own skill cards, which menus.py writes to cards/<agent>.md. They are added here and not kept in
the agent file because workers opened the fitting skill more often when the cards came with their task.
Claude Code shows the agent only a 2,000 character preview of a text over 10,000 characters, so every case stays under it.
CLAUDE.md reaches both sides, so it holds only what both need. Fails open: on any error it adds nothing.
"""
import json, os, sys

RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'rules')
FILES = {'SessionStart': ['main.md', 'routing.md'], 'SubagentStart': ['subagent.md']}
ROUTERS = {'orchestrator'}  # subagents that also get routing.md
LEAN = {'Explore', 'web-researcher'}  # these set omitClaudeMd to stay small; their prompts carry what they need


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
    text = '\n\n'.join(open(p).read().strip() for p in paths)
    return {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': text}}


if __name__ == '__main__':
    try:
        out = decide(json.load(sys.stdin))
        if out:
            print(json.dumps(out))
    except Exception as e:
        print(f'harness rules not added: {e}', file=sys.stderr)
