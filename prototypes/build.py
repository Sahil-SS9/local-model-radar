"""Render the three self-contained prototype pages plus an index into a review folder. Prototype code."""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGES = [("a-leaderboard.html", "A. Leaderboard",
          "closest to Artificial Analysis: quality-vs-size scatter, bars by purpose, sortable table"),
         ("b-slot-cockpit.html", "B. Slot cockpit",
          "one panel per place a model runs: what runs now against the best option that fits, spider charts"),
         ("c-evidence-matrix.html", "C. Evidence matrix",
          "weekly read: funnel, uploads by day, heat-map table of every score, source agreement")]


def main(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    data = (HERE / "data.json").read_text()
    lib = (HERE / "lib.js").read_text()
    base = (HERE / "base.css").read_text()
    snap = json.loads(data)["generated_at"][:16].replace("T", " ") + " UTC"
    build = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    for fname, _, _ in PAGES:
        doc = (HERE / "pages" / fname).read_text()
        for key, value in (("/*BASE*/", base), ("/*DATA*/", data), ("/*LIB*/", lib), ("{{BUILD}}", build),
                           ("{{SNAP}}", snap)):
            doc = doc.replace(key, value)
        (out / fname).write_text(doc)
    items = "".join(f'<li><a href="{f}">{t}</a> <small>{d}</small></li>' for f, t, d in PAGES)
    (out / "index.html").write_text(
        '<!doctype html><html lang="en-GB"><head><meta charset="utf-8"><title>Model Radar prototypes</title>'
        "<style>body{font:15px/1.5 system-ui,sans-serif;max-width:760px;margin:40px auto;padding:0 20px;color:#0f172a}"
        "a{color:#2563eb;font-weight:600}li{margin:10px 0}small{color:#64748b}</style></head><body>"
        f"<h1>Model Radar dashboard prototypes</h1><p>Real data from this week's radar run ({snap}). Build {build}. "
        f"Reporting only: nothing is tested or switched.</p><ol>{items}</ol></body></html>")
    print(json.dumps({"out": str(out), "build": build, "files": sorted(p.name for p in out.glob("*.html"))}))


if __name__ == "__main__":
    main(sys.argv[1])
