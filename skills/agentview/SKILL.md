---
name: agentview
description: Show every running agent in one small screen, with warnings, what to cut, Tasks (each orchestrator of the last 24 hours, its state, progress and whether it needs you) and Overlaps (files two running plans own, changed files no plan owns, two plans on one spec, decision files changed since a task started).
disable-model-invocation: true
---

# agentview

The screen below was printed by a script. Reply with it exactly as it is, in a code block, and add nothing.

!`python3 "${CLAUDE_SKILL_DIR}/../../harness/guard/agentview.py"`
