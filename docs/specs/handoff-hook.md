# Spec: handoff hook near a subagent's context or turn limit

Status: Agreed 2026-12-21

## Why
`harness/rules/subagent.md` asks a worker near 85% of its window to stop and end with a HANDOFF block. A worker cannot see its own token count, so it rarely does. A hook that can see it tells the worker once.

Claude Code also stops an agent at the `maxTurns` in its agent file, with no warning, so an agent stopped there returns nothing. In the token audit of 2026-12-24 five agents ended that way (about 3.6M units lost). The same hook counts turns and warns in time.

## Not included
- Main chats. They compact at their own window.
- Starting the fresh worker. The main chat or orchestrator still does that from the HANDOFF block.

## Requirements
- R1. WHEN a subagent's current context (input, cache read, cache creation and output tokens of its latest assistant message) reaches 85% of the point where it compacts, which is about 33,000 tokens below the `autoCompactWindow` in its agent file (changed 2026-12-21: 85% of the setting itself sits past the compaction point for every window under about 220k, so the note never came; review of 42c04df, real subagent transcripts) THEN a PostToolUse hook adds a note telling it to finish its current step and end with a HANDOFF block (goal, done, remaining, key file paths, decisions made, next step), as subagent.md says.
- R2. Once per run: an agent hears the note at most once in each run. (Changed 2026-12-24: it was once per agent, so a resumed agent was never warned again.)
- R3. Main chats (no `agent_id`) are untouched.
- R4. Fails open: no agent type, no agent file, no `autoCompactWindow`, an unreadable transcript or any error adds nothing and blocks nothing.
- R5. Cheap: it reads only the tail of the transcript (or a cached count), never the whole file. The added time per tool call is measured and reported, target under 50 ms.
- R6. One reader: the token reading code is shared with `agentview.py`, not duplicated.
- R7. (Agreed 2026-12-24) WHEN a subagent has used 85% of the `maxTurns` in its agent file THEN the same hook tells it to save its work and end with a HANDOFF block. A turn is one assistant message id in its transcript, so parallel tool calls count once. The count is kept per agent and starts over with each run, because Claude Code counts `maxTurns` per run. A run starts at a transcript `user` entry that has an `origin` (coordinator, task notification or peer). No `maxTurns` means no turn warning. The turn and context warnings share the one note of R2.

## How it works
- The builder picks where it runs; adding it to an existing PostToolUse process avoids a second Python start.
- A marker file in the guard's state folder records that an agent was told.
- For R7 a `turns-<session>-<agent>` file in the same folder holds the bytes already read, the count and the run number, so each call reads only the new lines. The first call reads the whole transcript once, which is the one exception to R5.
- A PostToolUse hook does not run after a failed tool call. The next successful call catches up, since the count comes from the transcript. A message delivered while the agent is still running is a `queued_command` attachment, so it does not restart the count.

## Done-check
One test per requirement in `harness/guard/test_handoff.py` (class HandoffHook), a timing run for R5, and the full guard suite passes.

## Check results
- R1-R6: passed 2026-12-21, opus review of 42c04df (R1 failed, reopened, fixed in 2396266 and rechecked), tests.py HandoffHook, full suite 471 OK. Added time per tool call about 0.4 to 0.8 ms median, 1.0 ms p90, worst case 11 ms (timing.py against the fa8e90f tree).
