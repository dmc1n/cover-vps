"""The Open sides box (ADR-169; Codex review, 7 Dec 2026): a sides save's answer, however late,
never brings an old list of zip-set groups back (apps/web/src/openSidesState.ts, run in node
with its types stripped; no npm dependencies needed)."""

import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[3] / "apps/web"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed")
def test_a_late_sides_answer_keeps_the_newer_groups() -> None:
    script = r"""
import assert from 'node:assert/strict';
import { withSavedSides } from './src/openSidesState.ts';
// the page: a sides save sent while the groups were [aspen]; the groups field then saved
// [aspen, kota]; the sides answer (the groups as they were when it left) arrives last
const now = { sides: ['skirt-left'], groups: ['aspen', 'kota'], zipper: 'z', can_edit: true };
const late = { sides: ['skirt-left', 'skirt-right'], groups: ['aspen'], group: 'aspen', job: null };
const next = withSavedSides(now, late);
assert.deepEqual(next.groups, ['aspen', 'kota']);
assert.deepEqual(next.sides, ['skirt-left', 'skirt-right']);
assert.equal(next.zipper, 'z');
assert.deepEqual(now.sides, ['skirt-left']); // the state is not changed in place
// an answer without sides (an odd server) keeps the sides there are
assert.deepEqual(withSavedSides(now, { groups: [] }), now);
console.log('ok');
"""
    r = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", "--input-type=module",
         "-e", script],
        cwd=WEB, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if r.returncode and "strip-types" in r.stderr and "bad option" in r.stderr:
        pytest.skip("this node cannot strip types (22.6 or newer needed)")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "ok"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed")
def test_a_late_load_keeps_the_groups_saved_after_it_was_sent() -> None:
    """Codex review (7 Dec 2026): GET open-sides sent, the groups field saves, the GET answers
    with the groups from before: the saved ones stay. A first load, a load sent after the
    save and another cover's save all take the load as it is."""
    script = r"""
import assert from 'node:assert/strict';
import { bumpGroups, groupsSavedSince, withLoaded } from './src/openSidesState.ts';
const loaded = { sides: ['skirt-left'], groups: ['aspen'], group: 'aspen', zipper: 'z2' };
// the first load: nothing on the page yet, nothing saved
let rev = { id: '', n: 0 };
const started = rev;
assert.equal(groupsSavedSince(started, rev, 'box'), false);
assert.deepEqual(withLoaded(null, loaded, false), loaded);
// a load sent, then a group save of this cover, then the load's (older) answer
const now = { sides: ['skirt-left'], groups: ['aspen', 'kota'], group: 'aspen', zipper: 'z' };
rev = bumpGroups(rev, 'box');
const since = groupsSavedSince(started, rev, 'box');
assert.equal(since, true);
const next = withLoaded(now, loaded, since);
assert.deepEqual(next.groups, ['aspen', 'kota']);
assert.equal(next.group, 'aspen');
assert.equal(next.zipper, 'z2'); // everything else is the load's
assert.deepEqual(now.groups, ['aspen', 'kota']); // nothing changed in place
// cleared by the save: the late load's groups do not come back
const cleared = withLoaded({ ...now, groups: [] }, loaded, true);
assert.deepEqual(cleared.groups, []);
assert.equal(cleared.group, '');
// a load sent after the save: taken as it is
assert.equal(groupsSavedSince(rev, rev, 'box'), false);
assert.deepEqual(withLoaded(now, loaded, false), loaded);
// another cover's group save says nothing about this cover's load
assert.equal(groupsSavedSince(started, bumpGroups(started, 'other'), 'box'), false);
// a failed load stays a failed load
assert.equal(withLoaded(now, null, true), null);
console.log('ok');
"""
    r = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", "--input-type=module",
         "-e", script],
        cwd=WEB, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if r.returncode and "strip-types" in r.stderr and "bad option" in r.stderr:
        pytest.skip("this node cannot strip types (22.6 or newer needed)")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "ok"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed")
def test_a_chosen_side_that_can_no_longer_open_is_named_and_left_out() -> None:
    """Desk-first (7 Dec 2026): a configured side whose piece is gone or now has a reason is
    named with why and left out of the starting choice, so Save & export drops it."""
    script = r"""
import assert from 'node:assert/strict';
import { staleSides, usableSides } from './src/openSidesState.ts';
const pieces = [
  { name: 'top', why_not: '0 hem edges (a wall has one, at the bottom)' },
  { name: 'skirt-left', why_not: '' },
  { name: 'skirt-front', why_not: '2 hem edges (a wall has one, at the bottom)' },
];
assert.deepEqual(staleSides([], pieces), []);
assert.deepEqual(usableSides([], pieces), []);
assert.deepEqual(staleSides(['skirt-left'], pieces), []);
assert.deepEqual(usableSides(['skirt-left'], pieces), ['skirt-left']);
const sides = ['skirt-left', 'skirt-front', 'skirt-gone'];
assert.deepEqual(staleSides(sides, pieces), [
  { name: 'skirt-front', why: '2 hem edges (a wall has one, at the bottom)' },
  { name: 'skirt-gone', why: 'no such piece in the cut now' },
]);
assert.deepEqual(usableSides(sides, pieces), ['skirt-left']);
assert.deepEqual(sides, ['skirt-left', 'skirt-front', 'skirt-gone']); // not changed in place
console.log('ok');
"""
    r = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", "--input-type=module",
         "-e", script],
        cwd=WEB, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if r.returncode and "strip-types" in r.stderr and "bad option" in r.stderr:
        pytest.skip("this node cannot strip types (22.6 or newer needed)")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "ok"


def _node(script: str) -> None:
    r = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", "--input-type=module",
         "-e", script],
        cwd=WEB, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if r.returncode and "strip-types" in r.stderr and "bad option" in r.stderr:
        pytest.skip("this node cannot strip types (22.6 or newer needed)")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "ok"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed")
def test_a_late_load_keeps_the_sides_saved_after_it_was_sent() -> None:
    """Codex review (7 Dec 2026): GET open-sides sent, a sides save succeeds, the GET answers
    with the sides from before: the saved sides stay. Groups and sides saved since are both
    kept; a load sent after the save, or another cover's save, takes the load as it is."""
    _node(r"""
import assert from 'node:assert/strict';
import { bumpGroups, bumpSides, groupsSavedSince, sidesSavedSince, withLoaded }
  from './src/openSidesState.ts';
const loaded = { sides: [], groups: ['aspen'], group: 'aspen', zipper: 'z2' };
let sides = { id: '', n: 0 };
let groups = { id: '', n: 0 };
const startedSides = sides, startedGroups = groups;
// the page after the save: skirt-left saved; the late load still says no side
const now = { sides: ['skirt-left'], groups: ['aspen'], group: 'aspen', zipper: 'z' };
sides = bumpSides(sides, 'box');
const sSince = sidesSavedSince(startedSides, sides, 'box');
const gSince = groupsSavedSince(startedGroups, groups, 'box');
assert.equal(sSince, true);
assert.equal(gSince, false);
let next = withLoaded(now, loaded, gSince, sSince);
assert.deepEqual(next.sides, ['skirt-left']);
assert.deepEqual(next.groups, ['aspen']);
assert.equal(next.zipper, 'z2'); // everything else is the load's
assert.notEqual(next.sides, now.sides); // a copy, nothing shared or changed in place
assert.deepEqual(loaded.sides, []);
// both saved since the load was sent: both stay
const both = { sides: ['skirt-right'], groups: ['kota'], group: 'kota', zipper: 'z' };
groups = bumpGroups(groups, 'box');
next = withLoaded(both, loaded, groupsSavedSince(startedGroups, groups, 'box'),
  sidesSavedSince(startedSides, sides, 'box'));
assert.deepEqual(next.sides, ['skirt-right']);
assert.deepEqual(next.groups, ['kota']);
assert.equal(next.group, 'kota');
// cleared by the save: the late load's sides do not come back
const cleared = withLoaded({ ...now, sides: [] }, { ...loaded, sides: ['x'] }, false, true);
assert.deepEqual(cleared.sides, []);
// a load sent after the save: taken as it is (the 3-argument form is unchanged)
assert.equal(sidesSavedSince(sides, sides, 'box'), false);
assert.deepEqual(withLoaded(now, loaded, false, false), loaded);
assert.deepEqual(withLoaded(now, loaded, false), loaded);
// another cover's sides save says nothing about this cover's load
assert.equal(sidesSavedSince(startedSides, bumpSides(startedSides, 'other'), 'box'), false);
// a first load and a failed load
assert.deepEqual(withLoaded(null, loaded, true, true), loaded);
assert.equal(withLoaded(now, null, true, true), null);
console.log('ok');
""")


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed")
def test_a_failed_poll_keeps_following_the_export() -> None:
    """Codex review (7 Dec 2026): a poll of the export that gets no answer is not a failed
    export: the job stays (id and status), its status is unknown, the polling goes on; only a
    job that ended stops it and reloads the card."""
    _node(r"""
import assert from 'node:assert/strict';
import { zipJobLive, zipJobText, zipPollStep } from './src/openSidesState.ts';
const queued = { id: 'j1', status: 'queued', error: null };
// a transient error: nothing terminal
let s = zipPollStep(queued, 'j1', { error: 'Failed to fetch' });
assert.equal(s.job, queued);
assert.equal(s.stop, false);
assert.equal(s.reload, false);
assert.equal(s.unknown, 'Failed to fetch');
assert.equal(zipJobLive(s.job), true); // Save & export stays held
assert.match(zipJobText(s.job, s.unknown), /unknown.*Failed to fetch.*Trying again/);
assert.doesNotMatch(zipJobText(s.job, s.unknown), /failed:/i);
assert.equal(zipPollStep(queued, 'j1', { error: '' }).unknown, 'no answer');
// the next interval answers: running, still followed, the unknown cleared
const running = { id: 'j1', status: 'running', error: null };
s = zipPollStep(s.job, 'j1', { job: running });
assert.deepEqual([s.job, s.unknown, s.stop, s.reload], [running, '', false, false]);
assert.match(zipJobText(s.job, s.unknown), /^Exporting/);
// it ends: stop, reload once
for (const status of ['done', 'failed', 'interrupted']) {
  const end = { id: 'j1', status, error: status === 'done' ? null : 'boom' };
  s = zipPollStep(running, 'j1', { job: end });
  assert.deepEqual([s.job, s.unknown, s.stop, s.reload], [end, '', true, true]);
  assert.equal(zipJobLive(end), false);
}
// an unknown on an ended job is not shown as unknown
assert.match(zipJobText({ status: 'done' }, 'x'), /^Exported/);
// an answer about an older job changes nothing and stops that old poll
const other = { id: 'j2', status: 'queued' };
s = zipPollStep(other, 'j1', { job: { id: 'j1', status: 'done' } });
assert.deepEqual([s.job, s.stop, s.reload], [other, true, false]);
assert.equal(zipPollStep(null, 'j1', { error: 'x' }).stop, true);
assert.equal(zipJobText(null), '');
console.log('ok');
""")


def test_the_desk_polls_through_the_step_and_holds_a_second_save() -> None:
    """The Desk card's polling goes through zipPollStep (a failed request never makes the job
    failed nor stops the polling), and Save & export waits while the export it follows is
    queued or running; the groups still save."""
    desk = (WEB / "src/Desk.tsx").read_text(encoding="utf-8")
    state = (WEB / "src/openSidesState.ts").read_text(encoding="utf-8")
    end = state[state.index("export function zipPollEnd") :][:1500]
    assert "zipPollStep(t.job, ticket.jobId, outcome)" in end
    store = state[state.index("export function zipJobStore") :]
    assert 'status: "failed"' not in store  # an error of the request is not the job's
    assert 'jobUnknown={zipTrack?.unknown ?? ""}' in desk
    src = (WEB / "src/OpenSides.tsx").read_text(encoding="utf-8")
    panel = src[src.index("export function DeskZipPanel") :]
    assert "const busy = zipJobLive(job);" in panel
    assert "exportBusy={busy}" in panel
    assert 'data-status={unknown ? "unknown" : job?.status}' in panel
    box = src[: src.index("export function DeskZipPanel")]
    assert "disabled={!sidesChanged || busy || exportBusy || exportStarting}" in box
    assert "if (exportBusy || exportStarting) return;" in box
    # the groups field is not held by the export
    field = box[box.index("<ZipGroupsField") :]
    field = field[: field.index("/>")]
    assert "exportBusy" not in field and "canSet={canEdit}" in field


def test_the_open_sides_box_tracks_its_sides_saves() -> None:
    """Every successful sides save bumps the sides revision; a load compares it, keeps the
    saved sides and leaves the choice alone when a save came after it was sent."""
    src = (WEB / "src/OpenSides.tsx").read_text(encoding="utf-8")
    assert "const startedSides = sidesRev.current;" in src
    assert "sidesSavedSince(startedSides, sidesRev.current, id)" in src
    assert "setDoc((now) => withLoaded(now, d, since, sidesSince))" in src
    assert "if (d && !sidesSince) {" in src
    save = src[src.index("const save = async () => {") :]
    save = save[: save.index("} catch (e) {")]
    assert "sidesRev.current = bumpSides(sidesRev.current, id);" in save
    # bumped after the answer was OK, not before the request
    assert save.index("if (!r.ok) throw") < save.index("bumpSides(")


def test_the_open_sides_box_loads_through_the_revision() -> None:
    """The component starts each load at the revision, merges through the helper, and every
    group save bumps it."""
    src = (WEB / "src/OpenSides.tsx").read_text(encoding="utf-8")
    assert "const started = groupsRev.current;" in src
    assert "groupsSavedSince(started, groupsRev.current, id)" in src
    assert "setDoc((now) => withLoaded(now, d, since, sidesSince))" in src
    assert "groupsRev.current = bumpGroups(groupsRev.current, id);" in src
    assert "setDoc(d);" not in src


def test_the_open_sides_box_merges_its_save_through_the_helper() -> None:
    """The component uses the helper on the current state, never the save's own groups."""
    src = (WEB / "src/OpenSides.tsx").read_text(encoding="utf-8")
    assert "setDoc((d) => (d ? withSavedSides(d, out) : d))" in src
    assert "groupsOf(out)" not in src


# ---- Codex final review (7 Dec 2026): exports followed by model id, stale polls, retry ----

# a deferred fetch: every request waits until the test answers it
_DEFERRED = r"""
import assert from 'node:assert/strict';
import { zipJobStore, zipPollBegin, zipPollEnd, zipTrackStart,
  zipJobRetryable, zipJobText } from './src/openSidesState.ts';
const asked = [];
const fetchJob = (id) => new Promise((resolve, reject) => asked.push({ id, resolve, reject }));
const reruns = [];
const rerunJob = (id) => new Promise((resolve, reject) => reruns.push({ id, resolve, reject }));
const flush = () => new Promise((r) => setTimeout(r, 0));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed")
def test_exports_are_followed_per_cover_across_cards() -> None:
    """Choosing another card does not stop the first cover's export: the store keeps both by
    model id, polls both, and the first one's end is heard (reload) while the other is open."""
    _node(
        _DEFERRED
        + r"""
const store = zipJobStore(fetchJob, rerunJob);
const ended = [];
const off = store.onEnded((m, j) => ended.push([m, j.status]));
let changes = 0;
store.subscribe(() => changes++);
store.start('box-a', { id: 'ja', status: 'queued' });
// the person moves to card B and saves its sides too
store.start('box-b', { id: 'jb', status: 'queued' });
assert.equal(store.live(), true);
let t = store.tick();
assert.deepEqual(asked.map((a) => a.id), ['ja', 'jb']);
asked[0].resolve({ id: 'ja', status: 'done' });
asked[1].resolve({ id: 'jb', status: 'running' });
await t;
assert.equal(store.get()['box-a'].job.status, 'done');
assert.equal(store.get()['box-b'].job.status, 'running');
assert.deepEqual(ended, [['box-a', 'done']]);
assert.ok(changes > 0);
// returning to card A shows where its export is now; B is still held (live)
assert.match(zipJobText(store.get()['box-a'].job), /^Exported/);
assert.equal(store.live(), true);
// the ended export is not polled again; B is
t = store.tick();
assert.deepEqual(asked.slice(2).map((a) => a.id), ['jb']);
asked[2].resolve({ id: 'jb', status: 'done' });
await t;
assert.deepEqual(ended, [['box-a', 'done'], ['box-b', 'done']]);
assert.equal(store.live(), false);
await store.tick(); // nothing live: no request
assert.equal(asked.length, 3);
off();
console.log('ok');
"""
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed")
def test_overlapping_and_late_polls_are_discarded() -> None:
    """One request per cover at a time; an answer overtaken by a newer job (or arriving after
    the end) never overwrites the newer state and never reloads twice."""
    _node(
        _DEFERRED
        + r"""
// the pure steps: a second begin while one is in flight is refused
let tracks = zipTrackStart({}, 'box', { id: 'j1', status: 'queued' });
const b1 = zipPollBegin(tracks, 'box');
assert.ok(b1);
assert.equal(zipPollBegin(b1.tracks, 'box'), null);
// the answer to the poll in flight: done, reload once
let e = zipPollEnd(b1.tracks, b1.ticket, { job: { id: 'j1', status: 'done' } });
assert.deepEqual([e.applied, e.reload, e.tracks.box.job.status], [true, true, 'done']);
// the same ticket answering again (a late "running"): not applied, no second reload
const late = zipPollEnd(e.tracks, b1.ticket, { job: { id: 'j1', status: 'running' } });
assert.deepEqual([late.applied, late.reload], [false, false]);
assert.equal(late.tracks, e.tracks);
assert.equal(late.tracks.box.job.status, 'done');
// an ended export starts no poll
assert.equal(zipPollBegin(e.tracks, 'box'), null);
// a ticket from before a new job of the same cover (same job id even) is stale
tracks = zipTrackStart(b1.tracks, 'box', { id: 'j1', status: 'queued' });
e = zipPollEnd(tracks, b1.ticket, { job: { id: 'j1', status: 'done' } });
assert.deepEqual([e.applied, e.reload, e.tracks.box.job.status], [false, false, 'queued']);
// an error answer on the ticket in flight: unknown, still live, in flight cleared
const b2 = zipPollBegin(tracks, 'box');
e = zipPollEnd(b2.tracks, b2.ticket, { error: 'Failed to fetch' });
assert.deepEqual([e.applied, e.reload, e.tracks.box.unknown, e.tracks.box.inflight],
  [true, false, 'Failed to fetch', null]);

// the store, out of order: j1's poll in flight, a new save (j2), j2 answers done, j1's late
// "running" arrives last
const store = zipJobStore(fetchJob, rerunJob);
const ended = [];
store.onEnded((m, j) => ended.push([m, j.id, j.status]));
store.start('box', { id: 'j1', status: 'queued' });
const t1 = store.tick();
const t1b = store.tick(); // the interval fires again while the first request waits
assert.deepEqual(asked.map((a) => a.id), ['j1']); // the in-flight guard: one request
store.start('box', { id: 'j2', status: 'queued' });
const t2 = store.tick();
assert.deepEqual(asked.map((a) => a.id), ['j1', 'j2']);
asked[1].resolve({ id: 'j2', status: 'done' });
await t2;
asked[0].resolve({ id: 'j1', status: 'running' });
await t1; await t1b;
assert.equal(store.get().box.job.id, 'j2');
assert.equal(store.get().box.job.status, 'done');
assert.deepEqual(ended, [['box', 'j2', 'done']]);
// the same order with "running" newer than a late "done" of the same job
store.start('box', { id: 'j3', status: 'queued' });
const t3 = store.tick();
asked[2].resolve({ id: 'j3', status: 'running' });
await t3;
const t4 = store.tick();
asked[3].resolve({ id: 'j3', status: 'done' });
await t4;
assert.deepEqual(ended.at(-1), ['box', 'j3', 'done']);
assert.equal(ended.length, 2);
console.log('ok');
"""
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed")
def test_a_failed_export_can_be_retried_and_is_followed_again() -> None:
    """Retry export: only a failed or interrupted export; the rerun's job is followed (live
    again, so Save & export is held again); a refusal keeps the old job; one retry at a time."""
    _node(
        _DEFERRED
        + r"""
assert.equal(zipJobRetryable(null), false);
for (const s of ['queued', 'running', 'done']) assert.equal(zipJobRetryable({ status: s }), false);
for (const s of ['failed', 'interrupted']) assert.equal(zipJobRetryable({ status: s }), true);
assert.match(zipJobText({ status: 'interrupted', error: 'restart' }), /Retry export/);
const store = zipJobStore(fetchJob, rerunJob);
const ended = [];
store.onEnded((m, j) => ended.push(j.id));
// nothing to retry
await assert.rejects(store.retry('box'), /no failed export/);
store.start('box', { id: 'j1', status: 'running' });
await assert.rejects(store.retry('box'), /no failed export/);
let t = store.tick();
asked[0].resolve({ id: 'j1', status: 'interrupted', error: 'the server stopped' });
await t;
assert.equal(store.live(), false);
// the server refuses: the old job stays
let r = store.retry('box');
assert.equal(reruns[0].id, 'j1');
await assert.rejects(store.retry('box'), /already being started/); // one at a time
reruns[0].reject(new Error('409 job j1 is running'));
await assert.rejects(r, /409/);
assert.equal(store.get().box.job.id, 'j1');
// the retry: the new job is followed, live again, polled and heard ending once
r = store.retry('box');
reruns[1].resolve({ id: 'j2', status: 'queued', rerun_of: 'j1' });
assert.equal((await r).id, 'j2');
assert.equal(store.get().box.job.id, 'j2');
assert.equal(store.get().box.unknown, '');
assert.equal(store.live(), true);
t = store.tick();
assert.equal(asked.at(-1).id, 'j2');
asked.at(-1).resolve({ id: 'j2', status: 'done' });
await t;
assert.deepEqual(ended, ['j1', 'j2']);
// a sides save while a retry waits wins: the late rerun answer does not replace it
store.start('box', { id: 'j3', status: 'failed', error: 'x' });
r = store.retry('box');
store.start('box', { id: 'j4', status: 'queued' });
reruns[2].resolve({ id: 'j5', status: 'queued' });
await r;
assert.equal(store.get().box.job.id, 'j4');
console.log('ok');
"""
    )


def test_the_desk_page_polls_and_the_card_reads_by_model_id() -> None:
    """The export is kept and polled on the Desk page (deskZipJobs), never in the card: the
    card reads its own cover's entry, its saves and retries go to the store, and an ended
    export reloads the list and the card when it is the one open."""
    desk = (WEB / "src/Desk.tsx").read_text(encoding="utf-8")
    assert "export const deskZipJobs = zipJobStore<Job>(" in desk
    assert "(id) => api.rerunJob(id)" in desk
    page = desk[desk.index("export function Desk(") : desk.index("function CardView(")]
    assert "setInterval(() => void deskZipJobs.tick(), 2000)" in page
    assert "deskZipJobs.onEnded(" in page
    assert "if (selectedRef.current === modelId) setCardRev((n) => n + 1);" in page
    card = desk[desk.index("function CardView(") :]
    assert "deskZipJobs.tick" not in card  # the card never polls: leaving it stops nothing
    assert "useSyncExternalStore(" in card and ")[id];" in card
    assert "deskZipJobs.start(id, j)" in card
    assert "await deskZipJobs.retry(id);" in card
    assert "onRetry={onZipRetry}" in card
    assert "setZipJob(null)" not in desk  # choosing another card no longer drops the export


def test_the_desk_zip_panel_offers_retry_export() -> None:
    """A failed or interrupted export shows Retry export to those who may save the sides;
    the groups field is unaffected by it."""
    src = (WEB / "src/OpenSides.tsx").read_text(encoding="utf-8")
    panel = src[src.index("export function DeskZipPanel") :]
    panel = panel[: panel.index("const pts = ")]
    assert "const bad = zipJobRetryable(job);" in panel
    assert "const canRetry = bad && canSet && canLoad && !!onRetry;" in panel
    assert 'data-testid="desk-zip-retry"' in panel
    assert "if (!onRetry || retrying || busy || starting) return;" in panel
    assert "Retry export" in panel


# ---- Codex final review 2 (7 Dec 2026): one start at a time, the panel kept with its job ----


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed")
def test_a_save_and_a_retry_share_one_pending_start_lock() -> None:
    """While a sides save's PUT or a retry's POST rerun is in flight, the cover's start lock is
    held: the other action is refused, other covers are free, and the lock is released on
    success and on failure with the tracking still right."""
    _node(
        _DEFERRED
        + r"""
const store = zipJobStore(fetchJob, rerunJob);
let changes = 0;
store.subscribe(() => changes++);
assert.deepEqual(store.starting(), {});
// a save in flight: a retry of the same cover and a second save are refused
let release;
const put = new Promise((r) => { release = r; });
const save = store.withStart('box', 'save', async () => {
  const job = await put;
  store.start('box', job);
});
assert.equal(store.starting().box, 'save');
assert.ok(changes > 0);
store.start('box', { id: 'j0', status: 'failed', error: 'x' }); // an older failed export
await assert.rejects(store.retry('box'), /sides save is already starting/);
assert.equal(reruns.length, 0); // the competing rerun was never sent
await assert.rejects(store.withStart('box', 'save', async () => 1), /sides save/);
// another cover is not held
assert.equal(await store.withStart('other', 'save', async () => 7), 7);
release({ id: 'j1', status: 'queued' });
await save;
assert.equal(store.starting().box, undefined); // released on success
assert.equal(store.get().box.job.id, 'j1'); // the save's job is followed
// a failed save releases too
await assert.rejects(
  store.withStart('box', 'save', async () => { throw new Error('500'); }), /500/);
assert.deepEqual(store.starting(), {});
// a retry in flight: a save is refused, then released on failure, then on success
store.start('box', { id: 'j2', status: 'interrupted', error: 'restart' });
let r = store.retry('box');
assert.equal(store.starting().box, 'retry');
await assert.rejects(store.withStart('box', 'save', async () => 1), /already being started again/);
await assert.rejects(store.retry('box'), /already being started again/);
assert.equal(reruns.length, 1);
reruns[0].reject(new Error('409'));
await assert.rejects(r, /409/);
assert.deepEqual(store.starting(), {});
assert.equal(store.get().box.job.id, 'j2'); // the old job stays
r = store.retry('box');
reruns[1].resolve({ id: 'j3', status: 'queued' });
await r;
assert.deepEqual(store.starting(), {});
assert.equal(store.get().box.job.id, 'j3');
assert.equal(store.live(), true);
// a save is accepted again once the retry's start ended
await store.withStart("box", "save", async () =>
  store.start("box", { id: "j4", status: "queued" }));
assert.equal(store.get().box.job.id, 'j4');
console.log('ok');
"""
    )


def test_the_desk_card_holds_both_buttons_while_an_export_starts() -> None:
    """The card reads the shared lock and passes it down; the save runs its PUT under it and
    both Save & export and Retry export are disabled while it is held."""
    desk = (WEB / "src/Desk.tsx").read_text(encoding="utf-8")
    card = desk[desk.index("function CardView(") :]
    assert "deskZipJobs.starting," in card
    assert 'deskZipJobs.withStart(id, "save", run)' in card
    assert "starting={zipStarting}" in card
    assert "startLock={onZipStartLock}" in card
    src = (WEB / "src/OpenSides.tsx").read_text(encoding="utf-8")
    box = src[src.index("export function OpenSides(") : src.index("export function DeskZipPanel")]
    assert "if (exportBusy || exportStarting) return;" in box
    assert "await locked(async () => {" in box
    assert "disabled={!sidesChanged || busy || exportBusy || exportStarting}" in box
    panel = src[src.index("export function DeskZipPanel") :]
    panel = panel[: panel.index("const pts = ")]
    assert "disabled={retrying || starting}" in panel
    assert "exportStarting={starting}" in panel
    assert "startLock={startLock}" in panel


def test_the_desk_zip_panel_stays_while_its_export_is_tracked() -> None:
    """A tracked export (a failed or interrupted one too) keeps the Zip set panel on the card
    even when, after the stale sides were dropped, card.zip and zip_available are false; a
    cover with neither the capability nor a job shows no panel."""
    desk = (WEB / "src/Desk.tsx").read_text(encoding="utf-8")
    card = desk[desk.index("function CardView(") :]
    flat = " ".join(card.split())
    assert "{(card.zip || card.zip_available || !!zipTrack || zipStarting) && (" in flat
    # zipTrack is the persistent store's entry for this cover, not card state
    track = "const zipTrack = useSyncExternalStore( deskZipJobs.subscribe, deskZipJobs.get, )[id];"
    assert track in flat
