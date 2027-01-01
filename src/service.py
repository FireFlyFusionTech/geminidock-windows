"""Async facade. A transport wait never owns the worker process or its lifetime."""

import asyncio
import subprocess
import sys
import time
from pathlib import Path

from .contracts import DockError, Status
from .db import Database
from .queue import Queue


def spawn(db):
    # No inherited RPC pipes. Source checkout and wheel both work with -I.
    source = Path(__file__).resolve().parents[1]
    script = (
        "import sys;sys.path.insert(0,sys.argv.pop(1));"
        f"from {__package__}.worker import main;main()"
    )
    return subprocess.Popen(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", script, str(source), str(db.home)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


class Service:
    def __init__(self, queue, wake=spawn):
        self.queue = queue
        self.wake = wake

    @classmethod
    def from_profile(cls, home, profile):
        db = Database(home)
        try:
            service = cls(Queue(db, profile))
            with db.tx() as c:
                pending = c.execute("""SELECT 1 FROM tasks,worker_state WHERE pause IS NULL
                              AND stage NOT IN ('COMPLETED','ABANDONED','FAILED') LIMIT 1""").fetchone()
        except DockError as exc:
            # Keep the MCP endpoint available for a structured diagnostic. Restart
            # the frontend after repair instead of silently initializing a new DB.
            return Unavailable(exc.code)
        if pending:
            service.notify()
        return service

    def notify(self):
        try:
            self.wake(self.queue.db)
            return True
        except OSError:
            return False

    def submit(self, args, *, approved_inputs=None):
        task_id, created = self.queue.accept(args, approved_inputs=approved_inputs)
        snapshot = self.queue.status(Status(task_id=task_id))
        if created and not self.notify():
            snapshot["warning"] = "WORKER_WAKE_FAILED"
        return snapshot

    async def call(self, args):
        if isinstance(args, Status):
            return await asyncio.to_thread(self.queue.status, args)
        result = await asyncio.to_thread(self.submit, args)
        if args.background:
            return result
        end = time.monotonic() + args.wait_seconds
        while result["status"] == "running" and time.monotonic() < end:
            await asyncio.sleep(min(0.1, max(0, end - time.monotonic())))
            result = await asyncio.to_thread(self.queue.status, Status(task_id=result["task_id"]))
        return result


class Unavailable:
    def __init__(self, code):
        self.code = code

    async def call(self, args):
        raise DockError(self.code, next_action="REVIEW")
