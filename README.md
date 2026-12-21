# Model Radar

A Hermes plugin that watches for new local AI models every day, judges what is worth your attention against the
machines you actually run, and shows the verdict on a page in Hermes Desktop and the web app. Reporting only:
nothing is downloaded and nothing runs unless you turn the separate testing switch on.

Built and maintained by Sahil Saghir ([Sahil-SS9](https://github.com/Sahil-SS9)).

[![Model Radar: 349 new local models a week, five worth testing](docs/media/model-radar-preview.gif)](https://github.com/Sahil-SS9/hermes-model-radar/raw/master/docs/media/model-radar-promo.mp4)

**The one-minute film:** [download model-radar-promo.mp4](https://github.com/Sahil-SS9/hermes-model-radar/raw/master/docs/media/model-radar-promo.mp4)
(11 MB). Every shot of the product is a real recording of the page; the music was made locally with ACE-Step 1.5
(MIT).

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
- A settings page and matching `hermes model-radar` commands for sources, machines, hardware sizes, the daily
  run, X accounts and the testing switch.

## Install

From the Hermes plugin catalog once its entry has merged, or straight from this repo:

    hermes plugins install https://github.com/Sahil-SS9/hermes-model-radar.git --enable --yes-deps

Open Hermes Desktop -> Capabilities -> Plugins, or the web app, and the Model Radar page is in the sidebar.

## Set your machines up (one minute)

The shipped machine list holds examples. On the settings page (Sources / Machines / Daily run / Testing), set
each machine you want judged against:

- its slot (a GPU box, a pair, worker roles) and, if you run a model server, the address of its `/v1/models`
  page (read-only GET; the radar never changes a server's state). Plain http works for a server on this
  machine; a server on another machine needs https (for example behind a reverse proxy or Tailscale Serve);
- API keys are never typed into the plugin: give the name of an environment variable (like
  `EXAMPLE_SERVER_API_KEY`) and the radar reads the value itself, at run time, and sends it only to that server.
- its hardware size: how much memory that kind of machine has, and how much of it is left for model files. The
  four shipped sizes (one or two 24 GB GPUs, one or two DGX Sparks) are examples as well. See them with
  `hermes model-radar hardware list`, change one with `hermes model-radar hardware set <id> usable=<GB> weights=<GB>`,
  or add your own by giving a new id and a `label=`. Remove an example machine you do not have with
  `hermes model-radar machines remove <id>`.

Until you have done this, the radar says so wherever you look: an "Example machines" chip on the page, a line in
`hermes model-radar status`, a note on the settings page and in the chat tool's answer. A machine or hardware size
you have changed is yours and stops counting; the page shows your machines, not the shipped list.

Optional extras:

- **Keys**: all optional, each read through Hermes's own secret lookup: `GITHUB_TOKEN` (raises GitHub's
  rate limit), `ARTIFICIAL_ANALYSIS_API_KEY` (adds Artificial Analysis's scores; without it the radar says AA is
  off) and `HF_TOKEN` (only for the optional testing downloads). Set them the way you set any Hermes key, for
  example in your profile's `.env`. A standalone daily run outside Hermes reads them from its own environment.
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

Repository layout:

- `src/model_radar/`: the engine (collectors, judging, the daily run, settings, testing, the CLI).
- `prototypes/`: the page builder; `prototypes/console/src/` is the page itself (HTML, CSS and JavaScript).
- `dashboard/` and `desktop/`: the two halves the Hermes SDK surface loads (routes and the Desktop add-on).
- `config/`: the shipped defaults, which the settings page edits into a state file next to your data.
- `tests/`: the unit suite. `docs/media/`: the film and its preview.

## Credits

Recipe fit data: RigBase (getrigbase.com/data), CC BY 4.0; SparkBench; GPUwerk; NVIDIA developer forum
measurements; recipe pages from Mia's AI Lab (mia-ai.net). Benchmark rows are credited in-app next to every
number they come from.

## What it touches

- **Network (read-only GETs):** huggingface.co (model and file listings), api.github.com (engine releases and
  the accounts a GitHub user follows), Artificial Analysis, BenchLM, LLM Stats, SparkBench, GPUwerk, RigBase,
  the NVIDIA developer forum and Mia's AI Lab (public benchmark and recipe pages), publish.x.com (X's public
  embed lookup, only when you add an X account), and the `/v1/models` page of each model server you list
  (plain http only for a server on this machine: 127.0.0.1, localhost or ::1; any other server needs https, and
  an address carrying a user name or password is refused; a redirect from your own server is refused, so a key
  never follows it elsewhere). Links collected from these sites reach the page only as http(s) addresses.
- **Credentials:** it never stores or reads a key file. Inside Hermes every key comes through Hermes's
  profile-scoped secret lookup (`agent.secret_scope.get_secret`): the variable you name for each server, and the
  optional `GITHUB_TOKEN`/`GH_TOKEN`, `ARTIFICIAL_ANALYSIS_API_KEY` and `HF_TOKEN`. A standalone daily run
  outside Hermes reads the same names from its own environment. Each key is sent only to the host it belongs
  to.
- **Commands it runs:** `hermes cron edit` on your "Model Radar daily" job, only when
  you change the daily time or the phone alert in settings; the community lookup command, only if you set one
  up (ships off); and, only with the testing switch on, your own test-server launch command plus model
  downloads from Hugging Face into the folder you chose. Every command it runs gets a minimal environment
  (path, home, locale, temp folder, GPU selection and Model Radar's own settings, plus HERMES_HOME where Hermes
  needs it): no API keys, tokens or Hermes run settings such as approval mode ever reach a child process.
- **Files:** writes only under `$HERMES_HOME/plugin-data/model-radar/` (settings with owner-only permissions,
  a SQLite ledger, the page data). Reads the active profile's `cron/jobs.json` to show the daily job, and, if you
  run an X scout job, the posts file it already saved.
- **Not done:** no hooks, no context injection into chats, no background work inside Hermes (the daily run is
  a scheduled job you create), no telemetry, no self-updating, and nothing is posted anywhere.

## Licence

MIT — see LICENCE.
