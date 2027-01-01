"""The command ``flopshot-triage`` on a synthetic session with injected faults (issue #420).

The faults are made as the real programs make them: the lines of the controller go again through
the core (``core.shots.build_shot_record``, with its capture checks) and the storage writer, the
reports go through ``storage.labels``, and ``flopshot-analyse`` makes the results after that.
The setup can read ``truth.json`` (the calibration of a synthetic session). After the setup each
``truth.json`` is damaged: the command must not need it.

``FAULTS`` gives the records. All the tests of the faulted session share one run of the command.
"""

from __future__ import annotations

import builtins
import contextlib
import dataclasses
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import dataset_rig as rig
import numpy as np
import pytest
import triage_rig as tr

from flopshot.analysis import cli as analyse
from flopshot.cameras.interface import Frame
from flopshot.core.checks import REAL_SHOT_CHECKS
from flopshot.core.config import MIC_DISTANCE_M
from flopshot.core.shots import (
    CLOSED_LOST_SHOT,
    NO_FRAME,
    CameraContext,
    ShotContext,
    build_shot_record,
    make_slots,
)
from flopshot.link.clock import AppClock
from flopshot.storage import names
from flopshot.storage.labels import KEY, rewrite_labels, toggle_report
from flopshot.storage.lock import LOCK_FILE
from flopshot.storage.model import MissedRecord
from flopshot.storage.reader import read_shot
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import _open_shot, write_session
from flopshot.triage import cli
from flopshot.triage import model as m
from flopshot.triage.conditions import evaluate
from flopshot.triage.records import triage_session

UTC = "2026-12-24T10:00:00.000000Z"
HOST = Path(__file__).resolve().parents[1]
TRUTH = "truth.json"

GOOD, NO_FRAME_B, DARK_A, FALSE_TRIGGER, LOST, NO_RESULT, NO_CALIBRATION, LAST, MISSED = range(
    1, 10
)
SHOTS = LAST

#: The first failed step that each record must have (``None``: no step fails), and the code of
#: its first cause.
FAULTS: dict[int, tuple[str | None, str | None]] = {
    GOOD: (None, None),
    NO_FRAME_B: (m.FRAMES, "check:frame_b"),
    DARK_A: (m.EXPOSURE, "dark_frame:a"),
    FALSE_TRIGGER: (m.TRIGGER, "label:false_trigger"),
    LOST: (m.FRAMES, "controller_record_lost"),
    NO_RESULT: (None, None),
    NO_CALIBRATION: (m.CALIBRATION, "flag:no_camera_calibration"),
    LAST: (None, None),
    MISSED: (m.TRIGGER, "missed_shot"),
}


# ---------------------------------------------------------------- the faults


def _record(session: Path, number: int) -> Path:
    return names.record_path(session, number, names.SHOT)


def _capture_again(
    session: Path,
    number: int,
    *,
    images: Callable[[str, np.ndarray], np.ndarray | None] = lambda _cam, image: image,
    lost: bool = False,
) -> None:
    """Make a record again, as the core and the storage writer do it, from its own controller
    lines and frames. ``images``: the image that each camera gave (``None``: no frame came).
    ``lost``: the ``shot`` line of the controller did not arrive."""
    folder = _record(session, number)
    old = read_shot(folder, load_images=True)
    c = old.controller
    assert c.boot_id is not None and old.controller_settings is not None
    ctx = ShotContext(number, old.labels, c.boot or 1, c.boot_id, c.fw, c.proto)
    shot = _open_shot(old.link_lines, ctx, c.boot_id, 0, 1000)
    if lost:
        shot.shot, shot.close_reason = None, CLOSED_LOST_SHOT
        shot.lines = shot.lines[1:]
    make_slots(shot, int(old.controller_settings["radar_pre_ms"]))
    for slot in shot.slots:
        image = images(slot.camera, old.cameras[slot.camera].frames[0].image)
        if image is None:
            slot.closed, slot.error = True, NO_FRAME
        else:
            height, width = image.shape
            slot.frame = Frame(slot.camera, 0, 0, image, "png-gray8", width, height)
    record, _ = build_shot_record(
        shot,
        session_id=old.session_id,
        app=old.app,
        clock=AppClock(0, 0),
        relation=None,
        cameras={
            cam: CameraContext(None, old.camera_settings[cam], True)  # type: ignore[misc]
            for cam in names.CAMERAS
        },
        created_ns=0,
        mic_distance_m=MIC_DISTANCE_M,
    )
    record = dataclasses.replace(record, created_utc=old.created_utc, clock=old.clock)
    truth = (folder / TRUTH).read_bytes()
    shutil.rmtree(folder)
    partial = names.record_path(session, number, names.SHOT, partial=True)
    partial.mkdir()
    (partial / TRUTH).write_bytes(truth)
    result = StorageWriter(session).write_now(record)
    assert result.ok and not result.warnings, result


def _add_missed(folder: Path) -> None:
    """A missed-shot record, as after the key of the missed shot without an answer of the
    controller: the app opened the session, wrote the record and ended the session."""
    old = read_shot(_record(folder, GOOD))
    session = Session.open(folder, now=lambda: UTC)
    number = session.allocate_record(names.MISSED)
    assert number == MISSED
    record = MissedRecord(
        number=number,
        session_id=old.session_id,
        created_utc=UTC,
        app=old.app,
        controller=old.controller,
        clock=None,
        press_utc=UTC,
        labels=old.labels,
    )
    assert StorageWriter(folder, session.events).write_now(record).ok
    session.end(utc=UTC)


def _analyse(folder: Path, *extra: str) -> None:
    with contextlib.redirect_stdout(io.StringIO()):
        assert analyse.main([str(folder), "--utc", UTC, *extra]) == analyse.EXIT_OK


def _damage_the_truth(folder: Path) -> None:
    for path in folder.rglob(TRUTH):
        path.write_text("this is not JSON", encoding="utf-8")


@pytest.fixture(scope="module")
def faulted(tmp_path_factory: pytest.TempPathFactory) -> Path:
    spec = full_swing_session(
        seed=31,
        shots=SHOTS,
        scale=1.0,
        distance_m=0.6,
        name="faults",
        clubs=("7i", "PW"),
        unit="measured",
    )
    made = write_session(spec, tmp_path_factory.mktemp("triage-made")).folder
    folder = tmp_path_factory.mktemp("triage") / made.name
    shutil.copytree(made, folder, ignore=shutil.ignore_patterns(LOCK_FILE))
    _capture_again(folder, NO_FRAME_B, images=lambda cam, im: None if cam == "b" else im)
    _capture_again(folder, DARK_A, images=lambda cam, im: np.zeros_like(im) if cam == "a" else im)
    _capture_again(folder, LOST, lost=True)
    record = _record(folder, FALSE_TRIGGER)
    labels = toggle_report(read_shot(record).labels, "false_trigger", KEY, UTC)
    rewrite_labels(record, labels)
    _add_missed(folder)
    _analyse(folder, "--records", f"{NO_CALIBRATION}", "--calibration", "none")
    _analyse(folder)
    (_record(folder, NO_RESULT) / names.ANALYSIS_JSON).unlink()
    _damage_the_truth(folder)
    (folder / LOCK_FILE).unlink()  # so that a lock of the command would be a new file
    return folder


# ---------------------------------------------------------------- the run


def _snapshot(folder: Path) -> dict[str, tuple[int, int, str]]:
    """Each file and folder with its size, its time of the last change and its SHA-256."""
    out = {}
    for p in sorted(folder.rglob("*")):
        stat = p.stat()
        digest = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "folder"
        out[p.relative_to(folder).as_posix()] = (
            stat.st_size if p.is_file() else 0,
            stat.st_mtime_ns,
            digest,
        )
    return out


@contextlib.contextmanager
def _opened_files() -> Iterator[list[str]]:
    """The names of the files that Python code opens."""
    opened: list[str] = []

    def spy(owner: Any, name: str) -> None:
        real = getattr(owner, name)

        def call(file: Any, *args: Any, **kw: Any) -> Any:
            opened.append(Path(file).name if isinstance(file, str | Path) else str(file))
            return real(file, *args, **kw)

        patch.setattr(owner, name, call)

    with pytest.MonkeyPatch.context() as patch:
        spy(builtins, "open")
        spy(io, "open")
        for method in ("open", "read_bytes", "read_text"):
            spy(Path, method)
        yield opened


@dataclass(frozen=True)
class Run:
    exit_code: int
    out: str
    err: str
    html: str
    files: list[str]
    opened: list[str]
    before: dict[str, tuple[int, int, str]]
    after: dict[str, tuple[int, int, str]]


@pytest.fixture(scope="module")
def run(faulted: Path, tmp_path_factory: pytest.TempPathFactory) -> Run:
    output = tmp_path_factory.mktemp("report") / "new" / "report.html"
    before = _snapshot(faulted)
    out, err = io.StringIO(), io.StringIO()
    with (
        contextlib.redirect_stdout(out),
        contextlib.redirect_stderr(err),
        _opened_files() as opened,
    ):
        code = cli.main([str(faulted), "--output", str(output), "--utc", UTC])
    return Run(
        code,
        out.getvalue(),
        err.getvalue(),
        output.read_text(encoding="utf-8"),
        [p.name for p in output.parent.iterdir()],
        opened,
        before,
        _snapshot(faulted),
    )


@pytest.fixture(scope="module")
def report(faulted: Path) -> m.SessionReport:
    (session,) = cli.build_report([faulted], created_utc=UTC).sessions
    return session


def _in_page(html: str, number: int) -> str:
    """The part of the page of one record, from its anchor to the next one."""
    parts = re.split(r'(?=<(?:article|details) class="record )', html)
    (part,) = [p for p in parts if f'id="s1-r{number}"' in p]
    return part


def test_the_command_writes_one_page(run: Run) -> None:
    assert run.exit_code == cli.EXIT_OK
    assert run.files == ["report.html"]
    assert run.html.startswith("<!DOCTYPE html>") and UTC in run.html
    # The only warning is the true one: the lost controller record has no flash width.
    assert re.findall(r"WARNING: (record \d+)", run.err) == [f"record {LOST}"]
    assert f"images of record {SHOTS:04d} ({SHOTS} of {SHOTS})" in run.err


@pytest.mark.parametrize(("number", "step", "code"), [(n, *f) for n, f in FAULTS.items()])
def test_the_first_failed_step_of_each_record(
    report: m.SessionReport, run: Run, number: int, step: str | None, code: str | None
) -> None:
    record = report.session.records[number - 1]
    assert record.number == number and record.readable
    assert record.first_failed == step
    fails = [c for c in record.causes if c.severity == "fail"]
    page = _in_page(run.html, number)
    if step is None:
        assert fails == []
        assert "first failed step" not in page
        return
    assert fails[0].step == step and fails[0].code == code
    assert f"first failed step: {m.STEP_TITLES[step]}</h4>" in page
    assert f"<code>{code}</code>" in page


def test_the_good_records_pass_each_step(report: m.SessionReport, run: Run) -> None:
    for number in (GOOD, LAST):
        record = report.session.records[number - 1]
        assert {s.step: s.state for s in record.steps} == dict.fromkeys(m.STEPS, m.PASS)
        assert "all steps pass" in _in_page(run.html, number)


def test_a_record_without_a_result_is_not_known(report: m.SessionReport, run: Run) -> None:
    record = report.session.records[NO_RESULT - 1]
    assert [s.state for s in record.steps] == [m.PASS] * 4 + [m.NOT_KNOWN] * 4
    assert "No analysis result file of this record can be used" in _in_page(run.html, NO_RESULT)


def test_the_injected_faults_are_faults_of_the_real_checks(report: m.SessionReport) -> None:
    """The setup is correct: the checks of the core see the faults."""
    records = report.session.records
    assert records[NO_FRAME_B - 1].checks["frame_b"] is False
    assert records[NO_FRAME_B - 1].cameras["b"].status == "missing"
    assert records[DARK_A - 1].verdict == "pass"  # the ball check is not required
    assert records[DARK_A - 1].checks["ball_seen_a"] is False
    assert records[LOST - 1].trigger is None and not records[LOST - 1].controller_record
    good = records[GOOD - 1].checks
    assert all(good[name] for name in REAL_SHOT_CHECKS)


def test_the_images_with_the_circles(report: m.SessionReport, run: Run) -> None:
    images = {n: [(t.camera, bool(t.data_uri)) for t in ts] for n, ts in report.thumbs.items()}
    both = [("a", True), ("b", True)]
    expected = {n: both for n in range(1, SHOTS + 1)}
    assert images == expected | {NO_FRAME_B: [("a", True)]}
    assert run.html.count("<img ") == 2 * SHOTS - 1
    # The circles of the new detector run agree with the analysis: the ball at rest is one image.
    # The detector does not find it in camera B, where the first moving image is near.
    near = []
    for thumb in report.thumbs[GOOD]:
        facts = report.session.records[GOOD - 1].cameras[thumb.camera]
        balls = [c for c in thumb.circles if c.kind == "ball"]
        assert facts.rest_circle is not None and facts.ball_images is not None
        x, y, r = facts.rest_circle
        near.append(min(np.hypot(c.x - x, c.y - y) for c in balls) < r / 4)
        assert abs(len(balls) - facts.ball_images) <= 1
    assert near == [True, False]
    assert "A new detector run found" in _in_page(run.html, GOOD)
    dark = report.thumbs[DARK_A][0]
    assert dark.mean_level == 0.0 and "found no region" in dark.text


def test_the_conditions(report: m.SessionReport, run: Run) -> None:
    assert [c.id for c in report.conditions] == list(m.CONDITION_IDS)
    states = {c.id: c.state for c in report.conditions}
    value = {c.id: c.value for c in report.conditions}
    failing = {c.id: c.records for c in report.conditions if c.state == m.FAIL}
    # The attempts: not the false trigger. The record without a trigger source is not known.
    assert failing["3.1"] == (NO_FRAME_B, DARK_A, MISSED)
    assert failing["3.5"] == (DARK_A,)
    assert failing["5.2"] == (MISSED,)
    # No club head in this session, and only a few shots.
    assert set(failing) == {"3.1", "3.4", "3.5", "3.8", "5.2"}
    assert states["3.3"] == m.PASS and value["3.3"].startswith("5 of 5")
    assert value["3.2"].startswith("5 of 8")
    # The attempts without the record that has no frame of camera B.
    assert value["3.8"] == "5 of 200 (synthetic)"
    for cid in ("3.6", "3.7", "4.5", "4.6", "5.1"):
        assert states[cid] == m.NOT_KNOWN, cid
    # No live result: the replay tool made the results.
    assert value["5.1"].startswith("0 of 7")
    for c in report.conditions:
        assert f'<th scope="row">{c.id}</th>' in run.html
    assert run.html.count('<th scope="row">') > 16


def test_the_summary_in_the_terminal_agrees_with_the_records(
    report: m.SessionReport, run: Run
) -> None:
    for step in m.STEPS:
        found = [n for n, (s, _) in FAULTS.items() if s == step]
        line = f"  {len(found):4d}  first failed step {m.STEP_TITLES[step]}: record "
        assert (line + ", ".join(map(str, found)) in run.out) is bool(found)
    assert f"     2  all steps pass: record {GOOD}, {LAST}\n" in run.out
    assert f"     1  no step fails, but not all are known: record {NO_RESULT}\n" in run.out
    counts = [sum(c.state == s for c in report.conditions) for s in m.STATES]
    assert re.search(r"{} pass \(.*; {} fail \(.*; {} not known \(".format(*counts), run.out)


def test_the_command_only_reads_the_session(run: Run) -> None:
    assert run.after == run.before
    assert LOCK_FILE not in run.after


def test_the_command_does_not_read_the_truth(run: Run) -> None:
    assert "shot.json" in run.opened and "cam_a_0.png" in run.opened  # the spy sees the reads
    assert TRUTH not in run.opened
    assert sum(name.endswith(TRUTH) for name in run.after) == SHOTS


def test_the_page_has_no_path(run: Run, faulted: Path) -> None:
    assert f"<code>flopshot-triage {faulted.name}</code>" in run.html
    assert str(faulted.parent) not in run.html
    assert str(HOST) not in run.html


def test_a_second_run_gives_the_same_bytes(faulted: Path, run: Run, tmp_path: Path) -> None:
    output = tmp_path / "again.html"
    assert cli.main([str(faulted), "--output", str(output), "--utc", UTC]) == cli.EXIT_OK
    assert output.read_text(encoding="utf-8") == run.html


def test_images_of_the_failed_records_only(faulted: Path, tmp_path: Path) -> None:
    output = tmp_path / "failed.html"
    args = [str(faulted), "--output", str(output), "--failed-images-only", "--no-detect"]
    assert cli.main([*args, "--max-width", "100"]) == cli.EXIT_OK
    html = output.read_text(encoding="utf-8")
    assert "<img " not in _in_page(html, GOOD)
    assert "<img " in _in_page(html, NO_RESULT) and "<img " in _in_page(html, DARK_A)
    assert 'width="100"' in html and "The detector did not run." in html
    command = f"flopshot-triage {faulted.name} --failed-images-only --no-detect --max-width 100"
    assert command in html


# ---------------------------------------------------------------- hand-made sessions (fast)


@pytest.fixture
def small(tmp_path: Path) -> Path:
    """A session with a good record and a missed shot."""
    folder = rig.make_session(tmp_path / "data", "one")
    rig.add_analysis(rig.add_shot(folder, 1, payload=True))
    rig.add_missed(folder, 2)
    return folder


@pytest.mark.light
def test_the_summary_and_the_page_name_the_files_that_are_gone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = rig.make_session(tmp_path / "data", "gone")
    (tr.good_shot(folder, 1) / "radar.npy").unlink()
    (tr.missed_with_data(folder, 2) / "detector.npy").unlink()
    output = tmp_path / "gone.html"
    assert cli.main([str(folder), "--no-images", "--output", str(output)]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "all steps pass: record 1" in out
    html = output.read_text(encoding="utf-8")
    for note in (
        "0001_shot: radar.npy is not in the record folder.",
        "0002_missed: detector.npy is not in the record folder.",
    ):
        assert f"  Note: {note}\n" in out and f"<li>{note}</li>" in html
    assert '<article class="record has-pass" id="s1-r1">' in html


@pytest.mark.light
def test_two_sessions_in_one_report(
    small: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    other = rig.make_session(tmp_path / "data", "two", stamp="2026-12-19_100000")
    rig.add_analysis(rig.add_shot(other, 1, payload=True))
    output = tmp_path / "set.html"
    before = _snapshot(tmp_path / "data")
    # The sequence of the arguments and a folder given two times have no effect.
    folders = [str(small), str(other), str(small)]
    assert cli.main([*folders, "--no-images", "--output", str(output)]) == cli.EXIT_OK
    assert _snapshot(tmp_path / "data") == before
    html = output.read_text(encoding="utf-8")
    assert "Conditions of stages 3, 4 and 5 for all the sessions" in html
    assert "<img " not in html
    assert html.index(f"Folder {other.name}") < html.index(f"Folder {small.name}")
    out = capsys.readouterr().out
    assert f"Session {other.name}: 1 record(s)" in out and "All 2 sessions." in out
    report = cli.build_report([small, other], images=cli.IMAGES_NONE)
    assert [s.session.folder for s in report.sessions] == [other.name, small.name]
    assert [c.id for c in report.set_conditions] == list(m.CONDITION_IDS)
    assert report.sessions[0].thumbs == {}


@pytest.mark.light
def test_no_images(small: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "record_thumbs", lambda *_a, **_k: pytest.fail("an image was made"))
    output = tmp_path / "report.html"
    assert cli.main([str(small), "--no-images", "--output", str(output)]) == cli.EXIT_OK
    assert "No images of this record in the report." in output.read_text(encoding="utf-8")


@pytest.mark.light
def test_a_folder_that_is_not_a_session(
    small: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "report.html"
    empty = tmp_path / "empty"
    empty.mkdir()
    assert cli.main([str(small), str(empty), "--output", str(output)]) == cli.EXIT_SESSION
    assert "not a session folder" in capsys.readouterr().err
    (small / names.SESSION_JSON).write_text("damaged", encoding="utf-8")
    assert cli.main([str(small), "--output", str(output)]) == cli.EXIT_SESSION
    assert "cannot read the session" in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.light
@pytest.mark.parametrize("place", ["report.html", "records/new/report.html"])
def test_an_output_in_a_session_folder_is_refused(
    small: Path, place: str, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _snapshot(small)
    assert cli.main([str(small), "--output", str(small / place)]) == cli.EXIT_BAD_ARGUMENT
    assert "is in the session folder" in capsys.readouterr().err
    assert _snapshot(small) == before


@pytest.mark.light
def test_the_default_output_is_in_the_current_folder(
    small: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert cli.main([str(small), "--no-images"]) == cli.EXIT_OK
    assert (tmp_path / cli.DEFAULT_OUTPUT).is_file()
    monkeypatch.chdir(small)  # the default place is then in the session: refused
    assert cli.main([".", "--no-images"]) == cli.EXIT_BAD_ARGUMENT


@pytest.mark.light
@pytest.mark.parametrize(
    "extra",
    [
        ["--no-images", "--failed-images-only"],
        ["--max-width", "0"],
        ["--mic-distance", "-1"],
        ["--utc", "2026-12-24T10:00:00"],
    ],
)
def test_a_bad_argument(small: Path, extra: list[str]) -> None:
    assert cli.main([str(small), *extra]) == cli.EXIT_BAD_ARGUMENT


@pytest.mark.light
def test_bad_folders_and_a_bad_output(
    small: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    same_name = tmp_path / "copy" / small.name
    shutil.copytree(small, same_name)
    assert cli.main([str(small), str(same_name)]) == cli.EXIT_BAD_ARGUMENT
    assert "two session folders have the name" in capsys.readouterr().err
    assert cli.main([str(small), "--output", str(tmp_path)]) == cli.EXIT_BAD_ARGUMENT
    file = tmp_path / "file"
    file.write_text("", encoding="utf-8")
    args = [str(small), "--no-images", "--output", str(file / "report.html")]
    assert cli.main(args) == cli.EXIT_NOT_WRITTEN
    assert "cannot be written" in capsys.readouterr().err


@pytest.mark.light
@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs a FIFO")
def test_an_output_that_is_not_a_regular_file_is_refused(
    small: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "build_report", lambda *_a, **_k: pytest.fail("work was done"))
    fifo, link = tmp_path / "fifo", tmp_path / "link.html"
    os.mkfifo(fifo)
    link.symlink_to(fifo)
    for output in (fifo, link):
        assert cli.main([str(small), "--output", str(output)]) == cli.EXIT_BAD_ARGUMENT
        assert "is not a regular file" in capsys.readouterr().err
    assert fifo.is_fifo() and link.is_symlink()


@pytest.mark.light
@pytest.mark.skipif(not Path("/dev/full").exists(), reason="needs /dev/full")
def test_a_summary_that_cannot_be_written(small: Path, tmp_path: Path) -> None:
    """The report is written: exit status 0, a message and no traceback."""
    output = tmp_path / "report.html"
    command = [sys.executable, "-m", "flopshot.triage.cli", str(small), "--no-images"]
    with open("/dev/full", "w") as full:
        done = subprocess.run(
            [*command, "--output", str(output)], stdout=full, stderr=subprocess.PIPE, text=True
        )
    assert done.returncode == cli.EXIT_OK and output.is_file()
    assert "the report is written, but not the summary" in done.stderr
    assert "Traceback" not in done.stderr and "Exception" not in done.stderr


@pytest.mark.light
def test_numbers_that_are_not_possible_do_not_stop_the_command(small: Path, tmp_path: Path) -> None:
    state = '{"utc": "2026-12-20T19:30:05Z", "type": "state", "record": {"state": "ready", '
    lines = [state + f'"seconds": {v}}}}}' for v in ("Infinity", "1e999", "9" * 400)]
    (small / names.EVENTS_JSONL).write_text("\n".join(lines) + "\n", encoding="utf-8")
    shot = _record(small, 1) / names.SHOT_JSON
    text = shot.read_text(encoding="utf-8")
    assert "41205431" in text
    shot.write_text(text.replace("41205431", "9" * 401), encoding="utf-8")
    output = tmp_path / "report.html"
    assert cli.main([str(small), "--output", str(output)]) == cli.EXIT_OK
    assert "Record 1 (shot): all steps pass" in output.read_text(encoding="utf-8")


@pytest.mark.light
def test_the_distance_to_the_microphone_and_the_title(small: Path, tmp_path: Path) -> None:
    output = tmp_path / "report.html"
    args = [str(small), "--no-images", "--output", str(output), "--mic-distance", "0.5"]
    assert cli.main([*args, "--title", "Desk <test>"]) == cli.EXIT_OK
    html = output.read_text(encoding="utf-8")
    assert "microphone distance 0.5 m" in html and "Desk &lt;test&gt;" in html
    assert f"flopshot-triage {small.name} --mic-distance-m 0.5 --no-images</code>" in html


@pytest.mark.light
def test_a_record_that_cannot_be_read_ends_a_row(tmp_path: Path) -> None:
    """``records`` gives it ``attempt`` false (its trigger is not known); the conditions do not
    join the rows before and after it."""
    folder = rig.make_session(tmp_path)
    for number in range(1, 104):
        rig.add_shot(folder, number, payload=True)
    condition = evaluate(triage_session(folder))[0]
    assert (condition.id, condition.state) == ("3.1", m.PASS)
    (_record(folder, 52) / names.SHOT_JSON).write_text("{", encoding="utf-8")
    session = triage_session(folder)
    assert (session.records[51].readable, session.records[51].attempt) == (False, False)
    condition = evaluate(session)[0]
    assert (condition.state, condition.value) == (m.NOT_KNOWN, "51 of 100")


@pytest.mark.light
def test_the_command_is_in_the_project_file() -> None:
    with (HOST / "pyproject.toml").open("rb") as f:
        assert tomllib.load(f)["project"]["scripts"][cli.PROG] == "flopshot.triage.cli:main"
