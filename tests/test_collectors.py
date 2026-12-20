import json
import sys
import tempfile
import unittest

from model_radar import collectors as c
from tests.helpers import FakeFetch, ts

SINCE = ts("2026-12-10T00:00:00+00:00")
HF_NEW = {"id": "unsloth/Qwen4-35B-A3B-GGUF", "createdAt": "2026-12-12T10:00:00.000Z", "pipeline_tag": "image-text-to-text",
          "tags": ["gguf", "base_model:quantized:Qwen/Qwen4-35B-A3B", "license:apache-2.0"],
          "cardData": {"license": "apache-2.0", "base_model": "Qwen/Qwen4-35B-A3B"}, "likes": 40, "downloads": 5000,
          "gated": False}
HF_OLD = dict(HF_NEW, id="unsloth/Old-GGUF", createdAt="2026-11-01T00:00:00.000Z")


class HuggingFaceTests(unittest.TestCase):
    def test_author_feed_keeps_only_items_since_window(self):
        fetch = FakeFetch({"author=unsloth": [HF_NEW, HF_OLD]})
        items = c.hf_author_new(fetch, "unsloth", SINCE, "hf-quantiser")
        self.assertEqual([i["key"] for i in items], ["hf:unsloth/Qwen4-35B-A3B-GGUF"])
        item = items[0]
        self.assertEqual(item["author"], "unsloth")
        self.assertEqual(item["licence"], "apache-2.0")
        self.assertEqual(item["base_models"], ["Qwen/Qwen4-35B-A3B"])
        self.assertEqual(item["base_relation"], "quantized")
        self.assertEqual(item["source"], "hf-quantiser")

    def test_derivatives_query_both_quantized_and_finetune_trees(self):
        fetch = FakeFetch({"base_model%3Aquantized%3AQwen%2FQwen4-35B-A3B": [HF_NEW],
                           "base_model%3Afinetune%3AQwen%2FQwen4-35B-A3B": []})
        items = c.hf_derivatives(fetch, "Qwen/Qwen4-35B-A3B", SINCE)
        self.assertEqual(len(fetch.calls), 2)
        self.assertEqual(items[0]["derivative_of"], "Qwen/Qwen4-35B-A3B")

    def test_trending_filters_old_models(self):
        fetch = FakeFetch({"pipeline_tag=text-generation": [HF_NEW, HF_OLD]})
        items = c.hf_trending(fetch, "text-generation", SINCE)
        self.assertEqual([i["id"] for i in items], ["unsloth/Qwen4-35B-A3B-GGUF"])

    def test_variants_group_gguf_shards_and_skip_drafters_and_projectors(self):
        siblings = [
            {"rfilename": "BF16/Q-BF16-00001-of-00002.gguf", "size": 30_000_000_000},
            {"rfilename": "BF16/Q-BF16-00002-of-00002.gguf", "size": 30_000_000_000},
            {"rfilename": "Q-UD-Q4_K_XL.gguf", "size": 21_000_000_000},
            {"rfilename": "Q-Q3_K_M.gguf", "size": 16_500_000_000},
            {"rfilename": "MTP/dflash-Q-Q4_K_M.gguf", "size": 240_000_000},
            {"rfilename": "mmproj-F16.gguf", "size": 900_000_000},
        ]
        fetch = FakeFetch({"/api/models/unsloth/Q?blobs=true": {"siblings": siblings}})
        v = c.hf_variants(fetch, "unsloth/Q")
        sizes = {x["label"]: x["gb"] for x in v["variants"]}
        self.assertEqual(sizes, {"BF16": 60.0, "UD-Q4_K_XL": 21.0, "Q3_K_M": 16.5})
        self.assertTrue(v["has_gguf"])
        self.assertTrue(v["has_mtp"])
        self.assertFalse(v["has_pickle"])

    def test_variants_read_quant_from_folder_and_skip_imatrix(self):
        siblings = [{"rfilename": "IQ2_XS/Model-00001-of-00002.gguf", "size": 10_000_000_000},
                    {"rfilename": "IQ2_XS/Model-00002-of-00002.gguf", "size": 10_000_000_000},
                    {"rfilename": "imatrix.gguf", "size": 1_000_000_000}]
        fetch = FakeFetch({"/api/models/q/Big-GGUF?blobs=true": {"siblings": siblings}})
        v = c.hf_variants(fetch, "q/Big-GGUF")
        self.assertEqual({x["label"]: x["gb"] for x in v["variants"]}, {"IQ2_XS": 20.0})

    def test_variants_flag_pickle_only_repos(self):
        fetch = FakeFetch({"/api/models/x/y?blobs=true": {"siblings": [{"rfilename": "pytorch_model.bin", "size": 5}]}})
        v = c.hf_variants(fetch, "x/y")
        self.assertTrue(v["has_pickle"])
        self.assertFalse(v["has_safe"])

    def test_quant_label_reads_common_names(self):
        self.assertEqual(c.quant_label("Qwen3.8-27B-GSQ-RCO-IQ3_S-00001-of-00002.gguf"), "IQ3_S")
        self.assertEqual(c.quant_label("model-Q8_0.gguf"), "Q8_0")
        self.assertIsNone(c.quant_label("README.md"))


class GitHubTests(unittest.TestCase):
    def test_releases_since_window_skip_drafts(self):
        rel = [{"tag_name": "v1.2", "html_url": "https://github.com/o/r/releases/tag/v1.2", "published_at": "2026-12-15T00:00:00Z",
                "draft": False, "prerelease": False, "name": "v1.2"},
               {"tag_name": "v1.3-draft", "html_url": "x", "published_at": "2026-12-16T00:00:00Z", "draft": True,
                "prerelease": False, "name": "d"},
               {"tag_name": "v1.0", "html_url": "y", "published_at": "2026-11-01T00:00:00Z", "draft": False,
                "prerelease": False, "name": "old"}]
        fetch = FakeFetch({"/repos/o/r/releases": rel})
        items = c.gh_releases(fetch, "o/r", ["swarm"], SINCE)
        self.assertEqual([i["key"] for i in items], ["gh-release:o/r@v1.2"])
        self.assertEqual(items[0]["slots"], ["swarm"])

    def test_release_bursts_collapse_to_newest_with_count(self):
        rel = [{"tag_name": f"b{n}", "html_url": f"https://github.com/ggml-org/llama.cpp/releases/tag/b{n}",
                "published_at": f"2026-12-1{n % 6 + 1}T00:00:00Z", "draft": False, "prerelease": False}
               for n in (5, 4, 3)]
        fetch = FakeFetch({"/repos/ggml-org/llama.cpp/releases": rel})
        items = c.gh_releases(fetch, "ggml-org/llama.cpp", ["rig-main"], SINCE)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["key"], "gh-release:ggml-org/llama.cpp@b5")
        self.assertEqual(items[0]["more_in_window"], 2)

    def test_person_activity_drops_projects_unrelated_to_models(self):
        events = [
            {"type": "ReleaseEvent", "created_at": "2026-12-16T00:00:00Z", "repo": {"name": "p/platform-fighter"},
             "payload": {"release": {"tag_name": "v1", "name": "v1", "html_url": "https://github.com/p/platform-fighter"}}},
            {"type": "CreateEvent", "created_at": "2026-12-16T00:00:00Z", "repo": {"name": "p/notes"},
             "payload": {"ref_type": "repository", "description": "NVFP4 recipe for one DGX Spark"}},
        ]
        fetch = FakeFetch({"/users/p/events/public": events})
        self.assertEqual([i["key"] for i in c.gh_person_activity(fetch, "p", SINCE)], ["gh-repo:p/notes"])

    def test_following_returns_logins(self):
        fetch = FakeFetch({"/users/Sahil-SS9/following": [{"login": "MiaAI-Lab"}, {"login": "vcruz305"}]})
        self.assertEqual(c.gh_following(fetch, "Sahil-SS9"), ["MiaAI-Lab", "vcruz305"])

    def test_person_activity_reports_new_repos_and_releases_only(self):
        events = [
            {"type": "CreateEvent", "created_at": "2026-12-15T00:00:00Z", "repo": {"name": "vcruz305/GLM-EXL3"},
             "payload": {"ref_type": "repository"}},
            {"type": "CreateEvent", "created_at": "2026-12-15T00:00:00Z", "repo": {"name": "vcruz305/GLM-EXL3"},
             "payload": {"ref_type": "branch"}},
            {"type": "PushEvent", "created_at": "2026-12-15T00:00:00Z", "repo": {"name": "vcruz305/x"}, "payload": {}},
            {"type": "ReleaseEvent", "created_at": "2026-12-16T00:00:00Z", "repo": {"name": "vcruz305/exl3-tools"},
             "payload": {"release": {"tag_name": "v2", "html_url": "https://github.com/vcruz305/exl3-tools/releases/tag/v2"}}},
            {"type": "CreateEvent", "created_at": "2026-11-01T00:00:00Z", "repo": {"name": "vcruz305/old"},
             "payload": {"ref_type": "repository"}},
        ]
        fetch = FakeFetch({"/users/vcruz305/events/public": events})
        items = c.gh_person_activity(fetch, "vcruz305", SINCE)
        self.assertEqual(sorted(i["key"] for i in items), ["gh-release:vcruz305/exl3-tools@v2", "gh-repo:vcruz305/GLM-EXL3"])


class RecipeAndLinkTests(unittest.TestCase):
    def test_recipe_site_lists_recipes_with_hardware_fit(self):
        html = ('<a href="/models/Qwen4-35B-FP8-DGX-Spark">a</a><a href="/models/tier-list">t</a>'
                '<a href="/models/DeepSeek-V4.1-Flash-1214-2x-DGX-Sparks">b</a>'
                '<a href="/models/Qwen4-35B-RTX-PRO-6000">c</a>'
                '<a href="https://github.com/MiaAI-Lab/Ornith-1.5-122B-TensorFold">g</a>')
        site = {"name": "Mia", "base": "https://mia-ai.net", "pages": ["/models?for=spark%3A1"], "github_owner": "MiaAI-Lab"}
        fetch = FakeFetch(text_routes={"mia-ai.net/models?for=spark%3A1": html})
        items = {i["key"]: i for i in c.recipe_site(fetch, site)}
        self.assertNotIn("recipe:mia-ai.net:tier-list", items)
        self.assertEqual(items["recipe:mia-ai.net:Qwen4-35B-FP8-DGX-Spark"]["boxes"], ["spark"])
        self.assertEqual(items["recipe:mia-ai.net:DeepSeek-V4.1-Flash-1214-2x-DGX-Sparks"]["boxes"], ["spark_pair"])
        self.assertFalse(items["recipe:mia-ai.net:Qwen4-35B-RTX-PRO-6000"]["fits_us"])
        self.assertIn("gh-repo:MiaAI-Lab/Ornith-1.5-122B-TensorFold", items)

    def test_resolve_link(self):
        self.assertEqual(c.resolve_link("https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/main"),
                         "hf:unsloth/Qwen4-35B-A3B-GGUF")
        self.assertEqual(c.resolve_link("https://github.com/MiaAI-Lab/sparkDash/issues/3"), "gh-repo:MiaAI-Lab/sparkDash")
        self.assertIsNone(c.resolve_link("https://huggingface.co/datasets/a/b"))
        self.assertEqual(c.resolve_link("https://x.com/ViC305/status/123"), "x:123")
        self.assertIsNone(c.resolve_link("https://example.com/a"))

    def test_x_rows_keep_trusted_people_and_model_links(self):
        rows = [
            {"id": "1", "url": "https://x.com/ViC305/status/1", "text": "new EXL3 quant https://huggingface.co/v/GLM-EXL3"},
            {"id": "2", "url": "https://x.com/random/status/2", "text": "lunch photo"},
            {"id": "3", "url": "https://x.com/random/status/3", "text": "see https://github.com/o/new-engine"},
        ]
        items = c.x_rows_items(rows, ["ViC305"])
        self.assertEqual(sorted(i["key"] for i in items), ["gh-repo:o/new-engine", "hf:v/GLM-EXL3"])
        by_key = {i["key"]: i for i in items}
        self.assertEqual(by_key["hf:v/GLM-EXL3"]["source"], "x:@ViC305")
        self.assertTrue(by_key["hf:v/GLM-EXL3"]["trusted"])


class DiscordSourceTests(unittest.TestCase):
    """Sahil 18/12 (4B): Reddit blocks this machine; use the models people share in the Nous Discord, which a community lookup
    already tracks. Its data is private: only model links, counts and dates may leave it."""

    ROWS = [{"name": "meta-models/muse-glimmer-1.5-30b", "people": 2, "mentions": 3,
             "url": "https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B", "last": "2026-12-18T21:27:31+00:00",
             "who": ["alice", "bob"],
             "example": {"link": "https://discord.com/channels/1/2/3", "text": "private words", "user": "alice"}},
            {"name": "someone/solo-model", "people": 1, "mentions": 1, "url": "https://huggingface.co/someone/Solo-Model",
             "last": "2026-12-17T10:00:00+00:00", "who": ["carol"],
             "example": {"link": "https://discord.com/channels/1/2/4", "text": "more words", "user": "carol"}},
            {"name": "not-a-model", "people": 3, "mentions": 3, "url": "https://example.com/page",
             "last": "2026-12-17T10:00:00+00:00"}]

    def test_each_shared_model_becomes_a_pointer_trusted_once_several_people_shared_it(self):
        items = {i["key"]: i for i in c.discord_items(self.ROWS)}
        self.assertEqual(sorted(items), ["hf:meta-models/Muse-Glimmer-1.5-30B", "hf:someone/Solo-Model"])
        glimmer = items["hf:meta-models/Muse-Glimmer-1.5-30B"]
        self.assertEqual((glimmer["kind"], glimmer["source"], glimmer["trusted"], glimmer["people"], glimmer["created_at"]),
                         ("discord-pointer", "discord", True, 2, "2026-12-18T21:27:31+00:00"))
        self.assertFalse(items["hf:someone/Solo-Model"]["trusted"])

    def test_no_names_or_message_text_leave_the_private_dataset(self):
        dumped = json.dumps(c.discord_items(self.ROWS))
        for private in ("alice", "bob", "carol", "private words", "more words", "discord.com"):
            self.assertNotIn(private, dumped)

    def test_the_lookup_runs_over_the_radar_window_and_a_failure_names_its_cause(self):
        echo = ('import json, sys; print(json.dumps({"items": [{"name": "a/b", "people": 1, '
                '"url": "https://huggingface.co/a/b", "argv": sys.argv[1:]}]}))')
        rows = c.community_rows({"command": [sys.executable, "-c", echo], "cwd": tempfile.gettempdir()}, days=7)
        self.assertEqual(rows[0]["argv"], ["--days", "7"])
        broken = [sys.executable, "-c", "import sys; sys.stderr.write('database is not running'); sys.exit(3)"]
        with self.assertRaises(RuntimeError) as caught:
            c.community_rows({"command": broken, "cwd": tempfile.gettempdir()}, days=7)
        self.assertIn("database is not running", str(caught.exception))
