"""The switch, the distance and the number of the shots on the page Settings (issue #546)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from test_ui_kept_settings import new_store
from test_ui_settings import make_settings
from test_ui_tee_windows import open_settings
from ui_rig import UiRig

from flopshot.core import commands as cmd
from flopshot.core.offset_learning import NOT_CURVE_TEXT, OLD_FIRMWARE_TEXT
from flopshot.core.outputs import ImpactOffsetStatus
from flopshot.sim.settings import default_settings, ranges
from flopshot.ui.preferences import load_learn_offset
from flopshot.ui.settings_catalog import SectionKey
from flopshot.ui.settings_sections import OFFSET_NO_SESSION_TEXT, offset_text

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def status(**fields: Any) -> ImpactOffsetStatus:
    values: dict[str, Any] = {
        "enabled": True,
        "in_use": True,
        "present_mm": 50,
        "learned_mm": 65,
        "shots": 3,
        "start_mm": 50,
        "waiting_mm": 65,
        "text": "A new value waits: 65 mm, used from the next arm.",
    }
    return ImpactOffsetStatus(1, **{**values, **fields})


def test_the_text_tells_the_distance_the_shots_and_the_reason() -> None:
    assert offset_text(None) == OFFSET_NO_SESSION_TEXT
    assert offset_text(status()) == (
        "Learned distance: 65 mm (3 good shots, start 50 mm). "
        "A new value waits: 65 mm, used from the next arm."
    )
    assert offset_text(status(learned_mm=None, shots=1, text="T")) == (
        "Learned distance: none yet (1 good shot). T"
    )
    for text in (OLD_FIRMWARE_TEXT, NOT_CURVE_TEXT):
        assert offset_text(status(in_use=False, text=text)) == text


def test_the_page_shows_the_state_below_the_distance(rig: UiRig) -> None:
    rig.start()
    page = open_settings(rig)
    rows = page.views[SectionKey.FLASHES].more.rows
    rig.proxy.events.controller_settings.emit(make_settings(default_settings(10), ranges(10)))
    at = rows.indexOf(page.controller.rows["impact_offset_mm"])
    assert rows.indexOf(page.offset_box) == at + 1
    rig.proxy.events.impact_offset.emit(status())
    assert "65 mm (3 good shots" in page.offset_box.state_label.text()
    # An old controller has no distance: the box is the last one and tells why.
    rig.proxy.events.controller_settings.emit(make_settings(default_settings(9), ranges(9)))
    rig.proxy.events.impact_offset.emit(status(in_use=False, text=OLD_FIRMWARE_TEXT))
    assert rows.indexOf(page.offset_box) == rows.count() - 1
    assert page.offset_box.state_label.text() == OLD_FIRMWARE_TEXT
    page.on_session_ended()
    assert page.offset_box.state_label.text() == OFFSET_NO_SESSION_TEXT


def test_the_switch_is_a_change_until_apply_and_stays_for_the_next_session(rig: UiRig) -> None:
    rig.start()
    page = open_settings(rig)
    box = page.offset_box
    rig.proxy.events.impact_offset.emit(status())
    assert box.switch.isChecked() and not box.changes()
    box.switch.setChecked(False)
    assert [(c.old, c.new) for c in page.changes()] == [("On", "Off")]
    rig.proxy.events.impact_offset.emit(status(shots=4))  # a shot does not delete the edit
    assert not box.switch.isChecked() and box.changes()
    page.discard()
    assert box.switch.isChecked() and not box.changes()
    box.switch.setChecked(False)
    assert load_learn_offset(rig.store) is True
    page.apply()
    assert rig.fake_app.commands[-1] == cmd.SetOffsetLearning(False)
    assert load_learn_offset(rig.store) is False and not page.changes()
    rig.proxy.events.impact_offset.emit(status(enabled=False))
    assert not box.switch.isChecked() and not box.changes()


def test_a_switch_that_was_not_sent_is_not_stored(rig: UiRig, tmp_path: Path) -> None:
    rig.start()
    page = open_settings(rig)
    rig.proxy.command = lambda command: False  # type: ignore[method-assign]
    page.offset_box.switch.setChecked(False)
    page.apply()
    assert load_learn_offset(rig.store) is True and page.offset_box.changes()
    assert load_learn_offset(new_store(tmp_path / "none")) is True
