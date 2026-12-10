// The Desk card's 3D (ADR-181; Rick, 10 Dec 2026: "we zouden graag de zip in het 3d model in de
// desk laten zien", both steps): our cover with its own zippers (the Viewer, ADR-180), or, for a
// cover that belongs to a saved zip set, **Zip set in 3D**: the set's members placed together
// with the double zippers between them (ZipSet3D, as on Arrangements → 3D). One WebGL view at a
// time: choosing one lets the other's renderer go (an iPad's memory, ADR-154).
import { useEffect, useState, type ReactNode } from "react";
import { MEMBER_COLOURS } from "./ArrangementPlan";
import { Icon, Info } from "./icons";
import { ZipSet3D } from "./lazy3d";
import { arrangementHref } from "./nav";

/** A saved zip set this cover is in (GET /api/models/<id>/zip-sets). */
export interface ZipSetOf {
  id: string;
  name: string;
  family: string;
  members: {
    model_id: string;
    x_mm: number;
    y_mm: number;
    rot_deg: number;
    mirror: boolean;
  }[];
  connections: number;
}

export function DeskCover3D({
  id,
  zip,
  children,
}: {
  id: string;
  /** the card's cover has open sides: only then can it be in a zip set */
  zip: boolean;
  /** our cover's own 3D (the Viewer, or its picture) */
  children: ReactNode;
}) {
  const [sets, setSets] = useState<ZipSetOf[]>([]);
  const [look, setLook] = useState("cover"); // "cover" or the id of the set shown
  useEffect(() => {
    setLook("cover");
    setSets([]);
    if (!zip) return;
    let alive = true;
    fetch(`/api/models/${encodeURIComponent(id)}/zip-sets`)
      .then((r) => (r.ok ? r.json() : { sets: [] }))
      .then((d: { sets?: ZipSetOf[] }) => alive && setSets(d.sets ?? []))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [id, zip]);
  const set = sets.find((s) => s.id === look) ?? null;
  return (
    <figure className="d-3d">
      <figcaption>
        <span className="d-3d-title">
          {set ? "Zip set in 3D" : "Our cover"}
        </span>
        {sets.length > 0 && (
          <span
            className="seg d-3d-look"
            role="group"
            aria-label="Our cover or its zip set"
          >
            <button
              type="button"
              className={set ? "" : "on"}
              aria-pressed={!set}
              title="Our cover alone, with its own zippers"
              data-testid="d-3d-cover"
              onClick={() => setLook("cover")}
            >
              <Icon name="3d" /> Cover
            </button>
            {sets.length === 1 && (
              <button
                type="button"
                className={set ? "on" : ""}
                aria-pressed={!!set}
                aria-label={`Zip set in 3D: ${sets[0].name}`}
                title={`${sets[0].name}: its ${sets[0].members.length} covers placed together, the double zippers between them`}
                data-testid="d-3d-zipset"
                onClick={() => setLook(sets[0].id)}
              >
                <Icon name="zipper" /> Zip set in 3D
              </button>
            )}
          </span>
        )}
        {sets.length > 1 && (
          // several saved sets: one list, so the caption never runs off the card
          <select
            className="d-3d-sets"
            aria-label="Zip set in 3D"
            title="The zip sets this cover is in: each one's covers placed together, the double zippers between them"
            data-testid="d-3d-sets"
            value={set?.id ?? ""}
            onChange={(e) => setLook(e.target.value || "cover")}
          >
            <option value="">Zip set in 3D…</option>
            {sets.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} ({s.members.length} covers)
              </option>
            ))}
          </select>
        )}
      </figcaption>
      {set ? (
        <div className="d-zip3d">
          <ZipSet3D
            members={set.members}
            saved={set.id}
            colours={MEMBER_COLOURS}
          />
          <p className="d-zip3d-foot">
            <a href={arrangementHref(set.id)}>
              <Icon name="arrangements" size={14} /> {set.name}
            </a>
            <Info label="About the zip set in 3D">
              each cover as the zip set places it, its panels and furniture;
              green: a double zipper between two covers, red: one that does not
              fit, amber: an open side with its own panel zipped in
            </Info>
          </p>
        </div>
      ) : (
        children
      )}
    </figure>
  );
}
