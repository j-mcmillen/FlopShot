"""The reference data in the data set tools (issue #144): the index, the filter, the statistics
and the export. The values are made for the tests. They are not from a device."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from dataset_rig import (
    REFERENCE_UTC,
    add_missed,
    add_reference,
    add_shot,
    make_session,
    snapshot,
    write_json,
)

from flopshot.dataset import index as index_mod
from flopshot.dataset.index import DataIndex, Filter, RecordSummary, apply
from flopshot.dataset.reference_index import NO_REFERENCE, reference_of
from flopshot.storage import reference as ref


@pytest.fixture
def session(tmp_path: Path) -> Path:
    """Records: 1 values, 2 no reading, 3 no file, 4 cleared, 5 not JSON, 6 one bad field,
    7 a missed shot with values of an import, 8 only bad values."""
    folder = make_session(tmp_path / "data")
    records = [add_shot(folder, n) for n in range(1, 7)]
    add_reference(records[0], ball_speed=100, launch_direction=(2.5, "L"), carry=140)
    add_reference(records[1], reading=ref.NO_READING)
    add_reference(records[3], ball_speed=90)
    content = ref.read_reference(records[3]).reference
    command = ref.clear(content, utc=REFERENCE_UTC, history_source="browser")
    ref.write_command(records[3], command)
    (records[4] / "reference.json").write_text("{", "utf-8")
    edit(add_reference(records[5], ball_speed=80, spin_rate=5000), "spin_rate", value="fast")
    add_reference(add_missed(folder, 7), source="import", spin_axis=3)
    edit(add_reference(add_shot(folder, 8), ball_speed=80), "ball_speed", kind="guess")
    return folder


def edit(path: Path, key: str, **fields: Any) -> None:
    data = json.loads(path.read_text("utf-8"))
    data["values"][key].update(fields)
    data["history"][-1]["new"]["values"][key].update(fields)
    write_json(path, data)


def read(session: Path) -> dict[int, RecordSummary]:
    return {r.number: r for r in DataIndex(session.parent).records([session])}


# ---------------------------------------------------------------- the index


def test_each_state_of_the_file(session: Path) -> None:
    before = snapshot(session)
    found = read(session)
    assert snapshot(session) == before
    readings = {n: r.reference.reading for n, r in found.items()}
    assert readings == {
        1: "values", 2: "no_reading", 3: "none", 4: "none", 5: "none", 6: "values", 7: "values",
        8: "none",
    }  # fmt: skip
    one = found[1].reference
    assert one.has_data and one.source == "manual" and one.state.entry_utc == REFERENCE_UTC
    assert one.state.device.model == "Rapsodo MLM2PRO" and one.state.ball == "rpt"
    # The value as stored, and the value in the unit and with the sign of FlopShot.
    assert one.state.values["launch_direction"] == ref.ReferenceValue(2.5, "deg", "measured", "L")
    assert one.flopshot["ball_speed_mps"] == pytest.approx(44.704)
    assert one.flopshot["hla_deg"] == -2.5 and one.flopshot["vla_deg"] is None
    assert one.state.values["carry"].kind == "calculated" and one.notes == ()
    assert found[2].reference.has_data and not found[2].reference.state.values
    assert found[3].reference is NO_REFERENCE
    assert found[4].reference.present and found[4].reference.source is None
    assert found[7].kind == "missed" and found[7].reference.source == "import"
    assert found[7].reference.flopshot["spin_axis_deg"] == -3.0


def test_a_bad_file_gives_a_text_and_keeps_the_record(session: Path) -> None:
    found = read(session)
    bad = found[5].reference
    assert bad.present and not bad.has_data and "reference.json" in bad.notes[0]
    assert str(session) not in bad.notes[0]
    assert "spin_rate" in found[6].reference.notes[0]
    assert set(found[6].reference.state.values) == {"ball_speed"}
    assert found[8].reference.notes and found[8].verdict == "pass"
    index = DataIndex(session.parent)
    index.records([session])
    assert index.problems == []


def test_refresh_reads_only_a_record_whose_reference_changed(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    index = DataIndex(session.parent)
    index.records([session])
    calls: list[int] = []
    real = index_mod._summarise

    def spy(meta: Any, folder: Path, number: int, *rest: Any) -> Any:
        calls.append(number)
        return real(meta, folder, number, *rest)

    monkeypatch.setattr(index_mod, "_summarise", spy)
    index.refresh(session)
    assert calls == []
    records = session / "records"
    add_reference(records / "0003_shot", reading=ref.NO_READING)  # a new file
    add_reference(records / "0007_missed", ball_speed=70)  # a changed file
    (records / "0005_shot" / "reference.json").unlink()
    index.refresh(session)
    assert sorted(calls) == [3, 5, 7]
    found = {r.number: r.reference for r in index.records([session])}
    assert found[3].reading == "no_reading" and found[5] is NO_REFERENCE
    assert set(found[7].state.values) == {"ball_speed"}


def test_a_file_that_is_in_use_is_read_again(
    session: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = ref.read_reference

    def busy(folder: Path) -> Any:
        if folder.name.startswith("0001"):
            raise PermissionError(13, "in use", str(folder / "reference.json"))
        return real(folder)

    monkeypatch.setattr(ref, "read_reference", busy)
    index = DataIndex(session.parent)
    first = index.records([session])[0].reference
    assert first.transient and first.error == "reference.json cannot be read now (PermissionError)"
    monkeypatch.setattr(ref, "read_reference", real)
    assert index.records([session])[0].reference.reading == "values"


def test_a_summary_without_the_field_has_no_reference_data() -> None:
    assert reference_of(object()) is NO_REFERENCE


def test_a_summary_with_reference_data_can_be_a_key(session: Path) -> None:
    found = read(session)
    assert len({found[1], found[2]}) == 2


# ---------------------------------------------------------------- the filter


@pytest.mark.parametrize(
    ("fields", "numbers", "text"),
    [
        ({"has_reference": True}, [1, 2, 6, 7], "reference data yes"),
        ({"has_reference": False}, [3, 4, 5, 8], "reference data no"),
        ({"no_reading": True}, [2], "no reading yes"),
        ({"no_reading": False}, [1, 3, 4, 5, 6, 7, 8], "no reading no"),
        ({"reference_sources": {"manual"}}, [1, 2, 6], "reference source manual"),
        (
            {"reference_sources": {"live", "import"}},
            [7],
            "reference source import or live",
        ),
        ({"reference_sources": {"live"}}, [], "reference source live"),
        (
            {"has_reference": True, "no_reading": False},
            [1, 6, 7],
            "reference data yes; no reading no",
        ),
        (
            {"has_reference": True, "verdicts": {"missed"}, "clubs": {"7i"}},
            [7],
            "verdict missed; club 7i; reference data yes",
        ),
        ({"no_reading": True, "reference_sources": {"import"}}, [], None),
    ],
)
def test_the_filter_fields(
    session: Path, fields: dict[str, Any], numbers: list[int], text: str | None
) -> None:
    flt = Filter(**fields)
    assert [r.number for r in apply(list(read(session).values()), flt)] == numbers
    if text is not None:
        assert flt.describe() == text
