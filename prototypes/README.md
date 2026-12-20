# Dashboard prototypes (not product code)

Three throwaway designs for the Model Radar page, built from one real radar run so Sahil can pick a
direction before the real page is built into the KENSEI dashboard (checklist item E4).

- A. Leaderboard: closest to Artificial Analysis. Quality-against-size scatter with our hardware as bands,
  bars by purpose with one dot per source, sortable score table.
- B. Slot cockpit: one panel per place a model runs, showing what runs there now against the best known
  option that fits, with grouped bars per purpose.
- C. Evidence matrix: a weekly read. Funnel, uploads by day, heat-map table of every score, source agreement.

Each page is one self-contained HTML file: data, script and styles are inlined, so nothing is fetched.

## Rebuild

    python3 prototypes/build_data.py state/dry9 prototypes/data.json   # read-only over a radar state folder
    python3 prototypes/build.py a scratch folder          # writes the pages and index.html
    python3 prototypes/check.py a scratch folder evidence/shots

`check.py` loads each page in headless Chromium at 1440 and 1024 px wide. It blocks all network requests and
clicks every control. It fails on JS errors, network use, horizontal overflow or chart text that is clipped.
It also reports overlapping chart labels and saves full-page screenshots.

## Files

- `build_data.py`: turns run.json, the benchmark caches and the ledger into `data.json` (families, scores per
  purpose with per-source values, slots, bands, timeline).
- `lib.js`: shared chart kit (scatter, purpose bars, slot bars, funnel, day stack, tables). Plain SVG, no
  libraries.
- `base.css`, `pages/*.html`: shared styles and the three page templates.
