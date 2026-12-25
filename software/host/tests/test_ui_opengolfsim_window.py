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
from ui_rig import UiRig, font_boxes, process_events

from flopshot.core import outputs as out
from flopshot.output.opengolfsim import SendKind
from flopshot.output.sendstate import LinkState, RecordSend, RecordSendState
from flopshot.storage.model import Labels
from flopshot.ui import fake, style
from flopshot.ui.fit import PriorityRow
from flopshot.ui.history import NO_OUTCOME_REASON, RecordSummary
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


def test_the_last_error_goes_when_the_connection_is_back(rig: UiRig) -> None:
    """The badge and the OpenGolfSim tab show the same last error."""
    rig.start()
    badge = rig.window.status_row.opengolfsim_label
    device = {"device_status": "ready", "device_reason": "armed"}
    rig.emit(ogs(LinkState.DISCONNECTED, last_error="no answer", **device))
    assert "Last error: no answer" in badge.toolTip()
    assert "At the next connect: ready (armed)" in badge.toolTip()
    rig.emit(ogs(last_error="no answer", **device))  # the output keeps its last error
    assert badge.toolTip().splitlines()[2:] == ["OpenGolfSim shows: ready (armed)"]
    assert rig.window.opengolfsim.last_error is None
    rig.emit(ogs(last_error="refused"))
    assert "Last error: refused" in badge.toolTip()
    assert rig.window.opengolfsim.last_error == "refused"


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
        "At the next connect: busy (not armed)",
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


# ---------------------------------------------------------------- the send state of a record

NO_SPIN = "the spin rate is none: no spin: select a club"


def pending(record: int, **kw: Any) -> RecordSend:
    return RecordSend(record, RecordSendState.PENDING, **kw)


def sent(record: int, answer: str = "shot echoed", **kw: Any) -> RecordSend:
    return RecordSend(record, RecordSendState.SENT, kind=SendKind.SENT, answer=answer, **kw)


def not_sent(record: int, reason: str = NO_SPIN, **kw: Any) -> RecordSend:
    return RecordSend(record, RecordSendState.NOT_SENT, reason=reason, **kw)


def shots(rig: UiRig, *numbers: int) -> None:
    for number in numbers:
        rig.emit(fake.completed(fake.make_shot_record(number)))


@pytest.mark.parametrize(
    ("send", "text", "colour", "mark"),
    [
        (pending(1), "sending...", style.MUTED, False),
        (sent(1), "sent", style.OK, False),
        (sent(1, ""), "sent (no acknowledgement)", style.OK, False),
        (not_sent(1), f"not sent: {NO_SPIN}", style.WARNING, True),
        (sent(1, attempt=2), "sent (attempt 2)", style.OK, False),
        (not_sent(1, "no answer", attempt=3), "not sent: no answer (attempt 3)", "", True),
        (
            not_sent(1, "no answer", attempt=3, earlier="sent"),
            "not sent: no answer (attempt 3); an earlier attempt was sent",
            style.WARNING,
            False,  # the shot is in OpenGolfSim
        ),
    ],
)
def test_the_send_state_of_the_shown_record(
    rig: UiRig, send: RecordSend, text: str, colour: str, mark: bool
) -> None:
    rig.start()
    shots(rig, 1)
    label = rig.window.verdict_bar.send_label
    before = rig.window.history.button_texts()[0]
    assert label.text() == "" and label.isHidden()
    rig.emit(ogs(sends=(send,)))
    assert label.text() == f"OpenGolfSim: {text}" and label.isVisible()
    assert colour in label.styleSheet()
    assert rig.window.history.button_texts()[0] == before + (" no OGS" if mark else "")
    button = rig.window.history._buttons[0]
    assert f"OpenGolfSim: {text}" in button.toolTip()
    # The colour shows the mark also when a narrow entry cuts its text.
    assert (f" color: {style.WARNING};" in button.styleSheet()) == mark


def test_the_notes_are_in_the_tooltip(rig: UiRig) -> None:
    rig.start()
    shots(rig, 1)
    rig.emit(ogs(sends=(sent(1, notes=("direction not measured: sent as 0", "second")),)))
    label = rig.window.verdict_bar.send_label
    assert label.text() == "OpenGolfSim: sent"
    assert label.toolTip().splitlines() == [
        "OpenGolfSim: sent",
        "Note: direction not measured: sent as 0",
        "Note: second",
    ]


def test_the_output_is_off_and_a_record_shows_nothing(rig: UiRig) -> None:
    rig.start()
    shots(rig, 1)
    rig.emit(ogs(LinkState.OFF))
    assert rig.window.verdict_bar.send_label.isHidden()
    assert "OGS" not in rig.window.history.button_texts()[0]
    assert "OpenGolfSim" not in rig.window.history._buttons[0].toolTip()


def test_a_late_update_goes_to_its_own_record(rig: UiRig) -> None:
    rig.start()
    shots(rig, 1)
    rig.emit(ogs(sends=(pending(1),)))
    shots(rig, 2)
    label = rig.window.verdict_bar.send_label
    assert rig.window.shown_number == 2 and label.isHidden()  # not the state of record 1
    rig.emit(ogs(sends=(not_sent(1, "no answer"), sent(2))))
    assert label.text() == "OpenGolfSim: sent"
    texts = rig.window.history.button_texts()
    assert "no OGS" not in texts[0] and texts[1].endswith("no OGS")
    rig.window.history.click(1)
    assert label.text() == "OpenGolfSim: not sent: no answer"
    rig.emit(ogs(sends=(sent(1, attempt=2), sent(2))))  # "send again"
    assert label.text() == "OpenGolfSim: sent (attempt 2)"
    # The output is off again: the states of the records stay.
    rig.emit(ogs(LinkState.OFF))
    assert label.text() == "OpenGolfSim: sent (attempt 2)"
    # A change of the labels keeps the send state.
    rig.emit(out.LabelsChanged(3, 1, Labels(club="PW"), False, ""))
    assert label.text() == "OpenGolfSim: sent (attempt 2)"
    rig.window.show_record(1)
    assert label.text() == "OpenGolfSim: sent (attempt 2)"


def test_a_status_before_the_record_is_kept(rig: UiRig) -> None:
    rig.start()
    rig.emit(ogs(sends=(not_sent(1),)))
    assert rig.window.history.button_texts() == []
    shots(rig, 1)
    assert rig.window.verdict_bar.send_label.text() == f"OpenGolfSim: not sent: {NO_SPIN}"


def test_a_missed_shot_record_gets_no_mark() -> None:
    summary = RecordSummary(1, "missed", None, "ok", (), None, "", None, None, None)
    assert summary.strip_text() == "#0001 MISSED"
    with_send = RecordSummary(
        1, "missed", None, "ok", (), None, "", None, None, None, send=not_sent(1)
    )
    assert with_send.strip_text() == "#0001 MISSED"


def test_the_session_end_and_a_new_session(rig: UiRig) -> None:
    rig.start()
    shots(rig, 1, 2, 3)
    rig.emit(ogs(sends=(sent(1), pending(2), pending(3))))
    app = rig.fake_app
    real_end = app.end

    def end(timeout: float = 60.0) -> Any:
        # An outcome that comes during the end of the session is shown too.
        app.emit(ogs(sends=(sent(1), sent(2), pending(3))))
        return real_end(timeout)

    app.end = end  # type: ignore[method-assign]
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    label = rig.window.verdict_bar.send_label
    assert label.text() == f"OpenGolfSim: not sent: {NO_OUTCOME_REASON}"
    rig.window.history.click(1)
    assert label.text() == "OpenGolfSim: sent"
    rig.start("second")
    assert label.text() == "" and label.isHidden()
    shots(rig, 1)  # the same record number in the new session
    assert label.isHidden() and "OGS" not in rig.window.history.button_texts()[0]


def test_a_long_reason_does_not_make_the_window_wider(rig: UiRig) -> None:
    fill_with_long_texts(rig)
    long = "a long reason of the output " * 10
    rig.emit(ogs(LinkState.DISCONNECTED, sends=tuple(not_sent(n, long) for n in range(3, 13))))
    assert_fits_the_screen(rig.window)
    label = rig.window.verdict_bar.send_label
    assert label.isVisible() and label.is_elided()
    assert label.shown_text().startswith("OpenGolfSim")
    assert long in label.tooltip_text()


@pytest.mark.parametrize("activity", ["", "Shot #0002: receiving the data"])
def test_a_long_reason_does_not_hide_the_reports(rig: UiRig, activity: str) -> None:
    """The labels and the reports get their width first (review of #461).

    With a normal font they are complete. The Windows runner of CI has no fonts (each character
    is 1 em wide): there they are wider than the line, and they get all the width that the
    minimum widths of the other labels leave."""
    rig.start()
    window = rig.window
    window.resize(SCREEN_WIDTH, window.height())
    shots(rig, 1)
    bar = window.verdict_bar
    rig.emit(ogs(LinkState.DISCONNECTED, sends=(not_sent(1, "a long reason of the output " * 10),)))
    rig.emit(
        out.LabelsChanged(3, 1, Labels(club="7i", ball="normal", false_trigger=True), False, "")
    )
    bar.set_activity(activity)
    process_events()
    labels = bar.labels_label
    row = next(r for r in bar.findChildren(PriorityRow) if r.indexOf(labels) >= 0)
    others = [bar.send_label, bar.activity_label]
    assert row.count() == 3 and all(label.isVisible() for label in (labels, *others))
    # The width for the labels does not come from their geometry: a wrong priority must fail.
    least = sum(label.minimumSizeHint().width() for label in others)
    room = row.geometry().width() - 2 * row.spacing() - least
    assert "FALSE TRIGGER" in labels.text()
    if labels.sizeHint().width() <= room:
        assert "FALSE TRIGGER" in labels.shown_text()
        assert not labels.is_elided()
    else:
        assert font_boxes()[0], "the labels must fit the line with a normal font"
        assert bar.send_label.width() == bar.send_label.minimumSizeHint().width()
        assert labels.width() == room
        assert labels.is_elided() and labels.text() in labels.tooltip_text()
    assert bar.send_label.isVisible() and bar.send_label.is_elided()
    assert bar.send_label.shown_text().startswith("OpenGolfSim")
    assert "a long reason" in bar.send_label.tooltip_text()
