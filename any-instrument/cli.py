"""Launcher so the hyphenated folder does not need to be on sys.path."""
from any_instrument.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
