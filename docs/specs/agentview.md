# Spec: /agentview

Status: Agreed (agreed by the user 2026-12-20). Built and merged to main, not pushed or installed. Decision notes: [AgentView and /pause notes](../notes/agentview.md).

## Why
The user waits on agents a lot and cannot see what is using the slots, what is wasting tokens, or when work will finish. `/agentview` is one small screen for all of that, across every chat.

## Not included
- Stopping or changing agents. The screen only reads.
- Any model call. The command is a script.
- History over past days. Past runs are used only for the median duration behind a finish estimate.

## Must hold
- Instant (under 1 s) and free (no model call, no probe).
- Works when all 20 slots are full, and in the main chat, whose tools are limited.
- Read-only: it changes no file and no state.

## Requirements
- R1. WHEN the user runs /agentview THEN it shows in under 1 s every running agent in every chat: chat, task, model, minutes running, tokens, and an estimated finish time or "?". Orchestrators estimate from plan steps done/total; workers from the median duration of similar past runs.
- R2. WHEN an agent has had no activity for 10 min THEN warn idle.
- R3. WHEN an agent has waited over 5 min on a slot or a permission prompt THEN warn blocked.
- R4. WHEN an agent repeats the same command, file edit or failing test 3+ times with nothing changing between THEN warn circles.
- R5. WHEN an agent expected to change files has used over 100k tokens with no file changed, no Bash command that is more than a plain read, and no report THEN warn no real work. A plain read is cat, head, tail, less, grep, rg, ls, find (without -exec or -delete), wc, pwd, echo, or git status, log, diff or show, alone, chained or piped, with no redirect; any other Bash command counts as work. Read-only kinds are exempt: review-worker, research-worker, web-researcher, Explore, adversarial-verifier, security-worker, claude-code-guide, and any agent whose description starts "Review" or "Research". (Recheck needed: the R5 check result predates this exemption.)
- R6. WHEN an Opus agent that is not one of the read-only kinds listed under R5 is mostly reading (Opus reviewers are deliberate policy), or the full test suite has run more than 3 times, or the agent's chat is closed THEN suggest a cheaper model or a cut. (Recheck needed: the R6 check result predates this exemption.)
- R7. WHEN nothing is wrong THEN no warnings section appears.

## Output shape
A usage line with slots used, then warnings (only if any), then one row per agent, then at most 3 suggestions (`Cut:`, `Cheaper:`). Small.

## How it reaches the user
Chosen: the `UserPromptSubmit` hook in `route.py` sees the typed `/agentview`, runs the script and answers `decision: block` with the screen as `reason`. The prompt never reaches the model, so there is no model call and no tool call, and the main chat's Bash limit is untouched. A skill `agentview` makes the command exist and is the fallback: its `` !`...` `` shell injection runs the same script when the skill loads (the docs say PreToolUse hooks do not fire for it), and the chat prints the output as is.
Rejected: adding the script to the guard's allow-list (weakens the main-chat limit); skill injection alone (needs a model turn to show the output).

## Accepted gaps
- Heuristics, not facts. Tokens are input, cache-creation and output tokens (cache reads excluded). A "report" is a SendMessage, a delegated Agent call or a final text turn. "Chat closed" means the chat's transcript has been quiet for 30 min and the agent for 10 min.
- A spawn that never started (denied) stops counting toward the slots after 300 s, as in route.py (START_GRACE), but still shows as blocked until 15 min.
- An agent waiting on a child that is still running is never warned idle; the child's own quiet time is what counts.
- Headless `claude -p` runs count toward the slots and get a row, but have no tokens or estimate.
- Agents started inside a Workflow are not in the guard's spawn log, so they are not shown.

## Done-check
One test per requirement in `harness/guard/tests.py` (class AgentView); full guard suite passes; a live run against the real logs prints the screen in under 1 s.
