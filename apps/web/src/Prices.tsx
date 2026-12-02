import { Icon, IconButton, IconLink, Info, StatusChip } from "./icons";
import { useUnsaved } from "./unsaved";
import { ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import {
  ChannelKey,
  ChannelPrice,
  Costing,
  CostingProducts,
  CostLine,
  Currency,
  PriceCheck,
  PriceMove,
  prices,
  PriceSet,
  PricesState,
  PriceVersion,
} from "./api";
import { PriceImport } from "./PriceImport";

// Prices & costing (ADR-098): materials, labour, the fixed exchange rate, the extra costs and
// the price lists per channel, the costing of every cover. Admins edit a draft, preview which
// prices move, then publish (every version kept, with a rollback); editors look.
//
// Every tab says what it is for and what to fill in; every field has its unit, a one-line help
// and a "placeholder" mark while it still holds the documented default ("to confirm" in
// config/defaults.yaml). Live examples beside the settings cost one real cover with the numbers
// as they are typed (POST /api/prices/check), so the owner sees what a number does.

// Since ADR-126 these are three tabs of Settings → Prices & costs (#/settings/<tab>): Costs
// (materials, labour, the exchange rate), Price rules (per channel; the accessories' fixed
// prices; a configurator product's costing) and Publish & versions (the draft, preview, publish,
// the versions, the Excel import). What belongs to one cover (its costing, its prices, its fixed
// price) is on that cover's own Price & shop tab (CoverPrice.tsx).
type Sub = "costs" | "pricing" | "publish";
const SUBS: Sub[] = ["costs", "pricing", "publish"];
const CHANNELS: ChannelKey[] = ["b2c", "b2b"];
const ROUNDING_LABEL: Record<string, string> = {
  none: "none (cents)",
  "0.01": "cents",
  "0.95": "up to .95",
  "0.99": "up to .99",
  "0.90": "up to .90",
  "1": "whole euros",
  "5": "up to 5 euros",
  "10": "up to 10 euros",
};
const BUILT_IN = ["vent_set", "cord", "elastic", "balloon", "frame"];
const EXAMPLE_KEY = "prices.example";
const eur = (x: number) =>
  `€ ${x.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const idr = (x: number) => `Rp ${Math.round(x).toLocaleString("en-GB")}`;
const num = (x: number | undefined, digits = 1) =>
  (x ?? 0).toLocaleString("en-GB", { maximumFractionDigits: digits });
const money = (x: number, c: Currency) => (c === "IDR" ? idr(x) : eur(x));
const when = (t: number) => new Date(t * 1000).toLocaleString();

// What each built-in line is, in the workshop, with a realistic example.
const COMPONENT_HELP: Record<string, string> = {
  vent_set:
    "One set per air vent: the plastic insert that keeps it open, the membrane, the logo. Example € 3.75; a cover with 4 vents uses 4 sets.",
  cord: "Drawcord in the hem channel, per metre: the hem's length plus a piece to tie. Example € 0.65/m.",
  elastic:
    "Only for covers with an elastic hem instead of a cord, per metre of hem. Example € 0.85/m.",
  balloon:
    "Goes under a table cover so rain runs off. Not in the cover's cost price: sold next to the cover at its own price (Price rules). Example € 14.50.",
  frame:
    "A gabled frame under a table cover, like the balloon; sold next to the cover. Example € 64.50.",
};
const OPERATION_HELP: Record<string, string> = {
  cut_setup:
    "Once per cover: fetch the roll, load the cut file, lay the fabric on the cutting table. Example 12.5 min.",
  piece:
    "For every piece cut: cutting, pen marks, sorting, handling. Example 6.5 min; 8 pieces = 52 min.",
  seam: "Double stitching, per metre of seam (each seam counted once). Example 2.5 min/m; 12 m of seam = 30 min.",
  vent: "Per air vent: cut the opening, sew the hood, fit the insert and the logo. Example 9.5 min.",
  hem: "Per metre of hem: sewing the hem with its cord channel and threading the cord. Example 1.75 min/m.",
  pack: "Once per cover: folding, bagging and boxing. Example 6.5 min.",
};

export function Prices({
  canEdit,
  sub: subIn = "costs",
}: {
  canEdit: boolean;
  sub?: string;
}) {
  const [state, setState] = useState<PricesState | null>(null);
  const [doc, setDoc] = useState<PriceSet | null>(null);
  const [dirty, setDirty] = useState(false);
  const sub: Sub = SUBS.includes(subIn as Sub) ? (subIn as Sub) : "costs";
  const [msg, setMsg] = useState("");
  const [errors, setErrors] = useState<string[]>([]);
  const [moves, setMoves] = useState<{
    rows: PriceMove[];
    changed: number;
    total: number;
  } | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [products, setProducts] = useState<CostingProducts | null>(null);
  const [example, setExampleState] = useState("");
  const [check, setCheck] = useState<PriceCheck | null>(null);
  const load = useCallback(() => {
    prices
      .state()
      .then((s) => {
        setState(s);
        setDoc(structuredClone(s.draft?.data ?? s.current));
        setErrors(s.draft_errors);
        setDirty(false);
        if (s.draft?.note) setNote(s.draft.note); // an import's "Imported from …" (ADR-113)
      })
      .catch((e) => setMsg(String(e)));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    prices
      .products()
      .then((p) => {
        setProducts(p);
        let saved = "";
        try {
          saved = localStorage.getItem(EXAMPLE_KEY) ?? "";
        } catch {
          saved = "";
        }
        const ids = new Set(p.models.map((m) => m.id));
        setExampleState(
          ids.has(saved) ? saved : (p.example ?? p.models[0]?.id ?? ""),
        );
      })
      .catch(() => setProducts(null));
  }, []);
  // the numbers as they are now (typed, not saved): placeholders and the example's costing
  useEffect(() => {
    if (!doc) return;
    const t = setTimeout(() => {
      prices
        .check(doc, example ? { model: example } : {})
        .then(setCheck)
        .catch(() => setCheck(null));
    }, 300);
    return () => clearTimeout(t);
  }, [doc, example]);
  // leaving with numbers not saved as a draft asks first; the three price tabs keep them
  useUnsaved(
    "prices",
    dirty,
    "#/settings/costs|#/settings/pricing|#/settings/publish",
  );
  if (!state || !doc) return <p className="muted">{msg || "Loading…"}</p>;
  const edit = canEdit && state.can_edit;
  const update = (fn: (d: PriceSet) => void) => {
    const copy = structuredClone(doc);
    fn(copy);
    setDoc(copy);
    setDirty(true);
    setMoves(null);
  };
  const setExample = (id: string) => {
    setExampleState(id);
    try {
      localStorage.setItem(EXAMPLE_KEY, id);
    } catch {
      // a private window: the choice lasts until the page is closed
    }
  };
  const rate = doc.exchange.idr_per_eur || 1;
  const ph = new Set(check?.placeholders ?? state.placeholders);
  const phTotal = check?.placeholder_total ?? state.placeholder_total;
  const ctx: Ctx = {
    doc,
    update,
    edit,
    state,
    rate,
    ph,
    confirm: (id) =>
      update((d) => void (d.confirmed = [...(d.confirmed ?? []), id])),
    ex: check?.costing ?? null,
    exError: check?.errors.length
      ? "These numbers cannot be used yet: " + check.errors.join("; ")
      : (check?.costing_error ?? ""),
    products,
    example,
    setExample,
  };
  const run = async (what: () => Promise<void>) => {
    setBusy(true);
    setMsg("");
    try {
      await what();
    } catch (e) {
      setMsg(String(e));
    } finally {
      setBusy(false);
    }
  };
  const saveDraft = async () => {
    // `since`: the draft this page loaded; a newer one (a price set on a cover's page, an
    // import) is not overwritten (409) — load it again first (ADR-126)
    const r = await prices.saveDraft(doc, state.revision);
    setErrors(r.errors);
    setDirty(false);
    setState({
      ...state,
      draft: r.draft,
      draft_errors: r.errors,
      revision: r.revision,
    });
    // the draft this page wrote: Publish publishes exactly this one (never a newer one)
    return { errors: r.errors, revision: r.revision };
  };
  const pub = state.published;
  const shownErrors = dirty && check ? check.errors : errors;
  return (
    <div className="prices">
      <section className="card prices-bar">
        <Info label="About prices and costs">
          <p>
            The configurator, the shop and every costing use the published
            version.
          </p>
          {edit && (
            <p>
              Change numbers, save them as a draft, look at which prices move,
              then publish.
            </p>
          )}
          <p>
            A cover's own cost, prices and fixed price: open the cover →{" "}
            <i>Price &amp; shop</i>, or switch on <i>Prices</i> on{" "}
            <a href="#/covers/all?prices=1">All covers</a>.
          </p>
        </Info>
        {!edit && (
          <p className="muted">You can look; an admin changes the prices.</p>
        )}
        <p className="prices-status">
          {pub ? (
            <>
              Live: <b>version {pub.version}</b> by {pub.username},{" "}
              {when(pub.created)}
              {pub.note ? ` — ${pub.note}` : ""}
            </>
          ) : (
            <>
              Live: <b>the documented defaults</b> (nothing published yet)
            </>
          )}
          {state.current.indicative && (
            <span className="pill warn">indicative (placeholder prices)</span>
          )}
          {state.draft && (
            <span className="pill">
              draft by {state.draft.by}, {when(state.draft.time)} — not live
            </span>
          )}
          {dirty && <span className="pill warn">unsaved changes</span>}
        </p>
        <p className="prices-status">
          {ph.size > 0 ? (
            <span className="pill ph-count" data-testid="placeholder-count">
              {ph.size} of {phTotal} values are still placeholders
            </span>
          ) : (
            <span className="pill ok" data-testid="placeholder-count">
              all {phTotal} values confirmed
            </span>
          )}
          {ph.size > 0 && (
            <Info label="About placeholder values">
              Marked “placeholder — please confirm” below: our assumptions,
              waiting for your real numbers. Type the real number, or tap “keep
              this value” if it is right.
            </Info>
          )}
        </p>
        {shownErrors.length > 0 && (
          <ul className="error">
            {shownErrors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        )}
        {edit && (
          <>
            <div className="row">
              <button
                disabled={busy || !dirty}
                onClick={() => run(async () => void (await saveDraft()).errors)}
              >
                <Icon name="save" />
                Save draft
              </button>
              <button
                aria-label="Preview changes"
                title="Preview changes: every price that would move"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    const p = await prices.preview(doc);
                    setErrors(p.errors);
                    setMoves(p.errors.length ? null : p);
                  })
                }
              >
                <Icon name="view" />
                Preview
              </button>
              <input
                className="note"
                placeholder="What changed (for the history)"
                value={note}
                onChange={(e) => setNote(e.target.value)}
              />
              <button
                className="primary"
                disabled={busy || (!dirty && !state.draft)}
                onClick={() =>
                  run(async () => {
                    let since = state.revision;
                    if (dirty) {
                      const saved = await saveDraft();
                      if (saved.errors.length) return;
                      since = saved.revision;
                    }
                    const r = await prices.publish(note, since);
                    setNote("");
                    setMoves(null);
                    load();
                    setMsg(
                      `Published version ${r.version}: ${r.prices_changed} prices changed.`,
                    );
                  })
                }
              >
                <Icon name="publish" />
                Publish
              </button>
              <IconButton
                icon="delete"
                label="Discard draft"
                disabled={busy || (!state.draft && !dirty)}
                onClick={() =>
                  run(async () => {
                    await prices.discard(state.revision);
                    load();
                    setMoves(null);
                    setMsg("Draft discarded.");
                  })
                }
              />
            </div>
            {sub === "publish" && (
              <Info label="About this section">
                <b>Save draft</b> keeps your numbers without changing the shop.{" "}
                <b>Preview changes</b> lists every price that would move, before
                → after. <b>Publish</b> makes the whole draft live for the shop
                and every costing (also the fixed prices set on covers' pages);
                each published version is kept and can be rolled back below.{" "}
                <b>Discard draft</b> throws the draft away.
              </Info>
            )}
          </>
        )}
        {msg && !msg.includes("prices changed since") && (
          <p className="muted">{msg}</p>
        )}
        {msg.includes("prices changed since") && (
          <p className="error">
            Someone changed the prices after this page loaded them (a price on a
            cover's page, an import, a publish). Your numbers here are not
            saved.{" "}
            <button
              title="Load the newer draft (drops the numbers typed here)"
              onClick={() => {
                setMsg("");
                load();
              }}
            >
              <Icon name="refresh" />
              Reload draft
            </button>
          </p>
        )}
      </section>
      {moves && <Moves moves={moves} />}
      <section className="tab">
        {sub === "costs" && (
          <>
            <h2 className="set-h2" id="materials">
              <Icon name="pieces" />
              Materials
            </h2>
            <Materials {...ctx} />
            <h2 className="set-h2" id="cost-price">
              <Icon name="costs" />
              Cost price
            </h2>
            <CostPrice {...ctx} />
            <h2 className="set-h2" id="labour">
              <Icon name="workshop" />
              Labour
            </h2>
            <Labour {...ctx} />
            <h2 className="set-h2" id="rate">
              <Icon name="costs" />
              Exchange rate
            </h2>
            <Rate {...ctx} />
          </>
        )}
        {sub === "publish" && (
          <Versions
            edit={edit}
            onChange={() => {
              load();
              setMsg("");
            }}
          />
        )}
        {sub === "publish" && (
          <h2 className="set-h2" id="import">
            <Icon name="upload" />
            Import a price list (Excel)
          </h2>
        )}
        {sub === "publish" && !edit && (
          <p className="muted">An admin imports a price list.</p>
        )}
        {sub === "publish" && edit && (
          <PriceImport
            beforeApply={async () =>
              !dirty || (await saveDraft()).errors.length === 0
            }
            onApplied={(m) => {
              load();
              setMoves(null);
              setMsg(m);
              window.scrollTo({ top: 0, behavior: "smooth" });
            }}
          />
        )}
        {sub === "pricing" && <Channels {...ctx} />}
        {sub === "pricing" && (
          <>
            <h2 className="set-h2" id="configurator">
              <Icon name="costs" />A configurator product's costing
            </h2>
            <CostingView
              hasDraft={!!state.draft}
              dirty={dirty}
              doc={doc}
              products={products}
            />
          </>
        )}
      </section>
    </div>
  );
}

interface Ctx {
  doc: PriceSet;
  update: (fn: (d: PriceSet) => void) => void;
  edit: boolean;
  state: PricesState;
  rate: number;
  /** ids of the fields still at their placeholder */
  ph: Set<string>;
  confirm: (id: string) => void;
  /** the example cover's costing with the numbers as typed */
  ex: Costing | null;
  exError: string;
  products: CostingProducts | null;
  example: string;
  setExample: (id: string) => void;
}

// ---- small building blocks ----------------------------------------------------------------------

function Num({
  value,
  onChange,
  edit,
  step = "any",
  label,
}: {
  value: number;
  onChange: (v: number) => void;
  edit: boolean;
  step?: string;
  label?: string;
}) {
  return (
    <input
      type="number"
      step={step}
      aria-label={label}
      className="num"
      inputMode="decimal"
      value={Number.isFinite(value) ? value : ""}
      disabled={!edit}
      onChange={(e) =>
        onChange(e.target.value === "" ? 0 : Number(e.target.value))
      }
    />
  );
}

function Txt({
  value,
  onChange,
  edit,
  label,
  wide,
}: {
  value: string;
  onChange: (v: string) => void;
  edit: boolean;
  label?: string;
  wide?: boolean;
}) {
  return (
    <input
      aria-label={label}
      className={wide ? "wide" : ""}
      value={value}
      disabled={!edit}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

function Pick({
  value,
  options,
  onChange,
  edit,
  labels,
  label,
}: {
  value: string;
  options: string[];
  onChange: (v: string) => void;
  edit: boolean;
  labels?: Record<string, string>;
  label?: string;
}) {
  return (
    <select
      aria-label={label}
      value={value}
      disabled={!edit}
      onChange={(e) => onChange(e.target.value)}
    >
      {options.map((o) => (
        <option key={o} value={o}>
          {labels?.[o] ?? o}
        </option>
      ))}
    </select>
  );
}

/** A price in its own currency, and the other currency beside it. */
function Both({
  amount,
  currency,
  rate,
}: {
  amount: number;
  currency: Currency;
  rate: number;
}) {
  return (
    <span className="muted both">
      = {currency === "IDR" ? eur(amount / rate) : idr(amount * rate)}
    </span>
  );
}

/** What a tab is for, what to fill in and in which order, and where it goes. */
function Intro({ children }: { children: ReactNode }) {
  return <div className="prices-intro">{children}</div>;
}

/** The "placeholder — please confirm" mark of a field still at its documented default. */
function Mark({
  id,
  ph,
  edit,
  confirm,
}: Pick<Ctx, "ph" | "edit" | "confirm"> & { id: string }) {
  if (!ph.has(id)) return null;
  return (
    <span className="ph" data-field={id}>
      <StatusChip status="check">placeholder — please confirm</StatusChip>
      {edit && (
        <button
          className="link"
          title="This number is right: it is no longer a placeholder (after you publish)"
          onClick={(e) => {
            e.preventDefault();
            confirm(id);
          }}
        >
          <Icon name="approve" size={14} />
          keep this value
        </button>
      )}
    </span>
  );
}

/** A labelled setting: the label with its unit, the input, and a one-line help under it. */
function Field({
  label,
  help,
  mark,
  children,
}: {
  label: ReactNode;
  help: ReactNode;
  mark?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="field">
      <div className="field-label">
        {label}
        {help && (
          <Info
            label={
              typeof label === "string" ? `About ${label}` : "About this field"
            }
          >
            {help}
          </Info>
        )}{" "}
        {mark}
      </div>
      <div className="field-input">{children}</div>
    </div>
  );
}

/** A longer explanation, opened with a tap (no hovering needed on a tablet). */
function Explain({ title, children }: { title: string; children: ReactNode }) {
  return (
    <details className="explain">
      <summary>{title}</summary>
      <div>{children}</div>
    </details>
  );
}

/** The live example: one real cover, costed with the numbers as they are typed. */
function Example({
  products,
  example,
  setExample,
  ex,
  exError,
  children,
}: Pick<Ctx, "products" | "example" | "setExample" | "ex" | "exError"> & {
  children: (c: Costing) => ReactNode;
}) {
  const models = products?.models ?? [];
  return (
    <aside className="prices-example" data-testid="live-example">
      <div className="example-head">
        <b>Live example</b>
        <Info label="About live example">
          with the numbers on this page, before saving
        </Info>
        {models.length > 0 && (
          <select
            aria-label="example cover"
            value={example}
            onChange={(e) => setExample(e.target.value)}
          >
            {["catalogue", "drawing", "arrangement", "order", "other"].map(
              (kind) => {
                const ms = models.filter((m) => m.kind === kind);
                return ms.length ? (
                  <optgroup key={kind} label={kind}>
                    {ms.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name}
                      </option>
                    ))}
                  </optgroup>
                ) : null;
              },
            )}
          </select>
        )}
      </div>
      {!models.length ? (
        <p className="muted">
          No calculated cover yet to show an example with.
        </p>
      ) : exError ? (
        <p className="error">{exError}</p>
      ) : ex ? (
        children(ex)
      ) : (
        <p className="muted">Calculating…</p>
      )}
    </aside>
  );
}

const findLine = (c: Costing | null, section: string, code: string) =>
  c?.lines.find((x) => x.section === section && x.code === code);

const facts = (c: Costing) =>
  `${c.facts.piece ?? 0} pieces, ${num(c.facts.seam_m)} m of seam, ${num(c.facts.hem_m)} m of hem, ${c.facts.vent ?? 0} vents`;

// ---- Materials ----------------------------------------------------------------------------------

function Materials(ctx: Ctx) {
  const { doc, update, edit, state, rate, ex } = ctx;
  const c = state.choices;
  const mark = (id: string) => <Mark id={id} {...ctx} />;
  return (
    <>
      <Intro>
        <Info label="About this part">
          <p>
            <b>What every cover is made of, at purchase price.</b> Fill in the
            fabric first (the biggest cost), then each component. Prices may be
            in euros or rupiah; rupiah are converted with the rate on{" "}
            <i>Exchange rate</i> below.
          </p>
          <p>
            For each cover the program takes the metres from its own cut plan
            and counts its vents, cord and pieces, so: fabric metres × price per
            metre + components × how many the cover has: the cover's <b>BOM</b>.
            That is the <b>cost price</b> (plus <i>Labour</i> below only when it
            is switched on there); <i>Price rules</i> turns it into the shop
            price with the markup.
          </p>
        </Info>
      </Intro>
      {doc.fabrics.map((f, i) => {
        const id = (a: string) => `fabric:${f.code}.${a}`;
        const set = (fn: (x: PriceSet["fabrics"][number]) => void) =>
          update((d) => fn(d.fabrics[i]));
        const showExample = ex ? ex.fabric.code === f.code : i === 0;
        return (
          <section key={i} className="card" data-fabric={f.code}>
            <div className="row">
              <h4>
                <Icon name="costs" />
                Fabric: {f.name || f.code}
              </h4>
              <span className="spacer" />
              {edit && (
                <IconButton
                  icon="delete"
                  label="Remove fabric"
                  disabled={doc.fabrics.length < 2}
                  onClick={() => update((d) => void d.fabrics.splice(i, 1))}
                />
              )}
            </div>
            <div className="fields">
              <Field
                label="Price per metre of roll (EUR or IDR)"
                mark={mark(id("price"))}
                help="What you pay per running metre of the roll. Used for every cover: metres in its cut plan (+ waste) × this price. Example: Coverlast 152 cm ≈ € 24.50/m, or Rp 450,000/m."
              >
                <Num
                  value={f.price}
                  edit={edit}
                  label="fabric price"
                  onChange={(v) => set((x) => void (x.price = v))}
                />
                <Pick
                  value={f.currency}
                  options={c.currencies}
                  edit={edit}
                  label="fabric currency"
                  onChange={(v) =>
                    set((x) => void (x.currency = v as Currency))
                  }
                />
                <Both amount={f.price} currency={f.currency} rate={rate} />
              </Field>
              <Field
                label="Waste (%)"
                mark={mark(id("waste_pct"))}
                help="Fabric lost beyond the cut plan: roll ends, faults, test cuts. Added on top of the cut plan's metres. Example: 12.5 % turns 8.0 m into 9.0 m."
              >
                <Num
                  value={f.waste_pct}
                  edit={edit}
                  label="fabric waste"
                  onChange={(v) => set((x) => void (x.waste_pct = v))}
                />{" "}
                %
              </Field>
              <Field
                label="Roll width (mm)"
                mark={mark(id("roll_width_mm"))}
                help="The full width of the roll. The cut plans are laid out on 1500 mm; a narrower roll needs proportionally more metres. Example: 1520 (a 152 cm roll)."
              >
                <Num
                  value={f.roll_width_mm}
                  edit={edit}
                  label="roll width"
                  onChange={(v) => set((x) => void (x.roll_width_mm = v))}
                />{" "}
                mm
              </Field>
              <Field
                label="Usable width (mm)"
                help="Across the roll for pieces, without the selvedges. Metres are scaled from the cut plan's usable width to this, and a cover with a wider piece gets a warning. Example: 1450 on a 152 cm roll."
              >
                <Num
                  value={f.usable_width_mm ?? f.roll_width_mm}
                  edit={edit}
                  label="usable width"
                  onChange={(v) => set((x) => void (x.usable_width_mm = v))}
                />{" "}
                mm
              </Field>
              <Field
                label="Name / quality"
                help="As the supplier calls it; printed on every costing. Example: Sunbrella Coverlast."
              >
                <Txt
                  value={f.name}
                  edit={edit}
                  wide
                  label="fabric name"
                  onChange={(v) => set((x) => void (x.name = v))}
                />
              </Field>
              <Field
                label="Colours offered (comma separated)"
                mark={mark(id("colours"))}
                help="The configurator uses the fabric that offers the customer's colour, else the first fabric. Example: Charcoal, Navy, Taupe."
              >
                <Txt
                  value={f.colours}
                  edit={edit}
                  wide
                  label="colours"
                  onChange={(v) => set((x) => void (x.colours = v))}
                />
              </Field>
              <Field
                label="Code"
                help="A short id without spaces; later the product code in Odoo. Example: coverlast."
              >
                <Txt
                  value={f.code}
                  edit={edit}
                  label="fabric code"
                  onChange={(v) => set((x) => void (x.code = v))}
                />
              </Field>
            </div>
            {showExample ? (
              <Example {...ctx}>
                {(cst) => {
                  const line = findLine(cst, "fabric", cst.fabric.code);
                  if (!line || cst.fabric.code !== f.code)
                    return (
                      <p className="muted">
                        {cst.name} uses {cst.fabric.name}, not this fabric.
                      </p>
                    );
                  return (
                    <p>
                      {cst.name}: {line.note} = <b>{num(line.qty, 2)} m</b> ×{" "}
                      {money(line.unit_price, line.currency)} ={" "}
                      <b>{eur(line.eur)}</b>{" "}
                      <span className="muted">({idr(line.idr)})</span> of a cost
                      price of {eur(cst.cost_eur)}.
                    </p>
                  );
                }}
              </Example>
            ) : null}
          </section>
        );
      })}
      {edit && (
        <button
          onClick={() =>
            update(
              (d) =>
                void d.fabrics.push({
                  ...d.fabrics[0],
                  code: `fabric-${d.fabrics.length + 1}`,
                  name: "New fabric",
                  colours: "",
                }),
            )
          }
        >
          <Icon name="add" />
          Add fabric
        </button>
      )}
      <section className="card">
        <h4>
          <Icon name="costs" />
          Components
        </h4>
        <Info label="About this section">
          Everything else that goes into a cover, at purchase price.{" "}
          <b>Counted per</b> is what the program multiplies the price by, from
          each cover's own pieces: its vents, its metres of cord, ... You can
          add your own (thread, labels, a strap) and say what it is counted per.
        </Info>
        <table className="list prices-table">
          <thead>
            <tr>
              <th>Component</th>
              <th>Counted per</th>
              <th>Purchase price (EUR or IDR)</th>
              <th>In the example cover</th>
              {edit && <th />}
            </tr>
          </thead>
          <tbody>
            {doc.components.map((x, i) => {
              const line = findLine(ex, "component", x.code);
              const acc =
                ex && x.code in (ex.channels.b2c?.accessories ?? {})
                  ? ex.channels.b2c.accessories[x.code]
                  : null;
              return (
                <tr key={i} className="static">
                  <td>
                    <Txt
                      value={x.name}
                      edit={edit}
                      wide
                      label="component name"
                      onChange={(v) =>
                        update((d) => void (d.components[i].name = v))
                      }
                    />
                    <div className="help">
                      {COMPONENT_HELP[x.code] ??
                        `Your own component, counted ${state.choices.per_label[x.per] ?? x.per}: added to every cover that has it.`}
                    </div>
                    <div className="code-row">
                      code{" "}
                      <Txt
                        value={x.code}
                        edit={edit && !BUILT_IN.includes(x.code)}
                        label="component code"
                        onChange={(v) =>
                          update((d) => void (d.components[i].code = v))
                        }
                      />
                    </div>
                  </td>
                  <td data-label="Counted per">
                    <Pick
                      value={x.per}
                      options={c.per}
                      labels={c.per_label}
                      edit={edit}
                      label={`${x.code} counted per`}
                      onChange={(v) =>
                        update((d) => void (d.components[i].per = v))
                      }
                    />
                  </td>
                  <td data-label="Purchase price">
                    <span className="nowrap">
                      <Num
                        value={x.price}
                        edit={edit}
                        label={`${x.code} price`}
                        onChange={(v) =>
                          update((d) => void (d.components[i].price = v))
                        }
                      />
                      <Pick
                        value={x.currency}
                        options={c.currencies}
                        edit={edit}
                        label={`${x.code} currency`}
                        onChange={(v) =>
                          update(
                            (d) =>
                              void (d.components[i].currency = v as Currency),
                          )
                        }
                      />
                    </span>
                    <div>
                      <Both
                        amount={x.price}
                        currency={x.currency}
                        rate={rate}
                      />
                    </div>
                    <Mark id={`component:${x.code}.price`} {...ctx} />
                  </td>
                  <td
                    className="example-cell"
                    data-label="In the example cover"
                  >
                    {line ? (
                      <>
                        {num(line.qty, 2)} {line.unit} ×{" "}
                        {money(line.unit_price, line.currency)} ={" "}
                        <b>{eur(line.eur)}</b>
                      </>
                    ) : acc ? (
                      <>
                        {acc.count} sold next to it (B2C {eur(acc.shown_eur)})
                      </>
                    ) : ex ? (
                      <span className="muted">not on this cover</span>
                    ) : null}
                  </td>
                  {edit && (
                    <td>
                      <IconButton
                        icon="delete"
                        label="Remove"
                        disabled={BUILT_IN.includes(x.code)}
                        title={
                          BUILT_IN.includes(x.code)
                            ? "The program counts this one itself"
                            : undefined
                        }
                        onClick={() =>
                          update((d) => void d.components.splice(i, 1))
                        }
                      />
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
        {edit && (
          <button
            onClick={() =>
              update(
                (d) =>
                  void d.components.push({
                    code: `part-${d.components.length + 1}`,
                    name: "New component",
                    per: "cover",
                    price: 0,
                    currency: "EUR",
                  }),
              )
            }
          >
            <Icon name="add" />
            Add component
          </button>
        )}
        <Example {...ctx}>
          {(cst) => (
            <p>
              {cst.name} ({facts(cst)}): components{" "}
              <b>{eur(cst.components_eur)}</b>, fabric {eur(cst.fabric_eur)},
              {cst.labour_in_cost !== false && (
                <>labour {eur(cst.labour_eur)} </>
              )}
              = cost price <b>{eur(cst.cost_eur)}</b>.
            </p>
          )}
        </Example>
      </section>
    </>
  );
}

// ---- Cost price (ADR-158) -----------------------------------------------------------------------

function CostPrice(ctx: Ctx) {
  const { doc, update, edit } = ctx;
  const pct = doc.cost?.materials_markup_pct ?? 0;
  return (
    <>
      <Intro>
        <Info label="About this part">
          <p>
            <b>From the BOM to the cost price.</b> Every cover's materials
            (fabric with its waste, and its components) are its <b>BOM</b>. The
            cost price is the BOM plus this percentage, which pays for the work
            and the workshop. The B2B and B2C margins on <i>Price rules</i> come
            after, on this cost price.
          </p>
        </Info>
      </Intro>
      <section className="card">
        <div className="fields">
          <Field
            label="Markup on materials (%)"
            help="Cost price = BOM × (1 + this %). Example: a BOM of € 200 with 40 % is a cost price of € 280."
          >
            <Num
              value={pct}
              edit={edit}
              label="markup on materials"
              onChange={(v) =>
                update(
                  (d) => void (d.cost = { ...d.cost, materials_markup_pct: v }),
                )
              }
            />{" "}
            %
          </Field>
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={doc.cost?.fabric_nested === true}
            disabled={!edit}
            onChange={(e) =>
              update(
                (d) =>
                  void (d.cost = {
                    materials_markup_pct: d.cost?.materials_markup_pct ?? 0,
                    ...d.cost,
                    fabric_nested: e.target.checked,
                  }),
              )
            }
          />{" "}
          Fabric metres from the nest
        </label>
        <p className="help">
          {doc.cost?.fabric_nested === true
            ? "On: the fabric's metres come from the pieces nested on their real shape, as the cutting table does; the waste % on each fabric is then only the roll's start and end."
            : "Off: the fabric's metres come from the pieces laid as rectangles in rows, which uses more fabric than the cutting table; the waste % comes on top."}
        </p>
        <Example {...ctx}>
          {(cst) => (
            <p>
              {cst.name} ({facts(cst)}): BOM{" "}
              <b>
                {eur(cst.materials_eur ?? cst.fabric_eur + cst.components_eur)}
              </b>{" "}
              + {num(cst.materials_markup_pct ?? 0, 1)} % ={" "}
              {eur(cst.materials_markup_eur ?? 0)}
              {cst.labour_in_cost !== false && (
                <> + labour {eur(cst.labour_eur)}</>
              )}{" "}
              = cost price <b>{eur(cst.cost_eur)}</b>.
            </p>
          )}
        </Example>
      </section>
    </>
  );
}

// ---- Labour -------------------------------------------------------------------------------------

function Labour(ctx: Ctx) {
  const { doc, update, edit, state, rate, ex } = ctx;
  const c = state.choices;
  const lab = doc.labour;
  return (
    <>
      <Intro>
        <Info label="About this part">
          <p>
            <b>The workshop's time.</b> The program counts every operation for
            each cover from its own cut pieces (how many pieces, metres of seam,
            vents, metres of hem). We price with a markup on the materials, so
            by default the minutes are <b>information only</b> (planning, Odoo's
            routing). Switch on <i>Labour in the cost price</i> to add total
            minutes ÷ 60 × hourly rate to the <b>cost price</b>.
          </p>
          <p>
            Tip: time one real cover in the workshop and compare it with the
            live example below; adjust the minutes until they match.
          </p>
        </Info>
      </Intro>
      <section className="card">
        <label className="check">
          <input
            type="checkbox"
            checked={lab.in_cost !== false}
            disabled={!edit}
            onChange={(e) =>
              update((d) => void (d.labour.in_cost = e.target.checked))
            }
          />{" "}
          Labour in the cost price
        </label>
        <p className="help">
          {lab.in_cost !== false
            ? "On: the minutes below × the hourly rate are part of every cover's cost price, and the markup comes on top."
            : "Off (how we price): the cost price is the materials alone, the BOM; the minutes below are kept as information."}
        </p>
        <div className="fields">
          <Field
            label="Hourly rate (EUR or IDR per hour)"
            mark={<Mark id="labour.rate" {...ctx} />}
            help="The all-in cost of one workshop hour: wage, social costs, the machines' and the floor's share. Every minute below is paid at this rate. Example: € 42.50/h, or Rp 85,000/h."
          >
            <Num
              value={lab.rate}
              edit={edit}
              label="hourly rate"
              onChange={(v) => update((d) => void (d.labour.rate = v))}
            />
            <Pick
              value={lab.currency}
              options={c.currencies}
              edit={edit}
              label="labour currency"
              onChange={(v) =>
                update((d) => void (d.labour.currency = v as Currency))
              }
            />
            <Both amount={lab.rate} currency={lab.currency} rate={rate} />
          </Field>
        </div>
        <h5>
          <Icon name="costs" />
          Operations: minutes each
        </h5>
        <Info label="About this section">
          <b>Minutes</b> is the time for one of what it is <b>counted per</b>:
          per cover (once), per piece, per metre of seam, per vent, ... You can
          add your own operation (e.g. a quality check per cover).
        </Info>
        <table className="list prices-table">
          <thead>
            <tr>
              <th>Operation</th>
              <th>Counted per</th>
              <th>Minutes each</th>
              <th>In the example cover</th>
              {edit && <th />}
            </tr>
          </thead>
          <tbody>
            {lab.operations.map((o, i) => {
              const line = findLine(ex, "labour", o.code);
              return (
                <tr key={i} className="static">
                  <td>
                    <Txt
                      value={o.name}
                      edit={edit}
                      wide
                      label="operation name"
                      onChange={(v) =>
                        update((d) => void (d.labour.operations[i].name = v))
                      }
                    />
                    <div className="help">
                      {OPERATION_HELP[o.code] ??
                        `Your own operation, counted ${c.per_label[o.per] ?? o.per}.`}
                    </div>
                    <div className="code-row">
                      code{" "}
                      <Txt
                        value={o.code}
                        edit={edit}
                        label="operation code"
                        onChange={(v) =>
                          update((d) => void (d.labour.operations[i].code = v))
                        }
                      />
                    </div>
                  </td>
                  <td data-label="Counted per">
                    <Pick
                      value={o.per}
                      options={c.per}
                      labels={c.per_label}
                      edit={edit}
                      label={`${o.code} counted per`}
                      onChange={(v) =>
                        update((d) => void (d.labour.operations[i].per = v))
                      }
                    />
                  </td>
                  <td data-label="Minutes each">
                    <span className="nowrap">
                      <Num
                        value={o.minutes}
                        edit={edit}
                        label={`${o.code} minutes`}
                        onChange={(v) =>
                          update(
                            (d) => void (d.labour.operations[i].minutes = v),
                          )
                        }
                      />{" "}
                      min
                    </span>
                    <Mark id={`operation:${o.code}.minutes`} {...ctx} />
                  </td>
                  <td
                    className="example-cell"
                    data-label="In the example cover"
                  >
                    {line ? (
                      <>
                        {line.note.replace(/^.*= /, "")} ={" "}
                        <b>{eur(line.eur)}</b>
                        <div className="muted">{line.note.split(" = ")[0]}</div>
                      </>
                    ) : ex ? (
                      <span className="muted">0 min on this cover</span>
                    ) : null}
                  </td>
                  {edit && (
                    <td>
                      <IconButton
                        icon="delete"
                        label="Remove"
                        onClick={() =>
                          update((d) => void d.labour.operations.splice(i, 1))
                        }
                      />
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
        {edit && (
          <button
            onClick={() =>
              update(
                (d) =>
                  void d.labour.operations.push({
                    code: `op-${d.labour.operations.length + 1}`,
                    name: "New operation",
                    per: "cover",
                    minutes: 0,
                  }),
              )
            }
          >
            <Icon name="add" />
            Add operation
          </button>
        )}
        <Example {...ctx}>
          {(cst) => (
            <p>
              With these numbers {cst.name} ({facts(cst)}) takes{" "}
              <b>{Math.round(cst.labour_minutes)} min</b> ={" "}
              {num(cst.labour_minutes / 60, 2)} h
              {cst.labour_in_cost === false ? (
                <>
                  , not in its cost price of {eur(cst.cost_eur)} (materials
                  only).
                </>
              ) : (
                <>
                  {" "}
                  × {money(lab.rate, lab.currency)} ={" "}
                  <b>{eur(cst.labour_eur)}</b>{" "}
                  <span className="muted">({idr(cst.labour_eur * rate)})</span>{" "}
                  of a cost price of {eur(cst.cost_eur)}.
                </>
              )}
            </p>
          )}
        </Example>
      </section>
    </>
  );
}

// ---- Exchange rate ------------------------------------------------------------------------------

function Rate(ctx: Ctx) {
  const { doc, update, edit, ph } = ctx;
  const ex = doc.exchange;
  const r = ex.idr_per_eur || 1;
  const [tryIdr, setTryIdr] = useState(450000);
  const idrPrices: [string, number][] = [
    ...doc.fabrics
      .filter((f) => f.currency === "IDR")
      .map((f): [string, number] => [`${f.name} per m`, f.price]),
    ...doc.components
      .filter((x) => x.currency === "IDR")
      .map((x): [string, number] => [x.name, x.price]),
    ...(doc.labour.currency === "IDR"
      ? [["Hourly rate", doc.labour.rate] as [string, number]]
      : []),
  ];
  return (
    <>
      <Intro>
        <Info label="About this part">
          <p>
            <b>One fixed rate between rupiah and euros.</b> Production costs are
            in rupiah, sales in euros: every IDR amount on this page is
            converted to euros with this rate, and every costing shows both. It
            never changes by itself: enter a new rate when you want prices to
            follow the currency, then publish.
          </p>
          <p>
            Below it, <b>indicative</b> decides whether the shop says the prices
            are not final yet.
          </p>
        </Info>
      </Intro>
      <section className="card">
        <div className="fields">
          <Field
            label="Rupiah per euro (IDR for 1 EUR)"
            mark={<Mark id="exchange.idr_per_eur" {...ctx} />}
            help="How many rupiah one euro buys. Example: 18,500. A higher number makes every rupiah cost cheaper in euros, so cost prices in euros go down."
          >
            1 EUR ={" "}
            <Num
              value={ex.idr_per_eur}
              edit={edit}
              label="rupiah per euro"
              onChange={(v) => update((d) => void (d.exchange.idr_per_eur = v))}
            />{" "}
            IDR
          </Field>
          <Field
            label="Date of the rate"
            help="The day you took this rate; printed on every costing so you know how old it is."
          >
            <input
              type="date"
              value={ex.date}
              disabled={!edit}
              aria-label="rate date"
              onChange={(e) =>
                update((d) => void (d.exchange.date = e.target.value))
              }
            />
          </Field>
          <Field
            label="Note"
            help="Where the rate comes from. Example: “bank rate 8 Oct” or “Odoo rate”."
          >
            <Txt
              value={ex.note}
              edit={edit}
              wide
              label="rate note"
              onChange={(v) => update((d) => void (d.exchange.note = v))}
            />
          </Field>
        </div>
        <aside className="prices-example" data-testid="live-example">
          <div className="example-head">
            <b>Live example</b>
            <span className="muted">at this rate</span>
          </div>
          <p>
            <label className="inline">
              Try an amount{" "}
              <input
                type="number"
                className="num"
                aria-label="try an amount in rupiah"
                value={tryIdr}
                onChange={(e) => setTryIdr(Number(e.target.value) || 0)}
              />{" "}
              IDR
            </label>{" "}
            = <b>{eur(tryIdr / r)}</b>. Rp 450,000/m = {eur(450000 / r)}/m · Rp
            1,000,000 = {eur(1e6 / r)} · € 1 = {idr(r)}
          </p>
          {idrPrices.length > 0 && (
            <ul className="example-list">
              {idrPrices.map(([name, v]) => (
                <li key={name}>
                  {name}: {idr(v)} = <b>{eur(v / r)}</b>
                </li>
              ))}
            </ul>
          )}
          {ctx.ex && (
            <p>
              {ctx.ex.name}: cost price <b>{eur(ctx.ex.cost_eur)}</b> ={" "}
              {idr(ctx.ex.cost_idr)}.
            </p>
          )}
        </aside>
      </section>
      <section className="card">
        <h4>
          <Icon name="pricing" />
          Indicative
        </h4>
        <label className="check">
          <input
            type="checkbox"
            checked={doc.indicative}
            disabled={!edit}
            onChange={(e) =>
              update((d) => void (d.indicative = e.target.checked))
            }
          />{" "}
          Prices are indicative (still placeholders)
        </label>
        <Info label="About this section">
          While this is on, the shop shows “indicative” next to every price, so
          customers know it is not final. Switch it off, and publish, once the
          real purchase prices, labour and margins are in.
          {ph.size > 0 &&
            ` ${ph.size} values on this page are still placeholders.`}
        </Info>
      </section>
    </>
  );
}

// ---- Channels & price lists ---------------------------------------------------------------------

/** markup p (of the base) ⇄ margin g (of the price): g = p / (1 + p), p = g / (1 − g) */
function markupMargin(method: string, pct: number): string {
  const p = pct / 100;
  if (method === "markup")
    return `markup ${num(pct, 1)} % = a margin of ${num((p / (1 + p)) * 100, 1)} % of the price`;
  return p < 1
    ? `margin ${num(pct, 1)} % = a markup of ${num((p / (1 - p)) * 100, 1)} % on the base`
    : "a margin must be below 100 %";
}

/** The worked example of one channel: from the cost price to the price the customer sees. */
function Worked({
  c,
  ch,
  live,
}: {
  c: Costing;
  ch: ChannelPrice;
  live?: ChannelPrice;
}) {
  const base = ch.base === "cost" ? c.cost_eur : ch.landed_eur;
  const p = ch.pct / 100;
  const factor = ch.method === "markup" ? 1 + p : 1 / (1 - p);
  const raw = base * factor;
  const rawShown = ch.show_vat ? raw * (1 + ch.vat_pct / 100) : raw;
  return (
    <ol className="worked">
      <li>
        Cost price <b>{eur(c.cost_eur)}</b>
        {ch.extras.map((e) => (
          <span key={e.code}>
            {" "}
            + {e.name.toLowerCase()} {eur(e.eur)}
          </span>
        ))}{" "}
        = landed cost <b>{eur(ch.landed_eur)}</b>
      </li>
      {ch.fixed ? (
        <li>
          Fixed price for this cover: <b>{eur(ch.shown_eur)}</b>{" "}
          {ch.show_vat ? "incl." : "ex"} VAT (the rule and rounding are skipped)
        </li>
      ) : (
        <>
          <li>
            {ch.base === "cost" ? "Cost price" : "Landed cost"} {eur(base)}{" "}
            {ch.method === "markup"
              ? `× ${num(factor, 3)} (markup ${num(ch.pct)} %)`
              : `÷ ${num(1 - p, 3)} (margin ${num(ch.pct)} %)`}{" "}
            = {eur(raw)} ex VAT
            {ch.show_vat && ` → + ${num(ch.vat_pct)} % VAT = ${eur(rawShown)}`}
          </li>
          <li>
            Rounded = shown price <b>{eur(ch.shown_eur)}</b>{" "}
            {ch.show_vat ? "incl." : "ex"} VAT
          </li>
        </>
      )}
      <li>
        Price ex VAT {eur(ch.net_eur)} · incl. VAT {eur(ch.gross_eur)} · margin{" "}
        <b>{eur(ch.margin_eur)}</b> ({num(ch.margin_pct)} % of the price ex VAT)
        {live && Math.abs(live.shown_eur - ch.shown_eur) >= 0.005 && (
          <span className="muted"> · live now {eur(live.shown_eur)}</span>
        )}
      </li>
      {Object.entries(ch.accessories).map(([code, a]) => (
        <li key={code}>
          Sold next to it: {a.count} × {code} = {eur(a.shown_eur)}
        </li>
      ))}
    </ol>
  );
}

function Channels(ctx: Ctx) {
  const { doc, update, edit, state, rate, products, example } = ctx;
  const c = state.choices;
  const [newKey, setNewKey] = useState<Record<string, string>>({});
  const [live, setLive] = useState<Costing | null>(null);
  useEffect(() => {
    if (!example) return;
    prices
      .costing({ model: example, set: "current" })
      .then(setLive)
      .catch(() => setLive(null));
  }, [example]);
  const names = useMemo(
    () =>
      Object.fromEntries((products?.models ?? []).map((m) => [m.id, m.name])),
    [products],
  );
  // a calculated cover's fixed price lives on its page; the rest (balloon, frame, products with
  // no calculated cover) stays here, so nothing set before becomes unreachable
  const coverFixed = (f: Record<string, number>) =>
    Object.entries(f).filter(([k]) => k in names);
  const otherFixed = (f: Record<string, number>) =>
    Object.entries(f).filter(([k]) => !(k in names));
  return (
    <>
      <Intro>
        <Info label="About this section">
          <b>Where the cost price becomes a selling price</b>, per channel:{" "}
          <b>B2C</b> = consumers in the webshop, <b>B2B</b> = Sunsit and
          dealers. For each, fill in first the <b>extra costs</b> of getting a
          cover to that customer, then the <b>price list</b>.
        </Info>
        <p>
          Cost price + shipping + duties + packaging = <b>landed cost</b> → ×
          markup (or ÷ margin) = price ex VAT → + VAT → rounded up = the price
          the customer sees. The worked example under each channel shows every
          step with a real cover.
        </p>
        <Explain title="Terms explained: landed cost, markup and margin, rounding, VAT, fixed prices">
          <dl className="terms">
            <dt>Landed cost</dt>
            <dd>
              What a cover costs you once it is at the customer: cost price +
              shipping + import duties + packaging. Kept as separate lines, so
              you see what each adds.
            </dd>
            <dt>Markup or margin</dt>
            <dd>
              Markup is a % <i>on top of</i> the base: price = base × (1 +
              markup). Margin is the % of the <i>price</i> you keep: price =
              base ÷ (1 − margin). The same price can be said both ways: markup
              87.5 % = margin 46.7 % (0.875 ÷ 1.875), margin 40 % = markup 66.7
              % (0.40 ÷ 0.60). Example: base € 100 with markup 87.5 % → €
              187.50, of which € 87.50 (46.7 %) is margin.
            </dd>
            <dt>On cost + extra costs, or on cost only</dt>
            <dd>
              “On cost + extra costs” (normal) takes the markup on the landed
              cost, so shipping and duties are earned back with the markup on
              top. “On the cost price only” takes it on the cost price; the
              extra costs then come out of your margin.
            </dd>
            <dt>Rounding</dt>
            <dd>
              The shown price is rounded <i>up</i>. Example € 1,211.53: up to
              .95 → € 1,211.95; up to .99 → € 1,211.99; whole euros → € 1,212;
              up to 5 → € 1,215; up to 10 → € 1,220; none → € 1,211.53.
            </dd>
            <dt>VAT shown incl. or ex</dt>
            <dd>
              Consumers must see prices incl. VAT; businesses usually see them
              ex VAT. The rounding and fixed prices apply to the price as it is
              shown.
            </dd>
            <dt>Fixed price</dt>
            <dd>
              A price set by hand for one product in one channel; it wins over
              the rule, without rounding. For a launch price or a price agreed
              with a dealer.
            </dd>
          </dl>
        </Explain>
      </Intro>
      <div className="prices-channels">
        {CHANNELS.map((k) => {
          const ch = doc.channels[k];
          const set = (fn: (x: PriceSet["channels"][ChannelKey]) => void) =>
            update((d) => fn(d.channels[k]));
          const exr = ch.extras;
          const mark = (a: string) => <Mark id={`${k}.${a}`} {...ctx} />;
          const vatWord = ch.show_vat ? "incl." : "ex";
          return (
            <section key={k} className="card" data-channel={k}>
              <h4>
                <Icon name="price" />
                {k.toUpperCase()}: {ch.name}
              </h4>
              <div className="fields one">
                <Field label="Name" help="Shown in costings and price lists.">
                  <Txt
                    value={ch.name}
                    edit={edit}
                    wide
                    label={`${k} name`}
                    onChange={(v) => set((x) => void (x.name = v))}
                  />
                </Field>
              </div>
              <h5>
                <Icon name="costs" />
                Extra costs per cover (lines of their own)
              </h5>
              <div className="fields one">
                <Field
                  label="Shipping per cover (EUR or IDR)"
                  mark={mark("shipping")}
                  help={
                    k === "b2c"
                      ? "Freight from Indonesia plus delivery to one consumer, per cover. Example: € 18.50."
                      : "Freight per cover to a business customer: pallets, shared. Example: € 9.50."
                  }
                >
                  <Num
                    value={exr.shipping.amount}
                    edit={edit}
                    label={`${k} shipping`}
                    onChange={(v) =>
                      set((x) => void (x.extras.shipping.amount = v))
                    }
                  />
                  <Pick
                    value={exr.shipping.currency}
                    options={c.currencies}
                    edit={edit}
                    label={`${k} shipping currency`}
                    onChange={(v) =>
                      set(
                        (x) =>
                          void (x.extras.shipping.currency = v as Currency),
                      )
                    }
                  />
                  {exr.shipping.currency === "IDR" && (
                    <Both
                      amount={exr.shipping.amount}
                      currency="IDR"
                      rate={rate}
                    />
                  )}
                </Field>
                <Field
                  label="Import duties (% of cost + shipping, or a fixed amount)"
                  mark={mark("duties")}
                  help="EU import duty on the cover. As a %, it is taken of the cost price + shipping (the customs value). Example: 12.5 % (tariff 6306)."
                >
                  <Pick
                    value={exr.duties.mode}
                    options={c.duty_modes}
                    edit={edit}
                    label={`${k} duties mode`}
                    labels={{
                      pct: "% of cost + shipping",
                      fixed: "fixed amount",
                    }}
                    onChange={(v) =>
                      set(
                        (x) =>
                          void (x.extras.duties.mode = v as "pct" | "fixed"),
                      )
                    }
                  />
                  <Num
                    value={exr.duties.value}
                    edit={edit}
                    label={`${k} duties`}
                    onChange={(v) =>
                      set((x) => void (x.extras.duties.value = v))
                    }
                  />
                  {exr.duties.mode === "fixed" ? (
                    <Pick
                      value={exr.duties.currency ?? "EUR"}
                      options={c.currencies}
                      edit={edit}
                      label={`${k} duties currency`}
                      onChange={(v) =>
                        set(
                          (x) =>
                            void (x.extras.duties.currency = v as Currency),
                        )
                      }
                    />
                  ) : (
                    "%"
                  )}
                </Field>
                <Field
                  label="Packaging per cover (EUR or IDR)"
                  mark={mark("packaging")}
                  help="Box and bag for one cover. Example: € 2.75."
                >
                  <Num
                    value={exr.packaging.amount}
                    edit={edit}
                    label={`${k} packaging`}
                    onChange={(v) =>
                      set((x) => void (x.extras.packaging.amount = v))
                    }
                  />
                  <Pick
                    value={exr.packaging.currency}
                    options={c.currencies}
                    edit={edit}
                    label={`${k} packaging currency`}
                    onChange={(v) =>
                      set(
                        (x) =>
                          void (x.extras.packaging.currency = v as Currency),
                      )
                    }
                  />
                  {exr.packaging.currency === "IDR" && (
                    <Both
                      amount={exr.packaging.amount}
                      currency="IDR"
                      rate={rate}
                    />
                  )}
                </Field>
              </div>
              <h5>
                <Icon name="price" />
                Price list
              </h5>
              <div className="fields one">
                <Field
                  label="Rule: markup or margin (%), and on what"
                  mark={mark("pct")}
                  help={
                    <>
                      Markup: price = base × (1 + %). Margin: price = base ÷ (1
                      − %), the share of the price you keep. Here:{" "}
                      <b>{markupMargin(ch.method, ch.pct)}</b>.
                    </>
                  }
                >
                  <Pick
                    value={ch.method}
                    options={c.methods}
                    edit={edit}
                    label={`${k} method`}
                    onChange={(v) =>
                      set((x) => void (x.method = v as "markup" | "margin"))
                    }
                  />
                  <Num
                    value={ch.pct}
                    edit={edit}
                    label={`${k} percentage`}
                    onChange={(v) => set((x) => void (x.pct = v))}
                  />
                  %
                  <Pick
                    value={ch.base}
                    options={c.bases}
                    edit={edit}
                    label={`${k} base`}
                    labels={{
                      landed: "on cost + extra costs",
                      cost: "on the cost price only",
                    }}
                    onChange={(v) =>
                      set((x) => void (x.base = v as "landed" | "cost"))
                    }
                  />
                </Field>
                <Field
                  label={`Rounding (of the price ${vatWord} VAT)`}
                  help="The shown price is rounded up so it ends nicely. Example € 1,211.53: up to .95 → € 1,211.95, whole euros → € 1,212, up to 10 → € 1,220."
                >
                  <Pick
                    value={ch.rounding}
                    options={c.roundings}
                    labels={ROUNDING_LABEL}
                    edit={edit}
                    label={`${k} rounding`}
                    onChange={(v) => set((x) => void (x.rounding = v))}
                  />
                </Field>
                <Field
                  label="VAT (%) and how prices are shown"
                  mark={mark("vat_pct")}
                  help="VAT on the price ex VAT. Consumers see prices incl. VAT; business customers usually ex VAT. Example: 21 % (Dutch VAT)."
                >
                  <Num
                    value={ch.vat_pct}
                    edit={edit}
                    label={`${k} VAT`}
                    onChange={(v) => set((x) => void (x.vat_pct = v))}
                  />
                  %
                  <label className="check">
                    <input
                      type="checkbox"
                      checked={ch.show_vat}
                      disabled={!edit}
                      onChange={(e) =>
                        set((x) => void (x.show_vat = e.target.checked))
                      }
                    />{" "}
                    prices shown incl. VAT
                  </label>
                </Field>
              </div>
              <h5>
                <Icon name="price" />
                Fixed prices of other products ({vatWord} VAT)
              </h5>
              <Info label="About this section">
                A price set by hand wins over the rule above, without rounding.
                A cover's own fixed price is set on its page (
                <i>Price &amp; shop</i>)
                {coverFixed(ch.fixed).length > 0 && (
                  <>
                    : {coverFixed(ch.fixed).length} covers have one in this
                    channel (
                    <a href="#/covers/all?prices=1">All covers, with prices</a>)
                  </>
                )}
                . Here: the balloon, the frame, and fixed prices of products
                that have no calculated cover.
              </Info>
              {(() => {
                const fixedTable = (rows: [string, number][]) => (
                  <table className="list">
                    <tbody>
                      {rows.map(([key, v]) => (
                        <tr key={key} className="static">
                          <td>
                            {key}
                            <div className="muted">{names[key] ?? ""}</div>
                          </td>
                          <td>
                            <Num
                              value={v}
                              edit={edit}
                              label={`${k} fixed ${key}`}
                              onChange={(n) =>
                                set((x) => void (x.fixed[key] = n))
                              }
                            />
                          </td>
                          {edit && (
                            <td>
                              <IconButton
                                icon="delete"
                                label="Remove"
                                onClick={() =>
                                  set((x) => void delete x.fixed[key])
                                }
                              />
                            </td>
                          )}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                );
                const acc = otherFixed(ch.fixed).filter(([key]) =>
                  BUILT_IN.includes(key),
                );
                const rest = otherFixed(ch.fixed).filter(
                  ([key]) => !BUILT_IN.includes(key),
                );
                return (
                  <>
                    {acc.length > 0 && fixedTable(acc)}
                    {rest.length > 0 && (
                      <details className="explain">
                        <summary>
                          {rest.length} fixed price
                          {rest.length === 1 ? "" : "s"} of products without a
                          calculated cover here
                        </summary>
                        {fixedTable(rest)}
                      </details>
                    )}
                  </>
                );
              })()}
              {edit && (
                <div className="row">
                  <input
                    list="price-products"
                    placeholder="balloon or frame"
                    aria-label={`${k} fixed product`}
                    value={newKey[k] ?? ""}
                    onChange={(e) =>
                      setNewKey({ ...newKey, [k]: e.target.value })
                    }
                  />
                  <button
                    disabled={!newKey[k]}
                    onClick={() => {
                      const key = (newKey[k] ?? "").trim();
                      if (key)
                        set((x) => void (x.fixed[key] = x.fixed[key] ?? 0));
                      setNewKey({ ...newKey, [k]: "" });
                    }}
                  >
                    <Icon name="add" />
                    Add fixed price
                  </button>
                </div>
              )}
              <Example {...ctx}>
                {(cst) =>
                  cst.channels[k] ? (
                    <Worked
                      c={cst}
                      ch={cst.channels[k]}
                      live={live?.channels[k]}
                    />
                  ) : null
                }
              </Example>
            </section>
          );
        })}
      </div>
      <datalist id="price-products">
        <option value="balloon">Balloon</option>
        <option value="frame">Frame</option>
      </datalist>
    </>
  );
}

// ---- the preview of a draft ---------------------------------------------------------------------

function Moves({
  moves,
}: {
  moves: { rows: PriceMove[]; changed: number; total: number };
}) {
  const [all, setAll] = useState(false);
  const rows = all ? moves.rows : moves.rows.slice(0, 40);
  const cell = (b: number, a: number) =>
    Math.abs(a - b) < 0.005 ? (
      <span className="muted">{eur(a)}</span>
    ) : (
      <>
        <span className="muted">{eur(b)}</span> → <b>{eur(a)}</b>
      </>
    );
  return (
    <section className="card prices-moves">
      <h4>
        <Icon name="stats" />
        {moves.changed} of {moves.total} prices move
      </h4>
      <Info label="About price changes">
        Before = the live prices, after = this draft. Covers, the configurator's
        products at their default sizes, the balloon and the frame. B2C incl.
        VAT, B2B as its price list shows it. Nothing is live until you publish.
      </Info>
      {moves.changed > 0 && (
        <table className="list">
          <thead>
            <tr>
              <th>Product</th>
              <th>Kind</th>
              <th>Cost price</th>
              <th>B2C</th>
              <th>B2B</th>
              <th>Δ B2C</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key} className="static">
                <td>
                  {r.name}
                  <div className="muted">{r.key}</div>
                </td>
                <td>{r.kind}</td>
                <td>{cell(r.before.cost, r.after.cost)}</td>
                <td>{cell(r.before.b2c, r.after.b2c)}</td>
                <td>{cell(r.before.b2b, r.after.b2b)}</td>
                <td
                  className={
                    r.delta_b2c > 0 ? "up" : r.delta_b2c < 0 ? "down" : ""
                  }
                >
                  {r.delta_b2c > 0 ? "+" : ""}
                  {r.delta_b2c.toFixed(2)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {moves.rows.length > rows.length && (
        <button onClick={() => setAll(true)}>
          Show all {moves.rows.length}
        </button>
      )}
    </section>
  );
}

// ---- Costing ------------------------------------------------------------------------------------

type SetChoice = "current" | "draft" | "page";

function CostingView({
  hasDraft,
  dirty,
  doc,
  products,
}: {
  hasDraft: boolean;
  dirty: boolean;
  doc: PriceSet;
  products: CostingProducts | null;
}) {
  // a configurator product at its sizes; a cover's own costing is on its page (ADR-126)
  const [product, setProduct] = useState("sofa");
  const [sizes, setSizes] = useState<Record<string, number | boolean>>({});
  const [set, setSet] = useState<SetChoice>("current");
  const [c, setC] = useState<Costing | null>(null);
  const [msg, setMsg] = useState("");
  const query = useMemo((): Record<string, string> => {
    const s = set === "page" ? "current" : set;
    return { product, sizes: JSON.stringify(sizes), set: s };
  }, [product, sizes, set]);
  useEffect(() => {
    const t = setTimeout(() => {
      const get: Promise<Costing> =
        set === "page"
          ? prices.check(doc, { product, sizes }).then((r) => {
              if (r.costing) return r.costing;
              throw new Error(
                r.errors.join("; ") || r.costing_error || "no costing",
              );
            })
          : prices.costing(query);
      get
        .then((x) => {
          setC(x);
          setMsg("");
        })
        .catch((e) => {
          setC(null);
          setMsg(String(e));
        });
    }, 250);
    return () => clearTimeout(t);
  }, [query, set, doc, product, sizes]);
  const spec = products?.configurator.find((p) => p.product === product);
  const qs = new URLSearchParams(query).toString();
  return (
    <>
      <Intro>
        <Info label="About this part">
          <p>
            <b>
              What a configurator product costs and sells for, line by line,
            </b>{" "}
            at the sizes you give. A cover's own costing (catalogue, drawing,
            arrangement, order) is on the cover's page, tab{" "}
            <i>Price &amp; shop</i>.
          </p>
          <p>
            <b>Prices:</b> “live” = what the shop uses now; “saved draft” = your
            saved, unpublished numbers; “this page” = the numbers on this page,
            also before saving. <b>CSV</b> opens in Excel, <b>PDF</b> to print.
          </p>
        </Info>
        <Explain title="What the lines mean">
          <dl className="terms">
            <dt>Cost price</dt>
            <dd>
              Fabric + components (the BOM) + the markup on materials (+ labour
              only when it is switched on): what it costs to make.
            </dd>
            <dt>Landed cost</dt>
            <dd>
              Cost price + the channel's shipping, duties and packaging: what it
              costs you at the customer.
            </dd>
            <dt>Price ex VAT / incl. VAT</dt>
            <dd>
              The channel's markup or margin on the landed cost (or the cost
              price), rounded; with and without VAT.
            </dd>
            <dt>Shown price</dt>
            <dd>
              What the customer sees: incl. VAT for consumers, ex VAT for
              business.
            </dd>
            <dt>Margin</dt>
            <dd>
              Price ex VAT − landed cost, in euros and as a % of the price ex
              VAT.
            </dd>
            <dt>Sold with it</dt>
            <dd>
              Balloons or a frame for a table cover: sold next to the cover at
              their own price, not in its cost price.
            </dd>
            <dt>Indicative</dt>
            <dd>
              The price set still holds placeholders; the shop says “indicative”
              next to its prices.
            </dd>
          </dl>
        </Explain>
      </Intro>
      <section className="card">
        <div className="row">
          <span className="spacer" />
          <label className="inline">
            Prices{" "}
            <select
              value={set}
              aria-label="price set"
              onChange={(e) => setSet(e.target.value as SetChoice)}
            >
              <option value="current">live</option>
              <option value="draft" disabled={!hasDraft}>
                saved draft{hasDraft ? "" : " (none)"}
              </option>
              <option value="page">
                this page{dirty ? " (unsaved changes)" : ""}
              </option>
            </select>
          </label>
        </div>
        {
          <div className="row">
            <select
              value={product}
              aria-label="configurator product"
              onChange={(e) => {
                setProduct(e.target.value);
                setSizes({});
              }}
            >
              {(products?.configurator ?? []).map((p) => (
                <option key={p.product} value={p.product}>
                  {p.label}
                </option>
              ))}
            </select>
            {spec?.fields.map((f) =>
              typeof f.default === "boolean" ? (
                <label key={f.key} className="check">
                  <input
                    type="checkbox"
                    checked={Boolean(sizes[f.key] ?? f.default)}
                    onChange={(e) =>
                      setSizes({ ...sizes, [f.key]: e.target.checked })
                    }
                  />{" "}
                  {f.key}
                </label>
              ) : (
                <label key={f.key} className="inline">
                  {f.key.replace(/_cm$/, "").replace(/_/g, " ")}{" "}
                  <input
                    type="number"
                    className="num"
                    min={f.min ?? undefined}
                    max={f.max ?? undefined}
                    value={Number(sizes[f.key] ?? f.default)}
                    onChange={(e) =>
                      setSizes({ ...sizes, [f.key]: Number(e.target.value) })
                    }
                  />{" "}
                  cm
                </label>
              ),
            )}
          </div>
        }
        {msg && <p className="error">{msg}</p>}
      </section>
      {c && <CostingSheet c={c} qs={set !== "page" ? qs : ""} />}
    </>
  );
}

/** One costing, line by line, and its price per channel (the configurator's here, a cover's on
 * its Price & shop tab). `qs`: the query for the CSV and PDF links ("" for none). */
export function CostingSheet({ c, qs }: { c: Costing; qs: string }) {
  return (
    <section className="card costing" data-testid="costing">
      <div className="row">
        <h4>
          <Icon name="price" />
          {c.name}
          {c.model ? <span className="muted"> · {c.model}</span> : null}
        </h4>
        <span className="spacer" />
        {c.indicative && <span className="pill warn">indicative</span>}
        {qs && (
          <>
            <IconLink
              icon="csv"
              label="CSV"
              className="button"
              href={`/api/prices/costing.csv?${qs}`}
            />
            <IconLink
              icon="pdf"
              label="PDF"
              className="button"
              href={`/api/prices/costing.pdf?${qs}`}
              target="_blank"
              rel="noreferrer"
            />
          </>
        )}
      </div>
      <p className="muted">
        {c.facts.piece} pieces · {c.facts.fabric_m?.toFixed(2)} m of roll{" "}
        {c.fabric_nested
          ? "nested on the pieces' shape"
          : "in the cut plan's rows"}
        {!c.fabric_nested && c.facts.fabric_m_nest
          ? ` (nested: ${c.facts.fabric_m_nest.toFixed(2)} m)`
          : ""}{" "}
        · {c.facts.seam_m?.toFixed(1)} m of seam · {c.facts.hem_m?.toFixed(1)} m
        of hem · {c.facts.vent} vents · {c.facts.cord_m?.toFixed(1)} m of cord ·
        fabric {c.fabric.name} · 1 EUR ={" "}
        {c.exchange.idr_per_eur.toLocaleString("en-GB")} IDR ({c.exchange.date})
      </p>
      <table className="list costing-lines">
        <thead>
          <tr>
            <th>Item</th>
            <th>How</th>
            <th>Quantity</th>
            <th>Unit price</th>
            <th>EUR</th>
            <th>IDR</th>
          </tr>
        </thead>
        <tbody>
          {c.lines.map((x: CostLine) => (
            <tr key={x.section + x.code} className={`static ${x.section}`}>
              <td>
                <span className="muted">{x.section}</span> {x.name}
              </td>
              <td className="muted">{x.note}</td>
              <td>
                {x.qty.toLocaleString("en-GB", {
                  maximumFractionDigits: 3,
                })}{" "}
                {x.unit}
              </td>
              <td>{money(x.unit_price, x.currency)}</td>
              <td>{eur(x.eur)}</td>
              <td className="muted">{idr(x.idr)}</td>
            </tr>
          ))}
          <tr className="static total">
            <td colSpan={2}>
              Cost price{" "}
              <span className="muted">
                (fabric {eur(c.fabric_eur)} · components {eur(c.components_eur)}
                {c.materials_markup_eur
                  ? ` · ${num(c.materials_markup_pct ?? 0, 1)} % on materials ${eur(c.materials_markup_eur)}`
                  : ""}
                {c.labour_in_cost === false
                  ? `; ${Math.round(c.labour_minutes)} min of work, not priced`
                  : ` · labour ${eur(c.labour_eur)}, ${Math.round(c.labour_minutes)} min`}
                )
              </span>
            </td>
            <td />
            <td />
            <td>{eur(c.cost_eur)}</td>
            <td>{idr(c.cost_idr)}</td>
          </tr>
        </tbody>
      </table>
      <div className="prices-channels">
        {Object.entries(c.channels).map(([k, ch]) => (
          <div key={k} className="card channel-price" data-channel={k}>
            <h5>
              <Icon name="price" />
              {k.toUpperCase()}: {ch.name}
            </h5>
            <table className="list">
              <tbody>
                <tr className="static">
                  <td>Cost price</td>
                  <td>{eur(c.cost_eur)}</td>
                </tr>
                {ch.extras.map((e) => (
                  <tr key={e.code} className="static">
                    <td>+ {e.name}</td>
                    <td>{eur(e.eur)}</td>
                  </tr>
                ))}
                <tr className="static total">
                  <td>Landed cost</td>
                  <td>{eur(ch.landed_eur)}</td>
                </tr>
                <tr className="static">
                  <td>
                    Price ex VAT{" "}
                    <span className="muted">
                      {ch.fixed
                        ? "(fixed price)"
                        : `(${ch.method} ${ch.pct} % on the ${ch.base === "landed" ? "landed" : "cost"} price)`}
                    </span>
                  </td>
                  <td>{eur(ch.net_eur)}</td>
                </tr>
                <tr className="static">
                  <td>VAT {ch.vat_pct} %</td>
                  <td>{eur(ch.vat_eur)}</td>
                </tr>
                <tr className="static">
                  <td>Price incl. VAT</td>
                  <td>{eur(ch.gross_eur)}</td>
                </tr>
                <tr className="static total">
                  <td>
                    Shown price{" "}
                    <span className="muted">
                      ({ch.show_vat ? "incl." : "ex"} VAT)
                    </span>
                  </td>
                  <td>{eur(ch.shown_eur)}</td>
                </tr>
                <tr className="static">
                  <td>Margin</td>
                  <td>
                    {eur(ch.margin_eur)}{" "}
                    <span className="muted">({ch.margin_pct} %)</span>
                  </td>
                </tr>
                {Object.entries(ch.accessories).map(([code, a]) => (
                  <tr key={code} className="static">
                    <td>
                      Sold with it: {a.count} × {code}
                    </td>
                    <td>{eur(a.shown_eur)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
    </section>
  );
}

// ---- Versions -----------------------------------------------------------------------------------

function Versions({ edit, onChange }: { edit: boolean; onChange: () => void }) {
  const [vs, setVs] = useState<PriceVersion[] | null>(null);
  const [msg, setMsg] = useState("");
  const load = useCallback(() => {
    prices
      .versions()
      .then((r) => setVs(r.versions))
      .catch((e) => setMsg(String(e)));
  }, []);
  useEffect(load, [load]);
  const intro = (
    <Intro>
      <b>The history of the prices.</b>
      <Info label="About this part">
        <p>
          Every publish stores the whole price set as a new version, with who,
          when and the note you wrote. The newest is <b>live</b>: the shop, the
          configurator and every costing use it.
        </p>
        <p>
          <b>Roll back</b> makes an older version live again; that too is stored
          as a new version, so nothing is ever lost.
        </p>
      </Info>
    </Intro>
  );
  if (!vs)
    return (
      <>
        {intro}
        <p className="muted">{msg || "Loading…"}</p>
      </>
    );
  if (!vs.length)
    return (
      <>
        {intro}
        <p className="muted">
          Nothing published yet: the shop uses the documented defaults.
        </p>
      </>
    );
  return (
    <>
      {intro}
      <section className="card">
        <h4>
          <Icon name="history" />
          Published versions
        </h4>
        {msg && <p className="error">{msg}</p>}
        <table className="list">
          <thead>
            <tr>
              <th>Version</th>
              <th>When</th>
              <th>Who</th>
              <th>Note</th>
              <th>Fabric / m</th>
              <th>B2C</th>
              <th>B2B</th>
              {edit && <th />}
            </tr>
          </thead>
          <tbody>
            {vs.map((v, i) => (
              <tr key={v.version} className="static">
                <td>
                  {v.version}
                  {i === 0 && <span className="pill">live</span>}
                </td>
                <td>{when(v.created)}</td>
                <td>{v.username}</td>
                <td>{v.note}</td>
                <td>
                  {v.data.fabrics[0]?.price} {v.data.fabrics[0]?.currency}
                </td>
                <td>
                  {v.data.channels.b2c.method} {v.data.channels.b2c.pct} %
                </td>
                <td>
                  {v.data.channels.b2b.method} {v.data.channels.b2b.pct} %
                </td>
                {edit && (
                  <td>
                    {i > 0 && (
                      <IconButton
                        icon="roll-back"
                        label="Roll back to this"
                        onClick={async () => {
                          if (
                            !window.confirm(
                              `Make version ${v.version} live again? It is stored as a new version; the shop changes at once.`,
                            )
                          )
                            return;
                          try {
                            await prices.rollback(v.version);
                            load();
                            onChange();
                          } catch (e) {
                            setMsg(String(e));
                          }
                        }}
                      />
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}
