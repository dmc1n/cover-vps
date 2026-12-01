"""The nightly re-check (ADR-160): pass -> fail is a regression, grouped per check; the first
run is a baseline; one question per group, never twice; a dry run writes nothing; the Desk's
fingerprint is read without writing; the watchdog notices a stale result."""

import importlib.util
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from coverapi import desk
from coverapi import questions as Q

REPO = Path(__file__).resolve().parents[3]


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"{name}_t", REPO / "scripts" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def nc() -> Any:
    return _load("nightly_check")


def row(ok: dict[str, bool], **extra: Any) -> dict[str, Any]:
    return {
        "ok": all(ok.values()),
        "checks": ok,
        "failed": {k: f"{k} went wrong" for k, v in ok.items() if not v},
        **extra,
    }


def test_regressions_are_pass_to_fail_grouped_per_check(nc: Any) -> None:
    prev = {
        "a": row({"vents": True, "drape": True}),
        "b": row({"vents": True, "drape": False}),
        "c": row({"vents": True}, fingerprint="match"),
        "d": row({"vents": True}, fingerprint="changed"),
        "e": row({"vents": True}),
    }
    now = {
        "a": row({"vents": False, "drape": False}),
        "b": row({"vents": False, "drape": False}),  # drape failed already: not new
        "c": row({"vents": True, "new check": False}, fingerprint="changed"),
        "d": row({"vents": True}, fingerprint="changed"),  # changed already
        "e": {"timeout": True},  # a time-out is not a regression
        "f": row({"vents": False}, fingerprint="changed"),  # new: only its fingerprint
    }
    g = nc.regressions(prev, now)
    assert sorted(g) == ["check:drape", "check:vents", "fingerprint"]
    assert list(g["check:vents"]) == ["a", "b"]
    assert list(g["check:drape"]) == ["a"]
    assert g["check:drape"]["a"] == "drape went wrong"
    assert list(g["fingerprint"]) == ["c", "f"]
    assert nc.regressions(prev, {"e": {"error": "boom"}}) == {"error": {"e": "boom"}}


def test_the_question_is_dutch_and_keyed(nc: Any) -> None:
    q = nc.question("check:gentle folds", {"a": "x", "b": "", "c": "z"}, "2026-12-01")
    assert q["title"] == "Nachtcontrole: 3 covers zakken voor 'gentle folds'"
    assert q["key"] == "nightly:check:gentle folds:2026-12-01"
    assert q["models"] == ["a", "b", "c"] and q["topic"] == "other"
    assert nc.question("check:vents", {"a": ""}, "d")["topic"] == "vents"
    assert "goedgekeurde cover " in nc.question("fingerprint", {"a": ""}, "d")["title"]


def _data(tmp_path: Path, names: list[str]) -> Path:
    data = tmp_path / "data"
    for n in names:
        d = data / "models" / n
        d.mkdir(parents=True)
        (d / "finished.json").write_text("{}")
    (data / "models" / "not-exported").mkdir()  # no finished.json: not checked
    return data


class Fake:
    """A check per night, instead of the audit."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.seen: list[str] = []

    def __call__(self, d: Path, timeout_s: float) -> dict[str, Any]:
        self.seen.append(d.name)
        return self.rows[d.name]


def _questions(data: Path) -> list[Any]:
    if not (data / "app.db").is_file():
        return []
    db = Q.connect(data / "app.db")
    try:
        return db.execute("SELECT key, title, models FROM questions ORDER BY id").fetchall()
    finally:
        db.close()


def test_baseline_then_one_question_per_group_never_twice(nc: Any, tmp_path: Path) -> None:
    data = _data(tmp_path, ["a", "b", "c"])
    fake = Fake()
    fake.rows = {
        "a": row({"vents": True, "drape": False}),  # failing on the first night: baseline
        "b": row({"vents": True}),
        "c": row({"vents": True}, fingerprint="match", desk="approved"),
    }
    said: list[str] = []
    kw: dict[str, Any] = {"workers": 1, "check": fake, "say": said.append}
    doc = nc.night(data, "2026-11-30", first_run=True, **kw)
    assert sorted(fake.seen) == ["a", "b", "c"]
    assert doc["baseline"] and doc["regressions"] == {} and _questions(data) == []
    assert json.loads((data / "nightly" / "latest.json").read_text())["date"] == "2026-11-30"
    assert (data / "nightly" / "2026-11-30.json").is_file()

    fake.rows = {
        "a": row({"vents": False, "drape": False}),
        "b": row({"vents": False}),
        "c": row({"vents": True}, fingerprint="changed", desk="approved"),
    }
    doc = nc.night(data, "2026-12-01", **kw)
    assert doc["compared_with"] == "2026-11-30" and not doc["baseline"]
    rows = _questions(data)
    assert [r["key"] for r in rows] == [
        "nightly:check:vents:2026-12-01",
        "nightly:fingerprint:2026-12-01",
    ]
    assert rows[0]["title"] == "Nachtcontrole: 2 covers zakken voor 'vents'"
    assert [m["id"] for m in json.loads(rows[0]["models"])] == ["a", "b"]

    doc = nc.night(data, "2026-12-01", **kw)  # again the same night: compared with 30 Nov
    assert len(doc["questions"]) == 2 and not any(q["made"] for q in doc["questions"])
    assert len(_questions(data)) == 2

    doc = nc.night(data, "2026-12-02", **kw)  # the next night: fail -> fail is no news
    assert doc["regressions"] == {} and len(_questions(data)) == 2


def test_a_dry_run_writes_nothing(nc: Any, tmp_path: Path) -> None:
    data = _data(tmp_path, ["a"])
    fake = Fake()
    fake.rows = {"a": row({"vents": True})}
    kw: dict[str, Any] = {"workers": 1, "check": fake, "say": lambda s: None}
    nc.night(data, "2026-11-30", first_run=True, **kw)
    before = sorted(p.name for p in (data / "nightly").iterdir())
    fake.rows = {"a": row({"vents": False})}
    said: list[str] = []
    doc = nc.night(data, "2026-12-01", dry_run=True, workers=1, check=fake, say=said.append)
    assert list(doc["regressions"]) == ["check:vents"]
    assert any(s.startswith("would open: Nachtcontrole: 1 cover zakken") for s in said)
    assert sorted(p.name for p in (data / "nightly").iterdir()) == before
    assert not (data / "app.db").exists()
    nc.night(data, "2026-12-01", only=["a"], workers=1, check=fake, say=said.append)
    assert sorted(p.name for p in (data / "nightly").iterdir()) == before  # a part: never saved
    assert not (data / "app.db").exists()


def test_a_run_out_of_time_lists_the_covers_not_reached(nc: Any, tmp_path: Path) -> None:
    dirs = [tmp_path / n for n in ("a", "b")]
    results, missed = nc.run_all(dirs, 1, 1.0, -1.0, check=lambda d, t: {})
    assert results == {} and missed == ["a", "b"]


def test_the_fingerprint_is_read_without_writing(nc: Any, tmp_path: Path) -> None:
    d = tmp_path / "drawing-s1"
    d.mkdir()
    (d / "cut.dxf").write_text("0\nEOF\n")
    cut = desk.cut_fingerprint(d)
    doc = {"status": "approved", "approved": {"cut": cut, "time": time.time()}}
    (d / "desk.json").write_text(json.dumps(doc))
    assert nc.fingerprint(d) == {"desk": "approved", "fingerprint": "match"}
    (d / "cut.dxf").write_text("0\nSECTION\n0\nEOF\n")
    got = nc.fingerprint(d)
    assert got["fingerprint"] == "changed" and got["changed"] == ["the cut file"]
    # an old approval without a fingerprint: changed only when the cut file came after it
    (d / "desk.json").write_text(json.dumps({"status": "produced", "approved": {"time": 1.0}}))
    assert nc.fingerprint(d)["fingerprint"] == "changed"
    (d / "desk.json").write_text(json.dumps({"status": "produced", "approved": {}}))
    assert nc.fingerprint(d)["fingerprint"] == "unrecorded"
    (d / "desk.json").write_text(json.dumps({"status": "ai-checked"}))
    assert nc.fingerprint(d) == {"desk": "ai-checked"}
    assert json.loads((d / "desk.json").read_text()) == {"status": "ai-checked"}


def test_the_watchdog_notices_a_stale_nightly_result(tmp_path: Path) -> None:
    wd = _load("watchdog")
    assert "not run yet" in wd.nightly_status(tmp_path, 30)["nightly"]
    latest = tmp_path / "nightly" / "latest.json"
    latest.parent.mkdir()
    latest.write_text(json.dumps({"not_reached": []}))
    assert wd.nightly_status(tmp_path, 30) == {}
    old = time.time() - 31 * 3600
    os.utime(latest, (old, old))
    assert "31 hours old" in wd.nightly_status(tmp_path, 30)["nightly"]
    latest.write_text(json.dumps({"not_reached": ["a", "b"]}))
    assert "before 2 covers" in wd.nightly_status(tmp_path, 30)["nightly"]
    assert wd.nightly_status(tmp_path)["nightly"]  # the limit from config/defaults.yaml
