"""MCP input validation and stable hashes. No filesystem or UI side effects."""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class DockError(Exception):
    def __init__(self, code: str, **details):
        self.code = code
        self.details = details
        super().__init__(code)

    def payload(self):
        return {
            "schema_version": 1,
            "status": "error",
            "reason_code": self.code,
            "retryable": False,
            "next_action": "REVIEW" if self.details.get("task_id") else "FIX_INPUT",
            **self.details,
        }


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def digest(value):
    return hashlib.sha256(encode(value).encode("utf-8")).hexdigest()


def request_pin(args):
    """A transport retry can change its wait policy, never its request contents."""
    return digest(args.model_dump(exclude={"background", "wait_seconds"}, exclude_none=True))


Key = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{8,128}$")]
Name = Annotated[str, Field(min_length=1, max_length=512)]
Text = Annotated[str, Field(min_length=1, max_length=8000)]
Minutes = Annotated[float, Field(ge=1, le=120)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Output(Strict):
    path: Name
    kind: Literal["json", "text", "markdown"]
    required_keys: list[Name] = Field(default_factory=list, max_length=64)

    @model_validator(mode="after")
    def check_keys(self):
        if self.kind != "json" and self.required_keys:
            raise ValueError("only JSON outputs support required_keys")
        return self


class Bundle(Strict):
    sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    mode: Literal["review", "patch"]


class Write(Strict):
    request_id: Key
    dir: Name
    inputs: list[Name] = Field(default_factory=list, max_length=20)
    outputs: list[Output] = Field(default_factory=list, max_length=20)
    bundle: Bundle | None = None
    background: bool = True
    wait_seconds: float = Field(default=30, ge=1, le=120)
    timeout_min: Minutes | None = None
    timeout: Minutes | None = None

    def canonical(self, project):
        body = self.brief_text if isinstance(self, Dispatch) else self.text
        if not body.strip() or "\0" in body:
            raise DockError("INVALID_TEXT")
        if self.timeout and self.timeout_min and self.timeout != self.timeout_min:
            raise DockError("CONFLICTING_TIMEOUT")
        request = self.model_dump(
            exclude_none=True,
            exclude={
                "request_id",
                "background",
                "wait_seconds",
                "timeout",
                "timeout_min",
                "dir",
                "brief_text",
                "text",
            },
        )
        request.update(
            project=project,
            kind="dispatch" if isinstance(self, Dispatch) else "followup",
            text=body.replace("\r\n", "\n").replace("\r", "\n"),
        )
        for item in request["outputs"]:
            item["path"] = item["path"].replace("\\", "/")
            item["required_keys"] = sorted(set(item["required_keys"]))
        request["inputs"] = [p.replace("\\", "/") for p in request["inputs"]]
        return request, self.timeout_min or self.timeout or 15.0


class Dispatch(Write):
    brief_text: Text


class Followup(Write):
    conv_id: Key
    parent_task_id: Key
    text: Text


class Status(Strict):
    task_id: Key | None = None
    request_id: Key | None = None
    all: bool = False
    offset: int = Field(default=0, ge=0, le=1_000_000)
    limit: int = Field(default=20, ge=1, le=100)


TOOLS = {
    "dispatch": (Dispatch, "M0–M2 离线模拟新任务。首次分配稳定 request_id，超时先查 status。"),
    "followup": (Followup, "只模拟指定会话与父轮次的追问，不能自动新开会话。"),
    "status": (
        Status,
        "只读查询模拟任务。按 task_id 或 request_id 单查，无参数列出活跃或阻塞任务。",
    ),
}


def parse(name, args):
    if name not in TOOLS:
        raise DockError("UNKNOWN_TOOL")
    if isinstance(args, dict) and args.get("model"):
        raise DockError("UNSUPPORTED_OPTION")
    try:
        result = TOOLS[name][0].model_validate(args)
    except ValidationError as exc:
        raise DockError(
            "INVALID_ARGUMENTS", fields=[".".join(map(str, e["loc"])) for e in exc.errors()]
        ) from None
    if isinstance(result, Status) and (result.task_id or result.request_id):
        if (result.task_id and result.request_id) or {
            "all",
            "limit",
            "offset",
        } & result.model_fields_set:
            raise DockError("INVALID_SELECTOR")
    return result
