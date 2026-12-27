"""Module entrypoint for ``python -m pycalc``."""

from __future__ import annotations

import sys

from pycalc.cli import main

if __name__ == "__main__":
    sys.exit(main())
