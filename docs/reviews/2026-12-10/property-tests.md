# Property-based tests, 10 Dec 2026

Hypothesis 6.170 was used only inside a temporary worktree (`uv run --with hypothesis`), at HEAD
`2517d5f`. The test files are in `docs/reviews/2026-12-10/pbt-tests/`. They are proposals and
are not wired into the suite: `pbt-tests/` is outside `testpaths`, and hypothesis is not a dev
dependency. To run them from a checkout:

    cp docs/reviews/2026-12-10/pbt-tests/*.py /some/dir/ && uv run --with hypothesis pytest /some/dir

Result: 47 tests. 36 pass. 11 fail on real bugs or on inconsistencies that need a decision.
Every failure was shrunk and then reproduced with a plain call. Four properties turned out to be
wrong, and they were corrected before this tally.

## What was tested

| Area | Property | Holds? |
|---|---|---|
| `costing.round_price` | result ≥ the cents; ends as asked (.95/.99/.90, whole 1/5/10); it is the *next* such price, not one further | yes |
| | idempotent; monotone | yes |
| `costing.to_eur`/`to_idr` | IDR → EUR roundtrip at any fixed rate | yes |
| `costing._price` (channel price) | shown price = the rounded one; net ≥ base; monotone in cost; the margin method gives its margin (±0.1 %) | yes |
| | **net + VAT = gross, to the cent** | **no** (finding 1) |
| fixed prices (`prices_import.stored_price` → `_price` / `incl_ex`) | a sheet price incl. or ex VAT comes back exactly, for every VAT rate, show_vat and rounding | yes |
| `costing.costing` (whole cover, random valid price sets) | cost = Σ lines; sections add up (±2 ct); landed = cost + extras; monotone in fabric metres; a component priced in IDR at the fixed rate costs what it costs in EUR | yes |
| `costing.normalised` / `validate` | JSON roundtrip and normalised are idempotent and stay valid | yes |
| | the rounding sent as a number (normalised's docstring) | **no** (finding 6) |
| `odoo._round_rule` vs `round_price` | oracle: Odoo's pricelist rounding reproduces our price | **no** (finding 7, needs a check against Odoo) |
| `prices_import.parse_price` | NL/EN/plain/"€ 1.234,95"/"99,-"/"1234.95 EUR" all read back exactly | yes |
| | never raises; result is None or > 0 and finite | **no** (finding 5) |
| | "0,50" / "0.500" read as half a euro | **no** (finding 5) |
| | "EUR249" / "249EUR" | **no** (finding 5, minor) |
| `drawn.*` geometry (box, sloped box, L, round, cone, hip box, outline) via every configurator product | **closed cover: every open edge is the hem at z = 0** (the skirt at one height), no edge shared by > 2 faces | yes |
| | box area = top + walls exactly; top strips ≤ roll; free outlines (random star shapes) closed and level, top area = outline area; round covers closed with N bands | yes |
| `quote.proposal` over every product and every in-range size | builds, or refuses with a CoverError (shop: 400) | **no** (finding 3) |
| | every cut piece fits the roll one way (the docstring's company rule) | **no** (finding 2) |
| | cut area ≥ cover area; sale ≥ ex VAT ≥ cost > 0; vents ≥ sides; cord and hem > 0 | yes |
| | a bigger plan size never has a smaller cover area | yes |
| | a bigger plan size never sells for less | **no** (finding 4) |
| DXF: `export/dxf.SheetWriter` → `export/cutview.read` + `find_pieces` (R12, R2000, R2010) | the written pieces come back with the same count and area, each with its opening (vent hole); a rounded rectangle's area is w·h − (4−π)r² | yes |

## Real bugs

### 1. ex VAT + VAT ≠ incl. VAT (1 cent), and half cents are rounded down
- `engine/coverengine/costing.py:631-633` (`_price`). The same pattern is in `apps/api/coverapi/dealer_embed.py:377-387`.
- Minimal case: `_price(0, 2.0, {method: markup, pct: 0, base: landed, rounding: "0.90", vat_pct: 25, show_vat: False})`.
- Expected: net 2.90, VAT 0.73, gross 3.63. Actual: net 2.90, VAT 0.73, gross **3.62**. Net and gross are rounded separately with Python's `round()`. That rounds half to even on binary floats, so 3.625 becomes 3.62 while 0.725000…1 becomes 0.73.
- A scan of every cent price from €0.01 to €999.99 with show_vat off and rounding "none" found 3,227 mismatches at 25 % VAT. It found none at 21 % or 9 %. Today's channels use 21 % and are not hit. A dealer or channel at 25 % (DK/SE), or any rate that makes exact half cents, is.
- Fix: work in `Decimal` cents with `ROUND_HALF_UP`, and derive the third amount from the other two. With show_vat on: `vat = gross − net`. With show_vat off: `gross = net + vat`, where `vat = round_half_up(net × rate)`. Apply the same fix in `round_price` (`round(x, CENTS)`).

### 2. A wall larger than the roll both ways is neither split nor counted correctly
- `engine/coverengine/drawn.py:160-170` (`box`: only the top is split into strips). `engine/coverengine/quote.py:272-281` puts the piece in as `(cw, ch)` with both sides larger than the roll. `_shelf` (`quote.py:230`) then lays it as one row of height `ch`.
- Minimal case: `proposal("item", {length_cm: 30, width_cm: 141, height_cm: 138})`. The `back` piece is cut 149.0 × 148.5 cm on a roll with 148 cm usable.
- Expected, per the docstring "pieces no wider than the roll": the wall is split, or the shop refuses or warns. Actual: a piece that cannot be cut, and a roll length that understates the fabric. The webshop's `costing()` warning (`widest_mm`) is never fed by `quote`.
- Every `item` with height ≥ ~136 cm and a side ≥ ~136 cm is affected. The ranges allow 150 × 250.
- Fix: split walls the way `_strips`/`_bands` split the top, or raise a CoverError. At minimum, have `_shelf` assert `min(w, h) <= width`.

### 3. A gas barbecue with the shelf at or above the lid crashes the shop quote (HTTP 500)
- `engine/coverengine/bbq.py:213-216` (`gas` → `_hood`, height 0). `bbq.py:370` clamps the shelf to the closed height, which makes the hood height exactly 0. `trimesh.extrude_polygon` then raises `ValueError: Vertices must be (n,2)`. `apps/api/coverapi/webshop.py:166` catches only `CoverError`.
- Minimal case: `proposal("bbq_gas", {width_cm: 156, depth_cm: 69, closed_height_cm: 100, shelf_height_cm: 100, hood_width_cm: 88})`. The value 99 works; 100 and 110 crash. Both fields' ranges allow it: shelf 40–120, closed 60–160.
- Fix: raise `CoverError("the shelf must be lower than the closed lid")` in `bbq._build` or `quote._sizes`, or give the hood a minimum height. Consider a cross-field rule in `quote_products.json` as well.

### 4. The webshop price jumps down for a bigger cover (float edge plus shelf-order artifact)
Two causes, both in `engine/coverengine/quote.py:262-281`:

- **Float boundary.** `if cw > roll_usable and ch <= roll_usable` has no tolerance. A round table top of 290 cm is split into 2 × 145.0 cm strips. With the allowance that is `1480.000000000102` mm against a usable width of `1480`. The 293 cm strip is not turned and is counted as 148 cm of roll.
  - `round_set {table_diameter_cm: 218 → 219, table_height_cm: 40, chairs: true}`: roll 14.98 m → **13.58 m**, sale €1,697.95 → **€1,559.95**. At 220: 17.69 m, €1,964.95.
  - Box tops hit the same edge whenever depth + ease is an exact multiple of 145 cm.
  - Fix: compare with a tolerance (`<= roll_usable + 1e-6`). Also make `_shelf` reject rects wider than the roll instead of accepting them silently.
- **Shelf heuristic is not monotone.** `corner_sofa {long 150 → 151, short 150, depth 60, back 81, front 30}`: roll 6.89 m → 6.26 m, sale €829.95 → **€768.95** (−€61 for +1 cm). The sort key `-h` alone leaves ties in input order, and first-fit shelves react to 1 cm. A second case: short side 179 → 180 gives −€5.
  - This is an estimate by design ("a simple, honest estimate"), so the owner should decide whether quotes must be monotone. Cheap mitigations: sort by `(-h, -w)`; take the best of a few orders/orientations; or price on `max(shelf, cut_area / usable × factor)`.

### 5. `parse_price` misreads some cells
File: `apps/api/coverapi/prices_import.py:73-104`.

| Cell | Expected | Actual | Line |
|---|---|---|---|
| `"0,500"`, `"0.500"`, `"0.010"`, `"0,001"` | 0.5, 0.5, 0.01, None | **500, 500, 10, 1** | 93: a "thousands group" that starts with `0` |
| `0.004` (a number cell) | None (docstring: "zero or less: None") | **0.0** | 79: rounds first, then has no `> 0` check |
| `float('inf')` (a number cell) | None | **inf** | 79 |
| `"EUR249"`, `"249EUR"` | 249 | None | 81: `\beur\b` needs a word boundary (minor; the docstring shows `"EUR 249"`) |

- Fix: `grouped` should also require `parts[0] != "0"` (or no leading zero); check `> 0` and `math.isfinite` after rounding; use `(?<![a-z])eur(o|os)?(?![a-z])`.
- Impact is low because cells under €1 are rare in a cover price list. A 0.0 fixed price would, however, fail `validate` ("more than 0") for the whole draft.

### 6. A rounding sent as a JSON number is rejected
- `engine/coverengine/costing.py:509` (`normalised`: `str(0.9)` = `"0.9"`, `str(1.0)` = `"1.0"`), checked against `ROUNDINGS` at `:456`.
- `normalised` documents "the rounding a string" as its job. The admin page sends strings, so it is not affected. An API or agent client sending `"rounding": 0.90` or `1.0` gets a validation error. `0.95`, `0.99` and int `1` happen to pass.
- Fix: map numbers through `f"{float(v):.2f}"` / `int`, matched against `ROUNDINGS` by value.

### 7. The Odoo mapping rounds differently (needs a check against Odoo)
- `apps/api/coverapi/odoo.py:36-43`. Our `round_price` rounds **up** to the next .95/1/5/10. Odoo's pricelist `price_round` rounds to the **nearest** value (float_round, half-up), then adds `price_surcharge`. Odoo also applies the rule to the tax-excluded price, while our B2C rounds the price incl. VAT.
- Using a model of Odoo's documented formula: 10.20 @ "0.95" gives ours 10.95, Odoo 9.95. 12.00 @ "5" gives ours 15, Odoo 10. 49.10 @ "1" gives ours 50, Odoo 49.
- The oracle test fails on the first try. This is classified as a probable inconsistency, not a confirmed bug. Confirm with the Odoo version planned for step 2 before syncing pricelists. Exporting fixed prices instead of rules would avoid the problem.

## Wrong properties (fixed in the tests, not bugs)
- **Cut area monotone in size.** Wrong. Going from 2 to 3 strips on a round top makes the bounding rectangles hug the circle better (round_set 218 → 220: cut area 17.52 → 17.46 m²). The test now checks the true cover area only.
- **Cover area monotone in every field.** Wrong for heights. A higher front under the same back shortens the slope, so the true surface can shrink (corner_sofa front 30 → 35: 6.61 → 6.60 m²). The test now checks plan sizes only.
- **Circle hole area within 2 %.** Wrong. Flattening with 0.5 mm chords on a 20 mm radius loses about 2.5 %. The bound is now perimeter × 0.5 mm.
- **DXF generator** made openings larger than their piece. It is now constrained with `assume`.

## Ambiguous spec (owner decision)
- `corner_sofa`: the shop allows depth up to 150 and short side down to 120. Depth > short side is refused in words ("the L shape's sizes do not fit together", HTTP 400). The refusal is correct, but the form lets the customer enter the combination. A cross-field hint would help.
- Whether a webshop quote must be monotone in the sizes (finding 4b).

## Worth adding to the suite
To add these, put hypothesis in the `dev` group. That is the owner's dependency decision; the tests need nothing else.

1. **`test_cover_is_closed_and_the_skirt_is_level`** (geometry). This is the strongest guard on the company rule "skirt at one height, clean seams". It covers every shape through every product range and takes ~3 s at 150 examples.
2. **`test_fixed_price_roundtrip`** and **`test_stored_price_gives_back_the_sheet_price`** pin ADR-113's "exact to the cent" promise.
3. **`test_round_price_*`** (3 tests), **`test_costing_sums_add_up`**, **`test_costing_same_in_idr_as_in_eur`** and **`test_costing_monotone_in_fabric`**: fast, and they cover all of `costing()` with random valid price sets.
4. **`test_every_valid_size_gives_a_cover`** and **`test_proposal_pieces_fit_the_roll`**: add them after fixing findings 2 and 3. They protect the public quote endpoint from 500s and impossible cuts.
5. **`test_net_plus_vat_is_gross_to_the_cent`**: add it with the fix for finding 1.
6. **`test_written_pieces_read_back`** (DXF roundtrip): cheap, and it covers R12 as well as R2000+.
7. **`test_written_prices_read_back`** and **`test_cents_below_one_euro`**: add them with the fix for finding 5.

The plain reproductions at the end of `test_pbt_geometry.py` cover findings 3 and 4. They can go into `engine/tests/test_quote.py` as ordinary regression tests without hypothesis.
