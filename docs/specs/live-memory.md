# Live memory

Status: Draft

Keep memory lean without routine `/save`. `save-and-specs.md` lists build changes.

## Requirements

- R1. WHEN recording, THEN code appends a JSON line to `docs/decisions.md` with `id` (date plus hash of message id and text), `kind` (choice or open), `source`, `time`, `message_id`, `text`, `replaces`, `blocks` and, if open, `question`, `options`, `recommendation` and `why`. A line from a `/save` answer carries that typed message's own `message_id`. `text` paraphrases or keeps the user's wording, unmarked, uncut. No field holds secrets or personal data. Lines never change and live until replaced. Branches union merge by id. Two live entries replacing one id open a clash.
- R2. WHEN a run starts, THEN a toolless Haiku call per recorded project reads unread user messages, answers and agent reports, oldest first across chats, up to 120,000 characters including preceding chat text kept as context, the rest later. Each entry goes to its chat folder's project, unless the choice itself is about another recorded project. The call also sees `PROJECT.md`, the 20 newest live entries and the 40 sharing most words with the unread text, waiting lines included, and returns R1 lines. Routed entries get one more call per target project, with its `PROJECT.md`, 20 newest and 40 closest live entries. It may set `replaces` or drop duplicates under R3, but never drops a `you` entry that repeats an `assumed` one. Read marks start at install, moving once entries are in guard state. Runs are one per project. Unattended chats are never read.
- R3. WHEN a run writes, THEN it appends all its lines in one write. Code marks `you` only for a cited main chat message with `origin.kind` human or AskUserQuestion answer. Else, and for open items, `assumed`. Silence, questions, topic changes, "interesting" and quoted or pasted text choose nothing. A yes covers only what it answered. The curator skips exactly the message ids code marked handled under R8 and reads every other message as usual. A run drops handled ids again at write time. A mixed or refused answer is read for whatever apply did not record. Choices stated in conversation or AskUserQuestion answers are read as usual, even ones settling an open or `assumed` item as `you`. Doubt opens an item. The model adds only what changes the live entries shown. Confirming an `assumed` entry is a change, a `you` entry replacing it. Code drops entries only for messages an earlier run recorded. Only a later `you` replaces `you`. `assumed` never wins over `you`, a note or an Agreed spec. A clash the user did not call a change opens an item recommending the `you` side, or later `you`. An entry reversing a note line names it.
- R4. WHEN something is unread 3 hours after the last run, or 10 typed messages wait, THEN `cq tick` starts a run. The main chat says new choices in a line and asks clashes at once. At about 10 choices or a reversal it sends a `worker-haiku` to run the curator.
- R5. WHEN `/save` folds live `you` entries, THEN only from the main worktree on the default branch, it takes what fits its list, following `writing.md`. The yes there appends a line naming folded ids, never loaded or folded again. Notes change only through `/save`.
- R6. WHEN a trusted project's session starts, THEN notes load as now. A separate hook output adds live entries from the default branch's log and waiting lines, 6,000 characters in all, in short form with source. Blocking items come first, newest first, up to 3,000 characters, then a count pointing to `/save`. Then replacements of note lines, newest first, up to 1,500 characters, then a count pointing to `docs/decisions.md`. Then newest choices and open items with their recommendation, then a like count of older ones. `you` entries win over older notes and specs.
- R7. WHEN a choice is unsure, THEN it is an `assumed` open item holding its recommendation. Every destructive, outward facing or hard to undo `assumed` entry blocks, open or not. Only a `you` answer to that entry replaces it.
- R8. WHEN the user types `/save`, THEN runs catch up and list open and `assumed` items, blocking first, 10 at most, the rest next time, then note changes. A worker applies the answer in that turn, by id, to exactly the shown list, through `draft`, `ready` and `apply`. Apply appends `you` entries replacing each answered item or both sides of a clash. Those lines carry the typed answer's own `message_id`, its transcript entry's uuid. Apply reads the typed message itself from the transcript of the chat the answer was typed in, the current chat's session and not the save's, never from the worker's brief. Apply's lines also replace any live line with the same `message_id`. It maps to a list only if the full list was the last thing the chat showed before it. This check runs before any reseal. Else nothing is written and the list shows again. A question about the list reshows it whole. A bare yes takes shown recommendations and `assumed` choices, but blocking items need their own number. `/compact yes` is a bare yes to the shown list, so blocking items stay open. It has no typed message to read, so its lines get a code made id and it marks no message handled. Code marks a message handled, by id, only when apply recorded it and all of it answers the list.
- R9. WHEN entries are new to a chat, THEN `autosave.py` shows up to 10 and a count at the next prompt. From 350,000 tokens every typed prompt carries the save reminder, which also asks the chat to start a run.
- R10. WHEN a run writes, THEN code uses the main worktree, one project per git identity, and writes and commits only `docs/decisions.md` and `.gitattributes`, only while that worktree is on the default branch, never pushing, retrying failures, else telling the user once. Guard state keeps lines until committed on the default branch, restoring missing ones. Without git, the folder is the default branch, uncommitted lines stay in guard state and the user is told once. Only a `/save` yes on a list showing the change sets `Agreed`. Appends during a list do not block its yes.

## Decisions

- `/save` reviews live tracking plus a curator and may run while agents run. Unanswered items hold as `assumed`, hard to undo ones block. Not tracking only or the full system (bloat). (you, 2026-12-23)
- No quotes in notes. Runs every few hours, on a pile up or from the main chat. Reminders on every prompt from 350,000 tokens. Only the user agrees a spec. (you, 2026-12-24)
- A curator opens an item instead of writing global memory. `/compact yes` stays. `docs/decisions.md` is committed, even publicly. Old `Not doing` lines may move to notes. (assumed, 2026-12-24)
- A new chat loads `PROJECT.md` plus a capped window of newest live choices, blocking first. Older ones are looked up, and runs still check new statements against related ones. The reason is about 19 new choices a day. (you, 2026-12-24)
- Today's flow applies `/save` answers that turn, never the curator. Why: every review found curator mapping wrong or dropping answers. (you; why assumed, 2026-12-24)
- All else is Claude's call. (assumed, 2026-12-24)

## Builder notes

- Build tests settle remaining branch edge cases, not more spec text. (you, 2026-12-24)
- Build test a fold from a linked feature branch worktree. It is refused and main keeps the decision loaded. (assumed, 2026-12-24)
- Also test a worktree on a branch older than a fold. (assumed, 2026-12-24)
- Test an answer typed after another message. Nothing is applied. (assumed, 2026-12-24)
- Test a list shown in two parts. Nothing is applied. (assumed, 2026-12-24)
- Test a mixed answer. The curator reads the rest without recording twice. (assumed, 2026-12-24)
- Test a refused answer. The curator reads it. (assumed, 2026-12-24)
- Test `/compact yes` with a blocking item. It stays open. (assumed, 2026-12-24)
- Test a curator run after apply handled an answer. It skips that id. (assumed, 2026-12-24)
- Test a curator run before apply finishes. Nothing is recorded twice. (assumed, 2026-12-24)
- Test list, `drop 6`, `yes` with no chat text between. It is refused. (assumed, 2026-12-24)
- Test typed words that disagree with the brief. Apply refuses. (assumed, 2026-12-24)

## Limits

- Without `/save`, under a day of new choices loads at the measured mid and high rates (about 19 and 28 choices a day).
- `STATE.md` changes only at `/save` or through orchestrators.
- A new project gets entries only after its first `/save`.
- Wrong or missed entries stay until noticed.
- Blocking is only instruction, and past 3,000 characters only a count.
- Past 1,500 characters note replacements are only a count, though old lines load.
- Runs miss specs, notes files and unshown entries that a new choice reverses.
