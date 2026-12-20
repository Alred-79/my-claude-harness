# mySkillsPublic

What is true now; anything reversed is taken out.

## Decisions
- The harness is installed in the owner's real Claude Code setup, replacing the older guard and routing rules, after a backup. Why: evidence so far is from small made-up projects. (agreed, 2026-12-20)
- Use the harness on real work for about a week, then cut what went unused. Not: cutting most parts now; running the $100-250 comparison with stock Claude Code first. (assumed, 2026-12-20)
- Web searches go to web-researcher (Sonnet), also from read-only queue jobs. Why: pages "fill up with bloat and only the useful stuff comes back". Not: letting Opus search directly. (you, 2026-12-20)
- A read-only queue job can pass the file content it reads to the web researcher. Accepted as not worth fixing, so queue only trusted material. Why: not worth fixing. Not: fixes that would break the feature. (assumed, 2026-12-20)
- At 90% of the 5-hour window, an open main chat with unfinished work sets its own one-shot wake-up for 3 minutes after the reset, instead of queueing that work. Why: stopped chats sat idle. Not: queueing the work. Cost accepted: spends usage unwatched; works only while the chat is open. See docs/HARNESS.md, "After a limit resets". (agreed, 2026-12-20)
- Architecture map (private artifact, evening update 2026-12-20): https://claude.ai/artifact/7LCSNNiXmtt5TEv2Rng7zX
- Every wrap-up shows usage, speed and a projection in one line under "State now". Why: the owner asked for it. Not: none recorded. (agreed, 2026-12-20)
- A command that mentions /heavy is refused unless it is a single plain grep or a git commit with quoted messages. Why: reviews kept finding ways past a shell parser. (assumed, 2026-12-20)
- `/save` shows a numbered list first (`yes` takes the recommended options; `/compact yes` saves then compacts); if another chat saved meanwhile nothing is written and a fresh list is made; no checkpoint feature, the "Saved" line ends with the commit id. Details: specs/save-flow.md. (agreed, 2026-12-20)
- Save and spec rules (specs numbered R1..Rn, built only when Agreed; save turns end without a wrap-up): specs/save-flow.md. (agreed, 2026-12-20)
- No spec-driven tool is adopted (OpenSpec, Spec Kit, BMAD, Kiro, Tessl, GSD, cc-sdd). Why: "none of them seem anything worth to take from" (report outside the repo: research/spec-driven-tools-2026-12-20/REPORT.md). (you, 2026-12-20)
- `/think` stays the single-review version. Not: a looping version, which took over 40 minutes and bloated the answer. (you, 2026-12-19)
- Decided for branch save-specs, not yet in force: the notes layout becomes PROJECT.md, STATE.md, specs/, plans/ (same name as the spec, removed when done) and notes/ (only when PROJECT.md is full), replacing decisions/ (ADRs), ideas/ and HISTORY.md. Why: fewer places to look. Takes effect when the branch is merged; until then the current layout stays. (agreed, 2026-12-20)
- Speed rules for workers and orchestrators: while working, run only the tests that cover what changed, and the full suite once at the end; orchestrators launch independent steps together and split a large build across 2 or 3 workers that own separate files. Why: 8 orchestrator runs (6.8 h) spent 16% of the time in full test-suite runs and long serial chains. Not: changing models (speeds were similar). (agreed, 2026-12-20)
- Save workers: worker-haiku for plain saves, worker-sonnet when a save has a reversal, a spec change or a docs/work folder to sort. Why: the main chat words the entries; the worker only places them. Not: a separate save worker. (you, 2026-12-20)
- Checking rounds: one full check that also runs the thing, then up to 2 changes-only rounds, stopping at the first clean one; important work (databases, money, security, deleting files, privacy, public) starts with two full checks in parallel by different methods. Why: review-rounds study (research/review-rounds-2026-12-20/REPORT.md, outside the repo). Not: four full rounds. Details: specs/checking-and-cost-rules.md. (you, 2026-12-20)
- Checkers run on Sonnet; Opus only for security, risky changes or public work (a private artifact is not public); they open the builder's listed sources. Why: the map run cost about twice what it should. (agreed, 2026-12-20)
- Small jobs (one build plus its checks) skip the orchestrator; the main chat runs rounds 2-3 for a single-worker job. (assumed, 2026-12-20)
- Not adopted: an 8-workers-per-orchestrator cap; "don't start on something still being changed". Keep cheap-agent. (you, 2026-12-20)
- Bloat cuts done (plugins off, not uninstalled; only `grilling` copied in; compaction bug fixed): specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Cleanup after a change of direction: the orchestrator lists what earlier steps created that is now unused; a worker confirms each item is unused and removes what this run created. Applied migrations, config or flags others use, unsure items and things it did not create stay, listed for the user. Lives in agents/orchestrator.md (Rules); the confirm-unused and migration wording is pending commit (earlier wording: ac23d70). (agreed, 2026-12-20)

## Features
- Cross-chat edit lock: built; specs/cross-chat-lock.md. One chat edits a repo or `~/.claude` at a time; worktrees not used by default (the lock already prevents overwrites).

## How we work
- Maps and visuals come as private artifacts with the link. Compacting handles topic changes; no new chat per topic. (you, 2026-12-20)
- A new main chat starts at about 60k tokens (measured 2026-12-20); harness rules are about 3k of that.

## Later
Not agreed work. Do not build or design for these.
- Cold-start check, from icm-architect: a fresh agent reads only PROJECT.md and STATE.md and says where things stand, what is next and what is open. Parked 2026-12-20: try it once during the trial week; not adopting icm-architect itself (unproven, fixed stages, approval step, a second notes layout). Revisit if the trial week is over.
