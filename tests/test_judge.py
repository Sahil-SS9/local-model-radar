import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from model_radar import judge, net
from model_radar.net import FetchError
from model_radar.scores import Scoreboard
from tests.helpers import FakeFetch

NOW_TS = 1_797_000_000.0


def rec(source, sub, purpose, name, value, lower=False):
    return {"source": source, "sub": sub, "purpose": purpose, "name": name, "value": value, "lower_better": lower}


class ContextTests(unittest.TestCase):
    """Sahil 18/12 (d): "speed/quality and context size don't seem to be prominently judged"."""

    def test_max_context_reads_text_config_and_rope_scaling(self):
        self.assertEqual(judge.max_context({"text_config": {"max_position_embeddings": 1_048_576}}), 1_048_576)
        self.assertEqual(judge.max_context({"max_position_embeddings": 32768,
                                            "rope_scaling": {"type": "yarn", "factor": 4.0,
                                                             "original_max_position_embeddings": 32768}}), 131072)
        self.assertEqual(judge.max_context({"max_sequence_length": 8192}), 8192)
        self.assertIsNone(judge.max_context({"hidden_size": 2048}))

    def test_model_info_reads_size_and_context_once_and_caches(self):
        fetch = FakeFetch({"/api/models/Qwen/Qwen4-35B-A3B": {"safetensors": {"total": 56_823_261_843}}},
                          {"Qwen/Qwen4-35B-A3B/raw/main/config.json":
                               '{"text_config": {"max_position_embeddings": 1048576}}'})
        cache = {}
        info = judge.model_info(fetch, "Qwen/Qwen4-35B-A3B", cache, NOW_TS)
        self.assertEqual((info["params"], info["max_context"]), (56_823_261_843, 1_048_576))
        calls = len(fetch.calls)
        judge.model_info(fetch, "Qwen/Qwen4-35B-A3B", cache, NOW_TS + 60)
        self.assertEqual(len(fetch.calls), calls)


class LiveCheckTests(unittest.TestCase):
    def test_what_the_servers_say_is_compared_with_the_machine_list(self):
        """18/12: the gateway routes aux to one model while the machine list names another."""
        models = {"data": [{"id": "active:main", "metadata": {"backing_model": "example-27b-27b-v2-q3km"}},
                           {"id": "active:aux", "metadata": {"backing_model": "example-27b-27b-v2-q3km"}}]}
        fetch = FakeFetch({"127.0.0.1:8091/v1/models": models})
        slots = [{"id": "rig-main", "label": "Rig main", "incumbent": "Example-27B v2 Q3_K_M",
                  "live": {"url": "http://127.0.0.1:8091/v1/models", "id": "active:main"}},
                 {"id": "rig-aux", "label": "Rig aux", "incumbent": "Aux example model Nano (other-36b-opus quant)",
                  "live": {"url": "http://127.0.0.1:8091/v1/models", "id": "active:aux"}},
                 {"id": "deep", "label": "Deep", "incumbent": "GLM-5.3-Flash",
                  "live": {"url": "http://127.0.0.1:8094:8888/v1/models"}}]
        rows = {r["slot"]: r for r in judge.live_check(fetch, slots)}
        self.assertEqual((rows["rig-main"]["serving"], rows["rig-main"]["match"]), ("example-27b-27b-v2-q3km", True))
        self.assertEqual((rows["rig-aux"]["serving"], rows["rig-aux"]["match"]), ("example-27b-27b-v2-q3km", False))
        self.assertEqual(rows["deep"]["status"], "no answer")


class AdapterAndNearMissTests(unittest.TestCase):
    def test_an_adapter_is_recorded_with_its_base_and_skips_the_config(self):
        """Live run 15: fal/FLUX.2-dev-Turbo is a 5.5 GB LoRA on the 32B FLUX.2 dev, not a 5.5 GB model."""
        fetch = FakeFetch({"/api/models/fal/FLUX.2-dev-Turbo": {"tags": ["lora", "base_model:adapter:black-forest-labs/FLUX.2-dev"]},
                           "/api/models/fal/FLUX.2-dev-Turbo/tree/main": [{"type": "file", "path": "lora.safetensors", "size": 5_500_000_000}]})
        info = judge.model_info(fetch, "fal/FLUX.2-dev-Turbo", {}, NOW_TS, with_files=True)
        self.assertEqual(info["adapter_of"], "black-forest-labs/FLUX.2-dev")
        self.assertFalse(any("config.json" in c for c in fetch.calls))  # media repos have none: no failed reads

    def test_better_models_that_do_not_fit_are_listed_as_near_misses(self):
        recs = [rec("artificial-analysis", "text-to-speech", "tts", n, v) for n, v in
                (("Kokoro 82M v1.0", 1060), ("Breeze TTS 2", 1232), ("Turbo Adapter", 1300), ("Small TTS", 900))]
        board = Scoreboard(recs)
        slot = {"id": "tts", "budget_gb": 6, "purposes": {"tts": 1.0}, "benchmark_family": "Kokoro 82M v1.0"}
        open_map = {"kokoro-82m-v1-0": {"repo": "hexgrad/Kokoro-82M"}, "breeze-tts-2": {"repo": "BreezeBlue/Breeze-TTS-2"},
                    "turbo-adapter": {"repo": "x/turbo"}, "small-tts": {"repo": "x/small"}}
        info = {"BreezeBlue/Breeze-TTS-2": {"params": 3_466_363_713, "variants": [{"label": "safetensors", "gb": 7.6}]},
                "x/turbo": {"params": None, "adapter_of": "x/base", "variants": [{"label": "safetensors", "gb": 1.0}]},
                "x/small": {"params": 500_000_000}}
        row = judge.media_rows(board, slot, open_map, info)[0]
        self.assertEqual([o["family"] for o in row["options"]], ["kokoro-82m-v1-0", "small-tts"])
        near = {n["family"]: n["why"] for n in row["near"]}
        self.assertEqual(near["breeze-tts-2"], "too big: 6.9 GB at 16-bit; would need 8-bit (3.5 GB), not published")
        self.assertEqual(near["turbo-adapter"], "an add-on to x/base: needs that model as well")
        self.assertNotIn("small-tts", near)


class LocalFetchTests(unittest.TestCase):
    def test_live_checks_use_the_local_reader_when_there_is_one(self):
        class Local(FakeFetch):
            def get_local_json(self, url):
                self.calls.append("local:" + url)
                return {"data": [{"id": "active:main", "metadata": {"backing_model": "example-27b-27b-v2-q3km"}}]}
        fetch = Local({})
        rows = judge.live_check(fetch, [{"id": "rig-main", "incumbent": "Example-27B v2",
                                         "live": {"url": "http://127.0.0.1:8091/v1/models", "id": "active:main"}}])
        self.assertEqual((rows[0]["status"], rows[0]["match"]), ("ok", True))
        self.assertEqual(fetch.calls, ["local:http://127.0.0.1:8091/v1/models"])

    def test_the_fetcher_reads_plain_http_only_from_our_own_servers(self):
        from model_radar.net import FetchError, Fetcher
        f = Fetcher(opener=lambda req, timeout: (_ for _ in ()).throw(AssertionError("no network in tests")))
        with self.assertRaises(FetchError):
            f.get_local_json("http://example.com/v1/models")
        with self.assertRaises(FetchError):
            f.get_json("http://127.0.0.1:8091/v1/models")  # the general reader stays https-only


class MediaSlotTests(unittest.TestCase):
    def board(self):
        recs = [rec("artificial-analysis", "text-to-speech", "tts", n, v) for n, v in
                (("Kokoro 82M v1.0", 1060), ("Maya1", 1047), ("Qwen-Audio-3.1-TTS-Plus", 1360), ("Chatterbox Big", 1110),
                 ("Mystery TTS", 1200))]
        recs += [rec("artificial-analysis", "text-to-image", "image", n, v) for n, v in
                 (("Qwen-Image-2.1", 1045), ("FLUX.2 [klein] 9B", 1009), ("GPT Image 2.6 Sunburst", 1266))]
        return Scoreboard(recs)

    def test_a_media_machine_is_judged_per_purpose_against_open_models_that_fit(self):
        slot = {"id": "tts", "box": "rig_single", "budget_gb": 6, "purposes": {"tts": 1.0},
                "benchmark_family": "Kokoro 82M v1.0"}
        open_map = {"maya1": {"repo": "maya-research/maya1"}, "kokoro-82m-v1-0": {"repo": "hexgrad/Kokoro-82M"},
                    "chatterbox-big": {"repo": "x/chatterbox-big"}}
        open_map["mystery-tts"] = {"repo": "x/mystery"}
        info = {"maya-research/maya1": {"params": 3_300_000_000}, "hexgrad/Kokoro-82M": {"params": 82_000_000},
                "x/chatterbox-big": {"params": 30_000_000_000}, "x/mystery": {"params": None}}
        row = judge.media_rows(self.board(), slot, open_map, info)[0]
        self.assertEqual((row["purpose"], row["unit"], row["current"], row["current_score"]), ("tts", "Elo", "kokoro-82m-v1-0", 1060))
        # Maya1 is 6.6 GB at 16-bit (over 6 GB, and the voice runtime has no 8-bit); Chatterbox Big is far too big
        self.assertEqual([o["family"] for o in row["options"]], ["kokoro-82m-v1-0"])
        self.assertEqual(row["rank"], 1)  # a model of unknown size never counts as fitting
        self.assertEqual(row["api_only_above"], 1)  # Qwen-Audio-3.1-TTS-Plus scores higher but has no open weights
        self.assertEqual(row["unknown_size_above"], 1)

    def test_a_machine_whose_model_is_not_ranked_still_gets_the_open_options(self):
        slot = {"id": "image", "box": "rig_single", "budget_gb": 18, "purposes": {"image": 1.0}, "modality": "image",
                "incumbents": {"image": "Krea 2 Turbo"}}
        open_map = {"qwen-image-2-1": {"repo": "Qwen/Qwen-Image-2.1"}, "flux-2-klein-9b": {"repo": "bfl/FLUX.2-klein-9B"}}
        info = {"Qwen/Qwen-Image-2.1": {"params": 20_000_000_000},
                "bfl/FLUX.2-klein-9B": {"params": None, "variants": [{"label": "safetensors", "gb": 18.2},
                                                                     {"label": "Q8_0", "gb": 9.6}]}}
        row = judge.media_rows(self.board(), slot, open_map, info)[0]
        self.assertEqual((row["current"], row["current_name"], row["current_score"]), (None, "Krea 2 Turbo", None))
        self.assertEqual([(o["family"], o["fit"]) for o in row["options"]], [("flux-2-klein-9b", "fits at Q8_0 (9.6 GB)")])
        self.assertEqual([(n["family"], n["why"]) for n in row["near"]], [("qwen-image-2-1", "too big: 20.0 GB even at 8-bit")])


class ServerLoginTests(unittest.TestCase):
    """18/12: Spark 1 answered in milliseconds with "Unauthorized" and the radar called it "no answer"."""

    SLOT = {"id": "swarm", "incumbent": "Qwen4-35B-A3B NVFP4", "live": {"url": "http://127.0.0.1:8093/v1/models"}}

    def test_a_server_that_asks_for_a_login_is_reported_as_needing_one(self):
        class Locked(FakeFetch):
            def get_local_json(self, url, headers=None):
                raise FetchError(f"HTTP 401 from {url}", status=401)
        row = judge.live_check(Locked({}), [self.SLOT])[0]
        self.assertEqual((row["status"], row["serving"], row["match"]), ("needs a login", None, None))
        self.assertIn("no key", row["detail"])

    def test_a_server_that_does_not_answer_is_still_reported_as_no_answer(self):
        class Down(FakeFetch):
            def get_local_json(self, url, headers=None):
                raise FetchError(f"no answer from {url}: timed out")
        self.assertEqual(judge.live_check(Down({}), [self.SLOT])[0]["status"], "no answer")

    def test_a_named_key_is_sent_to_the_server_and_never_shown(self):
        seen = {}

        class Keyed(FakeFetch):
            def get_local_json(self, url, headers=None):
                seen["headers"] = headers
                return {"data": [{"id": "qwen4-35b-a3b"}]}
        slot = dict(self.SLOT, live=dict(self.SLOT["live"], key_env="TEST_SWARM_KEY"))
        with mock.patch.dict(os.environ, {"TEST_SWARM_KEY": "s3cret-value"}):
            rows = judge.live_check(Keyed({}), [slot])
        self.assertEqual(seen["headers"], {"Authorization": "Bearer s3cret-value"})
        self.assertEqual((rows[0]["status"], rows[0]["match"]), ("ok", True))
        self.assertNotIn("s3cret-value", json.dumps(rows))

    def test_a_key_the_server_refuses_or_that_is_not_set_is_named_never_shown(self):
        class Locked(FakeFetch):
            def get_local_json(self, url, headers=None):
                raise FetchError(f"HTTP 401 from {url}", status=401)
        slot = dict(self.SLOT, live=dict(self.SLOT["live"], key_env="TEST_SWARM_KEY"))
        with mock.patch.dict(os.environ, {"TEST_SWARM_KEY": "s3cret-value"}):
            refused = judge.live_check(Locked({}), [slot])[0]
        self.assertEqual(refused["status"], "needs a login")
        self.assertIn("refused the key in TEST_SWARM_KEY", refused["detail"])
        self.assertNotIn("s3cret-value", json.dumps(refused))
        with mock.patch.object(net, "secret_from_env", return_value=None):
            missing = judge.live_check(Locked({}), [slot])[0]
        self.assertIn("TEST_SWARM_KEY is not set", missing["detail"])


class SecretAndLocalReaderTests(unittest.TestCase):
    def test_outside_hermes_a_key_comes_only_from_the_runs_own_environment(self):
        """A standalone daily run (plain python, no Hermes): the variables the run was started with, and nothing
        read from a file (catalog rule 11: credentials never come from .env files or key files)."""
        with tempfile.TemporaryDirectory() as d, mock.patch.object(net, "_hermes_get_secret", lambda: None):
            Path(d, ".env").write_text("TEST_FILE_ONLY=from-file\n")
            with mock.patch.dict(os.environ, {"TEST_PLAIN": "from-env", "HOME": d, "HERMES_HOME": d}):
                os.environ.pop("TEST_FILE_ONLY", None)
                self.assertEqual(net.secret_from_env("TEST_PLAIN"), "from-env")
                self.assertIsNone(net.secret_from_env("TEST_FILE_ONLY"))  # never read from the .env file
                self.assertIsNone(net.secret_from_env("NOT_THERE"))

    def test_inside_hermes_a_key_comes_only_from_the_profile_scoped_lookup(self):
        """Inside Hermes the profile-scoped lookup decides (catalog rule 11): the raw environment is never read
        around it, so one process serving several profiles cannot hand one profile another's key."""
        asked = []

        def scoped(name, default=None):
            asked.append(name)
            return {"TEST_SWARM_KEY": "scoped"}.get(name, default)

        with mock.patch.object(net, "_hermes_get_secret", lambda: scoped), \
                mock.patch.dict(os.environ, {"TEST_OTHER": "from-env"}):
            self.assertEqual(net.secret_from_env("TEST_SWARM_KEY"), "scoped")
            self.assertIsNone(net.secret_from_env("TEST_OTHER"))  # not from the process environment
        self.assertEqual(asked, ["TEST_SWARM_KEY", "TEST_OTHER"])

    def test_the_github_token_is_a_declared_variable_never_another_tools_login(self):
        """No `gh auth token`: the radar reads only GITHUB_TOKEN or GH_TOKEN through the same lookup."""
        with mock.patch.object(net, "_hermes_get_secret", lambda: None), \
                mock.patch.dict(os.environ, {"GH_TOKEN": "gh-env"}, clear=False):
            os.environ.pop("GITHUB_TOKEN", None)
            self.assertEqual(net.github_token_from_env(), "gh-env")
            os.environ.pop("GH_TOKEN", None)
            self.assertIsNone(net.github_token_from_env())
        self.assertNotIn("subprocess", Path(net.__file__).read_text())  # no CLI is run for a token

    def test_the_local_reader_keeps_the_http_status_and_sends_headers(self):
        sent = {}

        def opener(req, timeout):
            sent.update(dict(req.header_items()))
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", hdrs=None, fp=None)
        with self.assertRaises(FetchError) as caught:
            net.Fetcher(opener=opener).get_local_json("http://127.0.0.1:8093/v1/models",
                                                      headers={"Authorization": "Bearer k"})
        self.assertEqual(caught.exception.status, 401)
        self.assertEqual(sent.get("Authorization"), "Bearer k")


if __name__ == "__main__":
    unittest.main()
