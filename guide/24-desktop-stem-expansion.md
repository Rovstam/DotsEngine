## 24. Desktop Stem Expansion Plan (guitar, piano, automatic presence)

> **Status:** Plan only, 2026-11-03. Not implemented, not run. Owner request: "incorporate an auto stem tool that finds any instrument in songs, starting with basic ones". This section is the plan for `desktop/` only. The web rules in Sections 1 to 23 do not apply inside `desktop/`; skill `dotsengine-desktop` remains the implementation rule set. No code, model or dependency is added by this plan.

### 24.1 Scope and honest promise

The first release is **automatic stem expansion**, not true arbitrary instrument separation.

- The separator is `htdemucs_6s` through `demucs-onnx`. It produces six model stems: drums, bass, other, vocals, guitar and piano.
- "Automatic" means: the app runs the model, decides which stems are actually present in the song, and shows only those by default. The owner does not tick an instrument list.
- The model's `other` stem stays a catch-all for keys, strings, synths and effects that the model does not name. It is labelled honestly, for example "Other (keys/strings/FX)".
- The app does **not** find arbitrary instruments such as saxophone, flute or a named synth. Those need a later provider (24.6). Overlapping instruments, chords and reverb can still bleed between stems.
- No network and no audio upload. The only network use remains the one-time model weight download by `demucs-onnx`.
- No new package: `demucs-onnx 0.3.4` already exposes `htdemucs_6s`. The benchmark in `Dump/scripts/bench/` measured six stems on this machine at about 1.2x realtime and about 4.7 GB peak RAM for a 30 s clip.

### 24.2 Current code facts this plan depends on

- `desktop/config.py` has one fixed `STEM_NAMES` tuple with four names.
- `desktop/scan.py` writes only the names in that tuple and records them in `meta.json`.
- `desktop/cache.py` treats a cache hit as all four fixed stems plus `meta.json`; cache folders are named by the source file SHA-256 only.
- `desktop/db.py` stores arbitrary stem names, but the current writer passes the four fixed names.
- `desktop/ui.py` builds four mute/solo rows and keys 1 to 4 once, at startup.
- `desktop/player.py` and `desktop/scope.py` already accept a list of stems, so the main fixed-count assumptions are in config, cache, scan and the UI controls.

### 24.3 Phase 1: make the stem set data-driven

This phase adds no new instrument by itself and must keep every existing 4-stem song working.

1. `desktop/config.py`
   - Replace the single `STEM_NAMES` tuple with model profiles:
     - `htdemucs`: drums, bass, other, vocals
     - `htdemucs_6s`: drums, bass, other, vocals, guitar, piano
   - Add `DEFAULT_MODEL` (recommended `htdemucs_6s`) and keep the 4-stem profile selectable.
   - Add the presence-analysis thresholds in Phase 2 here; no magic numbers in other modules.
2. `desktop/cache.py`
   - Read each song's stem list from `meta.json`, not from a global tuple.
   - Make the cache key profile-aware. Recommended: `<sha>-<profile>` for new scans, so `<sha>` remains the readable legacy 4-stem folder. No cache folder is deleted, moved or overwritten.
   - Add the stem names and presence data to the in-RAM `Song` value.
   - A cache hit must match the profile and the exact stem files listed in that song's `meta.json`.
3. `desktop/scan.py`
   - `ScanJob` takes the selected model profile.
   - Write every stem the model returns, in the profile's order; fail visibly if an expected stem is missing.
   - Record `profile`, `stems`, `model_name`, `model_version` and the presence block in `meta.json`.
   - Keep the existing temporary-folder publish rule: write only to `.tmp-`, then `os.replace` into place.
4. `desktop/db.py`
   - Keep schema version 1. Pass the dynamic stem names to `record_song`; store the profile in the existing `model` column. The cache remains the source of truth.
5. `desktop/ui.py`
   - Build the mute/solo controls from the loaded song's stem list, not once from `config.STEM_NAMES`.
   - Reset mute/solo state when the song changes.
   - Extend the keys from 1 to 4 to 1 to 9 (and Shift+1 to Shift+9), mapped to the loaded stem order.
   - Use a wrapping or grid layout so six controls fit at the default window size.
6. Old songs
   - A cached 4-stem song opens normally and keeps its four controls.
   - Add a small "Rescan with extended stems" action for those songs. It writes a new profile-specific cache folder and leaves the old one intact.

**Acceptance:** an old 4-stem song opens from cache; a new scan writes six FLAC files and a six-name `meta.json`; reopening is a cache hit; cancel still removes only the scan's own temporary folder; keys mute and solo the correct stem.

### 24.4 Phase 2: automatic presence detection

The "auto" part is the app's decision about which separated stems are actually used in the song.

1. Add `desktop/instruments.py`, a pure-NumPy module with no Qt and no audio-device access. It analyzes the separated stems after the model run:
   - mono mix of each stem;
   - short RMS windows, starting at 50 ms;
   - active ratio over the song, active duration, integrated RMS and peak;
   - a `present` flag and a confidence in the range 0 to 1;
   - optional measured features for future labels: spectral centroid and percussiveness.
2. Starting thresholds, all in `desktop/config.py` and owner-tunable:
   - absolute floor: -60 dBFS;
   - relative floor: -40 dB below the summed mix;
   - minimum active time: 0.5 s;
   - minimum active ratio: 0.01.
   A stem is present when it clears the floor and the active-time test. These are starting values, not measured truth; the owner tunes them after listening.
3. `desktop/scan.py` calls the analyzer and writes a `presence` block into `meta.json`, for example:
   `{"drums": {"present": true, "confidence": 0.99, "active_ratio": 0.98, "rms_db": -12.4}, ...}`.
4. `desktop/ui.py`
   - Show only `present` stems by default: controls and scopes.
   - Show a status line such as "Detected: drums, bass, vocals, guitar".
   - Add a settings checkbox "Show silent stems" (default off) so a false negative can still be inspected.
   - Do not hard-mute a hidden stem by default. It stays in the playback sum (normally silent), and the checkbox reveals its controls. This avoids changing the mix when the detector is wrong.

**Acceptance:** a song with no guitar or piano hides those stems; an audible guitar or piano appears with a confidence; a song with only vocals and piano hides drums and bass; the six-stem sum still matches the mix; a cache hit reuses the stored presence data without rescanning.

### 24.5 Phase 3: quality and tuning gate

`htdemucs_6s` adds instrument names but is not guaranteed to separate guitar and piano better than the 4-stem model separates its four. This phase decides the default.

1. A/B the 4-stem and 6-stem outputs on three to five owner-chosen songs: one without guitar/piano, one with guitar, one with piano, and one dense mix.
2. Listen for bleed and artifacts in guitar, piano and `other`, not only for whether the stem is audible.
3. Tune the presence thresholds using the stats written to `meta.json`. Record the chosen values in `desktop/config.py`.
4. Measure full-song scan time, peak RAM and cache size. Update `SCAN_ESTIMATE_FACTOR` only from measurements; the current estimate is 1.3x song length.
5. Decide the default:
   - if the owner accepts the 6-stem quality, keep `htdemucs_6s` as the default and `htdemucs` as the fallback;
   - if not, keep `htdemucs` as the default and make 6-stem an explicit "Extended" option.
6. Update `desktop/README.txt` for the new key range and the presence behaviour.

**Acceptance:** the owner's listening test accepts the guitar and piano quality, or the default stays 4-stem; the estimate is honest; disk and RAM costs are recorded.

### 24.6 Phase 4: "any instrument" beyond the six (later)

A saxophone, flute or named synth is not a `htdemucs_6s` class. Do not claim otherwise.

- Add a separator-provider boundary: a provider returns a mapping of stem name to audio plus a confidence, and the current Demucs path is one provider.
- A text-queried separator such as AudioSep can later be an optional offline provider or an external tool whose output is imported with a manifest. It needs PyTorch, large weights, a license review and a CPU-cost measurement on this machine.
- Source-discovery/NMF can later produce extra entities or labels without producing clean audio; that is a different output from a stem.
- No work on this phase until the six-stem path is accepted and the owner asks for it.

### 24.7 Owner decisions

1. **Default model:** recommend `htdemucs_6s`, with `htdemucs` kept as a configurable fallback. Final choice after the Phase 3 A/B.
2. **Cache upgrade:** recommend profile-specific cache folders (`<sha>-<profile>`). Existing `<sha>` folders stay readable and are never deleted or overwritten.
3. **Meaning of "any instrument":** recommend six model classes plus automatic presence filtering first; arbitrary instrument separation is Phase 4.
4. **Hidden stems:** recommend keeping the audio in the playback sum and hiding only the controls and scopes, with "Show silent stems" available.

### 24.8 Verification (owner-run)

Agents never run the desktop app. The status remains `implemented, not run` until the owner reports a result. The owner checks:

1. Open a song with no guitar or piano. Expected: only the four basic stems and their scopes; no empty guitar/piano rows.
2. Open a song with an audible guitar. Expected: the guitar row appears with a confidence; it can be muted and soloed.
3. Open a piano-led song. Expected: the piano row appears, and drums/bass are hidden when absent.
4. Reopen a scanned song. Expected: cache hit, no model run, same detected stems.
5. A/B the same 30 s clip with the 4-stem and 6-stem profiles. Expected: a clear listening decision for Phase 3, not an automatic claim that six is better.

Failure looks like: all six stems always visible (thresholds too low); an audible guitar hidden (thresholds too high); the mix changes when a stem is hidden (gain mapping wrong); an old 4-stem song fails to open (cache key or `meta.json` bug); a rescan overwrites the old folder (publish rule broken).

### 24.9 Expected file changes

- `desktop/config.py`: model profiles, default model, presence thresholds.
- `desktop/cache.py`: dynamic stems, profile-aware cache key, `Song` fields.
- `desktop/scan.py`: dynamic model output, presence block in `meta.json`.
- `desktop/db.py`: dynamic stem names, no schema change.
- `desktop/ui.py`: dynamic controls, 1-9 keys, detected/inactive stem display, rescan action.
- `desktop/instruments.py`: new pure-NumPy presence analysis.
- `desktop/README.txt`: keys, model note, presence behaviour.
- No change to `desktop/requirements.txt` for Phases 1 to 3.
