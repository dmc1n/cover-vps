import { Info, Icon, StatusChip } from "./icons";
// Arrangements (ADR-089): furniture from the catalogue placed together, then one cover over the
// whole. The top view shows each member's real footprint; drag to move, turn by 90°, mirror,
// or snap one member against another's side. "Build cover" makes the arrangement a model
// (arr-<name>) and calculates its cover like any model. "Send to the Desk" puts it before Rens or
// Wout for approval; a change after that sends it back for approval by itself (ADR-115).
// Connections (ADR-167) drawn by hand before ADR-169 are still shown and kept; none are drawn now.
// Zip sets (ADR-169): each member keeps its own cover. Dropping a member snaps it open side to
// open side on the real hem lines; a connection (a double zipper) is made wherever two open
// sides touch. Saving keeps the set (no cover is built); its price is its members' plus the
// double zippers.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, jobFinished, type Job, type ModelBrief } from "./api";
import { arrangementHref, deskHref, isEditor, modelHref } from "./nav";
import { useSession } from "./Session";
import { ZipSet3D } from "./lazy3d";

interface Member {
  model_id: string;
  x_mm: number;
  y_mm: number;
  rot_deg: number;
  mirror: boolean;
}
/** One end of a connection: a point on a member's outline, in the plan (mm). */
interface End {
  member: number;
  x_mm: number;
  y_mm: number;
  piece?: string; // a zip set's: the open side (ADR-169)
}
/** A connection between two members (ADR-167); a zip set's double zipper (ADR-169). */
interface Connection {
  id?: string;
  type: string;
  a: End;
  b: End;
  length_mm?: number;
  joint_mm?: number;
  connector?: { name: string; length_mm: number; sliders: number };
  refused?: string;
}
/** A member's open side as placed: its hem line from a to b (ADR-169). */
interface ZipSide {
  member: number;
  piece: string;
  a: number[];
  b: number[];
  length_mm: number;
  connected: boolean;
}
interface ZipView {
  open_sides: ZipSide[];
  connections: Connection[];
  connectors: { name: string; length_mm: number; sliders: number }[];
  /** one family per set (owner, 9 Dec 2026): the groups every member shares, the one it is */
  families?: string[];
  family?: string;
  problem?: string;
}
/** The covers a zip set can take, by family (GET /api/arrangements/zip-candidates). */
interface ZipCandidates {
  covers: { model_id: string; groups: string[]; sides: string[] }[];
  families: { name: string; covers: string[] }[];
  without: string[];
}
/** A zip set's price (GET /api/prices/set/<id>). */
interface SetPrice {
  members: { model: string; shown: Record<string, number> }[];
  lines: {
    code: string;
    name: string;
    qty: number;
    unit: string;
    eur: number;
    note: string;
  }[];
  connectors_cost_eur: number;
  cost_eur: number;
  missing: string[];
  channels: Record<
    string,
    {
      name: string;
      show_vat: boolean;
      members_shown_eur: number;
      connectors_shown_eur: number;
      shown_eur: number;
    }
  >;
}
const eur = (v: number) =>
  `€ ${v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const CONNECTION_NAMES: Record<string, string> = {
  zipper: "Zipper",
  "zipper-double": "Double zipper",
  keder: "Keder",
  velcro: "Velcro",
  snap: "Snaps",
};
const span = (c: Connection) =>
  c.length_mm ?? Math.hypot(c.b.x_mm - c.a.x_mm, c.b.y_mm - c.a.y_mm);

interface Outline {
  model_id: string;
  size_mm: number[];
  outline_mm: number[][][];
}
interface Settings {
  gap_mm: number;
  grid_mm: number;
  rotation_step_deg: number;
  footprint?: string;
}
/** One plan the cover can take, seen from above at the hem (ADR-095). */
interface Plan {
  footprint: string;
  outline_mm: number[][];
  size_mm: number[];
  area_m2: number;
  empty_m2: number;
  rects_mm: number[][][];
}

const PLAN_NAMES: Record<string, [string, string]> = {
  follow: [
    "Follow the products (sharp corners)",
    "Each piece's own outline joined; straight walls, right-angled inner corners.",
  ],
  box: [
    "One rectangle around everything",
    "A simple box over the whole arrangement; spans open corners.",
  ],
  smooth: [
    "Smoothed outline",
    "The tightest box with slanted walls; cuts open corners diagonally.",
  ],
};

/** A small top view of one plan: the pieces in grey, the cover's outline in red. */
function PlanPreview({ plan }: { plan: Plan }) {
  const pts = [...plan.outline_mm, ...plan.rects_mm.flat()];
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const y0 = Math.min(...ys);
  const y1 = Math.max(...ys);
  const pad = Math.max(x1 - x0, y1 - y0) * 0.06;
  const w = x1 - x0 + 2 * pad;
  const line = w / 150;
  const poly = (ring: number[][]) =>
    ring.map(([x, y]) => `${x},${-y}`).join(" ");
  return (
    <svg
      viewBox={`${x0 - pad} ${-(y1 + pad)} ${w} ${y1 - y0 + 2 * pad}`}
      preserveAspectRatio="xMidYMid meet"
    >
      {plan.rects_mm.map((r, i) => (
        <polygon
          key={i}
          points={poly(r)}
          className="member"
          strokeWidth={line / 2}
        />
      ))}
      <polygon
        points={poly(plan.outline_mm)}
        className="cover"
        strokeWidth={line}
      />
    </svg>
  );
}
/** Where an arrangement stands at the Desk (ADR-115). */
interface DeskInfo {
  status: string;
  at_desk: boolean;
  dxf_ok: boolean;
  sent: { by: string; time: number } | null;
  approved: { by: string; time: number } | null;
  produced: { by: string; time: number } | null;
  rejected: {
    by: string;
    time: number;
    reasons?: string[];
    text?: string;
  } | null;
  last: { action: string; by: string; time: number; text?: string } | null;
  /** Rens's and Wout's approvals while it waits (ADR-183); null with one approval */
  approvals?: { name: string; label: string; ok: boolean }[] | null;
}
interface Listed {
  id: string;
  name: string;
  size_mm: number[];
  members: string[];
  stale: string[];
  built: boolean;
  kind?: string;
  desk?: DeskInfo;
}

const when = (t: number) =>
  new Date(t * 1000).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });

/** The arrangement's place in the approval workflow, in words, with what to do next. */
function deskWords(d: DeskInfo): [string, string] {
  if (d.status === "approved" && d.approved)
    return [
      "approved",
      `Approved by ${d.approved.by} on ${when(d.approved.time)}`,
    ];
  if (d.status === "produced" && d.produced)
    return ["approved", `Produced (${when(d.produced.time)})`];
  if (d.status === "rejected" && d.rejected)
    return [
      "rejected",
      `Rejected by ${d.rejected.by} on ${when(d.rejected.time)}: ${[...(d.rejected.reasons ?? []), d.rejected.text ?? ""].filter(Boolean).join(" · ") || "no reason given"}`,
    ];
  if (d.status === "ai-checked" && d.sent) {
    const again =
      d.last && d.last.action.startsWith("changed after")
        ? ` again (${d.last.action}: ${d.last.text ?? ""})`
        : "";
    return [
      "waiting",
      `Waiting for approval at the Desk${again} · sent by ${d.sent.by} on ${when(d.sent.time)}`,
    ];
  }
  return ["new", "Not at the Desk yet"];
}

function DeskStatus({
  id,
  desk,
  built,
  running,
  onSend,
}: {
  id: string;
  desk: DeskInfo | null;
  built: boolean;
  running: boolean;
  onSend: () => void;
}) {
  if (!desk) return null;
  const [tone, words] = deskWords(desk);
  const canSend =
    built &&
    !running &&
    (desk.status === "new" ||
      desk.status === "rejected" ||
      (desk.status === "ai-checked" && !desk.sent));
  return (
    <div className={`arrange-desk t-${tone}`} data-testid="arr-desk-status">
      <StatusChip status={desk.status}>{words}</StatusChip>
      {tone === "approved" && (
        <span className="muted">
          The cutting-table DXF is available. Changing the plan or the pieces
          and building again sends it back for approval.
        </span>
      )}
      {tone === "waiting" && (
        <span className="muted">
          {desk.approvals?.length
            ? `${desk.approvals.map((a) => (a.ok ? `${a.label} ✓` : `${a.label} waiting`)).join(", ")}: both approve it at the Desk; the DXF for the cutting table waits until then.`
            : "An approver approves it at the Desk; the DXF for the cutting table waits until then."}
        </span>
      )}
      {tone === "rejected" && (
        <span className="muted">
          Change it and build again: it goes back to the Desk by itself.
        </span>
      )}
      {tone === "new" && (
        <span className="muted">
          {built
            ? "When the cover looks right, send it to the Desk for approval. The DXF for the cutting table waits for the approval."
            : "Build the cover first, then send it to the Desk for approval."}
        </span>
      )}
      <div className="row">
        {canSend && (
          <button className="primary" onClick={onSend}>
            {desk.status === "rejected"
              ? "Send to the Desk again"
              : "Send to the Desk"}
          </button>
        )}
        {(desk.at_desk || desk.sent) && (
          <a href={deskHref(id)}>Open its Desk card ↗</a>
        )}
      </div>
    </div>
  );
}

async function call<T>(
  url: string,
  body?: unknown,
  method?: string,
): Promise<T> {
  const r = await fetch(url, {
    method: method ?? (body === undefined ? "GET" : "POST"),
    headers:
      body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail ?? `${r.status}`);
  return data as T;
}

/** A member's footprint as it stands: mirrored, turned, its box middle at (x, y) — as the
 * engine places it (coverengine/arrange.py). */
function placedRings(o: Outline, m: Member): number[][][] {
  const a = (m.rot_deg * Math.PI) / 180;
  const c = Math.cos(a);
  const s = Math.sin(a);
  const rings = o.outline_mm.map((ring) =>
    ring.map(([x0, y0]) => {
      const x = m.mirror ? -x0 : x0;
      return [x * c - y0 * s, x * s + y0 * c];
    }),
  );
  const all = rings.flat();
  const xs = all.map((p) => p[0]);
  const ys = all.map((p) => p[1]);
  const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
  const cy = (Math.min(...ys) + Math.max(...ys)) / 2;
  return rings.map((r) =>
    r.map(([x, y]) => [x - cx + m.x_mm, y - cy + m.y_mm]),
  );
}

const COLOURS = [
  "#778074",
  "#b08d57",
  "#5f7a8a",
  "#8a6f5f",
  "#6e776b",
  "#9a8a5a",
];

export function Arrangements({ openId }: { openId?: string | null } = {}) {
  const { user } = useSession();
  const editor = isEditor(user);
  const [models, setModels] = useState<ModelBrief[]>([]);
  const [listed, setListed] = useState<Listed[]>([]);
  const [settings, setSettings] = useState<Settings>({
    gap_mm: 0,
    grid_mm: 10,
    rotation_step_deg: 90,
  });
  const [members, setMembers] = useState<Member[]>([]);
  const [outlines, setOutlines] = useState<Record<string, Outline>>({});
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [sel, setSel] = useState<number | null>(null);
  const [search, setSearch] = useState("");
  const [msg, setMsg] = useState("");
  const [note, setNote] = useState(""); // what a click did, not an error
  // the saved arrangement a switch of kind started from: switching back reopens it
  const [from, setFrom] = useState<{
    id: string;
    kind: "cover" | "zip";
  } | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [built, setBuilt] = useState<string | null>(null);
  const [snapTo, setSnapTo] = useState<number>(0);
  const [side, setSide] = useState("right");
  const [align, setAlign] = useState("back");
  // the cover's plan, chosen before the cover is built (ADR-095)
  const [plans, setPlans] = useState<Plan[]>([]);
  const [plansFor, setPlansFor] = useState("");
  const [footprint, setFootprint] = useState("follow");
  const [builtFootprint, setBuiltFootprint] = useState<string | null>(null);
  // where the arrangement being edited stands at the Desk (ADR-115)
  const [desk, setDesk] = useState<DeskInfo | null>(null);
  const [hasCover, setHasCover] = useState(false);
  // connections drawn between members before ADR-169 (ADR-167): shown and kept, not drawn now
  const [connections, setConnections] = useState<Connection[]>([]);
  // one cover over everything, or a zip set (ADR-169): its open sides, connections, price
  const [kind, setKind] = useState<"cover" | "zip">("cover");
  const [zipView, setZipView] = useState<ZipView | null>(null);
  // the zip set's family: only covers of that family are offered (owner, 9 Dec 2026)
  const [family, setFamily] = useState("");
  const [cands, setCands] = useState<ZipCandidates | null>(null);
  const [finding, setFinding] = useState(false); // the search box has the focus
  const [setPrice, setSetPrice] = useState<SetPrice | null>(null);
  // a zip set seen from above (the plan) or in 3D: each member's own cover (ADR-181)
  const [look, setLook] = useState<"plan" | "3d">("plan");
  const svgRef = useRef<SVGSVGElement>(null);
  const drag = useRef<{
    i: number;
    x: number;
    y: number;
    mx: number;
    my: number;
  } | null>(null);

  const reload = useCallback(() => {
    call<Listed[]>("/api/arrangements")
      .then(setListed)
      .catch(() => undefined);
  }, []);
  useEffect(() => {
    api
      .models()
      .then((ms) =>
        setModels(
          ms.filter(
            (m) => !m.id.startsWith("arr-") && m.files.includes("model.glb"),
          ),
        ),
      );
    call<Settings>("/api/arrangements/settings")
      .then((s) => {
        setSettings(s);
        if (s.footprint) setFootprint(s.footprint);
      })
      .catch(() => undefined);
    reload();
  }, [reload]);

  const need = useMemo(
    () =>
      [...new Set(members.map((m) => m.model_id))].filter(
        (id) => !outlines[id],
      ),
    [members, outlines],
  );
  useEffect(() => {
    for (const id of need)
      call<Outline>(`/api/arrangements/outline/${id}`)
        .then((o) => setOutlines((cur) => ({ ...cur, [id]: o })))
        .catch((e) => setMsg(String(e.message ?? e)));
  }, [need]);

  // the plans to choose from, asked again a moment after the pieces stop moving
  const placement = JSON.stringify([members, settings.gap_mm]);
  // a zip set's open sides and connections as placed; also tells whether every member opens
  const zipPlacement = JSON.stringify([members, family]);
  useEffect(() => {
    if (!members.length) {
      setZipView(null);
      return;
    }
    const t = setTimeout(() => {
      call<ZipView>("/api/arrangements/zip", {
        members,
        family: family || undefined,
      })
        .then((v) => {
          setZipView(v);
          // the set is the family its members share: chosen for you when there is one
          if (kind === "zip" && v.family && !family) setFamily(v.family);
        })
        .catch(() => setZipView(null));
    }, 400);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zipPlacement]);
  useEffect(() => {
    if (kind !== "zip" || cands) return;
    call<ZipCandidates>("/api/arrangements/zip-candidates")
      .then(setCands)
      .catch(() => undefined);
  }, [kind, cands]);
  // the families the set can still be: any while empty, else those every member shares
  const familyChoices =
    !members.length || !zipView
      ? (cands?.families.map((f) => f.name) ?? [])
      : (zipView.families ?? []);
  const groupsOf = (id: string) =>
    cands?.covers.find((c) => c.model_id === id)?.groups ?? [];
  const familyProblem = kind === "zip" ? (zipView?.problem ?? "") : "";
  const zipOk =
    members.length > 0 &&
    !!zipView &&
    members.every((_, k) => zipView.open_sides.some((s) => s.member === k));
  useEffect(() => {
    if (kind !== "zip" || !built || !editor) {
      setSetPrice(null);
      return;
    }
    call<SetPrice>(`/api/prices/set/${built}`)
      .then(setSetPrice)
      .catch(() => setSetPrice(null));
  }, [kind, built, editor]);
  useEffect(() => {
    if (kind === "zip" || !members.length) {
      setPlans([]);
      setPlansFor("");
      return;
    }
    const t = setTimeout(() => {
      call<{ options: Plan[] }>("/api/arrangements/footprints", {
        members,
        gap_mm: settings.gap_mm,
      })
        .then((r) => {
          setPlans(r.options);
          setPlansFor(placement);
        })
        .catch((e) => setMsg(String(e.message ?? e)));
    }, 600);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [placement]);

  const refreshDesk = useCallback((id: string) => {
    call<{ desk: DeskInfo; built: boolean }>(`/api/arrangements/${id}`)
      .then((r) => {
        setDesk(r.desk);
        setHasCover(r.built);
      })
      .catch(() => undefined);
  }, []);
  const sendToDesk = async () => {
    if (!built) return;
    setMsg("");
    try {
      const r = await call<{ desk: DeskInfo }>(
        `/api/arrangements/${built}/send`,
        {},
      );
      setDesk(r.desk);
      reload();
    } catch (e) {
      setMsg(String((e as Error).message ?? e));
    }
  };

  // the job building the cover: followed until it is done
  useEffect(() => {
    if (!job || jobFinished(job)) return;
    const t = setTimeout(async () => {
      try {
        const j = await api.job(job.id);
        setJob(j);
        if (jobFinished(j)) {
          reload();
          refreshDesk(j.model_id);
        }
      } catch (e) {
        setMsg(String(e));
      }
    }, 2000);
    return () => clearTimeout(t);
  }, [job, reload, refreshDesk]);

  const placed = members.map((m) =>
    outlines[m.model_id] ? placedRings(outlines[m.model_id], m) : [],
  );
  const pts = placed.flat(2);
  const box = pts.length
    ? {
        x0: Math.min(...pts.map((p) => p[0])),
        x1: Math.max(...pts.map((p) => p[0])),
        y0: Math.min(...pts.map((p) => p[1])),
        y1: Math.max(...pts.map((p) => p[1])),
      }
    : { x0: -1000, x1: 1000, y0: -1000, y1: 1000 };
  const pad = 400;
  const view = {
    x: box.x0 - pad,
    y: -(box.y1 + pad),
    w: box.x1 - box.x0 + 2 * pad,
    h: box.y1 - box.y0 + 2 * pad,
  };

  const toPlan = (e: React.PointerEvent) => {
    const svg = svgRef.current!;
    const p = svg.createSVGPoint();
    p.x = e.clientX;
    p.y = e.clientY;
    const q = p.matrixTransform(svg.getScreenCTM()!.inverse());
    return { x: q.x, y: -q.y }; // the plan's y runs up; the screen's down
  };
  const grid = (v: number) =>
    Math.round(v / settings.grid_mm) * settings.grid_mm;
  const update = (i: number, change: Partial<Member>) =>
    setMembers((ms) => ms.map((m, k) => (k === i ? { ...m, ...change } : m)));

  const add = (id: string) => {
    if (kind === "zip" && !family) {
      const gs = groupsOf(id);
      if (gs.length === 1) setFamily(gs[0]); // more than one: chosen in the dropdown
    }
    const right = pts.length ? box.x1 + 600 : 0;
    const added: Member = {
      model_id: id,
      x_mm: grid(right),
      y_mm: 0,
      rot_deg: 0,
      mirror: false,
    };
    const next = [...members, added];
    const i = members.length;
    setMembers(next);
    setSel(i);
    setSearch("");
    // a zip set: the new cover clicks on against a free open side at once (owner, 4 Dec
    // 2026); it can still be dragged elsewhere. Without one it stays beside the others.
    if (kind === "zip" && i > 0)
      call<ZipView & { member: Member | null }>("/api/arrangements/zip", {
        members: next,
        attach: i,
        family: family || undefined,
      })
        .then((r) => {
          if (r.member) update(i, r.member);
          setZipView(r);
        })
        .catch((e) => setMsg(String((e as Error).message ?? e)));
  };
  const snap = async () => {
    if (sel === null || sel === snapTo) return;
    try {
      const r = await call<{ member: Member }>("/api/arrangements/snap", {
        members,
        i: sel,
        j: snapTo,
        side,
        align,
      });
      update(sel, r.member);
    } catch (e) {
      setMsg(String((e as Error).message ?? e));
    }
  };
  /** A zip set's member dropped: put open side to open side on the nearest (ADR-169). */
  const zipSnap = async (i: number) => {
    try {
      const r = await call<ZipView & { member: Member | null }>(
        "/api/arrangements/zip",
        { members, snap: i, family: family || undefined },
      );
      if (r.member) update(i, r.member);
      setZipView(r);
    } catch {
      // no open side within reach: it stays where it was dropped
    }
  };
  const build = async (plan: string = footprint) => {
    setMsg("");
    try {
      const r = await call<{
        model_id: string;
        job: Job | null;
        footprint: string;
        desk?: DeskInfo;
      }>("/api/arrangements", {
        name: name || "Arrangement",
        kind,
        members,
        model_id: editing,
        gap_mm: settings.gap_mm,
        footprint: plan,
        family: kind === "zip" ? family || undefined : undefined,
        connections:
          kind === "zip"
            ? undefined
            : connections.map(({ type, a, b }) => ({ type, a, b })),
      });
      setEditing(r.model_id);
      setBuilt(r.model_id);
      setNote("");
      setFrom(null);
      if (kind === "zip") {
        reload();
        call<SetPrice>(`/api/prices/set/${r.model_id}`)
          .then(setSetPrice)
          .catch(() => setSetPrice(null));
        return;
      }
      call<{ connections?: Connection[] }>(`/api/arrangements/${r.model_id}`)
        .then((d) => setConnections(d.connections ?? []))
        .catch(() => undefined);
      setBuiltFootprint(r.footprint);
      setJob(r.job);
      if (r.desk) setDesk(r.desk);
      setHasCover(false);
    } catch (e) {
      setMsg(String((e as Error).message ?? e));
    }
  };
  const open = async (id: string) => {
    const doc = await call<{
      name: string;
      members: Member[];
      footprint?: string;
      kind?: string;
      family?: string;
      connections?: Connection[];
    }>(`/api/arrangements/${id}`);
    setFamily(doc.family ?? ""); // one saved before 9 Dec 2026: read from its members
    setKind(doc.kind === "zip" ? "zip" : "cover"); // one made before ADR-169: one cover
    setConnections(doc.connections ?? []); // none in one made before ADR-167
    // arrangements made before ADR-095 have no choice stored: they were built smoothed, and
    // the default plan is offered for the next build
    setFootprint(doc.footprint ?? settings.footprint ?? "follow");
    setBuiltFootprint(doc.footprint ?? "smooth");
    setMembers(
      doc.members.map(({ model_id, x_mm, y_mm, rot_deg, mirror }) => ({
        model_id,
        x_mm,
        y_mm,
        rot_deg,
        mirror,
      })),
    );
    setName(doc.name);
    setNote("");
    setFrom(null);
    setEditing(id);
    setBuilt(id);
    setSel(null);
    setJob(null);
    refreshDesk(id);
  };
  /** The other kind for a saved arrangement: its kind is fixed when it is made (its cover, its
   * Desk approval), so the same members become a new, unsaved arrangement of that kind and
   * the saved one stays as it is (owner, 4 Dec 2026: two S46 in a saved arrangement). */
  const chooseKind = (k: "cover" | "zip") => {
    if (k === kind) return;
    if (!editing && from?.kind === k) {
      void open(from.id).catch(() => undefined); // back to the saved one, as it is
      return;
    }
    setKind(k);
    setFamily("");
    if (!editing) return;
    setFrom({ id: editing, kind });
    const was = name || "Arrangement";
    setName(
      k === "zip" ? `${was} (zip set)` : was.replace(/ \(zip set\)$/, ""),
    );
    setEditing(null);
    setBuilt(null);
    setBuiltFootprint(null);
    setJob(null);
    setDesk(null);
    setHasCover(false);
    setConnections([]);
    setSetPrice(null);
    setNote(
      k === "zip"
        ? `A new zip set from these members: “${was}” stays as it is. Drag a cover against another to zip them, then save.`
        : `A new one-cover arrangement from these members: “${was}” stays as it is.`,
    );
  };
  // #/arrangements/<id>: open that arrangement (the Desk card's "Edit arrangement")
  useEffect(() => {
    if (openId && openId !== editing) void open(openId).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openId]);
  /** The drawn connections (ADR-167) as they are now: kept on the server when the
   * arrangement exists (checked there), else with the next "Build cover". */
  const saveConnections = async (next: Connection[]) => {
    setMsg("");
    if (!editing) {
      setConnections(next);
      return;
    }
    try {
      const r = await call<{ connections: Connection[]; desk: DeskInfo }>(
        `/api/arrangements/${editing}/connections`,
        { connections: next.map(({ type, a, b }) => ({ type, a, b })) },
        "PUT",
      );
      setConnections(r.connections);
      setDesk(r.desk);
    } catch (e) {
      setMsg(String((e as Error).message ?? e));
    }
  };
  const shown: Connection[] =
    kind === "zip" ? (zipView?.connections ?? []) : connections;
  // a zip set offers only covers of its family (owner, 9 Dec 2026): all of them as suggestions
  // once the family is known, the search narrowing them; before, only covers with a family
  const zipPool =
    kind !== "zip" || !cands
      ? null
      : new Set(
          family
            ? (cands.families.find((f) => f.name === family)?.covers ?? [])
            : cands.covers
                .filter((c) => c.groups.length)
                .map((c) => c.model_id),
        );
  const q = search.toLowerCase();
  const found = zipPool
    ? models
        .filter(
          (m) =>
            zipPool.has(m.id) &&
            (q.length >= 2 ? m.id.includes(q) : !!family && finding),
        )
        .slice(0, family ? 40 : 12)
    : q.length < 2
      ? []
      : models.filter((m) => m.id.includes(q)).slice(0, 12);
  const running =
    !!job && (job.status === "queued" || job.status === "running");

  return (
    <div className="arrange">
      <section className="card">
        <h2>
          <Icon name="arrangements" />
          Arrangements
        </h2>
        <Info label="About arrangements">
          Place furniture from the catalogue together, then build one cover over
          the whole. Drag a piece to move it; select it to turn, mirror or snap
          it against another piece. A zip set keeps each cover: covers with open
          sides click on against a free open side when added, snap open side to
          open side when dropped, and are zipped together by a double zipper
          where they touch.
        </Info>
        <span className="seg" role="group" aria-label="Kind of arrangement">
          <button
            className={kind === "cover" ? "on" : ""}
            aria-pressed={kind === "cover"}
            disabled={running}
            title={
              editing && kind === "zip"
                ? "A new one-cover arrangement from these members (this zip set stays)"
                : "One cover over every member"
            }
            onClick={() => chooseKind("cover")}
          >
            One cover
          </button>
          <button
            className={kind === "zip" ? "on" : ""}
            aria-pressed={kind === "zip"}
            // an empty one may start as a zip set: its family chosen first (9 Dec 2026)
            disabled={running || (!!members.length && !zipOk && kind !== "zip")}
            title={
              !!members.length && !zipOk && kind !== "zip"
                ? "Every member needs open sides (its cover page, Adjust)"
                : editing && kind === "cover"
                  ? "A new zip set from these members (this arrangement stays)"
                  : "Each cover kept, zipped together"
            }
            data-testid="arr-kind-zip"
            onClick={() => chooseKind("zip")}
          >
            Zip set
          </button>
        </span>
        <div className="arrange-head">
          <input
            placeholder="Name, e.g. Portofino corner left"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          {kind === "zip" && (
            <label className="arrange-family" data-testid="zip-family">
              Family{" "}
              <select
                value={family}
                onChange={(e) => setFamily(e.target.value)}
                disabled={!!members.length && familyChoices.length < 2}
              >
                <option value="">
                  {members.length
                    ? "— not one family —"
                    : "— choose a family —"}
                </option>
                {familyChoices.map((f) => (
                  <option key={f} value={f}>
                    {f}
                    {cands
                      ? ` (${cands.families.find((x) => x.name === f)?.covers.length ?? 0})`
                      : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
          <div className="arrange-find">
            <input
              placeholder={
                kind === "zip" && family
                  ? `Add a cover of the ${family} family…`
                  : "Add a model: search the catalogue…"
              }
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onFocus={() => setFinding(true)}
              // a moment, so a click on a suggestion lands before the list closes
              onBlur={() => setTimeout(() => setFinding(false), 200)}
            />
            {found.length > 0 && (
              <ul>
                {found.map((m) => (
                  <li key={m.id}>
                    <button className="link" onClick={() => add(m.id)}>
                      {m.id}{" "}
                      {m.size_mm && (
                        <span className="muted">
                          (
                          {m.size_mm.map((v) => Math.round(v / 10)).join(" × ")}{" "}
                          cm)
                        </span>
                      )}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
        {listed.length > 0 && (
          <p className="muted">
            Arrangements:{" "}
            {listed.map((l) => (
              <button
                key={l.id}
                className="link"
                onClick={() => {
                  const href = arrangementHref(l.id);
                  // the address may still name it after a switch of kind: open it anyway
                  if (window.location.hash === href)
                    void open(l.id).catch(() => undefined);
                  else window.location.hash = href;
                }}
              >
                {l.name}{" "}
                {l.kind === "zip" && (
                  <StatusChip status="draft" className="arr-state">
                    zip set
                  </StatusChip>
                )}
                {l.kind !== "zip" && l.desk && (
                  <StatusChip status={l.desk.status} className="arr-state">
                    {
                      {
                        approved: "approved",
                        rejected: "rejected",
                        waiting: "waiting for approval",
                        new: "not at the Desk",
                      }[deskWords(l.desk)[0]]
                    }
                  </StatusChip>
                )}
                {l.stale.length > 0 ? " (a member changed: build again)" : ""}
              </button>
            ))}
          </p>
        )}
      </section>

      <div className="arrange-body">
        <section className="card arrange-plan">
          <div className="arrange-size">
            {pts.length > 0 && (
              <b>
                {((box.x1 - box.x0) / 10).toFixed(1)} ×{" "}
                {((box.y1 - box.y0) / 10).toFixed(1)} cm
              </b>
            )}{" "}
            <Info label="About the arrangement view">
              seen from above, the front at the bottom
            </Info>
            {kind === "zip" && members.length > 0 && (
              <span
                className="seg arrange-look"
                role="group"
                aria-label="Plan or 3D"
              >
                <button
                  type="button"
                  className={look === "plan" ? "on" : ""}
                  aria-pressed={look === "plan"}
                  title="The members seen from above: drag to place them"
                  data-testid="arr-look-plan"
                  onClick={() => setLook("plan")}
                >
                  <Icon name="arrangements" /> Plan
                </button>
                <button
                  type="button"
                  className={look === "3d" ? "on" : ""}
                  aria-pressed={look === "3d"}
                  title="The zip set in 3D: each member's furniture and its own cover, as placed, with the double zippers"
                  data-testid="arr-look-3d"
                  onClick={() => setLook("3d")}
                >
                  <Icon name="3d" /> 3D
                </button>
              </span>
            )}
          </div>
          {kind === "zip" && look === "3d" && members.length > 0 && (
            <ZipSet3D
              members={members}
              saved={!editor && editing ? editing : null}
              colours={COLOURS}
            />
          )}
          <svg
            style={
              kind === "zip" && look === "3d" && members.length > 0
                ? { display: "none" }
                : undefined
            }
            ref={svgRef}
            viewBox={`${view.x} ${view.y} ${view.w} ${view.h}`}
            onPointerMove={(e) => {
              const d = drag.current;
              if (!d) return;
              const p = toPlan(e);
              update(d.i, {
                x_mm: grid(d.x + p.x - d.mx),
                y_mm: grid(d.y + p.y - d.my),
              });
            }}
            onPointerUp={() => {
              const d = drag.current;
              drag.current = null;
              if (d && kind === "zip") void zipSnap(d.i);
            }}
            onPointerLeave={() => (drag.current = null)}
          >
            <rect
              x={view.x}
              y={view.y}
              width={view.w}
              height={view.h}
              className="arrange-ground"
            />
            {placed.map((rings, i) => (
              <g
                key={i}
                className={sel === i ? "arrange-member on" : "arrange-member"}
                onPointerDown={(e) => {
                  const p = toPlan(e);
                  setSel(i);
                  drag.current = {
                    i,
                    x: members[i].x_mm,
                    y: members[i].y_mm,
                    mx: p.x,
                    my: p.y,
                  };
                  (e.target as Element).setPointerCapture?.(e.pointerId);
                }}
              >
                {rings.map((r, k) => (
                  <polygon
                    key={k}
                    points={r.map(([x, y]) => `${x},${-y}`).join(" ")}
                    fill={COLOURS[i % COLOURS.length]}
                    fillOpacity={0.55}
                    stroke="#1f241f"
                    strokeWidth={view.w / 400}
                  />
                ))}
                {rings.length > 0 && (
                  <text
                    x={members[i].x_mm}
                    y={-members[i].y_mm}
                    fontSize={view.w / 45}
                    textAnchor="middle"
                    className="arrange-label"
                  >
                    {i + 1}
                  </text>
                )}
              </g>
            ))}
            {kind === "zip" &&
              (zipView?.open_sides ?? [])
                .filter((o) => !o.connected)
                .map((o, k) => (
                  <line
                    key={`o${k}`}
                    className="arrange-open"
                    data-testid="arr-open-side"
                    x1={o.a[0]}
                    y1={-o.a[1]}
                    x2={o.b[0]}
                    y2={-o.b[1]}
                    strokeWidth={view.w / 220}
                  />
                ))}
            {shown.map((c, k) => {
              const r = view.w / 160;
              const mx = (c.a.x_mm + c.b.x_mm) / 2;
              const my = (c.a.y_mm + c.b.y_mm) / 2;
              return (
                <g
                  key={k}
                  className={
                    c.refused
                      ? "arrange-conn refused"
                      : kind === "zip"
                        ? "arrange-conn zip"
                        : "arrange-conn"
                  }
                  data-testid="arr-connection"
                >
                  <line
                    x1={c.a.x_mm}
                    y1={-c.a.y_mm}
                    x2={c.b.x_mm}
                    y2={-c.b.y_mm}
                    strokeWidth={view.w / 260}
                  />
                  <circle cx={c.a.x_mm} cy={-c.a.y_mm} r={r} />
                  <circle cx={c.b.x_mm} cy={-c.b.y_mm} r={r} />
                  <text
                    x={mx}
                    y={-my - r * 1.6}
                    fontSize={view.w / 60}
                    textAnchor="middle"
                  >
                    {CONNECTION_NAMES[c.type] ?? c.type} ·{" "}
                    {(span(c) / 10).toFixed(1)} cm
                  </text>
                </g>
              );
            })}
          </svg>
        </section>

        <section className="card arrange-side">
          <h3>
            <Icon name="arrangements" />
            Pieces
          </h3>
          <ol>
            {members.map((m, i) => (
              <li
                key={i}
                className={sel === i ? "on" : ""}
                onClick={() => setSel(i)}
              >
                <span
                  className="dot"
                  style={{ background: COLOURS[i % COLOURS.length] }}
                />{" "}
                {m.model_id}
                <span className="muted">
                  {" "}
                  {Math.round(m.rot_deg)}°{m.mirror ? ", mirrored" : ""}
                </span>
              </li>
            ))}
          </ol>
          {shown.length > 0 && (
            <div className="arrange-conns">
              <h3>
                <Icon name="arrangements" />
                Connections
              </h3>
              <ul>
                {shown.map((c, k) => (
                  <li key={k}>
                    {CONNECTION_NAMES[c.type] ?? c.type} {c.a.member + 1} ↔{" "}
                    {c.b.member + 1}
                    <span className="muted">
                      {" "}
                      {c.a.piece && c.b.piece
                        ? `${c.a.piece} / ${c.b.piece}, `
                        : ""}
                      {(span(c) / 10).toFixed(1)} cm
                    </span>
                    {c.refused && <span className="error"> {c.refused}</span>}
                    {editor && kind === "cover" && (
                      <button
                        className="link"
                        aria-label={`Remove connection ${k + 1}`}
                        onClick={() =>
                          void saveConnections(
                            connections.filter((_, j) => j !== k),
                          )
                        }
                      >
                        Remove
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
          {sel !== null && members[sel] && (
            <div className="arrange-tools">
              <div className="row">
                <button
                  onClick={() =>
                    update(sel, {
                      rot_deg:
                        (members[sel].rot_deg -
                          settings.rotation_step_deg +
                          360) %
                        360,
                    })
                  }
                >
                  ↺ Turn
                </button>
                <button
                  onClick={() =>
                    update(sel, {
                      rot_deg:
                        (members[sel].rot_deg + settings.rotation_step_deg) %
                        360,
                    })
                  }
                >
                  ↻ Turn
                </button>
                <button
                  onClick={() => update(sel, { mirror: !members[sel].mirror })}
                >
                  Mirror
                </button>
                <button
                  className="danger"
                  onClick={() => {
                    setMembers((ms) => ms.filter((_, k) => k !== sel));
                    // its connections go with it; the others keep their members
                    const at = (k: number) => (k > sel ? k - 1 : k);
                    setConnections((cs) =>
                      cs
                        .filter((c) => c.a.member !== sel && c.b.member !== sel)
                        .map((c) => ({
                          ...c,
                          a: { ...c.a, member: at(c.a.member) },
                          b: { ...c.b, member: at(c.b.member) },
                        })),
                    );
                    setSel(null);
                  }}
                >
                  Remove
                </button>
              </div>
              {members.length > 1 && kind === "cover" && (
                <div className="row">
                  <span>Snap to</span>
                  <select
                    value={snapTo}
                    onChange={(e) => setSnapTo(Number(e.target.value))}
                  >
                    {members.map((m, k) =>
                      k === sel ? null : (
                        <option key={k} value={k}>
                          {k + 1}. {m.model_id}
                        </option>
                      ),
                    )}
                  </select>
                  <select
                    value={side}
                    onChange={(e) => setSide(e.target.value)}
                  >
                    {["left", "right", "front", "back"].map((s) => (
                      <option key={s}>{s}</option>
                    ))}
                  </select>
                  <select
                    value={align}
                    onChange={(e) => setAlign(e.target.value)}
                  >
                    {(side === "left" || side === "right"
                      ? ["back", "front", "middle"]
                      : ["left", "right", "middle"]
                    ).map((s) => (
                      <option key={s}>{s}</option>
                    ))}
                  </select>
                  <button onClick={snap}>Snap</button>
                </div>
              )}
            </div>
          )}
          {members.length > 0 && kind === "cover" && (
            <p className="muted">
              Cover plan: <b>{PLAN_NAMES[footprint]?.[0] ?? footprint}</b>{" "}
              (choose below)
            </p>
          )}
          <button
            className="primary"
            disabled={
              !members.length ||
              running ||
              (kind === "zip" && (!zipOk || !!familyProblem))
            }
            onClick={() => build()}
          >
            <Icon name="run" />{" "}
            {kind === "zip"
              ? "Save zip set"
              : running
                ? "Building the cover…"
                : editing
                  ? "Build cover again"
                  : "Build cover"}
          </button>
          {kind === "zip" && setPrice && <ZipPrice price={setPrice} />}
          {built &&
            builtFootprint &&
            builtFootprint !== footprint &&
            !running && (
              <p className="muted">
                The cover was built as “
                {PLAN_NAMES[builtFootprint]?.[0] ?? builtFootprint}”: build it
                again for the plan chosen now.
              </p>
            )}
          {job && (
            <p className="muted">
              {job.status === "done"
                ? "The cover is ready."
                : job.status === "failed" || job.status === "interrupted"
                  ? `${job.status === "failed" ? "Failed" : "Interrupted"}: ${job.error ?? ""} (open the cover to run it again)`
                  : "Calculating: cover surface, seams, flat patterns, cut pieces…"}
            </p>
          )}
          {built && kind === "cover" && (
            <p>
              <a href={modelHref(built)}>Open the model ↗</a>{" "}
              <span className="muted">(3D, dimensions, air vents, Unfold)</span>
            </p>
          )}
          {built && kind === "cover" && (
            <DeskStatus
              id={built}
              desk={desk}
              built={hasCover || job?.status === "done"}
              running={running}
              onSend={sendToDesk}
            />
          )}
          {note && <p className="muted">{note}</p>}
          {familyProblem && (
            <p className="error" data-testid="zip-family-problem">
              One family per zip set: {familyProblem}
            </p>
          )}
          {msg && <p className="error">{msg}</p>}
        </section>
      </div>

      {members.length > 0 && kind === "cover" && (
        <section className="card">
          <h3>
            <Icon name="arrangements" />
            Cover plan
          </h3>
          <Info label="About arrangements">
            Seen from above at the hem. Choose how the cover runs round the
            pieces before it is built
            {built ? "; choosing another plan builds the cover again" : ""}.
          </Info>
          {plans.length === 0 ? (
            <p className="muted">Working out the plans…</p>
          ) : (
            <div className="arrange-plans">
              {plans.map((p) => {
                const [title, note] = PLAN_NAMES[p.footprint] ?? [
                  p.footprint,
                  "",
                ];
                return (
                  <button
                    key={p.footprint}
                    className={footprint === p.footprint ? "on" : ""}
                    disabled={running}
                    onClick={() => {
                      setFootprint(p.footprint);
                      // a built cover is built again with the plan chosen
                      if (built && p.footprint !== builtFootprint)
                        void build(p.footprint);
                    }}
                  >
                    <PlanPreview plan={p} />
                    <b>
                      {title}
                      {p.footprint === (settings.footprint ?? "follow")
                        ? " — default"
                        : ""}
                    </b>
                    <span>
                      {(p.size_mm[0] / 10).toFixed(1)} ×{" "}
                      {(p.size_mm[1] / 10).toFixed(1)} cm,{" "}
                      {p.area_m2.toFixed(2)} m² seen from above
                      {p.empty_m2 > 0.005
                        ? `, of which ${p.empty_m2.toFixed(2)} m² over empty floor`
                        : ""}
                    </span>
                    <span className="muted">{note}</span>
                  </button>
                );
              })}
            </div>
          )}
          {plansFor !== placement && plans.length > 0 && (
            <p className="muted">The pieces moved: updating the plans…</p>
          )}
        </section>
      )}
    </div>
  );
}

/** A zip set's price (ADR-169): its members' own covers plus the double zippers. */
function ZipPrice({ price }: { price: SetPrice }) {
  return (
    <div className="arrange-price" data-testid="arr-zip-price">
      <h3>
        <Icon name="price" />
        Parts and price
      </h3>
      <ul>
        {price.lines.map((l) => (
          <li key={l.code}>
            {l.name}{" "}
            <span className="muted">
              {l.qty} {l.unit} · {eur(l.eur)}
            </span>
          </li>
        ))}
      </ul>
      {price.missing.length > 0 && (
        <p className="error">Not calculated yet: {price.missing.join(", ")}</p>
      )}
      <table>
        <tbody>
          {Object.entries(price.channels).map(([k, c]) => (
            <tr key={k}>
              <th scope="row">{c.name}</th>
              <td>
                {eur(c.members_shown_eur)} + {eur(c.connectors_shown_eur)} ={" "}
                <b>{eur(c.shown_eur)}</b>
                {c.show_vat ? " incl. VAT" : " ex VAT"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
