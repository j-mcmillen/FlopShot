"""TEMPORARY measurement for issue #540: the pauses of the process during the end-to-end tests.
It is removed before the pull request is ready."""

from __future__ import annotations

import collections
import json
import os
import sys
import threading
import time
import warnings
from typing import Any

import pytest

from flopshot.core import core as cm
from flopshot.sim import stream as st

pauses: list[Any] = []
late: list[float] = []
lost: list[Any] = []
slow: list[Any] = []


def _top() -> list[str]:
    out = []
    for tid, f in sys._current_frames().items():
        if tid == threading.get_ident():
            continue
        name = f"{os.path.basename(f.f_code.co_filename)}:{f.f_lineno}"
        b = f.f_back
        if b is not None:
            name += f"<{os.path.basename(b.f_code.co_filename)}:{b.f_lineno}"
        if "threading.py" not in name.split("<")[0]:
            out.append(name)
    return out


def _spin() -> None:
    while True:
        t, c = time.perf_counter(), time.process_time()
        time.sleep(0.001)
        x = time.perf_counter() - t
        if x > 0.03:
            pauses.append((round(x * 1000), round((time.process_time() - c) * 1000), _top()))


_image = st.StreamScene.image


def image(self: Any, index: int, t_ns: int = 0) -> Any:
    now = time.perf_counter_ns()
    result = _image(self, index, t_ns)
    if t_ns:
        late.append((now - t_ns) / 1e6)
        opens = t_ns - self.shutters.delay_us * 1000
        done = self.__dict__.setdefault("_done", collections.deque(maxlen=400))
        done.append((opens, opens + self.shutters.exposure_us * 1000))
    return result


def _wrap(name: str) -> None:
    f = getattr(st.StreamScene, name)

    def g(self: Any, ns: Any) -> None:
        f(self, ns)
        times = [ns] if isinstance(ns, int) else ns
        done = list(self.__dict__.get("_done", ()))
        n = sum(any(o <= t <= c for o, c in done) for t in times)
        if n:
            lost.append((name, n, len(times)))

    setattr(st.StreamScene, name, g)


st.StreamScene.image = image  # type: ignore[method-assign]
_wrap("add_calibration")
_wrap("add_watch")
_dispatch = cm.Core._dispatch


def dispatch(self: Any, item: Any) -> None:
    t = time.perf_counter()
    try:
        _dispatch(self, item)
    finally:
        x = time.perf_counter() - t
        if x > 0.05:
            slow.append((type(item).__name__, round(x * 1000)))


cm.Core._dispatch = dispatch  # type: ignore[method-assign]
threading.Thread(target=_spin, daemon=True).start()


@pytest.fixture(autouse=True)
def stall_report(request: pytest.FixtureRequest) -> Any:
    for x in (pauses, late, lost, slow):
        x.clear()
    t = time.perf_counter()
    yield
    if late:
        q = sorted(late)
        r = {
            "test": request.node.name,
            "s": round(time.perf_counter() - t, 1),
            "frames": len(q),
            "late_ms_50_99_max": [round(q[int(p * (len(q) - 1))], 1) for p in (0.5, 0.99, 1)],
            "pauses_over_30": len(pauses),
            "worst_ms_cpu_threads": sorted(pauses, reverse=True, key=lambda p: p[0])[:4],
            "lost_light": lost[:6],
            "slow_core": slow[:6],
        }
        warnings.warn("STALL " + json.dumps(r), stacklevel=1)
