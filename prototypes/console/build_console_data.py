"""Console data: everything the Model Radar console prototype shows, from one radar state folder (read-only).

Usage: python3 prototypes/console/build_console_data.py <state dir> <out data.js>
Prototype support code, not product code.
"""
import json
import sqlite3
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE.parent))
import build_data  # noqa: E402  (prototypes/build_data.py: families, slots, bands, timeline)
from model_radar import settings as radar_settings  # noqa: E402
from model_radar.config import load_config  # noqa: E402
from model_radar.net import web_url  # noqa: E402
from model_radar.recipes import _engine, engine_of, quant_bits, quant_of, recipe_hardware_boxes  # noqa: E402
from model_radar.scores import family_key, is_partial, recipe_family, size_from_name  # noqa: E402
from model_radar.types import TYPES, model_type  # noqa: E402

FORMATS = ("gguf", "exl3", "exl2", "nvfp4", "mxfp4", "fp8", "awq", "gptq", "mlx", "int8", "int4", "bnb", "onnx")
RELATION = {"quantized": "quant", "finetune": "finetune", "merge": "merge", "adapter": "adapter"}
BOX_LABEL = {"spark": "One Spark", "spark_pair": "Both Sparks", "rig_single": "One 3090", "decision": "Decision slot",
             "more-sparks": "3+ Sparks", "rig_dual": "Both 3090s"}


def pretty(key):
    return " ".join(w.upper() if len(w) <= 3 and any(c.isdigit() for c in w) else w.capitalize()
                    for w in (key or "").split("-"))


def formats_of(item):
    text = (item.get("id") or "").lower() + " " + " ".join(t.lower() for t in item.get("tags") or [])
    found = [f for f in FORMATS if f in text]
    return found or ["safetensors"]


LINK_FIELDS = {"url", "source_url", "example", "html_url"}  # the fields the page draws as links


def web_links_only(node):
    """Every link field in the page data, at any depth, keeps only an http(s) address (net.web_url); anything else
    becomes null, so a scraped javascript: or data: link can never become a link on the page."""
    if isinstance(node, dict):
        return {k: (web_url(v) if k in LINK_FIELDS and isinstance(v, str) else web_links_only(v))
                for k, v in node.items()}
    if isinstance(node, list):
        return [web_links_only(v) for v in node]
    return node


def main(state_dir, out_path):
    state = Path(state_dir)
    conf = radar_settings.for_state(load_config(), state)  # the user's machines, not the shipped examples
    cfg, watch = conf["radar"], conf["watch"]
    with tempfile.TemporaryDirectory(dir=str(state)) as tmp:  # the data folder exists; a fresh checkout has no ./state
        base_json = Path(tmp) / "data.json"
        build_data.main(str(state), str(base_json))
        data = json.loads(base_json.read_text())
    run = json.loads((state / "reports" / "latest" / "run.json").read_text())

    db = sqlite3.connect(f"file:{state / 'ledger.db'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    disp = {r["key"]: json.loads(r["result"]) for r in db.execute("SELECT key, result FROM dispositions")}
    issued = build_data.issued_keys(db, run["generated_at"])  # shown whatever the upload date, as in build_data
    rows = [item for r in db.execute("SELECT key, data, first_seen FROM items WHERE kind='model' ORDER BY key")
            if build_data.in_window(item := json.loads(r["data"]), r["first_seen"], run["since"]) or r["key"] in issued]
    recipe_rows = [json.loads(r["data"]) for r in db.execute(
        "SELECT data FROM items WHERE kind IN ('recipe','recipe-repo') ORDER BY key")]
    db.close()
    build_data._project_saved_fits(rows, disp, recipe_rows, cfg["boxes"])

    fam_label = {f["family"]: f["label"] for f in data["families"]}
    fam_status = {f["family"]: f["status"] for f in data["families"]}
    slot_of = {}
    for s in conf["slots"]:
        if s.get("base_repo"):
            slot_of[family_key(s["base_repo"])] = s["id"]
        if s.get("benchmark_family"):
            slot_of.setdefault(family_key(s["benchmark_family"]), s["id"])
    labs, quants = set(watch.get("hf_labs", [])), set(watch.get("hf_quantisers", []))

    variants = []
    for item in rows:
        res = disp.get(item["key"])
        if not res:
            continue
        bases = item.get("base_models") or []
        rel = RELATION.get(item.get("base_relation"), "original")
        partial = "partial-model" in res.get("flags", []) or is_partial(item)
        base_key = family_key(bases[0]) if bases and rel != "original" else None
        group = base_key or family_key(item.get("id"))  # parts sit with their base model but never borrow its scores
        mt = model_type(item)
        variants.append({
            "type": mt["type"], "sees": mt["sees"],
            "id": item["id"], "author": item.get("author"), "name": item["id"].split("/")[-1], "url": item.get("url"),
            "created": (item.get("created_at") or "")[:10], "relation": "part" if partial else rel,
            "base": base_key, "group": group, "formats": formats_of(item), "likes": item.get("likes") or 0,
            "downloads": item.get("downloads") or 0, "params_b": round(item["params"] / 1e9, 1)
            if item.get("params") and rel in ("original", "finetune", "merge") else None,
            "named_b": round(size_from_name(item["id"].split("/")[-1]) / 1e9, 1)
            if size_from_name(item["id"].split("/")[-1]) else None,
            "trusted": item.get("author") in quants, "lab": item.get("author") in labs,
            "fit": res.get("fit") or {}, "slots": res.get("slots") or [], "verdict": res["disposition"],
            "reasons": res.get("reasons") or [], "why": res.get("why") or (res.get("reasons") or [None])[0],
            "flags": res.get("flags") or [], "licence": item.get("licence"),
            "task": item.get("pipeline_tag"),
        })

    repo_name = {}
    for item in rows:
        for b in item.get("base_models") or []:
            repo_name.setdefault(family_key(b), b.split("/")[-1])
        repo_name.setdefault(family_key(item["id"]), item["id"].split("/")[-1])
    groups = {}
    for v in variants:
        label = fam_label.get(v["group"]) or str(repo_name.get(v["group"]) or pretty(v["group"])).replace("-", " ")
        slot = slot_of.get(v["group"])
        g = groups.setdefault(v["group"], {"key": v["group"], "count": 0, "slot": slot, "label": label.split(" (")[0],
                                           "status": "running" if slot else fam_status.get(v["group"], "other"),
                                           "types": Counter()})
        g["count"] += 1
        g["types"][v["type"]] += 1
    for g in groups.values():
        g["type"] = g.pop("types").most_common(1)[0][0]

    active = build_data.custom_boxes(conf)
    boxes = cfg["boxes"] if active is None else active
    box_labels = BOX_LABEL if active is None else {key: box["label"] for key, box in boxes.items()}
    if active is not None:
        data["customHardware"] = True
        data["fitLabels"] = {s["id"]: f"{boxes[s['box']]['label']} ({s['label']})" for s in conf["slots"]
                             if s.get("budget_gb") is not None}

    recipes = []
    for r in recipe_rows:
        fam = r.get("family") or recipe_family((r.get("title") or "").split("/")[-1])
        title = r.get("title") or ""
        matched = recipe_hardware_boxes(r, boxes)
        tags = r.get("boxes") or []
        display = [b for b in tags if b in matched or
                   (b not in cfg["boxes"] and b in ("other-hw", "more-sparks", "more-3090s"))]
        if tags and not display:
            display = ["other-hw"]
        recipes.append({
            "title": title.split("/")[-1] if r.get("source") == "recipe-site" else title, "url": r.get("url"),
            "site": r.get("site") or "Mia's AI Lab", "source": r.get("source"), "boxes": display,
            "fits": bool(r.get("fits_us")) and bool(matched),
            "family": fam, "model": r.get("model"),
            "familyLabel": (fam_label.get(fam) or str(repo_name.get(fam) or pretty(fam or "")).replace("-", " ")).split(" (")[0],
            "engine": _engine(r.get("engine")) if r.get("engine") else engine_of(title),
            "quant": r.get("quant") or quant_of(title), "bits": quant_bits(r.get("quant") or quant_of(title)),
            "measured": r.get("measured", r.get("source") in ("recipe:rigbase", "recipe:sparkbench", "recipe:gpuwerk")),
            "tok_s": r.get("tok_s") if isinstance(r.get("tok_s"), (int, float)) else None, "spec": r.get("spec"),
            "created": (r.get("created_at") or "")[:10] or None, "stars": r.get("stars"), "note": r.get("note"),
            "source_url": r.get("source_url"), "unverified": r.get("unverified"), "gpu": r.get("gpu"),
            "concurrency": r.get("concurrency"), "single_stream": r.get("single_stream"), "prompt": r.get("prompt"),
            "served_context": r.get("served_context"), "test_context": r.get("test_context"), "agg": r.get("agg") or [],
            "slot": slot_of.get(fam), "status": "running" if fam in slot_of else fam_status.get(fam, "other"),
        })
    recipes.sort(key=lambda r: (not r["fits"], r["status"] != "running", -(r["tok_s"] or 0), str(r["title"]).lower()))

    gen = datetime.fromisoformat(run["generated_at"].replace("Z", "+00:00"))
    timeline = data["timeline"]
    if timeline and timeline[-1]["day"] == gen.strftime("%Y-%m-%d"):
        timeline[-1]["partial"] = True
    bench = cfg.get("benchmarks", {})
    data.update({
        "variants": variants, "groups": sorted(groups.values(), key=lambda g: -g["count"]), "recipesAll": recipes,
        "relations": Counter(v["relation"] for v in variants), "formatsCount": Counter(
            f for v in variants for f in v["formats"]), "metrics": run.get("metrics") or {},
        "nextUp": [{"opportunity": r.get("opportunity"), "category": r.get("category"), "build": r.get("build"),
                    "slots": r.get("slots"), "why": r.get("why")} for r in (run.get("next_up") or [])],
        "budget": run.get("budget") or {},
        "rules": {
            "min_sources": bench.get("min_sources", 2), "dispute_points": bench.get("dispute_points", 10),
            "one_source_gap": bench.get("one_source_gap"), "margin": bench.get("margin", 3),
            "quality_floor": cfg.get("quant_quality_floor", 0.97), "traction": cfg.get("traction", {}),
            "boxes": {k: {"label": box_labels.get(k, k), "gb": b.get("weights_gb"), "usable_gb": b.get("usable_gb")}
                      for k, b in boxes.items()},
            "testing": cfg["testing"]["enabled"], "downloads": cfg["downloads"]["enabled"],
        },
        "boxLabels": box_labels, "typeLabels": TYPES, "snapshot": gen.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M UTC"),
        "window": f"{run['since'][:10]} to {gen.strftime('%Y-%m-%d')}", "people": run.get("people") or [],
        "x": run.get("x") or [], "forwards": run.get("forwards") or [],
        "examples": radar_settings.example_setup(conf),  # shipped example machines still in use (None: all yours)
    })
    data = web_links_only(json.loads(json.dumps(data, default=list)))
    Path(out_path).write_text("window.RADAR = " + json.dumps(data, separators=(",", ":")) + ";\n")
    print(json.dumps({"variants": len(variants), "groups": len(groups), "recipes": len(recipes),
                      "families": len(data["families"]), "bytes": Path(out_path).stat().st_size}))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
