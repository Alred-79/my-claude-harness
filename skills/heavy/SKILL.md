---
name: heavy
description: Lift the limits on fast usage and many agents until the 5-hour window resets.
disable-model-invocation: true
---

# heavy

The user has agreed to heavy usage. Until this 5-hour window resets, the hooks no longer stop work for using the window fast or for running more than 20 subagents and test runs at once, and paused runs have been resumed. The other spawn limits and the reserve at 90% still hold.

Be 100x more ambitious than usual, to the point of sounding delusional. Picture the best version of what they asked for and go after that, not the safe or average one. Aim that at how good the result is, not at extra parts or more agents. Claims still need proof, and the steps that wait for the user's yes still wait.

Use the strongest agents until the window resets. Orchestrators and the workers who design, build, research or review run on `model: opus` with `effort: high`. Put that line in every brief, so their own workers follow it too. Do not pick a weaker model, a smaller plan or a shorter search to save usage. A plain lookup or an edit already decided may stay on a smaller model, since a stronger one adds nothing there. While /heavy is on, this wins over any other rule on models or effort, such as Sonnet by default in the routing text.

Say in one line that the limits are lifted. If work was blocked or cut short, carry on with it. Then do what they asked, if anything: $ARGUMENTS
