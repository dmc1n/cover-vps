"""An admin PUT with a body that is not JSON answers 400, never 500 (review L1)."""

from pathlib import Path
from typing import Any

import pytest
from coverapi.main import create_app
from fastapi.testclient import TestClient

PW = "a-long-admin-password"
ROUTES = ("/api/prices/draft", "/api/admin/shop/settings", "/api/admin/b2b/settings")


@pytest.fixture()
def admin(tmp_path: Path) -> Any:
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html>studio</html>")
    app = create_app(tmp_path / "data", web_dir=web, login_required=True)
    user = app.state.auth.add_user("rick", "Rick", "admin", "rick@example.com", True)
    app.state.auth.set_password(app.state.auth.invite(user.id), PW)
    c = TestClient(app, raise_server_exceptions=False)
    assert c.post("/api/auth/login", json={"username": "rick", "password": PW}).status_code == 200
    return c


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("body", [b"{not json", b"", b"\xff\xfe"])
def test_a_body_that_is_not_json_is_a_400(admin: Any, route: str, body: bytes) -> None:
    r = admin.put(route, content=body, headers={"content-type": "application/json"})
    assert r.status_code == 400, r.text


@pytest.mark.parametrize("route", ROUTES)
def test_json_that_is_not_an_object_is_still_a_400(admin: Any, route: str) -> None:
    assert admin.put(route, json=[1, 2]).status_code == 400
