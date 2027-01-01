---
name: better-tools
description: Scan a whole app and recommend genuinely better libraries, tools, and dev-tooling - with every recommendation grounded in a live registry/health check, not model memory. Replaces hand-rolled code with mature libraries, swaps a library for a better successor, consolidates overlapping deps, modernizes deprecated/abandoned/EOL deps, and swaps dev-tooling (bundler, test-runner, linter, formatter, package manager). Multi-language, wide reach. Use this whenever the user asks "are there better libraries for this", "modernize our stack", "should we replace X", "what tools are we missing", "audit our dependencies for better options", "what's the modern way to do this now", or wants an outside-in look at what their project could swap in. Every proposal carries a re-runnable verification recipe and cites the observed value it was grounded on; the skill never writes a config or runs a migration - it proposes, a human applies.
---

# Better tools

Scan a whole app and recommend genuinely better tools: replace hand-rolled code with a library, swap a library for a better one, consolidate overlapping deps, retire deprecated/abandoned deps, swap dev-tooling. Wide reach, multi-language.

## The guardrails ARE the product (read this first)

The model already has the taste; what it skips is verification, and that discipline is the delta. It invents package names that do not exist, asking again does not catch them (the hallucinations are stable), and its memory of package health is stale. So **an unverified recommendation is worse than no recommendation**: only a live registry check counts. Every gate below turns a guess into evidence or drops it.

## What this skill does NOT do

- **It never applies anything.** Its only output is a human-readable proposal (Phase 3).
- **It does not scan the current tree for vulnerabilities.** That is code-audit and Socket. This skill applies its gates to the *proposed replacements*. If code-audit has already flagged the current deps, consume those findings; do not re-scan.
- **It does not do version-bump maintenance.** Renovate/Dependabot own "same package, newer version." This skill starts where their curated replacement lists end.

## Phase 0 - Whole-app inventory

Build the real surface first.

- **Languages and manifests.** Enumerate every package manifest and lockfile (`package.json` + lock, `pyproject.toml`/`requirements.txt`, `Cargo.toml`, `go.mod`, `pom.xml`/`build.gradle`, and so on). Record the language of each subtree.
- **Dev-tooling.** Identify the bundler, test runner, linter, formatter, package manager, and CI. These are recommendation targets too, often the highest-leverage ones.
- **Frameworks.** Note the framework(s) in play; framework-level moves carry the highest migration cost, so need the strongest grounding.
- **Call-site scan (the part models skip).** Do not stop at the manifest. Read what the app actually *does* and *where*: grep the call-sites a candidate change would touch (gates 4 and 5 use them).

Output: the concrete surface a recommendation would land on. Everything downstream cites it.

## Phase 1 - Candidate generation (wide, far reach)

Generate hypotheses widely across the ecosystem, per language; the gauntlet kills weak ones. Look for:

- **Hand-rolled code a mature library does better or safer** (a hand-written CSV/date/URL parser, a bespoke retry loop, an ad-hoc argument parser).
- **A library with a clearly better successor** (a maintained modern replacement for a legacy one).
- **Overlapping deps to consolidate** (two libraries doing the same job; keep one).
- **Deprecated / abandoned / EOL deps to replace** with a live successor.
- **Dev-tooling swaps** where the repo would benefit (legacy bundler to a modern one, a heavy test runner to a lighter one, several single-purpose tools to one unified tool).
- **Framework-level moves** where genuinely justified.

A candidate is not a recommendation until it survives Phase 2 intact.

## Phase 2 - The guardrail gauntlet (the product)

Each candidate must pass these six gates **in order**. A failure drops or demotes the candidate; a failed candidate is never shown as confident advice. Gates and their live sources: `references/guardrails.md`. Per-registry endpoints and not-found signals: `references/registries.md`; read it before running gate 1 or 2.

**Gate 1 - Existence. Suppress-on-unverifiable, NOT demote.** Before a package name is ever shown, confirm it against the live registry (npm / PyPI / crates.io / pkg.go.dev / Maven Central). Handle each registry's *distinct* does-not-exist signal (a 404, an empty version list, a `numFound: 0`, a non-200).

- If the name resolves, proceed to gate 2 carrying the observed response value.
- If the name does **not** resolve, **suppress it outright.** Do not demote it, do not show it with a caveat: the user can still copy it into a manifest.
- **If the registry itself is unreachable, emit NO package-name recommendations for that ecosystem, and say so.** Never fall back to model memory. Never render an existence-unverified name, even demoted. "I could not reach PyPI, so I am not recommending any Python packages this run" is the correct output; a plausible-but-unchecked name is not.

Demotion is only ever for gates 2 and 6 acting on a package whose name already resolved - a *real* package with stale or thin health data. An unverifiable *name* is suppressed, full stop.

**Gate 2 - Freshness / health.** Reject or flag candidates that are archived, abandoned, EOL, single-maintainer, or long past their last release. Ground this on live health sources, never model memory: deps.dev and OpenSSF Scorecard (maintenance and security-practice signals), ecosyste.ms (last release, archived flag, dependents count, bus factor), Socket (behavioral supply-chain risk). Capture the observed value you keyed the decision on ("last release 2019-03-14", "archived: true") as the receipt.

**Gate 3 - Stdlib-and-existing-deps-first.** Before recommending anything new, check whether the language stdlib or a dependency already in the manifest does the job. This is the "You-Don't-Need-X" check: a hand-rolled deep-clone when the runtime now ships `structuredClone`, a date library when the stdlib date API covers the actual usage, a left-pad when the language has padding built in. A candidate that fails this gate converts into a *subtractive* recommendation, which is usually the better finding.

**Gate 4 - Repo-benefit grounding.** Read the code at the Phase 0 call-sites. Recommend only where *this* repo benefits, visibly at a real call-site; no generic "X is better than Y". A nicer candidate touching code that does not exercise the difference is dropped.

**Gate 5 - Migration-cost quantification.** Never present a swap as free. Count the affected call-sites (you already have them), list the breaking changes, and estimate effort. An unquantified cost makes the item unrankable.

**Gate 6 - Anti-hype.** Down-weight the trendy-but-unproven. Require adoption and maintenance evidence (Scorecard activity, dependents count, release cadence) before surfacing a young project, and cross-check against a "hold"-style signal. This gate demotes a real but immature package rather than dropping it, and states the demotion with its evidence.

## Phase 3 - Ranked proposal (never auto-apply, with a volume floor)

Emit a prioritized list. Each surviving item carries:

- **The change** - concretely, from what to what.
- **The grounded evidence, carrying its receipt.** Existence and health, expressed as the *observed value*, with the fetch date, not just a URL: "ecosyste.ms reports last release 2019-03-14, archived: true (fetched 2026-07-20)", never "see ecosyste.ms". The verifier diffs against it.
- **The repo benefit** - the specific call-sites that improve, from gate 4.
- **The migration cost** - affected call-sites, breaking changes, effort, from gate 5.
- **A confidence.**

**Rank by benefit ÷ migration-cost.** Then apply a **benefit-threshold floor and a top-N cap**: anything below the floor is *dropped*, not merely ranked lower, with an affordance - "N more opportunities fell below the benefit threshold; ask to see them." Ship a short list of high-confidence, high-benefit swaps, not an exhaustive dump.

**Never-auto-apply is airtight.** The only artifact this skill produces is the human-readable proposal above. It does not write a tool config (`renovate.json`, `rewrite.yml`). It does not invoke an apply tool. It does not emit a runnable install/migration command *as its action*. It *may* quote the exact Renovate or OpenRewrite recipe inside the proposal text, clearly marked "for you to run"; triggering it is out of scope, always.

## Closing - chain adversarial-verify (the spine, not optional)

Emit each recommendation as a `T`-prefixed assertion row in the evidence ledger (`.evidence/` in the target repo, per evidence-protocol.md). Each row carries its live-source citation as `evidence`, an `expiry` (health data goes stale, so a re-check date is mandatory), and a **verification recipe**: the exact registry/health command to re-run.

Then chain **`REQUIRED (if available): adversarial-verify`** on the recommendation packet. Its registry/existence sub-route executes each recipe independently and diffs the observed value against your claim. If it is not installed, run the verification recipes yourself before presenting and diff the same way. The independent re-check is mandatory.

A candidate that could not be checked (registry unreachable, health source down) is recorded with the protocol's `unverifiable` status. That is a finding, never a silent pass, and per gate 1 it means the *name* was suppressed, not shown.

Also chain **code-audit / productionize** when a recommended swap carries security or operational implications, and consume code-audit's existing-tree findings rather than re-scanning current deps.

## Honest scope

A scan-and-propose skill (its evals are specified, but no results are committed yet). Gates run by hitting live registries and public HTTP health APIs with Bash and WebFetch; no external tooling to install. Never-auto-apply is a hard constraint the user cannot override. Every health and existence claim shown cites a live source with a fetch date.
