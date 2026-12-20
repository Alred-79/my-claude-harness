# mySkillsPublic

What is true now; anything reversed is taken out.

## Decisions
- The harness is installed in the owner's real Claude Code setup, replacing the older guard and routing rules, after a backup. Why: evidence so far comes only from small made-up projects. (agreed, 2026-12-20)
- Use the harness on real work for about a week, then cut what went unused. Not: cutting most parts now; running the $100-250 comparison with stock Claude Code first. (assumed, 2026-12-20)
- Web searches go to web-researcher (Sonnet), also from read-only queue jobs. Why: pages "fill up with bloat and only the useful stuff comes back". Not: letting Opus search directly. (you, 2026-12-20)
- A read-only queue job can pass the file content it reads to the web researcher. Accepted as not worth fixing, so queue only trusted material. Why: not worth fixing. Not: fixes that would break the feature. (assumed, 2026-12-20)
- At 90% of the 5-hour window, an open main chat with unfinished work sets its own one-shot wake-up for 3 minutes after the reset, instead of queueing that work. Why: stopped chats sat idle until the user typed. Not: queueing the same work to a job. Cost accepted: it spends usage while nobody is watching, and works only while the chat stays open. See docs/HARNESS.md, "After a limit resets". (agreed, 2026-12-20)
- Architecture map (private artifact, as installed on 2026-12-20): https://claude.ai/artifact/7LCSNNiXmtt5TEv2Rng7zX
