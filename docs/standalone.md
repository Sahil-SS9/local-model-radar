# Use it without Hermes

[Back to the README](../README.md)

The radar is plain Python (standard library only). You need Python 3 and a clone of this repository; nothing to
install. Below, `/path/to/...` are placeholders for your own folders.

## Run it once, and daily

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

## Schedule the daily run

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

## Settings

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

## Feed it X posts from a plain file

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

## Hermes-only

These need Hermes and do nothing without it: the settings page and the Model Radar tab in Hermes Desktop and the web
app; scheduling from settings (`daily_time` and "Alert my phone" only move Hermes's own cron job: schedule `daily`
yourself as above); the X scout and `x-collect` (they copy posts the Hermes X scout saved: use a plain file as above);
the `hermes model-radar ...` commands; and the chat tools inside Hermes, for which the MCP server below is the equivalent.

## Ask the radar from Claude Code, Codex or any MCP client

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
