"""Prices and costing (ADR-098, docs/plans/prices-costing.md): the admin page's price set,
versioned in app.db, and the costing of every cover.

- The **price set** (`coverengine/costing.py`): materials, labour, the fixed exchange rate,
  and per channel (b2c, b2b) the extra costs and the price list.
- **Draft → preview → publish.** An admin edits a draft (setting `prices_draft`); the preview
  shows which prices move (before / after); publishing stores a new version (table
  `price_sets`, who and when) and writes the audit log. A rollback publishes an earlier version
  again, as a new version, so the history only grows.
- Until the first publish, the price set is the defaults of config/defaults.yaml with the old
  Shop settings prices on top (ADR-062), so nothing changes for the shop until the owner
  publishes. "Indicative" goes when the owner publishes a set with it switched off.
- **Rights:** admins edit and publish; editors see the prices and the costings; viewers nothing.
- **Odoo** (step 2): `coverapi/odoo.py` maps a price set and a costing onto Odoo's records.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from coverapi import cover_commerce

DRAFT_SETTING = "prices_draft"
TABLE = """CREATE TABLE IF NOT EXISTS price_sets (
    version INTEGER PRIMARY KEY AUTOINCREMENT,
    created REAL NOT NULL,
    username TEXT,
    note TEXT,
    data TEXT NOT NULL,
    from_version INTEGER
)"""
KINDS = {"suns-": "catalogue", "drawing-": "drawing", "arr-": "arrangement", "order-": "order"}
CONFIGURATOR = "configurator:"  # a preview row for a configurator product at its default sizes


def ensure_table(auth: Any) -> None:
    with sqlite3.connect(auth.path) as db:
        db.execute(TABLE)


def published(auth: Any) -> dict[str, Any] | None:
    """The newest published version: {version, created, username, note, data}."""
    ensure_table(auth)
    with sqlite3.connect(auth.path) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM price_sets ORDER BY version DESC LIMIT 1").fetchone()
    if row is None:
        return None
    return {**dict(row), "data": json.loads(row["data"])}


# Every check-then-write of the price set (save, fixed price, import, publish, discard, rollback)
# holds this lock, so a revision checked is still the revision written over (ADR-126).
WRITE_LOCK = threading.RLock()


def revision_of(pub: dict[str, Any] | None, d: dict[str, Any] | None) -> str:
    """The revision of exactly these records: the response that shows them carries it."""
    return f"v{pub['version'] if pub else 0}:{d['time'] if d else ''}"


def revision(auth: Any) -> str:
    """Which prices a page saw: the live version and the draft's time ("v3:" when there is no
    draft). It changes with every save, fixed price, import, publish, discard and rollback, so a
    page that sends the one it loaded (`since`) cannot overwrite or publish what came after
    (ADR-126; Codex: a page loaded without a draft, then publish-and-clear elsewhere)."""
    d: dict[str, Any] | None = auth.setting(DRAFT_SETTING, None)
    return revision_of(published(auth), d)


def defaults(auth: Any) -> dict[str, Any]:
    """The price set before anything is published: config/defaults.yaml with the old Shop
    settings prices on top."""
    from coverengine import costing

    from coverapi.shop import shop_params

    return costing.default_price_set(shop_params(auth))


def current(auth: Any) -> dict[str, Any]:
    """The price set the shop, the configurator and the costing use now."""
    pub = published(auth)
    return pub["data"] if pub else defaults(auth)


def model_kind(model_id: str) -> str:
    return next((k for p, k in KINDS.items() if model_id.startswith(p)), "other")


def _name(d: Path) -> str:
    try:
        cover = json.loads((d / "cover.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d.name
    notes = str(cover.get("notes") or "").split("\n")[0]
    name = notes.split(": ")[-1] if d.name.startswith("suns-") else notes.split(":")[0]
    return (name or d.name)[:90]


class Facts:
    """Every calculated cover's facts, kept until its finished.json changes."""

    def __init__(self, models: Path) -> None:
        self.models = models
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._registry: tuple[float, Any] | None = None

    def registry(self) -> Any:
        """The yaml read once, again only when it changes (a price list's import looks up
        a hundred covers at once, ADR-113)."""
        from coverengine.params.registry import Registry, default_config_path

        stamp = default_config_path().stat().st_mtime
        if self._registry is None or self._registry[0] != stamp:
            self._registry = (stamp, Registry.load(None))
        return self._registry[1]

    def get(self, model_id: str) -> dict[str, Any] | None:
        from coverengine import costing
        from coverengine.export import nest
        from coverengine.params.registry import Registry, resolve_model

        d = self.models / model_id
        fin = d / "finished.json"
        if not fin.is_file():
            return None
        nests = nest.cache_dir(self.models)
        stamp = max(
            fin.stat().st_mtime,
            (d / "cover.json").stat().st_mtime if (d / "cover.json").is_file() else 0.0,
            nests.stat().st_mtime if nests.is_dir() else 0.0,  # a nest made since (ADR-166)
        )
        hit = self._cache.get(model_id)
        if hit and hit[0] == stamp:
            return hit[1]
        try:
            params = resolve_model(d, registry=self.registry())
        except Exception:  # noqa: BLE001 - a broken cover.json: the company defaults
            params = Registry.load(None).resolve()
        try:
            facts = costing.model_facts(d, params, nests)
        except (OSError, ValueError, KeyError, TypeError):
            return None
        facts["name"] = _name(d)
        facts["kind"] = model_kind(model_id)
        self._cache[model_id] = (stamp, facts)
        return facts

    def all(self) -> dict[str, dict[str, Any]]:
        if not self.models.is_dir():
            return {}
        out = {}
        for d in sorted(p for p in self.models.iterdir() if p.is_dir()):
            f = self.get(d.name)
            if f is not None:
                out[d.name] = f
        return out


def _summary(c: dict[str, Any]) -> dict[str, float]:
    return {
        "cost": c["cost_eur"],
        "b2c": c["channels"]["b2c"]["shown_eur"],
        "b2b": c["channels"]["b2b"]["shown_eur"],
    }


def compare(
    before: dict[str, Any], after: dict[str, Any], facts: dict[str, dict[str, Any]], params: Any
) -> dict[str, Any]:
    """Which prices move from one price set to another: every calculated cover, the
    configurator's products at their default sizes, and the balloon and frame."""
    from coverengine import costing
    from coverengine import quote as q

    rows: list[dict[str, Any]] = []

    def add(key: str, name: str, kind: str, b: dict[str, float], a: dict[str, float]) -> None:
        moved = any(abs(a[k] - b[k]) >= 0.005 for k in a)  # noqa: PLR2004 - half a cent
        rows.append(
            {
                "key": key,
                "name": name,
                "kind": kind,
                "before": b,
                "after": a,
                "changed": moved,
                "delta_b2c": round(a["b2c"] - b["b2c"], 2),
            }
        )

    for mid, f in facts.items():
        add(
            mid,
            f["name"],
            f["kind"],
            _summary(costing.costing(f, before, mid)),
            _summary(costing.costing(f, after, mid)),
        )
    for product, spec in q.PRODUCTS.items():
        b = q.proposal(product, {}, params, before)["price"]["costing"]
        a = q.proposal(product, {}, params, after)["price"]["costing"]
        add(
            CONFIGURATOR + product,
            f"Configurator: {spec['label']} (default sizes)",
            "configurator",
            _summary(b),
            _summary(a),
        )
    for code in costing.ACCESSORIES:

        def acc(ps: dict[str, Any], code: str = code) -> dict[str, float]:
            comp = next((c for c in ps["components"] if c["code"] == code), None)
            cost = costing.to_eur(float(comp["price"]), comp["currency"], ps) if comp else 0.0
            return {
                "cost": round(cost, 2),
                **{
                    ch: costing.accessory_price(ps, code, ch)["shown_eur"]
                    for ch in costing.CHANNELS
                },
            }

        add(code, code.capitalize(), "accessory", acc(before), acc(after))
    changed = [r for r in rows if r["changed"]]
    changed.sort(key=lambda r: -abs(r["delta_b2c"]))
    return {"rows": changed, "changed": len(changed), "total": len(rows)}


def example(facts: dict[str, dict[str, Any]]) -> str | None:
    """A representative cover for the page's live examples: the middle one (by metres of
    fabric) of the catalogue's 2-seaters, else of the catalogue, else of all covers."""
    seater = [
        k
        for k, f in facts.items()
        if f["kind"] == "catalogue" and re.search(r"2[ -]seater", f["name"], re.IGNORECASE)
    ]
    catalogue = [k for k, f in facts.items() if f["kind"] == "catalogue"]
    pool = seater or catalogue or list(facts)
    if not pool:
        return None
    pool.sort(key=lambda k: (float(facts[k].get("fabric_m") or 0), k))
    return pool[len(pool) // 2]


def costing_csv(c: dict[str, Any], title: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Costing", title])
    ex = c["exchange"]
    w.writerow(["Exchange rate", f"{ex['idr_per_eur']:g} IDR per EUR", ex.get("date", "")])
    w.writerow(["Indicative", "yes" if c["indicative"] else "no"])
    w.writerow([])
    w.writerow(
        [
            "Section",
            "Code",
            "Item",
            "Quantity",
            "Unit",
            "Unit price",
            "Currency",
            "EUR",
            "IDR",
            "Note",
        ]
    )
    for x in c["lines"]:
        w.writerow(
            [
                x["section"],
                x["code"],
                x["name"],
                x["qty"],
                x["unit"],
                x["unit_price"],
                x["currency"],
                f"{x['eur']:.2f}",
                x["idr"],
                x["note"],
            ]
        )
    w.writerow(["cost price", "", "", "", "", "", "", f"{c['cost_eur']:.2f}", c["cost_idr"], ""])
    for name, ch in c["channels"].items():
        w.writerow([])
        w.writerow([f"{name}: {ch['name']}"])
        for e in ch["extras"]:
            w.writerow(["extra", e["code"], e["name"], "", "", "", "", f"{e['eur']:.2f}", e["idr"]])
        w.writerow(["landed cost", "", "", "", "", "", "", f"{ch['landed_eur']:.2f}"])
        w.writerow(["price ex VAT", "", "", "", "", "", "", f"{ch['net_eur']:.2f}"])
        w.writerow(["VAT", "", f"{ch['vat_pct']:g} %", "", "", "", "", f"{ch['vat_eur']:.2f}"])
        w.writerow(["price incl. VAT", "", "", "", "", "", "", f"{ch['gross_eur']:.2f}"])
        w.writerow(
            ["margin", "", f"{ch['margin_pct']:g} %", "", "", "", "", f"{ch['margin_eur']:.2f}"]
        )
        for code, a in ch["accessories"].items():
            w.writerow(
                [
                    "sold separately",
                    code,
                    f"{a['count']} x",
                    "",
                    "",
                    "",
                    "",
                    f"{a['shown_eur']:.2f}",
                ]
            )
    return buf.getvalue()


def costing_pdf(c: dict[str, Any], title: str) -> bytes:
    """The costing as a printable A4 page (pymupdf, as the drawings use)."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)  # A4 in points
    y = 50.0
    left = 40.0

    def text(s: str, x: float, size: float = 8.5, bold: bool = False) -> None:
        page.insert_text((x, y), s, fontsize=size, fontname="hebo" if bold else "helv")

    def row(cells: list[tuple[float, str]], bold: bool = False) -> None:
        nonlocal y
        nonlocal page
        if y > 800:  # noqa: PLR2004 - near the foot of the page
            page = doc.new_page(width=595, height=842)
            y = 50.0
        for x, s in cells:
            text(s, x, bold=bold)
        y += 12

    text(f"Costing: {title}", left, 14, True)
    y += 18
    ex = c["exchange"]
    row(
        [
            (
                left,
                f"Exchange rate {ex['idr_per_eur']:,.0f} IDR = 1 EUR ({ex.get('date', '')})"
                + ("   ·   INDICATIVE: placeholder prices" if c["indicative"] else ""),
            )
        ]
    )
    y += 6
    cols = (left, 95, 300, 360, 430, 500)
    row(
        list(zip(cols, ["Section", "Item", "Quantity", "Unit price", "EUR", "IDR"], strict=True)),
        bold=True,
    )
    for x in c["lines"]:
        row(
            list(
                zip(
                    cols,
                    [
                        x["section"],
                        x["name"][:42],
                        f"{x['qty']:g} {x['unit']}",
                        f"{x['unit_price']:,.2f} {x['currency']}",
                        f"{x['eur']:,.2f}",
                        f"{x['idr']:,}",
                    ],
                    strict=True,
                )
            )
        )
    row(
        list(
            zip(
                cols,
                ["", "Cost price", "", "", f"{c['cost_eur']:,.2f}", f"{c['cost_idr']:,}"],
                strict=True,
            )
        ),
        bold=True,
    )
    for ch in c["channels"].values():
        y += 8
        row([(left, ch["name"])], bold=True)
        for e in ch["extras"]:
            row([(95, e["name"]), (430, f"{e['eur']:,.2f}"), (500, f"{e['idr']:,}")])
        row([(95, "Landed cost"), (430, f"{ch['landed_eur']:,.2f}")], bold=True)
        how = f"{ch['method']} {ch['pct']:g} % on the {ch['base']} cost"
        row([(95, f"Price ex VAT ({how})"), (430, f"{ch['net_eur']:,.2f}")])
        row([(95, f"VAT {ch['vat_pct']:g} %"), (430, f"{ch['vat_eur']:,.2f}")])
        row([(95, "Price incl. VAT"), (430, f"{ch['gross_eur']:,.2f}")], bold=True)
        row(
            [
                (95, f"Margin ({ch['margin_pct']:g} % of the price ex VAT)"),
                (430, f"{ch['margin_eur']:,.2f}"),
            ]
        )
    out: bytes = doc.tobytes()
    return out


def install(app: FastAPI, auth: Any, store: Any) -> None:
    from coverengine import costing
    from coverengine import quote as q
    from coverengine.errors import CoverError
    from coverengine.params.registry import Registry

    from coverapi.security import require
    from coverapi.shop import shop_params

    ensure_table(auth)
    facts = Facts(store.models)

    def draft() -> dict[str, Any] | None:
        d: dict[str, Any] | None = auth.setting(DRAFT_SETTING, None)
        return d

    def which(name: str | None) -> dict[str, Any]:
        """The price set asked for: draft (when there is one) or the current one."""
        if name == "draft":
            d = draft()
            if d:
                return dict(d["data"])
        return current(auth)

    def checked(ps: Any) -> dict[str, Any]:
        if not isinstance(ps, dict):
            raise HTTPException(400, "the price set must be an object")
        ps = costing.normalised(ps)
        errs = costing.validate(ps)
        if errs:
            raise HTTPException(400, "; ".join(errs))
        return ps

    reg = Registry.load(None)
    documented = costing.default_price_set(reg.resolve())
    unconfirmed = {k for k, spec in reg.specs.items() if spec.to_confirm}

    def marks(ps: dict[str, Any]) -> dict[str, Any]:
        """Which values are still the documented placeholders ("to confirm" in the yaml)."""
        ids = [
            f
            for f, key in costing.FIELD_KEYS.items()
            if key in unconfirmed and costing.field_value(ps, f) is not None
        ]
        return {
            "placeholders": costing.placeholders(ps, documented, unconfirmed),
            "placeholder_total": len(ids),
        }

    @app.get("/api/prices")
    def get_prices(request: Request) -> dict[str, Any]:
        user = require(request, "edit")
        pub = published(auth)
        d = draft()
        return {
            "published": pub,
            "current": pub["data"] if pub else defaults(auth),
            "using_defaults": pub is None,
            "draft": d,
            "draft_errors": costing.validate(d["data"]) if d else [],
            "revision": revision_of(pub, d),  # of the records in this answer
            "defaults": defaults(auth),
            "can_edit": user.may("admin"),
            **marks(d["data"] if d else (pub["data"] if pub else defaults(auth))),
            "choices": {
                "per": list(costing.PER),
                "per_label": costing.PER_LABEL,
                "currencies": list(costing.CURRENCIES),
                "roundings": list(costing.ROUNDINGS),
                "methods": list(costing.METHODS),
                "bases": list(costing.BASES),
                "duty_modes": list(costing.DUTY_MODES),
            },
        }

    def stale(body: Any, now: dict[str, Any] | None = None) -> None:
        """A save from a page that loaded older prices would overwrite what was written since
        (a fixed price set on a cover's page, an import, a publish): refused when the page says
        which prices it loaded (`since`: the `revision` it was given) and they are not the
        current ones. Without `since` (older clients) as before."""
        if isinstance(body, dict) and "since" in body:
            if body["since"] != revision(auth):
                raise HTTPException(
                    409, "the prices changed since this page loaded them; load them again first"
                )

    @app.put("/api/prices/draft")
    async def put_draft(request: Request) -> dict[str, Any]:
        admin = require(request, "admin")
        try:
            body = await request.json()
        except ValueError:  # not JSON: a 400 like its siblings, never a 500 (review L1)
            body = None
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict):
            raise HTTPException(400, "send {data: the price set}")
        data = costing.normalised(data)
        with WRITE_LOCK:
            before = draft()
            stale(body, before)
            d = {"data": data, "by": admin.username, "time": time.time()}
            if before and before.get("note"):  # an import's note stays with the draft (ADR-113)
                d["note"] = before["note"]
            auth.set_setting(DRAFT_SETTING, d)
            rev = revision(auth)
        return {"draft": d, "errors": costing.validate(data), "revision": rev}

    @app.put("/api/prices/draft/fixed")
    async def put_fixed(request: Request) -> dict[str, Any]:
        """One product's fixed price in one channel, in the draft (ADR-126): what a cover's
        Price & shop tab writes. The same row of the same draft the whole-set editor writes
        (`channels.<channel>.fixed.<model>`, in the channel's own unit: B2C incl. VAT, B2B ex
        VAT); `price: null` removes it (the calculated price applies again). The draft starts
        from the live set when there is none; nothing is published."""
        admin = require(request, "admin")
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise HTTPException(400, "send {model, channel, price}")
        key = str(body.get("model") or "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,159}", key):
            raise HTTPException(400, "model: a cover's id (or balloon, frame)")
        channel = str(body.get("channel") or "")
        price = body.get("price")
        if price is not None:
            if isinstance(price, bool) or not isinstance(price, (int, float)):
                raise HTTPException(400, "price: a number, or null to remove the fixed price")
            if not (0 < float(price) < 1_000_000):  # noqa: PLR2004 - a sane price in euros
                raise HTTPException(400, "price: more than 0 (null removes the fixed price)")
        with WRITE_LOCK:
            before = draft()
            stale(body, before)
            base = json.loads(json.dumps(before["data"] if before else current(auth)))
            if channel not in base.get("channels", {}):
                raise HTTPException(400, f"channel: one of {', '.join(base.get('channels', {}))}")
            fixed = base["channels"][channel].setdefault("fixed", {})
            if price is None:
                fixed.pop(key, None)
            else:
                fixed[key] = float(price)
            data = costing.normalised(base)
            d = {"data": data, "by": admin.username, "time": time.time()}
            if before and before.get("note"):  # an import's note stays with the draft (ADR-113)
                d["note"] = before["note"]
            auth.set_setting(DRAFT_SETTING, d)
            rev = revision(auth)
        return {"draft": d, "errors": costing.validate(data), "revision": rev}

    @app.put("/api/prices/draft/fabric")
    async def put_fabric(request: Request) -> dict[str, Any]:
        """One cover's fabric, in the draft (ADR-159): the choice on its Price & shop tab
        (`cover_fabrics.<model>` = a fabric's code); `fabric: null` takes the first fabric again.
        Like a fixed price: the draft starts from the live set, nothing is published."""
        admin = require(request, "admin")
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise HTTPException(400, "send {model, fabric}")
        key = str(body.get("model") or "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,159}", key):
            raise HTTPException(400, "model: a cover's id")
        code = body.get("fabric")
        with WRITE_LOCK:
            before = draft()
            stale(body, before)
            base = json.loads(json.dumps(before["data"] if before else current(auth)))
            codes = [f.get("code") for f in base.get("fabrics") or []]
            chosen = base.setdefault("cover_fabrics", {})
            if code is None:
                chosen.pop(key, None)
            elif code in codes:
                chosen[key] = code
            else:
                raise HTTPException(400, f"fabric: one of {', '.join(map(str, codes))}")
            data = costing.normalised(base)
            d = {"data": data, "by": admin.username, "time": time.time()}
            if before and before.get("note"):
                d["note"] = before["note"]
            auth.set_setting(DRAFT_SETTING, d)
            rev = revision(auth)
        return {"draft": d, "errors": costing.validate(data), "revision": rev}

    @app.delete("/api/prices/draft")
    def discard_draft(request: Request) -> dict[str, Any]:
        require(request, "admin")
        since = request.query_params.get("since")
        with WRITE_LOCK:  # a page that saw other prices does not throw newer edits away
            if since is not None:
                stale({"since": since}, None)
            auth.set_setting(DRAFT_SETTING, None)
        return {"draft": None}

    @app.post("/api/prices/preview")
    async def preview(request: Request) -> dict[str, Any]:
        require(request, "edit")
        body = {}
        try:
            body = await request.json()
        except ValueError:
            body = {}
        data = (body or {}).get("data") if isinstance(body, dict) else None
        if data is None:
            d = draft()
            if not d:
                raise HTTPException(400, "no draft to preview")
            data = d["data"]
        after = costing.normalised(data)
        errs = costing.validate(after)
        if errs:
            return {"errors": errs, "rows": [], "changed": 0, "total": 0}
        out = compare(current(auth), after, facts.all(), shop_params(auth))
        return {"errors": [], **out}

    @app.post("/api/prices/publish")
    async def publish(request: Request) -> dict[str, Any]:
        admin = require(request, "admin")
        body: dict[str, Any] = {}
        try:
            body = await request.json() or {}
        except ValueError:
            body = {}
        with WRITE_LOCK:
            d = draft()
            if not d:
                raise HTTPException(400, "no draft to publish")
            stale(body, d)  # publish what the page showed, not a draft changed since (ADR-126)
            data = checked(d["data"])
            before = current(auth)
            moved = compare(before, data, facts.all(), shop_params(auth))["changed"]
            note = str(body.get("note") or d.get("note") or "")[:500]
            with sqlite3.connect(auth.path) as db:
                cur = db.execute(
                    "INSERT INTO price_sets (created, username, note, data) VALUES (?, ?, ?, ?)",
                    (time.time(), admin.username, note, json.dumps(data)),
                )
                version = cur.lastrowid
            auth.set_setting(DRAFT_SETTING, None)
        auth.log(
            admin,
            "prices published",
            {
                "version": version,
                "note": note,
                "prices_changed": moved,
                "indicative": bool(data.get("indicative")),
            },
        )
        return {"version": version, "prices_changed": moved}

    @app.get("/api/prices/versions")
    def versions(request: Request) -> dict[str, Any]:
        require(request, "edit")
        ensure_table(auth)
        with sqlite3.connect(auth.path) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("SELECT * FROM price_sets ORDER BY version DESC").fetchall()
        return {"versions": [{**dict(r), "data": json.loads(r["data"])} for r in rows]}

    @app.post("/api/prices/rollback/{version}")
    def rollback(version: int, request: Request) -> dict[str, Any]:
        admin = require(request, "admin")
        with WRITE_LOCK, sqlite3.connect(auth.path) as db:
            row = db.execute("SELECT data FROM price_sets WHERE version=?", (version,)).fetchone()
            if row is None:
                raise HTTPException(404, "no such version")
            cur = db.execute(
                "INSERT INTO price_sets (created, username, note, data, from_version) "
                "VALUES (?, ?, ?, ?, ?)",
                (time.time(), admin.username, f"rolled back to version {version}", row[0], version),
            )
            new = cur.lastrowid
        auth.log(admin, "prices rolled back", {"to": version, "version": new})
        return {"version": new, "from_version": version}

    install_import(app, auth, store, facts, draft)
    cover_commerce.install(app, auth, store, facts, draft)  # a cover's Price & shop (ADR-126)

    @app.get("/api/prices/list")
    def price_list(request: Request) -> dict[str, Any]:
        """Every calculated cover's cost, B2C and B2B price, margin and where each price comes
        from (fixed or calculated), under the live set or the draft (`?set=draft`): the optional
        price columns of Covers → All covers (ADR-126). The same costing as everywhere."""
        require(request, "edit")
        name = request.query_params.get("set")
        ps = which(name)
        rows = {}
        for mid, f in facts.all().items():
            try:
                c = costing.costing(f, ps, mid)
            except (KeyError, TypeError, ValueError, ZeroDivisionError):
                continue
            rows[mid] = {
                "cost": c["cost_eur"],
                **{
                    k: {
                        "shown": ch["shown_eur"],
                        "margin_eur": ch["margin_eur"],
                        "margin_pct": ch["margin_pct"],
                        "fixed": bool(ch["fixed"]),
                    }
                    for k, ch in c["channels"].items()
                },
            }
        # each channel's unit in this set: the page names its columns after them (Codex)
        units = {k: {"name": ch.get("name", k), "show_vat": bool(ch.get("show_vat"))}
                 for k, ch in ps["channels"].items()}  # fmt: skip
        return {
            "set": "draft" if name == "draft" and draft() else "current",
            "rows": rows,
            "units": units,
        }

    @app.get("/api/prices/products")
    def products(request: Request) -> dict[str, Any]:
        require(request, "edit")
        every = facts.all()
        rows = [{"id": k, "name": f["name"], "kind": f["kind"]} for k, f in every.items()]
        return {
            "models": rows,
            "example": example(every),
            "configurator": [
                {
                    "product": k,
                    "label": v["label"],
                    "fields": [
                        {"key": f, "default": d, "min": lo, "max": hi}
                        for f, (d, lo, hi) in v["fields"].items()
                    ],
                }
                for k, v in q.PRODUCTS.items()
            ],
        }

    def cost_of(
        ps: dict[str, Any],
        model: str | None,
        product: str = "",
        sizes: Any = None,
        colour: str | None = None,
        vents: bool = True,
    ) -> tuple[dict[str, Any], str]:
        """The costing of a calculated cover (`model`) or of a configurator product with its
        sizes, under the price set `ps`."""
        if model:
            f = facts.get(model)
            if f is None:
                raise HTTPException(404, "no calculated cover (finished.json) for this model")
            c = costing.costing(f, ps, model, colour=colour)
            return {**c, "model": model, "name": f["name"], "kind": f["kind"]}, model
        given = {**(sizes if isinstance(sizes, dict) else {}), "colour": colour, "vents": vents}
        try:
            full = q.proposal(product, given, shop_params(auth), ps)
        except CoverError as exc:
            raise HTTPException(400, str(exc)) from None
        c = full["price"]["costing"]
        label = q.PRODUCTS[product]["label"]
        return {
            **c,
            "product": product,
            "name": f"Configurator: {label}",
            "kind": "configurator",
            "sizes_cm": full["sizes_cm"],
        }, f"configurator-{product}"

    def costing_for(request: Request) -> tuple[dict[str, Any], str]:
        """?model=<id> or ?product=<p>&sizes=<json>&colour=..; &set=draft|current."""
        qp = request.query_params
        ps = which(qp.get("set"))
        try:
            sizes = json.loads(qp.get("sizes") or "{}")
        except ValueError:
            raise HTTPException(400, "sizes: JSON") from None
        return cost_of(
            ps,
            qp.get("model"),
            qp.get("product") or "",
            sizes,
            qp.get("colour") or None,
            qp.get("vents", "true") != "false",
        )

    @app.post("/api/prices/check")
    async def check(request: Request) -> dict[str, Any]:
        """The page's numbers as they are typed, before anything is saved: what is wrong, which
        values are still placeholders, and (with `model`, or `product` and `sizes`) the costing
        of that one cover under these numbers, for the live examples beside the settings."""
        require(request, "edit")
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
            raise HTTPException(400, "send {data: the price set, model: a cover to cost}")
        ps = costing.normalised(body["data"])
        errs = costing.validate(ps)
        out: dict[str, Any] = {"errors": errs, **marks(ps), "costing": None}
        if errs or not (body.get("model") or body.get("product")):
            return out
        try:
            out["costing"] = cost_of(
                ps,
                str(body.get("model") or "") or None,
                str(body.get("product") or ""),
                body.get("sizes"),
            )[0]
        except HTTPException as exc:
            out["costing_error"] = exc.detail
        except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
            out["costing_error"] = f"cannot cost with these numbers: {exc}"
        return out

    @app.get("/api/prices/set/{model_id}")
    def set_price(model_id: str, request: Request) -> dict[str, Any]:
        """A zip set's price (ADR-169): its members' own costings plus the double zippers
        between them, under the live price set (or ?set=draft). Members not calculated yet are
        named; their price is missing from the total. Editors and admins, as every price."""
        from coverengine import arrange as ar
        from coverengine import connect

        require(request, "edit")
        try:
            d = Path(store.model_dir(model_id))
            doc = ar.read(d)
        except (KeyError, CoverError):
            raise HTTPException(404, f"no arrangement {model_id!r}") from None
        if ar.kind_of(doc) != "zip":
            raise HTTPException(400, "not a zip set: its price is its own cover's")
        ps = which(request.query_params.get("set"))
        members, missing = [], []
        for m in doc.get("members") or []:
            f = facts.get(str(m["model_id"]))
            if f is None:
                missing.append(m["model_id"])
                continue
            c = costing.costing(f, ps, m["model_id"])
            members.append({**c, "model": m["model_id"], "name": f["name"]})
        p = reg.resolve()
        out = costing.set_costing(members, list(doc.get("connectors") or []), ps,
                                  costing.connect_rows(p))  # fmt: skip
        return {**out, "model": model_id, "name": doc.get("name"), "missing": missing,
                "parts": connect.parts(list(doc.get("connectors") or []))}  # fmt: skip

    @app.get("/api/prices/costing")
    def get_costing(request: Request) -> dict[str, Any]:
        require(request, "edit")
        return costing_for(request)[0]

    @app.get("/api/prices/costing.csv")
    def get_costing_csv(request: Request) -> Response:
        require(request, "edit")
        c, slug = costing_for(request)
        return Response(
            costing_csv(c, c["name"]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="costing-{slug}.csv"'},
        )

    @app.get("/api/prices/costing.pdf")
    def get_costing_pdf(request: Request) -> Response:
        require(request, "edit")
        c, slug = costing_for(request)
        return Response(
            costing_pdf(c, c["name"]),
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="costing-{slug}.pdf"'},
        )

    @app.get("/api/prices/odoo")
    def odoo_preview(request: Request) -> dict[str, Any]:
        """What step 2 would send to Odoo for this price set (and one cover): no connection."""
        from coverapi import odoo

        require(request, "admin")
        ps = which(request.query_params.get("set"))
        model = request.query_params.get("model")
        f = facts.get(model) if model else None
        return odoo.records(ps, {model: f} if model and f else {})


def import_draft(
    auth: Any,
    report: dict[str, Any],
    chosen: dict[str, dict[str, Any]],
    filename: str,
    by: str,
) -> dict[str, Any]:
    """Write an imported price list's fixed prices into the draft (never published), with the
    note "Imported from <file> (N prices)" that the publish takes as its history note."""
    from coverengine import costing

    from coverapi import prices_import as pim

    with WRITE_LOCK:
        d: dict[str, Any] | None = auth.setting(DRAFT_SETTING, None)
        base = dict(d["data"]) if d else current(auth)
        data = costing.normalised(pim.into_draft(base, report["channel"], chosen))
        note = pim.note_for(filename, len(chosen), report["channel"])
        if d and d.get("note"):
            note = f"{d['note']}; {note}"
        new = {"data": data, "by": by, "time": time.time(), "note": note[:500]}
        auth.set_setting(DRAFT_SETTING, new)
    auth.log(by, "prices imported to draft", {"file": filename, "channel": report["channel"],
                                              "prices": len(chosen)})  # fmt: skip
    return {"draft": new, "errors": costing.validate(data), "count": len(chosen), "note": note}


def install_import(app: FastAPI, auth: Any, store: Any, facts: Facts, draft: Any) -> None:
    """Admin → Prices & costing → Import prices (Excel), ADR-113: upload and look
    (`POST /api/prices/import`), then put the chosen prices in the draft
    (`POST /api/prices/import/apply`). Admins only; nothing is published."""
    from coverengine.params.registry import Registry

    from coverapi import prices_import as pim
    from coverapi.security import require

    folder = store.root / "prices" / "imports"

    def limits() -> tuple[int, int]:
        p = Registry.load(None).resolve()
        return int(p["products.max_files"]), int(p["products.max_bytes"])  # type: ignore[arg-type]

    def report_for(upload: str, opts: dict[str, Any]) -> dict[str, Any]:
        path = pim.kept(folder, upload)
        max_files, max_bytes = limits()
        d = draft()
        tables = pim.read(pim.original_name(upload), path.read_bytes(), max_files, max_bytes)
        incl = opts.get("incl_vat")
        cols = opts.get("id_columns")
        rep = pim.analyse(
            tables,
            pim.Matcher(Path(store.models), store.root),
            current(auth),
            str(opts.get("channel") or "b2c"),
            None if incl in (None, "", "auto") else incl in (True, "true", "1", "incl"),
            str(opts.get("price_column") or "") or None,
            [str(c) for c in cols] if isinstance(cols, list) else None,
            facts.get,
        )
        in_draft = (d["data"]["channels"].get(rep["channel"]) or {}).get("fixed") or {} if d else {}
        for row in rep["rows"]:
            for tg in row["targets"]:
                if tg["id"] in in_draft:
                    tg["in_draft"] = in_draft[tg["id"]]
        return {**rep, "upload": upload, "file": pim.original_name(upload)}

    def plain(fn: Any) -> Any:
        try:
            return fn()
        except (pim.ImportError_, ValueError) as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/prices/import")
    async def import_look(
        request: Request,
        file: UploadFile | None = File(None),  # noqa: B008
        upload: str = Form(""),  # noqa: B008
        channel: str = Form("b2c"),  # noqa: B008
        incl_vat: str = Form("auto"),  # noqa: B008
        price_column: str = Form(""),  # noqa: B008
        id_columns: str = Form(""),  # noqa: B008
    ) -> dict[str, Any]:
        """A price list read and matched to our covers; nothing changes yet. With `file` a new
        upload (kept in prices/imports/); with `upload` the kept one read again with other
        choices (columns, one per line; incl./ex VAT; channel)."""
        require(request, "admin")
        if file is not None:
            _, max_bytes = limits()
            data = await file.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise HTTPException(400, f"the file is larger than {max_bytes // 1_000_000} MB")
            name = Path(file.filename or "prices.xlsx").name
            if name.lower().endswith(".xls"):
                raise HTTPException(400, f"{name}: an old .xls file; please save it as .xlsx")
            if not name.lower().endswith((".xlsx", ".xlsm", ".csv", ".zip")):
                raise HTTPException(400, f"{name}: upload an .xlsx, a .csv or a .zip")
            upload = pim.keep(folder, name, data)
        cols = [c.strip() for c in id_columns.splitlines() if c.strip()] or None
        opts = {"channel": channel, "incl_vat": incl_vat, "price_column": price_column,
                "id_columns": cols}  # fmt: skip
        rep: dict[str, Any] = plain(lambda: report_for(upload, opts))
        return {**rep, "options": opts}

    @app.post("/api/prices/import/apply")
    async def import_apply(request: Request) -> dict[str, Any]:
        """The chosen prices into the draft: {upload, channel, incl_vat, price_column,
        id_columns, exclude: [cover ids], picks: [{index, id}]}. The list is matched again on
        the server; the page only says which covers to leave out and which it chose by hand."""
        admin = require(request, "admin")
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise HTTPException(400, "send {upload, exclude, picks}")
        rep: dict[str, Any] = plain(lambda: report_for(str(body.get("upload") or ""), body))
        exclude = [str(x) for x in body.get("exclude") or []]
        picks = body.get("picks") or []
        if not isinstance(picks, list) or not all(isinstance(p, dict) for p in picks):
            raise HTTPException(400, "picks: a list of {index, id}")
        known = {c["id"] for c in rep["covers"]}
        chosen: dict[str, Any] = plain(lambda: pim.choose(rep, exclude, picks, known))
        if not chosen:
            raise HTTPException(400, "no prices chosen; nothing was put in the draft")
        out = import_draft(auth, rep, chosen, rep["file"], admin.username)
        return {**out, "prices": chosen}
