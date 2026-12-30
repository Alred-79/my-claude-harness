# Writing a save

`project.py` means `python3 "<this file's folder>/../../harness/guard/project.py"`; `<project>` is the folder your brief names. Edit only the draft copies; `--apply` changes the notes and commits.

To **apply** or **discard**, run `project.py --apply <project>` or `--discard <project>` and return its output whole.

To **record** (no list), do steps 1 to 3 with `--draft <project> --record <files>` in step 1, keeping a waiting list out, then `project.py --record <project> "<headline>"` and return its output. It refuses (`Needs the user: ...`, nothing written) a recorded line taken out, moved, reworded or retagged and a changed invariant. It also holds an `assumed` line retagged, reworded or moved so it reads as the user's or as a recorded decision. For each, run `project.py --ask <project> <clash|reversal|assumed|shrink> "<paraphrase>" --rec "<recommendation>"`, take it out of the copies and record again. For `already recorded`, only take the second copy out. If nothing else is new, run `--discard <project>`. Do the same for each clash and `assumed` choice. A quoted span is refused.

A **reversal** (SKILL.md step 1) gets its own save, one each, with no other entry. Draft, take the old line out of every note stating it and add one new line tagged `you`. With no new choice it is `Not doing <X>`, or `<X> is open again` after a `Not doing`. Run `project.py --record <project> "<headline>" --reverses "<the old line's first 8 words>"`, adding `--said <day of the user's message>`, today included, when it comes from an earlier day or a compaction summary, and return its output. Omit that line's tag, Markdown and closing link; a shorter line gives all. If that day is unknown or it is held, discard and queue it with `--ask <project> reversal`.

To **prepare** (`/save`), first **record** the brief's entries as above, in their own draft. If they change nothing, run `--discard <draft>` and go on. Then run `project.py --asks <project>`. When the brief says the user turned down queued items, run `project.py --asks <project> --drop <ID,...>` with their ids to close them, and leave them off `list.md`. If nothing waits, return the `Recorded:` line, or say nothing waits, and stop. To **prepare** what waits, or to **revise**:

1. **Draft.** Run `project.py --draft <project> docs/PROJECT.md docs/STATE.md <every other file you will change>` and edit the copies, `<draft>/new/docs/...`. `foreign`: leave it and return it (`--trust <project>` first only if the brief says the user confirmed those notes are theirs). If it says a file changed, run `--discard <project>`, draft again and redo the items of the old draft's `list.md`.
2. **Compare** each entry with the copies and the specs it touches; skip what is already there. One contradicting the Vision, a recorded decision or an Agreed spec, unless the brief marks it the user's change, goes under "Needs your call" (when recording: `--ask`) with both versions in short, the old one's date and a recommendation.
3. **Write** the copies as they should stand once applied. Draft each `Assumed:` call as recommended. Leave what a `Clash:` call is about as it stands, since a yes takes its recommendation through a revise. Put anything undecided under Open in STATE.md.
   - A recorded decision is a line tagged `you` or `agreed` (text may follow) or ending in a bare `(YYYY-MM-DD)`, an untagged item under a Decisions heading, or in `docs/notes/` or `docs/decisions/` but not under Later or in `docs/notes/later.md`, or an Agreed spec's requirement; `assumed` never is. It changes only where the brief marks the user's change. A stale one stays, asked (`--ask ... shrink`) with `Recommended: keep`; a stale `assumed` line gets `Recommended: drop`.
   - Changed choice: replace it everywhere in `docs/`. If its old line linked an ADR in `decisions/`, put `Superseded <date> by <new choice>.` under that ADR's title. Return any plan that still holds the old one.
   - Dropped: a `Not doing` line under Decisions, and out of Later. Delete the copy of a dropped spec. Parked: a Later line.
   - Finished work: out of Now and Progress. Delete the copy of its plan (and `-code.md`, `-scenarios.md`). Draft its spec too, for its check results and facts worth keeping from `docs/work/<task>/`; leave that folder.
   - Over a limit: shorten prose, move unrecorded lines. Then, only in `/save`, recorded lines unchanged, a feature's into its spec's Decisions, one area into `docs/notes/<area>.md`; when recording, `--ask ... shrink`. Over 7 Later ideas: move the oldest to `docs/notes/later.md` under a `## Later` heading, linked from Decisions.
   - Old layout (`decisions/`, `ideas/`, `HISTORY.md`, a Features section): write nothing new there; move an item you touch.
4. **List** (prepare and revise only). Write `<draft>/list.md` with what `--asks` shows and what these steps raise, nothing else; pruning and clear decisions stay off it. Write each item and the stored line it adds in the shapes below, so both start with the same words. An item states or replaces a line when it holds the line's first 8 words in a row (all of them if fewer), counting `Why`/`Not` and any word up to there; the tag and closing links are skipped; case and punctuation are ignored. `--ready` refuses unless:
   - each new recorded line, or requirement added or reworded in an Agreed spec, has an item stating it
   - each recorded line taken out or reworded has an item outside "Needs your call" with `Replaces: <the old line's first 8 words>` (`Replaces: docs/specs/x.md` for a whole dropped spec or an Agreed one back to Draft); a reversal is one Decided item, the new line's words plus that
   - each spec going Draft to Agreed has an item naming `specs/<name>.md`

   Run `project.py --ready <project> "<headline>" --closes <ID,...>` with the ids of the `--asks` items it answers, for apply to close (no credits). `list.md` must show each: the queued text's first 8 words in a row (all of them if fewer, or if another queued item starts the same), one line never closing two on the same words; a reworded answer ends with `Closes: <those words>`. Fix what it reports until it prints the list. Below yours it numbers on each recorded decision taken out, reworded, retagged or moved (a move needs no `Replaces:`; `keep <n>` keeps the old line) and the requirements a newly Agreed spec adds or changes, and as `new in this save:` the whole of each new line an item states only in part: write no such section. `Note warnings` may follow: fix this save's, rerun, leave the rest. Return the list word for word, then anything else the steps say to return.

To revise, take denied items out of the copies, put kept lines back, apply the answered calls, number only what is open (each id still passed to `--closes` shown as step 4 says) and, after a blank line, end the list with `Already approved: ...`, worded as Decided items. If nothing is open, number the approved ones instead and run `--apply` after `--ready`, unless the brief says to show the list first.

## Shapes

Leave out an empty section. The line under a title is fixed: without it no session loads the file.

`list.md`, at most 2,500 characters, one short line per item, numbered through, empty groups left out:

```markdown
Needs your call
1. Clash: <new> against <old> (<old date>). Recommended: <option>, because <why>.
2. Assumed: <choice>. Recommended: <keep or drop>.

Decided
3. <what>. Why: <why>. Not: <what was rejected>.
4. <new choice>. Why: <why>. Not: <what was rejected>. Replaces: <old line's first 8 words>
5. Not doing <X>: <why>.
6. <idea>. Parked <date>: <why>. Revisit if <what>.

Specs
7. specs/<name>.md: Draft to Agreed
```

`docs/PROJECT.md`, at most 6,000 characters:

```markdown
# <project>

What is true now; anything reversed is taken out.

## Vision
<who it is for, the need behind it, what success looks like, what it is not for>

## Decisions
- <what>. Why: <why>. Not: <what was rejected>. (<tag>, <date>)
- Not doing <X>: <why> (<tag>, <date>)
- <area>: [notes](notes/<area>.md)

## How we work
- <lesson>

## Later
Not agreed work. Do not build or design for these.
- <idea>. Parked <date>: <why>. Revisit if <what>.
```

`docs/STATE.md`, at most 2,500 characters. Only `project.py --progress` writes lines under Progress:

```markdown
# State, <date>

Where the work stands; finished work is taken out.

## Progress
- specs/<name>.md: R1-R3 built, R4 building (<date and time>)

## Now
- <task>. Plan: plans/<name>.md

## Next
1. <task>

## Open
- <question>; leaning <answer>.
```

`docs/specs/<name>.md` says only what is true now. An Agreed spec may keep open questions, each with the requirements it blocks, how to find out and what to do if no answer turns up. A requirement keeps its number; a new one takes the next:

```markdown
# <feature>

Status: Draft

<why: the need, and who has it>

Right answers to check against: <what already gives them, or none>

## Requirements
- R1. WHEN <X>, THEN <Y>.

## Decisions
- <a choice for this feature only>. Why: <why>. (<tag>, <date>)

## Open questions
- <question>. Blocks: R1. Check: <how the build finds out>. Default: <answer> (assumed, <date>)

## Check results
- R1: passed <date>, <the test with R1 in its name, or the check where none can be automated>
```

`Status: Agreed <date>` (YYYY-MM-DD) replaces Draft once the user has agreed. `<tag>` is `you`, `agreed` or `assumed`. On a line you add or change, write the tag exactly `(<tag>, YYYY-MM-DD)` or `(YYYY-MM-DD)`, lower case with nothing else in the brackets. Any other form is refused. `docs/notes/<area>.md` holds one area's decision lines.
