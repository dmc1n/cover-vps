"""The fabric on the roll nested on the pieces' true shape (ADR-166): pieces that fit side by
side share the roll's width, the result is cached by the pieces' outlines, the vent membrane is
another material, and the costing uses the nest only when the price set says so."""

import json
from pathlib import Path
from typing import Any

import pytest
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


def test_two_pieces_narrower_than_half_the_roll_lie_side_by_side() -> None:
    cfg = nest.settings(PARAMS)
    a = (cfg["usable_mm"] - 4 * cfg["gap_mm"] - 4 * cfg["cell_mm"]) / 2  # the raster rounds up
    out = nest.nest([("panel", [*map(tuple, _rect(a, 1000.0))], 2)], cfg)  # type: ignore[list-item]
    assert out["pieces"] == 2 and out["too_wide"] == 0
    assert out["length_mm"] == pytest.approx(1000.0, abs=2 * cfg["cell_mm"] + cfg["gap_mm"])


def test_a_curved_piece_nests_shorter_than_its_rectangle() -> None:
    """Two quarter discs fit together where their bounding boxes would not."""
    import numpy as np

    cfg = nest.settings(PARAMS)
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
