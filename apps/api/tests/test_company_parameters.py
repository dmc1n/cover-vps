"""The company settings the owner changes himself (ADR-188): the round vent logo (ADR-190), set in
Settings -> Rules & defaults, kept in <data>/company-parameters.yaml, used by every cover on its
next export under the cover's own values; only an admin, only the listed keys, within limits."""

from pathlib import Path
from typing import Any

import pytest
from coverapi.main import create_app
from coverengine.params import company
from coverengine.params.registry import Registry, resolve_model
from fastapi.testclient import TestClient

PASSWORD = "a-long-admin-password"
W, H = "features.vent_logo_diameter_mm", "features.vent_logo_above_strip_mm"


@pytest.fixture()
def app(tmp_path: Path) -> Any:
    a = create_app(tmp_path / "data", login_required=True)
    for name, role in (("rick", "admin"), ("rens", "editor")):
        u = a.state.auth.add_user(name, name.title(), role, f"{name}@example.com", True)
        a.state.auth.set_password(a.state.auth.invite(u.id), PASSWORD)
    a.state.auth.set_setting("two_factor", False)
    return a


def _login(app: Any, name: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": name, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return c


def test_the_owner_sets_the_logo_size_and_clears_it_again(app: Any) -> None:
    admin = _login(app, "rick")
    rows = {r["key"]: r for r in admin.get("/api/admin/company-parameters").json()["settings"]}
    assert set(rows) == {W, H}
    assert rows[W]["value"] is None and rows[W]["default"] == 50
    assert rows[H]["max"] == 220 and rows[W]["max"] == 250  # inside the hood
    r = admin.put("/api/admin/company-parameters", json={W: 60, H: 25})
    assert r.status_code == 200, r.text
    rows = {x["key"]: x for x in r.json()["settings"]}
    assert rows[W]["value"] == 60 and rows[H]["value"] == 25
    root = app.state.store.root
    assert company.values(root) == {W: 60, H: 25}
    assert (root / company.HISTORY).read_text().count("\n") == 1
    r = admin.put("/api/admin/company-parameters", json={W: None})
    assert company.values(root) == {H: 25}


def test_only_an_admin_only_the_listed_keys_within_limits(app: Any) -> None:
    assert _login(app, "rens").get("/api/admin/company-parameters").status_code == 403
    assert TestClient(app).put("/api/admin/company-parameters", json={W: 100}).status_code == 401
    admin = _login(app, "rick")
    for body in ({H: 221}, {W: 5}, {W: "wide"}, {W: True}, {"hem.allowance_mm": 10},
                 {"hem.allowance_mm": None}, {}):  # fmt: skip
        r = admin.put("/api/admin/company-parameters", json=body)
        assert r.status_code == 400, body
    assert company.values(app.state.store.root) == {}


def test_every_cover_uses_it_under_its_own_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    data = tmp_path / "data"
    model = data / "models" / "m"
    model.mkdir(parents=True)
    (model / "cover.json").write_text(json.dumps({"format_version": 1, "model_id": "m"}))
    reg = Registry.load(None)
    monkeypatch.setenv("COVER_DATA_DIR", str(data))
    assert resolve_model(model, registry=reg)[W] == 50
    company.write(data, {W: 60}, "Rick")
    p = resolve_model(model, registry=reg)
    assert p[W] == 60 and p.source(W) != "default"
    # a cover's own value wins
    (model / "cover.json").write_text(
        json.dumps({"format_version": 1, "model_id": "m", "parameters": {W: 40}})
    )
    assert resolve_model(model, registry=reg)[W] == 40
    # without COVER_DATA_DIR (a hand-run CLI, a test) the file is never read
    monkeypatch.delenv("COVER_DATA_DIR")
    (model / "cover.json").write_text(json.dumps({"format_version": 1, "model_id": "m"}))
    assert resolve_model(model, registry=reg)[W] == 50
