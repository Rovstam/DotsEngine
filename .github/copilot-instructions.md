# DotsEngine - GitHub Copilot / VS Code Agent Instructions

Before planning or editing, read Section 0 of `dotsengine_portable_engine_guide.md` (repository root: status, precedence), then only the sections the task needs, per `.github/skills/dotsengine-workflow/references/guide-map.md`. The guide is about 25k tokens and every step of a run pays for it, so never read it whole. Owner override: the "read the entire file" lines in guide Sections 0 and 18 are superseded; only Spec review mode may read the whole guide. If the guide is not at the root, search for it; do not invent a replacement.

## Project at a glance

- DotsEngine: a portable multi-band audio analysis engine. The owner's goal: show music by splitting it automatically into parts that stand in for instruments (low = kick and bass, mid = voice, guitars, keys, high = hats and cymbals), keep each part independent, and let the owner drive anything with the result: visuals, waves, 2D or 3D scenes, or any output that can become video. The browser renderer is only the first output. It must run offline and be portable to other hosts later.
- Builds: the Cast build (Source Discovery, current direction) is `dotsengine_2.html` plus `dotsengine-engine.js` (pure core) and `dotsengine-app.js` (browser adapter), an owner-authorized exception to Directive 1 (guide revision note 5.1). Check with a file listing whether `dotsengine_2.html` exists before assuming it does. The Band build `dotsengine.html` is a single file, kept unchanged as the fallback. The Lab file `dotsengine_lab.html` is the other exception (guide revision note 18.1). No build step, no npm, no server. The portable core is plain host-independent JavaScript (Directive 4).
- Network AI is out of scope (no Gemini, nothing online). A future, LOW-priority option is AI that runs locally on the owner's machine; it is never required. The engine runs with zero network access. The only external loads allowed are the CDN assets the guide names (Tailwind, Inter font), and the page must stay usable if they fail.
- Status lives in the guide: roadmap checkboxes (Section 6) and changelog (Section 17). The code can be ahead of the guide: inspect before editing.
- There are no scripts, tests or linters. Verification is the owner opening the HTML in a browser and running the built-in self-test (guide Section 14).

## Working rules

- Inspect the actual code and `git status` before changing anything. Preserve user work. No destructive commands.
- Current priority is Phase D (guide Section 6). Tasks P.2 to P.6 and Phase 1 are frozen until the owner decides (guide Section 23). Do not start a later phase early unless the owner asks. Phase D reads: guide Sections 19 to 23, Directive 14 and revision note 18.1.
- Small, cohesive changes. Plan briefly, implement, report. No broad rewrites unless a finding needs one and it is not an OWNER change.
- Verify every factual claim about code by inspecting it. Never claim a feature, test, self-test result or browser run succeeded unless it was actually verified.
- Honest framing: the output approximates instruments, it does not isolate them. Never describe it as true instrument separation.
- Keep the portable core pure (Directives 4 and 12). Host code (Web Audio, Canvas, DOM) lives in adapters and reads only Frames.
- No new external `.js` or `.css` files and no new external script or style loads beyond the exceptions above (Directive 1).
- Never put secrets, API keys or machine-specific absolute paths in files. User audio is never uploaded anywhere.

## Workflow policy (owner rule, highest priority)

The loop is Reviewer -> Implementer -> Reviewer -> ... The owner is not asked in between.

- **The Reviewer plans.** It reads, finds, proves and writes the plan (`P-` steps, `R-` findings), classifying each AUTO or OWNER. It never edits and never runs anything.
- **The Implementer implements only what a Reviewer plan lists**, or an exact small change the owner names in the current request. It adds nothing on its own judgment, not even obvious improvements; those become NEW items.
- **New or unexpected things go back to the Reviewer.** If the thing can be disabled safely, comment it out as a HOLD block (`// [HOLD H-001] reason` ... `// [/HOLD H-001]`); otherwise leave it untouched and record a NEW item. Finish the unaffected plan steps, then hand the holds back. The Reviewer decides: restore, keep disabled, fix, or removal candidate. After 3 rounds on the same item, it goes in the owner report.
- **Very delicate findings** (secrets or personal data, any network call or data sent anywhere, suspicious or unexplained code, corrupted or conflicting files or git state, signs of lost work, anything needing a destructive command): leave that area untouched and say `Suggest running the Purger agent: <one-line reason>`.
- **AUTO items** (Implementer may do them without asking): bugs, unit and formula mistakes, missing guards and Section 15 messages, leaks, hot-path allocations, Directive violations, mechanical guide fixes. **OWNER items** need the owner first (contract or core API changes, DSP algorithm or default numbers, audio topology, new features, files or dependencies, restructuring, semantic guide edits, any removal): they go in the report with a recommended option and nobody stops to ask. A direct owner request naming an OWNER change in the current message authorizes exactly that change. Full lists: skill `dotsengine-workflow`.
- **Deletion needs the owner's authorization in the current request, every time.** Nobody deletes, moves or renames files, functions, features, constants, UI controls, tests, guide text, checkboxes or changelog rows on their own judgment. Comment out as a HOLD instead and list it as `[REMOVAL CANDIDATE]`. Removing a commented-out block also needs the owner. Rewriting lines inside a planned fix is allowed.

## Token and scope policy (owner rule)

- **Run nothing on your own.** No browser, servers, scripts, installs or builds. Read-only `git status` and `git diff --stat` are fine. The owner opens the file and runs the self-test. The Purger alone may run the read-only commands listed in its definition.
- **Never install anything or add a dependency or CDN script on your own.** If something seems needed, report one line: what, why, exact version, source.
- **No extra features.** New features, controls, render modes and effects are OWNER changes. Mention a useful idea in one line. Outside tools worth mentioning (FluCoMa, SuperCollider) are listed in `dotsengine-workflow`, "Useful outside tools".
- **Read once.** This file is already in your context: never read it again. If the guide, a skill or a code range was already read in this chat (including by the previous agent before a handoff), do not read it again; read only what is new or edited since. Load `dotsengine-workflow` plus only the skills the task touches.
- Navigate large files by their banner comments (`// ===== N. NAME =====`): grep the banners, then read only the needed line range. Do not re-read files you just edited. Do not view images.
- **Replies: as short as possible.** Direct and plain. No recaps, filler or emojis. List only what changed, what the owner should try, and real risks.

## Validation and guide upkeep

- The strongest claim without owner results is `implemented, not run`. Never write "fixed", "works", "passes" or "optimized" on your own authority. Give the owner short numbered browser steps with the expected result and what a failure looks like (skill `dotsengine-verification`).
- Code is the source of truth for what exists, the guide for what was decided. Report disagreements; fix code toward the guide when the guide is right; fix mechanical guide errors directly; semantic guide changes are OWNER changes. When your change alters a rule or number, grep the guide for the changed names and values and fix the lines it made false, in the same change.
- At the end of each meaningful task update the guide once (tick only owner-confirmed checkboxes, append one changelog row, record owner decisions as `Owner decision`): `dotsengine-workflow/references/guide-file.md`.
