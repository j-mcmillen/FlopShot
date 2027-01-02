"""A session of 50 shots with the switch "Ask for the reference data after each shot" (issue
#691): the real main window and ``CaptureApp``, the simulated controller with its ball gate, and
the test cameras with the tee scene. The values are made for the test.

The user types after each shot in one of five ways. The next ball then closes the panel. At the
end, the test compares each ``reference.json`` with the values of its shot."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from tee_fake import FakeTeeWatcher
from test_ui_end_to_end import EndToEnd
from ui_rig import process_events

from flopshot.core import commands as cmd
from flopshot.runner.simulate import TEE_BALL, SimSetup
from flopshot.storage.reader import read_session
from flopshot.storage.reference import DEFAULT_FIELDS, NO_READING, VALUES, read_reference
from flopshot.teewatch.types import TeeWatchConfig, TeeZone

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
SHOTS = 50
#: A shorter time than the setting of the app (1 s): a shorter test.
STILL_S = 0.5
ENTER, NEXT_BALL, BAD_TEXT, NOTHING, NO_READ = range(5)


@pytest.fixture
def session(tmp_path: Path, tee_sim_setup: SimSetup) -> Iterator[EndToEnd]:
    rig = EndToEnd(tmp_path, tee_sim_setup, tee_factory=FakeTeeWatcher)
    try:
        yield rig
    finally:
        rig.close()


def texts_of(n: int) -> dict[str, str]:
    """The values of shot ``n``: each shot has other ones."""
    side = "L" if n % 2 else "R"
    return dict(
        zip(
            DEFAULT_FIELDS,
            (str(100 + n), f"{10 + n / 10:.1f}", f"{n / 10:.1f}{side}", str(70 + n))
            + (str(3000 + n), f"{n / 5:.1f} {side}", str(150 + n)),
            strict=True,
        )
    )


def numbers(texts: dict[str, str]) -> dict[str, tuple[float, str | None]]:
    out = {}
    for key, text in texts.items():
        side = text[-1] if text[-1] in "LR" else None
        out[key] = (float(text.rstrip("LR ")), side)
    return out


def type_entry(texts: dict[str, str]) -> None:
    """The user types each field, with Tab between the fields."""
    for index, text in enumerate(texts.values()):
        if index:
            push(K.Key_Tab)
        QTest.keyClicks(focus(), text)
    process_events()


def focus() -> Any:
    from PySide6.QtWidgets import QApplication

    widget = QApplication.focusWidget()
    assert widget is not None
    return widget


def push(key: Qt.Key, modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier) -> None:
    QTest.keyClick(focus(), key, modifiers)
    process_events()


def test_a_session_of_50_shots_with_the_reference_data(session: EndToEnd) -> None:
    rig, window = session, session.window
    scenes = rig.sim.scenes
    assert scenes is not None
    rig.start_from_the_dialog("net")
    # The switch on the page Settings, in the running session.
    window.settings_page.reference.form.auto_open_box.setChecked(True)
    window.settings_page.apply()
    rig.wait(lambda: window.reference_settings.auto_open, what="the switch is on")
    assert window.prefs.reference.auto_open  # also for the next session
    zones: Any = {c: TeeZone(x, y, 60.0) for c, (x, y) in TEE_BALL.items()}
    rig.proxy.command(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones, still_s=STILL_S)))
    rig.wait(lambda: bool(rig.proxy.tee_event and rig.proxy.tee_event.enabled), what="tee on")
    window.show_page(window.page.PLAY)
    window.centralWidget().setFocus()
    rig.arm_with_r()

    sent: list[Any] = []  # the commands of the window
    send = rig.proxy.command

    def command(c: Any) -> bool:
        sent.append(c)
        return send(c)

    rig.proxy.command = command  # type: ignore[method-assign]
    told: list[str] = []  # each message of the window
    add = window.messages.add

    def message(level: str, source: str, text: str) -> None:
        told.append(text)
        add(level, source, text)

    window.messages.add = message  # type: ignore[method-assign]
    panel = window.reference_panel
    expected: dict[int, Any] = {}
    refused: dict[int, str] = {}
    user_activities = 0
    rig.wait(lambda: window._gate_open, what="the first ball")
    for n in range(1, SHOTS + 1):
        assert panel.isHidden(), n
        rig.wait(lambda: rig.ctl.inject_shot("radar"), what="the simulator took the trigger")
        rig.settle(0.06)  # the pictures of the shot
        for scene in scenes.values():
            scene.remove()
        rig.wait(lambda n=n: panel.active and panel.number == n, what=f"the panel asks for {n}")
        assert focus() is panel.fields.edits[DEFAULT_FIELDS[0]]
        rig.wait(lambda: not window._gate_open, what="the gate closed at the shot")
        # The keys rest until 1 s after the close at the last ball.
        rig.wait(lambda: time.monotonic() > window._keys_rest_until, what="the keys operate")
        sent.clear()
        way, texts = n % 5, texts_of(n)
        if way in (ENTER, NEXT_BALL):
            type_entry(texts)
            expected[n] = numbers(texts)
        elif way == BAD_TEXT:
            refused[n] = f"1{n}x"
            type_entry(texts | {"launch_angle": refused[n]})
            expected[n] = numbers({k: t for k, t in texts.items() if k != "launch_angle"})
        elif way == NO_READ:
            push(K.Key_D, Qt.KeyboardModifier.ControlModifier)
            expected[n] = NO_READING
        if way == ENTER:
            push(K.Key_Return)
            assert not panel.active
        by_user = [type(c).__name__ for c in sent]
        sent.clear()
        for camera, scene in scenes.items():
            scene.place(*TEE_BALL[camera])
        rig.wait(lambda: window._gate_open, what=f"the ball after shot {n}")
        assert panel.isHidden() and window.focusWidget() is window.centralWidget()
        # The close at the ball sends the values only: no user activity and no arm command.
        by_ball = [type(c).__name__ for c in sent]
        if way in (ENTER, NO_READ):
            assert (by_user, by_ball) == (["UserActivity", "EnterReference"], []), n
            user_activities += 1
        else:
            saves = way in (NEXT_BALL, BAD_TEXT)
            assert (by_user, by_ball) == ([], ["EnterReference"] * saves), n

    lost = [text for text in told if "Not saved" in text]
    assert len(lost) == len(refused) == SHOTS // 5
    for n, text in refused.items():
        assert any(f"#{n:04d}" in line and repr(text) in line for line in lost), (n, lost)
    # One arm of the user. Each other arm command is an extension of it: of the core after a real
    # shot, or for a key of the user. The saves at the next ball give none.
    assert rig.ctl.armed
    ready = [line for line in rig.arm_lines() if line != "ball present"]
    assert ready[0] == "ready 300" and len(ready) <= 1 + SHOTS + user_activities
    folder = rig.folder
    assert folder is not None
    rig.close()
    records = [r for r in read_session(folder).records if r.kind == "shot"]
    assert [r.number for r in records] == list(range(1, SHOTS + 1))
    for record in records:
        state = read_reference(record.path).reference.state
        want = expected.get(record.number)
        if want is None:
            assert not (record.path / "reference.json").exists(), record.number
        elif want == NO_READING:
            assert state.reading == NO_READING
        else:
            assert state.reading == VALUES
            assert {k: (v.value, v.side) for k, v in state.values.items()} == want
