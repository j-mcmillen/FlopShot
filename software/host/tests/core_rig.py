"""A test rig for the core without threads: a manual clock, fake link, fake cameras (the real
frame rings of the camera service), a fake writer (with the real writer's ``write_now`` on
request) and manual job runners."""

from __future__ import annotations

import json
from collections.abc import Callable, Container, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.cameras.interface import CameraId, CameraMode, DeviceIdentity, Frame
from flopshot.cameras.ring import FrameRing, RingLimits
from flopshot.cameras.service import FrameExpired
from flopshot.cameras.test_layer import EXPOSURE_UNIT, ReaderFrames
from flopshot.core import outputs as out
from flopshot.core.arm import StopsOut
from flopshot.core.clock import ManualClock
from flopshot.core.config import CoreConfig
from flopshot.core.core import Core, Current
from flopshot.core.jobs import JobDone, ManualJobs
from flopshot.link.client import LineReceived, LinkReady, Reply
from flopshot.link.clock import ClockRelation
from flopshot.link.protocol import Ack, Hello, dumps_record, parse_line
from flopshot.sim import settings as sim_settings
from flopshot.sim.radar import SyntheticRadar
from flopshot.sim.records import ShotRun, shot_records
from flopshot.sim.stream import StreamShutters
from flopshot.storage.disk import GB, Usage
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter, WriteResult

BOOT = 1234567
S = 1_000_000_000  # ns in one second


def make_hello(boot: int = BOOT, fw: str = "0.4.0", proto: int = 2) -> Hello:
    line = dumps_record({"t": "hello", "fw": fw, "proto": proto, "now_us": 1000, "boot": boot})
    item = parse_line(line)
    assert isinstance(item, Hello)
    return item


def shot_head(lines: list[str]) -> dict[str, Any]:
    """The ``shot`` record: the first line of a shot."""
    head = json.loads(lines[0].removeprefix("@"))
    assert head["t"] == "shot"
    return head


def relation(
    boot: int = BOOT, offset_ns: int = 0, measured_ns: int = S, gen: int = 0
) -> ClockRelation:
    """app_ns = controller_us * 1000 + offset_ns."""
    return ClockRelation(offset_ns, 200_000, measured_ns, 8, 8, boot, gen)


def reply(command: str, ok: bool = True, text: str = "", **extra: Any) -> Reply:
    raw = {"t": "ack", "req": 1, "cmd": command.split()[0], "ok": ok, "text": text, **extra}
    ack = parse_line(dumps_record(raw))
    assert isinstance(ack, Ack)
    return Reply(ack, 0, 1)


def ball_image(width: int = 240, height: int = 120) -> np.ndarray:
    """An image with three bright discs at different positions: ``ball_seen`` passes."""
    image = np.full((height, width), 12, dtype=np.uint8)
    yy, xx = np.mgrid[0:height, 0:width]
    for cx in (50, 120, 190):
        image[(xx - cx) ** 2 + (yy - 60) ** 2 <= 12**2] = 240
    return image


class FakeLink:
    """Records each command. ``replies``: command (first word) -> Reply or exception."""

    def __init__(self) -> None:
        self.commands: list[str] = []
        self.replies: dict[str, Any] = {}
        self.settings: dict[str, Any] = sim_settings.default_settings()

    def request(self, command: str, timeout: float | None = None) -> Reply:
        self.commands.append(command)
        word = command.split()[0]
        answer = self.replies.get(command, self.replies.get(word))
        if isinstance(answer, BaseException):
            raise answer
        if answer is not None:
            return answer
        if word == "get":
            return reply("get", settings=dict(self.settings), ranges=sim_settings.ranges())
        if word == "set":
            _, name, value = command.split()
            self.settings[name] = type(self.settings[name])(value)
        return reply(command)


class FakeFrames:
    """The camera services as the core sees them: one real ``FrameRing`` for each camera.

    ``modes``: the mode of each service (the mode that the frames are filed with).
    """

    def __init__(self, modes: dict[CameraId, CameraMode], limits: RingLimits | None = None):
        self.modes = modes
        self.rings: dict[CameraId, FrameRing] = {c: FrameRing(limits) for c in ("a", "b")}
        self.taken: list[tuple[str, int]] = []
        self.is_connected = {"a": True, "b": True}
        self.stopped = False
        self.pixels: dict[CameraId, str | None] = {"a": "8-bit grey", "b": "8-bit grey"}
        self.mode_requests: list[tuple[str, str]] = []
        self.control_requests: list[tuple[str, dict[str, float]]] = []
        # Default -6.0 covers the firmware 0.6.1 8-flash sequence (12 462 us -> min -6).
        self.controls: dict[CameraId, dict[str, Any]] = {
            "a": {"exposure": -6.0, "gain": 0.0},
            "b": {"exposure": -6.0, "gain": 0.0},
        }
        self.exposure_auto: dict[CameraId, bool | None] = {"a": False, "b": False}
        self.exposure_unit: dict[CameraId, str | None] = {
            "a": EXPOSURE_UNIT,
            "b": EXPOSURE_UNIT,
        }
        self.reconnects: list[str] = []

    def push(self, frame: Frame) -> list[Frame]:
        """The camera thread: a new frame. Returns the frames that the memory limit expired."""
        return self.rings[frame.camera].push(frame, self.modes[frame.camera] == "trigger")

    def expire(self, now_ns: int) -> list[Frame]:
        return [f for ring in self.rings.values() for f in ring.expire(now_ns)]

    def take_first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        frame = self.rings[camera].take_first_between(start_ns, end_ns)
        if frame is not None:
            self.taken.append((camera, frame.sequence))
        return frame

    def first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        return self.rings[camera].first_between(start_ns, end_ns)

    def between(self, camera: CameraId, start_ns: int, end_ns: int) -> list[Frame]:
        return self.rings[camera].between(start_ns, end_ns)

    def mode(self, camera: CameraId) -> CameraMode | None:
        return self.modes.get(camera)

    def settings(self, camera: CameraId) -> dict[str, Any] | None:
        out: dict[str, Any] = {
            "mode": self.modes.get(camera),
            "width": 16,
            "height": 8,
            "exposure_auto": self.exposure_auto[camera],
            **self.controls[camera],
            "pixels": self.pixels[camera],
            "format": "GREY",
            "frame_note": None,
        }
        if self.exposure_unit[camera] is not None:
            out["exposure_unit"] = self.exposure_unit[camera]
        return out

    def identity(self, camera: CameraId) -> DeviceIdentity | None:
        return DeviceIdentity(f"test camera {camera}", f"test://{camera}", None)

    def connected(self, camera: CameraId) -> bool:
        return self.is_connected[camera]

    def set_mode(self, camera: CameraId, mode: CameraMode) -> None:
        self.mode_requests.append((camera, mode))
        self.modes[camera] = mode  # the fake service takes it at once

    def set_controls(self, camera: CameraId, controls: dict[str, float]) -> None:
        self.control_requests.append((camera, dict(controls)))
        if self.is_connected[camera]:
            self.controls[camera].update(controls)
            if "exposure" in controls:
                self.exposure_auto[camera] = False

    def reconnect(self, camera: CameraId) -> None:
        self.reconnects.append(camera)

    def left_ns(self, camera: CameraId) -> int | None:
        return self.rings[camera].left_ns()

    def latest(self, camera: CameraId) -> Frame | None:
        return self.rings[camera].latest()

    def stop(self) -> list[Frame]:
        self.stopped = True
        return [f for ring in self.rings.values() for f in ring.remove_all()]


class StopsWait(StopsOut):
    """An arm job that waits for a ``stop`` on its way. In the app the stop runner is a
    thread of its own and the core thread handles its result meanwhile: the rig runs the
    queued stop jobs and gives their results to the core."""

    def __init__(self, jobs: ManualJobs, handle: Callable[[JobDone], None]) -> None:
        super().__init__()
        self.jobs = jobs
        self.handle = handle

    def wait_clear(self, timeout: float) -> bool:
        if not self.clear:
            for done in self.jobs.run():
                self.handle(done)
        return super().wait_clear(0.0)


class FakeWriter:
    """Keeps the submitted items in order. ``flush()`` runs them as the writer thread would:
    the records with the real writer code, the tasks by calling them."""

    def __init__(self, session: Session) -> None:
        self.items: list[Any] = []  # all records and orphans ever submitted
        self.queue: list[Any] = []  # not yet written (records, orphans, tasks)
        self.task_names: list[str] = []
        self.real = StorageWriter(session.folder, session.events)
        self.closed = False

    def submit(self, item: Any) -> None:
        self.items.append(item)
        self.queue.append(item)

    def submit_task(self, fn: Any, *, name: str) -> None:
        if self.closed:
            raise RuntimeError("the storage writer is closed")
        self.task_names.append(name)
        self.queue.append((name, fn))

    def submit_labels(self, number: int, kind: str, labels: Any) -> None:
        if self.closed:
            raise RuntimeError("the storage writer is closed")
        name = f"labels.json of record {number}"
        self.task_names.append(name)
        self.queue.append((name, lambda: self.real._apply_labels(number, kind, labels)))

    def submit_reference_command(self, number: int, kind: str, command: Any) -> Any:
        """As the real writer: the task has the name and the future of ``_submit_command``."""
        if self.closed:
            raise RuntimeError("the storage writer is closed")
        future = self.real.submit_reference_command(number, kind, command)
        task: Any = self.real._queue.get_nowait()  # the real writer thread does not run
        self.task_names.append(task.name)
        self.queue.append((task.name, task.fn))
        return future

    def close(self, timeout: float | None = None) -> bool:
        self.flush()
        self.closed = True
        return True

    def flush(self) -> list[WriteResult]:
        results: list[WriteResult] = []
        while self.queue:
            item = self.queue.pop(0)
            if isinstance(item, tuple):
                name, fn = item
                try:
                    value = fn()
                    if isinstance(value, WriteResult):  # submit_labels gives its own result
                        results.append(value)
                        continue
                    results.append(
                        WriteResult("task", None, True, None, None, 0.0, name=name, value=value)
                    )
                except Exception as exc:  # as the real writer: the name of the failed task
                    results.append(
                        WriteResult(
                            "task", None, False, None, f"task {name}: {exc}", 0.0, name=name
                        )
                    )
            else:
                results.append(self.real.write_now(item))
        return results

    @property
    def records(self) -> list[Any]:
        return [i for i in self.items if hasattr(i, "number")]

    @property
    def orphans(self) -> list[Any]:
        return [i for i in self.items if not hasattr(i, "number")]


def tee_problems(source: Any) -> list[out.TeeWatchProblem]:
    """The problems of the tee watcher in ``source`` (a rig or the events of an app). None of
    them is a fault of the strobe (issue #560): no ``FaultRaised``."""
    assert not source.of(out.FaultRaised)
    return source.of(out.TeeWatchProblem)  # type: ignore[no-any-return]


@dataclass
class Rig:
    tmp_path: Path
    config: CoreConfig = field(default_factory=CoreConfig)
    modes: dict[CameraId, str] = field(default_factory=lambda: {"a": "trigger", "b": "trigger"})
    free_gb: float = 100.0
    ring: RingLimits | None = None
    tee_factory: Any = None  # a fake TeeWatcherLike factory (tee watcher tests)

    def __post_init__(self) -> None:
        self.clock = ManualClock(start_ns=S)
        self.session = Session.create(
            self.tmp_path, "test", now=lambda: self.clock.utc_text(self.clock.now_ns())
        )
        self.link = FakeLink()
        self.frames = FakeFrames(dict(self.modes), self.ring)  # type: ignore[arg-type]
        self.writer = FakeWriter(self.session)
        self.link_jobs = ManualJobs()
        self.disk_jobs = ManualJobs()
        self.calibration_jobs = ManualJobs()
        self.arm_jobs = ManualJobs()
        self.gate_jobs = ManualJobs()
        self.stop_jobs = ManualJobs()
        self.tee_jobs = ManualJobs()
        self.events: list[Any] = []
        self.core = Core(
            session=self.session,
            clock=self.clock,
            link=self.link,
            frames=self.frames,
            writer=self.writer,
            config=self.config,
            camera_modes=dict(self.modes),  # type: ignore[arg-type]
            current=Current("7i", "normal", "Jordan"),
            listeners=[self.events.append],
            link_jobs=self.link_jobs,
            disk_jobs=self.disk_jobs,
            calibration_jobs=self.calibration_jobs,
            arm_jobs=self.arm_jobs,
            gate_jobs=self.gate_jobs,
            stop_jobs=self.stop_jobs,
            tee_jobs=self.tee_jobs,
            tee_factory=self.tee_factory,
            disk_usage=self._usage,
            keep_events=False,
        )
        self.core.arm._stops = StopsWait(self.stop_jobs, self.core.handle)
        self._seq = {"a": 0, "b": 0}
        self.radar = SyntheticRadar(5)

    def _usage(self, path: Path) -> Usage:
        free = int(self.free_gb * GB)
        return Usage(1000 * GB, 1000 * GB - free, free)

    # ------------------------------------------------------------------ time and jobs

    def at(self, seconds: float) -> None:
        """Set the app clock to ``seconds``, expire the rings (as the services do), run a tick."""
        self.clock.set_ns(round(seconds * S))
        for frame in self.frames.expire(self.clock.now_ns()):
            self.core.handle(FrameExpired(frame))
        self.core.tick()

    def run_jobs(self) -> None:
        for _ in range(20):
            done = self.link_jobs.run() + self.disk_jobs.run() + self.calibration_jobs.run()
            # The stop runner (its own thread in the app): its results before the arm jobs
            # run (an arm job waits for the result of a stop on its way).
            stops = self.stop_jobs.run()
            for d in done + stops:
                self.core.handle(d)
            more = self.arm_jobs.run() + self.gate_jobs.run() + self.tee_jobs.run()
            if not done and not stops and not more:
                return
            for d in more:
                self.core.handle(d)

    def ready(self, boot: int = BOOT, offset_ns: int = 0, proto: int = 2) -> None:
        self.core.handle(
            LinkReady(
                self.clock.now_ns(),
                make_hello(boot, "0.5.0" if proto >= 3 else "0.4.0", proto),
                relation(boot, offset_ns, self.clock.now_ns()),
            )
        )
        self.run_jobs()

    # ------------------------------------------------------------------ inputs

    def state_ready(self, seconds: int = 300, mode: str = "normal") -> None:
        """The controller reports an arm (a ``state`` record with ``ready``)."""
        record = {"t": "state", "state": "ready", "mode": mode, "seconds": seconds}
        self.feed([dumps_record(record)])

    def lines(
        self,
        shot_id: int,
        trigger_s: float,
        *,
        settings: dict[str, Any] | None = None,
        records: list[dict[str, Any]] | None = None,
        stream: StreamShutters | None = None,
        mic_s: float | None = None,
    ) -> list[str]:
        """The lines of a simulated shot whose trigger is at controller time ``trigger_s``."""
        s = sim_settings.default_settings()
        # The times of the tests are for ball flashes at the trigger (the defaults until 0.14.0).
        s.update(club_auto=0, impact_margin_us=0, mic_wait_ms=50)
        if stream is not None:
            s["camera_sync"] = "delay"  # as the app sets it for the cameras in stream mode
        s["club_flash_count"] = 0  # also a default until 0.14.0
        s.update(settings or {})
        if records is None:
            at = round(trigger_s * 1e6)
            mic_us = None if mic_s is None else at + round(mic_s * 1e6)
            run = ShotRun(shot_id, "radar", at, at, mic_us, 0, s, 14_000, stream=stream)
            if stream is not None:
                run.proto = 9  # club flashes
            records = shot_records(
                run,
                self.radar,
                now_us=run.trigger_us + 200_000,
                aborted=False,
                cameras=True,
                ignored_triggers=0,
            )
        return [dumps_record(r) for r in records]

    def stream_frames(
        self,
        shutters: StreamShutters,
        lines: list[str],
        start_s: float,
        stop_s: float,
        *,
        cameras: str = "ab",
        light: bool = True,
        lost: Container[tuple[str, int]] = (),
        late_us: Callable[[str, int], int] = lambda _c, _k: 0,
        reader: str | None = None,
        rotation: int = 0,
        no_clock: Container[tuple[str, int]] = (),
    ) -> dict[str, dict[int, Frame]]:
        """The stream frames of the time ``start_s`` to ``stop_s`` into the rings: each camera
        has the exposures of ``shutters`` and the light of the flashes of the ``shot`` record in
        ``lines[0]``. ``light`` False: no light. ``lost``: (camera, exposure) without a frame.
        ``late_us``: how much later than its delay a frame arrives. ``reader``: the frames of the
        camera reader (issue #603): the time of the frame clock, and the payload ``"jpeg"`` (a
        ``JpegImage`` with ``rotation``) or ``"grey"`` (the same picture, decoded and turned).
        ``no_clock``: (camera, exposure) of a frame with only the time of arrival.
        Returns the frames by camera and number of the exposure."""
        head = shot_head(lines)
        flashes = [t + 6 for t in (*head["flash_us"], *head.get("club_flash_us", []))]
        out: dict[str, dict[int, Frame]] = {c: {} for c in cameras}
        todo = []
        for c in cameras:
            t, k = shutters.next_arrival_us(c, round(start_s * 1e6)), None
            while t <= stop_s * 1e6:
                k = shutters.exposure_at(c, t - shutters.delay_us + 1)
                assert k is not None
                if (c, k) not in lost:
                    todo.append((t + late_us(c, k), c, k))
                t += shutters.period_us
        lost_before = dict.fromkeys(cameras, 0)
        last: dict[str, int] = {}
        for t, c, k in sorted(todo):
            n = sum(shutters.exposure_at(c, x) == k for x in flashes) if light else 0
            image = np.full((16, 32), 2 + 6 * n, dtype=np.uint8)
            if reader is not None:
                image[:, :4] = 0  # not symmetric
                line = shutters.open_us(c, k) + shutters.exposure_us + 200
                lost_before[c] = k - last.get(c, k - 1) - 1
                last[c] = k
                payload = ReaderFrames(decoded=reader == "grey").payload(image, rotation)
                clocked = (c, k) not in no_clock
                out[c][k] = self.push_frame(
                    Frame(
                        c,  # type: ignore[arg-type]
                        self._seq[c],  # type: ignore[index]
                        (line if clocked else t) * 1000,
                        payload,
                        "png-gray8" if reader == "grey" else "jpeg",
                        32,
                        16,
                        arrival_ns=t * 1000,
                        time_source="frame_clock" if clocked else "arrival",
                        lost_before=lost_before[c],
                    )
                )
                continue
            out[c][k] = self.frame(c, t / 1e6, image=image)  # type: ignore[arg-type]
        return out

    def feed(self, lines: Iterable[str], at_s: float | None = None) -> None:
        if at_s is not None:
            self.clock.set_ns(round(at_s * S))
        for line in lines:
            self.core.handle(LineReceived(self.clock.now_ns(), line, parse_line(line)))

    def frame(
        self, camera: CameraId, t_s: float, mark: int = 0, image: np.ndarray | None = None
    ) -> Frame:
        """A frame of the camera service: into its ring. A trigger-mode frame also goes to the
        core queue (a wake-up of the matching); a stream-mode frame stays in the ring only.
        ``image``: the pixels (default: a flat 16 x 8 image, no ball)."""
        if image is None:
            image = np.full((8, 16), 10 + mark, dtype=np.uint8)
        h, w = image.shape
        return self.push_frame(
            Frame(camera, self._seq[camera], round(t_s * S), image, "png-gray8", w, h)
        )

    def push_frame(self, f: Frame) -> Frame:
        camera = f.camera
        self._seq[camera] += 1
        pushed_out = self.frames.push(f)
        if self.frames.modes[camera] == "trigger":
            self.core.handle(f)
        for old in pushed_out:
            self.core.handle(FrameExpired(old))
        return f

    # ------------------------------------------------------------------ outputs

    def of(self, kind: type) -> list[Any]:
        return [e for e in self.events if isinstance(e, kind)]

    def messages(self, level: str | None = None) -> list[str]:
        return [m.text for m in self.of(out.Message) if level is None or m.level == level]

    def jsonl(self) -> list[dict[str, Any]]:
        """events.jsonl, after the writer has run its queue."""
        self.written()
        return [json.loads(x) for x in self.session.events_path.read_text("utf-8").splitlines()]

    def written(self) -> None:
        """Run the queue of the writer; give the results to the core."""
        for _ in range(10):
            results = self.writer.flush()
            if not results:
                return
            for result in results:
                self.core.handle(result)
            self.run_jobs()
