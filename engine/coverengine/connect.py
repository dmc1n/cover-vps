"""Zip sets (owner, 3 Dec 2026; ADR-169, docs/plans/zip-sets.md): covers zipped together.

A cover's *open sides* (`features.connect_sides`, piece names) are side walls that come out: the
wall is a removable panel zipped in up both verticals and over the top; the hem runs on. Every
open side carries the same zipper half on the cover; the panel carries the other half. Two
covers standing open side to open side are joined by a *double zipper*: one narrow tape with a
chain on each edge, no fabric between, so no flat area where water could stand (owner, 3 Dec
2026: "het koppelstuk moet niet breed zijn, is een dubbele rits niet beter, we willen geen
stilstaand water in de koppelstukken"). The double zipper is a part to buy, not a piece to cut.

This module:

- `zipper_edges`: which edges of which pieces become zipper edges (the panel's non-hem edges
  and its neighbours' mating edges), and why a named piece cannot open;
- `opening`: one open side as finished.json's `openings` list keeps it (its zipper run, its
  flat profile seen from outside, its hem line in plan for snapping);
- `groups_of`: a cover's zip-set groups, read live from its cover.json (top-level `zip_groups`,
  else the legacy `features.connect_group`; never baked into an export, so setting them changes
  no file but cover.json and no Desk approval reopens); `groups_compatible`: pairwise, a shared
  group (a cover without one zips to none, 9 Dec 2026); `set_family`: a zip set is one family;
- `zipper_marks`: the pen marks on a zipper edge and on the removable panel;
- `matches` and `connector`: whether two open sides take one double zipper (the same zipper
  run and the same profile, mirrored as they face each other, within `connect.match_mm`), and
  that double zipper as a part (its length, sliders, price inputs).
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from numpy.typing import NDArray
from shapely.ops import polylabel

from coverengine.errors import CoverError
from coverengine.params import EffectiveParams

Array = NDArray[np.float64]
ZIPPER = "zipper"
DOUBLE = "zipper-double"
PANEL_LABEL = "REMOVABLE SIDE PANEL"
MARK_LABELS = 2.0  # param-ok: layout, a tick this many label heights long
SMALL = 0.6  # param-ok: layout, small pen text in label heights
MM_PER_M = 1000.0  # param-ok: unit conversion
LABEL_DROP = 3.0  # param-ok: layout, the panel's label this many label heights under its centre


def _p(params: EffectiveParams, key: str) -> float:
    return float(params[key])  # type: ignore[arg-type]


def open_names(params: EffectiveParams) -> list[str]:
    """The pieces named in `features.connect_sides`, in order, without repeats."""
    raw = str(params["features.connect_sides"] or "")
    return list(dict.fromkeys(s.strip() for s in raw.split(",") if s.strip()))


GROUPS_KEY = "zip_groups"  # cover.json's top-level list of zip-set groups (canonical)
GROUPS_MAX = 20  # param-ok: a list's limit, the field's size
GROUP_CHARS = 40  # param-ok: a name's length, the field's limit
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def group_slug(raw: Any) -> str:
    """A group as typed made a lower-case slug ("Aspen Lounge" -> "aspen-lounge"); "" for
    none. A ValueError for anything but letters, digits, spaces, dashes and underscores (a
    slash too: "Aspen/Kota" is two groups, given as two)."""
    s = re.sub(r"[\s_]+", "-", ("" if raw is None else str(raw)).strip().lower()).strip("-")
    if s and not _SLUG.match(s):
        raise ValueError(f"a group is letters, digits and dashes: {raw!r}")
    return s[:GROUP_CHARS].rstrip("-")


def normalize_groups(raw: list[Any]) -> list[str]:
    """A list of groups as typed: slugs, in their order, without repeats or empties; a
    ValueError for a bad name or more than `GROUPS_MAX`."""
    if not isinstance(raw, list):
        raise ValueError("zip-set groups are a list")
    out = list(dict.fromkeys(g for g in (group_slug(x) for x in raw) if g))
    if len(out) > GROUPS_MAX:
        raise ValueError(f"at most {GROUPS_MAX} zip-set groups, not {len(out)}")
    return out


def groups_in_doc(doc: dict[str, Any]) -> list[str]:
    """A cover.json's zip-set groups: its `zip_groups` list when it has the key (an empty list
    too: none, the legacy scalar ignored), else the legacy `parameters.features.connect_group`
    as a list of one (or none). A bad stored name is skipped, never fatal."""
    if GROUPS_KEY in doc:
        raw = doc[GROUPS_KEY] if isinstance(doc[GROUPS_KEY], list) else []
        out: list[str] = []
        for g in raw:
            try:
                s = group_slug(g)
            except ValueError:
                continue
            if s and s not in out:
                out.append(s)
        return out[:GROUPS_MAX]
    params = doc.get("parameters")
    feats = params.get("features") if isinstance(params, dict) else None
    legacy = feats.get("connect_group") if isinstance(feats, dict) else None
    try:
        g = group_slug(legacy or "")
    except ValueError:
        return []
    return [g] if g else []


def groups_of(model_dir: Path) -> list[str]:
    """A cover's zip-set groups, read live from its cover.json (`groups_in_doc`): [] when it
    has none or its cover.json cannot be read. `matches` compares the `groups` its callers put
    on each opening from here, never ones baked into finished.json."""
    try:
        doc = json.loads((model_dir / "cover.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return groups_in_doc(doc) if isinstance(doc, dict) else []


def group_of(model_dir: Path) -> str:
    """A cover's first zip-set group ("" for none): for callers that know one group only."""
    gs = groups_of(model_dir)
    return gs[0] if gs else ""


def groups_compatible(a: list[str], b: list[str]) -> tuple[bool, str]:
    """Two covers' zip-set groups, pairwise (never transitive): they go together only when they
    share one (owner, 9 Dec 2026: "als je een cover pakt van portofino moeten alleen covers in
    de family naam portofino te koppelen zijn"). A cover without a group goes with none: the
    legacy wildcard is gone. The physical checks (zipper run, hem, profile) still decide."""
    if not a or not b:
        return False, "a cover without a zip-set group zips to none: give it one first"
    if set(a) & set(b):
        return True, ""
    return False, f"groups {'/'.join(a)} and {'/'.join(b)} differ"


def set_families(member_groups: list[list[str]]) -> list[str]:
    """The zip-set groups every member of a set shares, in the first member's order: the
    families the set can be. [] when a member has none or they share none."""
    if not member_groups or any(not gs for gs in member_groups):
        return []
    common = set(member_groups[0]).intersection(*map(set, member_groups[1:]))
    return [g for g in member_groups[0] if g in common]


def set_family(member_groups: list[list[str]], names: list[str],
               wanted: str | None = None) -> str:  # fmt: skip
    """A zip set's family: `wanted` when every member is in it, else the only (or first) group
    they all share. A ValueError naming the member that is off when there is none: a zip set
    is one family (owner, 9 Dec 2026), never covers of different families zipped together."""
    for gs, name in zip(member_groups, names, strict=True):
        if not gs:
            raise ValueError(f"{name} has no zip-set group: give it one before zipping it")
    if wanted:
        w = group_slug(wanted)
        off = [n for gs, n in zip(member_groups, names, strict=True) if w not in gs]
        if off:
            raise ValueError(f"not in family {w}: {', '.join(off)}")
        return w
    fams = set_families(member_groups)
    if not fams:
        first = member_groups[0]
        off = [n for gs, n in zip(member_groups, names, strict=True) if not set(gs) & set(first)]
        raise ValueError(f"the covers share no zip-set family ({names[0]}: {'/'.join(first)}; "
                         f"off: {', '.join(off) or 'none in common with all'})")  # fmt: skip
    return fams[0]


def _opening_groups(o: dict[str, Any]) -> list[str]:
    gs = o.get("groups")
    if isinstance(gs, list):
        return [str(g) for g in gs if g]
    g = str(o.get("group") or "")
    return [g] if g else []


def _edge_indices(n: int, rng: list[int]) -> list[int]:
    i0, i1 = rng
    return [(i0 + j) % n for j in range((i1 - i0) % n + 1)]


def _lowest_hem(panels: list[dict[str, Any]]) -> float | None:
    zs = [e["z_mm"][0] for p in panels for e in p["edges"] if e["kind"] == "hem" and "z_mm" in e]
    return min(zs) if zs else None


def why_not(panel: dict[str, Any] | None, panels: list[dict[str, Any]],
            params: EffectiveParams) -> str:  # fmt: skip
    """Why this piece cannot be an open side ("" when it can): it must be a wall with one hem
    edge at the cover's lower end and every other edge a seam to another piece."""
    if panel is None:
        return "no such piece"
    hems = [e for e in panel["edges"] if e["kind"] == "hem"]
    if len(hems) != 1:
        return f"{len(hems)} hem edges (a wall has one, at the bottom)"
    others = [e for e in panel["edges"] if e["kind"] != "hem"]
    if not others or any(e["kind"] != "seam" or not e.get("mate") for e in others):
        return "an edge other than the hem is not a seam to another piece"
    low = _lowest_hem(panels)
    if low is not None and "z_mm" in hems[0]:
        reach = _p(params, "features.vent_min_height_mm")
        if max(hems[0]["z_mm"]) > low + reach:
            return "its hem is not at the cover's lower end"
    return ""


def zipper_edges(
    panels: list[dict[str, Any]], params: EffectiveParams
) -> tuple[set[tuple[str, int]], list[str], list[str]]:
    """The edges that become zipper edges, as (piece, edge index); the open sides that can
    open; warnings for the ones named that cannot. Nothing when `features.connect_sides` is
    empty, so every other cover is finished exactly as before."""
    names = open_names(params)
    if not names:
        return set(), [], []
    by_name = {p["name"]: p for p in panels}
    out: set[tuple[str, int]] = set()
    ok: list[str] = []
    warnings: list[str] = []
    for name in names:
        why = why_not(by_name.get(name), panels, params)
        if why:
            warnings.append(f"open side {name}: {why}; it stays sewn in")
            continue
        ok.append(name)
        for k, e in enumerate(by_name[name]["edges"]):
            if e["kind"] != "hem":
                out.add((name, k))
        for p in panels:
            if p["name"] == name:
                continue
            for k, e in enumerate(p["edges"]):
                if e["kind"] == "seam" and e.get("mate") == name:
                    out.add((p["name"], k))
    both = [n for n in ok if any(e.get("mate") in ok for e in by_name[n]["edges"])]
    if both:
        warnings.append(f"open sides {', '.join(both)} meet each other: the edge between them "
                        "is a zipper on both panels")  # fmt: skip
    return out, ok, warnings


def _frame(h0: Array, h1: Array) -> tuple[Array, Array]:
    ex = (h1 - h0) / (float(np.linalg.norm(h1 - h0)) or 1.0)
    return ex, np.array([-ex[1], ex[0]])


def _orient_plan(pts: Array, a: str, b: str, facing: tuple[float, float] | None,
                 centre: Array | None) -> tuple[Array, str, str]:  # fmt: skip
    """The hem line in plan running counter-clockwise round the cover (the cover on its left,
    the outside on its right)."""
    d = pts[-1] - pts[0]
    right = np.array([d[1], -d[0]])
    if facing is not None:
        out = float(right @ np.asarray(facing))
    elif centre is not None:
        out = -float(right @ (centre - (pts[0] + pts[-1]) / 2))
    else:
        out = 1.0
    if out < 0:
        return pts[::-1], b, a
    return pts, a, b


def opening(
    panel: dict[str, Any], walls: Any, params: EffectiveParams, centre: Array | None = None
) -> tuple[dict[str, Any], list[str]]:
    """One open side for finished.json's `openings`:

    - `piece`, `id`; no `group`: that is read live (`group_of`), so changing it exports
      nothing (an export before 4 Dec 2026 carries one, which is ignored);
    - `length_mm`: the zipper run, the sum of the piece's non-hem edges;
    - `hem_mm`: its hem's length;
    - `profile_mm`: the piece's seam-to-seam outline as seen from outside the cover, the hem
      from (0, 0) to (hem_mm, 0) running counter-clockwise round the cover (left to right seen
      from outside), the piece above it; hem first, then the zipper run back to (0, 0);
    - `corners_mm`: where the run turns from one edge to the next, mm along it from its start
      (the hem's right end seen from outside);
    - `plan_mm`: the hem line seen from above, two points in the model's frame, in the same
      counter-clockwise direction (None without panels.npz)."""
    warnings: list[str] = []
    name = panel["name"]
    outline = np.asarray(panel["outline_mm"], dtype=np.float64)
    n = len(outline)
    edges = panel["edges"]
    k = next(i for i, e in enumerate(edges) if e["kind"] == "hem")
    hem_idx = _edge_indices(n, edges[k]["range"])
    before, after = edges[k - 1], edges[(k + 1) % len(edges)]
    flat_ends = (str(before.get("mate") or ""), str(after.get("mate") or ""))
    plan = None
    forward = True  # the flat hem (outline order) runs counter-clockwise round the cover
    hems = getattr(walls, "hems", {}) or {}
    if name in hems:
        pts, a, b = hems[name]
        facing = (getattr(walls, "facing", {}) or {}).get(name)
        pts, a, b = _orient_plan(np.asarray(pts, dtype=np.float64), a, b, facing, centre)
        plan = [[round(float(x), 1), round(float(y), 1)] for x, y in (pts[0], pts[-1])]
        if a != b and flat_ends == (b, a):
            forward = False
        elif not (a != b and flat_ends == (a, b)):
            warnings.append(f"open side {name}: which end of its hem is which is not known "
                            "from its neighbours; its profile may be mirrored")  # fmt: skip
    if forward:
        order = [(hem_idx[0] + j) % n for j in range(n)]
    else:
        order = [(hem_idx[-1] - j) % n for j in range(n)]
    ring = outline[order]
    h = len(hem_idx)
    h0, h1 = ring[0], ring[h - 1]
    ex, ey = _frame(h0, h1)
    local = np.column_stack([(ring - h0) @ ex, (ring - h0) @ ey])
    if local[:, 1].mean() < 0:  # the piece above its hem, as seen from outside
        local[:, 1] *= -1
    hem_len = float(edges[k]["length_2d_mm"])
    run_len = float(sum(e["length_2d_mm"] for i, e in enumerate(edges) if i != k))
    # the run's corners: where one non-hem edge ends and the next begins
    bounds = {int(e["range"][j]) for i, e in enumerate(edges) if i != k for j in (0, 1)}
    run = [*order[h - 1 :], order[0]]
    run_pts = np.vstack([local[h - 1 :], local[:1]])
    seg = np.linalg.norm(np.diff(run_pts, axis=0), axis=1)
    acc = np.concatenate([[0.0], np.cumsum(seg)])
    scale = run_len / acc[-1] if acc[-1] else 1.0
    corners = [round(float(acc[j] * scale), 1) for j, i in enumerate(run)
               if 0 < j < len(run) - 1 and i in bounds]  # fmt: skip
    return {
        "piece": name,
        "id": panel["id"],
        "length_mm": round(run_len, 1),
        "hem_mm": round(hem_len, 1),
        "profile_mm": [[round(float(x), 1), round(float(y), 1)] for x, y in local],
        "corners_mm": corners,
        "plan_mm": plan,
        "zipper": str(params["connect.zipper"]),
    }, warnings


def _centred(text: str, at: Array, height: float) -> tuple[str, Array, float]:
    from coverengine.export.strokefont import text_width

    return text, at - [text_width(text, height) / 2, height / 2], height


def zipper_marks(piece: Any, outline: Array, edges: list[dict[str, Any]], kinds: list[str],
                 panel: bool, params: EffectiveParams) -> None:  # fmt: skip
    """Pen marks: "ZIP" inside every zipper edge; on the removable panel also its label, the
    zipper's name and a tick at both ends of the zipper run (where it meets the hem)."""
    label = _p(params, "pen.label_height_mm")
    n = len(outline)
    for e, kind in zip(edges, kinds, strict=True):
        if kind != ZIPPER:
            continue
        pts = outline[_edge_indices(n, e["range"])]
        seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
        acc = np.concatenate([[0.0], np.cumsum(seg)])
        if acc[-1] <= 0:
            continue
        i = int(np.clip(np.searchsorted(acc, acc[-1] / 2) - 1, 0, len(seg) - 1))
        t = (pts[i + 1] - pts[i]) / (seg[i] or 1.0)
        mid = pts[i] + t * (acc[-1] / 2 - acc[i])
        inward = np.array([-t[1], t[0]])  # counter-clockwise outline: inside on the left
        piece.pen_text.append(_centred("ZIP", mid + inward * label * MARK_LABELS, label * SMALL))
    if not panel:
        return
    k = next(i for i, e in enumerate(edges) if e["kind"] == "hem")
    hem = outline[_edge_indices(n, edges[k]["range"])]
    for end, nxt in ((hem[0], hem[1]), (hem[-1], hem[-2])):
        d = end - nxt
        d = d / (float(np.linalg.norm(d)) or 1.0)
        piece.pen_lines.append(np.array([end, end + d * label * MARK_LABELS]))
    centre = np.asarray(shapely.Polygon(outline).representative_point().coords[0])
    below = centre - [0.0, LABEL_DROP * label]  # under the piece's own label
    piece.pen_text.append(_centred(PANEL_LABEL, below, label * SMALL))
    zipper = f"ZIP {str(params['connect.zipper']).upper()}"
    piece.pen_text.append(_centred(zipper, below - [0.0, label], label * SMALL))


# ---- two open sides, one double zipper -----------------------------------------------------


def seen_from_outside(o: dict[str, Any], mirror: bool = False) -> Array:
    """An opening's profile as seen from outside; a mirrored member's mirrored (x -> hem - x)."""
    prof = np.asarray(o["profile_mm"], dtype=np.float64)
    if mirror:
        prof = prof.copy()
        prof[:, 0] = float(o["hem_mm"]) - prof[:, 0]
    return prof


def matches(a: dict[str, Any], b: dict[str, Any], params: EffectiveParams,
            mirror_a: bool = False, mirror_b: bool = False) -> tuple[bool, str]:  # fmt: skip
    """Whether open sides `a` and `b` (finished.json openings), standing face to face, take one
    double zipper: zipper runs within `connect.match_mm`, hem lengths too, and a's profile on
    b's mirrored (face to face, b's left is a's right) within it. The reason when not."""
    tol = _p(params, "connect.match_mm")
    ok, why = groups_compatible(_opening_groups(a), _opening_groups(b))
    if not ok:
        return False, why
    d_run = abs(float(a["length_mm"]) - float(b["length_mm"]))
    if d_run > tol:
        return False, (f"zipper runs {float(a['length_mm']):.0f} and {float(b['length_mm']):.0f}"
                       f" mm differ by {d_run:.0f} mm (at most {tol:g})")  # fmt: skip
    d_hem = abs(float(a["hem_mm"]) - float(b["hem_mm"]))
    if d_hem > tol:
        return False, f"hems differ by {d_hem:.0f} mm (at most {tol:g})"
    pa = seen_from_outside(a, mirror_a)
    # face to face: b seen from a's outside is b seen from its own outside, mirrored
    pb = seen_from_outside(b, not mirror_b)
    off = shapely.Polygon(pa).hausdorff_distance(shapely.Polygon(pb))
    if off > tol:
        return False, f"their shapes differ by {off:.0f} mm (at most {tol:g}): mirror one member?"
    return True, ""


def connector(a: dict[str, Any], b: dict[str, Any], params: EffectiveParams,
              mirror_a: bool = False, mirror_b: bool = False) -> dict[str, Any]:  # fmt: skip
    """The double zipper joining open sides `a` and `b`: a part, not a piece to cut. Raises
    CoverError when the two do not match (`matches`)."""
    ok, why = matches(a, b, params, mirror_a, mirror_b)
    if not ok:
        raise CoverError(f"{a['piece']} and {b['piece']} do not take one double zipper: {why}")
    length = max(float(a["length_mm"]), float(b["length_mm"]))
    return {
        "type": DOUBLE,
        "name": f"Double zipper {params['connect.zipper']}",
        "length_mm": round(length, 1),
        "sliders": int(params["connect.double_zipper_sliders"]),  # type: ignore[call-overload]
        "corners_mm": a.get("corners_mm") or [],
    }


def parts(connectors: list[dict[str, Any]]) -> dict[str, float]:
    """A set's connectors as costing facts: metres of double zipper and sliders."""
    metres = sum(float(c["length_mm"]) for c in connectors) / MM_PER_M
    return {
        "double_zipper_m": round(metres, 3),
        "slider": float(sum(int(c.get("sliders") or 0) for c in connectors)),
    }


def angle_of(p: Any) -> float:
    """The direction of a plan line (two points), degrees."""
    a, b = np.asarray(p[0], dtype=np.float64), np.asarray(p[1], dtype=np.float64)
    return math.degrees(math.atan2(float(b[1] - a[1]), float(b[0] - a[0])))


# ---- the cover page's picture: the walls laid open round the top --------------------------

SIMPLIFY = 0.004  # param-ok: layout, the picture's outlines kept to this share of its size
TANGENT = 0.05  # param-ok: layout, a hem's direction taken over this share of its length
PROBE = 50.0  # param-ok: a point this far beside a wall tells out from in (as vent_walls)


def _boundary_loop(faces: NDArray[np.int64]) -> list[int]:
    """A piece's outer boundary as vertex indices in order: the longest loop of the edges that
    belong to one of its triangles only."""
    e = np.sort(faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    uniq, count = np.unique(e, axis=0, return_counts=True)
    nbr: dict[int, list[int]] = {}
    for a, b in uniq[count == 1].tolist():
        nbr.setdefault(a, []).append(b)
        nbr.setdefault(b, []).append(a)
    seen: set[int] = set()
    best: list[int] = []
    for start in sorted(nbr):
        if start in seen:
            continue
        loop, prev, cur = [start], -1, start
        seen.add(start)
        while True:
            nxt = next((n for n in nbr[cur] if n != prev and n not in seen), None)
            if nxt is None:
                break
            loop.append(nxt)
            seen.add(nxt)
            prev, cur = cur, nxt
        if len(loop) > len(best):
            best = loop
    return best


def _longest_run(mask: NDArray[np.bool_]) -> tuple[int, int]:
    """The longest cyclic run of True in `mask`: (start, length)."""
    n = len(mask)
    if mask.all():
        return 0, n
    shift = int(np.flatnonzero(~mask)[0])
    m = np.roll(mask, -shift)
    best, start, run_at = (0, 0), 0, -1
    for i, on in enumerate(m.tolist() + [False]):
        if on and run_at < 0:
            run_at = i
        elif not on and run_at >= 0:
            if i - run_at > best[1]:
                best = (run_at, i - run_at)
            run_at = -1
    start, length = best
    return (start + shift) % n, length


def laid_open(v: Array, f: NDArray[np.int64], labels: NDArray[np.int64], names: list[str],
              walls: set[str], near: float) -> dict[str, dict[str, Any]]:  # fmt: skip
    """The cover seen from above with its walls laid open round it, as a box opened flat: a
    piece that is not a wall (a top) as seen from above; a wall turned down outward about its
    hem, so it lies on the ground beside its own hem line at its true size. Per piece in plan
    (mm, the model's frame): `outline` (closed), and for a wall its `hem` and its `zip` (the
    rest of its outline: both verticals and the top, where the zipper goes when it opens), and
    `label`, a point well inside it for its name."""
    loops: dict[str, Array] = {}
    for i, name in enumerate(names):
        mine = f[labels == i]
        if len(mine):
            loop = _boundary_loop(mine)
            if len(loop) >= 3:
                loops[name] = np.asarray(loop, dtype=np.int64)
    tops = [shapely.Polygon(v[lp, :2]).buffer(0) for n, lp in loops.items() if n not in walls]
    footprint = shapely.union_all([t for t in tops if not t.is_empty]) if tops else None
    centre = v[:, :2].mean(axis=0)
    out: dict[str, dict[str, Any]] = {}
    for name, ring in loops.items():
        p = v[ring]
        if name not in walls:
            out[name] = {"outline": p[:, :2], "hem": None, "zip": None}
            continue
        z0 = float(p[:, 2].min())
        start, length = _longest_run(p[:, 2] <= z0 + near)
        loop_n = len(ring)
        order = [(start + j) % loop_n for j in range(loop_n)]
        p = p[order]
        hem = p[:length, :2]
        if length < 2 or shapely.LineString(hem).length <= 0:
            out[name] = {"outline": p[:, :2], "hem": None, "zip": None}
            continue
        line = shapely.LineString(hem)
        half = line.length / 2
        mid = np.asarray(line.interpolate(half).coords[0])
        a = np.asarray(line.interpolate(half * (1 - 2 * TANGENT)).coords[0])
        b = np.asarray(line.interpolate(half * (1 + 2 * TANGENT)).coords[0])
        t = (b - a) / (float(np.linalg.norm(b - a)) or 1.0)
        right = np.array([t[1], -t[0]])
        if footprint is not None and not footprint.is_empty:
            inward = footprint.contains(shapely.Point(*(mid + right * PROBE)))
        else:
            inward = float(right @ (mid - centre)) < 0
        if inward:  # the hem runs with the outside on its right
            p = np.vstack([p[length - 1 :: -1], p[: length - 1 : -1]])
            hem = p[:length, :2]
            line = shapely.LineString(hem)
        # each point turned down about its nearest point on the hem
        s = shapely.line_locate_point(line, shapely.points(p[:, :2]))
        w = TANGENT * line.length
        q = shapely.get_coordinates(shapely.line_interpolate_point(line, s))
        qa = shapely.get_coordinates(shapely.line_interpolate_point(line, np.maximum(s - w, 0)))
        qb = shapely.get_coordinates(
            shapely.line_interpolate_point(line, np.minimum(s + w, line.length))
        )
        d = qb - qa
        d /= np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]  # param-ok: no zero division
        normal = np.column_stack([d[:, 1], -d[:, 0]])
        reach = np.hypot(np.linalg.norm(p[:, :2] - q, axis=1), p[:, 2] - z0)
        flat = q + normal * reach[:, None]
        out[name] = {"outline": flat, "hem": flat[:length],
                     "zip": np.vstack([flat[length - 1 :], flat[:1]])}  # fmt: skip
    if not out:
        return {}
    every = np.vstack([o["outline"] for o in out.values()])
    tol = SIMPLIFY * float(np.ptp(every, axis=0).max())

    def thin(pts: Array | None, closed: bool = False) -> list[list[float]] | None:
        if pts is None:
            return None
        g = shapely.LinearRing(pts) if closed else shapely.LineString(pts)
        c = shapely.get_coordinates(g.simplify(tol))
        if closed:
            c = c[:-1]
        return [[round(float(x), 1), round(float(y), 1)] for x, y in c]

    result: dict[str, dict[str, Any]] = {}
    for name, o in out.items():
        poly = shapely.Polygon(o["outline"]).buffer(0)
        if poly.geom_type == "MultiPolygon":
            poly = max(poly.geoms, key=lambda g: g.area)
        try:
            at = polylabel(poly, tol) if not poly.is_empty else None
        except Exception:  # noqa: BLE001 - a degenerate piece: its representative point
            at = None
        if at is None or at.is_empty:
            at = (
                poly.representative_point() if not poly.is_empty else shapely.Point(o["outline"][0])
            )
        result[name] = {"outline": thin(o["outline"], closed=True), "hem": thin(o["hem"]),
                        "zip": thin(o["zip"]),
                        "label": [round(float(at.x), 1), round(float(at.y), 1)]}  # fmt: skip
    return result


def picture(model_dir: Any, panels: list[dict[str, Any]],
            params: EffectiveParams) -> dict[str, dict[str, Any]]:  # fmt: skip
    """`laid_open` for a model folder, from its 3D pieces (`panels.npz`, labelled in the order
    of panels.json); {} without them. A wall is a piece with one hem edge (pattern.json)."""
    d = Path(model_dir)
    npz, pj = d / "panels.npz", d / "panels.json"
    if not npz.is_file():
        return {}
    try:
        names = [p["name"] for p in json.loads(pj.read_text(encoding="utf-8"))["panels"]]
    except (OSError, ValueError, KeyError, TypeError):
        names = [p["name"] for p in panels]
    walls = {p["name"] for p in panels
             if sum(1 for e in p.get("edges") or [] if e.get("kind") == "hem") == 1}  # fmt: skip
    with np.load(npz) as data:
        v = np.asarray(data["vertices"], dtype=np.float64)
        f = np.asarray(data["faces"], dtype=np.int64)
        labels = np.asarray(data["labels"], dtype=np.int64)
    return laid_open(v, f, labels, names, walls, _p(params, "features.vent_above_hem_mm"))


# ---- the zipper in 3D (owner, 10 Dec 2026; ADR-180) ----------------------------------------
#
# "we zouden graag de zip in het 3d model in de desk laten zien": where each open side's zipper
# runs on the cover, read off the same 3D pieces (panels.npz) that pattern.json and so the
# cutting file and the costing were made from. An open side's zipper edges are its non-hem
# edges (`zipper_edges`); in 3D they are its boundary's seam edges (panels.npz `seam_edges`,
# exactly as `build_patterns` labels them), one run from hem to hem.

ZIPPERS_JSON = "zippers.json"
ZIPPERS_FORMAT = 1  # an older (or newer) zippers.json is made again


def _run_mask(loop: NDArray[np.int64], v: Array, data: Any, near: float,
              seam_of: dict[tuple[int, int], int]) -> NDArray[np.bool_]:  # fmt: skip
    """Per boundary edge (loop[i] to loop[i+1]): whether it is a seam (a zipper edge). From
    panels.npz's seam edges; a file without them (or labelled none): every edge not along the
    piece's bottom (within `near` of its lowest point, as `laid_open` finds the hem)."""
    n = len(loop)
    nxt = np.roll(loop, -1)
    if seam_of:
        orig = np.asarray(data["original_vertex"], dtype=np.int64)
        a, b = orig[loop], orig[nxt]
        pairs = zip(a.tolist(), b.tolist(), strict=True)
        mask = np.array([(min(x, y), max(x, y)) in seam_of for x, y in pairs], dtype=bool)
        if mask.any() and not mask.all():
            return mask
    z = v[loop, 2]
    low = z <= float(z.min()) + near
    return ~(low & np.roll(low, -1)) if n else np.zeros(0, dtype=bool)


def runs_3d(model_dir: Path, openings: list[dict[str, Any]],
            params: EffectiveParams) -> dict[str, dict[str, Any]]:  # fmt: skip
    """Per open side (finished.json `openings`, by piece name) its zipper in 3D from the cover's
    pieces (panels.npz, labelled in panels.json's order), in the model's mm, Z up:

    - `run_3d_mm`: the run as one line, from the hem's end at `plan_mm[1]` (the profile's run
      starts there) up, over the top and down to the other end of the hem;
    - `edges_3d`: per zipped edge its `mate` (the piece on the other side) and the run's point
      indices `[from, to]` it spans: the removable wall's three zipped edges;
    - `length_3d_mm`: the run's length on the 3D cover.

    An open side not found in panels.npz is left out. Deterministic: the same files give the
    same lines."""
    d = Path(model_dir)
    npz, pj = d / "panels.npz", d / "panels.json"
    if not openings or not npz.is_file() or not pj.is_file():
        return {}
    try:
        report = json.loads(pj.read_text(encoding="utf-8"))
        names = [p["name"] for p in report["panels"]]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    seams = report.get("seams") or []
    near = _p(params, "features.vent_above_hem_mm")
    out: dict[str, dict[str, Any]] = {}
    with np.load(npz) as data:
        v = np.asarray(data["vertices"], dtype=np.float64)
        f = np.asarray(data["faces"], dtype=np.int64)
        labels = np.asarray(data["labels"], dtype=np.int64)
        seam_of: dict[tuple[int, int], int] = {}
        if "seam_edges" in data.files and "original_vertex" in data.files:
            seam_of = {(min(int(a), int(b)), max(int(a), int(b))): int(i)
                       for (a, b), i in zip(data["seam_edges"], data["seam_index"],
                                            strict=True)}  # fmt: skip
        for o in openings:
            name = str(o.get("piece") or "")
            if name not in names:
                continue
            k = names.index(name)
            mine = f[labels == k]
            if not len(mine):
                continue
            loop = np.asarray(_boundary_loop(mine), dtype=np.int64)
            if len(loop) < 3:
                continue
            mask = _run_mask(loop, v, data, near, seam_of)
            if not mask.any() or mask.all():
                continue
            start, length = _longest_run(mask)
            n = len(loop)
            idx = [(start + j) % n for j in range(length + 1)]
            pts = v[loop[idx]]
            # which piece each zipped edge meets (panels.json's seams), as point ranges
            mates: list[str] = []
            if seam_of:
                orig = np.asarray(data["original_vertex"], dtype=np.int64)
                for j in range(length):
                    a, b = int(orig[loop[idx[j]]]), int(orig[loop[idx[j + 1]]])
                    s = seam_of.get((min(a, b), max(a, b)))
                    pair = seams[s]["panels"] if s is not None and s < len(seams) else []
                    mates.append(next((str(m) for m in pair if m != name), ""))
            plan = o.get("plan_mm")
            if plan:
                end = np.asarray(plan[1], dtype=np.float64)
                if np.linalg.norm(pts[-1, :2] - end) < np.linalg.norm(pts[0, :2] - end):
                    pts = pts[::-1]
                    mates = mates[::-1]
            edges: list[dict[str, Any]] = []
            for j, m in enumerate(mates):
                if edges and edges[-1]["mate"] == m:
                    edges[-1]["to"] = j + 1
                else:
                    edges.append({"mate": m, "from": j, "to": j + 1})
            length_3d = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
            out[name] = {
                "run_3d_mm": [[round(float(x), 1) for x in p] for p in pts],
                "edges_3d": [{"mate": e["mate"], "range": [e["from"], e["to"]]} for e in edges],
                "length_3d_mm": round(length_3d, 1),
            }
    return out


def add_runs_3d(model_dir: Path, openings: list[dict[str, Any]], params: EffectiveParams) -> None:
    """`cover export`: each open side in finished.json's `openings` gets its zipper in 3D
    (`runs_3d`), so the 3D view shows the run the cutting file and the costing count."""
    runs = runs_3d(model_dir, openings, params)
    for o in openings:
        o.update(runs.get(str(o.get("piece") or ""), {}))


def zippers_doc(model_dir: Path, write: bool = True) -> dict[str, Any] | None:
    """The cover's zippers in 3D for the viewer (zippers.json, made when asked, as vents.json):
    per open side of finished.json its piece, zipper, run length (the costing's) and the run in
    3D (finished.json's own `run_3d_mm`, or for an export made before 10 Dec 2026 the same
    computation on panels.npz). No piece outline: viewers and the workshop may see it. None
    when the cover is not exported."""
    d = Path(model_dir)
    finished = d / "finished.json"
    if not finished.is_file():
        return None
    out = d / ZIPPERS_JSON
    inputs = [finished] + [d / n for n in ("panels.npz", "panels.json")]
    newest = max(p.stat().st_mtime for p in inputs if p.is_file())
    if out.is_file() and out.stat().st_mtime >= newest:
        try:
            cached = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
        if isinstance(cached, dict) and cached.get("format") == ZIPPERS_FORMAT:
            return cached
    try:
        fin = json.loads(finished.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    openings = [o for o in (fin.get("openings") or []) if isinstance(o, dict)]
    missing = [o for o in openings if not o.get("run_3d_mm")]
    computed: dict[str, dict[str, Any]] = {}
    if missing:
        from coverengine.params.registry import Registry, resolve_model

        params = resolve_model(d, {}, Registry.load(None), None)
        computed = runs_3d(d, missing, params)
    zippers, warnings = [], []
    for o in openings:
        name = str(o.get("piece") or "")
        run = o if o.get("run_3d_mm") else computed.get(name)
        if not run:
            warnings.append(f"{name}: its zipper is not found on the 3D pieces")
            continue
        zippers.append({
            "piece": name,
            "id": o.get("id"),
            "zipper": o.get("zipper"),
            "length_mm": o.get("length_mm"),
            "length_3d_mm": run.get("length_3d_mm"),
            "run_3d_mm": run["run_3d_mm"],
            "edges_3d": run.get("edges_3d") or [],
            "source": "finished" if run is o else "panels",
        })  # fmt: skip
    doc = {"format": ZIPPERS_FORMAT, "zippers": zippers, "warnings": warnings}
    if write:
        out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return doc
