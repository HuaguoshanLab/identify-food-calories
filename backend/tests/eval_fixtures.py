"""Adapt historical shapes in memory for synthetic unit tests, never for release."""

import json
from pathlib import Path


def current_meal_fixture(name: str) -> dict:
    # Keep the original evidence immutable. Callers only write synthetic copies
    # under pytest's temporary directory and must rebind hashes explicitly.
    text = (Path("tests/fixtures/eval_history") / name).read_text()
    return json.loads(text.replace("phase02", "meal").replace("phase2", "meal"))
