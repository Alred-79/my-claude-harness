# Spec: lid closed, low battery and resuming

Status: Draft 2027-01-01

Extends [keep-awake.md](keep-awake.md). Built under hands off. Every number and choice marked `assumed` is the builder's, not the owner's.

## Why
The owner's words on 2027-01-01 were "why does it need the lid to be on, autocaffineat's whole purpose was for it to work when lids off or to scheudle things later when battery is too low and just laptop battery managenet and session management in general".

## What changed
- Old (2026-12-30). The owner keeps the lid open, and a closed lid was not included.
- New (2027-01-01). The owner wants the Mac to stay awake with the lid closed while jobs run. Low battery pauses work and power brings it back.

## What is built
- R16 to R20 (battery pause, resume and queued jobs) are in the repo and installed.
- R10 to R15 (the closed lid) are built. The root helper does nothing until its install script in `harness/lid` is run with sudo.

Two review findings that held the helper back, and the choices that answer them (2027-01-01, `assumed`).
1. Work paused for power could go on with the lid shut while nothing held the Mac. Now a hold may start with the lid shut on mains (R10), and that work waits until the Mac is held (R17, R18).
2. An interrupted install or uninstall could leave sleep off. Now both write a stop file and turn sleep on before they unload the helper (R14).

## What macOS allows (checked 2027-01-01, web sources, not tested on this Mac)
- `caffeinate` and power assertions do not hold a closed lid on battery.
- `pmset -a disablesleep 1` does, on battery and mains. It needs root and shows as `SleepDisabled 1`.
- That flag is tested before the kernel's low battery and heat exits, so it may block emergency sleep. The limits below are ours to enforce.
- Turning it off with the lid already closed may not send the Mac to sleep. `pmset sleepnow` does.
- An undocumented call without root exists (`IOPMrootDomain` selector 12). It is not used (`assumed`). It has no test on this macOS, stays set after a crash and `powerd` can clear it.
- Scheduled wake needs root, and `StartInterval` runs are missed during sleep.

## Design (`assumed`)
One root LaunchDaemon that runs one short root owned shell script. No sudoers rule and no sudo while working. The helper is the only thing that turns sleep off. The user side says "a job is live" only by keeping one heartbeat file fresh, which is a lease that runs out by itself. The script reads nothing from that file but whether it exists and when it changed. It runs at boot, when the file changes and every 30 s. A new daemon is needed because nothing that exists runs as root, and only root can turn sleep back on after our own processes die.

## Requirements
- R10. WHEN the helper is installed and the keep awake look decides to hold THEN the heartbeat is written, and the helper's next run turns sleep off. WHEN the look decides not to hold THEN the heartbeat is removed, and the helper's next run turns sleep on again. If it did, and the lid is closed and closing it would sleep the Mac, it then runs `pmset sleepnow`. While the lid is closed and closing it would sleep the Mac, a hold starts only on mains or on a Mac with no battery. On battery it only goes on, if the helper's record is there and sleep is still off (`assumed`, 2027-01-01, changed from "never starts" so that power coming back can hold the Mac). A lid that cannot be read turns sleep on.
- R11. WHEN sleep is already off and the helper has no record of turning it off THEN it changes nothing, and `/agentview` says sleep is off by your own setting. The helper writes its record in a root owned folder before it changes the setting, and only turns sleep on again when that record is there.
- R12. WHEN the heartbeat is missing, older than 660 s, dated before the last boot or not a plain file THEN the helper turns sleep on again (its own setting only). So a crash, kill or logout ends with normal sleep within 690 s, and a reboot at the next boot. A helper run that fails part way is finished by the next one.
- R13. The helper checks these itself, whatever the user side says. On battery under 30 percent, battery state unreadable on a Mac that has one, held on battery for 2 hours, held for 12 hours, or thermal pressure level 2 or higher, THEN sleep is on again. The two time limits run from the first hold with the lid closed. Only opening the lid or a reboot resets them, and mains also resets the battery one. A heartbeat that goes stale does not (`assumed`, 2027-01-01). A clock that cannot be read has run out (numbers `assumed`).
- R14. The helper takes no argument or text from a caller, and everything it runs or writes is root owned. One install script and one uninstall script are run once with sudo. Both can be stopped at any point and run again, and neither leaves sleep off. While either runs, a stop file keeps the helper from holding, and an interrupted run leaves it there until a rerun. Install sets normal sleep (`disablesleep 0`) first and last, also over your own setting, and says what it changes. Uninstall turns sleep on if the helper had it off and leaves a setting you made alone. WHILE a `cq run` command job runs, THEN the heartbeat counts it (`assumed`).
- R15. WHEN the helper is not installed THEN the lid part does nothing, and `/agentview` says lid closed is not set up in a few words.
- R16. WHEN on battery under 35 percent with the lid closed, or 25 with it open, (`assumed`, 2027-01-01) while jobs are live THEN a battery hold is set, through the `/pause` hold. Subagents wait at their next tool call with their context kept, new spawns are refused. For 5 minutes after the hold begins the Mac is still held so calls in flight can finish and save, while the battery reads at least 30 (closed) or 20 (open) (`assumed`). Then nothing holds the Mac. Main chats are not held. A queued command already running is not paused (`assumed`).
- R17. WHEN the Mac is on mains again, or the battery reads 50 percent or more (`assumed`, it was charged while nothing looked), THEN a battery hold lifts by itself. A hold the user set with `/pause` is never set, changed or lifted by this. `/pause` during a battery hold makes it the user's. `/unpause` clears either, and the battery hold does not come back before the Mac has been on mains or has read 50 percent or more. With the helper installed and the lid closed, a hold that lifts by itself waits until sleep is off. This covers a usage hold that took over a battery hold (`assumed`, 2027-01-01). A plain usage hold, or a timed `/pause`, that runs out does not wait. With the lid closed, work then goes on while nothing holds the Mac, and it can be put to sleep part way (known limit, `assumed`, 2027-01-01, because gating them also changed how `/pause` holds behave).
- R18. WHEN on battery under 40 percent (`assumed`) THEN no queued job starts, Claude or command, and each says it waits for power. A Claude job starts at the first queue tick on mains or at 40 percent or more. A `cq run` command job gets its process at once, with the caller's folder and environment, and that process waits and runs the command once on mains or at 40 or more. While it waits it neither holds the Mac nor counts for the heartbeat. No environment is written to disk (`assumed`, 2027-01-01). With the helper installed and the lid closed, a queued job also waits until sleep is off.
- R19. Time under a battery hold does not count as silence, the same as time under a usage hold.
- R20. `/agentview` shows a battery hold and why, and why queued jobs wait.

## Not included
- Waking a sleeping Mac. Work paused for battery resumes the next time the Mac runs.
- Holding before work that a time or battery limit of the helper put to sleep goes on. That work was never paused, so it goes on when the Mac wakes and is held from the next look, on mains (`assumed`).
- Battery or heat care for work the harness does not run.
- `displaysleep` and other power settings of the user.
- Pausing a queued command that is already running. It keeps its own `caffeinate`, so with the lid open on a low battery the Mac stays up (`assumed`).
- Keeping a command job that waits for power across a reboot or logout (`assumed`).

## Open questions
- Does plugging in power wake a closed, sleeping Mac long enough for the resume? Blocks part of R17. Needs a real test on this Mac. Default, it resumes when the Mac next wakes or the lid opens (`assumed`).
- Does the helper hold a closed lid on this Mac (M4 Pro, macOS 15.7.4)? Blocks the real check of R10. Needs the owner's install and a closed lid. Default, trust the documented flag (`assumed`).

## Done check
One test per requirement, its number in the test name, seen failing before the build. Power, lid and privileged calls are faked. The full guard suite passes.

## Check results
All with stand-ins for power, lid and time. Nothing was tried on a real battery or a closed lid. The full suite `python3 harness/guard/tests.py` printed `Total: 2049 run, 0 failed, 0 errors, 0 skipped` on 2027-01-01.

- R10, R11, R12, R13, R14: passed 2027-01-01, `test_r10_*` to `test_r14_*` in `harness/guard/test_lid.py` and scenarios 1 to 5, 11 to 13, `python3 harness/guard/tests.py`, printed `test_lid 42 run, 0 failed`
- R15: passed 2027-01-01, `test_r15_*` and scenario 6, same command, printed `test_lid 42 run, 0 failed`
- R17, R18 with a closed lid: passed 2027-01-01 apart from the limit named in R17, `test_r17_*` and `test_r18_*` in `harness/guard/test_lidwait.py` and scenario 11, printed `test_lidwait 17 run, 0 failed`

- R16: passed 2027-01-01, `test_r16_*` in `harness/guard/test_battery.py` and scenario 7, `python3 harness/guard/tests.py`, printed `test_battery 30 run, 0 failed`
- R17: passed 2027-01-01, `test_r17_*` and scenario 7, a paused call went on when power came back and a `/pause` hold stayed
- R18: passed 2027-01-01, `test_r18_*` and scenario 8, a job waited at 35 percent and ran on mains
- R19: passed 2027-01-01, `test_r19_*` and scenario 9, a subagent held 3 hours still counted as live
- R20: passed 2027-01-01, `test_r20_*` and scenario 10, `/agentview` showed the hold and the queued jobs

Known limits (2027-01-01, not fixed).
- After the 5 minutes, the release waits for the next look, and a `caffeinate` already running lasts up to 10 minutes.
- A `cq run` job killed while it waited for power never ran, but its follow up says it stopped.
- Each waiting job reads the battery about once a second.
- `/agentview` does not say why a queued job waits while other work is live.
- A Mac with `SleepDisabled 1` does not sleep when the hold lets go, and without the helper `/agentview` does not say so.
- A plain usage hold or a timed `/pause` that runs out does not wait for the Mac to be held (R17). A frozen headless run resumed by `burst.resume()` does not wait either.
- Unloading the helper by hand or in Login Items during a hold leaves sleep off. Use `uninstall.sh`.
- The helper needs `/usr/bin/perl` to let go.
- A look that finishes late can remove a new job's heartbeat. Seen only when forced in a test.
- Uninstalling the harness removes the helper's uninstall script but not the helper.
