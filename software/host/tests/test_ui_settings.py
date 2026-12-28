"""Settings window (ui/settings_window.py, issue #35). Qt runs offscreen.

The window uses the real commands and outputs of the core; a fake proxy records the commands.
"""

from __future__ import annotations

import dataclasses
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import shiboken6
from fake_camera import FakeDevice
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QWidget,
)
from test_camera_service_opencv import make_layer

from flopshot.cameras.windows.dshow import FLAG_MANUAL
from flopshot.core import commands, outputs
from flopshot.core.outputs import AppSetting, CameraStatus, Message, SessionEnded
from flopshot.sim.settings import default_settings, ranges
from flopshot.ui import settings_window as sw

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture(autouse=True)
def last_arm_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sw, "_last_arm_time_s", sw.ARM_TIME_DEFAULT_S)


def make_settings(values: dict[str, object], rngs: dict[str, Any], text: str = "") -> Any:
    return outputs.ControllerSettings(t_ns=1, values=values, ranges=rngs, text=text)


def make_arm_state(**kwargs: Any) -> outputs.ArmState:
    base: dict[str, Any] = {"t_ns": 1, "armed": False, "text": "", "can_arm": True}
    return outputs.ArmState(**(base | kwargs))


def sent(proxy: FakeProxy, name: str) -> list[Any]:
    return [c for c in proxy.commands if isinstance(c, getattr(commands, name))]


# ----- fake proxy -----------------------------------------------------------------------------


class FakeEvents(QObject):
    controller_settings = Signal(object)
    arm_state = Signal(object)
    camera_status = Signal(object)
    message = Signal(object)
    session_ended = Signal(object)


@dataclass
class FakeSession:
    folder: Path


@dataclass
class FakeProxy:
    events: FakeEvents = field(default_factory=FakeEvents)
    commands: list[Any] = field(default_factory=list)
    cameras: dict[str, dict[str, Any]] = field(default_factory=dict)
    session: FakeSession | None = None
    arm_state: Any = None
    result: Any = None  # False: as AppProxy without a session (nothing sent)

    def command(self, command: Any) -> Any:
        self.commands.append(command)
        return self.result

    def latest_frame(self, camera: str) -> None:
        return None

    def camera_settings(self, camera: str) -> dict[str, Any]:
        return dict(self.cameras.get(camera, {}))


CAMERA_A = {
    "mode": "stream",
    "width": 1280,
    "height": 800,
    "format": "MJPG",
    "encoding": "jpeg",
    "pixels": "unchanged",
    "fps": 120.0,
    "exposure": -8.0,
    "gain": 10.0,
    "brightness": 0.0,
    "white_balance": 4600,  # DirectShow name of white_balance_temperature
    "focus": 5,  # not settable: not shown as a control
    "exposure_unit": "log2 s",
    "ranges": {"exposure": [-13, -1], "gain": {"min": 0, "max": 100}},
}


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    return app


@pytest.fixture
def parent(qapp: QApplication) -> Iterator[QWidget]:
    widget = QWidget()
    yield widget
    for window in widget.findChildren(sw.SettingsWindow):
        if shiboken6.isValid(window):
            window.close()
    widget.deleteLater()
    qapp.processEvents()


@pytest.fixture
def proxy() -> FakeProxy:
    return FakeProxy(cameras={"a": dict(CAMERA_A), "b": {}})


def open_window(parent: QWidget, proxy: FakeProxy) -> sw.SettingsWindow:
    sw.open_settings(parent, proxy)
    window = sw.find_settings(parent)
    assert window is not None
    return window


def fill(window: sw.SettingsWindow, proxy: FakeProxy) -> None:
    proxy.events.controller_settings.emit(make_settings(default_settings(), ranges()))


# ----- window ---------------------------------------------------------------------------------


def test_open_sends_read_settings_and_is_not_modal(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    assert window.isVisible() and not window.isModal()
    assert proxy.commands == [commands.ReadSettings()]
    sw.open_settings(parent, proxy)  # the second open shows the same window
    assert [w for w in parent.findChildren(sw.SettingsWindow) if not w.closed] == [window]
    assert proxy.commands == [commands.ReadSettings()]


def test_controller_settings_fill_the_editors_with_ranges(
    parent: QWidget, proxy: FakeProxy
) -> None:
    window = open_window(parent, proxy)
    fill(window, proxy)
    editors = window.controller_tab.editors
    assert set(editors) == set(default_settings())
    count = editors["flash_count"].widget
    assert isinstance(count, QSpinBox)
    assert (count.minimum(), count.maximum(), count.value()) == (1, 16, 8)
    threshold = editors["radar_threshold"].widget
    assert isinstance(threshold, QDoubleSpinBox)
    assert (threshold.minimum(), threshold.maximum(), threshold.value()) == (1.5, 1000.0, 6.0)
    sync = editors["camera_sync"].widget
    assert isinstance(sync, QComboBox)
    assert [sync.itemText(i) for i in range(sync.count())] == ["strobe", "delay"]
    assert sync.currentText() == "strobe"
    assert window.controller_tab.range_labels["flash_period_us"].text() == "401 to 100000"
    assert window.controller_tab.range_labels["camera_sync"].text() == "strobe, delay"
    assert window.controller_tab.changes() == {}


def test_a_setting_of_the_app_cannot_be_edited(parent: QWidget, proxy: FakeProxy) -> None:
    """``camera_sync`` with the cameras in stream mode (issue #527): value and reason, no edit."""
    window = open_window(parent, proxy)
    event = make_settings(default_settings(), {"camera_sync": {"values": ["strobe", "delay"]}})
    own = {"camera_sync": AppSetting("delay", "The cameras are in stream mode.")}
    proxy.events.controller_settings.emit(dataclasses.replace(event, app_settings=own))
    tab = window.controller_tab
    assert not tab.editors["camera_sync"].widget.isEnabled()
    assert tab.range_labels["camera_sync"].text() == "set by the app for the cameras in stream mode"
    assert "stream mode" in tab.labels["camera_sync"].toolTip()
    assert tab.editors["flash_count"].widget.isEnabled()
    proxy.events.controller_settings.emit(event)  # the next session has trigger mode
    assert tab.editors["camera_sync"].widget.isEnabled()


def test_setting_without_a_range_gets_a_text_editor(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    proxy.events.controller_settings.emit(make_settings({"new_value": 7, "label": "x"}, {}))
    editor = window.controller_tab.editors["new_value"]
    assert isinstance(editor.widget, QLineEdit)
    editor.widget.setText("9")
    editor.widget.textEdited.emit("9")
    assert window.controller_tab.changes() == {"new_value": 9}
    editor.widget.setText("nine")
    window.controller_tab.apply()
    assert sent(proxy, "ChangeSetting") == []
    assert "not a int" in window.controller_tab.status.text()


def test_apply_sends_only_the_changed_values(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    fill(window, proxy)
    editors = window.controller_tab.editors
    window.controller_tab.apply_button.click()
    assert sent(proxy, "ChangeSetting") == []
    assert window.controller_tab.status.text() == "No value is changed."

    editors["flash_count"].widget.setValue(4)  # type: ignore[attr-defined]
    editors["radar_threshold"].widget.setValue(7.25)  # type: ignore[attr-defined]
    editors["camera_sync"].widget.setCurrentIndex(1)  # type: ignore[attr-defined]
    assert window.controller_tab.labels["flash_count"].font().bold()
    assert not window.controller_tab.labels["lockout_ms"].font().bold()
    window.controller_tab.apply_button.click()
    assert len(sent(proxy, "ChangeSetting")) == 3
    values = {c.name: c.value for c in sent(proxy, "ChangeSetting")}
    assert values == {"flash_count": 4, "camera_sync": "delay", "radar_threshold": 7.25}
    assert type(values["flash_count"]) is int and type(values["radar_threshold"]) is float


def test_refusal_text_shows_and_value_returns_to_the_controller_value(
    parent: QWidget, proxy: FakeProxy
) -> None:
    window = open_window(parent, proxy)
    fill(window, proxy)
    editor = window.controller_tab.editors["flash_width_us"]
    editor.widget.setValue(40)  # type: ignore[attr-defined]
    window.controller_tab.apply()
    assert sent(proxy, "ChangeSetting") == [commands.ChangeSetting(name="flash_width_us", value=40)]
    refusal = "flash_period_us must be flash_width_us + 400 us or more"
    proxy.events.message.emit(Message(2, "error", "controller", refusal))
    assert refusal in window.message_label.text()
    assert "#d00000" in window.message_label.styleSheet()
    # The core answers with the controller values: the editor shows the old value again.
    fill(window, proxy)
    assert editor.value() == 12
    assert not editor.changed()
    assert not window.controller_tab.labels["flash_width_us"].font().bold()


def test_controller_settings_keep_an_edit_that_was_not_sent(
    parent: QWidget, proxy: FakeProxy
) -> None:
    """Review S-F4 (inverted): a ControllerSettings (for example after the Apply of a
    different value) deleted an edit that the user did not send yet."""
    window = open_window(parent, proxy)
    fill(window, proxy)
    tab = window.controller_tab
    tab.editors["flash_width_us"].widget.setValue(30)  # type: ignore[attr-defined]
    tab.editors["flash_count"].widget.setValue(5)  # type: ignore[attr-defined]
    tab.editors["camera_sync"].widget.setCurrentIndex(1)  # type: ignore[attr-defined]
    # The controller answers (a different window or the Read button): the edits stay.
    values = default_settings() | {"flash_count": 4}
    proxy.events.controller_settings.emit(make_settings(values, ranges()))
    assert tab.editors["flash_width_us"].value() == 30
    assert tab.editors["flash_count"].value() == 5 and tab.editors["flash_count"].baseline == 4
    assert tab.editors["camera_sync"].value() == "delay"
    assert tab.changes() == {"flash_width_us": 30, "flash_count": 5, "camera_sync": "delay"}
    assert tab.labels["flash_width_us"].font().bold()
    # Apply: the next ControllerSettings gives the controller values of the sent names.
    tab.apply()
    proxy.events.controller_settings.emit(make_settings(values, ranges()))
    assert (
        tab.editors["flash_width_us"].value() == 12 and not tab.editors["flash_width_us"].changed()
    )
    assert tab.changes() == {}


def test_commands_without_a_session_say_not_sent(parent: QWidget, proxy: FakeProxy) -> None:
    """Review S-F5 (inverted): the window said "Sent" when the proxy sent nothing."""
    proxy.result = False
    window = open_window(parent, proxy)
    assert sw.NOT_SENT_TEXT in window.controller_tab.status.text()
    fill(window, proxy)
    window.controller_tab.editors["flash_count"].widget.setValue(4)  # type: ignore[attr-defined]
    window.controller_tab.apply()
    assert window.controller_tab.status.text() == sw.NOT_SENT_TEXT
    window.session_tab.arm_time.setValue(120)
    window.session_tab.arm_apply.click()
    assert window.session_tab.status.text() == sw.NOT_SENT_TEXT
    assert sw._last_arm_time_s == sw.ARM_TIME_DEFAULT_S  # not sent: not kept
    box = window.cameras_tab.boxes["a"]
    box.editors["gain"].setValue(20.0)
    box.apply()
    assert box.status.text() == sw.NOT_SENT_TEXT
    assert sw.NOT_SENT_TEXT in window.message_label.text()
    window.strobe_tab.stop_button.click()
    assert window.message_label.text() == "No session: the app cannot send stop."


def test_settings_are_read_again_at_the_first_arm_state(parent: QWidget, proxy: FakeProxy) -> None:
    """Review S-F5: the window opened before the session; its first ReadSettings was lost."""
    proxy.result = False
    window = open_window(parent, proxy)
    assert sent(proxy, "ReadSettings") == [commands.ReadSettings()]
    proxy.result = None  # the session runs now
    proxy.events.arm_state.emit(make_arm_state())
    assert sent(proxy, "ReadSettings") == [commands.ReadSettings(), commands.ReadSettings()]
    assert window.controller_tab.status.text() == "Waiting for the controller settings."
    proxy.events.arm_state.emit(make_arm_state())  # only one time
    assert len(sent(proxy, "ReadSettings")) == 2


def test_a_changed_range_replaces_the_editor(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    fill(window, proxy)
    new_ranges = ranges() | {"flash_count": [1, 8]}
    proxy.events.controller_settings.emit(make_settings(default_settings(), new_ranges))
    widget = window.controller_tab.editors["flash_count"].widget
    assert isinstance(widget, QSpinBox) and widget.maximum() == 8
    assert len(window.controller_tab.editors) == len(default_settings())


def test_controller_value_outside_its_range_is_marked_and_not_sent(
    parent: QWidget, proxy: FakeProxy
) -> None:
    window = open_window(parent, proxy)
    values = default_settings() | {"flash_count": 20}
    proxy.events.controller_settings.emit(make_settings(values, ranges()))
    assert "outside the range" in window.controller_tab.range_labels["flash_count"].text()
    window.controller_tab.apply()
    assert sent(proxy, "ChangeSetting") == []


def test_read_again_sends_read_settings(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    window.controller_tab.read_button.click()
    assert sent(proxy, "ReadSettings") == [commands.ReadSettings(), commands.ReadSettings()]


def test_parse_range_forms() -> None:
    assert sw.parse_range([1, 16]) == sw.Range(1.0, 16.0)
    assert sw.parse_range([1.5, 1000.0]) == sw.Range(1.5, 1000.0, is_float=True)
    assert sw.parse_range([0, 10], 2.5) == sw.Range(0.0, 10.0, is_float=True)
    assert sw.parse_range(["strobe", "delay"]) == sw.Range(choices=("strobe", "delay"))
    assert sw.parse_range({"min": 0, "max": 5}) == sw.Range(0.0, 5.0)
    assert sw.parse_range({"choices": ["a"]}) == sw.Range(choices=("a",))
    assert sw.parse_range([5, 1]) is None
    assert sw.parse_range(None) is None
    assert sw.parse_range([]) is None


# ----- cameras --------------------------------------------------------------------------------


def test_camera_controls_and_image_info(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    box = window.cameras_tab.boxes["a"]
    names = list(box.editors)
    assert names[:2] == ["exposure", "gain"]
    assert "brightness" in names and "white_balance_temperature" in names
    assert "focus" not in names  # not a settable control
    exposure = box.editors["exposure"]
    assert (exposure.minimum(), exposure.maximum(), exposure.value()) == (-13.0, -1.0, -8.0)
    assert box.editors["gain"].maximum() == 100.0
    assert box.editors["white_balance_temperature"].value() == 4600.0
    assert box.info["size"].text() == "1280 x 800"
    assert box.info["format"].text() == "MJPG"
    assert box.info["pixels"].text() == "unchanged"
    # Camera B has no settings: exposure and gain are there, marked "not read".
    box_b = window.cameras_tab.boxes["b"]
    assert list(box_b.editors) == ["exposure", "gain"]
    assert box_b.labels["exposure"].text() == "exposure (not read)"
    assert box_b.info["size"].text() == "not known"
    # Review S-F6: the limits are shown; without a range: "range not known".
    assert box.range_labels["exposure"].text() == "-13 to -1"
    assert box.range_labels["brightness"].text() == sw.RANGE_NOT_KNOWN
    assert box_b.range_labels["gain"].text() == sw.RANGE_NOT_KNOWN


def test_the_box_shows_the_ranges_of_the_opencv_camera_layer(
    parent: QWidget, proxy: FakeProxy
) -> None:
    """Issue #35: the ranges that the device layer reads, not "range not known"."""
    device = FakeDevice("cam")
    layer, _ = make_layer("DSHOW", device)
    layer.open()
    try:
        proxy.cameras["a"] = layer.settings()
    finally:
        layer.close()
    box = open_window(parent, proxy).cameras_tab.boxes["a"]
    for name in ("exposure", "gain"):
        lo, hi = device.controls[name][2:4]
        assert box.range_labels[name].text() == f"{lo} to {hi}"
        assert (box.editors[name].minimum(), box.editors[name].maximum()) == (lo, hi)


def layer_settings(controls: dict[str, list[Any]]) -> dict[str, Any]:
    """`settings()` of the OpenCV camera layer on a fake device with these controls."""
    device = FakeDevice("cam")
    device.controls.update(controls)
    layer, _ = make_layer("DSHOW", device)
    layer.open()
    try:
        return layer.settings()
    finally:
        layer.close()


def test_the_box_shows_the_range_of_controls_with_a_different_device_name(
    parent: QWidget, proxy: FakeProxy
) -> None:
    """Review 1 of #439: `white_balance` and `backlight_compensation` are DirectShow names."""
    proxy.cameras["a"] = layer_settings(
        {
            "white_balance": [4600, FLAG_MANUAL, 2800, 6500, 1, 4600],
            "backlight_compensation": [1, FLAG_MANUAL, 0, 2, 1, 1],
        }
    )
    box = open_window(parent, proxy).cameras_tab.boxes["a"]
    assert box.range_labels["white_balance_temperature"].text() == "2800 to 6500"
    assert box.editors["white_balance_temperature"].value() == 4600
    assert box.range_labels["backlight"].text() == "0 to 2"
    assert box.editors["backlight"].value() == 1


@pytest.mark.parametrize(
    ("name", "value", "lo", "hi", "edit"),
    [("gain", 10, 0, 0, 30), ("brightness", 500, -64, 64, 30), ("exposure", -6, -13, -7, -5)],
)
def test_a_range_without_the_device_value_does_not_block_the_control(
    parent: QWidget, proxy: FakeProxy, name: str, value: int, lo: int, hi: int, edit: int
) -> None:
    """Review 2 of #439: the box shows the value of the device, and an edit is sent."""
    proxy.cameras["a"] = layer_settings({name: [value, FLAG_MANUAL, lo, hi, 1, 0]})
    box = open_window(parent, proxy).cameras_tab.boxes["a"]
    assert box.editors[name].value() == value and box.changes() == {}
    assert box.range_labels[name].text() == sw.RANGE_NOT_KNOWN
    box.editors[name].setValue(edit)
    box.apply()
    assert sent(proxy, "SetCameraControls") == [
        commands.SetCameraControls(camera="a", controls={name: float(edit)})
    ]


def test_a_control_with_a_range_and_no_value_can_be_changed(
    parent: QWidget, proxy: FakeProxy
) -> None:
    """Review 3 of #439: the device gives the range, but the read of the value fails. The
    field shows the permitted value nearest to 0, and the label says that it is not read."""
    proxy.cameras["a"] = layer_settings({"exposure": [None, FLAG_MANUAL, -13, -1, 1, -6]})
    box = open_window(parent, proxy).cameras_tab.boxes["a"]
    assert box.labels["exposure"].text() == "exposure (not read)"
    assert box.range_labels["exposure"].text() == "-13 to -1"
    assert box.editors["exposure"].value() == -1 and box.changes() == {}
    box.editors["exposure"].setValue(-5)
    assert box.labels["exposure"].text() == "exposure"
    box.apply()
    assert sent(proxy, "SetCameraControls") == [
        commands.SetCameraControls(camera="a", controls={"exposure": -5.0})
    ]


def test_device_controls_are_whole_numbers(parent: QWidget, proxy: FakeProxy) -> None:
    """Review S-F6: DirectShow device controls are integers: no decimals in the editor."""
    proxy.cameras["a"] = dict(CAMERA_A) | {"controls_source": "device", "gain": 10}
    window = open_window(parent, proxy)
    box = window.cameras_tab.boxes["a"]
    assert box.editors["gain"].decimals() == 0 and box.editors["exposure"].decimals() == 0
    proxy.cameras["b"] = {"exposure": -8.5, "gain": 0.0, "controls_source": "opencv"}
    box_b = window.cameras_tab.boxes["b"]
    box_b.refresh()
    assert box_b.editors["exposure"].decimals() == 2


def test_camera_apply_sends_the_changed_controls(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    box = window.cameras_tab.boxes["a"]
    box.apply_button.click()
    assert sent(proxy, "SetCameraControls") == []
    box.editors["exposure"].setValue(-6.0)
    box.editors["gain"].setValue(20.0)
    box.apply_button.click()
    assert sent(proxy, "SetCameraControls") == [
        commands.SetCameraControls(camera="a", controls={"exposure": -6.0, "gain": 20.0})
    ]


def test_camera_status_reads_the_settings_again(parent: QWidget, proxy: FakeProxy) -> None:
    """A CameraStatus reads the settings again. The controls of the last Apply show the read
    values (issue #366: an edit that was not sent stays, see the next test)."""
    window = open_window(parent, proxy)
    box = window.cameras_tab.boxes["a"]
    box.editors["exposure"].setValue(-6.0)
    box.apply()
    assert sent(proxy, "SetCameraControls") == [
        commands.SetCameraControls(camera="a", controls={"exposure": -6.0})
    ]
    proxy.cameras["a"]["exposure"] = -7.0
    proxy.events.camera_status.emit(CameraStatus(3, "a", True, "stream", "Camera A: controls set."))
    assert box.editors["exposure"].value() == -7.0
    assert box.changes() == {}
    assert box.status.text() == "Camera A: controls set."


def test_camera_status_keeps_an_edit_that_was_not_sent(parent: QWidget, proxy: FakeProxy) -> None:
    """Issue #366 (owner decision of 21 December 2026): a CameraStatus (also at each arm and
    disarm) does not delete an edit that the user did not send, as the controller tab. The
    read value becomes the baseline of the field; the other fields show the read values."""
    window = open_window(parent, proxy)
    box = window.cameras_tab.boxes["a"]
    box.editors["gain"].setValue(20.0)
    proxy.cameras["a"]["gain"] = 12.0
    proxy.cameras["a"]["exposure"] = -7.0
    for t in (3, 4):  # two status events: the edit stays
        proxy.events.camera_status.emit(CameraStatus(t, "a", True, "stream", ""))
    assert box.editors["gain"].value() == 20.0
    assert box.baselines["gain"] == 12.0
    assert box.editors["exposure"].value() == -7.0
    assert box.changes() == {"gain": 20.0}
    assert box.labels["gain"].font().bold()  # marked as changed
    assert not box.labels["exposure"].font().bold()
    # After the Apply, the next read shows the value of the camera.
    box.apply()
    proxy.cameras["a"]["gain"] = 19.0
    proxy.events.camera_status.emit(CameraStatus(5, "a", True, "stream", ""))
    assert box.editors["gain"].value() == 19.0
    assert box.changes() == {}
    # A changed exposure that was not sent stays too (also with the flash minimum).
    box.editors["exposure"].setValue(-5.0)
    proxy.cameras["a"]["exposure"] = -8.0
    proxy.events.camera_status.emit(CameraStatus(6, "a", True, "stream", ""))
    assert box.editors["exposure"].value() == -5.0
    assert box.changes() == {"exposure": -5.0}


def test_a_kept_camera_edit_is_dropped_when_the_range_changes(
    parent: QWidget, proxy: FakeProxy
) -> None:
    """Review A3 of #384: an edit that was not sent is dropped when the range of its control
    changes (as the controller tab): the field shows the read value, not the edit cut to the
    new range. An edit of a control whose range does not change stays."""
    window = open_window(parent, proxy)
    box = window.cameras_tab.boxes["a"]
    box.editors["gain"].setValue(80.0)
    box.editors["exposure"].setValue(-5.0)
    proxy.cameras["a"]["ranges"] = {"exposure": [-13, -1], "gain": {"min": 0, "max": 50}}
    proxy.cameras["a"]["gain"] = 12.0
    proxy.events.camera_status.emit(CameraStatus(3, "a", True, "stream", ""))
    assert box.editors["gain"].value() == 12.0
    assert box.editors["exposure"].value() == -5.0
    assert box.changes() == {"exposure": -5.0}
    assert not box.labels["gain"].font().bold()
    # A read without a range (the camera is disconnected) is not a change of the range.
    box.editors["gain"].setValue(40.0)
    saved = proxy.cameras["a"]
    proxy.cameras["a"] = {}
    proxy.events.camera_status.emit(CameraStatus(4, "a", False, None, ""))
    proxy.cameras["a"] = saved
    proxy.events.camera_status.emit(CameraStatus(5, "a", True, "stream", ""))
    assert box.changes() == {"exposure": -5.0, "gain": 40.0}


def test_an_edit_after_apply_stays_when_the_camera_answers(
    parent: QWidget, proxy: FakeProxy
) -> None:
    """Review A4 of #384: the box keeps the sent values. An edit made after Apply and before
    the answer of the camera stays when it is different from the sent value; a field that
    still has the sent value shows the value of the camera."""
    window = open_window(parent, proxy)
    box = window.cameras_tab.boxes["a"]
    box.editors["gain"].setValue(20.0)
    box.editors["brightness"].setValue(5.0)
    box.apply()
    assert sent(proxy, "SetCameraControls") == [
        commands.SetCameraControls(camera="a", controls={"gain": 20.0, "brightness": 5.0})
    ]
    box.editors["gain"].setValue(30.0)  # a new edit before the camera answers
    proxy.cameras["a"]["gain"] = 20.0
    proxy.cameras["a"]["brightness"] = 4.0  # the camera took another value
    proxy.events.camera_status.emit(CameraStatus(3, "a", True, "stream", ""))
    assert box.editors["gain"].value() == 30.0
    assert box.baselines["gain"] == 20.0
    assert box.editors["brightness"].value() == 4.0
    assert box.changes() == {"gain": 30.0}
    assert box.labels["gain"].font().bold()


def test_camera_settings_error_is_shown(parent: QWidget, proxy: FakeProxy) -> None:
    def broken(camera: str) -> dict[str, Any]:
        raise RuntimeError("no app")

    proxy.camera_settings = broken  # type: ignore[method-assign]
    window = open_window(parent, proxy)
    assert "no app" in window.cameras_tab.boxes["a"].status.text()


# ----- session --------------------------------------------------------------------------------


def test_arm_time_limits_and_apply(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    spin = window.session_tab.arm_time
    assert (spin.minimum(), spin.maximum(), spin.value()) == (10, 600, 300)
    spin.setValue(5)
    assert spin.value() == 10
    spin.setValue(9999)
    assert spin.value() == 600
    spin.setValue(120)
    window.session_tab.arm_apply.click()
    assert sent(proxy, "SetArmTime") == [commands.SetArmTime(seconds=120)]
    window.close()
    window2 = open_window(parent, proxy)  # the window shows the last value that it sent
    assert window2.session_tab.arm_time.value() == 120


def test_session_tab_says_that_only_ready_extends(parent: QWidget, proxy: FakeProxy) -> None:
    """Issue #50: with firmware 0.7.0 each key other than Stop extends. With older firmware
    only R and the Ready button extend. No other key arms."""
    window = open_window(parent, proxy)
    texts = [w.text() for w in window.session_tab.findChildren(type(window.message_label))]
    (text,) = [t.replace("\n", " ") for t in texts if "arm time again" in t.replace("\n", " ")]
    assert "each key and each button of the main window other than Stop" in text
    assert "(firmware 0.7.0 or later)" in text
    assert "With older firmware, only R and the Ready button start it again." in text
    assert "Only R and the Ready button start a normal arm." in text
    assert "#50" not in text


def test_data_root_is_read_only(parent: QWidget, proxy: FakeProxy, tmp_path: Path) -> None:
    proxy.session = FakeSession(tmp_path / "2026-12-08_101500_test")
    window = open_window(parent, proxy)
    assert window.session_tab.data_root.isReadOnly()
    assert window.session_tab.data_root.text() == str(tmp_path)
    assert window.session_tab.session_folder.text().endswith("2026-12-08_101500_test")


def test_data_root_without_a_session() -> None:
    root, folder = sw.data_root_texts(object())
    assert root.endswith("(default)") and folder == "no session"

    class WithParams:
        params = type("P", (), {"data_root": Path("D:/flopshot-data")})()

    assert sw.data_root_texts(WithParams())[0] == str(Path("D:/flopshot-data"))


# ----- bench arm ------------------------------------------------------------------------------


def answer(monkeypatch: pytest.MonkeyPatch, yes: bool) -> list[str]:
    """Replace the wait for the answer of the confirmation window: the answer ``yes``."""
    texts: list[str] = []

    def fake_run(box: QMessageBox) -> bool:
        texts.append(box.text())
        return yes

    monkeypatch.setattr(sw, "run_confirm_box", fake_run)
    return texts


def in_box(qapp: QApplication, action: Callable[[QMessageBox], None], log: list[str]) -> None:
    """Run ``action`` on the real confirmation window when it is open (its own event loop)."""

    def step() -> None:
        box = QApplication.activeModalWidget()
        if not isinstance(box, QMessageBox):
            QTimer.singleShot(10, step)
            return
        default, escape = box.defaultButton(), box.escapeButton()
        log.append(f"default={default.text() if default else None}")
        log.append(f"escape={escape.text() if escape else None}")
        try:
            action(box)
        finally:
            if shiboken6.isValid(box) and box.isVisible():
                box.done(0)

    QTimer.singleShot(0, step)


def ready_window(parent: QWidget, proxy: FakeProxy) -> sw.SettingsWindow:
    window = open_window(parent, proxy)
    proxy.events.arm_state.emit(make_arm_state(state="idle", can_arm=True))
    window.tabs.setCurrentWidget(window.strobe_tab)
    assert window.strobe_tab.bench_button.isEnabled()
    return window


def test_bench_arm_sends_nothing_without_yes(
    parent: QWidget, proxy: FakeProxy, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = ready_window(parent, proxy)
    texts = answer(monkeypatch, False)
    window.strobe_tab.bench_button.click()
    assert len(texts) == 1 and sw.WARNING_TEXT in texts[0] and sw.EYE_TEXT in texts[0]
    assert sent(proxy, "BenchArm") == []
    assert "Nothing is sent" in window.message_label.text()
    assert window.strobe_tab.bench_button.isEnabled()


def test_real_box_default_no_plain_texts_and_keys_send_nothing(
    parent: QWidget, proxy: FakeProxy, qapp: QApplication
) -> None:
    """Review S-F3: "&Yes" had the mnemonic Y. The texts are plain; Enter, Space, Esc, Y and
    Alt+Y give "No"."""
    window = ready_window(parent, proxy)
    log: list[str] = []
    keys = [
        (Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Y, Qt.KeyboardModifier.NoModifier),
        (Qt.Key.Key_Y, Qt.KeyboardModifier.AltModifier),
    ]
    for key, modifier in keys:

        def push(box: QMessageBox, k: Qt.Key = key, m: Qt.KeyboardModifier = modifier) -> None:
            texts = [b.text() for b in box.buttons()]
            log.append(f"buttons={sorted(texts)}")
            QTest.keyClick(box.focusWidget() or box, k, m)

        in_box(qapp, push, log)
        window.strobe_tab.bench_button.click()
    assert sent(proxy, "BenchArm") == []
    assert all(entry == "buttons=['No', 'Yes']" for entry in log if entry.startswith("buttons"))
    assert "default=No" in log and "escape=No" in log


def test_real_box_yes_click_sends_bench_arm(
    parent: QWidget, proxy: FakeProxy, qapp: QApplication
) -> None:
    window = ready_window(parent, proxy)
    log: list[str] = []
    in_box(qapp, lambda box: box.button(QMessageBox.StandardButton.Yes).click(), log)
    window.strobe_tab.bench_button.click()
    assert sent(proxy, "BenchArm") == [commands.BenchArm(seconds=30, confirmed=True)]


@pytest.mark.parametrize(
    "state",
    [
        {"state": "armed", "armed": True},
        {"state": "fault", "can_arm": False, "reason": "A fault occurred."},
        {"state": "idle", "can_arm": False, "reason": "The controller is not connected."},
        {"state": "stopped"},
    ],
    ids=["armed", "fault", "not-connected", "stopped"],
)
def test_yes_after_the_state_changed_sends_nothing(
    parent: QWidget, proxy: FakeProxy, qapp: QApplication, state: dict[str, Any]
) -> None:
    """Review S-F2 (inverted): the window checks the state again after the answer."""
    window = ready_window(parent, proxy)
    log: list[str] = []

    def change_then_yes(box: QMessageBox) -> None:
        proxy.events.arm_state.emit(make_arm_state(**state))
        box.button(QMessageBox.StandardButton.Yes).click()

    in_box(qapp, change_then_yes, log)
    window.strobe_tab.bench_button.click()
    assert sent(proxy, "BenchArm") == []
    assert "Nothing is sent" in window.message_label.text()


def test_session_end_while_the_box_is_open_sends_nothing_and_does_not_crash(
    parent: QWidget, proxy: FakeProxy, qapp: QApplication
) -> None:
    """Review S-F1 (inverted): a session end while the box was open crashed the app (the box
    was freed two times). The box is a heap object now, and nothing is sent."""
    window = ready_window(parent, proxy)
    log: list[str] = []

    def end_then_yes(box: QMessageBox) -> None:
        proxy.events.session_ended.emit(SessionEnded(5, "folder", {}))
        qapp.processEvents()
        log.append(f"closed={window.closed}")
        if shiboken6.isValid(box) and box.isVisible():
            box.button(QMessageBox.StandardButton.Yes).click()

    in_box(qapp, end_then_yes, log)
    window.strobe_tab.bench_button.click()
    for _ in range(3):
        qapp.processEvents()
    assert "closed=True" in log
    assert sent(proxy, "BenchArm") == []


def test_button_disabled_after_yes_until_the_state_changes(
    parent: QWidget, proxy: FakeProxy, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review S-F7 (inverted): no second bench arm before the controller answers."""
    window = ready_window(parent, proxy)
    tab = window.strobe_tab
    answer(monkeypatch, True)
    tab.bench_button.click()
    assert len(sent(proxy, "BenchArm")) == 1
    assert not tab.bench_button.isEnabled()
    # The core's ArmState after bench(): the state is still idle.
    proxy.events.arm_state.emit(make_arm_state(state="idle", text="Bench arm requested."))
    assert not tab.bench_button.isEnabled()
    tab.ask_bench_arm()
    assert len(sent(proxy, "BenchArm")) == 1
    proxy.events.arm_state.emit(make_arm_state(state="bench", armed=True))
    assert not tab.bench_button.isEnabled()
    proxy.events.arm_state.emit(make_arm_state(state="idle"))
    assert tab.bench_button.isEnabled()


def test_button_enabled_again_after_the_block_time(
    parent: QWidget, proxy: FakeProxy, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A refused bench arm gives no new state: the button operates again after the block."""
    window = ready_window(parent, proxy)
    tab = window.strobe_tab
    answer(monkeypatch, True)
    tab.bench_button.click()
    assert tab.resend_block.isActive() and not tab.bench_button.isEnabled()
    tab.resend_block.stop()
    tab._end_resend_block()
    assert tab.bench_button.isEnabled()


def test_bench_arm_with_yes_sends_confirmed_bench_arm(
    parent: QWidget, proxy: FakeProxy, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = open_window(parent, proxy)
    proxy.events.arm_state.emit(make_arm_state(state="idle", can_arm=True))
    window.strobe_tab.seconds.setValue(45)
    texts = answer(monkeypatch, True)
    window.strobe_tab.bench_button.click()
    assert "45 s" in texts[0]
    assert sent(proxy, "BenchArm") == [commands.BenchArm(seconds=45, confirmed=True)]


def test_bench_seconds_limits(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    spin = window.strobe_tab.seconds
    assert (spin.minimum(), spin.maximum(), spin.value()) == (1, 600, 30)
    # The firmware sends no bench range (review S-F8): the limits stay 1 s to 600 s.
    proxy.events.controller_settings.emit(make_settings(default_settings(), {"bench_s": [1, 60]}))
    assert (spin.minimum(), spin.maximum()) == (1, 600)
    assert not hasattr(sw, "BENCH_RANGE_NAMES")


def test_bench_arm_has_no_keyboard_path(
    parent: QWidget, proxy: FakeProxy, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    window = open_window(parent, proxy)
    texts = answer(monkeypatch, True)
    button = window.strobe_tab.bench_button
    assert button.shortcut() == QKeySequence()
    assert "&" not in button.text()
    assert button.focusPolicy() == Qt.FocusPolicy.NoFocus
    for b in window.findChildren(QPushButton):
        assert not b.autoDefault() and not b.isDefault()
    window.tabs.setCurrentWidget(window.strobe_tab)
    window.strobe_tab.seconds.setFocus()
    for key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_B):
        QTest.keyClick(window.strobe_tab.seconds, key)
        QTest.keyClick(window, key)
    QTest.keyClick(window, Qt.Key.Key_B, Qt.KeyboardModifier.AltModifier)
    qapp.processEvents()
    assert texts == []
    assert sent(proxy, "BenchArm") == []


def test_bench_button_is_disabled_until_an_arm_state_permits_it(
    parent: QWidget, proxy: FakeProxy, monkeypatch: pytest.MonkeyPatch
) -> None:
    texts = answer(monkeypatch, True)
    window = open_window(parent, proxy)
    assert not window.strobe_tab.bench_button.isEnabled()
    window.strobe_tab.ask_bench_arm()
    assert texts == [] and sent(proxy, "BenchArm") == []


def test_window_starts_from_the_last_arm_state_of_the_proxy(
    parent: QWidget, proxy: FakeProxy
) -> None:
    proxy.arm_state = make_arm_state(state="idle", can_arm=True, arm_time_s=120)
    window = open_window(parent, proxy)
    assert window.strobe_tab.bench_button.isEnabled()
    assert window.session_tab.arm_time.value() == 120
    assert "120 s" in window.session_tab.core_arm_time.text()


def test_session_tab_shows_the_arm_time_of_the_core(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    tab = window.session_tab
    assert "not known" in tab.core_arm_time.text()
    proxy.events.arm_state.emit(make_arm_state(arm_time_s=200))
    assert tab.arm_time.value() == 200 and "200 s" in tab.core_arm_time.text()
    tab.arm_time.setValue(90)  # the user edits: a new ArmState does not overwrite it
    proxy.events.arm_state.emit(make_arm_state(arm_time_s=200, can_arm=False, reason="x"))
    assert tab.arm_time.value() == 90
    tab.arm_apply.click()
    proxy.events.arm_state.emit(make_arm_state(arm_time_s=90))
    assert tab.arm_time.value() == 90 and "90 s" in tab.core_arm_time.text()


def test_bench_button_follows_the_arm_state(parent: QWidget, proxy: FakeProxy) -> None:
    now = [10_000_000_000]
    window = sw.SettingsWindow(parent, proxy, clock=lambda: now[0])
    tab = window.strobe_tab
    proxy.events.arm_state.emit(
        make_arm_state(state="idle", can_arm=False, reason="the preview is open")
    )
    assert not tab.bench_button.isEnabled()
    assert "the preview is open" in tab.state_label.text()
    proxy.events.arm_state.emit(make_arm_state(state="idle", can_arm=True))
    assert tab.bench_button.isEnabled()
    proxy.events.arm_state.emit(
        make_arm_state(state="bench", armed=True, can_arm=True, arm_end_ns=now[0] + 25 * 10**9)
    )
    assert not tab.bench_button.isEnabled()
    assert "BENCH" in tab.state_label.text() and "25 s" in tab.state_label.text()
    assert tab.countdown.isActive()
    now[0] += 30 * 10**9
    tab._show_state()
    assert not tab.countdown.isActive()
    window.close()


def test_stop_button_and_esc_send_stop(
    parent: QWidget, proxy: FakeProxy, qapp: QApplication
) -> None:
    window = open_window(parent, proxy)
    window.strobe_tab.stop_button.click()
    assert sent(proxy, "Stop") == [commands.Stop()]
    QTest.keyClick(window, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert sent(proxy, "Stop") == [commands.Stop(), commands.Stop()]
    assert window.isVisible()  # Esc stops; it does not close the window


def test_esc_in_a_field_of_the_window_sends_one_stop(
    parent: QWidget, proxy: FakeProxy, qapp: QApplication
) -> None:
    """Issue #365: the one Stop path. Esc in a field of the window (also with a modifier)
    sends one Stop, and the window stays open. After the close, Esc sends nothing."""
    window = open_window(parent, proxy)
    proxy.result = True  # as AppProxy with a session (the Stop path reads None as not sent)
    window.tabs.setCurrentWidget(window.session_tab)
    field = window.session_tab.arm_time
    QTest.keyClick(field, Qt.Key.Key_Escape)
    QTest.keyClick(field, Qt.Key.Key_Escape, Qt.KeyboardModifier.ShiftModifier)
    qapp.processEvents()
    assert sent(proxy, "Stop") == [commands.Stop(), commands.Stop()]
    assert window.isVisible()
    assert window.message_label.text() == "Stop sent."
    window.close()
    QTest.keyClick(parent, Qt.Key.Key_Escape)
    assert sent(proxy, "Stop") == [commands.Stop(), commands.Stop()]


def test_esc_in_a_widget_that_accepts_esc_sends_one_stop(
    parent: QWidget, proxy: FakeProxy, qapp: QApplication
) -> None:
    """Review A2 of #384: the event filter of the window sends Stop also when the widget that
    has the focus accepts Esc itself (the key event did not reach the window before #365)."""

    class EscField(QLineEdit):
        def __init__(self, owner: QWidget) -> None:
            super().__init__(owner)
            self.esc_keys = 0

        def keyPressEvent(self, event: Any) -> None:  # noqa: N802 (Qt name)
            if event.key() == Qt.Key.Key_Escape:
                self.esc_keys += 1
                event.accept()  # the key does not go to the window
                return
            super().keyPressEvent(event)

    window = open_window(parent, proxy)
    proxy.result = True  # as AppProxy with a session
    field = EscField(window)
    field.show()
    field.setFocus()
    qapp.processEvents()
    QTest.keyClick(field, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert sent(proxy, "Stop") == [commands.Stop()]
    assert window.isVisible()


def test_warning_text_is_in_the_window(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    labels = [w.text() for w in window.findChildren(type(window.message_label))]
    assert sw.WARNING_TEXT in labels
    assert sw.EYE_TEXT in labels  # docs/safety.md section 2 (review S-F9)
    assert "DO NOT LOOK AT THE EMITTERS" in sw.EYE_TEXT and "100 mm" in sw.EYE_TEXT
    assert "docs/safety.md" in sw.WARNING_TEXT
    assert sw.WARNING_TEXT.startswith("WARNING: THE STROBE GIVES INFRARED RADIATION")


# ----- close ----------------------------------------------------------------------------------


def test_close_disconnects_and_session_end_closes(
    parent: QWidget, proxy: FakeProxy, qapp: QApplication
) -> None:
    window = open_window(parent, proxy)
    proxy.events.session_ended.emit(SessionEnded(5, "folder", {}))
    assert window.closed
    qapp.processEvents()
    # No crash and no change when an event arrives after the close.
    fill(None, proxy)  # type: ignore[arg-type]
    proxy.events.message.emit(Message(6, "info", "core", "late"))
    assert sw.find_settings(parent) is None


# ----- rotation of the cameras (Cameras tab) -----------------------------------------------


def store_at(path: Path) -> Any:
    """An isolated preference store of the test (never the real settings file)."""
    from PySide6.QtCore import QSettings

    return QSettings(str(path / "ui.ini"), QSettings.Format.IniFormat)


def test_the_rotation_control_stores_the_rotation_at_once(
    parent: QWidget, proxy: FakeProxy, tmp_path: Path
) -> None:
    from flopshot.cameras.rotation import load_rotations

    store = store_at(tmp_path)
    parent.store = store  # type: ignore[attr-defined]  # as the main window
    window = open_window(parent, proxy)
    assert window.store is store
    combo = window.findChild(QComboBox, "camera_a_rotation")
    other = window.findChild(QComboBox, "camera_b_rotation")
    assert combo is not None and other is not None and combo.isEnabled()
    assert (combo.currentData(), other.currentData()) == (0, 0)
    assert [combo.itemData(i) for i in range(combo.count())] == [0, 180]
    combo.setCurrentIndex(1)
    assert load_rotations(store_at(tmp_path)) == {"a": 180, "b": 0}  # in the file at once
    assert "next session" in window.cameras_tab.boxes["a"].status.text()
    window.close()
    # A new window shows the stored value.
    again = open_window(parent, proxy)
    combo = again.findChild(QComboBox, "camera_a_rotation")
    assert combo is not None and combo.currentData() == 180


def test_the_cameras_tab_warns_when_the_rotations_of_a_and_b_differ(
    parent: QWidget, proxy: FakeProxy, tmp_path: Path
) -> None:
    """Review F6."""
    parent.store = store_at(tmp_path)  # type: ignore[attr-defined]
    window = open_window(parent, proxy)
    warning = window.cameras_tab.rotation_warning
    assert warning.text() == "" and warning.isHidden()
    combo = window.findChild(QComboBox, "camera_a_rotation")
    assert combo is not None
    combo.setCurrentIndex(1)
    assert "Camera A turns its frames by 180 degrees and camera B by 0 degrees" in warning.text()
    assert not warning.isHidden()
    other = window.findChild(QComboBox, "camera_b_rotation")
    assert other is not None
    other.setCurrentIndex(1)
    assert warning.text() == "" and warning.isHidden()
    window.close()


def test_the_rotation_control_without_a_store_is_disabled(
    parent: QWidget, proxy: FakeProxy
) -> None:
    window = open_window(parent, proxy)
    assert window.store is None
    combo = window.findChild(QComboBox, "camera_a_rotation")
    assert combo is not None and not combo.isEnabled() and combo.currentData() == 0


def test_the_camera_info_shows_the_rotation_and_the_stream_focus(
    parent: QWidget, proxy: FakeProxy
) -> None:
    proxy.cameras["a"] |= {"rotation": 180, "stream_focus": "manual"}
    window = open_window(parent, proxy)
    box = window.cameras_tab.boxes["a"]
    assert box.info["rotation"].text() == "180"
    assert box.info["stream_focus"].text() == "manual"
    assert window.cameras_tab.boxes["b"].info["rotation"].text() == "not known"


# ----- flash sequence minimum exposure (issue #222) -------------------------------------------


def test_cameras_tab_shows_and_clamps_minimum_exposure_and_updates_live(
    parent: QWidget, proxy: FakeProxy
) -> None:
    proxy.cameras["a"] = dict(CAMERA_A) | {"exposure": -5.0}
    window = open_window(parent, proxy)
    box_a = window.cameras_tab.boxes["a"]
    box_b = window.cameras_tab.boxes["b"]

    assert sw.MIN_EXPOSURE_UNKNOWN_TEXT in box_a.min_exposure_label.text()
    assert box_a.editors["exposure"].minimum() == -13.0

    # Default 8 flashes -> 12 462 us, min_log2 = -6 (15 625 us).
    fill(window, proxy)
    assert "12 462 us" in box_a.min_exposure_label.text()
    assert "exposure >= -6" in box_a.min_exposure_label.text()
    assert box_a.editors["exposure"].minimum() == -6.0
    assert box_a.editors["exposure"].value() == -5.0
    assert box_a.changes() == {}
    assert box_b.editors["exposure"].minimum() == -6.0
    assert box_b.changes() == {}  # unread camera stays clean

    box_a.editors["exposure"].setValue(-8.0)
    assert box_a.editors["exposure"].value() == -6.0

    # Raising flash_count to 12 gives 19 462 us -> min_log2 = -5.
    higher = default_settings() | {"flash_count": 12}
    proxy.events.controller_settings.emit(make_settings(higher, ranges()))
    assert "19 462 us" in box_a.min_exposure_label.text()
    assert "exposure >= -5" in box_a.min_exposure_label.text()
    assert box_a.editors["exposure"].minimum() == -5.0

    # Lowering to 3 flashes / 1500 us gives 3 212 us -> min_log2 = -8.
    shorter = default_settings() | {"flash_count": 3, "flash_period_us": 1500}
    proxy.events.controller_settings.emit(make_settings(shorter, ranges()))
    assert "3 212 us" in box_a.min_exposure_label.text()
    assert "exposure >= -8" in box_a.min_exposure_label.text()
    assert box_a.editors["exposure"].minimum() == -8.0

    # CameraStatus / refresh keeps the enforced floor for the active controller settings.
    proxy.cameras["a"]["exposure"] = -6.0
    proxy.events.camera_status.emit(CameraStatus(9, "a", True, "stream", "Controls refreshed."))
    assert box_a.editors["exposure"].minimum() == -8.0 and box_a.editors["exposure"].value() == -6.0


def test_cameras_tab_handles_camera_range_and_non_log2_unit_safely(
    parent: QWidget, proxy: FakeProxy
) -> None:
    proxy.cameras["a"] = dict(CAMERA_A) | {"ranges": {"exposure": [-4, -1]}, "exposure": -3.0}
    proxy.cameras["b"] = {
        "exposure": 5.0,
        "gain": 0.0,
        "exposure_unit": "ms",
        "ranges": {"exposure": [1, 30]},
    }
    window = open_window(parent, proxy)
    fill(window, proxy)
    box_a = window.cameras_tab.boxes["a"]
    box_b = window.cameras_tab.boxes["b"]

    # Camera A's own minimum (-4) is stricter than -6 -> max(-4, -6) == -4.
    assert box_a.editors["exposure"].minimum() == -4.0
    # Camera B has unit "ms" -> minimum not coerced to -6 in spinbox; warning shown.
    assert box_b.editors["exposure"].minimum() == 1.0
    assert "not log2 s" in box_b.min_exposure_label.text()

    # If controller requirement exceeds camera maximum (-7 < -6), keep camera max intact.
    proxy.cameras["a"] = dict(CAMERA_A) | {"ranges": {"exposure": [-13, -7]}, "exposure": -8.0}
    box_a.refresh()
    assert (box_a.editors["exposure"].minimum(), box_a.editors["exposure"].maximum()) == (
        -13.0,
        -7.0,
    )
    assert "camera maximum" in box_a.min_exposure_label.text()


def test_f3_out_of_range_readback_stays_clean_and_shows_reported_value(
    parent: QWidget, proxy: FakeProxy
) -> None:
    """F3a: clamping a short camera readback keeps exposure clean and shows the reported value."""
    proxy.cameras["a"] = dict(CAMERA_A) | {"exposure": -8.0}
    window = open_window(parent, proxy)
    fill(window, proxy)
    box_a = window.cameras_tab.boxes["a"]

    assert box_a.editors["exposure"].minimum() == -6.0
    assert box_a.editors["exposure"].value() == -6.0
    assert box_a.changes() == {}
    assert not box_a.labels["exposure"].font().bold()
    assert "#b06000" in box_a.min_exposure_label.styleSheet()
    assert "-8" in box_a.min_exposure_label.text()
    assert "below minimum -6" in box_a.min_exposure_label.text()
    assert "12 462 us" in box_a.min_exposure_label.text()

    box_a.apply()
    assert sent(proxy, "SetCameraControls") == []

    # Editing gain only sends gain, not exposure.
    box_a.editors["gain"].setValue(20.0)
    assert box_a.changes() == {"gain": 20.0}
    box_a.apply()
    assert sent(proxy, "SetCameraControls") == [
        commands.SetCameraControls(camera="a", controls={"gain": 20.0})
    ]


def test_f3_transient_limit_increase_and_user_edit_behavior(
    parent: QWidget, proxy: FakeProxy
) -> None:
    """F3b: relaxing the controller minimum restores unedited spinbox; user edits stay dirty."""
    proxy.cameras["a"] = dict(CAMERA_A) | {"exposure": -6.0}
    window = open_window(parent, proxy)
    fill(window, proxy)
    box_a = window.cameras_tab.boxes["a"]
    assert box_a.editors["exposure"].value() == -6.0 and box_a.changes() == {}

    # Limit rises -6 -> -5: spin clamps cleanly and notes camera readback -6.
    higher = default_settings() | {"flash_count": 12}
    proxy.events.controller_settings.emit(make_settings(higher, ranges()))
    assert box_a.editors["exposure"].minimum() == -5.0
    assert box_a.editors["exposure"].value() == -5.0
    assert box_a.changes() == {}
    assert (
        "below minimum -5" in box_a.min_exposure_label.text()
        and "-6" in box_a.min_exposure_label.text()
    )

    # Limit relaxes -5 -> -6: spin and baseline return to -6 with no spurious changes.
    fill(window, proxy)
    assert box_a.editors["exposure"].minimum() == -6.0
    assert box_a.editors["exposure"].value() == -6.0
    assert box_a.changes() == {}
    assert box_a.min_exposure_label.styleSheet() == ""

    # User edits exposure -> stays marked changed when limit rises, or clears if clamped back.
    shorter = default_settings() | {"flash_count": 3, "flash_period_us": 1500}
    proxy.events.controller_settings.emit(make_settings(shorter, ranges()))
    box_a.editors["exposure"].setValue(-4.0)
    assert box_a.changes() == {"exposure": -4.0}
    proxy.events.controller_settings.emit(make_settings(higher, ranges()))
    assert box_a.editors["exposure"].value() == -4.0 and box_a.changes() == {"exposure": -4.0}

    proxy.events.controller_settings.emit(make_settings(shorter, ranges()))
    box_a.editors["exposure"].setValue(-7.0)
    assert box_a.editors["exposure"].value() == -7.0 and box_a.changes() == {"exposure": -7.0}
    fill(window, proxy)  # -7 clamped back to baseline -6 -> no change
    assert box_a.editors["exposure"].value() == -6.0 and box_a.changes() == {}


def test_f4_connected_camera_missing_exposure_unit_is_not_clamped(
    parent: QWidget, proxy: FakeProxy
) -> None:
    """F4: connected camera with missing exposure_unit skips spinbox clamping and warns."""
    proxy.cameras["a"] = {
        "exposure": -8.0,
        "gain": 10.0,
        "ranges": {"exposure": [-13, -1], "gain": [0, 100]},
    }
    proxy.cameras["b"] = {}  # disconnected: still enforces minimum
    window = open_window(parent, proxy)
    fill(window, proxy)
    box_a = window.cameras_tab.boxes["a"]
    box_b = window.cameras_tab.boxes["b"]

    assert box_a.editors["exposure"].minimum() == -13.0
    assert box_a.editors["exposure"].value() == -8.0
    assert box_a.changes() == {}
    assert "missing" in box_a.min_exposure_label.text()
    assert "not log2 s" in box_a.min_exposure_label.text()
    assert "#b06000" in box_a.min_exposure_label.styleSheet()
    assert box_b.editors["exposure"].minimum() == -6.0
