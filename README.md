# Model Radar

A Hermes plugin that watches for new local AI models every day, judges what is worth your attention against the
machines you actually run, and shows the verdict on a page in Hermes Desktop and the web app. Reporting only:
nothing is downloaded and nothing runs unless you turn the separate testing switch on.

Built and maintained by Sahil Saghir ([Sahil-SS9](https://github.com/Sahil-SS9)).

## What it does

- Watches Hugging Face labs and quantisers, Hugging Face trending tasks, GitHub releases of the major inference
  engines (llama.cpp, vLLM, SGLang and friends), the accounts you follow, and public recipe sites.
- Judges each new upload against your machines: does the file fit, at which quant, against which of your boxes,
  and is it actually better than what you already run (never one flattering pair of numbers; like-for-like or
  marked as an estimate).
- Shows a page in Hermes Desktop and the web app: today's uploads, worth-testing and watch lists, per-machine
  fit, engine releases and recipes.
- Two agent tools (`model_radar_model`, `model_radar_status`) so any chat, including Hermes Mobile, can ask
  what is in and where to get it.
- A settings page and matching `hermes model-radar` commands for sources, machines, the daily run, X accounts
  and the testing switch.

## Install

From the Hermes plugin catalog once its entry has merged, or straight from this repo:

    hermes plugins install https://github.com/Sahil-SS9/hermes-model-radar.git --enable --yes-deps

Open Hermes Desktop -> Capabilities -> Plugins, or the web app, and the Model Radar page is in the sidebar.

## Set your machines up (one minute)

The shipped machine list holds examples. On the settings page (Sources / Machines / Daily run / Testing), set
each machine you want judged against:

- its slot (a GPU box, a pair, worker roles) and, if you run a model server, the address of its `/v1/models`
  page (read-only GET; the radar never changes a server's state);
- API keys are never typed into the plugin: give the name of an environment variable (like
  `EXAMPLE_SERVER_API_KEY`) and the radar reads the value itself, at run time, and sends it only to that server.

Optional extras:

- **Artificial Analysis**: put your key in the file named in `config/radar.json`
  (`~/.config/model-radar/artificial-analysis.key` by default). No key: the radar reports that AA is off.
- **X accounts**: add handles on the Sources page; each is checked through X's public embed lookup, and every
  4 hours the radar copies the newest saved posts your own X scout already collected, if you run one.
- **A community lookup**: point `community` in `config/watch.json` at any local command that prints
  `{"items": [...]}` and set `enabled: true`; the radar treats its output as another source, counted like
  the rest. Shipped off.

## The daily run

Model Radar is meant to run once a day. Either:

    0 6 * * * cd /path/to/hermes-model-radar && PYTHONPATH=src python3 -m model_radar --state ~/.hermes/model-radar daily

or the same through Hermes's own scheduler (`hermes cron create ... --no-agent`), which also lets the daily
summary reach Hermes Mobile as an alert if you want that.

The daily run collects, judges, rebuilds the page's data and checks the page. It sends nothing anywhere; the
page it builds lives on this machine.

## Testing (off by default)

The testing switch has its own door in settings and on the command line (`hermes model-radar testing on`).
With it on, the radar may download the file that fits a machine you nominate, start your own test-server
command for a few minutes, measure speed and a short quality check against the model that machine already
serves, then stop it. It only runs while the machine is idle, and the serving model is never touched. Leave
it off and the radar stays purely a reader.

## Develop

    python3 -m unittest discover -s tests -t .     # from the repo root; needs no network
    hermes plugins validate . && hermes plugins doctor . --ci

`src/model_radar/` is the engine; `dashboard/` and `desktop/` are the page halves the Hermes SDK surface
loads; `config/` holds the shipped defaults, which the settings page edits into a state file next to your
data.

## Credits

Recipe fit data: RigBase (getrigbase.com/data), CC BY 4.0; SparkBench; GPUwerk; NVIDIA developer forum
measurements; recipe pages from Mia's AI Lab (mia-ai.net). Benchmark rows are credited in-app next to every
number they come from.

## Licence

MIT — see LICENCE.
