# History

For looking back only. Nothing here is current; do not plan from it.

## 2026-12-20 Checking rounds
Was: orchestrator rule "Stop at 1 clean round (no blockers or majors), 4 rounds, or churn"; each round a full review (source agents/orchestrator.md before commit dc9d389). Later versions, also replaced: two checks normally and three for important work, at most 3 per version (dc9d389).
Now: one full check, two for important work, then up to 2 changes-only rounds (specs/checking-and-cost-rules.md).
Why: the review-rounds study found most later findings were in changed parts and the rest were caught by a different method.
