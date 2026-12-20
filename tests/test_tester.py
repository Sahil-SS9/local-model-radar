"""The real test engine (E10 P4): picks and downloads the file that fits, starts the test server from the user's launch
command for one test and stops it after, checks the machine's own serving server is idle, measures speed and the
short quality set. Here everything outside is faked; audit/testing/e2e_check.py runs it for real on the CPU."""
import json
import tempfile
import unittest
from pathlib import Path

from model_radar import tester as te
from model_radar.testing import EngineError


def siblings(*names_sizes):
    return {"siblings": [{"rfilename": n, "size": s} for n, s in names_sizes]}


class Http:
    """Answers per (method, url-substring): bytes or a dict/list (as JSON), or an int status code. Records calls.
    With a sink (downloads), the body is handed over in two chunks, as a real stream would."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, method, url, body=None, headers=None, timeout=30, sink=None):
        self.calls.append((method, url, body, headers or {}))
        for (m, part), answer in self.routes.items():
            if m == method and part in url:
                answer = answer(url, body, headers or {}) if callable(answer) else answer
                if isinstance(answer, int):
                    return answer, b""
                data = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
                if sink is None:
                    return 200, data
                half = len(data) // 2
                for piece in (data[:half], data[half:]):
                    if piece:
                        sink(piece)
                return (206 if (headers or {}).get("Range") else 200), b""
        raise AssertionError(f"unexpected {method} {url}")


class FakeProc:
    def __init__(self, exits_with=None):
        self.returncode, self.terminated, self.killed, self.exits_with = None, False, False, exits_with

    def poll(self):
        if self.exits_with is not None:
            self.returncode = self.exits_with
        return self.returncode

    def terminate(self):
        self.terminated, self.returncode = True, -15

    def kill(self):
        self.killed, self.returncode = True, -9

    def wait(self, timeout=None):
        return self.returncode


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dl = Path(self.tmp.name) / "downloads"
        self.started = []
        self.proc = FakeProc()

    def tearDown(self):
        self.tmp.cleanup()

    def engine(self, routes, **kw):
        self.http = Http(routes)

        def popen(argv, **kwargs):
            self.started.append((argv, kwargs))
            return self.proc
        opts = dict(test_url="http://127.0.0.1:18892/v1/models", live_url="http://127.0.0.1:18891/v1/models",
                    launch="env CUDA_VISIBLE_DEVICES= llama-server -m {model} --port {port} -ngl 0",
                    downloads=str(self.dl), http=self.http, popen=popen, sleep=lambda s: None, free_bytes=10**12,
                    load_timeout=5, clock=iter(range(0, 10**6)).__next__)
        opts.update(kw)
        return te.LaunchEngine(**opts)


class FileChoiceTests(unittest.TestCase):
    def test_the_file_for_the_variant_is_chosen_exactly(self):
        files = siblings(("m.Q2_K.gguf", 10), ("m.Q2_K_S.gguf", 9), ("m.Q4_K_M.gguf", 20), ("m-UD-Q4_K_M.gguf", 21),
                         ("mmproj-m-Q4_K_M.gguf", 3), ("README.md", 1))
        self.assertEqual(te.choose_files(files, "Q2_K"), [("m.Q2_K.gguf", 10)])
        self.assertEqual(te.choose_files(files, "Q4_K_M"), [("m.Q4_K_M.gguf", 20)])
        self.assertEqual(te.choose_files(files, "UD-Q4_K_M"), [("m-UD-Q4_K_M.gguf", 21)])

    def test_split_files_are_taken_together_in_order(self):
        files = siblings(("UD-Q4_K_M/M-UD-Q4_K_M-00002-of-00002.gguf", 5), ("UD-Q4_K_M/M-UD-Q4_K_M-00001-of-00002.gguf", 7),
                         ("M-Q8_0.gguf", 30))
        self.assertEqual(te.choose_files(files, "UD-Q4_K_M"),
                         [("UD-Q4_K_M/M-UD-Q4_K_M-00001-of-00002.gguf", 7), ("UD-Q4_K_M/M-UD-Q4_K_M-00002-of-00002.gguf", 5)])

    def test_no_match_or_several_unrelated_matches_is_an_error(self):
        with self.assertRaises(EngineError):
            te.choose_files(siblings(("m.Q8_0.gguf", 1)), "Q4_K_M")
        with self.assertRaises(EngineError):
            te.choose_files(siblings(("a.Q4_K_M.gguf", 1), ("b.Q4_K_M.gguf", 1)), "Q4_K_M")


class IdleTests(Base):
    def test_llama_cpp_and_vllm_metrics_say_whether_the_machine_is_serving(self):
        e = self.engine({("GET", ":18891/metrics"): b"# HELP x\nllamacpp:requests_processing 0\nllamacpp:requests_deferred 0\n"})
        self.assertEqual(e.idle("cpu"), (True, ""))
        e = self.engine({("GET", ":18891/metrics"): b"vllm:num_requests_running{model_name=\"m\"} 2.0\n"})
        ok, why = e.idle("cpu")
        self.assertFalse(ok)
        self.assertIn("serving 2", why)

    def test_slots_are_used_when_there_are_no_metrics(self):
        e = self.engine({("GET", ":18891/metrics"): 404, ("GET", ":18891/slots"): [{"id": 0, "is_processing": True}]})
        self.assertFalse(e.idle("cpu")[0])
        e = self.engine({("GET", ":18891/metrics"): 404, ("GET", ":18891/slots"): [{"id": 0, "is_processing": False}]})
        self.assertTrue(e.idle("cpu")[0])

    def test_a_server_that_cannot_say_counts_as_busy(self):
        e = self.engine({("GET", ":18891/metrics"): 404, ("GET", ":18891/slots"): 501})
        ok, why = e.idle("cpu")
        self.assertFalse(ok)
        self.assertIn("cannot tell", why)


class DownloadTests(Base):
    def routes(self, body=b"x" * 100):
        def file(url, body_, headers):
            start = int(headers.get("Range", "bytes=0-")[6:-1] or 0)
            return body[start:]
        return {("GET", "/api/models/org/M-GGUF"): siblings(("M.Q2_K.gguf", len(body))),
                ("GET", "/resolve/main/M.Q2_K.gguf"): file}

    def cur(self):
        return {"key": "hf:org/M-GGUF", "repo": "org/M-GGUF", "variant": "Q2_K"}

    def test_a_file_without_a_usable_size_is_refused_with_a_clear_error(self):
        """R2-P2-8: size 0 or missing failed with "int() argument must be..." instead of a clear error."""
        for sib in (siblings(("M.Q2_K.gguf", 0)), siblings(("M.Q2_K.gguf", None))):
            with self.assertRaises(EngineError) as caught:
                te.choose_files(sib, "Q2_K", "org/M-GGUF")
            self.assertIn("no usable size", str(caught.exception))
            self.assertIn("org/M-GGUF", str(caught.exception))

    def test_the_file_is_downloaded_into_its_own_folder(self):
        got = self.engine(self.routes()).download(self.cur(), should_stop=lambda: False)
        path = self.dl / "org__M-GGUF" / "M.Q2_K.gguf"
        self.assertEqual(path.read_bytes(), b"x" * 100)
        self.assertEqual(got, {"path": str(self.dl / "org__M-GGUF"), "files": ["M.Q2_K.gguf"], "bytes": 100})

    def test_a_half_finished_download_resumes_where_it_stopped(self):
        folder = self.dl / "org__M-GGUF"
        folder.mkdir(parents=True)
        (folder / "M.Q2_K.gguf.part").write_bytes(b"x" * 40)
        self.engine(self.routes()).download(self.cur(), should_stop=lambda: False)
        ranges = [c[3].get("Range") for c in self.http.calls if "resolve" in c[1]]
        self.assertEqual(ranges, ["bytes=40-"])
        self.assertEqual((folder / "M.Q2_K.gguf").stat().st_size, 100)

    def test_not_enough_disk_stops_before_downloading(self):
        with self.assertRaises(EngineError) as caught:
            self.engine(self.routes(), free_bytes=50).download(self.cur(), should_stop=lambda: False)
        self.assertIn("disk", str(caught.exception))
        self.assertFalse([c for c in self.http.calls if "resolve" in c[1]])

    def test_stop_now_drops_the_partial_download(self):
        got = self.engine(self.routes()).download(self.cur(), should_stop=lambda: True)
        self.assertIsNone(got)
        self.assertEqual(list((self.dl / "org__M-GGUF").glob("*")), [])

    def test_a_short_file_is_an_error(self):
        routes = self.routes()
        routes[("GET", "/resolve/main/M.Q2_K.gguf")] = b"x" * 10
        with self.assertRaises(EngineError):
            self.engine(routes).download(self.cur(), should_stop=lambda: False)

    def test_delete_removes_only_its_own_files(self):
        e = self.engine(self.routes())
        got = e.download(self.cur(), should_stop=lambda: False)
        outside = Path(self.tmp.name) / "keep.gguf"
        outside.write_text("x")
        e.delete({"path": str(Path(self.tmp.name)), "files": ["keep.gguf"]})  # not under the downloads folder
        self.assertTrue(outside.exists())
        e.delete(got)
        self.assertFalse((self.dl / "org__M-GGUF").exists())


class ServeTests(Base):
    def cur(self):
        (self.dl / "org__M-GGUF").mkdir(parents=True)
        (self.dl / "org__M-GGUF" / "M.Q2_K.gguf").write_bytes(b"x")
        return {"key": "hf:org/M-GGUF", "repo": "org/M-GGUF", "variant": "Q2_K", "served": "M.Q2_K"}

    def test_the_launch_command_is_run_without_a_shell_and_waits_until_the_server_answers(self):
        polls = iter([503, 503, {"data": [{"id": "M.Q2_K"}]}])
        e = self.engine({("GET", ":18892/v1/models"): lambda *a: next(polls)})
        cur = self.cur()
        got = e.load(cur)
        self.assertEqual(got, "M.Q2_K")
        argv, kwargs = self.started[0]
        self.assertEqual(argv[:3], ["env", "CUDA_VISIBLE_DEVICES=", "llama-server"])
        self.assertIn(str(self.dl / "org__M-GGUF" / "M.Q2_K.gguf"), argv)
        self.assertIn("18892", argv)
        self.assertFalse(kwargs.get("shell"))

    def test_a_server_that_dies_while_starting_is_an_error_with_its_last_words(self):
        self.proc = FakeProc(exits_with=1)
        e = self.engine({("GET", ":18892/v1/models"): 503})
        with self.assertRaises(EngineError) as caught:
            e.load(self.cur())
        self.assertIn("stopped while starting", str(caught.exception))

    def test_a_server_that_never_answers_is_stopped_and_an_error(self):
        e = self.engine({("GET", ":18892/v1/models"): 503}, load_timeout=3)
        with self.assertRaises(EngineError):
            e.load(self.cur())
        self.assertTrue(self.proc.terminated)

    def test_speed_is_the_median_of_three_runs_from_the_servers_own_timings(self):
        speeds = iter([40.0, 55.0, 50.0])
        e = self.engine({("POST", ":18892/v1/chat/completions"): lambda *a: {
            "choices": [{"message": {"content": "waves"}}], "usage": {"completion_tokens": 128},
            "timings": {"predicted_per_second": next(speeds)}}})
        self.assertEqual(e.speed(self.cur())["tokens_per_second"], 50.0)

    def test_the_quality_set_is_graded_strictly(self):
        answers = {"17 multiplied by 23": "391", "backwards": "<think>m-o-d-e-l</think>ledom", "9.11 or 9.9": "9.11",
                   "JSON object": '{"ok": true}', "READY": "Ready"}

        def reply(url, body, headers):
            text = body["messages"][-1]["content"]
            return {"choices": [{"message": {"content": next(v for k, v in answers.items() if k in text)}}]}
        e = self.engine({("POST", ":18892/v1/chat/completions"): reply})
        got = e.quality(self.cur(), full=False)
        self.assertEqual((got["passed"], got["total"]), (3, 5))  # wrong number; wrong capitals
        self.assertEqual({i["id"]: i["ok"] for i in got["items"]},
                         {"arithmetic": True, "reverse": True, "compare": False, "json": True, "instruction": False})
        self.assertEqual(len(te.QUALITY_FULL), 15)

    def test_release_stops_the_test_server_and_is_safe_to_repeat(self):
        polls = iter([{"data": [{"id": "M.Q2_K"}]}])
        e = self.engine({("GET", ":18892/v1/models"): lambda *a: next(polls)})
        cur = self.cur()
        e.load(cur)
        e.release(cur)
        e.release(cur)
        self.assertTrue(self.proc.terminated)

    def test_requests_go_only_to_the_test_server_the_serving_server_and_hugging_face(self):
        with self.assertRaises(EngineError):
            self.engine({})._http("GET", "http://elsewhere.example/v1/models")


if __name__ == "__main__":
    unittest.main()
