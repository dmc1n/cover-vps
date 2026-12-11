# Arrangements: one cover over furniture placed together

A customer who always keeps the SUNS Portofino 2-seater and its chaise longue together as a
corner wants one cover over the set, not two. An arrangement does this: you place catalogue
products where they stand, and the program builds one cover over the whole (ADR-089).

## Make one

1. **Covers → Arrangements** (`#/covers/arrangements`).
2. Give it a name (for example "Portofino corner").
3. Type in **Add a model** and pick a product. Add the second one the same way. Only products
   with an imported 3D model can be added; an arrangement cannot be part of another one.
4. Place them. The picture is the set **seen from above, the front at the bottom**.
   - **Drag** a piece to move it. It moves in steps of 1 cm (`arrange.grid_mm`).
   - Click a piece to select it, then **Turn** (90° left or right, `arrange.rotation_step_deg`)
     or **Mirror** (a left-hand chaise longue becomes a right-hand one).
   - **Snap to**: choose the other piece, the side (left, right, front, back) and how to line
     up (back, front or middle; for front and back: left, right or middle), then **Snap**. The
     selected piece is put tight against the other one.
   - The overall size (cm) is shown above the picture.
5. **Choose the cover plan** (the card **Cover plan** under the picture). It shows the set
   seen from above three ways, with the cover's outline in red and its size in cm (ADR-095):
   - **Follow the products (sharp corners)** — the default. The cover runs round each piece:
     an L stays an L with a right-angled inner corner, every wall hangs straight down. Each
     piece gets its own top, sloping down to its own front; where one piece is higher (the
     chaise longue's long slope next to the sofa), its side wall continues up as a step.
   - **One rectangle around everything** — a simple box over the whole set; it also covers the
     open corner.
   - **Smoothed outline** — the first version: the tightest box, with a slanted wall cutting
     the open corner diagonally.
   The card also says how much floor each plan covers where no piece stands.
6. **Build cover**. It takes from half a minute to a few minutes. When it is done, **Open the
   model ↗** shows the cover in 3D, its sizes, the air vents and Unfold, like any product.

The arrangement is a normal model called `arr-<name>`, with the tag **arrangement**: it is in
Covers → All covers (filter on the tag) and at the Desk, and it has cut files, a size drawing
and revisions. Once approved it is on Work → Workshop too ([workshop.md](workshop.md)).

## Change one

Open it from the list under the name field, move the pieces and press **Build cover again**.
Clicking another plan in **Cover plan** builds the cover again at once with that plan. If one
of its products was changed after the arrangement was made (a new 3D file), the page says so:
build the cover again. Arrangements made before 7 October 2026 were built with the smoothed
outline; opened, they offer the default plan, and the page says the cover was built smoothed.

## Connections drawn before 3 December 2026 (ADR-167)

Arrangements made between ADR-167 and ADR-169 may hold connections drawn by hand (a zipper
from a point on one piece's edge to a point on another's). They are still shown, listed under
**Connections** and kept; **Remove** still takes one away. New ones are no longer drawn by
hand: a zip set makes its own (below).

## Zip sets: covers zipped together (ADR-169)

Some covers stand next to each other and keep **their own cover**, zipped together where they
meet: two or three S46 (Aspen corner 45) in a row. On a side that can connect, the side wall is
a **removable panel**, zipped in up both sides and over the top; the hem runs on.

- **Used alone:** the panel is zipped in.
- **Connected:** the panel is taken out, and the two covers are zipped together with a
  **double zipper**: one narrow tape with a zipper on each edge, no fabric between, so no water
  can stand in it (owner, 3 Dec 2026: "we willen geen stilstaand water in de koppelstukken").
  Every open side carries the same zipper half, so any open side fits any other: left to right,
  right to right with one of the two mirrored, three or more in a row.

**First, give the covers open sides.** On the cover's Desk card, **Check → Zip set** (the
Desk is where a cover is changed; the cover page's **Adjust → Open sides** shows the same
picture read-only, with **Change at the Desk**). Every flattened cover with a wall that can
open has the panel, also before any side is chosen. It shows the cover from above with its
walls laid open round it, like a box opened flat: the top pieces in the middle as you see them from above, every wall folded down outward onto the ground beside
its own hem, at its true size; the front is at the bottom. Each piece carries its number (P1,
P2, … as on the cutting file).

- **Click a wall** (or tap it on the iPad; with the keyboard Tab to it and press Enter or
  Space) to let it open: it turns blue with an orange dashed line along both sides and the top,
  where the zipper goes (the hem stays), and its zipper length ("zip 248 cm"). Click it again to
  sew it in. The line under the picture lists what opens (S46: P6 skirt-left, P5 skirt-front-2).
- **Grey pieces** cannot open (a top, a piece without its hem at the bottom): click one and the
  line under the picture says why.
- **List** under the picture folds open the same walls as tick boxes.

The **Group** dropdown under the picture names the cover's family (none, a group another cover
already has, or **New group…**): only covers of the same group, or one without, take one double
zipper. The group alone saves without an export, also from the Desk card (Rens, 4 Dec 2026,
[desk.md](desk.md#zip-set-group-on-the-card-adr-169)); an approval stays.

Then **Save & export**: the panel says the export is queued, running, then done (or failed,
with why), and the card reloads with the new cut, which waits for approval like any change. A
chosen wall that can no longer open after a new cut is named in red with why; Save & export
drops it. A viewer sees the picture but cannot change it; the workshop sees which sides open. The cutting file then has, on those walls and on the edges they are
zipped to: `connect.zipper_allowance_mm` instead of the seam allowance, "ZIP" in pen along
every zipper edge, and on the panel "REMOVABLE SIDE PANEL", the zipper's name and a tick at
both ends of the zipper run. The panel keeps its vent. The cover's cost gets the zipper by the
metre, one slider per open side and the minutes to sew it in.

**Then make the set.**

1. **Covers → Arrangements**, a name, add the covers (as for one cover).
2. Choose **Zip set** next to **One cover**. It can be chosen only when every piece has open
   sides. A saved arrangement keeps its kind: choosing the other kind on it starts a **new**
   arrangement with the same pieces (the name gets "(zip set)"), and the saved one stays as it
   is. Clicking its kind again goes back to the saved one.
3. **Add** a cover to a zip set and it **clicks on** at once against a free open side of the
   last one (three S46 added in a row make the arc). To put it elsewhere, **drag** it near
   another one and let go: it **snaps** open side to open side, on the
   covers' real hem lines (not their boxes), turned so the two lines lie on each other with no
   gap. S46 into S46 continues the arc. It snaps when an open side's middle is within
   `connect.snap_mm` (75 cm) of another's; a pair that fits one double zipper is preferred.
   **Mirror** first for right to right.
4. Wherever two open sides touch (both ends within `connect.touch_mm`, 15 mm), a connection is
   made by itself: a green line along the joint with **Double zipper · 248 cm** (the zipper
   run up, over and down). Open sides that touch nobody are grey dashes. Two open sides that
   touch but do not fit one double zipper (another run length or another shape, more than
   `connect.match_mm`, 10 mm, apart; or covers of different groups) are shown in red with the
   reason: mirror one of them, or use another cover.
5. **Save zip set**. Nothing is built: the set is its covers, placed, with their connections.
   **Parts and price** then lists the double zippers (metres, sliders, minutes) and the set's
   price per price list: the covers' own prices plus the double zippers at that list's markup.

6. **3D** (next to **Plan**, above the plan) shows the set as it will stand: each cover's own
   furniture and its own pieces, placed exactly as in the plan, with the double zippers as green
   tapes up the joint, over the top and down (red when they do not fit), and each free open
   side's own zipper in amber. The zippers follow each open side's real seams on the cover
   (ADR-180), so a curved or sloping wall shows its own shape. **Show ▾** works as on a cover's
   3D tab: Furniture, Cover surface, Panels, Draped cover (off at first: the drape is a
   simulation and may be older than the pieces), Double zippers, Free open sides, Numbers and
   **See-through cover**. Drag to turn, scroll to zoom, right-drag to move. The 3D follows the
   plan: move a cover and the 3D shows it there. A viewer sees a saved set as it was saved.
   The same view is on the Desk card of every cover in a saved set: **Zip set in 3D** (ADR-181).

A zip set has no cutting file of its own and does not go to the Desk: each cover is approved at
the Desk as usual, and the double zippers are bought, not cut. It is not listed in All covers.

## What to know (to be decided with the owner)

- The cover is a box made of flat pieces (`arrange.hull_top: box`). With **Follow the
  products** every face is one piece; a top wider than the roll is cut into strips with seams
  running downhill. Settings: `arrange.footprint` (the default plan), `align_mm` (sides of
  neighbours this close are lined up), `close_mm` (gaps this narrow are closed), `top_faces`,
  `top_gain_pct`, `top_slopes` (front: tops slope only to each piece's front, so no diagonal
  seams on top), `side_slopes` (on: a piece's top may also slope down to its own outside sides,
  never towards a neighbour, keeping a wall at least as high as its front; Rens, 15 Oct 2026).
- Each piece is covered as its plan rectangle: a rounded arm is covered square.
- Air vents go round every side, the front walls of the inner corner included (ADR-110).
- The skirt runs at one height all round; where a piece is lower (the chaise longue's back),
  the skirt there is short, and the program may place no air vent on that side.
- **Snap** puts pieces touching (`arrange.gap_mm: 0`, a company setting). For a gap, drag the
  piece a little after snapping.

## Send it to the Desk for approval (ADR-115)

An arrangement is approved at the Desk by Rens and Wout, both (ADR-183), before the workshop
cuts it. While one of them approved, the box says who approved and who is still missing.

1. Build the cover and look at it (**Open the model ↗**).
2. The box under the build button says where the arrangement stands. When the cover is right,
   press **Send to the Desk**. The box then says **Waiting for approval at the Desk**, by whom
   and when, with **Open its Desk card ↗**. The approvers get it in their daily digest.
3. Afterwards the box says **Approved by Rens on …** (the cutting-table DXF is available) or
   **Rejected by … : the reason**.
4. **Changing it later** (another plan, a piece moved, added or removed) and building again
   sends it back to the Desk by itself: "Waiting for approval at the Desk again (changed after
   approval: …)". The DXF is locked again until it is approved again. A rejected arrangement
   goes back the same way once it is changed. A new name alone does not reopen it.

The list of arrangements shows each one's state (not at the Desk, waiting, approved,
rejected). The arrangements made before 9 October 2026 were put at the Desk once with
`scripts/desk_arrangements.py` (dry run first, `--apply` to write).
