"""Company settings the owner changes himself in the studio (ADR-188).

Most company defaults live in config/defaults.yaml and change with a commit. A few the owner
sets in Settings -> Rules & defaults; they are kept in <data>/company-parameters.yaml, a layer
between the defaults and the family preset (`params.registry.resolve_model`), so every cover
uses them on its next export and a cover's own value (its Adjust tab) still wins.

Only the keys in `EDITABLE` may be set there. Like the learned rules (ADR-082) the file is read
only when the app says where the data is (COVER_DATA_DIR): a hand-run CLI or a test never picks
up the server's settings by accident.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

FILE = "company-parameters.yaml"
HISTORY = "company-parameters.log"
# key -> (least, most); the most may name another key's value (the round logo stays inside its
# hood; ADR-190)
EDITABLE: dict[str, tuple[float, float | str]] = {
    "features.vent_logo_diameter_mm": (10.0, "features.vent_hood_top_width_mm"),
    "features.vent_logo_above_strip_mm": (0.0, "features.vent_height_mm"),
}


def path(base: Path | None = None) -> Path | None:
    if base is None:
        env = os.environ.get("COVER_DATA_DIR")
        base = Path(env) if env else None
    return base / FILE if base else None


def _yaml() -> Any:
    from ruamel.yaml import YAML

    return YAML(typ="safe")


def values(base: Path | None = None) -> dict[str, Any]:
    """The owner's settings, flat dotted keys ({} when none); unknown keys are left out."""
    p = path(base)
    if p is None or not p.is_file():
        return {}
    data = _yaml().load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if str(k) in EDITABLE}


def layer(base: Path | None = None) -> dict[str, Any]:
    """The settings as a parameter tree, for `resolve_model`."""
    tree: dict[str, Any] = {}
    for key, value in values(base).items():
        *head, last = key.split(".")
        node = tree
        for k in head:
            node = node.setdefault(k, {})
        node[last] = value
    return tree


def check(key: str, value: Any, params: Any) -> str | None:
    """Why `value` cannot be set for `key` (None: it can)."""
    if key not in EDITABLE:
        return f"{key} is not a setting the studio may change"
    if isinstance(value, bool) or not isinstance(value, int | float):
        return f"{key}: a number"
    least, most = EDITABLE[key]
    top = float(params[most]) if isinstance(most, str) else most
    if not least <= float(value) <= top:
        return f"{key}: between {least:g} and {top:g} mm"
    return None


def write(base: Path, changes: dict[str, Any], by: str) -> dict[str, Any]:
    """Set (a number) or clear (None: back to the default) some settings; one history line."""
    cur = values(base)
    for key, value in changes.items():
        if value is None:
            cur.pop(key, None)
        else:
            cur[key] = value
    p = base / FILE
    tmp = p.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        _yaml().dump(dict(sorted(cur.items())), fh)
    tmp.replace(p)
    line = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "by": by, "changes": changes}
    with (base / HISTORY).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(line) + "\n")
    return cur
