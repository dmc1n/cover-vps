"""Property-based tests for reading money from a price list (apps/api/coverapi/prices_import.py).

From the review of 10 Dec 2026 (docs/reviews/2026-12-10/property-tests.md); in the suite since
question #135 (owner, 10 Dec 2026). A known finding not fixed yet is a strict xfail.
"""

from __future__ import annotations

from typing import Any

import pytest
from coverapi import prices_import as pim
from hypothesis import example, given, settings
from hypothesis import strategies as st

SETTINGS = settings(max_examples=500, deadline=None)

# a price as people write it: whole euros 1 .. 9 999 999 and cents
price_cents = st.integers(min_value=100, max_value=999_999_999)


def _grouped(n: int, sep: str) -> str:
    return f"{n:,}".replace(",", sep)


def nl(c: int) -> str:  # "€ 1.234,95"
    return f"€ {_grouped(c // 100, '.')},{c % 100:02d}"


def en(c: int) -> str:  # "1,234.95"
    return f"{_grouped(c // 100, ',')}.{c % 100:02d}"


def plain(c: int) -> str:  # "1234.95"
    return f"{c // 100}.{c % 100:02d}"


def plain_nl(c: int) -> str:  # "1234,95"
    return f"{c // 100},{c % 100:02d}"


def dash(c: int) -> str:  # "1.234,-" (whole euros)
    return f"{_grouped(c // 100, '.')},-"


def eur_suffix(c: int) -> str:  # "1234.95 EUR"
    return f"{plain(c)} EUR"


def eur_prefix(c: int) -> str:  # "EUR 249" (the docstring's own example)
    return f"EUR {c // 100}"


@SETTINGS
@given(c=price_cents, fmt=st.sampled_from([nl, en, plain, plain_nl, eur_suffix]))
@example(c=123495, fmt=nl).via("docstring")
@example(c=123495, fmt=en).via("docstring")
def test_written_prices_read_back(c: int, fmt: Any) -> None:
    assert pim.parse_price(fmt(c)) == c / 100


@SETTINGS
@given(c=price_cents, fmt=st.sampled_from([dash, eur_prefix]))
def test_whole_euros_read_back(c: int, fmt: Any) -> None:
    assert pim.parse_price(fmt(c)) == c // 100


@SETTINGS
@given(c=price_cents)
@pytest.mark.xfail(
    strict=True, reason="review 10 Dec 2026 finding 5: 'EUR249' is not read (not fixed yet)"
)
def test_eur_written_against_the_number(c: int) -> None:
    """'EUR249' and '249EUR' are as clear as 'EUR 249'."""
    assert pim.parse_price(f"EUR{c // 100}") == c // 100
    assert pim.parse_price(f"{c // 100}EUR") == c // 100


@SETTINGS
@given(v=st.one_of(st.text(max_size=20), st.floats(), st.integers(), st.none(), st.booleans()))
@pytest.mark.xfail(
    strict=True, reason="review 10 Dec 2026 finding 5: 0.004 and inf come back (not fixed yet)"
)
def test_never_raises_and_only_positive_finite(v: Any) -> None:
    out = pim.parse_price(v)
    assert out is None or (isinstance(out, float) and 0 < out < float("inf")), out


@SETTINGS
@given(c=st.integers(min_value=1, max_value=99))
@pytest.mark.xfail(
    strict=True, reason="review 10 Dec 2026 finding 5: '0,500' reads as 500 (not fixed yet)"
)
def test_cents_below_one_euro(c: int) -> None:
    """'0,50' and '0.500' are half a euro, not 50 or 500."""
    assert pim.parse_price(f"0,{c:02d}") == c / 100
    assert pim.parse_price(f"0.{c:02d}0") == c / 100


# ---- stored fixed prices -------------------------------------------------------------------


@SETTINGS
@given(
    g=st.integers(min_value=1, max_value=10_000_000).map(lambda c: c / 100),
    incl=st.booleans(),
    show=st.booleans(),
    vat=st.sampled_from([0.0, 6.0, 9.0, 11.0, 19.0, 21.0, 25.0, 27.0]),
)
def test_stored_price_gives_back_the_sheet_price(g: float, incl: bool, show: bool, vat: float
                                                 ) -> None:  # fmt: skip
    ch = {"vat_pct": vat, "show_vat": show}
    i, e = pim.incl_ex(pim.stored_price(g, incl, ch), ch)
    assert (i if incl else e) == g
