"""The complete session calibration with the calibration frames (issue #79): the real core with its
threads, the real tee watcher and the real fixture solver, the simulated controller and the test
cameras of ``make_sim_setup`` with a session player. The user arms with the Ready key.

The frames are synthetic (``flopshot.synth.replay``), at the full size: the fixture of the example
definition at 0.6 m. The simulated controller is not the firmware: these tests do not examine a
board. ``tests/test_calibration_calframes_sim.py`` has the same flow without the solver.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_set import read_png
from integration_rig import Events, start_app
from test_calibration_calframes import ALL, CAL_PERIOD_S, CalRig, cal_image
from test_calibration_integration import _write_test_fixture
from test_core_arm_sim import push_ready
from test_core_safety import is_arm_command
from test_tee_integration import _sent, _wait

from flopshot.calibration.store import save_camera_calibration
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.sim.play import SessionPlayer, load_source
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.cli import main as synth_main
from flopshot.synth.replay import ReplayScene, replay_scene
from flopshot.teewatch.types import TeeWatchConfig, TeeZone

CALFRAMES = "calframes 8"
#: The limits of ``test_fixture_solver_study_arrangement_limits``.
LIMIT_DEG = 0.1
LIMIT_MM = 5.0
Images = dict[str, np.ndarray]


@dataclass(frozen=True)
class Source:
    """A synthetic session (one record) and the frames that its player made."""

    session: Any
    truth: dict[str, Any]
    scene: ReplayScene
    ball: dict[bool, Images]  # the watch frames, lit (True) and unlit: the ball on the tee
    empty: dict[bool, Images]  # no ball
    #: The 8 calibration frames. Pixel (0, 0) of frame k has the value 100 + k.
    calibration: tuple[Images, ...]


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Source:
    out_dir = tmp_path_factory.mktemp("sets")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main([*args, "--scale", "1.0", "--count", "1"]) == 0
    (folder,) = (out_dir / "study" / "full-driver" / "0.60m").iterdir()
    session = load_source(folder)
    # One render of the fixture (8 renders are 35 s; they differ only in the noise).
    player = SessionPlayer(session, calibration_frames=1)
    frames = []
    for k in range(8):
        images = {c: im.copy() for c, im in player.calibration[0].items()}
        for im in images.values():
            im[0, 0] = 100 + k
        frames.append(images)
    truth = session.records[0].truth
    assert truth is not None
    watch = player._watch
    return Source(
        session, truth, replay_scene(truth), watch.on_tee[0], watch.absent[0], tuple(frames)
    )


@dataclass
class Rig:
    s: SimSetup
    player: SessionPlayer
    source: Source
    app: CaptureApp
    events: Events
    ended: bool = False

    @property
    def ctl(self) -> Any:
        return self.s.server.controller

    @property
    def cal(self) -> Any:
        assert self.app.core is not None
        return self.app.core.calibration

    def watch(self, frames: dict[bool, Images]) -> None:
        """The scene of the watch frames from now (the fixture, the ball, or no object)."""
        self.player._watch.on_tee[:] = [frames]

    @property
    def fixture_frames(self) -> dict[bool, Images]:
        return {True: self.source.calibration[0], False: self.source.empty[False]}

    def arm(self) -> None:
        """The Ready key; then the tee watch gives lit frames of the two cameras."""
        push_ready(self.app)
        _wait(lambda: self.ctl.armed and self.app.core.arm.controller == "armed", what="the arm")
        self.wait_lit(3)

    def wait_lit(self, n: int) -> None:
        """``n`` more lit watch frames of each camera came to the calibration manager."""
        now = self.app.clock.now_ns()
        queues = self.cal._lit_watch.values()
        _wait(
            lambda: all(sum(t > now for t, _ in list(q)) >= n for q in queues),
            what=f"{n} lit watch frames",
        )

    def tee_watch(self, on: bool) -> None:
        ball = self.source.truth["ball_at_rest"]["cameras"]
        zones = {c: TeeZone(ball[c]["x"], ball[c]["y"], 30.0) for c in ("a", "b")}
        self.app.command(cmd.SetTeeWatch(on, TeeWatchConfig(zones=zones)))  # type: ignore[arg-type]
        self.events.wait(out.TeeEvent, pred=lambda e: e.enabled is on)

    def run(self) -> None:
        self.app.command(cmd.RunSessionCalibration(level_reference="mat"))

    def end(self) -> None:
        if not self.ended:
            self.ended = True
            self.app.end()

    def folder(self) -> Path:
        assert self.app.session is not None
        return self.app.session.folder

    def record(self, number: int) -> dict[str, Any]:
        path = self.folder() / "calibrations" / f"{number:04d}_calibration" / "calibration.json"
        _wait(path.is_file, what=f"calibration record {number}")
        return json.loads(path.read_text("utf-8"))

    def results(self, n: int = 1) -> list[Any]:
        """``n`` events with the result of a solve job."""
        return self.events.wait(
            out.CalibrationStatusEvent,
            n,
            timeout=20.0,
            pred=lambda e: e.text.startswith("Session calibration ok ("),
        )

    def message(self, text: str) -> str:
        """The first message for the user that has ``text``."""
        return self.events.wait(out.Message, pred=lambda e: text in e.text)[0].text

    def arm_lines(self) -> list[str]:
        """The commands that arm, extend, open the gate or flash (after the end of the app)."""
        return [c for c in _sent(self.app) if is_arm_command(c)]


Start = Callable[..., Rig]


def _store(root: Path, source: Source) -> Path:
    """The calibration store of a data root: the exact cameras of the scene, the fixture."""
    store = root / "calibrations"
    cam = synthetic_camera_calibration(source.scene.rig, calibration_id="cam-exact")
    save_camera_calibration(exact_result(cam), store, active=True)
    _write_test_fixture(store)
    return store


def _setup(source: Source, proto: int) -> tuple[SimSetup, SessionPlayer]:
    # The first shot of the session is due after 1 h: no shot in these tests.
    player = SessionPlayer(source.session, watch=False, first_s=3600.0)
    player.calibration = source.calibration
    player._watch.on_tee.append(source.ball)
    player._watch.absent.append(source.empty)
    return make_sim_setup(seed=13, player=player, proto=proto), player


@pytest.fixture
def start(tmp_path: Path, source: Source) -> Iterator[Start]:
    made: list[Rig] = []

    def make(proto: int = 6, *, tee_watch: bool = True) -> Rig:
        s, player = _setup(source, proto)
        try:
            _store(tmp_path, source)
            app, events = start_app(tmp_path, s)
        except BaseException:
            s.close()
            raise
        rig = Rig(s, player, source, app, events)
        made.append(rig)
        if tee_watch:
            rig.tee_watch(True)
        return rig

    yield make
    for rig in made:
        rig.end()
        rig.s.close()


def _angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    return math.degrees(math.acos(float(np.clip(np.dot(a, b), -1.0, 1.0))))


def _check_result(rig: Rig, result: dict[str, Any]) -> None:
    """The aim, the level, the distance and the position of the fixture against the truth."""
    truth = rig.source.scene.geometry
    assert result["status"] == "ok" and result["reasons"] == []
    r = np.asarray(result["R_unit_fixture"], dtype=float)
    t = np.asarray(result["t_unit_fixture"], dtype=float)
    assert _angle_deg(r[:, 0], truth.R_unit_fixture[:, 0]) < LIMIT_DEG  # the aim
    assert _angle_deg(r[:, 2], truth.R_unit_fixture[:, 2]) < LIMIT_DEG  # the level
    assert abs(result["distance_m"] - truth.distance_m) * 1000.0 < LIMIT_MM
    assert np.linalg.norm(t - truth.t_unit_fixture) * 1000.0 < LIMIT_MM


def _result_file(rig: Rig, record: dict[str, Any]) -> Path:
    return rig.folder() / "calibrations" / f"{record['session_calibration_id']}.json"


def test_the_session_records_its_aim_its_level_and_its_distance(start: Start) -> None:
    """The complete flow. The fixture is on the mat: the watch frames show it too."""
    rig = start()
    ctl, cal, events = rig.ctl, rig.cal, rig.events
    rig.watch(rig.fixture_frames)
    rig.app.command(cmd.SetSessionCalibrationState(True))  # "Lock ball gate (fixture on mat)"
    rig.arm()
    end_us = ctl._arm_end_us
    rig.run()
    _wait(lambda: ctl._cal is not None and ctl._cal.triggered >= 2, what="calibration frame 2")
    assert cal.session_cal_active and rig.app.core.tee_may_open() != ""  # the lock
    (event,) = rig.results()
    assert event.session_cal_active is True
    assert abs(event.distance_m - 0.6) * 1000.0 < LIMIT_MM
    # The watch frames come again and show the fixture: the state stays, the gate is locked.
    rig.wait_lit(12)
    assert cal.session_cal_active and not ctl.gate_open
    assert ctl.armed and ctl._arm_end_us == end_us  # the arm time did not change
    # The fixture is not in the image any more: the state ends, the result stays.
    rig.watch(rig.source.empty)
    _wait(lambda: not cal.session_cal_active, what="the end of the state")
    assert events.of(out.CalibrationStatusEvent)[-1].status == "ok"
    assert ctl._arm_end_us == end_us
    assert events.of(out.TeeEvent, lambda e: e.gate == "open") == []
    assert events.of(out.FaultRaised) == []
    rig.end()

    assert rig.arm_lines() == ["ready 300", CALFRAMES]
    for camera in ("a", "b"):
        assert rig.s.layers[camera].source.tags["calibration"] == 8  # type: ignore[attr-defined]

    record = rig.record(1)
    folder = rig.folder() / "calibrations" / "0001_calibration"
    assert record["status"] == "ok" and record["error"] is None
    lines = [json.loads(ln[1:]) for ln in (folder / "link.txt").read_text("utf-8").splitlines()]
    assert [(r["ev"], r["frames"]) for r in lines if r["t"] == "cal"] == [("start", 8), ("end", 8)]
    calframes = [r for r in lines if r["t"] == "calframe"]
    assert [r["frame"] for r in calframes] == list(range(8))
    for camera in ("a", "b"):
        frames = record["cameras"][camera]["frames"]
        assert [f["status"] for f in frames] == ["ok"] * 8
        assert [f["trigger_us"] for f in frames] == [r["camera_us"] for r in calframes]
        assert [f["flash_us"] for f in frames] == [r["flash_us"] for r in calframes]
        assert all(len(f["flash_us"]) == 8 and f["trigger_utc"] for f in frames)
        # The images of the 8 frames, in their sequence.
        for k in range(8):
            image = read_png(folder / f"cam_{camera}_{k}.png")
            assert np.array_equal(image, rig.source.calibration[k][camera])
    settings = record["settings"]["controller"]
    assert {k: v for k, v in settings.items() if k.startswith("cal_flash_")} == {
        "cal_flash_count": 8,
        "cal_flash_width_us": 40,
        "cal_flash_period_us": 1500,
    }

    _check_result(rig, json.loads(_result_file(rig, record).read_text("utf-8")))
    session = json.loads((rig.folder() / "session.json").read_text("utf-8"))
    (entry,) = session["session_calibrations"]
    assert entry["session_calibration_id"] == record["session_calibration_id"]
    assert entry["calibration_number"] == 1
    _check_result(rig, entry)


def test_the_result_comes_before_the_presence_check_ends_the_state(start: Start) -> None:
    """A played session: the watch frames show the ball on the tee and never the fixture. The
    presence check gives "absent", but not before the solve job ends (calibration-fixture-spec.md
    section 14.6): the result is not lost. Then the tee watcher opens the gate for the ball."""
    rig = start()
    rig.app.command(cmd.SetSessionCalibrationState(True))
    rig.arm()
    rig.run()
    (result,) = rig.results()
    assert result.session_cal_active is True
    _wait(lambda: not rig.cal.session_cal_active, what="the end of the state")
    rig.events.wait(out.TeeEvent, pred=lambda e: e.gate == "open")
    last = rig.events.of(out.CalibrationStatusEvent)[-1]
    assert last.status == "ok" and last.session_calibration_id == result.session_calibration_id
    assert last.movement != "moved"
    rig.end()
    assert rig.record(1)["status"] == "ok"
    assert rig.arm_lines() == ["ready 300", CALFRAMES, "ball present"]
    _check_result(rig, json.loads(_result_file(rig, rig.record(1)).read_text("utf-8")))


def test_an_open_gate_closes_before_the_frames(start: Start) -> None:
    """The user did not lock the gate and the tee watcher opened it. The session calibration
    closes it first; the frames then come, with the same arm.

    The status can be "partial" here: see
    ``test_a_watch_run_of_one_frame_before_the_calibration_frames`` (it depends on the time
    between the images and the records)."""
    rig = start()
    rig.arm()
    rig.events.wait(out.TeeEvent, pred=lambda e: e.gate == "open")
    end_us = rig.ctl._arm_end_us
    rig.watch(rig.fixture_frames)
    rig.run()
    rig.results()
    assert not rig.ctl.gate_open and rig.ctl._arm_end_us == end_us
    rig.end()
    assert rig.arm_lines() == ["ready 300", "ball present", CALFRAMES]
    sent = _sent(rig.app)
    assert sent.index("ball present") < sent.index("ball absent") < sent.index(CALFRAMES)
    assert rig.record(1)["status"] in ("ok", "partial")


ONE_FRAME_FAULT = pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="TeeManager.on_cal: when the camera delay is not known from a shot, it takes the delay "
    "of the newest watch run only. calframes stopped that run after one frame, before the image "
    "of camera B: 0 ms is used. The watch image is then taken as calibration frame 0, and "
    "calibration frame 7 is not found.",
)


@pytest.mark.parametrize("known", [True, pytest.param(False, marks=ONE_FRAME_FAULT)])
def test_a_watch_run_of_one_frame_before_the_calibration_frames(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, known: bool
) -> None:
    """The times of ``test_an_open_gate_closes_before_the_frames`` without threads: ``ball
    absent`` starts a new watch run, and ``calframes`` stops it after its frame 0. The ``cal``
    start record comes 32.5 ms after that trigger: after the image of camera A (30 ms) and
    before that of camera B (34 ms). ``known``: the camera delays are known from before."""
    t = CalRig(tmp_path, monkeypatch)
    if known:
        t.core.tee._stored = {"a": 30e6, "b": 34e6}
    t.gap_s = 0.0375
    t.watch_stop("ball present")
    t.state(gate="open", watch=False)
    fed = t.w.count("feed")
    begin = t.now + 0.5
    t.rig.clock.set_ns(round(begin * 1e9))
    t.watch_start(begin)
    t.state(gate="closed", watch=True)
    t.frame_i = 1
    t.run()
    t.push("a", begin + 0.030, cal_image("a", 99))  # the images of the watch frame
    first = t.start()
    t.push("b", begin + 0.034, cal_image("b", 99))
    t.frames(first, 7)
    last = first + 7 * CAL_PERIOD_S
    t.frame(7, last, cameras="")
    t.end()
    t.state(gate="closed", watch=True)
    t.watch_start(last + 0.020)
    t.push("a", last + 0.030, cal_image("a", 7))
    t.push("b", last + 0.034, cal_image("b", 7))
    t.wait(0.3)
    assert t.solves == [ALL]
    assert t.w.count("feed") == fed + 2  # the two watch images, no calibration frame


def test_protocol_5_uses_the_lit_watch_frames(start: Start) -> None:
    """Firmware 0.7.0: the flow with the lit watch frames, no command, a correct result."""
    rig = start(5)
    rig.watch(rig.fixture_frames)
    rig.app.command(cmd.SetSessionCalibrationState(True))
    rig.arm()
    rig.run()
    rig.results()
    assert "lit watch frames of camera A" in rig.message("Session calibration #1: ")
    rig.end()
    assert rig.arm_lines() == ["ready 300"]
    assert not [c for c in _sent(rig.app) if "calframes" in c]
    record = rig.record(1)
    assert record["status"] == "ok"
    for camera in ("a", "b"):
        frames = record["cameras"][camera]["frames"]
        assert frames and all(f["trigger_us"] is None and f["flash_us"] == [] for f in frames)
        assert "calibration" not in rig.s.layers[camera].source.tags  # type: ignore[attr-defined]
    _check_result(rig, json.loads(_result_file(rig, record).read_text("utf-8")))


def test_stop_ends_the_frames_and_the_next_arm_calibrates(start: Start) -> None:
    rig = start()
    ctl = rig.ctl
    rig.watch(rig.fixture_frames)
    rig.app.command(cmd.SetSessionCalibrationState(True))
    rig.arm()
    rig.run()
    _wait(lambda: ctl._cal is not None and ctl._cal.triggered >= 2, what="calibration frame 2")
    rig.app.command(cmd.Stop())
    text = rig.message("Session calibration #1 not done: ")
    assert "the strobe was stopped (Stop)." in text
    _wait(lambda: not ctl.armed and ctl._cal is None, what="disarmed")
    first = len(ctl._cal_starts)
    assert 1 <= first < 8
    record = rig.record(1)
    assert record["status"] in ("partial", "failed") and "stopped" in record["error"]
    assert not _result_file(rig, record).exists() and rig.cal.solve_result is None

    # The next arm: 8 more frames (less than 16 in 60 s with those of the first command).
    rig.arm()
    rig.run()
    (result,) = rig.results()
    assert len(ctl._cal_starts) == first + 8
    assert rig.record(2)["status"] == "ok"
    rig.end()
    assert rig.arm_lines() == ["ready 300", CALFRAMES, "ready 300", CALFRAMES]
    sent = _sent(rig.app)
    k = sent.index(CALFRAMES)
    # The first arm command after the stop is the Ready key of the user.
    after = sent[sent.index("stop", k) :]
    assert [c for c in after if is_arm_command(c)] == ["ready 300", CALFRAMES]
    session = json.loads((rig.folder() / "session.json").read_text("utf-8"))
    (entry,) = session["session_calibrations"]
    assert entry["session_calibration_id"] == result.session_calibration_id
    assert entry["calibration_number"] == 2


def test_the_controller_refuses_the_third_command_in_60_s(start: Start) -> None:
    """16 calibration frames in each 60 s (rule R14): the user gets the text of the controller,
    and the app does not send the command again."""
    rig = start()
    rig.watch(rig.fixture_frames)
    rig.app.command(cmd.SetSessionCalibrationState(True))
    rig.arm()
    for n in (1, 2):
        rig.run()
        rig.results(n)
    rig.run()
    text = rig.message("Session calibration #3 not done: ")
    assert "No more calibration frames are permitted in this 60 s (16 in each 60 s)." in text
    assert len(rig.ctl._cal_starts) == 16
    assert rig.ctl.armed and rig.cal.session_cal_active and not rig.ctl.gate_open
    rig.wait_lit(12)  # the app does nothing more by itself
    assert rig.cal._run is None
    assert rig.events.of(out.CalibrationStatusEvent)[-1].status == "ok"  # the result of #2
    rig.end()
    assert rig.arm_lines() == ["ready 300", CALFRAMES, CALFRAMES, CALFRAMES]
    assert [rig.record(n)["status"] for n in (1, 2, 3)] == ["ok", "ok", "failed"]


@pytest.mark.parametrize(
    ("case", "text", "arm"),
    [
        ("no arm", "the strobe is not armed. Arm the strobe (Ready key)", []),
        ("no tee watch", "the tee watch does not operate for this arm.", ["ready 300"]),
        ("bench arm", "a bench arm has no calibration frames.", ["ready bench 300"]),
    ],
)
def test_a_refusal_sends_nothing(start: Start, case: str, text: str, arm: list[str]) -> None:
    rig = start(tee_watch=case != "no tee watch")
    if case == "bench arm":
        rig.app.command(cmd.BenchArm(seconds=300, confirmed=True))
        _wait(lambda: rig.app.core.arm.controller == "bench", what="the bench arm")
    elif case == "no tee watch":
        push_ready(rig.app)
        _wait(lambda: rig.app.core.arm.controller == "armed", what="the arm")
    rig.run()
    assert text in rig.message("Session calibration not started: ")
    assert not rig.cal.session_cal_active and rig.cal._run is None
    rig.end()
    assert rig.arm_lines() == arm
    assert not (rig.folder() / "calibrations").exists()


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
@pytest.mark.parametrize("proto", [6, 5])
def test_the_window_shows_the_text_for_the_controller(
    tmp_path: Path, source: Source, proto: int
) -> None:
    """The calibration window with the real core: the instructions of the session tab after the
    link is ready, and the refusal of a session calibration without an arm."""
    from ui_rig import process_events, qapp

    from flopshot.core.app import SessionParams
    from flopshot.link.transport import TcpTransport
    from flopshot.ui.bridge import AppProxy
    from flopshot.ui.calibration_window import (
        CALIBRATION_FRAMES_TEXT,
        WATCH_FRAMES_TEXT,
        CalibrationWindow,
    )

    qapp()
    s, _player = _setup(source, proto)
    store = _store(tmp_path, source)

    def factory(params: Any, listeners: Any) -> CaptureApp:
        return CaptureApp(
            params, TcpTransport("127.0.0.1", s.server.port), s.cameras, listeners=listeners
        )

    proxy = AppProxy(factory, autostart_timer=False)
    win = CalibrationWindow(proxy, calibration_root=store)

    def shows(pred: Callable[[], bool]) -> Callable[[], bool]:
        def check() -> bool:
            proxy.drain()
            process_events()
            return pred()

        return check

    try:
        assert win.session_notice.text() == CALIBRATION_FRAMES_TEXT  # no controller yet
        assert proxy.start_session(SessionParams("window", tmp_path, players=["Jordan"]))
        _wait(shows(lambda: bool(proxy.running and proxy.link_status.ready)), what="the link")
        want = CALIBRATION_FRAMES_TEXT if proto == 6 else WATCH_FRAMES_TEXT
        known = lambda: getattr(proxy.calibration_status, "calibration_frames", None)  # noqa: E731
        _wait(shows(lambda: known() is not None), what="the event of the controller")
        assert known() is (proto == 6)
        assert win.session_notice.text() == want
        win.run_session_calibration()  # the button, without an arm
        refusal = "The strobe is not armed" if proto == 6 else "no lit watch frames"
        _wait(
            shows(lambda: refusal.lower() in win.sess_reasons_label.text().lower()),
            what="the refusal",
        )
        assert win.session_notice.text() == want
    finally:
        proxy.end_session()
        proxy.wait_worker(30.0)
        proxy.drain()
        win.close()
        s.close()
    assert not [ln for ln in s.server.controller.lines_received if is_arm_command(ln)]
