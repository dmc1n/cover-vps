"""A cover's open sides (zip sets, ADR-169): the side walls that become removable panels,
zipped in, so the cover can be zipped to another one by a double zipper.

- GET /api/models/{model_id}/open-sides   the pieces that may open (walls with their hem at the
                                          bottom), why the others may not, the current choice
                                          and the openings of the last export; per piece its
                                          zipper run (`zip_mm`) and its place in the page's
                                          picture (`plan`: the cover from above, its walls laid
                                          open round it, `connect.picture`; null without
                                          panels.npz)
- PUT /api/models/{model_id}/open-sides   {sides: [...], group: "", run: true}: writes
                                          `features.connect_sides` and `features.connect_group`
                                          to cover.json and exports again (a job) when the
                                          sides changed; the group alone exports nothing
- GET /api/zip-groups                     every zip-set group a cover uses (cover.json only,
                                          cheap), with how many covers, for the dropdowns
- PUT /api/models/{model_id}/zip-group    {group: "aspen" | ""}: the group alone, from the Desk
                                          card or the cover page (Rens, 4 Dec 2026)

Writing needs the edit right (editors and admins; a Desk approver is one of them, ADR-164);
viewers are refused, and the workshop role's allow-list does not name these routes
(coverapi/security.py). An open side changes the cut, so a Desk-approved cover goes back to
waiting like any cut change (its fingerprint, ADR-120). The group does not: it lives in
cover.json alone and is read live where covers are matched (`connect.group_of`), never baked
into finished.json or cut.dxf, so a group set at the Desk keeps the approval. The Desk's history
notes who set it.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

GROUP_CHARS = 40  # param-ok: a name's length, the field's limit
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class OpenSidesIn(BaseModel):
    sides: list[str] = Field(default_factory=list, max_length=12)
    group: str | None = Field(default=None, max_length=40)
    run: bool = True  # export again now (a job), when the sides changed


class GroupIn(BaseModel):
    group: str = Field(default="", max_length=GROUP_CHARS)


def group_slug(raw: str) -> str:
    """A group as typed made a lower-case slug ("Aspen Lounge" -> "aspen-lounge"); "" for
    none. A 400 when nothing of a name is left."""
    s = re.sub(r"[\s_]+", "-", raw.strip().lower()).strip("-")
    if s and not _SLUG.match(s):
        raise HTTPException(400, f"a group is letters, digits and dashes: {raw!r}")
    return s[:GROUP_CHARS]


def _features(doc: dict[str, Any]) -> dict[str, Any]:
    feats = (doc.get("parameters") or {}).get("features") or {}
    return feats if isinstance(feats, dict) else {}


def zip_info(d: Path) -> dict[str, Any] | None:
    """A cover's open sides and zip-set group as its cover.json has them (for the Desk card);
    None when it has no open sides."""
    feats = _features(_read(d / "cover.json"))
    sides = [s.strip() for s in str(feats.get("connect_sides") or "").split(",") if s.strip()]
    if not sides:
        return None
    return {"sides": list(dict.fromkeys(sides)), "group": str(feats.get("connect_group") or "")}


def groups_in(models: Path) -> list[dict[str, Any]]:
    """Every zip-set group some cover's cover.json names, with how many covers."""
    count: dict[str, int] = {}
    if models.is_dir():
        for f in models.glob("*/cover.json"):
            g = str(_features(_read(f)).get("connect_group") or "").strip().lower()
            if g:
                count[g] = count.get(g, 0) + 1
    return [{"name": g, "covers": n} for g, n in sorted(count.items())]


def _write_cover(path: Path, doc: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def set_group(d: Path, group: str, who: str) -> str:
    """Write the group alone into cover.json (nothing else is touched: no export, cut.dxf and
    its Desk approval stay) and note it in the Desk's history when the cover is at the Desk.
    Returns the group it had."""
    from coverapi import desk

    path = d / "cover.json"
    doc = _read(path) or {"format_version": 1, "model_id": d.name}
    params = doc.setdefault("parameters", {})
    feats = params.setdefault("features", {})
    was = str(feats.get("connect_group") or "")
    if group == was:
        if not feats:
            params.pop("features")
        return was
    if group:
        feats["connect_group"] = group
    else:
        feats.pop("connect_group", None)
    if not feats:
        params.pop("features")
    _write_cover(path, doc)
    if (d / "desk.json").is_file():
        with desk._lock:
            st = desk.state(d)
            st["history"].append({"action": "zip set group", "by": who, "time": time.time(),
                                  "text": f"{group or 'none'} (was {was or 'none'})"})  # fmt: skip
            desk._write(d / "desk.json", st)
    return was


def _read(path: Path) -> dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, ValueError):
        doc = {}
    return doc if isinstance(doc, dict) else {}


_PICTURES: dict[tuple[str, ...], dict[str, Any]] = {}


def _picture(d: Path, ps: list[dict[str, Any]], params: Any) -> dict[str, Any]:
    """`connect.picture`, kept while the 3D pieces and the pattern stay the same."""
    from coverengine import connect

    stamps = []
    for name in ("panels.npz", "panels.json", "pattern.json"):
        try:
            stamps.append(str((d / name).stat().st_mtime_ns))
        except OSError:
            stamps.append("-")
    key = (str(d), *stamps, str(params["features.vent_above_hem_mm"]))
    if key not in _PICTURES:
        try:
            pic = connect.picture(d, ps, params)
        except (OSError, ValueError, KeyError, IndexError):
            pic = {}  # a damaged panels.npz: the list alone
        if len(_PICTURES) > 64:  # param-ok: a few covers' pictures in memory
            _PICTURES.clear()
        _PICTURES[key] = pic
    return _PICTURES[key]


def _run_mm(p: dict[str, Any]) -> float:
    """A wall's zipper run when it opens: its edges other than the hem."""
    return round(sum(float(e.get("length_2d_mm") or 0.0) for e in p.get("edges") or []
                     if e.get("kind") != "hem"), 1)  # fmt: skip


def install(app: FastAPI, store: Any, jobs: Any) -> None:
    from coverengine import connect
    from coverengine.params.registry import resolve_model

    from coverapi.jobs import JobSpec
    from coverapi.security import require

    def folder(model_id: str) -> Path:
        try:
            d = Path(store.model_dir(model_id))
        except KeyError:
            raise HTTPException(404, f"no model {model_id!r}") from None
        if not d.is_dir():
            raise HTTPException(404, f"no model {model_id!r}")
        return d

    def panels(d: Path) -> list[dict[str, Any]]:
        doc = _read(d / "pattern.json")
        if not doc.get("panels"):
            raise HTTPException(409, "flatten the cover first: its pieces are not known yet")
        return list(doc["panels"])

    @app.get("/api/models/{model_id}/open-sides")
    def get_open_sides(model_id: str, request: Request) -> dict[str, Any]:
        user = require(request, "view")
        d = folder(model_id)
        params = resolve_model(d)
        ps = panels(d)
        fin = _read(d / "finished.json")
        pic = _picture(d, ps, params)
        return {
            "sides": connect.open_names(params),
            "group": str(params["features.connect_group"] or ""),
            "zipper": str(params["connect.zipper"]),
            "pieces": [
                {
                    "name": p["name"],
                    "id": p["id"],
                    "why_not": connect.why_not(p, ps, params),
                    "zip_mm": _run_mm(p),
                    "plan": pic.get(p["name"]),
                }
                for p in ps
            ],  # fmt: skip
            "openings": [
                {k: o.get(k) for k in ("piece", "length_mm", "hem_mm", "corners_mm")}
                for o in fin.get("openings") or []
            ],  # fmt: skip
            "can_edit": user.may("edit"),
        }

    @app.get("/api/zip-groups")
    def zip_groups(request: Request) -> dict[str, Any]:
        user = require(request, "view")
        return {"groups": groups_in(Path(store.models)), "can_set": user.may("edit")}

    @app.put("/api/models/{model_id}/zip-group")
    def put_zip_group(model_id: str, body: GroupIn, request: Request) -> dict[str, Any]:
        user = require(request, "edit")
        d = folder(model_id)
        group = group_slug(body.group)
        was = set_group(d, group, user.name or user.username)
        return {"model_id": model_id, "group": group, "was": was}

    @app.put("/api/models/{model_id}/open-sides")
    def put_open_sides(model_id: str, body: OpenSidesIn, request: Request) -> dict[str, Any]:
        user = require(request, "edit")
        d = folder(model_id)
        params = resolve_model(d)
        ps = panels(d)
        by_name = {p["name"]: p for p in ps}
        sides = list(dict.fromkeys(s.strip() for s in body.sides if s.strip()))
        for s in sides:
            why = connect.why_not(by_name.get(s), ps, params)
            if why:
                raise HTTPException(400, f"{s} cannot open: {why}")
        group = None if body.group is None else group_slug(body.group)
        # the group alone changes no file but cover.json: no export, an approval stays
        sides_changed = sorted(sides) != sorted(connect.open_names(params))
        if group is not None:
            set_group(d, group, user.name or user.username)
        if sides_changed:
            path = d / "cover.json"
            doc = _read(path) or {"format_version": 1, "model_id": model_id}
            feats = doc.setdefault("parameters", {}).setdefault("features", {})
            if sides:
                feats["connect_sides"] = ",".join(sides)
            else:
                feats.pop("connect_sides", None)
            if not feats:
                doc["parameters"].pop("features")
            _write_cover(path, doc)
        job = jobs.submit(JobSpec(model_id, ["export"], {})) if body.run and sides_changed else None
        feats = _features(_read(d / "cover.json"))
        return {"model_id": model_id, "sides": sides,
                "group": str(feats.get("connect_group") or ""), "job": job,
                "exported": job is not None}  # fmt: skip
