---
name: pause
description: Hold every subagent in every chat at its next tool call, and start no new agents, until /unpause.
disable-model-invocation: true
---

# pause

Typing /pause is answered by the harness hook (route.py, UserPromptSubmit) before this skill loads, so the prompt never reaches the model. This skill only makes the command exist. It runs nothing: no command line pauses, so an agent has no ordinary way to set the flag. If you are reading this, the hook did not run, so nothing is paused. Say so, and start no agent. /unpause lets the agents go.
