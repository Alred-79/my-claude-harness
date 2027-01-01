---
name: save
description: Record clear decisions in the project's docs/ in the background, and on /save put only what needs the user to them.
---

# save

Clear decisions are recorded in the background, with no list or yes. Only what needs the user waits for `/save`.

## 1. Sort what is new

**The test: did the user choose it in this chat?** Silence, a question, a change of subject or "interesting" chooses nothing, and a yes covers only what it answered. Paraphrase, never quote. A save only records: a command still to run is no entry.

- **Record** (job end, a save reminder, after a compaction): what the user settled, changed, dropped or parked, and why. `Draft to Agreed` only if they saw the requirements and each open question names what it blocks, how to check it and a default. Pruning stale and non decision content, and finished work (its plan and `docs/work/<task>/` paths). Recording starts no build. A **reversal** (the user names a saved choice and gives a new one or says it no longer holds) is settled too and is the yes: record it with `--reverses`, name old and new in one line in your next reply or report. One made on an earlier day, or read from a compaction summary, carries the day of the user's message; day unknown, ask.
- **Ask** (kept by `project.py --ask` until `/save`): a clash across time or chats that no reversal settles, a reversal that goes against an invariant or is only a question, a maybe, a passing remark or an agent's suggestion the user did not accept, every `assumed` choice from an orchestrator or hands off, a recorded decision about to be shrunk or removed. Each gets a recommendation.

Personal preferences belong in Claude Code's memory; a project's decisions and state belong in its `docs/`.

An orchestrator records its own work before it returns. If nothing is new and nothing waits, stop without a word.

## 2. Send one worker

Start a new `worker-haiku` with `model: haiku` for each job, or `worker-sonnet` with `model: sonnet` for a reversal, a spec change or a `docs/work/` folder to sort: in the background, described as `Save: <headline>`, one at a time. Send a prepare only after any orchestrator writing to that project has returned. Brief it with:

- the absolute path of `writing.md` in this skill's folder, and the job: record (reminders and job end), prepare (`/save`), revise, apply or discard
- the folder of the project discussed, or the draft folder a session start named
- the date, the headline, the entries by group, which are the user's own changes (never a clash, `assumed` or ask one), each reversal's old line and the day it was said, and the unlisted jobs

## 3. Show the list

A save's turn (`/save`, an answer to its list, `/compact yes`, a save worker's return, a background record) ends on its own output, no wrap-up. Only a `/save` has a list. Show it word for word, then say: answer `yes`, or by number (`2 yes, drop 6, keep 7, explain 1`), or type `/compact yes` to save and compact. Background work goes on. Show it again, whole, only after a question about it, or when a session start (a compaction's too) says to.

- **yes**: apply, with `assumed` calls as recommended. The user may confirm, change or reverse one. It starts, sends and spends nothing. With a clash open, a yes means its recommendation. Send a worker to revise with it, briefed to show the list first, and show its new list, since only a list shown whole is applied.
- **Single items**: answer questions yourself. For any other answer, send a worker to revise, naming the approved, edited, denied and kept items. With none left open it also applies; else show the new list.
- **All denied**: discard and say the items stay waiting.
- **The notes changed since**: nothing was written. Have a worker prepare the same items again and show that list.

## 4. Report

Pass on the `Saved: ... (<commit id>)` line; without it nothing is saved: say why. For a `foreign` file, ask whether those notes are theirs; put a yes in the next brief. To bring something back, have a worker find it in `docs/work/save-log/` and restore it from git or `docs/work/removed/`.
