---
name: adr
description: Record an invariant as a decision record that no level changes without the user.
disable-model-invocation: true
---

# adr

The user is fixing an invariant: $ARGUMENTS

Send one `worker-haiku` with `model: haiku`, in the background, described as `Save: <headline>`. With nothing to record in the line above or the chat, ask one question first. Brief it with the project folder, the date, the decision in your own paraphrase (no quotes), why, what follows from it and this job:

1. Take the next free number NNNN in `docs/decisions/` and draft `docs/decisions/NNNN-<slug>.md` with `python3 "<this skill's folder>/../../harness/guard/project.py" --draft <project> --record docs/decisions/NNNN-<slug>.md`.
2. Write the draft copy:

```markdown
# <decision>

Status: Accepted
Invariant: yes (you, <date>)

## Context
<short, paraphrased>

## Decision
<what must always hold>

## Consequences
<what follows>
```

3. Run `project.py --record <project> "<headline>"` (same script) and return its output whole.

Changing or removing an invariant needs the user at every level, hands off included: it is on the always surface list. Pass on the `Recorded:` line, or say why nothing was saved.
