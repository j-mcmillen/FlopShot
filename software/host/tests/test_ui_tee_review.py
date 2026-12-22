"""Tee watcher UI: regression tests of the app review (app-ui findings M2, m2, m3, m4, m5, the
UI parts of A2, A3 and A7, and the wording notes)."""

from __future__ import annotations

import dataclasses
import itertools
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from dataset_rig import add_shot, labels_json, make_session, write_json
from tee_scenes import IN_ZONE, scene
from test_ui_tee_windows import FakeDetector, frame, open_settings, tee_box, tee_commands
from ui_rig import UiRig, process_events, qapp

from flopshot.core import commands as cmd
from flopshot.dataset.index import DataIndex
from flopshot.storage import labels as lab
from flopshot.storage.model import Labels
from flopshot.teewatch import TeeWatchConfig, TeeWatcher, TeeZone
from flopshot.ui import fake, preview_window, settings_window
from flopshot.ui import tee_settings as tee
from flopshot.ui import tee_status as ts
from flopshot.ui.browser_detail import FALSE_TRIGGER_AUTO_TEXT, Detail, DetailPanel
from flopshot.ui.browser_window import with_labels

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture(autouse=True)
def decode_in_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tests run on the path of the product: the decode workers of the preview (issue
    #367, review B3 of #384). ``tick`` reads the frames and takes the results of the workers."""
    monkeypatch.setattr(preview_window, "DECODE_IN_WORKER", True)


def tick(window: preview_window.PreviewWindow) -> None:
    """One read of the frames, as the timer does. With the decode workers: wait until each
    worker has done its frame, then one more read at the same clock takes the results."""
    window.update_frames()
    if window.workers:
        for worker in window.workers.values():
            assert worker.wait_idle(10.0)
        window.update_frames()


ZONE = TeeZone(640.0, 420.0, 40.0)
NO_SHOT_TEXT = "a trigger does not start a shot"


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


class _Store:
    def __init__(self, text: str) -> None:
        self.text = text

    def value(self, key: str) -> str:
        return self.text

    def setValue(self, key: str, value: str) -> None:  # noqa: N802
        self.text = value

    def sync(self) -> None:
        pass


class _Proxy:
    tee_watch: Any = None
    remembered_tee_watch: Any = None


# ---------------------------------------------------------------- m2: ranges


def test_a_remembered_still_time_of_zero_is_clamped() -> None:
    raw = tee.tee_watch_to_text(cmd.SetTeeWatch(True, TeeWatchConfig(zones={"a": ZONE}))).replace(
        '"still_s": 1.0', '"still_s": 0.0'
    )
    proxy = _Proxy()
    proxy.remembered_tee_watch = tee.load_remembered(_Store(raw))
    assert proxy.remembered_tee_watch.config.still_s == tee.STILL_MIN_S
    sent = tee.with_zones(proxy, {"a": ZONE, "b": ZONE})
    assert sent.enabled and sent.config.still_s == tee.STILL_MIN_S
    w = TeeWatcher(sent.config)
    for c in "ab":
        w.feed(c, 0.0, scene([IN_ZONE], lit=True, seed=0), None)
    assert w.status(0.0).state == "moving"  # not "placed" at once


def test_remembered_values_out_of_range_are_clamped() -> None:
    raw = {
        "zones": {"a": {"cx": 1.0, "cy": 2.0, "r": 3.0}},
        "still_s": 99,
        "still_px": 0.01,
        "flash_min_delta": -5,
        "ball_r_min_px": 50,
        "ball_r_max_px": 10,
        "ball_r_ref_px": {"a": 18.5, "b": -1, "c": 3},
        "image_sizes": {"a": [1280, 800], "b": [0, 1]},
    }
    config = tee.config_from_json(raw)
    assert (config.still_s, config.still_px, config.flash_min_delta) == (3.0, 0.5, 1.0)
    assert (config.ball_r_min_px, config.ball_r_max_px) == (6.0, 60.0)
    assert config.ball_r_ref_px == {"a": 18.5}
    assert config.image_sizes == {"a": (1280, 800)}


def test_reference_radius_and_image_size_round_trip_through_the_store() -> None:
    value = cmd.SetTeeWatch(
        True,
        TeeWatchConfig(
            zones={"a": ZONE}, ball_r_ref_px={"a": 18.25}, image_sizes={"a": (1280, 800)}
        ),
    )
    assert tee.tee_watch_from_text(tee.tee_watch_to_text(value)) == value


# ---------------------------------------------------------------- m3: remembered zones


def test_the_settings_options_do_not_turn_on_remembered_zones() -> None:
    proxy = _Proxy()
    proxy.remembered_tee_watch = cmd.SetTeeWatch(
        False, TeeWatchConfig(zones={"a": TeeZone(1900, 1100, 60)})
    )
    assert not tee.zones_checked(proxy)
    assert not tee.with_options(proxy, True, True, 1.0).enabled
    proxy.tee_watch = cmd.SetTeeWatch(False, TeeWatchConfig(zones={"a": ZONE}))
    assert tee.zones_checked(proxy)
    assert tee.with_options(proxy, True, True, 1.0).enabled


def test_the_settings_window_refuses_on_with_remembered_zones(rig: UiRig) -> None:
    zones = {"a": ZONE}
    rig.proxy.remembered_tee_watch = cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones))
    app = rig.start()
    window = open_settings(rig)
    box = tee_box(window)
    box.enabled.setChecked(True)
    box.apply_button.click()
    assert tee_commands(app) == []
    assert box.status.text() == settings_window.TEE_REMEMBERED_ON_TEXT
    # Off: nothing is sent; the values wait for the next Save of the zones.
    box.enabled.setChecked(False)
    box.still.setValue(2.0)
    box.apply_button.click()
    assert tee_commands(app) == []
    assert box.status.text() == settings_window.TEE_REMEMBERED_KEPT_TEXT
    assert rig.proxy.remembered_tee_watch.config.still_s == 2.0
    assert rig.proxy.remembered_tee_watch.config.zones == zones
    window.close()


# ---------------------------------------------------------------- M2/m3: the setup preview


def _new_frames(rig: UiRig, window: preview_window.PreviewWindow, seq: int) -> None:
    for c in "ab":
        window.feeds[c].sequence = None  # type: ignore[index]
        rig.fake_app.frames[c] = frame(c, seq)
    tick(window)


def _preview(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch, detector: Any
) -> preview_window.PreviewWindow:
    monkeypatch.setattr(preview_window, "make_detector", lambda: detector)
    rig.fake_app.frames = {"a": frame("a", 1), "b": frame("b", 1)}
    window = preview_window.open_preview(rig.window, rig.proxy)
    assert window is not None
    window.timer.stop()
    window.detector.interval_s = 0.0
    process_events()
    tick(window)
    return window


def test_save_sends_the_measured_ball_radius_and_the_image_size(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = rig.start()
    detector = FakeDetector()  # a still ball of radius 20 px in the zone of each camera
    window = _preview(rig, monkeypatch, detector)
    for c in "ab":
        window.zone_rows[c].spins["cx"].setValue(600.0)  # type: ignore[index]
    assert detector.config is not None
    assert detector.config.ball_r_ref_px == {}  # the preview measures with the global range
    for seq in range(2, 6):
        _new_frames(rig, window, seq)
    window.save_zones_button.click()
    sent = tee_commands(app)[-1]
    assert sent.config.ball_r_ref_px == {"a": 20.0, "b": 20.0}
    assert sent.config.image_sizes == {"a": (1280, 800), "b": (1280, 800)}
    assert preview_window.MEASURE_TEXT not in window.tee_label.text()
    window.close()


def test_save_without_a_ball_saves_the_zone_without_a_reference(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = rig.start()
    window = _preview(rig, monkeypatch, None)  # no detector: no ball measured
    window.zone_rows["a"].spins["cx"].setValue(600.0)
    window.save_zones_button.click()
    sent = tee_commands(app)[-1]
    assert sent.enabled and "a" in sent.config.zones
    assert sent.config.ball_r_ref_px == {}
    assert sent.config.image_sizes == {"a": (1280, 800)}
    assert "Put a ball on the tee to measure it" in window.tee_label.text()
    assert "camera A" in window.tee_label.text()
    window.close()


def test_the_preview_warns_on_another_image_size_and_clamps_the_zone(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    zone = TeeZone(1900.0, 1100.0, 60.0)  # a 1920 x 1200 setup
    rig.proxy.remembered_tee_watch = cmd.SetTeeWatch(
        True, TeeWatchConfig(zones={"a": zone}, image_sizes={"a": (1920, 1200)})
    )
    rig.start()
    window = _preview(rig, monkeypatch, None)
    text = window.tee_label.text()
    assert "Camera A gives 1280 x 800 images, but its tee zone is for 1920 x 1200" in text
    shown = window.views["a"].zone
    assert shown is not None and (shown.cx, shown.cy) == (1279.0, 799.0)
    assert window.zone_rows["a"].zone() == shown  # the numbers show the clamped zone
    assert not window.views["a"].zone_saved
    window.close()


def test_save_sends_the_rotation_of_each_camera_with_a_zone(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review F6: the zones are stored with the rotation of the camera."""
    app = rig.start()
    turns = {"a": 180, "b": 0}
    monkeypatch.setattr(rig.proxy, "camera_settings", lambda c: {"rotation": turns[c]})
    window = _preview(rig, monkeypatch, None)
    window.zone_rows["a"].spins["cx"].setValue(600.0)
    window.save_zones_button.click()
    sent = tee_commands(app)[-1]
    assert sent.config.rotations == {"a": 180}  # camera B has no zone
    window.close()


def test_the_preview_tells_to_set_a_zone_of_another_rotation_again(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review F6: a remembered zone that was saved with rotation 0, the camera now turns its
    frames by 180 degrees."""
    rig.proxy.remembered_tee_watch = cmd.SetTeeWatch(
        True, TeeWatchConfig(zones={"a": ZONE}, rotations={"a": 0})
    )
    monkeypatch.setattr(rig.proxy, "camera_settings", lambda c: {"rotation": 180})
    rig.start()
    window = _preview(rig, monkeypatch, None)
    text = window.tee_label.text()
    assert "The tee zone of camera A was saved with the rotation 0 degrees" in text
    assert "now turns its frames by 180 degrees" in text and "Set the zone again" in text
    window.close()


def test_a_typed_zone_outside_the_image_is_written_back_clamped(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.start()
    window = _preview(rig, monkeypatch, None)
    row = window.zone_rows["a"]
    row.set_limits(4000, 4000)  # a stale limit: the spin box takes a value out of the image
    row.spins["r"].setValue(3000.0)
    assert window.views["a"].zone is not None
    assert window.views["a"].zone.r == 1280.0
    assert row.zone() == window.views["a"].zone
    window.close()


# ---------------------------------------------------------------- m5: settings of the core


def test_the_proxy_takes_the_settings_that_the_core_reports(rig: UiRig) -> None:
    app = rig.start()
    config = TeeWatchConfig(zones={"a": ZONE}, still_s=1.5, ball_r_ref_px={"a": 18.0})
    rig.emit(fake.tee_event("no_ball", config=config, config_enabled=True))
    assert rig.proxy.tee_watch == cmd.SetTeeWatch(True, config)
    window = open_settings(rig)
    box = tee_box(window)
    assert box.enabled.isChecked() and box.still.value() == 1.5
    box.still.setValue(2.0)
    box.apply_button.click()
    sent = tee_commands(app)[-1]
    assert sent.enabled  # the Apply of the still time does not turn the tee watcher off
    assert sent.config == dataclasses.replace(config, still_s=2.0)
    window.close()


def test_an_older_tee_event_does_not_undo_a_new_setting(rig: UiRig) -> None:
    rig.start()
    old = TeeWatchConfig(zones={"a": ZONE})
    new = cmd.SetTeeWatch(True, TeeWatchConfig(zones={"b": ZONE}))
    assert rig.proxy.command(new)
    rig.emit(fake.tee_event("no_ball", config=old, config_enabled=True))
    assert rig.proxy.tee_watch == new
    rig.emit(fake.tee_event("no_ball", config=new.config, config_enabled=True))
    rig.emit(fake.tee_event("no_ball", config=old, config_enabled=False))
    assert rig.proxy.tee_watch == cmd.SetTeeWatch(False, old)
    rig.emit(fake.tee_event("no_ball"))  # no settings in the event: no change
    assert rig.proxy.tee_watch == cmd.SetTeeWatch(False, old)


def test_the_settings_window_follows_the_settings_of_the_core(rig: UiRig) -> None:
    rig.start()
    window = open_settings(rig)
    box = tee_box(window)
    assert not box.enabled.isChecked()
    rig.emit(
        fake.tee_event("no_ball", config=TeeWatchConfig(zones={"a": ZONE}), config_enabled=True)
    )
    assert box.enabled.isChecked()
    assert "Camera A: centre 640, 420 px" in box.zones.text()
    window.close()


# ---------------------------------------------------------------- A2, A3, A7: the indicator


GATES = (None, "closed", "open")
STATES = (None, "stale", "off", "no_ball", "outside", "several", "moving", "dark", "placed")


@pytest.mark.parametrize(
    ("state", "gate", "armed"), list(itertools.product(STATES, GATES, (False, True)))
)
def test_only_a_closed_gate_says_that_a_trigger_does_not_start_a_shot(
    state: str | None, gate: str | None, armed: bool
) -> None:
    view = ts.tee_indicator(fake.tee_event(state, gate=gate), armed)
    shown = f"{view.text} {view.hint} {view.detail}"
    # The gate value counts only while the strobe can be armed (review finding X7).
    if gate == "open" and armed and state != "stale":
        assert view.text == ts.GATE_OPEN_TEXT
    if not armed or state == "stale":
        # A stale status (round 2 of the core: an old status while frames are due) never
        # gives "TEE READY".
        assert view.text != ts.GATE_OPEN_TEXT
    if gate != "closed" or not armed:
        assert NO_SHOT_TEXT not in shown
    if state == "placed" and gate == "closed" and armed:
        assert view.text == ts.PLACED_TEXT and NO_SHOT_TEXT in view.detail


def test_placed_without_a_gate_does_not_say_blocked() -> None:
    view = ts.tee_indicator(fake.tee_event("placed", gate=None), True)
    assert view.text == ts.PLACED_TEXT
    assert ts.PLACED_NO_GATE_DETAIL in view.detail


def test_the_watch_flash_tooltip_uses_the_lit_value_of_the_event() -> None:
    lit = ts.tee_indicator(fake.tee_event("no_ball", watch=True, lit=True), True)
    assert ts.WATCH_FLASH_DETAIL in lit.detail
    dark = ts.tee_indicator(fake.tee_event("no_ball", watch=True, lit=False), True)
    assert ts.WATCH_DARK_DETAIL in dark.detail and ts.WATCH_FLASH_DETAIL not in dark.detail


def test_watch_flashes_show_also_when_the_tee_watcher_of_the_app_is_off() -> None:
    # A3: the tee watcher was turned off while armed; the firmware still makes watch frames.
    event = fake.tee_event("no_ball", enabled=False, watch=True, lit=True, reason="off")
    view = ts.tee_indicator(event, True)
    assert view.text == ts.OFF_TEXT
    assert ts.WATCH_FLASH_DETAIL in view.detail
    assert ts.WATCH_FLASH_DETAIL not in ts.tee_indicator(event, False).detail


# ---------------------------------------------------------------- wording


def test_no_ball_text_and_its_hint() -> None:
    view = ts.tee_indicator(fake.tee_event("no_ball", hint="Put a ball on the tee"), True)
    assert (view.text, view.hint) == ("NO BALL", "Put a ball on the tee")
    assert "PLACE BALL" not in ts.STATE_TEXTS


def test_the_fault_texts_say_push_r() -> None:
    view = ts.tee_indicator(fake.tee_event("dark", flash_ok=False), True)
    assert view.hint == "Push R to arm again"
    assert "Push R to arm again" in view.detail
    assert "Ready" not in view.hint + view.detail.replace(ts.FAULT_DETAIL, "")


# ---------------------------------------------------------------- m4: undo of "auto"


def _auto_labels() -> Labels:
    labels = Labels(club="7i", ball="normal", player="Jordan")
    return lab.set_field(labels, "reports.false_trigger", True, lab.AUTO, "2026-12-08T20:00:00Z")


@dataclasses.dataclass(frozen=True)
class _Row:
    club: object = None
    ball: object = None
    player: object = None
    note: str = ""
    false_trigger: bool = False
    bad_capture: bool = False
    can_undo: bool = False


def test_the_browser_can_undo_the_automatic_report() -> None:
    labels = _auto_labels()
    assert lab.can_undo(labels)
    shown = with_labels(_Row(), labels)
    assert shown.false_trigger and shown.can_undo


def test_the_dataset_index_can_undo_the_automatic_report(tmp_path: Path) -> None:
    session = make_session(tmp_path)
    add_shot(session, 1)
    folder = add_shot(session, 2)
    data = labels_json(false_trigger=True)
    data["history"].append(
        {
            "utc": "2026-12-20T19:40:00.000000Z",
            "field": "reports.false_trigger",
            "old": False,
            "new": True,
            "source": "auto",
        }
    )
    write_json(folder / "labels.json", data)
    index = DataIndex(tmp_path)
    (s,) = index.sessions()
    first, second = index.records([s.folder])
    assert not first.can_undo
    assert second.can_undo and second.false_trigger


def test_the_browser_detail_shows_the_automatic_report() -> None:
    qapp()
    panel = DetailPanel()
    record = fake.make_shot_record(4)
    record = _with_labels(record, _auto_labels())
    summary = SimpleNamespace(
        number=4,
        kind="shot",
        verdict="pass",
        trigger="radar",
        session_name="s",
        created_utc=record.created_utc,
        club="7i",
        ball="normal",
        player="Jordan",
        note="",
        false_trigger=True,
        bad_capture=False,
    )
    panel.show_record(summary, Detail(record))
    assert FALSE_TRIGGER_AUTO_TEXT in panel.labels.text()
    # The user set the report again: no longer automatic.
    panel.live_labels = lab.set_field(
        lab.set_field(_auto_labels(), "reports.false_trigger", False, lab.KEY, "u1"),
        "reports.false_trigger",
        True,
        lab.KEY,
        "u2",
    )
    panel.show_labels(summary)
    assert "FALSE TRIGGER" in panel.labels.text()
    assert FALSE_TRIGGER_AUTO_TEXT not in panel.labels.text()
    panel.deleteLater()


def _with_labels(record: Any, labels: Labels) -> Any:
    try:
        return dataclasses.replace(record, labels=labels)
    except (TypeError, ValueError):
        record.labels = labels
        return record
