"""PyInstaller entry point for the command line (alocity-link.exe)."""

import multiprocessing
import sys

from alocity_link.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
