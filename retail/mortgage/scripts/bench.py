"""Runs the test bench with a chosen settings file. Works the same on Windows, macOS and Linux.

    python scripts/bench.py                                      # free mock model
    python scripts/bench.py --settings config/settings.openai.yaml   # real OpenAI calls (costs money)
"""
import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests" / "bench")]

from run_bench import main  # noqa: E402

p = argparse.ArgumentParser()
p.add_argument("--settings", default=None, help="settings file, e.g. config/settings.openai.yaml")
a = p.parse_args()
settings = str((ROOT / a.settings).resolve()) if a.settings else None
sys.exit(0 if asyncio.run(main(settings)) else 1)
