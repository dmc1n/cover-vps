"""The marker in the studio (ADR-189): GET /api/models/{id}/marker draws the cover's pieces where
the nest laid them; viewers never get it (the cutting file's geometry, ADR-147); its DXF waits
for the Desk's approval like cut.dxf; a cover not nested yet is a 404 that says so."""

import json
from pathlib import Path
from typing import Any

import pytest
from coverapi.main import create_app
from coverengine.export import nest
from coverengine.params.registry import resolve_model
from fastapi.testclient import TestClient

PASSWORD = "a-long-admin-password"


def _rect(w: float, h: float) -> list[list[float]]:
    return [[0.0, 0.0], [w, 0.0], [w, h], [0.0, h]]


@pytest.fixture()
def app(tmp_path: Path) -> Any:
    a = create_app(tmp_path / "data", login_required=True)
    for name, role in (("rick", "admin"), ("vera", "viewer")):
        u = a.state.auth.add_user(name, name.title(), role, f"{name}@example.com", role == "admin")
        a.state.auth.set_password(a.state.auth.invite(u.id), PASSWORD)
    a.state.auth.set_setting("two_factor", False)
    d = a.state.store.models / "drawing-m1"
    d.mkdir(parents=True)
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "model_id": "drawing-m1"}))
    (d / "model.json").write_text(json.dumps({"size_mm": [1000, 800, 600]}))
    pieces = [
        {"name": "top", "cut_mm": _rect(1200.0, 800.0), "quantity": 1},
        {"name": "skirt", "cut_mm": _rect(1300.0, 400.0), "quantity": 2},
        {"name": "vent-membrane", "cut_mm": _rect(310.0, 280.0), "quantity": 2},
    ]
    for p in pieces:
        p.update(edges=[{"kind": "hem", "length_mm": 1000.0}], area_m2=0.5)
    (d / "finished.json").write_text(json.dumps({"pieces": pieces,
                                                 "sheet": {"roll_length_mm": 3000.0}}))  # fmt: skip
    return a


def _login(app: Any, name: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": name, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


def test_the_marker_draws_the_nested_pieces_and_its_dxf_waits_for_the_desk(app: Any) -> None:
    admin = _login(app, "rick")
    r = admin.get("/api/models/drawing-m1/marker")
    assert r.status_code == 404 and "not nested yet" in r.json()["detail"]
    d = app.state.store.models / "drawing-m1"
    nest.make(d, resolve_model(d), nest.cache_dir(app.state.store.models))
    doc = admin.get("/api/models/drawing-m1/marker").json()
    assert doc["engine"] == "sparrow" and doc["pieces"] == 3
    assert sorted(o["name"] for o in doc["outlines"]) == ["skirt", "skirt", "top"]
    assert all(len(o["points"]) == 4 for o in doc["outlines"])
    assert 0 < doc["length_mm"] <= 1200 + 2 * 1300 and doc["usable_mm"] > 0
    svg = admin.get("/api/models/drawing-m1/marker.svg")
    assert svg.status_code == 200 and svg.headers["content-type"].startswith("image/svg")
    # a drawing cover's DXF waits for the Desk (ADR-079): as cut.dxf
    assert admin.get("/api/models/drawing-m1/marker.dxf").status_code == 403
    assert admin.get("/api/models/drawing-m1/marker.pdf").status_code == 404
    # viewers never see the cutting file's geometry (ADR-147)
    viewer = _login(app, "vera")
    assert viewer.get("/api/models/drawing-m1/marker").status_code == 403
    assert viewer.get("/api/models/drawing-m1/marker.svg").status_code == 403
