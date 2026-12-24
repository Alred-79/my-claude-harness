# Spec: /save flow

Status: Agreed 2026-12-20

In force since save-specs was merged on 2026-12-21. Full spec: specs/save-and-specs.md. Moved here from PROJECT.md to keep it under its limit.

- `/save` shows a short numbered list before writing: Needs your call (each with a recommended option), Decided (with "Changed: was X, now Y"), Specs, Dropped (why), For later, Also saved. The user can approve, deny, edit or ask about each item; `yes` takes the recommended options. `/compact yes` saves, then compacts; plain `/compact` or automatic compaction keeps the list as unconfirmed and asks again afterwards. Why: fastest case scenario they just say compact yes which takes the reccomended options. Not: saving without asking. (agreed, 2026-12-20)
- If another chat saved after a list was shown, nothing is written and a fresh list is made; notes from different chats are never merged. Not: per-entry merging (built, then removed as too much code). (agreed, 2026-12-20)
- No checkpoint feature: the "Saved" line ends with the save's commit id, and a new chat in the project folder loads the latest notes. (agreed, 2026-12-20)
- A save turn ends with the save's own output only (the numbered list, or the Saved / Removed / Clash / Not saved lines with the commit id), never a `## Wrap-up`. Save turns: the user typed `/save`, answered a save list, or typed `/compact yes`, or the turn ends when a `Save:` worker returns or with a save list shown. Every other turn gets a wrap-up only while work runs or just finished (changed 2026-12-22). Why: when save is hit the wrap up doesn't come, save and wrapup are different. Not: a wrap-up after a save. (you, 2026-12-20)
- Specs start as Draft or Agreed and are built only when Agreed. Requirements are numbered R1..Rn, each a testable WHEN/THEN line. STATE has a progress line per active spec. A changed requirement reopens the finished work that cites it. Small requests, fixes and refactors skip the spec. (agreed, 2026-12-20)
- Changing once specs/live-memory.md is built, saving without asking is no longer rejected for decisions the user clearly made, and notes from different chats merge by decision id. Until then this spec holds. (you, 2026-12-24)

## Notes layout (agreed 2026-12-20, in force since the 2026-12-21 merge)
The notes layout becomes PROJECT.md, STATE.md, specs/, plans/ (same name as the spec, removed when done) and notes/ (only when PROJECT.md is full), replacing decisions/ (ADRs), ideas/ and HISTORY.md. Why: fewer places to look. A project still on the old layout loads and saves without losing anything.
