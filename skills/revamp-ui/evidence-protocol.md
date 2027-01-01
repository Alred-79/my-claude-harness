# Spec: Shared Evidence Protocol

> Run-time part of the evidence protocol. The full text (history, eval fixtures, eval rules) is docs/specs/evidence-protocol.md in the My Claude Harness repo.

Status: approved design, pre-implementation
Applies to: all skills in this repo (adversarial-verify, fix-issue, revamp-ui, statistician,
productionize, cost-optimizer, better-tools, skill-sourcer, explain-changes,
3d-ui-optimizer)

Assertion `id` prefixes registered: `A` claims (adversarial-verify), `H` hypotheses
(fix-issue), `D` dials/contract terms (revamp-ui, statistician tier), `P` productionize findings/fixes/demonstrations, `C` cost-optimizer
findings/estimates, `T` better-tools recommendations, `S` skill-sourcer recommendations,
`E` explain-changes brief claims, `V` 3d-ui-optimizer visual claims (tier choice, captured
frames, measured counts).

## The output-dominance rule (binds every skill)

A skill exists to make the output better than a plain capable model would produce on its own, never worse. A rule that makes the model say less, or worse, than it naturally would, in order to look distinct, is a defect, not a feature. Two corollaries bind every skill in this repo:

1. **Scope bounds effort, not speech.** A skill's routing and lane rules ("that is another skill's job") say where this skill spends its effort, never what it is allowed to say. If you notice something important outside the lane while working, surface it in a line and point to the right skill, the way productionize leaves "a one-line pointer" to code-audit. Never withhold a useful observation to keep a clean boundary.
2. **Ceremony scales to the task.** Ledgers, interviews, and multi-phase machinery earn their place per input. A trivial input gets a proportionate response, following fix-issue's "do not over-ceremony a typo" and revamp-ui's "do not stall a user who already delegated." Structure that costs the reader more than it returns is cut.

The delta a skill encodes is what its instructions concentrate on, never a subtraction from what the model already does well.

## The assertion record

Ledgers are markdown files with a table (human-readable, greppable, no tooling required).
Each assertion row:

| Field | Values | Notes |
|---|---|---|
| `id` | A1, H2, D3... | prefix by kind: A=claim, H=hypothesis, D=dial/contract term |
| `assertion` | free text | one checkable statement |
| `status` | `proposed` / `verified` / `refuted` / `disputed` / `unverifiable` | disputed = credible evidence contradicts; unverifiable = no evidence found (these are different findings) |
| `evidence` | citation | file:line, command + output summary, URL + access date |
| `expiry` | date or `stable` | freshness-sensitive assertions get a re-check-after date |
| `risk` | high / medium / low | blast radius if wrong; drives verification effort ordering |

Rules all skills follow:

1. **Evidence is required for any terminal status.** No status change without a citation.
2. **`unverifiable` is a finding, never a pass.**
3. **Prediction before observation** (fix-issue): a hypothesis row records its predicted
   observation *before* the experiment runs; the evidence field records predicted vs actual.
4. **Ledgers persist in the repo being worked on** (e.g. `.evidence/` or a task-local file),
   surviving context compaction and sessions.

## Cross-session memory files

| File | Written by | Read by | Content |
|---|---|---|---|
| `bugs-learned.md` (repo-level) | fix-issue autopsy phase | fix-issue triage (grepped first: "seen this class before?") | root cause, bug class, discriminating evidence, why it was missed |
| taste profile (repo `.design/`, or user-level `~/.claude/.../taste-profile.md` from the main chat only) |  revamp-ui interview + every bolder/quieter correction | revamp-ui interview (pre-fills defaults) | dial history, aesthetic families chosen, corrections made |
| verifier calibration log | adversarial-verify | adversarial-verify (tunes skepticism) | claims that passed verification but later proved wrong |
| dataset gotchas (repo-level, `data-gotchas.md`) | statistician Phase 1/4 | statistician Phase 0 (grepped at start) | per-dataset traps confirmed once (grain, timezone, key duplication, definition quirks) |

Skill-local artifacts (NOT assertion ledgers, by design): statistician's implicit-test
counter and forking-paths deviation log are counts/logs, not assertions - they live
beside the ledger, and the chosen rigor tier is recorded as a `D` assertion row.

