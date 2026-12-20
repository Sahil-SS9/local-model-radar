import json
import unittest
from datetime import datetime, timezone

from model_radar import media
from model_radar.scores import Scoreboard
from tests.helpers import FakeFetch

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
AA_T2I = {"data": [{"id": "1", "name": "GPT Image 2.6 Sunburst (max)", "slug": "gpt", "elo": 1266, "ci_95": 13},
                   {"id": "2", "name": "Qwen-Image-2.1", "slug": "qwen-image-2-1", "elo": 1045, "ci_95": 9},
                   {"id": "3", "name": "FLUX.2 [klein] 9B", "slug": "flux-2-klein-9b", "elo": 1009, "ci_95": 11}]}
AA_STT = {"data": [{"id": "9", "name": "Whisper Large v3, OpenAI", "aa_wer_index": 0.0425},
                   {"id": "8", "name": "Parakeet TDT 0.6B V2, NVIDIA", "aa_wer_index": 0.0651},
                   {"id": "7", "name": "Qwen3 ASR 0.6B", "aa_wer_index": None}]}
SEARCH_QWEN = [{"id": "Comfy-Org/Qwen-Image-2.1", "downloads": 9_973_505, "pipeline_tag": "text-to-image"},
               {"id": "Qwen/Qwen-Image-2.1", "downloads": 400_000, "pipeline_tag": "text-to-image"}]
MTEB_ROWS = {"num_rows_total": 3, "rows": [
    {"row": {"task_name": "STSBenchmark", "split": "test", "language": ["eng-Latn"], "subset": "default",
             "score": 0.886, "model_name": "Qwen/Qwen3-Embedding-0.6B"}},
    {"row": {"task_name": "SciFact", "split": "test", "language": ["eng-Latn"], "subset": "default",
             "score": 0.712, "model_name": "Qwen/Qwen3-Embedding-0.6B"}},
    {"row": {"task_name": "SciFact", "split": "test", "language": ["fra-Latn"], "subset": "fr",
             "score": 0.401, "model_name": "Qwen/Qwen3-Embedding-0.6B"}}]}


class MediaSourceTests(unittest.TestCase):
    """Sahil 18/12: "a lot of it still seems unfinished i.e. image, video, embedding, text-to-speech"."""

    def test_arena_lists_become_scorecards_per_purpose(self):
        fetch = FakeFetch({"media/text-to-image/models/free": AA_T2I, "media/speech-to-text/models/free": AA_STT})
        recs, health = media.aa_media(fetch)
        t2i = [r for r in recs if r["purpose"] == "image"]
        self.assertEqual([(r["name"], r["value"]) for r in t2i][:2], [("GPT Image 2.6 Sunburst", 1266), ("Qwen-Image-2.1", 1045)])
        self.assertTrue(all(r["unit"] == "Elo" and not r["lower_better"] for r in t2i))
        stt = [r for r in recs if r["purpose"] == "stt"]
        self.assertEqual([(r["name"], r["value"]) for r in stt], [("Whisper Large v3", 0.0425), ("Parakeet TDT 0.6B V2", 0.0651)])
        self.assertTrue(all(r["lower_better"] for r in stt))
        status = {h["source"]: h["status"] for h in health}
        self.assertEqual(status["aa-media:text-to-image"], "ok")
        self.assertEqual(status["aa-media:image-to-video"], "failed")  # no route here: the rest still come in

    def test_word_error_rate_reads_as_word_accuracy_not_a_relative_score(self):
        """Audit 18/12: the console showed Whisper as 42.5/100 (best WER divided by its own)."""
        fetch = FakeFetch({"media/speech-to-text/models/free": AA_STT})
        recs, _ = media.aa_media(fetch)
        b = Scoreboard(recs)
        self.assertAlmostEqual(b.score("whisper-large-v3", "stt")["value"], 95.75)

    def test_open_weights_are_found_on_hugging_face_or_marked_api_only(self):
        fetch = FakeFetch({"api/models?search=Qwen-Image-2.1": SEARCH_QWEN, "api/models?search=GPT-Image-2.6": [],
                           "api/models?search=Nano-Banana-Pro": [{"id": "someone/nano-banana-pro", "downloads": 50_000,
                                                                  "pipeline_tag": "text-to-image"}]})
        cache = {}
        wanted = [{"name": "Qwen-Image-2.1", "creator": "Alibaba", "purpose": "image"},
                  {"name": "GPT Image 2.6 Sunburst", "creator": "OpenAI", "purpose": "image"},
                  {"name": "Nano Banana Pro", "creator": "Google", "purpose": "image"}]
        got = media.open_weights(fetch, wanted, cache, NOW.timestamp())
        self.assertEqual(got["Qwen-Image-2.1"]["repo"], "Qwen/Qwen-Image-2.1")  # the maker's own repo first
        self.assertIsNone(got["GPT Image 2.6 Sunburst"])
        self.assertIsNone(got["Nano Banana Pro"])  # a look-alike repo by a stranger is not the model (live run 13)
        calls = len(fetch.calls)
        media.open_weights(fetch, wanted[:1], cache, NOW.timestamp() + 3600)
        self.assertEqual(len(fetch.calls), calls)  # cached

    def test_a_known_repackager_proves_open_weights(self):
        fetch = FakeFetch({"api/models?search=FLUX.2-klein-9B": [{"id": "Comfy-Org/Flux-2-Klein-9B", "downloads": 9,
                                                                   "pipeline_tag": "text-to-image"}]})
        got = media.open_weights(fetch, [{"name": "FLUX.2 [klein] 9B", "creator": "Black Forest Labs",
                                          "purpose": "image"}], {}, NOW.timestamp())
        self.assertEqual(got["FLUX.2 [klein] 9B"]["repo"], "Comfy-Org/Flux-2-Klein-9B")

    def test_a_repo_name_may_only_add_packaging_words(self):
        """Live run 14: 'FLUX 3 Image' matched 'flux-3-image-klein-comfy', 'Rumble-2' matched 'Rumble-2-Flash'."""
        fetch = FakeFetch({
            "api/models?search=FLUX-3-Image": [{"id": "black-forest-labs/flux-3-image-klein-comfy", "downloads": 9}],
            "api/models?search=Rumble-2": [{"id": "Reson8/Rumble-2-Flash", "downloads": 9}],
            "api/models?search=FLUX.2-klein-9B": [{"id": "unsloth/FLUX.2-klein-9B-GGUF", "downloads": 9}],
            "api/models?search=Voxtral-Small": [{"id": "mistralai/Voxtral-Small-24B-2507", "downloads": 9}]})
        got = media.open_weights(fetch, [{"name": "FLUX 3 Image", "creator": "Black Forest Labs", "purpose": "image"},
                                         {"name": "Rumble-2", "creator": "Reson8", "purpose": "stt"},
                                         {"name": "FLUX.2 [klein] 9B", "creator": "Black Forest Labs", "purpose": "image"},
                                         {"name": "Voxtral Small", "creator": "Mistral", "purpose": "stt"}], {}, NOW.timestamp())
        self.assertIsNone(got["FLUX 3 Image"])
        self.assertIsNone(got["Rumble-2"])
        self.assertEqual(got["FLUX.2 [klein] 9B"]["repo"], "unsloth/FLUX.2-klein-9B-GGUF")
        self.assertEqual(got["Voxtral Small"]["repo"], "mistralai/Voxtral-Small-24B-2507")

    def test_media_fit_uses_the_files_when_the_size_is_not_listed(self):
        variants = [{"label": "Q8_0", "gb": 21.8}, {"label": "Q4_K_M", "gb": 12.1}, {"label": "BF16", "gb": 41.0}]
        self.assertEqual(media.media_fit(None, 18, variants), "fits at Q4_K_M (12.1 GB)")
        self.assertEqual(media.media_fit(None, 6, variants), None)
        self.assertEqual(media.media_fit(None, 18, [{"label": "safetensors", "gb": 16.9}]), "fits as published (16.9 GB)")

    def test_the_main_model_file_sets_the_size_not_the_whole_repo(self):
        """Live run 16: 'FLUX 3 Image Klein' showed as 93.7 GB because a ComfyUI repo holds several precisions plus
        the text encoder and VAE; a diffusers repo keeps the model under transformer/."""
        comfy = [{"rfilename": "split_files/diffusion_models/flux3_klein_bf16.safetensors", "size": 18_200_000_000},
                 {"rfilename": "split_files/diffusion_models/flux3_klein_fp8_scaled.safetensors", "size": 9_100_000_000},
                 {"rfilename": "split_files/text_encoders/qwen3_8b.safetensors", "size": 16_400_000_000},
                 {"rfilename": "split_files/vae/flux3_vae.safetensors", "size": 300_000_000}]
        self.assertEqual(media.main_model_variants(comfy), [{"label": "bf16", "gb": 18.2}, {"label": "fp8", "gb": 9.1}])
        self.assertEqual(media.media_fit(None, 18, media.main_model_variants(comfy), runtime_8bit=True), "fits at fp8 (9.1 GB)")
        diffusers = [{"rfilename": f"transformer/diffusion_pytorch_model-0000{i}-of-00003.safetensors", "size": 8_000_000_000}
                     for i in (1, 2, 3)] + [{"rfilename": "text_encoder/model.safetensors", "size": 16_000_000_000},
                                            {"rfilename": "vae/diffusion_pytorch_model.safetensors", "size": 200_000_000}]
        self.assertEqual(media.main_model_variants(diffusers), [{"label": "main model", "gb": 24.0}])
        self.assertIsNone(media.main_model_variants([{"rfilename": "model.safetensors", "size": 1_000_000_000}]))
        # a whole-repo total is described as what it is, not as the model's size
        self.assertEqual(media.near_reason(None, 18, [{"label": "safetensors", "gb": 302.0}]),
                         "too big: its repo holds 302.0 GB of weight files")

    def test_arena_records_keep_the_maker(self):
        fetch = FakeFetch({"media/text-to-image/models/free": {"data": [dict(AA_T2I["data"][1], model_creator={"name": "Alibaba"})]}})
        recs, _ = media.aa_media(fetch)
        self.assertEqual(recs[0]["creator"], "Alibaba")

    def test_embedding_results_keep_english_rows_per_task(self):
        fetch = FakeFetch({"datasets-server.huggingface.co/filter": MTEB_ROWS})
        recs, row = media.mteb(fetch, ["Qwen/Qwen3-Embedding-0.6B"], {}, NOW.timestamp())
        self.assertNotIn("%20IN%20", fetch.calls[0])  # the datasets server rejects IN with HTTP 422 (live run 13)
        got = {r["sub"]: r["value"] for r in recs}
        self.assertEqual(got, {"STSBenchmark": 88.6, "SciFact": 71.2})
        self.assertTrue(all(r["purpose"] == "embeddings" and r["source"] == "mteb" for r in recs))
        self.assertEqual(row["status"], "ok")
        json.dumps(recs)

    def test_square_brackets_name_a_model_not_a_setting(self):
        from model_radar.scores import family_key
        self.assertEqual(family_key(media.media_name("FLUX.2 [klein] 9B")), "flux-2-klein-9b")
        self.assertNotEqual(family_key("FLUX.2 [dev] Turbo"), family_key("FLUX.2 [pro]"))
        self.assertEqual(media.media_name("Parakeet TDT 0.6B V2, NVIDIA"), "Parakeet TDT 0.6B V2")
        self.assertEqual(media.media_name("Ideogram 4.0 (Quality)"), "Ideogram 4.0")

    def test_media_fit_uses_the_slot_budget(self):
        """Live run 15: repo file totals include text encoders and duplicate copies (FLUX.2 klein 9B: 52.9 GB of
        files for 9.1B parameters), so the parameter count decides when it is known; 4-bit is never assumed."""
        self.assertEqual(media.media_fit(9_000_000_000, 18), "fits at 16-bit (18.0 GB)")
        # ComfyUI loads any image or video model at 8-bit; other runtimes need a published 8-bit build
        self.assertEqual(media.media_fit(9_078_581_248, 18, [{"label": "safetensors", "gb": 52.9}], runtime_8bit=True),
                         "fits at 8-bit (9.1 GB), loaded as fp8")
        self.assertIsNone(media.media_fit(9_078_581_248, 18, [{"label": "safetensors", "gb": 52.9}]))
        self.assertIsNone(media.media_fit(20_000_000_000, 18, runtime_8bit=True))  # 20 GB even at 8-bit
        self.assertEqual(media.media_fit(20_000_000_000, 18, [{"label": "Q4_K_M", "gb": 12.1}]), "fits at Q4_K_M (12.1 GB)")
        self.assertEqual(media.media_fit(None, 18), "size unknown")


if __name__ == "__main__":
    unittest.main()
