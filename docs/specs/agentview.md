# Spec: /agentview

Status: Agreed (agreed by the user 2026-12-20). The screen was redesigned on 2026-12-29, with time left and held jobs. Built and merged to main. The "Used most" section (R8 to R14) was asked for by the user on 2026-12-30, and its layout details are assumed. Decision notes: [AgentView and /pause notes](../notes/agentview.md).

## Why
The user waits on many agents across several chats and cannot see which are orchestrators, what is wasting tokens, or how much longer each will take. `/agentview` is one screen for all of that.

## Not included
- Stopping or changing agents. The screen only reads.
- Any model call. The command is a script.
- History beyond the current limit window. Past runs are used only for the time left, and "Used most" reads no further back than the weekly window.

## Must hold
- Free (no model call, no probe).
- Works when every limit is full, and in the main chat, whose tools are limited.
- Read-only: it changes no file and no state.

## The screen

Top to bottom. A part with nothing to show is left out.

1. Pause lines, when a pause is on.
2. The first line: the 5 hour percent with its reset, the weekly percent and `all n/36`, the count and limit across all chats. A missing or old reading shows `?`.
3. When `/override` is on, one line that names the chats it could not wake.
4. `Warnings` (R2 to R5 and R15).
5. The agent rows. Exactly `all n` of them.
6. `Paused, not counted`: agents a pause holds that the limits no longer count.
7. At most 3 suggestions, `Cut:` or `Cheaper:` (R6).
8. `Ended, needs a next step (not counted above)`: orchestrators of the last 24 hours whose last report lines ask the user something or wait for their yes. A row goes once the user writes in that chat.
9. `Held by a limit, not sent`: the jobs of all chats that a limit on agents at once refused and nobody has sent again, no older than a day. Each row has its chat, `held-<n>`, age and description. A line of a message that starts with `drop held-<n>` drops one. A broken notes file shows nothing.
10. `Overlaps`.
11. `Used most` (R8 to R14). Everything above it stays as it was.

```
5h 42% (resets 18:40)  week 61%  all 4/36

agent                                  model    tok   run  state          left
shop#4f1a  orchestrators 1/8  agents 1/10
  orchestrator  Checkout rebuild       opus    210k   38m  waiting on 2   ~30m-1h40 left, 2/5 steps
    worker      Cart totals            sonnet   64k   12m  idle 1m        4-19m left
    reviewer    Audit tax rounding     sonnet   31k    6m  idle 0m        2-9m left
background
  background    claude -p, pid 48213   ?          ?    4m                 no estimate

Held by a limit, not sent
  blog#9c02         held-3     12m  Fix broken feed links
  `drop held-<n>` at the start of a line of a message drops one.
```

## Rows

- Rows are built from the records the limits count. An agent silent for over an hour leaves both. One that was interrupted or died on the usage limit is neither counted nor shown. Background runs (`claude -p`) are counted and have no tokens or state.
- Rows are grouped by chat. A chat heading gives `orchestrators n/8` and `agents n/10` (limits as of 2026-12-30). Each agent stands indented under the one that started it. An agent whose parent has no row stands at the top, marked `parent?`.
- Each row starts with its type: `save`, `orchestrator`, `reviewer`, `worker`, else the stored type.
- A row gives model, tokens, run time and one state: `starting`, `waiting on N` or `idle Nm`. Then time left.
- No line of a row is over 100 columns. A cut shows `~`. A long `left` takes the spare room of the state column.

## Time left

Past runs are finished runs with the same stored `agentType`, the newest 100 of the last 14 days. Runs of temp folder projects are left out. The shown name and the model are not looked at. First match wins.

| When | The row shows |
|---|---|
| fewer than 10 past runs | `no estimate` |
| it has run longer than 90% of them | `longer than usual` |
| fewer than 10 past runs took longer | `no estimate` |
| else | the middle half of what was left in those longer runs, `4-19m left` |

An orchestrator's range starts with `~`, as it is rough. Its plan steps follow, `2/5 steps`, when it has a plan file. A starting row and a background run show `no estimate`. A paused row shows nothing. A range misses about half the time.

## Used most

The user's ask (2026-12-30): say what things, orchestrators and subagents used most of the limits, finished and idle ones too, and how much. The details below are assumed.

```
Used most this 5 hour window (23% used)
Estimates from tokens weighted by model price. Share of what this machine used.

running now
  share  tokens  model   what
    41%    9.8M  opus    orchestrator  Checkout rebuild
    18%    4.1M  sonnet    worker      Cart totals
    12%    6.0M  opus    main chat     shop#4f1a

finished, stopped or idle
  share  tokens  model   what                              ago
    22%    5.2M  sonnet  orchestrator  Fix the feed         48m

    25%    7.4M          everything not listed
```

- `/agentview week` shows the same for the weekly window. Nothing above the section changes.
- The window starts 5 hours, or 7 days, before the reset time of the cached reading. A reading with a percent but no reset time keeps the percent, covers the last 5 hours or 7 days and says the reset time is unknown. With no usable reading the section shows `?` and says so.
- Agents with no saved transcript are named apart from damaged files, as not counted.
- The skill fallback takes no argument, so `week` works only as a typed command.
- A row is one agent that the main chat started, together with every agent under it at any depth. A main chat is its own row and counts only its own messages. A handoff chain is separate rows.
- Its costliest agents stand indented under it, at most 3 and only those with 1% or more. Their numbers are part of its number.
- An indented agent stands in the part that fits its own state. One that ended under a row that is still running is listed in the second part, under a line that names that row and says it is counted above.
- At most 10 top level rows across both parts. Indented ones come on top of those. The last line holds everything not listed.
- Share is of the weighted total on this machine, so the top level rows and the last line add up to 100%. Indented rows are not added again.
- Tokens are input, cache write, cache read and output together, so they run higher than the `tok` column above.
- A row is under `running now` while it or an agent under it wrote its transcript in the last 10 minutes and has not finished or been stopped. Else it is in the second part with how long ago it last wrote.
- Prices are one small dated table in the script. A model not in it gets the price of its family, else a stated fallback.
- Only task descriptions, chat folder names, model names and numbers are shown. Never message text.

## Slow burn

Added 2026-12-31. The details are assumed. A chat can spend a little at a time for many hours and never trip the burst guard. This warning is for that chat. The code is `guard/slowburn.py`. It reads transcripts and calls no model.

A stretch starts at the last time you were there. That is a message you typed, a question you answered, a plan you approved or a call you refused with a reason. A chat is flagged when its stretch has run 2 hours and one of these holds.

| Condition | Constant |
|---|---|
| it has spent 50M cost units, about $50 at list price | `SPENT` |
| it is on course to spend 200M | `PROJECTED` |
| it has started 50 agents | `MANY` |

- A cost unit is a token weighted by the model's list price. Spending counts the main chat and its agents.
- "On course" takes the rate of the last 30 minutes forward to the weekly reset. It never goes more than 4 hours ahead.
- A finished chat is not flagged. Finished means no agent of it is running and no timestamped row was written for 20 minutes.
- The warning is one line under `Warnings`. It starts with `!` and the chat's name. Then comes `Unattended` and how long. It gives the share of the week the stretch used, written as `about`, `under 1%` or `over 100%`. It gives tokens instead when no share can be worked out. A share needs a weekly reading from the last hour. The line also gives the agents started. Where it applies it says what the chat is on course for.
- The main chat also gets one note per stretch after a tool call. The note gives the time, tokens and agents. It asks the chat to check that the work still serves the last ask. The hook looks at a chat at most every 5 minutes. Subagents, headless runs and queued runs get no note.

The numbers were picked by replaying 7 days of one user's local logs. A rerun at 6f8c839 had 52 chats and 417 stretches. It flagged 8 stretches in 4 chats. That is about 1.1 chat notes a day and at most 3. Without the on course rule or the many agents rule it flagged the same 8.

| Condition | Stretches flagged |
|---|---|
| long and spent | 8 |
| on course | 4 |
| many agents | 8 |

On course and many agents flagged nothing that spending had not. A minimum length of 1 hour or 1.5 hours flags 8. A minimum of 3 hours flags 7. A spend line of 40M flags 10. A projected line of 150M or 250M flags 8. So does an agent line of 40 or 60. No run was labelled healthy or wasteful, so false alarms are not measured.

Timing is the median of 9 alternating runs. With nothing flagged `/agentview` took 0.85s before this and 0.94s after. A flagged screen took 2.04s because it reads the week's transcripts. That one was measured before the check began reading transcripts from the end.

Known gaps are listed here.
- Headless chats are left out.
- A share is of this machine's spending only. It was checked against only one weekly reading.
- The chat note gives tokens and no share.
- A stretch older than the weekly window shows tokens.
- The rate is projected at most 4 hours ahead.

## Requirements
- R1. WHEN the user runs /agentview THEN it shows every running agent in every chat as the rows above.
- R2. WHEN an agent has had no activity for 10 min THEN warn idle.
- R3. WHEN an agent has waited over 5 min on a slot or a permission prompt THEN warn blocked.
- R4. WHEN an agent repeats the same command, file edit or failing test 3+ times with nothing changing between THEN warn circles.
- R5. WHEN an agent expected to change files has used over 100k tokens with no file changed, no Bash command that is more than a plain read, and no report THEN warn no real work. A plain read is cat, head, tail, less, grep, rg, ls, find (without -exec or -delete), wc, pwd, echo, or git status, log, diff or show, alone, chained or piped, with no redirect; any other Bash command counts as work. Read-only kinds are exempt: review-worker, research-worker, web-researcher, Explore, security-worker, claude-code-guide, and any agent whose description starts "Review" or "Research". (Recheck needed: the R5 check result predates this exemption.)
- R6. WHEN an Opus agent that is not one of the read-only kinds listed under R5 is mostly reading (Opus reviewers are deliberate policy), or the full test suite has run more than 3 times, or the agent's chat is closed THEN suggest a cheaper model or a cut. (Recheck needed: the R6 check result predates this exemption.)
- R7. WHEN nothing is wrong THEN no warnings section appears.
- R8. WHEN an agent has ended, stopped or gone idle and used tokens in this window THEN it is still listed until the window resets, in the second part. Past the top rows it is in the last line.
- R9. WHEN an orchestrator is listed THEN its share includes its descendants and nothing is counted twice, across parent and child rows or in the last line. A handoff chain is separate rows.
- R10. WHEN one API message appears on several transcript lines THEN its tokens count once. Input, cache write, cache read and output are weighted apart by the model's current public prices, from one small dated table. An unknown model gets a fallback and never stops the screen.
- R11. WHEN a window starts partway through an agent's life THEN only tokens inside the window count.
- R12. WHEN a transcript folder or file is missing, cannot be read, is half written or is damaged THEN the screen still prints and says in one short line what it could not read, such as how many agents are left out. No agent drops from the shares without that line. (Changed 2026-12-30: folders and files that cannot be read.)
- R13. WHEN it runs on this machine's real transcripts THEN the section adds under 2 seconds. Old files are skipped by change time.
- R14. WHEN the section is added THEN the screen above it stays as before.
- R15. (assumed, 2026-12-31) WHEN a stretch has run long and has spent a lot, is on course to or has started many agents THEN /agentview shows one warning on the chat. It claims no intent.
- R16. (assumed, 2026-12-31) WHEN a chat is attended or finished, or its run is short, THEN no warning.
- R17. (assumed, 2026-12-31) Only the user being there starts a stretch. That is a typed message, even one typed while the model works. It is also an answered question, an approved plan or a refusal with feedback. A question that timed out does not count. Nothing else does. This includes task notifications, hook feedback, cross session messages, `Tool loaded.` turns, cq follow-ups, hand-backs, compaction summaries and command output.
- R18. (assumed, 2026-12-31) WHEN a main chat crosses the line THEN it gets one note once per stretch. It never stops, pauses or refuses.
- R19. (assumed, 2026-12-31) No model call. The screen stays about as fast as before. A broken or missing transcript breaks nothing. A share of a limit reads `about`, `under 1%` or `over 100%`, or is left out.

## How it reaches the user
Chosen: the `UserPromptSubmit` hook in `route.py` sees the typed `/agentview`, runs the script and answers `decision: block` with the screen as `reason`, under a first line `Your /agentview screen:` and with `suppressOriginalPrompt` set (2026-12-31: Claude Code shows a block as a hook blocking the prompt, which read as a failure; the line claims no success, since a part of the screen may not have been read). The prompt never reaches the model, so there is no model call and no tool call, and the main chat's Bash limit is untouched. A skill `agentview` makes the command exist and is the fallback: its `` !`...` `` shell injection runs the same script when the skill loads (the docs say PreToolUse hooks do not fire for it), and the chat prints the output as is.
Rejected: adding the script to the guard's allow-list (weakens the main-chat limit); skill injection alone (needs a model turn to show the output).

## Accepted gaps
- Heuristics, not facts. Tokens are input, cache-creation and output tokens (cache reads excluded). A "report" is a SendMessage, a delegated Agent call or a final text turn. "Chat closed" means the chat's transcript has been quiet for 30 min and the agent for 10 min.
- A spawn that never started (denied) stops counting after 300 s, as in route.py (START_GRACE), but still shows as blocked until 15 min.
- An agent waiting on a child that is still running is never warned idle; the child's own quiet time is what counts.
- Agents started inside a Workflow are not in the guard's spawn log, so they are not shown.

## Done-check
Tests for each requirement in `harness/guard/test_agentview*.py` (classes AgentView, AgentViewTasks and the Used most tests); the full guard suite passes; a live run against the real logs prints the screen and its rows match `all n`.

## Check results
Scenarios and checks ran at commit 678a4f5 unless a line says otherwise, on made up data with `python3 harness/guard/agentview.py`. The full suite (1388 tests) passed at 9e648e7 in a clean clone outside `/tmp`.
- R8: passed 2026-12-30, scenario 1, `agentview.py`, printed `30%    600k  sonnet  worker  Quiet job thirty min  30m`; `test_r8_*`.
- R9: passed 2026-12-30, scenario 2, `agentview.py`, printed `67%    6.5M  opus  orchestrator  First orchestrator`, and the top rows with the last line added to 100; `test_r9_*`. One real row added up another way at dde5d18: screen 17.4M, separate count 17,383,566.
- R10: passed 2026-12-30, scenario 3, `agentview.py`, printed `No listed price for zeta-9, counted as opus-5-6.`; `test_r10_*`.
- R11: passed 2026-12-30, scenario 4, `agentview.py`, printed `100%    1.0M  Straddling agent`; `test_r11_*`.
- R12: passed 2026-12-30 at 9e648e7 for a missing folder, an unreadable folder and an unreadable agent file. `agentview.py` printed `Could not read: the projects folder (missing), so no chat or agent is counted.`, `Could not read: 1 folder (any chats or agents in it left out).` and `Could not read: 1 transcript.`; `test_r12_*`. Two rarer cases, both older, still drop an agent with no line: a chat folder that links to a gone target, and a usage line with a bad or missing time.
- R13: passed 2026-12-30 at 9e648e7, the section timed on the real transcripts at load 3 to 7: 0.10 to 0.17 s for 5 hours, 1.18 to 1.91 s for the week. Runs at load 10 and at load 20 to 45 took 2.0 to 2.5 s for the week, over the limit. No test times the limit.
- R14: passed 2026-12-30, scenario 7, `agentview.py` and `agentview.py week` against 7c5bcf3, printed `above identical: True`; `test_r14_*`.
- R15: passed 2026-12-31 at 6f8c839, scenario 1, `agentview.py`, printed `! widgets#aaaa  Unattended 4h: about 20% of the week, 3 agents started since your last message, on course for over 100% in the next 4h`; `test_r15_*`.
- R16: passed 2026-12-31 at 6f8c839, scenarios 1 and 2, `agentview.py`, no line for the attended chat or the finished one; `test_r16_*`.
- R17: passed 2026-12-31 at 6f8c839, scenario 3, `agentview.py`, the line stayed after each of 11 made up turns nobody typed and printed `typed while working -> lines []`; `test_r17_*`.
- R18: passed 2026-12-31 at 6f8c839, scenario 4, the PostToolUse hook in `guard.py`, printed `notes per call [True, False, True, False] deny/block keys present False`; `test_r18_*`.
- R19: passed 2026-12-31 at 6f8c839, scenario 5, `agentview.py` and the hook on broken input, exit 0 and printed `screen wrote: []`; `test_r19_*`. No test times the screen. Alternating runs at be77c3f gave a median of 0.85s before the change and 0.94s after with nothing flagged.
