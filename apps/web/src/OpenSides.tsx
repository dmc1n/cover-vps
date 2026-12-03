// A cover's open sides (zip sets, ADR-169): the side walls that become removable panels, zipped
// in up both verticals and over the top, so the cover can be zipped to another one by a double
// zipper. Editors and admins choose them (features.connect_sides in cover.json); saving exports
// the cover again, and a Desk-approved cover goes back to waiting as for any change of its cut.
import { useEffect, useState } from "react";
import type { Job } from "./api";
import { Heading } from "./icons";

interface Piece {
  name: string;
  id: string;
  why_not: string;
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
  const changed =
    chosen.join(",") !== doc.sides.join(",") || group !== doc.group;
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
      if (out.job) onJob(out.job as Job);
    } catch (e) {
      setMsg(String((e as Error).message ?? e));
    } finally {
      setBusy(false);
    }
  };
  const run = (p: string) =>
    doc.openings.find((o) => o.piece === p)?.length_mm ?? null;

  return (
    <section className="card open-sides" data-testid="open-sides">
      <Heading
        icon="arrangements"
        info={
          <>
            A side wall that opens is a removable panel, zipped in up both sides
            and over the top ({doc.zipper}); the hem runs on. Covers with open
            sides zip together in a zip set (Arrangements) by a double zipper.
            Saving exports the cover again; an approved cover goes back to the
            Desk.
          </>
        }
        infoLabel="About open sides"
      >
        Open sides
      </Heading>
      <ul className="open-sides-list">
        {walls.map((p) => {
          const on = chosen.includes(p.name);
          const mm = run(p.name);
          return (
            <li key={p.name}>
              <label>
                <input
                  type="checkbox"
                  checked={on}
                  disabled={!doc.can_edit || busy}
                  onChange={() =>
                    setChosen((c) =>
                      on ? c.filter((x) => x !== p.name) : [...c, p.name],
                    )
                  }
                />{" "}
                {p.id} {p.name}
              </label>
              {mm !== null && doc.sides.includes(p.name) && (
                <span className="muted"> zipper {(mm / 10).toFixed(0)} cm</span>
              )}
            </li>
          );
        })}
      </ul>
      <div className="row">
        <label>
          Group{" "}
          <input
            value={group}
            disabled={!doc.can_edit || busy}
            placeholder="e.g. aspen"
            aria-label="Zip set group"
            onChange={(e) => setGroup(e.target.value)}
          />
        </label>
        {doc.can_edit && (
          <button
            className="primary"
            disabled={!changed || busy}
            aria-label="Save the open sides and export the cover again"
            onClick={() => void save()}
          >
            {busy ? "Saving…" : "Save & export"}
          </button>
        )}
      </div>
      {msg && <p className="error">{msg}</p>}
    </section>
  );
}
