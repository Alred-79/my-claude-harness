# Holistic build decisions

Save as conflict management, hands off and the safety hook.

- Builders do not commit; a commit step makes one commit per step. (assumed, 2026-12-26)
- /adr runs only when the user types it. (assumed, 2026-12-26)
- Routing names the orchestrator beside review-worker at a 200k window on any model. (assumed, 2026-12-26)
- The orchestrator records its own decisions when it returns. (assumed, 2026-12-26)
- A shrink shows in the save list as a `Replaces:` item, so `keep <n>` works on it. (assumed, 2026-12-26)
- The safety hook asks under hands on and refuses under hands off or unattended runs. Sweeping git and secrets are refused at every level. An unreadable hands level counts as hands on. (assumed, 2026-12-26)
- Push before the live mirror. (assumed, 2026-12-26)
- The main chat starts the next orchestrator of a chain. Not: a head that starts successors and waits for their reports. (assumed, 2026-12-28)
- Every harness spawn names its model, and the third orchestrator of a chain onward runs on opus. (you, 2026-12-26)
- Under hands off nothing asks the user mid-run; always surface steps are skipped and listed as waiting. (you, 2026-12-26)
- The security-guidance plugin is removed from the user's setup; the orchestrator's own blind review covers security. (you, 2026-12-28)
- A suggestion of Claude's that the user never accepted is never recorded as the user's decision; anything unclear is queued. (you, 2026-12-28)
- Under hands off, save reminders and waiting lists are only named as waiting in the wrap-up. (you, 2026-12-28)
- Orchestrators hand off and do not report back. A full one ends on a HANDOFF, the next carries on, and only the last one reports. Not: a budget of successors under one head. (you, 2026-12-28)
- Not recording at chat end. Why: chats run long and are compacted often, so the end comes too late. In a trial it recorded 9 of 132 items at about 11,000 tokens for a long chat, and a small one call version still missed the bar. (you, 2026-12-28)
- A build runs to the end without a new yes: one yes covers the whole build. It stops when done, truly blocked, no longer improving or at the 90% usage reserve, and steps that always wait still wait. Reverses the older rule that orchestrators stop after 2 handoffs. (you, 2026-12-28)
- A spec can be Agreed with open questions; each says which requirements it blocks, how it will be investigated and what happens if no answer turns up (a recommended default marked assumed). Reverses the older rule that an open question keeps a spec a Draft. (you, 2026-12-28)
- Done names a test for each requirement, one seen failing first. With no definition of done, infer one, mark it assumed and work to it; ask only when different readings would build different things. (you, 2026-12-28)
