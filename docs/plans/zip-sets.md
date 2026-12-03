# Zip sets: covers with removable side panels, zipped together (owner, 3 Dec 2026)

## What the owner asked

Some covers can be placed next to each other: two or three S46 (Aspen corner 45) in a row. Each
piece of furniture keeps **its own cover**, and the covers are zipped together where they meet.

On a side that can connect, the side wall is a **removable panel**. It is zipped in along three
sides: up one side, along the top, down the other side. The hem along the bottom stays as it is.

- **Used alone:** the panel is zipped in.
- **Connected:** the panel is taken out, and the cover is zipped to its neighbour.

The owner's answers, 3 Dec 2026:

1. **A connector strip, because it is more universal.** Every open side carries the same zipper
   half. The panel and the connector strip carry the other half. The strip has a zipper on both
   long edges (a double zipper). So any open side fits any other: left to right, right to right
   when mirrored, and three or more in a row.
2. **The panel is zipped on three sides.** Both verticals and the top. The hem runs on.
3. **The zipper is YKK's waterproof zipper.**
4. **S46 is the first model.** Its two straight end walls are skirt-left and skirt-front-2.

## Design

### A cover's open sides (engine)

Per model, set in cover.json:

- `features.connect_sides`: the piece names of the side walls that open, for S46
  `"skirt-left,skirt-front-2"`. Empty means none, which is the default, so nothing changes for
  other covers.
- `features.connect_group`: optional. Only covers in the same group are offered together, for
  example `aspen`.

Company defaults in config/defaults.yaml, all "to confirm":

| Key | What it sets |
|---|---|
| `connect.zipper` | `"YKK waterproof"`, the name used in the BOM and on pen marks |
| `connect.zipper_allowance_mm` | the seam allowance on a zipper edge, on both the cover and the panel |
| `connect.zipper_eur_per_m` | the price of one metre of zipper chain (two tapes) |
| `connect.slider_eur` | the price of one slider |
| `connect.strip_width_mm` | the connector strip's width |
| `connect.strip_overlap_mm` | the rain flap: the strip lies this much over the seam, to confirm |
| `connect.minutes_per_m` | the labour minutes per metre of zipper, for information |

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

### Connector strip (engine)

`coverengine.connect.strip(opening_a, opening_b, params)` makes one piece:

- its length is the zipper run;
- its width is `strip_width_mm` plus two zipper allowances;
- it carries a zipper half on each long edge;
- on the PEN layer: "CONNECTOR", the zipper's name and the run's length.

It is only made when both openings' profiles match: the same zipper run within
`connect.match_mm` (to confirm, 10) and the same profile within that tolerance.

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
  - one connector strip per connection, with its cut file `connectors.dxf`;
  - the set's price, which is the members' prices plus the strips.

  The covers' own files are unchanged by the set.
- **Approval.** The connector strips are cut from a small generated DXF. It goes to the Desk like
  an arrangement's cover (ADR-115) and waits for approval.

## Phases

1. Engine: open sides on a cover (S46 in staging), zipper edges, openings in finished.json, cost.
   Tests: two open walls on a test box and S46 in staging.
2. Engine: the connector strip, matching openings. Tests.
3. API and page:
   - the zip-set arrangement: snapping on hem lines, connections made automatically, the strip's
     DXF, the set's price;
   - the cover page's "Open sides" control, editor and admin only.

   Tests, and an e2e test in a real browser.
4. S46 rebuilt in staging with open sides, compared with the old one, and the owner's sample.
   Then the owner's go and the Desk.

## Not now

- The owner's other questions (mail of 3 Dec), and S46 rebuilt to Wahab's pattern. That would
  change the end walls' shape; the open sides follow whatever the pattern is.
- Connecting different models, beyond the profile match and the group.
