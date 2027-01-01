<div align="center">

# Model Radar

**Know which new local AI models are worth your time, on the machines you actually own.**

[![Licence: MIT](https://img.shields.io/badge/licence-MIT-ffb21e)](LICENSE)
[![Python 3, standard library only](https://img.shields.io/badge/python_3-standard_library_only-78c6ff)](docs/standalone.md)
[![Works with Hermes, Claude Code, Codex](https://img.shields.io/badge/works_with-Hermes_%C2%B7_Claude_Code_%C2%B7_Codex-ff7849)](docs/standalone.md)
[![Reporting only by default](https://img.shields.io/badge/default-reporting_only-a38e75)](#what-it-touches)

[![Model Radar: a week of new local models, sorted](docs/media/model-radar-preview.gif)](https://github.com/Sahil-SS9/local-model-radar/raw/master/docs/media/model-radar-promo.mp4)

[Watch the one-minute film](https://github.com/Sahil-SS9/local-model-radar/raw/master/docs/media/model-radar-promo.mp4) (11 MB)

</div>

Hundreds of local models appear every week. Most will not fit your hardware, and most that fit are no better than what
you run now. Model Radar checks them for you once a day and shows the few worth trying, with the reason.

- **It knows your machines.** NVIDIA cards, Macs, plain CPUs or a mix. It checks memory, file format and quality loss.
- **It compares with what you run.** A model is only "better" when it beats yours on the same tests.
- **It says how sure it is.** Confirmed, worth testing, or just a claim. Everything held back says why.
- **It stays quiet.** At most 2 new suggestions a day and 5 a week, one per model.
- **It only reads.** Nothing is downloaded or run unless you switch testing on.

## How it works

![How Model Radar works: public sources feed a daily run on your computer, which collects, checks fit, judges and suggests, using your settings, then updates the page, chat tools, commands and MCP tools](docs/images/how-it-works.png)

Each new model then gets a verdict:

![How a model gets its verdict: can it run here, is it better, is there a reason to hold it, and what each kind of evidence earns](docs/images/judging.png)

More detail, with a map of the code: [How it works](docs/how-it-works.md).

## Quick start

### With Hermes

Needs Hermes Agent 1.1.0 or newer.

```bash
hermes plugins install https://github.com/Sahil-SS9/local-model-radar.git --enable --yes-deps
```

Open Hermes Desktop or the web app: **Model Radar** is in the sidebar. Then tell it what you own:

```bash
hermes model-radar hardware presets                # ready-made sizes, 8 to 128 GB
hermes model-radar hardware add 16 kind=apple      # for example, a 16 GB Mac
hermes model-radar machines                        # the machines it judges for
```

The machines it ships with are examples. Swap them for yours in **Model Radar → Settings → Machines**; until you do,
the page says it is using examples.

Last, the daily run. Save this as `~/.hermes/scripts/model-radar-daily.sh`:

```bash
#!/bin/bash
home="${HERMES_HOME:-$HOME/.hermes}"
data="$home/plugin-data/model-radar"
mkdir -p "$data/state" "$data/page"
cd "$home/plugins/model-radar" || exit 2
PYTHONPATH=src exec python3 -m model_radar --state "$data/state" daily --publish "$data/page"
```

Run it once to fill the page, then schedule it:

```bash
bash ~/.hermes/scripts/model-radar-daily.sh
hermes cron create --name "Model Radar daily" --no-agent --deliver local --script model-radar-daily.sh "0 6 * * *"
```

Keep that job name: it lets the settings page change the time and the phone alert.

### Without Hermes

You need Python 3 and nothing else.

```bash
git clone https://github.com/Sahil-SS9/local-model-radar.git && cd local-model-radar
export PYTHONPATH=src
mkdir -p ~/radar/page
python3 -m model_radar --state ~/radar/state daily --publish ~/radar/page
```

Then open `~/radar/page/index.html` in a browser. Scheduling, settings and the Claude Code and Codex set-up are in
[Use it without Hermes](docs/standalone.md).

## Guides

| Guide | What is in it |
| --- | --- |
| [Set-up](docs/setup.md) | Your machines and hardware sizes, model formats, optional keys, the daily run, testing |
| [Use it without Hermes](docs/standalone.md) | Scheduling, `settings.json`, X posts from a file, and the MCP server |
| [How it works](docs/how-it-works.md) | The daily run step by step, the judging rules, and a map of the code |

## Repository layout

```text
src/model_radar/   the engine: collect, judge, suggest, settings, commands, MCP server
page/              builds the page; page/src/ is the page itself
desktop/           the Hermes Desktop and web app add-on
dashboard/         the routes that add-on calls
config/            shipped defaults: sources, rules, example machines
docs/              guides, diagrams and the film
tests/             the test suite; needs no network
```

## Development

The plugin uses the Hermes Python plugin SDK: point `HERMES_SRC` at a hermes-agent checkout (v1.1.0 or newer), or
run the tests with a Python that has Hermes installed.

```bash
HERMES_SRC=/path/to/hermes-agent python3 -m unittest discover -s tests -t .   # from the repository root
hermes plugins validate . && hermes plugins doctor . --ci
```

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

## Credits

Built and maintained by Sahil Saghir ([Sahil-SS9](https://github.com/Sahil-SS9)).

Recipe data: RigBase (getrigbase.com/data, CC BY 4.0), SparkBench, GPUwerk, the NVIDIA developer forum and Mia's AI Lab
(mia-ai.net). Benchmark rows are credited in the page, next to every number they supply. The music in the film was made
locally with ACE-Step 1.5 (MIT).

## Licence

[MIT](LICENSE)
