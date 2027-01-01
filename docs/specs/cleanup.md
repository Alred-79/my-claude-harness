# Spec: clean up what agents leave in temp folders

Status: Draft. The owner asked for the feature and has not read this spec yet (2026-12-30).

The owner asked for this feature and the main chat briefed its shape. Details marked `assumed` were chosen at build time.

## Why
Agents of one project made 113 clones in one scratchpad, each with its own install. 111 `node_modules` folders took about 54 GB, the disk filled and three jobs failed partway. The same scratchpad held commits and files that exist nowhere else.

## What exists already, so it is not built
- macOS deletes files under `/tmp` whose access, change and status times are all over 3 days old, each night (`/usr/libexec/tmp_cleaner`). So old temp clones go by themselves, with any unsaved work in them. A restart of the Mac empties `/private/tmp` too (seen 2026-12-31). The tool deletes no clone. It lists them (R13), so they go by a yes of the user or by macOS.
- Claude Code deletes a scratchpad when it deletes the transcript of its chat, after 30 days by default.

## Not included
- Deleting anything outside R1 and R12. The rest is only listed (R14).
- Folders named `dist`, `build` or `out`. Their names do not say that a tool made them.
- `__pycache__`, `.pytest_cache`, `.mypy_cache` and `.ruff_cache` (decided 2026-12-31). A dry run found 751 of them with 162 MB in all. That is too little for the risk. A review showed a `__pycache__` deleted whose `.py` was gone.
- On its own, any place but the scratchpads of R2 and the `docs/work` folders of R13. Personal project folders and original repos are not listed either.
- A new hook, launchd job, setting or skill.
- A cleanup at the moment a job or chat ends. The sweep does the same work, and a chat that ended may be resumed.

## How it works
One script, `harness/guard/cleanup.py`. `cq tick` calls its sweep, at most once an hour, or at every tick while space is low. `burst.refusal()` asks it whether the disk is too full for new work. `cleanup.py --list` shows what a sweep would do and then the likely leftovers of R14, and changes nothing. `harness/guard/offer.py` makes that list and its notice. `harness/guard/copies.py` finds the repo copies of R13 and words a hint for each. Neither deletes anything (2026-12-31).

## Requirements
- R1. Only these folders are deleted without asking, each only with its proof. No repo copy is among them (R13, 2026-12-31).

| Folder | Proof |
|---|---|
| `node_modules` | a `package.json` or a lockfile of npm, yarn, pnpm or bun beside it, and inside it the record its tool writes last: `.package-lock.json`, `.modules.yaml`, `.yarn-integrity` or `.yarn-state.yml` |
| `.venv`, `venv` | `pyvenv.cfg` inside, and `requirements*.txt`, `pyproject.toml`, `uv.lock`, `poetry.lock`, `Pipfile` or `setup.py` beside it |
| `.next` | a `package.json` beside it |
| `target` | `Cargo.toml` beside it and `CACHEDIR.TAG` inside |

  A `target` or `.next` stays when a name at its top is not one its tool makes. For cargo the same holds inside `debug` and `release`, also under a target triple. Changed 2026-12-31 because a review showed own results in such a folder deleted. The names are narrow since 2026-12-31, because a pattern also took own files. A name that is not confirmed keeps the folder. In `debug` and `release` a file with an execute bit counts as cargo's only when `<name>.d` lies beside it, and the lock files are exactly `.cargo-lock`, `.cargo-build-lock` and `.cargo-artifact-lock`. A `tmp` at the top of `target` or of a triple counts only as an empty real folder. The manifests of `.next` are a fixed list of names in `cleanup.py`, with no pattern. Outside the scratchpads nothing under a `.claude` folder, the config dir or the guard state is deleted or listed (2026-12-31, a clone under `~/.claude` was deleted). Inside a scratchpad an install under a `.claude` folder, such as in an agent worktree, goes like any other. Path checks that keep a folder ignore letter case (2026-12-31).

- R2. Only inside a scratchpad: `/private/tmp/claude-<uid>/s/<digits>/scratchpad` or `/private/tmp/claude-<uid>/<project>/<session id>/scratchpad`. Every folder on the way down is a real folder owned by the user, on the same volume. A symlink is never followed and never deleted.
- R3. A folder from R1 stays when any of these holds, or when one of them cannot be told:
  - git tracks anything in it, in any case of the letters. Outside a git repo the proof in R1 is enough. When a `.git` lies above it and git does not answer for that very repo, it stays (2026-12-31: git's error text was read before, and an install in a damaged repo was deleted)
  - a `.git` or a bare repo lies anywhere inside it, an immutable file does, or part of it is on another volume
  - a folder named `.ssh` or `.claude`, in any case of the letters, lies at any depth inside it (2027-01-01, `assumed`: a probe showed such a folder deleted with its files). An install that only lies under a `.claude` folder still goes, as R1 says
  - it is a `node_modules` without the record of R1, for example of bun or made by hand (2026-12-31: only npm's edits were seen before)
  - a file in a `node_modules` changed after the install: its mtime is over 60 seconds after the record's mtime, or its ctime over 60 seconds after the record's ctime. The two are compared apart since 2026-12-31, because `cp -c -R` keeps the mtime and renews the ctime, and such a copy never went before. A file with more than one hard link gets no ctime test, since pnpm shares those. Only `.cache`, `.vite` and `.vite-temp` at its top are caches and do not count (2026-12-31: every dot folder was skipped, and a database in one was deleted)
  - a file in a `.venv` or `venv` that is not `.pyc` changed after the newest `RECORD` in its `site-packages`, or after `pyvenv.cfg` when nothing is installed, by the same two tests. The same holds when something lies at its top that no tool puts there, such as own source (2026-12-31)
  - its path has characters that `lsof` and `ps` cannot print as they are
- R4. A folder from R1 stays while it may be in use (R12 is the one exception):
  - anything in its scratchpad changed in the last 6 hours, or in the last hour while space is low. What this script removed does not count as a change
  - a process has an open file in the project around it (the git repo, or else the folder it is in) or its working folder anywhere in the scratchpad (2026-12-31, a server started from a sibling folder lost its install)
  - a link in the scratchpad, from outside that project, points at the project or into it (2026-12-31, a library that a sibling app used lost its install)
  - a process names that project in its command or its environment, since macOS can show a venv only there (2026-12-31)
  - a job of `cq` that waits or runs has its folder in that scratchpad or names it in its text. A job that cannot be read stops the delete (2026-12-31)
  - an open chat that is not idle uses that scratchpad (but see R12): the session id is in its path, or that chat's transcript names it. A chat whose state cannot be read counts as not idle. When such a chat cannot be matched to a scratchpad, each scratchpad that changed since it started counts as in use (2026-12-31). Since 2026-12-30 a terminal chat that sits at a dialog, was never asked anything and ran nothing does not count, because one left open stopped every delete
- R5. A delete cannot hit something else. Right before it, the folder is checked again, reached without following symlinks. It is then moved, in one step, into `.harness-trash` in the temp folder of Claude Code, and compared with what was checked. If it is something else it is moved back. The project is looked at again before the move, and the processes again after it (2026-12-31). While these checks run the folder has a `held-` name, which the next sweep never empties. Only then is it removed there. When files are left after that, the log says `partly deleted` with the path and the folder is not reported as removed (2026-12-31: it was reported as deleted). What a killed sweep left in `.harness-trash` is removed by the next one.
- R6. Every delete is written to `state/cleanup/log` before it happens, one JSON line with time, path, size and reason. No log, no delete. When the folder stays or is put back after all, a second line says it was not deleted and why (2026-12-31). The log is cut over at 1 MB and one older part is kept. For 24 hours after its first live run the sweep deletes nothing and logs what it would delete to `state/cleanup/log` (2026-12-31).
- R7. The tool never deletes a clone, so work saved only there is not lost to it. No separate note about such clones is sent. The notice of R14 covers them. Changed 2026-12-31 because the copy proof and the sign off delete kept producing blockers, so no repo copy is deleted by the tool and the rest is a list only.
- R8. Under 25 GB free counts as low space: a sweep runs at every tick, with the shorter wait of R4. Under 10 GB free, new agents, headless runs, test batches and queued jobs do not start, and `cq run` starts no command. The message says how much is free, how much installs in temp folders take, how to list them and that the chat should remove its own that are done. When installs take under 1 GB, it says instead that other files have to go (2026-12-31). `/heavy` and `/override` do not lift this. Space that cannot be read stops nothing.
- R9. No hook walks a folder. What a hook adds is one read of the free space. A sweep stops starting new work after 20 seconds and the next one goes on where it stopped, also inside a scratchpad. The notice of R14 gets what is left of that time or 10 seconds if more, starts no new item after it and runs no git command. Changed 2026-12-31 from 120 seconds because a sweep runs inside the queue and should be short. A failure in a sweep never stops the queue, and only one sweep runs at a time. The tool's own reads never open a named pipe or another file that is not a regular file (2026-12-31: a named pipe hung the search). git may still block on a pipe inside a repo until its time limit. An install is then kept and a listed copy says `not checked` (2026-12-31: the earlier words, that a pipe is never opened, claimed more than the code does).
- R10. The worker rules carry one line: agents on one project share an install where the lockfile is the same, by a copy on write copy, and remove their own installs from temp copies when done.
- R11. `cleanup.py --list` prints the folders of R1 that would go and the 10 biggest others, each with its size and why. Then how many more there are and their size, the total, and the list of R14. The whole run has one budget of about 90 seconds, counted from its start. It walks no further scratchpad after 15 seconds. It reads no transcript and checks no folder after 65, and after the transcripts are read the checks get at most 20 seconds, the biggest first. A folder whose check did not finish is kept and said to be not checked, never unused or about to go. A transcript read in part counts as unknown and is not cached. It says how many folders and scratchpads it did not check. A step that has started is not cut short, so a run can pass the budget by the length of that step. A sweep has no such limit on its reads. It deletes, moves, logs and records nothing. Changed 2026-12-31 because a run took over 2 minutes and printed 396 lines, and again 2026-12-31 because with the walk and the checks timed apart and the reads in between untimed a run still took 112 seconds on a busy Mac. Widened 2026-12-31 from 60 seconds because a run of 59 seconds on real folders left 915 folders and 90 scratchpads not checked.
- R12. `assumed`, added 2026-12-30 by the main chat because the installs that caused this sat in a chat that was still open. In the scratchpad of a chat that is not idle, only a `node_modules` may still go, and only when R1, R2, R3 and R5 pass and all of these hold. When one cannot be told, it stays.
  - free space is known and under 25 GB
  - nothing in the project around it (as in R4) changed for 6 hours. What this script removed does not count
  - no process has its working folder or an open file in that project, or names it in its command. The working folder and link rules of R4 hold too
  - no job of `cq` that waits or runs has its folder there
  - `package.json` and each lockfile beside it are tracked by git, not ignored and not changed (2026-12-31)
  - the lockfile is shown to rebuild what is installed. Only npm and pnpm can show that, so installs of yarn and bun stay (2026-12-31)
- R13. Changed 2026-12-31 because the copy proof and the sign off delete kept producing blockers, so no repo copy is deleted by the tool and the rest is a list only. A whole copy of a repo in a scratchpad of R2, or in the `docs/work` folder of a project the harness knows, is listed under R14 at any size and any age with a hint. `--list` also looks in the `docs/work` of the folder it is run from, since a folder becomes a known project only after a save there (2026-12-31). The hint names what may be saved only there: uncommitted files, commits not in the origin at its last fetch, no origin, a local origin that is gone, a linked worktree. When nothing is found it says so, and when the copy cannot be read safely it says `not checked` and why. It only reads, with no fetch and no push. A hint is not proof.

  git runs no `status` or other command that can run code in a repo whose config sets a key off the allow list in `copies.py`, such as `core.hooksPath`, or in a worktree or a submodule. An install whose proof needs such a command is kept, also under R12, and a listed copy says `not checked`. Only `config`, `ls-files` and `rev-parse` run unchecked. Submodules are not read (2026-12-31, because a filter named in a repo's config could run during a sweep).
- R14. Changed 2026-12-31 because the copy proof and the sign off delete kept producing blockers, so no repo copy is deleted by the tool and the rest is a list only. Likely leftovers are listed and the list deletes nothing. `cleanup.py --list` prints them after the installs, biggest first, one numbered line each for the 20 biggest: size, path, what it is, age and for a repo copy the hint of R13. Then how many more there are and their size. A row the guard would stop says `the guard blocks this, remove it yourself`. `--list` writes nothing. Contents of files are never shown.
  - Listed are repo copies of any size and age, folders from 100 MB that hold repo copies (also of any age), other folders from 100 MB that hold no repo and a fixed list of package and tool caches from 100 MB. The last two only when nothing in them changed for a day. Folders are the children of a scratchpad and `docs/work/<task>/<folder>`. No process, chat or `cq` job is checked.
  - It measures `docs/work` first, then the caches, then the scratchpads, and says how many it did not measure. In `--list` the search for repo copies and the measuring stop 5 seconds before the end of the budget of R11, and hints stop at its end. The search gets only the first 30 percent of the time up to where measuring stops, so measuring always has the rest (2026-12-31: with one shared stop, a search that was cut off left no time to measure and nothing was listed). The search looks in `docs/work` before the scratchpads. It says how many places it did not search to the end. Nothing in such a place is listed, since its repos are not known, and the caches still are. The notice cuts its search off too and says how many places it did not search (2026-12-31, it searched without a time limit before). Changed 2026-12-31 because a day old filter showed nothing while thousands of copies were hours old, and the list has to be quick, and again 2026-12-31 because the search had no time limit and `--list` took 112 seconds on a busy Mac.
  - The list ends with the count and total size, that these are hints and not proof and that nothing was deleted. When the user says yes to a row, the main chat sends one worker that looks at that one item again (that nothing uses it or borrows from it, what is only there) and deletes it through the normal guards.
  - At most once a day, when there are items unchanged for a day and not told before, a short notice gives the count, the total, the biggest 3 paths, the `--list` command and the same line about a yes and a worker. Under hands off the items are only named in the wrap-up.

Off a Mac all of this does nothing.

## Assumed
- The waits (6 hours, 1 hour), the sizes (25 GB, 10 GB), the 20 and 10 seconds of R9, the hour between sweeps and the 1 MB log.
- The 100 MB, the day, the once a day, the 20 rows and the time limits of R11 and R14.

## Known limits
- The Next.js output names `app-build-manifest.json` and `fallback-build-manifest.json` are not on the list, so a `.next` that holds one is kept (2026-12-31).
- A hand edit inside a known build output of `.next` or `target` is not seen, nor an own file deeper than the levels checked, such as in `.next/cache`. In the other kinds one is not seen when it was made before the last install there or within 60 seconds after it.
- In a busy chat only what R12 allows goes. With 25 GB or more free, or for any other folder, the message of R8 asks the chat to clean up.
- R12 cannot see that a busy chat means to use an install again after its project sat quiet for 6 hours. That chat has to run the install again from the lockfile. A hand edit inside it is lost.
- A git folder kept away from its files is not seen (2026-12-31).
- Chats of another `CLAUDE_CONFIG_DIR` are not seen (2026-12-31).
- A jump of the clock can make a folder look older than it is (2026-12-31).
- Another program of the same user can swap folders inside `.harness-trash` (2026-12-31).
- Own files that git ignores inside an install go with it (2026-12-31).
- A link that reaches an install through a second link is not seen (2026-12-31).
- A link from another scratchpad, or from outside the scratchpads, into an install or its project is not seen (2026-12-31).
- A hand edit made inside an install before the project was copied without keeping file times, such as with `cp -R` or `rsync -r`, is not seen, since every file then looks as new as the install (2026-12-31).
- A process whose working folder is anywhere in a scratchpad keeps every install there, so a long running one stops all deletes in that scratchpad (2026-12-31).
- A link keeps a library's install only while the link is there. Once the install that holds the link is deleted, the library's install can go on a later sweep (2026-12-31).
- The proof of R1 does not check that the source of an install still exists, such as a local tarball, or that a `.next` or `target` has its sources (2026-12-31).
- A `held-` folder left by a killed sweep is never emptied. A restart or macOS can still remove it (2026-12-31).
- A change of line endings only, in a file under a text attribute, is not seen by a hint (2026-12-31).
- A `cq` job or chat that starts between the check and the move is not seen (2026-12-31).
- The list of R14 may name an item that is in use, since it only reads file times (2026-12-31).
- With very many copies the list does not measure them all in time, so a big one may be missing. It says how many (2026-12-31).
- The notice's search for repo copies is cut off before the sweep's deadline, so a slow search can leave places out of the notice. It deletes nothing (2026-12-31).
- On a Mac with much chat history `--list` may not read every transcript in time, so many folders say not checked. On 2026-12-31 a run left 683 of 915 folders unchecked (2026-12-31).

## Check results
All tests ran on `d927758`. Scenarios 1 to 8 (R1 to R9, R12, R13) last passed on the older `0ce53f0` and were not run again after the later changes.

- R1: passed 2026-12-31, `test_r1_*` in `test_cleanup.py`
- R2: passed 2026-12-31, `test_r2_*`
- R3: passed 2026-12-31, `test_r3_*`
- R4: passed 2026-12-31, `test_r4_*`, and a review that ran real deletes against `ps` and `lsof` in a sandbox
- R5: passed 2026-12-31, `test_r5_*`
- R6: passed 2026-12-31, `test_r6_*`
- R7: passed 2026-12-31, `test_r13_the_sweep_removes_no_repo_copy_and_still_removes_installs` and `test_r7_*`
- R8: passed 2026-12-31, `test_r8_*`
- R9: passed 2026-12-31, `test_r9_*`
- R10: passed 2026-12-31, `test_r10_the_worker_rules_carry_one_line`
- R11: passed 2026-12-31, `test_r11_*`, `test_r14_list_budget_*` and a run of `--list` on this Mac that took 90 seconds. The full suite ran on the code of this budget change
- R12: passed 2026-12-31, `test_r12_*`
- R13: passed 2026-12-31, `test_r13_*` in `test_copies.py`
- R14: passed 2026-12-31, `test_r14_*` in `test_offer.py`, rerun after the budget change
