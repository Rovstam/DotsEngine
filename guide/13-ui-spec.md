## 13. UI Specification (browser adapter)

**Layout:** header, a large canvas, and a control panel below it. At widths under about $640\text{ px}$ the controls stack and the canvas keeps at least 40% of the viewport height.

**Style:** dark theme (near-black background such as `#0b0d12`), light text, one accent color, rounded corners, minimal chrome. Font Inter with a system-font fallback. The page must remain usable if the CDN fails (core layout must not depend only on Tailwind classes).

**Required controls (Phase 0):**

| Control | Behavior |
| ----- | ----- |
| Audio file picker + drag-and-drop zone | Accepts `audio/*`, shows the file name |
| Play / Pause | Resumes `AudioContext` on first click (Directive 3) |
| Seek bar and time display | Current and total time (`m:ss`) |
| Volume slider | Sets `audioPlayer.volume` |
| Status line | Shows "Analyzing…", "Bands tuned", and all error messages |
| Band labels | Color swatch and center frequency per band (for example `~250 Hz`) |
| Self-test button | Runs the isolation test and shows pass/fail and leakage in dB per band |
| Display mode selector | Switches between "Envelope ribbon" (default) and "Triggered scope". Ribbon: a scrolling filled envelope per band, drawn only from the mapping output (Frame levels). Triggered scope: the band `wave` from Frames (Section 9, Revision note 2.2), with round joins and caps. Added by owner decision (2026-10-31) to Phase 0; it does not add a render mode beyond these two |

**Added by Phase P:** Export bake, Export conformance data, optional stream address field, a developer toggle for the reference graph. **Later phases:** band count slider (1.3), microphone toggle (1.2), further render modes beyond the two in the Phase 0 selector (2.1), record button (4.2), preset save/load (4.1). Reserve space but do not build them early.

**Accessibility:** keyboard-operable controls with visible focus and `aria-label`s, respect `prefers-reduced-motion`, avoid flashing faster than 3 flashes per second.

