"""Finished patterns (M5): every flat panel with its seam allowances and hem, the air vents, and
the pen marks for sewing; plus the extra pieces (vent hoods and membranes).

Input: the PatternSet from `cover flatten` (`pattern.json`, seam to seam). Output: the finished
PatternSet (`finished.json`, FORMATS.md). Rules (ADR-030):

- Double-stitched seams: `stitching.allowance_mm` on both panels of a seam
  (`stitching.sides: both`) or only on the lap-side panel (`lap`).
- Welded seams: `welding.overlap_mm` on the lap-side panel only; the under panel gets a guide
  line on the pen layer where the upper panel's edge lands.
- Hem: `hem.allowance_mm` below the hem line; the fold line (the hem line) on the pen layer.
- Where two allowances meet at a corner the corner is square: each allowance runs on until it
  meets the other.
- Air vents (owner, 2026-09-30): `features.vent_*`, one per full metre of hem, at least one,
  spread evenly along the hem, kept `features.vent_seam_clearance_mm` from vertical seams; the
  opening is cut in the skirt panel.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely
from numpy.typing import NDArray

from coverengine import __version__
from coverengine.params import EffectiveParams

Array = NDArray[np.float64]

FORMAT_VERSION = 3  # 2: the vent logo's frame (logo_mm, logos_mm; ADR-146); 3: sew_label (ADR-184)
FINISHED_JSON = "finished.json"
# Cut outlines are simplified to this (mm); far below the machine's accuracy.
SIMPLIFY_MM = 0.1  # param-ok: geometric tolerance
MM_PER_M = 1000.0  # param-ok: unit conversion
MM_PER_CM = 10.0  # param-ok: unit conversion
# Pen mark sizes, in label heights.
LOGO_STEPS = 48  # param-ok: layout, segments of the round logo drawn in pen
MARK_LENGTH = 2.0  # param-ok: layout, cord exit mark length in label heights
STRAIGHT_ON = 1e-9  # param-ok: two segments' unit directions this parallel meet in no corner


@dataclass
class Piece:
    """One piece to cut: a panel with allowances, or an extra piece (vent hood, membrane)."""

    id: str
    name: str
    quantity: int
    cut: Array  # closed outline, mm, counter-clockwise, no repeated end point
    net: Array | None  # the seam-to-seam outline (panels only)
    openings: list[Array] = field(default_factory=list)  # cut out of the piece
    pen_lines: list[Array] = field(default_factory=list)  # polylines on the pen layer
    pen_text: list[tuple[str, Array, float]] = field(default_factory=list)  # text, at, height
    edges: list[dict[str, Any]] = field(default_factory=list)
    note: str = ""
    # the logo (ADR-146): on a vent hood its frame on the hood (`logo_frame`); on a panel, per
    # opening, where that frame lies on the panel once the hood is sewn on (`logo_on_cover`)
    logo: Array | None = None
    logos: list[Array] = field(default_factory=list)
    # an open side (zip sets, ADR-169): finished.json's `openings` item for this panel
    zip_opening: dict[str, Any] | None = None
    # the sewn-in label's mark on this piece (ADR-184, `label.place_label`): its rectangle
    # ("rect", the outer bottom corner first) and how it was placed
    sew_label: dict[str, Any] | None = None


def _p(params: EffectiveParams, key: str) -> float:
    return float(params[key])  # type: ignore[arg-type]


def edge_indices(n: int, rng: list[int]) -> list[int]:
    i0, i1 = rng
    return [(i0 + j) % n for j in range((i1 - i0) % n + 1)]


def allowance_of(edge: dict[str, Any], panel: str, params: EffectiveParams) -> float:
    """The allowance (mm) added outside this edge of this panel."""
    if edge["kind"] == "hem":
        return _p(params, "hem.allowance_mm")
    if edge["kind"] == "zipper":  # an open side's edge, on the panel and the cover (ADR-169)
        return _p(params, "connect.zipper_allowance_mm")
    lap = edge.get("lap_side") == panel
    if params["construction.method"] == "welded":
        return _p(params, "welding.overlap_mm") if lap else 0.0
    if params["stitching.sides"] == "lap":
        return _p(params, "stitching.allowance_mm") if lap else 0.0
    return _p(params, "stitching.allowance_mm")


def _tangent(pts: Array, at_end: bool) -> Array:
    d = pts[-1] - pts[-2] if at_end else pts[1] - pts[0]
    n = float(np.linalg.norm(d))
    return d / n if n else np.array([1.0, 0.0])


def cut_outline(outline: Array, edges: list[dict[str, Any]], distances: list[float]) -> Array:
    """The panel grown outward by each edge's own distance; corners square."""
    n = len(outline)
    base = shapely.Polygon(outline)
    parts = [base]
    for k, (e, d) in enumerate(zip(edges, distances, strict=True)):
        if d <= 0:
            continue
        pts = outline[edge_indices(n, e["range"])]
        if len(pts) < 2:
            continue
        before = distances[k - 1]
        after = distances[(k + 1) % len(edges)]
        # run on past both ends by the neighbour's allowance, so the two meet in a square corner
        start = pts[0] - _tangent(pts, False) * before
        end = pts[-1] + _tangent(pts, True) * after
        line = shapely.LineString(np.vstack([start, pts, end]))
        # the outline runs counter-clockwise: outside is on the right (negative side)
        strip = line.buffer(-d, single_sided=True, cap_style="flat", join_style="mitre")
        parts.append(strip)
    try:
        grown = shapely.unary_union(parts)
    except shapely.errors.GEOSException:  # an outline that touches itself: repair and retry
        grown = shapely.unary_union([shapely.make_valid(g).buffer(0) for g in parts])
    if isinstance(grown, shapely.MultiPolygon):
        grown = max(grown.geoms, key=lambda g: g.area)
    grown = shapely.Polygon(grown.exterior).simplify(SIMPLIFY_MM)
    ring = shapely.geometry.polygon.orient(grown, sign=1.0)
    return np.asarray(ring.exterior.coords, dtype=np.float64)[:-1]


def inward_line(pts: Array, poly: shapely.Polygon, d: float) -> Array | None:
    """The polyline moved `d` into the panel (for a weld guide line)."""
    line = shapely.LineString(pts)
    moved = line.offset_curve(d)  # left = inside for a counter-clockwise outline
    if moved.is_empty:
        return None
    if isinstance(moved, shapely.MultiLineString):
        moved = max(moved.geoms, key=lambda g: g.length)
    out = np.asarray(moved.coords, dtype=np.float64)
    if not poly.buffer(1.0).contains(shapely.Point(out[len(out) // 2])):
        return None
    return out


def vent_count(hem_mm: float, params: EffectiveParams) -> int:
    per_m = _p(params, "features.vents_per_metre")
    return max(int(params["features.vents_min"]), int(hem_mm / MM_PER_M * per_m))


def _opening(base: Array, t: Array, up: Array, w: float, h: float) -> Array:
    """A vent opening w wide and h high, its bottom edge centred on `base`."""
    return np.array([base - t * w / 2, base + t * w / 2, base + t * w / 2 + up * h,
                     base - t * w / 2 + up * h])  # fmt: skip


def _fits(poly: Any, rect: Array, allowance: float) -> bool:
    return bool(poly.contains(shapely.Polygon(rect).buffer(allowance, join_style="mitre")))


def _height_at(poly: Any, centre: Array, t: Array, up: Array, width: float) -> float:
    """How high the piece is above its hem at `centre`, the least over `width` along it."""
    reach = float(np.ptp(np.asarray(poly.exterior.coords), axis=0).max()) * 2
    out = math.inf
    for f in (-0.5, 0.0, 0.5):  # param-ok: both ends and the middle of the vent
        p = centre + t * width * f
        line = shapely.LineString([p - up * reach * 0.01, p + up * reach])  # param-ok: start
        cut = poly.intersection(line)  # just below the hem line
        out = min(out, float(cut.length) if not cut.is_empty else 0.0)
    return out


def side_of(panel: str) -> str:
    """The side of the cover a skirt piece is on: skirt-front-2 -> skirt-front."""
    return re.sub(r"-\d+$", "", panel)


SIDE_NAME = re.compile(r"^(?:skirt|wall)-(front|right|back|left)(?:-\d+)?$")


def quadrant(panel: str, facing: dict[str, tuple[float, float]]) -> str:
    """Which of the cover's four sides (front, right, back, left) a piece is on: from its name
    when the cut named it by the way it faces (`seams.build._side`: skirt-right-2 is on the
    right), else from the way it faces (`vent_walls`; a drawing cover's skirt-3), else a
    side of its own (its name: never joined to another without knowing)."""
    m = SIDE_NAME.match(panel)
    if m:
        return m.group(1)
    f = facing.get(panel)
    if f is None:
        return panel
    angle = math.degrees(math.atan2(f[1], f[0]))
    if -45 <= angle < 45:  # param-ok: quadrant bounds, as seams.build._side
        return "right"
    if 45 <= angle < 135:  # param-ok: quadrant bounds
        return "back"
    if -135 <= angle < -45:  # param-ok: quadrant bounds
        return "front"
    return "left"


@dataclass(frozen=True)
class Walls:
    """What the 3D cover tells about each piece, for the vents (`vent_walls`): the pieces on an
    inner wall, and the way each piece faces (a unit vector in plan, out of the cover); per
    piece its bottom edge in plan (points in order) with the pieces at its start and its end
    ("" for none), to keep vents off rounded corners; for a piece whose bottom edge meets the
    same piece at both ends (a cover in two halves), where its start and its end lie on the
    flat piece (`flat_ends`, the piece flattened again as `cover flatten` does, ADR-155)."""

    inner: frozenset[str] = frozenset()
    facing: dict[str, tuple[float, float]] = field(default_factory=dict)
    hems: dict[str, tuple[Array, str, str]] = field(default_factory=dict)
    flat_ends: dict[str, tuple[Array, Array]] = field(default_factory=dict)
    # the front's right end, for the sewn-in label (ADR-184, `label.front_spot`); None without
    label: Any = None


PROBE_MM = 50.0  # param-ok: a point this far beside a wall tells out from in (as vents3d)
EDGE_ON_MM2 = 2.0  # param-ok: twice a triangle's plan area below this: upright, edge-on
GROW_MM = 1.0  # param-ok: the footprint grown this much (the triangles' own seams)


def vent_walls(model_dir: Any, params: EffectiveParams) -> Walls:
    """For every piece, from `panels.npz`: whether its bottom lies on an inner wall (an L, U or
    C shape's walls facing its own open corner: half of its bottom edge or more lies
    `features.vent_inner_mm` or more inside the footprint's convex hull; ADR-093, they get vents
    unless `features.vent_inner_walls` is off, ADR-110), and which way
    its lower part faces (ADR-101: the vents go round all sides of the cover)."""
    import json
    from pathlib import Path

    npz, pj = Path(model_dir) / "panels.npz", Path(model_dir) / "panels.json"
    if not npz.is_file() or not pj.is_file():
        return Walls()
    names = [p["name"] for p in json.loads(pj.read_text(encoding="utf-8"))["panels"]]
    data = np.load(npz)
    v, f, labels = data["vertices"], data["faces"], data["labels"]
    hull = shapely.MultiPoint(v[:, :2]).convex_hull
    deep = _p(params, "features.vent_inner_mm")
    band = _p(params, "features.vent_above_hem_mm") + _p(params, "features.vent_height_mm")
    near = _p(params, "features.vent_above_hem_mm")
    tri = v[f]
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    normal = np.cross(e1, e2)
    # seen from above, the cover covers what its not-upright faces cover (as vents3d)
    flat = np.abs(normal[:, 2]) > EDGE_ON_MM2
    footprint = shapely.union_all([shapely.Polygon(t[:, :2]) for t in tri[flat]]).buffer(GROW_MM)
    inner, facing = set(), {}
    lowest: dict[str, float] = {}
    for i, name in enumerate(names):
        mine = labels == i
        if not mine.any():
            continue
        t = tri[mine]
        z0 = float(t[:, :, 2].min())
        lowest[name] = z0
        pts = t.reshape(-1, 3)
        bottom = np.unique(pts[pts[:, 2] <= z0 + near][:, :2].round(), axis=0)
        if not len(bottom):
            continue
        # half the bottom or more that far in (a round piece's middle lies inside, its wall not)
        if float(np.median(shapely.distance(hull.exterior, shapely.points(bottom)))) >= deep:
            inner.add(name)
        low = t[:, :, 2].mean(axis=1) <= z0 + band
        n = normal[mine][low][:, :2].sum(axis=0)
        size = float(np.linalg.norm(n))
        if size <= 0:
            continue
        d = n / size
        probe = bottom.mean(axis=0) + d * PROBE_MM
        if footprint.contains(shapely.Point(float(probe[0]), float(probe[1]))):
            d = -d  # cover beyond it: that was the inside
        facing[name] = (float(d[0]), float(d[1]))
    original = data["original_vertex"] if "original_vertex" in data else np.arange(len(v))
    hems = {}
    paths: dict[str, list[int]] = {}
    flat_ends: dict[str, tuple[Array, Array] | None] = {}
    for i, name in enumerate(names):
        hem = _bottom_path(v, f[labels == i], near)
        if hem is None:
            continue
        paths[name] = hem
        ends = []
        for k in (hem[0], hem[-1]):
            # the piece at this end: another piece holding the same (original) vertex
            others = labels[np.isin(f, np.flatnonzero(original == original[k])).any(axis=1)]
            mates = sorted({names[j] for j in others if j != i and j < len(names)})
            skirts = [m for m in mates if m.startswith("skirt")]
            ends.append((skirts or mates or [""])[0] if hem[0] != hem[-1] else "")
        hems[name] = (np.asarray(v[hem, :2], dtype=np.float64), ends[0], ends[1])
        if ends[0] and ends[0] == ends[1]:
            flat_ends[name] = _flat_ends(v, f[labels == i], (hem[0], hem[-1]), params)
    spot = None
    if params["features.sew_label"] and hems:
        from coverengine.finish.label import LabelSpot, front_spot, side

        # the pieces standing on the cover's lower end (as `vent_bases` reaches for a hem)
        reach = float(v[:, 2].min()) + _p(params, "features.vent_min_height_mm")
        found = front_spot({n: h for n, h in hems.items() if lowest.get(n, reach) < reach},
                           footprint, side(params))  # fmt: skip
        if found is not None:
            name, at, inward, rule = found
            pts, a, b = hems[name]
            known = flat_ends.get(name)
            if a == b and known is None:  # which way the flat piece runs: flattened again
                hem = paths[name]
                known = _flat_ends(v, f[labels == names.index(name)], (hem[0], hem[-1]), params)
            spot = LabelSpot(name, pts, at, inward, (a, b), known, rule)
    return Walls(frozenset(inner), facing, hems,
                 {k: e for k, e in flat_ends.items() if e is not None}, spot)  # fmt: skip


def _flat_ends(
    v: Array, faces: NDArray[np.int64], ends: tuple[int, int], params: EffectiveParams
) -> tuple[Array, Array] | None:
    """Where two vertices of a piece lie on the flat piece: the piece flattened again as
    `cover flatten` does (the same solver and settings give the same flat piece, as
    `vents3d` relies on), each vertex by the flat mesh's nearest one in 3D."""
    from scipy.spatial import cKDTree

    from coverengine.errors import CoverError
    from coverengine.flatten.pattern import _panel_mesh, compensation
    from coverengine.flatten.solve import flatten

    mesh, _ = _panel_mesh(v, faces)
    try:
        flat = flatten(
            mesh,
            str(params["flatten.solver"]),
            int(params["flatten.iterations"]),  # type: ignore[arg-type]
            float(params["flatten.slim_tolerance"]),  # type: ignore[arg-type]
            int(params["flatten.max_triangles"]),  # type: ignore[arg-type]
        )
    except (CoverError, ValueError, RuntimeError):
        return None
    uv = np.asarray(flat.uv, dtype=np.float64) * compensation(params)
    _, idx = cKDTree(np.asarray(flat.vertices)).query(v[list(ends)])
    return uv[int(idx[0])], uv[int(idx[1])]


def _bottom_path(v: Array, faces: NDArray[np.int64], near: float) -> list[int] | None:
    """A piece's bottom edge as vertex indices in order: its longest chain of boundary edges
    lying within `near` of its lowest point."""
    if not len(faces):
        return None
    z0 = float(v[faces, 2].min())
    e = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    uniq, count = np.unique(e, axis=0, return_counts=True)
    low = uniq[(count == 1) & (v[uniq[:, 0], 2] <= z0 + near) & (v[uniq[:, 1], 2] <= z0 + near)]
    nbr: dict[int, list[int]] = {}
    for a, b in low.tolist():
        nbr.setdefault(a, []).append(b)
        nbr.setdefault(b, []).append(a)
    best: list[int] = []
    seen: set[int] = set()
    starts = [k for k, n in nbr.items() if len(n) == 1] + list(nbr)
    for s in starts:
        if s in seen:
            continue
        path, prev = [s], -1
        seen.add(s)
        while True:
            nxt = [n for n in nbr[path[-1]] if n != prev and n not in seen]
            if not nxt:
                if len(path) > 2 and path[0] in nbr[path[-1]]:
                    path.append(path[0])  # a closed ring: one piece all round
                break
            prev = path[-1]
            path.append(nxt[0])
            seen.add(nxt[0])
        length = float(np.linalg.norm(np.diff(v[path, :2], axis=0), axis=1).sum())
        if len(path) > 1 and length > float(
            np.linalg.norm(np.diff(v[best, :2], axis=0), axis=1).sum() if len(best) > 1 else 0.0
        ):
            best = path
    return best if len(best) > 1 else None


def _ends(run: HemRun, panel: dict[str, Any]) -> tuple[str, str]:
    """What lies at the start and at the end of a run: the mate of the edge before and after
    it ("" when that is a free edge or a hem)."""
    outline = np.asarray(panel["outline_mm"], dtype=np.float64)
    n = len(outline)
    edges = panel["edges"]
    for k, e in enumerate(edges):
        pts = outline[edge_indices(n, e["range"])]
        if len(pts) == len(run.points) and np.allclose(pts, run.points):
            before, after = edges[k - 1], edges[(k + 1) % len(edges)]
            return (
                str(before.get("mate") or "") if before["kind"] == "seam" else "",
                str(after.get("mate") or "") if after["kind"] == "seam" else "",
            )
    return "", ""


def _along(pts: Array, s: Any) -> Array:
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    acc = np.concatenate([[0.0], np.cumsum(seg)])
    return np.stack([np.interp(s, acc, pts[:, 0]), np.interp(s, acc, pts[:, 1])], axis=-1)


def bend_deg(pts: Array, t: float, half: float) -> float:
    """How much a line on the cover turns in plan between `t - half` and `t + half` (mm along
    it), resampled every `BEND_STEP_MM` (0 on a straight wall; a stretch of length L round a
    corner of radius R turns L / R): the largest turn one way between any two points of the
    stretch (its signed turns added up). Not the sum of every small turn: the bottom edge of
    a cover made from a mesh wiggles by a few mm, and those wiggles, left and right, added up
    to 50-90 degrees on a straight wall (the Wadi sofa's sides, the Blocchi moon's back,
    ADR-155)."""
    length = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
    lo, hi = max(t - half, 0.0), min(t + half, length)
    n = max(int(math.ceil((hi - lo) / BEND_STEP_MM)), 2)
    q = _along(pts, np.linspace(lo, hi, n + 1))
    d = np.diff(q, axis=0)
    d = d[np.linalg.norm(d, axis=1) > 0]
    if len(d) < 2:  # noqa: PLR2004 - a turn needs two directions
        return 0.0
    ang = np.arctan2(d[:, 1], d[:, 0])
    turn = (np.diff(ang) + math.pi) % (2 * math.pi) - math.pi
    heading = np.concatenate([[0.0], np.cumsum(turn)])
    return math.degrees(float(heading.max() - heading.min()))


def arc_position(pts: Array, p: Array) -> float:
    """Where a point lies along a line in plan (mm from its start), by the nearest point."""
    seg = np.diff(pts, axis=0)
    ln = np.linalg.norm(seg, axis=1)
    acc = np.concatenate([[0.0], np.cumsum(ln)])
    rel = np.asarray(p[:2]) - pts[:-1]
    u = np.clip((rel * seg).sum(axis=1) / np.maximum(ln**2, 1e-12), 0.0, 1.0)  # param-ok
    near = pts[:-1] + seg * u[:, None]
    i = int(np.argmin(np.linalg.norm(near - np.asarray(p[:2]), axis=1)))
    return float(acc[i] + u[i] * ln[i])


def has_straight(pts: Array, half: float, limit: float) -> bool:
    """Whether a bottom edge in plan has a stretch of 2 x `half` turning no more than `limit`
    degrees (a round cover's piece has none)."""
    length = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
    stations = np.arange(half, length - half + CORNER_STEP_MM / 2, CORNER_STEP_MM)
    # never past the end: there the stretch would be cut short and seem straighter (ADR-155)
    stations = np.unique(np.minimum(stations, length - half))
    return any(bend_deg(pts, float(t), half) <= limit for t in stations)


BEND_STEP_MM = 25.0  # param-ok: resampling of a bottom edge to measure its turns
CORNER_STEP_MM = 10.0  # param-ok: search step along a bottom edge for a straight stretch
SAME_LENGTH = 0.05  # param-ok: a 3D bottom edge this close in length to the flat one is the same


def _off_corners(
    places: list[tuple[str, float]],
    room: dict[str, list[HemRun]],
    by_name: dict[str, dict[str, Any]],
    walls: Walls,
    params: EffectiveParams,
) -> tuple[list[tuple[str, float]], list[str]]:
    """No vent on a rounded corner (Rens, 9 Oct 2026, the Casto daybed: "geen vents op afgeronde
    hoeken"): a vent whose bottom edge (its width and `features.vent_seam_clearance_mm` either
    side, as from a seam) turns more than `features.vent_corner_max_deg` in plan moves along its
    piece to the nearest
    straight stretch, clear of the piece's other vents. A piece with no straight stretch (a
    round cover) keeps it where it was."""
    w = _p(params, "features.vent_width_mm")
    allowance = _p(params, "stitching.allowance_mm")
    clear = _p(params, "features.vent_seam_clearance_mm")
    limit = _p(params, "features.vent_corner_max_deg")
    half = w / 2 + clear
    out: list[tuple[str, float]] = []
    warnings: list[str] = []
    for k, (name, s_at) in enumerate(places):
        runs = room.get(name, [])
        hem = walls.hems.get(name)
        if len(runs) != 1 or runs[0].kind != "hem" or hem is None:
            out.append((name, s_at))
            continue
        r = runs[0]
        pts, a, b = hem
        length = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
        if abs(length - r.length) > SAME_LENGTH * r.length:
            out.append((name, s_at))
            continue
        start, end = _ends(r, by_name[name])
        # both ends meet the same piece (S37, the Fiora daybed: a cover in two halves): the
        # flat piece tells which end of the 3D edge the flat bottom edge starts at (ADR-155)
        flat = walls.flat_ends.get(name)
        d0, d1 = (float(np.linalg.norm(q - r.points[0])) for q in flat) if flat else (0.0, 0.0)
        if a != b and (start, end) == (a, b):
            ways = [False]
        elif a != b and (start, end) == (b, a):
            ways = [True]
        elif abs(d0 - d1) > r.length / 2:
            ways = [d1 < d0]
        else:  # not known which way round: both must be straight
            ways = [False, True]

        def turn(s: float, pts: Array = pts, length: float = length, ways: list[bool] = ways,
                 scale: float = length / r.length) -> float:  # fmt: skip
            t = s * scale
            return max(bend_deg(pts, length - t if flip else t, half) for flip in ways)

        gap = clear if r.length >= w + 2 * clear else (r.length - w) / 2
        lo, hi = w / 2 + gap, r.length - w / 2 - gap
        s = float(np.clip(s_at, lo, hi)) if hi >= lo else s_at
        if hi < lo or turn(s) <= limit:
            out.append((name, s))
            continue
        others = [x for n, x in out if n == name] + [x for n, x in places[k + 1 :] if n == name]
        stations = np.arange(lo, hi + CORNER_STEP_MM / 2, CORNER_STEP_MM)
        cands = sorted(stations, key=lambda c: abs(c - s))
        best = next((float(c) for c in cands
                     if all(abs(c - o) >= w + 2 * allowance for o in others)
                     and turn(float(c)) <= limit), None)  # fmt: skip
        if best is None:
            if has_straight(pts, half, limit):  # straight room, but the other vents hold it
                warnings.append(f"air vent {k + 1} on {name} stands on a rounded corner: "
                                "no free straight stretch on that piece")  # fmt: skip
            out.append((name, s))  # a piece round all along (a round cover) keeps it
        else:
            out.append((name, best))
    return out, warnings


def inner_skirts(model_dir: Any, params: EffectiveParams) -> frozenset[str]:
    """Skirt pieces on an inner wall (ADR-093), see `vent_walls`."""
    return frozenset(n for n in vent_walls(model_dir, params).inner if n.startswith("skirt"))


def _spread(
    pieces: list[str],
    lengths: dict[str, float],
    n: int,
    same: Any,
) -> dict[str, int]:
    """`n` vents over `pieces` (Rens, 8 Oct 2026: "the right number, but too many at the back"):
    first one per piece, a side not served yet before one that is, the longest first; then each
    further vent to the piece with the most length per vent (the longest walls get two)."""
    order = sorted(pieces, key=lambda p: (-lengths[p], p))
    counts = dict.fromkeys(order, 0)
    served: list[str] = []
    left = n
    while left > 0 and any(counts[p] == 0 for p in order):
        new = [p for p in order if counts[p] == 0 and not any(same(p, q) for q in served)]
        p = new[0] if new else next(q for q in order if counts[q] == 0)
        counts[p] = 1
        served.append(p)
        left -= 1
    while left > 0 and order:
        p = max(order, key=lambda q: (lengths[q] / (counts[q] + 1), -order.index(q)))
        counts[p] += 1
        left -= 1
    return counts


def per_side(
    lengths: dict[str, float], params: EffectiveParams, same: Any = None
) -> dict[str, int]:
    """Vents per side of the cover: one per full metre of that side, at least one (owner, 1 Oct
    2026: each side separately; 2.10 m: 2, 2.90 m: 2, 3.10 m: 3, 1.40 m: 1). A number written
    on the drawing (`features.vents_total`) always wins: one on every side first, then the
    longest sides get more (Rens, 8 Oct 2026; ADR-101)."""
    total = int(params["features.vents_total"])
    if total <= 0 or not lengths:
        return {k: vent_count(v, params) for k, v in lengths.items()}
    return _spread(list(lengths), lengths, total, same or (lambda a, b: a == b))


@dataclass
class HemRun:
    panel: str
    points: Array  # along the hem, in the panel's own coordinates
    length: float
    kind: str = "hem"  # hem: the cover's lower end; above: the seam over a skirt too low for a vent


def _hem_runs(panels: list[dict[str, Any]], skirt_order: list[str]) -> list[HemRun]:
    by_name = {p["name"]: p for p in panels}
    runs = []
    for name in skirt_order:
        p = by_name[name]
        outline = np.asarray(p["outline_mm"], dtype=np.float64)
        for e in p["edges"]:
            if e["kind"] == "hem":
                pts = outline[edge_indices(len(outline), e["range"])]
                seg = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
                runs.append(HemRun(name, pts, seg))
    return runs


def skirt_order(panels: list[dict[str, Any]]) -> list[str]:
    """Skirt panels in order round the cover (following the vertical seams between them)."""
    skirts = [p["name"] for p in panels if p["name"].startswith("skirt")]
    if len(skirts) <= 1:
        return skirts
    nxt: dict[str, list[str]] = {s: [] for s in skirts}
    for p in panels:
        if p["name"] not in nxt:
            continue
        for e in p["edges"]:
            if e["kind"] == "seam" and e.get("mate") in nxt and e["mate"] not in nxt[p["name"]]:
                nxt[p["name"]].append(e["mate"])
    order, seen = [skirts[0]], {skirts[0]}
    while True:
        cand = [s for s in sorted(nxt[order[-1]]) if s not in seen]
        if not cand:
            break
        order.append(cand[0])
        seen.add(cand[0])
    order += [s for s in skirts if s not in seen]
    return order


def _point_along(pts: Array, s: float) -> tuple[Array, Array]:
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    acc = np.concatenate([[0.0], np.cumsum(seg)])
    s = float(np.clip(s, 0.0, acc[-1]))
    i = int(np.clip(np.searchsorted(acc, s) - 1, 0, len(seg) - 1))
    t = (pts[i + 1] - pts[i]) / (seg[i] or 1.0)
    return pts[i] + t * (s - acc[i]), t


def _run(outline: Array, e: dict[str, Any], name: str, kind: str) -> HemRun:
    pts = outline[edge_indices(len(outline), e["range"])]
    return HemRun(name, pts, float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()), kind)


def vent_bases(
    panels: list[dict[str, Any]], params: EffectiveParams, skip: frozenset[str] = frozenset()
) -> tuple[dict[str, list[HemRun]], list[str]]:
    """Where vents can stand, per piece: the runs of its bottom edge (ADR-101).

    With the edges' heights in `pattern.json` (`z_mm`): every piece's hem at the cover's lower
    end, never a free edge higher up (C24's vent hung upside down from the top of a wall); and
    over a skirt too low for a vent, the seam on top of it (`features.vent_above_low_skirt`;
    a box cover's 12 cm band, Rens 8 Oct 2026). Without them (an older pattern.json): the skirt
    pieces' hems, as before. `skip`: pieces that never get one (the inner walls, only with
    `features.vent_inner_walls` off; ADR-110)."""
    warnings: list[str] = []
    need = (
        _p(params, "features.vent_above_hem_mm")
        + _p(params, "features.vent_min_height_mm")
        + _p(params, "stitching.allowance_mm")
    )
    height = {p["name"]: float(np.ptp(np.asarray(p["outline_mm"])[:, 1])) for p in panels}
    edges = [e for p in panels for e in p["edges"]]
    has_z = bool(edges) and all("z_mm" in e for e in edges)
    out: dict[str, list[HemRun]] = {}
    low: dict[str, float] = {}  # skirt too low for a vent -> the height of its top
    if not has_z:
        for r in _hem_runs(panels, [n for n in skirt_order(panels) if n not in skip]):
            if height.get(r.panel, 0.0) >= need:
                out.setdefault(r.panel, []).append(r)
            else:
                low[r.panel] = 0.0
    else:
        hems = [e["z_mm"][0] for e in edges if e["kind"] == "hem"]
        lowest = min(hems) if hems else 0.0
        reach = _p(params, "features.vent_min_height_mm")  # higher than this is no bottom hem
        for p in panels:
            name = p["name"]
            if name in skip:
                continue
            outline = np.asarray(p["outline_mm"], dtype=np.float64)
            runs = [_run(outline, e, name, "hem") for e in p["edges"]
                    if e["kind"] == "hem" and e["z_mm"][1] <= lowest + reach]  # fmt: skip
            if not runs:
                continue
            top = max(e["z_mm"][1] for e in p["edges"])
            if name.startswith("skirt") and top - lowest < need:
                low[name] = top
                continue
            out[name] = runs
        if params["features.vent_above_low_skirt"]:
            for p in panels:
                name = p["name"]
                if name in skip or name in out or name in low:
                    continue
                outline = np.asarray(p["outline_mm"], dtype=np.float64)
                runs = [_run(outline, e, name, "above") for e in p["edges"]
                        if e["kind"] == "seam" and e.get("mate") in low
                        and e["z_mm"][1] <= low[e["mate"]] + reach]  # fmt: skip
                if runs:
                    out[name] = runs
            # the low skirts handed their vents up; one that found no piece above is warned
            served = {e.get("mate") for p in panels if p["name"] in out for e in p["edges"]}
            low = {k: v for k, v in low.items() if k not in served}
        out.update(_above_by_hand(panels, params, skip, out, lowest, reach))
    for name in sorted(low):
        side = side_of(name).removeprefix("skirt-") or "skirt"
        warnings.append(
            f"no air vent on the {side}: the skirt there is lower than {need / MM_PER_CM:.1f} cm"
        )
    return out, warnings


def _above_by_hand(
    panels: list[dict[str, Any]],
    params: EffectiveParams,
    skip: frozenset[str],
    bases: dict[str, list[HemRun]],
    lowest: float,
    reach: float,
) -> dict[str, list[HemRun]]:
    """A piece a person names in `features.vent_positions` that has no bottom hem: its seam on
    top of a piece standing on the hem is its bottom edge, so the vent goes one panel up, over
    that seam (Rens on D1/D2, 15 Oct 2026: the side vents on the sloping side panels, not
    shrunk to 11 cm on the 18 cm side wall; ADR-142). Only by hand: the rule keeps a low wall's
    lower opening (owner, 1 Oct 2026). The seam must be the lower piece's top (within
    `features.vent_min_height_mm` of it), never a free edge and never a slanting side seam."""
    named = {x.partition("@")[0].strip() for x in str(params["features.vent_positions"]).split(",")}
    top = {p["name"]: max(e["z_mm"][1] for e in p["edges"]) for p in panels if p["edges"]}
    standing = {
        p["name"]
        for p in panels
        if any(e["kind"] == "hem" and e["z_mm"][1] <= lowest + reach for e in p["edges"])
    }
    out: dict[str, list[HemRun]] = {}
    for p in panels:
        name = p["name"]
        if name not in named or name in bases or name in skip:
            continue
        outline = np.asarray(p["outline_mm"], dtype=np.float64)
        runs = [_run(outline, e, name, "above") for e in p["edges"]
                if e["kind"] == "seam" and e.get("mate") in standing
                and e["z_mm"][0] >= top[e["mate"]] - reach]  # fmt: skip
        if runs:
            out[name] = runs
    return out


def _explicit(
    text: str, bases: dict[str, list[HemRun]]
) -> tuple[list[tuple[str, float, float | None]], list[str]]:
    """`features.vent_positions`: "piece@fraction[@cm], ..." -> (piece, mm along its bottom
    edge, the vent's bottom this high above that edge in mm or None for the usual height).
    The height by hand lifts a vent off a fold in its piece (Rens on L3, 15 Oct 2026: a 7.6 cm
    band and the chamfer above it are one piece; the vent goes on the chamfer, ADR-144)."""
    out: list[tuple[str, float, float | None]] = []
    warnings: list[str] = []
    for item in (x.strip() for x in text.split(",")):
        if not item:
            continue
        name, _, rest = item.partition("@")
        frac, _, high = rest.partition("@")
        name = name.strip()
        try:
            at = float(frac) if frac.strip() else 0.5  # param-ok: no fraction: the middle
            lift = float(high) * MM_PER_CM if high.strip() else None
        except ValueError:
            warnings.append(f"vent_positions: {item!r} is not piece@fraction[@cm]")
            continue
        if lift is not None and lift < 0:
            warnings.append(f"vent_positions: {item!r} has a height below its edge")
            continue
        if name not in bases:
            warnings.append(f"vent_positions: {name} has no bottom edge for a vent")
            continue
        total = sum(r.length for r in bases[name])
        out.append((name, float(np.clip(at, 0.0, 1.0)) * total, lift))
    return out, warnings


def _sides(names: list[str], panels: list[dict[str, Any]], same: Any) -> list[list[str]]:
    """Pieces that join and face the same way are one side of the cover (for one per metre)."""
    parent = {n: n for n in names}

    def root(n: str) -> str:
        while parent[n] != n:
            n = parent[n]
        return n

    for p in panels:
        if p["name"] not in parent:
            continue
        for e in p["edges"]:
            m = e.get("mate")
            if e["kind"] == "seam" and m in parent and same(p["name"], m):
                parent[root(m)] = root(p["name"])
    groups: dict[str, list[str]] = {}
    for n in names:
        groups.setdefault(root(n), []).append(n)
    return list(groups.values())


def _facing_sides(
    names: list[str],
    panels: list[dict[str, Any]],
    facing: dict[str, tuple[float, float]],
    cos: float,
) -> list[list[str]]:
    """The sides of the cover for one per metre (ADR-101): pieces that join and face within
    `vent_wall_angle_deg` of each other (`cos`), the most alike first, and a side never wider
    than twice that angle: every piece of it faces within 90 degrees of every other (ADR-155).
    Joined pair by pair, a side chained round an angled cover: the Vento angled hocker's right
    and the back beside it, 115 degrees apart, were one side, so the back lost its vent.
    Without the way a piece faces, the pieces of one named side (`side_of`)."""

    def dot(a: str, b: str) -> float | None:
        fa, fb = facing.get(a), facing.get(b)
        return None if fa is None or fb is None else fa[0] * fb[0] + fa[1] * fb[1]

    def alike(a: str, b: str, least: float) -> bool:
        d = dot(a, b)
        return side_of(a) == side_of(b) if d is None else d >= least - SAME_FACING

    wide = math.cos(2 * math.acos(max(-1.0, min(1.0, cos))))
    pairs = set()
    for p in panels:
        for e in p["edges"]:
            a, b = p["name"], e.get("mate")
            if e["kind"] == "seam" and a in names and b in names and a != b and alike(a, b, cos):
                d = dot(a, b)
                pairs.add((-(1.0 if d is None else d), *sorted((a, b))))
    group = {n: [n] for n in names}
    for _, a, b in sorted(pairs):
        ga, gb = group[a], group[b]
        if ga is not gb and all(alike(x, y, wide) for x in ga for y in gb):
            ga.extend(gb)
            for n in gb:
                group[n] = ga
    out: list[list[str]] = []
    for n in names:
        if not any(group[n] is g for g in out):
            out.append(group[n])
    return out


def cover_sides(
    panels: list[dict[str, Any]], facing: dict[str, tuple[float, float]]
) -> list[list[str]]:
    """The cover's sides for the vents (ADR-155): pieces that join on one of its four sides
    (`quadrant`), as `place_vents` counts one per metre."""
    names = sorted(p["name"] for p in panels)
    return _sides(names, panels, lambda a, b: quadrant(a, facing) == quadrant(b, facing))


SAME_FACING = 1e-9  # param-ok: rounding in comparing two directions


SHORT_PIECE = re.compile(r"^no room for an air vent on (\S+): ")


def vent_warnings_split(
    warnings: list[str],
    panels: list[dict[str, Any]],
    vented: set[str],
    facing: dict[str, tuple[float, float]],
) -> tuple[list[str], list[str]]:
    """The air vent warnings of an export as (problems, notes) (ADR-155). "No room for an air
    vent on <piece>" (a piece too short for one, `place_vents`) is a note when another piece of
    its side (`cover_sides`) has a vent: the side keeps its vent (the Casto high back's 27 cm
    end pieces of the back beside skirt-back-2's vent). A side with no vent at all, a vent on a
    rounded corner (ADR-134), a vent that does not fit: problems."""
    side = {n: k for k, group in enumerate(cover_sides(panels, facing)) for n in group}
    served = {side[n] for n in vented if n in side}
    problems, notes = [], []
    for w in warnings:
        if "air vent" not in w:
            continue
        m = SHORT_PIECE.match(w)
        if m and m.group(1) in side and side[m.group(1)] in served:
            notes.append(w)
        else:
            problems.append(w)
    return problems, notes


def place_vents(
    panels: list[dict[str, Any]],
    params: EffectiveParams,
    walls: frozenset[str] | Walls = frozenset(),
) -> tuple[dict[str, list[Array]], list[str]]:
    """Vent openings per piece (rectangles in the piece's coordinates), and warnings.

    `walls`: `vent_walls` (or only the set of inner pieces). The rule (ADR-101, Rens 8 Oct 2026):
    every side of the cover gets vents, the seen front too, one in the middle of each piece
    first, a side not served yet before one that is; the drawing's number
    (`features.vents_total`) is kept, the extra ones go to the longest pieces; without a number,
    one per full metre of each side. All at one height (`features.vent_align`). Per model,
    `features.vent_positions` places them by hand."""
    if isinstance(walls, frozenset):
        walls = Walls(inner=walls)
    warnings: list[str] = []
    skip = frozenset() if params["features.vent_inner_walls"] else walls.inner
    bases, base_warnings = vent_bases(panels, params, skip)
    warnings += base_warnings
    w = _p(params, "features.vent_width_mm")
    allowance = _p(params, "stitching.allowance_mm")
    # a piece whose bottom edge is too short for a vent hands it on (the count is kept); with
    # features.vent_short_piece_ok it has none and that is no warning (owner, QUESTIONS 81)
    short_ok = bool(params["features.vent_short_piece_ok"])
    room = {}
    for name, runs in bases.items():
        longest = max(r.length for r in runs)
        if longest - w >= 2 * allowance:
            room[name] = runs
        elif not short_ok:
            warnings.append(
                f"no room for an air vent on {name}: {longest / MM_PER_CM:.0f} cm "
                f"of hem, a vent needs {(w + 2 * allowance) / MM_PER_CM:g} cm"
            )
    lengths = {n: sum(r.length for r in runs) for n, runs in room.items()}
    cos = math.cos(math.radians(_p(params, "features.vent_wall_angle_deg")))

    def same(a: str, b: str) -> bool:
        fa, fb = walls.facing.get(a), walls.facing.get(b)
        if fa is None or fb is None:
            return side_of(a) == side_of(b)
        return fa[0] * fb[0] + fa[1] * fb[1] >= cos

    places: list[tuple[str, float]] = []
    lifts: dict[int, float] = {}  # a height by hand, per place
    text = str(params["features.vent_positions"]).strip()
    if text:
        given, more = _explicit(text, room)
        warnings += more
        places = [(n, at) for n, at, _ in given]
        lifts = {i: h for i, (_, _, h) in enumerate(given) if h is not None}
    elif lengths:
        if int(params["features.vents_total"]) > 0:
            counts = per_side(lengths, params, same)
        else:
            counts = {}
            for side in _facing_sides(sorted(lengths), panels, walls.facing, cos):
                n = vent_count(sum(lengths[k] for k in side), params)
                counts.update(_spread(side, lengths, n, same))
        for name in sorted(counts, key=lambda k: (-lengths[k], k)):
            k = counts[name]
            places += [(name, (j + 0.5) * lengths[name] / k) for j in range(k)]  # param-ok: middles
    by_name = {p["name"]: p for p in panels}
    if places and not text and not params["features.vent_on_corners"]:
        places, more = _off_corners(places, room, by_name, walls, params)
        warnings += more
    out: dict[str, list[Array]] = {}
    for k, (name, s_at) in enumerate(places, start=1):
        acc = 0.0
        runs = room[name]
        for r in runs:
            if s_at <= acc + r.length or r is runs[-1]:
                rect, problem = _vent_at(by_name[name], r, s_at - acc, params, k, lifts.get(k - 1))
                if problem:
                    warnings.append(problem)
                if rect is not None:
                    out.setdefault(name, []).append(rect)
                break
            acc += r.length
    return out, warnings


def _vent_at(
    panel: dict[str, Any],
    r: HemRun,
    local: float,
    params: EffectiveParams,
    k: int,
    lift_by_hand: float | None = None,
) -> tuple[Array | None, str]:
    """One vent opening on `panel`, `local` mm along its bottom run `r`; `lift_by_hand`: its
    bottom this far above the run (`features.vent_positions` "piece@fraction@cm")."""
    w = _p(params, "features.vent_width_mm")
    full_h = _p(params, "features.vent_height_mm")
    above = _p(params, "features.vent_above_hem_mm")
    clear = _p(params, "features.vent_seam_clearance_mm")
    allowance = _p(params, "stitching.allowance_mm")
    least_h = _p(params, "features.vent_min_height_mm")
    # a short piece still gets its vent (owner, 1 Oct 2026): centred, as far from the seams
    # as it can be, at least the seam allowance
    gap = clear if r.length >= w + 2 * clear else (r.length - w) / 2
    if gap < allowance:
        return None, (
            f"no room for air vent {k} on {r.panel}: {r.length / MM_PER_CM:.0f} cm "
            f"of hem, a vent needs {(w + 2 * allowance) / MM_PER_CM:g} cm"
        )
    local = float(np.clip(local, w / 2 + gap, r.length - w / 2 - gap))
    centre, t = _point_along(r.points, local)
    up = np.array([-t[1], t[0]])  # into the panel (counter-clockwise outline)
    poly = shapely.Polygon(np.asarray(panel["outline_mm"]))
    # the height of the piece where the vent goes (a sloping piece is lower at one end), over
    # the vent's whole width
    tall = _height_at(poly, centre, t, up, w)
    if lift_by_hand is not None:
        above = lift_by_hand
    room_h = tall - above - allowance
    h = min(full_h, math.floor(room_h / MM_PER_CM) * MM_PER_CM)  # whole cm
    if h < least_h:
        return None, f"no air vent {k} on {r.panel}: only {tall / MM_PER_CM:.1f} cm high there"
    # where on the skirt's height (owner 30 Sep: 5 cm above the hem; a drawing's "at Top")
    lift = above
    align = params["features.vent_align"]
    if lift_by_hand is not None:
        pass  # a person's height wins over the alignment
    elif r.kind == "hem" and align == "top":
        lift = max(above, tall - _p(params, "features.vent_below_top_mm") - h)
    elif r.kind == "hem" and align == "middle":
        lift = max(above, (tall - h) / 2)
    rect = _opening(centre + up * lift, t, up, w, h)
    # a curved or sloping piece: lower the opening a cm at a time until it fits
    while not _fits(poly, rect, allowance) and h - MM_PER_CM >= least_h:
        h -= MM_PER_CM
        rect = _opening(centre + up * lift, t, up, w, h)
    if not _fits(poly, rect, allowance):
        return rect, (
            f"air vent {k} does not fit in {r.panel}, even {least_h / MM_PER_CM:g} cm high: "
            "the piece is too low or too curved there"
        )
    return rect, ""


def centred(text: str, at: Array, height: float) -> tuple[str, Array, float]:
    """Pen text centred on `at` (the PEN layer places text by its baseline's start)."""
    from coverengine.export.strokefont import text_width

    return text, at - [text_width(text, height) / 2, height / 2], height


def hood_dims(params: EffectiveParams) -> tuple[float, float, float, float]:
    """The vent hood's SEWN sizes (one hood for every vent of a cover; Rens/Kevin, T1 drawing by
    Wahab, 2 Dec 2026, ADR-185; sewn, not cut: Wahab's BOM of 15 Dec 2026 cuts the hood
    `stitching.allowance_mm` larger all round, owner 17 Dec 2026): its open lower edge's width, its
    top edge's width (sewn to the cover), its height, and the height of the straight strip at the
    open lower edge that holds the logo. The height is the opening's (`features.vent_height_mm`)
    plus `features.vent_hood_over_opening_mm`, so a cover with lower vents gets a shorter taper;
    the widths stay. An opening lowered on a low piece keeps the cover's hood (owner, 1 Oct
    2026)."""
    over = _p(params, "features.vent_hood_over_opening_mm")
    height = _p(params, "features.vent_height_mm") + over
    strip = min(_p(params, "features.vent_hood_strip_mm"), height)
    return (
        _p(params, "features.vent_hood_bottom_width_mm"),
        _p(params, "features.vent_hood_top_width_mm"),
        height,
        strip,
    )


def hood_size(params: EffectiveParams) -> tuple[float, float]:
    """The vent hood piece's cut bounding box: its widest sewn width and its sewn height, each
    with `stitching.allowance_mm` on both sides (ADR-185; Wahab's BOM: 33 x 31 cm)."""
    bottom, top, height, _ = hood_dims(params)
    a = _p(params, "stitching.allowance_mm")
    return max(bottom, top) + 2 * a, height + 2 * a


def hood_outline(params: EffectiveParams) -> Array:
    """The hood's cut outline (ADR-185), counter-clockwise from the open lower edge's left end:
    the sewn hood (a straight strip of the bottom width `strip` high, then the sides tapering
    straight to the top edge, centred) grown by `stitching.allowance_mm` all round, its corners
    mitred. x runs along the open lower edge, y up from it to the top edge; the sewn hood lies
    the allowance inside the cut."""
    bottom, top, height, strip = hood_dims(params)
    a = _p(params, "stitching.allowance_mm")
    width = max(bottom, top)
    lo, hi = (width - bottom) / 2, (width - top) / 2
    sewn = np.array([[lo, 0.0], [width - lo, 0.0], [width - lo, strip], [width - hi, height],
                     [hi, height], [lo, strip]]) + a  # fmt: skip
    if a <= 0:
        return sewn
    # each side moved the allowance outward, the corners where neighbours meet (a convex piece)
    n = len(sewn)
    out = []
    for k in range(n):
        p0, p1, p2 = sewn[k - 1], sewn[k], sewn[(k + 1) % n]
        u0 = (p1 - p0) / np.linalg.norm(p1 - p0)
        u1 = (p2 - p1) / np.linalg.norm(p2 - p1)
        o0 = p1 + np.array([u0[1], -u0[0]]) * a  # counter-clockwise: the right is outside
        o1 = p1 + np.array([u1[1], -u1[0]]) * a
        den = u0[0] * u1[1] - u0[1] * u1[0]
        if abs(den) < STRAIGHT_ON:
            out.append(o1)
            continue
        t = ((o1[0] - o0[0]) * u1[1] - (o1[1] - o0[1]) * u1[0]) / den
        out.append(o0 + u0 * t)
    return np.asarray(out, dtype=np.float64)


def _inset_open(line: Array, d: float) -> Array:
    """An open polyline running clockwise round a piece (inside on its right) moved `d` inward,
    each corner where the moved segments meet (mitred); its ends stay on the lines through the
    first and last segments, as far along as the original ends. Repeated points are dropped."""
    pts = [line[0]]
    for q in line[1:]:
        if float(np.linalg.norm(q - pts[-1])) > SIMPLIFY_MM:
            pts.append(q)
    seg = np.asarray(pts, dtype=np.float64)
    dirs = np.diff(seg, axis=0)
    dirs /= np.linalg.norm(dirs, axis=1)[:, None]
    normals = np.column_stack([dirs[:, 1], -dirs[:, 0]])  # the right of the direction: inside
    out = [seg[0] + normals[0] * d]
    for k in range(1, len(dirs)):
        p0, u0 = seg[k] + normals[k - 1] * d, dirs[k - 1]
        p1, u1 = seg[k] + normals[k] * d, dirs[k]
        den = u0[0] * u1[1] - u0[1] * u1[0]
        if abs(den) < STRAIGHT_ON:  # straight on: one point
            out.append(p1)
            continue
        t = ((p1[0] - p0[0]) * u1[1] - (p1[1] - p0[1]) * u1[0]) / den
        out.append(p0 + u0 * t)
    out.append(seg[-1] + normals[-1] * d)
    return np.asarray(out, dtype=np.float64)


def logo_frame(params: EffectiveParams) -> Array | None:
    """The logo's frame on the vent hood, in the hood piece's coordinates (x along its width,
    y up from its open lower edge to its top edge, the one sewn to the cover); closed, five
    points, bottom left first: the square round the round logo (`logo_circle` is the logo
    itself, the pen draws that). None when the vents carry no logo (`features.vent_logo`).

    Round, `features.vent_logo_diameter_mm` across, centred across the hood, its lowest point
    `features.vent_logo_above_strip_mm` above the top of the hood's strip, the fold the plastic
    insert sits in (Rick, 17 Dec 2026, ADR-190; before, a frame inside the strip, ADR-185).

    The one place the frame is computed: the PEN layer of cut.dxf draws it on the hood
    (`_vent_pieces`) and the 3D view shows it where the sewn hood puts it (`logo_on_cover`,
    ADR-146)."""
    if not params["features.vent_logo"]:
        return None
    width, _ = hood_size(params)
    _, _, _, strip = hood_dims(params)
    a = _p(params, "stitching.allowance_mm")
    d = _p(params, "features.vent_logo_diameter_mm")
    x0 = width / 2 - d / 2
    y0 = a + strip + _p(params, "features.vent_logo_above_strip_mm")  # the strip's top on the cut
    return np.array([[x0, y0], [x0 + d, y0], [x0 + d, y0 + d], [x0, y0 + d], [x0, y0]])


def logo_circle(frame: Array) -> Array:
    """The round logo inside its square `frame` (`logo_frame`), closed, for the PEN layer."""
    centre = frame[:4].mean(axis=0)
    r = float(np.ptp(frame[:, 0])) / 2
    t = np.linspace(0.0, 2 * math.pi, LOGO_STEPS + 1)
    return np.column_stack([centre[0] + r * np.cos(t), centre[1] + r * np.sin(t)])


def logo_on_cover(rect: Array, params: EffectiveParams) -> Array | None:
    """Where a vent's logo frame (`logo_frame`) lies on the cover panel once its hood is sewn
    on and hangs down over the opening `rect` (bottom start, bottom end, top end, top start, in
    the panel's flat coordinates): the hood's top stitch line on the ring a seam allowance
    above the opening (the PEN line where the hood's edge goes), the hood centred on the
    opening. Its sides are sewn down the ring's sides, so its open lower edge (the logo strip,
    ADR-185) reaches the ring's bottom and any extra length stands out as the hood's bulge: a
    point of the hood lies on the cover that share of the ring's height under the stitch line
    that it lies of the hood's length on the piece; across, its place from the hood's middle
    is kept (the hood is symmetric). The frame's points keep their order (bottom left first,
    as on the hood)."""
    frame = logo_frame(params)
    if frame is None:
        return None
    rect = np.asarray(rect, dtype=np.float64)
    a = _p(params, "stitching.allowance_mm")
    width, height = hood_size(params)
    along = rect[1] - rect[0]
    along = along / (np.linalg.norm(along) or 1.0)
    up = rect[3] - rect[0]
    up = up / (np.linalg.norm(up) or 1.0)
    seam_mid = (rect[2] + rect[3]) / 2 + up * a  # the hood's top stitch line, its middle
    ring = float(np.linalg.norm(rect[3] - rect[0])) + 2 * a  # the PEN ring's height
    # the sewn hood runs from its top stitch line (an allowance under the cut's top) to its
    # folded open edge (an allowance over the cut's bottom)
    below = ((height - a) - frame[:, 1]) * ring / (height - 2 * a)  # under the stitch line
    out: Array = seam_mid + np.outer(frame[:, 0] - width / 2, along) - np.outer(below, up)
    return out


def _vent_pieces(count: int, params: EffectiveParams, start: int) -> list[Piece]:
    if count == 0:
        return []
    w = _p(params, "features.vent_width_mm")
    h = _p(params, "features.vent_height_mm")
    a = _p(params, "stitching.allowance_mm")
    label = _p(params, "pen.label_height_mm")

    def rect(name: str, i: int, width: float, height: float, note: str) -> Piece:
        cut = np.array([[0.0, 0.0], [width, 0.0], [width, height], [0.0, height]])
        return Piece(
            id=f"P{i}",
            name=name,
            quantity=count,
            cut=cut,
            net=None,
            pen_text=[(f"P{i} {name.upper()}", np.array([width / 2, height / 2]), label)],
            note=note,
        )

    hw, hh = hood_size(params)
    _, _, _, strip = hood_dims(params)
    hood = rect("vent-hood", start, hw, hh, "vent hood, holds the plastic insert (to confirm)")
    # tapered (Rens/Kevin, T1 drawing by Wahab, 2 Dec 2026, ADR-185): a straight strip at the
    # open lower edge, the sides tapering to the top edge sewn to the cover
    hood.cut = hood_outline(params)
    # which way up it is sewn (T1, 16 Oct 2026: the hood had no mark of it): the stitch lines
    # along its top and sides, open at the bottom; TOP, an UP arrow and OPEN EDGE; its name in
    # the middle, out of the logo's way; the strip's top edge across it
    sides = np.vstack([hood.cut[:1], hood.cut[:0:-1]])  # up the left, the top, down the right
    hood.pen_lines.append(_inset_open(sides, a))
    edge = float(hood.cut[0][0])  # the cut's straight sides, beside the strip
    hood.pen_lines.append(np.array([[edge, a + strip], [hw - edge, a + strip]]))  # strip's top
    hood.pen_text = [
        centred(hood.pen_text[0][0], np.array([hw / 2, hh / 2]), label),
        centred("TOP: SEW TO COVER", np.array([hw / 2, hh - a - label]), label * 0.6),
        centred("OPEN EDGE, INSERT", np.array([hw / 2, a + strip + label * 0.6]), label * 0.6),
    ]
    tail = np.array([hw / 2, hh / 2 + label])
    tip = tail + [0.0, MARK_LENGTH * label]
    head = MARK_LENGTH * label / 4
    hood.pen_lines.append(np.array([tail, tip]))
    hood.pen_lines.append(np.array([tip + [-head, -head], tip, tip + [head, -head]]))
    frame = logo_frame(params)
    if frame is not None:
        # every air vent carries the logo (owner, 1 Oct 2026): its place on the hood, in pen
        hood.logo = frame
        hood.pen_lines.append(logo_circle(frame))
        hood.pen_text.append(centred("LOGO", frame[:4].mean(axis=0), label * 0.8))
        hood.note = "vent hood with the logo; holds the plastic insert"
    return [
        hood,
        rect(
            "vent-membrane",
            start + 1,
            w + 2 * a,
            h + 2 * a,
            "vent membrane, against dirt (to confirm)",
        ),
    ]


def finish(
    doc: dict[str, Any], params: EffectiveParams, inner: frozenset[str] | Walls = frozenset()
) -> tuple[list[Piece], list[str]]:
    """Finished pieces from a PatternSet (`pattern.json`); `inner`: `vent_walls`, see
    `place_vents`."""
    warnings: list[str] = []
    panels = doc["panels"]
    ids = {p["name"]: p["id"] for p in panels}
    label = _p(params, "pen.label_height_mm")
    welded = params["construction.method"] == "welded"
    overlap = _p(params, "welding.overlap_mm")
    vents, vent_warnings = place_vents(panels, params, inner)
    warnings += vent_warnings
    from coverengine import connect

    zips, open_sides, zip_warnings = connect.zipper_edges(panels, params)
    warnings += zip_warnings
    walls = inner if isinstance(inner, Walls) else Walls(inner=inner)
    hem_pts = [h[0] for h in walls.hems.values()]
    centre = np.vstack(hem_pts).mean(axis=0) if hem_pts else None
    revision = f"{doc['model_id']} r{doc['parameter_hash'][:6]}"  # param-ok: short revision id
    pieces: list[Piece] = []
    zipper_lines: dict[str, list[Array]] = {}  # per piece its zipper edges (the label keeps off)
    for p in panels:
        outline = np.asarray(p["outline_mm"], dtype=np.float64)
        n = len(outline)
        # an open side's edges and its neighbours' mating edges are zipper edges (ADR-169)
        edges = [{**e, "kind": "zipper"} if (p["name"], k) in zips else e
                 for k, e in enumerate(p["edges"])]  # fmt: skip
        distances = [allowance_of(e, p["name"], params) for e in edges]
        cut = cut_outline(outline, edges, distances)
        piece = Piece(p["id"], p["name"], int(p["quantity"]), cut, outline)
        poly = shapely.Polygon(outline)
        for e, d in zip(edges, distances, strict=True):
            pts = outline[edge_indices(n, e["range"])]
            info = {k: e[k] for k in ("kind", "seam", "mate", "lap_side") if k in e}
            info["allowance_mm"] = d
            info["length_mm"] = e["length_2d_mm"]
            piece.edges.append(info)
            if e["kind"] == "zipper":
                zipper_lines.setdefault(p["name"], []).append(pts)
            if d > 0:  # the stitch line, or the hem fold line
                piece.pen_lines.append(pts)
            if e["kind"] == "hem" and d > 0 and params["hem.type"] == "drawcord_channel":
                # the bottom drawcord (owner, 1 Oct 2026: every cover): say what the fold is
                mid = pts[len(pts) // 2]
                piece.pen_text.append(
                    (f"HEM {d / MM_PER_CM:g} CM: BOTTOM CORD CHANNEL", mid + [0.0, label],
                     label * 0.6)
                )  # fmt: skip
            if welded and e["kind"] == "seam" and d == 0 and params["welding.guide_line"]:
                guide = inward_line(pts, poly, overlap)
                if guide is not None:
                    piece.pen_lines.append(guide)
        for m in p["pen"]:
            at = np.asarray(m["at"], dtype=np.float64)
            if m["type"] == "label":
                piece.pen_text.append((f"{p['id']} {m['text']}", at, label))
                piece.pen_text.append((revision, at - [0.0, 1.5 * label], label * 0.6))
            elif m["type"] == "seam_label":
                mate = m["text"].removeprefix("TO ").lower()
                ref = ids.get(mate, "")
                piece.pen_text.append(
                    (f"TO {ref} {mate.upper()}".replace("  ", " "), at, label * 0.6)
                )
            elif m["type"] == "arrow_up":
                length = float(m["length"])
                tip = at + [0.0, length]
                head = length / 4
                piece.pen_lines.append(np.array([at, tip]))
                piece.pen_lines.append(np.array([tip + [-head, -head], tip, tip + [head, -head]]))
            elif m["type"] == "tick":
                end = at + np.asarray(m["dir"]) * float(m["length"])
                piece.pen_lines.append(np.array([at, end]))
            elif m["type"] == "fold":  # one piece folded here instead of a seam (ADR-055)
                line = np.asarray(m["points"], dtype=np.float64)
                piece.pen_lines.append(line)
                piece.pen_text.append(("FOLD", line.mean(axis=0), label * 0.6))
        for rect in vents.get(p["name"], []):
            piece.openings.append(rect)
            on_cover = logo_on_cover(rect, params)
            if on_cover is not None:
                piece.logos.append(on_cover)
            # where the hood's edge goes: the opening grown by the seam allowance
            ring = shapely.Polygon(rect).buffer(
                _p(params, "stitching.allowance_mm"), join_style="mitre"
            )
            piece.pen_lines.append(np.asarray(ring.exterior.coords, dtype=np.float64))
        if zips:
            kinds = [str(e["kind"]) for e in edges]
            if "zipper" in kinds:
                mine = p["name"] in open_sides
                connect.zipper_marks(piece, outline, p["edges"], kinds, mine, params)
            if p["name"] in open_sides:
                piece.zip_opening, more = connect.opening(p, walls, params, centre)
                warnings += more
        pieces.append(piece)
    _cord_exits(pieces, panels, params)
    if params["features.middle_cord"]:
        warnings += _middle_cord(pieces, panels, params)
    if params["features.sew_label"]:  # after every other mark, to keep clear of them (ADR-184)
        from coverengine.finish.label import place_label

        warnings += place_label(pieces, panels, params, walls.label, zipper_lines)
    total_vents = sum(len(v) for v in vents.values())
    pieces += _vent_pieces(total_vents, params, len(panels) + 1)
    for pc in pieces:
        if not shapely.Polygon(pc.cut).is_valid:
            warnings.append(f"piece {pc.name}: the cut outline crosses itself")
    return pieces, warnings


def _middle_cord(
    pieces: list[Piece], panels: list[dict[str, Any]], params: EffectiveParams
) -> list[str]:
    """Table covers (owner, 1 Oct 2026): a second drawcord halfway up the cover, all round. A
    pen line on every side piece, the same height above the hem everywhere, where the channel
    is stitched in."""
    label = _p(params, "pen.label_height_mm")
    sides = [p for p in panels if p["name"].startswith("skirt")]
    heights = [float(np.ptp(np.asarray(p["outline_mm"])[:, 1])) for p in sides]
    if not heights:
        return ["no side pieces for the middle drawcord"]
    up = min(heights) / 2  # halfway up the lowest side, level all round
    by_name = {pc.name: pc for pc in pieces}
    for p in sides:
        outline = np.asarray(p["outline_mm"], dtype=np.float64)
        poly = shapely.Polygon(outline)
        for e in p["edges"]:
            if e["kind"] != "hem":
                continue
            pts = outline[edge_indices(len(outline), e["range"])]
            line = inward_line(pts, poly, up)
            if line is None:
                continue
            clipped = poly.intersection(shapely.LineString(line))
            for g in getattr(clipped, "geoms", [clipped]):
                if g.length > 0:
                    by_name[p["name"]].pen_lines.append(np.asarray(g.coords, dtype=np.float64))
            mid = line[len(line) // 2]
            by_name[p["name"]].pen_text.append(
                (f"MIDDLE CORD {up / MM_PER_CM:.1f} CM UP", mid + [0.0, label], label * 0.6)
            )
    return []


def _cord_exits(pieces: list[Piece], panels: list[dict[str, Any]], params: EffectiveParams) -> None:
    """Pen marks where the hem cord comes out, spread evenly round the hem."""
    exits = int(params["hem.cord_exits"])
    if exits <= 0 or params["hem.type"] == "plain":
        return
    runs = _hem_runs(panels, skirt_order(panels))
    total = sum(r.length for r in runs)
    if total <= 0:
        return
    by_name = {pc.name: pc for pc in pieces}
    mark = MARK_LENGTH * _p(params, "pen.label_height_mm")
    for k in range(exits):
        s = (k + 1) * total / exits  # half way between the vents
        s %= total
        acc = 0.0
        for r in runs:
            if s <= acc + r.length:
                at, t = _point_along(r.points, s - acc)
                up = np.array([-t[1], t[0]])
                pc = by_name[r.panel]
                pc.pen_lines.append(np.array([at - up * mark, at + up * mark]))
                pc.pen_text.append(("CORD", at + up * (mark * 1.2), mark / 2))
                break
            acc += r.length


def finished_set(
    doc: dict[str, Any], pieces: list[Piece], warnings: list[str], params: EffectiveParams
) -> dict[str, Any]:
    def pts(a: Array) -> list[list[float]]:
        return [[round(float(x), 2), round(float(y), 2)] for x, y in a]

    openings = [pc.zip_opening for pc in pieces if pc.zip_opening]
    label = next((pc for pc in pieces if pc.sew_label), None)
    sew_label = None
    if label is not None and label.sew_label is not None:
        info = label.sew_label
        sew_label = {
            "piece": label.name,
            "id": label.id,
            "label_mm": pts(np.vstack([info["rect"], info["rect"][:1]])),
            "size_mm": info["size_mm"],
            "above_hem_mm": info["above_hem_mm"],
            "from_corner_mm": info["from_corner_mm"],
            "corner": f"{info['side']}-right",
            "side": info["side"],
            **(
                {
                    "manual_mm": pts(np.vstack([info["manual"], info["manual"][:1]])),
                    "manual_size_mm": info["manual_size_mm"],
                    "manual_gap_mm": info["manual_gap_mm"],
                }
                if info["manual"] is not None
                else {}
            ),  # fmt: skip
            "rule": info["rule"],
            "found_by": info["found_by"],
        }
    return {
        "format_version": FORMAT_VERSION,
        "engine_version": __version__,
        "model_id": doc["model_id"],
        "pattern_parameter_hash": doc["parameter_hash"],
        "parameter_hash": params.hash(),
        "construction": params["construction.method"],
        "pieces": [
            {
                "id": pc.id,
                "name": pc.name,
                "quantity": pc.quantity,
                "cut_mm": pts(pc.cut),
                "net_mm": pts(pc.net) if pc.net is not None else None,
                "openings_mm": [pts(o) for o in pc.openings],
                "edges": pc.edges,
                "size_mm": [round(float(v), 1) for v in np.ptp(pc.cut, axis=0)],
                "area_m2": round(shapely.Polygon(pc.cut).area / 1e6, 4),
                "note": pc.note,
                **({"logo_mm": pts(pc.logo)} if pc.logo is not None else {}),
                **({"logos_mm": [pts(o) for o in pc.logos]} if pc.logos else {}),
                **({"label_mm": pts(pc.sew_label["rect"])} if pc.sew_label else {}),
            }
            for pc in pieces
        ],
        "warnings": warnings,
        # the open sides (zip sets, ADR-169); only on a cover that has some
        **({"openings": openings} if openings else {}),
        # the sewn-in label's mark (ADR-184); only when the cover has one
        **({"sew_label": sew_label} if sew_label else {}),
    }


def narrow_size(cut: Array) -> tuple[float, float]:
    """Width in the narrowest orientation and the length across it."""
    hull = np.asarray(shapely.MultiPoint(cut).convex_hull.exterior.coords)[:-1]
    best = (math.inf, 0.0)
    for a, b in zip(hull, np.roll(hull, -1, axis=0), strict=True):
        d = b - a
        norm = float(np.linalg.norm(d))
        if norm == 0:
            continue
        d = d / norm
        across = float(np.ptp((hull - a) @ np.array([-d[1], d[0]])))
        if across < best[0]:
            best = (across, float(np.ptp((hull - a) @ d)))
    return best
