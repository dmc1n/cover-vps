"""Zip sets (ADR-169): each member keeps its own cover; members snap open side to open side on
their real hem lines, and the connections (a double zipper) are made where two open sides
touch. An arrangement without a kind is one cover over everything, as before."""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import trimesh
from coverengine import arrange as ar
from coverengine.errors import CoverError
from coverengine.params import Registry

W, D, H = 1000.0, 600.0, 400.0  # the furniture's box; its cover's hem lies C outside it
C = 20.0
OFF = np.array([250.0, -40.0])  # the model's own frame is not centred on its box


def rect_profile(length: float, left: float, right: float) -> list[list[float]]:
    """A wall seen from outside: its hem from (0, 0) to (length, 0), `left` high at x=0."""
    return [[0.0, 0.0], [length, 0.0], [length, right], [0.0, left]]


def opening(piece: str, a: Any, b: Any, left: float = H, right: float = H) -> dict[str, Any]:
    hem = float(np.linalg.norm(np.subtract(b, a)))
    top = float(np.hypot(hem, left - right))
    return {"piece": piece, "id": "P9", "group": "", "hem_mm": hem,
            "length_mm": round(left + top + right, 1), "profile_mm": rect_profile(hem, left, right),
            "corners_mm": [right, right + top], "zipper": "YKK waterproof",
            "plan_mm": [list(map(float, a)), list(map(float, b))]}  # fmt: skip


def write_model(models: Path, model_id: str, sloped: bool = False) -> None:
    """A box of furniture (model.glb, glTF: metres, Y up) whose cover opens on its left and
    right walls: their hem lines in the model's frame, counter-clockwise round the cover."""
    d = models / model_id
    d.mkdir(parents=True, exist_ok=True)
    box = trimesh.creation.box(extents=(W, D, H))
    box.apply_translation((OFF[0], OFF[1], H / 2))
    v = box.vertices / 1000.0
    gltf = np.column_stack([v[:, 0], v[:, 2], -v[:, 1]])  # glTF: Y up
    trimesh.Trimesh(gltf, box.faces).export(d / "model.glb")
    x0, x1 = OFF[0] - W / 2 - C, OFF[0] + W / 2 + C
    y0, y1 = OFF[1] - D / 2 - C, OFF[1] + D / 2 + C
    high = H + 300.0 if sloped else H  # a sloped cover: high at the back (+y)
    ops = [
        # the left wall runs from the back to the front; seen from outside the back is left
        opening("skirt-left", (x0, y1), (x0, y0), left=high, right=H),
        # the right wall from the front to the back; seen from outside the back is right
        opening("skirt-right", (x1, y0), (x1, y1), left=H, right=high),
    ]
    (d / "finished.json").write_text(json.dumps({"pieces": [], "openings": ops}))
    (d / "model.json").write_text(json.dumps({"size_mm": [W, D, H]}))
    # one family, so they zip (a cover without a group zips to none, 9 Dec 2026)
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "zip_groups": ["box"]}))


@pytest.fixture()
def models(tmp_path: Path) -> Path:
    m = tmp_path / "models"
    write_model(m, "box-z")
    write_model(m, "slope-z", sloped=True)
    (m / "plain").mkdir(parents=True)
    write_model(m, "plain")
    (m / "plain" / "finished.json").write_text(json.dumps({"pieces": []}))  # no open sides
    return m


P = Registry.load().resolve()


def _side(models: Path, members: list[ar.Member], k: int, piece: str) -> ar.PlacedSide:
    return next(p for p in ar.placed_openings(models, members)
                if p.member == k and p.piece == piece)  # fmt: skip


def _coincide(p: ar.PlacedSide, q: ar.PlacedSide) -> None:
    """Two hem lines on each other in opposite directions: no gap, no overlap."""
    assert p.a == pytest.approx(q.b, abs=1e-6) and p.b == pytest.approx(q.a, abs=1e-6)


def test_a_member_snaps_open_side_to_open_side_on_the_hem_lines(models: Path) -> None:
    a = ar.Member("box-z")
    dropped = ar.Member("box-z", W + 150.0, 80.0, 0.0)  # near a's right side, a little off
    b = ar.zip_snap(models, [a, dropped], 1, P)
    _coincide(_side(models, [a, b], 0, "skirt-right"), _side(models, [a, b], 1, "skirt-left"))
    assert b.rot_deg % 360 == pytest.approx(0.0, abs=1e-6)
    assert b.x_mm == pytest.approx(W + 2 * C) and b.y_mm == pytest.approx(0.0, abs=1e-6)


def test_a_turned_or_mirrored_member_is_turned_onto_the_line(models: Path) -> None:
    a = ar.Member("box-z")
    b = ar.zip_snap(models, [a, ar.Member("box-z", W + 200, 0, 75.0)], 1, P)
    _coincide(_side(models, [a, b], 0, "skirt-right"), _side(models, [a, b], 1, "skirt-left"))
    # mirrored: right to right
    m = ar.zip_snap(models, [a, ar.Member("box-z", W + 200, 0, 0.0, True)], 1, P)
    near = ar.placed_openings(models, [a, m])
    joined = [(p, q) for p in near for q in near if p.member == 0 and q.member == 1
              and np.allclose(p.a, q.b) and np.allclose(p.b, q.a)]  # fmt: skip
    assert len(joined) == 1


def test_a_sloped_cover_continues_only_the_right_way_round(models: Path) -> None:
    """Face to face the high ends must meet: right into left as made, or into a mirrored one's
    right; a pair that takes a double zipper is preferred when both are in reach."""
    a = ar.Member("slope-z")
    b = ar.zip_snap(models, [a, ar.Member("slope-z", W + 150, 0)], 1, P)
    made = ar.zip_connections(models, [a, b], P)
    [c] = made["connections"]
    assert "connector" in c and not c.get("refused")
    assert {c["a"]["piece"], c["b"]["piece"]} == {"skirt-right", "skirt-left"}


def test_dropped_the_wrong_way_round_it_is_turned_to_the_side_that_fits(models: Path) -> None:
    """Dropped with its right side nearest the other's right side, a sloped cover is turned so
    its left side, the one that fits, goes there."""
    a = ar.Member("slope-z")
    dropped = ar.Member("slope-z", W + 150, 0, 180.0)  # turned: its right side faces a's right
    b = ar.zip_snap(models, [a, dropped], 1, P)
    [c] = ar.zip_connections(models, [a, b], P)["connections"]
    assert "connector" in c and {c["a"]["piece"], c["b"]["piece"]} == {"skirt-right", "skirt-left"}


def test_connections_are_made_where_open_sides_touch(models: Path) -> None:
    a = ar.Member("box-z")
    b = ar.zip_snap(models, [a, ar.Member("box-z", W + 100, 0)], 1, P)
    c3 = ar.zip_snap(models, [a, b, ar.Member("box-z", 2 * W + 300, 0)], 2, P)
    made = ar.zip_connections(models, [a, b, c3], P)
    assert len(made["connections"]) == 2
    first = made["connections"][0]
    assert first["type"] == "zipper-double"
    assert (first["a"]["member"], first["a"]["piece"]) == (0, "skirt-right")
    assert (first["b"]["member"], first["b"]["piece"]) == (1, "skirt-left")
    assert first["length_mm"] == pytest.approx(2 * H + D + 2 * C)
    assert first["joint_mm"] == pytest.approx(D + 2 * C)
    assert len(made["connectors"]) == 2
    free = [s for s in made["open_sides"] if not s["connected"]]
    assert [(s["member"], s["piece"]) for s in free] == [(0, "skirt-left"), (2, "skirt-right")]
    # moved apart: no connection
    apart = ar.Member("box-z", b.x_mm + 100, b.y_mm)
    assert ar.zip_connections(models, [a, apart], P)["connections"] == []


def test_touching_open_sides_that_do_not_match_are_refused_with_the_reason(models: Path) -> None:
    a = ar.Member("box-z")
    b = ar.zip_snap(models, [a, ar.Member("slope-z", W + 150, 0)], 1, P)
    [c] = ar.zip_connections(models, [a, b], P)["connections"]
    assert "connector" not in c and "do not take one double zipper" in c["refused"]


def test_a_zip_set_is_written_with_its_kind_and_needs_open_sides(models: Path) -> None:
    a = ar.Member("box-z")
    b = ar.zip_snap(models, [a, ar.Member("box-z", W + 150, 0)], 1, P)
    doc = ar.write_zip(models, "arr-two-zip", "Two zipped", [a, b], P)
    assert doc["kind"] == "zip" and ar.kind_of(doc) == "zip"
    assert ar.read(models / "arr-two-zip")["connections"] == doc["connections"]
    assert not (models / "arr-two-zip" / "cover.json").exists()  # no cover of its own
    assert ar.placement(doc)["connections"][0]["type"] == "zipper-double"
    with pytest.raises(CoverError, match="no open sides"):
        ar.write_zip(models, "arr-x", "x", [a, ar.Member("plain", 3000, 0)], P)
    with pytest.raises(CoverError, match="no open side within"):
        ar.zip_snap(models, [a, ar.Member("box-z", 9000, 0)], 1, P)


def test_an_arrangement_without_a_kind_is_one_cover_as_before() -> None:
    assert ar.kind_of({"members": []}) == "cover"
    assert ar.kind_of({"kind": "something else"}) == "cover"
    old = {"members": [{"model_id": "a", "x_mm": 0, "y_mm": 0, "rot_deg": 0, "mirror": False}],
           "gap_mm": 0, "footprint": "follow"}  # fmt: skip
    assert "kind" not in ar.placement(old) and "connections" not in ar.placement(old)


def test_a_member_added_far_away_is_put_against_a_free_open_side(models: Path) -> None:
    """Owner, 4 Dec 2026: adding a cover to a zip set clicks it on, no dragging; three in a
    row make a chain, each new one on the newest member's free side."""
    a = ar.Member("box-z")
    b = ar.zip_attach(models, [a, ar.Member("box-z", 9000, 4000)], 1, P)
    made = ar.zip_connections(models, [a, b], P)
    assert len(made["connections"]) == 1 and "connector" in made["connections"][0]
    c = ar.zip_attach(models, [a, b, ar.Member("box-z", -9000, 0)], 2, P)
    made = ar.zip_connections(models, [a, b, c], P)
    assert len(made["connections"]) == 2
    pairs = {(x["a"]["member"], x["b"]["member"]) for x in made["connections"]}
    assert all(1 in p for p in pairs)  # the newest (b) took the third: a chain a-b-c
    with pytest.raises(CoverError, match="no open sides"):
        ar.zip_attach(models, [a, ar.Member("plain", 3000, 0)], 1, P)


def test_an_added_member_goes_to_a_side_that_takes_a_double_zipper(models: Path) -> None:
    a = ar.Member("slope-z")
    b = ar.zip_attach(models, [a, ar.Member("slope-z", 5000, 0)], 1, P)
    [c] = ar.zip_connections(models, [a, b], P)["connections"]
    assert "connector" in c, c.get("refused")


def _group(models: Path, model_id: str, group: str) -> None:
    (models / model_id / "cover.json").write_text(json.dumps(
        {"format_version": 1, "parameters": {"features": {"connect_group": group}}}))  # fmt: skip


def test_the_zip_set_group_is_read_live_from_cover_json(models: Path) -> None:
    """ADR-169, Rens at the Desk (4 Dec 2026): the group lives in cover.json alone, so setting
    it exports nothing; an old export's baked `group` is ignored."""
    write_model(models, "box-y")
    fin = json.loads((models / "box-y" / "finished.json").read_text())
    for o in fin["openings"]:
        o["group"] = "baked"  # an export from before: never read
    (models / "box-y" / "finished.json").write_text(json.dumps(fin))
    assert {o["group"] for o in ar.openings_of(models, "box-y")} == {"box"}  # live, not baked
    a = ar.Member("box-z")
    b = ar.zip_snap(models, [a, ar.Member("box-y", W + 150, 0)], 1, P)
    _group(models, "box-z", "aspen")
    _group(models, "box-y", "teak")
    [c] = ar.zip_connections(models, [a, b], P)["connections"]
    assert "groups aspen and teak differ" in c["refused"]
    _group(models, "box-y", "aspen")
    [c] = ar.zip_connections(models, [a, b], P)["connections"]
    assert "connector" in c
    (models / "box-y" / "cover.json").unlink()  # no group: zips to none (9 Dec 2026)
    [c] = ar.zip_connections(models, [a, b], P)["connections"]
    assert "without a zip-set group" in c["refused"]


def test_a_cover_in_several_zip_set_groups_zips_to_any_cover_sharing_one(models: Path) -> None:
    """Multi-family (7 Dec 2026): one product sold as Aspen/Kota/Portofino is in three groups;
    it zips to a cover of any of them; the list wins over the legacy scalar, even empty."""
    write_model(models, "box-y")
    a = ar.Member("box-z")
    b = ar.zip_snap(models, [a, ar.Member("box-y", W + 150, 0)], 1, P)

    def cover(model_id: str, doc: dict[str, Any]) -> None:
        (models / model_id / "cover.json").write_text(json.dumps({"format_version": 1, **doc}))

    legacy = {"parameters": {"features": {"connect_group": "kota"}}}
    cover("box-z", {"zip_groups": ["aspen", "kota", "portofino"]})
    cover("box-y", legacy)  # an old cover: its one group still reads
    ops = ar.openings_of(models, "box-z")
    assert {tuple(o["groups"]) for o in ops} == {("aspen", "kota", "portofino")}
    assert {o["group"] for o in ops} == {"aspen"}  # the first, for old readers
    [c] = ar.zip_connections(models, [a, b], P)["connections"]
    assert "connector" in c
    cover("box-y", {"zip_groups": ["teak"], **legacy})
    [c] = ar.zip_connections(models, [a, b], P)["connections"]
    assert "groups aspen/kota/portofino and teak differ" in c["refused"]
    cover("box-y", {"zip_groups": [], **legacy})
    [c] = ar.zip_connections(models, [a, b], P)["connections"]
    assert "without a zip-set group" in c["refused"]  # an empty list: no group, the legacy
    # scalar not read


def test_a_zip_set_is_one_family(models: Path) -> None:
    """Owner, 9 Dec 2026: "als je een cover pakt van portofino moeten alleen covers in de family
    naam portofino te koppelen zijn". The set's family is the group every member shares; a
    member of another family, or of none, is refused when it is added and when it is saved."""
    write_model(models, "porto-a")
    write_model(models, "porto-b")
    write_model(models, "vento-a")
    write_model(models, "loose")

    def groups(model_id: str, gs: list[str] | None) -> None:
        f = models / model_id / "cover.json"
        if gs is None:
            f.unlink()
        else:
            f.write_text(json.dumps({"format_version": 1, "zip_groups": gs}))

    groups("porto-a", ["portofino"])
    groups("porto-b", ["portofino", "kota"])
    groups("vento-a", ["vento"])
    groups("loose", None)
    a, b = ar.Member("porto-a"), ar.Member("porto-b", 5000, 0)
    fam = ar.zip_family(models, [a, b])
    assert fam == {"families": ["portofino"], "family": "portofino", "problem": ""}
    assert ar.zip_family(models, [b])["families"] == ["portofino", "kota"]
    assert ar.zip_family(models, [b], "kota")["family"] == "kota"
    assert "not in family kota: porto-a" in ar.zip_family(models, [a, b], "kota")["problem"]
    # another family, or none: refused when added, shown when placed, refused when saved
    for other in ("vento-a", "loose"):
        c = ar.Member(other, 9000, 0)
        with pytest.raises(CoverError, match="one family"):
            ar.zip_attach(models, [a, b, c], 2, P)
        assert ar.zip_view(models, [a, c], P)["problem"]
        with pytest.raises(CoverError, match="one family"):
            ar.write_zip(models, "arr-mixed", "Mixed", [a, c], P)
    b = ar.zip_attach(models, [a, b], 1, P)
    doc = ar.write_zip(models, "arr-porto", "Porto", [a, b], P)
    assert doc["family"] == "portofino" and doc["connectors"]


# ---- the zip set in 3D (owner, 4 Dec 2026; Rick, 10 Dec 2026; ADR-181) ---------------------


def _apply(matrix: list[float], pts: Any) -> Any:
    m = np.asarray(matrix, dtype=np.float64).reshape(4, 4)
    pts = np.asarray(pts, dtype=np.float64)
    return pts @ m[:3, :3].T + m[:3, 3]


@pytest.mark.parametrize("rot, mirror", [(0.0, False), (90.0, False), (90.0, True),
                                         (233.5, True)])  # fmt: skip
def test_scene_matrix_puts_the_glb_where_the_plan_does(models: Path, rot: float,
                                                        mirror: bool) -> None:  # fmt: skip
    """Every vertex of the member's own model.glb, through its 4x4, lands where `placed` puts
    the furniture in the plan (seen in the view's frame: x, z, -y in metres); and the model's
    open side (its hem line, from finished.json) lands on the plan's placed open side."""
    a = ar.Member("box-z")
    b = ar.Member("box-z", 1800.0, -350.0, rot, mirror)
    scene = ar.zip_scene(models, [a, b], P)
    one = scene["members"][1]
    assert one["files"] == ["model.glb"]
    glb = trimesh.load(models / "box-z" / "model.glb", force="mesh")
    got = _apply(one["matrix"], glb.vertices)
    want = ar.placed(ar.furniture(models, "box-z"), b).vertices
    want_view = np.column_stack([want[:, 0], want[:, 2], -want[:, 1]]) / 1000.0
    assert got == pytest.approx(want_view, abs=1e-6)
    side = _side(models, [a, b], 1, "skirt-left")
    o = next(x for x in ar.openings_of(models, "box-z") if x["piece"] == "skirt-left")
    p0, p1 = (np.array([x / 1000.0, 0.0, -y / 1000.0]) for x, y in o["plan_mm"])
    q = _apply(one["matrix"], [p0, p1]) * 1000.0
    ends = (side.b, side.a) if mirror else (side.a, side.b)  # mirrored, the line runs back
    for got_p, want_p in zip(q, ends, strict=True):
        assert [got_p[0], -got_p[2]] == pytest.approx(list(want_p), abs=1e-3)
        assert got_p[1] == pytest.approx(0.0, abs=1e-6)


def test_without_3d_runs_the_zipper_stands_on_the_hem_line_from_the_profile(models: Path) -> None:
    """A connection's double zipper runs from the hem's end up the wall, over the top and down
    to the hem's start, on the joint the plan shows; each member's other side is free."""
    a = ar.Member("box-z")
    b = ar.zip_snap(models, [a, ar.Member("box-z", W + 200, 0, 0.0)], 1, P)
    scene = ar.zip_scene(models, [a, b], P)
    [z] = scene["zippers"]
    [c] = ar.zip_connections(models, [a, b], P)["connections"]
    pts = np.asarray(z["run_mm"])
    assert pts[0][:2] == pytest.approx([c["b"]["x_mm"], c["b"]["y_mm"]], abs=0.2)
    assert pts[-1][:2] == pytest.approx([c["a"]["x_mm"], c["a"]["y_mm"]], abs=0.2)
    assert pts[:, 2].max() == pytest.approx(H, abs=0.2)
    assert pts[0][2] == pytest.approx(0.0) and pts[-1][2] == pytest.approx(0.0)
    assert len(scene["open_sides"]) == 2


def test_the_double_zipper_follows_the_open_sides_3d_run(models: Path) -> None:
    """With finished.json's 3D run (ADR-180) the double zipper is that run, placed with the
    member's own map: every point where the plan puts that point of the model."""
    f = models / "box-z" / "finished.json"
    doc = json.loads(f.read_text())
    x0, x1 = OFF[0] - W / 2 - C, OFF[0] + W / 2 + C
    y0, y1 = OFF[1] - D / 2 - C, OFF[1] + D / 2 + C
    runs = {"skirt-left": [[x0, y0, 0.0], [x0, y0, H], [x0, OFF[1], H + 50.0], [x0, y1, H],
                           [x0, y1, 0.0]],
            "skirt-right": [[x1, y1, 0.0], [x1, y1, H], [x1, OFF[1], H + 50.0], [x1, y0, H],
                            [x1, y0, 0.0]]}  # fmt: skip
    for o in doc["openings"]:
        o["run_3d_mm"] = runs[o["piece"]]
    f.write_text(json.dumps(doc))
    a = ar.Member("box-z")
    b = ar.zip_snap(models, [a, ar.Member("box-z", W + 200, 0, 0.0)], 1, P)
    scene = ar.zip_scene(models, [a, b], P)
    [z] = scene["zippers"]
    k, piece = z["a"], next(c["a"]["piece"] for c in
                            ar.zip_connections(models, [a, b], P)["connections"])  # fmt: skip
    m = [a, b][k]
    centre, zmin = ar._ground(models, "box-z")
    plan = ar.plan_matrix(ar.furniture(models, "box-z"), m, centre, zmin)
    want = np.asarray(runs[piece]) @ plan[:3, :3].T + plan[:3, 3]
    assert np.asarray(z["run_mm"]) == pytest.approx(want, abs=0.1)
    assert max(p[2] for p in z["run_mm"]) == pytest.approx(H + 50.0)  # the run's own top


def test_a_cover_lists_the_saved_zip_sets_it_is_in(models: Path) -> None:
    a = ar.Member("box-z")
    b = ar.zip_snap(models, [a, ar.Member("box-z", W + 200, 0, 0.0)], 1, P)
    ar.write_zip(models, "arr-pair", "Pair", [a, b], P)
    [s] = ar.zip_sets_of(models, "box-z")
    assert s["id"] == "arr-pair" and s["name"] == "Pair" and s["family"] == "box"
    assert [m["model_id"] for m in s["members"]] == ["box-z", "box-z"]
    assert s["connections"] == 1
    assert ar.zip_sets_of(models, "slope-z") == []
