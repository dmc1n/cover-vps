"""Picture decoding off the event loop (security audit 9 Dec 2026).

The app is one uvicorn process with one event loop. A highly compressed picture of a few tens
of KB can decode to tens of megapixels and hold the loop for about a second, so every other
request (shop, checkout, B2B, agents, studio) waits. Upload routes decode through `off_loop`:
in a worker thread, at most `DECODES` at a time across the process.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any

import anyio
import anyio.to_thread

DECODES = 2  # param-ok: concurrency of picture decoding, process-wide
_limiter: anyio.CapacityLimiter | None = None


def _limit() -> anyio.CapacityLimiter:
    global _limiter
    if _limiter is None:  # made inside the running loop, on first use
        _limiter = anyio.CapacityLimiter(DECODES)
    return _limiter


async def off_loop[T](fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """`fn(*args, **kwargs)` in a worker thread, at most DECODES at once."""
    return await anyio.to_thread.run_sync(functools.partial(fn, *args, **kwargs),
                                          limiter=_limit())  # fmt: skip
