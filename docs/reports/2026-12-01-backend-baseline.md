# Backend baseline, 1 December 2026 (task C1)

The measured starting point for the backend cleanup. A Codex audit could not run its tools (read-only
sandbox); this report runs them. No application code was changed. Commit measured: `b91d209`
(main), branch `round1/c1-baseline`.

## Summary

1. Editors cannot "Send to production" (or change an order's status). The handler and the UI say
   editors may, but the front door demands admin under `/api/admin/` (A1).
2. The admin-only Orders and Requests pages read APIs that only require edit, so editors can read
   every order's customer data (A2).
3. Viewers can download `cut.svg` and `pattern.svg` of covers that are not approved, while ADR-147
   keeps the cutting file view away from viewers (A3).
4. A viewer who counts as a Desk approver (the flag or a name in `desk.approvers`) can never
   approve: the front door refuses the POST first (A4).
5. The workshop allow-list has no stale entries. The workshop login does get public sale prices
   through `/api/public/v1/quote` (A6).
6. The suite passes in 11 minutes. One test is flaky under load:
   `test_cutview.py::test_a_big_cover_draws_quickly` asserts a duration but is not marked `timing`.
7. radon does not see route handlers, because they are closures inside `install()`. By ruff's
   count, `dealer_embed.install` (165), `shop.install` (159), `b2b.install` (129) and
   `agent_api.install` (127) are the most complex code in the backend.
8. Neither package has a module-level import cycle. The suspected commerce and engine cycles exist
   only through deferred imports.
9. Six functions or classes are dead. Vulture's two hits at 80 % are false positives.
10. There are 37 SQLite tables in one app.db, with no schema version. Four additive `ALTER TABLE`
    upgrade paths exist, and three modules re-run their schema script on every connection.

## 1. Test suite

`PYTEST_ADDOPTS="--durations=30 -rs" make test`, run twice in a row on the VPS (8 cores,
`PYTEST_WORKERS=6`). Other agent sessions were running on the same machine (load average 9 to 15),
so the wall times are an upper bound.

| | Run 1 | Run 2 |
|---|---|---|
| lint (ruff check, ruff format, mypy on 138 files) | pass | pass |
| parallel part (`-m "not timing"`, 6 workers) | 1250 passed, 2 skipped, 439 s | **1 failed**, 1249 passed, 2 skipped, 959 s |
| timing part (`-m timing`, 3 tests, alone) | 3 passed, 217 s | not run (make stopped) |
| `make test` wall time | **662 s (11 min)**, exit 0 | 961 s, exit 2 |

Machine load during run 2 rose to 15-19 (other sessions' work), which explains the doubled times.

**Flaky test:** `engine/tests/test_cutview.py::test_a_big_cover_draws_quickly` asserts that
drawing a 60-piece DXF takes under 6 s (test_cutview.py:197). Under load it took 12.5 s. It is a
duration assertion but is not in the `TIMING` set in conftest.py:16, so it runs inside the parallel
part instead of on its own. Fix: add it to `TIMING`.

**Skips (2, both environmental):**

| Test | Reason |
|---|---|
| engine/tests/test_flatten.py:393 | no `DEEPSEEK_API_KEY` (deploy/.env on the server) |
| engine/tests/test_dispose3d.py:14 | `npm ci` not run in apps/web |

**Slowest 30, run 1** (setup = a shared fixture building a cover):

| s | phase | test |
|---|---|---|
| 154.4 | call | engine/tests/test_drape.py::test_style3d_drapes_the_tablecloth_with_canvas_like_stretch |
| 92.2 | setup | engine/tests/test_seams.py::test_box_gives_top_and_four_skirts |
| 79.6 | setup | engine/tests/test_hull.py::test_table_top_is_flat_when_gaps_are_bridged |
| 62.8 | call | apps/api/tests/test_arrangements.py::test_place_snap_and_build_one_cover |
| 57.7 | call | engine/tests/test_drawing_isofit.py::test_the_strip_can_fall_towards_the_seat_so_no_water_stays |
| 54.9 | setup | engine/tests/test_flatten.py::test_cover_patterns[box_with_legs] |
| 47.4 | call | engine/tests/test_kind.py::test_an_l_shaped_cover_from_a_drawing_becomes_the_drawn_pieces |
| 42.8 | call | engine/tests/test_drawing_isofit.py::test_route_a_builds_a_corner_sofa_from_its_top_view_and_3d_picture |
| 41.6 | call | engine/tests/test_hull.py::test_balloon_makes_a_table_drain |
| 37.3 | setup | apps/api/tests/test_approval.py::test_a_desk_approval_stamps_without_opening_the_drawing |
| 35.2 | call | engine/tests/test_outline.py::test_an_organic_outline_is_followed_bays_and_all |
| 33.7 | setup | apps/api/tests/test_unfold.py::test_every_piece_unfolds_and_the_fabric_adds_up |
| 33.6 | call | apps/api/tests/test_api.py::test_plan_view_and_hand_placed_seams |
| 33.5 | call | engine/tests/test_drawing_isofit.py::test_the_pieces_meet_at_the_corner_and_fit_the_roll |
| 32.7 | call | engine/tests/test_answers_box.py::test_a_corner_sofa_in_one_file_is_built_as_an_l |
| 32.1 | call | engine/tests/test_answers_box.py::test_a_box_top_wider_than_the_roll_is_cut_in_strips |
| 30.2 | call | engine/tests/test_flatten.py::test_cli_run_and_diff |
| 29.1 | call | apps/api/tests/test_api.py::test_reference_zip |
| 27.8 | call | engine/tests/test_hull.py::test_preview_shows_where_water_stays |
| 25.3 | call | engine/tests/test_arrange.py::test_an_l_arrangement_gets_an_l_cover_with_a_sharp_inner_corner |
| 24.4 | call | engine/tests/test_flatten.py::test_the_vents_on_the_inner_walls_of_an_l_face_the_open_corner |
| 22.9 | setup | apps/api/tests/test_api.py::test_upload_runs_every_step |
| 22.0 | call | engine/tests/test_stepcache.py::test_a_vent_setting_reruns_export_only_and_clearance_reruns_from_hull |
| 20.2 | call | engine/tests/test_hull.py::test_draped_table_follows_slats_with_small_bridge |
| 18.0 | setup | engine/tests/test_measure.py::test_vent_numbers_are_the_cutting_files |
| 17.1 | call | engine/tests/test_flatten.py::test_box_cover[slatted_table] |
| 16.8 | setup | engine/tests/test_stepcache.py::test_every_step_leaves_a_stamp_and_an_unchanged_run_skips_all |
| 16.8 | call | engine/tests/test_stepcache.py::test_catalogue_notes_do_not_count_and_force_always_runs |
| 16.4 | call | engine/tests/test_seams.py::test_roll_width_split_keeps_every_panel_a_disk_that_fits |
| 16.1 | call | apps/api/tests/test_drawing_upload.py::test_the_ai_button_queues_the_ai_reading |

Timing part, run 1: `test_500k_triangle_soup_under_a_minute` 179.2 s (it passes, so its
assertion times only part of the test), `test_2000_part_assembly_under_two_minutes` 22.6 s,
`test_200k_triangle_panel_under_3_seconds` 6.2 s.

The `slow` set in conftest.py:21 (used by `make test-fast`) misses several tests that take over
15 s: test_seams box fixture (92 s), test_flatten `box_with_legs` fixture (55 s), test_approval
(37 s), test_unfold (34 s), test_api plan view, reference zip and upload (23-34 s), test_stepcache
(17-22 s), test_measure (18 s).

## 2. Complexity (radon)

`uvx radon cc -s -n C apps/api/coverapi engine/coverengine`: **260 blocks at grade C or worse**
(C 180, D 54, E 11, F 15).

**Caveat that matters for the cleanup:** radon does not count functions nested inside another
function. Every route handler in `coverapi` is a closure inside an `install(app, ...)` function,
so radon scores e.g. `dealer_embed.install` as A (1). Ruff's McCabe check, which does count the
closures (`uvx ruff check --isolated --select C901 --ignore-noqa`), gives the real size of the
route modules:

| install function | McCabe (ruff, incl. closures) |
|---|---|
| apps/api/coverapi/dealer_embed.py:592 `install` | 165 |
| apps/api/coverapi/shop.py:856 `install` | 159 |
| apps/api/coverapi/b2b.py:771 `install` | 129 |
| apps/api/coverapi/agent_api.py:567 `install` | 127 |
| apps/api/coverapi/main.py:95 `create_app` | 84 |
| apps/api/coverapi/security.py:199 `install` | 70 |
| apps/api/coverapi/prices.py:407 `install` | 66 |
| apps/api/coverapi/desk.py:1204 `install` | 41 |
| apps/api/coverapi/arrangements.py:62 `install` | 35 |

The 25 most complex top-level functions and methods (radon):

| # | CC | Grade | Where | Function |
|---|---|---|---|---|
| 1 | 108 | F | engine/coverengine/match_drawings.py:251 | `review` |
| 2 | 64 | F | engine/coverengine/costing.py:320 | `validate` |
| 3 | 61 | F | apps/api/coverapi/link_score.py:407 | `score` |
| 4 | 60 | F | apps/api/coverapi/dealer_embed.py:236 | `clean_settings` |
| 5 | 54 | F | apps/api/coverapi/prices_import.py:423 | `analyse` |
| 6 | 53 | F | apps/api/coverapi/link_score.py:274 | `facts` |
| 7 | 51 | F | apps/api/coverapi/desk.py:1091 | `correct` |
| 8 | 50 | F | apps/api/coverapi/shop_suggest.py:818 | `find_comparable` |
| 9 | 49 | F | engine/coverengine/drawing_given.py:492 | `_skirt_runs` |
| 10 | 47 | F | apps/api/coverapi/questions.py:562 | `question_mails` |
| 11 | 45 | F | engine/coverengine/seams/build.py:170 | `_cut_cover` |
| 12 | 44 | F | engine/coverengine/seams/build.py:774 | `_assemble` |
| 13 | 43 | F | engine/coverengine/drawing_route.py:210 | `read` |
| 14 | 43 | F | engine/coverengine/audit.py:427 | `vent_checks` |
| 15 | 42 | F | engine/coverengine/seams/facets.py:132 | `join` |
| 16 | 40 | E | engine/coverengine/swept.py:138 | `build` |
| 17 | 40 | E | engine/coverengine/finish/finish.py:597 | `vent_bases` |
| 18 | 39 | E | engine/coverengine/unfold.py:156 | `_build` |
| 19 | 36 | E | engine/coverengine/costing.py:575 | `costing` |
| 20 | 36 | E | engine/coverengine/compare.py:400 | `report` |
| 21 | 35 | E | engine/coverengine/plan_profile.py:198 | `build` |
| 22 | 35 | E | apps/api/coverapi/shop_suggest.py:583 | `read_web_detection` |
| 23 | 34 | E | engine/coverengine/drawing_route.py:385 | `build` |
| 24 | 33 | E | engine/coverengine/export/cutview.py:386 | `render` |
| 25 | 32 | E | engine/coverengine/audit.py:706 | `measure` |

Maintainability index (`uvx radon mi`): 114 files A, 13 B, **11 C**:

| File | MI |
|---|---|
| apps/api/coverapi/desk.py | 0.00 |
| apps/api/coverapi/shop_suggest.py | 0.00 |
| engine/coverengine/cli.py | 0.00 |
| engine/coverengine/finish/finish.py | 0.00 |
| engine/coverengine/audit.py | 1.27 |
| apps/api/coverapi/dealer_embed.py | 2.66 |
| engine/coverengine/drawing_isofit.py | 4.07 |
| apps/api/coverapi/shop.py | 5.92 |
| engine/coverengine/seams/build.py | 6.44 |
| engine/coverengine/drawing_given.py | 7.14 |
| apps/api/coverapi/b2b.py | 8.64 |

## 3. Dead code (vulture)

`uvx vulture apps/api/coverapi engine/coverengine scripts --min-confidence 80` reports only two
hits, both false positives: `parcel` at apps/api/coverapi/shipping.py:44 and :80 is a parameter of
the `Carrier` Protocol and of the stub `DhlCarrier.rate`.

At `--min-confidence 60` vulture lists 193 unused functions, classes and methods. Almost all are
route handlers, middlewares and exception handlers registered by decorator, the `cmd_*` functions
of scripts/questions.py (dispatched through `globals()`, line 357) and `HTMLParser` callbacks in
shop_suggest.py. After excluding those and grepping each remaining name across apps/, engine/,
scripts/, clients/, config/ and deploy/ (Python, TS/TSX, JS, shell, YAML), these are dead with
confidence:

| Where | Name | Evidence |
|---|---|---|
| apps/api/coverapi/agent_api.py:445 | `Usage.endpoint_today` | no reference anywhere |
| apps/api/coverapi/auth.py:486 | `Auth.forget_devices` | no reference; the same `DELETE FROM trusted WHERE user_id=?` is inlined at auth.py:339, :355, :406 |
| apps/api/coverapi/desk.py:262 | `remark_open` | only named in a comment (scripts/desk_open_remarks.py:21) |
| engine/coverengine/arrange.py:129 | `combine` | no reference; callers use `combined()` |
| engine/coverengine/drawing_given.py:583 | `side_profile` | no reference |
| engine/coverengine/io/placement.py:83 | `Placement` (dataclass) | no reference |

## 4. Routes and roles

### How access is decided

Three layers, in this order:

1. `front_door` middleware, apps/api/coverapi/security.py:202. For `/api/*` with logins on:
   - no session and not under `OPEN_PATHS` (security.py:43): 401;
   - role `workshop` and not under `OPEN_PATHS`: only what `workshop_may` allows (the
     `WORKSHOP_READ` / `WORKSHOP_WRITE` regexes, security.py:59-74); writes only by POST;
   - POST/PUT/PATCH/DELETE outside the shop prefixes: Origin must match Host (only when an Origin
     header is sent), then `_change_allowed` (security.py:263): `/api/auth/*` anyone logged in,
     `/api/admin/cms*` and `/api/admin/matches*` edit, other `/api/admin/*` **admin**,
     `/api/questions*` view, everything else edit.
   - GET: any logged-in role, no further check.
2. Sub-gates for the open prefixes: `website_gate` (shop.py:934, the closed website link),
   `b2b_gate` (b2b.py:846), the agent API's `door` (agent_api.py:695), the embed's own checks.
3. The handler: `require(request, right)` (security.py:175), `current_user`, `desk.approver`,
   `desk.worker`, `questions.is_owner`/`may_answer`, `cutview.may_view`, `desk.gate` for DXFs.

`User.may` (auth.py:156): admin = role admin; edit = admin or editor; approve = flag `can_approve`
and not workshop; view = any active user. `desk.approver` (desk.py:323) = admin, or the flag, or a
user name in `desk.approvers`; never the workshop role. **An approver can therefore be a viewer.**

### Inventory

262 routes on the app built in-process (`create_app(tmp, web_dir, login_required=True)`, with
`index.html`, `b2b.html`, `shop.html` present so the page routes register), plus the static mount
at `/`. Full list with handler file:line and the checks found in each handler:
appendix A.

| Front-door class | Routes | Who reaches the handler |
|---|---|---|
| `/api/admin/*` change | 30 | admin (except cms, matches: editor) |
| other `/api/*` change | 47 | admin, editor (workshop: 7 allow-listed POSTs) |
| `/api/questions*` change | 6 | any logged-in user; handlers check owner/answerer |
| `/api/auth/*` change | 2 | any logged-in user |
| `/api/*` GET | 77 | any logged-in user incl. viewer (workshop: allow-list) |
| open prefixes (`/api/shop`, `/api/public`, `/api/b2b`, `/api/v2`, `/api/b2b/v2`, `/api/embed`, login, invite, health) | 78 | public / B2B session / agent key / dealer key, each with its own gate |
| pages (`/shop/*`, `/embed/v1/*`, `/robots.txt`, `/sitemap.xml`, `/llms*.txt`, `/media/*`, `/mcp`) | 22 | public (website-link gate) |

Workshop allow-list check: every alternative in `WORKSHOP_READ` and `WORKSHOP_WRITE` matches at
least one registered route (29 routes reachable by the workshop login). **No stale entries.**

### Inconsistencies found (each verified with a TestClient probe against an app with logins on)

| # | Severity | What | Where | Probe result |
|---|---|---|---|---|
| A1 | **High (broken feature)** | "Send to production" for editors. The handler requires edit, `/api/workshop` tells editors `can_produce: true` and the docstring says "editors and admins", but the path is under `/api/admin/` so the front door demands admin. Editors see the button and get 403. Same for `PUT /api/admin/orders/{oid}` (status change). | shop.py:1910 `order_produce`, shop.py:1882 `change_order`; desk.py:1273 `can_produce`; security.py:270-271 | editor: 403 "your account may not change this"; `can_produce` = true |
| A2 | **High (data exposure vs the UI)** | Admin-only pages whose read API is editor-reachable. Shop → Orders, Requests (nav.ts:123, 130: `who: "admin"`) read `GET /api/admin/orders` (`SELECT *` of `orders`: customer e-mail, the whole customer form in `data`, the order's access token, the Mollie id), `/api/admin/matches`, `/api/admin/learning`, `/api/admin/feedback`, `/api/admin/feedback/photo/{name}`, which require only edit. cover_commerce.py:278 deliberately hides a cover's orders from editors ("admins only"), so editors get through the list API what the cover page withholds. `PUT /api/admin/matches/{mid}` is editor-writable by design (security.py:268, ADR-062/064) while its page is admin-only. `GET /api/admin/requests` is admin (consistent). | shop.py:1872, :1500, :1511, :1548, :1700, :1711 | editor: 200 on orders, matches, learning; 403 on requests |
| A3 | **Medium (policy mismatch)** | Cut pieces as SVG for viewers. ADR-147: the cutting file is shown to admins, approvers and editors, "viewers never"; `/cutview` enforces that (cutview.py:56). But `GET /api/models/{id}/files/cut.svg` and `pattern.svg` (the DXF's geometry at scale) are served to every logged-in role except workshop, approved or not; the role check in `file()` covers the workshop only. | main.py:246-277 | viewer: 200 on files/cut.svg and pattern.svg of an unapproved cover; 403 on /cutview |
| A4 | **Medium (dead permission)** | Approver who is a viewer. `desk.approver` accepts a viewer with `can_approve` or a user name in `desk.approvers` (tests use `("rens", "viewer")`, test_cutview_api.py:18), and the handlers of `POST /api/desk/{id}`, `/api/desk/{id}/correct`, `/api/desk-rules` and `POST /api/desk-products` check `approver`. The front door refuses every change by a viewer first, so such an approver can view the cutting file but can never approve, correct or accept a rule. Either the approver rule should require editor or the front door should let approvers through for these paths. | desk.py:323, :1387, :1424, :1469; products_sheet.py:578; security.py:274 | viewer+can_approve: 200 on /cutview, 403 on POST /api/desk/{id} |
| A5 | Low | Handlers that ask for less than the front door gives. `POST /api/arrangements/snap` and `/footprints` call `require(request, "view")` (read-only calculations), but as POSTs they need edit at the front door; viewers get 403. Harmless, but the handler's intent is not what happens. Conversely `cms_publish`/`cms_restore` require admin in the handler under an editor-writable prefix (stricter, fine). | arrangements.py:131, :147 | viewer: 403 |
| A6 | Low | The workshop sees prices through the public quote API. `webshop.caller` (webshop.py:98) accepts any studio session as the "site", and `/api/public/` bypasses the workshop allow-list (it is in `OPEN_PATHS`). The workshop login gets sale prices (ex/inc VAT) from `POST /api/public/v1/quote`, against "the workshop sees no prices" (ADR-128). Same for any `/api/shop/*` quote. Public prices only, never cost. | webshop.py:98-112, security.py:213 | workshop: 200 on /api/public/v1/quote |
| A7 | Low | `GET /api/workshop` returns orders with customer name and city to every logged-in role, viewers and workshop included (by design for the workshop, worth confirming for viewers). | shop.py:1841-1867 via desk.py:1253 | viewer: 200 |
| A8 | Info | 77 GET routes rely on "logged in" alone (no handler check); none of them returns money except through the routes listed above. Changes without any handler check (they rely on the front door's edit): `POST /api/models`, `/api/batch`, `/run`, `/seams`, `/kind`, `/ai-apply`, `/info`, `/parameters`, `/api/jobs/{id}/rerun`. That is consistent today but fragile: a route moved under an open prefix would lose its check silently. | main.py | |
| A9 | Info | The Origin check (security.py:222-224) only fires when an Origin header is present; requests without one rely on the SameSite=Strict cookie. Same pattern in `b2b_gate` (b2b.py:861). | | |

The probe script and its full output are not committed (scratch); the table above is its result.

## 5. Import cycles

A module graph built with `ast` over `coverapi` and `coverengine` (edges at module level vs.
imports inside a function or under `TYPE_CHECKING`), strongly connected components per graph, plus
a fresh `python -c "import X"` for each suspected module (all 21 import cleanly):

**There is no module-level import cycle in either package.** Every cycle Codex suspected exists
only through deferred imports (inside functions), which Python resolves at call time:

| Group | Modules in the cycle (deferred edges counted) | Module-level edges inside it |
|---|---|---|
| commerce | agent_api, agent_pages, b2b, cover_commerce, prices, prices_import, shop, shop_suggest | only `prices -> cover_commerce` (prices.py:32); all others deferred, e.g. `prices -> shop` (prices.py:87), `b2b -> shop/prices` (b2b.py:776-778), `agent_api -> shop/prices/b2b/shop_suggest` (agent_api.py:536, 575, 576, 1543), `cover_commerce -> shop/prices` (cover_commerce.py:208-210), `shop -> prices/agent_api` (shop.py:861, 2227) |
| desk/links | desk, link_score, links, mailer, match_list, products_sheet, security | none |
| engine | ai, arrange, catalogue, category, hull.balloons, hull.box, hull.build, hull.hand, hull.outline, seams.build | `ai -> catalogue` (ai.py:23), `seams.build -> hull.build` (seams/build.py:24); back edges deferred: `hull.box -> ai` (hull/box.py:311), `hull.balloons -> ai` (hull/balloons.py:191), `ai -> seams.build` (ai.py:343), `hull.outline -> seams.facets` (hull/outline.py:684) |
| smaller | learned/params/params.registry; drawn/swept; drape/drape_gpu/drape_style3d; audit/cli/drawing_route; testshapes/testshapes.assembly | none |

`dealer_embed` and `webshop` reach the commerce group but are not in a cycle. About 300 indented
`from coverapi|coverengine ...` import lines in coverapi and 200 in coverengine are deferred
imports; many exist to avoid these cycles or to keep start-up light.

## 6. SQLite

Everything lives in one file, `<data>/app.db`. There is no schema version (`PRAGMA user_version`
is unused) and no migration folder: each module runs `CREATE TABLE IF NOT EXISTS` at start-up (some
on every connection) and upgrades additively with `PRAGMA table_info` + `ALTER TABLE ADD COLUMN`.

| Module | Tables (indexes) |
|---|---|
| auth.py:51-120 | users, sessions, invites, audit, challenges, trusted, settings, address_failures, login_failures, code_sends |
| b2b.py:85-160, :302-308 | b2b_companies, b2b_users, b2b_sessions, b2b_tokens, b2b_failures, b2b_login_failures, b2b_orders, b2b_dispatch (index b2b_checkout_key) |
| shop.py:558-615 | orders, match_requests, fit_feedback (index orders_idempotency) |
| dealer_embed.py:85-131 | dealer_sites, dealer_usage, dealer_checkouts, dealer_orders (index dealer_orders_once) |
| agent_api.py:62-90 | agent_keys, agent_usage, agent_links |
| questions.py:69-115 | questions, question_answers, question_log (index question_answers_q) |
| links.py:53-90 | model_links, model_link_log (indexes model_links_status, model_links_model, model_link_log_link) |
| mailer.py:53-70 | mail_outbox, mail_log (index mail_outbox_due) |
| prices.py:35 | price_sets |
| webshop.py:41 | requests |

37 tables. Upgrade paths (all additive, all idempotent):

| Where | Upgrade |
|---|---|
| shop.py:873-880 | `orders` + feedback_token, feedback_sent, idempotency_key, released, released_by; then the partial unique index orders_idempotency |
| b2b.py:295-300 | `b2b_companies` + vies; `b2b_orders` + idempotency_key; then index b2b_checkout_key and table b2b_dispatch |
| dealer_embed.py:479-482 | `dealer_orders` + idempotency_key, before the schema script (whose unique index needs the column) |
| mailer.py:101-102 | `mail_outbox` + claim, checked on **every** connection (`_db`, mailer.py:97) |

Notes: `mailer._db`, `questions.connect` (questions.py:148) and `links.connect` (links.py:97) run
the whole `executescript(SCHEMA)` on every connection; `prices.published` runs `ensure_table` on
every read. Many call sites use `with sqlite3.connect(...) as db:`, which commits but does not
close the connection (CPython closes it when the object is collected). Scripts that read app.db do
so read-only (`mode=ro`: link_proposals.py:164, quotes_clean.py:32, gate_migrate.py:65).

## Appendix A: every route

Columns: path, method, handler (file:line), function, what the front door requires, whether the
workshop login passes the front door, checks found in the handler body (`edit`/`admin`/`view` =
`require(...)` or `user.may(...)`; `approver`, `is_owner`, `current_user`; `_allowed`, `_secret`,
`_origin`, `_limits` = the module's own gate helpers).

```
/api/admin/agent-api | GET | apps/api/coverapi/agent_api.py:1644 | agent_admin | login(any) | no | _admin,admin
/api/admin/agent-api/keys | POST | apps/api/coverapi/agent_api.py:1671 | agent_new_key | admin | no | _key,admin
/api/admin/agent-api/keys/{kid}/revoke | POST | apps/api/coverapi/agent_api.py:1698 | agent_revoke | admin | no | admin,_admin
/api/admin/alert-email | PUT | apps/api/coverapi/security.py:574 | alert_email | admin | no | admin
/api/admin/audit | GET | apps/api/coverapi/security.py:492 | audit | login(any) | no | admin
/api/admin/b2b/companies | GET | apps/api/coverapi/b2b.py:1391 | admin_companies | login(any) | no | admin
/api/admin/b2b/companies | POST | apps/api/coverapi/b2b.py:1400 | admin_add_company | admin | no | admin
/api/admin/b2b/companies/{cid} | PUT | apps/api/coverapi/b2b.py:1424 | admin_change_company | admin | no | admin
/api/admin/b2b/companies/{cid}/approve | POST | apps/api/coverapi/b2b.py:1453 | admin_approve | admin | no | admin
/api/admin/b2b/companies/{cid}/users | POST | apps/api/coverapi/b2b.py:1468 | admin_add_user | admin | no | admin
/api/admin/b2b/companies/{cid}/vies | POST | apps/api/coverapi/b2b.py:1444 | admin_check_vies | admin | no | admin
/api/admin/b2b/orders | GET | apps/api/coverapi/b2b.py:1492 | admin_orders | login(any) | no | admin
/api/admin/b2b/settings | PUT | apps/api/coverapi/b2b.py:1497 | admin_settings | admin | no | admin
/api/admin/b2b/users/{uid} | PUT | apps/api/coverapi/b2b.py:1483 | admin_change_user | admin | no | admin
/api/admin/b2b/users/{uid}/invite | POST | apps/api/coverapi/b2b.py:1477 | admin_reinvite | admin | no | admin
/api/admin/cms | GET | apps/api/coverapi/shop.py:998 | cms_state | login(any) | no | edit
/api/admin/cms/command | POST | apps/api/coverapi/shop.py:1008 | cms_command | edit | no | edit
/api/admin/cms/discard | POST | apps/api/coverapi/shop.py:1036 | cms_discard | edit | no | edit
/api/admin/cms/publish | POST | apps/api/coverapi/shop.py:1018 | cms_publish | edit | no | admin
/api/admin/cms/restore/{stamp} | POST | apps/api/coverapi/shop.py:1042 | cms_restore | edit | no | admin
/api/admin/cms/translate | POST | apps/api/coverapi/shop.py:1025 | cms_translate | edit | no | edit
/api/admin/embeds | GET | apps/api/coverapi/dealer_embed.py:1910 | admin_list | login(any) | no | admin
/api/admin/embeds | POST | apps/api/coverapi/dealer_embed.py:1915 | admin_add | admin | no | admin
/api/admin/embeds/{sid} | PUT | apps/api/coverapi/dealer_embed.py:1923 | admin_change | admin | no | admin,_origin
/api/admin/embeds/{sid}/example | GET | apps/api/coverapi/dealer_embed.py:1963 | admin_example | login(any) | no | admin
/api/admin/embeds/{sid}/secret | POST | apps/api/coverapi/dealer_embed.py:1954 | admin_secret | admin | no | _secret,admin
/api/admin/feedback | GET | apps/api/coverapi/shop.py:1700 | feedback | login(any) | no | edit
/api/admin/feedback/photo/{name} | GET | apps/api/coverapi/shop.py:1711 | feedback_photo | login(any) | no | edit
/api/admin/learning | GET | apps/api/coverapi/shop.py:1548 | learning | login(any) | no | edit
/api/admin/mail | GET | apps/api/coverapi/security.py:497 | mail_settings | login(any) | no | admin
/api/admin/mail | PUT | apps/api/coverapi/security.py:504 | save_mail | admin | no | admin
/api/admin/mail/outbox | GET | apps/api/coverapi/mailer.py:392 | mail_outbox | login(any) | no | admin
/api/admin/mail/outbox/{outbox_id}/retry | POST | apps/api/coverapi/mailer.py:397 | mail_retry | admin | no | admin
/api/admin/mail/test | POST | apps/api/coverapi/security.py:514 | test_mail | admin | no | admin
/api/admin/matches | GET | apps/api/coverapi/shop.py:1500 | matches | login(any) | no | edit
/api/admin/matches/{mid} | PUT | apps/api/coverapi/shop.py:1511 | answer_match | edit | no | edit
/api/admin/orders | GET | apps/api/coverapi/shop.py:1872 | orders | login(any) | no | edit
/api/admin/orders/{oid} | PUT | apps/api/coverapi/shop.py:1882 | change_order | admin | no | edit
/api/admin/orders/{oid}/produce | POST | apps/api/coverapi/shop.py:1910 | order_produce | admin | no | edit
/api/admin/problems | GET | apps/api/coverapi/security.py:567 | problems | login(any) | no | admin
/api/admin/public-url | PUT | apps/api/coverapi/security.py:530 | public_url | admin | no | admin
/api/admin/requests | GET | apps/api/coverapi/webshop.py:231 | requests_list | login(any) | no | admin
/api/admin/sessions | GET | apps/api/coverapi/security.py:487 | sessions | login(any) | no | admin
/api/admin/shop/link-key | POST | apps/api/coverapi/shop.py:958 | new_link_key | admin | no | _key,admin
/api/admin/shop/photo-test | POST | apps/api/coverapi/shop_suggest.py:1188 | photo_test | admin | no | admin
/api/admin/shop/settings | GET | apps/api/coverapi/shop.py:970 | get_settings | login(any) | no | admin
/api/admin/shop/settings | PUT | apps/api/coverapi/shop.py:982 | put_settings | admin | no | admin
/api/admin/system | GET | apps/api/coverapi/security.py:539 | system | login(any) | no | admin
/api/admin/two-factor | PUT | apps/api/coverapi/security.py:523 | two_factor | admin | no | admin
/api/admin/users | GET | apps/api/coverapi/security.py:410 | users | login(any) | no | admin
/api/admin/users | POST | apps/api/coverapi/security.py:419 | add_user | admin | no | admin
/api/admin/users/invite-all | POST | apps/api/coverapi/security.py:453 | invite_all | admin | no | admin
/api/admin/users/{user_id} | PUT | apps/api/coverapi/security.py:431 | change_user | admin | no | admin
/api/admin/users/{user_id}/invite | POST | apps/api/coverapi/security.py:442 | reinvite | admin | no | admin
/api/admin/webshop | GET | apps/api/coverapi/webshop.py:258 | webshop_settings | login(any) | no | admin
/api/admin/webshop | PUT | apps/api/coverapi/webshop.py:272 | change_webshop | admin | no | admin
/api/admin/webshop/keys | POST | apps/api/coverapi/webshop.py:246 | new_key | admin | no | _key,admin
/api/arrangements | GET | apps/api/coverapi/arrangements.py:100 | list_arrangements | login(any) | no | view
/api/arrangements | POST | apps/api/coverapi/arrangements.py:190 | build | edit | no | edit
/api/arrangements/footprints | POST | apps/api/coverapi/arrangements.py:147 | footprints | edit | no | view
/api/arrangements/outline/{model_id} | GET | apps/api/coverapi/arrangements.py:121 | outline | login(any) | no | view
/api/arrangements/settings | GET | apps/api/coverapi/arrangements.py:114 | settings | login(any) | no | view
/api/arrangements/snap | POST | apps/api/coverapi/arrangements.py:131 | snap | edit | no | view
/api/arrangements/{model_id} | GET | apps/api/coverapi/arrangements.py:160 | one | login(any) | no | view
/api/arrangements/{model_id}/send | POST | apps/api/coverapi/arrangements.py:171 | send | edit | no | edit
/api/auth/invite/{token} | GET | apps/api/coverapi/security.py:384 | invite_info | open prefix (own gate) | yes(open) | 
/api/auth/invite/{token} | POST | apps/api/coverapi/security.py:392 | set_password | open prefix (own gate) | yes(open) | 
/api/auth/login | POST | apps/api/coverapi/security.py:277 | login | open prefix (own gate) | yes(open) | _session
/api/auth/logout | POST | apps/api/coverapi/security.py:353 | logout | login | yes | 
/api/auth/me | GET | apps/api/coverapi/security.py:359 | me | login(any) | yes | current_user,approver
/api/auth/password | POST | apps/api/coverapi/security.py:372 | change_password | login | yes | current_user
/api/auth/verify | POST | apps/api/coverapi/security.py:325 | verify | open prefix (own gate) | yes(open) | 
/api/b2b/addresses | PUT | apps/api/coverapi/b2b.py:1126 | put_addresses | open prefix (own gate) | yes(open) | 
/api/b2b/catalogue | GET | apps/api/coverapi/b2b.py:1019 | catalogue | open prefix (own gate) | yes(open) | 
/api/b2b/catalogue/{model_id}.jpg | GET | apps/api/coverapi/b2b.py:1037 | catalogue_photo | open prefix (own gate) | yes(open) | 
/api/b2b/login | POST | apps/api/coverapi/b2b.py:908 | login | open prefix (own gate) | yes(open) | 
/api/b2b/logout | POST | apps/api/coverapi/b2b.py:933 | logout | open prefix (own gate) | yes(open) | 
/api/b2b/me | GET | apps/api/coverapi/b2b.py:939 | me | open prefix (own gate) | yes(open) | 
/api/b2b/order | POST | apps/api/coverapi/b2b.py:1316 | order | open prefix (own gate) | yes(open) | 
/api/b2b/orders | GET | apps/api/coverapi/b2b.py:1322 | my_orders | open prefix (own gate) | yes(open) | 
/api/b2b/orders/{bid}/reorder | POST | apps/api/coverapi/b2b.py:1333 | reorder | open prefix (own gate) | yes(open) | 
/api/b2b/password | POST | apps/api/coverapi/b2b.py:986 | change_password | open prefix (own gate) | yes(open) | 
/api/b2b/password/forgot | POST | apps/api/coverapi/b2b.py:944 | forgot | open prefix (own gate) | yes(open) | 
/api/b2b/quote | POST | apps/api/coverapi/b2b.py:1100 | b2b_quote | open prefix (own gate) | yes(open) | 
/api/b2b/request | POST | apps/api/coverapi/b2b.py:993 | request_account | open prefix (own gate) | yes(open) | 
/api/b2b/scene/{qid}.glb | GET | apps/api/coverapi/b2b.py:1107 | scene | open prefix (own gate) | yes(open) | 
/api/b2b/token/{token} | GET | apps/api/coverapi/b2b.py:960 | token_info | open prefix (own gate) | yes(open) | 
/api/b2b/token/{token} | POST | apps/api/coverapi/b2b.py:970 | token_password | open prefix (own gate) | yes(open) | 
/api/b2b/v2/ | GET | apps/api/coverapi/agent_api.py:1055 | index | open prefix (own gate) | yes(open) | 
/api/b2b/v2/covers | GET | apps/api/coverapi/agent_api.py:1421 | covers | open prefix (own gate) | yes(open) | 
/api/b2b/v2/covers/{code} | GET | apps/api/coverapi/agent_api.py:1444 | cover | open prefix (own gate) | yes(open) | 
/api/b2b/v2/covers/{code}/picture.jpg | GET | apps/api/coverapi/agent_api.py:1487 | cover_picture | open prefix (own gate) | yes(open) | 
/api/b2b/v2/covers/{code}/preview.glb | GET | apps/api/coverapi/agent_api.py:1478 | cover_glb | open prefix (own gate) | yes(open) | 
/api/b2b/v2/docs | GET | apps/api/coverapi/agent_pages.py:298 | docs | open prefix (own gate) | yes(open) | 
/api/b2b/v2/go/{token} | GET | apps/api/coverapi/agent_api.py:1396 | go | open prefix (own gate) | yes(open) | 
/api/b2b/v2/kinds | GET | apps/api/coverapi/agent_api.py:1067 | kinds | open prefix (own gate) | yes(open) | 
/api/b2b/v2/match | POST | apps/api/coverapi/agent_api.py:1121 | match | open prefix (own gate) | yes(open) | 
/api/b2b/v2/openapi.json | GET | .venv/lib/python3.12/site-packages/fastapi/applications.py:1108 | openapi | open prefix (own gate) | yes(open) | 
/api/b2b/v2/order-link | POST | apps/api/coverapi/agent_api.py:1318 | order_link | open prefix (own gate) | yes(open) | 
/api/b2b/v2/preview.glb | GET | apps/api/coverapi/agent_api.py:1499 | preview | open prefix (own gate) | yes(open) | 
/api/b2b/v2/quote | POST | apps/api/coverapi/agent_api.py:1266 | quote | open prefix (own gate) | yes(open) | 
/api/b2b/v2/suggest | POST | apps/api/coverapi/agent_api.py:1524 | suggest | open prefix (own gate) | yes(open) | 
/api/batch | POST | apps/api/coverapi/main.py:487 | batch | edit | no | 
/api/categories | GET | apps/api/coverapi/main.py:442 | categories | login(any) | no | 
/api/desk | GET | apps/api/coverapi/desk.py:1220 | queue | login(any) | yes | current_user,edit,approver
/api/desk-products | GET | apps/api/coverapi/products_sheet.py:687 | last_products | login(any) | no | current_user
/api/desk-products | POST | apps/api/coverapi/products_sheet.py:660 | upload_products | edit | no | 
/api/desk-rules | GET | apps/api/coverapi/desk.py:1397 | rules_view | login(any) | no | current_user
/api/desk-rules | POST | apps/api/coverapi/desk.py:1424 | accept_rule | edit | no | current_user,approver
/api/desk/{model_id} | GET | apps/api/coverapi/desk.py:1275 | card | login(any) | yes | current_user,_allowed
/api/desk/{model_id} | POST | apps/api/coverapi/desk.py:1469 | act | edit | yes | current_user
/api/desk/{model_id}/correct | GET | apps/api/coverapi/desk.py:1349 | correct_view | login(any) | yes | current_user
/api/desk/{model_id}/correct | POST | apps/api/coverapi/desk.py:1387 | correct_action | edit | no | current_user,approver
/api/desk/{model_id}/page/{page} | GET | apps/api/coverapi/desk.py:1313 | page | login(any) | yes | current_user
/api/desk/{model_id}/pictures | POST | apps/api/coverapi/desk.py:1329 | pictures_upload | edit | yes | current_user
/api/embed/v1/verify/{qid} | GET | apps/api/coverapi/dealer_embed.py:1327 | verify | open prefix (own gate) | yes(open) | _secret
/api/embed/v1/{key}/checkout | POST | apps/api/coverapi/dealer_embed.py:995 | checkout | open prefix (own gate) | yes(open) | _limits
/api/embed/v1/{key}/config | GET | apps/api/coverapi/dealer_embed.py:836 | config | open prefix (own gate) | yes(open) | 
/api/embed/v1/{key}/event | POST | apps/api/coverapi/dealer_embed.py:1026 | event | open prefix (own gate) | yes(open) | 
/api/embed/v1/{key}/order | POST | apps/api/coverapi/dealer_embed.py:1034 | dealer_order | open prefix (own gate) | yes(open) | _limits
/api/embed/v1/{key}/quote | POST | apps/api/coverapi/dealer_embed.py:886 | quote | open prefix (own gate) | yes(open) | 
/api/embed/v1/{key}/scene/{qid}.glb | GET | apps/api/coverapi/dealer_embed.py:978 | scene | open prefix (own gate) | yes(open) | 
/api/embed/v1/{key}/{rest:path} | OPTIONS | apps/api/coverapi/dealer_embed.py:820 | preflight | open prefix (own gate) | yes(open) | _allowed
/api/families | GET | apps/api/coverapi/main.py:438 | families | login(any) | no | 
/api/health | GET | apps/api/coverapi/main.py:186 | health | open prefix (own gate) | yes(open) | 
/api/jobs/{job_id} | GET | apps/api/coverapi/main.py:560 | job | login(any) | yes | 
/api/jobs/{job_id}/rerun | POST | apps/api/coverapi/main.py:567 | job_rerun | edit | no | 
/api/links | GET | apps/api/coverapi/links.py:601 | list_links | login(any) | no | current_user,edit
/api/links-search | GET | apps/api/coverapi/links.py:758 | search | login(any) | no | 
/api/links/bulk-confirm | POST | apps/api/coverapi/links.py:726 | bulk | edit | no | edit
/api/links/choose | POST | apps/api/coverapi/links.py:690 | choose_one | edit | no | edit
/api/links/of/{model_id} | GET | apps/api/coverapi/links.py:667 | of_model | login(any) | no | 
/api/links/{link_id} | GET | apps/api/coverapi/links.py:673 | one | login(any) | no | 
/api/links/{link_id}/decide | POST | apps/api/coverapi/links.py:679 | decide_one | edit | no | edit
/api/models | GET | apps/api/coverapi/main.py:191 | models | login(any) | yes | 
/api/models | POST | apps/api/coverapi/main.py:195 | upload | edit | no | 
/api/models/drawing | POST | apps/api/coverapi/drawing_upload.py:66 | upload_drawing | edit | no | edit
/api/models/{model_id} | GET | apps/api/coverapi/main.py:222 | model | login(any) | yes | _allowed
/api/models/{model_id}/ai-apply | POST | apps/api/coverapi/main.py:354 | ai_apply | edit | no | 
/api/models/{model_id}/approval | GET | apps/api/coverapi/main.py:503 | approval_state | login(any) | no | 
/api/models/{model_id}/approval-request | POST | apps/api/coverapi/main.py:517 | ask_approval | edit | no | edit,approver
/api/models/{model_id}/approve | DELETE | apps/api/coverapi/main.py:510 | retired_approval | edit | no | 
/api/models/{model_id}/approve | POST | apps/api/coverapi/main.py:510 | retired_approval | edit | no | 
/api/models/{model_id}/approved/{name} | GET | apps/api/coverapi/main.py:550 | approved_file | login(any) | yes | 
/api/models/{model_id}/checkpoints | GET | apps/api/coverapi/measure.py:51 | checkpoints | login(any) | yes | 
/api/models/{model_id}/compare | GET | apps/api/coverapi/main.py:463 | compare_revisions | login(any) | no | 
/api/models/{model_id}/cutview | GET | apps/api/coverapi/cutview.py:194 | cutview_meta | login(any) | yes | 
/api/models/{model_id}/cutview.svg | GET | apps/api/coverapi/cutview.py:199 | cutview_svg | login(any) | yes | 
/api/models/{model_id}/cutview/diff | GET | apps/api/coverapi/cutview.py:214 | cutview_diff | login(any) | yes | 
/api/models/{model_id}/drawing | GET | apps/api/coverapi/drawing_upload.py:124 | drawing_read | login(any) | no | 
/api/models/{model_id}/drawing | POST | apps/api/coverapi/drawing_upload.py:84 | rebuild_drawing | edit | no | edit
/api/models/{model_id}/drawing/ai | POST | apps/api/coverapi/drawing_upload.py:103 | ai_read_drawing | edit | no | edit
/api/models/{model_id}/files/{name:path} | GET | apps/api/coverapi/main.py:246 | file | login(any) | yes | _allowed
/api/models/{model_id}/info | PUT | apps/api/coverapi/main.py:449 | model_info | edit | no | 
/api/models/{model_id}/kind | POST | apps/api/coverapi/main.py:341 | set_kind | edit | no | 
/api/models/{model_id}/measure.json | GET | apps/api/coverapi/measure.py:29 | snaps | login(any) | yes | 
/api/models/{model_id}/measure/geodesic | POST | apps/api/coverapi/measure.py:44 | along | edit | yes | 
/api/models/{model_id}/parameters | GET | apps/api/coverapi/main.py:294 | model_parameters | login(any) | no | 
/api/models/{model_id}/parameters | PUT | apps/api/coverapi/main.py:299 | save_parameters | edit | no | 
/api/models/{model_id}/plan | GET | apps/api/coverapi/main.py:319 | plan_view | login(any) | no | 
/api/models/{model_id}/reference | GET | apps/api/coverapi/own_reference.py:140 | get_reference | login(any) | no | 
/api/models/{model_id}/reference | POST | apps/api/coverapi/own_reference.py:144 | put_reference | edit | no | edit
/api/models/{model_id}/reference/compare.glb | GET | apps/api/coverapi/own_reference.py:182 | compare_view | login(any) | no | 
/api/models/{model_id}/reference/lessons/{index} | POST | apps/api/coverapi/own_reference.py:196 | accept_lesson | edit | no | edit
/api/models/{model_id}/reference/{kind} | GET | apps/api/coverapi/own_reference.py:189 | reference_file | login(any) | no | 
/api/models/{model_id}/revisions/{number}/{name} | GET | apps/api/coverapi/main.py:473 | revision | login(any) | yes | 
/api/models/{model_id}/run | POST | apps/api/coverapi/main.py:307 | run | edit | no | 
/api/models/{model_id}/seams | PUT | apps/api/coverapi/main.py:327 | seams | edit | no | 
/api/models/{model_id}/sizes | GET | apps/api/coverapi/main.py:432 | sizes | login(any) | yes | 
/api/models/{model_id}/unfold.bin | GET | apps/api/coverapi/unfold.py:34 | unfold_bin | login(any) | no | 
/api/models/{model_id}/unfold.json | GET | apps/api/coverapi/unfold.py:30 | unfold_meta | login(any) | no | 
/api/parameters | GET | apps/api/coverapi/main.py:290 | parameters | login(any) | no | 
/api/prices | GET | apps/api/coverapi/prices.py:456 | get_prices | login(any) | no | edit,admin
/api/prices/check | POST | apps/api/coverapi/prices.py:789 | check | edit | no | edit
/api/prices/costing | GET | apps/api/coverapi/prices.py:819 | get_costing | login(any) | no | edit
/api/prices/costing.csv | GET | apps/api/coverapi/prices.py:824 | get_costing_csv | login(any) | no | edit
/api/prices/costing.pdf | GET | apps/api/coverapi/prices.py:834 | get_costing_pdf | login(any) | no | edit
/api/prices/cover/{model_id} | GET | apps/api/coverapi/cover_commerce.py:212 | cover_prices | login(any) | no | edit,admin
/api/prices/draft | DELETE | apps/api/coverapi/prices.py:590 | discard_draft | edit | no | admin
/api/prices/draft | PUT | apps/api/coverapi/prices.py:493 | put_draft | edit | no | admin
/api/prices/draft/fabric | PUT | apps/api/coverapi/prices.py:554 | put_fabric | edit | no | admin
/api/prices/draft/fixed | PUT | apps/api/coverapi/prices.py:511 | put_fixed | edit | no | admin
/api/prices/import | POST | apps/api/coverapi/prices.py:928 | import_look | edit | no | admin
/api/prices/import/apply | POST | apps/api/coverapi/prices.py:959 | import_apply | edit | no | admin
/api/prices/list | GET | apps/api/coverapi/prices.py:685 | price_list | login(any) | no | edit
/api/prices/odoo | GET | apps/api/coverapi/prices.py:844 | odoo_preview | login(any) | no | admin
/api/prices/preview | POST | apps/api/coverapi/prices.py:600 | preview | edit | no | edit
/api/prices/products | GET | apps/api/coverapi/prices.py:720 | products | login(any) | no | edit
/api/prices/publish | POST | apps/api/coverapi/prices.py:621 | publish | edit | no | admin
/api/prices/rollback/{version} | POST | apps/api/coverapi/prices.py:666 | rollback | edit | no | admin
/api/prices/versions | GET | apps/api/coverapi/prices.py:657 | versions | login(any) | no | edit
/api/public/v1/options | GET | apps/api/coverapi/webshop.py:138 | options | open prefix (own gate) | yes(open) | 
/api/public/v1/preview/{qid}.glb | GET | apps/api/coverapi/webshop.py:175 | preview | open prefix (own gate) | yes(open) | 
/api/public/v1/quote | POST | apps/api/coverapi/webshop.py:145 | make_quote | open prefix (own gate) | yes(open) | 
/api/public/v1/request | POST | apps/api/coverapi/webshop.py:185 | customer_request | open prefix (own gate) | yes(open) | 
/api/questions | GET | apps/api/coverapi/questions.py:709 | questions_list | login(any) | yes | current_user,is_owner
/api/questions | POST | apps/api/coverapi/questions.py:775 | questions_add | view | no | current_user,is_owner,admin
/api/questions/answers | GET | apps/api/coverapi/questions.py:744 | questions_answers | login(any) | no | current_user,is_owner,admin
/api/questions/count | GET | apps/api/coverapi/questions.py:728 | questions_count | login(any) | yes | current_user
/api/questions/{qid} | GET | apps/api/coverapi/questions.py:753 | questions_one | login(any) | yes | current_user
/api/questions/{qid}/answer | POST | apps/api/coverapi/questions.py:805 | questions_answer | view | yes | current_user
/api/questions/{qid}/done | POST | apps/api/coverapi/questions.py:830 | questions_done | view | no | 
/api/questions/{qid}/final | POST | apps/api/coverapi/questions.py:824 | questions_final | view | no | 
/api/questions/{qid}/pictures | POST | apps/api/coverapi/questions.py:786 | questions_pictures | view | yes | current_user
/api/questions/{qid}/pictures/{name} | GET | apps/api/coverapi/questions.py:763 | questions_picture | login(any) | yes | current_user
/api/questions/{qid}/reopen | POST | apps/api/coverapi/questions.py:836 | questions_reopen | view | no | 
/api/references | GET | apps/api/coverapi/main.py:417 | references | login(any) | no | 
/api/references | POST | apps/api/coverapi/main.py:365 | upload_references | edit | no | current_user
/api/shop/demo.glb | GET | apps/api/coverapi/shop.py:2153 | demo_scene | open prefix (own gate) | yes(open) | 
/api/shop/fit/{token} | GET | apps/api/coverapi/shop.py:1666 | fit_get | open prefix (own gate) | yes(open) | 
/api/shop/fit/{token} | POST | apps/api/coverapi/shop.py:1673 | fit_post | open prefix (own gate) | yes(open) | 
/api/shop/fit/{token}/photo | POST | apps/api/coverapi/shop.py:1685 | fit_photo | open prefix (own gate) | yes(open) | 
/api/shop/info | GET | apps/api/coverapi/shop.py:1082 | shop_info | open prefix (own gate) | yes(open) | 
/api/shop/match | POST | apps/api/coverapi/shop.py:1424 | shop_match | open prefix (own gate) | yes(open) | 
/api/shop/match/{token} | GET | apps/api/coverapi/shop.py:1481 | shop_match_answer | open prefix (own gate) | yes(open) | 
/api/shop/mollie | POST | apps/api/coverapi/shop.py:1378 | mollie_webhook | open prefix (own gate) | yes(open) | 
/api/shop/order | POST | apps/api/coverapi/shop.py:1308 | shop_order | open prefix (own gate) | yes(open) | 
/api/shop/order/{token} | GET | apps/api/coverapi/shop.py:1363 | shop_order_status | open prefix (own gate) | yes(open) | 
/api/shop/order/{token}/source | POST | apps/api/coverapi/shop_suggest.py:1238 | order_source | open prefix (own gate) | yes(open) | 
/api/shop/quote | POST | apps/api/coverapi/shop.py:1164 | shop_quote | open prefix (own gate) | yes(open) | 
/api/shop/scene/{qid}.glb | GET | apps/api/coverapi/shop.py:1170 | shop_scene | open prefix (own gate) | yes(open) | 
/api/shop/story/{model}-furniture.glb | GET | apps/api/coverapi/shop.py:1614 | story_furniture | open prefix (own gate) | yes(open) | 
/api/shop/story/{model}.bin | GET | apps/api/coverapi/shop.py:1609 | story_bin | open prefix (own gate) | yes(open) | 
/api/shop/story/{model}.json | GET | apps/api/coverapi/shop.py:1604 | story_meta | open prefix (own gate) | yes(open) | 
/api/shop/suggest | POST | apps/api/coverapi/shop_suggest.py:1144 | suggest | open prefix (own gate) | yes(open) | 
/api/v2/ | GET | apps/api/coverapi/agent_api.py:1055 | index | open prefix (own gate) | yes(open) | 
/api/v2/covers | GET | apps/api/coverapi/agent_api.py:1421 | covers | open prefix (own gate) | yes(open) | 
/api/v2/covers/{code} | GET | apps/api/coverapi/agent_api.py:1444 | cover | open prefix (own gate) | yes(open) | 
/api/v2/covers/{code}/picture.jpg | GET | apps/api/coverapi/agent_api.py:1487 | cover_picture | open prefix (own gate) | yes(open) | 
/api/v2/covers/{code}/preview.glb | GET | apps/api/coverapi/agent_api.py:1478 | cover_glb | open prefix (own gate) | yes(open) | 
/api/v2/docs | GET | apps/api/coverapi/agent_pages.py:298 | docs | open prefix (own gate) | yes(open) | 
/api/v2/go/{token} | GET | apps/api/coverapi/agent_api.py:1396 | go | open prefix (own gate) | yes(open) | 
/api/v2/kinds | GET | apps/api/coverapi/agent_api.py:1067 | kinds | open prefix (own gate) | yes(open) | 
/api/v2/match | POST | apps/api/coverapi/agent_api.py:1121 | match | open prefix (own gate) | yes(open) | 
/api/v2/openapi.json | GET | .venv/lib/python3.12/site-packages/fastapi/applications.py:1108 | openapi | open prefix (own gate) | yes(open) | 
/api/v2/order-link | POST | apps/api/coverapi/agent_api.py:1318 | order_link | open prefix (own gate) | yes(open) | 
/api/v2/preview.glb | GET | apps/api/coverapi/agent_api.py:1499 | preview | open prefix (own gate) | yes(open) | 
/api/v2/quote | POST | apps/api/coverapi/agent_api.py:1266 | quote | open prefix (own gate) | yes(open) | 
/api/v2/suggest | POST | apps/api/coverapi/agent_api.py:1524 | suggest | open prefix (own gate) | yes(open) | 
/api/workshop | GET | apps/api/coverapi/desk.py:1253 | workshop_list | login(any) | yes | current_user,_allowed,edit
/embed/v1/checkout/{token} | GET | apps/api/coverapi/dealer_embed.py:1533 | checkout_page | no login (page) | - | 
/embed/v1/checkout/{token} | POST | apps/api/coverapi/dealer_embed.py:1554 | checkout_post | no login (page) | - | _origin
/embed/v1/confirm/{token} | GET | apps/api/coverapi/dealer_embed.py:1770 | confirm_page | no login (page) | - | 
/embed/v1/confirm/{token} | POST | apps/api/coverapi/dealer_embed.py:1784 | confirm_post | no login (page) | - | _origin
/embed/v1/frame | GET | apps/api/coverapi/dealer_embed.py:1436 | frame | no login (page) | - | 
/embed/v1/order/{token} | GET | apps/api/coverapi/dealer_embed.py:1689 | order_status | no login (page) | - | _origin
/llms-full.txt | GET | apps/api/coverapi/agent_pages.py:237 | llms_full | no login (page) | - | 
/llms.txt | GET | apps/api/coverapi/shop.py:2207 | llms | no login (page) | - | 
/mcp | WS | ?:0 | McpEndpoint | no login (page) | - | 
/media/{name} | GET | apps/api/coverapi/shop.py:2141 | media_file | no login (page) | - | 
/robots.txt | GET | apps/api/coverapi/shop.py:2162 | robots | no login (page) | - | 
/shop | GET | apps/api/coverapi/shop.py:2116 | shop_home | no login (page) | - | 
/shop/ | GET | apps/api/coverapi/shop.py:2116 | shop_home | no login (page) | - | 
/shop/b2b | GET | apps/api/coverapi/b2b.py:1527 | b2b_home | no login (page) | - | 
/shop/b2b/ | GET | apps/api/coverapi/b2b.py:1527 | b2b_home | no login (page) | - | 
/shop/b2b/{rest:path} | GET | apps/api/coverapi/b2b.py:1532 | b2b_page | no login (page) | - | 
/shop/covers | GET | apps/api/coverapi/agent_pages.py:160 | covers_page | no login (page) | - | 
/shop/covers/{code} | GET | apps/api/coverapi/agent_pages.py:185 | cover_page | no login (page) | - | 
/shop/measure | GET | apps/api/coverapi/agent_pages.py:89 | measure | no login (page) | - | 
/shop/measure/{kind} | GET | apps/api/coverapi/agent_pages.py:118 | measure_kind | no login (page) | - | 
/shop/{page:path} | GET | apps/api/coverapi/shop.py:2121 | shop_page | no login (page) | - | 
/sitemap.xml | GET | apps/api/coverapi/shop.py:2183 | sitemap | no login (page) | - |
/ (StaticFiles mount, apps/web/dist) | GET | apps/api/coverapi/main.py:584 | web | no login (page) | - |
```
