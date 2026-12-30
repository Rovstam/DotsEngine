## 23. Owner Decision Log

| Date | Decision | Source |
| ----- | ----- | ----- |
| 2026-10-31 | Default mode is Source Discovery (the cast of a song); Band mode is a fallback | Owner request to invent a system that finds the instruments of any song |
| 2026-10-31 | Honest scope: sources and entities, not a guarantee of every instrument; labels optional | Plan accepted by the owner's request to implement it |
| 2026-10-31 | Sources come from providers behind one interface; Discovery is built in | Plan accepted |
| 2026-10-31 | Core and app stay free of models, libraries and network; external separators are offline judges or providers | Plan accepted |
| 2026-10-31 | Tasks P.2 to P.6 and Phase 1 are frozen; Task 0.1 and P.1 stay | Plan accepted (the owner has not yet chosen the later order) |
| 2026-10-31 | **Assumed from the request to implement the plan:** a separate Lab file is allowed (Section 22.1). The owner may revoke this | Assumption |
| 2026-10-31 | AudioSep: judge or optional provider only; verify the weights' license first | Plan accepted |
| 2026-10-31 | Owner request: the page holds only markup; the engine is in `dotsengine-engine.js` and the browser adapter in `dotsengine-app.js`; Cast build is `dotsengine_2.html`; `dotsengine.html` (Band build) kept unchanged. Directive 1 exception recorded in Revision note 5.1 | Owner request |
| 2026-10-31 | Owner request: "just work", a functional Fourier-based discovery pass now. The Lab (Task D.1) and Gate A were not built first; the gates are unmeasured | Owner request |
| 2026-11-03 | The guide is split: Section 0 stays in `dotsengine_portable_engine_guide.md`; Sections 1 to 24 live in `guide/` and are loaded only when needed. Section 24 records the desktop stem expansion plan; implementation has not started | Owner request |
| 2026-11-03 | Owner goal is isolating **arbitrary instruments**. Fixed 4/6-stem Demucs separation is a speed fallback, not the goal. Section 24 is revised to text-queried separation, with a CPU/quality feasibility spike before app code | Owner statement |
| 2026-11-03 | The existing 4-stem desktop app is recorded as the working baseline: built, and confirmed by the owner on 2026-11-01 (install, start, scan, playback, scope grid). It is exempt from Directive 14 because it runs `demucs-onnx` and downloads `htdemucs` weights once; the exemption is stated in `dotsengine-desktop` and `.github/copilot-instructions.md`, and Section 24.10 | Owner result (2026-11-01), recorded from `desktop/README.txt` |
| 2026-11-03 | Authorized the incomplete-cache quarantine rename: a broken `<sha>` folder is renamed to `<sha>.incomplete-<timestamp>` before publishing a new scan. Nothing is deleted | Owner authorization |
| 2026-11-03 | The 4-stem app is archived at `Dump/4 stem separation Hdemucs/`. The active app is `any-instrument/`, with skill `dotsengine-any-instrument`; skill `dotsengine-desktop` is marked archived | Owner statement |
| 2026-11-03 | Authorized Phase 1 of `any-instrument/` (provider boundary, query-keyed cache, job runner, CLI) before the Phase 0 spike result. Phase 1 makes no claim that AudioSep works; the spike still decides the model and gates the UI | Owner authorization |
| 2026-11-03 | Owner asked the agent to perform the `separator/` setup because the manual steps were failing. The agent may create `separator/.venv`, install the CPU PyTorch and AudioSep dependencies, clone AudioSep and download the checkpoints. This overrides, for setup only, the earlier "agents never install or run separator/" rule. Running real audio and judging quality remain owner actions | Owner request |
| 2026-11-10 | Owner asked the agent to "run Phase 0". The agent installed the separator environment, downloaded and hash-verified both checkpoints, and ran five AudioSep queries on one 30 s clip. Measured 58 to 61 s wall and 6.9 GB peak RAM per query, inside the preferred gate. The owner has not judged the audio yet; the `bass` query looks wrong | Owner request |

**Open decisions:** whether the Phase 0 quality passes after the owner listens to `separator/out/*`; what to do about the mono output and the suspicious `bass` query; the order of work after Gate A; whether the heavy provider or the naming layer is built; the default visual choices of Section 19.3; when Phase 2 (query UI) starts; whether the vocabulary sweep (Section 24.6) is built; a real limiter and the remaining archived-app items (Section 24.12).
