---
name: wipe
description: Delete rebuildable folders in the temp folders of ended chats to free space. Typed by the user only, as `/wipe`, `/wipe list` (shows the plan and deletes nothing) or `/wipe status` (the last report).
disable-model-invocation: true
---

# wipe

The harness hook answers `/wipe` before it reaches a model. If you are reading this, nothing was run.

Tell the user to type one of these as the whole message:

- `/wipe` deletes what the plan names and reports.
- `/wipe list` shows the plan and deletes nothing.
- `/wipe status` shows the last report, or says one is still running.

It deletes only inside the temp folders of ended chats. Package and tool caches, install and build folders of projects and repo copies are never deleted. They are listed with their size.

Delete nothing yourself and run no script for them.
