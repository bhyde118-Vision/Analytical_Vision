"""PyInstaller entry point for the Windows Service body (AlocityLinkService.exe).

Started with no arguments by the Service Control Manager, which is how the wrapper knows
to hand control to the service dispatcher rather than parse a command line.
"""

import multiprocessing
import sys

from alocity_link.service.windows_service import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
