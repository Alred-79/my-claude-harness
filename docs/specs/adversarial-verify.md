# Spec: adversarial-verify

Status: implemented (SKILL.md is authoritative); evals specified, no results committed
Depends on: [evidence-protocol.md](evidence-protocol.md)

## Purpose

Generic adversarial verification of a previous agent's output: stress-test, verify, or
improve any deliverable (code change, research answer, plan/analysis) by dispatching a
fresh `review-worker` that must re-derive rather than agree. It gets an `informed` or a `blind` packet. (changed 2026-12-26)

Market position (researched 2026-07): the space is crowded but partitioned - blindness
exists code-only (superpowers requesting-code-review), refute-mandates exist inline-only
(GitHub doublecheck), claims-audits exist documents-only (fact-check v0.2 gist),
anti-groupthink panels exist without fix loops (agent-review-panel). **No skill combines
the reasoning-stripped packet + blind refuter + type routing + effort scaling + fresh-
verifier fix loop.**

## Files

```
skills/adversarial-verify/
  SKILL.md                        # orchestration procedure
  evals/                          # colocated evals (layout per evidence-protocol.md):
    evals.json                    #   cases; fixtures/ = seeded artifacts + clean controls;
    fixtures/  expected.md        #   expected.md = planted-defect ground truth
```

The verifier is `agents/review-worker.md`, the one checker in the harness. The skill ships no agent file of its own. (changed 2026-12-26)

Fallback rule (portability): if the `review-worker` agent type is unavailable,
dispatch a `general-purpose` subagent with steps 3 and 5 of SKILL.md in its brief, told to try to refute each claim and to edit nothing.

## Flow

1. **Packet extraction (blindness mechanism).** Orchestrator distills the target output
   into a verification packet: numbered claims (evidence-protocol assertion rows), the
   artifact (diff / file paths / answer text), output type. **No reasoning, no "because"
   from the original agent.** Second-order defense (from fact-check v0.2): the verifier
   must build searches/queries from claim metadata, never from the artifact's framing
   language.
2. **Risk triage.** Rank claims by blast-radius-if-wrong (high/medium/low in the ledger);
   verification effort follows ranking.
3. **Stage 1 - audit.** Dispatch `review-worker` with an `informed` or `blind` packet, picked by the table in SKILL.md. Type routing:
   code → read actual files, run tests, reproduce; factual → independent search, check
   dates/versions against today; analysis → hunt unstated assumptions, contradictions,
   strongest ignored alternative. **Registry/existence sub-route (under factual):** for
   any claim that a package/tool exists or is maintained, resolve the exact name against
   the live registry (npm/PyPI/crates.io/pkg.go.dev/Maven) and paste the HTTP status +
   an observed payload value (last-release date, archived flag); a name that does not
   resolve is `refuted`, not `unverifiable`. When the packet ships a verification recipe
   (an assertion row carrying the exact command to re-run - as better-tools does), the
   verifier executes it and diffs the observed value against the claimed one. Verdict statuses per evidence protocol, including the
   **disputed vs unverifiable** split. **Counterexample synthesis:** to refute, construct
   the concrete failing input/command/scenario - an argument can be wrong, a reproducible
   counterexample can't. Effort scaling: 1 verifier default; `high` → 3 lenses (accuracy /
   freshness / groundedness), 2-of-3 to pass, severity escalates when 2+ lenses agree.
4. **Stage 2 - full-output review** (only if stage 1 passes). Verifier sees the original
   verbatim; checks overclaiming, hedges hiding failures, material omissions, and the
   named cross-claim patterns (citation padding, hotspot cluster, authority mask).
5. **Verifier self-check.** Any NEW finding the verifier introduced is itself re-verified
   (guards verifier hallucination - borrowed from agent-review-panel's post-judge gate).
6. **Verdict.** PASS/FAIL + findings + **unverified-surface report** (what could not be
   checked and why - residual risk stated, never implied clean). Freshness-sensitive
   claims get expiry tags. Outcomes append to the calibration log.
7. **Fix loop.** On FAIL: orchestrator fixes, rebuilds packet, dispatches a **fresh**
   verifier (never reuse - anchoring). Max 3 rounds; then report surviving findings
   honestly. Final report bans "should work / probably / seems" phrasing.

## Verifier agent hardening

The `review-worker` prompt says to try to prove the work wrong. Agreeing earns nothing and an untested claim is not confirmed. In both packets the builder's reasoning is not evidence. Its tools are Read, Grep, Glob, Bash, Write, Agent, WebSearch, WebFetch and ToolSearch. It can write files and run code, so the rule not to edit the work under review rests on its prompt. It runs on `sonnet`, or `opus` for security and data loss reviews, at `effort: high`. A cross-model verifier for decorrelated blind spots is an idea only. (changed 2026-12-26)

## Invocation

`/adversarial-verify [target] [effort]` - no target = last substantive deliverable.
Callable from other skills as an optional closer (fix-issue and revamp-ui both chain into it).

## Evals & testing plan

Eval architecture (artifacts in `evals/`; shared rules in
[evidence-protocol.md](evidence-protocol.md)): seeded-defect artifacts + **clean
controls**. Metrics: recall on planted defects, false-positive rate on clean inputs,
per-defect-category breakdown - golden answers are correct here, the defect list IS
ground truth. Graded **pass^k** (a verifier that catches the bug 1-in-3 runs is a
broken gate), ≥3 reps, deterministic grading throughout; negative controls are
non-optional (a verifier that flags everything is useless).

TDD cycle - RED: baseline a verifier-less agent on the fixtures (planted stale fact,
subtle bug, overclaim), document rubber-stamp rationalizations verbatim. GREEN: skill
catches all seeded errors, blesses the clean controls. REFACTOR: counter each observed
rationalization in the verifier prompt.
