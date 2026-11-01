---
name: dotsengine-workflow
description: "Use for any DotsEngine task: implementing, reviewing, debugging, planning or checking the portable audio engine and its browser app dotsengine.html. Covers the guide as the source of truth, scope discovery, the AUTO versus OWNER change policy (what agents fix without asking and what they must not do), the no-deletion rule, smallest-slice edits, navigating the single file, and when and how to update the guide's checkboxes and changelog. Use it even for small fixes."
---

# DotsEngine Workflow

The project goal and status are in `.github/copilot-instructions.md` (Project at a glance). The guide is `dotsengine_portable_engine_guide.md` (exact name, never renamed). Never assume a feature exists without checking it: the guide can lag behind the code and the code can lag behind the guide.

## Procedure

1. **Read the map first.** `.github/copilot-instructions.md` is already in context (do not re-read it). Read the guide's Section 0 (status, precedence), then only the sections the task needs, per [guide-map.md](./references/guide-map.md); that map supersedes the "read the entire file" reading order in guide Sections 0 and 18. Identify the phase (0, P, 1, 2, ...) and the task (`Task 0.1`, `P.2`, ...) the request belongs to. Treat the guide as a claim about the code: spot-check what you rely on with grep.
2. **Inspect before touching.** `git status`, whether `dotsengine.html` exists, its banner comments (`// ===== N. NAME =====`, guide Section 16), file size. Read only the needed line ranges.
3. **Check alignment.** If the request jumps ahead (a later phase while Phase 0 or P is unproven), say so in one line. AUTO work continues; an OWNER-class jump waits for the owner unless the owner asked for it.
4. **Pick the smallest slice** that advances the task. Prefer a reviewable change over a rewrite.
5. **Use the matching skills:** core, DSP, Frame, mapping -> `dotsengine-core-architecture`; adapters, renderers, exports, new hosts -> `dotsengine-host-boundary`; Web Audio, worklet, Canvas, UI -> `dotsengine-audio-practices`; reviewing -> `dotsengine-review-checklists`; claims and owner steps -> `dotsengine-verification`; network, secrets, licenses, user audio -> `dotsengine-offline-security`.
6. **Hand off, then record.** Run nothing; give the owner browser steps (see `dotsengine-verification`). Update the guide once at the end per [guide-file.md](./references/guide-file.md). Keep replies as short as possible.

## Roles and the review loop

Reviewer -> Implementer -> Reviewer, with no stop to ask the owner in between. The roles, the HOLD protocol, hold review, very delicate findings and the Purger suggestion are defined in `.github/copilot-instructions.md` (Workflow policy) and apply in full. Details not repeated there:
- HOLD marker variants: `// [HOLD H-001] reason` ... `// [/HOLD H-001]` in JS, `<!-- -->` in HTML, `/* */` in CSS. Find them with grep `[HOLD`. The Implementer numbers new holds from the highest existing `H-` in the file. A HOLD must leave the page loadable.
- The Reviewer classifies every item AUTO or OWNER; when unsure, OWNER.
- Very delicate findings also include the guide and the code disagreeing in a way that suggests lost work, and duplicated files.

### AUTO versus OWNER
**AUTO (planned work the Implementer may do without asking):**
- Bugs: wrong math, unit mixups (ms vs seconds), off-by-one, NaN or Infinity paths, missing `RMS_EPS` or Nyquist clamps, state not kept across retunes, cascade stages not both handled.
- Code that violates a guide Directive and can be made to comply (core purity, config passthrough, single file, resume on gesture, analyser wiring per the guide's verification note, canvas hygiene).
- Missing validation, bounds, guards and the visible error messages required by guide Section 15.
- Leaks and cleanup: listeners, audio nodes on rebuild, object URLs, animation frames, worklet ports.
- Hot-path allocations (per block, per frame).
- Small behavior-preserving changes inside the function being fixed.
- Mechanical guide fixes: typos, numbering, unit consistency, broken anchors, a number that contradicts its own formula.
- Making code match the guide when the guide is clear and the code is wrong.

**OWNER (listed in the report with a recommended option; not implemented unless the owner's current request names that exact change):**
- Changing the Frame contract (field names, meanings, units) or the core API (`create`, `process`, `nextFrame`, `setBandCount`, `reset`).
- Changing a DSP algorithm or a default number in the guide (filter order, Q clamps, level formula, onset rule, thresholds, FFT sizes, smoothing defaults, leakage targets).
- Changing audio topology: what connects to `destination`, adding or removing taps, the monitor path.
- Adding or removing features, UI controls, render modes, outputs, tasks or phases; starting a later phase early.
- Adding files, splitting the single file, new dependencies, CDN scripts, network calls, build tooling, installs, a local AI model.
- Restructuring (rewriting a code section rather than fixing inside it, reordering sections, renaming public functions or constants used across sections).
- Semantic edits to guide text (directives, specs, numbers, contract) and any edit to agent or skill files.
- Anything that needs deletion.

## No deletion without authorization (every agent, every time)

The rule is in `.github/copilot-instructions.md`. Authorization must be explicit, in the **current request**, and name the thing; earlier permission never carries over. Nobody stops the task to ask: comment it out as a HOLD, finish the rest, and report.

Needs authorization: deleting, moving or renaming files or folders; removing functions, constants, UI controls, features, tests, guide text, checkboxes or changelog rows; "cleaning up" dead or unused code; removing a commented-out HOLD block; destructive git; replacing `dotsengine.html` wholesale (save a new build as `dotsengine_2.html` instead).

Allowed without asking: rewriting lines inside the planned fix; mechanical guide fixes; creating the files a plan needs (`dotsengine.html` for Task 0.1).

When something looks removable, tag it `[REMOVAL CANDIDATE]` with path and reason in the report.

## Navigating the single file
Grep the banner comments to find sections; read line ranges, not the whole file. The CORE section is the portable engine; everything else is a host adapter. After an edit, do not re-read the file.

## Customization is opt-in
Never create, edit, rename, move or delete skills, agent definitions, `copilot-instructions.md` or other instruction files unless the owner explicitly authorizes it in the current request. The guide's checkboxes and changelog are the one exception.

## Version control belongs to the owner
Do not commit, stage, branch, push or tag unless asked in the current request.

## Honesty rules
- State what you inspected and what you could not. Do not claim a self-test, browser run or measurement happened unless the owner reported it.
- Never promise true instrument separation (see the instructions). A future stems mode (separate audio files per instrument) is an OWNER feature.
- Unknown is a valid answer. Mark unknowns `unknown` instead of guessing browser behavior or numbers.
- Code existing is not proof a task is done; acceptance criteria decide.
- The guide's numbers must follow from its formulas. Recalculate before relying on them.
