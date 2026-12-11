"""The API tests: no drape after a calculation (it would take minutes per test).

The login code by mail is on by default and, without a mail server, refuses every login (fail
closed, ADR-123). The tests have no mail server, so a test's fresh data starts with the code off,
as a scratch copy does (`cover-users two-factor off`); the tests of the code switch it on.
"""

import asyncio
import io
import os
import threading
from typing import Any

import pytest

os.environ.setdefault("COVER_AUTO_DRAPE", "off")
os.environ.setdefault("COVER_MAIL_WORKER", "off")  # the tests deliver the outbox themselves

UPSTREAM_HOLD_S = 3.0  # how long a slow upstream waits for the probe before it gives up


class _Answer(io.BytesIO):
    def __enter__(self) -> "_Answer":
        return self

    def __exit__(self, *a: object) -> None:
        return None


class SlowUpstream:
    """A stand-in for `urllib.request.urlopen` (Mollie, Turnstile) that holds its answer until a
    probe request to the same app got its own answer (review H1). On a free event loop the
    probe is answered while the upstream waits, so `freed == [True]`; a route that calls the
    upstream on the event loop holds the probe too, the wait times out and `freed == [False]`.
    Fast and deterministic: no timings are compared."""

    def __init__(self, answer: bytes | Exception) -> None:
        self.answer = answer
        self.entered = threading.Event()
        self.release = threading.Event()
        self.freed: list[bool] = []
        self.urls: list[str] = []

    def __call__(self, req: Any, *args: Any, **kwargs: Any) -> Any:
        self.urls.append(getattr(req, "full_url", str(req)))
        self.entered.set()
        self.freed.append(self.release.wait(UPSTREAM_HOLD_S))
        if isinstance(self.answer, Exception):
            raise self.answer
        return _Answer(self.answer)

    def race(self, app: Any, method: str, path: str, probe: str = "/api/health",
             **kwargs: Any) -> tuple[Any, Any]:  # fmt: skip
        """`method path` (which calls the upstream) and, while the upstream waits, GET `probe`;
        both responses."""
        import httpx

        async def main() -> tuple[Any, Any]:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
                slow = asyncio.create_task(c.request(method, path, **kwargs))
                for _ in range(int(UPSTREAM_HOLD_S / 0.005)):
                    if self.entered.is_set() or slow.done():
                        break
                    await asyncio.sleep(0.005)
                assert self.entered.is_set(), "the request never called the upstream"
                quick = await c.get(probe)
                self.release.set()
                return await slow, quick

        return asyncio.run(main())


@pytest.fixture()
def slow_upstream(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Make a SlowUpstream with its answer and put it in place of urlopen."""

    def make(answer: bytes | Exception) -> SlowUpstream:
        upstream = SlowUpstream(answer)
        monkeypatch.setattr("urllib.request.urlopen", upstream)
        return upstream

    return make


@pytest.fixture(autouse=True)
def _no_real_secrets(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tests never read the server's real secrets file (deploy/.env, or /etc/cover/cover.env):
    with real Turnstile keys there every shop test was refused (10 Dec 2026). An empty file
    through COVER_ENV_FILE (ADR-182); a test that needs a key sets its own."""
    empty = tmp_path_factory.getbasetemp() / "no-secrets.env"
    empty.touch()
    monkeypatch.setenv("COVER_ENV_FILE", str(empty))
    for name in ("TURNSTILE_SITE_KEY", "TURNSTILE_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _login_code_off_unless_set(monkeypatch: pytest.MonkeyPatch) -> None:
    from coverapi import auth as auth_module
    from coverapi.security import TWO_FACTOR_KEY

    original = auth_module.Auth.__init__

    def init(self: Any, db_path: Any) -> None:
        original(self, db_path)
        if self.setting(TWO_FACTOR_KEY) is None:
            self.set_setting(TWO_FACTOR_KEY, False)

    monkeypatch.setattr(auth_module.Auth, "__init__", init)


@pytest.fixture(autouse=True)
def _one_approval_unless_asked(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tests written for one Desk approval keep it: `desk.required_approvers` empty, in a
    copy of config/defaults.yaml through COVER_DEFAULTS (ADR-183). A test of the two approvals
    asks for the `two_approvals` fixture, which uses the real file (Rens and Wout)."""
    from coverengine.params.registry import repo_root

    copy = tmp_path_factory.getbasetemp() / "defaults-one-approval.yaml"
    if not copy.is_file():
        text = (repo_root() / "config" / "defaults.yaml").read_text(encoding="utf-8")
        old = 'required_approvers: "rens,wout"'
        assert old in text, "desk.required_approvers changed: update this fixture"
        tmp = copy.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(text.replace(old, 'required_approvers: ""'), encoding="utf-8")
        os.replace(tmp, copy)
    monkeypatch.setenv("COVER_DEFAULTS", str(copy))


@pytest.fixture()
def two_approvals(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The company default: Rens and Wout both approve (ADR-183)."""
    monkeypatch.delenv("COVER_DEFAULTS", raising=False)
    from coverapi.desk import required_approvers
    from coverengine.params import Registry

    need = required_approvers(Registry.load(None).resolve())
    assert need == ["rens", "wout"]
    return need
