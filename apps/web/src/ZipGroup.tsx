// A cover's zip-set group (ADR-169): the family whose covers' open sides may be zipped together
// (`features.connect_group`). A dropdown (Rens, 4 Dec 2026: "graag als dropdown"): none, every
// group a cover already uses (GET /api/zip-groups), or "New group…" to type a name, which the
// server makes a lower-case slug. The group lives in cover.json alone and is read live where
// covers are matched, so setting it exports nothing and a Desk approval stays.
import { useEffect, useState } from "react";
import { Heading } from "./icons";

export interface ZipGroupInfo {
  name: string;
  covers: number;
}

const NEW = "\u0000new"; // the "New group…" option's value: never a slug

/** Lower-case slug as the server makes it ("Aspen Lounge" → "aspen-lounge"). */
export const groupSlug = (raw: string) =>
  raw
    .trim()
    .toLowerCase()
    .replace(/[\s_]+/g, "-")
    .replace(/^-+|-+$/g, "");

export function useZipGroups(stamp = 0): ZipGroupInfo[] {
  const [groups, setGroups] = useState<ZipGroupInfo[]>([]);
  useEffect(() => {
    fetch("/api/zip-groups")
      .then(async (r) =>
        r.ok ? ((await r.json()) as { groups: ZipGroupInfo[] }).groups : [],
      )
      .then(setGroups)
      .catch(() => setGroups([]));
  }, [stamp]);
  return groups;
}

export function ZipGroupSelect({
  value,
  onChange,
  disabled = false,
  groups,
  id,
}: {
  value: string;
  onChange: (group: string) => void;
  disabled?: boolean;
  groups: ZipGroupInfo[];
  id?: string;
}) {
  const [typing, setTyping] = useState(false);
  const [name, setName] = useState("");
  const names = groups.map((g) => g.name);
  if (value && !names.includes(value)) names.push(value);
  names.sort();
  const count = (g: string) => groups.find((x) => x.name === g)?.covers ?? 0;
  const done = () => {
    const slug = groupSlug(name);
    setTyping(false);
    setName("");
    if (slug) onChange(slug);
  };
  if (typing)
    return (
      <span className="zip-group-new">
        <input
          id={id}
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
          disabled={disabled || !groupSlug(name)}
          aria-label="Use this new group"
          onClick={done}
        >
          OK
        </button>
        <button
          aria-label="Keep the group as it was"
          onClick={() => setTyping(false)}
        >
          Cancel
        </button>
      </span>
    );
  return (
    <select
      id={id}
      className="zip-group-select"
      value={value}
      disabled={disabled}
      aria-label="Zip set group"
      onChange={(e) => {
        if (e.target.value === NEW) setTyping(true);
        else onChange(e.target.value);
      }}
    >
      <option value="">— none —</option>
      {names.map((g) => (
        <option key={g} value={g}>
          {g}
          {count(g) ? ` (${count(g)})` : ""}
        </option>
      ))}
      <option value={NEW}>New group…</option>
    </select>
  );
}

/** The Desk card's "Zip set" panel: the cover's open sides (read-only) and its group, set by an
 * editor, admin or approver right here; the card's approval stays (no export). */
export function DeskZipPanel({
  modelId,
  zip,
  canSet,
  onSaved,
}: {
  modelId: string;
  zip: { sides: string[]; group: string };
  canSet: boolean;
  onSaved: () => void;
}) {
  const [stamp, setStamp] = useState(0);
  const groups = useZipGroups(stamp);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const save = async (group: string) => {
    if (group === zip.group) return;
    setBusy(true);
    setMsg("");
    try {
      const r = await fetch(`/api/models/${modelId}/zip-group`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ group }),
      });
      const out = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(out.detail ?? `${r.status}`);
      setMsg(out.group ? `Group ${out.group} saved` : "No group now");
      setStamp((s) => s + 1);
      onSaved();
    } catch (e) {
      setMsg(`Not saved: ${String((e as Error).message ?? e)}`);
    } finally {
      setBusy(false);
    }
  };
  const fieldId = `zip-group-${modelId}`;
  return (
    <section className="d-panel d-zip" data-testid="desk-zip">
      <Heading
        icon="arrangements"
        info={
          <>
            This cover has open sides: removable side panels zipped in, so it
            can be zipped to another cover by a double zipper (a zip set,
            Arrangements). Only covers of the same group, or one without a
            group, are offered together. Changing the group saves at once and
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
          <label htmlFor={fieldId}>Group</label>
        </dt>
        <dd>
          {canSet ? (
            <ZipGroupSelect
              id={fieldId}
              value={zip.group}
              groups={groups}
              disabled={busy}
              onChange={(g) => void save(g)}
            />
          ) : (
            <span id={fieldId}>{zip.group || "none"}</span>
          )}
        </dd>
      </dl>
      {msg && (
        <p className="d-muted" role="status">
          {msg}
        </p>
      )}
    </section>
  );
}
