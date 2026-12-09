"""Property-based roundtrip: the DXF the cutting table gets (export/dxf.py) read back by the cut
view (export/cutview.py) gives the same pieces, areas and openings.

Proposal (docs/reviews/2026-12-10/property-tests.md), not wired into the suite.
Run: uv run --with hypothesis pytest pbt_tests/test_pbt_dxf.py
"""

from __future__ import annotations

import math
from typing import Any

import shapely
from coverengine.export import cutview, dxf
from hypothesis import assume, given, settings
from hypothesis import strategies as st

SETTINGS = settings(max_examples=150, deadline=None)


@st.composite
def stars(draw: Any, cx: float, cy: float) -> list[tuple[float, float, float]]:
    n = draw(st.integers(3, 30))
    radii = draw(st.lists(st.floats(200, 900), min_size=n, max_size=n))
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n), 0.0)
            for k, r in enumerate(radii)]  # fmt: skip


@SETTINGS
@given(
    version=st.sampled_from(["R12", "R2000", "R2010"]),
    data=st.data(),
    count=st.integers(1, 5),
    hole=st.floats(20, 80),
)
def test_written_pieces_read_back(version: str, data: Any, count: int, hole: float) -> None:
    style = dxf.DxfStyle(version, "CUT", "PEN", 1, 3)
    w = dxf.SheetWriter(style)
    rings = [data.draw(stars(k * 2000.0, 0.0)) for k in range(count)]
    for k, r in enumerate(rings):  # the opening lies inside its piece (a relation: assume)
        poly = shapely.Polygon([(x, y) for x, y, _ in r])
        assume(poly.contains(shapely.Point(k * 2000.0, 0.0).buffer(hole + 1)))
    for k, r in enumerate(rings):
        w.cut_polyline(r)
        w.cut_circle((k * 2000.0, 0.0), hole)  # an opening (a vent) in the middle
        w.pen_text(f"P{k + 1}", (k * 2000.0 - 100, 150.0), 40.0)
    dr = cutview.read(w.to_bytes(), "CUT", "PEN", 0.5)
    pieces, loose = cutview.find_pieces(dr)
    assert not loose
    assert len(pieces) == count
    for pc, r in zip(pieces, rings, strict=True):
        want = shapely.Polygon([(x, y) for x, y, _ in r])
        assert math.isclose(pc.polygon.area, want.area, rel_tol=1e-6)
        assert len(pc.openings) == 1
        circle = dr.lines[pc.openings[0]].points
        # flattened with chords at most 0.5 mm off the arc: at most perimeter x 0.5 mm less
        got = shapely.Polygon(circle).area
        assert 0 <= math.pi * hole**2 - got <= 2 * math.pi * hole * 0.5 + 1e-6


@SETTINGS
@given(x=st.floats(-1e4, 1e4), y=st.floats(-1e4, 1e4), w=st.floats(1, 5000),
       h=st.floats(1, 5000), frac=st.floats(0.01, 0.49))  # fmt: skip
def test_rounded_rect_area(x: float, y: float, w: float, h: float, frac: float) -> None:
    r = frac * min(w, h)
    style = dxf.DxfStyle("R2010", "CUT", "PEN", 1, 3)
    sw = dxf.SheetWriter(style)
    sw.cut_polyline(dxf.rounded_rect_points(x, y, w, h, r))
    dr = cutview.read(sw.to_bytes(), "CUT", "PEN", 0.05)
    (pc,), _ = cutview.find_pieces(dr)
    want = w * h - (4 - math.pi) * r * r
    assert math.isclose(pc.polygon.area, want, rel_tol=1e-3, abs_tol=1.0)
