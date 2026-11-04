"""Phase 1 command-line harness for the any-instrument app.

Examples:
  python any-instrument/cli.py --check
  python any-instrument/cli.py --input song.flac --query "saxophone"
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from . import config
from .jobs import SeparationJob
from .providers import CliProvider


def build_parser():
    parser = argparse.ArgumentParser(
        prog="any-instrument",
        description="Isolate one text-queried instrument from one audio file.",
    )
    parser.add_argument("--input", type=Path, help="source audio file")
    parser.add_argument("--query", help='instrument or sound, for example "saxophone"')
    parser.add_argument("--check", action="store_true",
                        help="check the separator paths and exit without running the model")
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--verbose", action="store_true", help="show debug logging")
    parser.add_argument("--python", type=Path, help="separator Python interpreter")
    parser.add_argument("--separator-run", type=Path, help="separator run.py path")
    parser.add_argument("--audiosep-dir", type=Path, help="AudioSep checkout")
    parser.add_argument("--checkpoint", type=Path, help="AudioSep checkpoint")
    parser.add_argument("--config", dest="config_yaml", help="AudioSep YAML config")
    parser.add_argument("--device", help="cpu, cuda, or auto")
    parser.add_argument("--timeout", type=float, help="separator timeout in seconds")
    return parser


def _provider(args):
    return CliProvider(
        python=args.python,
        separator_run=args.separator_run,
        audiosep_dir=args.audiosep_dir,
        checkpoint=args.checkpoint,
        config_yaml=args.config_yaml,
        device=args.device,
        timeout_s=args.timeout,
    )


def _print_check(provider, as_json):
    rows = provider.check_paths()
    if as_json:
        print(json.dumps(
            [{"name": name, "path": str(path), "ok": ok} for name, path, ok in rows],
            indent=2,
        ))
    else:
        for name, path, ok in rows:
            print(f"{'OK     ' if ok else 'MISSING'} {name}: {path}")
    return 0 if all(ok for _, _, ok in rows) else 1


def _emit_result(snapshot, as_json):
    result = snapshot.result
    if as_json:
        payload = {
            "state": snapshot.state,
            "cached": snapshot.cached,
            "key": snapshot.key,
            "error": snapshot.error,
            "folder": str(result.folder) if result else None,
            "target": str(result.target) if result else None,
            "residual": str(result.residual) if result else None,
            "meta": result.meta if result else None,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return

    if snapshot.state != "done" or result is None:
        print(f"{snapshot.state}: {snapshot.error or snapshot.message}", file=sys.stderr)
        return
    label = "cache hit" if snapshot.cached else "separated"
    print(f"{label}: {result.folder}")
    print(f"  target:   {result.target}")
    print(f"  residual: {result.residual}")
    wall = result.meta.get("wall_seconds")
    if wall is not None:
        print(f"  wall:     {wall} s")


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )

    provider = _provider(args)
    if args.check:
        return _print_check(provider, args.json)

    missing = [name for name in ("input", "query") if not getattr(args, name)]
    if missing:
        parser.error("--input and --query are required unless --check is used")

    source = args.input.expanduser()
    if not source.is_file():
        parser.error(f"input not found: {source}")

    job = SeparationJob(source, args.query, provider=provider).start()
    shown = None
    try:
        while True:
            snapshot = job.snapshot()
            line = (snapshot.state, snapshot.stage, snapshot.message)
            if line != shown and not args.json:
                print(f"[{snapshot.state}] {snapshot.stage}: {snapshot.message}",
                      file=sys.stderr, flush=True)
                shown = line
            if job.wait(config.POLL_INTERVAL_S):
                break
    except KeyboardInterrupt:
        job.cancel()
        job.wait(10.0)
        print("cancelled", file=sys.stderr)
        return 2

    snapshot = job.snapshot()
    _emit_result(snapshot, args.json)
    if snapshot.state == "done":
        return 0
    if snapshot.state == "cancelled":
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
