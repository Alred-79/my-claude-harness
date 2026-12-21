# Spec: /pause and /unpause

Status: Agreed (agreed by the user 2026-12-21). Built on branch `agentview`, local, not installed.

## Why
The user sometimes needs every agent to stop at once, in every chat, without losing what they have done: to look at what is running, to save usage, or to step away. Stopping each agent by hand loses its context, and Claude Code has no command that holds them all.

## Not included
- Pausing a tool call that is already running (a long test run, a web fetch) or a model reply that is already being written. "Instant" means at each agent's next tool call: an agent is held when it next calls a tool, so one that is mid-reply or mid-command finishes that step first.
- Holding a main chat. The user is talking to it, so it stays free.
- Pausing headless `claude -p` processes as processes. Their subagents are held like any other; the run's own main thread is a main chat.
- Any model call. Both commands are answered by a script.

## Must hold
- `/resume` (alias `/continue`) is a built-in Claude Code command, so the second command is `/unpause`. Neither `/pause` nor `/unpause` is built in (checked against code.claude.com/docs/en/commands, 2026-12-21).
- Cheap while held: a held agent's hook sleeps 2 s between reads of the flag file, never a busy loop.
- Fails open: a broken pause never holds anything.

## Requirements
- R1. WHEN the user types `/pause` THEN a pause flag is set with no model call (the same `route.py` UserPromptSubmit block as `/agentview`), and the reply says "Paused N agents in M chats. Type /unpause in any chat that's free, or run `python3 ~/.claude/harness/guard/pause.py --unpause` in a terminal. A chat waiting on a paused agent can't take /unpause until you press Esc."
- R2. WHEN paused THEN every subagent in every chat waits at its next tool call, keeping its context, and main chats are never held.
- R3. WHEN paused THEN no new agent starts, from any chat including the main one. The spawn is refused with a message saying the harness is paused and naming /unpause.
- R4. WHEN the user types `/unpause` THEN the flag clears, held agents continue, and the reply says "Resumed N agents in M chats (paused X min)."
- R5. WHEN paused THEN /agentview shows PAUSED at the top.
- R6. WHEN paused for up to 24 h THEN held agents neither time out nor fail. The hook's timeout is set to fit.
- R7. WHEN the flag file is missing, unreadable or corrupt, or the pause code crashes, THEN nothing is held (fail open), and normal prompts and tools behave exactly as before.
- R8. WHEN an agent (a tool call with an `agent_id`) runs `pause.py` with `--pause` or `--unpause`, imports it, or writes or names `hold.json` (Bash, Write, Edit, MultiEdit, NotebookEdit and other tools aimed at it), THEN the router refuses the call, so a prompt-injected agent cannot pause or unpause every chat. Only the typed commands (prompts, not tool calls), the skills' `!` injection and a terminal can set or clear the flag.

## How it works
- The flag is `harness/guard/state/hold.json`, holding `{"since": <epoch>}`. One file for every chat on the machine. It is not `paused.json`: `burst.py` keeps the headless runs it stopped in that file and deletes it when it resumes them.
- `/pause` and `/unpause` are caught in `route.py`'s UserPromptSubmit hook and answered with `decision: block`, so the prompt never reaches the model. Two skills, `pause` and `unpause`, make the commands exist; each is the fallback, running the same script by shell injection, like `agentview`.
- `guard/pause.py` is its own PreToolUse hook on every tool, with a timeout of 90,000 s (25 h). The hooks docs (code.claude.com/docs/en/hooks, Timeouts, checked 2026-12-21) give a 600 s default and state no maximum, and a timed-out PreToolUse hook does not block the call, so a hook that ran out would fail open. In a subagent (the hook input has an `agent_id`) it waits while the flag holds, reading it every 2 s, and then lets the call go on. In a main chat it returns at once. It is a separate hook so that the router keeps its 15 s timeout.
- R3: `route.py` refuses an Agent, Task or Workflow call from a main chat while paused, before the spawn is counted. A subagent's spawn is a tool call like any other, so it is held (R2) and starts after `/unpause`, counted against the caps as usual. Holding it, rather than refusing it, keeps the subagent from trying the work another way.
- N and M count the subagents the router has running (bound to a started child, not stopped), and their chats.
- The pause lapses after 24 h: the flag is then ignored, held agents carry on, and the next `/unpause` clears it. So no hold reaches the hook's timeout.
- On `/unpause` the router's spawn records are moved forward by the time spent paused (before the flag is removed, so a SubagentStart arriving meanwhile still sees the pause; the flag is removed even if the move fails), so a long pause does not make running agents look an hour old: they keep their slots and their place in `/agentview`. While paused, the spawn logs drop no running entry for age.
- While paused, `/agentview` gives no idle or blocked warning: every held agent would trip one.

## Accepted gaps
- A subagent mid-way through a long tool call is held only when that call ends and it calls the next one. A subagent writing its final reply finishes and reports.
- While paused for over an hour, a subagent's held spawn is checked against the running-at-once cap as if older children had stopped; the records are put right at `/unpause`.
- The cross-chat edit lock frees after 30 min without an edit, so a pause longer than that can let another chat take a held agent's lock. Main chats do not edit, and other chats' agents are held too, so this needs a main chat started with `CLAUDE_MAIN_TOOLS=all`.
- Nothing stops a program from writing or deleting the flag file. Agents are held while it is set, so only a main chat with all tools could clear it. The refusal in R8 stops the shortcuts (the script, the file by name), not a program written to get around it.
- A chat whose turn is waiting on a held foreground subagent cannot take a typed `/unpause`: Claude Code holds a command typed during a turn until the turn ends. The user presses Esc in that chat, types `/unpause` in a chat that is free, or runs `python3 ~/.claude/harness/guard/pause.py --unpause` in a terminal (no hook is in front of a terminal). The `/pause` reply says so.
- A 24 h hold was not run live. A hold of 196 s was (below).

## Live check (2026-12-21)
Before building: a project-level PreToolUse hook that loops while a flag file exists (2 s sleeps, timeout 600 s), and `claude -p --model haiku --setting-sources project` asked to start a project subagent that runs `date +%s > out.txt`, then appends a line and reads the file. The subagent's first Bash call was held 196 s; after the flag was removed it ran (the file's timestamp is the release time, not the call time), made its next call, and reported the file correctly. The run ended `success`.

## Done-check
One test per requirement plus the fail-open cases in `harness/guard/tests.py`: class Pause for R1 to R4, R6 and R7, class AgentView for R5, and class Installer for the hook and its timeout. The full guard suite passes.
