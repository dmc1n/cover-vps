"""The data directory: `models/<id>/` exactly as the `cover` command writes it, uploads, jobs.

Everything the web app shows is read from these files, so the command line and the web app can
be used side by side on the same models.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coverengine.catalogue import compare_files, grade, info, revisions
from coverengine.params import Registry, resolve_model

from coverapi.cover_file import cover_lock, write_cover

# Files a model folder may hold, by step; the web app offers these for viewing and download.
STEP_FILES = {
    "import": ["model.glb", "model.json", "parts.json"],
    "hull": ["hull.glb", "hull.json", "preview.glb"],
    "cut": ["panels.glb", "panels.json", "seams.auto.json"],
    "flatten": ["pattern.json", "pattern.dxf", "pattern.svg", "pattern-stretch.svg", "sizes.pdf"],
    "export": ["finished.json", "cut.dxf", "cut.svg", "cutting-list.pdf"],
}
STEPS = list(STEP_FILES)
EXTRA_FILES = [
    "cover.json",
    "seams.json",
    "pattern.prev.json",
    "plan.png",
    "cover.png",
    "product.jpg",
    "proposals.json",
    "ai_review.json",
    "reference.pdf",
    "reference.png",
    "reference.json",
    "kind.json",
    "audit.json",
    "balloons.glb",
    "chairs.glb",
    "rain.json",
    "rain.glb",
    "rain.png",
    "drape.json",
    "drape.glb",
    "drape.bin",
    "drape.png",
    "drape_rain.json",
    "drape_rain.glb",
    "drape_rain.png",
    "audit.png",
    "vents.json",
    "zippers.json",
    "checklist.pdf",
]
ALLOWED = {f for files in STEP_FILES.values() for f in files} | set(EXTRA_FILES)
MEDIA = {
    ".glb": "model/gltf-binary",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
    ".dxf": "application/dxf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".bin": "application/octet-stream",
}
UPLOAD_SUFFIXES = {".step", ".stp", ".iges", ".igs", ".stl", ".obj", ".ply", ".glb", ".gltf"}


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", Path(name).stem.lower()).strip("-")
    return s or "model"


# Brief summaries by model id, with the file stamp they were made from.
_BRIEF: dict[str, tuple[tuple[Any, ...], dict[str, Any]]] = {}


def _stamp(d: Path) -> tuple[Any, ...]:
    """Changes whenever a file of the model is written, added or removed."""
    out = []
    for f in sorted(ALLOWED):
        try:
            st = (d / f).stat()
            out.append((f, st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            continue
    return tuple(out)


@dataclass
class Store:
    root: Path

    @property
    def models(self) -> Path:
        return self.root / "models"

    @property
    def uploads(self) -> Path:
        return self.root / "uploads"

    @property
    def jobs(self) -> Path:
        return self.root / "jobs"

    @property
    def batches(self) -> Path:
        return self.root / "batches"

    def ensure(self) -> None:
        for d in (self.models, self.uploads, self.jobs, self.batches):
            d.mkdir(parents=True, exist_ok=True)

    def model_dir(self, model_id: str) -> Path:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", model_id):
            raise KeyError(model_id)
        return self.models / model_id

    def new_id(self, name: str) -> str:
        base = slug(name)
        model_id, n = base, 2
        while (self.models / model_id).exists() or (self.uploads / model_id).exists():
            model_id, n = f"{base}-{n}", n + 1
        return model_id

    def list_models(self) -> list[dict[str, Any]]:
        """Every model's brief summary. A summary is kept until one of the model's files
        changes (the list has hundreds of models; reading them all took seconds)."""
        if not self.models.is_dir():
            return []
        out = []
        for d in sorted(p for p in self.models.iterdir() if p.is_dir()):
            if _zip_set(d):  # a zip set is its members, not a cover of its own (ADR-169)
                continue
            key = _stamp(d)
            hit = _BRIEF.get(d.name)
            if hit is None or hit[0] != key:
                hit = (key, self.summary(d.name, brief=True))
                _BRIEF[d.name] = hit
            out.append(hit[1])
        return out

    def summary(self, model_id: str, brief: bool = False) -> dict[str, Any]:
        d = self.model_dir(model_id)
        if not d.is_dir():
            raise KeyError(model_id)
        files = sorted(f for f in ALLOWED if f != "zippers.json" and (d / f).is_file())
        # made when they are opened (ADR-080)
        if "pattern.json" in files and "sizes.pdf" not in files:
            files = sorted([*files, "sizes.pdf"])
        if "finished.json" in files and "vents.json" not in files:
            files = sorted([*files, "vents.json"])
        if "finished.json" in files and "pattern.json" in files and "checklist.pdf" not in files:
            files = sorted([*files, "checklist.pdf"])
        done = [s for s in STEPS if all((d / f).is_file() for f in STEP_FILES[s][:1])]
        out: dict[str, Any] = {"id": model_id, "steps_done": done, "files": files}
        out.update(info(d))
        model = _read(d / "model.json")
        if model:
            out["size_mm"] = model.get("size_mm")
            out["source"] = (model.get("source") or {}).get("file")
        pattern = _read(d / "pattern.json")
        if pattern:
            out["panels"] = pattern["summary"]["panels"]
            out["max_stretch_pct"] = pattern["summary"]["max_stretch_pct"]
        warnings: list[str] = []
        for name in ("hull.json", "panels.json", "pattern.json", "finished.json"):
            warnings += (_read(d / name) or {}).get("warnings", [])
        out["warnings"] = warnings
        out["kind"] = _read(d / "kind.json")
        g = grade(d)
        out["grade"], out["reasons"] = g["grade"], g.get("reasons", [])
        out["roll_length_mm"] = g.get("roll_length_mm")
        if brief:
            return out
        hull = _read(d / "hull.json")
        panels = _read(d / "panels.json")
        finished = _read(d / "finished.json")
        # each open side's zipper in 3D (ADR-180): listed for an export with open sides only
        # (made when opened; one left from before its open sides went is not offered)
        if finished and finished.get("openings"):
            out["files"] = files = sorted({*files, "zippers.json"})
        out["model"] = model
        out["hull"] = (
            {k: hull[k] for k in ("area_m2", "hem", "drainage", "support")} if hull else None
        )
        if panels:
            out["cut"] = {
                "panels": panels["panels"],
                "seams": panels["seams"],
                "hem_length_mm": panels["hem_length_mm"],
                "skirt_height_mm": panels.get("skirt_height_mm"),
            }
        if pattern:
            out["pattern"] = {
                "summary": pattern["summary"],
                "panels": [
                    {
                        k: p[k]
                        for k in (
                            "id",
                            "name",
                            "flat_width_mm",
                            "flat_length_mm",
                            "stretch",
                            "fits_roll",
                        )
                    }
                    for p in pattern["panels"]
                ],
                "parameter_hash": pattern["parameter_hash"],
            }
        if finished:
            out["finished"] = {
                "pieces": [
                    {k: p[k] for k in ("id", "name", "quantity", "size_mm", "area_m2", "note")}
                    for p in finished["pieces"]
                ],
                "sheet": finished.get("sheet"),
            }
        out["diff"] = compare_files(d / "pattern.prev.json", d / "pattern.json")
        out["revisions"] = revisions(d)
        return out

    def parameters(self, model_id: str, trial: dict[str, Any] | None = None) -> dict[str, Any]:
        eff = resolve_model(self.model_dir(model_id), trial)
        return {"values": eff.flat(), "sources": eff.sources()}

    def save_parameters(self, model_id: str, values: dict[str, Any]) -> dict[str, Any]:
        """Write the model's own settings to `cover.json` (only keys that differ from the
        default), keeping everything else in that file."""
        d = self.model_dir(model_id)
        registry = Registry.load()
        clean: dict[str, Any] = {}
        for key, value in values.items():
            clean[key] = registry.coerce(key, value, "web")
        path = d / "cover.json"
        tree: dict[str, Any] = {}
        for key, v in sorted(clean.items()):
            node = tree
            *parents, leaf = key.split(".")
            for part in parents:
                node = node.setdefault(part, {})
            node[leaf] = v
        # read, changed and written whole under the cover's lock (coverapi/cover_file.py), so
        # a zip-group or open-sides save at the same moment is never lost (ADR-169)
        with cover_lock(d):
            doc = _read(path) or {"format_version": 1, "model_id": model_id}  # broken: raises
            doc["parameters"] = tree
            write_cover(path, doc)
        return self.parameters(model_id)


def _zip_set(d: Path) -> bool:
    """An arrangement whose members keep their own covers (kind zip, ADR-169)."""
    if not d.name.startswith("arr-") or (d / "cover.json").is_file():
        return False
    doc = _read(d / "arrangement.json") if (d / "arrangement.json").is_file() else None
    return bool(doc and doc.get("kind") == "zip")


def _read(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def registry_specs() -> list[dict[str, Any]]:
    registry = Registry.load()
    return [
        {
            "key": s.key,
            "group": s.key.split(".")[0],
            "default": s.default,
            "kind": s.kind,
            "choices": list(s.choices) if s.choices else None,
            "comment": s.comment,
            "to_confirm": s.to_confirm,
            "server_only": s.server_only,
        }
        for s in registry.specs.values()
    ]


def key_sizes(model_dir: Path) -> list[dict[str, Any]]:
    """The calculated cover's main sizes (as on page 2 of sizes.pdf), for the comparison with
    the owner's drawing."""
    from coverengine.export.drawing import key_sizes as rows
    from coverengine.export.drawing import load_cover, measure

    pattern = model_dir / "pattern.json"
    if not pattern.is_file():
        return []
    doc = json.loads(pattern.read_text(encoding="utf-8"))
    cover = load_cover(model_dir, doc, resolve_model(model_dir))
    out = []
    for label, key in rows(cover):
        value = measure(cover, key)
        if value is not None:
            out.append({"label": label, "mm": round(value, 1)})
    return out
