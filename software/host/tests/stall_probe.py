"""TEMPORARY measurement for issue #540: the pauses of the process during the end-to-end tests.
It is removed before the pull request is ready."""

from __future__ import annotations

import collections
import ctypes
import faulthandler
import gc
import json
import os
import sys
import tempfile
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


def _unused_top() -> list[str]:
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


collections_ms: list[Any] = []
_gc_start = [0.0]


def _gc(phase: str, info: dict[str, int]) -> None:
    if phase == "start":
        _gc_start[0] = time.perf_counter()
        return
    x = time.perf_counter() - _gc_start[0]
    if x > 0.02:
        name = threading.current_thread().name
        collections_ms.append((info["generation"], round(x * 1000), name))


gc.callbacks.append(_gc)


def _thread_ms() -> dict[str, float]:
    """The processor time of each Python thread (Windows only)."""
    out: dict[str, float] = {}
    if sys.platform != "win32":
        return out
    k = ctypes.windll.kernel32
    k.OpenThread.restype = ctypes.c_void_p
    for t in threading.enumerate():
        h = k.OpenThread(0x0800, False, t.native_id)
        if not h:
            continue
        v = [ctypes.c_ulonglong() for _ in range(4)]
        k.GetThreadTimes(ctypes.c_void_p(h), *[ctypes.byref(x) for x in v])
        k.CloseHandle(ctypes.c_void_p(h))
        out[t.name] = out.get(t.name, 0.0) + (v[2].value + v[3].value) / 1e4
    return out


_dump = tempfile.TemporaryFile("w+")  # noqa: SIM115
stacks: list[str] = []


def _spin() -> None:
    n, before = 0, _thread_ms()
    while True:
        # Without the GIL: the stacks 60 ms after the last turn of this loop.
        faulthandler.dump_traceback_later(0.06, file=_dump, exit=False)
        t, c = time.perf_counter(), time.process_time()
        time.sleep(0.001)
        x = time.perf_counter() - t
        if x > 0.03:
            cpu = round((time.process_time() - c) * 1000)
            now = _thread_ms()
            used = {k: round(v - before.get(k, 0)) for k, v in now.items()}
            pauses.append((round(x * 1000), cpu, {k: v for k, v in used.items() if v > 9}))
            faulthandler.cancel_dump_traceback_later()
            _dump.seek(0)
            stacks.append(f"PAUSE {round(x * 1000)}\n" + _dump.read())
            _dump.seek(0)
            _dump.truncate()
        n += 1
        if n % 20 == 0 or x > 0.03:
            before = _thread_ms()


def _short(dump: str) -> str:
    """The threads that do not wait: the 7 newest frames."""
    idle = ("threading.py", "jobs.py", "server.py", "socket.py", "linklog.py", "output.py")
    out = [dump.split("\n", 1)[0]]
    for part in dump.split("\n\n"):
        frames = [ln.strip() for ln in part.split("\n") if ln.strip().startswith("File")]
        if not frames or "stall_probe" in frames[0]:
            continue
        names = []
        for f in frames[:7]:
            path, line, func = f.split(", ", 1)[0], f.split("line ")[1].split(" ")[0], f[-30:]
            names.append(f"{os.path.basename(path[6:-1])}:{line} {func.split(' in ')[-1]}")
        if not names[0].startswith(idle):
            out.append(" < ".join(names))
    return "\n    ".join(out)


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
    # A/B of the switch interval: an odd number has the 5 ms of Python.
    from flopshot.core import app as _app

    n = getattr(getattr(request.node, "callspec", None), "params", {}).get("_n", 0)
    _app.STREAM_SWITCH_S = 0.005 if n % 2 else 0.0005
    print("SWITCH", n, _app.STREAM_SWITCH_S)
    for x in (pauses, late, lost, slow, collections_ms, stacks):
        x.clear()
    t = time.perf_counter()
    yield
    if late:
        q = sorted(late)
        r = {
            "switch": _app.STREAM_SWITCH_S, "test": request.node.name,
            "s": round(time.perf_counter() - t, 1),
            "frames": len(q),
            "late_ms_50_99_max": [round(q[int(p * (len(q) - 1))], 1) for p in (0.5, 0.99, 1)],
            "pauses_over_30": len(pauses),
            "worst_ms_cpu_threads": sorted(pauses, reverse=True, key=lambda p: p[0])[:4],
            "gc": collections_ms[:12],
            "objects": len(gc.get_objects()),
            "lost_light": lost[:6],
            "slow_core": slow[:6],
        }
        big = sorted(stacks, key=lambda d: -int(d.split()[1]))[:3]
        text = "\n  ".join(_short(d) for d in big)
        warnings.warn("STALL " + json.dumps(r) + "\n  " + text, stacklevel=1)
