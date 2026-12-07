"""A cover's cover.json, read and written by the API (zip sets, ADR-169).

Several routes change cover.json: the model's own settings (`Store.save_parameters`), a Desk
correction (`desk._set_params` and its restore when the settings no longer resolve), the open
sides and the zip-set groups (`coverapi.open_sides`). Each is a read-modify-write of the whole
file, so each runs whole under `cover_lock(d)`: two saves never lose each other's change (a
parameter save keeps `zip_groups`, a group save keeps the parameters).

- `cover_lock(d)`   one re-entrant lock per cover folder (by its resolved path), in-process
- `read_cover(p)`   the document, {} when missing, unreadable or not an object
- `write_cover(p, doc, indent=2)`   never half written: a temp file of its own per write (two
                    writers never share one), then `os.replace`

Lock order: a cover's lock is taken before the Desk's `_lock`, never after it.
Only the standard library: every module may import this one without a cycle.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

_locks_guard = threading.Lock()
_locks: dict[str, threading.RLock] = {}


def cover_lock(d: Path) -> threading.RLock:
    """The lock of the cover in folder `d` (the same object for every alias of the folder)."""
    key = str(Path(d).resolve())
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


def read_cover(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        doc = {}
    return doc if isinstance(doc, dict) else {}


def write_cover(path: Path, doc: dict[str, Any], indent: int = 2) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".cover-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(doc, indent=indent) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
