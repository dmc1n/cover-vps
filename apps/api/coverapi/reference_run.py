"""One own-reference comparison in its own process (security audit 9 Dec 2026).

`python -m coverapi.limited AS_MB CPU_S coverapi.reference_run MODEL_DIR KIND REF OUT` parses
the uploaded reference (a 3D file or a PDF), compares it with the program's cover and writes
{"res": ..., "dc": ...} to OUT. It ran on a thread inside the web server before, without the
job limits: a few kilobytes of crafted STEP could grow to many gigabytes there and take the
shop and the studio down. Now a hostile or broken reference ends this process only (ADR-123).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any


def run(model_dir: Path, kind: str, ref: Path) -> dict[str, Any]:
    """The comparison and its AI double check: {"res": ..., "dc": ...}."""
    from coverengine import compare as cmp
    from coverengine.params import Registry

    params = Registry.load(None).resolve()
    try:
        if kind == "surface":
            res = cmp.surface(model_dir, ref, params)
        else:
            res = cmp.drawing(model_dir, ref, params, use_ai=True)
    except Exception as exc:  # noqa: BLE001 - shown on the page, never a crash
        res = {"kind": kind, "reference": ref.name, "error": str(exc)}
    dc = {} if res.get("error") else cmp.double_check(kind, res, ref, model_dir)
    return {"res": res, "dc": dc, "pid": os.getpid()}


def main() -> None:
    model_dir, kind, ref, out = (Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]),
                                 Path(sys.argv[4]))  # fmt: skip
    got = run(model_dir, kind, ref)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(got))
    tmp.replace(out)


if __name__ == "__main__":
    main()
