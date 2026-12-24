# Live memory build tests

Test cases for the build of [live memory](../specs/live-memory.md). All assumed (2026-12-24).

- A fold from a linked feature branch worktree is refused and main keeps the decision loaded.
- Also a worktree on a branch older than a fold.
- An answer typed after another message applies nothing. So does a list shown in two parts.
- List, `drop 6`, `yes` with no chat text between is refused.
- Typed words that disagree with the brief are refused.
- The curator reads a refused answer, and the rest of a mixed one without recording twice.
- A curator run after apply handled an answer skips that id. One before apply finishes records nothing twice.
- `/compact yes` with a blocking item leaves it open.
