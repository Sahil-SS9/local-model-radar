"""Assemble the console prototype into a review folder: pages, styles, scripts, data and staged OFL fonts.

Usage: python3 prototypes/console/build_console.py <state dir> <review dir>
The previous round-1 prototypes are parked under <review dir>/v1/ so the old links keep working.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONT_SRC = Path("~/repos/design-studio/gallery-mobile")
FONTS = {  # family -> (files, weight per file, style per file)
    "League Gothic": [("league-gothic-latin-400-normal.woff2", "400", "normal")],
    "Geist": [(f"geist-sans-latin-{w}-normal.woff2", w, "normal") for w in ("400", "500", "600", "700")],
    "JetBrains Mono": [(f"jetbrains-mono-latin-{w}-normal.woff2", w, "normal") for w in ("400", "500")],
    "Instrument Serif": [("instrument-serif-latin-400-normal.woff2", "400", "normal"),
                         ("instrument-serif-latin-400-italic.woff2", "400", "italic")],
    "Inter Tight": [(f"inter-tight-latin-{w}-normal.woff2", w, "normal") for w in ("400", "500", "600")],
    "IBM Plex Mono": [(f"ibm-plex-mono-latin-{w}-normal.woff2", w, "normal") for w in ("400", "500")],
    "Syne": [(f"syne-latin-{w}-normal.woff2", w, "normal") for w in ("600", "700", "800")],
    "Geist Mono": [(f"geist-mono-latin-{w}-normal.woff2", w, "normal") for w in ("400", "500")],
}


def find_font(name):
    hits = sorted(FONT_SRC.glob(f"*/fonts/{name}"))
    if not hits:
        raise SystemExit(f"font not found: {name}")
    return hits[0]


def main(state_dir, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    v1 = out / "v1"
    if (out / "a-leaderboard.html").exists():  # park round 1 beside the new build
        v1.mkdir(exist_ok=True)
        for f in ("a-leaderboard.html", "b-slot-cockpit.html", "c-evidence-matrix.html", "index.html"):
            if (out / f).exists():
                shutil.move(str(out / f), str(v1 / f))
    fonts = out / "fonts"
    fonts.mkdir(exist_ok=True)
    faces = []
    for family, files in FONTS.items():
        for name, weight, style in files:
            src = find_font(name)
            shutil.copy2(src, fonts / name)
            faces.append(f'@font-face{{font-family:"{family}";src:url("fonts/{name}") format("woff2");'
                         f'font-weight:{weight};font-style:{style};font-display:swap}}')
    (fonts / "LICENCES.txt").write_text(
        "Fonts staged for the Model Radar console prototype (private review only).\n"
        "All are licensed under the SIL Open Font License, Version 1.1 (https://openfontlicense.org):\n"
        + "".join(f"- {family}\n" for family in FONTS)
        + "Copied from the Design Studio gallery font folders; check each family's upstream OFL notice "
          "before any public release.\n")
    (out / "fonts.css").write_text("\n".join(faces) + "\n")
    for f in ("index.html", "app.css", "app.js", "fx.js", "scope.js", "charts.js"):
        shutil.copy2(HERE / "src" / f, out / f)
    subprocess.run([sys.executable, str(HERE / "build_console_data.py"), state_dir, str(out / "data.js")], check=True)
    build = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    html = (out / "index.html").read_text()
    html = html.replace('href="app.css"', f'href="app.css?b={build}"').replace('src="app.js"', f'src="app.js?b={build}"')
    html = html.replace("</body>", f'<div class="build" style="position:fixed;right:10px;bottom:6px;z-index:5;font:10px ui-monospace,monospace;'
                                   f'opacity:.62;pointer-events:none">build {build}</div>\n</body>')
    (out / "index.html").write_text(html)
    digest = hashlib.sha256((out / "data.js").read_bytes()).hexdigest()[:12]
    print(json.dumps({"out": str(out), "build": build, "fonts": len(faces),
                      "data_sha": digest, "v1_parked": v1.exists()}))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
