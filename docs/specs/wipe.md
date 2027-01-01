# Spec: `/wipe`, delete replaceable files at once

Status: Draft. The owner asked for the command and has not read this spec yet (2027-01-01). Choices marked `assumed` were made at build time.

## What the owner asked
An instant command that frees storage with no questions asked, built so it is safe to delete things a fresh chat would stop to ask about (2027-01-01). Earlier asks in the same line: keep storage lean and remove useless things even when some cannot be fully recovered, showing those with pros and cons for a yes, and delete repo copies since they are large.

Typing `/wipe` is the sign off. A fixed script picks from a fixed list of replaceable things. The model makes no choice and runs no delete command.

## Commands
| Typed | Does |
|---|---|
| `/wipe` | deletes what the plan names, then reports |
| `/wipe list` | shows the same plan and deletes nothing |
| `/wipe status` | shows the last report, or that one is still running |

## Why caches, project installs and repo copies are only listed
Review kept finding lost work in three kinds, and the last round allowed no more fixes, so each was taken out on 2027-01-01 (`assumed`).

- Repo copies. The proof that a copy held nothing new kept failing and kept growing.
- Caches. A tool's clean command followed a link inside the cache folder and deleted a user's own file.
- Project installs. A crontab that named a project through a linked parent folder was missed.

`/wipe` deletes only inside the temp folders of ended chats (R8). The owner's asks to free cache and install space and to delete repo copies are not met.

## Requirements
- R1. Only a prompt the user typed starts anything. The whole prompt, trimmed, is exactly `/wipe`, `/wipe list` or `/wipe status`. Nothing starts for an agent (the hook has an `agent_id`), a skill call by the model, a report or message from a worker or another session (`guard.is_report`), a queued job or other unattended run (`burst.unattended()`), a resumed or scheduled message, or a `/wipe` pasted or quoted inside other text. The skill `skills/wipe/SKILL.md` has `disable-model-invocation: true` and runs no command.
- R2. The router refuses a tool call that would start a wipe in the user's place: a `prompt` that starts with `/wipe` (scheduled or sent prompts), the Skill tool with `wipe`, and a shell command that feeds `/wipe` into the user's hooks or into `claude`, types it with `tmux send-keys` or `osascript`, or runs or imports `wipe.py` in any way but `wipe.py list`. Reading, searching and editing the file stay free. No other refusal of the guard gets weaker. `wipe.py` itself deletes only in a process that holds a fresh one time token written by the typed hook.
- R3. `/wipe list` deletes nothing, moves nothing and runs no clean command of any tool. `wipe.py list` prints the same plan.
- R4. The hook answers inside its 15 second limit. The work runs in a detached process. The hook waits a few seconds for it, else says it is still running. The finished report is shown once with the next typed prompt of the user and on `/wipe status`.
- R5. Only what R8 names is deleted. Each delete is inside one of the roots the run was given, reached with no symlink on the way, a real file or folder owned by the user on the same volume. Tests give their own roots, and then nothing outside them is deleted or cleaned, whatever a finder returns. A symlink is never followed out and its target never touched.
- R6. No package or tool cache is deleted and no clean command of any tool is run (2027-01-01, `assumed`, see above). The caches of a fixed list (such as npm, pip, Homebrew downloads, yarn, pnpm store, uv, Go, cargo, Playwright) are listed with their size. Never listed: `~/.m2`, model and dataset caches, browser data, app data.
- R7. No rebuildable folder (`node_modules`, `.venv`, `venv`, `.next`, `target`) of a project is deleted (2027-01-01, `assumed`, see above). They are listed with their size. Projects are found among the ones the harness knows, the folder the command was typed in and a bounded walk of the home folder that skips hidden folders, `Library`, `Applications`, media folders and cloud synced folders.
- R8. Temp folders under `claude-<uid>` of chats that have ended: no running chat can be that chat, and nothing in it changed for 6 hours (`assumed`). A chat that cannot be told counts as running, and so does a `claude` process with no session record, for its project. Inside them only a rebuildable folder with the proofs of cleanup R1 and R3 (manifest or lockfile beside it, git tracks nothing in it), or a tool cache the code can verify, goes. Each is removed as a folder, never by a tool's command (2027-01-01). Every other file stays, whatever its name (2027-01-01, `assumed`, since telling work from scraps by name kept failing review). Also kept: every repo, anything open, anything a link from outside points at, and what R10 names.
- R9. No repo copy is deleted (2027-01-01, `assumed`). A large one under a scratchpad or a `docs/work` folder is listed with its size. No item of any kind that holds a repo with its own history is removed from a temp folder, so commits and changes found nowhere else stay.
- R10. Never deleted: a folder that holds a `.wipe-keep` file and all in it, anything under `backups` or `.claude` folders, the config folder, the guard state, cloud synced folders (OneDrive, iCloud Drive, other CloudStorage, and `Documents` and `Desktop` when iCloud syncs them), user documents and media, chats, transcripts, memory, settings, credentials, browser and app data, Docker volumes, databases, local models and datasets, other users' files, and anything no rule above names. A temp thing that holds a folder named `.ssh` or `.claude` at any depth, in any case of the letters, stays whole (2027-01-01, `assumed`: a probe showed `.ssh` inside an install was not refused).
- R11. Each item is checked again right before it is deleted, moved aside and compared as in cleanup R5, so a thing that changed since the scan stays. One failure never stops the rest. A lock lets only one wipe or list run, and `/wipe status` says which.
- R12. Each delete is written to the cleanup log before it happens. No log, no delete.
- R13. The report has about 15 plain lines: free space measured before and after, what was removed per kind with sizes, and the largest things left with the reason. The list report says what would go and the total, names the 10 biggest items and writes every item to a plan file in the guard state folder. One line of the report and of the list report points to the cleanup offer (`docs/specs/cleanup.md` R14), which lists things that cannot be rebuilt and deletes one only after a yes in chat. `/wipe` keeps no list of its own for that (2027-01-01, from the main chat).
- R14. Off a Mac nothing happens.

## Time limits (`assumed`, 2027-01-01)
A first run took over 11 minutes. So the search has a time budget of about 95 seconds, split by kind and deleting stops after 240 seconds. What was not checked in time is kept and counted in the report. No proof is made weaker to save time.

## Known limits
- Loose files an ended chat left in its temp folder stay (R8). macOS clears `/tmp` on its own after 3 days.
- `/wipe` has no list of its own to sign off items that cannot be rebuilt. `/wipe list` shows what stays with its size and the reason, and R13 points to the cleanup offer, which gives a size, a path, what it is, an age and for a repo copy a hint, not pros and cons.
- Repo copies are not deleted (R9), so they are the part of the disk the owner frees by hand.
- The refusal of R2 stops the known ways in, not every way. A program that runs as the user can delete files anyway.
- A process or chat that starts between the last check and the move is not seen.
- A project outside the walked places is not found.
- The repos that are told apart are git (also bare), Mercurial, Jujutsu, Subversion and Bazaar. A Sapling, Darcs, Pijul, Fossil or CVS repo inside a temp install or tool cache is deleted with it.
- A link from outside protects a temp folder only when the walk can see it. A link in a hidden folder, more than 9 folders deep, in a folder that cannot be read or past the walk's folder limit is not seen, and the report does not say so.
- A crontab, LaunchAgent or Claude config that names a temp folder does not protect it.
- `python3 -Bm wipe` and `-um wipe` are not refused by the router. Such a run has no token, so it deletes nothing.
- The lock is per guard state folder, so two installed harnesses would not share it.

## Check results
Suite is `python3 harness/guard/tests.py`, 2225 tests. Scenarios ran on made up folders.

- R1: passed 2027-01-01, `test_r1_*` and scenario 1
- R2: passed 2027-01-01, `test_r2_*`, scenario 4 and a review that tried shell ways in
- R3: passed 2027-01-01, `test_r3_*` and scenario 1
- R4: passed 2027-01-01, `test_r4_*` and scenario 1
- R5: passed 2027-01-01, `test_r5_*` and scenario 5
- R6: passed 2027-01-01, `test_r6_*` and scenario 2
- R7: passed 2027-01-01, `test_r7_*` and scenario 2
- R8: passed 2027-01-01, `test_r8_*` and scenario 3
- R9: passed 2027-01-01, `test_r9_*` and scenario 3
- R10: passed 2027-01-01, `test_r10_*` and scenario 3
- R11: passed 2027-01-01, `test_r11_*`, scenario 3 and a review that started two runs at once
- R12: passed 2027-01-01, `test_r12_*` and scenario 3
- R13: passed 2027-01-01, `test_r13_*` and scenario 2
- R14: passed 2027-01-01, `test_r14_*` and scenario 6
