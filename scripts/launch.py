"""Run with -I so untrusted workspace modules cannot shadow imports."""

import sys, runpy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
runpy.run_module("mananbot", run_name="__main__")
