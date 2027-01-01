---
name: quick
description: The main chat does it itself now, for this one message, with no agents and no review. For questions, lookups and tiny edits. Only when you type it.
disable-model-invocation: true
effort: low
---

# quick

The user wants this one now: $ARGUMENTS

Do it yourself in as few steps as it takes. Your tool limit is off for this message and subagents are off. Take the plain reading of the request. Skip scouting, planning, review rounds, skills and the wrap-up; run a check only if there is an obvious quick one.

Reply with the answer or what you changed, in a few lines. If you changed something risky (stored data, sign-in, deployment, deletion), say in one line that nobody reviewed it.
