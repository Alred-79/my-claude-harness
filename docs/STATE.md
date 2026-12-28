# State, 2026-12-28

Where the work stands; finished work is taken out.

## Progress
- specs/save-and-specs.md: R1 R2 R5 R12 built, in the gate; R3 R4 R6 checked (2026-12-26)
- specs/save-cleanup.md: R1-R5 checked (2026-12-21); R3 changing in the save shrink (2026-12-24 18:56)
- specs/commission-lookups.md: R1-R3 built and checked (2026-12-21 22:15)
- specs/handoff-hook.md: R1-R6 built and checked (2026-12-21 22:15)
- specs/usage-hold.md: R1-R8 built and checked (2026-12-21 22:15)

## Now
- Holistic build: 7 local commits, in review.
- Trial week: real work from 2026-12-20, then cut what went unused.

## Next
1. Review and push the holistic build.
2. Count parallel launches after a week of real use.
3. Trial week: restart open chats to load new hooks. See a SessionEnd release, a self-wake after reset and real Stop and SubagentStop payloads.
4. Record on chat end: a SessionEnd hook starts one cheap worker that records clear decisions from that chat and queues unclear ones.

## Open
- User: may PROJECT.md reverse its save line?
- burst.py notice says "test runs", README says `claude -p` runs; small fix.
- The humanizer rule names a skill the harness does not install.
- docs/STATE.md and specs are public but written for the owner; decide later.
- Explainer stays a snapshot of ed16c43. basecheck path unknown.
- Untested: install with plugins, Linux, live hooks, usage-hold release, handoff token counts, "Apps:" worker in auto mode.
- Gate choices in 1873147; leaning keep all three.
- engineering-worker into worker-sonnet waits for the trial week.
- Orchestrator vs plain Claude Code is unmeasured; leaning a 54-run test.
- Orchestrator start context is 9,998 of 10,000 characters; new rules need a matching cut.
- Fixed `.tmp` names in project.py, route.py, install.py; leaning a small fix.
- r1 P2-2 route.py binds a SubagentStart to the oldest call of its type across parents, so with a lost transcript a successor can inherit a head's budget; small fix.
- r1 P2-3 route.py checks one successor at a time by running() alone, not busy_on, so a missed SubagentStop lets a second start after RUN_TTL; small fix.
- r1 P2-4 route.py lets a malformed spawn log raise in decide, which turns every spawn cap off for the session; small fix.
- r1 P2-8 project.py quote check misses many quote marks (fullwidth, CJK corner brackets, backticks and more); small fix.
- r1 P2-9 project.py has no cap on queue items or on the --asks output; small fix.
- A usage hold's 5% reserve is gone after /unpause; fix only if it bites.
- context7 needs re-auth in /mcp.
- cross-chat-lock R2 and lock.py still say the orchestrator waits; leaning small fix.
- Orphan specs save-flow, explain-changes, cost-optimizer; link in a later save.
- Superseded warning misses ADR links written docs/decisions/ or ../decisions/ (project.py reversed_without_adr_line); small fix.
- Save warnings miss a file name the save itself leaves dead (note_warnings runs before the move).
- Push guard misses pushes hidden in scripts, aliases or functions, `git am`, `commit -C`, merging FETCH_HEAD, a push after `git init` in the same command, and `-c push.default` and other push-affecting `-c` or config set in the same command.
- The invariants hook now asks about some harmless commands, such as piping into python3, package runners, find -exec, pushd and `git -C` on add or commit. That is by design, since parsing them failed review after review.
- The structural gate in the invariants hook also catches harmless commands. `git add a && git commit` in one call, heredoc commit messages, `rm x 2>/dev/null`, a relative `cd sub &&` and guarded words next to pipes now ask under hands on and deny under hands off. The deny message tells the model to run each step as its own simple command. That is by design.
- `${a:-gi}t ${b:-pu}sh` and other commands built only from variables with no guarded or parsed word in their text still pass the safety hook.
- A `$` in a git, gh, rm, cp, npm or other parsed command now asks under hands on and is refused under hands off, so `git diff $BASE` asks. That is by design.
- `sed`, `awk` and `sort` reading an invariant ADR now ask, since they can write. Use cat or the Read tool.
- `git config help.autocorrect` or an alias set in an earlier call, then a misspelled verb, still passes the safety hook.
- `tar -C docs/decisions` and `unzip -d docs/decisions` extracting over an ADR pass, since a folder named by an unknown program is not searched.
- `gh` aliases set with `gh alias set` are not read by the safety hook.
- `cd "$(git rev-parse --show-toplevel)" && git commit` is a hard deny, not an ask.
- `patch`, `git apply` and `ln` with the ADR as source pass the ADR check; `ln` onto an ADR asks.
- bash 4 `coproc` is not read; `coproc` with a guarded word asks through the gate, one without passes.
- A brace expansion like `{a,b}` in a git, gh, npm, docker or cloud command now asks under hands on and is refused under hands off, so `git log -- src/{a,b}.py` asks. That is by design. cp, mv and the other path writers keep plain braces.
- An unquoted brace expansion of more than 256 words now asks, even with no guarded word in it.
- The parser's verb brace check skips `{{...}}` templates and values after `=`. A `{{` led expansion that builds a verb relies on the gate alone.
- `git rm -r --cached .` is now refused as a sweep.
- `git checkout-index -f --prefix=x/ -- *` is refused as a sweep even though it writes outside the work tree.
- `less` with an `o` glued into an option value, such as `less -pfoo`, asks.
- The safety hook does not read `git apply`, `tar -x`, `unzip` or `git checkout-index -f -- docs` writing over an ADR. It does not read `checkout-index --stdin` or GNU sed `e` either.
- `gh ... --template '{{...}}'` and `--jq '{...}'` ask, since the gate counts any `{` in a gh command.
- `git notes push` and other git verbs that reach a remote but are not listed pass the safety hook.
- A package or cloud option value that equals an outward verb, such as `kubectl logs -c create pod`, now asks.
- A symlink to docs/decisions made in an earlier call and used by a program outside the parser's list, with no glob in its words, still passes the ADR check.
- The commit secret scan reads UTF-8 and UTF-16 only. Base64 or other encodings still carry a key past it.
- A new ADR written with `Invariant: yes` passes; only an existing one is guarded.
- A brace range `{1..3}` in an ADR path surfaces with the path unexpanded in the message.
- `/save` (`--ready`) still lets a list carry a decision into HISTORY.md, ideas/ or a renamed heading without a Replaces item, while `--record` refuses it. tests.Save.test_every_line_added_or_changed_is_logged_and_not_shown relies on that.
- `/save` (`--ready`) still compares a recorded line by its text alone, not per place, so a copy elsewhere can hide a demotion there. `--record` compares per place.
- `--record` treats a heading it cannot place for sure (in a quote, indented four or more spaces, after an indented fence, comment or HTML block, setext under a list line) as no decision heading, so moves near unusual markdown need the user. That is by design.
- A `# Reversed` H1 followed by `## Decisions` is a decision place, since an H1 resets the heading path.
- A repo made with `git init --separate-git-dir` is split from its worktrees, since its .git file is still read as borrowed. This predates round 3.
- A checkout whose .git is a symlink to a git store must be bound by one `--trust` there. Trust recorded before this build no longer covers it.
- `--record` refuses a decision moved under a topic sub-heading such as `### Storage` under `## Decisions`. A line already there passes. That is by design.
- Plain `--draft` on a sealed list still unseals it for the revise flow; a `--revise` flag would make that explicit (minor, project.py).
- A malformed save queue drops the queue line at session start without the "cannot be read" note (minor, project.py waiting_items).
- A decision struck out with `~~` or wrapped in an HTML comment passes --record, since bare() drops markup (minor, project.py).
- `--record` keeps a decision moved under any heading in docs/notes/ or docs/decisions/, such as `## Reversed` in docs/notes/db.md, since every heading there is a decision place (r5 F4, project.py decision_place).
- A `--trust` binding stays after its checkout is deleted, so a new folder at that exact path whose .git links to the same store shares its identity with no new `--trust`. Binding to the folder's inode too would fix it but changes the binding file (r5 note, project.py bind).
- route.py returns early on a payload with no session_id, before the nested orchestrator check; Claude Code always sends one (minor).
