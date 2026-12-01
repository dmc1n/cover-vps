"""Approved covers re-made with the current engine and compared with their snapshots (ADR-161).

    COVER_DATA_DIR=~/cover-data uv run python scripts/regression_check.py --sample [N]
    COVER_DATA_DIR=~/cover-data uv run python scripts/regression_check.py --all
    ... --only drawing-s2,suns-... [--models STAGING] [--jobs N] [--seed N]
    ... --accept MODEL --by NAME --why "what changed and why it is right"

Each chosen cover's input files are copied to STAGING/models/<id> (default out/regression), the
steps `regression.steps` (flatten, export) run there with --force and the cover's own parameters
(its cover.json), and the result is compared with <data>/regression/<id>.json within the
tolerances `regression.*`. A cover approved before the snapshots existed is compared with its
approved files directly. Report: STAGING/report.json and report.txt. Exit code 1 when a cover
changed outside the tolerances or failed to build, 0 otherwise.

--accept rewrites one snapshot with the current engine's result and a note (who, why): only a
person runs it, after looking at the change (it asks to type the model id; --yes without a
terminal). The live models are only read; the staging folder must pass guard_staging_output.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))
sys.path.insert(0, str(ROOT / "scripts"))
from coverapi import desk  # noqa: E402
from coverengine import regression  # noqa: E402
from coverengine.params import Registry  # noqa: E402
from coverengine.staging import guard_staging_output  # noqa: E402
from regression_snapshot import approved_covers, data_dir  # noqa: E402

DEFAULT_STAGING = ROOT / "out" / "regression"
# outputs and pictures are not inputs: the steps make them again (pictures skipped for speed)
SKIP = ("cut.*", "finished.json", "vents.json", "drape*", "*.pdf", "*.png", "*.jpg", "*.jpeg",
        "*.bin", "*.log", "*.tmp", "audit*", "desk.json", "check.json")  # fmt: skip
OUTPUT_TAIL = 2000  # characters of a failed step's output kept in the report


def copy_inputs(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for f in sorted(src.iterdir()):
        if f.is_file() and not f.is_symlink() and not any(fnmatch(f.name, p) for p in SKIP):
            shutil.copy2(f, dst / f.name)


def rebuild(dst: Path, steps: list[str], data: Path) -> tuple[bool, str]:
    env = {**os.environ, "COVER_DATA_DIR": str(data)}
    for step in steps:
        r = subprocess.run(
            [sys.executable, "-m", "coverengine.cli", step, str(dst), "--force"],
            capture_output=True, text=True, env=env, cwd=dst, check=False,
        )  # fmt: skip
        if r.returncode:
            return False, f"cover {step} failed:\n{(r.stdout + r.stderr)[-OUTPUT_TAIL:]}"
    return True, ""


def check_one(
    d: Path, approved: dict[str, Any], snap: dict[str, Any], note: str, staging: Path,
    steps: list[str], tol: dict[str, float],
) -> dict[str, Any]:  # fmt: skip
    t0 = time.monotonic()
    dst = staging / "models" / d.name
    guard_staging_output(dst, d.parent)
    copy_inputs(d, dst)
    ok, why = rebuild(dst, steps, staging / "data")
    res: dict[str, Any] = {"model": d.name, "note": note}
    if not ok:
        res |= {"status": "failed", "error": why}
    else:
        new = regression.build(dst, approved)
        diff = regression.compare(snap, new, tol)
        cut = desk.cut_fingerprint(dst)
        res |= {
            "status": "changed" if diff["changes"] else "same",
            "same_bytes": cut == (snap.get("approved") or {}).get("cut"),
            "changes": diff["changes"],
            "settings": diff["settings"],
            "other_settings": diff["other_settings"],
        }
    res["seconds"] = round(time.monotonic() - t0, 1)
    return res


def prepare_staging(staging: Path, data: Path, models: Path) -> None:
    guard_staging_output(staging, models)
    (staging / "models").mkdir(parents=True, exist_ok=True)
    # the Desk's learned rules (ADR-082) as the server reads them, in a copy of their own
    rules = data / "learning" / "rules"
    copy = staging / "data" / "learning" / "rules"
    if copy.exists():
        shutil.rmtree(copy)
    if rules.is_dir():
        shutil.copytree(rules, copy)
    else:
        (staging / "data").mkdir(parents=True, exist_ok=True)


def candidates(models: Path, snapshots: Path, only: set[str] | None) -> tuple[list, list]:
    """(folder, approval, snapshot, note) for every approved cover with something to compare
    with; and the ones skipped (id, why)."""
    todo, skipped = [], []
    for d, ok, why in approved_covers(models, only):
        snap = regression.read(snapshots / f"{d.name}.json")
        if snap and (snap.get("approved") or {}).get("cut") == ok.get("cut"):
            todo.append((d, ok, snap, ""))
        elif why:
            skipped.append((d.name, why + ("" if snap is None else "; its snapshot is older")))
        else:
            try:
                todo.append((d, ok, regression.build(d, ok), "no snapshot yet: its approved files"))
            except ValueError as exc:
                skipped.append((d.name, str(exc)))
    return todo, skipped


def text_report(rep: dict[str, Any]) -> str:
    lines = [
        f"Regression check {time.strftime('%d %b %Y %H:%M', time.localtime(rep['time']))}: "
        f"{rep['checked']} approved cover(s) re-made with the current engine "
        f"in {rep['seconds']:.0f} s",
        f"  same {rep['counts'].get('same', 0)} (of which identical cut file "
        f"{rep['identical_cut']}), changed {rep['counts'].get('changed', 0)}, "
        f"failed {rep['counts'].get('failed', 0)}, skipped {len(rep['skipped'])}",
    ]
    if rep["kinds"]:
        kinds = ", ".join(f"{k} {n}" for k, n in rep["kinds"].most_common())
        lines.append(f"  kinds of change (covers): {kinds}")
    for r in rep["results"]:
        if r["status"] == "failed":
            lines.append(f"FAILED  {r['model']}: {r['error'].splitlines()[0]}")
        elif r["status"] == "changed":
            more = len(r["changes"]) - 4
            told = "; ".join(c["text"] for c in r["changes"][:4])
            lines.append(f"CHANGED {r['model']}: {told}" + (f" (+{more} more)" if more > 0 else ""))
            if r["settings"]:
                keys = ", ".join(
                    f"{s['key']} {s['before']} -> {s['after']}" for s in r["settings"][:4]
                )
                lines.append(f"        settings that differ: {keys}"
                             + (" ..." if len(r["settings"]) > 4 else ""))  # fmt: skip
    for name, why in rep["skipped"]:
        lines.append(f"skipped {name}: {why}")
    return "\n".join(lines) + "\n"


def run_check(
    models: Path, snapshots: Path, staging: Path, data: Path, chosen: list, skipped: list,
    steps: list[str], tol: dict[str, float], jobs: int,
) -> dict[str, Any]:  # fmt: skip
    t0 = time.monotonic()
    prepare_staging(staging, data, models)
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        futures = [pool.submit(check_one, d, ok, snap, note, staging, steps, tol)
                   for d, ok, snap, note in chosen]  # fmt: skip
        results = [f.result() for f in futures]
    results.sort(key=lambda r: (r["status"] == "same", r["model"]))
    kinds: Counter[str] = Counter()
    for r in results:
        kinds.update({c["kind"] for c in r.get("changes", [])})
    rep = {
        "time": time.time(),
        "seconds": round(time.monotonic() - t0, 1),
        "checked": len(results),
        "counts": dict(Counter(r["status"] for r in results)),
        "identical_cut": sum(1 for r in results if r.get("same_bytes")),
        "kinds": kinds,
        "steps": steps,
        "results": results,
        "skipped": skipped,
    }
    (staging / "report.txt").write_text(text_report(rep), encoding="utf-8")
    (staging / "report.json").write_text(json.dumps({**rep, "kinds": dict(kinds)}, indent=1) + "\n",
                                         encoding="utf-8")  # fmt: skip
    return rep


def accept_one(
    model: str, models: Path, snapshots: Path, staging: Path, data: Path, steps: list[str],
    by: str, why: str,
) -> dict[str, Any]:  # fmt: skip
    """The current engine's result of MODEL becomes its reference (a person's decision)."""
    found = [c for c in approved_covers(models, {model})]
    if not found or found[0][2]:
        raise SystemExit(f"{model}: not an approved cover with its approved cut file "
                         f"({found[0][2] if found else 'not approved'})")  # fmt: skip
    d, ok, _ = found[0]
    dst = staging / "models" / model
    prepare_staging(staging, data, models)
    guard_staging_output(dst, models)
    copy_inputs(d, dst)  # made again: what is accepted is this engine's result, never a stale one
    done, err = rebuild(dst, steps, staging / "data")
    if not done:
        raise SystemExit(err)
    return regression.accept(snapshots / f"{model}.json", regression.build(dst, ok), by, why)


def main(argv: list[str] | None = None) -> int:
    reg = Registry.load()
    params = reg.resolve()
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    pick = parser.add_mutually_exclusive_group()
    sample = int(params["regression.sample"])
    pick.add_argument("--sample", type=int, nargs="?", const=sample,
                      help=f"this many approved covers at random (default {sample})")  # fmt: skip
    pick.add_argument("--all", action="store_true", help="every approved cover")
    pick.add_argument("--only", default="", help="model ids, comma separated")
    pick.add_argument("--accept", metavar="MODEL", help="accept MODEL's current result (a person)")
    parser.add_argument("--by", default="", help="--accept: who accepts")
    parser.add_argument("--why", default="", help="--accept: why the change is right")
    parser.add_argument("--yes", action="store_true", help="--accept without a terminal")
    parser.add_argument("--models", type=Path, default=DEFAULT_STAGING, help="staging folder")
    parser.add_argument("--data", type=Path, default=None, help="default COVER_DATA_DIR")
    parser.add_argument("--snapshots", type=Path, default=None, help="default <data>/regression")
    parser.add_argument("--jobs", type=int, default=int(params["regression.jobs"]))
    parser.add_argument("--seed", type=int, default=None, help="--sample: the same choice again")
    args = parser.parse_args(argv)
    data = (args.data or data_dir()).expanduser()
    models = data / "models"
    snapshots = args.snapshots or data / regression.REGRESSION_DIR
    staging = args.models.expanduser().resolve()
    steps = [s.strip() for s in str(params["regression.steps"]).split(",") if s.strip()]
    guard_staging_output(staging, models)  # before anything else: never into the live models
    if not models.is_dir():
        parser.error(f"no models folder: {models}")
    if args.accept:
        if not (args.by.strip() and args.why.strip()):
            parser.error("--accept needs --by NAME and --why TEXT")
        if sys.stdin.isatty():
            typed = input(f"Accept the current engine's result as {args.accept}'s reference? "
                          "Type the model id: ")  # fmt: skip
            if typed.strip() != args.accept:
                print("not accepted")
                return 1
        elif not args.yes:
            parser.error("--accept is a person's decision: run it in a terminal (or add --yes)")
        snap = accept_one(args.accept, models, snapshots, staging, data, steps, args.by, args.why)
        roll = snap["roll_length_mm"] / 1000
        print(f"accepted: {snapshots / (args.accept + '.json')} now holds the current result "
              f"({len(snap['pieces'])} pieces, roll {roll:.2f} m)")  # fmt: skip
        return 0
    only = {s.strip() for s in args.only.split(",") if s.strip()} or None
    todo, skipped = candidates(models, snapshots, only)
    if args.sample is not None and not args.all and not only:
        rng = random.Random(args.seed)
        todo = sorted(rng.sample(todo, min(args.sample, len(todo))), key=lambda t: t[0].name)
    elif not (args.all or only):
        parser.error("say which covers: --sample [N], --all or --only a,b")
    tol = regression.tolerances(params)
    rep = run_check(models, snapshots, staging, data, todo, skipped, steps, tol, args.jobs)
    sys.stdout.write(text_report(rep))
    print(f"report: {staging / 'report.json'}, {staging / 'report.txt'}")
    bad = rep["counts"].get("changed", 0) + rep["counts"].get("failed", 0)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
