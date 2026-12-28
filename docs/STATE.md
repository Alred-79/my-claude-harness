# State, 2026-12-26

Where the work stands; finished work is taken out.

## Progress
- specs/save-and-specs.md: R1 R2 R5 R12 built, in the gate; R3 R4 R6 checked (2026-12-26)
- specs/save-cleanup.md: R1-R5 checked (2026-12-21); R3 changing in the save shrink (2026-12-24 18:56)
- specs/commission-lookups.md: R1-R3 built and checked (2026-12-21 22:15)
- specs/handoff-hook.md: R1-R6 built and checked (2026-12-21 22:15)
- specs/usage-hold.md: R1-R8 built and checked (2026-12-21 22:15)

## Now
- Holistic build is in its gate, not committed.
- Trial week: real work from 2026-12-20, then cut what went unused.

## Next
1. Review and push the holistic build.
2. Count parallel launches after a week of real use.
3. Trial week: restart open chats to load new hooks. See a SessionEnd release, a self-wake after reset and real Stop and SubagentStop payloads.

## Open
- User: may PROJECT.md reverse its save line and its live memory line?
- User: park specs/live-memory.md?
- burst.py notice says "test runs", README says `claude -p` runs; small fix.
- The humanizer rule names a skill the harness does not install.
- docs/STATE.md and specs are public but written for the owner; decide later.
- Explainer stays a snapshot of ed16c43. basecheck path unknown.
- Untested: install with plugins, Linux, live hooks, usage-hold release, handoff token counts, "Apps:" worker in auto mode.
- Gate choices in 1873147; leaning keep all three.
- engineering-worker into worker-sonnet waits for the trial week.
- Orchestrator vs plain Claude Code is unmeasured; leaning a 54-run test.
- Orchestrator start context is 9,998 of 10,000 characters; new rules need a matching cut.
- Fixed `.tmp` names in project.py, route.py, install.py; leaning a small fix.
- A usage hold's 5% reserve is gone after /unpause; fix only if it bites.
- context7 needs re-auth in /mcp.
- cross-chat-lock R2 and lock.py still say the orchestrator waits; leaning small fix.
- Orphan specs save-flow, explain-changes, cost-optimizer; link in a later save.
- Superseded warning misses ADR links written docs/decisions/ or ../decisions/ (project.py reversed_without_adr_line); small fix.
- Save warnings miss a file name the save itself leaves dead (note_warnings runs before the move).
- Push guard misses pushes hidden in scripts, aliases or functions, `git am`, `commit -C`, merging FETCH_HEAD, a push after `git init` in the same command, and `-c push.default` and other push-affecting `-c` or config set in the same command.
