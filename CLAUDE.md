# Cover pattern engine

Internal tool that turns a 3D model of a piece of outdoor furniture into machine-ready 2D
cutting patterns for a stitched or hot-air-welded acrylic cover. Users load a model in a web
dashboard, adjust the cover for that model (fit, seams, hem, features) and download a DXF for
the cutting table.

Why: Inventor's flat pattern only unfolds developable sheet-metal geometry and Blender's UV
unwrap optimises for texturing, not for weldable, dimensionally accurate panels. The 3D-to-2D
step is the bottleneck in our production today. We own the engine so we control the algorithms
and the direction.

## The business in numbers

- Product: covers for outdoor furniture (chairs, tables, lounge sets, loungers, ...) and, from
  ADR-119, for premium barbecues (kamado, gas, pellet, fire tables).
  Tight-fitting by default, with a per-model option to loosen the fit.
- Catalogue: 200 to 300 furniture models, new ones arrive regularly. Production about 100
  covers per week, in house.
- Models: whatever the furniture manufacturer provides (STEP, Inventor exports, STL, ...), often
  very detailed assemblies with slats, screws and cushions. The engine must cope with dirty
  triangle soups, not just clean meshes.
- Fabric: 100 % acrylic canvas, roll width 1500 mm, no direction constraint on panel rotation.
- Construction: chosen per model (`construction.method`, ADR-020). Today panels are joined by
  double stitching; hot-air welded overlap seams (100 % waterproof) are the other option.
- Machine: CNC cutting table with its own nesting software. It imports DXF and has a pen for
  drawing on the fabric. We export panels, labels and weld guide lines; the machine nests.
- Fit tolerance: ±5 mm.
- Users: internal only, a handful of people. UI in English, units mm.
- Team: Claude Code is the only developer. The owner is product manager, machine operator and
  tester. Speed matters: aim for the earliest possible sewn or welded sample, then iterate.

## Success criterion for version 1

A new furniture model goes from imported 3D file to machine-ready DXF in under one hour of
operator time, and the first finished cover fits within ±5 mm with at most one correction round.
This target is ours; if reality differs, change it in docs/DECISIONS.md with the reason.

## Still to confirm with the owner (Claude Code asks when a milestone needs it)

Each assumption below is a key in `config/defaults.yaml`; confirming or changing it is a
one-line edit there.

- Double-stitched seam construction (`stitching.*`): seam type, allowance width (30 mm,
  the workshop's: Wahab's BOMs, owner 17 Dec 2026, ADR-186), allowance on one or both panels, whether cut notches are acceptable for stitching.
- Weld overlap width (`welding.overlap_mm`), for models set to welded. Assumed 30 mm, carried
  entirely by the upper (outer) panel.
- Hem construction (`hem.*`, `hull.hem_height_mm`). Assumed a welded hem with a drawcord or
  elastic channel, 90 mm allowance (the workshop's, ADR-186), hem edge 50 mm above the ground.
- Standard features: drawcord hem, wind straps with buckles, handles: which are standard,
  which optional per model? Air vents are standard (owner, 2026-09-30): 25 x 22 cm (W x H), bottom
  edge 5 cm above the lower end of the cover, one per full metre of hem length, spread evenly,
  at least one, round every side of the cover including the front walls in the inner corner of L, U and C
  shapes (owner, 2026-10-09, QUESTIONS 71, ADR-110; `features.vent_inner_walls`, default on). Round every side first,
  one in the middle of each piece, the drawing's count kept, never on a free top edge (Rens, 2026-10-08, ADR-101). Never on a rounded corner
  (Rens, 2026-10-09, ADR-134; `features.vent_on_corners`, `vent_corner_max_deg`; the turn measured one way, a side
  for one per metre never wider than 90 degrees, a short piece beside its side's vent a note, ADR-155). By hand
  (`features.vent_positions`) a vent may go one panel up, over the seam on top of a low wall (D1/D2, ADR-142), or at a height given as "piece@fraction@cm" (L3, ADR-144). Built as a cut opening with a hood of extra fabric holding a plastic insert
  that keeps it open, and a membrane inside against dirt (`features.vent_*`, pieces in M5).
  The hood is cut tapered as on Wahab's T1 drawing (Rens/Kevin, 11 Dec 2026, ADR-185;
  `features.vent_hood_*`, cut sizes to confirm): a 270 x 30 mm strip at its open lower edge,
  the sides tapering to a 250 mm top edge, the opening's height + 30 mm high (250).
  The logo's frame lies centred in that strip, along the vent's long bottom side,
  upright; the hood is marked TOP / OPEN EDGE with an UP arrow (owner, 16 Oct 2026, T1, ADR-146;
  `features.vent_logo_*`). The 3D view shows it from finished.json (Show ▾ → Logo).
- Sewn-in label (Rens via Rick, 11 Dec 2026, ADR-184; `features.sew_label*`): a PEN rectangle the
  label's size with LABEL in it on the piece at the cover's front, at its right end as seen from the
  front, its bottom 5 cm above the hem line, its outer side 5 cm in from the seam or corner (a round
  cover: 45 degrees right of straight ahead); clear of vents, zippers, seams and pen marks, else
  moved along the piece. Assumed 50 x 25 mm and the 5 cm inset (to confirm). finished.json's
  `sew_label` (with its 3D place); audit check "sew-in label".
- Machine make and model, and its DXF conventions (layer names, whether it draws TEXT entities
  or needs stroked lines, arc support). Learned in M0 by cutting a test sheet.
- Sample models: 3 to 5 representative STEP or STL files in `testdata/models/` (git-ignored,
  because the repository is public). One so far: the Blocchi 2-seater, a mesh saved as STEP
  (ADR-023). More detailed CAD samples (curved tubes, bolts) still wanted.
- Tent support for tables (frame or balloon): its height and shape, and the minimum slope that
  lets water run off reliably.
- Cloudflare account and preferred Access login method. (GitHub: `dmc1n/cover-vps`, in use.)
- Measured fabric values (stretch, weld shrinkage) from swatch tests in M8. Placeholders until
  then, clearly marked.

## Architecture (see docs/DECISIONS.md; ADR-008 onward supersede the first draft)

Python engine, server side, one VPS.

- `engine/` — Python 3.12 package `coverengine` containing all geometry. Heavy lifting happens
  in compiled libraries: `libigl` (SLIM and ARAP parameterisation, winding numbers, cut_mesh,
  decimation), `potpourri3d` (geometry-central geodesic paths), `trimesh` (mesh I/O),
  `cadquery-ocp` (OpenCascade for STEP and IGES), `manifold3d` and `pymeshlab` (repair,
  remeshing), `numpy`, `scipy` and `scikit-image` (SDF grids, marching cubes), `shapely` (2D
  offsets), `ezdxf` (DXF read and write).
- `apps/api/` — FastAPI: REST plus WebSocket sessions that keep a model in memory while the
  user edits, background jobs in a process pool, SQLite for metadata, files on local disk.
- `apps/web/` — React, TypeScript, Vite, Three.js: 3D viewer with drape-hull overlay, seam
  editing with geodesic preview, patch colours and stretch heatmap; SVG 2D pattern view;
  parameter panel generated from JSON schema; export downloads. The studio's map is
  `src/nav.ts`, its one stylesheet `src/studio.css` (tokens, light and dark), its page
  templates `src/layout.tsx` (ADR-122, ADR-124). Studio 2.0 "A · iOS light" (ADR-130): our own
  icons in `src/icons/` (glyphs.tsx; Lucide only for generic glyphs), and a page explains itself
  behind an (i) (`Info`, `Heading` in `src/icons/index.tsx`), never in a line of loose text;
  long buttons short with the full words as their name, states as `StatusChip`s. One cover, one page: what belongs to one cover
  (its cost, prices, shop place, orders) lives only on its page; general settings in Settings (ADR-126); the handbook's index is docs/handbook/README.md.
- Deployment: Docker Compose on the Hetzner VPS (api, web, cloudflared). Reachable only through
  a Cloudflare Tunnel protected by Cloudflare Access; the firewall allows SSH alone. Nightly
  backups of the data directory to Cloudflare R2. Cloudflare Workers and Containers are not
  used for now.

Why not the C++ / WebAssembly / Cloudflare Containers design of the first draft: with one
developer and an internal tool for a handful of users, Python on one server reaches a welded
sample many weeks earlier. The compiled geometry libraries are the same either way. If
browser-side compute or a sellable product is ever needed, the Python engine and its golden
tests become the specification for a port.

Pipeline: import → drape hull (cover surface) → seams and patches → flatten → finishing
(stitched or welded allowances, pen marks) → DXF export. Nesting is the machine's job.

## Repository layout

```
engine/coverengine/       io/ hull/ seams/ flatten/ finish/ export/ and cli.py (`cover` command)
engine/tests/             pytest unit tests and golden tests
engine/schemas/           JSON schemas: CoverDefinition, PatternSet, FabricProfile, SeamGraph
config/defaults.yaml      every default parameter, commented; the only place numbers are set
apps/api/                 FastAPI app, SQLite migrations, job runner, Dockerfile
apps/web/                 React app
apps/site/                the website on its own domain: a Cloudflare Worker in front of the studio (ADR-066)
deploy/                   docker-compose.yml, reverse proxy config, cloudflared, backup scripts
testdata/                 models/ (owner samples, git-ignored) fabrics/ golden/ generated/ machine/,
                          shapes.yaml, generate.py
docs/                     PLAN.md DECISIONS.md FORMATS.md CALIBRATION.md LICENSES.md reports/ handbook/
scripts/                  setup-vps.sh, licenses.py (regenerates docs/LICENSES.md) and utilities
```

## Domain rules the engine must respect

1. Units are mm, coordinates right-handed Z-up, ground plane at z = 0. Models are placed on the
   ground at import. The web viewer converts to Y-up for display only.
2. A cover is not the object's surface. The cover surface is the drape hull: the model swept
   vertically down to hem height (fabric hangs from the widest point above it), gaps narrower
   than `bridge_gap_mm` bridged, offset outward by `clearance_mm`, smoothed, open at the bottom.
3. Flattening preserves lengths (SLIM or ARAP); conformal methods only as an initial guess. A
   panel's dimensional error must stay below 2.5 mm so the assembled cover meets ±5 mm.
4. Adjacent panels have matching seam lengths within `seam_tolerance_mm` (default 1.0), or the
   difference is recorded as explicit ease on that seam. Never a silent mismatch.
5. No panel may be wider than `usable_width_mm` (default 1480) in its narrowest orientation.
   Panel rotation is free. Violations are reported together with a proposed split.
6. Seam allowances follow `construction.method` (per model). Stitched seams: rules to be
   confirmed with the owner before M5 (`stitching.*`). Welded seams: the overlap allowance is added to one panel only, the `lap_side`. For water
   run-off the upper panel laps over the lower one; on vertical seams the default is the panel
   facing the front of the furniture. The under panel receives a weld guide line on the PEN
   layer where the upper panel's raw edge must land.
7. Nothing is cut into the fabric except the outline and deliberate openings. Labels, mate
   references, alignment ticks, fold lines and UP arrows go on the PEN layer. No cut notches.
8. Seams, welded ones especially, prefer gentle curvature. Seams with a radius below `min_weld_radius_mm`
   (default 150, to confirm at the machine) are flagged in the UI and the report.
9. The fabric profile (stretch warp, weft and bias, weld shrinkage, thickness) is an input to
   flattening and allowances. `testdata/fabrics/acrylic-300.json` holds clearly marked
   placeholders until swatch tests exist.
10. Deterministic output: the same input and parameters produce identical files.
11. Golden tests on analytic shapes (plate, cylinder and cone flatten exactly; sphere octant and
    saddle within stored bounds) and on procedural furniture primitives (chair, slatted table,
    box with legs) protect every algorithm change.
12. Water must always run off (owner, 2026-09-30). The cover surface may hold no water: no
    hollows, no flat areas on top; from every point of the top there is a downhill path to
    the edge. Seats and recesses are therefore spanned, not followed (the reference cover of
    the Blocchi sofa runs straight from the front edge to the top of the back). Flat tops
    (tables) get a raised support under the cover, a frame or a balloon, so the fabric forms
    a tent.
13. Every seam is an easy, smooth line for clean stitching (owner, 2026-09-30, all covers): no
    zig-zag (`seams.max_wiggle_mm`, checked on every panel edge), and the skirt seam at one
    height all round so skirt panels are straight strips (`seams.skirt_seam: level`).
14. Physical gates in the plan are real. Claude Code prepares the exports and a measurement
    sheet, then stops until the owner reports results.

## Parameters: one file, layered overrides

Every number the engine uses lives in `config/defaults.yaml`, each with a comment and a "to
confirm" mark where it is still an assumption. No numeric literal in engine code may duplicate a
default; a test enforces this against the registry. Values layer in this order, later wins:

1. `config/defaults.yaml`: company defaults, edited by hand, one commit per change.
2. Family preset (M7): per furniture family.
3. The model's `CoverDefinition`: per model, edited in the UI.
4. One-off override for a trial run: CLI `--set hull.clearance_mm=15` or a UI slider marked
   "trial", not saved unless the user says so.

`cover params <model>` prints every effective value with its source. Every exported PatternSet
stores the full effective parameter set and its hash, so any pattern can be reproduced or
compared later. `cover diff a.json b.json` lists panel dimensions that changed by more than
1 mm between two runs. Changing a parameter after a physical test is therefore: edit one line
or move one slider, run `cover run <model>`, read the diff. The web app exposes the same keys
with the YAML comments as tooltips. Golden tests pass their parameters explicitly, so changing a
company default never breaks a test by accident.

## Data model (details in docs/FORMATS.md)

- `Model`: imported files, canonical mesh, metadata, unit and up-axis decisions.
- `CoverDefinition`: a sparse `parameters` tree with the registry keys this model changes
  (hull, construction method, hem, allowances, ...), plus hull masks, seam graph or template id
  and the feature list (hem channel, straps, vents, handles).
- `PatternSet`: panels plus metadata (model version, engine version, parameter hash, stretch
  summary, fabric estimate).
- `Panel`: id, name, quantity, mirror flag, outline (closed polyline in mm), edges (kind = seam
  | hem | opening, mate, lap_side, overlap_mm, length_3d, length_2d, ease_mm), pen marks
  (labels, guide lines, ticks, UP arrow), stretch metrics.

## Commands (contract; M0 creates them)

```
make setup      uv sync, npm install, pre-commit hooks
make test       pytest (unit and golden), ruff, mypy
make demo       full pipeline on the procedural chair, DXF and SVG written to out/
cover run <model> [--set key=value ...]     import → hull → cut → flatten → export in one go
cover params <model>                        effective parameters and where each comes from
cover diff a.json b.json                    panel dimensions that changed by more than 1 mm
cover import <file> --out models/<id>/      STEP/IGES/STL/OBJ/PLY/GLB → model.glb, model.json, parts.json,
                                             kind.json (furniture or cover surface, ADR-039)
cover hull models/<id>/ [--clearance N ...]  drape hull → hull.glb, hull.json, preview.glb
cover cut models/<id>/ [--seams FILE]        seams and panels → panels.glb, panels.json
cover flatten models/<id>/                   flat patterns → pattern.dxf, pattern.svg, pattern.json (sizes.pdf on request)
cover drawing models/<id>/                   size drawing of cover and panels → sizes.pdf
cover drawing-build models/<id>/ [--pdf FILE] route A: a drawing read by the program and built as a cover,
                                             or "needs a person" (drawing_read.json, ADR-081)
cover export models/<id>/ [--save-version]   finished pieces → cut.dxf, cut.svg, cutting-list.pdf, finished.json
                                             (a revision in revisions/<n>/ when cut.dxf changed)
cover hull|cut|flatten|export ... [--force]  a step skips itself when nothing it depends on changed (ADR-080)
cover model models/<id>/ [--family F --status S --tags a,b --notes ...]   catalogue info, revisions
cover model models/<id>/ --no-cover yes|no [--no-cover-reason TEXT]   needs no cover: not in the shop, not on the Desk (ADR-117)
cover batch [--family F | --ids a,b] [--steps hull,cut,flatten,export] [--set ...]  many models, what changed
cover improve models/<id>/ [--rounds 4]      take seam proposals while they lower the worst stretch
cover report [--models DIR --tag T --out DIR]  catalogue report: every model ready / check / failed
cover ai models/<id>/ [--apply ACTION [--value N] --run]   AI advice on the layout (ai_review.json)
cover preview models/<id>/                   3D picture of the cover (cover.png; export makes it too)
cover drape models/<id>/ [--verbose] [--force]   the sewn pieces dropped over the furniture: drape.glb/.bin/.json (ADR-056);
                                             reused while nothing it depends on changed (fingerprint in drape.json, ADR-162)
uv run python scripts/warehouse.py list|fetch|photos   products from 3D Warehouse (GLB, photos)
uv run python scripts/drawing_outline.py OUT --pdfs DIR [--only S45]   free plan shapes read from the PDF's own lines (ADR-072)
uv run python scripts/drawing_crosscheck.py OUT --pdfs DIR   Gemini and DeepSeek check drawing covers and each other (ADR-072)
uv run python scripts/drawing_features.py --models STAGING --pdfs DIR   vent count and features from each drawing's text onto its cover (ADR-075)
uv run python scripts/drawing_rebuild.py OUT --pdfs DIR --dry-run   drawing covers rebuilt from their own views, compared only;
                                             replacing live covers is refused: build in staging (fewer_build/given_build, ADR-129)
uv run python scripts/drawing_merge.py [--only ...] --dry-run   free-form drawing covers in fewer pieces, compared only (ADR-076, 129)
uv run python scripts/fewer_build.py OUT --codes C27,... | --merge all   drawing covers rebuilt in staging, slivers joined (ADR-097)
uv run python scripts/fewer_check.py DIR ...   re-measure a built cover from its cut.dxf and patterns (ADR-097)
uv run python scripts/desk_marks.py MODEL_DIR PICTURE OUT   the Desk picture's red marks mapped onto the cover's panels and 3D (camera fitted, ADR-100); the current vents drawn on it (ADR-138)
uv run python scripts/fewer_compare.py OUT.png --pdf F --old DIR --new DIR   drawing, old and new cover side by side
uv run python scripts/vents_compare.py OUT.png --old DIR --new DIR [--pics ...]   a cover's vents before/after, with the Desk's marked pictures (ADR-101)
uv run python scripts/innerwalls_sweep.py LIST.json --out out/innerwalls [--staged DIR]   covers with inner walls rebuilt in staging, vents on the front walls, checked twice (ADR-110)
uv run python scripts/label_sweep.py OUT --from STAGED_DIR [--shapes box_with_legs,chair]   the sewn-in label on covers
                                             rebuilt in staging: where it lands (results.json), a front view + flat piece per cover (ADR-184)
uv run python scripts/answers_stage.py SPECS.json --out out/answers [--only a,b]   covers rebuilt in staging from the Desk's answers
                                             (cover.json changes, per-model files), audit + re-measure + compare picture (ADR-117)
uv run python scripts/given_build.py OUT [--shapes testdata/drawing_shapes] [--only a,b]   drawing covers from a shape a person read
                                             (drawing_shape.json: hip, faces, revolve, plan-profile, flat-bag, level skirt, mirror; ADR-102;
                                             a person's vents_total there or in drawing_corrections.json survives a rebuild, ADR-116;
                                             flat-bag: two panels of one outline stitched all round but the bottom, U1/U2, ADR-140;
                                             skirt_cm + skirt_per_wall: walls cut level, one skirt piece per wall, S25, ADR-149)
uv run python scripts/s43_shape.py testdata/drawing_shapes   S43/S44's pieces with the seams as drawn, as a "faces" shape (ADR-140)
COVER_DATA_DIR=~/cover-data uv run python scripts/matchcards.py [--out out/matchcards]   approved drawing covers as existing covers:
                                             kind (price list, product names, shape), sizes, doubts → review.csv (ADR-114);
                                             a wrong row of the uploaded list: prices/list_corrections.json (the Excel stays)
Covers → Links (#/covers/links[?q=<cover>])   a drawing cover and a 3D-model cover of the same product: proposed with a
                                             score and reasons, a person confirms, rejects or chooses another; the product
                                             list's links are proposals too (D2 is not the Evora sunlounger); learning reads
                                             confirmed and chosen links only; a cover's page shows "Linked to …" (ADR-132)
COVER_DATA_DIR=~/cover-data uv run python scripts/link_inventory.py [--json OUT]   drawing/suns/bbq/arr counts, the sheet's links
COVER_DATA_DIR=~/cover-data uv run python scripts/link_proposals.py --dry-run|--apply [--json OUT] [--gemini-ties N]
                                             fill Links in app.db; never changes a person's decision (main session applies)
COVER_DATA_DIR=~/cover-data uv run python scripts/link_compare.py [--pairs d:m,...]   confirmed pairs compared: box, skirt
                                             sides, top pieces, vents, hem (out/links/compare)
apps/web/e2e/links.py                       Links in a real browser on a scratch copy (usage in its docstring)
uv run python scripts/desk_import.py --pdfs DIR   fill the Desk (desk.json, check.json) from the checks so far (ADR-079)
COVER_DATA_DIR=~/cover-data uv run python scripts/learned_check.py [--recalc --models STAGING]   do the Desk's corrections still hold?
                                             (ADR-082; --recalc on live models is refused, ADR-129)
uv run python scripts/film/hero_data.py MODEL_DIR OUT   the home film's data: cover.npz, seams.png, pieces.json (ADR-108)
blender -b -P scripts/film/render_hero.py -- --data OUT --assets DIR --out FRAMES   the home film's frames (and hero_fall.py, hero_assets.py)
uv run python scripts/film/hero_encode.py FRAMES DIR --name hero-kotaN   AV1 + H.264 under 4 MB, poster, strip (ADR-108)
scripts/film/blender.sh -P SCRIPT -- ARGS   Blender in the Playwright image: nice 19, a memory cap, a named container (ADR-121);
                                             system or dev's rootless Docker through scripts/docker-env.sh (ADR-182)
uv run python scripts/film/reel_data.py DATA MODEL_DIR   the roll nest, vents and size for the story (reel.json, ADR-121)
scripts/film/blender.sh -P scripts/film/render_reel.py -- --shot st1..st6|cut|sew|vent|fit|runoff|range|ibiza --data DATA --assets DIR --out DIR
                                             the scroll story's chapters and the website's clips (ADR-121)
scripts/film/blender.sh -P scripts/film/kling_frames.py -- --shot fit|rain|villa|cut|sew|vent --data DATA --assets DIR --out DIR
                                             the start/end stills for Kling, 16:9 and 4:5, woven canvas (ADR-125)
uv run python scripts/film/kling.py submit SHOT | run --shots a,b | status | fetch | cost [--dry-run] [--budget-eur 50]
                                             the website's clips by Kling from those stills; ledger, cap (ADR-125,
                                             docs/plans/kling-shots.md; key KLING_API_KEY or KLING_ACCESS/SECRET_KEY)
uv run python scripts/film/veo.py photo URL --name N | frame NAME | submit SHOT | run --shots a,b | fetch | cost
                                             [--dry-run] [--budget-eur 30]   the website's clips from real SUNS photos: Gemini
                                             puts our cover on (end frame), Veo 3.1 Fast moves it; ledger, cap, sources.json
                                             (ADR-127, scripts/film/veo_shots.json, docs/plans/veo-shots.md; key GEMINI_API_KEY)
uv run python scripts/film/story_frames.py OUT --name storyN --chapters DIR | --base SET --replace DIR   the story's WEBP sets (ADR-121)
uv run python scripts/film/og_image.py apps/web/public/brand/og-shop.png   the shop's share picture from the film's still (ADR-136)
make e2e        the web app flow in a real browser (Playwright in Docker; rootless: the app as 10.0.2.2, ADR-182)
apps/web/e2e/memory3d.py URL                20 covers' 3D views in a row: every WebGL renderer let go, the heap flat (ADR-129)
apps/web/e2e/desk_pictures.py               the Desk's marked pictures in a real browser (ADR-096; usage in its docstring)
apps/web/e2e/desk_actions.py                every Desk action in a real browser: busy, message, counts, list, next card, refusals,
                                             the quick approval, Waiting for us / 2nd round (ADR-135; --prepare marks orders on a scratch copy)
apps/web/e2e/prices.py                      prices in a real browser: Settings → Prices & costs, a cover's Price & shop,
                                             a stale page refused (ADR-098, ADR-126; usage in its docstring)
Work → Questions (#/work/questions)         the owner's and the workshop's questions, answered in the studio (ADR-109)
COVER_DATA_DIR=~/cover-data uv run python scripts/questions.py new|ack|done ID "note"|list|show ID|add F|import [--dry-run]|mail
                                             the daily processing of the answers; the import of 9 Oct (ADR-109)
apps/web/e2e/questions.py                   the Questions tab in a real browser, Edge with office policies (ADR-109)
apps/web/e2e/b2c.py                         the public consumer shop, desktop and 390 px, through the Worker (ADR-103)
apps/web/e2e/suggest_layout.py              the configurator's photo/link box in Chromium, WebKit, Firefox at 4 widths (ADR-112)
apps/web/e2e/stock_order.py                 an existing cover ordered directly: card, price, delivery promise, checkout (ADR-118)
Settings → AI & spending → Photo test      a photo suggestion step by step: image search, identification, searches, scores (ADR-112)
                                             final sizing uses suggest.final_model/final_thinking; ledger: "suggest final"

node apps/web/e2e/site_serve.mjs [--port N]  this build of the website locally, data from the preview (ADR-106)
apps/web/e2e/site_rain.py | site_3d.py | site_perf.py   the website: rain keeps falling, 3D loads lean, timings (ADR-106)
Settings → Prices & costs (#/settings/costs|pricing|publish)   the price set per channel, versioned in app.db (ADR-098, 126)
<cover> → Price & shop (#/model/<id>/price)  one cover's cost, prices, fixed price (into the draft), shop place, B2B prices,
                                             orders, quotes (GET /api/prices/cover/<id>, PUT /api/prices/draft/fixed; ADR-126)
Covers → All covers ?prices=live|draft      every cover's cost, B2C, B2B, margin, source (GET /api/prices/list; ADR-126)
Settings → Publish & versions → Import     a price list as fixed prices, into the draft only (ADR-113)
COVER_DATA_DIR=~/cover-data uv run python scripts/prices_import.py FILE [--channel b2c] [--incl-vat|--ex-vat] [--json OUT] [--apply]
                                             the same matching report; --apply writes the draft, never publishes (ADR-113)
apps/web/e2e/priceimport.py                 the import in a real browser (sample: e2e/priceimport_sheet.py; usage in its docstring)
apps/api/coverapi/shipping.py              a consumer order's delivery: the carrier's rate by weight and box (`shipping.*`;
                                             DHL once its keys are in deploy/.env), else the country's fixed amount
                                             (ADR-136, docs/plans/shipping-carrier.md; payments: docs/plans/payments-stripe.md)
<website>/b2b, Shop → B2B customers         the B2B shop: business logins, own prices ex VAT, orders on account with atomic checkout, retry keys and restart dispatch recovery (ADR-104)
apps/web/e2e/b2b.py                         the B2B shop in a real browser (ADR-104; usage in its docstring)
apps/web/e2e/measure.py                     Measure, Vent sizes, the check list and measured fits in a real browser (ADR-111)
Arrangements → Send to the Desk; Desk → ARR   an arrangement approved by Rens and Wout (ADR-183); a change reopens it; DXF after approval (ADR-115)
                                            approval requires cut.dxf; missing approval fingerprints require reapproval
COVER_DATA_DIR=~/cover-data uv run python scripts/desk_arrangements.py [--apply] [--only a,b]   the existing arr-* to "ready for approval" (ADR-115)
COVER_DATA_DIR=~/cover-data uv run python scripts/desk_definitive.py --dry-run|--apply [--only a,b] [--json OUT]
                                             old definitive approvals (approval.json) that still match their cut file
                                             become Desk approvals with a history note (ADR-128; only the main session applies)
COVER_DATA_DIR=~/cover-data uv run python scripts/desk_gate_all.py --dry-run|--apply [--only a,b] [--db F] [--json OUT]
                                             the covers newly behind the Desk gate: grandfathered when already cut, produced or
                                             in active use, else to the Desk as "ready for approval" (ADR-128; dry run first)
apps/web/e2e/arrangements_desk.py           the arrangement → Desk workflow in a real browser (ADR-115; usage in its docstring)
<cover> → Adjust → Open sides                zip sets (ADR-169): side walls that become removable panels zipped in on three sides
                                             (features.connect_sides + cover.json's zip_groups); read-only here, chosen on the
                                             Desk card (Desk-first, 7 Dec 2026; "Change at the Desk"); openings in finished.json;
                                             the zipper's metres, sliders, minutes in the costing
Arrangements → Zip set                       each member keeps its own cover; dropped members snap open side to open side on
                                             their hem lines, connections (a double zipper, no fabric: no standing water) made
                                             where open sides touch; no cut file, not at the Desk; GET /api/prices/set/<id>
uv run python scripts/zip_sets_stage.py OUT [--model drawing-s46 --sides skirt-left,skirt-front-2]   a cover with open
                                             sides rebuilt in staging, compared, 2x/3x zip sets priced and drawn (ADR-169)
apps/web/e2e/zip_sets.py                    open sides and a zip set in a real browser (ADR-169; usage in its docstring)
Desk card → Check → Zip set                  the canonical place to choose open sides (Desk-first, 7 Dec 2026): shown when the
                                             card's zip is set or zip_available (a flattened cover with an eligible wall, card
                                             only, never the queue); the Open sides box embedded (OpenSides.tsx): walls to click,
                                             Save & export = PUT open-sides {sides, run: true}, the export job followed on the
                                             card; viewers read-only; the workshop sees facts, never GET open-sides
                                             (apps/web/e2e/desk_zip_panel.py). Its zip-set groups as chips + "Add group…"
                                             (several per cover, 7 Dec 2026); PUT /api/models/<id>/zip-groups {groups}, GET
                                             /api/zip-groups; cover.json's top-level zip_groups (legacy features.connect_group
                                             read while absent; the list wins even empty), read live (connect.groups_of):
                                             no export, an approval stays; matching pairwise: shared group or either without
                                             (connect.groups_compatible); deprecated PUT zip-group refused on >1 group
apps/web/e2e/zip_group.py                   the zip-set groups on the Desk card and the Open sides box in a real browser
uv run python scripts/bbq_models.py OUT [--only a,b] [--steps build,cover,check]   premium barbecues as catalogue models in
                                             staging (bbq-<brand>-<model>): built from published sizes or 3D Warehouse, covered,
                                             audited and re-measured (ADR-119; list and sources in docs/plans/bbq-covers.md)
apps/web/e2e/bbq.py                         the configurator's barbecue option in a real browser (ADR-119; usage in its docstring)
3D view → Measure | Vent sizes; <model>/files/checklist.pdf   measuring on the cover, the workshop's check list (ADR-111)
3D view → Show ▾ → Logo                    each vent's logo on its sewn hood, from finished.json's logos_mm (vents.json
                                             format 3), the cover page and the Desk card (ADR-146)
apps/web/e2e/vent_logo.py                   the Logo layer in a real browser, a cover's 3D tab and a Desk card (ADR-146)
3D view → Zippers; Show ▾ → Zippers          each open side's zipper on the cover page's and the Desk card's 3D, on by default:
                                             finished.json openings' run_3d_mm (cover export, from panels.npz's seam edges,
                                             connect.runs_3d), served as zippers.json (made when opened, connect.zippers_doc;
                                             no outline: viewers and the workshop too; ADR-180)
Arrangements → Zip set → Plan | 3D; Desk card → Zip set in 3D   the set in 3D: each member's furniture and own pieces
                                             placed as in the plan (arrange.scene_matrix), double zippers along each open
                                             side's own 3D run (green, refused red), free open sides amber; POST
                                             /api/arrangements/zip3d (editors), GET /api/arrangements/<id>/zip3d and GET
                                             /api/models/<id>/zip-sets (viewers, workshop); ZipSet3D.tsx via lazy3d.tsx,
                                             DeskZip3D.tsx on the card, view3d.ts (ADR-181)
apps/web/e2e/zip_3d.py                      the zippers in 3D in a real browser: Desk card, cover page, roles, the whole zip set
                                             on the Desk card and Arrangements, screenshots (usage in its docstring)
<cover> → Pieces → Cutting file; Desk card → Pieces   cut.dxf drawn on the server (layers CUT/PEN/texts, zoom, pinch,
                                             piece sizes and edges, measure, an older revision beside it with what changed);
                                             GET /api/models/<id>/cutview[.svg|/diff], cached in <data>/cutview-cache by
                                             the cut fingerprint; watermarked until approved (ADR-147, `desk.preview_*`)
apps/web/e2e/dxf_view.py                    the Cutting file view in a real browser: cover page and Desk card, 1440 and an
                                             iPad (touch), light and dark, layers, rights (usage in its docstring)
apps/web/e2e/ipad.py                        the studio on an iPad (ADR-154): fields 16px on touch (no Safari zoom), a long press
                                             shows a title (src/touchTips.ts), the home-screen app (public/manifest.webmanifest,
                                             no service worker), 3D pixel ratio capped and "Reload 3D" after a lost context
                                             (src/gl.tsx), three.js only with the first 3D view (src/lazy3d.tsx: import 3D views
                                             from there); icons: scripts/app_icons.py
apps/web/e2e/uinav.py                       the studio's map (ADR-122, 124, 126): every menu item per role, every old address, a
                                             cover's and a Desk card's tabs, a cover's Price & shop, All covers' prices, All covers' filters, the search, the theme,
                                             1440/1024 (touch)/820 px, light and dark with a strict contrast check, field borders 3:1,
                                             the (i)s (placement, Enter/Escape/tap) and named icon controls (ADR-130), screenshots;
                                             docs/handbook/navigation.md
Work → Workshop (#/work/workshop)           the orders to make (Send to production, editors and admins), approved covers: files
                                             (DXF behind the gate), fits, customers' answers (ADR-124, ADR-128); the workshop login's start page
Shop → Orders → Send to production          a paid order (or one on account) waits until someone in the studio sends it: then its cover is
                                             made, goes to the Desk as an ORDER (first, one-click approval) and the DXF follows (ADR-128)
Covers → All covers (#/covers/all[?view=cards])   Models + Catalogue: one filter row, Table / Cards, batch selection (ADR-124)
Covers → New cover (#/covers/new)           a 3D file, a drawing (PDF), reference pairs (zip) on one page (ADR-124)
header: Search (Ctrl+K) · theme (sun/moon)   covers, Desk codes, questions, orders (admins); light/dark per browser (ADR-124)
apps/web/src/studio.css                     the one stylesheet: tokens light and dark (A · iOS light, ADR-130), the four page
                                             templates (ADR-124); apps/api/tests/test_web_tokens.py keeps every text 4.5:1, borders 3:1
apps/web/src/icons/                         Cover Studio's own icons (glyphs.tsx), Icon, Info (the (i)), StatusChip, Heading (ADR-130)
cd apps/web && node e2e/iconsheet.mjs OUT.html   every icon at 16/20/24 px, light and dark, to look at (ADR-130)
apps/web/e2e/uiaudit.py | uiaudit_proto.py   every studio page at 1440/820 px with control counts; the proposed layout's
                                             prototype (out/uiaudit/prototype/index.html, static) — docs/plans/studio-ui.md
cover info <mesh | model dir>               size, triangles, area; analytic check for test shapes
cover testsheet --out DIR                   M0 machine test sheet DXFs
make shapes     procedural test shapes into testdata/generated/
make testsheets regenerate testdata/machine/*.dxf (a test checks they are current)
make golden     regenerate testdata/golden/info/ and hull/ (golden outputs), then review the diff
make api-dev    web app and API on :8080     make web-dev   Vite dev server on :5173
make web-build  build the pages (apps/web/dist)
make deploy     build the app image and `docker compose up -d app` (127.0.0.1:8080)
cover-users list | add <name> --role admin|editor|viewer|workshop [--approve] | invite <name>   users (ADR-047);
                                             --approve: approves at the Desk; the workshop role never approves, sees no prices
                                             or settings, reads the Desk and adds fits and comments (ADR-128, security.WORKSHOP_*)
cover-users two-factor status|off|on       the login code by mail; on without a mail server refuses logins (ADR-123)
COVER_DATA_DIR=~/cover-data uv run python scripts/quotes_clean.py [--dry-run]   price proposals older than
                                             limits.quotes_keep_days that no order names (housekeeping.sh daily, ADR-123)
caddy validate --config deploy/Caddyfile --adapter caddyfile   check the Caddyfile (request size walls, log redaction; ADR-123)
cover-site "<what should change>" | --publish | --discard | --history | --translate   the shop's website with the AI CMS, all languages (ADR-062, 064)
scripts/release.sh v1.2.3 "what is new"     test, tag, build ~/releases/v1.2.3 and switch the app to it (ADR-053); a failed
                                             restart or health check switches back by itself and says so; the first service
                                             install (daemon-reload) is printed for a person (ADR-129)
RELEASE_REGRESSION=1 [RELEASE_REGRESSION_SAMPLE=N] scripts/release.sh ...   first a sample of approved covers re-made
                                             on a staging copy; an unexplained change refuses the release (off by default, ADR-161)
COVER_DATA_DIR=~/cover-data uv run python scripts/regression_snapshot.py [--apply] [--only a,b]   every Desk-approved cover's
                                             numbers (pieces, edges, seams, vents, roll) in <data>/regression/<id>.json; a new
                                             Desk approval writes its own (coverapi.desk, never blocking it; ADR-161)
COVER_DATA_DIR=~/cover-data uv run python scripts/regression_check.py --sample [N] | --all | --only a,b [--models STAGING]
                                             approved covers re-made (flatten, export --force) with the current engine in
                                             staging (default out/regression), compared within `regression.*`; report.json/.txt,
                                             exit 1 on a change or failure; --accept MODEL --by NAME --why TEXT: a person only
scripts/rollback.sh [v1.2.3 | --list]       back to the release before (or a chosen one) in seconds
sudo systemctl restart cover-web            the app as a service (runs ~/releases/current; after the move as user `cover` from
                                             /srv/cover/releases/current, ADR-182); Caddy serves https://covers.suns.nu
                                             and https://covers.s2dio.living, the same studio (ADR-157, `security.STUDIO_HOSTS`)
scripts/move-to-cover-user.sh [--check | --undo | --trial-unit]   the move to the service user `cover` (ADR-182,
                                             docs/plans/service-user-cover.md): prints Rick's sudo steps and the undo, never runs
                                             them; --check: read-only readiness as dev (folders, the release, the secrets' NAMES,
                                             rootless Docker). After it: data /srv/cover/data (~/cover-data links there, also the
                                             repo's models/), secrets /etc/cover/cover.env (sudoedit, then restart; COVER_ENV_FILE),
                                             releases built with a Python in /srv/cover/python (release.sh --build|--check-build)
make backup     the data directory to ~/backups (5 kept, room checked first; R2 when COVER_BACKUP_REMOTE is set, a failed copy
                is FAILED in last_backup.txt, ADR-129); scripts/housekeeping.sh [--dry-run] daily (safety copies > 14 days,
                releases beyond 8, scratch and merged agent worktrees unchanged for 7 days: scripts/tmp_clean.py, ADR-153)
scripts/rounds/run.sh daily|weekly (cron)   Claude Code's rounds without a session: 18:30 daily, Mondays 07:00 (ADR-163)
scripts/watchdog.py (cron, 10 min)          one mail per problem (kind + subject): at the start, a reminder a day at most,
                                             "opgelost" when resolved; through the outbox; <data>/watchdog.json; admins see
                                             the open ones as a red banner (GET /api/admin/problems, ADR-153)
coverapi/config_checks.py                   settings that would fail open, said loudly: logged at start-up, in GET /api/admin/system
                                             (config_warnings), the errors on that red banner too (Turnstile, ADR-172)
COVER_DATA_DIR=~/cover-data uv run python scripts/nest_fill.py [--only a,b] [--report OUT.json]   every cover's pieces nested
                                             on their true shape into <data>/nest-cache (daily in housekeeping.sh); the costing
                                             uses it when the price set's "Fabric metres from the nest" is on (ADR-166; calibrated on the table's nest, ADR-168)
COVER_DATA_DIR=~/cover-data uv run python scripts/nightly_check.py [--dry-run | --first-run] [--only a,b]   (cron 00:45)
                                             every cover's audit (no AI) and Desk fingerprint again, read-only on covers:
                                             <data>/nightly/<date>.json + latest.json; pass→fail per check is one question
                                             (key nightly:<group>:<date>); the watchdog minds its age (`nightly.*`, ADR-160)
Settings → System & logs → Mail             the mail outbox: waiting and failed mails, Send again; every send attempt logged (ADR-129)
POST /api/jobs/<id>/rerun                   "Run again" for a job a restart interrupted (or a failed one; ADR-129)
cd apps/site && npm run dev | npm run deploy | npm run deploy:preview   the website's Worker (ADR-066); preview after make web-build
curl -sI <website> | grep x-site-build       the commit the deployed Worker was built from (a secret change keeps the old code; ADR-139)
cd apps/site && npm test | npm run check     the Worker's tests (security headers, no studio routes) and typecheck (ADR-103)
<website>/api/v2 (docs, openapi.json, kinds, match, quote, order-link, covers, suggest)   the API for AI agents: open
                                             with limits (limits.agent_*), partner keys (Settings → Website & API keys;
                                             a B2B one gets that company's prices ex VAT; /api/b2b/v2 for a B2B login),
                                             photo recognition only with a key, order links only (a person pays), no
                                             personal data; /llms.txt, /llms-full.txt, /measure, /covers with JSON-LD;
                                             preview only until the shop setting agent_api_enabled + the Worker's
                                             AGENT_API (ADR-139, docs/handbook/agent-api.md, docs/plans/agent-access.md)
<website>/mcp                               the MCP server for Claude, ChatGPT and other agents (ADR-145): the official MCP SDK,
                                             stateless Streamable HTTP (protocol 2026-07-28 and the 2024-11-05…2025-11-25
                                             handshake), tools list_kinds, find_cover, get_quote, get_cover, create_order_link,
                                             suggest_from_photo (partner key, Authorization: Bearer); each tool is one in-process
                                             /api/v2 request with the caller's headers (same limits, prices, refusals);
                                             limits.agent_mcp_per_hour for the protocol's own messages; behind the same two
                                             switches as /api/v2 (coverapi/agent_mcp.py; adding it: docs/handbook/agent-api.md)
Shop → Dealer embeds (#/shop/dealers)       our configurator on a B2B dealer's own website (ADR-150): <s2dio-configurator
                                             dealer="dpk_…"> from /embed/v1/configurator.js (apps/web/src/embed/, vite.embed.config.ts)
                                             or the frame /embed/v1/frame; per site its domains (CORS and frame-ancestors per dealer),
                                             look, texts nl/en/de/fr, kinds, fabrics, prices (B2B + margin or a price list, computed in
                                             coverapi/dealer_embed.py only: never the purchase price in a page), our checkout in its look
                                             or the order to the dealer (confirm → B2B order on account), events, secret key (verify),
                                             counts; limits.embed_*; preview only (dealer_embed_enabled + the Worker's DEALER_EMBED);
                                             demo dealers config/embed_demo.json at preview.<domain>/embed-demo; texts config/embed_texts.json
apps/web/e2e/dealer_embed.py                the dealer embed in a real browser (seed: e2e/dealer_embed_seed.py; usage in its docstring)
uv tool install ./clients/cli; covers find --kind sofa --width 230 --depth 90 --height 85 [--json]
                                             the agent API from the command line (quote, kinds, link, cover; --api, --key)
config/agent_kinds.json                     the kinds an agent may name, their sizes and the measuring guide's texts
```

Settings marked `[server-only]` in config/defaults.yaml (the AI's hosts, spending caps, `limits.*`)
are set only there: no model, preset, learned rule, `--set` or UI override (ADR-123).

Staging scripts validate output roots and model destinations with
`coverengine.staging.guard_staging_output` before writes. Live `models/` and
`~/cover-data/models` (including symlink aliases and ancestors) must never be staging outputs.
Every script in scripts/ that writes model folders does this (ADR-129, `engine/tests/test_scripts_staging.py`
keeps the list); only the deliberate live-metadata tools (desk_fingerprints, desk_arrangements,
desk_import, questions, prices_import, quotes_clean, link_proposals, nightly_check) write live data, each dry-run first.

Stability rules (ADR-129): jobs a stopped server left are "interrupted" on start-up; a mail is
"sent" only when the SMTP server accepted it, through `coverapi.mailer.queue` (outbox, retries)
unless it holds a secret (login code, password link: `mailer.send` once); the shop's checkout
carries an idempotency key; a cached step is skipped only while every file it wrote exists.
`make test` runs pytest in parallel (pytest-xdist); `make test-serial` runs it in one process.

## How to work in this repo (instructions for Claude Code)

- You are the only developer. Decide technical matters yourself (libraries within the stack,
  algorithms, code structure) and record them in docs/DECISIONS.md. Ask the owner only about
  domain and business questions: fabric and welding values, what a good cover looks like, UX
  preferences, priorities.
- Follow docs/PLAN.md in order. Start each milestone in plan mode, show the plan, wait for a go.
  Finish each milestone with `docs/reports/M<n>.md` written for a non-developer: what works
  now, how to try it, what was measured, what comes next. Then stop.
- `main` always works. Small commits, `make test` before every commit, push at the end of every
  session. Deploy only from tagged commits (`scripts/release.sh`, ADR-053) and never leave the
  deployed app broken.
- At a physical gate produce the files, a printed checklist and a measurement sheet, then wait.
  Record results and every tolerance change in docs/DECISIONS.md.
- A parameter change after a test is an edit to `config/defaults.yaml` or to the model's
  `CoverDefinition`, never a change in code. If a test shows that a value needs to exist that is
  not yet a parameter, make it one first.
- Learn from every remark (ADR-055): an owner's correction on one model becomes a stored AI
  lesson, an audit check, a test and a DECISIONS line in the same commit, and is then swept
  over all models. Fixing the one model is never the end.
- Prefer the simplest approach that meets the acceptance criteria; write the better alternative
  into docs/DECISIONS.md instead of building it early.
- Licences: this is an internal tool, so any OSI licence is acceptable, GPL included. Keep
  docs/LICENSES.md current so a later decision to sell the software stays possible.
- Secrets live only in environment variables, `deploy/.env` (git-ignored) or, for the service as user
  `cover`, `/etc/cover/cover.env` (`coverengine.params.registry.env_file()`, ADR-182). Never in code,
  logs or reports.
- Write the operator handbook in docs/handbook/ as features land; the owner is the first user.
- Keep this file current in the same commit as the change it describes.

The Desk's approval is the only approval (ADR-128: the cover page's definitive drawing is
retired; a Desk approval stamps sizes.pdf and cutting-list.pdf into approved/). Every cover's
cutting-table DXF waits for it (`desk.gate_scope: all`; drawings, arrangements, SUNS, barbecues,
orders). Desk approvals record the cut fingerprint (ADR-120); changed cuts return to waiting.
It takes two approvals (ADR-183; Rick, 11 Dec 2026, Rens's feedback): every name in
`desk.required_approvers` ("rens,wout") approves the same cut fingerprint, separately, kept per
person in desk.json's `approvals`; only the last one approves (status, `approved`, stamps, order,
regression snapshot, DXF). Others' approve is refused (403); a changed cut drops a half approval,
a reject clears them; empty = one approval. apps/api tests run with it empty (conftest.py) unless
they ask for the `two_approvals` fixture (test_desk_two_approvals.py).
Historical DXFs require an approved fingerprint. Every approval is also a regression reference
(<data>/regression, ADR-161): an engine change that moves an approved cover's numbers shows in
`scripts/regression_check.py` until a person accepts it. Earlier approvals are grandfathered lazily or
with `uv run python scripts/desk_fingerprints.py --dry-run|--apply` (COVER_DATA_DIR/models).
The workshop role's API access is an allow-list (`coverapi/security.py`): a new route stays closed
to it until it is named there.
Viewing is not downloading (ADR-147): the Cutting file view draws cut.dxf on the server
(`coverengine/export/cutview.py`, `coverapi/cutview.py`) and serves only an SVG and a meta without
outlines, with "PREVIEW – NOT FOR CUTTING" in the drawing until the Desk approved that very
fingerprint; never the DXF's bytes, never cut.svg. Admins, approvers and editors see it; the
workshop only where `desk.dxf_allowed`; viewers never.

## Current cover project inputs

- The workshop's returned answers (4 Dec 2026, fabric and cost price) are recorded outside the public repository in `<data>/answers/answers-2026-12-04.md` and the machine-readable `<data>/answers/answers-2026-12-04.json` (purchase prices stay private). Read both before changing zipper/cover construction logic or prices. They are draft workshop inputs, not production approval.
