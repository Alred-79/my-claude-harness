# Holistic build decisions

Save as conflict management, hands off and the safety hook.

- Builders do not commit; a commit step makes one commit per step. (assumed, 2026-12-26)
- /adr runs only when the user types it. (assumed, 2026-12-26)
- Routing names the orchestrator beside review-worker at a 200k window on any model. (assumed, 2026-12-26)
- The orchestrator records its own decisions when it returns. (assumed, 2026-12-26)
- A shrink shows in the save list as a `Replaces:` item, so `keep <n>` works on it. (assumed, 2026-12-26)
- The safety hook asks under hands on and refuses under hands off or unattended runs. Sweeping git and secrets are refused at every level. An unreadable hands level counts as hands on. (assumed, 2026-12-26)
- Push before the live mirror. (assumed, 2026-12-26)
- A successor orchestrator starts without run_in_background and the head waits for its report. (assumed, 2026-12-26)
- Every harness spawn names its model, and the third orchestrator of a chain onward runs on opus. (you, 2026-12-26)
- Under hands off nothing asks the user mid-run; always surface steps are skipped and listed as waiting. (you, 2026-12-26)
- The security-guidance plugin is removed from the user's setup; the orchestrator's own blind review covers security. (you, 2026-12-28)
