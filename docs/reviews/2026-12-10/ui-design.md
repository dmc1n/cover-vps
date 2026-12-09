# UI design review — 10 Dec 2026

Scope: apps/web/src (studio, shop, B2B portal, embed), apps/site (Worker: serves no UI markup, so it was only checked with grep). Rules: Vercel Web Interface Guidelines (bundled snapshot) and the frontend-design skill. Read-only static review; no local server was running, so there are no screenshots. Lines refer to the tree as of 9 Dec 2026.

## Summary

1. The foundation is solid. Focus rings are global (`:focus-visible` in studio.css:2251 and shop.css:159), `IconButton` always sets `aria-label`, icons are `aria-hidden`, reduced motion is respected, the colour tokens state their contrast ratios, there is an unsaved-changes guard, and the embed configurator (embed/configurator.ts) is the best-built form in the repo.
2. The biggest gap is the **anonymous shop checkout**. Its fields have only placeholders, with no labels and no `autocomplete`. The colour swatches have no name, and errors are not announced. This is the page that earns money, and it is the weakest form.
3. **The cover page does not show its price.** The price appears only on the 7th tab ("Price & shop"), and the Covers cards show no price at all. That is the opposite of the owner's "prices in the cover" wish. The cover page still has 7 tabs and 11 sub-views.
4. Studio keyboard and screen-reader gaps repeat across pages: Desk queue rows are `<li onClick>`, so Tab cannot reach them. The Settings fields have no real `<label>`. 56 error paragraphs have no `role="alert"`. Several destructive actions run without confirmation.
5. Visual consistency is drifting. There are 7 hand-written euro formatters with 3 different outputs, about 17 font sizes (8 of them 12 px or smaller), 99 raw hex colours in studio.css, and the B2B page loads Google Fonts, which the self-hosted-font rule (ADR-105/124) says it should not.

## Top 10 improvements (ranked by user impact)

### 1. Shop checkout: real labels, autocomplete, correct types — effort S
`apps/web/src/shop/main.tsx:1128-1145` (also `:585-591` match form, `:1419` fit textarea, `shop/Suggest.tsx:132`)
- **Wrong:** name/email/phone/street/postcode/city use only `placeholder`. The placeholder disappears once someone types, and screen readers may not read it. There is no `autoComplete`, so browsers and phones cannot autofill the address. Phone is `type="text"`. The country `<select>` (:1137) has no label at all. The B2B portal already does this right with `<label className="b-field">`.
- **Fix:** wrap each field in `<label className="b-field"><span>{w(k)}</span><input …/></label>`, reusing the b2b pattern. Set `name` and `autoComplete` as follows: `name`, `email`, `tel`, `street-address`, `postal-code`, `address-level2`, and `country` on the select. Use `type="tel"` and `inputMode="tel"` for phone, and `spellCheck={false}` on email. Mark the optional phone field as "(optional)".

### 2. Show the price in the cover itself — effort M
`apps/web/src/CoverPrice.tsx:64` (the `cv-summary` `<dl>`), `apps/web/src/App.tsx:729` (cv-strip), `apps/web/src/Covers.tsx:561` (card facts), `apps/web/src/nav.ts:248` ("Price & shop" tab)
- **Wrong:** the cover header shows Desk, fit, workshop and questions, but no price. To see a price you open tab 7 of 7. The Cards view shows no price at all. The Table shows prices only with `?prices=live`. All of this contradicts the owner's "prices inside the cover, few tabs" direction.
- **Fix:** for editors and admins, add a `Price` row to `CoverSummary`: B2C live (with the draft beside it if different), B2B and margin, all linking to the price tab. Add a B2C price chip to each card in `Cards`. Make `prices=live` the default for editors in the Table. Then reduce the cover's tabs. "History" and "Compare" could become collapsible sections or sub-views, aiming for about 4 tabs (3D · Pieces · Adjust · Price & shop). Uncertain: whether viewers may see prices. Today CoverPrice says "viewers see no prices", so keep the row hidden for them.

### 3. Desk queue rows cannot be reached with the keyboard — effort S
`apps/web/src/Desk.tsx:742` (`<li onClick>`); same pattern at `Arrangements.tsx:1099`, `B2BCustomers.tsx:262`, `DealerEmbeds.tsx:243`, `CutView.tsx:809`
- **Wrong:** a click handler on `li` or `tr` with no `tabIndex`, no button and no key handler. The Desk is the main work page, and the only keyboard route through it is the j/k shortcuts, which are not discoverable. The B2B and dealer rows expand only on mouse click.
- **Fix:** copy the pattern Questions already uses (`Questions.tsx:251`). Put an `<a className="q-row" href={deskHref(id)} aria-current>` inside the `li`. For rows that expand, put a `<button aria-expanded>` in the first cell and remove the row `onClick`.

### 4. Make errors and status messages announce themselves, and make them useful — effort M
56× `className="error"` (e.g. `App.tsx:697`, `App.tsx:844`) and 16× `s-error` (e.g. `shop/main.tsx:600`, `:916`, `:1042`, `:1189`, `:1435`); 78× `String(e)` passed into UI
- **Wrong:** errors appear without `role="alert"`, so screen-reader users miss them. Text such as "Error: TypeError: Failed to fetch" is shown as-is. The shop falls back to the literal string `"error"` (`shop/main.tsx:580`, `:1078`, `:1396`), and that string is not translated. Success messages like "Draft discarded." (`Prices.tsx:351`) are not announced either.
- **Fix:** one `<ErrorNote>` component with `role="alert"`, which strips the `Error:` prefix and maps network failures to "Could not reach the server — check the connection and try again", with a retry button like the one at `Desk.tsx:733`. The shop gets a translated `w("error_generic")` and moves focus to the first invalid field on submit. Keep one always-mounted `aria-live="polite"` region per page for success messages.

### 5. Shop colour swatches and choice chips have no accessible name or state — effort S
`shop/main.tsx:1005` (swatches), `:824` (rain chips); `shop/b2b/main.tsx:723`, `:858` (swatches), `:646`, `:805`, `:813` (chips)
- **Wrong:** the swatch is an empty `<button>` with only a `title`, so a screen reader announces "button". Which colour is selected is shown only visually (`.on`). Chips have no `aria-pressed`.
- **Fix:** add `aria-label={c}` and `aria-pressed={colour === c}`, and wrap the swatches in `role="group" aria-label={w("colour")}`. `embed/configurator.ts:462-470` already does exactly this, so port it.

### 6. Single-key Desk shortcuts can approve a cover — effort S
`apps/web/src/Desk.tsx:1212` (`a` approves; `p` marks produced)
- **Wrong:** one stray keypress ("a") while focus is on the page approves the cover. Approving unlocks the DXF and may send mail. WCAG 2.1.4 requires that single-character shortcuts can be turned off or remapped. Undo (`u`) helps, but people do not see it.
- **Fix:** add a "Keyboard shortcuts" switch (in Settings → Rules & defaults, or in the Desk Info popover), saved in localStorage. Alternatively, require Shift+A for the actions that change state (approve, produced), and keep j/k/c as single keys. After an approve, the toast should show an "Undo" button.

### 7. Destructive actions run without confirmation — effort S
`Prices.tsx:341-352` (Discard price draft), `Admin.tsx:1426-1433` (Discard website draft), `Admin.tsx:1029` (revoke agent key), `shop/b2b/main.tsx:1221` (remove a dealer's address), `Admin.tsx:209` (role change applies instantly, so an admin could lock themselves out)
- **Fix:** use `window.confirm`, as `DealerEmbeds.tsx:606` already does, or a 6-second undo toast. For the role select, show a confirm when the change lowers the user's rights or when it is the user's own account.

### 8. Settings fields are not tied to their labels — effort S
`SettingsArea.tsx:419-424` (`Row` renders the label in a `<div>`), so every `Control` (`:482`, `:497`, `:510`) is unlabeled; same in `Settings.tsx:190-218` (`Input`), `Admin.tsx:199-235` (users table: email, role, two checkboxes)
- **Wrong:** about 11 Settings tabs' worth of inputs have no accessible name. Clicking the label text does not focus the field.
- **Fix:** in `Row`, generate `useId()`, render `<label htmlFor={id} className="set-name">`, and pass `id` down to `Control`. In the Admin users table, add `aria-label={`Role of ${u.username}`}` and similar labels for the other controls.

### 9. Overlays (picture zoom) are click-only and not dialogs — effort S
`Desk.tsx:2063`, `Questions.tsx:758` (`div.d-zoom onClick`), `Desk.tsx:1525`, `Questions.tsx:615`, `DeskPictures.tsx:297`, `:590` (`<img onClick>`)
- **Wrong:** you open a zoom by clicking an image, which cannot be focused. The Desk zoom has no Escape handler (Questions has one at :360). There is no `role="dialog"` and focus is not moved. `alt="large"` and `alt="the drawing"` do not describe anything. There is no `overscroll-behavior: contain`.
- **Fix:** one shared `<Zoom>` built on native `<dialog>` with `showModal()`. That gives focus trap, Escape and backdrop for free. The triggers become `<button className="zoom-trigger"><img alt="Drawing, page 2 of 3"/></button>`.

### 10. Visual consistency: one money formatter, a type scale, no external fonts — effort M
`B2BCustomers.tsx:109`, `DealerEmbeds.tsx:114` (`€ ${n.toFixed(2)}` → "€ 1234.50"), `Prices.tsx:50`, `Covers.tsx:31`, `CoverPrice.tsx:22`, `PriceImport.tsx:19` (en-GB → "€ 1,234.50"), `Arrangements.tsx:92` (browser locale); `b2b.html:9-11` (Google Fonts, DM Sans unused)
- **Wrong:** the same amount shows in three formats depending on the page. The studio uses about 17 font sizes (10 / 11 / 11.5 / 12 / 12.5 / 13 / 13.5 / 14 / 15 …) and 9 border-radius values. The B2B portal loads Work Sans from Google: this sends dealer IP addresses to Google, which conflicts with ADR-105/124, and the font is self-hosted anyway.
- **Fix:** add `fmt.ts` with `eur = new Intl.NumberFormat("nl-NL", {style:"currency", currency:"EUR"})` (or the user's locale) and `date = new Intl.DateTimeFormat(…)`, and replace all 7 formatters and the 27 bare `toLocale*String()` calls. Define 5–6 `--fs-*` tokens (12 / 13 / 15 / 17 / 22 / 28) and map the half-pixel sizes onto them. In b2b.html, delete the three Google lines and use the self-hosted `@font-face` from shop.css (it is already imported).

## Full findings (file:line)

### App shell, navigation, roles — apps/web/src/App.tsx, nav.ts, layout.tsx

- App.tsx:224 - no skip link to `<main>` (header + subnav are about 20 tab stops before the content)
- App.tsx:188 - `<main>` has no `id` for a skip target
- App.tsx:776-785 - the Run button is shown to viewers. Only `running` disables it. Hide it or disable it with a reason for non-editors (likely: the API refuses anyway, unverified)
- App.tsx:729-775 - the status strip has up to 8 chips. "Desk: approved" and "approved by X" say the same thing. Merge them into one Desk chip and move catalogue status into Edit details
- App.tsx:717 - the h1 shows the raw model id (e.g. a code). Use the cover's name with the id as secondary text, as `title(m.id)` does in Covers cards
- App.tsx:289-295 - NotAllowed copy has a stray `{""}`, and "This page is for other roles" doesn't name the role. Use: "This page is for editors and admins. Ask an admin for access, or go to your start page."
- App.tsx:235 - `aria-current="true"` on the section links. Use `"page"` only when the current page is the section home. Fine as is, minor
- App.tsx:697-698 - plain "Loading…" text causes layout jumps. Use a skeleton like `.s-skeleton` in the shop
- App.tsx:697, 844 - error `<p>` has no role="alert"
- nav.ts:236-244 - the cover has 7 tabs, plus 11 sub-views (nav.ts:246-265). Too many for a cover-centric UI. See Top 2
- nav.ts:173-207 - Settings has 11 tabs in 5 groups. Editors see only 3 of them, which is fine. Admins: "Selling", "Price rules" and "Publish & versions" overlap with the cover's Price tab. Consider merging Price rules and Publish
- nav.ts:271-276 - the Desk card has its own 4 tabs (Check/Pieces/Correct/History) that partly duplicate the cover's tabs (Pieces, History). Two different structures for the same object. Align the names and order
- App.tsx:241-245 - breadcrumb "Covers / id" shows only on model pages. The Desk card has none, so the way back to a cover from the Desk is only the icon link

### Cover page and prices — CoverPrice.tsx, Covers.tsx

- CoverPrice.tsx:64 - the summary has no price row (Top 2)
- CoverPrice.tsx:19-23 - local `eur` formatter; `when()` uses `toLocaleDateString()` with no locale (Top 10)
- CoverPrice.tsx:46-58 - fetches every `/api/questions` item for each cover page view, then filters on the client. Slow with many questions (performance, not UI, but it shows as "–" for a while)
- Covers.tsx:425-428 - row `onClick` navigates via `location.hash`. The id link inside is fine, but the row needs no click handler, or it should keep middle-click working (it does via the inner `<a>`). Minor
- Covers.tsx:424 - table not virtualized and no `content-visibility: auto`. There are over 166 models, each row with images and chips. Add `content-visibility:auto; contain-intrinsic-size` to rows or cards
- Covers.tsx:540-554 - `alt="product"` / `alt="cover"`. Use `${title(m.id)} — product photo` / `— cover`. The images also need `width`/`height` (CLS)
- Covers.tsx:583-586 - stretch % uses colour only (`bad`/`ok`). Add an icon or the word "high" for colour-blind users
- Covers.tsx:350 - empty state "No covers yet: Covers → New cover." is plain text. Make "New cover" a link or button (editors only)
- Covers.tsx:400-420 - with `?prices` on, the technical columns are hidden silently. No visible toggle label explains the swap (uncertain: there may be a toggle elsewhere)

### Desk / Questions / Workshop

- Desk.tsx:742 - `<li onClick>`, not keyboard-reachable (Top 3)
- Desk.tsx:1212-1224 - single-key shortcuts a/p/u change state (Top 6)
- Desk.tsx:2063 - zoom overlay: div onClick, no Escape, no dialog role, `alt="large"` (Top 9)
- Desk.tsx:1525 - `<img onClick>` opens zoom, not focusable
- Desk.tsx:577-591 - the toast is mounted conditionally with role=status. A live region inserted together with its text is often not announced. Keep the container mounted. The close button shows a bare "×" glyph (it has an aria-label, which is fine)
- Desk.tsx:658 - search input has only a placeholder. Add `aria-label="Search the Desk"` and `type="search"`
- Desk.tsx:1937 - "After sewing: note…" input has only a placeholder
- Desk.tsx:2012 - the reject/remark textarea has only a placeholder, and the long instructions sit inside the placeholder. Move them to a visible hint with `aria-describedby`
- Desk.tsx:766-771 - "ORDER #12" is in all caps, and "ARR" (:796) is an unexplained abbreviation that only has a title. Write "Order 12" and "Arrangement"
- Desk.tsx:798+ - Score chips "G" etc. are single letters with the meaning only in `title`. Not reachable on touch or keyboard
- Desk.tsx:841, Questions.tsx:289 - empty state "Nothing here." says nothing about why or what to do. Use something like "No covers waiting — filters: X. Clear filters"
- Questions.tsx:758 - zoom div onClick (has Escape at :360, but no dialog/focus)
- Questions.tsx:615 - `<img onClick>`
- Workshop.tsx:208 - "Loading…" text only. Fine; consider a skeleton
- Workshop.tsx:590 - bare "…" as a loading indicator with no accessible text

### Settings / Admin

- SettingsArea.tsx:419-424 - the label is a div, so controls are unlabeled (Top 8)
- SettingsArea.tsx:482, 497, 510, 559, 728, 805, 927, 949 - controls without an accessible name
- Settings.tsx:99, 190, 198, 206, 218 - unlabeled param inputs. The name is shown only as `<code>` (the developer key, e.g. `hem.length_mm`), not a human label
- Admin.tsx:199-206 - the email field saves on blur with no saved/error feedback
- Admin.tsx:209-219 - role select is unlabeled and changes instantly (Top 7)
- Admin.tsx:222-240 - checkboxes have only a `title`, no label
- Admin.tsx:129, 333-348, 473, 546, 888, 929, 1363, 1627, 1640 - placeholder-only inputs
- Admin.tsx:1029 - revoke key, no confirm (Top 7)
- Admin.tsx:1426-1433 - discard website draft, no confirm (Top 7)
- Prices.tsx:341-352 - discard price draft, no confirm (Top 7)
- Prices.tsx:311 - placeholder-only input
- studio.css:3558-3565 - `.cms-line input { outline: none }` (the AI-CMS prompt line) has no replacement focus style. Add `.cms-line:focus-within { box-shadow: 0 0 0 2px var(--focus) }`
- B2BCustomers.tsx:262 - `<tr onClick>` expands a company, no keyboard (Top 3)
- B2BCustomers.tsx:548, 642, 649 - unlabeled textarea and inputs
- DealerEmbeds.tsx:243 - `<tr onClick>`, no keyboard; `new Date().toISOString()` "today" is UTC, not local (minor)
- PhotoTest.tsx:62-76, PriceImport.tsx:137, DrawingUpload.tsx:63, DeskProducts.tsx:103, Catalogue.tsx:125, 174, 182 - unlabeled controls (some may be hidden file inputs triggered by a labelled button, uncertain)
- DeskCorrect.tsx:299, 304 - two unlabeled selects inside the sentence "Add a seam to [piece] [axis] [cm]". Add `aria-label` to each
- DeskCorrect.tsx:309, 338, 370, 377, 424, 430, 437, 486 - number fields with `placeholder="cm"` and `type` text. Use `type="number" inputMode="decimal"` with a visible unit suffix (`.with-unit` already exists)
- Arrangements.tsx:856, 886, 1209, 1221, 1229 - unlabeled inputs and selects
- Arrangements.tsx:1099 - `<li onClick>` member select, no keyboard
- OpenSides.tsx:575 - `<g onClick>` for fixed pieces has no key handler (the live pieces have one at :586). Minor, since it only shows "why not"
- SeamEditor.tsx:250, 297, 337, 367 - SVG click/drag editing has no keyboard alternative. The DeskCorrect form covers adding seams, so document that as the alternative (uncertain whether it covers moving seams)
- Configure.tsx:354-378 - studio "Ask for this cover" form: placeholder-only, no autocomplete, phone not `type="tel"`

### Shop (anonymous visitor) — shop/main.tsx, shop.css

- main.tsx:263 - no skip link
- main.tsx:1128-1145 - checkout fields placeholder-only, no autocomplete, phone `type="text"`, country select unlabeled (Top 1)
- main.tsx:585-591 - "match" request form: placeholder-only name/email, no autocomplete
- main.tsx:1182-1186 - submit is disabled until terms are ticked, `fresh` is true and turnstile has loaded, but nothing says why it is disabled. Keep it enabled and show the reason on submit, or add a hint under it
- main.tsx:1189, 1042, 916, 600, 1435 - `s-error` without role="alert" (Top 4)
- main.tsx:580, 1078, 1396 - untranslated literal `"error"` fallback
- main.tsx:1005 - swatch buttons without a name or state (Top 5)
- main.tsx:824 - rain-support chips without `aria-pressed`
- main.tsx:1405-1417 - star rating: `role="radio"` buttons labelled only "★". Add `aria-label={`${n} of 5`}`, give the radiogroup a label, and add arrow-key handling (or use native radio inputs)
- main.tsx:1419 - fit comment textarea placeholder-only
- main.tsx:1424-1431 - file input inside `s-check` label. Fine, but no accepted-size hint or preview
- main.tsx:965-986 - size sliders: no numeric entry. Customers who measured their furniture want to type "212 cm". Add a number input linked to each range. Give the range `aria-valuetext={`${v} cm`}`
- main.tsx:817 - `{busy && <span className="s-busy">…</span>}` has no accessible text. Use `role="status" aria-label={w("loading")}`
- main.tsx:1022-1040 - the price box shows only when `quote && fresh`, so it vanishes during every recalculation (layout jump, and nothing is announced). Keep it mounted, dim it while busy, and add `aria-live="polite"` (the embed does this at configurator.ts:569)
- main.tsx:1028 - hard-coded English "× vent" in a translated page
- main.tsx:1155, 1159 - `target="_blank"` links to terms/returns don't warn that they open a new tab. Add a visually hidden "(opens in new tab)"
- main.tsx:599, 1035, 1183 etc. - "→" appended to every button label (a frontend-design tell, and screen readers read "right arrow"). Wrap it in `<span aria-hidden>`, or drop it
- shop.css:2236-2238 - below 860 px the "How it works" and "FAQ" header links are hidden with no menu to replace them. Only the footer has them (uncertain whether that is intended)
- shop.css:526-532 - field focus uses `outline:none` plus a sand box-shadow at 38% mix. Check its contrast against the background is at least 3:1 (unverified)
- HeroFilm.tsx:99-112 - looping autoplay hero video has no pause control (WCAG 2.2.2 when it plays more than 5 s next to content). Reduced motion is respected. Add a small pause button
- Story.tsx:242-248 - same: looping rain video with no pause. It is not `aria-hidden` like HeroFilm is
- Suggest.tsx:132 - URL input placeholder-only; use `type="url"`

### B2B portal — shop/b2b/main.tsx, b2b.html

- b2b.html:9-11 - Google Fonts preconnect and stylesheet (privacy/ADR conflict; DM Sans unused) (Top 10)
- main.tsx:1403-1426 - tabs are `<button>`s with no `aria-current`/`aria-selected`. Tab state goes into the hash with replaceState, so the Back button does not move between tabs. Use `<a href="#cart">` links and pushState
- main.tsx:828 - catalogue card `button.b-item-head` expands without `aria-expanded`
- main.tsx:830-833 - catalogue `<img>` has no width/height
- main.tsx:821 - loading shown as a bare "…"
- main.tsx:822-870 - no empty state when search or filter matches nothing
- main.tsx:931, 935 - empty `<th />` for the product and actions columns. Give them visually hidden text
- main.tsx:1221 - remove address: no confirm (Top 7)
- main.tsx:400-405, 1248-1253 - address and request fields have no `autoComplete`; country is a free 2-letter text field (`maxLength=2`). Use a select like the one in the checkout
- main.tsx:723, 858 - swatches without name or state (Top 5)
- main.tsx:798 - catalogue search placeholder-only; `type="search"`
- main.tsx:705 - cm number input without label (uncertain: may be inside a label further up)

### Embed — embed/configurator.ts, viewer3d.ts

- configurator.ts - good: labels with `for`, `aria-pressed` on kinds and colours, `aria-live` price, `:focus-visible`. Use it as the reference for shop/main.tsx
- configurator.ts:550 - number fields; confirm `inputmode="decimal"` (minor)

### CSS / visual system — studio.css, shop.css

- studio.css:513, 534, 977 - `transition: all` on `.d-seg-ctl button`, `.d-chips button`, `.d-btn`. List the properties instead
- studio.css - about 17 distinct font sizes, including 10/11/11.5/12.5/13.5 px; 9 border-radius values; 99 raw hex values. Tokenize (Top 10)
- studio.css - small text: 60× 12 px and 19× 11 px. With `--muted` (#636366 on #f2f2f7 is 5.4:1) the contrast passes, but 11 px muted text is hard to read on the Desk on an iPad. Use a 12 px minimum
- studio.css / shop.css - `text-wrap: balance` used once or twice. Add it to h1/h2 globally
- studio.css:1128 - `.d-zoom` has no `overscroll-behavior: contain`
- index.html - good: `color-scheme`, `theme-color` light/dark, self-hosted font
- shop.html - `lang="nl"` is updated at runtime (main.tsx:1591). Fine

### Content and copy

- Sentence-case buttons are used consistently. Good; keep that rather than the guideline's Title Case, which fits the iOS-style studio
- Hints live in `title` attributes (Desk 28×, App 26×, Covers 15×). They are invisible on touch and to keyboard users. Important ones (why a button is disabled, what a score means) should use the existing `<Info>` popover or visible text
- Mixed status vocabulary for the same state: "approved" (chip), "Desk: approved", "approved by X", grade "ok/check" shown as "to check". Pick one set and keep it the same across the Desk, the cover page and the cards
