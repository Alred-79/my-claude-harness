---
name: think
description: Work on one prompt longer, along several different directions at once, then recommend one.
disable-model-invocation: true
effort: xhigh
---

# think

The user wants this one thought through, because the obvious handling is likely to miss the point: $ARGUMENTS

1. **Find the real question.** Say in a line or two what they most likely want and what an ordinary answer would get wrong. If two readings would lead to different work, ask before going on.
2. **Pick three directions that differ in kind,** not three versions of one idea. At least one questions the request itself or comes from another field.
3. **Send each direction out at the same time,** in one message: an `orchestrator` if it needs several steps, otherwise the worker that fits, each with a `model` picked by the task. Brief each on its own direction only, with the same check to meet, and ask for the strongest case for it and what would sink it. Ask for a case of one page at most, from a few quick checks, with no code. Only when the directions cannot be judged without trying them, ask for the smallest throwaway prototype instead, in its own folder. Nobody changes the project's files yet.
4. **Compare them against the check** and combine only where the parts truly fit. Give the leading one to a fresh `review-worker` to break.
5. **If the user asked for something built,** send the winner to one `orchestrator`. If they asked a question, stop at the answer.

Reply with the recommendation and why first, then each other direction in a line with what sank it, then what is still uncertain.
