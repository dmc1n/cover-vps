// The marker (ADR-187, ADR-189): the cover's cut pieces nested on the fabric roll, as the
// nightly nest (Sparrow) laid them; drawn here from GET /api/models/{id}/marker, with the
// roll's length and how much of it the pieces use. The DXF (for the cutting table) waits for
// the Desk's approval like cut.dxf; the SVG is the same picture to download or print.
import { useEffect, useMemo, useState } from "react";
import { Icon, Info } from "./icons";

interface MarkerDoc {
  length_mm: number;
  usable_mm: number;
  area_m2: number;
  efficiency: number;
  pieces: number;
  engine: string;
  outlines: { name: string; points: [number, number][] }[];
}

/** A soft colour per piece name: the same piece always the same hue. */
function hue(name: string): number {
  let h = 0;
  for (const c of name.replace(/-\d+$/, ""))
    h = (h * 31 + c.charCodeAt(0)) % 360;
  return h;
}

export function Marker({
  id,
  stamp,
  dxfOk,
}: {
  id: string;
  stamp: number;
  dxfOk: boolean;
}) {
  const [doc, setDoc] = useState<MarkerDoc | null>(null);
  const [msg, setMsg] = useState("");
  useEffect(() => {
    setDoc(null);
    setMsg("");
    fetch(`/api/models/${id}/marker`)
      .then(async (r) => {
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail ?? r.statusText);
        setDoc(d);
      })
      .catch((e) => setMsg(e instanceof Error ? e.message : String(e)));
  }, [id, stamp]);
  const shapes = useMemo(
    () =>
      (doc?.outlines ?? []).map((o) => {
        const xs = o.points.map((p) => p[0]);
        const ys = o.points.map((p) => p[1]);
        return {
          name: o.name,
          d: o.points.map((p) => `${p[0]},${p[1]}`).join(" "),
          cx: (Math.min(...xs) + Math.max(...xs)) / 2,
          cy: (Math.min(...ys) + Math.max(...ys)) / 2,
          small: Math.min(
            Math.max(...xs) - Math.min(...xs),
            Math.max(...ys) - Math.min(...ys),
          ),
        };
      }),
    [doc],
  );
  if (!doc)
    return <p className="muted marker-empty">{msg || "Loading the marker…"}</p>;
  const L = doc.length_mm;
  const W = doc.usable_mm;
  const pad = 30;
  return (
    <section className="marker">
      <div className="row marker-head">
        <strong>
          On the roll: {(L / 1000).toFixed(2)} m × {(W / 10).toFixed(0)} cm
        </strong>
        <span className="muted">
          {Math.round(doc.efficiency * 100)}% of the fabric used · {doc.pieces}{" "}
          pieces · {doc.area_m2.toFixed(2)} m²
        </span>
        <Info label="About the marker">
          How the cut pieces lie on the fabric roll, nested every night
          (Sparrow, ADR-187): the length is what the costing uses when the price
          set takes the nested metres. The cutting table may nest them its own
          way.
        </Info>
        <span className="marker-files">
          <a
            className="btn"
            href={`/api/models/${id}/marker.svg?v=${stamp}`}
            target="_blank"
            rel="noreferrer"
            title="The marker as a picture (SVG)"
          >
            <Icon name="cutting-file" />
            SVG
          </a>
          {dxfOk ? (
            <a
              className="btn dxf"
              href={`/api/models/${id}/marker.dxf?v=${stamp}`}
              download
              title="The marker for the cutting table (DXF)"
            >
              <Icon name="dxf" size={16} />
              Marker DXF
            </a>
          ) : (
            <span
              className="muted"
              title="Approve this cover on the Desk first, as for cut.dxf"
            >
              <Icon name="lock" size={13} /> Marker DXF after approval
            </span>
          )}
        </span>
      </div>
      <div className="marker-roll">
        <svg
          viewBox={`${-pad} ${-pad} ${L + 2 * pad} ${W + 2 * pad}`}
          role="img"
          aria-label={`Marker: ${doc.pieces} pieces on ${(L / 1000).toFixed(2)} m of roll`}
        >
          <rect className="marker-fabric" x={0} y={0} width={L} height={W} />
          <g transform={`translate(0 ${W}) scale(1 -1)`}>
            {shapes.map((s, i) => (
              <polygon
                key={i}
                points={s.d}
                style={{ fill: `hsl(${hue(s.name)} 60% 80%)` }}
                className="marker-piece"
              >
                <title>{s.name}</title>
              </polygon>
            ))}
          </g>
          {shapes.map((s, i) => (
            <text
              key={i}
              x={s.cx}
              y={W - s.cy}
              className="marker-label"
              style={{ fontSize: Math.max(18, Math.min(45, s.small / 4)) }}
            >
              {s.name.toUpperCase()}
            </text>
          ))}
        </svg>
      </div>
    </section>
  );
}
