"""Read-only desktop recovery. No navigation, edit, or submit authority."""

import json

from .contracts import DockError, encode
from .receipts import observe, target


def finish(run, files, hook, sleep):
    t = run.t
    manifest = json.loads(t["manifest"])
    for attempt in range(3):
        try:
            files.verify_source(manifest)
            files.publish(t["answer"], manifest)
            hook("after_publish")
            files.verify_source(manifest)
            files.publish(t["answer"], manifest, verify_only=True)
            break
        except OSError:
            if attempt == 2:
                raise DockError("PUBLICATION_BLOCKED") from None
            sleep(0.2)
    hook("before_complete")
    run.move("COMPLETED")


def inspect_draft(run, ui):
    page = ui.read()
    target(run.t, page)
    if page.messages or page.generating or not page.draft:
        # Even without a program intent, never grant a new send after possible manual submission.
        run.move(
            "RECONCILING",
            delivery="UNKNOWN",
            reason="POSSIBLE_MANUAL_SEND",
            deadline=run.db.clock() + 60 * run.t["timeout_min"],
        )
        return
    raise DockError("DRAFT_INTERRUPTED" if page.draft == run.t["prompt"] else "UNKNOWN_DRAFT")


def reconcile(run, ui, hook, sleep, *, restart=False, manual=False):
    files = run.db.artifacts(run.t)
    if run.t["manifest"] is not None:
        finish(run, files, hook, sleep)
        return
    if run.t["delivery"] == "NOT_SENT":
        if run.t["stage"] in ("EDITING", "DRAFT_VERIFIED", "PAUSED") and run.t["baseline"]:
            inspect_draft(run, ui)
        else:
            raise DockError("NOT_SUBMITTED")
    elif restart:
        run.move("RECONCILING")
    specs = json.loads(run.t["body"])["outputs"]
    # Automatic recovery keeps the original decision deadline. An explicit local
    # check is bounded and can collect late evidence after that deadline.
    start = run.db.clock()
    until = start + 2 if manual else max(run.t["deadline"], start + 2 if restart else start)
    generation = json.loads(run.t["baseline"])["generation"]
    stable = None
    missing_receipt = False
    while True:
        now = run.db.clock()
        state, manifest = files.sample(specs, now)
        if state != run.t["output_state"]:
            run.move(run.t["stage"], output_state=state)
            if state == "VERIFIED":
                hook("after_files")
        hook("before_observe")
        page = ui.read()
        if not manual and page.generation != generation:
            raise DockError("USER_TAKEOVER")
        ack, answer, failed = observe(run.t, page)
        if ack and run.t["delivery"] != "CONFIRMED":
            run.confirm(page.route)
            hook("after_ack")
        if answer and stable == (answer, failed):
            if failed:
                run.move("FAILED", reason="GEMINI_ERROR", answer=answer)
                return
            if state == "INVALID" and getattr(files, "proof_error", None):
                raise DockError(files.proof_error)
            if state in ("VERIFIED", "NOT_REQUIRED"):
                files.verify_source(manifest)
                run.move("FINALIZING", answer=answer, manifest=encode(manifest))
                hook("after_finalizing")
                finish(run, files, hook, sleep)
                return
        stable = (answer, failed) if answer else None
        missing_receipt = ack and not page.generating and not answer
        t = run.t
        if t["stage"] == "WAIT_ACK" and now - t["armed_at"] >= 30:
            run.move("RECONCILING")
        if now >= until:
            if t["delivery"] != "CONFIRMED":
                raise DockError("DELIVERY_UNKNOWN")
            if state == "INVALID":
                raise DockError("OUTPUT_INVALID")
            raise DockError("RECEIPT_MISSING" if missing_receipt else "RESULT_TIMEOUT")
        sleep(0.25)
