"""Build the prototype dataset from a radar state folder (read-only). Prototype support code, not product code."""
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from model_radar import engines, settings as radar_settings  # noqa: E402
from model_radar.config import load_config  # noqa: E402
from model_radar.engines import below_floor  # noqa: E402
from model_radar.media import media_name  # noqa: E402
from model_radar.recipes import OUR_BOXES, recipe_hardware_boxes  # noqa: E402
from model_radar.scores import PURPOSE_UNITS, Scoreboard, family_key, item_family, recipe_family, retention  # noqa: E402
from model_radar.sort import proven_fits, size_from_name  # noqa: E402
from model_radar.types import model_type  # noqa: E402

PURPOSES = ["overall", "coding", "agentic", "reasoning", "instruction", "vision", "long_context", "video"]
MEDIA_PURPOSES = ["image", "image_edit", "video_i2v", "video_t2v", "tts", "stt", "embeddings"]
LABELS = {"overall": "Overall", "coding": "Coding", "agentic": "Agent work", "reasoning": "Reasoning",
          "instruction": "Following instructions", "vision": "Image understanding", "long_context": "Long documents",
          "video": "Video understanding", "image": "Image generation", "image_edit": "Image editing",
          "video_i2v": "Image to video", "video_t2v": "Text to video", "tts": "Voice", "stt": "Transcription",
          "embeddings": "Embeddings"}
TYPE_OF_PURPOSE = {"image": "image", "image_edit": "image", "video_i2v": "video", "video_t2v": "video",
                   "tts": "tts", "stt": "stt", "embeddings": "embeddings"}


def custom_boxes(conf):
    """Active sizes for a personalised page; None (no size added or changed) keeps the original names."""
    slots, boxes = conf["slots"], conf["radar"]["boxes"]
    active = {s["box"]: boxes[s["box"]] for s in slots if s["box"] in boxes}
    return active if any(b.get("custom") for b in active.values()) else None


def largest_fit(active, floor):
    """Billions of parameters the largest size in use holds at the quality floor (shipped sizes: both Sparks)."""
    if active is None:
        return max_params(180) / 1e9
    return max_params(max(b["weights_gb"] for b in active.values()), floor) / 1e9


def max_params(gb, floor=0.97):
    best = 0
    for bits in (6, 4.5, 3.5, 3.0, 2.5, 2.0):
        p = gb * 1e9 * 8 / bits
        if retention(bits, p) >= floor:
            best = max(best, p)
    return best


def _other_tests(board, names, focus, keep=2, top=20):
    """Per purpose, the biggest tests that cannot be lined up with the anchor: shown raw, never averaged in."""
    out = {}
    for p, lists in board.lists.items():
        unlinked = sorted(((k, v) for k, v in lists.items() if board.links[p].get(k) is None and len(v) >= 8),
                          key=lambda kv: -len(kv[1]))[:keep]
        rows = []
        for (src, sub), fams in unlinked:
            ranked = sorted(fams.items(), key=lambda kv: -kv[1])
            shown = ranked[:top] + [kv for kv in ranked[top:] if kv[0] in focus]
            rows.append({"source": src, "sub": sub, "n": len(fams),
                         "rows": [[f, str(names.get(f, f)).split(" (")[0], round(v, 1)] for f, v in shown]})
        if rows:
            out[p] = rows
    return out


def _speeds(recipes, boxes):
    """Per family and box: the fastest one-request speed measured at a quant that keeps quality, and the best
    many-at-once throughput. Claims from free text never count."""
    out = defaultdict(dict)
    for r in recipes:
        fam, tok = r.get("family"), r.get("tok_s")
        if not fam or not r.get("measured") or not isinstance(tok, (int, float)):
            continue
        low = below_floor(r.get("quant"), fam)
        for box in recipe_hardware_boxes(r, boxes):
            cur = out[fam].setdefault(box, {"one": None, "many": None, "results": 0})
            cur["results"] += 1
            if not low and r.get("single_stream") is not False and r.get("prompt") != "code":
                if not cur["one"] or tok > cur["one"]["tok_s"]:
                    cur["one"] = {"tok_s": tok, "quant": r.get("quant"), "engine": r.get("engine"), "url": r.get("url"),
                                  "site": r.get("site"), "caveat": None if r.get("concurrency") else "requests at once not stated"}
            for a in r.get("agg") or []:
                if not low and (not cur["many"] or a["tok_s"] > cur["many"]["tok_s"]):
                    cur["many"] = {"tok_s": a["tok_s"], "streams": a["streams"], "quant": r.get("quant"),
                                   "engine": r.get("engine"), "url": r.get("url"), "site": r.get("site")}
    return out


def _project_saved_fits(items, decisions, recipes, boxes):
    """Hide stale recipe badges/text when rendering old judgements; do not regrade or write them."""
    valid, rejected = defaultdict(dict), defaultdict(dict)
    for r in recipes:
        fam = r.get("family") or recipe_family((r.get("title") or "").split("/")[-1])
        current = recipe_hardware_boxes(r, boxes)
        for b in r.get("boxes") or []:
            if b in current:
                valid[fam][b] = []
            elif b in boxes:
                rejected[fam][b] = []
    if not rejected:
        return
    for item in items:
        key = item["key"]
        result = decisions.get(key) or {}
        flags = result.get("flags") or []
        if "proven-fit" not in flags:
            continue
        stale = proven_fits(item, rejected).keys() - proven_fits(item, valid).keys()
        fit = result.get("fit") or {}
        bad = {b for b in stale if "recipe" in fit.get(b, "")}
        if not bad:
            continue
        gone = {fit[b] for b in bad} - {text for b, text in fit.items() if b not in bad}
        fit = {b: text for b, text in fit.items() if b not in bad}
        flags = [f for f in flags if not (f.startswith(("low-bit-fit:", "offload-fit:")) and f.split(":", 1)[1] in bad)]
        if not any("recipe" in text for text in fit.values()):
            flags = [f for f in flags if f != "proven-fit"]
        decisions[key] = shown = dict(result, fit=fit, flags=flags)
        if result.get("reasons"):
            shown["reasons"] = [r for r in result["reasons"] if r not in gone]
        if any(str(result.get("why") or "").startswith(text) for text in gone):
            shown["why"] = (shown.get("reasons") or ["its saved recipe is for other hardware"])[0]


def in_window(item, first_seen, since):
    """The page covers the radar's own look-back window: uploads created since `since` (ISO time), or first seen
    since then when an upload has no date. A daily run judges only what is new, so the page reads every upload's
    latest verdict from the ledger over this window instead of the run's own lists (Sahil 18/12: daily runs)."""
    day = (item.get("created_at") or "")[:10]
    if day:
        return day >= since[:10]
    return first_seen >= datetime.fromisoformat(since.replace("Z", "+00:00")).timestamp()


def issued_keys(db, generated_at):
    """Uploads behind a suggestion issued in the 7 days before this run (never the legacy seed). They stay on the
    page whatever their upload date: a suggestion for a model released before the page window must not vanish."""
    now = datetime.fromisoformat(generated_at.replace("Z", "+00:00")).timestamp()
    try:
        rows = db.execute("SELECT rep_key FROM suggestions WHERE legacy = 0 AND issued_at > ? AND issued_at <= ?",
                          (now - 7 * 86400, now)).fetchall()
    except sqlite3.OperationalError:  # a ledger from before suggestions were recorded
        return set()
    return {r[0] for r in rows}


def _entry(key, item, res):
    """A watchlist row, in the shape the radar's own run lists use."""
    return dict(key=key, title=item.get("title"), url=item.get("url"), slots=res.get("slots"),
                reasons=res.get("reasons"), why=res.get("why"), flags=res.get("flags"), fit=res.get("fit"),
                likes=item.get("likes"), source=item.get("source"),
                type=res.get("type") or model_type(item)["type"])


def _json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def main(state_dir, out_path):
    state = Path(state_dir)
    conf = radar_settings.for_state(load_config(), state)  # the user's machines, not the shipped examples
    run = json.loads((state / "reports" / "latest" / "run.json").read_text())
    recs = json.loads((state / "bench-cache.json").read_text())["records"]
    pages = json.loads((state / "bench-pages.json").read_text())
    recs += [r for v in pages.values() for r in v["records"]]
    recs += [r for v in _json(state / "mteb-cache.json").values() for r in v.get("records") or []]
    names = {}
    for r in recs:
        names.setdefault(family_key(r.get("name")), r.get("name"))
    info = run.get("family_info") or {}
    open_found = {family_key(media_name(n)): v["found"] for n, v in _json(state / "open-weights.json").items()
                  if v.get("found")}
    model_info = _json(state / "model-info.json")

    db = sqlite3.connect(f"file:{state / 'ledger.db'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    disp, judged = {}, {}
    for r in db.execute("SELECT key, result, sorted_at FROM dispositions"):
        disp[r["key"]], judged[r["key"]] = json.loads(r["result"]), r["sorted_at"]
    items = {}
    issued = issued_keys(db, run["generated_at"])
    for r in db.execute("SELECT key, data, first_seen FROM items WHERE kind='model'"):
        item = json.loads(r["data"])
        if in_window(item, r["first_seen"], run["since"]) or r["key"] in issued:
            items[r["key"]] = item
    recipes = [json.loads(r["data"]) for r in db.execute("SELECT data FROM items WHERE kind IN ('recipe','recipe-repo')")]
    db.close()
    # The same focus and margins the radar used, so every anchor and score here matches the run.
    focus = [family_key(s.get("benchmark_family") or "") for s in conf["slots"] if s.get("benchmark_family")]
    focus += [item_family(i) for k, i in sorted(items.items()) if (disp.get(k) or {}).get("disposition") not in (None, "ignore")]
    board = Scoreboard(recs, 2, 10.0, focus=[f for f in focus if f],
                       margins=conf["radar"].get("benchmarks", {}).get("margins"))
    active = custom_boxes(conf)
    boxes = conf["radar"]["boxes"]
    speeds = _speeds(recipes, {b: boxes[b] for b in OUR_BOXES if b in boxes} if active is None else active)
    _project_saved_fits(items.values(), disp, recipes, boxes)

    # The saved run may predate a hardware change. Reuse its GitHub results, but
    # project the recipe-backed engine numbers from today's hardware settings.
    recent_recipes = run["recipes"]
    engine_catalogue = run.get("engine_catalogue", [])
    untracked = run.get("engines_untracked", [])
    engine_comparisons = None
    if (active is not None or any(b.get("match") for b in boxes.values()) or
            any("hardware_match" in r for r in recipes)):
        attributed = {r["key"]: dict(r, boxes=recipe_hardware_boxes(r, boxes)) for r in recipes}
        recent_recipes = [dict(r, boxes=attributed[r["key"]]["boxes"]) for r in recent_recipes
                          if r["key"] in attributed and attributed[r["key"]]["boxes"]]
        catalogue = conf.get("engines") or []
        ev = engines.evidence(attributed.values(), catalogue, boxes)
        engine_catalogue = [dict(e, evidence=ev["engines"].get(e["name"])) for e in engine_catalogue]
        untracked = ev["untracked"]
        engine_comparisons = engines.weigh_up(attributed.values(), catalogue, conf["slots"])

    fams = {}
    timeline = defaultdict(Counter)
    for key, item in items.items():
        res = disp.get(key)
        if not res:
            continue
        day = (item.get("created_at") or "")[:10]
        if day and day >= run["since"][:10]:  # an issued suggestion for an older upload is listed, not charted
            timeline[day][res["disposition"]] += 1
        fam = board.match(item_family(item))
        if not fam:
            continue
        params = item.get("params") or size_from_name((item.get("id") or "").split("/")[-1])
        f = fams.setdefault(fam, {"family": fam, "label": names.get(fam, fam), "params": None, "uploads": 0,
                                  "status": "ignore", "slots": set(), "likes": 0, "example": item.get("id"),
                                  "url": item.get("url"), "proven": False, "low_bit": [], "reasons": []})
        f["uploads"] += 1
        if params and family_key(item.get("id") or "") == fam:  # the original release, not a merge or quant
            f["params"] = params
        order = {"ignore": 0, "watch": 1, "test": 2, "alert": 3}
        if order[res["disposition"]] > order[f["status"]]:
            f["status"], f["example"], f["url"] = res["disposition"], item.get("id"), item.get("url")
            f["reasons"] = res.get("reasons", [])[-2:]
            f["why"] = res.get("why") or (res.get("reasons") or [None])[0]
        if "dropped-on-one-source" in res.get("flags", []) and f["status"] == "ignore":
            f["status"] = "dropped"
        f["slots"].update(res.get("slots") or [])
        f["likes"] = max(f["likes"], item.get("likes") or 0)
        f["proven"] = f["proven"] or "proven-fit" in res.get("flags", [])
        for flag in res.get("flags", []):
            if flag.startswith("low-bit-fit:") and flag[12:] not in f["low_bit"]:
                f["low_bit"].append(flag[12:])
            if flag.startswith("proven-fit") and res.get("fit"):
                f.setdefault("fit_text", {}).update({k: v for k, v in res["fit"].items() if "recipe" in v})

    live = {r["slot"]: r for r in run.get("live") or []}
    slots = []
    for s in conf["slots"]:
        inc = board.match(family_key(s.get("benchmark_family") or "")) if s.get("benchmark_family") else None
        row = next((x for x in run["slots"] if x["id"] == s["id"]), {})
        if inc:
            f = fams.setdefault(inc, {"family": inc, "label": names.get(inc, inc), "params": None, "uploads": 0,
                                      "status": "current", "slots": set(), "likes": 0, "example": s.get("incumbent"),
                                      "url": None, "proven": False, "low_bit": [], "reasons": []})
            f["status"] = "current"
            f["slots"].add(s["id"])
        best = row.get("best_known")
        low_bit = row.get("low_bit_options") or []
        if engine_comparisons is not None and low_bit:
            # A historic low-bit option carries a recipe URL and sometimes a speed.
            # Do not display it under a replacement size without the backing row.
            proofs = [r for r in attributed.values() if s["box"] in r["boxes"]]
            low_bit = [o for o in low_bit if any(r.get("family") == o["family"] and r.get("url") == o.get("url")
                       for r in proofs) and (o.get("tok_s") is None or any(
                           r.get("family") == o["family"] and r.get("measured") and r.get("tok_s") == o["tok_s"]
                           for r in proofs))]
        weights = s.get("purposes") or {}
        slots.append({"id": s["id"], "label": s["label"], "serves": s.get("serves"), "incumbent": s.get("incumbent"),
                      "engine": s.get("engine"), "modality": s.get("modality"), "budget_gb": s.get("budget_gb"),
                      "current": inc, "current_score": row.get("current_score"),
                      "current_coverage": row.get("current_coverage"), "current_missing": row.get("current_missing"),
                      "current_parts": board.slot_detail(inc, weights)["purposes"] if inc and weights else {},
                      "current_rank": row.get("current_rank"), "rank_of": row.get("rank_of"),
                      "best": best, "best_score": row.get("best_score"), "best_coverage": row.get("best_coverage"),
                      "best_parts": board.slot_detail(best, weights)["purposes"] if best and weights else {},
                      "delta": row.get("delta"),
                      "engines": row.get("engines") if engine_comparisons is None else engine_comparisons.get(s["id"]),
                      "low_bit_options": low_bit,
                      "purpose_rows": row.get("purpose_rows"), "served_context": row.get("served_context"),
                      "measured": row.get("measured"), "live": live.get(s["id"]), "note": s.get("note"),
                      "purposes": weights, "box": s["box"], "example": s.get("example") is True})

    # Reference points: scored families whose name states a size (open-weight in practice), not new this week.
    for fam in sorted(board.families):  # sorted: set order changes per process, the snapshot must not
        if fam in fams or not board.score(fam, "overall"):
            continue
        p = size_from_name(names.get(fam, fam).replace(" ", "-"))
        if p and 1e9 <= p <= 1.2e12:
            fams[fam] = {"family": fam, "label": names.get(fam, fam), "params": p, "uploads": 0, "status": "reference",
                         "slots": set(), "likes": 0, "example": None, "url": None, "proven": False, "low_bit": [],
                         "reasons": []}
    # Media references: every family the arenas or MTEB score, open or API-only.
    for p in MEDIA_PURPOSES:
        for fam in sorted(board.table.get(p) or {}):
            if fam not in fams:
                fams[fam] = {"family": fam, "label": names.get(fam, fam), "params": None, "uploads": 0,
                             "status": "reference", "slots": set(), "likes": 0, "example": None, "url": None,
                             "proven": False, "low_bit": [], "reasons": []}
    for fam, f in fams.items():
        real = (info.get(fam) or {}).get("params")
        repo = (open_found.get(fam) or {}).get("repo") or (info.get(fam) or {}).get("repo")
        if not real and repo:
            real = (model_info.get(repo) or {}).get("params")
        f["params_from"] = "hf" if real else ("name" if f["params"] or size_from_name(f["label"].replace(" ", "-")) else None)
        f["params"] = real or f["params"] or size_from_name(f["label"].replace(" ", "-"))
        f["max_context"] = (info.get(fam) or {}).get("max_context") or ((model_info.get(repo) or {}).get("max_context") if repo else None)
        f["repo"] = repo
        f["open"] = bool(open_found.get(fam)) or bool(info.get(fam)) or f["status"] not in ("reference",) or (
            "/" in str(names.get(fam, "")))
    both_max = largest_fit(active, conf["radar"].get("quant_quality_floor", 0.97))
    out_fams = []
    for fam, f in fams.items():
        scores = {}
        for p in PURPOSES + MEDIA_PURPOSES:
            sc = board.score(fam, p)
            if sc:
                scores[p] = {"v": round(sc["value"], 2 if p in MEDIA_PURPOSES else 1), "n": sc["n"],
                             "src": {k: round(v, 1) for k, v in sc["sources"].items()}}
        if not scores:
            continue
        evidence = [{"p": e["purpose"], "s": e["source"], "t": e["sub"], "v": round(e["value"], 4),
                     "on": e["lined_up"], "a": e["anchor"], "note": e["note"]} for e in board.evidence(fam)]
        media_types = {TYPE_OF_PURPOSE[p] for p in scores if p in TYPE_OF_PURPOSE}
        ftype = "llm" if any(p in PURPOSES for p in scores) else (sorted(media_types)[0] if media_types else "llm")
        f = dict(f, slots=sorted(f["slots"]), scores=scores, evidence=evidence, type=ftype,
                 speeds=speeds.get(fam) or {}, params_b=round(f["params"] / 1e9, 2 if f["params"] < 1e10 else 1)
                 if f["params"] else None)
        f.pop("params")
        # Fits our hardware: within the largest size in use at the quality floor, proven by a recipe, or already running here.
        f["fits"] = bool(f["status"] == "current" or f["proven"] or (f["params_b"] and f["params_b"] <= both_max))
        out_fams.append(f)

    # The watchlist is the current picture over the window, newest verdict first, not just today's changes.
    current = sorted((k for k in items if k in disp), key=lambda k: (-judged[k], k))
    watchlist = {d: [_entry(k, items[k], disp[k]) for k in current if disp[k]["disposition"] == d]
                 for d in ("test", "watch")}
    dropped = [dict(key=k, title=items[k].get("title"), url=items[k].get("url"), reasons=disp[k].get("reasons"),
                    flags=disp[k].get("flags"), likes=items[k].get("likes"))
               for k in current if "dropped-on-one-source" in (disp[k].get("flags") or [])]

    if active is None:
        bands = [{"label": "One RTX 3090", "max_b": round(max_params(19) / 1e9)},
                 {"label": "One DGX Spark", "max_b": round(max_params(90) / 1e9)},
                 {"label": "Both Sparks", "max_b": round(max_params(180) / 1e9)}]
    else:
        floor = conf["radar"].get("quant_quality_floor", 0.97)
        bands = [{"label": b["label"], "max_b": round(max_params(b["weights_gb"], floor) / 1e9, 2)}
                 for b in sorted(active.values(), key=lambda b: b["weights_gb"])]

    data = {
        "generated_at": run["generated_at"], "since": run["since"], "counts": run["counts"],
        "purposes": PURPOSES, "media_purposes": MEDIA_PURPOSES, "purpose_labels": LABELS,
        "units": dict(PURPOSE_UNITS), "margins": {p: board.unit_margin(p) for p in PURPOSES + MEDIA_PURPOSES},
        "families": out_fams, "slots": slots,
        "bands": bands,
        "timeline": [{"day": d, **dict(c)} for d, c in sorted(timeline.items())],
        "tests": watchlist["test"], "watch": watchlist["watch"], "dropped": dropped, "engines": run["engines"],
        "recipes": recent_recipes[:25],
        "promoted": run.get("promoted") or [], "live": run.get("live") or [],
        "health": run["health"], "profiles": run.get("profiles", {}),
        "credit": run.get("credit", ""), "anchors": {p: list(k) for p, k in board.anchor.items()},
        "other_tests": _other_tests(board, names, set(focus)),
        "engine_catalogue": engine_catalogue, "engines_untracked": untracked,
        "types": run.get("types", {}),
    }
    db.close()
    Path(out_path).write_text(json.dumps(data, default=list))
    print(json.dumps({"families": len(out_fams), "with_params": sum(1 for f in out_fams if f["params_b"]),
                      "params_from_hf": sum(1 for f in out_fams if f["params_from"] == "hf"),
                      "status": Counter(f["status"] for f in out_fams), "types": Counter(f["type"] for f in out_fams),
                      "slots": len(slots), "days": len(data["timeline"]), "bytes": Path(out_path).stat().st_size},
                     default=str))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
