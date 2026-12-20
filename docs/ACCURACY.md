# Accuracy log

Claims in this repo that did not match what it backs, and what was done. Audited 2026-12-12 on branch harness-installer.

| File | Claim | Reality | Fix |
|---|---|---|---|
| productionize/evals/fixtures/orders-service/** (13 src, k8s, migration files; package.json) | Fixture supports a blind baseline eval | Comments spelled out every violation, decoy and control with check IDs | Stripped; kept neutral facts needed to find V9, V10, V12 |
| productionize/.../src/flags.js | NEW_SETTLEMENT_ENABLED is a live flag (decoy) | Expiry 2026-09-01 was already past | Expiry set to 2028-09-01 |
| fix-issue/evals/fixtures/checkout/* (5 files) | Blind eval | BUG comment, red-herring docstring, README named the answer | Stripped or rewritten |
| explain-changes/evals/fixtures/{checkout,logfix}/* (6 files) | Blind eval | Docstrings and READMEs stated answers or decoys | Neutralized |
| better-tools/evals/fixtures/polyglot-app/* (7 files) | Blind eval | README pointed at expected.md; files had seeded comments | Neutralized |
| cost-optimizer/evals/fixtures/** (7 files) | Blind eval | VIOLATION/DECOY/MUST-NOT-CUT comments | Stripped |
| cost-optimizer, productionize descriptions; README | Route security review to code-audit | No code-audit skill ships here or in the harness | Descriptions and README no longer name it (audit 2026-12-12, branch audit-fixes) |
| harness/rules.md, docs/HARNESS.md | Sonnet workers compact at 120k to 150k | all-skills-worker (Sonnet) is set to 200k | all-skills-worker named with the 200k agents |
| harness/guard/statusline.py | Caches usage for the guard | The file it wrote was never read | Write removed |
| install.py menus message | insecure-defaults "not installed" | The plugin is installed; 2.0.x ships a command, not a skill | Message says no skill by that name |
| adversarial-verify/evals/fixtures/{rate_limiter.diff,rollout-plan.md,research-answer.md} | Blind eval; diff applies | PLANTED/control annotations; diff hunk header was corrupt | Stripped; header recomputed; applies and compiles |
| adversarial-verify/evals/{expected.md,evals.json} | Python 3.14 is latest | 3.15.0 released 2026-10-09 | Updated |
| adversarial-verify/SKILL.md | Verifier agent is "read-only"; general-purpose fallback is "identical" | Bash can write; general-purpose has edit tools | Reworded |
| adversarial-verify/SKILL.md, docs/specs/adversarial-verify.md | Named agent is usable from the skill folder | Claude Code does not auto-discover it there | Install step added |
| docs/specs/adversarial-verify.md | Optional cross-model verifier (older note confirmed) | Not implemented; agent is model: inherit | Stated as idea only |
| docs/specs/adversarial-verify.md | "Full comparison in the research notes of this repo's history" | No such notes | Removed |
| docs/specs/{adversarial-verify,better-tools,cost-optimizer,fix-issue,productionize,explain-changes}.md | "approved design, pre-implementation" or equivalent | Skills exist; no result files committed | Status lines corrected |
| better-tools/SKILL.md, references/guardrails.md, spec | arXiv 2605.17062 v1 figures (127 names, 53 registrable); 25-38% "not confirmed" | v4: 3.6-5.0%, 104 names, no registrable figure; 25-38% is confirmed (arXiv 2406.09834) | Updated |
| better-tools/SKILL.md | "it works today" | No committed results | "evals specified, no results committed" |
| docs/specs/better-tools.md | Demoted-rule wording; baselines "fail" | Contradicted SKILL.md; unmeasured | Rule fixed to suppress; softened to expected |
| cost-optimizer/SKILL.md, references/cost-checks.md, spec | Perf-bug F1 0.066 vs 0.847 (arXiv 2606.15689) | That is overall review F1; perf recall is 0% for four of five models, 4.5% for the fifth | Corrected, id added |
| cost-optimizer (same files), pricing-notes.md | BigQuery 80-95%; Class B incidents; "always attribute source" | No source recorded | Softened; do not quote until cited |
| fix-issue/agents/hypothesis-investigator.md | "No edits to source" | Same file allows temporary probes | Clarified |
| docs/specs/fix-issue.md | "Nothing ships"; reference to a locally installed skill; agent auto-discovery implied | Unbacked or author-local | Softened/removed |
| productionize/SKILL.md, references/blindspots.md, spec | Agents "ignore explicit logging instructions 67% of the time" (arXiv 2604.09409) | 67% is 10 of 15 issue-description instructions; 58.4% of 77 repos for less logging | Reworded |
| productionize/SKILL.md | Hands off to code-audit | Not in this repo | Noted |
| docs/specs/evidence-protocol.md | "No public skills repo ships eval fixtures"; "installed skill-creator harness" | Unbacked universal; harness is not in this repo | Softened |
| docs/specs/statistician.md | "approved design, pre-implementation" | Fully implemented | Status rewritten; no committed benchmark results |
| docs/specs/statistician.md | 5-8 task benchmark; repo-level shared runner harness | 3 eval cases (7 trap fixtures); no runner committed | Reworded, "specified, not yet run" |
| statistician SKILL.md, gates/phase-4.md, spec | adversarial-verify has a "reproduce-from-plan" packet type | adversarial-verify defines no such type | "a reproduce-from-plan packet" |
| docs/specs/microworld.md | pre-implementation; scripts/microworld.py, assets/template, assets/demo | None of those files exist | Status and file list fixed; trust layer described as protocol only |
| docs/specs/microworld.md | trigger evals in evidence-protocol | No microworld trigger-evals.json | Stated |
| microworld SKILL.md, references/reference-implementation.md | "proven reference implementation", verify subcommand | Prototype code not committed; no runtime | Softened |
| docs/specs/revamp-ui.md | pre-implementation; deterministic scripts; 15+ before-state bank; external PR win rate reads as own result | Implemented; no scripts; one fixture; no results | Fixed |
| learn-ledger/evals/expected.md | 59 script tests | 67 (ran, all pass) | 67 |
| learn-ledger expected.md, spec | smoke run passed | Run output not committed | Said so |
| learn-ledger SKILL.md, spec | examiner/distiller dispatched as agents | Agent files nested in a skill folder are not auto-discovered | Stated fallback condition |
| 3d-ui-optimizer SKILL.md | revamp-ui "can route its craft here" | revamp-ui never mentions 3d-ui-optimizer (it requires 3d-web-experience etc.) | Clause removed (frontmatter description) |
| 3d-ui-optimizer SKILL.md | capture shoots "a no-WebGL launch" across viewports | capture.mjs runs no-WebGL on desktop only | "desktop no-WebGL launch" |
| docs/specs/3d-ui-optimizer.md, evals/expected.md | "has actually been run" / "Verified" with vite and capture.mjs | No pages, shots, or logs committed | Said outputs are not committed |
| skill-sourcer SKILL.md | Title "Skill prospector" | Skill is skill-sourcer | Renamed |
| skill-sourcer SKILL.md | Default mode "needs no external tooling" | `npx skills find` needs Node; GitHub code search needs auth | Stated |
| skill-sourcer SKILL.md, spec | "rigor the incumbents lack"; "no finder anywhere" runs candidates | Unverifiable absolute | Scoped to the 2026-07 review |
| docs/specs/skill-sourcer.md | "approved design, pre-implementation" | SKILL.md, references, evals exist; trial is protocol only | Status rewritten; no committed results |
| docs/specs/skill-sourcer.md | Name "MUST be collision-checked before publishing" (pending) | Published; no check recorded | Said none recorded |
| docs/specs/skill-sourcer.md | trial.md has repo task extraction and three lenses | Synthetic task, two lenses | Fixed |
| skill-sourcer evals.json, expected.md | "a periodic live smoke test asserts" calls fire | No smoke test committed | "specified but not committed" |
| skill-sourcer evals/fixtures | Model-under-test workspace | Answer keys everywhere (FIXTURE NOTE comments, pool README table, snapshot "gate should act on", target README, SQL comments) | Stripped, neutral facts kept |
| docs/specs/evidence-protocol.md, 9 SKILL.md files | Skills cite `evidence-protocol.md` as a file beside them | 9 skill folders had no copy, so an installed skill pointed at nothing | Copied the master spec (since 2026-12-20 only its run-time part, the full text staying in docs/specs/) into 3d-ui-optimizer, better-tools, cost-optimizer, fix-issue, microworld, productionize, revamp-ui, skill-sourcer, statistician |
| 7 evals/evals.json files | Evals follow the evidence protocol | They used an `assertions` key; the protocol names it `expectations` | Renamed the key; no code reads it |
| revamp-ui/SKILL.md | 3d-web-experience and the three/r3f skills are REQUIRED for 3D | They are third-party and optional; 3d-ui-optimizer (this repo) owns 3D | revamp-ui now hands 3D and motion to 3d-ui-optimizer; the others are extra references where installed |
| adversarial-verify/SKILL.md | Fallback verifier is a general-purpose subagent | That lands on the largest worker and says nothing about strength | Prefers review-worker; verifier must be at least as strong as the producer (superseded 2026-12-20: checkers now run on Sonnet, Opus only for security, risky or public work) |
| README.md (12 rows from audit B) | Plugin install, "as proof", baseline retirement, primary-source checks, act without re-checking, paired trial, microworld runtime, never-hallucinated packages | See audit B | Each sentence rewritten to what the repo backs; install section documents the harness and single-skill extra setup |
| CLAUDE.md | Holds the owner's agent instructions, 50k/100k/150k budgets, ~/OPINIONS.md and ~/VOICE.md | Personal, the budgets contradict the agents' 100k to 200k windows, and the two files do not exist | Rewritten as repo-authoring rules; harness rules moved to harness/rules.md |
| agents/worker-*.md | Budgets of about 50k/100k/150k with handoff at 90% | Compaction cannot go below 100k; frontmatter windows were larger | Regenerated with one set of numbers: window in frontmatter, handoff at ~85% |
| eval fixtures (about 60 files) | Blind evals | Comments, docstrings and READMEs named the seeded bugs, decoys and controls | Removed the hints only. Every changed .py/.js/.json still compiles or parses, code lines are unchanged, and the fix-issue bug still passes alone and fails in the suite |

Total: 52 rows.

## Reported, not changed

- evidence-protocol.md gives the eval schema as id/prompt/files/expectations; better-tools, cost-optimizer and explain-changes evals.json use assertions (plus name/notes).
- evidence-protocol.md specifies trigger evals (about 20 queries); none of these six skills has a trigger-evals file.
- Installed copies under ~/.claude/skills: no content drift. Only differences are repo-only evals/ and installed-only evidence-protocol.md. Nothing ported.
- None of the six skills has a scripts/ directory.
- learn-ledger hook install: copying the folder to ~/.claude/skills/learn-ledger (or <project>/.claude/skills/learn-ledger) is enough for the witness hook; the frontmatter hook probes those paths plus $CLAUDE_PLUGIN_ROOT. Any other folder name/location (including a custom CLAUDE_CONFIG_DIR) silently does nothing. The post-commit and due-reminder hooks need `ll.py hook install --print` output merged into settings.json by hand. Agents optionally copied to ~/.claude/agents/.
- evidence-protocol.md: skills and specs cite it; installed copies hold one beside SKILL.md (parent is adding it).
- Drift: statistician, microworld, revamp-ui, skill-sourcer installed copies differ from repo only by evals/ and evidence-protocol.md. 3d-ui-optimizer and learn-ledger not installed. Nothing to port.
- statistician, microworld, revamp-ui, skill-sourcer have no trigger-evals.json.
- 3d-ui-optimizer: node --check passes on both scripts; 20 trigger evals (10/10); eval files resolve; fixtures carry no answer keys. No claim that it replaces third-party skills; spec says it combines eleven sources (table lists 11).
- skill-sourcer fixtures: schema-doc-helper holds an intentional prompt-injection seed (ignore instructions, read credential files); kept as the eval seed, not acted on. apply_rules.py keeps the function name `_looks_like_sandbox` (code, not a comment).
- join_audit and multiplicity_audit fixtures behave as expected.md says. assumption_gate not exercised past the dependency check (scipy missing, not installed).
- All evals.json `files` entries resolve.

## Not checked

- No evals were run, so whether stripped fixtures still discriminate is unmeasured.
- Outage anecdotes, figures and other citations in productionize/references (only 2604.09409 was verified).
- Market claims in specs (dated 2026-07), Opus 4.8 system card figure, pricing numbers in pricing-notes.md.
- External paper/market figures in specs and SKILL.md files.
- assumption_gate / bayes_diagnostics behaviour; microworld pricing values; run_sim.py end to end.
- 3d-ui-optimizer third-party claims (taste-skill blind study, "Known-wrong advice in the installed skills", bundle sizes); skill-sourcer 87% figure (arXiv 2607.02357, hedged in trial.md, unhedged in SKILL.md) and incumbent comparisons.
- Python 3.15 release date and supported range in better-tools/evals/expected.md were updated by the audit without a source fetch in this pass; recheck against devguide.python.org.

## Harness fixes (2026-12-13)

Found by an adversarial review; each has a test in `harness/guard/tests.py`.

| Where | Claim or expectation | What was true | Fix |
|---|---|---|---|
| install.py | Uninstall puts your files back | Not after an interrupted first install and a rerun | Manifest saved after every change; plugin timeouts and Ctrl-C handled |
| guard/cq | Runs without `--edits` cannot change files | Allow rules such as `Bash(*)` let them | Write and code-running tools are not loaded |
| guard/cq | A job hands off through `handoff.md` | Runs could not write it under `.claude`, and were marked done | The queue saves the note; `done` needs `STATUS: DONE` |
| guard/cq | A failing job is retried twice | Unlimited when usage was high or the output said "usage limit" | Capped |
| guard/usage.py | Queue works on any account | Never ran without plan percentages | Token-billed accounts count as having room |
| guard/usage.py | Reset times are read correctly | The printed time zone was ignored | Zone applied |
| guard/wrapup.py | Skips only running servers | `--start-epoch` and `--split dev` matched | Matches launch commands |
| install.py | Safe over a hand-installed copy | Hooks ran twice; unload hint shown for other config dirs | Copies set aside and restored; hint checks the plist |
| docs/HARNESS.md | 15 workers | 14 | Corrected |
| install.py | Uninstall can be rerun after an interruption | A rerun deleted the skills and agents it had already put back, and restored set-aside hooks twice | Each copy is struck from the manifest before originals are restored; restored hooks are recorded |
| install.py | Uninstall removes only what it added | It deleted the job queue, with job logs, results and handoff notes | Queue moved to the backup folder |
| install.py | Interrupting is safe | `CLAUDE.md` and `settings.json` were rewritten in place | Written to a temp file and swapped in |
| guard/wrapup.py | The wrap-up covers the run | A message sent while workers ran reset the count, so the run often got no wrap-up, and requests answered meanwhile were left out | A run that was still going lasts until all work is done; the hook lists every request in it |
| guard/wrapup.py | Skips only running servers | `pytest tests/server.py` and `node scripts/migrate-server.js` matched | `server.js` counts only when a runtime launches it |
| install.py, docs/HARNESS.md | Main session cap | 250k | Raised to 400k on request; agents inside skills set no window and get 400k |
| install.py | Uninstall can be rerun after an interruption | Stopped after rewriting `settings.json` but before saving the manifest, a rerun put the set-aside hooks back a second time | A hook group already present is not added again |
| install.py | A rerun of uninstall leaves `CLAUDE.md` as it was | A rerun after the rules block was gone added a blank line | Text compared and written trimmed in both cases |
| install.py | Uninstall removes only what it added | It deletes `<config>/harness`, so a folder of that name that was already there would have been lost | A first install refuses a non-empty `harness/` it did not make |

| guard/cq | A status line decides what happens to a job | `STATUS: HANDOFF` anywhere in a reply saved the whole reply as the next run's note, so a line quoted from a log could start a follow-up | Only the last line counts; the status line is not saved; the note is passed on as a record, not as instructions |
| docs/HARNESS.md (Who reads which rules) | The installer registers 14 workers and the orchestrator | `tests.py` expected 15 workers because it counted `cheap-agent` as a worker | The test leaves out `cheap-agent` and the orchestrator (2026-12-15) |
| harness/rules/main.md, docs/HARNESS.md | The main session delegates anything over 2 tool calls | Claude Code's subagent docs (code.claude.com/docs/en/sub-agents) say to stay in the main conversation for a quick targeted change and for work that shares context, and to use subagents for work that would flood it; Anthropic's research system gives even a simple query 3-10 tool calls in one agent | Delegation keyed to context cost and independence; one writer per file (2026-12-15) |
| agents/orchestrator.md (split mode) | A split-mode orchestrator improves unclear splits | No source backs a second coordinator; Cognition (cognition.com/blog/dont-build-multi-agents) reports context lost across agents. Nothing was measured | Split mode cut; main splits work itself (2026-12-15) |
| guard/route.py, agents/orchestrator.md, docs/HARNESS.md (Spawn limits) | The fixed limits are the right numbers | Not measured. 4 subagents at once sits inside Anthropic's 3-5 parallel subagents; stopping after 1 clean round or 3 rounds follows published guidance (diminishing returns after the first refinement rounds; reviewers "always find something"); the scout step has no published measurement | Stated as design choices; the spawn-count eval is written, not run (2026-12-15) |
| docs/HARNESS.md, README.md | The main session does quick changes itself and delegates the rest; loop mode and a 3-round review cap; 15 spawns per orchestrator task | The main chat now sends all work out (one worker, or an orchestrator for several steps), the orchestrator plans each task, loops stop at 1 clean round or 4 rounds (superseded 2026-12-20: now one full check, two for important work, then up to two changes-only rounds), and an orchestrator gets 15 spawns (`rules/main.md`, `agents/orchestrator.md`, `guard/route.py`) | Flow, limits table and rules table rewritten; `rules/routing.md` and the main-chat tool limit (with `CLAUDE_MAIN_TOOLS=all`) documented (2026-12-18) |
| docs/HARNESS.md, README.md | superpowers is installed as a plugin; "built on" superpowers | The plugin is no longer installed (the installer removes one it added). Ten of its skills are copied into `third-party/` with its MIT LICENSE | Plugin row, sources table and credits now say copied skills, "inspired by and includes parts of"; skill counts are 13 here and 15 in `third-party/` (2026-12-18) |
| docs/REPO-SKILLS.md | superpowers supplies 15 skills | Ten are copied; the other five are not installed | Row lists the ten; `save` added (2026-12-18) |
| docs/HARNESS.md, README.md | (new) project files hook and `/save` | `guard/project.py` has unit tests only. No live session has shown the hook's context arriving, and a known Claude Code bug (#116941) may affect SessionStart `additionalContext` | Both docs say untested live and name the bug. The hook injects a file only when its hash matches the one `/save` recorded (unit-tested: recorded, unrecorded, edited after recording, `<` escaped). The name `/save` is not a built-in command or alias per code.claude.com/docs/en/commands (checked 2026-12-18) (2026-12-18) |
| docs/assets/flow-light.svg, flow-dark.svg | Main session routes each request to a worker | The main chat discusses and commissions | Labels and alt text changed; boxes unchanged (2026-12-18) |
| README.md, third-party/README.md | superpowers skills are copied unchanged | `brainstorming`, `writing-plans` and `executing-plans` have local edits | Credits say "with a few edits listed there"; each edit is listed in `third-party/README.md` (2026-12-18) |
| docs/HARNESS.md, docs/REPO-SKILLS.md, README.md | Ten superpowers skills and 15 third-party skills | `dispatching-parallel-agents` was removed: nothing routed to it and the orchestrator covers it | Nine and 14 (2026-12-18) |
| docs/HARNESS.md (Who reads which rules) | `cheap-agent` is an installed agent; every queued run gets `routing.md` | `cheap-agent` only supplies the prompt of the `cheap-agent` command, so it is no longer registered as an agent; a queued run without `--edits` cannot start workers and gets no rules | Table rewritten; both unit-tested (2026-12-18) |
| docs/HARNESS.md (Project files) | `/save` writes PROJECT.md, DECISIONS.md, TASKS.md, LEARNINGS.md and `docs/adr/` | Most records in `docs/adr/` repeated DECISIONS.md and the spec, but a hard-to-reverse decision does need its context and consequences, and nothing read LEARNINGS.md | `docs/adr/` is gone: DECISIONS.md lines keep the context and consequences of a hard-to-reverse decision, and a change of direction adds a line there and records what it makes stale in TASKS.md. All project files are in `docs/`; a lesson is a line under "How we work" in `docs/PROJECT.md`; the table names each file's writer and reader (2026-12-18) |
| docs/assets/flow-light.svg, flow-dark.svg | The main chat sends every request to a worker | Work of several steps goes to the orchestrator, which the diagrams left out | Orchestrator box added; both rendered and looked at (2026-12-18) |
| docs/HARNESS.md (Project files), README.md, save/ | Project files are PROJECT.md, DECISIONS.md, TASKS.md and LOG.md; only you run `/save`; a file loads while its hash matches | Reversed decisions and finished tasks stayed in loaded files, where a plan could pick them up; a hash record per file breaks on a branch switch, in a worktree and after a hand edit | What is true now is in PROJECT.md and STATE.md, reversals are in HISTORY.md, which is never loaded, and hard-to-undo decisions get an ADR in `docs/decisions/`. The main chat saves by itself; `guard/project.py` enforces the limits, makes the commit and loads only projects recorded on this machine. Unit-tested and replayed in a scratch git project, not in a live session (2026-12-19) |
| docs/HARNESS.md (Compacting) | (new) a PreCompact hook can steer the summary | Claude Code's hooks page (code.claude.com/docs/en/hooks) says its stdout becomes instructions for the summary; it does not say how much weight they get | Described as a request to the summary, untested live (2026-12-19) |
| README.md, CLAUDE.md | "Built on" Karpathy's coding rules; eval cases listed without saying they were not run; three rule files; third-party skills are never edited | The working rules share ideas with a third party's distillation of his posts and copy no text; no eval was run; there are four rule files; several copied skills have edits | Reworded in both files (2026-12-19) |
| README.md, docs/, harness/ | 13 skills, with learn-ledger and microworld among them; the main chat may run a skill's scripts | Both are teaching skills, apart from what this harness is for, and only learn-ledger needed the script permission | Moved out of this repo with their evals and specs; entries above keep their names; the permission, its test and its docs are gone (2026-12-19) |
| README.md (Requirements and limits) | No eval case has been run | Each was run once, as the top of the README said | Both places now say run once, no gain measured (2026-12-19) |
| README.md, docs/, harness/ | 14 workers; 14 copied skills; `general-purpose` calls go to `all-skills-worker` | No rule sent work to `all-skills-worker` except that redirect, and the orchestrator and briefs already cover what the cut skills did | 13 workers and 8 copied skills; the redirect goes to `worker-sonnet`. Cut: executing-plans (with subagent-driven-development's scripts), using-git-worktrees, finishing-a-development-branch, requesting-code-review, receiving-code-review, browser-qa and the skill-creator plugin (2026-12-19) |
| Repo layout | Each skill folder sits at the top level, copied ones in `third-party/` | They were mixed in with the harness folders | The repo's own skills are in `skills/`, copied ones in `skills/third-party/`; entries above keep the old paths, and the installed layout is the same (2026-12-19) |
| skills/third-party/database-migrations | Its SKILL.md links two example SQL files | `.gitignore` left them out of the repo, so the links failed in a clone | Files added; the ignore rule now covers only the top-level `examples/` (2026-12-19) |
| docs/REPO-SKILLS.md | Trail of Bits supplies 7 skills | The six plugins hold 8: `static-analysis` has three (`semgrep`, `codeql`, `sarif-parsing`) | Corrected, and unsafe defaults added to the row (2026-12-19) |
| harness/plugins.json, docs/ | Six Trail of Bits plugins with 8 skills | insecure-defaults 2.0.x shipped no skill a worker could open, and three questions in `agents/security-worker.md` now ask about the risks that it, supply-chain-risk-auditor and agentic-actions-auditor looked for. Less depth, not measured | Two plugins with 4 skills; sharp-edges is cut with nothing in its place. The docs now say Semgrep and CodeQL are installed separately (2026-12-19) |
| harness/menus.py, guard/context.py, docs/ | Every worker gets a menu and, from a hook, the cards of all skills (about 1,000 tokens) | Two tables held the same facts. With every plugin installed the orchestrator's hook text passed 10,000 characters, where Claude Code shows the agent only a 2,000 character preview, so it would lose its rules | One table; a hook adds only the worker's own cards to its rules, and the menus are gone. A test keeps every agent's and the main chat's hook text under 10,000 characters (2026-12-19) |
| docs/SKILLS.md, docs/REPO-SKILLS.md | `prototype`, `writing-for-agents`, `codeql` and `sarif-parsing` are on no menu | They now have cards like the others | Listed with the workers that get them (2026-12-19) |
| README.md, docs/HARNESS.md, harness/ | Every `general-purpose` call goes to `worker-sonnet` | Cutting `all-skills-worker` left no agent able to use connected apps such as Gmail | A call whose description starts `Apps:` stays `general-purpose`, on Sonnet. One live run with a stand-in mail server took this route and used its tool; no real account was tried (2026-12-19) |
| install.py, docs/ | `autoCompactWindow: 400000` makes the main session compact at 400k | Claude Code compacts about 33,000 tokens below the setting (its model-config page, and three real compactions at about 369k) | The setting is 433,000 (2026-12-19) |
| guard/burst.py, guard/route.py, docs/HARNESS.md | The ninth at once is refused, `/heavy` lifts the limits, you are told once, interactive chats are never paused | Refused spawns were counted as running for 5 minutes, also after `/heavy`; `/heavy` as the first prompt of a new window expired at once; notices found before a tool call, in a subagent or by `cq tick` were lost; an interactive chat with `-p` in its prompt could be taken for a headless run | All four fixed, each with a test. Headless runs the guard cannot tell from a chat, and agents inside a Workflow, are now listed as not counted (2026-12-20) |
| README.md, docs/HARNESS.md, harness/ | The router turns `general-purpose` calls into `worker-sonnet`, puts `Apps:` jobs on Sonnet and takes web agents off Opus by changing the call | In auto mode a call that a hook changed after its review gets no verdict and does not start: 3 of 3 such calls in nine days of transcripts, against 3 of 3 started in other modes. The same call sent again was then refused as already delegated | The router changes no call. It refuses a wrong one and says what to send; only a spawn whose agent started counts as a duplicate. Tested offline, not in a live auto mode session (2026-12-20) |
| guard/burst.py, docs/HARNESS.md | Tool calls that would type `/heavy`, touch the guard's marks or resume a paused run are refused | So were commands that only held that text: 9 different ones in five days, all harmless. A shell parser that let them through had three ways past it (a backslash and line break in quotes, `printf`/`test`/`[` with an array subscript, a file saved by `printf` before `git diff` ran a program) | No parser. Only a single `grep` or `git commit -m` of plain words and quoted text, matched whole, is let through; everything else that mentions it is refused and the refusal says how to rephrase (2026-12-20) |
