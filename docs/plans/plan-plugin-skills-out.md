# Plan: plugin skills out of the main chat, one plugin removed

Spec: the brief from main (2026-12-21). User words: "if workers are using the pdf word excel stuff it doesn't need to be in the main chat at all, don't test just get it out of main file, get GSAP plugin out of main file, its for a frontend worker. and the other plugins too get them out."

Approved: change real ~/.claude and this repo; local commit only, no push, no Co-Authored-By/Claude lines, grep diff for emails and absolute home paths. Back up replaced live files to ~/.claude/backups/plugin-skills-2026-12-21/. Never stage files this run did not change; leave docs/plans/plan-usage-reset-continue.md alone. Keep playwright, context7, ScheduleWakeup, Workflow. Orchestrator hook text is full (9,986/10,000): pointers go in agent files or routing.

Baseline: fresh main chat 57,939 tokens; plugin skills 9.6k (anthropic-skills 3.6k, one design plugin 2.6k, gsap 1.1k, others ~2.3k).

## Steps
1. Context, in parallel (done when both report):
   - a. claude-code-guide: is there a per-chat way to hide plugin skills from the main chat only; is anthropic-skills a plugin or claude.ai-synced (syncClaudeAiSkills); does agent frontmatter `skills:` load a skill for a disabled plugin.
   - b. Explore (haiku): inventory of skill-bearing enabled plugins and their skills and licences; where anthropic-skills lives; every mention of the removed plugin in ~/.claude and the repo (agents, rules, routing, hooks, installer, settings, ~/.claude.json mcpServers); how skills/third-party/grilling is handled; which agent files reference plugin skills.
2. Build, one worker (engineering-worker, skills: writing-for-agents): owns ~/.claude/settings.json, ~/.claude/agents/*, ~/.claude/harness/rules + routing, ~/.claude/harness/skill-library/, and the repo mirror (agents/, harness/, install.sh, README, docs). the removed plugin scrubbed; other skill plugins off (or sync off); skills copied to skill-library; frontend-worker and file workers pointed at them by path; licence-safe vendoring only; backups; tests; local commit.
3. Check: one fresh Sonnet review-worker, full check that runs things (measure fresh main chat, skill list free of plugin skills, frontend-worker can read a GSAP skill, file worker can read pdf, tests pass, no mention of the removed plugin left).
4. Up to two changes-only rounds: minimal-fix worker, then fresh review-worker, stop at first clean.

## Stop condition
Main chat measured below baseline with no plugin skill descriptions; workers can read their skills; tests pass; no mention of the removed plugin; commit made. Or round limit reached, open items listed.

## Status
- Step 1 done. Docs: skillOverrides does not affect marketplace plugin skills; no per-chat hide exists; disabling a plugin removes it from subagents too (frontmatter `skills:` skips missing ones). anthropic-skills = claude.ai-synced, on disk at ~/.claude/skills/synced/<uuid>/; switch is `syncClaudeAiSkills: false` in ~/.claude/settings.json.
- Inventory (own read): skill-bearing enabled plugins = the removed plugin (17, MCP), gsap-skills(8), taste-skill(1), frontend-design(1), skill-creator(1), conductor(1 + 4 cmds), telegram(2 + MCP, MCP failing: no bun), trailofbits insecure-defaults, supply-chain-risk-auditor, agentic-actions-auditor, static-analysis(3 + agent semgrep-scanner), semgrep-rule-creator, differential-review(+ agent adversarial-modeler), variant-analysis. No skills: ralph-loop, code-review, security-guidance, warp, playwright, context7 (leave on). 3D packs already off. a claude.ai connector for it is known; deniedMcpServers has Canva, Gamma.

## Decisions (assumed)
- Turn off every skill-bearing plugin above; sync off. Command-only/hook-only plugins stay on (report their listing cost as a user decision).
- No third-party plugin content vendored into the public repo; the installer copies from the local plugin cache / synced folder into ~/.claude/harness/skill-library when present.
- Trailofbits plugin agents copied into the library; security/review workers told to spawn general-purpose with that file when a skill names the plugin agent.
- Skill-card paths for trailofbits move to library paths (shorter, so the hook stays under 10,000).
- Its claude.ai connector added to deniedMcpServers.

- Step 2: dispatched (engineering-worker).
