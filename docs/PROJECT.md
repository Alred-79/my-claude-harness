# mySkillsPublic

What is true now; anything reversed is taken out.

## Decisions
- The harness is installed in the owner's real Claude Code setup, replacing the older guard and routing rules, after a backup. Why: evidence so far comes only from small made-up projects. (agreed, 2026-12-20)
- Use the harness on real work for about a week, then cut what went unused. Not: cutting most parts now; running the $100-250 comparison with stock Claude Code first. (assumed, 2026-12-20)
- Web searches go to web-researcher (Sonnet), also from read-only queue jobs. Why: pages "fill up with bloat and only the useful stuff comes back". Not: letting Opus search directly. (you, 2026-12-20)
- A read-only queue job can pass the file content it reads to the web researcher. Accepted as not worth fixing, so queue only trusted material. Why: not worth fixing. Not: fixes that would break the feature. (assumed, 2026-12-20)
- At 90% of the 5-hour window, an open main chat with unfinished work sets its own one-shot wake-up for 3 minutes after the reset, instead of queueing that work. Why: stopped chats sat idle until the user typed. Not: queueing the same work to a job. Cost accepted: it spends usage while nobody is watching, and works only while the chat stays open. See docs/HARNESS.md, "After a limit resets". (agreed, 2026-12-20)
- Architecture map (private artifact, as installed on 2026-12-20): https://claude.ai/artifact/7LCSNNiXmtt5TEv2Rng7zX
- Every wrap-up shows usage, speed and a projection in one line under "State now". Why: the owner asked for it. Not: none recorded. (agreed, 2026-12-20)
- A command that mentions /heavy is refused unless it is a single plain grep or a git commit with quoted messages. Why: reviews kept finding ways past a shell parser, so the rule is one short pattern. Not: a shell parser that allowed more. (assumed, 2026-12-20)
- `/save` shows a numbered list first (`yes` takes the recommended options; `/compact yes` saves then compacts); if another chat saved meanwhile nothing is written and a fresh list is made; no checkpoint feature, the "Saved" line ends with the commit id. Details: specs/save-flow.md. (agreed, 2026-12-20)
- Save and spec rules (specs numbered R1..Rn, built only when Agreed; save turns end without a wrap-up): specs/save-flow.md. (agreed, 2026-12-20)
- No spec-driven tool is adopted (OpenSpec, Spec Kit, BMAD, Kiro, Tessl, GSD, cc-sdd). Why: "none of them seem anything worth to take from". Research: research/spec-driven-tools-2026-12-20/REPORT.md, kept outside the repo. (you, 2026-12-20)
- `/think` stays the single-review version. Not: a looping version, which took over 40 minutes and bloated the answer. (you, 2026-12-19)
- Decided for branch save-specs, not yet in force: the notes layout becomes PROJECT.md, STATE.md, specs/, plans/ (same name as the spec, removed when done) and notes/ (only when PROJECT.md is full), replacing decisions/ (ADRs), ideas/ and HISTORY.md. Why: fewer places to look; the user found the decisions folder confusing. Takes effect when the branch is merged; until then the current layout stays. (agreed, 2026-12-20)
- Speed rules for workers and orchestrators: while working, run only the tests that cover what changed, and the full suite once at the end; orchestrators launch independent steps together and split a large build across 2 or 3 workers that own separate files. Why: a measurement of 8 orchestrator runs (6.8 h) found 16% of the time in full test-suite runs and long serial chains of workers. Not: changing models (Opus and Sonnet speeds were similar; output volume is the cause). (agreed, 2026-12-20)
- Save workers: worker-haiku for plain saves, worker-sonnet when a save has a reversal, a spec change or a docs/work folder to sort. Why: the main chat picks and words the entries; the worker only places them, and code checks catch the dangerous mistakes. Not: a separate save worker. (you, 2026-12-20)
- Checking rounds: one full check that also runs the thing, then up to 2 changes-only rounds, stopping at the first clean one; important work (databases, money, security, deleting files, privacy, public) starts with two full checks in parallel by different methods. Why: the review-rounds study (research/review-rounds-2026-12-20/REPORT.md, outside the repo). Not: four full rounds. Replaces "repeat until 1 clean round, up to 4". Details: specs/checking-and-cost-rules.md. (you, 2026-12-20)
- Checkers run on Sonnet; Opus only for security, risky changes or public work (a private artifact is not public); they open the builder's listed sources. Why: the map run cost about twice what it should. (agreed, 2026-12-20)
- Small jobs (one build plus its checks) skip the orchestrator; the main chat runs rounds 2-3 for a single-worker job. (assumed, 2026-12-20)
- Not adopted: an 8-workers-per-orchestrator cap, and "don't start on something still being changed" (snapshots are fine). Keep cheap-agent. (you, 2026-12-20)
- Bloat cuts done (plugins off, not uninstalled; only `grilling` copied in; compaction bug fixed): specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Cleanup after a change of direction: the orchestrator lists what earlier steps created that is now unused, has a worker remove what this run created, and lists in its report anything it is unsure of or did not create. Lives in agents/orchestrator.md (Rules), not the hook text, which sits near its 10,000-character limit. (agreed, 2026-12-20)

## How we work
- Maps and visuals come as private artifacts with the link. Compacting handles topic changes; no new chat per topic. (you, 2026-12-20)

## Later
Not agreed work. Do not build or design for these.
- Cold-start check, from icm-architect: a fresh agent reads only PROJECT.md and STATE.md and says where things stand, what is next and what is open. Parked 2026-12-20: try it once during the trial week; not adopting icm-architect itself (unproven, fixed stages, approval step, a second notes layout). Revisit if the trial week is over.
- Cross-chat lock: an orchestrator claims a repo or folder through a hook so other chats' edits there are refused, code edits happen in worktrees merged at the end. Proposed 2026-12-20: awaiting the owner's yes. Revisit when the owner agrees.
