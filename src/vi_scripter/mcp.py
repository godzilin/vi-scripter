"""MCP server over stdio (JSON-RPC, one message per line), with no dependencies."""
import base64
import io
import json
import subprocess
import sys
from pathlib import Path

from . import __version__, cli

INSTRUCTIONS = """Edit and run LabVIEW VIs. Paths are the paths Windows sees.
- Send several commands in one `vi_commands` call; it stops at the first failure.
- There is no undo besides `revert`: work on a copy, never `save` over the user's VI unasked.
- `run` executes real code: ask first if the VI may drive hardware, write files or use the network.
- Name terminals instead of listing them: `wire VI x@300,200 y@500,200`, `create control VI x`.
- Prefer `#id` (from `objects`, `terms`, or the output of `add`) to indices.
- Check your work with `vi_image` and `state`.
- Default is headless. If the user wants to watch, run `show` first, and `hide` afterwards.
- When done, `save` if wanted, then `quit`."""


def tools():
    return [
        {
            "name": "vi_commands",
            "description": "Run vi-scripter commands, one per line, stopping at the first failure. "
                           "Quote arguments containing spaces with single quotes.\n\n" + cli.usage(),
            "inputSchema": {
                "type": "object",
                "properties": {"commands": {"type": "string", "description": "one command per line"}},
                "required": ["commands"],
            },
        },
        {
            "name": "vi_image",
            "description": "Picture of a VI's block diagram or front panel, to check layout and wiring.",
            "inputSchema": {
                "type": "object",
                "properties": {"path": {"type": "string"},
                               "what": {"type": "string", "enum": ["diagram", "panel"]}},
                "required": ["path"],
            },
        },
    ]


def run_ops(ops):
    config = cli.load_config()
    local = not config.get("guest_dir")
    out = io.StringIO()
    code = cli.execute(config, [cli.prepare(op, local) for op in ops], out)
    return code, out.getvalue()


def text(message, failed=False):
    return {"content": [{"type": "text", "text": message}], "isError": failed}


def call_tool(name, arguments):
    try:
        if name == "vi_commands":
            ops = cli.parse_batch(str(arguments.get("commands", "")))
            if not ops:
                return text("no commands", True)
            code, output = run_ops(ops)
            return text(output.strip() or "ok", code != 0)
        if name == "vi_image":
            code, output = run_ops([["image", str(arguments["path"]), arguments.get("what", "diagram")]])
            if code:
                return text(output.strip(), True)
            return {"content": [{"type": "image", "mimeType": "image/png",
                                 "data": base64.b64encode(Path(line).read_bytes()).decode()}
                                for line in output.splitlines()], "isError": False}
        return text(f"unknown tool: {name}", True)
    except (cli.UsageError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        return text(f"{type(error).__name__}: {error}", True)


def handle(message):
    """Return the reply for one request, or None for notifications."""
    if "id" not in message:
        return None
    method, params = message.get("method"), message.get("params") or {}
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    if method == "initialize":
        reply["result"] = {
            "protocolVersion": params.get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "vi-scripter", "version": __version__},
            "instructions": INSTRUCTIONS,
        }
    elif method == "ping":
        reply["result"] = {}
    elif method == "tools/list":
        reply["result"] = {"tools": tools()}
    elif method == "tools/call":
        reply["result"] = call_tool(params.get("name"), params.get("arguments") or {})
    else:
        reply["error"] = {"code": -32601, "message": f"unknown method: {method}"}
    return reply


def serve(stdin=None, stdout=None):
    if stdin is None:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        stdin, stdout = sys.stdin, sys.stdout
    for line in stdin:
        if not line.strip():
            continue
        try:
            reply = handle(json.loads(line))
        except (ValueError, TypeError, AttributeError):
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if reply is not None:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()
    return 0
