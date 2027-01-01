# Spec: commission a cheap check instead of offering it

Status: Agreed 2026-12-21

## Why
The main chat kept offering lookups ("want me to check what the phone app supports?") instead of sending a worker. The user should not have to ask.

## Requirements
- R1. `harness/rules/main.md` gets one rule of one or two lines: when a cheap read-only check would answer the user's question (a lookup, reading files, checking what a tool supports), commission it instead of offering it. Ask first only for edits, spending beyond a lookup, or anything outward facing.
- R2. It agrees with `harness/rules/shared.md` "Mention extra work at the end, a line each, and leave it undone": that line is about extra work, not the question asked. Reword whichever line needs it so they cannot be read as conflicting.
- R3. Every start context stays under the 10,000 character cap the tests check.

## Done-check
The context tests in `harness/guard/test_context.py` pass, and a read of both lines finds no conflict.

## Check results
- R1-R3: passed 2026-12-21, opus review of a767a6c (no conflict with shared.md, routing.md, subagent.md), Installer.test_what_a_hook_adds_stays_under_claude_codes_limit OK.
