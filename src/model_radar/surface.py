"""What the Hermes plugin shows: the radar page as one self-contained document, and a plain summary of it.

The page is inlined (styles, scripts, data and fonts) so it can travel through the plugin's own authenticated
backend into a sandboxed frame. That works the same in Hermes Desktop, the browser web app and a phone browser,
where a frame pointed at a localhost address would point at the phone itself. The summary reads the same built
page data, so the agent tools, the plugin and the page always agree.
"""
import base64
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from model_radar.sort import CPU_FIT

STALE_HOURS = 30
SCRIPT_SRC = re.compile(r'<script\s+src="([^"]+)"\s*>\s*</script>')
STYLESHEET = re.compile(r'<link\s+rel="stylesheet"\s+href="([^"]+)"\s*/?>')
FONT_URL = re.compile(r'url\("?(fonts/[^")]+)"?\)')
NO_RUN = "Model Radar has not run yet: the first daily run fills this in."


class PageMissing(Exception):
    """The built page is absent, incomplete, or refers to a file outside its own folder."""


def _page_file(page_dir, ref):
    name = ref.split("?", 1)[0]
    path = (page_dir / name).resolve()
    if page_dir.resolve() not in path.parents or not path.is_file():
        raise PageMissing(f"the page is missing {name}")
    return path


def _style(page_dir, ref):
    def font(m):
        data = base64.b64encode(_page_file(page_dir, m.group(1)).read_bytes()).decode()
        return f'url("data:font/woff2;base64,{data}")'
    return "<style>" + FONT_URL.sub(font, _page_file(page_dir, ref).read_text()) + "</style>"


def _script(page_dir, ref):
    # "</" inside a string or regex is still "</" to JavaScript once escaped, and can no longer end the tag.
    return "<script>" + _page_file(page_dir, ref).read_text().replace("</", "<\\/") + "</script>"


def inline_page(page_dir):
    """The built page as one HTML document with nothing left to fetch."""
    page_dir = Path(page_dir)
    index = page_dir / "index.html"
    if not index.is_file():
        raise PageMissing(NO_RUN)
    html = STYLESHEET.sub(lambda m: _style(page_dir, m.group(1)), index.read_text())
    return SCRIPT_SRC.sub(lambda m: _script(page_dir, m.group(1)), html)


def read_data(page_dir):
    """The data the page was built from (data.js sets one global to a JSON object)."""
    raw = (Path(page_dir) / "data.js").read_text()
    return json.loads(raw[raw.index("=") + 1:].strip().rstrip(";"))


def frame_src():
    """The plugin frame's first document: a small loader that asks the plugin for the radar page by message. The
    page itself cannot be a data: address: Chromium caps addresses at 2 MB and the page was 1983 KB on 19/12/26."""
    loader = (Path(__file__).with_name("frame_loader.html")).read_bytes()
    return "data:text/html;charset=utf-8;base64," + base64.b64encode(loader).decode()


def _labels(data):
    return {s["id"]: s.get("label") or s["id"] for s in data.get("slots") or []}


def _row(entry, labels):
    why = entry.get("why") or (entry.get("reasons") or [None])[0]
    if any(isinstance(text, str) and text.endswith(CPU_FIT) for text in (entry.get("fit") or {}).values()):
        if CPU_FIT not in (why or ""):
            why = f"{why}; CPU: {CPU_FIT}" if why else f"CPU: {CPU_FIT}"
    return {"title": entry.get("title"), "url": entry.get("url"),
            "machines": [labels.get(s, s) for s in entry.get("slots") or []], "why": why}


def _machine(live):
    status = live.get("status") or "unknown"
    if status != "ok" and live.get("detail"):
        status = f"{status}: {live['detail']}"
    return {"machine": live.get("label") or live.get("slot"), "status": status, "serving": live.get("serving"),
            "agrees": live.get("match")}


def summary(page_dir, now=None, limit=5):
    """What is worth testing, how fresh the data is, what each machine serves, and which sources need attention."""
    page_dir = Path(page_dir)
    if not (page_dir / "data.js").is_file():
        return {"ready": False, "message": NO_RUN}
    data = read_data(page_dir)
    now = now or datetime.now(timezone.utc)
    labels = _labels(data)
    tests, watch = data.get("tests") or [], data.get("watch") or []
    age = now - datetime.fromisoformat(data["generated_at"])
    examples = data.get("examples") or {}
    setup = {"example_setup": {"machines": len(examples.get("machines") or []),
                               "hardware_sizes": len(examples.get("boxes") or []),
                               "message": examples.get("message")}} if examples.get("message") else {}
    return {
        **setup,
        "ready": True,
        "data_at": data["generated_at"],
        "stale": age.total_seconds() > STALE_HOURS * 3600,
        "counts": {"worth_testing": len(tests), "watching": len(watch)},
        "budget": data.get("budget") or {},
        "next_up": data.get("nextUp") or [],
        "worth_testing": [_row(t, labels) for t in tests[:max(1, int(limit))]],
        "machines": [_machine(live) for live in data.get("live") or []],
        "source_problems": [{"source": h.get("source"), "status": h.get("status"), "detail": h.get("detail")}
                            for h in data.get("health") or [] if h.get("status") != "ok"],
    }


def model_detail(page_dir, query):
    """Every watchlist entry whose name contains `query`, with its verdict, machines and reason, plus the scores of
    matching model families."""
    page_dir = Path(page_dir)
    if not (page_dir / "data.js").is_file():
        return {"ready": False, "found": [], "message": NO_RUN}
    data, q = read_data(page_dir), query.strip().lower()
    labels = _labels(data)
    found = []
    for verdict, rows in (("worth testing", data.get("tests")), ("watching", data.get("watch"))):
        for r in rows or []:
            if q in (r.get("title") or "").lower() or q in (r.get("key") or "").lower():
                found.append(dict(_row(r, labels), verdict=verdict, type=r.get("type"), flags=r.get("flags") or []))
    families = [{"name": f.get("name") or f.get("family"), "fits_our_machines": f.get("fits"),
                 "scores": {p: s.get("score") for p, s in (f.get("scores") or {}).items() if isinstance(s, dict)}}
                for f in data.get("families") or []
                if q in (f.get("name") or "").lower() or q in (f.get("family") or "").lower()]
    out = {"ready": True, "found": found[:10], "families": families[:5]}
    if not found and not families:
        out["message"] = f"No model matching '{query}' is on the watchlist or the scoreboard."
    return out
