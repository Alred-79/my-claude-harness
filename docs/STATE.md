# State, 2026-12-30

Where the work stands; finished work is taken out.

## Progress
- specs/save-and-specs.md: R1 R2 R5 R12 built; R2 R5 reviewed 2026-12-28; R3 R4 R6 checked (2026-12-26) (2026-12-29)
- specs/save-cleanup.md: R1-R5 checked (2026-12-21); R3 changing in the save shrink (2026-12-24 18:56)

## Now
- Release 2 is pushed (276f3e4) and installed live on 2026-12-30. The smoke test passed. Two installed tests fail, see Open. Left out: R25 to R28, since the save system is being rethought, and the wake for held jobs.
- Trial week: real work from 2026-12-20, then cut what went unused.

## Next
1. Release: use it for a week and note any everyday command the safety hook stops.
2. Count parallel launches after a week of real use.
3. Trial week: restart open chats to load new hooks. See a SessionEnd release, a self-wake after reset and real Stop and SubagentStop payloads.
4. Review the next release's keep or drop table on 2027-02-28.

## Open
- Two tests fail in the installed copy of release 2. `test_r5_quick_text_speaks_of_this_message` imports `skills_doc`, which is only in the repo; it needs a repo check. `test_long_commands_are_checked_quickly` takes about 0.21 s against a 0.2 s limit on a 400,000 character command, in the repo copy too.
- User: may PROJECT.md reverse its save line?
- Re-auth context7 in /mcp.
- docs/STATE.md and specs are public but written for the owner; decide later.
- Gate choices in 1873147; leaning keep all three.
- engineering-worker into worker-sonnet waits for the trial week.
- Orchestrator vs plain Claude Code is unmeasured; leaning a 54-run test.
- Orchestrator start context is 9,987 of 10,000 characters; new rules need a matching cut.
- Untested: install with plugins, Linux, live hooks, usage-hold release, handoff token counts, "Apps:" worker in auto mode.
- Explainer stays a snapshot of ed16c43. basecheck path unknown.
- Small fixes: burst.py notice says "test runs" but README says `claude -p` runs. The humanizer rule names a skill the harness does not install. cross-chat-lock R2 and lock.py still say the orchestrator waits.
- Link orphan specs save-flow, explain-changes and cost-optimizer in a later save.
- A usage hold's 5% reserve is gone after /unpause; fix only if it bites.
- Small route.py and project.py fixes and the hook limits: [Known limits](HARNESS.md#known-limits).
- Twelve older specs have an old Status: form, so a save that edits one is refused, as before this build; leaning give each a valid line when it is next touched.
