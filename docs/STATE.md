# State, 2026-12-21

Where the work stands; finished work is taken out.

## Progress
- specs/save-and-specs.md: R1-R6 built and checked, R2 rechecked after save cleanup (2026-12-21 23:16)
- specs/save-cleanup.md: R1-R5 built and checked (2026-12-21 23:16)
- specs/commission-lookups.md: R1-R3 built and checked (2026-12-21 22:15)
- specs/handoff-hook.md: R1-R6 built and checked (2026-12-21 22:15)
- specs/usage-hold.md: R1-R8 built and checked (2026-12-21 22:15)

## Now
- AgentView, /pause, medium effort for workers, the 95% usage hold, the handoff hook and the lookup rule are on main, but not pushed or installed.
- Trial week: the harness on real work from 2026-12-20, then cut what went unused.

## Next
1. Trial week: restart open chats so they load the lock. Still to see: a SessionEnd release and a wake-up after a reset. Watch the real Stop and SubagentStop hook payload shapes (`background_tasks`), still unverified.

## Open
- The usage hold's release is tested in unit tests only, not live after a real reset (2026-12-21).
- The handoff note's real token counts are not yet seen live (2026-12-21).
- Merging engineering-worker into worker-sonnet waits until after the trial week.
- Lock minors: leaning fix the heredoc one later, accept the rest; list in specs/cross-chat-lock.md.
- Stale round wording to fix; list in specs/checking-and-cost-rules.md (Open).
- Follow-up checking rounds for small jobs: main chat or an orchestrator? Leaning main chat.
- Does the orchestrator beat plain Claude Code? Unmeasured; leaning: a smaller 54-run test after the trial week.
- An app worker ("Apps:") in a real auto-mode chat has not been seen since the fix; leaning: check during the trial week.
- Pushing the local commits to GitHub waits for the owner's word.
- The guard's state files (project.py, route.py, install.py) use fixed `.tmp` names; leaning fix in a separate small change.
- ralph-loop and code-review plugins are off in the author's install (owner's call); the installer does not list them.
- The explainer (private) describes the ed16c43 snapshot. Out of date at HEAD: save shows a list first, no wrap-up on save turns, claude.ai Vercel blocked (start about 39.2k), orchestrator builds only from an Agreed spec. Rebuild it or keep it as a dated snapshot; leaning keep.
- context7 shows "Needs authentication"; the user must fix it in /mcp.
- Notes check flags orphan specs/save-flow.md, specs/explain-changes.md, specs/cost-optimizer.md; leaning link them from PROJECT.md or HARNESS.md in a later save.
