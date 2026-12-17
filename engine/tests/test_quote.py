"""The webshop proposal (ADR-061): every product gives sane pieces, fabric and a price."""

import pytest
from coverengine import quote
from coverengine.errors import CoverError
from coverengine.params import Registry

PARAMS = Registry.load(None).resolve()


@pytest.mark.parametrize("product", sorted(quote.PRODUCTS))
def test_every_product_gives_a_proposal(product: str) -> None:
    q = quote.proposal(product, {}, PARAMS)
    assert q["pieces"] and q["fabric_m2"] >= q["cover_area_m2"] > 0
    assert q["roll_m"] > 0
    if q["shape"] == "cone round":  # a small round barbecue cover: one per full metre round it
        d = q["sizes_cm"]["diameter_cm"]
        assert q["vents"] == max(1, int(3.14159 * d // 100))
    else:
        assert q["vents"] >= 4  # at least one per side
    p = q["price"]
    assert 0 < p["cost_eur"] < p["sale_ex_vat_eur"] < p["sale_eur"]
    # no cut piece wider than the roll
    roll = float(PARAMS["roll.usable_width_mm"]) / 10
    assert all(min(x["cut_width_cm"], x["cut_height_cm"]) <= roll for x in q["pieces"])


def test_a_dining_set_with_chairs_is_wider_and_gets_balloons() -> None:
    alone = quote.proposal("dining_set", {"table_length_cm": 340, "chairs": False}, PARAMS)
    seated = quote.proposal("dining_set", {"table_length_cm": 340, "chairs": True}, PARAMS)
    assert seated["sizes_cm"]["depth_cm"] > alone["sizes_cm"]["depth_cm"] + 60
    assert seated["balloons"] == 4  # 340 cm: one per 110 cm (owner: 3 to 4)
    assert seated["price"]["sale_eur"] > alone["price"]["sale_eur"]


def test_sizes_outside_the_range_are_refused() -> None:
    with pytest.raises(CoverError):
        quote.proposal("sofa", {"length_cm": 5000}, PARAMS)
    with pytest.raises(CoverError):
        quote.proposal("spaceship", {}, PARAMS)


def test_the_preview_is_a_glb() -> None:
    assert quote.preview_glb("corner_sofa", {}, PARAMS)[:4] == b"glTF"


@pytest.mark.parametrize("product", ["dining_set", "round_set"])
def test_pushed_in_chairs_stand_inside_the_widened_cover(product: str) -> None:
    """The owner, 5 Oct 2026: the cover is made wider so the chairs fit underneath it."""
    import numpy as np

    given = {"chairs": True}
    cover = quote.cover_mesh(product, given, PARAMS)
    under = quote.under_cover(product, given, PARAMS)
    lo, hi = cover.bounds
    assert under.vertices[:, 2].max() < hi[2]  # the chair backs below the top
    if product == "round_set":
        assert np.hypot(under.vertices[:, 0], under.vertices[:, 1]).max() < hi[0]
    else:
        assert (under.vertices[:, :2] > lo[:2]).all() and (under.vertices[:, :2] < hi[:2]).all()


def test_balloons_show_in_the_scene_and_touch_the_roof() -> None:
    import trimesh

    given = {"table_length_cm": 220, "chairs": True}
    with_b = trimesh.load(
        trimesh.util.wrap_as_stream(quote.scene_glb("dining_set", given, PARAMS, "balloons")),
        file_type="glb",
    )
    without = trimesh.load(
        trimesh.util.wrap_as_stream(quote.scene_glb("dining_set", given, PARAMS, "none")),
        file_type="glb",
    )
    assert any("balloon" in n for n in with_b.geometry)
    assert not any("balloon" in n for n in without.geometry)
    balls = quote.balloons_mesh("dining_set", given, PARAMS)
    roof = quote.cover_mesh("dining_set", given, PARAMS, "balloons")
    assert balls is not None and abs(balls.bounds[1][2] - roof.bounds[1][2]) < 1.0


def test_a_flat_lounger_gets_a_low_cover_and_a_headrest_is_an_option() -> None:
    """The owner, 7 Oct 2026: a lounger has no headrest by default; with one, the cover is high
    over the head and low over the body, lying the same way as the lounger."""
    import numpy as np

    p = Registry.load(None).resolve()
    flat = quote.cover_mesh("lounger", {"height_cm": 40}, p)
    assert flat.bounds[1][2] == pytest.approx((40 + 2.5) * 10, abs=1)  # one low box
    head = {"height_cm": 40, "headrest": True, "headrest_height_cm": 80, "headrest_length_cm": 50}
    m = quote.cover_mesh("lounger", head, p)
    ext = m.bounds[1] - m.bounds[0]
    assert ext[0] > ext[1]  # along the lounger, as the furniture lies
    assert m.bounds[1][2] == pytest.approx((80 + 2.5) * 10, abs=1)
    body = m.vertices[m.vertices[:, 0] < 0]
    assert body[:, 2].max() == pytest.approx((40 + 2.5) * 10, abs=1)  # low over the body
    under = quote.under_cover("lounger", quote.full_sizes("lounger", head), p)
    top = under.vertices[:, 2] > under.vertices[:, 2].max() - 1
    assert np.sign(under.vertices[top, 0].mean()) == np.sign(
        m.vertices[m.vertices[:, 2] > m.vertices[:, 2].max() - 1, 0].mean()
    )


def test_the_headrest_sizes_are_asked_only_with_a_headrest() -> None:
    fields = {
        f["key"]: f
        for f in quote.options(Registry.load(None).resolve())["products"]["lounger"]["fields"]
    }
    assert fields["headrest"]["min"] is None and fields["headrest"]["default"] is False
    assert fields["headrest_height_cm"]["requires"] == "headrest"


def test_a_piece_exactly_one_roll_wide_is_laid_along_the_roll() -> None:
    """Review 10 Dec 2026: a 290 cm round top split into 2 x 145.0 cm strips is, with the
    allowance, 1480.000000000102 mm wide by float noise; each 293 cm strip was then laid across
    the roll and counted as 148 cm of it (219 cm sold for less than 218 cm). Only the float
    edge is fixed: whether a bigger cover may ever be cheaper is the owner's question #133."""
    g = {"table_height_cm": 40, "chairs": True}
    # the review's case had a 15 mm allowance: 2 x 145.0 + 2 x 1.5 cm is the roll's 148 cm
    # (the workshop's 30 mm since ADR-186 splits that top in three)
    params = Registry.load(None).resolve(trial={"stitching.allowance_mm": 15})
    a = quote.proposal("round_set", {**g, "table_diameter_cm": 218}, params)
    b = quote.proposal("round_set", {**g, "table_diameter_cm": 219}, params)
    assert b["roll_m"] >= a["roll_m"]
    assert b["price"]["sale_eur"] >= a["price"]["sale_eur"]
    # the top's strips lie along the roll: the roll is at least as long as each strip
    strips = [x for x in b["pieces"] if x["name"].startswith("top")]
    assert len(strips) == 2
    assert all(b["roll_m"] * 100 >= max(x["cut_width_cm"], x["cut_height_cm"]) for x in strips)


@pytest.mark.parametrize(
    ("product", "given"),
    [
        ("item", {"length_cm": 30, "width_cm": 141, "height_cm": 138}),
        ("item", {"length_cm": 150, "width_cm": 250, "height_cm": 150}),
        (
            "bbq_gas",
            {
                "width_cm": 156,
                "depth_cm": 40,
                "closed_height_cm": 160,
                "shelf_height_cm": 40,
                "hood_width_cm": 40,
            },
        ),  # fmt: skip
    ],
)
def test_every_cut_wall_fits_the_roll_one_way(product: str, given: dict) -> None:
    """Review 10 Dec 2026: the item's back wall was cut 149.0 x 148.5 cm on a roll with 148 cm
    usable (CLAUDE.md rule 5); with the hem below it, it is now split."""
    q = quote.proposal(product, given, PARAMS)
    roll = float(PARAMS["roll.usable_width_mm"]) / 10
    for x in q["pieces"]:
        assert min(x["cut_width_cm"], x["cut_height_cm"]) <= roll, x
    assert any(x["name"] == "back-1" for x in q["pieces"])


def test_a_wall_higher_than_long_gets_its_hem_below_and_fits_the_roll() -> None:
    """Found by the property test (10 Dec 2026): a 136 x 143 cm item, 30 deep: its back wall is
    145.5 high and 141 long; the hem was added to its length, so the cut (148.5 x 149) looked
    wider than the roll both ways. The hem goes below: 144 wide, 153.5 high."""
    q = quote.proposal("item", {"length_cm": 30, "width_cm": 136, "height_cm": 143}, PARAMS)
    roll = float(PARAMS["roll.usable_width_mm"]) / 10
    back = next(x for x in q["pieces"] if x["name"] == "back")
    assert min(back["cut_width_cm"], back["cut_height_cm"]) <= roll
    hem = float(PARAMS["hem.allowance_mm"]) / 10
    assert max(back["cut_width_cm"], back["cut_height_cm"]) >= back["width_cm"] + hem
