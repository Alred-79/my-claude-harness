# Web research, queue jobs and the 90% wake-up

Decision lines moved from PROJECT.md.

- Web searches go to web-researcher (Sonnet), also from read-only queue jobs. Why: pages "fill up with bloat and only the useful stuff comes back". Not: letting Opus search directly. (you, 2026-12-20)
- A read-only queue job may pass what it reads to the web researcher; queue only trusted material. Not: fixes that would break the feature. (assumed, 2026-12-20)
- At 90% of the 5-hour window, an open main chat with unfinished work sets a one-shot wake-up 3 minutes after the reset, instead of queueing it. Why: stopped chats sat idle. Cost: spends usage unwatched; works only while the chat is open. See docs/HARNESS.md, "After a limit resets". (agreed, 2026-12-20)
