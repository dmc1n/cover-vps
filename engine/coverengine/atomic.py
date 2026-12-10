"""A JSON file written so no reader ever sees it half written (review M1, 10 Dec 2026).

- `write_json(path, doc, indent=2)`   a temp file of its own per write in the same folder (two
                                      writers never share one), then `os.replace`

The file gets the mode an ordinary write would (0666 less the umask), not mkstemp's 0600: with the
data folder shared between the service user `cover` and `dev` (group `cover`, UMask 0007, ADR-182)
the other side must still read and write it.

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


def umask() -> int:
    """This process's umask, read without changing it (os.umask would, for every thread)."""
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            for line in f:
                if line.startswith("Umask:"):
                    return int(line.split()[1], 8)  # param-ok: octal, the base of a umask
    except (OSError, ValueError):
        pass
    return 0o077  # unknown: as private as mkstemp's own 0600


def new_file_mode() -> int:
    """The mode open() would give a new file: 0666 less the umask."""
    return 0o666 & ~umask()


def write_json(path: Path, doc: Any, indent: int = 2, prefix: str = ".cover-") -> None:
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=prefix, suffix=".tmp")
    try:
        os.fchmod(fd, new_file_mode())
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(doc, indent=indent) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
