import copy
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def real_config():
    d = ROOT / "config"
    return (json.loads((d / "radar.json").read_text()), json.loads((d / "slots.json").read_text()),
            json.loads((d / "watch.json").read_text()))


def ts(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc) if "+" not in s else datetime.fromisoformat(s)


class FakeFetch:
    """Routes URL substrings to canned responses; records every call. Never touches the network."""

    def __init__(self, json_routes=None, text_routes=None):
        self.json_routes = json_routes or {}
        self.text_routes = text_routes or {}
        self.calls = []

    def _match(self, routes, url):
        for key, value in routes.items():
            if key in url:
                return copy.deepcopy(value)
        raise AssertionError(f"unexpected URL in test: {url}")

    def get_json(self, url):
        self.calls.append(url)
        return self._match(self.json_routes, url)

    def get_text(self, url):
        self.calls.append(url)
        return self._match(self.text_routes, url)


def run_cli(argv, data_dir):
    """`hermes model-radar ARGV` as Hermes runs it (the longest declared command name, then its arguments), with the
    plugin's data in data_dir. Returns the exit status."""
    from hermes_sdk.commands import CliCommand
    from hermes_sdk.testing import TestHost

    from model_radar.sdk_plugin import plugin

    names = {item.name for item in plugin.extensions if isinstance(item, CliCommand)}
    words = ["model-radar", *argv]
    name = next(" ".join(words[:n]) for n in range(len(words), 0, -1) if " ".join(words[:n]) in names)
    with mock.patch.dict(os.environ, {"MODEL_RADAR_DATA_DIR": str(data_dir)}), TestHost(plugin) as host:
        result = host.run_command(name, words[len(name.split()):])
    if result.text:
        print(result.text)
    return result.status
