"""A cover's open sides (zip sets, ADR-169): the side walls that become removable panels,
zipped in, so the cover can be zipped to another one by a double zipper.

The Desk card is where they are chosen (Desk-first, 7 Dec 2026): GET /api/desk/<id> carries
`zip_available` (`zip_available` below) so a cover without open sides still offers its walls;
the cover page shows them read-only.

- GET /api/models/{model_id}/open-sides   the pieces that may open (walls with their hem at the
                                          bottom), why the others may not, the current choice
                                          and the openings of the last export; per piece its
                                          zipper run (`zip_mm`) and its place in the page's
                                          picture (`plan`: the cover from above, its walls laid
                                          open round it, `connect.picture`; null without
                                          panels.npz)
- PUT /api/models/{model_id}/open-sides   {sides: [...], groups: [...] | group: "", run: true}:
                                          writes `features.connect_sides` and the zip-set groups
                                          to cover.json and exports again (a job) when the
                                          sides changed; the groups alone export nothing;
                                          groups and group together are a 400
- GET /api/zip-groups                     every zip-set group a cover uses (cover.json only,
                                          cheap; canonical and legacy covers alike), with how
                                          many covers, for the pickers
- PUT /api/models/{model_id}/zip-groups   {groups: ["aspen", "kota"]}: the whole list, replacing
                                          it ([] clears), from the Desk card or the cover page
- PUT /api/models/{model_id}/zip-group    deprecated: {group: "aspen" | ""}, one group replacing
                                          the list; refused (409) on a cover with more than one,
                                          so an old client never collapses a list silently

A cover's zip-set groups (multi-family, 7 Dec 2026; docs/plans/zip-sets.md) are cover.json's
top-level `zip_groups`, an ordered list of slugs (at most `connect.GROUPS_MAX`). A cover.json
from before has the legacy scalar `parameters.features.connect_group`, still read when there is
no `zip_groups` key (`connect.groups_in_doc`); the list wins even when empty. Nothing is
migrated eagerly: a group save writes `zip_groups` and drops the scalar in the same write.
Responses carry `groups` and, for old clients, `group` (the first, "" for none).

Writing needs the edit right (editors and admins; a Desk approver is one of them, ADR-164);
viewers are refused, and the workshop role's allow-list does not name these routes
(coverapi/security.py). An open side changes the cut, so a Desk-approved cover goes back to
waiting like any cut change (its fingerprint, ADR-120). The group does not: it lives in
cover.json alone and is read live where covers are matched (`connect.groups_of`), never baked
into finished.json or cut.dxf, so a group set at the Desk keeps the approval. The Desk's history
notes who set it.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from coverengine.connect import GROUP_CHARS, GROUPS_KEY, groups_in_doc, normalize_groups
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

# every read-modify-write of cover.json in the API runs whole under the cover's one lock,
# through a temp file of its own (parameters, Desk corrections, open sides and groups)
from coverapi.cover_file import cover_lock, read_cover, write_cover

# a request may name more than are kept, so an oversized list is a clear 400, not a 422
LIST_IN = 64  # param-ok: a request's list limit


class OpenSidesIn(BaseModel):
    sides: list[str] = Field(default_factory=list, max_length=12)
    group: str | None = Field(default=None, max_length=GROUP_CHARS)  # deprecated: one group
    groups: list[str] | None = Field(default=None, max_length=LIST_IN)
    run: bool = True  # export again now (a job), when the sides changed


class GroupIn(BaseModel):
    group: str = Field(default="", max_length=GROUP_CHARS)


class GroupsIn(BaseModel):
    groups: list[str] = Field(max_length=LIST_IN)


def slugs(raw: list[str]) -> list[str]:
    """Groups as typed made slugs (`connect.normalize_groups`); a 400 for a bad name
    ("aspen/kota" is two groups, given as two) or too many."""
    try:
        return normalize_groups(raw)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


def legacy_groups(raw: str, now: list[str]) -> list[str]:
    """A deprecated single `group` as the new list ([] for none); a 409 when the cover has
    more than one group (`now`, read under the cover's lock), which one group would replace
    silently."""
    if len(now) > 1:
        names = ", ".join(now)
        why = f"this cover is in {len(now)} zip-set groups ({names}): set them as a list"
        raise HTTPException(409, f"{why} (PUT zip-groups)")
    return slugs([raw])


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
    gs = groups_in_doc(_read(d / "cover.json"))
    return {"sides": list(dict.fromkeys(sides)), "groups": gs, "group": gs[0] if gs else ""}


def zip_available(d: Path) -> bool:
    """Whether some piece of the cover's pattern may open (`connect.why_not` empty for at least
    one), so the Desk card offers its walls to choose before any side opens. False without a
    pattern (not flattened, missing or unreadable pattern.json) or with no eligible piece. For
    the Desk card alone (GET /api/desk/<id>), never the queue: it resolves the parameters."""
    from coverengine import connect
    from coverengine.params.registry import resolve_model

    ps = _read(d / "pattern.json").get("panels")
    if not isinstance(ps, list) or not ps:
        return False
    try:
        params = resolve_model(d)
        return any(isinstance(p, dict) and not connect.why_not(p, ps, params) for p in ps)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False  # a damaged pattern or cover.json: nothing offered


def groups_in(models: Path) -> list[dict[str, Any]]:
    """Every zip-set group some cover's cover.json names (its `zip_groups`, else its legacy
    scalar), with how many covers."""
    count: dict[str, int] = {}
    if models.is_dir():
        for f in models.glob("*/cover.json"):
            for g in groups_in_doc(_read(f)):
                count[g] = count.get(g, 0) + 1
    return [{"name": g, "covers": n} for g, n in sorted(count.items())]


def _put_groups(doc: dict[str, Any], groups: list[str]) -> bool:
    """`zip_groups` set in the document, the legacy scalar dropped; False when already so."""
    params = doc.get("parameters")
    feats = params.get("features") if isinstance(params, dict) else None
    legacy = isinstance(feats, dict) and "connect_group" in feats
    if not legacy and (doc.get(GROUPS_KEY) == groups or (not groups and GROUPS_KEY not in doc)):
        return False  # already so: nothing to write
    doc[GROUPS_KEY] = list(groups)
    if isinstance(params, dict) and isinstance(feats, dict) and legacy:
        feats.pop("connect_group")
        if not feats:
            params.pop("features")
    return True


def _put_sides(doc: dict[str, Any], sides: list[str]) -> None:
    """`features.connect_sides` set in the document (dropped when none)."""
    params = doc.get("parameters")
    if not isinstance(params, dict):
        params = doc["parameters"] = {}
    feats = params.get("features")
    if not isinstance(feats, dict):
        feats = params["features"] = {}
    if sides:
        feats["connect_sides"] = ",".join(sides)
    else:
        feats.pop("connect_sides", None)
    if not feats:
        params.pop("features")


def _note_groups(d: Path, groups: list[str], was: list[str], who: str) -> None:
    """A group change noted in the Desk's history when the cover is at the Desk."""
    from coverapi import desk

    if groups == was or not (d / "desk.json").is_file():
        return
    with desk._locked(d):
        st = desk.state(d)
        st["history"].append({"action": "zip set group", "by": who, "time": time.time(),
                              "text": f"{', '.join(groups) or 'none'} "
                                      f"(was {', '.join(was) or 'none'})"})  # fmt: skip
        desk._write(d / "desk.json", st)


def save_cover(
    d: Path,
    who: str,
    *,
    groups: list[str] | None = None,
    group: str | None = None,
    same_first_ok: bool = False,
    sides: list[str] | None = None,
) -> list[str]:
    """One read-modify-write of cover.json under the cover's lock: the zip-set groups (a list,
    or the deprecated single `group`, refused with a 409 on a cover with more than one unless
    `same_first_ok` and it names the group already first) and/or the open sides
    (`features.connect_sides`). Every other field of cover.json is kept. The groups change no
    other file (no export, the Desk approval stays); a change is noted in the Desk's history.
    Returns the groups the cover had."""
    return commit_cover(d, who, groups=groups, group=group, same_first_ok=same_first_ok,
                        sides=sides)[0]  # fmt: skip


def commit_cover(
    d: Path,
    who: str,
    *,
    groups: list[str] | None = None,
    group: str | None = None,
    same_first_ok: bool = False,
    sides: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """`save_cover`, returning the groups the cover had and the groups this very write left
    (read in the same step under the lock, so a response never shows a later save's)."""
    path = d / "cover.json"
    with cover_lock(d):
        doc = _read(path) or {"format_version": 1, "model_id": d.name}
        was = groups_in_doc(doc)
        if group is not None and groups is None:
            if not (same_first_ok and slugs([group]) == was[:1]):
                groups = legacy_groups(group, was)
        changed = groups is not None and _put_groups(doc, groups)
        if sides is not None:
            _put_sides(doc, sides)
            changed = True
        if changed:
            write_cover(path, doc)
        if groups is not None:
            _note_groups(d, groups, was, who)
        return was, groups_in_doc(doc)


def _read(path: Path) -> dict[str, Any]:
    return read_cover(path)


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
        gs = connect.groups_of(d)
        return {
            "sides": connect.open_names(params),
            "groups": gs,
            "group": gs[0] if gs else "",  # deprecated: the first, for old clients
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

    @app.put("/api/models/{model_id}/zip-groups")
    def put_zip_groups(model_id: str, body: GroupsIn, request: Request) -> dict[str, Any]:
        user = require(request, "edit")
        d = folder(model_id)
        was, groups = commit_cover(d, user.name or user.username, groups=slugs(body.groups))
        return {"model_id": model_id, "groups": groups, "group": groups[0] if groups else "",
                "was": was}  # fmt: skip

    @app.put("/api/models/{model_id}/zip-group")
    def put_zip_group(model_id: str, body: GroupIn, request: Request) -> dict[str, Any]:
        """Deprecated: one group replacing the list; a 409 on a cover with more than one."""
        user = require(request, "edit")
        d = folder(model_id)
        was, groups = commit_cover(d, user.name or user.username, group=body.group)
        return {"model_id": model_id, "group": groups[0] if groups else "", "groups": groups,
                "was": was[0] if was else ""}  # fmt: skip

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
        if body.group is not None and body.groups is not None:
            raise HTTPException(400, "give groups (a list) or group (deprecated), not both")
        groups = slugs(body.groups) if body.groups is not None else None
        # the sides compared and written with the groups in one step under the cover's lock;
        # the groups alone change no file but cover.json: no export, an approval stays
        with cover_lock(d):
            sides_changed = sorted(sides) != sorted(connect.open_names(resolve_model(d)))
            # an old client sends the first group back with every save: no change, no refusal
            _, gs = commit_cover(d, user.name or user.username, groups=groups, group=body.group,
                                 same_first_ok=True,
                                 sides=sides if sides_changed else None)  # fmt: skip
        job = jobs.submit(JobSpec(model_id, ["export"], {})) if body.run and sides_changed else None
        # sides and groups as this request's write left them (a later save may follow)
        return {"model_id": model_id, "sides": sides, "groups": gs,
                "group": gs[0] if gs else "", "job": job,
                "exported": job is not None}  # fmt: skip
