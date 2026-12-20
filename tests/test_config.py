import copy
import unittest

from model_radar.config import ConfigError, load_config, validate
from tests.helpers import real_config


class ConfigGuardTests(unittest.TestCase):
    def test_testing_enabled_is_refused(self):
        cfg, slots, watch = real_config()
        cfg = copy.deepcopy(cfg)
        cfg["testing"]["enabled"] = True
        with self.assertRaises(ConfigError):
            validate(cfg, slots, watch)

    def test_downloads_enabled_is_refused(self):
        cfg, slots, watch = real_config()
        cfg = copy.deepcopy(cfg)
        cfg["downloads"]["enabled"] = True
        with self.assertRaises(ConfigError):
            validate(cfg, slots, watch)

    def test_slot_with_unknown_box_is_refused(self):
        cfg, slots, watch = real_config()
        slots = copy.deepcopy(slots)
        slots[0]["box"] = "nope"
        with self.assertRaises(ConfigError):
            validate(cfg, slots, watch)

    def test_shipped_config_loads_in_reporting_only_mode(self):
        loaded = load_config()
        self.assertFalse(loaded["radar"]["testing"]["enabled"])
        self.assertEqual(loaded["radar"]["mode"], "reporting-only")

    def test_each_machine_checks_the_server_that_runs_its_model(self):
        """18/12: rig-aux read the gateway's aux route, which points at the main model (Example-27B) when the gateway runs
        in shared mode; the aux server's model runs as its own service on GPU1, port 8095, named aux-model."""
        slots = {s["id"]: s for s in real_config()[1]}
        self.assertEqual(slots["rig-aux"]["live"], {"url": "http://127.0.0.1:8095/v1/models", "id": "aux-model"})

    def test_spark_1_is_checked_with_the_key_hermes_uses_for_it(self):
        """Sahil 18/12 (5 = yes): Spark 1 asks for a key; use the one Hermes's 127.0.0.1:8093 provider names."""
        swarm = {s["id"]: s for s in real_config()[1]}["swarm"]
        self.assertEqual(swarm["live"].get("key_env"), "EXAMPLE_SERVER_API_KEY")

    def test_the_embedding_model_is_named(self):
        """18/12: Severian's embedding service reports Qwen/Qwen3-Embedding-0.6B (384 dims, GPU1)."""
        emb = {s["id"]: s for s in real_config()[1]}["embeddings"]
        self.assertIn("Qwen3-Embedding-0.6B", emb["incumbent"])
        self.assertEqual((emb["base_repo"], emb["benchmark_family"]), ("Qwen/Qwen3-Embedding-0.6B", "Qwen3-Embedding-0.6B"))
