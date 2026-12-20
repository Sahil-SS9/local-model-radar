"""Rules that sort a model item into alert / test / watch / ignore.

Reporting only: nothing here tests, downloads or switches anything. "test" means "worth testing when
Sahil turns testing on", not "will be tested".
"""
import re
from datetime import datetime

from model_radar.scores import SIZE_RE, bits_for, family_key, is_partial, item_family, retention, size_from_name

ORDER = {"ignore": 0, "watch": 1, "test": 2, "alert": 3}
MODALITY = {
    "text-generation": "llm", "image-text-to-text": "llm", "text2text-generation": "llm",
    "feature-extraction": "embedding", "sentence-similarity": "embedding", "text-ranking": "embedding",
    "automatic-speech-recognition": "stt",
    "text-to-speech": "tts",
    "text-to-image": "image", "image-to-image": "image",
    "image-to-video": "video", "text-to-video": "video", "image-text-to-video": "video",
}
LLM_BITS = (6, 4.5, 3.5, 3.0, 2.5, 2.0)  # highest that fits wins, if it keeps the quality floor
OTHER_BITS = (16, 8)
BASE_RE = re.compile(r"(?i)(?:^|[-_.])base(?:$|[-_.])")
DERIVED = {"quantized", "finetune", "merge", "adapter"}
LLM_HINT_TAGS = {"gguf", "exl3", "exl2", "awq", "gptq", "mlx", "text-generation-inference"}


def _cap(disposition, ceiling):
    return disposition if ORDER[disposition] <= ORDER[ceiling] else ceiling


def modality_of(item):
    tag = item.get("pipeline_tag")
    if tag in MODALITY:
        return MODALITY[tag], False
    if tag is None:
        name = (item.get("id") or "").split("/")[-1]
        if SIZE_RE.search(name) or set(item.get("tags") or []) & LLM_HINT_TAGS:
            return "llm", True
    return None, False


def unserved_format(item, modality):
    """Formats none of our engines (vLLM, TensorFold, llama.cpp, ComfyUI) serve."""
    name = (item.get("id") or "").split("/")[-1]
    tags = set(item.get("tags") or [])
    if "mlx" in tags or item.get("author") == "mlx-community" or re.search(r"(?i)(^|[-_.])mlx($|[-_.])", name):
        return "MLX (Apple only)"
    if "bitsandbytes" in tags or re.search(r"(?i)bnb[-_]?(4|8)bit", name):
        return "bitsandbytes"
    if modality == "llm" and ({"onnx", "openvino", "coreml"} & tags or re.search(r"(?i)(onnx|openvino|coreml)", name)):
        return "ONNX/OpenVINO/CoreML"
    return None


def licence_class(licence, cfg):
    if not licence:
        return "unknown"
    low = str(licence).lower()
    if any(marker in low for marker in cfg["licences"]["noncommercial_markers"]):
        return "non-commercial"
    if low in cfg["licences"]["permissive"]:
        return "ok"
    return "unknown"


def capacity_targets(slots, modality, cfg):
    """Group slots by what limits them: a slot budget, or the room on its box."""
    targets = {}
    for s in slots:
        if s.get("modality") != modality:
            continue
        box = cfg["boxes"][s["box"]]
        if s.get("budget_gb") is not None:
            key, cap = s["id"], s["budget_gb"]
        else:
            key, cap = s["box"], box["weights_gb"]
        t = targets.setdefault(key, {"cap": cap, "min_bits": box.get("min_bits", 0), "slots": []})
        t["slots"].append(s["id"])
    return targets


def fit_one(cap, ladder, params, variants, floor, llm=True):
    """Largest build that fits the room and, for language models, keeps the quality floor."""
    if variants:
        best = None
        for v in sorted(variants, key=lambda x: x["gb"]):
            if v["gb"] > cap:
                continue
            bits = bits_for(v["label"], v["gb"], params) if llm else None
            if bits is not None and retention(bits, params) < floor:
                continue
            best = v
        return f"{best['label']} ({best['gb']:.1f} GB)" if best else None
    if params:
        for bits in ladder:
            gb = params * bits / 8 / 1e9
            if gb <= cap and (not llm or retention(bits, params) >= floor):
                return f"~{bits:g}-bit est ({gb:.1f} GB)"
    return None


def proven_fits(item, proven, base_params=None, variants=None):
    """Published recipes that run this model, per box: [{bits, offload, tok_s, url}]. A plain set of boxes
    (older callers) means recipes whose bit width is not stated."""
    fam = item_family(item, base_params, variants) or ""
    out = {}
    for key, boxes in (proven or {}).items():
        if not key or not (fam == key or fam.startswith(key + "-")):
            continue
        if isinstance(boxes, dict):
            for box, recs in boxes.items():
                out.setdefault(box, []).extend(recs)
        else:
            for box in boxes:
                out.setdefault(box, []).append({"bits": None, "offload": False})
    return out


def recipe_fit(recs, cap_gb, params, floor, llm=True):
    """How a published recipe runs a model on one box: (text, low_bit, offload). The best stated bit width
    counts; with none stated, the most bits that fit the box's room for weights stands in (an upper bound)."""
    offload = any(r.get("offload") for r in recs)
    stated = [r["bits"] for r in recs if r.get("bits")]
    if offload and not stated:
        return "published recipe with experts in system RAM (slower)", False, True
    if stated:
        bits = max(stated)
        text = f"published recipe at {f'{bits:.2f}'.rstrip('0').rstrip('.')} bits"
    elif params and llm:
        bits = cap_gb * 8e9 / params
        text = f"published recipe; to fit it can use at most ~{bits:.1f} bits"
    else:
        return "proven by a published recipe (bits not stated)", False, offload
    if offload:
        text += ", experts in system RAM (slower)"
    low = llm and retention(bits, params) < floor
    return text + (" (below the quality floor)" if low else ""), low, offload


EARLY_DAYS = 2  # an upload this young has not had time to earn likes: re-checked daily for a week


def _too_early(item, now_ts):
    if not now_ts or not item.get("created_at"):
        return False
    try:
        created = datetime.fromisoformat(str(item["created_at"]).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return False
    return now_ts - created < EARLY_DAYS * 86400


def classify_model(item, cfg, slots, watch, variants=None, base_params=None, scoreboard=None, proven=None,
                   best_known=None, now_ts=None):
    reasons, flags = [], []
    name = (item.get("id") or "").split("/")[-1]
    author = item.get("author")
    modality, guessed = modality_of(item)
    if guessed:
        flags.append("task-guessed")

    def out(disposition, candidates=(), fit=None):
        return {"disposition": disposition, "slots": list(candidates), "reasons": reasons, "flags": flags,
                "fit": fit or {}, "modality": modality}

    if modality is None:
        reasons.append(f"no slot for task {item.get('pipeline_tag') or 'unknown'}")
        return out("ignore")
    if BASE_RE.search(name):
        reasons.append("base pretraining checkpoint, not a serving model")
        return out("ignore")
    fmt = unserved_format(item, modality)
    if fmt:
        reasons.append(f"format our engines do not serve ({fmt})")
        return out("ignore")
    lic = licence_class(item.get("licence"), cfg)
    if lic == "non-commercial":
        flags.append("non-commercial-licence")
        if modality in cfg["licences"].get("strict_slots", []):
            reasons.append(f"licence {item.get('licence')} is non-commercial; the {modality} slot needs a "
                           "commercial-safe licence")
            return out("ignore")
    elif lic == "unknown":
        flags.append("licence-check")

    relation = item.get("base_relation") if item.get("base_relation") in DERIVED else None
    bases = list(item.get("base_models") or [])
    real_params = item.get("params")
    if relation == "quantized":
        # Quant repos report packed tensor counts (often a fraction of the real size), so use the base model's size.
        known = [b for b in (base_params or {}).values() if b]
        real_params = max(known) if known else None
    params = real_params or size_from_name(name) or (
        size_from_name(bases[0].split("/")[-1]) if relation == "quantized" and bases else None)
    v = variants or {}
    if v.get("has_pickle") and not v.get("has_safe") and not v.get("has_gguf"):
        flags.append("pickle-only")
    if item.get("custom_code"):
        flags.append("remote-code")
    if item.get("gated"):
        flags.append("gated")
    if base_params and real_params and relation in ("finetune", "merge"):
        for b in bases:
            bp = base_params.get(b)
            if bp and not 0.6 <= real_params / bp <= 1.3:
                flags.append("param-mismatch")
                reasons.append(f"{real_params / 1e9:.1f}B parameters against {bp / 1e9:.1f}B in its base {b}: "
                               "inspect files before trusting it")
                break

    if is_partial(item, base_params, variants):
        flags.append("partial-model")
        reasons.append("part of a model (encoder, draft head or cut-down layers), not a whole model")

    is_quant_repo = relation == "quantized" or bool(v.get("has_gguf"))
    vlist = v.get("variants") if is_quant_repo and v.get("variants") else None
    if not vlist and not real_params:
        flags.append("size-from-name" if params else "size-unknown")
    targets = capacity_targets(slots, modality, cfg)
    ladder = LLM_BITS if modality == "llm" else OTHER_BITS
    fit, candidates = {}, []
    if params or vlist:
        for key in sorted(targets, key=lambda k: k == "spark_pair"):
            if key == "spark_pair" and "spark" in fit:
                continue
            t = targets[key]
            f = fit_one(t["cap"], ladder, params, vlist, cfg.get("quant_quality_floor", 0.97), modality == "llm")
            if f:
                fit[key] = f
                candidates.extend(t["slots"])
    elif modality != "llm":
        candidates = [sid for key, t in targets.items() if key != "spark_pair" for sid in t["slots"]]
    size_unknown = not params and not vlist
    floor = cfg.get("quant_quality_floor", 0.97)
    for box, recs in sorted(proven_fits(item, proven, base_params, variants).items()):
        if box in targets and box not in fit:  # a published recipe running it on this box beats the size maths
            text, low, offload = recipe_fit(recs, targets[box]["cap"], params, floor, modality == "llm")
            fit[box] = text
            candidates.extend(s for s in targets[box]["slots"] if s not in candidates)
            if "proven-fit" not in flags:
                flags.append("proven-fit")
            if low:
                flags.append(f"low-bit-fit:{box}")
            if offload:
                flags.append(f"offload-fit:{box}")
            size_unknown = False
    if "spark" in fit and "spark_pair" in fit:  # one Spark is enough, so pair mode is not a real option
        fit.pop("spark_pair")
        candidates = [c for c in candidates if c != "pair"]

    incumbents = {s["base_repo"]: s for s in slots if s.get("base_repo")}
    inc_slots = [incumbents[b]["id"] for b in bases if b in incumbents]
    candidates = [s for s in inc_slots if s in candidates] + [s for s in candidates if s not in inc_slots]
    labs, quants = set(watch.get("hf_labs", [])), set(watch.get("hf_quantisers", []))
    is_lab, is_quant = author in labs, author in quants
    trusted = bool(item.get("trusted"))
    likes, downloads = item.get("likes") or 0, item.get("downloads") or 0
    tr = cfg["traction"]

    # Download counts are inflated by mirrors and bots, so they only count alongside some likes.
    hot = likes >= tr["min_likes"] or (downloads >= tr["min_downloads"] and likes >= tr.get("min_likes_with_downloads", 0))
    if not candidates and size_unknown:
        if is_lab or is_quant or inc_slots or trusted or hot:
            reasons.append("size unknown: check the repo before deciding where it could run")
            return out("watch", (), fit)
        reasons.append("size unknown and low signal")
        if _too_early(item, now_ts):
            flags.append("too-early")
        return out("ignore", (), fit)
    if not candidates:
        if is_lab or is_quant or inc_slots or trusted:
            reasons.append("too big for our boxes even at aggressive quantisation; watch for recipes")
            return out("watch", (), fit)
        reasons.append("does not fit any of our boxes")
        return out("ignore", (), fit)
    if candidates == ["pair"]:
        disposition = "watch"
        reasons.append("fits only across both Sparks (pair link not yet proven)")
    elif is_lab and relation is None:
        disposition = "alert"
        reasons.append(f"new release from {author}")
    elif inc_slots and (is_quant or is_lab or trusted or likes >= tr["incumbent_derivative_min_likes"]):
        disposition = "test"
        labels = ", ".join(incumbents[b]["label"] for b in bases if b in incumbents)
        reasons.append(f"new {relation or 'variant'} of the {labels} model"
                       + (f" from trusted quantiser {author}" if is_quant else ""))
    elif inc_slots and not hot:
        reasons.append("low-signal variant of a current model (stranger, little traction)")
        if _too_early(item, now_ts):
            flags.append("too-early")
        return out("ignore", candidates, fit)
    elif is_lab:
        disposition = "watch"
        reasons.append(f"new upload from watched lab {author}")
    elif is_quant and hot:
        disposition = "watch"
        reasons.append(f"new upload from trusted quantiser {author} with traction ({likes} likes)")
    elif trusted:
        disposition = "watch"
        reasons.append("shared by a trusted person")
    elif hot:
        disposition = "watch"
        reasons.append(f"trending ({likes} likes, {downloads} downloads)")
    else:
        reasons.append("low signal: unknown author and little traction")
        if _too_early(item, now_ts):
            flags.append("too-early")
        return out("ignore", candidates, fit)

    if "pickle-only" in flags:
        disposition = _cap(disposition, "watch")
        reasons.append("pickle-only weights: unsafe to load")
    if "param-mismatch" in flags:
        disposition = _cap(disposition, "watch")
    if lic == "non-commercial":
        disposition = _cap(disposition, "watch")
        reasons.append(f"non-commercial licence ({item.get('licence')})")
    if size_unknown or "partial-model" in flags:
        disposition = _cap(disposition, "watch")
    if scoreboard is not None:
        return _benchmark_gate(item, cfg, slots, scoreboard, best_known, disposition, candidates, fit, out,
                               reasons, flags, base_params, variants)
    return out(disposition, candidates, fit)


def _benchmark_gate(item, cfg, slots, board, best_known, disposition, candidates, fit, out, reasons, flags,
                    base_params=None, variants=None):
    """Drop what is beaten in every slot it fits; only a proven win (2+ sources) can be worth testing."""
    bcfg = cfg.get("benchmarks", {})
    margin = bcfg.get("margin", 3.0)
    gap = bcfg.get("one_source_gap")
    by_id = {s["id"]: s for s in slots}
    fam = board.match(item_family(item, base_params, variants))
    if fam is None:
        flags.append("no-benchmark")
        reasons.append("no benchmark yet")
        result = out(_cap(disposition, "watch"), candidates, fit)
        result["benchmark"] = {"family": None}
        return result
    kept, proven_win, detail = [], False, {}
    for sid in candidates:
        slot = by_id[sid]
        weights = slot.get("purposes") or {}
        if not weights:
            kept.append(sid)
            continue
        inc = board.match(family_key(slot.get("benchmark_family") or "")) if slot.get("benchmark_family") else None
        if inc == fam:
            detail[sid] = {"vs_current": "same model", "best": None}
            kept.append(sid)
            proven_win = True  # a new build of what already runs there
            continue
        v_inc = board.compare(fam, inc, weights, margin, gap) if inc else {"verdict": "insufficient"}
        best = (best_known or {}).get(sid)
        v_best = (board.compare(fam, best, weights, margin, gap) if best and best not in (fam, inc)
                  else {"verdict": "insufficient"})
        detail[sid] = {"vs_current": v_inc["verdict"], "vs_best": v_best["verdict"], "best": best,
                       "diff": v_inc.get("diff") if v_inc.get("diff") is not None else v_best.get("diff")}
        if {"below", "below-one-source"} & {v_inc["verdict"], v_best["verdict"]}:
            continue
        kept.append(sid)
        if v_inc["verdict"] == "beats":
            proven_win = True
    if not kept:
        strong = any("below" in (d.get("vs_current"), d.get("vs_best")) for d in detail.values())
        flags.append("outclassed" if strong else "dropped-on-one-source")
        reasons.append(("outclassed in every slot it fits: " if strong else
                        "dropped on one source (well behind, nothing says otherwise): ") + "; ".join(
            f"{sid} by {'the current model' if d.get('vs_current', '').startswith('below') else d.get('best')}"
            + (f" ({d['diff']:+.0f})" if d.get("diff") is not None else "") for sid, d in detail.items()))
        result = out("ignore", (), fit)
    else:
        if ORDER[disposition] >= ORDER["test"] and not proven_win:
            disposition = "watch"
            reasons.append("benchmarks do not show it beating the current model yet")
        result = out(disposition, kept, fit)
    result["benchmark"] = {"family": fam, "slots": detail}
    return result
