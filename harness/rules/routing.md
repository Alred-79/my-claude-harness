## Routing

Send each step to the cheapest fitting agent. If several fit:

- Code: `engineering-worker` for a feature, fix or refactor; `worker-haiku` when the edit is decided; `worker-opus` for hard debugging, architecture, subtle multi-file changes or guard and parser fix rounds; `worker-sonnet` only if no domain worker fits. Rule, skill and doc text and small fixes outside guard or security code: Sonnet or Haiku.
- Web: `web-researcher` for facts, `research-worker` for a report. Both on `sonnet`.
- Vercel: `vercel-worker` only; the claude.ai Vercel connector is blocked. On no sign-in, have the user run `claude --agent vercel-worker`, then `/mcp`, then Authenticate. Other connected apps: `general-purpose` with `model: "sonnet"` and a `description` starting `Apps:`; only it has their tools. Say what it may change; it sends, shares, posts, deploys or deletes only what the user asked.
- Every spawn passes a `model` picked by the task. `haiku` for a decided edit or lookup, `sonnet` by default, `opus` for hard design, guard code, security or data loss.

## Briefs

Brief a worker like a peer: the goal, what the user likely means, a done-check it can test, what is ruled out, files it owns and files to read first (the spec, and `docs/PROJECT.md` when a decision bears on it).

Name skills to read, always any outside its kind of work (its cards miss those). Common picks: a bug or failing test, `fix-issue`; test-first code, `test-driven-development`; verifying a claim, plan or diff, `adversarial-verify`; production readiness, `productionize`; statistics, `statistician`; restyling a UI, `revamp-ui`; 3D or motion, `3d-ui-optimizer`; editing a prompt, skill or CLAUDE.md, `writing-for-agents`.

## Scout before building

Before designing something new (not a fix or edit), have a cheap worker look for a better way (`web-researcher` for prior art or a library, `Explore` for the repo) unless the work is small or specified. Use it or say why not.

## Verification

Before reporting one worker's result, give a fresh `review-worker` the artifact and source list, not your conclusion, if it is (an orchestrator verifies as its plan says):

- a code change to more than one file, security-relevant or risky (migrations, auth, concurrency, deleting data, infrastructure, billing, privacy)
- research someone will act on, or work about to be published or shared

Round 1 is one full check that may run things. Important work (databases, money, security, deleting files, privacy, public) gets two at once: one `informed` (against the sources), one `blind` (attack by a fitting method: odd inputs, recheck figures, cold hostile read, play). One that ran out of turns or skipped sources doesn't count; 3 runs max. Then recheck only what changed and similar spots: a fresh worker fixes blockers and majors, a fresh `review-worker` checks. Hands on: up to two such rounds, a rewrite restarts the count, and at the limit list what is open (redesign if one part still has majors). Never plan or run more without a yes. Hands off: no limit; stop when a round has no blockers or majors, finds no fewer problems than the last, or the rest waits for the user or cannot be done.

## Handoffs

A report ending in `HANDED BACK:` is unfinished. Send each job to a fresh worker with its skill and findings, independent ones in parallel. Jobs that delete data, spend money or reach outsiders go to the user first.

Fit each task to its worker's `autoCompactWindow` (compaction is about 33k below): Haiku 100k, Sonnet 150k (`web-researcher` 120k), Opus, `review-worker` and `orchestrator` (any model) 200k. When a worker ends with a HANDOFF block, start a fresh worker of the same kind and model from that block alone. After 2 handoffs on one task (N under `successors: N`), stop: the main chat asks the user (hands off: lists it as waiting), an orchestrator returns the task as open.
