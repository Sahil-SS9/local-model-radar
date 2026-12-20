"""Media, speech and embedding scorecards (Sahil 18/12: "a lot of it still seems unfinished i.e. image, video,
embedding, text-to-speech").

- Artificial Analysis arenas (free API, credit required): image, image editing, text-to-video, image-to-video and
  text-to-speech as Elo ratings (higher is better); speech-to-text as a word error rate (lower is better).
- MTEB results (Hugging Face dataset, read through the datasets server, one filtered query per model): English
  rows of a fixed set of core tasks; each task is its own list, so models are compared on the tasks they share.
- Open weights: an arena name counts as local-able when a Hugging Face repo matches it; the rest are API-only.
Read-only GETs; one failing source never stops the others.
"""
import re
import urllib.parse

from model_radar.scores import family_key

AA_MEDIA = {"text-to-image": "image", "image-editing": "image_edit", "text-to-video": "video_t2v",
            "image-to-video": "video_i2v", "text-to-speech": "tts", "speech-to-text": "stt"}
AA_URL = "https://artificialanalysis.ai/api/v2/media/{}/models/free"
MTEB_TASKS = ["STSBenchmark", "SICK-R", "BIOSSES", "SciFact", "ArguAna", "NFCorpus", "FiQA2018", "TRECCOVID",
              "Banking77Classification", "ImdbClassification", "EmotionClassification", "TwentyNewsgroupsClustering.v2",
              "MedrxivClusteringS2S.v2", "AskUbuntuDupQuestions", "SciDocsRR", "SprintDuplicateQuestions",
              "TwitterSemEval2015", "SummEvalSummarization.v2"]
MTEB_URL = "https://datasets-server.huggingface.co/filter?dataset=mteb/results&config=default&split=train&where={}&offset=0&length=100"
HF_SEARCH = "https://huggingface.co/api/models?search={}&limit=8&sort=downloads&direction=-1"
ENGLISH = {"default", "en", "en-en", "eng", "english"}
TTL_OPEN = 14 * 86400
TTL_MTEB = 7 * 86400


def media_name(name):
    """Arena names carry settings in brackets and a vendor after a comma: keep the model."""
    n = re.sub(r"\s*\((?:max|high|medium|low|fast|quality|pro|instant|realtime|[^)]*\d{4}[^)]*)\)\s*$", "",
               name or "", flags=re.I)
    n = re.sub(r",\s*[A-Z][\w .&-]*$", "", n)
    return re.sub(r"\s+", " ", n).strip()


def aa_media(fetch):
    """Every Artificial Analysis media arena as scorecard records; returns (records, health rows)."""
    records, health = [], []
    for ep, purpose in AA_MEDIA.items():
        try:
            rows = fetch.get_json(AA_URL.format(ep)).get("data") or []
        except Exception as exc:
            health.append({"source": f"aa-media:{ep}", "status": "failed", "count": 0, "detail": str(exc)[:120]})
            continue
        got = 0
        for r in rows:
            stt = purpose == "stt"
            value = r.get("aa_wer_index") if stt else r.get("elo")
            if not isinstance(value, (int, float)):
                continue
            records.append({"source": "artificial-analysis", "sub": ep, "purpose": purpose, "name": media_name(r.get("name")),
                            "value": value, "lower_better": stt, "unit": "WER" if stt else "Elo", "ci": r.get("ci_95"),
                            "creator": (r.get("model_creator") or {}).get("name")})
            got += 1
        health.append({"source": f"aa-media:{ep}", "status": "ok", "count": got,
                       "detail": f"{got} models rated (Artificial Analysis {ep.replace('-', ' ')} arena)"})
    return records, health


def _search_term(name):
    toks = re.findall(r"[A-Za-z0-9.]+", re.sub(r"\[|\]", " ", media_name(name)))
    return "-".join(toks[:3])


# Words a repo name may add without naming a different model: formats, precisions, sizes, dates, packaging.
PACKAGING = re.compile(r"^(gguf|ggml|fp8|fp16|bf16|fp32|int8|int4|nf4|nvfp4|mxfp4|awq|gptq|exl2|exl3|onnx|mlx|"
                       r"safetensors|diffusers|comfy|comfyui|hf|transformers|\d+bit|\d+(\.\d+)?b|\d{4}|v\d+(\.\d+)*|"
                       r"q\d\w*|iq\d\w*|ud|turbo-lora|base|official|weights)$")


def _same_model(repo_key, want):
    """A repo names the arena model when its name is the model's name plus packaging words only.
    'flux-3-image-klein-comfy' is not 'flux-3-image' (klein is another model); 'flux-2-klein-9b-gguf' is."""
    if not repo_key or not want:
        return False
    if repo_key == want or repo_key.replace("-", "") == want.replace("-", ""):
        return True
    if repo_key.startswith(want + "-"):
        extra = repo_key[len(want) + 1:].split("-")
        return all(PACKAGING.match(t) for t in extra)
    return False


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


# Makers whose Hugging Face organisation is named differently from their arena name.
MAKER_ORGS = {"alibaba": {"qwen", "alibaba", "alibabanlp", "wanai", "alibabapai", "tongyi"},
              "blackforestlabs": {"blackforestlabs"}, "zai": {"zaiorg", "thudm", "zhipuai"},
              "zhipu": {"zaiorg", "thudm", "zhipuai"}, "tencent": {"tencent", "tencenthunyuan"},
              "bytedance": {"bytedance", "bytedanceseed", "bytedanceresearch"}, "mistral": {"mistralai"},
              "stepfun": {"stepfunai"}, "kuaishou": {"kwaivgi", "klingteam"}, "sandai": {"sandai"},
              "meta": {"facebook", "metallama"}, "ibm": {"ibmgranite"}, "minimax": {"minimaxai"},
              "deepseek": {"deepseekai"}, "kokoro": {"hexgrad"}, "hexgrad": {"hexgrad"}}
# Repackagers only republish open weights, so their copy proves the weights are open.
REPACKAGERS = {"comfyorg", "unsloth", "city96", "kijai", "lmstudiocommunity", "ggmlorg", "mlxcommunity",
               "onnxcommunity", "bartowski", "quantstack", "gguforg"}


def _maker_owns(owner, creator):
    o, c = _norm(owner), _norm(creator)
    if not o or not c:
        return False
    if o == c or (len(c) >= 4 and (o.startswith(c) or c.startswith(o) and len(o) >= 4)):
        return True
    return any(o in orgs for key, orgs in MAKER_ORGS.items() if c.startswith(key) or key.startswith(c))


def open_weights(fetch, wanted, cache, now_ts):
    """{name: {"repo", "downloads", "task"} or None} for arena models: open weights only when a Hugging Face repo
    matching the name is published by the model's maker or a known repackager. A look-alike repo by anyone else
    (for example a 'nano-banana-pro' demo) is not the model. Cached for two weeks in `cache`."""
    out = {}
    for w in wanted:
        name, creator = w["name"], w.get("creator")
        hit = cache.get(name)
        if hit and now_ts - float(hit.get("at", 0)) < TTL_OPEN:
            out[name] = hit.get("found")
            continue
        want = family_key(media_name(name))
        try:
            rows = fetch.get_json(HF_SEARCH.format(urllib.parse.quote(_search_term(name))))
        except Exception:
            out[name] = None
            continue
        named = [m for m in rows or [] if _same_model(family_key((m.get("id") or "").split("/")[-1]), want)]
        own = [m for m in named if _maker_owns(m["id"].split("/")[0], creator)]
        repack = [m for m in named if _norm(m["id"].split("/")[0]) in REPACKAGERS]
        pick = (own or repack or [None])[0]
        found = {"repo": pick["id"], "downloads": pick.get("downloads"), "task": pick.get("pipeline_tag"),
                 "by": "maker" if own else "repackager"} if pick else None
        cache[name] = {"at": now_ts, "found": found}
        out[name] = found
    return out


def _english(row):
    langs = {str(x).lower() for x in row.get("language") or []}
    return str(row.get("subset") or "").lower() in ENGLISH or any(x.startswith("eng") for x in langs)


def mteb(fetch, models, cache, now_ts):
    """Core-task MTEB records for each model repo; returns (records, health row). Cached per model for a week."""
    tasks = " OR ".join(f"\"task_name\"='{t}'" for t in MTEB_TASKS)  # the datasets server rejects IN (HTTP 422)
    records, failed, fresh = [], 0, 0
    for repo in models:
        hit = cache.get(repo)
        if hit and now_ts - float(hit.get("at", 0)) < TTL_MTEB:
            records.extend(hit["records"])
            fresh += 1
            continue
        where = urllib.parse.quote(f"\"model_name\"='{repo}' AND ({tasks}) AND \"split\"='test'")
        try:
            rows = [r["row"] for r in fetch.get_json(MTEB_URL.format(where)).get("rows") or []]
        except Exception:
            failed += 1
            continue
        per_task = {}
        for row in rows:
            if _english(row) and isinstance(row.get("score"), (int, float)):
                per_task.setdefault(row["task_name"], []).append(row["score"])
        recs = [{"source": "mteb", "sub": t, "purpose": "embeddings", "name": repo,
                 "value": round(100 * sum(v) / len(v), 2), "lower_better": False, "unit": "MTEB"}
                for t, v in sorted(per_task.items())]
        cache[repo] = {"at": now_ts, "records": recs}
        records.extend(recs)
    status = "ok" if not failed else ("partial" if failed < len(models) else "failed")
    return records, {"source": "mteb", "status": status, "count": len(records),
                     "detail": f"{len(models) - failed} models read ({fresh} from this week's cache), {failed} failed"}


PRECISION = re.compile(r"(?i)(nvfp4|mxfp4|fp8|fp16|bf16|fp32|int8|int4|q\d_\w+|q\d)")


def main_model_variants(siblings):
    """Sizes of the main model only, for image and video repos (live run 16: a ComfyUI repo held 93.7 GB of files
    for one small model). ComfyUI layout: each file under diffusion_models/ is one build (its precision named in
    the file). Diffusers layout: the files under transformer/ (or unet/) together are the model. None when the
    repo uses neither layout."""
    files = [(s.get("rfilename") or "", s.get("size") or 0) for s in siblings or []]
    builds = [(n, size) for n, size in files if "diffusion_models/" in n and n.endswith((".safetensors", ".gguf"))]
    if builds:
        out = {}
        for name, size in builds:
            m = PRECISION.search(name.rsplit("/", 1)[-1])
            label = m.group(1).lower() if m else "main model"
            label = "fp8" if label.startswith("fp8") else label
            out[label] = max(out.get(label, 0), size)
        return [{"label": k, "gb": round(v / 1e9, 1)} for k, v in out.items()]
    parts = [size for n, size in files if n.startswith(("transformer/", "unet/")) and n.endswith(".safetensors")]
    if parts:
        return [{"label": "main model", "gb": round(sum(parts) / 1e9, 1)}]
    return None


def media_fit(params, budget_gb, variants=None, runtime_8bit=False):
    """How a media model fits a slot's memory budget (live run 15: repo file totals include text encoders and
    duplicate copies, so they never stand in for the model's size when the parameter count is known).
    Order: the parameter count at 16-bit, then 8-bit where the runtime loads any model at 8-bit (ComfyUI for image
    and video); then the largest quant file that fits; then, only when the count is unknown, the published files.
    4-bit is never assumed. None when nothing fits."""
    quants = [v for v in variants or [] if v.get("gb") and v["label"] not in ("safetensors", "main model")]
    if params:
        if params * 2 / 1e9 <= budget_gb:
            return f"fits at 16-bit ({params * 2 / 1e9:.1f} GB)"
        if runtime_8bit and params / 1e9 <= budget_gb:
            return f"fits at 8-bit ({params / 1e9:.1f} GB), loaded as fp8"
    fitting = [v for v in quants if v["gb"] <= budget_gb]
    if fitting:
        best = max(fitting, key=lambda v: v["gb"])
        return f"fits at {best['label']} ({best['gb']:.1f} GB)"
    if params or quants:
        return None
    published = [v for v in variants or [] if v.get("gb")]
    if published:
        gb = published[0]["gb"]
        return f"fits as published ({gb:.1f} GB)" if gb <= budget_gb else None
    return "size unknown"


def near_reason(params, budget_gb, variants=None, adapter_of=None):
    """Why an open model that scores higher does not fit, in plain words."""
    if adapter_of:
        return f"an add-on to {adapter_of}: needs that model as well"
    if params:
        b16, b8 = params * 2 / 1e9, params / 1e9
        if b8 <= budget_gb:
            return f"too big: {b16:.1f} GB at 16-bit; would need 8-bit ({b8:.1f} GB), not published"
        return f"too big: {b8:.1f} GB even at 8-bit"
    quants = [v for v in variants or [] if v.get("gb") and v["label"] not in ("safetensors", "main model")]
    if quants:
        small = min(quants, key=lambda v: v["gb"])
        return f"too big: the smallest build ({small['label']}) is {small['gb']:.1f} GB"
    published = [v for v in variants or [] if v.get("gb")]
    if published:
        if published[0]["label"] == "main model":
            return f"too big: the main model is {published[0]['gb']:.1f} GB"
        return f"too big: its repo holds {published[0]['gb']:.1f} GB of weight files"
    return "size unknown"
