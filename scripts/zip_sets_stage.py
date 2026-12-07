"""Zip sets in staging (ADR-169): a cover rebuilt with open sides, compared with the live one,
and zip sets of two and three of it, priced and drawn from above.

    uv run python scripts/zip_sets_stage.py OUT [--source ~/cover-data/models] \
        [--model drawing-s46] [--sides skirt-left,skirt-front-2] [--group aspen[,kota]]

Writes only under OUT (never the live covers; `guard_staging_output`):

- OUT/models/<model>: the live cover copied, `features.connect_sides` in its cover.json,
  exported again (`cover export --force`; the open sides change only the finish);
- OUT/models/arr-<model>-x2, -x2-mirror, -x3: zip sets (arrangement.json, kind zip), the second
  and third member snapped open side to open side (`arrange.zip_snap`);
- OUT/<set>.png: each set seen from above, its open sides and connections;
- OUT/report.json and report.txt: pieces, sizes and areas before and after, the roll, the
  costing (the yaml's price set), each set's connections, double zippers and price.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
from coverengine import arrange as ar
from coverengine import connect, costing
from coverengine.cli import main as cover
from coverengine.export import nest
from coverengine.params.registry import Registry, resolve_model
from coverengine.staging import guard_staging_output

SKIP = ("revisions", "desk-cache", "drape*", "unfold", "approved", "desk", "desk.json",
        "check.json", "order_number.txt")  # fmt: skip
CM = 10.0  # mm in a cm


def stage(src: Path, out: Path, sides: str, group: str) -> Path:
    """The live cover copied into OUT/models and its open sides set in cover.json."""
    models = out / "models"
    dst = models / src.name
    guard_staging_output(out, src)
    guard_staging_output(dst, src)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*SKIP))
    cj = dst / "cover.json"
    doc = json.loads(cj.read_text(encoding="utf-8")) if cj.is_file() else {"format_version": 1}
    feats = doc.setdefault("parameters", {}).setdefault("features", {})
    feats["connect_sides"] = sides
    if group:  # comma separated: the cover's zip-set groups (cover.json's zip_groups)
        doc[connect.GROUPS_KEY] = connect.normalize_groups(group.split(","))
        feats.pop("connect_group", None)
    cj.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return dst


def summary(model_dir: Path, fin_path: Path, cache: Path) -> dict[str, Any]:
    """Pieces, roll and costing of a cover's finished.json (read only for the live one)."""
    params = resolve_model(model_dir)
    fin = json.loads(fin_path.read_text(encoding="utf-8"))
    tmp = cache.parent / "facts" / fin_path.parent.name
    tmp.mkdir(parents=True, exist_ok=True)
    for name in ("finished.json", "hull.json"):
        if (fin_path.parent / name).is_file():
            shutil.copy2(fin_path.parent / name, tmp / name)
    nest.make(tmp, params, cache)
    facts = costing.model_facts(tmp, params, cache)
    c = costing.costing(facts, costing.default_price_set(params), model_dir.name)
    return {
        "pieces": [
            {
                "name": p["name"],
                "quantity": p["quantity"],
                "size_mm": p["size_mm"],
                "area_m2": p["area_m2"],
                "edges": [(e["kind"], e.get("mate"), e["allowance_mm"]) for e in p["edges"]],
            }
            for p in fin["pieces"]
        ],  # fmt: skip
        "area_m2": round(sum(p["area_m2"] * p["quantity"] for p in fin["pieces"]), 3),
        "roll_mm": fin["sheet"]["roll_length_mm"],
        "nest_m": facts.get("fabric_m_nest"),
        "openings": fin.get("openings") or [],
        "warnings": fin.get("warnings") or [],
        "facts": {k: v for k, v in facts.items() if k != "connect_rows"},
        "cost_eur": c["cost_eur"],
        "labour_minutes": c["labour_minutes"],
        "b2c_eur": c["channels"]["b2c"]["shown_eur"],
        "b2b_eur": c["channels"]["b2b"]["shown_eur"],
        "lines": [(x["code"], x["qty"], x["unit"], x["eur"]) for x in c["lines"]],
        "costing": c,
    }


def near(models: Path, members: list[ar.Member], to: int, piece: str, new: ar.Member,
         mine: str) -> ar.Member:  # fmt: skip
    """`new` moved so its open side `mine` lies next to member `to`'s `piece` (then snapped)."""
    placed = ar.placed_openings(models, [*members, new])
    target = next(p for p in placed if p.member == to and p.piece == piece)
    own = next(p for p in placed if p.member == len(members) and p.piece == mine)
    d = (target.a + target.b) / 2 - (own.a + own.b) / 2
    return ar.Member(new.model_id, new.x_mm + float(d[0]), new.y_mm + float(d[1]),
                     new.rot_deg, new.mirror)  # fmt: skip


def footprint(models: Path, model_id: str) -> Any:
    """The cover seen from above, in the model's frame (its pieces' triangles)."""
    import shapely

    data = np.load(models / model_id / "panels.npz")
    tri = data["vertices"][data["faces"]][:, :, :2]
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    big = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) > 1.0
    return shapely.union_all([shapely.Polygon(t) for t in tri[big]]).buffer(1.0).buffer(-1.0)


def picture(models: Path, doc: dict[str, Any], path: Path) -> None:
    """The set from above: each member's cover, its open sides (free: grey dashes) and the
    connections (green: one double zipper, its length; red: refused)."""
    import shapely
    from matplotlib.figure import Figure

    fig = Figure(figsize=(8, 6))
    ax = fig.add_subplot(1, 1, 1)
    members = [ar.Member.of(m) for m in doc["members"]]
    for k, m in enumerate(members):
        mesh = ar.furniture(models, m.model_id)
        xf = ar._placing(mesh, m)
        centre = ar._model_centre(models, m.model_id)
        shape = footprint(models, m.model_id)
        for g in getattr(shape, "geoms", [shape]):
            pts = xf(np.asarray(g.exterior.coords) - centre)
            ax.fill(pts[:, 0], pts[:, 1], color="#cfe0f7", ec="#1f5fbf", lw=1.0)
        c = xf(np.asarray(shapely.centroid(shape).coords[0]) - centre)
        ax.text(c[0], c[1], f"{k + 1}{' (mirrored)' if m.mirror else ''}", ha="center")
    for s in doc.get("open_sides") or []:
        if not s["connected"]:
            a, b = np.asarray(s["a"]), np.asarray(s["b"])
            ax.plot([a[0], b[0]], [a[1], b[1]], "--", color="#7d828c", lw=2)
    for cn in doc.get("connections") or []:
        a = np.array([cn["a"]["x_mm"], cn["a"]["y_mm"]])
        b = np.array([cn["b"]["x_mm"], cn["b"]["y_mm"]])
        ok = "connector" in cn
        ax.plot([a[0], b[0]], [a[1], b[1]], color="#1a7f37" if ok else "#e0302a", lw=4)
        mid = (a + b) / 2
        words = f"double zipper {cn['length_mm'] / CM:.0f} cm" if ok else "refused"
        ax.text(mid[0], mid[1], words, fontsize=8, ha="center", va="bottom")
    ax.set_aspect("equal")
    ax.set_title(f"{doc['name']}: seen from above (mm)")
    fig.savefig(path, dpi=110, bbox_inches="tight")


def zip_set(
    models: Path,
    out: Path,
    set_id: str,
    name: str,
    members: list[ar.Member],
    params: Any,
    ps: dict[str, Any],
    member_costing: dict[str, Any],
) -> dict[str, Any]:
    guard_staging_output(models / set_id)
    doc = ar.write_zip(models, set_id, name, members, params)
    price = costing.set_costing([{**member_costing, "model": m.model_id} for m in members],
                                doc["connectors"], ps,
                                costing.connect_rows(params))  # fmt: skip
    picture(models, doc, out / f"{set_id}.png")
    return {"id": set_id, "members": [m.__dict__ for m in members],
            "connections": [{k: c.get(k) for k in ("a", "b", "length_mm", "joint_mm", "refused")}
                            for c in doc["connections"]],
            "connectors": doc["connectors"], "price": {k: price[k] for k in (
                "connectors_cost_eur", "connectors_minutes", "cost_eur", "channels", "lines")},
            "picture": str(out / f"{set_id}.png")}  # fmt: skip


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--source", type=Path, default=Path.home() / "cover-data" / "models")
    ap.add_argument("--model", default="drawing-s46")
    ap.add_argument("--sides", default="skirt-left,skirt-front-2")
    ap.add_argument("--group", default="aspen")
    a = ap.parse_args()
    out: Path = a.out
    guard_staging_output(out, a.source)
    src = a.source / a.model
    dst = stage(src, out, a.sides, a.group)
    if cover(["export", str(dst), "--force"]):
        raise SystemExit("export failed")
    cache = out / "nest-cache"
    before = summary(dst, src / "finished.json", cache)
    after = summary(dst, dst / "finished.json", cache)
    params = resolve_model(dst)
    ps = costing.default_price_set(Registry.load(None).resolve())
    models = out / "models"
    o = {x["piece"]: x for x in after["openings"]}
    sides = list(o)
    first = ar.Member(a.model)
    if len(sides) < 2:  # noqa: PLR2004 - a row needs two open sides
        raise SystemExit("the cover needs two open sides for a row")
    left, right = sides[0], sides[1]
    second = near(models, [first], 0, right, ar.Member(a.model, 4000.0), left)
    second = ar.zip_snap(models, [first, second], 1, params)
    third = near(models, [first, second], 1, right, ar.Member(a.model, 8000.0), left)
    third = ar.zip_snap(models, [first, second, third], 2, params)
    mirrored = near(models, [first], 0, right, ar.Member(a.model, 4000.0, mirror=True), right)
    mirrored = ar.zip_snap(models, [first, mirrored], 1, params)
    sets = [
        zip_set(models, out, f"arr-{a.model}-x2", f"2 x {a.model}", [first, second], params, ps,
                after["costing"]),
        zip_set(models, out, f"arr-{a.model}-x3", f"3 x {a.model}", [first, second, third],
                params, ps, after["costing"]),
        zip_set(models, out, f"arr-{a.model}-x2-mirror", f"2 x {a.model}, the second mirrored",
                [first, mirrored], params, ps, after["costing"]),
    ]  # fmt: skip
    for b in (before, after):
        b.pop("costing")
    report = {"model": a.model, "sides": a.sides, "before": before, "after": after, "sets": sets}
    (out / "report.json").write_text(json.dumps(report, indent=1, default=float) + "\n")
    lines = [f"{a.model}: open sides {a.sides}"]
    for label, s in (("before", before), ("after", after)):
        lines.append(f"{label}: {s['area_m2']} m2, roll {s['roll_mm'] / 1000:.2f} m (nest "
                     f"{s['nest_m']} m), cost EUR {s['cost_eur']}, b2c EUR {s['b2c_eur']}, "
                     f"{s['labour_minutes']} min")  # fmt: skip
        for p in s["pieces"]:
            lines.append(f"  {p['name']:<15} {p['size_mm'][0]:7.1f} x {p['size_mm'][1]:7.1f} mm"
                         f"  {p['area_m2']:.4f} m2")  # fmt: skip
    for st in sets:
        lines.append(f"{st['id']}: {len(st['connectors'])} double zipper(s), "
                     f"connections {[c.get('length_mm') for c in st['connections']]}, refused "
                     f"{[c['refused'] for c in st['connections'] if c.get('refused')]}, "
                     f"b2c EUR {st['price']['channels']['b2c']['shown_eur']}")  # fmt: skip
    (out / "report.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
