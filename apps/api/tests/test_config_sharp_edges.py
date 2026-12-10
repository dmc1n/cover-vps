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
