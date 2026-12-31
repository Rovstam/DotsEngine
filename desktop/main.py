"""DotsEngine desktop: music file in, cached stems out, per-stem oscilloscope grid."""
from __future__ import annotations

import argparse
import logging
import os
import sys


def _ensure_stdio() -> None:
    """Under pythonw.exe on Windows, sys.stdout/sys.stderr can be None; bind them to os.devnull."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def setup_logging() -> None:
    _ensure_stdio()
    import config

    logger = logging.getLogger("dotsengine")
    logger.setLevel(logging.INFO)
    config.LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(config.LOG_PATH, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)

    def log_uncaught(exc_type, exc, tb):
        import traceback

        logger.error("uncaught exception:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))

    sys.excepthook = log_uncaught


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    import config

    parser = argparse.ArgumentParser(description="DotsEngine desktop stem player and oscilloscope")
    parser.add_argument(
        "--model",
        choices=list(config.MODELS),
        default=None,
        help="Initial separation model to select (defaults to saved setting or config.MODEL_NAME)",
    )
    parser.add_argument(
        "song",
        nargs="?",
        default=None,
        help="Optional path to an audio file to open on startup",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    _ensure_stdio()
    args = parse_args(argv)
    setup_logging()

    from PySide6.QtWidgets import QApplication

    from ui import MainWindow

    app = QApplication(sys.argv)
    window = MainWindow(initial_model=args.model)
    window.showMaximized()
    if args.song:
        window.open_path(args.song)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
