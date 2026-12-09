"""The workshop's own reference per model, compared and learned from (ADR-070).

On a model's page a colleague uploads what the workshop knows to be right: a 3D model of the
cover and/or a PDF (its drawing or pattern). It is kept in models/<id>/reference/ and compared
with the program's cover in the background (coverengine/compare.py): the surface's deviation in
mm with a coloured 3D view, the PDF's sizes found or not, the AI's list of differences and the
lessons it proposes. A person accepts a lesson; accepted lessons go to the data folder's
learning/lessons.json (they last across releases) and from there into every AI prompt. Every
comparison is logged in learning/references.jsonl, the material the program learns from.

Every upload gets a report in plain words (ADR-074): what was received, how it was read, what
the comparison found, the double check by two AIs (a PDF: Gemini looks, DeepSeek reads the
numbers, they check each other; a 3D model: DeepSeek explains the deviation), what changed in
the program (nothing by itself; the lessons a person accepted), and one verdict on top. Each
report is kept in reference/history/ as well, so earlier uploads stay visible.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

SURFACE_SUFFIXES = {".step", ".stp", ".iges", ".igs", ".stl", ".obj", ".ply", ".glb"}
MAX_BYTES = 200 * 1024 * 1024  # param-ok: a large STEP file


ONE_AT_A_TIME = threading.Semaphore(1)  # one reference comparison in a child at a time
LAST_PID = [0]  # the last child's pid (a test checks it is not the server's)
IN_CHILD = True  # tests with stubbed AI run it in-process (the child would not see the stubs)


def parse_in_child(model_dir: Path, kind: str, path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """The comparison and its AI double check, run in a child process under the job limits
    (coverapi.limited, as every `cover` step; security audit 9 Dec 2026). A child that runs out
    of memory or time ends alone and the comparison says so; the web server stays up."""
    import subprocess
    import sys

    from coverapi import reference_run
    from coverapi.jobs import job_limits

    if not IN_CHILD:
        got = reference_run.run(model_dir, kind, path)
        return dict(got["res"]), dict(got["dc"] or {})
    wall, as_mb, cpu_s = job_limits()
    out = path.parent / f"{kind}.result.json"
    out.unlink(missing_ok=True)
    cmd = [sys.executable, "-m", "coverapi.limited", str(as_mb), str(cpu_s),
           "coverapi.reference_run", str(model_dir), kind, str(path), str(out)]  # fmt: skip
    with ONE_AT_A_TIME:
        try:
            subprocess.run(cmd, timeout=wall or None, capture_output=True, check=False)
        except subprocess.TimeoutExpired:
            pass
    try:
        got = json.loads(out.read_text())
        out.unlink(missing_ok=True)
        LAST_PID[0] = int(got.get("pid") or 0)
        return dict(got["res"]), dict(got["dc"] or {})
    except (OSError, ValueError, KeyError, TypeError):
        err = "the reference could not be compared within the limits (too large or broken)"
        return {"kind": kind, "reference": path.name, "error": err}, {}


def install(app: FastAPI, store: Any) -> None:
    from coverapi.security import require

    lock = threading.Lock()
    learning = store.root / "learning"

    def folder(model_id: str) -> Path:
        try:
            d = store.model_dir(model_id)
        except KeyError:
            raise HTTPException(404, f"no model {model_id!r}") from None
        if not d.is_dir():
            raise HTTPException(404, f"no model {model_id!r}")
        return Path(d) / "reference"

    def accepted(model_id: str) -> list[dict[str, Any]]:
        path = learning / "lessons.json"
        kept = json.loads(path.read_text()) if path.is_file() else []
        return [k for k in kept if k.get("model_id") == model_id and k.get("from") == "reference"]

    def history(ref: Path) -> list[dict[str, Any]]:
        h = ref / "history"
        if not h.is_dir():
            return []
        out = []
        for p in sorted(h.glob("*.json"), reverse=True):
            try:
                out.append(json.loads(p.read_text()))
            except (OSError, json.JSONDecodeError):
                continue
        return out

    def state(model_id: str) -> dict[str, Any]:
        from coverengine import compare as cmp

        ref = folder(model_id)
        doc = (
            json.loads((ref / "compare.json").read_text())
            if (ref / "compare.json").is_file()
            else {}
        )
        mine = accepted(model_id)
        for res in doc.values():  # the last step is today's: lessons are accepted later
            if isinstance(res, dict) and isinstance(res.get("report"), dict):
                steps = [s for s in res["report"].get("steps", [])
                         if s.get("title") != "What changed in the program"]  # fmt: skip
                res["report"]["steps"] = [*steps, cmp.changes_step(res, mine)]
        files = (
            sorted(p.name for p in ref.glob("*") if p.stem in ("surface", "drawing"))
            if ref.is_dir()
            else []
        )
        return {"files": files, "compare": doc, "running": (ref / "running").is_file(),
                "has_view": (ref / "compare.glb").is_file(), "history": history(ref),
                "accepted": mine}  # fmt: skip

    def compare(model_id: str, kind: str, path: Path, by: str) -> None:
        from coverengine import compare as cmp

        ref = path.parent
        try:
            res, dc = parse_in_child(ref.parent, kind, path)
            res["time"], res["by"] = time.time(), by
            src = ref / f"{kind}.source.json"
            source = json.loads(src.read_text()) if src.is_file() else {}
            source.setdefault("name", path.name)
            source.setdefault("by", by)
            source.setdefault("time", res["time"])
            source["bytes"] = path.stat().st_size
            try:  # the report and its AI double check are advice: never lose the comparison
                res["report"] = cmp.report(kind, res, source, dc)
            except Exception as exc:  # noqa: BLE001
                res["report"] = {"verdict": "look", "headline": cmp.VERDICTS["look"],
                                 "steps": [{"title": "Report", "status": "bad",
                                            "detail": [f"The report failed: {exc}"]}]}  # fmt: skip
            with lock:
                done = ref / "compare.json"
                doc = json.loads(done.read_text()) if done.is_file() else {}
                doc[kind] = res
                tmp = ref / "compare.tmp"
                tmp.write_text(json.dumps(doc, indent=1))
                tmp.replace(done)  # never half written
                hist = ref / "history"
                hist.mkdir(exist_ok=True)
                rep = res["report"]
                entry = {"kind": kind, "file": source["name"], "by": by, "time": res["time"],
                         "verdict": rep.get("verdict"), "headline": rep.get("headline"),
                         "report": rep}  # fmt: skip
                stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(res["time"]))
                tmp = hist / f"{stamp}-{kind}.tmp"
                tmp.write_text(json.dumps(entry, indent=1))
                tmp.replace(hist / f"{stamp}-{kind}.json")
                learning.mkdir(parents=True, exist_ok=True)
                with (learning / "references.jsonl").open("a") as fh:
                    fh.write(json.dumps({"model": model_id, **res}) + "\n")
        finally:
            (ref / "running").unlink(missing_ok=True)

    @app.get("/api/models/{model_id}/reference")
    def get_reference(model_id: str) -> dict[str, Any]:
        return state(model_id)

    @app.post("/api/models/{model_id}/reference")
    async def put_reference(
        model_id: str,
        request: Request,
        file: UploadFile = File(...),  # noqa: B008
    ) -> dict[str, Any]:
        user = require(request, "edit")
        name = file.filename or ""
        suffix = Path(name).suffix.lower()
        if suffix == ".pdf":
            kind = "drawing"
        elif suffix in SURFACE_SUFFIXES:
            kind = "surface"
        else:
            raise HTTPException(400, "a 3D model of the cover (STEP, STL, OBJ, GLB...) or a PDF")
        data = await file.read()
        if len(data) > MAX_BYTES:
            raise HTTPException(400, "the file is larger than 200 MB")
        if kind == "drawing":
            from coverengine.safeimage import TooLargeImage, check_upload_pdf

            try:  # pages and page sizes within limits.pdf_* (ADR-123)
                check_upload_pdf(data)
            except TooLargeImage as exc:
                raise HTTPException(400, str(exc)) from None
        ref = folder(model_id)
        ref.mkdir(parents=True, exist_ok=True)
        for old in ref.glob(f"{kind}.*"):
            old.unlink()
        path = ref / f"{kind}{suffix}"
        path.write_bytes(data)
        source = {"name": name, "by": user.username, "time": time.time(), "bytes": len(data)}
        (ref / f"{kind}.source.json").write_text(json.dumps(source))
        (ref / "running").write_text(kind)
        threading.Thread(target=compare, args=(model_id, kind, path, user.username),
                         daemon=True).start()  # fmt: skip
        return state(model_id)

    @app.get("/api/models/{model_id}/reference/compare.glb")
    def compare_view(model_id: str) -> FileResponse:
        path = folder(model_id) / "compare.glb"
        if not path.is_file():
            raise HTTPException(404, "no comparison in 3D yet")
        return FileResponse(path, media_type="model/gltf-binary")

    @app.get("/api/models/{model_id}/reference/{kind}")
    def reference_file(model_id: str, kind: str) -> FileResponse:
        hits = [p for p in folder(model_id).glob(f"{kind}.*") if not p.name.endswith(".json")]
        if kind not in ("surface", "drawing") or not hits:
            raise HTTPException(404, "no such reference")
        return FileResponse(hits[0], filename=f"{model_id}-reference-{hits[0].name}")

    @app.post("/api/models/{model_id}/reference/lessons/{index}")
    def accept_lesson(model_id: str, index: int, request: Request) -> dict[str, Any]:
        """A proposed lesson, accepted by a person: from now on in every AI prompt."""
        user = require(request, "edit")
        doc = state(model_id)["compare"].get("drawing") or {}
        proposed = (doc.get("ai") or {}).get("lessons") or []
        if not 0 <= index < len(proposed):
            raise HTTPException(404, "no such lesson")
        lesson = {**proposed[index], "model_id": model_id, "from": "reference",
                  "accepted_by": user.username, "time": time.time()}  # fmt: skip
        learning.mkdir(parents=True, exist_ok=True)
        path = learning / "lessons.json"
        kept = json.loads(path.read_text()) if path.is_file() else []
        if not any(k.get("rule") == lesson.get("rule") for k in kept):
            kept.append(lesson)
            path.write_text(json.dumps(kept, indent=1))
        return {"accepted": lesson, "lessons": len(kept)}
