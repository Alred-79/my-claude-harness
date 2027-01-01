# State, 2027-01-01

Where the work stands; finished work is taken out.

## Progress
- specs/keep-awake.md: R1-R9 built and checked, live (cdbf699), push waits (2026-12-31 08:18)
- specs/save-and-specs.md: R1 R2 R5 R12 built; R2 R5 reviewed; R3 R4 R6 checked (2026-12-29)
- specs/save-cleanup.md: R1-R5 checked; R3 changing in the save shrink (2026-12-24 18:56)

## Now
- Hook fixes, routing change and lean pass live 2026-12-31; the push waits for the user.
- Two gaps in the `Opus: user` check are accepted (assumed): a later "no" may not cancel a yes, and a plain yes may read as no.
- Left out of release 2 (pushed, b5d0dd3): R25-R28, R24's main chat half, held job wakes, early slot frees, PowerShell.
- Temp install cleanup is live; first 24 hours it only logs, and the list deletes nothing.
- Saving final reports to a file is being built, not installed.
- Lid root helper built; does nothing until its install script is run ([spec](specs/keep-awake-lid.md)).

## Next
1. Read the hook code for cuts; split tests.py.
2. Release: use a week; note commands the safety hook stops.
3. Count parallel launches after a week.
4. Trial week (from 2026-12-20, then cut unused): restart chats; see a SessionEnd release, post-reset self-wake, real Stop payloads.
5. Review the next release's keep or drop table on 2027-02-28.

## Open
- `/agentview`: two rare silent agent drops, slow week view under load ([checks](specs/agentview.md)).
- User: may PROJECT.md reverse its save line?
- Repo copies for big builds? Leaning keep the lock; no copies per job till the user says.
- Re-auth context7 in /mcp.
- Public STATE.md and specs address the owner; decide later.
- Gate choices in 1873147; leaning keep all three.
- engineering-worker into worker-sonnet waits for the trial week.
- Orchestrator vs plain Claude Code is unmeasured; leaning a 54-run test.
- Main chat rules take 9,196 of 10,000 start context characters.
- Unchecked: the router may refuse main chat memory writes.
- Untested: plugin install, Linux, usage-hold release, handoff token counts, "Apps:" worker in auto mode.
- Explainer stays at ed16c43. basecheck path unknown.
- Small fixes: burst.py and README wording, a Humanizer rule, cross-chat-lock R2.
- Link orphan specs save-flow, explain-changes, cost-optimizer later.
- A usage hold's 5% reserve is gone after /unpause; fix if it bites.
- Small route.py and project.py fixes, hook limits: [Known limits](HARNESS.md#known-limits).
- Twelve specs have an old Status: form, so saves refuse edits; leaning fix when touched.
