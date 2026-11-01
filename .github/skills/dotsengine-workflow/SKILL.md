---
name: dotsengine-workflow
description: "Use for any DotsEngine task: implementing, reviewing, debugging, planning or checking the portable audio engine and its browser app dotsengine.html. Covers the guide as the source of truth, scope discovery, the AUTO versus OWNER change policy (what agents fix without asking and what they must not do), the no-deletion rule, smallest-slice edits, navigating the single file, and when and how to update the guide's checkboxes and changelog. Use it even for small fixes."
---

# DotsEngine Workflow

DotsEngine is a portable multi-band audio analysis engine. Owner goal: show music by splitting it automatically into frequency bands that stand in for instruments, keep each separated part independent, and let the owner drive anything with what the separation produces (visuals, waves, 2D or 3D scenes, any output that can become video); offline, and portable to other hosts. The first host is one file, `dotsengine.html`. The guide is `dotsengine_portable_engine_guide.md` (exact name, never renamed). Never assume a feature exists without checking it: the guide can lag behind the code and the code can lag behind the guide.

## Procedure

1. **Read the map first.** `.github/copilot-instructions.md` is already in context (do not re-read it). Read the guide's Section 0 (status, precedence), then only the sections the task needs, per [guide-map.md](./references/guide-map.md); that map supersedes the "read the entire file" reading order in guide Sections 0 and 18. Identify the phase (0, P, 1, 2, ...) and the task (`Task 0.1`, `P.2`, ...) the request belongs to. Treat the guide as a claim about the code: spot-check what you rely on with grep.
2. **Inspect before touching.** `git status`, whether `dotsengine.html` exists, its banner comments (`// ===== N. NAME =====`, guide Section 16), file size. Read only the needed line ranges.
3. **Check alignment.** If the request jumps ahead (a later phase while Phase 0 or P is unproven), say so in one line. AUTO work continues; an OWNER-class jump waits for the owner unless the owner asked for it.
4. **Pick the smallest slice** that advances the task. Prefer a reviewable change over a rewrite.
5. **Use the matching skills:** core, DSP, Frame, mapping -> `dotsengine-core-architecture`; adapters, renderers, exports, new hosts -> `dotsengine-host-boundary`; Web Audio, worklet, Canvas, UI -> `dotsengine-audio-practices`; reviewing -> `dotsengine-review-checklists`; claims and owner steps -> `dotsengine-verification`; network, secrets, licenses, user audio -> `dotsengine-offline-security`.
6. **Hand off, then record.** Run nothing; give the owner browser steps (see `dotsengine-verification`). Update the guide once at the end per [guide-file.md](./references/guide-file.md). Keep replies as short as possible.

## Roles and the review loop

Reviewer -> Implementer -> Reviewer, with no stop to ask the owner in between.

- **Reviewer plans** (read-only): finds problems, proves them, writes ordered plan steps (`P-`) and findings (`R-`), and classifies each AUTO or OWNER. When unsure, OWNER.
- **Implementer builds only what was planned.** It implements AUTO items from the plan, or an exact small change the owner names in the current request. No plan and the request is bigger than that: hand it to the Reviewer first. No extra features, no cleanups, no on-its-own improvements; those become NEW items.
- **Holds:** when the Implementer meets something new or unexpected (for example code that seems to need deleting), it does not decide it. If safe, it comments it out as a HOLD block and the page must still load; if not safe, it leaves it and records a NEW item. It finishes the unaffected steps and hands the holds back. Marker format: `// [HOLD H-001] reason` ... `// [/HOLD H-001]` (`<!-- -->` in HTML, `/* */` in CSS). Find them with grep `[HOLD`.
- **Hold review:** the Reviewer investigates every hold and NEW item and plans one of: restore, keep disabled, fix, or `[REMOVAL CANDIDATE]`. Then the Implementer runs again. After 3 rounds on the same item, it goes in the owner report.
- **Very delicate findings** stop the loop for that area: secrets or personal data; any network call or data sent anywhere (the engine is offline); suspicious or unexplained code; corrupted, duplicated or conflicting files or git state; the guide and the code disagreeing in a way that suggests lost work; anything needing a destructive command. Leave the area untouched and say `Suggest running the Purger agent: <one-line reason>`.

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

The owner decides what is removed, not the agent, even when removal is clearly best. Authorization must be explicit, in the **current request**, and name the thing; earlier permission never carries over. Nobody stops the task to ask: comment it out as a HOLD, finish the rest, and report.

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
- Frequency bands approximate instruments; they do not isolate them. Never promise true instrument separation. A future stems mode (separate audio files per instrument) is an OWNER feature.
- Unknown is a valid answer. Mark unknowns `unknown` instead of guessing browser behavior or numbers.
- Code existing is not proof a task is done; acceptance criteria decide.
- The guide's numbers must follow from its formulas. Recalculate before relying on them.
