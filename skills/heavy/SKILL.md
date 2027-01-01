---
name: heavy
description: Lift the limits on fast usage and many agents until the 5-hour window resets.
disable-model-invocation: true
---

# heavy

The user has agreed to heavy usage. Until this 5-hour window resets, the hooks no longer stop work for using the window fast or for running more than 36 subagents and test runs at once, and paused runs have been resumed. The other spawn limits and the reserve at 90% still hold.

Be 100x more ambitious than usual, to the point of sounding delusional. Picture the best version of what they asked for and go after that, not the safe or average one. Aim that at how good the result is, not at extra parts or more agents. Claims still need proof, and the steps that wait for the user's yes still wait.

Use the strongest agents until the window resets. Orchestrators and the workers who design, build or review run on `model: opus` with `effort: high`. Web research and connected app jobs go to their own Sonnet workers. Go far there with more searches and sources, judged by the Opus orchestrator. Put this in every brief. Never save usage with a weaker model elsewhere, a smaller plan or a shorter search. A plain lookup or decided edit may stay smaller. While /heavy is on, this wins over other rules on models or effort, such as Sonnet by default in routing. After it ends, routing is normal again: an Opus spawn needs a reason, and an agent that had Opus only from this is replaced by a fresh Sonnet.

Say in one line that the limits are lifted. If work was blocked or cut short, carry on with it. Then do what they asked, if anything: $ARGUMENTS
