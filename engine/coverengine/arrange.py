"""Arrangements: furniture placed together, one cover over the whole (ADR-089).

The owner, 7 October 2026: "we first place the products in the arrangement we want, then we
produce a cover; so we can also make larger covers for fixed arrangements" (e.g. the SUNS
2-seater Portofino with the chaise lounge Portofino).

An arrangement is a list of members: an existing model's furniture (its own model.glb, never
its cover) with a place in the plan. Each member is first mirrored (optional, in x), then
turned about the vertical, then moved so its plan box's middle lands at (x_mm, y_mm). All
members stand on the ground. Joined, they become one new model, `arr-<name>`, which the
standard pipeline covers like any furniture: the drape hull bridges the gaps, the skirt runs
at one height, the pieces fit the roll.

`arrangement.json` in the new model keeps the members, their places and each member's
version, so the cover can be made again when a member changes.

A person may also draw connections between two members (ADR-167): a zipper, later a double
zipper, keder, velcro or snaps, from a point on one member's plan outline to a point on
another's. They are kept in arrangement.json's `connections` (an arrangement without that key
has none) in the plan's millimetres, the members' own frame (x_mm, y_mm), and checked against the
members' plan rectangles: two different members, each end on its member's outline within
`arrange.connection_tolerance_mm`, a length between `arrange.connection_min_mm` and
`arrange.connection_max_mm`, and the line not running across a member. They do not change the
cover yet.

Units mm, Z up, the front at -y (as every imported model).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from coverengine.errors import CoverError

ARRANGEMENT_JSON = "arrangement.json"
SOURCE_GLB = "arrangement.glb"
M_TO_MM = 1000.0  # param-ok: unit
SIDES = ("left", "right", "front", "back")
SLUG_CHARS = 60  # param-ok: an arrangement's id at most this long
CLOSE_MM = 5.0  # param-ok: the footprint's slits closed and its outline smoothed by this
# The cover's plan over an arrangement (ADR-095), chosen on the page before the cover is built:
# follow the members (their rectangles joined, sharp inner corners), one rectangle round
# everything, or the smoothed box of the first version (slanted walls across an L's corner).
FOOTPRINTS = ("follow", "box", "smooth")
# Every connection kind the data knows (ADR-167); a person may draw those named in
# `arrange.connection_types` (zipper for now).
CONNECTION_TYPES = ("zipper", "zipper-double", "keder", "velcro", "snap")


@dataclass
class Member:
    model_id: str
    x_mm: float = 0.0
    y_mm: float = 0.0
    rot_deg: float = 0.0
    mirror: bool = False

    @classmethod
    def of(cls, d: dict[str, Any]) -> Member:
        return cls(str(d["model_id"]), float(d.get("x_mm") or 0.0), float(d.get("y_mm") or 0.0),
                   float(d.get("rot_deg") or 0.0), bool(d.get("mirror")))  # fmt: skip


def furniture(models: Path, model_id: str) -> trimesh.Trimesh:
    """A model's own furniture in mm, Z up, its plan box centred on the origin, on the ground.
    model.glb is glTF: metres with Y up; the model's z is the file's y, its y the file's -z."""
    path = models / model_id / "model.glb"
    if not path.is_file():
        raise CoverError(f"{model_id}: no imported furniture (model.glb)")
    loaded = trimesh.load(path, force="mesh")
    if not isinstance(loaded, trimesh.Trimesh) or not len(loaded.faces):
        raise CoverError(f"{model_id}: its furniture is empty")
    v = np.asarray(loaded.vertices, dtype=np.float64) * M_TO_MM
    m = trimesh.Trimesh(np.column_stack([v[:, 0], -v[:, 2], v[:, 1]]), loaded.faces, process=False)
    lo, hi = m.bounds
    m.apply_translation((-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -lo[2]))
    return m


def placed(mesh: trimesh.Trimesh, m: Member) -> trimesh.Trimesh:
    """A member as it stands in the arrangement: mirrored, turned, moved (plan box middle at
    x_mm, y_mm), on the ground."""
    out = mesh.copy()
    if m.mirror:
        out.vertices[:, 0] *= -1
        out.invert()  # keep the faces facing out
    out.apply_transform(trimesh.transformations.rotation_matrix(math.radians(m.rot_deg),
                                                                (0, 0, 1)))  # fmt: skip
    lo, hi = out.bounds
    out.apply_translation((m.x_mm - (lo[0] + hi[0]) / 2, m.y_mm - (lo[1] + hi[1]) / 2, -lo[2]))
    return out


def plan_box(mesh: trimesh.Trimesh) -> tuple[float, float, float, float]:
    lo, hi = mesh.bounds
    return float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1])


def snap(members: list[Member], meshes: dict[str, trimesh.Trimesh], i: int, j: int, side: str,
         align: str = "back", gap_mm: float = 0.0) -> Member:  # fmt: skip
    """Member i put against member j's `side` (left, right, front, back), `gap_mm` apart,
    aligned with it: for left and right at its back, front or middle; for front and back at its
    left, right or middle."""
    if side not in SIDES:
        raise CoverError(f"side: one of {', '.join(SIDES)}")
    a = placed(meshes[members[i].model_id], members[i])
    b = placed(meshes[members[j].model_id], members[j])
    ax0, ay0, ax1, ay1 = plan_box(a)
    bx0, by0, bx1, by1 = plan_box(b)
    w, d = ax1 - ax0, ay1 - ay0
    m = Member(**asdict(members[i]))
    if side in ("left", "right"):
        m.x_mm = bx0 - gap_mm - w / 2 if side == "left" else bx1 + gap_mm + w / 2
        m.y_mm = {"back": by1 - d / 2, "front": by0 + d / 2}.get(align, (by0 + by1) / 2)
    else:  # the front is at -y
        m.y_mm = by0 - gap_mm - d / 2 if side == "front" else by1 + gap_mm + d / 2
        m.x_mm = {"left": bx0 + w / 2, "right": bx1 - w / 2}.get(align, (bx0 + bx1) / 2)
    return m


def rect(width: float, depth: float, m: Member) -> list[list[float]]:
    """A member's plan rectangle as it stands (its furniture's plan box, turned, its middle at
    x_mm, y_mm): four corners, counter-clockwise. Mirroring does not change a rectangle."""
    a = math.radians(m.rot_deg)
    c, s = math.cos(a), math.sin(a)
    half = ((-width / 2, -depth / 2), (width / 2, -depth / 2), (width / 2, depth / 2),
            (-width / 2, depth / 2))  # fmt: skip
    return [[m.x_mm + x * c - y * s, m.y_mm + x * s + y * c] for x, y in half]


def combine(models: Path, members: list[Member]) -> trimesh.Trimesh:
    """Every member placed, as one mesh, its plan box centred on the origin."""
    return combined(models, members)[0]


def combined(
    models: Path, members: list[Member]
) -> tuple[trimesh.Trimesh, list[list[list[float]]]]:
    """The joined mesh (its plan box centred on the origin) and every member's plan rectangle
    in that same frame."""
    if not members:
        raise CoverError("an arrangement needs at least one member")
    cache: dict[str, trimesh.Trimesh] = {}
    parts = []
    rects = []
    for m in members:
        if m.model_id not in cache:
            cache[m.model_id] = furniture(models, m.model_id)
        parts.append(placed(cache[m.model_id], m))
        w, d = cache[m.model_id].extents[:2]
        rects.append(rect(float(w), float(d), m))
    whole = trimesh.util.concatenate(parts)
    assert isinstance(whole, trimesh.Trimesh)
    lo, hi = whole.bounds
    sx, sy = -(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2
    whole.apply_translation((sx, sy, 0.0))
    moved = [[[round(float(x + sx), 3), round(float(y + sy), 3)] for x, y in r] for r in rects]
    return whole, moved


def version(models: Path, model_id: str) -> dict[str, Any]:
    """What a member was when it was placed: its file's hash and its latest revision."""
    d = models / model_id
    model = json.loads((d / "model.json").read_text()) if (d / "model.json").is_file() else {}
    rev = None
    index = d / "revisions" / "index.json"
    if index.is_file():
        revs = json.loads(index.read_text())
        rev = revs[-1].get("number") if revs else None
    glb = d / "model.glb"
    digest = hashlib.sha256(glb.read_bytes()).hexdigest()[:16] if glb.is_file() else None
    return {"model_glb": digest, "revision": rev,
            "size_mm": model.get("size_mm")}  # fmt: skip


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return "arr-" + (s or "arrangement")[:SLUG_CHARS]


def write(models: Path, model_id: str, name: str, members: list[Member],
          gap_mm: float = 0.0, footprint: str = "follow",
          connections: list[dict[str, Any]] | None = None, params: Any = None) -> Path:  # fmt: skip
    """The arrangement's furniture as one GLB (mm, Z up) and its arrangement.json in the new
    model's folder; the caller imports the GLB (`cover import --units mm --up z`).
    `footprint` is the cover's plan chosen on the page (ADR-095): follow, box or smooth.
    `connections` (ADR-167) are checked against the members as placed (with `params`, the
    company's limits) before anything is written."""
    if footprint not in FOOTPRINTS:
        raise CoverError(f"footprint: one of {', '.join(FOOTPRINTS)}")
    whole, rects = combined(models, members)
    doc: dict[str, Any] = {
        "format_version": 1, "id": model_id, "name": name, "gap_mm": gap_mm,
        "footprint": footprint,
        "members": [{**asdict(m), "version": version(models, m.model_id), "plan_mm": r}
                    for m, r in zip(members, rects, strict=True)],
        "size_mm": [round(float(x), 1) for x in whole.extents],
        "time": time.time()}  # fmt: skip
    if connections:
        if params is None:
            from coverengine.params import Registry

            params = Registry.load(None).resolve()
        doc["connections"] = check_connections(connections, member_rects(doc), params)
    out = models / model_id
    out.mkdir(parents=True, exist_ok=True)
    src = out / SOURCE_GLB
    whole.export(src)
    save(out, doc)
    from coverengine.io import kind

    kind.confirm(out, kind.PRODUCT)  # furniture by construction: no "what is this file?" check
    return src


def save(model_dir: Path, doc: dict[str, Any]) -> None:
    """arrangement.json written whole, at once."""
    tmp = model_dir / (ARRANGEMENT_JSON + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n")
    tmp.replace(model_dir / ARRANGEMENT_JSON)


def read(model_dir: Path) -> dict[str, Any]:
    path = model_dir / ARRANGEMENT_JSON
    if not path.is_file():
        raise CoverError(f"{model_dir.name}: not an arrangement")
    doc: dict[str, Any] = json.loads(path.read_text())
    return doc


def plan_rects(doc: dict[str, Any]) -> list[list[list[float]]]:
    """Every member's plan rectangle in the arrangement's frame (as in arrangement.glb). Older
    arrangement.json files have no plan_mm: the rectangles from the members' sizes, centred
    as `combined` centres the whole (exact for members turned in steps of 90 degrees)."""
    members = doc.get("members") or []
    if members and all(m.get("plan_mm") for m in members):
        return [m["plan_mm"] for m in members]
    rects = []
    for m in members:
        size = (m.get("version") or {}).get("size_mm")
        if not size:
            raise CoverError(f"{m.get('model_id')}: its size is not recorded; build it again")
        rects.append(rect(float(size[0]), float(size[1]), Member.of(m)))
    pts = np.asarray([p for r in rects for p in r], dtype=np.float64)
    shift = -(pts.min(axis=0) + pts.max(axis=0)) / 2
    return [[[float(x + shift[0]), float(y + shift[1])] for x, y in r] for r in rects]


def member_rects(doc: dict[str, Any]) -> list[list[list[float]]]:
    """Every member's plan rectangle in the members' own frame (their x_mm, y_mm; the page's
    plan), where connections are drawn (ADR-167). plan_mm is the same rectangle moved with the
    whole arrangement's centring: moved back so its middle is the member's place."""
    out = []
    members = doc.get("members") or []
    if members and all(m.get("plan_mm") for m in members):
        for m in members:
            r = np.asarray(m["plan_mm"], dtype=np.float64)
            shift = np.array([float(m.get("x_mm") or 0.0), float(m.get("y_mm") or 0.0)])
            shift -= (r.min(axis=0) + r.max(axis=0)) / 2
            out.append([[float(x), float(y)] for x, y in r + shift])
        return out
    for m in members:
        size = (m.get("version") or {}).get("size_mm")
        if not size:
            raise CoverError(f"{m.get('model_id')}: its size is not recorded; build it again")
        out.append(rect(float(size[0]), float(size[1]), Member.of(m)))
    return out


def connections(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """The arrangement's connections (ADR-167); none in one made before them."""
    return list(doc.get("connections") or [])


def _end(raw: Any, n: int, where: str) -> tuple[int, float, float]:
    if not isinstance(raw, dict):
        raise CoverError(f"{where}: a member and a point (x_mm, y_mm)")
    try:
        k, x, y = int(raw["member"]), float(raw["x_mm"]), float(raw["y_mm"])
    except (KeyError, TypeError, ValueError):
        raise CoverError(f"{where}: a member and a point (x_mm, y_mm)") from None
    if not (0 <= k < n):
        raise CoverError(f"{where}: no member {k + 1} in this arrangement")
    if not (math.isfinite(x) and math.isfinite(y)):
        raise CoverError(f"{where}: the point is not a number")
    return k, x, y


def check_connections(
    raw: list[dict[str, Any]], rects: list[list[list[float]]], params: Any
) -> list[dict[str, Any]]:
    """The connections drawn on the page, checked against the members' plan rectangles (in the
    members' frame, `member_rects`) and the company's limits: a known kind the page may draw,
    two different members, each end on its member's outline within the tolerance (and put on
    it), a length within the limits, and the line not running across a member. Returns them
    as stored, numbered c1, c2, ...; the first fault raises CoverError naming the connection."""
    import shapely

    allowed = [t.strip() for t in str(params["arrange.connection_types"]).split(",") if t.strip()]
    tol = float(params["arrange.connection_tolerance_mm"])
    lo, hi = float(params["arrange.connection_min_mm"]), float(params["arrange.connection_max_mm"])
    polys = [shapely.Polygon(r) for r in rects]
    out = []
    for i, c in enumerate(raw):
        where = f"connection {i + 1}"
        kind = str((c or {}).get("type") or "zipper")
        if kind not in CONNECTION_TYPES or kind not in allowed:
            raise CoverError(f"{where}: type one of {', '.join(allowed)}")
        ka, xa, ya = _end(c.get("a"), len(rects), f"{where}, first end")
        kb, xb, yb = _end(c.get("b"), len(rects), f"{where}, second end")
        if ka == kb:
            raise CoverError(f"{where}: its ends must be on two different members")
        ends = []
        for k, x, y, which in ((ka, xa, ya, "first"), (kb, xb, yb, "second")):
            edge = polys[k].exterior
            p = shapely.Point(x, y)
            off = edge.distance(p)
            if off > tol:
                raise CoverError(f"{where}, {which} end: {off:.0f} mm from member {k + 1}'s "
                                 f"outline (at most {tol:g} mm)")  # fmt: skip
            on = edge.interpolate(edge.project(p))
            edge_no = min(range(len(rects[k])), key=lambda e: shapely.LineString(
                [rects[k][e], rects[k][(e + 1) % len(rects[k])]]).distance(on))  # fmt: skip
            ends.append({"member": k, "x_mm": round(on.x, 1), "y_mm": round(on.y, 1),
                         "edge": edge_no})  # fmt: skip
        a, b = ends
        line = shapely.LineString([(a["x_mm"], a["y_mm"]), (b["x_mm"], b["y_mm"])])
        length = line.length
        if length < lo or length > hi:
            raise CoverError(f"{where}: {length:.0f} mm long, it must be {lo:g} to {hi:g} mm")
        for k, poly in enumerate(polys):
            inner = poly.buffer(-tol)
            if not inner.is_empty and line.intersects(inner):
                raise CoverError(f"{where}: the line runs across member {k + 1}")
        out.append({"id": f"c{i + 1}", "type": kind, "a": a, "b": b,
                    "length_mm": round(length, 1)})  # fmt: skip
    return out


def footprint_of(doc: dict[str, Any], params: Any) -> str:
    """The plan chosen for the arrangement's cover, else the company default."""
    chosen = str(doc.get("footprint") or params["arrange.footprint"])
    return chosen if chosen in FOOTPRINTS else str(params["arrange.footprint"])


def plan_view(doc: dict[str, Any], params: Any) -> dict[str, Any]:
    """The arrangement seen from above, for the Desk's card (ADR-115): every member's plan
    rectangle and the outline of the chosen footprint at the hem (mm, the arrangement's frame).
    Follow and box are exactly the plan the cover is built on; smooth (slanted walls, from the
    furniture's points) is shown as the convex hull of the rectangles plus the clearance."""
    import shapely

    from coverengine.hull import plan as hp

    rects = plan_rects(doc)
    chosen = footprint_of(doc, params)
    c = float(params["hull.clearance_mm"])
    polys = hp.aligned([shapely.Polygon(r) for r in rects], [hp.rect_angle(r) for r in rects],
                       float(params["arrange.align_mm"]))  # fmt: skip
    if chosen == "smooth":
        shape = shapely.union_all(polys).convex_hull.buffer(c, join_style=hp.MITRE)
    else:
        close = float(doc.get("gap_mm") or 0.0) + float(params["arrange.close_mm"])
        shape, _ = hp.outline(polys, chosen, close, c)
    x0, y0, x1, y1 = shape.bounds
    return {
        "footprint": chosen,
        "outline_mm": [[round(float(x), 1), round(float(y), 1)] for x, y in shape.exterior.coords],
        "rects_mm": [[[round(float(x), 1), round(float(y), 1)] for x, y in r] for r in rects],
        "size_mm": [round(x1 - x0, 1), round(y1 - y0, 1)],
    }


def placement(doc: dict[str, Any]) -> dict[str, Any]:
    """What an approval of the arrangement covers besides its files: the members, their places,
    the gap, the plan and the connections (ADR-167). A change here reopens the approval
    (ADR-115)."""
    keys = ("model_id", "x_mm", "y_mm", "rot_deg", "mirror")
    out = {
        "members": [{k: m.get(k) for k in keys} for m in doc.get("members") or []],
        "gap_mm": float(doc.get("gap_mm") or 0.0),
        "footprint": doc.get("footprint"),
    }
    if doc.get("connections"):  # only when there are some: older approvals stay as they were
        out["connections"] = [{k: c.get(k) for k in ("type", "a", "b")}
                              for c in doc["connections"]]  # fmt: skip
    return out


def footprints(
    models: Path, members: list[Member], gap_mm: float, params: Any
) -> list[dict[str, Any]]:
    """The plans the page offers before the cover is built (ADR-095): for each, its outline
    seen from above at the hem (mm), its size and how much floor it covers that no member
    stands on."""
    import shapely

    from coverengine.hull import plan as hp
    from coverengine.hull.box import Box, drain

    whole, rects = combined(models, members)
    c = float(params["hull.clearance_mm"])
    hem = float(params["hull.hem_height_mm"])
    polys = hp.aligned([shapely.Polygon(r) for r in rects], [hp.rect_angle(r) for r in rects],
                       float(params["arrange.align_mm"]))  # fmt: skip
    own = shapely.union_all(polys).buffer(c, join_style=hp.MITRE)
    close = gap_mm + float(params["arrange.close_mm"])
    out = []
    for name in FOOTPRINTS:
        if name == "smooth":
            above = trimesh.intersections.slice_mesh_plane(
                whole, plane_normal=[0.0, 0.0, 1.0], plane_origin=[0.0, 0.0, hem], cap=False
            )
            box = Box(np.asarray(above.vertices, np.float64), hem, c)
            sets = box.grow(int(params["hull.box_max_pieces"]))
            want = int(params["arrange.box_pieces"])
            planes = min(sets, key=lambda s: abs(len(s) - 1 - want))
            solid = box.solid(drain(box, planes, float(params["hull.min_slope_deg"])))
            pts = solid.points if solid is not None else above.vertices
            shape = shapely.MultiPoint(np.asarray(pts)[:, :2]).convex_hull
        else:
            shape, _ = hp.outline(polys, name, close, c)
        x0, y0, x1, y1 = shape.bounds
        out.append({
            "footprint": name,
            "outline_mm": [[round(float(x), 1), round(float(y), 1)]
                           for x, y in shape.exterior.coords],
            "size_mm": [round(x1 - x0, 1), round(y1 - y0, 1)],
            "area_m2": round(shape.area / 1e6, 3),
            "empty_m2": round(shape.difference(own).area / 1e6, 3),
            "rects_mm": [[[round(x, 1), round(y, 1)] for x, y in r] for r in rects],
        })  # fmt: skip
    return out


def stale(models: Path, doc: dict[str, Any]) -> list[str]:
    """The members that changed since the arrangement was made (its cover should be rebuilt)."""
    out = []
    for m in doc.get("members", []):
        now = version(models, m["model_id"])
        then = m.get("version") or {}
        if now.get("model_glb") != then.get("model_glb"):
            out.append(m["model_id"])
    return out


def outline(models: Path, model_id: str) -> dict[str, Any]:
    """A member's footprint seen from above (mm, centred like `furniture`): for the page."""
    import shapely

    m = furniture(models, model_id)
    tri = m.vertices[m.faces][:, :, :2]
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    big = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) > 1.0  # param-ok: mm², not edge-on
    foot = shapely.union_all([shapely.Polygon(t) for t in tri[big]])
    foot = foot.buffer(CLOSE_MM).buffer(-CLOSE_MM).simplify(CLOSE_MM)
    polys = list(getattr(foot, "geoms", [foot]))
    rings = [[[round(float(x), 1), round(float(y), 1)] for x, y in p.exterior.coords]
             for p in polys if p.area > 1]  # fmt: skip
    return {"model_id": model_id, "size_mm": [round(float(x), 1) for x in m.extents],
            "outline_mm": rings}  # fmt: skip


# ---- zip sets (ADR-169) ---------------------------------------------------------------------
#
# An arrangement's kind: "cover" (one cover over every member, ADR-089: the default, and every
# arrangement.json without the key) or "zip" (each member keeps its own cover; covers with open
# sides, `features.connect_sides`, are zipped together where two open sides meet, by a double
# zipper: a part, not a piece to cut). A zip set builds no cover and has no cut file of its own:
# it is its members, placed, with their connections.

KINDS = ("cover", "zip")
ZIP_FILE = "finished.json"  # a member's open sides are its export's `openings`
MM_PER_CM = 10.0  # param-ok: unit conversion


def kind_of(doc: dict[str, Any]) -> str:
    """An arrangement's kind; one written before ADR-169 is one cover over everything."""
    k = str(doc.get("kind") or "cover")
    return k if k in KINDS else "cover"


def openings_of(models: Path, model_id: str) -> list[dict[str, Any]]:
    """A model's open sides, from its finished.json (none when it has none or no export); each
    with the cover's zip-set groups as cover.json has them now (`connect.groups_of`): `groups`,
    and `group` (the first, "" for none) for readers that know one."""
    from coverengine import connect

    path = models / model_id / ZIP_FILE
    if not path.is_file():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return []
    ops = [o for o in doc.get("openings") or [] if o.get("plan_mm")]
    groups = connect.groups_of(models / model_id) if ops else []
    return [{**o, "groups": groups, "group": groups[0] if groups else ""} for o in ops]


def _placing(mesh: trimesh.Trimesh, m: Member) -> Any:
    """The map from the furniture's centred frame (`furniture`) to its place in the plan, as
    `placed` puts it: mirrored, turned, its plan box's middle at (x_mm, y_mm)."""
    a = math.radians(m.rot_deg)
    rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    flip = np.array([-1.0 if m.mirror else 1.0, 1.0])
    v = (np.asarray(mesh.vertices[:, :2], dtype=np.float64) * flip) @ rot.T
    shift = np.array([m.x_mm, m.y_mm]) - (v.min(axis=0) + v.max(axis=0)) / 2

    def xf(p: Any) -> Any:
        return (np.asarray(p, dtype=np.float64) * flip) @ rot.T + shift

    return xf


def _model_centre(models: Path, model_id: str) -> Any:
    """Where `furniture` puts the model's frame: its plan box's middle, to take off."""
    loaded = trimesh.load(models / model_id / "model.glb", force="mesh")
    if not isinstance(loaded, trimesh.Trimesh):
        raise CoverError(f"{model_id}: its furniture is empty")
    v = np.asarray(loaded.vertices, dtype=np.float64) * M_TO_MM
    xy = np.column_stack([v[:, 0], -v[:, 2]])
    return (xy.min(axis=0) + xy.max(axis=0)) / 2


@dataclass
class PlacedSide:
    """One open side of a member as it stands in the plan: its hem line from `a` to `b`,
    counter-clockwise round its own cover (the cover on the left)."""

    member: int
    piece: str
    a: Any
    b: Any
    opening: dict[str, Any]
    mirror: bool


def placed_openings(models: Path, members: list[Member],
                    cache: dict[str, Any] | None = None) -> list[PlacedSide]:  # fmt: skip
    """Every member's open sides, placed in the plan (the members' frame, x_mm and y_mm)."""
    cache = {} if cache is None else cache
    out = []
    for k, m in enumerate(members):
        ops = openings_of(models, m.model_id)
        if not ops:
            continue
        if m.model_id not in cache:
            cache[m.model_id] = (furniture(models, m.model_id),
                                 _model_centre(models, m.model_id))  # fmt: skip
        mesh, centre = cache[m.model_id]
        xf = _placing(mesh, m)
        for o in ops:
            p0, p1 = (xf(np.asarray(p, dtype=np.float64) - centre) for p in o["plan_mm"])
            if m.mirror:  # mirrored, the line runs the other way round the cover
                p0, p1 = p1, p0
            out.append(PlacedSide(k, str(o["piece"]), p0, p1, o, m.mirror))
    return out


def _angle(p: PlacedSide) -> float:
    d = p.b - p.a
    return math.degrees(math.atan2(float(d[1]), float(d[0])))


def zip_snap(models: Path, members: list[Member], i: int, params: Any) -> Member:
    """Member i, dropped near another, put open side to open side on the real hem lines: turned
    so its open side's hem line lies on the other's in the opposite direction, no gap (S46 into
    S46 continues the arc). It goes to the other members' open side nearest to any of its own
    (their middles within `connect.snap_mm`); which of its own goes there is one that takes a
    double zipper with it, else the nearest: it is turned anyway. Its mirror is kept."""
    from coverengine import connect

    if not 0 <= i < len(members):
        raise CoverError(f"no member {i + 1}")
    cache: dict[str, Any] = {}
    placed = placed_openings(models, members, cache)
    mine = [p for p in placed if p.member == i]
    if not mine:
        raise CoverError(f"{members[i].model_id} has no open sides (features.connect_sides)")
    reach = float(params["connect.snap_mm"])

    def gap(p: PlacedSide, q: PlacedSide) -> float:
        return float(np.linalg.norm((p.a + p.b) / 2 - (q.a + q.b) / 2))

    others = [q for q in placed if q.member != i]
    near = [(min(gap(p, q) for p in mine), q) for q in others]
    near = [(d, q) for d, q in near if d <= reach]
    if not near:
        who = members[i].model_id
        raise CoverError(f"no open side within {reach / MM_PER_CM:g} cm of {who}'s")
    # where it was dropped says which open side it goes to; which of its own open sides goes
    # there is the one that takes a double zipper (it is turned anyway), else the nearest
    q = min(near, key=lambda x: x[0])[1]
    p = min(mine, key=lambda p: (not connect.matches(q.opening, p.opening, params, q.mirror,
                                                     p.mirror)[0], gap(p, q)))  # fmt: skip
    return _put(models, members, i, p, q, cache)


def _put(models: Path, members: list[Member], i: int, p: PlacedSide, q: PlacedSide,
         cache: dict[str, Any]) -> Member:  # fmt: skip
    """Member i turned and moved so its open side `p` lies on `q` in the opposite direction."""
    m = Member(**asdict(members[i]))
    m.rot_deg = round((m.rot_deg + _angle(q) + 180.0 - _angle(p)) % 360.0, 4)
    moved = [*members[:i], m, *members[i + 1 :]]
    turned = next(x for x in placed_openings(models, moved, cache)
                  if x.member == i and x.piece == p.piece)  # fmt: skip
    delta = q.b - turned.a  # its start on the other's end: the two lines lie on each other
    m.x_mm = round(m.x_mm + float(delta[0]), 3)
    m.y_mm = round(m.y_mm + float(delta[1]), 3)
    return m


def zip_attach(models: Path, members: list[Member], i: int, params: Any) -> Member:
    """Member i, just added to a zip set, put against a free open side of the others wherever
    it was placed (owner, 4 Dec 2026: "het vastklikken is makkelijker, je kunt ze dan altijd
    verschuiven"): the newest member's free open sides first, one that takes a double zipper
    with one of i's own; else the newest free side, turned anyway. Three S46 added in a row
    make the arc. A side is free when no other member's open side touches it."""
    from coverengine import connect

    if not 0 <= i < len(members):
        raise CoverError(f"no member {i + 1}")
    cache: dict[str, Any] = {}
    placed = placed_openings(models, members, cache)
    mine = [p for p in placed if p.member == i]
    if not mine:
        raise CoverError(f"{members[i].model_id} has no open sides (features.connect_sides)")
    fam = zip_family(models, members)
    if fam["problem"]:  # one family per set (owner, 9 Dec 2026): never zipped on
        raise CoverError(f"a zip set is one family: {fam['problem']}")
    tol = float(params["connect.touch_mm"])

    def touching(q: PlacedSide, r: PlacedSide) -> bool:
        return bool(np.linalg.norm(q.a - r.b) <= tol and np.linalg.norm(q.b - r.a) <= tol)

    others = [q for q in placed if q.member != i]
    free = [
        q
        for q in others
        if not any(r.member not in (q.member, i) and touching(q, r) for r in others)
    ]
    if not free:
        raise CoverError("no free open side to put it against")
    free.sort(key=lambda q: -q.member)  # the newest first, each member's sides in their order
    for q in free:
        fits = [
            p for p in mine if connect.matches(q.opening, p.opening, params, q.mirror, p.mirror)[0]
        ]
        if fits:
            return _put(models, members, i, fits[0], q, cache)
    return _put(models, members, i, mine[0], free[0], cache)


def member_groups(models: Path, members: list[Member]) -> list[list[str]]:
    """Each member's zip-set groups, read live from its cover.json (`connect.groups_of`)."""
    from coverengine import connect

    return [connect.groups_of(models / m.model_id) for m in members]


def zip_family(models: Path, members: list[Member], wanted: str | None = None) -> dict[str, Any]:
    """A zip set's family as its members stand (owner, 9 Dec 2026: one family per set):
    `families` every member shares (the choice when there is more than one), `family` the one
    it is (`wanted` when every member is in it) or "" with `problem` saying which member is off."""
    from coverengine import connect

    gs = member_groups(models, members)
    out: dict[str, Any] = {"families": connect.set_families(gs), "family": "", "problem": ""}
    if not members:
        return out
    try:
        out["family"] = connect.set_family(gs, [m.model_id for m in members], wanted)
    except ValueError as exc:
        out["problem"] = str(exc)
    return out


def zip_connections(models: Path, members: list[Member], params: Any) -> dict[str, Any]:
    """The connections of a zip set, made for every two open sides that touch: their hem lines
    lie on each other in opposite directions, both ends within `connect.touch_mm`. Each is the
    ADR-167 connection with the pieces named (`a.piece`, `b.piece`), its ends the joint along
    the hem; `connector` is the double zipper (`connect.connector`) when the two take one, else
    `refused` says why. Also every open side as placed, connected or not."""
    from coverengine import connect

    tol = float(params["connect.touch_mm"])
    placed = placed_openings(models, members)
    out: list[dict[str, Any]] = []
    for x, p in enumerate(placed):
        for q in placed[x + 1 :]:
            if p.member == q.member:
                continue
            if np.linalg.norm(p.a - q.b) > tol or np.linalg.norm(p.b - q.a) > tol:
                continue
            item: dict[str, Any] = {
                "id": f"c{len(out) + 1}",
                "type": connect.DOUBLE,
                "a": {"member": p.member, "piece": p.piece,
                      "x_mm": round(float(p.a[0]), 1), "y_mm": round(float(p.a[1]), 1)},
                "b": {"member": q.member, "piece": q.piece,
                      "x_mm": round(float(p.b[0]), 1), "y_mm": round(float(p.b[1]), 1)},
                "joint_mm": round(float(np.linalg.norm(p.b - p.a)), 1),
            }  # fmt: skip
            try:
                c = connect.connector(p.opening, q.opening, params, p.mirror, q.mirror)
                item["length_mm"] = c["length_mm"]
                item["connector"] = c
            except CoverError as exc:
                item["length_mm"] = float(p.opening["length_mm"])
                item["refused"] = str(exc)
            out.append(item)
    ends = {(c[e]["member"], c[e]["piece"]) for c in out for e in ("a", "b")}
    sides = [{"member": p.member, "piece": p.piece,
              "a": [round(float(v), 1) for v in p.a], "b": [round(float(v), 1) for v in p.b],
              "length_mm": p.opening["length_mm"], "connected": (p.member, p.piece) in ends}
             for p in placed]  # fmt: skip
    return {"connections": out,
            "connectors": [c["connector"] for c in out if "connector" in c],
            "open_sides": sides}  # fmt: skip


def zip_view(models: Path, members: list[Member], params: Any,
             family: str | None = None) -> dict[str, Any]:  # fmt: skip
    """`zip_connections` with the set's family (`zip_family`) beside: what the page shows."""
    return {**zip_connections(models, members, params), **zip_family(models, members, family)}


def write_zip(models: Path, model_id: str, name: str, members: list[Member],
              params: Any, family: str | None = None) -> dict[str, Any]:  # fmt: skip
    """A zip set's arrangement.json: the members (each keeps its own cover), their places, its
    family (`zip_family`: every member in it, refused otherwise) and the connections made
    where open sides touch. No furniture is joined and no cover built."""
    if not members:
        raise CoverError("an arrangement needs at least one member")
    for m in members:
        if not openings_of(models, m.model_id):
            raise CoverError(f"{m.model_id} has no open sides: a zip set needs covers with open "
                             "sides (features.connect_sides)")  # fmt: skip
    fam = zip_family(models, members, family)
    if fam["problem"]:
        raise CoverError(f"a zip set is one family: {fam['problem']}")
    made = zip_connections(models, members, params)
    doc: dict[str, Any] = {
        "format_version": 1, "kind": "zip", "id": model_id, "name": name,
        "family": fam["family"],
        "members": [{**asdict(m), "version": version(models, m.model_id)} for m in members],
        **made, "time": time.time(),
    }  # fmt: skip
    out = models / model_id
    out.mkdir(parents=True, exist_ok=True)
    save(out, doc)
    return doc


# ---- a zip set in 3D (owner, 4 Dec 2026; Rick, 10 Dec 2026; ADR-181) ------------------------
#
# "hoe moeten we anders weten hoe het er 3d uitziet": a zip set builds no model of its own, so
# its 3D view shows each member's own furniture and cover, each moved where the plan puts it,
# and the double zippers along the joints. Every GLB a model has (model.glb, preview.glb,
# panels.glb, drape.glb) is in the same frame: glTF, metres, Y up, the canonical model's mm Z up
# under it. One 4x4 per member therefore places all of them. The zippers run along each open
# side's own 3D run (finished.json `run_3d_mm`, ADR-180), placed with the same map.

COVER_FILES = ("panels.glb", "drape.glb", "preview.glb")  # what may show of a member's cover
SCENE_FILES = ("model.glb", *COVER_FILES)
LABEL_ABOVE_MM = 150.0  # param-ok: layout, a member's number this far above its furniture
MATRIX_DECIMALS = 6  # param-ok: the 4x4's entries (metres) to a thousandth of a mm
HEM_END_MM = 0.5  # param-ok: the profile's hem ends where its length reaches hem_mm less this


def _ground(models: Path, model_id: str) -> tuple[Any, float]:
    """The model's plan box middle (as `_model_centre`) and its lowest point (mm), which
    `furniture` takes off so it stands on the ground."""
    loaded = trimesh.load(models / model_id / "model.glb", force="mesh")
    if not isinstance(loaded, trimesh.Trimesh) or not len(loaded.vertices):
        raise CoverError(f"{model_id}: its furniture is empty")
    v = np.asarray(loaded.vertices, dtype=np.float64) * M_TO_MM
    xy = np.column_stack([v[:, 0], -v[:, 2]])
    return (xy.min(axis=0) + xy.max(axis=0)) / 2, float(v[:, 1].min())


def plan_matrix(mesh: trimesh.Trimesh, m: Member, centre: Any, zmin: float) -> Any:
    """The 4x4 that takes a point of the member's own model (mm, Z up) to its place in the zip
    set's plan (mm, Z up), as `placed` and `_placing` put it: mirrored, turned, moved."""
    xf = _placing(mesh, m)
    a = math.radians(m.rot_deg)
    rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
    lin = rot @ np.diag([-1.0 if m.mirror else 1.0, 1.0])  # mirror first, then turn
    shift = np.asarray(xf(np.zeros(2)))
    plan = np.eye(4)
    plan[:2, :2] = lin
    plan[:2, 3] = shift - lin @ np.asarray(centre, dtype=np.float64)
    plan[2, 3] = -zmin
    return plan


def scene_matrix(mesh: trimesh.Trimesh, m: Member, centre: Any, zmin: float) -> Any:
    """The 4x4 that takes a member's own GLB (metres, Y up) to its place in the zip set's 3D
    view (metres, Y up): glTF to mm, `plan_matrix`, mm to the view."""
    gltf_to_mm = np.array([[M_TO_MM, 0, 0, 0], [0, 0, -M_TO_MM, 0], [0, M_TO_MM, 0, 0],
                           [0, 0, 0, 1]])  # fmt: skip
    mm_to_view = np.array([[1 / M_TO_MM, 0, 0, 0], [0, 0, 1 / M_TO_MM, 0],
                           [0, -1 / M_TO_MM, 0, 0], [0, 0, 0, 1]])  # fmt: skip
    return mm_to_view @ plan_matrix(mesh, m, centre, zmin) @ gltf_to_mm


def hem_height(models: Path, model_id: str) -> float:
    """The cover's hem above the model's ground (hull.json), 0 when not known."""
    try:
        doc = json.loads((models / model_id / "hull.json").read_text(encoding="utf-8"))
        return float((doc.get("hem") or {}).get("height_mm") or 0.0)
    except (OSError, ValueError, TypeError, AttributeError):
        return 0.0


def profile_line(p: PlacedSide, hem_z: float) -> list[list[float]]:
    """An open side's zipper run in the plan (mm, Z up) without its 3D run: its profile's run
    (everything but the hem) stood up on the hem line from p.a to p.b, as a wall stands on
    its hem; a hem curved in plan is drawn on its chord. Only for a cover whose 3D pieces are
    not at hand (ADR-180 gives the run itself)."""
    from coverengine import connect

    o = p.opening
    prof = connect.seen_from_outside(o, p.mirror)
    hem = float(o["hem_mm"]) or 1.0
    # the profile is hem first (hem_mm long), then the run back to its start
    seg = np.linalg.norm(np.diff(np.asarray(o["profile_mm"], dtype=np.float64), axis=0), axis=1)
    acc = np.concatenate([[0.0], np.cumsum(seg)])
    end = int(np.searchsorted(acc, hem - HEM_END_MM))
    run = np.vstack([prof[end:], prof[:1]])
    u = (np.asarray(p.b) - np.asarray(p.a)) / hem  # the flat hem's mm onto the plan's chord
    return [[round(float(v), 1) for v in (*(np.asarray(p.a) + u * x), hem_z + y)]
            for x, y in run]  # fmt: skip


def _runs_of(models: Path, model_id: str) -> dict[str, list[list[float]]]:
    """A model's open sides' 3D runs by piece (zippers.json's, never written here: the GET of a
    saved set stays read-only)."""
    from coverengine import connect

    doc = connect.zippers_doc(models / model_id, write=False) or {}
    return {z["piece"]: z["run_3d_mm"] for z in doc.get("zippers") or []}


def zip_scene(models: Path, members: list[Member], params: Any) -> dict[str, Any]:
    """A zip set as its 3D view shows it: per member its files (furniture and whichever cover
    files it has), the 4x4 that places them (row by row, the view's frame: metres, Y up) and
    where its number goes (`label_mm`); per connection the double zipper's run along the joint
    and per free open side its own zipper's run (`run_mm`, the plan's mm, Z up): each open
    side's 3D run (ADR-180) placed as its member, else its profile stood up on its hem line."""
    made = zip_connections(models, members, params)
    cache: dict[str, Any] = {}
    placed_sides = {(p.member, p.piece): p for p in placed_openings(models, members, cache)}
    out = []
    plans: list[Any] = []
    ground: dict[str, tuple[Any, float]] = {}
    runs: dict[str, dict[str, list[list[float]]]] = {}
    for k, m in enumerate(members):
        if m.model_id not in cache:
            cache[m.model_id] = (furniture(models, m.model_id),
                                 _model_centre(models, m.model_id))  # fmt: skip
        if m.model_id not in ground:
            ground[m.model_id] = _ground(models, m.model_id)
            runs[m.model_id] = _runs_of(models, m.model_id)
        mesh = cache[m.model_id][0]
        centre, zmin = ground[m.model_id]
        plans.append(plan_matrix(mesh, m, centre, zmin))
        d = models / m.model_id
        files = [f for f in SCENE_FILES if (d / f).is_file()]
        mat = scene_matrix(mesh, m, centre, zmin)
        label = [m.x_mm, m.y_mm, float(mesh.extents[2]) + LABEL_ABOVE_MM]
        out.append({"member": k, "model_id": m.model_id, "files": files,
                    "stamp": int(max((d / f).stat().st_mtime for f in files)) if files else 0,
                    "matrix": [round(float(x), MATRIX_DECIMALS) for x in mat.ravel()],
                    "label_mm": [round(float(v), 1) for v in label]})  # fmt: skip

    def line(member: int, piece: str) -> list[list[float]]:
        model_id = members[member].model_id
        run = runs[model_id].get(piece)
        if run:
            pts = np.asarray(run, dtype=np.float64)
            moved = pts @ plans[member][:3, :3].T + plans[member][:3, 3]
            return [[round(float(v), 1) for v in q] for q in moved]
        zmin = ground[model_id][1]
        return profile_line(placed_sides[(member, piece)], hem_height(models, model_id) - zmin)

    zips = []
    for c in made["connections"]:
        zips.append({"id": c["id"], "a": c["a"]["member"], "b": c["b"]["member"],
                     "refused": c.get("refused"), "length_mm": c.get("length_mm"),
                     "run_mm": line(c["a"]["member"], c["a"]["piece"])})  # fmt: skip
    free = [{"member": s["member"], "piece": s["piece"], "run_mm": line(s["member"], s["piece"])}
            for s in made["open_sides"] if not s["connected"]]  # fmt: skip
    return {"members": out, "zippers": zips, "open_sides": free}


def zip_sets_of(models: Path, model_id: str) -> list[dict[str, Any]]:
    """The saved zip sets a cover is a member of (its Desk card's "Zip set in 3D"), in id
    order: id, name, family, the members as placed and how many connections."""
    out = []
    for f in sorted(models.glob(f"*/{ARRANGEMENT_JSON}")):
        try:
            doc = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or kind_of(doc) != "zip":
            continue
        members = [
            Member.of(m)
            for m in doc.get("members") or []
            if isinstance(m, dict) and m.get("model_id")
        ]
        if not any(m.model_id == model_id for m in members):
            continue
        out.append({"id": f.parent.name, "name": str(doc.get("name") or f.parent.name),
                    "family": str(doc.get("family") or ""),
                    "members": [asdict(m) for m in members],
                    "connections": len(doc.get("connections") or [])})  # fmt: skip
    return out
