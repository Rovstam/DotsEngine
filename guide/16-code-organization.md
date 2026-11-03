## 16. Code Organization Inside the Single File

The `<script>` section order, each part under a banner comment such as `// ===== 3. CORE =====`:

1. **CONSTANTS**: every value from Section 4 and the Engine Constants table.
2. **STATE**: host and UI state only (never core state).
3. **CORE**: the portable engine (Section 10). Obeys Directive 4. Defined as a self-contained function so it can be serialized into the worklet and copied into other projects. It receives every constant through its `config` argument and never reads the CONSTANTS block.
4. **FRAME + MAPPING**: Frame helpers (Section 9) and the mapping layer (Section 11).
5. **BROWSER INPUT ADAPTER**: audio element, Web Audio reference graph, AudioWorklet loader, `frameFromAnalysers()`.
6. **RENDER ADAPTER**: canvas sizing, render modes, `draw()` (Frames only).
7. **EXPORT ADAPTERS**: offline bake, conformance export, optional WebSocket stream.
8. **UI**: event handlers, status messages, file loading.
9. **SELF-TEST**: reference signals, leakage test, parity test.
10. **BOOT**: wiring and initialization.

Comment the *why* for anything related to Web Audio gotchas and for every place where the core avoids browser APIs.

