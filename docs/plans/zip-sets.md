# Zip sets: covers with removable side panels, zipped together (owner, 3 Dec 2026)

## What the owner asked

Some covers can be placed next to each other: two or three S46 (Aspen corner 45) in a row. Each
piece of furniture keeps **its own cover**, and the covers are zipped together where they meet.

On a side that can connect, the side wall is a **removable panel**. It is zipped in along three
sides: up one side, along the top, down the other side. The hem along the bottom stays as it is.

- **Used alone:** the panel is zipped in.
- **Connected:** the panel is taken out, and the cover is zipped to its neighbour.

The owner's answers, 3 Dec 2026:

1. **A connector, because it is more universal.** Every open side carries the same zipper
   half. The panel and the connector carry the other half. The connector has a zipper on both
   long edges (a double zipper). So any open side fits any other: left to right, right to right
   when mirrored, and three or more in a row.
2. **The panel is zipped on three sides.** Both verticals and the top. The hem runs on.
3. **The zipper is YKK's waterproof zipper.**
4. **S46 is the first model.** Its two straight end walls are skirt-left and skirt-front-2.

**Change, 3 Dec 2026 (later the same day): the connector is a double zipper, not a fabric
strip.** The owner: "het koppelstuk moet niet breed zijn, is een dubbele rits niet beter, we
willen geen stilstaand water in de koppelstukken" (the connector must not be wide; isn't a
double zipper better; we want no standing water in the connectors). So the connector is one
narrow tape carrying a zipper chain on each edge (or two waterproof zippers joined tape to
tape): no fabric between, no rain flap, no flat area where water can stand. There is no
connector piece to cut and no `connectors.dxf`, so nothing of a zip set goes to the Desk but
its members' own covers. The double zipper is a part on the set's parts list and in its price,
bought by the metre. The matching of openings stays: a double zipper only fits two open sides
with the same zipper run.

## Design

### A cover's open sides (engine)

Per model, set in cover.json:

- `features.connect_sides`: the piece names of the side walls that open, for S46
  `"skirt-left,skirt-front-2"`. Empty means none, which is the default, so nothing changes for
  other covers. **Chosen on the Desk card** (Desk-first, 7 Dec 2026): the Desk is the canonical
  editing surface for the open sides and the zip-set groups; the cover page shows them
  read-only with **Change at the Desk**. A flattened cover with at least one wall that may open
  (`zip_available` on its card) shows the **Zip set** panel before any side is chosen;
  **Save & export** writes the sides through PUT open-sides and the card follows the export.
- Zip-set groups (7 Dec 2026, several per cover): cover.json's top-level `zip_groups`, an
  ordered list of lower-case slugs without repeats, at most 20, for example
  `["aspen", "kota", "portofino"]` for a product sold under three names. Not a parameter: set
  from the Desk card or the cover page (PUT /api/models/<id>/zip-groups, the whole list), read
  live where covers are matched, so a group save exports nothing and keeps an approval.
  - Matching, pairwise: two covers are offered together when they share at least one group;
    a cover without a group goes with none (owner, 9 Dec 2026, ADR-170: the legacy wildcard
    is gone). Never transitive. The zipper run, hem and profile checks still decide.
  - One family per set (ADR-170): a zip set's `family` is the group every member shares
    (chosen in the page's Family dropdown when they share more than one). Only that family's
    covers are offered when adding (GET /api/arrangements/zip-candidates); a cover of another
    family, or of none, is refused when added (attach) and when the set is saved.
  - Legacy: `features.connect_group` (one group) is still read while a cover.json has no
    `zip_groups` key; the key wins even when empty. The next group save writes `zip_groups`
    and drops the scalar in the same write; nothing is migrated in advance. The deprecated
    PUT /api/models/<id>/zip-group (one group) is refused on a cover with more than one group.

Company defaults in config/defaults.yaml, all "to confirm":

| Key | What it sets |
|---|---|
| `connect.zipper` | `"YKK waterproof"`, the name used in the BOM and on pen marks |
| `connect.zipper_allowance_mm` | the seam allowance on a zipper edge, on both the cover and the panel |
| `connect.zipper_eur_per_m` | the price of one metre of zipper chain (two tapes) |
| `connect.slider_eur` | the price of one slider |
| `connect.double_zipper_eur_per_m` | the price of one metre of double zipper, the connector |
| `connect.double_zipper_sliders` | the sliders on one double zipper |
| `connect.minutes_per_m` | the labour minutes per metre of zipper, for information |
| `connect.match_mm` | two open sides take one double zipper within this |
| `connect.snap_mm`, `connect.touch_mm` | how near a dropped member snaps; when two open sides touch |

(`connect.strip_width_mm` and `connect.strip_overlap_mm` of the first draft are gone with the
strip.)

In `finish`:

- **The panel.** An open side's piece keeps its outline and hem. Its non-hem edges become
  `kind: "zipper"`, with mate = the neighbour piece and the zipper allowance in place of the seam
  allowance. On the PEN layer it gets "ZIP" and the zipper's name, ticks at both ends of the zipper
  run, and the label "REMOVABLE SIDE PANEL".
- **The neighbours.** The mating edges on the neighbour pieces become `kind: "zipper"` too, with
  the same allowance.
- **finished.json.** A new `openings` list, one item per open side, with:
  - `piece`;
  - `length_mm`, the zipper run: the sum of the non-hem edges;
  - `profile_mm`, the open side's outline flat, from its net outline: hem first, then the zipper
    run;
  - `plan_mm`, the open side's hem line seen from above, two points in the model's frame, for
    snapping;
  - `group`.
- **Checks.** An open side must be a wall whose hem edge reaches the bottom. Otherwise the audit
  says "check".

**Cost.** For every open side: one zipper run on the cover and one on the panel, which is a full
zipper chain, plus one slider. Zipper metres and labour minutes go into the costing's facts and
lines, so they reach the BOM.

### The connector: a double zipper (engine)

`coverengine.connect.connector(opening_a, opening_b, params)` gives one part, not a piece:

- a double zipper as long as the zipper run;
- `connect.double_zipper_sliders` sliders;
- priced per metre (`connect.double_zipper_eur_per_m`) with the labour minutes per metre.

It is only given when both openings match: the same zipper run within `connect.match_mm`
(to confirm, 10) and the same profile, mirrored as the two face each other, within that
tolerance. Otherwise it is refused with the reason.

### Arrangements: a zip set

An arrangement gets a kind:

- `kind: "cover"`: one cover over everything, as today (ADR-089).
- `kind: "zip"`: each member keeps its own cover. This kind is only offered when the members have
  open sides.

In a zip set:

- **Snapping.** Dragging a member near another one snaps them open side to open side on the real
  hem lines (`plan_mm`), not their boxes. The member is turned so the two hem lines lie on each
  other in opposite directions, with no gap. S46 into S46 continues the arc.
- **Connections.** These are made automatically for every pair of open sides that touch:
  `type: "zipper-double"`, with the two members and their pieces. They are the ADR-167
  `connections` with `a.piece` and `b.piece` added. The page shows each connection's zipper run
  along the joint, with its length.
- **No drawing by hand.** The ADR-167 "Add zipper" by two points goes. Old connections are read
  and kept.
- **Output.** The set is not a new model. Its page lists:
  - every member's own cover: its cut file, approved once at the Desk;
  - one double zipper per connection, its length and sliders, on the set's parts list;
  - the set's price, which is the members' prices plus the double zippers.

  The covers' own files are unchanged by the set.
- **Approval.** Nothing to approve for the set itself: there is nothing to cut. Its members'
  covers go to the Desk as every cover does.

## Phases

1. Engine: open sides on a cover (S46 in staging), zipper edges, openings in finished.json, cost.
   Tests: two open walls on a test box and S46 in staging.
2. Engine: the double zipper, matching openings. Tests.
3. API and page:
   - the zip-set arrangement: snapping on hem lines, connections made automatically, the double
     zippers on the parts list, the set's price;
   - the cover page's "Open sides" control, editor and admin only.

   Tests, and an e2e test in a real browser.
4. S46 rebuilt in staging with open sides, compared with the old one, and the owner's sample.
   Then the owner's go and the Desk.

## Not now

- The owner's other questions (mail of 3 Dec), and S46 rebuilt to Wahab's pattern. That would
  change the end walls' shape; the open sides follow whatever the pattern is.
- Connecting different models, beyond the profile match and the group.
