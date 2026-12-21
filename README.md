# mySkillsPublic

A Claude Code harness for coding work. The main chat only discusses and decides with you. Scoped workers do the work, and a separate worker checks each result before it counts as done. A usage guard stops runs before your plan limit and queues the rest for after the reset. One script installs everything into `~/.claude`, and one script puts your files back.

It adds 14 workers and an orchestrator that plans multi-step tasks. It also adds 14 skills written here and 9 copied from other authors. Ten of the 14 skills ship eval cases. They ran once so far, which is too few to claim a gain. The borrowed parts are credited under [Credits and licence](#credits-and-licence).

## Install and uninstall

```sh
git clone https://github.com/Alred-79/mySkillsPublic.git
cd mySkillsPublic
./install.sh        # into ~/.claude, or $CLAUDE_CONFIG_DIR if set
./uninstall.sh      # remove what install.sh added
```

Start a new Claude Code session to pick up the changes. Both scripts take `--config-dir DIR`, so you can try the harness in a scratch folder first. Before its first edit, the installer copies your `settings.json` and `CLAUDE.md` to a backup folder. Every change is recorded in a manifest. If nothing else touched those two files, uninstall puts them back byte for byte.

## Before you install

- The main chat can no longer use Read, Edit or Bash on your project itself. A hook refuses those calls and names the worker to use instead. Start Claude Code with `CLAUDE_MAIN_TOOLS=all` to keep the normal tools.
- The installer writes one marked block into your `CLAUDE.md`. Text outside the block is untouched.
- It sets `autoCompactWindow` to 433000 in `settings.json`, so the main session compacts at about 400k tokens. This replaces a value you already set. Uninstall puts your value back.
- It adds a status line that shows model and usage, only if you have none.
- It sets `skillOverrides` to name-only for 20 of the skills, so only their names load until a task needs them. An entry of yours for a skill wins. Uninstall removes the ones it added.
- The hooks run on every tool call.
- It installs plugins from their authors' sources over the internet. `--skip-plugins` leaves them out.
- An agent file of yours with the same name as one of these is moved to the backup folder. Uninstall puts it back.

## How the pieces fit

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/flow-dark.svg">
  <img src="docs/assets/flow-light.svg" width="100%" alt="Diagram of one request moving through the harness. The main chat sends work to a worker or an orchestrator, a review worker checks the result, and a usage guard watches every tool call.">
</picture>

Once installed, the files are laid out like this.

```text
~/.claude/
├── CLAUDE.md                  marked block of rules for every agent (from shared.md)
├── settings.json              hooks, status line, 400k session cap
├── agents/*.md                one per worker, with its model, context cap and tools
├── skills/*/SKILL.md          opened only when a task calls for it
└── harness/
    ├── rules/main.md          main chat rules for discussing, deciding, commissioning and wrapping up
    ├── rules/routing.md       who does what, briefs, scouting and when to verify (main chat and orchestrator)
    ├── rules/subagent.md      follow the brief, short returns and handoffs (workers and orchestrator)
    ├── cards/*.md             one per worker that gets skills, the skill cards that say when to use each of its skills
    ├── guard/                 usage guards, router (spawn limits, main-chat tool limit), project-files hook, save reminders, job queue (cq), wrap-up hook
    └── bin/cheap-agent        low-cost Haiku chat, about 3k tokens
```

Every file the installer touches, and why it is not a plugin, is in [docs/HARNESS.md](docs/HARNESS.md).

## Workers

| Model | Workers |
|---|---|
| Haiku | `Explore` (local search), `worker-haiku` (small edits) |
| Sonnet | `worker-sonnet` (implementation), `engineering-worker`, `frontend-worker`, `data-worker`, `writing-worker`, `research-worker` (reports), `web-researcher` (lookups), `browser-worker`, `vercel-worker`, `review-worker` (tries to refute results) |
| Opus | `worker-opus` (hard bugs, design), `security-worker` |

The installer also adds `orchestrator` (Opus), a subagent the main chat sends any multi-step task to. It designs a plan for that task, runs workers, helpers and a verifier, and returns a short report. The `adversarial-verifier` agent comes with the `adversarial-verify` skill. That makes 16 agents installed.

`harness/bin/cheap-agent` is a launcher, not a worker. It starts a plain low-cost Haiku conversation, about 3k tokens at first load, with web search and file read, write and edit. It loads no user settings, so the usage guard does not run in it.

## Skills

The 14 written here, 10 of them with an `evals/` folder.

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
| [save](skills/save/) | Shows you what was settled as a short list and records it in the project's files on your yes. The main chat runs it and you can type `/save` too |
| [quick](skills/quick/) | Type `/quick` before a prompt and the main chat does it itself, with no subagents |
| [think](skills/think/) | Type `/think` before a prompt to get three different directions at once, then one recommendation |
| [heavy](skills/heavy/) | Type `/heavy` before or during expensive work to lift the fast-usage and 8-at-once limits until the 5-hour window resets |

Also installed.

- Copied into [skills/third-party/](skills/third-party/) are `codebase-design`, `prototype`, `writing-for-agents` and `grilling` (Matt Pocock), `database-migrations` (ECC) and four of superpowers' skills (`brainstorming`, `test-driven-development`, `writing-plans`, `verification-before-completion`).
- Plugins come from Trail of Bits and Anthropic. The skill plugins are installed switched off, and workers read copies from `harness/skill-library/`. Playwright and Context7 add tools to the workers that use them.

[Which worker gets which skill](docs/SKILLS.md) · [What each skill does, and installing just one](docs/REPO-SKILLS.md)

## What changes after you install it

- Workers compact at 100k to 200k tokens depending on the model. One that nears its limit ends with a handoff block, and a fresh worker of the same tier finishes. The main session compacts at 400k, and a hook reminds it to save first at 350k and 390k. Type `/compact yes` to approve the waiting save and compact in one go.
- At 90% of the 5-hour window or 95% of the week, a guard blocks new workers and asks for a handoff note. The `cq` job queue starts a new run from that note after the reset.
- If 30% of the 5-hour window goes within 30 minutes (40% when the Fable model is in use), the guard blocks new workers, test runs and queued jobs. It also pauses running `claude -p` runs. A ninth subagent or run at once needs your yes. Agents started by a Claude Code workflow are not counted. Anything going past 30 minutes is reported. `/heavy` lifts the block and the limit of eight until the window resets.
- A separate worker checks results before the main chat calls them done. This covers multi-file or risky code, security work, research you will act on and anything you publish. The rules hand `review-worker` the artifact and the builder's source list, not the conclusion. It opens those sources and runs on Sonnet. It runs on Opus only for security, risky or public work.
- Normal work gets one full check. Important work gets two at once, one against the sources and one by another method. Then come up to two rounds that recheck only what changed. It stops there unless you ask to iterate.
- After a prompt that used workers or many tool calls, every turn end but a save's gets a wrap-up, even while work is still running. Each wrap-up replaces the last and covers the run so far. It says what you asked, the latest result, what is still running and what needs you. Read only the latest.
- The main chat discusses, decides and commissions. One step, or one build plus one check, goes to one worker and then one `review-worker`. A task with more pieces, gathering first or rounds of iteration you asked for goes to one `orchestrator`, which plans it. Independent features go to one orchestrator each.
- A hook limits the main chat to delegating, messaging agents, asking you, running skills and plan mode. It refuses its other tools and names the worker to use. You shape a spec by talking, and it is built once you have agreed to it and asked for the build.
- When a topic is settled, the main chat shows you one numbered list. It holds what needs your call, with a recommendation, then what was decided, dropped or kept for later. Answer `yes` or by number. Only then is it written to `docs/PROJECT.md`, `docs/STATE.md` and `docs/specs/`. The write is a local git commit of those files. A changed decision is replaced, so later plans do not see the old one. Every new session gets the first two files from a hook.
- If another chat saved to the project after your list was made, nothing is written and the list is made again from the notes as they are now. [HARNESS.md](docs/HARNESS.md#project-files-and-save) says which of this is enforced by code and which is only instructed.
- Work goes to the cheapest worker that can do it. There are 14 workers on Haiku, Sonnet or Opus, each scoped to one kind of job. A hook refuses `general-purpose` calls and web lookups on Opus, and names what to send instead. Vercel work goes to `vercel-worker`, which alone loads the Vercel MCP server. A job for your other connected apps (Gmail, Drive) goes to Claude Code's own `general-purpose` agent on Sonnet. No worker here has those tools.
- The installer writes a short card for each installed skill. A card says when to use the skill and how it fits with the others. A hook hands each worker its own cards as it starts, and the worker opens a skill when a step calls for it.

## Requirements and limits

- This is a one-author setup. It is new and has not been measured against plain Claude Code.
- Python 3 and the `claude` CLI on your PATH. Without the CLI, plugins are skipped and their skills get no card.
- The save and compact hooks were tried on Claude Code 2.1.346 and 2.1.353. No minimum version is claimed.
- The queue scheduler ships as a macOS launchd job, and notifications use `osascript`. On other systems the installer prints a cron line that runs `cq tick` every 5 minutes. Notifications are skipped there. The repo documents no other Linux or Windows steps.
- Semgrep and CodeQL scans need those two programs, which you install separately.
- The guard and queue are built for plans with 5-hour and weekly limits. An account billed per token has no windows, so the guard never blocks and queued jobs start right away.
- The 400k main-session cap needs a model whose context window is larger than 400k.
- The installer's tests do not cover signing in, the scheduler running jobs, or live agents and hooks inside a real session.
- Every skill written here except `save`, `quick`, `think` and `heavy` ships eval cases, each run once and without a benchmark, so no skill has a measured gain. Claims that were corrected are logged in [docs/ACCURACY.md](docs/ACCURACY.md).
- Plugins install from their authors' sources and can change when those update.

## Credits and licence

This repo is [MIT](LICENSE). It builds on skills from [superpowers](https://github.com/obra/superpowers), [Matt Pocock](https://github.com/mattpocock/skills), [Everything Claude Code](https://github.com/affaan-m/ECC) (ECC) and [Trail of Bits](https://github.com/trailofbits/skills). Its working rules are inspired by [guidelines distilled from Andrej Karpathy's posts](https://github.com/multica-ai/andrej-karpathy-skills).

The skills in [skills/third-party/](skills/third-party/) are copied, with a few edits listed there, from [mattpocock/skills](https://github.com/mattpocock/skills) (MIT, Matt Pocock), [affaan-m/ECC](https://github.com/affaan-m/ECC) (MIT, Affaan Mustafa) and [obra/superpowers](https://github.com/obra/superpowers) (MIT, Jesse Vincent). Four of the superpowers skills are included, so this harness includes parts of superpowers. Each folder keeps its author's LICENSE, and [skills/third-party/README.md](skills/third-party/README.md) records the source commits.

Plugins install from their authors under their own licences. Anthropic's plugins come from an Apache-2.0 marketplace and Trail of Bits is CC-BY-SA-4.0. See [docs/HARNESS.md](docs/HARNESS.md).

Editing this repo? Start with [CLAUDE.md](CLAUDE.md).
