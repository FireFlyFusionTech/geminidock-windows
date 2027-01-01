"""Create a named, workspace-only MCP registration without approving any requests."""

import argparse
import asyncio
import json
import os
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

from . import sessions, setup
from .contracts import DockError, encode
from .db import identity
from .isolation import checked, overlap
from .lease import mutex
from .tracing import Trace
from .workspace import guarded, read_file


async def verify():
    """Use the probe only. Starting a live server can wake unfinished work."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    launcher = Path(__file__).resolve().parents[1] / "tools/run_mcp.py"
    params = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-B", "-X", "utf8", "-u", str(launcher), "--probe"],
    )
    async with (
        asyncio.timeout(30),
        stdio_client(params) as (rx, tx),
        ClientSession(rx, tx) as client,
    ):
        await client.initialize()
        tools = await client.list_tools()
        status = await client.call_tool("status", {})
        body = json.loads(status.content[0].text)
        if (
            {t.name for t in tools.tools} != {"dispatch", "followup", "status"}
            or body.get("probe") != "M0_STATUS_OK"
            or body.get("desktop_actions") != 0
        ):
            raise DockError("PROBE_FAILED")
    return body


def location(name, probe):
    if not re.fullmatch("[a-z0-9][a-z0-9-]{0,31}", name):
        raise DockError("INVALID_NAME")
    base = checked(Path(os.environ["LOCALAPPDATA"]))
    prefix = "gd-probe-" if probe else "gd-m6-quick-"
    return guarded(base, f"GeminiDockSilent/workspaces/{prefix}{name}")


def check_mount(lab, mount):
    # Check the whole registry before creating any private files. The desktop
    # handoff subsequently verifies the actual account against its sidebar.
    path = Path(os.environ["LOCALAPPDATA"]) / "Gemini/connected_folders.json"
    try:
        accounts = json.loads(read_file(path)[0])["accounts"]
        roots = [Path(p) for a in accounts.values() for p in a.get("mounted", [])]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise DockError("MOUNTS_UNAVAILABLE") from None
    if any(not root.is_absolute() or overlap(lab, root.resolve()) for root in roots):
        raise DockError("CONTROL_DIRECTORY_EXPOSED")
    if mount not in roots:
        raise DockError("MOUNT_NOT_CONNECTED")


def initialize(lab, mount, project):
    exchange = project.parent
    project.mkdir(parents=True, exist_ok=True)
    opts = SimpleNamespace(project=[project], mount=mount, exchange=exchange, refresh="off")
    with mutex(lab, live=True), redirect_stdout(sys.stderr):
        sessions.initialize(sessions.backend(lab), opts, Trace(lab))


def check_project(lab, mount, project):
    db = sessions.backend(lab)
    if not db.path.exists():
        if db.home.exists() or (lab / "admin/active.json").exists():
            raise DockError("RECOVERY_REQUIRED")
        return False
    db.check()
    db.layout.check()
    if db.layout.mount != mount or db.layout.exchange != project.parent:
        raise DockError("LAYOUT_CHANGED")
    db.layout.project(project)
    with db.tx() as c:
        row = c.execute(
            "SELECT identity FROM projects WHERE profile='m4' AND path=?", (str(project),)
        ).fetchone()
    if not row or row[0] != identity(project):
        raise DockError("PROJECT_CHANGED")
    return True


def link(lab, agent, mount=None, *, preview=False):
    cfg = setup.Workspace(lab, agent)
    result = dict(
        agent=cfg.agent,
        trial=str(lab),
        workspace=str(lab / "host"),
        config=str(cfg.target),
        mode="probe" if cfg.probe else "sessions",
    )
    if cfg.probe:
        if mount:
            raise DockError("PROBE_WITH_MOUNT")
    else:
        if not mount:
            raise DockError("MOUNT_REQUIRED")
        mount = checked(Path(mount))
        check_mount(lab, mount)
        project = guarded(mount, f"{lab.name}-exchange/project")
        result.update(project=str(project), mount=str(mount))
    # Detect conflicts and malformed configuration before initializing a desktop.
    plan = cfg.apply(preview=True)
    if preview:
        if not cfg.probe and lab.exists():
            check_project(lab, mount, project)
        return dict(result, **plan)
    lab.mkdir(parents=True, exist_ok=True)
    with mutex(lab, 5000):
        cfg = setup.Workspace(lab, agent)
        for part in ("host", "admin", "evidence"):
            guarded(lab, part).mkdir(exist_ok=True)
        if not cfg.probe and not check_project(lab, mount, project):
            initialize(lab, mount, project)
            if not check_project(lab, mount, project):
                raise DockError("RECOVERY_REQUIRED")
        return dict(result, **cfg.apply(preview=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "install",
            "doctor",
            "rollback",
            "watch",
            "end",
            "approve",
            "revoke",
            "pause",
            "verify",
        ),
    )
    parser.add_argument("--name", default="main")
    parser.add_argument("--agent", choices=setup.TARGETS)
    parser.add_argument("--mount", type=Path)
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--seconds", type=int, default=820)
    parser.add_argument("--token", type=int)
    parser.add_argument("--tool", choices=("dispatch", "followup"))
    parser.add_argument("--request", type=Path)
    opts = parser.parse_args()
    op = opts.action
    if op == "verify":
        print(encode(asyncio.run(verify())))
        return
    if op != "install" and (opts.dry_run or opts.mount):
        parser.error("--dry-run and --mount apply to install only")
    if opts.probe and op not in ("install", "doctor", "rollback"):
        parser.error("probe workspaces are read-only")
    if op == "approve" and not (opts.tool and opts.request):
        parser.error("approve requires --tool and --request")
    if op == "end" and not (opts.token and opts.token > 0):
        parser.error("end requires a positive --token")
    try:
        lab = location(opts.name, opts.probe)
        if op == "install":
            result = link(lab, opts.agent, opts.mount, preview=opts.dry_run)
        else:
            checked(lab)
            cfg = setup.Workspace(lab, opts.agent)
            cfg.current()
            if op == "rollback":
                with mutex(lab, 5000):
                    result = cfg.rollback()
            elif opts.probe:
                if cfg.current():
                    cfg.active()
                result = dict(
                    agent=cfg.agent,
                    mode="probe",
                    workspace=str(lab / "host"),
                    installed=bool(cfg.current()),
                )
            elif op in ("watch", "end"):
                from .witness import observe

                if op == "end":
                    guarded(lab, f"admin/end-{opts.token}").touch(exist_ok=True)
                    return
                if not 1 <= opts.seconds <= 860:
                    parser.error("expected 1-860 seconds")
                cfg.active()
                return observe(lab, opts.seconds)
            elif op == "pause":
                return sessions.main(["pause", str(lab)])
            else:
                args = [op, str(lab)]
                if op == "approve":
                    args.extend(["--tool", opts.tool, "--request", str(opts.request)])
                return setup.main(args)
        print(json.dumps(result))
    except (DockError, OSError, ValueError, KeyError) as exc:
        print(getattr(exc, "code", str(exc)), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
