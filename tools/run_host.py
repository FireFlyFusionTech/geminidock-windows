"""Absolute, isolated checkout entrypoint for Antigravity's stdio server."""

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    project = Path(__file__).resolve().parents[1]
    paths = [str(project / "src")]
    optional = project / ".lab" / "m3-deps"
    if optional.is_dir():
        paths.append(str(optional))
    sys.path[:0] = paths
    os.environ["PYTHONPATH"] = os.pathsep.join(paths)
    os.environ["PYTHONUTF8"] = "1"

    from geminidock_silent.sessions import main

    main()
