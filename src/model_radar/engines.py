"""Inference engines: what each machine runs, what else exists, and recipe evidence to weigh them up.

Sahil 18/12: "while its good to get visibility of newer versions, should we also have visibility of others which
arent being used which may need to be considered and weighed up to whether we should be considering other
inference engines for better performance".

Speeds from different setups are not like-for-like (quant, speculative decoding, context): a faster engine is a
reason to look, never a verdict. Every number keeps its quant, decoding setting and source link.
"""
import re

from model_radar.collectors import parse_time
from model_radar.recipes import ENGINES, OUR_BOXES, quant_bits
from model_radar.scores import family_key, retention, size_from_name

GH_API = "https://api.github.com"
FASTER = 1.15  # another engine must be at least 15% faster on the same model and box to be worth weighing
SIMILAR = 0.15  # a head-to-head's own engine must run within 15% of our measurement before its ratio is applied
QUALITY_FLOOR = 0.97  # D10: a result counts only at a quant that keeps about 97% of the full model's quality


def below_floor(quant, family, floor=QUALITY_FLOOR):
    """True when the quant loses too much quality for this model's size; unknown bits or size never flag."""
    bits = quant_bits(quant)
    if bits is None:
        return False
    params = size_from_name(family or "")
    return retention(bits, params if params else 1e12) < floor  # unknown size: judged as a large model


def engines_in(text):
    """Every engine named in free text: "llama.cpp (Turbofit)" names both."""
    s = (text or "").lower()
    return [name for name, pattern in ENGINES if re.search(pattern, s)]


def in_use(catalogue, slots):
    """Engine name -> machines (slots) that run it, from each slot's recorded engine plus explicit config."""
    use = {e["name"]: list(e.get("in_use") or []) for e in catalogue}
    for s in slots:
        for name in engines_in(s.get("engine")):
            if name in use and s["id"] not in use[name]:
                use[name].append(s["id"])
    return use


def status(fetch, catalogue, since):
    """Stars, last activity and latest release for every catalogued engine; one failure stays on its own row."""
    rows = {}
    for e in catalogue:
        try:
            meta = fetch.get_json(f"{GH_API}/repos/{e['repo']}")
            rels = [r for r in fetch.get_json(f"{GH_API}/repos/{e['repo']}/releases?per_page=5") or []
                    if not r.get("draft")]
        except Exception as exc:
            rows[e["name"]] = {"status": "failed", "detail": str(exc)[:160]}
            continue
        rels.sort(key=lambda r: r.get("published_at") or "", reverse=True)
        latest = rels[0] if rels else {}
        published = parse_time(latest.get("published_at")) if latest.get("published_at") else None
        rows[e["name"]] = {"status": "ok", "stars": meta.get("stargazers_count"), "pushed_at": meta.get("pushed_at"),
                           "description": meta.get("description"), "archived": bool(meta.get("archived")),
                           "url": meta.get("html_url"), "latest": latest.get("tag_name"),
                           "latest_date": latest.get("published_at"), "latest_url": latest.get("html_url"),
                           "prerelease": bool(latest.get("prerelease")),
                           "released_this_week": bool(published and published >= since)}
    return rows


def evidence(recipes, catalogue, hardware=OUR_BOXES):
    """Per engine: recipes on our hardware and the best measured speed per box. Engines seen in recipes but not
    in the catalogue are listed so they can be considered."""
    known = {e["name"] for e in catalogue}
    engines, untracked = {}, {}
    for r in recipes:
        eng = r.get("engine")
        boxes = [b for b in r.get("boxes") or [] if b in hardware]
        if not eng or not boxes:
            continue
        bucket = engines if eng in known else untracked
        e = bucket.setdefault(eng, {"recipes": 0, "boxes": set(), "best": {}, "example": r.get("url")})
        e["recipes"] += 1
        tok = r.get("tok_s") if r.get("measured", True) else None
        for b in boxes:
            e["boxes"].add(b)
            if isinstance(tok, (int, float)) and (b not in e["best"] or tok > e["best"][b]["tok_s"]):
                e["best"][b] = {"tok_s": tok, "family": r.get("family"), "quant": r.get("quant"), "spec": r.get("spec"),
                                "url": r.get("url"), "source": r.get("source")}
    return {"engines": {k: dict(v, boxes=sorted(v["boxes"])) for k, v in engines.items()},
            "untracked": sorted(({"name": k, "recipes": v["recipes"], "boxes": sorted(v["boxes"]),
                                  "example": v["example"]} for k, v in untracked.items()),
                                key=lambda x: (-x["recipes"], x["name"]))}


CODE_WHY = "code prompt: speculative drafts accept more on code"


def _spec_on(r):
    s = str(r.get("spec") or "")
    return bool(s) and not re.fullmatch(r"(?i)\s*(none|no|off|-)\s*", s)


def _result(r, fam, **extra):
    return dict(tok_s=r.get("tok_s"), quant=r.get("quant"), spec=r.get("spec"), url=r.get("url"),
                source=r.get("source"), below_floor=below_floor(r.get("quant"), fam), **extra)


def _pick_streams(by_engine, ours):
    """The stream count to compare at: the one most engines report (ours first), preferring 4."""
    counts = {}
    for eng, figs in by_engine.items():
        for n in {f["streams"] for f in figs}:
            counts[n] = counts.get(n, 0) + (2 if eng in ours else 1)
    return max(counts, key=lambda n: (counts[n], n == 4, -n)) if counts else None


DEPTH_RE = re.compile(r"(?i)(?:\bk|\bn|num_speculative_tokens)\s*[=:]\s*(\d+)|(\d+)\s*drafts?")


def _depth(r):
    m = DEPTH_RE.search(str(r.get("spec") or ""))
    return int(m.group(1) or m.group(2)) if m else None


def _same_quant(a, b):
    ba, bb = quant_bits(a.get("quant")), quant_bits(b.get("quant"))
    return ba is None or bb is None or abs(ba - bb) <= 0.75


def _pairs(results, ours, load, streams, baseline=None):
    """Head-to-heads: two engines measured on one page, same quant class and the same conditions (same number of
    requests at once for the swarm; same prompt kind and speculative decoding on or off otherwise). Pairs that
    match how the machine is used are preferred, and the median ratio is reported, never the most flattering."""
    pages = {}
    for eng, rs in results.items():
        for r in rs:
            pages.setdefault(r["url"], []).append((eng, r))
    cands = {}
    for url, rows in pages.items():
        for eng, alt in rows:
            if eng in ours or alt["below_floor"]:
                continue
            for o_eng, base in rows:
                if o_eng not in ours or base["below_floor"] or not _same_quant(alt, base):
                    continue
                if load == "many":
                    a = next((f["tok_s"] for f in alt.get("agg") or [] if f["streams"] == streams), None)
                    b = next((f["tok_s"] for f in base.get("agg") or [] if f["streams"] == streams), None)
                    cond, code = f"{streams} at once", False
                else:
                    if alt.get("prompt") != base.get("prompt") or _spec_on(alt) != _spec_on(base):
                        continue
                    a, b = alt["tok_s"], base["tok_s"]
                    code = alt.get("prompt") == "code"
                    cond = ("with" if _spec_on(alt) else "without") + " speculative decoding" + (
                        f", {alt['prompt']} prompt" if alt.get("prompt") else "")
                if not a or not b:
                    continue
                caveats = []
                da, db = _depth(alt), _depth(base)
                if da and db and da != db:
                    caveats.append(f"speculative depth differs ({da} vs {db})")
                cands.setdefault(eng, []).append({"ratio": a / b, "alt_tok_s": a, "ours_tok_s": b, "ours_engine": o_eng,
                                                  "url": url, "conditions": cond, "spec": _spec_on(alt), "code": code,
                                                  "caveats": caveats})
    found = {}
    want_spec = bool(baseline and baseline.get("spec")) if baseline else True
    for eng, ps in cands.items():
        pool = [p for p in ps if not p["code"]] or ps  # a code prompt only when nothing else exists
        pool = [p for p in pool if p["spec"] == want_spec] or pool
        pool.sort(key=lambda p: p["ratio"])
        mid = pool[len(pool) // 2] if len(pool) % 2 else None
        ratio = mid["ratio"] if mid else (pool[len(pool) // 2 - 1]["ratio"] + pool[len(pool) // 2]["ratio"]) / 2
        show = mid or min(pool, key=lambda p: abs(p["ratio"] - ratio))
        found[eng] = dict(show, ratio=ratio, pairs=len(pool),
                          caveats=list(show["caveats"]) + (["a code prompt: drafts accept more on code"] if show["code"] else []))
    return found


def weigh_up(recipes, catalogue, slots):
    """Per machine: how fast each engine runs the model it serves, on its own box, judged like for like.

    - The baseline is our own measurement when one is recorded on the machine ("measured" in slots.json);
      published results for the engine we run are labelled as published, never as ours.
    - One-request machines compare one-request speeds; a code prompt (drafts accept more) or several requests
      at once is not comparable. The swarm ("load": "many") compares total throughput at the same number of
      requests at once.
    - A head-to-head (two engines on one rig, same conditions) outranks numbers from different rigs; its ratio
      applied to our measurement gives an estimate for our setup.
    - A faster result counts only at a quant that keeps quality (D10).
    """
    use = in_use(catalogue, slots)
    out = {}
    for s in slots:
        fam = family_key(s.get("benchmark_family") or "")
        ours = [name for name, where in use.items() if s["id"] in where]
        if not fam or not ours:
            continue
        load = s.get("load", "one")
        results = {}
        for r in recipes:
            eng = r.get("engine")
            if r.get("family") != fam or s.get("box") not in (r.get("boxes") or []) or not eng:
                continue
            if not r.get("measured", True) or not isinstance(r.get("tok_s"), (int, float)):
                continue
            results.setdefault(eng, []).append(_result(r, fam, prompt=r.get("prompt"), agg=r.get("agg") or [],
                                                       concurrency=r.get("concurrency"),
                                                       single=r.get("single_stream")))
        streams = _pick_streams({e: [f for x in rs for f in x["agg"]] for e, rs in results.items()}, ours) \
            if load == "many" else None
        m = s.get("measured") or {}
        baseline = None
        if m.get("tok_s") and load == "one":
            baseline = {"tok_s": m["tok_s"], "kind": "ours", "setup": m.get("setup"), "date": m.get("date"),
                        "source": m.get("source"), "prompt": m.get("prompt"), "spec": m.get("spec")}
        pairs = _pairs(results, ours, load, streams, baseline)
        rows = []
        for eng, rs in results.items():
            comparable, other = [], []
            for x in rs:
                if load == "many":
                    figs = sorted(x["agg"], key=lambda f: (f["streams"] != streams, abs(f["streams"] - (streams or 0))))
                    if not figs:
                        other.append(dict(x, why="one request at a time only; the swarm serves many at once"))
                        continue
                    f = figs[0]
                    caveats = [] if f["streams"] == streams else [f"measured at {f['streams']} at once"]
                    comparable.append(dict(x, tok_s=f["tok_s"], streams=f["streams"], caveats=caveats))
                    continue
                if x["prompt"] == "code":
                    other.append(dict(x, why=CODE_WHY))
                elif x["single"] is False:
                    other.append(dict(x, why=f"{x['concurrency']} requests at once"))
                else:
                    caveats = ([] if x["concurrency"] else ["requests at once not stated"]) + (
                        ["short prompt"] if x["prompt"] == "short" else [])
                    comparable.append(dict(x, caveats=caveats))
            good = [x for x in comparable if not x["below_floor"]]
            at_n = [x for x in good if load != "many" or x.get("streams") == streams]
            best = max(at_n or good, key=lambda x: x["tok_s"]) if good else None
            low = [x for x in comparable if x["below_floor"]]
            fastest = max(rs, key=lambda x: x["tok_s"])
            pair = pairs.get(eng)
            estimate = None
            if baseline and pair:
                gap = pair["ours_tok_s"] / baseline["tok_s"] - 1
                if any(c.startswith("speculative depth differs") for c in pair["caveats"]):
                    pair["caveats"].append("part of the gain comes from a different speculative setting, so no estimate")
                elif abs(gap) <= SIMILAR:
                    estimate = round(baseline["tok_s"] * pair["ratio"], 1)
                else:
                    pair["caveats"].append(f"their {pair['ours_engine']} ran {abs(gap) * 100:.0f}% "
                                           f"{'slower' if gap < 0 else 'faster'} than our measurement: their setup "
                                           "differs from ours, so no estimate")
            rows.append({"engine": eng, "engine_ours": eng in ours, "best": best, "results": len(rs),
                         "other": other + [dict(x, why="below the quality floor at this quant") for x in low],
                         "below_floor": not good and bool(low),
                         "best_tok_s": best["tok_s"] if best else max((x["tok_s"] for x in comparable), default=None),
                         "fastest_any": {"tok_s": fastest["tok_s"], "quant": fastest["quant"],
                                         "below_floor": fastest["below_floor"], "url": fastest["url"]},
                         "pair": pair, "estimate": estimate})
        our_best = max((r["best"]["tok_s"] for r in rows if r["engine_ours"] and r["best"]), default=None)
        reference = baseline["tok_s"] if baseline else our_best
        flagged = []
        for r in rows:
            if r["engine_ours"]:
                continue
            if r["pair"]:
                hit = r["pair"]["ratio"] >= FASTER
                r["confidence"] = "head-to-head" if hit else None
            else:
                hit = bool(reference and r["best"] and r["best"]["tok_s"] >= reference * FASTER)
                r["confidence"] = "different rigs" if hit else None
            if hit:
                flagged.append(r["engine"])
        rows.sort(key=lambda r: (not r["engine_ours"], r["best"] is None, -(r["best_tok_s"] or 0), r["engine"]))
        out[s["id"]] = {"family": fam, "box": s.get("box"), "load": load, "streams": streams, "ours": ours,
                        "baseline": baseline, "rows": rows,
                        "faster_than_ours": sorted(flagged, key=lambda e: [r["engine"] for r in rows].index(e)),
                        "ours_measured": our_best is not None}
    return out
