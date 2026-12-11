"""The sewn-in label's place, marked on the cut pieces (Rens via Rick, 11 Dec 2026; ADR-184).

"labels die ingestikt moeten worden moeten aangegeven worden op de cut pieces, wij zouden die
altijd vanaf vooraf gezien in de rechterhoek plaatsen 5cm van de grond". With
`features.sew_label` every cover gets, on the PEN layer, a rectangle the label's size
(`features.sew_label_width_mm` x `_height_mm`) with the word LABEL in it (the owner's choice):

- **the front**: the cover's bottom edge where it faces the front (-y, the engine's front:
  `seams.build._side`), within 45 degrees of straight ahead (the same quadrant bounds);
- **its right end, as seen from the front** (+x): the rightmost point of the bottom edge that
  still faces the front. On a box that is the front piece's vertical seam with the right side
  (rule "seam"); where the bottom edge turns away from the front inside a piece, a rounded
  corner or a round cover, it is the point 45 degrees right of straight ahead (rule "turn");
- the label's outer side `features.sew_label_from_corner_mm` in from there along the bottom
  edge, its bottom `features.sew_label_above_hem_mm` above the hem line: the cover's finished
  lower edge (the fold of the hem; the hem allowance and its cord channel lie below it), as the
  air vents' `features.vent_above_hem_mm`;
- clear of the vents (the opening and the hood sewn round it), an open side's zipper, the seam
  allowances and the other PEN marks: otherwise it moves along the piece to the nearest free
  place (a note); no free place on the piece: a warning, and the audit fails.

Which way the flat piece runs is not left to the flattening (a flat piece may come out mirrored,
`vents3d`): the 3D cover (`panels.npz`, through `finish.vent_walls`) tells which piece is at the
front and which end of its bottom edge is the right one; the flat bottom edge is matched to it
by the pieces at its two ends, or, where both ends meet the same piece (or none: a round cover in
one piece), by the piece flattened again. A cover without a 3D cover (a pattern on its own) takes
the piece named for the front (`skirt-front`) and the flat convention: the bottom edge runs left
to right as seen from outside.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from numpy.typing import NDArray

from coverengine.params import EffectiveParams

Array = NDArray[np.float64]

FRONT = np.array([0.0, -1.0])  # the engine's front (seams.build._side: front is -y)
RIGHT = np.array([1.0, 0.0])  # right, as seen from the front
FRONT_COS = math.cos(math.radians(45.0))  # param-ok: quadrant bounds, as seams.build._side
STATION_MM = 10.0  # param-ok: stations along a bottom edge where its facing is read
CHORD_MM = 50.0  # param-ok: the facing over this much edge either side (a mesh hem wiggles)
PROBE_MM = 50.0  # param-ok: a point this far beside the edge tells out from in (as vent_walls)
SAME_X_MM = 1.0  # param-ok: two points this close across the front are as far right
EDGE_ON_45 = 1e-3  # param-ok: a face at 45 degrees (within rounding) still faces the front
SEARCH_MM = 10.0  # param-ok: the step when the label moves clear of a clash
LINE_GAP_MM = 1.0  # param-ok: a PEN line keeps this far from the label's rectangle
TEXT = "LABEL"
TEXT_SHARE = 0.8  # param-ok: layout, the word fills at most this share of the rectangle
SMALL_TEXT = 0.6  # param-ok: layout, in label heights, as the other small PEN texts
SAME_LENGTH = 0.05  # param-ok: a 3D bottom edge this close in length to the flat one is the same


@dataclass(frozen=True)
class LabelSpot:
    """Where the front's right end lies on the 3D cover (`front_spot`)."""

    piece: str
    path: Array  # the piece's bottom edge in plan, points in order (`vent_walls` hems)
    at: float  # mm along `path`: the front's right end
    inward: int  # +1: the front lies further along `path` from `at`; -1: back along it
    ends: tuple[str, str] = ("", "")  # the pieces at the path's start and end
    flat_ends: tuple[Array, Array] | None = None  # the path's start and end on the flat piece
    rule: str = "seam"  # seam: the piece's right end; turn: the edge turns away from the front


def _along(pts: Array, s: Any) -> Array:
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    acc = np.concatenate([[0.0], np.cumsum(seg)])
    return np.stack([np.interp(s, acc, pts[:, 0]), np.interp(s, acc, pts[:, 1])], axis=-1)


def front_spot(
    hems: dict[str, tuple[Array, str, str]], footprint: Any
) -> tuple[str, float, int, str] | None:
    """The front's right end on the cover: (piece, mm along its bottom edge, which way the front
    lies from there, rule), or None when no bottom edge faces the front. `hems`: the bottom
    edges in plan of the pieces at the cover's lower end; `footprint`: the cover seen from
    above, which tells out from in."""
    best: tuple[tuple[float, float], str, float, int, str] | None = None
    for name in sorted(hems):
        path = np.asarray(hems[name][0], dtype=np.float64)
        if len(path) < 2:  # noqa: PLR2004 - a line needs two points
            continue
        length = float(np.linalg.norm(np.diff(path, axis=0), axis=1).sum())
        if length <= 0:
            continue
        s = np.unique(np.concatenate([np.arange(0.0, length, STATION_MM), [length]]))
        p = _along(path, s)
        d = _along(path, np.minimum(s + CHORD_MM, length)) - _along(
            path, np.maximum(s - CHORD_MM, 0.0)
        )
        n = np.stack([d[:, 1], -d[:, 0]], axis=1)
        size = np.linalg.norm(n, axis=1)
        ok = size > 0
        n[ok] /= size[ok, None]
        probe = p + n * PROBE_MM
        inside = shapely.contains_xy(footprint, probe[:, 0], probe[:, 1])
        n[inside] *= -1  # cover beyond it: that was the inside
        # within 45 degrees, a piece at 45 degrees included (rounding): S25's right wing, angled
        # back at 45 degrees, is seen from the front, and its end is the cover's right corner
        front = ok & (n @ FRONT >= FRONT_COS - EDGE_ON_45)
        for k in np.flatnonzero(front):
            key = (round(float(p[k] @ RIGHT) / SAME_X_MM), float(p[k] @ FRONT))
            if best is not None and key <= best[0]:
                continue
            at = float(s[k])
            if at >= length:
                inward, rule = -1, "seam"
            elif at <= 0:
                inward, rule = 1, "seam"
            else:
                before, after = _along(path, [max(at - STATION_MM, 0.0), min(at + STATION_MM,
                                                                             length)])  # fmt: skip
                inward = 1 if after @ RIGHT < before @ RIGHT else -1
                rule = "turn"
            best = (key, name, at, inward, rule)
    return None if best is None else best[1:]


def by_name(panels: list[dict[str, Any]]) -> str | None:
    """Without a 3D cover: the piece named for the front (`skirt-front`, `skirt-front-2`, a
    `wall-front`) that stands on the hem."""
    from coverengine.finish.finish import SIDE_NAME

    names = sorted(
        p["name"]
        for p in panels
        if (m := SIDE_NAME.match(p["name"])) and m.group(1) == "front"
        and any(e["kind"] == "hem" for e in p["edges"])
    )  # fmt: skip
    return names[-1] if names else None


def _hem_run(panel: dict[str, Any], panels: list[dict[str, Any]], params: EffectiveParams) -> Any:
    """The piece's bottom edge on the flat piece: its longest hem edge at the cover's lower end.
    With the edges' heights (`z_mm`) a free edge higher up is no bottom (S25's sloping corner
    piece: its free top edge, kind hem, is longer than its bottom), as `vent_bases` reaches."""
    from coverengine.finish.finish import _run

    outline = np.asarray(panel["outline_mm"], dtype=np.float64)
    hems = [e for e in panel["edges"] if e["kind"] == "hem"]
    every = [e for p in panels for e in p["edges"] if e["kind"] == "hem"]
    if every and all("z_mm" in e for e in every):
        reach = min(e["z_mm"][0] for e in every) + float(
            params["features.vent_min_height_mm"]  # type: ignore[arg-type]
        )
        hems = [e for e in hems if e["z_mm"][1] <= reach]
    runs = [_run(outline, e, panel["name"], "hem") for e in hems]
    return max(runs, key=lambda r: r.length) if runs else None


def flat_corner(spot: LabelSpot | None, panel: dict[str, Any], run: Any) -> tuple[float, int, str]:
    """The front's right end on the flat bottom edge `run`: (mm along it, which way the front
    lies from there: +1 further along, -1 back; how it was known)."""
    from coverengine.finish.finish import _ends

    if spot is None:  # the flat convention: left to right as seen from outside
        return run.length, -1, "name"
    length = float(np.linalg.norm(np.diff(spot.path, axis=0), axis=1).sum())
    scale = run.length / length if length > 0 else 1.0
    start, end = _ends(run, panel)
    a, b = spot.ends
    flip: bool | None = None
    if a != b and (start, end) == (a, b):
        flip = False
    elif a != b and (start, end) == (b, a):
        flip = True
    elif spot.flat_ends is not None:
        d0, d1 = (float(np.linalg.norm(q - run.points[0])) for q in spot.flat_ends)
        if abs(d0 - d1) > run.length / 2:
            flip = d1 < d0
    how = "3d"
    if flip is None:  # not known which way round: the flat convention
        flip, how = False, "3d, flat convention"
    if abs(length - run.length) > SAME_LENGTH * run.length:
        how += ", lengths differ"
    at = spot.at * scale
    return (run.length - at, -spot.inward, how) if flip else (at, spot.inward, how)


def _obstacles(piece: Any, zippers: list[Array], params: EffectiveParams) -> Any:
    """What the label must stay clear of on its piece: the vents (the opening and the hood
    sewn a seam allowance round it, with as much room again), an open side's zipper edges (with
    their allowance), every PEN line and text already there."""
    from coverengine.export.strokefont import text_width

    a = float(params["stitching.allowance_mm"])  # type: ignore[arg-type]
    zip_a = float(params["connect.zipper_allowance_mm"])  # type: ignore[arg-type]
    parts = [shapely.Polygon(o).buffer(2 * a, join_style="mitre") for o in piece.openings]
    parts += [shapely.LineString(z).buffer(zip_a + a) for z in zippers if len(z) >= 2]  # noqa: PLR2004
    parts += [shapely.LineString(ln).buffer(LINE_GAP_MM) for ln in piece.pen_lines if len(ln) >= 2]  # noqa: PLR2004
    for text, at, h in piece.pen_text:
        x, y = float(at[0]), float(at[1])
        parts.append(shapely.box(x, y, x + text_width(text, h), y + h))
    return shapely.union_all(parts) if parts else shapely.Polygon()


def place_label(
    pieces: list[Any],
    panels: list[dict[str, Any]],
    params: EffectiveParams,
    spot: LabelSpot | None,
    zippers: dict[str, list[Array]],
) -> list[str]:
    """Mark the sewn-in label on its piece (see the module's docstring): a closed rectangle and
    LABEL in it on the PEN layer, its place in `piece.sew_label`. Returns warnings: a label
    moved off its place is a note ("moved"), one with no place a problem."""
    from coverengine.export.strokefont import text_width
    from coverengine.finish.finish import MM_PER_CM as CM
    from coverengine.finish.finish import _fits, _opening, _point_along, centred

    w = float(params["features.sew_label_width_mm"])  # type: ignore[arg-type]
    h = float(params["features.sew_label_height_mm"])  # type: ignore[arg-type]
    above = float(params["features.sew_label_above_hem_mm"])  # type: ignore[arg-type]
    inset = float(params["features.sew_label_from_corner_mm"])  # type: ignore[arg-type]
    a = float(params["stitching.allowance_mm"])  # type: ignore[arg-type]
    label_h = float(params["pen.label_height_mm"])  # type: ignore[arg-type]
    name = spot.piece if spot is not None else by_name(panels)
    panel = next((p for p in panels if p["name"] == name), None)
    piece = next((pc for pc in pieces if pc.name == name), None)
    if panel is None or piece is None:
        return ["no sew-in label: no piece at the cover's front with a hem"]
    run = _hem_run(panel, panels, params)
    if run is None:
        return [f"no sew-in label: {name} has no hem edge"]
    corner, inward, how = flat_corner(spot, panel, run)
    poly = shapely.Polygon(np.asarray(panel["outline_mm"], dtype=np.float64))
    blocked = _obstacles(piece, zippers.get(str(name), []), params)

    def rect_at(off: float) -> Array | None:
        """The label with its outer side `off` mm in from the corner."""
        mid = corner + inward * (off + w / 2)
        if mid - w / 2 < 0 or mid + w / 2 > run.length:
            return None
        centre, t = _point_along(run.points, mid)
        up = np.array([-t[1], t[0]])  # into the piece (counter-clockwise outline)
        r = _opening(centre + up * above, t, up, w, h)
        if inward < 0:  # the outer side (by the corner) first: bottom outer, bottom inner, ...
            r = r[[1, 0, 3, 2]]
        return r

    offsets = [inset]
    k = 1
    while k * SEARCH_MM <= run.length:
        for off in (inset - k * SEARCH_MM, inset + k * SEARCH_MM):
            if a <= off <= run.length:
                offsets.append(off)
        k += 1
    found: tuple[float, Array] | None = None
    for off in offsets:
        r = rect_at(off)
        if r is None:
            continue
        shape = shapely.Polygon(r)
        if _fits(poly, r, a) and not shape.intersects(blocked):
            found = (off, r)
            break
    side = "front" if spot is None or spot.rule == "seam" else "front (where it turns away)"
    if found is None:
        return [
            f"no room for the sew-in label on {name}: {w / CM:g} x {h / CM:g} cm, "
            f"{above / CM:g} cm above the hem by its right end, clear of vents, zipper and seams"
        ]
    off, r = found
    closed = np.vstack([r, r[:1]])
    piece.pen_lines.append(closed)
    size = min(label_h * SMALL_TEXT, h / 2, TEXT_SHARE * w / text_width(TEXT, 1.0))
    piece.pen_text.append(centred(TEXT, r.mean(axis=0), size))
    piece.sew_label = {
        "rect": r,
        "from_corner_mm": round(off, 1),
        "above_hem_mm": above,
        "size_mm": [w, h],
        "rule": spot.rule if spot is not None else "name",
        "found_by": how,
    }
    warnings = []
    if abs(off - inset) > SAME_X_MM:
        warnings.append(
            f"sew-in label on {name} moved to {off / CM:g} cm from the {side}'s right end "
            f"(clear of a vent, zipper or mark; {inset / CM:g} cm asked)"
        )
    return warnings


def label_3d(model_dir: Path, finished: dict[str, Any], params: EffectiveParams) -> dict[str, Any]:
    """`cover export`: the label's rectangle on the 3D cover (finished.json's `sew_label`), the
    piece flattened again as `cover flatten` did and each corner carried back through the flat
    triangle it lies in (as the vents, `vents3d`): corners, centre, the normal out of the cover,
    its bottom above the ground and the cover's lower edge. {} when the 3D cover is missing or
    the flat piece no longer matches."""
    import json

    from scipy.spatial import cKDTree

    from coverengine.finish.vents3d import SAME_OUTLINE_MM, _to_3d
    from coverengine.flatten.pattern import _panel_mesh, compensation
    from coverengine.flatten.solve import flatten

    label = finished.get("sew_label") or {}
    piece = next((p for p in finished.get("pieces", []) if p["name"] == label.get("piece")), None)
    npz, pj = model_dir / "panels.npz", model_dir / "panels.json"
    if piece is None or not piece.get("net_mm") or not npz.is_file() or not pj.is_file():
        return {}
    names = [p["name"] for p in json.loads(pj.read_text(encoding="utf-8"))["panels"]]
    if label["piece"] not in names:
        return {}
    data = np.load(npz)
    v, f, labels = data["vertices"], data["faces"], data["labels"]
    mesh, _ = _panel_mesh(v, f[labels == names.index(label["piece"])])
    flat = flatten(
        mesh,
        str(params["flatten.solver"]),
        int(params["flatten.iterations"]),  # type: ignore[arg-type]
        float(params["flatten.slim_tolerance"]),  # type: ignore[arg-type]
        int(params["flatten.max_triangles"]),  # type: ignore[arg-type]
    )
    uv = np.asarray(flat.uv, dtype=np.float64) * compensation(params)
    net = np.asarray(piece["net_mm"], dtype=np.float64)
    gap, _ = cKDTree(uv).query(net)
    if float(gap.max()) > SAME_OUTLINE_MM:
        return {}
    fv, ff = np.asarray(flat.vertices), np.asarray(flat.faces, dtype=np.int64)
    rect = np.asarray(label["label_mm"], dtype=np.float64)[:4]
    corners = np.array([_to_3d(fv, ff, uv, q)[0] for q in rect])
    centre, normal = _to_3d(fv, ff, uv, rect.mean(axis=0))
    tri = v[f][:, :, :2]
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    big = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) > 1.0  # param-ok: mm², not edge-on
    footprint = shapely.union_all([shapely.Polygon(t) for t in tri[big]])
    flat_n = np.array([normal[0], normal[1]])
    if np.linalg.norm(flat_n) > 0:
        probe = centre[:2] + flat_n / np.linalg.norm(flat_n) * PROBE_MM
        if footprint.contains(shapely.Point(float(probe[0]), float(probe[1]))):
            normal = -normal  # cover beyond it: that was the inside
    elif normal[2] < 0:
        normal = -normal

    def r(p: Any) -> list[float]:
        return [round(float(x), 1) for x in p]

    return {
        "corners_3d_mm": [r(c) for c in corners],
        "centre_3d_mm": r(centre),
        "normal": [round(float(x), 4) for x in normal],
        "bottom_z_mm": round(float(corners[:, 2].min()), 1),
        "lower_edge_z_mm": round(float(v[:, 2].min()), 1),
    }
