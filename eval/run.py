"""CLI entrypoint for `make eval` and direct invocation (`uv run --all-packages python eval/run.py`)."""

from __future__ import annotations

import pathlib
import sys

# Ensure eval/ is on sys.path without shadowing Python's built-in `eval()`.
_EVAL_DIR = str(pathlib.Path(__file__).resolve().parent)
if _EVAL_DIR not in sys.path:
    sys.path.insert(0, _EVAL_DIR)

from paymatch_eval.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
