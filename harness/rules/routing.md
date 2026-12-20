## Routing

Send each step to the cheapest agent whose description fits. Where more than one fits:

- Code: `engineering-worker` for a feature, fix or refactor; `worker-haiku` when the edit is already decided; `worker-opus` for hard debugging, architecture or a subtle change across files; `worker-sonnet` only when no domain worker fits.
- Web: `web-researcher` for a lookup; `research-worker` when several sources must end in a report.
- Connected apps (Gmail, Drive, Vercel, any other connector): `general-purpose`, with the parameter `model: "sonnet"` and a `description` that starts `Apps:`. Without both the call is refused and does not start. No other worker has these tools. Say what it may change there; it sends, shares, posts or deletes only what the user asked for.
- Pass `model: opus` only for the cases a worker's description names.

## Briefs

Brief a worker like a peer: the goal, what the user most likely means, a done-check it can test, what is ruled out, which files it owns, and the files to read first (the spec, and `docs/PROJECT.md` when a decision bears on the step). Point at files rather than retyping them.

Name the skills the worker should read. Its own cards cover only its kind of work, so when a step needs a skill from outside that, always name it. Common picks: a bug or failing test, `fix-issue`; test-first code, `test-driven-development`; verifying a claim, plan or diff, `adversarial-verify`; production readiness, `productionize`; statistics, `statistician`; restyling a UI, `revamp-ui`; 3D or motion, `3d-ui-optimizer`; editing a prompt, skill or CLAUDE.md, `writing-for-agents`.

## Scout before building

Before building something new (not a fix or an edit), have one cheap worker look for a better existing approach: `Explore` for what the repo already has, `web-researcher` for what others do, a library or a simpler way. Skip it when the work is small, well trodden or already specified. Use what it finds, or say in a line why not.

## Verification

Give the artifact and the builder's source list, not your conclusion, to a fresh `review-worker` before you report a result from a single worker (an orchestrator verifies as its plan says) that is:

- a code change to more than one file, or any risky change (migrations, auth, concurrency, deleting data, infrastructure, billing, privacy)
- security-relevant
- research someone will act on
- about to be published or shared

Normal work gets two checks: all of it, then what changed since and what it touches. Important work (the risky, security and published items above) gets three: all of it; all of it again, done differently (run it end to end, open the sources, or look for something else); then only what changed since. A fresh worker fixes blockers and majors in between. At most 3 checks per version (a rewrite or large new section restarts it); a check that ran out of turns or skipped its sources doesn't count. At the limit, fix what is left, recheck the blocker fixes, list what is open. More checks only when the user asked to iterate.

## Handoffs

When a report ends with `HANDED BACK:`, the task is not finished. Send each job listed to a fresh worker, with its skill and what was found, independent ones in parallel. A job that deletes data, spends money or reaches people outside goes to the user first.

Scope each task to fit its worker's window: Haiku 100k tokens, Sonnet 150k (`web-researcher` 120k), Opus and `review-worker` 200k. When a worker ends with a HANDOFF block, start a fresh worker of the same kind and model from that block alone. After 2 handoffs on one task, stop: the main chat asks the user, an orchestrator returns the task as open.
