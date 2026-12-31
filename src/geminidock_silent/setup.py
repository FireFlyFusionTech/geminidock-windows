"""Preview and reversibly register one workspace-scoped stdio MCP service."""

import argparse
import json
import math
import re
import sys
import time
from pathlib import Path
from uuid import uuid4

from .contracts import DockError, digest, encode, parse, request_pin
from .db import identity, local_dir
from .lease import mutex
from .sessions import backend, validate_lab
from .workspace import atomic_write, guarded, read_file, reject_constant, sha

NAME = "geminidock-silent"
CONFLICTS = {"gemini-app", "geminidock", "geminidock-win"}


def unique_keys(items):
    data = {}
    for key, value in items:
        if key in data:
            raise DockError("DUPLICATE_CONFIG_KEY")
        data[key] = value
    return data


def config(raw):
    if raw is None or not raw.strip():
        return {}
    try:
        value = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=unique_keys,
            parse_constant=reject_constant,
        )
    except (ValueError, UnicodeError):
        raise DockError("INVALID_CONFIG") from None
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("mcpServers", {}), dict)
        or any(not isinstance(s, dict) for s in value.get("mcpServers", {}).values())
    ):
        raise DockError("INVALID_CONFIG")
    return value


def data_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def check_writers(servers):
    if any(k.casefold() in CONFLICTS and v.get("disabled") is not True for k, v in servers.items()):
        raise DockError("OTHER_DESKTOP_WRITER")


def snapshot(path):
    try:
        return read_file(path)[0]
    except FileNotFoundError:
        return None


def fingerprint(raw):
    return sha(raw) if raw is not None else "absent"


def swap(path, before, after):
    if snapshot(path) != before:
        raise DockError("CONFIG_CHANGED")
    if after is None:
        path.unlink()
    else:
        atomic_write(path, after)
    if snapshot(path) != after:
        raise DockError("CONFIG_VERIFY_FAILED")


def registration(lab, installation, *, restricted):
    launcher = Path(__file__).resolve().parents[2] / "tools" / "run_host.py"
    if not launcher.is_file():
        raise DockError("CHECKOUT_REQUIRED")
    args = [
        "-I",
        "-B",
        "-X",
        "utf8",
        "-u",
        str(launcher),
        "serve",
        str(lab),
        "--refresh",
        "bounded",
        "--handoff",
        "--installation",
        installation,
    ]
    if restricted:
        args.append("--restricted")
    tools = ["dispatch", "followup", "status"]
    return dict(
        command=str(Path(sys.executable).resolve()),
        args=args,
        enabledTools=tools,
        tools={k: {"eager": True} for k in tools},
        timeoutSeconds=150,
    )


class Workspace:
    def __init__(self, lab):
        self.lab = lab
        self.target = guarded(lab, "host/.agents/mcp_config.json")
        self.record = guarded(lab, "admin/active.json")
        self.backups = guarded(lab, "admin/backups")

    def current(self):
        raw = snapshot(self.record)
        if raw is None:
            return None
        obj = json.loads(raw)
        if (
            not isinstance(obj, dict)
            or obj.get("target") != str(self.target)
            or not isinstance(obj.get("id"), str)
            or not re.fullmatch("[a-f0-9]{32}", obj["id"])
        ):
            raise DockError("INSTALLATION_MISMATCH")
        return obj

    def active(self, installation=None, *, removing=False):
        saved = self.current()
        if not saved or (installation and saved["id"] != installation):
            raise DockError("INSTALLATION_INACTIVE")
        servers = config(snapshot(self.target)).get("mcpServers", {})
        if not removing:
            check_writers(servers)
        entry = servers.get(NAME)
        if not entry or digest(entry) != saved["entry"]:
            raise DockError("ENTRY_CHANGED")
        return entry

    def apply(self, *, preview, restricted=True):
        if self.lab.name.startswith("gd-m6-") and not restricted:
            raise DockError("RESTRICTED_INSTALLATION_REQUIRED")
        raw = snapshot(self.target)
        obj = config(raw)
        servers = obj.setdefault("mcpServers", {})
        check_writers(servers)
        prev = self.current()
        if prev:
            self.active()
            if prev["entry"] != digest(registration(self.lab, prev["id"], restricted=restricted)):
                raise DockError("INSTALLATION_MISMATCH")
            return {"action": "unchanged", "id": prev["id"]}
        if any(k.casefold() == NAME for k in servers):
            raise DockError("SERVICE_NAME_TAKEN")
        token = uuid4().hex
        entry = registration(self.lab, token, restricted=restricted)
        servers[NAME] = entry
        data = data_bytes(obj)
        summary = dict(
            action="preview" if preview else "installed",
            service=NAME,
            scope="host/.agents/mcp_config.json",
            existing=len(servers) - 1,
            before=fingerprint(raw),
            restricted=restricted,
            tools=entry["enabledTools"],
        )
        if preview:
            return summary
        folder = guarded(self.backups, token)
        folder.mkdir(parents=True, exist_ok=False)
        if raw is not None:
            atomic_write(folder / "before.bin", raw)
            if snapshot(folder / "before.bin") != raw:
                raise DockError("BACKUP_FAILED")
        saved = dict(
            id=token,
            target=str(self.target),
            before=fingerprint(raw),
            after=sha(data),
            entry=digest(entry),
            restricted=restricted,
            created_directory=not self.target.parent.exists(),
        )
        atomic_write(folder / "receipt.json", data_bytes(saved))
        if json.loads(read_file(folder / "receipt.json")[0]) != saved:
            raise DockError("BACKUP_FAILED")
        atomic_write(self.record, data_bytes(saved))
        try:
            swap(self.target, raw, data)
            self.active(token)
        except Exception:
            if snapshot(self.target) == raw:
                self.record.unlink(missing_ok=True)
            raise
        return dict(summary, id=token, after=sha(data))

    def rollback(self):
        saved = self.current()
        if not saved:
            return {"action": "inactive"}
        folder = guarded(self.backups, saved["id"])
        if json.loads(read_file(guarded(folder, "receipt.json"))[0]) != saved:
            raise DockError("BACKUP_CHANGED")
        raw = snapshot(self.target)
        before = snapshot(guarded(folder, "before.bin"))
        if fingerprint(before) != saved["before"]:
            raise DockError("BACKUP_CHANGED")
        if fingerprint(raw) == saved["before"]:
            restored = raw
        else:
            self.active(saved["id"], removing=True)
            restored = before
            if fingerprint(raw) != saved["after"]:
                obj = config(raw)
                del obj["mcpServers"][NAME]
                restored = data_bytes(obj)
            swap(self.target, raw, restored)
        self.record.unlink()
        if saved["created_directory"] and restored is None:
            try:
                self.target.parent.rmdir()
            except OSError:
                pass
        return dict(
            action="rolled_back",
            id=saved["id"],
            after=fingerprint(restored),
            exact=fingerprint(restored) == saved["before"],
        )


def read_approval(lab, request_id):
    """Parse and validate the same local grant at admission and before UI writes."""
    try:
        plan = json.loads(
            read_file(guarded(lab, "admin/requests.json"))[0],
            object_pairs_hook=unique_keys,
            parse_constant=reject_constant,
        )
        if (
            not re.fullmatch("[a-f0-9]{32}", plan["installation"])
            or type(plan["expires"]) not in (int, float)
            or not math.isfinite(plan["expires"])
            or plan["expires"] <= time.time()
            or not re.fullmatch("[a-f0-9]{64}", plan["pins"][request_id])
        ):
            raise DockError("REQUEST_NOT_APPROVED")
        return plan
    except (OSError, ValueError, OverflowError, TypeError, AttributeError, KeyError, DockError):
        raise DockError("REQUEST_NOT_APPROVED") from None


def update_approval(cfg, db, tool=None, request=None):
    """Replace a single short-lived admission under the setup lock. No queue operation."""
    saved = cfg.current()
    if "--restricted" not in cfg.active()["args"]:
        raise DockError("RESTRICTED_INSTALLATION_REQUIRED")
    pins = {}
    expires = 0
    if tool is not None:
        raw = json.loads(
            read_file(request)[0], object_pairs_hook=unique_keys, parse_constant=reject_constant
        )
        args = parse(tool, raw)
        with db.tx() as c:
            project = c.execute(
                "SELECT project FROM projects WHERE profile=? AND identity=?",
                ("m4", identity(local_dir(args.dir))),
            ).fetchone()
        if not project:
            raise DockError("PROJECT_NOT_ALLOWED")
        canonical = args.canonical(project["project"])
        pins[args.request_id] = request_pin(args)
        expires = time.time() + 330
    plan = dict(installation=saved["id"], pins=pins, expires=expires)
    if pins and db.layout:
        from .witness import current

        db.layout.project(args.dir)
        plan["witness"] = current(cfg.lab)
        plan["request_hash"] = digest(list(canonical))
    atomic_write(guarded(cfg.lab, "admin/requests.json"), encode(plan).encode())
    return dict(action="approved" if pins else "revoked", pins=pins, expires=expires)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "action", choices=("preview", "install", "doctor", "rollback", "approve", "revoke")
    )
    ap.add_argument("lab", type=Path)
    ap.add_argument("--tool", choices=("dispatch", "followup"))
    ap.add_argument("--request", type=Path, help="Operator-reviewed JSON arguments for one write.")
    ap.add_argument(
        "--allow-registered-projects",
        action="store_true",
        help="Allow unpinned requests for registered projects. Default requires a local request plan.",
    )
    opts = ap.parse_args()
    approval = opts.action == "approve"
    if (opts.tool is not None) != approval or (opts.request is not None) != approval:
        ap.error("approve requires --tool and --request, other actions accept neither")
    if opts.allow_registered_projects and opts.action not in ("preview", "install"):
        ap.error("--allow-registered-projects applies to preview and install only")
    try:
        validate_lab(opts.lab)
        cfg = Workspace(opts.lab)
        with mutex(opts.lab):
            # The receipt must remain usable even if the state disk is damaged.
            if opts.action != "rollback":
                db = backend(opts.lab)
            if opts.action == "rollback":
                result = cfg.rollback()
            elif opts.action in ("approve", "revoke"):
                result = update_approval(cfg, db, opts.tool, opts.request)
            else:
                state = db.check()
                if opts.action == "doctor":
                    if cfg.current():
                        cfg.active()
                    with db.tx() as c:
                        rows = c.execute(
                            "SELECT stage,count(*) AS n FROM tasks GROUP BY stage"
                        ).fetchall()
                        count = c.execute("SELECT count(*) FROM projects").fetchone()[0]
                    result = dict(
                        mode=db.mode,
                        installed=bool(cfg.current()),
                        projects=count,
                        pause=state["pause"],
                        worker=bool(state["owner"]),
                        stages={r[0]: r[1] for r in rows},
                    )
                    if db.layout:
                        from .witness import current

                        result["automatic_dispatch"] = False
                        result["watch"] = "offline"
                        result["layout"] = "separate"
                        try:
                            db.layout.check()
                        except DockError as exc:
                            result["layout"] = exc.code
                        if sys.platform == "win32":
                            try:
                                current(opts.lab)
                                result["watch"] = "active"
                            except DockError as exc:
                                result["watch"] = exc.code
                else:
                    result = cfg.apply(
                        preview=opts.action == "preview",
                        restricted=not opts.allow_registered_projects,
                    )
        print(encode(result))
    except (OSError, ValueError, DockError) as exc:
        print(encode({"error": getattr(exc, "code", "SETUP_FAILED")}), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
