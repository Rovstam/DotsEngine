## 5. Development Directives & Rules for Agents

When generating, modifying, or refactoring code within DotsEngine, agents **must** comply with the following instructions:

1. **Single-File Integrity:** Do NOT create external `.js` or `.css` files. All Tailwind configurations, inline scripts, canvas shaders/render loops, and HTML markup MUST stay inside one single `.html` document.

> **Revision note 5.1: Page and engine split (owner request, 2026-10-31).** The owner asked that the HTML hold only the page. The Cast build is `dotsengine_2.html` (markup, CSS and two script tags). Its code is in `dotsengine-engine.js` (the discovery core, pure, no browser API) and `dotsengine-app.js` (the browser adapter). These two `.js` files are an owner-authorized exception to Directive 1. The Phase 0 band build `dotsengine.html` is kept unchanged as the fallback reference and remains a single file.

2. **LaTeX Mathematical Formats:** All mathematical formulas in documentation or explanations must use LaTeX notation ($f_c$, $Q$, $\text{FFT\_SIZE}$).

> **Clarification for agents (owner preference):** LaTeX is a plain-text markup for math. Wrapping a formula in dollar signs and backslashes tells a renderer to typeset it as an equation. Keep LaTeX inside this file, where it is rendered and read by code-writing agents. Replies to the owner in chat must use plain text with no LaTeX, no dollar signs, and no Unicode math symbols, for example Q_min = 1 or 2^32. Copying rendered math into chat produces garbled text, so do not paste LaTeX source into chat.

3. **Browser Audio Policy Handling:** `AudioContext` instances start in a `'suspended'` state in modern browsers. Always attach `audioContext.resume()` handlers to direct user input events (`click`, `play`).

### Addition: Further Directives

4. **Core Purity (portability rule):** The code inside the `CORE` section (Section 16) must use **only** typed arrays, plain numbers, loops and `Math`. It must not reference `window`, `document`, `AudioContext`, `Date`, `performance`, `fetch`, closures over outer variables, or any browser API. Time comes from a sample counter, never a clock. Buffers are allocated once at initialization. No recursion. The core must be callable as `process(blockL, blockR)` with `Float32Array` inputs and must produce identical results in any environment. Everything host-specific lives in adapters.

5. **No Deletion on Your Own Judgment (owner rule):** Do not delete, overwrite, or remove any file, folder, function, feature, comment, section of this guide, or user content on your own judgment, even if it seems obsolete or harmful. Do not stop the work to ask either: **comment it out** as a HOLD block (Directive 13) so nothing is lost, report it, and let the Reviewer investigate. Removing anything for real, including a commented-out block, requires the owner's explicit authorization in the current request, naming exactly what is removed; approval for one removal never covers another. Prefer additive changes. If a build would replace an existing file, save the new build under a new name (for example `dotsengine_2.html`). In this guide the building AI edits only the checkboxes in Section 6, the changelog in Section 17 and the Section 0 status line. Mechanical fixes (typos, numbering, unit consistency, broken links) are planned by the Reviewer and may be applied by the Implementer. Semantic changes (numbers, behavior, contract, directives) need the owner.

6. **Display Gain Is Visual Only:** Adaptive normalization for drawing is applied in the renderer or mapping layer, never in the core's output and never in the audio path. Bands below `NORM_FLOOR` are drawn as a calm flat line, not amplified noise. Raw core output stays untouched for testing.

7. **Canvas Hygiene:** Size the canvas with `devicePixelRatio` (`canvas.width = cssWidth * dpr`, then `ctx.scale(dpr, dpr)`) and re-run on a debounced `resize`. Use `requestAnimationFrame`. Pause the loop when `document.hidden` is true. Allocate typed arrays once, never inside `draw()`. Draw on a dark background, one color per band from `BAND_PALETTE` (Section 4). Optional glow can be disabled for performance.

8. **Visible Errors:** Every failure in Section 15 shows a short human-readable message in the status area. Never fail silently. Errors must not stop the render loop.

9. **Constants and Structure:** All tunable values live in one constants block. Follow the code order in Section 16.

10. **Report Honestly:** When finished, report which acceptance criteria passed and failed, with specifics. Never claim a test passed without running it. If something could not be tested, say so.

11. **Cleanup on Rebuild:** When the band count or source changes, disconnect old audio nodes before creating new ones (this concerns the app's own nodes, not user files).

12. **All Core Constants Pass Through `config`:** The core is serialized into the AudioWorklet and may be copied to other projects, so it can see **no outer variables** (Directive 4). Every tunable value the core uses (for example `FRAME_RATE_HZ`, `WAVE_POINTS`, `WAVE_PERIODS` (`WAVE_MIN_MS` is not used since Revision note 2.2), `CORE_FFT_SIZE`, `CORE_HOP`, `FMIN`, `FMAX`, `DEFAULT_BAND_FREQS`, `MIN_PEAK_SPACING_OCT`, `PEAK_FLOOR_DB`, `PEAK_REL_DB`, `REALLOC_INTERVAL_MS`, `REALLOC_HYSTERESIS_OCT`, `FILTER_RAMP_SECONDS`, `Q_MIN`, `Q_MAX`, `FILTER_ORDER`, `ENV_TAU_MIN_MS`, `ENV_TAU_PERIODS`, `DB_RANGE`, `RMS_EPS`, `ONSET_RATIO`, `ONSET_SLOW_TAU_MS`, `ONSET_REFRACTORY_MS`, `ANALYSIS_DURATION_MS`, `TARGET_NUM_BANDS`) must arrive **only** through the `config` argument of `create(sampleRate, config)`. `config` must be plain, JSON-serializable data. The conformance export (Task P.5) must include the exact `config` used, so a port can reproduce the run.

13. **Review Loop, Holds and Delicate Findings (owner rule):**
    * The **Reviewer plans.** It reads the code and the guide, finds problems, and writes the plan. It never edits.
    * The **Implementer implements only what a Reviewer plan lists** (or an exact, small change the owner names). It adds nothing on its own judgment.
    * If something **new or unexpected** appears (for example, something that seems to need deleting, or a problem outside the plan), the Implementer does not decide it. When the thing can be disabled safely, it **comments it out** with a HOLD marker (`// [HOLD H-001] reason`, closed by `// [/HOLD H-001]`; `<!-- ... -->` in HTML and `/* ... */` in CSS) so the page still loads and nothing is lost. If it cannot be commented out safely (live code depends on it), it leaves it untouched and records it as a NEW item. Either way it finishes the rest of the plan and hands the HOLD and NEW items back to the Reviewer.
    * The Reviewer investigates each HOLD and NEW item (grep `[HOLD` to find them) and plans the next step: restore, keep disabled, fix, or list as `[REMOVAL CANDIDATE]`. Then the Implementer runs again. Repeat until no HOLD or NEW item remains open. If the same item is still open after 3 rounds, stop and put it in the owner report.
    * Commented-out blocks are removed only with the owner's explicit authorization (Directive 5).
    * **Very delicate findings** stop the loop for that area: leave it untouched and say `Suggest running the Purger agent: <one-line reason>`. Delicate means: a key, token or personal data in the code; code that sends data anywhere or any network call (the engine is offline); unexplained or suspicious code; corrupted, duplicated or conflicting files or git state; the guide and the code disagreeing in a way that suggests lost work; anything that would need a destructive command.
    * Decisions that belong to the owner (OWNER items: Frame contract or DSP-number changes, audio topology, new features, restructuring, removals) are collected in the report. Nobody stops the loop to ask.

14. **Source Discovery Rules (owner rule):**
    * Never claim to find or separate every instrument. Say "sources" or "entities".
    * Labels are optional, always carry a confidence, and are shown only when the owner-set threshold is met. The engine works fully without labels.
    * The discovery core is deterministic (seeded) and obeys Directives 4 and 12. Every discovery constant from Section 21 passes through `config`.
    * No ML model, model file, network call or third-party library enters the core or the app. External separators (stem separators, text-queried separators such as AudioSep) are **offline judges or providers**: the app only imports their output as audio files plus a manifest (Section 20). Agents never download models or install tools.
    * Every change to the discovery algorithm or its default numbers is logged in Section 17 with the Gate A metrics before and after (Section 22).
    * Do not tune constants by listening alone. Use the harness numbers.

