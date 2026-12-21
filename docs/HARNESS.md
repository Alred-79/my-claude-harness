# The coding harness

`./install.sh` turns a fresh Claude Code install into this harness. `./uninstall.sh` undoes it.
Both take `--config-dir DIR` (default `$CLAUDE_CONFIG_DIR`, else `~/.claude`). `--skip-plugins` installs without third-party plugins.

## Why an installer, not a plugin

A plugin cannot ship a CLAUDE.md or settings such as `autoCompactWindow`, `statusLine` or user-level hooks.
Plugin agents are namespaced and ignore `hooks`, `permissionMode` and `mcpServers`.
The routing rules, the 400k main-session cap and the usage guard all live in those places, so a script that merges them is the only way to deliver the harness in one step.

## What it changes

Everything is recorded in `<config>/harness/manifest.json`. On the first run, `settings.json` and `CLAUDE.md` are copied to `<config>/backups/harness-<time>/` before anything edits them.

| Where | What |
|---|---|
| `agents/` | 14 workers, the orchestrator and, from skill folders, agents with frontmatter (adversarial-verifier). A file of yours with the same name is moved to the backup and put back on uninstall. |
| `skills/` | The 17 skills in this repo (10 with `evals/` folders, which are left out, and `save`, `quick`, `think`, `heavy`, `agentview`, `pause` and `unpause`), plus the 9 in `skills/third-party/`. |
| `harness/` | Usage guard, routing and rules hooks (router, rules, project files), `rules/`, the `cq` job queue, `menus.py`, `bin/cheap-agent` (low-cost chat, about 3k tokens) with its `cheap-agent-prompt.md`, and a launchd plist for the queue (written, never loaded). |
| `settings.json` | PreToolUse and PostToolUse hooks for the guard and router (the router sees every tool call, to limit the main chat's tools), SessionStart hooks that add the rules and the project files, a PreCompact hook that asks the summary to list what is not saved yet, a SubagentStart hook that adds the worker rules, a PreToolUse hook on every tool with a 90,000 s timeout that holds subagents while `/pause` is on (`guard/pause.py`), SubagentStart and SubagentStop hooks that let the router count running subagents, a Stop hook that asks, once per turn end, for a cumulative wrap-up after a long run (even while work is still running; a save on its own does not count) and gives the usage line for its State now, a status line showing model and usage (only if you have none), PostToolUse and Stop hooks that ask the main chat to save before a compaction, a UserPromptSubmit hook that spots `/quick` and `/heavy` and gives the main chat the usage line, PreToolUse (Edit, Write, MultiEdit, NotebookEdit, Bash), Stop and SessionEnd hooks for the cross-chat edit lock, `autoCompactWindow: 433000`, and `skillOverrides` that list every skill by name only except `brainstorming`, `save` and `grilling` (a setting you already made wins). Your other keys and hooks are kept. |
| `CLAUDE.md` | One marked block holding `harness/rules/shared.md`, the working style that sessions and workers both need. Text outside the block is untouched. |
| Plugins | The plugins in `harness/plugins.json`, installed from their own marketplaces with `claude plugin install`. Failures are reported and skipped. A plugin an earlier run of this installer added that the list no longer names (such as superpowers) is uninstalled. The author's own install also keeps superpowers, mattpocock-skills, fp-check, understand-anything, sharp-edges and six claude-design-skillstack packs turned off (`enabledPlugins` false in `settings.json`), not uninstalled; the installer does not do that. |

After installing, `menus.py` writes each worker's skill cards to `harness/cards/<worker>.md`, and a hook adds them when that worker starts: two sentences per installed skill, when to use it and how it fits with the others. One table, `SKILLS` in that file, holds the cards and says which workers get each; [SKILLS.md](SKILLS.md) is generated from it. Builders (engineering-worker, worker-sonnet, worker-opus) get the cards for planning, building, migrations, library choice, production and checking, specialists get only their own, and the orchestrator gets all of them (about 1,000 tokens with every plugin installed), because it names skills in its workers' briefs. `Explore`, `web-researcher`, `worker-haiku`, `vercel-worker` and `adversarial-verifier` get none. Cards do not always work, so a brief should name the skill it needs. A worker opens a skill only when its card fits a step. A worker hands back unrelated extra parts, and changes to shared things its brief did not mention, under a `HANDED BACK:` line; the orchestrator or main chat sends each to a fresh worker.
Claude Code cuts a hook's text to a 2,000 character preview when it is over 10,000 characters, so a test keeps every agent's text under that.
`menus.py` also adds Playwright or Context7 tools to the workers that use them, only when those plugins are present. An agent whose tool list names a missing MCP server can fail to launch, so that list is never written ahead of time.
Run `python3 <config>/harness/menus.py` again after adding or removing skills.

Rerunning `install.sh` updates the files, removes skills and agents this version no longer ships, and changes nothing else. Uninstall removes the skills, agents, hooks, status line, rules block and the plugins and marketplaces it added. If nothing else changed, it puts back the original `settings.json` and `CLAUDE.md` byte for byte. The backup folder is kept, and any queued jobs (with their logs and results) are moved into it.

## Who reads which rules

Each rule is written in one place, the file that reaches exactly the agents that need it.

| File | Added by | Read by | Holds |
|---|---|---|---|
| `rules/shared.md` | the block in `CLAUDE.md` | sessions, and workers except `Explore` and `web-researcher` | how to work and report, what waits for the user, queueing long jobs |
| `rules/main.md` | SessionStart hook | the main chat | understand, commission, steer, decide, save; its two skills; the wrap-up format, which `guard/wrapup.py` also reads from here, and the instruction to copy the hook's `Usage:` line into State now |
| `rules/routing.md` | SessionStart hook, and SubagentStart for `orchestrator` | the main chat, the `orchestrator`, and queued runs with `--edits` | who does what, briefs, scouting, when to verify, handoffs |
| `rules/subagent.md` | SubagentStart hook, and SessionStart after a subagent compacts (the hook input then has an `agent_id`) | workers except `Explore` and `web-researcher`, and the `orchestrator` | reading the brief's files and skills, matching steps to the skill cards, what to hand back, not being able to ask, listing where each fact or change came from, short returns, the HANDOFF block |
| `agents/<name>.md` | Claude Code | that agent | only what makes it different |
| `cards/<name>.md` | SubagentStart hook | that agent | when to use each of its skills; written by `menus.py` |

Limits that a hook enforces are explained in the hook's refusal and not in the rules.

## How work flows

You talk only to the main chat. One step, or one build plus one check (one fix, then its review), goes to one worker, then one `review-worker`. Anything with more pieces than that, gathering before building, or rounds of iteration you asked for goes to an `orchestrator` (Opus), which plans it fresh, adds the helpers and verification it needs, and reports back; independent pieces get one orchestrator each. A correction goes straight to the orchestrator, which records it in the spec and re-reads the spec before each step. Its checks follow the elephant and goldfish pattern of Google's [elephant-goldfish-model](https://github.com/google/elephant-goldfish-model) plugin: each reviewer sees only the artifact, the builder's source list and the spec. Normal work gets one full check, which also runs the thing where it can. Important work (databases, money, security, deleting files, privacy, public) gets two full checks at once: one reads it against its sources, the other uses a method chosen from the kind of work (run it with odd inputs or attack it for code and services, recheck every figure and "apply here" claim in the sources for research, a cold hostile read for writing, play it for games). Then come up to two rounds that check only what changed and similar spots nearby, stopping at the first clean one; the main chat runs these itself for single-worker jobs. A round-1 check needs enough turns and permission to run things, and one that ran out of turns or skipped its sources does not count and gets one retry. A rewrite or a large new section restarts the count. At the limit the rest is fixed, only blocker fixes are rechecked, and what is still open is listed. More rounds run only when you ask to iterate. The evidence is in `research/review-rounds-2026-12-20/REPORT.md`; a follow-up found that in 42 of 50 cases the second method was clear from the kind of work alone, so it is fixed by kind of work rather than chosen after round 1.

### Tool limit

`guard/route.py` limits the main chat (calls with no `agent_id`) to Agent and Task, SendMessage, TaskStop, TaskOutput, TaskCreate, TaskUpdate, TaskList, TaskGet, TodoWrite, ToolSearch, AskUserQuestion, Skill, and ExitPlanMode and EnterPlanMode. It may also read files under `<config>/skills/` (or `CLAUDE_SKILL_DIR`), because `brainstorming` and `save` each have a second file, and read and write its plan-mode plan under `<config>/plans/`. Paths are resolved with `realpath` and compared by path components, so `..`, symlinks and a project's own `skills/` or `plans/` folder do not qualify. Any other tool is refused, Bash included, and the refusal names the worker to use. This is a routing nudge, not a sandbox. `CLAUDE_MAIN_TOOLS=all` lifts it (an Opus main chat is still sent to `web-researcher` for web search). Workers and the orchestrator are not limited.

Vercel work goes to `vercel-worker`, whose frontmatter defines the Vercel MCP server (`https://mcp.vercel.com`, sign-in once with `/mcp`) so its tools are loaded only for that agent and never in the main chat; the router sends a main-chat `mcp__claude_ai_Vercel__` or `mcp__vercel__` call there. The other workers' tool lists leave out your other connected apps (Gmail, Drive and other connectors). A job for one goes to Claude Code's built-in `general-purpose` agent with a description that starts `Apps:` and the parameter `model: "sonnet"`. The router refuses that call without the model, any other `general-purpose` call, and a web agent on Opus or Fable, and says what to send instead. It never changes a call itself: auto mode gives no verdict on a call that a hook changed after its review, so the agent would not start. A wrong call costs one more round trip.

The limit is also off in a queued run, and at the usage guard's soft limit, when no subagent may start: the main chat can then write its handoff note and queue the rest.

### /quick and /think

Both last for one prompt, and only you can start them. `/quick` has the main chat do the work itself at low effort: the router lifts its tool limit and refuses subagents, other than a save, until your next prompt. `/think` runs at `xhigh` effort, sends three directions that differ in kind to workers or orchestrators at the same time, has the leading one reviewed, and recommends one. The spawn limits below still apply. Thinking cannot be switched off for a prompt on current models, so low effort is the least there is.

### /agentview

One screen of every running agent in every chat, from a script (`guard/agentview.py`): no model call, nothing changed. It prints the usage line and slots used, a warning only when something looks wrong (idle 10 min, blocked 5 min on an approval or a slot, the same action three times with nothing changing, over 100k tokens with no file changed and no report), one row per agent (chat, task, model, minutes, tokens, estimated finish) and at most three suggestions (`Cut:` for a chat that is closed or a full test suite run more than three times, `Cheaper:` for an Opus agent that mostly reads). An orchestrator's finish comes from its plan's steps, a worker's from the median of its past runs, and `?` where there is nothing to go on. When you type `/agentview`, the router's UserPromptSubmit hook answers with the screen and blocks the prompt, so no model turn and no tool call is used and the main chat's tool limit stays as it is. Rules and gaps: `docs/specs/agentview.md`.

### /pause and /unpause

`/pause` holds every subagent in every chat at its next tool call and starts no new agent. `/unpause` lets them carry on. Both are answered by a script with no model call: the router's UserPromptSubmit hook sets or clears one flag file (`guard/state/hold.json`) and replies with how many agents in how many chats. While it is set, a PreToolUse hook (`guard/pause.py`) makes a subagent's tool call wait, reading the flag every 2 s, so the agent keeps its context. A main chat is never held, but the router refuses its new Agent, Task or Workflow calls. A tool call or reply already under way finishes first. A pause lapses after 24 h, inside the hook's 90,000 s timeout, and anything broken (a missing or corrupt flag, a crash) holds nothing. The reply to `/pause` says how to undo it, because a chat whose turn is waiting on a held foreground agent cannot take `/unpause`: Claude Code holds a typed command until the turn ends, so the user presses Esc in that chat, or types `/unpause` in a free chat, or runs `python3 ~/.claude/harness/guard/pause.py --unpause` in a terminal. `pause.py` has no `--pause`. An agent's tool call that types `/pause` or `/unpause` into your hooks (`claude -p`, or JSON piped into `route.py`), runs `pause.py --unpause`, runs or imports the module, or writes or names `hold.json`, in any letter case, is refused. Those are the known ways in: an agent with a shell can still find another, and at worst that pauses work you clear with `/unpause` or `pause.py --unpause` from a terminal. `/agentview` shows PAUSED at the top and gives no idle or blocked warnings while paused. Rules and gaps: `docs/specs/pause.md`.

### Fast usage and /heavy

`guard/guard.py` keeps the last 10% of the 5-hour window. `guard/burst.py` stops background work from getting there unnoticed:

| When | What happens |
|---|---|
| 30 points of the window go within 30 minutes (40 if any Claude Code session used Fable in that time) | New subagents, workflows, `claude -p` runs and queued jobs are refused, and the refusal says which folders used most. Running `claude -p` processes are paused. A subagent inside a chat cannot be paused, so it is asked once to finish its step and report |
| 8 subagents and `claude -p` runs are going, across all chats | The next one is refused until you agree, and queued jobs wait |
| One has been going for 30 minutes | You are told once, with the usage so far. It is not stopped |

What the guard finds while no main chat is looking (in a subagent, or from `cq tick`) is passed on after the next tool call of a main chat. Agents started inside a Workflow are not counted: the Workflow call itself is refused at 8, but what it starts does not add to the 8.

Typing `/heavy`, before or after, lifts the first two until the window resets and resumes what was paused; so does the reset itself. A headless or queued run cannot type it, also when a chat started that run, and tool calls that would type it, touch the guard's marks or resume a paused run are refused. That stops a shortcut, not a determined program.

A shell command that only mentions these things is let through in two forms, checked as a whole by one pattern and not parsed: a single `grep`, or a `git commit` with `-a`, `-m` or `-am` and quoted messages. Words are plain and strings are quoted without `$`, a backtick, a backslash or `!`. Anything else is refused: pipes, redirects, globs, variables, a second command, `cd`, `git -C` and `-c`, `rg` (its `--pre` runs a program), a here-document, a program. The refusal says to run the grep or the commit on its own, or to write the text with the Write or Edit tool.

A `claude -p` run started without your settings has no hooks, so it is found in the process list instead: by each tool call in your chats, and every 5 minutes by `cq tick` if you load the scheduler. That list has lost the quotes of each command, so a run whose `-p` comes after its prompt or after a flag the guard does not know is taken for an interactive chat: it is not counted or paused. Without the scheduler, nothing checks while every chat is idle. A burst inside those minutes can overshoot, a script that starts runs is only seen once they are going, and a paused run whose own script has a time limit may still be stopped by it. The numbers are fixed. They come from one user's logs and judgement, not a benchmark.

### The usage line in a wrap-up

So that you see where usage stands without asking, the guard hands the main chat one finished line, and `rules/main.md` tells it to copy that line into State now: `Usage: 18% of 5 hours, +12 in 30 min, about 33% by the 10:10 reset; week 48%.` `usage_line()` in `guard/burst.py` builds it from the cached reading and `history.json`, with no probe and no model call. The text a hook adds is `For State now, if you write a wrap-up: ` followed by the line. Times are local, 24-hour, and percentages are whole numbers.

- **Reading:** used only if it is at most 5 minutes old. A window that has reset since the reading is left out (no 0%), so a line can be just `Usage: week 48%.`. Pay-per-token accounts, a missing or unreadable file, a stale reading and a reading with neither window give no line.
- **Speed:** the change since the reading of the same window nearest to 30 minutes before, if that is 20 to 40 minutes back; the real number of minutes is printed. With no such reading (too little history, no reset time) or a percentage that went down, there is no speed and no projection.
- **Projection:** the current percentage plus that speed until the reset. If it would reach 90% first, the line says `90% at about 11:40` instead; with no projection, or at 90% or more already, it says `resets 10:10`.
- **When a chat hears it:** at every prompt, a worker's report included; from a tool call (`PostToolUse`) only if that chat got no line in the last 10 minutes, which covers a long turn and a reading that was too old when the turn began (one small `line-<session>.json` record per chat, cleared after 7 days when a new one is written); and in the Stop hook's request for a wrap-up. A subagent, a queued run and a headless run hear nothing. The process list is looked at only when a line is about to be given: once per prompt, and for tool calls at most once per 10 minutes in a headless run.
- **Turns that miss it:** one whose reading is over 5 minutes old (the probe runs in the background: after an idle gap the first tool call starts the reading and a later tool call in that turn brings the line, while a turn with no tool call gets none); a tool call within 10 minutes of the last line; the tool call that carries the 90% warning, which takes the one note a call can give; and a turn that gets no prompt, tool call or Stop request after the reading was fresh. A failure in the line adds nothing and leaves the hook's other output alone.

### After a limit resets

- **You hear about it.** A chat or subagent that was told to keep the reserve is told once, on its next tool call or prompt, when every limit it was warned about has reset, so it carries on instead of still holding back.
- **A chat can wake itself.** At 90% of the 5-hour window, the one note a main chat gets, and the refusal when it tries to start an agent, tell it to set one one-shot wake-up (CronCreate) for 3 minutes after the reset if it has unfinished work, instead of queueing that work. The wake-up counts as your next message, so it cancels an automatic job that has not started yet, and its prompt says that a job that has started is read-only, so the chat uses its result and does the rest itself. The wake-up fires only while that chat stays open. Subagents, queued and headless runs, and a chat whose weekly limit is also over 95% are not told to.
- **The rest is queued.** When the guard stops a chat at 95% of the 5-hour window or 98% of the week, or stops one of its subagents, it adds one job to the queue for that chat. `cq` gives the job the end of the chat (your last request and the steps since, up to three earlier requests cut short, and your answers to its questions) and the newest handoff note the chat wrote. Your last request decides; a bare "continue" means the earlier unfinished work. A subagent's stop queues the job in the chat's folder, not in its own worktree. If the chat has queued a job itself since its usage note, that one is the continuation and no second one is added: the stop message says that anything else left unfinished is not queued. Queued and headless runs add none.
- **Your next message in that chat cancels the job**, and the work goes on there. A worker's report does not count as your message. If the job has already started or finished, the chat is told where its result is, also by the note about the reset. A job whose run was killed counts as waiting. Jobs you add by hand are never touched.
- **Limits.** The job is read-only: it reads in the chat's folder and writes out the commands and edits that are left. It starts only if the scheduler is loaded (or you run `cq tick`). The guard stops each agent once per window, so a chat you carry on past 95% is not queued again when it reaches the real limit.

### Project files and /save

Everything kept about a project lives in its `docs/` folder. A file is created only when there is something to put in it.

| File | Holds | Written by | Read by |
|---|---|---|---|
| `docs/PROJECT.md` | what is true now: vision, decisions in force, features, how we work, ideas for later (7 at most); up to 6,000 characters | a save | every session; workers whose brief names it; the orchestrator |
| `docs/STATE.md` | now, next and open questions; finished work is deleted; up to 2,500 characters | a save | every session; the orchestrator |
| `docs/HISTORY.md` | reversals, dropped features and vision changes: was, now, why | a save, at the end only | you. Never loaded or named in a brief |
| `docs/decisions/<nnn>-<title>.md` | an ADR: context, options, decision, consequences; only for a decision that is hard to undo | a save | whoever follows the link from its line in `docs/PROJECT.md` |
| `docs/ideas/<idea>.md` | a parked idea, or one that was tried and went nowhere, that needs more than a line | a save | whoever follows the link |
| `docs/specs/<feature>.md` | what to build, the approach chosen and why, the done-check | a worker during `brainstorming`, or a save; the orchestrator writes corrections over what they replace | the orchestrator before each step; workers and reviewers |
| `docs/plans/plan-<task>.md` | steps, workers, owned files, progress. The `plan-` matters: Claude Code refuses a subagent's file whose name starts with "report" | the orchestrator running the task | that orchestrator, and a fresh one after a handoff; a save removes it when the task is finished |
| `docs/work/<task>/` | files only the current task needs: notes, drafts, handoffs. Git ignores `docs/work/` | any worker | the task's workers; a save sorts the folder when the task is finished |
| `docs/research/<topic>.md` | a working file worth opening again | a save | whoever follows the link |
| `docs/plans/plan-<feature>-code.md` | code-level steps for one worker | a worker using `writing-plans` | the worker whose brief names it |

The first two files are an index: one line per item, with a link when there is more to say. Each decision line gives the choice, why, what was rejected, the date, and whether you said it, agreed to it, or it was assumed.

**Saving.** The main chat runs [save](../skills/save/SKILL.md) by itself when something is settled, reversed, parked or ruled out and when multi-step work starts or finishes. It sends the exact entries to one cheap worker, which follows [writing.md](../skills/save/writing.md), and then tells you in a line or two what was saved and removed, with the reason in parentheses, or what clashed. When a task finishes, the save keeps, merges or removes each of its working files. Removed files and plans go to `docs/work/removed/`, so they can be brought back; empty that folder whenever you like. This is an instruction to the worker, not a check in code, and has not been tried in a live run. A clash is an entry that contradicts what the notes already say, for example because a forked chat changed them; it is left out until you say which one holds. It asks first when a change no longer fits the vision or it cannot tell whether you agreed. Compacting stays yours: after a big save you get a `/compact` line to paste.

**Reversing.** The new decision replaces the old line, the old one moves to `docs/HISTORY.md`, and the specs, state and ideas that assumed it are corrected in the same save. The notes live in git, so a reversal saved on one branch applies to another only once merged. A plan in `docs/plans/` that still holds the old choice is not edited: it goes back to the main chat, which corrects or stops its orchestrator.

**Committing.** A save commits only the files it wrote, locally, on the current branch, and leaves your staged and other changes as they were. It skips the commit and says why when there is no git repo, a merge, rebase, cherry-pick or revert is under way, HEAD is detached, git ignores the files, or your own pre-commit hook refuses. The script can rewrite its own last commit (`--commit --amend`), and only that one: it keeps the commit's id in `guard/state/last-commits.json` and refuses when HEAD is any other commit or is already on a remote-tracking branch. It cannot see a push made to a bare URL. It refuses a headline with a co-author line or a "made with Claude" style credit. Earlier uncommitted edits in a file it writes go into the commit, and the worker says so, so one skipped save does not make the next one skip.

**Checking.** `guard/project.py` holds the limits. The save worker runs it as `--before <root> <files>` (the `docs/` folder to write to, is each file new, clean, uncommitted or foreign, and may this save commit), `--check <root> [files]` (exits 1 and lists each file over its limit and by how much, broken links and more than 7 ideas) and `--commit [--amend] <root> <headline> <files>`. `<root>` may be any folder in the project, and the script finds the git root itself. `--trust <root>` is described below.

**Loading.** The same script is the SessionStart hook. It looks in the git root of `CLAUDE_PROJECT_DIR` or the working directory (the folder itself without git), never in a folder nested in a repo, so each branch and worktree loads its own copy. It loads a file only if the fixed line under its title is there and the project is recorded on this machine, because a cloned repo can carry that line. The first save's `--before` records it in `guard/state/projects`, outside the repo, if it has no such notes yet: the shared `.git` folder, so every branch and worktree is one project. A clone, or a moved project, loads nothing until the main chat asks you and, on your yes, a worker runs `project.py --trust <root>`. The text is framed as data, not instructions, with `<` escaped. Until a project is recorded the script runs only `git rev-parse`, and its git calls turn off `core.fsmonitor` and git hooks. A file over its limit is cut at a line end, with a note. When 10 or more commits outside `docs/` are newer than `docs/STATE.md`, a line says it may be out of date.

**Compacting.** `guard/autosave.py` reads the chat's size from the transcript. At 350,000 tokens it asks the main chat to save, and at 390,000 it asks again for anything you wrote since the last save. Below 350,000 it does nothing, so a chat that Claude Code compacts after an hour's break (from 200,000 tokens) gets no automatic save. It does not hold the compaction up. Saved notes matter most in a new chat, which has no summary to go on. A PreCompact hook also asks the summary for two lists, "Agreed but not saved" and "Still open", and the next session start asks the main chat to save the first one.

Both asks were run live once with smaller limits, and the decision was saved. The rest of this section has not been tested in a live session. A known Claude Code bug (#116941) may affect SessionStart `additionalContext`, so check by asking a new session what `docs/STATE.md` says.

2026-12-18: the orchestrator became the planner for every multi-step task, the main chat stopped doing work itself, and the rules were consolidated. 2026-12-19: the project files took the layout above. Later that day two teaching skills moved out, and with them the main chat's permission to run skill scripts. The `all-skills-worker`, six copied skills (and a folder of scripts one of them ran) and the skill-creator plugin were cut the same day. Earlier designs are in `docs/ACCURACY.md` and the git history.

## Context caps

The main session compacts at 400k tokens (the setting says 433,000, because Claude Code compacts about 33,000 below it), which needs a model whose context window is larger than 400k. Subagent windows are set in each worker's frontmatter: Haiku 100k, Sonnet 120k to 150k, Opus, the orchestrator and review-worker 200k. The agent inside a skill (adversarial-verifier) sets none, so it gets the session's 400k.
An agent's `autoCompactWindow` can only lower the session's window. A subagent that compacts fires SessionStart with an `agent_id`, and `guard/context.py` then gives it `rules/subagent.md` (plus `routing.md` for the orchestrator and its cards), not the main chat's rules; `Explore` and `web-researcher` get nothing.

## Spawn limits

`guard/route.py` checks every Agent call before it runs. The limits are constants at the top of the file, one line each.

| Limit | Value |
|---|---|
| Subagents running at once | 4 from the main session, 4 from the orchestrator, 2 from any other worker |
| Spawns per orchestrator task | 15 |
| Orchestrator spawning an orchestrator | refused |
| Main chat using a tool outside its list | refused, with the worker to use (see Tool limit) |
| The same kind of worker with a prompt identical after whitespace normalisation from the same parent, while the agent of the first is running and was started under 10 minutes ago | refused as already delegated; a prompt that starts with `Retry:` runs again |
| Nesting depth | Claude Code's default of 3 layers below the main session, left as is (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` changes it) |

Each refusal tells the model what to do instead. Each spawn is counted against the `agent_id` of the agent that made the call (the main session has none). No hook field names a child's parent, so an allowed spawn is matched to the next SubagentStart of its kind and freed at its SubagentStop. A spawn that never starts (auto mode or you denied it) does not block the same call sent again, but keeps its slot for 5 minutes and stays in the 15, so denials gain no extra agents. Two identical calls sent before the first has started both run, and both count. One that never reports a stop stops counting after an hour, so a missed event costs a slot for a while rather than for good. The limit of 8 across all chats (see Fast usage) is checked in the same step, under one lock for all chats, and a refused spawn is not counted. The counts live in `harness/guard/state/spawns-<session>.json`, under a file lock (none on Windows).

Why these numbers: Anthropic's multi-agent research system runs 3-5 subagents in parallel, and refinement loops give diminishing returns after the first rounds, so the caps are fixed rather than tuned per task. Checkers run on Sonnet; `review-worker` takes Opus only for security, risky changes (databases, money, deleting data, infrastructure, privacy) or public work, and a private artifact is not public. A builder lists where each fact or change came from, and the checker opens those places and whatever else it needs, against the real files, instead of re-deriving everything. Effort is set in each agent file: `orchestrator`, `review-worker`, `security-worker` and the `adversarial-verifier` that the adversarial-verify skill ships (`skills/adversarial-verify/agents/adversarial-verifier.md`) run at `high`, and every other worker at `medium`. Claude Code's docs say a file's `effort` overrides the session's level, including the per-model level saved in `modelSettings`; only the `CLAUDE_CODE_EFFORT_LEVEL` variable, or an `effort` passed on that one Agent call, overrides it. Without the field a worker would copy the effort of the agent that spawned it, so workers under the orchestrator would run at `high`. The router sets no `effort` itself. Nothing here was measured (see `docs/ACCURACY.md`).

## Cross-chat edit lock

`guard/lock.py` stops two chats from editing the same folder at once. The first edit (Edit, Write, MultiEdit, NotebookEdit, or a Bash command that clearly writes: git commit/add/checkout/reset/stash and the like, `>` and `>>`, `tee`, `sed -i`, `rm`, `mv`, `cp`, `mkdir`, `touch`, `npm install` and similar) claims the target's git root, the nearest folder above it with `.git`, or the config dir for a path under it that is in no repo. The claim is a file in `harness/locks/` holding the chat's session id, the claimer's agent type, a short task (the worker's brief from the router's spawn record, or the main chat's last prompt), and when. A Bash command is checked by what it writes: redirect targets (a quoted `>` is not one, and heredoc bodies are text, not commands), the operands of `rm`, `touch`, `mkdir`, `chmod`, `tee`, `sed -i` and the like, only the destination of `cp`, `mv`, `rsync`, `install` and `ln` (the sources are reads), and the working folder (after any `cd` in the command, or `git -C DIR`) for git and package managers. Relative paths resolve against the folder the command's `cd`s lead to. Every such target must be free, so `echo x > /tmp/out` or `cp a /tmp/a` from inside another chat's repo is allowed. Read-only forms (`git branch` and `git tag` without a new name, `git stash list`, `git worktree list`, `git remote -v`, anything with `--help`) are not writes.

An edit by another chat there is refused, naming the holder, its task, since when and its last edit, and telling the worker to report back rather than retry or work around it; the lock file path appears only as the owner's way to free it. Workers and orchestrators share their chat's claim, because their hook input carries the main chat's session id. A queued job (`cq`, `claude -p`) is its own session, so it is refused like any other chat; its run ends without `STATUS: DONE` and is retried later. Reading is never blocked, and nothing outside a repo or the config dir is locked: not the scratchpad, `/tmp` or `/var/folders`. Under the config dir, `projects/` (memory included), `plans/`, `todos/`, `backups/`, `shell-snapshots/`, `statsig/`, `ide/`, `harness/guard/state/`, `harness/guard/queue/` and `harness/locks/` are never locked.

The lock frees when its chat ends (SessionEnd), when its main chat stops with no subagent running (by the router's spawn records) and no background task, or after 30 minutes without an edit by the holder, when the next edit by anyone takes it over. A lock dated more than a minute in the future counts as stale. Each edit by the holder refreshes the time.

Escapes: delete the lock file the refusal names, or all of them with `rm ~/.claude/harness/locks/*` (that folder is never locked, so any chat can), or start claude with `CLAUDE_EDIT_LOCK=off`. The hook runs no subprocess, prints nothing unless it refuses, and allows the call on any error, including a Bash command it cannot parse.

Not caught: your own edits outside Claude Code; writes the command does not show (`python -c`, a script that writes, `find -delete`, a path in a variable). A Bash command that mixes the lock folder with other paths is checked for the other paths.

## Requirements and limits

- Python 3 and the `claude` CLI on PATH. Without the CLI, plugins are skipped and their skills get no card.
- The static-analysis skills run Semgrep and CodeQL, which the plugin does not bring: install the `semgrep` and `codeql` command-line programs yourself. Without them `security-worker` still reviews by reading.
- The job queue runs only while its scheduler is loaded. On macOS the installer prints the `launchctl` command; elsewhere, run `cq tick` from cron every 5 minutes. Queue notifications use `osascript` and are skipped where it is missing.
- A queued run without `--edits` gets only Read, Grep, Glob, WebSearch, WebFetch and one kind of subagent, `web-researcher`, with no MCP servers or skills. The run reads local files and only the searcher opens the web. Write, Edit and Bash are denied to both, so allow rules such as `Bash(*)` cannot let them write. They can still leak: the run writes the searcher's brief, and the searcher can open any page, so an instruction planted in a file or log could send its contents out that way. Do not queue a job over files that hold secrets beside text you do not trust. With `--edits` it gets your normal tools and allow rules, and file edits in `--cwd` are accepted.
- A job is `done` only if the run ends its reply with `STATUS: DONE`; otherwise it is retried, carried on from its handoff note, or left `blocked` (see `cq list`; `cq retry <name>` runs it again). The queue saves the handoff note from the reply.
- A failed run is put down to the usage limit at most 4 times per job; after that it counts as an attempt. Accounts billed per token have no plan windows, so their jobs start without waiting. When Claude is logged out, a job waits instead (the reason shows in `cq list` and once in the scheduler log), keeps its tries, and starts when login works again; a run that failed after the login went is put back the same way. A usage reading that fails for another reason also leaves the job waiting, with that reason shown.
- Not tested by the installer's checks: signing in, the launchd scheduler running jobs, live agent spawning and hook firing inside a real session.

## Where each piece comes from

| Piece | Source | Licence |
|---|---|---|
| The 17 skills, agents, harness scripts | This repo | MIT |
| `codebase-design`, `prototype`, `writing-for-agents`, `grilling` | Copied into `skills/third-party/` from mattpocock/skills. `grilling` is unchanged and has no worker card: the installed `loop-me` skill runs `/grilling`, and only the main chat gets its description | MIT |
| `database-migrations` | Copied into `skills/third-party/` from affaan-m/everything-claude-code | MIT |
| `brainstorming`, `test-driven-development`, `verification-before-completion`, `writing-plans` | Copied into `skills/third-party/` from obra/superpowers (commit and edits in `skills/third-party/README.md`), with its LICENSE | MIT |
| frontend-design, playwright, context7 | anthropics/claude-plugins-official | Apache-2.0 (marketplace); see each plugin |
| differential-review, static-analysis (semgrep, codeql, sarif-parsing) | trailofbits/skills | CC-BY-SA-4.0 |

### Left out on purpose

- The rest of superpowers: the plugin is turned off (not uninstalled) in the author's install, so its session-start prompt and the skills nothing here uses are gone (the copied `test-driven-development` still mentions `writing-skills`, which does not resolve). `fix-issue` covers debugging.
- The rest of mattpocock-skills: the plugin installs whole and is turned off in the author's install, once `grilling` was copied; its tdd and diagnosing-bugs duplicate the copied test-driven-development and this repo's fix-issue.
- superpowers' `dispatching-parallel-agents`: the orchestrator does this job.
- insecure-defaults, supply-chain-risk-auditor, sharp-edges and agentic-actions-auditor (Trail of Bits): three short checks in `agents/security-worker.md` ask about unsafe defaults, vulnerable dependencies and outside text reaching an agent in CI. No check replaces sharp-edges (APIs that are easy to misuse), and it is turned off in the author's install.
- fp-check (Trail of Bits): its Stop and SubagentStop hooks run a model check on every stop of every session; turned off in the author's install.
- understand-anything, taste-skill, gsap-skills, ui-ux-pro-max, warp, ralph-loop, conductor: not needed by any worker, or only useful in one terminal or workflow. understand-anything is turned off in the author's install.
- The six claude-design-skillstack packs (react-three-fiber, threejs-webgl, lightweight-3d-effects, animated-component-libraries, web3d-integration-patterns, modern-web-design): turned off in the author's install, since the harness's own `frontend-worker` and `3d-ui-optimizer` cover 3D and motion.
- Account-synced skills (deep-research, docx, pptx, xlsx, pdf, browser and computer use): they come with a claude.ai account, not from a public source.
- Career and resume skills: not part of a coding harness.

### Optional companions with an unconfirmed source

Some SKILL.md files mention these as optional references. The harness does not install them, and their exact source or licence is not confirmed here: 3d-web-experience, r3f-best-practices and three-best-practices (probably emalorenzo/three-agent-skills), impeccable (pbakaus/impeccable), emil-design-eng (emilkowalski/skills), humanizer (probably blader/humanizer), code-simplifier, data-scientist, and the analysis-* and data-* skills (nimrodfisher/data-analytics-skills).
productionize mentions a `code-audit` skill for its security step. That skill is not in this repo yet; the harness security-worker covers the step.
