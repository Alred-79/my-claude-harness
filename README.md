<div align="center">

# My Claude Harness

**Save money and time on long horizon coding, research and ideation projects.**

![skills](https://img.shields.io/badge/skills-23-blue)

</div>

Long work with Claude Code loses track of decisions and can burn through your usage limit. This harness builds on Matt Pocock's skills, Superpowers, Everything Claude Code, Trail of Bits and the Karpathy rules and goes beyond them with 23 skills written here and hooks (scripts Claude Code runs at set moments) that act on their own.

**The biggest change is that your main chat normally cannot read, edit or run things in your project.** Put `/quick` in a message to lift that for that message. The main chat hands work to orchestrators in the background, so there's no bloat.

To set it up see [Install and remove](#install-and-remove).

| Feature | What it does for you |
|---|---|
| [Save](#save) | Records your clear decisions in the background. Brings clashes to you before they pile up across chats. |
| [Subagent context limits](#subagent-context-limits) | Keeps the main chat small. Each worker (subagent) has its own context window of 100k to 200k tokens. |
| [Burst guard](#burst-guard-and-usage-guard) | Stops a batch once 30% of your 5 hour usage window goes in 30 minutes. |
| [Memory](#how-memory-is-stored) | New chats know the project from plain files. Old history is never loaded. |
| [Keep awake](#keep-awake) | Your Mac stays up while jobs run and can sleep after. |
| [Agent view](#see-what-is-running) | One screen shows every running agent and what used your limits. |
| [Wipe](#cleanup-and-wipe) | Frees disk space by clearing what can be downloaded or rebuilt, plus logs and old Trash. Asks before deleting project build folders or AI models. |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/flow-dark.svg">
  <img src="docs/assets/flow-light.svg" width="100%" alt="Diagram of one request moving through the harness. The main chat sends work to a worker or an orchestrator, a review worker checks the result, and a usage guard watches every tool call.">
</picture>

## What happens by itself

| In the background | What it does |
|---|---|
| Edit lock | Stops chats overwriting each other. One chat at a time edits a git repo or your Claude config folder. It frees when that chat's work finishes or after 30 minutes without an edit. Writes made by scripts slip past. `CLAUDE_EDIT_LOCK=off` turns it off. |
| Memory pruning | Saving drops stale notes and finished plans. Dropped text stays in `docs/work/removed/` for at least 30 days. |
| Kept reports | An orchestrator has its last report saved to disk. A chat that compacts can still read it. |
| Slow burn warning | Flags a chat that has run 2 hours without you and used a lot. It shows in `/agentview` and stops nothing. |
| Saving and cleanup | Decisions are saved and disk space is freed ([Save](#save), [Cleanup and wipe](#cleanup-and-wipe)). |
| Checking rounds | A separate worker checks work that matters. This is a written rule, not a hook ([details](docs/HARNESS.md#how-work-flows)). |
| Retry rule | Agents try a step up to 3 times and ask before a 4th. |
| Push guard | Refuses a push to GitHub from Claude if a commit's email is not a GitHub noreply address. Your own terminal is not checked. It has no off switch and a failed check lets the push through. |
| Safety hook | Refuses sweeping git such as `reset --hard` and commits holding a known secret pattern. A push or deploy asks you first. Under hands off it is refused. |

## Light builds and hands off

`/light <task>` has one Sonnet worker build it and one reviewer check it. The main chat also starts this by itself for small and medium work. It is never used for code that deletes data, guards security, handles sign in, money, privacy or migrations, or needs a spec.

You choose how much Claude decides alone with `/handsoff` and `/handson` ([details](docs/HARNESS.md#hands-on-and-hands-off)).

## Commands you can type

The quick and hands off commands are described above.

| Command | What it does |
|---|---|
| `/light <task>` | Has one Sonnet worker build it and one reviewer check it |
| `/save` | Shows what needs your answer and saves the project notes |
| `/compact yes` | Saves the list you were shown, then compacts |
| `/think` | Tries three directions and recommends one |
| `/heavy` | Lifts the burst guard with its 36 agent cap for all chats until the 5 hour window resets. In that chat design, build and review agents use Opus, which costs more. |
| `/override` | Lifts the burst guard and the 90% to 98% usage stops for all chats until the 5 hour window resets. The 36 agent cap stays. `/override off` ends it. |
| `/adr` | **Agent decision registry** |
| `/agentview` | Shows every running agent in every chat. `/agentview week` shows the week. |
| `/pause` | Holds every subagent in every chat and starts no new ones. Lapses after 24 hours. |
| `/unpause` | Lets them carry on |
| `/wipe` | Deletes with no question. See [Cleanup and wipe](#cleanup-and-wipe). |
| `/wipe list` | Shows what would go and deletes nothing |
| `/wipe status` | Shows the last report or that a wipe is still running |
| `~/.claude/harness/bin/cheap-agent` | Opens a low cost chat without your settings, hooks or plugins |

`cq` is the job queue. It is not on your `PATH` so every `cq` below means `~/.claude/harness/guard/cq`. The usage guard can queue a job by itself. That job later starts Claude on its own, read only. Adding `--edits` to `cq add` or `cq run` lets a queued job change files in its folder and run whatever your allow rules permit.

| Command | What it does |
|---|---|
| `cq list` | Shows queued jobs |
| `cq rm <name>` | Cancels one |
| `cq retry <name>` | Queues it again |
| `cq run <name> --then "..." -- <command>` | Runs a long command and has Claude come back to decide |
| `cq add <name> --then "..."` | Has Claude do something when there is room |

Queued jobs need the scheduler described under [Cleanup and wipe](#cleanup-and-wipe). On Linux the installer prints a cron line instead.

## Save

Long projects drift. An old choice can sit beside the one that replaced it. Two chats can settle the same thing differently. Save prunes old notes before the chat compacts (shrinks its history). It also makes you decide design clashes across time and chats.

A clear decision of yours is written down by a background worker without asking you. These wait for you instead.

- a clash with an older decision or an agreed spec
- a reversal you did not state plainly
- every choice an agent marked `assumed`
- a recorded decision about to be shrunk or removed

A new chat is told when items wait. The save command shows them numbered, each with a recommendation. Answer `yes` or item by item such as `2 yes, drop 6, explain 1`. In a git repo a save makes a local commit of its own files and never pushes.

A reminder to save starts at 350,000 tokens and the main chat compacts at about 400,000. Both need a model with a context window that large. On a smaller one save by hand.

## Subagent context limits

Every file a chat reads fills its context. So the main chat only talks and sends the work out.

A long answer in the main chat becomes a private page with a version and a time. Long means over 15 lines or 8 table rows, or a report, audit, plan, comparison or findings list. The chat keeps the short answer and the link. The page hides common password forms but can miss some. Where artifacts are not available it is a local HTML file.

| Context window | Handoff note at about | Workers |
|---|---|---|
| 100k | 57k | `Explore`, `worker-haiku` |
| 120k | 74k | `web-researcher` |
| 150k | 99k | `worker-sonnet`, `engineering-worker`, `frontend-worker`, `data-worker`, `writing-worker`, `research-worker`, `browser-worker`, `vercel-worker` |
| 200k | 142k | `review-worker`, `worker-opus`, `security-worker`, `orchestrator` |

A worker also writes the note at 85% of its turn limit. The note is a `HANDOFF` block and a fresh worker starts from it. A worker task gets 2 handoffs. An `orchestrator` (a worker that runs other workers) runs a larger task and has no such limit, which was tested in a headless run only. One chat runs at most 8 orchestrators and 10 agents at once.

## Burst guard and usage guard

| When | What happens |
|---|---|
| 30% of the 5 hour window goes in 30 minutes (40% if the Fable model was in use) | New agents, workflows, headless `claude -p` runs and queued jobs are refused. Headless runs already going are paused. |
| 36 subagents and headless runs are going across all chats | The next one is refused |
| One runs past 90 minutes | You are told once. It is not stopped. |
| 90% of the window or 97% of the week | No new agents. Claude is told to write a handoff note. |
| 95% of the window | Running agents are held until the reset unless the week is at 98% |
| 95% of the window or 98% of the week | The main chat stops once and queues the rest |

The numbers are fixed. They come from one user's logs and judgement.

## How memory is stored

Project memory is plain Markdown in the project's `docs/` folder. You can read and edit it.

| Path | Holds | Loaded |
|---|---|---|
| `docs/PROJECT.md` | Vision and decisions with reasons. Up to 6,000 characters. | At chat start |
| `docs/STATE.md` | Progress and what is next. Up to 2,500 characters. | At chat start |
| `docs/specs/`, `docs/plans/`, `docs/notes/` | Detail | When needed |

History is never loaded. A start file loads only with the marker line save writes. A fresh clone loads neither until you confirm the notes are yours. A save is refused if it writes a start file with a broken link or removes a file one links to.

## Keep awake

Your Mac stays awake while a chat, agent or queued job is working. After that it can sleep. It uses macOS `caffeinate`. This is on by itself with no off switch. Without the scheduler a long quiet job can lose its hold.

| On battery | What happens |
|---|---|
| Under 40% | No queued job starts |
| Under 25% with the lid open or 35% shut | Running agents are held and new ones refused. The Mac may sleep after 5 minutes |
| Back on mains or at 50% | Held work carries on |
| Under 20% | The Mac may sleep |

It may also sleep, even on mains, when nothing has moved for an hour. Staying awake with the lid shut needs an optional root helper and your password. Read [`harness/lid`](harness/lid) first.

```sh
sudo /bin/sh ~/.claude/harness/lid/install.sh
sudo /bin/sh ~/.claude/harness/lid/uninstall.sh
```

A hold with the lid already shut starts only on mains. Unplugging does not end a hold. It ends under 30% battery, after 2 hours on battery, after 12 hours in all or when the Mac gets too hot. Installing sets the macOS `SleepDisabled` switch to 0 and removing the helper does not restore a 1 you had set. Remove the helper before you uninstall the harness.

## See what is running

Type `/agentview` to see who is running on which model, how long each may still need and what used your limits. A script draws it so it costs no usage. It warns about agents that are idle, stuck, going in circles or showing no real work. It suggests what to stop or run on a cheaper model. It flags files two plans both own. Time left is a guess from past runs. This sample is cut short and the names are made up. In it an indented row is counted in the row above.

```
5h 42% (resets 18:40)  week 61%  all 2/36
Mac kept awake by 2 agents.

agent                                  model    tok   run  state          left
shop#4f1a  orchestrators 1/8  agents 1/10
  orchestrator    Checkout rebuild     opus    210k   38m  waiting on 1   ~30m-1h40 left, 2/5 steps
    worker          Cart totals        sonnet   64k   12m  idle 1m        4-19m left

Used most this 5 hour window (42% used)
Estimates from tokens weighted by model price. Share of what this machine used.
running now
  share  tokens  model   what
    41%    9.8M  opus    orchestrator  Checkout rebuild
    18%    4.1M  sonnet    worker      Cart totals
    59%   11.2M          everything not listed
```

## Known limits

- The usage guards are built for plans with 5 hour and weekly limits.
- The safety hook and push guard match commands. A script or alias gets past them.
- Without the scheduler nothing watches for fast use while every chat is idle.

## Install and remove

```sh
git clone https://github.com/Alred-79/my-claude-harness.git
cd my-claude-harness
./install.sh        # into ~/.claude, or $CLAUDE_CONFIG_DIR if set
./uninstall.sh      # remove what install.sh added
```

Start a new Claude Code session after installing. Both scripts take `--config-dir DIR` so you can try a scratch folder first. You need Python 3 and the `claude` CLI. Without the CLI plugins are skipped. It is built for macOS and Linux is untested. [docs/HARNESS.md](docs/HARNESS.md) lists where each part goes.

## What it changes and deletes

- It backs up `settings.json` and `CLAUDE.md` first and writes one marked block into `CLAUDE.md`.
- It adds hooks on 12 events. Hand installed copies of its guard hooks are replaced.
- It sets `autoCompactWindow` (when a chat compacts) to 433000, turns `idleCompaction` off and shows some skills by name only. It adds a status line only if you have none.
- An agent or skill of yours with the same name moves to the backup folder `~/.claude/backups/harness-<stamp>`.
- It installs plugins from the Anthropic and Trail of Bits marketplaces on GitHub. Some are switched off and their skills copied into a library that workers read. `--skip-plugins` leaves all plugins out.

Uninstall removes what it added and puts back what it replaced. A setting you changed since stays yours. The backup folder and queued job records stay.

### Cleanup and wipe

Two parts free disk space and both are new. Agents install packages in their chats' temp folders and these pile up.

The background sweep runs by itself on a Mac once you load the scheduler. The installer never loads it. It prints this command unless the scheduler is already loaded. If an earlier install already loaded it the sweep starts with no step from you.

```sh
cp ~/.claude/harness/launchd/local.claude-queue.plist ~/Library/LaunchAgents/ && launchctl load ~/Library/LaunchAgents/local.claude-queue.plist
launchctl list local.claude-queue     # is it loaded?
launchctl unload ~/Library/LaunchAgents/local.claude-queue.plist && rm ~/Library/LaunchAgents/local.claude-queue.plist
```

One scheduler runs both the job queue and the background sweep so you cannot have one without the other. Unloading it is the only off switch. Uninstall does not unload it and only prints the command.

The first sweep after an install only logs. Later sweeps delete download caches, unused Docker images and build cache, logs and Xcode leftovers. They also prune uv's cache. An older install cleanup still removes some leftover installs such as `node_modules` in chats' temp folders, under the [cleanup rules](docs/specs/cleanup.md). Under 25 GB free that can include a `node_modules` in a chat that is still busy. `/wipe` only lists the temp files of ended chats. A sweep starts at most once an hour. Under 25 GB free it can start every 5 minutes. It does not run on battery under 30 percent. [Full rules](docs/specs/wipe.md).

`/wipe` is a command you type. It works only on a Mac and has only been tried on made up folders. It does what the sweep does at once. It also takes installers in Downloads and old Trash after 30 days. Project build folders go only when you pick them by number or range with `/wipe yes`, such as `/wipe yes 3-9`. Downloaded AI models and large unknown folders (500 MB or more) are asked about once. A yes is deleted by the next `/wipe`. Spare repo copies are only listed and never deleted. It never deletes a folder that holds a `.wipe-keep` file. Preview it with `/wipe list`, which deletes nothing. [Full rules](docs/specs/wipe.md).

Under 10 GB free on any Mac new agents, headless `claude -p` runs, test batches and queued jobs do not start. The override command does not lift this.

## Skills and credits

[What each skill does](docs/REPO-SKILLS.md) · [Which worker gets which](docs/SKILLS.md)

You can also type `/fix-issue`, `/adversarial-verify`, `/explain-changes`, `/productionize`, `/cost-optimizer`, `/better-tools`, `/skill-sourcer`, `/statistician`, `/revamp-ui` and `/3d-ui-optimizer`. The 9 copied skills can be typed by name too.

This repo is [MIT](LICENSE). It builds on [superpowers](https://github.com/obra/superpowers), [Matt Pocock](https://github.com/mattpocock/skills), [Everything Claude Code](https://github.com/affaan-m/ECC) and [Trail of Bits](https://github.com/trailofbits/skills). Its working rules draw on [guidelines distilled from Andrej Karpathy's posts](https://github.com/multica-ai/andrej-karpathy-skills). The 9 copied skills keep their licences in [skills/third-party/](skills/third-party/). Plugins keep their own licences.

Editing this repo? Start with [CLAUDE.md](CLAUDE.md).
