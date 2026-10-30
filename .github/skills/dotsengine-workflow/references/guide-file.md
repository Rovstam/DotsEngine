# Updating the guide (dotsengine_portable_engine_guide.md)

The guide is the project's spec and progress record. Through this step agents may edit only the roadmap checkboxes, the changelog and the Section 0 status line, as described here. Other guide edits follow the AUTO (mechanical) and OWNER (semantic) rules in `dotsengine-workflow`.

## When
Once, at the very end of meaningful work, as a single edit. Never mid-coding. Skip it when nothing changed in status, facts or decisions.

## What may change
- Checkboxes in Section 6: `- [x]` only when the owner confirmed the task's acceptance criteria (say what they ran). Otherwise leave it unticked and say `awaiting owner test` in the changelog row.
- Section 17 changelog: append one row with date, author (`AI assistant`), the change, and the acceptance-criteria status. Put owner-needed items in the same row as `Needs owner: ...` and owner decisions as `Owner decision: ...`. Results the owner ran are recorded as owner-run.
- Section 0 status line, when the project state changed (for example, `dotsengine.html` now exists).

## What must not change through this step
- Do not delete, reword or shorten earlier changelog rows, tasks, directives, specs or notes.
- Do not tick a box because a placeholder, an empty section or an unrun feature exists.
- Do not untick a completed task without new evidence that it is broken; if it is broken, add a changelog row with the evidence.
- Do not rename the file.

## Keep it readable
Compact and factual. One row per work session.
