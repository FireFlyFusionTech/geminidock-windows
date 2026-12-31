"""Source checkout launcher, safe with python -I; no reliance on host cwd."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from geminidock_silent.mcp_adapter import main

    main()
