"""Versioned selectors for the Gemini 1.29.3 Windows application."""

import ctypes as C
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from ..contracts import DockError, digest
from .policy import account_for, exact_folder, route_of, unique

TASK = ("任务", "Task", "Tasks")
SEND = ("发送", "发送提示", "Send", "Send prompt")
NEW = ("发起新对话", "新对话", "开启新对话", "New chat")
ATTENTION = (
    "允许",
    "始终允许",
    "允许一次",
    "拒绝",
    "批准",
    "确认运行",
    "是，取消",
    "Allow",
    "Always allow",
    "Deny",
)
PLACEHOLDERS = (
    "问问 Gemini",
    "描述任务",
    "接着提问",
    "你想研究什么？",
    "输入提示",
    "Ask Gemini",
    "Describe your task",
    "Describe a task",
    "Ask a follow-up",
    "输入 @ 可使用关联应用、skill 等更多功能",
)


@dataclass
class View:
    route: str
    draft: str
    task: bool
    toggle: int | None
    chip: bool
    attached: bool
    selected: bool
    generating: bool
    buttons: int
    menu: bool
    registered: bool
    document: object
    editor: object
    controls: list

    def safe_summary(self):
        return dict(
            route=digest(self.route)[:12] if self.route else "",
            blank=not self.draft,
            tasks=self.task,
            toggle=self.toggle,
            chip=self.chip,
            selected=self.selected,
            generating=self.generating,
            buttons=self.buttons,
            menu=self.menu,
            registered=self.registered,
        )


def label(e):
    return (e.CurrentName or "").strip()


def css(e):
    return e.CurrentClassName or ""


class UIA:
    def __init__(self, watch, mount, log):
        self.watch, self.mount, self.log = watch, mount, log
        watch.check(deep=True)
        if watch.target.version != "1.29.3":
            raise DockError("UNSUPPORTED_BUILD")
        sys.coinit_flags = 0  # COINIT_MULTITHREADED, before importing comtypes
        import comtypes.client

        self.m = comtypes.client.GetModule("UIAutomationCore.dll")
        apt = C.c_int()
        qualifier = C.c_int()
        if (
            C.OleDLL("ole32").CoGetApartmentType(C.byref(apt), C.byref(qualifier)) != 0
            or apt.value != 1
        ):
            raise DockError("MTA_REQUIRED")
        self.api = comtypes.client.CreateObject(
            self.m.CUIAutomation8, interface=self.m.IUIAutomation2
        )
        self.api.AutoSetFocus = False
        self.api.TransactionTimeout = 4000
        self.check()
        self.root = self.api.ElementFromHandle(watch.target.h)
        self.registry_path = Path(os.environ["LOCALAPPDATA"]) / "Gemini" / "connected_folders.json"
        self.account = None
        self.log("uia", mta=True, auto_focus=int(self.api.AutoSetFocus))
        self.validate_account()

    def check(self):
        if self.api.AutoSetFocus:
            raise DockError("NO_SILENT_UIA")
        self.watch.check()

    def find(self, kind):
        cond = self.api.CreatePropertyCondition(30003, kind)
        items = self.root.FindAll(4, cond)
        return [items.GetElement(i) for i in range(items.Length)]

    def pattern(self, e, num, type_name):
        return e.GetCurrentPattern(num).QueryInterface(
            getattr(self.m, "IUIAutomation" + type_name + "Pattern")
        )

    def url(self, e):
        if not e.GetCurrentPattern(10002):
            return None
        return route_of(self.pattern(e, 10002, "Value").CurrentValue or "")

    def registry(self):
        try:
            return json.loads(self.registry_path.read_text("utf-8-sig"))["accounts"]
        except (ValueError, OSError, KeyError):
            raise DockError("MOUNTS_UNAVAILABLE") from None

    def validate_account(self):
        routes = set()
        for e in self.find(50005):
            if "gem-nav-list-item" not in css(e):
                continue
            try:
                route = self.url(e)
            except DockError:
                continue  # Other navigation entries cannot supply conversation identity.
            if route:
                routes.add(route)
        current = account_for(self.registry(), self.mount, routes)
        if self.account and current != self.account:
            raise DockError("ACCOUNT_MISMATCH")
        self.account = current
        self.links = routes

    def registered(self, route):
        accounts = self.registry()
        data = unique(
            [v for k, v in accounts.items() if digest(k) == self.account], "ACCOUNT_MISMATCH"
        )
        if self.mount not in [Path(x) for x in data.get("mounted", [])]:
            raise DockError("MOUNT_UNVERIFIED")
        paths = [Path(x) for x in data.get("byChat", {}).get("c_" + route, [])] if route else []
        if paths and paths != [self.mount]:
            raise DockError("MOUNT_MISMATCH")
        return bool(paths)

    def folders(self):
        return [e for e in self.find(50007) if "folder-menu-item" in css(e)]

    def choice(self):
        options = self.folders()
        match = [e for e in options if e.CurrentIsEnabled and exact_folder(label(e), self.mount)]
        self.log("folder_choices", count=len(options), exact=len(match))
        return unique(match, "FOLDER_NOT_UNIQUE")

    def snapshot(self):
        self.check()
        docs = [(r, e) for e in self.find(50030) if (r := self.url(e)) is not None]
        route, doc = unique(docs, "DOCUMENT_AMBIGUOUS")
        editor = unique(
            [e for e in self.find(50004) if "ql-editor" in css(e)], "EDITOR_UNAVAILABLE"
        )
        if not editor.CurrentIsEnabled:
            raise DockError("EDITOR_UNAVAILABLE")
        raw = self.pattern(editor, 10002, "Value").CurrentValue or ""
        blank = "ql-blank" in css(editor)
        draft = raw.removesuffix("\n").removesuffix("\r")
        if blank and (not raw.strip() or raw.strip() in PLACEHOLDERS):
            draft = ""
        if not blank and not draft:
            raise DockError("EDITOR_UNCERTAIN")
        buttons = [(label(e), css(e), e) for e in self.find(50000)]
        if any(n in ATTENTION for n, _, _ in buttons):
            raise DockError("NEEDS_ATTENTION")
        if any(
            re.search(r"(?:remove-attachment|remove-file|attachment-delete|delete-attachment)", c)
            or n.startswith(("移除附件", "Remove attachment", "移除文件", "Remove file"))
            for n, c, _ in buttons
        ):
            raise DockError("UNKNOWN_ATTACHMENT")
        generating = any(n.startswith(("停止", "Stop")) for n, _, _ in buttons)
        sends = sum(1 for n, _, e in buttons if n in SEND and e.CurrentIsEnabled)
        tasks = [e for n, _, e in buttons if n in TASK and e.GetCurrentPattern(10015)]
        toggle = (
            int(self.pattern(unique(tasks, "TOGGLE_AMBIGUOUS"), 10015, "Toggle").CurrentToggleState)
            if tasks
            else None
        )
        chips = [(n, c) for n, c, _ in buttons if "folder-chip" in c]
        if len(chips) > 1:
            raise DockError("MOUNT_AMBIGUOUS")
        selected = bool(chips and "has-selection" in chips[0][1])
        attached = selected and chips[0][0].casefold() == self.mount.name.casefold()
        if selected and not attached:
            raise DockError("MOUNT_MISMATCH")
        registered = self.registered(route)
        task = toggle == 1 or (
            toggle is None
            and bool(chips)
            and (registered or attached or raw.strip() in PLACEHOLDERS)
        )
        self.check()
        return View(
            route,
            draft,
            task,
            toggle,
            bool(chips),
            attached,
            selected,
            generating,
            sends,
            bool(self.folders()),
            registered,
            doc,
            editor,
            buttons,
        )

    def wait(self, condition, reason, *, seconds=8):
        end = time.monotonic() + seconds
        since = None
        while True:
            try:
                view = self.snapshot()
                accepted = condition(view)
            except DockError as exc:
                if exc.code not in ("EDITOR_UNAVAILABLE", "DOCUMENT_AMBIGUOUS", "EDITOR_UNCERTAIN"):
                    raise
                view = None
            except Exception as exc:
                # Chromium can discard an accessibility node between a route change and
                # reading its properties. Only retry read-only sampling, never a pattern action.
                if type(exc).__name__ != "COMError":
                    raise
                self.check()
                self.log("observation_interrupted", hresult=getattr(exc, "hresult", None))
                view = None
            if view and accepted:
                if since is not None and time.monotonic() - since >= 0.24:
                    return view
                since = time.monotonic() if since is None else since
            else:
                since = None
            if time.monotonic() >= end:
                self.log("wait_failed", reason=reason, state=view.safe_summary() if view else None)
                raise DockError(reason)
            time.sleep(0.18)

    def text(self, view):
        return self.pattern(view.document, 10014, "Text").DocumentRange.GetText(-1) or ""
