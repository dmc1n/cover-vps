// A cover's open sides (zip sets, ADR-169): the side walls that become removable panels, zipped
// in up both verticals and over the top, so the cover can be zipped to another one by a double
// zipper. Editors and admins choose them (features.connect_sides in cover.json); saving exports
// the cover again, and a Desk-approved cover goes back to waiting as for any change of its cut.
// The zip-set group is a dropdown (ZipGroup.tsx, as on the Desk card): the group alone is saved
// without an export, and an approval stays.
// The picture: the cover from above with its walls laid open round it, as a box opened flat
// (`connect.picture`); a wall that can open is clicked (or Enter/Space) to choose it.
import { useEffect, useState, type KeyboardEvent } from "react";
import type { Job } from "./api";
import { Heading } from "./icons";
import { useZipGroups, ZipGroupSelect } from "./ZipGroup";

type Pt = [number, number];
interface Plan {
  outline: Pt[];
  hem: Pt[] | null;
  zip: Pt[] | null;
  label: Pt;
}
interface Piece {
  name: string;
  id: string;
  why_not: string;
  zip_mm: number;
  plan: Plan | null;
}
interface Opening {
  piece: string;
  length_mm: number;
  hem_mm: number;
}
interface OpenSidesDoc {
  sides: string[];
  group: string;
  zipper: string;
  pieces: Piece[];
  openings: Opening[];
  can_edit: boolean;
}

export function OpenSides({
  id,
  stamp,
  onJob,
}: {
  id: string;
  stamp?: number;
  onJob: (j: Job) => void;
}) {
  const [doc, setDoc] = useState<OpenSidesDoc | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [group, setGroup] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  const [saved, setSaved] = useState(0);
  const groups = useZipGroups(saved);

  useEffect(() => {
    fetch(`/api/models/${id}/open-sides`)
      .then(async (r) => (r.ok ? ((await r.json()) as OpenSidesDoc) : null))
      .then((d) => {
        setDoc(d);
        if (d) {
          setChosen(d.sides);
          setGroup(d.group);
        }
      })
      .catch(() => setDoc(null));
  }, [id, stamp]);

  if (!doc) return null; // not flattened yet: nothing to open
  const walls = doc.pieces.filter((p) => !p.why_not);
  if (!walls.length && !doc.sides.length) return null;
  // the choice, not its order: a wall clicked off and on again is no change
  const same = (a: string[], b: string[]) =>
    [...a].sort().join(",") === [...b].sort().join(",");
  const sidesChanged = !same(chosen, doc.sides);
  const changed = sidesChanged || group !== doc.group;
  const save = async () => {
    setBusy(true);
    setMsg("");
    try {
      const r = await fetch(`/api/models/${id}/open-sides`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sides: chosen, group, run: true }),
      });
      const out = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(out.detail ?? `${r.status}`);
      setDoc({ ...doc, sides: out.sides, group: out.group });
      setGroup(out.group);
      setSaved((n) => n + 1);
      if (out.job) onJob(out.job as Job);
    } catch (e) {
      setMsg(String((e as Error).message ?? e));
    } finally {
      setBusy(false);
    }
  };
  const toggle = (name: string) => {
    setWhy("");
    setChosen((c) =>
      c.includes(name) ? c.filter((x) => x !== name) : [...c, name],
    );
  };
  // the last export's zipper run when it opened then, else the wall's own edges
  const zipCm = (p: Piece) => {
    const mm =
      (doc.sides.includes(p.name) &&
        doc.openings.find((o) => o.piece === p.name)?.length_mm) ||
      p.zip_mm;
    return Math.round(mm / 10);
  };
  const pictured = doc.pieces.some((p) => p.plan);

  return (
    <section className="card open-sides" data-testid="open-sides">
      <Heading
        icon="arrangements"
        info={
          <>
            A side wall that opens is a removable panel, zipped in up both sides
            and over the top ({doc.zipper}); the hem runs on. Covers with open
            sides zip together in a zip set (Arrangements) by a double zipper.
            Saving new sides exports the cover again; an approved cover goes
            back to the Desk. The group (only covers of one group are zipped
            together) is saved alone without an export, here or on the Desk
            card. The picture shows the cover from above with its walls laid
            open round it: click a wall to let it open (it turns blue, the
            dashed line is its zipper); a grey piece cannot open, click it to
            read why.
          </>
        }
        infoLabel="About open sides"
      >
        Open sides
      </Heading>
      {pictured && (
        <>
          <Picture
            pieces={doc.pieces}
            chosen={chosen}
            canEdit={doc.can_edit && !busy}
            zipCm={zipCm}
            onToggle={toggle}
            onWhy={setWhy}
          />
          <p
            className="muted open-sides-why"
            role="status"
            data-testid="open-sides-why"
          >
            {why ||
              (chosen.length
                ? `Opens: ${chosen
                    .map((n) => {
                      const p = doc.pieces.find((q) => q.name === n);
                      return p ? `${p.id} ${p.name}` : n;
                    })
                    .join(", ")}`
                : "No side opens")}
          </p>
        </>
      )}
      <details className="open-sides-more" open={!pictured}>
        <summary>List</summary>
        <ul className="open-sides-list">
          {walls.map((p) => {
            const on = chosen.includes(p.name);
            return (
              <li key={p.name}>
                <label>
                  <input
                    type="checkbox"
                    checked={on}
                    disabled={!doc.can_edit || busy}
                    onChange={() => toggle(p.name)}
                  />{" "}
                  {p.id} {p.name}
                </label>
                {on && <span className="muted"> zip {zipCm(p)} cm</span>}
              </li>
            );
          })}
        </ul>
      </details>
      <div className="row">
        <label>
          Group{" "}
          <ZipGroupSelect
            value={group}
            groups={groups}
            disabled={!doc.can_edit || busy}
            onChange={setGroup}
          />
        </label>
        {doc.can_edit && (
          <button
            className="primary"
            disabled={!changed || busy}
            aria-label={
              sidesChanged
                ? "Save the open sides and export the cover again"
                : "Save the open sides' group (no export: an approval stays)"
            }
            onClick={() => void save()}
          >
            {busy ? "Saving…" : sidesChanged ? "Save & export" : "Save"}
          </button>
        )}
      </div>
      {msg && <p className="error">{msg}</p>}
    </section>
  );
}

const pts = (p: Pt[]) => p.map(([x, y]) => `${x},${-y}`).join(" ");

/** The cover from above, its walls laid open round it: the walls that can open are buttons. */
function Picture({
  pieces,
  chosen,
  canEdit,
  zipCm,
  onToggle,
  onWhy,
}: {
  pieces: Piece[];
  chosen: string[];
  canEdit: boolean;
  zipCm: (p: Piece) => number;
  onToggle: (name: string) => void;
  onWhy: (text: string) => void;
}) {
  const drawn = pieces.filter((p) => p.plan);
  const all = drawn.flatMap((p) => p.plan!.outline);
  const xs = all.map((q) => q[0]);
  const ys = all.map((q) => -q[1]); // the screen's down is the plan's front
  const x0 = Math.min(...xs);
  const y0 = Math.min(...ys);
  const size = Math.max(Math.max(...xs) - x0, Math.max(...ys) - y0);
  const pad = size * 0.04;
  const font = size * 0.034;
  const box = [
    x0 - pad,
    y0 - pad,
    Math.max(...xs) - x0 + 2 * pad,
    Math.max(...ys) - y0 + 2 * pad,
  ];
  // the tops first, so a wall's line is never under a top
  const order = [...drawn].sort(
    (a, b) => Number(!!a.plan!.hem) - Number(!!b.plan!.hem),
  );
  return (
    <svg
      className="open-sides-pic"
      viewBox={box.join(" ")}
      role="group"
      aria-label="The cover from above, its walls laid open round it"
      data-testid="open-sides-pic"
    >
      {order.map((p) => {
        const plan = p.plan!;
        const can = !p.why_not;
        const on = chosen.includes(p.name);
        const [lx, ly] = plan.label;
        const label = (
          <>
            <text
              x={lx}
              y={-ly}
              fontSize={font}
              textAnchor="middle"
              dominantBaseline="middle"
            >
              {p.id}
            </text>
            {on && (
              <text
                x={lx}
                y={-ly + font * 1.2}
                fontSize={font * 0.8}
                textAnchor="middle"
                dominantBaseline="middle"
                className="os-len"
              >
                zip {zipCm(p)} cm
              </text>
            )}
          </>
        );
        if (!can) {
          const why = `${p.id} ${p.name} cannot open: ${p.why_not}`;
          return (
            <g
              key={p.name}
              className="os-piece os-fixed"
              data-piece={p.name}
              onClick={() => onWhy(why)}
            >
              <title>{why}</title>
              <polygon points={pts(plan.outline)} />
              {label}
            </g>
          );
        }
        const name = `${p.id} ${p.name}: ${on ? "opens" : "sewn in"}, zipper ${zipCm(p)} cm`;
        const toggle = () => onToggle(p.name);
        const key = (e: KeyboardEvent) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            toggle();
          }
        };
        return (
          <g
            key={p.name}
            className={`os-piece os-wall${on ? " on" : ""}${canEdit ? " live" : ""}`}
            data-piece={p.name}
            data-testid={`open-side-${p.name}`}
            {...(canEdit
              ? {
                  role: "button",
                  tabIndex: 0,
                  "aria-pressed": on,
                  "aria-label": name,
                  onClick: toggle,
                  onKeyDown: key,
                }
              : { "aria-label": name })}
          >
            <title>
              {canEdit
                ? `${p.id} ${p.name}: ${on ? "opens (click to sew it in)" : "click to let it open"}`
                : name}
            </title>
            <polygon points={pts(plan.outline)} />
            {on && plan.zip && (
              <polyline className="os-zip" points={pts(plan.zip)} />
            )}
            {label}
          </g>
        );
      })}
    </svg>
  );
}
