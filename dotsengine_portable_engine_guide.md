# DotsEngine: AI Agent Architecture & Planning Guide

Welcome to **DotsEngine**, a portable engine that listens to a song, discovers the distinct sound sources inside it, and turns each one into data that any visual can use. Its first host is a single-file, browser-based Web Audio app. This document serves as the master specification, architecture diagram, operational context, and roadmap for autonomous AI agents and human contributors extending this system.

> **Layout (2026-11-03, owner request):** This file is the entry point. Section 0 is below. Sections 1 to 24 are separate files in `guide/` and are loaded only when a task needs them. The old single-file guide was split; its text was moved, not deleted.

## 0. Project Status, Goal & How to Read This Guide

> **Status:** Task 0.1 is built in `dotsengine.html` (implemented, not run; awaiting owner test). Function names in this guide are planned names; the file uses its own, for example `buildGraph()`, `frameFromAnalysers()` and `draw()`.
>
> **Build location (2026-11-03):** the browser builds now live in `Dump/Browser stuff/`: `Dotsengine.html` (Cast, with `dotsengine-engine.js` and `dotsengine-app.js`) and `dotsengine_old.html` (the earlier single-file Band build). Root-path references in Sections 1 to 23 describe the earlier layout. Do not recreate or move these files without the owner.
>
> **Desktop apps (2026-12-30):** `desktop/` is now active with DeFormer (12-stem default `deformer_s`) and optional selectable Demucs (`htdemucs` / `htdemucs_6s`) fallback. `any-instrument/` (text-queried; Phase 1 provider/cache/job/CLI implemented, not run; no UI, skill `dotsengine-any-instrument`) and archived `Dump/4 stem separation Hdemucs/` (4-stem app, skill `dotsengine-desktop`, archived) remain separate. Plan and phases: Section 24.
>
> **Product goal (owner's decision):** DotsEngine is an **engine that can be ported anywhere**. The **browser app is the first host**, not the whole product. The product is a host-independent **analysis core** that turns audio into a stream of per-band numbers ("Frames"), plus thin **adapters** per host. Everything in this guide that is specific to the browser (Web Audio nodes, Canvas, Tailwind) belongs to the browser adapter, not the core.
>
> **Network AI:** not used. Gemini and any other network AI service are out of scope. A **future, LOW-priority** option is optional AI that runs **locally** on the owner's machine (no network). It must never be required: the engine always works fully without it, and with zero network access (CDN assets excepted, see Section 1, Principle 3). See Task 3.1.
>
> **What you do with the output (owner's goal):** The engine's job ends at the Frames. The owner takes whatever the separation produces and drives anything with it: visuals, waves, 2D or 3D scenes, or any output that can become video. Each band's data is independent, so any separated part can be mapped to anything. The built-in browser renderer is only the first example of such an output.
>
> **Pivot (owner's decision, current product direction):** DotsEngine's default mode is **Source Discovery**. It listens to the whole song, finds the distinct sound sources that recur in it (its "cast"), and gives each one a persistent identity, called an **entity**, with its own level, timbre, rhythm and activity over time. Each entity is data that any visual, wave, 2D or 3D scene, or video can use. The **Band mode** (fixed frequency bands, Sections 1 to 3 and 10) stays as a **fallback**. Details are in `guide/19-discovery-vision.md` to `guide/23-owner-decisions.md`. New work follows **Phase D** (`guide/06-roadmap.md`). Tasks P.2 to P.6 and all of Phase 1 are **frozen** until the owner decides the order (`guide/23-owner-decisions.md`).
>
> **What is promised and what is not:** The engine discovers and separates the sound sources it can find in a song. It does not guarantee to find every instrument: overlapping sounds, chords and reverb can merge or split sources. Names such as "guitar-like" are optional, carry a confidence, and are never required. Never describe the output as true instrument separation.
>
> **Reading order and precedence for Phase D work:** read `guide/19-discovery-vision.md` to `guide/23-owner-decisions.md` after `guide/18-handoff.md`. For Source Discovery, Sections 19 to 23 rank with Sections 8 to 12 in the precedence order, and Directive 14 applies.
>

> **Reading order for the building AI:** Section 18 (hand-off instructions) first, then Sections 0 to 7 in order, then Sections 8 to 17. Read this entry point and the section map, then only the section files the task needs. Read every section only in Spec review mode.
>
> **Precedence when text conflicts:** A revision note overrides the exact text it refers to. Otherwise, Directives (Section 5, including added ones) > Sections 8 to 12 (engine architecture) > Additions > original body text.
>
> **Revision policy:** Blocks labelled **Revision note** or **Addition** were added on top of the owner's original text. Original text was replaced only where the owner approved it (each case is logged in Section 17). Removal of anything else requires the owner's explicit authorization each time (Directive 5).
>
> **Revision note 0.1: Opening paragraph.** The first paragraph of this file describes the original browser-only scope ("client-side, zero-dependency Web Audio API visualization engine"). This Section 0 defines the current product goal and takes precedence. **Resolved with the owner's approval (2026-10-30):** the opening sentence now reads "Welcome to **DotsEngine**, a portable multi-band audio analysis engine whose first host is a single-file, browser-based Web Audio visualizer." The earlier proposed wording is superseded.

> **Revision note 0.2: Opening sentence, second change.** The pivot made the 2026-10-30 sentence ("a portable multi-band audio analysis engine whose first host is a single-file, browser-based Web Audio visualizer") describe only the fallback mode. It was replaced, with the owner's request to implement the new plan, by the sentence that now opens this file. Revision note 0.1 above keeps the earlier wordings.

## Section map

Load only the files a task needs. For task-based reading, use `.github/skills/dotsengine-workflow/references/guide-map.md`.

| Section | File |
| --- | --- |
| 0. Project Status, Goal & How to Read This Guide | this file, Section 0 |
| 1. Project Identity & Core Vision | `guide/01-identity-vision.md` |
| 2. Audio Pipeline & Technical Architecture | `guide/02-audio-pipeline.md` |
| 3. Dynamic Spectral Peak Detection | `guide/03-spectral-peaks.md` |
| 4. Technical Stack & Configuration Constants | `guide/04-stack-constants.md` |
| 5. Development Directives & Rules for Agents | `guide/05-directives.md` |
| 6. Master Roadmap & Backlog for Autonomous Agents | `guide/06-roadmap.md` |
| 7. Quickstart for Autonomous Agents | `guide/07-quickstart.md` |
| 8. Portable Engine Architecture | `guide/08-portable-architecture.md` |
| 9. Frame Contract (engine output) | `guide/09-frame-contract.md` |
| 10. Core DSP Specification | `guide/10-core-dsp.md` |
| 11. Mapping Layer (turns numbers into expression) | `guide/11-mapping-layer.md` |
| 12. Hosts and Capture Models | `guide/12-hosts-capture.md` |
| 13. UI Specification (browser adapter) | `guide/13-ui-spec.md` |
| 14. Verification and Conformance Plan | `guide/14-verification.md` |
| 15. Error Handling Matrix | `guide/15-errors.md` |
| 16. Code Organization Inside the Single File | `guide/16-code-organization.md` |
| 17. Changelog | `guide/17-changelog.md` |
| 18. Hand-off Instructions for the Building AI | `guide/18-handoff.md` |
| 19. Source Discovery: Vision and Scope | `guide/19-discovery-vision.md` |
| 20. Sources, Providers and the Entity Frame | `guide/20-sources-providers.md` |
| 21. Discovery Core Specification | `guide/21-discovery-core.md` |
| 22. Evaluation Harness, Lab and Gates | `guide/22-eval-lab-gates.md` |
| 23. Owner Decision Log | `guide/23-owner-decisions.md` |
| 24. Arbitrary Instrument Isolation Plan (any-instrument/, text-queried) | `guide/24-desktop-stem-expansion.md` |
