# Spec: checking rounds and cost rules

Status: Agreed 2026-12-20

Built (commits 7d55b3a..c0f1f3e). Agreed 2026-12-20.

## Checking rounds (the owner's rule)
- R1. Normal work: round 1 is one full check that also runs the thing where it can. Then up to 2 rounds checking only what changed and similar spots nearby, stopping at the first clean one.
- R2. Important work (databases, money, security, deleting files, privacy, public): round 1 is two full checks in parallel by different methods. One reads it against its sources. The other runs it for real or attacks it (code), rechecks sources and figures (research), does a cold hostile read (writing) or plays it (games). Then the same up-to-2 changes-only rounds.
- R3. At the round limit an orchestrator stops patching and lists what's open, and more rounds need the user's yes (you, 2026-12-25). A failed round-1 check is run at most 3 times in total (you, 2026-12-23). A rewrite restarts the count.
- Why: the 39-series review-rounds study (research/review-rounds-2026-12-20/REPORT.md, kept outside the repo). About 3 in 4 later findings were in changed parts. About 1 in 4 were missed from the start and caught mostly by a different method. In 42 of 50 cases the second method was knowable from the kind of work at the start.
- Rejected: four full rounds; whole/fixes/whole in sequence; one checker doing both methods; parallel full checks for all work.

## Cost rules
- R4. Reviewers use Opus only for security and data loss work, and Sonnet otherwise (you, 2026-12-25). A private artifact is not public and gets one full check, not two parallel ones, unless the work is public (agreed 2026-12-21). Checkers open the builder's listed sources instead of re-deriving everything. Why: the map run cost about twice what it should; Opus checks were a third of its cost, repeat full checks 35%.
- R5. Every task except a save and a single read-only lookup goes to one orchestrator, small jobs included, which runs its own check rounds and returns one report (you, 2026-12-24).
- Rejected: an 8-workers-per-orchestrator cap; "don't start on something still being changed" (snapshots are fine). Keep cheap-agent.
- R6. Speed rules: reviewers run only the tests related to the change, and the builder runs the full suite once before the commit (you, 2026-12-25). Other workers run only the tests that cover their area. The orchestrator runs the full suite once at each round gate, and once more after any fix made at the gate. A worker whose brief does not say an orchestrator runs the full suite at the gate runs it once at the end. Orchestrators launch independent steps together and split a large build across 2 or 3 workers that own separate files. Why: 8 orchestrator runs (6.8 h) spent 16% of the time in full test-suite runs and long serial chains, and a token audit on 2026-12-24 counted 36 full-suite starts by 24 agents in one build. Not: changing models (speeds were similar).
- Measured result (2026-12-21): the same map run took 52 minutes with 15 agents (6 on Opus) before the speed rules, and 22 minutes with 9 agents (0 on Opus) after.

## Bloat cuts (done)
- Turned off, not uninstalled: superpowers, mattpocock-skills, fp-check, sharp-edges, understand-anything and the six 3D/web packs. Kept static-analysis and differential-review.
- Copied only `grilling` into skills/third-party.
- MEMORY line trimmed, evidence-protocol copies trimmed, compaction bug fixed (compacted subagents now get their own rules).
- Not approved: lowering the 15-spawn limit, merging engineering-worker into worker-sonnet (waits for the trial week).

## Start-load cuts (done, f9f3284; effort 4ccb747)
- Canva and Gamma blocked in Claude Code only, through `deniedMcpServers`. The Calendar and Claude Docs connectors stay on (the owner named only Canva and Gamma).
- Every skill except save, brainstorming and grilling is name-only through `skillOverrides`. Plugin skills cannot be hidden, so the earlier 39-45k estimate was wrong.
- `vercel-worker` has its own Vercel connection, loaded only for that agent. claude.ai Vercel is blocked in `deniedMcpServers` (2026-12-21) after a passing signed-in background test. Vercel goes only to `vercel-worker`; if it reports no sign-in, the owner re-runs `claude --agent vercel-worker`, then `/mcp`, then Authenticate.
- Result: a fresh chat in an empty project started at about 59.9k tokens, then 57.9k after the cuts above; with the plugin skills moved out (below) and claude.ai Vercel blocked it is about 39.2k (measured 2026-12-21).
- Plugin skills out of the main chat, kept for workers (you, 2026-12-21; commits 43fbd4d, fa450eb, 462ab19). 14 plugins are off, not uninstalled: figma, gsap-skills, taste-skill, frontend-design, skill-creator, conductor, telegram and the 7 trailofbits plugins. `syncClaudeAiSkills` is false. Their skills are copied to `~/.claude/harness/skill-library/`, which Claude Code does not auto-load; the installer builds it from the local plugin cache, so no third-party content is in the repo (licences).
- Library readers (pointers say paths are relative to the skill folder and to skip a missing file, 4da8f7f; Apps: workers get the file-skill pointer from a card file, so the orchestrator hook text is untouched, 7d4dd99): frontend-worker reads gsap and taste; writing-worker, data-worker and worker-sonnet read the pdf, docx, xlsx, pptx and docs skills; security-worker and review-worker read trailofbits. Kept on: playwright, context7, security-guidance, warp. ralph-loop and code-review are turned off in the author's install.
- Rejected: `skillOverrides` for plugin skills (it does not apply to marketplace plugin skills).
- Figma removed from the harness entirely (you, 2026-12-21; commit 43fbd4d): plugin off, claude.ai Figma in `deniedMcpServers`, every harness mention removed.
- Rejected: Vercel as a normal user-level server (loads in the main chat); `disable-model-invocation` (blocks preloading).
- Effort per agent (you, 2026-12-21): every worker runs at `effort: medium` in its agent file, Opus, Sonnet and Haiku alike. Orchestrator, review-worker, security-worker and adversarial-verifier have `effort: high` in their frontmatter.

## Open
- Stale wording still to fix: docs/HARNESS.md:49 omits the changed-list reviewers get; routing.md dropped "well trodden"; docs/ACCURACY.md:120-121 old round wording; orchestrator hook text is at 9,989 of 10,000 characters.
