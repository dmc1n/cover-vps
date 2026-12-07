// The Open sides box's state after its own save and after a load (ADR-169). The groups are not
// the sides save's: the groups field saves them on its own (PUT zip-groups) and is their only
// writer on the page, so a sides answer, which may have left the server before a group change
// or arrive after one, merges its sides alone and never brings an old list of groups back.
// Likewise a load (GET open-sides) that was sent before a group save and answers after it
// keeps the saved groups: every group save bumps a revision, and a load compares the revision
// it started with. Pure, no imports: apps/api/tests/test_open_sides_state.py runs it in node.

/** The page's document with the sides a save answered; everything else (the groups first of
 * all) as it is now. */
export function withSavedSides<T extends { sides: string[] }>(
  now: T,
  answer: { sides?: unknown },
): T {
  const sides = Array.isArray(answer.sides)
    ? answer.sides.filter((s): s is string => typeof s === "string")
    : now.sides;
  return { ...now, sides };
}

/** Which cover's groups were saved last, and how many group saves the page has made. */
export interface GroupsRev {
  id: string;
  n: number;
}

/** The revision after a group save of cover `id`. */
export function bumpGroups(rev: GroupsRev, id: string): GroupsRev {
  return { id, n: rev.n + 1 };
}

/** Whether cover `id`'s groups were saved after a load that started at `started`. */
export function groupsSavedSince(
  started: GroupsRev,
  now: GroupsRev,
  id: string,
): boolean {
  return now.n !== started.n && now.id === id;
}

/** The document a load answered; when the groups were saved since it was sent, the groups
 * (and the deprecated `group`) stay as they are now, everything else is the load's. */
export function withLoaded<T extends { groups?: string[]; group?: string }>(
  now: T | null,
  loaded: T | null,
  savedSince: boolean,
): T | null {
  if (!loaded || !now || !savedSince) return loaded;
  const groups = now.groups ?? [];
  return { ...loaded, groups, group: groups[0] ?? "" };
}
