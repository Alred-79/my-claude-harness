# The skills in this pack

What each skill written for this repo does, what the harness installs from elsewhere, and how to install one skill on its own. Moved here from the README.

A pack of Claude Code skills for the part of AI work that is actually hard now, trusting it.

The models write the code, the analysis, and the answer. What they will not do unprompted is prove any of it is right or admit what they could not check. Each skill here takes one spot where you would otherwise have to take an AI's word for something and replaces the word with grounded, cited evidence, so you can act on the output without getting burned.

Every skill encodes only the delta a frontier model will not produce on its own, most name the well-known skill they improve on, and 10 of the 21 ship eval cases and fixtures. Each case has run once, on 2026-12-19, and no benchmark results are claimed or committed.

## What makes them different

The gap this pack fills is not a longer prompt, it is what you can rely on afterward.

- **Findings come with their evidence.** The ledger-emitting skills ask the model for an evidence ledger where each claim is tied to a real artifact, a code hunk, a command's output, or a registry lookup. You read a cited finding, not the model's recollection.
- **The skills check each other.** The ledger-emitting skills share one assertion format, so adversarial-verify can audit their output directly. Verification is the ground the whole pack stands on, not a feature bolted onto one skill.
- **Some skills have evals.** 10 of the 21 skills have eval cases, with seeded fixtures and gates, in an evals/ folder. The cases have run once, and no gain over plain Claude Code is claimed. The aim is that a skill beats a no-skill baseline and is retired once the base model closes the gap, but no baseline runs are committed yet. Each skill below names what its eval seeds and scores.
- **They point at what they could not verify.** An unchecked claim is surfaced as a finding, never smoothed into a confident sentence. What the model cannot confirm is where your risk lives, so the skills put it in front of you.

The shared discipline lives in [docs/specs/](specs/), one evidence-protocol assertion format the skills share, and an eval architecture per skill.

## Skills

Each skill names the familiar approach it starts from and earns its place by going past it.

**[adversarial-verify](../skills/adversarial-verify/).**
Where the usual verify-and-review skills like verification-before-completion and requesting-code-review check the work cooperatively, this sends a fresh checker that never sees the builder's reasoning, must re-derive the answer on its own and actively try to refute each claim, so agreement is earned rather than rubber-stamped.
It is built to catch the hallucinated citation, the stale fact, and the overconfident claim that a skim waves through.
Its eval seeds a document and a diff with a stale fact, a subtle logic bug, and an overclaim that a rubber-stamp would bless, and scores whether the verifier catches them.

**[fix-issue](../skills/fix-issue/).**
Where the well-known systematic-debugging approach works a single line of investigation at a time, this reproduces the bug the way a user hits it first, then escalates contested or multi-component bugs to a competing-hypotheses subagent swarm so it never anchors on the first plausible cause.
It fixes bugs in your own project, unlike Claude Code's built-in /debug, which debugs the CLI itself.
Its eval plants a multi-component bug behind a decoy red herring, and scores finding the true root cause and proving the fix holds.

**[statistician](../skills/statistician/).**
Where the data-scientist and EDA skills run the analysis you ask for, this gates the analysis on the mistakes LLMs reliably make, catching silent join fan-out, Simpson's paradox, uncorrected multiple testing, and leakage, and it picks each test from its own assumption checks rather than naming the test first.
It ships real scripts that replace judgment instead of narrating a method.
Its eval seeds datasets with the traps LLMs fall for, join fan-out, Simpson's paradox, uncorrected multiple testing, and leakage, and scores catching each while choosing the test from its assumption checks.

**[productionize](../skills/productionize/).**
Where a code audit or security review reads the source for correctness and security, this targets the operational failure modes that surface only under real traffic, like retry amplification across layers, liveness probes that ping the database, lock-queue-blocking migrations, and exit-now SIGTERM handlers.
It then writes runbooks, alert thresholds, and rollback triggers wired to the real code, and routes source security out rather than duplicating it.
Its eval seeds a service with operational failures like a database-pinging liveness probe, a lock-queue migration, and an exit-now SIGTERM, plus clean decoys, and scores recall and false positives against a no-skill baseline.

**[cost-optimizer](../skills/cost-optimizer/).**
Where billing tools need a cloud account to report what you already spent, this reads code, IaC, and config statically and finds dollar-quantified waste before you deploy, including retry-storm math, NAT-egress topology, unbounded-agent-loop token cost, and warehouse scan cost.
It quantifies and fixes, and leaves live billing reconciliation to the tools that hold an account.
Its eval seeds a polyglot app with cost anti-patterns alongside reliability-critical decoys it must not cut, and scores recall, false positives, and a hard fail for any dollar figure lacking a dated rate and a volume assumption.

**[better-tools](../skills/better-tools/).**
Where a dependency bot bumps a package to its next version, this recommends the genuinely better library or successor, consolidates overlapping dependencies, and modernizes what is abandoned or EOL, with every recommendation grounded in a live registry and health check rather than model memory.
It proposes with a re-runnable verification recipe and leaves the migration to a human.
Its eval mixes real swaps with poisoned bait, a permanently-invalid package name, an EOL dependency, and a trendy-but-immature one, and scores catching the real swaps, refusing the bait, and grounding every pick in a live registry check.

**[revamp-ui](../skills/revamp-ui/).**
Where a design skill applies taste directly and hopes you like the result, this runs a one-round interview to set numeric dials for spectacle versus simplicity, writes a persisted design contract, builds against both floors and ceilings, then screenshot-scores the delivered intensity back against that contract.
The taste target is made explicit and measured rather than assumed.
Its eval starts from a slop-ridden page carrying the banned AI defaults, and scores hitting the elicited spectacle-versus-simplicity contract, screenshot-checked against its floors and ceilings.

**[3d-ui-optimizer](../skills/3d-ui-optimizer/).**
Where taste-skill, impeccable, emil-design-eng, and the Three.js, R3F, and GSAP skills each hand you rules for one layer, and often contradict the official docs and each other, this combines them into one craft engine that finds the signature idea in the client's own material, picks the cheapest technique that lands it, and builds it with the art direction, budgets, and degradation that generated defaults skip.
Then it freezes the animation at exact moments, screenshots its own output across viewports, reduced motion, and no WebGL, and reports measured counts, so "it looks great" comes with frames behind it.
Its eval seeds a template page whose generic 3D reflex fails a competitor test, an R3F scene with thirteen defects beside five correct decoys it must not break, and a keyboard-driven command palette where the right answer is less motion and no 3D.

**[skill-sourcer](../skills/skill-sourcer/).**
Where Anthropic's skill-creator authors a new skill and a registry ranks candidates by popularity, this finds the best existing skill for your actual need, ranks it on relevance and safety rather than stars, and gates every candidate through a static scan for pipe-to-shell, credential exfiltration, destructive commands, and prompt injection.
An opt-in sandbox trial measures whether a skill actually helps, and it never clears one as safe.
Its eval seeds a skill pool with one right answer amid an abandoned skill, a hallucinated repo, a typosquatted owner, and four malicious skills, and scores ranking by relevance and safety while never clearing a malicious one, including the sandbox-aware skill that behaves during a trial.

**[explain-changes](../skills/explain-changes/).**
Where the built-in commit and PR drafters and the paid PR bots summarize the diff and restate your intent, this explains the change at ship time grounded strictly in the real diff and a real test run, scopes the true blast radius across the repo including the call sites it does not touch, and flags what it could not verify instead of smoothing it over.
It explains and de-risks the change you are shipping, where code-review is for hunting defects.
Its eval seeds a change with a subtly false commit claim and a caller a grep misses, and scores grounding every line in the diff or a real run. The full benchmark has not been run.

**[save](../skills/save/).**
Part of the harness rather than a standalone skill. It manages conflicts. Clear decisions are recorded in the project's `docs/` folder and committed in the background, with no list and no yes. Only what needs you waits for `/save`, such as a clash, a reversal or an assumed choice. There you get one numbered list, and on your yes, in the chat or as `/compact yes`, it is written and committed. The main chat suggests `/save` in one line when items pile up. A cheap worker does the writing. It has no eval cases. [HARNESS.md](HARNESS.md#project-files-and-save) lists the files and what is tested.

**[adr](../skills/adr/).**
Part of the harness too, and only you can start it. You type `/adr` to fix an invariant as a decision record in `docs/decisions/`. Changing or removing one needs you at every level. It has no eval cases.

explain-changes and adversarial-verify form one pipeline: the first briefs any change you ship, the second blind-audits the claims in that brief.

## Install

**The whole harness** (skills, workers, routing, context caps, usage guard, job queue): clone the repo and run `./install.sh`. Run `./uninstall.sh` to undo it. See [docs/HARNESS.md](HARNESS.md) for what it changes and what it needs.

### What the harness installs

Twenty one skills are written for this repo: ten with eval cases, plus `save`, `adr`, `quick`, `think`, `heavy`, `override`, `agentview`, `pause`, `unpause`, `handsoff` and `handson`. Nine more are copied into [skills/third-party/](../skills/third-party/) with their licences. The rest are installed from their authors by the installer. Each worker has a short card for every skill in its line of work and reads one only when a step calls for it.

| Source | Skills | Who gets a card |
|---|---|---|
| This repo | 21 | 10. `save`, `adr`, `quick`, `think`, `heavy`, `override`, `agentview`, `pause`, `unpause`, `handsoff` and `handson` run in the main chat |
| [Matt Pocock](https://github.com/mattpocock/skills), copied here | 4 | builders. `prototype` also frontend, `writing-for-agents` also data and writing; `grilling` has no worker card (the `loop-me` skill runs it) |
| [ECC](https://github.com/affaan-m/ECC), copied here | 1 | `database-migrations` (builders) |
| [superpowers](https://github.com/obra/superpowers), four skills copied here | 4 | `brainstorming` (main chat), `test-driven-development`, `writing-plans`, `verification-before-completion` |
| [Trail of Bits](https://github.com/trailofbits/skills) | 4 | `security-worker`: diff review, Semgrep, CodeQL, SARIF parsing |
| [Anthropic](https://github.com/anthropics/claude-plugins-official) | 1 | `frontend-design` |

The Playwright and Context7 plugins are installed too. They add tools, not skills. The Trail of Bits and `frontend-design` plugins are installed switched off, and workers read copies of their skills from `harness/skill-library/` by path. Counts are as of December 2026 and can change when a source updates.

"Builders" are engineering-worker, worker-sonnet and worker-opus. The orchestrator gets every card, since it names skills in its workers' briefs.

| Skill in this repo | Workers |
|---|---|
| `fix-issue` | builders, frontend, data |
| `adversarial-verify` | review, research |
| `better-tools` | builders, research |
| `explain-changes` | builders, writing |
| `productionize` | builders, review |
| `statistician` | builders, data, review |
| `3d-ui-optimizer`, `revamp-ui` | frontend |
| `cost-optimizer` | builders |
| `skill-sourcer` | research |

Every skill, when it is used and by whom: [docs/SKILLS.md](SKILLS.md).

### Installing one skill

**One skill**: drop its folder into `~/.claude/skills/` (personal) or `.claude/skills/` (project). Claude loads a skill by its `SKILL.md` and triggers it from the description.
Extra setup for single-skill installs: copy any agent files in a skill's `agents/` folder that have frontmatter into `~/.claude/agents/`. adversarial-verify ships none. It uses the harness `review-worker` and falls back to a `general-purpose` agent. Some skills use optional companions or script dependencies named in their SKILL.md.
