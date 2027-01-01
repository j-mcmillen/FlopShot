"""Tests of the time test of the live analysis (task V5-T4, issue #93; runner/livetime.py).

No test has a limit for a time of the computer: a loaded computer must not fail them. The
tests check that the tool measures each stage of each played shot in the right sequence, that
the numbers agree, that the group "slow wedge shots" follows its rule, that the report has each
part, and that the tool connects only to its own simulated controller.
"""

from __future__ import annotations

import contextlib
import csv
import json
import re
import shutil
import socket
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from flopshot.runner import livetime as lt
from flopshot.storage.results import check_analysis_object

MS = 1_000_000  # nanoseconds


def _shot(
    number: int = 1,
    *,
    set_name: str = "full-wedges",
    club: str | None = "PW",
    speed: float | None = 40.0,
    total_ms: int | None = 1000,
    duration_ms: int = 600,
    interval_us: int | None = 1750,
) -> lt.ShotTimes:
    """A shot with the times of the test: the calculation ends 100 ms before the event."""
    shot = lt.ShotTimes(
        session=f"{set_name}-0.50m-study",
        set_name=set_name,
        distance_m=0.5,
        number=number,
        source_record=number,
        club=club,
        flashes=8,
        flash_interval_us=interval_us,
        truth_speed_mps=speed,
        impact_from="launch_us",
        first_of_session=number == 1,
        impact_ns=10_000 * MS,
        trigger_ns=9_995 * MS,
        started_ns=10_130 * MS,
    )
    shot.ball_speed_mps, shot.speed_from = speed, "analysis"
    if total_ms is None:
        return shot
    end = shot.impact_ns + total_ms * MS
    shot.complete_ns = shot.impact_ns + 140 * MS
    shot.written_ns = shot.impact_ns + 160 * MS
    shot.job_ns = shot.impact_ns + 161 * MS
    shot.submit_ns = end - 100 * MS
    shot.file_ns = end - 2 * MS
    shot.event_ns = end
    shot.jobs_before = 0
    shot.result = "ok"
    shot.duration_ms = duration_ms
    shot.file_ms = (total_ms - 100) + 0.4
    shot.versions = {"analysis_version": "0.6.0", "detector_version": "1.5.0"}
    return shot


SESSION = {
    "session": "full-wedges-0.50m-study",
    "set": "full-wedges-study",
    "distance_m": 0.5,
    "records": 3,
    "played": 3,
    "width": 1280,
    "height": 800,
    "seconds": 30.0,
    "computer_load_percent": 40.0,
    "process_cores": 0.5,
    "end_errors": [],
    "messages": ["warning analysis: an example warning"],
}


# ---------------------------------------------------------------- the rules


def test_the_overlap_speed_is_the_ball_diameter_divided_by_the_flash_interval() -> None:
    assert lt.overlap_speed_mps(1750) == pytest.approx(24.38, abs=0.01)
    assert lt.overlap_speed_mps(1500) == pytest.approx(28.45, abs=0.01)
    assert lt.overlap_speed_mps(2000) == pytest.approx(21.34, abs=0.01)
    assert lt.overlap_speed_mps(None) is None and lt.overlap_speed_mps(0) is None


@pytest.mark.parametrize(
    ("club", "speed", "interval", "limit", "slow"),
    [
        ("LW", 19.0, 1750, None, True),
        ("SW", 24.3, 1750, None, True),
        ("LW", 25.5, 1750, None, True),  # the limit of 1750 us is 1.05 x 24.38 = 25.6 m/s
        ("LW", 25.7, 1750, None, False),
        ("LW", 25.7, 1500, None, True),  # the limit of 1500 us is 29.9 m/s
        ("PW", 39.5, 1750, None, False),
        ("DR", 19.0, 1750, None, False),  # not a wedge
        ("7i", 19.0, 1750, None, False),
        (None, 19.0, 1750, None, False),  # no club label
        ("LW", None, 1750, None, False),  # no ball speed
        ("LW", 19.0, None, None, False),  # no flash interval and no other limit
        ("GW", 28.0, 1750, 30.0, True),  # the option --slow-speed
        ("GW", 28.0, None, 30.0, True),
        ("GW", 31.0, 1750, 30.0, False),
    ],
)
def test_the_rule_of_the_slow_wedge_shots(
    club: str | None, speed: float | None, interval: int | None, limit: float | None, slow: bool
) -> None:
    assert lt.is_slow_wedge(club, speed, interval, limit) is slow
    shot = _shot(club=club, speed=speed, interval_us=interval)
    assert lt.group_of(shot, limit) == (lt.SLOW_GROUP if slow else "full-wedges")


def test_the_percentile_uses_linear_interpolation() -> None:
    values = [4.0, 1.0, 3.0, 2.0]
    assert lt.percentile(values, 0) == 1.0
    assert lt.percentile(values, 50) == 2.5
    assert lt.percentile(values, 90) == pytest.approx(3.7)
    assert lt.percentile(values, 100) == 4.0
    assert lt.percentile([7.0], 90) == 7.0
    with pytest.raises(ValueError):
        lt.percentile([], 50)


def test_the_stages_of_a_shot_are_in_sequence_and_their_sum_is_the_total() -> None:
    shot = _shot(total_ms=1000, duration_ms=600)
    stages = shot.stages_ms()
    assert stages is not None and list(stages) == list(lt.STAGES)
    assert stages == {
        "capture": 140.0,
        "record": 20.0,
        "queue": 1.0,
        "read": 139.0,  # 900 - 161 - 600
        "analysis": 600.0,
        "result": 98.0,
        "event": 2.0,
    }
    assert sum(stages.values()) == shot.total_ms() == 1000.0


def test_a_rounded_duration_does_not_start_the_calculation_before_the_job() -> None:
    # duration_ms is rounded: it can be longer than the time from the job to its end.
    shot = _shot(total_ms=1000, duration_ms=740)
    stages = shot.stages_ms()
    assert stages is not None
    assert stages["read"] == 0.0 and stages["analysis"] == 739.0
    assert sum(stages.values()) == 1000.0


def test_a_shot_without_its_result_event_has_no_stages() -> None:
    shot = _shot(total_ms=None)
    assert shot.complete is False and shot.stages_ms() is None and shot.total_ms() is None
    row = lt.shot_row(shot, None)
    assert row["total_ms"] is None and row["analysis_ms"] is None and row["result"] is None


def test_parse_sets_gives_each_set_its_count() -> None:
    assert lt.parse_sets(None, 12) == [(n, 12) for n in lt.DEFAULT_SETS]
    assert lt.parse_sets(["full-driver:3,full-irons", "full-wedges:24"], 5) == [
        ("full-driver", 3),
        ("full-irons", 5),
        ("full-wedges", 24),
    ]
    for bad in ("full-driver:x", "full-driver:0"):
        with pytest.raises(lt.LiveTimeError):
            lt.parse_sets([bad], 5)


def test_the_drain_period_is_the_period_of_the_user_interface() -> None:
    from flopshot.ui import bridge

    assert bridge.DRAIN_INTERVAL_MS == lt.UI_DRAIN_MS


# ---------------------------------------------------------------- OpenGolfSim: only when asked


def test_the_opengolfsim_output_needs_a_host_and_a_port(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = lt.build_parser()
    assert parser.parse_args([]).opengolfsim_send is None  # the default: nothing is sent
    assert parser.parse_args(["--opengolfsim-send", "127.0.0.1:4000"]).opengolfsim_send == (
        "127.0.0.1",
        4000,
    )
    for bad in ("127.0.0.1", "3111", ":3111", "127.0.0.1:", "127.0.0.1:0", "host:port"):
        with pytest.raises(SystemExit):
            parser.parse_args(["--opengolfsim-send", bad])
    with pytest.raises(SystemExit):
        parser.parse_args(["--opengolfsim-send"])  # no default value
    capsys.readouterr()


def test_the_port_of_opengolfsim_is_refused_for_the_simulated_controller(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """By behaviour: if the system gives port 3111 to the simulated controller, the tool makes
    no connection and stops. No connection of this test goes to port 3111: the recorder
    refuses it before the system sees it."""
    from flopshot.runner import simulate

    assert lt.check_sim_port(40000) == 40000
    with pytest.raises(lt.LiveTimeError, match="port of OpenGolfSim"):
        lt.check_sim_port(lt.OPENGOLFSIM_PORT)

    class Server:
        port = lt.OPENGOLFSIM_PORT

    class Sim:
        server = Server()
        cameras: dict[str, Any] = {}
        closed = 0

        def close(self) -> None:
            Sim.closed += 1

    connects: list[tuple[str, int]] = []

    def no_connect(self: socket.socket, address: Any) -> Any:
        connects.append((str(address[0]), int(address[1])))
        raise ConnectionRefusedError("the test makes no connection")

    monkeypatch.setattr(simulate, "make_sim_setup", lambda **_kwargs: Sim())
    monkeypatch.setattr(socket.socket, "connect", no_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", no_connect)
    (source,) = [s for s in lt.find_sessions([run.cache]) if "full-driver" in s.folder.name]
    said: list[str] = []
    probe, info = lt.play_session(
        source, tmp_path / "played", every_s=1.0, speed=1.0, opengolfsim=None, say=said.append
    )
    assert connects == [] and Sim.closed == 1
    assert probe.shots == {} and info["played"] == 0
    assert info["stopped"] == (
        "error: the simulated controller got the port of OpenGolfSim: start again"
    )
    assert not (tmp_path / "played").exists()  # the app did not start
    # The command: no report, and the exit code 1.
    output = tmp_path / "out"
    assert lt.main(["--sessions", str(source.folder), "--output", str(output)]) == 1
    assert connects == [] and Sim.closed == 2
    text = capsys.readouterr().out
    assert "ERROR   The run stopped: the simulated controller got the port of OpenGolfSim" in text
    assert "ERROR   No shot was measured: no report." in text
    assert not (output / lt.REPORT_MD).exists()


def test_the_speed_of_the_analysis_result_has_the_priority_over_the_truth() -> None:
    """The rule of the slow group uses the ball speed of the analysis result; the speed of
    the truth is used only if the result has no speed."""
    from flopshot.core import outputs as out

    def event(number: int, speed: dict[str, Any]) -> out.AnalysisWritten:
        shot = {"ball_speed_mps": speed}
        return out.AnalysisWritten(0, number, True, "ok", "analysis.json", shot, None, 500, "x")

    probe = lt.Probe("full-wedges-0.50m-study", "full-wedges", 0.5)
    for number, truth in ((1, 20.0), (2, 30.0), (3, 20.0), (4, None)):
        shot = _shot(number, club="LW", speed=truth, total_ms=None)
        shot.ball_speed_mps = shot.speed_from = None
        probe.shots[number] = shot
    # The truth says slow (20 m/s), the analysis says 30 m/s: not a slow wedge shot.
    probe(event(1, {"value": 30.0, "status": "ok", "method": "fit"}))
    # The truth says 30 m/s, the analysis says 20 m/s: a slow wedge shot.
    probe(event(2, {"value": 20.0, "status": "ok", "method": "fit"}))
    # The result has no speed: the truth.
    probe(event(3, {"value": None, "status": "none", "method": None}))
    probe(event(4, {"value": None, "status": "none", "method": None}))
    got = [(s.ball_speed_mps, s.speed_from, lt.group_of(s)) for s in probe.shots.values()]
    assert got == [
        (30.0, "analysis", "full-wedges"),
        (20.0, "analysis", lt.SLOW_GROUP),
        (20.0, "truth", lt.SLOW_GROUP),
        (None, None, "full-wedges"),
    ]
    assert all(s.event_ns is not None and s.result == "ok" for s in probe.shots.values())


def test_the_speed_after_a_bounce_is_not_the_speed_of_the_shot() -> None:
    """Issue #627: the bounce takes speed, thus a full wedge would go into the slow group."""
    from flopshot.core import outputs as out

    probe = lt.Probe("full-wedges-0.50m-study", "full-wedges", 0.5)
    shot = _shot(1, club="LW", speed=30.0, total_ms=None)
    shot.ball_speed_mps = shot.speed_from = None
    probe.shots[1] = shot
    values = {"ball_speed_mps": {"value": 12.0, "status": "estimated", "method": "stereo"}}
    event = out.AnalysisWritten(
        0, 1, True, "partial", "analysis.json", values, None, 500, "x", flags=("ball_bounced",)
    )
    probe(event)
    assert (shot.ball_speed_mps, shot.speed_from) == (30.0, "truth")
    assert lt.group_of(shot) == "full-wedges"


def test_the_module_has_the_port_of_opengolfsim_only_as_the_refused_port() -> None:
    source = Path(lt.__file__).read_text(encoding="utf-8")
    code = source.split('"""', 2)[2]  # without the module text
    lines = [line for line in code.splitlines() if "3111" in line]
    assert len(lines) == 2  # the constant, and the example in the error text of the option
    assert any(line.startswith("OPENGOLFSIM_PORT = 3111") for line in lines)
    assert any("for example 127.0.0.1:3111" in line for line in lines)


# ---------------------------------------------------------------- the report


def _report(shots: list[lt.ShotTimes], **kwargs: Any) -> dict[str, Any]:
    return lt.build_report(shots, [SESSION], note="OpenGolfSim runs", load_s=0.3, **kwargs)


def _tables(text: str) -> list[list[int]]:
    """The number of cells of each line of each table in a Markdown text."""
    tables: list[list[int]] = []
    before = ""
    for line in text.splitlines():
        if line.startswith("|"):
            if not before.startswith("|"):
                tables.append([])
            tables[-1].append(len(re.split(r"(?<!\\)\|", line)) - 2)
        before = line
    return tables


def test_each_line_of_a_table_has_the_cells_of_its_header() -> None:
    """Else the table is not shown as a table."""
    shots = [
        _shot(1, set_name="full-driver", club="DR", speed=60.0, total_ms=1500),
        _shot(2, set_name="full-driver", club="DR", speed=70.0, total_ms=2900),
        _failed(3, set_name="full-driver", club="DR", speed=None),
        _failed(2, club="LW", speed=19.0),
    ]
    text = lt.markdown(_report(shots))
    assert "| Analysis workers (cores) |" in text
    jobs = [_job("live", [900, 200, 210]), _job("offline", [800, 100, 110])]
    for tables in (_tables(text), _tables(_compare_text(jobs))):
        assert len(tables) >= 2
        for cells in tables:
            assert len(cells) >= 3 and len(set(cells)) == 1, cells


def test_the_slow_wedge_shots_are_a_group_that_does_not_count_for_the_target() -> None:
    shots = [
        _shot(1, set_name="full-driver", club="DR", speed=60.0, total_ms=1500),
        _shot(2, set_name="full-driver", club="DR", speed=70.0, total_ms=1900),
        _shot(1, club="PW", speed=40.0, total_ms=1200),
        _shot(2, club="LW", speed=19.0, total_ms=3500),  # a slow wedge shot above the target
        _shot(3, club="SW", speed=20.0, total_ms=1800),  # a slow wedge shot below the target
    ]
    report = _report(shots)
    groups = report["groups"]
    assert list(groups) == ["full-driver", "full-wedges", lt.SLOW_GROUP]  # the slow group last
    assert [groups[n]["shots"] for n in groups] == [2, 1, 2]
    assert groups["full-driver"]["verdict"] == "PASS"
    assert groups["full-wedges"]["verdict"] == "PASS"
    assert groups[lt.SLOW_GROUP]["verdict"] == "ABOVE TARGET"
    assert groups[lt.SLOW_GROUP]["above_target"] == 1
    assert groups[lt.SLOW_GROUP]["total"] == {
        "n": 2,
        "median_ms": 2650.0,
        "p90_ms": 3330.0,
        "largest_ms": 3500.0,
    }
    assert report["verdict"] == "PASS"  # the slow wedge shots do not count
    text = lt.markdown(report)
    assert "- Result: **PASS**" in text
    assert (
        f"| {lt.SLOW_GROUP} | plain | 2 | ok 2 | 0 | 2.65 | 3.33 | 3.50 | 1 "
        "| ABOVE TARGET (not counted) |" in text
    )
    assert "## Shots at 2 s or more: 1 of 5" in text


def test_a_shot_of_another_group_above_the_target_gives_above_target() -> None:
    shots = [
        _shot(1, set_name="full-driver", club="DR", speed=60.0, total_ms=1500),
        _shot(2, set_name="full-driver", club="DR", speed=70.0, total_ms=2000),  # the limit
        _shot(1, club="PW", speed=40.0, total_ms=1200),
    ]
    report = _report(shots)
    assert report["groups"]["full-driver"]["verdict"] == "ABOVE TARGET"
    assert report["groups"]["full-driver"]["above_target"] == 1
    assert report["groups"]["full-wedges"]["verdict"] == "PASS"
    assert report["verdict"] == "ABOVE TARGET"
    assert _report(shots, target_s=2.5)["verdict"] == "PASS"


def test_a_shot_without_a_result_does_not_pass() -> None:
    shots = [_shot(1, total_ms=1200), _shot(2, total_ms=None)]
    report = _report(shots)
    group = report["groups"]["full-wedges"]
    assert (group["shots"], group["measured"], group["no_shot_data"]) == (2, 1, 1)
    assert group["results"] == {"no result": 1, "ok": 1}
    assert group["verdict"] == lt.WITHOUT_DATA and report["verdict"] == lt.WITHOUT_DATA
    assert lt.exit_code(report) == 1
    text = lt.markdown(report)
    assert "- Result: **SHOTS WITHOUT SHOT DATA**" in text
    assert "**1 of 2 shots have no shot data**" in text
    assert "## Shots without shot data: 1 of 2" in text
    assert (
        "| full-wedges | full-wedges-0.50m-study | 2 | PW | - | no result event | - | - | - |"
        in text
    )
    alone = _report([_shot(1, total_ms=None)])
    assert alone["verdict"] == lt.NO_DATA and lt.exit_code(alone) == 1


def _failed(number: int, total_ms: int = 60, **kwargs: Any) -> lt.ShotTimes:
    """A shot whose analysis failed fast (for example a played shot that the app halted)."""
    shot = _shot(number, total_ms=total_ms, duration_ms=5, **kwargs)
    shot.submit_ns = shot.event_ns - 3 * MS  # type: ignore[operator]
    shot.result = "failed"
    shot.error = "No camera has a ball image: a: no ball image; b: no ball image"
    shot.halt = "stop, before the first flash"
    return shot


def test_a_fast_failed_analysis_is_not_shot_data_and_never_passes() -> None:
    """Review R1: each analysis failed in 0.06 s (the app did not arm): not PASS, exit 1."""
    shots = [
        _failed(1, set_name="full-driver", club="DR", speed=None),
        _failed(2, set_name="full-driver", club="DR", speed=None),
        _failed(1, club="PW", speed=None),
    ]
    report = _report(shots)
    assert [g["verdict"] for g in report["groups"].values()] == [lt.NO_DATA, lt.NO_DATA]
    assert report["verdict"] == lt.NO_DATA == "NO SHOT DATA"
    assert lt.exit_code(report) == 1
    group = report["groups"]["full-driver"]
    assert (group["shots"], group["shot_data"], group["no_shot_data"]) == (2, 0, 2)
    assert group["measured"] == 0 and group["total"] is None and group["above_target"] == 0
    assert [r["shot_data"] for r in report["shots"]] == [False, False, False]
    text = lt.markdown(report)
    assert "PASS**" not in text and "| PASS |" not in text
    assert "- Result: **NO SHOT DATA**" in text and "**3 of 3 shots have no shot data**" in text
    assert "## Shots without shot data: 3 of 3" in text
    assert 'The app halted 3 of these shots (column "Halt"' in text
    assert "less than 2 GB free on the disk of the output folder" in text
    assert (
        "| full-driver | full-driver-0.50m-study | 2 | DR | failed | the analysis failed "
        "| stop, before the first flash | 0.06 "
        "| No camera has a ball image: a: no ball image; b: no ball image |" in text
    )
    for word in (lt.PASS, lt.ABOVE_TARGET, lt.WITHOUT_DATA, lt.NO_DATA, lt.NO_COUNTED):
        assert f"`{word}`: " in text  # the legend of the result words


def test_a_mix_of_shots_with_and_without_shot_data() -> None:
    """Review R1 and R5: one list of the shots without shot data, each with its reason."""
    not_written = _shot(3, set_name="full-driver", club="DR", speed=60.0, total_ms=900)
    not_written.result = lt.NOT_WRITTEN
    not_written.error = "record 3: the live analysis result was not written: " + "x" * 300
    partial = _shot(4, set_name="full-driver", club="DR", speed=60.0, total_ms=1100)
    partial.result = "partial"
    shots = [
        _shot(1, set_name="full-driver", club="DR", speed=60.0, total_ms=1500),
        _failed(2, set_name="full-driver", club="DR", speed=None),
        not_written,
        partial,
        _shot(1, club="PW", speed=40.0, total_ms=1200),
        _failed(2, club="LW", speed=19.0),  # the truth speed: a slow wedge shot that failed
    ]
    report = _report(shots)
    groups = report["groups"]
    driver = groups["full-driver"]
    assert (driver["shots"], driver["shot_data"], driver["no_shot_data"]) == (4, 2, 2)
    assert driver["results"] == {"failed": 1, "not written": 1, "ok": 1, "partial": 1}
    assert driver["verdict"] == lt.WITHOUT_DATA
    # The times of a group are those of its shots with shot data: the fast failed shot and
    # the shot without a written result are not in the median.
    assert driver["total"] == {"n": 2, "median_ms": 1300.0, "p90_ms": 1460.0, "largest_ms": 1500.0}
    assert groups["full-wedges"]["verdict"] == lt.PASS
    assert groups[lt.SLOW_GROUP]["verdict"] == lt.NO_DATA
    assert report["verdict"] == lt.WITHOUT_DATA and lt.exit_code(report) == 1
    assert report["shot_data"] == {"shots": 6, "without": 3, "without_slow_group": 1}
    text = lt.markdown(report)
    assert f'**3 of 6 shots have no shot data** (1 of them in the group "{lt.SLOW_GROUP}")' in text
    assert "## Shots without shot data: 3 of 6" in text
    assert "| 3 | DR | not written | the result was not written | - | 0.90 | record 3: " in text
    assert f"| {lt.SLOW_GROUP} | full-wedges-0.50m-study | 2 | LW | failed |" in text
    rows = {(r["group"], r["record"]): r for r in report["shots"]}
    assert rows[("full-driver", 3)]["no_data_reason"] == "the result was not written"
    assert len(rows[("full-driver", 3)]["error"]) == lt.ERROR_TEXT_MAX  # shortened
    assert rows[("full-driver", 4)]["shot_data"] is True

    # A failed analysis only in the slow group: the time result stays, the summary shows it,
    # and the exit code is that of the shots that count.
    slow_only = _report(
        [_shot(1, club="PW", speed=40.0, total_ms=1200), _failed(2, club="LW", speed=19.0)]
    )
    assert slow_only["verdict"] == lt.PASS and lt.exit_code(slow_only) == 0
    assert (
        f"- Result: **PASS** (target: the shot data less than 2 s after the impact; the group "
        f'"{lt.SLOW_GROUP}" is shown apart and does not count for the time). **1 of 2 shots have '
        f'no shot data** (1 of them in the group "{lt.SLOW_GROUP}")' in lt.markdown(slow_only)
    )
    # Only slow wedge shots: no shot counts.
    none_counted = _report([_shot(2, club="LW", speed=19.0, total_ms=1200)])
    assert none_counted["verdict"] == lt.NO_COUNTED and lt.exit_code(none_counted) == 1


def test_the_tool_stops_before_the_run_if_the_disk_of_the_output_has_too_little_space(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review R1: below the limit of the app (``NO_ARM_FREE_BYTES``) the app does not arm,
    and each played shot would have no shot data. The tool stops before the render."""
    from flopshot.storage import disk

    asked: list[Path] = []
    free = disk.NO_ARM_FREE_BYTES - 1

    def usage(path: Any) -> disk.Usage:
        asked.append(Path(path))
        return disk.Usage(100 * disk.GB, 100 * disk.GB - free, free)

    monkeypatch.setattr("shutil.disk_usage", usage)
    cache, output = tmp_path / "sets", tmp_path / "out" / "run"
    args = ["--size", "ci", "--set", "full-driver:1", "--distance", "0.6", "--workers", "1"]
    assert lt.main([*args, "--sets", str(cache), "--output", str(output)]) == 1
    said = capsys.readouterr().out
    assert "ERROR   the disk of the output folder has 2.0 GB free." in said
    assert "The app does not arm the strobe with less than 2 GB" in said
    assert "--output" in said and str(tmp_path) not in said
    assert asked == [tmp_path]  # the nearest folder of the output folder that exists
    assert not cache.exists() and not (tmp_path / "out").exists()  # no render and no play
    # Exactly the limit is sufficient, as in the app.
    lt.check_output_disk(output, lambda _p: disk.Usage(4 * free, 0, disk.NO_ARM_FREE_BYTES))
    with pytest.raises(lt.LiveTimeError, match="0.5 GB free"):
        lt.check_output_disk(output, lambda _p: disk.Usage(4 * free, 0, disk.GB // 2))


def _at(total_ns: int, number: int = 1) -> lt.ShotTimes:
    shot = _shot(number, set_name="full-driver", club="DR", speed=60.0, total_ms=1000)
    shot.event_ns = shot.impact_ns + total_ns
    return shot


def test_the_target_is_compared_with_the_time_that_is_not_rounded() -> None:
    """Review R6 (c): 1999.9996 ms is less than 2 s; exactly 2.000 s is "2 s or more". The
    group count and the list of the markdown report use the same comparison."""
    assert lt.at_or_above_target(1_999_999_600, 2.0) is False
    assert lt.at_or_above_target(2_000_000_000, 2.0) is True
    assert lt.at_or_above_target(2_000_000_001, 2.0) is True
    assert lt.at_or_above_target(None, 2.0) is False
    below = _report([_at(1_999_999_600), _at(1_999_999_999, 2)])
    assert [r["total_ms"] for r in below["shots"]] == [2000.0, 2000.0]  # the rounded value
    assert [r["above_target"] for r in below["shots"]] == [False, False]
    assert below["groups"]["full-driver"]["above_target"] == 0
    assert below["verdict"] == lt.PASS
    text = lt.markdown(below)
    assert "## Shots at 2 s or more: 0 of 2\n\nNone." in text
    assert "| full-driver | plain | 2 | ok 2 | 0 | 2.00 | 2.00 | 2.00 | 0 | PASS |" in text
    limit = _report([_at(1_999_999_600), _at(2_000_000_000, 2)])
    assert limit["groups"]["full-driver"]["above_target"] == 1
    assert limit["verdict"] == lt.ABOVE_TARGET and lt.exit_code(limit) == 0
    text = lt.markdown(limit)
    assert "## Shots at 2 s or more: 1 of 2\n\n| Group |" in text
    listed = text.split("## Shots at 2 s or more")[1].split("## ")[0]
    assert "| full-driver-0.50m-study | 2 | DR |" in listed
    assert "| full-driver-0.50m-study | 1 | DR |" not in listed
    assert "| full-driver | plain | 2 | ok 2 | 0 | 2.00 | 2.00 | 2.00 | 1 | ABOVE TARGET |" in text


def test_the_report_has_each_part(tmp_path: Path) -> None:
    shots = [
        _shot(1, set_name="full-driver", club="DR", speed=60.0, total_ms=1500),
        _shot(1, club="PW", speed=40.0, total_ms=1200),
        _shot(2, club="LW", speed=19.0, total_ms=3500),
    ]
    shots[2].jobs_before = 1
    report = _report(shots, load_percent=42.5, options={"every_s": 8.0})
    paths = lt.write_report(report, tmp_path / "out")
    assert {p.name for p in paths.values()} == {lt.REPORT_MD, lt.REPORT_JSON, lt.REPORT_CSV}
    text = paths["md"].read_text(encoding="utf-8")
    for part in (
        "# Time test of the live analysis (issue #93)",
        "- Result: **PASS**",
        "- Computer: ",
        " cores, ",
        "- Load of all the processor cores during the run (this tool and all other programs): "
        "42.5 %.",
        "- Other programs: OpenGolfSim runs.",
        "- OpenGolfSim output of the app during the measure: off (nothing sent).",
        "- Commit: ",
        "analysis_version 0.6.0, detector_version 1.5.0",
        "`time.perf_counter_ns()`",
        "A shot has shot data only if the result word of its analysis is `ok` or `partial`.",
        "Result words. `PASS`: each shot has its shot data less than 2 s after the impact.",
        # Review R3 and S2: the real controller adds time to stage 1 (median here: 140 ms).
        '**Not in the time.** Stage 1 "capture" is the simulated controller, not the firmware: '
        "its median in this run is 0.14 s. With the real controller the time from the impact "
        "to the `shot_end` record is estimated at 0.2 s to 0.5 s (capture app design, section "
        "7.1). Thus the total with the board is probably 0.06 s to 0.36 s longer than the "
        "total of this report. Task V12-T6 measures it.",
        "The user interface reads its events each 30 ms, then it draws: not in the time.",
        "the user interface in the same process as the analysis thread",
        "the tee watcher (the played records have no watch frames)",
        "a real session uses the stored camera calibration and the session calibration",
        "the wait for the movement check of each shot",
        f'Rule of the group "{lt.SLOW_GROUP}": the club of the source record is a wedge',
        "## Sessions",
        "| full-wedges-0.50m-study | plain | 3 of 3 | 1280 x 800 | 30 | 40 | 0.5 | - |",
        "## Groups",
        "### full-driver: the stages (ms; n = 1)",
        "### full-wedges: the stages (ms; n = 1)",
        f"### {lt.SLOW_GROUP}: the stages (ms; n = 1)",
        "| 5 analysis: calculation (duration_ms) | 600 | 600 | 600 |",
        "| **Total: impact to shot data** | **3500** | **3500** | **3500** |",
        "## Shots at 2 s or more: 1 of 3",
        "## Wait for the analysis of the shot before",
        "1 of 3 shots were written while an analysis ran or waited",
        "in a new Python process on this computer that took 0.3 s",
        "Check with the files: `created_utc` minus `times.impact_utc`",
        "the difference is 0.4 ms (median) and 0.4 ms (largest) in 3 shots",
        "## Warnings and errors of the app",
        "- warning analysis: an example warning",
        "## All shots",
    ):
        assert part in text, part
    for stage in lt.STAGES:
        assert f" {stage}: {lt.STAGE_TEXT[stage]} |" in text
    data = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert data["format"] == lt.FORMAT and data["format_version"] == lt.FORMAT_VERSION
    assert data["target_s"] == 2.0 and data["ui_drain_ms"] == 30
    assert data["note"] == "OpenGolfSim runs" and data["opengolfsim_output"] is False
    assert set(data["computer"]) == {"processor", "cores", "memory_gb", "system", "python"}
    assert data["options"] == {"every_s": 8.0}
    assert data["real_controller"] == {
        "capture_s": [0.2, 0.5],
        "sim_capture_median_ms": 140.0,
        "longer_s": [0.06, 0.36],
    }
    assert data["stopped"] is None and "The run was stopped" not in text
    assert len(data["shots"]) == 3
    with paths["csv"].open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["group"] for r in rows] == ["full-driver", "full-wedges", lt.SLOW_GROUP]
    assert set(rows[0]) == set(data["shots"][0])
    assert rows[2]["total_ms"] == "3500.0" and rows[2]["club"] == "LW"


def test_the_time_of_the_real_controller_comes_from_stage_1_of_the_run() -> None:
    """Review R3: the difference is computed from the measured median of stage 1."""
    slow_sim = _shot(1, total_ms=1200)
    slow_sim.complete_ns = slow_sim.impact_ns + 150 * MS  # stage 1: 150 ms (written: 160 ms)
    report = _report([slow_sim])
    assert report["real_controller"]["sim_capture_median_ms"] == 150.0
    assert report["real_controller"]["longer_s"] == [0.05, 0.35]
    assert "probably 0.05 s to 0.35 s longer than the total of this report" in lt.markdown(report)
    none = _report([_shot(1, total_ms=None)])  # no measured stage 1: no difference
    assert none["real_controller"]["longer_s"] is None
    assert "longer than the total" not in lt.markdown(none)
    # The estimate is that of the capture app design, section 7.1.
    design = Path(__file__).resolve().parents[2] / "docs" / "capture-app-design.md"
    low, high = lt.REAL_CAPTURE_S
    assert f"| Impact to `shot_end` record | {low:g} s to {high:g} s |" in design.read_text("utf-8")


def test_the_load_of_the_computer_comes_from_two_readings() -> None:
    assert lt.cpu_load_percent((100.0, 1000.0), (150.0, 1200.0)) == 75.0
    assert lt.cpu_load_percent((100.0, 1000.0), (300.0, 1200.0)) == 0.0
    assert lt.cpu_load_percent(None, (1.0, 2.0)) is None
    assert lt.cpu_load_percent((1.0, 2.0), (1.0, 2.0)) is None
    now = lt.cpu_times()
    assert now is None or (0.0 <= now[0] <= now[1])


# ---------------------------------------------------------------- a real run (size ci)


@dataclass
class Run:
    code: int
    cache: Path
    output: Path
    report: dict[str, Any]
    text: str
    connects: list[tuple[str, int]] = field(default_factory=list)
    #: The number of calls of the spin step (``pipeline.measure_spin``) in the run.
    spin_calls: list[int] = field(default_factory=list)


def _record_connects(patch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """Each address that a socket of this process connects to."""
    connects: list[tuple[str, int]] = []
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def connect(self: socket.socket, address: Any) -> Any:
        connects.append((str(address[0]), int(address[1])))
        return real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> Any:
        connects.append((str(address[0]), int(address[1])))
        return real_connect_ex(self, address)

    patch.setattr(socket.socket, "connect", connect)
    patch.setattr(socket.socket, "connect_ex", connect_ex)
    return connects


def _read(output: Path) -> tuple[dict[str, Any], str]:
    report = json.loads((output / lt.REPORT_JSON).read_text(encoding="utf-8"))
    return report, (output / lt.REPORT_MD).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Run]:
    """One run of the tool: 2 driver shots and 2 wedge shots of the size ``ci`` at 0.6 m.
    With the speed limit 30 m/s the second wedge shot (GW, 28.0 m/s) is a slow wedge shot."""
    root = tmp_path_factory.mktemp("livetime")
    cache, output = root / "sets", root / "out"
    args = ["--size", "ci", "--set", "full-driver", "--set", "full-wedges", "--count", "2"]
    args += ["--distance", "0.6", "--every", "1", "--slow-speed", "30", "--workers", "1"]
    args += ["--sets", str(cache), "--output", str(output), "--note", "a test"]
    with pytest.MonkeyPatch.context() as patch:
        connects = _record_connects(patch)
        code = lt.main(args)
    report, text = _read(output)
    yield Run(code, cache, output, report, text, connects)


def test_the_run_measures_each_stage_of_each_played_shot_in_sequence(run: Run) -> None:
    assert run.code == 0
    rows = run.report["shots"]
    assert [(r["set"], r["record"]) for r in rows] == [
        ("full-driver", 1),
        ("full-driver", 2),
        ("full-wedges", 1),
        ("full-wedges", 2),
    ]
    marks = ("complete", "written", "job", "calculation_end", "file", "event")
    for r in rows:
        assert r["result"] in ("ok", "partial", "failed")
        assert r["verdict"] == "pass" and r["distance_m"] == 0.6
        assert r["flashes"] == 8 and r["flash_interval_us"] == 1750  # the profile study
        assert r["impact_from"] == "launch_us"  # these sets have no contact phase
        # The sequence of the times after the impact.
        at = [0.0, *(r[f"{name}_at_ms"] for name in marks)]
        assert all(b >= a for a, b in zip(at, at[1:], strict=False)), at
        assert r["shot_record_at_ms"] <= r["complete_at_ms"]
        # Each stage, and their sum.
        stages = [r[f"{name}_ms"] for name in lt.STAGES]
        assert all(v >= 0.0 for v in stages), stages
        assert sum(stages) == pytest.approx(r["total_ms"], abs=0.01)
        assert r["total_ms"] == r["event_at_ms"]
        # The calculation is times.duration_ms (rounded to 1 ms), and it is in the total.
        assert isinstance(r["duration_ms"], int) and r["duration_ms"] > 0
        assert r["analysis_ms"] == pytest.approx(r["duration_ms"], abs=1.0)
        assert r["total_ms"] >= r["duration_ms"] - 1.0
    assert [r["first_of_session"] for r in rows] == [True, False, True, False]


def test_the_impact_of_the_tool_is_the_impact_of_the_file(run: Run) -> None:
    """``created_utc`` minus ``times.impact_utc`` of ``analysis.json`` against the time from
    the impact to the end of the calculation of the tool. An impact of the tool that is 100 ms
    early or late fails this test.

    The limit of 25 ms is not a time limit of the computer. The two sides are the same two
    moments: the impact (the file: found in the images, in the clock of the controller; the
    tool: the truth, in the same clock) and the end of the calculation (the file: the UTC
    clock; the tool: the counter, read a few lines later in the same thread). A load on the
    computer moves the two sides together. Only a pause of the analysis thread between the
    two reads of the end makes a difference (the full-size runs of the review: 2.4 ms at
    most), and the median of the shots ignores one such pause."""
    rows = [r for r in run.report["shots"] if r["file_created_minus_impact_utc_ms"] is not None]
    # The fast driver shots have no impact time since analysis 0.19.0: one picture has all the
    # flashes, and a launch one flash period later gives the same images.
    assert [r["set"] for r in rows] == ["full-wedges", "full-wedges"]
    signed = [r["file_created_minus_impact_utc_ms"] - r["calculation_end_at_ms"] for r in rows]
    assert abs(lt.percentile(signed, 50)) < 25.0, signed


def test_the_run_puts_the_slow_wedge_shot_in_its_group(run: Run) -> None:
    rows = run.report["shots"]
    assert [r["club"] for r in rows] == ["DR", "DR", "PW", "GW"]
    assert [r["group"] for r in rows] == [
        "full-driver",
        "full-driver",
        "full-wedges",
        lt.SLOW_GROUP,
    ]
    assert rows[3]["ball_speed_mps"] == pytest.approx(28.0, abs=0.5)
    assert rows[3]["speed_from"] in ("analysis", "truth")
    groups = run.report["groups"]
    assert list(groups) == ["full-driver", "full-wedges", lt.SLOW_GROUP]
    assert [groups[n]["shots"] for n in groups] == [2, 1, 1]
    assert run.report["slow_group"]["slow_speed_mps"] == 30.0
    assert "is below 30 m/s (the option --slow-speed)" in run.text
    # The result word of the report is a word of the three verdicts: no assert on the time.
    assert run.report["verdict"] in ("PASS", "ABOVE TARGET")


def test_the_run_writes_the_report_and_keeps_the_played_sessions(run: Run) -> None:
    for name in (lt.REPORT_MD, lt.REPORT_JSON, lt.REPORT_CSV):
        assert (run.output / name).is_file()
    assert "## All shots" in run.text and "- Other programs: a test." in run.text
    assert [s["session"] for s in run.report["sessions"]] == [
        "full-driver-0.60m-study",
        "full-wedges-0.60m-study",
    ]
    for s in run.report["sessions"]:
        assert (s["played"], s["records"], s["width"], s["height"]) == (2, 2, 320, 200)
        assert s["end_errors"] == []
    assert run.report["versions"]["calibration_id"] == ["synthetic"]
    # No new field and no format change: each live result obeys the check of the format, and
    # the report has its duration_ms.
    files = sorted((run.output / "played").glob("*/records/*_shot/analysis.json"))
    assert len(files) == 4
    durations = []
    for path in files:
        obj = json.loads(path.read_text(encoding="utf-8"))
        assert check_analysis_object(obj) == [] and obj["origin"] == "live"
        durations.append(obj["times"]["duration_ms"])
    assert sorted(durations) == sorted(r["duration_ms"] for r in run.report["shots"])


def test_the_report_has_no_folder_of_the_computer(run: Run) -> None:
    for text in (run.text, json.dumps(run.report), (run.output / lt.REPORT_CSV).read_text("utf-8")):
        assert str(run.output) not in text and str(run.cache) not in text
        assert str(Path.home()) not in text


def test_the_run_connects_only_to_its_simulated_controller(run: Run) -> None:
    assert run.report["opengolfsim_output"] is False
    assert "OpenGolfSim output of the app during the measure: off (nothing sent)." in run.text
    assert run.connects  # the link to the simulated controller is a TCP connection
    assert {host for host, _ in run.connects} == {"127.0.0.1"}
    ports = {port for _, port in run.connects}
    assert lt.OPENGOLFSIM_PORT not in ports
    assert len(ports) == 2  # one simulated controller for each played session


def test_the_sets_are_not_rendered_again(run: Run) -> None:
    said: list[str] = []
    sources = lt.make_sets(
        run.cache,
        [("full-driver", 2), ("full-wedges", 2)],
        distances=[0.6],
        profile="study",
        size="ci",
        workers=1,
        say=said.append,
    )
    assert said == [
        "full-driver-0.60m-study: 2 shots, from the folder of the sets.",
        "full-wedges-0.60m-study: 2 shots, from the folder of the sets.",
    ]
    assert [(s.set_name, s.distance_m) for s in sources] == [
        ("full-driver", 0.6),
        ("full-wedges", 0.6),
    ]
    found = lt.find_sessions([run.cache])
    assert sorted(s.folder for s in found) == sorted(s.folder for s in sources)
    with pytest.raises(lt.LiveTimeError):
        lt.find_sessions([run.cache / "ci-2" / "study" / "full-irons"])
    with pytest.raises(lt.LiveTimeError):
        lt.make_sets(
            run.cache,
            [("no-set", 2)],
            distances=[0.6],
            profile="study",
            size="ci",
            workers=1,
            say=said.append,
        )


# ---------------------------------------------------------------- a run that is stopped


@pytest.fixture(scope="module")
def marked_run(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Run]:
    """Issue #306: one run of the tool with a marked set (3 shots of ``spin-placed``, size
    ``ci``, 0.6 m) and a plain set (1 driver shot)."""
    root = tmp_path_factory.mktemp("livetime-marked")
    cache, output = root / "sets", root / "out"
    args = ["--size", "ci", "--set", "spin-placed:3", "--set", "full-driver:1"]
    args += ["--distance", "0.6", "--every", "1", "--workers", "1", "--profile", "measured"]
    args += ["--sets", str(cache), "--output", str(output)]
    from flopshot.analysis import pipeline

    real = pipeline.measure_spin
    spin_calls: list[int] = []

    def counted(*call_args: Any, **kwargs: Any) -> Any:
        spin_calls.append(1)
        return real(*call_args, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        connects = _record_connects(patch)
        patch.setattr(pipeline, "measure_spin", counted)
        code = lt.main(args)
    report, text = _read(output)
    yield Run(code, cache, output, report, text, connects, spin_calls)


def test_a_marked_set_is_played_with_the_ball_and_club_labels(marked_run: Run) -> None:
    """The played records of a marked session have the ball label of the source and the club
    of their source record; the records of a plain session have no labels, as before."""
    run = marked_run
    assert run.code == 0
    rows = run.report["shots"]
    assert [(r["set"], r["ball"]) for r in rows] == [
        ("spin-placed", "marked"),
        ("spin-placed", "marked"),
        ("spin-placed", "marked"),
        ("full-driver", "plain"),
    ]
    for folder in sorted((run.output / "played").iterdir()):
        for rec in sorted((folder / "records").glob("*_shot")):
            labels = json.loads((rec / "labels.json").read_text(encoding="utf-8"))
            if "spin-placed" in folder.name:
                assert labels["ball"] == "marked"
                assert labels["club"] is not None
            else:
                assert labels.get("ball") is None and labels.get("club") is None
    # The club of each played record is the club of its source record.
    marked = [r for r in rows if r["ball"] == "marked"]
    played = sorted((run.output / "played").glob("*spin-placed*/records/*_shot"))
    clubs = [json.loads((p / "labels.json").read_text("utf-8"))["club"] for p in played]
    assert clubs == [r["club"] for r in marked]


def test_a_marked_set_has_its_warm_up_and_its_own_group(marked_run: Run) -> None:
    run = marked_run
    sessions = {s["ball"]: s for s in run.report["sessions"]}
    assert set(sessions) == {"marked", "plain"}
    assert sessions["marked"]["spin_warm_up_s"] is not None  # the thread of the app ran
    assert sessions["plain"]["spin_warm_up_s"] is None  # a plain session has no warm-up
    assert run.report["spin_warm_up_s"] is not None and run.report["spin_warm_up_s"] > 0
    assert run.report["groups"]["spin-placed"]["ball"] == "marked"
    assert run.report["groups"]["full-driver"]["ball"] == "plain"
    assert "**A marked ball (issue #306).**" in run.text
    assert "| spin-placed | marked |" in run.text
    # Each marked shot has its live result.
    files = sorted((run.output / "played").glob("*spin-placed*/records/*_shot/analysis.json"))
    assert len(files) == 3
    for path in files:
        obj = json.loads(path.read_text(encoding="utf-8"))
        assert check_analysis_object(obj) == [] and obj["origin"] == "live"
    # The live analysis ran the spin step (``measure_spin``) for each marked shot and not for
    # the plain shot. At the size ci the step can give no measured spin (then the spin model
    # gives the spin): this checks that the step ran, not its result.
    assert len(run.spin_calls) == 3


def test_the_club_feeder_sets_the_club_of_the_next_record() -> None:
    """``ClubFeeder``: at the start of shot k the club of record k + 1; nothing after the last
    record, for an unknown shot or for a shot without an id."""
    from flopshot.core import commands as cmd
    from flopshot.core import outputs as out

    records = [SimpleNamespace(number=n) for n in (1, 2, 3)]
    played = {10: SimpleNamespace(source=records[0]), 11: SimpleNamespace(source=records[2])}
    player = SimpleNamespace(
        source=SimpleNamespace(records=records), played_shot=lambda sid: played.get(sid)
    )
    sent: list[Any] = []
    feeder = lt.ClubFeeder(player, ["7i", "PW", None])
    feeder.bind(SimpleNamespace(command=sent.append))
    feeder(out.ShotStarted(0, 1, 10))  # record 1: the club of record 2
    feeder(out.ShotStarted(0, 2, 11))  # record 3: the last record
    feeder(out.ShotStarted(0, 3, 12))  # not a played shot
    feeder(out.ShotStarted(0, 4, None))
    assert sent == [cmd.SetCurrent("club", "PW")]


def _wait_for_threads(before: set[threading.Thread]) -> list[threading.Thread]:
    """The threads that are not in ``before`` and still run (after a wait: not a time limit of
    the computer, the threads end after ``app.end()``)."""
    limit = time.monotonic() + 30.0
    while True:
        more = [t for t in threading.enumerate() if t not in before and t.is_alive()]
        if not more or time.monotonic() > limit:
            return more
        time.sleep(0.05)


# The longest time that the test below holds the records after the first one. The stop comes
# right after the first shot, thus a normal run never gets to this limit. It is only the time
# after which a run that a fault did not stop continues and fails at an assertion.
STOP_HOLD_S = 30.0


@pytest.mark.parametrize("cause", ["error", "ctrl_c"])
def test_a_stopped_run_keeps_the_shots_that_were_measured(
    cause: str,
    run: Run,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Review R2 and S1: an error or Ctrl+C in a session after the first shot. The report has
    the measured shot and the line of the stop, the session of the app is ended, the tool
    exits with 1, and the report has no folder of the computer (the error text has two)."""
    output = tmp_path / "out"
    shot_line = lt._shot_line
    raised: list[int] = []

    def stop_at_the_first_line(shot: lt.ShotTimes) -> str:
        if not raised:
            raised.append(shot.number)
            if cause == "ctrl_c":
                raise KeyboardInterrupt  # as Ctrl+C in the main thread, without a signal
            raise OSError(f"cannot write {output / 'played' / 'x' / 'link.log'} ({Path.home()})")
        return shot_line(shot)

    monkeypatch.setattr(lt, "_shot_line", stop_at_the_first_line)
    # The player of the first session holds the records after the first one. Without this,
    # the second shot (due 1 s after the first) can start before the stop on a slow computer:
    # the session end then completes it, and 2 shots are measured. The stop comes after the
    # first shot in each case. The hold applies only to the first player, and it ends
    # STOP_HOLD_S after the first call: then the original `due` decides. Thus a fault that
    # does not end the run at the stop makes the test fail at an assertion, not hang
    # (without `due`, `player.done` is never set and the session does not end).
    from flopshot.sim.play import SessionPlayer

    due = SessionPlayer.due
    held: list[tuple[SessionPlayer, float]] = []  # (the first player, the end of the hold)

    def due_with_hold(self: SessionPlayer, now_us: int) -> bool:
        if not held:
            held.append((self, time.monotonic() + STOP_HOLD_S))
        player, until = held[0]
        if self is player and self.started > 0 and time.monotonic() < until:
            return False
        return due(self, now_us)

    monkeypatch.setattr(SessionPlayer, "due", due_with_hold)
    args = ["--size", "ci", "--set", "full-driver", "--set", "full-wedges", "--count", "2"]
    args += ["--distance", "0.6", "--every", "1", "--workers", "1"]
    args += ["--sets", str(run.cache), "--output", str(output)]
    threads = set(threading.enumerate())
    with pytest.MonkeyPatch.context() as patch:
        connects = _record_connects(patch)
        assert lt.main(args) == 1
    assert raised == [1]
    assert _wait_for_threads(threads) == []  # the app and the simulated controller ended
    assert len({port for _, port in connects}) == 1  # the second session was not played
    said = capsys.readouterr().out
    assert "Traceback" not in said
    assert "The run was stopped: 1 of 4 shots were measured." in said
    report, text = _read(output)
    reason = "Ctrl+C" if cause == "ctrl_c" else "error: OSError: cannot write <output>/played"
    assert report["stopped"]["reason"].startswith(reason)
    assert (report["stopped"]["measured"], report["stopped"]["planned"]) == (1, 4)
    assert f"- **The run was stopped before its end ({reason}" in text
    assert "1 of 4 shots of the run were measured" in text
    assert ("Ctrl+C: the run stops." in said) is (cause == "ctrl_c")
    assert ("ERROR   The run stopped: OSError: cannot write" in said) is (cause == "error")
    # The measured shot is in the report with each stage.
    measured = [r for r in report["shots"] if r["total_ms"] is not None]
    assert [(r["set"], r["record"]) for r in measured] == [("full-driver", 1)]
    assert all(measured[0][f"{name}_ms"] is not None for name in lt.STAGES)
    assert [s["session"] for s in report["sessions"]] == ["full-driver-0.60m-study"]
    assert report["sessions"][0]["stopped"] == report["stopped"]["reason"]
    # The session of the app was ended in the usual way.
    (played,) = (output / "played").iterdir()
    assert json.loads((played / "session.json").read_text("utf-8"))["end_utc"] is not None
    # No folder of the computer in the three files.
    for content in (text, json.dumps(report), (output / lt.REPORT_CSV).read_text("utf-8")):
        assert str(output) not in content and str(Path.home()) not in content
        assert str(tmp_path) not in content


def test_a_shot_in_flight_at_the_stop_is_measured_by_the_session_end(
    run: Run,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Finding F4 of the review of pull request 294 (issue #293): shot 2 is started when the
    run stops at the result line of shot 1, and its result comes after the stop. The session
    end of the app completes it: 2 of 4 shots are measured, both of the first session.

    The sequence does not depend on the speed of the computer. In the first session only:

    - the analysis of shot 1 waits until the app started shot 2, thus the stop (at the result
      line of shot 1) comes while shot 2 is in flight;
    - the analysis of shot 2 waits until the session end starts (``CaptureApp.end``), thus its
      result comes after the stop.

    The first session has 2 shots (``--count 2``). The two waits have one common limit: they
    end at the latest ``STOP_HOLD_S`` after the start of the test, thus a fault makes the
    test fail at an assertion, not hang.

    The output: the line of shot 1 raised the error that stops the run, and the tool does not
    give it again after the stop; the line of shot 2 comes one time, after the end."""
    from flopshot.core.analysis import LiveAnalysis
    from flopshot.core.app import CaptureApp

    output = tmp_path / "out"
    second_started = threading.Event()  # the app started shot 2 of the first session
    session_end = threading.Event()  # the session end of the first session started
    first: dict[str, Any] = {}  # the probe, the analysis and the player of the first session
    waited: list[tuple[int, bool]] = []  # (shot, the wait ended by its event)
    until = time.monotonic() + STOP_HOLD_S
    raised: list[int] = []
    lines: list[str] = []  # the lines of the shots that the tool got without an error
    shot_line = lt._shot_line

    def stop_at_the_first_line(shot: lt.ShotTimes) -> str:
        if not raised:
            raised.append(shot.number)
            raise OSError("cannot write the line of the shot")
        lines.append(shot_line(shot))
        return lines[-1]

    started = lt.Probe._started

    def probe_started(self: lt.Probe, event: Any, now: int) -> None:
        started(self, event, now)
        if first.setdefault("probe", self) is self and event.number == 2:
            second_started.set()

    one = LiveAnalysis._one

    def held_one(self: LiveAnalysis, job: Any) -> None:
        if first.setdefault("analysis", self) is self and job.number in (1, 2):
            event = second_started if job.number == 1 else session_end
            waited.append((job.number, event.wait(max(0.0, until - time.monotonic()))))
        one(self, job)

    end = CaptureApp.end

    def end_after_the_stop(self: CaptureApp, *args: Any, **kwargs: Any) -> Any:
        session_end.set()
        return end(self, *args, **kwargs)

    monkeypatch.setattr(lt, "_shot_line", stop_at_the_first_line)
    monkeypatch.setattr(lt.Probe, "_started", probe_started)
    monkeypatch.setattr(LiveAnalysis, "_one", held_one)
    monkeypatch.setattr(CaptureApp, "end", end_after_the_stop)
    args = ["--size", "ci", "--set", "full-driver", "--set", "full-wedges", "--count", "2"]
    args += ["--distance", "0.6", "--every", "1", "--workers", "1"]
    args += ["--sets", str(run.cache), "--output", str(output)]
    threads = set(threading.enumerate())
    with pytest.MonkeyPatch.context() as patch:
        connects = _record_connects(patch)
        assert lt.main(args) == 1
    assert raised == [1]
    # Shot 2 was in flight at the stop, and its analysis ran after the start of the end.
    assert waited == [(1, True), (2, True)]
    assert _wait_for_threads(threads) == []
    assert len({port for _, port in connects}) == 1  # the second session was not played
    said = capsys.readouterr().out
    assert "Traceback" not in said
    assert "The run was stopped: 2 of 4 shots were measured." in said
    # The line of shot 1 raised the error: the tool counted it as said and does not try it
    # again after the stop. The line of shot 2 comes after the end, one time.
    assert len(lines) == 1 and lines[0].startswith("  #0002 "), lines
    said_lines = said.splitlines()
    assert said_lines.count(lines[0]) == 1, said
    assert not [ln for ln in said_lines if ln.startswith("  #0001 ")], said
    report, text = _read(output)
    assert report["stopped"]["reason"].startswith("error: OSError: cannot write the line")
    stopped = report["stopped"]
    assert (stopped["measured"], stopped["started"], stopped["planned"]) == (2, 2, 4)
    assert "2 of 4 shots of the run were measured (2 shots were started)" in text
    # Both shots of the first session are measured, with each stage; no shot of the second.
    assert [(r["set"], r["record"]) for r in report["shots"]] == [
        ("full-driver", 1),
        ("full-driver", 2),
    ]
    for row in report["shots"]:
        assert row["total_ms"] is not None
        assert all(row[f"{name}_ms"] is not None for name in lt.STAGES)
    assert [s["session"] for s in report["sessions"]] == ["full-driver-0.60m-study"]


def test_a_stopped_run_lists_the_shots_that_have_no_measurement() -> None:
    shots = [_shot(1, total_ms=1200), _shot(2, total_ms=1300), _shot(3, total_ms=None)]
    report = _report(shots, stopped="Ctrl+C", planned=12)
    assert report["stopped"] == {"reason": "Ctrl+C", "measured": 2, "started": 3, "planned": 12}
    assert lt.exit_code(report) == 1
    text = lt.markdown(report)
    assert (
        "- **The run was stopped before its end (Ctrl+C).** 2 of 12 shots of the run were "
        "measured (3 shots were started). The result is for these shots only." in text
    )
    assert "## Shots without shot data: 1 of 3" in text
    assert "| 3 | PW | - | no result event |" in text
    # A complete run with the same shots without a problem: the exit code 0.
    assert lt.exit_code(_report(shots[:2])) == 0


@pytest.mark.parametrize("cause", ["error", "ctrl_c"])
def test_a_stopped_render_gives_one_line_and_no_traceback(
    cause: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review R2 and S3: Ctrl+C or an error of the render that is not a ``LiveTimeError``."""
    from concurrent.futures.process import BrokenProcessPool

    from flopshot.synth.sets import build

    def write_job(*_args: Any, **_kwargs: Any) -> Any:
        if cause == "ctrl_c":
            raise KeyboardInterrupt
        raise BrokenProcessPool("A process in the process pool was terminated\nabruptly")

    monkeypatch.setattr(build, "write_job", write_job)
    output = tmp_path / "out"
    args = ["--size", "ci", "--set", "full-driver:1", "--distance", "0.6", "--workers", "1"]
    assert lt.main([*args, "--sets", str(tmp_path / "sets"), "--output", str(output)]) == 1
    lines = capsys.readouterr().out.splitlines()
    # In a test process OpenCV can be loaded before the tool: that warning is not of the test.
    lines = [line for line in lines if not line.startswith("WARNING OpenCV")]
    assert lines[0] == "Render full-driver-0.60m-study: 1 shots ..."
    assert len(lines) == 2 and "Traceback" not in lines[1]
    if cause == "ctrl_c":
        assert lines[1].startswith("Ctrl+C: the render stopped. No shot was played: no report.")
    else:
        assert lines[1] == (
            "ERROR   The render stopped: BrokenProcessPool: A process in the process pool was "
            "terminated abruptly"
        )
    assert not output.exists()


def test_a_session_of_a_stopped_render_is_found_by_its_folder_name(
    run: Run, tmp_path: Path
) -> None:
    """Review R4: a session folder without its entry in the index (the render was stopped
    before the index was written). The folder name of a session has ``0-60m``, not
    ``0.60m``: the tool tells which folder to remove and makes no second folder."""
    from flopshot.synth.sets.build import INDEX_FILE

    cache = tmp_path / "sets"
    shutil.copytree(run.cache, cache)
    (cache / "ci-2" / INDEX_FILE).unlink()
    before = sorted(p.relative_to(cache).as_posix() for p in cache.rglob("session.json"))
    assert len(before) == 2
    said: list[str] = []
    with pytest.raises(lt.LiveTimeError) as error:
        lt.make_sets(
            cache,
            [("full-driver", 2)],
            distances=[0.6],
            profile="study",
            size="ci",
            workers=1,
            say=said.append,
        )
    text = str(error.value)
    assert "a session full-driver-0.60m-study that is not in its index" in text
    assert "Remove that session folder (in the folder of the sets: " in text
    (folder,) = [name for name in before if "full-driver" in name]
    assert Path(folder).parent.name.endswith("_full-driver-0-60m-study")
    assert f"sets: {Path(folder).parent.as_posix()}), then start again." in text
    assert str(tmp_path) not in text
    assert said == []  # nothing was rendered
    after = sorted(p.relative_to(cache).as_posix() for p in cache.rglob("session.json"))
    assert after == before  # no second session folder


# ---------------------------------------------------------------- no folder of the computer


def test_the_texts_of_the_app_in_the_report_have_no_folder_of_the_computer(
    tmp_path: Path,
) -> None:
    """Review S1: an error text of the app can have a full path. The output folder, the
    folder of the sets, the home folder and the temporary folder get short names."""
    output, cache, home = (
        tmp_path / "home" / "FlopShot" / "out",
        tmp_path / "sets",
        tmp_path / "home",
    )
    session = dict(SESSION)
    session["messages"] = [
        f"error storage: link.log: cannot write {output / 'played' / 'x' / 'link.log'}",
        f"warning analysis: read {cache / 'ci-2' / 'study'} and {home / 'Documents'}",
    ]
    session["end_errors"] = [f"the writer did not end: {output}"]
    failed = _failed(2)
    failed.error = f"OSError: cannot read {output / 'played' / 'x' / 'a.png'}"
    report = lt.build_report(
        [_shot(1, total_ms=1200), failed],
        [session],
        note="a note",
        stopped=f"error: OSError: {output / 'played'}",
        planned=2,
        folders={"<output>": output, "<sets>": cache, "<home>": home, "<none>": None},
    )
    paths = lt.write_report(report, tmp_path / "report")
    for path in paths.values():
        content = path.read_text(encoding="utf-8")
        assert str(tmp_path) not in content and "FlopShot" not in content, path.name
    text = paths["md"].read_text(encoding="utf-8")
    assert "- error storage: link.log: cannot write <output>/played/x/link.log" in text
    assert "- warning analysis: read <sets>/ci-2/study and <home>/Documents" in text
    assert "- the writer did not end: <output>" in text
    assert "| OSError: cannot read <output>/played/x/a.png |" in text
    assert "(error: OSError: <output>/played)" in text
    rows = list(csv.DictReader(paths["csv"].open(encoding="utf-8", newline="")))
    assert rows[1]["error"] == "OSError: cannot read <output>/played/x/a.png"


def test_a_folder_is_found_with_each_path_separator() -> None:
    r"""Review S1: a Windows folder in a text, with ``\``, with ``/`` and as in a ``repr``. The
    rest of the path after the folder gets ``/``: the report texts are the same on each
    system. The texts here are fixed (no ``Path``): the test is the same on each system."""
    home = "C:\\Users\\Some Name"
    patterns = lt.folder_names({"<output>": home + "\\FlopShot\\live-time\\run", "<home>": home})

    def hide(text: str) -> str:
        return lt.hide_folders(text, patterns)

    assert hide(
        "write C:\\Users\\Some Name\\FlopShot\\live-time\\run\\played\\x\\link.log now"
    ) == ("write <output>/played/x/link.log now")
    assert hide("C:/Users/Some Name/FlopShot/live-time/run/played") == "<output>/played"
    assert hide("'C:\\\\Users\\\\Some Name\\\\Documents\\\\a.txt'") == "'<home>/Documents/a.txt'"
    assert hide("(C:\\Users\\Some Name)") == "(<home>)"
    assert hide("C:\\Users\\Some Name\\a, C:\\Users\\Some Name\\b") == "<home>/a, <home>/b"
    # A text without the folder does not change, also with a path separator.
    for text in ("no folder", "records\\0001_shot\\a.png", "D:\\Data\\x", "a/b \\ c", ""):
        assert hide(text) == text
    # Another folder whose name starts with the name of the folder is not the folder.
    assert hide("C:\\Users\\Some Name2\\x") == "C:\\Users\\Some Name2\\x"
    assert lt.hide_folders({"a": ["C:/Users/Some Name/x", 3, None]}, patterns) == {
        "a": ["<home>/x", 3, None]
    }
    posix = lt.folder_names({"<home>": "/home/someone", "<output>": "/home/someone/out"})
    assert lt.hide_folders("cannot write /home/someone/out/played/x (/home/someone)", posix) == (
        "cannot write <output>/played/x (<home>)"
    )
    assert lt.hide_folders("/home/someone-else/x", posix) == "/home/someone-else/x"
    # A root folder and a name without a folder are not replaced.
    assert lt.folder_names({"<root>": "/", "<none>": None}) == []
    relative = lt.folder_names({"<output>": "out"})
    assert lt.hide_folders(f"output in {Path('out').absolute()}", relative) == "output in <output>"
    assert lt.hide_folders("the output", relative) == "the output"


def test_the_case_of_a_folder_does_not_matter_on_windows() -> None:
    """Windows gives the same folder in upper or lower case (``ignore_case``; the default is
    the rule of the system)."""
    pairs = {"<home>": "C:\\Users\\Some Name"}
    text = "c:\\users\\some name\\x\\y"
    assert lt.hide_folders(text, lt.folder_names(pairs, ignore_case=True)) == "<home>/x/y"
    assert lt.hide_folders(text, lt.folder_names(pairs, ignore_case=False)) == text
    import os

    expected = "<home>/x/y" if os.name == "nt" else text
    assert lt.hide_folders(text, lt.folder_names(pairs)) == expected


class Receiver:
    """A TCP receiver of the test on a free local port (never the port of OpenGolfSim). It
    answers each shot as OpenGolfSim does."""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(4)
        self._sock.settimeout(0.1)
        self.port = int(self._sock.getsockname()[1])
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            threading.Thread(target=self._read, args=(conn,), daemon=True).start()

    def _read(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(0.1)
            buf = b""
            while not self._stop.is_set():
                try:
                    chunk = conn.recv(4096)
                except TimeoutError:
                    continue
                except OSError:
                    return
                if not chunk:
                    return
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    try:
                        obj = json.loads(raw.decode("utf-8"))
                    except ValueError:
                        continue
                    self.messages.append(obj)
                    if obj.get("type") == "shot":
                        echo = json.dumps({"type": "shot", "shot": obj["shot"]})
                        conn.sendall((echo + "\n").encode("utf-8"))

    def close(self) -> None:
        self._stop.set()
        self._sock.close()
        self._thread.join(2.0)


def test_with_the_option_the_shots_go_to_the_given_port_only(run: Run, tmp_path: Path) -> None:
    """``--opengolfsim-send`` with the port of a receiver of the test, and ``--sessions`` with
    a session of the run before (no render)."""
    (source,) = [s for s in lt.find_sessions([run.cache]) if "full-driver" in s.folder.name]
    receiver = Receiver()
    assert receiver.port != lt.OPENGOLFSIM_PORT
    output = tmp_path / "out"
    args = ["--sessions", str(source.folder), "--every", "1", "--output", str(output)]
    args += ["--opengolfsim-send", f"127.0.0.1:{receiver.port}"]
    from flopshot.core import app as core_app

    configs: list[Any] = []

    class SpyApp(core_app.CaptureApp):
        def __init__(self, *a: Any, **kwargs: Any) -> None:
            configs.append(kwargs["opengolfsim"])
            super().__init__(*a, **kwargs)

    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(core_app, "CaptureApp", SpyApp)
            connects = _record_connects(patch)
            assert lt.main(args) == 0
    finally:
        receiver.close()
    (config,) = configs
    assert config.enabled and config.port == receiver.port
    assert config.send_played is True  # the option permits the played shots (issue #425)
    report, text = _read(output)
    assert report["opengolfsim_output"] is True
    assert "OpenGolfSim output of the app during the measure: ON (each shot was sent)." in text
    assert report["options"]["given_sessions"] is True and report["options"]["sets"] is None
    # The set and the distance come from the session (the synthetic mark and the truth).
    rows = report["shots"]
    assert [(r["set"], r["distance_m"], r["club"]) for r in rows] == [
        ("full-driver-study", 0.6, "DR"),
        ("full-driver-study", 0.6, "DR"),
    ]
    for r in rows:
        assert sum(r[f"{name}_ms"] for name in lt.STAGES) == pytest.approx(r["total_ms"], abs=0.01)
    shots = [m for m in receiver.messages if m.get("type") == "shot"]
    assert 1 <= len(shots) <= 2  # the last shot has 1 s at the session end
    assert {host for host, _ in connects} == {"127.0.0.1"}
    ports = {port for _, port in connects}
    assert receiver.port in ports and lt.OPENGOLFSIM_PORT not in ports
    assert len(ports) == 2  # the simulated controller and the receiver


# ---------------------------------------------------------------- live against offline (#325)


def _job(variant: str, times: list[int], *, round_number: int = 1, rate: float = 1.0) -> Any:
    """One variant of one round; the first time is the shot that does not count."""
    rows = [
        {
            "record": k,
            "duration_ms": t,
            "result": "ok",
            "first": k == 1,
            "shot": {"spin_rate_rpm": rate},
            "parts": {"detect": 1.0, "other": 2.0},
            "cpu_ms": 5.0,
            "app_cpu_ms": {"core": 0.5, "sim-controller": 1.5, "MainThread": 0.0},
        }
        for k, t in enumerate(times, 1)
    ]
    blas = {"internal_api": "b", "version": "1", "threading_layer": "t"}
    return {
        "round": round_number,
        "source": 1,
        "session": "s",
        "variant": variant,
        "rows": rows,
        "threads": {
            "blas": [{**blas, "num_threads": 1 if "blas1" in variant else 4}],
            "opencv": 4,
        },
        "pool_ms": 0.2,
        "load_percent": 10.0,
    }


def test_the_comparison_uses_the_same_record_and_not_the_first_shot() -> None:
    jobs = [
        _job("live", [9000, 200, 400]),
        _job("offline", [9000, 100, 200]),
        _job("offline", [9000, 120, 220], round_number=2),
        _job("live", [9000, 210, 410], round_number=2, rate=2.0),
    ]
    jobs[0]["rows"][1]["shot"] = {"spin_rate_rpm": 3.0}
    jobs[3]["same_records"] = False  # another live run: other records
    live, offline = lt.compare_rows(jobs)
    assert (live["variant"], offline["variant"]) == ("live", "offline")
    assert live["n"] == 4 and live["largest_ms"] == 410
    # Record 2: 205 - 110; record 3: 405 - 210. The median of the two differences.
    assert live["against_offline_ms"] == pytest.approx(145.0)
    assert offline["against_offline_ms"] == 0
    assert live["round_medians_ms"] == [300, 310]
    assert live["different_results"] == 1 and offline["different_results"] == 0
    assert live["parts_ms"]["detect"] == 1.0 and live["parts_ms"]["spin"] is None
    assert live["app_threads_cpu_ms"] == {"sim-controller": 1.5, "core": 0.5}
    assert live["blas_threads"] == ["4"]


def _compare_report(jobs: list[Any], stopped: str | None = None) -> dict[str, Any]:
    """The report object of ``--compare`` from made data, without its table."""
    computer = {"processor": "p", "cores": 4, "system": "s", "python": "3"}
    return {
        "computer": computer,
        "libraries": {},
        "commit": "c",
        "app_version": "0",
        "rounds": 1,
        "every_s": 4.0,
        "note": "",
        "created_utc": "t",
        "stopped": stopped,
        "variants": ["live", "offline"],
        "jobs": jobs,
    }


def _compare_text(jobs: list[Any], stopped: str | None = None) -> str:
    report = _compare_report(jobs, stopped)
    return lt.compare_markdown({**report, "table": lt.compare_rows(jobs)})


def test_a_missing_shot_is_in_the_report_and_not_in_the_medians() -> None:
    live = _job("live", [9000, 200, 10, 12, 300])
    lost, failed, halted = live["rows"][1:4]
    lost.update(result=None, duration_ms=None, shot={})
    failed.update(result="failed", shot={})
    halted.update(halt="stop")
    live["app"] = {
        "planned": 6,  # the last shot of the session was not played
        "messages": ["error core: an example"],
        "end_errors": ["the end failed"],
    }
    jobs = [live, _job("offline", [9000, 100, 100, 100, 100])]
    row, offline = lt.compare_rows(jobs)
    assert (row["n"], row["median_ms"], row["round_medians_ms"]) == (1, 300, [300])
    assert row["against_offline_ms"] == 200 and row["different_results"] == 0
    assert row["missing"] == {
        "shots": 6,
        "missing": 4,
        "no_data": 3,
        "lost": 2,
        "halted": 1,
        "results": {"failed": 1, "no result": 1, "not played": 1, "ok": 3},
    }
    assert offline["missing"]["missing"] == 0 and offline["n"] == 4
    text = _compare_text(jobs)
    assert f"- Result: **{lt.SHOTS_MISSING}**. 4 of 11 shots are not in the medians" in text
    assert "| s | live | 1 | 4 | 300 | 300 | 300 | +200 | 0 | 4 | 10 |" in text
    assert "| s | live | 6 | 3 | 2 | 1 | failed 1, no result 1, not played 1, ok 3 |" in text
    assert "- the end failed (s, `live`, round 1)\n" in text
    assert "- error core: an example (s, `live`, round 1)\n" in text
    second = {**live, "round": 2}
    assert "- the end failed (s, `live`, round 1, and 1 more live runs)" in _compare_text(
        [*jobs, second]
    )
    # A run without a missing shot, complete and stopped.
    good = [_job("live", [9000, 200]), _job("offline", [9000, 100])]
    assert f"- Result: **{lt.COMPLETE}**." in _compare_text(good)
    assert f"- Result: **{lt.STOPPED}**." in _compare_text(good, "Ctrl+C")


def test_a_comparison_in_which_each_shot_failed_has_no_medians() -> None:
    jobs = [_job("live", [50, 10, 11]), _job("offline", [50, 9, 9])]
    for row in (r for j in jobs for r in j["rows"]):
        row["result"] = "failed"
    for row in lt.compare_rows(jobs):
        assert (row["n"], row["median_ms"], row["round_medians_ms"]) == (0, None, [None])
        assert row["missing"]["results"] == {"failed": 3}
    assert f"**{lt.SHOTS_MISSING}**. 6 of 6 shots" in _compare_text(jobs)


def test_the_row_of_a_lost_shot_and_of_a_halted_shot() -> None:
    lost = lt._live_row(_shot(2, total_ms=None))
    assert lost["result"] is None and lost["duration_ms"] is None and lost["total_ms"] is None
    halted = lt._live_row(_failed(3))
    assert (halted["result"], halted["halt"]) == ("failed", "stop, before the first flash")


def test_the_time_of_an_app_thread_is_the_sum_divided_by_the_shots() -> None:
    """Windows counts in steps of 15.6 ms: the median of single shots hides a thread."""
    rows = [{"app_cpu_ms": {"core": v, "idle": 0.0}} for v in (0.0, 0.0, 0.0, 15.6)]
    rows[0]["app_cpu_ms"]["short"] = 0.04
    assert lt._thread_means(rows) == {"core": pytest.approx(3.9), "short": pytest.approx(0.01)}
    assert lt._thread_means([{"app_cpu_ms": None}, {}]) is None
    assert "steps of approximately 15.6 ms" in _compare_text([_job("offline", [1, 2])])


def test_a_table_that_cannot_be_made_does_not_lose_the_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(report: Any) -> str:
        raise TypeError("a fault")

    monkeypatch.setattr(lt, "compare_markdown", broken)
    jobs = [_job("live", [1, 2]), _job("offline", [1, 2])]
    said: list[str] = []
    assert lt.write_compare(_compare_report(jobs), tmp_path, said.append) is False
    data = json.loads((tmp_path / lt.COMPARE_JSON).read_text(encoding="utf-8"))
    assert data["jobs"] == jobs and data["table"] is None
    assert "TypeError: a fault" in said[0] and "is not lost" in said[0]


def test_two_sessions_with_the_same_name_and_a_lost_shot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The run of the comparison without its processes: a made result for each of them."""
    sources = []
    for k, count in enumerate((2, 3), 1):
        folder = tmp_path / f"full-{count}" / f"2026-12-0{k}_120000_spin-placed-0-50m"
        for number in range(1, count + 1):
            (folder / "records" / f"{number:04d}_shot").mkdir(parents=True)
        (folder / "session.json").write_text("{}", encoding="utf-8")
        sources.append(folder)
    real_run = lt.subprocess.run

    def fake_run(command: list[str], **kwargs: Any) -> Any:
        if "--compare-job" not in command:
            return real_run(command, **kwargs)
        file = Path(command[-1])
        job = json.loads(file.read_text(encoding="utf-8"))
        played = file.parent / "2026-12-03_120000_played"
        played.mkdir()
        (played / "session.json").write_text("{}", encoding="utf-8")
        second = job["source"] == str(sources[1])
        made = _job(job["variant"], [9, 1000, 1100] if second else [9, 100])
        if second and job["variant"] == "live":
            made["rows"][1].update(result=None, duration_ms=None)
            made["app"] = {"planned": 3, "messages": [f"error x: {played}"], "end_errors": []}
        result = {k: v for k, v in made.items() if k not in ("round", "source", "session")}
        (file.parent / "result.json").write_text(json.dumps(result), encoding="utf-8")
        return lt.subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(lt.subprocess, "run", fake_run)
    out = tmp_path / "out"
    args = ["--compare", "--rounds", "1", "--variants", "live", "--output", str(out)]
    args += [v for s in sources for v in ("--sessions", str(s))]
    assert lt.main(args) == 0
    text = (out / lt.COMPARE_MD).read_text(encoding="utf-8")
    report = json.loads((out / lt.COMPARE_JSON).read_text(encoding="utf-8"))
    names = ["spin-placed-0-50m (session 1, 2 shots)", "spin-placed-0-50m (session 2, 3 shots)"]
    assert [(r["session"], r["variant"], r["n"], r["median_ms"]) for r in report["table"]] == [
        (names[0], "live", 1, 100),
        (names[0], "offline", 1, 100),
        (names[1], "live", 1, 1100),
        (names[1], "offline", 2, 1050),
    ]
    assert [r["different_results"] for r in report["table"]] == [0, 0, 0, 0]
    assert f"**{lt.SHOTS_MISSING}**. 1 of 10 shots" in text
    assert str(tmp_path) not in text and str(tmp_path) not in json.dumps(report)
    # The same output folder again: a clear message, and the old report stays.
    capsys.readouterr()
    assert lt.main(args) == 1
    assert "the output folder already has a comparison" in capsys.readouterr().out
    assert (out / lt.COMPARE_MD).read_text(encoding="utf-8") == text


def test_a_name_that_is_not_double_stays_as_it_is(tmp_path: Path) -> None:
    folders = [tmp_path / f"2026-12-01_120000_{name}" for name in ("a", "b_c")]
    assert lt.source_names([lt.PlaySource(f) for f in folders]) == ["a", "b_c"]


def test_the_report_tells_the_slower_loop_of_the_simulated_controller() -> None:
    report = _report([_shot(1)])
    assert report["sim_loop_in_calculation_ms"] == 20
    line = "- The loop of the simulated controller runs each 20 ms during a calculation"
    assert line in lt.markdown(report)
    del report["sim_loop_in_calculation_ms"]  # a report from before the change
    assert line not in lt.markdown(report)


def test_the_even_rounds_of_the_comparison_are_reversed() -> None:
    assert lt.compare_order(["live", "offline"], 1) == ["live", "offline"]
    assert lt.compare_order(["live", "offline"], 2) == ["offline", "live"]


def test_the_options_of_the_comparison(capsys: pytest.CaptureFixture[str]) -> None:
    parser = lt.build_parser()
    args = parser.parse_args(["--compare", "--variants", "offline-pause"])
    # The first live run makes the records, and offline is the base: they always run.
    assert args.variants == ["live", "offline", "offline-pause"]
    assert parser.parse_args([]).variants == list(lt.VARIANTS)
    for bad in (
        ["--compare", "--variants", "no-variant"],
        ["--compare", "--opengolfsim-send", "127.0.0.1:3999"],
        ["--compare", "--speed", "2"],
        ["--compare", "--rounds", "0"],
    ):
        with pytest.raises(SystemExit):
            lt.main(bad)
    assert "sends nothing to OpenGolfSim" in capsys.readouterr().err


def test_the_time_of_a_thread_grows_with_its_work() -> None:
    before = lt.thread_cpu_s()
    if not before:
        pytest.skip("the system does not give the processor time of a thread")
    me = threading.get_native_id()
    end = time.thread_time() + 0.1
    while time.thread_time() < end:
        pass
    assert lt.thread_cpu_s()[me][1] - before[me][1] >= 0.05


def test_the_timer_gives_the_parts_and_leaves_the_code_as_it_was(marked_run: Run) -> None:
    from flopshot.analysis import pipeline, spin

    owners = [
        (pipeline, "analyse_record"),
        (pipeline, "detect_frames"),
        (pipeline, "measure_spin"),
        (spin, "_Tracker"),
        (spin, "_track"),
        (spin._Tracker, "anchor"),
    ]
    real = [getattr(owner, name) for owner, name in owners]
    played = next((marked_run.output / "played").glob("*spin-placed*"))
    files = sorted(p for p in played.rglob("*") if p.is_file())
    plain = lt._offline_records(played, None)
    for one_worker in (False, True):
        timer = lt.CalcTimer(one_worker)
        timer.install()
        try:
            rows = lt._offline_records(played, None)
        finally:
            timer.remove()
        assert [getattr(owner, name) for owner, name in owners] == real
        # The wrappers and the pool change no value; the offline loop writes no file.
        assert [r["shot"] for r in rows] == [r["shot"] for r in plain]
        assert [c["record"] for c in timer.calls] == [1, 2, 3]
        for call in timer.calls:
            parts = call["parts"]
            assert {"detect", "spin", "spin_prepare", "spin_fits", "other"} <= set(parts)
            assert sum(parts[p] for p in lt.PARTS if p in parts) == pytest.approx(
                call["wall_ms"], abs=0.1
            )
    assert sorted(p for p in played.rglob("*") if p.is_file()) == files


@pytest.mark.parametrize("name", list(lt.VARIANTS))
def test_each_variant_calculates_with_the_opencv_threads_of_the_app(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #604: the start of an app gives OpenCV one thread, and the ``offline`` variants start
    no app. The limit is there before the calculation of each variant."""
    import cv2

    seen: list[int] = []

    def calculate(*_args: Any, **_kwargs: Any) -> Any:
        seen.append(cv2.getNumThreads())
        info = {"stopped": None, "records": 0, "messages": [], "end_errors": []}
        return (SimpleNamespace(shots={}), info) if lt.VARIANTS[name].kind == "live" else []

    monkeypatch.setattr(lt, "PlaySource", lambda folder: folder)
    monkeypatch.setattr(lt, "play_session", calculate)
    monkeypatch.setattr(lt, "_played_folder", lambda root: root)
    monkeypatch.setattr(lt, "_records_of", lambda folder: [])
    monkeypatch.setattr(lt, "marked_ball", lambda records: False)
    monkeypatch.setattr(lt, "_idle_app", lambda root: contextlib.nullcontext())
    monkeypatch.setattr(lt, "_offline_records", calculate)
    # This limit stays until the end of the process: not in the process of the tests.
    monkeypatch.setattr("flopshot.blasthreads.limit_blas_threads", lambda: None)
    folder = str(tmp_path)
    job = {"variant": name, "source": folder, "played": folder, "root": folder, "every_s": 1.0}
    before = cv2.getNumThreads()
    cv2.setNumThreads(3)
    try:
        result = lt.compare_job(job, lambda text: None)
    finally:
        cv2.setNumThreads(before)
    assert seen == [1] and result["threads"]["opencv"] == 1


def test_the_report_gives_the_opencv_threads_of_all_the_variants() -> None:
    jobs = [_job("live", [1, 2]), _job("offline", [1, 2])]
    assert "all variants: 4." in _compare_text(jobs)
    jobs[0]["threads"]["opencv"] = 1  # a fault of the tool: the line does not hide it
    assert "all variants: 1 or 4." in _compare_text(jobs)


def test_a_comparison_gives_the_same_results_live_and_offline(
    marked_run: Run, tmp_path: Path
) -> None:
    source = next(
        s.folder for s in lt.find_sessions([marked_run.cache]) if "spin-placed" in s.folder.name
    )
    args = ["--compare", "--rounds", "1", "--every", "1", "--sessions", str(source)]
    args += ["--variants", "app-threads,offline-blas1", "--output", str(tmp_path / "out")]
    assert lt.main(args) == 0
    text = (tmp_path / "out" / lt.COMPARE_MD).read_text(encoding="utf-8")
    report = json.loads((tmp_path / "out" / lt.COMPARE_JSON).read_text(encoding="utf-8"))
    assert report["stopped"] is None
    table = {r["variant"]: r for r in report["table"]}
    assert list(table) == ["live", "offline", "app-threads", "offline-blas1"]
    assert all(r["n"] == 2 for r in table.values())
    assert table["live"]["different_results"] == table["app-threads"]["different_results"] == 0
    assert table["offline-blas1"]["blas_threads"] == ["1"]
    # The live variant calculates in the worker processes: their threads, parts and time.
    live = next(j for j in report["jobs"] if j["variant"] == "live")
    assert table["live"]["blas_threads"] == ["1"]
    assert [j["threads"]["opencv"] for j in report["jobs"]] == [1] * 4
    assert "all variants: 1." in text
    assert table["live"]["parts_ms"]["detect"] > 0 and table["live"]["cpu_ms"] > 0
    assert all("core-live-analysis" in r["app_cpu_ms"] for r in live["rows"])
    assert all("libraries" not in r for r in live["rows"])
    assert "core" in {n for j in report["jobs"] for r in j["rows"] for n in r["app_cpu_ms"]}
    assert str(tmp_path) not in text and str(tmp_path) not in json.dumps(report)


def test_the_simulated_controller_is_quiet_only_during_a_calculation() -> None:
    controller = SimpleNamespace(_tick_s=0.002)
    with pytest.raises(ValueError), lt.quiet_sim(controller):
        assert controller._tick_s == lt.QUIET_TICK_S
        raise ValueError
    assert controller._tick_s == 0.002
    with lt.quiet_sim(None):
        pass


def test_the_quiet_time_changes_the_loop_of_the_real_simulator() -> None:
    """``quiet_sim`` uses a private value of ``SimController``: this test fails if the simulator
    does not use it any more."""
    from flopshot.runner.simulate import make_sim_setup

    sim = make_sim_setup()
    try:
        controller = sim.server.controller
        periods: list[float] = []
        real_step = controller._step

        def step() -> None:
            periods.append(controller._tick_s)
            real_step()

        controller._step = step  # type: ignore[method-assign]
        with lt.quiet_sim(controller):
            time.sleep(0.1)
            start, quiet = time.perf_counter(), len(periods)
            time.sleep(0.4)
            turns = len(periods) - quiet
            real_s = time.perf_counter() - start
            # At most one turn for each 20 ms of the real time (this thread can sleep longer
            # than 0.4 s), and the turn that started before. A loaded computer gives fewer.
            assert 1 <= turns <= real_s / lt.QUIET_TICK_S + 2
            assert periods[-1] == lt.QUIET_TICK_S
        assert controller._tick_s < lt.QUIET_TICK_S
    finally:
        sim.close()
