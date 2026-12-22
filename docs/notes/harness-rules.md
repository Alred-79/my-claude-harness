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
- Every worker runs at effort medium, set in its agent file; orchestrator, review-worker, security-worker, adversarial-verifier stay high. Why: speed; workers had inherited high. Not: Sonnet and Haiku workers at high. (you, 2026-12-21)
- Cleanup after a change of direction: the orchestrator lists earlier-created, now unused items; a worker removes only what its run created. Applied migrations, shared config and unsure items stay, listed for the user. Rules: agents/orchestrator.md. (agreed, 2026-12-20)
- A command that mentions /heavy is refused unless it is a single plain grep or a git commit with quoted messages. Why: reviews kept finding ways past a shell parser. (assumed, 2026-12-20)
- Orchestrators list each step with what it needs first and launch every ready step in one message; a few minute piece stays in one worker; the main chat groups a request by files touched, one orchestrator per independent group. Why: about 70 recent runs launched in parallel only 4 times. (you, 2026-12-21)
- Wrap-up builder choices in bec1ca6, kept: main.md keeps "Use a table to compare several items"; a repeated notification is skipped only if it says "report was delivered"; with no turn start found the hook asks; any peer message starts a turn, only hand-backs count as work. (assumed, 2026-12-22)
- Approval rules (ba74152): repeat a call once when a refusal asks for it; never write "no retries" in a brief; installs and pushes are asked once, directly; prepare a save only after any orchestrator writing to the project returns. A command still to run is no save entry; if unapproved, ask once, never in the same message as a save list. Repeat a blocked step without asking only as the block itself says. (assumed, 2026-12-22)
