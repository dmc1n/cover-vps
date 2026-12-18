"""The fabric on the roll nested on the pieces' true shape (ADR-166, ADR-187): pieces that fit
side by side share the roll's width, the result is cached by the pieces' outlines, the vent
membrane is another material, and the costing uses the nest only when the price set says so.
Sparrow nests by default, reproducibly, and writes the marker; a piece wider than the roll in
every turn falls back to the raster rule."""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import shapely
from coverengine import costing
from coverengine.export import nest
from coverengine.params import Registry

PARAMS = Registry.load(None).resolve()


def _rect(w: float, h: float) -> list[list[float]]:
    return [[0.0, 0.0], [w, 0.0], [w, h], [0.0, h]]


def _model(tmp_path: Path, pieces: list[dict[str, Any]], rows_mm: float) -> Path:
    d = tmp_path / "models" / "nest-model"
    d.mkdir(parents=True)
    for p in pieces:
        p.setdefault("quantity", 1)
        p.setdefault("edges", [{"kind": "hem", "length_mm": 1000.0}])
        p.setdefault("area_m2", 0.1)
    fin = {"pieces": pieces, "sheet": {"roll_length_mm": rows_mm}}
    (d / "finished.json").write_text(json.dumps(fin), encoding="utf-8")
    return d


FAST = {"evaluations": 200000}  # a small budget: the tests' pieces are few


def test_two_pieces_narrower_than_half_the_roll_lie_side_by_side() -> None:
    cfg = {**nest.settings(PARAMS), **FAST, "angle_step_deg": 0}  # any turn (ADR-187)
    assert cfg["engine"] == "sparrow"
    a = cfg["usable_mm"] / 2 - 4 * cfg["cell_mm"]
    out = nest.nest([("panel", np.array(_rect(a, 1000.0)), 2)], cfg)
    assert out["pieces"] == 2 and out["too_wide"] == 0
    # Sparrow lays these two end to end (2 x a); the raster rule, run beside it, side by side
    assert out["engine"] == "raster" and out["sparrow_mm"] == pytest.approx(2 * a, abs=1.0)
    assert out["length_mm"] == pytest.approx(1000.0, abs=2 * cfg["cell_mm"])


def test_the_raster_rule_lays_them_side_by_side_too() -> None:
    cfg = {**nest.settings(PARAMS), "engine": "raster", "angle_step_deg": 15}
    a = (cfg["usable_mm"] - 4 * cfg["gap_mm"] - 4 * cfg["cell_mm"]) / 2  # the raster rounds up
    out = nest.nest([("panel", np.array(_rect(a, 1000.0)), 2)], cfg)
    assert out["engine"] == "raster" and out["pieces"] == 2 and out["too_wide"] == 0
    assert out["length_mm"] == pytest.approx(1000.0, abs=2 * cfg["cell_mm"] + cfg["gap_mm"])


def test_a_piece_keeps_its_grain_long_side_along_the_roll_turned_only_end_for_end() -> None:
    """ADR-191 (Wahab, 18 Dec 2026): a piece turns 180 degrees only, its long side (the grain,
    as the workshop lists it) along the roll; one drawn upright, taller than the roll is wide,
    starts a quarter turn round."""
    cfg = {**nest.settings(PARAMS), **FAST}
    assert cfg["angle_step_deg"] == 180 and cfg["long_side_along"]
    tall = np.array(_rect(1000.0, cfg["usable_mm"] + 250.0))
    assert nest._piece_angles(tall, cfg) == [90.0, 270.0]
    assert nest._piece_angles(np.array(_rect(2000.0, 500.0)), cfg) == [0.0, 180.0]
    out = nest.nest([("top", tall, 1)], cfg)
    assert out["engine"] == "sparrow" and out["too_wide"] == 0
    assert out["length_mm"] == pytest.approx(cfg["usable_mm"] + 250.0, abs=1.0)
    assert all(round(p["rotation_deg"]) % 360 in (90, 270) for p in out["placed"])
    raster = nest.nest([("top", tall, 1)], {**cfg, "engine": "raster"})
    assert raster["too_wide"] == 0


def test_a_curved_piece_nests_shorter_than_its_rectangle() -> None:
    """Two quarter discs fit together where their bounding boxes would not."""
    cfg = {**nest.settings(PARAMS), **FAST}
    r = cfg["usable_mm"] * 0.9
    t = np.linspace(0, np.pi / 2, 40)
    quarter = np.vstack([[0.0, 0.0], np.c_[r * np.cos(t), r * np.sin(t)]])
    out = nest.nest([("quarter", quarter, 2)], cfg)
    assert out["length_mm"] < 2 * r


def test_the_nest_is_cached_by_the_pieces_and_skips_the_membrane(tmp_path: Path) -> None:
    pieces = [
        {"name": "top", "cut_mm": _rect(1200.0, 800.0)},
        {"name": "vent-membrane", "cut_mm": _rect(280.0, 250.0), "quantity": 4},
    ]
    d = _model(tmp_path, pieces, 2000.0)
    cache = nest.cache_dir(d.parent)
    assert cache == tmp_path / "nest-cache"
    assert nest.for_model(d, PARAMS, cache) is None
    first, made = nest.make(d, PARAMS, cache)
    assert made and first["pieces"] == 1
    again, made = nest.make(d, PARAMS, cache)
    assert not made and again == first
    assert nest.for_model(d, PARAMS, cache) == first
    # a changed piece is another key: not nested yet
    fin = json.loads((d / "finished.json").read_text())
    fin["pieces"][0]["cut_mm"] = _rect(1200.0, 900.0)
    (d / "finished.json").write_text(json.dumps(fin))
    assert nest.for_model(d, PARAMS, cache) is None


def test_the_costing_uses_the_nest_only_when_the_price_set_says_so(tmp_path: Path) -> None:
    d = _model(tmp_path, [{"name": "top", "cut_mm": _rect(1200.0, 800.0)}], 2000.0)
    cache = nest.cache_dir(d.parent)
    nested, _ = nest.make(d, PARAMS, cache)
    f = costing.model_facts(d, PARAMS, cache)
    assert f["fabric_m"] == 2.0
    assert f["fabric_m_nest"] == pytest.approx(nested["length_mm"] / 1000)
    assert costing.model_facts(d, PARAMS)["fabric_m_nest"] is None
    ps = costing.default_price_set(PARAMS)
    assert ps["cost"]["fabric_nested"] is False
    rows = costing.costing(f, ps, "nest-model")
    assert rows["fabric_nested"] is False and rows["facts"]["fabric_m"] == 2.0
    ps["cost"]["fabric_nested"] = True
    assert costing.validate(ps) == []
    on = costing.costing(f, ps, "nest-model")
    assert on["fabric_nested"] is True
    assert on["facts"]["fabric_m"] == pytest.approx(f["fabric_m_nest"])
    assert on["fabric_eur"] < rows["fabric_eur"]
    assert "nested on the pieces' shape" in on["lines"][0]["note"]
    ps["cost"]["fabric_nested"] = "yes"
    assert "fabric metres from the nest: yes or no" in costing.validate(ps)


def test_the_nest_is_never_longer_than_the_rows(tmp_path: Path) -> None:
    d = _model(tmp_path, [{"name": "top", "cut_mm": _rect(1200.0, 800.0)}], 500.0)
    cache = nest.cache_dir(d.parent)
    nest.make(d, PARAMS, cache)
    assert costing.model_facts(d, PARAMS, cache)["fabric_m_nest"] == 0.5


def test_sparrow_gives_the_same_nest_every_run() -> None:
    """One thread, a fixed seed and an evaluation budget (ADR-187): the cache key's promise."""
    cfg = {**nest.settings(PARAMS), **FAST}
    t = np.linspace(0, np.pi / 2, 30)
    quarter = np.vstack([[0.0, 0.0], np.c_[900 * np.cos(t), 900 * np.sin(t)]])
    pieces = [("quarter", quarter, 3), ("panel", np.array(_rect(500.0, 300.0)), 2)]
    assert nest.nest(pieces, cfg) == nest.nest(pieces, cfg)


def test_a_piece_wider_than_the_roll_falls_back_to_the_raster_rule() -> None:
    cfg = {**nest.settings(PARAMS), **FAST}
    wide = cfg["usable_mm"] + 200
    out = nest.nest([("top", np.array(_rect(wide, wide)), 1)], cfg)
    assert out["engine"] == "raster" and out["too_wide"] == 1 and "placed" not in out


def test_the_marker_lays_every_copy_on_the_roll_without_overlap(tmp_path: Path) -> None:
    """The marker (ADR-187): <key>.svg and <key>.dxf beside the cached result; the pieces where
    the nest put them, inside the roll's width and length, none over another."""
    import ezdxf

    t = np.linspace(0, np.pi / 2, 30)
    quarter = [[0.0, 0.0], *([900 * np.cos(a), 900 * np.sin(a)] for a in t)]
    pieces = [
        {"name": "top", "cut_mm": quarter, "quantity": 2},
        {"name": "skirt", "cut_mm": _rect(1300.0, 400.0)},
        {"name": "vent-membrane", "cut_mm": _rect(310.0, 280.0), "quantity": 4},
    ]
    d = _model(tmp_path, pieces, 3000.0)
    cache = nest.cache_dir(d.parent)
    out, made = nest.make(d, PARAMS, cache)
    assert made and out["engine"] == "sparrow" and out["pieces"] == 3
    assert out["length_mm"] < 1300.0 + 2 * 900.0  # shorter than end to end
    (key,) = [f.stem for f in cache.glob("*.json")]
    assert (cache / f"{key}.svg").is_file()
    rings = {"top": np.array(quarter), "skirt": np.array(_rect(1300.0, 400.0))}
    polys = [shapely.Polygon(nest.placed_outline(rings[p["name"]], p)) for p in out["placed"]]
    usable = out["settings"]["usable_mm"]
    for i, a in enumerate(polys):
        x0, y0, x1, y1 = a.bounds
        assert -0.5 <= y0 and y1 <= usable + 0.5 and -0.5 <= x0 and x1 <= out["length_mm"] + 0.5
        assert all(a.intersection(b).area < 1.0 for b in polys[i + 1 :])
    assert sum(p.area for p in polys) / 1e6 == pytest.approx(out["area_m2"], abs=0.001)
    doc = ezdxf.readfile(cache / f"{key}.dxf")
    cut = [e for e in doc.modelspace() if e.dxf.layer == "CUT"]
    assert len(cut) == 3
