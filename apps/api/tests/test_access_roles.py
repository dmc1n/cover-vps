"""Who may reach what (ADR-164, from the backend baseline of 1 Dec 2026): Shop → Orders' and
Requests' data only for admins; Send to production for editors too; viewers never get the
cutting file's drawing; the workshop login never gets a price from the public quote."""

import json
from pathlib import Path
from typing import Any

import pytest
from coverapi.main import create_app
from fastapi.testclient import TestClient

USERS = (("rick", "admin"), ("eddy", "editor"), ("vera", "viewer"), ("werk", "workshop"))


def _secret(user: str) -> str:
    return f"a-long-secret-for-{user[::-1]}-9"


@pytest.fixture()
def app(tmp_path: Path) -> Any:
    root = tmp_path / "data"
    a = create_app(root, login_required=True)
    for user, role in USERS:
        u = a.state.auth.add_user(user, user.title(), role, f"{user}@example.com", False)
        a.state.auth.set_password(a.state.auth.invite(u.id), _secret(user))
    d = root / "models" / "suns-chair"
    d.mkdir(parents=True)
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "model_id": "suns-chair"}))
    (d / "cut.svg").write_text("<svg/>")
    (d / "cut.dxf").write_text("0\nEOF\n")
    outline = {"pieces": [{"id": "P1", "cut_mm": [[0, 0], [1111.1, 0], [1111.1, 555.5]]}]}
    (d / "finished.json").write_text(json.dumps(outline))
    (d / "revisions" / "001").mkdir(parents=True)
    (d / "revisions" / "001" / "finished.json").write_text(json.dumps(outline))
    return a


def login(app: Any, user: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": user, "password": _secret(user)})
    assert r.status_code == 200, r.text
    return c


def test_orders_and_customer_answers_are_for_admins(app: Any) -> None:
    eddy, rick = login(app, "eddy"), login(app, "rick")
    for path in ("/api/admin/orders", "/api/admin/learning", "/api/admin/feedback"):
        assert eddy.get(path).status_code == 403, path
        assert rick.get(path).status_code == 200, path
    assert eddy.put("/api/admin/orders/1", json={"status": "sewn"}).status_code == 403


def test_editors_may_send_an_order_to_production(app: Any) -> None:
    """The front door lets an editor through to Send to production (no order 1 here: the
    route's own answer, not the front door's 403); a viewer stays out."""
    assert login(app, "eddy").post("/api/admin/orders/1/produce").status_code != 403
    assert login(app, "vera").post("/api/admin/orders/1/produce").status_code == 403
    assert login(app, "eddy").post("/api/admin/orders/1/producex").status_code == 403


def test_viewers_never_get_the_cutting_files_drawing(app: Any) -> None:
    assert login(app, "vera").get("/api/models/suns-chair/files/cut.svg").status_code == 403
    assert login(app, "eddy").get("/api/models/suns-chair/files/cut.svg").status_code == 200


def test_the_cut_outlines_in_finished_json_follow_the_cutting_files_rules(app: Any) -> None:
    """Security audit 9 Dec 2026: finished.json carries every piece's cut outline at scale. A
    viewer never gets it, the workshop only once the Desk approved the cut (as cut.svg and the
    cutting view); editors as before. Current file and kept revisions alike."""
    paths = ("/api/models/suns-chair/files/finished.json",
             "/api/models/suns-chair/revisions/1/finished.json")  # fmt: skip
    for path in paths:
        assert login(app, "vera").get(path).status_code == 403, path
        assert login(app, "werk").get(path).status_code == 403, path
        assert login(app, "eddy").get(path).status_code == 200, path


def test_the_workshop_gets_no_price_from_the_public_quote(app: Any) -> None:
    body = {"product": "sofa", "sizes": {"length_cm": 210}}
    assert login(app, "werk").post("/api/public/v1/quote", json=body).status_code == 403
    assert login(app, "werk").get("/api/public/v1/options").status_code == 403
    assert login(app, "eddy").get("/api/public/v1/options").status_code == 200


def test_the_workshop_gets_no_price_from_the_closed_shop_or_the_agent_api(app: Any) -> None:
    """Security audit 9 Dec 2026: before launch the shop and the agent API let any studio
    session through as a colleague, so the workshop got prices from /api/shop/quote and
    /api/v2/quote. The workshop is anonymous there now."""
    from coverapi.shop import SHOP_SETTING

    app.state.auth.set_setting(SHOP_SETTING, {"website_link": {"closed": True}})
    shop = {"product": "sofa", "sizes": {"length_cm": 210}}
    agent = {"kind": "sofa", "width": 200, "depth": 90, "height": 80, "front_height": 45}
    werk, eddy, anon = login(app, "werk"), login(app, "eddy"), TestClient(app)
    for client, want in ((anon, 403), (werk, 403), (eddy, 200)):
        assert client.post("/api/shop/quote", json=shop).status_code == want
    assert werk.post("/api/v2/quote", json=agent).status_code == anon.post(
        "/api/v2/quote", json=agent).status_code != 200  # fmt: skip
    assert eddy.post("/api/v2/quote", json=agent).status_code == 200


def test_approvers_are_editors_or_admins(app: Any) -> None:
    """Owner, 1 Dec 2026 (ADR-164): a viewer is never an approver, by flag or by name."""
    from coverapi import desk
    from coverapi.auth import AuthError

    auth = app.state.auth
    with pytest.raises(AuthError, match="editor or an admin"):
        auth.add_user("pia", "Pia", "viewer", None, True)
    eddy = next(u for u in auth.users() if u.username == "eddy")
    eddy = auth.update_user(eddy.id, {"can_approve": True})
    assert eddy.may("approve")
    assert not auth.update_user(eddy.id, {"role": "viewer"}).can_approve  # the flag goes
    with pytest.raises(AuthError, match="editor or an admin"):
        auth.update_user(eddy.id, {"can_approve": True})
    params = {"desk.approvers": "vera, eddy"}
    vera = next(u for u in auth.users() if u.username == "vera")
    assert not desk.approver(vera, params)
