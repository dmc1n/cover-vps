"""The sewn-in label's mark on the cut pieces (Rens via Rick, 11 Dec 2026: "labels die
ingestikt moeten worden moeten aangegeven worden op de cut pieces, wij zouden die altijd vanaf
vooraf gezien in de rechterhoek plaatsen 5cm van de grond"; ADR-184): a rectangle the label's
size with LABEL in it, on the PEN layer, on the piece at the cover's front, at its right end as
seen from the front, its bottom 5 cm above the hem line, clear of the vents."""

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely
from coverengine.audit import label_checks, label_in_place
from coverengine.finish.finish import Piece, finish, finished_set, vent_walls
from test_finish import doc, wall
from test_finish import params as finish_params

W, H, ABOVE, INSET = 50.0, 25.0, 50.0, 50.0  # ADR-184's place, held here (ADR-190 moved it)
ADR_184 = {
    "features.sew_label_side": "front",
    "features.sew_label_width_mm": W,
    "features.sew_label_height_mm": H,
    "features.sew_label_above_hem_mm": ABOVE,
    "features.sew_label_from_corner_mm": INSET,
    "features.sew_manual": False,
}


def params(**overrides: Any) -> Any:
    """ADR-184's front label (its tests below); `back()` the company default since ADR-190."""
    return finish_params(**{**ADR_184, **overrides})


def _box(
    tmp_path: Path,
    length: float = 2000.0,
    depth: float = 1000.0,
    ring: list[tuple[float, float]] | None = None,
    names: list[str] | None = None,
) -> Path:
    """Upright walls 0.4 m high round a box, corners shared, and the roof: the front at y = 0
    (the engine's front is -y), the right end at x = length."""
    ring = ring or [(0.0, 0.0), (length, 0.0), (length, depth), (0.0, depth)]
    names = names or ["skirt-front", "skirt-right", "skirt-back", "skirt-left"]
    k = len(ring)
    verts = [p for x, y in ring for p in ((x, y, 0.0), (x, y, 400.0))]
    faces, labels = [], []
    for i in range(k):
        j = (i + 1) % k
        faces += [(2 * i, 2 * j, 2 * j + 1), (2 * i, 2 * j + 1, 2 * i + 1)]
        labels += [i, i]
    faces += [(1, 2 * i + 1, 2 * i + 3) for i in range(1, k - 1)]
    labels += [k] * (k - 2)
    np.savez(tmp_path / "panels.npz", vertices=np.array(verts), faces=np.array(faces),
             labels=np.array(labels))  # fmt: skip
    (tmp_path / "panels.json").write_text(
        json.dumps({"panels": [{"name": n} for n in [*names, "top"]]})
    )
    return tmp_path


def _front(length: float, right: str = "skirt-right", left: str = "skirt-left") -> dict[str, Any]:
    """The front piece flat: hem along y = 0, its edge at the run's end to `right`."""
    p = wall("skirt-front", length, 400)
    p["edges"][1]["mate"], p["edges"][3]["mate"] = right, left
    return p


def _label(pieces: list[Piece]) -> tuple[Piece, np.ndarray]:
    (pc,) = [p for p in pieces if p.sew_label]
    return pc, np.asarray(pc.sew_label["rect"])  # type: ignore[index]


def test_the_label_goes_on_the_front_at_its_right_end_seen_from_the_front(tmp_path: Path) -> None:
    walls = vent_walls(_box(tmp_path), params())
    assert walls.label is not None and walls.label.piece == "skirt-front"
    assert walls.label.rule == "seam"
    right_end = walls.label.path[0] if walls.label.at == 0 else walls.label.path[-1]
    assert right_end == pytest.approx([2000.0, 0.0])  # the front's right end, seen from the front
    assert Piece.__dataclass_fields__["sew_label"]  # finished pieces carry it
    pieces, warnings = finish(doc(_front(2000)), params(), walls)
    assert not [w for w in warnings if "label" in w]
    pc, rect = _label(pieces)
    assert pc.name == "skirt-front"
    # the outer side 5 cm in from the right seam, the bottom 5 cm above the hem line
    assert rect[0] == pytest.approx([2000 - INSET, ABOVE])
    assert rect[:, 0].min() == pytest.approx(2000 - INSET - W)
    assert np.ptp(rect[:, 1]) == pytest.approx(H) and np.ptp(rect[:, 0]) == pytest.approx(W)
    # on the PEN layer: a closed rectangle and the word LABEL inside it
    assert any(len(ln) == 5 and np.allclose(ln[:4], rect) for ln in pc.pen_lines)  # noqa: PLR2004
    (text,) = [t for t in pc.pen_text if t[0] == "LABEL"]
    assert shapely.Polygon(rect).contains(shapely.Point(*(text[1] + [1.0, 1.0])))
    # clear of the vents
    for o in pc.openings:
        assert not shapely.Polygon(rect).intersects(shapely.Polygon(o))
    # finished.json: the piece's label_mm and the cover's sew_label
    fin = finished_set(doc(_front(2000)), pieces, warnings, params())
    assert fin["format_version"] >= 3  # noqa: PLR2004
    assert fin["sew_label"]["piece"] == "skirt-front"
    assert fin["sew_label"]["from_corner_mm"] == INSET
    assert next(p for p in fin["pieces"] if p["name"] == "skirt-front")["label_mm"]


def test_a_mirrored_flat_piece_still_gets_it_at_the_right_end(tmp_path: Path) -> None:
    """A flat piece may come out mirrored: its bottom edge then ends at the left side. The
    pieces at its ends tell which end is the right one seen from the front."""
    walls = vent_walls(_box(tmp_path), params())
    mirrored = doc(_front(2000, right="skirt-left", left="skirt-right"))
    pieces, _ = finish(mirrored, params(**{"hem.cord_exits": 0}), walls)
    _, rect = _label(pieces)
    assert rect[0] == pytest.approx([INSET, ABOVE])  # the run's start is the right end now
    assert rect[:, 0].max() == pytest.approx(INSET + W)
    # a cord exit's CORD mark there: the label moves a step along, clear of it
    pieces, warnings = finish(mirrored, params(), walls)
    pc, rect = _label(pieces)
    assert any(t[0] == "CORD" and t[1][0] < INSET + W for t in pc.pen_text)
    assert rect[:, 0].min() > INSET and any("moved" in w for w in warnings)


def test_the_label_keeps_clear_of_a_vent(tmp_path: Path) -> None:
    """A short front piece: its vent comes near the right seam; the label moves along the
    piece clear of the opening and the hood sewn round it, and says so."""
    walls = vent_walls(_box(tmp_path, length=470.0), params())
    pieces, warnings = finish(doc(_front(470)), params(), walls)
    pc, rect = _label(pieces)
    (vent,) = pc.openings
    a = float(params()["stitching.allowance_mm"])
    assert not shapely.Polygon(rect).intersects(shapely.Polygon(vent).buffer(2 * a))
    assert any("sew-in label on skirt-front moved" in w for w in warnings)
    assert pc.sew_label["from_corner_mm"] < INSET  # type: ignore[index]  # towards the corner


def test_no_room_is_a_warning_and_no_label(tmp_path: Path) -> None:
    walls = vent_walls(_box(tmp_path), params())
    low = _front(2000)
    low["outline_mm"] = [[0.0, 0.0], [2000.0, 0.0], [2000.0, 80.0], [0.0, 80.0]]
    pieces, warnings = finish(doc(low), params(**{"features.vents_min": 0}), walls)
    assert not [p for p in pieces if p.sew_label]
    assert any("no room for the sew-in label on skirt-front" in w for w in warnings)


def test_without_a_3d_cover_the_piece_named_front(tmp_path: Path) -> None:
    pieces, _ = finish(doc(_front(2000)), params())
    pc, rect = _label(pieces)
    assert pc.sew_label["found_by"] == "name"  # type: ignore[index]
    assert rect[0] == pytest.approx([2000 - INSET, ABOVE])  # flat convention: left to right


def test_off_by_the_switch(tmp_path: Path) -> None:
    walls = vent_walls(_box(tmp_path), params(**{"features.sew_label": False}))
    assert walls.label is None
    pieces, _ = finish(doc(_front(2000)), params(**{"features.sew_label": False}))
    assert not [p for p in pieces if p.sew_label]


def test_a_round_cover_has_it_45_degrees_right_of_the_front(tmp_path: Path) -> None:
    """A round cover's wall in one piece has no right end: the front ends where the bottom
    edge turns 45 degrees away from straight ahead (rule "turn")."""
    r, n = 600.0, 72
    # the wall opened at the back (+y), so it lies flat as one piece
    angles = [math.pi / 2 + 2 * math.pi * k / n for k in range(n + 1)]
    verts = [p for t in angles for p in ((r * math.cos(t), r * math.sin(t), 0.0),
                                          (r * math.cos(t), r * math.sin(t), 400.0))]  # fmt: skip
    faces = [f for k in range(n) for f in ((2 * k, 2 * k + 2, 2 * k + 3),
                                           (2 * k, 2 * k + 3, 2 * k + 1))]  # fmt: skip
    labels = [0] * len(faces)
    c = len(verts)
    verts.append((0.0, 0.0, 450.0))  # the roof's top
    faces += [(2 * k + 1, 2 * k + 3, c) for k in range(n)]
    labels += [1] * n
    np.savez(tmp_path / "panels.npz", vertices=np.array(verts), faces=np.array(faces),
             labels=np.array(labels))  # fmt: skip
    (tmp_path / "panels.json").write_text(
        json.dumps({"panels": [{"name": "skirt"}, {"name": "top"}]})
    )
    walls = vent_walls(tmp_path, params())
    spot = walls.label
    assert spot is not None and spot.piece == "skirt" and spot.rule == "turn"
    seg = np.linalg.norm(np.diff(spot.path, axis=0), axis=1)
    acc = np.concatenate([[0.0], np.cumsum(seg)])
    at = np.array([np.interp(spot.at, acc, spot.path[:, k]) for k in (0, 1)])
    want = r * np.array([math.cos(-math.pi / 4), math.sin(-math.pi / 4)])
    assert np.linalg.norm(at - want) < 15.0  # noqa: PLR2004 - one station of the search
    # the front lies to its left: further along the edge the points go left (smaller x)
    step = np.array([np.interp(spot.at + 100 * spot.inward, acc, spot.path[:, 0])])
    assert float(step[0]) < at[0]
    assert spot.flat_ends is not None  # the piece flattened again tells which way it runs


def test_the_audit_fails_a_cover_without_its_label(tmp_path: Path) -> None:
    """ADR-055: a cover with `features.sew_label` on and no label mark fails the audit."""
    walls = vent_walls(_box(tmp_path), params())
    d = doc(_front(2000))
    pieces, warnings = finish(d, params(), walls)
    fin = finished_set(d, pieces, warnings, params())
    ok, why = label_in_place(fin, params(), (0.0, 2000.0))
    assert ok, why
    # on the 3D cover: facing the front, in the right half, 5 cm up
    good = {"centre_3d_mm": [1925.0, 0.0, 62.5], "normal": [0.0, -1.0, 0.0],
            "bottom_z_mm": 50.0, "lower_edge_z_mm": 0.0}  # fmt: skip
    ok, why = label_in_place({**fin, "sew_label": {**fin["sew_label"], **good}}, params(),
                             (0.0, 2000.0))  # fmt: skip
    assert ok and "from the right end" in why
    left = {**good, "centre_3d_mm": [75.0, 0.0, 62.5]}
    ok, why = label_in_place({**fin, "sew_label": {**fin["sew_label"], **left}}, params(),
                             (0.0, 2000.0))  # fmt: skip
    assert not ok and "left half" in why
    back = {**good, "normal": [0.0, 1.0, 0.0]}
    ok, why = label_in_place({**fin, "sew_label": {**fin["sew_label"], **back}}, params())
    assert not ok and "not on the front" in why
    old = {k: v for k, v in fin.items() if k != "sew_label"}
    ok, why = label_in_place(old, params())
    assert not ok and "no sew-in label" in why
    (tmp_path / "finished.json").write_text(json.dumps(old))
    [check] = label_checks(tmp_path, params())
    assert check["ok"] is False
    assert label_checks(tmp_path, params(**{"features.sew_label": False})) == []


@pytest.fixture(scope="module")
def box(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The procedural box with legs, cut, flattened and exported."""
    from coverengine.cli import main
    from coverengine.hull.build import build_hull, write_hull
    from coverengine.io.model_io import import_model
    from coverengine.seams.build import cut_cover, write_cut
    from coverengine.testshapes import write_all as write_shapes
    from test_flatten import params as cut_params

    root = tmp_path_factory.mktemp("label")
    write_shapes(root / "generated")
    d = root / "box"
    import_model(root / "generated" / "box_with_legs.stl", d, cut_params())
    write_hull(d, build_hull(d, cut_params()))
    write_cut(d, cut_cover(d, cut_params()))

    assert main(["flatten", str(d)]) == 0
    assert main(["export", str(d)]) == 0
    return d


def test_on_a_built_box_the_label_is_in_the_back_seam_10_cm_up_the_manual_above(
    box: Path,
) -> None:
    """The whole way with the company defaults: `cover export` on a cut box (Rick, 17 Dec 2026,
    ADR-190: "Voor het was/info label is het de bedoeling dat die altijd 100mm van de grond komt
    in een rechte hoek aan de achterzijde. En dan 100mm daarboven een positie voor de
    instruction manual. Beide worden dan gewoon met de seam meegestikt"). The label is on the
    PEN layer of cut.dxf, on the back piece, its outer side on the stitch line of the seam at
    the back's right end as seen from the back (the cover's left, -x), its bottom 10 cm above
    the cover's lower edge; carried to 3D it faces the back. The manual's rectangle lies 10 cm
    above the label's top with the same outer side."""
    import ezdxf

    reg = finish_params()
    fin = json.loads((box / "finished.json").read_text())
    lab = fin["sew_label"]
    assert lab["piece"] == "skirt-back" and lab["rule"] == "seam" and lab["found_by"] == "3d"
    assert lab["side"] == "back" and lab["corner"] == "back-right"
    assert lab["from_corner_mm"] == 0
    assert not [w for w in fin["warnings"] if "label" in w or "manual" in w]
    data = np.load(box / "panels.npz")
    names = [p["name"] for p in json.loads((box / "panels.json").read_text())["panels"]]
    mine = data["faces"][data["labels"] == names.index("skirt-back")]
    back = data["vertices"][mine.ravel()]
    low = back[back[:, 2] <= back[:, 2].min() + 1.0]  # its bottom edge
    corners = np.asarray(lab["corners_3d_mm"])
    assert lab["normal"] == pytest.approx([0.0, 1.0, 0.0], abs=0.05)
    # in the seam at the back's right end seen from the back: the cover's left (-x)
    assert corners[:, 0].min() - float(low[:, 0].min()) == pytest.approx(0.0, abs=2.0)
    lw, lh = float(reg["features.sew_label_width_mm"]), float(reg["features.sew_label_height_mm"])
    assert (lw, lh) == (50, 100)
    assert np.ptp(corners[:, 2]) == pytest.approx(lh, abs=1.0)
    assert lab["bottom_z_mm"] - lab["lower_edge_z_mm"] == pytest.approx(100.0, abs=2.0)
    rect = np.asarray(lab["label_mm"])[:4]
    manual = np.asarray(lab["manual_mm"])[:4]
    assert lab["manual_size_mm"] == [100, 150] and lab["manual_gap_mm"] == 100
    assert np.ptp(manual, axis=0) == pytest.approx([100, 150], abs=0.5)
    assert manual[:, 1].min() - rect[:, 1].max() == pytest.approx(100, abs=0.5)
    assert manual[0][0] == pytest.approx(rect[0][0], abs=0.5)  # the same outer side
    piece = next(p for p in fin["pieces"] if p["name"] == "skirt-back")
    net = shapely.Polygon(piece["net_mm"])
    assert net.exterior.distance(shapely.Point(rect[0])) < 1.0  # on the seam's stitch line
    for o in piece["openings_mm"]:
        assert not shapely.Polygon(piece["label_mm"]).intersects(shapely.Polygon(o))
        assert not shapely.Polygon(manual).intersects(shapely.Polygon(o))
    doc_ = ezdxf.readfile(box / "cut.dxf")
    pen = str(reg["export.pen_layer"])
    for word in ("LABEL", "MANUAL"):
        texts = [e for e in doc_.modelspace() if e.dxftype() == "TEXT" and e.dxf.text == word]
        assert len(texts) == 1 and texts[0].dxf.layer == pen
    [check] = label_checks(box, reg)
    assert check["ok"], check["detail"]
    assert "back" in check["detail"]


def test_an_open_back_keeps_the_label_off_its_zipper(box: Path, tmp_path: Path) -> None:
    """A zip set's open side at the back (ADR-169), where the label goes (ADR-190): the label
    stays clear of its zipper edges and their allowance."""
    import shutil

    from coverengine.cli import main

    d = tmp_path / "box"
    shutil.copytree(box, d)
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "parameters": {
        "features": {"connect_sides": "skirt-back"}}}))  # fmt: skip
    assert main(["export", str(d), "--force"]) == 0
    fin = json.loads((d / "finished.json").read_text())
    lab = fin["sew_label"]
    assert lab["piece"] == "skirt-back"
    pattern = json.loads((d / "pattern.json").read_text())
    p = next(x for x in pattern["panels"] if x["name"] == "skirt-back")
    outline = np.asarray(p["outline_mm"])
    rect = shapely.Polygon(lab["label_mm"])
    keep = float(params()["connect.zipper_allowance_mm"])
    from coverengine.finish.finish import edge_indices

    for e in p["edges"]:
        if e["kind"] == "seam":  # an open side's seams are zipper edges
            line = shapely.LineString(outline[edge_indices(len(outline), e["range"])])
            assert rect.distance(line) >= keep


def test_a_piece_angled_back_45_degrees_still_counts_as_front(tmp_path: Path) -> None:
    """S25 (sweep, 11 Dec 2026): its right wing is angled back 45 degrees; seen from the front
    its end is the cover's right corner, so the label goes there (on the wing), not on the
    straight front piece in the middle of the cover."""
    ring = [(0.0, 0.0), (1800.0, 0.0), (2000.0, 200.0), (2000.0, 1000.0), (0.0, 1000.0)]
    names = ["skirt-front", "skirt-corner", "skirt-right", "skirt-back", "skirt-left"]
    walls = vent_walls(_box(tmp_path, ring=ring, names=names), params())
    assert walls.label is not None and walls.label.piece == "skirt-corner"
    end = walls.label.path[0] if walls.label.at == 0 else walls.label.path[-1]
    assert end == pytest.approx([2000.0, 200.0])


def test_the_label_stands_on_the_bottom_hem_not_a_free_top_edge(tmp_path: Path) -> None:
    """S25 (sweep): a sloping piece whose free top edge (kind hem, higher up) is longer than its
    bottom: the label goes 5 cm above the bottom hem, never under the top edge."""
    walls = vent_walls(_box(tmp_path), params())
    p = wall("skirt-front", 2000, 400, top="hem")
    p["edges"][1]["mate"], p["edges"][3]["mate"] = "skirt-right", "skirt-left"
    p["outline_mm"] = [[0.0, 0.0], [2000.0, 0.0], [2000.0, 700.0], [-200.0, 400.0]]
    p["edges"][2]["z_mm"] = [450.0, 750.0]
    pieces, _ = finish(doc(p), params(), walls)
    _, rect = _label(pieces)
    assert rect[:, 1].min() == pytest.approx(ABOVE)
    assert rect[0] == pytest.approx([2000 - INSET, ABOVE])
