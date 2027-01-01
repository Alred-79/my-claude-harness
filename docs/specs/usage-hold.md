# Spec: hold at 95%, resume after the reset

Status: Agreed 2026-12-21

## Why
At 95% of the 5 hour window the guard stops each subagent once, and its work is lost or queued as a read-only run. Holding the subagents with the /pause hold instead keeps their context, and they carry on by themselves just after the reset.

## Not included
- Holding main chats. They keep today's stop at 95% and the queue note.
- The weekly limit. It keeps today's behavior: no hold lasts past one 5 hour window.
- Unattended queue runs (`CLAUDE_UNATTENDED=1`) keep their own stop at 93%.

## Requirements
- R1. WHEN a tool call reaches the guard's PreToolUse hook with 5 hour usage at or over HARD (95%) and weekly usage under its HARD mark THEN the hold flag is set with reason `usage` and a release time of the window's `resets_at` plus 180 s (the same 3 minutes as the wake-up). From then on every subagent in every chat is held at its next tool call by the existing `pause.py` hook. A subagent is not given today's one-time stop at 95%; a main chat still is.
- R2. Main chats are never held, by either kind of hold.
- R3. WHEN the release time has passed THEN a usage hold no longer holds anything and is cleared once, with the same spawn record shift as `/unpause`. This happens in the hold itself, so it does not depend on any chat being open. WHEN `resets_at` is unknown THEN the release time is 5 hours after the hold began.
- R4. A hold the user set with `/pause` (reason `user`) is never cleared or changed by the automatic release or by R1. WHEN the user types `/pause` during a usage hold THEN it becomes a user hold.
- R5. WHEN the user types `/unpause` THEN it clears either kind. A usage hold is set at most once per 5 hour window, so after `/unpause` the same window does not set it again.
- R6. WHEN weekly usage is at or over its HARD mark THEN no usage hold is set and today's behavior applies.
- R7. Fails open like /pause: a missing, unreadable or corrupt flag, a bad reason or release time, or any error while setting or reading it holds nothing. A flag with no reason (written before this change) counts as a user hold.
- R8. `/agentview` shows the held state with its reason: `PAUSED by you since HH:MM`, or `PAUSED at 95% usage until HH:MM`. A main chat's refused spawn while held names the reason too.

## How it works
- The flag stays `state/hold.json`, now `{"since": <epoch>, "reason": "user" | "usage", "until": <epoch>}`; `until` only for `usage`.
- R1 lives in `guard.py`'s PreToolUse path. The call that sets the flag goes on; the hold starts at the next one, as /pause does. `once()` keyed by the window gives "at most once per window".
- The 24 h lapse of a user hold is unchanged.

## Done-check
One test per requirement in `harness/guard/test_*.py` (class UsageHold, plus AgentView for R8), with fail-open cases. The full guard suite passes.

## Check results
- R1-R8: passed 2026-12-21, opus review of 076d6aa and recheck of 2396266 (tests.py UsageHold, Pause, AgentView, Guard, HardStop), full suite 471 OK. Open minor: a millisecond race in guard.py usage_hold reads the flag kind after the lock is released.
