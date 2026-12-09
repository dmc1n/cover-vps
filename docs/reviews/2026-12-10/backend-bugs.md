# Backend review: correctness bugs and code health (10 Dec 2026)

Scope: `apps/api/coverapi` (shop, b2b, desk, prices, suggest, agent API v2/MCP, security),
`engine/coverengine` (costing, catalogue), `scripts/` (incl. `scripts/rounds`). Commit
`2517d5f`. Method: sentry-find-bugs + sentry-code-review checklists applied to the whole
backend (not a diff), targeted reading of the money, payment, file-write and async paths, and
small harnesses run in a throw-away worktree (removed afterwards). Nothing
in the repo, the live data or the running services was changed.

Excluded on purpose: everything in the security audit run-1 REPORT.md section 3 and
NEEDS-VALIDATION.md (stock-cover size fields, suggest fetch deadline, workshop prices, CMS
publish binding, deactivated B2B invite, photo decode on the loop, "not produced" un-reject, Desk
approval binding, finished.json outlines, own-reference rlimits, B2B reset host, bearer tokens
in logs, workshop remarks to the rounds agent).

## Summary

- The money maths is sound. A property check of `costing.round_price` (1.6 M random inputs,
  every rounding mode) and of `_price`'s net + VAT = gross split (600 k inputs, both VAT
  modes) found no counter-example. The IDR to EUR conversion has one fixed rate per set and is
  validated (> 0). Mollie amount checks compare whole cents. I found no rounding bug.
- The main real bug class is **blocking network I/O inside `async def` routes**: the Mollie
  webhook and the dealer-embed checkout call `urllib` (Mollie up to 20 s, Turnstile up to 5 s)
  on the event loop, which stalls every other request in `cover-web`. Verified: while a webhook
  waited 2 s on a fake Mollie, an unrelated `GET /robots.txt` took 1.73 s instead of ~0.
- **cover.json has one writer that skips the documented lock and atomic write**
  (`catalogue.set_info`, used by every Desk approve/reject and `PUT /api/models/{id}/info`). It
  can silently drop a concurrent parameter / open-sides / zip-group save. Shown with a harness.
- Smaller items: three admin PUTs return 500 on malformed JSON, Desk to catalogue status sync
  errors are swallowed with no log, no SQLite WAL or busy timeout on a shared `app.db`, the prices
  admin's async routes do per-cover disk and CPU work on the loop.
- Code health: three route-installing functions of 1,000 to 1,400 lines of closures, the quote
  record written in four near-copies, 68 `noqa: BLE001` broad excepts.
- Tests: 991 passed and 4 failed in the worktree, all 4 on the sandbox disk quota (see "Test run"). Blind spots: no test runs an
  async route under a real server with a slow upstream, no concurrent-writer test for
  cover.json, no malformed-JSON tests for the admin PUTs.

## Findings

### HIGH

#### H1. The Mollie webhook and the embed checkout block the event loop on network calls

- **Where:** `apps/api/coverapi/shop.py:1429-1462` (`async def mollie_webhook` calls
  `mollie("GET", ...)`, i.e. `urllib.request.urlopen(..., timeout=20)` at `shop.py:1240`);
  `apps/api/coverapi/dealer_embed.py:1554-1686` (`async def checkout_post` calls
  `turnstile_ok` at ~1618, which is `urlopen(timeout=5)` at `shop.py:62`, then
  `app.state.shop_finish_order`, which runs `_prepare_payment` → Mollie `POST /payments`
  (timeout 20) and may `time.sleep(0.25)` in a loop for up to `ORDER_WAIT_S = 25` s,
  `shop.py:1331-1334`). Both also run SQLite (`BEGIN IMMEDIATE`, timeout 10 s) on the loop.
- **Trigger:** any `POST /api/shop/mollie` with `id=tr_xxxx`. This is anonymous and allows
  60/min per IP, and each call makes us ask Mollie. Or any dealer-site checkout submit.
- **Expected:** one slow upstream delays only its own request.
- **Actual:** the whole single-process uvicorn (studio, shop, API, MCP) waits until Mollie or
  Cloudflare answers. With Mollie slow or down, that is up to 20 s per call, repeated by Mollie's
  own retries.
- **Evidence (verified):** harness `scratchpad/h/loop_block.py`: `create_app` under real
  uvicorn, `urllib.request.urlopen` patched to sleep 2 s. `GET /robots.txt` took 0.30 s idle and
  1.73 s while one webhook was in flight. Ruff's `ASYNC210` does not catch this, because the
  `urlopen` sits in a helper.
- **Side issue:** a webhook with an unknown `tr_` id makes Mollie return 404. `urlopen` raises
  `HTTPError` and the route answers 500. Mollie then retries, so we call Mollie again each time.
- **Fix:** make both routes plain `def` (FastAPI runs them in the threadpool, as `shop_order`
  already does), or wrap the sync parts in `await decode.off_loop(...)` (the helper exists in
  `decode.py:29`). For the webhook, also catch `urllib.error.HTTPError` and answer 200 to ids
  that are not ours. Add a regression test with a slow fake upstream and a concurrent probe
  request.
- **Effort:** S (about 1 h including the test).

### MEDIUM

#### M1. `catalogue.set_info` writes cover.json without `cover_lock` and not atomically: lost updates

- **Where:** `engine/coverengine/catalogue.py:94-103` (read, modify, then
  `path.write_text(...)`). Callers: `apps/api/coverapi/desk.py:1041-1046` (`_catalogue`, on every
  approve / reject / produced / to-the-Desk; it holds the Desk `_lock` but not `cover_lock`),
  `apps/api/coverapi/main.py:462-474` (`PUT /api/models/{id}/info`, no lock at all),
  `apps/api/coverapi/shop.py:1840` (order production). Also `shop.py:1832-1834` (order's
  `middle_cord`) and `references.py:189` write cover.json with bare `write_text`.
- **Contract broken:** `apps/api/coverapi/cover_file.py:1-15` says every read-modify-write of
  cover.json runs under `cover_lock(d)` with a temp file and `os.replace`, "two saves never lose
  each other's change".
- **Trigger:** an approver approves on the Desk while an editor saves parameters, open sides or
  zip-set groups on the same cover (`store.save_parameters`, `open_sides`, `arrangements`, all
  under `cover_lock`).
- **Expected:** both changes are kept.
- **Actual:** the later writer overwrites with its stale read. Harness
  `scratchpad/h/cover_race.py` (read window widened by 0.3 s, Desk approve running against a
  `cover_lock` parameter save) ended with `{'status': 'checked'}`: the `parameters` were lost.
  A reader can also see a half-written file, and `read_cover` then returns `{}`.
- **Fix:** have `set_info` use `cover_file.write_cover` (temp file + `os.replace`) and have its
  API callers take `cover_lock(d)` (before the Desk `_lock`, as the lock order says). The
  engine can't import `coverapi`, so either move `write_cover`'s atomic write into the engine and
  let `coverapi.cover_file` re-export it, or give `set_info` an injectable writer. Route
  `shop.py:1834` and `references.py:189` through it too.
- **Effort:** S–M (2–3 h with a threaded test).

#### M2. Desk to catalogue status sync fails silently

- **Where:** `apps/api/coverapi/desk.py:1041-1046`: `except Exception: pass` around
  `set_info(d, {"status": target})`.
- **Trigger:** any `CoverError` or `OSError` in `set_info`, for example a cover.json that is
  half written (see M1) or unreadable, or a status that is not in `STATUSES`.
- **Expected:** the approve or reject still succeeds, and the mismatch is visible to someone.
- **Actual:** desk.json says approved or rejected, but cover.json's catalogue status stays at
  its old value. Nothing is logged and no question is raised. `PUT /api/models/{id}/info` relies
  on the Desk's approval and the catalogue status agreeing (`main.py:466-470`).
- **Fix:** log with `logger.exception`, and file a problem through the watchdog/Questions path
  the codebase already uses. Leave approving non-blocking.
- **Effort:** XS.

#### M3. Prices admin async routes do per-cover disk and CPU work on the event loop

- **Where:** `apps/api/coverapi/prices.py:603-623` (`async def preview`), `625-658`
  (`async def publish`), `793-821` (`async def check`). They call `facts.all()`, which does a
  stat of every model folder and on a cache miss `resolve_model` + `costing.model_facts`
  (`prices.py:130-171`), plus `compare()`, which costs every cover twice and runs
  `q.proposal` for every configurator product. `publish` also takes the `threading.RLock`
  `WRITE_LOCK` and opens SQLite on the loop thread. If a threadpool route (for example
  `rollback`, `discard_draft`) holds the lock, the whole loop waits for it.
- **Status:** plausible. I did not time it on the live model count (I did not touch the live
  `models/`). A cold cache after a restart costs every cover's facts in one request.
- **Fix:** these routes only `await request.json()`. Make them `def` and take the body as a
  `dict` parameter (`Body(...)`), or move the work into `await off_loop(...)`.
- **Effort:** S.

#### M4. SQLite `app.db` has no WAL and the default 5 s busy timeout, yet many writers share it

- **Where:** no `journal_mode` / `busy_timeout` anywhere in `apps/api/coverapi` (grep). 56
  `with sqlite3.connect(...)` sites open a fresh connection per call. Other processes use the
  same file: the mail worker, `scripts/watchdog.py` (every 10 min), `nightly_check.py`,
  `quotes_clean.py`, `prices_import.py --apply`, `link_proposals.py`.
- **Trigger:** a long write (for example a B2B `BEGIN IMMEDIATE` checkout, or a script's
  import) during shop or studio traffic.
- **Expected:** readers keep reading while one writer writes.
- **Actual (plausible):** in rollback-journal mode a writer blocks readers. After 5 s the
  others get `sqlite3.OperationalError: database is locked`, and since no handler catches it,
  that becomes a 500 (an order checkout among them).
- **Fix:** one `connect()` helper that sets `PRAGMA journal_mode=WAL` (persistent, once) and
  `busy_timeout`, used everywhere. That also fixes the resource note in L4.
- **Effort:** S (mechanical replace, then the full suite).

### LOW

#### L1. Three admin PUTs answer 500 to malformed JSON

- **Where:** `prices.py:499` (`PUT /api/prices/draft`), `shop.py:1033`
  (`PUT /api/admin/shop/settings`), `b2b.py:1503` (`PUT /api/admin/b2b/settings`):
  `await request.json()` with no `try`. Their siblings (`put_fixed`, `put_fabric`, `preview`,
  `publish`, `check`, `import_apply`) catch `ValueError`.
- **Verified:** harness `scratchpad/h/bad_json.py`: body `{not json` gives 500, 500, 500 (and
  400 on `/api/prices/draft/fixed`).
- **Fix:** the same `try/except ValueError → 400`, or a pydantic body model.
- **Effort:** XS.

#### L2. A zip set's price 500s where the price list skips

- **Where:** `prices.py:823-852` (`GET /api/prices/set/{id}`) calls `costing.costing` per
  member unguarded, and `compare()` (`prices.py:215-222`, used by preview and publish) does the
  same. `price_list` (`prices.py:700-705`) catches
  `KeyError/TypeError/ValueError/ZeroDivisionError` and skips the cover.
- **Trigger (plausible):** one member whose `finished.json` facts lack a key that `costing`
  reads. One such cover makes preview, publish and the set price fail with 500 instead of
  naming the cover.
- **Fix:** the same guard, and list the failing covers in the answer, as `missing` already does.
- **Effort:** XS.

#### L3. Shop story files are built non-atomically by concurrent first requests

- **Where:** `shop.py:1637-1653`: `story.json`, `furniture.glb`, `story.bin` are written with
  plain `write_text/write_bytes`. Existence is tested on `story.bin` alone.
- **Trigger (plausible):** two visitors open the story right after a settings change or cache
  wipe. The second can serve a `story.bin` that the first is still writing (truncated), and it
  is served with long cache headers.
- **Fix:** build into a temp folder and `os.replace` it, or write each file via
  temp + replace with `story.bin` last; or take a per-model lock.
- **Effort:** XS.

#### L4. SQLite connections are never closed

- **Where:** the `with sqlite3.connect(...) as db:` pattern (56 sites in `apps/api/coverapi` and
  `scripts`). The context manager commits or rolls back but does **not** close. CPython's
  refcounting closes the connection soon after, so this is not a leak in practice. It is
  fragile under exceptions that hold tracebacks (frames keep the connection alive) and under
  PyPy.
- **Fix:** part of M4's helper (`contextlib.closing` or a small context manager that commits and
  closes).
- **Effort:** included in M4.

#### L5. Dead parameter and silent mail loss in the dealer embed

- `prices.py:485` `stale(body, now=None)`: `now` is never read, and every caller passes
  `before`. Dead parameter; remove it.
- `dealer_embed.py:1134-1138` `send()`: `except Exception: pass` around `mailer.queue`. A
  failed queue means the dealer never gets the confirm link, and the on-account order waits
  forever with no trace. At least log it, as `shop.notify` does.
- **Effort:** XS each.

#### L6. A fixed shipping row without an amount ships for free

- **Where:** `shipping.py:91-96`: `Rate(eur=float(row.get("eur") or 0))`. A country row saved
  without `eur` (or with `""`) becomes a 0.00 shipping charge, not "we do not deliver" or a
  validation error.
- **Status:** plausible. I did not check whether `check_shape` in shop settings already refuses
  an empty `eur`.
- **Fix:** validate `eur` as a number of 0 or more when settings are saved, and treat a missing
  value as `None` (no delivery).
- **Effort:** XS.

## Code health

- **Oversized modules and functions.** `shop.py` 2,286 lines, of which `install()` is about
  1,070 lines of nested route closures (lines 904–1972). `dealer_embed.py` is 2,004 lines
  (`install()` about 1,400, `noqa: C901, PLR0915`). `agent_api.py` has 1,770 lines,
  `desk.py` 1,557 and `b2b.py` 1,537. `ruff --select PLR0915` reports 111 functions over the
  statement limit. The closures can't be unit-tested without building the whole app. Split
  per concern (payments/Mollie, orders, CMS, story, fit feedback) into modules that take an
  explicit context object. Start with the payment path (H1's fix is the natural moment).
- **Duplication.** The quote record plus the `.glb` writes appear four times with small
  differences: `shop.py:1185-1201`, `b2b.py:1072-1092`, `dealer_embed.py:~955-965`,
  `webshop.py:170-173`. The "price of one cover" logic lives in `shop.b2c_cover_price`,
  `b2b.unit_price` and `agent_api.price_of/support_price`. ADR-171's stock-size fix had to be
  made in several of these places, which shows how they drift apart. Use one `quotes.write_record()`
  and one `pricing.cover_price(caller, ...)`.
- **Broad excepts.** 68 `noqa: BLE001` in app and engine code, and 5 `try/except/pass` (ruff
  S110: `approval.py:75`, `dealer_embed.py:1137`, `desk.py:1045`, `questions.py:200`,
  `shop_suggest.py:308`). Most are deliberate ("a mail never stops an order"). Several log
  nothing, which turns real failures into silent data drift (M2, L5). Rule of thumb: keep the
  broad except, but always `logger.exception(...)`.
- **Per-call `ensure_table`.** `prices.published()` runs `CREATE TABLE IF NOT EXISTS` and opens
  a new connection on every call. `current()` and `revision()` run on every shop quote and every
  price save (`revision()` calls `published()` again). This is cheap but needless: do it once at
  install.
- **Facts cache.** `prices.Facts` caches forever per model id and never drops deleted models.
  It is harmless at a few hundred covers; note it if the catalogue grows.

## Test run and test blind spots

- `uv run --frozen ruff check .` (repo config) in the worktree: clean.
- Extra rules for information only: `ASYNC,BLE,S110,SIM105,PERF,DTZ,PLR0915`. Results:
  111 PLR0915, 36 PERF401, 18 SIM105, 9 S110, 5 ASYNC230 (all in `apps/web/e2e/*.py`, not
  the app), 4 DTZ.
- `pytest -n 8 -x apps/api/tests engine/tests` in the worktree: **991 passed, 2 skipped, 4
  failed**. All 4 failures were `OSError: [Errno 122] Disk quota exceeded` under
  `/tmp/pytest-of-dev` (drape-cache copies of about 450 MB). That is the sandbox's quota, not a
  code fault, and the run stopped early (`-x`), so about 30 % of the suite did not run here.
  Re-run `make test` on the host for a full green. The tests use a lot of disk: the drape-cache
  fixture copies whole model folders per test. Hardlinks (`shutil.copytree(...,
  copy_function=os.link)`) would cut that.
- Blind spots worth a test each:
  1. An async route under real uvicorn with a slow upstream plus a concurrent probe (H1).
  2. Two threads writing cover.json through `set_info` and `write_cover` (M1).
  3. Malformed JSON on every `await request.json()` route (L1). A parametrised test over
     `app.routes` would catch new ones.
  4. A Mollie webhook for an unknown id expecting 200, not 500 (H1 side issue).
  5. `round_price` and `_price` as Hypothesis properties. Today a fixed table
     (`engine/tests/test_costing.py:271`) covers them, and my random checks passed, so this
     only locks the behaviour in. Hypothesis is not in the lock file yet.

## Tooling advice (advice only, no config changed)

From tob-modern-python, against the current root `pyproject.toml`:

- **Type checker:** the dev group has `mypy` with `check_untyped_defs = false`, so the bodies of
  the big untyped `install()` closures are not checked at all. Try `ty` (`uv add --group dev ty`,
  `uv run ty check engine/coverengine apps/api/coverapi`) alongside mypy for a release or two, and
  configure it under `[tool.ty.environment] python-version = "3.12"`. Turning on
  `check_untyped_defs` in mypy first would already surface a lot.
- **Ruff rules to add** (cheap and relevant to what this review found):
  - `ASYNC` (ASYNC210/230/251: blocking calls in `async def`; it would not catch H1's indirect
    call, but it does catch direct ones).
  - `BLE` with `S110` (make every swallowed exception a conscious `noqa` with a log).
  - `SIM105`, `PERF`, `RUF` (RUF006 dangling tasks, RUF012 mutable class defaults).
  - `DTZ` for the timestamp code.
  - `PLR0915` with a raised `max-statements` as a ratchet, so the closures stop growing.
  - Add them with `extend-select` and a per-file ignore for `apps/web/e2e/*` to start.
- **Pre-commit:** the dev group pins `pre-commit`. `prek` is a drop-in, faster, Rust-native
  runner for the same `.pre-commit-config.yaml`.
- **Security tooling in CI:** `pip-audit` (or `uv run --with pip-audit pip-audit`) on `uv.lock`;
  `shellcheck` on `scripts/*.sh` and `scripts/rounds/run.sh`.
- **Tests:** add `hypothesis` to the dev group for the costing properties, and
  `pytest-timeout` so a hung network call (H1-style) fails a test instead of hanging the
  parallel run.
- **uv:** already used well (workspace, `uv.lock`, `[dependency-groups]`). Keep using
  `uv add` / `uv remove` instead of editing the dependency lists by hand.
