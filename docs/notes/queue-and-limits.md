# Web research, queue jobs and the 90% wake-up

Decision lines moved from PROJECT.md.

- Web searches go to web-researcher (Sonnet), also from read-only queue jobs. Why: pages "fill up with bloat and only the useful stuff comes back". Not: letting Opus search directly. (you, 2026-12-20)
- A read-only queue job may pass what it reads to the web researcher; queue only trusted material. Not: fixes that would break the feature. (assumed, 2026-12-20)
- At 95% of the 5 hour window, running subagents are held too and released about 3 minutes after the reset, inside the hold so no chat is needed. A user /pause is never lifted by it; the hold does not change the weekly guard. Headless runs are held, not stopped. (you, 2026-12-21)
- The weekly guard is at 97%, and 98% stops all. (you, 2026-12-29)
- `/override`, which only the user types, lifts every usage guard for all chats until the 5 hour window resets. (you, 2026-12-29)
- A hook tells a subagent once to finish its step and end with a HANDOFF block at about 85% of its real compaction point (Claude Code compacts about 33k below each agent's autoCompactWindow); queued run subagents get it, project level agents do not. (you, 2026-12-21)
- At 90% of the 5-hour window, an open main chat with unfinished work sets a one-shot wake-up 3 minutes after the reset, instead of queueing it. Why: stopped chats sat idle. Cost: spends usage unwatched; works only while the chat is open. See docs/HARNESS.md, "After a limit resets". (agreed, 2026-12-20)