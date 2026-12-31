---
name: dotsengine-workflow
description: "Use for any DotsEngine task (implement, review, debug, plan, check): guide as source of truth, scope discovery, the AUTO versus OWNER change policy, the no-deletion rule, smallest-slice edits, and guide checkbox and changelog upkeep. Use it even for small fixes."
---

# DotsEngine Workflow

Project goal and status: `.github/copilot-instructions.md` (already in context; do not re-read). The guide is `dotsengine_portable_engine_guide.md` (exact name, never renamed). It can lag behind the code and the code behind it: never assume a feature exists without checking.

## Procedure

1. **Read the map first.** Guide Section 0, then only the sections the task needs per [guide-map.md](./references/guide-map.md) (it supersedes the "read the entire file" order in guide Sections 0 and 18). Identify the phase (0, P, D, 1, ...) and task (`Task 0.1`, `P.2`, `D.1`). Treat the guide as a claim about the code: spot-check what you rely on with grep.
2. **Inspect before touching.** `git status`, which build files exist, banner comments, file size. Read only the needed line ranges.
3. **Check alignment.** If the request jumps ahead of the current phase, say so in one line. AUTO work continues; an OWNER-class jump waits unless the owner asked for it.
4. **Pick the smallest slice** that advances the task. Prefer a reviewable change over a rewrite.
5. **Load the matching skills:** active `desktop/` (Demucs `htdemucs_6s` 6-stem fast CPU default + `htdemucs` + optional DeFormer, player, scopes, UI, cache, DB, Windows launchers) -> `dotsengine-desktop`; active `any-instrument/` (text-queried AudioSep provider, cache, job, CLI) -> `dotsengine-any-instrument`; claims, headless tests, and owner steps -> `dotsengine-verification`; network, weight downloads, cache safety, secrets, licenses, user audio -> `dotsengine-offline-security`. Web rules do not apply inside `desktop/` or `any-instrument/`.
6. **Verify honestly, then record.** Run only allowed headless tests (`desktop/tests/`, `any-instrument/tests/`) and read-only git checks; never download weights or run real audio unprompted. Give the owner short steps for anything needing live audio/CPU/UI verification. Update the guide once at the end when applicable (guide-file.md). Keep replies as short as possible.

## Roles and the review loop

Roles, the HOLD protocol, hold review, very delicate findings and the Purger suggestion are defined in `.github/copilot-instructions.md` (Workflow policy) and apply in full. Extra details:
- HOLD marker variants: `// [HOLD H-001] reason` ... `// [/HOLD H-001]` in JS, `<!-- -->` in HTML, `/* */` in CSS. Find them with grep `[HOLD`. New holds are numbered from the highest existing `H-` in the file. A HOLD must leave the page loadable.
- The Reviewer classifies every item AUTO or OWNER; when unsure, OWNER.
- Also very delicate: the guide and code disagreeing in a way that suggests lost work, and duplicated files.

### AUTO (Implementer may do without asking)
- Bugs: wrong math, unit mixups (ms vs seconds), off-by-one, NaN or Infinity paths, missing `RMS_EPS` or Nyquist clamps, state lost across retunes, cascade stages not both handled.
- Code violating a guide Directive that can be made to comply (core purity, config passthrough, single-file rule, resume on gesture, analyser wiring per the guide's verification note, canvas hygiene).
- Missing validation, bounds, guards and the visible error messages required by guide Section 15.
- Leaks and cleanup: listeners, audio nodes on rebuild, object URLs, animation frames, worklet ports.
- Hot-path allocations (per block, per frame).
- Small behavior-preserving changes inside the function being fixed.
- Mechanical guide fixes: typos, numbering, unit consistency, broken anchors, a number that contradicts its own formula.
- Making code match the guide when the guide is clear and the code is wrong.

### OWNER (listed with a recommended option; not implemented unless the owner's current request names that exact change)
- Frame contract changes (field names, meanings, units) or core API changes (`create`, `process`, `nextFrame`, `setBandCount`, `reset`).
- A DSP algorithm or a guide default number (filter order, Q clamps, level formula, onset rule, thresholds, FFT sizes, smoothing defaults, leakage targets).
- Audio topology: what connects to `destination`, taps, the monitor path.
- Adding or removing features, UI controls, render modes, outputs, tasks or phases; starting a later phase early.
- New files, splitting files, dependencies, CDN scripts, network calls, build tooling, installs, a local AI model.
- Restructuring: rewriting a code section instead of fixing inside it, reordering sections, renaming public functions or constants used across sections.
- Semantic guide edits (directives, specs, numbers, contract) and any edit to agent or skill files.
- Anything that needs deletion.

## No deletion without authorization (every agent, every time)

Rule: `.github/copilot-instructions.md`. Authorization must be explicit, in the **current request**, and name the thing; earlier permission never carries over. Nobody stops the task to ask: comment out as a HOLD, finish the rest, report.

Needs authorization: deleting, moving or renaming files or folders; removing functions, constants, UI controls, features, tests, guide text, checkboxes or changelog rows; "cleaning up" dead code; removing a commented-out HOLD block; destructive git; replacing a build file wholesale (save the new build under the next free number, for example `dotsengine_3.html`).

Allowed without asking: rewriting lines inside the planned fix; mechanical guide fixes; creating files a plan needs. Anything that looks removable: `[REMOVAL CANDIDATE]` with path and reason.

## Customization is opt-in
Never create, edit, rename, move or delete skills, agent definitions, `copilot-instructions.md` or other instruction files unless the owner explicitly authorizes it in the current request. The guide's checkboxes and changelog are the one exception.

## Version control belongs to the owner
Do not commit, stage, branch, push or tag unless asked in the current request.

## Useful outside tools (ideas, not dependencies)
Listing a tool here is not approval to use it. Mention one in a single line when it fits the task; adopting it is an OWNER change (new dependency, file or host). Never install, download or call them, and never add them to the page.
- **FluCoMa** (Fluid Corpus Manipulation Toolkit, for Max, SuperCollider and Pure Data): audio analysis and decomposition. Fits Source Discovery: HPSS (harmonic-percussive separation, confirmed on its reference page; guide 21.3) and non-negative matrix factorization (guide 21.4). Use: a reference to compare against in the Lab file (guide 22), not a core dependency.
- **SuperCollider** (free, open source, Windows, macOS, Linux; server `scsynth`, language `sclang`): audio synthesis and algorithmic composition. Fits: an independent check of synthetic test signals (guide 22.2), or a later external host that reads the Frame or conformance export (guide 12). Desktop software; it has no role in the offline page.

## Honesty rules
- State what you inspected and what you could not. Do not claim a self-test, browser run or measurement unless the owner reported it.
- A future stems mode (separate audio files per instrument) is an OWNER feature.
- Unknown is a valid answer; mark unknowns `unknown` instead of guessing browser behavior or numbers.
- Code existing is not proof a task is done; acceptance criteria decide. The guide's numbers must follow from its formulas: recalculate before relying on them.
