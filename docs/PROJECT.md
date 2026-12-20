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
- `/save` shows a short numbered list before writing: Needs your call (each with a recommended option), Decided (with "Changed: was X, now Y"), Specs, Dropped (why), For later, Also saved. The user can approve, deny, edit or ask about each item; `yes` takes the recommended options. `/compact yes` saves, then compacts; plain `/compact` or automatic compaction keeps the list as unconfirmed and asks again afterwards. Why: "fastest case scenario they just say compact yes which takes the reccomended options". Not: saving without asking. (agreed, 2026-12-20)
- Specs start as Draft or Agreed and are built only when Agreed. Requirements are numbered R1..Rn, each a testable WHEN/THEN line. STATE has a progress line per active spec. A changed requirement reopens the finished work that cites it. Small requests, fixes and refactors skip the spec. (agreed, 2026-12-20)
- If another chat saved after a list was shown, nothing is written and a fresh list is made; notes from different chats are never merged. Not: per-entry merging (built, then removed as too much code). (agreed, 2026-12-20)
- No checkpoint feature: the "Saved" line ends with the save's commit id, and a new chat in the project folder loads the latest notes. (agreed, 2026-12-20)
- No spec-driven tool is adopted (OpenSpec, Spec Kit, BMAD, Kiro, Tessl, GSD, cc-sdd). Why: "none of them seem anything worth to take from". Research: research/spec-driven-tools-2026-12-20/REPORT.md, kept outside the repo. (you, 2026-12-20)
- `/think` stays the single-review version. Not: a looping version, which took over 40 minutes and bloated the answer. (you, 2026-12-19)
- Decided for branch save-specs, not yet in force: the notes layout becomes PROJECT.md, STATE.md, specs/, plans/ (same name as the spec, removed when done) and notes/ (only when PROJECT.md is full), replacing decisions/ (ADRs), ideas/ and HISTORY.md. Why: fewer places to look; the user found the decisions folder confusing. Takes effect when the branch is merged; until then the current layout stays. (agreed, 2026-12-20)
- A save turn ends with the save's own output only (the numbered list, or the Saved / Removed / Clash / Not saved lines with the commit id), never a `## Wrap-up`. Save turns: the user typed `/save`, answered a save list, or typed `/compact yes`, or the turn ends when a `Save:` worker returns or with a save list shown. Every other turn keeps its wrap-up. Why: "when save is hit the wrap up doesn't come, save and wrapup are different". Not: a wrap-up after a save. (you, 2026-12-20)

## Later
Not agreed work. Do not build or design for these.
- Cold-start check, from icm-architect: a fresh agent reads only PROJECT.md and STATE.md and says where things stand, what is next and what is open. Parked 2026-12-20: try it once during the trial week; not adopting icm-architect itself (unproven, fixed stages, approval step, a second notes layout). Revisit if the trial week is over.
