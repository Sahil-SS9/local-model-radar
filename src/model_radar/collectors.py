"""Collectors: turn public sources into normalised items. Metadata only, never downloads model files."""
import html as htmlmod
import json
import re
import subprocess
import urllib.parse
from datetime import datetime

from model_radar.hostenv import child_env, hermes_home
from model_radar.recipes import engine_of
from model_radar.scores import recipe_family

HF_API = "https://huggingface.co/api/models"
HF_EXPAND = ["createdAt", "pipeline_tag", "tags", "safetensors", "cardData", "downloads", "likes", "gated"]
GH_API = "https://api.github.com"
QUANT_RE = re.compile(r"(?<![A-Za-z0-9])(UD-[A-Za-z0-9_]+?|IQ\d_[A-Z]+(?:_[A-Z]+)?|Q\d_K(?:_[A-Z]+)?|Q\d_\d|BF16|F16|F32"
                      r"|MXFP4(?:_MOE)?|TQ\d_\d)(?=[-./]|$)", re.I)
HREF_RE = re.compile(r'href="([^"]+)"')
URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
X_STATUS_RE = re.compile(r"https://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/")
RELEVANT = re.compile(r"(?i)(gguf|exl[23]|nvfp4|fp[48]\b|awq|gptq|quant|mtp|vllm|sglang|llama[.-]?cpp|tensorrt|tensorfold"
                      r"|turbofit|dgx|spark|rtx|3090|cuda|inference|serving|model|llm|lora|qwen|glm|deepseek|nemotron"
                      r"|inkling|mistral|gemma|llama|kimi|minimax|granite|whisper|tts|stt|speech|voice|comfy|diffusion"
                      r"|flux|wan2|ltx|embedding|rerank|bench|eval)")
MODEL_WORDS = re.compile(r"(?i)\b(gguf|exl3|nvfp4|fp8|awq|quant\w*|mtp|vllm|sglang|llama\.cpp|tok/s|tokens/s|dgx spark"
                         r"|weights|checkpoint|open[- ]weights?)\b")
HF_RESERVED = {"datasets", "spaces", "papers", "docs", "blog", "collections", "models", "api", "organizations", "settings",
               "pricing", "join", "login", "tasks"}
GH_RESERVED = {"orgs", "sponsors", "settings", "topics", "search", "features", "marketplace", "login", "about",
               "collections", "trending", "notifications", "explore"}


def parse_time(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _recent(value, since):
    t = parse_time(value)
    return t is not None and t >= since


def _hf_list_url(params):
    pairs = list(params) + [("expand[]", f) for f in HF_EXPAND]
    return HF_API + "?" + urllib.parse.urlencode(pairs)


def hf_item(m, source):
    """Normalise one Hugging Face model record."""
    mid = m.get("id") or m.get("modelId")
    card = m.get("cardData") or {}
    tags = list(m.get("tags") or [])
    lic = card.get("license") or next((t.split(":", 1)[1] for t in tags if t.startswith("license:")), None)
    if isinstance(lic, list):
        lic = lic[0] if lic else None
    bases, relation = [], None
    for t in tags:
        if not t.startswith("base_model:"):
            continue
        parts = t.split(":")
        if len(parts) == 3:
            relation = relation or parts[1]
            repo = parts[2]
        elif len(parts) == 2:
            repo = parts[1]
        else:
            continue
        if repo not in bases:
            bases.append(repo)
    if not bases:
        b = card.get("base_model")
        bases = [b] if isinstance(b, str) else [x for x in (b or []) if isinstance(x, str)]
    st = m.get("safetensors") or {}
    return {"key": f"hf:{mid}", "kind": "model", "source": source, "id": mid, "author": mid.split("/")[0],
            "title": mid, "url": f"https://huggingface.co/{mid}", "created_at": m.get("createdAt"),
            "pipeline_tag": m.get("pipeline_tag"), "tags": tags, "licence": lic or None, "params": st.get("total"),
            "likes": m.get("likes") or 0, "downloads": m.get("downloads") or 0, "gated": bool(m.get("gated")),
            "base_models": bases, "base_relation": relation, "custom_code": "custom_code" in tags}


def hf_author_new(fetch, author, since, source):
    rows = fetch.get_json(_hf_list_url([("author", author), ("sort", "createdAt"), ("direction", "-1"), ("limit", "50")]))
    return [hf_item(m, source) for m in rows if _recent(m.get("createdAt"), since)]


def hf_derivatives(fetch, base_repo, since):
    out = []
    for relation in ("quantized", "finetune"):
        url = _hf_list_url([("filter", f"base_model:{relation}:{base_repo}"), ("sort", "createdAt"), ("direction", "-1"),
                            ("limit", "50")])
        for m in fetch.get_json(url):
            if _recent(m.get("createdAt"), since):
                out.append(dict(hf_item(m, "hf-derivative"), derivative_of=base_repo))
    return out


def hf_trending(fetch, task, since):
    url = _hf_list_url([("pipeline_tag", task), ("sort", "trendingScore"), ("direction", "-1"), ("limit", "30")])
    return [hf_item(m, "hf-trending") for m in fetch.get_json(url) if _recent(m.get("createdAt"), since)]


def hf_model(fetch, repo, source):
    """Full record for one repo (used to judge links that arrive by forward or from X)."""
    return hf_item(fetch.get_json(f"{HF_API}/{repo}"), source)


def quant_label(filename):
    m = QUANT_RE.search(filename or "")
    return m.group(1).upper() if m else None


def hf_variants(fetch, repo):
    """File sizes per quant/format, read from repo metadata. Nothing is downloaded."""
    m = fetch.get_json(f"{HF_API}/{repo}?blobs=true")
    groups = {}
    unlabelled = 0
    has_safe = has_pickle = has_gguf = has_mtp = False
    for s in m.get("siblings") or []:
        name = s.get("rfilename") or ""
        size = s.get("size") or 0
        low = name.lower()
        if low.endswith(".gguf"):
            has_gguf = True
            if any(x in low for x in ("mtp/", "dflash", "draft")):
                has_mtp = True
                continue
            if "mmproj" in low or "imatrix" in low:
                continue
            label = quant_label(name.rsplit("/", 1)[-1]) or quant_label(name)
            if label:
                groups[label] = groups.get(label, 0) + size
            else:
                unlabelled += size
        elif low.endswith(".safetensors"):
            has_safe = True
            groups["safetensors"] = groups.get("safetensors", 0) + size
        elif low.endswith((".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle")):
            has_pickle = True
    if unlabelled and not any(k != "safetensors" for k in groups):
        groups["gguf"] = unlabelled  # only when no file names a quant; otherwise the size cannot be attributed
    variants = sorted(({"label": k, "gb": round(v / 1e9, 1)} for k, v in groups.items() if v > 0),
                      key=lambda x: x["gb"])
    return {"variants": variants, "has_safe": has_safe, "has_pickle": has_pickle, "has_gguf": has_gguf,
            "has_mtp": has_mtp}


def gh_releases(fetch, repo, slots, since):
    """Newest release in the window per repo; builds-per-commit projects (llama.cpp) collapse to one line."""
    fresh = [r for r in fetch.get_json(f"{GH_API}/repos/{repo}/releases?per_page=10")
             if not r.get("draft") and _recent(r.get("published_at"), since)]
    if not fresh:
        return []
    fresh.sort(key=lambda r: parse_time(r.get("published_at")), reverse=True)
    r = fresh[0]
    tag = r.get("tag_name")
    return [{"key": f"gh-release:{repo}@{tag}", "kind": "engine-release", "source": "github-engine",
             "title": f"{repo} {tag}", "url": r.get("html_url"), "created_at": r.get("published_at"),
             "author": repo.split("/")[0], "repo": repo, "slots": list(slots),
             "prerelease": bool(r.get("prerelease")), "more_in_window": len(fresh) - 1}]


def gh_following(fetch, user):
    return [u["login"] for u in fetch.get_json(f"{GH_API}/users/{user}/following?per_page=100") if u.get("login")]


def gh_person_activity(fetch, login, since):
    out = {}
    for e in fetch.get_json(f"{GH_API}/users/{login}/events/public?per_page=30"):
        if not _recent(e.get("created_at"), since):
            continue
        repo = (e.get("repo") or {}).get("name")
        payload = e.get("payload") or {}
        rel = payload.get("release") or {}
        about = " ".join(str(x) for x in (repo, payload.get("description"), rel.get("name"), rel.get("tag_name")) if x)
        if not RELEVANT.search(about):
            continue  # the people you follow also ship games and tools; keep only model and inference work
        if e.get("type") == "CreateEvent" and payload.get("ref_type") == "repository" and repo:
            out[f"gh-repo:{repo}"] = {"key": f"gh-repo:{repo}", "kind": "new-repo", "source": f"github-person:{login}",
                                      "title": f"{login} created {repo}", "url": f"https://github.com/{repo}",
                                      "created_at": e.get("created_at"), "author": login}
        elif e.get("type") == "ReleaseEvent" and repo:
            tag = rel.get("tag_name")
            out[f"gh-release:{repo}@{tag}"] = {"key": f"gh-release:{repo}@{tag}", "kind": "person-release",
                                               "source": f"github-person:{login}", "title": f"{repo} {tag}",
                                               "url": rel.get("html_url"), "created_at": e.get("created_at"),
                                               "author": login}
    return list(out.values())


def recipe_boxes(name):
    s = name.lower()
    boxes = []
    if re.search(r"(2x|dual|two)-dgx-sparks?", s):
        boxes.append("spark_pair")
    elif re.search(r"([3-9]x|three|four)-dgx-sparks?", s):
        boxes.append("more-sparks")
    elif "dgx-sparks" in s:
        boxes.append("spark_pair")
    elif "dgx-spark" in s:
        boxes.append("spark")
    if re.search(r"(?<![0-9])(16|24)gb", s):
        boxes.append("rig_single")
    if re.search(r"rtx-(pro-)?6000|5090|6000-pro", s):
        boxes.append("other-hw")
    return boxes


def recipe_site(fetch, site):
    base = site["base"].rstrip("/")
    host = urllib.parse.urlsplit(base).netloc
    owner = site.get("github_owner")
    items = {}
    for page in site.get("pages", []):
        for href in HREF_RE.findall(fetch.get_text(base + page)):
            href = htmlmod.unescape(href)
            parts = urllib.parse.urlsplit(href)
            netloc = parts.netloc or host
            path = parts.path
            if netloc == host and path.startswith("/models/"):
                slug = path[len("/models/"):].strip("/")
                if not slug or slug == "tier-list" or "/" in slug:
                    continue
                boxes = recipe_boxes(slug)
                key = f"recipe:{host}:{slug}"
                items[key] = {"key": key, "kind": "recipe", "source": "recipe-site", "site": site["name"],
                              "title": slug, "url": f"{base}/models/{slug}", "author": owner, "boxes": boxes,
                              "fits_us": any(b in ("spark", "spark_pair", "rig_single") for b in boxes),
                              "engine": engine_of(slug), "family": recipe_family(slug)}
            elif netloc == "github.com" and owner:
                segs = [x for x in path.split("/") if x]
                if len(segs) >= 2 and segs[0].lower() == owner.lower():
                    repo = f"{segs[0]}/{segs[1]}"
                    boxes = recipe_boxes(segs[1])
                    items[f"gh-repo:{repo}"] = {"key": f"gh-repo:{repo}", "kind": "recipe-repo", "source": "recipe-site",
                                                "site": site["name"], "title": repo, "url": f"https://github.com/{repo}",
                                                "author": segs[0], "boxes": boxes,
                                                "fits_us": any(b in ("spark", "spark_pair", "rig_single") for b in boxes),
                                                "engine": engine_of(segs[1]), "family": recipe_family(segs[1])}
    return list(items.values())


def resolve_link(url):
    """Map a link to the artefact it points at: hf:<repo>, gh-repo:<owner/repo> or x:<status id>."""
    try:
        p = urllib.parse.urlsplit((url or "").strip())
    except ValueError:
        return None
    host = p.netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    segs = [x for x in p.path.split("/") if x]
    if host == "huggingface.co" and len(segs) >= 2 and segs[0] not in HF_RESERVED:
        return f"hf:{segs[0]}/{segs[1]}"
    if host == "github.com" and len(segs) >= 2 and segs[0] not in GH_RESERVED:
        return f"gh-repo:{segs[0]}/{segs[1]}"
    if host in ("x.com", "twitter.com") and len(segs) >= 3 and segs[1] == "status" and segs[2].isdigit():
        return f"x:{segs[2]}"
    return None


def x_rows_items(rows, handles):
    """Keep X posts that point at model artefacts, or trusted people talking about models."""
    trusted = {h.lower().lstrip("@") for h in handles}
    out = {}
    for row in rows:
        url = row.get("url") or ""
        handle = (row.get("handle") or row.get("author") or "").lstrip("@")
        if not handle:
            m = X_STATUS_RE.match(url)
            handle = m.group(1) if m else ""
        text = row.get("text") or ""
        links = [u.rstrip(".,;:!?") for u in URL_RE.findall(text)] + [x for x in (row.get("links") or []) if isinstance(x, str)]
        is_trusted = handle.lower() in trusted
        found = []
        for link in links:
            key = resolve_link(link)
            if key and key.startswith(("hf:", "gh-repo:")) and key not in [k for k, _ in found]:
                found.append((key, link))
        for key, link in found:
            out.setdefault(key, {"key": key, "kind": "x-pointer", "source": f"x:@{handle}", "url": url, "pointer": link,
                                 "title": text[:200], "author": handle, "trusted": is_trusted,
                                 "created_at": row.get("created_at")})
        if not found and is_trusted and MODEL_WORDS.search(text):
            key = f"x:{row.get('id')}"
            out.setdefault(key, {"key": key, "kind": "x-post", "source": f"x:@{handle}", "url": url, "pointer": None,
                                 "title": text[:200], "author": handle, "trusted": True,
                                 "created_at": row.get("created_at")})
    return list(out.values())


def community_rows(spec, days):
    """Rows from a community lookup that runs on this machine and prints {"items": [...]} (here a community lookup's
    `ask radar --kind hf_model`), given the radar's window. A failure names its cause and never stops the run."""
    cmd = [str(part) for part in spec["command"]] + ["--days", str(days)]
    try:
        done = subprocess.run(cmd, cwd=spec.get("cwd"), capture_output=True, text=True,
                              env=child_env({"HERMES_HOME": str(hermes_home())}),
                              timeout=spec.get("timeout_s", 120), check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"the community lookup could not run: {exc}") from exc
    if done.returncode != 0:
        last = ((done.stderr or done.stdout or "").strip().splitlines() or ["no output"])[-1]
        raise RuntimeError(f"the community lookup failed (exit {done.returncode}): {last[:200]}")
    try:
        return json.loads(done.stdout).get("items") or []
    except (ValueError, AttributeError) as exc:
        raise RuntimeError("the community lookup did not print the expected JSON") from exc


def discord_items(rows, trusted_people=2):
    """Models people shared in a community Discord. Its data is private: only the model's own link, how many people
    shared it, how often and when leave it; never names, message text or message links. A model that several
    different people shared is trusted, as with trusted X accounts."""
    out = {}
    for row in rows:
        key = resolve_link(row.get("url") or "")
        if not key or not key.startswith("hf:") or key in out:
            continue
        people = int(row.get("people") or 0)
        link = f"https://huggingface.co/{key[3:]}"
        out[key] = {"key": key, "kind": "discord-pointer", "source": "discord", "url": link, "pointer": link,
                    "title": key[3:], "author": None, "trusted": people >= trusted_people, "people": people,
                    "mentions": int(row.get("mentions") or 0), "created_at": row.get("last")}
    return list(out.values())
