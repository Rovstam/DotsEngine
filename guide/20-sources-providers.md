## 20. Sources, Providers and the Entity Frame

### 20.1 The Source
A **Source** has: `id` (stable integer), `label` (string or null), `labelConfidence` (0..1 or null), `features` (`centroidHz`, `bandwidthHz`, `flatness`, `harmonicity`, `sustain`, all measured), `level[]` (activity at `FRAME_RATE_HZ`, 0..1, as in Section 9), `rms[]`, `onsets[]` (audio times in seconds), `provider` (string), and optionally `audio` (mono samples at `DISC_SR`). A **SourceSet** is `{ sr, duration, frameRate, sources[] }`.

### 20.2 Providers
A provider is a function `analyze(input, config, onProgress, isCancelled) -> SourceSet`. Providers are interchangeable, so the renderer and the harness do not care where sources came from.
| Provider | Input | Notes |
| ----- | ----- | ----- |
| **Discovery** (built in, Section 21) | one mix | The product's default. No model files, no network. |
| **Files** | several audio files plus an optional manifest | Covers stems and the output of external tools. Each file becomes one source; names come from the manifest or the file names. Entities from this provider have `label` set by the manifest, with confidence 1 only if the manifest says so. |
| **Companion tools** (external, optional) | none inside the app | A separate tool the owner runs (a stem separator, a text-queried separator such as AudioSep) writes audio files and a manifest; the app imports them through the Files provider. The tools are never part of the app. |

**Manifest** (JSON, optional): `{ "sources": [ { "name": "drums", "file": "drums.wav", "confidence": 1 } ] }`.

### 20.3 The Entity Frame
A Frame (Section 9) gains these fields in Cast mode:
```
{
  "mode": "cast",                // "bands" or "cast"
  "entities": [
    {
      "id": 3,                   // stable for the whole song
      "label": null,             // string or null
      "labelConfidence": null,   // 0..1 or null
      "born": 12.4,              // audio time of first activity, seconds
      "active": 1,               // 1 while the source is playing (hysteresis), else 0
      "rms": 0.083,              // linear
      "level": 0.57,             // 0..1, same formula as Section 9
      "onset": 0,                // 1 on the Frame of an onset, else 0
      "timbre": { "centroidHz": 1840.0, "flatness": 0.12, "sustain": 0.7 }
    }
  ]
}
```
`entities` are sorted by `id`. In Cast mode `bands` may be empty. Field names and meanings follow the same stability rule as Section 9.

### 20.4 Timeline playback
The analysis pass stores each source's `level[]`, `rms[]` and onsets. During playback the renderer asks `frameAt(t)` with the mix element's audio time `t`. Values are linearly interpolated between stored frames. `frameAt` is a pure function of `t` and the stored `SourceSet`, so seeking, pausing and offline export behave identically.

### 20.5 Capture model
Source Discovery uses **Model B (offline pre-pass)** from Section 12. It cannot run on live input. The Files provider is also offline.

