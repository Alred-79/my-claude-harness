# State, 2026-12-20

Where the work stands; finished work is taken out.

## Now
- The save/specs rework, no wrap-up on save turns, a safe temp-file write in the notes writer, and the speed rules are all committed on `save-specs` (latest 94e5c63, 272 tests pass). Not merged or installed.
- Trial week: the harness on real work from 2026-12-20, then cut what went unused. The cross-chat lock, the orchestrator cleanup step and the map update are done.
- See a chat wake itself after a 5-hour reset: the note at 90% now tells it to, but this has not been seen live.

## Next
1. Merge save-specs (needs the user's yes; conflicts in docs/ACCURACY.md, docs/HARNESS.md, docs/PROJECT.md and harness/rules/main.md), then install (needs the user's yes). Superpowers is already turned off (2026-12-20 cuts).
2. Restart open chats so they load the lock. During the trial see one real lock refusal and a SessionEnd release.

## Open
- Merging engineering-worker into worker-sonnet waits until after the trial week.
- Connectors are the biggest remaining start-load cut (Vercel about 8.4k tokens; Gamma, Docs, Calendar, Canva about 3.7k); the owner's call; leaning keep Vercel.
- Lock minors: leaning fix the heredoc one later, accept the rest; list in specs/cross-chat-lock.md.
- Opus effortLevel in settings.json changed to medium, not by our workers; asked the owner.
- Stale round wording to fix: docs/HARNESS.md:49, docs/ACCURACY.md:120-121, docs/assets/flow-*.svg; routing.md dropped "well trodden"; orchestrator hook text at 9,989/10,000 characters. See specs/checking-and-cost-rules.md.
- Whether follow-up checking rounds for small jobs run in the main chat or an orchestrator; leaning main chat.
- Does the orchestrator beat plain Claude Code? Unmeasured; leaning towards a smaller version of the 54-run test after the trial week.
- An app worker ("Apps:") starting in a real auto-mode chat has not been seen since the fix; leaning: check during the trial week.
- When to push the local commits to GitHub; leaning only on the owner's word.
- The guard's own state files (project.py, route.py, install.py) still use fixed `.tmp` names, the pattern just fixed in the notes writer; leaning fix in a separate small change.
