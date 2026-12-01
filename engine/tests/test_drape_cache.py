"""The drape is reused while nothing it depends on changed (ADR-162)."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from coverengine import drape_cache
from coverengine.cli import main
from coverengine.io.model_io import import_model
from coverengine.params import Registry
from coverengine.testshapes import write_all as write_shapes

# a short fall with the own solver: the reuse is the same for every engine
QUICK = {"drape": {"engine": "own", "seconds": 0.05, "iterations": 1, "hem": "free"}}


@pytest.fixture(scope="module")
def draped(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("drapecache")
    write_shapes(root / "generated")
    d = root / "box"
    import_model(root / "generated" / "box_with_legs.stl", d, Registry.load().resolve())
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "parameters": QUICK}))
    for step in ("hull", "cut"):
        assert main([step, str(d)]) == 0, step
    assert main(["drape", str(d), "--no-ai"]) == 0
    return d


def _drape(d: Path, capsys: Any, *extra: str) -> bool:
    """True when the drape was calculated, False when it was reused."""
    capsys.readouterr()
    assert main(["drape", str(d), "--no-ai", *extra]) == 0
    out = capsys.readouterr().out
    return "unchanged, reused" not in out


def _copy(draped: Path, tmp_path: Path) -> Path:
    d = tmp_path / "box"
    shutil.copytree(draped, d)
    return d


def test_the_fingerprint_is_in_drape_json(draped: Path) -> None:
    doc = json.loads((draped / "drape.json").read_text())
    fp = doc["fingerprint"]
    assert fp["code"] and fp["colliders"] and fp["files"]["panels.npz"]
    assert fp["params"]["drape.seconds"] == QUICK["drape"]["seconds"]  # read, so recorded
    assert fp["params"]["flatten.solver"]  # the pieces' rest shapes
    assert not any(k.startswith(("ai.", "spend.")) for k in fp["params"])
    assert {"drape.json", "drape.glb", "drape.bin", "drape.png"} <= set(doc["outputs"])
    assert "drape_rain.json" in doc["outputs"]  # what the run wrote, the rain on it too
    assert doc["timing"]["prep_s"] >= 0 and doc["timing"]["rain_s"] >= 0


def test_unchanged_inputs_reuse_and_force_calculates(
    draped: Path, tmp_path: Path, capsys: Any
) -> None:
    d = _copy(draped, tmp_path)
    assert _drape(d, capsys) is False
    assert _drape(d, capsys, "--force") is True
    assert _drape(d, capsys) is False  # the forced run left its own fingerprint
    # the catalogue's notes are no input
    doc = json.loads((d / "cover.json").read_text())
    doc.update(status="checked", notes="seen at the Desk")
    (d / "cover.json").write_text(json.dumps(doc))
    assert _drape(d, capsys) is False


def test_a_drape_parameter_reruns_and_a_vent_does_not(
    draped: Path, tmp_path: Path, capsys: Any
) -> None:
    d = _copy(draped, tmp_path)
    doc = json.loads((d / "cover.json").read_text())
    doc["parameters"]["features"] = {"vents_total": 3}  # export's business, not the drape's
    (d / "cover.json").write_text(json.dumps(doc))
    assert _drape(d, capsys) is False
    doc["parameters"]["drape"]["friction"] = 0.5
    (d / "cover.json").write_text(json.dumps(doc))
    assert _drape(d, capsys) is True
    assert _drape(d, capsys) is False
    # a trial value (--set) is a change too, and going back is one again
    assert _drape(d, capsys, "--set", "drape.damping=0.02") is True
    assert _drape(d, capsys) is True


def test_changed_pieces_furniture_or_code_rerun(
    draped: Path, tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = _copy(draped, tmp_path)
    panels = json.loads((d / "panels.json").read_text())
    panels["recut"] = True
    (d / "panels.json").write_text(json.dumps(panels))
    assert _drape(d, capsys) is True
    assert _drape(d, capsys) is False
    hull = json.loads((d / "hull.json").read_text())
    hull["support"] = {"kind": "none", "note": "changed"}
    (d / "hull.json").write_text(json.dumps(hull))
    assert _drape(d, capsys) is True
    monkeypatch.setattr(drape_cache, "code_hash", lambda: "a new solver")
    assert _drape(d, capsys) is True
    assert _drape(d, capsys) is False


def test_a_missing_output_or_an_old_drape_reruns(draped: Path, tmp_path: Path, capsys: Any) -> None:
    d = _copy(draped, tmp_path)
    (d / "drape.bin").unlink()
    assert _drape(d, capsys) is True
    assert (d / "drape.bin").stat().st_size > 0
    (d / "drape_rain.png").write_bytes(b"")  # empty counts as missing
    assert _drape(d, capsys) is True
    doc = json.loads((d / "drape.json").read_text())
    del doc["fingerprint"]  # a drape from before ADR-162: what it came from is unknown
    (d / "drape.json").write_text(json.dumps(doc))
    assert _drape(d, capsys) is True
    assert _drape(d, capsys) is False


def test_the_studio_passes_force_to_the_drape() -> None:
    from coverapi import jobs

    assert "drape" in jobs.CACHED
