"""The ball types of ``labels.json`` (shot record format, section 5.2; issue #135).

The values are, in this order, "normal", "radar", "marked" and "radar-marked" (owner
decision). An old record and an old session (with "normal", "radar" or ``null``) read as
before. A value that the app does not know (a value of a later app) is kept when the app
writes the file again (section 10).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from flopshot.runner.cli import BALL_CHOICES, build_parser
from flopshot.storage import labels as lb
from flopshot.storage.model import BALL_TYPES, Labels, SessionNotes
from flopshot.ui import keys

T = ("2026-12-16T10:00:00.000000Z", "2026-12-16T10:00:01.000000Z")


def test_ball_types_of_the_owner_decision() -> None:
    assert BALL_TYPES == ("normal", "radar", "marked", "radar-marked")
    # One list for the app: the UI and the runner use the same values.
    assert keys.BALL_TYPES is BALL_TYPES
    assert BALL_CHOICES == BALL_TYPES


@pytest.mark.parametrize("ball", BALL_TYPES)
def test_each_ball_type_is_a_label(ball: str) -> None:
    labels = lb.new_labels("7i", ball, None, T[0])
    assert labels.ball == ball
    assert [(h.field, h.old, h.new, h.source) for h in labels.history] == [
        ("club", None, "7i", "capture"),
        ("ball", None, ball, "capture"),
    ]
    other = lb.set_field(
        labels, "ball", "normal" if ball != "normal" else "radar-marked", "key", T[1]
    )
    again = Labels.from_json(
        json.loads(json.dumps(lb.set_field(other, "ball", ball, "key", T[1]).to_json()))
    )
    assert again.ball == ball


def test_a_bad_ball_type_is_refused() -> None:
    labels = lb.new_labels(None, None, None, T[0])
    for bad in ("Marked", "radar_marked", "radar marked", "golf", ""):
        with pytest.raises(ValueError, match="ball must be one of"):
            lb.set_field(labels, "ball", bad, "key", T[1])


@pytest.mark.parametrize("ball", ["normal", "radar", None])
def test_an_old_labels_file_reads_as_before(ball: str | None) -> None:
    old = {
        "format": "flopshot-labels",
        "format_version": 1,
        "club": "7i",
        "ball": ball,
        "player": None,
        "reports": {"false_trigger": False, "bad_capture": False},
        "note": "",
        "history": [],
    }
    labels = Labels.from_json(old)
    assert labels.ball == ball
    assert labels.to_json() == old


def test_a_ball_type_of_a_later_app_is_kept() -> None:
    """Section 10: a reader keeps a value of ``ball`` that it does not know."""
    data = Labels(ball="future-ball").to_json()
    labels = Labels.from_json(data)
    assert labels.ball == "future-ball"
    # A change of another field keeps the value.
    changed = lb.set_field(labels, "club", "PW", "browser", T[0])
    assert changed.to_json()["ball"] == "future-ball"


@pytest.mark.parametrize("ball", [*BALL_TYPES, None])
def test_session_notes_ball(ball: str | None) -> None:
    notes = SessionNotes(location="garage", ball=ball)
    data = notes.to_json()
    assert ("ball" in data) is (ball is not None)
    assert SessionNotes.from_json(json.loads(json.dumps(data))).ball == ball


def test_old_session_notes_without_ball() -> None:
    notes = SessionNotes.from_json({"location": "", "light": "", "setup": "", "text": ""})
    assert notes.ball is None


@pytest.mark.parametrize("ball", BALL_TYPES)
def test_runner_option_ball(ball: str, tmp_path: Path) -> None:
    args = build_parser().parse_args(["--sim", "--ball", ball])
    assert args.ball == ball


def test_runner_option_ball_refuses_a_bad_value() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--sim", "--ball", "golf"])
