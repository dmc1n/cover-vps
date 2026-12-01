"""A drape is reused while nothing it depends on changed (ADR-162, after ADR-080 and ADR-129).

The drape takes 40-60 minutes a sofa on this server and minutes on a GPU; the same cover was
draped three times on one day (Sorrento chaise, 16 Nov 2026) without a change in between. So
`cover drape` (and the studio's "Drape check", which runs it) leaves a fingerprint of what went
in, in drape.json, and the next run compares:

- the files it reads: the cut pieces (panels.npz, panels.json), the furniture (model.glb), the
  hull's record (hull.json: the balloons and the chair space), balloons.glb (the rain on the
  drape), cover.json without its catalogue notes and parameters (as the step cache);
- the colliders as the solver gets them (the furniture, the balloons, the chair space), by
  their arrays: a balloon model elsewhere or a change in how they are built counts too;
- the value of every parameter the run read, on this server or on the GPU (the container sends
  back the keys it read); the AI's, the spend guard's and the server's limits do not count,
  they change the second opinion or the bookkeeping, not where the fabric lies;
- the solver's code (drape*, rain, the flattening of the pieces' rest shapes) and the versions
  of Newton and Warp. Not the rest of the engine: a change elsewhere does not redo 266 drapes.

It is reused only while every file the run wrote is still there and not empty (ADR-129).
`--force` always calculates. A drape.json without a fingerprint (from before ADR-162) is not
reused: what it was made from is unknown.
"""

from __future__ import annotations

import hashlib
import json
from importlib import metadata
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from coverengine import stepcache
from coverengine.params import EffectiveParams

FORMAT = 1  # the fingerprint's own format: a new one is a new fingerprint
INPUTS = ("panels.npz", "panels.json", "model.glb", "hull.json", "balloons.glb", "cover.json")
OUTPUTS = ("drape.json", "drape.glb", "drape.bin", "drape.png")  # at least these
# the solver and what decides its input: the drape's modules, the rain on it, the flat pieces
CODE = ("drape.py", "drape_style3d.py", "drape_gpu.py", "rain.py", "flatten/solve.py")
LIBS = ("newton", "warp-lang")
# read while it runs but not what the fabric does: the AI's second opinion, the spend guard,
# the server's limits; the route (GPU or this server) is the same solver, only faster
NOT_COUNTED = ("ai.", "spend.", "limits.", "drape.gpu", "drape.auto")


def counted(key: str) -> bool:
    return not key.startswith(NOT_COUNTED)


def code_hash() -> str:
    root = Path(__file__).resolve().parent
    h = hashlib.sha256()
    for name in CODE:
        p = root / name
        h.update(name.encode())
        h.update(p.read_bytes() if p.is_file() else b"<gone>")
    for lib in LIBS:
        try:
            h.update(f"{lib}={metadata.version(lib)}".encode())
        except metadata.PackageNotFoundError:
            h.update(f"{lib}=<none>".encode())
    return h.hexdigest()


def colliders_hash(meshes: list[trimesh.Trimesh]) -> str:
    h = hashlib.sha256()
    for m in meshes:
        h.update(np.ascontiguousarray(m.vertices, np.float64).tobytes())
        h.update(np.ascontiguousarray(m.faces, np.int64).tobytes())
    return h.hexdigest()


def inputs(model_dir: Path, meshes: list[trimesh.Trimesh]) -> dict[str, Any]:
    """What went in apart from the parameters: files, colliders, code."""
    return {
        "format": FORMAT,
        "files": {name: stepcache._file_hash(model_dir / name) for name in INPUTS},
        "colliders": colliders_hash(meshes),
        "code": code_hash(),
    }


def _value(params: EffectiveParams, key: str) -> Any:
    try:
        return params.peek(key)
    except KeyError:
        return "<gone>"


def stamp(
    model_dir: Path,
    before: dict[str, Any],
    params: EffectiveParams,
    read: set[str],
    written: set[str],
) -> None:
    """Into drape.json after a run that ended well: the inputs as they were at its start, the
    parameters it read with their values, and the files it wrote."""
    path = model_dir / "drape.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    doc["fingerprint"] = {
        **before,
        "params": {k: _value(params, k) for k in sorted(read) if counted(k)},
    }
    doc["outputs"] = sorted(set(written) | set(OUTPUTS))
    path.write_text(json.dumps(doc) + "\n", encoding="utf-8")


def missing(model_dir: Path, doc: dict[str, Any]) -> list[str]:
    names = set(OUTPUTS) | set(doc.get("outputs") or ())
    return sorted(
        n for n in names if not (model_dir / n).is_file() or (model_dir / n).stat().st_size == 0
    )


def why_not(
    model_dir: Path, params: EffectiveParams, now: dict[str, Any]
) -> tuple[str | None, dict[str, Any]]:
    """(None, drape.json) when the last drape can be reused; else (the reason, {})."""
    path = model_dir / "drape.json"
    if not path.is_file():
        return "no drape yet", {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return "drape.json unreadable", {}
    fp = doc.get("fingerprint")
    if not isinstance(fp, dict):
        return "no fingerprint (a drape from before ADR-162)", {}
    gone = missing(model_dir, doc)
    if gone:
        return f"missing: {', '.join(gone)}", {}
    for part in ("format", "code", "colliders"):
        if fp.get(part) != now.get(part):
            return f"{part} changed", {}
    old_files, new_files = fp.get("files") or {}, now.get("files") or {}
    changed = sorted(
        k for k in set(old_files) | set(new_files) if old_files.get(k) != new_files.get(k)
    )
    if changed:
        return f"changed: {', '.join(changed)}", {}
    diff = sorted(k for k, v in (fp.get("params") or {}).items() if _value(params, k) != v)
    if diff:
        return f"parameters changed: {', '.join(diff)}", {}
    return None, doc
