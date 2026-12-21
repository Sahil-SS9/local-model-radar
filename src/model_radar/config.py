"""Config loading and the reporting-only guard."""
import json
from pathlib import Path

from model_radar.claims import load as load_claims

ROOT = Path(__file__).resolve().parents[2]  # the repo (plugin) root
CONFIG_DIR = ROOT / "config"


class ConfigError(Exception):
    pass


def validate(cfg, slots, watch):
    """Refuse any config that would let the radar test or download (Sahil, 17/12/26: reporting only)."""
    if cfg.get("testing", {}).get("enabled") is not False:
        raise ConfigError("testing must stay disabled: the radar is reporting-only until Sahil enables testing")
    if cfg.get("downloads", {}).get("enabled") is not False:
        raise ConfigError("downloads must stay disabled: the radar reads metadata only")
    boxes = cfg.get("boxes") or {}
    seen = set()
    for slot in slots:
        sid = slot.get("id")
        if not sid or sid in seen:
            raise ConfigError(f"missing or duplicate slot id: {sid!r}")
        seen.add(sid)
        if slot.get("box") not in boxes:
            raise ConfigError(f"slot {sid} names unknown box {slot.get('box')!r}")
    for key in ("hf_labs", "hf_quantisers", "hf_trending_tasks", "github_engines", "x_handles", "recipe_sites",
                "hf_creators"):
        if key not in watch:
            raise ConfigError(f"watch list is missing {key}")


def load_config(config_dir=CONFIG_DIR):
    d = Path(config_dir)
    cfg = json.loads((d / "radar.json").read_text())
    slots = json.loads((d / "slots.json").read_text())
    watch = json.loads((d / "watch.json").read_text())
    validate(cfg, slots, watch)
    profiles = json.loads((d / "profiles.json").read_text()) if (d / "profiles.json").exists() else {}
    engines = json.loads((d / "engines.json").read_text()).get("engines", []) if (d / "engines.json").exists() else []
    claims, claim_problems = load_claims(d / "claims.json") if (d / "claims.json").exists() else ([], [])
    return {"radar": cfg, "slots": slots, "watch": watch, "profiles": profiles, "engines": engines,
            "claims": claims, "claim_problems": claim_problems}
