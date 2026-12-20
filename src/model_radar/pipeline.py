"""One radar run: collect, record, sort, report. Reporting only: nothing is tested, downloaded or switched."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from model_radar import benchmarks as bench
from model_radar import collectors as col
from model_radar import engines as eng
from model_radar import judge
from model_radar import media
from model_radar import recipes as rcp
from model_radar.files import write_atomic
from model_radar.recipes import quant_bits
from model_radar.report import render_html, render_summary
from model_radar.scores import Scoreboard, family_key, item_family, recipe_family
from model_radar.sort import ORDER, classify_model
from model_radar.types import model_type

PEOPLE_REFRESH_S = 7 * 86400
MODEL_SECTIONS = {"alert": "alerts", "test": "tests", "watch": "watch"}


class _Sources:
    """Runs collectors grouped into families and records each family's health."""

    def __init__(self):
        self.health = []
        self.items = []

    def family(self, name, calls):
        ok = failed = count = 0
        errors = []
        for label, fn in calls:
            try:
                got = fn()
            except Exception as exc:  # one bad source must never stop the run
                failed += 1
                errors.append(f"{label}: {exc}")
                continue
            ok += 1
            count += len(got)
            self.items.extend(got)
        status = "ok" if failed == 0 else ("failed" if ok == 0 else "partial")
        detail = f"{ok} ok, {failed} failed" + (" - " + "; ".join(errors[:3]) if errors else "")
        self.health.append({"source": name, "status": status, "count": count, "detail": detail[:400]})

    def note(self, name, status, detail):
        self.health.append({"source": name, "status": status, "count": 0, "detail": detail})


def _people(conf, ledger, fetch, now_ts):
    watch = conf["watch"]
    cached = ledger.meta_get("gh_following")
    stamp = float(ledger.meta_get("gh_following_at", "0") or 0)
    if cached is None or now_ts - stamp > PEOPLE_REFRESH_S:
        try:
            follows = col.gh_following(fetch, watch["github_follow_source"])
            ledger.meta_set("gh_following", json.dumps(follows))
            ledger.meta_set("gh_following_at", str(now_ts))
        except Exception:
            follows = json.loads(cached) if cached else []
    else:
        follows = json.loads(cached)
    people = []
    for login in follows + list(watch.get("github_extra_people") or []):
        if login not in people and login != watch["github_follow_source"]:
            people.append(login)
    return people


def _read_inbox(inbox_path):
    if not inbox_path or not Path(inbox_path).exists():
        return []
    rows = []
    for line in Path(inbox_path).read_text().splitlines():
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def _bench_records(fetch, cache_path, cache_hours, now_ts, health):
    """Benchmark records, cached for a day (the Artificial Analysis free tier allows 100 calls a day)."""
    try:
        cached = json.loads(Path(cache_path).read_text())
        if now_ts - float(cached.get("at", 0)) < cache_hours * 3600 and cached.get("records"):
            health.extend(cached.get("health") or [])
            return cached["records"], cached.get("extras") or {}
    except (OSError, ValueError):
        pass
    records, rows, extras = bench.collect(fetch, bool(getattr(fetch, "aa_key", None)))
    if getattr(fetch, "aa_key", None):  # image, video, voice and transcription arenas: six calls a day
        mrecs, mrows = media.aa_media(fetch)
        records, rows = records + mrecs, rows + mrows
    health.extend(rows)
    if records:
        write_atomic(Path(cache_path), json.dumps({"at": now_ts, "records": records, "health": rows,
                                                   "extras": extras}))
    return records, extras


def _ts(iso):
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def _family_repos(pending, slots):
    """Hugging Face repo per benchmark family: the machine list's base repos, then original releases, then the
    base model an upload names."""
    repos = {family_key(s.get("benchmark_family") or ""): s["base_repo"] for s in slots
             if s.get("base_repo") and s.get("benchmark_family")}
    for item, *_ in pending:
        own = family_key(item.get("id") or "")
        if own and own not in repos and not item.get("base_relation"):
            repos[own] = item["id"]
    for item, *_ in pending:
        for b in item.get("base_models") or []:
            repos.setdefault(family_key(b), b)
    return repos


def _embedding_models(fetch, pending, slots, state_dir):
    """Embedding models to read from MTEB: this week's embedding uploads, the machine's own model, and the most
    downloaded open embedders (one listing call, cached a week with the MTEB results)."""
    models = [item["id"] for item, *_ in pending if model_type(item)["type"] == "embeddings"]
    models += [s["benchmark_family"] for s in slots
               if s.get("modality") == "embedding" and "/" in (s.get("benchmark_family") or "")]
    try:
        top = fetch.get_json("https://huggingface.co/api/models?pipeline_tag=feature-extraction&sort=downloads"
                             "&direction=-1&limit=20")
        models += [m["id"] for m in top or [] if m.get("id")]
    except Exception:
        pass
    seen = []
    for m in models:
        if m not in seen:
            seen.append(m)
    return seen[:40]


def _model_pages(fetch, wanted, display, slugs, cache_path, cache_hours, now_ts, limit):
    """Per-model scorecards, cached per family for a day."""
    try:
        cache = json.loads(Path(cache_path).read_text())
    except (OSError, ValueError):
        cache = {}
    fresh = {f: v for f, v in cache.items() if now_ts - float(v.get("at", 0)) < cache_hours * 3600}
    todo = [f for f in wanted if f not in fresh]
    records, row = bench.collect_models(fetch, todo, display, slugs, limit)
    by_fam = {}
    for r in records:
        by_fam.setdefault(r.get("family"), []).append(r)
    for f in todo[:limit]:
        fresh[f] = {"at": now_ts, "records": by_fam.get(f, [])}
    write_atomic(Path(cache_path), json.dumps(fresh))
    row["detail"] += f"; {len(wanted) - len(todo)} from today's cache"
    return [r for f in wanted if f in fresh for r in fresh[f]["records"]], row


def _fam(entry):
    """Benchmark family for a pending [item, result, variants?, base_params?] entry."""
    variants, bp = (entry[2], entry[3]) if len(entry) > 3 else (None, None)
    return item_family(entry[0], bp, variants)


OFFLOAD_RE = re.compile(r"(?i)offload|experts? (?:in|on|to) (?:cpu|ram|system)|n-cpu-moe|cpu-moe|-ot\b|hybrid|"
                        r"from nvme|mmap")


def _proven(ledger, boxes):
    """Families a published recipe already runs on one of our boxes, with how: {fam: {box: [proof]}}.
    A proof keeps the recipe's bit width and whether experts sit in system RAM, so a 1.5-bit build is not
    mistaken for a full-quality fit."""
    out = {}
    for item in ledger.items_of_kinds(("recipe", "recipe-repo")):
        fam = item.get("family") or recipe_family((item.get("title") or "").split("/")[-1])
        good = [b for b in item.get("boxes") or [] if b in boxes]
        if not fam or not good:
            continue
        text = " ".join(str(item.get(k) or "") for k in ("title", "quant", "note", "engine"))
        proof = {"bits": item.get("bits") or quant_bits(item.get("quant") or item.get("title")),
                 "offload": bool(OFFLOAD_RE.search(text)), "tok_s": item.get("tok_s") if item.get("measured") else None,
                 "url": item.get("url"), "title": item.get("title")}
        for b in good:
            out.setdefault(fam, {}).setdefault(b, []).append(proof)
    return out


def _best_known(board, slots, fits):
    """Best scored option per slot. An option scored on only part of the job (less of the slot's purposes than
    what runs there, or under half) cannot be called best: its number would rest on different evidence."""
    best = {}
    for s in slots:
        if s.get("modality", "llm") != "llm":  # media machines are judged per purpose (judge.media_rows)
            continue
        weights = s.get("purposes") or {}
        fams = {f for f in fits.get(s["id"], set()) if f}
        inc = board.match(family_key(s.get("benchmark_family") or "")) if s.get("benchmark_family") else None
        floor = 0.5
        if inc:
            fams.add(inc)
            floor = max(floor, board.slot_detail(inc, weights)["coverage"])
        scored = []
        for f in fams:
            d = board.slot_detail(f, weights)
            if d["value"] is not None and d["coverage"] >= floor - 1e-9:
                scored.append((d["value"], f))
        if scored:
            best[s["id"]] = max(scored)[1]
    return best


def run_once(conf, ledger, fetch, now, out_dir, x_rows=None, inbox_path=None, size_lookups=None, bench_records=None,
             discord_fetch=None, x_info=None):
    cfg, slots, watch = conf["radar"], conf["slots"], conf["watch"]
    if cfg["testing"]["enabled"] is not False or cfg["downloads"]["enabled"] is not False:
        raise RuntimeError("reporting-only build: testing and downloads must be disabled")
    now_ts = now.timestamp()
    since = now - timedelta(days=cfg["lookback_days"])
    src = _Sources()

    src.family("hf-labs", [(a, lambda a=a: col.hf_author_new(fetch, a, since, "hf-lab")) for a in watch["hf_labs"]])
    src.family("hf-quantisers", [(a, lambda a=a: col.hf_author_new(fetch, a, since, "hf-quantiser"))
                                 for a in watch["hf_quantisers"]])
    bases = sorted({s["base_repo"] for s in slots if s.get("base_repo")})
    src.family("hf-derivatives", [(b, lambda b=b: col.hf_derivatives(fetch, b, since)) for b in bases])
    src.family("hf-trending", [(t, lambda t=t: col.hf_trending(fetch, t, since)) for t in watch["hf_trending_tasks"]])
    src.family("github-engines", [(r, lambda r=r, s=s: col.gh_releases(fetch, r, s, since))
                                  for r, s in watch["github_engines"].items()])
    people = _people(conf, ledger, fetch, now_ts)
    src.family("github-people", [(p, lambda p=p: col.gh_person_activity(fetch, p, since)) for p in people])
    for site in watch["recipe_sites"]:
        src.family(f"recipes:{site['name']}", [(site["name"], lambda site=site: col.recipe_site(fetch, site))])
    for rs in watch.get("recipe_sources") or []:  # Sahil 18/12: recipes from more places than Mia's AI Lab
        label = rs.get("name") or rs["kind"]
        src.family(f"recipes:{label}", [(label, lambda rs=rs: rcp.fetch_source(fetch, rs, since))])
    if not watch.get("x_enabled"):
        src.note("x", "off", "X is switched off in settings")
    elif x_rows is None:
        where = (x_info or {}).get("path")
        src.note("x", "no posts yet", "X is on, but no posts have been copied from your X scout yet"
                 + (f" (they are kept in {where})" if where else ""))
    else:
        src.family("x", [("X scout posts", lambda: col.x_rows_items(x_rows, watch["x_handles"]))])
        age = (x_info or {}).get("age_hours")
        if age is not None and age > 24:
            src.note("x posts", "stale", f"no new posts from your X scout for {int(age)} hours: is the X scout "
                                         "running?")
    missing = (x_info or {}).get("not_found") or []
    if watch.get("x_enabled") and missing:
        src.note("x accounts", "check", "X has no public account for " + ", ".join("@" + h for h in missing)
                 + ": fix or remove them in settings")
    # Sahil 18/12 (4B): Reddit blocks this machine; models shared in the Nous Discord (via a community lookup) replace it.
    if discord_fetch is None:
        src.note("discord", "not connected", "no community lookup is set up (watch.json: community)")
    else:
        trusted_people = (watch.get("community") or {}).get("trusted_people", 2)
        src.family("discord", [("Nous Discord", lambda: col.discord_items(discord_fetch(), trusted_people))])

    # De-duplicate within the run; a full model record beats a pointer to the same artefact.
    merged = {}
    for item in src.items:
        prev = merged.get(item["key"])
        if prev is None or (item.get("kind") == "model" and prev.get("kind") != "model"):
            if prev is not None and prev.get("trusted"):
                item = dict(item, trusted=True)
            merged[item["key"]] = item
        elif item.get("trusted"):
            prev["trusted"] = True

    inbox = _read_inbox(inbox_path)
    forwards = []
    for f in inbox:
        url = f.get("url") or ""
        key = col.resolve_link(url) or f"url:{url}"
        first = ledger.first_seen(key)
        caught = first is not None and first <= float(f.get("at") or now_ts)
        ledger.add_forward(url, key, f.get("note"), float(f.get("at") or now_ts), caught)
        forwards.append({"key": key, "title": f.get("note") or url, "url": url, "caught": caught,
                         "note": "already found by the radar" if caught else "new to the radar"})
        if key not in merged:
            merged[key] = {"key": key, "kind": "forward", "source": "forward", "title": url, "url": url,
                           "author": None, "trusted": True,
                           "created_at": datetime.fromtimestamp(float(f.get("at") or now_ts), timezone.utc).isoformat()}
        else:
            merged[key]["trusted"] = True
    if inbox_path and Path(inbox_path).exists():
        Path(inbox_path).write_text("")

    new_items, recheck = [], []
    for item in merged.values():
        if ledger.upsert_item(item, now_ts):
            new_items.append(item)
        elif item.get("kind") == "model":
            recheck.append(item["key"])

    budget = cfg.get("size_lookups_per_run", 40) if size_lookups is None else size_lookups
    # Base-model sizes are cached across runs: one lookup per base repo serves every upload built on it.
    base_cache_path = Path(out_dir).parent / "base-params.json"
    try:
        stored = json.loads(base_cache_path.read_text())
    except (OSError, ValueError):
        stored = {}
    base_params_cache = {b: v["params"] for b, v in stored.items()
                         if v.get("params") and now_ts - float(v.get("at", 0)) < 30 * 86400}
    sections = {"alerts": [], "tests": [], "watch": [], "engines": [], "recipes": [], "people": [], "x": []}
    counts = {"new": len(new_items), "alert": 0, "test": 0, "watch": 0, "ignore": 0, "engines": 0, "recipes": 0,
              "people": 0, "x": 0}

    def base_params(bases):
        out = {}
        for b in bases:
            if b not in base_params_cache:
                try:
                    base_params_cache[b] = col.hf_model(fetch, b, "hf-base").get("params")
                except Exception:
                    base_params_cache[b] = None
                if base_params_cache[b]:
                    stored[b] = {"params": base_params_cache[b], "at": now_ts}
            if base_params_cache[b]:
                out[b] = base_params_cache[b]
        return out

    pending = []  # [item, result] pairs for model records, sized after the loop
    for item in new_items:
        kind = item.get("kind")
        if item["key"].startswith("hf:") and kind != "model":
            try:  # a link from X or a forward: judge the real repo, not the post
                full = col.hf_model(fetch, item["key"][3:], item.get("source"))
                full["trusted"] = bool(item.get("trusted"))
                ledger.upsert_item(full, now_ts)
                item, kind = full, "model"
            except Exception:
                pass
        if kind == "model":
            pending.append([item, classify_model(item, cfg, slots, watch, now_ts=now_ts)])
        elif kind == "engine-release":
            sections["engines"].append(dict(key=item["key"], title=item["title"], url=item.get("url"),
                                            slots=item.get("slots"), flags=["pre-release"] if item.get("prerelease") else []))
        elif kind in ("recipe", "recipe-repo"):
            if item.get("fits_us"):
                sections["recipes"].append(dict(
                    key=item["key"], title=item["title"], url=item.get("url"), boxes=item.get("boxes"),
                    note=item.get("note") or item.get("site"), site=item.get("site"), source=item.get("source"),
                    engine=item.get("engine"), family=item.get("family"), model=item.get("model"),
                    tok_s=item.get("tok_s"), quant=item.get("quant"), spec=item.get("spec"),
                    source_url=item.get("source_url"), created_at=item.get("created_at"), stars=item.get("stars")))
            else:
                counts["ignore"] += 1
        elif kind in ("new-repo", "person-release"):
            sections["people"].append(dict(key=item["key"], title=item["title"], url=item.get("url")))
        elif kind in ("x-pointer", "x-post"):
            sections["x"].append(dict(key=item["key"], title=item.get("title"), url=item.get("url"),
                                      note=f"{item.get('source')} -> {item.get('pointer') or 'post'}"))
    # Every derived upload is sized from its base model's real parameter count, not its name (audit 18/12).
    # Real file sizes (a budgeted lookup per repo) go to the strongest candidates first.
    for entry in sorted(pending, key=lambda e: (-ORDER[e[1]["disposition"]], -(e[0].get("likes") or 0))):
        item, result = entry
        bp = (base_params(item.get("base_models") or [])
              if item.get("base_relation") in ("finetune", "merge", "quantized") else None)
        variants = None
        if result["disposition"] != "ignore" and budget > 0:
            budget -= 1
            try:
                variants = col.hf_variants(fetch, item["id"])
            except Exception:
                variants = None
        entry[1] = classify_model(item, cfg, slots, watch, variants=variants, base_params=bp, now_ts=now_ts)
        entry.extend([variants, bp])
    if stored:
        write_atomic(base_cache_path, json.dumps(stored, sort_keys=True))

    # Benchmarks: per-purpose scores cross-checked across sources, then judged slot by slot.
    bcfg = cfg.get("benchmarks", {})
    state_dir = Path(out_dir).parent
    caches = {name: _read_json(state_dir / f"{name}.json") for name in ("open-weights", "model-info", "mteb-cache")}
    bench_health = []
    extras = {}
    if bench_records is not None:
        records = bench_records
    else:
        records, extras = _bench_records(fetch, Path(out_dir).parent / "bench-cache.json",
                                         bcfg.get("cache_hours", 24), now_ts, bench_health)
    if not records:
        bench_health.append({"source": "benchmarks", "status": "failed", "count": 0,
                             "detail": "no benchmark data: sorted without the benchmark filter this run"})
    proven = _proven(ledger, set(cfg["boxes"]))
    for entry in pending:
        variants, bp = (entry[2], entry[3]) if len(entry) > 2 else (None, None)
        entry[1] = classify_model(entry[0], cfg, slots, watch, variants=variants, base_params=bp, proven=proven,
                                  now_ts=now_ts)
    if records and bench_records is None:
        display = {}
        for r in records:
            display.setdefault(family_key(r.get("name")), []).append(r.get("name"))
        wanted = []
        for fam in [family_key(s.get("benchmark_family") or "") for s in slots] + [
                _fam(e) for e in pending if e[1]["disposition"] != "ignore"]:
            if fam and fam not in wanted:
                wanted.append(fam)
        for e in pending:
            fam = _fam(e)
            if fam:
                own = family_key(e[0].get("id") or "") == fam
                source = e[0].get("id") if own or not e[0].get("base_models") else e[0]["base_models"][0]
                display.setdefault(fam, []).append((source or "").split("/")[-1])
        pages, row = _model_pages(fetch, wanted, display, extras.get("benchlm_slugs", {}),
                                  Path(out_dir).parent / "bench-pages.json", bcfg.get("cache_hours", 24), now_ts,
                                  bcfg.get("model_pages_per_run", 60))
        records = records + pages
        bench_health.append(row)
        emb = _embedding_models(fetch, pending, slots, state_dir)
        mrecs, mrow = media.mteb(fetch, emb, caches["mteb-cache"], now_ts)
        records = records + mrecs
        bench_health.append(mrow)
    focus = [family_key(s.get("benchmark_family") or "") for s in slots if s.get("benchmark_family")]
    focus += [_fam(e) for e in pending if e[1]["disposition"] != "ignore"]
    board = Scoreboard(records, bcfg.get("min_sources", 2), bcfg.get("dispute_points", 10.0),
                       focus=[f for f in focus if f], margins=bcfg.get("margins")) if records else None
    fits, low_bit = {}, {}
    box_of_slot = {s["id"]: s["box"] for s in slots}
    if board:
        for entry in pending:
            fam = board.match(_fam(entry))
            for sid in entry[1]["slots"]:
                if f"low-bit-fit:{box_of_slot.get(sid)}" in entry[1]["flags"]:
                    low_bit.setdefault(sid, {}).setdefault(fam, entry)  # runs there only below the quality floor
                    continue
                fits.setdefault(sid, set()).add(fam)
    best_known = _best_known(board, slots, fits) if board else {}
    if board:
        for entry in pending:
            variants, bp = (entry[2], entry[3]) if len(entry) > 2 else (None, None)
            entry[1] = classify_model(entry[0], cfg, slots, watch, variants=variants, base_params=bp, proven=proven,
                                      scoreboard=board, best_known=best_known, now_ts=now_ts)
    # Uploads set aside as low signal in the last week are re-judged with today's likes and downloads; a
    # promotion is reported with its reason (Sahil 18/12 (c): uploads were judged once, on day one).
    promoted = []
    for key in recheck:
        old = ledger.get_disposition(key)
        item = ledger.get_item(key)
        if not old or not item or old["disposition"] != "ignore" or not any(
                "low signal" in r or "low-signal" in r for r in old.get("reasons") or []):
            continue
        if not item.get("created_at") or now_ts - _ts(item["created_at"]) > cfg["lookback_days"] * 86400:
            continue
        bp = (base_params(item.get("base_models") or [])
              if item.get("base_relation") in ("finetune", "merge", "quantized") else None)
        result = classify_model(item, cfg, slots, watch, base_params=bp, proven=proven, scoreboard=board,
                                best_known=best_known, now_ts=now_ts)
        if ORDER[result["disposition"]] <= ORDER["ignore"]:
            continue
        result["reasons"].append(f"promoted on a re-check: now {item.get('likes') or 0} likes and "
                                 f"{item.get('downloads') or 0} downloads")
        result["flags"].append("promoted")
        result["type"] = model_type(item)["type"]
        ledger.set_disposition(key, result, now_ts)
        counts[result["disposition"]] += 1
        entry = dict(key=key, title=item.get("title"), url=item.get("url"), slots=result["slots"],
                     reasons=result["reasons"], flags=result["flags"], fit=result["fit"], likes=item.get("likes"),
                     source=item.get("source"), type=result["type"])
        promoted.append(entry)
        if result["disposition"] in MODEL_SECTIONS:
            sections[MODEL_SECTIONS[result["disposition"]]].append(entry)
    counts["promoted"] = len(promoted)
    counts["too_early"] = sum(1 for e in pending if "too-early" in e[1]["flags"])
    counts["outclassed"] = sum(1 for e in pending if "outclassed" in e[1]["flags"])
    counts["one_source_drops"] = sum(1 for e in pending if "dropped-on-one-source" in e[1]["flags"])
    sections["dropped"] = [dict(key=e[0]["key"], title=e[0].get("title"), url=e[0].get("url"), reasons=e[1]["reasons"],
                                flags=e[1]["flags"], likes=e[0].get("likes"))
                           for e in pending if "dropped-on-one-source" in e[1]["flags"]]
    types = {}
    for item, result, *_ in pending:
        result["type"] = model_type(item)["type"]
        types[result["type"]] = types.get(result["type"], 0) + 1
        ledger.set_disposition(item["key"], result, now_ts)
        counts[result["disposition"]] += 1
        if result["disposition"] in MODEL_SECTIONS:
            sections[MODEL_SECTIONS[result["disposition"]]].append(dict(
                key=item["key"], title=item.get("title"), url=item.get("url"), slots=result["slots"],
                reasons=result["reasons"], flags=result["flags"], fit=result["fit"],
                likes=item.get("likes"), source=item.get("source"), type=result["type"]))
    for e in sections["engines"]:
        more = merged.get(e["key"], {}).get("more_in_window")
        if more:
            e["note"] = f"plus {more} earlier release{'s' if more > 1 else ''} this week"
    for key in ("engines", "recipes", "people", "x"):
        counts[key] = len(sections[key])
    for key in ("alerts", "tests", "watch"):
        sections[key].sort(key=lambda e: -(e.get("likes") or 0))

    slot_rows = []
    for s in slots:
        best = None
        for disp in ("alerts", "tests"):
            for e in sections[disp]:
                if s["id"] in (e.get("slots") or []):
                    best = best or e["title"]
        row = {"id": s["id"], "label": s["label"], "incumbent": s.get("incumbent"), "best": best}
        if board and s.get("purposes"):
            inc = board.match(family_key(s.get("benchmark_family") or "")) if s.get("benchmark_family") else None
            cur = board.slot_detail(inc, s["purposes"]) if inc else None
            row["current_score"] = round(cur["value"], 1) if cur and cur["value"] is not None else None
            row["current_coverage"] = round(cur["coverage"], 2) if cur else 0.0
            row["current_missing"] = cur["missing"] if cur else list(s["purposes"])
            bk = best_known.get(s["id"])
            row["best_known"] = bk
            if bk:
                d = board.slot_detail(bk, s["purposes"])
                row["best_score"] = round(d["value"], 1) if d["value"] is not None else None
                row["best_coverage"] = round(d["coverage"], 2)
                if inc and bk != inc:  # like-for-like: only tests both models took
                    row["delta"] = board.compare(bk, inc, s["purposes"], bcfg.get("margin", 3.0))
            if inc and cur and cur["value"] is not None:  # where what runs stands among the options that fit
                floor = cur["coverage"]
                ranked = sorted({f for f in (fits.get(s["id"]) or set()) | {inc} if f}, key=lambda f: -(
                    board.slot_detail(f, s["purposes"])["value"] or -1))
                ranked = [f for f in ranked if board.slot_detail(f, s["purposes"])["value"] is not None
                          and board.slot_detail(f, s["purposes"])["coverage"] >= min(floor, 0.5) - 1e-9]
                row["current_rank"] = ranked.index(inc) + 1 if inc in ranked else None
                row["rank_of"] = len(ranked)
            options = []
            for fam, entry in sorted((low_bit.get(s["id"]) or {}).items()):
                d = board.slot_detail(fam, s["purposes"]) if fam else {"value": None}
                if fam in (inc, bk) or fam in (fits.get(s["id"]) or set()) or d["value"] is None:
                    continue
                proofs = (proven.get(fam) or {}).get(s["box"]) or []
                bits = max((p["bits"] for p in proofs if p.get("bits")), default=None)
                speeds = [p["tok_s"] for p in proofs if p.get("tok_s")]
                options.append({"family": fam, "score": round(d["value"], 1), "coverage": round(d["coverage"], 2),
                                "bits": bits, "fit": entry[1]["fit"].get(s["box"]),
                                "tok_s": max(speeds) if speeds else None,
                                "url": next((p["url"] for p in proofs if p.get("url")), None)})
            row["low_bit_options"] = sorted(options, key=lambda o: -o["score"])
        slot_rows.append(row)

    # Engines: what each machine runs, the alternatives, and measured speeds from every recipe seen so far.
    catalogue = conf.get("engines") or []
    all_recipes = ledger.items_of_kinds(["recipe", "recipe-repo"])
    engine_status = eng.status(fetch, catalogue, since) if catalogue else {}
    use = eng.in_use(catalogue, slots)
    evidence = eng.evidence(all_recipes, catalogue)
    engine_catalogue = [dict(e, in_use=use.get(e["name"], []), github=engine_status.get(e["name"]),
                             evidence=evidence["engines"].get(e["name"])) for e in catalogue]
    weigh = eng.weigh_up(all_recipes, catalogue, slots)
    for row in slot_rows:
        if row["id"] in weigh:
            row["engines"] = weigh[row["id"]]
    if catalogue:
        failed = sum(1 for s in engine_status.values() if s.get("status") != "ok")
        status = "ok" if not failed else ("partial" if failed < len(catalogue) else "failed")
        src.health.append({"source": "engines", "status": status, "count": len(catalogue),
                           "detail": f"{len(catalogue) - failed} engines read, {failed} failed"})

    # Media machines, sizes, context and the live servers (Sahil 18/12 (b) and (d); audit: machine list vs servers).
    family_info, live = {}, judge.live_check(fetch, slots)
    if board:
        names, makers = {}, {}
        for r in records:
            names.setdefault(family_key(r.get("name")), r.get("name"))
            if r.get("creator"):
                makers.setdefault(r.get("name"), r["creator"])
        media_purposes = {p for s in slots if s.get("modality") != "llm" for p in (s.get("purposes") or {})}
        wanted = {}
        for p in media_purposes - {"embeddings"}:  # MTEB names are Hugging Face repos already
            ranked = sorted(board.table.get(p, {}), key=lambda f: -board.score(f, p)["value"])
            for f in ranked[:150]:  # every arena entry: open models often rank below the closed leaders (run 14)
                if f in names:
                    wanted.setdefault(names[f], {"name": names[f], "creator": makers.get(names[f]), "purpose": p})
        found = media.open_weights(fetch, [wanted[n] for n in sorted(wanted)], caches["open-weights"], now_ts)
        open_map = {family_key(n): v for n, v in found.items() if v}
        for f in board.table.get("embeddings", {}):  # MTEB names are Hugging Face repos already
            open_map[f] = {"repo": names.get(f)}
        repos = _family_repos(pending, slots)
        infos = {}
        for repo in sorted({v["repo"] for v in open_map.values() if v.get("repo")}):
            infos[repo] = judge.model_info(fetch, repo, caches["model-info"], now_ts, with_files=True)
        llm_fams = {f for f in focus if f} | set(best_known.values()) | {
            o["family"] for r in slot_rows for o in r.get("low_bit_options") or []}
        for fam in sorted(llm_fams):
            repo = repos.get(fam)
            if repo:
                family_info[fam] = dict(judge.model_info(fetch, repo, caches["model-info"], now_ts), repo=repo)
        for row, s in zip(slot_rows, slots):
            if s.get("modality") != "llm" and s.get("purposes"):
                row["purpose_rows"] = judge.media_rows(board, s, open_map, infos)
            row["served_context"] = s.get("served_context")
            if s.get("measured"):
                row["measured"] = s["measured"]
    for name, data in caches.items():
        if data:
            write_atomic(state_dir / f"{name}.json", json.dumps(data, sort_keys=True))

    purposes, profile_best = {}, {}
    if board:
        local = {f for fams in fits.values() for f in fams if f} | set(best_known.values())
        wanted = sorted({p for s in slots for p in (s.get("purposes") or {})} |
                        {p for k, v in conf.get("profiles", {}).items() if not k.startswith("_") for p in v})
        for p in wanted:
            ranked = [(board.score(f, p), f) for f in local]
            ranked = sorted(((sc["value"], sc["n"], f) for sc, f in ranked if sc), reverse=True)[:5]
            purposes[p] = [{"family": f, "score": round(v, 1), "sources": n} for v, n, f in ranked]
        for prof, needs in conf.get("profiles", {}).items():
            if prof.startswith("_"):
                continue
            weights = {p: 1.0 for p in needs}
            details = [(board.slot_detail(f, weights), f) for f in local]
            scored = sorted(((d["value"], f) for d, f in details if d["value"] is not None and d["coverage"] >= 0.5),
                            key=lambda t: -t[0])
            top = scored[:1]
            missing = [p for p in needs if not any(board.score(f, p) for f in local)]
            profile_best[prof] = {"best": top[0][1] if top else None, "score": round(top[0][0], 1) if top else None,
                                  "needs": needs, "no_source_yet": missing}

    all_forwards = ledger.forwards()
    marks = ledger.marks()
    run = {
        "generated_at": now.isoformat(), "since": since.isoformat(), "testing_enabled": False,
        "counts": counts, **sections, "forwards": forwards, "health": src.health + bench_health, "slots": slot_rows,
        "purposes": purposes, "profiles": profile_best, "credit": bcfg.get("credit", ""), "types": types,
        "engine_catalogue": engine_catalogue, "engines_untracked": evidence["untracked"],
        "family_info": family_info, "live": live, "promoted": promoted,
        "metrics": {"forwards_total": len(all_forwards), "forwards_caught": sum(1 for f in all_forwards if f["caught"]),
                    "recs_7d": ledger.count_dispositions_since("test", now_ts - 7 * 86400),
                    "marks_yes": sum(1 for m in marks if m["verdict"] == "yes"),
                    "marks_no": sum(1 for m in marks if m["verdict"] == "no")},
    }
    out = Path(out_dir)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    for folder in (out / stamp, out / "latest"):
        write_atomic(folder / "run.json", json.dumps(run, indent=2, default=str))
        write_atomic(folder / "report.html", render_html(run))
        write_atomic(folder / "summary.txt", render_summary(run, str(out / stamp / "report.html")) + "\n")
    ledger.meta_set("last_run", now.isoformat())
    run["report_path"] = str(out / stamp / "report.html")
    return run
