# mySkillsPublic

What is true now; anything reversed is taken out.

## Decisions
- The harness is installed in the owner's real Claude Code setup after a backup, replacing the older guard and routing rules. Why: evidence so far is from small made-up projects. (agreed, 2026-12-20)
- Use the harness on real work for about a week, then cut what went unused. Not: cutting most parts now; a $100-250 comparison with stock Claude Code first. (assumed, 2026-12-20)
- Web searches go to web-researcher (Sonnet), also from read-only queue jobs. Why: pages "fill up with bloat and only the useful stuff comes back". Not: letting Opus search directly. (you, 2026-12-20)
- A read-only queue job may pass what it reads to the web researcher; queue only trusted material. Not: fixes that would break the feature. (assumed, 2026-12-20)
- At 90% of the 5-hour window, an open main chat with unfinished work sets a one-shot wake-up 3 minutes after the reset, instead of queueing it. Why: stopped chats sat idle. Cost: spends usage unwatched; works only while the chat is open. See docs/HARNESS.md, "After a limit resets". (agreed, 2026-12-20)
- Architecture map (private artifact, evening update 2026-12-20): https://claude.ai/artifact/7LCSNNiXmtt5TEv2Rng7zX
- Every wrap-up shows usage, speed and a projection in one line under "State now". Why: the owner asked for it. (agreed, 2026-12-20)
- A command that mentions /heavy is refused unless it is a single plain grep or a git commit with quoted messages. Why: reviews kept finding ways past a shell parser. (assumed, 2026-12-20)
- `/save` shows a numbered list first (`yes` takes the recommended options; `/compact yes` saves then compacts). Specs are numbered R1..Rn and built only when Agreed; save turns end without a wrap-up. Details: specs/save-and-specs.md. (agreed, 2026-12-20)
- No spec-driven tool is adopted (OpenSpec, Spec Kit, BMAD, Kiro, Tessl, GSD, cc-sdd). Why: "none of them seem anything worth to take from". (you, 2026-12-20)
- `/think` stays the single-review version. Not: a looping version, which took over 40 minutes and bloated the answer. (you, 2026-12-19)
- Notes layout: PROJECT.md, STATE.md, specs/, plans/, notes/; the old decisions/, ideas/ and HISTORY.md still load. Details: specs/save-and-specs.md. (agreed, 2026-12-20)
- Give a rough cost and get a yes before big batches of agents, evals or test runs. (you, 2026-12-20)
- Speed rules for workers and orchestrators: specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Save workers: worker-haiku for plain saves, worker-sonnet when a save has a reversal, a spec change or a docs/work folder to sort. Why: the main chat words the entries; the worker only places them. (you, 2026-12-20)
- Checking rounds: one full check, then up to 2 changes-only rounds; important work starts with two full checks by different methods. Not: four full rounds. Details: specs/checking-and-cost-rules.md. (you, 2026-12-20)
- Checkers run on Sonnet; Opus only for security, risky changes or public work (a private artifact is not public). Details: specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Small jobs (one build plus its checks) skip the orchestrator; the main chat runs rounds 2-3 for a single-worker job. (assumed, 2026-12-20)
- Not adopted: an 8-workers-per-orchestrator cap; "don't start on something still being changed". (you, 2026-12-20)
- Start-load cuts: plugins off, not uninstalled; most skills name-only; Vercel only inside vercel-worker. Details: specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Plugin skills are out of the main chat and kept for workers, read by path from `~/.claude/harness/skill-library/`. Why: only workers use them. Not: skillOverrides (it does not reach marketplace plugin skills). Details: specs/checking-and-cost-rules.md. (you, 2026-12-21)
- Figma is out of the harness entirely: plugin off, claude.ai Figma denied, no harness mention left. Why: the owner does not want it in the harness. Details: specs/checking-and-cost-rules.md. (you, 2026-12-21)
- Effort per agent: Opus workers medium; orchestrator, review-worker, security-worker and adversarial-verifier high; Sonnet high. Details: specs/checking-and-cost-rules.md. (you, 2026-12-20)
- Cleanup after a change of direction: the orchestrator lists earlier-created, now unused items; a worker removes only what its run created. Applied migrations, shared config and unsure items stay, listed for the user. Rules: agents/orchestrator.md. (agreed, 2026-12-20)
- `/agentview` is a script only, with no model call. Why: it must be instant, free, and work when all 8 slots are full, and a Haiku agent needs a slot so it would be refused exactly then. Not: script plus Haiku-written advice; Haiku reading logs directly. (agreed, 2026-12-20)

## Features
- Cross-chat edit lock: built; specs/cross-chat-lock.md. One chat edits a repo or `~/.claude` at a time; worktrees not used by default.
- AgentView: building on branch `agentview` (worktree mySkillsPublic-agentview); its spec is on that branch. Shows all running agents with finish estimates; warns only on idle, blocked, circling or no-real-work agents; suggests cuts or cheaper models. Not: stopping agents, model calls, history.

- Explainer "What this harness does" (private, two pages, for new developers): built; update running (see STATE). https://claude.ai/artifact/KDhUdJvHo1ru4ZvfkG54Nu

## How we work
- Maps and visuals come as private artifacts with the link. Compacting handles topic changes; no new chat per topic. (you, 2026-12-20)
- A new main chat starts at about 48.1k tokens (was 57.9k); harness rules are about 3k. Details: specs/checking-and-cost-rules.md. (measured 2026-12-21)

## Later
Not agreed work. Do not build or design for these.
- Cold-start check: a fresh agent reads only PROJECT.md and STATE.md and says where things stand, what is next and what is open. Parked 2026-12-20: try once in the trial week; icm-architect not adopted (unproven, second notes layout). Revisit after the trial week.
