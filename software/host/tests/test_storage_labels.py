"""labels.json functions: new labels, set, toggle, undo and redo (format section 5.2)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import EXAMPLE

from flopshot.storage import labels as lb
from flopshot.storage.model import LabelChange, Labels
from flopshot.storage.reader import read_labels

T = [f"2026-12-20T19:31:{s:02d}.000000Z" for s in range(60)]


def entries(labels: Labels) -> list[tuple[str, object, object, str]]:
    return [(h.field, h.old, h.new, h.source) for h in labels.history]


def test_new_labels_copies_the_current_values_with_source_capture() -> None:
    labels = lb.new_labels("7i", "normal", "Justin", T[0])
    assert (labels.club, labels.ball, labels.player) == ("7i", "normal", "Justin")
    assert not labels.false_trigger and not labels.bad_capture and labels.note == ""
    assert entries(labels) == [
        ("club", None, "7i", "capture"),
        ("ball", None, "normal", "capture"),
        ("player", None, "Justin", "capture"),
    ]
    # the same JSON as the example record
    example = json.loads((EXAMPLE / "records/0001_shot/labels.json").read_text(encoding="utf-8"))
    made = lb.new_labels("7i", "normal", "Justin", example["history"][0]["utc"])
    assert made.to_json() == example


def test_new_labels_with_unknown_values() -> None:
    labels = lb.new_labels(None, None, "Justin", T[0])
    assert entries(labels) == [("player", None, "Justin", "capture")]
    with pytest.raises(ValueError):
        lb.new_labels("7i", "golf", None, T[0])


def test_set_field_adds_history_and_is_pure() -> None:
    start = lb.new_labels("7i", "normal", "Justin", T[0])
    changed = lb.set_field(start, "club", "8i", "key", T[1])
    assert start.club == "7i" and len(start.history) == 3  # the input does not change
    assert changed.club == "8i"
    assert changed.history[-1] == LabelChange(T[1], "club", "7i", "8i", "key")
    assert lb.set_field(changed, "club", "8i", "key", T[2]) is changed  # no change, no entry
    noted = lb.set_field(changed, "note", "toe hit", "browser", T[2])
    assert noted.note == "toe hit" and noted.history[-1].source == "browser"


def test_set_field_checks() -> None:
    labels = Labels()
    with pytest.raises(ValueError):
        lb.set_field(labels, "club", "7i", "capture", T[0])
    with pytest.raises(ValueError):
        lb.set_field(labels, "colour", "red", "key", T[0])
    with pytest.raises(ValueError):
        lb.set_field(labels, "ball", "golf", "key", T[0])
    with pytest.raises(ValueError):
        lb.set_field(labels, "reports.bad_capture", 1, "key", T[0])
    with pytest.raises(ValueError):
        lb.set_field(labels, "note", None, "key", T[0])
    with pytest.raises(ValueError):
        lb.toggle_report(labels, "lost_ball", "key", T[0])


def test_toggle_report() -> None:
    labels = lb.new_labels("7i", "normal", "Justin", T[0])
    on = lb.toggle_report(labels, "false_trigger", "key", T[1])
    assert on.false_trigger
    off = lb.toggle_report(on, "reports.false_trigger", "key", T[2])
    assert not off.false_trigger
    assert entries(off)[-2:] == [
        ("reports.false_trigger", False, True, "key"),
        ("reports.false_trigger", True, False, "key"),
    ]
    out = lb.toggle_report(off, "bad_capture", "browser", T[3]).to_json()
    assert out["reports"] == {"false_trigger": False, "bad_capture": True}


def test_undo_ignores_capture_entries() -> None:
    labels = lb.new_labels("7i", "normal", "Justin", T[0])
    assert not lb.can_undo(labels)
    assert lb.undo(labels, T[1]) is labels  # nothing to undo: the start values stay


def test_undo_then_second_undo_is_redo() -> None:
    labels = lb.new_labels("7i", "normal", "Justin", T[0])
    labels = lb.set_field(labels, "club", "8i", "key", T[1])
    undone = lb.undo(labels, T[2])
    assert undone.club == "7i"
    assert undone.history[-1] == LabelChange(T[2], "club", "8i", "7i", "key")
    assert len(undone.history) == len(labels.history) + 1  # no entry is removed
    redone = lb.undo(undone, T[3])
    assert redone.club == "8i"
    assert redone.history[-1] == LabelChange(T[3], "club", "7i", "8i", "key")
    again = lb.undo(redone, T[4])
    assert again.club == "7i"


def test_undo_applies_to_the_last_change_only() -> None:
    labels = lb.new_labels("7i", "normal", "Justin", T[0])
    labels = lb.set_field(labels, "club", "8i", "key", T[1])
    labels = lb.toggle_report(labels, "bad_capture", "key", T[2])
    labels = lb.set_field(labels, "player", "Pete", "browser", T[3])
    u1 = lb.undo(labels, T[4])
    assert (u1.player, u1.bad_capture, u1.club) == ("Justin", True, "8i")
    u2 = lb.undo(u1, T[5])  # redo of the player change, not undo of bad_capture
    assert (u2.player, u2.bad_capture, u2.club) == ("Pete", True, "8i")


def test_undo_of_a_report() -> None:
    labels = lb.new_labels("7i", "normal", "Justin", T[0])
    labels = lb.toggle_report(labels, "false_trigger", "key", T[1])
    undone = lb.undo(labels, T[2])
    assert not undone.false_trigger
    assert undone.history[-1].field == "reports.false_trigger"
    assert lb.undo(undone, T[3]).false_trigger


def test_apply_current_to_the_last_record() -> None:
    labels = lb.new_labels("7i", "normal", "Justin", T[0])
    applied = lb.apply_current(labels, "DR", "normal", "Pete", "key", T[1])
    assert (applied.club, applied.ball, applied.player) == ("DR", "normal", "Pete")
    assert entries(applied)[3:] == [
        ("club", "7i", "DR", "key"),
        ("player", "Justin", "Pete", "key"),
    ]


def test_rewrite_labels_atomically(tmp_path: Path) -> None:
    record = tmp_path / "records" / "0001_shot"
    record.mkdir(parents=True)
    labels = lb.new_labels("7i", "normal", "Justin", T[0])
    lb.rewrite_labels(record, labels)
    changed = lb.set_field(labels, "club", "9i", "browser", T[1])
    lb.rewrite_labels(record, changed)
    assert read_labels(record) == changed
    assert [p.name for p in record.iterdir()] == ["labels.json"]  # no temporary file left
    text = (record / "labels.json").read_text(encoding="utf-8")
    assert text.endswith("}\n") and text.startswith('{\n "format": "flopshot-labels"')


def test_rewrite_labels_refuses_partial_and_other_folders(tmp_path: Path) -> None:
    partial = tmp_path / "0001_shot.partial"
    partial.mkdir()
    with pytest.raises(ValueError):
        lb.rewrite_labels(partial, Labels())
    with pytest.raises(ValueError):
        lb.rewrite_labels(tmp_path, Labels())
    with pytest.raises(FileNotFoundError):
        lb.rewrite_labels(tmp_path / "0002_shot", Labels())


def test_undo_of_key_l_restores_all_its_fields() -> None:
    """F5: the entries that one key L wrote (same utc and source) are one change."""
    labels = lb.new_labels("7i", "normal", "Ann", T[0])
    applied = lb.apply_current(labels, "8i", "radar", "Bob", "key", T[1])
    assert len(applied.history) == 6
    undone = lb.undo(applied, T[2])
    assert (undone.club, undone.ball, undone.player) == ("7i", "normal", "Ann")
    assert entries(undone)[6:] == [
        ("player", "Bob", "Ann", "key"),
        ("ball", "radar", "normal", "key"),
        ("club", "8i", "7i", "key"),
    ]
    assert {h.utc for h in undone.history[6:]} == {T[2]}
    redone = lb.undo(undone, T[3])
    assert (redone.club, redone.ball, redone.player) == ("8i", "radar", "Bob")
    again = lb.undo(redone, T[4])
    assert (again.club, again.ball, again.player) == ("7i", "normal", "Ann")


def test_undo_groups_only_the_same_time_and_source() -> None:
    labels = lb.new_labels("7i", "normal", "Ann", T[0])
    labels = lb.set_field(labels, "club", "8i", "key", T[1])
    labels = lb.set_field(labels, "player", "Bob", "browser", T[1])  # same time, other source
    labels = lb.set_field(labels, "ball", "radar", "browser", T[2])
    u1 = lb.undo(labels, T[3])
    assert (u1.club, u1.player, u1.ball) == ("8i", "Bob", "normal")
    assert lb.last_user_group(labels) == labels.history[-1:]
    two = lb.apply_current(labels, "9i", "radar", "Bob", "browser", T[4])
    assert [h.field for h in lb.last_user_group(two)] == ["club"]  # only club changed
