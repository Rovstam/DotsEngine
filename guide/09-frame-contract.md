## 9. Frame Contract (engine output)

The core emits one Frame every $1/\text{FRAME\_RATE\_HZ}$ seconds of **audio time**. A Frame is plain data, so it can be serialized as JSON, CSV, OSC messages or shared memory. The example below is illustrative: its `//` comments are annotations, not valid JSON.

```
{
  "t": 12.3456,                  // audio time in seconds since the start of the stream
  "sr": 48000,                   // sample rate in Hz
  "analysis": "default",         // "default" before bands are tuned, "tuned" after
  "global": {
    "rms": 0.21,                 // full-band RMS (linear, 0..1)
    "centroid": 1840.0           // spectral centroid in Hz (from the core FFT)
  },
  "bands": [
    {
      "fc": 60.0,                // center frequency, Hz
      "q": 1.0,                  // quality factor
      "rms": 0.083,              // band RMS, linear amplitude (envelope follower output)
      "level": 0.57,             // 0..1, from rms: clamp((20*log10(max(rms, RMS_EPS)) + DB_RANGE) / DB_RANGE, 0, 1)
      "onset": 0,                // 1 on the Frame where an onset is detected, else 0
      "wave": [ ... ]            // WAVE_POINTS samples in -1..1 (band-limited signal, raw scale,
                                 // not display-normalized), spanning $\text{WAVE\_PERIODS}/f_c$ seconds, starting at a rising zero crossing
    }
  ]
}
```

**Rules:** `bands` is sorted by ascending `fc`. `level` is deterministic and unsmoothed (smoothing is the mapping layer's job). `wave` is optional for bake exports (to save space) but required for live rendering. Field names and meanings must not change without owner approval, because ports depend on them.

### Addition: Entities (Source Discovery)

In **Cast mode** a Frame also carries `entities[]` (Section 20.3). `bands[]` keeps its meaning and is used in Band mode. A Frame states which one drives the display with the field `mode`.

