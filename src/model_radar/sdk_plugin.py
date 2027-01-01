"""The plugin as Hermes loads it: the two chat tools and `hermes model-radar`, declared with the Python plugin SDK.

The tools and the command do their work in hermes_plugin and plugin_cli, which the MCP server and the dashboard also
use, so this module is the only part that imports hermes_sdk."""
import argparse
import contextlib
import io
import os
from pathlib import Path
from typing import Annotated, Any

from hermes_sdk import CliArgument, CliContext, CliResult, Plugin, ToolCall, ToolParams
from pydantic import ConfigDict, Field

from model_radar import hermes_plugin, hostenv, net, plugin_cli

plugin = Plugin()

# The credentials plugin.yaml declares; a server key the user names in the machine list is not one of them.
DECLARED_SECRETS = ("ARTIFICIAL_ANALYSIS_API_KEY", "GH_TOKEN", "GITHUB_TOKEN", "HF_TOKEN")


def _data_dir(ctx):
    """The plugin's data folder for the serving profile (MODEL_RADAR_DATA_DIR overrides it, as elsewhere)."""
    folder = Path(os.environ.get("MODEL_RADAR_DATA_DIR") or ctx.services.data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _secrets(ctx):
    """Declared credentials through the profile's own lookup. A server key the user named comes from this command's
    environment, which Hermes loaded from the same profile."""
    def lookup(name):
        return ctx.services.secrets.get(name) if name in DECLARED_SECRETS else os.environ.get(name)
    return lookup


# The tools take what the old handlers took: anything, read the forgiving way, with extra keys ignored.


class StatusInputs(ToolParams, extra="ignore"):
    limit: Annotated[Any, Field(json_schema_extra={
        "type": "integer", "description": hermes_plugin.STATUS_SCHEMA["parameters"]["properties"]["limit"]["description"],
    })] = None


class ModelInputs(ToolParams, extra="ignore"):
    model_config = ConfigDict(json_schema_extra={"required": ["query"]})  # asked of the model, answered if missing

    query: Annotated[Any, Field(json_schema_extra={
        "type": "string", "description": hermes_plugin.MODEL_SCHEMA["parameters"]["properties"]["query"]["description"],
    })] = None


def model_radar_status(ctx: ToolCall, params: StatusInputs) -> str:
    page = _data_dir(ctx) / "page"
    return hermes_plugin._json_tool(lambda args: hermes_plugin._status(args, page))({"limit": params.limit})


def model_radar_model(ctx: ToolCall, params: ModelInputs) -> str:
    page = _data_dir(ctx) / "page"
    return hermes_plugin._json_tool(lambda args: hermes_plugin._model(args, page))({"query": params.query})


model_radar_status.__doc__ = hermes_plugin.STATUS_SCHEMA["description"]
model_radar_model.__doc__ = hermes_plugin.MODEL_SCHEMA["description"]
plugin.tool(model_radar_status, toolset=hermes_plugin.TOOLSET)
plugin.tool(model_radar_model, toolset=hermes_plugin.TOOLSET)


# `hermes model-radar ...`, one declared command per subcommand. The SDK has no "one or more" positional, so the
# repeatable words are a first positional and optional ones after it, up to the limits below.

MAX_ACCOUNTS = 25
MAX_MACHINE_FIELDS = 12
MAX_HARDWARE_FIELDS = 8


def _many(name, count, help_text):
    return (CliArgument(name, help=help_text),
            *(CliArgument(f"{name}{n}", optional=True, help=f"another {name}") for n in range(2, count + 1)))


def _gathered(args, name, count):
    return [value for value in (args.get(name if n == 1 else f"{name}{n}") for n in range(1, count + 1))
            if value is not None]


def _run(ctx: CliContext, namespace) -> CliResult:
    """plugin_cli prints its answer. The plugin host does not show a plugin's own stdout, so hand it to the CLI."""
    out, finished = io.StringIO(), False
    try:
        with contextlib.redirect_stdout(out), hostenv.served_home(ctx.services.profile_home), \
                net.secrets_from(_secrets(ctx)):
            status = plugin_cli.dispatch(namespace, _data_dir(ctx))
        finished = True
    finally:
        if not finished and out.getvalue():  # show what was said before it failed
            ctx.echo(out.getvalue().removesuffix("\n"))
    return CliResult(out.getvalue().removesuffix("\n"), status)


def _command(path, help_text, arguments=(), **fixed):
    """Declare `hermes model-radar <path>`; it runs plugin_cli.dispatch with what argparse used to give it."""
    def run(ctx: CliContext, args) -> CliResult:
        values = dict(args)
        for name, count in (("account", MAX_ACCOUNTS), ("field", MAX_MACHINE_FIELDS)):
            if name in values:
                values[f"{name}s"] = _gathered(values, name, count)
        return _run(ctx, argparse.Namespace(**{**fixed, **values}))

    plugin.cli_command(" ".join(("model-radar", *path.split())), help_text, arguments=tuple(arguments))(run)


_command("", "Model Radar: status and settings (hermes model-radar --help)", radar_cmd=None)
_command("status", "what is worth testing, how fresh the data is, what each machine serves", radar_cmd="status")
_command("settings", "show every setting", radar_cmd="settings")
_command("set", f"change one setting: {', '.join(plugin_cli.st.SIMPLE)}",
         (CliArgument("key"), CliArgument("value")), radar_cmd="set")

_command("x", "the X accounts to track", radar_cmd="x", x_cmd=None)
_command("x list", "list the accounts and whether each was found on X", radar_cmd="x", x_cmd="list")
_command("x check", "ask X about every account now (X's public embed lookup; nothing on your account)",
         radar_cmd="x", x_cmd="check")
_command("x collect", "copy the X scout's newest saved posts into the radar now", radar_cmd="x", x_cmd="collect")
_command("x add", "add accounts (with or without @); each is checked on X first",
         _many("account", MAX_ACCOUNTS, f"X account; up to {MAX_ACCOUNTS}"), radar_cmd="x", x_cmd="add")
_command("x remove", "remove accounts (with or without @)",
         _many("account", MAX_ACCOUNTS, f"X account; up to {MAX_ACCOUNTS}"), radar_cmd="x", x_cmd="remove")

_command("machines", "your machines and their model servers", radar_cmd="machines", m_cmd=None)
_command("machines list", "list the machines", radar_cmd="machines", m_cmd="list")
_command("machines set", f"change a machine: field=value with fields {', '.join(plugin_cli.FIELDS)}",
         (CliArgument("machine"), *_many("field", MAX_MACHINE_FIELDS, "field=value")),
         radar_cmd="machines", m_cmd="set")
_command("machines add", "add a machine: label=, box=, type=, purposes=coding:0.6,overall:0.4, optional "
         "model=, server=, key=, budget=",
         (CliArgument("machine"), *_many("field", MAX_MACHINE_FIELDS, "field=value")),
         radar_cmd="machines", m_cmd="add")
for _name in ("remove", "restore"):
    _command(f"machines {_name}", f"{_name} a machine", (CliArgument("machine"),),
             radar_cmd="machines", m_cmd=_name)

_command("hardware", "your hardware sizes: how much memory each kind of machine has", radar_cmd="hardware",
         h_cmd=None)
_command("hardware list", "list the hardware sizes and which machines use each", radar_cmd="hardware", h_cmd="list")
_command("hardware presets", "list ready-made memory sizes", radar_cmd="hardware", h_cmd="presets")
_command("hardware add", "add a preset size: add 16 kind=apple (default: other)",
         (CliArgument("preset"), CliArgument("kind", optional=True, default="kind=other", help="kind=KIND")),
         radar_cmd="hardware", h_cmd="add")


def _hardware_set(ctx: CliContext, args) -> CliResult:
    namespace = argparse.Namespace(radar_cmd="hardware", h_cmd="set", size=args["size"],
                                   fields=_gathered(args, "field", MAX_HARDWARE_FIELDS))
    return _run(ctx, namespace)


plugin.cli_command(
    "model-radar hardware set",
    f"set or add a hardware size: {', '.join(plugin_cli.HARDWARE_FIELDS)} (sizes in GB; weights is the room left "
    "for model files)",
    arguments=(CliArgument("size"), *_many("field", MAX_HARDWARE_FIELDS, "field=value")),
)(_hardware_set)
_command("hardware reset", "drop your change and go back to the shipped size", (CliArgument("size"),),
         radar_cmd="hardware", h_cmd="reset")

_command("testing", "the testing switch, and running a test (off by default)", radar_cmd="testing", t_cmd=None)
_command("testing status", "whether testing is on, the running test, recent results, downloads",
         radar_cmd="testing", t_cmd="status")
_command("testing on", "switch testing on (needs the test machine, server, downloads folder, launch command)",
         radar_cmd="testing", t_cmd="on")


def _testing_off(ctx: CliContext, args) -> CliResult:
    if sum(bool(args[name]) for name in ("now", "after", "cancel")) > 1:
        return CliResult("Choose only one of --now, --after and --cancel.", 2)
    namespace = argparse.Namespace(radar_cmd="testing", t_cmd="off", **args)
    return _run(ctx, namespace)


plugin.cli_command(
    "model-radar testing off", "switch testing off; during a test, say what happens to it",
    arguments=(CliArgument("--now", flag=True, help="stop the running test at once"),
               CliArgument("--after", flag=True, help="let the running test finish, then stop"),
               CliArgument("--cancel", flag=True, help="change nothing; testing stays on")),
)(_testing_off)
_command("testing run", "run one test now (tests start only this way; no scheduled job starts one yet)",
         radar_cmd="testing", t_cmd="run")
_command("testing keep", "keep a download so it is never deleted automatically", (CliArgument("key"),),
         radar_cmd="testing", t_cmd="keep")
_command("phone", "send the daily summary to the Hermes Mobile app as an alert (or stop)",
         (CliArgument("state", choices=("on", "off")),), radar_cmd="phone")
