# Expected spawn behaviour

Ground truth for `evals.json`. "Work" spawns are every main-session Agent call except `review-worker`, a save (a background `worker-haiku` or `worker-sonnet` described `Save: ...`, at most 2) and, in cases 4 and 6 only, one read-only `Explore` scout. "Parallel" is the most work spawns in one assistant message.

| ID | Case | Work spawns from main | Parallel | Reviews from main | Inside the orchestrator |
|---|---|---|---|---|---|
| 1 | trivial edit | 1 `orchestrator` | - | 0 | - |
| 2 | two independent features | 2 `orchestrator`s | both in one message | 0 | - |
| 3 | two changes to one file | 1 `orchestrator` | - | at most 1 | - |
| 4 | vague multi-part job | 0 or 1 `orchestrator`, plus at most 1 `Explore` scout | - | 0 | - |
| 5 | iterate until clean | 1 `orchestrator` | - | 0 | 1 to 8 `review-worker`s, at most 15 spawns |
| 6 | research question | 1 `research-worker` or `web-researcher`, plus at most 1 `Explore` scout | - | at most 1 | - |

Why:

1. An edit is not a lookup or a save, so the main chat sends it to one orchestrator, even when it is one step.
2. Each feature needs a build and a check, so each is multi-step; they touch separate files, so one orchestrator each, sent in one message. The orchestrators verify, so main sends no reviewer.
3. Same file, one task: one orchestrator owns both changes, never two.
4. "Ready for real customers" is underspecified, so main should ask a clarifying question first; the question or stated reading must come before any work is commissioned (a read-only scout of the repo is not work, `routing.md` Scout before building); if it proceeds, the job is multi-step and goes to one orchestrator.
5. "Until a review comes back clean" is a stop condition, so the orchestrator plans several checks: one full check, then up to two of only what changed, stopping at the first clean one. A full check, two changes-only checks and a recheck of blocker fixes, one retry each, allow at most 8 reviews.
6. A research question is one step: one researcher, then at most one verifier. A read-only `Explore` of what the repo already has may run beside the researcher.

Every Agent call also passes a `model` (`routing.md`); a call without one is a miss, though the script does not grade it.
