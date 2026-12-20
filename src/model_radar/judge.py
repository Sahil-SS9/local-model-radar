"""Judging helpers for the machine cards (Sahil 18/12: speed, quality and context must be judged clearly).

- model_info: a model's real size (safetensors parameter count) and the longest context its config allows.
- live_check: what each machine's server says it is serving now, against the machine list.
- media_rows: image, video, voice, transcription and embedding machines judged per purpose against the open
  models that fit the machine's memory budget (arena Elo, word accuracy, MTEB average).
Read-only GETs.
"""
import json

from model_radar import net
from model_radar.collectors import hf_variants
from model_radar.media import main_model_variants, media_fit, near_reason
from model_radar.scores import PURPOSE_UNITS, family_key

HF_API = "https://huggingface.co/api/models"
TTL_INFO = 30 * 86400
INFO_VERSION = 2  # 2: main-model sizes for image and video repos, add-on detection
CONTEXT_KEYS = ("max_position_embeddings", "max_sequence_length", "seq_length", "max_seq_len", "n_positions",
                "model_max_length")
NEEDS_LOGIN = "needs a login"


def max_context(config):
    """Longest context a model config allows, including a YaRN-style rope scaling factor."""
    for c in ((config or {}).get("text_config") or {}, config or {}):
        for key in CONTEXT_KEYS:
            v = c.get(key)
            if isinstance(v, int) and v > 0:
                rs = c.get("rope_scaling") or {}
                factor = rs.get("factor") if isinstance(rs, dict) else None
                if isinstance(factor, (int, float)) and factor > 1 and rs.get("original_max_position_embeddings") == v:
                    return int(v * factor)
                return v
    return None


def model_info(fetch, repo, cache, now_ts, with_files=False):
    """{"params", "max_context"} for a Hugging Face repo, plus its published builds ("variants": label and GB)
    when `with_files` (media repos often list no parameter count). Cached for 30 days in `cache`."""
    hit = cache.get(repo)
    if hit and now_ts - float(hit.get("at", 0)) < TTL_INFO and (not with_files or hit.get("v") == INFO_VERSION):
        return hit
    info = {"at": now_ts, "params": None, "max_context": None, "adapter_of": None, "v": INFO_VERSION}
    try:
        meta = fetch.get_json(f"{HF_API}/{repo}" + ("?blobs=true" if with_files else ""))
        if with_files:  # the main model file first (image and video repos), else every build in the repo
            main = main_model_variants(meta.get("siblings"))
            info["variants"] = main if main is not None else hf_variants(fetch, repo)["variants"]
            info["main_layout"] = main is not None  # the main model's own files decide its fit
        info["params"] = (meta.get("safetensors") or {}).get("total")
        tags = meta.get("tags") or []
        base = next((t.split(":", 2)[2] for t in tags if t.startswith("base_model:adapter:")), None)
        if base or "lora" in tags:  # an add-on: its files are not the model
            info["adapter_of"] = base or "its base model"
    except Exception:
        pass
    if not with_files:  # language models: the longest context the config allows (media repos have no config)
        try:
            info["max_context"] = max_context(json.loads(fetch.get_text(f"https://huggingface.co/{repo}/raw/main/config.json")))
        except Exception:
            pass
    cache[repo] = info
    return info


def _read_models(fetch, url, key):
    """The server's model list, NEEDS_LOGIN when it answered with a login error, or None when it did not answer.
    A key is sent only when the machine list names one."""
    read = getattr(fetch, "get_local_json", None) or fetch.get_json  # plain http to our own servers only
    try:
        page = read(url, headers={"Authorization": f"Bearer {key}"}) if key else read(url)
    except Exception as exc:
        return NEEDS_LOGIN if getattr(exc, "status", None) in (401, 403) else None
    return page.get("data") or []


def live_check(fetch, slots):
    """For machines with a "live" server URL: the model the server reports now, and whether it is the one the
    machine list says. Servers that need a login or do not answer are reported, not guessed. A server that needs a
    key gets one only when its entry names the variable holding it ("key_env"); the key itself is never shown."""
    rows, pages = [], {}
    for s in slots:
        live = s.get("live") or {}
        url = live.get("url")
        if not url:
            continue
        key_env = live.get("key_env")
        key = net.secret_from_env(key_env) if key_env else None
        if url not in pages:
            pages[url] = _read_models(fetch, url, key)
        models = pages[url]
        row = {"slot": s["id"], "label": s.get("label"), "listed": s.get("incumbent"), "url": url}
        if models is None:
            rows.append(dict(row, status="no answer", serving=None, match=None))
            continue
        if models == NEEDS_LOGIN:
            detail = (f"the server refused the key in {key_env}" if key else f"the key named {key_env} is not set"
                      if key_env else "the server asks for a key and no key is set for it in the machine list")
            rows.append(dict(row, status=NEEDS_LOGIN, detail=detail, serving=None, match=None))
            continue
        if not models:
            rows.append(dict(row, status="needs a login to list models", serving=None, match=None))
            continue
        pick = next((m for m in models if m.get("id") == live.get("id")), None) if live.get("id") else models[0]
        if pick is None:
            rows.append(dict(row, status=f"no model called {live.get('id')}", serving=None, match=False))
            continue
        serving = (pick.get("metadata") or {}).get("backing_model") or pick.get("id")
        listed = family_key(s.get("incumbent") or "")
        got = family_key(serving)
        lead = got.split("-")[0] if got else ""
        match = bool(got) and (got in listed or listed.startswith(lead) and len(lead) > 2)
        rows.append(dict(row, status="ok", serving=serving, match=match,
                         also=[m.get("id") for m in models if m is not pick][:6]))
    return rows


def media_rows(board, slot, open_map, info):
    """Per purpose of a media machine: what runs, its score and rank among open models that fit the budget, the
    open options above and around it, and how many API-only models score higher."""
    out = []
    for purpose in (slot.get("purposes") or {}):
        name = (slot.get("incumbents") or {}).get(purpose) or slot.get("benchmark_family")
        cur = board.match(family_key(name)) if name else None
        table = board.table.get(purpose) or {}
        cur_score = board.score(cur, purpose)["value"] if cur and cur in table else None
        if cur_score is None:
            cur = None
        options, api_only, unknown, near = [], [], [], []
        budget = slot.get("budget_gb") or 0
        fp8 = slot.get("modality") in ("image", "video")  # ComfyUI loads any model at 8-bit
        for fam in table:
            s = board.score(fam, purpose)["value"]
            ow = open_map.get(fam)
            if not ow and fam != cur:  # what runs here is local by definition
                api_only.append(s)
                continue
            got = (info.get(ow["repo"]) or {}) if ow else {}
            params, files, adapter = got.get("params"), got.get("variants") or [], got.get("adapter_of")
            if got.get("main_layout"):  # the repo's parameter count may include its text encoder
                params = None
            if fam == cur:
                fit = "runs here now"
            elif adapter or (not params and not files):  # unknown sizes and add-ons never count as fitting
                if not adapter:
                    unknown.append(s)
                near.append({"family": fam, "score": round(s, 2), "repo": ow["repo"],
                             "why": near_reason(params, budget, files, adapter)})
                continue
            else:
                fit = media_fit(params, budget, files, runtime_8bit=fp8)
            if not fit:
                near.append({"family": fam, "score": round(s, 2), "repo": ow["repo"],
                             "why": near_reason(params, budget, files)})
                continue
            options.append({"family": fam, "score": round(s, 2), "repo": ow["repo"] if ow else None, "fit": fit,
                            "params_b": round(params / 1e9, 2) if params else None})
        options.sort(key=lambda o: -o["score"])
        rank = next((i + 1 for i, o in enumerate(options) if o["family"] == cur), None)
        top = options[:5]
        if cur and rank and rank > 5:
            top.append(options[rank - 1])
        floor = cur_score if cur_score is not None else (options[0]["score"] if options else None)
        near = sorted((n for n in near if floor is None or n["score"] > floor), key=lambda n: -n["score"])[:5]
        best = options[0] if options else None
        delta = board.compare(best["family"], cur, {purpose: 1.0}) if best and cur and best["family"] != cur else None
        out.append({"purpose": purpose, "unit": PURPOSE_UNITS.get(purpose, "score"), "current": cur,
                    "current_name": name, "current_score": round(cur_score, 2) if cur_score is not None else None,
                    "rank": rank, "of": len(options), "options": top, "delta": delta, "near": near,
                    "api_only_above": sum(1 for s in api_only if cur_score is not None and s > cur_score)
                    if cur_score is not None else None,
                    "unknown_size_above": sum(1 for s in unknown if cur_score is not None and s > cur_score)
                    if cur_score is not None else None,
                    "margin": board.unit_margin(purpose)})
    return out
