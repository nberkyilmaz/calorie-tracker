"""Run the command line from the repository root: `python cli.py import`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from calories.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
