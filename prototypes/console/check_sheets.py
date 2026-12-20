"""Side-sheet check (Sahil 18/12 (e): "visual defects especially with the slide out, overlapping text").

Opens every kind of sheet (machine, media machine, model, upload, recipe) in every look and size, visits every tab,
and fails on overlapping text, a sheet body wider than the sheet, or a tab with nothing in it.
Text is clipped to what is visible (ellipsis cells do not count as overlaps).

    python3 prototypes/console/check_sheets.py <build dir> [out.json]
"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

LOOKS = [("instrument", "amber"), ("instrument", "ice"), ("instrument", "graphite"), ("riso", None), ("aurora", None)]
SIZES = [(1440, 900), (1280, 800)]
PROBE = """() => {
  const sheet = [...document.querySelectorAll('.drawer.open')].pop();
  if (!sheet) return {err: 'no sheet open'};
  const pane = sheet.querySelector('.pane:not([hidden])') || sheet.querySelector('.db');
  const inter = (a, b) => ({left: Math.max(a.left, b.left), top: Math.max(a.top, b.top), right: Math.min(a.right, b.right), bottom: Math.min(a.bottom, b.bottom)});
  const clipOf = (el) => { let c = sheet.querySelector('.db').getBoundingClientRect();
    for (let a = el; a && a !== sheet; a = a.parentElement) { const s = getComputedStyle(a);
      if (s.overflowX !== 'visible' || s.overflowY !== 'visible') c = inter(c, a.getBoundingClientRect()); }
    return c; };
  const boxes = [];
  for (const el of pane.querySelectorAll('*')) {
    if (getComputedStyle(el).visibility === 'hidden') continue;
    const clip = clipOf(el);
    for (const n of el.childNodes) {
      if (n.nodeType !== 3 || !n.textContent.trim()) continue;
      const rg = document.createRange(); rg.selectNodeContents(n);
      for (const r of rg.getClientRects()) {
        const c = inter(r, clip);
        if (c.right - c.left > 1.5 && c.bottom - c.top > 1.5) boxes.push({c, el, t: n.textContent.trim().slice(0, 40)});
      }
    }
  }
  const hits = [];
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i], b = boxes[j]; if (a.el === b.el) continue;
    const w = Math.min(a.c.right, b.c.right) - Math.max(a.c.left, b.c.left), h = Math.min(a.c.bottom, b.c.bottom) - Math.max(a.c.top, b.c.top);
    if (w > 2 && h > 2) hits.push([a.t, b.t, Math.round(w), Math.round(h)]);
  }
  const db = sheet.querySelector('.db');
  return {texts: boxes.length, hits: hits.slice(0, 4), nhits: hits.length, wide: db.scrollWidth - db.clientWidth,
          sheetW: Math.round(sheet.getBoundingClientRect().width), empty: !pane.textContent.trim()};
}"""


def visit(pg, opener, label, failures, stats):
    pg.evaluate(opener)
    pg.wait_for_timeout(650)
    tabs = pg.evaluate("[...document.querySelectorAll('.drawer.open .stabs [data-tab]')].map(b => b.dataset.tab)") or [None]
    for t in tabs:
        if t:
            pg.click(f".drawer.open .stabs [data-tab='{t}']")
            pg.wait_for_timeout(250)
        r = pg.evaluate(PROBE)
        stats["panes"] += 1
        if r.get("err") or r["nhits"] or r["wide"] > 1 or r["empty"]:
            failures.append(f"{label} tab {t}: {json.dumps(r)[:400]}")
    pg.keyboard.press("Escape")
    pg.wait_for_timeout(450)


def main(build, out=None):
    base = Path(build).resolve().as_uri() + "/index.html"
    failures, stats = [], {"panes": 0, "combos": 0}
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        for look, ink in LOOKS:
            for w, hgt in SIZES:
                pg = b.new_page(viewport={"width": w, "height": hgt})
                errors = []
                pg.on("pageerror", lambda e: errors.append(str(e)))
                pg.goto(f"{base}?look={look}{'&ink=' + ink if ink else ''}&motion=off#/overview")
                pg.wait_for_timeout(1200)
                tag = f"{look}{'-' + ink if ink else ''}-{w}"
                ids = pg.evaluate("""() => { const D = window.RADAR;
                  const llm = D.slots.filter(s => s.modality === 'llm' && (s.engines || s.current)).map(s => s.id).slice(0, 4);
                  const media = D.slots.filter(s => s.modality !== 'llm' && (s.purpose_rows || []).length).map(s => s.id).slice(0, 3);
                  const fams = D.families.filter(f => (f.evidence || []).length).sort((a, b) => b.evidence.length - a.evidence.length).slice(0, 3).map(f => f.family);
                  const vars = D.variants.filter(v => v.reasons.length).sort((a, b) => b.reasons.join('').length - a.reasons.join('').length).slice(0, 2).map(v => v.id);
                  return {llm, media, fams, vars}; }""")
                for sid in ids["llm"] + ids["media"]:
                    visit(pg, f"window.__radar.peekSlot({json.dumps(sid)})", f"{tag} machine {sid}", failures, stats)
                for f in ids["fams"]:
                    visit(pg, f"window.__radar.peekFamily({json.dumps(f)})", f"{tag} model {f}", failures, stats)
                for v in ids["vars"]:
                    visit(pg, f"window.__radar.peekVariant({json.dumps(v)})", f"{tag} upload {v}", failures, stats)
                visit(pg, "window.__radar.peekRecipe(window.RADAR.recipesAll[0])", f"{tag} recipe", failures, stats)
                if errors:
                    failures.append(f"{tag}: page errors {errors[:2]}")
                stats["combos"] += 1
                pg.close()
        b.close()
    result = {"combinations": stats["combos"], "panes_checked": stats["panes"], "failures": failures}
    text = json.dumps(result, indent=1)
    if out:
        Path(out).write_text(text + "\n")
    print(text[:6000])
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
