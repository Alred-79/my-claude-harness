# Spec: keep the Mac awake only while harness jobs need it

Status: Agreed 2026-12-30

The owner said yes to the plan with the lid open. Details marked `assumed` were chosen at build time.

## Why
Claude Code holds the Mac awake only while a turn is active. Background agents, background test runs and queued jobs can still be working after that, and an idle Mac sleeps under them.

## Not included
- A closed lid. `caffeinate -i` does not hold against it. On 2026-12-30 the owner kept the lid open, so a closed lid was left out. On 2027-01-01 the owner asked for it to work with the lid closed. A root helper for that is built and does nothing until its install script is run. See [keep-awake-lid.md](keep-awake-lid.md). (you, 2027-01-01)
- The screen. It may always turn off.
- Command jobs of `cq run`. They keep their own `caffeinate -is` while the command runs.
- A chat that is idle or waiting on the user.
- A workflow or teammate task started in a turn that the user interrupts, until a later `Stop` lists it. `Interrupt` lists no tasks.

## How it works
One script, `harness/guard/awake.py`, asks whether any job is live in any chat. If one is, it holds the Mac with `caffeinate -i -t 600`. It runs from async `UserPromptSubmit`, `Stop`, `StopFailure` and `SubagentStart` hooks, from an `Interrupt` hook (Claude Code 2.1.335 or later, which ignores `async` there) and from `cq tick`. It adds no launchd job, daemon or dependency.

A second small script, `harness/guard/awake_tool.py`, runs from async `PostToolUse` and `PostToolUseFailure` hooks, so after every tool call. If a hold younger than two minutes is there, it ends at once. If not, it lets `awake.py` look. While the Mac may not be held (a low battery, for example) such looks start at least 10 seconds apart, and a tool that ends in between waits for the next one in the background.

A job is live when it is one of these:
- a turn of an open chat, whose sessions file says `busy` (`idle` and `waiting` on the user do not count)
- a running subagent in the router's spawn logs, in a chat whose process is still alive
- a background shell of an open chat
- a headless `claude -p` run
- a queued Claude job that runs, or is ready to run
- a `workflow` or `teammate` task listed at the chat's last `Stop`

## Requirements
- R1. WHEN a turn ends with background agents or test runs live, THEN a hold is in place before idle sleep could start, and it is renewed with no gap.
- R2. WHEN a queued Claude job runs, THEN it is held for its whole run, each time it runs. `cq` ends a run at 60 minutes. A run that times out is tried once more, so a job holds for about two hours when usage has room. When usage is at its limit as the run ends, or the run left a handoff note, `cq` tries more often (up to 6 runs seen). Command jobs keep working as now, with no second hold.
- R3. WHEN no job is live in any chat, THEN the hold ends within one tick. The harness's own `claude -p /usage` reading is not a job, though its sessions file says `busy` (added 2026-12-30). It is known by its command, `-p /usage` with nothing or a flag after it. A prompt that only begins with `/usage` still counts. Any other `claude -p` run with a `busy` sessions file counts as a turn, once, and lets go after an hour of silence (`assumed`).
- R4. WHEN a chat, the queue or this script is killed, THEN nothing holds the Mac past the time cap, and there is one process of ours except during a handover. A kill in the middle of a handover can leave the old hold beside the new one until the next look. Repeated kills do not stack more, since a look ends all but the newest hold before it starts another. Each hold ends at the cap (assumed, corrected 2026-12-30). macOS ends `caffeinate -t 600` after about 630 s (measured, and 60 and 100 s ended after 63 and 105 s).
- R5. WHEN on battery under 20 percent, or a job shows no progress for a set time, THEN it lets go and says why in `/agentview`. The set time is the router's `RUN_TTL`, one hour (`assumed`). Progress is a write to the agent's transcript or to the shell's output. A queued job is not judged by silence. One that times out at 60 minutes is tried once more, so a silent one can hold for about two hours when usage has room (`assumed`, 2026-12-31). When usage is at its limit as the run ends, or the run left a handoff note, `cq` tries more often (up to 6 runs seen).
- R6. WHEN every job is waiting on the usage reset, THEN it holds on mains power and lets go on battery. The usage reset here is that of the 5 hour window. A queued job that waits for the weekly limit is not held (`assumed`). A scheduled wake-up in an open chat, listed in `session_crons`, counts as such a wait only if it is due within 6 hours (`assumed`). Subagents under a user's `/pause` wait on the user and do not count.
  - After the reset (added 2026-12-31). Time under a usage hold is not silence. Agents, turns, headless runs and listed tasks that waited in it are held for up to an hour from the lift, less the silence they had when it began. Work already silent for an hour by then does not come back. A look during the hold notes its start and end in `state/awake/paused.json`, so no look has to run at the lift. A hold lifted early ends at the first look after it (`assumed`). While the usage pause flag is still there, it tells the hold by itself. Once the flag is gone, the time counts as silence again if no look ran during the hold, or if the file is lost or broken.
  - A background shell goes on under a usage hold, so its silence there counts (`assumed`, 2026-12-31). A headless run that has been silent for an hour under a usage hold counts as a wait (`assumed`, 2026-12-31).
  - Only the last usage hold is known. Time under a user's `/pause` still counts as silence after `/unpause`.
- R7. WHEN the machine is not a Mac or `caffeinate` is missing, THEN it does nothing and breaks nothing.
- R8. A failure in this script never blocks or slows a chat. The time it adds to the `Stop` hook stays under 0.2 s.
- R9. WHILE a turn runs, THEN it is held, from the `UserPromptSubmit` hook on (`assumed`, added 2026-12-30). Claude Code does not hold every turn itself. In the editor extension (claude 2.1.357, sessions files under `<config>/sessions/` with entrypoint `claude-vscode`) chats with status `busy` had no `caffeinate` process and no Claude assertion in `pmset -g assertions` over 90 seconds. R5 applies, and progress is `statusUpdatedAt`, the chat's transcript or a file under its `subagents` folder. A turn does not count under a user's `/pause`, and counts as a wait under a usage hold. A `Stop` hook can make the turn go on, so the turn still counts there, and the next queue tick lets go once the chat is `idle`. Without the queue scheduler, a turn longer than 10 minutes with no other hook can lose its hold.
  - After a prompt (added 2026-12-30). A chat that waits on a permission prompt or a question is not held, and Claude Code runs no hook when the user answers. The hold comes back when the next tool call ends, well or not, or at the next queue tick, whichever is first. An answered question ends its own tool call at once. A "No" with feedback fires no hook, so that turn is not held until a later tool ends or the next tick (seen in a real session). After Esc the turn is over and nothing is held. Seen with claude 2.1.357 and a stand-in API.
  - What remains. A long command that the user approves can go unheld until it ends or until the next tick, whichever is first. Without the queue scheduler that is until it ends.
    - If a user's `/pause` takes over a usage hold and no look runs before `/unpause`, time up to the hold's planned end is not counted as silence.
    - A tool that ends in the 0.1 to 0.2 s of a look that is dropping the hold is missed until the next tool or tick.
    - A killed hook that was sleeping can lose the look for another chat until its next tool or tick.
    - With about 1000 spawn logs a look takes 0.3 s, and only `Interrupt` makes a chat wait for it.
  - The hooks are `PostToolUse` and `PostToolUseFailure`, not `PostToolBatch`, which would miss a long second tool of the same batch (`assumed`).

`/agentview` shows one line that says what is keeping the Mac awake, or why the hold was let go.

## Not tested
Real sleep. The holds are shown with `pmset -g assertions` and the process list.

## Check results
Full suite 2026-12-31: `Ran 1484 tests`, `OK`. The scenarios ran on 2026-12-30 with real `caffeinate`, `pmset` and processes. The battery level, usage percent and hours passing were stand-ins.
- R1: passed 2026-12-30, scenario 1, 8 `Stop` hooks at once on an old hold, printed `100 samples of pmset, fewest 1, most 2`, then one.
- R2: passed 2026-12-30, scenario 4, printed `749 samples, 0 without any` from a command job into its follow-up.
- R3: passed 2026-12-30, scenario 2, jobs end and one tick, printed `holds=[]`. The usage reading: `test_awake.py`, and the rule matched a real one in the process list.
- R4: passed 2026-12-30, scenario 3, 10 kills in a handover left at most 2 holds and 1 after the next look. A hold ended by itself after 630 s.
- R5: passed 2026-12-30, scenario 5, held at 59 minutes of silence and let go at 61 and 90. A queued job that timed out ran 6 times then. Fixed and passed 2026-12-31, `test_r5_a_silent_run_that_times_out_is_no_limit_hit`.
- R6: passed 2026-12-30, usage pause held on mains and let go on battery, weekly limit and `/pause` not held. Work that waited was let go at the lift then. Fixed and passed 2026-12-31, the `Lifted` tests and a review that ran it.
- R7: passed 2026-12-30, scenario 7, printed `exit 0, output ''`.
- R8: passed 2026-12-30, scenario 8, broken files give exit 0 and silence, and a look takes 0.097 s with few logs and 0.128 s with 200.
- R9: passed 2026-12-30, held 0.1 s after the first tool that ended behind an answered prompt, with claude 2.1.357 and a stand-in API. The tool hooks add about 1 ms to a tool call.
