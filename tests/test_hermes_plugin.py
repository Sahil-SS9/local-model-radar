"""The plugin's agent half, as Hermes loads it (sdk_plugin): the tools answer in chat on every surface,
including Hermes Mobile, which shares the gateway's chats but shows no plugin screens."""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hermes_sdk.commands import CliCommand
from hermes_sdk.testing import TestHost

from model_radar import hermes_plugin
from model_radar.sdk_plugin import plugin
from tests.test_surface import make_page

ROOT = Path(__file__).resolve().parents[1]


def declared_tools():
    text = (ROOT / "plugin.yaml").read_text()
    block = re.search(r"^provides_tools:\n((?:\s+- .+\n)+)", text, re.M)
    return sorted(line.strip()[2:] for line in block.group(1).splitlines())


class DeclarationTests(unittest.TestCase):
    def test_declares_exactly_the_tools_plugin_yaml_declares(self):
        self.assertEqual(plugin.declarations()["provides_tools"], declared_tools())
        commands = {item.name for item in plugin.extensions if isinstance(item, CliCommand)}
        self.assertIn("model-radar", commands)  # hermes model-radar ... (command-line parity)
        for tool in plugin.tools:
            self.assertEqual(tool.toolset, "model_radar")
            schema = {"model_radar_status": hermes_plugin.STATUS_SCHEMA,
                      "model_radar_model": hermes_plugin.MODEL_SCHEMA}[tool.name]
            self.assertEqual(tool.schema["description"], schema["description"])
            parameters = tool.schema["parameters"]
            self.assertEqual(parameters["type"], "object")
            self.assertEqual(parameters["required"], schema["parameters"].get("required", []))
            for name, wanted in schema["parameters"]["properties"].items():
                self.assertEqual({k: parameters["properties"][name][k] for k in wanted}, wanted)

    def test_the_plugin_name_matches_everywhere_hermes_reads_it(self):
        """The id must agree in plugin.yaml, the backend manifest and the Desktop half, or ctx.rest 404s."""
        yaml_name = re.search(r"^name:\s*(\S+)", (ROOT / "plugin.yaml").read_text(), re.M).group(1)
        manifest = json.loads((ROOT / "dashboard" / "manifest.json").read_text())
        desktop = (ROOT / "desktop" / "plugin.js").read_text()
        self.assertEqual(yaml_name, hermes_plugin.PLUGIN_ID)
        self.assertEqual(manifest["name"], hermes_plugin.PLUGIN_ID)
        self.assertEqual(manifest["api"], "plugin_api.py")
        self.assertIn(f"id: '{hermes_plugin.PLUGIN_ID}'", desktop)

    def test_the_desktop_half_stays_inside_the_sdk_surface(self):
        """Mirrors the catalog's desktop-surface lint (hermes plugins validate): no script markup, no dynamic code,
        imports only from the three allowed specifiers."""
        source = (ROOT / "desktop" / "plugin.js").read_text()
        for banned in (r"<script\b", r"createElement\(\s*['\"]script", r"(?<![\w$.])eval\(", r"\bnew\s+Function\(",
                       r"\bimport\(", r"\binnerHTML\b", r"\blocalStorage\b"):
            self.assertNotRegex(source, banned)
        imports = re.findall(r"^import .* from '([^']+)'", source, re.M)
        self.assertTrue(set(imports) <= {"@hermes/plugin-sdk", "react", "react/jsx-runtime"}, imports)

    def test_the_frame_and_the_plugin_agree_on_the_message_names(self):
        desktop = (ROOT / "desktop" / "plugin.js").read_text()
        loader = (ROOT / "src" / "model_radar" / "frame_loader.html").read_text()
        for name in ("model-radar:ready", "model-radar:boot"):
            self.assertIn(f"'{name}'", desktop)
            self.assertIn(f'"{name}"', loader)
        self.assertIn("'model-radar:open'", desktop)
        app = (ROOT / "page" / "src" / "app.js").read_text()
        self.assertIn('"model-radar:open"', app)  # the radar asks the plugin to open web links


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.host = TestHost(plugin)
        self.host.__enter__()

    def tearDown(self):
        self.host.dispose()
        self.tmp.cleanup()

    def call(self, name, args, data_dir):
        with mock.patch.dict(os.environ, {"MODEL_RADAR_DATA_DIR": str(data_dir)}):
            out = self.host.call_tool(name, args)
        self.assertIsInstance(out, str)
        return json.loads(out)

    def test_status_reads_the_plugin_data_folder(self):
        make_page(self.tmp.name)
        out = self.call("model_radar_status", {"limit": 1}, self.tmp.name)
        self.assertEqual(out["counts"], {"worth_testing": 3, "watching": 1})
        self.assertEqual(len(out["worth_testing"]), 1)

    def test_status_before_any_run_is_still_json(self):
        out = self.call("model_radar_status", {}, Path(self.tmp.name) / "empty")
        self.assertFalse(out["ready"])

    def test_the_model_tool_needs_a_name(self):
        make_page(self.tmp.name)
        self.assertIn("error", self.call("model_radar_model", {}, self.tmp.name))
        self.assertEqual(self.call("model_radar_model", {"query": "glimmer"}, self.tmp.name)["found"][0]["verdict"],
                         "worth testing")

    def test_a_broken_page_answers_with_an_error_not_an_exception(self):
        page = make_page(self.tmp.name)
        (page / "data.js").write_text("window.RADAR = {not json")
        self.assertIn("error", self.call("model_radar_status", {}, self.tmp.name))


if __name__ == "__main__":
    unittest.main()
