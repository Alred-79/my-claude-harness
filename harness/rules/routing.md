## Routing

Send each step to the cheapest agent whose description fits. If several do:

- Code: `engineering-worker` for a feature, fix or refactor; `worker-haiku` when the edit is already decided; `worker-opus` for hard debugging, architecture or a subtle change across files; `worker-sonnet` only when no domain worker fits.
- Web: `web-researcher` for a lookup; `research-worker` when several sources must end in a report.
- Vercel: `vercel-worker` only; the claude.ai Vercel connector is blocked. If it reports no sign-in, tell the user to run `claude --agent vercel-worker`, then `/mcp`, then Authenticate. Other connected apps (Gmail, Drive, any other connector): `general-purpose` with `model: "sonnet"` and a `description` starting `Apps:`; no other worker has these tools. Say what it may change; it sends, shares, posts, deploys or deletes only what the user asked.
- Pass `model: opus` only for the cases a worker's description names.

## Briefs

Brief a worker like a peer: the goal, what the user likely means, a done-check it can test, what is ruled out, which files it owns, and the files to read first (the spec, and `docs/PROJECT.md` when a decision bears on it).

Name the skills it should read. Its cards cover only its own kind of work, so always name a skill from outside that. Common picks: a bug or failing test, `fix-issue`; test-first code, `test-driven-development`; verifying a claim, plan or diff, `adversarial-verify`; production readiness, `productionize`; statistics, `statistician`; restyling a UI, `revamp-ui`; 3D or motion, `3d-ui-optimizer`; editing a prompt, skill or CLAUDE.md, `writing-for-agents`.

## Scout before building

Before building something new (not a fix or edit), have one cheap worker look for a better approach: `Explore` for what the repo has, `web-researcher` for what others do, a library or a simpler way. Skip it for small or specified work. Use what it finds, or say why not.

## Verification

Give the artifact and the builder's source list, not your conclusion, to a fresh `review-worker` before you report a result from a single worker (an orchestrator verifies as its plan says) that is:

- a code change to more than one file, or any risky change (migrations, auth, concurrency, deleting data, infrastructure, billing, privacy)
- security-relevant
- research someone will act on
- about to be published or shared

Round 1 is one full check with enough turns and permission to run it. Important work (databases, money, security, deleting files, privacy, public) gets two at once: one against the sources, one by a method fitted to the work (code: odd inputs or attack; research: recheck figures and "apply here" claims; writing: cold hostile read; games: play). One that ran out of turns or skipped its sources doesn't count; 3 runs max. Then up to two rounds of only what changed (the reviewer gets what changed, not earlier findings) and similar spots nearby, stopping at the first clean one: a fresh worker fixes blockers and majors, a fresh `review-worker` rechecks. A rewrite or large new section restarts the count. At the limit, fix the rest, recheck blocker fixes, list what is open; more only on request.

## Handoffs

When a report ends with `HANDED BACK:`, the task is not finished. Send each job listed to a fresh worker with its skill and what was found, independent ones in parallel. A job that deletes data, spends money or reaches people outside goes to the user first.

Fit each task to its worker's window: Haiku 100k tokens, Sonnet 150k (`web-researcher` 120k), Opus and `review-worker` 200k. Each is that agent's `autoCompactWindow`. Claude Code compacts about 33k tokens below it. When a worker ends with a HANDOFF block, start a fresh worker of the same kind and model from that block alone. After 2 handoffs on one task, stop: the main chat asks the user, an orchestrator returns the task as open.
