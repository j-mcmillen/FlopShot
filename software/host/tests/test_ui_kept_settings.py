"""The kept settings of the unit in the user interface (issue #555): the preference store, the
factory of the app, and the windows with ``TeeEvent.kept``."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings
from test_ui_tee_windows import open_settings, tee_box, tee_commands
from ui_rig import UiRig

from flopshot.core import app as core_app
from flopshot.core import commands as cmd
from flopshot.core.app import SessionParams
from flopshot.link import transport
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import app as ui_app
from flopshot.ui import fake
from flopshot.ui import tee_settings as tee
from flopshot.ui.preferences import (
    ARM_TIME_KEY,
    LEARN_OFFSET_KEY,
    load_arm_time,
    load_learn_offset,
    save_arm_time,
    save_learn_offset,
)
from flopshot.ui.setup_steps import KEPT_TEXT, StepKey

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

CONFIG = TeeWatchConfig(
    zones={"a": TeeZone(640.0, 400.0, 80.0)}, rotations={"a": 180}, image_sizes={"a": (1280, 800)}
)
KEPT = cmd.SetTeeWatch(True, CONFIG)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def new_store(tmp_path: Path) -> QSettings:
    return QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)


#: Kept zones of the two cameras, and the part that the core uses while the zone of A waits.
BOTH = TeeWatchConfig(
    zones={"a": TeeZone(640.0, 400.0, 80.0), "b": TeeZone(600.0, 300.0, 70.0)},
    rotations={"a": 180, "b": 180},
    image_sizes={"a": (1280, 800), "b": (1280, 800)},
)
ONLY_B = replace(
    BOTH, zones={"b": BOTH.zones["b"]}, rotations={"b": 180}, image_sizes={"b": (1280, 800)}
)
NO_ZONE = replace(BOTH, zones={}, rotations={}, image_sizes={})
NOT_IN_USE = "Not in use now: the tee zone of camera A."


def kept_event(
    config: TeeWatchConfig = CONFIG, enabled: bool = True, used: TeeWatchConfig | None = None
) -> Any:
    """``used``: the settings in use (None: all the zones)."""
    event = fake.tee_event(config=used or config, config_enabled=enabled, gate=None, watch=False)
    return replace(event, kept=True, saved_config=config)


# ---------------------------------------------------------------- the store and the factory


def test_the_arm_time_survives_the_store(tmp_path: Path) -> None:
    store = new_store(tmp_path)
    assert load_arm_time(None) is None and load_arm_time(store) is None
    save_arm_time(None, 120)
    save_arm_time(store, 120)
    del store
    store = new_store(tmp_path)
    assert load_arm_time(store) == 120
    store.setValue(ARM_TIME_KEY, "two minutes")
    assert load_arm_time(store) is None


def test_the_switch_of_the_learned_distance_survives_the_store(tmp_path: Path) -> None:
    store = new_store(tmp_path)
    assert load_learn_offset(None) and load_learn_offset(store)  # the default is on
    save_learn_offset(None, False)
    save_learn_offset(store, False)
    del store
    store = new_store(tmp_path)
    assert load_learn_offset(store) is False
    assert ui_app.with_kept_settings(SessionParams("s"), store).learn_offset is False
    assert load_learn_offset(ui_app.SimStore(store)) is True  # a simulated unit has its own
    save_learn_offset(store, True)
    assert load_learn_offset(new_store(tmp_path)) is True


def test_the_factory_of_the_real_unit_gives_the_kept_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got: list[SessionParams] = []
    monkeypatch.setattr(ui_app, "real_cameras", lambda options, rotations=None: {})
    monkeypatch.setattr(transport, "TcpTransport", lambda host, port: None)
    monkeypatch.setattr(core_app, "CaptureApp", lambda params, *a, **kw: got.append(params))
    store = new_store(tmp_path)
    factory, _ = ui_app.make_factory(ui_app.AppOptions(tcp="127.0.0.1:7878"), store)
    params = SessionParams("s", club="7i")
    factory(params, [])
    assert got[-1] == params  # nothing is stored: as before
    tee.save_remembered(store, KEPT)
    save_arm_time(store, 120)
    factory(params, [])
    assert got[-1] == replace(params, tee_watch=KEPT, arm_time_s=120)


def test_a_simulated_session_does_not_get_the_kept_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got: list[SessionParams] = []
    monkeypatch.setattr(core_app, "CaptureApp", lambda params, *a, **kw: got.append(params))
    store = new_store(tmp_path)
    tee.save_remembered(store, KEPT)
    save_arm_time(store, 120)
    factory, cleanup = ui_app.make_factory(ui_app.AppOptions(sim=True), store)
    try:
        factory(SessionParams("s"), [])
    finally:
        cleanup()
    assert got[-1].tee_watch is None and got[-1].arm_time_s is None


def test_a_simulated_session_does_not_change_the_values_of_the_real_unit(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F4: the windows of a simulated session have the store of ``_run_window`` for ``--sim``."""
    real = rig.store
    tee.save_remembered(real, KEPT)
    save_arm_time(real, 300)
    sim: Any = ui_app.SimStore(real)
    assert tee.load_remembered(sim) is None and load_arm_time(sim) is None
    rig.window.store = rig.window.settings_page.store = sim  # as at the start of the app
    rig.start()
    simulated = cmd.SetTeeWatch(True, replace(CONFIG, rotations={}, still_s=2.0))
    rig.proxy.command(simulated)
    page = open_settings(rig)
    page.arm_time.arm_time.setValue(20)
    page.apply()
    assert tee.load_remembered(sim) == simulated and load_arm_time(sim) == 20  # they stay
    params = ui_app.with_kept_settings(SessionParams("s"), real)
    assert params.tee_watch == KEPT and params.arm_time_s == 300
    sim.setValue("name", "common")
    assert real.value("name") == "common" == sim.value("name")


@pytest.mark.parametrize("sim", [True, False])
def test_the_window_of_a_simulated_session_gets_the_other_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sim: bool
) -> None:
    class Done(Exception):
        pass

    got: list[Any] = []

    def window(proxy: Any, prefs: Any, **kw: Any) -> Any:
        got.append(kw["store"])
        raise Done

    store = new_store(tmp_path)
    monkeypatch.setattr(ui_app, "settings_store", lambda: store)
    monkeypatch.setattr(ui_app, "make_factory", lambda *a: (lambda *b: None, lambda: None))
    monkeypatch.setattr(ui_app, "MainWindow", window)
    options = ui_app.AppOptions(sim=sim, tcp=None if sim else "127.0.0.1:1")
    with pytest.raises(Done):
        ui_app._run_window(options, None, lambda *a: None)
    given = got[0]
    assert isinstance(given, ui_app.SimStore) is sim and (sim or given is store)
    # Only the tee settings, the arm time and the switch of the distance are apart: all
    # other keys are those of the store.
    for key in ("name", "clubs", tee.STORE_KEY, ARM_TIME_KEY, LEARN_OFFSET_KEY):
        given.setValue(key, "7")
        apart = sim and key in (tee.STORE_KEY, ARM_TIME_KEY, LEARN_OFFSET_KEY)
        assert given.value(key) == "7" and store.value(key) == (None if apart else "7")
        assert store.value(f"sim/{key}") == ("7" if apart else None)


# ---------------------------------------------------------------- the windows


def test_the_page_settings_stores_the_arm_time_that_the_user_sets(rig: UiRig) -> None:
    rig.start()
    page = open_settings(rig)
    assert load_arm_time(rig.store) is None  # not before the user set it
    page.arm_time.arm_time.setValue(120)
    page.apply()
    assert rig.fake_app.commands[-1] == cmd.SetArmTime(120)
    assert load_arm_time(rig.store) == 120


def test_an_arm_time_that_was_not_sent_is_not_stored(rig: UiRig) -> None:
    rig.start()
    page = open_settings(rig)
    rig.proxy.command = lambda command: False  # type: ignore[method-assign]
    page.arm_time.arm_time.setValue(120)
    page.apply()
    assert load_arm_time(rig.store) is None


def test_the_page_settings_shows_and_changes_kept_settings(rig: UiRig) -> None:
    """The switch shows the state of the core, and the user can switch it off."""
    app = rig.start()
    rig.emit(kept_event())
    assert tee.base_tee_watch(rig.proxy)[1] == "kept"
    page = open_settings(rig)
    box = tee_box(page)
    assert box.enabled.isChecked()
    assert "Kept from the last session" in box.zones.text()
    box.enabled.setChecked(False)
    page.apply()
    assert tee_commands(app) == [cmd.SetTeeWatch(False, CONFIG)]
    assert tee.base_tee_watch(rig.proxy) == (cmd.SetTeeWatch(False, CONFIG), "session")


def test_an_apply_keeps_the_zone_that_is_not_in_use(rig: UiRig) -> None:
    """F5: a new still time does not remove the zone of camera A from the store, also with a
    second Apply. The window tells that the zone is not in use."""
    app = rig.start()
    rig.emit(kept_event(BOTH, used=ONLY_B))
    page = open_settings(rig)
    box = tee_box(page)
    assert box.enabled.isChecked() and NOT_IN_USE in box.zones.text()
    for still in (1.5, 2.0):
        box.still.setValue(still)
        page.apply()
        sent = tee_commands(app)[-1]
        assert sent == cmd.SetTeeWatch(True, replace(BOTH, still_s=still))  # F9: it stays on
        assert not sent.zones_examined  # the core continues its check of the zones
        assert tee.load_remembered(rig.store) == sent
        event = kept_event(sent.config, used=replace(ONLY_B, still_s=still))
        rig.emit(replace(event, kept=False))
        assert NOT_IN_USE in box.zones.text()
    rig.emit(replace(kept_event(sent.config), kept=False))  # camera A connected
    assert "Not in use" not in box.zones.text()


def test_off_goes_into_the_store_while_no_kept_zone_is_in_use(rig: UiRig) -> None:
    """F6: the core gets it too: a camera that connects later does not switch the watcher on."""
    tee.save_remembered(rig.store, cmd.SetTeeWatch(True, BOTH))
    app = rig.start()
    rig.emit(kept_event(BOTH, used=NO_ZONE))
    page = open_settings(rig)
    box = tee_box(page)
    assert box.enabled.isChecked()
    assert "Not in use now: the tee zone of camera A and B." in box.zones.text()
    box.enabled.setChecked(False)
    page.apply()
    assert tee_commands(app) == [cmd.SetTeeWatch(False, BOTH)]
    assert tee.load_remembered(rig.store) == cmd.SetTeeWatch(False, BOTH)


def test_off_with_remembered_zones_goes_into_the_store(rig: UiRig) -> None:
    """F6: a session without kept settings (for example a continued session)."""
    tee.save_remembered(rig.store, KEPT)
    rig.proxy.remembered_tee_watch = KEPT
    app = rig.start()
    page = open_settings(rig)
    box = tee_box(page)
    box.still.setValue(2.0)
    page.apply()
    assert tee_commands(app) == [] and box.status.text() == tee.REMEMBERED_KEPT_TEXT
    assert tee.load_remembered(rig.store) == cmd.SetTeeWatch(False, replace(CONFIG, still_s=2.0))


def test_the_page_shows_a_zone_that_is_not_in_use(rig: UiRig) -> None:
    """F5: the circle of camera A stays, and a text tells that the core does not use it."""
    app = rig.start()
    page = rig.window.tee_page
    rig.window.show_step(StepKey.TEE_ZONES)
    rig.emit(kept_event(BOTH, used=ONLY_B))
    assert page.zones() == BOTH.zones
    assert page.bar.head_label.text() == KEPT_TEXT and NOT_IN_USE in page.tee_label.text()
    rig.emit(kept_event(BOTH))  # camera A connected
    assert page.bar.head_label.text() == KEPT_TEXT and NOT_IN_USE not in page.tee_label.text()
    rig.emit(kept_event(BOTH, used=ONLY_B))
    page.save_zones()  # without a picture: the core does not use the zone of A yet
    sent = tee_commands(app)[-1]
    assert sent == cmd.SetTeeWatch(True, BOTH) and not sent.zones_examined
    rig.emit(replace(kept_event(BOTH, used=ONLY_B), kept=False, t_ns=1))
    assert page.zones() == BOTH.zones and NOT_IN_USE in page.tee_label.text()


def test_a_late_kept_event_does_not_undo_a_new_setting(rig: UiRig) -> None:
    rig.start()
    rig.emit(kept_event())
    new = cmd.SetTeeWatch(True, replace(CONFIG, still_s=2.0))
    assert rig.proxy.command(new)
    rig.emit(kept_event())
    assert tee.base_tee_watch(rig.proxy) == (new, "session")
    rig.emit(replace(kept_event(new.config), kept=False))
    assert tee.base_tee_watch(rig.proxy) == (new, "session")


@pytest.mark.parametrize("enabled", [True, False])
def test_the_page_shows_kept_zones_as_not_checked_until_the_user_saves(
    rig: UiRig, enabled: bool
) -> None:
    app = rig.start()
    page = rig.window.tee_page
    rig.window.show_step(StepKey.TEE_ZONES)
    rig.emit(kept_event(enabled=enabled))
    assert page.views["a"].zone == CONFIG.zones["a"]
    assert not page.views["a"].zone_saved and not page.zones_saved
    assert page.bar.head_label.text() == KEPT_TEXT
    page.save_zones()
    sent = tee_commands(app)[-1]
    assert sent.enabled and not page.zones_saved  # as with remembered zones
    assert tee.base_tee_watch(rig.proxy)[1] == "session"
    rig.emit(replace(kept_event(sent.config), kept=False))
    assert page.zones_saved and page.views["a"].zone_saved
