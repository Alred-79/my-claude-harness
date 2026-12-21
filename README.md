# mySkillsPublic

The packs people already install, such as Matt Pocock's skills, Superpowers, Trail of Bits and the Karpathy rules, teach Claude Code how to code. Tools like CodeGraph help it find code. This harness builds on those packs, credited below, and goes a step further into how Claude Code runs. Your main chat only talks and decides, workers do the job, a separate worker checks it, and a usage guard keeps the whole run inside your plan limits. It also adds 14 custom skills of its own.

## What you get

| Feature | What it does for you |
|---|---|
| A main chat that only talks | A hook refuses the main chat's work tools and names the worker to use. The main chat stays small and keeps its attention on you |
| Workers and an orchestrator | 14 scoped workers on Haiku, Sonnet or Opus. An orchestrator plans any task with more than one step and runs the workers |
| Checking rounds | A separate worker tries to refute a result before it counts as done. Normal work gets one full check, and important work gets two by different methods |
| Project notes and `/save` | What you settle is shown as a list and written to `docs/PROJECT.md` and `docs/STATE.md` only on your yes. Every new chat starts with those notes |
| Save reminders before compaction | A hook asks for a save at 350k and again at 390k tokens. `/compact yes` saves and compacts in one step |
| Usage guard | New workers stop at 90% of the 5 hour window, and the chat writes a handoff note |
| Burst guard | If 30% of the window goes in 30 minutes, new workers, test runs and queued jobs are refused and running `claude -p` runs are paused |
| Resume after a reset | A stopped chat sets a wake up for just after the reset. Work it left over is queued as a job that carries on from its handoff note |
| `cq` job queue | Start a command, and Claude comes back to decide when it ends. Jobs wait for room in your usage |
| Cross chat edit lock | Two chats cannot edit the same repo at once. The second one is told who holds it and what for |
| Smaller start | A fresh chat starts at about 39k tokens on the author's machine, down from about 60k |
| Wrap up on every long run | A Stop hook asks for one standalone summary of what you asked, what finished, what still runs and what needs you |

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
- It sets `skillOverrides` to `name-only` for 20 of the skills, so only their names load until a task needs them. An entry of yours for a skill wins. Uninstall removes the ones it added.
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
    ├── guard/                 usage guards, router (spawn limits, main-chat tool limit), project-files hook, save reminders, job queue (cq), wrap-up hook, edit lock
    └── bin/cheap-agent        low-cost Haiku chat, about 3k tokens
```

Every file the installer touches, and why it is not a plugin, is in [docs/HARNESS.md](docs/HARNESS.md).

## The features in detail

### The main chat only talks

[`guard/route.py`](harness/guard/route.py) limits the main chat to delegating, messaging agents, asking you, running skills and plan mode. Any other tool is refused, and the refusal names the worker to send the job to. You shape a spec by talking. It is built once you have agreed to it and asked for the build. One step, or one build plus one check, goes to one worker and then one `review-worker`. Anything bigger goes to one `orchestrator`, which plans it. The same file caps how many agents run at once (4 from the main chat, 4 from the orchestrator, 15 per orchestrator task) and refuses a repeat of a job that is already running. This is a routing nudge and not a sandbox. The main chat's rules are in [harness/rules/main.md](harness/rules/main.md).

### Checking rounds

A separate worker checks results before the main chat calls them done. This covers code that touches many files or is risky, security work, research you will act on and anything you publish. The checker gets the artifact and the builder's list of sources, not the conclusion, and it opens those sources. Normal work gets one full check that also runs the thing where it can. Important work gets two at once, one against the sources and one by another method chosen from the kind of work. Then come up to two rounds that recheck only what changed. It stops there unless you ask to iterate. Checkers run on Sonnet. They run on Opus only for security, risky or public work. The rules are in [harness/rules/routing.md](harness/rules/routing.md) and the reasoning is in [docs/specs/checking-and-cost-rules.md](docs/specs/checking-and-cost-rules.md).

### Project notes and save

When a topic is settled, the main chat shows you one numbered list. It holds what needs your call, with a recommendation, then what was decided, dropped or kept for later. Answer `yes` or by number. Only then is it written to `docs/PROJECT.md`, `docs/STATE.md` and `docs/specs/`, as a local git commit of those files. A changed decision replaces the old one, so later plans never see it. A hook gives every new session the first two files, so a new chat knows where the project stands.

The save reminder runs on the main session's size. [`guard/autosave.py`](harness/guard/autosave.py) asks for a save at 350,000 tokens and again at 390,000, before the session compacts at about 400,000. Type `/compact yes` and a PreCompact hook applies the list you were just shown, commits it and lets the compaction go ahead. If another chat saved to the project after your list was made, nothing is written and the list is made again from the notes as they are now. [HARNESS.md](docs/HARNESS.md#project-files-and-save) says which parts are enforced by code and which are only instructed. The skill is in [skills/save/](skills/save/) and the writes are made by [`guard/project.py`](harness/guard/project.py).

### Usage guard, burst guard and resume after a reset

The guard keeps the last 10% of your 5 hour window. At 90% of the window or 95% of the week it blocks new workers and asks the chat for a handoff note. A second check, the burst guard, catches fast use. If 30% of the 5 hour window goes within 30 minutes (40% when the Fable model is in use), it blocks new workers, test runs and queued jobs, and pauses running `claude -p` runs. A ninth subagent or run at once needs your yes. Anything running past 30 minutes is reported to you once. `/heavy` lifts the burst block and the limit of eight until the window resets.

After a limit, the chat is told to set one wake up for 3 minutes after the reset. The wake up fires only while that chat stays open. When the guard stops a chat at 95% of the 5 hour window or 98% of the week, it also queues a read only job that carries on from the chat's handoff note. Your next message in that chat cancels the job. The queued job needs the scheduler to be running. See [Requirements and limits](#requirements-and-limits).

Each wrap up carries a usage line, such as `Usage: 18% of 5 hours, +12 in 30 min, about 33% by the 10:10 reset; week 48%.` The numbers behind the guards are fixed. They come from one user's logs and judgement, not a benchmark. The code is in [`guard/guard.py`](harness/guard/guard.py) and [`guard/burst.py`](harness/guard/burst.py).

### The cq job queue

`cq` waits for jobs without using Claude, then starts Claude when there is room in your usage.

```sh
cq run train --then "decide if the loss curve looks healthy" -- python train.py
cq add review --then "read the new logs and summarise them"
cq list
```

`cq run` starts your command and has Claude come back to decide when it ends. A queued run has no write tools unless you add `--edits`. A job counts as done only if its run ends with `STATUS: DONE`. Otherwise it is retried or left blocked, and `cq retry <name>` runs it again. The commands match the tool's own help text. They were not run end to end for this page. The queue is [`guard/cq`](harness/guard/cq).

### Cross chat edit lock

The first edit in a repo claims it for that chat. If another chat tries to edit the same repo, it is refused, with the holder, its task and the time since its last edit named. Workers share their chat's claim. Reading is never blocked. The lock frees when the chat ends, or after 30 minutes without an edit. `CLAUDE_EDIT_LOCK=off` turns it off. It does not catch your own edits outside Claude Code or writes that a command does not show. The code is [`guard/lock.py`](harness/guard/lock.py) and the design is in [docs/specs/cross-chat-lock.md](docs/specs/cross-chat-lock.md).

### A smaller start

Most skills load by name only, and each worker is handed short cards for only its own skills. Vercel tools come through `vercel-worker`'s own connection and not through the main chat. Plugin skills that only workers use are kept in a library folder that Claude Code does not load. On the author's machine a fresh chat in an empty project started at about 59.9k tokens and now starts at about 39.2k (measured 2026-12-21). The installer does the skill part. The rest came from turning off unused plugins and connectors in the author's own settings, which the installer does not do for you. See [harness/install.py](harness/install.py), [harness/menus.py](harness/menus.py) and [docs/specs/checking-and-cost-rules.md](docs/specs/checking-and-cost-rules.md).

### Wrap up on long runs

After a prompt that used workers or many tool calls, a Stop hook asks for a wrap up at every turn end, even while work is still running. Each one replaces the last and covers the run so far. It says what you asked, the latest result, what is still running and what needs you. You only need to read the latest. The hook is [`guard/wrapup.py`](harness/guard/wrapup.py) and the format is in [harness/rules/main.md](harness/rules/main.md).

### Other details

- Workers compact at 100k to 200k tokens depending on the model. One that nears its limit ends with a handoff block, and a fresh worker of the same tier finishes.
- Work goes to the cheapest worker that can do it. A hook refuses `general-purpose` calls and web lookups on Opus, and names what to send instead.
- The installer writes a short card for each installed skill that says when to use it and how it fits with the others. A hook hands each worker its own cards as it starts.
- `/quick` has the main chat do one prompt itself. `/think` sends three different directions at once and recommends one. `/heavy` lifts the burst and eight at once limits.

## Workers

| Model | Workers |
|---|---|
| Haiku | `Explore` (local search), `worker-haiku` (small edits) |
| Sonnet | `worker-sonnet` (implementation), `engineering-worker`, `frontend-worker`, `data-worker`, `writing-worker`, `research-worker` (reports), `web-researcher` (lookups), `browser-worker`, `vercel-worker`, `review-worker` (tries to refute results) |
| Opus | `worker-opus` (hard bugs, design), `security-worker` |

The installer also adds `orchestrator` (Opus), a subagent the main chat sends any multistep task to. It designs a plan for that task, runs workers, helpers and a verifier, and returns a short report. The `adversarial-verifier` agent comes with the `adversarial-verify` skill. That makes 16 agents installed.

`harness/bin/cheap-agent` is a launcher and not a worker. It starts a plain low cost Haiku conversation, about 3k tokens at first load, with web search and file read, write and edit. It loads no user settings, so the usage guard does not run in it.

## The 14 custom skills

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
| [skill-sourcer](skills/skill-sourcer/) | Find a skill and safety check it before installing |
| [save](skills/save/) | Shows you what was settled as a short list and records it in the project's files on your yes. The main chat runs it and you can type `/save` too |
| [quick](skills/quick/) | Type `/quick` before a prompt and the main chat does it itself, with no subagents |
| [think](skills/think/) | Type `/think` before a prompt to get three different directions at once, then one recommendation |
| [heavy](skills/heavy/) | Type `/heavy` before or during expensive work to lift the fast usage and 8 at once limits until the 5 hour window resets |

Also installed.

- Copied into [skills/third-party/](skills/third-party/) are `codebase-design`, `prototype`, `writing-for-agents` and `grilling` (Matt Pocock), `database-migrations` (ECC) and four of superpowers' skills (`brainstorming`, `test-driven-development`, `writing-plans`, `verification-before-completion`).
- Plugins come from Trail of Bits and Anthropic. The skill plugins are installed switched off, and workers read copies from `harness/skill-library/`. Playwright and Context7 add tools to the workers that use them.

[Which worker gets which skill](docs/SKILLS.md) · [What each skill does, and installing just one](docs/REPO-SKILLS.md)

## Requirements and limits

- This is a one author setup. It is new and has not been measured against plain Claude Code. Claims that were corrected are logged in [docs/ACCURACY.md](docs/ACCURACY.md).
- Python 3 and the `claude` CLI on your PATH. Without the CLI, plugins are skipped and their skills get no card.
- The save and compact hooks were tried on Claude Code 2.1.346 and 2.1.353. No minimum version is claimed.
- The queue scheduler ships as a macOS launchd job, and notifications use `osascript`. On other systems the installer prints a cron line that runs `cq tick` every 5 minutes. Notifications are skipped there. The repo documents no other Linux or Windows steps.
- Semgrep and CodeQL scans need those two programs, which you install separately.
- The guard and queue are built for plans with 5 hour and weekly limits. An account billed per token has no windows, so the guard never blocks and queued jobs start right away.
- The 400k main session cap needs a model whose context window is larger than 400k.
- The installer's tests do not cover signing in, the scheduler running jobs, or live agents and hooks inside a real session.
- Plugins install from their authors' sources and can change when those update.

## Credits and licence

This repo is [MIT](LICENSE). It builds on skills from [superpowers](https://github.com/obra/superpowers), [Matt Pocock](https://github.com/mattpocock/skills), [Everything Claude Code](https://github.com/affaan-m/ECC) (ECC) and [Trail of Bits](https://github.com/trailofbits/skills). Its working rules are inspired by [guidelines distilled from Andrej Karpathy's posts](https://github.com/multica-ai/andrej-karpathy-skills).

The skills in [skills/third-party/](skills/third-party/) are copied, with a few edits listed there, from [mattpocock/skills](https://github.com/mattpocock/skills) (MIT, Matt Pocock), [affaan-m/ECC](https://github.com/affaan-m/ECC) (MIT, Affaan Mustafa) and [obra/superpowers](https://github.com/obra/superpowers) (MIT, Jesse Vincent). Four of the superpowers skills are included, so this harness includes parts of superpowers. Each folder keeps its author's LICENSE, and [skills/third-party/README.md](skills/third-party/README.md) records the source commits.

Plugins install from their authors under their own licences. Anthropic's plugins come from an Apache-2.0 marketplace and Trail of Bits is CC-BY-SA-4.0. See [docs/HARNESS.md](docs/HARNESS.md).

Editing this repo? Start with [CLAUDE.md](CLAUDE.md).
