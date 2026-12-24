# State, 2026-12-23

Where the work stands; finished work is taken out.

## Progress
- specs/save-and-specs.md: R5 reopened (live memory changes reminders), R2 reopened (save cleanup), R1 R3 R4 R6 checked (2026-12-24 03:46)
- specs/save-cleanup.md: R1-R5 built, fixing review findings (2026-12-21 23:07)
- specs/commission-lookups.md: R1-R3 built and checked (2026-12-21 22:15)
- specs/handoff-hook.md: R1-R6 built and checked (2026-12-21 22:15)
- specs/usage-hold.md: R1-R8 built and checked (2026-12-21 22:15)

## Now
- Retry rule (3 tries, ask before the 4th) is in the repo and installed.
- Trial week: real work from 2026-12-20, then cut what went unused.

## Next
1. Count parallel launches after a week of real use.
2. Trial week: restart open chats to load new hooks. See a SessionEnd release, a self-wake after reset and real Stop and SubagentStop payloads.

## Open
- burst.py notice says "test runs", README says background `claude -p` runs; one-word fix.
- The humanizer rule names a skill the harness does not install.
- docs/STATE.md and specs are public but written for the owner; decide later.
- Explainer stays a dated snapshot of ed16c43. basecheck path unknown.
- Untested: install with plugins, Linux, live hooks, usage-hold release, handoff token counts, "Apps:" worker in auto mode.
- Gate choices in 1873147; leaning keep all three.
- engineering-worker into worker-sonnet waits for the trial week.
- Follow-up checking rounds for small jobs: leaning main chat.
- Orchestrator vs plain Claude Code is unmeasured; leaning a 54-run test.
- Orchestrator start context is 9,998 of 10,000 characters; new rules need a matching cut.
- Fixed `.tmp` names in project.py, route.py, install.py; leaning a small fix.
- A usage hold's 5% reserve is gone after /unpause; fix only if it bites.
- context7 needs re-auth in /mcp.
- Orphan specs save-flow, explain-changes, cost-optimizer; link in a later save.
- Superseded warning misses ADR links written docs/decisions/ or ../decisions/ (project.py reversed_without_adr_line); small fix.
- Save warnings miss a file name the save itself leaves dead (note_warnings runs before the move).
- flow-*.svg says a summary comes at each turn end; wrap-ups come only while work runs.
- Push guard misses pushes hidden in scripts, aliases or functions, `git am`, `commit -C`, merging FETCH_HEAD, a push after `git init` in the same command, and `-c push.default` and other push-affecting `-c` or config set in the same command.
