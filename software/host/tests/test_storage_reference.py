"""The reference data of a second launch monitor: reference.json and the session settings
(shot record format, sections 5.10 and 6.1; issue #138). All values are made for the tests."""

from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path
from typing import Any

import pytest
from dataset_rig import add_missed, add_shot, make_session

from flopshot.storage import fileio
from flopshot.storage import reference as rf
from flopshot.storage.reader import FormatError
from flopshot.storage.reference import (
    EMPTY,
    ConflictError,
    Device,
    Reference,
    ReferenceSettings,
    ReferenceValue,
    State,
)
from flopshot.storage.session import Session

T1 = "2026-12-27T15:04:05.123456Z"
T2 = "2026-12-27T15:04:09.000000Z"
T3 = "2026-12-27T15:05:00.000000Z"
T4 = "2026-12-27T15:06:00.000000Z"
DEVICE = Device("Rapsodo MLM2PRO", "TEST-1", "1.0", "2.0")


def val(value: float | str, unit: str | None, side: str | None = None) -> ReferenceValue:
    return ReferenceValue(value, unit, "measured", side)


VALUES = {
    "ball_speed": val(100.0, "mph"),
    "launch_direction": val(1.6, "deg", "R"),
    "spin_axis": val(-4.0, "deg"),
    "shot_type": ReferenceValue("Draw", None, "calculated"),
}


def enter(ref: Reference, values: Any = None, utc: str = T1, **kw: Any) -> rf.Command:
    kw = {"source": "manual", "device": DEVICE, "ball": "rpt", **kw}
    return rf.set_values(ref, VALUES if values is None else values, utc=utc, **kw)


def no_reading(ref: Reference, utc: str = T2, **kw: Any) -> rf.Command:
    kw = {"source": "manual", "device": DEVICE, "ball": "rpt", **kw}
    return rf.set_no_reading(ref, utc=utc, **kw)


@pytest.fixture
def record(tmp_path: Path) -> Path:
    return add_shot(make_session(tmp_path), 1)


def raw_file(record: Path) -> dict[str, Any]:
    return json.loads((record / rf.REFERENCE_FILE).read_text("utf-8"))


def put(record: Path, data: Any) -> None:
    text = data if isinstance(data, str) else json.dumps(data)
    (record / rf.REFERENCE_FILE).write_text(text, encoding="utf-8")


def good_file(record: Path) -> dict[str, Any]:
    rf.write_command(record, enter(EMPTY))
    return raw_file(record)


# ---------------------------------------------------------------- the file and the commands


def test_a_record_without_the_file_is_empty(record: Path) -> None:
    result = rf.read_reference(record)
    assert result == rf.ReadResult(EMPTY, False, ())
    assert not rf.has_data(result.reference) and not rf.has_data(None)
    assert not rf.can_undo(EMPTY)
    with pytest.raises(LookupError):
        rf.undo(EMPTY, utc=T1, history_source="manual")


def test_the_file_of_the_first_entry(record: Path) -> None:
    new = rf.write_command(record, enter(EMPTY))
    state = {
        "reading": "values",
        "source": "manual",
        "entry_utc": T1,
        "device": {
            "model": "Rapsodo MLM2PRO",
            "serial": "TEST-1",
            "app_version": "1.0",
            "firmware_version": "2.0",
        },
        "ball": "rpt",
        "match": None,
        "values": {
            "ball_speed": {"value": 100.0, "unit": "mph", "kind": "measured"},
            "launch_direction": {"value": 1.6, "unit": "deg", "side": "R", "kind": "measured"},
            "spin_axis": {"value": -4.0, "unit": "deg", "kind": "measured"},
            "shot_type": {"value": "Draw", "unit": None, "kind": "calculated"},
        },
    }
    assert raw_file(record) == {
        "format": "flopshot-reference",
        "format_version": 1,
        **state,
        "history": [{"utc": T1, "source": "manual", "old": None, "new": state}],
    }
    assert rf.read_reference(record) == rf.ReadResult(new, True, ())
    assert rf.has_data(new)


def test_each_command_undo_and_redo(record: Path) -> None:
    first = rf.write_command(record, enter(EMPTY))
    second = rf.write_command(record, no_reading(first, history_source="browser"))
    assert second.state.reading == "no_reading" and not second.state.values
    assert rf.has_data(second)
    assert second.history[-1].source == "browser" and second.state.source == "manual"
    third = rf.write_command(record, rf.clear(second, utc=T3, history_source="browser"))
    assert third.state == State() and not rf.has_data(third)
    assert third.history[-1].old == second.state
    assert (record / rf.REFERENCE_FILE).is_file()

    undone = rf.write_command(record, rf.undo(third, utc=T4, history_source="manual"))
    assert undone.state == second.state  # with the time of its entry
    redone = rf.write_command(record, rf.undo(undone, utc=T4, history_source="manual"))
    assert redone.state == third.state
    assert len(redone.history) == 5
    assert rf.read_reference(record) == rf.ReadResult(redone, True, ())


def test_undo_of_the_first_entry_gives_none_and_the_redo_sets_it_again() -> None:
    first = rf.apply_command(EMPTY, enter(EMPTY))
    gone = rf.apply_command(first, rf.undo(first, utc=T2, history_source="manual"))
    assert gone.state == State() and not rf.has_data(gone)
    again = rf.apply_command(gone, rf.undo(gone, utc=T3, history_source="manual"))
    assert again.state == first.state


def test_a_missed_shot_record_can_have_the_file(tmp_path: Path) -> None:
    path = add_missed(make_session(tmp_path), 1)
    new = rf.write_command(path, enter(EMPTY))
    assert rf.read_reference(path).reference == new


def test_an_import_with_a_match(record: Path) -> None:
    command = enter(EMPTY, source="import", match={"confidence": 0.93, "rows": (3, 4)})
    new = rf.write_command(record, command)
    assert new.history[0].source == "import"
    assert new.state.match == {"confidence": 0.93, "rows": [3, 4]}
    assert rf.read_reference(record).reference == new
    assert rf.can_undo(new)


def test_the_same_reading_again_is_no_change(record: Path) -> None:
    first = rf.write_command(record, enter(EMPTY))
    stamp = (record / rf.REFERENCE_FILE).stat().st_mtime_ns
    assert rf.write_command(record, enter(first, utc=T2)) == first
    assert (record / rf.REFERENCE_FILE).stat().st_mtime_ns == stamp


def test_a_clear_of_a_record_without_data_makes_no_file(record: Path) -> None:
    assert rf.write_command(record, rf.clear(EMPTY, utc=T1, history_source="manual")) == EMPTY
    assert not (record / rf.REFERENCE_FILE).exists()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("ball_speed", val(math.nan, "mph")),
        ("ball_speed", val(math.inf, "mph")),
        ("ball_speed", val(10**400, "mph")),
        ("ball_speed", val(True, "mph")),
        ("ball_speed", val("100", "mph")),
        ("ball_speed", val(-1.0, "mph")),
        ("ball_speed", val(100.0, "yd")),
        ("ball_speed", val(100.0, None)),
        ("ball_speed", val(100.0, "mph", "L")),
        ("launch_direction", val(-1.0, "deg", "L")),
        ("launch_direction", val(1.0, "deg", "left")),
        ("launch_angle", ReferenceValue(1.0, "deg", "guessed")),
        ("shot_type", val(3.0, None)),
        ("smash_factor", val(1.4, "mph")),
        ("new_field", val(math.nan, "x")),
        ("shot_type", val("", None)),
        ("shot_type", val(" \t ", None)),
        (3, val(1.0, "x")),
    ],
)
def test_a_command_refuses_a_bad_value(key: str, value: ReferenceValue) -> None:
    with pytest.raises(ValueError):
        enter(EMPTY, {key: value})


@pytest.mark.parametrize(
    "bad",
    [
        {"source": "browser"},
        {"history_source": "key"},
        {"utc": "2026-12-27"},
        {"utc": None},
        {"ball": 3},
        {"device": Device(serial=12)},  # type: ignore[arg-type]
        {"match": {"confidence": 0.5}},  # not an import
        {"source": "import", "match": {"confidence": 1.5}},
        {"source": "import", "match": {"confidence": math.nan}},
        {"values": {}},
    ],
)
def test_a_command_refuses_bad_data_about_the_reading(bad: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        enter(EMPTY, **bad)


def _with_free(place: str, free: dict[Any, Any]) -> dict[str, Any]:
    """The arguments of ``enter`` with free fields in one of the three places."""
    if place == "match":
        return {"source": "import", "match": free}
    if place == "device":
        return {"device": dataclasses.replace(DEVICE, extra=free)}
    return {"values": {**VALUES, "carry": dataclasses.replace(val(120, "yd"), extra=free)}}


@pytest.mark.parametrize("place", ["match", "device", "value"])
@pytest.mark.parametrize(
    ("free", "text"),
    [
        ({"dt_s": math.nan}, "finite"),
        ({"dt_s": [1.0, {"a": -math.inf}]}, "finite"),
        ({1: "k"}, "not a text"),
        ({"a": [{None: 1}]}, "not a text"),
        ({"a": {1, 2}}, "not a JSON value"),
    ],
)
def test_a_command_refuses_a_free_field_that_the_file_changes(
    place: str, free: dict[Any, Any], text: str
) -> None:
    with pytest.raises(ValueError, match=text):
        enter(EMPTY, **_with_free(place, free))


def test_a_free_field_cannot_have_the_name_of_a_field_of_the_format() -> None:
    for place, name in (("device", "serial"), ("value", "side")):
        with pytest.raises(ValueError, match="not a free field"):
            enter(EMPTY, **_with_free(place, {name: "L"}))


@pytest.mark.parametrize("place", ["match", "device", "value"])
def test_the_returned_content_is_the_content_of_the_file(record: Path, place: str) -> None:
    free = {"rows": (3, 4), "dt_s": 0.25, "more": {"a": [None, True, "x"]}}
    new = rf.write_command(record, enter(EMPTY, **_with_free(place, free)))
    assert rf.read_reference(record) == rf.ReadResult(new, True, ())
    # An undo from the returned object agrees with the file.
    undone = rf.write_command(record, rf.undo(new, utc=T2, history_source="manual"))
    assert undone.state.reading == "none"
    assert rf.read_reference(record).reference == undone


def test_new_free_fields_of_the_same_value_are_examined_too() -> None:
    first = rf.apply_command(EMPTY, enter(EMPTY, {"carry": val(120, "yd")}))
    again = dataclasses.replace(val(120.0, "yd"), extra={"a": math.nan})
    with pytest.raises(ValueError, match="finite"):
        enter(first, {"carry": again})


# ---------------------------------------------------------------- conflicts and safe writes


def test_a_change_after_the_read_is_a_conflict(record: Path) -> None:
    first = rf.write_command(record, enter(EMPTY))
    with pytest.raises(ConflictError):
        rf.write_command(record, enter(EMPTY, {"ball_speed": val(90.0, "mph")}))
    stale = rf.clear(first, utc=T2, history_source="manual")
    other = rf.write_command(record, no_reading(first))
    before = raw_file(record)
    with pytest.raises(ConflictError):
        rf.write_command(record, stale)
    assert raw_file(record) == before
    # The same data again, but with more history: an old undo would undo a different entry.
    old_undo = rf.undo(first, utc=T3, history_source="manual")
    back = rf.write_command(record, rf.undo(other, utc=T3, history_source="manual"))
    assert back.state == first.state
    with pytest.raises(ConflictError):
        rf.write_command(record, old_undo)


def test_a_changed_state_with_the_same_number_of_entries_is_a_conflict(record: Path) -> None:
    data = good_file(record)
    command = no_reading(rf.read_reference(record).reference)
    data["values"]["ball_speed"]["value"] = 101.0  # a different program, without an entry
    put(record, data)
    with pytest.raises(ConflictError):
        rf.write_command(record, command)
    assert raw_file(record) == data


def test_the_entry_of_an_undo_has_the_time_of_the_undo() -> None:
    first = rf.apply_command(EMPTY, enter(EMPTY))
    second = rf.apply_command(first, no_reading(first))
    undone = rf.apply_command(second, rf.undo(second, utc=T3, history_source="browser"))
    assert undone.state.entry_utc == T1
    assert [h.utc for h in undone.history] == [T1, T2, T3]


def test_a_command_can_follow_a_command_that_is_not_written_yet(record: Path) -> None:
    one = enter(EMPTY)
    two = no_reading(rf.apply_command(EMPTY, one))
    rf.write_command(record, one)
    assert rf.write_command(record, two).state.reading == "no_reading"


def test_a_partial_or_absent_record_is_refused(record: Path) -> None:
    partial = record.with_name("0002_shot.partial")
    partial.mkdir()
    with pytest.raises(ValueError, match="finished"):
        rf.write_command(partial, enter(EMPTY))
    assert not list(partial.iterdir())
    with pytest.raises(FileNotFoundError):
        rf.write_command(record.with_name("0003_shot"), enter(EMPTY))


@pytest.mark.parametrize("first", [True, False])
def test_a_failed_write_leaves_the_old_content(
    record: Path, monkeypatch: pytest.MonkeyPatch, first: bool
) -> None:
    ref = EMPTY if first else rf.write_command(record, enter(EMPTY))
    files = {p.name: p.read_bytes() for p in record.iterdir()}

    def refuse(src: object, dst: object) -> None:
        # The new content is complete in a temporary file of the same folder.
        assert Path(str(src)).parent == record
        json.loads(Path(str(src)).read_text("utf-8"))
        raise OSError("simulated stop")

    monkeypatch.setattr(fileio.os, "replace", refuse)
    with pytest.raises(OSError, match="simulated"):
        rf.write_command(record, no_reading(ref))
    assert {p.name: p.read_bytes() for p in record.iterdir()} == files


# ---------------------------------------------------------------- unknown and bad content


def test_unknown_fields_stay_in_the_file(record: Path) -> None:
    data = good_file(record)
    data["later"] = {"a": [1]}
    for state in (data, data["history"][0]["new"]):
        state["device"]["colour"] = "black"
        state["values"]["ball_speed"]["quality"] = 3
        state["values"]["carry"] = {"value": 120, "unit": "furlong", "kind": "calculated"}
        state["values"]["roll"] = {"value": 9.5, "unit": "yd", "kind": "calculated"}
    data["history"][0]["new"]["mood"] = "x"
    data["history"][0]["who"] = "y"
    put(record, data)
    result = rf.read_reference(record)
    assert result.problems == ()
    ref = result.reference
    assert rf.reference_to_json(ref) == data
    values = {k: v for k, v in ref.state.values.items() if k in rf.FIELDS}
    values["ball_speed"] = val(100.0, "mph")  # the same value, without the unknown field
    values["club_speed"] = val(80.0, "mph")
    new = rf.write_command(record, enter(ref, values, T2, device=ref.state.device))
    out = raw_file(record)
    assert out["later"] == {"a": [1]} and out["device"]["colour"] == "black"
    assert out["values"]["ball_speed"]["quality"] == 3
    assert out["values"]["carry"]["unit"] == "furlong"
    assert out["values"]["roll"] == {"value": 9.5, "unit": "yd", "kind": "calculated"}
    assert out["history"][0] == data["history"][0]
    assert rf.read_reference(record).reference == new
    # The unknown field of the state in the history does not stop the undo of that entry.
    assert rf.can_undo(ref)


def test_a_bad_field_is_ignored_and_kept(record: Path) -> None:
    data = good_file(record)
    for state in (data, data["history"][0]["new"]):
        state["ball"] = 5
        state["match"] = {"confidence": 7}
        state["device"]["serial"] = 12
        state["values"]["ball_speed"]["value"] = "fast"
        state["values"]["carry"] = 120
        state["values"]["apex"] = {"value": 20, "unit": "yd", "kind": "calculated", "side": "R"}
    put(record, data)
    result = rf.read_reference(record)
    assert len(result.problems) == 6
    assert all("ignored" in p for p in result.problems)
    state = result.reference.state
    assert state.ball is None and state.match is None and state.device.serial is None
    assert set(state.values) == {"launch_direction", "spin_axis", "shot_type"}
    assert rf.reference_to_json(result.reference) == data
    new = rf.write_command(record, no_reading(result.reference))
    assert raw_file(record)["history"][1]["old"]["values"]["carry"] == 120
    back = rf.write_command(record, rf.undo(new, utc=T3, history_source="manual"))
    assert back.state == state
    assert raw_file(record)["ball"] == 5


def test_a_nan_in_the_file_does_not_block_a_change(record: Path) -> None:
    data = good_file(record)
    put(record, json.dumps(data).replace("100.0", "NaN"))
    result = rf.read_reference(record)
    assert result.problems and "ball_speed" not in result.reference.state.values
    rf.write_command(record, enter(result.reference))
    assert "NaN" not in (record / rf.REFERENCE_FILE).read_text("utf-8")


def test_a_nan_in_an_unknown_field_does_not_block_a_change(record: Path) -> None:
    data = good_file(record)
    data["values"]["ball_speed"]["quality"] = math.nan
    put(record, data)  # the JSON module writes NaN
    ref = rf.read_reference(record).reference
    assert ref.state.values["ball_speed"].extra == {"quality": None}
    new = rf.write_command(record, no_reading(ref))
    assert rf.read_reference(record).reference == new  # the file has null
    rf.write_command(record, rf.undo(new, utc=T3, history_source="manual"))


@pytest.mark.parametrize("place", ["value", "device", "state"])
@pytest.mark.parametrize("in_history", [True, False])
def test_an_unknown_field_is_not_a_difference_from_the_history(
    record: Path, place: str, in_history: bool
) -> None:
    data = good_file(record)
    state = data["history"][0]["new"] if in_history else data
    target = {"value": state["values"]["ball_speed"], "device": state["device"], "state": state}
    target[place]["note"] = "x"
    put(record, data)
    result = rf.read_reference(record)
    assert result.problems == ()
    ref = result.reference
    assert rf.reference_to_json(ref) == data
    assert rf.can_undo(ref)
    undone = rf.write_command(record, rf.undo(ref, utc=T2, history_source="manual"))
    redone = rf.write_command(record, rf.undo(undone, utc=T3, history_source="manual"))
    assert redone.state == ref.state


def test_a_new_entry_does_not_take_a_bad_field_or_a_field_of_the_old_device(record: Path) -> None:
    data = good_file(record)
    for state in (data, data["history"][0]["new"]):
        state["ball"] = 5
        state["device"]["colour"] = "black"
        state["values"]["carry"] = 120
    put(record, data)
    ref = rf.read_reference(record).reference
    rf.write_command(record, enter(ref, {"ball_speed": val(90.0, "mph")}, T2))
    out = raw_file(record)
    assert out["ball"] == "rpt" and "colour" not in out["device"]
    assert set(out["values"]) == {"ball_speed"}
    old = out["history"][1]["old"]
    assert old["ball"] == 5 and old["values"]["carry"] == 120
    assert old["device"]["colour"] == "black"


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"match": {"confidence": 0.5}}, "match: only for the source 'import'; ignored"),
        ({"source": "telepathy"}, "source 'telepathy' is not known"),
        ({"entry_utc": "yesterday"}, "entry_utc: not a time; ignored"),
        ({"values": {}}, "the reading is 'values', but there is no value"),
    ],
)
def test_the_reader_tells_content_that_the_format_does_not_permit(
    record: Path, change: dict[str, Any], problem: str
) -> None:
    data = good_file(record)
    data.update(change)
    data["history"][0]["new"].update(change)
    put(record, data)
    result = rf.read_reference(record)
    assert result.problems == (problem,)
    state = result.reference.state
    assert state.match is None
    assert state.entry_utc == (None if "entry_utc" in change else T1)
    assert state.source == change.get("source", "manual")
    assert rf.has_data(result.reference) == ("values" not in change)
    # The next write keeps the content in the history.
    assert rf.reference_to_json(result.reference) == data
    rf.write_command(record, no_reading(result.reference))
    assert raw_file(record)["history"][1]["old"] == data["history"][0]["new"]


def test_the_reader_tells_a_bad_time_and_source_of_a_history_entry(record: Path) -> None:
    data = good_file(record)
    data["history"][0].update(utc="junk", source="junk")
    put(record, data)
    result = rf.read_reference(record)
    assert result.problems == (
        "history entry 1: utc 'junk' is not a time",
        "history entry 1: source 'junk' is not known",
    )
    assert rf.reference_to_json(result.reference) == data
    assert rf.can_undo(result.reference)


def test_a_file_with_too_many_levels_is_not_replaced(record: Path) -> None:
    text = json.dumps(good_file(record))
    for levels in (1500, 200_000):
        put(record, text[:-1] + ', "later": ' + "[" * levels + "]" * levels + "}")
        before = (record / rf.REFERENCE_FILE).read_bytes()
        with pytest.raises(FormatError):
            rf.read_reference(record)
        with pytest.raises(FormatError):
            rf.write_command(record, enter(EMPTY))
        assert (record / rf.REFERENCE_FILE).read_bytes() == before


@pytest.mark.parametrize(
    "change",
    [
        {"format": "flopshot-labels"},
        {"format_version": 2},
        {"reading": "maybe"},
        {"reading": None},
        {"values": []},
        {"history": {}},
        {"history": [3]},
        {"history": [{"utc": T1, "source": "manual", "old": None, "new": None}]},
        {"history": [{"utc": T1, "source": "manual", "old": None, "new": {"reading": "x"}}]},
    ],
)
def test_a_file_that_cannot_be_used_is_not_replaced(record: Path, change: dict[str, Any]) -> None:
    put(record, {**good_file(record), **change})
    before = (record / rf.REFERENCE_FILE).read_bytes()
    with pytest.raises(FormatError):
        rf.read_reference(record)
    with pytest.raises(FormatError):
        rf.write_command(record, enter(EMPTY))
    assert (record / rf.REFERENCE_FILE).read_bytes() == before


@pytest.mark.parametrize("text", ["", "{", "[]", "3"])
def test_a_file_that_is_not_a_json_object(record: Path, text: str) -> None:
    put(record, text)
    with pytest.raises(FormatError):
        rf.read_reference(record)


def test_a_history_that_does_not_agree_gives_a_problem_and_no_undo(record: Path) -> None:
    data = good_file(record)
    data["values"]["ball_speed"]["value"] = 101
    put(record, data)
    result = rf.read_reference(record)
    assert len(result.problems) == 1 and "history" in result.problems[0]
    assert result.reference.state.values["ball_speed"].value == 101
    assert not rf.can_undo(result.reference)
    with pytest.raises(ConflictError):
        rf.undo(result.reference, utc=T2, history_source="manual")
    # The next change repairs the history.
    new = rf.write_command(record, no_reading(result.reference))
    assert rf.can_undo(new)
    data["history"] = []
    put(record, data)
    assert "no history entry" in rf.read_reference(record).problems[0]


# ---------------------------------------------------------------- the kind and the conversion


def test_the_default_kind() -> None:
    measured = {k for k in rf.FIELD_KEYS if rf.default_kind(k, "rpt") == "measured"}
    assert measured == {
        "ball_speed",
        "club_speed",
        "launch_angle",
        "launch_direction",
        "spin_rate",
        "spin_axis",
        "club_path",
        "attack_angle",
    }
    for ball in (None, "normal", "marked"):
        other = {k for k in rf.FIELD_KEYS if rf.default_kind(k, ball) == "measured"}
        assert measured - other == {"spin_rate", "spin_axis"} and other < measured
    with pytest.raises(KeyError):
        rf.default_kind("roll", "rpt")


def test_the_tables_have_each_field() -> None:
    assert len(rf.FIELD_KEYS) == 15
    assert tuple(rf.FLOPSHOT_KEYS) == rf.FIELD_KEYS
    assert len(set(rf.FLOPSHOT_KEYS.values())) == 15
    assert {s.group for s in rf.FIELDS.values()} == set(rf.UNITS)
    assert set(rf.SIGN_RULES) == {k for k, s in rf.FIELDS.items() if s.signed}
    for key, rule in rf.SIGN_RULES.items():
        assert not rule.confirmed and rule.source
        assert (rule.right is not None) == rf.FIELDS[key].direction
    for spec in rf.FIELDS.values():  # each unit that the app offers has a conversion
        value = "x" if spec.group == "text" else 1.0
        for unit in rf.UNITS[spec.group] or (None,):
            assert rf.to_flopshot(spec.key, val(value, unit)) is not None


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("ball_speed", val(100.0, "mph"), 44.704),
        ("ball_speed", val(180.0, "km/h"), 50.0),
        ("ball_speed", val(50.0, "m/s"), 50.0),
        ("club_speed", val(100, "mph"), 44.704),
        ("launch_angle", val(12.5, "deg"), 12.5),
        ("launch_angle", val(-1.0, "deg"), -1.0),
        ("launch_direction", val(1.6, "deg"), 1.6),
        ("launch_direction", val(-1.6, "deg"), -1.6),
        ("launch_direction", val(1.6, "deg", "R"), 1.6),
        ("launch_direction", val(1.6, "deg", "L"), -1.6),
        ("spin_rate", val(2500, "rpm"), 2500.0),
        ("spin_axis", val(4.0, "deg"), -4.0),
        ("spin_axis", val(-4.0, "deg"), 4.0),
        ("spin_axis", val(4.0, "deg", "R"), -4.0),
        ("spin_axis", val(4.0, "deg", "L"), 4.0),
        ("carry", val(100.0, "yd"), 91.44),
        ("carry", val(100.0, "m"), 100.0),
        ("total", val(100.0, "yd"), 91.44),
        ("total", val(300.0, "ft"), 91.44),
        ("side_carry", val(10.0, "yd"), 9.144),
        ("side_carry", val(-10.0, "yd"), -9.144),
        ("side_carry", val(10.0, "yd", "R"), 9.144),
        ("side_carry", val(10.0, "yd", "L"), -9.144),
        ("apex", val(10.0, "yd"), 9.144),
        ("apex", val(30.0, "ft"), 9.144),
        ("apex", val(9.0, "m"), 9.0),
        ("descent_angle", val(40.0, "deg"), 40.0),
        ("descent_angle", val(-40.0, "deg"), 40.0),
        ("smash_factor", val(1.4, None), 1.4),
        ("club_path", val(2.0, "deg"), 2.0),
        ("club_path", val(-2.0, "deg"), -2.0),
        ("club_path", val(2.0, "deg", "R"), 2.0),
        ("club_path", val(2.0, "deg", "L"), -2.0),
        ("attack_angle", val(-3.0, "deg"), -3.0),
        ("attack_angle", val(3.0, "deg"), 3.0),
        ("shot_type", val("Draw", None), "Draw"),
        # no conversion
        ("roll", val(3.0, "yd"), None),
        ("carry", val(100.0, "furlong"), None),
        ("carry", val(100.0, None), None),
        ("carry", val(math.nan, "yd"), None),
        ("carry", val("far", "yd"), None),
    ],
)
def test_the_conversion(key: str, value: ReferenceValue, expected: float | str | None) -> None:
    result = rf.to_flopshot(key, value)
    if isinstance(expected, float):
        assert result == pytest.approx(expected, abs=1e-12)
    else:
        assert result == expected


def test_the_conversion_gives_no_negative_zero() -> None:
    for value in (val(0.0, "deg"), val(0.0, "deg", "L"), val(0.0, "deg", "R")):
        result = rf.to_flopshot("spin_axis", value)
        assert isinstance(result, float) and math.copysign(1.0, result) == 1.0


def test_the_flopshot_values_of_a_state() -> None:
    values = rf.flopshot_values(rf.apply_command(EMPTY, enter(EMPTY)).state)
    assert set(values) == set(rf.FLOPSHOT_KEYS.values())
    given = {k: v for k, v in values.items() if v is not None}
    assert given == {
        "ball_speed_mps": pytest.approx(44.704),
        "hla_deg": 1.6,
        "spin_axis_deg": 4.0,
        "shot_type": "Draw",
    }
    assert set(rf.flopshot_values(State()).values()) == {None}


# ---------------------------------------------------------------- the session settings


def test_the_default_settings() -> None:
    settings, problems = rf.reference_settings_from_json(None)
    assert problems == [] and settings == ReferenceSettings()
    assert rf.reference_settings_from_json({}) == (settings, [])
    assert rf.reference_settings_to_json(settings) == {
        "device": {
            "model": "Rapsodo MLM2PRO",
            "serial": None,
            "app_version": None,
            "firmware_version": None,
        },
        "ball": None,
        "position": {"behind_ball_m": None, "offset_right_m": None},
        "units": {"speed": "mph", "distance": "yd", "apex": "yd"},
        "fields": list(rf.DEFAULT_FIELDS),
        "auto_open": False,
    }


def test_the_settings_round_trip_with_unknown_fields() -> None:
    data = {
        "device": {
            "model": "Other",
            "serial": "TEST-1",
            "app_version": None,
            "firmware_version": None,
            "colour": "black",
        },
        "ball": "rpt",
        "position": {"behind_ball_m": 2.3, "offset_right_m": -0.1, "height_m": 0.0},
        "units": {"speed": "km/h", "distance": "m", "apex": "ft", "spin": "rps"},
        "fields": ["carry", "ball_speed"],
        "auto_open": True,
        "later": [1],
    }
    settings, problems = rf.reference_settings_from_json(data)
    assert problems == []
    assert settings.fields == ("carry", "ball_speed") and settings.offset_right_m == -0.1
    assert rf.reference_settings_to_json(settings) == data


@pytest.mark.parametrize(
    ("data", "count"),
    [
        ("x", 1),
        ({"device": 3}, 1),
        ({"device": {"model": 3, "serial": 4}}, 2),
        ({"ball": 1}, 1),
        ({"position": []}, 1),
        ({"position": {"behind_ball_m": -1, "offset_right_m": "x"}}, 2),
        ({"position": {"behind_ball_m": math.nan, "offset_right_m": True}}, 2),
        ({"units": "mph"}, 1),
        ({"units": {"speed": "yd", "distance": 3, "apex": ["ft"]}}, 3),
        ({"fields": "carry"}, 1),
        ({"fields": []}, 1),
        ({"fields": ["roll"]}, 2),
        ({"auto_open": 1}, 1),
    ],
)
def test_bad_settings_get_the_default(data: Any, count: int) -> None:
    settings, problems = rf.reference_settings_from_json(data)
    assert dataclasses.replace(settings, ignored={}) == ReferenceSettings()
    assert len(problems) == count


def test_a_bad_field_key_is_left_out() -> None:
    settings, problems = rf.reference_settings_from_json({"fields": ["carry", "roll", "carry", 3]})
    assert settings.fields == ("carry",) and len(problems) == 3


UNKNOWN = {"units": {"speed": "kn", "distance": "yd", "apex": "ft"}, "fields": ["carry", "roll"]}


def test_a_write_without_a_change_keeps_a_unit_and_a_field_that_are_not_known() -> None:
    settings, problems = rf.reference_settings_from_json(UNKNOWN)
    assert len(problems) == 2
    assert settings.units["speed"] == "mph" and settings.fields == ("carry",)
    for same in (settings, dataclasses.replace(settings, ball="rpt", auto_open=True)):
        out = rf.reference_settings_to_json(same)
        assert out["units"] == UNKNOWN["units"] and out["fields"] == UNKNOWN["fields"]
        assert rf.reference_settings_from_json(out) == (same, problems)
    # The same if no field key is known: the app uses the default list.
    settings, _ = rf.reference_settings_from_json({"fields": ["roll", "roll", 3]})
    assert settings.fields == rf.DEFAULT_FIELDS
    assert rf.reference_settings_to_json(settings)["fields"] == ["roll"]


def test_a_change_of_the_user_replaces_a_value_that_is_not_known() -> None:
    settings, _ = rf.reference_settings_from_json(UNKNOWN)
    changed = dataclasses.replace(settings, units={**settings.units, "speed": "km/h"})
    out = rf.reference_settings_to_json(changed)
    assert out["units"] == {"speed": "km/h", "distance": "yd", "apex": "ft"}
    assert out["fields"] == ["carry", "roll"]
    # Then the unit that the app showed first: the old value does not come back.
    back = dataclasses.replace(changed, units={**changed.units, "speed": "mph"})
    assert rf.reference_settings_to_json(back)["units"]["speed"] == "mph"
    other = dataclasses.replace(settings, units={**settings.units, "apex": "m"})
    assert rf.reference_settings_to_json(other)["units"] == {**UNKNOWN["units"], "apex": "m"}
    fields = dataclasses.replace(settings, fields=("carry", "total"))
    out = rf.reference_settings_to_json(fields)
    assert out["fields"] == ["carry", "total"] and out["units"]["speed"] == "kn"


def test_an_empty_text_of_the_device_is_null() -> None:
    device = {"model": "", "serial": "  ", "app_version": "", "firmware_version": "2.0"}
    settings, problems = rf.reference_settings_from_json({"device": device})
    assert problems == []
    assert settings.device == Device(firmware_version="2.0")


def test_the_mode() -> None:
    assert rf.session_mode(None) == ("capture", None)
    assert rf.session_mode({"arm_time_s": 60}) == ("capture", None)
    for mode in rf.MODES:
        assert rf.session_mode({"mode": mode}) == (mode, None)
    for bad in ({"mode": "play"}, {"mode": 3}, {"mode": ["capture"]}, "x"):
        mode, problem = rf.session_mode(bad)  # type: ignore[arg-type]
        assert mode == "capture" and problem
    with pytest.raises(ValueError):
        rf.with_session_mode({}, "play")


def test_the_settings_in_the_session_file(tmp_path: Path) -> None:
    extra = {"settings": {"arm_time_s": 60, "later": 1}, "other": 2}
    s = Session.create(tmp_path, "ref", computer="PC", extra=extra)
    assert rf.read_reference_settings(s.info) == (ReferenceSettings(), [])
    settings = dataclasses.replace(ReferenceSettings(), ball="rpt", behind_ball_m=2.3)
    s.update(extra=rf.with_reference_settings(s.info.extra, settings))
    s.update(extra=rf.with_session_mode(s.info.extra, "opengolfsim"))
    s.close()
    s = Session.open(s.folder)
    try:
        assert rf.read_reference_settings(s.info) == (settings, [])
        assert rf.session_mode(s.info.extra.get("settings")) == ("opengolfsim", None)
        assert s.info.extra["other"] == 2
        stored = s.info.extra["settings"]
        assert stored["arm_time_s"] == 60 and stored["later"] == 1
    finally:
        s.close()


def test_settings_that_are_not_an_object(tmp_path: Path) -> None:
    s = Session.create(tmp_path, "ref", computer="PC", extra={"settings": "junk", "other": 2})
    try:
        settings, problems = rf.read_reference_settings(s.info)
        assert settings == ReferenceSettings()
        assert problems == ["settings is not an object: the default is used"]
        # A write replaces the text with an object.
        extra = rf.with_session_mode(s.info.extra, "capture")
        assert extra == {"settings": {"mode": "capture"}, "other": 2}
        assert set(rf.with_reference_settings(s.info.extra, settings)["settings"]) == {"reference"}
        s.update(extra=extra)
        assert rf.read_reference_settings(s.info) == (settings, [])
    finally:
        s.close()


def test_the_event_of_a_change_of_the_mode(tmp_path: Path) -> None:
    s = Session.create(tmp_path, "ref", computer="PC")
    try:
        event = s.events.settings("app", "mode", "capture", "opengolfsim")
    finally:
        s.close()
    lines = (s.folder / "events.jsonl").read_text("utf-8").splitlines()
    assert event in [json.loads(line) for line in lines]
    assert (event["target"], event["name"]) == ("app", "mode")
    assert (event["old"], event["new"]) == ("capture", "opengolfsim")


def test_the_default_fields_are_the_list_of_the_owner() -> None:
    """Issue #691: the seven values of the MLM2PRO, in the sequence of the owner."""
    assert ReferenceSettings().fields == (
        "ball_speed",
        "launch_angle",
        "launch_direction",
        "club_speed",
        "spin_rate",
        "spin_axis",
        "carry",
    )
