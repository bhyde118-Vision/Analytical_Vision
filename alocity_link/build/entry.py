"""PyInstaller entry point. One binary: window, service, or command line.

The routing lives in ``alocity_link.entry`` so it can be tested without building an
executable. This file is only the shim PyInstaller freezes.
"""

import multiprocessing
import sys

from alocity_link.entry import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
