---
name: revamp-ui
description: Complete user-centric UI revamp of an EXISTING site or app, conditioned on the user's elicited tolerance for spectacle vs simplicity. Runs a one-round interview to set numeric dials, writes a persisted DESIGN-CONTRACT, builds against floors AND ceilings, then screenshot-scores the delivered intensity back against the contract. Use this whenever the user asks to "redesign this UI", "make this look better", "revamp our landing page", "modernize this interface", says "the design feels dated / generic / like every other AI site", or wants it "more immersive" or "calmer / simpler". Reach for it for any restyle, reskin, visual overhaul, or "make it feel modern/premium/alive" of an interface that already exists, even when the user does not say the word "redesign". Not for greenfield UI from scratch (no existing code to inventory) and not for backend or non-UI work.
---

# Revamp UI

Take an interface that already exists, revamp it to the level of spectacle the user actually asked for, then prove you hit that level. The loop is closed: interview to set the dials, write them into a contract, build against its floors and ceilings, then screenshot the result and score delivered intensity against the same dials. Skip any link and it degrades into a generic restyle.

## The delta-only rule (read this first)

Encode only what a frontier model won't already do when asked to "make this look better": **ask how much** (and record the answer), and **check whether it hit the number**. Delete generic design advice (use whitespace, pick a nice font, add hover states).

## Anti-greenfield stance

Revamp is not a rewrite. The user has working code, real content, live URLs, and a brand. A redesign that drops a working component, breaks a route, or resets the brand palette to a fresh default has failed, however good the new pixels look.

## Routing to the design skills (hybrid rule)

This skill owns the loop (interview, contract, direction pick, ordered build, intensity verification), not visual craft. Route execution to installed design skills (via the Skill tool when listed), and use your own judgment where they are not:

- **frontend-design** and **impeccable** drive the look, typography, and polish in the Phase 3 variants and Phase 4 build.
- **emil-design-eng** governs the low-motion end. At motion dial <= 3, defer to its frequency matrix and restraint before adding any animation.
- **3d-ui-optimizer** (in this pack) is REQUIRED once the user opts into 3D, with **3d-web-experience** plus **r3f-best-practices** / **three-best-practices** as extra references where installed. Do not hand-roll WebGL. If 3D is opted in and 3d-ui-optimizer is unavailable, say so and drop 3D to a tasteful CSS-depth accent rather than shipping unguided Three.js.
- **adversarial-verify** is an optional closer on the finished DESIGN-CONTRACT ledger (it reads `D` rows directly, per evidence-protocol.md).

Keep the contract terse (a few hundred tokens): specific bans plus concrete alternatives, with the dial tables loaded on demand from `gates.md`.

## Phase 0 - Inventory (map what exists)

Read the codebase before touching it. Record:

- **Stack and tooling**: framework, CSS approach (Tailwind? CSS modules? styled-components?), design tokens or theme file, component library, build setup.
- **Component and page map**: enumerate the real components and pages, what each meaningful one does and whether it works. This becomes the migration map: every existing component gets an explicit revamped successor or an explicit "kept as-is".
- **What already works**: load-bearing interactions, flows, and content that survive untouched.
- **The SEO surface**: URLs, heading semantics (the `h1`/`h2` outline), meta tags, structured data. Invisible in a screenshot and easy to destroy.

Write a `D` row for the inventory summary in the target repo's evidence ledger (`.evidence/`, per evidence-protocol.md).

## Phase 1 - Interview (one round, concrete scenarios)

One round only, via `AskUserQuestion`, five questions maximum. Ask in concrete experiences, never abstract numbers ("the page feels like a quiet document" vs "the page reacts to me as I scroll"), and translate the answers into numbers internally.

**"Go ahead" grants full permission to infer.** On "go ahead", "just do it", "you pick", or similar, skip the interview and infer every dial from the repo's aesthetic, the product's domain and audience, and the stored taste profile (`~/.claude/.../taste-profile.md` or repo `.design/`, per evidence-protocol.md). State the inferred dials in the contract so the user can correct them. Do not stall a user who already delegated.

Elicit these:

- **Master dial - spectacle vs simplicity.** The anchor everything else defaults from. Offer the poles as scenes: A = "calm, instant, nothing moves, gets out of the way" through D = "immersive, the site is a show, motion and depth everywhere". Map to 1-10 internally (A~2, B~4, C~7, D~9) so `gates.md` can gate on it.
- **3D opt-in.** none (default) / a tasteful accent (a subtle depth moment) / a core 3D experience. Opt-in because of its performance, accessibility and build-complexity cost.
- **Motion and density sub-dials.** Default each to "same as the overall feel", plus divergence options (e.g. "bold layout but calm motion", "dense and information-rich" vs "airy and spacious").
- **Owner-vs-audience tension check.** Ask who the actual users are. If the owner's taste conflicts with the audience's reality (an animation-heavy brief for a screen-reader-heavy accessibility tool; a playful spectacle for an enterprise compliance dashboard), surface the conflict and record the resolution in the contract.
- **References - "1 to 2 sites you love".** If given, check `VoltAgent/awesome-design-md` or a shipped `DESIGN.md` for a pre-extracted profile first; else extract across type, color, space, motion, composition. Extract the *principles*, never clone a paid template or a named designer's signature work. Judge fit-to-brief, not similarity-to-reference.

## Phase 2 - The DESIGN-CONTRACT

Write `DESIGN-CONTRACT.md` into the target repo from `contract-template.md`. It is persisted, re-read at the top of every later phase, and user-editable (a hand-edited dial wins). On completion, update the cross-project taste profile (a background agent uses the repo's `.design/`).

The contract records:

- **Numeric dials**: master, 3D, motion, density (the internal 1-10 values from Phase 1), each as a `D` assertion row.
- **Aesthetic family** and **one signature element**: the single memorable moment this design will be known for. One, not a list.
- **LOCKED elements** (the anti-greenfield contract): brand colors, working components that stay, the information architecture, and the Phase 0 SEO surface. Later phases may restyle a locked item but not remove or restructure it.
- **Named banned slop defaults**, each with its concrete alternative (not just "avoid generic"). Ban unless the brief explicitly wants them: centered-hero + three-feature-cards + big-gradient-button template, `#6366f1`-family default indigo/violet, unmodified default system-font stacks, emoji as feature icons, evenly-spaced everything with no rhythm, the generic SaaS glassmorphism card grid. Full detector list in `gates.md`.
- **Perf budget**, looser for higher dials (motion-9 / 3D-core vs motion-2 static), but every tier still has a hard CWV ceiling. Record the LCP, CLS, INP targets for Phase 5.
- **The degradation contract**: what full, reduced-motion (`prefers-reduced-motion`), static (no-JS), and low-end-mobile users each get. A spectacle that collapses to nothing for a reduced-motion user is a broken contract.

## Phase 3 - Direction variants and checkpoints

Let the user pick a direction from real pixels before paying full build cost.

- **Parallel direction variants.** Dispatch `frontend-worker` subagents (`model: sonnet`; without that type, any subagent) to emit 2 to 3 throwaway static HTML mockups (single file each, no build step), each committing hard to a *different named axis* (e.g. "editorial-restrained" vs "kinetic-maximal" vs "brutalist-utilitarian"). State the scope out loud: refresh (reskin tokens only) vs reskin (components too) vs rebuild (layout and structure).
- **Preview checkpoint.** After the pick, restate every committed choice (direction, dials, signature element, locked list, scope) as a short markdown block and get a go-ahead.
- **Motion storyboard checkpoint** (only when motion dial >= 6). Before any animation code, describe the choreography in prose (what moves, when, triggered by what, why it earns the attention) and get approval.

## Phase 4 - Build (ordered, with floors and ceilings)

Build in strict dependency order: **tokens -> typography -> spacing -> components -> motion**. Motion is last because animating an unsettled layout means redoing it.

Load `gates.md` now and honor the floor / ceiling / allowlist row for each dial value. The gates run **both directions**:

- **Floors prevent intensity decay.** At motion >= 7 the floor is orchestrated load + scroll-triggered reveals + hover physics *at minimum*; shipping less is a miss even though nothing is broken.
- **Ceilings prevent overshoot.** At motion <= 3: no scroll animation, transitions <= 200ms, emil frequency matrix strict.
- **Library allowlist by dial.** GSAP / Lenis unlock at motion >= 6. R3F unlocks only with the 3D opt-in. Below those thresholds they are off the menu.
- **Density gates both directions** too: a dense brief must not ship airy, an airy brief must not ship cramped.

## Phase 5 - Two-layer verify

**Layer 1 - mechanical slop gates.** Deterministic checks, by reading the built code or with a repo script if one exists: contrast (WCAG AA), a hardcoded-value lint (colors and spacing come from tokens, not magic numbers), and the slop-pattern detector from `gates.md`. **Ship gate: the redesign may never have more detector findings than the original page had**, regardless of how it looks.

**Layer 2 - intensity scoring against the contract.**

- **Screenshot the delivered design** at desktop and mobile widths, with Playwright or the preview tools, following the renderer-detection ladder in `gates.md`. Without that tooling, degrade to a structured self-review (reason from the built code about delivered intensity per section) and *say so in the report* as weaker evidence. Never claim a screenshot you did not take.
- **Handle the headless-screenshot trap.** Scroll-triggered and load-orchestrated animations render blank or half-drawn in a naive capture. Settle them first: scroll programmatically, wait for load orchestration, or force end-states. A blank screenshot is a tooling artifact, not a timid design.
- **Score per section, per axis, 0 to 10, against the contract dial**, not one global average. Compute cross-section variance as its own metric: a page where every section screams at 9 is as wrong as a hero whispering at 3 when the contract said 8.
- **A miss auto-triggers the directional correction verb.** Below target -> go bolder on that section; above -> go quieter. One fix per iteration, hard cap of 5 iterations. Re-score after each.
- **Accessibility always, regardless of dial**: `prefers-reduced-motion` honored, contrast passing, keyboard navigation intact. **CWV against the contract's budget.** Accessibility is never traded for spectacle.

Optional closer: chain **adversarial-verify** on the `D` ledger so a blind verifier re-derives whether the delivered design meets each contracted dial.

## Honest scope

No external tooling is needed beyond what a session has. The skill ships no renderer, screenshot harness, or CWV measurement tool, and never claims a screenshot or a measured Core Web Vital it did not produce.
