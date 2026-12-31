"""No UI actions. Shared guard and pure, role-aware receipt checks."""

import json

from .contracts import DockError, digest


def healthy(page):
    if not page.monitor:
        raise DockError("MONITOR_LOST")
    if page.foreground:
        raise DockError("USER_TAKEOVER")
    if not page.visible:
        raise DockError("APP_UNAVAILABLE")
    if page.attention:
        raise DockError("NEEDS_ATTENTION")
    if not page.managed:
        raise DockError("UNMANAGED_PAGE")


def idle(page):
    healthy(page)
    if page.draft:
        raise DockError("UNKNOWN_DRAFT")
    if page.generating:
        raise DockError("UNKNOWN_GENERATION")


def target(t, page, *, before=False):
    healthy(page)
    if page.account != t["account"]:
        raise DockError("ACCOUNT_MISMATCH")
    if page.task != t["task_id"] or ((t["route"] or before) and t["route"] != page.route):
        raise DockError("SESSION_NOT_VISIBLE" if t["route"] or before else "UNBOUND_AFTER_SEND")
    if page.anchor != t["last_turn_hash"]:
        raise DockError("SESSION_DIVERGED")
    if page.mount is not None and page.mount != t["project"]:
        raise DockError("MOUNT_MISMATCH")
    return bool(page.task_mode and page.mount and (page.registered or (before and not t["route"])))


def verified_draft(t, page):
    if not target(t, page, before=True):
        raise DockError("MOUNT_UNVERIFIED")
    if page.messages or page.generating:
        raise DockError("POSSIBLE_MANUAL_SEND")
    if page.draft != t["prompt"] or digest(page.draft) != t["prompt_hash"]:
        raise DockError("DRAFT_MISMATCH")
    if page.buttons != 1:
        raise DockError("SEND_AMBIGUOUS")


def observe(t, page):
    """Returns (ack, answer, business_error). Never parse sidebar, draft or older turns."""
    if not target(t, page) or not page.route:
        return False, None, False
    if not t["route"] and t["baseline"] and page.route == json.loads(t["baseline"])["source_route"]:
        raise DockError("ROUTE_CONFLICT")
    blocks = page.messages
    if not blocks:
        return False, None, False
    users = [b for b in blocks if b.get("role") == "user"]
    if len(users) > 1:
        raise DockError("DUPLICATE_DETECTED")
    if len(users) != 1 or blocks[0] != users[0] or digest(users[0].get("text")) != t["prompt_hash"]:
        raise DockError("MESSAGE_AMBIGUOUS")
    if len(blocks) > 2 or (len(blocks) == 2 and blocks[1].get("role") != "assistant"):
        raise DockError("MESSAGE_AMBIGUOUS")
    if page.draft:
        if page.draft != t["prompt"]:
            raise DockError("UNKNOWN_DRAFT")
        return False, None, False
    if page.generating:
        return True, None, False
    if len(blocks) < 2:
        return False, None, False
    text = blocks[1].get("text", "").replace("\r\n", "\n").rstrip("\n")
    answer, _, last = text.rpartition("\n")
    if sum(line.lstrip().startswith(("```", "~~~")) for line in answer.splitlines()) % 2:
        return True, None, False
    error = last == "GD_ERROR " + t["marker"]
    if not answer.strip() or (not error and last != "GD_OK " + t["marker"]):
        return True, None, False
    return True, answer, error
