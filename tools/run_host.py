"""Absolute, isolated checkout entrypoint for Antigravity's stdio server."""

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    project = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(project))
    os.environ["PYTHONPATH"] = str(project)
    os.environ["PYTHONUTF8"] = "1"

    from src.sessions import main

    main()
