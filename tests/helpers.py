import copy
import json
from datetime import datetime, timezone
from pathlib import Path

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
