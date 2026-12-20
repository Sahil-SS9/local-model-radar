# Model Radar console (prototype, round 3)

Round 1 (three single pages) is parked under `v1/` in the review folder. One tool, seven pages in a sidebar;
each page fits a 1440x900 or 1280x800 window, and long lists scroll inside their card. Real data from one radar run.

- Overview: KPI strip, the machines (what runs on each box, how much of its job is scored, the like-for-like gap
  to the best comparable option), the radar scope (every upload this week; centre = worth testing, edge =
  ignored), and what needs your eyes. A model-type bar (language, image, video, transcription, voice,
  embeddings, classifiers, vision, audio) filters the overview, variants and watchlist.
- Leaderboard: quality against size and best-for-purpose bars on one lined-up scale per purpose (the caption names
  the anchor leaderboard). Where few models line up, the page says so and offers each other test's raw results.
  Table view with every score. Model drawers list every result behind a score and whether it was lined up.
- Variants & recipes: every upload grouped by base model; recipes and measured speeds from six sources (Mia's AI
  Lab, RigBase, SparkBench, GPUwerk, the NVIDIA Spark forum, GitHub) by hardware, engine, setup and speed.
  Claims from free text (forum titles, repo descriptions) are marked and never count as measured.
- Engines: per machine, a verdict first, then our engine and every engine measured on the same model and box
  (ours first, alternatives fastest first). A faster result counts only at a quant that keeps about 97% of
  quality (D10). The Alternatives tab lists the engines we do not run, with GitHub activity and recipe evidence,
  plus engines seen in recipes but not tracked yet.
- Watchlist, Teams, Sources & rules (with the scoring rules in plain words).

Layers: Ctrl K palette, peek drawers, compare tray, settings (look, ink, light/dark, motion), toasts with undo.
Looks: Instrument with three inks (Amber default, Ice, Graphite), Riso, Aurora; each dark and light. No green.
Marks and the compare tray are kept in the browser only (preview); the real build writes marks to the radar.

## Build and check

    python3 prototypes/console/build_console.py state/dry12 a scratch folder
    python3 prototypes/console/check_console.py a scratch folder evidence/console/shots
    python3 prototypes/console/check_interactions.py a scratch folder

`check_console.py` loads all 10 views in 5 looks x 2 modes x 2 sizes (200 combinations) and fails on JS errors,
network requests, a page that does not fit, clipped chart text, fonts that did not load, a background that never
drew, or an engine card whose speed rows or verdict need scrolling. `check_interactions.py` drives the palette,
drawers, marks with undo, compare, settings and inks, type filters, recipes, engines and the leaderboard.

## Sources of the techniques
- Scope scene shader: ported from the React Bits Radar component (Design Studio library).
- Aurora field: ported from React Bits SoftAurora. Halftone screens: technique from dithercn halftone.
- Fonts: OFL faces staged from the Design Studio gallery folders (see fonts/LICENCES.txt in the build).
- Anchors and moves: MOVES.md (Artificial Analysis, Epoch AI, OpenRouter rankings, Linear; captured 18/12).
