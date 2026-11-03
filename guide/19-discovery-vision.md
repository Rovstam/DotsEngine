## 19. Source Discovery: Vision and Scope

### 19.1 What the user experiences
1. The owner loads a song and presses **Analyze**. A progress bar runs while the engine listens to the whole song once.
2. The **cast** appears: one entity per discovered sound source. Each has an id, a color, a position that reflects its timbre, and (only when available) a label with a confidence.
3. The owner presses Play. The original mix plays. Entities pulse with their own loudness and rhythm, are **born** when their source first enters the song, and fade when it leaves.
4. Nothing is hand-configured per song. A different song produces a different cast.

### 19.2 Promised and not promised
| Promised | Not promised |
| ----- | ----- |
| Finds distinct recurring sound sources in this song, with no fixed list | Finding every instrument, or exactly one entity per physical instrument |
| Each source has its own activity over time and measurable timbre | Clean audio separation (overlapping harmonics, chords and reverb can merge or split sources) |
| Works offline and runs the same way in any host | Real-time analysis of live input in Cast mode |
| Reports measured quality (Section 22) | Names for every source |

### 19.3 "The Cast" visual language (mapping layer, Section 11 rules apply)
These are defaults, tunable, and live in the mapping layer and the renderer, never in the core.
* **Entity = a swarm of dots.** Count and radius follow the entity's normalized level (the shared slow peak of Section 11 applies across entities).
* **Position:** horizontal from the spectral centroid on a log scale (low sources left, bright sources right); vertical from sustain versus percussiveness (sustained sources high, percussive low).
* **Color:** hue from the centroid; saturation from spectral flatness (noisy sources desaturate).
* **Motion:** an onset sends a pulse through the swarm and nudges the dots outward, then they relax.
* **Birth:** dots emerge from the swarm center over about $300\text{ ms}$ when the entity is born. **Death:** the swarm fades over about $600\text{ ms}$ after the entity has been inactive for `DISC_DEATH_MS`.
* **Blending:** swarms composite additively where they overlap, so the cast reads as one picture made of parts.
* **Labels:** shown only when the entity has a label above the owner-set confidence threshold.
* **Other outputs:** the same entities may drive 3D scenes, waves or video. Nothing here is specific to Canvas 2D.

### 19.4 UI additions (Phase D)
**Analyze** button, progress bar with percentage, **Cancel**, a mode switch **Cast / Bands**, and a status line for the Section 22.7 messages. No per-entity controls are required.

