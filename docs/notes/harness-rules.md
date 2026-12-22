# Harness rules

Decision lines moved out of PROJECT.md.

- Save workers: worker-haiku for plain saves, worker-sonnet when a save has a reversal, a spec change or a docs/work folder to sort. Why: the main chat words the entries; the worker only places them. (you, 2026-12-20)
- Checking rounds: one full check, then up to 2 changes-only rounds; important work starts with two full checks by different methods. Not: four full rounds. Details: specs/checking-and-cost-rules.md. (you, 2026-12-20)
- Checkers run on Sonnet; Opus only for security, risky changes or public work. A private artifact gets one full check, not two parallel ones, unless public. Details: specs/checking-and-cost-rules.md. (agreed, 2026-12-20; artifact rule 2026-12-21)
- Small jobs (one build plus its checks) skip the orchestrator; the main chat runs rounds 2-3 for a single-worker job. (assumed, 2026-12-20)
- Not adopted: an 8-workers-per-orchestrator cap; "don't start on something still being changed". (you, 2026-12-20)
- Start-load cuts: plugins off, not uninstalled; most skills name-only; Vercel only inside vercel-worker. Details: specs/checking-and-cost-rules.md. (agreed, 2026-12-20)
- Plugin skills are out of the main chat and kept for workers, read by path from `~/.claude/harness/skill-library/`. Why: only workers use them. Not: skillOverrides (it does not reach marketplace plugin skills). Details: specs/checking-and-cost-rules.md. (you, 2026-12-21)
- Figma is out of the harness entirely: plugin off, claude.ai Figma denied, no harness mention left. Why: the owner does not want it in the harness. Details: specs/checking-and-cost-rules.md. (you, 2026-12-21)
- Figma example lines removed from three of the owner's personal skills (outside this repo) stay removed. (assumed, 2026-12-21)
- Every worker runs at effort medium, set in its agent file; orchestrator, review-worker, security-worker, adversarial-verifier stay high. Why: speed; workers had inherited high. Not: Sonnet and Haiku workers at high. On main, not pushed or installed. (you, 2026-12-21)
- Cleanup after a change of direction: the orchestrator lists earlier-created, now unused items; a worker removes only what its run created. Applied migrations, shared config and unsure items stay, listed for the user. Rules: agents/orchestrator.md. (agreed, 2026-12-20)
