"""Nest every cover's pieces on their true shape for the costing (ADR-166; Sparrow, ADR-187).

    COVER_DATA_DIR=~/cover-data uv run python scripts/nest_fill.py [--only a,b] [--workers N]
        [--report OUT.json] [--cache DIR]

For every model with finished.json whose current pieces have no nest yet, the true-shape nest
(coverengine.export.nest) is written to <data>/nest-cache/<key>.json. Model folders are only
read. A cover already nested is skipped, so a daily run (housekeeping.sh) only does the new and
changed covers. --cache writes elsewhere (a trial with other `nest.*` settings: --set key=value).
"""

from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def data_dir() -> Path:
    return Path(os.environ.get("COVER_DATA_DIR", Path.home() / "cover-data")).expanduser()


def one(job: tuple[str, str, list[str]]) -> dict[str, Any]:
    from coverengine.export import nest
    from coverengine.params.registry import Registry, resolve_model

    model, cache, sets = job
    d = Path(model)
    t0 = time.monotonic()
    try:
        trial = {}
        if sets:  # a trial only (--set); the release's environment has no PyYAML (17 Dec 2026)
            import yaml

            trial = {k: yaml.safe_load(v) for k, v in (x.split("=", 1) for x in sets)}
        params = resolve_model(d, trial or None, registry=Registry.load(None))
        out, made = nest.make(d, params, Path(cache))
    except Exception as exc:  # noqa: BLE001 - one broken cover never stops the others
        return {"model": d.name, "error": f"{type(exc).__name__}: {exc}"}
    fin = json.loads((d / "finished.json").read_text(encoding="utf-8"))
    rows = float((fin.get("sheet") or {}).get("roll_length_mm") or 0)
    return {
        "model": d.name,
        "made": made,
        "rows_m": round(rows / 1000, 2),
        "nest_m": round(out["length_mm"] / 1000, 2),
        "efficiency": out["efficiency"],
        "seconds": round(time.monotonic() - t0, 1),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--only", help="these model ids only (comma separated)")
    ap.add_argument("--workers", type=int, default=max((os.cpu_count() or 2) // 2, 1))
    ap.add_argument("--report", type=Path, help="write every cover's rows/nest metres here")
    ap.add_argument("--cache", type=Path, help="another cache folder (a trial)")
    ap.add_argument("--set", action="append", default=[], help="key=value, with --cache only")
    args = ap.parse_args(argv)
    from coverengine.export import nest

    models = data_dir() / "models"
    cache = args.cache or nest.cache_dir(models)
    if args.set and not args.cache:
        ap.error("--set changes the nest: write it to a trial --cache, not the costing's")
    only = {x.strip() for x in args.only.split(",")} if args.only else None
    dirs = sorted(
        d
        for d in models.iterdir()
        if (d / "finished.json").is_file() and (only is None or d.name in only)
    )
    jobs = [(str(d), str(cache), list(args.set)) for d in dirs]
    with ProcessPoolExecutor(args.workers) as pool:
        results = list(pool.map(one, jobs))
    made = sum(1 for r in results if r.get("made"))
    errors = [r for r in results if "error" in r]
    for r in results:
        if "error" in r:
            print(f"{r['model']}: {r['error']}")
        elif r["made"] or only:
            print(
                f"{r['model']}: rows {r['rows_m']} m, nest {r['nest_m']} m "
                f"({r['efficiency']:.0%}, {r['seconds']} s)"
            )
    print(f"{len(results)} covers, {made} nested now, {len(errors)} failed; cache {cache}")
    if args.report:
        args.report.write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
