---
name: dotsengine-verification
description: "Use before claiming any DotsEngine work is fixed, working, done or accurate: what agents may run (nothing but read-only git), the owner's browser checks, the built-in self-test and its expected numbers, the exact claim wording allowed, and the short step format for the owner. Use after every implementation and whenever a report or guide update states a result."
---

# DotsEngine Verification

**Owner policy (overrides everything below): agents run nothing.** No browser, server, script, install or build. Read-only `git status` and `git diff --stat` are fine. The owner opens `dotsengine.html` and checks. Never open or view screenshots, never write throwaway scripts. Replies are as short as possible; safety (validation, bounds, no secrets, no regressions) is never traded for brevity.

## 1. What exists
No package scripts, no tests, no linter. The checks are the owner's: open the file in Chrome (and Firefox, Safari when the guide's Definition of Done requires it), watch the console, press the Self-test button, and later use the exports. Name only what really exists in the current code.

## 2. Steps for the owner
After a change, give 3 to 6 numbered steps: what to do, the expected result, and what a failure looks like (console message, silent band, flat line, stuck status text). Mention edge cases only when relevant to the change.

## 3. The self-test and expected numbers (guide Section 14)
- Leakage on the default bands, worst pair, digital biquad at 48 kHz, `FILTER_ORDER` 4: adjacent about 22.3 dB or better, two bands away about 47.3 dB or better. Targets are 12 dB and 24 dB. Order 2 is reported for reference (about 11.1 and 23.7 dB: below target).
- Parity: core versus reference graph within the guide's tolerance.
- Conformance export: includes the exact `config`.
If the owner's numbers differ, the method (analog versus digital, worst pair versus one pair, sample rate) is the first suspect.

## 4. Performance claims
Never say "optimized" or "runs smoothly". Frame-rate and latency numbers come only from measurements the owner takes and reports (guide targets: about 60 fps at the maximum band count; audio-to-Frame latency target in the constants table).

## 5. Claim vocabulary
- `implemented, not run`: the default for anything an agent wrote.
- `owner-verified`: only when the owner reports it, with what they checked.
- Never write "fixed", "works", "passes" or "done" on an agent's own authority.

## 6. Keep the guide true
After changing a rule or number, grep the guide for the changed names and values; list any mismatch you leave. Owner-run results are recorded in the changelog, attributed to the owner.

## 7. Report shape
Short: what changed; the steps for the owner; known risks you can see from reading the code; needs-owner items.
