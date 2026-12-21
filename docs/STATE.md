# State, 2026-12-21

Where the work stands; finished work is taken out.

## Now
- Explainer update running (main-chat tool ban, save mechanic, more features); link in PROJECT.md.
- save-specs has the save/specs rework and speed rules committed (latest 94e5c63, 272 tests pass). Not merged or installed.
- Trial week: the harness on real work from 2026-12-20, then cut what went unused.
- AgentView building on branch `agentview`; one review follows, then a local commit (no push or install).

## Next
1. The user signs in to Vercel (`claude --agent vercel-worker`, then `/mcp`); then a background-reuse test, then block claude.ai Vercel (about 8.6k more), per specs/checking-and-cost-rules.md.
2. Merge save-specs (needs the user's yes; conflicts in docs/ACCURACY.md, docs/HARNESS.md, docs/PROJECT.md and harness/rules/main.md), then install (needs the user's yes).
3. Trial week: restart open chats so they load the lock; see one real lock refusal, a SessionEnd release and a wake-up after a reset.

## Open
- Merging engineering-worker into worker-sonnet waits until after the trial week.
- Map run numbers (52 min/15 agents/6 Opus vs 22 min/9 agents/0 Opus) into notes and explainer? Owner's yes needed.
- Lock minors: leaning fix the heredoc one later, accept the rest; list in specs/cross-chat-lock.md.
- Stale round wording to fix; list in specs/checking-and-cost-rules.md (Open).
- Follow-up checking rounds for small jobs: main chat or an orchestrator? Leaning main chat.
- Does the orchestrator beat plain Claude Code? Unmeasured; leaning: a smaller 54-run test after the trial week.
- An app worker ("Apps:") starting in a real auto-mode chat has not been seen since the fix; leaning: check during the trial week.
- When to push the local commits to GitHub; leaning only on the owner's word.
- The guard's state files (project.py, route.py, install.py) still use fixed `.tmp` names, the pattern just fixed in the notes writer; leaning fix in a separate small change.
- Speed research and a check of github.com/anthropics/rattle are running.
- ralph-loop and code-review plugins: turned off in the author's install (2026-12-21, owner's call); the installer does not list them, so a new install starts without them.
- Raise the 10,000-character hook limit so Apps: briefs can carry the file-skill pointer? Leaning: leave it.
- frontend-worker, security-worker and review-worker library pointers don't say paths are relative to the skill folder; leaning: a small fix later.
