"""Settings window (ui/settings_window.py, issue #35). Qt runs offscreen.

The commands and outputs of milestone 4 come from the m4-core branch. Until it is merged,
the fixture ``contract`` puts stand-ins with the contract names and fields into
flopshot.core.commands and flopshot.core.outputs.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import dataclasses
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import shiboken6
from PySide6.QtCore import QObject, Qt, Signal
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

from flopshot.core import commands, outputs
from flopshot.core.outputs import CameraStatus, Message, SessionEnded
from flopshot.sim.settings import default_settings, ranges
from flopshot.ui import settings_window as sw

# ----- contract stand-ins ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReadSettings:
    pass


@dataclass(frozen=True, slots=True)
class ChangeSetting:
    name: str
    value: int | float | str


@dataclass(frozen=True, slots=True)
class SetCameraControls:
    camera: str
    controls: dict[str, float]


@dataclass(frozen=True, slots=True)
class SetArmTime:
    seconds: int


@dataclass(frozen=True, slots=True)
class BenchArm:
    seconds: int
    confirmed: bool


@dataclass(frozen=True, slots=True)
class Stop:
    pass


@dataclass(frozen=True, slots=True)
class ControllerSettings:
    t_ns: int
    values: dict[str, object]
    ranges: dict[str, Any]
    text: str


@dataclass(frozen=True, slots=True)
class ArmState:
    t_ns: int
    armed: bool
    text: str
    state: str = "idle"
    arm_end_ns: int | None = None
    auto_end_ns: int | None = None
    can_arm: bool = True
    reason: str = ""


STAND_INS_COMMANDS = (ReadSettings, ChangeSetting, SetCameraControls, SetArmTime, BenchArm, Stop)


@pytest.fixture(autouse=True)
def contract(monkeypatch: pytest.MonkeyPatch) -> None:
    for stand_in in STAND_INS_COMMANDS:
        if not hasattr(commands, stand_in.__name__):
            monkeypatch.setattr(commands, stand_in.__name__, stand_in, raising=False)
    if not hasattr(outputs, "ControllerSettings"):
        monkeypatch.setattr(outputs, "ControllerSettings", ControllerSettings, raising=False)
    monkeypatch.setattr(sw, "_last_arm_time_s", sw.ARM_TIME_DEFAULT_S)


def make_settings(values: dict[str, object], rngs: dict[str, Any], text: str = "") -> Any:
    return outputs.ControllerSettings(t_ns=1, values=values, ranges=rngs, text=text)


def make_arm_state(**kwargs: Any) -> Any:
    """The real ArmState if it has the milestone 4 fields, else the stand-in."""
    names = {f.name for f in dataclasses.fields(outputs.ArmState)}
    kind = outputs.ArmState if "can_arm" in names else ArmState
    base: dict[str, Any] = {"t_ns": 1, "armed": False, "text": ""}
    return kind(**(base | kwargs))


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

    def command(self, command: Any) -> None:
        self.commands.append(command)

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
    assert (count.minimum(), count.maximum(), count.value()) == (1, 16, 3)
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
    window = open_window(parent, proxy)
    box = window.cameras_tab.boxes["a"]
    box.editors["exposure"].setValue(-6.0)
    proxy.cameras["a"]["exposure"] = -7.0
    proxy.events.camera_status.emit(CameraStatus(3, "a", True, "stream", "Camera A: controls set."))
    assert box.editors["exposure"].value() == -7.0
    assert box.changes() == {}
    assert box.status.text() == "Camera A: controls set."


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


def answer(monkeypatch: pytest.MonkeyPatch, button: QMessageBox.StandardButton) -> list[str]:
    texts: list[str] = []

    def fake_warning(*args: Any, **kwargs: Any) -> QMessageBox.StandardButton:
        texts.append(args[2])
        return button

    monkeypatch.setattr(QMessageBox, "warning", fake_warning)
    return texts


def test_bench_arm_sends_nothing_without_yes(
    parent: QWidget, proxy: FakeProxy, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = open_window(parent, proxy)
    for button in (QMessageBox.StandardButton.No, QMessageBox.StandardButton.Cancel):
        texts = answer(monkeypatch, button)
        window.strobe_tab.bench_button.click()
        assert len(texts) == 1 and sw.WARNING_TEXT in texts[0]
    assert sent(proxy, "BenchArm") == []
    assert "Nothing is sent" in window.message_label.text()


def test_bench_arm_with_yes_sends_confirmed_bench_arm(
    parent: QWidget, proxy: FakeProxy, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = open_window(parent, proxy)
    window.strobe_tab.seconds.setValue(45)
    texts = answer(monkeypatch, QMessageBox.StandardButton.Yes)
    window.strobe_tab.bench_button.click()
    assert "45 s" in texts[0]
    assert sent(proxy, "BenchArm") == [commands.BenchArm(seconds=45, confirmed=True)]


def test_bench_seconds_limits(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    spin = window.strobe_tab.seconds
    assert (spin.minimum(), spin.maximum(), spin.value()) == (1, 600, 30)
    # A range from the controller narrows the field, but never above 600 s.
    proxy.events.controller_settings.emit(make_settings(default_settings(), {"bench_s": [1, 60]}))
    assert (spin.minimum(), spin.maximum()) == (1, 60)
    assert sw.bench_limits({"bench_s": [0, 5000]}) == (1, 600)
    assert sw.bench_limits({"arm_s": [10, 120]}) == (10, 120)
    assert sw.bench_limits({}) == (1, 600)


def test_bench_arm_has_no_keyboard_path(
    parent: QWidget, proxy: FakeProxy, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    window = open_window(parent, proxy)
    texts = answer(monkeypatch, QMessageBox.StandardButton.Yes)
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


def test_warning_text_is_in_the_window(parent: QWidget, proxy: FakeProxy) -> None:
    window = open_window(parent, proxy)
    labels = [w.text() for w in window.findChildren(type(window.message_label))]
    assert sw.WARNING_TEXT in labels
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


def test_no_arm_command_text_in_the_ui_windows() -> None:
    """The source scan of milestone 3 (test_core_safety) also holds for these modules."""
    from test_core_safety import _string_constants, is_arm_command

    ui = Path(sw.__file__).parent
    files = [ui / "settings_window.py", ui / "preview_window.py", ui / "focus.py"]
    found = [
        f"{p.name}:{line}: {text!r}"
        for p in files
        for line, text in _string_constants(p)
        if is_arm_command(text)
    ]
    assert found == []
