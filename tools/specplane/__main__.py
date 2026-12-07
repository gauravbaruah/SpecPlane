"""Allow `python -m specplane` alongside the `specplane` console entry point."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__:
    from .cli import main
else:
    ROOT = Path(__file__).resolve().parent
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from cli import main  # type: ignore[no-redef]

if __name__ == "__main__":
    sys.exit(main())
