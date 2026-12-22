# mySkillsPublic

What is true now; anything reversed is taken out.

## Decisions
- The harness is to be installed in ~/.claude after a backup, once the /pause gate fix is pushed. Not installed yet. Why: evidence so far is from small made-up projects. (agreed, 2026-12-20)
- Use the harness on real work for about a week, then cut what went unused. Not: cutting most parts now; a $100-250 comparison with stock Claude Code first. (assumed, 2026-12-20)
- A command that mentions /heavy is refused unless it is a single plain grep or a git commit with quoted messages. Why: reviews kept finding ways past a shell parser. (assumed, 2026-12-20)
- `/save` shows a numbered list first (`yes` takes the recommended options; `/compact yes` saves then compacts). Specs are numbered R1..Rn and built only when Agreed; save turns end without a wrap-up. Details: specs/save-and-specs.md. (agreed, 2026-12-20)
- No spec-driven tool is adopted (OpenSpec, Spec Kit, BMAD, Kiro, Tessl, GSD, cc-sdd). Why: "none of them seem anything worth to take from". (you, 2026-12-20)
- `/think` stays the single-review version. Not: a looping version, which took over 40 minutes and bloated the answer. (you, 2026-12-19)
- Notes layout: PROJECT.md, STATE.md, specs/, plans/, notes/; the old decisions/, ideas/ and HISTORY.md still work. Details: specs/save-and-specs.md. (agreed, 2026-12-20)
- Give a rough cost and get a yes before big batches of agents, evals or test runs. (you, 2026-12-20)
- Speed rules for workers and orchestrators: specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- /pause has a known gap. The guard refuses the known ways for an agent to set the pause, but an agent with a shell can still find another. At worst it pauses work the user clears with /unpause. Parked: accept /pause only from a session the user started. (you, 2026-12-21)
- Typed /pause or /unpause is blocked in unattended runs; the no-forging rule covers every tool call. Why: a review found both gaps. Committed locally as 1873147, not pushed. (you, 2026-12-22)
- Saying "quick question" anywhere in a message, or /quick anywhere, turns on quick mode; ignored in unattended and read-only runs. (you, 2026-12-21)
- Usage hold at 95% and the subagent handoff hook: [notes](notes/queue-and-limits.md)
- Cheap read-only checks that answer the user's question are commissioned without asking; edits, bigger spending and anything outward still ask. Details: specs/commission-lookups.md. (you, 2026-12-21)
- Orchestrators list each step with what it needs first and launch every ready step in one message; a few minute piece stays in one worker; the main chat groups a request by files touched, one orchestrator per independent group. Why: about 70 recent runs launched in parallel only 4 times. (you, 2026-12-21)
- README rewritten with an intro and problem table checked against the code. (you, 2026-12-21)
- Save tidies up: on a yes, docs/work/removed/ entries over 30 days old are deleted and named in the save list. Details: specs/save-cleanup.md. (you, 2026-12-21)
- Phone notifications use Claude Code's Remote Control pushes (/remote-control and the two push settings in /config); nothing built. (you, 2026-12-21)
- Not doing a separate repo copy per chat: too much data. (you, 2026-12-21)
- Not doing a README vs code drift test, spec progress lines in /agentview, phone pings as a harness feature, or spend per spec. (you, 2026-12-21)
- Wrap-ups show only what changed while work runs or just finished, with no empty sections; the `Usage:` line stays as the hook writes it. Not built yet. (you, 2026-12-21)
- Harness rules for checking, workers, skills and cleanup: [notes](notes/harness-rules.md)
- AgentView and /pause: [AgentView spec](specs/agentview.md), [pause spec](specs/pause.md)
- Web research, queue jobs and the 90% wake-up: [notes](notes/queue-and-limits.md)
- No graph memory for now: Graphiti, Cognee, Mem0 and an ontology skill rejected. Why: thin evidence; they would add a second source of truth. Use Obsidian as an optional viewer of docs/ and the memory folders, plus the save's note checks. Report kept outside the repo (research/knowledge-graph-harness-2026-12-21/REPORT.md). (agreed, 2026-12-21)

## Features
- Cross-chat edit lock: built; specs/cross-chat-lock.md. One chat edits a repo or `~/.claude` at a time; worktrees not used by default.

## How we work
- Maps and visuals come as private artifacts with the link. Compacting handles topic changes; no new chat per topic. (you, 2026-12-20)
- A new main chat starts at about 39.2k tokens (was 59.9k before any cuts, 57.9k after the first cuts); harness rules are about 3k. Details: specs/checking-and-cost-rules.md. (measured 2026-12-21)

## Later
Not agreed work. Do not build or design for these.
- Harness learning layer: rules learned from its own usage, stored locally by project kind, public only after holding across kinds; record signals first. Parked 2026-12-22: Auto Dream only tidies memory; codistillation trains weights. Revisit when picked up.
- /pause leftovers: zero-width space before /unpause; pipes via env, xargs or a quoted claude; pause.py --unpause in unattended runs. Parked 2026-12-22. Revisit if one bites.
- docs/specs/pause.md Status line is not `Status: Agreed YYYY-MM-DD`, so project.py --progress refuses it. Parked 2026-12-22. Fix at its next edit.
- Cold-start check: a fresh agent reads only PROJECT.md and STATE.md and says where things stand, what is next and what is open. Parked 2026-12-20: try once in the trial week; icm-architect not adopted (unproven, second notes layout). Revisit after the trial week.
- Search inside one worker (qmd), only after a folder passes about 100 files. Parked 2026-12-21: not needed yet. Revisit if graph memory is wanted and this is not enough, or stronger evidence appears.
- Rattle (github.com/anthropics/rattle): skipped 2026-12-21. Linux-only proof-carrying code language; can't host the hooks or speed agents up. Revisit if it gains macOS support and a scripting use.
