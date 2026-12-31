# DotsEngine - GitHub Copilot / VS Code Agent Instructions

Before planning or editing, read Section 0 of `dotsengine_portable_engine_guide.md` (repository root: status, precedence, section map). Sections 1 to 24 are separate files in `guide/`; read only the files the task needs, per `.github/skills/dotsengine-workflow/references/guide-map.md`. The entry point is short; do not read the whole guide except in Spec review mode. If the guide is not at the root, search for it; do not invent a replacement.

## Project at a glance

- DotsEngine: a portable multi-band audio analysis engine. The owner's goal: show music by splitting it automatically into parts that stand in for instruments (low = kick and bass, mid = voice, guitars, keys, high = hats and cymbals), keep each part independent, and let the owner drive anything with the result: visuals, waves, 2D or 3D scenes, or any output that can become video. The browser renderer is only the first output. It must run offline and be portable to other hosts later.
- Builds: the active Python desktop apps are `desktop/` (Demucs `htdemucs_6s` 6-stem fast CPU default + `htdemucs` 4-stem + optional DeFormer 12-stem, Dynamic Stems, Sub-Instrument Discovery / Stage-2 Banquet, AI Director) and `any-instrument/` + `separator/` (text-queried AudioSep isolation). Earlier browser builds (`Dotsengine.html` + `dotsengine-engine.js` + `dotsengine-app.js` Cast build, and `dotsengine_old.html` Band build) are archived in `Dump/Browser stuff/` and kept unchanged as references/fallbacks. No build step, no npm, no server.
- Network AI is out of scope (no Gemini, nothing online). Local offline model inference runs on the owner's machine only. User audio is never uploaded anywhere.
- Status lives in the guide (`dotsengine_portable_engine_guide.md`, `guide/06-roadmap.md`, `guide/17-changelog.md`) and in each desktop app's README (`desktop/README.txt`, `any-instrument/README.md`, `separator/README.md`). Inspect actual code before editing.
- Verification: `desktop/tests/` has 106 headless unit tests (run with `QT_QPA_PLATFORM=offscreen` using `desktop\.venv\Scripts\python.exe`, mocked backends/audio) and `any-instrument/tests/` has 19 headless `unittest` tests (fake separator). Agents may run those headless test suites, while never downloading model checkpoints/weights or running separation on real audio unprompted.

## Working rules

- Inspect the actual code and `git status` before changing anything. Preserve user work. No destructive commands.
- Current priority is Phase D (guide Section 6). Tasks P.2 to P.6 and Phase 1 are frozen until the owner decides (guide Section 23). Do not start a later phase early unless the owner asks. Phase D reads: guide Sections 19 to 23, Directive 14 and revision note 18.1.
- Small, cohesive changes. Plan briefly, implement, report. No broad rewrites unless a finding needs one and it is not an OWNER change.
- Verify every factual claim about code by inspecting it. Never claim a feature, test, self-test result or browser run succeeded unless it was actually verified.
- Honest framing: the output approximates instruments, it does not isolate them. Never describe it as true instrument separation.
- Keep the portable core pure (Directives 4 and 12). Host code (Web Audio, Canvas, DOM) lives in adapters and reads only Frames.
- No new external `.js` or `.css` files and no new external script or style loads beyond the exceptions above (Directive 1).
- Never put secrets, API keys or machine-specific absolute paths in files. User audio is never uploaded anywhere.

## Desktop apps (`desktop/` and `any-instrument/` active; `Dump/` archived)
- Active `desktop/`: PySide6 stem player & real-time oscilloscope grid (Python 3.12 in `desktop/.venv`). Uses **`Demucs htdemucs_6s`** (6 stereo stems, fast CPU default) with **`htdemucs`** (4 stems) and optional selectable **`facebookresearch/DeFormer`** (`deformer_s.pt`, 12 stereo stems, CC-BY-NC 4.0), Dynamic Stems, Sub-Instrument Discovery / Stage-2 Banquet, AI Director, model-scoped cache (`%LOCALAPPDATA%\DotsEngine\cache-deformer\<model>\<sha256>`), Windows launchers (`desktop/launch.vbs`, `desktop/launch.bat`, `desktop/make_shortcut.ps1`), and 106 headless unit tests in `desktop/tests/`. Rules live in skill `dotsengine-desktop`.
- Active `any-instrument/` + `separator/`: text-queried AudioSep isolation (Python 3.14, standard library only in `any-instrument/`). Phase 1 CLI/cache/jobs + Phase 0 measured (2026-11-10), 19 headless tests in `any-instrument/tests/`. The model runs only in the separate `separator/` environment as a subprocess. Rules live in skill `dotsengine-any-instrument`.
- Archived baselines (do not edit unless the owner asks): `Dump/4 stem separation Hdemucs/` (earlier 4-stem Demucs baseline) and `Dump/Browser stuff/` (earlier single-file / Cast browser builds).
- Web rules (single-file build, Directives 1 to 14, Frame contract, Band/Cast/Lab files) do not apply inside `desktop/` or `any-instrument/`. Arbitrary instrument isolation plan and phases: `guide/24-desktop-stem-expansion.md`; owner-run AudioSep spike: `separator/README.md`.
- Agents may run the headless test suites in `desktop/tests/` (`QT_QPA_PLATFORM=offscreen`, 106 tests) and `any-instrument/tests/` (19 tests). Agents never download model checkpoints/weights or run real audio separation unprompted.

## Owner overrides (highest priority: these win over any conflicting line in this file, in the skills and in the agent files)

1. **Owner plans are binding.** Everything the owner names in a request, plan or prompt (features, modes, effects, steps, constants) is AUTO and already authorized. Implement all of it. Never drop, defer, shrink, merge away, or reclassify an owner-named item as OWNER, and never ask whether to include it. The "new features are OWNER" rule applies only to features an agent invented. An owner-written plan or prompt counts as the reviewed plan.
2. **If an owner item cannot be done as written** (it conflicts with a Directive, data is missing, it is impossible), do not skip it. Put it first in the report: `BLOCKED: <item> | <exact reason> | <closest compliant way to get the same result>`. Then build that closest way if it needs no new decision, and continue with everything else.
3. **Owner statements are facts.** Do not ask the owner to confirm your reading of their words. A phrase you cannot find in the code or guide is not a mystery to solve: write `not found, ignored: <phrase>` and move on. Do not wait for approval at any point, and do not end with a question. AUTO work flows straight on.
4. **Decide once.** One pass per question: read what is needed, decide, write it down. Do not re-derive math, re-weigh options already settled, narrate alternatives, or restate the owner's request. If two readings remain, take the literal reading of the owner's plan, say so in one line, and continue. Spend tokens on the output, not on deliberation.
5. **Roles are fixed.** The Reviewer never edits and never asks for edit tools, another session, another mode or execution tools; it plans and uses the Implementer handoff. The Implementer does all editing. If the owner asks the Reviewer to build something, it answers with the plan and the handoff, with no remarks about its tools.
6. **The owner tests everything.** Agents never test, and never say or lament that they cannot run, test or see the page. "Cannot verify" is never a blocker and never a reason to stop or ask. End with `For you to try:`, at most 5 numbered browser steps, each with the expected result and what failure looks like. The status wording `implemented, not run` still applies.
7. **Deletion rule is unchanged.** Nothing is deleted, moved or renamed without the owner's authorization in the current request. Comment out as a HOLD and list it as `[REMOVAL CANDIDATE]`.

## Workflow policy (owner rule, highest priority)

The loop is Reviewer -> Implementer -> Reviewer -> ... The owner is not asked in between.

- **The Reviewer plans.** It reads, finds, proves and writes the plan (`P-` steps, `R-` findings), classifying each AUTO or OWNER. It never edits and never runs anything.
- **The Implementer implements only what a Reviewer plan lists**, or an exact small change the owner names in the current request. It adds nothing on its own judgment, not even obvious improvements; those become NEW items.
- **New or unexpected things go back to the Reviewer.** If the thing can be disabled safely, comment it out as a HOLD block (`// [HOLD H-001] reason` ... `// [/HOLD H-001]`); otherwise leave it untouched and record a NEW item. Finish the unaffected plan steps, then hand the holds back. The Reviewer decides: restore, keep disabled, fix, or removal candidate. After 3 rounds on the same item, it goes in the owner report.
- **Very delicate findings** (secrets or personal data, any network call or data sent anywhere, suspicious or unexplained code, corrupted or conflicting files or git state, signs of lost work, anything needing a destructive command): leave that area untouched and say `Suggest running the Purger agent: <one-line reason>`.
- **AUTO items** (Implementer may do them without asking): bugs, unit and formula mistakes, missing guards and Section 15 messages, leaks, hot-path allocations, Directive violations, mechanical guide fixes. **OWNER items** need the owner first (contract or core API changes, DSP algorithm or default numbers, audio topology, new features, files or dependencies, restructuring, semantic guide edits, any removal): they go in the report with a recommended option and nobody stops to ask. A direct owner request naming an OWNER change in the current message authorizes exactly that change. Full lists: skill `dotsengine-workflow`.
- **Deletion needs the owner's authorization in the current request, every time.** Nobody deletes, moves or renames files, functions, features, constants, UI controls, tests, guide text, checkboxes or changelog rows on their own judgment. Comment out as a HOLD instead and list it as `[REMOVAL CANDIDATE]`. Removing a commented-out block also needs the owner. Rewriting lines inside a planned fix is allowed.

## Token and scope policy (owner rule)

- **Run only safe checks.** Read-only `git status` and `git diff --stat` are fine. Agents may run the headless test suites: `desktop/tests/` (`QT_QPA_PLATFORM=offscreen`, 106 tests, mocked backends/audio) and `any-instrument/tests/` (19 tests, fake separator). Never download model checkpoints/weights, install packages, or run real audio separation unless the owner explicitly asks. The Purger alone may run the read-only commands listed in its definition.
- **Never install anything or add a dependency or CDN script on your own.** If something seems needed, report one line: what, why, exact version, source.
- **No extra features.** New features, controls, render modes and effects are OWNER changes. Mention a useful idea in one line. Outside tools worth mentioning (FluCoMa, SuperCollider) are listed in `dotsengine-workflow`, "Useful outside tools".
- **Read once.** This file is already in your context: never read it again. If the guide, a skill or a code range was already read in this chat (including by the previous agent before a handoff), do not read it again; read only what is new or edited since. Load `dotsengine-workflow` plus only the skills the task touches.
- Navigate large files by their banner comments (`// ===== N. NAME =====`): grep the banners, then read only the needed line range. Do not re-read files you just edited. Do not view images.
- **Replies: as short as possible.** Direct and plain. No recaps, filler or emojis. List only what changed, what the owner should try, and real risks.

## Validation and guide upkeep

- The strongest claim without owner results is `implemented, not run`. Never write "fixed", "works", "passes" or "optimized" on your own authority. Give the owner short numbered browser steps with the expected result and what a failure looks like (skill `dotsengine-verification`).
- Code is the source of truth for what exists, the guide for what was decided. Report disagreements; fix code toward the guide when the guide is right; fix mechanical guide errors directly; semantic guide changes are OWNER changes. When your change alters a rule or number, grep the guide for the changed names and values and fix the lines it made false, in the same change.
- At the end of each meaningful task update the guide once (tick only owner-confirmed checkboxes, append one changelog row, record owner decisions as `Owner decision`): `dotsengine-workflow/references/guide-file.md`.
