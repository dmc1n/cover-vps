# Export for the cutting table

After the flat patterns (`patterns.md`):

```
uv run cover export models/<id>
```

writes the pieces as they are cut:

| file | what it is |
|---|---|
| `cut.dxf` | every piece at 1:1 for the CNC table. CUT layer: the cut line (with seam allowances and hem) and the air vent openings. PEN layer: the stitch line, the hem fold line, matching marks, "P5 SKIRT-RIGHT", "TO P2 WALL" at each seam, the UP arrow, where the vent hood goes, cord exits, and the pattern revision |
| `cut.svg` | the same, to look at or print at 100 % |
| `cutting-list.pdf` | every piece with its number, quantity, size and area, and about how much fabric it takes on the roll |
| `finished.json` | the same data for the web app |

`cover run` does this too, as its last step.

## The rules (settings in `config/defaults.yaml`)

- **Stitched seams** (today's practice, `construction.method: double_stitch`): 15 mm allowance
  on both pieces (`stitching.allowance_mm`, `stitching.sides`).
- **Welded seams** (`construction.method: welded`, per model in `cover.json`): 30 mm overlap on
  the piece that laps over (`welding.overlap_mm`); the other piece gets a pen line where the
  upper piece's edge must land.
- **Hem:** 50 mm (`hem.allowance_mm`), the fold line on the pen layer; cord exits as pen marks
  (`hem.cord_exits`).
- **Folds instead of seams:** two flat faces of a box cover that meet at a gentle fold (at
  most `seams.fold_join_max_deg`, 15 degrees, such as the gable over a table top) are cut as
  one piece with a FOLD pen line, when it fits the roll (ADR-099). A customer's own cover
  model is cut along its own creases (`seams.given_crease_deg`, ADR-100).
- **Air vents:** 25 × 22 cm, 5 cm above the hem, one per full metre of hem, spread evenly, at
  least 10 cm from a vertical seam. The opening is cut out of the skirt piece; the hood and the
  membrane are separate pieces in the list. The hood is tapered as on the T1 drawing (ADR-185):
  a 27 x 3 cm straight strip at its open lower edge holding the logo, then its sides taper to a
  25 cm top edge, 25 cm high in all (`features.vent_hood_*`, cut sizes, to confirm). If the
  skirt is too low for a vent, you get a warning.

All of these are still to confirm (see `docs/QUESTIONS.md`); changing one is a one-line edit.
