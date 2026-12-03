"""Arrangements: furniture placed together, one cover over the whole (ADR-089)."""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely
import trimesh
from coverengine import arrange as ar
from coverengine.cli import main as cover
from coverengine.io.model_io import import_model
from coverengine.params import Registry
from coverengine.testshapes import write_all as write_shapes


@pytest.fixture(scope="module")
def models(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Two imported boxes on legs (800 x 600 x 700 mm), as two catalogue models."""
    root = tmp_path_factory.mktemp("arr")
    write_shapes(root / "generated")
    models = root / "models"
    for name in ("box-a", "box-b"):
        import_model(root / "generated" / "box_with_legs.stl", models / name,
                     Registry.load().resolve())  # fmt: skip
    return models


def test_snap_puts_a_member_against_the_other_side_aligned(models: Path) -> None:
    a, b = ar.Member("box-a"), ar.Member("box-b")
    meshes = {m: ar.furniture(models, m) for m in ("box-a", "box-b")}
    right = ar.snap([a, b], meshes, 1, 0, "right", "back")
    pa, pb = (
        ar.plan_box(ar.placed(meshes["box-a"], a)),
        ar.plan_box(ar.placed(meshes["box-b"], right)),
    )
    assert pb[0] == pytest.approx(pa[2], abs=0.01)  # touching
    assert pb[3] == pytest.approx(pa[3], abs=0.01)  # the backs in line
    front = ar.snap([a, b], meshes, 1, 0, "front", "left", gap_mm=50)
    pf = ar.plan_box(ar.placed(meshes["box-b"], front))
    assert pf[3] == pytest.approx(pa[1] - 50, abs=0.01) and pf[0] == pytest.approx(pa[0], abs=0.01)
    with pytest.raises(Exception, match="side"):
        ar.snap([a, b], meshes, 1, 0, "above")


def test_turned_and_mirrored_members_keep_their_place(models: Path) -> None:
    mesh = ar.furniture(models, "box-a")
    turned = ar.placed(mesh, ar.Member("box-a", 1000, -200, 90, True))
    x0, y0, x1, y1 = ar.plan_box(turned)
    assert (x1 - x0, y1 - y0) == pytest.approx((600, 800), abs=1)  # 90°: width and depth swap
    assert ((x0 + x1) / 2, (y0 + y1) / 2) == pytest.approx((1000, -200), abs=0.01)
    assert turned.bounds[0][2] == pytest.approx(0, abs=1e-6)  # on the ground


def test_two_boxes_side_by_side_become_one_cover(models: Path) -> None:
    a = ar.Member("box-a")
    b = ar.snap([a, ar.Member("box-b")], {m: ar.furniture(models, m) for m in ("box-a", "box-b")},
                1, 0, "right", "back")  # fmt: skip
    src = ar.write(models, "arr-two-boxes", "Two boxes", [a, b])
    d = models / "arr-two-boxes"
    doc = ar.read(d)
    assert doc["size_mm"] == pytest.approx([1600, 600, 700], abs=1)
    assert [m["model_id"] for m in doc["members"]] == ["box-a", "box-b"]
    assert doc["members"][0]["version"]["model_glb"]  # what each member was
    assert ar.stale(models, doc) == []
    assert cover(["import", str(src), "--out", str(d), "--units", "mm", "--up", "z"]) == 0
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "tags": ["arrangement"],
                                              "parameters": {"hull": {"top": "box"}}}))  # fmt: skip
    for step in ("hull", "cut", "flatten", "export"):
        assert cover([step, str(d)]) == 0, step
    assert (d / ar.ARRANGEMENT_JSON).is_file()  # the import kept it
    assert json.loads((d / "kind.json").read_text())["kind"] == "product"  # and the answer
    fin = json.loads((d / "finished.json").read_text())
    pieces = [p for p in fin["pieces"] if not p["name"].startswith("vent")]
    assert pieces and all(min(p["size_mm"]) <= 1500 for p in pieces)  # every piece fits the roll
    assert max(max(p["size_mm"]) for p in pieces) > 1600  # one cover over both boxes

    # moved apart and built again: a bigger arrangement
    far = ar.Member("box-b", b.x_mm + 300, b.y_mm)
    ar.write(models, "arr-two-boxes", "Two boxes", [a, far])
    assert ar.read(d)["size_mm"][0] == pytest.approx(1900, abs=1)


def test_a_changed_member_makes_the_arrangement_stale(models: Path, tmp_path: Path) -> None:
    import shutil

    shutil.copytree(models / "box-a", tmp_path / "box-a")
    shutil.copytree(models / "box-b", tmp_path / "box-b")
    ar.write(tmp_path, "arr-x", "X", [ar.Member("box-a"), ar.Member("box-b", 1000, 0)])
    doc = ar.read(tmp_path / "arr-x")
    glb = tmp_path / "box-b" / "model.glb"
    glb.write_bytes(glb.read_bytes() + b" ")  # a member changed
    assert ar.stale(tmp_path, doc) == ["box-b"]


# ---- the cover's plan follows the members (ADR-095) -----------------------------------------
# The owner, 7 Oct 2026, on the Portofino corner: "you drew a sloping side instead of an L shape
# with a sharp corner; the cover must follow the product and not draw diagonal lines".


def _l_members() -> list[ar.Member]:
    """Box A (800 x 600) and, on its right, two boxes turned to 600 x 800 one behind the other,
    backs in line with A: an L (1400 x 1600) whose inner corner is at A's front right (in the
    arrangement's frame: x 100, y 200)."""
    return [
        ar.Member("box-a"),
        ar.Member("box-b", 700, -100, 90),
        ar.Member("box-b", 700, -900, 90),
    ]


def _plan(d: Path) -> Any:
    """The cover seen from above (hull.glb is glTF: metres, Y up)."""
    m = trimesh.load(d / "hull.glb", force="mesh")
    v = np.asarray(m.vertices) * 1000.0
    tri = np.column_stack([v[:, 0], -v[:, 2]])[m.faces]
    polys = [shapely.Polygon(t) for t in tri]
    return shapely.union_all([p for p in polys if p.area > 1.0]).buffer(0.5).buffer(-0.5)


def test_an_l_arrangement_gets_an_l_cover_with_a_sharp_inner_corner(models: Path) -> None:
    from coverengine.audit import plan_checks
    from coverengine.finish.finish import inner_skirts
    from coverengine.finish.vents3d import vents_3d

    params = Registry.load().resolve()
    c = float(params["hull.clearance_mm"])  # type: ignore[arg-type]
    src = ar.write(models, "arr-l", "L", _l_members())
    d = models / "arr-l"
    assert ar.read(d)["footprint"] == "follow"  # the company default, stored
    assert cover(["import", str(src), "--out", str(d), "--units", "mm", "--up", "z"]) == 0
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "tags": ["arrangement"],
                                              "parameters": {"hull": {"top": "box"}}}))  # fmt: skip
    for step in ("hull", "cut", "flatten", "export"):
        assert cover([step, str(d)]) == 0, step
    hull = json.loads((d / "hull.json").read_text())
    assert hull["box"]["plan"]["footprint"] == "follow"
    assert hull["drainage"]["drains"]  # rule 12

    # seen from above: the members' union offset by the clearance, and nothing more
    rects = [shapely.Polygon(r) for r in ar.plan_rects(ar.read(d))]
    members = shapely.union_all(rects)
    plan = _plan(d)
    allowed = members.buffer(c, join_style="mitre").buffer(3.0)  # a few mm
    outline = np.asarray(plan.exterior.coords)
    assert all(allowed.contains(shapely.Point(p)) for p in outline), "a point outside the members"
    assert plan.area == pytest.approx(members.buffer(c, join_style="mitre").area, rel=0.01)
    # the inner corner is a right angle at the members' corner, not cut off diagonally
    assert plan.exterior.distance(shapely.Point(100 - c, 200 - c)) < 2.0
    assert not plan.contains(shapely.Point(100 - c - 60, 200 - c - 60))
    # every wall stands straight down; the rest is top, sloped enough for water
    mesh = trimesh.load(d / "hull.glb", force="mesh")
    up = np.asarray(mesh.face_normals)[:, 1]  # glTF: Y up
    slope = np.sin(np.radians(float(params["hull.min_slope_deg"])))  # type: ignore[arg-type]
    assert np.all((np.abs(up) < 1e-6) | (up >= slope - 1e-6))
    # every piece fits the roll; the inner corner's walls are found (vents go there too by
    # default, ADR-110; switched off they stay on the outer walls, ADR-093)
    fin = json.loads((d / "finished.json").read_text())
    usable = float(params["roll.usable_width_mm"])  # type: ignore[arg-type]
    assert all(min(p["size_mm"]) <= usable for p in fin["pieces"])
    inner = inner_skirts(d, params)
    assert len(inner) == 2  # the two walls of the inner corner
    vents = vents_3d(d, json.loads((d / "pattern.json").read_text()), params)["vents"]
    assert vents

    # the same input gives the same cover (rule 10)
    first = (d / "hull.glb").read_bytes(), (d / "hull_parts.npy").read_bytes()
    assert cover(["hull", str(d), "--force"]) == 0
    assert ((d / "hull.glb").read_bytes(), (d / "hull_parts.npy").read_bytes()) == first
    assert plan_checks(d, params)[0]["ok"]  # the audit agrees

    # the smoothed plan, chosen on the page, gives the first version's box (a diagonal wall
    # across the open corner); the audit notes it as chosen, and flags it when follow was meant
    doc = json.loads((d / ar.ARRANGEMENT_JSON).read_text())
    (d / ar.ARRANGEMENT_JSON).write_text(json.dumps({**doc, "footprint": "smooth"}))
    assert cover(["hull", str(d)]) == 0  # arrangement.json is an input of the hull step
    assert json.loads((d / "hull.json").read_text())["box"]["chosen_by"] != "plan"
    assert not (d / "hull_parts.npy").is_file()
    assert _plan(d).contains(shapely.Point(100 - c - 60, 200 - c - 60))
    assert plan_checks(d, params)[0]["ok"]
    (d / ar.ARRANGEMENT_JSON).write_text(json.dumps(doc))
    assert not plan_checks(d, params)[0]["ok"]


def test_the_page_offers_three_plans_before_building(models: Path) -> None:
    params = Registry.load().resolve()
    c = float(params["hull.clearance_mm"])  # type: ignore[arg-type]
    options = {o["footprint"]: o for o in ar.footprints(models, _l_members(), 0.0, params)}
    assert set(options) == set(ar.FOOTPRINTS)
    follow, box, smooth = (shapely.Polygon(options[k]["outline_mm"]) for k in ar.FOOTPRINTS)
    assert options["follow"]["empty_m2"] == 0  # nothing over empty floor
    assert options["box"]["size_mm"] == pytest.approx([1400 + 2 * c, 1600 + 2 * c], abs=1)
    assert box.area > smooth.area > follow.area  # the smoothed one cuts the corner diagonally
    corner = shapely.Point(100 - c - 60, 200 - c - 60)
    assert smooth.contains(corner) and box.contains(corner) and not follow.contains(corner)
    with pytest.raises(Exception, match="footprint"):
        ar.write(models, "arr-bad", "Bad", _l_members(), footprint="round")


def test_older_arrangements_without_plan_rectangles_still_get_them() -> None:
    size = {"size_mm": [800, 600, 700]}
    doc = {"members": [{"model_id": "a", "version": size},
                       {"model_id": "b", "x_mm": 700, "y_mm": -100, "rot_deg": 90,
                        "version": size}]}  # fmt: skip
    a, b = (np.asarray(r) for r in ar.plan_rects(doc))
    assert a.min(axis=0) == pytest.approx([-700, -200]) and a.max(axis=0) == pytest.approx(
        [100, 400]
    )
    assert b.min(axis=0) == pytest.approx([100, -400]) and b.max(axis=0) == pytest.approx(
        [700, 400]
    )


# ---- connections between members (ADR-167) --------------------------------------------------

PARAMS = Registry.load().resolve()
# A (1300 x 2000) at x -1050 and B (2100 x 1000) at x 650: touching along x = -400
DOC: dict[str, Any] = {
    "members": [
        {"model_id": "a", "x_mm": -1050.0, "y_mm": 0.0, "version": {"size_mm": [1300, 2000]}},
        {"model_id": "b", "x_mm": 650.0, "y_mm": 0.0, "version": {"size_mm": [2100, 1000]}},
    ]
}


def _zip(a: tuple[int, float, float], b: tuple[int, float, float]) -> dict[str, Any]:
    end = lambda e: {"member": e[0], "x_mm": e[1], "y_mm": e[2]}  # noqa: E731
    return {"type": "zipper", "a": end(a), "b": end(b)}


def test_a_zipper_between_two_members_is_checked_and_put_on_their_outlines() -> None:
    rects = ar.member_rects(DOC)
    # along the joint: from A's right side to B's left side, the ends a few mm off the outline
    out = ar.check_connections([_zip((0, -390, 480), (1, -412, -490))], rects, PARAMS)
    assert out == [{"id": "c1", "type": "zipper",
                    "a": {"member": 0, "x_mm": -400.0, "y_mm": 480.0, "edge": 1},
                    "b": {"member": 1, "x_mm": -400.0, "y_mm": -490.0, "edge": 3},
                    "length_mm": 970.0}]  # fmt: skip
    # the members' frame: plan_mm (centred with the whole) gives the same rectangles
    shifted = {"members": [{**m, "plan_mm": [[x + 50, y - 20] for x, y in r]}
                           for m, r in zip(DOC["members"], rects, strict=True)]}  # fmt: skip
    assert np.allclose(ar.member_rects(shifted), rects)


def test_wrong_connections_are_refused_with_the_reason() -> None:
    rects = ar.member_rects(DOC)
    tol = float(PARAMS["arrange.connection_tolerance_mm"])  # type: ignore[arg-type]
    lo = float(PARAMS["arrange.connection_min_mm"])  # type: ignore[arg-type]
    hi = float(PARAMS["arrange.connection_max_mm"])  # type: ignore[arg-type]
    cases = [
        ([_zip((0, -1700, 0), (0, -400, 0))], "two different members"),
        ([_zip((0, -1050, 0), (1, -400, 400))], "from member 1's outline"),  # A's middle
        ([_zip((0, -400, 400), (1, 650, 500 + tol + 10))], "from member 2's outline"),
        ([_zip((0, -400, 400), (5, 0, 0))], "no member 6"),
        ([_zip((0, -400, 400), (1, -400, 400 - lo / 2))], f"must be {lo:g} to {hi:g} mm"),
        # A's far left side to B: the line runs across A
        ([_zip((0, -1700, 0), (1, 1700, 0))], "across member 1"),
        ([{**_zip((0, -400, 400), (1, -400, -400)), "type": "velcro"}], "type one of zipper"),
        ([{"type": "zipper", "a": {"member": 0}, "b": {}}], "a member and a point"),
    ]
    for raw, why in cases:
        with pytest.raises(Exception, match=why):
            ar.check_connections(raw, rects, PARAMS)
    # too long: two members far apart, the line along nothing
    far = {"members": [DOC["members"][0], {**DOC["members"][1], "x_mm": 650.0 + hi}]}
    with pytest.raises(Exception, match="must be"):
        ar.check_connections([_zip((0, -400, 900), (1, -400 + hi, 450))],
                             ar.member_rects(far), PARAMS)  # fmt: skip


def test_an_arrangement_without_connections_is_read_as_before(models: Path) -> None:
    doc = {"members": DOC["members"], "gap_mm": 0.0, "footprint": "follow"}
    assert ar.connections(doc) == []
    assert "connections" not in ar.placement(doc)  # older approvals are not reopened
    with_one = {**doc, "connections": ar.check_connections(
        [_zip((0, -400, 400), (1, -400, -400))], ar.member_rects(doc), PARAMS)}  # fmt: skip
    assert ar.placement(with_one)["connections"][0]["type"] == "zipper"
    # written with the arrangement, checked against the members as placed
    a, b = ar.Member("box-a"), ar.Member("box-b", 800, 0)  # touching along x = 400
    ar.write(models, "arr-zip", "Zip", [a, b], connections=[_zip((0, 400, 200), (1, 400, -200))])
    kept = ar.read(models / "arr-zip")["connections"]
    assert kept[0]["length_mm"] == pytest.approx(400) and kept[0]["a"]["x_mm"] == 400
    with pytest.raises(Exception, match="different members"):
        ar.write(models, "arr-zip-bad", "Bad", [a, b],
                 connections=[_zip((0, 400, 200), (0, -400, 200))])  # fmt: skip
    assert not (models / "arr-zip-bad").exists()  # nothing written
    ar.write(models, "arr-zip", "Zip", [a, b])
    assert "connections" not in ar.read(models / "arr-zip")
