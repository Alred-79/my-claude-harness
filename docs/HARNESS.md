# The coding harness

`./install.sh` turns a fresh Claude Code install into this harness. `./uninstall.sh` undoes it.
Both take `--config-dir DIR` (default `$CLAUDE_CONFIG_DIR`, else `~/.claude`). `--skip-plugins` installs without third-party plugins.

## Why an installer, not a plugin

A plugin cannot ship a CLAUDE.md or settings such as `autoCompactWindow`, `statusLine` or user-level hooks, and plugin agents are namespaced and ignore `hooks`, `permissionMode` and `mcpServers`.
The routing rules, the 400k main-session cap and the usage guard live there, so only a script that merges them delivers the harness in one step.

## What it changes

Everything is recorded in `<config>/harness/manifest.json`. On the first run, `settings.json` and `CLAUDE.md` are copied to `<config>/backups/harness-<time>/` before anything edits them.

| Where | What |
|---|---|
| `agents/` | 14 workers, the orchestrator. A file of yours with the same name is moved to the backup and put back on uninstall. |
| `skills/` | The 23 skills in this repo (10 with eval cases in `evals/` folders, which are left out and have run once with no gain claimed, and `save`, `light`, `quick`, `think`, `heavy`, `override`, `agentview`, `pause`, `unpause`, `handsoff`, `handson`, `wipe` and `adr`), plus the 9 in `skills/third-party/`. |
| `harness/` | Usage guard, routing and rules hooks (router, rules, project files), `rules/`, the `cq` job queue, the disk wipe (`guard/wipe.py` with its kinds in `guard/wipe_kinds.py` and `guard/wipe_copies.py`, background sweep started by `cq tick`, rules in `docs/specs/wipe.md`; wipe only lists temp files of ended chats), the install cleanup (`guard/cleanup.py` with `guard/copies.py`, also run by `cq tick`, removes some leftover installs in chats' temp folders, rules in `docs/specs/cleanup.md`), `guard/page.py` with `page.html` (turns a long answer into one versioned private page, rules in `docs/specs/chat-pages.md`), `menus.py`, `bin/cheap-agent` (low-cost chat, about 3k tokens) with its `cheap-agent-prompt.md`, and a launchd plist for the queue (written, never loaded). |
| `settings.json` | PreToolUse and PostToolUse hooks for the guard and router (the router sees every tool call, to limit the main chat's tools), a PreToolUse hook on Bash, Monitor, PowerShell, Edit, Write, MultiEdit, NotebookEdit and MCP tools that runs the safety hook `guard/invariants.py` with `onFailure: block` (see Safety hook), SessionStart hooks that add the rules, the project files and a save list still waiting for your yes (`project.py --waiting`), PreCompact hooks that save and compact on `/compact yes`, and otherwise tell the summary that an unanswered list is not agreed, a SubagentStart hook that adds the worker rules, a SessionStart hook with `matcher: compact` that runs `route.py` so a subagent hears the level again after it compacts, a PreToolUse hook on every tool with a 90,000 s timeout that holds subagents while `/pause` is on (`guard/pause.py`), SubagentStart and SubagentStop hooks that let the router count running subagents, a Stop hook that asks once for a wrap-up whenever an agent the main chat started finishes, even while others run (see Wrap-ups), and gives the usage line for its State now, a status line showing model and usage (only if you have none), UserPromptSubmit, PostToolUse and Stop hooks that ask the main chat to save before a compaction, a UserPromptSubmit hook that answers `/agentview`, `/pause`, `/unpause`, `/wipe`, `/wipe list`, `/wipe status`, `/wipe yes` and `/wipe no` (`docs/specs/wipe.md`; `/wipe` deletes what the sweep deletes by itself plus old installers in Downloads, old Trash and what you answered yes to, project build folders go only when picked with `/wipe yes`; the router also refuses a tool call that would start a wipe), records `/handsoff` and `/handson`, spots `/heavy`, `/quick` and the words "quick question", adds the quick skill's instructions when `/quick` does not start the message, and gives the main chat the usage line, PreToolUse (Edit, Write, MultiEdit, NotebookEdit, Bash), Stop, SubagentStop and SessionEnd hooks for the cross-chat edit lock, async UserPromptSubmit, Stop, StopFailure and SubagentStart hooks and an Interrupt hook that keep the Mac awake while a turn or background work is live (`guard/awake.py`), async PostToolUse and PostToolUseFailure hooks that bring that hold back when the next tool call ends after you gave an answer (`guard/awake_tool.py`), `autoCompactWindow: 433000`, `idleCompaction: false`, and `skillOverrides` that list every skill by name only except `brainstorming`, `save`, `grilling` and `light` (a setting you already made wins). Your other keys and hooks are kept. |
| `CLAUDE.md` | One marked block holding `harness/rules/shared.md`, the working style that sessions and workers both need, including the hands on and hands off levels. Text outside the block is untouched. |
| Plugins | The plugins in `harness/plugins.json`, installed from their own marketplaces with `claude plugin install`. Failures are reported and skipped. A plugin an earlier run of this installer added that the list no longer names (such as superpowers) is uninstalled; one you installed yourself is left alone. A plugin marked `library` in `plugins.json` (frontend-design, differential-review, static-analysis) is installed switched off. `menus.py --library` copies its skills into `harness/skill-library/`, which Claude Code does not load, so its descriptions stay out of the main chat and a worker reads the copy by path. The same folder holds copies of the author's other local plugins (gsap-skills, taste-skill, the rest of Trail of Bits) and the claude.ai document skills (pdf, docx, xlsx, pptx, docs), when those exist on the machine. A pointer to a file that is missing is skipped. Turn the superpowers plugin off if it is on: its skills write specs to `docs/superpowers/`, where `save` does not look. |

After installing, `menus.py` writes each worker's skill cards to `harness/cards/<worker>.md`, and a hook adds them when that worker starts: two sentences per installed skill, when to use it and how it fits with the others. One table, `SKILLS` in that file, holds the cards and says which workers get each; [SKILLS.md](SKILLS.md) is generated from it. Builders (engineering-worker, worker-sonnet, worker-opus) get the cards for planning, building, migrations, library choice, production and checking, specialists get only their own, and the orchestrator gets all of them (about 1,000 tokens with every plugin installed), because it names skills in its workers' briefs. `Explore`, `web-researcher`, `worker-haiku` and `vercel-worker` get none. A `general-purpose` agent, which runs `Apps:` jobs, gets one line saying where the document skills are, when the library holds them. Cards do not always work, so a brief should name the skill it needs. A worker opens a skill only when its card fits a step, and hands back unrelated extra parts, and unmentioned changes to shared things, under a `HANDED BACK:` line; the orchestrator or main chat sends each to a fresh worker.
Claude Code cuts a hook's text to a 2,000 character preview when it is over 10,000 characters, so a test keeps every agent's text under that.
`menus.py` also adds Playwright or Context7 tools to the workers that use them, only when those plugins are present. An agent whose tool list names a missing MCP server can fail to launch, so that list is never written ahead of time.
Run `python3 <config>/harness/menus.py` again after adding or removing skills.

Rerunning `install.sh` updates the files, removes skills and agents this version no longer ships, and changes nothing else. Uninstall removes the skills, agents, hooks, status line, rules block and the plugins and marketplaces it added. If nothing else changed, it puts back the original `settings.json` and `CLAUDE.md` byte for byte. The backup folder is kept, and any queued jobs (with their logs and results) are moved into it.

## Who reads which rules

Each rule is written in one place, the file that reaches exactly the agents that need it.

| File | Added by | Read by | Holds |
|---|---|---|---|
| `rules/shared.md` | the block in `CLAUDE.md` | sessions, and workers except `Explore` and `web-researcher` | how to work and report, the hands on and hands off levels, the always surface list, queueing long jobs |
| `rules/main.md` | SessionStart hook | the main chat | understand and shape specs, commission, steer, decide, suggest and run a save; its two skills; the wrap-up format, which `guard/wrapup.py` also reads from here, and the instruction to copy the hook's `Usage:` line into State now |
| `rules/routing.md` | SessionStart hook, and SubagentStart for `orchestrator` | the main chat, the `orchestrator`, and queued runs with `--edits` | who does what, briefs, scouting, when to verify, handoffs. An orchestrator gets it without the Scout and Verification parts, since its own file covers them |
| `rules/subagent.md` | SubagentStart hook, and SessionStart after a subagent compacts (the hook input then has an `agent_id`) | workers except `Explore` and `web-researcher`, and the `orchestrator` | reading the brief's files and skills, matching steps to the skill cards, what to hand back, not being able to ask, listing where each fact or change came from, short returns, the HANDOFF block |
| `agents/<name>.md` | Claude Code | that agent | only what makes it different |
| `cards/<name>.md` | SubagentStart hook | that agent | when to use each of its skills; written by `menus.py` |

Limits that a hook enforces are explained in the hook's refusal and not in the rules. In a trusted project with a live never-break rule, every subagent is also told the rule titles when it starts, as project data (`guard/handslevel.py`).

## How work flows

You talk only to the main chat. A single lookup that only reads goes to one worker and a save to the save worker. A small or medium feature, fix or refactor takes the `light` skill (also `/light <task>`): one Sonnet builder, one review, then the same builder lands it and runs the full suite once. Code that deletes data, guards security or handles sign in, money, privacy or migrations, and work that needs a spec, never goes that way. Every other task goes to an `orchestrator` (Sonnet; Opus only with a reason the router checks, see Who gets Opus), which owns it end to end, plans it fresh, adds the helpers and verification it needs, and returns one report. Independent pieces get one orchestrator each. Tasks whose files overlap run one after another. Hooks cap how many run at once (see Spawn limits). An orchestrator that fills up hands off and the main chat starts the next (see Orchestrator handoffs). A later message on the same task, or a correction, goes back to that orchestrator by SendMessage while its context has room. A security-guidance finding goes to the orchestrator whose work it covers, else to a fresh worker (see Security review switch). For a correction the orchestrator changes the spec, reopens the steps it touches and re-reads the spec before each step (see Shaping and building). Its checks follow the elephant and goldfish pattern of Google's [elephant-goldfish-model](https://github.com/google/elephant-goldfish-model) plugin: each reviewer sees only the artifact, the builder's source list and the spec. Normal work gets one full check, which also runs the thing where it can. Important work (databases, money, security, deleting files, privacy, public) gets two full checks at once: one reads it against its sources, the other uses a method chosen from the kind of work (run it with odd inputs or attack it for code and services, recheck every figure and "apply here" claim in the sources for research, a cold hostile read for writing, play it for games). Then come rounds that check only what changed and similar spots nearby. A round-1 check needs enough turns and permission to run things, and one that ran out of turns or skipped its sources does not count and is run again, up to 3 runs in total. Under hands on there are at most two such rounds, stopping at the first clean one. A rewrite or a large new section restarts the count. At the limit the orchestrator stops patching and lists what is open. Another round needs your yes. Under hands off there is no round limit and the loop ends at a stop condition (see Hands on and hands off). The evidence is in `research/review-rounds-2026-12-20/REPORT.md` (kept outside this repo). The second method is fixed by kind of work, not chosen after round 1, since that was clear from the kind alone in 42 of 50 cases.

### Tool limit

`guard/route.py` limits the main chat (calls with no `agent_id`) to Agent and Task, SendMessage, TaskStop, TaskOutput, TaskCreate, TaskUpdate, TaskList, TaskGet, TodoWrite, ToolSearch, AskUserQuestion, Skill, and ExitPlanMode and EnterPlanMode. It may also read files under `<config>/skills/` (or `CLAUDE_SKILL_DIR`), because `brainstorming` and `save` each have a second file, and read and write its plan-mode plan under `<config>/plans/`. It may Read the stored orchestrator reports `<STATE>/reports/*.md`. It may Read, Write and Edit only the `*.md` files directly inside its own project's memory folder `<config>/projects/<folder>/memory/`, where `<folder>` is the one holding the chat's transcript, and a path with `..` or a link below `<config>/projects/` is refused; a linked config folder is allowed and a memory file with a hard link is refused (one in `plans/` is not detected). A chat started in a subfolder or worktree of a git repo is refused the repo's memory, which is kept under the repo's own folder. Paths are resolved with `realpath` and compared by path components, so `..`, symlinks and a project's own `skills/` or `plans/` folder do not qualify. Any other tool is refused, Bash included, and the refusal names the worker to use. This is a routing nudge, not a sandbox. `CLAUDE_MAIN_TOOLS=all` lifts it (an Opus main chat is still sent to `web-researcher` for web search). Workers and the orchestrator are not limited.

**Who gets Opus** (2026-12-31, because rule text alone did not hold). The router refuses an Agent call with an Opus or Fable `model` unless its prompt has a reason line that checks out: a `retry` of a Sonnet run in the spawn log that has ended (the hook cannot tell whether it failed), a `decision` with its cost, a `guard-review` by `review-worker` or `security-worker`, or a `user` quote found in a prompt you typed. Quoting the single word "opus" is enough. A mention does not count when a "no" word ("not", "no", "never", "stop", "without", "avoid", "quit", "instead of", any "n't" word and the like) comes anywhere before the model name in the same clause. The exceptions are "why not", "why don't", "don't hesitate", "not enough", "stop until", "no problem" and "if sonnet can't". So "do not use opus" and "this doesn't need opus" are refused. A later prompt cancels an older choice only when such a clause reads as an order, for example "don't use opus", "no more opus", "stop using opus" or "use sonnet, not opus". A question or a complaint such as "why are you not using opus?" does not cancel. A no "for" or "on" another job than the one you said yes to is meant to be ignored too, though a review found it can still cancel. The refusal then says you said no, and typing `use opus` again clears it. This is a word rule that does not know which job a spawn is for. It passes a no that comes after the name ("opus is not needed", "opus? no"), a later no in other words ("drop opus", "I don't need opus"), and "that is not enough reason to use opus". A question or complaint that holds the quote, such as "how much does opus cost", passes too. Some honest requests are refused, such as "not sonnet use opus" with no comma. A later no such as "for now don't use opus", "can you stop using opus?" or "I told you not to use opus" does not cancel an earlier yes. Some plain yeses such as "don't forget to use opus" or "no worries use opus" are refused as a no, and the way through is `model: "sonnet"` or typing `use opus` and quoting just that. The guard keeps the last 20 prompts that name Opus in its `state/`, up to 20,000 characters each, taken from around the mentions, newest first. The formats are in `rules/routing.md`. The `claude` agent must be given a `model`. No line is needed while `/heavy` is on. After it ends, a SendMessage that would restart a stopped or interrupted agent that had Opus only from it is refused, whether the agent is named by id or by name. One to such an agent still running passes. At the 90% usage mark a SendMessage that would restart a finished agent is refused, and one to a running agent passes. The check fails open. The Sonnet routing that came with this check MISSED its bar by one check. The bar was no fewer checks passed, clearly lower cost and no more than 15% slower overall. In six jobs run once each, the new model pick passed 51 of 53 code checks against 52 of 53 for the old, cost $2.17 against $6.57 and took 2,048 seconds of run time against 3,162. It was landed anyway (assumed, 2026-12-31). The jobs compare the model picks, not the router check.

Vercel work goes to `vercel-worker`, whose frontmatter defines the Vercel MCP server (`https://mcp.vercel.com`, sign-in once with `/mcp`) so its tools are loaded only for that agent and never in the main chat; the router sends a main-chat `mcp__claude_ai_Vercel__` or `mcp__vercel__` call there. The other workers' tool lists leave out your other connected apps (Gmail, Drive and other connectors). A job for one goes to Claude Code's built-in `general-purpose` agent with a description that starts `Apps:` and the parameter `model: "sonnet"`. The router refuses that call without the model, any other `general-purpose` call, and a web agent on Opus or Fable, and says what to send instead. It never changes a call itself: auto mode gives no verdict on a call that a hook changed after its review, so the agent would not start. A wrong call costs one more round trip. A refused browser call is told the exact corrected call. Work in the user's Chrome goes to `general-purpose` on Sonnet with `Apps:`, and `browser-worker` does not run on Opus.

The limit is also off in a queued run, and at the usage guard's soft limit, when no subagent may start: the main chat can then write its handoff note and queue the rest.

### Hands on and hands off

One switch, set for each main chat, says how far Claude goes before it stops to ask. Hands on is the fixed default at the start of every chat. You type `/handsoff` to turn hands off on for that chat and `/handson` to turn it back. It lasts until the chat ends or you type `/handson`. There is no other setting.

At both levels, work you asked for carries on with Claude's recommendation while the next step stays local and can be undone, such as another fix round, a recheck, a draft edit or a local commit. A real fork is a choice where the options trade off differently and Claude is unsure.

| | Hands on | Hands off |
|---|---|---|
| Real fork in the main chat | Asks you | Takes the recommendation |
| Real fork in an orchestrator or worker | Returns it as an open question | Takes the recommendation and lists it in its report |
| Vague ask | Shapes a spec or asks at a fork | Runs without a spec, on Claude's judgement |
| Always surface step | Asks you, or returns it as open | Skips it and lists it as waiting |
| Review rounds after round 1 | At most two | No limit |

A choice made this way is marked `assumed`. It is named in the wrap-up and is never recorded as your decision. It goes into the save queue so `/save` can put it to you. State now in the wrap-up shows the current level.

**Hands off.** Nothing asks you in the middle of a run and no turn ends on a question. Before a build starts it may still ask about its cost or which reading you mean. An orchestrator keeps iterating and may add side work or depart from the literal ask. It stops when the work is done and a review finds no blockers or majors, when a round finds no fewer problems than the last, when it needs an answer only you have, when the next step is always surface or when the task cannot be done. Each step is one commit of named paths with an `Assumed: <choice>` line in its message, so you can undo it. A step git cannot undo is never `assumed`. It is skipped and listed as waiting.

**Always surface.** These wait for your yes at both levels. Nothing switches that off.

- push, publish or deploy
- deleting data
- sending or posting anything outward
- more than 36 agents at once or more than 90 minutes of work (one yes to a build covers all of it)
- reversing a decision you recorded, unasked
- changing or removing an invariant (see `/adr` under Project files and /save)
- anything blocking
- changes to the live `~/.claude` setup beyond the fix you just asked for
- any other step that is irreversible or changes shared state, such as rewriting shared history
- anything named on the `Always ask me about:` line in the project's `docs/PROJECT.md`, which you write. Put all the items on that one line after the colon.

**How the level reaches agents.** The level applies to every orchestrator and agent the chat starts. A subagent cannot choose one, since it cannot ask you. The rules in `rules/shared.md` describe both levels. When hands off is on, a hook adds a line saying so to each subagent as it starts and to the main chat at every prompt you type. That line comes only under hands off. The owner's `Always ask me about:` line reaches agents at every level, as a list of topics marked as data. It is read only from a `docs/PROJECT.md` that loads as project notes (saved with its marker line, in a project you have trusted). An agent that was already running when you typed `/handsoff` keeps the level it started with. After `/handson` the main chat tells running agents that hands on is back.

#### Safety hook

Most of the list above is a rule that agents follow. `guard/invariants.py` enforces part of it on the main chat and subagents alike, before a call runs.

| Call | Hands on | Hands off or unattended run |
|---|---|---|
| Sweeping git (`reset --hard`, `checkout .`, `stash`, `clean`, `add -A`, `commit -a` and the like) | Refused | Refused |
| `git worktree add` | Refused | Refused |
| A commit whose staged diff or named paths hold a known secret pattern | Refused | Refused |
| Push, publish, deploy, billable cloud create, outward `gh` or MCP call, edit of a record marked `Invariant: yes` | Asks you | Refused |

A hands level the hook cannot read counts as hands on.

- A command with no guarded step passes.
- A guarded step must be a simple command or part of a plain chain or pipe. Anything else holding one is refused, with a message to run that step as its own command.
- A form the hook cannot read, such as `$x push`, is asked about only in an attended main chat under hands on. A subagent, a `/quick` reply and a chat under hands off get a refusal with a form that passes. When much the same command comes back, the refusal says to stop and report the step as open. A call that makes the hook itself fail is refused.
- A backtick inside inline Python code counts as a call to a shell. So code that holds one near a guarded word, such as a printed `` `git push` ``, is a form the hook cannot read, even when it only prints.
- A commit that names a path `git rm` already took out is refused. The message says to commit with no path when everything staged is yours, and otherwise to leave the commit and report it as open.
- The commit message is scanned for secrets too. So is a file taken out of the index but still on disk, when a commit names a folder or pattern that holds it. A commit is refused when the same command writes to a path that still holds a `$`.

A deploy also counts when any word of an `npm`, `npx`, `pnpm`, `pnpx`, `yarn`, `bun` or `bunx` command holds deploy, publish or release, wherever the word sits. Test files are not left out, so `npm test -- deploy.test.ts` is stopped, and so is `npm view release-it`. A command whose first word after `npm`, `pnpm`, `yarn` or `bun` is an install verb (`install`, `i`, `add`, `ci`, `remove`, `uninstall`) is not stopped for these words, and neither is a plain `npm publish --dry-run`. A shell script run by its path counts when its name holds one of these words, such as `bash deploy.sh`. A Python or Node script counts only when it is named exactly deploy, publish or release, with or without a file extension. So does a module run with `python -m` and a `manage.py` command. `python -m twine upload` is read as `twine upload`. Such a script, module or `manage.py` command passes with `--help` anywhere after it. `make deploy --help` and `python -m twine upload --help` pass when only plain words come before `--help`. `vercel --help`, `gh-pages --help`, `np --help` and `semantic-release --help` pass too. A `make`, `just` or `rake` target counts when it holds one of the words. `dropdb` and a `psql` command or here-document that drops a database or schema count too. No file is ever read. Aliases set elsewhere do pass. The hook does not see every way to delete data or every other irreversible step.

Cloud commands are judged by their verb. An `aws` verb passes only when it reads or sets up this machine. `gcloud` and `az` also count a list of changing verbs, such as `add-iam-policy-binding`. `gsutil` and `bq` are not judged. A `gcloud storage rsync` from a bucket to a local folder passes. A changing word such as `delete` or `deploy` after an `aws`, `gcloud` or `az` read verb is stopped too, even when it is only a resource's name. An MCP tool is judged by the words of its name. One that starts with a read verb passes, and browser tools pass. One with an outward word in its name, such as send, post or upload, is stopped even after a read verb or on a browser server.

Forced database and push commands count too, through a package runner or run directly. All the words of one row must be there, wherever they sit.

| Tool | Words |
|---|---|
| `prisma` | `migrate deploy`, `migrate reset`, `--force-reset` or `--accept-data-loss` |
| `drizzle-kit` | `push --force` |
| `supabase` | `db push` |
| `amplify` | `push` |
| `surge` | any command |
| `wrangler` | `d1 execute --remote` |
| any program except git and ones that only read | a word with `db:drop`, `db:reset`, `db:purge`, `db:truncate_all` or `db:migrate:reset` |

Other options are not read, so `supabase db push --dry-run` and `npm view surge` are stopped as well. The value after `--name` counts as a word, so `npx prisma migrate dev --name reset` is stopped. Written as `--name=reset` it passes. The install verbs above are exempt here too. `prisma migrate dev` and a plain `prisma db push` or `drizzle-kit push` pass.

### /quick and /think

Both hold for one message, and only you can start them. `/quick` as the first or last word of your message, or the words "quick question" anywhere in any case, has the main chat do the work itself (at low effort only when the message starts with `/quick`, since a hook cannot change effort, and the hook adds the skill's instructions for the other ways): the router lifts its tool limit and refuses subagents, other than a save, for every call of that message's reply, through automatic compaction and a notification inside it. A plain message you type meanwhile ends it. `/quick` alone is answered and lifts nothing. `/think` runs at `xhigh` effort, sends three directions that differ in kind to workers or orchestrators at the same time, has the leading one reviewed, and recommends one. The spawn limits below still apply. Thinking cannot be switched off for one message on current models, so low effort is the least there is.

### /agentview

One screen of every running agent in every chat, from a script (`guard/agentview.py`): no model call, nothing changed. The first line gives the 5 hour and weekly figures and `all n/36`. Then comes a tree by chat, each heading with orchestrators n/8 and agents n/10. A row has the type, task, model, tokens, run time, state (`starting`, `waiting on N` or `idle Nm`) and time left, which comes from past runs and is `no estimate` where there are too few. It also shows `Paused, not counted`, `Ended, needs a next step` for orchestrators of the last 24 hours that wait for your answer, held jobs, a warning only when something looks wrong (idle 10 min, blocked 5 min on an approval or a slot, the same action three times with nothing changing, over 100k tokens with no file changed and no report) and at most three suggestions (`Cut:` or `Cheaper:`). An Overlaps section looks at running tasks. It flags a file two plans own, a changed file no plan owns, two plans on one spec and a decision file changed after a task started. It runs no git in project repos (a repo's config can make git run code). Changed files come from file times since each running task started, in a walk with a shared time limit and entry cap that follows no symlinks and skips large folders such as .git and node_modules. If the walk stops early the line says `walk cut short`. A known limit is that deletes and renames are missed in a folder where a skipped entry such as .git is newer, because the folder's own time is what finds them. When you type `/agentview`, the router's UserPromptSubmit hook answers with the screen and blocks the prompt, so no model turn or tool call is used. Rules and gaps: `docs/specs/agentview.md`.

Claude Code shows such a block as a hook blocking what you typed, so the reply starts with a line that names what follows: `Your /agentview screen:`, or `Your /pause result:` before the result of `/pause`, and the same for `/unpause`, `/override off` and `/quick` sent with no request. It claims no success. A refusal or an error is shown alone.

`Warnings` also has one line for a chat that has run on without you (`guard/slowburn.py`). It counts from the last time you were there. That is a message you typed, a question you answered, a plan you approved or a call you refused with a reason. The chat must be 2 hours past that. It must also have spent about $50 at list price, be on course to spend about $200 or have started 50 agents. A finished chat is left out. The main chat gets one note for that stretch. Nothing is stopped or refused. Headless chats are left out. False alarms are not measured. The numbers and other gaps are under Slow burn in `docs/specs/agentview.md`.

### /pause and /unpause

`/pause` holds every subagent in every chat at its next tool call and starts no new agent. The guard sets the same hold itself at 95% usage (see After a limit resets), and `/agentview` shows which kind it is. `/unpause` lets them carry on. Both are answered by a script with no model call: the router's UserPromptSubmit hook sets or clears one flag file (`guard/state/hold.json`) and replies with how many agents in how many chats. While it is set, a PreToolUse hook (`guard/pause.py`) makes a subagent's tool call wait, reading the flag every 2 s, so the agent keeps its context. A main chat is never held, but the router refuses its new Agent, Task or Workflow calls. A tool call or reply already under way finishes first. A pause lapses after 24 h, inside the hook's 90,000 s timeout, and anything broken (a missing or corrupt flag, a crash) holds nothing. The reply to `/pause` says how to undo it, because a chat whose turn is waiting on a held foreground agent cannot take `/unpause`: Claude Code holds a typed command until the turn ends, so the user presses Esc in that chat, or types `/unpause` in a free chat, or runs `python3 ~/.claude/harness/guard/pause.py --unpause` in a terminal. `pause.py` has no `--pause`. A tool call, from an agent or a main chat, that types `/pause` or `/unpause` into your hooks (`claude -p`, or JSON piped into `route.py`), runs `pause.py --unpause`, runs or imports the module, or writes or names `hold.json`, in any letter case, is refused. In a headless or queued run a typed `/pause` or `/unpause` is blocked and changes nothing. Those are the known ways in: an agent with a shell can still find another, and at worst that pauses work you clear with `/unpause` or `pause.py --unpause` from a terminal. `/agentview` shows PAUSED at the top and gives no idle or blocked warnings while paused. Rules and gaps: `docs/specs/pause.md`.

### Fast usage and /heavy

`guard/guard.py` keeps the last 10% of the 5-hour window. `guard/burst.py` stops background work from getting there unnoticed:

| When | What happens |
|---|---|
| 30 points of the window go within 30 minutes (40 if any Claude Code session used Fable in that time) | New subagents, workflows, `claude -p` runs and queued jobs are refused, and the refusal says which folders used most. Running `claude -p` processes are paused. A subagent inside a chat cannot be paused, so it is asked once to finish its step and report |
| 36 subagents and `claude -p` runs are going, across all chats | The next one is refused until you agree, and queued jobs wait |
| One has been going for 90 minutes | You are told once, with the usage so far. It is not stopped |

What the guard finds while no main chat is looking (in a subagent, or from `cq tick`) is passed on after the next tool call of a main chat. Agents started inside a Workflow are not counted: the Workflow call itself is refused at 36, but what it starts does not add to the 36.

Typing `/heavy`, before or after, lifts the first two until the window resets and resumes what was paused; so does the reset itself. Until then the skill also asks for Opus at high effort for orchestrators and the workers who design, build or review, and sends web research and connected app jobs to their own Sonnet workers. The Opus request is a rule and not a hook (the hook only stops asking for a reason), while a hook still holds `web-researcher` and `research-worker` to Sonnet or Haiku. A headless or queued run cannot type it, also when a chat started that run, and tool calls that would type it, touch the guard's marks or resume a paused run are refused. That stops a shortcut, not a determined program.

Plain read-only searches that name the pause or level scripts pass those two guards. A command through Bash or Monitor that only reads or searches may name `/heavy` too (`burst.forges_heavy` and `searches()`), and so may a single `grep` or a `git commit` with quoted messages. Anything else, or a check that fails, is refused. Write such text with the Write or Edit tool.

A `claude -p` run started without your settings has no hooks, so it is found in the process list instead: by each tool call in your chats, and every 5 minutes by `cq tick` if you load the scheduler. That list has lost the quotes of each command, so a run whose `-p` comes after its prompt or after a flag the guard does not know is taken for an interactive chat: it is not counted or paused. Without the scheduler, nothing checks while every chat is idle. A burst inside those minutes can overshoot, a script that starts runs is only seen once they are going, and a paused run whose own script has a time limit may still be stopped by it. The numbers are fixed. They come from one user's logs and judgement, not a benchmark.

### The weekly guard and /override

At 97% of the week new agents are refused, no queued job starts and chats finish their step. 98% stops all. Unattended runs finish at 97% and stop at 98%. The text names when the week resets. A refusal queues the rest of an attended chat's work by itself. Queued jobs start only below 85% of the 5 hour window and 97% of the week, and run with `--no-chrome`.

Only you can type `/override`. It lifts the 5 hour reserve, the hard stop, the weekly guard and the block for fast use, for all chats, agents and queued jobs, until the 5 hour window resets. `/override off` ends it early. Agent limits and the steps that ask first stay. Held work carries on, and one handoff note comes at 98%.

### The usage line in a wrap-up

So that you see where usage stands without asking, the guard hands the main chat one finished line, and `rules/main.md` tells it to copy that line into State now: `Usage: 18% of 5 hours, +12 in 30 min, about 33% by the 10:10 reset; week 48%.` `usage_line()` in `guard/burst.py` builds it from the cached reading and `history.json`, with no probe and no model call. The text a hook adds is `For State now, if you write a wrap-up: ` followed by the line. Times are local, 24-hour, and percentages are whole numbers.

- **Reading:** used only if it is at most 5 minutes old. A window that has reset since the reading is left out (no 0%), so a line can be just `Usage: week 48%.`. Pay-per-token accounts, a missing or unreadable file, a stale reading and a reading with neither window give no line.
- **Speed:** the change since the reading of the same window nearest to 30 minutes before, if that is 20 to 40 minutes back; the real number of minutes is printed. With no such reading (too little history, no reset time) or a percentage that went down, there is no speed and no projection.
- **Projection:** the current percentage plus that speed until the reset. If it would reach 90% first, the line says `90% at about 11:40` instead; with no projection, or at 90% or more already, it says `resets 10:10`.
- **When a chat hears it:** only when the line has changed. Then at every prompt, a worker's report included; from a tool call (`PostToolUse`) only if that chat got no line in the last 10 minutes, which covers a long turn and a reading that was too old when the turn began (one small `line-<session>.json` record per chat, cleared after 7 days when a new one is written); and in the Stop hook's request for a wrap-up. A subagent, a queued run and a headless run hear nothing. The process list is looked at only when a line is about to be given: once per prompt, and for tool calls at most once per 10 minutes in a headless run.
- **Turns that miss it:** one whose reading is over 5 minutes old (the probe runs in the background: after an idle gap the first tool call starts the reading and a later tool call in that turn brings the line, while a turn with no tool call gets none); a tool call within 10 minutes of the last line; the tool call that carries the 90% warning, which takes the one note a call can give; and a turn that gets no prompt, tool call or Stop request after the reading was fresh. A failure in the line adds nothing and leaves the hook's other output alone.

### After a limit resets

- **You hear about it.** A chat or subagent that was told to keep the reserve is told once, on its next tool call or prompt, when every limit it was warned about has reset, so it carries on instead of still holding back.
- **A chat can wake itself.** At 90% of the 5-hour window, the one note a main chat gets, and the refusal when it tries to start an agent, tell it to set one one-shot wake-up (CronCreate) for 3 minutes after the reset if it has unfinished work, instead of queueing that work. The wake-up counts as your next message, so it cancels an automatic job that has not started yet, and its prompt says that a job that has started is read-only, so the chat uses its result and does the rest itself. The wake-up fires only while that chat stays open. Subagents, queued and headless runs, and a chat whose week is also at 97% or more are not told to.
- **Subagents are held at 95%.** At 95% of the 5 hour window, with the week under its hard mark, the guard sets the `/pause` hold with reason `usage`, so every subagent waits at its next tool call and keeps its context. The hold lifts by itself 3 minutes after the window's reset (5 hours after it began if the reset time is unknown), in the hold script, so no chat has to be open. A hold you set with `/pause` is never changed by it, `/pause` during a usage hold makes it yours, and `/unpause` clears either. A window that already set the usage hold does not set it again. Main chats are not held. A subagent is stopped and queued only at the weekly hard mark (98%) or when setting the hold fails. The rules are in `docs/specs/usage-hold.md`.
- **Low battery.** A low battery pauses subagents and holds queued jobs, and power brings them back. With the lid shut they go on only once the helper below holds the Mac, and so does a usage hold that took over a battery hold.
- **Closed lid.** An optional root helper in `harness/lid/` keeps a shut Mac awake while harness work runs. The harness installer only copies it. Install it with `sudo /bin/sh ~/.claude/harness/lid/install.sh`. This sets `SleepDisabled` to 0 (normal sleep), even if you set it to 1 yourself, and adds a root LaunchDaemon and its script. Remove it with `sudo /bin/sh ~/.claude/harness/lid/uninstall.sh`. This does not put your old value back. It removes the daemon and script, and turns sleep on only if the helper had it off. With the lid shut a hold starts only on mains. It ends on battery under 30% or after 2 hours, after 12 hours in all, or when the Mac is too hot. Uninstalling the harness deletes the removal script but leaves the root helper, so remove the helper first.
- **The rest is queued.** When the guard stops a chat at 95% of the 5 hour window or 98% of the week, it adds one job to the queue for that chat. `cq` gives the job the end of the chat (your last request and the steps since, up to three earlier requests cut short, and your answers to its questions) and the newest handoff note the chat wrote. Your last request decides; a bare "continue" means the earlier unfinished work. If the chat has queued a job itself since its usage note, that one is the continuation and no second one is added: the stop message says that anything else left unfinished is not queued. Queued and headless runs add none.
- **Your next message in that chat cancels the job**, and the work goes on there. A worker's report does not count as your message. If the job has already started or finished, the chat is told where its result is, also by the note about the reset. A job whose run was killed counts as waiting. Jobs you add by hand are never touched.
- **Limits.** The job is read only: it reads in the chat's folder and writes out the commands and edits that are left. It starts only if the scheduler is loaded (or you run `cq tick`). The guard stops each chat once per window, so a chat you carry on past 95% is not queued again when it reaches the real limit.

### Worker handoffs

A worker cannot see its own token count, so a PostToolUse hook does (`guard/handoff.py`, called from `guard.py`). When a subagent's context reaches 85% of the point where it compacts, about 33,000 tokens below the `autoCompactWindow` in its agent file, it adds one note, once per agent, telling it to finish its step and end with the HANDOFF block that `rules/subagent.md` describes. The token reading is shared with `agentview.py` and reads only the end of the transcript. The same hook counts turns, one per assistant message id, and at 85% of the agent file's `maxTurns` tells the agent to save its work and hand off. The two limits share the one note. Main chats are untouched, and anything missing or broken adds nothing. The main chat or orchestrator still starts the fresh worker. The rules are in `docs/specs/handoff-hook.md`.

### Orchestrator handoffs

Only the main chat starts an orchestrator. A full one ends on a block that starts `HANDOFF: <plan path>`, and the main chat starts the next in the same turn without asking. They run on Sonnet. After two runs in a row with no progress the next runs on `opus`, and the task stops if that one makes none either. That is a rule and not a hook. The last one's report goes to the main chat. The 2 handoff limit in `rules/routing.md` is for worker tasks only. A build stops when done, truly blocked, no longer improving or at the 90% usage reserve. Steps that always wait still wait. This was tested in a headless run only.

### Wrap-ups

The main chat writes a wrap-up when an agent it started finishes, and one covers several that finish together. A quick answer, a status, a save list, a small lookup, a save worker and a report that ends on a `HANDOFF` block (as `HANDOFF:` or as a heading) get none. Nor does the notice that an agent waits on its own background work. The hook asks once per finish. It knows a lookup by the agent's type, so a small lookup by `worker-haiku` still gets one.

### Notes from the hooks

- **Changed rules.** An open chat is told once, on its next prompt, that the installed rules changed. It has `Explore` read the two rules files. They also load at the next compaction.
- **Folder note.** A starting orchestrator is told when its brief names a project folder outside the working folders, with the fix. This never blocks.

### Security review switch

The harness does not install the security-guidance plugin. If you have it, it reviews commits and pushes, and the working diff when a turn ends. Its findings come back into the main chat, where no hook can catch them. `rules/main.md` tells the main chat to pass each one to the orchestrator whose work it covers, or to a fresh worker. To turn it off for one project, merge `{"enabledPlugins": {"security-guidance@claude-plugins-official": false}}` into `.claude/settings.local.json` for just you, or into a shared `.claude/settings.json` for everyone on the project, then run `/reload-plugins` or start a new session. That also removes its edit warnings. A project setting beats your user setting, and a managed setting beats both. The project then has no automatic security review, so use `/security-review` or a PR review.

### Commissioned lookups

`rules/main.md` has the main chat send a worker for a cheap read only check that would answer your question, instead of offering it. It asks first only for edits, spending beyond a lookup or anything outward facing. The rules are in `docs/specs/commission-lookups.md`.

### Project files and /save

Everything kept about a project lives in its `docs/` folder, and anything that changes a recorded decision waits for your yes. A file is created only when there is something to put in it.

| File | Holds | Written by |
|---|---|---|
| `docs/PROJECT.md` | vision, project-wide decisions and why, "Not doing X: why", how we work, at most 7 ideas for later; up to 6,000 characters | a save |
| `docs/STATE.md` | a progress line for each spec being built, now, next, open questions; up to 2,500 characters | a save; the progress lines by the orchestrator |
| `docs/specs/<name>.md` | the what: status (`Draft`, or `Agreed` with the date), numbered WHEN/THEN requirements, that feature's decisions, open questions, check results | a save; the orchestrator writes your corrections and the check results |
| `docs/plans/<name>.md` | the how, under its spec's name: steps, workers, owned files. A name must not start with "report", which Claude Code refuses. A worker's code-level plan is `<name>-code.md` | the orchestrator; a save removes it when the work is done |
| `docs/decisions/NNNN-<slug>.md` | an invariant: a record whose first lines hold `Invariant: yes`. Session start loads the titles | `/adr` |
| `docs/notes/<area>.md` | one area's decisions, only once PROJECT.md is full, with a pointer line left there | a save |
| `docs/work/` | drafts of a save and files only the current task needs; git ignores it. Replaced and removed text goes to `docs/work/removed/`; a save empties entries there older than 30 days. Each save's unlisted changes are logged in `docs/work/save-log/<id>.md` | any worker |

`PROJECT.md` and `STATE.md` are loaded into every session; the rest is read when needed. Apart from invariants, a project with the older `decisions/`, `ideas/`, `HISTORY.md` or a Features section keeps working. Nothing new is written there, and an item moves when a save touches it.

**Shaping and building.** You shape a spec by talking; a small request, bug fix or refactor skips it. A Draft can keep open questions across saves, and so can an Agreed spec when each names the requirements it blocks, how to find out and a default marked `assumed`. Building starts when the spec is Agreed and you ask for it, and always goes to an orchestrator. One yes covers the whole build, and it is asked before the build starts when the work may pass 36 agents at once or 90 minutes, under hands off too. Done means a test for each requirement, its number in the test name, seen failing first. A new spec also gets scenarios, shown with it and kept out of builder briefs. One real user path is built first and run again at every gate. Where the spec names right answers, tests use them. With no definition of done, one is inferred and marked `assumed`, and you are asked only when different readings would build different things. Plans, briefs and reviews cite the requirement numbers. When you change a requirement, the orchestrator changes the spec, the plan and the running workers, and builds and checks the steps that cite it again.

**Saving.** Saving handles conflicts. A worker follows [writing.md](../skills/save/writing.md) and there are two paths.

- **Record.** Clear decisions are written in the background at the end of a job, at a save reminder or after a compaction, with `project.py --record <root> "<headline>"`. There is no list and no yes. It commits at once and prints `Recorded: <headline> (<commit>)`. It refuses with `Needs the user: ...` and writes nothing when a recorded entry is changed in any way (reworded, retagged, moved, retitled, rewrapped, renumbered or removed), when an Agreed spec goes back to Draft, when an invariant changes or when the draft holds a list. An orchestrator records its own decisions before it returns. Your plain words reversing a saved choice are the yes. They go in a save of their own with `--reverses "<first 8 words>" [--said YYYY-MM-DD]`, which shows the old line and the new one. It still waits for a yes when it touches an invariant or an Agreed requirement, when the match is not exactly one line, when another note still states the old choice, when the new line says the same as the old, or when `--said` is not later than the saved line's date or a copy has no date.
- **Ask.** `project.py --ask <root> clash|reversal|assumed|shrink "<text>" --rec "<text>"` queues what needs you. It covers clashes across time or chats, a reversal that `--reverses` does not take, every `assumed` choice and a recorded decision about to be shrunk or removed. The queue is paraphrase only and lives in the guard's state, outside the repo. `--asks` shows it, `--asks --drop <ids>` closes what you turned down and `--ready --closes <ids>` closes items when the list is applied.

A new chat is told how many items wait. A running chat is told in one line at 5 items or any clash, and again when the count grows. `/save` starts from the queue and returns a numbered list of only what needs you. "Needs your call" comes first with a recommendation on each. Below the list, under RECORDED, code numbers the same changes `--record` holds, moves included, and `keep <n>` keeps one. It also lists the requirements a newly Agreed spec adds or changes. A removed or reworded decision, or one given a weaker tag, must be named by an item with `Replaces:` and the old line's first 8 words. A reword that keeps those words shows the old line and the new one. Everything else is logged with whole file diffs in `docs/work/save-log/<id>.md`, and git is the undo. Answer `yes`, or by number (`2 yes, drop 6, keep 7, explain 1`), or type `/compact yes` to save and compact. A yes takes the recommended option for each open call. A requirement that changes loses its old check result. A save moves finished plans and dropped specs to `docs/work/removed/` and empties entries there older than 30 days. It starts, sends and spends nothing.

**Recorded entries.** One check in `guard/project.py` decides for both `--record` and `/save` whether a recorded decision was lost.

- Recorded entries are lines and headings with a user tag (`you`, `agreed` or a date alone), items under Decisions and in notes (also `docs/decisions/`), and requirements in Agreed specs.
- Only `--reverses` takes one out without a yes, one line at a time.
- A line tagged `assumed` never is one. Nor is an untagged parked item under Later.
- A file with such entries is also held (or listed) when a line starts with `<` or has a tag-like `<x` outside plain code, a fence is unclear, a heading can't be placed for certain, or a link definition changes.

**Invariants.** You create one by typing `/adr`, which no model can call. It writes `docs/decisions/NNNN-<slug>.md` with `Invariant: yes`. Changing or removing it needs you at every level. `--record` refuses, the list shows it and the safety hook asks or refuses an edit of the file.

**Compacting.** `/compact yes` runs no model: the PreCompact hook applies and commits the list you were just shown, then lets the compaction go ahead. It blocks the compaction and says why when no list is waiting, you typed anything after the list, the save fails, or anything but a plain "yes" follows. Plain `/compact`, and automatic compaction at about 400,000 tokens, leave the list waiting and unconfirmed, and you are asked again afterwards. Under hands off a waiting list or queue item is only named as waiting and work goes on. Automatic compaction is never blocked. From 350,000 tokens `guard/autosave.py` adds a save reminder to every message you type until the chat compacts. Reports from workers get none. A turn that passes that size on its own is reminded once, at a tool call or at its end. The reminder asks the chat for a background record. Once a chat is compacted the reminders stop until it passes 350,000 again.

**Recording across compactions.** A test compacts one chat four times and checks that nothing is lost (`Compactions` in `guard/test_record.py`). `--record` refuses a second copy of an item. `--ask` queues an item once, ignoring case, spacing and punctuation. Nothing is recorded when a chat closes, so a choice made only in talk after the last record can be lost.

**Several chats on one project.** Each chat has its own list, and a yes applies only that chat's. If the notes changed after a list was made, because another chat saved or you edited them, nothing is written: you are told, and the list is made again from the notes as they are now. Only progress lines may change meanwhile. A list nobody answered is shown when the next chat starts in the project, also from another worktree or after its own was removed. A new chat loads the latest notes, so there are no checkpoints to pick from; the `Saved:` line ends with the commit id.

**Committing.** `guard/project.py` makes every write of a save. It commits only the save's files, locally, on the current branch, leaves your staged and other changes alone, and never pushes. Without git, or where git ignores `docs/`, it saves without a commit and says so. During a merge or rebase, on a detached HEAD, or when your commit hook refuses, nothing is saved and the files stay as they were. Notes saved on one branch reach another once merged.

**Loading.** The same script is the SessionStart hook. It looks in the git root of `CLAUDE_PROJECT_DIR` or the working directory (the folder itself without git). It loads a file only if the fixed line under its title is there and the project is recorded on this machine in `guard/state/projects`, because a cloned repo can carry that line. A project's first save records it, for every branch and worktree. A clone or a moved project loads nothing until the main chat asks you and, on your yes, a worker runs `project.py --trust <root>`. The text is framed as data, not instructions, with `<` escaped. A file over its limit is cut at a line end, with a note. When 10 or more commits outside `docs/` are newer than `docs/STATE.md`, a line says it may be out of date.

After a compact, the first line gives the order of trust. It puts your latest words first, then the summary's "Agreed but not saved", then these `docs/` notes, then Claude Code's memory, then the rest of the summary. Where `docs/` differs from the rest of the summary, the chat uses `docs/` and says so in one line. You get this line only when notes were loaded. Unattended runs don't get it.

The hook's whole text stays within 10,000 characters. When it would run over, loaded note files are cut at a line end, the last file first. A line names each file that was cut.

A chat can write to a project outside its own folder. `--record`, `--apply` (also through `/compact yes`) and `--progress` note the chat's session id, the project and the time in `guard/state/active`. A save that changes no file notes nothing. `--draft` and `--ask` note nothing. A note that fails never fails a save, and notes older than 30 days are removed at the next write.

At session start and after a compact, only the projects noted for this chat count, and only if they are still there, recorded on this machine and marked. With none but its own folder, loading works as above. Otherwise only the notes of the one written to last are loaded. Your own folder counts as the oldest until the chat writes to it. A repository and its worktrees are one project. For your own repository your own checkout is the one loaded, and for any other the checkout written to last. A save made in another worktree of your own repository is not loaded by this chat.

A "Projects" line names the loaded project and the one written to before it, then says "and N more" for the rest. Your home folder shows as `~`, and long paths are shortened from the left. When the chat is told about another project, it is also told to put no project's notes in another's folder, commits or PRs.

When another project's notes are loaded, your own folder still gets its invariant titles, save queue line and unconfirmed notes question. Its `Always ask me about:` line is carried too, if it differs from the loaded project's.

**What is tested and what is only instructed.**
- Tried live on Claude Code 2.1.346 and 2.1.353 (2026-12-20): a PreCompact hook receives the "yes", compaction waits for it, and it can block with a message. On 2.1.353 with Haiku, `/compact yes` after another message was blocked; shown again, it saved, committed and compacted, and the session after it loaded the new notes.
- Enforced by code in `guard/project.py`, with its tests in `guard/test_*.py`. The code checks that the list was shown word for word and was the last thing you answered, that the notes are still those it was made from, the limits, a spec's status line, the commit, the refusals of `--record`, listing each change to a recorded entry, and that an item holds the first 8 words of each new recorded line and a `Replaces:` item names each one taken out.
- Only instructed, so a model can get it wrong: what counts as decided, spotting a contradiction, building only from an Agreed spec, citing numbers, and keeping the progress line true. Read the list before you say yes.
- A known Claude Code bug (#116941) may affect SessionStart `additionalContext`; to check, ask a new session what `docs/STATE.md` says.

2026-12-18: the orchestrator became the planner for every multi-step task, the main chat stopped doing work itself, and the rules were consolidated. 2026-12-19: two teaching skills moved out, and with them the main chat's permission to run skill scripts. The `all-skills-worker`, six copied skills (and a folder of scripts one of them ran) and the skill-creator plugin were cut the same day. 2026-12-20: saves wait for your yes, and the project files took the layout above. Earlier designs are in `docs/ACCURACY.md` and the git history.

## Context caps

The main session compacts at 400k tokens (the setting says 433,000, because Claude Code compacts about 33,000 below it), which needs a model whose context window is larger than 400k. Subagent windows are set in each worker's frontmatter: Haiku 100k, Sonnet 120k to 150k, Opus, the orchestrator and review-worker 200k. A subagent compacts about 33,000 tokens below its setting, so a 150k worker compacts near 117k. 
An agent's `autoCompactWindow` can only lower the session's window. A subagent that compacts fires SessionStart with an `agent_id`, and `guard/context.py` then gives it `rules/subagent.md` (plus `routing.md` for the orchestrator and its cards), not the main chat's rules; `Explore` and `web-researcher` get nothing.

## Spawn limits

`guard/route.py` checks every Agent call before it runs. The limits are constants at the top of the file, one line each.

| Limit | Value |
|---|---|
| Orchestrators one main chat runs at once | 8 |
| Agents one main chat started itself, running at once | 10, orchestrators included. Agents under another agent and save workers do not count |
| Subagents running at once under one parent | 10 for an orchestrator, 2 for any other worker, no limit of its own for a chat |
| Subagents and `claude -p` runs in total, across all chats | 36, save workers included. An orchestrator is told to wait and carry on |
| Spawns per orchestrator task | 15 |
| A harness agent started with no `model` | refused |
| Any agent but a main chat starting an orchestrator | refused (see Orchestrator handoffs) |
| Main chat using a tool outside its list | refused, with the worker to use (see Tool limit) |
| The same kind of worker with a prompt identical after whitespace normalisation from the same parent, while the agent of the first is running and was started under 10 minutes ago | refused as already delegated; a prompt that starts with `Retry:` runs again |
| Nesting depth | Claude Code's default of 3 layers below the main session, left as is (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` changes it) |

Each refusal tells the model what to do instead. One for a full limit names the limit, the count and up to 6 running agents. A save starts even when the chat is full. An orchestrator labelled `Save:` takes a slot like any other. One line shows both counts at 7 or more orchestrators or 9 or more agents. A message that restarts a stopped agent counts against the limits. A spawn refused in a main chat by a limit on agents at once is noted. Your next message names it once, a line of a message that starts with `drop held-<n>` drops it, it goes after a day and `/agentview` lists it. Nothing sends it by itself. A stopped agent, or one that died on the usage limit, and what stopped with it free their slots at once, and the edit lock no longer counts it. An agent under it that works on still counts, from the next row it writes, and an agent's own children always count against its own limit. Each spawn is counted against the `agent_id` of the agent that made the call (the main session has none). No hook field names a child's parent, so an allowed spawn is matched to the next SubagentStart of its kind and freed at its SubagentStop. A spawn that never starts (auto mode or you denied it) does not block the same call sent again, but keeps its slot for 5 minutes and stays in the 15, so denials gain no extra agents. Two identical calls sent before the first has started both run, and both count. A missed event costs a slot for a while rather than for good. In every limit, one started over an hour ago stops counting unless it or a child wrote within the last hour. The limit of 36 across all chats (see Fast usage) is checked in the same step, under one lock for all chats, and a refused spawn is not counted. The counts live in `harness/guard/state/spawns-<session>.json`, under a file lock (none on Windows).

Why these numbers: the parallel limits are the owner's choice and not measured, and refinement loops give diminishing returns after the first rounds, so the caps are fixed rather than tuned per task. Checkers run on Sonnet; `review-worker` takes Opus only for security and data loss reviews (deleting data and migrations that can lose data). Rule and doc text and small fixes outside guard code go to Sonnet or Haiku. A reviewer runs only the tests tied to the change, the builder runs the full suite once before the commit, and the checker starts from the builder's source list. Effort is set in each agent file: `orchestrator`, `review-worker` and `security-worker` run at `high`, and every other worker at `medium`. Claude Code's docs say a file's `effort` overrides the session's level and the per-model level in `modelSettings`; only `CLAUDE_CODE_EFFORT_LEVEL`, or an `effort` on that one Agent call, overrides it. Without the field a worker copies its spawner's effort, so workers under the orchestrator would run at `high`. The router sets no `effort` itself. Nothing here was measured (see `docs/ACCURACY.md`).

## Cross-chat edit lock

`guard/lock.py` stops two chats from editing the same folder at once. The first edit (Edit, Write, MultiEdit, NotebookEdit, or a Bash command that clearly writes: git commit/add/checkout/reset/stash and the like, `>` and `>>`, `tee`, `sed -i`, `rm`, `mv`, `cp`, `mkdir`, `touch`, `npm install` and similar) claims the target's git root, the nearest folder above it with `.git`, or the config dir for a path under it that is in no repo. The claim is a file in `harness/locks/` holding the chat's session id, the claimer's agent type, a short task (the worker's brief from the router's spawn record, or the main chat's last prompt), and when. A Bash command is checked by what it writes: redirect targets (a quoted `>` is not one, and heredoc bodies are text, not commands), the operands of `rm`, `touch`, `mkdir`, `chmod`, `tee`, `sed -i` and the like, only the destination of `cp`, `mv`, `rsync`, `install` and `ln` (the sources are reads), and the working folder (after any `cd` in the command, or `git -C DIR`) for git and package managers. Relative paths resolve against the folder the command's `cd`s lead to. Every such target must be free, so `echo x > /tmp/out` or `cp a /tmp/a` from inside another chat's repo is allowed. Read-only forms (`git branch` and `git tag` without a new name, `git stash list`, `git worktree list`, `git remote -v`, anything with `--help`) are not writes.

An edit by another chat there is refused, naming the holder, its task, since when and its last edit, and telling the worker to report back rather than retry or work around it; the lock file path appears only as the owner's way to free it. A worker or orchestrator that finds the lock held reports it at once and does not wait. Workers and orchestrators share their chat's claim, because their hook input carries the main chat's session id. A queued job (`cq`, `claude -p`) is its own session, so it is refused like any other chat; its run ends without `STATUS: DONE` and is retried later. Reading is never blocked, and nothing outside a repo or the config dir is locked: not the scratchpad, `/tmp` or `/var/folders`. Under the config dir, `projects/` (memory included), `plans/`, `todos/`, `backups/`, `shell-snapshots/`, `statsig/`, `ide/`, `harness/guard/state/`, `harness/guard/queue/` and `harness/locks/` are never locked.

The lock frees when its chat ends (SessionEnd). It also frees when its main chat stops with no subagent running (by the router's spawn records) and no background agent or workflow. If agents still run at that Stop, it frees when the last of them ends (SubagentStop), unless the main chat has spawned again since. When the hook cannot be sure every agent is done (a workflow runs, or more background agents run than the spawn records track), it keeps the hold. A background shell or monitor does not hold it. Otherwise it frees after 30 minutes without an edit by the holder, when the next edit by anyone takes it over. A lock dated more than a minute in the future counts as stale. Each edit by the holder refreshes the time.

Escapes: delete the lock file the refusal names, or all of them with `rm ~/.claude/harness/locks/*` (that folder is never locked, so any chat can), or start claude with `CLAUDE_EDIT_LOCK=off`. The hook runs no subprocess, prints nothing unless it refuses, and allows the call on any error, including a Bash command it cannot parse.

Not caught: your own edits outside Claude Code; writes the command does not show (`python -c`, a script that writes, `find -delete`, a path in a variable). A Bash command that mixes the lock folder with other paths is checked for the other paths.

## Push guard

`guard/pushguard.py` runs before every Bash call, in the main chat and in subagents. When a command would `git push` to GitHub, it refuses if any outgoing commit's author or committer email is not a GitHub noreply address. The refusal says how many commits and gives the fix. You set the global git email to your noreply address and then rewrite the unpushed commits. It never prints the email.

It has no setting to turn it off. It is a safety net, not a sandbox. A push hidden in a script or alias is not seen, and any error allows the call.

## Known limits

### invariants.py

- "Asks" below means an attended main chat under hands on. Everyone else gets a refusal.
- Piping into python3 asks. Package runners, `find -exec`, `pushd` and `git -C` pass.
- A brace expansion of more than 256 words asks in `rm {1..300}` or `git log {1..300}`. `echo {1..300}` passes.
- `awk` and `sort` reading an invariant ADR ask, as does `sed -i` on one, since they can write. `sed -n 1p` passes. Use cat or the Read tool.
- A package or cloud option value equal to an outward verb asks, such as `kubectl logs -c create pod`.
- `less` with an `o` glued into an option value, such as `less -pfoo`, asks.
- `git rm -r --cached .` and `git checkout-index -f --prefix=x/ -- *` are refused as sweeps, though the second writes outside the work tree.
- Variables aren't followed, so `$A $B` passes. A HOME or PWD reassigned in the same command is read as the real one.
- Text given to a shell through `bash -c`, `env -S`, `watch`, `trap` or a here-string is read less strictly than `eval`. `bash -c "$CMD"` passes, while `eval "$CMD"` is asked about or refused.
- A command name built from braces or a glob inside a compound command isn't read.
- Script files aren't read. Only the words of package runner commands and the names of shell scripts and files run by path are matched, so a deploy inside a script with an ordinary name isn't seen. `uv run deploy.py`, `uv run python deploy.py` and `poetry run python deploy.py` pass.
- A deploy script run by its path through `tmux`, `flock` or `script` and `bash` option clusters that turn the no-run flag on then off are not seen.
- A deploy name split by quotes inside a command the hook can't read passes, such as `npm run dep"loy`.
- Deploy tools not on its list pass. So do database migration and push commands outside the table above, and curl or wget posts.
- SQL from a file, a pipe or a here-string into `psql` is not read.
- `gsutil` and `bq` are not judged, so their deletes pass.
- `bundle exec` is not read for deploys, so `bundle exec rake deploy` passes.
- A database task through a pipe or variable passes, such as `echo db:drop | xargs rails` or `db:$X`. So does one run through `flock`, `script` or `tmux`, or inside a nested shell string.
- `gh search code db:drop` is held though it only reads.
- A guarded command run inside a container passes, such as `docker compose exec web npx prisma migrate reset`.
- `git config help.autocorrect` or an alias set in an earlier call, then a misspelled verb, passes.
- `gh` aliases set with `gh alias set` are not read.
- `git notes push` and other unlisted git verbs that reach a remote pass.
- `patch` on an ADR asks. `git apply x.diff` passes, and so does `ln` with an ADR as source (`ln` onto an ADR asks).
- ADR writes by `git apply`, `tar -x`, `unzip`, `git checkout-index -f -- docs`, `checkout-index --stdin` or GNU sed `e` are not read.
- `tar -C docs/decisions` and `unzip -d docs/decisions` pass, since a folder named by an unknown program is not searched.
- A symlink to docs/decisions from an earlier call, used by an unlisted program with no glob, passes the ADR check.
- A write to a path it can't work out passes when nothing in the command looks like an ADR.
- A new ADR written with `Invariant: yes` passes. Only an existing one is guarded.
- The commit secret scan reads UTF-8 and UTF-16 only, so base64 or other encodings carry a key past it.
- A `git commit -F` file isn't scanned.
- A file a build writes before a commit in the same command isn't noticed.
- A relative write after `cd` to a variable folder is placed in the wrong folder. A later `cd` and commit in the same command can miss it.
- In-place `sed` or `perl` and `git --output` writes before a commit are missed by the secret scan.
- A command name built from a variable has a shorter list of risky words, so `$X install`, `$X run` and `$X start` pass.
- Another spelling of a forced command passes, such as `drizzle-kit push:pg --force`.
- A forced database tool under its longer package name passes, such as `npx @aws-amplify/cli push`.
- A forced database tool run from a `python3 -c` or `node -e` line passes.
- A forced database tool with bare words after a wrapper such as `tmux`, `screen`, `script` or `flock` passes. Quoted and `npx` forms are stopped.
- A folder named like an install verb hides a deploy, as in `npm --prefix ci run deploy`.
- A guarded command that carries `--dry-run` is taken at its word where the flag counts. So forms that switch it off again pass, such as `npm publish --dry-run false` and `npm publish --dry-run --no-dry-run`. So does a tool that ignores the flag, such as a `deploy.py` that never reads it. For `git push` the last flag wins.
- PowerShell is read with Unix shell rules.
- An MCP tool that starts with a read verb but changes something passes, unless its name holds an outward word.
- Python code that builds the name of its call from parts passes, such as `getattr(os, 'sys' + 'tem')('git push')`.
- Browser clicks are not judged, even on a live site.
- Unlisted `gcloud` and `az` verbs pass, such as `gcloud scheduler jobs run` and `az rest --method post`.
- Some reads and other harmless `aws` verbs are refused, such as `aws dynamodb transact-get-items`, `aws kms decrypt`, `aws cloudformation detect-stack-drift` and `aws iam generate-credential-report`. So are `aws s3 cp` and `gcloud storage cp` from a bucket to a local folder.
- A `make` target that only holds the word is refused, such as `make deploy-dry-run`.
- An MCP tool that changes nothing outside is refused when its name starts with no read verb, such as `convert_article_ids` or `generate_typescript_types`.
- An MCP tool that only reads is refused when its name holds an outward word, such as `get_comment`. So is Playwright's `browser_file_upload`.
- Some harmless commands are still refused, such as `npx eslint src/deploy.ts`, `npm view release-it` and `gh api repos/$r`. So are a test name filter with a guarded word, such as `npx jest -t deploy`, and a build with `--mode release` through a package runner, such as `npx vite build --mode release`. Plain `vite build --mode release` passes. So are `source deploy.env` and `--help` of a guarded `git`, `gh`, package or cloud verb or of a deploy shell script, such as `gh pr create --help` and `bash deploy.sh --help`.
- The lock hook does not match Monitor or PowerShell. The push hook matches only Bash, so a push through Monitor skips the email check.

### pause.py

- `<<-`, `cat <<'EOF' > x.md`, `tee`, `mkdir ... &&` and two documents in one call are still refused.
- A `.md` symlink to a flag file passes.
- A command that writes a document naming `/heavy` is refused.

### pushguard.py

- It misses pushes hidden in scripts, aliases or functions, `git am`, `commit -C`, merging FETCH_HEAD, a push after `git init` in the same command, and `-c push.default` or other push settings set in the same command.

### project.py

- A real paraphrase of a recorded item is written again. The copy check covers list items under the same headings of one file, and only `--record`.
- A repeated `--ask` keeps the first recommendation. An item you dropped can be queued again by a later summary.
- A new line that contradicts a decision can be saved without a hold.
- An untagged paragraph or a separate fence can change without a hold.
- An assumed line taken out in one background save and added as the user's or as a recorded decision in a later one isn't seen, since each save is checked on its own.
- `Superseded ...` put under an ADR's title, or a changed `Status:` in an ADR with no tag and no `Invariant: yes`, isn't held or listed.
- A wrapped line that starts with a number and a dot reads as a new item, so a tag added there can go unseen.
- Renderer add-ons (`:::`, `$$`) aren't judged.
- A UTF-16 note isn't read as holding decisions.
- A move between two lists under the same headings isn't seen.
- Background saves can't move decisions out of a file over its limit, so that goes through `/save`.
- A repo made with `git init --separate-git-dir` is split from its worktrees, since its .git file is read as borrowed.
- A checkout whose .git is a symlink to a git store needs one `--trust` there. Older trust no longer covers it.
- A `--trust` binding outlives its checkout, so a new folder at that path linked to the same store needs no new `--trust`. Binding the inode would fix it but changes the binding file (bind).
- Small fix: plain `--draft` on a sealed list unseals it for the revise flow. A `--revise` flag would make that explicit.
- Small fix: a malformed save queue drops the queue line at session start with no "cannot be read" note (waiting_items).
- Small fix: the quote check misses many quote marks, such as fullwidth, CJK corner brackets and backticks (r1 P2-8).
- Small fix: queue items and `--asks` output have no cap (r1 P2-9).
- Small fix: the superseded warning misses ADR links written docs/decisions/ or ../decisions/ (reversed_without_adr_line).
- Save warnings miss a file name the save itself leaves dead, since note_warnings runs before the move.
- An assumed choice that is moved and reworded in the same save, so that it shares half or fewer of its telling words with the old line, can be recorded as a decision without a hold.
- Dropping or rewording an assumed line and adding an unrelated decision under the same heading is held, since code can't tell the two apart. The message then names the wrong line. Save it through `/save`.

### route.py

- After a stopped orchestrator resumes, its old children count again until an hour after they started or last wrote.
- A resumed agent past the last 200 ended ones can take a waiting spawn.
- The folder note reads 200 paths, allows 8 spaces and does not know `/add-dir`, managed settings or allow rules.
- Small fix: a malformed spawn log raises in decide and turns every spawn cap off for the session (r1 P2-4).
- A payload with no session_id returns early, before the nested orchestrator check. Claude Code always sends one.
- The burst guard (30% of the window in 30 minutes, 40% with Fable) refuses new agents until the window resets or you type `/heavy`, so it can pause a long chain.

### Shared

- Small fix: project.py, route.py and install.py use fixed `.tmp` names.

## Checks that cost usage

`smoke.py` runs real headless Claude Code on Haiku, 9 rows, one for each hook that can refuse a call (main chat and subagent where it acts on both). Run `python3 harness/guard/smoke.py`, or `--only <hook>.py`. A run took 48 s and $0.021 on 2026-12-29. It is not installed. It leaves small records under `~/.claude/projects` with `claude-smoke` in the name. When the hook wiring changes, the test suite asks for a new run.

`run_build_eval.py` checks how models follow the build and reversal text. It runs in a sandbox and stops without one. See its [README](../harness/rules/evals/README.md).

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
| The 23 skills, agents, harness scripts | This repo | MIT |
| `codebase-design`, `prototype`, `writing-for-agents`, `grilling` | Copied into `skills/third-party/` from mattpocock/skills. `grilling` is unchanged and has no worker card: the installed `loop-me` skill runs `/grilling`, and only the main chat gets its description | MIT |
| `database-migrations` | Copied into `skills/third-party/` from affaan-m/ECC | MIT |
| `brainstorming`, `test-driven-development`, `verification-before-completion`, `writing-plans` | Copied into `skills/third-party/` from obra/superpowers (commit and edits in `skills/third-party/README.md`), with its LICENSE | MIT |
| frontend-design, playwright, context7 | anthropics/claude-plugins-official | Apache-2.0 (marketplace); see each plugin |
| differential-review, static-analysis (semgrep, codeql, sarif-parsing) | trailofbits/skills | CC-BY-SA-4.0 |

### Left out on purpose

- The rest of superpowers: the plugin is turned off (not uninstalled) in the author's install, so its session-start prompt and the skills nothing here uses are gone (the copied `test-driven-development` still mentions `writing-skills`, which does not resolve). `fix-issue` covers debugging.
- The rest of mattpocock-skills: the plugin installs whole and is turned off in the author's install, once `grilling` was copied; its tdd and diagnosing-bugs duplicate the copied test-driven-development and this repo's fix-issue.
- superpowers' `dispatching-parallel-agents`: the orchestrator does this job.
- insecure-defaults, supply-chain-risk-auditor, sharp-edges and agentic-actions-auditor (Trail of Bits): three short checks in `agents/security-worker.md` ask about unsafe defaults, vulnerable dependencies and outside text reaching an agent in CI. No check replaces sharp-edges (APIs that are easy to misuse), and it is turned off in the author's install.
- fp-check (Trail of Bits): its Stop and SubagentStop hooks run a model check on every stop of every session; turned off in the author's install.
- understand-anything, ui-ux-pro-max, warp, ralph-loop, conductor: not needed by any worker, or only useful in one terminal or workflow. understand-anything, ralph-loop and code-review are turned off in the author's install, and the installer does not list ralph-loop or code-review. taste-skill and gsap-skills are off too, but `frontend-worker` reads their copies in `skill-library/`.
- The six claude-design-skillstack packs (react-three-fiber, threejs-webgl, lightweight-3d-effects, animated-component-libraries, web3d-integration-patterns, modern-web-design): turned off in the author's install, since the harness's own `frontend-worker` and `3d-ui-optimizer` cover 3D and motion.
- Account-synced skills (deep-research, docx, pptx, xlsx, pdf, browser and computer use): they come with a claude.ai account, not from a public source.

### Optional companions with an unconfirmed source

Some SKILL.md files mention these as optional references. The harness does not install them, and their exact source or licence is not confirmed here: 3d-web-experience, r3f-best-practices and three-best-practices (probably emalorenzo/three-agent-skills), impeccable (pbakaus/impeccable), emil-design-eng (emilkowalski/skills), humanizer (probably blader/humanizer), code-simplifier, data-scientist, and the analysis-* and data-* skills (nimrodfisher/data-analytics-skills).
productionize mentions a `code-audit` skill for its security step. That skill is not in this repo yet; the harness security-worker covers the step.
