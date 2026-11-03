## 15. Error Handling Matrix

| Situation | Required behavior |
| ----- | ----- |
| Unsupported or corrupt audio file | "Could not play this file. Try MP3, WAV, OGG or M4A." Keep the previous state. |
| `AudioContext` suspended or blocked | "Click Play to enable audio." Retry on the next gesture. |
| `AudioWorklet` unsupported or fails to load | Show "Live engine unavailable, using reference graph." Fall back to the Web Audio reference graph so the app still works. |
| Fewer than $N$ peaks or none | Apply Revision note 3.3, no error shown. |
| Microphone permission denied (Task 1.2) | "Microphone access was denied." Toggle returns to off. |
| Bake export fails or file cannot be decoded | "Could not decode this file for export." |
| WebSocket stream connection fails (Task P.6) | "Stream not connected." Rendering and audio continue. |
| WebGL unsupported | Fall back to a Canvas 2D mode. |
| `localStorage` unavailable (Task 4.1) | Continue in memory, show "Saving unavailable." |
| Self-test or parity test fails | Show FAIL with the measured values. |

