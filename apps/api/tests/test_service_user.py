"""The move to the service user `cover` (ADR-182, docs/plans/service-user-cover.md): the unit file's
hardening, the secrets file the service names (COVER_ENV_FILE), files in the shared data folder
that the group can read and write, and scripts/move-to-cover-user.sh, which only prints and checks.
"""

import os
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
UNIT = ROOT / "deploy" / "cover-web.service"
MOVE = ROOT / "scripts" / "move-to-cover-user.sh"


def _unit(path: Path = UNIT) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in path.read_text().splitlines():
        if line and not line.startswith(("#", "[")) and "=" in line:
            k, v = line.split("=", 1)
            out.setdefault(k, []).append(v)
    return out


def test_the_unit_runs_as_cover_with_the_hardening_and_no_home() -> None:
    u = _unit()
    want = {
        "User": "cover", "Group": "cover", "WorkingDirectory": "/srv/cover/releases/current",
        "ExecStart": "/srv/cover/releases/current/.venv/bin/cover-web",
        "EnvironmentFile": "/etc/cover/cover.env", "ProtectHome": "yes",
        "ProtectSystem": "strict", "ReadWritePaths": "/srv/cover/data", "PrivateTmp": "true",
        "NoNewPrivileges": "true", "UMask": "0007", "RestrictSUIDSGID": "true",
        "ProtectKernelTunables": "true", "ProtectControlGroups": "true", "LockPersonality": "true",
        "CapabilityBoundingSet": "",
    }  # fmt: skip
    for k, v in want.items():
        assert u.get(k) == [v], (k, u.get(k))
    env = dict(e.split("=", 1) for e in u["Environment"])
    assert env["COVER_DATA_DIR"] == "/srv/cover/data"
    assert env["COVER_ENV_FILE"] == u["EnvironmentFile"][0]  # the app's reader: the same file
    assert env["COVER_HOST"] == "127.0.0.1" and env["COVER_LOGIN"] == "on"
    # the only writable place is the data (and systemd's own cache folder for `cover`)
    assert env["HOME"].startswith("/var/cache/cover") and u["CacheDirectory"] == ["cover"]
    assert env["MPLCONFIGDIR"].startswith("/var/cache/cover")
    body = "\n".join(ln for ln in UNIT.read_text().splitlines() if not ln.startswith("#"))
    assert "/home" not in body and "User=dev" not in body


def test_the_unit_before_the_move_is_kept_for_the_undo() -> None:
    old = _unit(ROOT / "deploy" / "cover-web-dev.service")
    assert old["User"] == ["dev"] and old["WorkingDirectory"] == ["/home/dev/releases/current"]


@pytest.fixture()
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in (
        "COVER_ENV_FILE",
        "TURNSTILE_SECRET_KEY",
        "TURNSTILE_SITE_KEY",
        "DEEPSEEK_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_cover_env_file_is_the_secrets_file_else_deploy_env(
    tmp_path: Path, clean_env: pytest.MonkeyPatch
) -> None:
    from coverapi import security
    from coverengine.params.registry import env_file, repo_root

    assert env_file() == repo_root() / "deploy" / ".env"
    assert security.env_file_label() == "deploy/.env"
    f = tmp_path / "cover.env"
    f.write_text("TURNSTILE_SITE_KEY=0x4site\nDEEPSEEK_API_KEY=sk-file\n")
    clean_env.setenv("COVER_ENV_FILE", str(f))
    assert env_file() == f and security.env_file_label() == str(f)
    assert security.env_value("TURNSTILE_SITE_KEY") == "0x4site"
    assert security.env_state("TURNSTILE_SECRET_KEY") == "missing"
    # systemd's EnvironmentFile= puts it in the environment: that wins over the file
    clean_env.setenv("DEEPSEEK_API_KEY", "sk-env")
    assert security.env_value("DEEPSEEK_API_KEY") == "sk-env"


def test_after_the_switch_turnstile_is_still_reported(
    tmp_path: Path, clean_env: pytest.MonkeyPatch
) -> None:
    """The config check (ADR-172) with the service's setup: keys from systemd's environment, the
    file at COVER_ENV_FILE. Picked up: quiet. Not in it: "TURNSTILE_SECRET_KEY is not set".
    A line systemd and the app cannot read is named with the file's own path."""
    from coverapi import config_checks
    from coverapi.main import create_app

    f = tmp_path / "cover.env"
    f.write_text("TURNSTILE_SECRET_KEY=0x4AAA-secret\nTURNSTILE_SITE_KEY=0x4site\n")
    clean_env.setenv("COVER_ENV_FILE", str(f))
    app = create_app(tmp_path / "data")
    app.state.auth.set_setting("shop", {"domain": "shop.example"})

    def turnstile() -> list[str]:
        return [w["text"] for w in config_checks.turnstile(app.state.auth)]

    clean_env.setenv("TURNSTILE_SECRET_KEY", "0x4AAA-secret")  # as systemd hands it over
    clean_env.setenv("TURNSTILE_SITE_KEY", "0x4site")
    assert turnstile() == []
    f.chmod(0)  # even when the app could not read the file itself: the environment holds them
    assert turnstile() == []
    f.chmod(0o600)
    clean_env.delenv("TURNSTILE_SECRET_KEY")
    clean_env.delenv("TURNSTILE_SITE_KEY")
    f.write_text("TURNSTILE_SITE_KEY=0x4site\n")
    assert any("TURNSTILE_SECRET_KEY is not set" in t for t in turnstile())
    f.write_text("TURNSTILE_SECRET_KEY: 0x4AAA\nTURNSTILE_SITE_KEY=0x4site\n")
    assert any(t.startswith(f"{f} names TURNSTILE_SECRET_KEY") for t in turnstile())
    assert not any("0x4AAA" in t for t in turnstile())


def test_the_ai_key_comes_from_cover_env_file(
    tmp_path: Path, clean_env: pytest.MonkeyPatch
) -> None:
    from coverengine import ai
    from coverengine.errors import CoverError

    f = tmp_path / "cover.env"
    f.write_text("DEEPSEEK_API_KEY=sk-from-etc\n")
    clean_env.setenv("COVER_ENV_FILE", str(f))
    assert ai._key("deepseek") == "sk-from-etc"
    f.chmod(0)  # a file it may not read is "no key", said with its path, not a crash
    if os.access(f, os.R_OK):  # root reads anything
        pytest.skip("running as root")
    with pytest.raises(CoverError, match=str(f)):
        ai._key("deepseek")


@pytest.fixture()
def umask() -> Any:
    def set_(value: int) -> None:
        os.umask(value)

    old = os.umask(0o022)
    os.umask(old)
    yield set_
    os.umask(old)


def test_atomic_writes_take_the_umask_not_0600(tmp_path: Path, umask: Any) -> None:
    """mkstemp makes 0600 files: in the shared data (UMask 0007 for `cover`, ADR-182) the crons
    as `dev` could neither read nor replace what the app wrote, nor the app what they wrote."""
    from coverapi.cutview import _write_atomic
    from coverengine.atomic import new_file_mode, write_json

    for mask, mode in ((0o007, 0o660), (0o077, 0o600), (0o022, 0o644)):
        umask(mask)
        assert new_file_mode() == mode
        write_json(tmp_path / f"{mask}.json", {"a": 1})
        _write_atomic(tmp_path / f"{mask}.svg", "<svg/>")
        for suffix in (".json", ".svg"):
            got = stat.S_IMODE((tmp_path / f"{mask}{suffix}").stat().st_mode)
            assert got == mode, (oct(mask), suffix, oct(got))


def test_app_db_is_group_readable_only_in_a_shared_data_folder(tmp_path: Path) -> None:
    from coverapi.auth import Auth

    alone = tmp_path / "alone"
    alone.mkdir()
    Auth(alone / "app.db")
    assert stat.S_IMODE((alone / "app.db").stat().st_mode) == 0o600  # ADR-048, as before
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o2770)  # /srv/cover/data: setgid, the group `cover`
    Auth(shared / "app.db")
    assert stat.S_IMODE((shared / "app.db").stat().st_mode) == 0o660


def test_app_db_opens_for_the_group_when_another_account_owns_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the move app.db belongs to `cover`; the crons as `dev` (group) may not chmod it.
    With the mode already right Auth opens it without a chmod (round 11 Dec 2026)."""
    from coverapi.auth import Auth

    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o2770)
    Auth(shared / "app.db")

    def refused(self: Path, *a: Any, **k: Any) -> None:
        raise PermissionError(1, "Operation not permitted", str(self))

    monkeypatch.setattr(Path, "chmod", refused)
    Auth(shared / "app.db")  # no chmod: the mode is already 0660
    assert stat.S_IMODE((shared / "app.db").stat().st_mode) == 0o660


def test_the_drawings_index_is_read_from_the_data_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from coverengine import category

    monkeypatch.setenv("COVER_DATA_DIR", str(tmp_path))
    paths = category._drawings_json()
    assert paths[0] == tmp_path / "drawings" / "drawings.json"
    assert paths[-1] == category.DRAWINGS / "drawings.json"


# ---- scripts/move-to-cover-user.sh: prints and checks, changes nothing


def _move(tmp_path: Path, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    for name in ("sudo", "gpasswd", "usermod", "useradd", "install", "chown", "mv"):
        (bin_ / name).write_text(
            f'#!/bin/sh\necho "{name} $*" >> "{tmp_path}/called.log"\nexit 1\n'
        )
        (bin_ / name).chmod(0o755)
    return subprocess.run(
        ["bash", str(MOVE), *args],
        env={**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", **env},
        capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip


def test_the_steps_are_printed_in_order_with_the_undo(tmp_path: Path) -> None:
    r = _move(tmp_path, COVER_MOVE_VERSION="v9.9.9")
    assert r.returncode == 0, r.stderr
    out = r.stdout
    order = [
        "sudo apt-get install -y uidmap slirp4netns",
        "sudo useradd --system --user-group",
        "sudo usermod -aG cover",
        "make backup",
        "scripts/release.sh --build v9.9.9",
        "cover-web-trial",
        "sudo systemctl stop cover-web",
        "sudo mv /home/",
        "sudo install -o root -g cover -m 640",
        "/srv/cover/releases/v9.9.9/deploy/cover-web.service /etc/systemd/system/cover-web.service",
        "grep config:",
        "sudoedit /etc/cover/cover.env",
        "dockerd-rootless-setuptool.sh install",
        "systemctl --user enable docker",
        "sudo gpasswd -d",
        "==== Undo",
        "cover-web.service.before-cover",
    ]
    pos = 0
    for step in order:  # each after the one before
        found = out.find(step, pos)
        assert found >= 0, (step, out[pos : pos + 200])
        pos = found + len(step)
    # the whole deploy/.env is copied at the switch itself, not only at the trial
    switch = out[out.index("==== 5.") : out.index("==== 6.")]
    assert "deploy/.env /etc/cover/cover.env" in switch
    assert not (tmp_path / "called.log").exists()  # nothing was run


def test_the_check_is_read_only_and_compares_names_never_values(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "deploy").mkdir(parents=True)
    (repo / "deploy" / ".env").write_text(
        "TURNSTILE_SECRET_KEY=very-secret-1\nexport GEMINI_API_KEY = 'very-secret-2'\nODD: x\n"
    )
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "cover.env").write_text("GEMINI_API_KEY=very-secret-3\nEXTRA_KEY=very-secret-4\n")
    r = _move(tmp_path, "--check", COVER_REPO=str(repo), COVER_ETC=str(etc),
              COVER_SRV=str(tmp_path / "srv"))  # fmt: skip
    assert r.returncode in (0, 1), r.stderr
    out = r.stdout + r.stderr
    assert "very-secret" not in out
    assert "missing in" in out and "TURNSTILE_SECRET_KEY" in out
    assert "only in" in out and "EXTRA_KEY" in out
    assert "rootless Docker" in out
    assert not (tmp_path / "called.log").exists()  # no sudo, no change


def test_the_trial_unit_is_the_real_one_on_another_port_with_empty_data(tmp_path: Path) -> None:
    srv = tmp_path / "srv"
    unit = srv / "releases" / "v9.9.9" / "deploy" / "cover-web.service"
    unit.parent.mkdir(parents=True)
    unit.write_text(UNIT.read_text())
    r = _move(tmp_path, "--trial-unit", COVER_MOVE_VERSION="v9.9.9", COVER_SRV=str(srv))
    assert r.returncode == 0, r.stderr
    u = {k: v for k, v in (ln.split("=", 1) for ln in r.stdout.splitlines()
                           if "=" in ln and not ln.startswith("#"))}  # fmt: skip
    assert "COVER_PORT=18080" in r.stdout and f"COVER_DATA_DIR={srv}/trial-data" in r.stdout
    assert u["ReadWritePaths"] == f"{srv}/trial-data" and u["Restart"] == "no"
    assert u["User"] == "cover" and u["ProtectHome"] == "yes" and u["ProtectSystem"] == "strict"
    assert u["ExecStart"] == f"{srv}/releases/v9.9.9/.venv/bin/cover-web"
    assert "[Install]" not in r.stdout
