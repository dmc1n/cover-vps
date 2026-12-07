// A cover's open sides (zip sets, ADR-169): the side walls that become removable panels, zipped
// in up both verticals and over the top, so the cover can be zipped to another one by a double
// zipper. Editors and admins choose them (features.connect_sides in cover.json); saving exports
// the cover again, and a Desk-approved cover goes back to waiting as for any change of its cut.
// The zip-set groups are chips with "Add group…" (ZipGroup.tsx, as on the Desk card): every
// change saves the whole list at once without an export, and an approval stays.
// The picture: the cover from above with its walls laid open round it, as a box opened flat
// (`connect.picture`); a wall that can open is clicked (or Enter/Space) to choose it.
// The Desk card is where the sides are chosen (Desk-first, 7 Dec 2026): it embeds this box
// (`embedded`, inside its "Zip set" panel). The cover page shows it `readOnly`, with a link to
// the Desk card. A configured side that can no longer open (a new cut) is named with why, left
// out of the choice, and dropped by the next Save & export.
import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import type { Job } from "./api";
import { Heading } from "./icons";
import {
  bumpGroups,
  bumpSides,
  groupsSavedSince,
  sidesSavedSince,
  staleSides,
  usableSides,
  withLoaded,
  withSavedSides,
  zipJobLive,
  zipJobRetryable,
  zipJobText,
  type GroupsRev,
  type SidesRev,
} from "./openSidesState";

export { zipJobText };
import { groupsOf, ZipGroupsField } from "./ZipGroup";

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
  groups?: string[];
  group?: string; // deprecated: the first of groups
  zipper: string;
  pieces: Piece[];
  openings: Opening[];
  can_edit: boolean;
}

export function OpenSides({
  id,
  stamp,
  onJob,
  embedded = false,
  readOnly = false,
  deskLink,
  fallback = null,
  onGroupsSaved,
  exportBusy = false,
  exportStarting = false,
  startLock,
}: {
  id: string;
  stamp?: number;
  onJob: (j: Job) => void;
  /** a sides save or a retry of this cover is starting its export (the Desk's shared
   * pending-start lock): Save & export is disabled */
  exportStarting?: boolean;
  /** runs the save's request holding the cover's pending-start lock (deskZipJobs.withStart);
   * refuses (throws) while a retry holds it */
  startLock?: (run: () => Promise<void>) => Promise<void>;
  /** an export an earlier sides save started is still queued or running (the Desk card
   * follows it): Save & export waits for it to end, so a second save never replaces the job
   * the card follows. The groups still save (no export). */
  exportBusy?: boolean;
  /** inside the Desk card's Zip set panel: no box and heading of its own */
  embedded?: boolean;
  /** shown, never changed here (the cover page: the Desk card changes it) */
  readOnly?: boolean;
  /** where the sides are changed, when `readOnly` */
  deskLink?: string;
  /** shown while loading, or when there is nothing to open or the load failed */
  fallback?: ReactNode;
  onGroupsSaved?: (groups: string[]) => void;
}) {
  const [doc, setDoc] = useState<OpenSidesDoc | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");

  // bumped by every group save: a load sent before one keeps the saved groups
  // (openSidesState.ts)
  const groupsRev = useRef<GroupsRev>({ id: "", n: 0 });
  // bumped by every successful sides save: a load sent before one keeps the saved sides and
  // leaves the choice alone (openSidesState.ts)
  const sidesRev = useRef<SidesRev>({ id: "", n: 0 });
  // the cover and sides the choice was last set from (a load's)
  const loadedSides = useRef("");

  useEffect(() => {
    let current = true; // a newer load (another cover, a new stamp) wins over a late one
    const started = groupsRev.current;
    const startedSides = sidesRev.current;
    fetch(`/api/models/${id}/open-sides`)
      .then(async (r) => (r.ok ? ((await r.json()) as OpenSidesDoc) : null))
      .then((d) => {
        if (!current) return;
        const since = groupsSavedSince(started, groupsRev.current, id);
        const sidesSince = sidesSavedSince(startedSides, sidesRev.current, id);
        setDoc((now) => withLoaded(now, d, since, sidesSince));
        // a side that can no longer open is not chosen: Save & export drops it. A reload with
        // the same sides (the Desk card reloads after a group save) keeps unsaved clicks, and a
        // load older than a sides save leaves the choice as that save made it.
        if (d && !sidesSince) {
          const usable = usableSides(d.sides, d.pieces);
          const key = `${id}|${[...d.sides].sort().join(",")}|${usable.join(",")}`;
          if (key !== loadedSides.current) {
            loadedSides.current = key;
            setChosen(usable);
          }
        }
      })
      .catch(() => current && setDoc(null));
    return () => {
      current = false;
    };
  }, [id, stamp]);

  if (!doc) return <>{fallback}</>; // not flattened yet (or loading): nothing to open
  const walls = doc.pieces.filter((p) => !p.why_not);
  if (!walls.length && !doc.sides.length) return <>{fallback}</>;
  const canEdit = doc.can_edit && !readOnly;
  const stale = staleSides(doc.sides, doc.pieces);
  // the choice, not its order: a wall clicked off and on again is no change
  const same = (a: string[], b: string[]) =>
    [...a].sort().join(",") === [...b].sort().join(",");
  const sidesChanged = !same(chosen, doc.sides);
  const save = async () => {
    // the earlier export first, and one start at a time (a retry's): the card follows one job
    if (exportBusy || exportStarting) return;
    setBusy(true);
    setMsg("");
    const locked = startLock ?? ((run: () => Promise<void>) => run());
    try {
      await locked(async () => {
        // the sides alone: the groups save themselves (ZipGroupsField)
        const r = await fetch(`/api/models/${id}/open-sides`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ sides: chosen, run: true }),
        });
        const out = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(out.detail ?? `${r.status}`);
        // the sides alone, on the state as it is now: the groups are the field's (saved on
        // their own, maybe while this save ran), never this answer's (openSidesState.ts)
        setDoc((d) => (d ? withSavedSides(d, out) : d));
        // a load sent before this save keeps these sides when it answers late
        sidesRev.current = bumpSides(sidesRev.current, id);
        if (Array.isArray(out.sides)) {
          const saved = (out.sides as unknown[]).filter(
            (s): s is string => typeof s === "string",
          );
          const usable = usableSides(saved, doc.pieces);
          loadedSides.current = `${id}|${[...saved].sort().join(",")}|${usable.join(",")}`;
        }
        // followed inside the lock: a retry cannot start between the PUT and the tracking
        if (out.job) onJob(out.job as Job);
      });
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
  const Box = embedded ? "div" : "section";

  return (
    <Box
      className={embedded ? "open-sides d-open-sides" : "card open-sides"}
      data-testid="open-sides"
    >
      {!embedded && (
        <Heading
          icon="arrangements"
          info={
            <>
              A side wall that opens is a removable panel, zipped in up both
              sides and over the top ({doc.zipper}); the hem runs on. Covers
              with open sides zip together in a zip set (Arrangements) by a
              double zipper. The sides and the zip-set groups are chosen on the
              cover's Desk card (Check → Zip set): saving new sides there
              exports the cover again and an approved cover goes back to
              waiting; the groups save without an export. The picture shows
              the cover from above with its walls laid open round it: blue
              walls open (the dashed line is the zipper); a grey piece cannot
              open, click it to read why.
            </>
          }
          infoLabel="About open sides"
        >
          Open sides
        </Heading>
      )}
      {readOnly && deskLink && (
        <p className="row open-sides-desk">
          <a
            href={deskLink}
            data-testid="open-sides-desk"
            title="The open sides and zip-set groups are chosen on the cover's Desk card"
          >
            Change at the Desk
          </a>
        </p>
      )}
      {stale.length > 0 && (
        <p className="error open-sides-stale" data-testid="open-sides-stale">
          {stale.map((s) => `${s.name} can no longer open: ${s.why}`).join("; ")}
          . It stays sewn in;{" "}
          {canEdit
            ? "Save & export drops it from the open sides."
            : "an editor saves the sides again at the Desk to drop it."}
        </p>
      )}
      {pictured && (
        <>
          <Picture
            pieces={doc.pieces}
            chosen={chosen}
            canEdit={canEdit && !busy}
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
                    disabled={!canEdit || busy}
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
      <div className="row open-sides-groups">
        <span id={`zip-groups-${id}-label`}>Zip-set groups</span>{" "}
        <ZipGroupsField
          id={`zip-groups-${id}`}
          modelId={id}
          value={groupsOf(doc)}
          canSet={canEdit}
          onSaved={(g) => {
            groupsRev.current = bumpGroups(groupsRev.current, id);
            setDoc((d) => (d ? { ...d, groups: g, group: g[0] ?? "" } : d));
            onGroupsSaved?.(g);
          }}
        />
      </div>
      {canEdit && (
        <div className="row">
          <button
            className="primary"
            disabled={!sidesChanged || busy || exportBusy || exportStarting}
            aria-label="Save the open sides and export the cover again"
            title={
              exportBusy
                ? "The export of the last save is still under way: save again when it has ended"
                : exportStarting
                  ? "The export is being started: save again when it has started and ended"
                  : undefined
            }
            data-testid="open-sides-save"
            onClick={() => void save()}
          >
            {busy ? "Saving…" : "Save & export"}
          </button>
        </div>
      )}
      {msg && <p className="error">{msg}</p>}
    </Box>
  );
}

/** The Desk card's "Zip set" panel, where a cover's open sides are chosen (Desk-first, 7 Dec
 * 2026): the Open sides box (embedded) with the cover from above, its walls to click, the
 * zip-set groups and Save & export; read-only for a viewer. Saving new sides exports the cover
 * (a job, followed by the card); the groups alone save without an export and the approval
 * stays. The workshop may not read the open-sides route: it sees the card's facts alone. */
export function DeskZipPanel({
  modelId,
  zip,
  canSet,
  canLoad,
  stamp,
  job,
  jobUnknown = "",
  onJob,
  onRetry,
  onSaved,
  starting = false,
  startLock,
}: {
  /** a sides save or a retry of this cover is starting its export (the shared pending-start
   * lock, deskZipJobs.starting): Save & export and Retry export are both disabled */
  starting?: boolean;
  /** the sides save's request run holding that lock (deskZipJobs.withStart) */
  startLock?: (run: () => Promise<void>) => Promise<void>;
  modelId: string;
  zip: { sides: string[]; groups?: string[]; group?: string } | null;
  canSet: boolean;
  /** may read GET open-sides (everyone but the workshop) */
  canLoad: boolean;
  stamp?: number;
  /** the export a sides save started, as last polled */
  job: Pick<Job, "status" | "error"> | null;
  /** the last poll of that export failed (why): its status is unknown, the card asks again */
  jobUnknown?: string;
  onJob: (j: Job) => void;
  /** run the failed or interrupted export again (the same export job, no sides change); the
   * card follows the new job and Save & export waits for it again */
  onRetry?: () => Promise<void>;
  onSaved: () => void;
}) {
  const fieldId = `zip-groups-${modelId}`;
  const [retrying, setRetrying] = useState(false);
  const [retryMsg, setRetryMsg] = useState("");
  const facts = (
    <dl className="d-zip-facts">
      <dt>Open sides</dt>
      <dd>{zip?.sides.length ? zip.sides.join(", ") : "none"}</dd>
      <dt>
        <span id={`${fieldId}-label`}>Zip-set groups</span>
      </dt>
      <dd>
        <ZipGroupsField
          id={fieldId}
          modelId={modelId}
          value={groupsOf(zip ?? {})}
          canSet={canSet && canLoad && !!zip}
          onSaved={() => onSaved()}
        />
      </dd>
    </dl>
  );
  const said = zipJobText(job, jobUnknown);
  // queued or running as last known, also while a poll gets no answer: one export at a time
  const busy = zipJobLive(job);
  const unknown = busy && !!jobUnknown;
  const bad = zipJobRetryable(job);
  // the saved sides stay; the export alone runs again (editors, admins, approvers)
  const canRetry = bad && canSet && canLoad && !!onRetry;
  const retry = async () => {
    if (!onRetry || retrying || busy || starting) return;
    setRetrying(true);
    setRetryMsg("");
    try {
      await onRetry();
    } catch (e) {
      setRetryMsg(`Retry export failed: ${String((e as Error).message ?? e)}`);
    } finally {
      setRetrying(false);
    }
  };
  return (
    <section className="d-panel d-wide d-zip" data-testid="desk-zip">
      <Heading
        icon="arrangements"
        info={
          <>
            Choose here which side walls become removable panels, zipped in up
            both sides and over the top, so the cover can be zipped to another
            cover by a double zipper (a zip set, Arrangements). Click a wall in
            the picture (it turns blue), then Save & export: the cover is made
            again and its new cut waits for approval like any change. A grey
            piece cannot open; click it to read why. A cover may be in several
            zip-set groups (one product sold under several names); two covers
            are offered together when they share a group, or when either has
            none. Changing the groups saves at once and does not change the
            cutting file: an approval stays.
          </>
        }
        infoLabel="About the zip set"
      >
        Zip set
      </Heading>
      {canLoad ? (
        <OpenSides
          id={modelId}
          stamp={stamp}
          embedded
          onJob={onJob}
          onGroupsSaved={() => onSaved()}
          exportBusy={busy}
          exportStarting={starting}
          startLock={startLock}
          fallback={facts}
        />
      ) : (
        facts
      )}
      {said && (
        <p
          className={`d-ai-note${busy ? " busy" : ""}${bad ? " error" : ""}`}
          role="status"
          data-testid="desk-zip-job"
          data-status={unknown ? "unknown" : job?.status}
        >
          {said}
        </p>
      )}
      {canRetry && (
        <div className="row">
          <button
            className="primary"
            disabled={retrying || starting}
            aria-label="Retry the export with the saved open sides"
            data-testid="desk-zip-retry"
            onClick={() => void retry()}
          >
            {retrying ? "Starting…" : "Retry export"}
          </button>
        </div>
      )}
      {retryMsg && (
        <p className="error" data-testid="desk-zip-retry-msg">
          {retryMsg}
        </p>
      )}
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
