---
name: dotsengine-verification
description: "Use before claiming any DotsEngine work is fixed, working, done or accurate: what agents may run, the owner's browser checks, the self-test and its expected numbers, allowed claim wording, and the owner step format."
---

# DotsEngine Verification

**Owner policy (overrides everything below): agents run nothing** (see the instructions). Never open or view screenshots, never write throwaway scripts. Safety (validation, bounds, no secrets, no regressions) is never traded for brevity.

## 1. What exists
No package scripts, tests or linter. The checks are the owner's: open the file in Chrome (and Firefox, Safari when the guide's Definition of Done requires it), watch the console, press the Self-test button, later use the exports. Name only what exists in the current code.

## 2. Steps for the owner
After a change, give 3 to 6 numbered steps: what to do, the expected result, and what a failure looks like (console message, silent band, flat line, stuck status text). Mention edge cases only when relevant.

## 3. The self-test and expected numbers (guide Section 14)
- Leakage on the default bands, worst pair, digital biquad at 48 kHz, `FILTER_ORDER` 4: adjacent about 22.3 dB or better, two bands away about 47.3 dB or better. Targets: 12 dB and 24 dB. Order 2 is reported for reference (about 11.1 and 23.7 dB: below target).
- Parity: core versus reference graph within the guide's tolerance. Conformance export includes the exact `config`.
If the owner's numbers differ, suspect the method first (analog versus digital, worst pair versus one pair, sample rate).

## 4. Claims
- `implemented, not run`: the default for anything an agent wrote. `owner-verified`: only when the owner reports it, with what they checked.
- Never write "fixed", "works", "passes", "done", "optimized" or "runs smoothly" on an agent's authority. Frame-rate and latency numbers come only from the owner's measurements (guide targets: about 60 fps at the maximum band count; latency target in the constants table).
- Owner-run results go in the changelog, attributed to the owner.

## 5. Report shape
Short: what changed; the owner's steps; risks visible from reading the code; needs-owner items.
