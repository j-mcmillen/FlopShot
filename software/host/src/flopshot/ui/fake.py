"""A fake ``CaptureApp`` for the UI tests, and synthetic records.

The UI code and the tests use the real commands and outputs of the core
(``flopshot.core.commands``, ``flopshot.core.outputs``). The fake app only records the
commands, and the test emits the outputs with ``FakeApp.emit``.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

# A normal import: the UI import rules (tests/test_core_safety.py) permit flopshot.storage.
from flopshot.storage.fields import FLASH_KEY

# ---------------------------------------------------------------- outputs of m4-fix-core
#
# The two outputs below have the shape of the interface change of milestone 4 (fixes): the
# core branch m4-fix-core makes them. The bridge sends an output to its signal by the class
# name, thus the UI tests can use these classes until the merge. After the merge, the tests
# can use flopshot.core.outputs; these classes stay valid test doubles.


@dataclass(frozen=True, slots=True)
class SessionCountsEvent:
    """The counts of critical path stage 3 (the session row, design 10.1)."""

    t_ns: int
    ball_images_in_a_row: int
    first_trigger_complete: int
    attempts_in_window: int
    false_trigger_count: int
    attempts: int
    missed: int


@dataclass(frozen=True, slots=True)
class ArmState:
    """``flopshot.core.outputs.ArmState`` with the appended field ``unconfirmed``."""

    t_ns: int
    armed: bool
    text: str
    state: str = "idle"
    arm_end_ns: int | None = None
    auto_end_ns: int | None = None
    can_arm: bool = False
    reason: str = ""
    arm_time_s: int | None = None
    unconfirmed: bool = False


# ---------------------------------------------------------------- the fake app


class FakeClock:
    """The app clock of the fake: a time that the test sets (ns)."""

    def __init__(self, now_ns: int = 1_000_000_000_000) -> None:
        self.value = now_ns

    def now_ns(self) -> int:
        return self.value

    def advance(self, seconds: float) -> int:
        self.value += round(seconds * 1e9)
        return self.value


class FakeApp:
    """Records the commands; the test emits the outputs with ``emit``.

    ``emit`` calls the listeners in the calling thread, as the core does in its thread.
    """

    def __init__(
        self,
        params: Any,
        listeners: Sequence[Callable[[object], None]] = (),
        *,
        fail_start: str | None = None,
        start_delay_s: float = 0.0,
        clock: FakeClock | None = None,
    ) -> None:
        self.params = params
        self.listeners = list(listeners)
        self.session: Any = None
        self.clock = clock or FakeClock()
        self.commands: list[Any] = []
        self.end_errors: list[str] = []
        self.started = threading.Event()
        self.ended = threading.Event()
        self.frames: dict[str, Any] = {}
        self.settings: dict[str, dict[str, Any]] = {
            "a": {"exposure": -8.0, "gain": 0.0, "width": 1280, "height": 800},
            "b": {"exposure": -8.0, "gain": 0.0, "width": 1280, "height": 800},
        }
        self._fail_start = fail_start
        self._start_delay_s = start_delay_s

    def start(self) -> None:
        if self._start_delay_s:
            time.sleep(self._start_delay_s)
        if self._fail_start is not None:
            raise RuntimeError(self._fail_start)
        name = getattr(self.params, "name", "session")
        self.session = SimpleNamespace(folder=Path("fake") / str(name))
        self.started.set()

    def end(self, timeout: float = 60.0) -> Any:
        self.ended.set()
        counts = SimpleNamespace(to_json=lambda: {"records": len(self.commands)})
        return SimpleNamespace(counts=counts)

    def command(self, command: Any) -> None:
        if self.session is None:
            raise RuntimeError("the session is not started")
        self.commands.append(command)

    def latest_frame(self, camera: str) -> Any:
        return self.frames.get(camera)

    def camera_settings(self, camera: str) -> dict[str, Any]:
        return dict(self.settings.get(camera, {}))

    def emit(self, event: object) -> None:
        for listener in self.listeners:
            listener(event)

    def command_names(self) -> list[str]:
        return [type(c).__name__ for c in self.commands]


@dataclass
class FakeFactory:
    """An ``AppFactory`` that makes ``FakeApp`` objects and keeps them."""

    fail_start: str | None = None
    start_delay_s: float = 0.0
    clock: FakeClock = field(default_factory=FakeClock)
    apps: list[FakeApp] = field(default_factory=list)

    def __call__(self, params: Any, listeners: Sequence[Callable[[object], None]]) -> FakeApp:
        app = FakeApp(
            params,
            listeners,
            fail_start=self.fail_start,
            start_delay_s=self.start_delay_s,
            clock=self.clock,
        )
        self.apps.append(app)
        return app

    @property
    def app(self) -> FakeApp:
        return self.apps[-1]


# ---------------------------------------------------------------- synthetic records


def synthetic_image(width: int = 640, height: int = 400, y: int = 200) -> np.ndarray:
    """A grey image with three bright balls, as the test cameras give."""
    image = np.full((height, width), 18, dtype=np.uint8)
    yy, xx = np.mgrid[0:height, 0:width]
    for x in (width * 3 // 10, width // 2, width * 7 // 10):
        image[(xx - x) ** 2 + (yy - y) ** 2 <= 14**2] = 230
    return image


def _check(name: str, ok: bool, required: bool, text: str, value: Any = None) -> dict[str, Any]:
    return {"name": name, "pass": ok, "required": required, "value": value, "text": text}


def make_shot_record(
    number: int,
    *,
    verdict: str = "pass",
    trigger: str = "radar",
    with_images: bool = True,
    club: str | None = "7i",
    ball: str | None = "normal",
    player: str | None = "Justin",
    tee: dict[str, Any] | None = None,
) -> Any:
    """A complete ``ShotRecord`` with images, radar data and checks (no file is written).

    ``tee``: the optional ``tee`` object of the record (tee watcher, contract section 3.1),
    kept as an unknown field of the format (``extra``), as the reader of this version does."""
    from flopshot.storage.model import (
        AppInfo,
        CameraRecord,
        ControllerInfo,
        FrameRecord,
        Labels,
        RadarInfo,
        ShotRecord,
    )

    t0 = 41_203_311
    fs, n = 48_000, 7_200
    first = t0 - 50_000
    k = np.arange(n)
    rng = np.random.default_rng(number)
    burst = np.exp(-(((k - 2400) / 300.0) ** 2)) * 2_000_000
    q = (np.sin(k * 0.3) * burst + rng.normal(0, 20_000, n)).astype(np.int32)
    i = (np.cos(k * 0.3) * burst + rng.normal(0, 20_000, n)).astype(np.int32)
    flashes = [t0 + 2120, t0 + 3620, t0 + 5120]
    frame_ok = verdict == "pass"
    cameras = {}
    for cam, y in (("a", 190), ("b", 210)):
        missing = cam == "b" and not frame_ok
        image = synthetic_image(y=y) if with_images and not missing else None
        frame = FrameRecord(
            0,
            "missing" if missing else "ok",
            None if missing else "png-gray8",
            640,
            400,
            t0 + 31,
            None,
            flashes,
            error="no frame in the time limit" if missing else None,
            image=image,
        )
        cameras[cam] = CameraRecord("missing" if missing else "ok", None, [frame])
    results = [
        _check("frame_a", True, True, "frame 0: ok"),
        _check("frame_b", frame_ok, True, "frame 0: ok" if frame_ok else "frame 0: missing"),
        _check("flash_count", True, True, "3 flashes, 3 expected"),
        _check("flashes_in_exposure", True, True, "the flashes are in the exposure"),
        _check("radar_data", True, True, "16 of 16 chunks"),
        _check("trigger_source", True, False, f"trigger: {trigger}", trigger),
        _check("ball_seen_a", True, False, "3 positions"),
        _check("ball_seen_b", frame_ok, False, "3 positions" if frame_ok else "no frame"),
        _check("impact_time", True, False, "mic time 6420 us after the trigger", 6420),
    ]
    controller_record = {
        "t": "shot",
        "id": number,
        "trigger": trigger,
        "trigger_us": t0,
        "radar_us": t0 if trigger == "radar" else None,
        "mic_us": t0 + 6420,
        "camera_us": t0 + 31,
        "camera_trigger_us": [t0 + 31],
        "flash_us": flashes,
        FLASH_KEY: {"count": 3, "width_us": 12, "period_us": 1500, "delay_us": 200},
    }
    return ShotRecord(
        number=number,
        session_id="fake",
        created_utc="2026-12-20T19:30:35.826767Z",
        app=AppInfo("0.1.0"),
        controller=ControllerInfo("0.4.0", 2, 1, 1234, number),
        trigger=trigger,
        clock=None,
        controller_record=controller_record,
        cameras=cameras,
        radar=RadarInfo(
            "ok",
            fs,
            first,
            n,
            0,
            16,
            16,
            first,
            [1.0 + 8.0 * float(np.exp(-(((b - 10) / 2.0) ** 2))) for b in range(30)],
            np.stack([q, i], axis=1),
        ),
        checks={"version": 1, "verdict": verdict, "results": results},
        labels=Labels(club=club, ball=ball, player=player),
        extra={} if tee is None else {"tee": dict(tee)},
    )


def make_missed_record(number: int, *, status: str = "ok") -> Any:
    """A ``MissedRecord`` with 2 s of radar data and detector values."""
    from flopshot.storage.model import (
        AppInfo,
        ControllerInfo,
        DetectorInfo,
        Labels,
        MissedRecord,
        RadarInfo,
    )

    fs, n = 48_000, 96_000
    first = 10_000_000
    rng = np.random.default_rng(number)
    samples = rng.normal(0, 30_000, (n, 2)).astype(np.int32)
    det = np.abs(rng.normal(1.0, 0.3, 400)).astype(np.float32)
    return MissedRecord(
        number=number,
        session_id="fake",
        created_utc="2026-12-20T19:31:02.000000Z",
        app=AppInfo("0.1.0"),
        controller=ControllerInfo("0.4.0", 2, 1, 1234, None),
        clock=None,
        press_utc="2026-12-20T19:31:00.000000Z",
        dump_record={"t": "dump", "dump": 1, "cmd_us": first + 2_000_000, "mic_us": []},
        radar=RadarInfo("ok", fs, first, n, 0, 214, 214, samples=samples),
        detector=DetectorInfo(5000, first, 400, det),
        status=status,
        labels=Labels(club="7i", ball="normal", player="Justin"),
    )


def completed(record: Any, t_ns: int = 0) -> Any:
    """The ``RecordCompleted`` output of a record, as the core makes it."""
    from flopshot.core.outputs import RecordCompleted

    if record.kind == "missed":
        return RecordCompleted(t_ns, record.number, "missed", None, (), None, record.status, record)
    checks = record.checks or {}
    failed = tuple(
        r["name"] for r in checks.get("results", []) if r.get("required") and not r.get("pass")
    )
    return RecordCompleted(
        t_ns, record.number, "shot", record.verdict, failed, checks, None, record
    )


# ---------------------------------------------------------------- tee watcher (issues #53, #54)


def tee_status(
    state: str = "no_ball",
    *,
    t: float = 0.0,
    hint: str = "",
    dx_mm: float | None = None,
    dy_mm: float | None = None,
    still_for_s: float = 0.0,
) -> Any:
    """A ``TeeStatus`` of the detector without camera views."""
    from flopshot.teewatch.types import TeeStatus

    return TeeStatus(t, state, {}, dx_mm, dy_mm, still_for_s, hint)  # type: ignore[arg-type]


def tee_event(
    state: str | None = "no_ball",
    *,
    t_ns: int = 0,
    enabled: bool = True,
    reason: str = "",
    gate: str | None = "closed",
    watch: bool = True,
    lit: bool = True,
    flash_ok: bool | None = True,
    hint: str = "",
    still_for_s: float = 0.0,
    config: Any = None,
    config_enabled: bool = False,
) -> Any:
    """A ``TeeEvent`` as the core sends it. ``state`` None: no detector status yet.
    ``config``: the tee watcher settings that the core uses (None: not reported)."""
    from flopshot.core.outputs import TeeEvent

    status = None if state is None else tee_status(state, hint=hint, still_for_s=still_for_s)
    return TeeEvent(
        t_ns,
        enabled,
        reason,
        status,
        gate,  # type: ignore[arg-type]
        watch,
        lit,
        flash_ok,
        config,
        config_enabled,
    )


def tee_result(
    gone: str | None = "gone", reason: str = "No ball in the zone in 10 frames"
) -> dict[str, Any]:
    """The ``tee`` object of a record (contract section 3.1)."""
    return {
        "gate": "open",
        "lit": True,
        "ready_dx_mm": -3.2,
        "ready_dy_mm": 1.0,
        "still_s": 1.4,
        "gone": gone,
        "gone_reason": reason if gone is not None else None,
        "gone_frames": 10 if gone is not None else 0,
    }
