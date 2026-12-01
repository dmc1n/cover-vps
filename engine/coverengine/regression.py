"""Every Desk-approved cover is a regression reference (ADR-161).

When the Desk approves a cover, a compact snapshot of what was approved is kept in
`<data>/regression/<model>.json`: the engine and parameter hashes, the approved cut fingerprint,
the pieces (name, quantity, size, area, edge lengths by kind, openings), the seams' lengths, the
vents and the roll length. Not the geometry: the numbers a person checks on the cover.

`scripts/regression_check.py` re-runs the pipeline on a staging copy of approved covers with the
current engine and compares the result with the snapshot, piece by piece, within the tolerances
`regression.*` of config/defaults.yaml. A change outside them is an unexplained change until a
person accepts it (`--accept MODEL`, with who and why), which rewrites the snapshot with a note.

The snapshot is outside the public repository (the data folder): the covers are the company's.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from coverengine.params import EffectiveParams

FORMAT = 1
REGRESSION_DIR = "regression"
FINISHED_JSON = "finished.json"
EXPORT_STEP = Path("steps") / "export.json"
ROUND = 2  # decimals kept in a snapshot (0.01 mm): numbers, not noise


def snapshot_path(data_dir: Path, model_id: str) -> Path:
    return data_dir / REGRESSION_DIR / f"{model_id}.json"


def _r(x: Any) -> float:
    return round(float(x), ROUND)


def _bbox_centre(points: list[list[float]]) -> tuple[list[float], list[float]]:
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    centre = [_r((min(xs) + max(xs)) / 2), _r((min(ys) + max(ys)) / 2)]
    return centre, [_r(max(xs) - min(xs)), _r(max(ys) - min(ys))]


def _piece(pc: Mapping[str, Any]) -> dict[str, Any]:
    edges: dict[str, list[float]] = {}
    for e in pc.get("edges") or []:
        edges.setdefault(str(e.get("kind", "?")), []).append(_r(e.get("length_mm", 0.0)))
    openings = []
    for o in pc.get("openings_mm") or []:
        if o:
            centre, size = _bbox_centre(o)
            openings.append({"centre_mm": centre, "size_mm": size})
    openings.sort(key=lambda o: (o["centre_mm"][0], o["centre_mm"][1]))
    return {
        "id": pc.get("id"),
        "name": pc.get("name"),
        "quantity": int(pc.get("quantity", 1)),
        "size_mm": [_r(v) for v in pc.get("size_mm") or (0.0, 0.0)],
        "area_m2": round(float(pc.get("area_m2", 0.0)), 4),  # param-ok: decimals of m²
        "edges": {k: sorted(v) for k, v in sorted(edges.items())},
        "openings": openings,
    }


def summarise(finished: Mapping[str, Any]) -> dict[str, Any]:
    """The numbers of a finished.json a regression compares (no outlines)."""
    pieces = [_piece(pc) for pc in finished.get("pieces") or []]
    seams: dict[str, list[float]] = {}
    for pc in finished.get("pieces") or []:
        for e in pc.get("edges") or []:
            if e.get("kind") == "seam" and e.get("seam"):
                seams.setdefault(str(e["seam"]), []).append(_r(e.get("length_mm", 0.0)))
    vents = sum(len(p["openings"]) * p["quantity"] for p in pieces)
    sheet = finished.get("sheet") or {}
    return {
        "engine_version": finished.get("engine_version"),
        "parameter_hash": finished.get("parameter_hash"),
        "pattern_parameter_hash": finished.get("pattern_parameter_hash"),
        "construction": finished.get("construction"),
        "piece_count": sum(p["quantity"] for p in pieces),
        "pieces": pieces,
        "seams": {k: sorted(v) for k, v in sorted(seams.items())},
        "vents": vents,
        "roll_length_mm": _r(sheet.get("roll_length_mm", 0.0)),
    }


def _read_json(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def build(model_dir: Path, approved: Mapping[str, Any]) -> dict[str, Any]:
    """The snapshot of one approved cover from its finished.json (and the export step's
    parameters and engine hash, steps/export.json, when there)."""
    finished = _read_json(model_dir / FINISHED_JSON)
    if not finished.get("pieces"):
        raise ValueError(f"{model_dir.name}: no finished.json with pieces")
    step = _read_json(model_dir / EXPORT_STEP)
    return {
        "format": FORMAT,
        "model_id": model_dir.name,
        "approved": {k: approved.get(k) for k in ("by", "time", "cut", "revision")},
        "engine_hash": step.get("engine"),
        "params": step.get("params") or {},
        "made": round(time.time()),
        **summarise(finished),
    }


def write(path: Path, snap: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snap, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)  # never half written


def read(path: Path) -> dict[str, Any] | None:
    doc = _read_json(path)
    return doc or None


def needs_refresh(existing: Mapping[str, Any] | None, approved: Mapping[str, Any]) -> bool:
    """A snapshot is (re)written for a new approval only: an accepted snapshot of the same
    approval stays as a person accepted it."""
    if not existing:
        return True
    return (existing.get("approved") or {}).get("cut") != approved.get("cut")


def record_approval(model_dir: Path, data_dir: Path, approved: Mapping[str, Any]) -> Path | None:
    """After a Desk approval (coverapi.desk): the cover's snapshot, when it is a new approval."""
    path = snapshot_path(data_dir, model_dir.name)
    if not needs_refresh(read(path), approved):
        return None
    write(path, build(model_dir, approved))
    return path


# ---- comparing ------------------------------------------------------------------------------


def tolerances(params: EffectiveParams) -> dict[str, float]:
    keys = ("size_mm", "edge_mm", "seam_mm", "area_m2", "vent_mm", "roll_mm")
    return {k: float(params[f"regression.{k}"]) for k in keys}  # type: ignore[arg-type]


def _worst(a: list[float], b: list[float]) -> float:
    return max((abs(x - y) for x, y in zip(a, b, strict=True)), default=0.0)


def _dist(a: list[float], b: list[float]) -> float:
    return math.dist(a, b)


def compare(
    old: Mapping[str, Any], new: Mapping[str, Any], tol: Mapping[str, float]
) -> dict[str, Any]:
    """What moved between the snapshot (old) and the current engine's result (new): a list of
    changes outside the tolerances, each {kind, piece?, text}, and the settings that differ
    (information: the reason, often)."""
    changes: list[dict[str, Any]] = []

    def add(kind: str, text: str, piece: str | None = None) -> None:
        changes.append({"kind": kind, "text": text, **({"piece": piece} if piece else {})})

    po = {p["name"]: p for p in old.get("pieces", [])}
    pn = {p["name"]: p for p in new.get("pieces", [])}
    for name in sorted(set(po) - set(pn)):
        add("pieces", f"piece {name} is gone", name)
    for name in sorted(set(pn) - set(po)):
        add("pieces", f"piece {name} is new", name)
    for name in sorted(set(po) & set(pn)):
        a, b = po[name], pn[name]
        if a["quantity"] != b["quantity"]:
            add("quantity", f"{name}: x{a['quantity']} -> x{b['quantity']}", name)
        sa, sb = a["size_mm"], b["size_mm"]
        if len(sa) != len(sb) or _worst(sa, sb) > tol["size_mm"]:
            add("size", f"{name}: {sa[0]:.0f} x {sa[1]:.0f} -> {sb[0]:.0f} x {sb[1]:.0f} mm", name)
        if abs(a["area_m2"] - b["area_m2"]) > tol["area_m2"]:
            add("area", f"{name}: {a['area_m2']:.3f} -> {b['area_m2']:.3f} m2", name)
        for kind in sorted(set(a["edges"]) | set(b["edges"])):
            ea, eb = a["edges"].get(kind, []), b["edges"].get(kind, [])
            if len(ea) != len(eb):
                add("edges", f"{name}: {len(ea)} -> {len(eb)} {kind} edge(s)", name)
            elif (w := _worst(ea, eb)) > tol["edge_mm"]:
                add("edges", f"{name}: a {kind} edge {w:.1f} mm longer or shorter", name)
        oa, ob = a["openings"], b["openings"]
        if len(oa) != len(ob):
            add("vents", f"{name}: {len(oa)} -> {len(ob)} opening(s)", name)
        else:
            moved = [_dist(x["centre_mm"], y["centre_mm"]) for x, y in zip(oa, ob, strict=True)]
            sizes = [_worst(x["size_mm"], y["size_mm"]) for x, y in zip(oa, ob, strict=True)]
            if moved and max(moved) > tol["vent_mm"]:
                add("vents", f"{name}: an opening moved {max(moved):.0f} mm", name)
            if sizes and max(sizes) > tol["size_mm"]:
                add("vents", f"{name}: an opening's size changed {max(sizes):.0f} mm", name)
    so, sn = old.get("seams", {}), new.get("seams", {})
    gone, new_seams = sorted(set(so) - set(sn)), sorted(set(sn) - set(so))
    if gone or new_seams:
        add("seams", f"seams gone {gone or '-'}, new {new_seams or '-'}")
    for sid in sorted(set(so) & set(sn)):
        if len(so[sid]) != len(sn[sid]):
            add("seams", f"seam {sid}: {len(so[sid])} -> {len(sn[sid])} side(s)")
        elif (w := _worst(so[sid], sn[sid])) > tol["seam_mm"]:
            add("seams", f"seam {sid}: {w:.1f} mm longer or shorter")
    if old.get("vents") != new.get("vents"):
        add("vents", f"vents {old.get('vents')} -> {new.get('vents')}")
    if old.get("piece_count") != new.get("piece_count"):
        add("pieces", f"pieces {old.get('piece_count')} -> {new.get('piece_count')}")
    ro, rn = float(old.get("roll_length_mm", 0.0)), float(new.get("roll_length_mm", 0.0))
    if abs(ro - rn) > tol["roll_mm"]:
        add("roll", f"roll {ro / 1000:.2f} -> {rn / 1000:.2f} m")
    if old.get("construction") != new.get("construction"):
        add("construction", f"construction {old.get('construction')} -> {new.get('construction')}")
    pa, pb = old.get("params") or {}, new.get("params") or {}
    settings = [
        {"key": k, "before": pa[k], "after": pb[k]}
        for k in sorted(set(pa) & set(pb))
        if pa[k] != pb[k]
    ]
    # keys only one side's step read (a parameter added or retired since): names only
    other = sorted(set(pa) ^ set(pb))
    return {"changes": changes, "settings": settings, "other_settings": other}


def accept(
    path: Path, new: Mapping[str, Any], by: str, why: str, when: float | None = None
) -> dict[str, Any]:
    """A person accepts the current engine's result as the cover's reference: the snapshot is
    rewritten with the new numbers, keeping the approval it belongs to and a note (who, why)."""
    if not by.strip() or not why.strip():
        raise ValueError("say who accepts the change and why")
    old = read(path) or {}
    notes = list(old.get("accepted") or [])
    notes.append(
        {
            "by": by.strip(),
            "why": why.strip(),
            "time": round(when if when is not None else time.time()),
            "engine_hash": new.get("engine_hash"),
            "parameter_hash": new.get("parameter_hash"),
        }
    )
    snap = {
        **new,
        "format": FORMAT,
        "model_id": old.get("model_id") or new.get("model_id"),
        "approved": old.get("approved") or new.get("approved"),
        "accepted": notes,
    }
    write(path, snap)
    return snap
