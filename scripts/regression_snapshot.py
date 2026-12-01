"""Snapshots of every Desk-approved cover: the regression references (ADR-161).

    COVER_DATA_DIR=~/cover-data uv run python scripts/regression_snapshot.py            # dry run
    COVER_DATA_DIR=~/cover-data uv run python scripts/regression_snapshot.py --apply
    ... [--only drawing-s2,suns-...] [--out DIR]

A cover counts when the Desk approved it (desk.json approved or produced) and its cut.dxf is
still the approved file (the approval's cut fingerprint, ADR-120). Its snapshot goes to
<data>/regression/<model>.json (or --out). An existing snapshot of the same approval is kept as
it is (a person may have accepted a change into it); a new approval replaces it. Reads the models,
never writes them. A new approval at the Desk writes its snapshot by itself (coverapi.desk).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))
from coverapi import desk  # noqa: E402
from coverengine import regression  # noqa: E402


def data_dir() -> Path:
    return Path(os.environ.get("COVER_DATA_DIR", str(Path.home() / "cover-data"))).expanduser()


def approved_covers(models: Path, only: set[str] | None = None) -> list[tuple[Path, dict, str]]:
    """(folder, approval, why-not) for every approved cover; why-not is "" when its cut.dxf is
    the approved one. Read-only: desk.state() is not called (it may write)."""
    out = []
    for d in sorted(p for p in models.iterdir() if p.is_dir()):
        if only and d.name not in only:
            continue
        st = desk._read(d / "desk.json")
        if st.get("status") not in desk.DONE:
            continue
        ok = st.get("approved") or {}
        if not ok.get("cut"):
            out.append((d, ok, "approved without a cut fingerprint"))
        elif desk.cut_fingerprint(d) != ok["cut"]:
            out.append((d, ok, "cut.dxf changed since the approval"))
        else:
            out.append((d, ok, ""))
    return out


def run(models: Path, snapshots: Path, *, apply: bool, only: set[str] | None = None) -> dict:
    written, kept, skipped = [], [], []
    for d, ok, why in approved_covers(models, only):
        if why:
            skipped.append((d.name, why))
            continue
        path = snapshots / f"{d.name}.json"
        if not regression.needs_refresh(regression.read(path), ok):
            kept.append(d.name)
            continue
        try:
            snap = regression.build(d, ok)
        except ValueError as exc:
            skipped.append((d.name, str(exc)))
            continue
        if apply:
            regression.write(path, snap)
        written.append(d.name)
    return {"written": written, "kept": kept, "skipped": skipped}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--apply", action="store_true", help="write the snapshots (default: dry run)"
    )
    parser.add_argument("--only", default="", help="model ids, comma separated")
    parser.add_argument("--models", type=Path, default=None, help="default <data>/models")
    parser.add_argument("--out", type=Path, default=None, help="default <data>/regression")
    args = parser.parse_args(argv)
    data = data_dir()
    models = args.models or data / "models"
    snapshots = args.out or data / regression.REGRESSION_DIR
    if not models.is_dir():
        parser.error(f"no models folder: {models}")
    only = {s.strip() for s in args.only.split(",") if s.strip()} or None
    res = run(models, snapshots, apply=args.apply, only=only)
    for name, why in res["skipped"]:
        print(f"skipped  {name}: {why}")
    verb = "Wrote" if args.apply else "Would write"
    print(f"{verb} {len(res['written'])} snapshot(s) to {snapshots}; {len(res['kept'])} kept "
          f"(same approval); {len(res['skipped'])} skipped")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
