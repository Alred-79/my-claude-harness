# mySkillsPublic

What is true now; anything reversed is taken out.

## Decisions
- The harness is installed in the owner's real Claude Code setup after a backup, replacing the older guard and routing rules. Why: evidence so far is from small made-up projects. (agreed, 2026-12-20)
- Use the harness on real work for about a week, then cut what went unused. Not: cutting most parts now; a $100-250 comparison with stock Claude Code first. (assumed, 2026-12-20)
- Web searches go to web-researcher (Sonnet), also from read-only queue jobs. Why: pages "fill up with bloat and only the useful stuff comes back". Not: letting Opus search directly. (you, 2026-12-20)
- A read-only queue job can pass the file content it reads to the web researcher. Accepted, so queue only trusted material. Not: fixes that would break the feature. (assumed, 2026-12-20)
- At 90% of the 5-hour window, an open main chat with unfinished work sets its own one-shot wake-up for 3 minutes after the reset, instead of queueing that work. Why: stopped chats sat idle. Cost accepted: spends usage unwatched; works only while the chat is open. See docs/HARNESS.md, "After a limit resets". (agreed, 2026-12-20)
- Architecture map (private artifact, evening update 2026-12-20): https://claude.ai/artifact/7LCSNNiXmtt5TEv2Rng7zX
- Every wrap-up shows usage, speed and a projection in one line under "State now". Why: the owner asked for it. (agreed, 2026-12-20)
- A command that mentions /heavy is refused unless it is a single plain grep or a git commit with quoted messages. Why: reviews kept finding ways past a shell parser. (assumed, 2026-12-20)
- `/save` shows a numbered list first (`yes` takes the recommended options; `/compact yes` saves then compacts). Details: specs/save-flow.md. (agreed, 2026-12-20)
- Save and spec rules (specs numbered R1..Rn, built only when Agreed; save turns end without a wrap-up): specs/save-flow.md. (agreed, 2026-12-20)
- No spec-driven tool is adopted (OpenSpec, Spec Kit, BMAD, Kiro, Tessl, GSD, cc-sdd). Why: "none of them seem anything worth to take from" (report outside the repo). (you, 2026-12-20)
- `/think` stays the single-review version. Not: a looping version, which took over 40 minutes and bloated the answer. (you, 2026-12-19)
- Branch save-specs, not in force until merged: notes layout becomes PROJECT.md, STATE.md, specs/, plans/ and notes/, replacing decisions/, ideas/ and HISTORY.md. Details: specs/save-flow.md. (agreed, 2026-12-20)
- Speed rules for workers and orchestrators (run only covering tests, full suite once; launch independent steps together; split large builds): specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Save workers: worker-haiku for plain saves, worker-sonnet when a save has a reversal, a spec change or a docs/work folder to sort. Why: the main chat words the entries; the worker only places them. (you, 2026-12-20)
- Checking rounds: one full check that also runs the thing, then up to 2 changes-only rounds; important work (databases, money, security, deleting files, privacy, public) starts with two full checks by different methods. Not: four full rounds. Details: specs/checking-and-cost-rules.md. (you, 2026-12-20)
- Checkers run on Sonnet; Opus only for security, risky changes or public work (a private artifact is not public). Why: the map run cost about twice what it should. Details: specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Small jobs (one build plus its checks) skip the orchestrator; the main chat runs rounds 2-3 for a single-worker job. (assumed, 2026-12-20)
- Not adopted: an 8-workers-per-orchestrator cap; "don't start on something still being changed". (you, 2026-12-20)
- Start-load cuts: plugins off, not uninstalled; most skills name-only; Vercel only inside vercel-worker. Details: specs/checking-and-cost-rules.md. Not: Vercel as a user-level server; disable-model-invocation. (agreed, 2026-12-20)
- Effort per agent: Opus workers run at medium (global modelSettings); orchestrator, review-worker, security-worker and adversarial-verifier have `effort: high`; Sonnet stays high. Why: checkers and orchestrators high, workers medium. (you, 2026-12-20)
- Cleanup after a change of direction: the orchestrator lists earlier-created, now unused items; a worker removes only what its run created. Applied migrations, shared config and unsure items stay, listed for the user. Rules: agents/orchestrator.md. (agreed, 2026-12-20)
- `/agentview` is a script only, with no model call. Why: it must be instant, free, and work when all 8 slots are full, and a Haiku agent needs a slot so it would be refused exactly then. Not: script plus Haiku-written advice; Haiku reading logs directly. (agreed, 2026-12-20)

## Features
- Cross-chat edit lock: built; specs/cross-chat-lock.md. One chat edits a repo or `~/.claude` at a time; worktrees not used by default (the lock already prevents overwrites).
- AgentView: building on branch `agentview` (worktree mySkillsPublic-agentview); its spec is on that branch. Shows all running agents with finish estimates; warns only on idle, blocked, circling or no-real-work agents; suggests cuts or cheaper models. Not: stopping agents, model calls, history.

- Explainer "What this harness does" (private, two printed pages, for new developers): built; update in progress (see STATE). https://claude.ai/artifact/KDhUdJvHo1ru4ZvfkG54Nu

## How we work
- Maps and visuals come as private artifacts with the link. Compacting handles topic changes; no new chat per topic. (you, 2026-12-20)
- A new main chat starts at about 57.8k tokens (was 59.9k; plugin skills cannot be hidden); harness rules are about 3k. (measured 2026-12-20)

## Later
Not agreed work. Do not build or design for these.
- Cold-start check: a fresh agent reads only PROJECT.md and STATE.md and says where things stand, what is next and what is open. Parked 2026-12-20: try once in the trial week; icm-architect not adopted (unproven, fixed stages, second notes layout). Revisit if the trial week is over.
