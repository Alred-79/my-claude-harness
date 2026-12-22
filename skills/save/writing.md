# Writing a save

`project.py` means `python3 "<this file's folder>/../../harness/guard/project.py"`; `<project>` is the folder your brief names. Edit only the draft copies; `--apply` changes the notes and commits.

To **apply** or **discard**, run `project.py --apply <project>` or `--discard <project>` and return its output whole. To **prepare** or **revise**:

1. **Draft.** Run `project.py --draft <project> docs/PROJECT.md docs/STATE.md <every other file you will change>` and edit the copies, `<draft>/new/docs/...`. `foreign`: leave it and return it (`--trust <project>` first only if the brief says the user confirmed those notes are theirs). If it says a file changed, run `--discard <project>`, draft again and redo the items of the old draft's `list.md`.
2. **Compare** each entry with the copies and the specs it touches; skip what is already there. One that contradicts the Vision, a decision or an Agreed spec, unless the brief marks it as the user's change, goes under "Needs your call" with both versions, the old one's date and a recommended option.
3. **Write** the copies as they should stand after a plain yes: open calls as recommended, anything undecided under Open in STATE.md.
   - Changed choice: replace it everywhere in `docs/`. If its old line linked an ADR in `decisions/`, put `Superseded <date> by <new choice>.` under that ADR's title. Return any plan that still holds the old one.
   - Dropped: a `Not doing` line under Decisions, and out of Later. Delete the copy of a dropped spec.
   - Finished work: out of Now and Progress. Delete the copy of its plan (and `-code.md`). Draft its spec too, for its check results and facts worth keeping from `docs/work/<task>/`; leave that folder.
   - Over a limit: shorten lines, move a feature's decisions into its spec, then one area into `docs/notes/<area>.md`. `Not doing` lines stay; for over 7 ideas under Later, ask in the list which to drop.
   - Old layout (`decisions/`, `ideas/`, `HISTORY.md`, a Features section): write nothing new there; move an item you touch.
4. **List.** Write `<draft>/list.md`, each item opening with the words of the line it adds. Run `project.py --ready <project> "<headline>"` (no credits) and fix what it reports until it prints the final list, with any other line the save adds or takes out below yours, and a `Moved to docs/work/removed/` section naming each file a yes moves aside (a finished plan, a dropped spec). Do not write that section yourself. Below that it may print `Note warnings` (a note names a file or option that is gone, a broken `[[link]]`, a note nothing links to, an ADR without its `Superseded` line). Fix the ones this save caused and run it again. Return the rest under the list, not as items. Undo one that no entry covers. Return the list word for word, then anything else the steps say to return.

To revise, take denied items out of the copies, number only what is open and end the list with `Already approved: ...`. If nothing is open, number the approved ones instead and run `--apply` after `--ready`.

## Shapes

Leave out an empty section. The line under a title is fixed: without it no session loads the file.

`list.md`, at most 2,500 characters, one short line per item, numbered through, empty groups left out:

```markdown
Needs your call
1. <question or proposal>. Recommended: <option>, because <why>.

Decided
2. <what>. Why: <why>. You said: "<quote>"
3. Changed: was <X>, now <Y> (<why>). You said: "<quote>"

Specs
4. specs/<name>.md: Draft to Agreed

Dropped
5. <what>: <why>

For later
6. <idea>; revisit if <what>
```

`docs/PROJECT.md`, at most 6,000 characters:

```markdown
# <project>

What is true now; anything reversed is taken out.

## Vision
<who it is for, the need behind it, what success looks like, what it is not for>

## Decisions
- <what>. Why: <why>. Not: <what was rejected>. (<date>)
- Not doing <X>: <why> (<date>)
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

`docs/specs/<name>.md` says only what is true now. An Agreed spec has no open questions. A requirement keeps its number; a new one takes the next:

```markdown
# <feature>

Status: Draft

<why: the need, and who has it>

## Requirements
- R1. WHEN <X>, THEN <Y>.

## Decisions
- <a choice for this feature only>. Why: <why>. (<date>)

## Open questions
- <question>; leaning <answer>.

## Check results
- R1: passed <date>, <the test or review that showed it>
```

`Status: Agreed <date>` (YYYY-MM-DD) replaces Draft once the user has agreed. `docs/notes/<area>.md` holds one area's decision lines.
