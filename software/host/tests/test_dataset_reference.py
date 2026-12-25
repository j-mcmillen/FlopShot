"""The reference data in the data set tools (issue #144): the index, the filter, the statistics
and the export. The values are made for the tests. They are not from a device."""

from __future__ import annotations

import csv
import dataclasses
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

from flopshot.dataset import export as export_mod
from flopshot.dataset import index as index_mod
from flopshot.dataset.export import export_manifest, read_manifest
from flopshot.dataset.index import DataIndex, Filter, RecordSummary, apply
from flopshot.dataset.reference_index import (
    CSV_COLUMNS,
    NO_REFERENCE,
    reference_of,
    signs_confirmed,
)
from flopshot.dataset.stats import session_stats, write_csv, write_report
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


# ---------------------------------------------------------------- the statistics


def test_the_statistics_count_the_records_with_reference_data(
    session: Path, tmp_path: Path
) -> None:
    records = list(read(session).values())
    stats = session_stats(records)
    assert (stats.reference_records, stats.no_readings) == (4, 1)
    (row,) = csv.DictReader(
        write_csv([stats], tmp_path / "s.csv").read_text("utf-8-sig").splitlines()
    )
    assert (row["reference_records"], row["no_readings"]) == ("4", "1")
    page = write_report([stats], records, tmp_path / "s.html").read_text("utf-8")
    assert "<td>Records with reference data</td><td>4</td>" in page


# ---------------------------------------------------------------- the export


def export(session: Path, dest: Path, copy: bool = False) -> tuple[Any, dict[int, Any], Any]:
    result = export_manifest(list(read(session).values()), dest, copy)
    lines = {x["record"]: x for x in read_manifest(result.manifest)}
    return result, lines, json.loads((dest / "export.json").read_text("utf-8"))


def test_the_manifest_has_the_reference_data(session: Path, tmp_path: Path) -> None:
    before = snapshot(session)
    result, lines, info = export(session, tmp_path / "out")
    assert snapshot(session) == before
    assert result.count == 8 and result.with_reference == info["with_reference"] == 4
    one = lines[1]["reference"]
    assert list(one) == [
        "reading", "error", "problems", "source", "entry_utc", "device", "ball", "match", "values",
        "flopshot", "signs_confirmed",
    ]  # fmt: skip
    assert (one["reading"], one["error"], one["problems"]) == ("values", None, [])
    assert (one["source"], one["entry_utc"], one["ball"]) == ("manual", REFERENCE_UTC, "rpt")
    assert one["device"]["model"] == "Rapsodo MLM2PRO" and one["match"] is None
    assert one["values"] == {
        "ball_speed": {"value": 100, "unit": "mph", "kind": "measured"},
        "launch_direction": {"value": 2.5, "unit": "deg", "side": "L", "kind": "measured"},
        "carry": {"value": 140, "unit": "yd", "kind": "calculated"},
    }
    assert list(one["flopshot"]) == list(ref.FLOPSHOT_KEYS.values())
    assert one["flopshot"]["hla_deg"] == -2.5 and one["flopshot"]["vla_deg"] is None
    assert one["signs_confirmed"] is False
    assert Path(lines[1]["files"]["reference_json"]).is_file()
    # No reading, no file, cleared, not JSON, a bad field, a missed shot, only bad values.
    assert lines[2]["reference"]["reading"] == "no_reading" and not lines[2]["reference"]["values"]
    assert lines[3]["reference"] is None and lines[3]["files"]["reference_json"] is None
    assert lines[4]["reference"] is None and lines[4]["files"]["reference_json"]
    bad = lines[5]["reference"]
    assert bad["reading"] is None and "reference.json" in bad["error"] and not bad["values"]
    assert set(lines[6]["reference"]["values"]) == {"ball_speed"}
    assert "spin_rate" in lines[6]["reference"]["problems"][0]
    assert lines[7]["kind"] == "missed" and lines[7]["reference"]["source"] == "import"
    assert lines[8]["reference"]["reading"] == "none" and lines[8]["reference"]["problems"]


def test_the_signs_are_confirmed_only_when_each_rule_is(monkeypatch: pytest.MonkeyPatch) -> None:
    rules = {k: dataclasses.replace(v, confirmed=True) for k, v in ref.SIGN_RULES.items()}
    monkeypatch.setattr(ref, "SIGN_RULES", rules)
    assert signs_confirmed()
    rules["spin_axis"] = dataclasses.replace(rules["spin_axis"], confirmed=False)
    assert not signs_confirmed()


def test_the_csv_file_has_one_row_for_each_line(session: Path, tmp_path: Path) -> None:
    _, _, info = export(session, tmp_path / "out")
    assert info["reference_csv"] == "reference.csv"
    data = (tmp_path / "out" / "reference.csv").read_bytes()
    assert data.startswith(b"\xef\xbb\xbf") and b"\r" not in data
    rows = {r["record"]: r for r in csv.DictReader(data.decode("utf-8-sig").splitlines())}
    assert tuple(rows["1"]) == CSV_COLUMNS and len(CSV_COLUMNS) == 11 + 2 * len(ref.FIELDS)
    assert {n: r["reference_reading"] for n, r in rows.items()} == {
        "1": "values", "2": "no_reading", "3": "none", "4": "none", "5": "", "6": "values",
        "7": "values", "8": "none",
    }  # fmt: skip
    one = rows["1"]
    assert (one["session"], one["kind"], one["club"]) == (session.name, "shot", "7i")
    assert (one["synthetic"], one["false_trigger"]) == ("no", "no")
    assert (one["reference_ball_speed_mps"], one["reference_ball_speed_mps_kind"]) == (
        "44.704",
        "measured",
    )
    assert (one["reference_hla_deg"], one["reference_vla_deg"]) == ("-2.5", "")
    assert (one["reference_carry_m"], one["reference_carry_m_kind"]) == ("128.016", "calculated")
    assert (rows["7"]["reference_source"], rows["7"]["reference_spin_axis_deg"]) == ("import", "-3")
    assert (rows["6"]["reference_spin_rate_rpm"], rows["6"]["reference_spin_rate_rpm_kind"]) == (
        "",
        "",
    )


def test_the_copy_has_the_file_and_a_text_cannot_be_a_formula(
    session: Path, tmp_path: Path
) -> None:
    folder = session / "records" / "0001_shot"
    add_reference(folder, shot_type="=1+1")
    _, lines, _ = export(session, tmp_path / "out", copy=True)
    path = tmp_path / "out" / lines[1]["files"]["reference_json"]
    assert path.read_bytes() == (folder / "reference.json").read_bytes()
    assert ",'=1+1,calculated" in (tmp_path / "out" / "reference.csv").read_text("utf-8-sig")


def test_an_export_without_reference_data_has_no_csv_file(tmp_path: Path) -> None:
    folder = make_session(tmp_path / "data")
    add_shot(folder, 1)
    result, lines, info = export(folder, tmp_path / "out")
    assert lines[1]["reference"] is None and result.with_reference == 0
    assert info["reference_csv"] is None and info["with_reference"] == 0
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["export.json", "manifest.jsonl"]


def test_a_file_in_use_skips_the_record(
    session: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    records = list(read(session).values())
    real = ref.read_reference

    def busy(folder: Path) -> Any:
        if folder.name.startswith("0001"):
            raise PermissionError("in use")
        return real(folder)

    monkeypatch.setattr(ref, "read_reference", busy)
    result = export_manifest(records, tmp_path / "out", False)
    assert [s.record.number for s in result.skipped] == [1] and result.count == 7
    assert result.skipped[0].text == "OSError: reference.json cannot be read now"


def test_a_cancelled_export_leaves_no_csv_file(
    session: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = tmp_path / "out"
    dest.mkdir()
    real = export_mod.write_text_durable

    def fail(path: Path, text: str) -> None:
        if path.name.startswith("manifest"):
            assert (dest / "reference.csv").exists()
            raise OSError("no space")
        real(path, text)

    monkeypatch.setattr(export_mod, "write_text_durable", fail)
    with pytest.raises(OSError, match="no space"):
        export_manifest(list(read(session).values()), dest, False)
    assert list(dest.iterdir()) == []


def test_the_result_text_tells_the_reference_data(session: Path, tmp_path: Path) -> None:
    from flopshot.ui.browser_export import result_text

    result, _, _ = export(session, tmp_path / "out")
    assert "Reference data: 4 of 8 records." in result_text(result, 8, tmp_path)
