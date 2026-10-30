# DotsEngine - GitHub Copilot / VS Code Agent Instructions

Before planning or editing code, read `dotsengine_portable_engine_guide.md` at the repository root (goals, architecture, directives, roadmap, changelog). If it is not in the workspace root, search for it instead of inventing a replacement. Its Section 0 sets the reading order and the precedence of conflicting text.

## Project at a glance

- DotsEngine: a portable multi-band audio analysis engine. The owner's goal: show music by splitting it automatically into frequency bands that stand in for instruments (low = kick and bass, mid = voice, guitars, keys, high = hats and cymbals), draw each band as its own part, let the parts blend into one picture, and let the owner manipulate each part at will. It must run offline and be portable to other hosts later.
- First host: one standalone file, `dotsengine.html` (HTML, inline CSS and JS, Web Audio, Canvas 2D). No build step, no npm, no server. The portable core is plain host-independent JavaScript in the CORE section (guide Directive 4).
- Out of scope: Gemini or any network AI. The engine runs with zero network access. The only allowed external loads are the CDN assets named in the guide (Tailwind, Inter font), and the page must stay usable if they fail.
- Status lives in the guide: roadmap checkboxes (Section 6) and the changelog (Section 17). The code can be ahead of the guide: inspect before editing.
- There are no scripts, tests or linters. Verification is the owner opening the HTML in a browser and running the built-in self-test (guide Section 14).

## Working rules

- Inspect the actual code and `git status` before changing anything. Preserve user work. No destructive commands.
- Follow the guide's phases in order: Phase 0, then Phase P, then Phase 1 and later. Do not start a later phase early unless the owner asks.
- Make small, cohesive changes. Plan briefly, implement, report. No broad rewrites unless a finding needs one and it is not an OWNER change (see below).
- Verify every factual claim about code by inspecting it. Never claim a feature, test, self-test result or browser run succeeded unless it was actually verified.
- Honest framing: frequency bands approximate instruments, they do not isolate them. Never describe the output as true instrument separation.
- Keep the portable core pure (guide Directive 4 and 12). Host code (Web Audio, Canvas, DOM) lives in adapters and reads only Frames.
- Single file: no external `.js` or `.css` files and no new external script or style loads (guide Directive 1).
- Never put secrets, API keys or machine-specific absolute paths in files. User audio is never uploaded anywhere.

## Autonomy policy (owner rule, highest priority)

The Reviewer finds problems, the Implementer fixes them, and nobody stops to ask in between. Asking again is wasted time.

- **AUTO changes: do them without asking.** Bug fixes, formula or unit mistakes versus the guide, missing guards and validation, missing error messages from guide Section 15, leaks (listeners, audio nodes, object URLs), per-frame allocations in hot paths, violations of a guide Directive, small refactors inside a function that keep behavior, comments, and mechanical guide fixes (typos, numbering, unit consistency, broken links).
- **OWNER changes: do not do them and do not interrupt the task.** Finish all AUTO work, then list each OWNER item in the final report with the decision needed and a recommended option. OWNER changes are defined in skill `dotsengine-workflow`. A direct owner request for such a change in the current request authorizes exactly that change.
- **Deletion needs the owner's authorization in the current request, every time.** Never delete, move or rename files, functions, features, constants, UI controls, tests, guide text, checkboxes or changelog rows on your own judgment, even when removal is clearly best. Do not stop to ask: leave it, tag it `[REMOVAL CANDIDATE]` with path and reason in the report, and continue with everything else. Rewriting lines inside code you are fixing is allowed.

## Token and scope policy (owner rule)

- **Run nothing on your own.** No browser, servers, scripts, installs or builds. Read-only `git status` and `git diff --stat` are fine. The owner opens the file and runs the self-test.
- **Never install anything and never add a dependency or a CDN script on your own.** If something seems needed, report one line: what, why, exact version, and the source.
- **No extra features.** New features, controls, render modes and effects are OWNER changes. Mention a useful idea in one line.
- Navigate the big single file by its banner comments (`// ===== N. NAME =====`): grep the banners, then read only the needed line range. Do not re-read files you just edited. Do not view images.
- **Replies: as short as possible.** Direct and plain. No recaps, no filler, no emojis. List only what changed, what the owner should try, and real risks.

## Validation

- The strongest claim without owner results is `implemented, not run`. Do not write "fixed", "works", "passes" or "optimized" on your own authority (see skill `dotsengine-verification`).
- Give the owner short numbered browser steps with the expected result and what a failure looks like.

## Keep the guide and the code true to each other

- The code is the source of truth for what exists. The guide is the source of truth for what was decided. When they disagree, report it; fix the code toward the guide when the guide is right, and fix mechanical guide errors directly. Semantic guide changes (numbers, behavior, contract) are OWNER changes.
- When your change alters a rule or number, grep the guide for the changed names and values and update the lines your change made false, in the same change.
- Owner decisions ("this is intended", "keep it", "change it to") are recorded in the changelog row labelled `Owner decision`.

## Progress bookkeeping

At the end of each meaningful task, update the guide once: tick only checkboxes the owner confirmed (otherwise leave them and note `awaiting owner test`), and append one changelog row (Section 17). Never reword earlier changelog rows. Details: `dotsengine-workflow/references/guide-file.md`.
