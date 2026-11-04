"""DotsEngine desktop: music file in, cached stems out, per-stem oscilloscope grid."""
import logging
import sys


def setup_logging():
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


def main():
    setup_logging()
    from PySide6.QtWidgets import QApplication

    from ui import MainWindow

    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    if len(sys.argv) > 1:
        window.open_path(sys.argv[1])
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
