"""Only three MCP tools. No worker, desktop or database is used in probe mode."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from . import __version__
from .contracts import TOOLS, DockError, Status, parse

NAME = "geminidock-silent"
PROBE = {
    "schema_version": 1,
    "mode": "probe",
    "status": "ok",
    "probe": "M0_STATUS_OK",
    "tools": list(TOOLS),
    "desktop_actions": 0,
}


class Probe:
    """Read-only health check, without constructing a worker or database."""

    async def call(self, args):
        if not isinstance(args, Status):
            raise DockError("PROBE_READ_ONLY")
        return PROBE


def build(service=None):
    if service is None:
        service = Probe()
    schemas = [
        types.Tool(
            name=name,
            description=getattr(service, "descriptions", {}).get(name, desc),
            input_schema=model.model_json_schema(),
        )
        for name, (model, desc) in TOOLS.items()
    ]

    async def list_tools(ctx, params):
        return types.ListToolsResult(tools=schemas)

    async def call_tool(ctx, params):
        failed = False
        try:
            args = parse(params.name, params.arguments or {})
            payload = await service.call(args)
        except DockError as exc:
            payload, failed = exc.payload(), True
        except Exception as exc:
            print("request error:", type(exc).__name__, file=sys.stderr)
            payload, failed = DockError("INTERNAL_ERROR", next_action="REVIEW").payload(), True
        text = json.dumps(payload, ensure_ascii=False)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=text)],
            structured_content=payload,
            is_error=failed,
        )

    return Server(NAME, version=__version__, on_list_tools=list_tools, on_call_tool=call_tool)


class ObservedInput:
    """Record protocol and tool metadata without writing arguments to the trace."""

    def __init__(self, stream, path):
        self.stream, self.path = stream, path

    def __getattr__(self, name):
        return getattr(self.stream, name)

    async def __aenter__(self):
        await self.stream.__aenter__()
        return self

    async def __aexit__(self, *args):
        return await self.stream.__aexit__(*args)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return await self.receive()
        except Exception as ex:
            import anyio

            if isinstance(ex, anyio.EndOfStream):
                raise StopAsyncIteration from ex
            raise

    async def receive(self):
        msg = await self.stream.receive()
        if hasattr(msg, "message"):
            data = msg.message.model_dump(by_alias=True)
            p = data.get("params") or {}
            row = {
                "method": data.get("method"),
                "version": p.get("protocolVersion")
                or (p.get("_meta") or {}).get("io.modelcontextprotocol/protocolVersion"),
                "capabilities": sorted((p.get("capabilities") or {}).keys()),
                "tool": p.get("name") if p.get("name") in TOOLS else None,
            }
            with self.path.open("a", encoding="utf-8") as fp:
                print(json.dumps(row), file=fp)
        return msg


async def serve(service, trace=None):
    app = build(service)
    async with stdio_server() as (rx, tx):
        if trace is not None:
            rx = ObservedInput(rx, trace)
        await app.run(rx, tx, app.create_initialization_options())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--probe", action="store_true")
    mode.add_argument("--profile")
    ap.add_argument("--home", type=Path)
    ap.add_argument("--trace", type=Path)
    args = ap.parse_args()
    service = None
    if args.profile is not None:
        if not args.profile.strip():
            ap.error("--profile cannot be empty")
        if args.trace:
            ap.error("--trace requires --probe")
        from .service import Service

        service = Service.from_profile(args.home, args.profile)
    asyncio.run(serve(service, args.trace))


if __name__ == "__main__":
    main()
