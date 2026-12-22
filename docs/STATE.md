# State, 2026-12-21

Where the work stands; finished work is taken out.

## Progress
- specs/save-and-specs.md: R2 reopened (save cleanup), R1 R3-R6 checked (2026-12-21 23:07)
- specs/save-cleanup.md: R1-R5 built, fixing review findings (2026-12-21 23:07)
- specs/commission-lookups.md: R1-R3 built and checked (2026-12-21 22:15)
- specs/handoff-hook.md: R1-R6 built and checked (2026-12-21 22:15)
- specs/usage-hold.md: R1-R8 built and checked (2026-12-21 22:15)

## Now
- AgentView, /pause, the quick phrase, medium effort for workers, the 95% usage hold, the handoff hook, the lookup rule, parallel planning and the README are on main, not installed. Save cleanup is built and checked.
- Trial week: the harness on real work from 2026-12-20, then cut what went unused.

## Next
1. Check the README credits sentence ("Superpowers and ECC, and the Trail of Bits plugins"), then push main to GitHub after this save.
2. Wrap-up redesign (decided, not built): only while work runs or just finished, only what changed, no empty sections; keep the `Usage:` line as the hook writes it.
3. Count parallel launches after a week of real use.
4. Trial week: restart open chats so they load the lock. Still to see: a SessionEnd release and a wake-up after a reset. Watch the real Stop and SubagentStop hook payload shapes (`background_tasks`), still unverified.

## Open
- The usage hold's release is tested in unit tests only, not live after a real reset (2026-12-21).
- The handoff note's real token counts are not yet seen live (2026-12-21).
- Merging engineering-worker into worker-sonnet waits for the trial week.
- Lock minors: list in specs/cross-chat-lock.md; leaning accept.
- Follow-up checking rounds for small jobs: leaning main chat.
- Does the orchestrator beat plain Claude Code? Unmeasured; leaning a 54-run test after the trial week.
- An "Apps:" worker in a real auto-mode chat is unseen since the fix; leaning check in the trial week.
- The orchestrator's start context is close to the 10,000 character cap; any rules addition needs a matching cut.
- Fixed `.tmp` names remain in project.py:221, route.py:100, install.py:71-92; leaning a small fix.
- After /unpause of a usage hold the 5% reserve is gone; leaning fix only if it bites.
- context7 shows "Needs authentication"; fix in /mcp.
- Notes check flags orphan specs/save-flow.md, specs/explain-changes.md, specs/cost-optimizer.md; leaning link them in a later save.
