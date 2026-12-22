# mySkillsPublic

What is true now; anything reversed is taken out.

## Decisions
- The harness is installed in the owner's real Claude Code setup after a backup, replacing the older guard and routing rules. Why: evidence so far is from small made-up projects. (agreed, 2026-12-20)
- Use the harness on real work for about a week, then cut what went unused. Not: cutting most parts now; a $100-250 comparison with stock Claude Code first. (assumed, 2026-12-20)
- Every wrap-up shows usage, speed and a projection in one line under "State now". Why: the owner asked for it. (agreed, 2026-12-20)
- A command that mentions /heavy is refused unless it is a single plain grep or a git commit with quoted messages. Why: reviews kept finding ways past a shell parser. (assumed, 2026-12-20)
- `/save` shows a numbered list first (`yes` takes the recommended options; `/compact yes` saves then compacts). Specs are numbered R1..Rn and built only when Agreed; save turns end without a wrap-up. Details: specs/save-and-specs.md. (agreed, 2026-12-20)
- No spec-driven tool is adopted (OpenSpec, Spec Kit, BMAD, Kiro, Tessl, GSD, cc-sdd). Why: "none of them seem anything worth to take from". (you, 2026-12-20)
- `/think` stays the single-review version. Not: a looping version, which took over 40 minutes and bloated the answer. (you, 2026-12-19)
- Notes layout: PROJECT.md, STATE.md, specs/, plans/, notes/; the old decisions/, ideas/ and HISTORY.md still work. Details: specs/save-and-specs.md. (agreed, 2026-12-20)
- Give a rough cost and get a yes before big batches of agents, evals or test runs. (you, 2026-12-20)
- Speed rules for workers and orchestrators: specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Save workers: worker-haiku for plain saves, worker-sonnet when a save has a reversal, a spec change or a docs/work folder to sort. Why: the main chat words the entries; the worker only places them. (you, 2026-12-20)
- Checking rounds: one full check, then up to 2 changes-only rounds; important work starts with two full checks by different methods. Not: four full rounds. Details: specs/checking-and-cost-rules.md. (you, 2026-12-20)
- Checkers run on Sonnet; Opus only for security, risky changes or public work. A private artifact gets one full check, not two parallel ones, unless public. Details: specs/checking-and-cost-rules.md. (agreed, 2026-12-20; artifact rule 2026-12-21)
- Small jobs (one build plus its checks) skip the orchestrator; the main chat runs rounds 2-3 for a single-worker job. (assumed, 2026-12-20)
- Not adopted: an 8-workers-per-orchestrator cap; "don't start on something still being changed". (you, 2026-12-20)
- /pause has a known gap. The guard refuses the known ways for an agent to set the pause, but an agent with a shell can still find another. At worst it pauses work the user clears with /unpause. Parked: accept /pause only from a session the user started. (assumed, 2026-12-21)
- Start-load cuts: plugins off, not uninstalled; most skills name-only; Vercel only inside vercel-worker. Details: specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Plugin skills are out of the main chat and kept for workers, read by path from `~/.claude/harness/skill-library/`. Why: only workers use them. Not: skillOverrides (it does not reach marketplace plugin skills). Details: specs/checking-and-cost-rules.md. (you, 2026-12-21)
- Figma is out of the harness entirely: plugin off, claude.ai Figma denied, no harness mention left. Why: the owner does not want it in the harness. Details: specs/checking-and-cost-rules.md. (you, 2026-12-21)
- Figma example lines removed from three of the owner's personal skills (outside this repo) stay removed. (assumed, 2026-12-21)
- Every worker runs at effort medium, set in its agent file; orchestrator, review-worker, security-worker, adversarial-verifier stay high. Why: speed; workers had inherited high. Not: Sonnet and Haiku workers at high. On main, not pushed or installed. (you, 2026-12-21)
- AgentView and /pause: [AgentView spec](specs/agentview.md), [pause spec](specs/pause.md)
- Web research, queue jobs and the 90% wake-up: [notes](notes/queue-and-limits.md)
- No graph memory for now: Graphiti, Cognee, Mem0 and an ontology skill rejected. Why: thin evidence; they would add a second source of truth. Use Obsidian as an optional viewer of docs/ and the memory folders, plus the save's note checks. Report kept outside the repo (research/knowledge-graph-harness-2026-12-21/REPORT.md). (agreed, 2026-12-21)
- Cleanup after a change of direction: the orchestrator lists earlier-created, now unused items; a worker removes only what its run created. Applied migrations, shared config and unsure items stay, listed for the user. Rules: agents/orchestrator.md. (agreed, 2026-12-20)

## Features
- Cross-chat edit lock: built; specs/cross-chat-lock.md. One chat edits a repo or `~/.claude` at a time; worktrees not used by default.

## How we work
- Maps and visuals come as private artifacts with the link. Compacting handles topic changes; no new chat per topic. (you, 2026-12-20)
- A new main chat starts at about 39.2k tokens (was 59.9k before any cuts, 57.9k after the first cuts); harness rules are about 3k. Details: specs/checking-and-cost-rules.md. (measured 2026-12-21)

## Later
Not agreed work. Do not build or design for these.
- Cold-start check: a fresh agent reads only PROJECT.md and STATE.md and says where things stand, what is next and what is open. Parked 2026-12-20: try once in the trial week; icm-architect not adopted (unproven, second notes layout). Revisit after the trial week.
- Search inside one worker (qmd), only after a folder passes about 100 files. Parked 2026-12-21: not needed yet. Revisit if graph memory is wanted and this is not enough, or stronger evidence appears.
- Rattle (github.com/anthropics/rattle): skipped 2026-12-21. Linux-only proof-carrying code language; can't host the hooks or speed agents up. Revisit if it gains macOS support and a scripting use.
