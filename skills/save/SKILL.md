---
name: save
description: Record in the project's docs/ what was settled, reversed, parked or ruled out, and what work started or finished.
---

# save

The project's `docs/` says what is true now, so a new or compacted session plans from it and not from the chat. You pick the entries; one worker writes them.

## 1. Pick the entries

Take what changed since the last save. If none of these happened, there is nothing to save.

| What happened | Entry |
|---|---|
| A choice was settled | **Decision**: what, why, what was rejected, the source and the date. The source is `you` (the user said it), `agreed` (proposed, and the user accepted) or `assumed` (work went ahead on it unconfirmed, such as an orchestrator's choice). Quote the user briefly as the why when their wording carries the intent |
| A settled choice is hard to undo | Also an **ADR**: context, options, decision, consequences |
| A choice was reversed | **Reversal**: the old line, the new decision, why it changed. The old line moves to `docs/HISTORY.md`, which you never name in a brief |
| A feature was agreed, changed or dropped | **Feature**: its status (next, building, built) and what its spec must say |
| An idea was put off, or explored and went nowhere | **Later**: the idea, why it is parked or what was tried and stopped it, what would bring it back; detail beyond a line goes in its own file. A dead end only if it could well come up again and would take real work to relearn |
| Work started, moved or finished | **State**: now, next, and open questions with the leaning. Finished work comes out, its plan is removed and its working files are sorted: give the paths of the plan and of `docs/work/<task>/`. Unfinished work, after a HANDOFF too, keeps its plan and the path stays in Now |
| The user said how they want to work on this project | One line, only if it changes how work is done here |

The user thinking aloud is an open question, not a decision. Nor is a proposal the user did not accept: make it an open question, or `assumed` if work went ahead on it.

## 2. Ask first, only when

- what was agreed no longer fits the Vision. Ask one question: has the vision changed, or is this a side step? Change the Vision only on their yes.
- you cannot tell whether the user agreed.
- Later already has 7 ideas: ask which one to drop.
- the worker returns a file as `over`: ask what to drop or merge, and put the answer in the next brief.
- the worker returns a file as `foreign`: someone else wrote it, or it came with a clone. Ask whether the notes are theirs, and put a yes in the next brief.
- the worker returns an entry as `clash`: the notes changed, perhaps from another chat. Ask which one holds, and send the answer in the next save, as a reversal if the new one wins.

Save everything else without asking.

## 3. Send one worker

Use `worker-haiku`, or `worker-sonnet` when there is a reversal, a spec, an ADR or a `docs/work/` folder to sort. Run it in the background with the description `Save: <headline>`. One save runs at a time: hold new entries until it returns. Its brief:

- read `writing.md` in this skill's folder (give the absolute path) and follow it, including its commit step
- your working folder (the script finds the project's root and `docs/` from any folder in it), today's date and a one-line headline
- the entries, in the words to be written

## 4. Report

When the worker returns, tell the user how it went, one line for each that applies. Entries and files share the first two lines, with the reason in parentheses:

- `Saved: use SQLite, not JSON; command-line only (assumed); sqlite-comparison.md.` Add `Not committed: <why>.` if it was not.
- `Removed: "store books in JSON" (reversed); draft.md (no longer needed); notes.md (merged into the spec).`
- `Clash, not saved: <the new entry>. The notes say: <the line>. Which one holds?`
- `Not saved: <what>, <why>.`

If the user wants something back, have a worker restore it from `docs/work/removed/`, `docs/HISTORY.md` or git.

If a plan comes back still holding a reversed choice, SendMessage the correction to its orchestrator, or stop it. After a big save (a feature, a reversal, a new vision), add a line to paste, since only the user can compact:

`/compact Keep only: <the task in progress and its next step>, <what is still open>. What was agreed is in docs/PROJECT.md and docs/STATE.md.`
