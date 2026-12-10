"""Each open side's zipper in 3D (owner, 10 Dec 2026; ADR-180): `cover export` writes where the
zipper runs on the cover into finished.json's `openings` (`run_3d_mm`, read off the same 3D
pieces as the cutting file), and zippers.json carries it to the viewer, also for an export made
before."""

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from coverengine import connect
from coverengine.cli import main
from coverengine.hull.build import build_hull, write_hull
from coverengine.io.model_io import import_model
from coverengine.seams.build import cut_cover, write_cut
from coverengine.testshapes import write_all as write_shapes
from test_flatten import params


@pytest.fixture(scope="module")
def box(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The procedural box with legs, cut, with one skirt wall that opens."""
    root = tmp_path_factory.mktemp("zip3d")
    write_shapes(root / "generated")
    d = root / "box"
    import_model(root / "generated" / "box_with_legs.stl", d, params())
    write_hull(d, build_hull(d, params()))
    write_cut(d, cut_cover(d, params()))
    names = [p["name"] for p in json.loads((d / "panels.json").read_text())["panels"]]
    wall = next(n for n in names if n.startswith("skirt"))
    (d / "cover.json").write_text(json.dumps({"format_version": 1, "parameters": {
        "features": {"connect_sides": wall}}}))  # fmt: skip
    assert main(["flatten", str(d)]) == 0
    assert main(["export", str(d)]) == 0
    return d


def _fin(d: Path) -> dict[str, Any]:
    return json.loads((d / "finished.json").read_text())


def test_the_export_writes_each_open_sides_zipper_in_3d(box: Path) -> None:
    """The run goes from the hem up, over the top and down to the hem again, along the open
    side's own seams: as long on the 3D cover as its zipper edges in pattern.json, starting at
    the hem's end the profile's run starts at (plan_mm[1])."""
    [o] = _fin(box)["openings"]
    run = np.asarray(o["run_3d_mm"])
    assert run.shape[1] == 3 and len(run) >= 4
    pattern = json.loads((box / "pattern.json").read_text())
    panel = next(p for p in pattern["panels"] if p["name"] == o["piece"])
    seams = [e for e in panel["edges"] if e["kind"] == "seam"]
    hem = next(e for e in panel["edges"] if e["kind"] == "hem")
    assert o["length_3d_mm"] == pytest.approx(sum(e["length_3d_mm"] for e in seams), abs=1.0)
    # both ends at the hem, the run above it
    low = hem["z_mm"][0]
    assert run[0][2] == pytest.approx(low, abs=1.0) and run[-1][2] == pytest.approx(low, abs=1.0)
    assert run[:, 2].max() == pytest.approx(max(e["z_mm"][1] for e in seams), abs=1.0)
    end = np.asarray(o["plan_mm"][1])
    assert np.linalg.norm(run[0][:2] - end) < np.linalg.norm(run[-1][:2] - end)
    # the zipped edges are the open side's seams, each to the piece on its other side
    assert {e["mate"] for e in o["edges_3d"]} == {e["mate"] for e in seams}
    ranges = [e["range"] for e in o["edges_3d"]]
    assert ranges[0][0] == 0 and ranges[-1][1] == len(run) - 1
    assert all(a[1] == b[0] for a, b in zip(ranges, ranges[1:], strict=False))


def test_the_zipper_in_3d_is_deterministic(box: Path, tmp_path: Path) -> None:
    """The same cover exported again gives the same lines (domain rule 10)."""
    d = tmp_path / "again"
    shutil.copytree(box, d)
    assert main(["export", str(d), "--force"]) == 0
    assert _fin(d)["openings"] == _fin(box)["openings"]


def test_zippers_json_from_finished_json_or_from_the_pieces(box: Path, tmp_path: Path) -> None:
    """zippers.json, for the viewer: the run finished.json carries; for an export made before
    10 Dec 2026 (no run_3d_mm) the same run from panels.npz. No piece outline in it."""
    doc = connect.zippers_doc(box, write=False)
    assert doc is not None
    [z] = doc["zippers"]
    [o] = _fin(box)["openings"]
    assert z["source"] == "finished" and z["run_3d_mm"] == o["run_3d_mm"]
    assert z["length_mm"] == o["length_mm"] and z["zipper"] == o["zipper"]
    assert "cut_mm" not in json.dumps(doc) and "profile_mm" not in json.dumps(doc)
    old = tmp_path / "old"
    shutil.copytree(box, old)
    fin = _fin(old)
    for x in fin["openings"]:
        for k in ("run_3d_mm", "edges_3d", "length_3d_mm"):
            x.pop(k)
    (old / "finished.json").write_text(json.dumps(fin))
    (old / connect.ZIPPERS_JSON).unlink(missing_ok=True)
    again = connect.zippers_doc(old)
    assert again is not None and (old / connect.ZIPPERS_JSON).is_file()
    [z2] = again["zippers"]
    assert z2["source"] == "panels" and z2["run_3d_mm"] == z["run_3d_mm"]
    assert z2["edges_3d"] == z["edges_3d"]
    # kept while current, made again when finished.json changes
    assert connect.zippers_doc(old) == again


def test_a_cover_without_open_sides_has_no_zippers(tmp_path: Path) -> None:
    d = tmp_path / "plain"
    d.mkdir()
    assert connect.zippers_doc(d) is None  # not exported
    (d / "finished.json").write_text(json.dumps({"pieces": []}))
    assert connect.zippers_doc(d) == {"format": connect.ZIPPERS_FORMAT, "zippers": [],
                                      "warnings": []}  # fmt: skip
