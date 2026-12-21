"""The stdio MCP server (lane 2): any MCP client (Claude Code, Codex, OpenCode) can ask the radar the two questions
a Hermes user can, without Hermes. Driven as a real subprocess over stdin/stdout, with a page built from the fixtures
of tests/test_surface.py."""
import ast
import builtins
import copy
import io
import json
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from model_radar import collectors, hermes_plugin, surface
from tests.test_surface import DATA, make_page

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
PAGE_DATA = dict(copy.deepcopy(DATA), generated_at="2026-01-01T00:00:00+00:00")  # old on purpose: stable "stale"
TIMEOUT = 15


class Session:
    """One server subprocess, spoken to over newline-delimited JSON-RPC. Its environment is explicit and isolated:
    nothing of the user's real HOME, Hermes home or radar data folders reaches it."""

    def __init__(self, test, *args, env=None, argv=None, cwd=None):
        self.home = tempfile.mkdtemp(prefix="model-radar-mcp-home-")
        test.addCleanup(self.close)
        base = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1",
                "HOME": self.home, "HERMES_HOME": os.path.join(self.home, "hermes"), "TMPDIR": self.home,
                "LANG": "C.UTF-8"}
        base.update(env or {})
        self.proc = subprocess.Popen(argv or [sys.executable, "-m", "model_radar.mcp_server", *args],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=base,
                                     cwd=cwd or self.home)
        self.buffer, self.seen, self.next_id = b"", [], 1

    def send_raw(self, data):
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def send(self, message):
        self.send_raw(json.dumps(message).encode() + b"\n")

    def _line(self, timeout=TIMEOUT):
        end = time.monotonic() + timeout
        fd = self.proc.stdout.fileno()
        while b"\n" not in self.buffer:
            wait = end - time.monotonic()
            if wait <= 0 or not select.select([fd], [], [], wait)[0]:
                raise AssertionError(f"no reply from the server in {timeout}s; stderr: {self._stderr_now()}")
            chunk = os.read(fd, 65536)
            if not chunk:
                raise AssertionError(f"the server closed its output; exit {self.proc.poll()}; "
                                     f"stderr: {self._stderr_now()}")
            self.buffer += chunk
        line, _, self.buffer = self.buffer.partition(b"\n")
        self.seen.append(line)
        return line

    def _stderr_now(self):
        try:
            self.proc.kill()
            return self.proc.stderr.read().decode(errors="replace")[-600:]
        except Exception:
            return "(unreadable)"

    def reply(self):
        return json.loads(self._line())

    def call(self, method, params=None, **extra):
        mid = self.next_id
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": mid, "method": method}
        if params is not None:
            message["params"] = params
        message.update(extra)
        self.send(message)
        got = self.reply()
        assert got.get("id") == mid, got
        return got

    def tool(self, name, arguments=None):
        params = {"name": name}
        if arguments is not None:
            params["arguments"] = arguments
        return self.call("tools/call", params)

    def finish(self):
        """Close stdin, wait for the exit, return (exit code, stdout lines not yet read, stderr text)."""
        self.proc.stdin.close()
        code = self.proc.wait(timeout=TIMEOUT)
        rest = self.buffer + self.proc.stdout.read()
        self.seen.extend(line for line in rest.split(b"\n") if line)
        return code, self.proc.stderr.read().decode(errors="replace")

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        shutil.rmtree(self.home, ignore_errors=True)
        for pipe in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                pipe.close()
            except Exception:
                pass


def content_of(response):
    """The one text block of a tool result, parsed."""
    result = response["result"]
    assert len(result["content"]) == 1 and result["content"][0]["type"] == "text", result
    return json.loads(result["content"][0]["text"])


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.page = make_page(self.tmp.name, PAGE_DATA)

    def session(self, *args, **kwargs):
        return Session(self, *args, **kwargs)

    def ready(self, *args, **kwargs):
        s = self.session(*args, **kwargs)
        s.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                              "clientInfo": {"name": "test", "version": "0"}})
        s.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return s


class HandshakeTests(ServerCase):
    def test_initialize_returns_the_protocol_version_the_server_name_and_a_tools_capability(self):
        s = self.session("--page", str(self.page))
        got = s.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "test", "version": "0"}})
        result = got["result"]
        self.assertEqual(got["jsonrpc"], "2.0")
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertEqual(result["serverInfo"]["name"], "model-radar")
        self.assertTrue(result["serverInfo"]["version"])
        self.assertIsInstance(result["capabilities"]["tools"], dict)
        self.assertNotIn("resources", result["capabilities"])

    def test_an_unknown_protocol_version_gets_the_servers_own_latest_one(self):
        s = self.session("--page", str(self.page))
        got = s.call("initialize", {"protocolVersion": "1999-01-01", "capabilities": {}, "clientInfo": {}})
        self.assertRegex(got["result"]["protocolVersion"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertNotEqual(got["result"]["protocolVersion"], "1999-01-01")

    def test_the_initialized_notification_gets_no_reply_and_ping_answers_empty(self):
        s = self.ready("--page", str(self.page))
        got = s.call("ping")  # the first line back is ping's: the notification produced nothing
        self.assertEqual(got["result"], {})

    def test_a_request_id_may_be_a_string(self):
        s = self.session("--page", str(self.page))
        s.send({"jsonrpc": "2.0", "id": "abc-1", "method": "ping"})
        self.assertEqual(s.reply(), {"jsonrpc": "2.0", "id": "abc-1", "result": {}})


class ToolListTests(ServerCase):
    def test_exactly_the_two_plugin_tools_with_the_plugins_input_schemas(self):
        s = self.ready("--page", str(self.page))
        tools = s.call("tools/list")["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["model_radar_status", "model_radar_model"])
        plugin = {"model_radar_status": hermes_plugin.STATUS_SCHEMA, "model_radar_model": hermes_plugin.MODEL_SCHEMA}
        for tool in tools:
            schema = plugin[tool["name"]]
            self.assertEqual(tool["inputSchema"], schema["parameters"])
            self.assertEqual(tool["description"], schema["description"])
        self.assertEqual(sorted(t["name"] for t in tools), sorted(plugin))


class ToolCallTests(ServerCase):
    def test_status_returns_what_surface_summary_returns_on_that_page(self):
        s = self.ready("--page", str(self.page))
        got = s.tool("model_radar_status", {})
        self.assertFalse(got["result"].get("isError", False))
        self.assertEqual(content_of(got), surface.summary(self.page))
        self.assertEqual(content_of(got)["counts"], {"worth_testing": 3, "watching": 1})

    def test_status_limit_is_honoured_and_clamped_like_the_plugins(self):
        s = self.ready("--page", str(self.page))
        self.assertEqual(len(content_of(s.tool("model_radar_status", {"limit": 1}))["worth_testing"]), 1)
        self.assertEqual(content_of(s.tool("model_radar_status", {"limit": 99})), surface.summary(self.page, limit=20))
        self.assertEqual(content_of(s.tool("model_radar_status", {"limit": -3})), surface.summary(self.page, limit=1))
        self.assertEqual(content_of(s.tool("model_radar_status", {"limit": None})), surface.summary(self.page, limit=5))
        self.assertEqual(content_of(s.tool("model_radar_status")), surface.summary(self.page, limit=5))

    def test_model_with_a_known_name_returns_what_surface_model_detail_returns(self):
        s = self.ready("--page", str(self.page))
        got = s.tool("model_radar_model", {"query": "glimmer"})
        self.assertFalse(got["result"].get("isError", False))
        self.assertEqual(content_of(got), surface.model_detail(self.page, "glimmer"))
        self.assertEqual(content_of(got)["found"][0]["verdict"], "worth testing")
        self.assertEqual(content_of(s.tool("model_radar_model", {"query": "  E/F "})),
                         surface.model_detail(self.page, "  E/F "))

    def test_model_with_an_unknown_name_says_so_plainly(self):
        s = self.ready("--page", str(self.page))
        got = content_of(s.tool("model_radar_model", {"query": "no-such-model"}))
        self.assertEqual(got, surface.model_detail(self.page, "no-such-model"))
        self.assertIn("No model matching", got["message"])

    def test_model_with_an_empty_name_returns_the_plain_error_the_plugin_gives(self):
        plugin_error = json.loads(hermes_plugin._json_tool(hermes_plugin._model)({"query": ""}))
        self.assertEqual(list(plugin_error), ["error"])
        s = self.ready("--page", str(self.page))
        for arguments in ({"query": ""}, {"query": "   "}, {}, {"query": None}):
            got = s.tool("model_radar_model", arguments)
            self.assertEqual(content_of(got), plugin_error, arguments)
            self.assertTrue(got["result"]["isError"], arguments)

    def test_both_tools_give_the_same_answers_as_the_hermes_plugin_handlers(self):
        with mock.patch.dict(os.environ, {"MODEL_RADAR_DATA_DIR": self.tmp.name}):
            want_status = json.loads(hermes_plugin._json_tool(hermes_plugin._status)({"limit": 2}))
            want_model = json.loads(hermes_plugin._json_tool(hermes_plugin._model)({"query": "a/b"}))
        s = self.ready("--page", str(self.page))
        self.assertEqual(content_of(s.tool("model_radar_status", {"limit": 2})), want_status)
        self.assertEqual(content_of(s.tool("model_radar_model", {"query": "a/b"})), want_model)

    def test_non_ascii_names_and_text_survive_the_round_trip(self):
        data = copy.deepcopy(PAGE_DATA)
        data["tests"][0]["title"] = "meta-models/Müse-Glimmer-日本"
        page = make_page(tempfile.mkdtemp(dir=self.tmp.name), data)
        s = self.ready("--page", str(page))
        got = content_of(s.tool("model_radar_model", {"query": "Müse"}))
        self.assertEqual(got["found"][0]["title"], "meta-models/Müse-Glimmer-日本")


class ArgumentParityTests(ServerCase):
    """Review round 1, item 1: arguments are read the way the plugin reads them, so the two cannot drift."""
    STATUS = [{}, {"limit": None}, {"limit": 0}, {"limit": 1}, {"limit": 3}, {"limit": 20}, {"limit": 99}, {"limit": -3},
              {"limit": "3"}, {"limit": " 4 "}, {"limit": "0x10"}, {"limit": "2.5"}, {"limit": "many"}, {"limit": ""},
              {"limit": 2.0}, {"limit": 2.5}, {"limit": 0.0}, {"limit": float("nan")}, {"limit": float("inf")},
              {"limit": True}, {"limit": False}, {"limit": [1]}, {"limit": []}, {"limit": {"a": 1}},
              {"limit": 1, "colour": "red"}, {"colour": "red"}]
    MODEL = [{}, {"query": None}, {"query": ""}, {"query": "   "}, {"query": 0}, {"query": False}, {"query": 5},
             {"query": True}, {"query": 2.5}, {"query": []}, {"query": ["glimmer"]}, {"query": {"x": 1}},
             {"query": "glimmer"}, {"query": " GLIMMER "}, {"query": "a/b"}, {"query": "e/f"}, {"query": "nomatch"},
             {"query": "glimmer", "limit": "x"}, {"colour": "red"}]

    def plugin_answer(self, name, arguments):
        handler = {"model_radar_status": hermes_plugin._status, "model_radar_model": hermes_plugin._model}[name]
        with mock.patch.dict(os.environ, {"MODEL_RADAR_DATA_DIR": self.tmp.name}):
            return json.loads(hermes_plugin._json_tool(handler)(arguments))

    def test_a_table_of_odd_arguments_gives_the_same_answer_through_the_plugin_and_the_server(self):
        s = self.ready("--page", str(self.page))
        for name, table in (("model_radar_status", self.STATUS), ("model_radar_model", self.MODEL)):
            for arguments in table:
                want = self.plugin_answer(name, arguments)
                got = s.tool(name, arguments)
                self.assertEqual(content_of(got), want, (name, arguments))
                self.assertEqual(bool(got["result"].get("isError", False)), "error" in want, (name, arguments))
        self.assertEqual(s.call("ping")["result"], {})

    def test_the_review_examples_read_as_the_plugin_reads_them(self):
        s = self.ready("--page", str(self.page))
        rows = lambda args: len(content_of(s.tool("model_radar_status", args))["worth_testing"])  # noqa: E731
        self.assertEqual(rows({"limit": "3"}), 3)
        self.assertEqual(rows({"limit": 2.0}), 2)
        self.assertEqual(rows({"limit": True}), 1)
        self.assertEqual(rows({"limit": "many"}), 3)  # unreadable: the default of 5, of which the page has 3
        self.assertEqual(content_of(s.tool("model_radar_model", {"query": 5})), surface.model_detail(self.page, "5"))
        self.assertTrue(content_of(s.tool("model_radar_model", {"query": 5}))["found"])  # it searched for "5"


class DamagedFieldTests(ServerCase):
    """Review round 1, item 2: a readable page the tools cannot use is not 'no page built yet'."""
    DAMAGE = [("tests", "oops"), ("tests", [1, 2]), ("watch", 5), ("watch", "x"), ("slots", "x"), ("slots", 3),
              ("live", 3), ("live", ["a"]), ("health", 7), ("families", "x"), ("families", [5])]

    def damaged(self, key, value):
        data = copy.deepcopy(PAGE_DATA)
        data[key] = value
        return make_page(tempfile.mkdtemp(dir=self.tmp.name), data)

    def test_a_damaged_field_is_a_tool_error_with_the_plugins_wording_not_the_build_instruction(self):
        for key, value in self.DAMAGE:
            page = self.damaged(key, value)
            s = self.ready("--page", str(page))
            for name, args, handler in (("model_radar_status", {}, hermes_plugin._status),
                                        ("model_radar_model", {"query": "glimmer"}, hermes_plugin._model)):
                with mock.patch.dict(os.environ, {"MODEL_RADAR_DATA_DIR": str(page.parent)}):
                    plugin = json.loads(hermes_plugin._json_tool(handler)(args))
                got = s.tool(name, args)
                body = content_of(got)
                if "error" not in plugin:  # this damage does not reach this tool: both answer normally
                    self.assertEqual(body, plugin, (key, value, name))
                    self.assertFalse(got["result"].get("isError", False), (key, value, name))
                    continue
                self.assertTrue(got["result"]["isError"], (key, value, name))
                self.assertTrue(body["error"].startswith("Model Radar could not read its data: "), (key, value, body))
                self.assertNotIn("No Model Radar page", json.dumps(body), (key, value, name))
                self.assertNotIn("daily --publish", json.dumps(body), (key, value, name))
                self.assertEqual(body, plugin, (key, value, name))
            self.assertEqual(s.call("ping")["result"], {})

    def test_the_damage_cases_really_break_a_plugin_tool(self):
        """Control, true before and after the fix: the table is not vacuous."""
        broke = 0
        for key, value in self.DAMAGE:
            page = self.damaged(key, value)
            with mock.patch.dict(os.environ, {"MODEL_RADAR_DATA_DIR": str(page.parent)}):
                answers = [json.loads(hermes_plugin._json_tool(hermes_plugin._status)({})),
                           json.loads(hermes_plugin._json_tool(hermes_plugin._model)({"query": "glimmer"}))]
            broke += any("error" in a for a in answers)
        self.assertGreaterEqual(broke, len(self.DAMAGE) - 2)

    def test_a_whole_page_with_a_damaged_field_still_serves_the_tool_the_damage_does_not_reach(self):
        s = self.ready("--page", str(self.damaged("health", 7)))
        self.assertTrue(content_of(s.tool("model_radar_model", {"query": "glimmer"}))["found"])

    def test_the_build_instruction_stays_for_a_missing_folder_a_bad_data_file_or_no_readable_date(self):
        s = self.ready("--page", str(Path(self.tmp.name) / "missing"))
        self.assertIn("No Model Radar page", content_of(s.tool("model_radar_status", {}))["message"])
        for generated in (None, 5, "", "yesterday"):
            data = copy.deepcopy(PAGE_DATA)
            data["generated_at"] = generated
            page = make_page(tempfile.mkdtemp(dir=self.tmp.name), data)
            s = self.ready("--page", str(page))
            for name, args in (("model_radar_status", {}), ("model_radar_model", {"query": "glimmer"})):
                got = s.tool(name, args)
                self.assertFalse(got["result"].get("isError", False), (generated, name))
                self.assertIn("No Model Radar page", content_of(got)["message"], (generated, name))


class PageResolutionTests(ServerCase):
    """--page, then MODEL_RADAR_DATA_DIR/page, then $RADAR_STATE_DIR/../page (only if it exists)."""

    def make(self, name, glimmer_title):
        root = Path(self.tmp.name) / name
        root.mkdir()
        data = copy.deepcopy(PAGE_DATA)
        data["tests"][0]["title"] = glimmer_title
        make_page(root, data)
        return root

    def titles(self, s):
        return [r["title"] for r in content_of(s.tool("model_radar_model", {"query": "glimmer"}))["found"]]

    def test_the_page_argument_wins_over_both_environment_settings(self):
        arg = self.make("arg", "x/glimmer-from-arg")
        env_root = self.make("env", "x/glimmer-from-env")
        state_root = self.make("state", "x/glimmer-from-state")
        (state_root / "state").mkdir()
        s = self.ready("--page", str(arg / "page"), env={"MODEL_RADAR_DATA_DIR": str(env_root),
                                                         "RADAR_STATE_DIR": str(state_root / "state")})
        self.assertEqual(self.titles(s), ["x/glimmer-from-arg"])

    def test_the_data_dir_setting_wins_over_the_state_dir_setting(self):
        env_root = self.make("env", "x/glimmer-from-env")
        state_root = self.make("state", "x/glimmer-from-state")
        (state_root / "state").mkdir()
        s = self.ready(env={"MODEL_RADAR_DATA_DIR": str(env_root), "RADAR_STATE_DIR": str(state_root / "state")})
        self.assertEqual(self.titles(s), ["x/glimmer-from-env"])

    def test_the_state_dir_setting_finds_the_page_beside_it(self):
        state_root = self.make("state", "x/glimmer-from-state")
        (state_root / "state").mkdir()
        s = self.ready(env={"RADAR_STATE_DIR": str(state_root / "state")})
        self.assertEqual(self.titles(s), ["x/glimmer-from-state"])

    def test_a_data_dir_without_a_page_falls_through_to_the_state_dir_setting(self):
        state_root = self.make("state", "x/glimmer-from-state")
        (state_root / "state").mkdir()
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        s = self.ready(env={"MODEL_RADAR_DATA_DIR": str(empty), "RADAR_STATE_DIR": str(state_root / "state")})
        self.assertEqual(self.titles(s), ["x/glimmer-from-state"])

    def test_with_no_page_anywhere_both_tools_say_so_and_name_the_command_that_builds_one(self):
        s = self.ready()
        for name, args in (("model_radar_status", {}), ("model_radar_model", {"query": "glimmer"})):
            got = s.tool(name, args)
            body = content_of(got)
            self.assertFalse(got["result"].get("isError", False), name)
            self.assertIs(body["ready"], False)
            self.assertIn("No Model Radar page has been built yet", body["message"])
            self.assertIn("python3 -m model_radar", body["message"])
            self.assertIn("daily --publish", body["message"])
        self.assertEqual(s.call("ping")["result"], {})  # still up

    def test_an_explicit_page_that_does_not_exist_gets_the_same_message_not_another_page(self):
        other = self.make("other", "x/glimmer-other")
        s = self.ready("--page", str(Path(self.tmp.name) / "nope"), env={"MODEL_RADAR_DATA_DIR": str(other)})
        self.assertIn("No Model Radar page", content_of(s.tool("model_radar_status", {}))["message"])

    def test_a_page_built_after_the_server_started_is_found_on_the_next_call(self):
        later = Path(self.tmp.name) / "later"
        later.mkdir()
        s = self.ready(env={"MODEL_RADAR_DATA_DIR": str(later)})
        self.assertIs(content_of(s.tool("model_radar_status", {}))["ready"], False)
        make_page(later, PAGE_DATA)
        self.assertTrue(content_of(s.tool("model_radar_status", {}))["ready"])

    def test_a_half_written_or_damaged_page_gets_the_same_plain_message_and_the_server_stays_up(self):
        s = self.ready("--page", str(self.page))
        good = (self.page / "data.js").read_text()
        for broken in (good[: len(good) // 2], "", "window.RADAR = {};", "window.RADAR = [1, 2];", "no equals sign",
                       "window.RADAR = {\"generated_at\": \"not a date\"};", "\x00\xff garbage",
                       "window.RADAR = " + "[" * 100000):
            (self.page / "data.js").write_text(broken)
            for name, args in (("model_radar_status", {}), ("model_radar_model", {"query": "glimmer"})):
                got = s.tool(name, args)
                self.assertFalse(got["result"].get("isError", False), (name, broken[:20]))
                self.assertIn("No Model Radar page", content_of(got).get("message", ""), (name, broken[:20]))
        (self.page / "data.js").write_text(good)
        self.assertTrue(content_of(s.tool("model_radar_status", {}))["ready"])  # recovers once the page is whole
        (self.page / "data.js").write_bytes(b"window.RADAR = {\xff\xfe};")  # not even text
        self.assertIn("No Model Radar page", content_of(s.tool("model_radar_status", {}))["message"])
        self.assertEqual(s.call("ping")["result"], {})


class RobustnessTests(ServerCase):
    def test_bad_json_is_a_parse_error_and_the_server_keeps_running(self):
        s = self.ready("--page", str(self.page))
        for junk in (b"{not json\n", b'{"jsonrpc": "2.0", "id": 1, "method": \n', b"\xff\xfe\xfd\n"):
            s.send_raw(junk)
            got = s.reply()
            self.assertEqual(got["error"]["code"], -32700, junk)
            self.assertIsNone(got["id"])
        self.assertEqual(s.call("ping")["result"], {})

    def test_a_request_that_is_not_a_request_is_an_invalid_request_error(self):
        s = self.ready("--page", str(self.page))
        for bad in ([], [{"jsonrpc": "2.0", "id": 1, "method": "ping"}], 5, "ping", None,
                    {"id": 1, "method": "ping"}, {"jsonrpc": "1.0", "id": 1, "method": "ping"},
                    {"jsonrpc": "2.0", "id": 1}, {"jsonrpc": "2.0", "id": 1, "method": 7}):
            s.send(bad)
            got = s.reply()
            self.assertEqual(got["error"]["code"], -32600, bad)
        self.assertEqual(s.call("ping")["result"], {})

    def test_an_unknown_method_is_method_not_found_with_the_requests_id(self):
        s = self.ready("--page", str(self.page))
        got = s.call("resources/list")
        self.assertEqual(got["error"]["code"], -32601)
        self.assertIn("resources/list", got["error"]["message"])
        self.assertEqual(s.call("ping")["result"], {})

    def test_unknown_notifications_get_no_reply(self):
        s = self.ready("--page", str(self.page))
        s.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
        s.send({"jsonrpc": "2.0", "method": "something/else"})
        self.assertEqual(s.call("ping")["result"], {})  # the next line back is ping's own

    def test_blank_lines_are_ignored(self):
        s = self.ready("--page", str(self.page))
        s.send_raw(b"\n\n   \r\n")
        self.assertEqual(s.call("ping")["result"], {})

    def test_crlf_line_endings_are_accepted(self):
        s = self.ready("--page", str(self.page))
        s.send_raw(b'{"jsonrpc": "2.0", "id": 7, "method": "ping"}\r\n')
        self.assertEqual(s.reply()["id"], 7)

    def test_an_unknown_tool_is_a_tool_error_not_a_crash(self):
        s = self.ready("--page", str(self.page))
        got = s.tool("model_radar_nope", {})
        self.assertTrue(got["result"]["isError"])
        self.assertIn("model_radar_nope", got["result"]["content"][0]["text"])
        self.assertEqual(s.call("ping")["result"], {})

    def test_arguments_that_are_not_an_object_are_tool_errors_not_crashes(self):
        """Odd values inside the object follow the plugin (ArgumentParityTests); a non-object is no call at all."""
        s = self.ready("--page", str(self.page))
        for name, arguments in (("model_radar_status", "limit=2"), ("model_radar_model", ["glimmer"]),
                                ("model_radar_model", 5), ("model_radar_status", [])):
            got = s.tool(name, arguments)
            self.assertTrue(got["result"]["isError"], (name, arguments))
            self.assertTrue(got["result"]["content"][0]["text"].strip(), (name, arguments))
        self.assertEqual(s.call("ping")["result"], {})

    def test_malformed_tools_call_parameters_are_invalid_params(self):
        s = self.ready("--page", str(self.page))
        for params in ({}, {"arguments": {}}, {"name": 5}, {"name": None}, [], "model_radar_status"):
            got = s.call("tools/call", params)
            self.assertEqual(got["error"]["code"], -32602, params)
        self.assertEqual(s.call("tools/call")["error"]["code"], -32602)  # no params at all
        self.assertEqual(s.call("ping")["result"], {})

    def test_unknown_extra_arguments_are_ignored_like_the_plugin_ignores_them(self):
        s = self.ready("--page", str(self.page))
        self.assertEqual(content_of(s.tool("model_radar_status", {"limit": 1, "colour": "red"}))["counts"]["worth_testing"], 3)


class LifecycleTests(ServerCase):
    def test_stdout_carries_protocol_messages_and_nothing_else_and_closing_stdin_exits_zero(self):
        s = self.ready("--page", str(self.page))
        s.call("tools/list")
        s.tool("model_radar_status", {})
        s.tool("model_radar_model", {"query": "glimmer"})
        s.send_raw(b"not json\n")
        s.reply()
        s.call("nope/nope")
        code, stderr = s.finish()
        self.assertEqual(code, 0)
        self.assertEqual(len(s.seen), 6)
        for line in s.seen:
            message = json.loads(line)  # every stdout line is JSON ...
            self.assertEqual(message["jsonrpc"], "2.0", line)  # ... and a JSON-RPC message
            self.assertTrue("result" in message or "error" in message, line)
        self.assertTrue(stderr.strip(), "the server says what it is doing on stderr, not stdout")

    def test_end_of_input_with_no_messages_exits_zero_with_empty_stdout(self):
        s = self.session("--page", str(self.page))
        code, stderr = s.finish()
        self.assertEqual((code, s.seen), (0, []))

    def test_a_last_line_with_no_newline_is_still_answered(self):
        s = self.session("--page", str(self.page))
        s.send_raw(b'{"jsonrpc": "2.0", "id": 3, "method": "ping"}')
        s.proc.stdin.close()
        self.assertEqual(s.reply()["id"], 3)
        self.assertEqual(s.proc.wait(timeout=TIMEOUT), 0)

    def test_a_bad_command_line_exits_two_with_nothing_on_stdout(self):
        done = subprocess.run([sys.executable, "-m", "model_radar.mcp_server", "--nope"], capture_output=True,
                              env={"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(SRC)}, timeout=TIMEOUT,
                              cwd=self.tmp.name)
        self.assertEqual(done.returncode, 2)
        self.assertEqual(done.stdout, b"")
        self.assertIn(b"--page", done.stderr)

    def test_a_large_request_line_is_handled(self):
        s = self.ready("--page", str(self.page))
        got = s.tool("model_radar_model", {"query": "q" * 200000})
        self.assertIn("No model matching", content_of(got)["message"])


class NoHermesNoNetworkNoWritesTests(ServerCase):
    BLOCK = ("hermes_constants", "plugins", "agent", "hermes_cli", "hermes_state", "gateway", "run_agent", "tools")

    def test_the_server_runs_with_every_hermes_module_blocked_from_importing(self):
        boot = (
            "import sys, runpy\n"
            f"BLOCKED = {self.BLOCK!r}\n"
            "class Block:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name.split('.')[0] in BLOCKED:\n"
            "            raise ImportError('blocked in this test: ' + name)\n"
            "sys.meta_path.insert(0, Block())\n"
            "sys.argv = ['mcp_server'] + sys.argv[1:]\n"
            "runpy.run_module('model_radar.mcp_server', run_name='__main__')\n")
        s = self.ready(argv=[sys.executable, "-c", boot, "--page", str(self.page)])
        self.assertEqual(content_of(s.tool("model_radar_status", {})), surface.summary(self.page))
        self.assertEqual(content_of(s.tool("model_radar_model", {"query": "glimmer"})),
                         surface.model_detail(self.page, "glimmer"))
        code, _ = s.finish()
        self.assertEqual(code, 0)

    def test_importing_the_module_pulls_in_no_hermes_module(self):
        probe = ("import sys; import model_radar.mcp_server; "
                 f"bad = sorted(m for m in sys.modules if m.split('.')[0] in {self.BLOCK!r}); print(bad)")
        done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=TIMEOUT,
                              env={"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(SRC)}, cwd=self.tmp.name)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "[]"), done.stderr)

    def test_the_module_imports_only_the_standard_library_and_this_package(self):
        tree = ast.parse((SRC / "model_radar" / "mcp_server.py").read_text())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names.add(node.module.split(".")[0])
        self.assertTrue(names <= set(sys.stdlib_module_names) | {"model_radar"}, sorted(names))
        for forbidden in ("socket", "ssl", "urllib", "http", "subprocess", "shutil", "tempfile", "requests",
                          "ftplib", "smtplib", "multiprocessing", "ctypes"):
            self.assertNotIn(forbidden, names)

    def test_no_network_no_file_writes_and_no_child_processes_while_serving(self):
        """The offline guard: every way out of the process raises while a full session runs in-process."""
        from model_radar import mcp_server
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "model_radar_status"}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "model_radar_model", "arguments": {"query": "glimmer"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
             "params": {"name": "model_radar_model", "arguments": {"query": ""}}},
        ]
        stdin = io.BytesIO(b"".join(json.dumps(r).encode() + b"\n" for r in requests) + b"junk\n")
        stdout = io.BytesIO()
        tripped = []

        def trip(what):
            def inner(*args, **kwargs):
                tripped.append(what)
                raise AssertionError(f"the read-only server reached for {what}")
            return inner

        real_open, real_os_open = builtins.open, os.open

        def guarded_open(file, mode="r", *args, **kwargs):
            if not isinstance(file, int) and set(mode) & set("wax+"):
                tripped.append(f"open({file!r}, {mode!r})")
                raise AssertionError(f"the read-only server opened {file!r} for writing")
            return real_open(file, mode, *args, **kwargs)

        def guarded_os_open(path, flags, *args, **kwargs):
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC):
                tripped.append(f"os.open({path!r})")
                raise AssertionError(f"the read-only server opened {path!r} for writing")
            return real_os_open(path, flags, *args, **kwargs)

        with mock.patch.object(socket.socket, "connect", trip("socket.connect")), \
                mock.patch.object(socket.socket, "connect_ex", trip("socket.connect_ex")), \
                mock.patch.object(socket, "create_connection", trip("socket.create_connection")), \
                mock.patch.object(socket, "getaddrinfo", trip("socket.getaddrinfo")), \
                mock.patch.object(subprocess, "Popen", trip("subprocess.Popen")), \
                mock.patch.object(os, "system", trip("os.system")), \
                mock.patch.object(os, "mkdir", trip("os.mkdir")), \
                mock.patch.object(os, "remove", trip("os.remove")), \
                mock.patch.object(os, "unlink", trip("os.unlink")), \
                mock.patch.object(os, "rename", trip("os.rename")), \
                mock.patch.object(os, "replace", trip("os.replace")), \
                mock.patch.object(os, "rmdir", trip("os.rmdir")), \
                mock.patch.object(os, "open", guarded_os_open), \
                mock.patch.object(builtins, "open", guarded_open), \
                mock.patch.object(io, "open", guarded_open):
            code = mcp_server.serve(stdin, stdout, page=str(self.page), environ={})
        self.assertEqual((code, tripped), (0, []))
        replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([r.get("id") for r in replies], [1, 2, 3, 4, 5, None])
        self.assertEqual(replies[-1]["error"]["code"], -32700)  # the trailing junk line

    def test_serving_leaves_the_page_folder_exactly_as_it_was(self):
        def snapshot():
            return {str(p.relative_to(self.tmp.name)): (p.stat().st_mtime_ns, p.stat().st_size)
                    for p in Path(self.tmp.name).rglob("*") if p.is_file()}
        before = snapshot()
        s = self.ready("--page", str(self.page))
        s.tool("model_radar_status", {})
        s.tool("model_radar_model", {"query": "glimmer"})
        s.finish()
        self.assertEqual(snapshot(), before)
        self.assertEqual(sorted(Path(s.home).iterdir()), [], "nothing was written to the server's own HOME either")


def readme_section():
    text = (ROOT / "README.md").read_text()
    match = re.search(r"^## Use it without Hermes\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return match.group(1) if match else ""


class ReadmeTests(unittest.TestCase):
    def test_the_section_exists_and_covers_every_required_topic(self):
        section = readme_section()
        self.assertTrue(section, "README.md needs a '## Use it without Hermes' section")
        for needle in ("python3 -m model_radar", "run", "daily --publish", "RADAR_STATE_DIR", "cron", "systemd",
                       "settings.json", "machines", "boxes", "sources", "RADAR_X_ROWS", "x_rows_path", "created_at",
                       "author", "links", "Hermes-only", "python3 -m model_radar.mcp_server", "MODEL_RADAR_DATA_DIR",
                       "--page", "Claude Code", "Codex", "mcpServers", "[mcp_servers"):
            self.assertIn(needle, section, needle)

    def test_the_section_names_no_real_host_user_or_home_path(self):
        section = readme_section()
        self.assertTrue(section, "README.md needs a '## Use it without Hermes' section")
        for private in ("/home/", "ts.net", "kensei", "sahil", "Sahil", "100.", "spark-", "~/.hermes", "/Users/"):
            self.assertNotIn(private, section, private)

    def test_the_x_row_example_is_a_row_the_collector_really_reads(self):
        rows = [json.loads(line) for line in readme_section().splitlines() if line.strip().startswith('{"id"')]
        self.assertTrue(rows, "the README shows an example row")
        for row in rows:
            for field in ("id", "url", "created_at", "author", "text"):
                self.assertIn(field, row)
        found = collectors.x_rows_items(rows, [])
        self.assertTrue(found and found[0]["key"].startswith("hf:"), found)

    @staticmethod
    def blocks(language):
        return re.findall(rf"^```{language}\n(.*?)^```", readme_section(), re.M | re.S)

    def test_the_settings_example_is_valid_settings(self):
        """The example is a settings.json the radar itself accepts (loaded over the defaults, then validated)."""
        from model_radar import settings
        from model_radar.config import load_config
        found = [b for b in self.blocks("json") if '"boxes"' in b]
        self.assertEqual(len(found), 1, "one settings.json example")
        conf = load_config()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            path.write_text(found[0])
            loaded = settings.load(path, conf)
        self.assertEqual(settings.validate(loaded, conf), [])
        self.assertIn("desk", loaded["machines"])

    def test_the_claude_code_snippet_is_a_valid_mcp_json_entry_for_this_server(self):
        found = [json.loads(b) for b in self.blocks("json") if '"mcpServers"' in b]
        self.assertEqual(len(found), 1, "one Claude Code .mcp.json example")
        entry = found[0]["mcpServers"]["model-radar"]
        self.assertEqual(entry["command"], "python3")
        self.assertEqual(entry["args"][:2], ["-m", "model_radar.mcp_server"])
        self.assertIn("--page", entry["args"])
        self.assertIn("PYTHONPATH", entry["env"])

    def test_the_codex_snippet_is_valid_toml_for_this_server(self):
        import tomllib
        found = [tomllib.loads(b) for b in self.blocks("toml")]
        self.assertEqual(len(found), 1, "one Codex config.toml example")
        entry = found[0]["mcp_servers"]["model-radar"]
        self.assertEqual(entry["command"], "python3")
        self.assertEqual(entry["args"][:2], ["-m", "model_radar.mcp_server"])
        self.assertIn("PYTHONPATH", entry["env"])

    def test_the_scheduling_examples_are_there(self):
        section = readme_section()
        self.assertEqual(len(self.blocks("ini")), 2, "a systemd service and its timer")
        self.assertRegex(section, r"(?m)^\d+ \d+ \* \* \* .*daily --publish")  # the cron line
        self.assertIn("OnCalendar=", section)
        self.assertIn("ExecStart=", section)

    def test_every_radar_command_the_section_shows_exists(self):
        from model_radar import cli
        shown = set(re.findall(r"python3 -m model_radar (?:--state \S+ )?([a-z-]+)", readme_section()))
        self.assertTrue({"run", "daily"} <= shown, shown)
        for command in shown:
            with self.assertRaises(SystemExit) as caught, mock.patch("sys.stderr", io.StringIO()), \
                    mock.patch("sys.stdout", io.StringIO()):
                cli.main([command, "--help"])
            self.assertEqual(caught.exception.code, 0, command)


if __name__ == "__main__":
    unittest.main()
