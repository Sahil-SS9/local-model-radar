# Set-up

[Back to the README](../README.md)

## Your machines

The machines and hardware sizes that ship with Model Radar are examples. Until you replace them, the page, the settings,
`hermes model-radar status` and the chat tool all say so.

In Hermes, go to **Model Radar → Settings → Machines**, or use the commands below.

1. **Pick or add a hardware size.** A size says how much memory a kind of machine has, and how much of it model files
   may use.

   ```bash
   hermes model-radar hardware presets             # 8, 16, 24, 32, 48, 64 and 128 GB, with room left for the system
   hermes model-radar hardware add 16 kind=apple   # adds a size called 16gb; changes nothing else
   hermes model-radar hardware set my-gpu label="RTX 4070" usable=12 weights=10 kind=nvidia
   hermes model-radar hardware list
   ```

2. **Say which machines you have.** Each has a name, a size and the model it runs now. Remove an example you do not
   have with `hermes model-radar machines remove <id>`.
3. **Optional: add the machine's model server.** Give the address of its `/v1/models` page and the radar checks what it
   is serving. It only reads. Plain `http` works for a server on this machine; any other server needs `https`, for
   example behind a reverse proxy or Tailscale Serve.
4. **If that server needs a key,** give the name of an environment variable, like `EXAMPLE_SERVER_API_KEY`, never the
   key. The radar reads the value when it runs and sends it only to that server.

### Hardware kinds and model formats

| Kind | Gets these builds |
| --- | --- |
| `apple` | GGUF and other general formats, plus MLX and CoreML |
| `cpu` | GGUF and other general formats, plus ONNX and OpenVINO, shown as "fits, speed unknown" |
| `nvidia`, `other` | General formats |

bitsandbytes builds are not recommended for any kind. This is a cautious recommendation, not a claim that a format cannot
run elsewhere. A size you add without a kind is `other`. The untouched example set-up keeps its own format rules.

### Speed results for your exact chip

Tell a size which chip names mean your hardware, and published recipes for that chip count as proof that a model runs:

```bash
hermes model-radar hardware set my-gpu 'match=RTX 4090,4090'
```

The first name is also searched for on GitHub, up to three extra searches a run. If you change the hardware, change the
names too. Results saved for the old names, memory or kind stop counting, and count again if you switch back. Adding
names to a size that had none also sets its saved results aside until a daily run finds recipes for your chip.

## Optional extras

- **Keys.** None is required. Set them the way you set any Hermes key, for example in your profile's `.env`.

  | Key | What it adds |
  | --- | --- |
  | `GITHUB_TOKEN` | A higher GitHub rate limit |
  | `ARTIFICIAL_ANALYSIS_API_KEY` | Artificial Analysis scores |
  | `HF_TOKEN` | Only for the downloads used by optional testing |

- **X accounts.** Add handles on the Sources page. The radar uses posts your own X scout has already saved, if you run
  one, or [posts from a file](standalone.md#feed-it-x-posts-from-a-plain-file).
- **A community lookup.** Point `community` in `config/watch.json` at a local command that prints `{"items": [...]}` and
  set `enabled: true`. It ships switched off.

## The daily run

Model Radar is meant to run once a day. It collects, judges, rebuilds the page and checks it. It sends nothing
anywhere; the page stays on your machine.

### In Hermes

Save this as `~/.hermes/scripts/model-radar-daily.sh`:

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

Keep the name `Model Radar daily`: the settings page uses it to change the time and to send the summary to Hermes
Mobile as an alert.

### Anywhere else

Use cron or a systemd timer: see [Use it without Hermes](standalone.md#schedule-the-daily-run).

## Testing (off by default)

The testing switch has its own door in settings and on the command line (`hermes model-radar testing on`).
With it on, the radar may download the file that fits a machine you nominate, start your own test-server
command for a few minutes, measure speed and a short quality check against the model that machine already
serves, then stop it. It only runs while the machine is idle, and the serving model is never touched. Leave
it off and the radar stays purely a reader.
