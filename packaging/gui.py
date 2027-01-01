"""PyInstaller entry point for the local browser app."""

import os
import sys

from messy_data.app import main


if __name__ == "__main__":
    # Keep bundled libraries out of the system browser's search path.
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        import ctypes

        if not ctypes.windll.kernel32.SetDllDirectoryW(None):
            raise ctypes.WinError()
    elif sys.platform == "linux" and getattr(sys, "frozen", False):
        if "LD_LIBRARY_PATH_ORIG" in os.environ:
            os.environ["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH_ORIG"]
        else:
            os.environ.pop("LD_LIBRARY_PATH", None)
    raise SystemExit(main())
