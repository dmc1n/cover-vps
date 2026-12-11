"""Arrangements in the studio: furniture placed together, one cover over the whole (ADR-089).

- GET  /api/arrangements                     every arrangement (models with arrangement.json)
- GET  /api/arrangements/settings            the page's grid, turn step and default gap
- GET  /api/arrangements/outline/{model_id}  a member's footprint from above (mm, centred)
- POST /api/arrangements/snap                put one member against another's side
- POST /api/arrangements/footprints          the cover's plans to choose from before building
                                             (follow the members, one rectangle, smoothed;
                                             ADR-095), each with its outline and size
- GET  /api/arrangements/{model_id}          one arrangement (its members and places)
- POST /api/arrangements                     make or update one and build its cover (a job:
                                             import → hull → cut → flatten → export); a change
                                             to one at the Desk reopens its approval (ADR-115)
- POST /api/arrangements/{model_id}/send     send a built one to the Desk: ready for approval
                                             (ADR-115); the approvers get it in their digest
- PUT  /api/arrangements/{model_id}/connections   its connections (a zipper between two members,
                                             ADR-167), checked and kept without building again;
                                             at the Desk a change reopens the approval
- POST /api/arrangements/zip                 a zip set as placed now (ADR-169): with `snap`, that
                                             member put open side to open side on the nearest;
                                             the open sides, the connections made where two
                                             touch and their double zippers (nothing written);
                                             its family (`families`, `family`, `problem`)
- GET  /api/arrangements/zip-candidates      the covers with open sides by zip-set family, for
                                             the page's family dropdown (9 Dec 2026)
- POST /api/arrangements/zip3d               a zip set in 3D (ADR-181): per member its furniture
                                             and cover files and the 4x4 that places them as the
                                             plan does; the double zippers' runs (editors)
- GET  /api/arrangements/{model_id}/zip3d    the same for a saved zip set (viewers, workshop)
- GET  /api/models/{model_id}/zip-sets       the saved zip sets a cover is in (its Desk card)

A zip set is one family (owner, 9 Dec 2026): every member shares the set's zip-set group, a
cover without a group zips to none, and saving a set of mixed families is a 400.

An arrangement's `kind` (ADR-169): "cover", one cover over every member (the default, and every
arrangement made before), or "zip", each member keeps its own cover and the covers are zipped
together where their open sides meet. A zip set builds no cover, has no cut file and does not go
to the Desk: its members' covers do. Its price is GET /api/prices/set/{model_id} (prices.py).

An arrangement is an ordinary model (`arr-<name>`): it shows in the catalogue (tag
"arrangement") and at the Desk, and its model page has the 3D, the sizes and Unfold.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from coverapi.cover_file import cover_lock, write_cover


class MemberIn(BaseModel):
    model_id: str
    x_mm: float = 0.0
    y_mm: float = 0.0
    rot_deg: float = 0.0
    mirror: bool = False


class EndIn(BaseModel):
    member: int  # the member's index in the arrangement
    x_mm: float  # in the plan, the members' frame (their x_mm, y_mm)
    y_mm: float


class ConnectionIn(BaseModel):
    type: str = "zipper"  # coverengine.arrange.CONNECTION_TYPES, those in arrange.connection_types
    a: EndIn
    b: EndIn


class ArrangementIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: str = "cover"  # cover | zip (ADR-169)
    members: list[MemberIn] = Field(min_length=1, max_length=20)
    model_id: str | None = None  # update this arrangement (else a new one, named after `name`)
    gap_mm: float = 0.0
    footprint: str | None = None  # follow | box | smooth (ADR-095); None: arrange.footprint
    # ADR-167; None keeps the arrangement's connections (checked again), [] removes them
    connections: list[ConnectionIn] | None = Field(default=None, max_length=50)
    family: str | None = None  # a zip set's family (one per set, 9 Dec 2026); None: the shared one


class ConnectionsIn(BaseModel):
    connections: list[ConnectionIn] = Field(max_length=50)


class FootprintsIn(BaseModel):
    members: list[MemberIn] = Field(min_length=1, max_length=20)
    gap_mm: float = 0.0


class ZipIn(BaseModel):
    members: list[MemberIn] = Field(min_length=1, max_length=20)
    snap: int | None = None  # this member put open side to open side on the nearest
    attach: int | None = None  # this member, just added, put against a free open side
    family: str | None = None  # the set's family when its members share more than one


class SnapIn(BaseModel):
    members: list[MemberIn] = Field(min_length=2, max_length=20)
    i: int
    j: int
    side: str
    align: str = "back"
    gap_mm: float | None = None


def install(app: FastAPI, store: Any, jobs: Any) -> None:
    from coverengine import arrange as ar
    from coverengine.errors import CoverError
    from coverengine.params import Registry

    from coverapi import desk
    from coverapi.jobs import JobSpec
    from coverapi.security import require

    outlines: dict[tuple[str, float], dict[str, Any]] = {}
    learning = Path(store.root) / "learning"

    def desk_of(d: Path) -> dict[str, Any]:
        """Where the arrangement stands at the Desk (ADR-115), for the page."""
        desk.reopen_if_changed(d, learning)
        st = desk.state(d)
        keep = ("sent", "approved", "rejected", "produced")
        last = st["history"][-1] if st["history"] else None
        short = ("by", "time", "reasons", "text")  # not the fingerprints an approval keeps
        return {
            "status": st["status"],
            **{k: {f: st[k][f] for f in short if f in st[k]} if st.get(k) else None for k in keep},
            "at_desk": (d / "desk.json").is_file() and st["status"] != "new",
            "dxf_ok": desk.dxf_allowed(d, params()),
            # Rens's and Wout's approvals while it waits (ADR-183)
            "approvals": desk.approvals_state(d, st, params()),
            "last": last and {k: last.get(k) for k in ("action", "by", "time", "text")},
        }

    def params() -> Any:
        return Registry.load(None).resolve()

    def member_ok(model_id: str) -> None:
        try:
            d = store.model_dir(model_id)
        except KeyError:
            raise HTTPException(404, f"no model {model_id!r}") from None
        if not (d / "model.glb").is_file():
            raise HTTPException(400, f"{model_id}: no imported furniture")

    @app.get("/api/arrangements")
    def list_arrangements(request: Request) -> list[dict[str, Any]]:
        require(request, "view")
        out = []
        for d in sorted(Path(store.models).glob("arr-*")):
            if (d / ar.ARRANGEMENT_JSON).is_file():
                doc = ar.read(d)
                out.append({"id": d.name, "name": doc.get("name"), "size_mm": doc.get("size_mm"),
                            "kind": ar.kind_of(doc),
                            "members": [m["model_id"] for m in doc.get("members", [])],
                            "stale": ar.stale(Path(store.models), doc),
                            "built": (d / "finished.json").is_file(),
                            "desk": desk_of(d)})  # fmt: skip
        return out

    @app.get("/api/arrangements/settings")
    def settings(request: Request) -> dict[str, Any]:
        require(request, "view")
        p = params()
        keys = ("gap_mm", "grid_mm", "rotation_step_deg", "footprint")
        return {k: p[f"arrange.{k}"] for k in keys}

    @app.get("/api/arrangements/outline/{model_id}")
    def outline(model_id: str, request: Request) -> dict[str, Any]:
        require(request, "view")
        member_ok(model_id)
        glb = store.model_dir(model_id) / "model.glb"
        key = (model_id, glb.stat().st_mtime)
        if key not in outlines:
            outlines[key] = ar.outline(Path(store.models), model_id)
        return outlines[key]

    @app.post("/api/arrangements/snap")
    def snap(body: SnapIn, request: Request) -> dict[str, Any]:
        require(request, "view")
        for m in body.members:
            member_ok(m.model_id)
        members = [ar.Member(**m.model_dump()) for m in body.members]
        if not (0 <= body.i < len(members) and 0 <= body.j < len(members)) or body.i == body.j:
            raise HTTPException(400, "choose two different members")
        meshes = {m.model_id: ar.furniture(Path(store.models), m.model_id) for m in members}
        gap = float(params()["arrange.gap_mm"]) if body.gap_mm is None else body.gap_mm  # type: ignore[arg-type]
        try:
            moved = ar.snap(members, meshes, body.i, body.j, body.side, body.align, gap)
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"member": moved.__dict__}

    @app.post("/api/arrangements/zip")
    def zip_view(body: ZipIn, request: Request) -> dict[str, Any]:
        """A zip set as placed (ADR-169): with `snap`, that member snapped open side to open
        side; every open side, the connections where two touch, their double zippers."""
        require(request, "view")
        for m in body.members:
            member_ok(m.model_id)
        members = [ar.Member(**m.model_dump()) for m in body.members]
        p = params()
        moved = None
        try:
            if body.snap is not None:
                moved = ar.zip_snap(Path(store.models), members, body.snap, p)
                members[body.snap] = moved
            elif body.attach is not None:
                moved = ar.zip_attach(Path(store.models), members, body.attach, p)
                members[body.attach] = moved
            made = ar.zip_view(Path(store.models), members, p, body.family)
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"member": moved.__dict__ if moved else None, **made}

    @app.post("/api/arrangements/zip3d")
    def zip_3d(body: ZipIn, request: Request) -> dict[str, Any]:
        """A zip set as its 3D view shows it (ADR-181): each member's own furniture and cover
        placed as in the plan, the double zippers along the joints (`arrange.zip_scene`)."""
        require(request, "view")
        for m in body.members:
            member_ok(m.model_id)
        members = [ar.Member(**m.model_dump()) for m in body.members]
        try:
            return ar.zip_scene(Path(store.models), members, params())
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/models/{model_id}/zip-sets")
    def zip_sets_of(model_id: str, request: Request) -> dict[str, Any]:
        """The saved zip sets a cover is in, for its Desk card's "Zip set in 3D" (ADR-181;
        anyone who may view, the workshop too: no prices, no outlines)."""
        require(request, "view")
        try:
            d = store.model_dir(model_id)
        except KeyError:
            d = None
        if d is None or not d.is_dir():
            raise HTTPException(404, f"no model {model_id!r}")
        return {"sets": ar.zip_sets_of(Path(store.models), model_id)}

    @app.post("/api/arrangements/footprints")
    def footprints(body: FootprintsIn, request: Request) -> dict[str, Any]:
        """The plans the cover can take, seen from above, before it is built (ADR-095)."""
        require(request, "view")
        for m in body.members:
            member_ok(m.model_id)
        members = [ar.Member(**m.model_dump()) for m in body.members]
        try:
            options = ar.footprints(Path(store.models), members, body.gap_mm, params())
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None
        return {"default": str(params()["arrange.footprint"]), "options": options}

    @app.get("/api/arrangements/zip-candidates")
    def zip_candidates(request: Request) -> dict[str, Any]:
        """The covers a zip set can take, by family (owner, 9 Dec 2026: a Portofino cover zips
        to Portofino covers only): every cover with open sides and its zip-set groups, from
        cover.json alone (cheap); `families` each group with its covers, for the page's
        dropdown; `without` the covers with open sides but no group (they zip to none)."""
        from coverapi.open_sides import zip_info

        require(request, "view")
        covers: list[dict[str, Any]] = []
        root = Path(store.models)
        for d in sorted(root.iterdir()) if root.is_dir() else []:
            if not d.is_dir() or d.name.startswith("arr-"):
                continue
            info = zip_info(d)
            if info:
                covers.append({"model_id": d.name, "groups": info["groups"],
                               "sides": info["sides"]})  # fmt: skip
        fams: dict[str, list[str]] = {}
        for c in covers:
            for g in c["groups"]:
                fams.setdefault(g, []).append(c["model_id"])
        return {"covers": covers,
                "families": [{"name": g, "covers": ids} for g, ids in sorted(fams.items())],
                "without": [c["model_id"] for c in covers if not c["groups"]]}  # fmt: skip

    @app.get("/api/arrangements/{model_id}")
    def one(model_id: str, request: Request) -> dict[str, Any]:
        require(request, "view")
        try:
            d = store.model_dir(model_id)
            doc = ar.read(d)
        except (KeyError, CoverError):
            raise HTTPException(404, f"no arrangement {model_id!r}") from None
        return {**doc, "kind": ar.kind_of(doc), "stale": ar.stale(Path(store.models), doc),
                "desk": desk_of(d), "built": (d / "finished.json").is_file()}  # fmt: skip

    @app.get("/api/arrangements/{model_id}/zip3d")
    def zip_3d_saved(model_id: str, request: Request) -> dict[str, Any]:
        """A saved zip set in 3D, as kept in its arrangement.json (anyone who may view; the
        workshop too, from a member's Desk card)."""
        require(request, "view")
        try:
            doc = ar.read(store.model_dir(model_id))
        except (KeyError, CoverError):
            raise HTTPException(404, f"no arrangement {model_id!r}") from None
        if ar.kind_of(doc) != "zip":
            raise HTTPException(409, "one cover over everything: its 3D is on its cover page")
        members = [ar.Member.of(m) for m in doc.get("members", [])]
        for m in members:
            member_ok(m.model_id)
        try:
            return ar.zip_scene(Path(store.models), members, params())
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/arrangements/{model_id}/send")
    def send(model_id: str, request: Request) -> dict[str, Any]:
        """Send a built arrangement to the Desk: ready for approval by Rens or Wout (ADR-115).
        Whoever may build one may send it; the approvers hear of it in their daily digest."""
        user = require(request, "edit")
        if not re.fullmatch(r"arr-[a-z0-9-]+", model_id):
            raise HTTPException(400, "not an arrangement")
        try:
            d = Path(store.model_dir(model_id))
        except KeyError:
            raise HTTPException(404, f"no arrangement {model_id!r}") from None
        if not (d / ar.ARRANGEMENT_JSON).is_file():
            raise HTTPException(404, f"no arrangement {model_id!r}")
        if ar.kind_of(ar.read(d)) == "zip":
            raise HTTPException(409, "a zip set has no cut file of its own: its members' covers "
                                "go to the Desk")  # fmt: skip
        job = jobs.latest(model_id)
        if job and job.get("status") in ("queued", "running"):
            raise HTTPException(409, "the cover is still being built: send it when it is ready")
        desk.send_arrangement(d, user, learning)
        return {"model_id": model_id, "desk": desk_of(d)}

    @app.put("/api/arrangements/{model_id}/connections")
    def put_connections(model_id: str, body: ConnectionsIn, request: Request) -> dict[str, Any]:
        """Keep the arrangement's connections (ADR-167) after checking them against its members
        as placed. The cover is not built again: connections do not change the pieces yet."""
        user = require(request, "edit")
        if not re.fullmatch(r"arr-[a-z0-9-]+", model_id):
            raise HTTPException(400, "not an arrangement")
        try:
            d = Path(store.model_dir(model_id))
            old = ar.read(d)
        except (KeyError, CoverError):
            raise HTTPException(404, f"no arrangement {model_id!r}") from None
        if ar.kind_of(old) == "zip":
            raise HTTPException(409, "a zip set's connections are made where open sides touch: "
                                "move the members instead")  # fmt: skip
        try:
            checked = ar.check_connections([c.model_dump() for c in body.connections],
                                           ar.member_rects(old), params())  # fmt: skip
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None
        new = {**old, "connections": checked}
        if not checked:
            new.pop("connections")
        ar.save(d, new)
        desk.arrangement_changed(d, changes(old, new, Path(store.models)), user, learning)
        return {"model_id": model_id, "connections": checked, "desk": desk_of(d)}

    @app.post("/api/arrangements")
    def build(body: ArrangementIn, request: Request) -> dict[str, Any]:
        """Make or update an arrangement and build its cover in the background."""
        user = require(request, "edit")
        for m in body.members:
            member_ok(m.model_id)
            if m.model_id.startswith("arr-"):
                raise HTTPException(400, "an arrangement cannot be a member of another one")
        if body.model_id:
            model_id = body.model_id
            if not re.fullmatch(r"arr-[a-z0-9-]+", model_id):
                raise HTTPException(400, "not an arrangement")
        else:
            model_id = ar.slug(body.name)
            n = 2
            while (Path(store.models) / model_id).exists():
                model_id, n = f"{ar.slug(body.name)}-{n}", n + 1
        d = Path(store.models) / model_id
        members = [ar.Member(**m.model_dump()) for m in body.members]
        if body.kind not in ar.KINDS:
            raise HTTPException(400, f"kind: one of {', '.join(ar.KINDS)}")
        before = ar.read(d) if (d / ar.ARRANGEMENT_JSON).is_file() else None
        if before is not None and ar.kind_of(before) != body.kind:
            raise HTTPException(409, f"{model_id} is a {ar.kind_of(before)} arrangement: its "
                                "kind is chosen when it is made")  # fmt: skip
        if body.kind == "zip":  # each member keeps its own cover: nothing to build (ADR-169)
            try:
                made = ar.write_zip(Path(store.models), model_id, body.name, members, params(),
                                   body.family)  # fmt: skip
            except CoverError as exc:
                raise HTTPException(400, str(exc)) from None
            keys = ("connections", "connectors", "open_sides", "family")
            return {"model_id": model_id, "kind": "zip", "job": None,
                    **{k: made[k] for k in keys}}  # fmt: skip
        footprint = body.footprint or str(params()["arrange.footprint"])
        if footprint not in ar.FOOTPRINTS:
            raise HTTPException(400, f"footprint: one of {', '.join(ar.FOOTPRINTS)}")
        old = ar.read(d) if (d / ar.ARRANGEMENT_JSON).is_file() else None
        if body.connections is not None:
            wanted = [c.model_dump() for c in body.connections]
        else:  # kept, and checked again against the members as placed now
            wanted = ar.connections(old or {})
        p = params()
        try:
            src = ar.write(Path(store.models), model_id, body.name, members, body.gap_mm,
                           footprint, wanted, p)  # fmt: skip
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None
        cj = d / "cover.json"
        with cover_lock(d):  # one read-modify-write of cover.json (coverapi/cover_file.py)
            doc: dict[str, Any] = (json.loads(cj.read_text()) if cj.is_file()
                                   else {"format_version": 1})  # fmt: skip
            mine = doc.setdefault("parameters", {})
            hull = mine.setdefault("hull", {})
            hull.setdefault("top", str(p["arrange.hull_top"]))
            hull.setdefault("box_pieces", int(p["arrange.box_pieces"]))  # type: ignore[call-overload]
            doc["tags"] = sorted(set(doc.get("tags") or []) | {"arrangement"})
            names = ", ".join(m.model_id for m in members)
            doc["notes"] = f"Arrangement {body.name} by {user.username}: {names}"
            doc.setdefault("status", "draft")
            write_cover(cj, doc)
        steps = ["import", "hull", "cut", "flatten", "export"]
        if old is not None:  # at the Desk: a change reopens its approval, never silently
            desk.arrangement_changed(d, changes(old, ar.read(d), Path(store.models)), user,
                                     learning)  # fmt: skip
        job = jobs.submit(JobSpec(model_id, steps, {}, source=str(src), units="mm", up="z"))
        return {"model_id": model_id, "job": job, "size_mm": ar.read(d)["size_mm"],
                "footprint": footprint, "desk": desk_of(d)}  # fmt: skip


def changes(old: dict[str, Any], new: dict[str, Any], models: Path) -> list[str]:
    """What a rebuild changes in an arrangement, in words for the Desk's history (ADR-115):
    members, places, the plan, the gap, or a member's own furniture changed since."""
    from coverengine import arrange as ar

    a, b = ar.placement(old), ar.placement(new)
    out = []
    ids_a = [m["model_id"] for m in a["members"]]
    ids_b = [m["model_id"] for m in b["members"]]
    if ids_a != ids_b:
        out.append(f"members {', '.join(ids_a)} → {', '.join(ids_b)}")
    elif a["members"] != b["members"]:
        moved = [m["model_id"] for m, n in zip(a["members"], b["members"], strict=True) if m != n]
        out.append(f"place of {', '.join(moved)}")
    if a["footprint"] != b["footprint"]:  # None: built before ADR-095, the default plan
        out.append(f"plan {a['footprint'] or 'default'} → {b['footprint']}")
    if a["gap_mm"] != b["gap_mm"]:
        out.append(f"gap {a['gap_mm']:g} → {b['gap_mm']:g} mm")
    if a.get("connections") != b.get("connections"):  # ADR-167
        na, nb = len(a.get("connections") or []), len(b.get("connections") or [])
        out.append(f"connections {na} → {nb}" if na != nb else "connections")
    versions = {m["model_id"]: (m.get("version") or {}).get("model_glb")
                for m in old.get("members") or []}  # fmt: skip
    rebuilt = sorted(
        m["model_id"]
        for m in new.get("members") or []
        if m["model_id"] in versions
        and versions[m["model_id"]] != (m.get("version") or {}).get("model_glb")
    )
    if rebuilt:
        out.append(f"furniture of {', '.join(rebuilt)} changed")
    # a new name alone changes nothing to cut; should the rebuilt cut file differ all the
    # same, its fingerprint reopens the approval (desk.reopen_if_changed)
    return out
