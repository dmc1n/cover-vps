# Second-opinion security pass: sharp edges and supply chain (10 Dec 2026)

Scope: `apps/api/coverapi`, `apps/web`, `apps/site` (Worker), `deploy/`, `scripts/` including
`scripts/rounds`, and the lockfiles `uv.lock`, `apps/web/package-lock.json` and
`apps/site/package-lock.json`. Source ref: main at `2517d5f`, after the run-1 fixes (ADR-171).

Method: read-only. The skills used were tob-sharp-edges (insecure defaults, configuration cliffs,
fail-open checks), tob-supply-chain-risk-auditor (its `collect.py`/`render.py` ran on copies of
the four manifests and lockfiles in a scratch folder), and sentry-security-review (confidence
rules). Advisory lookups went to OSV (api.osv.dev) with public package names and versions only.
Nothing was installed into the repository, and nothing was sent to the live site or a
production service. `gh` is not installed on this host, so the collector could not assess the
GitHub repository criteria (archived, staleness, Scorecard) for most packages. The coverage
note in section 4 lists what was not measured.

This pass does not repeat the 11 confirmed findings or the hardening notes of run-1
(`/home/dev/security-audit-skill/cover-pattern-engine/run-1/REPORT.md`). Section 3 adds
evidence to the three needs-validation leads.

## 1. Summary

- No critical or high findings. Role checks fail closed: `User.may()` returns False for any
  unknown right name (`auth.py:157-166`), the workshop role uses an allow-list, and the Desk gate
  always reads server-side defaults only.
- **Medium (plausible):** The run-1 fix that limits the daily round's authority to editor and
  admin authors covers Desk remarks only. Answers in the Questions tab reach the same round with
  no role at all, and the workshop login may answer questions that name it (F1).
- **Medium (plausible):** The weekly round finds "due dependency/security updates" on the web
  and releases them without a person. The release then runs npm install scripts as `dev`, a
  root-equivalent account through the docker group, with no release-age cooldown on new package
  versions (F2).
- Low: production release venvs include the dev group, so `filelock` 4.2.7 (30 GHSA, fixed in
  4.3.0) ships to production (F3). The Desk approver list lives in a git-tracked config key that
  is not server-only and that the UI cannot revoke (F4). Turnstile silently fails open on any
  `.env` formatting variance (F5). `COVER_LOGIN=off` is not bound to loopback (F6). A Mollie test
  key on the live shop marks orders as paid (F7). SMTP security `none` sends credentials in
  clear text (F8). The host's Caddy 2.6 has 13 published advisories, fixed in 2.11.1 to 2.11.5
  (F9).
- Dependencies: no known advisory affects any direct dependency at its locked version. There
  are two transitive advisory hits: `filelock` 4.2.7 (Python, dev tooling) and `ws` 8.21.0
  (npm, wrangler dev server only, GHSA-37g9-w4hg-h9qr, HIGH). No Python package builds from an
  sdist on Linux. npm install scripts run in `esbuild` (web and site) and `workerd` (site).

## 2. Findings by severity

### F1. Medium (plausible): Questions-tab answers reach the daily release agent with no author role

- **Evidence:**
  - `scripts/rounds/daily.md:2` processes both `questions.py new` and `desk_open_remarks.py`:
    "For each answer or remark: process it (rule/config change ... or the studio change asked
    for) ... Release when tests are green." The authority sentence added on 9 Dec names only "a
    remark whose role is ...".
  - `scripts/desk_open_remarks.py:70` now emits `role`. `scripts/questions.py:129-149` (`cmd_new`)
    prints name, choice, comment and pictures only. `questions.py:312-322` (`_answer_out`)
    carries `username` and `name` but no role.
  - The workshop login may answer: `security.py:66-69` (WORKSHOP_WRITE allows
    `questions/\d+/(answer|pictures)`), and `questions.py:527-534` (`may_answer`) accepts any
    active user whose username is in the question's `answerers`. CLAUDE.md describes the tab as
    "the owner's and the workshop's questions". A free-text `other` and `comment` reach the
    agent verbatim.
- **Impact:** This is the same root cause as run-1 lead 3, through a second input channel that
  the fix did not cover. Whether the agent acts on such an answer depends on model behaviour,
  which was not run. The host check found 0 active workshop users today, so the finding is
  plausible, not demonstrated.
- **Fix:** Add `role` to `answers_since()` and `cmd_new` output, joined from `users` by
  username, and apply the daily.md authority sentence to "an answer or a remark". Better, make
  it deterministic: `questions.py new` and `desk_open_remarks.py` move workshop, viewer and
  unknown items into a separate "reports" section that the prompt may only rebuild in staging
  from. **Effort:** S (about 1 h plus a test).

### F2. Medium (plausible): Unattended dependency upgrades with install scripts and no cooldown

- **Evidence:**
  - `scripts/rounds/weekly.md:3-4`: "Check the internet for due dependency/security updates
    (compare ... package-lock.json and uv.lock with the latest releases; CVEs/GHSAs)", then
    "URGENT security fixes ...: do them right away (test, ADR, Codex review, release)".
  - `scripts/release.sh:144-145` runs `uv sync ... --frozen` and
    `npm ci --no-audit --no-fund && npm run build`, without `--ignore-scripts`. Install scripts
    in the web lockfile: `esbuild` 0.25.12 (`hasInstallScript`). The release runs as `dev`, which
    is in the `docker` group (host-check.md), so this is root-equivalent.
  - There is no release-age cooldown. `uv.lock` and `pyproject.toml` have no `exclude-newer`,
    and there is no `.npmrc`.
- **Impact:** A compromised package version published hours before a weekly round, or a
  fabricated "urgent advisory" page that the agent reads, leads to an unreviewed version bump
  that executes code on the production host during the release. Recent npm worm campaigns
  spread exactly through freshly published versions with install scripts. This extends run-1
  lead 3's weekly variant to the supply-chain path.
- **Fix:**
  1. Let the weekly round propose upgrades only (a Questions-tab item). Release a dependency
     bump only after a person's answer.
  2. Add a cooldown: in `pyproject.toml`, `[tool.uv] exclude-newer = "<date>"`, or a rolling
     7-day window set by the round. For npm, wait at least 7 days after a version's publish
     time, checked from `npm view <pkg> time`.
  3. Use `npm ci --ignore-scripts` in `release.sh:145`. esbuild ≥0.15 ships its binary through
     optionalDependencies, so `vite build` works without its postinstall. Verify once with
     `npm ci --ignore-scripts && npm run build` in a scratch checkout.
- **Effort:** S for 3, S for 2, M for 1 (prompt plus a small gate script).

### F3. Low: Release venvs include the dev group, so filelock 4.2.7 (30 advisories) ships to production

- **Evidence:** `scripts/release.sh:144` runs `uv sync --all-packages --all-extras --frozen`
  without `--no-dev`. uv installs the `dev` dependency group by default, which is
  `pyproject.toml:18-24`: pytest, pytest-xdist, ruff, mypy and pre-commit. The chain is
  pre-commit 4.6.2 → virtualenv 21.15.2 → filelock 4.2.7 (`uv.lock:518-519`). OSV lists 30
  advisories for filelock 4.2.7, all published 2026-12-04, for example
  GHSA-22wc-j8c9-7gxg (CVE-2026-144395, MODERATE) and GHSA-386w-3w6q-9c53 (LOW). They are fixed
  in 4.3.0 (one in 4.2.12). The `Dockerfile` already uses `--no-dev`. Tests run in the repo
  checkout, not in the release folder, so the release venv does not need the dev group.
- **Impact:** Low. The app does not import filelock, and the advisories concern shared lock
  directories between local accounts. The production venv still carries roughly 20 packages and
  test tooling it does not need.
- **Fix:** Add `--no-dev` to `release.sh:144`. Run
  `uv lock --upgrade-package filelock` (to ≥4.3.0) for developer machines and CI.
  **Effort:** S (15 min).

### F4. Low: Desk approval authority is a username list in git-tracked, non-server-only config

- **Evidence:**
  - `config/defaults.yaml:471` sets `desk.approvers: "rens,rick,wouter,wout"`, and
    `questions.owners: "rick"` is at `:518`. Neither carries `[server-only]`; compare
    `limits:` at `:554`.
  - `desk.py:333-345` (`approver`) grants approval to any editor or admin whose username is in
    that list, independent of the `can_approve` flag that the admin UI manages. ADR-164 says
    approvers are editors or admins "marked may approve".
  - `questions.py:537-545` (`is_owner`) grants owner rights the same way.
  - Today every gate caller uses `Registry.load(None).resolve()` (server defaults only):
    `desk.py:692,1267,1304,1392,1446,1459,1488,1528,1545`, `main.py:239,289,496`,
    `cutview.py:44-47` and `arrangements.py:136-137`. A model's `cover.json` therefore cannot
    flip `desk.require_approval_for_dxf` or `desk.gate_scope` today.
- **Impact:**
  - Unticking "may approve" in the UI does not remove approval rights from rens, rick, wouter or
    wout.
  - An editor account later created as `wouter` gets approver rights silently. "wouter" reads as
    an alias, since Wout logs in as `wout`. Whether a `wouter` account exists was not checked,
    because app.db was not read.
  - Any config commit, including one by the daily round as a "config change", can grant or
    keep approval authority.
  - The gate keys are one future `resolve_model()` call away from being settable per model.
- **Fix:**
  - Mark `desk.approvers`, `desk.require_approval_for_dxf`, `desk.gate_scope`,
    `desk.gate_arrangements` and `questions.owners` `[server-only]`.
  - Migrate the names to the `can_approve` flag (and an `owner` flag), then drop the list.
    Alternatively, show "approver via config" in the user list so revocation is visible.
  - Remove the dormant `wouter` alias.
  - **Effort:** S for server-only and the alias, M for the migration.

### F5. Low: Turnstile fails open on any `.env` variance, and nothing reports it

- **Evidence:**
  - `shop.py:44-52` (`turnstile_ok`) returns True when the secret is empty. `security.py:631-642`
    (`env_value`) only accepts lines that start exactly with `NAME=`. `export NAME=...`,
    `NAME = value` and a BOM on the first line are all read as "unset".
  - The file is reached through the symlink `release.sh:143` creates in each release folder. If
    that symlink is missing or broken, the secret is also "unset".
  - `/api/admin/status` (`security.py:565-579`) reports `ai` and `mail`, but not Turnstile.
    `scripts/watchdog.py` has no Turnstile check (grep). Run-1 recorded the documented fail-open
    as a deployment check; this finding is about the silent misconfiguration path.
- **Impact:** Bot protection on `/api/shop/suggest`, which spends paid AI, and on the order and
  request forms can switch off without anyone noticing. Only the per-IP limits and the monthly
  spending cap remain.
- **Fix:**
  - Report `turnstile: configured|missing` in `/api/admin/status` and as a watchdog problem
    while `website_link.closed` is false.
  - Accept an `export ` prefix and spaces around `=` in `env_value`, or use one shared `.env`
    parser.
  - Fail closed on the AI-spending route (`/api/shop/suggest`) when the shop is open and the
    secret is missing.
  - **Effort:** S.

### F6. Low: The login-off switch gives every caller admin rights and is not bound to loopback

- **Evidence:** `main.py:631` sets `login = os.environ.get("COVER_LOGIN", "on") != "off"`. With
  login off, `security.py:233` gives every `/api` request `LOCAL`, an admin user (`:83`). The
  open prefixes stay open. `create_app(..., login_required=False)` is the library default
  (`main.py:99-101`). The `Dockerfile` sets `COVER_HOST=0.0.0.0`. Nothing refuses login off
  together with a non-loopback host.
- **Impact:** One environment line (`COVER_LOGIN=off`) on any host that binds 0.0.0.0, or on a
  future second ingress, exposes the admin API, user management and the DXF gate
  unauthenticated. Production sets `COVER_LOGIN=on` and `COVER_HOST=127.0.0.1`
  (`deploy/cover-web.service:45-46`), so this is not exploitable today.
- **Fix:** In `serve()`, refuse to start when login is off and `COVER_HOST` is not
  127.0.0.1 or ::1. Make `login_required=True` the default of `create_app` and let the tests
  pass False explicitly. **Effort:** S.

### F7. Low (plausible): A Mollie test key on the live shop turns test payments into "paid" orders

- **Evidence:**
  - `shop.py:837-840` (`payment_mode`) derives the mode from the configured key's prefix.
  - `payment_mismatch` (`:846-863`) only requires the payment's mode to equal that mode. With a
    `test_` key, a Mollie test checkout, where the payer picks "paid", passes, and the webhook
    sets `waiting_production` (`:1453-1457`).
  - The `orders` table (`:562-573`) stores no payment mode, so staff see a normal paid order.
  - Customers see a "test" banner (`apps/web/src/shop/main.tsx:1179`). The studio's order list
    was not checked for a marker, hence "plausible".
- **Impact:** Free production of covers if a test key is left in place after launch. "Send to
  production" by staff is the remaining gate.
- **Fix:** Store `pay["mode"]` on the order and show it in Shop → Orders. Refuse
  `order_produce` for test-mode payments unless an admin confirms. Refuse to open the shop
  (`website_link.closed=false`) while the key is `test_`. **Effort:** S.

### F8. Low: SMTP security `none` is accepted together with a username and password

- **Evidence:** `mailer.py:42` allows `none` in SECURITIES. `mailer.py:180-190` then calls
  `server.login(...)` on a plain connection. TLS uses `ssl.create_default_context()`
  (verification on), which is correct for `ssl` and `starttls`.
- **Impact:** The SMTP password, the login codes, the invite and reset links, and the B2B reset
  links cross the network in clear text whenever an admin picks `none` with a remote host.
  Run-1's note (the saved password survives a host change) makes this a way to read the stored
  password, but only for an admin.
- **Fix:** Refuse `security=none` unless the host is localhost or 127.0.0.1, and never call
  `login()` without TLS. **Effort:** S.

### F9. Low: The host's Caddy 2.6 is 13 advisories behind

- **Evidence:** host-check.md and run-1 report "the host runs 2.6". OSV for
  `github.com/caddyserver/caddy/v2` at 2.6.2, the Debian bookworm build (the exact patch level
  on the host is unverified), lists 13 GHSA, fixed in 2.11.1 to 2.11.5. Most target features
  this Caddyfile does not use: FastCGI, `file_server`, mTLS, forward_auth and templates. The ones
  that touch this config:
  - GHSA-g7pc-pc7g-h8jh (MatchPath `%xx` case normalisation, HIGH): `path` matchers drive the
    request-body walls at `deploy/Caddyfile:15-32`. A miss falls into `@small`, the smaller
    limit, so the walls fail safe.
  - GHSA-879p-475x-rqh2 (cross-origin `/load` on the admin API, MODERATE): the admin API
    listens on 127.0.0.1:2019.
  - GHSA-8qx7-j2v2-x6q5 (hop-by-hop headers, LOW).
- **Impact:** Low today. Caddy 2.8 or later also honours the log `mode` that the Caddyfile
  comment (`:45-46`) works around, which would stop the 644 rolled logs found in host-check.md.
- **Fix:** Install Caddy from the official Caddy apt repository (≥2.11.5), run
  `caddy validate`, add `mode 0640` to the log output, and copy the current `deploy/Caddyfile`.
  host-check.md shows the deployed file lags behind the repository. **Effort:** S (a person, with
  sudo).

### F10. Info: Worker flag semantics differ

`apps/site/src/agent.ts:17` and `embed.ts:20` use `Boolean(env.PREVIEW)`, while `AGENT_API` and
`DEALER_EMBED` require `=== "1"`. `PREVIEW = "0"` would therefore turn on the preview-only
paths: demo dealers, preview assets and the agent API. Use `env.PREVIEW === "1"` everywhere.
**Effort:** S.

## 3. Evidence added to run-1's needs-validation leads

1. **B2B reset link from Host/X-Forwarded-Host (`shop.py:465-473`).** The code is unchanged
   after the run-1 fixes, and the fallback still exists. `dealer_embed.site_base`
   (`dealer_embed.py:664-665`) falls back to the raw `Host` in the same way. The live `domain`
   setting is set (host check), so the lead is not exploitable today. The guard is a single
   admin field with no validation and no warning when emptied. Recommendation, unchanged: make
   the mailed-link host come only from configuration (`domain` or `public_url`), and refuse to
   mail when neither is set. **Effort:** S.
2. **Tokens in logs.** Fixed in source: `main.py:642` passes `access_log=False`, and
   `deploy/Caddyfile:63` now redacts `confirm|checkout` and `go`. It stays open on the host
   until the repository Caddyfile is deployed (host-check.md: the deployed file lacks the `/go/`
   redaction) and until the two 644 rolled logs from October are chmodded or deleted. Journal
   lines written before the fix stay for the journald retention period. The dealer embed is off
   on the live site, so no confirm or checkout tokens should exist there. Rotate any open order
   or fit tokens only if the journal is readable beyond `dev` and root.
3. **The daily round acts on workshop text.** Partly fixed (`daily.md:2` authority sentence,
   `desk_open_remarks.py:70` role). Still open: the Questions-tab channel (F1 above) and the
   weekly round's internet-sourced releases, now including dependency bumps with install scripts
   (F2). One more vector: authority lists such as `desk.approvers` live in config that the round
   may change under "rule/config change" (F4).

## 4. Dependency table

Measured with the collector, at the versions the lockfiles resolve. Advisory counts come from
OSV. "Publisher" is npm's maintainer ACL. PyPI publishes no ACL, so it is not assessable for
Python. Repository criteria could not be assessed: no `gh`, and the GitHub API rate-limited the
run.

| Package | Version | Where | Risk | Action |
|---|---|---|---|---|
| filelock (PyPI, transitive: pre-commit → virtualenv) | 4.2.7 | dev group, but installed in release venvs (F3) | 30 GHSA (e.g. GHSA-22wc-j8c9-7gxg MODERATE), fixed 4.3.0 | `--no-dev` in release.sh; `uv lock --upgrade-package filelock` |
| ws (npm, transitive: wrangler → miniflare) | 8.21.0 | apps/site dev only (`wrangler dev`) | GHSA-37g9-w4hg-h9qr (HIGH, memory DoS), fixed 8.23.0 | upgrade wrangler once miniflare takes ws ≥8.23.0, or add an npm `overrides` entry; not reachable in the deployed Worker |
| miniflare, youch, unenv (npm, transitive) | 5.20261102.0-beta, 4.1.0-beta.10, 2.0.0-rc.24 | apps/site dev only | pre-release versions pinned by wrangler | none; noted |
| esbuild (npm, transitive: vite/wrangler) | 0.25.12 (web), 0.28.2 (site) | build | install script runs on `npm ci` (in release.sh on the prod host) | `npm ci --ignore-scripts` (F2) |
| workerd (npm, transitive) | 1.20261102.1 | apps/site dev/deploy | install script (binary download) | run only on the operator machine; `--ignore-scripts` is not viable for wrangler |
| gsap | 3.15.0 | apps/web prod | single npm publisher (greensock); no provenance | keep pinned by lockfile; watch |
| lenis | 1.3.26 | apps/web prod | single npm publisher (clementroche); no provenance | keep pinned; watch |
| @types/react, @types/react-dom, @types/three | 18.3.31, 18.3.7, 0.169.0 | apps/web dev | single publisher account (DefinitelyTyped bot) | none |
| react, react-dom | 18.3.1 | apps/web prod | none known | none |
| three | 0.169.0 | apps/web prod | none known; no provenance | none |
| lucide-react | 1.56.0 (exact pin) | apps/web prod | none known | none |
| @fontsource-variable/inter, work-sans | 5.3.0 | apps/web prod | none known | none |
| vite, @vitejs/plugin-react, typescript | 6.4.5, 4.7.0, 5.9.3 | apps/web dev | none known | none |
| wrangler, @cloudflare/workers-types | 4.156.2, 5.20261103.1 | apps/site dev | none known (direct) | see ws |
| fastapi / starlette | 0.141.1 / 1.7.0 | api prod | none known | none |
| uvicorn, h11 | 0.54.0, 0.16.0 | api prod | none known | none |
| python-multipart | 0.0.32 | api prod (parses anonymous uploads) | none known | none |
| httpx | 0.28.1 | api prod | none known; no security policy | none |
| mcp | 2.3.0 | api prod (/mcp) | none known | none |
| pillow | 13.0.0 | api prod (anonymous photo decode) | none known | none |
| pymupdf | 1.28.2 | api + engine prod (staff PDFs) | none known; no security policy; large native parser | keep current |
| openpyxl / et-xmlfile | 3.1.5 / 2.0.0 | api prod (staff xlsx) | none known; `defusedxml` not installed, so openpyxl uses the stdlib parser (no external entities) | optional: add defusedxml |
| modal (+ grpclib 0.4.9, protobuf 7.36.2, synchronicity 0.12.6) | 1.6.1 | engine prod (GPU drape) | none known; a large transitive tree in the web process's venv for an optional feature | consider an optional extra |
| numpy, scipy, scikit-image, shapely, matplotlib | 2.5.3, 1.18.1, 0.26.0, 2.1.2, 3.11.2 | engine prod | none known | none |
| trimesh, libigl, potpourri3d, manifold3d, pymeshlab, cadquery-ocp | 5.1.0, 2.6.3, 1.4.0, 3.5.4, 2025.7.post1, 8.0.1.0.0 | engine prod (parse uploaded meshes in jobs) | none known; native parsers (run-1: jobs are rlimited) | none |
| ezdxf, ruamel.yaml | 1.4.4, 0.19.1 | engine prod | none known | none |
| newton, warp-lang | 1.6.0, 1.17.0 | engine prod | none known | none |
| Caddy (host, Go) | 2.6.x (2.6.2 queried) | ingress | 13 GHSA, fixed 2.11.1–2.11.5 (F9) | upgrade from the official repository |

Coverage:
- npm: 14 + 3 direct and 120 + 90 transitive packages were checked for advisories.
- Python: 19 (engine) + 9 (api) direct and about 105 transitive packages were checked for
  advisories.
- Every uv.lock package resolves from pypi.org with hashes. There are no git or URL sources. No
  package needs an sdist build on Linux x86_64 cp312; `pywin32` is sdist-only but Windows-only.
- npm lockfiles are v3. All resolved URLs are registry.npmjs.org, with integrity on every entry.
- Not assessed: repository archived or staleness and Scorecard for most packages (no `gh`, rate
  limit), and PyPI publisher concentration (no ACL).

## 5. Positive patterns confirmed (not findings)

- `User.may()` fails closed for unknown right strings (`auth.py:157-166`). Approval also
  requires the editor or admin role (`desk.py:337`).
- `link_ok` is required before `x-client-ip` or `x-site-host` is trusted (`shop.py:426-447` and
  every `visitor()` helper).
- Rate limits treat 0 as "refuse all", not "unlimited" (`ratelimit.py:57`, `agent_api.py:496`).
- `embed_origins` is validated as `https://host[:port]` (`webshop.py:280-286`).
- The Mollie webhook re-fetches the payment and checks amount, currency, order and mode
  (`shop.py:1436-1450`).
- SMTP TLS verifies certificates (`mailer.py:180`).
- There is no `verify=False`, `shell=True`, `yaml.load`, `pickle` or `allow_pickle` in app or
  engine code. `np.load` uses its safe default.
- The Worker ships no runtime npm dependency. All its packages are dev dependencies.
- CI uses `pull_request` (not `pull_request_target`) and has no secrets.
