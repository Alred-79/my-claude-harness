---
name: agentview
description: Show every running agent in one small screen, as a tree by chat with type, run time, state and time left, with warnings, what to cut, paused agents, ended orchestrators that need a next step, jobs a limit held back and Overlaps (files two running plans own, changed files no plan owns, two plans on one spec, decision files changed since a task started). Ends with Used most, what used the most of this 5 hour window, finished and idle agents too. Type `/agentview week` for the weekly window.
disable-model-invocation: true
---

# agentview

The screen below was printed by a script. Reply with it exactly as it is, in a code block, and add nothing.

!`python3 "${CLAUDE_SKILL_DIR}/../../harness/guard/agentview.py"`
