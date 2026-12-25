"""Tests of the report ``flopshot-compare-reference`` (issue #144; dataset-export.md section 10).

The sessions are made with the JSON of the example session (``dataset_rig``). The values of the
reference device and of the analysis are made for the tests. They are not from a device. The
expected statistics are calculated by hand. Each run compares the files of the session folders
before and after: the report writes nothing there."""

from __future__ import annotations

import ast
import csv
import json
import math
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from dataset_rig import (
    add_analysis,
    add_missed,
    add_reference,
    add_shot,
    make_session,
    snapshot,
    value_object,
    write_json,
)

from flopshot.dataset import reference_comparison as report
from flopshot.dataset.reference_comparison import (
    EXIT_BAD_ARGUMENT,
    EXIT_NO_RESULT,
    EXIT_OK,
    EXIT_SESSION,
    REPORT_HTML,
    SHOTS_CSV,
    SUMMARY_CSV,
    main,
)
from flopshot.dataset.shotdata import KEY_NAMES
from flopshot.storage import reference as ref

UTC = "2026-12-12T10:00:00Z"
REF_MPS = 44.704  # 100 mph
SUMMARY_COLUMNS = [
    "group", "session", "club", "synthetic", "quantity", "records", "n", "n_estimated",
    "n_reference_calculated", "n_no_flopshot_value", "n_no_reference_value",
    "n_level_not_confirmed", "mean", "sd", "median", "mean_abs", "min", "max",
]  # fmt: skip
SHOT_COLUMNS = [
    "session", "synthetic", "record", "kind", "club", "ball", "false_trigger", "bad_capture",
    "reading", "source", "entry_utc", "device_model", "device_serial", "device_ball",
    "analysis_file", "analysis_version", "result", "level_reference", "level_not_confirmed",
]  # fmt: skip
SIX = ("ball_speed_mps", "vla_deg", "hla_deg", "club_speed_mps", "spin_rate_rpm", "spin_axis_deg")


def shot(
    session: Path,
    number: int,
    ball: float | None = None,
    *,
    status: str = "measured",
    level: bool = True,
    more: dict[str, Any] | None = None,
    **labels: Any,
) -> Path:
    """A shot record with an analysis result. ``ball``: the ball speed (m/s). The other values are
    "none", if ``more`` does not give them. ``level`` False: the level is not confirmed."""
    record = add_shot(session, number, **labels)
    values = {key: value_object(None) for key in KEY_NAMES}
    if ball is not None:
        values["ball_speed_mps"] = value_object(ball, status)
        values["vla_deg"] = value_object(12.0)
    values.update(more or {})
    any_value = any(v["status"] != "none" for v in values.values())
    good = all(values[k]["status"] == "measured" for k in ("ball_speed_mps", "vla_deg"))
    result = "ok" if good else "partial" if any_value else "failed"
    fields: dict[str, Any] = {"error": None if any_value else "No ball."}
    fields["comparison"] = {"radar_club_difference": None, "radar_ball_difference": None}
    path = add_analysis(record, result=result, shot=values, **fields)
    if level:
        data = json.loads(path.read_text("utf-8"))
        data["level_reference"] = "spirit_level_adjusted"
        data["quality"]["flags"] = []
        write_json(path, data)
    return record


def settings(session: Path, **fields: Any) -> None:
    path = session / "session.json"
    data = json.loads(path.read_text("utf-8"))
    data["settings"] = {"reference": fields}
    write_json(path, data)


def mark_synthetic(session: Path) -> None:
    path = session / "session.json"
    data = json.loads(path.read_text("utf-8"))
    data["synthetic"] = {"generator": "test", "version": "1", "seed": 1}
    write_json(path, data)


@pytest.fixture
def session(tmp_path: Path) -> Path:
    """Ball speed, FlopShot minus reference: records 1 (DR) +1, 2 (DR) -2, 3 (7i, false trigger)
    +4 m/s count. 4: estimated. 5: the reference value is calculated. 6: no FlopShot value. 7: no
    reference value. 8: no reading. 9: no reference data. 10: a missed shot with values."""
    folder = make_session(tmp_path / "data", "range")
    settings(
        folder,
        device={"model": "Rapsodo MLM2PRO", "serial": "SN-MADE", "app_version": "1.2"},
        ball="rpt",
        position={"behind_ball_m": 2.25, "offset_right_m": -0.1},
    )
    add_reference(shot(folder, 1, REF_MPS + 1, club="DR"), ball_speed=100, launch_angle=11)
    add_reference(shot(folder, 2, REF_MPS - 2, club="DR", level=False), ball_speed=100)
    add_reference(shot(folder, 3, REF_MPS + 4, false_trigger=True), ball_speed=100)
    add_reference(shot(folder, 4, 60.0, status="estimated", club=None), ball_speed=100)
    calculated = {"ball_speed": "calculated"}
    add_reference(shot(folder, 5, 60.0, club=None), ball_speed=100, kinds=calculated)
    add_reference(shot(folder, 6, club=None), ball_speed=100)
    add_reference(shot(folder, 7, 60.0, club=None), carry=150)
    add_reference(shot(folder, 8, 60.0), reading=ref.NO_READING)
    shot(folder, 9, 60.0)
    add_reference(add_missed(folder, 10), ball_speed=90)
    return folder


def run(out: Path, *folders: Path, code: int = EXIT_OK) -> Path:
    before = [snapshot(f) for f in folders]
    assert main([*map(str, folders), "--out", str(out), "--utc", UTC]) == code
    assert [snapshot(f) for f in folders] == before, "the report changed a session folder"
    return out


def read_csv(path: Path) -> list[dict[str, str]]:
    data = path.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf") and b"\r" not in data
    return list(csv.DictReader(data.decode("utf-8-sig").splitlines()))


def summary(out: Path, quantity: str = "ball_speed_mps", synthetic: str = "no") -> dict[Any, Any]:
    return {
        (r["group"], r["session"], r["club"]): r
        for r in read_csv(out / SUMMARY_CSV)
        if r["quantity"] == quantity and r["synthetic"] == synthetic
    }


def close(text: str, value: float) -> bool:
    return math.isclose(float(text), value, rel_tol=1e-5, abs_tol=1e-5)


# ---------------------------------------------------------------- the files


def test_the_columns_and_the_rows_of_the_shots_file(session: Path, tmp_path: Path) -> None:
    out = run(tmp_path / "out", session)
    rows = {r["record"]: r for r in read_csv(out / SHOTS_CSV)}
    columns = [
        *SHOT_COLUMNS,
        *(
            c
            for k in SIX
            for c in (
                k, f"{k}_status", f"reference_{k}", f"reference_{k}_kind", f"{k}_difference",
                f"{k}_use",
            )
        ),
        "note",
    ]  # fmt: skip
    assert list(rows["1"]) == columns == list(report.SHOT_COLUMNS)
    assert list(rows) == ["1", "2", "3", "4", "5", "6", "7", "8", "10"]  # 9 has no reference data
    one = rows["1"]
    assert (one["session"], one["synthetic"], one["kind"], one["club"], one["reading"]) == (
        session.name, "no", "shot", "DR", "values",
    )  # fmt: skip
    assert (one["source"], one["device_model"], one["device_ball"]) == (
        "manual", "Rapsodo MLM2PRO", "rpt",
    )  # fmt: skip
    assert (one["analysis_file"], one["result"]) == ("analysis.json", "ok")
    assert (one["level_reference"], one["level_not_confirmed"]) == ("spirit_level_adjusted", "no")
    assert (one["ball_speed_mps"], one["reference_ball_speed_mps"]) == ("45.704", "44.704")
    assert (one["ball_speed_mps_difference"], one["ball_speed_mps_use"]) == ("1", "counts")
    assert (one["vla_deg_difference"], one["reference_vla_deg_kind"]) == ("1", "measured")
    assert (one["hla_deg"], one["hla_deg_status"], one["hla_deg_use"]) == (
        "", "none", "no_reference_value",
    )  # fmt: skip
    assert (rows["2"]["level_reference"], rows["2"]["level_not_confirmed"]) == ("mat", "yes")
    assert rows["3"]["false_trigger"] == "yes"
    assert {n: r["ball_speed_mps_use"] for n, r in rows.items()} == {
        "1": "counts", "2": "counts", "3": "counts", "4": "estimated",
        "5": "reference_calculated", "6": "no_flopshot_value", "7": "no_reference_value",
        "8": "", "10": "",
    }  # fmt: skip
    # No reading, and a missed shot: no FlopShot value and no row of the statistics.
    assert rows["8"]["reading"] == "no_reading" and rows["8"]["ball_speed_mps"] == "60"
    assert (rows["10"]["kind"], rows["10"]["analysis_file"]) == ("missed", "")
    assert rows["10"]["reference_ball_speed_mps"] == "40.2336"


def test_the_statistics_are_the_numbers_calculated_by_hand(session: Path, tmp_path: Path) -> None:
    out = run(tmp_path / "out", session)
    rows = summary(out)
    name = session.name
    assert list(rows) == [
        ("session", name, "all"),
        ("club", "all", "7i"),
        ("club", "all", "DR"),
        ("club", "all", "(no club)"),
        ("session_club", name, "7i"),
        ("session_club", name, "DR"),
        ("session_club", name, "(no club)"),
        ("all", "all", "all"),
    ]
    counts = ("records", "n", "n_estimated", "n_reference_calculated", "n_no_flopshot_value",
              "n_no_reference_value", "n_level_not_confirmed")  # fmt: skip
    for group in (("session", name, "all"), ("all", "all", "all")):
        row = rows[group]
        assert list(row) == SUMMARY_COLUMNS == list(report.SUMMARY_COLUMNS)
        # +1, -2, +4: the mean 1, the deviations 0, -3, +3, thus the SD is sqrt(18 / 2) = 3.
        assert [row[c] for c in counts] == ["7", "3", "1", "1", "1", "1", "0"]
        expected = {"mean": 1, "sd": 3, "median": 1, "mean_abs": 7 / 3, "min": -2, "max": 4}
        assert all(close(row[k], v) for k, v in expected.items())
    for group in (("club", "all", "DR"), ("session_club", name, "DR")):
        row = rows[group]
        assert (row["records"], row["n"]) == ("2", "2")
        assert close(row["mean"], -0.5) and close(row["sd"], 3 / math.sqrt(2))
    # One value: no SD.
    row = rows[("club", "all", "7i")]
    assert (row["n"], row["sd"]) == ("1", "") and close(row["mean"], 4)
    # No value: no statistics.
    row = rows[("club", "all", "(no club)")]
    assert [row[c] for c in counts] == ["4", "0", "1", "1", "1", "1", "0"]
    assert all(row[k] == "" for k in ("mean", "sd", "median", "mean_abs", "min", "max"))
    # The vertical launch angle of record 1 counts. The level flag applies to this key.
    vla = summary(out, "vla_deg")[("all", "all", "all")]
    assert (vla["n"], vla["n_no_reference_value"], vla["mean"]) == ("1", "6", "1")


def test_the_columns_of_the_rows_that_do_not_count_give_all_records(
    session: Path, tmp_path: Path
) -> None:
    for row in read_csv(run(tmp_path / "out", session) / SUMMARY_CSV):
        parts = [int(row[c]) for c in SUMMARY_COLUMNS[6:11]]
        assert sum(parts) == int(row["records"]), row


def test_each_key_and_the_level_flag(tmp_path: Path) -> None:
    """The six keys, with a side letter and with a number with a sign."""
    folder = make_session(tmp_path / "data")
    values = {
        "hla_deg": value_object(1.0),
        "club_speed_mps": value_object(45.704),
        "spin_rate_rpm": value_object(7000, method="pattern"),
        "spin_axis_deg": value_object(5.0, method="pattern"),
    }
    first = shot(folder, 1, REF_MPS, more=values, level=False)
    common: dict[str, Any] = {"ball_speed": 100, "club_speed": 100, "launch_angle": 13}
    add_reference(first, launch_direction=(2, "L"), spin_rate=7200, spin_axis=(4, "R"), **common)
    second = shot(folder, 2, REF_MPS, more=values)
    add_reference(second, launch_direction=-2, spin_rate=7200, spin_axis=4, **common)
    third = shot(folder, 3, REF_MPS, more=values)  # no RPT ball: the spin is calculated
    add_reference(third, None, spin_rate=7200, spin_axis=4)
    out = run(tmp_path / "out", folder)
    expected = {
        "ball_speed_mps": 0.0, "vla_deg": -1.0, "hla_deg": 3.0, "club_speed_mps": 1.0,
        "spin_rate_rpm": -200.0, "spin_axis_deg": 9.0,
    }  # fmt: skip
    for key, difference in expected.items():
        row = summary(out, key)[("all", "all", "all")]
        assert row["n"] == "2" and close(row["mean"], difference) and row["sd"] == "0", key
        level = "1" if key.endswith("_deg") else "0"
        assert row["n_level_not_confirmed"] == level
        assert row["n_reference_calculated"] == ("1" if key.startswith("spin") else "0")
    text = (out / REPORT_HTML).read_text("utf-8")
    assert "1 shot record of this report has the flag level_not_confirmed." in text
    assert "not confirmed (mat): 1 shot, spirit level adjusted: 2 shots" in text


def test_real_and_synthetic_sessions_are_not_counted_together(
    session: Path, tmp_path: Path
) -> None:
    made = make_session(tmp_path / "data", "made", "2026-12-21_100000")
    mark_synthetic(made)
    add_reference(shot(made, 1, REF_MPS + 50, club="DR"), ball_speed=100)
    out = run(tmp_path / "out", made, session)
    real, synthetic = summary(out), summary(out, synthetic="yes")
    assert real[("all", "all", "all")]["n"] == "3" and real[("club", "all", "DR")]["n"] == "2"
    assert synthetic[("all", "all", "all")]["n"] == "1"
    assert close(synthetic[("club", "all", "DR")]["mean"], 50)
    assert {r["session"]: r["synthetic"] for r in read_csv(out / SHOTS_CSV)} == {
        session.name: "no", made.name: "yes",
    }  # fmt: skip
    text = (out / REPORT_HTML).read_text("utf-8")
    assert "These are not real shots" in text and f"{made.name} (synthetic)" in text
    assert text.index("<h2>Results</h2>") < text.index("Results of the synthetic sessions")


def test_two_runs_with_utc_give_the_same_bytes(session: Path, tmp_path: Path) -> None:
    a, b = run(tmp_path / "a", session), run(tmp_path / "b", session)
    for name in (SHOTS_CSV, SUMMARY_CSV, REPORT_HTML):
        assert (a / name).read_bytes() == (b / name).read_bytes()
        assert str(tmp_path) not in (a / name).read_text("utf-8")
    assert "Made 2026-12-12T10:00:00Z (UTC)" in (a / REPORT_HTML).read_text("utf-8")


# ---------------------------------------------------------------- the page


class _Page(HTMLParser):
    VOID = ("meta", "br")

    def __init__(self) -> None:
        super().__init__()
        self.open: list[str] = []
        self.tags: list[str] = []
        self.names: set[str] = set()
        self.text = ""

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        self.tags.append(tag)
        self.names |= {name for name, _ in attrs}
        if tag not in self.VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag: str, attrs: Any) -> None:
        self.tags.append(tag)
        self.names |= {name for name, _ in attrs}

    def handle_endtag(self, tag: str) -> None:
        assert self.open.pop() == tag

    def handle_data(self, data: str) -> None:
        self.text += data


def page(out: Path) -> _Page:
    parsed = _Page()
    text = (out / REPORT_HTML).read_text("utf-8")
    parsed.feed(text)
    parsed.close()
    assert parsed.open == []
    assert not {"script", "link", "img", "iframe"} & set(parsed.tags)
    assert not {"src", "href"} & parsed.names and "url(" not in text and "@import" not in text
    assert re.findall(r"https?://[^\"]*", text) == ["http://www.w3.org/2000/svg"] * text.count(
        "<svg"
    )
    return parsed


def test_the_page_has_the_limits_the_rules_and_the_counts(session: Path, tmp_path: Path) -> None:
    out = run(tmp_path / "out", session)
    found = page(out)
    text = found.text
    for part in (
        "The reference values are not true values",
        "the angle between the aim line of the device and the target line",
        "look at the spread",
        "Rapsodo MLM2PRO, serial SN-MADE, app 1.2",
        "2.25 m behind the ball, 0.1 m to the left of the target line",
        "+1.00 m/s (+2.2 mph)",
        "100 mph",
    ):
        assert part in text, part
    assert text.index("Limits") < text.index("Results")
    raw = (out / REPORT_HTML).read_text("utf-8")
    assert len(ref.SIGN_RULES) == 7
    assert raw.count('<td class="text">not confirmed</td>') == 7
    for rule in ref.SIGN_RULES.values():
        assert report._e(rule.source) in raw
    assert "a number: the opposite sign; L positive, R negative" in text
    # Shots, with values, no reading, without, false triggers, missed, missed with values, files.
    cells = "".join(f"<td>{n}</td>" for n in (9, 7, 1, 1, 1, 1, 1, 0))
    assert cells in raw


def test_the_charts(session: Path, tmp_path: Path) -> None:
    raw = (run(tmp_path / "out", session) / REPORT_HTML).read_text("utf-8")
    # The ball speed and the vertical launch angle have values: two charts each.
    assert raw.count("<svg") == 4 and raw.count("No value to show") == 2 * 4
    shots = report.session_shots(report.read_sessions([session])[0]).rows
    shots = [s for s in shots if s.in_statistics]
    chart = report.value_chart(shots, "ball_speed_mps")
    # Records 1 to 5 have the two values; 4 and 5 do not count.
    assert chart.count('<circle class="club"') == 3
    assert chart.count('<circle class="club hollow"') == 2
    assert "equal values" in chart and "record 5" in chart
    clubs = report.club_chart(shots, "ball_speed_mps")
    assert [clubs.count(t) for t in (">7i</text>", ">DR</text>", ">(no club)</text>")] == [1, 1, 1]
    assert clubs.count('class="bias"') == 2  # no difference without a club counts
    assert "DR: mean -0.50 m/s, n = 2" in clubs
    # One point, and no point.
    one = report.club_chart(shots[:1], "vla_deg")
    assert one.count("<circle") == 1 and "nan" not in one
    assert "No value to show" in report.club_chart(shots, "spin_rate_rpm")
    assert "<svg" not in report.value_chart([], "hla_deg")


@pytest.mark.parametrize("key", SIX)
def test_each_quantity_has_its_charts(tmp_path: Path, key: str) -> None:
    folder = make_session(tmp_path / "data")
    record = shot(folder, 1, 50.0, more={key: value_object(30.0)}, club="<b>&long club name")
    made = {
        "ball_speed": 100, "club_speed": 80, "launch_angle": 13, "launch_direction": 30,
        "spin_rate": 30, "spin_axis": -30,
    }  # fmt: skip
    add_reference(record, **made)
    shots = report.session_shots(report.read_sessions([folder])[0]).rows
    for chart in (report.value_chart(shots, key), report.club_chart(shots, key)):
        parsed = _Page()
        parsed.feed(chart)
        assert parsed.open == [] and parsed.tags.count("circle") == 1 and "b" not in parsed.tags


# ---------------------------------------------------------------- sessions and records with faults


def test_a_session_without_reference_data(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = make_session(tmp_path / "data")
    shot(folder, 1, 50.0)
    add_shot(folder, 2)  # no analysis result: not a fault, because it has no reference value
    out = run(tmp_path / "out", folder)
    assert read_csv(out / SHOTS_CSV) == []
    assert {r["records"] for r in read_csv(out / SUMMARY_CSV)} == {"0"}
    text = page(out).text
    assert f"No reference data in {folder.name}." in text
    assert "No shot record has reference values." in text and "not known" in text
    assert "2 without reference data" in capsys.readouterr().out


def test_an_empty_session(tmp_path: Path) -> None:
    out = run(tmp_path / "out", make_session(tmp_path / "data"))
    assert "No reference data in" in page(out).text


def test_a_bad_reference_file_is_told(
    session: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (session / "records" / "0009_shot" / "reference.json").write_text("{", "utf-8")
    out = run(tmp_path / "out", session)
    row = next(r for r in read_csv(out / SHOTS_CSV) if r["record"] == "9")
    assert row["reading"] == "" and "reference.json" in row["note"]
    assert row["ball_speed_mps_use"] == ""
    assert "1 record with a reference.json that has a problem" in page(out).text
    assert "record 0009: reference.json" in capsys.readouterr().out
    assert summary(out)[("all", "all", "all")]["records"] == "7"


def test_a_record_with_values_and_without_a_result_gives_exit_1(
    session: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = session / "records" / "0001_shot" / "analysis.json"
    path.unlink()
    out = run(tmp_path / "out", session, code=EXIT_NO_RESULT)
    row = read_csv(out / SHOTS_CSV)[0]
    assert row["note"] == "no analysis result" and row["level_not_confirmed"] == ""
    assert row["ball_speed_mps_use"] == "no_flopshot_value"
    assert "1 shot record with reference values, but without an analysis" in page(out).text
    assert "record 0001: no analysis result" in capsys.readouterr().out
    # A result that does not agree with the format is not used (as flopshot-compare).
    path.write_text('{"format": "flopshot-analysis", "format_version": 1}', "utf-8")
    out = run(tmp_path / "again", session, code=EXIT_NO_RESULT)
    assert read_csv(out / SHOTS_CSV)[0]["analysis_file"] == ""


def test_a_record_without_a_result_and_with_no_reading_is_not_a_fault(tmp_path: Path) -> None:
    folder = make_session(tmp_path / "data")
    add_reference(add_shot(folder, 1), reading=ref.NO_READING)
    run(tmp_path / "out", folder)


def test_bad_labels_give_a_note(session: Path, tmp_path: Path) -> None:
    (session / "records" / "0001_shot" / "labels.json").write_text("{", "utf-8")
    row = read_csv(run(tmp_path / "out", session) / SHOTS_CSV)[0]
    assert (row["club"], row["false_trigger"]) == ("", "")
    assert row["note"] == "labels.json cannot be read (FormatError)"


def test_a_club_that_a_spreadsheet_reads_as_a_formula(tmp_path: Path) -> None:
    folder = make_session(tmp_path / "data")
    add_reference(shot(folder, 1, 50.0, club="=1+1"), ball_speed=100)
    out = run(tmp_path / "out", folder)
    assert read_csv(out / SHOTS_CSV)[0]["club"] == "'=1+1"
    assert ("club", "all", "'=1+1") in summary(out)


# ---------------------------------------------------------------- the command


@pytest.mark.parametrize(
    "extra", [["--utc", "yesterday"], ["--unknown"], ["--mic-distance-m", "1"]]
)
def test_a_bad_argument_gives_exit_2(session: Path, tmp_path: Path, extra: list[str]) -> None:
    out = tmp_path / "out"
    assert main([str(session), "--out", str(out), *extra]) == EXIT_BAD_ARGUMENT
    assert not out.exists()
    assert main([]) == EXIT_BAD_ARGUMENT


@pytest.mark.parametrize("inside", ["", "records", "records/0001_shot/report"])
def test_an_out_folder_in_a_session_is_refused(session: Path, tmp_path: Path, inside: str) -> None:
    before = snapshot(session)
    assert main([str(session), "--out", str(session / inside)]) == EXIT_BAD_ARGUMENT
    assert snapshot(session) == before


def test_two_folders_with_the_same_name_and_the_same_folder_twice(
    session: Path, tmp_path: Path
) -> None:
    other = make_session(tmp_path / "other", "range")
    args = ["--out", str(tmp_path / "out")]
    assert main([str(session), str(other), *args]) == EXIT_BAD_ARGUMENT
    assert main([str(session), str(session), *args]) == EXIT_OK


def test_a_folder_that_is_not_a_session_gives_exit_3(session: Path, tmp_path: Path) -> None:
    out = tmp_path / "out"
    assert main([str(session), str(tmp_path / "none"), "--out", str(out)]) == EXIT_SESSION
    assert not out.exists()


def test_files_that_cannot_be_written_give_exit_1(
    session: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    out.write_text("a file", "utf-8")
    assert main([str(session), "--out", str(out)]) == EXIT_NO_RESULT
    assert "cannot be written" in capsys.readouterr().err


def test_the_default_folder_and_the_command_line(
    session: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main([str(session)]) == EXIT_OK
    assert sorted(p.name for p in (tmp_path / "reference-comparison").iterdir()) == sorted(
        [SHOTS_CSV, SUMMARY_CSV, REPORT_HTML]
    )
    project = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text("utf-8")
    assert f'{report.PROG} = "flopshot.dataset.reference_comparison:main"' in project


def test_the_module_does_not_name_the_analysis_or_the_truth() -> None:
    source = Path(report.__file__).read_text("utf-8")
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not any(
        n.startswith(("flopshot.analysis", "flopshot.benchmark", "flopshot.synth"))
        for n in imported
    )
    assert "truth.json" not in source
