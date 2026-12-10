"""A JSON file written so no reader ever sees it half written (review M1, 10 Dec 2026).

- `write_json(path, doc, indent=2)`   a temp file of its own per write in the same folder (two
                                      writers never share one), then `os.replace`

Used for a cover's cover.json by the engine (`catalogue.set_info`) and the API
(`coverapi.cover_file.write_cover`). Atomic is not the same as safe from lost updates: a
read-modify-write in the API still runs under `coverapi.cover_file.cover_lock`.
Only the standard library.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


def write_json(path: Path, doc: Any, indent: int = 2, prefix: str = ".cover-") -> None:
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=prefix, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(doc, indent=indent) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
