<div align="center">

# My Claude Harness

**A Claude Code harness that remembers what you agreed and watches your context and usage.**

![skills](https://img.shields.io/badge/skills-21-blue) ![tests](https://img.shields.io/badge/tests-1388%20passing-brightgreen)

</div>

Long work in Claude Code fills up chats and loses decisions. It can also burn through your 5 hour usage window fast. This harness is built around four features.

| Feature | What it does for you |
|---|---|
| [Save](#save) | Clear decisions are recorded in the background with no list and no yes. `/save` is where you settle what needs you, such as a clash with an older decision or a choice an agent marked `assumed`. |
| [Subagent context limits](#subagent-context-limits) | The main chat stays small. It only talks, while workers (subagents) read the files. Each of the 15 worker files gives its worker a context window (what it can hold at once) of 100k to 200k tokens (the chunks of text a model counts). |
| [Burst guard](#burst-guard-and-usage-guard) | It catches a runaway batch early. New background work is refused when 30% of your 5 hour usage window goes in 30 minutes (40% if Fable was in use). The usage guard stops new agents near your limit and helps you pick up after the reset. |
| [Memory in plain files](#how-memory-is-stored) | New chats know the project without loading everything. A small index loads at the start and the rest only when needed. Old history never loads. |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/flow-dark.svg">
  <img src="docs/assets/flow-light.svg" width="100%" alt="Diagram of one request moving through the harness. The main chat sends work to a worker or an orchestrator, a review worker checks the result, and a usage guard watches every tool call.">
</picture>

[Install](#install-and-uninstall) · [Hands on and hands off](#hands-on-and-hands-off) · [Other parts](#other-parts) · [Skills](#skills-and-plugins)

## Save

Over many chats a project's notes drift. An old choice can sit next to the new one that replaced it. Two chats can settle the same thing in different ways. The harness handles this as conflict management.

A clear decision is one you made that changes nothing already recorded. A background worker writes it down when a job ends, at a save reminder or after a compaction. You get no list and no question. Your own plain words reversing a saved choice are clear too. They are your yes, and it is recorded on its own with the old line and the new one shown. What needs you goes into a queue instead.

- a clash with an older decision or an agreed spec
- a reversal you did not state plainly or that cannot be recorded safely
- every choice an agent marked `assumed`
- a recorded decision that is about to be shrunk or removed

A new chat is told when items wait. `/save` shows them as a numbered list, each with a recommendation. An item closes when your answer is applied. The list also shows each recorded decision it would take out, reword or retag.

| You type | What happens |
|---|---|
| `yes` | The list is written, with open calls as recommended |
| `2 yes, drop 6, keep 7, explain 1` | You answer item by item |
| `/compact yes` | The list you were shown is saved, then the chat compacts |

The code refuses to record without asking when a recorded decision would be removed, reworded or retagged, unless your words reversed that one line. It still asks when the line is part of an agreed requirement, when not exactly one line matches, when another note still states the old choice, when the new line says the same, or when your words may be older than the saved line. It also refuses when an agreed spec would go back to draft or an invariant would change. An invariant is a rule that must always hold. Only you can create one, by typing `/adr`. Changing one needs your yes at every level.

A save also tidies the notes so `PROJECT.md` stays within 6,000 characters and `STATE.md` within 2,500. It logs what it changed in `docs/work/save-log/<id>.md` and git can undo it. Finished plans and dropped specs move to `docs/work/removed/`, where the first save after 30 days deletes them. Git ignores `docs/work/`, so those copies are only on this machine.

If the notes changed after your list was made, nothing is written and the list is made again. A save makes a local git commit of its own files and never pushes. During a merge, rebase, cherry pick or revert, or with no branch checked out, nothing is saved and you are told why. Outside git it saves without a commit.

A hook (a script Claude Code runs at set moments) reminds the chat to save from 350,000 tokens until it compacts. It only fires on a model whose context window can pass that size. The harness sets the main chat's `autoCompactWindow` to 433,000. On a smaller model type `/save` yourself.

New chats do not load the notes of a project this machine has never recorded, such as a fresh clone. A chat there is told to ask whether they are yours.

What to record and ask is written in [skills/save/](skills/save/). The code in [`guard/project.py`](harness/guard/project.py) checks part of the result.

## Subagent context limits

Every file a chat reads stays in its context and fills it up. The main chat talks with you and sends the work out. A hook refuses its work tools and names the worker to use. File reads and command output land in the worker's context window. The main chat gets a short report back.

Each kind of worker has its own context window, set by `autoCompactWindow` in [agents/](agents/). Claude Code compacts a worker about 33,000 tokens below that number. Before then, a hook tells the worker to hand off.

| Context window | Handoff note at about | Workers |
|---|---|---|
| 100k | 57k | `Explore` and `worker-haiku` (Haiku) |
| 120k | 74k | `web-researcher` (Sonnet) |
| 150k | 99k | `worker-sonnet`, `engineering-worker`, `frontend-worker`, `data-worker`, `writing-worker`, `research-worker`, `browser-worker`, `vercel-worker` (Sonnet) |
| 200k | 142k | `review-worker` (Sonnet), `worker-opus`, `security-worker`, `orchestrator` (Sonnet or Opus, picked per task) |

Unless you type `/quick`, the main chat is told to send every task except a save or a single lookup to one `orchestrator`. Independent parts get one orchestrator each. Each owns its task end to end. It runs its own workers and reviews, and the main chat gets one report. Tasks whose files overlap run one after another. A hook lets one main chat run at most 4 orchestrators at once, and 6 agents in all that it started. Orchestrators count in the 6 and saves do not. Across all chats 36 agents run at once. An orchestrator runs up to 10 workers at once. When your next message carries on that task, the main chat is told to send it to the same orchestrator while its context has room. When an agent it started finishes, the main chat writes a `## Wrap-up`, even while others run. Saves and lookups by `Explore`, `web-researcher`, `web-fetch` or `claude-code-guide` get none.

A full worker ends with a `HANDOFF` block. It holds the goal, what is done, what is left and where the files are. A fresh worker of the same kind starts from that block alone. After 2 handoffs on one worker task it stops. The main chat asks you and an orchestrator returns the task as open. Orchestrators have no such limit. A full one ends on a `HANDOFF` that names its plan, and the main chat starts the next in the same turn without asking. This was tested in a headless run only. A build stops when it is done, truly blocked, no longer improving or at the 90% usage reserve. One yes covers the whole build. Done means a test for each requirement, seen failing first.

The main chat compacts at about 400,000 tokens. This needs a model whose context window is larger than that. Its starting size was about 39k tokens, measured in an empty project.

A small job costs more this way, since it starts an orchestrator too and a worker has to read the files for itself. For those, type `/quick` or say "quick question". The main chat then does that message itself and starts no workers other than a save. `CLAUDE_MAIN_TOOLS=all` turns the limit off. It also lifts at the usage guard's first limit, so the chat can write its handoff note.

## Hands on and hands off

This setting controls how much Claude decides alone. Each chat starts hands on and asks you at a real fork, where options trade off and Claude is unsure.

`/handsoff` changes that until `/handson`. Nothing asks you in the middle of a run and no turn ends on a question. Claude takes its own recommendation, marked `assumed`. It keeps iterating until a stop condition and makes one commit per step so each can be undone. Steps that always need your yes are skipped and listed as waiting ([full list](docs/HARNESS.md#hands-on-and-hands-off)).

## Burst guard and usage guard

Many agents at once can use up your limit before you notice. A window below means the 5 hour usage limit on Claude Code plans. The burst guard catches fast use of it. A workflow is a script that runs many agents. A headless run is `claude -p`, which works with no chat open. `cq` is the job queue described under [Other parts](#other-parts).

| When | What happens |
|---|---|
| 30% of the window goes in 30 minutes (40% if Fable was in use) | New agents, workflows, headless `claude -p` runs and `cq run` are refused. Queued `cq` jobs wait. Headless `claude -p` runs already going are paused. |
| 36 subagents and headless runs are already going, across all chats | The next one is refused |
| A subagent or headless run passes 90 minutes | You are told once. It is not stopped. |

Typing `/heavy` lifts the first two. A hook stops the easy ways for an agent to type it for you. The lift lasts until the window resets. It also resumes paused runs. Until then orchestrators and most workers run on Opus at high effort. The burst guard never pauses your open chats. Agents inside a Workflow are not counted toward the 36.

The usage guard keeps a reserve so a limit does not catch you in the middle of a step.

| Level | What happens |
|---|---|
| 90% of the window, or 97% of the week | No new agents. The chat is asked for a handoff note. |
| 95% of the window | Running agents are held until after the reset, unless the week is at 98% |
| 95% of the window, or 98% of the week | The main chat stops once and queues the rest as a read only job |

At 90% the chat is also told to set a wake up for 3 minutes after the reset if work is unfinished. That wake up needs the chat to stay open. The queued job needs the `cq` scheduler. The code is [`guard/burst.py`](harness/guard/burst.py) and [`guard/guard.py`](harness/guard/guard.py).

At 97% of the week no queued job starts either, and the note names when the week resets. When you are at the keyboard, a refusal queues the rest of the chat's work by itself. Queued jobs start below 85% of the window and 97% of the week.

Typing `/override` lifts the window reserve, the hard stop, the weekly guard and the block on fast use. It covers all chats, agents and queued jobs until the 5 hour window resets, and `/override off` ends it early. Only you can type it. Agent limits and the steps that ask first stay.

## How memory is stored

A new chat knows nothing about your project unless something tells it. Project memory is plain Markdown in the project's own `docs/` folder. You can read it and edit it. Clear decisions and progress lines are added without asking. Changing a recorded decision takes your words or your yes.

| Path | Holds | Loaded |
|---|---|---|
| `docs/PROJECT.md` | Vision, decisions and why, what you are not doing, how you work, at most 7 ideas for later. Up to 6,000 characters. | When a chat starts |
| `docs/STATE.md` | Progress, what is happening now, what is next, open questions. Up to 2,500 characters. | When a chat starts |
| `docs/specs/` | What each feature must do | When needed |
| `docs/plans/` | How the work will be done | When needed |
| `docs/notes/` | One area's decisions, once `PROJECT.md` is full | When needed |

**History is never loaded.** No chat gets an old `HISTORY.md` at the start. The two files that load act as a small index. A file over its limit is cut at a line, with a note saying so. Projects with the older `decisions/` records or `ideas/` folder keep working. The save skill says to add nothing new there.

A changed decision is meant to be replaced across `docs/`. The save is refused while a list line elsewhere in the notes still opens with the old words before `Why:`. Numbered requirements are not compared. The save skill tells the worker to report any plan that still holds the old one. A line taken out of `STATE.md` is not compared. If the old decision linked a record in `decisions/`, the save worker is told to mark that record `Superseded`. For a link written like `decisions/0001.md`, the check warns when that mark is missing. Finished plans and dropped specs move to `docs/work/removed/`. They are deleted at the first save after 30 days there.

A spec is `Draft` or `Agreed` with a date. The save checks that status line. It also checks that a newly agreed spec has numbered requirements, such as `R1. WHEN <X>, THEN <Y>.` An agreed spec may keep open questions. Each names the requirements it blocks, how to find out and a default marked `assumed`. The code does not check that.

A save also checks the notes. The save is refused when a link in `PROJECT.md` or `STATE.md` is broken. It warns when the save adds one of these problems.

- a named file or script option that no longer exists
- a broken `[[link]]`
- a note that nothing links to
- a reversed record with no `Superseded` line

## Other parts

| Part | What it does |
|---|---|
| Edit lock | One chat at a time can edit a git repo. It frees when that chat finishes its turn with no subagent or background agent running, or when the last one ends after that. An orchestrator that finds it held by another chat returns at once and names the lock. It also frees when the chat ends or after 30 minutes without an edit. An agent you stopped no longer counts. When it cannot be sure every agent finished, it can hold until those 30 minutes pass. It does not catch writes made by scripts. `CLAUDE_EDIT_LOCK=off` turns it off. |
| `cq` queue | Runs a long command and has Claude come back to decide. That follow up step is read only unless you add `--edits`. It needs a scheduler that the installer does not load. The installer prints how to turn it on. It lives at `~/.claude/harness/guard/cq`. |
| Checking rounds | A rule that a separate worker checks work that matters, such as risky changes or anything public. One full check, two for important work, then rounds on only what changed. Under hands on there are at most two such rounds and then the open findings come back to you. Under hands off there is no limit and the rounds end at a stop condition. Reviewers run on Sonnet except for security and data loss reviews and run only the tests tied to the change. Text edits and small fixes outside guard and security code go to Sonnet or Haiku. |
| Push guard | A hook checks every Bash call for a `git push` to GitHub. It refuses the push if an outgoing commit has an author or committer email that is not a GitHub noreply address. It says how many commits and how to fix them. It is a safety net and not a sandbox, so it does not see a push hidden in a script or alias. |
| Safety hook | Checks commands and edits in the main chat and in workers. At every level it refuses sweeping git such as `reset --hard` or `add -A`, `git worktree add` and a commit holding a known secret pattern. A push, publish, deploy or other outward step asks you under hands on. It is refused under hands off or in an unattended run. It matches text, so a script or alias gets past it. The code is [`guard/invariants.py`](harness/guard/invariants.py). |
| Retry rule | A rule for the agents. They try the same step up to 3 times and ask you before a 4th. On a sign in, missing tool or permission failure they stop at once. |
| `/agentview` | A tree by chat of every running agent, with type, run time, state and time left, and warnings. It also lists paused agents, ended orchestrators that need a next step and jobs a limit held back. An Overlaps section flags a file two running plans own, a file changed since a task started that no plan owns, two plans on one spec and decision files changed after a task started. It calls no model. |
| `/pause` | Holds every subagent at its next tool call and refuses new ones. `/unpause` lets them carry on. |
| Security review switch | If you have the security-guidance plugin, it reviews commits and pushes, and the working diff when a turn ends. The harness does not install it. Its findings come back into the chat, and no harness hook can catch them. The main chat is told to pass each one to the orchestrator that owns the work, or to a fresh worker. That is a rule, not a hook. To turn the plugin off for one project, merge `{"enabledPlugins": {"security-guidance@claude-plugins-official": false}}` into `.claude/settings.local.json` for just you. In a shared `.claude/settings.json` it turns the plugin off for everyone on the project. Then run `/reload-plugins` or start a new session. This also removes its edit warnings. A project setting beats your user setting, and a managed setting beats both. That project then has no automatic security review, so use `/security-review` or a PR review instead. |

Full detail is in [docs/HARNESS.md](docs/HARNESS.md).

## Install and uninstall

```sh
git clone https://github.com/Alred-79/my-claude-harness.git
cd my-claude-harness
./install.sh        # into ~/.claude, or $CLAUDE_CONFIG_DIR if set
./uninstall.sh      # remove what install.sh added
```

Start a new Claude Code session to pick up the changes. Both scripts take `--config-dir DIR`, so you can try it in a scratch folder first. The installer backs up your `settings.json` and `CLAUDE.md` before its first edit and records every change. If nothing else touched them, uninstall puts them back byte for byte.

Know this before you install.

- The main chat can no longer use Read, Edit or Bash on your project itself.
- It writes one marked block into your `CLAUDE.md`. Text outside the block is untouched.
- It sets `autoCompactWindow` to 433000, replacing a value you set. Uninstall puts yours back.
- It sets `idleCompaction` to false, so an idle chat is not compacted. Uninstall puts yours back.
- It sets `skillOverrides` to `name-only` for 26 skills, so only their names load until needed. Your own entries win.
- It adds a status line only if you have none.
- Its hooks run on every tool call.
- It installs plugins from their authors over the internet. `--skip-plugins` leaves them out.
- An agent file or skill folder of yours with the same name is moved to the backup folder. Uninstall puts it back.

Files go into your config folder. [docs/HARNESS.md](docs/HARNESS.md) lists where each part goes.

## Skills and plugins

It builds on Matt Pocock's skills, Superpowers, Trail of Bits and the Karpathy rules, and goes beyond them with 21 custom skills and the hooks above.

| For | Skills |
|---|---|
| Checking and fixing | [adversarial-verify](skills/adversarial-verify/), [fix-issue](skills/fix-issue/), [explain-changes](skills/explain-changes/), [productionize](skills/productionize/) |
| Cost and tooling | [cost-optimizer](skills/cost-optimizer/), [better-tools](skills/better-tools/), [skill-sourcer](skills/skill-sourcer/) |
| Data and UI | [statistician](skills/statistician/), [revamp-ui](skills/revamp-ui/), [3d-ui-optimizer](skills/3d-ui-optimizer/) |
| Commands | [save](skills/save/), [quick](skills/quick/), [think](skills/think/) (three directions, one recommendation), [heavy](skills/heavy/), [override](skills/override/), [handsoff](skills/handsoff/), [handson](skills/handson/), [adr](skills/adr/), [agentview](skills/agentview/), [pause](skills/pause/), [unpause](skills/unpause/) |

It also copies 9 skills into [skills/third-party/](skills/third-party/) and installs plugins from Trail of Bits and Anthropic. [Which worker gets which skill](docs/SKILLS.md) · [What each skill does, and installing just one](docs/REPO-SKILLS.md)

## Requirements and limits

- Python 3 and the `claude` CLI on your PATH. Without the CLI, plugins are skipped.
- Built for macOS. The queue scheduler is a launchd job that you load with the command the installer prints. On other systems it prints a cron line for `cq tick`. Linux is untested.
- The save and compact hooks were tried on Claude Code 2.1.346 and 2.1.353.
- The save reminders need a model with a large context window. On a smaller one type `/save`.
- The guards are built for plans with 5 hour and weekly limits. An account billed per token has no windows, so the usage guard never blocks.
- Semgrep and CodeQL scans need those programs installed separately.

## Credits and licence

This repo is [MIT](LICENSE). It builds on skills from [superpowers](https://github.com/obra/superpowers), [Matt Pocock](https://github.com/mattpocock/skills), [Everything Claude Code](https://github.com/affaan-m/ECC) (ECC) and [Trail of Bits](https://github.com/trailofbits/skills). Its working rules are inspired by [guidelines distilled from Andrej Karpathy's posts](https://github.com/multica-ai/andrej-karpathy-skills).

The skills in [skills/third-party/](skills/third-party/) are copied, with a few edits listed there, from [mattpocock/skills](https://github.com/mattpocock/skills) (MIT, Matt Pocock), [affaan-m/ECC](https://github.com/affaan-m/ECC) (MIT, Affaan Mustafa) and [obra/superpowers](https://github.com/obra/superpowers) (MIT, Jesse Vincent). Each folder keeps its author's LICENSE, and [skills/third-party/README.md](skills/third-party/README.md) records the source commits.

Plugins install from their authors under their own licences and can change when those update. Anthropic's plugins come from an Apache-2.0 marketplace and Trail of Bits is CC-BY-SA-4.0. See [docs/HARNESS.md](docs/HARNESS.md).

Editing this repo? Start with [CLAUDE.md](CLAUDE.md).
