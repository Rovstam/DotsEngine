# DotsEngine - GitHub Copilot / VS Code Agent Instructions

Before planning or editing code, read Section 0 of `dotsengine_portable_engine_guide.md` at the repository root (status and precedence of conflicting text), then only the sections the task needs, as listed in `.github/skills/dotsengine-workflow/references/guide-map.md`. Do not read the whole guide: the guide is about 25k tokens and every step of a run pays for it. Owner override: the "read the entire file" lines in guide Section 0 and Section 18 are superseded by this paragraph (only Spec review mode may read the whole guide). If the guide is not in the workspace root, search for it instead of inventing a replacement.

## Project at a glance

- DotsEngine: a portable multi-band audio analysis engine. The owner's goal: show music by splitting it automatically into frequency bands that stand in for instruments (low = kick and bass, mid = voice, guitars, keys, high = hats and cymbals), keep each separated part independent, and let the owner take whatever the separation produces and drive anything with it: visuals, waves, 2D or 3D scenes, or any output that can become video. The browser renderer is only the first output. It must run offline and be portable to other hosts later.
- First host: one standalone file, `dotsengine.html` (HTML, inline CSS and JS, Web Audio, Canvas 2D). No build step, no npm, no server. The portable core is plain host-independent JavaScript in the CORE section (guide Directive 4).
- Network AI is out of scope (no Gemini, nothing online). A future, LOW-priority option is AI that runs locally on the owner's machine; it is never required. The engine runs with zero network access. The only allowed external loads are the CDN assets named in the guide (Tailwind, Inter font), and the page must stay usable if they fail.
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

## Workflow policy (owner rule, highest priority)

The loop is Reviewer -> Implementer -> Reviewer -> ... The owner is not asked in between.

- **The Reviewer plans.** It reads, finds, proves and writes the plan (`P-` steps and `R-` findings), classifying each AUTO or OWNER. It never edits and never runs anything.
- **The Implementer implements only what a Reviewer plan lists**, or an exact small change the owner names in the current request. It adds nothing on its own judgment, not even obvious improvements; those become NEW items.
- **New or unexpected things go back to the Reviewer.** The Implementer does not decide them. If the thing can be disabled safely, it comments it out as a HOLD block (`// [HOLD H-001] reason` ... `// [/HOLD H-001]`); otherwise it leaves it untouched and records a NEW item. It finishes the unaffected plan steps, then hands the holds back. The Reviewer investigates (restore, keep disabled, fix, or removal candidate), plans the next step, and the Implementer runs again. After 3 rounds on the same item, it goes in the owner report.
- **Very delicate findings** (secrets or personal data, any network call or data sent anywhere, suspicious or unexplained code, corrupted or conflicting files or git state, signs of lost work, anything needing a destructive command): leave that area untouched and say `Suggest running the Purger agent: <one-line reason>`.
- **AUTO items** are planned work the Implementer may implement without asking: bugs, unit and formula mistakes versus the guide, missing guards and the Section 15 messages, leaks, per-frame allocations, Directive violations, mechanical guide fixes. **OWNER items** need the owner first: Frame contract or core API changes, DSP algorithm or default-number changes, audio topology, new features or render modes, new files or dependencies, restructuring, semantic guide edits, any removal. They are listed in the report with a recommended option; nobody stops to ask. A direct owner request for an OWNER change in the current message authorizes exactly that change.
- **Deletion needs the owner's authorization in the current request, every time.** Nobody deletes, moves or renames files, functions, features, constants, UI controls, tests, guide text, checkboxes or changelog rows on their own judgment. Comment out as a HOLD instead, and list it as `[REMOVAL CANDIDATE]`. Removing a commented-out block also needs the owner. Rewriting lines inside a planned fix is allowed.

## Token and scope policy (owner rule)

- **Run nothing on your own.** No browser, servers, scripts, installs or builds. Read-only `git status` and `git diff --stat` are fine. The owner opens the file and runs the self-test. The Purger is the one exception: it may run the read-only observation commands listed in its definition (no builds, no servers, no writes).
- **Never install anything and never add a dependency or a CDN script on your own.** If something seems needed, report one line: what, why, exact version, and the source.
- **No extra features.** New features, controls, render modes and effects are OWNER changes. Mention a useful idea in one line.
- **Read once.** This file is already in your context: never read it again. If the guide, a skill or a code range was already read earlier in this chat (including by the previous agent before a handoff), do not read it again; read only what is new or was edited since. Load `dotsengine-workflow` plus only the skills the task touches, not all of them.
- **Changelog and decision log are append-only reads.** Never read Section 17 or Section 23 of the guide whole: grep for the item you need. For the end-of-task update, read only the table header and the last 3 rows of Section 17.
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
