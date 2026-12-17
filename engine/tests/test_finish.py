from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely
from coverengine.export.cut import roll_length, write_export
from coverengine.finish.finish import Piece, finish, finished_set, place_vents, vent_count
from coverengine.params import Registry
from coverengine.params.registry import load_yaml_layer, presets_dir

FINISH = {
    "construction.method": "double_stitch",
    "stitching.allowance_mm": 15,
    "stitching.sides": "both",
    "welding.overlap_mm": 30,
    "welding.guide_line": True,
    "hem.type": "drawcord_channel",
    "hem.allowance_mm": 50,
    "hem.cord_exits": 2,
    "features.vent_width_mm": 250,
    "features.vent_height_mm": 220,
    "features.vent_above_hem_mm": 50,
    "features.vents_per_metre": 1,
    "features.vents_min": 1,
    "features.vent_seam_clearance_mm": 100,
    "features.vent_hood_bottom_width_mm": 270,
    "features.vent_hood_top_width_mm": 250,
    "features.vent_hood_over_opening_mm": 30,
    "features.vent_hood_strip_mm": 30,
    "features.vent_logo_diameter_mm": 50,
    "features.vent_logo_above_strip_mm": 20,
    "pen.label_height_mm": 15,
    "export.sheet_spacing_mm": 20,
    "roll.usable_width_mm": 1480,
}


def params(**overrides: Any) -> Any:
    return Registry.load().resolve(trial={**FINISH, **overrides})


def square(name: str, size: float, kinds: list[str], lap: list[bool]) -> dict[str, Any]:
    """A square panel; edges bottom, right, top, left (counter-clockwise)."""
    outline = [[0.0, 0.0], [size, 0.0], [size, size], [0.0, size]]
    edges = []
    for k, (kind, is_lap) in enumerate(zip(kinds, lap, strict=True)):
        e: dict[str, Any] = {"range": [k, (k + 1) % 4], "kind": kind, "length_2d_mm": size}
        if kind == "seam":
            e.update({"seam": f"{name}/x{k}", "mate": f"x{k}", "lap_side": name if is_lap else "x"})
        edges.append(e)
    return {
        "id": "P1",
        "name": name,
        "quantity": 1,
        "outline_mm": outline,
        "edges": edges,
        "pen": [],
    }


def doc(*panels: dict[str, Any]) -> dict[str, Any]:
    return {"model_id": "test", "parameter_hash": "0" * 64, "panels": list(panels)}


def cut_size(pieces: list[Piece], name: str) -> tuple[float, float, float, float]:
    c = next(p for p in pieces if p.name == name).cut
    return float(c[:, 0].min()), float(c[:, 1].min()), float(c[:, 0].max()), float(c[:, 1].max())


def test_stitched_square_grows_on_every_side() -> None:
    pieces, _ = finish(doc(square("top", 100, ["seam"] * 4, [True, False] * 2)), params())
    assert cut_size(pieces, "top") == pytest.approx((-15, -15, 115, 115), abs=0.01)
    c = next(p for p in pieces if p.name == "top").cut
    assert shapely.Polygon(c).area == pytest.approx(130 * 130, rel=1e-6)  # square corners


def test_welded_overlap_on_the_lap_side_only() -> None:
    d = doc(square("top", 100, ["seam"] * 4, [True, False, True, False]))
    pieces, _ = finish(d, params(**{"construction.method": "welded"}))
    # bottom and top lap over: 30 mm there, nothing on the right and left
    assert cut_size(pieces, "top") == pytest.approx((0, -30, 100, 130), abs=0.01)
    top = next(p for p in pieces if p.name == "top")
    assert len(top.pen_lines) >= 2 + 2  # stitch lines on the lap edges, weld guides on the others


def test_hem_allowance_with_fold_line() -> None:
    d = doc(square("skirt-front", 1000, ["hem", "seam", "seam", "seam"], [False] * 4))
    pieces, _ = finish(d, params(**{"features.vents_min": 0, "features.vents_per_metre": 0}))
    assert cut_size(pieces, "skirt-front") == pytest.approx((-15, -50, 1015, 1015), abs=0.01)
    fold = next(p for p in pieces if p.name == "skirt-front").pen_lines[0]
    assert np.allclose(fold[:, 1], 0.0)  # the fold line on the hem line


@pytest.mark.parametrize(("hem", "count"), [(900, 1), (1000, 1), (1999, 1), (2000, 2), (6300, 6)])
def test_vent_count(hem: float, count: int) -> None:
    assert vent_count(hem, params()) == count


def test_vents_spread_and_clear_of_seams() -> None:
    d = doc(square("skirt-front", 2000, ["hem", "seam", "seam", "seam"], [False] * 4))
    vents, warnings = place_vents(d["panels"], params())
    assert not warnings
    rects = vents["skirt-front"]
    assert len(rects) == 2
    xs = sorted(float(r[:, 0].mean()) for r in rects)
    assert xs == pytest.approx([500, 1500], abs=1.0)  # evenly along the hem
    for r in rects:
        assert r[:, 1].min() == pytest.approx(50.0)  # 5 cm above the hem
        assert np.ptp(r[:, 0]) == pytest.approx(250.0) and np.ptp(r[:, 1]) == pytest.approx(220.0)


def test_vents_on_an_inner_wall_by_the_switch(tmp_path: Path) -> None:
    """`features.vent_inner_walls`: on (the company default, owner 9 Oct 2026, QUESTIONS 71,
    ADR-110) the front (inner) walls of an L get vents too; off, none (the old reading of 7 Oct,
    ADR-093)."""
    import json

    from coverengine.finish.finish import inner_skirts

    # an L of upright walls, 0.4 m high: outer walls and the two inner walls at the corner
    ring = [(0, 0), (3000, 0), (3000, 1000), (1000, 1000), (1000, 3000), (0, 3000)]
    names = ["skirt-front", "skirt-right", "skirt-front-2", "skirt-right-2", "skirt-back",
             "skirt-left"]  # fmt: skip
    verts, faces, labels = [], [], []
    for i, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1], strict=True)):
        k = len(verts)
        verts += [(*a, 0), (*b, 0), (*b, 400), (*a, 400)]
        faces += [(k, k + 1, k + 2), (k, k + 2, k + 3)]
        labels += [i, i]
    np.savez(tmp_path / "panels.npz", vertices=np.array(verts, dtype=float),
             faces=np.array(faces), labels=np.array(labels))  # fmt: skip
    (tmp_path / "panels.json").write_text(json.dumps({"panels": [{"name": n} for n in names]}))
    inner = inner_skirts(tmp_path, params())
    assert inner == {"skirt-front-2", "skirt-right-2"}
    d = doc(square("skirt-front-2", 2000, ["hem", "seam", "seam", "seam"], [False] * 4))
    assert Registry.load().resolve()["features.vent_inner_walls"] is True  # the default
    vents, _ = place_vents(d["panels"], params(), inner)
    assert sorted(vents) == ["skirt-front-2"] and len(vents["skirt-front-2"]) == 2  # 1 per m
    vents, _ = place_vents(d["panels"], params(**{"features.vent_inner_walls": False}), inner)
    assert not vents


def test_a_low_skirt_gets_a_lower_vent_or_none() -> None:
    """Owner, 1 Oct 2026: same width, lower opening down to 10 cm; lower sides get none."""
    d = doc(square("skirt-front", 250, ["hem", "seam", "seam", "seam"], [False] * 4))
    d["panels"][0]["outline_mm"] = [[0, 0], [1200, 0], [1200, 250], [0, 250]]
    vents, warnings = place_vents(d["panels"], params())
    (rect,) = vents["skirt-front"]
    assert np.allclose(np.ptp(rect, axis=0), [250, 180])  # 25 - 5 - 1.5 cm, whole cm
    d["panels"][0]["outline_mm"] = [[0, 0], [1200, 0], [1200, 150], [0, 150]]
    vents, warnings = place_vents(d["panels"], params())
    assert not vents and any("lower than 16.5 cm" in w for w in warnings)


def test_roll_length_rows_across_the_roll() -> None:
    piece = Piece("P1", "a", 3, np.array([[0, 0], [700, 0], [700, 400], [0, 400.0]]), None)
    # 400 wide across the roll: three side by side (400 + 20 + 400 + 20 + 400 <= 1480)
    assert roll_length([piece], 1480, 20) == pytest.approx(700)


def test_export_files_are_deterministic(tmp_path: Path) -> None:
    d = doc(square("skirt-front", 1200, ["hem", "seam", "seam", "seam"], [False] * 4))
    d["panels"][0]["outline_mm"] = [[0, 0], [1200, 0], [1200, 400], [0, 400]]
    for out in ("a", "b"):
        (tmp_path / out).mkdir()
        pieces, warnings = finish(d, params())
        write_export(tmp_path / out, pieces, finished_set(d, pieces, warnings, params()), params())
    for f in ("cut.dxf", "cut.svg", "cutting-list.pdf"):
        assert (tmp_path / "a" / f).read_bytes() == (tmp_path / "b" / f).read_bytes(), f


def test_vents_one_per_full_metre_of_each_side() -> None:
    """Owner, 1 Oct 2026: each side separately, one per full metre, at least one."""
    from coverengine.finish.finish import per_side, side_of

    assert side_of("skirt-front-2") == "skirt-front" and side_of("skirt-left") == "skirt-left"
    sides = {"a": 2100, "b": 2900, "c": 3100, "d": 1400, "e": 340}
    assert per_side(sides, params()) == {"a": 2, "b": 2, "c": 3, "d": 1, "e": 1}


def test_the_number_on_the_drawing_always_wins_spread_by_length() -> None:
    """Owner, 5 Oct 2026: "4 Air Pocket" on the drawing beats one per metre. Rens, 8 Oct 2026
    (S22, D4): one on every side first, then the longest sides get more (ADR-099)."""
    from coverengine.finish.finish import per_side

    sides = {"back": 3000, "front": 3000, "left": 900, "right": 900}
    assert sum(per_side(sides, params()).values()) == 8
    four = per_side(sides, params(**{"features.vents_total": 4}))
    assert four == {"back": 1, "front": 1, "left": 1, "right": 1}
    six = per_side(sides, params(**{"features.vents_total": 6}))
    assert six == {"back": 2, "front": 2, "left": 1, "right": 1}
    assert sum(per_side(sides, params(**{"features.vents_total": 7})).values()) == 7


def test_a_short_side_still_gets_its_vent() -> None:
    """Owner, 1 Oct 2026: a short side (a 34 cm chair side) needs a vent too."""
    d = doc(square("skirt-left", 340, ["hem", "seam", "seam", "seam"], [False] * 4))
    d["panels"][0]["outline_mm"] = [[0, 0], [340, 0], [340, 400], [0, 400]]
    vents, warnings = place_vents(d["panels"], params())
    (rect,) = vents["skirt-left"]
    assert np.isclose(rect[:, 0].min(), 45) and np.isclose(rect[:, 0].max(), 295)  # centred
    d["panels"][0]["outline_mm"] = [[0, 0], [260, 0], [260, 400], [0, 400]]
    vents, warnings = place_vents(d["panels"], params())
    assert not vents and any("a vent needs 28 cm" in w for w in warnings)


def test_table_covers_get_a_middle_cord_line_and_every_hood_a_logo() -> None:
    """Owner, 1 Oct 2026: two drawcords on table covers; a logo on every air vent."""
    d = doc(square("skirt-front", 1200, ["hem", "seam", "seam", "seam"], [False] * 4))
    d["panels"][0]["outline_mm"] = [[0, 0], [1200, 0], [1200, 870], [0, 870]]
    pieces, _ = finish(d, params(**{"features.middle_cord": True}))
    side = next(p for p in pieces if p.name == "skirt-front")
    assert any("MIDDLE CORD 43.5 CM UP" in t for t, _, _ in side.pen_text)
    level = [ln for ln in side.pen_lines if len(ln) >= 2 and np.allclose(ln[:, 1], 435)]
    assert level  # halfway up, level
    hood = next(p for p in pieces if p.name == "vent-hood")
    assert any(t == "LOGO" for t, _, _ in hood.pen_text)


def wall(
    name: str, length: float, high: float, z0: float = 50.0, top: str = "seam", mate: str = "x"
) -> dict[str, Any]:
    """An upright skirt-like piece with its edges' heights (`z_mm`): bottom hem, right seam, top
    (`top`: seam to `mate`, or a free edge, kind hem), left seam."""
    p = square(name, length, ["hem", "seam", top, "seam"], [False] * 4)
    p["outline_mm"] = [[0.0, 0.0], [length, 0.0], [length, high], [0.0, high]]
    zs = [[z0, z0], [z0, z0 + high], [z0 + high, z0 + high], [z0, z0 + high]]
    for e, z in zip(p["edges"], zs, strict=True):
        e["z_mm"] = z
    if top == "seam":
        p["edges"][2]["mate"] = mate
    return p


def test_a_vent_on_a_too_short_piece_moves_to_a_roomy_one() -> None:
    """C27 (6 Oct 2026): a share of the drawing's vents fell on a 16 cm end piece and was lost;
    it goes to a piece with room instead, so the count is kept."""
    d = doc(wall("skirt-front-1", 160, 400), wall("skirt-front-2", 2000, 400))
    vents, warnings = place_vents(d["panels"], params(**{"features.vents_total": 2}))
    assert len(vents["skirt-front-2"]) == 2 and "skirt-front-1" not in vents
    assert any("a vent needs 28 cm" in w for w in warnings)


def test_a_too_short_piece_may_simply_go_without_a_vent() -> None:
    """Owner, 12 Oct 2026 (QUESTIONS 81): on a BBQ cover with side tables the 25 cm strip beside
    the front has no room for a vent; that side has one vent fewer and it is no warning."""
    d = doc(wall("skirt-front-1", 1000, 400), wall("skirt-front-2", 250, 400),
            wall("skirt-front-3", 1000, 400))  # fmt: skip
    warned = place_vents(d["panels"], params())
    accepted = place_vents(d["panels"], params(**{"features.vent_short_piece_ok": True}))
    assert any("a vent needs 28 cm" in w for w in warned[1])
    assert not accepted[1] and "skirt-front-2" not in accepted[0]
    assert {k: len(v) for k, v in accepted[0].items()} == {k: len(v) for k, v in warned[0].items()}
    bbq = load_yaml_layer(presets_dir() / "bbq.yaml")
    assert Registry.load().resolve(preset=bbq)["features.vent_short_piece_ok"] is True
    assert params()["features.vent_short_piece_ok"] is False


def test_vents_go_round_every_side_first_in_the_middle_of_each_piece() -> None:
    """Rens, 8 Oct 2026 (S18, D4, C1-C31): "the right number, but too many at the back": one on
    every side first, in the middle of the piece, a side not served yet before a second piece
    facing the same way; the drawing's number kept (ADR-099)."""
    from coverengine.finish.finish import Walls

    d = doc(wall("skirt-back", 3800, 800), wall("skirt-front-2", 2700, 370),
            wall("skirt-front-1", 1100, 800), wall("skirt-left", 1100, 800),
            wall("skirt-right", 1100, 800))  # fmt: skip
    walls = Walls(facing={"skirt-back": (0.0, 1.0), "skirt-front-2": (0.0, -1.0),
                          "skirt-front-1": (0.0, -1.0), "skirt-left": (-1.0, 0.0),
                          "skirt-right": (1.0, 0.0)})  # fmt: skip
    vents, _ = place_vents(d["panels"], params(**{"features.vents_total": 4}), walls)
    assert sorted(vents) == ["skirt-back", "skirt-front-2", "skirt-left", "skirt-right"]
    (back,) = vents["skirt-back"]
    assert back[:, 0].mean() == pytest.approx(1900.0)  # the middle of the piece
    vents, _ = place_vents(d["panels"], params(**{"features.vents_total": 6}), walls)
    assert len(vents["skirt-back"]) == 2 and len(vents["skirt-front-1"]) == 1
    bottoms = {round(float(r[:, 1].min())) for rs in vents.values() for r in rs}
    assert bottoms == {50}  # all at one height


def test_no_vent_hangs_from_a_free_top_edge() -> None:
    """C24 and S25 (Rens, 8 Oct 2026: "upside down"): an open top edge is a hem too; a vent
    goes only on the bottom hem, at the cover's lower end."""
    d = doc(wall("skirt-back", 2940, 900, top="hem"))
    vents, _ = place_vents(d["panels"], params(**{"features.vents_total": 2}))
    assert len(vents["skirt-back"]) == 2
    assert all(r[:, 1].max() < 450 for r in vents["skirt-back"])


def test_a_skirt_too_low_hands_its_vents_to_the_piece_above() -> None:
    """Rens, 8 Oct 2026 (Kota, Evora, Portofino daybed: "2 per side, 8 in total"): a box
    cover's 12 cm band has no room for a vent; the piece above it gets them, over the seam."""
    band = wall("skirt-right", 2100, 120, mate="top-2")
    side = wall("top-2", 2100, 700, z0=170.0)
    side["edges"][0].update({"kind": "seam", "mate": "skirt-right", "seam": "s", "lap_side": "x"})
    vents, warnings = place_vents(doc(band, side)["panels"], params())
    assert len(vents["top-2"]) == 2 and "skirt-right" not in vents
    assert not any("lower than" in w for w in warnings)
    vents, warnings = place_vents(
        doc(band, side)["panels"], params(**{"features.vent_above_low_skirt": False})
    )
    assert not vents and any("lower than 16.5 cm" in w for w in warnings)


def test_a_vent_by_hand_one_panel_up_over_the_low_wall() -> None:
    """Rens on D1/D2 (15 Oct 2026): "the side vents one panel up, on the sloping panels". The
    18 cm side wall had a vent shrunk to 11 cm by the rule (owner, 1 Oct: a low side gets a
    lower opening); named in `features.vent_positions`, the piece above gets a full vent over
    its seam with that wall. The rule alone keeps the lower opening (ADR-142)."""
    band = wall("skirt-left", 2200, 180, z0=0.0, mate="top-4")
    side = wall("top-4", 2200, 480, z0=180.0, top="hem")
    side["edges"][0].update({"kind": "seam", "mate": "skirt-left", "seam": "s", "lap_side": "x"})
    panels = doc(band, side)["panels"]
    vents, _ = place_vents(panels, params(**{"features.vents_total": 1}))
    (low,) = vents["skirt-left"]
    assert float(np.ptp(low[:, 1])) == pytest.approx(110.0)  # the rule: a lower opening
    vents, warnings = place_vents(panels, params(**{"features.vent_positions": "top-4@0.5"}))
    assert "skirt-left" not in vents and not warnings
    (up,) = vents["top-4"]
    assert float(np.ptp(up[:, 1])) == pytest.approx(220.0)  # full size
    assert float(up[:, 1].min()) == pytest.approx(50.0)  # 5 cm over the seam, not the free top
    assert float(up[:, 0].mean()) == pytest.approx(1100.0)


def test_a_vent_by_hand_at_a_height_off_the_fold() -> None:
    """Rens on L3 (15 Oct 2026): the vent onto the chamfer, above the 7.6 cm band, while band and
    chamfer are one piece. "piece@fraction@cm" sets the vent's bottom that far above the edge;
    without it the usual 5 cm; a negative or unreadable height is warned (ADR-144)."""
    d = doc(wall("top-2", 2200, 800))
    plain, _ = place_vents(d["panels"], params(**{"features.vent_positions": "top-2@0.5"}))
    assert float(plain["top-2"][0][:, 1].min()) == pytest.approx(50.0)
    by_hand = params(**{"features.vent_positions": "top-2@0.25@12.6"})
    vents, warnings = place_vents(d["panels"], by_hand)
    (rect,) = vents["top-2"]
    assert not warnings
    assert float(rect[:, 1].min()) == pytest.approx(126.0)  # 7.6 cm band + 5 cm
    assert float(np.ptp(rect[:, 1])) == pytest.approx(220.0)  # full size
    assert float(rect[:, 0].mean()) == pytest.approx(550.0)
    top = params(**{"features.vent_positions": "top-2@0.5@12.6", "features.vent_align": "top"})
    (rect,) = place_vents(d["panels"], top)[0]["top-2"]
    assert float(rect[:, 1].min()) == pytest.approx(126.0)  # the height by hand wins
    bad = params(**{"features.vent_positions": "top-2@0.5@-3, top-2@0.5@x"})
    vents, warnings = place_vents(d["panels"], bad)
    assert not vents and len(warnings) == 2


def test_inner_walls_on_request_and_positions_by_hand() -> None:
    """The front (inner) walls get vents by default as Rens marked (ADR-110); off, ADR-093's
    outer walls only; `features.vent_positions` places them where the rule cannot reach."""
    d = doc(wall("skirt-front-2", 2000, 400), wall("skirt-back", 3000, 800))
    inner = frozenset({"skirt-front-2"})
    vents, _ = place_vents(
        d["panels"],
        params(**{"features.vents_total": 2, "features.vent_inner_walls": False}),
        inner,
    )
    assert sorted(vents) == ["skirt-back"]
    vents, _ = place_vents(d["panels"], params(**{"features.vents_total": 2}), inner)
    assert sorted(vents) == ["skirt-back", "skirt-front-2"]
    by_hand = params(**{"features.vent_positions": "skirt-back@0.25, skirt-back@0.75, nope@1"})
    vents, warnings = place_vents(d["panels"], by_hand, inner)
    xs = sorted(float(r[:, 0].mean()) for r in vents["skirt-back"])
    assert xs == pytest.approx([750.0, 2250.0]) and "skirt-front-2" not in vents
    assert any("nope" in w for w in warnings)


def test_vents_at_the_top_of_the_skirt_on_request() -> None:
    """R1-R3 ("4 Air Pockets at Top"; QUESTIONS 66): `features.vent_align` top or middle."""
    d = doc(wall("skirt-front", 3000, 870))
    top = params(**{"features.vents_total": 1, "features.vent_align": "top"})
    ((rect,),) = place_vents(d["panels"], top)[0].values()
    assert rect[:, 1].max() == pytest.approx(870 - 50) and np.ptp(rect[:, 1]) == 220
    mid = params(**{"features.vents_total": 1, "features.vent_align": "middle"})
    ((rect,),) = place_vents(d["panels"], mid)[0].values()
    assert rect[:, 1].mean() == pytest.approx(435)


def test_vent_walls_face_out_of_the_cover(tmp_path: Path) -> None:
    """The way each piece faces, out of the cover, also on an L's inner walls (ADR-099)."""
    import json

    from coverengine.finish.finish import vent_walls

    ring = [(0, 0), (3000, 0), (3000, 1000), (1000, 1000), (1000, 3000), (0, 3000)]
    names = ["skirt-front", "skirt-right", "skirt-front-2", "skirt-right-2", "skirt-back",
             "skirt-left"]  # fmt: skip
    verts, faces, labels = [], [], []
    for i, (a, b) in enumerate(zip(ring, ring[1:] + ring[:1], strict=True)):
        k = len(verts)
        verts += [(*a, 0), (*b, 0), (*b, 400), (*a, 400)]
        faces += [(k, k + 1, k + 2), (k, k + 2, k + 3)]
        labels += [i, i]
    # the roof, so the footprint knows where the cover is
    k = len(verts)
    verts += [(x, y, 400) for x, y in ring]
    faces += [(k, k + 1, k + 2), (k, k + 2, k + 3), (k, k + 3, k + 4), (k, k + 4, k + 5)]
    labels += [6] * 4
    np.savez(tmp_path / "panels.npz", vertices=np.array(verts, dtype=float),
             faces=np.array(faces), labels=np.array(labels))  # fmt: skip
    (tmp_path / "panels.json").write_text(
        json.dumps({"panels": [{"name": n} for n in [*names, "top"]]})
    )
    walls = vent_walls(tmp_path, params())
    want = {"skirt-front": (0, -1), "skirt-right": (1, 0), "skirt-front-2": (0, 1),
            "skirt-right-2": (1, 0), "skirt-back": (0, 1), "skirt-left": (-1, 0)}  # fmt: skip
    for name, d in want.items():
        assert walls.facing[name] == pytest.approx(d, abs=1e-6), name
    assert {"skirt-front-2", "skirt-right-2"} <= walls.inner


def _corner_wall(tmp_path: Path, radius: float = 200.0) -> tuple[Any, Any]:
    """One skirt piece, 0.4 m high, round a rounded corner: 600 mm straight, a quarter circle,
    600 mm straight; its middle lies on the corner."""
    import json
    import math

    from coverengine.finish.finish import vent_walls

    arc = [(600 + radius * math.sin(a), radius - radius * math.cos(a))
           for a in np.linspace(0, math.pi / 2, 24)]  # fmt: skip
    path = [(0.0, 0.0), *arc, (600 + radius, radius + 600)]
    verts, faces = [], []
    for x, y in path:
        verts += [(x, y, 0.0), (x, y, 400.0)]
    for k in range(len(path) - 1):
        a = 2 * k
        faces += [(a, a + 2, a + 3), (a, a + 3, a + 1)]
    np.savez(tmp_path / "panels.npz", vertices=np.array(verts), faces=np.array(faces),
             labels=np.zeros(len(faces), dtype=int))  # fmt: skip
    (tmp_path / "panels.json").write_text(json.dumps({"panels": [{"name": "skirt-front"}]}))
    length = float(np.linalg.norm(np.diff(np.array(path), axis=0), axis=1).sum())
    d = doc(square("skirt-front", 400, ["hem", "seam", "seam", "seam"], [False] * 4))
    d["panels"][0]["outline_mm"] = [[0, 0], [length, 0], [length, 400], [0, 400]]
    return d, vent_walls(tmp_path, params())


def test_no_vent_on_a_rounded_corner(tmp_path: Path) -> None:
    """Rens, 9 Oct 2026 (Casto daybed): "geen vents op afgeronde hoeken". A vent whose middle
    falls on a rounded corner moves along its piece to a straight stretch (ADR-134); with
    `features.vent_on_corners` it stays in the middle."""
    import math

    from coverengine.finish.finish import bend_deg

    d, walls = _corner_wall(tmp_path)
    hem = walls.hems["skirt-front"][0]
    corner = (600.0, 600.0 + math.pi * 100)  # where the quarter circle lies along the wall
    assert Registry.load().resolve()["features.vent_on_corners"] is False  # the default
    one = {"features.vents_total": 1}
    vents, warnings = place_vents(d["panels"], params(**one), walls)
    (rect,) = vents["skirt-front"]
    at = float(np.asarray(rect)[:2, 0].mean())
    assert at + 125 < corner[0] or at - 125 > corner[1]  # the opening off the corner
    assert bend_deg(hem, at, 225) <= 25 and not warnings
    vents, _ = place_vents(d["panels"], params(**one, **{"features.vent_on_corners": True}), walls)
    (rect,) = vents["skirt-front"]
    middle = float(np.asarray(rect)[:2, 0].mean())
    assert corner[0] < middle < corner[1]  # on the corner, as before
    assert bend_deg(hem, middle, 225) > 25
    # a person's place is kept (Rens's circles on C27's rounded arm ends)
    by_hand = {**one, "features.vent_positions": "skirt-front@0.5"}
    vents, _ = place_vents(d["panels"], params(**by_hand), walls)
    assert corner[0] < float(np.asarray(vents["skirt-front"][0])[:2, 0].mean()) < corner[1]


def test_a_round_wall_keeps_its_vents() -> None:
    """A piece that is round all along (a round cover's strip) has no straight stretch: its
    vents stay where the rule put them."""
    import math

    from coverengine.finish.finish import bend_deg, has_straight

    circle = np.array([(500 * math.cos(a), 500 * math.sin(a)) for a in np.linspace(0, 2, 60)])
    assert not has_straight(circle, 225, 30)
    assert bend_deg(circle, 400, 225) == pytest.approx(math.degrees(450 / 500), abs=3)
    straight = np.array([(0.0, 0.0), (1000.0, 0.0)])
    assert bend_deg(straight, 500, 225) == pytest.approx(0, abs=1e-6)


def test_a_wiggly_straight_wall_is_no_rounded_corner() -> None:
    """ADR-155: a cover's bottom edge from a mesh wiggles a few mm left and right; adding up
    every small turn read 50-90 degrees on the Wadi sofa's straight sides and the Blocchi
    moon's gently curved back, so their vents were pushed off as if on a corner. The bend is
    the largest turn one way: the wiggle stays a few degrees, a real corner keeps its turn."""
    import math

    from coverengine.finish.finish import bend_deg, has_straight

    x = np.arange(0.0, 1501.0, 12.5)
    wiggly = np.stack([x, 4.0 * (np.arange(len(x)) % 2)], axis=1)  # 4 mm zig-zag
    assert bend_deg(wiggly, 750, 225) < 5
    assert has_straight(wiggly, 225, 25)
    # a quarter circle of 200 mm radius between two straights: still a corner of 90 degrees
    arc = [(600 + 200 * math.sin(a), 200 - 200 * math.cos(a))
           for a in np.linspace(0, math.pi / 2, 24)]  # fmt: skip
    corner = np.array([(0.0, 0.0), *arc, (800.0, 800.0)])
    assert bend_deg(corner, 600 + math.pi * 50, 225) == pytest.approx(90, abs=1)
    # a bump: up 31 degrees, then down 31: 62 degrees between its two directions
    s = np.array([(0, 0), (200, 0), (300, 60), (400, 60), (500, 0), (700, 0)], dtype=float)
    assert bend_deg(s, 350, 300) == pytest.approx(2 * math.degrees(math.atan2(60, 100)), abs=1)


def test_a_cover_in_two_halves_knows_which_way_its_piece_runs(tmp_path: Path) -> None:
    """ADR-155 (S37, the Fiora daybed): a piece whose bottom edge meets the same piece at both
    ends could not tell which end its flat bottom edge starts at, so a vent had to stand on
    a straight stretch both ways round and found none. The piece flattened again tells."""
    import json
    import math

    from coverengine.finish.finish import Walls, vent_walls

    # 3D: 400 mm straight, a quarter circle of 200 mm, 1286 mm straight: 2000 mm in all
    arc = [(400 + 200 * math.sin(a), 200 - 200 * math.cos(a))
           for a in np.linspace(0, math.pi / 2, 24)]  # fmt: skip
    path = np.array([(0.0, 0.0), *arc, (600.0, 1486.0)])
    panel = wall("skirt-front", 2000, 400)
    panel["edges"][1]["mate"] = panel["edges"][3]["mate"] = "skirt-back"
    vents = {}
    for flipped in (False, True):
        ends = (np.array([2000.0, 0.0]), np.array([0.0, 0.0]))
        walls = Walls(hems={"skirt-front": (path, "skirt-back", "skirt-back")},
                      flat_ends={"skirt-front": ends[::-1] if not flipped else ends})  # fmt: skip
        got, warnings = place_vents([panel], params(**{"features.vents_total": 2}), walls)
        assert not warnings
        vents[flipped] = sorted(round(float(r[:2, 0].mean())) for r in got["skirt-front"])
    # the corner lies 400-714 mm from the 3D start: the vent at flat 500 is on it when the flat
    # edge starts there and moves off; at 1500 when it starts at the other end; the other
    # vent keeps its middle
    assert vents[False][1] == 1500 and vents[False][0] != 500
    assert vents[True][0] == 500 and vents[True][1] != 1500
    plain = Walls(hems={"skirt-front": (path, "skirt-back", "skirt-back")})
    unknown, _ = place_vents([panel], params(**{"features.vents_total": 2}), plain)
    assert sorted(round(float(r[:2, 0].mean())) for r in unknown["skirt-front"]) != vents[False]

    # from the 3D cover: two walls closing a ring, both ends of each on the other
    ring = [(0.0, 0.0), (2000.0, 0.0), (2000.0, 1000.0), (0.0, 1000.0)]
    verts, faces, labels = [], [], []
    for x, y in ring + ring[:1]:
        verts += [(x, y, 0.0), (x, y, 400.0)]
    for k in range(4):
        a = 2 * k
        faces += [(a, a + 2, a + 3), (a, a + 3, a + 1)]
        labels += [0, 0] if k < 2 else [1, 1]  # noqa: PLR2004
    verts[8:10] = verts[0:2]  # the ring closes on the same vertices
    np.savez(tmp_path / "panels.npz", vertices=np.array(verts[:8]), faces=np.array(faces) % 8,
             labels=np.array(labels))  # fmt: skip
    (tmp_path / "panels.json").write_text(
        json.dumps({"panels": [{"name": "skirt-front"}, {"name": "skirt-back"}]})
    )
    walls = vent_walls(tmp_path, params())
    _, a, b = walls.hems["skirt-front"]
    assert a == b == "skirt-back"
    start, end = walls.flat_ends["skirt-front"]
    assert float(np.linalg.norm(start - end)) == pytest.approx(3000.0, abs=5)  # flat and straight


def _ring(*pieces: tuple[str, float]) -> list[dict[str, Any]]:
    """Upright pieces joined in a ring, in order, each to the next by a vertical seam."""
    panels = [wall(n, length, 400) for n, length in pieces]
    names = [n for n, _ in pieces]
    for i, p in enumerate(panels):
        p["edges"][1].update(mate=names[(i + 1) % len(names)], seam=f"s{i}")
        p["edges"][3].update(mate=names[i - 1], seam=f"s{i - 1}")
    return panels


def test_a_side_never_chains_round_an_angled_cover() -> None:
    """ADR-155, the Vento angled hocker (Codex, 3 Nov 2026: "the back loses its vent"): pieces
    that join and face within 45 degrees of the next were one side, piece by piece round its
    angled corners, so its right and its back (115 degrees apart) were one side with one vent.
    A side now never spans more than twice the angle: right, back, left and front each keep
    theirs. The four sides by name (`quadrant`) tell the grade's vent notes."""
    from coverengine.finish.finish import Walls, _facing_sides, quadrant

    panels = _ring(("skirt-front", 1125), ("skirt-right-1", 664), ("skirt-right-2", 333),
                   ("skirt-back-1", 383), ("skirt-back-2", 428), ("skirt-left", 571))  # fmt: skip
    walls = Walls(facing={"skirt-front": (-0.28, -0.96), "skirt-right-1": (1.0, -0.02),
                          "skirt-right-2": (0.83, 0.56), "skirt-back-1": (0.28, 0.96),
                          "skirt-back-2": (-0.43, 0.9), "skirt-left": (-0.96, 0.28)})  # fmt: skip
    vents, warnings = place_vents(panels, params(), walls)
    assert not warnings
    assert {k: len(v) for k, v in vents.items()} == {
        "skirt-front": 1, "skirt-right-1": 1, "skirt-back-2": 1, "skirt-left": 1}  # fmt: skip
    # pieces facing alike still make one side, the most alike first
    sides = _facing_sides(sorted(walls.facing), panels, walls.facing, 0.7071)
    want = [["skirt-back-1", "skirt-right-1", "skirt-right-2"], ["skirt-back-2"],
            ["skirt-front"], ["skirt-left"]]  # fmt: skip
    assert sorted(map(sorted, sides)) == want
    # a piece the cut did not name by a side (a drawing cover's skirt-3) by the way it faces
    assert quadrant("skirt-3", {"skirt-3": (0.73, 0.69)}) == "right"
    assert quadrant("skirt-3", {"skirt-3": (0.21, 0.98)}) == "back"
    assert quadrant("skirt-right-2", {"skirt-right-2": (0.21, 0.98)}) == "right"  # its name


def test_a_short_end_piece_beside_a_vent_is_a_note_not_a_fault(tmp_path: Path) -> None:
    """ADR-155 (owner, 3 Nov 2026: the false "pieces" alarm on 14 covers): the Casto high back's
    27 cm pieces at the ends of its back have no room for a vent, while skirt-back-2 between
    them has one: a note in the grade, not a reason. A side with no vent at all, and a vent on
    a rounded corner (ADR-134), stay reasons."""
    import json

    from coverengine.catalogue import grade
    from coverengine.finish.finish import vent_warnings_split

    panels = _ring(("skirt-front", 1500), ("skirt-right", 700), ("skirt-back-1", 270),
                   ("skirt-back-2", 1000), ("skirt-back-3", 270), ("skirt-left", 700))  # fmt: skip
    short = [f"no room for an air vent on skirt-back-{k}: 27 cm of hem, a vent needs 28 cm"
             for k in (3, 1)]  # fmt: skip
    corner = "air vent 1 on skirt-front stands on a rounded corner: no free straight stretch"
    all_sides = {"skirt-front", "skirt-right", "skirt-back-2", "skirt-left"}
    assert vent_warnings_split(short, panels, all_sides, {}) == ([], short)
    no_back = all_sides - {"skirt-back-2"}
    assert vent_warnings_split(short, panels, no_back, {}) == (short, [])
    assert vent_warnings_split([*short, corner], panels, all_sides, {}) == ([corner], short)

    for p in panels:
        p.update(stretch={"quantile_pct": 1.0}, fits_roll=True)
    pattern = {"panels": panels, "parameters": {"fabric": {"max_allowed_stretch_pct": 5},
               "seams": {"max_wiggle_mm": 3}, "tolerance": {"cover_mm": 5}}}  # fmt: skip
    pieces = [{"name": n, "openings_mm": [[[0, 0]]] if n in all_sides else []}
              for n in (p["name"] for p in panels)]  # fmt: skip
    for name, body in (("model.json", {}), ("hull.json", {}), ("panels.json", {"panels": []}),
                       ("pattern.json", pattern),
                       ("finished.json", {"warnings": short, "pieces": pieces})):  # fmt: skip
        (tmp_path / name).write_text(json.dumps(body))
    g = grade(tmp_path)
    assert g["grade"] == "ready" and g["vent_notes"] == short and not g["reasons"]
    pieces[1]["openings_mm"] = []  # skirt-right
    (tmp_path / "finished.json").write_text(
        json.dumps({"warnings": [*short, corner], "pieces": pieces})
    )
    g = grade(tmp_path)
    assert g["grade"] == "check" and g["reasons"] == ["1 air vent(s) do not fit"]


def test_the_logo_on_the_cover_is_the_frame_the_hood_carries_in_the_cutting_file() -> None:
    """ADR-146 (owner, 16 Oct 2026: "see the logo on the 3d model so we can check before we
    accept"): one frame, drawn on the hood's PEN layer and placed on the cover where the sewn
    hood hangs: centred on the opening, as far under the hood's stitch line (the ring a seam
    allowance above the opening) as on the hood piece. Without the logo there is none."""
    from coverengine.finish.finish import hood_size, logo_frame, logo_on_cover

    d = doc(square("skirt-front", 1200, ["hem", "seam", "seam", "seam"], [False] * 4))
    d["panels"][0]["outline_mm"] = [[0, 0], [1200, 0], [1200, 870], [0, 870]]
    p = params()
    pieces, _ = finish(d, p)
    side = next(pc for pc in pieces if pc.name == "skirt-front")
    hood = next(pc for pc in pieces if pc.name == "vent-hood")
    assert hood.logo is not None
    assert any(len(ln) > 5 and np.allclose(ln.mean(axis=0), hood.logo[:4].mean(axis=0), atol=1)
               for ln in hood.pen_lines)  # the round logo, in pen (ADR-190)  # fmt: skip
    (rect,) = side.openings
    (on_cover,) = side.logos
    a = float(p["stitching.allowance_mm"])
    _, hh = hood_size(p)
    # the hood's x runs along the opening; centred on it
    assert on_cover[:4].mean(axis=0)[0] == pytest.approx(rect[:, 0].mean())
    # the hood's sides sewn down the ring: its length shares out over the ring's height
    seam_y = rect[:, 1].max() + a
    ring = np.ptp(rect[:, 1]) + 2 * a
    # (the sewn hood: from its top stitch line, an allowance under the cut's top, to its folded
    # open edge, an allowance over the cut's bottom; ADR-186)
    assert seam_y - on_cover[:, 1] == pytest.approx(
        ((hh - a) - hood.logo[:, 1]) * ring / (hh - 2 * a)
    )
    # in the hood's lower half, just above its strip at the open lower edge (ADR-190), which
    # reaches the ring's bottom a seam allowance under the opening
    assert rect[:, 1].min() - a < on_cover[:, 1].min() < on_cover[:, 1].max() < rect[:, 1].mean()
    assert np.ptp(on_cover[:, 0]) == pytest.approx(float(p["features.vent_logo_diameter_mm"]))
    fin = finished_set(d, pieces, [], p)
    by = {pc["name"]: pc for pc in fin["pieces"]}
    assert fin["format_version"] >= 2
    assert by["vent-hood"]["logo_mm"] == [[round(x, 2), round(y, 2)] for x, y in hood.logo]
    assert len(by["skirt-front"]["logos_mm"]) == len(by["skirt-front"]["openings_mm"])
    off = params(**{"features.vent_logo": False})
    assert logo_frame(off) is None and logo_on_cover(rect, off) is None
    pieces, _ = finish(d, off)
    assert not next(pc for pc in pieces if pc.name == "skirt-front").logos


def test_the_vent_logo_is_round_just_above_the_fold_of_the_insert() -> None:
    """Rick, 17 Dec 2026 (ADR-190): "5 cm doorsnede logo, 2 cm vanaf bovenkant omslag waar
    plastic band in zit, horizontaal gezien gecentreerd in het midden van de airvent". The logo
    is round, 5 cm across, centred across the hood, its lowest point 2 cm above the top of the
    strip the plastic insert sits in (the hood's y runs up from its open lower edge, ADR-146); the
    pen draws the circle, LOGO centred in it; the hood says which edge is sewn on (TOP, an UP
    arrow, the stitch lines open at the bottom) and its name keeps out of the logo's way. The
    audit fails the old place by the top edge, and a logo that is not round."""
    from coverengine.audit import logo_on_long_bottom_side
    from coverengine.export.strokefont import text_width
    from coverengine.finish.finish import LOGO_STEPS, hood_size

    d = doc(square("skirt-front", 1200, ["hem", "seam", "seam", "seam"], [False] * 4))
    d["panels"][0]["outline_mm"] = [[0, 0], [1200, 0], [1200, 870], [0, 870]]
    p = params()
    pieces, _ = finish(d, p)
    hood = next(pc for pc in pieces if pc.name == "vent-hood")
    hw, hh = hood_size(p)
    frame = hood.logo
    assert frame is not None
    strip = float(p["features.vent_hood_strip_mm"])
    a = float(p["stitching.allowance_mm"])
    # 2 cm above the sewn strip's top, which lies the allowance up the cut (ADR-186), centred
    assert frame[:, 1].min() == pytest.approx(a + strip + 20)
    assert frame[:4].mean(axis=0) == pytest.approx([hw / 2, a + strip + 20 + 25])
    assert np.ptp(frame, axis=0) == pytest.approx([50, 50])
    circle = next(ln for ln in hood.pen_lines if len(ln) == LOGO_STEPS + 1)
    radii = np.linalg.norm(circle - frame[:4].mean(axis=0), axis=1)
    assert radii == pytest.approx([25] * len(radii))
    texts = {t: (at, h) for t, at, h in hood.pen_text}
    at, h = texts["LOGO"]
    assert at + [text_width("LOGO", h) / 2, h / 2] == pytest.approx(frame[:4].mean(axis=0))
    assert "TOP: SEW TO COVER" in texts and "OPEN EDGE, INSERT" in texts
    assert texts["TOP: SEW TO COVER"][0][1] > hh / 2 > texts["OPEN EDGE, INSERT"][0][1]
    name = next(t for t in texts if t.endswith("VENT-HOOD"))
    assert texts[name][0][1] > frame[:, 1].max()  # the name is above the logo, not over it
    up = [ln for ln in hood.pen_lines if len(ln) == 2 and ln[0][0] == ln[1][0] == hw / 2]
    assert up and up[0][1][1] > up[0][0][1]  # the UP arrow points to the sewn top
    fin = finished_set(d, pieces, [], p)
    entry = next(pc for pc in fin["pieces"] if pc["name"] == "vent-hood")
    ok, why = logo_on_long_bottom_side(entry)
    assert ok, why
    old = dict(entry, logo_mm=[[80, 240], [200, 240], [200, 280], [80, 280], [80, 240]])
    ok, why = logo_on_long_bottom_side(old)
    assert not ok and "upper half" in why
    on_end = dict(entry, logo_mm=[[120, 20], [160, 20], [160, 140], [120, 140], [120, 20]])
    ok, why = logo_on_long_bottom_side(on_end)
    assert not ok and "not round" in why
    outside = dict(entry, logo_mm=[[80, -20], [200, -20], [200, 20], [80, 20], [80, -20]])
    ok, why = logo_on_long_bottom_side(outside)
    assert not ok and "not inside" in why
    # malformed data fails, never crashes or passes (Codex's review)
    for bad in ([1], [[80, 35], [200, 35]], [[80, 35], [200, 35], [200, 35], [80, 35]],
                [[float("nan"), 35]] * 5):  # fmt: skip
        ok, _ = logo_on_long_bottom_side(dict(entry, logo_mm=bad))
        assert not ok, bad
    ok, _ = logo_on_long_bottom_side({k: v for k, v in entry.items() if k != "cut_mm"})
    assert not ok


def _sewn(cut: Any, a: float) -> Any:
    """The sewn piece inside a cut outline: the outline moved the allowance inward, mitred."""
    return shapely.Polygon(cut).buffer(-a, join_style="mitre")


def _trapezoid(bottom: float, top: float, height: float, strip: float, a: float) -> Any:
    """The sewn hood as the T1 drawing draws it, placed the allowance inside its cut."""
    width = max(bottom, top)
    lo, hi = (width - bottom) / 2, (width - top) / 2
    pts = np.array([[lo, 0], [width - lo, 0], [width - lo, strip], [width - hi, height],
                    [hi, height], [lo, strip]], dtype=float) + a  # fmt: skip
    return shapely.Polygon(pts)


def test_the_vent_hood_is_tapered_as_on_the_t1_drawing() -> None:
    """Rens/Kevin via the owner, 11 Dec 2026: "de vents lijken nog niet tapered te zijn op de
    cut patterns" (ADR-185). Wahab's T1 drawing (2 Dec 2026, page 5, P7 VENT): a 270 x 30 mm
    straight strip at the open lower edge with LOGO in it, then the sides taper over 220 mm to
    a 250 mm top edge; 250 mm high in all, symmetric. Those are SEWN sizes (ADR-186): Wahab's
    BOM (15 Dec 2026) cuts the hood 33 x 31 cm and the membrane ("Varca") 31 x 28 cm with the
    workshop's 3 cm seam allowance. The stitch line runs a seam allowance inside the top and both
    sides (the sewn outline), open at the bottom; the strip's top edge is a pen line across; the
    round logo lies 2 cm above it, centred (ADR-190)."""
    from coverengine.audit import logo_on_long_bottom_side
    from coverengine.finish.finish import hood_dims, hood_outline, hood_size

    d = doc(square("skirt-front", 1200, ["hem", "seam", "seam", "seam"], [False] * 4))
    d["panels"][0]["outline_mm"] = [[0, 0], [1200, 0], [1200, 870], [0, 870]]
    p = params(**{"stitching.allowance_mm": 30})  # the workshop's (ADR-186)
    a = 30.0
    assert hood_dims(p) == (270, 250, 250, 30)
    assert hood_size(p) == (330, 310)  # the BOM's "Air Vents" 33 x 31 cm
    pieces, _ = finish(d, p)
    hood = next(pc for pc in pieces if pc.name == "vent-hood")
    assert hood_outline(p) == pytest.approx(hood.cut)
    assert len(hood.cut) == 6
    assert hood.cut[0] == pytest.approx([0, 0]) and hood.cut[1] == pytest.approx([330, 0])
    assert np.ptp(hood.cut, axis=0) == pytest.approx([330, 310])
    poly = shapely.Polygon(hood.cut)
    assert poly.is_valid and poly.exterior.is_ccw
    # the sewn hood inside it is the drawing's trapezoid
    sewn = _trapezoid(270, 250, 250, 30, a)
    assert sewn.area == pytest.approx(270 * 30 + (270 + 250) / 2 * 220)
    assert _sewn(hood.cut, a).symmetric_difference(sewn).area < 1.0
    membrane = next(pc for pc in pieces if pc.name == "vent-membrane")
    assert np.ptp(membrane.cut, axis=0) == pytest.approx([310, 280])  # the BOM's Varca 31 x 28
    stitch = hood.pen_lines[0]
    assert stitch[0] == pytest.approx([a, 0]) and stitch[-1] == pytest.approx([330 - a, 0])
    assert stitch[:, 1].max() == pytest.approx(310 - a)
    # every point of the stitch line (but its open ends) a seam allowance inside the outline
    inner = [poly.exterior.distance(shapely.Point(q)) for q in stitch[1:-1]]
    assert inner == pytest.approx([a] * len(inner), abs=0.01)
    y = a + 30
    strip_line = [ln for ln in hood.pen_lines if len(ln) == 2 and ln[0][1] == ln[1][1] == y]
    assert strip_line and strip_line[0] == pytest.approx(np.array([[0, y], [330, y]]))
    frame = hood.logo
    assert frame is not None
    assert frame[:, 1].min() == pytest.approx(y + 20) and frame[:, 1].max() < 310 - a
    assert frame[:, 0].min() > a and frame[:, 0].max() < 330 - a
    assert frame[:4].mean(axis=0) == pytest.approx([165, y + 20 + 25])
    fin = finished_set(d, pieces, [], p)
    entry = next(pc for pc in fin["pieces"] if pc["name"] == "vent-hood")
    ok, why = logo_on_long_bottom_side(entry)
    assert ok, why


def test_the_hood_follows_its_parameters_and_a_low_vent() -> None:
    """ADR-185: the hood's widths, strip and height are parameters; its height is the opening's
    plus `features.vent_hood_over_opening_mm`, so a cover with low vents (down to
    `features.vent_min_height_mm`) gets a shorter taper with the same widths and logo strip, the
    logo still inside the hood. An opening lowered on one low piece keeps the
    cover's hood (owner, 1 Oct 2026: same insert, hood and membrane), its logo inside the ring."""
    from coverengine.finish.finish import hood_dims, logo_frame, logo_on_cover

    p = params(**{"features.vent_hood_bottom_width_mm": 300,
                  "features.vent_hood_top_width_mm": 240, "features.vent_hood_strip_mm": 40,
                  "features.vent_hood_over_opening_mm": 50})  # fmt: skip
    pieces, _ = finish(doc(square("skirt-front", 1200, ["hem", "seam", "seam", "seam"],
                                  [False] * 4)), p)  # fmt: skip
    hood = next(pc for pc in pieces if pc.name == "vent-hood")
    a = float(p["stitching.allowance_mm"])
    assert np.ptp(hood.cut, axis=0) == pytest.approx([300 + 2 * a, 270 + 2 * a])
    assert _sewn(hood.cut, a).symmetric_difference(_trapezoid(300, 240, 270, 40, a)).area < 1.0
    low_h = float(params()["features.vent_min_height_mm"])
    low = params(**{"features.vent_height_mm": low_h})
    bottom, top, height, strip = hood_dims(low)
    assert (bottom, top, strip) == (270, 250, 30) and height == low_h + 30
    frame = logo_frame(low)
    a = float(low["stitching.allowance_mm"])
    assert frame is not None and frame[:, 1].min() == pytest.approx(a + strip + 20)
    assert frame[:, 1].max() < height + a
    pieces, warnings = finish(doc(square("skirt-front", 1200, ["hem", "seam", "seam", "seam"],
                                         [False] * 4)), low)  # fmt: skip
    hood = next(pc for pc in pieces if pc.name == "vent-hood")
    a = float(low["stitching.allowance_mm"])
    assert shapely.Polygon(hood.cut).is_valid and np.ptp(hood.cut[:, 1]) == height + 2 * a
    # a piece too low for the full opening: a lower opening, the same hood, the logo in its ring
    d = doc(square("skirt-front", 1200, ["hem", "seam", "seam", "seam"], [False] * 4))
    d["panels"][0]["outline_mm"] = [[0, 0], [1200, 0], [1200, 240], [0, 240]]
    p = params()
    pieces, warnings = finish(d, p)
    side = next(pc for pc in pieces if pc.name == "skirt-front")
    (rect,) = side.openings
    assert np.ptp(rect[:, 1]) < float(p["features.vent_height_mm"])
    hood = next(pc for pc in pieces if pc.name == "vent-hood")
    a = float(p["stitching.allowance_mm"])
    assert np.ptp(hood.cut[:, 1]) == 250 + 2 * a
    on_cover = logo_on_cover(rect, p)
    assert on_cover is not None
    assert rect[:, 1].min() - a <= on_cover[:, 1].min() < on_cover[:, 1].max() < rect[:, 1].mean()


def test_the_audit_fails_a_rectangular_hood_until_exported_again(tmp_path: Path) -> None:
    """ADR-185 (ADR-055: the remark becomes a check over every cover): finished.json's hood is
    the tapered outline for the cover's parameters; an export before it (280 x 315 rectangle)
    fails "vent hood"."""
    import json

    from coverengine.audit import hood_checks

    d = doc(square("skirt-front", 1200, ["hem", "seam", "seam", "seam"], [False] * 4))
    p = params()
    pieces, _ = finish(d, p)
    fin = finished_set(d, pieces, [], p)
    (tmp_path / "finished.json").write_text(json.dumps(fin))
    (check,) = hood_checks(tmp_path, p)
    assert check["ok"] and "tapered" in check["detail"], check
    for pc in fin["pieces"]:
        if pc["name"] == "vent-hood":
            pc["cut_mm"] = [[0, 0], [280, 0], [280, 315], [0, 315]]
    (tmp_path / "finished.json").write_text(json.dumps(fin))
    (check,) = hood_checks(tmp_path, p)
    assert not check["ok"] and "export again" in check["detail"]
