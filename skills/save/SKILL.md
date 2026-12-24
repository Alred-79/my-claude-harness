---
name: save
description: Show the user what this chat settled, changed or parked, and record it in the project's docs/ on their yes.
---

# save

Nothing is settled until the user has seen it in a list and said yes. You pick the entries; a worker writes.

## 1. Pick the entries

Take only what is new since the last save; if nothing is, stop without a word. Skip what PROJECT.md or STATE.md already says.

**The test: can you quote the user choosing it?** Silence, a question, a change of subject or "interesting" accepts nothing, and a yes covers only what it answered. A save only records, so a command still to run, such as an install or a push, is no entry. If the user has not yet approved it, ask once, never in the same message as a save list.

- **Needs your call**: proposals without that quote, every choice an orchestrator made, open questions, a parked idea worth reviving; each with a recommended option.
- **Decided**: what, why, what was rejected, the quote. A recorded choice the user changed: `Changed: was X, now Y (why)`. Finished work needs no quote: `Done: <what>`.
- **Specs**: new, changed, or `Draft to Agreed` (only if the user has seen its requirements and none of its questions is open).
- **Dropped**: what and why.
- **For later**: the idea and what would bring it back.

## 2. Send one worker

Start a new `worker-haiku` for each job, or `worker-sonnet` when the save has a reversal (a changed choice), a spec change or a `docs/work/` folder to sort: in the background, described as `Save: <headline>`, one at a time. Send a prepare only after any orchestrator writing to that project has returned. Brief it with:

- the absolute path of `writing.md` in this skill's folder, and the job: prepare, revise, apply or discard
- the folder of the project discussed, or the draft folder a session start named
- the date, the headline, the entries by group with their quotes
- for finished work, the paths of its plan and `docs/work/<task>/`

## 3. Show the list

A save's turn (`/save`, an answer to its list, `/compact yes`, a save worker's return) ends on its own output, with no wrap-up. Show the returned list word for word. Then say: answer `yes`, or by number (`2 yes, drop 6, explain 1`), or type `/compact yes` to save and compact. Background work goes on meanwhile. Show it again, whole, only after answering a question about it, after a compaction, or when a session start says it is waiting.

- **yes**: apply, open calls as recommended. It moves finished plans and dropped specs to `docs/work/removed/` and empties entries there older than 30 days. It starts, sends and spends nothing.
- **Single items**: answer questions yourself. For any other answer, send a worker to revise, naming the approved, edited and denied items. With none left open it also applies; otherwise show the new list.
- **All denied**: discard.
- **The notes changed since**: nothing was written. Have a worker prepare the same items again and show that list.

## 4. Report

Pass on the `Saved: ... (<commit id>)` line; without it nothing is saved: say why. For a `foreign` file, ask whether those notes are theirs and put a yes in the next brief. To bring something back, have a worker restore it from git or `docs/work/removed/`.
