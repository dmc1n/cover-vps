"""Configuration sharp edges (security review 10 Dec 2026, ADR-172): a setting that is slightly
off fails loudly, never silently open."""

from typing import Any

import pytest
from coverapi import main


def test_login_off_only_on_a_loopback_address(monkeypatch: pytest.MonkeyPatch) -> None:
    """F6: COVER_LOGIN=off makes every caller the local admin, so only on loopback."""
    monkeypatch.delenv("COVER_LOGIN", raising=False)
    assert main.login_required_for("0.0.0.0") is True  # the default: login on, any host
    monkeypatch.setenv("COVER_LOGIN", "on")
    assert main.login_required_for("0.0.0.0") is True
    monkeypatch.setenv("COVER_LOGIN", "off")
    for host in ("127.0.0.1", "::1", "[::1]", "localhost"):
        assert main.login_required_for(host) is False, host
    for host in ("0.0.0.0", "::", "192.168.1.5", "covers.suns.nu", ""):
        with pytest.raises(SystemExit, match="loopback"):
            main.login_required_for(host)


def test_the_served_app_refuses_login_off_on_an_open_host(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setenv("COVER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("COVER_WEB_DIR", str(tmp_path / "web"))
    monkeypatch.setenv("COVER_LOGIN", "off")
    monkeypatch.setenv("COVER_HOST", "0.0.0.0")  # noqa: S104 - the case under test
    with pytest.raises(SystemExit):
        main.default_app()
    assert not (tmp_path / "data").exists()  # refused before anything was made
    monkeypatch.setenv("COVER_HOST", "127.0.0.1")
    assert main.default_app() is not None


@pytest.fixture()
def env_file(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    from coverapi import security

    f = tmp_path / "deploy.env"
    monkeypatch.setattr(security, "_env_file", lambda: f)
    for name in ("TURNSTILE_SECRET_KEY", "TURNSTILE_SITE_KEY"):
        monkeypatch.delenv(name, raising=False)
    return f


def test_the_env_file_reads_the_usual_variants(env_file: Any) -> None:
    """F5: `export`, spaces around `=`, quotes and a BOM no longer read as "unset"."""
    from coverapi.security import env_entries, env_state, env_value

    env_file.write_text(
        "﻿A_KEY=one\n"
        "export B_KEY=two\n"
        "C_KEY = 'three'\n"
        '  D_KEY="four four"\n'
        "# E_KEY=commented\n"
        "F_KEY: five\n"
        "A_KEY=last wins\n",
        encoding="utf-8",
    )
    got = env_entries()
    assert got == {"A_KEY": "last wins", "B_KEY": "two", "C_KEY": "three", "D_KEY": "four four"}
    assert env_value("B_KEY") == "two"
    states = (env_state("C_KEY"), env_state("E_KEY"), env_state("F_KEY"))
    assert states == ("set", "missing", "unreadable")


def _only(auth: Any, key: str) -> list[dict[str, str]]:
    from coverapi import config_checks

    return [w for w in config_checks.warnings(auth) if w["key"] == f"config:{key}"]


def _app(tmp_path: Any, shop: dict[str, Any]) -> Any:
    from coverapi.main import create_app

    app = create_app(tmp_path / "data")
    app.state.auth.set_setting("shop", shop)
    return app


def test_turnstile_off_on_a_live_shop_is_an_error_on_the_admins_banner(
    tmp_path: Any, env_file: Any
) -> None:
    from coverapi import config_checks
    from fastapi.testclient import TestClient

    preview = _app(tmp_path / "a", {})
    assert _only(preview.state.auth, "turnstile") == []  # not live, nothing set: quiet
    app = _app(tmp_path / "b", {"domain": "shop.example"})
    c = TestClient(app)
    [w] = [w for w in c.get("/api/admin/system").json()["config_warnings"] if w["level"] == "error"]
    assert w["level"] == "error" and "TURNSTILE_SECRET_KEY is not set" in w["text"]
    [p] = c.get("/api/admin/problems").json()["problems"]
    assert p["kind"] == "config" and p["text"] == w["text"]
    # a line the app cannot read is said as such, never as "off" silently
    env_file.write_text("TURNSTILE_SECRET_KEY: 0x4AAAA\nTURNSTILE_SITE_KEY=0x4BBBB\n")
    texts = [w["text"] for w in _only(app.state.auth, "turnstile")]
    assert any("cannot read" in t for t in texts), texts
    # both keys readable: nothing to say
    env_file.write_text("export TURNSTILE_SECRET_KEY = 0x4AAAA-secret\nTURNSTILE_SITE_KEY=0x4BB\n")
    assert _only(app.state.auth, "turnstile") == []
    assert c.get("/api/admin/problems").json() == {"problems": []}
    # one key only, on the preview: a warning, not on the banner
    env_file.write_text("TURNSTILE_SECRET_KEY=0x4AAAA-secret\n")
    [w] = _only(preview.state.auth, "turnstile")
    assert w["level"] == "warning" and "TURNSTILE_SITE_KEY is not set" in w["text"]
    # Cloudflare's always-pass test secret on the live shop (the value itself never shown)
    secret = config_checks.TURNSTILE_TEST_PASS
    env_file.write_text(f"TURNSTILE_SECRET_KEY={secret}\nTURNSTILE_SITE_KEY=1x00000000000AA\n")
    [w] = _only(app.state.auth, "turnstile")
    assert "always-pass" in w["text"] and secret not in w["text"]


def test_the_served_app_logs_the_warnings_at_start(
    tmp_path: Any, env_file: Any, caplog: pytest.LogCaptureFixture
) -> None:
    from coverapi.main import create_app

    app = create_app(tmp_path / "data", login_required=True)
    app.state.auth.set_setting("shop", {"domain": "shop.example"})
    with caplog.at_level("WARNING", logger="coverapi.config"):
        again = create_app(tmp_path / "data", login_required=True)
    assert any("TURNSTILE_SECRET_KEY is not set" in r.getMessage() for r in caplog.records)
    assert again.state.config_since > 0


def test_smtp_none_with_a_login_is_refused_and_an_old_one_is_flagged(
    tmp_path: Any, env_file: Any
) -> None:
    """F8: security 'none' with a login sends the password in clear text; fine only locally."""
    from fastapi.testclient import TestClient

    app = _app(tmp_path, {})
    c = TestClient(app)
    base = {"host": "smtp.example.com", "port": 25, "sender": "studio@example.com"}
    r = c.put("/api/admin/mail", json={**base, "security": "none", "username": "studio",
                                       "password": "a-long-secret-1"})  # fmt: skip
    assert r.status_code == 400 and "unencrypted" in r.json()["detail"]
    assert c.get("/api/admin/mail").json()["mail"].get("security") is None  # nothing saved
    # starttls with the login, or 'none' without one or to a local relay: allowed
    ok = {**base, "security": "starttls", "username": "studio", "password": "a-long-secret-1"}
    assert c.put("/api/admin/mail", json=ok).status_code == 200
    local = {**ok, "security": "none", "host": "localhost"}
    assert c.put("/api/admin/mail", json=local).status_code == 200
    # switching the saved login to 'none' towards another host: refused (the password stays)
    remote = {"security": "none", "host": "mail.elsewhere.example"}
    assert c.put("/api/admin/mail", json=remote).status_code == 400
    assert _only(app.state.auth, "smtp") == []
    # one saved before the rule: on the admins' banner
    app.state.auth.set_setting("mail", {**ok, "security": "none"})
    [p] = c.get("/api/admin/problems").json()["problems"]
    assert "security 'none'" in p["text"] and "a-long-secret-1" not in p["text"]


def test_unknown_approver_names_are_warned_about_never_changed(tmp_path: Any) -> None:
    """F4: desk.approvers grants approval by user name; a name without an active editor or
    admin is dormant (or useless). Warned in the journal and /api/admin/system only; the list
    itself is the owner's (config/defaults.yaml)."""
    from coverengine.params import Registry

    app = _app(tmp_path, {})
    auth = app.state.auth
    names = {n.strip() for n in str(Registry.load(None).resolve()["desk.approvers"]).split(",")}
    for name in sorted(names - {"wouter"}):
        auth.add_user(name, name.title(), "editor", f"{name}@example.com", False)
    auth.add_user("vic", "Vic", "viewer", "vic@example.com", False)
    texts = [w["text"] for w in _only(auth, "approvers")]
    if "wouter" in names:  # the stray alias in today's defaults (Wout logs in as wout)
        assert any("desk.approvers names 'wouter': no user" in t for t in texts), texts
    assert not any("'rens'" in t or "'rick'" in t for t in texts), texts
    switched_off = next(u for u in auth.users() if u.username == "rens")
    auth.update_user(switched_off.id, {"active": False})
    texts = [w["text"] for w in _only(auth, "approvers")]
    assert any("'rens': that user is switched off" in t for t in texts), texts
    from fastapi.testclient import TestClient

    c = TestClient(app)
    assert c.get("/api/admin/problems").json() == {"problems": []}  # not the red banner
    assert any(
        w["key"] == "config:approvers" for w in c.get("/api/admin/system").json()["config_warnings"]
    )
