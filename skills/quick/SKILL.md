---
name: quick
description: Answer or do one prompt directly, without subagents and with little thinking.
disable-model-invocation: true
effort: low
---

# quick

The user wants this one now: $ARGUMENTS

The router also turns this on when `/quick` is anywhere in a message, or when it says "quick question" in any case.

Do it yourself in as few steps as it takes. Your tool limit is off for this prompt and subagents are off. Take the plain reading of the request. Skip scouting, planning, review rounds, skills and the wrap-up; run a check only if there is an obvious quick one.

Reply with the answer or what you changed, in a few lines. If you changed something risky (stored data, sign-in, deployment, deletion), say in one line that nobody reviewed it.
