"""Property-based tests for the price maths (engine/coverengine/costing.py).

From the review of 10 Dec 2026 (docs/reviews/2026-12-10/property-tests.md); in the suite since
question #135 (owner, 10 Dec 2026). A known finding not fixed yet is a strict xfail.
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any

import pytest
from coverengine import costing
from coverengine.params import Registry
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

PARAMS = Registry.load(None).resolve()
BASE = costing.default_price_set(PARAMS)

SETTINGS = settings(max_examples=300, deadline=None,
                    suppress_health_check=[HealthCheck.too_slow])  # fmt: skip

cents = st.integers(min_value=1, max_value=2_000_000).map(lambda c: c / 100)  # 0.01 .. 20 000
money = st.floats(min_value=0.0, max_value=20_000.0, allow_nan=False, allow_infinity=False)
pct = st.floats(min_value=0.0, max_value=200.0, allow_nan=False)
margin_pct = st.floats(min_value=0.0, max_value=95.0, allow_nan=False)
vat = st.sampled_from([0.0, 6.0, 9.0, 11.0, 19.0, 21.0, 25.0, 27.0])
rate = st.floats(min_value=1_000.0, max_value=30_000.0, allow_nan=False)
cur = st.sampled_from(costing.CURRENCIES)
rounding = st.sampled_from(costing.ROUNDINGS)


# ---- round_price ---------------------------------------------------------------------------

STEP = {"1": 1.0, "5": 5.0, "10": 10.0}


@SETTINGS
@given(x=money, r=rounding)
@example(x=10.95, r="0.95").via("boundary")
@example(x=10.0, r="0.95").via("boundary")
@example(x=0.0, r="0.99").via("zero")
def test_round_price_never_below_the_cents_and_ends_as_asked(x: float, r: str) -> None:
    y = costing.round_price(x, r)
    assert y >= round(x, 2) - 1e-9  # "up to the next price"
    if r in STEP:
        assert abs(y / STEP[r] - round(y / STEP[r])) < 1e-9
        assert y - round(x, 2) < STEP[r] + 1e-9  # the *next* one, not one further
    elif r not in ("none", "0.01"):
        assert round(y - math.floor(y + 1e-9), 2) == float(r)  # ends in .95 / .99 / .90
        assert y - round(x, 2) < 1.0 + 1e-9


@SETTINGS
@given(x=money, r=rounding)
def test_round_price_is_idempotent(x: float, r: str) -> None:
    y = costing.round_price(x, r)
    assert costing.round_price(y, r) == y


@SETTINGS
@given(a=money, b=money, r=rounding)
def test_round_price_is_monotone(a: float, b: float, r: str) -> None:
    lo, hi = sorted((a, b))
    assert costing.round_price(lo, r) <= costing.round_price(hi, r)


# ---- currency ------------------------------------------------------------------------------


@SETTINGS
@given(eur=money, r=rate)
def test_idr_and_back(eur: float, r: float) -> None:
    ps = {"exchange": {"idr_per_eur": r}}
    assert math.isclose(costing.to_eur(costing.to_idr(eur, ps), "IDR", ps), eur,
                        rel_tol=1e-12, abs_tol=1e-9)  # fmt: skip


# ---- a channel's price ---------------------------------------------------------------------


@st.composite
def channels(draw: Any) -> dict[str, Any]:
    method = draw(st.sampled_from(costing.METHODS))
    return {
        "method": method,
        "pct": draw(pct if method == "markup" else margin_pct),
        "base": draw(st.sampled_from(costing.BASES)),
        "rounding": draw(rounding),
        "vat_pct": draw(vat),
        "show_vat": draw(st.booleans()),
        "fixed": {},
    }


@SETTINGS
@given(cost=money, extra=money, ch=channels())
@pytest.mark.xfail(
    strict=False,
    reason="review 10 Dec 2026 finding 1: at 25 % VAT net + VAT can be gross - 1"
    " cent (not fixed yet; today's 21 % is not hit)",
)
def test_net_plus_vat_is_gross_to_the_cent(cost: float, extra: float, ch: dict[str, Any]) -> None:
    """An invoice line: ex VAT + VAT = incl. VAT, each as shown (to the cent)."""
    p = costing._price(cost, cost + extra, ch, None)
    assert round(p["net_eur"] + p["vat_eur"], 2) == p["gross_eur"], p


@SETTINGS
@given(cost=money, extra=money, ch=channels())
def test_shown_price_is_the_rounded_one(cost: float, extra: float, ch: dict[str, Any]) -> None:
    p = costing._price(cost, cost + extra, ch, None)
    shown = p["gross_eur"] if ch["show_vat"] else p["net_eur"]
    assert shown == p["shown_eur"]
    assert costing.round_price(p["shown_eur"], ch["rounding"]) == p["shown_eur"]


@SETTINGS
@given(cost=money, extra=money, ch=channels())
def test_price_never_below_its_base(cost: float, extra: float, ch: dict[str, Any]) -> None:
    landed = cost + extra
    p = costing._price(cost, landed, ch, None)
    base = landed if ch["base"] == "landed" else cost
    # in whole cents: with VAT shown the net comes from the rounded gross and may sit one cent
    # under the base (2.285 -> gross 2.42 -> net 2.28); 2.29 - 0.01 in floats is 2.2799999...
    assert round(p["net_eur"] * 100) >= round(base * 100) - 1


@SETTINGS
@given(a=money, b=money, extra=money, ch=channels())
def test_price_monotone_in_cost(a: float, b: float, extra: float, ch: dict[str, Any]) -> None:
    lo, hi = sorted((a, b))
    p_lo = costing._price(lo, lo + extra, ch, None)
    p_hi = costing._price(hi, hi + extra, ch, None)
    assert p_lo["shown_eur"] <= p_hi["shown_eur"]


@SETTINGS
@given(cost=st.floats(min_value=1.0, max_value=20_000.0), m=margin_pct, v=vat, sv=st.booleans())
def test_margin_method_gives_its_margin(cost: float, m: float, v: float, sv: bool) -> None:
    ch = {"method": "margin", "pct": m, "base": "landed", "rounding": "none", "vat_pct": v,
          "show_vat": sv, "fixed": {}}  # fmt: skip
    p = costing._price(cost, cost, ch, None)
    # margin_pct is rounded to 0.1 and the price to the cent
    assert abs(p["margin_pct"] - m) <= 0.05 + 100 * 0.01 / max(p["net_eur"], 0.01) + 1e-9


# ---- fixed prices: what the price import stores comes back as given ------------------------


@SETTINGS
@given(given_=cents, incl=st.booleans(), v=vat, sv=st.booleans(), r=rounding)
def test_fixed_price_roundtrip(given_: float, incl: bool, v: float, sv: bool, r: str) -> None:
    from coverapi import prices_import

    ch = {"method": "markup", "pct": 50.0, "base": "landed", "rounding": r, "vat_pct": v,
          "show_vat": sv, "fixed": {}}  # fmt: skip
    ch["fixed"]["M1"] = prices_import.stored_price(given_, incl, ch)
    p = costing._price(123.0, 150.0, ch, "M1")
    assert (p["gross_eur"] if incl else p["net_eur"]) == given_
    incl_, ex_ = prices_import.incl_ex(ch["fixed"]["M1"], ch)
    assert (incl_ if incl else ex_) == given_
    assert (incl_, ex_) == (p["gross_eur"], p["net_eur"])


# ---- a whole costing -----------------------------------------------------------------------


@st.composite
def price_sets(draw: Any) -> dict[str, Any]:
    ps = copy.deepcopy(BASE)
    ps["exchange"]["idr_per_eur"] = draw(rate)
    for f in ps["fabrics"]:
        f["currency"] = draw(cur)
        f["price"] = draw(money) * (ps["exchange"]["idr_per_eur"] if f["currency"] == "IDR" else 1)
        f["waste_pct"] = draw(st.floats(min_value=0, max_value=50))
    for c in ps["components"]:
        c["price"] = draw(st.floats(min_value=0, max_value=100))
    ps["labour"]["in_cost"] = draw(st.booleans())
    ps["labour"]["rate"] = draw(st.floats(min_value=0, max_value=100))
    ps["cost"]["materials_markup_pct"] = draw(st.floats(min_value=0, max_value=100))
    for name in costing.CHANNELS:
        ps["channels"][name].update(draw(channels()))
        ex = ps["channels"][name]["extras"]
        ex["shipping"]["amount"] = draw(st.floats(min_value=0, max_value=100))
        ex["duties"]["mode"] = draw(st.sampled_from(costing.DUTY_MODES))
        ex["duties"]["value"] = draw(st.floats(min_value=0, max_value=50))
    assert costing.validate(ps) == [], costing.validate(ps)
    return ps


facts_st = st.fixed_dictionaries({
    "fabric_m": st.floats(min_value=0.1, max_value=40),
    "piece": st.integers(min_value=1, max_value=40),
    "seam_m": st.floats(min_value=0, max_value=60),
    "hem_m": st.floats(min_value=0, max_value=30),
    "vent": st.integers(min_value=0, max_value=20),
    "cord_m": st.floats(min_value=0, max_value=30),
    "balloon": st.integers(min_value=0, max_value=4),
})  # fmt: skip


@SETTINGS
@given(facts=facts_st, ps=price_sets())
def test_costing_sums_add_up(facts: dict[str, Any], ps: dict[str, Any]) -> None:
    c = costing.costing(facts, ps)
    assert c["cost_eur"] == round(sum(x["eur"] for x in c["lines"]), 2)
    parts = c["fabric_eur"] + c["components_eur"] + c["materials_markup_eur"] + c["labour_eur"]
    assert abs(parts - c["cost_eur"]) <= 0.02 + 1e-9  # four rounded sums vs one
    for ch in c["channels"].values():
        assert ch["landed_eur"] == round(c["cost_eur"] + ch["extras_eur"], 2)


@SETTINGS
@given(facts=facts_st, ps=price_sets(), extra=st.floats(min_value=0.01, max_value=20))
def test_costing_monotone_in_fabric(facts: dict[str, Any], ps: dict[str, Any], extra: float
                                    ) -> None:  # fmt: skip
    more = {**facts, "fabric_m": facts["fabric_m"] + extra}
    a, b = costing.costing(facts, ps), costing.costing(more, ps)
    assert a["cost_eur"] <= b["cost_eur"]
    for name in costing.CHANNELS:
        assert a["channels"][name]["shown_eur"] <= b["channels"][name]["shown_eur"]


@SETTINGS
@given(facts=facts_st, ps=price_sets())
def test_costing_same_in_idr_as_in_eur(facts: dict[str, Any], ps: dict[str, Any]) -> None:
    """A component priced in rupiah at the fixed rate costs what it costs in euros."""
    idr = copy.deepcopy(ps)
    for c in idr["components"]:
        if c["currency"] == "EUR":
            c["price"], c["currency"] = c["price"] * ps["exchange"]["idr_per_eur"], "IDR"
    a, b = costing.costing(facts, ps), costing.costing(facts, idr)
    assert abs(a["cost_eur"] - b["cost_eur"]) <= 0.01 * len(a["lines"]) + 1e-9


@SETTINGS
@given(ps=price_sets())
def test_price_set_survives_json_and_normalised(ps: dict[str, Any]) -> None:
    back = costing.normalised(json.loads(json.dumps(ps)))
    assert costing.validate(back) == []
    assert costing.normalised(back) == back  # idempotent


@SETTINGS
@given(ps=price_sets(), data=st.data())
@pytest.mark.xfail(
    strict=True,
    reason="review 10 Dec 2026 finding 6: a rounding sent as a JSON number is"
    " refused (not fixed yet)",
)
def test_normalised_reads_numbers_the_page_sends_as_text(ps: dict[str, Any], data: Any) -> None:
    """The page may send "12,5" or 0.95 as a number for the rounding (normalised's docstring)."""
    sent = copy.deepcopy(ps)
    for ch in sent["channels"].values():
        ch["pct"] = str(ch["pct"]).replace(".", ",")
        r = ch["rounding"]
        if r != "none" and data.draw(st.booleans(), label=f"rounding {r} as a number"):
            ch["rounding"] = float(r) if "." in r else int(r)
    back = costing.normalised(json.loads(json.dumps(sent)))
    assert costing.validate(back) == [], costing.validate(back)


# ---- the Odoo mapping (apps/api/coverapi/odoo.py) gives the same prices ----------------------


def _odoo_price(x: float, rule: dict[str, float]) -> float:
    """Odoo's pricelist rounding as documented for product.pricelist.item (_compute_price):
    float_round(price, precision_rounding=price_round) (HALF-UP, to the *nearest* multiple),
    then + price_surcharge. A model of Odoo, not Odoo itself: an assumption to confirm."""
    from decimal import ROUND_HALF_UP, Decimal

    step = Decimal(str(rule["price_round"]))
    q = (Decimal(str(x)) / step).quantize(Decimal(1), rounding=ROUND_HALF_UP) * step
    return float(q) + rule["price_surcharge"]


@SETTINGS
@given(x=st.floats(min_value=1.0, max_value=20_000.0), r=rounding)
@example(x=10.20, r="0.95").via("plain example: ours 10.95, Odoo 9.95")
@example(x=12.00, r="5").via("plain example: ours 15, Odoo 10")
@pytest.mark.xfail(
    strict=True,
    reason="review 10 Dec 2026 finding 7: Odoo rounds to the nearest, we round"
    " up; check against Odoo before syncing",
)
def test_odoo_rule_matches_round_price(x: float, r: str) -> None:
    from coverapi import odoo

    assert round(_odoo_price(x, odoo._round_rule(r)), 2) == costing.round_price(x, r)
