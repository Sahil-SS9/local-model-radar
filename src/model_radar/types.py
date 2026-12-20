"""Model types for filtering (Sahil 18/12: "clearly filter and switch between model type i.e. image, video,
classifiers, llm model etc").

Order of evidence: a guard/router name, then the Hugging Face task, then tags, then the model's own name, then its
base model's name. Untagged quants of language models are the common case, so size-and-format names fall back to
"llm" only when nothing points at another type.
"""
import re

TYPES = {
    "llm": "Language models",
    "image": "Image generation",
    "video": "Video generation",
    "stt": "Speech to text",
    "tts": "Text to speech",
    "audio": "Other audio",
    "embeddings": "Embeddings & rerankers",
    "classifier": "Classifiers & guards",
    "vision": "Vision (depth, detection)",
    "other": "Other",
}

TASKS = {
    "text-generation": "llm", "text2text-generation": "llm", "conversational": "llm", "image-text-to-text": "llm",
    "visual-question-answering": "llm", "video-text-to-text": "llm", "audio-text-to-text": "llm", "any-to-any": "llm",
    "text-to-image": "image", "image-to-image": "image", "unconditional-image-generation": "image",
    "text-to-video": "video", "image-to-video": "video", "video-to-video": "video",
    "automatic-speech-recognition": "stt",
    "text-to-speech": "tts", "text-to-audio": "tts",
    "audio-to-audio": "audio", "audio-classification": "audio", "voice-activity-detection": "audio",
    "feature-extraction": "embeddings", "sentence-similarity": "embeddings", "text-ranking": "embeddings",
    "text-classification": "classifier", "token-classification": "classifier", "zero-shot-classification": "classifier",
    "image-classification": "vision", "object-detection": "vision", "image-segmentation": "vision",
    "depth-estimation": "vision", "image-feature-extraction": "vision", "zero-shot-image-classification": "vision",
    "mask-generation": "vision", "keypoint-detection": "vision",
}
SEES = {"image-text-to-text": ["images"], "visual-question-answering": ["images"], "video-text-to-text": ["video"],
        "audio-text-to-text": ["audio"], "any-to-any": ["images", "audio"]}

CLASSIFIER_NAME = re.compile(r"(?i)(?<![a-z])(guard|guardian|shield|classifier|reward-?model|router|moderation)(?![a-z])")
NAME_RULES = [  # (type, pattern) checked in order against the repo name, then the base model's name
    ("embeddings", r"(?<![a-z])(embed(ding)?s?|rerank(er)?|bge|e5|gte|colbert|nomic-embed)(?![a-z])"),
    ("stt", r"(?<![a-z])(whisper|parakeet|canary|asr|transcri(be|ption)|speech-?recognition|sensevoice)(?![a-z])"),
    ("tts", r"(?<![a-z])(tts|kokoro|chatterbox|orpheus|xtts|fish-?speech|vibevoice|f5|dia|voxcpm|zonos|cosyvoice)(?![a-z])"),
    ("video", r"(?<![a-z])(wan\d|wan-|hunyuan-?video|ltx|cogvideo|mochi|skyreels|i2v|t2v|video)(?![a-z])"),
    ("image", r"(?<![a-z])(flux|sdxl|sd3|stable-?diffusion|hidream|qwen-?image|krea|ideogram|kolors|sana|lumina|"
              r"auraflow|chroma|pixart|playground|t2i|text-to-image)(?![a-z])"),
]
IMAGE_TAGS = {"diffusers", "text-to-image", "image-to-image", "stable-diffusion", "flux"}
TAG_TYPES = {"computer-vision": "vision", "depth": "vision", "speech-recognition": "stt", "tts": "tts",
             "text-to-video": "video", "embeddings": "embeddings", "reranker": "embeddings"}
LLM_HINTS = re.compile(r"(?i)(\d+(\.\d+)?b(?![a-z])|a\d+b|instruct|chat|coder|gguf|exl[23]|nvfp4|mxfp4|awq|gptq|fp8|"
                       r"\d(\.\d+)?bpw|moe|qwen|glm|deepseek|llama|mistral|gemma|nemotron|phi|granite|inkling|kimi|"
                       r"minimax|hermes|example-27b|darwin|example-aux)")


def _name(repo):
    return (repo or "").split("/")[-1].lower().replace("_", "-")


def model_type(item):
    """{"type": key, "label": text, "sees": [...], "why": short reason} for a Hugging Face model item."""
    repo = item.get("id") or item.get("title") or ""
    name = _name(repo)
    bases = [_name(b) for b in (item.get("base_models") or [])]
    tag = item.get("pipeline_tag")
    tags = {str(t).lower() for t in item.get("tags") or []}

    def out(kind, why):
        return {"type": kind, "label": TYPES[kind], "sees": list(SEES.get(tag, [])) if kind == "llm" else [],
                "why": why}

    if CLASSIFIER_NAME.search(name):
        return out("classifier", "name says guard, router or classifier")
    if tag in TASKS:
        return out(TASKS[tag], f"Hugging Face task {tag}")
    for t in sorted(tags):
        if t in TASKS or t in TAG_TYPES:
            return out(TASKS.get(t) or TAG_TYPES[t], f"tag {t}")
    for label, source in [("name", name)] + [("base model", b) for b in bases]:
        for kind, pattern in NAME_RULES:
            if re.search(pattern, source):
                return out(kind, f"{label} looks like {TYPES[kind].lower()}")
        if tags & IMAGE_TAGS and label == "name":
            return out("image", "diffusers tags")
    if LLM_HINTS.search(name) or any(LLM_HINTS.search(b) for b in bases):
        return out("llm", "size, format or family name of a language model")
    return out("other", "no task, tag or name to go on")
