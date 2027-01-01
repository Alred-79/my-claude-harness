# Spec: long answers go to a private page

Status: Draft. Built under hands off from the owner's ask; they have not read this spec (2027-01-01). Choices marked `assumed` were made at build time.

## What the owner asked

"another rule to not bloat the main chat. anything long or verbose, to be in concise, beautiful, interactive artififacts with clickable launchable links and timestamped and versioned". Also "i want main chat to be concise just input and output, all the background stuff is abstracted", "i want as little permission prompts as possible", and on scope "just main chats".

## Requirements

- R1. The rule is in the main chat rules only. When the main chat is about to show the user something long, it has one cheap worker (`general-purpose`, Sonnet, `Apps:`) make the page, and replies with the short answer and the link. Report instructions for orchestrators, workers and reviewers do not change, and no subagent makes a page on its own or for a report to its parent. No page for background results nobody asked to see. A private page is not "publishing", so it needs no yes. It is never shared.
- R2. Long means (`assumed`) over about 15 lines, a table over 8 rows, or a full report, audit, plan, comparison or list of findings. These stay in the chat: the answer itself, what needs the user, the wrap-up, `/save` lists, permission questions, anything the user asked to see in chat and `/quick` answers.
- R3. A script turns Markdown into one page from a fixed template. It takes a file, or the agent id of a stored report, so the main chat does not resend the long text (`assumed`). HTML in the content is escaped.
- R4. One page per topic. A second run on a topic gives the same page as version 2. The page shows when it was made and last updated, with time zone, its version number and what changed in each version, newest first. Republishing goes to the same link.
- R5. The answer comes first, then sections that open and close. Tables over 8 rows can be filtered and sorted. Light and dark, readable on a phone. Sections start open (`assumed`, the artifact guide asks that text be visible on load).
- R6. Web links and section links are real links. A local file path is shown as text with a copy button, never as a link (`assumed`: the artifact guide says non-web links fail for many viewers; not tried on a live page).
- R7. Best effort, not a guarantee: emails and token-like secrets are removed from the page. A secret has a known shape (key prefixes, URL passwords, auth headers, private key blocks), or it follows a secret sounding name and `=`, `:`, `=>` or a table cell border. A literal that code falls back to beside such a name, `--token X` style flags and the password in `curl -u` go too. After `:` or a cell border, a bare word of only letters, a web address and a file path stay, and a bare number stays after any mark, so that prose stays readable. A plain `auth` does not count before `:` or a cell border unless a quote closes it (`"auth": "X"`, spaced colon too), because it heads too many ordinary lines (2027-01-01, review). A longer name such as `auth_key`, `authCode`, `auth_header` or `authPass` does count. A name ending in `_pass` also names a step or a count, so its unquoted value must look like a secret and not a call or a ratio. A number followed by a next `name=` argument or a rate unit stays. To keep ordinary text (`assumed`, 2027-01-01, second review), `pass:` after another word, a `.type` or `.kind` fallback and a backtick after `or` are left alone. Our own requirement, because the page is uploaded (`assumed`). One broad rule since 2027-01-01, because a pattern per form kept missing new forms.
- R8. Without the artifact tools the worker gives the local HTML file and its path.
- R9. The start context of every chat and agent stays under its limit by its own test.

## Done

A test per requirement with its number in the name (`test_r3_...`). R1, R2 and R8 are also checked by fresh agents following the rule. One real page is published privately, republished as version 2 at the same link and looked at in light, dark and phone width.

## Check results

At `a75d755`, except R7. The full suite was not run here (`assumed`), it runs once at landing on the combined work. `test_page` 38, `test_wrapup` 12, `test_installer` 68 and `test_orchestrator` 43 passed.

- R1: passed 2027-01-01, `test_r1_*`, and a dry run of a fresh Sonnet as main chat with an 11 finding report, which started one `Apps: page` worker and replied with the two blockers and the link.
- R2: passed 2027-01-01, `test_r2_*`, and a dry run with a three line report, which made no page.
- R3: passed 2027-01-01, `test_r3_*`.
- R4: passed 2027-01-01, `test_r4_*`, and the sample page republished at the same link as version 4.
- R5: passed 2027-01-01, `test_r5_*`, and a browser check in light, dark and at 400px. Copy buttons rechecked at desktop width and 400px.
- R6: passed 2027-01-01, `test_r6_*`, and a labelled local link in the browser. Web links are covered by the test only, the sample page has none.
- R7: best effort. `test_r7_*` passes on 2027-01-01 (`test_page` 47, `test_wrapup` 12). A review of `4fae1ad` found five faults, and a review of `4fae1ad..8dc680a` then found that the fix let longer `auth` names through and removed ordinary text. Both are fixed with tests. The second fix has not been reviewed. Known to still get through, with a made up password `X`:
  - no mark after the name: `password is X`, `password X`, `--pwd X`, a flag value of only letters, `mysql -pX`, `password - X`, `password → X`, `password string = "X"`, `env.password.set("X")`
  - other forms: `auth: X` and `BASIC_AUTH: X`, `Cookie:` values, `== "X"`, `"""X"""`, `Authorization=Bearer X` with a short value, a secret in a web address after a name and `:`
  - words between the name and the mark: `password hash: X`, `password (prod): X`
  - kept on purpose: a letters only word after `:` or a cell border, a bare number, and `$X` or `<X>` read as placeholders
  - the value away from its name: a table column headed `password`, HTML cells, the next line, a YAML block, `{...}`, a numbered value like `password: 1. X`
  - the cost of keeping ordinary text: after a `_pass` name an unquoted value of only letters, dots and underscores or with a `(` in it, `word pass: "X"`, `secret.type || "X"`, a backtick literal after `or`
  - only the first part is hidden: unquoted words with spaces or a comma, later call arguments, a list over several lines
  - a secret named inside a call that follows another secret name: `token = check(secret = "X")`
- R8: passed 2027-01-01, `test_r8_*`. No fresh agent check of it is on record.
- R9: passed 2027-01-01, `test_installer`. The main chat rules are 9,967 characters of 10,000.
