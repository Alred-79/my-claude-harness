# State, 2026-12-28

Where the work stands; finished work is taken out.

## Progress
- specs/save-and-specs.md: R1 R2 R5 R12 built, reviewed 2026-12-28; R3 R4 R6 checked (2026-12-26) (2026-12-28 11:13)
- specs/save-cleanup.md: R1-R5 checked (2026-12-21); R3 changing in the save shrink (2026-12-24 18:56)

## Now
- Holistic build: built and reviewed 2026-12-28; push and live install are its last step.
- Trial week: real work from 2026-12-20, then cut what went unused.

## Next
1. Holistic build: use it for a week and note any everyday command the safety hook stops.
2. Count parallel launches after a week of real use.
3. Trial week: restart open chats to load new hooks. See a SessionEnd release, a self-wake after reset and real Stop and SubagentStop payloads.
4. Record on chat end: a SessionEnd hook starts one cheap worker that records clear decisions from that chat and queues unclear ones.

## Open
- User: may PROJECT.md reverse its save line?
- Re-auth context7 in /mcp.
- docs/STATE.md and specs are public but written for the owner; decide later.
- Gate choices in 1873147; leaning keep all three.
- engineering-worker into worker-sonnet waits for the trial week.
- Orchestrator vs plain Claude Code is unmeasured; leaning a 54-run test.
- Orchestrator start context is 9,998 of 10,000 characters; new rules need a matching cut.
- Untested: install with plugins, Linux, live hooks, usage-hold release, handoff token counts, "Apps:" worker in auto mode.
- Explainer stays a snapshot of ed16c43. basecheck path unknown.
- Small fixes: burst.py notice says "test runs" but README says `claude -p` runs. The humanizer rule names a skill the harness does not install. cross-chat-lock R2 and lock.py still say the orchestrator waits.
- Link orphan specs save-flow, explain-changes and cost-optimizer in a later save.
- A usage hold's 5% reserve is gone after /unpause; fix only if it bites.
- Small route.py and project.py fixes and the hook limits: [Known limits](HARNESS.md#known-limits).
- Twelve older specs have an old Status: form, so a save that edits one is refused, as before this build; leaning give each a valid line when it is next touched.
- /adr typed while a /save list waits fails and unseals the list; leaning draft it with --record.
