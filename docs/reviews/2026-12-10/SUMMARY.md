# Review round 10 Dec 2026 — combined summary

Five read-only review agents, each with installed skills (sources: ~/.claude/skills/SOURCES.md).
Nothing in the code was changed. Detail per area:

| Report | Skills used | Result |
|---|---|---|
| [ui-design.md](ui-design.md) | web-design-guidelines, frontend-design | 10 top items, static read, no screenshots |
| [react-performance.md](react-performance.md) | react-best-practices, composition-patterns | measured bundles, ~35 findings |
| [backend-bugs.md](backend-bugs.md) | sentry-find-bugs, sentry-code-review, tob-modern-python | 1 high, 4 medium (2 verified) |
| [security-sharp-edges-supply-chain.md](security-sharp-edges-supply-chain.md) | tob-sharp-edges, tob-supply-chain-risk-auditor, sentry-security-review | 0 critical/high, 2 medium (plausible), 7 low |
| [property-tests.md](property-tests.md) + [pbt-tests/](pbt-tests/) | tob-property-based-testing | 47 properties, 7 real issues |

## Ranked across all reports

### Batch 1 — wrong prices, crashes, lost data (fix first)
1. **Mollie webhook / dealer checkout freeze the site** — blocking urllib in `async def` (`shop.py:1429`, `dealer_embed.py:1555`); unknown payment id → 500. Verified. *S*
2. **Gas BBQ quote 500** — shelf height ≥ closed height gives a zero-height lid (`engine/coverengine/bbq.py:213-216, 370`). Verified. *S*
3. **Bigger round set gets cheaper** — float edge in roll layout (`engine/coverengine/quote.py:272`): 218 → 219 cm drops €1,697.95 → €1,559.95. Verified. *S*
4. **Walls wider than the roll both ways** are not split (`drawn.py:160-170`); breaks CLAUDE.md rule 5, fabric undercounted. Verified. *M*
5. **cover.json written without lock / not atomic** in `catalogue.set_info` (Desk approve/reject, PUT info) — a parameter save can be lost. Verified. *S*
6. **Desk card shows the previous card's data** on a slow response (`Desk.tsx:1012-1028`). *S*
7. **Configure: older price quote can overwrite a newer one** (Configure.tsx). *S*

### Batch 2 — security leftovers (links to Questions #131/#132)
8. Daily round still steerable via Questions-tab answers (no author role) — extends the run-1 fix. *S*
9. Weekly round auto-releases deps; `release.sh` runs `npm ci` with install scripts as `dev`. → decide #131; add `--ignore-scripts` where possible, `--no-dev` in `release.sh:144` (also removes vulnerable `filelock` 4.2.7 from production). *S*
10. Approval rights live in config lists (`desk.approvers`, stray `wouter`); Turnstile silently off on a slightly different `.env` line; `COVER_LOGIN=off` not loopback-bound; Mollie test key on live = "paid"; SMTP `none` with password; Worker `PREVIEW="0"` read as on. Each *S*.
11. Host: Caddy 2.6 behind 13 advisories → upgrade with the Caddyfile deploy.

### Batch 3 — speed and battery
12. B2B shop loads three.js before login (157 kB gzip, 74 % of first load) — lazy import. *S*
13. Studio first chunk holds every page (144 kB gzip) — split per page. *M*
14. 3D views render 60 fps when idle (Viewer, Configure preview, StoryScene) — render on demand. *S–M*
15. Viewer re-downloads drape data on every reload (effect deps). *S*
16. Prices preview/publish/check block the event loop; SQLite without WAL/busy timeout. *S*

### Batch 4 — user interface
17. Shop checkout form: labels, autocomplete, phone type (`shop/main.tsx:1128`). *S*
18. Price on the cover and on cover cards; fewer cover tabs (owner's "prices in the cover"). *M*
19. Keyboard access for Desk queue and other list rows; errors announced (role=alert) and translated. *S–M*
20. Desk "a" approves with one key → require Shift; confirm before discards / key revoke / role change. *S*
21. Shop colour swatches named; Settings labels; picture zoom on `<dialog>` with Escape. *S*
22. One euro formatter, fewer font sizes, B2B page off Google Fonts (ADR-105/124). *M*

### Batch 5 — quality tooling
- Add ESLint with react-hooks; ruff rules ASYNC, BLE, S110, PERF, DTZ; `pytest-timeout`, `pip-audit`, `hypothesis` (+ the passing property tests from pbt-tests/).
- Tests for slow upstreams, concurrent cover.json writers, malformed JSON.
- Smaller: price import "0,500" → 500, VAT split one cent at 25 % (not today's rates), Odoo rounding direction to check before syncing.

## Owner decisions needed
- **#133 Bigger cover, lower price?** The roll layout is not monotone (corner sofa 150 → 151 cm is €61 cheaper even without the float bug). A: allow it. **B (recommended): a quote never drops when a size grows (take the max of the neighbouring layout).**
- **#134 Fix batches.** **A (recommended): batch 1 + the S-items of batch 2 tonight on ai/ branches, tests, merge when green, release stays yours.** B: only batch 1. C: report only.
- **#135 Hypothesis as dev dependency** to keep the property tests. **A (recommended): yes.** B: no.
- #131 (weekly round releases) now has more weight: see item 9.

## Notes
- The backend agent's test run in a temp copy stopped on a full /tmp (991 passed, 4 failed on "Disk quota exceeded"); the full suite on main was 1371 green tonight.
- `gh` is not installed, so GitHub repo health checks of dependencies were skipped.
