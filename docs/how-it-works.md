# How it works

[Back to the README](../README.md)

![How Model Radar works](images/how-it-works.png)

## The daily run, step by step

1. **Collect.** Read public pages: Hugging Face (watched labs, quantisers, trending tasks), GitHub (engine releases and
   recipe repositories), benchmark sites and recipe sites. X posts and a community lookup join in if you set them up.
   One failing source never stops the others; the page lists which ones had trouble.
2. **Remember.** Every item goes into a small local database, the ledger, so the radar knows what is new.
3. **Fit.** Work out which build of a model fits each of your hardware sizes, and how much quality that build keeps.
   A published recipe for your hardware counts as proof that it runs.
4. **Judge.** Compare it with the model each machine runs now.
5. **Suggest.** Pick the few worth your time, within the daily and weekly limits.
6. **Publish.** Build the page, check it, then swap it in. If any step fails, the last good page stays.

## The judging rules

![How a model gets its verdict](images/judging.png)

- **Same tests only.** Two models are compared on tests both of them took. Scores from different lists are lined up
  first, and marked as an estimate when they had to be.
- **Two sources to confirm.** One benchmark site alone can make a model worth testing, never confirmed.
- **Claims stay claims.** Numbers a maker publishes about its own model are labelled, and only compared like for like.
- **Quality floor.** A build must keep about 97% of the full model's quality to count as a good fit
  (`quant_quality_floor` in `config/radar.json`).
- **One suggestion per model.** Its other builds are listed under it.
- **Limits.** 2 a day and 5 a week by default (`budget` in `config/radar.json`). Anything waiting says so.

## Map of the code

```mermaid
flowchart TB
  subgraph run["Daily run"]
    daily["daily.py<br/>run, build, check, publish"] --> pipeline["pipeline.py<br/>one radar run"]
    pipeline --> read["collectors.py · recipes.py<br/>benchmarks.py · engines.py · media.py"]
    read --> net["net.py<br/>read-only requests"]
    pipeline --> judge["sort.py · scores.py · claims.py<br/>fit and verdict"]
    pipeline --> budget["budget.py<br/>daily and weekly limits"]
  end
  settings[("settings.json<br/>over config/")] --> pipeline
  pipeline <--> ledger[("ledger.db")]
  daily --> build["page/<br/>page builder"]
  build --> page[("Page folder")]
  page --> surface["surface.py"]
  page --> browser["Any browser"]
  surface --> desktop["desktop/ and dashboard/<br/>Hermes Desktop and web app"]
  surface --> chat["hermes_plugin.py<br/>chat tools"]
  surface --> mcp["mcp_server.py<br/>Claude Code, Codex"]
  desktop --> settings
  cli["plugin_cli.py<br/>hermes model-radar"] --> settings
```

Everything after the daily run only reads the page folder, so opening the page or asking a question in chat never
starts a run.

## Where your data lives

| What | Where |
| --- | --- |
| Your settings | `settings.json` in the state folder, on top of the shipped `config/` files |
| What the radar has seen | `ledger.db` in the state folder |
| The last run and its report | `reports/latest/` in the state folder |
| The page | the page folder you publish to |

Inside Hermes, all of it is under `$HERMES_HOME/plugin-data/model-radar/`.

The two diagrams are drawn in [`images/diagrams.html`](images/diagrams.html).
