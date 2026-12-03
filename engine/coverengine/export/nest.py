"""The cover's fabric on the roll, nested on the pieces' true shape (ADR-166).

The cutting table's own software nests the pieces; this is the engine's estimate of the length
it will use, for the costing. Pieces are rasterised on a grid of `nest.cell_mm` (grown by half of
`nest.gap_mm` on every side), turned in steps of `nest.angle_step_deg` (the fabric has no
direction) and placed one by one: where the roll ends nearest, or at the first place along the
roll in the piece's turn narrowest across it. A few piece orders are tried (`nest.orders`), each
with both rules, and the shortest roll wins. Pieces cut from another material
(`nest.other_material`, the vent's membrane is sling) are left out.

The result is kept in <data>/nest-cache/<key>.json, the key a hash of the pieces' outlines and the
nest settings: a cover whose pieces did not change keeps its result, a changed cover gets a new
one. `scripts/nest_fill.py` fills the cache (daily in housekeeping.sh); until then the costing
uses the row layout of the cut plan (`finished.json` sheet.roll_length_mm).
"""

from __future__ import annotations

import hashlib
import json
import random
from itertools import product
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.signal import fftconvolve
from shapely import affinity
from shapely.geometry import Polygon
from skimage.draw import polygon as fill_polygon

from coverengine.params import EffectiveParams

Array = NDArray[np.float64]
CACHE_DIR = "nest-cache"  # in the data folder, beside models/
FORMAT = 1
MM_PER_M = 1000.0  # param-ok: units
FULL_TURN_DEG = 360  # param-ok: geometry
HIT = 0.5  # param-ok: an overlap count from the FFT is an integer, rounded at the half


def settings(params: EffectiveParams) -> dict[str, Any]:
    return {
        # the table's nesting width (ADR-168), else the roll's usable width
        "usable_mm": float(params["nest.width_mm"] or params["roll.usable_width_mm"]),  # type: ignore[arg-type]
        "cell_mm": float(params["nest.cell_mm"]),  # type: ignore[arg-type]
        "gap_mm": float(params["nest.gap_mm"]),  # type: ignore[arg-type]
        "angle_step_deg": int(params["nest.angle_step_deg"]),  # type: ignore[call-overload]
        "orders": int(params["nest.orders"]),  # type: ignore[call-overload]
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


def nest(pieces: list[tuple[str, Array, int]], cfg: dict[str, Any]) -> dict[str, Any]:
    """Nest the pieces on the roll; the shortest of `orders` piece orders."""
    cell, usable = cfg["cell_mm"], cfg["usable_mm"]
    rows = int(usable // cell)
    angles = range(0, FULL_TURN_DEG, max(int(cfg["angle_step_deg"]), 1))
    copies: list[tuple[str, Polygon]] = []
    for name, ring, qty in pieces:
        poly = Polygon(ring).buffer(0)
        copies += [(name, poly)] * qty
    if not copies:
        return {"length_mm": 0.0, "area_m2": 0.0, "efficiency": 0.0, "pieces": 0, "too_wide": 0}
    masks: dict[int, list[NDArray[np.bool_]]] = {}
    too_wide = 0
    for i, (_, p) in enumerate(copies):
        turned = [
            _mask(affinity.rotate(p, a, origin="centroid"), cell, cfg["gap_mm"] / 2) for a in angles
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
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
    return out, True
