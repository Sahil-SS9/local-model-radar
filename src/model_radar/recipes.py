"""Recipes and measured speeds from more places than Mia's AI Lab (Sahil 18/12: "the current recipes only really
pull from Miaai-labs").

Each source turns into recipe items of one shape: model, engine, hardware box, quant, measured tok/s where the
source gives one, a link, and the date where known. The pipeline runs each source on its own, so one failing
source never stops the others. GET only.
"""
import html as htmlmod
import re
import urllib.parse

from model_radar.net import web_url
from model_radar.scores import LABEL_BITS, family_key, recipe_family

GH_API = "https://api.github.com"
OUR_BOXES = ("spark", "spark_pair", "rig_single", "rig_dual")
ENGINES = [  # canonical name, pattern (checked in order: forks and wrappers before their parents)
    ("ik_llama.cpp", r"ik[_-]?llama"),
    ("Turbofit", r"turbofit"),
    ("veloGB10", r"velo-?gb10"),
    ("TensorFold", r"tensor-?fold|ternsorfold"),
    ("SGLang", r"sglang"),
    ("TensorRT-LLM", r"tensorrt[- ]?llm|trt[- ]?llm|trtllm"),
    ("vLLM", r"vllm|eugr"),
    ("llama.cpp", r"llama[._-]?cpp|llamacpp|llama-server|llama\.cpp"),
    ("ExLlamaV3", r"exllama|tabbyapi"),  # EXL3 is a file format several engines serve, not the engine
    ("Ollama", r"ollama"),
    ("LM Studio", r"lm ?studio"),
    ("KTransformers", r"ktransformers"),
    ("SparkInfer", r"sparkinfer"),
    ("DSpark", r"dspark"),
    ("ds4", r"(?<![a-z])ds4(?![a-z])|dwarfstar"),
    ("Atlas", r"(?<![a-z])atlas(?![a-z])"),
    ("Lucebox", r"lucebox"),
    ("Strata", r"polystrata|(?<![a-z])strata(?![a-z])"),
    ("MLX", r"(?<![a-z])mlx(?![a-z])"),
    ("mistral.rs", r"mistral\.?rs"),
    ("FlashNext", r"flashnext"),
    ("ComfyUI", r"comfy"),
    ("Kokoro", r"kokoro"),
    ("faster-whisper", r"faster-?whisper"),
    ("whisper.cpp", r"whisper\.cpp"),
    ("Nunchaku", r"nunchaku"),
    ("stable-diffusion.cpp", r"stable-diffusion\.cpp|sd\.cpp"),
    ("NVIDIA NIM", r"(?<![a-z])nim(?![a-z])"),
    ("Oobabooga", r"oobabooga|text-generation-webui"),
    ("OpenJet", r"openjet"),
    ("QEngine", r"qengine"),
    ("chonkengine", r"chonkengine"),
]
TOK_S = re.compile(r"(?i)(\d+(?:[.,]\d+)?)\s*(?:tok/s|tokens/s|tokens per second|t/s|tps)\b")
MEASURED_SOURCES = ("rigbase", "sparkbench", "gpuwerk")  # structured benchmark tables; free text is a claim
GGUF_LABEL = re.compile(r"(?i)(?<![A-Za-z0-9])(UD-)?(I?Q\d_(?:K_)?[A-Z0-9]+|Q\d_\d|BF16|F16)(?![A-Za-z0-9])")
BPW_LABEL = re.compile(r"(?i)(EXL[23]\s*)?(\d+(?:\.\d+)?)\s*-?bpw")
FAMILY_BITS = [(re.compile(r"(?i)nvfp4"), 4.5), (re.compile(r"(?i)mxfp4"), 4.25),
               (re.compile(r"(?i)w4a16|awq|gptq|int4|autoround"), 4.25), (re.compile(r"(?i)fp8|int8|w8a8|mxfp8"), 8.0),
               (re.compile(r"(?i)bf16|fp16"), 16.0)]
KV_CACHE = re.compile(r"(?i)\b(fp8|int8|q8|q4)\s*kv\b|\bkv\s*(cache\s*)?(fp8|int8|q8|q4)\b")


def quant_of(text):
    """Quant label named in free text (titles of results and posts), or None."""
    s = text or ""
    m = BPW_LABEL.search(s)
    if m:
        return f"{(m.group(1) or '').strip().upper()} {m.group(2)} bpw".strip()
    m = GGUF_LABEL.search(s)
    if m:
        return (m.group(1) or "").upper() + m.group(2).upper()
    for word in ("NVFP4", "MXFP4", "MXFP8", "FP8", "AWQ", "GPTQ", "W4A16", "INT4", "INT8"):
        if re.search(rf"(?i)(?<![a-z0-9]){word}(?![a-z0-9])", s):
            return word
    return None


def quant_bits(label):
    """Bits per weight for a quant label; the weights' format, not the KV cache's. None when unknown."""
    s = KV_CACHE.sub(" ", label or "")
    m = BPW_LABEL.search(s)
    if m:
        return float(m.group(2))
    m = GGUF_LABEL.search(s)
    if m:
        return LABEL_BITS.get(m.group(2).upper())
    for pattern, bits in FAMILY_BITS:
        if pattern.search(s):
            return bits
    return None
RELEVANT_REPO = re.compile(r"(?i)(recipe|serv(e|ing)|inference|tok/s|bpw|nvfp4|exl3|gguf|quant|deploy|docker|launch)")


def engine_of(text):
    s = (text or "").lower()
    for name, pattern in ENGINES:
        if re.search(pattern, s):
            return name
    return None


def box_of(text):
    """Hardware boxes named in free text. A pair of Sparks is not one Spark; one 3090 is not two; an RTX Spark
    laptop chip (N1X) is not a DGX Spark (GB10); three or more 3090s are not our rig."""
    s = (text or "").lower().replace("×", "x")
    if re.search(r"rtx\s*spark|\bn1x\b", s) and not re.search(r"dgx|gb10", s):
        return ["other-hw"]
    if re.search(r"(?<![0-9])([3-9]|three|four)\s*x?\s*(nvidia\s*)?(dgx\s*)?(sparks?|gb10s?)\b", s):
        return ["more-sparks"]
    if re.search(r"(?<![0-9])(2|two|dual|pair of)\s*x?\s*(nvidia\s*)?(dgx\s*)?(sparks?|gb10s?)\b", s) or "dgx sparks" in s:
        return ["spark_pair"]
    if re.search(r"(?<![0-9])([3-9]|1[0-6]|three|four|six|eight)\s*x?\s*(?:[a-z]+\s+){0,2}(rtx\s*)?3090", s):
        return ["more-3090s"]
    boxes = []
    if re.search(r"dgx[\s-]*spark|gb10", s):
        boxes.append("spark")
    if re.search(r"(?<![0-9])(2|two|dual)\s*x?\s*(?:[a-z]+\s+){0,2}(rtx\s*)?3090", s):
        boxes.append("rig_dual")
    elif re.search(r"(?<![0-9])3090(?![0-9])", s):
        boxes.append("rig_single")
    if not boxes and re.search(r"(4090|5090|6000|h100|h200|b200|a100|mac|m[1-4] (max|ultra)|strix)", s):
        boxes.append("other-hw")
    return boxes


# The opt-in matcher is deliberately conservative with free-text measurements: do not
# attribute multi-chip, mobile, model-suffix or ambiguous mixed-card runs to a bare alias.
_MULTI = re.compile(r"\b(?:[2-9]|[1-9][0-9]+)\s*x\s*(?=[a-z0-9])|\bx\s*(?:[2-9]|[1-9][0-9]+)\b|"
                    r"\b(?:dual|triple|quad|pair of|two|three|four|multi gpu)\b|"
                    r"\b(?:tp|tensor parallel|gpus)\s*[:=]\s*(?:[2-9]|[1-9][0-9]+)\b|"
                    r"\b(?:[2-9]|[1-9][0-9]+)\s+(?:nvidia |geforce |amd )*(?:rtx|gtx|radeon|dgx|(?:30|40|50)\d{2})\b|"
                    r"\b(?:[2-9]|[1-9][0-9])\s*x(?![a-z0-9])")
_CARD = re.compile(r"\b(?:(?:rtx|gtx|rx)\s*(?:pro\s*)?\d{3,5}[a-z]*|"
                   r"(?:30|40|50)\d{2}[a-z]*|(?:a|h|b|l|mi)\d{2,4}[a-z]*)\b")
_CARD_LIST = re.compile(r"(?:\s*\d+\s*gb)?\s*(?:[;,&/]|\band\b)\s*(?:(?:nvidia|geforce|amd|radeon)\s*)*")
_GPU_SUFFIX = re.compile(r"\s+(?:ti|super|d|d v2|m|xt|xtx|mobile|laptop)\b")
_APPLE = re.compile(r"\bm\d$")
_APPLE_SUFFIX = re.compile(r"\s+(?:pro|max|ultra)\b")
_MOBILE = re.compile(r"\b(?:laptop|mobile|max q|notebook)\b")


def _hardware_text(text):
    text = str(text or "").lower().replace("×", "x")
    return re.sub(r"[\s_-]+", " ", text).strip()


def _card_names(text):
    return {re.sub(r"^(rtx|gtx|rx)\s*", "", m[0]) for m in _CARD.finditer(_hardware_text(text))}


def _match_identity(spec):
    # Exact, normalised configuration identity, not overlap of aliases: a shared
    # alias is not proof that the two configurations describe the same hardware.
    terms = sorted({_hardware_text(t) for t in spec.get("match") or ()} - {""})
    return {"kind": spec.get("kind", "other"), "terms": terms, "usable_gb": spec.get("usable_gb")} if terms else None


def _label_disagrees(spec):
    """A label naming one card while the match terms name another: edited halfway, so nothing is proof for it."""
    named = _card_names(spec.get("label"))
    terms = set().union(*(_card_names(t) for t in spec.get("match") or ()))
    return bool(named and terms and not named & terms)


def recipe_hardware_boxes(recipe, hardware):
    """Current size IDs supported by a saved recipe, never inferred from its title or label."""
    matched = recipe.get("hardware_match", {})
    if not isinstance(matched, dict):
        return []
    out = []
    for box in recipe.get("boxes") or []:
        if box not in hardware:
            continue
        now = _match_identity(hardware[box])
        # A fieldless record has the old shipped meaning, never a custom one.
        saved = matched.get(box) if "hardware_match" in recipe else "shipped"
        if saved == "shipped":
            if now is None and box in OUR_BOXES and not hardware[box].get("repurposed"):
                out.append(box)
        elif now is not None and now == saved and not _label_disagrees(hardware[box]):
            out.append(box)
    return out


def _record_matches(recipe, custom, hardware):
    if custom:
        recipe["fits_us"] = True
        recipe["hardware_match"] = {box: _match_identity(hardware[box]) if box in custom else "shipped"
                                    for box in recipe["boxes"]}


def _custom_boxes(text, hardware):
    if not hardware:
        return []
    text = _hardware_text(text)
    cards = list(_CARD.finditer(text))
    if len(_card_names(text)) > 1:
        return []
    if any(_CARD_LIST.fullmatch(text[a.end():b.start()]) for a, b in zip(cards, cards[1:])):
        return []  # "RTX 4090; RTX 4090" lists two cards
    if "+" in text and len(cards) > 1:
        return []
    hits = []
    for key, spec in hardware.items():
        for alias in spec.get("match") or ():
            term = _hardware_text(alias)
            match = re.search(r"(?<![\w])" + re.escape(term) + r"(?![\w])", text) if term else None
            if not match:
                continue
            if bool(_MULTI.search(text)) != bool(_MULTI.search(term)):
                continue
            # For an explicitly named multi-chip setup, do not accept a larger or
            # differently described count elsewhere in the same row.
            if any(m[0] not in term for m in _MULTI.finditer(text)):
                continue
            if _APPLE.search(term) and _APPLE_SUFFIX.match(text[match.end():]):
                continue
            if _CARD.search(term) and (_GPU_SUFFIX.match(text[match.end():]) or
                                      (_MOBILE.search(text) and not _MOBILE.search(term))):
                continue
            hits.append(key)
            break
    return hits


OTHER_CARD = re.compile(r"(?i)rtx\s*pro\s*\d+|\b(4090|5090|4080|5080|a6000|a100|h100|h200|b200|l40s?|mi300)\b")
SINGLE = re.compile(r"(?i)\b1 stream\b|single[- ]stream|\bone user\b|\b1 user\b|\bbatch(?:[ _]size)?\s*[=:]?\s*1\b|\bb=1\b|"
                    r"\btg\d+\b|\b1 slot\b|\bone request\b")
CONCURRENT = re.compile(r"(?i)\b(\d+)\s*(?:concurrent|parallel requests|users at once)|concurrency\s*[:=]?\s*(\d+)|"
                        r"aggregate at (\d+)")


def _tokens(num, unit=""):
    n = float(num.replace(",", ""))
    u = (unit or "").lower()
    return int(n * 1024 if u == "k" else n * 1048576 if u == "m" else n)


def conditions(engine="", how="", context="", quant=""):
    """The conditions behind a speed: requests at once, prompt kind, test context, served context.
    Unknowns stay None so the console can say 'not stated' instead of guessing."""
    blob = " ".join(str(x or "") for x in (engine, how, context, quant))
    concurrency = "1" if SINGLE.search(blob) else None
    m = CONCURRENT.search(blob)
    if m and not concurrency:
        n = next(g for g in m.groups() if g)
        concurrency = n if n != "1" else "1"
    served = None
    m = re.search(r"(\d[\d,]{3,})\s*(?:served|\(fixed per stream\)|window|ctx\b|context\b)", blob, re.I) or \
        re.search(r"(\d+(?:\.\d+)?)\s*([km])\s*(?:ctx|context|window|served)\b", blob, re.I)
    if m:
        served = _tokens(m.group(1), m.group(2) if m.lastindex and m.lastindex > 1 else "")
    test = None
    m = re.search(r"~?(\d[\d,]*)-?\s*tokens?\s*(?:prompt|in\b)|~?(\d[\d,]*)-token", blob, re.I)
    if m:
        test = int((m.group(1) or m.group(2)).replace(",", ""))
    else:
        m = re.search(r"\b(\d+(?:\.\d+)?)\s*([km])\s*tokens?\b", str(context or ""), re.I)
        if m:
            test = _tokens(m.group(1), m.group(2))
        elif re.search(r"(?i)\btg128\b|pp512", blob):
            test = 512
    prompt = "code" if re.search(r"(?i)code prompt|coding prompt|greedy code|code decode", blob) else (
        "short" if test is not None and test <= 1024 else ("prose" if re.search(r"(?i)prose", blob) else None))
    return {"concurrency": concurrency, "single_stream": None if concurrency is None else concurrency == "1",
            "prompt": prompt, "test_context": test, "served_context": served}


AGG_PATTERNS = [
    re.compile(r"(?i)(\d+)\s*streams?\s*:\s*(\d+(?:\.\d+)?)\s*tok/s\s*aggregate"),
    re.compile(r"(?i)peak throughput\s*(\d+(?:\.\d+)?)\s*tok/s\s*[x×]\s*(\d+)\s*streams?"),
    re.compile(r"(?i)(\d+(?:\.\d+)?)\s*tok/s\s*aggregate\s*(?:at|with|over)\s*(\d+)\s*(?:streams?|users|requests)"),
]


def aggregates(text):
    """Many-requests-at-once figures in free text: [{streams, tok_s}] (total tokens per second across them)."""
    out = []
    for i, pat in enumerate(AGG_PATTERNS):
        for m in pat.finditer(text or ""):
            a, b = m.group(1), m.group(2)
            streams, tok = (int(a), float(b)) if i == 0 else (int(b), float(a))
            if streams > 1 and {"streams": streams, "tok_s": tok} not in out:
                out.append({"streams": streams, "tok_s": tok})
    return out


def tok_s_of(text):
    m = TOK_S.search(text or "")
    return float(m.group(1).replace(",", "")) if m else None


def _speed(value):
    """A measured speed as a number: ranges such as "12-14" keep their lower end."""
    if isinstance(value, (int, float)):
        return float(value)
    m = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    return float(m.group(0)) if m else None


def _engine(text):
    """Canonical engine name; an unknown engine keeps its name but loses versions and setup notes."""
    if not text or re.fullmatch(r"(?i)\s*(not stated|unknown|n/?a|-)\s*", str(text)):
        return None
    known = engine_of(text)
    if known:
        return known
    name = re.split(r"[(,]", str(text))[0]
    name = re.sub(r"(?i)\s+(v?\d[\w.\-]*|tp\d+|pp\d+|over|with|on|via|build)\b.*$", "", name).strip(" -")
    return name or str(text).strip()


def _title_family(title):
    """Model family from a free-text post title: cut at the first connecting word, drop quant and bpw labels."""
    head = re.split(r"(?i)\s(?:on|with|for|at|via|using|recipe|-|—|:)\s", " " + title + " ", maxsplit=1)[0]
    head = re.sub(r"(?i)\b\d+(?:\.\d+)?\s*bpw\b|\b(exl[23]|nvfp4|mxfp4|fp8|gguf|awq|gptq|int4|q\d\w*)\b", " ", head)
    fam = recipe_family(head.strip(" -:()"))
    return fam if fam and re.search(r"\d", fam) else None  # a model family names a version or a size


def _item(source, site, key, title, url, *, boxes, model=None, engine=None, quant=None, tok_s=None, spec=None,
          created_at=None, author=None, stars=None, source_url=None, unverified=None, note=None, cond=None, gpu=None,
          agg=None):
    url, source_url = web_url(url), web_url(source_url)  # only http(s) links reach the ledger and page
    fam = family_key(model) if model else recipe_family((title or "").split("/")[-1])
    quant = quant or quant_of(title)
    cond = cond or {"concurrency": None, "single_stream": None, "prompt": None, "test_context": None,
                    "served_context": None}
    return {"key": f"recipe:{source}:{key}", "kind": "recipe", "source": f"recipe:{source}", "site": site,
            "title": title, "url": url, "boxes": boxes, "fits_us": any(b in OUR_BOXES for b in boxes),
            "model": model, "family": fam, "engine": engine, "quant": quant, "tok_s": tok_s, "spec": spec,
            "measured": source in MEASURED_SOURCES, "bits": quant_bits(quant), "gpu": gpu, **cond, "agg": agg or [],
            "created_at": created_at, "author": author, "stars": stars, "source_url": source_url,
            "unverified": unverified, "note": note}


def rigbase(payload, hardware=None):
    """RigBase's free dataset (CC BY 4.0): every build with measured speeds, keeping each row's source."""
    out = []
    for b in (payload or {}).get("builds") or []:
        gpus = b.get("gpus") or ""
        build_boxes = box_of(f"{gpus} {b.get('title') or ''}")
        legacy = any(x in OUR_BOXES for x in build_boxes)
        if not legacy and not hardware:
            continue
        mixed = "+" in gpus and bool(OTHER_CARD.search(gpus))
        for r in b.get("results") or []:
            if not r.get("model"):
                continue
            res_text = f"{r.get('engine') or ''} {r.get('how') or ''}"
            boxes, gpu = build_boxes, gpus.split(";")[0].strip()
            keep_legacy = legacy
            if mixed:  # retain the existing 3090 result-level classification
                if OTHER_CARD.search(res_text) and "3090" not in res_text:
                    keep_legacy = False
                m = re.search(r"(?i)rtx\s*3090(\s*ti)?", res_text)
                if m:
                    boxes, gpu = ["rig_single"], m.group(0).upper().replace("RTX", "RTX ").replace("  ", " ").replace("TI", "Ti")
            # Structured hardware is authoritative; result text can disqualify a
            # match (another card or a multi-GPU run), but cannot by itself add one.
            hardware_text = gpus or b.get("title") or ""
            custom = [key for key in _custom_boxes(hardware_text, hardware)
                      if key in _custom_boxes(f"{hardware_text} {res_text}", hardware)] if hardware else []
            if not keep_legacy and not custom:
                continue
            boxes = list(dict.fromkeys((boxes if keep_legacy else []) + custom))
            spec = r.get("spec_decode") if r.get("spec_decode") not in (None, "", "none") else None
            out.append(_item("rigbase", "RigBase", f"{b.get('slug')}:{r['model']}:{r.get('engine')}:{r.get('quant')}",
                             b.get("title"), b.get("page_url"), boxes=boxes, model=r["model"],
                             engine=_engine(r.get("engine")), quant=r.get("quant") or None,
                             tok_s=_speed(r.get("tps")), spec=spec, source_url=b.get("source"),
                             unverified=bool(b.get("unverified")), gpu=gpu,
                             cond=conditions(r.get("engine"), r.get("how"), r.get("context"), r.get("quant")),
                             agg=aggregates(" ".join(str(r.get(k) or "") for k in ("how", "context", "engine"))),
                             author=urllib.parse.urlsplit(b.get("source") or "").netloc or None))
            _record_matches(out[-1], custom, hardware)
    return out


def sparkbench(html, base="https://sparkbench.dev/"):
    """SparkBench leaderboard: every model measured on one GB10, with engine, quant and published agent scores."""
    out = []
    for row in re.findall(r"<tr\s+data-folded.*?</tr>", html or "", re.S):
        attrs = dict(re.findall(r'data-([a-z0-9-]+)="([^"]*)"', row.split(">", 1)[0]))
        name = re.search(r'class="lb-name-link">\s*(.*?)\s*</a>', row, re.S)
        href = re.search(r'href="(models/[^"]+)"', row)
        lab = re.search(r'class="lab">(.*?)</span>', row)
        if not name:
            continue
        title = htmlmod.unescape(re.sub(r"\s+", " ", name.group(1))).strip()
        repo = htmlmod.unescape(lab.group(1)).strip() if lab else None
        quant = re.findall(r'tag-quant">(.*?)<', row)
        spec = re.findall(r'tag-spec">(.*?)<', row)
        tok = attrs.get("toks-4k")
        note = ", ".join(f"{k.upper()} {attrs[k]}%" for k in ("swe", "tb") if attrs.get(f"has-{k}") == "1")
        out.append(_item("sparkbench", "SparkBench", repo or title, title,
                         urllib.parse.urljoin(base, href.group(1)) if href else base, boxes=["spark"],
                         model=(repo or title).split("/")[-1], engine=_engine(attrs.get("engine")),
                         quant=htmlmod.unescape(quant[0]) if quant else None, tok_s=float(tok) if tok else None,
                         spec=htmlmod.unescape(spec[0]) if spec else None, author=(repo or "").split("/")[0] or None,
                         note=note or None, gpu="DGX Spark (GB10)",
                         cond={"concurrency": "1", "single_stream": True, "prompt": None, "test_context": 4096,
                               "served_context": None}))  # SparkBench: single-stream decode after a 4K fill
    return out


def _cells(row):
    return [re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", "", c))).strip()
            for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]


def gpuwerk(html, base="https://gpuwerk.com/docs/benchmarks/"):
    """GPUwerk's DGX Spark benchmark tables: every row that names an engine, with its source link and date."""
    out = []
    for table in re.findall(r"<table.*?</table>", html or "", re.S):
        rows = re.findall(r"<tr.*?</tr>", table, re.S)
        if not rows:
            continue
        head = [h.lower() for h in _cells(rows[0])]
        if "engine" not in head or not head[0].startswith("model"):
            continue  # tables keyed by setup, not model, need the heading to name the model: skipped
        col = {h: i for i, h in enumerate(head)}
        tok_col = next((i for i, h in enumerate(head) if h.startswith("decode") or h in ("1 request", "single-stream")),
                       None)
        for row in rows[1:]:
            cells = _cells(row)
            if len(cells) < len(head):
                continue
            links = [u for u in (web_url(urllib.parse.urljoin(base, htmlmod.unescape(h)))
                                 for h in re.findall(r'href="([^"]+)"', row)) if u]
            name, engine = cells[0], cells[col["engine"]]
            tok = tok_s_of(cells[tok_col] + " tok/s") if tok_col is not None else None
            date = cells[col["date"]] if "date" in col else None
            cond = conditions(engine, context=name)
            if "concurrency" in col:  # "1", "1 (aggregate at 8)", "16, 1k tokens in" or "not stated"
                m = re.match(r"\s*(\d+)", cells[col["concurrency"]])
                cond["concurrency"] = m.group(1) if m else None
            elif head[tok_col] in ("1 request", "single-stream"):
                cond["concurrency"] = "1"
            cond["single_stream"] = None if cond["concurrency"] is None else cond["concurrency"] == "1"
            out.append(_item("gpuwerk", "GPUwerk", f"{name}:{engine}:{date or ''}", name, links[0] if links else base,
                             boxes=box_of(name) or ["spark"], model=re.split(r"[,(]", name)[0].strip(),
                             engine=_engine(engine), gpu="DGX Spark (GB10)", cond=cond,
                             quant=cells[col["format"]] if "format" in col else None, tok_s=tok, created_at=date,
                             source_url=links[0] if links else None,
                             note=cells[col["source"]] if "source" in col else None))
    return out


def nvidia_forum(payload, base="https://forums.developer.nvidia.com"):
    """NVIDIA's DGX Spark / GB10 forum: community posts that name a model, an engine or a measured speed."""
    out = []
    for t in (payload or {}).get("topic_list", {}).get("topics") or []:
        title = htmlmod.unescape(t.get("title") or "")
        engine, tok = engine_of(title), tok_s_of(title)
        fam = _title_family(title)
        if not (engine or tok or re.search(r"(?i)recipe|bpw|nvfp4|exl3|gguf", title)):
            continue
        boxes = box_of(title) or ["spark"]
        out.append(_item("nvidia-forum", "NVIDIA forum", str(t.get("id")), title,
                         f"{base}/t/{t.get('slug')}/{t.get('id')}", boxes=boxes, model=None, engine=engine,
                         tok_s=tok, created_at=t.get("created_at"), stars=t.get("like_count"),
                         note=f"{t.get('posts_count', 0)} posts, {t.get('views', 0)} views") | {"family": fam})
    return out


def github_repos(payload, hardware=None):
    """Community recipe repos for shipped or explicitly matched hardware, with an engine or quant."""
    out = []
    for r in (payload or {}).get("items") or []:
        text = f"{r.get('name') or ''} {r.get('description') or ''}"
        boxes = box_of(text.replace("-", " "))
        engine = engine_of(text)
        legacy = any(b in OUR_BOXES + ("more-sparks",) for b in boxes)
        custom = _custom_boxes(text, hardware)
        if not legacy and not custom:
            continue
        boxes = list(dict.fromkeys((boxes if legacy else []) + custom))
        if not (engine or RELEVANT_REPO.search(text)):
            continue  # Spark tools that are not recipes (monitors, diagnostics) stay out
        out.append(_item("github", "GitHub", r["full_name"], r["full_name"], r.get("html_url"), boxes=boxes,
                         engine=engine, tok_s=tok_s_of(r.get("description")), created_at=r.get("created_at"),
                         author=(r.get("owner") or {}).get("login"), stars=r.get("stargazers_count"),
                         note=(r.get("description") or "")[:200] or None))
        _record_matches(out[-1], custom, hardware)
    return out


def fetch_source(fetch, src, since, hardware=None, *, extra_search=True):
    """Items from one configured source; raises on failure so the caller can record the source's health."""
    kind = src.get("kind")
    if kind == "rigbase":
        return rigbase(fetch.get_json(src.get("url", "https://getrigbase.com/data/builds.json")), hardware)
    if kind == "sparkbench":
        return sparkbench(fetch.get_text(src.get("url", "https://sparkbench.dev/")))
    if kind == "gpuwerk":
        return gpuwerk(fetch.get_text(src.get("url", "https://gpuwerk.com/docs/benchmarks/")))
    if kind == "nvidia-forum":
        return nvidia_forum(fetch.get_json(src["url"]))
    if kind == "github":
        got, day = [], since.strftime("%Y-%m-%d")
        def search(q):
            query = urllib.parse.quote(f"{q} pushed:>={day}", safe=":>=")
            return github_repos(fetch.get_json(f"{GH_API}/search/repositories?q={query}&sort=stars&per_page=30"),
                                hardware)

        for q in src.get("queries") or []:
            got += search(q)
        if extra_search:
            terms = [spec["match"][0].strip() for spec in (hardware or {}).values() if spec.get("match")][:3]
            seen = {row["key"] for row in got}
            for term in terms:
                for row in search(f"{term} in:name,description"):
                    if row["key"] not in seen:
                        got.append(row)
                        seen.add(row["key"])
        return got
    raise ValueError(f"unknown recipe source kind {kind!r}")

