## 18. Hand-off Instructions for the Building AI

You are the Reviewer or the Implementer in the DotsEngine workflow (Directive 13). The Reviewer plans, the Implementer builds only what was planned, and they hand work back and forth. The owner is not asked mid-task. Follow these steps:

1. Read this entire file before writing code. Follow the precedence rules in Section 0.
2. Plan and then build **Task 0.1** first (the Reviewer plans, the Implementer builds). Then Tasks P.1 to P.3, each planned first. Stop there unless the owner asks for more. Do not start later phases.
3. Output a single file named `dotsengine.html` in the same folder as this guide. No other `.js` or `.css` files (Directive 1).
4. Obey Directive 5: never delete or overwrite anything on your own. If something seems to need removal, comment it out as a HOLD block, report it, and let the Reviewer investigate. If `dotsengine.html` already exists, save your build under a new name (for example `dotsengine_2.html`) and tell the owner.
5. Obey Directive 4 strictly in the CORE section, because portability depends on it.
6. Run the self-test, the leakage test and the parity test, and the manual checks in Section 14. If you cannot run a browser, say so and list exactly which checks remain untested.
7. Tick the finished checkboxes in Section 6 and add a changelog entry in Section 17. Mechanical guide fixes planned by the Reviewer may also be applied; semantic changes to the guide need the owner.
8. If something is ambiguous or new (not in the plan), do not decide it yourself: record it as a NEW item (or a HOLD, see Directive 13) and hand it back to the Reviewer. Do not ask the owner mid-task; list OWNER decisions in the final report. For anything very delicate, say `Suggest running the Purger agent: <reason>` and leave that area untouched.
9. Final report: what was built, which acceptance criteria passed or failed (with measured leakage values), known issues, and the suggested next task.

> **Revision note 18.1: Pivot.** Step 2 is amended: after Task 0.1, continue with **Phase D** (Section 6), not with P.2 to P.6 or Phase 1 (frozen). Step 3 has one exception: the Lab file `dotsengine_lab.html` of Task D.1 (Section 22.1). Read Sections 19 to 23 before any Phase D work. Directive 14 applies to every Phase D task.

