"""Short SQLite transactions. Init is the only operation allowed to create a database."""

import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .contracts import DockError, digest

SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE worker_state (
 id INTEGER PRIMARY KEY CHECK(id=1), epoch INTEGER NOT NULL DEFAULT 0,
 owner TEXT, heartbeat REAL, pause TEXT, guard INTEGER NOT NULL DEFAULT 0
);
INSERT INTO worker_state(id) VALUES(1);
CREATE TABLE projects(
 project TEXT PRIMARY KEY, profile TEXT NOT NULL, path TEXT UNIQUE NOT NULL,
 identity TEXT UNIQUE NOT NULL, account TEXT NOT NULL
);
CREATE TABLE sessions(
 conv_id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects,
 account TEXT NOT NULL, route TEXT, binding TEXT NOT NULL,
 active TEXT UNIQUE, last_ready TEXT, last_turn_hash TEXT, revision INTEGER NOT NULL DEFAULT 0,
 UNIQUE(account,route)
);
CREATE TABLE tasks(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL UNIQUE,
 conv_id TEXT NOT NULL REFERENCES sessions, parent TEXT REFERENCES tasks(task_id),
 marker TEXT UNIQUE NOT NULL, body TEXT NOT NULL, prompt TEXT NOT NULL, prompt_hash TEXT NOT NULL,
 inputs TEXT NOT NULL, timeout_min REAL NOT NULL, expires REAL NOT NULL, deadline REAL,
 stage TEXT NOT NULL DEFAULT 'QUEUED', delivery TEXT NOT NULL DEFAULT 'NOT_SENT',
 output_state TEXT NOT NULL, reason TEXT, epoch INTEGER, version INTEGER NOT NULL DEFAULT 0,
 updated REAL NOT NULL, baseline TEXT, answer TEXT, manifest TEXT, repeat_of TEXT REFERENCES tasks(task_id)
);
CREATE UNIQUE INDEX one_live ON tasks(conv_id) WHERE stage NOT IN ('COMPLETED','FAILED','ABANDONED');
CREATE INDEX pending ON tasks(stage,seq);
CREATE TABLE requests(
 request_id TEXT PRIMARY KEY, request_hash TEXT NOT NULL, intent_hash TEXT NOT NULL,
 task_id TEXT NOT NULL UNIQUE REFERENCES tasks(task_id), created REAL NOT NULL
);
CREATE INDEX intents ON requests(intent_hash);
CREATE TABLE repeat_permits(
 request_id TEXT PRIMARY KEY, original TEXT NOT NULL REFERENCES tasks(task_id), expires REAL NOT NULL
);
CREATE TABLE send_intents(
 task_id TEXT PRIMARY KEY REFERENCES tasks(task_id), owner_epoch INTEGER NOT NULL,
 route_before TEXT, composer_hash TEXT NOT NULL, guard_generation INTEGER NOT NULL,
 armed_at REAL NOT NULL, returned REAL, observed REAL
);
CREATE TRIGGER permanent_fence BEFORE DELETE ON send_intents BEGIN
 SELECT RAISE(ABORT,'permanent fence'); END;
CREATE TRIGGER immutable_fence BEFORE UPDATE OF task_id,owner_epoch,route_before,
 composer_hash,guard_generation,armed_at ON send_intents BEGIN
 SELECT RAISE(ABORT,'immutable fence'); END;
CREATE TRIGGER no_rewind BEFORE UPDATE OF delivery,stage ON tasks
 WHEN (OLD.delivery='CONFIRMED' AND NEW.delivery!='CONFIRMED')
 OR (EXISTS(SELECT 1 FROM send_intents WHERE task_id=NEW.task_id)
 AND (NEW.delivery='NOT_SENT' OR NEW.stage IN ('QUEUED','PREPARING','EDITING','DRAFT_VERIFIED')))
 OR OLD.stage IN ('COMPLETED','FAILED','ABANDONED')
 BEGIN SELECT RAISE(ABORT,'illegal transition'); END;
CREATE TABLE events(
 seq INTEGER PRIMARY KEY, task_id TEXT REFERENCES tasks(task_id), at REAL NOT NULL,
 epoch INTEGER, event TEXT NOT NULL, reason TEXT
);
PRAGMA user_version=1;
COMMIT;
"""
TERMINAL = ("FAILED", "COMPLETED", "ABANDONED")


def uid(prefix):
    return prefix + uuid4().hex


def default_home():
    return Path(os.getenv("LOCALAPPDATA", Path.home() / ".local" / "state")) / "GeminiDockSilent"


def event(c, task_id, now, name, reason=None):
    c.execute(
        """INSERT INTO events(task_id,at,epoch,event,reason)
              SELECT ?,?,epoch,?,? FROM worker_state WHERE id=1""",
        (task_id, now, name, reason),
    )


def identity(path):
    info = path.stat()
    return f"{info.st_dev}:{info.st_ino}"


def local_dir(path):
    path = Path(path)
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
        raise DockError("INVALID_PROJECT")
    try:
        path = path.resolve(strict=True)
        if not path.is_dir() or path == path.parent or str(path).startswith(("\\\\", "//")):
            raise DockError("INVALID_PROJECT")
        return path
    except (ValueError, RuntimeError, OSError):
        raise DockError("INVALID_PROJECT") from None


class Database:
    application_id = 0
    mode = "simulation"

    def artifacts(self, t):
        from .workspace import Artifacts

        return Artifacts(self.home, t["task_id"])

    def __init__(self, home=None, *, clock=time.time, busy=2):
        self.home = Path(home or default_home()).resolve()
        self.path = self.home / "state.db"
        self.clock = clock
        self.busy = busy

    def initialize(self):
        self.home.mkdir(parents=True, exist_ok=True)
        if not self.path.exists() and any(self.home.iterdir()):
            raise DockError("RECOVERY_REQUIRED", next_action="REVIEW")
        # Never erase a damaged/partial installation, even on explicit re-init.
        try:
            self.path.touch(exist_ok=False)
        except FileExistsError:
            raise DockError("ALREADY_INITIALIZED") from None
        with self.connect(init=True) as c:
            c.execute("PRAGMA journal_mode=DELETE")
            c.executescript(
                SCHEMA.replace(
                    "PRAGMA user_version=1;",
                    f"PRAGMA application_id={self.application_id}; PRAGMA user_version=1;",
                )
            )

    @contextmanager
    def connect(self, *, init=False):
        try:
            c = sqlite3.connect(
                self.path.as_uri() + "?mode=rw", uri=True, timeout=self.busy, isolation_level=None
            )
            try:
                c.row_factory = sqlite3.Row
                c.execute("PRAGMA foreign_keys=ON")
                c.execute("PRAGMA synchronous=EXTRA")
                if not init and c.execute("PRAGMA user_version").fetchone()[0] != 1:
                    raise DockError("STORAGE_VERSION", next_action="REVIEW")
                if (
                    not init
                    and c.execute("PRAGMA application_id").fetchone()[0] != self.application_id
                ):
                    raise DockError("BACKEND_MISMATCH", next_action="REVIEW")
                yield c
            finally:
                c.close()
        except sqlite3.Error as exc:
            err = getattr(exc, "sqlite_errorcode", 0) & 255
            code = {
                sqlite3.SQLITE_BUSY: "STORAGE_BUSY",
                sqlite3.SQLITE_LOCKED: "STORAGE_BUSY",
                sqlite3.SQLITE_FULL: "STORAGE_FULL",
            }.get(err, "STORAGE_UNAVAILABLE")
            raise DockError(code, next_action="REVIEW") from exc

    @contextmanager
    def tx(self, *, write=False):
        with self.connect() as c:
            if not write:
                c.execute("PRAGMA query_only=ON")
            c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield c
            c.commit()

    def register(self, profile, path, *, account="mock-account"):
        path = local_dir(path)
        if path.is_relative_to(self.home) or self.home.is_relative_to(path):
            raise DockError("HOME_OVERLAP")
        key = identity(path)
        project = digest([os.path.normcase(str(path)), key])
        with self.tx(write=True) as c:
            prior = c.execute(
                "SELECT * FROM projects WHERE identity=? OR path=?", (key, str(path))
            ).fetchone()
            if prior:
                if (
                    prior["profile"] == profile
                    and prior["project"] == project
                    and prior["account"] == account
                ):
                    return project
                raise DockError("PROJECT_CONFLICT")
            for p in c.execute("SELECT path FROM projects"):
                other = Path(p["path"])
                if path.is_relative_to(other) or other.is_relative_to(path):
                    raise DockError("PROJECT_OVERLAP")
            c.execute(
                "INSERT INTO projects VALUES(?,?,?,?,?)",
                (project, profile, str(path), key, account),
            )
        return project

    def check(self):
        with self.tx() as c:
            if (
                c.execute("PRAGMA quick_check").fetchone()[0] != "ok"
                or c.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise DockError("STORAGE_UNAVAILABLE", next_action="REVIEW")
            return dict(c.execute("SELECT * FROM worker_state").fetchone())
