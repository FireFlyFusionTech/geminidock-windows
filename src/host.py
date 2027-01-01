"""Scoped admission and content-free RPC audit for the real Antigravity endpoint."""

import os
import re
import time
from uuid import uuid4

import psutil

from .contracts import Dispatch, DockError, Status, digest, encode, request_pin
from .lease import mutex
from .sessions import SessionService
from .setup import Workspace, read_approval
from .workspace import guarded


class HostService(SessionService):
    def __init__(self, queue, wake, installation, restricted):
        super().__init__(queue, wake)
        self.lab = queue.db.home.parent
        self.scope = Workspace(self.lab)
        self.installation = installation
        self.restricted = restricted
        self.validate()
        folder = guarded(self.lab, "evidence")
        folder.mkdir(exist_ok=True)
        self.tag = f"{os.getpid()}-{uuid4().hex[:12]}"
        self.trace = folder / f"wire-{self.tag}.jsonl"
        self.audit = folder / f"calls-{self.tag}.jsonl"
        parent = psutil.Process().parent()
        self.log(
            "connect",
            parent=parent.name() if parent else None,
            ppid=parent.pid if parent else None,
            lineage=[{"name": p.name(), "pid": p.pid} for p in psutil.Process().parents()[:4]],
        )

    def validate(self):
        entry = self.scope.active(self.installation)
        if self.restricted != ("--restricted" in entry["args"]):
            raise DockError("INSTALLATION_MISMATCH")

    def log(self, event, **data):
        with self.audit.open("a", encoding="utf-8") as fp:
            print(
                encode(dict(at=time.time(), event=event, pid=os.getpid(), **data)),
                file=fp,
                flush=True,
            )

    def check_approval(self, args):
        plan = read_approval(self.lab, args.request_id)
        if plan["installation"] != self.installation or plan["pins"][
            args.request_id
        ] != request_pin(args):
            raise DockError("REQUEST_NOT_APPROVED")
        if self.queue.db.layout:
            from .witness import current

            if not plan.get("witness"):
                raise DockError("WITNESS_OFFLINE")
            current(self.lab, expected=plan["witness"])
            self.queue.db.layout.project(args.dir)
            if args.inputs:
                frozen = plan.get("input_hash")
                if not isinstance(frozen, str) or not re.fullmatch("[a-f0-9]{64}", frozen):
                    raise DockError("REQUEST_NOT_APPROVED")
                return frozen

    def submit(self, args):
        # Serialize admission with local approval changes and rollback. Never hold
        # this lock while waiting for Gemini or a synchronous tool response.
        with mutex(self.lab, 5000):
            self.validate()
            approved = self.check_approval(args) if self.restricted else None
            return super().submit(args, approved_inputs=approved)

    async def call(self, args):
        tool = (
            "status"
            if isinstance(args, Status)
            else "dispatch"
            if isinstance(args, Dispatch)
            else "followup"
        )
        call = uuid4().hex
        self.log(
            "request",
            call=call,
            tool=tool,
            request=args.request_id,
            task=getattr(args, "task_id", None),
            pin=request_pin(args),
            background=getattr(args, "background", None),
        )
        try:
            self.validate()
            response = await super().call(args)
            self.log(
                "response",
                call=call,
                task=response.get("task_id"),
                conv=response.get("conv_id"),
                status=response.get("status"),
                stage=response.get("stage"),
                result_hash=digest(response.get("result")),
            )
            return response
        except BaseException as exc:
            self.log("interrupted", call=call, reason=getattr(exc, "code", type(exc).__name__))
            raise
