// The Open sides box's state after its own save and after a load (ADR-169). The groups are not
// the sides save's: the groups field saves them on its own (PUT zip-groups) and is their only
// writer on the page, so a sides answer, which may have left the server before a group change
// or arrive after one, merges its sides alone and never brings an old list of groups back.
// Likewise a load (GET open-sides) that was sent before a group save and answers after it
// keeps the saved groups: every group save bumps a revision, and a load compares the revision
// it started with. The sides have a revision of their own (Codex review, 7 Dec 2026): a load
// sent before a sides save that answers after it keeps the saved sides and does not reset the
// choice. Pure, no imports: apps/api/tests/test_open_sides_state.py runs it in node.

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

/** Which cover's sides were saved last, and how many sides saves the page has made. */
export type SidesRev = GroupsRev;

/** The revision after a successful sides save of cover `id`. */
export function bumpSides(rev: SidesRev, id: string): SidesRev {
  return { id, n: rev.n + 1 };
}

/** Whether cover `id`'s sides were saved after a load that started at `started`. */
export function sidesSavedSince(
  started: SidesRev,
  now: SidesRev,
  id: string,
): boolean {
  return now.n !== started.n && now.id === id;
}

/** The document a load answered; when the groups were saved since it was sent, the groups
 * (and the deprecated `group`) stay as they are now; when the sides were saved since, the
 * sides stay as they are now; everything else is the load's. */
export function withLoaded<
  T extends { sides?: string[]; groups?: string[]; group?: string },
>(
  now: T | null,
  loaded: T | null,
  groupsSince: boolean,
  sidesSince = false,
): T | null {
  if (!loaded || !now || (!groupsSince && !sidesSince)) return loaded;
  let next: T = { ...loaded };
  if (groupsSince) {
    const groups = now.groups ?? [];
    next = { ...next, groups, group: groups[0] ?? "" };
  }
  if (sidesSince && Array.isArray(now.sides))
    next = { ...next, sides: [...now.sides] };
  return next;
}

// ---- the export a sides save started, as the Desk card follows it ----------------------

/** The part of a job the card follows (api.ts's Job has more). */
export interface ZipJobLike {
  id: string;
  status: string;
  error?: string | null;
}

/** Whether the export is still under way: a second sides save waits for it to end. */
export function zipJobLive(job: Pick<ZipJobLike, "status"> | null): boolean {
  return job?.status === "queued" || job?.status === "running";
}

/** One poll of the export: the job it answered, or the error of a failed request. A failed
 * request is not a failed job: the job (its id and last known status) stays, the card says
 * the status is unknown and the next interval asks again. Only a job that ended (done, failed,
 * interrupted, ...) stops the polling and reloads the card and the queue. An answer about
 * another job than the one followed now changes nothing and stops that old poll. */
export function zipPollStep<J extends ZipJobLike>(
  current: J | null,
  polledId: string,
  outcome: { job: J } | { error: string },
): { job: J | null; unknown: string; stop: boolean; reload: boolean } {
  if (!current || current.id !== polledId)
    return { job: current, unknown: "", stop: true, reload: false };
  if ("error" in outcome)
    return {
      job: current,
      unknown: outcome.error || "no answer",
      stop: false,
      reload: false,
    };
  const live = zipJobLive(outcome.job);
  return { job: outcome.job, unknown: "", stop: !live, reload: !live };
}

/** What the Desk card says about the export a sides save started (queued, running, done,
 * failed, or unknown while the server does not answer); "" without one. */
export function zipJobText(
  job: Pick<ZipJobLike, "status" | "error"> | null,
  unknown = "",
): string {
  if (!job) return "";
  if (unknown && zipJobLive(job))
    return `Export status unknown (no answer from the server: ${unknown}). Trying again…`;
  switch (job.status) {
    case "queued":
      return "Export queued: the cover is made again with its new open sides. This card updates by itself.";
    case "running":
      return "Exporting the cover with its new open sides… This card updates by itself.";
    case "done":
      return "Exported: the openings are in the cutting file. Check the new cut, then approve or reject as usual.";
    default:
      return `Export ${job.status === "interrupted" ? "interrupted" : "failed"}: ${job.error ?? "see the cover's log"}. The open sides are saved; Retry export runs the export again.`;
  }
}

/** The configured open sides that can no longer open (their piece is gone after a new cut, or
 * `why_not` now names a reason), each with why. The export already keeps them sewn in (with a
 * warning); the box says so and leaves them out of the choice, so Save & export drops them. */
export function staleSides(
  sides: string[],
  pieces: { name: string; why_not: string }[],
): { name: string; why: string }[] {
  return sides.flatMap((s) => {
    const p = pieces.find((q) => q.name === s);
    if (!p) return [{ name: s, why: "no such piece in the cut now" }];
    return p.why_not ? [{ name: s, why: p.why_not }] : [];
  });
}

/** The choice a load starts with: the configured sides that can still open. */
export function usableSides(
  sides: string[],
  pieces: { name: string; why_not: string }[],
): string[] {
  const gone = new Set(staleSides(sides, pieces).map((s) => s.name));
  return sides.filter((s) => !gone.has(s));
}

// ---- the exports the Desk follows, one per cover (Codex final review, 7 Dec 2026) ---------
// The card's export used to live in the card: choosing another card dropped its polling, its
// hold on Save & export and its reload. Now one store per page session keeps every cover's
// export by model id; the Desk page asks it to poll (tick) every interval, the card reads its
// own cover's entry, and returning to a card shows where its export is now. One request per
// cover at a time (an in-flight guard), and every answer carries a ticket (the job, the
// cover's generation, the poll's number): an answer for a job no longer followed, from before
// a retry, or overtaken by another changes nothing, so a late "running" never overwrites a
// "done" and an ended export reloads once.

/** A cover's followed export: the job as last known, why its status is unknown ("" when
 * known), the generation (bumped by every new job, a retry included), the number of the
 * poll in flight (null: none) and how many polls were sent. */
export interface ZipTrack<J extends ZipJobLike> {
  job: J;
  unknown: string;
  gen: number;
  inflight: number | null;
  polls: number;
}

export type ZipTracks<J extends ZipJobLike> = Record<string, ZipTrack<J>>;

/** What a poll's answer is checked against. */
export interface ZipTicket {
  modelId: string;
  jobId: string;
  gen: number;
  seq: number;
}

/** Follow a new export of cover `modelId` (a sides save's or a retry's); an older one's polls
 * in flight no longer count. */
export function zipTrackStart<J extends ZipJobLike>(
  tracks: ZipTracks<J>,
  modelId: string,
  job: J,
): ZipTracks<J> {
  const was = tracks[modelId];
  return {
    ...tracks,
    [modelId]: {
      job,
      unknown: "",
      gen: (was?.gen ?? 0) + 1,
      inflight: null,
      polls: was?.polls ?? 0,
    },
  };
}

/** Send a poll for cover `modelId`: null when its export ended (or there is none) or a poll
 * of it is still in flight; else the ticket and the state with the poll in flight. */
export function zipPollBegin<J extends ZipJobLike>(
  tracks: ZipTracks<J>,
  modelId: string,
): { tracks: ZipTracks<J>; ticket: ZipTicket } | null {
  const t = tracks[modelId];
  if (!t || !zipJobLive(t.job) || t.inflight !== null) return null;
  const seq = t.polls + 1;
  return {
    tracks: { ...tracks, [modelId]: { ...t, inflight: seq, polls: seq } },
    ticket: { modelId, jobId: t.job.id, gen: t.gen, seq },
  };
}

/** A poll's answer: applied only when it answers the poll in flight of the export followed
 * now (same job, generation and number); else nothing changes. `reload` once, when the
 * export ended with this answer. */
export function zipPollEnd<J extends ZipJobLike>(
  tracks: ZipTracks<J>,
  ticket: ZipTicket,
  outcome: { job: J } | { error: string },
): { tracks: ZipTracks<J>; reload: boolean; applied: boolean } {
  const t = tracks[ticket.modelId];
  if (
    !t ||
    t.job.id !== ticket.jobId ||
    t.gen !== ticket.gen ||
    t.inflight !== ticket.seq
  )
    return { tracks, reload: false, applied: false };
  const step = zipPollStep(t.job, ticket.jobId, outcome);
  const job = step.job ?? t.job;
  return {
    tracks: {
      ...tracks,
      [ticket.modelId]: { ...t, job, unknown: step.unknown, inflight: null },
    },
    reload: step.reload,
    applied: true,
  };
}

/** What holds a cover's pending-start lock: a sides save's PUT or a retry's POST rerun. */
export type ZipStartKind = "save" | "retry";

/** Whether an export can be run again from the card: it failed or was interrupted. */
export function zipJobRetryable(
  job: Pick<ZipJobLike, "status"> | null,
): boolean {
  return job?.status === "failed" || job?.status === "interrupted";
}

/** The page session's store of followed exports: `fetchJob` asks the server for a job
 * (api.job), `rerunJob` runs an ended one again (api.rerunJob: POST /api/jobs/<id>/rerun,
 * the same export step). `tick` polls every live export once (the Desk page calls it every
 * interval); `onEnded` hears an export that ended, once. No timers of its own.
 *
 * Starting an export is one request at a time per cover (Codex final review 2, 7 Dec 2026):
 * a sides save (PUT open-sides, run: true) and a retry (POST rerun) share one pending-start
 * lock by model id. While either is in flight `starting()[modelId]` names it ("save" or
 * "retry"), the card disables both Save & export and Retry export, and the competing action
 * is refused; the lock is released when the request ends, answered or failed. */
export function zipJobStore<J extends ZipJobLike>(
  fetchJob: (id: string) => Promise<J>,
  rerunJob: (id: string) => Promise<J>,
) {
  let tracks: ZipTracks<J> = {};
  const subs = new Set<() => void>();
  const ended = new Set<(modelId: string, job: J) => void>();
  // the export starts in flight, by model id: one at a time per cover (a save or a retry)
  let starting: Readonly<Record<string, ZipStartKind>> = {};
  const set = (next: ZipTracks<J>) => {
    if (next === tracks) return;
    tracks = next;
    subs.forEach((f) => f());
  };
  const setStarting = (next: Readonly<Record<string, ZipStartKind>>) => {
    starting = next;
    subs.forEach((f) => f());
  };
  /** Run `run` holding cover `modelId`'s pending-start lock; refused (thrown, `run` not
   * called) while a save or a retry of that cover holds it. Released however `run` ends. */
  const withStart = async <T>(
    modelId: string,
    kind: ZipStartKind,
    run: () => Promise<T>,
  ): Promise<T> => {
    const held = starting[modelId];
    if (held)
      throw new Error(
        held === "retry"
          ? "the export is already being started again"
          : "a sides save is already starting the export",
      );
    setStarting({ ...starting, [modelId]: kind });
    try {
      return await run();
    } finally {
      const rest = { ...starting };
      delete rest[modelId];
      setStarting(rest);
    }
  };
  const pollOne = async (modelId: string) => {
    const begun = zipPollBegin(tracks, modelId);
    if (!begun) return;
    set(begun.tracks);
    let outcome: { job: J } | { error: string };
    try {
      outcome = { job: await fetchJob(begun.ticket.jobId) };
    } catch (e) {
      outcome = { error: String((e as Error)?.message ?? e) };
    }
    const done = zipPollEnd(tracks, begun.ticket, outcome);
    set(done.tracks);
    if (done.reload) {
      const job = done.tracks[modelId].job;
      ended.forEach((f) => f(modelId, job));
    }
  };
  return {
    get: () => tracks,
    subscribe(f: () => void) {
      subs.add(f);
      return () => {
        subs.delete(f);
      };
    },
    onEnded(f: (modelId: string, job: J) => void) {
      ended.add(f);
      return () => {
        ended.delete(f);
      };
    },
    /** The export starts in flight by model id ("save" or "retry"); a new object on every
     * change (useSyncExternalStore). */
    starting: () => starting,
    withStart,
    /** Whether any cover's export is queued or running. */
    live: () => Object.values(tracks).some((t) => zipJobLive(t.job)),
    start(modelId: string, job: J) {
      set(zipTrackStart(tracks, modelId, job));
    },
    tick: () =>
      Promise.all(Object.keys(tracks).map(pollOne)).then(() => undefined),
    /** Run cover `modelId`'s failed or interrupted export again and follow the new job (Save &
     * export is held again). Refused while a save or a retry of it is starting (the shared
     * pending-start lock) or when its export did not end badly; a refusal of the server is
     * thrown and the old job stays. */
    async retry(modelId: string): Promise<J> {
      const t = tracks[modelId];
      if (!t || !zipJobRetryable(t.job))
        throw new Error("there is no failed export to run again");
      return withStart(modelId, "retry", async () => {
        const job = await rerunJob(t.job.id);
        // only when nothing newer was started meanwhile
        if (tracks[modelId]?.gen === t.gen)
          set(zipTrackStart(tracks, modelId, job));
        return job;
      });
    },
  };
}

export type ZipJobStore<J extends ZipJobLike> = ReturnType<
  typeof zipJobStore<J>
>;
