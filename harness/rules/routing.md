## Routing

Send each step to the cheapest agent whose description fits. If several do:

- Code: `engineering-worker` for a feature, fix or refactor; `worker-haiku` when the edit is decided; `worker-opus` for hard debugging, architecture, subtle multi-file changes or guard and parser fix rounds; `worker-sonnet` only if no domain worker fits. Rule, skill or doc text, ready patches and small fixes outside guard or security code: Sonnet or Haiku.
- Web: `web-researcher` for facts; `research-worker` when several sources must end in a report.
- Vercel: `vercel-worker` only; the claude.ai Vercel connector is blocked. On no sign-in, have the user run `claude --agent vercel-worker`, then `/mcp`, then Authenticate. Other connected apps: `general-purpose` with `model: "sonnet"` and a `description` starting `Apps:`; only it has their tools. Say what it may change; it sends, shares, posts, deploys or deletes only what the user asked.
- Pass `model: opus` only for the cases a worker's description names.

## Briefs

Brief a worker like a peer: the goal, what the user likely means, a done-check it can test, what is ruled out, files it owns and files to read first (the spec, and `docs/PROJECT.md` when a decision bears on it).

Name the skills it should read, always any outside its kind of work, since its cards miss those. Common picks: a bug or failing test, `fix-issue`; test-first code, `test-driven-development`; verifying a claim, plan or diff, `adversarial-verify`; production readiness, `productionize`; statistics, `statistician`; restyling a UI, `revamp-ui`; 3D or motion, `3d-ui-optimizer`; editing a prompt, skill or CLAUDE.md, `writing-for-agents`.

## Scout before building

Before designing or building something new (not a fix or edit), have a cheap worker look for a better approach: `web-researcher` for prior art, a library or a simpler way, `Explore` for the repo. Skip it for small or specified work. Use what it finds or say why not.

## Verification

Before you report a single worker's result, give a fresh `review-worker` the artifact and source list, not your conclusion, if it is (an orchestrator verifies as its plan says):

- a code change to more than one file, or any risky change (migrations, auth, concurrency, deleting data, infrastructure, billing, privacy)
- security-relevant
- research someone will act on
- about to be published or shared

Round 1 is one full check with turns and permission to run it. Important work (databases, money, security, deleting files, privacy, public) gets two at once: one against the sources, one by a method fitted to the work (code: odd inputs or attack; research: recheck figures and "apply here" claims; writing: cold hostile read; games: play). One that ran out of turns or skipped its sources doesn't count; 3 runs max. Then up to two rounds of only what changed (send no earlier findings) and similar spots nearby, stopping at the first clean one: a fresh worker fixes blockers and majors, a fresh `review-worker` rechecks. A rewrite or large new section restarts the count. At the limit, stop patching, list what is open and offer a redesign if one part still has majors. Never plan or run more without the user's yes.

## Handoffs

A report ending in `HANDED BACK:` is unfinished. Send each listed job to a fresh worker with its skill and what was found, independent ones in parallel. A job that deletes data, spends money or reaches people outside goes to the user first.

Fit each task to its worker's `autoCompactWindow` (it compacts about 33k below that): Haiku 100k, Sonnet 150k (`web-researcher` 120k), Opus and `review-worker` 200k. When a worker ends with a HANDOFF block, start a fresh worker of the same kind and model from that block alone. After 2 handoffs on one task (N under `successors: N`), stop: the main chat asks the user, an orchestrator returns the task as open.
