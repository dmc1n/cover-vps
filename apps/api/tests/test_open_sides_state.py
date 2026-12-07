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


def test_the_open_sides_box_loads_through_the_revision() -> None:
    """The component starts each load at the revision, merges through the helper, and every
    group save bumps it."""
    src = (WEB / "src/OpenSides.tsx").read_text(encoding="utf-8")
    assert "const started = groupsRev.current;" in src
    assert "groupsSavedSince(started, groupsRev.current, id)" in src
    assert "setDoc((now) => withLoaded(now, d, since))" in src
    assert "groupsRev.current = bumpGroups(groupsRev.current, id);" in src
    assert "setDoc(d);" not in src


def test_the_open_sides_box_merges_its_save_through_the_helper() -> None:
    """The component uses the helper on the current state, never the save's own groups."""
    src = (WEB / "src/OpenSides.tsx").read_text(encoding="utf-8")
    assert "setDoc((d) => (d ? withSavedSides(d, out) : d))" in src
    assert "groupsOf(out)" not in src
