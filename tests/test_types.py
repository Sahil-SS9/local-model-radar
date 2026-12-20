import unittest

from model_radar.types import TYPES, model_type


class ModelTypeTests(unittest.TestCase):
    """Sahil 18/12: "clearly filter and switch between model type i.e. image, video, classifiers, llm model"."""

    def t(self, **item):
        item.setdefault("id", "lab/model")
        return model_type(item)

    def test_hugging_face_tasks_map_to_types(self):
        cases = {"text-generation": "llm", "image-text-to-text": "llm", "any-to-any": "llm", "text-to-image": "image",
                 "image-to-image": "image", "image-to-video": "video", "text-to-video": "video",
                 "automatic-speech-recognition": "stt", "text-to-speech": "tts", "feature-extraction": "embeddings",
                 "sentence-similarity": "embeddings", "text-ranking": "embeddings", "text-classification": "classifier",
                 "depth-estimation": "vision", "image-segmentation": "vision", "graph-ml": "other",
                 "reinforcement-learning": "other", "audio-to-audio": "audio"}
        for tag, want in cases.items():
            self.assertEqual(self.t(pipeline_tag=tag)["type"], want, tag)

    def test_multimodal_language_models_say_what_they_see(self):
        self.assertEqual(self.t(pipeline_tag="image-text-to-text")["sees"], ["images"])
        self.assertEqual(self.t(pipeline_tag="text-generation")["sees"], [])

    def test_untagged_quant_of_a_language_model_is_a_language_model(self):
        r = self.t(id="bartowski/Qwen4-35B-A3B-GGUF", tags=["gguf"], base_models=["Qwen/Qwen4-35B-A3B"])
        self.assertEqual(r["type"], "llm")
        self.assertEqual(self.t(id="someone/Example-27B-v2-EXL3-3.5bpw", tags=["exl3"])["type"], "llm")

    def test_tags_and_names_identify_untagged_media_models(self):
        self.assertEqual(self.t(id="city96/FLUX.3-dev-gguf", tags=["gguf", "diffusers"])["type"], "image")
        self.assertEqual(self.t(id="Wan-AI/Wan2.5-I2V-14B")["type"], "video")
        self.assertEqual(self.t(id="nvidia/parakeet-tdt-0.6b-v4")["type"], "stt")
        self.assertEqual(self.t(id="hexgrad/Kokoro-82M-v2")["type"], "tts")
        self.assertEqual(self.t(id="BAAI/bge-reranker-v3")["type"], "embeddings")

    def test_guards_and_routers_are_classifiers_even_when_tagged_as_text_generation(self):
        self.assertEqual(self.t(id="meta-llama/Llama-Guard-5-8B", pipeline_tag="text-generation")["type"], "classifier")

    def test_base_model_name_decides_for_an_untagged_derivative(self):
        r = self.t(id="anon/my-merge-v2", base_models=["black-forest-labs/FLUX.3-dev"])
        self.assertEqual(r["type"], "image")

    def test_computer_vision_tag_is_vision(self):
        self.assertEqual(self.t(id="google/gmr-v4", tags=["tflite", "3d", "computer-vision"])["type"], "vision")

    def test_every_type_has_a_label(self):
        for key in ("llm", "image", "video", "stt", "tts", "audio", "embeddings", "classifier", "vision", "other"):
            self.assertIn(key, TYPES)


if __name__ == "__main__":
    unittest.main()
