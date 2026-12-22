# Model Radar

Watches for new local AI models every day, judges what is worth your attention against the machines you actually
run, and shows the verdict on a page. It ships as a Hermes plugin (a page in Hermes Desktop and the web app, a
settings page, commands and chat tools) and also runs on its own: any scheduler can run the daily job, the page is a
plain web page, and a small read-only MCP server gives Claude Code, Codex and other clients the same two tools (see
"Use it without Hermes"). Reporting only: nothing is downloaded and nothing runs unless you turn the separate
testing switch on.

Built and maintained by Sahil Saghir ([Sahil-SS9](https://github.com/Sahil-SS9)).

[![Model Radar: 349 new local models a week, five worth testing](docs/media/model-radar-preview.gif)](https://github.com/Sahil-SS9/local-model-radar/raw/master/docs/media/model-radar-promo.mp4)

**The one-minute film:** [download model-radar-promo.mp4](https://github.com/Sahil-SS9/local-model-radar/raw/master/docs/media/model-radar-promo.mp4)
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
- Suggests what beats what you run, and says why: a lead on two independent benchmark sources is "confirmed", a
  lead on one is "worth testing, not confirmed", and a strong lab release or a popular upload can be suggested
  before any benchmark exists. Published numbers from a model card or recipe count as labelled claims, never as an
  independent source. Each model is suggested once, with its other builds listed under it, at most 2 new
  suggestions a day and 5 a week (`budget` in `config/radar.json`); anything held back says why.
- The same two tools for Claude Code, Codex or any MCP client, without Hermes (see "Use it without Hermes").

## Install

From the Hermes plugin catalog once its entry has merged, or straight from this repo:

    hermes plugins install https://github.com/Sahil-SS9/local-model-radar.git --enable --yes-deps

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

Run `hermes model-radar hardware presets` for ready-made 8, 16, 24, 32, 48, 64 and 128 GB sizes with room
left for the OS and runtime. For example, `hermes model-radar hardware add 16 kind=apple` adds `16gb` without
changing any machine or replacing an existing size. Pick that size when configuring your machine. The default
kind is `other` if you leave it out. In Desktop, go to Model Radar → Settings → Machines → Hardware sizes
to add, edit or reset a size, then press Save.

### Which builds match your hardware?

MLX and CoreML go only to Apple silicon. Model Radar routes ONNX and OpenVINO builds to CPU machines;
this is a conservative recommendation policy, not a claim that those formats cannot run on accelerators.
bitsandbytes builds are not recommended. Set the size's `kind` to `apple`, `cpu`, `nvidia` or `other`.
The untouched example setup retains its original format rules, including its existing non-language-model handling.
On CPU, Model Radar picks the smallest fitting build that keeps the quality floor and shows “fits, speed unknown”.

To opt in to speed recipes for your own hardware, add precise match terms, for example
`hermes model-radar hardware set my-gpu 'match=RTX 4090,4090'`. The first term also supplies a GitHub recipe search
(up to three extra searches per run). When replacing hardware, update its match terms. Radar stops using
results saved for the old match terms, memory or kind as proof for that size. Adding match terms to a size that had
none also sets its saved results aside, until a daily run finds recipes naming your hardware. If you switch back,
matching saved results become eligible again.

## The daily run

Model Radar is meant to run once a day. Either:

    0 6 * * * cd /path/to/local-model-radar && PYTHONPATH=src python3 -m model_radar --state ~/.hermes/model-radar daily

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

## Use it without Hermes

The radar is plain Python (standard library only). You need Python 3 and a clone of this repository; nothing to
install. Below, `/path/to/...` are placeholders for your own folders.

### Run it once, and daily

```bash
cd /path/to/local-model-radar
export PYTHONPATH=src
export RADAR_STATE_DIR=/path/to/radar/state     # your choice; created on first run. Holds the ledger and settings.json
python3 -m model_radar run                      # collect, sort, write state/reports/latest/ (summary.txt, run.json, report.html)
mkdir -p /path/to/radar/page                    # the page folder must exist before the daily run publishes into it
python3 -m model_radar daily --publish /path/to/radar/page   # run, build the review page, check it, publish it
python3 -m model_radar status                   # last run and trial numbers
```

`--state <folder>` does the same as `RADAR_STATE_DIR`. Keep the page folder beside the state folder (`radar/state` and
`radar/page`): the MCP server below finds it there. A failed daily step leaves the last good page in place and writes
`daily-status.json` in the state folder; the exit code is non-zero. `daily` and `run` read public sources, so they need
a network connection. They never download model files and never test anything: the radar is reporting only.

### Schedule the daily run

cron (`crontab -e`):

```cron
0 6 * * * cd /path/to/local-model-radar && PYTHONPATH=src RADAR_STATE_DIR=/path/to/radar/state python3 -m model_radar daily --publish /path/to/radar/page >> /path/to/radar/daily.log 2>&1
```

systemd timer: `~/.config/systemd/user/model-radar-daily.service`

```ini
[Unit]
Description=Model Radar daily run (reporting only)

[Service]
Type=oneshot
WorkingDirectory=/path/to/local-model-radar
Environment=PYTHONPATH=src
Environment=RADAR_STATE_DIR=/path/to/radar/state
ExecStart=/usr/bin/python3 -m model_radar daily --publish /path/to/radar/page
```

and `~/.config/systemd/user/model-radar-daily.timer`, then `systemctl --user enable --now model-radar-daily.timer`:

```ini
[Unit]
Description=Run Model Radar once a day

[Timer]
OnCalendar=*-*-* 06:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

### Settings

Settings live in `settings.json` in the state folder (`$RADAR_STATE_DIR/settings.json`), laid over the shipped
`config/*.json`: anything you do not set comes from the shipped files. Hand-edit it. A file that is not valid JSON
stops the run with a plain message and exit status 2, so fix it or delete it to start again from the shipped settings.

- `boxes`: your hardware classes, each with a `label`, `usable_gb` (memory the card or machine has) and `weights_gb`
  (how much of it model weights may take). Optional: `kind` (`nvidia`, `apple`, `cpu` or `other`) and `match` (a list
  of chip names, like `["RTX 4090", "4090"]`).
- `machines`: what the radar judges new models against. Each has a `label`, a `box`, a `modality`, `purposes` (what
  it is for, weighted 0 to 1), and optionally `incumbent` (the model it serves now), `serves` and `live`
  (`{"url": ".../v1/models"}`: the radar makes a read-only `GET` there to check what the machine is serving; plain
  `http` works for loopback only, anything else needs `https`).
- `sources`: `x` (on or off, and the accounts you trust) and `discord` (the optional community
  lookup command from `config/watch.json`; it ships off).

The repository ships a set of example machines in `config/slots.json`. Judge against your own instead: add yours as
below and switch each shipped one off with `"<its id from config/slots.json>": {"removed": true}`. Otherwise the radar
judges against them and checks their servers too.

```json
{
  "version": 1,
  "daily_time": "06:00",
  "sources": {
    "x": {"enabled": true, "accounts": ["ExampleCreator"]},
    "discord": {"enabled": false}
  },
  "boxes": {
    "desk_gpu": {"label": "one RTX 4090", "usable_gb": 24, "weights_gb": 19}
  },
  "machines": {
    "desk": {
      "label": "Desk GPU", "box": "desk_gpu", "modality": "llm", "purposes": {"coding": 0.6, "overall": 0.4},
      "incumbent": "Your current model", "serves": "everyday chat and code",
      "live": {"url": "http://127.0.0.1:8080/v1/models"}
    }
  }
}
```

### Feed it X posts from a plain file

Without Hermes there is no X scout, but the radar reads X posts from any JSON Lines file: one JSON object per line,
one post each. Turn X on in settings (`sources.x.enabled`, as above), then point the radar at the file with
`RADAR_X_ROWS=/path/to/x_rows.jsonl`, or `x_rows_path` in `config/watch.json`, or leave both unset and keep the file as
`x_rows.jsonl` in the state folder. Lines that are not JSON are skipped. The fields the collector reads:

- `id`: the post's id (text or number)
- `url`: the post's address
- `created_at`: when it was posted, ISO 8601
- `author`: the account, with or without the `@`
- `text`: the post's text
- `links`: optional list of full addresses the post pointed at (use it when `text` holds shortened ones)

A post is kept when it links a Hugging Face model or a GitHub repository, or when it comes from an account you list in
`sources.x.accounts` and talks about models:

```jsonl
{"id": "1900000000000000001", "url": "https://x.com/ExampleCreator/status/1900000000000000001", "created_at": "2026-12-20T09:30:00+00:00", "author": "ExampleCreator", "text": "New quant just dropped: https://huggingface.co/example-org/Example-Model-30B-GGUF", "links": ["https://huggingface.co/example-org/Example-Model-30B-GGUF"]}
```

### Hermes-only

These need Hermes and do nothing without it: the settings page and the Model Radar tab in Hermes Desktop and the web
app; scheduling from settings (`daily_time` and "Alert my phone" only move Hermes's own cron job: schedule `daily`
yourself as above); the X scout and `x-collect` (they copy posts the Hermes X scout saved: use a plain file as above);
the `hermes model-radar ...` commands; and the chat tools inside Hermes, for which the MCP server below is the equivalent.

### Ask the radar from Claude Code, Codex or any MCP client

`python3 -m model_radar.mcp_server` is a small read-only MCP server on stdio, standard library only. It offers the two
tools the Hermes plugin has, with the same names, inputs and answers:

- `model_radar_status`: the radar's current picture: what is worth testing and why, how many models are being watched,
  how fresh the data is, what each machine is serving, and any source that needs attention (optional `limit`, 1 to 20).
- `model_radar_model`: what the radar says about one model, by part of its name (`query`).

It reads the page folder the daily run built and nothing else: it never runs the radar, writes a file or opens a
network connection. The page folder is `--page <folder>`, else `$MODEL_RADAR_DATA_DIR/page`, else
`$RADAR_STATE_DIR/../page`. Until a page exists, both tools say so and name the command that builds one.

Claude Code: put this in `.mcp.json` in your project (Claude Code asks you to approve a project server the first
time), or add it to your own config with
`claude mcp add model-radar -e PYTHONPATH=/path/to/local-model-radar/src -- python3 -m model_radar.mcp_server --page /path/to/radar/page`
(the name goes before `-e`, which takes several values):

```json
{
  "mcpServers": {
    "model-radar": {
      "command": "python3",
      "args": ["-m", "model_radar.mcp_server", "--page", "/path/to/radar/page"],
      "env": {"PYTHONPATH": "/path/to/local-model-radar/src"}
    }
  }
}
```

Codex: add this to `~/.codex/config.toml`, or run
`codex mcp add model-radar --env PYTHONPATH=/path/to/local-model-radar/src -- python3 -m model_radar.mcp_server --page /path/to/radar/page`,
which writes the same thing:

```toml
[mcp_servers.model-radar]
command = "python3"
args = ["-m", "model_radar.mcp_server", "--page", "/path/to/radar/page"]

[mcp_servers.model-radar.env]
PYTHONPATH = "/path/to/local-model-radar/src"
```

Other clients take the same three things: the command `python3`, the arguments above, and `PYTHONPATH` pointing at this
repository's `src` folder.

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
- **The MCP server (`python3 -m model_radar.mcp_server`, only if you start it):** reads the page folder the daily
  run built and nothing else; no network, no writes, no child processes.
- **Not done:** no hooks, no context injection into chats, no background work inside Hermes (the daily run is
  a scheduled job you create), no telemetry, no self-updating, and nothing is posted anywhere.

## Licence

MIT — see LICENCE.
