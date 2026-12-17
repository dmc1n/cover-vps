# Open questions for the owner and the team

One list, kept current. Each question says what the program does meanwhile (the default), so
work does not wait. Answers go into `config/defaults.yaml` (one line each) or a model's
`cover.json`, and are recorded in `docs/DECISIONS.md`.

Last updated: 2026-10-01. Answered today: 22 (balloons). New: 24–27 (balloons under table covers).

## Most important

1. **Is the Blocchi 3D file the sofa your cover fits?** *New:* the SUNS model on 3D Warehouse
   (GLB) fits your cover much better than the STEP we had: top of the cover 88.1 cm above the
   floor (your 88.0), depth 192.8 cm (192.4), hem 659 cm (668). Shall we use the SUNS models
   from now on? The earlier note, for the record: The model is 207 × 170 cm from above
   and 91 cm high; your cover is 197 × 192 cm and 88 cm high, with a hem 38 cm longer. Please
   measure the real sofa: length and depth from above, the length of the straight end, total
   height, height of the top edge at the front middle and at both ends, seat height at the
   front. *Meanwhile:* the Blocchi is calculated from the 3D file as it is.
2. **Skirt height:** now always one height all round (your rule). Should the default be
   automatic (just below the lowest point of the top edge; 23.6 cm on the Blocchi, 41 cm on the
   test chair) or a fixed company height (for example 40 cm for lounge furniture)? And for the
   Blocchi: 40.6 cm as on your cover? *Meanwhile:* automatic; set per model with
   `seams.skirt_height_mm`.
3. **Wall pieces:** where the top edge stands higher than the skirt (the back and sides of a
   chair, the middle of the Blocchi front), the upright part between is now a separate piece
   ("wall"), so the top does not have to wrap over the edge. That means one more seam there. Is
   that how you would make it, or would you rather have the skirt piece go up to the edge on
   that side (a skirt piece with a sloping top edge, still a straight line)? *Meanwhile:* wall
   pieces, from 2 cm higher over at least 30 cm.
4. **Air vents on a low skirt:** a vent needs 5 + 22 cm plus the seam allowance. On the Blocchi
   the automatic skirt is 23.6 cm, too low. Should the vent then cross into the piece above, or
   should the skirt be at least 30 cm high whenever there are vents? *Meanwhile:* a warning.

## Making the cover (M5)

5. **Stitched seams:** seam allowance 15 mm? On both pieces of a seam, or only one? Which seam
   type (flat-felled, overlocked and topstitched, ...)? *Meanwhile:* 15 mm on both pieces.
6. **Hem:** drawcord channel, elastic, or plain? Allowance 50 mm? Hem 5 cm above the floor?
   Where do the cord exits go (2, spread evenly)? *Meanwhile:* drawcord channel, 50 mm, 5 cm,
   2 pen marks.
7. **Air vent pieces:** the hood (extra fabric over the plastic insert): how deep, and what
   shape? The membrane inside: same size as the opening plus the allowance? Do vents go on every
   side (front too), and how far from a vertical seam at least? *Meanwhile:* hood 80 mm deep,
   membrane = opening + allowance, all sides, at least 10 cm from a seam, spread evenly.
8. **Longest piece in one go:** is 3 m right for a skirt piece? *Meanwhile:* 3 m.
9. **Fabric and roll:** your drawing says WeatherMax; the program assumes 100 % acrylic on a
   150 cm roll (148 cm usable). Which fabric and roll width? *Meanwhile:* acrylic, 150 cm.

## The machine (before the first CNC cut)

10. **The CNC table:** make and model, and the M0 test sheets
    (`docs/reports/M0-machine-checklist.md`): which layer names, text or stroked letters, arcs
    or polylines does it take? *Meanwhile:* layers CUT and PEN, text as TEXT, polylines.
11. **First CNC cut:** which piece and which fabric? A small piece first (the chair) is the
    quickest check of sizes.

## Water and tents

12. **Minimum slope** for water to run off (5° assumed), and the **balloon or frame** size for
    tables. *Meanwhile:* 5°, balloon automatic.
13. The Blocchi: the flat band on top of the back cushions holds water (about 0.11 m²) on the 3D
    model. Does your cover have that band flat, or does it slope?

## The web app (M6)

14. **Cloudflare:** an account for the tunnel and the login (Cloudflare Access), and who gets
    access (e-mail addresses or your company domain). *Meanwhile:* the app runs on the server,
    reachable over SSH only.
15. **Who uses it:** only you, or also colleagues? Do they need their own logins?

## Families and catalogue (M7)

16. **Families:** which furniture families do you have (lounge sofas, dining chairs, sun
    loungers, tables, ...) and a few models of each as 3D files?

## Fabric test (M8)

17. **Swatch test:** can you cut and weld the swatches from `docs/CALIBRATION.md` when we get
    there?

## The SUNS catalogue (new, 1 October)

18. **Seam layout per family:** sofas and chairs need seams along their folds (the top
    stretches 8–35 % in one piece). For each kind (lounge sofa, lounge chair, dining chair,
    lounger), where do you put the seams? For example "a band along the top of the back, 30 cm
    wide; the arm tops as separate pieces; a seam along the front edge of the seat". One
    drawing per family, like your Blocchi drawing, is enough. *Meanwhile:* the program's own
    proposals (`cover improve`), which halve the stretch but do not reach 2 %.
19. **Round tables of 150–170 cm** are wider than the roll (148 cm) in one piece. Split along
    the diameter, or a round middle piece with a ring round it? *Meanwhile:* reported.
20. **44 SUNS products need a 3D Warehouse login** to download (list in
    `~/suns/needs_login.txt` on the server). A login for the program, or will you download them
    once (the GLB, "Download → glTF")?
21. **Sets** (99 entries: lounge sets, dining sets): a cover per product in the set (the
    products are also in the catalogue on their own), or covers for whole sets too?
    *Meanwhile:* single products only.
22. *Answered 1 Oct: balloons, under every table cover; the owner uploads the 3D model of the
    balloons and the AI proposes how many per table (questions 24–27).* **Tables: balloon or frame?** A ridge frame (a gable-roof cover) is now possible
    (`hull.support: frame`). On the test tables the balloon was as good or better. Which do you
    use? *Meanwhile:* balloon.
23. **Vents on low skirts** (question 4 again, with numbers): on almost all SUNS seating the
    skirt is 15–24 cm and the vents (28.5 cm with allowance) do not fit. Raise the skirt to at
    least 30 cm when there are vents, put vents on the back only, or make them smaller?


## Balloons under table covers (new, 1 October)

24. *Answered: one size, as the model.* **Balloon sizes:** one size or several? Diameter and height when inflated (the 3D model will
    show the shape; is it at the pressure you use)?
25. *Answered: a 340 cm table usually gets 3 to 4.* **Placement:** is there a largest distance between balloons, or from a balloon to the table
    edge, before the fabric sags and holds water? Do they lie loose on the table top or are they
    fixed (straps, a pocket sewn into the cover)?
26. *Answered: between balloons the fabric runs straight; the slope is round the balloons.* **Slope:** is 5° enough for the fabric between balloons, or what slope do you see on a good
    cover?
27. *Answered: every table gets at least one balloon.* **Round and square tables:** always one balloon in the middle for small tables (up to which
    size)?

## From the owner's 115 drawings (new, 1 October; docs/reports/DRAWINGS-2026-10-01.md)

28. *Explained to the owner, 1 Oct; waiting for the answer.* **Bottom band on box covers:** your drawings have a separate band at the bottom (17 to 20
    cm). Should the box covers get one too (one more piece, a straight seam all round)?
29. *Answered 1 Oct: one per metre, at least one on each side (built).* **Air pockets:** your drawings place about one per 170 cm, high on the cover; the rule you
    gave on 30 September is one per metre, 5 cm above the bottom edge. Which one is right now?
30. *Answered 1 Oct: the top may be several pieces; no roll wider than 150 cm.* **Round tables of 240 cm** (R1) are wider than the 150 cm roll: is the top disc made of
    several pieces, or is that fabric on a wider roll?

## Chairs under table covers (new, 1 October)

31. *Answered 1 Oct: the same as dining chairs, 87 cm; a low dining table gets the same cover as a dining table.* **Chair height for low dining tables** (68 to 70 cm, e.g. Basta low dining): how high do
    the chairs reach? *Meanwhile:* 85 cm.
32. *Answered 1 Oct: 123 cm, as R5, R6, R10.* **Chair height for low bar tables** (95 to 101 cm, e.g. Basta low bar): how high? *Meanwhile:*
    110 cm.
33. *Answered 1 Oct: yes, 87 cm for every dining table.* **Dining tables outside 74 to 77 cm** (Monte Vari 81 cm in the 3D file, Savona and Sorolo
    71 to 73 cm): also 87 cm high? *Meanwhile:* yes, every table named dining table.
34. *Answered 1 Oct: yes, chair space all round (R1 is for a 170 cm table).* **Round dining tables:** chairs stand all round a round table. Chair space of 33 cm all
    round (a 174 cm table gets a 240 cm cover, like your R1)?
35. *Answered 1 Oct: a short side must have a vent (built: centred, closer to the seams).*
    **Short sides:** a 34 cm side has no room for a vent with 10 cm from each seam.
28. *Answered 1 Oct: the band at the bottom is the strap or rope round the edge that the
    customer tightens.* See the follow-up in the reply: does the hem channel do the same?

## For the morning of 2 October (collected overnight)

36. **Logo on the air vents:** how big is the logo, and where on the hood? *Meanwhile:* a pen
    frame of 12 × 4 cm marked LOGO in the middle of the hood's front.
37. **Mirrored drawings** (L1 & L5, L2 & L6, …): one file stands for a cover and its mirror
    image. Should the program make the mirrored cover as a second model with its own cut file?
38. **The 3D files of your drawings:** the drawings were made in a CAD program. Do you still have
    the 3D files (STEP)? Then every cover can be taken over exactly, including the 17 curved and
    special ones the program cannot rebuild from the views (S24, S44, C26, …).
39. **Mail server:** for invitations, password links, approval requests and alerts we need an
    SMTP account (server, port, user name, password, sender address, for example
    noreply@s2dio.industries). Enter it on the admin page (Mail and address) or send it to me.
40. **Backup outside the server:** the nightly backup is on the same disk as the data. Where
    should a second copy go (a Hetzner Storage Box, Cloudflare R2, your own NAS)?
41. **SSH keys:** everyone, also root, logs in to the server with a password. Make an SSH key
    for each of you (I explain how) so passwords and root login can be switched off.
42. **Reboot:** a new kernel waits; the server needs one reboot (about a minute; the app and
    https start by themselves). When suits you?
    **Answered 2 Oct 2026:** rebooted at 14:30 on the owner's word; everything came back.
43. **The other users** (Rens, Patrick, Ed, Marcel, Jeffery, Kevin, Willard): e-mail addresses,
    role (viewer, editor, admin), and who may approve.
44. **Releases:** from tomorrow every version that goes live gets a number (v1.0, v1.1, …) and
    going back is one command (docs/handbook/server.md). Agree?
    **Answered 2 Oct 2026:** yes; v1.0.0 is live (ADR-053).
41b. **SSH over the internet** is closed since 2 Oct 2026 (Tailscale only), so the password
    risk of 41 is much smaller; switching off passwords and root login is still advised.
45. **Very low tables** (the Conico small, 25 cm): an air vent of at least 10 cm does not fit
    in the side of the cover. Leave the vent out, put it in the top, or make it smaller there?
46. **Round tables** (Sorrento, the Conico tables): their cover is now a box with a roof over a
    balloon. Should a round table get a round cover (a band and a round top, as your R
    drawings), or is the box fine?
47. **One piece with a fold instead of a seam on top** (docs/plans/fewer-top-pieces.md): where
    neighbouring faces of the top lie flat together on the roll, cut them as one piece with a
    fold line in pen, so there is no seam on top. Should this be the default for every cover, or
    only where you ask (as now for the Lucia)? As default it also joins the Kota's back strip to
    its slope.
    **Answered 2 Oct 2026:** only where the owner asks (`seams.fold_merge` off by default, on per
    model).
48. **Minimum piece width:** no piece narrower than 10 cm (now there are pieces of 3 to 8 cm on
    21 SUNS models). Is 10 cm right?
    **Answered 2 Oct 2026:** to be learned from our analyses; 10 cm for now (marked to confirm).
49. **Roll width:** Sunbrella Coverlast is 152 cm wide (Dickson). The program uses 148 cm
    usable (`roll.usable_width_mm`, from the 150 cm you named earlier). Is 148 still right, or
    150 of the 152?
50. **The hem cord in the drape:** is the bottom drawcord pulled tight when the cover is on (the
    bottom edge pulled in under the furniture), or does the cover hang loose? The drape
    simulation leaves it loose for now.
51. **Coverlast's stretch:** Dickson publishes no elongation. The rest of the fabric data is
    known: 250 g/m², 152 cm wide, tensile 195/104 daN per 5 cm. Can Vyva or Dickson give the
    elongation at a working load (for example at 10 % of the break load), lengthways and
    across? Otherwise the 1 kg strip test on Monday.
52. **Webshop prices** (`quote.*`, now placeholders): the purchase price of Coverlast per metre,
    sewing minutes (per cover, per piece, per metre of seam, per vent) and the hourly rate, the
    parts (vent, cord per metre, balloon), and the markup. Until then the price shows as
    "indicative".
53. **Which webshop** (Shopify, WooCommerce, …) and its address(es), for the iframe and an API
    key.
54. **Colours** to offer in the configurator (now Charcoal, Navy, Light Grey, Taupe).
55. **Who gets the customers' requests** (now rick@s2dio.industries)?
56. **Should customers see the pieces and the fabric**, or only the 3D view and the price?

57. **Allowed size band for an existing cover** (docs/plans/hosting-scale-and-matching.md): how
    much larger than the furniture may it be and still count as a good fit (e.g. +4 cm in
    length and depth, +3 cm in height)? Is anything smaller ever acceptable?
58. **Off-the-shelf covers:** which of the 302 are sold as they are, at what price, and with
    what delivery time against custom?
59. **The shop's domain on Cloudflare** (DNS) and an API token for Pages, Workers, KV and R2.
    Found on 5 Oct: suns.nu's DNS is at Bunny (coco/kiki.bunny.net), registered at my.host;
    only covers.suns.nu is visible (no website or mail on suns.nu itself). Choose:
    (a) move suns.nu's name servers to Cloudflare (first export every record from Bunny DNS);
    (b) a separate shop domain, fully on Cloudflare;
    (c) stay on Bunny (Bunny also has a CDN and edge scripts).
    The shop's name and domain (question 53) decide which.
60. **GPU on demand:** Modal or RunPod, and a monthly cap (e.g. €50)?
61. **The fit question** by mail two weeks after delivery, with an optional photo: OK?
62. **The website's brand name and domain** (ADR-066): the website is another brand on its own
    domain, on Cloudflare. Which name and domain, and is there a Cloudflare account? I need an
    API token with Workers (edit) for that account, and the domain added as a zone.
63. **SUNS names on the other website:** the match shows covers from the SUNS range by name
    ("SUNS 2 Seater Evora alu fits you for 100 %"). Keep the names, show them as "our model
    for …", or show only the sizes?
    **Answered (owner, 5 Oct 2026): the SUNS names may be shown on the website.**

64. **S45, which size is right?** The drawing writes "[152.4] Length 141.1in circumference".
    141.1 in is 358.4 cm round the top; with the drawn kidney shape that makes it 125.8 cm
    long, not 152.4. The 3D view on the same drawing agrees with 358.4 (the program fitted the
    view: a match at exactly the isometric angle). The cover now follows 358.4 cm round,
    125.8 cm long, 45 cm high, 4 vents. Is that right, or is it 152.4 cm long (then 434 cm
    round)?
65. **The night of 5 October** (answered by the owner, 5 Oct 2026):
    - build phases 1–4 of docs/plans/drawings-own-reading.md;
    - a vent count on a drawing always wins over the rule;
    - a better cover replaces the old one live, with a mail saying what was replaced;
    - re-export all drawing covers;
    - about €50 for paid calls;
    - release when all tests are green;
    - Rens, Rick and Wouter may approve covers at the drawing desk.
66. **Vent position on the drawings:** many drawings write "4 Air Pockets at Middle" or "at
    Top" (R1–R3). The rule from 1 October puts every vent 5 cm above the lower edge. Does the
    drawing's position win here too, as the number now does?
67. **Learning, simplicity and two questions** (mailed to Wouter Bekkers on 6 Oct 2026, at the
    owner's request; working on with the current system until the answers come):
    - lessons today only steer the AI's advice, not the geometry;
    - the proposal: two routes (2D drawing → cover; 3D cover surface → cover), the rest on
      request only.
    - Q1 (seams): a reference set of 10–20 good covers with their seams, the seam rules in
      writing, and structured seam feedback at the Desk.
    - Q2 (2D drawings): the STEP behind each drawing, or a fixed drawing standard; a test set of
      20 drawings with the right answer; structured feedback.
68. **A real search by image for "start from a photo"** (ADR-092; asked 7 Oct 2026). Gemini
    can only search the web by words, so a SUNS or other less famous brand is rarely found from
    a photo alone; Google Lens finds it because it searches by image. Google Cloud Vision "web
    detection" (the engine behind Lens's visual matches) is built in and switched off. To turn it
    on: in the Google Cloud project of the Gemini key, enable the "Cloud Vision API" and create an
    API key restricted to it; put it in deploy/.env as `GOOGLE_VISION_API_KEY`, and set
    `suggest.reverse_search: true`. **Cost:** the first 1000 photos a month free, then $3.50 per
    1000 (about €0.0033 a photo); at 10 suggestions a day: free. (Alternative: SerpAPI's Google
    Lens, $75 a month for 5000 searches; not needed if Cloud Vision is allowed.) Shall we?
69. **Arrangement covers that follow the pieces** (ADR-095; asked 7 Oct 2026; pictures in
    out/arrangements/compare/). The Portofino corner is now an L with a sharp inner corner, 9
    pieces, all on the roll. Three points:
    - where the chaise longue's long slope meets the sofa's shorter one, the chaise's inner
      wall continues up as a step (up to about 27 cm at the sofa's front, nothing at the back).
      Is that right, or should the two tops blend into one surface there?
    - each piece is covered as its rectangle seen from above (a rounded arm is covered square).
      Good enough for arrangements?
    - the tops slope only down to each piece's front (no diagonal seams on top). Should a piece
      with high arms also slope down to its sides (`arrange.top_slopes: any`)?
    **Answered (owner, 7 Oct 2026):** the step is good; a rectangle per piece is fine; an
    arrangement gets one cover over the whole (not zipped covers). Side slopes not asked: stays
    `front`.
    **Answered (Rens, 15 Oct 2026, Questions #59):** "ja, ook naar de zijkanten":
    `arrange.side_slopes: true` (ADR-095's side-slopes note); to outside sides only, the wall kept.
70. **Prices & costing** (ADR-098, docs/plans/prices-costing.md; asked 8 Oct 2026). Everything
    on Admin → Prices & costing is a placeholder until you fill it in; please give (or type in
    and publish yourself):
    - **Exchange rate:** rupiah per euro (now 18,500) and from which date.
    - **Fabric:** Coverlast purchase price per metre and its currency (now € 24.50), roll width
      (now 1500 mm), cutting waste (now 12.5 %); other fabrics/qualities with their colours.
    - **Components** (price and currency): vent set (€ 3.75), drawcord per m (€ 0.65), elastic
      per m (€ 0.85), balloon (€ 14.50), frame (€ 64.50); anything else per cover (labels,
      thread, bags)?
    - **Labour:** hourly rate and currency (now € 42.50 / h), minutes for cutting setup (12.5),
      per piece (6.5), per metre of seam (2.5), per vent (9.5), per metre of hem (1.75),
      packing (6.5).
    - **B2C:** markup or margin and % (now markup 87.5 %), rounding (now up to .95, incl. VAT),
      VAT 21 %; shipping per cover (€ 18.50), duties (12.5 % of cost + shipping), packaging
      (€ 2.75).
    - **B2B:** markup or margin and % (now markup 45 %), rounding (whole euros, ex VAT);
      shipping (€ 9.50), duties (12.5 %), packaging (€ 2.75); fixed prices for Sunsit?
    - Is the markup on cost + extra costs (now) or on the cost price only? Are balloons and the
      frame always sold separately (now), or part of some covers?
    - **Odoo (step 2):** the URL and database name, an API user + key, the Odoo version
      (Community/Enterprise), the installed apps (Sales, Purchase, MRP, Inventory, Accounting,
      multi-currency) and the company currency.
71. *Answered 9 Oct 2026: **yes**, (a). The 7 Oct remark was about vents drawn inside the
    fabric (the 3D bug), not the front walls; `features.vent_inner_walls: true` is the default
    (ADR-110, ADR-093 superseded).* **Air vents on the front (inner) walls of L, U and C covers?** (ADR-101; asked 8 Oct 2026,
    Rens's rejections, group A.) On 7 Oct (C23) the rule became "never a vent on an inner wall"
    (ADR-093). On 8 Oct Rens circled exactly those walls on 30 covers (C1–C31, S33, L4, the
    L4/L8 mirror, the Portofino corner): "per back panel move one vent to the front, at the
    circles". The drawings' own arrows point there too (C2). Was the 7 Oct remark about vents
    drawn *inside the fabric* (the 3D bug of ADR-088), or about the front walls? Options:
    (a) Rens is right: `features.vent_inner_walls: true` for all covers (one line), the staged
    covers in out/rejections/A go live; (b) keep ADR-093: the vents stay on the outer walls, the
    back walls get one each and the rest goes to the ends; (c) per cover only where Rens asked.
    Also see 66: R1–R3 staged with the vents at the top of the band (`features.vent_align: top`).

73. **The consumer shop goes public** (ADR-103, docs/handbook/webshop.md; asked 8 Oct 2026).
    The shop at shop.s2dio.living answers everyone already; before you announce it:
    - **Legal texts:** terms, privacy, returns, cookies, contact and warranty are drafts marked
      "CONCEPT — TER GOEDKEURING" (`config/shop_legal.json`). Please have them read (a lawyer or
      a service such as Thuiswinkel/Juridisch Loket), then publish your own text per page in the
      Website (AI) tab, e.g. "vervang legal.terms.nl door: …". Choices in them to confirm: the
      delivery promise (30 days late → cancel), a warranty of your own on seams and fabric,
      keeping order data 7 years, size requests 12 months.
    - **Company details** (Shop settings → company; they fill the legal pages, the footer and
      Google's data): trade name and legal name, address, KvK, VAT number, e-mail, phone.
    - **Covers from the range:** a cover chosen from our standard range (the match) has, by law,
      14 days to change one's mind (only made-to-measure is exempt); the checkout says so. Is that
      acceptable, or should the shop sell only made-to-measure (every cover cut to the
      customer's sizes)?
    - **Delivery prices per country** (Shop settings → shipping): now unset, so the checkout adds
      € 0. Which countries, and what does delivery cost incl. VAT? (The price set's B2C shipping
      € 18.50 is a cost line inside the cover's price; the per-country delivery is charged on top.
      Keep both, or one?)
    - **Mollie live:** there is no Mollie key on the live studio, so orders wait for payment by
      hand. To go live: finish the Mollie account (KvK, bank account, website
      shop.s2dio.living, a few days' check), make a test order with the **test** key
      (`test_…`, Shop settings → payment; the checkout then says "testbetalingen"), then replace
      it with the **live** key (`live_…`). Also set the webhook-reachable domain (it is:
      shop.s2dio.living). Bank transfer stays as the fallback: keep it?
    - **Indicative prices:** the price set is still "indicative"; every price says so. Switch it
      off by publishing a set without it (Prices & costing) when the prices are final.
    - **Bot protection:** honeypot + rate limits now. Do you want Cloudflare Turnstile (free;
      a site key and secret from the Cloudflare dashboard into deploy/.env as
      `TURNSTILE_SITE_KEY` / `TURNSTILE_SECRET_KEY`)?
    - **Fonts:** they load from Google Fonts (Google sees the visitor's address; German courts
      have fined this). Self-host them (recommended; no cost)?
    - **Go-live date**, and whether `home_story` (the scroll story) goes on before or after it.
    - **The sharing picture** (`/brand/og-shop.png`) is a simple placeholder; a photo of a real
      cover (1200×630) can replace it (Shop settings → `og_image`).

72. **The B2B shop** (ADR-104, docs/handbook/b2b.md; asked 8 Oct 2026). It is built at `/b2b`
    with logins, prices ex VAT from the B2B price list and orders on account. Please tell us:
    - **Payment terms:** how many days for the invoice (now 30)? The same for every company or
      per company? Who sends the invoices (Odoo)?
    - **Who may order:** may everyone with a login at a dealer order, or do some only look at
      prices (a "buyer" and a "viewer" role)?
    - **Minimum order:** is there one (now none), per order or per year?
    - **Delivery costs for B2B:** in the price (the B2B channel's shipping, € 9.50 per cover now)
      or a line per order on top (B2B settings, now € 0)? Free from some amount?
    - **Configurator for dealers:** may they order custom sizes, or only the fixed catalogue
      covers? Should a custom cover wait for our approval before production?
    - **Into production:** an order on account goes into production at once now (like a paid
      consumer order). Or only after a colleague confirms it?
    - **VAT:** which companies get reverse charge? Check VAT numbers in VIES automatically?
    - **The address:** `/b2b` on the shop's domain (now) or its own domain (e.g.
      trade.s2dio.living)?
    - **Online payment for B2B:** wanted later (Mollie), or always on account?
    - **Prices:** the B2B markup (45 %); one list for all dealers, or fixed prices per dealer
      (both possible now)?

74. **"Google Vision recognises my photo badly, Lens finds it 100 %"** (ADR-112; asked 9 Oct
    2026). Fixed for photos that are on the web (shop pictures, mood pictures: 12 of 15 test
    photos now find the right SUNS product, was 2; no wrong brand any more). A photo taken at
    home is still found only when a similar picture is online (1 of 4), because Cloud Vision
    searches the web's pictures, while Lens also searches Google's *product* index. Options for
    Lens quality (nothing signed up; the photo test in Admin shows which step fails):
    - **A. Keep it as it is** (€0.03 a suggestion; the customer checks the sizes anyway).
    - **B. Google Vision Product Search over our own catalogue** (recommended to try first): we
      upload the product photos of the furniture we make covers for (SUNS first, ~300 products,
      a few photos each) once; a customer's photo is then matched against *our* products, with
      their name and our own sizes. Cost (to confirm on Google's price page): a few dollars per
      1000 queries (≈ €0.004 a photo) plus a small monthly fee for the stored product photos.
      About a day's work. Note: Google lists Product Search as legacy (no
      new features); it still runs. Shall we build it?
    - **C. SerpAPI's Google Lens** (the real Lens results, product index included): about $75 a
      month for 5000 searches (to confirm). Third party between us and Google;
      the customer's photo goes to them too (privacy text to adapt).
    - **D. Our own matching**: an image embedding (e.g. CLIP / SigLIP on our server) of our
      catalogue photos, nearest neighbour for the customer's photo; no fee per photo, a few
      days' work, quality to measure.

**The website for AI agents, phase 1** (ADR-139, docs/handbook/agent-api.md; asked 14 Oct
2026). Built on the preview only. To decide:
- **The measuring texts** (`config/agent_kinds.json`, shown at /measure and in /api/v2/kinds):
  drafted from the configurator's fields. Right as written? Anything to add per kind?
- **Left and right of a corner sofa:** the API takes `left_right` "as the maker names it"
  (SUNS: "corner set left"). How do we explain to a customer which hand theirs is?
- **Made-to-measure lead time:** what may the API say (Settings → Website & API keys, per
  language)? Empty now: "confirmed after the order".
- **Delivery promise:** on the live shop `stock_delivery_note` is empty, so the API states no
  delivery for existing covers there (the preview's "ordered today, delivered tomorrow" is only
  in the shop's own pages). Set it for live when it is true?
- **Matching in learning mode:** the shop asks a colleague to confirm an existing-cover match
  (shadow); the API answers at once with a note "our team still confirms…". Agree, or only
  made to measure until matching is on auto?
- **Daybeds** are measured like a flat lounger (at most 120 cm wide); a wider daybed is refused
  with "ask us". Fine?
- **Partner keys:** for whom (garden centres, SUNS dealers, AI platforms)? Are 600/h,
  5,000/day, 20 photos and €1 of AI a day per key right?
- **Live:** your go to switch it on for shop.s2dio.living (two switches, handbook).
- **Phase 2 (MCP server)** next, or first see who uses the API?

**Security audit run-1** (ADR-171, 10 Dec 2026). The fixes are on main; the release is yours.
Both questions are also in the studio's Questions tab:
- **#131 The weekly Claude round and releases.** The round reads web pages and advisories and
  releases "urgent security fixes" without a person approving that change. A: keep it as it
  is. **B (recommended): it proposes and builds on a branch; it goes live only after your OK.**
  C: it only reports.
- **#132 A service user without docker rights.** The app and the rounds run as `dev`, which is
  in the docker group (root-equivalent). A (recommended): plan a separate user `cover` with
  ProtectHome. B: leave it. C: first take only `dev` out of the docker group.

**Review round 10 Dec 2026** (five review agents with the newly installed skills; all reports in
docs/reviews/2026-12-10/, combined in SUMMARY.md). Also in the studio's Questions tab:
- **#133 A bigger cover, a lower price?** The roll layout makes some bigger sizes cheaper (a round
  set 218 → 219 cm: €1,697.95 → €1,559.95 through a float bug that gets fixed anyway; a corner sofa
  150 → 151 cm €61 cheaper even without it). A: allowed. **B (recommended): a quote never drops when
  a size grows.**
- **#134 What gets fixed?** **A (recommended): batch 1 (wrong prices, crashes, lost data) + the
  small security items on ai/ branches, merged when green; the release stays yours.** B: batch 1
  only. C: report only.
  → **Answered 10 Dec 2026 (Rick, in chat): A.** In progress on ai/ branches.
- **#135 hypothesis as a dev dependency** to keep the property tests. **A (recommended): yes.** B: no.

**Update 17 Dec 2026 (ADR-190, Rick):** the wash/info label now goes at the back, in the
vertical seam at its right end seen from the back, 10 cm above the hem line, with the
instruction manual 10 cm above it. Still to confirm: the label's size (assumed 5 × 10 cm) and
the manual's (assumed 10 × 15 cm). The points below are about ADR-184's front place.

**Sewn-in label on the cut pieces** (ADR-184, 11 Dec 2026, Rens via Rick; on branch
ai/sew-in-label, not released). For Rens, to confirm (not yet in the studio's Questions tab:
the main session adds it):
- **Size** of the LABEL rectangle: assumed 5 × 2.5 cm (W × H).
- **Inset**: the label's right side 5 cm in from the front's right seam or corner.
- **Rounded corners / round covers**: the front ends where the bottom edge turns 45 degrees
  away from straight ahead (C27's rounded arm: 28 cm in from the side; a kamado's front-right
  facet). Or rather where the straight front ends and the rounding starts?
- **A wing angled back 45 degrees** (S25) counts as front: the label goes on the wing's end, the
  cover's right corner seen from the front. A side angled back more (S21) does not: the label
  then sits at the front piece's end, 43 cm in from the cover's side.
- **Rollout**: every cover's cut.dxf changes (pen only); approved covers go back to the Desk
  after a re-export. Release with it on and re-export in batches, or keep `features.sew_label`
  off until then?
