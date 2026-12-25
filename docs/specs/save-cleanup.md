# Spec: a save tidies what it moved aside

Status: Agreed 2026-12-21

## Why
A save copies old text to `docs/work/removed/` and removes finished plans and dropped specs. That folder only grows. Every file a save moves aside should be named in its log, and old copies should not pile up.

## Not included
- Anything outside `docs/work/removed/`. Plans, specs and other notes are only removed the way a save already does.
- A setting for the 30 days. It is fixed, like the save records.

## Requirements
- R1: WHEN finished save records older than 30 days are pruned, THEN each top level entry of the project's `docs/work/removed/` whose newest file is older than 30 days is deleted too. An entry that holds no files counts by its own age.
- R2: WHEN that cleanup runs, THEN it deletes nothing outside `docs/work/removed/` and follows no symlink. It does nothing when `docs/work` or `docs/work/removed` is a symlink. A symlink entry is removed as a link only. An error leaves the rest in place and never stops the save.
- R3: WHEN a save's list is made, THEN every file the save moves aside is named with why in its log, `docs/work/save-log/<id>.md`, not in the list. (changed 2026-12-24)
- R4: WHEN a save is applied, THEN its `Saved:` line names those files briefly.
- R5: WHEN the save skill and `docs/HARNESS.md` say what a yes does, THEN they say it moves finished plans and dropped specs to `docs/work/removed/` and empties entries there older than 30 days, not that it deletes nothing.

## Check results
- R1: passed 2026-12-21, SaveCleanup tests (old, fresh, empty, unreadable and unsearchable entries) and an opus review with recheck that ran tidy_removed on built folders
- R2: passed 2026-12-21, SaveCleanup link tests (links at docs, docs/work, removed, entries, deep, swapped mid run, linked draft) and the same review
- R4: passed 2026-12-21, test_the_saved_line_names_the_files_moved_aside, test_the_saved_line_says_nothing_when_nothing_moved
- R5: passed 2026-12-21, review read skills/save/SKILL.md:35, docs/HARNESS.md:127,133 and harness/rules/main.md:9; full suite 490 OK
