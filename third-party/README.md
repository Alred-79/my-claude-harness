# Third-party skills

Copied unchanged from their authors, except where noted below. Each folder carries the author's LICENSE. The installer puts them in your skills folder next to this repo's own.

| Skill | Source | Path there | Commit | Licence |
|---|---|---|---|---|
| `codebase-design` | github.com/mattpocock/skills | skills/engineering/codebase-design | 8497ce4 | MIT, Matt Pocock |
| `prototype` | github.com/mattpocock/skills | skills/engineering/prototype | 8497ce4 | MIT, Matt Pocock |
| `writing-for-agents` | github.com/mattpocock/skills | skills/productivity/writing-for-agents | 8497ce4 | MIT, Matt Pocock |
| `database-migrations` | github.com/affaan-m/everything-claude-code | skills/database-migrations | 4adeee6 | MIT, Affaan Mustafa |
| `browser-qa` | github.com/affaan-m/everything-claude-code | skills/browser-qa | 4adeee6 | MIT, Affaan Mustafa |
| `brainstorming` | github.com/obra/superpowers | skills/brainstorming | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `executing-plans` | github.com/obra/superpowers | skills/executing-plans | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `finishing-a-development-branch` | github.com/obra/superpowers | skills/finishing-a-development-branch | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `receiving-code-review` | github.com/obra/superpowers | skills/receiving-code-review | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `requesting-code-review` | github.com/obra/superpowers | skills/requesting-code-review | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `test-driven-development` | github.com/obra/superpowers | skills/test-driven-development | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `using-git-worktrees` | github.com/obra/superpowers | skills/using-git-worktrees | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `verification-before-completion` | github.com/obra/superpowers | skills/verification-before-completion | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `writing-plans` | github.com/obra/superpowers | skills/writing-plans | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `subagent-driven-development/scripts/` (4 scripts only, not the skill) | github.com/obra/superpowers | skills/subagent-driven-development/scripts | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |

The superpowers skills are the nine the workers' menus and the main chat use, copied instead of installing the whole plugin (which also adds a session-start prompt and skills nothing here uses). `executing-plans` runs `../subagent-driven-development/scripts/` (`sdd-repo`, `sdd-workspace`, `task-brief`, `review-package`), so those four scripts are copied too and installed as a folder without a SKILL.md. Other skills may still mention `superpowers:` skills that were not copied (`subagent-driven-development`, `systematic-debugging`, `writing-skills`, `using-superpowers`); those references do not resolve, and `fix-issue` covers debugging. The three that routed to them are edited by line (2026-12-18) so they work in this harness:

- `writing-plans`: plans save to `docs/plans/<feature>-code.md`, not `docs/superpowers/plans/`; the subagent-driven option and the execution-choice question are cut, and the skill ends by reporting the plan's path and pointing to `executing-plans`.
- `executing-plans`: no handoff choice or `using-superpowers/references/` pointer, no "prefer subagent-driven-development" paragraph, and `systematic-debugging` became `fix-issue`.
- `brainstorming`: the description is narrowed to open-ended new work; a worker writes the design doc to `docs/specs/<feature>.md` (not `docs/superpowers/specs/`) and commits it, since the main chat cannot run git and a git worktree would miss an uncommitted spec, and builds any spike with `prototype`; after approval the main chat commissions the work as usual instead of running `writing-plans`. A `superpowers:<name>` reference to a copied skill means the same skill installed as plain `<name>`.

`brainstorming` is not copied whole: its optional visual companion (`scripts/server.cjs`, `helper.js`, `frame-template.html`, `start-server.sh`, `stop-server.sh`, and `visual-companion.md`) was removed. A security review flagged `server.cjs` for trusting an auth token read from a file in the project tree, and the main chat, where `brainstorming` runs, has no way to start it. The lines of `SKILL.md` that offered the companion are cut.
