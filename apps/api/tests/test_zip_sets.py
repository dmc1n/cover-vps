"""Zip sets in the studio (ADR-169): a cover's open sides set on its page (editors and admins),
a zip set made of covers with open sides (snapping, connections made by themselves, no cut file
of its own, not at the Desk), and its price. Old arrangements read as before."""

import json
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
    (d / "panels.json").write_text(json.dumps({"panels": [{"name": n} for n in names]}))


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
    assert cover["parameters"]["features"] == {"connect_sides": "skirt-left",
                                               "connect_group": "aspen"}  # fmt: skip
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


def test_a_zip_set_snaps_connects_and_is_kept_without_a_cover(app: Any, tmp_path: Path) -> None:
    vera = login(app, "vera")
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


def test_a_cover_added_to_a_zip_set_clicks_on_wherever_it_was_put(app: Any) -> None:
    vera = login(app, "vera")
    members = [{"model_id": "box-z"}, {"model_id": "box-z", "x_mm": 8000, "y_mm": 3000}]
    r = vera.post("/api/arrangements/zip", json={"members": members, "attach": 1})
    assert r.status_code == 200, r.text
    assert len(r.json()["connections"]) == 1 and r.json()["member"]["x_mm"] != 8000


def test_a_zip_sets_price_is_its_members_plus_the_double_zippers(app: Any) -> None:
    vera, vic = login(app, "vera"), login(app, "vic")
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
    assert card["zip"] == {"sides": ["skirt-left"], "group": ""} and card["can_set_group"]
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
    assert r.json() == {"model_id": "box-z", "group": "aspen-lounge", "was": ""}
    after = _files(d)
    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    assert changed == {"cover.json", "desk.json"}  # no export, cut.dxf untouched
    cover = json.loads(after["cover.json"])
    assert cover["parameters"]["features"] == {"connect_sides": "skirt-left",
                                               "connect_group": "aspen-lounge"}  # fmt: skip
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
    feats = json.loads((d / "cover.json").read_text())["parameters"]["features"]
    assert feats == {"connect_sides": "skirt-left"}
