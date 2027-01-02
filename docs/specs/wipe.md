# Spec: wipe, one feature that frees disk space by itself

Status: Agreed for the policy (the owner said yes to the table, 2027-01-01). The design under Requirements is `assumed` and the owner has not read it.

Replaces the earlier cleanup spec and the earlier `/wipe` spec (2027-01-01).

## What the owner asked
- A command that frees storage at once with no questions asked, built so it is safe to delete things a fresh chat would stop to ask about.
- It should beat opening a plain chat and asking it to audit the laptop, which is slow and asks about many unclear things. Decide once what is safe so a wipe is fast and autonomous.
- Like saving notes, it runs by itself and only the hard choices are shown.

## Decisions (the owner's, 2027-01-01)
Rule: if it can be downloaded or rebuilt, wipe it. If the owner made it, keep it.

| # | Kind | Rule | Runs |
|---|---|---|---|
| 1 | Download caches | always wipe | by itself |
| 2 | Project build folders | shown in `/wipe` with size and idle time, wiped only when picked | only when picked |
| 3 | Spare repo copies made by agents | save unsaved work to a small file kept 30 days, then wipe | by itself |
| 4 | Temp files of ended chats | wipe after a day | by itself |
| 5 | Docker images and build cache | wipe if unused | by itself |
| 6 | Logs, crash reports, Xcode leftovers | always wipe | by itself |
| 7 | Installers in Downloads | wipe after 30 days | only on `/wipe` |
| 8 | Downloaded AI models | ask once for each, then remember | asks |
| 9 | Trash | wipe items older than 30 days | only on `/wipe` |
| 10 | Documents, photos, cloud folders, databases, Docker volumes, chats, passwords, settings | never | never |

Something in use, or with unsaved work that cannot be saved, is always skipped.

Kind 3 ships as listed only for now (2027-01-01, `assumed`, not the owner's decision). A review found that a repo borrowing from a copy, in a folder wipe does not search, would break, and the fix did not get built. The rule in row 3 stands for when it does. `/wipe` shows each copy with its size and deletes none.

Kind 4 ships as listed only for now (2027-01-01, `assumed`, not the owner's decision). Reviews found that a key file under an unlisted name could be deleted, and that a folder a program names through a link whose path holds a space was not seen as in use. The rule in row 4 stands for when both are fixed. Wipe deletes nothing in a chat temp folder, and `/wipe` shows the largest ended chats' folders with their sizes and one total for the rest (a full list did not fit what a hook can print, 2027-01-01, `assumed`). The spare copies of row 3 are shown the same way. One exception (changed 2027-01-01, `assumed`, from the main chat, so that something that works today is not lost): the install cleanup that already runs (`cleanup.py` as on main at `08e80fb`, `docs/specs/cleanup.md`) stays, with the same rules and protections and nothing wider. The temp rules in R3 and R7 are for that later time.

Kind 2 changed on 2027-01-01, the same day. The first table said a project build folder is wiped after 3 untouched days by itself. The owner said no, such folders are presented in `/wipe` instead, and agreed with the other nine rows. Build folders inside ended chats' temp folders (kind 4) and inside agents' spare copies (kind 3) keep those kinds' rules (`assumed`).

Reversed by this (old, then new). Repo copies were only listed, now they are saved and wiped (kind 3). `/wipe` deleted only inside temp folders of ended chats and only listed caches and project installs, now it runs the table. The background sweep deleted only installs in temp folders, now it runs kinds 1 and 3 to 6 anywhere on the Mac.

## Requirements
All are `assumed` design unless they restate the table.

- R1. One engine and one table. `harness/guard/wipe_kinds.py` holds the kinds as data: where each lives, its rule, its age, how to get it back and who runs it (by itself, typed, asks). Every delete of every kind goes through one function in `harness/guard/wipe.py`. The old modules `wipe_finds.py` and `offer.py` and their tests are gone. `cleanup.py` and the `copies.py` it needs stay for the install cleanup only (changed 2027-01-01, `assumed`, see R7). The code was meant to be shorter than before (3061 lines) and is not.
- R2. The engine cannot hit anything else. It deletes by itself and runs no clean command that could follow a link. From a root of the table it opens each folder on the way without following links, and refuses a link, another volume or another owner. It moves the item aside in one step into its own trash on the same volume, checks that it is what was checked, writes the log line (no log, no delete), then removes it without following any link. So a folder never looks half installed at its old path. What a stopped run left in the trash is removed by the next run. The index is never trusted: right before a delete the item must qualify again under its kind, so a forged index deletes nothing the table does not allow.
- R3. In use and never (kind 10). Both sides of every check are real paths, compared ignoring letter case. An item stays when any of these holds or cannot be told: a process has a file open or its working folder in it or names it; a running chat may be that chat; a queued or running job names it; the crontab, a LaunchAgent, a Claude MCP or hook config or a link from elsewhere points at it or into it. Never deleted: cloud synced folders, anything under `.claude`, `.ssh` and other credential folders, the config folder, the guard state, browser profiles and app data, chat history, a folder holding `.wipe-keep` and all in it, and a task folder under `docs/work` that holds an undo script or a backup. A folder that holds `.ssh`, `.aws`, `.gnupg`, `.kube` or `.azure` is never deleted. In the temp folder of an ended chat, credential folders and loose `.env` and key files stay, and an install (`node_modules`, `.venv`, `venv`, `.next`, `target`) that holds `.claude` or another credential folder at any depth stays whole (2027-01-01, from the fix `08e80fb` on main, widened `assumed`). A `.claude`, `.config`, `.env` or key file inside a cache, a picked project build folder or the Trash does not keep it, because packages and projects ship them (`assumed`). Names are compared as the file system compares them, so another spelling of the same name is the same folder.
- R4. Download caches (kind 1). A fixed list of package, build and tool caches and of app and updater cache folders. Profiles, cookies, history and app data are not caches. A cache of a tool or app that is running stays. A cache that something links into stays (such as a package store that global tools link into).
- R5. Build folders (kind 2, changed 2027-01-01). `node_modules`, `.venv`, `venv`, `.next` and `target` in a project, with their proof (manifest or lockfile beside it, the record its tool writes, git tracks nothing in it, no own work inside). The background never deletes one, whatever its age. `/wipe` and `/wipe list` show each with a number, its size and how long its project has been untouched (no changed file outside build folders, no git, editor or chat activity). One goes only when the owner types `/wipe yes` with its number (also a range such as `3-9`, `assumed`). Only a folder whose line was printed can be picked. The group answer `builds` is off: a yes or no with it changes nothing and says to type the numbers shown (changed 2027-01-01, `assumed`, because a review found it could reach folders whose line was never printed). A folder answered no is listed after the others. No build folder under a `docs/work` folder, a temp folder or the Trash is offered or deleted, also when the index says otherwise (2027-01-01, `assumed`, because a pick could delete a folder inside an agent's spare repo copy). The pick holds for that one time and is not stored as a rule. One in use stays. Inside a linked git worktree the same holds. A build folder that belongs to an installed app or tool is never listed.
- R6. Repo copies (kind 3). No copy is deleted, by the background, by `/wipe` or as part of a chat temp folder (2027-01-01, `assumed`, see Known limits). `/wipe` lists the largest with their sizes and totals the rest. A repo is listed only if it lies where agents work (a `docs/work` task folder or a chat temp folder), shares history with an original elsewhere on this Mac that is not itself in such a place, and nothing changed in it for a day. No command that can run code from the copy's config is run. Saving unsaved work to a file kept 30 days and then wiping (row 3 of the table) is not built. The save code written for it was removed (2027-01-01, `assumed`) because nothing could run it, and git keeps it.
- R7. Temp files of ended chats (kind 4). Listed only for now, so wipe deletes nothing here (2027-01-01, `assumed`). The earlier install cleanup still removes the installs it removed before, as `docs/specs/cleanup.md` says, and `cq tick` still runs it (changed 2027-01-01, `assumed`). The rule for later is that the temp folder of a chat goes when no running chat can be it and nothing in it changed for 24 hours. A repo inside it stays, and so do the folders above it. A database and its side files stay too (2027-01-01, `assumed`, from the policy that databases are never wiped).
- R8. Docker (kind 5). Only against a local socket, never a remote host. Unused images older than a day and unused build cache are pruned by Docker itself, never volumes or containers. Docker not running or not installed is skipped without a word.
- R9. Logs and Xcode (kind 6). Files under `~/Library/Logs` (crash reports are there), Xcode `DerivedData` and device support files. Xcode archives and simulator devices stay. A database under the logs folder stays, with its side files (2027-01-01, `assumed`).
- R10. Installers (kind 7), only on `/wipe`. `.dmg`, `.pkg`, `.mpkg`, `.xip` files directly in `~/Downloads` that arrived 30 days ago or more. An encrypted disk image stays. Nothing else in Downloads is touched.
- R11. Ask once (kind 8). Each downloaded model (Hugging Face, Ollama, LM Studio, whisper, torch) and each unknown folder of 500 MB or more (`assumed`) in `~/Library/Caches`, `~/.cache`, or inside a hidden folder of the home folder is a question with a pro and a con. A Haiku look sorts a new unknown once, in the background, from names and sizes only; it never causes a delete. The owner answers once by typing `/wipe yes N` or `/wipe no N`. The answer is stored as a rule and not asked again while the content is what was shown. A yes never covers content that changed since (2027-01-01, `assumed`). Databases, VM disks and container volumes are never asked about. New questions are shown with the next typed prompt, at most once a day.
- R12. Trash (kind 9), only on `/wipe`. Items that went into the Trash 30 days ago or more.
- R13. Background. The queue's timer (`cq tick`, every 300 seconds) starts a sweep at most once an hour, or at every tick under 25 GB free, as a separate process at low priority, never while on battery under 30 percent (`assumed`). It runs kinds 1 and 3 to 6 (3 and 4 only list for now) and refreshes an index with sizes of every kind but installers and Trash. It has no 20 second limit, one sweep runs at a time and a stopped one is finished by the next. The first sweep after an install only logs. No model is used for known kinds.
- R14. `/wipe` runs the same rules at once from the index, and adds kinds 7 and 9. An index over an hour old gets a look at every kind again before the first delete (2027-01-01, `assumed`). It rechecks each item before deleting, prints a first line within a few seconds, then the space freed as measured, what was skipped and why, and what needs an answer. `/wipe list` shows the same and deletes nothing. It answers from the index and says how old it is, while a separate process builds a fresh list that arrives with the next prompt (2027-01-01, `assumed`). `/wipe yes` is refused while such a list is unread. A report counts as read only once the hook has printed it, and an output over 10,000 characters, which the host cuts, marks and consumes nothing (2027-01-01, `assumed`, because a report the owner never saw counted as read). `/wipe status` shows the last report.
- R15. Only a prompt the owner typed starts `/wipe`, `/wipe yes` or `/wipe no`, as built for the earlier `/wipe`. The router refuses a tool call that would start one in the owner's place. Background deletes need no prompt.
- R16. Under 10 GB free, new agents, headless runs, test batches and queued jobs do not start, and the message says to type `/wipe`.
- R17. Off a Mac nothing is deleted.
- R18. Safety details (2027-01-01, `assumed`, from the main chat's search). An in use check answers yes, no or unknown, and unknown keeps. It runs again right before the delete. Folders, temp items and items whose check asks the processes each get their own reading of the processes. Other plain files share one for up to a second (`assumed`). A database and its `-wal` and `-shm` files count as one. Xcode Archives are not leftovers. Old crash reports go, the `DiagnosticReports` folder stays. The uv cache is cleared only by `uv cache prune`, and only when no link in it leads out of it. A cloud placeholder file (`SF_DATALESS`) is never read. A permission error is reported as not checked, never as nothing to clean. Apple service containers and `~/Library/Suggestions` are left alone, and no Time Machine snapshot is deleted. A build folder inside an installed app or tool is never listed.
- R19. Honest sizes (`assumed`). The report gives the change in free space as measured before and after next to the estimate. The preview and the delete use the same list, and both show what was skipped and why, including a cache left because its tool is running. A report stays under 9,000 characters however many rows there are (2027-01-01, because a hook prints at most 10,000 and 80 build folders gave 12,886). Numbered rows come largest first, and one line says how many more there are and their total size. They come up in a later list once earlier ones are gone or answered. The 30 days of Downloads and Trash count from the date added, and an item whose date cannot be told stays.

## Known limits
- Spare repo copies are only listed. The search for repos and links skips Desktop, Downloads, most of Library and cloud folders yet counts as complete, and it is read once per run. A `git clone --shared` there could borrow from a copy.
- The same gap holds for links into caches and temp folders from those places.
- The background sweep lists `~/Documents`. On a Mac where the timer's python has no access yet, macOS may ask once.
- A Nextcloud, Box or deeper nested Dropbox folder is not known as a cloud folder.
- A process that starts after the reading for an item and before its delete ends is not seen.
- A running chat that got a new session id and has not named its short scratchpad folder since may lose it.
- Hard linked files are counted twice in estimates.
- Temp files of ended chats are only listed by wipe (see above). Installs such as `node_modules` there still go through the earlier cleanup, with the limits in `docs/specs/cleanup.md`.
- A program that names a cache or folder only through a link whose own path holds a space, comma or bracket, with no file open and no working folder there, is not seen.
- The router also lets through an agent call that imports the modules behind another statement (`import os as o, ...`, `if 1:`, `try:`), from a file that is not `.py`, or runs a helper with interpreter flags.
- `uv cache prune` and the Docker prune run in place, so a process that starts during the prune is not seen.
- An `include.path` in a repo's config is not checked for cloud placeholders.
- The router cannot close every way for an agent to start a wipe. Still open are `tmux send-keys` that builds the word, a helper placed in a `harness/guard` folder or named `wipe.py`, one imported by another file or run through `unittest`, stdin or a pipe, imports built from strings, and a renamed copy of `wipe.py`. Such a call can still only delete what the table and every check allow.

- An unread report can be lost when a second typed command overlaps a slow one. Nothing extra is deleted.
- A typed `no` over a range also answers a question whose line was never printed, and it is not asked again. The reply names it.
- A report listing paths with very many quote characters can stay unread, and then every yes is refused.

## Check results
Scenario checks on fixtures, 2027-01-01. Commands run with `python3` from the scenario scripts kept beside the work, not in the repo. The full suite ran 2403 tests with one failure, in a keep awake test this work does not touch, which passes alone.

- R5, R14: passed 2027-01-01, scenario 1, `s1r.py` (typed list, then yes 1, both through the router), printed "PASS: picked alpha exists=False, other beta exists=True". A real background sweep before an earlier run of scenario 1 left both.
- R5: passed 2027-01-01, `test_r5_builds_is_off_and_deletes_and_sets_aside_nothing` and the `test_r5_` failed save tests.
- R15, R19: passed 2027-01-01, the `test_r15_` tests of unread reports and program prompts and `test_r19_output_over_the_hook_limit_marks_and_consumes_nothing`.
- R6, R3, R7: passed 2027-01-01, scenarios 2 and 3, `s2.py`, printed "all copies unchanged: [True, True, True, True]".
- R7, R3: passed 2027-01-01, scenario 4, `s4.py` and `s4c.py`, printed "temp files missing: 0 of 99". The install cleanup removed less than `08e80fb` does and kept the install holding `.aws`.
- R2, R3, R4: passed 2027-01-01, scenario 5, `s5.py`, printed "canary still there: True".
- R3, R18: passed 2027-01-01, scenario 6, `s6.py`, only the control was deleted.
- R2: passed 2027-01-01, scenario 7, engine tests only, printed "Ran 13 tests ... OK".
- R9, R10, R12: passed 2027-01-01, scenario 8, `s8.py`, typed deleted only the 31 day installer and Trash item.
- R11: passed 2027-01-01, scenario 9, engine tests only, printed "Ran 17 tests ... OK".
- R8: passed 2027-01-01, scenario 10, kind tests only, Docker absent gives no line.
- R13: passed 2027-01-01, scenario 11, sweep tests, first sweep only logs and low battery does nothing.
- R15: passed 2027-01-01, scenario 12, `test_wipe_route`, printed "Ran 47 tests ... OK".
- R16: passed 2027-01-01, scenario 13, `test_wipe_floor`, 9 tests ok.
- R17: passed 2027-01-01, scenario 14, sweep only, printed "Ran 12 tests ... OK".
- R19: passed 2027-01-01, scenario 15, `s15.py`, list and run both printed "yarn runs" under Skipped.
- R1: passed 2027-01-01, scenario 16, user files are removed only through the engine. The code is longer than before (3171 lines of wipe modules against 3061).
- R18: partly failed 2027-01-01, scenarios 17 to 19. Dataless files are never read (18). A linked uv cache stays and a plain one is pruned (19). When `~/Documents` cannot be listed the background keeps every cache, because a link there may reach it, and only `Documents` is told as "not checked" (17, `s17.py`, "pip cache still there True"). A background prune of the uv cache is logged as "deleting" and `/wipe status` does not show it (19, `s19.py`).
