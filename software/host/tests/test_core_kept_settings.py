"""The kept tee watcher settings and the kept arm time at the start of a session (issue #555):
``SessionParams.tee_watch`` and ``SessionParams.arm_time_s``. They do not arm."""

from __future__ import annotations

import contextlib
import json
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig
from integration_rig import (
    Events,
    SimSetup,
    crash,
    running_session_info,
    session_folder,
    start_app,
)
from tee_fake import FakeTeeWatcher

from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import tee as core_tee
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.link.linklog import SENT, read_link_log
from flopshot.link.protocol import dumps_record
from flopshot.link.transport import TcpTransport
from flopshot.runner.simulate import TEE_BALL, make_sim_setup
from flopshot.sim.stream import StreamShutters
from flopshot.storage.reader import read_session_info
from flopshot.storage.tee import read_tee_settings
from flopshot.teewatch.types import CameraId, TeeWatchConfig, TeeZone

ZONES: dict[CameraId, TeeZone] = {"a": TeeZone(8.0, 4.0, 2.0), "b": TeeZone(9.0, 4.0, 2.0)}
#: The image size of the cameras of ``core_rig`` (FakeFrames.settings).
SIZE = (16, 8)


def config(**changes: Any) -> TeeWatchConfig:
    base = TeeWatchConfig(
        zones=dict(ZONES), rotations={"a": 180, "b": 180}, image_sizes={"a": SIZE, "b": SIZE}
    )
    return replace(base, **changes)


# ---------------------------------------------------------------- the checks (no threads)


def make_rig(tmp_path: Path, rotation: int = 180, connected: bool = True) -> Rig:
    """The core at the start of a session, before the controller answered."""
    watcher = FakeTeeWatcher()
    rig = Rig(tmp_path, tee_factory=lambda: watcher)
    plain = rig.frames.settings
    rig.frames.is_connected = {"a": connected, "b": connected}

    def settings(camera: CameraId) -> dict[str, Any] | None:
        values = plain(camera) if rig.frames.is_connected[camera] else None
        return None if values is None else dict(values, rotation=rotation)

    rig.frames.settings = settings  # type: ignore[method-assign]
    return rig


def connect(rig: Rig, *cameras: CameraId) -> None:
    for camera in cameras or ("a", "b"):
        rig.frames.is_connected[camera] = True
        rig.core.handle(CameraEvent(camera, "connected", rig.clock.now_ns(), "Camera", {}))
    rig.run_jobs()


def zones_in_use(rig: Rig) -> set[str]:
    config = last_event(rig).config
    assert config is not None
    return set(config.zones)


def last_event(rig: Rig) -> out.TeeEvent:
    return rig.of(out.TeeEvent)[-1]


def test_a_kept_zone_waits_for_its_camera(tmp_path: Path) -> None:
    """No zone is used, and nothing goes in session.json, before a camera connected."""
    rig = make_rig(tmp_path)  # the camera gives settings, but no connect came in this session
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    event = last_event(rig)
    assert event.kept and event.config_enabled and event.saved_config == config()
    assert zones_in_use(rig) == set()
    assert "camera A and B is not used: the camera is not connected" in event.reason
    assert rig.link.commands == [] and not rig.core.armed
    assert not rig.messages("warning") and core_tee.KEPT_ZONES_TEXT not in rig.messages("info")
    rig.written()
    assert read_tee_settings(read_session_info(rig.session.folder)) is None


def test_kept_settings_are_the_settings_of_the_session(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    connect(rig, "a")
    assert zones_in_use(rig) == {"a"} and last_event(rig).saved_config == config()
    rig.written()
    stored = read_tee_settings(read_session_info(rig.session.folder))
    assert stored is not None and stored[0] and set(stored[1].zones) == {"a"}  # B is not examined
    connect(rig, "b")
    connect(rig)
    event = last_event(rig)
    assert event.kept and event.config_enabled and event.config == config()
    assert rig.link.commands == [] and not rig.core.armed
    assert rig.messages("info").count(core_tee.KEPT_ZONES_TEXT) == 1
    assert not rig.messages("warning")
    rig.written()
    stored = read_tee_settings(read_session_info(rig.session.folder))
    assert stored == (True, config(), [])


def test_a_set_tee_watch_of_the_session_ends_kept(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    connect(rig)
    rig.core.handle(cmd.SetTeeWatch(True, config()))
    assert not last_event(rig).kept and last_event(rig).config == config()


def test_the_kept_settings_go_to_the_controller_in_idle_only(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    connect(rig)
    rig.ready(proto=3)
    rig.at(2.0)  # the tick sends the settings in IDLE
    rig.run_jobs()
    words = {c.split()[0] for c in rig.link.commands}
    assert words <= {"stop", "get", "set", "time", "clock", "status"}, words
    assert "set ball_gate 1" in rig.link.commands and "set watch_hz 19" in rig.link.commands
    assert rig.link.commands.index("stop") < rig.link.commands.index("set ball_gate 1")


@pytest.mark.parametrize(
    ("changes", "text"),
    [
        ({"rotations": {"a": 0, "b": 180}}, "was saved with the rotation 0 degrees"),
        (
            {"image_sizes": {"a": (32, 8), "b": SIZE}},
            "is for 32 x 8 images, but the camera now gives 16 x 8 images",
        ),
        ({"rotations": {"b": 180}}, "has no saved rotation or no saved image size"),
        ({"image_sizes": {"b": SIZE}}, "has no saved rotation or no saved image size"),
    ],
)
@pytest.mark.parametrize("connected", [True, False])
def test_a_zone_that_does_not_agree_is_not_used(
    tmp_path: Path, changes: dict[str, Any], text: str, connected: bool
) -> None:
    """The cameras connect after the start of the core: the check comes again then."""
    rig = make_rig(tmp_path, connected=connected)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config(**changes)))
    connect(rig)
    connect(rig)  # a second connect gives no second message
    event = last_event(rig)
    assert event.kept and event.config is not None and set(event.config.zones) == {"b"}
    assert event.saved_config == config(**changes)  # the windows do not lose the zone
    (warning,) = rig.messages("warning")
    assert "camera A" in warning and text in warning and "zone is not used" in warning


def test_no_zone_that_agrees_leaves_the_tee_watcher_off(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, rotation=0, connected=False)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    rig.ready(proto=3)
    for t in (2.0, 3.0):  # before and after the cameras connected
        rig.at(t)
        rig.run_jobs()
        assert not [c for c in rig.link.commands if c.startswith(("ready", "ball", "set ball_g"))]
        connect(rig)
    assert zones_in_use(rig) == set() and last_event(rig).reason.startswith("No tee zone")


def arm(rig: Rig, t: float) -> None:
    rig.at(t)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    gate = "closed" if "set ball_gate 1" in rig.link.commands else None
    record = {"t": "state", "state": "ready", "mode": "normal", "seconds": 300}
    rig.feed([dumps_record({**record, "gate": gate, "watch": False})])
    assert rig.core.armed


def test_r_before_the_cameras_arms_as_without_kept_settings(tmp_path: Path) -> None:
    """F1, F2: no camera at R. The tee watcher is off for the arm, and the cameras that connect
    during the arm do not change it. The next arm uses the zones."""
    rig = make_rig(tmp_path, connected=False)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    rig.ready(proto=3)
    arm(rig, 2.0)
    assert "set ball_gate 1" not in rig.link.commands
    waits = [m for m in rig.messages("warning") if "is not used for this arm" in m]
    assert len(waits) == 2 and "camera A" in waits[0] and "camera B" in waits[1]
    sent = list(rig.link.commands)
    connect(rig)
    for t in (3.0, 6.0, 9.0):
        rig.at(t)
        rig.run_jobs()
    assert rig.link.commands == sent and rig.core.armed  # no stop, no set
    assert zones_in_use(rig) == set()
    assert last_event(rig).reason == "The kept tee zone is used from the next arm."
    # An Apply of another value during the arm does not take the zones into the arm.
    rig.core.handle(cmd.SetTeeWatch(True, config(still_s=2.0), zones_examined=False))
    rig.run_jobs()
    assert zones_in_use(rig) == set() and rig.link.commands == sent
    rig.core.handle(cmd.Stop())
    rig.run_jobs()
    rig.feed([dumps_record({"t": "state", "state": "idle", "why": "stop"})])
    arm(rig, 12.0)
    after = rig.link.commands[len(sent) :]
    ready = next(i for i, c in enumerate(after) if c.startswith("ready"))
    assert after.index("set ball_gate 1") < ready and zones_in_use(rig) == {"a", "b"}


def test_a_late_camera_does_not_come_into_an_arm_with_the_tee_watcher(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, connected=False)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    rig.ready(proto=3)
    connect(rig, "a")
    arm(rig, 2.0)
    assert "set ball_gate 1" in rig.link.commands
    connect(rig, "b")
    assert zones_in_use(rig) == {"a"} and rig.core.tee._configured is not None
    assert set(rig.core.tee._configured.zones) == {"a"}  # the health check does not wait for B
    texts = [m for m in rig.messages("info") if "from the next arm" in m]
    assert texts == [core_tee.KEPT_ZONE_NEXT_ARM_TEXT.format(camera="B")]


@pytest.mark.parametrize("change", ["rotation", "width"])
def test_a_camera_that_reconnects_is_examined_again(tmp_path: Path, change: str) -> None:
    """A camera that is lost after a good check keeps its zone, as a zone that the user saved."""
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    connect(rig)
    rig.core.handle(CameraEvent("a", "disconnected", rig.clock.now_ns(), "Camera", {}))
    rig.frames.is_connected["a"] = False
    connect(rig, "b")
    assert zones_in_use(rig) == {"a", "b"}
    good = rig.frames.settings
    rig.frames.settings = lambda c: {**(good(c) or {}), change: 0 if change == "rotation" else 32}  # type: ignore[method-assign]
    connect(rig, "a")
    assert zones_in_use(rig) == {"b"}
    rig.frames.settings = good  # type: ignore[method-assign]
    connect(rig, "a")
    assert zones_in_use(rig) == {"a", "b"}


def test_a_camera_that_does_not_tell_its_rotation_does_not_get_a_kept_zone(tmp_path: Path) -> None:
    rig = Rig(tmp_path, tee_factory=FakeTeeWatcher)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    connect(rig)
    assert zones_in_use(rig) == set()
    assert "does not tell its rotation" in rig.messages("warning")[0]


@pytest.mark.parametrize("examined", [True, False])
def test_an_edit_does_not_end_the_check_of_a_zone_that_waits(
    tmp_path: Path, examined: bool
) -> None:
    """F10: an Apply of the settings window (not examined), or a Save of the setup preview
    without a picture of the camera (no image size), before the camera connects."""
    rig = make_rig(tmp_path, connected=False)
    kept = config(image_sizes={"a": (32, 8), "b": SIZE})
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, kept))
    if examined:
        edit = replace(kept, still_s=2.0, image_sizes={}, rotations={})
    else:
        edit = replace(kept, still_s=2.0)
    rig.core.handle(cmd.SetTeeWatch(True, edit, zones_examined=examined))
    assert not last_event(rig).kept and zones_in_use(rig) == set()
    assert last_event(rig).saved_config == replace(kept, still_s=2.0)
    connect(rig)
    assert zones_in_use(rig) == {"b"}
    assert any("is for 32 x 8 images" in m for m in rig.messages("warning"))
    rig.written()
    stored = read_tee_settings(read_session_info(rig.session.folder))
    assert stored is not None and set(stored[1].zones) == {"b"}


def test_a_save_with_a_picture_uses_the_zone(tmp_path: Path) -> None:
    """The user examined the zone: it is used, also when the driver tells another image size."""
    rig = make_rig(tmp_path)
    kept = config(image_sizes={"a": (32, 8), "b": SIZE})
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, kept))
    connect(rig)
    assert zones_in_use(rig) == {"b"}
    rig.core.handle(cmd.SetTeeWatch(True, kept))
    assert zones_in_use(rig) == {"a", "b"} and not last_event(rig).kept


def test_a_zone_that_the_user_saved_is_not_examined_for_the_image_size(tmp_path: Path) -> None:
    """``SetTeeWatch`` is as before: only the detector examines the image size."""
    rig = make_rig(tmp_path)
    sizes: dict[CameraId, tuple[int, int]] = {"a": (32, 8), "b": SIZE}
    rig.core.handle(cmd.SetTeeWatch(True, config(image_sizes=sizes)))
    assert set(rig.core.tee.config.zones) == {"a", "b"} and not rig.messages("warning")


def test_values_out_of_range_give_a_warning_and_a_good_value(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config(still_s=99.0, still_px=float("nan"))))
    used = rig.core.tee.saved_config
    assert used.still_s == 3.0 and used.still_px == TeeWatchConfig().still_px
    assert len(rig.messages("warning")) == 2


@pytest.mark.parametrize("bad", [object(), cmd.SetTeeWatch(True, None)])  # type: ignore[arg-type]
def test_settings_of_a_wrong_type_give_a_warning_and_the_default(tmp_path: Path, bad: Any) -> None:
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(bad)
    assert not rig.core.tee.enabled and not rig.core.tee.kept
    assert len(rig.messages("warning")) == 1


def test_a_kept_tee_watcher_without_a_zone_is_off(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, TeeWatchConfig(still_s=2.0)))
    assert not rig.core.tee.enabled and rig.core.tee.config.still_s == 2.0
    assert core_tee.KEPT_ZONES_TEXT not in rig.messages("info")


# ---------------------------------------------------------------- the app and the simulator


def kept_for(s: SimSetup) -> cmd.SetTeeWatch:
    """Kept settings that agree with the test cameras of the simulated setup. The test cameras
    tell a rotation here, as the real cameras (they do not turn their frames)."""
    sizes: dict[Any, tuple[int, int]] = {}
    for camera, service in s.cameras.items():
        plain = service.layer.settings
        service.layer.settings = lambda plain=plain: {**plain(), "rotation": 0}  # type: ignore[method-assign]
        values = plain()
        sizes[camera] = (values["width"], values["height"])
    return cmd.SetTeeWatch(
        True,
        TeeWatchConfig(
            zones={c: TeeZone(x, y, 60.0) for c, (x, y) in TEE_BALL.items()},  # type: ignore[misc]
            rotations={"a": 0, "b": 0},
            image_sizes=sizes,
        ),
    )


def start_with(tmp_path: Path, s: SimSetup, **params: Any) -> tuple[CaptureApp, Any]:
    return start_app(
        tmp_path,
        s,
        tee_factory=FakeTeeWatcher,
        params=SessionParams("kept", tmp_path, **params),
    )


def sent_lines(app: CaptureApp) -> list[str]:
    """The lines to the controller without the clock measurement (its own thread sends it)."""
    assert app.session is not None
    lines = [
        ln.line.split(" ", 1)[1]
        for ln in read_link_log(app.session.folder / "link.log")
        if ln.direction == SENT and ln.line.startswith("@")
    ]
    return [c for c in lines if c.split()[0] != "clock"]


def wait_for_line(app: CaptureApp, start: str) -> list[str]:
    deadline = time.monotonic() + 10.0
    while not any(c.startswith(start) for c in sent_lines(app)):
        assert time.monotonic() < deadline, f"not sent: {start}"
        time.sleep(0.02)
    return sent_lines(app)


def test_the_lines_from_the_session_start_to_the_first_arm(
    tmp_path: Path, tee_sim_setup: SimSetup
) -> None:
    sim = tee_sim_setup.server.controller
    app, events = start_with(
        tmp_path, tee_sim_setup, tee_watch=kept_for(tee_sim_setup), arm_time_s=120
    )
    try:
        wait_for_line(app, "set ball_hold_s")
        time.sleep(0.5)  # a wrong arm command would come now
        before = sent_lines(app)
        changes = [c for c in before if c.split()[0] in ("stop", "set", "ready", "ball")]
        assert changes[0] == "stop" and changes.count("stop") == 1
        assert "set ball_gate 1" in changes and "set watch_hz 19" in changes
        assert not [c for c in before if c.split()[0] in ("ready", "ball", "calframes", "manual")]
        assert not sim.armed
        assert not events.of(out.ArmState, lambda e: e.armed)
        app.command(cmd.Ready())  # the first R
        lines = wait_for_line(app, "ready")
        assert [c for c in lines if c.startswith("ready")] == ["ready 120"]
        assert lines.index("set ball_gate 1") < lines.index("ready 120")
        events.wait(out.TeeEvent, pred=lambda e: e.enabled and e.gate == "closed" and e.kept)
        settings = running_session_info(app).extra["settings"]
        assert settings["arm_time_s"] == 120 and settings["tee_watch"]["enabled"] is True
    finally:
        app.end()


@pytest.mark.parametrize(("missing", "late"), [("b", False), ("ab", False), ("ab", True)])
def test_a_missing_camera_gives_no_fault_after_r(tmp_path: Path, missing: str, late: bool) -> None:
    """F1 and F2: stream mode, camera B (or each camera) does not open. The strobe stays armed
    after the health check, also when the cameras connect during the arm (``late``). Without a
    camera the lines are those of a session without kept settings."""
    with contextlib.closing(make_sim_setup(seed=3, stream=StreamShutters())) as s:
        kept = kept_for(s)
        there = threading.Event()
        for camera in missing:
            layer = s.cameras[camera].layer  # type: ignore[index]

            def late_open(*args: Any, plain: Any = layer.open, **kw: Any) -> Any:
                if not there.is_set():
                    raise OSError("no camera")
                return plain(*args, **kw)

            layer.open = late_open  # type: ignore[method-assign]
        events = Events()
        app = CaptureApp(
            SessionParams("kept", tmp_path, tee_watch=kept),
            TcpTransport("127.0.0.1", s.server.port),
            s.cameras,
            listeners=[events],
            tee_factory=FakeTeeWatcher,
        )
        app.start()
        try:
            events.wait(out.ArmState, pred=lambda e: e.state != "stopped" and not e.unconfirmed)
            if missing == "b":
                events.wait(out.TeeEvent, pred=lambda e: e.config and set(e.config.zones) == {"a"})
            app.command(cmd.Ready())
            lines = wait_for_line(app, "ready")
            events.wait(out.ArmState, pred=lambda e: e.armed)
            assert ("set ball_gate 1" in lines) is (missing == "b")
            if late:
                there.set()
                events.wait(out.CameraStatus, 2, pred=lambda e: e.connected)
            time.sleep(4.5)  # the health check: 2 s of grace, then 1 s without a frame
            words = ("stop", "ready") if missing == "b" else ("stop", "ready", "ball")
            sent = [c for c in sent_lines(app) if c.split()[0] in words]
            assert sent == ["stop", "ready 300"]
            assert events.of(out.ArmState)[-1].armed
            waits = events.of(out.Message, lambda e: "is not used for this arm" in e.text)
            assert [m.text.split(" is ")[0][-1] for m in waits] == [c.upper() for c in missing]
        finally:
            app.end()


@pytest.mark.parametrize("bad", [9, 601, 30.5, "120", True])
def test_a_bad_arm_time_gives_a_warning_and_the_default(
    tmp_path: Path, sim_setup: SimSetup, bad: Any
) -> None:
    app, events = start_with(tmp_path, sim_setup, arm_time_s=bad)
    try:
        assert app.core is not None and app.core.arm.arm_time_s == 300
        (message,) = events.of(out.Message, lambda e: "kept arm time" in e.text)
        assert message.level == "warning" and "300 s" in message.text
    finally:
        app.end()


def test_without_kept_values_the_session_is_as_before(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, events = start_with(tmp_path, sim_setup)
    try:
        assert app.core is not None and app.core.arm.arm_time_s == 300
        assert not events.of(out.TeeEvent, lambda e: e.kept or e.config is not None)
        settings = running_session_info(app).extra["settings"]
        assert "tee_watch" not in settings
    finally:
        app.end()


@pytest.mark.parametrize("stored", [True, False])
def test_a_continued_session_has_the_values_of_its_file(
    tmp_path: Path, tee_sim_setup: SimSetup, stored: bool
) -> None:
    """The kept values of the unit do not go in a continued session, also when its session.json
    has no tee watcher settings and no arm time."""
    kept = kept_for(tee_sim_setup)
    own = cmd.SetTeeWatch(True, replace(kept.config, still_s=2.5))
    first = {"tee_watch": own, "arm_time_s": 90} if stored else {}
    app, _events = start_with(tmp_path, tee_sim_setup, **first)
    if stored:
        wait_for_line(app, "set ball_hold_s")  # the zones were examined
    crash(app)
    folder = session_folder(tmp_path)
    if not stored:
        data = json.loads((folder / "session.json").read_text(encoding="utf-8"))
        data["settings"].pop("arm_time_s")
        (folder / "session.json").write_text(json.dumps(data), encoding="utf-8")
    app, events = start_with(
        tmp_path,
        tee_sim_setup,
        continue_folder=folder,
        tee_watch=kept,
        arm_time_s=120,
    )
    try:
        assert app.core is not None
        assert app.core.arm.arm_time_s == (90 if stored else 300)
        assert app.core.tee.enabled is stored and not app.core.tee.kept
        assert not events.of(out.TeeEvent, lambda e: e.kept)
        if stored:
            assert app.core.tee.saved_config == own.config
    finally:
        app.end()
