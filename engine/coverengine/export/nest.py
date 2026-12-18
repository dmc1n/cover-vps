"""The cover's fabric on the roll, nested on the pieces' true shape (ADR-166, ADR-187).

The cutting table's own software nests the pieces; this is the engine's estimate of the length
it will use, for the costing, and a marker (the pieces laid on the roll) to set beside the
table's own. `nest.engine: sparrow` (ADR-187, owner 17 Dec 2026): Sparrow (Gardeyn, Vanden
Berghe, Wauters 2025, MIT; through spyrrow, MIT), the state of the art for irregular strip
packing, the pieces turned freely (`nest.angle_step_deg` 0) or in steps; one thread, a fixed
seed and an evaluation budget (`nest.evaluations`), so a cover's nest is the same on every run
and machine. A cover with a piece wider than the roll in every turn, or `nest.engine: raster`,
is nested by the raster rule below.

Raster: pieces are rasterised on a grid of `nest.cell_mm` (grown by half of
`nest.gap_mm` on every side), turned in steps of `nest.angle_step_deg` from the piece's grain
(`nest.long_side_along`, ADR-191) and placed one by one: where the roll ends nearest, or at
the first place along the roll in the piece's turn narrowest across it. A few piece orders are
tried (`nest.orders`), each with both rules, and the shortest roll wins. Pieces cut from
another material (`nest.other_material`, the vent's membrane is sling) are left out.

The result is kept in <data>/nest-cache/<key>.json, the key a hash of the pieces' outlines and the
nest settings: a cover whose pieces did not change keeps its result, a changed cover gets a new
one. `scripts/nest_fill.py` fills the cache (daily in housekeeping.sh); until then the costing
uses the row layout of the cut plan (`finished.json` sheet.roll_length_mm). A Sparrow nest also
writes the marker beside its result: <key>.svg and <key>.dxf (`write_marker`).
"""

from __future__ import annotations

import hashlib
import json
import random
from itertools import product
from pathlib import Path
from typing import Any

import ezdxf
import numpy as np
from numpy.typing import NDArray
from scipy.signal import fftconvolve
from shapely import affinity
from shapely.geometry import Polygon
from skimage.draw import polygon as fill_polygon

from coverengine.params import EffectiveParams

Array = NDArray[np.float64]
CACHE_DIR = "nest-cache"  # in the data folder, beside models/
FORMAT = 2  # 2: Sparrow, the placements kept (ADR-187)
MM_PER_M = 1000.0  # param-ok: units
FULL_TURN_DEG = 360  # param-ok: geometry
QUARTER_TURN_DEG = 90.0  # param-ok: geometry
HIT = 0.5  # param-ok: an overlap count from the FFT is an integer, rounded at the half
RASTER_STEP_DEG = 15  # param-ok: the raster rule's turns when any turn is allowed
MARKER_TEXT_MM = 40.0  # param-ok: the piece names' height on the marker
MM_PER_CM = 10.0  # param-ok: units
LAYERS = {"CUT": 1, "PEN": 5, "ROLL": 8}  # param-ok: DXF colour numbers (red, blue, grey)


def settings(params: EffectiveParams) -> dict[str, Any]:
    return {
        # the table's nesting width (ADR-168), else the roll's usable width
        "usable_mm": float(params["nest.width_mm"] or params["roll.usable_width_mm"]),  # type: ignore[arg-type]
        "cell_mm": float(params["nest.cell_mm"]),  # type: ignore[arg-type]
        "gap_mm": float(params["nest.gap_mm"]),  # type: ignore[arg-type]
        "angle_step_deg": int(params["nest.angle_step_deg"]),  # type: ignore[call-overload]
        "long_side_along": bool(params["nest.long_side_along"]),
        "orders": int(params["nest.orders"]),  # type: ignore[call-overload]
        "engine": str(params["nest.engine"]),
        "evaluations": int(params["nest.evaluations"]),  # type: ignore[call-overload]
        "seconds": int(params["nest.seconds"]),  # type: ignore[call-overload]
        "other_material": [
            s.strip() for s in str(params["nest.other_material"]).split(",") if s.strip()
        ],
    }


def roll_pieces(finished: dict[str, Any], other: list[str]) -> list[tuple[str, Array, int]]:
    """The pieces cut from the roll: name, outline (mm) and how many."""
    out = []
    for p in finished.get("pieces") or []:
        name = str(p.get("name", ""))
        if any(name.startswith(o) for o in other) or not p.get("cut_mm"):
            continue
        out.append((name, np.asarray(p["cut_mm"], dtype=float), int(p.get("quantity", 1))))
    return out


def key(pieces: list[tuple[str, Array, int]], cfg: dict[str, Any]) -> str:
    h = hashlib.sha256(json.dumps({**cfg, "format": FORMAT}, sort_keys=True).encode())
    for name, ring, qty in pieces:
        h.update(f"{name}:{qty}:".encode())
        h.update(np.round(ring, 1).tobytes())
    return h.hexdigest()[:24]  # param-ok: a short file name


def _mask(poly: Polygon, cell: float, grow: float) -> NDArray[np.bool_]:
    poly = poly.buffer(grow) if grow > 0 else poly
    minx, miny, maxx, maxy = poly.bounds
    xs, ys = np.asarray(poly.exterior.coords).T
    rows = int(np.ceil((maxy - miny) / cell)) + 1
    cols = int(np.ceil((maxx - minx) / cell)) + 1
    m = np.zeros((rows, cols), dtype=bool)
    rr, cc = fill_polygon((ys - miny) / cell, (xs - minx) / cell, m.shape)
    m[rr, cc] = True
    return m


def _place(
    grid: NDArray[np.bool_], masks: list[NDArray[np.bool_]], end: int, leftmost: bool
) -> tuple[int, int, int, int]:
    """The best place for one piece: (its far end, column, row, which mask). Two rules: the
    nearest far end, or (`leftmost`) the first column, then row, then the turn narrowest across
    the roll (which leaves the roll's width to the next piece)."""
    best: tuple[int, int, int, int] | None = None
    width = grid.shape[0]
    for i, m in enumerate(masks):
        h, w = m.shape
        if h > width:
            continue
        # columns beyond `end` are free: the piece always fits from there
        window = grid[:, : end + w]
        hits = fftconvolve(window.astype(float), m[::-1, ::-1].astype(float), mode="valid")
        free = hits < HIT
        cols = np.flatnonzero(free.any(axis=0))
        c = int(cols[0]) if len(cols) else end
        r = int(np.flatnonzero(free[:, c])[0]) if len(cols) else 0
        cand = (c + w, c, r, i)
        if best is None or (
            (c, r, h) < (best[1], best[2], masks[best[3]].shape[0]) if leftmost else cand < best
        ):
            best = cand
    if best is None:
        raise ValueError("a piece is wider than the roll in every turn")
    return best


def _narrowest(ring: Array, angles: list[float] | None) -> float:
    """The piece's least width across the roll over its allowed turns (None: any turn)."""
    poly = Polygon(ring).buffer(0)
    if angles is None:  # any turn: the minimum rotated rectangle's short side, near enough
        rect = np.asarray(poly.minimum_rotated_rectangle.exterior.coords)
        sides = np.linalg.norm(np.diff(rect[:3], axis=0), axis=1)
        return float(min(sides))
    widths = []
    for a in angles:
        turned = np.asarray(affinity.rotate(poly, a, origin="centroid").exterior.coords)
        widths.append(float(np.ptp(turned[:, 1])))
    return min(widths)


def _angles(cfg: dict[str, Any]) -> list[float] | None:
    step = int(cfg["angle_step_deg"])
    return None if step <= 0 else [float(a) for a in range(0, FULL_TURN_DEG, step)]


def _piece_angles(ring: Array, cfg: dict[str, Any]) -> list[float] | None:
    """A piece's allowed turns: `angle_step_deg` from its grain turn. With `long_side_along`
    (ADR-191) the grain runs along the piece's long side, as the workshop lists every piece
    (length along the roll x width across it): a piece standing upright starts a quarter turn
    round, so 180 degree steps keep its long side along the roll."""
    angles = _angles(cfg)
    if angles is None or not cfg.get("long_side_along"):
        return angles
    span = np.ptp(np.asarray(ring, dtype=np.float64), axis=0)
    base = QUARTER_TURN_DEG if span[1] > span[0] else 0.0
    return [float((base + a) % FULL_TURN_DEG) for a in angles]


def nest(pieces: list[tuple[str, Array, int]], cfg: dict[str, Any]) -> dict[str, Any]:
    """Nest the pieces on the roll: Sparrow (ADR-187) unless `engine` is raster or a piece is
    wider than the roll in every turn. The raster rule runs as well and the shorter wins:
    Sparrow can stay in a poor layout of a few near-equal pieces (two panels of just under half
    the roll's width laid end to end instead of side by side, ADR-187), where the rule's
    narrowest turn finds it; on a real cover Sparrow is shorter."""
    raster = {**_raster(pieces, cfg), "engine": "raster"}
    if cfg.get("engine", "raster") == "sparrow" and pieces:
        if all(_narrowest(ring, _piece_angles(ring, cfg)) <= cfg["usable_mm"]
               for _, ring, _ in pieces):  # fmt: skip
            sparrow = _sparrow(pieces, cfg)
            if sparrow["length_mm"] <= raster["length_mm"]:
                return sparrow
            return {**raster, "sparrow_mm": sparrow["length_mm"]}
    return raster


def _sparrow(pieces: list[tuple[str, Array, int]], cfg: dict[str, Any]) -> dict[str, Any]:
    import spyrrow

    items = []
    for name, ring, qty in pieces:
        # a ring closed by repeating its first point: spyrrow closes it itself
        pts = ring[:-1] if len(ring) > 1 and np.allclose(ring[0], ring[-1]) else ring
        item = spyrrow.Item(name, [(float(x), float(y)) for x, y in pts], demand=qty,
                            allowed_orientations=_piece_angles(ring, cfg))  # fmt: skip
        items.append(item)
    config = spyrrow.StripPackingConfig(
        total_computation_time=max(int(cfg["seconds"]), 1),
        seed=1,  # param-ok: a fixed seed, the same nest on every run
        num_workers=1,  # one thread: with the seed and budget the nest is reproducible
        max_evaluations=max(int(cfg["evaluations"]), 1),
        min_items_separation=float(cfg["gap_mm"]) or None,
    )
    sol = spyrrow.StripPackingInstance("cover", float(cfg["usable_mm"]), items).solve(config)
    a = sum(Polygon(ring).buffer(0).area * qty for _, ring, qty in pieces) / MM_PER_M**2
    length = float(sol.width)
    usable = float(cfg["usable_mm"])
    return {
        "length_mm": round(length, 0),
        "area_m2": round(a, 3),
        "efficiency": round(a / (length / MM_PER_M * usable / MM_PER_M), 3) if length else 0.0,
        "pieces": sum(qty for _, _, qty in pieces),
        "too_wide": 0,
        "engine": "sparrow",
        # where each copy lies: its outline turned `rotation_deg` (counter-clockwise, about the
        # origin of its finished.json cut_mm) and moved by (x, y); x along the roll
        "placed": [
            {
                "name": pi.id,
                "rotation_deg": round(float(pi.rotation), 4),
                "x": round(float(pi.translation[0]), 2),
                "y": round(float(pi.translation[1]), 2),
            }
            for pi in sol.placed_items
        ],  # fmt: skip
    }


def placed_outline(ring: Array, place: dict[str, Any]) -> Array:
    """A piece's outline where the nest put it (see `_sparrow`'s `placed`)."""
    t = np.radians(float(place["rotation_deg"]))
    rot = np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])
    out: Array = np.asarray(ring, dtype=np.float64) @ rot.T + [place["x"], place["y"]]
    return out


def write_marker(
    base: Path, pieces: list[tuple[str, Array, int]], result: dict[str, Any], usable: float
) -> list[Path]:
    """The marker of a Sparrow nest: <base>.svg (to look at) and <base>.dxf (CUT: the pieces'
    outlines, the roll's edges; PEN: each piece's name), x along the roll, y across it, mm.
    Nothing for a raster nest (it keeps no placements)."""
    placed = result.get("placed")
    if not placed:
        return []
    rings = {name: ring for name, ring, _ in pieces}
    length = float(result["length_mm"])
    shapes = [(p["name"], placed_outline(rings[p["name"]], p)) for p in placed]
    doc = ezdxf.new("R2010", units=4)  # mm
    for layer, colour in LAYERS.items():
        doc.layers.add(layer, color=colour)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (length, 0)], dxfattribs={"layer": "ROLL"})
    msp.add_lwpolyline([(0, usable), (length, usable)], dxfattribs={"layer": "ROLL"})
    for name, ring in shapes:
        msp.add_lwpolyline([tuple(map(float, q)) for q in ring], close=True,
                           dxfattribs={"layer": "CUT"})  # fmt: skip
        c = Polygon(ring).representative_point()
        msp.add_text(name.upper(), height=MARKER_TEXT_MM,
                     dxfattribs={"layer": "PEN", "insert": (c.x, c.y)})  # fmt: skip
    dxf = base.with_suffix(".dxf")
    doc.saveas(dxf)
    pad = MARKER_TEXT_MM
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{length + 2 * pad:.0f}mm" '
        f'height="{usable + 2 * pad:.0f}mm" viewBox="{-pad:.0f} {-pad:.0f} '
        f'{length + 2 * pad:.0f} {usable + 2 * pad:.0f}">',
        f'<rect x="0" y="0" width="{length:.1f}" height="{usable:.1f}" fill="#f4f1ea" '
        'stroke="#888" stroke-width="2"/>',
        f'<g transform="translate(0 {usable:.1f}) scale(1 -1)" fill="#d7e3f4" stroke="#c00" '
        'stroke-width="2">',
    ]
    for _, ring in shapes:
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in ring)
        out.append(f'<polygon points="{pts}"/>')
    out.append("</g>")
    out.append(f'<g font-family="sans-serif" font-size="{MARKER_TEXT_MM}" fill="#003" '
               'text-anchor="middle">')  # fmt: skip
    for name, ring in shapes:
        c = Polygon(ring).representative_point()
        out.append(f'<text x="{c.x:.1f}" y="{usable - c.y:.1f}">{name.upper()}</text>')
    out.append(f'<text x="0" y="{usable + pad * 0.9:.0f}" text-anchor="start">'
               f'{length / MM_PER_M:.2f} m x {usable / MM_PER_CM:.0f} cm, '
               f'{result["efficiency"]:.0%} used</text>')  # fmt: skip
    out.append("</g></svg>")
    svg = base.with_suffix(".svg")
    svg.write_text("\n".join(out) + "\n", encoding="utf-8")
    return [svg, dxf]


def _raster(pieces: list[tuple[str, Array, int]], cfg: dict[str, Any]) -> dict[str, Any]:
    """Nest the pieces on the roll; the shortest of `orders` piece orders."""
    cell, usable = cfg["cell_mm"], cfg["usable_mm"]
    rows = int(usable // cell)
    copies: list[tuple[str, Polygon, list[float]]] = []
    for name, ring, qty in pieces:
        poly = Polygon(ring).buffer(0)
        turns = _piece_angles(ring, cfg) or [
            float(a) for a in range(0, FULL_TURN_DEG, RASTER_STEP_DEG)
        ]
        copies += [(name, poly, turns)] * qty
    if not copies:
        return {"length_mm": 0.0, "area_m2": 0.0, "efficiency": 0.0, "pieces": 0, "too_wide": 0}
    masks: dict[int, list[NDArray[np.bool_]]] = {}
    too_wide = 0
    for i, (_, p, turns) in enumerate(copies):
        turned = [
            _mask(affinity.rotate(p, a, origin="centroid"), cell, cfg["gap_mm"] / 2) for a in turns
        ]
        fits = [m for m in turned if m.shape[0] <= rows]
        if not fits:
            # wider than the roll in every turn (the cover warns, it needs another seam): its
            # narrowest turn, cut to the roll's width, still counts its length
            too_wide += 1
            fits = [min(turned, key=lambda m: m.shape[0])[:rows]]
        masks[i] = fits
    idx = list(range(len(copies)))
    area = [copies[i][1].area for i in idx]
    longest = [max(np.ptp(np.asarray(copies[i][1].exterior.coords), axis=0)) for i in idx]
    orders = [
        sorted(idx, key=lambda i: -area[i]),
        sorted(idx, key=lambda i: -longest[i]),
    ]
    rng = random.Random(len(copies))  # deterministic: the same pieces, the same orders
    while len(orders) < max(int(cfg["orders"]), 1):
        orders.append(rng.sample(idx, len(idx)))
    total_cols = sum(max(m.shape[1] for m in masks[i]) for i in idx) + 1
    best_len = None
    for order, leftmost in product(orders[: max(int(cfg["orders"]), 1)], (False, True)):
        grid = np.zeros((rows, total_cols), dtype=bool)
        end = 0
        for i in order:
            far, c, r, k = _place(grid, masks[i], end, leftmost)
            m = masks[i][k]
            grid[r : r + m.shape[0], c : c + m.shape[1]] |= m
            end = max(end, far)
        if best_len is None or end < best_len:
            best_len = end
    assert best_len is not None
    # the far end counts the half gap grown on the last piece; the roll ends at its edge
    length = max(best_len * cell - cfg["gap_mm"] / 2, 0.0)
    a = sum(area) / MM_PER_M**2
    return {
        "length_mm": round(length, 0),
        "area_m2": round(a, 3),
        "efficiency": round(a / (length / MM_PER_M * usable / MM_PER_M), 3) if length else 0.0,
        "pieces": len(copies),
        "too_wide": too_wide,
    }


def cache_dir(models: Path) -> Path:
    """<data>/nest-cache for the models folder <data>/models."""
    return models.parent / CACHE_DIR


def for_model(
    model_dir: Path, params: EffectiveParams, cache: Path | None
) -> dict[str, Any] | None:
    """The cached nest of a cover's current pieces, or None when it was not made yet."""
    if cache is None:
        return None
    fin = json.loads((model_dir / "finished.json").read_text(encoding="utf-8"))
    cfg = settings(params)
    path = cache / f"{key(roll_pieces(fin, cfg['other_material']), cfg)}.json"
    if not path.is_file():
        return None
    try:
        out: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return out


def marker(
    model_dir: Path, params: EffectiveParams, cache: Path | None
) -> tuple[dict[str, Any], Path] | None:
    """The cover's current marker for the studio (ADR-189): the nest's result with every copy's
    outline where it lies (`outlines`: name and points, mm, x along the roll), and the path of
    its files without suffix (<key>.svg, <key>.dxf). None when the current pieces are not nested
    yet, or by the raster rule (no placements)."""
    if cache is None:
        return None
    fin = json.loads((model_dir / "finished.json").read_text(encoding="utf-8"))
    cfg = settings(params)
    pieces = roll_pieces(fin, cfg["other_material"])
    base = cache / key(pieces, cfg)
    try:
        out: dict[str, Any] = json.loads(base.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not out.get("placed"):
        return None
    rings = {name: ring for name, ring, _ in pieces}
    out["outlines"] = [
        {"name": p["name"],
         "points": [[round(float(x), 1), round(float(y), 1)]
                    for x, y in placed_outline(rings[p["name"]], p)]}
        for p in out["placed"] if p["name"] in rings
    ]  # fmt: skip
    return out, base


def make(model_dir: Path, params: EffectiveParams, cache: Path) -> tuple[dict[str, Any], bool]:
    """Nest the cover's pieces into the cache when they are not there yet; (result, made)."""
    fin = json.loads((model_dir / "finished.json").read_text(encoding="utf-8"))
    cfg = settings(params)
    pieces = roll_pieces(fin, cfg["other_material"])
    path = cache / f"{key(pieces, cfg)}.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8")), False
    out = {**nest(pieces, cfg), "settings": cfg, "format": FORMAT}
    cache.mkdir(parents=True, exist_ok=True)
    write_marker(path.with_suffix(""), pieces, out, cfg["usable_mm"])
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
    return out, True
