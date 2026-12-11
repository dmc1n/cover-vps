"""Two approvals at the Desk (ADR-183; Rick, 11 Dec 2026, Rens's feedback): Rens and Wout both
approve the same cut, separately and in any order, before a cover is approved and its DXF
released. Another approver's approve is refused; a changed cut or a reject clears what was
there; shop orders and arrangements need both; an empty `desk.required_approvers` keeps one
approval, and a cover approved before stays approved."""

import json
from pathlib import Path
from typing import Any

import pytest
from coverapi import desk
from coverapi.main import create_app
from fastapi.testclient import TestClient
from test_desk_arrangements import _arrangement

USERS = (
    ("rick", "Rick", "admin"),
    ("rens", "Rens de Vries", "admin"),
    ("wout", "Wouter Bekkers", "admin"),
    ("vera", "Vera", "editor"),
)


def _secret(user: str) -> str:
    return f"a-long-secret-for-{user[::-1]}-9"


def _model(root: Path, name: str) -> Path:
    d = root / "models" / name
    d.mkdir(parents=True)
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "model_id": name,
                                              "status": "draft", "tags": ["drawing"]}))  # fmt: skip
    (d / "finished.json").write_text(json.dumps({"pieces": [
        {"name": "top", "quantity": 1, "size_mm": [1000, 800]}]}))  # fmt: skip
    (d / "cut.dxf").write_text("0\nEOF\n")
    return d


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture()
def app(root: Path) -> Any:
    a = create_app(root, login_required=True)
    auth = a.state.auth
    for user, name, role in USERS:
        u = auth.add_user(user, name, role, f"{user}@example.com", False)
        auth.set_password(auth.invite(u.id), _secret(user))
    _model(root, "drawing-a")
    _arrangement(root, "arr-portofino", "Portofino chaise + 2-seater")
    return a


def login(app: Any, user: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": user, "password": _secret(user)})
    assert r.status_code == 200, r.text
    return c


DXF = "/api/models/drawing-a/files/cut.dxf"


def _approve(c: TestClient, mid: str = "drawing-a") -> Any:
    return c.post(f"/api/desk/{mid}", json={"action": "approve"})


@pytest.mark.parametrize("first,second", [("rens", "wout"), ("wout", "rens")])
def test_two_approvals_in_either_order(
    app: Any, root: Path, two_approvals: list[str], first: str, second: str
) -> None:
    a, b, vera = login(app, first), login(app, second), login(app, "vera")
    r = _approve(a)
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["status"] == "ai-checked" and "approved" not in st  # one alone: still waiting
    assert set(st["approvals"]) == {first}
    assert st["history"][-1]["partial"] is True and "waiting for" in st["history"][-1]["text"]
    assert vera.get(DXF).status_code == 403  # the DXF still waits
    assert not desk.dxf_allowed(root / "models/drawing-a", desk._settings())
    assert not (root / "models/drawing-a/approved").exists() or not any(
        (root / "models/drawing-a/approved").iterdir()
    )  # nothing stamped yet
    assert not (root / "regression" / "drawing-a.json").exists()  # no reference yet
    card = a.get("/api/desk/drawing-a").json()
    assert card["approved_by_me"] is True
    assert [(x["label"], x["ok"]) for x in card["approvals"]] == [
        ("Rens", first == "rens"), ("Wout", first == "wout")]  # fmt: skip
    q = vera.get("/api/desk").json()
    assert q["approval_needs"] == ["Rens", "Wout"] and q["approve_counts"] is False
    # the same person twice: refused, said why
    again = _approve(a)
    assert again.status_code == 409 and "you already approved" in again.json()["detail"]
    r = _approve(b)
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["status"] == "approved"
    assert st["approved"]["by"] == "Rens de Vries and Wouter Bekkers"  # the parameter's order
    assert st["approved"]["approvers"] == ["rens", "wout"]
    assert vera.get(DXF).status_code == 200
    assert vera.get("/api/desk/drawing-a").json()["approvals"] is None  # decided
    assert json.loads((root / "models/drawing-a/cover.json").read_text())["status"] == "checked"
    snap = json.loads((root / "regression" / "drawing-a.json").read_text())  # ADR-161
    assert snap["approved"]["by"] == "Rens de Vries and Wouter Bekkers"


def test_another_approver_is_refused_but_may_reject(app: Any, two_approvals: list[str]) -> None:
    rick = login(app, "rick")
    r = _approve(rick)
    assert r.status_code == 403
    assert r.json()["detail"].startswith("approval needs Rens and Wout")
    assert rick.get("/api/desk").json()["approve_counts"] is False
    assert login(app, "rens").get("/api/desk").json()["approve_counts"] is True
    r = rick.post("/api/desk/drawing-a", json={"action": "note", "text": "looks fine"})
    assert r.status_code == 200


def test_a_changed_cut_invalidates_a_partial_approval(
    app: Any, root: Path, two_approvals: list[str]
) -> None:
    rens, wout = login(app, "rens"), login(app, "wout")
    assert _approve(rens).status_code == 200
    (root / "models/drawing-a/cut.dxf").write_text("0\nSECTION\n0\nEOF\n")  # rebuilt
    card = wout.get("/api/desk/drawing-a").json()
    assert [x["ok"] for x in card["approvals"]] == [False, False]
    st = _approve(wout).json()
    assert st["status"] == "ai-checked" and set(st["approvals"]) == {"wout"}  # Rens's dropped
    st = _approve(rens).json()  # Rens looks again
    assert st["status"] == "approved"


def test_a_reject_clears_partial_approvals_and_undo_takes_one_back(
    app: Any, two_approvals: list[str]
) -> None:
    rens, wout, rick = login(app, "rens"), login(app, "wout"), login(app, "rick")
    assert _approve(rens).status_code == 200
    st = rick.post("/api/desk/drawing-a", json={"action": "reject", "reasons": ["size"]}).json()
    assert st["status"] == "rejected" and "approvals" not in st
    st = _approve(wout).json()
    assert st["status"] == "ai-checked" and set(st["approvals"]) == {"wout"}
    st = wout.post("/api/desk/drawing-a", json={"action": "undo"}).json()
    assert st["status"] == "rejected" and not st.get("approvals")
    # the completing approval undone: back to one of two
    _approve(wout)
    assert _approve(rens).json()["status"] == "approved"
    st = rens.post("/api/desk/drawing-a", json={"action": "undo"}).json()
    assert st["status"] == "ai-checked" and set(st["approvals"]) == {"wout"}


def test_an_order_needs_both(app: Any, root: Path, two_approvals: list[str]) -> None:
    d = _model(root, "order-7")
    desk.mark_order(d, 7, "Rick", root / "learning")
    rens, wout = login(app, "rens"), login(app, "wout")
    assert _approve(rens, "order-7").status_code == 200
    q = rens.get("/api/desk").json()["items"]
    first = q[0]
    assert first["id"] == "order-7" and first["order"]["order"] == 7  # still waiting, first
    assert [x["ok"] for x in first["approvals"]] == [True, False]
    assert not desk.state(d)["order"].get("approved")
    assert rens.get("/api/models/order-7/files/cut.dxf").status_code == 403
    st = _approve(wout, "order-7").json()
    assert st["status"] == "approved" and st["order"]["approved"]
    assert rens.get("/api/models/order-7/files/cut.dxf").status_code == 200


def test_an_arrangement_needs_both(app: Any, two_approvals: list[str]) -> None:
    vera, rens, wout = login(app, "vera"), login(app, "rens"), login(app, "wout")
    vera.post("/api/arrangements/arr-portofino/send")
    url = "/api/models/arr-portofino/files/cut.dxf"
    assert _approve(wout, "arr-portofino").json()["status"] == "ai-checked"
    assert vera.get(url).status_code == 403
    info = vera.get("/api/arrangements/arr-portofino").json()["desk"]
    assert [x["ok"] for x in info["approvals"]] == [False, True]
    assert _approve(rens, "arr-portofino").json()["status"] == "approved"
    assert vera.get(url).status_code == 200


def test_empty_parameter_keeps_one_approval(app: Any) -> None:
    # the tests' default (conftest.py): desk.required_approvers empty
    rick, vera = login(app, "rick"), login(app, "vera")
    q = rick.get("/api/desk").json()
    assert q["approval_needs"] == [] and q["approve_counts"] is True
    st = _approve(rick).json()
    assert st["status"] == "approved" and st["approved"]["by"] == "Rick"
    assert "approvals" not in st
    assert vera.get(DXF).status_code == 200


def test_a_cover_approved_before_stays_approved(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    rick = login(app, "rick")
    assert _approve(rick).json()["status"] == "approved"  # one approval, as before 11 Dec
    # now the two approvals apply: nothing to approve again, the DXF stays released
    monkeypatch.delenv("COVER_DEFAULTS")
    assert desk.required_approvers(desk._settings()) == ["rens", "wout"]
    vera = login(app, "vera")
    assert vera.get(DXF).status_code == 200
    assert vera.get("/api/desk/drawing-a").json()["status"] == "approved"
    r = _approve(login(app, "rens"))
    assert r.status_code == 409 and "already approved" in r.json()["detail"]
