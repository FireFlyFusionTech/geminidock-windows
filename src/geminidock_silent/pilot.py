"""Compatibility entry point for the standalone M3 trial in a source checkout."""

from pathlib import Path
from runpy import run_path


def main():
    source = Path(__file__).resolve().parents[1]
    script = source.parent / "tests" / "functional" / "m3_pilot.py"
    if source.name != "src" or not script.is_file():
        raise SystemExit("The M3 trial requires a source checkout with its functional tests.")
    run_path(str(script))["main"]()


if __name__ == "__main__":
    main()
