"""The sole code path with authority to invoke. An existing intent is never a permit."""

import json

from .contracts import DockError, encode
from .receipts import healthy, idle, target, verified_draft


def check_inputs(run, copy=False):
    t = run.t
    files = run.db.artifacts(t)
    files.check_inputs(t, copy)


def fresh_page(run, ui):
    run.check_write()
    page = ui.read()
    healthy(page)
    if page.account != run.t["account"]:
        raise DockError("ACCOUNT_MISMATCH")
    if run.t["baseline"] and json.loads(run.t["baseline"])["generation"] != page.generation:
        raise DockError("USER_TAKEOVER")
    return page


def prepare(run, ui, hook, sleep):
    t = run.t
    if t["stage"] == "QUEUED":
        if run.db.clock() >= t["expires"]:
            run.move("FAILED", reason="QUEUE_EXPIRED")
            return False
        try:
            check_inputs(run, copy=True)
        except DockError as exc:
            run.move("FAILED", reason=exc.code)
            return False
        page = fresh_page(run, ui)
        idle(page)
        baseline = {"generation": page.generation, "source_route": page.route}
        if run.db.mode == "sessions":
            baseline["prior_links"] = ui.known_routes()
        run.move(
            "PREPARING",
            writing=True,
            baseline=encode(baseline),
        )
        hook("before_navigation")
        idle(fresh_page(run, ui))
        ui.navigate(run.t)
        hook("after_navigation")
    elif t["stage"] == "PREPARING":
        page = fresh_page(run, ui)
        if page.task != run.id or page.draft or page.messages or page.generating:
            raise DockError("PREPARE_INTERRUPTED")
    else:
        raise DockError("INVALID_STAGE")
    for _ in range(21):
        page = fresh_page(run, ui)
        idle(page)
        if page.messages:
            raise DockError("MESSAGE_AMBIGUOUS")
        if target(run.t, page, before=True):
            break
        sleep(0.1)
    else:
        raise DockError("MOUNT_UNVERIFIED")
    run.move("EDITING", writing=True)
    hook("before_edit")
    page = fresh_page(run, ui)
    idle(page)
    if page.messages or not target(run.t, page, before=True):
        raise DockError("PREPARE_INTERRUPTED")
    ui.edit(run.t)
    hook("after_edit")
    for _ in range(21):
        page = fresh_page(run, ui)
        if page.draft or page.messages:
            break
        sleep(0.1)
    verified_draft(run.t, page)
    run.move("DRAFT_VERIFIED", writing=True)
    return True


def submit_once(run, ui, hook):
    check_inputs(run)
    page = fresh_page(run, ui)
    verified_draft(run.t, page)
    hook("before_fence")
    deadline = run.db.clock() + 60 * run.t["timeout_min"]
    with run.transition("FENCED", writing=True, delivery="UNKNOWN", deadline=deadline) as (
        c,
        now,
        t,
    ):
        if (
            t["stage"] != "DRAFT_VERIFIED"
            or t["armed_at"] is not None
            or t["delivery"] != "NOT_SENT"
        ):
            raise DockError("ALREADY_FENCED")
        c.execute(
            """INSERT INTO send_intents(task_id,owner_epoch,route_before,composer_hash,
                  guard_generation,armed_at) VALUES(?,?,?,?,?,?)""",
            (run.id, t["epoch"], page.route, t["prompt_hash"], page.generation, now),
        )
        hook("intent_uncommitted")
    hook("after_fence")
    # There is deliberately no way to reconstruct this control flow after restart.
    check_inputs(run)
    verified_draft(run.t, fresh_page(run, ui))
    try:
        ui.invoke(run.t)
    except (OSError, TimeoutError):
        run.move("RECONCILING", reason="INVOKE_UNKNOWN")
        return
    hook("after_invoke")
    with run.transition("WAIT_ACK") as (c, now, _):
        c.execute("UPDATE send_intents SET returned=? WHERE task_id=?", (now, run.id))
    hook("after_return")
