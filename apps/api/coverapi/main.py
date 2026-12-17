"""The web app's server: the API under /api and the built browser app (apps/web/dist) at /.

    COVER_DATA_DIR=data uv run cover-web          # http://127.0.0.1:8080

One process, one port, on 127.0.0.1 only: the reverse proxy (deploy/Caddyfile) serves it to
the internet over https. Users must log in (COVER_LOGIN=off turns that off for a local trial).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from coverengine import __version__
from coverengine.catalogue import KEPT, compare_files, info, revision_file, set_info
from coverengine.errors import CoverError
from coverengine.params.registry import ParamError, list_families, repo_root
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from coverapi.cover_file import cover_lock
from coverapi.jobs import Jobs, JobSpec, store_upload
from coverapi.plan import plan, save_seams
from coverapi.references import ZipTooLarge, register, unpack
from coverapi.store import ALLOWED, MEDIA, STEPS, UPLOAD_SUFFIXES, Store, registry_specs


class RunRequest(BaseModel):
    # default: everything after import; the steps whose inputs did not change skip themselves
    # (the server decides, ADR-080), unless `force`
    steps: list[str] | None = None
    trial: dict[str, Any] = {}
    force: bool = False


class ParametersRequest(BaseModel):
    values: dict[str, Any]


class InfoRequest(BaseModel):
    family: str | None = None
    category: str | None = None
    status: str | None = None
    tags: list[str] | None = None
    notes: str | None = None
    no_cover: bool | None = None  # true: kept, but not in the shop and not on the Desk
    no_cover_reason: str | None = None


class BatchRequest(BaseModel):
    model_ids: list[str] | None = None
    family: str | None = None
    steps: list[str] | None = None
    trial: dict[str, Any] = {}


class KindRequest(BaseModel):
    kind: str  # product | cover
    run: bool = True


class AiApplyRequest(BaseModel):
    action: str
    value: float | None = None


class SeamsRequest(BaseModel):
    automatic: bool = False  # true: forget the hand-placed seams
    skirt_seams: list[list[float]] | None = None  # plan points, one per vertical skirt seam
    top_seams: list[list[list[float]]] | None = None  # plan polylines
    run: bool = True  # cut and flatten again straight away


# files that carry the cutting file's piece outlines at scale (security audit 9 Dec 2026)
OUTLINES = ("finished.json",)


def _named(model_id: str, name: str, revision: int | None = None) -> tuple[str, str]:
    """A download carries the model's name, not "cut.dxf": the cutting table's file is
    <model>.dxf (with -r<n> for a kept revision), the others <model>-<file> (the owner, 5 Oct)."""
    rev = f"-r{revision}" if revision is not None else ""
    stem, suffix = Path(name).stem, Path(name).suffix
    file = f"{model_id}{rev}{suffix}" if stem == "cut" else f"{model_id}{rev}-{name}"
    kind = "attachment" if suffix in (".dxf", ".pdf", ".svg", ".json") else "inline"
    return file, kind


def _auto_drape() -> bool:
    env = os.environ.get("COVER_AUTO_DRAPE")
    if env in ("on", "off"):
        return env == "on"
    from coverengine.params import Registry

    return bool(Registry.load(None).resolve()["drape.auto"])


def create_app(
    data_dir: Path, web_dir: Path | None = None, login_required: bool = False
) -> FastAPI:
    """`login_required`: users must log in (the served app, `cover-web`); off in the tests."""
    from coverapi.auth import Auth
    from coverapi.security import install, require

    store = Store(data_dir)
    store.ensure()
    # the drape after every full calculation: off by default (drape.auto, ADR-080); the env
    # COVER_AUTO_DRAPE=on|off overrides it
    jobs = Jobs(
        store,
        drape_after_export=_auto_drape(),
        drape_workers=int(os.environ.get("COVER_DRAPE_WORKERS", "4")),
    )
    jobs.recover()  # what a stopped server left running is "interrupted" (ADR-129)
    app = FastAPI(
        title="Cover Studio", version=__version__, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.store, app.state.jobs = store, jobs
    auth = Auth(store.root / "app.db")
    install(app, auth, login_required)
    from coverapi import mailer, webshop

    mailer.install(app, auth)  # the outbox and the send log (ADR-129)
    if login_required:  # the served app: settings that would fail open, said loudly (ADR-172)
        from coverapi import config_checks

        app.state.config_since = config_checks.log_at_start(auth)

    webshop.install(app, auth, store.root / "quotes", store.models)
    from coverapi import own_reference

    own_reference.install(app, store)  # the workshop's own reference per model (ADR-070)
    from coverapi import desk, questions

    desk.install(app, store)  # the drawing desk: people approve, the AI sorts (ADR-079)
    questions.install(app, auth, store.root, Path(store.models))  # questions at the Desk (ADR-109)
    from coverapi import drawing_upload, unfold

    drawing_upload.install(app, store, jobs)  # route A: a drawing (PDF) -> a cover (ADR-081)
    unfold.install(app, store)  # the cover unfolded, with where its fabric goes (ADR-085)
    from coverapi import measure

    measure.install(app, store)  # measuring on the 3D cover, the check list (ADR-111)
    from coverapi import cutview

    cutview.install(app, store)  # the cutting file drawn from cut.dxf, behind no download (ADR-147)
    from coverapi import arrangements

    arrangements.install(app, store, jobs)  # furniture placed together, one cover (ADR-089)
    from coverapi import open_sides

    open_sides.install(app, store, jobs)  # a cover's open sides, for zip sets (ADR-169)
    from coverapi import products_sheet

    # the workshop's product list linked to the drawing covers (ADR-091)
    import_products = products_sheet.install(app, store)
    from coverapi import links

    links.install(app, store)  # a drawing cover and a 3D-model cover linked (ADR-132)
    from coverapi import shop

    shop.install(app, auth, store.root, jobs, store)
    from coverapi import shop_suggest

    shop_suggest.install(app, auth, store.root, store)  # sizes from a photo or a link (ADR-086)
    from coverapi import prices

    prices.install(app, auth, store)  # prices and costing, versioned (ADR-098)
    from coverapi import b2b

    b2b.install(app, auth, store.root, store)  # the B2B shop: logins, own prices (ADR-104)
    from coverapi import agent_api, agent_pages

    # the API for AI agents (/api/v2), its pages, llms-full.txt (ADR-139); after the B2B shop
    agent_sub = agent_api.install(app, auth, store.root, store)
    agent_pages.install(app, auth, agent_sub)
    from coverapi import agent_mcp

    agent_mcp.install(app, auth, agent_sub)  # the MCP server at /mcp over the same API (ADR-145)
    from coverapi import dealer_embed

    # our configurator on dealers' own websites, at their prices (ADR-150); after the B2B shop
    dealer_embed.install(app, auth, store.root, store)

    def model_or_404(model_id: str) -> Path:
        try:
            d = store.model_dir(model_id)
        except KeyError:
            raise HTTPException(404, f"no model {model_id!r}") from None
        if not d.is_dir():
            raise HTTPException(404, f"no model {model_id!r}")
        return d

    release = repo_root().name if repo_root().name.startswith("v") else "development"

    @app.get("/api/health")
    def health() -> dict[str, str]:
        # the release is the folder the app runs from (~/releases/v1.2.3, ADR-053)
        return {"status": "ok", "engine": __version__, "release": release}

    @app.get("/api/models")
    def models() -> list[dict[str, Any]]:
        return store.list_models()

    @app.post("/api/models")
    async def upload(
        file: UploadFile = File(...),  # noqa: B008 - FastAPI's way
        units: str | None = Form(None),  # noqa: B008
        up: str | None = Form(None),  # noqa: B008
        run_all: bool = Form(True),  # noqa: B008
        kind: str | None = Form(None),  # noqa: B008 - product | cover; none: ask after import
    ) -> dict[str, Any]:
        """Without `kind` only the import runs: the web app shows what the program thinks the
        file is (the furniture or the cover surface only) and the owner confirms (ADR-039)."""
        from coverengine.io.kind import confirm

        name = file.filename or "model"
        if Path(name).suffix.lower() not in UPLOAD_SUFFIXES:
            raise HTTPException(400, f"{name}: not a 3D file this program reads")
        model_id = store.new_id(name)
        path = store_upload(store, model_id, name, await file.read())
        store.model_dir(model_id).mkdir(parents=True)
        if kind:
            try:
                confirm(store.model_dir(model_id), kind)
            except CoverError as exc:
                raise HTTPException(400, str(exc)) from None
        steps = STEPS if run_all and kind else ["import"]
        job = jobs.submit(JobSpec(model_id, list(steps), {}, str(path), units or None, up or None))
        return {"model_id": model_id, "job": job}

    @app.get("/api/models/{model_id}")
    def model(model_id: str) -> dict[str, Any]:
        from coverapi.approval import STAMPED, legacy

        d = model_or_404(model_id)
        out = store.summary(model_id)
        out["job"] = jobs.latest(model_id)
        # the retired definitive approval (ADR-047), kept as history only (ADR-128)
        out["approval"] = legacy(d)
        from coverengine.params import Registry

        params = Registry.load(None).resolve()
        out["dxf_ok"] = desk.dxf_allowed(d, params)  # ADR-079
        st = desk.state(d)
        out["desk_status"] = st["status"]
        # the Desk's approval, the only one (ADR-128): who, when, which revision, its stamped PDFs
        ok = st.get("approved") or {}
        out["desk_approved"] = {k: ok.get(k) for k in ("by", "time", "revision")} if ok else None
        out["stamped"] = [f for f in STAMPED if desk.stamped_ok(d, f)]
        # the Workshop's line for this cover (approved or produced; fit, the revision to cut),
        # for the summary at the top of its page (ADR-126); None before the Desk approves
        out["workshop"] = desk.workshop_item(d, params)
        return out

    @app.get("/api/models/{model_id}/files/{name:path}")
    def file(model_id: str, name: str, request: Request) -> FileResponse:
        d = model_or_404(model_id)
        if name.startswith(desk.PICTURES_DIR + "/"):  # a Desk picture (ADR-096)
            pic = desk.picture_file(d, name.removeprefix(desk.PICTURES_DIR + "/"))
            if pic is None:
                raise HTTPException(404, f"no file {name!r}")
            return FileResponse(pic, media_type="image/png")
        if name == "sizes.pdf":  # made when it is opened (ADR-080)
            from coverengine.export.drawing import ensure_sizes

            ensure_sizes(d)
        elif name == "vents.json":
            from coverengine.finish.vents3d import ensure_vents

            ensure_vents(d)
        elif name == "zippers.json":  # each open side's zipper in 3D (ADR-180)
            from coverengine.connect import zippers_doc

            zippers_doc(d)
        elif name == "checklist.pdf":  # the workshop's check list (ADR-111)
            from coverengine.export.checklist import ensure_checklist

            ensure_checklist(d)
        if name not in ALLOWED or not (d / name).is_file():
            raise HTTPException(404, f"no file {name!r}")
        if name.endswith(".dxf"):  # a cutting-table file: only an approved cover (ADR-079, 128)
            desk.gate(d, model_id, request, name=name)
        elif name in OUTLINES:
            _outline_gate(d, request)
        elif name == "cut.svg" and getattr(getattr(request.state, "user", None), "role",
                                           None) == "viewer":  # fmt: skip
            # the DXF's geometry at scale: viewers never see the cutting file (ADR-147, ADR-164)
            raise HTTPException(403, "viewers do not see the cutting file")
        elif name.endswith(".svg") and getattr(getattr(request.state, "user", None), "role",
                                               None) == desk.WORKSHOP_ROLE:  # fmt: skip
            # the workshop login sees a cover's pieces as a flat drawing only where it may cut
            # them (Codex's review of ADR-147): cut.svg is the DXF's geometry at scale
            from coverengine.params import Registry

            if not desk.dxf_allowed(d, Registry.load(None).resolve()):
                raise HTTPException(
                    403, "the workshop sees the cut pieces once the Desk approved them"
                )
        suffix = Path(name).suffix
        file, kind = _named(model_id, name)
        # a cover's files change when it is built again under the same address: the browser
        # asks every time (ETag, 304) and never shows a cached old one. Rens judged C27 and S32
        # on 14 Oct 2026 by the vents of 9 Oct, D1 and D2 by their pieces of 9 Oct, the Desk's
        # 3D cached (ADR-138, ADR-140)
        return FileResponse(d / name, media_type=MEDIA.get(suffix, "application/octet-stream"),
                            filename=file, content_disposition_type=kind,
                            headers={"Cache-Control": "no-cache"})  # fmt: skip

    @app.get("/api/parameters")
    def parameters() -> list[dict[str, Any]]:
        return registry_specs()

    @app.get("/api/models/{model_id}/parameters")
    def model_parameters(model_id: str) -> dict[str, Any]:
        model_or_404(model_id)
        return store.parameters(model_id)

    @app.put("/api/models/{model_id}/parameters")
    def save_parameters(model_id: str, req: ParametersRequest) -> dict[str, Any]:
        model_or_404(model_id)
        try:
            return store.save_parameters(model_id, req.values)
        except (ParamError, KeyError) as exc:
            raise HTTPException(400, str(exc)) from None

    # ---- the marker: the cover's pieces nested on the roll (ADR-187, ADR-189) -----------------
    def _marker(model_id: str, request: Request) -> tuple[Path, dict[str, Any], Path]:
        from coverengine.export import nest
        from coverengine.params.registry import resolve_model

        d = model_or_404(model_id)
        if not (d / "finished.json").is_file():
            raise HTTPException(404, "no cut pieces yet")
        _outline_gate(d, request)  # the cutting file's geometry: as cut.svg (ADR-147)
        found = nest.marker(d, resolve_model(d), nest.cache_dir(store.models))
        if found is None:
            raise HTTPException(404, "not nested yet: the nest runs every night (nest_fill)")
        return d, found[0], found[1]

    @app.get("/api/models/{model_id}/marker")
    def marker(model_id: str, request: Request) -> dict[str, Any]:
        _, out, _ = _marker(model_id, request)
        keep = ("length_mm", "area_m2", "efficiency", "pieces", "engine", "outlines")
        return {**{k: out.get(k) for k in keep}, "usable_mm": out["settings"]["usable_mm"]}

    @app.get("/api/models/{model_id}/marker.{kind}")
    def marker_file(model_id: str, kind: str, request: Request) -> FileResponse:
        if kind not in ("svg", "dxf"):
            raise HTTPException(404, "marker.svg or marker.dxf")
        d, _, base = _marker(model_id, request)
        if kind == "dxf":  # a cutting-table file: only an approved cover, as cut.dxf (ADR-079)
            desk.gate(d, model_id, request)
        path = base.with_suffix(f".{kind}")
        if not path.is_file():
            raise HTTPException(404, f"no marker.{kind}")
        media = "image/svg+xml" if kind == "svg" else "application/dxf"
        return FileResponse(path, media_type=media, filename=f"{model_id}-marker.{kind}",
                            headers={"Cache-Control": "no-cache"})  # fmt: skip

    # ---- the company settings the owner changes himself (ADR-188) ------------------------------
    @app.get("/api/admin/company-parameters")
    def company_parameters(request: Request) -> dict[str, Any]:
        from coverengine.params import Registry, company

        require(request, "admin")
        reg = Registry.load(None)
        params = reg.resolve()
        own = company.values(store.root)
        rows = []
        for key, (least, most) in company.EDITABLE.items():
            spec = reg.specs[key]
            rows.append({
                "key": key, "default": spec.default, "value": own.get(key),
                "comment": spec.comment, "min": least,
                "max": float(params[most]) if isinstance(most, str) else most,
            })  # fmt: skip
        return {"settings": rows}

    @app.put("/api/admin/company-parameters")
    async def save_company_parameters(request: Request) -> dict[str, Any]:
        from coverengine.params import Registry, company

        user = require(request, "admin")
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or not body:
            raise HTTPException(400, "company parameters: a JSON object of key: number or null")
        params = Registry.load(None).resolve()
        for key, value in body.items():
            why = company.check(str(key), value, params) if value is not None else (
                None if key in company.EDITABLE else f"{key} is not a setting the studio may change"
            )  # fmt: skip
            if why:
                raise HTTPException(400, why)
        company.write(store.root, dict(body), user.name)
        auth.log(user, "company parameters", dict(body))
        return company_parameters(request)

    @app.post("/api/models/{model_id}/run")
    def run(model_id: str, req: RunRequest) -> dict[str, Any]:
        d = model_or_404(model_id)
        if not (d / "model.json").is_file():
            raise HTTPException(400, "the model is not imported yet")
        steps = req.steps or STEPS[1:]
        try:
            store.parameters(model_id, trial=req.trial)  # check the values before queueing
            return jobs.submit(JobSpec(model_id, steps, req.trial, force=req.force))
        except (ParamError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/models/{model_id}/plan")
    def plan_view(model_id: str) -> dict[str, Any]:
        d = model_or_404(model_id)
        try:
            return plan(d)
        except FileNotFoundError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.put("/api/models/{model_id}/seams")
    def seams(model_id: str, req: SeamsRequest) -> dict[str, Any]:
        d = model_or_404(model_id)
        if not (d / "hull.glb").is_file():
            raise HTTPException(400, "no cover surface yet")
        if req.automatic:
            save_seams(d, None)
        else:
            if req.skirt_seams is None and req.top_seams is None:
                raise HTTPException(400, "no seams given (or set automatic)")
            save_seams(d, {"skirt_seams": req.skirt_seams, "top_seams": req.top_seams})
        job = jobs.submit(JobSpec(model_id, ["cut", "flatten", "export"], {})) if req.run else None
        return {"saved": not req.automatic, "job": job}

    @app.post("/api/models/{model_id}/kind")
    def set_kind(model_id: str, req: KindRequest) -> dict[str, Any]:
        """The owner confirms what the file is; then the cover is calculated."""
        from coverengine.io.kind import confirm

        d = model_or_404(model_id)
        try:
            doc = confirm(d, req.kind)
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None
        job = jobs.submit(JobSpec(model_id, STEPS[1:], {})) if req.run else None
        return {"kind": doc, "job": job}

    @app.post("/api/models/{model_id}/ai-apply")
    def ai_apply(model_id: str, req: AiApplyRequest) -> dict[str, Any]:
        from coverengine.ai import apply_action

        d = model_or_404(model_id)
        try:
            steps = apply_action(d, req.action, req.value)
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None
        return jobs.submit(JobSpec(model_id, steps, {}))

    @app.post("/api/references")
    async def upload_references(
        request: Request,
        file: UploadFile = File(...),  # noqa: B008
    ) -> dict[str, Any]:
        """One zip of the owner's drawings with their 3D models, paired by name. A zip with a
        product list and no drawings is the Desk's product list (ADR-091)."""
        import time

        if not (file.filename or "").lower().endswith(".zip"):
            raise HTTPException(400, "upload one .zip with pairs like 1.step + 1.pdf")
        batch_id = time.strftime("%Y%m%d-%H%M%S")
        target = store.uploads / f"{batch_id}.zip"
        with target.open("wb") as out:  # streamed: the zip may be large
            while chunk := await file.read(1 << 20):
                out.write(chunk)
        import zipfile

        try:
            batch = unpack(store, target, batch_id)
        except zipfile.BadZipFile:
            raise HTTPException(400, "this is not a readable zip file") from None
        except ZipTooLarge as exc:  # limits.zip_* (ADR-123)
            raise HTTPException(413, str(exc)) from None
        drawings = [u for u in batch.unpaired if u.lower().endswith(".pdf")]
        if not batch.pairs and not drawings and products_sheet.zip_has_sheet(target):
            from coverapi.security import current_user

            user = current_user(request)
            return import_products(file.filename or target.name, target.read_bytes(),
                                   user.name or user.username)  # fmt: skip
        if not batch.pairs and not drawings:
            raise HTTPException(
                400, "no drawings found: a zip of PDFs, or pairs like 1.step + 1.pdf"
            )
        made = register(store, batch)
        for m in made:
            m["job"] = jobs.submit(JobSpec(m["model_id"], list(STEPS), {}, m["source"]))["id"]
        # drawings without a 3D model are kept for the analysis of the owner's covers
        # (scripts/drawings.py, ADR-043); they are not "unpaired" leftovers
        doc = {
            "id": batch_id,
            "file": file.filename,
            "pairs": made,
            "drawings_only": drawings,
            "unpaired": [u for u in batch.unpaired if u not in drawings],
        }
        import json as _json

        (store.batches / f"{batch_id}.json").write_text(_json.dumps(doc, indent=2) + "\n")
        return doc

    @app.get("/api/references")
    def references() -> list[dict[str, Any]]:
        import json as _json

        out = []
        for path in sorted(store.batches.glob("*.json"), reverse=True):
            doc = _json.loads(path.read_text())
            for m in doc["pairs"]:
                try:
                    m["status"] = jobs.get(m["job"])["status"]
                except KeyError:
                    m["status"] = "unknown"
            out.append(doc)
        return out

    @app.get("/api/models/{model_id}/sizes")
    def sizes(model_id: str) -> list[dict[str, Any]]:
        from coverapi.store import key_sizes

        return key_sizes(model_or_404(model_id))

    @app.get("/api/families")
    def families() -> list[str]:
        return list_families()

    @app.get("/api/categories")
    def categories() -> list[dict[str, Any]]:
        from coverengine.category import CATEGORIES

        return [{"group": g, "category": c, "name": f"{g} › {c}", "on_suns_site": on}
                for g, c, on in CATEGORIES]  # fmt: skip

    @app.put("/api/models/{model_id}/info")
    def model_info(model_id: str, req: InfoRequest) -> dict[str, Any]:
        d = model_or_404(model_id)
        changes = {k: v for k, v in req.model_dump().items() if k in req.model_fields_set}
        st = desk.state(d)
        approved = st["status"] in desk.DONE and not desk._changed_since_approval(d, st)
        if changes.get("status") == "production" and not approved:
            raise HTTPException(400, "production needs the Desk's approval of the current cutting "
                                "file: approve the cover on the Desk first")  # fmt: skip
        try:
            with cover_lock(d):  # a read-modify-write of cover.json (coverapi/cover_file.py)
                return set_info(d, changes)
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/models/{model_id}/compare")
    def compare_revisions(model_id: str, a: int, b: int) -> dict[str, Any]:
        d = model_or_404(model_id)
        out = compare_files(
            revision_file(d, a, "pattern.json"), revision_file(d, b, "pattern.json")
        )
        if out is None:
            raise HTTPException(404, "no such revisions")
        return out

    def _outline_gate(d: Path, request: Request, revision: Path | None = None) -> None:
        """finished.json carries every piece's cut outline at scale (cut_mm), the cutting file's
        geometry: viewers never get it, the workshop only where the Desk approved the cut, as
        with cut.svg and the cutting view (ADR-147, ADR-164; security audit 9 Dec 2026)."""
        role = getattr(getattr(request.state, "user", None), "role", None)
        if role == "viewer":
            raise HTTPException(403, "viewers do not see the cutting file")
        if role == desk.WORKSHOP_ROLE:
            from coverengine.params import Registry

            if not desk.dxf_allowed(d, Registry.load(None).resolve(), revision):
                raise HTTPException(
                    403, "the workshop sees the cut pieces once the Desk approved them"
                )

    @app.get("/api/models/{model_id}/revisions/{number}/{name}")
    def revision(model_id: str, number: int, name: str, request: Request) -> FileResponse:
        d = model_or_404(model_id)
        if name not in KEPT:
            raise HTTPException(404, f"no file {name!r}")
        path = revision_file(d, number, name)
        if not path.is_file():
            raise HTTPException(404, f"revision {number} has no {name}")
        if name.endswith(".dxf"):
            desk.gate(d, model_id, request, revision=path.parent)
        elif name in OUTLINES:
            _outline_gate(d, request, path.parent)
        file, kind = _named(model_id, name, number)
        return FileResponse(path, media_type=MEDIA.get(path.suffix, "application/octet-stream"),
                            filename=file, content_disposition_type=kind)  # fmt: skip

    @app.post("/api/batch")
    def batch(req: BatchRequest) -> dict[str, Any]:
        ids = req.model_ids or [m["id"] for m in store.list_models()]
        if req.family:
            ids = [i for i in ids if info(store.model_dir(i))["family"] == req.family]
        ids = [i for i in ids if (store.model_dir(i) / "model.json").is_file()]
        if not ids:
            raise HTTPException(400, "no models match")
        steps = req.steps or STEPS[1:]
        try:
            for i in ids:
                store.parameters(i, trial=req.trial)
            return {"jobs": [jobs.submit(JobSpec(i, steps, req.trial)) for i in ids]}
        except (ParamError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/models/{model_id}/approval")
    def approval_state(model_id: str) -> dict[str, Any]:
        """The retired definitive approval as history (ADR-128); the Desk decides now."""
        from coverapi.approval import legacy

        return {"approval": legacy(model_or_404(model_id))}

    @app.post("/api/models/{model_id}/approve")
    @app.delete("/api/models/{model_id}/approve")
    def retired_approval(model_id: str) -> dict[str, Any]:
        """The separate "definitive drawing" approval is retired (owner, 13 Oct 2026, question
        83: only the Desk; ADR-128)."""
        raise HTTPException(410, f"approve the cover on the Desk: #/work/desk/{model_id}")

    @app.post("/api/models/{model_id}/approval-request")
    def ask_approval(model_id: str, request: Request) -> dict[str, Any]:
        """A built cover to the Desk, ready for approval, and a mail to the Desk's approvers
        with a link to its card (ADR-128), through the outbox, so a mail server that is down for
        a moment delays it instead of losing it (ADR-129, ADR-163)."""
        from coverengine.params import Registry

        from coverapi import mailer
        from coverapi.security import DEFAULT_PUBLIC_URL, PUBLIC_URL_KEY

        user = require(request, "edit")
        d = model_or_404(model_id)
        desk.send(d, user, store.root / "learning", "approval asked from the cover's page")
        params = Registry.load(None).resolve()
        base = str(auth.setting(PUBLIC_URL_KEY, DEFAULT_PUBLIC_URL)).rstrip("/")
        sent: list[str] = []
        queued: list[str] = []
        skipped: list[str] = []
        for u in auth.users():
            if not (u.active and u.email and desk.approver(u, params)):
                continue
            if not mailer.configured(auth):
                skipped.append(u.username)
                continue
            try:
                row = mailer.queue(
                    auth, u.email, f"Please approve the cover {model_id} on the Desk",
                    f"Hello {u.name},\n\n{user.name} asks you to approve {model_id} on the Desk:"
                    f"\n\n{base}/#/work/desk/{model_id}\n", "approval",
                )  # fmt: skip
            except Exception:  # noqa: BLE001 - the outbox itself failed: nothing will follow
                skipped.append(u.username)
                continue
            (sent if mailer.is_sent(auth, row) else queued).append(u.username)
        auth.log(user, "approval asked", {"model": model_id, "mailed": sent, "queued": queued})
        return {"mailed": sent, "queued": queued, "not_mailed": skipped}

    @app.get("/api/models/{model_id}/approved/{name}")
    def approved_file(model_id: str, name: str) -> FileResponse:
        """A PDF stamped by the Desk's approval, while that approval holds (ADR-128)."""
        from coverapi.approval import APPROVED_DIR, STAMPED

        d = model_or_404(model_id)
        if name not in STAMPED or not desk.stamped_ok(d, name):
            raise HTTPException(404, f"no approved {name!r}: approve the cover on the Desk")
        return FileResponse(d / APPROVED_DIR / name, media_type="application/pdf")

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str) -> dict[str, Any]:
        try:
            return jobs.get(job_id)
        except KeyError:
            raise HTTPException(404, f"no job {job_id!r}") from None

    @app.post("/api/jobs/{job_id}/rerun")
    def job_rerun(job_id: str) -> dict[str, Any]:
        """Run again: an interrupted (or failed) job, the same steps and trial (ADR-129)."""
        try:
            return jobs.rerun(job_id)
        except KeyError:
            raise HTTPException(404, f"no job {job_id!r}") from None
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None

    if web_dir is not None and (web_dir / "b2b.html").is_file():
        b2b.install_pages(app, web_dir)  # /shop/b2b/..., before the shop's own pages
    if web_dir is not None and (web_dir / "shop.html").is_file():
        from coverapi.shop import install_pages

        install_pages(app, auth, web_dir)  # /shop/..., robots.txt, sitemap.xml, llms.txt
    if web_dir is not None and (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    from coverengine.params import Registry

    from coverapi import bodylimit

    # last, so outermost: a body over its route's limit is refused before anything parses it
    bodylimit.install(app, Registry.load(None).resolve(), shop_suggest.MAX_PHOTOS)  # ADR-123
    return app


LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")


def login_required_for(host: str) -> bool:
    """COVER_LOGIN=off (every caller is the local admin) is honoured only on a loopback address:
    with any other COVER_HOST the server refuses to start (security review 10 Dec 2026, F6;
    ADR-172). Anything but "off" keeps the login on."""
    if os.environ.get("COVER_LOGIN", "on") != "off":
        return True
    if host.strip().strip("[]").lower() not in LOOPBACK_HOSTS:
        raise SystemExit(
            f"COVER_LOGIN=off is only allowed on a loopback address, not COVER_HOST={host!r}: "
            "everyone who reaches the server would be an admin"
        )
    return False


def default_app() -> FastAPI:
    data = Path(os.environ.get("COVER_DATA_DIR", repo_root() / "data"))
    web = Path(os.environ.get("COVER_WEB_DIR", repo_root() / "apps" / "web" / "dist"))
    # `uvicorn coverapi.main:default_app --factory --host X` binds where uvicorn is told, which
    # the app cannot see: the check reads COVER_HOST (default 127.0.0.1), as cover-web does
    login = login_required_for(os.environ.get("COVER_HOST", "127.0.0.1"))
    return create_app(data, web, login_required=login)


def serve() -> None:
    import uvicorn

    host = os.environ.get("COVER_HOST", "127.0.0.1")
    port = int(os.environ.get("COVER_PORT", "8080"))
    # no access log from the app itself: it wrote every URL, bearer tokens included, to the
    # journal; Caddy keeps the access log, with the tokens redacted (security audit 9 Dec 2026)
    uvicorn.run(default_app(), host=host, port=port, access_log=False)
