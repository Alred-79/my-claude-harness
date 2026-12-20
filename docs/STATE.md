# State, 2026-12-20

Where the work stands; finished work is taken out.

## Now
- The save/specs rework, no wrap-up on save turns, a safe temp-file write in the notes writer, and the speed rules are all committed on `save-specs` (latest 94e5c63, 272 tests pass). Not merged or installed.
- Trial of the harness on real work, about a week from 2026-12-20, then cut what went unused.
- See a chat wake itself after a 5-hour reset: the note at 90% now tells it to, but this has not been seen live.

## Next
1. Merge save-specs (needs the user's yes; conflicts in docs/ACCURACY.md, docs/HARNESS.md, docs/PROJECT.md and harness/rules/main.md), then install (needs the user's yes), turning off the superpowers plugin at install because it writes specs where save does not look.
2. Update the architecture map (link in PROJECT.md): add the parts it is missing, and replace the "add csv to report page" example with a much more demanding one that shows the full extent of the harness.

## Open
- Which cuts from the 2026-12-20 bloat audit to make; leaning: turn off unused plugins, including Superpowers; remove cheap-agent; trim the repeated evidence-protocol text; give compacted subagents their own rules instead of the main chat's. Merging engineering-worker into worker-sonnet waits until after the trial.
- Does the orchestrator beat plain Claude Code? Unmeasured; leaning towards a smaller version of the 54-run test after the trial week.
- An app worker ("Apps:") starting in a real auto-mode chat has not been seen since the fix; leaning: check during the trial week.
- When to push the local commits to GitHub; leaning only on the owner's word.
- The guard's own state files (project.py, route.py, install.py) still use fixed `.tmp` names, the pattern just fixed in the notes writer; leaning fix in a separate small change.
