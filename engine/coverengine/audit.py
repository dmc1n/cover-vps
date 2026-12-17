"""`cover audit`: a fixed check of a calculated cover, and a second opinion from the AI (ADR-042).

The program measures, for each model:

- complete: every step's files are there and newer than the cover surface (a step that failed
  leaves older files behind, which must not count);
- furniture inside: points spread over the furniture above the hem all lie inside the cover;
- balloons: a table has at least one balloon under its cover;
- symmetric: a mirror-symmetric piece of furniture has a mirror-symmetric cover;
- water: the cover sheds water;
- pieces: the grade (stretch, seams, roll width, air vents) and no scrap pieces; a piece too
  short for a vent while its side keeps one is a note, not a fault (ADR-155);
- drape: once the cover was dropped over the furniture, not too many folds, no deep sag;
- slivers: no piece narrower than seams.min_piece_width_mm (ADR-055); a top that would fit
  the roll in one piece with folds is noted.
- gentle folds: a box cover has no seam between two pieces on the same side that meet at a fold
  of at most seams.fold_join_max_deg and would fit the roll together (Rens, 8 Oct 2026; ADR-099);
  pieces given by hand (box_shape.json) are kept as drawn; a drawing cover has no seam inside
  one flat face (seams.flat_split_max_deg; Rens on D1/D2, 9 Oct 2026; ADR-131).
- vents: the drawing's number, round every side of the cover, none high up a wall (ADR-101);
- open sides: each piece named in `features.connect_sides` is a wall with its hem at the
  cover's lower end, and the export made it an opening (zip sets, ADR-169);
- plan: an arrangement built to follow its pieces lies, seen from above, within the pieces plus
  the clearance: no diagonal across an open corner (ADR-095).
- outline: a box cover seen from above: no chair space round a chair; round furniture has a
  round cover; where the box's straight sides stand far beyond the furniture's outline, the
  walls follow it (ADR-107).

Then, with `--ai`, the AI gets three straight views (front, side, top: the furniture in grey,
the cover in see-through blue, furniture outside the cover in red), the product photo and the
measured facts, and gives its own verdict. Both go into `audit.json`; the views into
`audit.png`.
"""

from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import trimesh
from numpy.typing import NDArray

from coverengine.catalogue import grade, info
from coverengine.io.model_io import load_model
from coverengine.params import EffectiveParams

Array = NDArray[np.float64]
AUDIT_JSON, AUDIT_PNG = "audit.json", "audit.png"
SAMPLES = 20000  # param-ok: points spread over the furniture
OUTSIDE_MM = 3.0  # param-ok: a furniture point further than this outside the cover is outside
MIRROR_MM = 30.0  # param-ok: a symmetric cover mirrored lies within this of itself (95 %); the
# furniture itself counts as symmetric within 25 mm (hull/box.py SYMMETRY_MM)
MIRROR_PCT = 95  # param-ok: share of points
SCRAP_M2 = 0.02  # param-ok: a piece smaller than this is scrap
STEP_FILES = ("panels.json", "pattern.json", "finished.json", "cut.dxf")
VIEW_IN = (9.0, 3.2)  # param-ok: picture size (inches)
VIEW_DPI = 110  # param-ok: picture resolution
MM_PER_CM = 10.0  # param-ok: unit conversion
TITLE_PT = 8  # param-ok: display
PERCENT = 100.0  # param-ok: ratio to percent
GREY, BLUE, RED = "#7d828c", "#1f5fbf", "#e0302a"  # param-ok: display colours
PALE = "#cfe0f7"  # param-ok: display colour (the cover's area)
PAD_SHARE = 0.03  # param-ok: display margin
VIEW_GRID_MM = 0.1  # param-ok: the picture's outline snapped this fine when GEOS trips
ON_TOP = 10  # param-ok: drawing order (red dots over everything)
SHORT_SIDE = 1.05  # param-ok: a seam this close to a piece's width runs along its short side
HALF = 0.5  # param-ok: a winding number above a half is inside


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"check": name, "ok": bool(ok), "detail": detail}


def _furniture_above(model_dir: Path, hem: float) -> trimesh.Trimesh:
    m = load_model(model_dir)
    return trimesh.intersections.slice_mesh_plane(
        m, plane_normal=[0.0, 0.0, 1.0], plane_origin=[0.0, 0.0, hem], cap=False
    )


def outside(furniture: trimesh.Trimesh, cover: trimesh.Trimesh) -> tuple[Array, Array]:
    """Points on the furniture and how far each lies outside the cover (mm; <= 0 inside)."""
    import igl

    pts, _ = trimesh.sample.sample_surface(furniture, SAMPLES, seed=0)
    pts = np.vstack([pts, furniture.vertices])
    v, f = np.asarray(cover.vertices, np.float64), np.asarray(cover.faces, np.int64)
    d2, face, near = igl.point_mesh_squared_distance(np.asarray(pts, np.float64), v, f)
    by_face = np.einsum("ij,ij->i", pts - near, cover.face_normals[face]) > 0
    # the angle-weighted normal of the nearest feature as well: the nearest face's normal alone
    # calls a point deep inside "outside" next to an inner (reflex) corner of the cover (a cover
    # that follows a bay, ADR-107); either alone can slip at the open hem, so a point is outside
    # only when both say so
    signed, _, _, _ = igl.signed_distance(
        np.asarray(pts, np.float64), v, f, sign_type=igl.SIGNED_DISTANCE_TYPE_PSEUDONORMAL
    )
    out = by_face & (np.asarray(signed) > 0)
    closed = _capped(cover)
    if closed is not None and out.any():  # the last word: the cover closed at the hem
        w = igl.winding_number(
            np.asarray(closed.vertices, np.float64),
            np.asarray(closed.faces, np.int64),
            np.asarray(pts[out], np.float64),
        )
        out[np.flatnonzero(out)[np.abs(np.asarray(w)) > HALF]] = False
    return pts, np.where(out, np.sqrt(d2), -np.sqrt(d2))


def _capped(cover: trimesh.Trimesh) -> trimesh.Trimesh | None:
    """The cover closed by a flat cap over its hem (when the hem is one level loop)."""
    from manifold3d import triangulate

    try:
        loops = trimesh.Trimesh(cover.vertices, cover.faces, process=True).outline()
        rings = [loops.vertices[e.points] for e in loops.entities]
        z = np.concatenate([r[:, 2] for r in rings])
        if np.ptp(z) > 1.0:  # param-ok: a level hem (mm)
            return None
        tris = np.asarray(triangulate([r[:-1, :2] for r in rings]), np.int64)
        flat = np.vstack([r[:-1] for r in rings])
        cap = trimesh.Trimesh(flat, tris, process=False)
        both = trimesh.util.concatenate([trimesh.Trimesh(cover.vertices, cover.faces), cap])
        trimesh.repair.fix_normals(both)
        return both if isinstance(both, trimesh.Trimesh) else None
    except Exception:  # noqa: BLE001 - no cap: the two signs decide
        return None


def mirror_gap(cover: trimesh.Trimesh, axis: int, mid: float) -> float:
    """How far (95 %) the mirrored cover lies from the cover itself (mm)."""
    import igl

    v = np.asarray(cover.vertices, np.float64).copy()
    v[:, axis] = 2 * mid - v[:, axis]
    d2, _, _ = igl.point_mesh_squared_distance(
        v, np.asarray(cover.vertices, np.float64), np.asarray(cover.faces, np.int32)
    )
    return float(np.percentile(np.sqrt(d2), MIRROR_PCT))


def views(furniture: trimesh.Trimesh, cover: trimesh.Trimesh, bad: Array, out: Path) -> Path:
    """Three straight views: the cover as a light blue area with a dark blue outline, the
    furniture solid grey on top of it, furniture outside the cover in red. Grey beyond the blue
    outline is furniture sticking out."""
    import shapely
    from matplotlib.collections import PolyCollection
    from matplotlib.figure import Figure

    fig = Figure(figsize=VIEW_IN, dpi=VIEW_DPI)
    views_ = (
        ("looking along y (x across)", 0, 2),
        ("looking along x (y across)", 1, 2),
        ("from above", 0, 1),
    )
    for k, (title, a, b) in enumerate(views_):
        ax = fig.add_subplot(1, 3, k + 1)
        ctri = cover.vertices[cover.faces][:, :, [a, b]]
        ax.add_collection(PolyCollection(list(ctri), facecolors=PALE, edgecolors="none"))
        ftri = furniture.vertices[furniture.faces][:, :, [a, b]]
        ax.add_collection(PolyCollection(list(ftri), facecolors=GREY, edgecolors="none"))
        shapes = [shapely.Polygon(t) for t in ctri]
        shapes = [g for g in shapes if g.is_valid and g.area > 0]
        try:
            area = shapely.union_all(shapes)
        except shapely.errors.GEOSException:  # many near-coincident slivers (C28's rim, ADR-142)
            area = shapely.union_all(shapes, grid_size=VIEW_GRID_MM)
        for poly in getattr(area, "geoms", [area]):
            if hasattr(poly, "exterior"):
                x, y = poly.exterior.xy
                ax.plot(x, y, color=BLUE, linewidth=1.4)
        if len(bad):
            ax.scatter(bad[:, a], bad[:, b], s=3, c=RED, zorder=ON_TOP)
        allv = np.vstack([furniture.vertices, cover.vertices])
        pad = float(np.ptp(allv, axis=0).max()) * PAD_SHARE
        ax.set_xlim(allv[:, a].min() - pad, allv[:, a].max() + pad)
        ax.set_ylim(allv[:, b].min() - pad, allv[:, b].max() + pad)
        ax.set_aspect("equal")
        ax.set_title(title, fontsize=TITLE_PT)
        ax.axis("off")
    fig.tight_layout()
    fig.savefig(out, dpi=VIEW_DPI, metadata={"Software": None})
    return out


def drape_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """When the cover has been dropped over the furniture (cover drape, ADR-056): not too many
    folds, and no deep sag on top where water would stand."""
    path = model_dir / "drape.json"
    if not path.is_file():
        return []
    d = json.loads(path.read_text(encoding="utf-8"))
    folds, sag = float(d["fold_share_pct"]), float(d["max_sag_mm"]) / MM_PER_CM
    most = float(params["drape.max_fold_share_pct"])
    deepest = float(params["drape.max_sag_cm"])
    problems = []
    if folds > most:
        problems.append(f"folds on {folds:g} % of the cover (more than {most:g} %)")
    if sag > deepest:
        problems.append(f"the top sags {sag:.0f} cm where nothing holds it (water)")
    wet = d.get("wet") or {}  # the rain on the cover as it lies (ADR-057)
    if float(wet.get("pond_volume_l", 0.0)) > float(params["drape.max_pond_l"]):
        problems.append(f"{wet['pond_volume_l']} l of rain stays on it in {wet['ponds']} pond(s)")
    ai = (d.get("ai") or {}).get("verdict")
    detail = "; ".join(problems) or f"folds on {folds:g} %, sags at most {sag:.0f} cm"
    return [_check("drape", not problems, detail + (f"; AI: {ai}" if ai else ""))]


def sliver_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """No piece narrower than seams.min_piece_width_mm; and a top in several pieces that lie flat
    together within the roll is noted (one piece with folds, seams.fold_merge; ADR-055)."""
    path = model_dir / "pattern.json"
    if not path.is_file():
        return []
    panels = json.loads(path.read_text(encoding="utf-8"))["panels"]
    least = float(params["seams.min_piece_width_mm"])
    thin = [f"{p['name']} {p['flat_width_mm'] / MM_PER_CM:.1f} cm" for p in panels
            if p["flat_width_mm"] < least]  # fmt: skip
    hull = json.loads((model_dir / "hull.json").read_text(encoding="utf-8"))
    drawn = hull.get("top") == "given"  # the owner's drawing: its strips are as drawn
    out = [_check("slivers", drawn or not thin,
                  ("narrower than " + f"{least / MM_PER_CM:g} cm: " + ", ".join(thin)) if thin
                  else f"no piece narrower than {least / MM_PER_CM:g} cm")]  # fmt: skip
    tops = [p for p in panels if p["name"].startswith("top")]
    roll = float(params["roll.usable_width_mm"])
    together = sum(p["flat_width_mm"] for p in tops)
    if len(tops) > 1 and together <= roll and not drawn:
        out.append(_check("top pieces", True, f"the top is {len(tops)} pieces, together "
                          f"{together / MM_PER_CM:.0f} cm wide: one piece with folds would fit "
                          "the roll (seams.fold_merge, on request)"))  # fmt: skip
    return out


def fold_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """A box cover: no seam between two pieces on the same side (top or skirt) whose faces meet
    at a fold of at most seams.fold_join_max_deg, when the two would fit the roll together:
    those lie flat as one piece with a fold line (Rens, 8 Oct 2026, ADR-099). A drawing cover:
    no seam inside one flat face (at most seams.flat_split_max_deg), ADR-131."""
    limit = float(params["seams.fold_join_max_deg"])
    cut_path, npz = model_dir / "panels.json", model_dir / "panels.npz"
    if limit <= 0 or not cut_path.is_file() or not npz.is_file():
        return []
    hull = json.loads((model_dir / "hull.json").read_text(encoding="utf-8"))
    if hull.get("top") == "given":
        # a drawing cover: only a flat wall split in two (Rens on D1/D2, 9 Oct 2026: the front
        # wall cut at the skirt height though it is one plane; ADR-131). The top's seams are the
        # drawing's own (ADR-097), so only the walls are looked at
        limit = float(params["seams.flat_split_max_deg"])
        if limit <= 0:
            return []
    elif hull.get("top") != "box":
        return []
    if (hull.get("box") or {}).get("chosen_by") == "hand":
        # pieces a person gave corner by corner (box_shape.json, ADR-117): the approver's own
        # layout, a seam across a flat face included (Rens on the Aspen corner, 9 Oct 2026)
        return [
            _check("gentle folds", True, "pieces given by hand (box_shape.json): kept as drawn")
        ]
    plan = (hull.get("box") or {}).get("plan") or hull.get("plan")
    # a round cover: the top is a cone and the skirt a closed band, whose pieces never lie flat
    # as one (ADR-107: at least two sectors, the skirt strips under their seams; ADR-119)
    cone = isinstance(plan, dict) and plan.get("kind") == "round"
    panels = json.loads(cut_path.read_text(encoding="utf-8"))["panels"]
    data = np.load(npz)
    faces = np.asarray(data["original_vertex"])[np.asarray(data["faces"])]
    labels = np.asarray(data["labels"])
    pts = np.zeros((int(faces.max()) + 1, 3))
    pts[np.asarray(data["original_vertex"])] = np.asarray(data["vertices"])
    mesh = trimesh.Trimesh(pts, faces, process=False)
    pairs = np.asarray(mesh.face_adjacency)
    la, lb = labels[pairs[:, 0]], labels[pairs[:, 1]]
    across = la != lb
    n = mesh.face_normals
    angle = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", n[pairs[:, 0]], n[pairs[:, 1]]),
                                         -1.0, 1.0)))  # fmt: skip
    roll = float(params["roll.usable_width_mm"])
    # a piece that bends more than the limit within itself is a curved wall (a follow cover's
    # rounded corner, ADR-107), not flat faces: its facets meet at small angles everywhere, and
    # the seam beside it is a corner seam (Fiave L-part, 9 Oct 2026; ADR-117)
    mean = np.zeros((int(labels.max()) + 1, 3))
    np.add.at(mean, labels, n * mesh.area_faces[:, None])
    mean /= np.maximum(np.linalg.norm(mean, axis=1, keepdims=True), 1e-9)
    spread = np.zeros(len(mean))
    np.maximum.at(spread, labels, np.degrees(np.arccos(np.clip(
        np.einsum("ij,ij->i", n, mean[labels]), -1.0, 1.0))))  # fmt: skip
    flagged = []
    for a, b in {(min(x, y), max(x, y)) for x, y in zip(la[across], lb[across], strict=True)}:
        pa, pb = panels[int(a)], panels[int(b)]
        if pa["region"] != pb["region"] or cone:
            continue
        if hull.get("top") == "given" and pa["region"] != "skirt":
            continue
        if max(spread[int(a)], spread[int(b)]) > limit:
            continue
        sel = across & (((la == a) & (lb == b)) | ((la == b) & (lb == a)))
        fold = float(np.median(angle[sel]))
        ends = np.asarray(mesh.face_adjacency_edges)[sel]
        seam = float(np.linalg.norm(pts[ends[:, 0]] - pts[ends[:, 1]], axis=1).sum())
        wa, wb = float(pa["flat_width_mm"]), float(pb["flat_width_mm"])
        # joined along their short sides the width stays; along their long sides they add up
        joined = max(wa, wb) if seam <= max(wa, wb) * SHORT_SIDE else wa + wb
        if fold <= limit and joined <= roll:
            flagged.append(f"{pa['name']} / {pb['name']} ({fold:.0f} degrees)")
    detail = ("seams where the pieces lie flat together (one piece with a fold): "
              + ", ".join(flagged)) if flagged else (
              f"no seam at a fold of {limit:g} degrees or less")  # fmt: skip
    return [_check("gentle folds", not flagged, detail)]


def plan_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """An arrangement whose cover should follow its members (ADR-095): seen from above, the
    cover lies within the members' rectangles plus the clearance, so no wall runs diagonally
    across an open corner (owner, 7 Oct 2026, the Portofino corner)."""
    from coverengine import arrange

    if not (model_dir / arrange.ARRANGEMENT_JSON).is_file():
        return []
    import shapely

    doc = arrange.read(model_dir)
    chosen = arrange.footprint_of(doc, params)
    cover = load_model(model_dir / "hull.glb")
    tri = np.asarray(cover.vertices)[np.asarray(cover.faces)][:, :, :2]
    plan = shapely.union_all([shapely.Polygon(t) for t in tri if shapely.Polygon(t).area > 1])
    c = float(params["hull.clearance_mm"])  # type: ignore[arg-type]
    rects = [shapely.Polygon(r) for r in arrange.plan_rects(doc)]
    own = shapely.union_all(rects).buffer(c + float(params["arrange.align_mm"]), join_style="mitre")  # type: ignore[arg-type]
    empty = float(plan.difference(own).area) / 1e6
    if chosen != "follow":
        return [_check("plan", True, f"the plan chosen is {chosen}: {empty:.2f} m2 over empty "
                                     "floor, as chosen")]  # fmt: skip
    return [_check("plan", empty < SCRAP_M2,
                   "the cover follows the pieces seen from above" if empty < SCRAP_M2 else
                   f"{empty:.2f} m2 of the cover lies over empty floor (a diagonal across an "
                   "open corner?)")]  # fmt: skip


def open_seam_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """Two pieces meeting along an edge that neither calls a seam: both edges came out as free
    (hem) edges at the same height and of the same length above the cover's bottom, so the cut
    did not join them (S43, 14 Oct 2026: arcs sampled at other angles on the two sides left a
    163 cm gap between the back band and the back wall, and every other check passed)."""
    from scipy.spatial import cKDTree

    npz, pj = model_dir / "panels.npz", model_dir / "panels.json"
    if not npz.is_file() or not pj.is_file():
        return []
    tol = float(params["tolerance.cover_mm"])  # type: ignore[arg-type]
    names = [p["name"] for p in json.loads(pj.read_text(encoding="utf-8"))["panels"]]
    data = np.load(npz)
    v, labels = data["vertices"], data["labels"]
    ov = data["original_vertex"]  # the cut mesh is split along its seams: join it back first
    f = ov[data["faces"]]
    v = np.zeros((int(ov.max()) + 1, 3))
    v[ov] = data["vertices"]
    e = np.sort(np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    owner = np.tile(labels, 3)
    uniq, idx, count = np.unique(e, axis=0, return_index=True, return_counts=True)
    edge, lab = uniq[count == 1], owner[idx[count == 1]]  # the cover's free edges
    mid = v[edge].mean(axis=1)
    up = mid[:, 2] > v[:, 2].min() + tol  # not the bottom hem
    mid, lab = mid[up], lab[up]
    if not len(mid):
        return [_check("open seams", True, "no free edge above the hem")]
    near = cKDTree(mid).query_pairs(tol, output_type="ndarray")
    near = near[lab[near[:, 0]] != lab[near[:, 1]]] if len(near) else near
    pairs = sorted({tuple(sorted((names[int(lab[a])], names[int(lab[b])]))) for a, b in near})
    detail = "every edge above the hem is a seam or a free edge of its own"
    if pairs:
        detail = "pieces touching but not joined: " + ", ".join(f"{a} / {b}" for a, b in pairs)
    return [_check("open seams", not pairs, detail)]


def kink_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """A drawing cover (hull.top: given): no sharp fold inside one piece, sharper than
    seams.piece_kink_max_deg. A piece a person gives is flat or a gently curved surface; a sharp
    fold inside it is a construction error the eye sees as a crease (Rens on S43's nose top,
    15 Oct 2026: "rare knik in paneel top 1"; a triangle folded 62 degrees against its fan)."""
    limit = float(params["seams.piece_kink_max_deg"])
    npz, pj, hj = model_dir / "panels.npz", model_dir / "panels.json", model_dir / "hull.json"
    if limit <= 0 or not npz.is_file() or not pj.is_file() or not hj.is_file():
        return []
    if json.loads(hj.read_text(encoding="utf-8")).get("top") != "given":
        return []
    names = [p["name"] for p in json.loads(pj.read_text(encoding="utf-8"))["panels"]]
    data = np.load(npz)
    labels = np.asarray(data["labels"])
    mesh = trimesh.Trimesh(np.asarray(data["vertices"]), np.asarray(data["faces"]), process=False)
    pairs = np.asarray(mesh.face_adjacency)  # the cut mesh is split at seams: inside pieces only
    if not len(pairs):
        return [_check("kinks", True, "no fold inside a piece")]
    n = mesh.face_normals
    angle = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", n[pairs[:, 0]], n[pairs[:, 1]]),
                                         -1.0, 1.0)))  # fmt: skip
    same = labels[pairs[:, 0]] == labels[pairs[:, 1]]
    # a wall folded round a corner is a skirt strip without a seam there, as built (ADR-102);
    # the tops are looked at. Triangles smaller than the fit tolerance squared have no normal
    # worth the name
    tops = np.array([n.startswith("top") for n in names])[labels]
    big = mesh.area_faces > float(params["tolerance.cover_mm"]) ** 2  # type: ignore[arg-type]
    same &= tops[pairs[:, 0]] & big[pairs[:, 0]] & big[pairs[:, 1]]
    ends = np.asarray(mesh.face_adjacency_edges)
    length = np.linalg.norm(mesh.vertices[ends[:, 0]] - mesh.vertices[ends[:, 1]], axis=1)
    sharp = np.flatnonzero(same & (angle > limit))
    along = np.zeros(int(labels.max()) + 1)  # a crease the eye sees runs some way
    np.add.at(along, labels[pairs[sharp, 0]], length[sharp])
    least = float(params["seams.piece_kink_min_mm"])
    worst: dict[str, float] = {}
    for k in sharp:
        if along[labels[pairs[k, 0]]] < least:
            continue
        name = names[int(labels[pairs[k, 0]])]
        worst[name] = max(worst.get(name, 0.0), float(angle[k]))
    detail = (
        "a sharp fold inside a piece: "
        + ", ".join(
            f"{p} ({a:.0f} degrees over {along[names.index(p)] / MM_PER_CM:.0f} cm)"
            for p, a in sorted(worst.items())
        )
        if worst
        else f"no fold inside a piece sharper than {limit:g} degrees"
    )
    return [_check("kinks", not worst, detail)]


def vent_checks(
    model_dir: Path, params: EffectiveParams, write: bool = True
) -> list[dict[str, Any]]:
    """The air vents (Rens, 8 Oct 2026; ADR-101): the drawing's number; round every side of the
    cover (no side without one while another side has two), the front (inner) walls of an L, U or
    C included unless `features.vent_inner_walls` is off (owner, 9 Oct 2026, ADR-110); none high
    up a wall (a vent hung from a free top edge, upside down, C24)."""
    import math

    from coverengine.finish.finish import (
        arc_position,
        bend_deg,
        has_straight,
        vent_bases,
        vent_walls,
    )
    from coverengine.finish.vents3d import seam_under, vents_doc

    doc = vents_doc(model_dir, write) if (model_dir / "panels.npz").is_file() else None
    if doc is None:
        return []
    vents = doc["vents"]
    panels = json.loads((model_dir / "pattern.json").read_text(encoding="utf-8"))["panels"]
    walls = vent_walls(model_dir, params)
    skip = frozenset() if params["features.vent_inner_walls"] else walls.inner
    bases, _ = vent_bases(panels, params, skip)
    problems = []
    places = [x for x in str(params["features.vent_positions"]).split(",") if x.strip()]
    want = len(places) or int(params["features.vents_total"])
    if want and len(vents) != want:
        problems.append(f"{len(vents)} vents, {want} asked for")
    # the sides: pieces with room for a vent, grouped by the way they face
    cos = math.cos(math.radians(float(params["features.vent_wall_angle_deg"])))  # type: ignore[arg-type]
    count = {n: 0 for n in bases}
    for x in vents:
        count[x["piece"]] = count.get(x["piece"], 0) + 1
    sides: list[list[str]] = []
    for name in sorted(bases, key=lambda n: (-count.get(n, 0), n)):
        f = walls.facing.get(name)
        for side in sides:
            g = walls.facing.get(side[0])
            if f is not None and g is not None and f[0] * g[0] + f[1] * g[1] >= cos:
                side.append(name)
                break
        else:
            sides.append([name])
    per = [sum(count.get(n, 0) for n in s) for s in sides]
    if per and min(per) == 0 and max(per) >= 2 and not places:
        empty = [s[0].removeprefix("skirt-") for s, k in zip(sides, per, strict=True) if not k]
        problems.append("no vent on a side facing like " + ", ".join(empty) + " while another "
                        f"side has {max(per)}")  # fmt: skip
    if params["features.vent_align"] == "bottom" and vents:
        low = float(np.load(model_dir / "panels.npz")["vertices"][:, 2].min())
        reach = (2 * float(params["features.vent_above_hem_mm"])  # type: ignore[arg-type]
                 + float(params["features.vent_min_height_mm"])  # type: ignore[arg-type]
                 + float(params["stitching.allowance_mm"]))  # type: ignore[arg-type]  # fmt: skip
        high = [x["piece"] for x in vents
                if min(c[2] for c in x["corners_mm"]) - low - seam_under(x) > reach]  # fmt: skip
        if high:
            problems.append("high up a wall (upside down?): " + ", ".join(high))
    if vents and not places and not params["features.vent_on_corners"]:
        # Rens, 9 Oct 2026: no vents on rounded corners (ADR-134); a piece that is round all
        # along (a round cover) has no straight stretch to give them
        limit = float(params["features.vent_corner_max_deg"])  # type: ignore[arg-type]
        w = float(params["features.vent_width_mm"])  # type: ignore[arg-type]
        clear = float(params["features.vent_seam_clearance_mm"])  # type: ignore[arg-type]
        corner = []
        for x in vents:
            hem = walls.hems.get(x["piece"])
            if hem is None or "height_line_mm" not in x:
                continue
            at = arc_position(hem[0], np.array(x["height_line_mm"][1]))
            bend = bend_deg(hem[0], at, w / 2 + clear)
            if bend > limit and has_straight(hem[0], w / 2 + clear, limit):
                corner.append(f"{x['piece']} ({bend:.0f}°)")
        if corner:
            problems.append("on a rounded corner: " + ", ".join(corner))
    detail = "; ".join(problems) or (
        f"{len(vents)} vents on {sum(1 for k in per if k)} of {len(sides)} sides, at the "
        + str(params["features.vent_align"])
    )
    return [_check("vents", not problems, detail)]


def open_side_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """Open sides (zip sets, ADR-169): every piece named in `features.connect_sides` is a wall
    whose hem edge reaches the cover's lower end, and the export made it an opening (its zipper
    run in finished.json's `openings`). Nothing on a cover without open sides."""
    from coverengine import connect

    names = connect.open_names(params)
    if not names:
        return []
    try:
        panels = json.loads((model_dir / "pattern.json").read_text(encoding="utf-8"))["panels"]
        fin = json.loads((model_dir / "finished.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return [_check("open sides", False, "no pattern or finished pieces to check")]
    by_name = {p["name"]: p for p in panels}
    made = {o["piece"]: o for o in fin.get("openings") or []}
    bad, good = [], []
    for name in names:
        why = connect.why_not(by_name.get(name), panels, params)
        if why:
            bad.append(f"{name}: {why}")
        elif name not in made:
            bad.append(f"{name}: not an opening in the export (export again)")
        else:
            good.append(f"{name} {made[name]['length_mm'] / MM_PER_CM:.0f} cm of zipper")
    return [_check("open sides", not bad, "; ".join(bad + good))]


def logo_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """The vents' logo (owner, 16 Oct 2026, T1: "het logo zit nu aan de korte kant van de
    airvent maar moet aan de lange kant aan de onderkant van de airvent met het logo omhoog";
    ADR-146): on the hood, centred along its open lower edge (the vent's long bottom side), its
    long side along that edge, the right way up (the hood's top, the edge sewn to the cover,
    above it). Read off finished.json's `logo_mm`, the frame cut.dxf draws; an export without
    it (before ADR-146: the frame on the hood's top edge) fails until exported again."""
    if not params["features.vent_logo"]:
        return []
    try:
        fin = json.loads((model_dir / "finished.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    hoods = [p for p in fin.get("pieces", []) if p.get("name") == "vent-hood"]
    if not hoods:
        return []
    if not all(h.get("logo_mm") for h in hoods):
        why = (
            "no logo frame in finished.json (exported before ADR-146, the logo on the "
            "hood's short top side): export again"
        )
        return [_check("vent logo", False, why)]
    results = [logo_on_long_bottom_side(h) for h in hoods]  # every hood piece
    bad = [why for ok, why in results if not ok]
    return [_check("vent logo", not bad, "; ".join(bad) or results[0][1])]


def hood_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """The vent hood is tapered as on the T1 drawing (Rens/Kevin, Wahab's redraw of 2 Dec 2026,
    owner 11 Dec 2026: "de vents lijken nog niet tapered te zijn op de cut patterns"; ADR-185):
    finished.json's hood outline is the one `finish.hood_outline` gives for this cover's
    parameters, a straight strip at the open lower edge and the sides tapering to the top edge.
    An export before ADR-185 (a rectangle) fails until exported again."""
    try:
        fin = json.loads((model_dir / "finished.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    hoods = [p for p in fin.get("pieces", []) if p.get("name") == "vent-hood"]
    if not hoods:
        return []
    from coverengine.finish.finish import MM_PER_CM as CM
    from coverengine.finish.finish import hood_dims, hood_outline

    want = hood_outline(params)
    bad = []
    for h in hoods:
        try:
            cut = np.asarray(h["cut_mm"], dtype=np.float64)
        except (KeyError, TypeError, ValueError):
            bad.append("the hood's outline is not readable")
            continue
        if cut.shape != want.shape or not np.isfinite(cut).all():
            bad.append(f"{len(cut)} corners, not the tapered hood's {len(want)}: export again")
            continue
        # the same outline, wherever the export put it
        off = float(np.abs((cut - cut.min(axis=0)) - (want - want.min(axis=0))).max())
        if off > 1.0:  # param-ok: mm, the same outline
            bad.append(f"{off:.0f} mm off the tapered hood (ADR-185): export again")
    if bad:
        return [_check("vent hood", False, "; ".join(bad))]
    bottom, top, height, strip = hood_dims(params)
    return [_check("vent hood", True, (f"tapered: {bottom / CM:g} cm at the open edge, "
                                       f"{top / CM:g} cm at the top, {height / CM:g} cm high, "
                                       f"a {strip / CM:g} cm logo strip"))]  # fmt: skip


def logo_on_long_bottom_side(hood: dict[str, Any]) -> tuple[bool, str]:
    """Whether a vent hood's logo (`logo_mm`, the square round the round logo, ADR-190) is
    round (as wide as high), centred across the hood, inside it and in the half by the open
    lower edge (the hood's y runs up from that edge to the top edge sewn to the cover)."""
    try:
        frame = np.asarray(hood["logo_mm"], dtype=np.float64)
        cut = np.asarray(hood["cut_mm"], dtype=np.float64)
    except (KeyError, TypeError, ValueError):
        return False, "the logo frame or the hood's outline is not readable"
    if (frame.ndim != 2 or frame.shape[0] < 4 or frame.shape[1] != 2 or cut.ndim != 2
            or cut.shape[0] < 3 or cut.shape[1] != 2 or not np.isfinite(frame).all()
            or not np.isfinite(cut).all()):  # fmt: skip
        return False, "the logo frame or the hood's outline is not a closed outline"
    if min(float(np.ptp(frame[:, 0])), float(np.ptp(frame[:, 1]))) <= 0:
        return False, "the logo frame has no size"
    (x0, y0), (x1, y1) = cut.min(axis=0), cut.max(axis=0)
    w, h = float(np.ptp(frame[:, 0])), float(np.ptp(frame[:, 1]))
    cx, cy = frame[:4].mean(axis=0)
    problems = []
    import shapely

    if not shapely.Polygon(cut).buffer(1e-6).contains(shapely.Polygon(frame[:4])):
        problems.append("not inside the hood")
    if abs(w - h) > 1.0:  # param-ok: mm, round
        problems.append(f"{w:g} x {h:g} mm, not round")
    if abs(cx - (x0 + x1) / 2) > 1.0:  # param-ok: mm, centred
        problems.append(f"{abs(cx - (x0 + x1) / 2):.0f} mm off the hood's middle")
    if cy > (y0 + y1) / 2:
        problems.append("in the hood's upper half, by its top edge")
    if problems:
        return False, "the logo is " + "; ".join(problems)
    from coverengine.finish.finish import MM_PER_CM as CM

    return True, (f"round, {w / CM:g} cm across, centred on the hood, its lowest point "
                  f"{(frame[:, 1].min() - y0) / CM:g} cm above the hood's cut edge")  # fmt: skip


def label_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """The sewn-in label (Rens via Rick, 11 Dec 2026: "labels die ingestikt moeten worden moeten
    aangegeven worden op de cut pieces ... vooraf gezien in de rechterhoek, 5cm van de grond";
    ADR-184): with `features.sew_label` the cut pieces carry its mark. Read off finished.json's
    `sew_label`, the rectangle cut.dxf draws; an export without it (before ADR-184, or no room
    on the front piece) fails until exported again."""
    if not params["features.sew_label"]:
        return []
    try:
        fin = json.loads((model_dir / "finished.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    across = None
    if (model_dir / "panels.npz").is_file():
        v = np.load(model_dir / "panels.npz")["vertices"]
        across = (float(v[:, 0].min()), float(v[:, 0].max()))
    ok, why = label_in_place(fin, params, across)
    return [_check("sew-in label", ok, why)]


def label_in_place(
    fin: dict[str, Any], params: EffectiveParams, across: tuple[float, float] | None = None
) -> tuple[bool, str]:
    """Whether finished.json's sewn-in label is where ADR-184 puts it: its rectangle the
    label's size, inside its piece clear of the seams (with `sew_label_from_corner_mm` under a
    seam allowance it is sewn in the vertical seam, ADR-190, and only reaches the stitch line)
    and the vent openings; and on the 3D cover (`label_3d`, when there): facing its side
    (`sew_label_side`), in the right half of the cover as seen from that side (`across`: the
    cover's left and right end), its bottom `sew_label_above_hem_mm` above the cover's lower
    edge (within twice the cover's tolerance)."""
    import math

    import shapely

    from coverengine.finish.finish import MM_PER_CM as CM
    from coverengine.finish.label import SIDES, side

    facing = side(params)
    face, right = SIDES[facing]
    lab = fin.get("sew_label")
    if not isinstance(lab, dict) or not lab.get("label_mm"):
        why = [w for w in fin.get("warnings", []) if "sew-in label" in str(w)]
        return False, ("no sew-in label on the cut pieces: " + "; ".join(why) if why else
                       "no sew-in label on the cut pieces (exported before ADR-184): export "
                       "again")  # fmt: skip
    piece = next((p for p in fin.get("pieces", []) if p.get("name") == lab.get("piece")), None)
    if piece is None:
        return False, f"the sew-in label's piece {lab.get('piece')} is not among the pieces"
    try:
        rect = np.asarray(lab["label_mm"], dtype=np.float64)[:4]
        net = np.asarray(piece["net_mm"], dtype=np.float64)
    except (KeyError, TypeError, ValueError):
        return False, "the sew-in label or its piece is not readable"
    w = float(params["features.sew_label_width_mm"])  # type: ignore[arg-type]
    h = float(params["features.sew_label_height_mm"])  # type: ignore[arg-type]
    above = float(params["features.sew_label_above_hem_mm"])  # type: ignore[arg-type]
    a = float(params["stitching.allowance_mm"])  # type: ignore[arg-type]
    tol = float(params["tolerance.cover_mm"])  # type: ignore[arg-type]
    problems = []
    sides = sorted(
        [float(np.linalg.norm(rect[1] - rect[0])), float(np.linalg.norm(rect[3] - rect[0]))]
    )
    if not np.allclose(sides, sorted([w, h]), atol=1.0):  # param-ok: mm, drawn to size
        problems.append(f"{sides[1] / CM:g} x {sides[0] / CM:g} cm, not the label's size")
    shape, body = shapely.Polygon(rect), shapely.Polygon(net)
    in_seam = float(params["features.sew_label_from_corner_mm"]) < a  # type: ignore[arg-type]
    room = body.buffer(1.0) if in_seam else body.buffer(-a + 1.0)  # param-ok: mm, rounding
    if not room.contains(shape):
        problems.append("not inside its piece clear of the seams")
    holes = [
        shapely.Polygon(np.asarray(o, dtype=np.float64)) for o in piece.get("openings_mm") or []
    ]
    if any(shape.intersects(o.buffer(a)) for o in holes):
        problems.append("on an air vent")
    where = ""
    if lab.get("centre_3d_mm") and lab.get("normal"):
        n = np.asarray(lab["normal"], dtype=np.float64)
        c = np.asarray(lab["centre_3d_mm"], dtype=np.float64)
        if float(n[:2] @ face) < math.cos(math.radians(46.0)):  # param-ok: 45 deg, rounding
            problems.append(f"not on the {facing} (it faces " + f"{n[0]:+.2f}, {n[1]:+.2f})")
        if across is not None and (c[0] - (across[0] + across[1]) / 2) * right[0] < 0:
            problems.append(f"in the left half seen from the {facing}")
        up = float(lab["bottom_z_mm"]) - float(lab["lower_edge_z_mm"])
        if abs(up - above) > 2 * tol:
            problems.append(f"{up / CM:.1f} cm above the cover's lower edge, not {above / CM:g}")
        if across is not None:
            end = across[1] if right[0] > 0 else across[0]
            where = f", {abs(end - c[0]) / CM:.0f} cm from the right end seen from the {facing}"
    if problems:
        return False, f"the sew-in label on {lab.get('piece')}: " + "; ".join(problems)
    inset = float(lab["from_corner_mm"]) / CM
    return True, (f"on {lab.get('id')} {lab.get('piece')}, {inset:g} cm in from the {facing}'s "
                  f"right end, {above / CM:g} cm above the hem{where}")  # fmt: skip


ANGLED_DEG = (100.0, 175.0)  # param-ok: two back arms meeting between these angles: an angled sofa
MANY_PIECES = 60  # param-ok: a drawing cover in more pieces than this is a broken shape (7,846)


WRITTEN_CM = 0.15  # param-ok: a footprint length further than this from its written size is off


def _shown_heights(model_dir: Path, iso: dict[str, Any]) -> list[dict[str, Any]]:
    """The heights the size drawing and the Sizes tab show (Rens, 14 Oct 2026, C4/C8/C10:
    "hoofdmaten komen niet overeen met de tekening": they showed every height 5 cm short, the
    hem parameter taken off a cover that ends at the ground) against the drawing's written back
    and arm-end heights."""
    pattern = model_dir / "pattern.json"
    if not (pattern.is_file() and (model_dir / "panels.npz").is_file()):
        return []
    from coverengine.export.drawing import load_cover, measure, skirt_height
    from coverengine.params.registry import Registry, resolve_model

    try:
        params = resolve_model(model_dir, {}, Registry.load(None), None)
        cover = load_cover(model_dir, json.loads(pattern.read_text(encoding="utf-8")), params)
        top = (measure(cover, "total_height") or 0.0) / MM_PER_CM
        pairs = zip(cover.names, cover.regions, strict=True)
        skirts = [skirt_height(cover, n) / MM_PER_CM for n, r in pairs if r == "skirt"]
    except Exception:  # noqa: BLE001 - a cover that cannot be loaded is another check's failure
        return []
    off = []
    if abs(top - float(iso["back_cm"])) > WRITTEN_CM:
        off.append(f"height {top:.1f} cm where the drawing writes {float(iso['back_cm']):g}")
    end = iso.get("end_cm")
    if end and skirts and abs(min(skirts) - float(end)) > WRITTEN_CM:
        off.append(f"arm end {min(skirts):.1f} cm where the drawing writes {float(end):g}")
    say = "; ".join(off) or f"height {top:.1f} cm as written"
    return [_check("written heights", not off, say)]


def drawing_checks(model_dir: Path) -> list[dict[str, Any]]:
    """Rens's shape rejections (8 Oct 2026) as checks on a drawing cover: an angled sofa
    (the top view's back arms meet at 140 degrees, S21) must not be built as a 90 degree L, and
    a drawing cover in thousands of pieces is a broken shape (the L1/L5 mirror)."""
    ref = model_dir / "reference.pdf"
    out: list[dict[str, Any]] = []
    fin = model_dir / "finished.json"
    if fin.is_file():
        n = sum(1 for p in json.loads(fin.read_text(encoding="utf-8"))["pieces"]
                if not str(p["name"]).startswith("vent-"))  # fmt: skip
        out.append(_check("piece count", n <= MANY_PIECES, f"{n} pieces"
                          + ("" if n <= MANY_PIECES else " (a broken shape?)")))  # fmt: skip
    from coverengine.drawing_given import load as given_shape
    from coverengine.drawing_route import person_vents

    fixes = model_dir / "drawing_corrections.json"
    decided = person_vents(given_shape(model_dir),
                           json.loads(fixes.read_text()) if fixes.is_file() else {})  # fmt: skip
    cj = model_dir / "cover.json"
    if decided and cj.is_file():  # Rens, 9 Oct 2026: a person's count survives a rebuild (ADR-116)
        have = (json.loads(cj.read_text(encoding="utf-8")).get("parameters", {})
                .get("features", {}).get("vents_total"))  # fmt: skip
        out.append(_check("decided vents", have == decided,
                          f"{have} vents asked, {decided} decided by a person"))  # fmt: skip
    read = model_dir / "drawing_read.json"
    doc = json.loads(read.read_text(encoding="utf-8")) if read.is_file() else {}
    lens = (doc.get("isofit") or {}).get("lengths") if doc.get("reader") == "isofit" else None
    if lens:  # Rens, 9 Oct 2026: "343.6 cm becomes 344 cm" (C4); the back's bits, not the depth
        pairs = list(zip(lens["lengths_cm"], lens["written_cm"], strict=True))[:-1]
        off = [(a, w) for a, w in pairs if w is not None and abs(a - w) > WRITTEN_CM]
        say = "; ".join(f"{a:g} cm where the drawing writes {w:g}" for a, w in off)
        out.append(_check("written sizes", not off, say or "the top view's lengths as written"))
    iso = doc.get("isofit") or {}
    if doc.get("reader") == "isofit" and iso.get("back_cm"):
        out += _shown_heights(model_dir, iso)
    if not ref.is_file():
        return out
    from coverengine.drawing_vectors import back_angle

    try:
        ang = back_angle(ref)
    except Exception:  # noqa: BLE001 - a drawing whose lines cannot be read: no check
        return out
    if ang is None or not ANGLED_DEG[0] < ang["inside_deg"] < ANGLED_DEG[1]:
        return out
    cj = model_dir / "cover.json"
    notes = json.loads(cj.read_text(encoding="utf-8")).get("notes", "") if cj.is_file() else ""
    given = model_dir / "drawing_shape.json"
    shape = json.loads(given.read_text(encoding="utf-8")).get("shape") if given.is_file() else ""
    square = shape == "L shape" or (not shape and ": L shape," in str(notes))
    out.append(_check("angle", not square,
                      f"the drawing's back arms meet at {ang['inside_deg']:g} degrees"
                      + (": built as a 90 degree L" if square else "")))  # fmt: skip
    return out


def outline_checks(model_dir: Path, params: EffectiveParams) -> list[dict[str, Any]]:
    """A box cover seen from above (ADR-107, Rens at the Desk, 8 Oct 2026): no chair space
    round a chair; a piece of furniture round from above has a round cover, one whose outline
    the box's straight sides stand far from has walls that follow it."""
    from coverengine import arrange
    from coverengine.hull import chairs, masks, outline

    hull_json = model_dir / "hull.json"
    if (model_dir / arrange.ARRANGEMENT_JSON).is_file() or not hull_json.is_file():
        return []
    hull = json.loads(hull_json.read_text(encoding="utf-8"))
    if hull.get("top") != "box":
        return []
    out = []
    seated = hull.get("chairs") or {}
    furniture = load_model(model_dir)
    v, f = masks.apply(furniture.vertices, furniture.faces, masks.load_masks(model_dir))
    if seated and chairs.kind(model_dir, float(np.max(v[:, 2])), params) == "none":
        out.append(_check("chairs", False, "chair space round furniture that is no table "
                          "(a chair): the cover is far too roomy"))  # fmt: skip
    plan = (hull.get("box") or {}).get("plan") or {}
    if plan.get("kind") in ("round", "follow"):
        return [*out, _check("outline", True, f"plan {plan['kind']}: {plan.get('reason', '')}")]
    extra = []
    if seated.get("ring"):
        ring = seated["ring"]
        a = np.linspace(0, 2 * np.pi, chairs.RING_POINTS, endpoint=False)
        r, (cx, cy) = float(ring["radius_mm"]), ring["centre_mm"]
        extra.append(np.column_stack([cx + r * np.cos(a), cy + r * np.sin(a), np.zeros_like(a)]))
    for lo, hi in seated.get("blocks") or []:
        extra.append(np.array([[x, y, 0.0] for x in (lo[0], hi[0]) for y in (lo[1], hi[1])]))
    seen = outline.study(v, f, extra, load_model(model_dir / "hull.glb"), [], params)
    kind = outline.decide(seen, params)
    detail = (f"seen from above the furniture fills {PERCENT * seen.fill:.0f} % of its circle; "
              f"the box's sides stand up to {seen.out_mm:.0f} mm beyond its outline")  # fmt: skip
    if kind != "box":
        detail = f"built as a box, but should be {kind}: {detail} (rebuild the hull, ADR-107)"
    # a square cover over a round table is wrong; a box over an organic outline is roomier than
    # it needs to be, noted until the cover is built again
    return [*out, _check("outline", kind != "round", detail)]


def measure(model_dir: Path, params: EffectiveParams, write: bool = True) -> dict[str, Any]:
    """The program's checks for one model. `write=False` leaves the model folder as it is: no
    audit.png, no vents.json cache (the nightly re-check, ADR-160)."""
    from coverengine.hull.box import Box

    checks = []
    hull_glb, hull_json = model_dir / "hull.glb", model_dir / "hull.json"
    if not hull_glb.is_file():
        return {"checks": [_check("complete", False, "no cover surface calculated")]}
    hull = json.loads(hull_json.read_text(encoding="utf-8"))
    t0 = hull_json.stat().st_mtime
    stale = [f for f in STEP_FILES if not (model_dir / f).is_file()]
    stale += [
        f for f in STEP_FILES if (model_dir / f).is_file() and (model_dir / f).stat().st_mtime < t0
    ]
    checks.append(
        _check(
            "complete",
            not stale,
            "all steps done after the cover surface"
            if not stale
            else f"missing or older than the cover surface: {', '.join(sorted(set(stale)))}",
        )
    )
    hem = float(params["hull.hem_height_mm"])  # type: ignore[arg-type]
    furniture = _furniture_above(model_dir, hem)
    cover = load_model(hull_glb)
    pts, dist = outside(furniture, cover)
    bad = pts[dist > OUTSIDE_MM]
    worst = float(dist.max())
    where = pts[int(np.argmax(dist))]
    checks.append(
        _check(
            "furniture inside",
            not len(bad),
            "all of the furniture above the hem is inside the cover"
            if not len(bad)
            else f"{len(bad) / len(pts) * PERCENT:.1f} % of the furniture is outside the cover, up "
            f"to {worst / MM_PER_CM:.1f} cm, near x {where[0] / MM_PER_CM:.0f}, "
            f"y {where[1] / MM_PER_CM:.0f}, z {where[2] / MM_PER_CM:.0f} cm",
        )
    )
    if info(model_dir)["family"] == "table":
        sup = hull.get("support") or {}
        n = int(sup.get("balloons", 0)) if sup.get("kind") == "balloons" else 0
        checks.append(
            _check(
                "balloons",
                n >= 1,
                f"{n} balloon(s) under the cover ({sup.get('chosen_by', '')})"
                if n
                else "a table without balloons under its cover",
            )
        )
    seated = hull.get("chairs") or {}
    if seated:
        # across the long sides, where the chairs are (the axis the chair blocks are thin in)
        if seated.get("blocks"):
            lo, hi = np.asarray(seated["blocks"][0])
            axis = int(np.argmin(np.abs(hi[:2] - lo[:2] - float(seated["room_mm"]))))
            across = float(np.ptp(cover.vertices[:, axis]))
        else:  # all round a round table
            across = float(np.ptp(cover.vertices[:, :2], axis=0).min())
        need = float(seated["cover_width_mm"])
        checks.append(
            _check(
                "chair space",
                across >= need,
                f"{seated['kind'].replace('_', ' ')} table: the cover is "
                f"{across / MM_PER_CM:.0f} cm wide across, at least {need / MM_PER_CM:.0f} cm "
                f"(table + 2 x {seated['room_mm'] / MM_PER_CM:g} cm for the chairs), "
                f"{seated['height_mm'] / MM_PER_CM:g} cm high at the chairs",
            )
        )
    axes = Box._symmetry(np.asarray(furniture.vertices, np.float64))
    for axis, mid in axes:
        gap = mirror_gap(cover, axis, mid)
        side = "left-right" if axis == 0 else "front-back"
        checks.append(
            _check(
                f"symmetric {side}",
                gap < MIRROR_MM,
                f"the furniture is {side} symmetric; the cover mirrored lies within "
                f"{gap / MM_PER_CM:.1f} cm of itself",
            )
        )
    drains = bool((hull.get("drainage") or {}).get("drains", False))
    if hull.get("top") == "given" and not drains:
        # the owner's own cover, replicated exactly (owner, 1 Oct 2026): noted, not a fault
        flat = (hull.get("drainage") or {}).get("flat_area_mm2", 0.0) / 1e6
        checks.append(
            _check("water", True, f"{flat:.2f} m2 flat on top, as in the drawing (replicated)")
        )
    else:
        checks.append(_check("water", drains, "runs off" if drains else "water would stay on top"))
    g = grade(model_dir)
    pieces: list[dict[str, Any]] = []
    if (model_dir / "panels.json").is_file():
        pieces = json.loads((model_dir / "panels.json").read_text(encoding="utf-8"))["panels"]
    scrap = [p["name"] for p in pieces if p["area_m2"] < SCRAP_M2]
    checks.append(
        _check(
            "pieces",
            g["grade"] == "ready" and not scrap,
            f"{len(pieces)} pieces, {g['grade']}"
            + (f"; scrap pieces: {', '.join(scrap)}" if scrap else "")
            + (f"; {'; '.join(g.get('reasons', []))}" if g.get("reasons") else "")
            # a piece too short for a vent while its side keeps one: a note (ADR-155)
            + (f"; note: {'; '.join(g['vent_notes'])}" if g.get("vent_notes") else ""),
        )
    )
    checks += sliver_checks(model_dir, params)
    checks += fold_checks(model_dir, params)
    checks += plan_checks(model_dir, params)
    checks += vent_checks(model_dir, params, write)
    checks += logo_checks(model_dir, params)
    checks += label_checks(model_dir, params)
    checks += hood_checks(model_dir, params)
    checks += open_side_checks(model_dir, params)
    checks += open_seam_checks(model_dir, params)
    checks += kink_checks(model_dir, params)

    checks += drawing_checks(model_dir)

    checks += outline_checks(model_dir, params)
    checks += drape_checks(model_dir, params)
    if write:
        views(furniture, cover, bad, model_dir / AUDIT_PNG)
    return {
        "checks": checks,
        "pieces": len(pieces),
        "cover": hull.get("top"),
        "size_cm": [round(v / MM_PER_CM) for v in np.ptp(cover.vertices, axis=0)],
        "furniture_size_cm": [round(v / MM_PER_CM) for v in np.ptp(furniture.vertices, axis=0)],
    }


AI_SYSTEM = """You check outdoor furniture covers for a workshop, as a second opinion next to the
program's own measurements. Image 1 shows three straight views (looking along y, looking along
x, and from above): the cover is the light blue area with a dark blue outline, the furniture is
solid grey on top of it. Grey outside the dark blue outline, or red dots, is furniture outside
the cover. Image 2 is the product photo. Facts about these covers, not faults: the cover ends
5 cm above the floor (the hem; legs below it are fine); a box cover with flat faces over
rounded furniture is intended; a top sloping 5 degrees or more sheds water even if it looks
almost flat; tables have balloons and dining tables chair space beside the long sides, so their
cover is wider and higher than the table. A good cover covers all of the furniture above the
hem, sheds water, is symmetric when the furniture is, and has few pieces. You also get the
program's measured checks (measured on 20 000 points; trust them for what was measured, and
use the pictures for what they cannot see). Answer with JSON only:
{"verdict": "good | doubt | wrong", "problems": ["short plain sentences"],
 "disagree_with_program": ["checks where your view differs, with why"]}"""


def _image(path: Path) -> dict[str, Any]:
    mime = "image/png" if path.suffix == ".png" else "image/jpeg"
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


def second_opinion(model_dir: Path, params: EffectiveParams, facts: dict[str, Any]) -> Any:
    from coverengine.ai import ask_parts, lessons_text

    parts: list[dict[str, Any]] = [{"type": "text", "text": json.dumps(facts)}]
    parts.append(_image(model_dir / AUDIT_PNG))
    if (model_dir / "product.jpg").is_file():
        parts.append(_image(model_dir / "product.jpg"))
    return ask_parts(params, AI_SYSTEM + lessons_text("all"), parts)


def recheck(model_dir: Path, params: EffectiveParams, write: bool = False) -> dict[str, Any]:
    """The program's checks without the AI, as `cover audit` makes them; with `write=False`
    nothing in the model folder is written (the nightly re-check, ADR-160)."""
    if "set" in (info(model_dir).get("tags") or []):  # a whole set in one file: no cover
        return {"model_id": model_dir.name, "time": round(time.time()), "ok": True, "set": True,
                "checks": [_check("set", True, "a complete set in one file: covers per piece, "
                                  "not over the whole set")]}  # fmt: skip
    doc = measure(model_dir, params, write)
    doc["model_id"] = model_dir.name
    doc["time"] = round(time.time())
    doc["ok"] = all(c["ok"] for c in doc["checks"])
    return doc


def audit(model_dir: Path, params: EffectiveParams, use_ai: bool) -> dict[str, Any]:
    doc = recheck(model_dir, params, write=True)
    if doc.get("set"):
        (model_dir / AUDIT_JSON).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        return doc
    if use_ai and (model_dir / AUDIT_PNG).is_file():
        cover = info(model_dir)
        facts = {
            "product": (cover.get("notes") or model_dir.name).split(": ", 1)[-1],
            "family": cover.get("family"),
            **{k: doc.get(k) for k in ("cover", "pieces", "size_cm", "furniture_size_cm")},
            "checks": doc["checks"],
        }
        try:
            answer = second_opinion(model_dir, params, facts)
            doc["ai"] = {
                "model": str(params["ai.model"]),
                "verdict": str(answer.get("verdict", "")),
                "problems": [str(p) for p in answer.get("problems", [])],
                "disagree": [str(p) for p in answer.get("disagree_with_program", [])],
            }
        except Exception as exc:  # noqa: BLE001 - the AI is a second opinion, not required
            doc["ai"] = {"model": str(params["ai.model"]), "error": str(exc)}
    (model_dir / AUDIT_JSON).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc
