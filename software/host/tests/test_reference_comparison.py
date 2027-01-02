"""Tests of the report ``flopshot-compare-reference`` (issue #144; dataset-export.md section 10).

The sessions are made with the JSON of the example session (``dataset_rig``). The values of the
reference device and of the analysis are made for the tests. They are not from a device. The
expected statistics are calculated by hand. Each run compares the files of the session folders
before and after: the report writes nothing there."""

from __future__ import annotations

import ast
import csv
import html
import json
import math
import re
import subprocess
import sys
import warnings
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
    OFFSETS_CSV,
    REPORT_HTML,
    SHOTS_CSV,
    SUMMARY_CSV,
    main,
)
from flopshot.dataset.reference_view import pair
from flopshot.dataset.shotdata import KEY_NAMES, shot_data_from_shot
from flopshot.storage import reference as ref

UTC = "2026-12-12T10:00:00Z"
REF_MPS = 44.704  # 100 mph
SUMMARY_COLUMNS = [
    "group", "session", "club", "synthetic", "quantity", "records", "n", "n_reported",
    "n_estimated", "n_reference_calculated", "n_no_flopshot_value", "n_no_reference_value",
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
    """Ball speed, FlopShot minus reference: records 1 (DR) +1, 2 (DR) -2, 3 (7i) +4 m/s count. 4:
    estimated. 5: the reference value is calculated. 6: no FlopShot value. 7: no reference value.
    8: no reading. 9: no reference data. 10: a missed shot with values. 11: a false trigger. 12: a
    bad capture with an estimated value. 13: the two reports, and no FlopShot value. 14: a
    ``.partial`` folder."""
    folder = make_session(tmp_path / "data", "range")
    settings(
        folder,
        device={"model": "Rapsodo MLM2PRO", "serial": "SN-MADE", "app_version": "1.2"},
        ball="rpt",
        position={"behind_ball_m": 2.25, "offset_right_m": -0.1},
    )
    add_reference(shot(folder, 1, REF_MPS + 1, club="DR"), ball_speed=100, launch_angle=11)
    add_reference(shot(folder, 2, REF_MPS - 2, club="DR", level=False), ball_speed=100)
    add_reference(shot(folder, 3, REF_MPS + 4), ball_speed=100)
    add_reference(shot(folder, 4, 60.0, status="estimated", club=None), ball_speed=100)
    calculated = {"ball_speed": "calculated"}
    add_reference(shot(folder, 5, 60.0, club=None), ball_speed=100, kinds=calculated)
    add_reference(shot(folder, 6, club=None), ball_speed=100)
    add_reference(shot(folder, 7, 60.0, club=None), carry=150)
    add_reference(shot(folder, 8, 60.0), reading=ref.NO_READING)
    shot(folder, 9, 60.0)
    add_reference(add_missed(folder, 10), ball_speed=90)
    add_reference(shot(folder, 11, 20.0, club=None, false_trigger=True), ball_speed=100)
    bad = shot(folder, 12, 20.0, status="estimated", club=None, bad_capture=True)
    add_reference(bad, ball_speed=100)
    both = shot(folder, 13, club=None, false_trigger=True, bad_capture=True)
    add_reference(both, ball_speed=100)
    (folder / "records" / "0014_shot.partial").mkdir()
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
    assert list(rows) == ["1", "2", "3", "4", "5", "6", "7", "8", "10", "11", "12", "13"]
    # Record 9 has no reference data.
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
    reports = {n: (r["false_trigger"], r["bad_capture"]) for n, r in rows.items()}
    assert (reports["1"], reports["11"]) == (("no", "no"), ("yes", "no"))
    assert (reports["12"], reports["13"]) == (("no", "yes"), ("yes", "yes"))
    assert {n: r["ball_speed_mps_use"] for n, r in rows.items()} == {
        "1": "counts", "2": "counts", "3": "counts", "4": "estimated",
        "5": "reference_calculated", "6": "no_flopshot_value", "7": "no_reference_value",
        "8": "", "10": "", "11": "reported", "12": "reported", "13": "reported",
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
    counts = ("records", "n", "n_reported", "n_estimated", "n_reference_calculated",
              "n_no_flopshot_value", "n_no_reference_value", "n_level_not_confirmed")  # fmt: skip
    for group in (("session", name, "all"), ("all", "all", "all")):
        row = rows[group]
        assert list(row) == SUMMARY_COLUMNS == list(report.SUMMARY_COLUMNS)
        # +1, -2, +4: the mean 1, the deviations 0, -3, +3, thus the SD is sqrt(18 / 2) = 3.
        assert [row[c] for c in counts] == ["10", "3", "3", "1", "1", "1", "1", "0"]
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
    assert [row[c] for c in counts] == ["7", "0", "3", "1", "1", "1", "1", "0"]
    assert all(row[k] == "" for k in ("mean", "sd", "median", "mean_abs", "min", "max"))
    # The vertical launch angle of record 1 counts. The level flag applies to this key.
    vla = summary(out, "vla_deg")[("all", "all", "all")]
    # A report is the first reason, also for a record without a reference value of this key.
    assert (vla["n"], vla["n_no_reference_value"], vla["n_reported"]) == ("1", "6", "3")
    assert vla["mean"] == "1"


def test_the_columns_of_the_rows_that_do_not_count_give_all_records(
    session: Path, tmp_path: Path
) -> None:
    for row in read_csv(run(tmp_path / "out", session) / SUMMARY_CSV):
        parts = [int(row[c]) for c in SUMMARY_COLUMNS[6:12]]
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
    for name in (SHOTS_CSV, SUMMARY_CSV, OFFSETS_CSV, REPORT_HTML):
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


def record_cells(out: Path, number: int) -> list[str]:
    """The cells (HTML) of a record in the table of the records."""
    raw = (out / REPORT_HTML).read_text("utf-8").split("<h2>Records with reference data</h2>")[1]
    rows = [re.findall(r"<td[^>]*>(.*?)</td>", r) for r in re.findall(r"<tr>(.*?)</tr>", raw)]
    return next(r for r in rows if r and r[1] == str(number))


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
    # Shots, with values, no reading, without, false triggers, bad captures, missed, missed with
    # values, files with a problem, .partial folders.
    cells = "".join(f"<td>{n}</td>" for n in (12, 10, 1, 1, 2, 2, 1, 1, 0, 1))
    assert cells in raw


def test_the_charts(session: Path, tmp_path: Path) -> None:
    raw = (run(tmp_path / "out", session) / REPORT_HTML).read_text("utf-8")
    # The ball speed and the vertical launch angle have values: two charts each.
    assert raw.count("<svg") == 4 and raw.count("No value to show") == 2 * 4
    shots = report.session_shots(report.read_sessions([session])[0]).rows
    shots = [s for s in shots if s.in_statistics]
    chart = report.value_chart(shots, "ball_speed_mps")
    # Records 1 to 5, 11 and 12 have the two values; 1, 2 and 3 count.
    assert chart.count('<circle class="club"') == 3
    assert chart.count('<circle class="club hollow"') == 2
    assert chart.count('<circle class="club hollow reported"') == 2
    assert chart.count("has a report (false trigger or bad capture)</title>") == 2
    assert "equal values" in chart and "record 5" in chart
    clubs = report.club_chart(shots, "ball_speed_mps")
    assert [clubs.count(t) for t in (">7i</text>", ">DR</text>", ">(no club)</text>")] == [1, 1, 1]
    assert clubs.count('<circle class="club hollow reported"') == 2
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


# ---------------------------------------------------------------- the reports of the user


@pytest.mark.parametrize(
    "reports", [{"false_trigger": True}, {"bad_capture": True},
                {"false_trigger": True, "bad_capture": True}],
)  # fmt: skip
def test_a_record_with_a_report_does_not_count(tmp_path: Path, reports: dict[str, bool]) -> None:
    """+1 and +2 m/s count: the mean is 1.5. The record with the report has -30 m/s."""
    folder = make_session(tmp_path / "data")
    for number, offset in ((1, 1.0), (2, 2.0)):
        add_reference(shot(folder, number, REF_MPS + offset), ball_speed=100)
    add_reference(shot(folder, 3, REF_MPS - 30, **reports), ball_speed=100)
    out = run(tmp_path / "out", folder)
    for row in summary(out).values():
        assert (row["records"], row["n"], row["n_reported"]) == ("3", "2", "1")
        assert close(row["mean"], 1.5) and close(row["min"], 1)
    # For each quantity, also for one without a value.
    assert {r["n_reported"] for r in read_csv(out / SUMMARY_CSV) if r["group"] == "all"} == {"1"}
    row = read_csv(out / SHOTS_CSV)[2]
    assert {row[f"{k}_use"] for k in SIX} == {"reported"}
    assert row["ball_speed_mps_difference"] == "-30"  # the difference stays in the file
    words = [w for key, w in (("false_trigger", "false trigger"), ("bad_capture", "bad capture"))
             if reports.get(key)]  # fmt: skip
    cells = record_cells(out, 3)
    assert cells[3] == ", ".join(words)
    assert "does not count: the record has a report" in cells[5]
    assert record_cells(out, 1)[3] == "" and "does not count" not in record_cells(out, 1)[5]
    text = page(out).text
    rule = "A shot record with the report false trigger or bad capture does not count"
    assert text.index(rule) < text.index("All sessions and clubs")


def test_a_group_with_more_than_one_session_tells_it_at_the_angles(tmp_path: Path) -> None:
    """Two sessions with a constant difference of +2 and -2 degrees: the spread of the group is
    the aim line of the device."""
    a = make_session(tmp_path / "data", "a")
    b = make_session(tmp_path / "data", "b", "2026-12-21_100000")
    for folder, offset in ((a, 2.0), (b, -2.0)):
        for number in (1, 2):
            record = shot(folder, number, REF_MPS, more={"hla_deg": value_object(1 + offset)})
            add_reference(record, launch_direction=1.0, ball_speed=100)
    add_reference(shot(a, 3, REF_MPS, club="DR"), ball_speed=100)  # one session only: no note
    out = run(tmp_path / "out", a, b)
    limit = (
        "A group with more than one session also contains the differences between the angles of "
        "these sessions."
    )
    assert limit in page(out).text.split("Results")[0]
    note = "More than one session: the spread contains"

    def tables(folder: Path) -> dict[str, str]:
        raw = (folder / REPORT_HTML).read_text("utf-8")
        found = {t: raw.split(f"<h3>{t}</h3>")[1] for t in report._GROUP_TITLES.values()}
        return {t: text.split("</table>")[0] for t, text in found.items()}

    # The three angles, for the club 7i of the two sessions and for the group of all records.
    count = {title: text.count(note) for title, text in tables(out).items()}
    assert count == {
        "By session": 0, "By club": 3, "By session and club": 0, "All sessions and clubs": 3,
    }  # fmt: skip
    for row in re.findall(r"<tr>(.*?)</tr>", tables(out)["By club"])[1:]:
        assert (note in row) == ("(deg)" in row and "<td>7i</td>" in row)
    assert not any(note in text for text in tables(run(tmp_path / "one", a)).values())


# ---------------------------------------------------------------- the numbers


def test_the_median_is_not_the_mean(tmp_path: Path) -> None:
    folder = make_session(tmp_path / "data")
    for number, offset in enumerate((1.0, 2.0, 6.0), 1):
        add_reference(shot(folder, number, REF_MPS + offset), ball_speed=100)
    row = summary(run(tmp_path / "out", folder))[("all", "all", "all")]
    assert close(row["mean"], 3) and close(row["median"], 2)


def test_the_level_count_has_only_the_shots_that_count(tmp_path: Path) -> None:
    """The three records have the flag. Only the first one counts."""
    folder = make_session(tmp_path / "data")
    add_reference(shot(folder, 1, 45.0, level=False), launch_angle=11)
    guess = {"vla_deg": value_object(12.0, "estimated")}
    add_reference(shot(folder, 2, 45.0, level=False, more=guess), launch_angle=11)
    add_reference(shot(folder, 3, 45.0, level=False, bad_capture=True), launch_angle=11)
    row = summary(run(tmp_path / "out", folder), "vla_deg")[("all", "all", "all")]
    assert (row["records"], row["n"], row["n_level_not_confirmed"]) == ("3", "1", "1")


def test_a_statistic_that_is_not_finite_is_empty(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = make_session(tmp_path / "data")
    for number, value in enumerate((1e308, 1.1e308), 1):
        record = shot(folder, number, REF_MPS, more={"spin_rate_rpm": value_object(3000)})
        add_reference(record, ball_speed=100, spin_rate=value)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = run(tmp_path / "out", folder)
    assert capsys.readouterr().err == ""
    row = summary(out, "spin_rate_rpm")[("all", "all", "all")]
    assert (row["n"], row["mean"], row["sd"], row["mean_abs"]) == ("2", "", "", "")
    assert row["min"] == "-1.1e+308"
    assert summary(out)[("all", "all", "all")]["sd"] == "0"  # the other quantities have values
    raw = (out / REPORT_HTML).read_text("utf-8")
    assert "Spin rate: a value is too large. A statistic that is not a finite number" in raw
    assert not re.search(r"\b(nan|inf)\b", raw)
    assert not re.search(r"\b(nan|inf)\b", (out / SUMMARY_CSV).read_text("utf-8"))


def numbers(chart: str, pattern: str) -> tuple[float, ...]:
    found = re.search(pattern, chart)
    assert found is not None, pattern
    return tuple(float(n) for n in found.groups())


CIRCLE = r'<circle class="club" cx="([\d.]+)" cy="([\d.]+)"'


def test_the_axes_and_the_sides_of_the_charts(tmp_path: Path) -> None:
    folder = make_session(tmp_path / "data")
    add_reference(shot(folder, 1, REF_MPS + 5), ball_speed=100, launch_angle=14)
    shots = report.session_shots(report.read_sessions([folder])[0]).rows
    line = r'class="equal" x1="([\d.]+)" y1="([\d.]+)" x2="([\d.]+)" y2="([\d.]+)"'
    # Ball speed: FlopShot is 5 m/s larger. FlopShot is the vertical axis: the point is above the
    # line of equal values. The vertical launch angle is 2 degrees smaller: below the line.
    for key, above in (("ball_speed_mps", True), ("vla_deg", False)):
        chart = report.value_chart(shots, key)
        assert chart.index(">reference (") < chart.index(">FlopShot (")
        x, y = numbers(chart, CIRCLE)
        x1, y1, x2, y2 = numbers(chart, line)
        assert x2 > x1 and y2 < y1
        assert (y < y1 + (y2 - y1) * (x - x1) / (x2 - x1)) == above, key
        # The club chart: a positive difference and its mean are at the right of "no difference".
        clubs = report.club_chart(shots, key)
        zero = numbers(clubs, r'class="equal" x1="([\d.]+)"')[0]
        assert (numbers(clubs, CIRCLE)[0] > zero) == above, key
        assert (numbers(clubs, r'class="bias" x1="([\d.]+)"')[0] > zero) == above, key


def test_the_charts_have_no_negative_zero(tmp_path: Path) -> None:
    folder = make_session(tmp_path / "data")
    record = shot(folder, 1, REF_MPS - 0.0001, more={"hla_deg": value_object(-0.001)})
    add_reference(record, ball_speed=100, launch_direction=0)
    shots = report.session_shots(report.read_sessions([folder])[0]).rows
    speed, side = report.club_chart(shots, "ball_speed_mps"), report.club_chart(shots, "hla_deg")
    assert "7i: mean 0.00 m/s, n = 1" in speed and "difference 0.00 m/s" in speed
    assert "FlopShot 0.00 deg (measured), reference 0.00 deg (measured), difference 0.00" in side
    out = run(tmp_path / "out", folder)
    assert not re.search(r"-0\.?0*(?![\d.])", re.sub(r"<style>.*?</style>", "", (
        out / REPORT_HTML).read_text("utf-8").replace(folder.name, ""), flags=re.S))  # fmt: skip


# ---------------------------------------------------------------- the text of the user in the page

#: A text for each place. The test examines the HTML text: an HTML parser reads the content of
#: ``<title>`` as text, thus it does not find a missing escape there.
HOSTILE = {
    "session": '<b>one"&</b>',
    "empty session": '<i>two"&</i>',
    "club": '<script>club"&</script>',
    "note": '<u>note"&</u>',
    "device value": '<s>unit"&</s>',
    "device": '<img model"&>',
    "ball": '<em>ball"&</em>',
    "position": '<q>place"&</q>',
}


def hostile_report() -> tuple[str, list[report.ReferenceShot]]:
    """The page of made objects: a folder on Windows cannot have such a name."""
    text = HOSTILE
    value = ref.ReferenceValue(100, "mph", ref.MEASURED)
    values = {"ball_speed": value, "launch_angle": ref.ReferenceValue(9, text["device value"], "x")}
    state = ref.State(ref.VALUES, "manual", values=values)
    data = shot_data_from_shot({"ball_speed_mps": value_object(45.0)}, "ok")
    pairs = tuple(pair(key, data, state) for key in KEY_NAMES)
    row = report.ReferenceShot(
        text["session"], False, 1, "shot", text["club"], state=state, reading=ref.VALUES,
        analysis_file="analysis.json", pairs=pairs, note=text["note"],
    )  # fmt: skip
    first = report.ReferenceSession(
        text["session"], False, 1, rows=[row], device=text["device"], ball=text["ball"],
        position=text["position"], notes=(text["note"],),
    )  # fmt: skip
    sessions = [first, report.ReferenceSession(text["empty session"], False)]
    return report.report_html(sessions, report.summarise(sessions), created_utc=UTC), [row]


@pytest.mark.parametrize("place", HOSTILE)
def test_the_page_escapes_each_text(place: str) -> None:
    raw, _ = hostile_report()
    text = HOSTILE[place]
    assert html.escape(text) in raw
    assert text not in raw and text.split('"')[0] not in raw


def test_the_places_of_the_page_have_the_escaped_text() -> None:
    raw, rows = hostile_report()
    club, name = html.escape(HOSTILE["club"]), html.escape(HOSTILE["session"])
    chart = report.club_chart(rows, "ball_speed_mps")
    assert f"<g><title>{club}</title>" in chart  # the name of the club on the axis
    assert f"<title>{club}: mean" in chart  # the mark of the mean
    for one in (chart, report.value_chart(rows, "ball_speed_mps")):  # the tooltip of a point
        assert f"<title>{name} record 1, {club}: FlopShot" in one
    head, results = raw.split("<h2>Results</h2>")
    assert f"No reference data in {html.escape(HOSTILE['empty session'])}." in head
    assert head.count(f"<td>{name}</td>") == 5  # two tables of the sessions, three offsets
    tables, records = results.split("<h2>Records with reference data</h2>")
    assert tables.count(f"<td>{name}</td>") == 2 * 6  # by session, by session and club
    assert tables.count(f"<td>{club}</td>") == 2 * 6
    assert f"<td>{name}</td><td>1</td><td>{club}</td>" in records
    assert f"device: 9 {html.escape(HOSTILE['device value'])}" in records


def test_the_page_escapes_a_field_key_and_the_settings_of_the_files(tmp_path: Path) -> None:
    folder = make_session(tmp_path / "data")
    settings(folder, device={"model": "<b>model", "serial": '"&'}, ball="<i>ball")
    record = shot(folder, 1, REF_MPS, club='<b>"&club', note="<u>the note of the user")
    path = add_reference(record, ball_speed=100, shot_type="<script>type")
    data = json.loads(path.read_text("utf-8"))
    data["values"]["<script>key"] = {"value": 1, "unit": 3, "kind": "measured"}
    write_json(path, data)
    out = run(tmp_path / "out", folder)
    raw = (out / REPORT_HTML).read_text("utf-8")
    page(out)
    assert not re.search(r"<(b|i|u|script)\b", raw)
    assert "&lt;script&gt;key" in raw and "&lt;b&gt;model, serial &quot;&amp;" in raw
    assert "&lt;i&gt;ball" in raw and "&lt;b&gt;&quot;&amp;club" in raw


@pytest.mark.parametrize("module", ["comparison", "reference_comparison"])
def test_the_module_runs_as_a_program_without_a_warning(module: str) -> None:
    program = [sys.executable, "-W", "error::RuntimeWarning", "-m", f"flopshot.dataset.{module}"]
    result = subprocess.run(
        [*program, "--help"],
        capture_output=True, text=True, timeout=120, check=False,
    )  # fmt: skip
    assert result.returncode == 0 and result.stderr == "", result.stderr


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
    assert summary(out)[("all", "all", "all")]["records"] == "10"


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


def test_bad_labels_give_a_note(
    session: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The reports of record 11 (a false trigger) are not known: it counts, and the page and the
    output name it. The exit status is 0."""
    for number in (1, 11):
        (session / "records" / f"{number:04d}_shot" / "labels.json").write_text("{", "utf-8")
    out = run(tmp_path / "out", session)
    row = read_csv(out / SHOTS_CSV)[0]
    assert (row["club"], row["false_trigger"], row["bad_capture"]) == ("", "", "")
    assert row["note"] == "labels.json cannot be read (FormatError)"
    group = summary(out)[("club", "all", "(no club)")]
    assert (group["n"], group["n_reported"]) == ("2", "2")
    text = page(out).text
    assert (
        f"2 records with a labels.json that cannot be read ({session.name} record 0001, 0011): the "
        "club and the reports are not known. Such a record is in the group (no club) and counts "
        "as a record without a report."
    ) in text
    assert text.index("2 records with a labels.json") < text.index("Limits")
    assert "not known" in record_cells(out, 11)[3]
    printed = capsys.readouterr().out
    for number in ("0001", "0011"):
        assert f"record {number}: labels.json cannot be read (FormatError)" in printed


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
        [SHOTS_CSV, SUMMARY_CSV, OFFSETS_CSV, REPORT_HTML]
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
