# Spec: a save tidies what it moved aside

Status: Agreed 2026-12-21

## Why
A save copies old text to `docs/work/removed/` and removes finished plans and dropped specs. That folder only grows, and the list you approve does not say which files will go. You should see every file a save moves aside before you say yes, and old copies should not pile up.

## Not included
- Anything outside `docs/work/removed/`. Plans, specs and other notes are only removed the way a save already does.
- A setting for the 30 days. It is fixed, like the save records.

## Requirements
- R1: WHEN finished save records older than 30 days are pruned, THEN each top level entry of the project's `docs/work/removed/` whose newest file is older than 30 days is deleted too. An entry that holds no files counts by its own age.
- R2: WHEN that cleanup runs, THEN it deletes nothing outside `docs/work/removed/` and follows no symlink. It does nothing when `docs/work` or `docs/work/removed` is a symlink. A symlink entry is removed as a link only. An error leaves the rest in place and never stops the save.
- R3: WHEN a save's list is made, THEN it has its own short section naming every file the save will remove or copy to `docs/work/removed/`, each with a few words why, such as `Moved aside: docs/plans/export.md (finished)`. A save that moves nothing aside has no such section.
- R4: WHEN a save is applied, THEN its `Saved:` line names those files briefly.
- R5: WHEN the save skill and `docs/HARNESS.md` say what a yes does, THEN they say it moves finished plans and dropped specs to `docs/work/removed/` and empties entries there older than 30 days, not that it deletes nothing.

## Check results
- R1: passed 2026-12-21, SaveCleanup tests (old, fresh, empty, unreadable and unsearchable entries) and an opus review with recheck that ran tidy_removed on built folders
- R2: passed 2026-12-21, SaveCleanup link tests (links at docs, docs/work, removed, entries, deep, swapped mid run, linked draft) and the same review
- R3: passed 2026-12-21, test_the_list_names_each_file_moved_aside_with_why, test_a_save_that_moves_nothing_has_no_such_section, test_a_nested_plan_taken_out_is_finished; review checked was_shown with the section
- R4: passed 2026-12-21, test_the_saved_line_names_the_files_moved_aside, test_the_saved_line_says_nothing_when_nothing_moved
- R5: passed 2026-12-21, review read skills/save/SKILL.md:35, docs/HARNESS.md:127,133 and harness/rules/main.md:9; full suite 490 OK
