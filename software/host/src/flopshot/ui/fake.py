"""A fake ``CaptureApp`` for the UI tests, and stand-ins for the milestone 4 contract names.

The UI code uses the names of the milestone 4 contract between the UI and the core directly,
for example ``commands.Ready()``. Until the core branch (m4-core) is merged, some of these
names do not exist in ``flopshot.core.commands`` and ``flopshot.core.outputs``.
``install_stand_ins()`` adds the missing names to these modules, with the fields of the
contract. It never replaces a name that exists. Only the tests call it; the app never does.

``ArmState`` of this module has all the fields of the contract. The core has an older
``ArmState`` until the merge; the UI dispatches the outputs by their class name, so the fake
app can emit this one.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Literal

import numpy as np

# ---------------------------------------------------------------- command stand-ins


@dataclass(frozen=True, slots=True)
class Ready:
    """Key R or the Ready button."""


@dataclass(frozen=True, slots=True)
class UserActivity:
    """Before each key and button of the main window."""


@dataclass(frozen=True, slots=True)
class Stop:
    """Key Esc or the Stop button."""


@dataclass(frozen=True, slots=True)
class SetArmTime:
    seconds: int


@dataclass(frozen=True, slots=True)
class BenchArm:
    seconds: int
    confirmed: bool


@dataclass(frozen=True, slots=True)
class AcknowledgeFault:
    """The user closed the fault window."""


@dataclass(frozen=True, slots=True)
class SetPreview:
    open: bool


@dataclass(frozen=True, slots=True)
class ReadSettings:
    """``get``."""


@dataclass(frozen=True, slots=True)
class ChangeSetting:
    name: str
    value: int | float | str


@dataclass(frozen=True, slots=True)
class SetCameraControls:
    camera: Literal["a", "b"]
    controls: dict[str, float]


@dataclass(frozen=True, slots=True)
class Reconnect:
    target: Literal["controller", "a", "b"]


# ---------------------------------------------------------------- output stand-ins


@dataclass(frozen=True, slots=True)
class ArmState:
    """``ArmState`` with the fields of the contract (section 3)."""

    t_ns: int
    armed: bool
    text: str
    state: str = "idle"
    arm_end_ns: int | None = None
    auto_end_ns: int | None = None
    can_arm: bool = False
    reason: str = ""


@dataclass(frozen=True, slots=True)
class FaultRaised:
    t_ns: int
    text: str
    power_off: bool


@dataclass(frozen=True, slots=True)
class FaultCleared:
    t_ns: int


@dataclass(frozen=True, slots=True)
class ControllerSettings:
    t_ns: int
    values: dict[str, object]
    ranges: dict[str, Any]
    text: str


@dataclass(frozen=True, slots=True)
class SessionCountsEvent:
    t_ns: int
    passes_in_a_row: int
    radar_start_percent: float | None
    false_trigger_count: int
    shots: int
    missed: int


COMMAND_STAND_INS: tuple[type, ...] = (
    Ready,
    UserActivity,
    Stop,
    SetArmTime,
    BenchArm,
    AcknowledgeFault,
    SetPreview,
    ReadSettings,
    ChangeSetting,
    SetCameraControls,
    Reconnect,
)
OUTPUT_STAND_INS: tuple[type, ...] = (
    FaultRaised,
    FaultCleared,
    ControllerSettings,
    SessionCountsEvent,
)


def _install(module: ModuleType, classes: Sequence[type]) -> list[str]:
    added = []
    for cls in classes:
        if not hasattr(module, cls.__name__):
            setattr(module, cls.__name__, cls)
            added.append(cls.__name__)
    return added


def install_stand_ins() -> list[str]:
    """Add the missing contract names to the core modules. Returns the names it added."""
    from flopshot.core import commands, outputs

    return _install(commands, COMMAND_STAND_INS) + _install(outputs, OUTPUT_STAND_INS)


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
) -> Any:
    """A complete ``ShotRecord`` with images, radar data and checks (no file is written)."""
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
        "flash": {"count": 3, "width_us": 12, "period_us": 1500, "delay_us": 200},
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
