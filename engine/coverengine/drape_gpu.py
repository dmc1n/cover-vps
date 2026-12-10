"""The Style3D drape on a GPU on demand (Modal; ADR-069). The same solver as drape_style3d.run,
in a container with CUDA: this server prepares the cloth (the flat pieces, a CPU job of seconds)
and the furniture, Modal runs the fall on an NVIDIA GPU and sends the frames back; measuring, the
rain and the AI's verdict stay here. Billed per second, nothing when idle; MODAL_TOKEN_ID and
MODAL_TOKEN_SECRET in deploy/.env. Many models run side by side (`run_many`), one GPU each.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import trimesh

from coverengine.params import EffectiveParams

APP = "cover-drape"
PKG = __import__("pathlib").Path(__file__).resolve().parent  # this package, shipped as files
GPU = "L4"  # param-ok: NVIDIA L4 (24 GB), the price/speed sweet spot for a sofa cover
# when no L4 is free, the first free of these: an L4 queue took 5 to 23 minutes before a drape
# started (1 Dec 2026: 293 s, 441 s; Sorrento chaise 16 Nov: about 1370 s), the fall itself 5-7
# (ADR-162). A10 about the L4's speed and price; L40S faster, about twice the price per second
GPUS = [GPU, "A10G", "L40S"]  # param-ok: Modal's GPU types, in order of preference
TIMEOUT_S = 3600  # param-ok: an hour at most per model
# Warp compiles Newton's CUDA kernels on a container's first frame (about a minute, measured
# 1 Dec 2026); kept in a Modal volume, the next container loads them instead (ADR-162)
KERNEL_CACHE = "cover-drape-warp-kernels"
KERNEL_DIR = "/cache/warp"


def _process_start() -> float | None:
    """When this container's process started (its clock): the queue for a GPU and the start of
    the container lie before it, loading the input after it. None where /proc cannot say."""
    import os

    try:
        with open("/proc/stat", encoding="ascii") as fh:
            boot = next(float(x.split()[1]) for x in fh if x.startswith("btime"))
        with open("/proc/self/stat", encoding="ascii") as fh:
            ticks = int(fh.read().rsplit(")", 1)[1].split()[19])  # param-ok: field 22, start
        return boot + ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, StopIteration):
        return None


def configured() -> bool:
    """Modal's keys: from the environment, or the secrets file (`env_file()`: deploy/.env or
    COVER_ENV_FILE, as the AI's key; ADR-182). Put into the environment, where Modal looks."""
    import os

    from coverengine.params.registry import env_file

    names = ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET")
    env = env_file()
    if not all(os.environ.get(n) for n in names) and os.access(env, os.R_OK) and env.is_file():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() in names and v.strip():
                os.environ.setdefault(k.strip(), v.strip().strip("'\""))
    return all(os.environ.get(n) for n in names)


def _app() -> Any:
    import modal

    image = (
        modal.Image.debian_slim(python_version="3.12")
        .pip_install(
            "numpy==2.5.3",
            "scipy==1.18.1",
            "trimesh==5.1.0",
            "libigl==2.6.3",
            "newton==1.6.0",
            "warp-lang==1.17.0",
            "pyyaml==6.0.3",
            "shapely==2.1.2",
            "ruamel.yaml==0.19.1",
        )  # fmt: skip
        .add_local_dir(str(PKG), remote_path="/root/pkg/coverengine")
    )
    app = modal.App(APP, image=image)
    kernels = modal.Volume.from_name(KERNEL_CACHE, create_if_missing=True)

    @app.function(gpu=GPUS, timeout=TIMEOUT_S, serialized=True, volumes={KERNEL_DIR: kernels})
    def fall(
        cloth: dict[str, Any], meshes: list[tuple[Any, Any]], params: dict[str, Any]
    ) -> dict[str, Any]:
        import time as t

        t_enter = t.time()  # the container runs this input: queue and start-up are behind it
        import sys

        sys.path.insert(0, "/root/pkg")
        import scipy.sparse as sp
        import trimesh as tm
        import warp as wp

        from coverengine import drape_style3d
        from coverengine.drape_gpu import KERNEL_CACHE, KERNEL_DIR, _process_start

        wp.config.kernel_cache_dir = KERNEL_DIR  # before wp.init (in drape_style3d.run)
        from coverengine.drape import Cloth

        n = len(cloth["x"])
        c = Cloth(cloth["x"], cloth["faces"], cloth["piece"], cloth["rest_inv"],
                  cloth["rest_area"], cloth["names"], sp.csr_matrix((n, n)),
                  cloth["flat"])  # fmt: skip

        class Seen(dict):  # type: ignore[type-arg]
            """The values only (the registry stays on the server); which ones were read is
            sent back, for the drape's fingerprint (ADR-162)."""

            def __init__(self, values: dict[str, Any]) -> None:
                super().__init__(values)
                self.read: set[str] = set()

            def __getitem__(self, key: str) -> Any:
                self.read.add(key)
                return super().__getitem__(key)

        lines: list[str] = []
        t0 = t.time()
        values: Any = Seen(params)
        frames, extra = drape_style3d.run(
            c, [tm.Trimesh(v, f, process=False) for v, f in meshes], values, lines.append
        )
        extra["gpu_s"] = round(t.time() - t0, 1)
        extra["params_read"] = sorted(values.read)
        try:
            extra["gpu"] = str(wp.get_cuda_device().name)  # which one of GPUS it got
        except Exception:  # noqa: BLE001 - only for the record
            extra["gpu"] = "?"
        try:
            import modal as md

            md.Volume.from_name(KERNEL_CACHE).commit()  # the kernels for the next container
        except Exception as exc:  # noqa: BLE001 - a cache, never a must
            lines.append(f"kernel cache not kept: {exc}")
        return {"frames": frames, "extra": extra, "log": lines[-12:],
                "t_enter": t_enter, "t_exit": t.time(), "t_process": _process_start()}  # fmt: skip

    return app, fall


def _arrays(c: Any) -> dict[str, Any]:
    """The cloth as plain arrays (the bending matrix is not needed by Style3D)."""
    return {"x": np.asarray(c.x), "faces": np.asarray(c.faces), "piece": np.asarray(c.piece),
            "rest_inv": np.asarray(c.rest_inv), "rest_area": np.asarray(c.rest_area),
            "names": list(c.names), "flat": np.asarray(c.flat)}  # fmt: skip


def _plain(params: EffectiveParams) -> dict[str, Any]:
    return dict(params.flat()) if hasattr(params, "flat") else dict(params)


def run(
    c: Any, colliders: list[trimesh.Trimesh], params: EffectiveParams, log: Any = print
) -> tuple[list[Any], dict[str, Any]]:
    """drape_style3d.run, on a GPU: the frames (mm) and how long it took."""
    return run_many([(c, colliders)], params, log)[0]


def run_many(
    jobs: list[tuple[Any, list[trimesh.Trimesh]]], params: EffectiveParams, log: Any = print
) -> list[tuple[list[Any], dict[str, Any]]]:
    """Every job on a GPU of its own, side by side. Each one's `timing` says where the wall
    time went (ADR-162): starting the app (the image, the package), sending the input, the
    queue and the container's start-up (until it runs the input), Style3D's own phases, and
    the frames coming back. The container's clock is not this server's: a phase that spans
    both (start-up, download) is as exact as the clocks agree (NTP, well under a second)."""
    app, fall = _app()
    plain = _plain(params)
    args = [(_arrays(c), [(np.asarray(m.vertices), np.asarray(m.faces)) for m in ms], plain)
            for c, ms in jobs]  # fmt: skip
    t0 = time.time()
    out = []
    with app.run():
        t_app = time.time()
        calls = []
        for a in args:
            t_send = time.time()
            call = fall.spawn(*a)
            calls.append((call, time.time() - t_send, time.time()))
        t_prev = 0.0
        for call, upload_s, t_sent in calls:
            res = call.get()
            t_got = time.time()
            for line in res["log"]:
                log(f"  gpu: {line}")
            extra = res["extra"]
            extra["engine"] = "style3d-gpu"
            timing = extra.setdefault("timing", {})
            started = res.get("t_process")
            if started and t_sent <= started <= res["t_enter"]:  # the clocks agree enough
                timing.update(queue_s=round(started - t_sent, 1),
                              container_start_s=round(res["t_enter"] - started, 1))  # fmt: skip
            timing.update(
                app_start_s=round(t_app - t0, 1),
                upload_s=round(upload_s, 1),
                queue_startup_s=round(res["t_enter"] - t_sent, 1),
                container_prep_s=round(res["t_exit"] - res["t_enter"] - extra["gpu_s"], 1),
                download_s=round(t_got - max(res["t_exit"], t_prev), 1),
            )  # fmt: skip
            t_prev = t_got
            out.append((res["frames"], extra))
    log(f"{len(jobs)} drape(s) on a GPU ({', '.join(GPUS)}) in {time.time() - t0:.0f} s")
    return out
