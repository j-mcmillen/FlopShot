"""The tee zones on the page "Tee zones" and the tee watcher on the page Settings (issues #53, #54
and #623). The pages use the real ``AppProxy`` over the fake app: each round trip ends in a
``SetTeeWatch`` that the fake app records. Qt runs offscreen."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication
from ui_rig import UiRig, process_events

from flopshot.cameras.interface import Frame
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.teewatch.types import BallSpot, TeeView, TeeWatchConfig, TeeZone
from flopshot.ui import fake, live_view, tee_step, tee_zone
from flopshot.ui import tee_settings as tee
from flopshot.ui.page_frame import Page
from flopshot.ui.settings_catalog import NO_SESSION_TEXT, SectionKey
from flopshot.ui.settings_page import SettingsPage
from flopshot.ui.settings_sections import TeeWatchBox
from flopshot.ui.setup_steps import StepKey
from flopshot.ui.tee_step import TeeStepPage

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture(autouse=True)
def decode_in_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests run on the path of the product: the decode workers of the page (issue
    #367, review B3 of #384). ``tick`` reads the frames and takes the results of the workers."""
    monkeypatch.setattr(live_view, "DECODE_IN_WORKER", True)


def tick(window: TeeStepPage) -> None:
    """One read of the frames, as the timer does. With the decode workers: wait until each
    worker has done its frame, then one more read at the same clock takes the results."""
    window.update_frames()
    if window.workers:
        for worker in window.workers.values():
            assert worker.wait_idle(10.0)
        window.update_frames()


S = 1_000_000_000
WIDTH, HEIGHT = 1280, 800


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r
        r.window.tee_page.discard()


def tee_commands(app: fake.FakeApp) -> list[cmd.SetTeeWatch]:
    return [c for c in app.commands if isinstance(c, cmd.SetTeeWatch)]


def frame(camera: str, seq: int, now_ns: int) -> Frame:
    image = np.full((HEIGHT, WIDTH), 30, dtype=np.uint8)
    return Frame(camera, seq, now_ns + seq, image, "png-gray8", WIDTH, HEIGHT)  # type: ignore[arg-type]


def answer(rig: UiRig, **more: Any) -> cmd.SetTeeWatch:
    """The core reports the last ``SetTeeWatch``: then the zones are saved."""
    sent = tee_commands(rig.fake_app)[-1]
    more = {"config": sent.config, "config_enabled": sent.enabled, "enabled": sent.enabled} | more
    rig.emit(fake.tee_event("no_ball", t_ns=rig.proxy.now_ns(), **more))
    return sent


class FakeDetector:
    """A ``TeeWatcherLike`` for the overlay: a still ball at the zone centre of camera A."""

    def __init__(self) -> None:
        self.config: TeeWatchConfig | None = None
        self.fed: list[tuple[str, float, Any]] = []
        self.resets = 0

    def configure(self, config: TeeWatchConfig) -> None:
        self.config = config

    def reset(self) -> None:
        self.resets += 1

    def feed(self, camera: str, t: float, image: np.ndarray, lit: bool | None) -> TeeView:
        self.fed.append((camera, t, lit))
        zone = None if self.config is None else self.config.zones.get(camera)  # type: ignore[arg-type]
        if zone is None:
            return TeeView(camera, t, "no_ball", None, 0.0, None)  # type: ignore[arg-type]
        ball = BallSpot(zone.cx + 5, zone.cy, 20.0, 2.0, 0.0)
        return TeeView(camera, t, "still", ball, 1.2, None)  # type: ignore[arg-type]


def open_page(rig: UiRig, detector: Any = None) -> TeeStepPage:
    """The page "Tee zones" with a picture of each camera."""
    page = rig.window.tee_page
    page.detector = tee_zone.PreviewDetector(detector)
    now = rig.proxy.now_ns()
    rig.fake_app.frames = {"a": frame("a", 1, now), "b": frame("b", 1, now)}
    rig.window.resize(1366, 768)
    rig.window.show_step(StepKey.TEE_ZONES)
    page.timer.stop()  # the test reads the frames itself
    process_events()
    tick(page)
    process_events()
    return page


def mouse(view: live_view.CameraView, kind: QEvent.Type, point: QPointF) -> None:
    buttons = (
        Qt.MouseButton.NoButton
        if kind == QEvent.Type.MouseButtonRelease
        else (Qt.MouseButton.LeftButton)
    )
    event = QMouseEvent(
        kind,
        point,
        view.mapToGlobal(point),
        Qt.MouseButton.LeftButton,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(view, event)


def view_point(view: live_view.CameraView, x: float, y: float) -> QPointF:
    return tee_zone.to_view(x, y, view.image_target(), WIDTH)


# ---------------------------------------------------------------- the page "Tee zones"


def test_click_and_drag_set_a_zone_and_save_sends_set_tee_watch(rig: UiRig) -> None:
    app = rig.start()
    window = open_page(rig)
    view = window.views["a"]
    assert not view.image_target().isEmpty()
    centre = view_point(view, 640, 400)
    mouse(view, QEvent.Type.MouseButtonPress, centre)
    edge = view_point(view, 720, 400)
    mouse(view, QEvent.Type.MouseMove, edge)
    mouse(view, QEvent.Type.MouseButtonRelease, edge)
    zone = view.zone
    assert zone is not None and not view.zone_saved
    assert abs(zone.cx - 640) < 3 and abs(zone.cy - 400) < 3 and abs(zone.r - 80) < 3
    row = window.zone_rows["a"]
    assert row.zone() == zone
    assert "Save" in window.tee_label.text()
    view.grab()  # the overlay paints without an error
    window.save_button.click()
    sent = tee_commands(app)
    assert app.command_names()[-2:] == ["UserActivity", "SetTeeWatch"] and len(sent) == 1
    assert sent[0].enabled and sent[0].config.zones == {"a": zone}
    assert not view.zone_saved and window.tee_label.text().count("Saved") == 0
    answer(rig)
    assert view.zone_saved and window.zones_saved
    assert rig.proxy.tee_watch == sent[0]
    assert "on" in window.tee_label.text()


def test_a_click_without_a_drag_sets_the_centre_with_the_default_radius(rig: UiRig) -> None:
    rig.start()
    window = open_page(rig)
    view = window.views["b"]
    point = view_point(view, 100, 200)
    mouse(view, QEvent.Type.MouseButtonPress, point)
    mouse(view, QEvent.Type.MouseMove, point + QPointF(1, 0))  # a small move is a click
    mouse(view, QEvent.Type.MouseButtonRelease, point)
    assert view.zone is not None and view.zone.r == tee_zone.DEFAULT_ZONE_R_PX
    assert abs(view.zone.cx - 100) < 3 and abs(view.zone.cy - 200) < 3
    # A click beside the image does nothing.
    mouse(view, QEvent.Type.MouseButtonPress, QPointF(view.width() + 50, 1))
    assert abs(view.zone.cx - 100) < 3


def test_the_numeric_edit_and_clear_round_trip_to_set_tee_watch(rig: UiRig) -> None:
    rig.start()
    window = open_page(rig)
    row = window.zone_rows["b"]
    row.spins["cx"].setValue(5000.0)  # limited to the image (1280 x 800)
    row.spins["cy"].setValue(410.0)
    row.spins["r"].setValue(66.0)
    zone = window.views["b"].zone
    assert zone is not None and zone.cx == WIDTH - 1 and (zone.cy, zone.r) == (410.0, 66.0)
    window.save_button.click()
    assert answer(rig).config.zones == {"b": zone}
    row.clear_button.click()
    assert window.views["b"].zone is None and row.zone() is None
    window.save_button.click()
    last = answer(rig)
    assert not last.enabled and last.config.zones == {}  # no zone: the tee watcher is off
    assert "off" in window.tee_label.text()


def test_the_page_starts_from_the_zones_of_an_earlier_session(rig: UiRig) -> None:
    zones = {"a": TeeZone(300.0, 300.0, 50.0)}
    rig.proxy.remembered_tee_watch = cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones, lit=False))
    app = rig.start()
    window = open_page(rig)
    assert window.views["a"].zone == zones["a"] and not window.views["a"].zone_saved
    assert window.zone_rows["a"].zone() == zones["a"]
    assert window.bar.head_label.text() == tee_step.EARLIER_TEXT
    assert tee_commands(app) == []  # nothing is sent until the user saves
    assert window.correct_button.isEnabled() and not window.save_button.isVisible()
    window.correct_button.click()
    sent = tee_commands(app)[-1]
    assert sent.enabled and sent.config.zones == zones and not sent.config.lit


def test_saving_while_armed_says_that_the_settings_apply_at_the_next_arm(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(out.ArmState(now, True, "armed", "armed", arm_end_ns=now + 100 * S))
    window = open_page(rig)
    window.zone_rows["a"].spins["r"].setValue(70.0)
    before = window.tee_label.text()  # before the click
    assert "From the next arm" in before and "The strobe stays armed." in before
    window.save_button.click()
    answer(rig)
    assert tee.NEXT_ARM_TEXT in window.tee_label.text()


def test_without_a_session_nothing_is_saved(rig: UiRig) -> None:
    app = rig.start()
    window = open_page(rig)
    window.zone_rows["a"].spins["r"].setValue(70.0)
    rig.proxy._state = "ending"  # as end_session() sets it, without the end thread
    window.save_button.click()
    assert "not sent" in window.bar.head_label.text() and not window.zones_saved
    assert tee_commands(app) == []
    rig.proxy._state = "running"
    window.discard()


def test_the_overlay_shows_the_ball_that_the_detector_finds(rig: UiRig) -> None:
    rig.start()
    detector = FakeDetector()
    window = open_page(rig, detector)
    window.zone_rows["a"].spins["cx"].setValue(600.0)
    assert detector.config is not None and "a" in detector.config.zones
    assert detector.resets >= 1
    rig.fake_app.frames["a"] = frame("a", 2, rig.proxy.now_ns())
    tick(window)
    tee_view = window.views["a"].tee_view
    assert tee_view is not None and tee_view.state == "still" and tee_view.ball is not None
    assert all(lit is None for _, _, lit in detector.fed)  # stream frames: not lit
    assert "ball still 1.2 s" in tee_zone.view_text(tee_view)
    window.views["a"].grab()  # paints the zone and the ball


def test_the_detector_is_fed_at_most_five_times_a_second() -> None:
    detector = FakeDetector()
    pd = tee_zone.PreviewDetector(detector)
    image = np.zeros((10, 10), dtype=np.uint8)
    pd.configure(TeeWatchConfig(), {"a": TeeZone(5, 5, 3)})
    assert pd.feed("a", 0.0, image) is not None
    assert pd.feed("a", 0.1, image) is None
    assert pd.feed("b", 0.1, image) is not None  # each camera has its own time
    assert pd.feed("a", 0.25, image) is not None
    assert len(detector.fed) == 3


def test_a_detector_error_stops_the_overlay_but_not_the_page() -> None:
    class Broken(FakeDetector):
        def feed(self, camera: str, t: float, image: np.ndarray, lit: bool | None) -> TeeView:
            raise ValueError("bad image")

    pd = tee_zone.PreviewDetector(Broken())
    assert pd.feed("a", 0.0, np.zeros((4, 4), dtype=np.uint8)) is None
    assert "bad image" in pd.error and not pd.available
    assert pd.feed("a", 1.0, np.zeros((4, 4), dtype=np.uint8)) is None


def test_without_the_detector_the_page_shows_only_the_zones(rig: UiRig) -> None:
    rig.start()
    window = open_page(rig)
    assert tee_step.NO_DETECTOR_TEXT in window.tee_label.text()
    window.zone_rows["a"].spins["r"].setValue(70.0)
    tick(window)
    assert window.views["a"].tee_view is None
    window.views["a"].grab()


def test_make_detector_gives_none_when_the_package_has_no_detector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import types

    module = types.ModuleType("flopshot.teewatch")
    monkeypatch.setattr(tee_zone.importlib, "import_module", lambda name: module)
    assert tee_zone.make_detector() is None

    def broken(name: str) -> Any:
        raise ImportError("no module")

    monkeypatch.setattr(tee_zone.importlib, "import_module", broken)
    assert tee_zone.make_detector() is None
    module.TeeWatcher = FakeDetector  # type: ignore[attr-defined]
    monkeypatch.setattr(tee_zone.importlib, "import_module", lambda name: module)
    assert isinstance(tee_zone.make_detector(), FakeDetector)


def test_clamp_zone_keeps_the_centre_in_the_image() -> None:
    assert tee_zone.clamp_zone(TeeZone(-5, 900, 1), 1280, 800) == TeeZone(
        0.0, 799.0, tee_zone.MIN_ZONE_R_PX
    )
    assert tee_zone.clamp_zone(TeeZone(10, 10, 9999), 1280, 800).r == 1280


# ---------------------------------------------------------------- page Settings


def tee_box(page: SettingsPage) -> TeeWatchBox:
    return page.tee_box


def open_settings(rig: UiRig) -> SettingsPage:
    rig.window.open_settings(SectionKey.TEE)
    assert rig.window.page is Page.SETTINGS
    return rig.window.settings_page


def test_the_settings_start_off_with_the_default_still_time(rig: UiRig) -> None:
    rig.start()
    page = open_settings(rig)
    box = tee_box(page)
    assert not box.enabled.isChecked() and box.lit.isChecked()
    assert box.still.value() == tee.STILL_DEFAULT_S
    assert (box.still.minimum(), box.still.maximum()) == (tee.STILL_MIN_S, tee.STILL_MAX_S)
    assert "page Tee zones" in box.zones.text()


def test_the_tee_watcher_cannot_be_turned_on_without_a_zone(rig: UiRig) -> None:
    app = rig.start()
    page = open_settings(rig)
    box = tee_box(page)
    box.enabled.setChecked(True)
    assert not page.bar.apply_button.isEnabled()
    page.apply()
    assert tee_commands(app) == [] and tee.NO_ZONE_TEXT in box.enabled_row.note_label.text()
    assert box.enabled.isChecked()  # the change stays


def test_the_settings_send_set_tee_watch_with_the_zones(rig: UiRig) -> None:
    zones = {"a": TeeZone(640.0, 400.0, 80.0)}
    app = rig.start()
    assert rig.proxy.command(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones)))
    page = open_settings(rig)
    box = tee_box(page)
    assert box.enabled.isChecked() and "640" in box.zones.text()
    box.lit.setChecked(False)
    box.still.setValue(2.5)
    page.apply()
    sent = tee_commands(app)[-1]
    assert sent.enabled and sent.config.zones == zones
    assert not sent.config.lit and sent.config.still_s == 2.5
    assert box.status.text() == "Sent: tee watcher on."
    box.enabled.setChecked(False)
    page.apply()
    assert not tee_commands(app)[-1].enabled
    assert tee_commands(app)[-1].config.zones == zones  # the zones stay for later


def test_a_change_while_armed_applies_at_the_next_arm(rig: UiRig) -> None:
    zones = {"b": TeeZone(600.0, 400.0, 60.0)}
    rig.proxy.remembered_tee_watch = cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones))
    app = rig.start()
    now = rig.clock.value
    rig.emit(out.ArmState(now, True, "armed", "armed", arm_end_ns=now + 100 * S))
    page = open_settings(rig)
    box = tee_box(page)
    assert not box.enabled.isChecked()  # remembered settings are not sent: off
    assert "earlier session" in box.zones.text()
    # The zones of this session (the preview saved them, the user turned the watcher off).
    assert rig.proxy.command(cmd.SetTeeWatch(False, TeeWatchConfig(zones=zones)))
    box.enabled.setChecked(True)
    page.apply()
    assert tee_commands(app)[-1] == cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones))
    assert tee.NEXT_ARM_TEXT in box.status.text()


def test_the_settings_show_the_tee_state_of_the_core(rig: UiRig) -> None:
    rig.start()
    reason = "The controller firmware is older than 0.5.0"
    rig.emit(fake.tee_event(enabled=False, reason=reason))
    page = open_settings(rig)  # starts from the last TeeEvent
    assert reason in tee_box(page).state_label.text()
    rig.emit(fake.tee_event("no_ball"))
    assert tee_box(page).state_label.text() == "Tee watcher of the session: on."
    rig.emit(fake.tee_event("dark", flash_ok=False, reason="Watch flash not seen"))
    text = tee_box(page).state_label.text()
    assert text == "Tee watcher of the session: problem. Watch flash not seen"


def test_the_settings_follow_the_zones_that_the_page_saves(rig: UiRig) -> None:
    rig.start()
    page = open_settings(rig)
    tee_page = open_page(rig)
    tee_page.zone_rows["a"].spins["r"].setValue(70.0)
    tee_page.save_button.click()
    assert tee_box(page).enabled.isChecked()
    assert "radius 70 px" in tee_box(page).zones.text()


def test_without_a_session_the_settings_say_not_sent(rig: UiRig) -> None:
    page = open_settings(rig)
    box = tee_box(page)
    box.still.setValue(2.0)
    page.apply()
    assert NO_SESSION_TEXT in box.still_row.note_label.text()
    assert box.still.value() == 2.0 and len(page.changes()) == 1
