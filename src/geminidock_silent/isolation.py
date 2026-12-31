"""The M6 control directory is never a project and must be outside all Gemini mounts."""

from dataclasses import dataclass
from pathlib import Path

from .contracts import DockError
from .db import identity, local_dir
from .workspace import guarded


def checked(path):
    path = Path(path)
    if local_dir(path) != path or ".." in path.parts:
        raise DockError("UNSAFE_LAYOUT")
    guarded(Path(path.anchor), path.relative_to(path.anchor).as_posix())
    return path


def overlap(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


@dataclass(frozen=True)
class Layout:
    root: Path
    mount: Path
    exchange: Path
    ids: tuple

    @classmethod
    def create(cls, root, mount, exchange):
        if not mount or not exchange:
            raise DockError("LAYOUT_REQUIRED")
        paths = tuple(checked(p) for p in (root, mount, exchange))
        root, mount, exchange = paths
        if overlap(root, mount) or mount not in exchange.parents:
            raise DockError("UNSAFE_LAYOUT")
        return cls(*paths, tuple(map(identity, paths)))

    def check(self):
        if self != Layout.create(self.root, self.mount, self.exchange):
            raise DockError("LAYOUT_CHANGED")

    def project(self, path):
        self.check()
        if self.exchange not in checked(path).parents:
            raise DockError("PROJECT_NOT_ALLOWED")

    def validate_mounts(self, accounts):
        self.check()
        for data in accounts.values():
            for p in data.get("mounted", []):
                path = Path(p)
                if not path.is_absolute() or overlap(self.root, path.resolve()):
                    raise DockError("CONTROL_DIRECTORY_EXPOSED")

    def save(self, db):
        with db.tx(write=True) as c:
            c.execute(
                "CREATE TABLE boundaries(root TEXT,mount TEXT,exchange_dir TEXT,root_id TEXT,mount_id TEXT,exchange_id TEXT)"
            )
            c.execute(
                "INSERT INTO boundaries VALUES(?,?,?,?,?,?)",
                (str(self.root), str(self.mount), str(self.exchange), *self.ids),
            )

    @classmethod
    def load(cls, db):
        with db.tx() as c:
            rows = c.execute("SELECT * FROM boundaries").fetchall()
        if len(rows) != 1:
            raise DockError("LAYOUT_REQUIRED")
        r = rows[0]
        layout = cls(Path(r[0]), Path(r[1]), Path(r[2]), tuple(r[3:]))
        if layout.root != db.home.parent:
            raise DockError("LAYOUT_CHANGED")
        return layout
