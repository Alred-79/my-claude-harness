# State, 2026-12-22

Where the work stands; finished work is taken out.

## Progress
- specs/save-and-specs.md: R2 reopened (save cleanup), R1 R3-R6 checked (2026-12-21 23:07)
- specs/save-cleanup.md: R1-R5 built, fixing review findings (2026-12-21 23:07)
- specs/commission-lookups.md: R1-R3 built and checked (2026-12-21 22:15)
- specs/handoff-hook.md: R1-R6 built and checked (2026-12-21 22:15)
- specs/usage-hold.md: R1-R8 built and checked (2026-12-21 22:15)

## Now
- Main pushed through 290ae67 (gate fix, wrap-up redesign, approval fixes) and installed. Save cleanup built and checked.
- Trial week: the harness on real work from 2026-12-20, then cut what went unused.

## Next
1. Count parallel launches after a week of real use.
2. Trial week: restart open chats so they load the lock and drop old hooks (superpowers text came from chats opened before 2026-12-20). Still to see: a SessionEnd release, a wake-up after a reset, real Stop and SubagentStop payload shapes (`background_tasks`).

## Open
- Gate choices in 1873147 (list item 2); leaning keep all three.
- The usage hold's release is tested in unit tests only, not live after a real reset (2026-12-21).
- The handoff note's real token counts are not yet seen live (2026-12-21).
- Merging engineering-worker into worker-sonnet waits for the trial week.
- Lock minors: list in specs/cross-chat-lock.md; leaning accept.
- Follow-up checking rounds for small jobs: leaning main chat.
- Does the orchestrator beat plain Claude Code? Unmeasured; leaning a 54-run test after the trial week.
- An "Apps:" worker in a real auto-mode chat is unseen since the fix; leaning check in the trial week.
- The orchestrator's start context is 9,997 of its 10,000 character cap; any rules addition needs a matching cut.
- Fixed `.tmp` names remain in project.py:221, route.py:100, install.py:71-92; leaning a small fix.
- After /unpause of a usage hold the 5% reserve is gone; leaning fix only if it bites.
- context7 shows "Needs authentication"; fix in /mcp.
- Notes check flags orphan specs/save-flow.md, specs/explain-changes.md, specs/cost-optimizer.md; leaning link them in a later save.
