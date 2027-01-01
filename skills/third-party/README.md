# Third-party skills

Copied unchanged from their authors, except where noted below. On 2026-12-26 the lines in `brainstorming`, `codebase-design` and `grilling` that start a subagent were edited to name the agent type and model. On 2026-12-31 the `codebase-design` Relationships section was cut, since it repeated the glossary. Each folder carries the author's LICENSE. The installer puts them in your skills folder next to this repo's own.

| Skill | Source | Path there | Commit | Licence |
|---|---|---|---|---|
| `codebase-design` | github.com/mattpocock/skills | skills/engineering/codebase-design | 8497ce4 | MIT, Matt Pocock |
| `prototype` | github.com/mattpocock/skills | skills/engineering/prototype | 8497ce4 | MIT, Matt Pocock |
| `writing-for-agents` | github.com/mattpocock/skills | skills/productivity/writing-for-agents | 8497ce4 | MIT, Matt Pocock |
| `grilling` | github.com/mattpocock/skills | skills/productivity/grilling | 49dd158 (v1.3.1) | MIT, Matt Pocock |
| `database-migrations` | github.com/affaan-m/ECC | skills/database-migrations | 4adeee6 | MIT, Affaan Mustafa |
| `brainstorming` | github.com/obra/superpowers | skills/brainstorming | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `test-driven-development` | github.com/obra/superpowers | skills/test-driven-development | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `verification-before-completion` | github.com/obra/superpowers | skills/verification-before-completion | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |
| `writing-plans` | github.com/obra/superpowers | skills/writing-plans | 22f0b46 (v7.0.2) | MIT, Jesse Vincent |

The superpowers skills are the four the workers and the main chat use, copied instead of installing the whole plugin (which also adds a session-start prompt and skills nothing here uses). They may still mention `superpowers:` skills that were not copied (such as `writing-skills`); those references do not resolve, and `fix-issue` covers debugging. Two are edited by line (2026-12-18 and 2026-12-19) so they work in this harness:

- `writing-plans`: plans save to `docs/plans/<name>-code.md`, named after the spec, not to `docs/superpowers/plans/` (path changed 2026-12-20), and tasks cite requirement numbers; the subagent-driven option and the execution-choice question are cut, and the skill ends by reporting the plan's path. On 2026-12-19 its three mentions of skills that are no longer copied (`using-git-worktrees`, and `executing-plans` twice) were cut or replaced: the orchestrator, or the worker whose brief names the plan, carries it out.
- `brainstorming`: the description is narrowed to open-ended new work; a worker builds any spike with `prototype`; after approval the main chat commissions the work as usual instead of running `writing-plans`. On 2026-12-20: a small change gets a short design in the chat and no spec; a project's spec goes to `docs/specs/<name>.md` (not `docs/superpowers/specs/`) through the `save` skill, as a Draft that is neither written there nor committed until the user says yes, with numbered WHEN/THEN requirements; the builder check reads that draft copy; and the build starts only when the user asks for it. On 2026-12-28: a question left open no longer keeps the spec a Draft. On 2026-12-29: a spec names its right answers to check against, and is shown with up to 5 scenarios that each cross requirements. A `superpowers:<name>` reference to a copied skill means the same skill installed as plain `<name>`.

`grilling` is copied, apart from that line, for one reason: the installed `loop-me` skill runs `/grilling`, and only the mattpocock-skills plugin had it. No worker card points at it, since it needs the user's answers.

`brainstorming` is not copied whole: its optional visual companion (`scripts/server.cjs`, `helper.js`, `frame-template.html`, `start-server.sh`, `stop-server.sh`, and `visual-companion.md`) was removed. A security review flagged `server.cjs` for trusting an auth token read from a file in the project tree, and the main chat, where `brainstorming` runs, has no way to start it. The lines of `SKILL.md` that offered the companion are cut.
