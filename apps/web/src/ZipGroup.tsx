// A cover's zip-set groups (ADR-169; multi-family, 7 Dec 2026): the families whose covers' open
// sides may be zipped together. One cover may sell under several names (Aspen/Kota/Portofino),
// so it has a list (cover.json's `zip_groups`; an old cover's single `features.connect_group`
// still reads as a list of one). The picker shows the groups as chips, each removable, and an
// "Add group…" dropdown: every group a cover already uses (GET /api/zip-groups) or "New group…"
// to type a name, which the server makes a lower-case slug. Every change saves the whole list at
// once (PUT /api/models/<id>/zip-groups): the groups live in cover.json alone and are read live
// where covers are matched, so saving exports nothing and a Desk approval stays.
import { useEffect, useState } from "react";
import { Heading } from "./icons";

export interface ZipGroupInfo {
  name: string;
  covers: number;
}

const NEW = "\u0000new"; // the "New group…" option's value: never a slug
const MAX = 20; // connect.GROUPS_MAX

/** Lower-case slug as the server makes it ("Aspen Lounge" → "aspen-lounge"). */
export const groupSlug = (raw: string) =>
  raw
    .trim()
    .toLowerCase()
    .replace(/[\s_]+/g, "-")
    .replace(/^-+|-+$/g, "");

/** A cover's groups from a response that may be an old one (a single `group`). */
export const groupsOf = (d: { groups?: string[]; group?: string }) =>
  d.groups ?? (d.group ? [d.group] : []);

export function useZipGroups(stamp = 0, enabled = true): ZipGroupInfo[] {
  const [groups, setGroups] = useState<ZipGroupInfo[]>([]);
  useEffect(() => {
    if (!enabled) return; // read-only: no list to pick from (the workshop may not read it)
    fetch("/api/zip-groups")
      .then(async (r) =>
        r.ok ? ((await r.json()) as { groups: ZipGroupInfo[] }).groups : [],
      )
      .then(setGroups)
      .catch(() => setGroups([]));
  }, [stamp, enabled]);
  return groups;
}

/** Save a cover's whole list of zip-set groups (no export); the list as the server keeps it. */
export async function saveZipGroups(
  modelId: string,
  groups: string[],
): Promise<string[]> {
  const r = await fetch(`/api/models/${modelId}/zip-groups`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ groups }),
  });
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(out.detail ?? `${r.status}`);
  return out.groups as string[];
}

/** The groups as chips (each with a remove button) and an "Add group…" dropdown; read-only
 * (chips alone, "none" when empty) without the edit right. `onChange` gets the whole list. */
export function ZipGroupsPicker({
  value,
  onChange,
  disabled = false,
  readOnly = false,
  groups,
  id,
}: {
  value: string[];
  onChange: (groups: string[]) => void;
  disabled?: boolean;
  readOnly?: boolean;
  groups: ZipGroupInfo[];
  id?: string;
}) {
  const [typing, setTyping] = useState(false);
  const [name, setName] = useState("");
  const count = (g: string) => groups.find((x) => x.name === g)?.covers ?? 0;
  const others = groups.map((g) => g.name).filter((g) => !value.includes(g));
  const add = (g: string) => {
    if (g && !value.includes(g)) onChange([...value, g]);
  };
  const done = () => {
    const slug = groupSlug(name);
    setTyping(false);
    setName("");
    add(slug);
  };
  return (
    <span
      className="zip-groups"
      role="group"
      aria-label="Zip-set groups"
      id={id}
      data-testid="zip-groups"
    >
      {value.length === 0 && <span className="muted">none</span>}
      {value.map((g) => (
        <span key={g} className="chip zip-group-chip" data-group={g}>
          {g}
          {!readOnly && (
            <button
              type="button"
              className="zip-group-x"
              disabled={disabled}
              aria-label={`Remove group ${g}`}
              title={`Remove group ${g}`}
              onClick={() => onChange(value.filter((x) => x !== g))}
            >
              ×
            </button>
          )}
        </span>
      ))}
      {!readOnly &&
        value.length < MAX &&
        (typing ? (
          <span className="zip-group-new">
            <input
              autoFocus
              value={name}
              maxLength={40}
              placeholder="e.g. aspen"
              aria-label="New zip set group"
              disabled={disabled}
              onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") done();
                if (e.key === "Escape") setTyping(false);
              }}
            />
            <button
              type="button"
              disabled={disabled || !groupSlug(name)}
              aria-label="Add this new group"
              onClick={done}
            >
              Add
            </button>
            <button
              type="button"
              aria-label="Keep the groups as they are"
              onClick={() => setTyping(false)}
            >
              Cancel
            </button>
          </span>
        ) : (
          <select
            className="zip-group-select"
            value=""
            disabled={disabled}
            aria-label="Add a zip-set group"
            onChange={(e) => {
              if (e.target.value === NEW) setTyping(true);
              else add(e.target.value);
            }}
          >
            <option value="">Add group…</option>
            {others.map((g) => (
              <option key={g} value={g}>
                {g}
                {count(g) ? ` (${count(g)})` : ""}
              </option>
            ))}
            <option value={NEW}>New group…</option>
          </select>
        ))}
    </span>
  );
}

/** A cover's zip-set groups, saved at once (no export, an approval stays): the Desk card's and
 * the cover page's. A status line says what was saved. */
export function ZipGroupsField({
  modelId,
  value,
  canSet,
  onSaved,
  id,
}: {
  modelId: string;
  value: string[];
  canSet: boolean;
  onSaved?: (groups: string[]) => void;
  id?: string;
}) {
  const [stamp, setStamp] = useState(0);
  const groups = useZipGroups(stamp, canSet);
  const [now, setNow] = useState(value);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  useEffect(() => setNow(value), [value.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = async (next: string[]) => {
    setBusy(true);
    setMsg("");
    try {
      const kept = await saveZipGroups(modelId, next);
      setNow(kept);
      setMsg(kept.length ? `Groups saved: ${kept.join(", ")}` : "No group now");
      setStamp((s) => s + 1);
      onSaved?.(kept);
    } catch (e) {
      setMsg(`Not saved: ${String((e as Error).message ?? e)}`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <ZipGroupsPicker
        id={id}
        value={now}
        groups={groups}
        readOnly={!canSet}
        disabled={busy}
        onChange={(g) => void save(g)}
      />
      {msg && (
        <p className="d-muted zip-groups-msg" role="status">
          {msg}
        </p>
      )}
    </>
  );
}

/** The Desk card's "Zip set" panel: the cover's open sides (read-only) and its groups, set by
 * an editor, admin or approver right here; the card's approval stays (no export). */
export function DeskZipPanel({
  modelId,
  zip,
  canSet,
  onSaved,
}: {
  modelId: string;
  zip: { sides: string[]; groups?: string[]; group?: string };
  canSet: boolean;
  onSaved: () => void;
}) {
  const fieldId = `zip-groups-${modelId}`;
  return (
    <section className="d-panel d-zip" data-testid="desk-zip">
      <Heading
        icon="arrangements"
        info={
          <>
            This cover has open sides: removable side panels zipped in, so it
            can be zipped to another cover by a double zipper (a zip set,
            Arrangements). A cover may be in several groups (one product sold
            under several names). Two covers are offered together when they
            share a group, or when either has none; the zipper and the shape
            of the sides still decide. Changing the groups saves at once and
            does not change the cutting file: an approval stays.
          </>
        }
        infoLabel="About the zip set"
      >
        Zip set
      </Heading>
      <dl className="d-zip-facts">
        <dt>Open sides</dt>
        <dd>{zip.sides.join(", ")}</dd>
        <dt>
          <span id={`${fieldId}-label`}>Zip-set groups</span>
        </dt>
        <dd>
          <ZipGroupsField
            id={fieldId}
            modelId={modelId}
            value={groupsOf(zip)}
            canSet={canSet}
            onSaved={() => onSaved()}
          />
        </dd>
      </dl>
    </section>
  );
}
