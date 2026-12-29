# Working on this repo

This file is for agents editing this repo.
The rules the installed harness adds live in `harness/rules/`; edit them there, not here: `shared.md` reaches sessions and workers, `main.md` only the main chat, `routing.md` the main chat and the `orchestrator`, `subagent.md` the workers and the `orchestrator`. Put each rule in one of the four; `docs/HARNESS.md` has the full table.

## Rules for changes here

- Never add your agent name or a Co-Authored-By line to a commit or PR.
- Run any prose meant for people (README, docs, posts) through the `humanizer` skill before it ships.
- Never commit an email address, a `/Users/<name>` or `/home/<name>` path, tokens, memory files, or personal or employer content. Grep the whole diff for these before each commit.
- Third-party plugins are installed from their own sources by `harness/plugins.json`. A single third-party skill may be copied into `skills/third-party/<name>/` only if its licence allows it; keep its LICENSE, and record the source commit in `skills/third-party/README.md`. Edit it only where it would not work in this harness, and list each edit there.
- A claim in a README, spec or SKILL.md must match what the repo backs. Do not state results that were not measured. Log fixes in `docs/ACCURACY.md`.
- Before adding a rule to a prompt or skill to stop a failure, run the failing case three times with the text as it is. If it never fails, add nothing. If you add the rule, run the case and two neighbour cases again. Taste, safety and setup lines the user asked for are exempt.
- Editing a skill or agent prompt gets one adversarial review round. Fix only what would make it take a wrong action.
- Keep skills lean. Before adding a skill (one row in `SKILLS` in `harness/menus.py`), check that no existing one does the job; one skill per job.
- After changing `agents/`, `harness/` or a skill's folder layout, run the installer into a temp dir and check it (see `docs/HARNESS.md`). Never test against your real `~/.claude`.
- When a spec changes, replace the old text and give the new decision its date and why; git keeps the old one.

## Layout

- `skills/<name>/SKILL.md` plus its references and `evals/`, for the skills written here. `skills/third-party/<name>/` holds the copied ones. The installer puts both in `<config>/skills/<name>/`, without `evals/`.
- `agents/` holds the workers and orchestrator. Agents in a skill's `agents/` folder that have frontmatter are installed too; files without frontmatter are briefs the skill reads by path.
- `harness/` holds the installer, skill-card generator, `rules/`, plugin list, usage guard and job queue.
- `docs/specs/` holds design specs; `docs/specs/evidence-protocol.md` is the master copy of the ledger format each ledger-emitting skill carries; the `skills/*/evidence-protocol.md` copies are its cut run-time part (title, ids, output-dominance rule, record table, rules, memory files), not equal to it; after editing the master, regenerate them, never copy it over: `for f in skills/*/evidence-protocol.md; do awk 'NR==1{print; print ""; print "> Run-time part of the evidence protocol. The full text (history, eval fixtures, eval rules) is docs/specs/evidence-protocol.md in the My Claude Harness repo."; next} /^## Why this exists/{s=1} /^## The output-dominance/{s=0} /^## Eval fixtures/{exit} !s' docs/specs/evidence-protocol.md > "$f"; done`.
