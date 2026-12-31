"""Managed navigation. Only a unique native link with the bound route is invokable."""

import json

from ..contracts import DockError, digest
from ..history import projection
from .desktop import LiveDesktop
from .policy import unique
from .uia import css


class SessionDesktop(LiveDesktop):
    mode = "sessions"

    def __init__(self, uia, log, refresh, db):
        super().__init__(uia, log, refresh)
        self.db = db
        self.prior = []
        self.source_rows = []
        self.observed_anchor = None

    def text_at(self, v, route):
        if not route or v.route != route or not v.registered or not v.task or not v.attached:
            raise DockError("SESSION_NOT_VISIBLE")
        text = self.u.text(v)
        if self.u.url(v.document) != route:
            raise DockError("SESSION_NOT_VISIBLE")
        return text

    def attach(self, t, *, handoff=False):
        if t["account"] != self.u.account:
            raise DockError("ACCOUNT_MISMATCH")
        self.expected_task = t["task_id"]
        self.prior = self.db.history(t["parent"])
        v = self.u.snapshot()
        previous = None
        if v.route:
            previous = self.db.source_page(self.u.account, v.route)
            self.source_rows = self.db.history(previous["task_id"])
        elif not handoff or t["parent"]:
            raise DockError("HANDOFF_REQUIRED")
        self.handoff(previous)

    def source(self, v):
        if not self.previous:
            return super().source(v)
        if v.draft or v.generating or v.menu:
            return False
        text = self.text_at(v, self.previous["route"])
        try:
            projection(text, self.source_rows)
        except DockError as exc:
            if exc.code == "SESSION_DIVERGED":
                raise DockError(exc.code, diverged_conv=self.previous["conv_id"]) from None
            raise
        return True

    def route_link(self, route):
        matches = []
        for e in self.u.find(50005):
            if "gem-nav-list-item" not in css(e) or not e.CurrentIsEnabled:
                continue
            try:
                value = self.u.url(e)
            except DockError:
                continue
            if value == route:
                matches.append(e)
        return unique(matches, "SESSION_NOT_VISIBLE" if not matches else "ROUTE_AMBIGUOUS")

    def navigate(self, t):
        if not t["parent"]:
            super().navigate(t)
            return
        v = self.begin_navigation(t)
        route = t["route"]
        if not route or not self.prior or self.prior[-1]["task_id"] != t["last_ready"]:
            raise DockError("STALE_PARENT")
        switching = v.route != route
        if switching:
            link = self.route_link(route)
            fn = self.u.pattern(link, 10000, "Invoke").Invoke
            if not self.source(self.u.snapshot()) or self.u.url(link) != route:
                raise DockError("HANDOFF_CHANGED")
            self.action("open_route", fn)

        def loaded(s):
            if (
                s.route != route
                or s.menu
                or s.generating
                or s.draft
                or not (s.registered and s.task and s.attached)
            ):
                return False
            text = self.text_at(s, route)
            return self.prior[-1]["marker"] in text and (
                not switching or self.previous["marker"] not in text
            )

        v = self.u.wait(loaded, "ROUTE_NOT_STABLE")
        self.u.validate_account()
        self.verify(v)
        self.selected = True
        self.log(
            "route_verified", switched=switching, route=digest(route)[:12], pairs=len(self.prior)
        )

    def verify(self, v):
        text = self.text_at(v, self.t["route"])
        if v.draft and v.draft == self.t["prompt"]:
            text = text.replace(v.draft, "")
        anchor, _ = projection(text, self.prior)
        return anchor

    def attach_prepared(self, t):
        """Re-enter at a proven, already loaded parent. No navigation or edit here."""
        if not t["parent"] or not t["route"]:
            raise DockError("NOT_PREPARED")
        self.stack.enter_context(self.refresh.window(10))
        self.attach(t)
        if self.previous["task_id"] != t["parent"] or self.previous["conv_id"] != t["conv_id"]:
            raise DockError("SESSION_NOT_VISIBLE")
        self.t = t
        self.verify(self.u.snapshot())
        self.selected = True
        self.log(
            "route_verified",
            switched=False,
            recovered=True,
            route=digest(t["route"])[:12],
            pairs=len(self.prior),
        )

    def valid_page(self, v):
        if not self.t["parent"]:
            return super().valid_page(v)
        return self.verify(v) == self.t["last_turn_hash"]

    def for_recovery(self, t):
        super().for_recovery(t)
        self.prior = self.db.history(t["parent"])
        v = self.u.snapshot()
        if not v.route or v.draft or not v.registered or (t["route"] and t["route"] != v.route):
            raise DockError("SESSION_NOT_VISIBLE")
        if not t["route"]:
            links = json.loads(t["baseline"])["prior_links"]
            if digest(v.route) in links or t["prompt"] not in self.text_at(v, v.route):
                raise DockError("UNBOUND_AFTER_SEND")

    def known_routes(self):
        return sorted(digest(r) for r in self.prior_links)

    def parse_messages(self, text, t, v):
        self.observed_anchor, blocks = projection(text, self.prior, t, generating=v.generating)
        return blocks

    def anchor(self, v):
        if not self.t or not self.t["parent"]:
            return None
        if not self.post:
            self.observed_anchor = self.verify(v)
        return self.observed_anchor

    def read(self):
        self.u.validate_account()
        page = super().read()
        if self.post:
            page.anchor = self.observed_anchor
        return page
