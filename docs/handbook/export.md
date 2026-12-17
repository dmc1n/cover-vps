# Export for the cutting table

After the flat patterns (`patterns.md`):

```
uv run cover export models/<id>
```

writes the pieces as they are cut:

| file | what it is |
|---|---|
| `cut.dxf` | every piece at 1:1 for the CNC table. CUT layer: the cut line (with seam allowances and hem) and the air vent openings. PEN layer: the stitch line, the hem fold line, matching marks, "P5 SKIRT-RIGHT", "TO P2 WALL" at each seam, the UP arrow, where the vent hood goes, cord exits, where the sewn-in label goes (a LABEL rectangle) and the pattern revision |
| `cut.svg` | the same, to look at or print at 100 % |
| `cutting-list.pdf` | every piece with its number, quantity, size and area, about how much fabric it takes on the roll, and on which piece the sewn-in label goes |
| `finished.json` | the same data for the web app |

`cover run` does this too, as its last step.

## The rules (settings in `config/defaults.yaml`)

- **Stitched seams** (today's practice, `construction.method: double_stitch`): 30 mm allowance
  on both pieces (`stitching.allowance_mm`, `stitching.sides`), the workshop's (ADR-186).
- **Welded seams** (`construction.method: welded`, per model in `cover.json`): 30 mm overlap on
  the piece that laps over (`welding.overlap_mm`); the other piece gets a pen line where the
  upper piece's edge must land.
- **Hem:** 90 mm (`hem.allowance_mm`, the workshop's, ADR-186), the fold line on the pen layer; cord exits as pen marks
  (`hem.cord_exits`).
- **Folds instead of seams:** two flat faces of a box cover that meet at a gentle fold (at
  most `seams.fold_join_max_deg`, 15 degrees, such as the gable over a table top) are cut as
  one piece with a FOLD pen line, when it fits the roll (ADR-099). A customer's own cover
  model is cut along its own creases (`seams.given_crease_deg`, ADR-100).
- **Air vents:** 25 × 22 cm, 5 cm above the hem, one per full metre of hem, spread evenly, at
  least 10 cm from a vertical seam. The opening is cut out of the skirt piece; the hood and the
  membrane are separate pieces in the list. The hood is tapered as on the T1 drawing (ADR-185):
  a 27 x 3 cm straight strip at its open lower edge holding the logo, then its sides taper to a
  25 cm top edge, 25 cm high in all (`features.vent_hood_*`, sewn sizes: cut 33 x 31 cm with the 3 cm allowance all round, as Wahab's BOM, ADR-186). If the
  skirt is too low for a vent, you get a warning.
- **Sewn-in label** (Rens, 11 Dec 2026, ADR-184; `features.sew_label_*`): a rectangle the
  label's size, 5 × 2.5 cm, with LABEL in it, on the pen layer of the piece at the cover's
  front, at its right end as you look at the front of the furniture: its right side 5 cm in from
  the seam (or from where a rounded corner turns away; a round cover: 45 degrees to the right of
  straight ahead), its bottom 5 cm above the hem line (the finished lower edge of the cover, not
  the cut edge). It keeps clear of the vents, an open side's zipper and the other pen marks:
  if something is in the way it moves along the piece and the export says so. No room at all:
  a warning, and the check "sew-in label" fails. Size and distances are still to confirm.

All of these are still to confirm (see `docs/QUESTIONS.md`); changing one is a one-line edit.
