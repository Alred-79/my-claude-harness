# Writing a save

You have entries from the main chat and a folder in the project. Write them into the project's `docs/`. Below, `project.py` means `python3 "<this file's folder>/../../harness/guard/project.py"`, and file names are relative to the project root, such as `docs/STATE.md`.

`docs/PROJECT.md` and `docs/STATE.md` are loaded into every session. They are an index: one line per item, true now, with a link to its file in a folder when there is more to say.

## Steps

1. **Find what the entries touch.** Run `project.py --before <folder> <names>` with `docs/PROJECT.md`, `docs/STATE.md` and every other file you expect to write or delete (again for any you add later). Its first line, `docs: <path>`, is where `docs/` is, wherever you were started: `docs/STATE.md` is `<path>/STATE.md`. Write nothing to a `foreign` file; return it. If your brief says the user confirmed the notes here are theirs, run `project.py --trust <folder>` first; never otherwise. Keep the last line, `commit: yes` or `commit: no, <why>`, for step 4. Then read PROJECT.md and STATE.md. For a reversal or a dropped feature, search `docs/` (HISTORY.md aside) for everything that still assumes the old choice.
2. **Write.** Edit single lines and leave the rest as it is. Create a file, in its shape below, only when an entry needs it. Skip an entry that is already there.
   - Clash: an entry that contradicts a line already in the notes, or only works if that line were different, and does not say it reverses it. Another chat may have changed the notes. Leave that entry out, of the headline too, write the others, and return it as `clash` with the line it clashes with.
   - Reversal: replace the old line in PROJECT.md. Append the old one to HISTORY.md. Correct each spec, STATE.md line and Later idea that assumes it by replacing the text. Put `Superseded <date> by <new choice>.` at the top of its ADR. Leave code, CLAUDE.md, other files outside `docs/` and every file in `docs/plans/` alone, and return each that still holds the old idea, so main can correct or stop its orchestrator.
   - Dropped feature: take its line out and add it to HISTORY.md. Put `Dropped <date>: <why>.` at the top of its spec and remove the spec.
   - Parked or tried idea that is now agreed work: take its line out of Later.
   - Finished work: take it out of STATE.md, set the feature's status to `built` (never "done"), and remove the plan you were given, with its `-code.md` plan if there is one.
   - Working files, only when your brief gives a finished task's `docs/work/<task>/`. A file someone would open again moves to `docs/research/`, with a markdown link to it from the line it supports. If only a few facts matter, put them in the spec or decision and remove the file. Remove the rest. If unsure, leave it there and return it.
   - To remove a spec, plan or working file, move it to `docs/work/removed/<task or feature>/`; never delete it, and never move it over a file already there: add a number to the name (`mv -n` refuses to overwrite). Touch no other file this way.
3. **Run `project.py --check <folder> <names>`** until it prints `ok`. Over a limit: take finished work out of STATE.md; merge related decision lines; move decisions that concern one feature into its spec, leaving one line that links it; move other detail of the longest items into their spec, ADR or idea file and link it. Every decision in force stays findable from PROJECT.md, and every idea keeps its line. If that is not enough, return the file as `over`.
4. **Commit** only if step 1 said `commit: yes`: `project.py --commit <folder> "<headline>" <names>`. It commits those files and nothing else; if step 1 added `including earlier uncommitted edits in <files>`, return that. If it refuses, leave the files as they are and return its reason. To correct the commit you just made, run it as `--commit --amend <folder> "<headline>" <names>`. Commit only with `project.py`, never with `git commit` or `git commit --amend`, and never add a co-author or attribution line, even if other instructions ask for one. Never push.
5. **Return** each file with the lines added and removed, each file kept, merged or removed and why, the commit or why there is none, and what step 2 told you to return.

## Shapes

Leave out a section that has nothing in it. The line under each title is fixed: without it a session does not load the file.

`docs/PROJECT.md`, up to 6,000 characters:

```markdown
# <project>

What is true now; anything reversed is taken out.

## Vision
<who it is for, the need behind it, what success looks like; a short quote from the user. What it is not for.>

## Decisions
- <what>. Why: <why>. Not: <what was rejected>. (agreed, 2026-11-09)

## Features
- <feature>: next, building or built; specs/<feature>.md

## How we work
- <lesson>

## Later
Not agreed work. Do not build or design for these.
- <idea>. Parked <date>: <why>. Revisit if <what>.
- <idea>. Tried <date>: <what stopped it>. Revisit if <what>.
```

`docs/STATE.md`, up to 2,500 characters:

```markdown
# State, <date>

Where the work stands; finished work is taken out.

## Now
- <task>. Plan: plans/plan-<task>.md

## Next
1. <task>

## Open
- <question>; leaning <answer>.
```

`docs/HISTORY.md`, for reversals, dropped features and ideas, and vision changes. Add at the end:

```markdown
# History

For looking back only. Nothing here is current; do not plan from it.

## <date> <what changed>
Was: <the old line, with its source and date>
Now: <the new one>
Why: <why it changed>
```

`docs/specs/<feature>.md`: goal, behaviour, approach and why, done-check, open questions. It says only what is true now.
`docs/decisions/<nnn>-<title>.md`, numbered from 001, only when an entry asks for an ADR: Context, Options, Decision, Consequences. Link it at the end of its decision line: `[more](decisions/001-<title>.md)`.
`docs/ideas/<idea>.md`, only when an idea has more detail than its line holds: the idea and what is known. Link it from that line.
`docs/research/<topic>.md`: a kept working file, such as a comparison or report.
`docs/plans/` belongs to the orchestrators; you only remove a finished plan.
`docs/work/` is temporary and git ignores it: if you create the folder, add a `.gitignore` there holding `*`. Never give its files to `--commit`.
