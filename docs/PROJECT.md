# My Claude Harness

What is true now; anything reversed is taken out.

Always ask me about:

## Decisions
- Hands on is every chat's default. `/handsoff` lets real forks go ahead on the recommendation, marked assumed, and `/handson` returns. An always surface list still asks at every level, plus the project's own line. Details are in docs/HARNESS.md. (you, 2026-12-24)
- Hands off security: the command counts only as the latest human-typed message, after a live test that prompts reach the transcript before UserPromptSubmit. Not: the route.py pattern list as the seal. (you, 2026-12-24)
- The harness is installed in ~/.claude from main. Backups: ~/.claude/backups/pre-install-2026-12-22/ and -22b/. (2026-12-22)
- Use the harness on real work for about a week, then cut what went unused. Not: cutting most parts now; a $100-250 comparison with stock Claude Code first. (assumed, 2026-12-20)
- `/save` lists only new spoken decisions, Draft to Agreed, clashes, `assumed` choices and recorded decisions it changes, and logs the rest in docs/work/save-log/. Specs are numbered R1..Rn, built only when Agreed. Details: specs/save-and-specs.md. (you, 2026-12-24)
- No spec-driven tool is adopted (OpenSpec, Spec Kit, BMAD, Kiro, Tessl, GSD, cc-sdd). Why: none of them seem anything worth to take from. (you, 2026-12-20)
- Notes layout: PROJECT.md, STATE.md, specs/, plans/, notes/; the old decisions/, ideas/ and HISTORY.md still work. Details: specs/save-and-specs.md. (agreed, 2026-12-20)
- Give a rough cost and get a yes before big batches of agents, evals or test runs. (you, 2026-12-20)
- Burst guard: 36 subagents and test runs at once, 90 minutes, so asked-for heavy work runs without an extra ask. (you, 2026-12-29)
- Installer sets idleCompaction to false; uninstall restores the prior value. (you, 2026-12-24)
- Speed rules for workers and orchestrators: specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Usage hold, weekly guard, `/override` and the handoff hook: [notes](notes/queue-and-limits.md)
- Cheap read-only checks that answer the user's question are commissioned without asking; edits, bigger spending and anything outward still ask. Details: specs/commission-lookups.md. (you, 2026-12-21)
- Retries: the same step may be tried 3 times without asking; ask before the 4th. Auth and missing tools still stop at once. (you, 2026-12-23)
- Save tidies up: on a yes, docs/work/removed/ entries over 30 days old are deleted and named in the save log. Details: specs/save-cleanup.md. (you, 2026-12-21)
- Not doing a separate repo copy per chat: too much data. (you, 2026-12-21)
- Not doing a README vs code drift test, spec progress lines in /agentview, phone pings as a harness feature, or spend per spec. (you, 2026-12-21)
- Harness rules for checking, workers, agent limits, skills, cleanup, README, wrap-ups, phone, approvals, /think: [notes](notes/harness-rules.md)
- AgentView, /pause and /quick: [AgentView spec](specs/agentview.md), [pause spec](specs/pause.md), [notes](notes/harness-rules.md)
- Web research, queue jobs and the 90% wake-up: [notes](notes/queue-and-limits.md)
- Live memory spec deleted; the shipped save (background record, conflict queue, /save) replaces it. Gap left: a choice made only in talk after the last record is lost when the chat closes. (you, 2026-12-28)
- Not doing a record at chat end. Why and trial: [notes](notes/holistic-build-decisions.md) (you, 2026-12-28)
- Stored notes and save lists paraphrase the user and carry no quotes. (you, 2026-12-24)
- Save reminders come at every prompt from 350,000 tokens until compaction. Was: at 350,000 and 390,000. (you, 2026-12-24)
- Not doing Rattle: Linux only, so it cannot host the hooks or speed agents up. (assumed, 2026-12-24)
- Not doing a changelog or README published from decisions: a separate feature, not memory. (2026-12-24)
- No graph memory: Graphiti, Cognee, Mem0 and an ontology skill rejected. Why: thin evidence; they would be a second source of truth. Obsidian is an optional viewer. Report: research/knowledge-graph-harness-2026-12-21/REPORT.md. (agreed, 2026-12-21)
- Save conflicts, hands off and safety hook build: [notes](notes/holistic-build-decisions.md)
- Wipe: what can be downloaded or rebuilt is wiped and what you made is kept, by the table in specs/wipe.md. Spare repo copies made by agents are saved to a small archive and wiped; was: only listed. Project build folders are shown in /wipe and go only when picked; was: wiped by themselves after 3 days. (you, 2027-01-01)

## Features
- Cross-chat edit lock: built; specs/cross-chat-lock.md. One chat edits a repo or `~/.claude` at a time; worktrees not used by default. Why: they add a merge step and the lock already prevents overwrites.

## How we work
- Maps and visuals come as private artifacts with the link. Compacting handles topic changes; no new chat per topic. (you, 2026-12-20)
- A new main chat starts at about 39.2k tokens; harness rules are about 3k. Details: specs/checking-and-cost-rules.md. (measured 2026-12-21)

## Later
Not agreed work. Do not build or design for these.
- Harness learning layer: rules learned from usage, stored locally by project kind, public once they hold across kinds. Parked 2026-12-22: Auto Dream only tidies memory. Revisit when picked up.
- /pause leftovers: zero-width space before /unpause; pipes via env, xargs or a quoted claude; pause.py --unpause in unattended runs. Parked 2026-12-22. Revisit if one bites.
- Cold-start check: a fresh agent reads only PROJECT.md and STATE.md and says where things stand. Parked 2026-12-20: try in the trial week; icm-architect not adopted. Revisit after.
- Search inside one worker (qmd), only past about 100 files. Parked 2026-12-21: not needed yet. Revisit if graph memory is wanted and this is not enough.
- Wrap-up and save edges: timer wake-ups or resumed agents may misfire wrap-ups, live Stop payload unseen; /save on an orchestrator gives no wait notice, one starting before yes forces a new list. Parked 2026-12-22. Revisit if one bites.
- Six gaps to a software factory: intake, unattended PR loop, sandboxed runs, CI with hidden tests, ship and monitor, metrics. Parked 2026-12-24. Revisit if it should run unattended.
- Ledger `topic` field. Parked 2026-12-24. Revisit if lookup gets noisy at scale.
