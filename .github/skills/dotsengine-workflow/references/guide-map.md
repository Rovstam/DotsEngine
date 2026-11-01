# Guide map: read only what the task needs

The guide is about 96 KB (about 25k tokens). Every tool step of a run re-sends what was read, so reading it whole is the largest avoidable cost. Owner rule: read Section 0 first, Directives 5, 12 and 13 always, Directive 14 during Phase D, then only the sections below. The whole guide is read only in Spec review mode.

Find a section, then read just that range:
- Outline: `grep -n "^## \|^### " dotsengine_portable_engine_guide.md`
- Directive N (Section 5 and its additions): `grep -n "^[0-9]*\. \*\*" dotsengine_portable_engine_guide.md | cut -c1-70`, then read the lines of that item.

| Task type | Read (guide sections) |
| ----- | ----- |
| Phase D work: Cast, discovery core, entities (current priority) | 6 (only the Phase D block and the task named), 9 (with Entities), 18 (revision note 18.1 only), 19, 20, 21, 23; Directives 4, 12, 14. Section 22 only for Lab, metrics or gates. |
| Band mode and Phase 0 fixes (fallback) | 10, 15, 16; 2 (Gotchas) and 3 only for graph or allocation work; 4 for constants |
| Core DSP, Frame, mapping | 8, 9, 10, 11; Directives 4, 6, 12 |
| Browser adapter, UI, rendering | 2, 13, 15, 16; Directives 3, 7, 8, 11 |
| Self-test, verification claims | 14, 15 |
| Hosts, exports, portability | 8, 12 |
| Diagnosis of a symptom | only the section of the stage where the trace points |
| Full audit | one checklist category at a time (`dotsengine-review-checklists`), reading only the sections that category cites |
| Spec review | whole guide allowed |

Rules:
- Section 6: read the Definition of Done and the one task block the plan names, not the whole roadmap.
- Section 17 (changelog) and Section 23 (decision log): never read whole. Grep for the item you need. For the end-of-task update, locate `## 18.` and view only the table header and the last 3 rows above it.
- Sections 1 and 7: skip. Section 18: only revision note 18.1 (the Phase D pivot and Lab exception). The rest is covered by `.github/copilot-instructions.md` and the `dotsengine-workflow` skill.
- Code: grep the `// ===== N. NAME =====` banners and read only the needed line range. Do not re-read what you just edited.
