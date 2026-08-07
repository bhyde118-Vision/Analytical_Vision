"""PyInstaller entry point for the desktop application (AlocityLink.exe)."""

import multiprocessing
import sys

from alocity_link.gui.main import launch

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(launch())
