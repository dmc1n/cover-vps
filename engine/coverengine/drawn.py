"""Cover surfaces built from the owner's drawings (ADR-046).

Each shape is made from the sizes on the drawing, piece by piece as drawn, and written as one
part per piece; the cover-surface route (`hull.top: given`) then turns every part into one cut
piece. Sizes in cm (as on the drawings), the surface in mm, Z up, open at the bottom; x along
the back, y towards the front.

- box: flat top, four walls (5 pieces);
- sloped box: back higher than the front; a flat strip along the back, a straight slope, an
  optional flat strip along the front; back and front walls, two ends (6 or 7 pieces);
- L shape: the sloped box along two arms, which meet at the corner: the strips split from their
  inside corner to the outside corner, the slopes along the line where they meet (10 pieces);
- round: a cylinder, the top split into strips across the roll, the band into at least two
  pieces (a closed band needs a seam to lie flat);
- outline: any closed plan shape (a kidney, a lens, a blob) straight up to one height: the top
  is the outline itself, the band runs round it (ADR-072). The outline is read exactly from the
  drawing's own lines (coverengine/drawing_vectors.py), not guessed.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import trimesh

from coverengine.errors import CoverError

MM = 10.0  # param-ok: cm to mm
Face = list[tuple[float, float, float]]
SHAPES = ("box", "sloped box", "L shape", "round", "swept", "outline")
ROUND_SEGMENTS = 96  # param-ok: the circle as this many straight bits


@dataclass
class Piece:
    name: str
    faces: list[Face]
    # the piece laid flat (mm), when its faces are not in one plane but it is developable (a
    # cone's sector, ADR-119); None: flat as it is, or a band
    flat: list[tuple[float, float]] | None = None


def _poly(face: Face) -> tuple[np.ndarray, np.ndarray]:
    """A flat face as triangles. With points along its edges (where a neighbour has more
    corners) it is triangulated in its plane, so no triangle comes out as a line."""
    v = np.array(face, dtype=np.float64)
    if len(face) <= 4:  # param-ok: a quad's fan has no line triangles
        tris = [(0, k, k + 1) for k in range(1, len(face) - 1)]
        return v, np.array(tris, dtype=np.int64)
    import shapely

    c = v.mean(axis=0)
    _, _, vt = np.linalg.svd(v - c)
    uv = (v - c) @ vt[:2].T
    where = {(round(a, 6), round(b, 6)): i for i, (a, b) in enumerate(uv)}
    tris = []
    try:
        poly = shapely.Polygon(uv)
        if not poly.is_valid:  # touching or folded outline (a free-form end): mend it
            poly = shapely.make_valid(poly)
        for t in shapely.constrained_delaunay_triangles(poly).geoms:
            corners = list(t.exterior.coords)[:3]
            i, j, k = (where[(round(a, 6), round(b, 6))] for a, b in corners)
            tris.append((i, j, k))
    except (shapely.errors.GEOSException, KeyError, ValueError):
        tris = [(0, k, k + 1) for k in range(1, len(face) - 1)]  # a fan, as for a quad
    return v, np.array(tris, dtype=np.int64)


def conform(pieces: list[Piece], tol: float = 0.01) -> list[Piece]:  # param-ok: mm
    """Every corner that lies on another face's edge becomes a corner of that face too, so the
    pieces meet point to point (no gaps where a curved piece has more points along a seam)."""
    pts = np.unique(np.round(np.vstack([np.array(f) for p in pieces for f in p.faces]), 6),
                    axis=0)  # fmt: skip
    out = []
    for p in pieces:
        faces = []
        for f in p.faces:
            new: Face = []
            for a, b in zip(f, f[1:] + f[:1], strict=True):
                new.append(a)
                pa, pb = np.array(a), np.array(b)
                d = pb - pa
                L2 = float(d @ d)
                if L2 < 1e-12:  # param-ok: a corner given twice is no edge
                    continue
                t = (pts - pa) @ d / L2
                near = np.linalg.norm(pa + np.outer(t, d) - pts, axis=1) < tol
                on = near & (t > 1e-6) & (t < 1 - 1e-6)  # param-ok: strictly inside the edge
                for k in np.argsort(t[on]):
                    q = pts[on][k]
                    new.append((float(q[0]), float(q[1]), float(q[2])))
            faces.append([(round(x, 6), round(y, 6), round(z, 6)) for x, y, z in new])
        out.append(Piece(p.name, faces))
    return out


def scene(pieces: list[Piece]) -> trimesh.Scene:
    """One part per piece, faces turned outward (away from the cover's inside). The shapes are
    drawn with y towards the front; the program's front is -y, so y is turned round here."""
    pieces = [Piece(p.name, [[(x, -y, z) for x, y, z in f] for f in p.faces]) for p in pieces]
    allv = np.vstack([np.array(f) for p in pieces for f in p.faces])
    inside = np.append(allv[:, :2].mean(axis=0), allv[:, 2].max() / 3)
    sc = trimesh.Scene()
    for p in pieces:
        vs, fs, off = [], [], 0
        for f in p.faces:
            v, t = _poly(f)
            vs.append(v)
            fs.append(t + off)
            off += len(v)
        m = trimesh.Trimesh(np.vstack(vs), np.vstack(fs), process=True)
        out = np.einsum("ij,ij->i", m.face_normals, m.triangles_center - inside)
        if float((out * m.area_faces).sum()) < 0:
            m.invert()
        sc.add_geometry(m, node_name=p.name, geom_name=p.name)
    return sc


def _bands(name: str, quad: Face, roll: float) -> list[Piece]:
    """A top piece wider than the roll (from its back edge quad[0..1] to its front edge
    quad[3..2]) split into bands along its length, seams parallel to the back."""
    q = np.array(quad, dtype=np.float64)
    width = float(np.linalg.norm((q[0] + q[1]) / 2 - (q[3] + q[2]) / 2))
    along = max(float(np.linalg.norm(q[1] - q[0])), float(np.linalg.norm(q[2] - q[3])))
    n = max(1, math.ceil(width / roll))
    if n == 1 or along <= roll:  # narrower than the roll the other way: one piece (S16, 8 Oct)
        return [Piece(name, [quad])]
    out = []
    for k in range(n):
        t0, t1 = k / n, (k + 1) / n
        a0, b0 = q[0] + (q[3] - q[0]) * t0, q[1] + (q[2] - q[1]) * t0
        a1, b1 = q[0] + (q[3] - q[0]) * t1, q[1] + (q[2] - q[1]) * t1
        out.append(Piece(f"{name}-{k + 1}", [[tuple(a0), tuple(b0), tuple(b1), tuple(a1)]]))
    return out


def _cm(params: dict[str, Any], key: str, default: float | None = None) -> float:
    v = params.get(key, default)
    if v is None:
        raise CoverError(f"the drawing gives no {key}")
    return float(v) * MM


def _strips(name: str, x: float, y0: float, y1: float, z: float, roll: float) -> list[Piece]:
    """A flat top from y0 to y1 across, split along its length into strips the roll can take."""
    n = max(1, math.ceil((y1 - y0) / roll))
    ys = np.linspace(y0, y1, n + 1)
    return [
        Piece(name if n == 1 else f"{name}-{i + 1}",
              [[(0, a, z), (x, a, z), (x, b, z), (0, b, z)]])
        for i, (a, b) in enumerate(zip(ys[:-1], ys[1:], strict=True))
    ]  # fmt: skip


def _wall(name: str, a: tuple[float, float], b: tuple[float, float], h: float, roll: float,
          hem: float = 0.0, up_first: bool = False) -> list[Piece]:  # fmt: skip
    """An upright wall on the ground from a to b (x, y), h high. Wider than the roll both ways
    (its height with the hem below it), it is split along its length into pieces the roll can
    take, seams upright (CLAUDE.md rule 5; review 10 Dec 2026). up_first: the corners in the
    order a, a up, b up, b (else a, b, b up, a up), as the walls were always written."""
    length = math.dist(a, b)
    n = math.ceil(length / roll) if length > roll and h + hem > roll else 1
    cuts = [a] + [(a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)
                  for k in range(1, n)] + [b]  # fmt: skip
    out = []
    for k in range(n):
        (x0, y0), (x1, y1) = cuts[k], cuts[k + 1]
        face: Face = ([(x0, y0, 0), (x0, y0, h), (x1, y1, h), (x1, y1, 0)] if up_first
                      else [(x0, y0, 0), (x1, y1, 0), (x1, y1, h), (x0, y0, h)])  # fmt: skip
        out.append(Piece(name if n == 1 else f"{name}-{k + 1}", [face]))
    return out


def box(p: dict[str, Any], roll: float = math.inf, hem: float = 0.0) -> list[Piece]:
    """A flat top on four walls. hem (mm): the hem allowance the cut adds below each wall,
    counted when a wall is checked against the roll."""
    x, y, h = _cm(p, "length_cm"), _cm(p, "depth_cm"), _cm(p, "height_cm")
    if y > x:  # the long side along x
        x, y = y, x
    return [
        *_strips("top", x, 0.0, y, h, roll),
        *_wall("back", (0, 0), (x, 0), h, roll, hem),
        *_wall("front", (0, y), (x, y), h, roll, hem, up_first=True),
        *_wall("left", (0, 0), (0, y), h, roll, hem, up_first=True),
        *_wall("right", (x, 0), (x, y), h, roll, hem),
    ]


def _profile(p: dict[str, Any], depth: float) -> list[tuple[float, float]]:
    """The end profile of a sloped box: (y, z) from the back bottom round to the front bottom."""
    hb, hf = _cm(p, "back_height_cm"), _cm(p, "front_height_cm")
    sb, sf = _cm(p, "back_strip_cm", 0.0), _cm(p, "front_strip_cm", 0.0)
    pts = [(0.0, 0.0), (0.0, hb)]
    if sb > 0:
        pts.append((sb, hb))
    if sf > 0:
        pts.append((depth - sf, hf))
    pts += [(depth, hf), (depth, 0.0)]
    return pts


def sloped_box(p: dict[str, Any], roll: float = math.inf) -> list[Piece]:
    """The ends upright, or leaning in (top_length_cm shorter than length_cm: the front view
    narrower at the top, as in the owner's D1); a leaning end is one flat face through its
    bottom edge and the back top corner."""
    x, y = _cm(p, "length_cm"), _cm(p, "depth_cm")
    prof = _profile(p, y)
    hb = prof[1][1]
    lean = max(0.0, (x - _cm(p, "top_length_cm", x / MM)) / 2)

    def at(side: int, yy: float, zz: float) -> tuple[float, float, float]:
        d = lean * zz / hb  # how far the end has come in at this height
        return (d, yy, zz) if side == 0 else (x - d, yy, zz)

    top = prof[1:-1]  # along the top: back edge ... front edge
    names = []
    if _cm(p, "back_strip_cm", 0.0) > 0:
        names.append("top-back strip")
    names.append("top-slope")
    if _cm(p, "front_strip_cm", 0.0) > 0:
        names.append("top-front strip")
    pieces = []
    for name, (a, b) in zip(names, zip(top[:-1], top[1:], strict=True), strict=True):
        quad = [at(0, *a), at(1, *a), at(1, *b), at(0, *b)]
        pieces += _bands(name, quad, roll)
    hf = prof[-2][1]
    pieces += [
        Piece("back", [[(0, 0, 0), (x, 0, 0), at(1, 0, hb), at(0, 0, hb)]]),
        Piece("front", [[(0, y, 0), at(0, y, hf), at(1, y, hf), (x, y, 0)]]),
        Piece("left", [[at(0, yy, zz) for yy, zz in prof]]),
        Piece("right", [[at(1, yy, zz) for yy, zz in reversed(prof)]]),
    ]
    return pieces


def _twisted(name: str, quad: Face, n: int = 12) -> Piece:  # param-ok: grid of the patch
    """A four-sided piece whose corners do not lie in one plane (the slope of a sloping arm end):
    the straight lines between its opposite edges, as the fabric lies (a ruled patch)."""
    q = np.array(quad, dtype=np.float64)
    faces: list[Face] = []
    for i in range(n):
        for j in range(n):
            pts = []
            for a, b in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                u, w = a / n, b / n
                p = (1 - u) * ((1 - w) * q[0] + w * q[3]) + u * ((1 - w) * q[1] + w * q[2])
                pts.append((float(p[0]), float(p[1]), float(p[2])))
            faces += [[pts[0], pts[1], pts[2]], [pts[0], pts[2], pts[3]]]
    return Piece(name, faces)


def l_shape(p: dict[str, Any], roll: float = math.inf) -> list[Piece]:
    """Arm A along x (outside length X, depth dA), arm B along y (outside length Y, depth dB),
    the outside corner at the origin; back strips sA, sB; back height hb, front height hf.

    Sloping arm ends (end_length_cm, as the owner's C2): over the last e of each arm the top
    comes down to end_back_height_cm at the back and end_front_height_cm at the front; the strip
    and the slope each get an end piece, the end wall is lower. One arm alone may slope
    (x_end_length_cm / y_end_length_cm, the owner's L1: the short arm a chaise that comes down
    over its free length); end_length_cm sets both."""
    X, Y = _cm(p, "x_length_cm"), _cm(p, "y_length_cm")
    dA, dB = _cm(p, "x_arm_depth_cm"), _cm(p, "y_arm_depth_cm")
    sA, sB = _cm(p, "x_back_strip_cm", 0.0), _cm(p, "y_back_strip_cm", 0.0)
    hb, hf = _cm(p, "back_height_cm"), _cm(p, "front_height_cm")
    e = _cm(p, "end_length_cm", 0.0)
    ex, ey = _cm(p, "x_end_length_cm", e / MM), _cm(p, "y_end_length_cm", e / MM)
    ebh, efh = _cm(p, "end_back_height_cm", hb / MM), _cm(p, "end_front_height_cm", hf / MM)
    if not (sA < dA <= Y and sB < dB <= X):  # an arm as long as the other is deep: a corner
        raise CoverError("the L shape's sizes do not fit together")  # end only (the owner's S18)
    if ex > X - dB or ey > Y - dA:
        raise CoverError("the sloping arm ends are longer than the arms")
    Xe, Ye = X - ex, Y - ey  # where the arm ends start to slope
    ebx, efx = (ebh, efh) if ex else (hb, hf)  # the x arm's end heights
    eby, efy = (ebh, efh) if ey else (hb, hf)
    pieces = []
    corner = str(p.get("strip_corner") or "mitre")  # mitre | x (x strip runs on) | y
    if sA > 0 or sB > 0:
        if corner == "x":  # the x strip runs to the outside corner, the y strip butts on to it
            x_strip = [(0, 0, hb), (Xe, 0, hb), (Xe, sA, hb), (sB, sA, hb), (0, sA, hb)]
            y_strip = [(0, sA, hb), (sB, sA, hb), (sB, Ye, hb), (0, Ye, hb)]
        elif corner == "y":
            x_strip = [(sB, 0, hb), (Xe, 0, hb), (Xe, sA, hb), (sB, sA, hb)]
            y_strip = [(0, 0, hb), (sB, 0, hb), (sB, sA, hb), (sB, Ye, hb), (0, Ye, hb)]
        else:  # from the inside corner of the strips to the outside corner
            x_strip = [(0, 0, hb), (Xe, 0, hb), (Xe, sA, hb), (sB, sA, hb)]
            y_strip = [(0, 0, hb), (sB, sA, hb), (sB, Ye, hb), (0, Ye, hb)]
        pieces += [Piece("top-x strip", [x_strip]), Piece("top-y strip", [y_strip])]
    pieces += _bands("top-x slope", [(sB, sA, hb), (Xe, sA, hb), (Xe, dA, hf), (dB, dA, hf)], roll)
    pieces += _bands("top-y slope", [(sB, Ye, hb), (sB, sA, hb), (dB, dA, hf), (dB, Ye, hf)], roll)
    if ex and sA > 0:
        pieces.append(Piece("top-x end strip", [[(Xe, 0, hb), (X, 0, ebx), (X, sA, ebx),
                                                 (Xe, sA, hb)]]))  # fmt: skip
    if ey and sB > 0:
        pieces.append(Piece("top-y end strip", [[(0, Ye, hb), (sB, Ye, hb), (sB, Y, eby),
                                                 (0, Y, eby)]]))  # fmt: skip
    if ex:
        pieces.append(
            _twisted("top-x end slope", [(Xe, sA, hb), (X, sA, ebx), (X, dA, efx), (Xe, dA, hf)])
        )
    if ey:
        pieces.append(
            _twisted("top-y end slope", [(sB, Ye, hb), (dB, Ye, hf), (dB, Y, efy), (sB, Y, eby)])
        )
    bx = [(0, 0, 0), (X, 0, 0), (X, 0, ebx), (Xe, 0, hb), (0, 0, hb)]
    by = [(0, 0, 0), (0, 0, hb), (0, Ye, hb), (0, Y, eby), (0, Y, 0)]
    fx = [(dB, dA, 0), (dB, dA, hf), (Xe, dA, hf), (X, dA, efx), (X, dA, 0)]
    fy = [(dB, dA, 0), (dB, Y, 0), (dB, Y, efy), (dB, Ye, hf), (dB, dA, hf)]
    pieces += [
        Piece("back-x", [_dedupe(bx)]),
        Piece("back-y", [_dedupe(by)]),
        Piece("front-x", [_dedupe(fx)]),
        Piece("front-y", [_dedupe(fy)]),
    ]
    end_x = [(X, 0, 0), (X, dA, 0), (X, dA, efx), (X, sA, ebx), (X, 0, ebx)]
    end_y = [(0, Y, 0), (0, Y, eby), (sB, Y, eby), (dB, Y, efy), (dB, Y, 0)]
    pieces += [Piece("end-x", [_dedupe(end_x)]), Piece("end-y", [_dedupe(end_y)])]
    return _solid(pieces)


def _solid(pieces: list[Piece]) -> list[Piece]:
    """Without the faces that came out as lines (a short arm's front, an arm end's strip)."""
    out = []
    for p in pieces:
        faces = []
        for f in p.faces:
            f = _dedupe(f)
            if len(f) > 2:
                v, t = _poly(f)
                a = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
                if float(np.linalg.norm(a, axis=1).sum()) > 2.0:  # param-ok: twice 1 mm2
                    faces.append(f)
        if faces:
            out.append(Piece(p.name, faces))
    return out


def _dedupe(face: Sequence[tuple[float, float, float]]) -> Face:
    out: Face = []
    for q in face:
        if not out or np.linalg.norm(np.subtract(q, out[-1])) > 1e-6:
            out.append(q)
    return out


def round_cover(p: dict[str, Any], roll_mm: float) -> list[Piece]:
    """A cylinder: the top split into strips no wider than the roll, the band into pieces. The
    points where a strip seam meets the edge are points of the band too (no gaps)."""
    r, h = _cm(p, "diameter_cm") / 2, _cm(p, "height_cm")
    bands = max(2, int(p.get("band_pieces") or 2))  # a band closes with at least one seam
    strips = max(1, math.ceil(2 * r / roll_mm))
    edges = np.linspace(-r, r, strips + 1)
    angles = [float(t) for t in np.linspace(0, 2 * math.pi, ROUND_SEGMENTS, endpoint=False)]
    for e in edges[1:-1]:  # where the strip seams meet the edge
        t = math.acos(float(e) / r)
        angles += [t, 2 * math.pi - t]
    angles = sorted(set(round(t, 12) for t in angles))
    ring = np.array([(r * math.cos(t), r * math.sin(t)) for t in angles])
    pieces = []
    for i in range(strips):
        lo, hi = edges[i] - 1e-6, edges[i + 1] + 1e-6  # param-ok: rounding margin
        pts = ring[(ring[:, 0] >= lo) & (ring[:, 0] <= hi)]
        c = pts.mean(axis=0)
        pts = pts[np.argsort(np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0]))]
        pieces.append(Piece(f"top-{i + 1}", [[(float(x), float(y), h) for x, y in pts]]))
    n = len(ring)
    per = n // bands
    for b in range(bands):
        idx = range(b * per, (b + 1) * per if b < bands - 1 else n)
        faces = []
        for i in idx:
            (x0, y0), (x1, y1) = ring[i], ring[(i + 1) % n]
            faces.append([(x0, y0, 0), (x1, y1, 0), (x1, y1, h), (x0, y0, h)])
        pieces.append(Piece(f"band-{b + 1}", faces))
    return pieces


def _ring(outline_cm: Sequence[Sequence[float]]) -> np.ndarray:
    """The plan outline in mm: centred, counter-clockwise, no repeated closing point, starting
    at its leftmost point (where the drawings put the band's seam)."""
    ring = np.asarray(outline_cm, dtype=np.float64) * MM
    if len(ring) > 1 and np.linalg.norm(ring[0] - ring[-1]) < 1e-6:
        ring = ring[:-1]
    if len(ring) < 3:  # param-ok: a polygon
        raise CoverError("the outline needs at least three points")
    x, y = ring[:, 0], ring[:, 1]
    if np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y) < 0:
        ring = ring[::-1]
    lo, hi = ring.min(axis=0), ring.max(axis=0)
    ring = ring - (lo + hi) / 2
    return np.roll(ring, -int(np.argmin(ring[:, 0])), axis=0)


CUT_CLEAR_MM = 10.0  # param-ok: a strip seam keeps this far from the outline's corners


def _clear_cuts(cuts: np.ndarray, t: np.ndarray, roll_mm: float) -> np.ndarray:
    """The strip seams moved off the outline's corners: a seam through a corner, or just short
    of a sharp tip, leaves a sliver of a piece (Hypothesis, 17 Dec 2026: a star's tip 0.3 mm past
    a seam, dropped from the top, so the band's edges there had no mate). Each seam moves by
    whole `CUT_CLEAR_MM` steps, the nearest first, until no corner lies within that of it,
    while every strip stays within the roll; a seam that cannot stays where it was."""
    lo, hi = float(t.min()), float(t.max())
    out = np.array(cuts, dtype=np.float64)
    for k in range(len(out)):
        prev = lo if k == 0 else out[k - 1]
        nxt = hi if k == len(out) - 1 else out[k + 1]
        for step in range(int(roll_mm // CUT_CLEAR_MM)):
            done = False
            for sign in (0,) if step == 0 else (1, -1):
                c = out[k] + sign * step * CUT_CLEAR_MM
                if c - prev > roll_mm or nxt - c > roll_mm or not prev < c < nxt:
                    continue
                if np.all(np.abs(t - c) >= CUT_CLEAR_MM):
                    out[k], done = c, True
                    break
            if done:
                break
    return out


def outline_cover(p: dict[str, Any], roll_mm: float) -> list[Piece]:
    """A closed plan shape straight up to one height. The top is split into strips across the
    roll only when it is wider than the roll in every direction; the strip seams' end points
    are points of the band too. The band is cut at the given places along the outline (cm from
    the leftmost point, counter-clockwise; default there and halfway: a closed band needs a
    seam, and two pieces lie flat without a ring)."""
    import shapely

    h = _cm(p, "height_cm")
    ring = _ring(p["outline_cm"])
    poly = shapely.Polygon(ring)
    if not poly.is_valid:
        raise CoverError("the outline crosses itself")
    # turn the shape so its narrowest direction runs across the roll
    rect = np.asarray(poly.minimum_rotated_rectangle.exterior.coords)[:4]
    e1, e2 = rect[1] - rect[0], rect[2] - rect[1]
    across = e1 if np.linalg.norm(e1) < np.linalg.norm(e2) else e2
    width = float(np.linalg.norm(across))
    strips = max(1, math.ceil(width / roll_mm))
    pts = [tuple(q) for q in ring]
    cuts = np.array([])
    if strips > 1:
        u = across / width
        t = ring @ u
        cuts = _clear_cuts(np.linspace(t.min(), t.max(), strips + 1)[1:-1], t, roll_mm)
        out = []
        n = len(ring)
        for i in range(n):
            a, b = ring[i], ring[(i + 1) % n]
            out.append(tuple(a))
            ta, tb = float(a @ u), float(b @ u)
            hits = [c for c in cuts if min(ta, tb) < c < max(ta, tb)]
            for c in sorted(hits, key=lambda c: (c - ta) / (tb - ta)):
                q = a + (b - a) * (c - ta) / (tb - ta)
                out.append(tuple(q))
        pts = out
    ring = np.array(pts)
    pieces = []
    if strips == 1:
        pieces.append(Piece("top", [[(float(x), float(y), h) for x, y in ring]]))
    else:
        u = across / width
        t = ring @ u
        edges = np.concatenate([[t.min()], cuts, [t.max()]])
        for i in range(strips):
            lo, hi = edges[i] - 1e-6, edges[i + 1] + 1e-6  # param-ok: rounding margin
            part = poly.intersection(shapely.Polygon(_slab(u, lo, hi)))
            for k, g in enumerate(getattr(part, "geoms", [part])):
                if g.is_empty or g.area < 1:
                    continue
                cs = np.asarray(g.exterior.coords)[:-1]
                # snap to the ring's own points so the band and the top share their corners
                snap = [tuple(ring[int(np.argmin(np.linalg.norm(ring - c, axis=1)))]) for c in cs]
                face = _dedupe([(float(x), float(y), h) for x, y in snap])
                pieces.append(Piece(f"top-{i + 1}" + (f"{chr(97 + k)}" if k else ""), [face]))
    n = len(ring)
    seg = np.linalg.norm(np.roll(ring, -1, axis=0) - ring, axis=1)
    along = np.concatenate([[0.0], np.cumsum(seg)[:-1]])
    total = float(seg.sum())
    seams = p.get("band_seams_cm")
    at = sorted({float(x) * MM % total for x in seams}) if seams else [0.0, total / 2]
    if len(at) < 2:  # param-ok: one seam closes a ring that cannot lie flat
        at = [at[0], (at[0] + total / 2) % total]
        at.sort()
    starts = sorted({int(np.argmin(np.abs(along - a))) for a in at})
    for b, s0 in enumerate(starts):
        s1 = starts[(b + 1) % len(starts)]
        idx = list(range(s0, s1 if s1 > s0 else s1 + n))
        faces = []
        for i in idx:
            (x0, y0), (x1, y1) = ring[i % n], ring[(i + 1) % n]
            faces.append([(x0, y0, 0), (x1, y1, 0), (x1, y1, h), (x0, y0, h)])
        pieces.append(Piece(f"band-{b + 1}", faces))
    return pieces


def _slab(u: np.ndarray, lo: float, hi: float) -> list[tuple[float, float]]:
    """The strip lo <= p·u <= hi as a large rectangle."""
    v = np.array([-u[1], u[0]]) * 1e6  # param-ok: far beyond any cover
    return [tuple(lo * u - v), tuple(hi * u - v), tuple(hi * u + v), tuple(lo * u + v)]


def cone_round(p: dict[str, Any], roll_mm: float) -> list[Piece]:
    """A round band with a cone on top (ADR-119: a kamado, a round fire table): the cone in equal
    sectors whose seams run straight down from the apex, as few as fit the roll (at least two:
    a cone is no flat disc), the band in as many strips, their seams under the sectors' seams.
    Each sector is laid flat exactly (a cone is developable)."""
    import shapely

    r, h, rise = _cm(p, "diameter_cm") / 2, _cm(p, "height_cm"), _cm(p, "rise_cm", 0)
    slant = math.hypot(r, rise)
    n = 2
    while True:
        k = ROUND_SEGMENTS // n
        arc = [(slant * math.cos(t * r / slant), slant * math.sin(t * r / slant))
               for t in np.linspace(0, 2 * math.pi / n, k + 1)]  # fmt: skip
        flat = [(0.0, 0.0), *arc]
        rect = np.asarray(shapely.Polygon(flat).minimum_rotated_rectangle.exterior.coords)
        narrow = min(np.linalg.norm(rect[1] - rect[0]), np.linalg.norm(rect[2] - rect[1]))
        if narrow <= roll_mm or n >= ROUND_SEGMENTS // 4:  # param-ok: at most 24 sectors
            break
        n = next(m for m in range(n + 1, ROUND_SEGMENTS + 1) if ROUND_SEGMENTS % m == 0)
    angles = np.linspace(0, 2 * math.pi, ROUND_SEGMENTS, endpoint=False)
    ring = [(r * math.cos(t), r * math.sin(t)) for t in angles]
    apex = (0.0, 0.0, h + rise)
    per = ROUND_SEGMENTS // n
    pieces = []
    for s in range(n):
        idx = [(s * per + i) % ROUND_SEGMENTS for i in range(per + 1)]
        faces = [[apex, (*ring[a], h), (*ring[b], h)] for a, b in zip(idx, idx[1:], strict=False)]
        pieces.append(Piece(f"top-{s + 1}", faces, flat=flat))
    for s in range(n):
        idx = [(s * per + i) % ROUND_SEGMENTS for i in range(per + 1)]
        faces = [[(*ring[a], 0.0), (*ring[b], 0.0), (*ring[b], h), (*ring[a], h)]
                 for a, b in zip(idx, idx[1:], strict=False)]  # fmt: skip
        pieces.append(Piece(f"band-{s + 1}", faces))
    return pieces


def hip_box(p: dict[str, Any], roll: float = math.inf, hem: float = 0.0) -> list[Piece]:
    """A box with a hipped roof (ADR-119: a gas or pellet grill, a kamado with side tables or in
    a table): four walls to the eaves, the roof rising `rise_cm` to a ridge along the long side,
    every roof face at the same slope, so water runs off all round (rule 12). All pieces flat.
    A wall wider than the roll both ways is split like a box's; the roof is not split yet."""
    x, y, h = _cm(p, "length_cm"), _cm(p, "depth_cm"), _cm(p, "height_cm")
    rise = _cm(p, "rise_cm", 0)
    if y > x:  # the ridge along the long side
        x, y = y, x
    b = y / 2
    top = h + rise
    r0, r1 = (b, b, top), (x - b, b, top)
    one = x - 2 * b < 1e-6  # param-ok: a square box: the ridge is a point (a pyramid)
    back = [(0, 0, h), (x, 0, h), r1] if one else [(0, 0, h), (x, 0, h), r1, r0]
    front = [(0, y, h), r0, (x, y, h)] if one else [(0, y, h), r0, r1, (x, y, h)]
    return [
        Piece("roof-back", [back]),
        Piece("roof-front", [front]),
        Piece("roof-left", [[(0, 0, h), r0, (0, y, h)]]),
        Piece("roof-right", [[(x, 0, h), (x, y, h), r1]]),
        *_wall("back", (0, 0), (x, 0), h, roll, hem),
        *_wall("front", (0, y), (x, y), h, roll, hem, up_first=True),
        *_wall("left", (0, 0), (0, y), h, roll, hem, up_first=True),
        *_wall("right", (x, 0), (x, y), h, roll, hem),
    ]


def build(shape: str, params: dict[str, Any], roll_mm: float, hem_mm: float = 0.0) -> list[Piece]:
    """The pieces of a drawn shape, none wider than roll_mm both ways. hem_mm: the hem allowance
    the cut adds below the walls (a box's and a hipped box's walls are split by it; the other
    shapes do not split their walls yet)."""
    if shape == "cone round":
        return cone_round(params, roll_mm)
    if shape == "hip box":
        return hip_box(params, roll_mm, hem_mm)
    if shape == "box":
        return box(params, roll_mm, hem_mm)
    if shape == "sloped box":
        return sloped_box(params, roll_mm)
    if shape == "L shape":
        return conform(l_shape(params, roll_mm))
    if shape == "round":
        return round_cover(params, roll_mm)
    if shape == "outline":
        return outline_cover(params, roll_mm)
    if shape == "swept":  # free form: a cross-section along a path (ADR-068)
        from coverengine import swept

        # along the roll the machine cuts long pieces (the owner, 5 Oct 2026): no limit unless set
        return swept.build(params, roll_mm, float(params.get("max_piece_mm") or math.inf))
    raise CoverError(f"no generator for the shape {shape!r} yet")
