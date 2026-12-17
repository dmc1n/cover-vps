"""Property-based tests for the cover geometry (engine/coverengine/drawn.py) and the webshop
proposal built on it (engine/coverengine/quote.py).

From the review of 10 Dec 2026 (docs/reviews/2026-12-10/property-tests.md); in the suite since
question #135 (owner, 10 Dec 2026). A known finding not fixed yet is a strict xfail.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

import numpy as np
import pytest
import shapely
from coverengine import drawn, quote
from coverengine.errors import CoverError
from coverengine.params import Registry
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

PARAMS = Registry.load(None).resolve()
ROLL = float(PARAMS["roll.usable_width_mm"]) - 2 * float(PARAMS["stitching.allowance_mm"])
SETTINGS = settings(max_examples=150, deadline=None,
                    suppress_health_check=[HealthCheck.too_slow])  # fmt: skip


@st.composite
def given_sizes(draw: Any, product: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for f, (_d, lo, hi) in quote.PRODUCTS[product]["fields"].items():
        if lo is None:
            out[f] = draw(st.booleans())
        else:
            out[f] = draw(st.integers(min_value=int(lo), max_value=int(hi)))
    return out


products = st.sampled_from(sorted(quote.PRODUCTS))
furniture = st.sampled_from(sorted(quote.FURNITURE))
cases = products.flatmap(lambda p: st.tuples(st.just(p), given_sizes(p)))


def _known_gas_crash(product: str, g: dict[str, Any]) -> bool:
    """Finding 3 of the report: bbq_gas with the shelf at or above the closed height crashes."""
    return product == "bbq_gas" and g["shelf_height_cm"] >= g["closed_height_cm"]


def _proposal(product: str, g: dict[str, Any]) -> dict[str, Any]:
    """The proposal; a refusal in words (CoverError, a 400 for the shop) discards the case."""
    assume(not _known_gas_crash(product, g))
    try:
        return quote.proposal(product, g, PARAMS)
    except CoverError:
        assume(False)
        raise


def _pieces(product: str, g: dict[str, Any]) -> list[drawn.Piece]:
    shape, sizes, _ = quote._sizes(product, g, PARAMS)
    return drawn.build(shape, sizes, ROLL)


def _edges(pieces: list[drawn.Piece]) -> Counter[tuple[Any, Any]]:
    """Every edge with the number of faces on it; corners within 0.05 mm are one corner (a
    rounding grid alone splits 124.265 into 124.26 and 124.27)."""
    c: Counter[tuple[Any, Any]] = Counter()
    seen: list[tuple[float, ...]] = []

    def key(pt: Any) -> tuple[float, ...]:
        q = tuple(float(v) for v in pt)
        for s in seen:
            if max(abs(x - y) for x, y in zip(s, q, strict=True)) < 0.05:  # noqa: PLR2004
                return s
        q = tuple(round(v, 2) for v in q)
        seen.append(q)
        return q

    for p in drawn.conform(pieces):
        for f in p.faces:
            f = drawn._dedupe(f + f[:1])[:-1] if len(f) > 1 else f
            for a, b in zip(f, f[1:] + f[:1], strict=True):
                ka, kb = key(a), key(b)
                if ka != kb:
                    c[tuple(sorted((ka, kb)))] += 1
    return c


# ---- the cover is closed; its only open edge is the hem, all at one height ------------------


@SETTINGS
@given(case=cases)
def test_cover_is_closed_and_the_skirt_is_level(case: tuple[str, dict[str, Any]]) -> None:
    product, g = case
    assume(not _known_gas_crash(product, g))
    try:
        pieces = _pieces(product, g)
    except CoverError:
        return  # a refusal in words is allowed (checked separately)
    edges = _edges(pieces)
    open_ = [e for e, n in edges.items() if n == 1]
    lifted = [e for e in open_ if abs(e[0][2]) > 0.5 or abs(e[1][2]) > 0.5]
    assert not lifted, (product, g, lifted[:5])
    over = [e for e, n in edges.items() if n > 2]
    assert not over, (product, g, over[:5])


@SETTINGS
@given(case=cases)
def test_every_valid_size_gives_a_cover(case: tuple[str, dict[str, Any]]) -> None:
    """Every size the configurator offers (config/quote_products.json) makes a cover, or is
    refused in words (CoverError: the shop answers 400); never another exception (a 500)."""
    product, g = case
    try:
        _pieces(product, g)
    except CoverError:
        pass


# ---- sizes ---------------------------------------------------------------------------------


def _area(pieces: list[drawn.Piece]) -> float:
    total = 0.0
    for p in pieces:
        for f in p.faces:
            v = np.array(f, dtype=float)
            for k in range(1, len(v) - 1):
                total += 0.5 * float(np.linalg.norm(np.cross(v[k] - v[0], v[k + 1] - v[0])))
    return total


@SETTINGS
@given(L=st.floats(30, 500), D=st.floats(30, 500), H=st.floats(10, 200),
       roll=st.sampled_from([math.inf, 1400.0, 600.0]))  # fmt: skip
def test_box_area_is_top_plus_walls(L: float, D: float, H: float, roll: float) -> None:
    pieces = drawn.box({"length_cm": L, "depth_cm": D, "height_cm": H}, roll)
    want = (L * D + 2 * (L + D) * H) * 100
    assert math.isclose(_area(pieces), want, rel_tol=1e-9)


@SETTINGS
@given(L=st.floats(30, 500), D=st.floats(30, 500), H=st.floats(10, 200),
       roll=st.floats(300, 3000))  # fmt: skip
def test_box_top_strips_fit_the_roll(L: float, D: float, H: float, roll: float) -> None:
    for p in drawn.box({"length_cm": L, "depth_cm": D, "height_cm": H}, roll):
        if p.name.startswith("top"):
            poly = shapely.Polygon([(x, y) for x, y, _ in p.faces[0]])
            r = np.asarray(poly.minimum_rotated_rectangle.exterior.coords)
            assert min(np.linalg.norm(r[1] - r[0]), np.linalg.norm(r[2] - r[1])) <= roll + 1e-6


@SETTINGS
@given(product=furniture, data=st.data())
def test_proposal_pieces_fit_the_roll(product: str, data: Any) -> None:
    """Company rule (quote.py docstring): pieces no wider than the roll."""
    g = data.draw(given_sizes(product))
    p = _proposal(product, g)
    usable = float(PARAMS["roll.usable_width_mm"]) / 10
    for piece in p["pieces"]:
        assert min(piece["cut_width_cm"], piece["cut_height_cm"]) <= usable + 0.1, (g, piece)


@SETTINGS
@given(product=furniture, data=st.data())
def test_proposal_bigger_never_cheaper_in_fabric_area(product: str, data: Any) -> None:
    g = data.draw(given_sizes(product))
    # the plan sizes only: a higher front under the same back makes the slope shorter, and the
    # true surface may shrink (a wrong property, see the report); a deeper corner sofa has
    # shorter inner sides, so its cut pieces' rectangles may shrink too (found 10 Dec 2026)
    fields = [f for f, (_d, lo, _h) in quote.PRODUCTS[product]["fields"].items()
              if lo is not None and not quote.PRODUCTS[product]["requires"].get(f)
              and "height" not in f and (product, f) != ("corner_sofa", "depth_cm")]  # fmt: skip
    f = data.draw(st.sampled_from(fields))
    hi = quote.PRODUCTS[product]["fields"][f][2]
    bigger = {**g, f: min(hi, g[f] + data.draw(st.integers(1, 50)))}
    a, b = _proposal(product, g), _proposal(product, bigger)
    assert b["cover_area_m2"] >= a["cover_area_m2"] - 0.01, (f, g[f], bigger[f])
    assert b["fabric_m2"] >= a["fabric_m2"] - 0.01, (f, g[f], bigger[f])


@settings(max_examples=400, deadline=None)
@given(product=furniture, data=st.data())
def test_proposal_bigger_never_cheaper(product: str, data: Any) -> None:
    """A bigger cover of the same kind does not sell for less (owner, 10 Dec 2026, question #133,
    ADR-174: the fabric from the pieces' own area, not from a row layout). Plan sizes only: a
    higher front under the same back shortens the slope; a deeper corner sofa has shorter inner
    sides and so may have one vent less (one per full metre of every side)."""
    g = data.draw(given_sizes(product))
    fields = [f for f, (_d, lo, _h) in quote.PRODUCTS[product]["fields"].items()
              if lo is not None and not quote.PRODUCTS[product]["requires"].get(f)
              and "height" not in f and (product, f) != ("corner_sofa", "depth_cm")]  # fmt: skip
    f = data.draw(st.sampled_from(fields))
    hi = quote.PRODUCTS[product]["fields"][f][2]
    bigger = {**g, f: min(hi, g[f] + data.draw(st.integers(1, 50)))}
    a, b = _proposal(product, g), _proposal(product, bigger)
    assert b["price"]["sale_eur"] >= a["price"]["sale_eur"], (f, g, bigger, a["roll_m"],
                                                              b["roll_m"])  # fmt: skip


@SETTINGS
@given(case=cases)
def test_proposal_invariants(case: tuple[str, dict[str, Any]]) -> None:
    product, g = case
    p = _proposal(product, g)
    pr = p["price"]
    assert p["fabric_m2"] >= p["cover_area_m2"] - 0.01  # cut pieces cover the surface
    assert pr["sale_eur"] >= pr["sale_ex_vat_eur"] >= pr["cost_eur"] > 0
    shape, sizes, _ = quote._sizes(product, g, PARAMS)
    if g.get("vents", True):
        assert p["vents"] >= len(quote._sides(shape, sizes))  # at least one per side
    assert p["drawcord_m"] > 0 and p["hem_m"] > 0


# ---- round and free outlines ---------------------------------------------------------------


@st.composite
def star_outlines(draw: Any) -> list[list[float]]:
    n = draw(st.integers(5, 24))
    radii = draw(st.lists(st.floats(40, 200), min_size=n, max_size=n))
    return [[r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n)]
            for k, r in enumerate(radii)]  # fmt: skip


@SETTINGS
@given(outline=star_outlines(), h=st.floats(20, 120), roll=st.sampled_from([600.0, 1400.0]))
def test_outline_cover_is_closed_and_level(outline: list[list[float]], h: float, roll: float
                                           ) -> None:  # fmt: skip
    pieces = drawn.outline_cover({"outline_cm": outline, "height_cm": h}, roll)
    edges = _edges(pieces)
    lifted = [e for e, n in edges.items() if n == 1 and (abs(e[0][2]) > 0.5 or
                                                          abs(e[1][2]) > 0.5)]  # fmt: skip
    assert not lifted, lifted[:5]
    top = sum(shapely.Polygon([(x, y) for x, y, _ in p.faces[0]]).area
              for p in pieces if p.name.startswith("top"))  # fmt: skip
    assert math.isclose(top, shapely.Polygon(np.array(outline) * 10).area, rel_tol=1e-3)


@SETTINGS
@given(d=st.floats(40, 400), h=st.floats(20, 120), roll=st.floats(300, 1500),
       bands=st.integers(2, 6))  # fmt: skip
def test_round_cover_is_closed_and_level(d: float, h: float, roll: float, bands: int) -> None:
    pieces = drawn.round_cover({"diameter_cm": d, "height_cm": h, "band_pieces": bands}, roll)
    edges = _edges(pieces)
    lifted = [e for e, n in edges.items() if n == 1 and (abs(e[0][2]) > 0.5 or
                                                          abs(e[1][2]) > 0.5)]  # fmt: skip
    assert not lifted, lifted[:5]
    assert sum(p.name.startswith("band") for p in pieces) == bands


@pytest.mark.parametrize("product", sorted(quote.PRODUCTS))
def test_defaults_build(product: str) -> None:
    quote.proposal(product, {}, PARAMS)


# ---- plain reproductions of the shrunk counterexamples (see the report) ---------------------


def test_gas_grill_shelf_as_high_as_the_lid_is_refused_in_words() -> None:
    """Finding 3: in range for the shop, but a ValueError from trimesh (a 500), not a 400."""
    g = {"width_cm": 156, "depth_cm": 69, "closed_height_cm": 100, "shelf_height_cm": 100,
         "hood_width_cm": 88}  # fmt: skip
    try:
        quote.proposal("bbq_gas", g, PARAMS)
    except CoverError:
        pass


def test_round_top_exactly_one_roll_wide_is_counted_along_the_roll() -> None:
    """Finding 4: 2 x 145.0 cm strips + allowance = 148.000000000010 cm > 148 cm by float noise;
    the 293 cm long strip is then counted as 148 cm of roll."""
    a = quote.proposal("round_set", {"table_diameter_cm": 218, "table_height_cm": 40,
                                     "chairs": True}, PARAMS)  # fmt: skip
    b = quote.proposal("round_set", {"table_diameter_cm": 219, "table_height_cm": 40,
                                     "chairs": True}, PARAMS)  # fmt: skip
    assert b["roll_m"] >= a["roll_m"], (a["roll_m"], b["roll_m"])


def test_a_strip_seam_just_short_of_a_star_tip_leaves_no_sliver() -> None:
    """Hypothesis, 17 Dec 2026: a star whose tip ended 0.3 mm past a strip seam on a 60 cm
    roll; the tip's sliver was dropped from the top, so the band's top edges there had no mate.
    The seams now keep clear of the outline's corners (drawn._clear_cuts)."""
    outline = [
        [40.0, 0.0],
        [178.75945868141994, 61.368199679685176],
        [31.565620375855744, 24.568508507586714],
        [21.877926324897075, 33.48665913050114],
        [9.81941948563197, 38.776010637573215],
        [-10.322418184041533, 124.57306162583373],
        [-16.06781698611878, 36.630933066202296],
        [-27.091262865029634, 29.42895642692527],
        [-149.51053770510313, 80.91105681630252],
        [-39.45445213610889, 6.583783611229361],
        [-39.4544521361089, -6.583783611229351],
        [-124.00579892011498, -67.10858241822731],
        [-27.091262865029645, -29.428956426925264],
        [-16.06781698611876, -36.6309330662023],
        [-11.974005093488248, -144.50475148596712],
        [9.819419485631952, -38.77601063757322],
        [63.99293450032391, -97.94847795671586],
        [31.565620375855758, -24.568508507586696],
        [37.83268966802539, -12.98797876818735],
    ]
    inner = test_outline_cover_is_closed_and_level.hypothesis.inner_test  # type: ignore[attr-defined]
    inner(outline, 20.0, 600.0)
