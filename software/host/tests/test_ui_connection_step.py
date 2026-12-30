"""The step "Connection" as a page of the main window (issue #613): the cards of the devices, the
button "Connect again", and the ways to the page and back."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_ui_end_to_end import EndToEnd
from test_ui_setup_steps import CAMERAS, LINK
from test_ui_top_bar import armed
from ui_rig import UiRig, process_events

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.core import NO_ANSWER_TEXT
from flopshot.runner.simulate import SimSetup
from flopshot.ui import connection_step as cp
from flopshot.ui.connection_step import ConnectionInputs, device_views
from flopshot.ui.hit_state import KEEP_AWAY_TEXT
from flopshot.ui.keys import Action
from flopshot.ui.page_frame import Page
from flopshot.ui.settings_catalog import SectionKey
from flopshot.ui.setup_steps import OTHER_DEVICE_TEXT, StepKey, StepState

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
LINK_LOST = out.LinkStatus(1, False, False, "The controller is disconnected.", None, "COM3")
CTRL = Qt.KeyboardModifier.ControlModifier


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def shown(rig: UiRig) -> cp.ConnectionStepPage:
    if not rig.proxy.running:
        rig.start()
        rig.emit(LINK, *CAMERAS.values())
    rig.window.show_step(StepKey.CONNECTION)
    process_events()
    page = rig.window.connection_page
    assert page.isVisible() and rig.window.page is Page.SETUP
    return page


def lost_camera(camera: str = "a") -> out.CameraStatus:
    text = f"Camera {camera}: the camera gave no frame"
    return out.CameraStatus(1, camera, False, None, text)  # type: ignore[arg-type]


def running(**values: Any) -> ConnectionInputs:
    base = ConnectionInputs("running", LINK, CAMERAS)
    return replace(base, **values)


# ---------------------------------------------------------------- the texts (no window)


def test_connected_devices_show_their_values_and_no_button() -> None:
    views = device_views(running())
    assert {v.word for v in views.values()} == {"connected"}
    assert {v.state for v in views.values()} == {StepState.DONE}
    assert not any(v.connect or v.cause for v in views.values())
    facts = dict(views["controller"].facts)
    assert facts["Port"] == LINK.port and facts["Firmware"] == LINK.hello["fw"]  # type: ignore[index]
    assert dict(views["a"].facts)["Mode"] == f"{CAMERAS['a'].mode} mode"
    assert facts["Last error"] == cp.NO_ERROR_TEXT


@pytest.mark.parametrize(
    ("inputs", "word", "part", "connect"),
    [
        (ConnectionInputs(), "no session", "Start a session", False),
        (ConnectionInputs("starting"), "wait", "starts", False),
        (ConnectionInputs("ending"), "wait", "ends", False),
        (running(link_status=None), "connects", "connects", False),
        (running(link_status=replace(LINK, ready=False)), "connects", "Wait", False),
        (running(link_status=LINK_LOST), "not connected", "USB cable", True),
        (
            running(link_status=replace(LINK_LOST, no_answer=True, text=NO_ANSWER_TEXT)),
            "no answer",
            "tries to connect again",
            True,
        ),
        (
            running(link_status=replace(LINK_LOST, text="The protocol version 99 is refused")),
            "not connected",
            "99 is refused. Then push Connect again",
            True,
        ),
        (running(link_status=replace(LINK_LOST, released=True)), "released", "firmware", False),
        (running(link_status=replace(LINK, failed=("radar",))), "start failure", "radar", False),
    ],
)
def test_each_state_of_the_controller_has_its_cause(
    inputs: ConnectionInputs, word: str, part: str, connect: bool
) -> None:
    view = device_views(inputs)["controller"]
    assert word in view.word and part in view.cause and view.connect is connect


def test_a_lost_camera_and_a_camera_without_a_state() -> None:
    views = device_views(running(cameras={"a": lost_camera(), "b": None}))
    assert views["a"].connect and "gave no frame" in views["a"].cause
    assert "USB cable" in views["a"].cause and KEEP_AWAY_TEXT not in views["a"].cause
    assert not views["b"].connect and views["b"].word == "wait"
    # Nobody goes to the unit while the strobe can be armed.
    views = device_views(
        running(cameras={"a": lost_camera(), "b": None}, link_status=LINK_LOST, can_be_armed=True)
    )
    assert all(views[t].cause.startswith(KEEP_AWAY_TEXT) for t in ("controller", "a"))
    # The link operates, thus the user can end the arm: this comes before the USB cable.
    views = device_views(running(cameras={"a": lost_camera(), "b": None}, can_be_armed=True))
    first = "Push Stop (Esc) first: the strobe can be armed."
    assert views["a"].cause.startswith(first) and "USB cable" in views["a"].cause


# ---------------------------------------------------------------- the page


def test_the_row_opens_the_page_and_the_ways_back_send_nothing(rig: UiRig) -> None:
    window = rig.window
    rig.start()
    rig.emit(LINK, *CAMERAS.values(), armed(rig.proxy.now_ns()))
    window.show_page(Page.SETUP)
    rig.clear_sent()
    row = window.setup_page.rows[StepKey.CONNECTION]
    assert row.button.text() == "Details..." and not row.details_button.isVisible()
    row.button.click()
    process_events()
    page = window.connection_page
    assert page.isVisible() and not window.setup_page.isVisible()
    assert page.title_label.text() == "Connection" and page.number_label.text() == "Step 1 of 8"
    page.back_button.click()
    assert window.step_page is None and window.setup_page.isVisible()
    for key, target in ((K.Key_1, Page.PLAY), (K.Key_2, Page.SETUP), (K.Key_3, Page.SETTINGS)):
        window.show_step(StepKey.CONNECTION)
        QTest.keyClick(window.centralWidget(), key, CTRL)
        process_events()
        assert window.page is target and window.step_page is None
        rig.fake_app.commands[:] = [
            c for c in rig.fake_app.commands if not isinstance(c, cmd.ReadSettings)
        ]
    window.show_step(StepKey.CONNECTION)
    window.tab_bar.tabs[Page.SETUP].click()
    assert window.step_page is None and window.page is Page.SETUP
    assert rig.sent() == []


@pytest.mark.parametrize("target", ["controller", "a", "b"])
def test_connect_again_sends_what_the_row_sends(rig: UiRig, target: str) -> None:
    page = shown(rig)
    card = page.cards[target]
    assert not card.connect_button.isVisible()
    rig.emit(LINK_LOST if target == "controller" else lost_camera(target))
    assert card.connect_button.isVisible() and card.connect_button.text() == "Connect again"
    others = [c for t, c in page.cards.items() if t != target]
    assert not any(c.connect_button.isVisible() for c in others)
    rig.clear_sent()
    card.connect_button.click()
    from_page = list(rig.fake_app.commands)
    assert from_page == [cmd.UserActivity(), cmd.Reconnect(target)]  # type: ignore[arg-type]
    rig.clear_sent()
    rig.window.show_page(Page.SETUP)
    row = rig.window.setup_page.rows[StepKey.CONNECTION]
    assert row.button.text() == "Connect again"
    row.button.click()
    assert list(rig.fake_app.commands) == from_page
    # The page of the step stays reachable while the row connects again.
    rig.clear_sent()
    assert row.details_button.isVisible()
    row.details_button.click()
    assert rig.window.step_page is StepKey.CONNECTION and rig.sent() == []


def test_the_last_error_stays_after_the_device_is_back(rig: UiRig) -> None:
    page = shown(rig)
    rig.emit(lost_camera("b"), CAMERAS["b"])
    label = page.cards["b"].fact_labels["Last error"]
    assert "gave no frame" in label.text() and page.cards["b"].word_label.text() == "connected"
    # A close that the user or the firmware update asked for is no error.
    rig.emit(replace(LINK_LOST, asked=True), replace(LINK_LOST, released=True), LINK)
    assert page.cards["controller"].fact_labels["Last error"].text() == cp.NO_ERROR_TEXT
    # The next session starts without the errors of this one.
    rig.window.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert page.start_button.isVisible() and page.cards["b"].word_label.text() == "no session"
    rig.start("next")
    assert page.errors == {}


def test_what_the_other_ways_offer_stays_reachable(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    monkeypatch.setattr(rig.window, "start_session_dialog", lambda: calls.append(1))
    rig.window.show_step(StepKey.CONNECTION)
    page = rig.window.connection_page
    assert OTHER_DEVICE_TEXT in page.intro_label.text()
    page.start_button.click()
    assert calls == [1]
    page = shown(rig)
    assert not page.start_button.isVisible()
    page.settings_button.click()
    assert rig.window.page is Page.SETTINGS
    assert rig.window.settings_page.section is SectionKey.TRIGGER


def test_r_and_esc_operate_and_no_button_takes_the_focus(rig: UiRig) -> None:
    page = shown(rig)
    rig.emit(lost_camera())
    rig.clear_sent()
    for button in (page.back_button, page.cards["a"].connect_button, page.settings_button):
        assert button.focusPolicy() is Qt.FocusPolicy.NoFocus
    QTest.keyClick(rig.window.centralWidget(), K.Key_R)
    QTest.keyClick(rig.window.centralWidget(), K.Key_Escape)
    assert rig.sent() == ["UserActivity", "Ready", "Stop"]
    assert rig.window.buttons[Action.READY].isVisible() or rig.window.top_bar.isVisible()
    assert rig.window.step_page is StepKey.CONNECTION


# ---------------------------------------------------------------- the real core


def test_the_real_devices_and_a_real_reconnect(tmp_path: Path, arm_sim_setup: SimSetup) -> None:
    rig = EndToEnd(tmp_path, arm_sim_setup)
    try:
        rig.start_from_the_dialog()
        rig.arm_with_r()
        before = rig.sent()
        rig.window.show_step(StepKey.CONNECTION)
        rig.settle(0.3)
        page = rig.window.connection_page
        facts = {k: v.text() for k, v in page.cards["controller"].fact_labels.items()}
        assert facts["Firmware"] == rig.proxy.link_status.hello["fw"]
        assert facts["Protocol version"] == str(rig.proxy.link_status.hello["proto"])
        assert "127.0.0.1" in facts["Port"]
        assert page.cards["a"].fact_labels["Name"].text() != cp.NOT_KNOWN
        # To show the page while armed: nothing on the link, and the strobe stays armed.
        rig.window.show_page(Page.PLAY)
        rig.settle(0.2)
        assert [line for line in rig.sent() if line not in before] == [] and rig.ctl.armed
    finally:
        rig.close()
