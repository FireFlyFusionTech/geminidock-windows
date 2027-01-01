"""Managed storage, declared project exchange and committed conversation history."""

import json
from pathlib import Path

from . import proof
from .connector import file_evidence
from .contracts import DockError, digest, encode
from .db import Database, identity
from .queue import Queue, fetch
from .workspace import Artifacts, guarded, read_file, sha

PROMPT_LIMIT = 1600


class SessionFiles(Artifacts):
    def __init__(self, home, t):
        super().__init__(home, t["task_id"])
        self.t = t
        self.bundle = json.loads(t["body"]).get("bundle") if "body" in t.keys() else None
        self.proof_error = None
        self.checked_result = None
        self.project = Path(t["path"])
        self.prefix = "gemini-work/" + t["task_id"]
        self.public = ".gemini-task/" + t["task_id"]
        self.work = guarded(self.project, self.prefix)
        self.input_dir = guarded(self.work, "in")
        self.out = guarded(self.work, "out")
        self.final = guarded(self.project, self.public)

    def verify_paths(self):
        p = self.project
        if p.resolve(strict=True) != p or identity(p) != self.t["identity"]:
            raise DockError("PROJECT_CHANGED")
        for rel in (self.prefix + "/in", self.prefix + "/out", self.public):
            guarded(p, rel)

    def check_inputs(self, t, copy):
        self.verify_paths()
        if self.final.exists():
            raise DockError("PUBLICATION_CONFLICT")
        if copy:
            try:
                self.work.mkdir(parents=True, exist_ok=False)
            except FileExistsError:
                raise DockError("WORKSPACE_CONFLICT") from None
            self.input_dir.mkdir()
            self.out.mkdir()
        if not self.input_dir.is_dir() or not self.out.is_dir():
            raise DockError("WORKSPACE_CHANGED")
        super().check_inputs(t, copy)
        self.verify_copy()

    def verify_copy(self):
        packets = []
        for rel, expected in json.loads(self.t["inputs"]).items():
            try:
                data, sig = read_file(guarded(self.input_dir, rel))
            except FileNotFoundError:
                raise DockError("INPUT_CHANGED") from None
            if sig[-1] != expected:
                raise DockError("INPUT_CHANGED")
            if self.bundle:
                packets.append(data)
        self.packets = packets

    def verify_proof(self, data):
        # The input copies have been re-read and pinned in read() for this observation.
        checksum = sha(data)
        if self.checked_result != checksum:
            proof.contract(json.loads(self.t["body"]), json.loads(self.t["inputs"]))
            proof.validate(data, self.packets, self.bundle["mode"], self.root)
            self.checked_result = checksum

    def valid_output(self, data, item):
        if not self.bundle:
            return super().valid_output(data, item)
        self.proof_error = None
        try:
            self.verify_proof(data)
            return True
        except DockError as exc:
            self.proof_error = exc.code
            return False

    def verify_source(self, files):
        batch = super().verify_source(files)
        if self.bundle:
            if len(files) != 1 or files[0]["path"] != proof.RESULT:
                raise DockError("INVALID_BUNDLE")
            self.verify_proof(batch[0][0])
        return batch

    def read(self, specs):
        self.verify_paths()
        # Poll for the entire output set before hashing potentially large input copies.
        for item in specs:
            guarded(self.out, item["path"]).lstat()
        self.verify_copy()
        return super().read(specs)

    def manifest_bytes(self, answer, files):
        return encode(
            {
                "version": 1,
                "task_id": self.t["task_id"],
                "conv_id": self.t["conv_id"],
                "project_id": self.t["project"],
                "parent_task_id": self.t["parent"],
                "prompt_hash": self.t["prompt_hash"],
                "inputs": json.loads(self.t["inputs"]),
                "result_sha256": sha((answer + "\n\nDONE\n").encode()),
                "files": files,
            }
        ).encode()

    def publish(self, answer, files, *, verify_only=False):
        self.verify_paths()
        return super().publish(answer, files, verify_only=verify_only)


class SessionDB(Database):
    application_id = 0x47445334
    mode = "sessions"
    layout = None

    def require_slot(self, c, key):
        if not self.layout:
            return
        row = c.execute(
            """SELECT task_id FROM tasks JOIN requests USING(task_id)
          WHERE stage NOT IN ('COMPLETED','FAILED','ABANDONED') AND request_id<>?
          ORDER BY seq LIMIT 1""",
            (key,),
        ).fetchone()
        if row:
            raise DockError("QUEUE_BUSY", task_id=row[0])

    @property
    def mount(self):
        if self.layout:
            return self.layout.mount
        return self.home.parent.parent

    def register(self, profile, path, *, account="mock-account"):
        if self.layout:
            self.layout.project(path)
        return super().register(profile, path, account=account)

    def artifacts(self, t):
        if self.layout:
            self.layout.project(t["path"])
        return SessionFiles(self.home, t)

    def history(self, head):
        """Follow committed parents, never timestamps or a title from a sidebar."""
        if not head:
            return []
        rows = []
        seen = set()
        with self.tx() as c:
            while head:
                if head in seen:
                    raise DockError("BROKEN_HISTORY")
                seen.add(head)
                row = fetch(c, head)
                if (
                    row["stage"] != "COMPLETED"
                    or row["delivery"] != "CONFIRMED"
                    or not row["answer"]
                    or digest(row["prompt"]) != row["prompt_hash"]
                    or (rows and rows[0]["conv_id"] != row["conv_id"])
                ):
                    raise DockError("BROKEN_HISTORY")
                rows.append(row)
                head = row["parent"]
        return list(reversed(rows))

    def source_page(self, account, route):
        with self.tx() as c:
            record = c.execute(
                """SELECT last_ready FROM sessions
                WHERE account=? AND route=? AND binding='bound'""",
                (account, route),
            ).fetchone()
            if not record or not record[0]:
                raise DockError("UNMANAGED_PAGE")
            return fetch(c, record[0])


class SessionQueue(Queue):
    def describe(self, r, detail):
        result = super().describe(r, detail)
        if detail:
            result["file_evidence"] = file_evidence(r)
        return result

    def accept(self, args, *, approved_inputs=None):
        if self.db.layout:
            self.db.layout.project(args.dir)
        return super().accept(args, approved_inputs=approved_inputs)

    def check_references(self, body, fingerprints):
        history = None
        for rel, fingerprint in fingerprints.items():
            folder = rel.split("/")[0].casefold()
            if folder == "gemini-work":
                raise DockError("UNPUBLISHED_INPUT")
            if folder != ".gemini-task":
                continue
            if history is None:
                history = self.db.history(body.get("parent_task_id"))
            path = rel.split("/", 3)
            prior = next((t for t in history if len(path) == 4 and t["task_id"] == path[1]), None)
            if (
                not prior
                or path[2] != "files"
                or prior["conv_id"] != body.get("conv_id")
                or prior["project"] != body["project"]
            ):
                raise DockError("UNRELATED_ARTIFACT")
            files = json.loads(prior["manifest"])
            if not any(f["path"] == path[3] and f["sha256"] == fingerprint for f in files):
                raise DockError("ARTIFACT_CHANGED")
            try:
                self.db.artifacts(prior).publish(prior["answer"], files, verify_only=True)
            except OSError:
                raise DockError("ARTIFACT_CHANGED") from None

    def build_prompt(self, project, body, marker, task_id, fingerprints):
        if "bundle" in body:
            if not self.db.layout:
                raise DockError("M6_REQUIRED")
            proof.contract(body, fingerprints)
        self.check_references(body, fingerprints)
        mount = self.db.mount
        p = Path(project["path"])
        if self.db.layout:
            self.db.layout.project(p)
        elif not p.is_relative_to(self.db.home.parent) or p == self.db.home.parent:
            raise DockError("PROJECT_NOT_ALLOWED")
        outputs = body["outputs"]
        if fingerprints or outputs:
            folder = (p / "gemini-work" / task_id).relative_to(mount).as_posix()
            src = "、".join("in/" + f for f in fingerprints) or "无"
            dest = (
                "、".join(
                    "out/"
                    + s["path"]
                    + "("
                    + s["kind"]
                    + (",必含" + ",".join(s["required_keys"]) if s["required_keys"] else "")
                    + ")"
                    for s in outputs
                )
                or "无"
            )
            scope = (
                f"仅使用已连接的 {mount.name} 本地文件工具，严格限定在 {folder}/ 目录。"
                f"只读输入：{src}。仅新建输出：{dest}。不要访问其他目录、网络、云盘、浏览器或终端。"
            )
        else:
            scope = "仅使用本会话上下文，不使用工具，不访问文件或网络。"
        if "bundle" in body:
            scope += proof.instructions(body["bundle"]["mode"])
        prompt = (
            scope + body["text"] + " 聊天最后只回复两行纯文本，第一行写简短结果，"
            f"第二行写 GD_OK {marker}。失败则第一行写原因，第二行写 GD_ERROR {marker}。不要使用 Markdown。"
        )
        if "\n" in prompt or "\r" in prompt or "\u200b" in prompt or len(prompt) > PROMPT_LIMIT:
            raise DockError("UNSUPPORTED_PROMPT")
        return prompt
