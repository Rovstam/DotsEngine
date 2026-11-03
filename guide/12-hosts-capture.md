## 12. Hosts and Capture Models

Audio capture is the main obstacle for non-browser hosts. Choose the capture model **per host before building an adapter**, and **verify the host's actual audio API** first (this table is guidance, not a verified claim).

| Model | Description | Fits | Limits |
| ----- | ----- | ----- | ----- |
| **A. In-process stream** | The host gives audio blocks to code running inside it. | Browser (AudioWorklet); native or game engines that expose an audio callback or mixer tap (to be verified per engine) | Needs an exposed audio tap |
| **B. Offline bake** | Run the core faster than real time on an audio file and export Frames (Task P.4) as JSON, CSV or keyframes. | Hosts that animate from files or timelines (for example 3D animation tools, video tools) | Not live; but exact and repeatable |
| **C. System loopback + protocol** | A companion native app captures system audio, runs the core, and sends Frames over a network or local protocol (WebSocket, OSC, shared memory). Hosts become visual clients. | Any source and any host that can receive data | OS-specific capture; needs a relay for OSC; not a single HTML file |
| **D. Event metadata only** | Host exposes sound *events* but not waveforms. | Some games | **Cannot** deliver "fine movement of the sound". The engine can only react to event timing and type; do not promise band analysis here |

**Recommended order:** (1) Browser app (Model A) as the reference, (2) Offline bake (Model B), which also serves 3D animation tools by turning Frames into keyframes, (3) a standalone companion app (Model C) when live capture in other hosts is needed, (4) Model D hosts last, and only with reduced expectations.

**Host timing:** Hosts with fixed ticks or frame steps consume Frames by timestamp and interpolate. Do not tie analysis or rendering to the host tick.

**Maintenance:** Every new host adds API and version churn. Add **one host at a time**, each behind the Frame contract, and record it in the changelog.

### Addition: Providers and Offline Pre-Pass

Source Discovery uses capture **Model B** (offline pre-pass, Section 20.5): the whole song is analyzed first, then played back while entities follow a precomputed timeline. Live input (microphone, streams) is not supported in Cast mode and falls back to Band mode.

