# State, 2026-12-20

Where the work stands; finished work is taken out.

## Now
- Explainer update running (main-chat tool ban, save mechanic, more features); link in PROJECT.md.
- The save/specs rework, no wrap-up on save turns, a safe temp-file write in the notes writer, and the speed rules are all committed on `save-specs` (latest 94e5c63, 272 tests pass). Not merged or installed.
- Trial week: the harness on real work from 2026-12-20, then cut what went unused.
- AgentView building on branch `agentview`; one review follows, then a local commit (no push or install).
- Skill-bearing plugins are off and their skills copied to `harness/skill-library/` for workers to read by path; the claude.ai synced skills too (plan: plan-plugin-skills-out.md). Built, one check pending.

## Next
1. The user signs in to vercel with /mcp; then test vercel-worker read-only and block claude.ai Vercel (specs/checking-and-cost-rules.md).
2. Merge save-specs (needs the user's yes; conflicts in docs/ACCURACY.md, docs/HARNESS.md, docs/PROJECT.md and harness/rules/main.md), then install (needs the user's yes).
3. Trial week: restart open chats so they load the lock; see one real lock refusal, a SessionEnd release and a wake-up after a reset.

## Open
- Merging engineering-worker into worker-sonnet waits until after the trial week.
- Add the map run's numbers (52 min, 15 agents, 6 Opus this morning vs 22 min, 9 agents, 0 Opus this evening) to the notes and explainer? Waiting for the owner's yes.
- Lock minors: leaning fix the heredoc one later, accept the rest; list in specs/cross-chat-lock.md.
- Stale round wording to fix (HARNESS.md:49, ACCURACY.md:120-121, flow-*.svg, routing.md; orchestrator hook at 9,986/10,000 chars); see specs/checking-and-cost-rules.md.
- Whether follow-up checking rounds for small jobs run in the main chat or an orchestrator; leaning main chat.
- Does the orchestrator beat plain Claude Code? Unmeasured; leaning towards a smaller version of the 54-run test after the trial week.
- An app worker ("Apps:") starting in a real auto-mode chat has not been seen since the fix; leaning: check during the trial week.
- When to push the local commits to GitHub; leaning only on the owner's word.
- The guard's own state files (project.py, route.py, install.py) still use fixed `.tmp` names, the pattern just fixed in the notes writer; leaning fix in a separate small change.
- Speed research (cutting time spent waiting on agents) and a check of github.com/anthropics/rattle were requested; both are running now.
