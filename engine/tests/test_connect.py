"""Zip sets (ADR-169): open sides on a cover, zipper edges and their allowances, the openings in
finished.json, the double zipper between two matching openings, and the costing's zipper lines.
A cover without open sides is finished exactly as before."""

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely
from coverengine import connect, costing
from coverengine.errors import CoverError
from coverengine.export.cut import write_export
from coverengine.finish.finish import Walls, finish, finished_set
from coverengine.params import Registry

W, D, H = 1000.0, 600.0, 400.0  # the test box: 1 m wide, 60 cm deep, 40 cm high
ORDER = ["skirt-front", "skirt-right", "skirt-back", "skirt-left"]
LENGTH = {"skirt-front": W, "skirt-right": D, "skirt-back": W, "skirt-left": D}
# each wall's hem in plan, counter-clockwise round the box (the cover on the left)
PLAN = {
    "skirt-front": [(-W / 2, -D / 2), (W / 2, -D / 2)],
    "skirt-right": [(W / 2, -D / 2), (W / 2, D / 2)],
    "skirt-back": [(W / 2, D / 2), (-W / 2, D / 2)],
    "skirt-left": [(-W / 2, D / 2), (-W / 2, -D / 2)],
}
FACING = {"skirt-front": (0.0, -1.0), "skirt-right": (1.0, 0.0), "skirt-back": (0.0, 1.0),
          "skirt-left": (-1.0, 0.0)}  # fmt: skip


def params(**overrides: Any) -> Any:
    return Registry.load().resolve(trial=overrides)


def _seam(name: str, mate: str, rng: list[int], mm: float, z: list[float]) -> dict[str, Any]:
    return {"range": rng, "kind": "seam", "mate": mate, "seam": f"{name}/{mate}",
            "lap_side": name, "length_2d_mm": mm, "length_3d_mm": mm, "z_mm": z}  # fmt: skip


def box_doc() -> dict[str, Any]:
    """A box cover's pattern: a top and four walls, each wall flat as seen from outside (its
    hem from left to right runs counter-clockwise round the box)."""
    panels = []
    for k, name in enumerate(ORDER):
        length = LENGTH[name]
        prev, nxt = ORDER[k - 1], ORDER[(k + 1) % 4]
        panels.append({
            "id": f"P{k + 2}", "name": name, "quantity": 1,
            "outline_mm": [[0.0, 0.0], [length, 0.0], [length, H], [0.0, H]],
            "edges": [
                {"range": [0, 1], "kind": "hem", "length_2d_mm": length, "length_3d_mm": length,
                 "z_mm": [0.0, 0.0]},
                _seam(name, nxt, [1, 2], H, [0.0, H]),
                _seam(name, "top", [2, 3], length, [H, H]),
                _seam(name, prev, [3, 0], H, [0.0, H]),
            ],
            "pen": [],
        })  # fmt: skip
    top = {
        "id": "P1", "name": "top", "quantity": 1,
        "outline_mm": [[0.0, 0.0], [W, 0.0], [W, D], [0.0, D]],
        "edges": [_seam("top", "skirt-front", [0, 1], W, [H, H]),
                  _seam("top", "skirt-right", [1, 2], D, [H, H]),
                  _seam("top", "skirt-back", [2, 3], W, [H, H]),
                  _seam("top", "skirt-left", [3, 0], D, [H, H])],
        "pen": [],
    }  # fmt: skip
    return {"model_id": "box", "parameter_hash": "0" * 64, "panels": [top, *panels]}


def box_walls() -> Walls:
    hems = {}
    for k, name in enumerate(ORDER):
        hems[name] = (np.asarray(PLAN[name], dtype=np.float64), ORDER[k - 1], ORDER[(k + 1) % 4])
    return Walls(facing=FACING, hems=hems)


OPEN = "skirt-left,skirt-right"


def finished(**over: Any) -> tuple[dict[str, Any], list[Any], Any]:
    p = params(**over)
    doc = box_doc()
    pieces, warnings = finish(doc, p, box_walls())
    return finished_set(doc, pieces, warnings, p), pieces, p


def test_two_open_walls_on_a_box_get_zipper_edges_with_the_zipper_allowance() -> None:
    fin, pieces, p = finished(**{"features.connect_sides": OPEN})
    allowance = float(p["connect.zipper_allowance_mm"])
    by = {pc["name"]: pc for pc in fin["pieces"]}
    for name in ("skirt-left", "skirt-right"):
        kinds = [e["kind"] for e in by[name]["edges"]]
        assert kinds == ["hem", "zipper", "zipper", "zipper"]
        assert [e["allowance_mm"] for e in by[name]["edges"]][1:] == [allowance] * 3
    # the neighbours' mating edges carry the same zipper half; their other seams stay seams
    assert [e["kind"] for e in by["skirt-front"]["edges"]] == ["hem", "zipper", "seam", "zipper"]
    assert [e["kind"] for e in by["top"]["edges"]] == ["seam", "zipper", "seam", "zipper"]
    # the panel grows by the zipper allowance on its three zipper sides, the hem below
    left = next(pc for pc in pieces if pc.name == "skirt-left")
    x0, y0 = left.cut.min(axis=0)
    x1, y1 = left.cut.max(axis=0)
    hem = float(p["hem.allowance_mm"])
    assert (x0, y0, x1, y1) == pytest.approx((-allowance, -hem, D + allowance, H + allowance))
    texts = [t for t, _, _ in left.pen_text]
    assert "REMOVABLE SIDE PANEL" in texts and "ZIP" in texts
    assert f"ZIP {str(p['connect.zipper']).upper()}" in texts
    # only the note that the sewn-in label keeps clear of the zipper and its seam (ADR-184): at
    # the back's right end seen from the back (ADR-190), the seam with the open skirt-left; and
    # on this 40 cm box no room for the instruction manual above it
    assert any(w.startswith("sew-in label on skirt-back moved") for w in fin["warnings"])
    assert all(w.startswith(("sew-in label on skirt-back moved", "no room for the instruction"))
               for w in fin["warnings"])  # fmt: skip


def test_the_openings_in_finished_json() -> None:
    fin, _, _ = finished(**{"features.connect_sides": OPEN, "features.connect_group": "box"})
    openings = {o["piece"]: o for o in fin["openings"]}
    assert sorted(openings) == ["skirt-left", "skirt-right"]
    left = openings["skirt-left"]
    assert left["length_mm"] == pytest.approx(2 * H + D)  # up, over the top, down
    assert left["hem_mm"] == pytest.approx(D)
    assert left["corners_mm"] == pytest.approx([H, H + D])
    assert "group" not in left  # read live from cover.json (connect.group_of)
    assert left["plan_mm"] == [list(PLAN["skirt-left"][0]), list(PLAN["skirt-left"][1])]
    prof = np.asarray(left["profile_mm"])
    assert prof[0].tolist() == [0.0, 0.0] and prof[1].tolist() == [D, 0.0]  # the hem first
    assert shapely.Polygon(prof).area == pytest.approx(D * H)
    assert json.loads(json.dumps(fin)) == fin  # plain JSON


def test_a_piece_that_is_no_wall_does_not_open() -> None:
    fin, _, _ = finished(**{"features.connect_sides": "top,skirt-nowhere"})
    assert "openings" not in fin
    assert any("open side top" in w for w in fin["warnings"])
    assert any("open side skirt-nowhere: no such piece" in w for w in fin["warnings"])
    assert all(e["kind"] != "zipper" for pc in fin["pieces"] for e in pc["edges"])


# What the box's export was before ADR-169 (the engine at c54d694, measured with it): a cover
# without open sides is finished byte for byte as before. finished.json's parameter hash and
# engine version are left out: the hash changes with every key added to config/defaults.yaml.
# The sewn-in label (ADR-184, a PEN mark and finished.json format 3, added since) is off. The
# hashes are the ones after ADR-185 (11 Dec 2026): the vent hood is cut tapered, 280 x 315 ->
# 270 x 250; every other piece is as before (checked piece by piece against main 6a55ac9). And
# after ADR-186 (17 Dec 2026): the workshop's 30 mm seam allowance and 90 mm hem grow every
# piece, the hood read as sewn sizes (330 x 310 cut). And after ADR-190 (17 Dec 2026): the
# vent logo round, 5 cm across, 2 cm above the hood's strip (only the hood's logo and the
# logos on the cover moved).
BEFORE_HASHES = {
    "finished": "92258654ef36653b1a37c174fd1231a2ec5bc58262f66df80b0fd4f7f8262e28",
    "cut.dxf": "28a791e243e8eb926ce85d88c6448cadb1fa64d14deeb95c0024de6ca21206a9",
}


def _hashes(tmp: Path, fin: dict[str, Any], pieces: list[Any], p: Any) -> dict[str, str]:
    fin = {k: v for k, v in fin.items() if k not in ("parameter_hash", "engine_version")}
    if fin.get("format_version") == 3 and "sew_label" not in fin:  # noqa: PLR2004
        fin["format_version"] = 2  # format 3 only adds sew_label (ADR-184)
    write_export(tmp, pieces, {**fin, "parameter_hash": "0" * 64}, p)
    return {
        "finished": hashlib.sha256(json.dumps(fin, sort_keys=True).encode()).hexdigest(),
        "cut.dxf": hashlib.sha256((tmp / "cut.dxf").read_bytes()).hexdigest(),
    }


def test_without_open_sides_nothing_changes(tmp_path: Path) -> None:
    fin, pieces, p = finished(**{"features.sew_label": False})
    assert "openings" not in fin
    assert all(e["kind"] in ("seam", "hem") for pc in fin["pieces"] for e in pc["edges"])
    got = _hashes(tmp_path, fin, pieces, p)
    assert got == BEFORE_HASHES


def _opening(**over: Any) -> dict[str, Any]:
    fin, _, _ = finished(**{"features.connect_sides": OPEN, **over})
    # in one family, as `arrange.openings_of` reads it live (no group zips to none, 9 Dec 2026)
    return {o["piece"]: {**o, "groups": ["box"]} for o in fin["openings"]}


def test_a_double_zipper_joins_two_matching_open_sides() -> None:
    o = _opening()
    p = params()
    c = connect.connector(o["skirt-right"], o["skirt-left"], p)
    assert c["type"] == "zipper-double"
    assert c["length_mm"] == pytest.approx(2 * H + D)
    assert c["sliders"] == int(p["connect.double_zipper_sliders"])
    assert connect.parts([c, c]) == {"double_zipper_m": pytest.approx(2 * (2 * H + D) / 1000),
                                     "slider": 2.0 * c["sliders"]}  # fmt: skip


def test_open_sides_that_do_not_match_take_no_double_zipper() -> None:
    o = _opening()
    p = params()
    longer = dict(o["skirt-left"], length_mm=o["skirt-left"]["length_mm"] + 50)
    ok, why = connect.matches(o["skirt-right"], longer, p)
    assert not ok and "zipper runs" in why
    with pytest.raises(CoverError, match="do not take one double zipper"):
        connect.connector(o["skirt-right"], longer, p)
    other = dict(o["skirt-left"], groups=["aspen"])
    assert not connect.matches(o["skirt-right"], other, p)[0]


def test_a_sloping_wall_matches_its_mirror_only() -> None:
    """A wall high at one end (S46's end walls): face to face, the high ends must meet. Two
    left walls do not match; with one of the two members mirrored they do."""
    prof = [[0.0, 0.0], [1000.0, 0.0], [1000.0, 400.0], [0.0, 800.0]]
    wall = {"piece": "skirt-left", "groups": ["s46"], "length_mm": 400.0 + 1077.0 + 800.0,
            "hem_mm": 1000.0, "profile_mm": prof, "corners_mm": []}  # fmt: skip
    mirrored = dict(wall, piece="skirt-right",
                    profile_mm=[[1000.0 - x, y] for x, y in prof])  # fmt: skip
    p = params()
    assert not connect.matches(wall, wall, p)[0]
    assert connect.matches(wall, wall, p, mirror_b=True)[0]
    assert connect.matches(wall, mirrored, p)[0]


def test_costing_counts_the_zipper_its_sliders_and_the_double_zipper(tmp_path: Path) -> None:
    fin, pieces, p = finished(**{"features.connect_sides": OPEN})
    d = tmp_path / "box"
    d.mkdir()
    fin["sheet"] = write_export(d, pieces, fin, p)
    (d / "finished.json").write_text(json.dumps(fin))
    facts = costing.model_facts(d, p)
    assert facts["zipper_m"] == pytest.approx(2 * (2 * H + D) / 1000)
    assert facts["slider"] == 2
    ps = costing.default_price_set(p)
    c = costing.costing(facts, ps)
    codes = {x["code"]: x for x in c["lines"]}
    assert codes["zipper"]["qty"] == pytest.approx(facts["zipper_m"])
    assert codes["slider"]["qty"] == 2
    assert codes["zipper"]["eur"] == pytest.approx(
        facts["zipper_m"] * float(p["connect.zipper_eur_per_m"]), abs=0.01
    )
    # a price set published before ADR-169 has no zipper rows: the yaml's, marked so
    old = costing.default_price_set(p)
    old["components"] = [x for x in old["components"] if x["per"] not in costing.CONNECT_PER]
    old["labour"]["operations"] = [x for x in old["labour"]["operations"]
                                   if x["per"] not in costing.CONNECT_PER]  # fmt: skip
    c_old = costing.costing(facts, old)
    line = next(x for x in c_old["lines"] if x["code"] == "zipper")
    assert "not in the published price set" in line["note"]
    assert c_old["cost_eur"] == pytest.approx(c["cost_eur"])
    # a cover without open sides: no zipper facts at all, its costing as before
    plain, plain_pieces, _ = finished()
    e = tmp_path / "plain"
    e.mkdir()
    plain["sheet"] = write_export(e, plain_pieces, plain, p)
    (e / "finished.json").write_text(json.dumps(plain))
    assert not {"zipper_m", "slider", "connect_rows"} & set(costing.model_facts(e, p))


def test_a_sets_price_is_its_members_plus_the_double_zippers() -> None:
    p = params()
    ps = costing.default_price_set(p)
    member = costing.costing({"fabric_m": 4.0, "piece": 6, "hem_m": 3.2}, ps, "m1")
    o = _opening()
    c = connect.connector(o["skirt-right"], o["skirt-left"], p)
    s = costing.set_costing([{**member, "model": "m1"}, {**member, "model": "m1"}], [c], ps)
    dz = next(x for x in s["lines"] if x["code"] == "double_zipper")
    assert dz["qty"] == pytest.approx(c["length_mm"] / 1000)
    assert s["connectors_cost_eur"] > 0
    b2c = s["channels"]["b2c"]
    assert b2c["members_shown_eur"] == pytest.approx(2 * member["channels"]["b2c"]["shown_eur"])
    assert b2c["shown_eur"] == pytest.approx(b2c["members_shown_eur"]
                                             + b2c["connectors_shown_eur"])  # fmt: skip
    assert s["cost_eur"] == pytest.approx(2 * member["cost_eur"] + s["connectors_cost_eur"])


def test_the_audit_says_check_when_an_open_side_is_no_wall_with_a_hem(tmp_path: Path) -> None:
    from coverengine.audit import open_side_checks

    (tmp_path / "pattern.json").write_text(json.dumps(box_doc()))
    fin, _, p = finished(**{"features.connect_sides": OPEN})
    (tmp_path / "finished.json").write_text(json.dumps(fin))
    assert open_side_checks(tmp_path, params()) == []  # no open sides: no check at all
    [ok] = open_side_checks(tmp_path, p)
    assert ok["ok"] and "skirt-left 140 cm of zipper" in ok["detail"]
    [bad] = open_side_checks(tmp_path, params(**{"features.connect_sides": "top,skirt-left"}))
    assert not bad["ok"] and bad["detail"].startswith("top: 0 hem edges")


# ---- zip-set groups: a list per cover (multi-family, 7 Dec 2026) ---------------------------


def test_groups_are_slugs_in_order_without_repeats_and_at_most_twenty() -> None:
    got = connect.normalize_groups(["Aspen", " kota ", "aspen", "", "Porto Fino", "KOTA"])
    assert got == ["aspen", "kota", "porto-fino"]
    assert connect.normalize_groups([]) == []
    with pytest.raises(ValueError, match="letters, digits and dashes"):
        connect.normalize_groups(["Aspen/Kota"])  # two groups are given as two
    with pytest.raises(ValueError, match="at most 20"):
        connect.normalize_groups([f"g{i}" for i in range(connect.GROUPS_MAX + 1)])
    assert len(connect.normalize_groups([f"g{i}" for i in range(20)] + ["g0"])) == 20


def test_the_list_wins_over_the_legacy_scalar_even_when_empty(tmp_path: Path) -> None:
    legacy: dict[str, Any] = {"parameters": {"features": {"connect_group": "Aspen"}}}
    assert connect.groups_in_doc(legacy) == ["aspen"]  # an old cover: a list of one
    assert connect.groups_in_doc({**legacy, "zip_groups": ["kota", "aspen"]}) == ["kota", "aspen"]
    assert connect.groups_in_doc({**legacy, "zip_groups": []}) == []  # cleared: none
    assert connect.groups_in_doc({"zip_groups": ["ok", "bad/one", "ok"]}) == ["ok"]  # never fatal
    assert connect.groups_in_doc({}) == []
    (tmp_path / "cover.json").write_text(json.dumps({**legacy, "zip_groups": ["teak"]}))
    assert connect.groups_of(tmp_path) == ["teak"] and connect.group_of(tmp_path) == "teak"
    assert connect.groups_of(tmp_path / "none") == []


def test_groups_match_pairwise_on_a_shared_one_never_transitively() -> None:
    ok = connect.groups_compatible
    assert ok(["aspen", "kota"], ["kota"]) == (True, "")  # they share kota
    # no wildcard (owner, 9 Dec 2026): a cover without a group zips to none
    assert not ok([], ["teak"])[0] and not ok(["teak"], [])[0] and not ok([], [])[0]
    good, why = ok(["aspen"], ["teak", "rattan"])
    assert not good and why == "groups aspen and teak/rattan differ"
    # a goes with b and b with c, yet a never with c: no chain through b
    a, b, c = ["aspen"], ["aspen", "teak"], ["teak"]
    assert ok(a, b)[0] and ok(b, c)[0] and not ok(a, c)[0]


def test_matching_open_sides_read_their_groups_and_the_physical_checks_still_decide() -> None:
    o = _opening()
    p = params()
    r, left = o["skirt-right"], o["skirt-left"]
    assert connect.matches({**r, "groups": ["aspen", "kota"]}, {**left, "groups": ["kota"]}, p)[0]
    good, why = connect.matches({**r, "groups": ["aspen"]}, {**left, "groups": ["teak"]}, p)
    assert not good and "groups aspen and teak differ" in why
    assert connect.matches({**r, "group": "aspen"}, {**left, "group": "aspen"}, p)[0]  # old
    assert not connect.matches({**r, "groups": []}, {**left, "groups": ["teak"]}, p)[0]
    # sharing a group never makes two different walls fit
    longer = {**left, "length_mm": float(left["length_mm"]) + 500, "groups": ["aspen"]}
    good, why = connect.matches({**r, "groups": ["aspen"]}, longer, p)
    assert not good and "zipper runs" in why


def test_a_set_is_one_family_every_member_shares() -> None:
    fams, fam = connect.set_families, connect.set_family
    assert fams([["portofino", "kota"], ["kota", "portofino"]]) == ["portofino", "kota"]
    assert fams([["portofino"], []]) == [] and fams([]) == []
    assert fam([["portofino"], ["portofino", "kota"]], ["a", "b"]) == "portofino"
    assert fam([["a", "b"], ["b", "a"]], ["x", "y"], "B") == "b"
    with pytest.raises(ValueError, match="y has no zip-set group"):
        fam([["portofino"], []], ["x", "y"])
    with pytest.raises(ValueError, match="share no zip-set family"):
        fam([["portofino"], ["vento"]], ["x", "y"])
    with pytest.raises(ValueError, match="not in family vento: x"):
        fam([["portofino"], ["vento", "portofino"]], ["x", "y"], "vento")
