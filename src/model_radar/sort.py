"""Rules that sort a model item into alert / test / watch / ignore.

Reporting only: nothing here tests, downloads or switches anything. "test" means "worth testing when
Sahil turns testing on", not "will be tested".
"""
import re
from datetime import datetime

from model_radar import claims as claims_mod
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
CPU_FIT = "fits, speed unknown"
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


FORMAT_HARDWARE = {
    "MLX": ("apple", "Apple silicon"),
    "CoreML": ("apple", "Apple silicon"),
    "ONNX": ("cpu", "a CPU machine"),
    "OpenVINO": ("cpu", "a CPU machine"),
}


def restricted_format(item):
    name = (item.get("id") or "").split("/")[-1].lower()
    tags = {t.lower() for t in item.get("tags") or []}
    if "bitsandbytes" in tags or re.search(r"bitsandbytes|bnb[-_]?(4|8)bit", name):
        return "bitsandbytes"
    if "mlx" in tags or item.get("author") == "mlx-community" or re.search(r"(^|[-_.])mlx($|[-_.])", name):
        return "MLX"
    for fmt in ("CoreML", "OpenVINO", "ONNX"):
        if fmt.lower() in tags or fmt.lower() in name:
            return fmt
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
        t = targets.setdefault(key, {"cap": cap, "min_bits": box.get("min_bits", 0), "slots": [],
                                     "cpu": box.get("kind") == "cpu"})
        t["slots"].append(s["id"])
    return targets


def measured_retention(quality, build, bits):
    """Measured top-1 agreement for this exact build (repo id/revision) and quant, or None (R1 G3).

    A measurement is bound to a stable artifact identity: the same build string and the same quant bits
        (nominal or effective, exactly). Unknown identity, another build, another quant, close bits or a KL-only
    claim -> None, so the generic bit-width prior is used and clearly labelled an estimate. KL is display
    only: there is no universal KL-to-percent conversion here."""
    if not quality or not build or bits is None:
        return None
    for q in quality:
        if not isinstance(q, dict) or q.get("build") != build:
            continue
        if q.get("metric") != "top1_agreement":
            continue  # KL / other metrics: display only
        v = q.get("value")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 <= v <= 1):
            continue
        for b in (q.get("bits"), q.get("bits_effective")):
            if isinstance(b, (int, float)) and not isinstance(b, bool) and abs(b - bits) < 1e-6:
                return float(v)
    return None


def _ret(bits, params, measured):
    """Measured quality retention when a card gives it; the bit-width prior otherwise (Sahil 20/12)."""
    if measured is not None:
        got = measured(bits)
        if got is not None:
            return got
    return retention(bits, params)


def fit_one(cap, ladder, params, variants, floor, llm=True, measured=None, *, prefer_small=False):
    """Largest (smallest on CPU) build that fits and keeps the quality floor."""
    if variants:
        best = None
        for v in sorted(variants, key=lambda x: x["gb"]):
            if v["gb"] > cap:
                continue
            bits = bits_for(v["label"], v["gb"], params) if llm else None
            if bits is not None and _ret(bits, params, measured) < floor:
                continue
            best = v
            if prefer_small:
                break
        return f"{best['label']} ({best['gb']:.1f} GB)" if best else None
    if params:
        for bits in (reversed(ladder) if prefer_small else ladder):
            gb = params * bits / 8 / 1e9
            if gb <= cap and (not llm or _ret(bits, params, measured) >= floor):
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


def recipe_fit(recs, cap_gb, params, floor, llm=True, measured=None):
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
    low = llm and _ret(bits, params, measured) < floor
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


RESTRICTED_RE = re.compile(r"(?i)(uncensor|abliterat|obliterat|heretic)")
CAP_FLAGS = ("pickle-only", "partial-model", "param-mismatch", "non-commercial-licence", "restricted", "gated",
             "remote-code")


def restricted_build(item, name):
    """Uncensored, abliterated, obliterated, gated or remote-code builds: restricted manual review only."""
    if RESTRICTED_RE.search(name or ""):
        return True
    return any(RESTRICTED_RE.search(str(t)) for t in (item.get("tags") or []))


HELD_CAUSES = (("restricted", "an uncensored or abliterated build, for manual review only"),
               ("remote-code", "it needs remote code from the repo to run"),
               ("gated", "the repo is gated"),
               ("pickle-only", "it ships pickle files only"),
               ("partial-model", "it is part of a model, not a whole one"),
               ("param-mismatch", "its stated size does not match its files"),
               ("non-commercial-licence", "its licence is non-commercial"))


def held_cause(flags, candidates, size_unknown, disputed):
    """Why an upload that earned a suggestion is kept on watch, in plain words; "" when nothing holds it."""
    causes = [text for flag, text in HELD_CAUSES if flag in flags]
    if size_unknown:
        causes.append("its size is unknown")
    if candidates == ["pair"]:
        causes.append("it fits only across both Sparks")
    if disputed:
        causes.append("the sources disagree")
    return "; ".join(causes)


def eligibility_ceiling(cfg, flags, candidates, size_unknown):
    """G1: the highest disposition the eligibility facts allow. Facts only, never parsed from reason text."""
    if not candidates:
        return "ignore"
    if candidates == ["pair"] or size_unknown:
        return "watch"
    if set(CAP_FLAGS) & set(flags):
        return "watch"
    return "alert"


def classify_model(item, cfg, slots, watch, variants=None, base_params=None, scoreboard=None, proven=None,
                   best_known=None, now_ts=None, claims=None):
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
    fmt = restricted_format(item)
    if fmt == "bitsandbytes":
        reasons.append("format our engines do not serve (bitsandbytes)")
        return out("ignore")
    if fmt in FORMAT_HARDWARE:
        kind, hardware = FORMAT_HARDWARE[fmt]
        boxes = cfg["boxes"]
        legacy = bool(slots) and all(s.get("example") and boxes[s["box"]].get("example")
                                     and boxes[s["box"]].get("kind", "nvidia") == "nvidia" for s in slots)
        if legacy and (fmt == "MLX" or modality == "llm"):
            display = "MLX (Apple only)" if fmt == "MLX" else "ONNX/OpenVINO/CoreML"
            reasons.append(f"format our engines do not serve ({display})")
            return out("ignore")
        if not legacy:
            slots = [s for s in slots if boxes[s["box"]].get("kind") == kind]
            if not slots:
                reasons.append(f"{fmt} builds run on {hardware}; none of your machines is one")
                return out("ignore")
            if not any(s.get("modality") == modality for s in slots):
                reasons.append(f"{fmt} needs a {modality} slot on {hardware}; none is configured")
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
    if restricted_build(item, name):
        flags.append("restricted")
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
    quality = cfg.get("quality_claims") or []
    build = item.get("id") or ""
    measured = ((lambda bits: measured_retention(quality, build, bits)) if quality and build else None)
    if params or vlist:
        for key in sorted(targets, key=lambda k: k == "spark_pair"):
            if key == "spark_pair" and "spark" in fit:
                continue
            t = targets[key]
            f = fit_one(t["cap"], ladder, params, vlist, cfg.get("quant_quality_floor", 0.97), modality == "llm",
                        measured=measured, prefer_small=t["cpu"])
            if f:
                fit[key] = f"{f} — {CPU_FIT}" if t["cpu"] else f
                candidates.extend(t["slots"])
    elif modality != "llm":
        candidates = [sid for key, t in targets.items() if key != "spark_pair" for sid in t["slots"]]
    size_unknown = not params and not vlist
    floor = cfg.get("quant_quality_floor", 0.97)
    for box, recs in sorted(proven_fits(item, proven, base_params, variants).items()):
        if box in targets and not targets[box]["cpu"]:  # CPU fit does not claim speed or override the size maths
            text, low, offload = recipe_fit(recs, targets[box]["cap"], params, floor, modality == "llm",
                                            measured=measured)
            if box not in fit or not low:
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

    cpu_fit = any(text.endswith(CPU_FIT) for text in fit.values())
    if cpu_fit:
        reasons.append(f"CPU: {CPU_FIT}")
    incumbents = {s["base_repo"]: s for s in slots if s.get("base_repo")}
    inc_slots = [incumbents[b]["id"] for b in bases if b in incumbents]
    candidates = [s for s in inc_slots if s in candidates] + [s for s in candidates if s not in inc_slots]
    labs, quants = set(watch.get("hf_labs", [])), set(watch.get("hf_quantisers", []))
    is_lab, is_quant = author in labs, author in quants
    is_creator = author in set(watch.get("hf_creators", []))
    trusted = bool(item.get("trusted"))
    likes, downloads = item.get("likes") or 0, item.get("downloads") or 0
    tr = cfg["traction"]

    # Download counts are inflated by mirrors and bots, so they only count alongside some likes.
    hot = likes >= tr["min_likes"] or (downloads >= tr["min_downloads"] and likes >= tr.get("min_likes_with_downloads", 0))
    strong = (likes >= tr.get("strong_likes", 500) or
              (downloads >= tr.get("strong_downloads", 100000) and likes >= tr.get("strong_downloads_min_likes", 200)))
    lab_release = is_lab and relation is None and likes >= tr.get("lab_release_likes", 100)
    quant_qual = (is_quant and likes >= tr.get("quant_min_likes", 200)
                  and downloads >= tr.get("quant_min_downloads", 10000))

    if not candidates and size_unknown:
        if is_lab or is_quant or is_creator or inc_slots or trusted or hot or strong:
            reasons.append("size unknown: check the repo before deciding where it could run")
            return out("watch", (), fit)
        reasons.append("size unknown and low signal")
        if _too_early(item, now_ts):
            flags.append("too-early")
        return out("ignore", (), fit)
    if not candidates:
        if is_lab or is_quant or is_creator or trusted or strong:
            reasons.append("too big for our boxes even at aggressive quantisation; watch for recipes")
            return out("watch", (), fit)
        reasons.append("does not fit any of our boxes")
        return out("ignore", (), fit)

    if candidates == ["pair"]:
        disposition = "watch"
        reasons.append("fits only across both Sparks (pair link not yet proven)")
    elif size_unknown and (is_lab or is_quant or is_creator or trusted or hot or strong):
        # an unknown size is a reason to look only when there is a signal; a low-signal upload falls through to the
        # low-signal rules below (it used to be watched whatever its traction, which filled the watch list)
        disposition = "watch"
        reasons.append("size unknown: check the repo before deciding where it could run")
    elif is_lab and relation is None:
        disposition = "alert" if lab_release else "watch"
        if lab_release:
            flags.append("reputation")
        reasons.append(f"new release from {author}" + ("" if lab_release else
                       f" (below the lab traction threshold: {likes} likes)"))
    elif strong:
        disposition = "test"
        flags.append("traction")
        reasons.append(f"strong traction ({likes} likes, {downloads} downloads): worth testing with no benchmark yet")
    elif lab_release:
        disposition = "test"
        flags.append("reputation")
        reasons.append(f"watched lab release with traction ({likes} likes): worth testing")
    elif quant_qual:
        disposition = "test"
        flags.append("reputation")
        reasons.append(f"trusted quantiser with traction ({likes} likes, {downloads} downloads): worth testing")
    elif inc_slots and not hot:
        reasons.append("low-signal variant of a current model (stranger, little traction)")
        if _too_early(item, now_ts):
            flags.append("too-early")
        return out("ignore", candidates, fit)
    elif hot:
        disposition = "watch"
        tags = [t for t, on in ((f"watched lab {author}", is_lab), (f"trusted quantiser {author}", is_quant),
                                (f"creator {author}", is_creator), ("trusted referral", trusted)) if on]
        reasons.append(f"trending ({likes} likes, {downloads} downloads)"
                       + ("; " + ", ".join(tags) if tags else ""))
    elif is_lab or is_creator or trusted:
        disposition = "watch"
        reasons.append(f"discovery signal only (not a test): {author}")
    else:
        reasons.append("low signal: unknown author and little traction")
        if _too_early(item, now_ts):
            flags.append("too-early")
        return out("ignore", candidates, fit)

    disputed_all = False
    win_text = []  # the win sentence, so finish() can drop exactly it when a rule holds the upload back

    def finish(disposition, candidates, fit, benchmark=None, confirmed=False, recommended=None):
        """G1: apply the eligibility ceiling, the alert rule and strip misleading flags after any cap."""
        final = _cap(disposition, eligibility_ceiling(cfg, flags, candidates, size_unknown))
        if disputed_all:
            final = _cap(final, "watch")  # disputed evidence stays watch: nothing may promote it (G1)
        if final == "alert" and not confirmed:
            final = "test"  # only a confirmed independent win may retain an otherwise eligible alert
        if ORDER[final] < ORDER["test"]:
            for f in ("confirmed", "one-source", "claim-only"):
                if f in flags:
                    flags.remove(f)
            reasons[:] = [r for r in reasons if "beats the current model" not in r
                          and "ahead of the current model" not in r and r not in win_text]
            if ORDER[disposition] >= ORDER["test"]:  # it earned a suggestion and a rule holds it back: say which
                cause = held_cause(flags, candidates, size_unknown, disputed_all)
                if cause:
                    reasons.append("held on watch: " + cause)
        r = out(final, candidates, fit)
        headline = why_from(reasons, flags)
        r["why"] = f"{headline}; CPU: {CPU_FIT}" if cpu_fit and CPU_FIT not in headline else headline
        if recommended is not None:
            r["recommended_slots"] = sorted(recommended)
        if benchmark is not None:
            r["benchmark"] = benchmark
        return r

    if candidates == ["pair"] or size_unknown:
        return finish(disposition, candidates, fit)

    if scoreboard is not None:
        ev = _slot_evidence(item, cfg, slots, scoreboard, candidates, best_known, base_params, variants,
                            claims=claims)
        fam, detail, wins = ev["fam"], ev["detail"], ev["wins"]
        if fam is None:
            flags.append("no-benchmark")
            reasons.append("no benchmark yet")
        if ev["drop"]:
            flags.append(ev["drop_flag"])
            reasons.append(ev["drop_reason"])
            return finish("ignore", (), fit, {"family": fam, "slots": detail})
        if ev["disputed"]:
            reasons.append("disputed independent evidence on: " + ", ".join(sorted(ev["disputed"]))
                           + " (stays watch: no conflicting evidence may promote it)")
            disputed_all = (not wins) and set(ev["disputed"]) == set(candidates)
        if ev.get("compared") and not wins and ORDER[disposition] >= ORDER["test"] \
                and ({"traction", "reputation"} & set(flags)):
            disposition = "watch"
            reasons.append("a quality comparison exists for this model and does not show a win: the "
                           "reputation/traction fast-forward does not apply")
        if wins:
            if ORDER[disposition] < ORDER["test"]:
                disposition = "test"
            if any(v == "confirmed" for v in wins.values()):
                flags.append("confirmed")
            elif any(v == "one-source" for v in wins.values()):
                flags.append("one-source")
            elif any(v == "claim" for v in wins.values()):
                flags.append("claim-only")
            win_text.append(_win_reason(wins, detail, slots))
            reasons.insert(0, win_text[0])
        return finish(disposition, candidates, fit, {"family": fam, "slots": detail},
                      confirmed=any(v == "confirmed" for v in wins.values()), recommended=wins)
    return finish(disposition, candidates, fit)



WIN_FLAGS = ("confirmed", "one-source", "claim-only")
_HELD_PREFIX = ("held on watch: ", "a quality comparison exists", "disputed independent evidence")
_SOFT_PREFIX = ("strong traction", "watched lab release", "trusted quantiser with traction", "new release from")


def why_from(reasons, flags):
    """R5: the one-line headline decided in the grader: win reason, else reputation/traction, else the queued or
    other-build reason, else the last reason as before."""
    reasons = list(reasons or [])
    flags = flags or []
    for r in reasons:  # waiting for a place, or another build of a suggested model
        if r.startswith(("queued: ", "another build of ")):
            return r
    for r in reasons:  # held back or blocked: the reason it is not a suggestion leads, never "worth testing"
        if r.startswith(_HELD_PREFIX):
            return r
    if any(f in flags for f in WIN_FLAGS) and reasons:
        return reasons[0]
    for r in reasons:
        if r.startswith(_SOFT_PREFIX):
            return r
    return reasons[-1] if reasons else ""


def _win_reason(wins, detail, slots):
    """R4: the first reason a winning model leads with - winning slot, incumbent, margin and source."""
    by_id = {s["id"]: s for s in slots}
    order = {"confirmed": 3, "one-source": 2, "claim": 1}

    def rank(sid):
        d = detail.get(sid) or {}
        return (order.get(wins[sid], 0), float(d.get("coverage") or 0), float(d.get("steps") or 0))

    ordered = sorted(wins, key=rank, reverse=True)
    sid = ordered[0]
    slot = by_id.get(sid) or {}
    d = detail.get(sid) or {}
    label = slot.get("label") or sid
    inc = slot.get("benchmark_family") or slot.get("incumbent") or "the current model"
    diff = d.get("diff")
    pts = (f"about {abs(round(diff))} points ahead of {inc} for {label}"
           if diff is not None else f"ahead of {inc} for {label}")
    srcs = d.get("sources_list") or []
    kind = wins[sid]
    if kind == "claim":
        sentence = f"{pts} on published numbers only (a claim, not tested by us)"
    elif kind == "one-source":
        source = f" ({srcs[0]})" if srcs else ""
        sentence = f"{pts} on one independent source{source}: worth testing, not confirmed"
    else:
        source = f" ({', '.join(str(x) for x in srcs)})" if srcs else ""
        sentence = f"{pts} on {len(srcs) or 2} independent sources{source}: confirmed"
    rest = [by_id.get(x, {}).get("label") or x for x in ordered[1:]]
    if rest:
        sentence += "; also ahead in " + ", ".join(rest)
    return sentence


def _slot_evidence(item, cfg, slots, board, candidates, best_known=None, base_params=None, variants=None,
                   claims=None):
    """G1: per-slot outcomes from the scoreboard. A win is per slot; a loss drops that slot only."""
    bcfg = cfg.get("benchmarks", {})
    margin = bcfg.get("margin", 3.0)
    gap = bcfg.get("one_source_gap")
    by_id = {s["id"]: s for s in slots}
    fam_key = item_family(item, base_params, variants)
    fam = board.match(fam_key) if board is not None else None
    detail, wins, losses, disputed = {}, {}, set(), set()
    for sid in candidates:
        slot = by_id.get(sid) or {}
        weights = slot.get("purposes") or {}
        d = {"vs_current": None, "win": None}
        inc = board.match(family_key(slot.get("benchmark_family") or "")) if slot.get("benchmark_family") else None
        verdict = None
        if fam is not None and inc == fam:
            d["vs_current"] = "same-model"
            detail[sid] = d
            continue  # same family is not a win: default watch unless build-specific evidence (G1)
        if fam is not None:
            v = board.compare(fam, inc, weights, margin, gap) if inc and weights else {"verdict": "insufficient"}
            best = (best_known or {}).get(sid)
            vb = (board.compare(fam, best, weights, margin, gap)
                  if best and best not in (fam, inc) and weights else {"verdict": "insufficient"})
            d.update({"vs_current": v.get("verdict"), "diff": v.get("diff"), "coverage": v.get("coverage"),
                      "missing": v.get("missing"), "sources": v.get("sources"),
                      "sources_list": v.get("sources_list"), "steps": v.get("steps"),
                      "vs_best": vb.get("verdict"), "best": best})
            if vb.get("verdict") in ("below", "below-one-source"):
                losses.add(sid)  # loses to the best known alternative in this slot too
                detail[sid] = d
                continue
            verdict = v.get("verdict")
        # R1 review fix 2: a claim may promote only where there is NO comparable independent evidence (an
        # insufficient-but-measured comparison or an adverse one is not a loophole), only for this exact build
        # (repo id), and only against a control naming the incumbent's build family.
        claim_try = fam is None or (verdict == "insufficient" and not (d.get("coverage") or 0))
        if claim_try and claims and inc and weights:
            build = item.get("id") or ""
            cand_rows = [c for c in claims if c.get("build") == build
                         and family_key(c.get("family") or "") == fam_key]
            inc_rows = [c for c in claims if family_key(c.get("build") or "") == inc]
            res = claims_mod.compare(cand_rows, inc_rows, weights)
            d["claim"] = {"verdict": res.get("verdict"), "matched": res.get("matched") or [],
                          "coverage": res.get("coverage")}
            if res.get("verdict") == "claim-win":
                wins[sid] = "claim"
        elif verdict == "beats":
            wins[sid] = "confirmed"
        elif verdict == "beats-one-source":
            wins[sid] = "one-source"
        elif verdict in ("below", "below-one-source"):
            losses.add(sid)
        elif verdict == "disputed":
            disputed.add(sid)
        detail[sid] = d
    drop = bool(candidates) and set(candidates) <= losses
    strong_loss = any((detail.get(s) or {}).get("vs_current") == "below" for s in losses)
    drop_flag = "outclassed" if strong_loss else "dropped-on-one-source"
    drop_reason = ("outclassed in every slot it fits: " if strong_loss else "dropped on one source, well behind: ") + "; ".join(
        f"{sid} {detail.get(sid, {}).get('vs_current')}"
        + (f" ({detail[sid]['diff']:+.1f})" if detail.get(sid, {}).get("diff") is not None else "")
        for sid in sorted(set(candidates)))
    def _has_comparison(d):
        v = (d or {}).get("vs_current")
        if v is None or v == "same-model":
            return False
        if v == "insufficient":
            return (d or {}).get("coverage") not in (None, 0, 0.0)  # measured but not enough: still evidence
        return True

    compared = any(_has_comparison(d) for d in detail.values())
    return {"fam": fam, "detail": detail, "wins": wins, "losses": losses, "disputed": disputed,
            "drop": drop, "drop_flag": drop_flag, "drop_reason": drop_reason, "compared": compared}
