# Can the drape get faster with a coarser cloth? (1 Dec 2026, round 1, B2)

**Answer: no.** A coarser cloth makes the drape neither clearly faster nor the same. The drape
keeps using the cut's own mesh. The details are in ADR-165.

## What was tried

The drape drops the sewn pieces over the furniture on a rented GPU. An outside analysis said
most of the time goes into the cloth solver, and that fewer triangles should help. So the
engine now has a setting, `drape.cloth_scale`. At 1 (the default) the cloth uses the cut's
own triangles, about 15 mm long. At 1.5 or 2 the triangles inside each piece are 1.5 or 2
times longer. The seams and the hem keep every point, so the pieces still meet exactly.

Three covers were copied to a test folder (out/b2). Live covers were not touched:

- Blocchi 2-seater (sofa)
- Evora sunlounger
- Kamado Joe Classic III cart (barbecue)

Each cover was draped four times: twice at the normal resolution (to see how much two
identical runs already differ), once at 1.5 and once at 2. That makes 12 GPU runs.

## Results

"Fall" is Style3D's own time on the GPU, in seconds. "Total" is the whole drape including
waiting for the GPU, rain and measuring. "Difference" is how far each point of the cover lies
from where it lies in the first normal run, in mm (95 % of points closer than p95).

| Cover | Resolution | Triangles | GPU | Frames | Fall s | s per frame | Total s | Difference p95 / max (mm) |
|---|---|---|---|---|---|---|---|---|
| Blocchi 2-seater | 1 | 31 104 | A10G | 405 | 277 | 0.68 | 313 | (reference) |
| | 1 again | 31 104 | A10 | 405 | 214 | 0.53 | 239 | 10.5 / 48 |
| | 1.5 | 13 822 | A10G | 405 | 275 | 0.68 | 309 | 75 / 86 |
| | 2 | 7 776 | A10 | 320 | 159 | 0.50 | 183 | 75 / 91 |
| Evora sunlounger | 1 | 31 264 | A10G | 405 | 277 | 0.68 | 304 | (reference) |
| | 1 again | 31 264 | A10 | 405 | 217 | 0.54 | 236 | 19 / 58 |
| | 1.5 | 13 888 | A10 | 405 | 208 | 0.51 | 225 | 33 / 105 |
| | 2 | 7 816 | A10 | 405 | 208 | 0.51 | 225 | 49 / 139 |
| Kamado Joe Classic III | 1 | 21 464 | A10 | 405 | 207 | 0.51 | 224 | (reference) |
| | 1 again | 21 464 | A10 | 405 | 219 | 0.54 | 239 | 3.1 / 14 |
| | 1.5 | 9 534 | A10 | 405 | 212 | 0.52 | 229 | 40 / 69 |
| | 2 | 5 364 | A10 | 207 | 107 | 0.52 | 123 | 37 / 98 |

Stretch, folds and sag measured on the fine mesh after mapping each result onto it:

| Cover | Resolution | Tightest stretch % | Tight area % | Fold area % | Deepest sag mm |
|---|---|---|---|---|---|
| Blocchi | 1 / 1 again / 1.5 / 2 | 6.0 / 7.1 / 1.5 / 1.9 | 0.9 / 1.1 / 1.3 / 1.7 | 10.7 / 10.6 / 11.3 / 11.3 | 114 / 114 / 104 / 112 |
| Evora | 1 / 1 again / 1.5 / 2 | 4.5 / 4.3 / 3.5 / 4.1 | 1.3 / 1.4 / 1.6 / 2.4 | 11.6 / 11.9 / 14.4 / 15.1 | 275 / 253 / 261 / 262 |
| Kamado Joe | 1 / 1 again / 1.5 / 2 | 2.9 / 2.7 / 2.1 / 1.7 | 0.5 / 0.5 / 1.4 / 1.3 | 7.8 / 7.5 / 13.9 / 8.7 | 93 / 90 / 81 / 44 |

What this shows:

1. **Not faster.** On the same kind of GPU, one frame takes about 0.5 s whether the cloth has
   5 000 or 31 000 triangles. The time goes into the solver's fixed number of small steps per
   frame, not into the number of triangles. The two coarse runs that finished sooner (Blocchi
   and Kamado Joe at 2) only stopped early because the coarse cloth came to rest sooner. The
   speed differences between runs come mostly from which GPU Modal gave us (A10G slower than A10).
2. **Not the same.** Two normal runs already differ by a few mm to about 2 cm (p95), because
   the GPU solver does not repeat exactly. The coarse runs differ by 3 to 7.5 cm (p95), up to
   14 cm in places. The coarse cloth hangs stiffer: on the Blocchi the end walls stay boxy
   instead of sagging in, and the fold and stretch numbers move. That is far outside the
   ±5 mm we asked for.

## Pictures

The top row shows each drape as it lies. The bottom row colours the normal cover by how far
each result lies from the first normal run (dark = close, yellow = 15 mm or more):

- /home/dev/cover-pattern-engine/.claude/worktrees/agent-a8bc1a1ecce5f62f8/out/b2/suns-lounge-blocchi-2-seater-compare.png
- /home/dev/cover-pattern-engine/.claude/worktrees/agent-a8bc1a1ecce5f62f8/out/b2/suns-sunlounger-evora-compare.png
- /home/dev/cover-pattern-engine/.claude/worktrees/agent-a8bc1a1ecce5f62f8/out/b2/bbq-kamado-joe-classic-iii-cart-compare.png

The numbers are in out/b2/runs.json and out/b2/compare.json. The scripts that made them are
out/b2/b2_run.py and out/b2/b2_compare.py.

## What next

The default stays at 1, and nothing changes for any cover. If the drape has to get faster,
the better levers are:

- fewer solver steps per frame (`drape.style3d_substeps`, `drape.iterations`);
- letting the cover count as resting sooner (`drape.rest_mm_s`). This is the owner's call,
  because it changes the result;
- running several covers on one GPU.

Each of these must be measured the same way against the normal run-to-run difference.
