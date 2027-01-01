"""Guarded Windows actions shared by desktop adapters."""

import re
import time
from contextlib import ExitStack

from ..contracts import DockError
from ..simulator import Page
from .policy import unique
from .refresh import Refresh
from .uia import NEW, SEND, TASK, label


class LiveDesktop:
    mode = None  # Require an explicit backend pairing before any action.

    def __init__(self, uia, log, refresh):
        self.u = uia
        self.watch = uia.watch
        self.log = log
        self.refresh = Refresh(self.watch, refresh, log)
        self.stack = ExitStack()
        self.used = set()
        self.t = None
        self.post = False
        self.selected = False
        self.previous = None
        self.allowed_until = 0
        self.last_state = None
        self.last_shape = None
        self.attempts = 0
        self.expected_task = None
        self.before_action = None
        self.stop_file = None
        self.write_gate = None

    def close(self):
        self.stack.close()

    def handoff(self, previous=None):
        self.previous = previous
        self.u.validate_account()
        self.prior_links = set(self.u.links)
        view = self.u.wait(lambda v: self.source(v), "HANDOFF_REQUIRED", seconds=2)
        self.log("handoff", state=view.safe_summary(), source="managed" if previous else "blank")
        self.allowed_until = time.monotonic() + 45

    @staticmethod
    def blank(v):
        return (
            not v.draft
            and not v.generating
            and not v.menu
            and not v.route
            and not v.selected
            and v.toggle in (0, 1)
        )

    def source(self, v):
        return self.previous is None and self.blank(v)

    def action(self, kind, fn):
        if kind in self.used:
            raise DockError("ACTION_ALREADY_ATTEMPTED")
        if self.before_action is None:
            raise DockError("NO_LEASE_GUARD")
        self.before_action()
        self.watch.check(deep=True)
        self.u.check()
        self.used.add(kind)
        self.log("prepared_" + kind)
        self.before_action()
        if self.write_gate:
            self.write_gate()
        self.watch.check()
        self.log("begin_" + kind)
        if self.stop_file is not None and self.stop_file.exists():
            raise DockError("OPERATOR_STOP")
        self.watch.check()
        if kind == "send":
            self.attempts += 1
        try:
            fn()
        finally:
            self.watch.check()
            self.u.check()
        self.log("return_" + kind)

    def begin_navigation(self, t):
        if t["task_id"] != self.expected_task or t["account"] != self.u.account:
            raise DockError("HANDOFF_MISMATCH")
        if time.monotonic() > self.allowed_until:
            raise DockError("HANDOFF_EXPIRED")
        self.allowed_until = 0
        self.t = t
        self.stack.enter_context(self.refresh.window(10))
        time.sleep(0.45)
        self.u.validate_account()
        v = self.u.snapshot()
        if not self.source(v):
            raise DockError("HANDOFF_CHANGED")
        return v

    def navigate(self, t):
        if t["parent"] or t.get("route"):
            raise DockError("HANDOFF_MISMATCH")
        v = self.begin_navigation(t)
        if v.route:
            link = unique(
                [x for x in self.u.find(50005) if label(x) in NEW and x.CurrentIsEnabled],
                "NEW_CHAT_AMBIGUOUS",
            )
            fn = self.u.pattern(link, 10000, "Invoke").Invoke
            if not self.source(self.u.snapshot()):
                raise DockError("HANDOFF_CHANGED")
            self.action("new_page", fn)
            v = self.u.wait(self.blank, "UI_STALE")
        if v.toggle == 0:
            button = unique(
                [
                    e
                    for n, _, e in v.controls
                    if n in TASK and e.CurrentIsEnabled and e.GetCurrentPattern(10015)
                ],
                "TOGGLE_AMBIGUOUS",
            )
            self.action("tasks", self.u.pattern(button, 10015, "Toggle").Toggle)

        def landing(s):
            return not s.route and s.task and s.chip and not s.draft and not s.generating

        v = self.u.wait(lambda s: landing(s) and not s.selected and not s.menu, "UI_STALE")
        chip = unique(
            [e for _, c, e in v.controls if "folder-chip" in c and e.CurrentIsEnabled],
            "FOLDER_UNAVAILABLE",
        )
        self.action("expand", self.u.pattern(chip, 10005, "ExpandCollapse").Expand)
        self.u.wait(lambda s: landing(s) and s.menu and not s.selected, "FOLDER_MENU_MISSING")
        item = self.u.choice()
        fn = self.u.pattern(item, 10010, "SelectionItem").Select
        v = self.u.snapshot()
        if not landing(v) or not v.menu or v.selected:
            raise DockError("PAGE_CHANGED")
        self.action("select", fn)
        v = self.u.wait(lambda s: landing(s) and s.attached and not s.menu, "MOUNT_UNVERIFIED")
        self.selected = True
        self.log("folder_bound", state=v.safe_summary())

    def valid_page(self, v):
        return not v.route

    def draft_view(self, t, writing):
        if not self.selected or self.post or t["task_id"] != self.expected_task:
            raise DockError("NO_DRAFT_AUTHORITY")
        self.u.validate_account()
        v = self.u.snapshot()
        if not self.valid_page(v) or not v.task or not v.attached or v.menu or v.generating:
            raise DockError("PAGE_CHANGED")
        if v.draft != ("" if writing else t["prompt"]):
            raise DockError("DRAFT_MISMATCH")
        if not writing and v.buttons != 1:
            raise DockError("SEND_AMBIGUOUS")
        return v

    def edit(self, t):
        v = self.draft_view(t, True)
        value = self.u.pattern(v.editor, 10002, "Value")
        self.action("set_value", lambda: value.SetValue(t["prompt"]))

        def exact(s):
            if s.draft and s.draft != t["prompt"]:
                raise DockError("DRAFT_MISMATCH")
            return (
                self.valid_page(s)
                and s.draft == t["prompt"]
                and s.buttons == 1
                and s.attached
                and s.task
                and not s.generating
                and not s.menu
            )

        self.u.wait(exact, "UI_STALE")
        self.log("draft_verified", length=len(t["prompt"]), full_hash=True)

    def invoke(self, t):
        if t["armed_at"] is None or t["stage"] != "FENCED":
            raise DockError("FENCE_REQUIRED")
        v = self.draft_view(t, False)
        button = unique(
            [e for n, _, e in v.controls if n in SEND and e.CurrentIsEnabled], "SEND_AMBIGUOUS"
        )
        fn = self.u.pattern(button, 10000, "Invoke").Invoke
        self.post = True
        self.t = t
        try:
            self.action("send", fn)
        finally:
            self.stack.close()
            self.refresh.next_pulse = time.monotonic() + 1.5

    def for_recovery(self, t):
        if t["delivery"] == "NOT_SENT" or t["account"] != self.u.account:
            raise DockError("NOT_SUBMITTED")
        self.t = t
        self.post = True
        self.prior_links = set()
        self.expected_task = t["task_id"]

    def messages(self, v):
        t = self.t
        if not v.route or v.draft:
            return []
        if t["route"] and v.route != t["route"]:
            raise DockError("SESSION_NOT_VISIBLE")
        if not t["route"] and v.route in self.prior_links:
            raise DockError("ROUTE_CONFLICT")
        if not v.registered:
            return []
        text = self.u.text(v)
        if self.u.url(v.document) != v.route:
            raise DockError("SESSION_NOT_VISIBLE")
        if t["marker"] in text:
            shape = dict(
                prompt_count=text.count(t["prompt"]),
                marker_count=text.count(t["marker"]),
                labels=re.findall(
                    r"你说|您说|你发送了|You said|复制提示|Copy prompt|Gemini 说|Gemini said|GD_OK|GD_ERROR|已完成",
                    text,
                )[-24:],
            )
            if shape != self.last_shape:
                self.log("turn_shape", **shape)
                self.last_shape = shape
        return self.parse_messages(text, t, v)

    def parse_messages(self, text, t, v):
        raise NotImplementedError

    def read(self):
        if self.post:
            self.refresh.pulse()
        v = self.u.snapshot()
        if v.safe_summary() != self.last_state:
            self.last_state = v.safe_summary()
            self.log("view", state=self.last_state)
        if not self.t and not self.source(v):
            raise DockError("HANDOFF_CHANGED")
        if self.t and not self.post and (not self.selected or v.menu or not v.attached):
            raise DockError("MOUNT_UNVERIFIED")
        anchor = self.anchor(v)
        messages = self.messages(v) if self.post else []
        return Page(
            anchor=anchor,
            task=self.t["task_id"] if self.t else None,
            route=v.route or None,
            account=self.u.account,
            mount=self.t["project"] if self.t and v.attached else None,
            task_mode=v.task,
            registered=v.registered,
            draft=v.draft,
            buttons=v.buttons,
            generating=v.generating,
            messages=messages,
        )

    def anchor(self, v):
        return None
