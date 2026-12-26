---
name: save
description: Put waiting decisions, clashes and `assumed` choices to the user, and record them in the project's docs/ on their yes.
---

# save

A save's list holds only what needs the user; nothing is settled until they say yes. You pick the entries; a worker writes them and prunes the rest unlisted.

## 1. Pick the entries

Take only what is new since the last save; if nothing would be listed, stop without a word.

**The test: did the user choose it in this chat?** Silence, a question, a change of subject or "interesting" chooses nothing, and a yes covers only what it answered. Paraphrase or reuse their wording, unquoted. A save only records: a command still to run (an install, a push) is no entry. If the user has not yet approved it, ask once, never in the same message as a save list.

- **Needs your call**, each with a recommended option: a clash with the Vision, a recorded decision or an Agreed spec, across time or another chat; every `assumed` choice from an orchestrator or hands off; a proposal the user has not chosen.
- **Decided**: what the user settled, changed, dropped or parked, and why.
- **Specs**: `Draft to Agreed`, only if the user has seen its requirements and none of its questions is open.

Unlisted, for the brief only: finished work (its plan and `docs/work/<task>/` paths) and spec edits.

## 2. Send one worker

Start a new `worker-haiku` with `model: haiku` for each job, or `worker-sonnet` with `model: sonnet` for a reversal, a spec change or a `docs/work/` folder to sort: in the background, described as `Save: <headline>`, one at a time. Send a prepare only after any orchestrator writing to that project has returned. Brief it with:

- the absolute path of `writing.md` in this skill's folder, and the job: prepare, revise, apply or discard
- the folder of the project discussed, or the draft folder a session start named
- the date, the headline, the entries by group, which are the user's own changes (never a clash, `assumed` or Needs your call one), and the unlisted jobs

## 3. Show the list

A save's turn (`/save`, an answer to its list, `/compact yes`, a save worker's return) ends on its own output, with no wrap-up. Show the returned list word for word. Then say: answer `yes`, or by number (`2 yes, drop 6, keep 7, explain 1`), or type `/compact yes` to save and compact. Background work goes on. Show it again, whole, only after a question about it, a compaction, or a session start saying it waits.

- **yes**: apply, with `Assumed:` calls as recommended. It starts, sends and spends nothing. With a clash open, a yes means its recommendation. Send a worker to revise with it, briefed to show the list first, and show its new list, since only a list shown whole is applied.
- **Single items**: answer questions yourself. For any other answer, send a worker to revise, naming the approved, edited, denied and kept items. With none left open it also applies; else show the new list.
- **All denied**: discard.
- **The notes changed since**: nothing was written. Have a worker prepare the same items again and show that list.

## 4. Report

Pass on the `Saved: ... (<commit id>)` line; without it nothing is saved: say why. For a `foreign` file, ask whether those notes are theirs; put a yes in the next brief. To bring something back, have a worker find it in `docs/work/save-log/` and restore it from git or `docs/work/removed/`.
