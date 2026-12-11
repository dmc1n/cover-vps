"""The sewn-in label (ADR-184) on built covers, in staging: where it lands, and a picture.

    uv run python scripts/label_sweep.py OUT [--from DIR ...] [--only a,b]
        [--shapes box_with_legs,chair,l_lounge,slatted_table]

Each model folder under every --from DIR (staged covers, e.g. out/q81-bbq-staged/models; never
the live models: refused) is copied to OUT/models/<id>; `cover flatten --force` and
`cover export --force` run there with this engine. The procedural shapes (--shapes) are built
from scratch with `cover run`. Per cover: finished.json's `sew_label` (its piece, its 3D place),
the audit's "sew-in label" check, and a picture OUT/<id>.png: the cover seen from the front
(right is right) with the label in red, and the flat piece it is on (cut outline, the seam line,
vent openings, the label). OUT/overview.png puts them side by side; OUT/results.json the numbers.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
from coverengine.staging import guard_staging_output

ROOT = Path(__file__).resolve().parent.parent


def _run(args: list[str], log: Path) -> int:
    with log.open("a", encoding="utf-8") as f:
        f.write("$ " + " ".join(args) + "\n")
        f.flush()
        return subprocess.run(args, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT).returncode


def stage(src: Path, out: Path) -> Path:
    """A staged copy of one model folder, flattened and exported again."""
    dst = out / "models" / src.name
    guard_staging_output(out, src)
    guard_staging_output(dst, src)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("revisions", "drape*", "*.mp4"))
    log = dst / "label_sweep.log"
    cover = [sys.executable, "-m", "coverengine.cli"]
    _run([*cover, "flatten", str(dst), "--force"], log)
    _run([*cover, "export", str(dst), "--force"], log)
    return dst


def build_shape(name: str, out: Path) -> Path:
    """A procedural shape (testshapes) built from scratch: import, hull, cut, flatten, export."""
    from coverengine.testshapes import write_all

    gen = out / "generated"
    guard_staging_output(out)
    if not (gen / f"{name}.stl").is_file():
        write_all(gen)
    dst = out / "models" / name
    guard_staging_output(dst)
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    _run([sys.executable, "-m", "coverengine.cli", "run", str(gen / f"{name}.stl"), "--out",
          str(dst)], dst / "label_sweep.log")  # fmt: skip
    return dst


def check(d: Path) -> dict[str, Any]:
    from coverengine.audit import label_checks
    from coverengine.params.registry import Registry, resolve_model

    res: dict[str, Any] = {"model": d.name}
    try:
        fin = json.loads((d / "finished.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {**res, "error": "not exported (see label_sweep.log)"}
    params = resolve_model(d, {}, Registry.load(None), None)
    lab = fin.get("sew_label") or {}
    res["label"] = {k: v for k, v in lab.items() if k != "label_mm"}
    res["warnings"] = [w for w in fin.get("warnings", []) if "label" in w]
    checks = label_checks(d, params)
    res["audit"] = checks[0] if checks else None
    if (d / "panels.npz").is_file() and lab.get("centre_3d_mm"):
        v = np.load(d / "panels.npz")["vertices"]
        c = lab["centre_3d_mm"]
        res["cover_x_mm"] = [round(float(v[:, 0].min()), 1), round(float(v[:, 0].max()), 1)]
        res["cover_y_mm"] = [round(float(v[:, 1].min()), 1), round(float(v[:, 1].max()), 1)]
        res["from_right_end_mm"] = round(float(v[:, 0].max()) - max(p[0] for p in
                                         lab["corners_3d_mm"]), 1)  # fmt: skip
        res["above_lower_edge_mm"] = round(lab["bottom_z_mm"] - lab["lower_edge_z_mm"], 1)
        res["centre_3d_mm"] = c
    return res


def picture(d: Path, res: dict[str, Any], out: Path) -> Path | None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    try:
        fin = json.loads((d / "finished.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    lab = fin.get("sew_label") or {}
    fig, (ax3, ax2) = plt.subplots(1, 2, figsize=(12, 5), gridspec_kw={"width_ratios": [3, 2]})
    if (d / "panels.npz").is_file():
        data = np.load(d / "panels.npz")
        v, f = data["vertices"], data["faces"]
        tri = v[f]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        seen = n[:, 1] < 0  # facing the viewer in front (-y)
        from matplotlib.collections import PolyCollection

        shade = np.clip(-n[seen, 1] / (np.linalg.norm(n[seen], axis=1) + 1e-9), 0, 1)
        ax3.add_collection(PolyCollection(tri[seen][:, :, [0, 2]], facecolors=plt.cm.Blues(
            0.25 + 0.5 * shade), edgecolors="none"))  # fmt: skip
        ax3.set_xlim(v[:, 0].min() - 50, v[:, 0].max() + 50)
        ax3.set_ylim(v[:, 2].min() - 50, v[:, 2].max() + 50)
        if lab.get("corners_3d_mm"):
            c = np.asarray(lab["corners_3d_mm"])
            ax3.fill(c[:, 0], c[:, 2], color="red")
            ax3.annotate("LABEL", (c[:, 0].mean(), c[:, 2].max()), xytext=(0, 18),
                         textcoords="offset points", ha="center", color="red",
                         arrowprops={"arrowstyle": "->", "color": "red"})  # fmt: skip
    ax3.set_aspect("equal")
    ax3.set_title(f"{d.name}: seen from the front (right is right)", fontsize=9)
    piece = next((p for p in fin["pieces"] if p["name"] == lab.get("piece")), None)
    if piece is not None:
        cut = np.asarray(piece["cut_mm"])
        ax2.fill(cut[:, 0], cut[:, 1], facecolor="#f4f4f4", edgecolor="black", lw=0.8)
        if piece.get("net_mm"):
            net = np.asarray(piece["net_mm"] + piece["net_mm"][:1])
            ax2.plot(net[:, 0], net[:, 1], color="#4060c0", lw=0.6, ls="--")
        for o in piece.get("openings_mm", []):
            o = np.asarray(o + o[:1])
            ax2.plot(o[:, 0], o[:, 1], color="black", lw=0.8)
        r = np.asarray(lab["label_mm"])
        ax2.fill(r[:, 0], r[:, 1], color="red")
        ax2.set_title(f"{lab['id']} {lab['piece']} flat: label {lab['from_corner_mm']:g} mm in "
                      f"({lab['rule']}, {lab['found_by']})", fontsize=9)  # fmt: skip
    else:
        ax2.set_title("no label: " + "; ".join(res.get("warnings", []))[:80], fontsize=8)
    ax2.set_aspect("equal")
    a = res.get("audit") or {}
    fig.suptitle(f"audit: {'OK' if a.get('ok') else 'FAIL'} - {a.get('detail', '')}"[:150],
                 fontsize=8)  # fmt: skip
    path = out / f"{d.name}.png"
    fig.savefig(path, dpi=110, bbox_inches="tight")
    plt.close(fig)
    return path


def overview(pngs: list[Path], out: Path) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cols = 2
    rows = (len(pngs) + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(cols * 9, rows * 4))
    for ax in np.ravel(axes):
        ax.axis("off")
    for ax, p in zip(np.ravel(axes), pngs, strict=False):
        ax.imshow(plt.imread(p))
    path = out / "overview.png"
    fig.savefig(path, dpi=100, bbox_inches="tight")
    plt.close(fig)
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    ap.add_argument("--from", dest="sources", type=Path, action="append", default=[])
    ap.add_argument("--only", default="")
    ap.add_argument("--shapes", default="")
    args = ap.parse_args()
    out: Path = args.out
    guard_staging_output(out)
    for src in args.sources:
        guard_staging_output(out, src)
    out.mkdir(parents=True, exist_ok=True)
    only = {x for x in args.only.split(",") if x}
    dirs = []
    for src in args.sources:
        for d in sorted(src.iterdir()):
            if (d / "pattern.json").is_file() and (not only or d.name in only):
                dirs.append(stage(d, out))
    for name in (x for x in args.shapes.split(",") if x):
        dirs.append(build_shape(name, out))
    results, pngs = [], []
    for d in dirs:
        res = check(d)
        results.append(res)
        png = picture(d, res, out)
        if png is not None:
            pngs.append(png)
        a = res.get("audit") or {}
        print(f"{d.name}: {'OK' if a.get('ok') else 'FAIL'} {a.get('detail', res.get('error'))}")
    (out / "results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    if pngs:
        print(f"overview -> {overview(pngs, out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
