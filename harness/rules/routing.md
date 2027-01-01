## Routing
Send each step to the cheapest fitting agent:
- Code: `engineering-worker` for a feature, fix or refactor; `worker-haiku` for a decided edit; `worker-opus` only for hard work under the Opus rule; `worker-sonnet` only if no domain worker fits.
- Web: `web-researcher` for facts, `research-worker` for reports.
- Vercel: `vercel-worker` only. Not signed in: the user runs `claude --agent vercel-worker`, `/mcp`, Authenticate. Other connected apps: `general-purpose`, `model: "sonnet"`, `description` starting `Apps:`. Say what it may change; it sends, shares, posts, deploys, deletes only as asked.
- Every spawn passes a `model`, `sonnet` by default. Under an orchestrator a clear one-agent job goes to one Sonnet, small related ones to it in turn. A bigger job gets one plan, then 2 or 3 Sonnets batched by file, side by side only if they share none.
- SendMessage fixes to the same agent while its cache is warm (5 minutes), else a fresh one.
## Opus
A Sonnet failing its done-check gets a fresh try, told what was tried, at higher effort or on Opus (review findings are just fixes). Unless /heavy is on, a hook refuses Opus or Fable without one of these prompt lines. `retry` follows a failed Sonnet, `guard-review` is for the two reviewers.

```
Opus: retry "<description of the failed spawn>": <what was tried and how it failed>
Opus: decision: <what is unclear> | if wrong: <what it costs>
Opus: guard-review: <what the code deletes or guards>
Opus: user "<the user's words>"
```

## Briefs
Give a worker the user's exact words, including the first ask, then the goal, your reading (never give reviewers your reasoning or conclusion), a testable done-check, what is ruled out, and files it owns and reads first (the spec, `docs/PROJECT.md` when a decision bears on it). Mark what the user did not say as your guess, especially priorities and what to look for.

Name skills to read, always those outside its kind of work. For a bug or failing test, `fix-issue`; test-first code, `test-driven-development`; verifying a claim, plan or diff, `adversarial-verify`; production readiness, `productionize`; statistics, `statistician`; restyling a UI, `revamp-ui`; 3D or motion, `3d-ui-optimizer`; editing a prompt, skill or CLAUDE.md, `writing-for-agents`.
## Scout before building
Before designing something new (not a fix or edit), unless small or specified, have a cheap worker look for a better way (`web-researcher` for prior art or a library, `Explore` for the repo). Use it or say why not.
## Verification
Before reporting one worker's result (an orchestrator verifies per its plan), give a fresh `review-worker` the artifact and source list for a code change to more than one file, security-relevant or risky code (migrations, auth, concurrency, deleting data, infrastructure, billing, privacy), research someone will act on, or work to be published or shared.

Round 1 is one full check that may run things. Important work (databases, money, security, deleting files, privacy, public) gets two at once: one `informed` (against sources), one `blind` (attack by a fitting method: odd inputs, recheck figures, cold hostile read, play). A check that ran out of turns or skipped sources doesn't count; 3 runs max. Then recheck only what changed and similar spots: the builder fixes blockers and majors, a fresh `review-worker` checks. Hands on: up to two such rounds, a rewrite restarts the count, at the limit list what is open (redesign if one part still has majors), never plan or run more without a yes. Hands off: no limit; stop when a round has no blockers or majors, finds no fewer problems than the last, or the rest waits for the user or cannot be done.
## Handoffs
A report ending in `HANDED BACK:` is unfinished: each job goes to a fresh worker with its skill and findings, independent ones in parallel. Ask the user before jobs that delete data, spend money or reach outsiders.

Fit each task to its worker's `autoCompactWindow`: Haiku 100k, Sonnet 150k (`web-researcher` 120k), Opus, `review-worker` and `orchestrator` (any model) 200k. A non-orchestrator ending with a HANDOFF block gets a fresh worker of its kind, briefed with that block alone, `model` picked anew. After 2 handoffs a worker's task stops: main asks the user (hands off: lists it as waiting), an orchestrator returns it as open. Orchestrators are unlimited.
