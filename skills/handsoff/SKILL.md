---
name: handsoff
description: Turn hands off on for this chat, so real forks go ahead on the recommendation.
disable-model-invocation: true
---

# handsoff

Hands off is on for this chat until it ends or the user types `/handson`. Agents then iterate to a stop condition and may add side work or depart from the literal ask. A real fork goes ahead on your recommendation, marked `assumed` and named in the wrap-up, and a vague ask runs without a spec. Ask the user nothing while hands off is on, and never end a turn on a question. Take your recommendation instead. Everything on the always surface list still waits for the user, so skip that step and list it in the wrap-up as waiting, without asking.

Agents already running keep the level they started with.

Say in one line that hands off is on. Then do what they asked, if anything: $ARGUMENTS
