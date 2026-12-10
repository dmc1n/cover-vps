"""Zip sets in the studio (ADR-169): a cover's open sides set on its page (editors and admins),
a zip set made of covers with open sides (snapping, connections made by themselves, no cut file
of its own, not at the Desk), and its price. Old arrangements read as before."""

import json
import shutil
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import trimesh
from coverapi.main import create_app
from fastapi.testclient import TestClient

USERS = (
    ("rick", "Rick", "admin"),
    ("vera", "Vera", "editor"),
    ("vic", "Vic", "viewer"),
    ("bench", "Bench", "workshop"),
)
W, D, H, C = 1000.0, 600.0, 400.0, 20.0


def _secret(user: str) -> str:
    return f"a-long-secret-for-{user[::-1]}-9"


def _grid(corner: Any, u: Any, w: Any, n: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """A flat quad from `corner` along `u` and `w`, as n x n squares of two triangles."""
    s = np.linspace(0.0, 1.0, n + 1)
    a, b = np.meshgrid(s, s, indexing="ij")
    v = np.asarray(corner) + a.reshape(-1, 1) * np.asarray(u) + b.reshape(-1, 1) * np.asarray(w)
    k = np.arange((n + 1) * (n + 1)).reshape(n + 1, n + 1)
    q = np.column_stack([k[:-1, :-1].ravel(), k[1:, :-1].ravel(), k[1:, 1:].ravel(),
                         k[:-1, 1:].ravel()])  # fmt: skip
    return v, np.vstack([q[:, [0, 1, 2]], q[:, [0, 2, 3]]])


def _pieces_3d(d: Path) -> None:
    """The box cover's 3D pieces (panels.npz, labelled in panels.json's order): its top, its
    left wall and its front wall."""
    x0, x1, y0, y1 = -W / 2 - C, W / 2 + C, -D / 2 - C, D / 2 + C
    parts = [_grid((x0, y0, H), (x1 - x0, 0, 0), (0, y1 - y0, 0)),
             _grid((x0, y0, 0), (0, y1 - y0, 0), (0, 0, H)),
             _grid((x0, y0, 0), (x1 - x0, 0, 0), (0, 0, H))]  # fmt: skip
    vs, fs, labels, at = [], [], [], 0
    for i, (v, f) in enumerate(parts):
        vs.append(v)
        fs.append(f + at)
        labels.append(np.full(len(f), i))
        at += len(v)
    v = np.vstack(vs)
    np.savez(d / "panels.npz", vertices=v, faces=np.vstack(fs), labels=np.concatenate(labels),
             original_vertex=np.arange(len(v)))  # fmt: skip
    names = ["top", "skirt-left", "skirt-front"]
    (d / "panels.json").write_text(json.dumps({"panels": [{"name": n} for n in names],
                                               "seams": [], "hem_length_mm": 0.0}))  # fmt: skip


def _model(models: Path, model_id: str, open_sides: bool = True) -> None:
    """A box of furniture whose cover opens on its left and right walls."""
    d = models / model_id
    d.mkdir(parents=True)
    box = trimesh.creation.box(extents=(W, D, H))
    box.apply_translation((0.0, 0.0, H / 2))
    v = box.vertices / 1000.0
    gltf = np.column_stack([v[:, 0], v[:, 2], -v[:, 1]])  # glTF: Y up
    trimesh.Trimesh(gltf, box.faces).export(d / "model.glb")
    x0, x1, y0, y1 = -W / 2 - C, W / 2 + C, -D / 2 - C, D / 2 + C
    prof = [[0.0, 0.0], [D + 2 * C, 0.0], [D + 2 * C, H], [0.0, H]]
    run = 2 * H + D + 2 * C

    def op(piece: str, a: list[float], b: list[float]) -> dict[str, Any]:
        return {"piece": piece, "id": "P1", "group": "", "hem_mm": D + 2 * C, "length_mm": run,
                "profile_mm": prof, "corners_mm": [H, H + D + 2 * C],
                "plan_mm": [a, b]}  # fmt: skip

    fin: dict[str, Any] = {"pieces": [], "sheet": {"roll_length_mm": 3000.0}}
    if open_sides:
        _pieces_3d(d)
        fin["openings"] = [op("skirt-left", [x0, y1], [x0, y0]),
                           op("skirt-right", [x1, y0], [x1, y1])]  # fmt: skip
    (d / "finished.json").write_text(json.dumps(fin))
    (d / "model.json").write_text(json.dumps({"size_mm": [W, D, H]}))
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "notes": f"{model_id}: x",
                                              "parameters": {"hull": {"top": "box"}}}))  # fmt: skip

    def wall(name: str, length: float, mates: tuple[str, str]) -> dict[str, Any]:
        return {"id": "P2", "name": name, "quantity": 1,
                "outline_mm": [[0, 0], [length, 0], [length, H], [0, H]],
                "edges": [{"range": [0, 1], "kind": "hem", "length_2d_mm": length,
                           "z_mm": [0, 0]},
                          {"range": [1, 2], "kind": "seam", "mate": mates[1],
                           "length_2d_mm": H, "z_mm": [0, H]},
                          {"range": [2, 3], "kind": "seam", "mate": "top",
                           "length_2d_mm": length, "z_mm": [H, H]},
                          {"range": [3, 0], "kind": "seam", "mate": mates[0],
                           "length_2d_mm": H, "z_mm": [0, H]}]}  # fmt: skip

    top = {"id": "P1", "name": "top", "quantity": 1, "outline_mm": [[0, 0], [W, 0], [W, D]],
           "edges": [{"range": [0, 1], "kind": "seam", "mate": "skirt-front", "length_2d_mm": W,
                      "z_mm": [H, H]}]}  # fmt: skip
    panels = [top, wall("skirt-left", D, ("skirt-back", "skirt-front")),
              wall("skirt-front", W, ("skirt-left", "skirt-right"))]  # fmt: skip
    summary = {"panels": len(panels), "max_stretch_pct": 0.0}
    (d / "pattern.json").write_text(json.dumps({"panels": panels, "summary": summary}))


@pytest.fixture()
def app(tmp_path: Path) -> Any:
    root = tmp_path / "data"
    a = create_app(root, login_required=True)
    auth = a.state.auth
    for user, name, role in USERS:
        u = auth.add_user(user, name, role, f"{user}@example.com", False)
        auth.set_password(auth.invite(u.id), _secret(user))
    models = root / "models"
    _model(models, "box-z")
    _model(models, "plain", open_sides=False)
    # an arrangement made before ADR-169: no kind, one cover over everything
    old = models / "arr-old"
    old.mkdir()
    (old / "arrangement.json").write_text(json.dumps({
        "format_version": 1, "id": "arr-old", "name": "Old", "gap_mm": 0.0,
        "members": [{"model_id": "box-z", "x_mm": 0, "y_mm": 0, "rot_deg": 0, "mirror": False,
                     "version": {"size_mm": [W, D, H]}}],
        "connections": [{"id": "c1", "type": "zipper", "length_mm": 300.0,
                         "a": {"member": 0, "x_mm": 0, "y_mm": 0, "edge": 0},
                         "b": {"member": 0, "x_mm": 300, "y_mm": 0, "edge": 0}}]}))  # fmt: skip
    (old / "cover.json").write_text(json.dumps({"format_version": 1, "tags": ["arrangement"]}))
    return a


def login(app: Any, user: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": user, "password": _secret(user)})
    assert r.status_code == 200, r.text
    return c


def test_open_sides_on_the_cover_page_editors_only(app: Any, tmp_path: Path) -> None:
    vera, vic, bench = login(app, "vera"), login(app, "vic"), login(app, "bench")
    url = "/api/models/box-z/open-sides"
    got = vic.get(url).json()
    assert got["sides"] == [] and got["can_edit"] is False
    assert {p["name"]: p["why_not"] for p in got["pieces"]}["skirt-left"] == ""
    assert "hem" in {p["name"]: p["why_not"] for p in got["pieces"]}["top"]
    body = {"sides": ["skirt-left"], "group": "Aspen", "run": False}
    assert vic.put(url, json=body).status_code == 403
    assert bench.put(url, json=body).status_code == 403
    assert bench.get(url).status_code == 403  # not on the workshop's allow-list
    r = vera.put(url, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["sides"] == ["skirt-left"] and r.json()["job"] is None
    cover = json.loads((tmp_path / "data/models/box-z/cover.json").read_text())
    assert cover["parameters"]["features"] == {"connect_sides": "skirt-left"}
    assert cover["zip_groups"] == ["aspen"]  # the deprecated group, written as the list
    assert cover["parameters"]["hull"] == {"top": "box"}  # the other settings kept
    assert vera.get(url).json()["sides"] == ["skirt-left"]
    bad = vera.put(url, json={"sides": ["top"], "run": False})
    assert bad.status_code == 400 and "top cannot open" in bad.json()["detail"]
    assert vera.put(url, json={"sides": [], "group": "", "run": False}).status_code == 200
    cover = json.loads((tmp_path / "data/models/box-z/cover.json").read_text())
    assert "features" not in cover["parameters"]


def test_open_sides_picture_lays_the_walls_open_round_the_top(app: Any) -> None:
    vic = login(app, "vic")
    got = vic.get("/api/models/box-z/open-sides").json()
    by = {p["name"]: p for p in got["pieces"]}
    x0, y0, y1 = -W / 2 - C, -D / 2 - C, D / 2 + C
    assert by["skirt-left"]["zip_mm"] == 2 * H + D and by["skirt-front"]["zip_mm"] == 2 * H + W
    # the top as seen from above
    top = np.asarray(by["top"]["plan"]["outline"])
    assert top[:, 0].min() == pytest.approx(x0) and top[:, 1].max() == pytest.approx(y1)
    assert by["top"]["plan"]["zip"] is None and by["top"]["plan"]["hem"] is None
    # the left wall turned down outward about its hem: it lies left of the box, H wide
    left = by["skirt-left"]["plan"]
    pts = np.asarray(left["outline"])
    assert pts[:, 0].min() == pytest.approx(x0 - H) and pts[:, 0].max() == pytest.approx(x0)
    assert pts[:, 1].min() == pytest.approx(y0) and pts[:, 1].max() == pytest.approx(y1)
    hem = np.asarray(left["hem"])
    assert np.allclose(hem[:, 0], x0)  # the hem stays where it is
    zipper = np.asarray(left["zip"])  # both verticals and the top, from one hem end to the other
    assert len(zipper) == 4 and zipper[:, 0].min() == pytest.approx(x0 - H)
    assert {tuple(zipper[0]), tuple(zipper[-1])} == {tuple(hem[0]), tuple(hem[-1])}
    assert x0 - H < left["label"][0] < x0
    front = np.asarray(by["skirt-front"]["plan"]["outline"])
    assert front[:, 1].min() == pytest.approx(y0 - H)  # in front of the box
    # without 3D pieces: no picture, the list alone
    plain = vic.get("/api/models/plain/open-sides").json()
    assert all(p["plan"] is None for p in plain["pieces"])


def _family(tmp_path: Path, model_id: str, groups: list[str]) -> None:
    """A cover's zip-set groups: a zip set is one family (owner, 9 Dec 2026)."""
    f = tmp_path / "data/models" / model_id / "cover.json"
    doc = json.loads(f.read_text())
    f.write_text(json.dumps({**doc, "zip_groups": groups}))


def test_a_zip_set_snaps_connects_and_is_kept_without_a_cover(app: Any, tmp_path: Path) -> None:
    vera = login(app, "vera")
    _family(tmp_path, "box-z", ["box"])
    members = [{"model_id": "box-z"}, {"model_id": "box-z", "x_mm": W + 150, "y_mm": 60}]
    r = vera.post("/api/arrangements/zip", json={"members": members, "snap": 1})
    assert r.status_code == 200, r.text
    snapped = r.json()["member"]
    assert snapped["x_mm"] == pytest.approx(W + 2 * C) and snapped["y_mm"] == pytest.approx(0)
    [c] = r.json()["connections"]
    assert c["type"] == "zipper-double" and c["connector"]["length_mm"] == 2 * H + D + 2 * C
    members[1] = snapped
    made = vera.post("/api/arrangements", json={"name": "Two boxes", "kind": "zip",
                                                "members": members})  # fmt: skip
    assert made.status_code == 200, made.text
    mid = made.json()["model_id"]
    assert made.json()["job"] is None and len(made.json()["connectors"]) == 1
    d = tmp_path / "data/models" / mid
    assert not (d / "cover.json").exists() and not (d / "cut.dxf").exists()
    one = vera.get(f"/api/arrangements/{mid}").json()
    assert one["kind"] == "zip" and one["connections"][0]["a"]["piece"] == "skirt-right"
    kinds = {a["id"]: a["kind"] for a in vera.get("/api/arrangements").json()}
    assert kinds == {mid: "zip", "arr-old": "cover"}
    assert mid not in {m["id"] for m in vera.get("/api/models").json()}  # not a cover
    # no cut file, not at the Desk; connections are made, never drawn
    assert vera.post(f"/api/arrangements/{mid}/send").status_code == 409
    conn = {"connections": []}
    assert vera.put(f"/api/arrangements/{mid}/connections", json=conn).status_code == 409
    # its kind stays
    again = {"name": "Two boxes", "model_id": mid, "kind": "cover", "members": members}
    assert vera.post("/api/arrangements", json=again).status_code == 409
    # a member without open sides cannot be in a zip set
    bad = {"name": "x", "kind": "zip", "members": [{"model_id": "plain"}]}
    assert vera.post("/api/arrangements", json=bad).status_code == 400
    assert vera.post("/api/arrangements", json={**bad, "kind": "tent"}).status_code == 400


def test_a_cover_added_to_a_zip_set_clicks_on_wherever_it_was_put(app: Any, tmp_path: Path) -> None:
    vera = login(app, "vera")
    _family(tmp_path, "box-z", ["box"])
    members = [{"model_id": "box-z"}, {"model_id": "box-z", "x_mm": 8000, "y_mm": 3000}]
    r = vera.post("/api/arrangements/zip", json={"members": members, "attach": 1})
    assert r.status_code == 200, r.text
    assert len(r.json()["connections"]) == 1 and r.json()["member"]["x_mm"] != 8000


def test_a_zip_sets_price_is_its_members_plus_the_double_zippers(app: Any, tmp_path: Path) -> None:
    vera, vic = login(app, "vera"), login(app, "vic")
    _family(tmp_path, "box-z", ["box"])
    members = [{"model_id": "box-z"}, {"model_id": "box-z", "x_mm": W + 2 * C}]
    mid = vera.post("/api/arrangements", json={"name": "Priced", "kind": "zip",
                                               "members": members}).json()["model_id"]  # fmt: skip
    r = vera.get(f"/api/prices/set/{mid}")
    assert r.status_code == 200, r.text
    p = r.json()
    assert [m["model"] for m in p["members"]] == ["box-z", "box-z"] and p["missing"] == []
    assert p["parts"]["double_zipper_m"] == pytest.approx((2 * H + D + 2 * C) / 1000)
    assert any(x["code"] == "double_zipper" for x in p["lines"])
    b2c = p["channels"]["b2c"]
    assert b2c["shown_eur"] == pytest.approx(b2c["members_shown_eur"] + b2c["connectors_shown_eur"])
    assert vic.get(f"/api/prices/set/{mid}").status_code == 403
    assert vera.get("/api/prices/set/arr-old").status_code == 400


def test_a_zip_set_is_one_family_and_offers_its_familys_covers(app: Any, tmp_path: Path) -> None:
    """Owner, 9 Dec 2026: a Portofino cover zips to Portofino covers only, offered in a
    dropdown. Covers of another family, or of none, are refused when added and when saved."""
    vera = login(app, "vera")
    models = tmp_path / "data/models"
    for mid, gs in (("porto-a", ["portofino"]), ("porto-b", ["portofino", "kota"]),
                    ("vento-a", ["vento"]), ("loose", [])):  # fmt: skip
        _model(models, mid)
        _family(tmp_path, mid, gs)
        f = models / mid / "cover.json"  # its open sides, as the Desk card sets them
        doc = json.loads(f.read_text())
        doc["parameters"]["features"] = {"connect_sides": "skirt-left,skirt-right"}
        f.write_text(json.dumps(doc))
    _family(tmp_path, "box-z", ["box"])
    cands = vera.get("/api/arrangements/zip-candidates").json()
    fams = {f["name"]: f["covers"] for f in cands["families"]}
    assert fams["portofino"] == ["porto-a", "porto-b"] and fams["vento"] == ["vento-a"]
    assert cands["without"] == ["loose"]
    assert "plain" not in {c["model_id"] for c in cands["covers"]}  # no open sides
    two = [{"model_id": "porto-a"}, {"model_id": "porto-b", "x_mm": 8000}]
    v = vera.post("/api/arrangements/zip", json={"members": two}).json()
    assert (v["family"], v["families"], v["problem"]) == ("portofino", ["portofino"], "")
    for other in ("vento-a", "loose"):
        mixed = [two[0], {"model_id": other, "x_mm": 8000}]
        r = vera.post("/api/arrangements/zip", json={"members": mixed, "attach": 1})
        assert r.status_code == 400 and "one family" in r.json()["detail"]
        assert vera.post("/api/arrangements/zip", json={"members": mixed}).json()["problem"]
        r = vera.post("/api/arrangements", json={"name": "Mixed", "kind": "zip", "members": mixed})
        assert r.status_code == 400 and "one family" in r.json()["detail"]
    made = vera.post("/api/arrangements", json={"name": "Porto", "kind": "zip", "members": two})
    assert made.status_code == 200 and made.json()["family"] == "portofino"
    assert vera.get(f"/api/arrangements/{made.json()['model_id']}").json()["family"] == "portofino"
    r = vera.post("/api/arrangements", json={"name": "Kota", "kind": "zip", "members": two,
                                             "family": "kota"})  # fmt: skip
    assert r.status_code == 400 and "not in family kota: porto-a" in r.json()["detail"]


def test_an_old_arrangement_reads_as_one_cover_with_its_drawn_connections(app: Any) -> None:
    vera = login(app, "vera")
    old = vera.get("/api/arrangements/arr-old").json()
    assert old["kind"] == "cover"
    assert old["connections"][0]["type"] == "zipper"  # ADR-167's, kept and read


def _files(d: Path) -> dict[str, bytes]:
    return {str(p.relative_to(d)): p.read_bytes() for p in sorted(d.rglob("*")) if p.is_file()}


def test_the_zip_set_group_is_set_at_the_desk_without_an_export(app: Any, tmp_path: Path) -> None:
    """Rens, 4 Dec 2026: the group as a dropdown on the Desk card. It writes cover.json alone:
    cut.dxf, finished.json and the Desk approval stay; the Desk's history says who set it."""
    rick, vera, vic, bench = (login(app, u) for u in ("rick", "vera", "vic", "bench"))
    d = tmp_path / "data/models/box-z"
    assert vera.put("/api/models/box-z/open-sides",
                    json={"sides": ["skirt-left"], "run": False}).status_code == 200  # fmt: skip
    (d / "cut.dxf").write_text("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n")
    r = rick.post("/api/desk/box-z", json={"action": "approve"})
    assert r.status_code == 200, r.text
    assert rick.get("/api/desk/box-z").json()["desk"]["status"] == "approved"
    card = vera.get("/api/desk/box-z").json()
    assert card["zip"] == {"sides": ["skirt-left"], "groups": [], "group": ""}
    assert card["can_set_group"]
    assert vic.get("/api/desk/box-z").json()["can_set_group"] is False
    assert vera.get("/api/desk/plain").json()["zip"] is None  # no open sides: no box
    assert vera.get("/api/zip-groups").json() == {"groups": [], "can_set": True}
    before = _files(d)
    url = "/api/models/box-z/zip-group"
    assert vic.put(url, json={"group": "aspen"}).status_code == 403
    assert bench.put(url, json={"group": "aspen"}).status_code == 403  # not on its allow-list
    assert bench.get("/api/zip-groups").status_code == 403
    assert vera.put(url, json={"group": "bad/name"}).status_code == 400
    r = rick.put(url, json={"group": "Aspen Lounge"})  # an approver (an admin)
    assert r.status_code == 200, r.text
    assert r.json() == {"model_id": "box-z", "group": "aspen-lounge",
                        "groups": ["aspen-lounge"], "was": ""}  # fmt: skip
    after = _files(d)
    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    assert changed == {"cover.json", "desk.json"}  # no export, cut.dxf untouched
    cover = json.loads(after["cover.json"])
    assert cover["parameters"]["features"] == {"connect_sides": "skirt-left"}
    assert cover["zip_groups"] == ["aspen-lounge"]
    assert cover["parameters"]["hull"] == {"top": "box"}
    card = vera.get("/api/desk/box-z").json()
    assert card["desk"]["status"] == "approved"  # the approval holds
    assert card["zip"]["group"] == "aspen-lounge"
    last = card["desk"]["history"][-1]
    assert last["action"] == "zip set group" and last["by"] == "Rick"
    assert last["text"] == "aspen-lounge (was none)"
    groups = vic.get("/api/zip-groups").json()
    assert groups == {"groups": [{"name": "aspen-lounge", "covers": 1}], "can_set": False}
    # the cover page's box: the group alone exports nothing either; the sides do
    r = vera.put("/api/models/box-z/open-sides",
                 json={"sides": ["skirt-left"], "group": "teak", "run": True})  # fmt: skip
    assert r.status_code == 200 and r.json()["job"] is None and r.json()["exported"] is False
    assert r.json()["group"] == "teak"
    assert vera.get("/api/desk/box-z").json()["desk"]["status"] == "approved"
    assert vera.put(url, json={"group": ""}).json()["was"] == "teak"
    cover = json.loads((d / "cover.json").read_text())
    assert cover["parameters"]["features"] == {"connect_sides": "skirt-left"}
    assert cover["zip_groups"] == []


def _cover(d: Path) -> dict[str, Any]:
    return json.loads((d / "cover.json").read_text())


def _approved_with_open_sides(app: Any, tmp_path: Path) -> tuple[TestClient, Path]:
    rick = login(app, "rick")
    d = tmp_path / "data/models/box-z"
    assert rick.put("/api/models/box-z/open-sides",
                    json={"sides": ["skirt-left"], "run": False}).status_code == 200  # fmt: skip
    (d / "cut.dxf").write_text("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n")
    assert rick.post("/api/desk/box-z", json={"action": "approve"}).status_code == 200
    return rick, d


def test_a_cover_has_a_list_of_zip_set_groups_saved_without_an_export(
    app: Any, tmp_path: Path
) -> None:
    """Multi-family (7 Dec 2026): one product sold as Aspen/Kota/Portofino is in each of those
    groups. PUT zip-groups replaces the whole list (add, remove, clear), as slugs; it writes
    cover.json alone, so cut.dxf, finished.json, pattern.json and the approval stay."""
    rick, d = _approved_with_open_sides(app, tmp_path)
    vera, vic, bench = (login(app, u) for u in ("vera", "vic", "bench"))
    url = "/api/models/box-z/zip-groups"
    before = {n: (d / n).read_bytes() for n in ("cut.dxf", "finished.json", "pattern.json")}
    # rights: editors, admins and approvers; never a viewer or the workshop
    assert vic.put(url, json={"groups": ["aspen"]}).status_code == 403
    assert bench.put(url, json={"groups": ["aspen"]}).status_code == 403
    # bad input: a slash is two groups (given as two), more than 20, not a list
    bad = vera.put(url, json={"groups": ["Aspen/Kota"]})
    assert bad.status_code == 400 and "letters, digits and dashes" in bad.json()["detail"]
    many = vera.put(url, json={"groups": [f"g{i}" for i in range(21)]})
    assert many.status_code == 400 and "at most 20" in many.json()["detail"]
    assert vera.put(url, json={"groups": "aspen"}).status_code == 422
    assert vera.put(url, json={}).status_code == 422
    assert "zip_groups" not in _cover(d)  # nothing written by a refusal
    # add three (typed loosely: slugs, in order, no repeats)
    r = vera.put(url, json={"groups": ["Aspen", "kota", " ASPEN ", "Porto Fino"]})
    assert r.status_code == 200, r.text
    assert r.json() == {"model_id": "box-z", "groups": ["aspen", "kota", "porto-fino"],
                        "group": "aspen", "was": []}  # fmt: skip
    assert _cover(d)["zip_groups"] == ["aspen", "kota", "porto-fino"]
    # remove one: the others stay, nothing replaced
    r = vera.put(url, json={"groups": ["aspen", "porto-fino"]})
    assert r.json()["groups"] == ["aspen", "porto-fino"]
    assert r.json()["was"] == ["aspen", "kota", "porto-fino"]
    # every reader: open sides, the Desk card, the scan
    got = vic.get("/api/models/box-z/open-sides").json()
    assert got["groups"] == ["aspen", "porto-fino"] and got["group"] == "aspen"
    card = vic.get("/api/desk/box-z").json()
    assert card["zip"] == {"sides": ["skirt-left"], "groups": ["aspen", "porto-fino"],
                           "group": "aspen"}  # fmt: skip
    assert card["desk"]["status"] == "approved"  # the approval holds
    texts = [h["text"] for h in card["desk"]["history"] if h["action"] == "zip set group"]
    assert texts == ["aspen, kota, porto-fino (was none)",
                     "aspen, porto-fino (was aspen, kota, porto-fino)"]  # fmt: skip
    assert card["desk"]["history"][-1]["by"] == "Vera"
    # the same list again writes nothing and notes nothing
    stamp = (d / "cover.json").stat().st_mtime_ns
    assert vera.put(url, json={"groups": ["aspen", "porto-fino"]}).status_code == 200
    assert (d / "cover.json").stat().st_mtime_ns == stamp
    notes = vic.get("/api/desk/box-z").json()["desk"]["history"]
    assert len(notes) == len(card["desk"]["history"])
    # clear: an empty list, kept as such
    r = rick.put(url, json={"groups": []})
    assert r.json()["groups"] == [] and r.json()["group"] == ""
    assert _cover(d)["zip_groups"] == []
    assert vic.get("/api/desk/box-z").json()["desk"]["status"] == "approved"
    assert {n: (d / n).read_bytes() for n in before} == before  # byte for byte


def test_a_legacy_cover_reads_its_one_group_and_moves_to_the_list_on_its_next_save(
    app: Any, tmp_path: Path
) -> None:
    """No eager migration: an old cover.json keeps `features.connect_group` until its groups
    are saved; then `zip_groups` is written and the scalar dropped, in the same write."""
    vera, vic = login(app, "vera"), login(app, "vic")
    d = tmp_path / "data/models/box-z"
    doc = _cover(d)
    doc["parameters"]["features"] = {"connect_sides": "skirt-left", "connect_group": "aspen"}
    (d / "cover.json").write_text(json.dumps(doc))
    got = vic.get("/api/models/box-z/open-sides").json()
    assert got["groups"] == ["aspen"] and got["group"] == "aspen"
    assert vic.get("/api/desk/box-z").json()["zip"]["groups"] == ["aspen"]
    r = vera.put("/api/models/box-z/zip-groups", json={"groups": ["aspen", "kota"]})
    assert r.status_code == 200 and r.json()["was"] == ["aspen"]
    doc = _cover(d)
    assert doc["zip_groups"] == ["aspen", "kota"]
    assert doc["parameters"]["features"] == {"connect_sides": "skirt-left"}  # no dual write
    assert doc["parameters"]["hull"] == {"top": "box"} and doc["notes"] == "box-z: x"
    # the list wins over a scalar written back by hand, even when empty
    doc["parameters"]["features"]["connect_group"] = "teak"
    doc["zip_groups"] = []
    (d / "cover.json").write_text(json.dumps(doc))
    assert vic.get("/api/models/box-z/open-sides").json()["groups"] == []
    assert vic.get("/api/zip-groups").json()["groups"] == []


def test_the_group_scan_counts_list_and_legacy_covers_alike(app: Any, tmp_path: Path) -> None:
    vera, vic = login(app, "vera"), login(app, "vic")
    models = tmp_path / "data/models"
    assert vera.put("/api/models/box-z/zip-groups",
                    json={"groups": ["aspen", "kota"]}).status_code == 200  # fmt: skip
    doc = _cover(models / "plain")
    doc["parameters"]["features"] = {"connect_group": "kota"}  # a legacy cover
    (models / "plain" / "cover.json").write_text(json.dumps(doc))
    got = vic.get("/api/zip-groups").json()
    assert got == {"groups": [{"name": "aspen", "covers": 1}, {"name": "kota", "covers": 2}],
                   "can_set": False}  # fmt: skip
    assert login(app, "bench").get("/api/zip-groups").status_code == 403


def test_the_deprecated_single_group_never_collapses_a_list(app: Any, tmp_path: Path) -> None:
    """PUT zip-group (old clients) still replaces a cover's one group, but is refused on a
    cover with more than one; open-sides takes `groups` or the old `group`, not both."""
    vera = login(app, "vera")
    d = tmp_path / "data/models/box-z"
    old, new = "/api/models/box-z/zip-group", "/api/models/box-z/zip-groups"
    sides = "/api/models/box-z/open-sides"
    r = vera.put(old, json={"group": "Aspen"})
    assert r.json() == {"model_id": "box-z", "group": "aspen", "groups": ["aspen"], "was": ""}
    assert vera.put(old, json={"group": "teak"}).json()["was"] == "aspen"  # one replaces one
    assert vera.put(old, json={"group": "a/b"}).status_code == 400
    assert vera.put(new, json={"groups": ["teak", "rattan"]}).status_code == 200
    for body in ({"group": "aspen"}, {"group": ""}):
        r = vera.put(old, json=body)
        assert r.status_code == 409 and "2 zip-set groups" in r.json()["detail"], r.text
    assert _cover(d)["zip_groups"] == ["teak", "rattan"]
    # open-sides: both at once is a 400; an old client's first group back is no change; another
    both = {"sides": ["skirt-left"], "group": "teak", "groups": ["teak"], "run": False}
    assert vera.put(sides, json=both).status_code == 400
    r = vera.put(sides, json={"sides": ["skirt-left"], "group": "teak", "run": False})
    assert r.status_code == 200 and r.json()["groups"] == ["teak", "rattan"]
    r = vera.put(sides, json={"sides": ["skirt-left"], "group": "aspen", "run": False})
    assert r.status_code == 409 and _cover(d)["zip_groups"] == ["teak", "rattan"]
    r = vera.put(sides, json={"sides": ["skirt-left"], "groups": ["kota", "teak"], "run": True})
    assert r.status_code == 200 and r.json()["groups"] == ["kota", "teak"]
    assert r.json()["group"] == "kota" and r.json()["job"] is None  # the sides stayed: no export
    assert vera.put(sides, json={"sides": [], "groups": ["x/y"], "run": False}).status_code == 400


def _held_read(monkeypatch: pytest.MonkeyPatch) -> tuple[threading.Event, threading.Event]:
    """open_sides' cover.json read made to wait, the first time, until released: the first
    writer is then inside its read-modify-write while a second one starts (no timing luck)."""
    from coverapi import open_sides

    inside, release = threading.Event(), threading.Event()
    real = open_sides._read

    def held(path: Path) -> dict[str, Any]:
        doc = real(path)
        if path.name == "cover.json" and not inside.is_set():
            inside.set()
            release.wait(5)
        return doc

    monkeypatch.setattr(open_sides, "_read", held)
    return inside, release


def _in_thread(fn: Any) -> tuple[threading.Thread, list[Any]]:
    out: list[Any] = []

    def run() -> None:
        try:
            out.append(fn())
        except Exception as e:  # the test reads what happened
            out.append(e)

    t = threading.Thread(target=run)
    t.start()
    return t, out


def test_two_cover_json_saves_at_once_keep_both_changes(
    app: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex review (7 Dec 2026): a groups save and a sides save of one cover run one after
    the other under the cover's lock, each on the other's result, through a temp file of its
    own; every other field of cover.json stays."""
    from coverapi import open_sides

    d = tmp_path / "data/models/box-z"
    assert "zip_groups" not in _cover(d)
    inside, release = _held_read(monkeypatch)
    a, got_a = _in_thread(lambda: open_sides.save_cover(d, "Vera", groups=["aspen", "kota"]))
    assert inside.wait(5)
    b, got_b = _in_thread(lambda: open_sides.save_cover(d, "Rick", sides=["skirt-left"]))
    b.join(0.3)
    assert b.is_alive()  # the second waits for the first's lock
    release.set()
    a.join(5)
    b.join(5)
    assert got_a == [[]] and got_b == [["aspen", "kota"]]  # b read a's result
    doc = _cover(d)
    assert doc["zip_groups"] == ["aspen", "kota"]
    assert doc["parameters"]["features"]["connect_sides"] == "skirt-left"
    assert doc["parameters"]["hull"] == {"top": "box"} and doc["notes"] == "box-z: x"
    assert not [p.name for p in d.iterdir() if p.name.endswith(".tmp")]  # no temp file left


def test_the_deprecated_group_guard_reads_under_the_lock(
    app: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An old client's single group arriving while a list is being saved: it waits, sees the
    list (two groups) and is refused, instead of collapsing it to one."""
    from coverapi import open_sides
    from fastapi import HTTPException

    d = tmp_path / "data/models/box-z"
    inside, release = _held_read(monkeypatch)
    a, got_a = _in_thread(lambda: open_sides.save_cover(d, "Vera", groups=["teak", "rattan"]))
    assert inside.wait(5)
    b, got_b = _in_thread(lambda: open_sides.save_cover(d, "Old", group="aspen"))
    b.join(0.3)
    assert b.is_alive()
    release.set()
    a.join(5)
    b.join(5)
    assert isinstance(got_b[0], HTTPException) and got_b[0].status_code == 409
    assert _cover(d)["zip_groups"] == ["teak", "rattan"]
    # many writers at once, groups and sides alternating: the last of each wins, nothing lost
    monkeypatch.undo()
    threads = [
        _in_thread(lambda i=i: open_sides.save_cover(d, "Vera", groups=["teak", f"g{i}"]))[0]
        if i % 2
        else _in_thread(lambda: open_sides.save_cover(d, "Rick", sides=["skirt-left"]))[0]
        for i in range(16)
    ]  # fmt: skip
    for t in threads:
        t.join(5)
    doc = _cover(d)
    assert doc["zip_groups"][0] == "teak" and len(doc["zip_groups"]) == 2
    assert doc["parameters"]["features"]["connect_sides"] == "skirt-left"
    assert doc["parameters"]["hull"] == {"top": "box"} and doc["notes"] == "box-z: x"
    assert not [p.name for p in d.iterdir() if p.name.endswith(".tmp")]


def test_a_parameter_save_keeps_the_groups_and_a_group_save_the_parameters(
    app: Any, tmp_path: Path
) -> None:
    """Codex review (7 Dec 2026): every writer of cover.json keeps what it does not change.
    The model's settings (PUT parameters) leave `zip_groups`; a group save leaves the
    settings; a Desk correction's settings leave both."""
    from coverapi import desk

    rick = login(app, "rick")
    d = tmp_path / "data/models/box-z"
    assert rick.put("/api/models/box-z/zip-groups",
                    json={"groups": ["aspen", "kota"]}).status_code == 200  # fmt: skip
    r = rick.put("/api/models/box-z/parameters", json={"values": {"hull.clearance_mm": 15}})
    assert r.status_code == 200
    doc = _cover(d)
    assert doc["zip_groups"] == ["aspen", "kota"] and doc["notes"] == "box-z: x"
    assert doc["parameters"]["hull"]["clearance_mm"] == 15
    r = rick.put("/api/models/box-z/zip-groups", json={"groups": ["teak"]})
    assert r.json()["groups"] == ["teak"] and r.json()["was"] == ["aspen", "kota"]
    doc = _cover(d)
    assert doc["zip_groups"] == ["teak"] and doc["parameters"]["hull"]["clearance_mm"] == 15
    desk._set_params(d, {"hull.bridge_gap_mm": 80})
    doc = _cover(d)
    assert doc["zip_groups"] == ["teak"] and doc["notes"] == "box-z: x"
    assert doc["parameters"]["hull"] == {"clearance_mm": 15, "bridge_gap_mm": 80}
    assert not [p.name for p in d.iterdir() if p.name.endswith(".tmp")]


def _held_cover_read(
    monkeypatch: pytest.MonkeyPatch, module: Any, attr: str
) -> tuple[threading.Event, threading.Event]:
    """`module.attr` (a reader of cover.json) made to wait the first time, as `_held_read`."""
    inside, release = threading.Event(), threading.Event()
    real = getattr(module, attr)

    def held(path: Path) -> Any:
        doc = real(path)
        if path.name == "cover.json" and not inside.is_set():
            inside.set()
            release.wait(5)
        return doc

    monkeypatch.setattr(module, attr, held)
    return inside, release


def test_every_cover_json_writer_waits_for_the_covers_one_lock(
    app: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex review (7 Dec 2026): the settings save (coverapi/store.py), a Desk correction's
    settings (desk._set_params) and the zip-set groups share one lock per cover
    (coverapi/cover_file.py): a writer that starts while another is inside its
    read-modify-write waits, then works on its result; neither change is lost."""
    from coverapi import desk, open_sides, store

    d = tmp_path / "data/models/box-z"
    st = app.state.store

    def race(held: tuple[threading.Event, threading.Event], first: Any, second: Any) -> None:
        inside, release = held
        a, got_a = _in_thread(first)
        assert inside.wait(5)
        b, got_b = _in_thread(second)
        b.join(0.3)
        assert b.is_alive()  # the second waits for the first's lock
        release.set()
        a.join(5)
        b.join(5)
        assert not any(isinstance(x, Exception) for x in got_a + got_b), (got_a, got_b)
        monkeypatch.undo()

    # a settings save inside, a group save waits
    race(_held_cover_read(monkeypatch, store, "_read"),
         lambda: st.save_parameters("box-z", {"hull.clearance_mm": 15}),
         lambda: open_sides.save_cover(d, "Vera", groups=["aspen"]))  # fmt: skip
    doc = _cover(d)
    assert doc["zip_groups"] == ["aspen"] and doc["parameters"]["hull"]["clearance_mm"] == 15
    # a group save inside, a settings save waits
    race(_held_cover_read(monkeypatch, open_sides, "_read"),
         lambda: open_sides.save_cover(d, "Vera", groups=["aspen", "kota"]),
         lambda: st.save_parameters("box-z", {"hull.clearance_mm": 25}))  # fmt: skip
    doc = _cover(d)
    assert doc["zip_groups"] == ["aspen", "kota"]
    assert doc["parameters"]["hull"]["clearance_mm"] == 25
    # a Desk correction's settings inside, a group save waits
    race(_held_cover_read(monkeypatch, desk, "read_cover"),
         lambda: desk._set_params(d, {"hull.bridge_gap_mm": 80}),
         lambda: open_sides.save_cover(d, "Rick", groups=["teak"]))  # fmt: skip
    doc = _cover(d)
    assert doc["zip_groups"] == ["teak"]
    assert doc["parameters"]["hull"] == {"clearance_mm": 25, "bridge_gap_mm": 80}
    assert not [p.name for p in d.iterdir() if p.name.endswith(".tmp")]


# ---- Desk-first (7 Dec 2026): the Desk card is where the open sides are chosen ----------------


def _jobs(app: Any, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Every job the open-sides route submits, its steps; none runs."""
    seen: list[list[str]] = []

    def fake(spec: Any) -> dict[str, Any]:
        seen.append(list(spec.steps))
        steps = [{"name": s, "status": "waiting", "log": ""} for s in spec.steps]
        return {"id": f"j{len(seen)}", "model_id": spec.model_id, "status": "queued",
                "steps": steps}  # fmt: skip

    monkeypatch.setattr(app.state.jobs, "submit", fake)
    return seen


def test_a_flattened_cover_without_open_sides_offers_its_walls_on_the_desk_card(
    app: Any, tmp_path: Path
) -> None:
    """drawing-s34: pattern and finished, no connect_sides. The card keeps `zip` null (old
    clients) and says `zip_available`, so the Desk shows the walls to choose. Every role reads
    the card; the workshop never needs the open-sides route (it is refused)."""
    d = tmp_path / "data/models/box-z"
    assert "features" not in _cover(d)["parameters"]
    for user in ("rick", "vera", "vic", "bench"):
        c = login(app, user)
        r = c.get("/api/desk/box-z")
        assert r.status_code == 200, (user, r.text)
        card = r.json()
        assert card["zip"] is None and card["zip_available"] is True, user
        assert card["can_set_group"] is (user in ("rick", "vera")), user
    vic, bench = login(app, "vic"), login(app, "bench")
    assert bench.get("/api/models/box-z/open-sides").status_code == 403
    got = vic.get("/api/models/box-z/open-sides").json()  # a viewer sees, never saves
    assert got["sides"] == [] and got["can_edit"] is False
    assert {p["name"] for p in got["pieces"] if not p["why_not"]} == {"skirt-left", "skirt-front"}
    assert "hem" in {p["name"]: p["why_not"] for p in got["pieces"]}["top"]
    put = vic.put("/api/models/box-z/open-sides", json={"sides": ["skirt-left"]})
    assert put.status_code == 403
    # not in the queue: the card alone resolves it
    queue = login(app, "vera").get("/api/desk").json()
    assert all("zip_available" not in item for item in queue["items"])


def test_no_wall_to_choose_without_a_readable_pattern_or_an_eligible_piece(
    app: Any, tmp_path: Path
) -> None:
    vera = login(app, "vera")
    d = tmp_path / "data/models/plain"
    assert vera.get("/api/desk/plain").json()["zip_available"] is True
    pattern = json.loads((d / "pattern.json").read_text())
    (d / "pattern.json").unlink()  # not flattened
    card = vera.get("/api/desk/plain").json()
    assert card["zip"] is None and card["zip_available"] is False
    from coverapi.open_sides import zip_available

    # unreadable, empty or odd: nothing offered (the function itself; other card readers of
    # pattern.json are not this test's subject)
    odd: list[Any] = [[], "x", ["x", 3], [{"name": "a"}]]
    for bad in ["{not json", *(json.dumps({"panels": p}) for p in odd)]:
        (d / "pattern.json").write_text(bad)
        assert zip_available(d) is False, bad
    (d / "pattern.json").write_text(json.dumps({"panels": []}))
    assert vera.get("/api/desk/plain").json()["zip_available"] is False
    # pieces, none of them a wall that may open (the top alone)
    top = [p for p in pattern["panels"] if p["name"] == "top"]
    (d / "pattern.json").write_text(json.dumps({**pattern, "panels": top}))
    card = vera.get("/api/desk/plain").json()
    assert card["zip"] is None and card["zip_available"] is False


def test_a_side_chosen_at_the_desk_exports_once_and_keeps_the_groups(
    app: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Desk sends {sides, run: true} without groups: the zip-set groups stay as they are;
    only a real change of the sides submits an export; the groups alone never do."""
    seen = _jobs(app, monkeypatch)
    vera = login(app, "vera")
    d = tmp_path / "data/models/box-z"
    url = "/api/models/box-z/open-sides"
    assert vera.put("/api/models/box-z/zip-groups",
                    json={"groups": ["aspen", "kota"]}).status_code == 200  # fmt: skip
    assert seen == []  # the groups alone: no export
    r = vera.put(url, json={"sides": ["skirt-left"], "run": True})
    assert r.status_code == 200, r.text
    assert r.json()["exported"] is True and r.json()["job"]["status"] == "queued"
    assert r.json()["groups"] == ["aspen", "kota"]
    assert seen == [["export"]]
    cover = _cover(d)
    assert cover["parameters"]["features"] == {"connect_sides": "skirt-left"}
    assert cover["zip_groups"] == ["aspen", "kota"]
    assert cover["parameters"]["hull"] == {"top": "box"}
    # the same sides again (in another order too): no change, no export
    again = vera.put(url, json={"sides": [" skirt-left "], "run": True})
    assert again.status_code == 200 and again.json()["exported"] is False
    assert again.json()["job"] is None and seen == [["export"]]
    assert vera.put("/api/models/box-z/zip-groups", json={"groups": ["kota"]}).status_code == 200
    assert seen == [["export"]]
    # the configured cover stays offered on the card, its sides and groups read back
    card = vera.get("/api/desk/box-z").json()
    assert card["zip"] == {"sides": ["skirt-left"], "groups": ["kota"], "group": "kota"}
    assert card["zip_available"] is True
    got = vera.get(url).json()
    assert got["sides"] == ["skirt-left"] and got["can_edit"] is True
    assert {p["name"]: p["why_not"] for p in got["pieces"]}["skirt-left"] == ""
    # a second wall: a change, one more export
    r = vera.put(url, json={"sides": ["skirt-left", "skirt-front"], "run": True})
    assert r.json()["exported"] is True and seen == [["export"], ["export"]]
    assert _cover(d)["zip_groups"] == ["kota"]


def test_a_chosen_side_that_can_no_longer_open_stays_visible_and_can_be_dropped(
    app: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new cut can make a chosen wall ineligible (here: a second hem edge). The card still
    shows the zip set (its `zip`, even with nothing eligible left), the open-sides route names
    the side and why, and a save without it is accepted and exports (the side was dropped)."""
    seen = _jobs(app, monkeypatch)
    vera = login(app, "vera")
    d = tmp_path / "data/models/box-z"
    url = "/api/models/box-z/open-sides"
    assert vera.put(url, json={"sides": ["skirt-left"], "run": False}).status_code == 200
    pattern = json.loads((d / "pattern.json").read_text())
    for p in pattern["panels"]:
        if p["name"] in ("skirt-left", "skirt-front"):
            p["edges"][2]["kind"] = "hem"  # its top edge a hem too: no longer a wall
    (d / "pattern.json").write_text(json.dumps(pattern))
    card = vera.get("/api/desk/box-z").json()
    assert card["zip"]["sides"] == ["skirt-left"]  # still shown: the panel stays
    assert card["zip_available"] is False
    got = vera.get(url).json()
    assert got["sides"] == ["skirt-left"]
    assert "hem edges" in {p["name"]: p["why_not"] for p in got["pieces"]}["skirt-left"]
    # saving it again is refused (it cannot open); saving without it drops it
    bad = vera.put(url, json={"sides": ["skirt-left"], "run": True})
    assert bad.status_code == 400 and "skirt-left cannot open" in bad.json()["detail"]
    r = vera.put(url, json={"sides": [], "run": True})
    assert r.status_code == 200 and r.json()["exported"] is True and seen == [["export"]]
    assert "features" not in _cover(d)["parameters"]
    assert vera.get("/api/desk/box-z").json()["zip"] is None


def test_the_desk_card_embeds_the_open_sides_editor_and_the_cover_page_reads_it() -> None:
    """The web app's wiring (source checks; the browser run is apps/web/e2e/desk_zip_panel.py):
    the card shows the panel when a side is configured or a wall may open, reuses the Open
    sides box (no second persistence), follows the export job; the workshop never loads the
    open-sides route; the cover page shows the box read-only with a link to the Desk."""
    web = Path(__file__).resolve().parents[3] / "apps/web/src"
    desk = (web / "Desk.tsx").read_text(encoding="utf-8")
    flat = " ".join(desk.split())
    assert "{(card.zip || card.zip_available || !!zipTrack || zipStarting) && (" in flat
    assert "canLoad={!workshopLogin}" in desk
    assert "onJob={onZipJob}" in desk and "deskZipJobs.tick()" in desk
    sides = (web / "OpenSides.tsx").read_text(encoding="utf-8")
    panel = sides[sides.index("export function DeskZipPanel") :]
    assert "<OpenSides" in panel and "embedded" in panel and "{canLoad ? (" in panel
    assert "fetch(" not in panel  # every request is the box's own
    assert "body: JSON.stringify({ sides: chosen, run: true })" in sides  # never groups
    assert "const usable = usableSides(d.sides, d.pieces);" in sides
    assert "setChosen(usable);" in sides
    app_src = (web / "App.tsx").read_text(encoding="utf-8")
    box = app_src[app_src.index("<OpenSides") :][:200]
    assert "readOnly" in box and "deskLink={deskHref(id)}" in box


def test_each_open_sides_zipper_in_3d_for_viewers_and_the_workshop(
    app: Any, tmp_path: Path
) -> None:
    """zippers.json (owner, 10 Dec 2026; ADR-180): where each open side's zipper runs on the
    cover, for the 3D view of the cover page and the Desk card. Not a cut file: viewers and the
    workshop read it (finished.json stays closed to them); no outline at scale in it."""
    vera, vic, bench = login(app, "vera"), login(app, "vic"), login(app, "bench")
    models = tmp_path / "data/models"
    for src, dst in (("box-z", "box-y"), ("plain", "plain-y")):  # a cover page's summary
        shutil.copytree(models / src, models / dst)
        (models / dst / "pattern.json").unlink()
    assert "zippers.json" in vic.get("/api/models/box-y").json()["files"]
    assert "zippers.json" not in vic.get("/api/models/plain-y").json()["files"]
    url = "/api/models/box-z/files/zippers.json"
    for who in (vera, vic, bench):
        r = who.get(url)
        assert r.status_code == 200, r.text
    assert vic.get("/api/models/box-z/files/finished.json").status_code == 403
    doc = vic.get(url).json()
    assert "cut_mm" not in json.dumps(doc) and "profile_mm" not in json.dumps(doc)
    # skirt-left from the export made before 10 Dec 2026: its run from the 3D pieces; skirt-right
    # is not among them, said so
    [z] = doc["zippers"]
    x0, y0, y1 = -W / 2 - C, -D / 2 - C, D / 2 + C
    run = np.asarray(z["run_3d_mm"])
    assert z["piece"] == "skirt-left" and z["source"] == "panels"
    assert z["length_3d_mm"] == pytest.approx(2 * H + D + 2 * C)
    assert np.allclose(run[:, 0], x0)
    # from the hem's end at plan_mm[1], over the top, to its start
    assert list(run[0]) == pytest.approx([x0, y0, 0.0])
    assert list(run[-1]) == pytest.approx([x0, y1, 0.0])
    assert run[:, 2].max() == pytest.approx(H)
    assert any("skirt-right" in w for w in doc["warnings"])
    assert (tmp_path / "data/models/box-z/zippers.json").is_file()
    assert vic.get("/api/models/plain/files/zippers.json").json()["zippers"] == []
    # one left on disk (asked for by a stale page, or from before its open sides went) is not
    # offered: only an export with open sides lists it
    shutil.copy(models / "plain/zippers.json", models / "plain-y/zippers.json")
    assert "zippers.json" not in vic.get("/api/models/plain-y").json()["files"]


def test_a_zip_set_in_3d_places_each_cover_as_the_plan_does(app: Any, tmp_path: Path) -> None:
    """POST /api/arrangements/zip3d (ADR-181): each member's furniture and cover files with the
    4x4 that places them; a member turned and mirrored lands where the plan says (its open
    side's hem line on the plan's), the double zipper on the joint along the open side's own
    3D run (ADR-180), up the wall to the top and down."""
    vera, vic, bench = login(app, "vera"), login(app, "vic"), login(app, "bench")
    models = tmp_path / "data/models"
    _family(tmp_path, "box-z", ["box"])
    d = models / "box-z"
    (d / "panels.glb").write_bytes((d / "model.glb").read_bytes())  # a cover to show
    members = [{"model_id": "box-z"},
               {"model_id": "box-z", "x_mm": 400, "y_mm": -1500, "rot_deg": 90,
                "mirror": True}]  # fmt: skip
    snapped = vera.post("/api/arrangements/zip", json={"members": members, "attach": 1})
    assert snapped.status_code == 200, snapped.text
    members[1] = snapped.json()["member"]
    assert members[1]["mirror"] is True
    r = vera.post("/api/arrangements/zip3d", json={"members": members})
    assert r.status_code == 200, r.text
    got = r.json()
    assert [m["files"] for m in got["members"]] == [["model.glb", "panels.glb"]] * 2
    m1 = np.asarray(got["members"][1]["matrix"]).reshape(4, 4)
    plan = vera.post("/api/arrangements/zip", json={"members": members}).json()
    side = {(s["member"], s["piece"]): s for s in plan["open_sides"]}
    # box-z's skirt-left hem line, in its own GLB (metres, Y up), through member 1's 4x4
    x0, y0, y1 = -W / 2 - C, -D / 2 - C, D / 2 + C
    s = side[(1, "skirt-left")]
    for (x, y), want in (((x0, y1), "b"), ((x0, y0), "a")):  # mirrored: the line runs back
        p = m1 @ np.array([x / 1000, 0.0, -y / 1000, 1.0])
        assert [p[0] * 1000, -p[2] * 1000] == pytest.approx(s[want], abs=0.2)
        assert p[1] == pytest.approx(0.0, abs=1e-9)
    top = m1 @ np.array([0.0, H / 1000, 0.0, 1.0])  # the turn keeps it upright
    assert top[1] == pytest.approx(H / 1000)
    [z] = got["zippers"]
    c = plan["connections"][0]
    run = np.asarray(z["run_mm"])
    ends = {tuple(np.round(run[0][:2])), tuple(np.round(run[-1][:2]))}
    assert ends == {tuple(np.round([c["a"]["x_mm"], c["a"]["y_mm"]])),
                    tuple(np.round([c["b"]["x_mm"], c["b"]["y_mm"]]))}  # fmt: skip
    assert run[:, 2].max() == pytest.approx(H) and run[0][2] == pytest.approx(0.0)
    assert len(run) > 4  # the 3D run's points, not the profile's four corners
    # each member's other open side (skirt-right) is not among the 3D pieces: from its profile
    assert {(o["member"], o["piece"]) for o in got["open_sides"]} == {
        (0, "skirt-right"), (1, "skirt-right")}  # fmt: skip
    assert bench.post("/api/arrangements/zip3d", json={"members": members}).status_code == 403
    assert vic.post("/api/arrangements/zip3d", json={"members": members}).status_code == 403
    # a saved zip set: anyone who may view opens its 3D (GET), the workshop too (the Desk card)
    made = vera.post("/api/arrangements", json={"name": "Turned", "kind": "zip",
                                                "members": members})  # fmt: skip
    assert made.status_code == 200, made.text
    mid = made.json()["model_id"]
    for who in (vic, bench):
        saved = who.get(f"/api/arrangements/{mid}/zip3d")
        assert saved.status_code == 200, saved.text
        assert saved.json()["members"][1]["matrix"] == pytest.approx(got["members"][1]["matrix"])
    assert vic.get("/api/arrangements/arr-old/zip3d").status_code == 409  # one cover: its page
    # the Desk card of a member asks which saved zip sets it is in
    for who in (vic, bench):
        sets = who.get("/api/models/box-z/zip-sets")
        assert sets.status_code == 200, sets.text
        [one] = sets.json()["sets"]
        assert one["id"] == mid and one["name"] == "Turned" and len(one["members"]) == 2
        assert one["connections"] == 1
    assert vic.get("/api/models/plain/zip-sets").json() == {"sets": []}
    assert vic.get("/api/models/nothing-here/zip-sets").status_code == 404
