---
name: light
description: One Sonnet worker builds it in the background, with changed area tests and one reviewer. For a small or medium feature, fix or refactor you will keep. Starts by itself or with /light.
---

# light

The request: this message, or $ARGUMENTS

Never light, even when typed: code that deletes data, guards security, or handles sign in, money, privacy or migrations, and work that needs a spec. Say so in one line and take the normal route.

No orchestrator, plan file, scout or spec. Review and fixes follow this page, not the routing rules.

1. **Build.** One `engineering-worker` (or the fitting domain worker), `model: sonnet`, in the background, works in the repo. First check your own agents, which the edit lock never stops. If one is editing the repo, or the builder returns a lock refusal:
   - clone when the other work has a while left and mostly touches other files
   - else wait, also when the disk is short

   A clone goes outside every git repo, such as the scratchpad, never a worktree. The builder runs `git -C <that folder> clone <repo> <dest>`.

   Brief the builder with:
   - the user's exact words, the goal and a testable done check
   - test only the changed area and commit named paths. This overrides the worker rule to end with the full suite, which runs at landing
   - if it grows past light or into the never list, stop and report what is done
2. **Review.** One fresh `review-worker`, `model: sonnet`, checks the commit once against the ask.
3. **Land.** Before sending, check your agents again. Hold while one edits the repo. SendMessage the same builder:
   - fix blockers and majors. Land only with none open
   - pull a clone's commits from the repo side, never push from the clone. If the repo is busy, keep the clone
   - run the full suite once. Fix what this change broke
   - delete its clone only once each commit is on the repo's checked out branch and nothing is uncommitted. If a hook refuses the delete, leave it and report it as waiting

   A second review only if a fix was itself risky.

Work that grew goes to one `orchestrator` with the brief and what is done. A kept clone can vanish on reboot, so put its path in your report and that brief.

Push, publish and other always surface steps still wait for the user.
