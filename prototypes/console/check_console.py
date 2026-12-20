"""Browser check for the console prototype: every route x look x mode at 1440x900, plus 1280x800.

Fails on JS errors, network requests, page-level overflow (each page must fit the window; lists scroll
inside their cards), clipped chart text, missing fonts or a background that never drew. Saves screenshots.
Usage: python3 prototypes/console/check_console.py <review dir> <shots dir>
"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROUTES = ["overview", "leaderboard/chart", "leaderboard/table", "variants/variants", "variants/recipes",
          "engines/running", "engines/alternatives", "watchlist", "teams", "sources"]
FAMILIES = {"instrument": ["League Gothic", "Geist", "JetBrains Mono"], "riso": ["Instrument Serif", "Inter Tight", "IBM Plex Mono"],
            "aurora": ["Syne", "Geist", "Geist Mono"]}
LOOKS = [("instrument", "amber"), ("instrument", "ice"), ("instrument", "graphite"), ("riso", None), ("aurora", None)]
SETTLE = """async () => { const fin = document.getAnimations().filter((a) => a.effect && Number.isFinite(a.effect.getComputedTiming().endTime));
  await Promise.race([Promise.all(fin.map((a) => a.finished.catch(() => null))), new Promise((r) => setTimeout(r, 3000))]); }"""
ENGINE_ROWS = """() => [...document.querySelectorAll('.engcard')].map((card) => {
  const shown = (el) => { if (!el) return false; const b = el.getBoundingClientRect(); if (b.height < 8) return false; let top = b.top, bottom = b.bottom;
    for (let a = el.parentElement; a && a !== card.parentElement; a = a.parentElement) { if (getComputedStyle(a).overflowY === 'visible') continue;
      const c = a.getBoundingClientRect(); top = Math.max(top, c.top); bottom = Math.min(bottom, c.bottom); }
    return bottom - top >= b.height - 2; };
  const rows = [...card.querySelectorAll('.wrow')];
  return { card: card.querySelector('h2').textContent, rows: rows.length, shown: rows.filter(shown).length,
           verdict: shown(card.querySelector('.verdict')) }; })"""
PROBE = """(fams) => {
  const view = document.querySelector('#view'), page = view && view.querySelector('.page');
  const clipped = [];
  for (const s of document.querySelectorAll('#view svg')) { const sr = s.getBoundingClientRect(); if (!sr.width) continue;
    for (const t of s.querySelectorAll('text')) { const r = t.getBoundingClientRect();
      if (r.width && (r.left < sr.left - 2 || r.right > sr.right + 2)) clipped.push(t.textContent.slice(0, 30)); } }
  const over = [];
  const clippedBy = (el) => { for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) { const o = getComputedStyle(a).overflowX; if (o !== 'visible' && a.getBoundingClientRect().right <= innerWidth + 1) return true; } return false; };
  if (page) for (const el of page.querySelectorAll('*')) { const r = el.getBoundingClientRect(); if (r.width && r.right > innerWidth + 1 && !clippedBy(el)) { over.push((el.className && el.className.baseVal === undefined ? el.className : el.tagName) + ''); if (over.length > 4) break; } }
  const pr = page ? page.getBoundingClientRect() : null; const below = [];
  const inScroll = (el) => { for (let a = el.parentElement; a && a !== page; a = a.parentElement) if (getComputedStyle(a).overflowY !== 'visible') return true; return false; };
  if (page) for (const el of page.querySelectorAll('*')) { const r = el.getBoundingClientRect(); if (r.height && r.bottom > pr.bottom + 1 && !inScroll(el)) below.push(el.className + ''); }
  return { fits: !!page && pr.bottom <= view.getBoundingClientRect().bottom + 1 && below.length === 0, below: below.slice(0, 3), pageH: page ? Math.round(pr.height) : 0, viewH: view ? view.clientHeight : 0,
    docOverflowX: document.documentElement.scrollWidth - innerWidth, overRight: over, clipped,
    fonts: fams.filter((f) => ![...document.fonts].some((ff) => ff.family.replace(/["']/g, '') === f && ff.status === 'loaded')),
    fx: window.__fx || null, ready: !!(window.__radar && window.__radar.ready) };
}"""


def main(review, shots_dir):
    shots = Path(shots_dir)
    shots.mkdir(parents=True, exist_ok=True)
    base = f"file://{Path(review).resolve()}/index.html"
    report, failures = {}, []
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        for look, ink in LOOKS:
            for mode in ("dark", "light"):
                for w, hgt in ((1440, 900), (1280, 800)):
                    pg = b.new_page(viewport={"width": w, "height": hgt})
                    errs, ext = [], []
                    pg.on("pageerror", lambda e, errs=errs: errs.append(str(e)))
                    pg.on("console", lambda m, errs=errs: errs.append(m.text) if m.type == "error" else None)
                    pg.route("**/*", lambda r, ext=ext: (ext.append(r.request.url), r.abort()) if not r.request.url.startswith("file://") else r.continue_())
                    tag = f"{look}-{ink}" if ink else look
                    pg.goto(f"{base}?look={look}&mode={mode}{'&ink=' + ink if ink else ''}#/overview")
                    pg.wait_for_function("window.__radar && window.__radar.ready", timeout=15000)
                    pg.evaluate("document.fonts.ready")
                    for route in ROUTES:
                        pg.evaluate(f"location.hash = '#/{route}'")
                        pg.wait_for_timeout(250)
                        pg.evaluate(SETTLE)  # measure the settled layout, not an entrance animation mid-flight
                        r = pg.evaluate(PROBE, FAMILIES[look])
                        key = f"{tag}-{mode}-{w}-{route}"
                        r["errors"] = errs[:3]
                        r["external"] = ext[:3]
                        report[key] = r
                        bad = []
                        if errs: bad.append("js errors")
                        if ext: bad.append("network")
                        if not r["fits"]: bad.append(f"page does not fit: {r['below']}")
                        if r["docOverflowX"] > 0 or r["overRight"]: bad.append(f"overflow x {r['docOverflowX']} {r['overRight'][:2]}")
                        if r["clipped"]: bad.append(f"clipped {r['clipped'][:3]}")
                        if r["fonts"]: bad.append(f"fonts missing {r['fonts']}")
                        if not (r["fx"] and r["fx"].get("ok")): bad.append("background did not draw")
                        if route == "engines/running":  # every speed row and the verdict on screen, no inner scroll
                            hidden = [c for c in pg.evaluate(ENGINE_ROWS) if c["shown"] < c["rows"] or not c["verdict"]]
                            if hidden:
                                bad.append(f"engine rows or verdict hidden {hidden[:2]}")
                        if bad:
                            failures.append(f"{key}: {'; '.join(bad)}")
                        if w == 1440 and (tag == "instrument-amber" and mode == "dark" or route == "overview"):
                            pg.wait_for_timeout(900 if route == "overview" else 300)
                            pg.screenshot(path=str(shots / f"{tag}-{mode}-{route.replace('/', '-')}.png"))
                        errs.clear()
                    pg.close()
        b.close()
    print(json.dumps({"checked": len(report), "failures": failures[:60]}, indent=1))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
