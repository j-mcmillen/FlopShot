"""The state of OpenGolfSim in the main window (issue #425, docs/opengolfsim-output.md, section
11): the badge of the status row, and the send state of each record in the verdict bar and in
the history. The ``OpenGolfSimStatus`` objects are made by hand: no output and no socket."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint
from test_ui_main_window import SCREEN_WIDTH, assert_fits_the_screen, fill_with_long_texts
from ui_rig import UiRig, process_events

from flopshot.core import outputs as out
from flopshot.output.sendstate import LinkState
from flopshot.ui import style
from flopshot.ui.status import OPENGOLFSIM_BADGES

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def ogs(link: LinkState = LinkState.CONNECTED, **kw: Any) -> out.OpenGolfSimStatus:
    text = kw.pop("text", "the text of the output")
    on = link is not LinkState.OFF
    connected = link is LinkState.CONNECTED
    return out.OpenGolfSimStatus(
        1, on, connected, "192.0.2.7", 4242, link.value, text, link=link, **kw
    )


# ---------------------------------------------------------------- the badge


@pytest.mark.parametrize(
    ("link", "text", "colour"),
    [
        (LinkState.OFF, "OGS OFF", style.NEUTRAL),
        (LinkState.CONNECTING, "OGS ...", style.NEUTRAL),
        (LinkState.CONNECTED, "OGS OK", style.OK),
        (LinkState.DISCONNECTED, "OGS ERR", style.WARNING),
    ],
)
def test_the_badge_shows_each_link_state(
    rig: UiRig, link: LinkState, text: str, colour: str
) -> None:
    rig.start()
    rig.emit(ogs(link))
    badge = rig.window.status_row.opengolfsim_label
    assert badge.text() == text and colour in badge.styleSheet()
    lines = badge.toolTip().splitlines()
    if link is LinkState.OFF:
        assert lines[0].startswith("OpenGolfSim: OFF.") and "192.0.2.7" not in badge.toolTip()
    else:
        assert lines == [f"OpenGolfSim: {link.name} (192.0.2.7:4242)", "the text of the output"]


def test_the_texts_of_the_badge_are_short() -> None:
    """The window fits 1366 px with 1 em for each character only with 7 characters or fewer."""
    assert set(OPENGOLFSIM_BADGES) == set(LinkState)
    assert all(len(text) <= 7 for text, _ in OPENGOLFSIM_BADGES.values())


def test_the_tooltip_gives_the_device_status_the_error_and_the_played_session(rig: UiRig) -> None:
    rig.start()
    rig.emit(
        ogs(
            LinkState.DISCONNECTED,
            device_status="busy",
            device_reason="not armed",
            last_error="connection refused",
            played_held=True,
        )
    )
    assert rig.window.status_row.opengolfsim_label.toolTip().splitlines()[2:] == [
        "OpenGolfSim shows: busy (not armed)",
        "Last error: connection refused",
        "Played session: shots held back",
    ]


def test_the_badge_is_off_without_a_status_and_without_a_session(rig: UiRig) -> None:
    badge = rig.window.status_row.opengolfsim_label
    assert badge.text() == "OGS OFF" and style.NEUTRAL in badge.styleSheet()
    rig.start()
    assert badge.text() == "OGS OFF"
    rig.emit(ogs())
    assert badge.text() == "OGS OK"
    assert rig.window.opengolfsim.status is not None  # the control still gets the event
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert badge.text() == "OGS OFF"


def assert_the_badge_is_complete(rig: UiRig) -> None:
    window = rig.window
    badge = window.status_row.opengolfsim_label
    for link in LinkState:
        rig.emit(ogs(link))
        hint = assert_fits_the_screen(window)
        for width in (hint.width(), SCREEN_WIDTH):
            window.resize(width, hint.height())
            process_events()
            assert badge.isVisible() and not badge.is_elided(), (link, width)
            assert badge.height() >= badge.minimumSizeHint().height()
            corner = badge.mapTo(window, QPoint(badge.width(), badge.height()))
            assert window.rect().contains(corner - QPoint(1, 1))


def test_the_badge_is_complete_and_the_window_fits_the_screen(rig: UiRig) -> None:
    rig.start()
    assert_the_badge_is_complete(rig)


def test_the_badge_is_complete_next_to_the_longest_texts(rig: UiRig) -> None:
    fill_with_long_texts(rig)
    assert_the_badge_is_complete(rig)
