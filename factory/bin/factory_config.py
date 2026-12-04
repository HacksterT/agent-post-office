"""The factory's config: factory/defaults.json, shared by every repo and
replaced on upgrade, with this repo's factory/config.json layered on top.

Dicts merge key by key, lists concatenate (without repeats), and any other
value in config.json replaces the default.
"""

import json
from pathlib import Path

FACTORY = Path(__file__).resolve().parents[1]


def merge(base, over):
    if isinstance(base, dict) and isinstance(over, dict):
        out = dict(base)
        for key, value in over.items():
            out[key] = merge(base[key], value) if key in base else value
        return out
    if isinstance(base, list) and isinstance(over, list):
        return base + [x for x in over if x not in base]
    return over


def load():
    defaults = json.loads((FACTORY / "defaults.json").read_text())
    local = json.loads((FACTORY / "config.json").read_text())
    return merge(defaults, local)
