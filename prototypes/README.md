# Page builders

`console/` builds the Model Radar page the plugin shows (one self-contained folder: HTML, CSS, scripts and the
run's data as `data.js`), from a radar state folder. The daily run calls it; you can also run it by hand:

    python3 prototypes/console/build_console.py <state folder> <output folder>

`build.py`, `build_data.py`, `lib.js`, `base.css` and `pages/` are the three single-page layouts the console grew
out of, kept because the console reuses their data builder (`build_data.py`) and chart kit (`lib.js`):

    python3 prototypes/build_data.py <state folder> prototypes/data.json   # read-only over a radar state folder
    python3 prototypes/build.py <output folder>

`data.json` is a small example built from one run, used by the tests.
