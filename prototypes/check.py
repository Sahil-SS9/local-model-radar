"""Browser check for the prototype pages: JS errors, network use, overflow, clipped SVG text, controls.

Usage: python3 prototypes/check.py <review dir> <screenshot dir>
"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGES = ["a-leaderboard", "b-slot-cockpit", "c-evidence-matrix"]
CLIPPED_TEXT = """() => {
  const out = [];
  for (const s of document.querySelectorAll('svg')) {
    const sr = s.getBoundingClientRect();
    for (const t of s.querySelectorAll('text')) {
      const r = t.getBoundingClientRect();  // client rects include rotation, unlike getBBox
      if (r.width && (r.left < sr.left - 1 || r.right > sr.right + 1 || r.top < sr.top - 1 || r.bottom > sr.bottom + 1))
        out.push(t.textContent.slice(0, 40));
    }
  }
  return out;
}"""
OVERLAPS = """() => {
  const out = [];
  for (const s of document.querySelectorAll('svg')) {
    const boxes = [...s.querySelectorAll('text.band, text.lbl:not(.dim)')].map(t => [t.textContent, t.getBBox()]);
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const [na, a] = boxes[i], [nb, b] = boxes[j];
      if (a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height)
        out.push(na.slice(0, 24) + ' / ' + nb.slice(0, 24));
    }
  }
  return out;
}"""


def main(review_dir, shot_dir):
    review, shots = Path(review_dir), Path(shot_dir)
    shots.mkdir(parents=True, exist_ok=True)
    report = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name in PAGES:
            for width in (1440, 1024):
                page = browser.new_page(viewport={"width": width, "height": 900})
                errors, external = [], []
                page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                page.on("console", lambda m, errors=errors: errors.append(m.text) if m.type == "error" else None)
                page.route("**/*", lambda r, external=external: (external.append(r.request.url), r.abort())
                           if not r.request.url.startswith("file://") else r.continue_())
                page.goto(f"file://{review / (name + '.html')}")
                page.wait_for_timeout(400)
                clicks = 0
                for sel in ("button.seg", "button.more", "table.scores th"):
                    for i in range(min(9, len(page.query_selector_all(sel)))):
                        found = page.query_selector_all(sel)  # re-query: controls re-render their section
                        if i < len(found):
                            found[i].click()
                            clicks += 1
                page.wait_for_timeout(200)
                info = page.evaluate("""() => ({svgs: document.querySelectorAll('svg').length,
                    marks: document.querySelectorAll('svg circle, svg path, svg rect').length,
                    rows: document.querySelectorAll('table tbody tr').length,
                    overflow: document.documentElement.scrollWidth - window.innerWidth})""")
                info.update(clipped=page.evaluate(CLIPPED_TEXT), overlaps=page.evaluate(OVERLAPS), errors=errors[:5],
                            external_requests=external[:5], clicks=clicks)
                if width == 1440:  # screenshot the default state, not the state the clicks left behind
                    page.reload()
                    page.wait_for_timeout(400)
                    info["clipped"] += page.evaluate(CLIPPED_TEXT)
                    info["overlaps"] += page.evaluate(OVERLAPS)
                    page.screenshot(path=str(shots / f"{name}.png"), full_page=True)
                report[f"{name}@{width}"] = info
                page.close()
        browser.close()
    print(json.dumps(report, indent=1))
    bad = {k: v for k, v in report.items() if v["errors"] or v["external_requests"] or v["overflow"] > 0 or v["clipped"]}
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
