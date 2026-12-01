"""Every Desk-approved cover is a regression reference (ADR-161): snapshot, comparison within the
tolerances `regression.*`, a person's accept, and the scripts never writing the live models."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from coverengine import regression
from coverengine.params import Registry

ROOT = Path(__file__).resolve().parents[2]
TOL = regression.tolerances(Registry.load().resolve())


def finished(width: float = 1000.0, vent_x: float = 400.0, roll: float = 3000.0) -> dict[str, Any]:
    return {
        "engine_version": "0.1.0",
        "parameter_hash": "abc",
        "construction": "double_stitch",
        "sheet": {"roll_length_mm": roll},
        "pieces": [
            {"id": "P1", "name": "top", "quantity": 1, "size_mm": [width, 800.0],
             "area_m2": 0.8, "edges": [
                 {"kind": "seam", "seam": "top/skirt", "length_mm": width},
                 {"kind": "hem", "length_mm": 800.0}], "openings_mm": []},
            {"id": "P2", "name": "skirt", "quantity": 1, "size_mm": [1000.0, 400.0],
             "area_m2": 0.4, "edges": [
                 {"kind": "seam", "seam": "top/skirt", "length_mm": 1000.0},
                 {"kind": "hem", "length_mm": 1000.0}],
             "openings_mm": [[[vent_x, 50.0], [vent_x + 250, 50.0], [vent_x + 250, 270.0],
                              [vent_x, 270.0]]]},
            {"id": "P3", "name": "vent-hood", "quantity": 4, "size_mm": [280.0, 315.0],
             "area_m2": 0.09, "edges": []},
        ],
    }  # fmt: skip


def model(root: Path, name: str, doc: dict[str, Any], approve: bool = True) -> Path:
    d = root / "models" / name
    d.mkdir(parents=True)
    (d / "finished.json").write_text(json.dumps(doc))
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "model_id": name}))
    (d / "cut.dxf").write_text(f"0\nEOF\n{name}\n")
    cut = hashlib.sha256((d / "cut.dxf").read_bytes()).hexdigest()[:20]
    st = {"status": "approved", "approved": {"by": "Rens", "time": 1.0, "cut": cut}}
    (d / "desk.json").write_text(json.dumps(st if approve else {"status": "ai-checked"}))
    return d


def test_a_snapshot_holds_the_numbers_not_the_geometry(tmp_path: Path) -> None:
    d = model(tmp_path, "drawing-x", finished())
    snap = regression.build(d, {"by": "Rens", "cut": "c1", "time": 1.0})
    assert snap["piece_count"] == 6 and snap["vents"] == 1 and snap["roll_length_mm"] == 3000.0
    assert snap["seams"] == {"top/skirt": [1000.0, 1000.0]}
    skirt = next(p for p in snap["pieces"] if p["name"] == "skirt")
    assert skirt["edges"] == {"hem": [1000.0], "seam": [1000.0]}
    assert skirt["openings"] == [{"centre_mm": [525.0, 160.0], "size_mm": [250.0, 220.0]}]
    assert snap["approved"]["cut"] == "c1" and "cut_mm" not in json.dumps(snap)
    with pytest.raises(ValueError):
        regression.build(model(tmp_path, "empty", {}), {})


def test_within_the_tolerances_is_the_same_outside_is_a_change() -> None:
    old = regression.summarise(finished())
    assert (
        regression.compare(old, regression.summarise(finished(width=1000.4)), TOL)["changes"] == []
    )
    new = regression.summarise(finished(width=1003.0, vent_x=420.0, roll=3200.0))
    kinds = {c["kind"] for c in regression.compare(old, new, TOL)["changes"]}
    assert {"size", "edges", "seams", "vents", "roll"} <= kinds
    gone = finished()
    gone["pieces"].pop(2)
    kinds = {c["kind"] for c in regression.compare(old, regression.summarise(gone), TOL)["changes"]}
    assert kinds == {"pieces"}


def test_the_settings_that_differ_are_told(tmp_path: Path) -> None:
    old = {**regression.summarise(finished()), "params": {"a": 1, "b": 2}}
    new = {**regression.summarise(finished()), "params": {"a": 1, "b": 3, "c": 0}}
    diff = regression.compare(old, new, TOL)
    assert diff["changes"] == [] and diff["settings"] == [{"key": "b", "before": 2, "after": 3}]
    assert diff["other_settings"] == ["c"]


def test_accept_keeps_the_approval_and_notes_who_and_why(tmp_path: Path) -> None:
    path = tmp_path / "regression" / "drawing-x.json"
    approved = {"by": "Rens", "cut": "c1", "time": 1.0, "revision": 2}
    regression.write(path, {**regression.summarise(finished()), "approved": approved})
    new = {**regression.summarise(finished(width=1010.0)), "approved": {"cut": "other"}}
    with pytest.raises(ValueError):
        regression.accept(path, new, "", "")
    snap = regression.accept(path, new, "Rick", "allowance 15 -> 20 mm on purpose", when=5.0)
    again = regression.read(path)
    assert again == snap and snap["approved"] == approved
    assert snap["pieces"][0]["size_mm"] == [1010.0, 800.0]
    assert snap["accepted"][0]["by"] == "Rick" and snap["accepted"][0]["time"] == 5
    # the same approval: kept as accepted; a new approval: a new snapshot
    assert not regression.needs_refresh(snap, approved)
    assert regression.needs_refresh(snap, {**approved, "cut": "c2"})


def load(name: str) -> Any:
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location(f"reg_{name}", ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_snapshot_script_dry_run_then_apply(tmp_path: Path) -> None:
    snapper = load("regression_snapshot")
    model(tmp_path, "drawing-a", finished())
    model(tmp_path, "drawing-b", finished(), approve=False)
    changed = model(tmp_path, "drawing-c", finished())
    (changed / "cut.dxf").write_text("changed after approval")
    out = tmp_path / "regression"
    res = snapper.run(tmp_path / "models", out, apply=False)
    assert res["written"] == ["drawing-a"] and not out.exists()
    assert res["skipped"] == [("drawing-c", "cut.dxf changed since the approval")]
    snapper.run(tmp_path / "models", out, apply=True)
    assert sorted(p.name for p in out.iterdir()) == ["drawing-a.json"]
    assert snapper.run(tmp_path / "models", out, apply=True)["kept"] == ["drawing-a"]


@pytest.fixture()
def checker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """regression_check with the pipeline replaced by a stand-in: it writes the finished.json
    the test asks for (the real steps are measured on the server, ADR-161)."""
    check = load("regression_check")
    data = tmp_path / "data"
    model(data, "drawing-a", finished())
    model(data, "drawing-b", finished())
    result: dict[str, dict[str, Any]] = {}

    def rebuild(dst: Path, steps: list[str], env_data: Path) -> tuple[bool, str]:
        assert steps == ["flatten", "export"] and env_data.parent == dst.parent.parent
        assert not (dst / "finished.json").exists() and (dst / "cover.json").is_file()
        if dst.name in result.get("fail", {}):
            return False, "cover flatten failed:\nboom"
        doc = result.get(dst.name, finished())
        (dst / "finished.json").write_text(json.dumps(doc))
        (dst / "cut.dxf").write_text("new bytes")
        return True, ""

    monkeypatch.setattr(check, "rebuild", rebuild)
    staging = tmp_path / "staging"
    argv = ["--data", str(data), "--models", str(staging)]
    return {"check": check, "data": data, "staging": staging, "argv": argv, "result": result}


def test_the_check_passes_unchanged_covers_and_fails_on_a_change(checker: dict[str, Any]) -> None:
    check, staging, argv = checker["check"], checker["staging"], checker["argv"]
    assert check.main(["--all", *argv]) == 0
    rep = json.loads((staging / "report.json").read_text())
    assert rep["counts"] == {"same": 2} and rep["results"][0]["note"].startswith("no snapshot")
    checker["result"]["drawing-b"] = finished(width=1005.0)
    assert check.main(["--sample", "5", "--seed", "1", *argv]) == 1
    rep = json.loads((staging / "report.json").read_text())
    changed = [r for r in rep["results"] if r["status"] == "changed"]
    assert [r["model"] for r in changed] == ["drawing-b"] and rep["kinds"]["size"] == 1
    assert (
        "CHANGED drawing-b: top: 1000 x 800 -> 1005 x 800 mm"
        in (staging / "report.txt").read_text()
    )
    checker["result"]["fail"] = {"drawing-a": True}
    assert check.main(["--only", "drawing-a", *argv]) == 1
    assert json.loads((staging / "report.json").read_text())["counts"] == {"failed": 1}


def test_accept_needs_a_person_and_then_the_check_passes(
    checker: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    check, data, argv = checker["check"], checker["data"], checker["argv"]
    checker["result"]["drawing-b"] = finished(width=1005.0)
    assert check.main(["--only", "drawing-b", *argv]) == 1
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    with pytest.raises(SystemExit):  # no terminal, no --yes
        check.main(["--accept", "drawing-b", "--by", "Rick", "--why", "wider top", *argv])
    with pytest.raises(SystemExit):  # who and why are required
        check.main(["--accept", "drawing-b", "--yes", *argv])
    assert check.main(["--accept", "drawing-b", "--by", "Rick", "--why", "wider top", "--yes",
                       *argv]) == 0  # fmt: skip
    snap = json.loads((data / "regression" / "drawing-b.json").read_text())
    assert snap["accepted"][0]["why"] == "wider top" and snap["pieces"][0]["size_mm"][0] == 1005.0
    assert check.main(["--only", "drawing-b", *argv]) == 0


def test_the_check_never_stages_into_the_live_models(checker: dict[str, Any]) -> None:
    check, data = checker["check"], checker["data"]
    for bad in (data / "models", data, data / "models" / "drawing-a"):
        with pytest.raises(ValueError, match="Unsafe staging"):
            check.main(["--all", "--data", str(data), "--models", str(bad)])
    assert sorted(p.name for p in (data / "models" / "drawing-a").iterdir()) == [
        "cover.json", "cut.dxf", "desk.json", "finished.json"]  # fmt: skip
