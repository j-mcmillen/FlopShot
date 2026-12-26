"""The question before the shots of a played session go to OpenGolfSim (issue #425, part 5;
ui/opengolfsim_played.py).

Qt runs offscreen with the fake app (``ui_rig.UiRig``) and a store in a temporary folder. The
test emits ``OpenGolfSimStatus`` with ``played_held`` as the core does. The question is a
function of the test: no window opens, except in the test of the window itself.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox
from ui_rig import UiRig, process_events

from flopshot.core import commands as cmd
from flopshot.core.outputs import OpenGolfSimStatus
from flopshot.ui import opengolfsim_played as played
from flopshot.ui import opengolfsim_settings as ogs
from flopshot.ui.app import AppOptions, ask_before_played_shots, start_opengolfsim

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


def status(*, held: bool = True, enabled: bool = True) -> OpenGolfSimStatus:
    state = "connected" if enabled else "disabled"
    return OpenGolfSimStatus(1, enabled, enabled, "127.0.0.1", 4000, state, "", played_held=held)


class Asked:
    """The question of the test: it keeps the texts and gives ``answer``."""

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.answer = False
        self.during: Callable[[], None] | None = None

    def __call__(self, text: str) -> bool:
        self.texts.append(text)
        if self.during is not None:
            self.during()
        return self.answer


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


@pytest.fixture
def asked(rig: UiRig) -> Asked:
    out = Asked()
    ask_before_played_shots(rig.window, out)
    return out


def configs(rig: UiRig) -> list[Any]:
    return [c.config for c in rig.fake_app.commands if isinstance(c, cmd.SetOpenGolfSim)]


def turn_on(rig: UiRig) -> None:
    assert rig.window.opengolfsim.turn_on(ogs.OgsSettings(port=4000))


def shown(rig: UiRig, text: str) -> int:
    return sum(text in entry for entry in rig.window.messages.entries())


def end_session(rig: UiRig) -> None:
    rig.proxy.end_session()
    assert rig.proxy.wait_worker(5.0)
    rig.drain()


def test_no_sends_nothing_and_tells_how_to_permit_it(rig: UiRig, asked: Asked) -> None:
    rig.start(mode="opengolfsim")
    turn_on(rig)
    rig.emit(status(held=False))
    assert asked.texts == []  # a real session: no question
    rig.clear_sent()
    rig.emit(status(), status())
    rig.emit(status())
    assert asked.texts == [played.QUESTION_TEXT]  # one time
    assert configs(rig) == []
    assert shown(rig, played.NO_TEXT) == 1
    control = rig.window.opengolfsim
    assert not control.send_played
    # A change of a switch does not give the permission, and it does not ask again.
    control.set_options(ogs.OgsSettings(allow_estimated=False))
    rig.emit(status())
    assert [c.send_played for c in configs(rig)] == [False]
    assert len(asked.texts) == 1


def test_yes_sends_the_config_of_now_with_the_permission(rig: UiRig, asked: Asked) -> None:
    asked.answer = True
    rig.start(mode="opengolfsim")
    turn_on(rig)
    assert [c.send_played for c in configs(rig)] == [False]
    rig.window.opengolfsim.set_options(ogs.OgsSettings(allow_estimated=False))
    rig.clear_sent()
    rig.emit(status())
    (config,) = configs(rig)
    assert config.enabled and config.send_played
    assert config.port == 4000 and config.allow_estimated is False
    assert shown(rig, played.YES_TEXT) == 1
    # An older status can still be in the queue: no second question.
    rig.emit(status(), status(held=False))
    assert len(asked.texts) == 1
    # The permission stays when a switch changes in the same session.
    rig.window.opengolfsim.set_options(ogs.OgsSettings(allow_estimated=True))
    assert configs(rig)[-1].send_played and configs(rig)[-1].allow_estimated


def test_the_permission_goes_at_disconnect_and_the_next_connect_asks_again(
    rig: UiRig, asked: Asked
) -> None:
    asked.answer = True
    rig.start(mode="opengolfsim")
    turn_on(rig)
    rig.emit(status())
    rig.clear_sent()
    rig.window.opengolfsim.turn_off()
    rig.emit(status(), status(enabled=False))  # an old status, then the status of "off"
    assert len(asked.texts) == 1
    turn_on(rig)
    assert [(c.enabled, c.send_played) for c in configs(rig)] == [(False, False), (True, False)]
    asked.answer = False
    rig.emit(status())
    assert len(asked.texts) == 2
    assert not configs(rig)[-1].send_played


def test_the_permission_is_for_one_session(rig: UiRig, asked: Asked) -> None:
    asked.answer = True
    rig.start("first", mode="opengolfsim")
    turn_on(rig)
    rig.emit(status())
    assert rig.window.opengolfsim.send_played
    end_session(rig)
    assert not rig.window.opengolfsim.send_played
    # The output comes on again by itself, without the permission.
    rig.start("second", mode="opengolfsim")
    assert [(c.enabled, c.send_played) for c in configs(rig)] == [(True, False)]
    rig.emit(status())
    assert len(asked.texts) == 2
    assert configs(rig)[-1].send_played


def test_the_option_opengolfsim_asks_too(rig: UiRig, asked: Asked) -> None:
    start_opengolfsim(rig.window, AppOptions(sim=True, opengolfsim=True, opengolfsim_port=4000))
    rig.start(mode="opengolfsim")
    assert [(c.enabled, c.send_played) for c in configs(rig)] == [(True, False)]
    rig.emit(status())
    assert asked.texts == [played.QUESTION_TEXT]


@pytest.mark.parametrize("change", ["disconnect", "end"])
def test_a_yes_after_a_change_has_no_effect(rig: UiRig, asked: Asked, change: str) -> None:
    """The window of the question has its own event loop: the session can end behind it."""
    asked.answer = True
    rig.start(mode="opengolfsim")
    turn_on(rig)
    rig.clear_sent()
    app = rig.fake_app
    control = rig.window.opengolfsim
    asked.during = control.turn_off if change == "disconnect" else lambda: end_session(rig)
    rig.emit(status())
    sent = [c.config for c in app.commands if isinstance(c, cmd.SetOpenGolfSim)]
    assert not any(c.send_played for c in sent)
    assert not control.send_played
    assert shown(rig, played.TOO_LATE_TEXT) == 1 and shown(rig, played.YES_TEXT) == 0


def test_the_permission_is_never_stored(tmp_path: Path) -> None:
    with UiRig(tmp_path) as rig:
        asked = Asked()
        asked.answer = True
        ask_before_played_shots(rig.window, asked)
        rig.start(mode="opengolfsim")
        turn_on(rig)
        rig.emit(status())
        control = rig.window.opengolfsim
        control.set_options(ogs.OgsSettings(allow_estimated=False))  # writes the store
        assert control.config().send_played
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    assert "allow_estimated" in str(store.value(ogs.STORE_KEY))
    assert "played" not in "".join(f"{k}{store.value(k)}" for k in store.allKeys())
    with UiRig(tmp_path) as rig:  # the next start of the app
        assert not rig.window.opengolfsim.config().send_played


def test_the_question_is_not_in_the_slot_of_the_status(rig: UiRig, asked: Asked) -> None:
    """The main window gets the events of the core while the question waits."""
    rig.start(mode="opengolfsim")
    turn_on(rig)
    rig.fake_app.emit(status())
    rig.proxy.drain()
    assert asked.texts == []
    process_events()
    assert len(asked.texts) == 1


def test_the_window_of_the_question_has_the_default_no(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Any, ...]] = []
    buttons = QMessageBox.StandardButton

    def question(*args: Any) -> Any:
        calls.append(args)
        return buttons.Yes if len(calls) == 1 else buttons.No

    monkeypatch.setattr(QMessageBox, "question", question)
    assert played.ask_box(None, "text") is True
    assert played.ask_box(None, "text") is False
    assert calls[0][-1] == buttons.No
