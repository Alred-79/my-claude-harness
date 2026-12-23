# Cross-chat edit lock

Status: Agreed 2026-12-20

Built 2026-12-20 (commits 6a243e0, ca61c6f; code harness/guard/lock.py). Release at SubagentStop and the background shell rule added 2026-12-21, then made to keep the hold when unsure (same day). Worktrees are not used by default: they add a merge step and the lock already prevents overwrites (agreed, 2026-12-20).

## Why
Two Claude Code chats editing the same repo (or ~/.claude) at once overwrite each other's unsaved work. The lock makes the second chat's edits wait instead.

## Requirements
- R1. The first edit claims the folder. A PreToolUse hook on Edit, Write, NotebookEdit, and on Bash commands that clearly write (git commit/add/checkout/reset/rm/mv/stash/merge/rebase/restore/switch/apply, redirects `>` `>>`, tee, sed -i, rm, mv, cp, mkdir, touch, and similar) finds the target's git repo root (walk up to `.git`, dir or file), or `~/.claude` for paths under it, and writes a lock file under `~/.claude/harness/` with the holder's session id, a task/description if cheaply available, and the time.
- R2. Another chat's edit there is refused (PreToolUse deny) with a message naming the holder, its task and since-when, and telling the worker to report back so its orchestrator waits, does other work, or asks the user.
- R3. Reading is never blocked. Paths outside a git repo or `~/.claude` (scratchpad, /tmp, other folders) are never locked.
- R4. Release has four ways. The holding chat's session ends (SessionEnd). Its main chat stops (main-chat Stop) with none of its subagents or background agents still running. Its main chat stopped earlier to wait, and the last running subagent now ends (SubagentStop). That frees every lock of the chat, also one a worker claimed after the Stop. It does not apply once the main chat has spawned again, or when the Stop saw a workflow or more background agents than the spawn log tracks, or a task list that is not a list. A spawn that never matched a SubagentStart (a fork, say) counts as running here until RUN_TTL. Or about 30 minutes pass with no edit by the holder, after which any later edit by anyone may take it over. Each edit by the holder refreshes the time. Any background task holds the lock except a shell, bash or monitor task, because only a chat edits through the hook. While any subagent of the holder is running, the lock is kept. Which hooks really fire must be verified.
- R5. Workers and orchestrators in the same chat share the claim. Verified from a real hook input how a subagent's session_id relates to the main chat's.
- R6. Queue jobs (cq, `claude -p`) are their own sessions: they are refused like any other chat and wait (their run ends without STATUS: DONE and is retried later). The report says so.
- R7. Escapes: deleting the lock file (the lock folder is itself never locked, so a chat can always delete it), and an env var that turns the hook off. Both documented in the refusal or docs/HARNESS.md.
- R8. Small: no output and no token cost except the refusal text. Fails open: any error in the hook allows the call. Main chat rules unchanged.
- R9. Not locked under ~/.claude: per-chat or per-project data the harness or Claude Code writes on its own behalf (`projects/` incl. memory, `plans/`, `todos/`, the guard's state/queue folders, the lock folder, backups/). Only the shared harness/config files are one lock.

## Accepted gaps
The owner's own edits (outside Claude Code) are not caught. Exotic shell writes (python -c, scripts that write, writes hidden in variables) are not caught.

## Done-check
Full guard suite passes (foreground) with new tests for R1-R9; two simulated sessions show claim, refusal, same-chat sharing, stale release, read-only allowed, out-of-repo allowed; installed live with backups in ~/.claude/backups/cross-chat-lock-2026-12-20/.

## How it behaves now
- The first edit from a chat claims the git repo root or `~/.claude`; another chat's edit there is refused with the holder named. Reads, /tmp, scratchpad, out-of-repo paths and per-chat `~/.claude` folders are never locked. Fails open.
- Released at SessionEnd, at the main chat's Stop when no subagent or background agent is running, when the last subagent ends after the main chat already stopped, or after 30 idle minutes. Any background task holds it except a shell, bash or monitor. When the hook is unsure every agent is done (a workflow, an agent with no spawn record, a fork whose start never matched), the hold stays until the next Stop or the idle release. A main chat that edits again after its Stop keeps the hold until its next Stop.
- Escape: `rm ~/.claude/harness/locks/*.json`, or `CLAUDE_EDIT_LOCK=off`. Queue jobs are refused and retried later.

## Open minors (leaning: fix the heredoc one later, accept the rest)
Quoted `<<` hides later lines; `cd` in parentheses; rsync option order; `touch -h`, `sed -i --expression=`, `chmod --reference`; `install -d` false refusal; `mv` out of a held repo allowed; a claim is made even when another hook refuses; letter-case duplicate locks.
A background task is taken for a shell, bash or monitor when its type contains one of those words anywhere, in any letter case, so another task type with such a word in its name would not hold the lock (2026-12-23).
A worker whose SubagentStop never arrives, or whose start never matched its spawn record, still counts as running for up to 1 hour. It cannot free the lock early, so the 30-minute idle release is the backstop. Two SubagentStops at the same moment for the last two workers can each see the other still running, which leaves the hold until the next Stop or the idle release. A Stop that never fires still leaves a hold until the idle release or SessionEnd.
A denied or resent Agent call leaves an unbound spawn that can hold the lock until the 30-minute idle release. A Stop with no background_tasks field and an agent older than RUN_TTL can free early. Both depend on real payloads that are not verified.

## Trial-week checks
See one real refusal and a SessionEnd release in live use. Also see a hold freed at the last SubagentStop after the main chat stopped (needs the SubagentStop hook in the live settings).
