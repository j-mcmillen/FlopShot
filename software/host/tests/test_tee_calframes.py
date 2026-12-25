"""The tee watcher and the calibration frames (issue #79, protocol 6): it never takes a
calibration frame as a watch frame, and the time without watch frames gives no fault. The images
come 30 ms after their trigger. ``GAPS``: the times between the last watch trigger and frame 0,
and between the last calibration frame and the next watch run: from a short time (the images of
the two cross in time with a trigger) to more than one watch period. The limits do not depend on
it."""

from __future__ import annotations

import itertools
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from core_rig import S, make_hello
from test_calibration_calframes import ALL, CAL_PERIOD_S, CalRig, cal_image
from test_tee_core import DELAY_S, PERIOD_US

from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.tee import CAL_MARGIN_NS, common_delay
from flopshot.link.client import ControllerRestart

GAPS = (0.009, 0.02, 1 / 19, 0.12)
DARK = np.zeros((100, 160), dtype=np.uint8)


@pytest.fixture
def t(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> CalRig:
    rig = CalRig(tmp_path, monkeypatch)
    rig.gap_s = getattr(request, "param", rig.gap_s)
    return rig


each_gap = pytest.mark.parametrize("t", GAPS, indirect=True, ids=lambda g: f"{g * 1000:.0f}ms")


def fed(t: CalRig) -> int:
    t.rig.run_jobs()
    return t.w.count("feed")


@each_gap
def test_the_last_watch_frame_is_not_frame_0(t: CalRig) -> None:
    """The images of the last watch frame come after the start record (with a short time also
    after the trigger of frame 0): they go to the tee watcher, and those of frame 0 do not."""
    before = fed(t)
    t.run()
    t.frame_i += 1  # one more watch trigger; its images come after the start record
    first = t.start()
    late = t.last_watch_s() + DELAY_S
    assert late < first + DELAY_S
    assert t.gap_s > DELAY_S or first < late
    for camera in "ab":
        t.push(camera, late, DARK)
    assert fed(t) == before + 2
    t.frames(first)
    t.end()
    assert t.solves == [ALL] and fed(t) == before + 2


@each_gap
def test_an_image_before_the_start_record_is_not_a_watch_frame(t: CalRig) -> None:
    """The images of frame 0 and the ``watch`` stop record are in the core before the ``cal``
    start record (a slow link)."""
    before = fed(t)
    t.run()
    first = t.last_watch_s() + t.gap_s
    t.rig.clock.set_ns(round((first - 0.005) * S))
    t.watch_stop("calibration")
    t.state(gate="closed", watch=False)
    for camera in "ab":
        t.push(camera, first + DELAY_S, cal_image(camera, 0))
    t.core.tick()
    assert fed(t) == before
    t.record("cal", ev="start", cal=1, frames=8, start_us=round(first * 1e6), period_us=255_000)
    t.frame(0, first, cameras="")
    for k in range(1, 8):
        t.frame(k, first + k * CAL_PERIOD_S)
    t.end()
    assert t.solves == [ALL] and fed(t) == before


@each_gap
def test_the_next_watch_run_does_not_take_the_last_frame(t: CalRig) -> None:
    """The images of frame 7 come after the start of the next watch run; each goes to its
    place, and no frame is an orphan frame."""
    before = fed(t)
    t.run()
    first = t.start()
    t.frames(first, 7)
    last = first + 7 * CAL_PERIOD_S
    t.frame(7, last, cameras="")
    t.end()
    t.state(gate="closed", watch=True)
    t.watch_start(last + max(t.gap_s, 0.018))
    assert t.solves == []
    for camera in "ab":
        t.push(camera, last + DELAY_S, cal_image(camera, 7))
    assert t.solves == [ALL] and fed(t) == before
    t.watch_frames(0.5)
    assert fed(t) == before + 2 * t.frame_i
    t.tick(t.rig.clock.now_ns() / S + 6.0)
    assert t.rig.writer.orphans == []
    lit = [im.shape for c in ("a", "b") for _, im in t.cal._lit_watch[c]]
    assert lit and set(lit) == {(100, 160)}


@each_gap
def test_a_missing_last_frame_is_not_a_watch_frame(t: CalRig) -> None:
    t.run()
    first = t.start()
    t.frames(first, 7)
    last = first + 7 * CAL_PERIOD_S
    t.frame(7, last, cameras="")
    t.end()
    t.state(gate="closed", watch=True)
    t.watch_start(last + max(t.gap_s, 0.018))
    before = fed(t)
    t.watch_frames(0.3)
    assert fed(t) == before + 2 * t.frame_i  # the tee watcher has each watch frame
    assert t.solves == [(1, list(range(7)), list(range(7)))]


def test_the_health_check_gives_no_fault(t: CalRig) -> None:
    """After 2.5 s of watch frames (the health check judges), 2 s without watch frames, and
    again 2.5 s of watch frames."""
    lock(t)
    t.run()
    first = t.start()
    for k in range(8):
        t.frame(k, first + k * CAL_PERIOD_S)
        t.core.tick()
    t.end()
    t.state(gate="closed", watch=True)
    t.watch_start(first + 7 * CAL_PERIOD_S + 0.025)
    t.watch_frames(2.5)
    assert t.solves == [ALL]
    assert t.rig.of(out.FaultRaised) == [] and "stop" not in t.sent()[2:]
    assert t.core.arm.state == "armed" and t.core.tee.flash_ok is not False


def test_the_images_that_nobody_takes_are_orphan_frames(t: CalRig) -> None:
    before = fed(t)
    first = t.start()  # frames that no session calibration asked for
    t.frames(first, 2)
    assert fed(t) == before
    t.tick(t.now + 6.0)
    assert len(t.rig.writer.orphans) == 4


def test_an_end_without_frames_gives_the_watch_frames_back(t: CalRig) -> None:
    before = fed(t)
    t.run()
    t.frame_i += 1
    t.rig.clock.set_ns(round((t.last_watch_s() + 0.004) * S))
    t.watch_stop("calibration")
    for camera in "ab":
        t.push(camera, t.last_watch_s() + DELAY_S, DARK)
    t.end(0, "The sequencer was not in READY with the closed ball gate.")
    assert fed(t) == before + 2


# ====================================================================== the camera delay

PERIOD_S = PERIOD_US / 1e6
#: The camera delays (ms) of A and B: from 0 to more than one watch period (52.6 ms).
DELAYS = ((0, 60), (30, 34), (45, 20), (60, 58))
#: When the records of the start come, against the images of the last watch frame.
RECORDS = ("before", "between", "after", "after frame 0")
#: What the app knows when the frames start: "run": the watch run has 10 images of each
#: camera. In the others, the watch run has one image. "earlier run": a run before it had 10
#: images. "shot": the shot records gave the delay. "none": nothing. "wrong stored": nothing of
#: this session, and session.json has a wrong value.
KNOWN = ("run", "earlier run", "shot", "none", "wrong stored")


class Timeline:
    """The triggers of the controller, and the images and the records in the sequence of their
    times. ``delay``: the camera delays (s)."""

    def __init__(self, t: CalRig, delay: dict[str, float]) -> None:
        self.t, self.delay = t, delay
        self.events: list[tuple[float, int, Callable[[], None]]] = []
        self.count = itertools.count()
        self.watch: set[tuple[str, int]] = set()  # (camera, frame time us) of the watch images

    def at(self, time_s: float, do: Callable[[], None]) -> None:
        self.events.append((time_s, next(self.count), do))

    def image(self, trigger_s: float, camera: str, k: int | None = None, late: float = 0) -> None:
        """An image of a watch frame, or of calibration frame ``k``."""
        time_s = round(trigger_s * 1e6) / 1e6 + self.delay[camera] + late
        if k is None:
            self.watch.add((camera, round(time_s * 1e6)))
        image = DARK if k is None else cal_image(camera, k)
        self.at(time_s, lambda: self.t.push(camera, time_s, image))

    def watch_run(self, start_s: float, n: int, late_s: float = 0.0) -> float:
        """A watch run of ``n`` frames; returns the time of its last trigger. ``late_s``: its
        last image of camera B comes late."""
        self.at(start_s, lambda: self.t.state(gate="closed", watch=True))
        self.at(start_s, lambda: self.t.watch_start(start_s))
        for i, camera in itertools.product(range(n), "ab"):
            late = late_s if camera == "b" and i == n - 1 else 0.0
            self.image(start_s + i * PERIOD_S, camera, late=late)
        return start_s + (n - 1) * PERIOD_S

    def calframe(self, k: int, trigger_s: float, records_s: float) -> None:
        us = round(trigger_s * 1e6)
        flash = [us + 2200 + i * 1500 for i in range(8)]
        self.at(
            max(records_s, trigger_s + 0.014),
            lambda: self.t.record(
                "calframe", cal=1, frame=k, of=8, camera_us=us, flash_us=flash, flags={}
            ),
        )

    def start(self, first_s: float, records_s: float) -> None:
        def records() -> None:
            self.t.watch_stop("calibration")
            self.t.state(gate="closed", watch=False)
            start_us = round(first_s * 1e6)
            self.t.record("cal", ev="start", cal=1, frames=8, start_us=start_us, period_us=255_000)

        self.at(records_s, records)

    def play(self) -> None:
        for time_s, _, do in sorted(self.events, key=lambda e: e[:2]):
            self.t.now = max(self.t.now, time_s)
            self.t.rig.clock.set_ns(round(self.t.now * S))
            do()
            self.t.core.tick()
            self.t.rig.run_jobs()
        self.events.clear()

    def check(self) -> None:
        """The tee watcher got each watch image and no calibration image, also the buffers of
        the presence check and of the movement check."""
        assert {(c, round(time * 1e6)) for _, c, time, _ in self.t.w.feeds()} == self.watch
        buffers = [*self.t.cal._lit_watch.values(), *self.t.cal._presence_watch.values()]
        assert {im.shape for b in buffers for _, im in b} <= {DARK.shape}
        assert self.t.rig.writer.orphans == [] and self.t.rig.of(out.FaultRaised) == []


def line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    known: str,
    delays: tuple[float, float],
    gap_s: float,
    records: str = "before",
    skip: tuple[tuple[str, int], ...] = (),
    late_s: float = 0.0,
    lost: tuple[int, ...] = (),
    end: bool = True,
    late_frame_s: float = 0.0,
) -> Timeline:
    """A complete command after a watch run. ``skip``: the calibration images that are lost;
    ``late_s``: the last watch image of camera B arrives late; ``lost``: the ``calframe`` records
    that are lost; ``end``: the ``cal`` end record comes; ``late_frame_s``: frame 7 is late."""
    t = CalRig(tmp_path, monkeypatch, arm=False)
    t.gap_s = gap_s
    tl = Timeline(t, {"a": delays[0] / 1e3, "b": delays[1] / 1e3})
    t.arm()
    begin = 2.0
    if known == "earlier run":
        last = tl.watch_run(begin, 10)
        tl.at(last + 0.08, lambda: t.watch_stop("ball absent"))
        begin = last + 1.0
    elif known == "shot":
        for c in ("a", "b"):
            t.core.tee._delays[c].append(round(tl.delay[c] * S))  # type: ignore[index]
    elif known == "wrong stored":
        t.core.tee._stored = {"a": 105e6, "b": 100e6}
    last = tl.watch_run(begin, 10 if known == "run" else 1, late_s)
    first = last + gap_s
    images = sorted(last + d for d in tl.delay.values())
    records_s = {
        "before": first - 0.005,
        "between": sum(images) / 2,
        "after": images[1] + 0.001,
        "after frame 0": first + max(tl.delay.values()) + 0.001,
    }[records]
    tl.at(last + 0.001, t.run)
    tl.start(first, records_s)
    for k in range(8):
        trigger = first + k * CAL_PERIOD_S + (late_frame_s if k == 7 else 0.0)
        for camera in "ab":
            if (camera, k) not in skip:
                tl.image(trigger, camera, k)
        if k not in lost:
            tl.calframe(k, trigger, records_s)
    last = first + 7 * CAL_PERIOD_S + late_frame_s
    if end:
        tl.at(last + 0.015, t.end)
    tl.watch_run(last + max(gap_s, 0.018), 10)
    tl.at(last + 6.5, lambda: None)  # the images that nobody took leave the rings
    return tl


@pytest.mark.parametrize("records", RECORDS)
@pytest.mark.parametrize("gap_s", GAPS, ids=lambda g: f"{g * 1000:.0f}ms")
@pytest.mark.parametrize("known", KNOWN)
def test_each_image_goes_to_its_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, known: str, gap_s: float, records: str
) -> None:
    for i, delays in enumerate(DELAYS):
        tl = line(tmp_path / str(i), monkeypatch, known, delays, gap_s, records)
        tl.play()
        assert tl.t.solves == [ALL], delays
        assert tl.t.calibration_record()["status"] == "ok"
        tl.check()


@pytest.mark.parametrize("known", KNOWN)
@pytest.mark.parametrize("lost", [(0,), (1,), (0, 1, 2), (7,), (0, 7)])
def test_a_lost_image_takes_no_image_of_another_frame(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, known: str, lost: tuple[int, ...]
) -> None:
    """Also with no delay known: the other frames show it."""
    skip = tuple(("b", k) for k in lost)
    tl = line(tmp_path, monkeypatch, known, (30, 34), 0.009, skip=skip)
    tl.play()
    came = [k for k in range(8) if k not in lost]
    assert tl.t.solves == [(1, came, came)]
    tl.check()


@pytest.mark.parametrize("delay_ms", [30, 45, 200])
@pytest.mark.parametrize("gap_s", GAPS, ids=lambda g: f"{g * 1000:.0f}ms")
@pytest.mark.parametrize(
    ("lost", "end", "late_frame_s"),
    [((7,), True, 0.0), ((7,), False, 0.0), ((7,), True, 0.06), ((5, 6, 7), True, 0.0)],
    ids=["record 7", "record 7 and the end", "record 7 of a late frame", "records 5 to 7"],
)
def test_a_lost_last_record_gives_no_image_to_the_tee_watcher(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    delay_ms: int,
    gap_s: float,
    lost: tuple[int, ...],
    end: bool,
    late_frame_s: float,
) -> None:
    """Review finding C3: the images of the last calibration frames come, but not their records.
    The tee watcher gets none of them, and it gets each watch image after them. (With a delay of
    200 ms, the last watch image before the frames comes too late for its run, also when each
    record comes: ``UNKNOWN_DELAY_MAX_PERIODS``.)"""
    tl = line(
        tmp_path,
        monkeypatch,
        "run",
        (delay_ms, delay_ms),
        gap_s,
        lost=lost,
        end=end,
        late_frame_s=late_frame_s,
    )
    tl.play()
    feeds = {(c, round(x * 1e6)) for _, c, x, _ in tl.t.w.feeds()}
    assert feeds <= tl.watch
    assert {e for e in tl.watch - feeds if e[1] > 3_000_000 or delay_ms < 200} == set()
    came = [k for k in range(8) if k not in lost]
    assert tl.t.solves == [(1, came, came)]
    tl.t.tick(tl.t.now + 1.0)  # the images that nobody took leave the rings
    nobody = [o for o in tl.t.rig.writer.orphans if o.image.shape != DARK.shape]
    assert len(nobody) == 2 * len(lost)


@pytest.mark.parametrize("gap_s", GAPS)
def test_one_late_image_does_not_give_the_delay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gap_s: float
) -> None:
    """The only watch image of the run came 6 ms late: one image is not sufficient for the
    delay, so the image of frame 0 does not go to the tee watcher."""
    tl = line(tmp_path, monkeypatch, "none", (30, 20), gap_s, late_s=0.006)
    tl.play()
    late_lands_on_frame_0 = gap_s < 0.01
    pairs = list(range(1 if late_lands_on_frame_0 else 0, 8))
    assert tl.t.solves == [(1, pairs, pairs)]
    fed = {(c, round(x * 1e6)) for _, c, x, _ in tl.t.w.feeds()}
    assert fed <= tl.watch and tl.t.rig.of(out.FaultRaised) == []


def test_a_first_watch_image_that_is_lost_gives_no_delay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first image of the run came one period after frame 0: the whole periods of the delay
    are not known (the image of frame 0 is lost, or the delay is long)."""
    tl = line(tmp_path, monkeypatch, "run", (30, 34), 0.009)
    first = min(e for e in tl.watch if e[0] == "b")
    drop = [e for e in tl.events if round(e[0] * 1e6) == first[1]]
    assert len(drop) == 1
    tl.events.remove(drop[0])
    tl.watch.remove(first)
    tl.play()
    assert tl.t.solves == [ALL]
    tl.check()


def test_the_delay_of_the_frames_counts_for_the_next_command(t: CalRig) -> None:
    """Also without a watch run: the frames of the command show the delay."""
    tee = t.core.tee
    t.run()
    tee.runs.clear()  # no watch run knows the delay
    assert tee._cal_known_delay("a") is None
    t.frames(t.start())
    t.end()
    assert t.solves == [ALL]
    assert tee._cal_known_delay("a") == pytest.approx(DELAY_S * S)
    # Another camera can have another delay.
    t.core.handle(CameraEvent("a", "connected", t.rig.clock.now_ns(), "camera A", {}))
    assert tee._cal_known_delay("a") is None
    assert tee._cal_known_delay("b") == pytest.approx(DELAY_S * S)


def test_two_frames_without_a_watch_run_show_the_delay(t: CalRig) -> None:
    """The last image comes after the last record, and no watch run is known."""
    t.run()
    t.core.tee.runs.clear()
    first = t.start()
    t.frame(0, first)
    t.frame(1, first + CAL_PERIOD_S, cameras="")
    t.end(2, "A calibration frame was more than 62500 us late.")
    for camera in "ab":
        t.push(camera, first + CAL_PERIOD_S + DELAY_S, cal_image(camera, 1))
    t.wait(0.3)
    assert t.solves == [(1, [0, 1], [0, 1])]


def test_an_earlier_run_of_the_session_gives_the_delay(t: CalRig) -> None:
    """The newest run has no image yet: the run before it counts."""
    t.watch_stop("ball absent")
    t.watch_start(t.now + 1.0)
    assert not t.core.tee.runs[-1].first_ns
    assert t.core.tee._cal_known_delay("b") == pytest.approx(DELAY_S * S)


def test_a_run_before_a_connect_does_not_give_the_delay(t: CalRig) -> None:
    assert t.core.tee._cal_known_delay("a") == pytest.approx(DELAY_S * S)
    t.core.handle(CameraEvent("a", "connected", t.rig.clock.now_ns(), "camera A", {}))
    assert t.core.tee._cal_known_delay("a") is None


def lock(t: CalRig) -> None:
    """The user locks the gate, then 2 s of watch frames (the health check judges)."""
    t.core.handle(cmd.SetSessionCalibrationState(True))
    t.cal._presence_in_flight = True  # no presence check: it would end the state
    t.watch_frames(2.0)
    t.now = t.rig.clock.now_ns() / S


def test_the_frames_wait_while_the_command_is_out(t: CalRig) -> None:
    """The answer and the records do not come: the images wait, and the health check gives no
    fault for them. After the time limit they are watch frames."""
    lock(t)
    before = fed(t)
    t.run()
    n = t.frame_i
    t.watch_frames(1.5)
    assert fed(t) == before
    t.record("watch", ev="tick", frames=t.frame_i, flashes=0, no_shutter=0, gated=0)
    assert t.rig.of(out.FaultRaised) == []
    t.watch_frames(0.6)
    assert t.cal._run is None  # 2 s: the controller did not start
    assert fed(t) == before + 2 * (t.frame_i - n)
    assert t.rig.of(out.FaultRaised) == []


def test_the_health_check_still_finds_no_frames_while_the_command_is_out(t: CalRig) -> None:
    lock(t)
    t.run()
    t.wait(1.2)
    t.record("watch", ev="tick", frames=t.frame_i + 20, flashes=0, no_shutter=0, gated=0)
    assert len(t.rig.of(out.FaultRaised)) == 1


def test_a_restart_after_the_frames_does_not_stop_the_watch_frames(t: CalRig) -> None:
    """The clock of the controller starts again: the times of the frames do not count."""
    t.run()
    t.frames(t.start(), 3)
    now = t.rig.clock.now_ns()
    t.core.handle(ControllerRestart(now, 1, 9, make_hello(9, "0.8.0", 6), 1))
    assert t.core.tee._cal is None and t.core.tee.cal_limits("a") == (None, None)


# ---------------------------------------------------------------- the pure function

MS = 1_000_000
TRIGGERS = [round(k * CAL_PERIOD_S * S) for k in range(8)]


@pytest.mark.parametrize("gap_ms", [9, 20, 53, 120])
@pytest.mark.parametrize("delay_ms", [0, 5, 30, 52, 60, 120, 200])
def test_common_delay(gap_ms: int, delay_ms: int) -> None:
    """The images of the watch frames before and after do not change it, and two frames are
    sufficient. An image that comes a little early or late does not either."""
    d = delay_ms * MS
    shake = [0, 2, -1, 1, 0, -2, 1, 0] if delay_ms else [0, 2, 0, 1, 0, 1, 1, 0]
    cal = [t + d + j * MS for t, j in zip(TRIGGERS, shake, strict=True)]
    before = [-(gap_ms * MS) - i * PERIOD_US * 1000 + d for i in range(5)]
    after = [TRIGGERS[-1] + max(gap_ms, 18) * MS + i * PERIOD_US * 1000 + d for i in range(5)]
    for n in range(2, 9):
        images = sorted(before + cal[:n] + (after if n == 8 else []))
        delay = common_delay(TRIGGERS[:n], images)
        assert delay is not None and abs(delay - d) <= 2 * MS
    # The images of two frames are lost, also frame 0.
    assert common_delay(TRIGGERS, sorted(before + cal[2:] + after)) == pytest.approx(d, abs=2 * MS)


def test_common_delay_that_is_not_known() -> None:
    assert common_delay([], []) is None and common_delay(TRIGGERS, []) is None
    assert common_delay(TRIGGERS[:1], [30 * MS]) is None
    # A watch image, and the image of one calibration frame.
    assert common_delay(TRIGGERS[:2], [21 * MS, TRIGGERS[1] + 30 * MS]) is None
    # Two delays are equally good: no guess.
    two = [t + d * MS for t in TRIGGERS[:2] for d in (30, 45)]
    assert common_delay(TRIGGERS[:2], two) is None
    # An image before the camera trigger is not of that trigger.
    assert common_delay(TRIGGERS, [t - 3 * MS for t in TRIGGERS[1:]]) != -3 * MS
    assert CAL_MARGIN_NS == 4_500_000
