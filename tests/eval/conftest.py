"""Shared pytest setup adding eval/ to sys.path cleanly."""

from __future__ import annotations

import pathlib
import sys

_EVAL_DIR = str(pathlib.Path(__file__).resolve().parents[2] / "eval")
if _EVAL_DIR not in sys.path:
    sys.path.insert(0, _EVAL_DIR)
