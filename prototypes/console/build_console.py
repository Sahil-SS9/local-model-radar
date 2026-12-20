"""Assemble the console prototype into a review folder: pages, styles, scripts, data and staged OFL fonts.

Usage: python3 prototypes/console/build_console.py <state dir> <review dir>
The previous round-1 prototypes are parked under <review dir>/v1/ so the old links keep working.
"""
import hashlib
import os
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from model_radar.hostenv import child_env  # noqa: E402

HERE = Path(__file__).resolve().parent
# Optional: a folder holding the OFL .woff2 files below (any depth). Without it, or for a face it lacks, the page
# uses the system font stacks app.css names after each face, so a fresh install builds the page unchanged.
FONT_SRC = Path(os.environ.get("MODEL_RADAR_FONTS") or "~/.local/share/model-radar/fonts").expanduser()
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
    """The font file, or None when it is not installed (the system fallback is used instead)."""
    hits = sorted(FONT_SRC.rglob(name)) if FONT_SRC.is_dir() else []
    return hits[0] if hits else None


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
            if src is None:
                continue
            shutil.copy2(src, fonts / name)
            faces.append(f'@font-face{{font-family:"{family}";src:url("fonts/{name}") format("woff2");'
                         f'font-weight:{weight};font-style:{style};font-display:swap}}')
    (fonts / "LICENCES.txt").write_text(
        "Fonts the Model Radar page can use, each under the SIL Open Font License, Version 1.1\n"
        "(https://openfontlicense.org), copied from MODEL_RADAR_FONTS when present:\n"
        + "".join(f"- {family}\n" for family in FONTS)
        + "Any family not found there falls back to the system fonts named in app.css.\n")
    (out / "fonts.css").write_text("\n".join(faces) + "\n")
    for f in ("index.html", "app.css", "app.js", "fx.js", "scope.js", "charts.js"):
        shutil.copy2(HERE / "src" / f, out / f)
    subprocess.run([sys.executable, str(HERE / "build_console_data.py"), state_dir, str(out / "data.js")], check=True,
                   env=child_env())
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
