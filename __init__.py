"""Hermes plugin entry point for Model Radar (the agent half). The engine is the uniquely named `model_radar`
package under src/; only src/ goes on the import path, so nothing else in this folder can shadow another plugin."""
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from model_radar.hermes_plugin import register  # noqa: E402,F401
