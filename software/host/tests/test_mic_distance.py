"""The distance to the microphone of the capture check, of ``flopshot-compare`` and of
``flopshot-triage`` is that of the session calibration, as in the analysis; the default of 1.0 m
only without one, and the text then tells it (issue #498)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import dataset_rig
import numpy as np
import pytest
import triage_rig
from core_rig import Rig

from flopshot.analysis.calibration import (
    CameraCalibration,
    CameraModel,
    SessionCalibration,
    session_mic_distance_m,
)
from flopshot.analysis.pipeline import sound_delay_us
from flopshot.calibration.store import save_session_calibration
from flopshot.core.checks import check_detection_before_impact
from flopshot.core.config import MIC_DISTANCE_M
from flopshot.dataset import comparison
from flopshot.dataset.mic_distance import MicDistance, MicDistances, distances_text
from flopshot.storage.reader import read_session, read_shot
from flopshot.triage.cli import build_report
from flopshot.triage.html import report_html
from flopshot.triage.records import triage_session

DEFAULT = MicDistance(MIC_DISTANCE_M, "default")
DEFAULT_TEXT = "1 m, the default of the app, not a measured distance"
OTHER_NOTE = (
    "The capture check of 1 record(s) used another distance to the microphone than the page."
)


def calibration(
    distance_m: float = 0.6, *, minute: int = 0, number: int = 1, status: Any = "ok"
) -> SessionCalibration:
    """A session calibration at 19:30 UTC and ``minute`` minutes."""
    return SessionCalibration(
        session_calibration_id=f"sc-2026-12-20-{number}",
        calibration_id="cam-0123456789abcdef",
        fixture_id="fix-1",
        created_utc=datetime(2026, 12, 20, 19, 30 + minute, tzinfo=UTC),
        status=status,
        R_unit_fixture=np.eye(3),
        t_unit_fixture=np.array([distance_m, 0.0, 0.0]),
        t_unit_cam_b=np.array([0.0, 0.25, 0.0]),
        distance_m=distance_m,
        aim_sigma_deg=0.04,
        level_sigma_deg=0.04,
    )


def delay_us(distance_m: float) -> float:
    return distance_m / 343.0 * 1e6


# ---------------------------------------------------------------- the rule


@pytest.mark.parametrize("status", ["ok", "warning", "fail"])
def test_the_rule_is_the_rule_of_the_analysis(status: str) -> None:
    scal = calibration(0.6, status=status)
    distance, delay = session_mic_distance_m(None, scal), sound_delay_us(None, scal)
    if status == "fail":
        assert distance is None and delay is None
    else:
        assert distance == 0.6 and delay == pytest.approx(delay_us(0.6))
    assert session_mic_distance_m(None, None) is None
    other = CameraCalibration("cam-other", {"a": CameraModel(), "b": CameraModel()})
    assert session_mic_distance_m(other, scal) is None


def test_each_record_gets_the_session_calibration_of_its_time(tmp_path: Path) -> None:
    """Records 1 and 2 are at 19:31:01 and 19:31:02, before the second calibration."""
    session = dataset_rig.make_session(tmp_path)
    for number in (1, 2, 3):
        created = "2026-12-20T19:40:00.000000Z" if number == 3 else None
        dataset_rig.add_shot(session, number, created_utc=created)
    data = read_session(session)
    records = [comparison.read_shot(ref.path) for ref in data.records]
    assert [MicDistances(data).of(r) for r in records] == [DEFAULT] * 3

    save_session_calibration(session, calibration(0.6, minute=1))
    save_session_calibration(session, calibration(0.7, minute=5, number=2, status="warning"))
    data = read_session(session)
    measured = [MicDistance(d, "session_calibration") for d in (0.6, 0.6, 0.7)]
    assert [MicDistances(data).of(r) for r in records] == measured
    assert MicDistances(data).of(None) == DEFAULT
    assert MicDistances(data, 0.5).of(records[0]) == MicDistance(0.5, "given")

    # A failed newest calibration: an older one does not apply (vision-design.md 11.1).
    save_session_calibration(session, calibration(0.65, minute=8, number=3, status="fail"))
    assert MicDistances(read_session(session)).of(records[2]) == DEFAULT


def test_the_text_of_the_distances() -> None:
    measured = MicDistance(0.6123, "session_calibration")
    assert distances_text([]) == ""
    assert distances_text([DEFAULT, DEFAULT]) == DEFAULT_TEXT
    assert distances_text([measured, DEFAULT, measured]) == (
        f"0.612 m, from the session calibration (2 records); {DEFAULT_TEXT} (1 record)"
    )


# ---------------------------------------------------------------- the capture check


def _check(tmp_path: Path, scal: SessionCalibration | None) -> tuple[dict[str, Any], int]:
    """The check of a shot of the core, and the time from the detection to the microphone."""
    rig = Rig(tmp_path)
    rig.core.calibration.session_calibration = scal
    rig.ready()
    rig.feed(rig.lines(1, 5.0, mic_s=0.01), at_s=10.0)
    rig.at(20.0)
    (record,) = rig.writer.records
    (check,) = [r for r in record.checks["results"] if r["name"] == "detection_before_impact"]
    sent = record.controller_record
    return check, sent["mic_us"] - sent["radar_us"]


@pytest.mark.parametrize("status", ["ok", "warning"])
def test_the_check_uses_the_session_calibration(tmp_path: Path, status: str) -> None:
    check, heard_us = _check(tmp_path, calibration(0.6, status=status))
    assert check["value"] == round(heard_us - delay_us(0.6))
    assert check["text"].endswith("ms before the impact.")


@pytest.mark.parametrize("scal", [None, calibration(0.6, status="fail")], ids=["none", "fail"])
def test_the_check_tells_that_the_distance_is_the_default(
    tmp_path: Path, scal: SessionCalibration | None
) -> None:
    check, heard_us = _check(tmp_path, scal)
    assert check["value"] == round(heard_us - delay_us(1.0))
    assert check["text"].endswith(
        "ms before the impact. The distance to the microphone is the default (1 m), not measured."
    )


# ---------------------------------------------------------------- the two reports


def test_the_comparison_uses_the_session_calibration(tmp_path: Path) -> None:
    session = dataset_rig.make_session(tmp_path)
    triage_rig.good_shot(session)
    (row,) = comparison.session_rows(read_session(session)).rows
    assert (row.mic_distance_m, row.mic_distance_source) == (1.0, "default")
    page = comparison.report_html([comparison.session_rows(read_session(session))], [])
    assert f"Distance from the ball to the microphone: {DEFAULT_TEXT}. " in page
    assert "Sound delay: 2915 us for 1 m. " in page

    save_session_calibration(session, calibration(0.6))
    rows = comparison.session_rows(read_session(session))
    (row,) = rows.rows
    assert (row.mic_distance_m, row.mic_distance_source) == (0.6, "session_calibration")
    assert row.mic_us is not None and row.impact_us is not None
    assert row.mic_impact_us == pytest.approx(row.mic_us - delay_us(0.6))
    assert row.mic_difference_us == pytest.approx(row.impact_us - row.mic_impact_us)
    page = comparison.report_html([rows], [])
    assert "to the microphone: 0.6 m, from the session calibration. " in page
    assert "Sound delay: 1749 us for 0.6 m. " in page
    other = replace(row, mic_distance_m=1.0, mic_distance_source="default")
    page = comparison.report_html([replace(rows, rows=[row, row, other])], [])
    assert "Sound delay: 1749 us for 0.6 m, 2915 us for 1 m. " in page


def test_the_triage_report_uses_the_session_calibration(tmp_path: Path) -> None:
    session = dataset_rig.make_session(tmp_path)
    record = triage_rig.good_shot(session)
    triage_rig.set_check_text(record, "detection_before_impact", "Before.", 5000)
    before = triage_session(session)
    assert before.records[0].times.mic_distance_source == "default"
    assert before.records[0].times.detection_lead_us == 5000  # the value of the recording
    page = report_html(build_report([session], images="none"))
    assert page.count(DEFAULT_TEXT) == 2  # the session and the record

    save_session_calibration(session, calibration(0.6))
    data = triage_session(session)
    times, analysis = data.records[0].times, data.records[0].analysis
    assert (times.mic_distance_m, times.mic_distance_source) == (0.6, "session_calibration")
    assert times.mic_us is not None and times.radar_us is not None and analysis is not None
    assert times.mic_impact_us == pytest.approx(times.mic_us - delay_us(0.6))
    # All the values of the page have the same distance; the stored check has another one.
    assert times.detection_lead_us == round(times.mic_us - delay_us(0.6) - times.radar_us)
    assert analysis.impact_us is not None
    assert analysis.mic_difference_us == pytest.approx(analysis.impact_us - times.mic_impact_us)
    assert (times.check_lead_us, times.check_other_distance) == (5000, True)
    assert data.notes == (OTHER_NOTE,)
    page = report_html(build_report([session], images="none"))
    assert OTHER_NOTE in page
    assert page.count("0.6 m, from the session calibration") == 2 and DEFAULT_TEXT not in page


def _set_times(record: Path, heard_us: int, check_m: float) -> None:
    """The radar detection ``heard_us`` before the microphone time, and the capture check of an
    app that used the distance ``check_m``."""

    def times(data: dict[str, Any]) -> None:
        sent = data["controller_record"]
        sent["radar_us"] = sent["mic_us"] - heard_us

    triage_rig.edit_json(record / "shot.json", times)
    check = check_detection_before_impact(read_shot(record).controller_record, check_m)

    def stored(data: dict[str, Any]) -> None:
        for r in data["checks"]["results"]:
            if r["name"] == "detection_before_impact":
                r.update({k: check[k] for k in ("pass", "value", "text")})

    triage_rig.edit_json(record / "shot.json", stored)


@pytest.mark.parametrize(
    ("heard_us", "page_text", "check_text"),
    [(10_000, "8.25 ms before", "7.08 ms before"), (2_400, "0.65 ms before", "0.52 ms after")],
)
def test_the_triage_tells_that_an_old_check_used_another_distance(
    tmp_path: Path, heard_us: int, page_text: str, check_text: str
) -> None:
    """A record of an app before issue #498 (always 1.0 m) in a session with a calibration. In
    the second case the two times are on the two sides of the impact."""
    session = dataset_rig.make_session(tmp_path)
    record = triage_rig.good_shot(session)
    save_session_calibration(session, calibration(0.6))
    line = (
        "The capture check used another distance to the microphone than the page: its value is "
        f"{check_text} the impact."
    )
    _set_times(record, heard_us, 1.0)
    assert triage_session(session).notes == (OTHER_NOTE,)
    page = report_html(build_report([session], images="none"))
    assert OTHER_NOTE in page and line in page
    assert f"Club detection {page_text} the impact." in page
    # The same with the distance of the command.
    assert triage_session(session, mic_distance_m=0.7).notes == (OTHER_NOTE,)
    assert triage_session(session, mic_distance_m=1.0).notes == ()

    # A record of this app has the distance of the page: no note.
    _set_times(record, heard_us, 0.6)
    data = triage_session(session)
    assert data.notes == () and not data.records[0].times.check_other_distance
    assert "another distance" not in report_html(build_report([session], images="none"))
