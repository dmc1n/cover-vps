"""cover.json's catalogue info under the cover's lock and never half written (review M1).

The Desk's status reaches cover.json through `catalogue.set_info`, a read-modify-write of the
whole file. A parameter save at the same moment (`Store.save_parameters`, under `cover_lock`)
must not be lost to the Desk's stale read, nor the Desk's status to the save.
"""

import json
import logging
import threading
from pathlib import Path
from typing import Any

import pytest
from coverapi import desk
from coverapi.cover_file import cover_lock, write_cover
from coverapi.store import Store
from coverengine import atomic, catalogue

HOLD_S = 3.0  # the longest the Desk's read waits for the test (only when something is wrong)


def test_a_parameter_save_during_a_desk_status_change_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path)
    d = store.models / "chair-1"
    d.mkdir(parents=True)
    (d / "cover.json").write_text(
        json.dumps({"format_version": 1, "model_id": "chair-1", "status": "checked"})
    )
    desk_read, go = threading.Event(), threading.Event()
    original = catalogue.read_cover_definition

    def slow_read(model_dir: Path) -> Any:
        """The Desk's read of cover.json, held open until the parameter save had its chance."""
        doc = original(model_dir)
        if threading.current_thread().name == "desk":
            desk_read.set()
            go.wait(HOLD_S)
        return doc

    monkeypatch.setattr(catalogue, "read_cover_definition", slow_read)
    errors: list[BaseException] = []

    def run(fn: Any) -> None:
        try:
            fn()
        except BaseException as exc:  # noqa: BLE001 - reported by the test
            errors.append(exc)

    # an order to production puts the cover on the Desk: its catalogue status becomes draft
    approver = threading.Thread(
        target=run,
        args=(lambda: desk.mark_order(d, 7, "Rens", tmp_path / "learning"),),
        name="desk",
    )
    editor = threading.Thread(
        target=run,
        args=(lambda: store.save_parameters("chair-1", {"hull.clearance_mm": 17}),),
        name="editor",
    )
    approver.start()
    assert desk_read.wait(HOLD_S), "the Desk never read cover.json"
    editor.start()
    editor.join(0.5)  # without the lock the save lands now, inside the Desk's read window
    go.set()
    approver.join(HOLD_S)
    editor.join(HOLD_S)
    assert not approver.is_alive() and not editor.is_alive(), "a lock was never let go"
    assert errors == []
    doc = json.loads((d / "cover.json").read_text())
    assert doc["status"] == "draft"  # the Desk's change
    assert doc["parameters"] == {"hull": {"clearance_mm": 17}}  # the editor's change
    assert desk.state(d)["status"] == desk.WAITING


def test_set_info_never_leaves_a_half_written_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The write goes to a temp file and replaces cover.json whole: a write that fails midway
    leaves the old file and no temp file behind."""
    d = tmp_path / "chair-2"
    d.mkdir()
    before = {"format_version": 1, "model_id": "chair-2", "status": "checked", "notes": "kept"}
    write_cover(d / "cover.json", before)

    def broken_dumps(*a: Any, **k: Any) -> str:
        raise OSError("disk full")

    monkeypatch.setattr(atomic.json, "dumps", broken_dumps)
    with pytest.raises(OSError), cover_lock(d):
        catalogue.set_info(d, {"status": "draft"})
    monkeypatch.undo()
    assert json.loads((d / "cover.json").read_text()) == before
    assert [p.name for p in d.iterdir()] == ["cover.json"]


def test_a_failed_catalogue_sync_is_logged_and_the_desk_goes_on(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Review M2: cover.json that cannot take the Desk's status (here: not readable as a
    cover) never blocks the Desk, and the mismatch is logged with its traceback."""
    d = tmp_path / "models" / "chair-3"
    d.mkdir(parents=True)
    (d / "cover.json").write_text("[1, 2]")  # not an object: set_info raises
    with caplog.at_level(logging.ERROR, logger="coverapi.desk"):
        st = desk.mark_order(d, 9, "Rens", tmp_path / "learning")
    assert st["status"] == desk.WAITING
    rec = [r for r in caplog.records if "catalogue status of chair-3" in r.getMessage()]
    assert rec and rec[0].exc_info is not None
