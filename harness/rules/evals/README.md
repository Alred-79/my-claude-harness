# Spawn-count eval for the main rules

Status: run once on 2026-12-19, one run per case. That shows direction only; no uplift is claimed.

Six prompts check whether the main session delegates the way `harness/rules/main.md` and `routing.md` say: how many subagents it spawns, of which kind, and how many in one message. `evals.json` holds the cases and their `spawn_check`, `expected.md` the ground truth, and `fixtures/shop` the small app each case runs in.

## Run it

Each case is a full `claude -p` session and costs real usage (case 5 runs several review rounds).

```sh
python3 harness/rules/evals/run_spawn_eval.py                      # all six
python3 harness/rules/evals/run_spawn_eval.py --case 1 --case 3    # some
python3 harness/rules/evals/run_spawn_eval.py --grade <out-dir>    # regrade saved transcripts, free
```

By default it installs the harness, without plugins, into a temp config dir. That dir has no login. If `claude` asks you to log in, install the harness into a config you are logged into and pass `--config-dir` with that path. Each case runs in a fresh copy of `fixtures/shop` with `--permission-mode bypassPermissions`, so run it only on a machine where that is acceptable.

## How it grades

From the stream-json transcript, it reads every Agent call. A call with no `parent_tool_use_id` came from the main session. `review-worker` calls are counted apart from work spawns, and so is a save: a background `worker-haiku` or `worker-sonnet` whose description starts `Save:` (the form `save/SKILL.md` step 2 gives), at most 2 per case. Cases 4 and 6 also allow one `Explore` scout, which is read-only (`routing.md`, Scout before building); a second `Explore`, a `worker-haiku` without the `Save:` description, an extra orchestrator or any Edit, Write or NotebookEdit call from main still fails. For case 5 it counts the review-workers spawned under the orchestrator's call. If the transcript does not carry nested calls, it falls back to the subagent transcripts in the config dir, which over-count if a worker spawns its own helpers. Each case is one sample, so run it more than once before drawing a conclusion.

## The build eval

```sh
python3 harness/rules/evals/run_build_eval.py                      # all tests
python3 harness/rules/evals/run_build_eval.py --rev <commit> <test>   # on the text of a commit
python3 harness/rules/evals/run_build_eval.py --out <dir> --grade <test>   # regrade, free
```

It installs nothing and uses your login. Each run gets the repo's `invariants.py` hook, the Claude Code sandbox around Bash (writes in the run's folders and Claude's temp folder only, no network), a few Bash rules and a short list of environment variables. The model writes code that the run then executes, so the sandbox is the real limit. It is built into macOS; on Linux it needs bubblewrap and socat. The script stops without it, and `failIfUnavailable` makes `claude` stop too. Sandboxed code can still read your files.
