# DotsEngine agents and skills: optimization notes

Your original files were not modified and nothing was deleted. This folder holds optimized copies (same paths, same line endings). Copy them over the originals only if you approve. The guide (`dotsengine_portable_engine_guide.md`) is untouched.

Total: 71,032 -> 64,635 bytes (-9%). The setup was already lean (the guide-map, read-once and short-reply rules are good), so the gain is modest. The real waste was the same rule repeated in 3 to 5 places.

## What changed

| File | Bytes | Change |
|---|---|---|
| copilot-instructions.md (loaded every chat) | 8611 -> 7897 | AUTO/OWNER lists shortened to a pointer (full lists stay in the workflow skill); validation, guide upkeep and bookkeeping merged into one block. Stale lines fixed (see below). |
| dotsengine-workflow SKILL | 7523 -> 6357 | Removed text repeated from the instructions (roles, deletion rule body, banner navigation, true-separation line). Kept both full AUTO and OWNER lists here. |
| Implementer agent | 8313 -> 6782 | Removed the restated run-nothing/verification/guide-update rules and the core-purity paragraph (they live in the instructions and core-architecture skill). |
| Reviewer agent | 8454 -> 7548 | Tightened context, output template and wording. |
| Purger agent | 8853 -> 8037 | Tightened; categories B and F updated for the Cast build. |
| dotsengine-verification SKILL | 2669 -> 2260 | Merged claim sections. Expected numbers unchanged. |
| 5 skill descriptions | -3 to -5% | Shorter frontmatter descriptions (these load in every chat). Trigger keywords kept. |
| guide-map, guide-file, frame-contract, dsp-edge-cases | unchanged | Already lean. |

Every rule still exists exactly once or is referenced from one home. No rule was dropped.

## Content corrections: please confirm
These were stale against your own guide and made agents read or plan the wrong thing. They go beyond pure token savings, so check them.
1. Instructions said "Phase 0, then Phase P, then Phase 1". The guide says Phase D is the current priority and P.2 to P.6 and Phase 1 are frozen. Now says so.
2. Instructions said the project is one file, `dotsengine.html`, with no external .js. Guide revision note 5.1 authorizes `dotsengine-engine.js` and `dotsengine-app.js` for the Cast build `dotsengine_2.html`, and note 18.1 authorizes `dotsengine_lab.html`. Instructions, Purger category B and the Implementer's "save as next free number" rule now match.
3. Workflow skill step 1 now lists phase D.

## Recommended, not applied (these are OWNER-class)
- **Guide Sections 0 and 18 still say "read the entire file before writing code".** The override in the instructions wins, but an agent that reads Section 18 first sees a contradiction. A one-line revision note in the guide would remove it.
- **No skill covers the Source Discovery core (guide Sections 19 to 21).** `dotsengine-core-architecture` describes only Band mode, so Phase D agents rebuild that context from the guide each run (about 4k tokens for Sections 19 to 21). A short `dotsengine-discovery-core` skill would help.
- **Section 17 (changelog) is about 2.2k tokens and Section 6 about 2.9k**, mostly frozen phases. Already handled by grep-only rules; splitting them into separate files would be a larger change.
- **Banner-comment navigation** (`// ===== N. NAME =====`) is verified only for the Band build. I could not check whether `dotsengine-engine.js` and `dotsengine-app.js` use the same banners, because the code was not in the zip.

## Removal candidates
None.
