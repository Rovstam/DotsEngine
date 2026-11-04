# Guide map: read only what the task needs

The guide entry point is `dotsengine_portable_engine_guide.md` (Section 0 and the section map). Sections 1 to 24 are separate files in `guide/`. Every tool step of a run re-sends what was read, so read only the files the task needs. Owner rule: read Section 0 first, Directives 5, 12 and 13 always, Directive 14 during Phase D, then only the files below. The whole guide is read only in Spec review mode.

The section map in the entry point is the authoritative section-to-file list. Typical reads:

| Task type | Read (guide files) |
| ----- | ----- |
| Phase D work: Cast, discovery core, entities (current priority) | `guide/06-roadmap.md` (only the Phase D block and the task named), `guide/09-frame-contract.md` (with Entities), `guide/18-handoff.md` (revision note 18.1 only), `guide/19-discovery-vision.md`, `guide/20-sources-providers.md`, `guide/21-discovery-core.md`, `guide/23-owner-decisions.md`; Directives 4, 12, 14. `guide/22-eval-lab-gates.md` only for Lab, metrics or gates. |
| Arbitrary instrument isolation (text-queried, active app `any-instrument/`) | `guide/24-desktop-stem-expansion.md`; skill `dotsengine-any-instrument`; `any-instrument/README.md`; `separator/README.md` for the owner-run spike; Section 0 for status. |
| Archived 4-stem app and its issues | `guide/24-desktop-stem-expansion.md` (baseline, 24.12); skill `dotsengine-desktop` (archived); code in `Dump/4 stem separation Hdemucs/`. Do not edit without the owner. |
| Band mode and Phase 0 fixes (fallback) | `guide/10-core-dsp.md`, `guide/15-errors.md`, `guide/16-code-organization.md`; `guide/02-audio-pipeline.md` (Gotchas) and `guide/03-spectral-peaks.md` only for graph or allocation work; `guide/04-stack-constants.md` for constants |
| Core DSP, Frame, mapping | `guide/08-portable-architecture.md`, `guide/09-frame-contract.md`, `guide/10-core-dsp.md`, `guide/11-mapping-layer.md`; Directives 4, 6, 12 |
| Browser adapter, UI, rendering | `guide/02-audio-pipeline.md`, `guide/13-ui-spec.md`, `guide/15-errors.md`, `guide/16-code-organization.md`; Directives 3, 7, 8, 11 |
| Self-test, verification claims | `guide/14-verification.md`, `guide/15-errors.md` |
| Hosts, exports, portability | `guide/08-portable-architecture.md`, `guide/12-hosts-capture.md` |
| Diagnosis of a symptom | only the file for the stage where the trace points |
| Full audit | one checklist category at a time (`dotsengine-review-checklists`), reading only the sections that category cites |
| Spec review | all section files allowed |

Rules:
- `guide/06-roadmap.md`: read the Definition of Done and the one task block the plan names, not the whole roadmap.
- `guide/17-changelog.md` and `guide/23-owner-decisions.md`: never read whole. Grep for the item you need. For the end-of-task update, view only the table header and the last 3 rows of the changelog.
- `guide/01-identity-vision.md` and `guide/07-quickstart.md`: skip. `guide/18-handoff.md`: only revision note 18.1 (the Phase D pivot and Lab exception). The rest is covered by `.github/copilot-instructions.md` and the `dotsengine-workflow` skill.
- Directives live in `guide/05-directives.md`. Grep for `Directive N` or the numbered bold item, then read only that item.
- Code: grep the `// ===== N. NAME =====` banners and read only the needed line range. Do not re-read what you just edited.
