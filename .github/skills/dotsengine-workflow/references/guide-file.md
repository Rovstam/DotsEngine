# Guide bookkeeping: the end-of-task update

Used once per meaningful task, at the very end, as a single edit to `dotsengine_portable_engine_guide.md`. Skip the whole update if nothing changed in status, facts or decisions.

## Reading (keep it small)
- Section 6 (roadmap): grep for the task id (`- [ ]` or `- [x]` next to it). Read only that task block.
- Section 17 (changelog): grep `^## 17` and `^## 18`, then view the table header and the last 3 rows above `## 18`. Never read the whole section.
- Section 0 status line: read it only if the status changed.

## Checkboxes (Section 6)
- Tick `- [x]` only for a task the owner confirmed, with the owner's result in hand.
- Otherwise leave the box unticked and say `awaiting owner test` in the changelog row.
- Never remove or reword a checkbox or task text.

## Changelog row (Section 17)
- Append exactly one row at the end of the table. Columns: `Date | Author | Change | Acceptance criteria status`.
- Date: the current date, `YYYY-MM-DD`. Author: the agent role and the reason, following the existing rows (for example `AI assistant (Implementer, owner request)`).
- Change: what was built or fixed, the file(s) and section(s) touched, open HOLD ids (`H-`, with round number) and NEW ids (`N-`), and `implemented, not run` unless the owner reported results.
- Owner results and decisions: a row labelled `Owner decision` or attributed to the owner. Never write them as the agent's own verification.
- Acceptance criteria status: `met`, `not met`, `awaiting owner test` or `n/a`, per criterion, with the evidence source.
- Never reword, reorder or delete earlier rows.

## Section 0 status line
- Update it only when the status changed (for example a new build now exists). Keep the existing wording style and name the real build file.
- Do not change the precedence rules or the product goal text there; those are owner decisions.

## Never in this update
- Directives (Section 5), specs (Sections 8 to 22), numbers, contract fields or revision notes: these are semantic and need the owner.
- Anything beyond the mechanical fixes the Reviewer planned.
