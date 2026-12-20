"""The Model Radar plugin's agent half: where the plugin keeps its data, and the tools any chat can call.

Hermes calls register(ctx) once. The tools work on every surface that shares the gateway's chats, including Hermes
Mobile, which shows no plugin screens: asking "anything new on the model radar?" from a phone reaches them.
"""
import json
import os
from pathlib import Path

from model_radar import surface

PLUGIN_ID = "model-radar"
TOOLSET = "model_radar"

STATUS_SCHEMA = {
    "name": "model_radar_status",
    "description": (
        "Model Radar's current picture of local AI models: which new models are worth testing on the user's own "
        "machines and why, how many are being watched, how fresh the data is, what each machine is serving, and any "
        "source that needs attention. Use it when the user asks what is new, what to try, or how the radar is doing."
    ),
    "parameters": {
        "type": "object",
        "properties": {"limit": {"type": "integer", "description": "How many worth-testing models to list (1-20, "
                                                                   "default 5)"}},
    },
}
MODEL_SCHEMA = {
    "name": "model_radar_model",
    "description": (
        "Look up one model on Model Radar by part of its name: its verdict (worth testing or watching), the machines "
        "it fits, the reason, and its scores per purpose (coding, research, writing and so on)."
    ),
    "parameters": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "Part of the model's name, e.g. 'qwen4' or "
                                                                  "'glimmer'"}},
        "required": ["query"],
    },
}


def data_dir():
    """The plugin's data folder: Hermes's per-plugin data root, so it survives plugin updates and removal.
    MODEL_RADAR_DATA_DIR overrides it (tests, rehearsals)."""
    env = os.environ.get("MODEL_RADAR_DATA_DIR")
    if env:
        return Path(env)
    from plugins.plugin_storage import plugin_data_dir  # only importable inside Hermes
    return plugin_data_dir(PLUGIN_ID)


def page_dir():
    return data_dir() / "page"


def state_dir():
    return data_dir() / "state"


def settings_path():
    """The plugin's settings, in its state folder: the same file the daily run reads."""
    return state_dir() / "settings.json"


def load_settings():
    """The shipped config and the saved settings over it."""
    from model_radar import settings
    from model_radar.config import load_config
    conf = load_config()
    return conf, settings.load(settings_path(), conf)


def x_fetch():
    """The fetcher for X account checks (X's public embed lookup; https only, paced, size-capped)."""
    from model_radar.net import Fetcher
    return Fetcher(pause_s=0.2, timeout=10)


def _status(args):
    try:
        limit = min(20, max(1, int(args.get("limit") or 5)))
    except (TypeError, ValueError):
        limit = 5
    return surface.summary(page_dir(), limit=limit)


def _model(args):
    query = str(args.get("query") or "").strip()
    if not query:
        return {"error": "give part of a model's name, for example 'qwen4' or 'glimmer'"}
    return surface.model_detail(page_dir(), query)


def _json_tool(fn):
    """Hermes tool handlers take the arguments dict and always return a JSON string, errors included."""
    def handler(args, **kwargs):
        try:
            return json.dumps(fn(args or {}))
        except Exception as exc:  # a damaged data file must not break the chat
            return json.dumps({"error": f"Model Radar could not read its data: {type(exc).__name__}: {exc}"[:300]})
    return handler


def register(ctx):
    from model_radar import plugin_cli
    ctx.register_tool(name="model_radar_status", toolset=TOOLSET, schema=STATUS_SCHEMA, handler=_json_tool(_status))
    ctx.register_tool(name="model_radar_model", toolset=TOOLSET, schema=MODEL_SCHEMA, handler=_json_tool(_model))
    ctx.register_cli_command(name="model-radar", help="Model Radar: status and settings (hermes model-radar --help)",
                             setup_fn=plugin_cli.setup, handler_fn=plugin_cli.handle)
