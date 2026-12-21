# mySkillsPublic

A Claude Code harness that includes skills from [superpowers](https://github.com/obra/superpowers), [Matt Pocock](https://github.com/mattpocock/skills), [Everything Claude Code](https://github.com/affaan-m/everything-claude-code) (ECC) and [Trail of Bits](https://github.com/trailofbits/skills), with working rules inspired by [guidelines distilled from Andrej Karpathy's posts](https://github.com/multica-ai/andrej-karpathy-skills). It adds 14 specialized workers, an orchestrator that plans multi-step tasks, and 14 skills of its own. Ten of those ship eval cases, run once so far, which is too few to claim a gain.

## How the pieces fit

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/flow-dark.svg">
  <img src="docs/assets/flow-light.svg" width="100%" alt="One request moving through the harness. The main chat discusses it with you and sends one step, or one build plus one check, to one worker and then one review-worker, or, when there are more pieces than that, to an orchestrator that plans the task and runs its own workers and reviews. Workers are the cheapest that fit (Haiku, Sonnet or Opus, each with its own skill cards and context cap). The result goes to review-worker, and at every turn end, even while work is still running, a Stop hook asks for one summary of every request. Underneath, a usage guard checks every tool call. Near the limit it blocks new workers, a handoff note is written, and after the reset the cq queue starts a new run from that note.">
</picture>

Which file does what, once installed:

```text
~/.claude/
├── CLAUDE.md                  marked block: rules for every agent  (from shared.md)
├── settings.json              hooks, status line, 400k session cap
├── agents/*.md                one per worker: model, context cap, tools
├── skills/*/SKILL.md          opened only when a task calls for it
└── harness/
    ├── rules/main.md          main chat: discuss, decide, commission, wrap up
    ├── rules/routing.md       main chat and orchestrator: who does what, briefs, scouting, when to verify
    ├── rules/subagent.md      workers and orchestrator: follow the brief, short returns, handoffs
    ├── cards/*.md             one per worker: when to use each of its skills
    ├── guard/                 usage guards, router (spawn limits, main-chat tool limit), project-files hook, save reminders, job queue (cq), wrap-up hook
    └── bin/cheap-agent        low-cost Haiku chat, about 3k tokens
```

Every file the installer touches, and why it is not a plugin: [docs/HARNESS.md](docs/HARNESS.md).

## Workers

| Model | Workers |
|---|---|
| Haiku | `Explore` (local search), `worker-haiku` (small edits) |
| Sonnet | `worker-sonnet` (implementation), `engineering-worker`, `frontend-worker`, `data-worker`, `writing-worker`, `research-worker` (reports), `web-researcher` (lookups), `browser-worker`, `vercel-worker`, `review-worker` (tries to refute results) |
| Opus | `worker-opus` (hard bugs, design), `security-worker` |

`orchestrator` (Opus) is a fifteenth agent file: a subagent the main chat sends any multi-step task to. It designs a plan for that task, runs workers, helpers and a verifier, and returns a short report.

`harness/bin/cheap-agent` is a launcher, not a worker: a plain low-cost Haiku conversation, about 3k tokens at first load, with web search and file read, write and edit. It loads no user settings, so the usage guard does not run in it.

## Skills

The 17 written here, 10 of them with an `evals/` folder:

| Skill | For |
|---|---|
| [adversarial-verify](skills/adversarial-verify/) | A blind second agent tries to refute a result |
| [fix-issue](skills/fix-issue/) | Reproduce a bug, find the cause, prove the fix |
| [explain-changes](skills/explain-changes/) | Brief a reviewer on a change before it ships |
| [productionize](skills/productionize/) | Failures that only show under real traffic |
| [cost-optimizer](skills/cost-optimizer/) | Cloud and LLM waste, found from the code |
| [better-tools](skills/better-tools/) | Better or maintained replacements for dependencies |
| [statistician](skills/statistician/) | Analysis that checks for leakage, bad joins and multiple testing |
| [revamp-ui](skills/revamp-ui/) | Redesign an existing UI against agreed settings |
| [3d-ui-optimizer](skills/3d-ui-optimizer/) | 3D and motion UI with the cheapest technique that works |
| [skill-sourcer](skills/skill-sourcer/) | Find a skill and safety-check it before installing |
| [save](skills/save/) | Keeps what you agreed in the project's files. The main chat runs it; you can type `/save` too |
| [quick](skills/quick/) | Type `/quick` before a prompt: the main chat does it itself, with no subagents |
| [think](skills/think/) | Type `/think` before a prompt: three different directions at once, then one recommendation |
| [agentview](skills/agentview/) | Type `/agentview`: every running agent on one screen, with warnings (idle, blocked, going in circles, no real work), estimated finish times and what to cut |
| [pause](skills/pause/) | Type `/pause`: every subagent in every chat waits at its next tool call and no new agent starts, with no model call |
| [unpause](skills/unpause/) | Type `/unpause`: the held agents carry on where they were |
| [heavy](skills/heavy/) | Type `/heavy` before or during expensive work: lifts the fast-usage and 8-at-once limits until the 5-hour window resets |

Also installed:

- Copied into [skills/third-party/](skills/third-party/): `codebase-design`, `prototype`, `writing-for-agents`, `grilling` (Matt Pocock), `database-migrations` (ECC), and four of superpowers' skills (`brainstorming`, `test-driven-development`, `writing-plans`, `verification-before-completion`).
- Plugins: Trail of Bits and Anthropic's. Playwright and Context7 add tools to the workers that use them.

[Which worker gets which skill](docs/SKILLS.md) · [What each skill does, and installing just one](docs/REPO-SKILLS.md)

## What changes after you install it

- **Context stays bounded.** Workers compact at 100k to 200k tokens depending on the model. One that nears its limit ends with a handoff block, and a fresh worker of the same tier finishes. The main session compacts at 400k, and a hook asks it to save first, at 350k and 390k.
- **The session stops before your plan limit does.** At 90% of the 5-hour window or 95% of the week, a guard blocks new workers and asks for a handoff note. The `cq` queue starts a new run from that note after the reset.
- **Background work cannot use up a window unnoticed.** If 30% of the 5-hour window goes within 30 minutes (40% when Fable is in use), new workers, test runs and queued jobs are blocked and running `claude -p` runs are paused. A ninth subagent or run at once needs your yes (agents inside a Workflow are not counted), and anything going past 30 minutes is reported. `/heavy` lifts the first two until the window resets.
- **Results are checked before they are called done.** For multi-file or risky code, security work, research you will act on, and anything you publish, the rules hand the artifact and the builder's source list (not the conclusion) to `review-worker`, which runs on Sonnet (Opus only for security, risky or public work) and opens those sources. Normal work gets one full check, important work two at once (one against the sources, one by another method), then up to two rounds of rechecking only what changed, and it stops unless you ask to iterate.
- **Read only the latest wrap-up.** After a prompt that used workers or many tool calls, every turn end gets a wrap-up, even while work is still running. Each replaces the last and covers the run so far: what you asked, the latest result, what is still running, and what needs you.
- **Uninstall puts things back.** Every change is recorded in a manifest. If nothing else touched them, `settings.json` and `CLAUDE.md` come back byte for byte.
- **The main chat only discusses, decides and commissions.** One step, or one build plus one check, goes to one worker and then one `review-worker`; a task with more pieces, gathering first or rounds of iteration you asked for goes to one `orchestrator`, which plans it; independent features go to one orchestrator each. A hook limits the main chat to delegating, messaging agents, asking you, running skills and plan mode, and refuses its other tools with the worker to use. Start Claude Code with `CLAUDE_MAIN_TOOLS=all` to lift the limit. When something is settled, it saves it and tells you in a line.
- **What you agreed survives compaction.** The main chat keeps your project's vision, decisions and features in `docs/PROJECT.md` and the work in hand in `docs/STATE.md`, and a hook adds both to every session. A reversed decision is replaced, so later plans do not see it; the old one goes to `docs/HISTORY.md`, which is never loaded. Each save is a local git commit of those files only, so a reversal saved on one branch applies to another once merged. The hook has not been tested in a live session, and a known Claude Code bug (#116941) may affect SessionStart context.
- **Work goes to the cheapest worker that can do it.** There are 14 workers on Haiku, Sonnet or Opus, each scoped to one kind of job. A hook refuses `general-purpose` calls and web lookups on Opus, and names what to send instead. Vercel work goes to `vercel-worker`, which alone loads the Vercel MCP server. A job for your other connected apps (Gmail, Drive) goes to Claude Code's own `general-purpose` agent, on Sonnet, because no worker here has those tools.
- **Each worker sees only the skills for its job.** The installer writes a short card for each one that is installed: when to use it and how it fits with the others. A hook hands each worker its own cards as it starts. The worker opens a skill when a step calls for it.

## Requirements and limits

- Python 3 and the `claude` CLI on your PATH. Without the CLI, plugins are skipped and their skills get no card.
- Semgrep and CodeQL scans need those two programs, which you install separately.
- The queue scheduler ships as a macOS launchd job and notifications use `osascript`. On other systems, use cron; notifications are skipped.
- The guard and queue are built for plans with 5-hour and weekly limits. An account billed per token has no windows, so the guard never blocks and queued jobs start right away.
- The 400k main-session cap needs a model whose context window is larger than 400k.
- The installer's tests do not cover signing in, the scheduler running jobs, or live agents and hooks inside a real session.
- Every skill written here except `save`, `quick`, `think`, `heavy`, `agentview`, `pause` and `unpause` ships eval cases, each run once and without a benchmark, so no skill has a measured gain. Claims that were corrected are logged in [docs/ACCURACY.md](docs/ACCURACY.md).
- Plugins install from their authors' sources and can change when those update.

## Credits and licence

This repo is [MIT](LICENSE). The skills in [skills/third-party/](skills/third-party/) are copied, with a few edits listed there, from [mattpocock/skills](https://github.com/mattpocock/skills) (MIT, Matt Pocock), [affaan-m/everything-claude-code](https://github.com/affaan-m/everything-claude-code) (MIT, Affaan Mustafa) and [obra/superpowers](https://github.com/obra/superpowers) (MIT, Jesse Vincent; four of its skills, so this harness is inspired by superpowers and includes parts of it). Each folder keeps its author's LICENSE, and [skills/third-party/README.md](skills/third-party/README.md) records the source commits. Plugins install from their authors under their own licences: Anthropic's plugins (Apache-2.0 marketplace) and Trail of Bits (CC-BY-SA-4.0). See [docs/HARNESS.md](docs/HARNESS.md).

Editing this repo? Start with [CLAUDE.md](CLAUDE.md).

## Install

```sh
git clone https://github.com/Alred-79/mySkillsPublic.git
cd mySkillsPublic
./install.sh        # into ~/.claude, or $CLAUDE_CONFIG_DIR if set
./uninstall.sh      # remove what install.sh added
```

Start a new Claude Code session to pick up the changes. Both scripts take `--config-dir DIR`, so you can try the harness in a scratch folder first. `--skip-plugins` leaves out the third-party plugins. Before its first edit, the installer copies your `settings.json` and `CLAUDE.md` to a backup folder.

Queued jobs run only while the queue scheduler is loaded. The installer prints the `launchctl` command for macOS; elsewhere, run `cq tick` from cron every 5 minutes.
