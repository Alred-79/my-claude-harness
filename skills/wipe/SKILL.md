---
name: wipe
description: Free disk space on this Mac by deleting caches, leftovers and picked project build folders. Typed by the user only, as `/wipe`, `/wipe list` (deletes nothing), `/wipe status`, `/wipe yes <numbers>` or `/wipe no <numbers>`.
disable-model-invocation: true
---

# wipe

The harness hook answers `/wipe` before it reaches a model. If you are reading this, nothing was run.

Tell the user to type one of these as the whole message:

- `/wipe` deletes and reports.
- `/wipe list` shows what would go and what waits for an answer. It deletes nothing. A slow list comes with the next prompt once it is ready.
- `/wipe status` shows the last report.
- `/wipe yes 3` or `/wipe yes 3-9` picks by the numbers shown. `builds` is off.
- `/wipe no 3` keeps it.

What goes:

- On `/wipe`, and by the background sweep: download caches, unused Docker images and build cache, logs and Xcode leftovers.
- On `/wipe` only: installers in Downloads and things in the Trash, each 30 days old.
- Only when picked with `/wipe yes`: project build folders (`node_modules`, `.venv`, `venv`, `.next`, `target`).
- Asked once, then remembered: downloaded models and large unknown folders. A yes is deleted by the next `/wipe`.

Spare repo copies made by agents are never deleted. They are only listed, with their size when a copy is spare.

Temp files of ended chats are only listed by `/wipe`. Separately, the background removes some leftover installs such as `node_modules` in chats' temp folders, under the rules in the repo's `docs/specs/cleanup.md`.

Anything in use is skipped. It runs on a Mac only.

Leave every delete to the user's typed command.
