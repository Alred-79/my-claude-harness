# Live memory

Status: Draft

Note (2026-12-26). The save queue and `project.py --record` now cover parts of this spec with no curator. R1 and R3 are covered where a chat's own worker records clear choices and queues open or `assumed` ones. R2 and R4 are covered only by records at job end, on a save reminder and after compaction. R5 is covered since clear choices go straight into the notes. R8 is covered by `/save` listing the queue. Not covered are the curator reading chats, the `docs/decisions.md` log, merging by id and blocking. Whether to park this spec waits for the user.

Keep memory lean without routine `/save`. `save-and-specs.md` lists build changes.

## Requirements

- R1. WHEN recording, THEN code appends a JSON line to `docs/decisions.md` with `id` (date plus hash of message id and text), `kind` (choice or open), `source`, `time`, `message_id`, `text`, `replaces`, `blocks` and, if open, `question`, `options`, `recommendation`, `why`. `text` paraphrases or quotes the user, unmarked and uncut. No secrets or personal data. Lines never change and live until replaced. Branches union merge by id. Two live entries replacing one id open a clash.
- R2. WHEN a run starts, THEN a toolless Haiku call per recorded project reads unread user messages, answers and agent reports, oldest first across chats, up to 120,000 characters with preceding context, the rest later. An entry goes to its chat folder's project, unless the choice is about another recorded project. It also sees every live entry in short form (id, source, blocks, text), waiting lines included, `PROJECT.md` and the spec or notes files the new text touches (picked by code from names, assumed). It returns R1 lines. Routed entries get one more such call per target project. It may set `replaces` or drop duplicates under R3, never a `you` entry repeating an `assumed` one. Input over 1,000,000 characters, about 400,000 tokens (limit assumed), gets only the closest entries by words that fit, and one open item says so. Read marks start at install and move once entries are in guard state. Runs are one per project. Unattended chats are never read.
- R3. WHEN a run writes, THEN it appends all lines in one write. `you` needs a cited main chat message with `origin.kind` human or an AskUserQuestion answer. All else, open items included, is `assumed`. Silence, questions, topic changes, "interesting" and quoted or pasted text choose nothing, and a yes covers only what it answered. A later choice may settle an open or `assumed` item as `you`. The curator skips exactly the ids R8 marked handled, dropped again at write time, and reads the rest of a mixed or refused answer. Doubt opens an item. The model adds only changes, confirming an `assumed` entry included. Code drops entries only for messages an earlier run recorded. Only a later `you` replaces `you`. `assumed` never wins over `you`, a note or an Agreed spec. A clash not called a change opens an item recommending the `you` side, or later `you`. An entry reversing a note line names it.
- R4. WHEN something is unread 3 hours after the last run, or 10 typed messages wait, THEN `cq tick` starts a run. The main chat says new choices in a line and asks clashes at once. At about 10 choices or a reversal it sends a `worker-haiku` to run the curator.
- R5. WHEN `/save` folds live `you` entries, THEN only from the default branch's main worktree, it lists them as Decided items, as many as fit, following `writing.md`, and its other pruning is silent, logged in `docs/work/save-log/`. The yes appends a line naming folded ids, never loaded or folded again. Notes change only through `/save`.
- R6. WHEN a trusted project's session starts, THEN notes load as now and a separate hook adds live entries from the default branch's log and waiting lines, 6,000 characters in short form with source. First blocking items, newest first, up to 3,000, then a count pointing to `/save`. Then note line replacements, newest first, up to 1,500, then a count pointing to `docs/decisions.md`. Then newest choices and open items with recommendation, and a count of older ones. `you` entries win over older notes and specs.
- R7. WHEN a choice is unsure, THEN it is an `assumed` open item with its recommendation. Every destructive, outward facing or hard to undo `assumed` entry blocks, open or not. Only a `you` answer to it replaces it.
- R8. WHEN the user types `/save`, THEN runs catch up and list open and `assumed` items, blocking first, 10 at most, the rest next time, then the recorded decisions a yes takes out or rewords; other note changes are silent and logged. In that turn a worker applies the answer by id to exactly the shown list, through `draft`, `ready` and `apply`. Apply appends `you` entries replacing each answered item or both sides of a clash, with the typed answer's `message_id` (its transcript uuid), replacing any live line with that id. It reads the typed message from the current chat's transcript, never from the worker's brief. The answer maps only if the full list was the last thing shown before it, checked before any reseal. Else nothing is written and the list shows again. A question about the list reshows it whole. A bare yes takes shown recommendations and `assumed` choices, but blocking items need their number. `/compact yes` is a bare yes with no typed message, so its lines get a code made id and mark nothing handled. Code marks a message handled only when apply recorded it and all of it answers the list.
- R9. WHEN entries are new to a chat, THEN `autosave.py` shows up to 10 and a count at the next prompt. From 350,000 tokens every typed prompt carries the save reminder, which also asks the chat to start a run.
- R10. WHEN a run writes, THEN code uses the main worktree, one project per git identity, and commits only `docs/decisions.md` and `.gitattributes`, only while it is on the default branch, never pushing, retrying failures, else telling the user once. Guard state keeps lines until committed there and restores missing ones. Without git, the folder is the default branch, lines stay uncommitted in guard state and the user is told once. Only a `/save` yes on a list showing the change sets `Agreed`. Appends during a list do not block its yes.
- R11. WHEN `cq tick` runs, at most daily and only after entries or notes changed (assumed), THEN a toolless Haiku call checks live entries against each other, `PROJECT.md` and Agreed specs. Each new contradiction becomes an open item with no `replaces`. It never resolves one.

## Decisions

- `/save` reviews live tracking plus a curator and may run while agents run. Unanswered items hold as `assumed`, hard to undo ones block. Not tracking only or the full system (bloat). (you, 2026-12-23)
- No quotes in notes. Runs every few hours, on a pile up or from the main chat. Reminders on every prompt from 350,000 tokens. Only the user agrees a spec. (you, 2026-12-24)
- A curator opens an item instead of writing global memory. `/compact yes` stays. `docs/decisions.md` is committed, even publicly. Old `Not doing` lines may move to notes. (assumed, 2026-12-24)
- A new chat loads `PROJECT.md` plus capped newest live choices, blocking first, older ones looked up. Why: about 19 new choices a day. (you, 2026-12-24)
- The curator sees all live decisions, `PROJECT.md` and the relevant spec, plus a periodic contradiction sweep. Why: closest words can miss a reworded reversal, stores pile up [duplicates, contradictions and stale entries](https://platform.claude.com/docs/en/managed-agents/dreams), and Haiku 5.5 has a [1M token window](https://platform.claude.com/docs/en/models/haiku-5-5/overview). Not a required `topic` field. (you, 2026-12-24)
- `/save` answers apply that turn, never through the curator, which reviews found dropping answers. (you; why assumed, 2026-12-24)
- Changing once live memory is built: a curator writes clear decisions without a yes, and chats' notes merge by decision id. Until then /save is the review list. (you, 2026-12-24)
- All else is Claude's call. (assumed, 2026-12-24)

## Builder notes

- Build tests, not more spec text, settle branch edge cases. (you, 2026-12-24)
- Build tests are in `docs/notes/live-memory-tests.md`. (assumed, 2026-12-24)

## Limits

- Without `/save`, under a day of choices loads at about 19 and 28 a day (mid, high). The rates come from 4 days of building the harness, and the count was falling.
- At an assumed 200 characters an entry, R2's limit holds about 7 months at 19 a day.
- Haiku 5.5 costs [$0.10 in and $0.50 out per million tokens for prompts to 100,000 tokens, $0.50 and $2.50 above](https://platform.claude.com/docs/en/models/haiku-5-5/overview). Off the Anthropic API, `haiku` may be [Haiku 4.5](https://code.claude.com/docs/en/model-config), so recheck the limit there.
- `STATE.md` changes only at `/save` or through orchestrators.
- A new project gets entries only after its first `/save`.
- Wrong or missed entries stay until noticed.
- Blocking is only instruction, past 3,000 characters only a count.
- Past 1,500 characters note replacements are only a count, though old lines load.
- Runs miss untouched specs and notes. A sweep over R2's limit goes in parts and misses pairs across them (assumed).
