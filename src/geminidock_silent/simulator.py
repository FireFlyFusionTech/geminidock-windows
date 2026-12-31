"""A deliberately non-idempotent fake external application, independent of SQLite."""

import json
import os
from dataclasses import asdict, dataclass, field
from typing import Protocol

from .contracts import DockError, digest, encode
from .workspace import Artifacts, atomic_write, guarded


@dataclass
class Page:
    task: str | None = None
    route: str | None = None
    account: str = "mock-account"
    mount: str | None = None
    anchor: str | None = None
    managed: bool = True
    visible: bool = True
    monitor: bool = True
    foreground: bool = False
    generation: int = 0
    attention: bool = False
    task_mode: bool = True
    registered: bool = True
    draft: str = ""
    buttons: int = 1
    generating: bool = False
    # Only messages following the pre-edit baseline of this turn.
    messages: list[dict] = field(default_factory=list)


class Desktop(Protocol):
    def read(self) -> Page: ...
    def navigate(self, task: dict) -> None: ...
    def edit(self, task: dict) -> None: ...
    def invoke(self, task: dict) -> None: ...


class FakeDesktop:
    def __init__(self, home):
        self.home = home
        self.root = home / "simulator"
        self.page = self.root / "page.json"
        self.log = self.root / "actions.jsonl"

    def read(self):
        if not self.page.exists():
            return Page()
        return Page(**json.loads(self.page.read_text("utf-8")))

    def save(self, page):
        atomic_write(self.page, encode(asdict(page)).encode())

    def record(self, action, t):
        self.root.mkdir(exist_ok=True)
        with self.log.open("ab") as fp:
            fp.write((encode({"action": action, "task_id": t["task_id"]}) + "\n").encode())
            fp.flush()
            os.fsync(fp.fileno())

    def navigate(self, t):
        self.record("navigate", t)
        old = self.read()
        anchor = None
        if t["route"]:
            previous = self.root / t["route"]
            if not previous.exists():
                raise DockError("SESSION_NOT_VISIBLE")
            anchor = previous.read_text("utf-8")
        self.save(
            Page(
                task=t["task_id"],
                route=t["route"],
                account=old.account,
                mount=t["project"],
                anchor=anchor,
                generation=old.generation,
            )
        )

    def edit(self, t):
        page = self.read()
        if page.draft:
            raise DockError("UNKNOWN_DRAFT")
        self.record("edit", t)
        page.draft = t["prompt"]
        self.save(page)

    def invoke(self, t):
        # Count actual invocations before materializing any effect, never deduplicate here.
        self.record("invoke", t)
        self.respond(t)

    def respond(self, t):
        page = self.read()
        page.route = page.route or ("sim-" + t["marker"])
        page.draft = ""
        reply = "离线模拟完成。"
        page.messages.extend(
            [
                {"role": "user", "text": t["prompt"]},
                {"role": "assistant", "text": reply + "\nGD_OK " + t["marker"]},
            ]
        )
        self.save(page)
        atomic_write(self.root / page.route, digest(reply).encode())
        for item in json.loads(t["body"])["outputs"]:
            value = {k: "mock" for k in item["required_keys"]} | {"mock_task": t["task_id"]}
            data = encode(value) if item["kind"] == "json" else reply
            atomic_write(
                guarded(Artifacts(self.home, t["task_id"]).out, item["path"]), data.encode()
            )
