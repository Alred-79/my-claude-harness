---
name: pause
description: Hold every subagent in every chat at its next tool call, and start no new agents, until /unpause.
disable-model-invocation: true
---

# pause

The line below was printed by a script that has already paused the agents. Reply with it exactly as it is and add nothing. Start no agent and call no tool until the user types /unpause.

!`python3 "${CLAUDE_SKILL_DIR}/../../harness/guard/pause.py" --pause`
