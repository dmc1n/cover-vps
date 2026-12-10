"""The catalogue (M7): each model's family, status, tags and notes (in its `cover.json`), its
pattern revisions, and comparing two pattern sets.

- Family: names a preset `config/presets/<family>.yaml` (parameter layer 2), so a change to a
  family applies to every model of it that does not set the value itself.
- Status: draft (being worked on), checked (patterns looked over), production (cut from).
- No cover (`"no_cover": true`, optional `"no_cover_reason"` text, at the top of cover.json): a
  model we keep but make no cover for (Rens, 9 Oct 2026, question 12). Never offered in the
  shops (not as an existing or similar cover either) and never on the Desk; `no_cover()` and
  `is_no_cover()` are the one place that reads it.
- Revisions: every export keeps its pattern.json, finished.json, cut.dxf and the model's
  cover.json and seams.json in `revisions/<n>/`, listed in `revisions/index.json`.
"""

from __future__ import annotations

import json
import shutil
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from coverengine.atomic import write_json
from coverengine.errors import CoverError
from coverengine.params.registry import list_families, read_cover_definition

STATUSES = ("draft", "checked", "production")
REVISIONS = "revisions"
KEPT = ("pattern.json", "finished.json", "cut.dxf", "cover.json", "seams.json")
NO_COVER = "no_cover"
NO_COVER_REASON = "no_cover_reason"
INFO_FIELDS = ("family", "category", "status", "tags", "notes", NO_COVER, NO_COVER_REASON)


def is_no_cover(cover: Mapping[str, Any] | None) -> bool:
    """Whether an already read cover.json marks its model as needing no cover."""
    return bool(cover) and (cover or {}).get(NO_COVER) is True


def no_cover(model_dir: Path) -> bool:
    """Whether the model needs no cover (`"no_cover": true` in its cover.json): kept in the
    studio, never offered in the shops nor listed on the Desk. A missing or unreadable
    cover.json is an ordinary model."""
    try:
        return is_no_cover(read_cover_definition(model_dir))
    except (OSError, ValueError, CoverError):
        return False


def info(model_dir: Path) -> dict[str, Any]:
    cover = read_cover_definition(model_dir)
    none = is_no_cover(cover)
    return {
        "family": cover.get("family"),
        "category": cover.get("category"),
        "status": cover.get("status", "draft"),
        "tags": list(cover.get("tags", [])),
        "notes": cover.get("notes", ""),
        "no_cover": none,
        "no_cover_reason": str(cover.get(NO_COVER_REASON) or "") if none else "",
    }


def set_info(model_dir: Path, changes: dict[str, Any]) -> dict[str, Any]:
    """Change family, category, status, tags, notes or the no-cover mark in the model's
    cover.json (everything else kept). `no_cover` false removes the mark and its reason; a
    reason is only kept next to the mark."""
    unknown = set(changes) - set(INFO_FIELDS)
    if unknown:
        raise CoverError(f"unknown field(s): {', '.join(sorted(unknown))}")
    changes = dict(changes)
    if NO_COVER in changes:
        if changes[NO_COVER] is None:
            del changes[NO_COVER]
        elif not isinstance(changes[NO_COVER], bool):
            raise CoverError("no_cover must be true or false")
        elif not changes[NO_COVER]:
            changes[NO_COVER] = None  # removed below, with its reason
            changes[NO_COVER_REASON] = None
    if changes.get(NO_COVER_REASON) is not None:
        changes[NO_COVER_REASON] = str(changes[NO_COVER_REASON]).strip()
    if "status" in changes and changes["status"] not in STATUSES:
        raise CoverError(f"status must be one of {', '.join(STATUSES)}")
    family = changes.get("family")
    if family and family not in list_families():
        raise CoverError(f"no family {family!r}; known: {', '.join(list_families()) or 'none yet'}")
    if changes.get("category"):
        from coverengine.category import NAMES

        if changes["category"] not in NAMES:
            raise CoverError(f"no category {changes['category']!r}; known: {', '.join(NAMES)}")
    if "tags" in changes:
        changes["tags"] = sorted({str(t).strip() for t in changes["tags"] if str(t).strip()})
    path = model_dir / "cover.json"
    doc = read_cover_definition(model_dir) or {"format_version": 1, "model_id": model_dir.name}
    for key, value in changes.items():
        if value in (None, "", []) and key != "status":
            doc.pop(key, None)
        else:
            doc[key] = value
    if not is_no_cover(doc):
        doc.pop(NO_COVER_REASON, None)
    write_json(path, doc)  # never half written; the API holds the cover's lock (review M1)
    return info(model_dir)


def revisions(model_dir: Path) -> list[dict[str, Any]]:
    index = model_dir / REVISIONS / "index.json"
    if not index.is_file():
        return []
    data: list[dict[str, Any]] = json.loads(index.read_text(encoding="utf-8"))
    return data


def save_revision(
    model_dir: Path, trial: dict[str, Any], only_if_changed: bool = False
) -> dict[str, Any]:
    """Keep this export as the next revision. `only_if_changed`: not when the cutting file is
    the same as the latest revision's (ADR-080): then that revision is returned, marked
    "unchanged"."""
    pattern = model_dir / "pattern.json"
    if not pattern.is_file():
        raise CoverError(f"no pattern.json in {model_dir}")
    listed = revisions(model_dir)
    if only_if_changed and listed and (model_dir / "cut.dxf").is_file():
        last = model_dir / REVISIONS / f"{listed[-1]['number']:03d}" / "cut.dxf"
        if last.is_file() and last.read_bytes() == (model_dir / "cut.dxf").read_bytes():
            return {**listed[-1], "unchanged": True}
    number = (listed[-1]["number"] + 1) if listed else 1
    folder = model_dir / REVISIONS / f"{number:03d}"
    folder.mkdir(parents=True, exist_ok=True)
    for name in KEPT:
        if (model_dir / name).is_file():
            shutil.copyfile(model_dir / name, folder / name)
    doc = json.loads(pattern.read_text(encoding="utf-8"))
    finished_path = model_dir / "finished.json"
    finished = (
        json.loads(finished_path.read_text(encoding="utf-8")) if finished_path.is_file() else {}
    )
    entry = {
        "number": number,
        "time": round(time.time()),
        "parameter_hash": doc["parameter_hash"],
        "trial": sorted(trial),
        "status": info(model_dir)["status"],
        "panels": doc["summary"]["panels"],
        "max_stretch_pct": doc["summary"]["max_stretch_pct"],
        "roll_length_mm": (finished.get("sheet") or {}).get("roll_length_mm"),
        "warnings": len(doc.get("warnings", [])) + len(finished.get("warnings", [])),
    }
    listed.append(entry)
    (model_dir / REVISIONS / "index.json").write_text(
        json.dumps(listed, indent=2) + "\n", encoding="utf-8"
    )
    return entry


def revision_file(model_dir: Path, number: int, name: str) -> Path:
    if name not in KEPT:
        raise CoverError(f"a revision keeps only {', '.join(KEPT)}")
    return model_dir / REVISIONS / f"{number:03d}" / name


def _flat(tree: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in tree.items():
        if isinstance(v, dict):
            out.update(_flat(v, f"{prefix}{k}."))
        else:
            out[f"{prefix}{k}"] = v
    return out


def compare(a: dict[str, Any], b: dict[str, Any], threshold_mm: float = 1.0) -> dict[str, Any]:
    """What changed between two PatternSets: panels whose flat size moved more than the
    threshold (or that are new or gone), and the settings that differ."""
    pa = {p["name"]: p for p in a["panels"]}
    pb = {p["name"]: p for p in b["panels"]}
    panels = []
    for name in sorted(set(pa) | set(pb)):
        if name not in pa or name not in pb:
            panels.append({"name": name, "change": "new" if name in pb else "gone"})
            continue
        da = (pa[name]["flat_width_mm"], pa[name]["flat_length_mm"])
        db = (pb[name]["flat_width_mm"], pb[name]["flat_length_mm"])
        if max(abs(x - y) for x, y in zip(da, db, strict=True)) > threshold_mm:
            panels.append({"name": name, "change": "size", "before_mm": da, "after_mm": db})
    fa, fb = _flat(a.get("parameters", {})), _flat(b.get("parameters", {}))
    settings = [
        {"key": k, "before": fa.get(k), "after": fb.get(k)}
        for k in sorted(set(fa) | set(fb))
        if fa.get(k) != fb.get(k)
    ]
    return {"panels": panels, "settings": settings}


def compare_files(a: Path, b: Path, threshold_mm: float = 1.0) -> dict[str, Any] | None:
    if not a.is_file() or not b.is_file():
        return None
    return compare(
        json.loads(a.read_text(encoding="utf-8")),
        json.loads(b.read_text(encoding="utf-8")),
        threshold_mm,
    )


# A cover is "ready" when every piece is within the stretch limit, every edge is a smooth line
# and no seam's two sides differ by more than the fit tolerance (tolerance.cover_mm); otherwise
# "check" with the reasons.


def vent_problems(
    model_dir: Path, panels: list[dict[str, Any]], finished: dict[str, Any]
) -> tuple[list[str], list[str]]:
    """finished.json's air vent warnings as (problems, notes) (ADR-155): a piece too short for
    a vent whose side still has one is a note (`finish.vent_warnings_split`). The way pieces
    face is read from panels.npz only when a piece is not named by its side (a drawing
    cover's skirt-3); a piece neither named by its side nor with a known facing is a side
    of its own; when reading fails, every warning stays a problem."""
    from coverengine.finish.finish import SHORT_PIECE, SIDE_NAME, vent_warnings_split

    warnings = [w for w in finished.get("warnings", []) if "air vent" in w]
    if not any(SHORT_PIECE.match(w) for w in warnings):
        return warnings, []
    vented = {p["name"] for p in finished.get("pieces", []) if p.get("openings_mm")}
    facing: dict[str, tuple[float, float]] = {}
    short = [m.group(1) for w in warnings if (m := SHORT_PIECE.match(w))]
    if not all(SIDE_NAME.match(n) for n in short):
        try:
            from coverengine.finish.finish import vent_walls
            from coverengine.params.registry import Registry, resolve_model

            params = resolve_model(model_dir, {}, Registry.load(None), None)
            facing = vent_walls(model_dir, params).facing
        except (CoverError, OSError, KeyError, ValueError):
            return warnings, []
    return vent_warnings_split(warnings, panels, vented, facing)


def grade(model_dir: Path) -> dict[str, Any]:
    """How far a model's cover is: ready, check (with reasons) or failed (with the step)."""
    out: dict[str, Any] = {"id": model_dir.name, **info(model_dir)}
    steps = ["model.json", "hull.json", "panels.json", "pattern.json", "finished.json"]
    missing = [s for s in steps if not (model_dir / s).is_file()]
    if missing:
        out.update(grade="failed", reasons=[f"no {missing[0]}"])
        return out
    pattern = json.loads((model_dir / "pattern.json").read_text(encoding="utf-8"))
    finished = json.loads((model_dir / "finished.json").read_text(encoding="utf-8"))
    limit = float(pattern["parameters"]["fabric"]["max_allowed_stretch_pct"])
    wiggle_limit = float(pattern["parameters"]["seams"]["max_wiggle_mm"])
    ease_limit = float(pattern["parameters"]["tolerance"]["cover_mm"])
    panels = pattern["panels"]
    stretch = max(p["stretch"]["quantile_pct"] for p in panels)
    ease = max((e.get("ease_mm", 0.0) for p in panels for e in p["edges"]), default=0.0)
    wiggle = max((e.get("wiggle_mm", 0.0) for p in panels for e in p["edges"]), default=0.0)
    reasons = []
    if stretch > limit:
        worst = max(panels, key=lambda p: p["stretch"]["quantile_pct"])
        reasons.append(f"{worst['name']} stretches {stretch:.1f} %")
    if wiggle > wiggle_limit:
        reasons.append(f"an edge zig-zags {wiggle:.1f} mm")
    if ease > ease_limit:
        reasons.append(f"a seam's sides differ by {ease:.0f} mm")
    vents, notes = vent_problems(model_dir, panels, finished)
    if vents:
        reasons.append(f"{len(vents)} air vent(s) do not fit")
    if not all(p["fits_roll"] for p in panels):
        reasons.append("a piece is wider than the roll")
    size = json.loads((model_dir / "model.json").read_text(encoding="utf-8")).get("size_mm")
    out.update(
        grade="ready" if not reasons else "check",
        reasons=reasons,
        vent_notes=notes,
        panels=len(panels),
        max_stretch_pct=round(stretch, 2),
        max_ease_mm=round(ease, 1),
        max_wiggle_mm=round(wiggle, 1),
        roll_length_mm=(finished.get("sheet") or {}).get("roll_length_mm"),
        size_mm=size,
        proposals=len(pattern.get("proposals", [])),
    )
    return out
