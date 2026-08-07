"""``python -m alocity_link`` — the same routing the packaged executable uses.

Running from source and running the shipped binary should not behave differently, so both
go through :func:`alocity_link.entry.main`.
"""

import sys

from .entry import main

if __name__ == "__main__":
    sys.exit(main())
