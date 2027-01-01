"""Local repository operator CLI. Never starts a desktop, model or MCP service."""

import argparse
import sys
from datetime import datetime
from pathlib import Path

from . import jobs, plans
from .connector import diagnose, summarize_log
from .contracts import DockError, encode
from .managed import SessionQueue
from .packets import SIZES
from .sessions import backend


def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest="action", required=True)
    p = commands.add_parser("diagnose", help="Only collect allowlisted connector events")
    p.add_argument("--log", type=Path, required=True)
    p.add_argument("--lab", type=Path)
    p.add_argument("--task-id")
    p.add_argument("--start", type=datetime.fromisoformat)
    p.add_argument("--end", type=datetime.fromisoformat)
    for name, help_text in [
        ("plan", "Inspect a Git worktree and freeze a new private job"),
        ("prepare", "Prepare one registered M6 request, without approval or dispatch"),
        ("status", "Find the original request and show verified progress"),
        ("collect", "Accept the completed M6 result after independent verification"),
        ("supplement", "Explicitly add local files to a verified context request"),
        ("export", "Prepare an offline input folder, without network access"),
        ("import-result", "Validate one offline answer against the outstanding export"),
        ("report", "Recheck accepted results and return ordered findings"),
    ]:
        p = commands.add_parser(name, help=help_text)
        p.add_argument("--job", type=Path, required=True, help="Absolute private job directory")
        if name == "plan":
            p.add_argument("--repo", type=Path, required=True)
            p.add_argument("--task", required=True, help="One-line task")
            p.add_argument(
                "--include", action="append", default=[], help="Case-sensitive path glob"
            )
            p.add_argument("--extra", action="append", default=[], help="Explicit relative file")
            p.add_argument("--focus", action="append", default=[])
            p.add_argument("--symbol", dest="symbols", action="append", default=[])
            p.add_argument("--changed", action="store_true")
            p.add_argument("--limit", type=int, default=64, help="Focused selection only")
            p.add_argument("--part-kib", type=int, default=32, choices=SIZES)
            p.add_argument("--batch-size", type=int, default=2, choices=range(1, 5))
            p.add_argument("--patch", action="store_true")
        elif name == "prepare":
            p.add_argument("--lab", type=Path, required=True)
            p.add_argument("--project", type=Path, required=True)
            choice = p.add_mutually_exclusive_group()
            choice.add_argument("--followup", dest="choice", action="store_const", const="followup")
            choice.add_argument(
                "--new-session", dest="choice", action="store_const", const="dispatch"
            )
        elif name == "supplement":
            p.add_argument("--extra", dest="names", required=True, action="append")
        elif name == "import-result":
            p.add_argument("--result", type=Path, required=True)
    return ap


def run(opts):
    if opts.action != "diagnose":
        function = {
            "plan": plans.create,
            "prepare": jobs.prepare,
            "status": jobs.status,
            "collect": jobs.collect,
            "export": jobs.prepare,
            "import-result": jobs.import_result,
            "supplement": jobs.supplement,
            "report": jobs.report,
        }[opts.action]
        return function(**{k: v for k, v in vars(opts).items() if k != "action"})
    if opts.lab and opts.task_id and not (opts.start or opts.end):
        return diagnose(SessionQueue(backend(opts.lab), "m4"), opts.task_id, opts.log)
    if opts.start and opts.end and not (opts.lab or opts.task_id):
        return summarize_log(opts.log, opts.start.timestamp(), opts.end.timestamp())
    raise DockError("INVALID_INTERVAL")


def main():
    opts = parser().parse_args()
    try:
        print(encode(run(opts)))
    except DockError as exc:
        print(encode(exc.payload()), file=sys.stderr)
        raise SystemExit(1) from None
    except (OSError, ValueError, OverflowError):
        print(encode({"error": "LOCAL_DATA_UNAVAILABLE"}), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
