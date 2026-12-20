# Model Radar page

One page with a sidebar: Overview (your machines, what each runs and the best comparable option, the radar
scope of this week's uploads, what needs your eyes), Leaderboard (quality against size and best-for-purpose
bars on one lined-up scale per purpose, every result behind a score in the model drawers), Variants & recipes
(uploads grouped by base model; recipes and measured speeds by hardware, engine and setup, with free-text
claims marked and never counted as measured), Engines (per machine, a verdict first, then every engine measured
on the same model and box), Watchlist, Teams (the best local option for each kind of work in
`config/profiles.json`) and Sources & rules.

Layers: Ctrl K palette, peek drawers, compare tray, settings (look, ink, light/dark, motion). Looks: Instrument
(three inks), Riso and Aurora, each dark and light.

## Build

    python3 prototypes/console/build_console.py <state folder> <output folder>

Optional fonts: set `MODEL_RADAR_FONTS` to a folder holding the OFL `.woff2` files named in
`build_console.py` (League Gothic, Geist, JetBrains Mono, Instrument Serif, Inter Tight, IBM Plex Mono, Syne,
Geist Mono). Any face not found falls back to the system fonts named in `src/app.css`.

## Credits

The scope shader is a port of the React Bits Radar component; the Aurora field a port of React Bits SoftAurora;
the halftone screens follow the dithercn halftone technique.
