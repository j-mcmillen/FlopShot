"""The kept tee watcher settings and the kept arm time at the start of a session (issue #555):
``SessionParams.tee_watch`` and ``SessionParams.arm_time_s``. They do not arm."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig
from integration_rig import SimSetup, crash, session_folder, start_app
from tee_fake import FakeTeeWatcher

from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import tee as core_tee
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.link.linklog import SENT, read_link_log
from flopshot.runner.simulate import TEE_BALL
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


def connect(rig: Rig) -> None:
    for camera in ("a", "b"):
        rig.frames.is_connected[camera] = True
        rig.core.handle(CameraEvent(camera, "connected", rig.clock.now_ns(), "Camera", {}))
    rig.run_jobs()


def last_event(rig: Rig) -> out.TeeEvent:
    return rig.of(out.TeeEvent)[-1]


def test_kept_settings_are_the_settings_of_the_session(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    event = last_event(rig)
    assert event.kept and event.config_enabled and event.config == config()
    assert rig.link.commands == [] and not rig.core.armed
    assert core_tee.KEPT_ZONES_TEXT in rig.messages("info")
    assert not rig.messages("warning")
    rig.written()
    stored = read_tee_settings(read_session_info(rig.session.folder))
    assert stored == (True, config(), [])


def test_a_set_tee_watch_of_the_session_ends_kept(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    rig.core.handle(cmd.SetTeeWatch(True, config()))
    assert not last_event(rig).kept and last_event(rig).config == config()


def test_the_kept_settings_go_to_the_controller_in_idle_only(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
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
    (warning,) = rig.messages("warning")
    assert "camera A" in warning and text in warning and "zone is not used" in warning


def test_no_zone_that_agrees_switches_the_watch_settings_off_again(tmp_path: Path) -> None:
    """The controller answered before the cameras connected: it has the settings for "on"."""
    rig = make_rig(tmp_path, rotation=0, connected=False)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config()))
    rig.ready(proto=3)
    rig.at(2.0)  # the tick sends the settings in IDLE
    rig.run_jobs()
    assert rig.link.settings["ball_gate"] == 1
    connect(rig)
    rig.at(3.0)
    rig.run_jobs()
    event = last_event(rig)
    assert event.config is not None and not event.config.zones
    assert event.reason.startswith("No tee zone")
    assert rig.link.settings["ball_gate"] == 0 and rig.link.settings["watch_hz"] == 0
    assert not [c for c in rig.link.commands if c.startswith(("ready", "ball"))]


def test_a_zone_that_the_user_saved_is_not_examined_for_the_image_size(tmp_path: Path) -> None:
    """``SetTeeWatch`` is as before: only the detector examines the image size."""
    rig = make_rig(tmp_path)
    sizes: dict[CameraId, tuple[int, int]] = {"a": (32, 8), "b": SIZE}
    rig.core.handle(cmd.SetTeeWatch(True, config(image_sizes=sizes)))
    assert set(rig.core.tee.config.zones) == {"a", "b"} and not rig.messages("warning")


def test_values_out_of_range_give_a_warning_and_a_good_value(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config(still_s=99.0, still_px=float("nan"))))
    used = rig.core.tee.config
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
    """Kept settings that agree with the test cameras of the simulated setup."""
    sizes = {c: v.layer.settings() for c, v in s.cameras.items()}
    return cmd.SetTeeWatch(
        True,
        TeeWatchConfig(
            zones={c: TeeZone(x, y, 60.0) for c, (x, y) in TEE_BALL.items()},  # type: ignore[misc]
            rotations={"a": 0, "b": 0},
            image_sizes={c: (d["width"], d["height"]) for c, d in sizes.items()},  # type: ignore[misc]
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
        settings = read_session_info(session_folder(tmp_path)).extra["settings"]
        assert settings["arm_time_s"] == 120 and settings["tee_watch"]["enabled"] is True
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
        settings = read_session_info(session_folder(tmp_path)).extra["settings"]
        assert "tee_watch" not in settings
    finally:
        app.end()


@pytest.mark.parametrize("stored", [True, False])
def test_a_continued_session_has_the_values_of_its_file(
    tmp_path: Path, tee_sim_setup: SimSetup, stored: bool
) -> None:
    """The kept values of the unit do not go in a continued session, also when its session.json
    has no tee watcher settings and no arm time."""
    own = cmd.SetTeeWatch(True, replace(kept_for(tee_sim_setup).config, still_s=2.5))
    first = {"tee_watch": own, "arm_time_s": 90} if stored else {}
    app, _events = start_with(tmp_path, tee_sim_setup, **first)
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
        tee_watch=kept_for(tee_sim_setup),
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
