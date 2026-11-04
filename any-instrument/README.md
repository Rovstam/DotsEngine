# DotsEngine Any Instrument (Phase 1)

Text-queried instrument isolation. The app asks an external separator for one
instrument described in words and stores the **target** and the **residual**.

**Status:** Phase 1 implemented, not run. There is no UI yet. The audio model is
not installed or tested; Phase 0 is the owner-run AudioSep spike in `separator/`
(see `separator/README.md`). Agents never run the model or the separator; they may
run the headless tests here.

## What exists

- `any_instrument/providers.py`: the provider boundary. `CliProvider` starts
  `separator/run.py` in the separator's Python environment, parses JSON stage
  lines, supports cancel and timeout, and verifies `target.flac`,
  `residual.flac` and `meta.json`.
- `any_instrument/cache.py`: query-keyed cache and atomic publish.
- `any_instrument/jobs.py`: one background `SeparationJob` (hash, cache check,
  run, publish, error/cancel cleanup).
- `any_instrument/cli.py` plus `cli.py`: the Phase 1 command-line harness.
- `any_instrument/config.py`: every path, model name, timeout and cache rule.

Not built yet: the query UI (Phase 2), the vocabulary sweep (Phase 3) and
multiple instruments on the residual (Phase 4).

## Requirements

- The app runs on **Python 3.14** and imports only the standard library.
- The separator runs in its own **Python 3.11 or 3.12** environment. Follow
  `separator/README.md`, then make sure `separator/.venv` exists.
- Set `DOTSEPARATOR_PYTHON` if the separator interpreter is elsewhere.

## Use

From the repository root:

```powershell
python any-instrument/cli.py --check
```

`--check` only looks at paths. It does not import PyTorch or run the model. It
reports the separator interpreter, `separator/run.py`, the AudioSep checkout and
the checkpoint.

```powershell
python any-instrument/cli.py --input "C:\path\song.flac" --query "saxophone"
```

Optional: `--device cpu`, `--timeout 900`, `--json`, `--verbose`, and overrides
`--python`, `--separator-run`, `--audiosep-dir`, `--checkpoint`, `--config`.

The provider command is:

```text
<separator python> separator/run.py --input <song> --query <text> --out <temp> ...
```

The CLI prints stage lines on stderr and the result on stdout. `--json` prints
one machine-readable object.

## Cache

- Root: `%LOCALAPPDATA%\DotsEngine\any-instrument\cache\` on Windows.
- Key: `sha256(canonical JSON of {source_sha256, normalized query, params})`.
- `params` includes the provider, model, checkpoint and AudioSep config. Device
  is excluded, so the same separation is reused across CPU/GPU.
- A hit needs `target.flac`, `residual.flac` and `meta.json`.
- Results are written to a `.tmp-` folder, then published with one `os.replace`.
- An incomplete final folder is renamed to `<key>.incomplete-<timestamp>`, never
  deleted. A complete folder is never overwritten.

## Sample rate

AudioSep infers at 32 kHz. `separator/run.py` resamples the target back to the
source rate and writes `residual = mix - target` at the same length. The app
stores exactly what the provider produced; it does not resample again.

## Tests

Headless tests use only the standard library:

```powershell
cd any-instrument
python -m unittest discover -s tests -v
```

The tests do not install or run AudioSep. They use a fake separator script and a
temporary cache root.

## Rules

- No PyTorch, model weights or network code in this folder.
- Never delete a finished cache folder. Only a job's own `.tmp-` folder may be
  removed.
- Audio is never uploaded.
- The owner runs real audio and the spike; agents only run the headless tests.
