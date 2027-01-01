"""PyInstaller entry point for the CLI and its opt-in snapshot command."""

import sys

from messy_data.__main__ import main
from messy_data.fetch import main as fetch


if __name__ == "__main__":
    if sys.argv[1:2] == ["fetch"]:
        raise SystemExit(fetch(sys.argv[2:]))
    raise SystemExit(main())
