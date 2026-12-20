# Spec: checking rounds and cost rules

Status: built (commits 7d55b3a..c0f1f3e, local, not pushed). Agreed 2026-12-20.

## Checking rounds (the owner's rule)
- Normal work: round 1 is one full check that also runs the thing where it can. Then up to 2 rounds checking only what changed and similar spots nearby, stopping at the first clean one.
- Important work (databases, money, security, deleting files, privacy, public): round 1 is two full checks in parallel by different methods. One reads it against its sources. The other runs it for real or attacks it (code), rechecks sources and figures (research), does a cold hostile read (writing) or plays it (games). Then the same up-to-2 changes-only rounds.
- A failed round-1 check gets one retry. A rewrite restarts the count. At the limit: fix what is left, recheck blocker fixes, list what is open.
- Why: the 39-series review-rounds study (research/review-rounds-2026-12-20/REPORT.md, kept outside the repo). About 3 in 4 later findings were in changed parts. About 1 in 4 were missed from the start and caught mostly by a different method. In 42 of 50 cases the second method was knowable from the kind of work at the start.
- Rejected: four full rounds; whole/fixes/whole in sequence; one checker doing both methods; parallel full checks for all work.

## Cost rules
- Checkers run on Sonnet by default. Opus only for security, risky changes or public work. A private artifact is not public. Checkers open the builder's listed sources instead of re-deriving everything. Why: the map run cost about twice what it should; Opus checks were a third of its cost, repeat full checks 35%.
- Small jobs (one build plus its checks) skip the orchestrator. The main chat runs rounds 2-3 itself for a single-worker job (assumed; still open, see STATE).
- Rejected: an 8-workers-per-orchestrator cap; "don't start on something still being changed" (snapshots are fine). Keep cheap-agent.

## Bloat cuts (done)
- Turned off, not uninstalled: superpowers, mattpocock-skills, fp-check, sharp-edges, understand-anything and the six 3D/web packs. Kept static-analysis and differential-review.
- Copied only `grilling` into skills/third-party.
- MEMORY line trimmed, evidence-protocol copies trimmed, compaction bug fixed (compacted subagents now get their own rules).
- Not approved: lowering the 15-spawn limit, merging engineering-worker into worker-sonnet (waits for the trial week), turning off connectors.

## Open
- Stale wording still to fix: docs/HARNESS.md:49 omits the changed-list reviewers get; routing.md dropped "well trodden"; docs/ACCURACY.md:120-121 old round wording; docs/assets/flow-light.svg and flow-dark.svg say "loops review until clean"; orchestrator hook text is at 9,989 of 10,000 characters.
