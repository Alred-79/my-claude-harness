#!/usr/bin/env python3
"""A subagent near the end of its window is told once to finish its step and end with a HANDOFF block
(docs/specs/handoff-hook.md). guard.py calls note() on PostToolUse, so no second Python start is added.

The window is `autoCompactWindow` in the agent's own file, and the note is measured against OFFSET below it, where it compacts. The current context is the input, cache read, cache creation
and output tokens of the transcript's latest assistant reply, read from the tail of the file only (R5). agentview.py uses
the same reader (R6). Any error adds nothing (R4)."""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
# installed at <config>/harness/guard, with the agents at <config>/agents, and the repo has the same layout
AGENTS = os.environ.get('CLAUDE_GUARD_AGENTS') or os.path.join(os.path.dirname(os.path.dirname(HERE)), 'agents')
SHARE = 0.85
OFFSET = 33000   # Claude Code compacts about this far below autoCompactWindow (install.py MAIN_WINDOW: 433000 compacts at 400,000)
CHUNK = 64 << 10   # bytes read per step back from the end
CAP = 2 << 20      # at most this many bytes are read, and a reply further back is not looked for
CONTEXT = ('input_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens', 'output_tokens')
SPENT = ('input_tokens', 'cache_creation_input_tokens', 'output_tokens')   # what agentview counts as used up
NAME = re.compile(r'[\w.-]+')
FIELD = re.compile(r'^autoCompactWindow:\s*(\d+)\s*$', re.M)
NOTE = ('Your context is past 85% of the point where you compact ({used:,} of {window:,} tokens). Finish your current step, then stop and '
        'end your reply with a HANDOFF block that gives the goal, what is done, what is remaining, the key file paths, the '
        'decisions made and the next step, as your worker rules say. A fresh worker finishes from it. Start no new work.')


def count(usage, keys=CONTEXT):
    """The tokens in one reply's usage under these keys."""
    usage = usage if isinstance(usage, dict) else {}
    return sum(n for n in (usage.get(k) for k in keys) if isinstance(n, int))


def context_of(line):
    """The context size one transcript line shows, or None if it is not an assistant reply with usage."""
    if b'"usage"' not in line or b'"assistant"' not in line:
        return None
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    message = entry.get('message') if isinstance(entry, dict) and entry.get('type') == 'assistant' else None
    n = count(message.get('usage')) if isinstance(message, dict) else 0
    return n or None   # a synthetic reply shows zero


def last_context(path, cap=CAP, chunk=CHUNK):
    """The context size of the latest assistant reply in a transcript, reading back from its end in chunks and never more
    than `cap` bytes. None if none is found there."""
    with open(path, 'rb') as f:
        end = f.seek(0, os.SEEK_END)
        pos, rest = end, b''
        while pos > 0 and end - pos < cap:
            step = min(chunk, pos, cap - (end - pos))
            pos -= step
            f.seek(pos)
            lines = (f.read(step) + rest).split(b'\n')
            rest = lines.pop(0) if pos > 0 else b''   # may be cut off, so it joins the next chunk back
            for line in reversed(lines):
                n = context_of(line)
                if n:
                    return n
    return None


def window(kind, agents=None):
    """`autoCompactWindow` from the frontmatter of the agent file for `kind`, or None."""
    if not isinstance(kind, str) or not NAME.fullmatch(kind) or kind.startswith('.'):
        return None
    try:
        with open(os.path.join(agents or AGENTS, f'{kind}.md'), encoding='utf-8', errors='replace') as f:
            text = f.read(8192)
    except OSError:
        return None
    if not text.startswith('---'):
        return None
    head = text[3:].split('\n---', 1)[0]
    found = FIELD.search(head)
    return int(found.group(1)) or None if found else None


def own_transcript(hook):
    """The subagent's own transcript, <chat folder>/<session>/subagents/agent-<id>.jsonl. Hooks may name the chat's."""
    path, session, aid = hook.get('transcript_path'), hook.get('session_id'), hook.get('agent_id')
    if not (isinstance(path, str) and isinstance(session, str) and isinstance(aid, str)):
        return None
    name = f'agent-{aid}.jsonl'
    if os.path.basename(path) == name:
        return path
    if os.sep in session or os.sep in aid:
        return None
    return os.path.join(os.path.dirname(path), session, 'subagents', name)


def note(hook, state=None):
    """The note for this tool call, or ''. Said once per agent, marked by a file made with O_EXCL."""
    try:
        if not hook.get('agent_id'):   # R3: a main chat
            return ''
        size = window(hook.get('agent_type'))
        path = size and own_transcript(hook)
        point = size - OFFSET   # where it really compacts
        used = path and point > 0 and last_context(path)
        if not used or used < SHARE * point:
            return ''
        if not state:
            import usage
            state = usage.STATE
        safe = re.sub(r'[^\w.-]', '_', f"{hook.get('session_id')}-{hook['agent_id']}")
        os.close(os.open(os.path.join(state, f'handoff-{safe}'), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except Exception:   # R4, and FileExistsError for R2
        return ''
    return NOTE.format(used=used, window=point)
