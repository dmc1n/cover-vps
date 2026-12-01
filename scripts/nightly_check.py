"""The nightly re-check of every cover (ADR-160): what passed yesterday and fails today.

    COVER_DATA_DIR=~/cover-data uv run python scripts/nightly_check.py [--dry-run | --first-run]
        [--only a,b] [--workers N] [--date YYYY-MM-DD]

For every model with finished.json:

- the audit's own checks (`cover audit` without the AI: no cost), measured without writing
  anything into the model folder (no audit.json, no audit.png, no vents.json);
- a Desk-approved cover: the approved cut fingerprint still matches its cut.dxf (ADR-120/128);
- whether cut.dxf is newer than the cover's audit.json (the audit a person sees is out of date).

The result goes to <data>/nightly/<date>.json and <data>/nightly/latest.json, never to a model.
It is compared with the newest result of an earlier day: a check that went from pass to fail on
a cover, an approved fingerprint that no longer matches, or a cover whose checks stopped running
(an error, not a time-out) is a regression. Regressions are grouped per check type; each new
group opens ONE question in the studio (Work -> Questions), keyed `nightly:<group>:<date>` so a
second run on the same day never opens it twice.

    --dry-run     check and print what would be opened; writes nothing at all
    --first-run   record the result as the baseline; no questions (today's failures are known)
    --only a,b    these covers only, compared with the last night and printed (as --dry-run)

Limits and the number of processes: `nightly.*` in config/defaults.yaml. Every model folder's
files are listed before and after its check; a file that changed anyway is reported as
`touched` in the result (it should never happen).
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from datetime import date as Date
from datetime import timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

FOLDER = "nightly"  # in the data folder: <date>.json and latest.json
LATEST = "latest.json"
FORMAT = 1
FINGERPRINT = "fingerprint"  # the group of approved covers whose cut file changed
ERROR = "error"  # the group of covers whose checks stopped running
DAY_S = 86400.0


def data_dir() -> Path:
    return Path(os.environ.get("COVER_DATA_DIR", Path.home() / "cover-data")).expanduser()


def params() -> Any:
    from coverengine.params import Registry

    return Registry.load(None).resolve()


# ---- one cover ------------------------------------------------------------------------------


def snapshot(d: Path) -> dict[str, tuple[int, int]]:
    """Every file in the model folder with its size and modification time."""
    out: dict[str, tuple[int, int]] = {}
    for f in d.rglob("*"):
        try:
            if f.is_file():
                st = f.stat()
                out[str(f.relative_to(d))] = (st.st_size, st.st_mtime_ns)
        except OSError:
            continue
    return out


def fingerprint(d: Path) -> dict[str, Any]:
    """The Desk's approval against the cut file as it is now, read only (desk.state() would
    amend or reopen; this never writes)."""
    from coverapi import desk

    st = desk._read(d / "desk.json")
    status = str(st.get("status") or "new")
    out: dict[str, Any] = {"desk": status}
    if status not in desk.DONE:
        return out
    ok = st.get("approved") or {}
    if not ok.get("cut"):
        # an earlier approval without a fingerprint: grandfathered when the studio next reads
        # it, unless the cut file was written after it (then it is reopened)
        out["fingerprint"] = "changed" if desk.cut_newer(d, ok) else "unrecorded"
        return out
    changed = desk._changed_since_approval(d, st)
    out["fingerprint"] = "changed" if changed else "match"
    if changed:
        out["changed"] = changed
    return out


class _Timeout(Exception):
    pass


def _alarm(signum: int, frame: Any) -> None:
    raise _Timeout


def check_model(d: Path, timeout_s: float) -> dict[str, Any]:
    """One cover's night: checks, fingerprint, audit age. Runs in a worker process."""
    from coverengine.audit import AUDIT_JSON, recheck
    from coverengine.params.registry import Registry, resolve_model

    t0 = time.monotonic()
    before = snapshot(d)
    row: dict[str, Any] = {}
    old = signal.signal(signal.SIGALRM, _alarm)
    signal.setitimer(signal.ITIMER_REAL, timeout_s)
    try:
        doc = recheck(d, resolve_model(d, {}, Registry.load(None), None), write=False)
        row["ok"] = bool(doc["ok"])
        row["checks"] = {c["check"]: bool(c["ok"]) for c in doc["checks"]}
        row["failed"] = {c["check"]: str(c["detail"]) for c in doc["checks"] if not c["ok"]}
    except _Timeout:
        row["timeout"] = True
    except Exception as exc:  # noqa: BLE001 - one broken cover must not stop the night
        row["error"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old)
    try:
        row.update(fingerprint(d))
    except Exception as exc:  # noqa: BLE001
        row["desk_error"] = str(exc)[:500]
    cut, audit = d / "cut.dxf", d / AUDIT_JSON
    if cut.is_file():
        row["audit_stale"] = not audit.is_file() or cut.stat().st_mtime > audit.stat().st_mtime
    touched = sorted(k for k, v in snapshot(d).items() if before.get(k) != v)
    touched += sorted(k for k in before if not (d / k).exists())
    if touched:
        row["touched"] = touched
    row["seconds"] = round(time.monotonic() - t0, 1)
    return row


def model_dirs(models: Path, only: list[str] | None) -> list[Path]:
    dirs = sorted(d for d in models.iterdir() if (d / "finished.json").is_file())
    return [d for d in dirs if d.name in only] if only else dirs


def run_all(
    dirs: list[Path],
    workers: int,
    model_timeout_s: float,
    total_timeout_s: float,
    check: Callable[[Path, float], dict[str, Any]] = check_model,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Every cover, `workers` at a time; covers not reached within the total time are
    returned as the second value."""
    results: dict[str, dict[str, Any]] = {}
    deadline = time.monotonic() + total_timeout_s
    if workers <= 1:
        for i, d in enumerate(dirs):
            if time.monotonic() > deadline:
                return results, [x.name for x in dirs[i:]]
            results[d.name] = check(d, model_timeout_s)
        return results, []
    pending: dict[Future[dict[str, Any]], str] = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for d in dirs:
            pending[pool.submit(check, d, model_timeout_s)] = d.name
        while pending:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            done, _ = wait(pending, timeout=left, return_when=FIRST_COMPLETED)
            for f in done:
                name = pending.pop(f)
                try:
                    results[name] = f.result()
                except Exception as exc:  # noqa: BLE001 - a worker that died
                    results[name] = {"error": f"worker: {exc}"[:500]}
        for f in pending:
            f.cancel()
        pool.shutdown(wait=False, cancel_futures=True)
    return results, sorted(pending.values())


# ---- comparing nights -----------------------------------------------------------------------


def regressions(
    prev: dict[str, dict[str, Any]], now: dict[str, dict[str, Any]]
) -> dict[str, dict[str, str]]:
    """{group: {model: detail}}: a check that passed on the earlier night and fails now; an
    approved fingerprint that matched (or was not checked) and no longer does; checks that ran
    and now stop with an error. A cover new since the earlier night is compared only for its
    fingerprint; a time-out is never a regression (the machine may have been busy)."""
    out: dict[str, dict[str, str]] = {}
    for model, row in sorted(now.items()):
        before = prev.get(model)
        if row.get("fingerprint") == "changed" and (before or {}).get("fingerprint") != "changed":
            what = ", ".join(row.get("changed") or ["the cut file"])
            out.setdefault(FINGERPRINT, {})[model] = f"changed since the approval: {what}"
        if before is None:
            continue
        if "error" in row and "checks" in before:
            out.setdefault(ERROR, {})[model] = str(row["error"])
        was = before.get("checks") or {}
        for name, ok in (row.get("checks") or {}).items():
            if not ok and was.get(name) is True:
                out.setdefault(f"check:{name}", {})[model] = str(
                    (row.get("failed") or {}).get(name, "")
                )
    return out


def previous(folder: Path, today: str) -> dict[str, Any] | None:
    """The newest result of an earlier day (a second run on the same day compares with the
    same night as the first, so it finds the same groups and opens nothing twice)."""
    days = sorted(p for p in folder.glob("????-??-??.json") if p.stem < today)
    for p in reversed(days):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(doc, dict) and isinstance(doc.get("models"), dict):
            return doc
    return None


def question(group: str, models: dict[str, str], day: str) -> dict[str, Any]:
    """One question for a group of regressions (Dutch, as every question in the studio)."""
    n = len(models)
    covers = "cover" if n == 1 else "covers"
    if group == FINGERPRINT:
        title = f"Nachtcontrole: {n} goedgekeurde {covers} met een ander snijbestand"
        what = (
            "Het snijbestand (cut.dxf) is veranderd na de goedkeuring aan de Desk. "
            "Deze covers wachten weer op goedkeuring."
        )
        topic = "other"
    elif group == ERROR:
        title = f"Nachtcontrole: bij {n} {covers} liep de controle niet meer"
        what = "De controle van deze covers liep gisteren nog en stopt vannacht met een fout."
        topic = "other"
    else:
        check = group.split(":", 1)[1]
        title = f"Nachtcontrole: {n} {covers} zakken voor '{check}'"
        what = f"Deze covers slaagden gisteren voor de controle '{check}' en vannacht niet meer."
        topic = "vents" if "vent" in check else "other"
    lines = "\n".join(f"- {m}: {d}" if d else f"- {m}" for m, d in models.items())
    return {
        "key": f"nightly:{group}:{day}",
        "title": title,
        "text": f"{what}\n\nWat is er veranderd, en moet dit zo?\n\n{lines}",
        "topic": topic,
        "context": f"Nachtcontrole van {day} (scripts/nightly_check.py, ADR-160).",
        "models": list(models),
        "source": "nightly_check",
    }


def open_questions(
    db_path: Path, models_dir: Path, qs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    from coverapi import questions as Q

    out = []
    with Q.opened(db_path) as db:
        for q in qs:
            qid, made = Q.add_question(db, q, "nightly", models_dir)
            out.append({"key": q["key"], "id": qid, "made": made, "title": q["title"]})
    return out


def write_json(path: Path, doc: Any) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)  # never half written


def prune(folder: Path, today: str, keep_days: int) -> None:
    limit = (Date.fromisoformat(today) - timedelta(days=keep_days)).isoformat()
    for p in folder.glob("????-??-??.json"):
        if p.stem < limit:
            p.unlink(missing_ok=True)


# ---- the night ------------------------------------------------------------------------------


def night(
    data: Path,
    day: str,
    *,
    dry_run: bool = False,
    first_run: bool = False,
    only: list[str] | None = None,
    workers: int | None = None,
    check: Callable[[Path, float], dict[str, Any]] = check_model,
    say: Callable[[str], None] = print,
) -> dict[str, Any]:
    if only:  # a part of the covers is not a night: compared and printed, never saved
        dry_run = True
    p = params()
    models_dir, folder = data / "models", data / FOLDER
    dirs = model_dirs(models_dir, only)
    started = time.time()
    results, missed = run_all(
        dirs,
        int(workers or p["nightly.workers"]),
        float(p["nightly.model_timeout_s"]),
        float(p["nightly.total_timeout_min"]) * 60,
        check,
    )
    before = None if first_run else previous(folder, day)
    groups = regressions(before["models"], results) if before else {}
    qs = [question(g, m, day) for g, m in sorted(groups.items())]
    failing = sum(1 for r in results.values() if r.get("ok") is False)
    doc: dict[str, Any] = {
        "format": FORMAT,
        "date": day,
        "started": round(started),
        "finished": round(time.time()),
        "seconds": round(time.time() - started),
        "baseline": first_run or before is None,
        "compared_with": before["date"] if before else None,
        "counts": {
            "models": len(results),
            "failing": failing,
            "errors": sum(1 for r in results.values() if "error" in r),
            "timeouts": sum(1 for r in results.values() if r.get("timeout")),
            "fingerprint_changed": sum(
                1 for r in results.values() if r.get("fingerprint") == "changed"
            ),
            "audit_stale": sum(1 for r in results.values() if r.get("audit_stale")),
            "touched": sum(1 for r in results.values() if r.get("touched")),
        },
        "not_reached": missed,
        "regressions": groups,
        "questions": [],
        "models": results,
    }
    c = doc["counts"]
    say(
        f"{c['models']} covers in {doc['seconds']} s: {failing} failing, {c['errors']} errors, "
        f"{c['timeouts']} time-outs, {c['fingerprint_changed']} approved with another cut file, "
        f"{c['audit_stale']} with an audit older than cut.dxf"
        + (f", {len(missed)} not reached" if missed else "")
    )
    for k, r in sorted(results.items()):
        if r.get("touched"):
            say(f"WARNING {k}: files changed during the check: {', '.join(r['touched'])}")
    if doc["baseline"]:
        say("baseline: no earlier night to compare with, no questions")
    if dry_run:
        for q in qs:
            say(f"would open: {q['title']} [{q['key']}]\n  " + ", ".join(q["models"]))
        return doc
    if qs:
        doc["questions"] = open_questions(data / "app.db", models_dir, qs)
        for q in doc["questions"]:
            say(f"{'opened' if q['made'] else 'already open'}: #{q['id']} {q['title']}")
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / f"{day}.json", doc)
    write_json(folder / LATEST, doc)
    prune(folder, day, int(p["nightly.keep_days"]))
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print only; write nothing")
    mode.add_argument("--first-run", action="store_true", help="record a baseline, no questions")
    ap.add_argument("--only", help="these model ids only (comma separated); saves nothing")
    ap.add_argument("--workers", type=int, help="processes (default nightly.workers)")
    ap.add_argument("--date", default=Date.today().isoformat(), help="the night's date")
    args = ap.parse_args(argv)
    only = [x.strip() for x in args.only.split(",") if x.strip()] if args.only else None
    night(
        data_dir(),
        args.date,
        dry_run=args.dry_run,
        first_run=args.first_run,
        only=only,
        workers=args.workers,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
