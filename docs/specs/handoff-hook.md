# Spec: handoff hook near a subagent's context limit

Status: Agreed 2026-12-21

## Why
`harness/rules/subagent.md` asks a worker near 85% of its window to stop and end with a HANDOFF block. A worker cannot see its own token count, so it rarely does. A hook that can see it tells the worker once.

## Not included
- Main chats. They compact at their own window.
- Starting the fresh worker. The main chat or orchestrator still does that from the HANDOFF block.

## Requirements
- R1. WHEN a subagent's current context (input, cache read, cache creation and output tokens of its latest assistant message) reaches 85% of the point where it compacts, which is about 33,000 tokens below the `autoCompactWindow` in its agent file (changed 2026-12-21: 85% of the setting itself sits past the compaction point for every window under about 220k, so the note never came; review of 42c04df, real subagent transcripts) THEN a PostToolUse hook adds a note telling it to finish its current step and end with a HANDOFF block (goal, done, remaining, key file paths, decisions made, next step), as subagent.md says.
- R2. Once per agent: each agent hears the note at most once.
- R3. Main chats (no `agent_id`) are untouched.
- R4. Fails open: no agent type, no agent file, no `autoCompactWindow`, an unreadable transcript or any error adds nothing and blocks nothing.
- R5. Cheap: it reads only the tail of the transcript (or a cached count), never the whole file. The added time per tool call is measured and reported, target under 50 ms.
- R6. One reader: the token reading code is shared with `agentview.py`, not duplicated.

## How it works
- The builder picks where it runs; adding it to an existing PostToolUse process avoids a second Python start.
- A marker file in the guard's state folder records that an agent was told.

## Done-check
One test per requirement in `harness/guard/tests.py` (class HandoffHook), a timing run for R5, and the full guard suite passes.

## Check results
- R1-R6: passed 2026-12-21, opus review of 42c04df (R1 failed, reopened, fixed in 2396266 and rechecked), tests.py HandoffHook, full suite 471 OK. Added time per tool call about 0.4 to 0.8 ms median, 1.0 ms p90, worst case 11 ms (timing.py against the fa8e90f tree).
