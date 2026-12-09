# React frontend review: performance and maintainability (10 Dec 2026)

Scope: `apps/web/src` at commit `2517d5f` (React 18.3, Vite 6.4, three 0.169, gsap 3.15, lenis 1.3).
Method: the Vercel React best-practices and composition-patterns skills (Next.js/RSC rules skipped,
React-19-only APIs not proposed), code reading, and a production build in a temporary git worktree
(removed afterwards). Nothing in the repo was changed apart from this file.

## Summary

The 3D code is in better shape than most three.js apps: every renderer is tracked, disposed and
force-lost, GLB loads check an `alive` flag, WebGL context loss is handled, and the shop
(`shop/main.tsx`) already does the right things (AbortController + "newest request wins" quotes,
lazy 3D, preload on hover, scroll progress in a ref). The weak points are elsewhere:

1. **The studio has no route-level code splitting.** Every page (Prices, Admin, Desk,
   SettingsArea, Arrangements, ...) is in one 495 kB entry chunk (144 kB gzip). Only the 3D views
   are lazy.
2. **The B2B shop loads three.js before the login screen**, because `shop/b2b/main.tsx` imports
   `Scene` statically. Three.js is 74% of its first load.
3. **Data fetching in the studio has no cancellation and no shared cache**: stale responses can
   land on the wrong Desk card, the 3D scene is rebuilt (new WebGL context, all GLBs refetched)
   on every card reload, the same lists (`/api/questions`, `/api/desk`, `/api/models`) are fetched
   by several components, and polling never pauses in background tabs.
4. **Several components are 400 to 1150 lines with 15 to 50 `useState`s** (Desk `CardView`,
   `Arrangements`, `Viewer`, `shop/b2b/main.tsx`). No `React.memo` anywhere, so a keystroke in
   CardView's comment box re-renders the whole card.
5. **There is no ESLint**, so `react-hooks/exhaustive-deps` is not enforced; the 12
   `eslint-disable` comments in the code are dead text.

Typing is good (strict, zero `any`); its weak point is unchecked `as T` on every JSON response.

## Measured bundle (vite build, production, `npx vite build` + `-c vite.embed.config.ts`)

| Chunk | Raw | Gzip | What is in it |
|---|---:|---:|---|
| `main-*.js` (studio entry) | 494.5 kB | 143.9 kB | App + **every** studio page (Prices 108 k, Admin 72 k, Desk 70 k, App 47 k, SettingsArea 47 k, Arrangements 42 k, CoverPrice 35 k, DealerEmbeds 35 k, CutView 32 k, ... source sizes) |
| `three-*.js` | 613.7 kB | 157.2 kB | three.module (1.02 MB src) + GLTFLoader + OrbitControls |
| `react-*.js` | 142.8 kB | 45.7 kB | react-dom 18 |
| `Story-*.js` (shop home story) | 145.9 kB | 55.1 kB | gsap core 171 k + ScrollTrigger 112 k + CSSPlugin 65 k + lenis 33 k (src) |
| `Viewer-*.js` | 43.7 kB | 15.7 kB | Viewer + Measure + Unfold |
| `shop-*.js` | 34.2 kB | 11.0 kB | shop entry |
| `b2b-*.js` | 24.2 kB | 7.1 kB | B2B entry (statically imports Scene -> three) |
| `Configure-*.js`, `StoryScene`, `Scene`, `gl`, `dispose3d` | 0.6 to 6.4 kB | | lazy 3D pieces |
| `main-*.css` (studio) | 108.7 kB | 21.3 kB | one stylesheet |
| `ProductCards-*.css` (shop.css) | 43.6 kB | 10.0 kB | |
| embed `configurator.js` | 18.5 kB | 6.7 kB | |
| embed `viewer3d-*.js` | 584.9 kB | 148.9 kB | own copy of three (separate build, expected) |

First-load JS (gzip) per front door:

| Page | JS gzip | Note |
|---|---:|---|
| Studio, any non-3D page | ~190 kB | main 144 + react 46; +174 kB when a 3D view opens |
| Shop home (no story) | ~58 kB | good |
| Shop home with story | +55 kB gsap/lenis, + three when the live scene is used | |
| **B2B shop, login screen** | **~213 kB** | three.js 157 kB of it, not needed until the configurator |
| Dealer embed | 6.7 kB, +149 kB on 3D | good |

## Top 10 improvements, ranked by impact

| # | Where | Problem | Fix | Effort |
|---|---|---|---|---|
| 1 | `src/App.tsx:1-50` (imports), `Page()` at `App.tsx:290` | All studio pages are static imports; one 495 kB / 144 kB gz chunk is parsed before the login or any page shows. Estimated ~85% of the chunk's source is page modules a given route does not use. | `React.lazy` per page/section (`Prices`, `Admin`, `SettingsArea`, `Arrangements`, `Desk`, `DealerEmbeds`, `B2BCustomers`, `PriceImport`, `Workshop`, `Questions`, `Links`, `Learning`, `CutView`...) with one `<Suspense>` around `<Page>`; keep `lazy3d.tsx` pattern. Prefetch the chunk on sub-nav `pointerover` (as the shop already does with `loadScene`). Expected entry chunk well under 150 kB raw. | M |
| 2 | `src/shop/b2b/main.tsx:18` (`import { Scene } from "../Scene"`), used at `:638` | three.js (157 kB gz) is in the B2B first load, before login. | `import { Scene } from "../../lazy3d"` (the existing lazy wrapper) or a local `lazy(() => import("../Scene"))`, plus a warm-up `import()` when the Configure step mounts. | S |
| 3 | `src/Desk.tsx:1012-1028` (`CardView.load`) | (a) No stale-response guard: switching cards fast can show card A's data under card B. (b) `card` and `model` are not reset on `id` change, so the Viewer briefly mounts with the **new `card.id` and the old `model.files`**, then rebuilds when the new model lands: two WebGL contexts and two rounds of GLB requests per card switch. (c) `setStamp(Date.now())` on **every** load (any comment, approve, rev bump) tears down and rebuilds the whole scene. | Key the card: `<CardView key={id} .../>` (resets all ~30 states for free) or an `alive`/AbortController guard in `load`; render the Viewer only when `model.id === card.id`; take `stamp` from the server (model mtime / revision / last job id) instead of `Date.now()`. | S-M |
| 4 | `src/Viewer.tsx:577` (animation loop), same in `Configure.tsx:138`, `shop/StoryScene.tsx:230-307` | The studio Viewer and the studio Configure preview render at 60 fps whenever visible, even when nothing moves; StoryScene renders continuously with a 2048 PCF-soft shadow map and has no off-screen pause at all. Battery/thermal cost on the iPad (ADR-154 target). | Render on demand like `embed/viewer3d.ts` already does: `dirty` flag set by `controls.addEventListener("change")`, damping, resize, rain/drape animation and layer toggles; loop only while `dirty` or an animation is running. For StoryScene add an IntersectionObserver (as `shop/Scene.tsx` has) and stop the rAF when the chapters are off screen. | M |
| 5 | `src/Viewer.tsx:835,875,905` and drape/rain effects (`:662`, `:712`) | Rain, drape, vents and dims effects depend on the `files` **array identity**, while the main effect uses `files.join(",")`. `ModelPage.load()` (`App.tsx:655`) runs after ApprovalCard/ModelInfo/setKind changes and creates a new array, so the drape (`drape.json` + `drape.bin` refetch, decode of all frames, restart of the fall) and vents are redone though nothing changed. | Derive `const filesKey = files.join(",")` once and use it (or the booleans actually needed, e.g. `hasDrape`) in every effect's deps. | S |
| 6 | `src/Configure.tsx:79-160` (studio customer configurator `Preview`) and quote effect `:207-222` | Every new preview `url` creates a new `WebGLRenderer` (new context) instead of swapping the model; the quote request has no abort or newest-wins guard (the shop version at `shop/main.tsx:732` has both), so an older quote can overwrite a newer one. | Keep one renderer per mount and swap the GLB (as `shop/Scene.tsx` / `embed/viewer3d.ts` do); copy the shop's AbortController + `latestQuote` pattern. | S-M |
| 7 | Studio data layer: `api.ts:295` `json()`, `Desk.tsx:290` `getJSON()`, `Configure.tsx:60` `post()`, 61 raw `fetch(` calls in `.tsx` files | Three HTTP helpers with different error and 401 handling; no request dedup or cache; `CoverPrice.tsx:42-60` downloads **all** questions to filter one cover's; `/api/questions` is fetched by `CoverPrice`, `Search`, `Questions` and the header count; nothing supports `AbortSignal`. | One `request<T>(url, {signal, body})` in `api.ts`, and a ~40-line `useResource(key, fetcher)` hook with an in-memory cache, in-flight dedup, `signal`, `revalidate()` and a `"<key>-changed"` window event (the app already uses `questions-changed`). Ask the API for `/api/questions?model=<id>` for CoverSummary. (No new dependency needed; SWR/TanStack Query would also do.) | M |
| 8 | Polling: `App.tsx:676-688`, `Desk.tsx:518`, `Desk.tsx:1036-1060`, `Catalogue.tsx:271-282`, `Learning.tsx:132`, `ProblemsBanner.tsx:39` | Intervals run in hidden tabs; `async` interval bodies can overlap when a request takes longer than the period; `Catalogue.tsx:273` has no try/catch (unhandled rejection every 2 s while the server is down); the ModelPage job poll tears the interval down and up on every tick because `job` is a dependency. | One `usePoll(fn, ms, enabled)` hook: `setTimeout` chain (next tick after the previous finished), skip while `document.hidden`, re-run on `visibilitychange`, catch errors. Replace the six hand-written loops. | S-M |
| 9 | `src/Desk.tsx:944` `CardView` (1156 lines, ~30 `useState`), `Arrangements.tsx:347` (1029 lines, 31 states), `shop/b2b/main.tsx` (1563 lines, 52 states), `Prices.tsx` (2586 lines) | Oversized components: a keystroke in the reject/comment textarea (`setText`) re-renders the whole card, the Viewer wrapper and all panels; hard to review and test. No `memo` anywhere in the app. | Split CardView into `CardHeader`, `CardFigures` (drawing + Viewer, wrapped in `memo`), `CardPanels` per tab, `ActionBar`, and a `RejectDialog` that owns `text/why/pending` state locally (state colocation). Share the card via a small `CardContext` (`{card, model, act, notify}`) instead of passing 10+ props (composition-patterns: context provider + compound components). Split `shop/b2b/main.tsx` into files per screen. | L |
| 10 | Tooling: no ESLint in `apps/web` (`package.json`), 12 dead `eslint-disable` comments | Hook dependency mistakes (as in #5) are not caught; `Desk.tsx:1198-1229` key handler re-subscribes on every render because `act` is not stable. | Add `eslint` + `eslint-plugin-react-hooks` (rules-of-hooks + exhaustive-deps as error) to `npm run build`/CI. Use a ref for the latest `act` (the `itemsRef` pattern already used in `Desk.tsx:477`). | S |

## Full findings

### Bundle size and code splitting

- **B1 (high)** Studio entry has every page (see #1). Also lazy-load the Guide (`App.tsx:6`) and
  the icons' glyph table if it is per-page (`icons/glyphs.tsx`, 27 kB src; uncertain whether all
  glyphs are needed on every page).
- **B2 (high)** B2B static `Scene` import (see #2).
- **B3 (medium)** `Viewer.tsx:4-5` imports `UnfoldView`, `MeasureTool` and `VentSizes` statically;
  they are only used in the Unfold and Measure modes. `lazy()` them to cut the Viewer chunk from
  44 kB to ~16 kB raw. Low absolute gain because three.js dominates.
- **B4 (medium)** Preload the Viewer chunk while the data loads: in `ModelPage` (`App.tsx:640`) and
  `CardView`, call `import("./Viewer")` at the same time as `api.model(id)`. Today the chunk is
  requested only after the model JSON arrives, then the GLBs after that (three sequential round
  trips: model JSON -> Viewer + three chunks -> GLBs). Put the preload next to the lazy definitions
  in `lazy3d.tsx` (`export const preloadViewer = () => import("./Viewer")`).
- **B5 (low)** Start `auth.me()` at module top in `main.tsx` (and pass the promise into `App`), so
  the session check runs while React mounts instead of after the first effect.
- **B6 (low)** `three` manual chunk puts GLTFLoader + OrbitControls in the same chunk as the core;
  fine for now since every 3D view uses both.
- **B7 (low)** `Story` chunk: gsap core + ScrollTrigger + CSSPlugin + Observer + lenis = 55 kB gz.
  It is already lazy and skipped for reduced-motion is not possible (static import). Option: when
  `prefers-reduced-motion` is set, render a static story without importing the gsap module
  (dynamic `import("gsap")` inside the effect). Small audience; uncertain value.
- **B8 (low)** Studio CSS is one 109 kB file (21 kB gz). Splitting it follows naturally from B1 if
  page CSS moves next to the page modules; otherwise leave it.
- **B9 (info)** Embed builds its own three copy (149 kB gz). Expected for a third-party embed; no
  action.

### Data fetching and waterfalls

- **D1 (high)** Desk card stale responses and double Viewer build (see #3).
- **D2 (high)** `stamp = Date.now()` on every model load (`Desk.tsx:1022`) and after every job end
  (`App.tsx:683`): new WebGL context, all GLBs refetched with a new `?v=`, which also defeats the
  HTTP cache. A server-side revision stamp would make reloads free when nothing was rebuilt.
- **D3 (medium)** No shared cache or dedup (see #7). Also `Search.tsx:53-76` caches its four lists
  for the whole session, so search results go stale after edits; the shared cache would fix both.
- **D4 (medium)** `ModelPage` (`App.tsx:655-667`) and many list pages do not ignore responses that
  arrive after unmount or after `id` changed (no `live` flag), unlike `CoverSummary` and
  `useQuestionCount`, which do. Mixed practice.
- **D5 (medium)** Studio Configure quote race (see #6). Shop `Match` auto-match (`shop/main.tsx:539-553`)
  has the same pattern: no abort, no `r.ok`-independent stale guard, no catch (unhandled rejection
  when offline).
- **D6 (low)** `Viewer.tsx:723-733` drape fetch does not check `r.ok`; a 404 on `drape.bin` decodes
  an HTML error page as frames (caught later only if `r.json()` throws first). Add `if (!r.ok) throw`.
- **D7 (low, uncertain)** Shop language redirect (`shop/main.tsx:1574-1588`) runs after `/api/shop/info`
  arrives and then reloads the page, which fetches the info again. If the server can send the
  language list in the HTML (it already server-renders the text), the redirect could happen before
  the fetch. Needs a check of how often it triggers.
- **D8 (low)** `shop/main.tsx:1646` the info fetch has no `.catch`; on failure the server-rendered
  page stays inert with no message (the SSR text is still visible, so impact is small).

### Re-renders

- **R1 (medium)** `CardView` state is all at the top (see #9); typing re-renders everything.
- **R2 (low)** `SessionContext.Provider value={{ user, loginRequired }}` (`App.tsx:180`) is a new object
  on every App render (every hash change). Since `App` re-renders the whole tree then anyway, the
  gain is small; `useMemo` it when pages get memoized.
- **R3 (low)** Filter inputs on large lists (`Covers.tsx` AllCovers, Desk queue `Desk.tsx:420`,
  `Links`) filter synchronously per keystroke. Lists are ~200 items, so fine today; if they grow,
  `useDeferredValue(q)` (React 18) is the one-line fix.
- **R4 (low)** `Desk.tsx:535-545` and `:1198-1229` key handlers re-subscribe on every render (deps
  include `items`, `idx`, `act`). Harmless but noisy; use a ref to the latest handler.
- **R5 (good)** `shop/Story.tsx:116-128` keeps scroll progress in a ref and calls `setChapter`
  with a primitive, so React bails out between chapter changes. Keep this pattern.

### three.js memory and effect cleanup

- **T1 (medium)** Continuous rendering (see #4). StoryScene (`shop/StoryScene.tsx:230-307`) also
  listens to `window.resize` only (no ResizeObserver) and never pauses off screen.
- **T2 (medium)** Studio Configure creates a renderer per URL (see #6).
- **T3 (low)** `embed/viewer3d.ts:13-21` `free()` disposes geometries and materials but not
  textures (`dispose3d.ts` does). GLBs from the engine probably carry no textures (vertex colours),
  so likely no leak today; uncertain. Reuse the same texture-aware loop.
- **T4 (low)** `embed/viewer3d.ts:82` `show()` has no "newest wins" guard: two quick calls can
  resolve out of order and show the older model, and a load that finishes after `dispose()` adds a
  model to a disposed scene. Add a load counter and a `disposed` flag.
- **T5 (low)** `Measure.tsx:168-178` has its own `dispose()` that frees only `map` textures; prefer
  the shared `disposeObject` so other maps are covered too.
- **T6 (low)** `Viewer.tsx:577-636` per frame: `el.closest("[hidden]")` (DOM walk) and
  `a.clone()` for each of 160 rain drops (160 allocations/frame). Cache the hidden state via an
  IntersectionObserver or a prop, and lerp into a scratch `Vector3`.
- **T7 (low)** `shop/Story.tsx:78` sets `gsap.ticker.lagSmoothing(0)` globally and never restores
  it on unmount.
- **T8 (good)** `dispose3d.ts` (dedup, textures), `trackRenderer` + `window.__three` counters,
  `forceContextLoss()` on every teardown, `alive` flags on every GLB load, `watchContext` for
  context loss: solid; keep the e2e memory check on `window.__three`.

### Component size and structure (composition patterns)

- **C1 (high, maintainability)** Largest functions: `CardView` 1156 lines (`Desk.tsx:944`),
  `Arrangements` 1029 (`Arrangements.tsx:347`), `Viewer` 965 (`Viewer.tsx:332`), `CutViewer` 616,
  shop `Configure` 598, `Desk` 502, `Corrections` 458, `CoverPrice` 446, `Channels` 439
  (`Prices.tsx:1606`), `QuestionCard` 430. Files: `Prices.tsx` 2586, `Desk.tsx` 2161,
  `Admin.tsx` 1729, `shop/main.tsx` 1665, `api.ts` 1591, `shop/b2b/main.tsx` 1563.
- **C2 (medium)** `Viewer` mixes six concerns in one component (scene, layers, rain, drape, vents,
  dims, plus the toolbar and two reports). Split into a `useThreeScene()` hook that owns renderer,
  camera, controls and loop and exposes `{scene, requestRender, addFrameHook}` through a
  `ViewerContext`, and one child component per overlay (`<RainLayer/>`, `<DrapeLayer/>`,
  `<VentsLayer/>`, `<DimsLayer/>`), each with its own effect and cleanup. This also fixes the
  dependency mix-up in #5 and makes render-on-demand (#4) a single `requestRender` call.
- **C3 (medium)** `CardView` takes 12 props, several of them callbacks threaded from `Desk`
  (`notify`, `nextAfter`, `onNext`, `onChanged`, `rev`, `flash`). A `DeskContext` provided by
  `Desk` would remove the drilling and the default no-op props (`notify = () => {}`).
- **C4 (low)** Boolean/mode props: `Viewer` uses three booleans `unfolding/draping/raining` that
  are set together by `look()` (`Viewer.tsx:928`); a single `mode` state removes impossible
  combinations.
- **C5 (low)** `App.tsx` holds routing, header, login, welcome, ModelPage, ApprovalCard,
  KindCheck, etc. (1286 lines). Move `ModelPage` and its helpers to `ModelPage.tsx` (also needed
  for B1).

### Typing

- **Y1 (medium)** Every response is cast with `as T` (`api.ts:315`, `Desk.tsx:315`, `Configure.tsx:72`,
  raw `r.json() as Promise<...>`); a server change shows up as a runtime `undefined` far from the
  call. At least type responses as `unknown` at the boundary and validate the few that drive
  logic (Job, ModelDetail, Card), or generate the types from the API's OpenAPI schema (the API
  already has OpenAPI per the agent-access work).
- **Y2 (low)** Test hooks are added to the canvas with three different ad-hoc casts
  (`Viewer.tsx:465-503`). Declare one `interface TestCanvas extends HTMLCanvasElement {...}` once.
- **Y3 (low)** Consider `noUncheckedIndexedAccess` in `tsconfig.json`; e.g. `opts.products[product].fields`
  (`Configure.tsx:200`) and `products[product].fields` (`shop/main.tsx:698`) assume the key exists.
  Uncertain how many errors it would raise; try it on a branch.
- **Y4 (good)** `strict` on, zero `any`, `noUnused*` on; `useSyncExternalStore` used correctly for
  the zip-job store.

## Suggested order

1. #2 (B2B lazy Scene), #5 (files deps), #10 (ESLint hooks rule): an afternoon, low risk.
2. #3 and D2 (Desk card key + server stamp), #6, #8 (usePoll).
3. #1 (route splitting) with prefetch on hover; measure the entry chunk again.
4. #4 render-on-demand, then #7 data layer, then #9 / C2 splits as the pages are touched.
