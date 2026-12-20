"""Benchmark collectors: Artificial Analysis (free API), BenchLM, llm-stats. Read-only GETs; text treated as data."""
import html as htmlmod
import json
import re

AA_BASE = "https://artificialanalysis.ai"
AA_LANGUAGE = {"artificial_analysis_intelligence_index": "overall", "artificial_analysis_coding_index": "coding",
               "artificial_analysis_agentic_index": "agentic"}
BENCHLM_CATEGORIES = [("coding", "coding"), ("agentic", "agentic"), ("reasoning", "reasoning")]
LLMSTATS_BENCHMARKS = [("swe-bench-verified", "coding"), ("livecodebench-v6", "coding"), ("gpqa", "reasoning"),
                       ("mmlu-pro", "reasoning"), ("browsecomp", "agentic"), ("mcp-atlas", "agentic"),
                       ("mmmu-pro", "vision"), ("mmmu", "vision"), ("ifeval", "instruction"),
                       ("aa-lcr", "long_context"), ("lvbench", "video")]
ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
CELL_RE = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S)


def _cells(row):
    return [htmlmod.unescape(re.sub(r"<[^>]+>", " ", c)).strip() for c in CELL_RE.findall(row)]


def _num(text):
    m = re.search(r"-?\d+(?:\.\d+)?", (text or "").replace(",", ""))
    return float(m.group(0)) if m else None


def _rec(source, purpose, name, value, sub="", lower_better=False):
    return {"source": source, "sub": sub, "purpose": purpose, "name": name, "value": value, "lower_better": lower_better}


def aa_language(payload):
    out = []
    for m in (payload or {}).get("data") or []:
        ev = m.get("evaluations") or {}
        for field, purpose in AA_LANGUAGE.items():
            if isinstance(ev.get(field), (int, float)):
                out.append(_rec("artificial-analysis", purpose, m.get("name"), float(ev[field])))
    return out


def benchlm_overall(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html or "", re.S)
    if not m:
        return []
    rows = (json.loads(m.group(1)).get("props", {}).get("pageProps", {}).get("directory") or {}).get("rows") or []
    return [_rec("benchlm", "overall", r[0], float(r[6]), sub="overall") for r in rows
            if isinstance(r, list) and len(r) > 6 and isinstance(r[6], (int, float)) and r[0]]


def benchlm_category(html, purpose):
    rows = ROW_RE.findall(html or "")
    if not rows:
        return []
    header = _cells(rows[0])
    col = next((i for i, h in enumerate(header) if h.lower().startswith("weighted")), None)
    if col is None:
        return []
    out = []
    for row in rows[1:]:
        cells = _cells(row)
        if len(cells) <= col:
            continue
        parts = [p for p in re.split(r"\s{2,}", cells[0]) if p]
        name = parts[1] if len(parts) > 1 and parts[0].isdigit() else (parts[0] if parts else None)
        value = _num(cells[col])
        if name and value is not None:
            out.append(_rec("benchlm", purpose, name, value, sub=purpose))
    return out


def llmstats_table(html, purpose, sub=""):
    out = []
    for row in ROW_RE.findall(html or ""):
        cells = _cells(row)
        if len(cells) < 3 or not cells[0].strip().isdigit():
            continue
        name = re.split(r"\s{2,}", cells[1].strip())[0]
        value = _num(cells[2])
        if name and value is not None:
            out.append(_rec("llm-stats", purpose, name, value, sub=sub or purpose))
    return out


BENCHLM_PAGE_KEYS = {"agentic": "agentic", "coding": "coding", "reasoning": "reasoning",
                     "instructionFollowing": "instruction", "multimodalGrounded": "vision", "multimodal": "vision"}
LLMSTATS_PURPOSE = [("swe-bench", "coding"), ("livecodebench", "coding"), ("terminal-bench", "agentic"),
                    ("browsecomp", "agentic"), ("mcp-atlas", "agentic"), ("tau", "agentic"), ("gpqa", "reasoning"),
                    ("humanity", "reasoning"), ("mmlu-pro", "reasoning"), ("mmmu", "vision"), ("charxiv", "vision"),
                    ("ifeval", "instruction"), ("aa-lcr", "long_context"), ("lvbench", "video"), ("videomme", "video")]


def _next_data(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html or "", re.S)
    return json.loads(m.group(1)).get("props", {}).get("pageProps", {}) if m else {}


def benchlm_slugs(html):
    """Family-name -> page slug for every model in BenchLM's directory."""
    from model_radar.scores import family_key
    rows = (_next_data(html).get("directory") or {}).get("rows") or []
    return {family_key(r[0]): r[1] for r in rows if isinstance(r, list) and len(r) > 1 and r[0] and r[1]}


def benchlm_model_page(html, name):
    out = []
    for c in (_next_data(html).get("pageData") or {}).get("categoryEvidence") or []:
        purpose = BENCHLM_PAGE_KEYS.get(c.get("key"))
        if purpose and isinstance(c.get("score"), (int, float)):
            out.append(_rec("benchlm", purpose, name, float(c["score"]), sub=purpose))
    return out


def _bench_slug(text):
    return re.sub(r"[^a-z0-9.]+", "-", (text or "").lower()).strip("-")


def llmstats_model_page(html, name):
    out = []
    for row in ROW_RE.findall(html or ""):
        cells = _cells(row)
        if len(cells) < 3 or cells[0].lower().startswith("benchmark"):
            continue
        bench = re.split(r"\s{2,}|\s\*", cells[0].strip())[0]
        slug = _bench_slug(bench)
        purpose = next((p for prefix, p in LLMSTATS_PURPOSE if slug.startswith(prefix)), None)
        m = re.search(r"(-?\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", cells[2].replace(",", ""))
        if purpose and m and float(m.group(2)) > 0:
            out.append(_rec("llm-stats", purpose, name, float(m.group(1)) / float(m.group(2)), sub=slug))
    return out


def llmstats_slug(name):
    s = re.sub(r"\(.*?\)", " ", name or "").strip().lower()
    return re.sub(r"[^a-z0-9.]+", "-", s).strip("-") or None


def collect_models(fetch, wanted, display_names, slugs, limit=60):
    """Per-model scorecards for the families we care about: this is what fills in mid-size local models."""
    records, ok, missing, failed = [], 0, 0, 0
    for fam in list(wanted)[:limit]:
        name = (display_names.get(fam) or [fam])[0]
        slug = slugs.get(fam)
        if slug:
            try:
                got = benchlm_model_page(fetch.get_text(f"https://benchlm.ai/models/{slug}"), name)
                records.extend(dict(r, family=fam, name=fam) for r in got)
                ok += 1
            except Exception:
                failed += 1
        tried = set()
        for guess in [llmstats_slug(n) for n in (display_names.get(fam) or [])] + [fam]:
            if not guess or guess in tried or len(tried) >= 2:
                continue
            tried.add(guess)
            try:
                got = llmstats_model_page(fetch.get_text(f"https://llm-stats.com/models/{guess}"), name)
            except Exception:
                got = []
            if not got:  # a 404, or a "not found" page served with 200: try the next spelling
                missing += 1
                continue
            records.extend(dict(r, family=fam, name=fam) for r in got)
            ok += 1
            break
    status = "ok" if failed == 0 else ("partial" if ok else "failed")
    detail = f"{ok} scorecards read, {missing} llm-stats pages not found, {failed} failed"
    return records, {"source": "bench:model-pages", "status": status, "count": len(records), "detail": detail}


def collect(fetch, have_aa_key):
    """All sources; returns (records, health rows). One failing page never stops the others."""
    records, health = [], []

    def run(name, calls):
        ok = failed = count = 0
        errors = []
        for label, fn in calls:
            try:
                got = fn()
            except Exception as exc:
                failed += 1
                errors.append(f"{label}: {exc}")
                continue
            ok += 1
            count += len(got)
            records.extend(got)
        status = "ok" if failed == 0 and ok else ("failed" if ok == 0 else "partial")
        health.append({"source": name, "status": status, "count": count,
                       "detail": f"{ok} ok, {failed} failed" + (" - " + "; ".join(errors[:2]) if errors else "")})

    if have_aa_key:
        run("bench:artificial-analysis", [  # media arenas, speech-to-text included, are read by radar.media
            ("language", lambda: aa_language(fetch.get_json(f"{AA_BASE}/api/v2/language/models/free")))])
    else:
        health.append({"source": "bench:artificial-analysis", "status": "not connected", "count": 0,
                       "detail": "no key file"})
    extras = {"benchlm_slugs": {}}

    def benchlm_models():
        html = fetch.get_text("https://benchlm.ai/models")
        extras["benchlm_slugs"] = benchlm_slugs(html)
        return benchlm_overall(html)

    run("bench:benchlm", [("models", benchlm_models)] +
        [(slug, lambda slug=slug, p=p: benchlm_category(fetch.get_text(f"https://benchlm.ai/{slug}"), p))
         for slug, p in BENCHLM_CATEGORIES])
    run("bench:llm-stats", [(slug, lambda slug=slug, p=p: llmstats_table(
        fetch.get_text(f"https://llm-stats.com/benchmarks/{slug}"), p, sub=slug)) for slug, p in LLMSTATS_BENCHMARKS])
    return records, health, extras
