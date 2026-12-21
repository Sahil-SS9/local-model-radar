"""Model Radar as an MCP server over stdio: the radar's two questions for any MCP client, with no Hermes.

    python3 -m model_radar.mcp_server [--page <folder>]

"What is the radar's current picture?" (model_radar_status) and "what does it say about this model?"
(model_radar_model) are the same two tools, with the same input schemas and the same answers, as the Hermes plugin's.

Read-only by construction: the server reads the page folder the daily run built (`data.js`) through `surface`, and
nothing else. It never runs the radar, never writes a file, never opens a network connection and starts no process.
Standard library only; the Hermes plugin module is imported for its schema constants, and that module imports
nothing from Hermes at load time. Protocol messages are newline-delimited JSON-RPC 2.0 on stdin/stdout; stdout carries
nothing else, and everything the server says about itself goes to stderr.
"""
import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from model_radar import __version__, surface
from model_radar.hermes_plugin import MODEL_SCHEMA, STATUS_SCHEMA

SERVER_NAME = "model-radar"
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")  # newest first; the server's own latest

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603

NO_PAGE = ("No Model Radar page has been built yet. Build one with: python3 -m model_radar --state <state folder> "
           "daily --publish <page folder> (the page folder must already exist), then start this server with "
           "--page <page folder>, or set MODEL_RADAR_DATA_DIR to a folder that holds it as 'page'.")
EMPTY_NAME = "give part of a model's name, for example 'qwen4' or 'glimmer'"  # the plugin's own wording
# What a page that is missing, half written or not a radar page at all raises while it is checked (a data file that
# is cut off, not text, nested too deep to parse, or without a readable generated_at).
UNREADABLE = (OSError, ValueError, KeyError, TypeError, RecursionError)

TOOLS = (STATUS_SCHEMA, MODEL_SCHEMA)
STATUS_TOOL, MODEL_TOOL = str(STATUS_SCHEMA["name"]), str(MODEL_SCHEMA["name"])


def log(text):
    print(f"model-radar-mcp: {text}", file=sys.stderr, flush=True)


def resolve_page(page=None, environ=None):
    """The page folder: --page, then MODEL_RADAR_DATA_DIR/page, then $RADAR_STATE_DIR/../page, whichever exists
    first (an explicit --page is final: it never falls back to another folder). None when there is none."""
    env = os.environ if environ is None else environ
    if page:
        return Path(page).expanduser()
    candidates = []
    if env.get("MODEL_RADAR_DATA_DIR"):
        candidates.append(Path(env["MODEL_RADAR_DATA_DIR"]).expanduser() / "page")
    if env.get("RADAR_STATE_DIR"):
        candidates.append(Path(env["RADAR_STATE_DIR"]).expanduser() / ".." / "page")
    return next((c for c in candidates if c.is_dir()), None)


class ToolError(Exception):
    """A tool call that cannot be answered as asked: reported to the client as a tool error, never a crash."""

    def __init__(self, payload):
        super().__init__(str(payload))
        self.payload = payload


def _status(args, page):
    """Read the arguments exactly as the plugin's handler does (hermes_plugin._status)."""
    try:
        limit = min(20, max(1, int(args.get("limit") or 5)))
    except (TypeError, ValueError):
        limit = 5
    return surface.summary(page, limit=limit)


def _model(args, page):
    """Read the arguments exactly as the plugin's handler does (hermes_plugin._model)."""
    query = str(args.get("query") or "").strip()
    if not query:
        raise ToolError({"error": EMPTY_NAME})
    return surface.model_detail(page, query)


HANDLERS = {STATUS_TOOL: _status, MODEL_TOOL: _model}


def _no_page(name):
    out = {"ready": False, "message": NO_PAGE}
    return dict(out, found=[]) if name == MODEL_TOOL else out


def _check_page(page):
    """Raise unless `page` holds a whole radar page's data: a half-written or foreign data.js is no page yet."""
    data = surface.read_data(page)  # a missing, cut-off or non-text file raises here
    if not isinstance(data, dict):
        raise ValueError("the page data is not an object")
    datetime.fromisoformat(data["generated_at"])


def call_tool(name, arguments, page_arg=None, environ=None):
    """The MCP result for one tool call: {"content": [one text block of JSON], "isError": bool}."""
    handler = HANDLERS.get(name)
    if handler is None:
        return _result({"error": f"unknown tool '{name}': this server has {STATUS_TOOL} and {MODEL_TOOL}"}, True)
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return _result({"error": "the tool's arguments must be an object of named values"}, True)
    page = resolve_page(page_arg, environ)  # resolved per call: a page built after the server started is found
    if page is None:
        return _result(_no_page(name), False)
    try:
        _check_page(page)
    except UNREADABLE:  # no page yet, a half-written one, or one without a readable date: the build instruction
        return _result(_no_page(name), False)
    try:
        return _result(handler(arguments, page), False)
    except ToolError as err:
        return _result(err.payload, True)
    except Exception as exc:  # a page that reads but cannot be used (a damaged field): the plugin's own wording
        text = f"Model Radar could not read its data: {type(exc).__name__}: {exc}"[:300]
        log(f"{name} failed: {text}")
        return _result({"error": text}, True)


def _result(payload, is_error):
    return {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": is_error}


def _error(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _ok(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def handle(message, page_arg=None, environ=None):
    """One decoded message to its reply (a dict), or None when none is due (notifications)."""
    if not isinstance(message, dict):
        return _error(None, INVALID_REQUEST, "a request is a JSON object")
    mid = message.get("id")
    has_id = "id" in message
    if mid is not None and (isinstance(mid, bool) or not isinstance(mid, (str, int))):
        return _error(None, INVALID_REQUEST, "the id must be text, a number or null")
    method = message.get("method")
    if message.get("jsonrpc") != "2.0" or not isinstance(method, str):
        if "result" in message or "error" in message:
            return None  # a client's reply to something: this server asks nothing, so nothing is waiting for it
        return _error(mid, INVALID_REQUEST, "a request is a JSON-RPC 2.0 object with a method")
    params = message.get("params")
    if not has_id:
        return None  # a notification (notifications/initialized, notifications/cancelled, ...): never answered
    if method == "initialize":
        asked = params.get("protocolVersion") if isinstance(params, dict) else None
        return _ok(mid, {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                         "capabilities": {"tools": {}},
                         "serverInfo": {"name": SERVER_NAME, "version": __version__},
                         "instructions": "Read-only view of the Model Radar page the daily run built."})
    if method == "ping":
        return _ok(mid, {})
    if method == "tools/list":
        return _ok(mid, {"tools": [{"name": t["name"], "description": t["description"],
                                    "inputSchema": t["parameters"]} for t in TOOLS]})
    if method == "tools/call":
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return _error(mid, INVALID_PARAMS, "tools/call needs params with the tool's name")
        return _ok(mid, call_tool(params["name"], params.get("arguments"), page_arg, environ))
    return _error(mid, METHOD_NOT_FOUND, f"method not found: {method}")


def _decode(line):
    """The message in one input line, or an error reply for a line that is not JSON."""
    try:
        return json.loads(line.decode("utf-8")), None
    except (UnicodeDecodeError, ValueError):
        return None, _error(None, PARSE_ERROR, "parse error: the line is not valid JSON")


def serve(stdin, stdout, page=None, environ=None):
    """Answer messages from `stdin` (binary lines) onto `stdout` (binary) until the input ends. Returns the exit code."""
    for line in stdin:
        if not line.strip():
            continue
        message, reply = _decode(line)
        if reply is None:
            try:
                reply = handle(message, page, environ)
            except Exception as exc:  # a bug here must not take the connection down
                log(f"internal error: {type(exc).__name__}: {exc}"[:300])
                mid = message.get("id") if isinstance(message, dict) else None
                reply = _error(mid if isinstance(mid, (str, int)) and not isinstance(mid, bool) else None,
                               INTERNAL_ERROR, "internal error")
        if reply is not None:
            stdout.write(json.dumps(reply).encode("utf-8") + b"\n")
            stdout.flush()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python3 -m model_radar.mcp_server",
        description="Model Radar as a read-only MCP server on stdio (tools: model_radar_status, model_radar_model).")
    parser.add_argument("--page", help="the built radar page folder (default: $MODEL_RADAR_DATA_DIR/page, then "
                                       "$RADAR_STATE_DIR/../page)")
    args = parser.parse_args(argv)
    shown = resolve_page(args.page)
    log(f"ready (stdio), page folder: {shown if shown else 'none yet'}")
    try:
        return serve(sys.stdin.buffer, sys.stdout.buffer, page=args.page)
    except KeyboardInterrupt:
        return 0
    except BrokenPipeError:  # the client went away while we were answering
        return 0


if __name__ == "__main__":
    sys.exit(main())
