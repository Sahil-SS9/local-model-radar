import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from model_radar.config import load_config
from model_radar.ledger import Ledger
from model_radar.pipeline import run_once
from tests.helpers import FakeFetch

NOW = datetime(2026, 12, 17, 22, 0, tzinfo=timezone.utc)
LAB = {"id": "Qwen/Qwen4-14B", "createdAt": "2026-12-15T00:00:00.000Z", "pipeline_tag": "text-generation",
       "tags": ["license:apache-2.0"], "cardData": {"license": "apache-2.0"}, "safetensors": {"total": 14_000_000_000},
       "likes": 300, "downloads": 9000, "gated": False}
QUANT = {"id": "unsloth/Qwen4-35B-A3B-GGUF", "createdAt": "2026-12-14T00:00:00.000Z", "pipeline_tag": "image-text-to-text",
         "tags": ["gguf", "base_model:quantized:Qwen/Qwen4-35B-A3B"], "cardData": {"license": "apache-2.0"},
         "likes": 80, "downloads": 20000, "gated": False}
BLOBS = {"siblings": [{"rfilename": "Q-Q3_K_M.gguf", "size": 16_500_000_000},
                      {"rfilename": "Q-Q8_0.gguf", "size": 37_000_000_000}]}
RELEASE = [{"tag_name": "v0.99", "html_url": "https://github.com/vllm-project/vllm/releases/tag/v0.99",
            "published_at": "2026-12-16T00:00:00Z", "draft": False, "prerelease": False}]
MIA = '<a href="/models/Qwen4-35B-FP8-DGX-Spark">x</a><a href="/models/Qwen4-35B-RTX-PRO-6000">y</a>'


def make_fetch(fail_github=False):
    routes = {
        "author=Qwen&": [LAB], "author=unsloth&": [QUANT],
        "/api/models/unsloth/Qwen4-35B-A3B-GGUF?blobs=true": BLOBS,
        "/api/models/Qwen/Qwen4-14B?blobs=true": {"siblings": [{"rfilename": "model.safetensors", "size": 28_000_000_000}]},
        "/api/models/someone/Shared-27B-GGUF": {"id": "someone/Shared-27B-GGUF", "createdAt": "2026-12-16T00:00:00.000Z",
                                                "pipeline_tag": "text-generation", "tags": ["gguf"],
                                                "cardData": {"license": "apache-2.0"}, "likes": 2, "downloads": 5},
        "api/models?author=": [], "api/models?filter=": [], "api/models?pipeline_tag=": [],
        "/following?": [{"login": "vcruz305"}], "/events/public": [],
        "/repos/vllm-project/vllm/releases": RELEASE, "/releases?per_page=5": [],
    }
    if fail_github:
        routes = {k: v for k, v in routes.items() if "github" not in k and "releases" not in k and "following" not in k
                  and "events" not in k}
    return FakeFetch(routes, {"mia-ai.net": MIA})


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.conf = load_config()
        self.ledger = Ledger(self.dir / "ledger.db")

    def tearDown(self):
        self.ledger.close()
        self.tmp.cleanup()

    def test_run_sorts_new_items_into_report_sections_and_writes_files(self):
        run = run_once(self.conf, self.ledger, make_fetch(), NOW, self.dir / "reports")
        self.assertFalse(run["testing_enabled"])
        self.assertEqual([a["title"] for a in run["alerts"]], ["Qwen/Qwen4-14B"])
        self.assertEqual([t["title"] for t in run["tests"]], ["unsloth/Qwen4-35B-A3B-GGUF"])
        self.assertEqual([e["title"] for e in run["engines"]], ["vllm-project/vllm v0.99"])
        self.assertEqual([r["title"] for r in run["recipes"]], ["Qwen4-35B-FP8-DGX-Spark"])
        for name in ("summary.txt", "report.html", "run.json"):
            self.assertTrue((self.dir / "reports" / "latest" / name).exists(), name)

    def test_second_run_reports_nothing_new(self):
        run_once(self.conf, self.ledger, make_fetch(), NOW, self.dir / "reports")
        run2 = run_once(self.conf, self.ledger, make_fetch(), NOW.replace(hour=23), self.dir / "reports")
        self.assertEqual(run2["counts"]["new"], 0)
        self.assertEqual(run2["alerts"], [])

    def test_failed_source_is_reported_and_run_still_completes(self):
        run = run_once(self.conf, self.ledger, make_fetch(fail_github=True), NOW, self.dir / "reports")
        status = {h["source"]: h["status"] for h in run["health"]}
        self.assertEqual(status["github-engines"], "failed")
        self.assertEqual(status["hf-labs"], "ok")
        self.assertEqual([a["title"] for a in run["alerts"]], ["Qwen/Qwen4-14B"])

    def test_forward_of_already_found_link_counts_as_caught(self):
        run_once(self.conf, self.ledger, make_fetch(), NOW, self.dir / "reports")
        inbox = self.dir / "inbox.jsonl"
        later = NOW.replace(hour=23).timestamp()
        inbox.write_text(json.dumps({"url": "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF", "note": "", "at": later}) + "\n"
                         + json.dumps({"url": "https://huggingface.co/someone/Shared-27B-GGUF", "note": "try", "at": later}) + "\n")
        run = run_once(self.conf, self.ledger, make_fetch(), NOW.replace(hour=23, minute=30), self.dir / "reports",
                       inbox_path=inbox)
        caught = {f["key"]: f["caught"] for f in run["forwards"]}
        self.assertEqual(caught, {"hf:unsloth/Qwen4-35B-A3B-GGUF": True, "hf:someone/Shared-27B-GGUF": False})
        self.assertEqual(run["metrics"]["forwards_caught"], 1)
        self.assertEqual(inbox.read_text(), "")

    def test_size_lookups_go_to_the_strongest_candidates_first(self):
        # A lab's own quant of some other model is only "watch"; it is collected before the alert and the test item.
        lab_quant = {"id": "Qwen/Qwen4-9B-FP8", "createdAt": "2026-12-15T00:00:00.000Z", "pipeline_tag": "text-generation",
                     "tags": ["base_model:quantized:Qwen/Qwen4-9B"], "cardData": {"license": "apache-2.0"}, "likes": 30}
        fetch = make_fetch()
        fetch.json_routes["author=Qwen&"] = [lab_quant, LAB]
        run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports", size_lookups=2)
        looked_up = [u for u in fetch.calls if "blobs=true" in u]
        self.assertEqual(len(looked_up), 2)
        self.assertFalse(any("Qwen4-9B-FP8" in u for u in looked_up))

    def test_engine_release_bursts_show_once_with_a_note(self):
        burst = [{"tag_name": f"b{n}", "html_url": f"https://github.com/ggml-org/llama.cpp/releases/tag/b{n}",
                  "published_at": f"2026-12-1{n}T00:00:00Z", "draft": False, "prerelease": False} for n in (6, 5, 4)]
        fetch = make_fetch()
        fetch.json_routes = {"/repos/ggml-org/llama.cpp/releases": burst, **fetch.json_routes}
        run = run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports")
        llama = [e for e in run["engines"] if e["title"].startswith("ggml-org/llama.cpp")]
        self.assertEqual([(e["title"], e.get("note")) for e in llama],
                         [("ggml-org/llama.cpp b6", "plus 2 earlier releases this week")])

    def test_outclassed_release_is_dropped_and_purposes_are_reported(self):
        recs = []
        for src in ("aa", "blm"):
            for purpose in ("agentic", "coding", "overall", "instruction"):
                recs += [{"source": src, "purpose": purpose, "name": "Qwen4 35B A3B", "value": 80, "lower_better": False},
                         {"source": src, "purpose": purpose, "name": "Qwen3.8 27B", "value": 78, "lower_better": False},
                         {"source": src, "purpose": purpose, "name": "Qwen4 30B", "value": 40, "lower_better": False}]
        fetch = make_fetch()
        fetch.json_routes["author=Qwen&"] = [dict(LAB, id="Qwen/Qwen4-30B", safetensors={"total": 30_000_000_000})]
        run = run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports", bench_records=recs)
        self.assertEqual(run["alerts"], [])
        self.assertEqual(run["counts"]["outclassed"], 1)
        self.assertIn("coding", run["purposes"])
        self.assertIn("Artificial Analysis", (self.dir / "reports" / "latest" / "report.html").read_text())

    def _qwen30(self, recs):
        fetch = make_fetch()
        fetch.json_routes["author=Qwen&"] = [dict(LAB, id="Qwen/Qwen4-30B", safetensors={"total": 30_000_000_000})]
        run = run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports", bench_records=recs)
        return next(s for s in run["slots"] if s["id"] == "swarm")

    def test_best_known_ignores_an_option_scored_on_only_part_of_the_job(self):
        recs = []
        for src in ("aa", "blm"):
            recs += [{"source": src, "purpose": p, "name": "Qwen4 35B A3B", "value": 60, "lower_better": False}
                     for p in ("agentic", "coding", "overall")]
            recs.append({"source": src, "purpose": "overall", "name": "Qwen4 30B", "value": 95, "lower_better": False})
        swarm = self._qwen30(recs)
        self.assertEqual(swarm["current_coverage"], 1.0)
        self.assertNotEqual(swarm.get("best_known"), "qwen4-30b")

    def test_slot_row_delta_comes_from_a_like_for_like_comparison(self):
        recs = []
        for src in ("aa", "blm"):
            for p in ("agentic", "coding", "overall"):
                recs += [{"source": src, "purpose": p, "name": "Qwen4 35B A3B", "value": 60, "lower_better": False},
                         {"source": src, "purpose": p, "name": "Qwen4 30B", "value": 70, "lower_better": False}]
        swarm = self._qwen30(recs)
        self.assertEqual(swarm["best_known"], "qwen4-30b")
        self.assertEqual((swarm["best_score"], swarm["best_coverage"]), (70.0, 1.0))
        self.assertEqual((swarm["delta"]["verdict"], swarm["delta"]["diff"], swarm["delta"]["sources"]), ("beats", 10.0, 2))

    def test_every_judged_upload_carries_its_type_and_the_run_counts_types(self):
        run = run_once(self.conf, self.ledger, make_fetch(), NOW, self.dir / "reports")
        rows = run["tests"] + run["watch"] + run["alerts"]
        self.assertTrue(rows)
        self.assertTrue(all(r.get("type") for r in rows))
        judged = self.ledger.db.execute("SELECT count(*) FROM dispositions").fetchone()[0]
        self.assertEqual(sum(run["types"].values()), judged)
        disp = self.ledger.db.execute("SELECT result FROM dispositions LIMIT 1").fetchone()[0]
        self.assertIn('"type"', disp)

    def test_new_recipe_sources_and_engine_weigh_up_reach_the_run(self):
        fetch = make_fetch()
        fetch.json_routes["getrigbase.com/data/builds.json"] = {"builds": [{
            "slug": "spark-qwen4", "title": "1x DGX Spark: Qwen4 35B-A3B", "gpus": "1x Nvidia GB10 (DGX Spark)",
            "page_url": "https://getrigbase.com/builds/spark-qwen4/", "source": "https://doesitrunlocal.com/x",
            "results": [{"model": "Qwen4 35B-A3B", "quant": "NVFP4", "engine": "vLLM", "tps": 33.6},
                        {"model": "Qwen4 35B-A3B", "quant": "Q4_K_M", "engine": "llama.cpp", "tps": 65.8}]}]}
        run = run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports")
        rec = [r for r in run["recipes"] if r.get("source") == "recipe:rigbase"]
        self.assertEqual(sorted((r["engine"], r["tok_s"]) for r in rec), [("llama.cpp", 65.8), ("vLLM", 33.6)])
        health = {h["source"]: h["status"] for h in run["health"]}
        self.assertEqual(health["recipes:RigBase"], "ok")
        self.assertEqual(health["recipes:SparkBench"], "failed")  # no route here: one source down, the run goes on
        cat = {e["name"]: e for e in run["engine_catalogue"]}
        self.assertEqual((cat["vLLM"]["in_use"], cat["TensorFold"]["in_use"], cat["SGLang"]["in_use"]),
                         (["swarm"], ["deep"], []))
        self.assertEqual(cat["llama.cpp"]["evidence"]["recipes"], 1)
        swarm = next(s for s in run["slots"] if s["id"] == "swarm")
        # The swarm serves many agents at once: one-request speeds alone never flag a faster engine there.
        self.assertEqual(swarm["engines"]["load"], "many")
        self.assertEqual(swarm["engines"]["faster_than_ours"], [])
        lcpp = next(r for r in swarm["engines"]["rows"] if r["engine"] == "llama.cpp")
        self.assertIn("one request at a time only", lcpp["other"][0]["why"])

    def test_every_upload_is_sized_from_its_base_model_not_its_name(self):
        """Audit 18/12: 60 quants of Qwen4-35B-A3B (56.8B real) were sized at 35B from their names and so
        'fitted' one 3090; base sizes were only looked up for the 40 strongest uploads."""
        fetch = make_fetch()
        stranger = dict(QUANT, id="stranger/Qwen4-35B-A3B-Q3-GGUF", likes=0, downloads=3)
        fetch.json_routes["author=unsloth&"] = [QUANT, stranger]
        fetch.json_routes["/api/models/Qwen/Qwen4-35B-A3B"] = {"id": "Qwen/Qwen4-35B-A3B",
                                                                "safetensors": {"total": 56_823_261_843}}
        run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports", size_lookups=0)
        d = json.loads(self.ledger.db.execute("SELECT result FROM dispositions WHERE key = ?",
                                              ("hf:stranger/Qwen4-35B-A3B-Q3-GGUF",)).fetchone()[0])
        self.assertNotIn("rig_single", d["fit"])  # 56.8B does not fit 19 GB at a quality-keeping quant
        self.assertNotIn("size-from-name", d["flags"])
        base_calls = [u for u in fetch.calls if u.endswith("/api/models/Qwen/Qwen4-35B-A3B")]
        self.assertEqual(len(base_calls), 1)  # one lookup per base model, shared by every upload
        cache = json.loads((self.dir / "base-params.json").read_text())
        self.assertEqual(cache["Qwen/Qwen4-35B-A3B"]["params"], 56_823_261_843)

    def test_best_option_ignores_low_bit_fits_and_lists_them_separately(self):
        recs = []
        for src in ("aa", "blm"):
            for p in ("agentic", "coding", "overall"):
                recs += [{"source": src, "purpose": p, "name": "Qwen4 35B A3B", "value": 60, "lower_better": False},
                         {"source": src, "purpose": p, "name": "Huge 900B", "value": 80, "lower_better": False}]
        fetch = make_fetch()
        fetch.json_routes["author=Qwen&"] = [dict(LAB, id="Qwen/Huge-900B", safetensors={"total": 900_000_000_000})]
        self.ledger.upsert_item({"key": "recipe:rigbase:huge", "kind": "recipe", "source": "recipe:rigbase",
                                 "title": "DGX Spark: Huge 900B at 1.2 bpw", "family": "huge-900b", "boxes": ["spark"],
                                 "fits_us": True, "bits": 1.2, "tok_s": 20.0, "measured": True,
                                 "url": "https://getrigbase.com/builds/huge/"}, NOW.timestamp() - 86400)
        run = run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports", bench_records=recs)
        swarm = next(s for s in run["slots"] if s["id"] == "swarm")
        self.assertNotEqual(swarm.get("best_known"), "huge-900b")
        low = swarm.get("low_bit_options") or []
        self.assertEqual([o["family"] for o in low], ["huge-900b"])
        self.assertEqual(low[0]["bits"], 1.2)

    def test_media_machines_context_and_live_servers_reach_the_run(self):
        """Sahil 18/12 (b, d): media machines judged per purpose; sizes and context recorded; the machine list
        checked against what the servers say."""
        recs = [{"source": "artificial-analysis", "sub": "text-to-speech", "purpose": "tts", "name": n, "value": v,
                 "lower_better": False, "creator": c} for n, v, c in
                (("Kokoro 82M v1.0", 1060, "Hexgrad"), ("Maya1", 1047, "Maya Research"), ("Closed TTS", 1360, "ClosedCo"))]
        fetch = make_fetch()
        fetch.json_routes["api/models?search=Kokoro-82M-v1.0"] = [{"id": "hexgrad/Kokoro-82M-v1.0", "downloads": 9}]
        fetch.json_routes["api/models?search=Maya1"] = [{"id": "maya-research/maya1", "downloads": 9}]
        fetch.json_routes["api/models?search=Closed-TTS"] = []
        fetch.json_routes["/api/models/hexgrad/Kokoro-82M-v1.0"] = {"safetensors": {"total": 82_000_000}}
        fetch.json_routes["/api/models/maya-research/maya1"] = {"safetensors": {"total": 3_300_000_000}}
        fetch.json_routes["/api/models/Qwen/Qwen4-35B-A3B"] = {"safetensors": {"total": 56_823_261_843}}
        fetch.text_routes["Qwen/Qwen4-35B-A3B/raw/main/config.json"] = '{"text_config": {"max_position_embeddings": 1048576}}'
        fetch.json_routes["127.0.0.1:8091/v1/models"] = {"data": [
            {"id": "active:main", "metadata": {"backing_model": "example-27b-27b-v2-q3km"}},
            {"id": "active:aux", "metadata": {"backing_model": "example-27b-27b-v2-q3km"}}]}
        # the aux server's model runs as its own service on GPU1 (18/12: the gateway's aux route had pointed at the main model)
        fetch.json_routes["127.0.0.1:8095/v1/models"] = {"data": [{"id": "aux-model", "aliases": ["aux-model"]}]}
        run = run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports", bench_records=recs)
        tts = next(s for s in run["slots"] if s["id"] == "tts")
        row = tts["purpose_rows"][0]
        self.assertEqual((row["current"], row["current_score"], row["rank"], row["unit"]), ("kokoro-82m-v1-0", 1060, 1, "Elo"))
        # Live run 15: the language-model "best option" path named an API-only video model for the video machine
        self.assertIsNone(tts.get("best_known"))
        self.assertIsNone(tts.get("delta"))
        self.assertEqual(row["api_only_above"], 1)
        info = run["family_info"]["qwen4-35b-a3b"]
        self.assertEqual((info["params"], info["max_context"]), (56_823_261_843, 1_048_576))
        live = {r["slot"]: r for r in run["live"]}
        self.assertEqual((live["rig-main"]["match"], live["rig-aux"]["match"], live["rig-aux"]["serving"]),
                         (True, True, "aux-model"))
        self.assertTrue((self.dir / "model-info.json").exists() and (self.dir / "open-weights.json").exists())

    def test_set_aside_uploads_are_rechecked_daily_and_promoted_when_they_gain_traction(self):
        """Sahil 18/12 (c): marking felt too strict. Uploads were judged once, on the day they appeared, before
        anyone could like them; 126 of this week's were set aside as 'low signal' that way."""
        fetch = make_fetch()
        stranger = dict(QUANT, id="stranger/Qwen4-35B-A3B-Q3-GGUF", likes=0, downloads=3,
                        createdAt="2026-12-17T09:00:00.000Z")
        fetch.json_routes["author=unsloth&"] = [QUANT, stranger]
        run1 = run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports", size_lookups=0)
        d1 = json.loads(self.ledger.db.execute("SELECT result FROM dispositions WHERE key = ?",
                                               ("hf:stranger/Qwen4-35B-A3B-Q3-GGUF",)).fetchone()[0])
        self.assertEqual(d1["disposition"], "ignore")
        self.assertIn("too-early", d1["flags"])  # under two days old: not enough time to earn likes
        self.assertEqual(run1["counts"]["too_early"], 1)
        fetch.json_routes["author=unsloth&"] = [QUANT, dict(stranger, likes=45, downloads=900)]
        run2 = run_once(self.conf, self.ledger, fetch, NOW.replace(day=18), self.dir / "reports", size_lookups=0)
        self.assertEqual(run2["counts"]["new"], 0)
        self.assertEqual([p["title"] for p in run2["promoted"]], ["stranger/Qwen4-35B-A3B-Q3-GGUF"])
        self.assertIn("45 likes", run2["promoted"][0]["reasons"][-1])
        d2 = json.loads(self.ledger.db.execute("SELECT result FROM dispositions WHERE key = ?",
                                               ("hf:stranger/Qwen4-35B-A3B-Q3-GGUF",)).fetchone()[0])
        self.assertNotEqual(d2["disposition"], "ignore")

    def test_machine_cards_rank_what_runs_among_the_options_that_fit(self):
        recs = []
        for src in ("aa", "blm"):
            for p in ("agentic", "coding", "overall"):
                recs += [{"source": src, "purpose": p, "name": "Qwen4 35B A3B", "value": 60, "lower_better": False},
                         {"source": src, "purpose": p, "name": "Qwen4 14B", "value": 52, "lower_better": False}]
        run = run_once(self.conf, self.ledger, make_fetch(), NOW, self.dir / "reports", bench_records=recs)
        swarm = next(s for s in run["slots"] if s["id"] == "swarm")
        self.assertEqual((swarm["current_rank"], swarm["rank_of"]), (1, 2))

    def test_one_source_drops_are_listed_separately(self):
        recs = [{"source": "blm", "purpose": p, "name": n, "value": v, "lower_better": False}
                for p in ("agentic", "coding", "overall", "instruction")
                for n, v in (("Qwen4 35B A3B", 80), ("Qwen3.8 27B", 78), ("Qwen4 30B", 40), ("Top", 100))]
        fetch = make_fetch()
        fetch.json_routes["author=Qwen&"] = [dict(LAB, id="Qwen/Qwen4-30B", safetensors={"total": 30_000_000_000})]
        run = run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports", bench_records=recs)
        self.assertEqual([d["title"] for d in run["dropped"]], ["Qwen/Qwen4-30B"])
        self.assertEqual(run["counts"]["one_source_drops"], 1)
        self.assertIn("Dropped on one source", (self.dir / "reports" / "latest" / "report.html").read_text())

    def test_x_rows_from_trusted_people_reach_the_report(self):
        rows = [{"id": "9", "url": "https://x.com/ViC305/status/9", "text": "fresh EXL3 https://github.com/vcruz305/GLM-EXL3"}]
        conf = dict(self.conf, watch=dict(self.conf["watch"], x_enabled=True))  # posts count only with X switched on
        run = run_once(conf, self.ledger, make_fetch(), NOW, self.dir / "reports", x_rows=rows)
        self.assertEqual([x["key"] for x in run["x"]], ["gh-repo:vcruz305/GLM-EXL3"])

    def test_models_shared_in_the_nous_discord_are_judged_and_reddit_is_gone(self):
        """Sahil 18/12 (4B): Reddit blocks this machine; the Nous Discord (via a community lookup) replaces it."""
        fetch = make_fetch()
        fetch.json_routes["/api/models/someone/Shared-Model-7B"] = dict(LAB, id="someone/Shared-Model-7B", likes=1,
                                                                          downloads=10)
        rows = [{"name": "someone/shared-model-7b", "people": 2, "mentions": 2,
                 "url": "https://huggingface.co/someone/Shared-Model-7B", "last": "2026-12-17T20:00:00+00:00"}]
        run = run_once(self.conf, self.ledger, fetch, NOW, self.dir / "reports", discord_fetch=lambda: rows)
        health = {h["source"]: h for h in run["health"]}
        self.assertNotIn("reddit", health)
        self.assertEqual((health["discord"]["status"], health["discord"]["count"]), ("ok", 1))
        self.assertEqual(self.ledger.get_item("hf:someone/Shared-Model-7B")["kind"], "model")  # judged as the real repo

    def test_a_failing_discord_lookup_is_reported_and_the_run_carries_on(self):
        def broken():
            raise RuntimeError("the community-lookup database is not running")
        run = run_once(self.conf, self.ledger, make_fetch(), NOW, self.dir / "reports", discord_fetch=broken)
        health = {h["source"]: h for h in run["health"]}
        self.assertEqual(health["discord"]["status"], "failed")
        self.assertIn("not running", health["discord"]["detail"])
        self.assertTrue(run["counts"]["new"] > 0)

    def test_x_says_plainly_whether_it_is_switched_off_or_waiting_for_posts(self):
        """E10 P2: X is a setting (Sahil 18/12)."""
        off = run_once(self.conf, self.ledger, make_fetch(), NOW, self.dir / "reports")
        self.assertEqual({h["source"]: h for h in off["health"]}["x"]["status"], "off")
        self.assertIn("switched off in settings", {h["source"]: h for h in off["health"]}["x"]["detail"])
        conf = dict(self.conf, watch=dict(self.conf["watch"], x_enabled=True))
        on = run_once(conf, self.ledger, make_fetch(), NOW, self.dir / "reports2",
                      x_info={"path": "/state/x_rows.jsonl", "age_hours": None, "not_found": []})
        x = {h["source"]: h for h in on["health"]}["x"]
        self.assertEqual(x["status"], "no posts yet")
        self.assertIn("/state/x_rows.jsonl", x["detail"])

    def test_x_reports_a_stale_posts_file_and_accounts_x_does_not_know(self):
        """E10 P3: the posts file should be refreshed every few hours by the scraper; accounts are checked."""
        conf = dict(self.conf, watch=dict(self.conf["watch"], x_enabled=True))
        rows = [{"id": "9", "url": "https://x.com/ViC305/status/9", "text": "hello"}]
        run = run_once(conf, self.ledger, make_fetch(), NOW, self.dir / "reports", x_rows=rows,
                       x_info={"path": "/s/x_rows.jsonl", "age_hours": 30.4, "not_found": ["GhostLab"]})
        health = {h["source"]: h for h in run["health"]}
        self.assertEqual(health["x posts"]["status"], "stale")
        self.assertIn("30 hours", health["x posts"]["detail"])
        self.assertEqual(health["x accounts"]["status"], "check")
        self.assertIn("@GhostLab", health["x accounts"]["detail"])
        fresh = run_once(conf, self.ledger, make_fetch(), NOW, self.dir / "reports2", x_rows=rows,
                         x_info={"path": "/s/x_rows.jsonl", "age_hours": 2.0, "not_found": []})
        self.assertFalse({"x posts", "x accounts"} & {h["source"] for h in fresh["health"]})

    def test_the_embedding_machine_is_found_by_what_it_runs_not_its_name(self):
        from model_radar import pipeline
        slots = [{"id": "my-embedder", "modality": "embedding", "benchmark_family": "BAAI/bge-m3"},
                 {"id": "chat", "modality": "llm", "benchmark_family": "Qwen/Qwen4-14B"}]
        fetch = FakeFetch({"pipeline_tag=feature-extraction": []})
        self.assertEqual(pipeline._embedding_models(fetch, [], slots, self.dir), ["BAAI/bge-m3"])
