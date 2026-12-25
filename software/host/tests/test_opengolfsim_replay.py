"""The command ``flopshot-opengolfsim-send``: the results of a recorded session to OpenGolfSim
(``flopshot.output.session_send``; shot record format, sections 12.2 and 12.9).

The session of these tests: 3 full swings written by ``flopshot.synth`` with small images
(scale 0.25, 320 x 200), analysed with the code of ``flopshot-analyse``. Each test works on a
copy. The shots go to a fake OpenGolfSim in the test, on a free local port: never to port 3111.

With this seed the analysis gives these statuses (the tests examine them first):
record 1 and 2: ball speed, VLA and HLA "estimated"; record 3: ball speed and VLA "estimated",
HLA "none". The spin rate is "estimated" (the spin model) and the spin axis "none" in each.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import socket
import threading
import time
import tomllib
from pathlib import Path
from typing import Any, cast

import pytest

from flopshot.analysis import cli as analysis_cli
from flopshot.analysis.spinmodel import MODEL_SIGMA_RATIO, model_spin
from flopshot.output import session_send
from flopshot.output.integration import MPS_PER_MPH
from flopshot.output.opengolfsim import OpenGolfSimOutput, OpenGolfSimShot, ShotRefused
from flopshot.storage import names
from flopshot.storage.lock import LOCK_FILE, SessionLock
from flopshot.storage.reader import read_labels
from flopshot.storage.results import analysis_file_name, analysis_files, read_analysis_file
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session

SHOTS = 3
UTC = "2026-12-11T10:00:00.000000Z"
HOST = Path(__file__).resolve().parents[1]
#: The relaxing options that send each record of this session.
SEND_ALL = ("--allow-estimated", "--missing-hla-as-zero")


# ---------------------------------------------------------------- the fake OpenGolfSim


class FakeOpenGolfSim:
    """A TCP server on a free local port that takes newline JSON lines, as the Developer API of
    OpenGolfSim does, and answers each shot line with ``answer``."""

    def __init__(self, answer: bytes = b'{"Code":200,"Message":"Shot received"}\n') -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self._sock.settimeout(0.1)
        self.port = int(self._sock.getsockname()[1])
        self.answer = answer
        self.messages: list[dict[str, Any]] = []
        #: The time (time.monotonic) when each shot line arrived.
        self.arrivals: list[float] = []
        self.connections = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> FakeOpenGolfSim:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join(2.0)
        self._sock.close()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with self._lock:
                self.connections += 1
            self._handle(conn)

    def _handle(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(2.0)
            buf = b""
            try:
                while b"\n" not in buf:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    buf += chunk
                line = buf.split(b"\n", 1)[0]
                with self._lock:
                    self.arrivals.append(time.monotonic())
                    self.messages.append(json.loads(line.decode("utf-8")))
                conn.sendall(self.answer)
            except OSError:
                return


# ---------------------------------------------------------------- the session


@pytest.fixture(scope="module")
def written(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The synthetic session without analysis results."""
    root = tmp_path_factory.mktemp("ogs-written")
    # The statuses that these tests expect come from the pattern of 3 flashes (1 + 2, 1500 us).
    spec = full_swing_session(
        seed=31,
        shots=SHOTS,
        scale=0.25,
        distance_m=0.6,
        name="ogs",
        flashes_before=1,
        flashes_after=2,
        flash_period_us=1500,
    )
    return write_session(spec, root).folder


@pytest.fixture(scope="module")
def analysed(written: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The same session with an ``analysis.json`` in each record (the code of
    ``flopshot-analyse``)."""
    target = tmp_path_factory.mktemp("ogs-analysed") / written.name
    shutil.copytree(written, target)
    summary = analysis_cli.run_replay(target, created_utc=UTC)
    assert summary.count(analysis_cli.WRITTEN) == SHOTS
    return target


def _copy(source: Path, tmp_path: Path) -> Path:
    target = tmp_path / "data" / source.name
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(LOCK_FILE))
    return target


@pytest.fixture
def session(analysed: Path, tmp_path: Path) -> Path:
    """A copy of the analysed session: a test can change it."""
    return _copy(analysed, tmp_path)


def _records(folder: Path) -> list[Path]:
    return sorted((folder / names.RECORDS_DIR).iterdir())


def _record(folder: Path, number: int) -> Path:
    return folder / names.RECORDS_DIR / f"{number:04d}_shot"


def _truth(record_dir: Path) -> dict[str, float]:
    return json.loads((record_dir / "truth.json").read_text(encoding="utf-8"))["shot"]


def _current(record_dir: Path) -> dict[str, Any]:
    run, path = analysis_files(record_dir)[-1]
    return read_analysis_file(path)


def _add_result(record_dir: Path, **shot: tuple[float | None, str]) -> dict[str, Any]:
    """A newer run of the same analysis (thus the current result) with other values: each
    keyword is a shot data key with ``(value, status)``. Returns the object."""
    data = read_analysis_file(record_dir / "analysis.json")
    run = len(analysis_files(record_dir)) + 1
    data["run"] = run
    for key, (value, status) in shot.items():
        data["shot"][key].update(value=value, status=status)
        if status == "none":
            data["shot"][key].update(uncertainty=None, confidence=None, method=None)
    image = [data["shot"][k]["status"] for k in ("ball_speed_mps", "vla_deg")]
    data["result"] = "ok" if image == ["measured", "measured"] else "partial"
    (record_dir / analysis_file_name(run)).write_text(json.dumps(data), encoding="utf-8")
    return data


def _measured(record_dir: Path) -> dict[str, tuple[float | None, str]]:
    """The values of the result of the record with the status "measured" for ball speed, VLA
    and HLA (the HLA keeps "none" if it has no value)."""
    shot = read_analysis_file(record_dir / "analysis.json")["shot"]
    out: dict[str, tuple[float | None, str]] = {}
    for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
        value = shot[key]["value"]
        out[key] = (value, "none") if value is None else (value, "measured")
    return out


def _run(folder: Path, *extra: str, port: int | None = None) -> int:
    """The command; without a ``--gap`` in ``extra`` it gives ``--gap 0`` (fast tests)."""
    args = [str(folder), *extra]
    if "--gap" not in extra:
        args += ["--gap", "0"]
    if port is not None:
        args += ["--port", str(port)]
    return session_send.main(args)


def _snapshot(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def test_the_session_of_these_tests_has_the_statuses_that_the_tests_expect(
    analysed: Path,
) -> None:
    statuses = [
        {k: v["status"] for k, v in _current(r)["shot"].items()} for r in _records(analysed)
    ]
    for s in statuses:
        assert s["ball_speed_mps"] == s["vla_deg"] == "estimated"
        assert s["spin_rate_rpm"] == "estimated" and s["spin_axis_deg"] == "none"
    assert [s["hla_deg"] for s in statuses] == ["estimated", "estimated", "none"]


# ---------------------------------------------------------------- the end-to-end path


def test_a_synthetic_shot_goes_through_the_analysis_to_opengolfsim_with_the_right_units(
    written: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _copy(written, tmp_path)
    assert all(analysis_files(r) == [] for r in _records(folder))
    with FakeOpenGolfSim() as server:
        status = _run(folder, "--analyse", *SEND_ALL, port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_OK, out
    assert "Analysis of 3 record(s) without a result" in out
    assert f"Session {folder.name}: 3 sent, 0 not sent, 0 never sent" in out
    assert len(server.messages) == SHOTS
    for record_dir, message in zip(_records(folder), server.messages, strict=True):
        result = read_analysis_file(record_dir / "analysis.json")
        assert result["origin"] == "replay"
        shot = result["shot"]
        hla = shot["hla_deg"]["value"]
        assert message == {
            "type": "shot",
            "unit": "imperial",
            "shot": {
                "ballSpeed": pytest.approx(shot["ball_speed_mps"]["value"] / 0.44704, rel=1e-12),
                "verticalLaunchAngle": pytest.approx(shot["vla_deg"]["value"], abs=1e-12),
                "horizontalLaunchAngle": pytest.approx(0.0 if hla is None else hla, abs=1e-12),
                "spinSpeed": pytest.approx(shot["spin_rate_rpm"]["value"], rel=1e-12),
                "spinAxis": 0.0,
            },
        }
        # The values agree with the synthetic truth (the test reads truth.json; the command
        # does not). Loose limits for small images and an estimated spin from a model.
        truth = _truth(record_dir)
        sent = message["shot"]
        assert sent["ballSpeed"] * MPS_PER_MPH == pytest.approx(truth["ball_speed_mps"], rel=0.02)
        assert sent["verticalLaunchAngle"] == pytest.approx(truth["vla_deg"], abs=1.0)
        if hla is not None:
            assert sent["horizontalLaunchAngle"] == pytest.approx(truth["hla_deg"], abs=2.0)
        # The spin is the spin model of the club label: the exact check below proves that the
        # command sends the value of the model. The synthetic truth spin of this session is
        # random in the range of each club of ``flopshot.synth.cli`` ("first values for an
        # amateur player", not measured; the driver 2000 RPM to 3200 RPM). It does not depend
        # on the speed, and it is not the value of the model (the driver 3275 RPM, the
        # TrackMan amateur data of issue #194). Thus the check against the truth proves only
        # that the sent spin is of the right size and in the right unit (RPM, not rad/s or
        # RPS). Its limit is 2 times the stated uncertainty (60 %). It depends on the seed
        # (31): for seed 31 the ratios are DR +29.6 %, 7i +7.3 %, PW +14.1 %; a driver truth
        # below about 2047 RPM (3.9 % of the range) would go over the limit.
        club = read_labels(record_dir).club
        model = model_spin(club, shot["ball_speed_mps"]["value"], shot["vla_deg"]["value"])
        assert sent["spinSpeed"] == pytest.approx(model.spin_rate_rpm, rel=1e-12)
        assert sent["spinSpeed"] == pytest.approx(
            truth["spin_rate_rpm"], rel=2.0 * MODEL_SIGMA_RATIO
        )
        number = int(record_dir.name[:4])
        assert f"record {number:04d}: sent analysis.json (origin replay" in out
        mps = shot["ball_speed_mps"]["value"]
        assert f"ball speed {mps:.2f} m/s = {mps / 0.44704:.1f} mph (estimated)" in out
    assert out.count('OpenGolfSim: {"Code":200') == SHOTS


# ---------------------------------------------------------------- the rule of the values


def test_by_default_estimated_values_are_refused_and_nothing_is_sent(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeOpenGolfSim() as server:
        status = _run(session, port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_NOT_SENT
    assert server.messages == [] and server.connections == 0
    for number in range(1, SHOTS + 1):
        assert f"record {number:04d}: not sent: analysis.json (origin replay, analysis " in out
    assert out.count("the ball speed is estimated (give --allow-estimated to send it)") == 3
    assert "0 sent, 3 not sent" in out


def test_allow_estimated_sends_estimated_values_but_not_a_record_without_hla(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeOpenGolfSim() as server:
        status = _run(session, "--allow-estimated", port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_NOT_SENT
    assert len(server.messages) == 2
    for message, number in zip(server.messages, (1, 2), strict=True):
        hla = _current(_record(session, number))["shot"]["hla_deg"]["value"]
        assert message["shot"]["horizontalLaunchAngle"] == pytest.approx(hla, abs=1e-12)
    assert "the HLA is none (give --missing-hla-as-zero to send HLA 0)" in out
    assert "2 sent, 1 not sent" in out


def test_measured_values_go_without_an_option_and_an_estimated_hla_needs_allow_estimated(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = _record(session, 1)
    _add_result(one, **_measured(one))
    two = _record(session, 2)
    values = _measured(two)
    values["hla_deg"] = (values["hla_deg"][0], "estimated")
    _add_result(two, **values)
    with FakeOpenGolfSim() as server:
        status = _run(session, "--records", "1-2", port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_NOT_SENT
    assert len(server.messages) == 1
    assert "record 0001: sent analysis_2.json (origin replay" in out
    assert "(measured), VLA" in out
    assert "record 0002: not sent: analysis_2.json" in out
    assert "the HLA is estimated (give --allow-estimated to send it)" in out


def test_missing_hla_as_zero_sends_hla_0_only_for_a_record_without_hla(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for number in (1, 3):
        record_dir = _record(session, number)
        _add_result(record_dir, **_measured(record_dir))
    hla_one = _current(_record(session, 1))["shot"]["hla_deg"]["value"]
    assert hla_one is not None and abs(hla_one) > 0.1
    assert _current(_record(session, 3))["shot"]["hla_deg"]["status"] == "none"
    with FakeOpenGolfSim() as server:
        assert _run(session, "--records", "1,3", port=server.port) == 1
        assert len(server.messages) == 1
        server.messages.clear()
        assert _run(session, "--records", "1,3", "--missing-hla-as-zero", port=server.port) == 0
    out = capsys.readouterr().out
    angles = [m["shot"]["horizontalLaunchAngle"] for m in server.messages]
    assert angles == [pytest.approx(hla_one, abs=1e-12), 0.0]
    assert "HLA 0.00 deg (none: sent as 0)" in out


def test_spin_if_none_sends_the_given_spin_only_for_a_record_without_spin(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = _record(session, 1)
    _add_result(one, **_measured(one), spin_rate_rpm=(None, "none"))
    two = _record(session, 2)
    _add_result(two, **_measured(two))
    spin_two = _current(two)["shot"]["spin_rate_rpm"]["value"]
    with FakeOpenGolfSim() as server:
        assert _run(session, "--records", "1-2", port=server.port) == 1
        assert len(server.messages) == 1
        assert server.messages[0]["shot"]["spinSpeed"] == pytest.approx(spin_two, rel=1e-12)
        server.messages.clear()
        assert _run(session, "--records", "1-2", "--spin-if-none", "3000", port=server.port) == 0
    out = capsys.readouterr().out
    assert "the spin rate is none (give --spin-if-none RPM to send a spin rate)" in out
    spins = [m["shot"]["spinSpeed"] for m in server.messages]
    assert spins == [3000.0, pytest.approx(spin_two, rel=1e-12)]
    assert "spin 3000 rpm (none: the value of --spin-if-none)" in out


def test_the_current_result_is_the_highest_analysis_version_then_the_highest_run(
    session: Path,
) -> None:
    record_dir = _record(session, 1)
    first = read_analysis_file(record_dir / "analysis.json")
    assert session_send.current_result(record_dir).file.run == 1  # type: ignore[union-attr]
    newer = _add_result(record_dir)  # run 2, the same versions: the higher run counts
    assert session_send.current_result(record_dir).file.run == 2  # type: ignore[union-attr]
    older = dict(newer, run=3, analysis_version="0.0.1")
    (record_dir / analysis_file_name(3)).write_text(json.dumps(older), encoding="utf-8")
    later = dict(first, run=4, analysis_version="99.0.0")
    (record_dir / analysis_file_name(4)).write_text(json.dumps(later), encoding="utf-8")
    (record_dir / analysis_file_name(5)).write_text("{not json", encoding="utf-8")
    current = session_send.current_result(record_dir)
    assert current.file is not None and current.file.run == 4
    assert len(current.notes) == 1
    assert current.notes[0].startswith(f"{analysis_file_name(5)} cannot be read (")
    assert not current.later_format


# ---------------------------------------------------------------- never sent


def test_a_failed_result_a_missed_record_and_labelled_records_are_never_sent(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Record 1: the current result is "failed".
    one = _record(session, 1)
    failed = read_analysis_file(one / "analysis.json")
    for value in failed["shot"].values():
        value.update(value=None, uncertainty=None, status="none", confidence=None, method=None)
    failed.update(run=2, result="failed", error="The analysis stopped with an error: test")
    (one / analysis_file_name(2)).write_text(json.dumps(failed), encoding="utf-8")
    # Record 2: the label false trigger. Record 3: the label bad capture.
    for number, label in ((2, "false_trigger"), (3, "bad_capture")):
        path = _record(session, number) / names.LABELS_JSON
        labels = json.loads(path.read_text(encoding="utf-8"))
        labels["reports"][label] = True
        path.write_text(json.dumps(labels), encoding="utf-8")
    # Record 4: a missed shot, with a good result file in it that must not go.
    missed = session / names.RECORDS_DIR / "0004_missed"
    missed.mkdir()
    (missed / names.MISSED_JSON).write_text('{"format": "flopshot-record"}', encoding="utf-8")
    shutil.copy(_record(session, 2) / "analysis.json", missed / "analysis.json")
    with FakeOpenGolfSim() as server:
        status = _run(session, *SEND_ALL, "--spin-if-none", "3000", port=server.port)
    out = capsys.readouterr().out
    assert server.messages == [] and server.connections == 0
    assert status == session_send.EXIT_NOT_SENT  # the failed result of record 1
    assert "record 0001: not sent: analysis_2.json" in out
    assert "the result is failed (The analysis stopped with an error: test)" in out
    assert "record 0002: false trigger: never sent" in out
    assert "record 0003: bad capture: never sent" in out
    assert "record 0004: missed-shot record: never sent" in out
    assert "0 sent, 1 not sent, 3 never sent" in out


def test_a_manual_trigger_is_never_sent_and_does_not_change_the_exit_status(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _record(session, 2) / names.SHOT_JSON
    path.write_text(
        path.read_text(encoding="utf-8").replace('"trigger": "radar"', '"trigger": "manual"'),
        encoding="utf-8",
    )
    with FakeOpenGolfSim() as server:
        status = _run(session, *SEND_ALL, port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_OK
    assert len(server.messages) == 2
    assert "record 0002: manual trigger: never sent" in out


def test_the_capture_checks_are_not_a_gate_for_a_recorded_result(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Record 1 of this session fails the check "ball seen in both cameras" of the capture
    (small images). The analysis found the ball: the record goes, with a note."""
    with FakeOpenGolfSim() as server:
        assert _run(session, *SEND_ALL, "--records", "1", port=server.port) == 0
    out = capsys.readouterr().out
    assert len(server.messages) == 1
    assert "capture checks: ball not seen in both cameras (a gate of the live output only)" in out


# ---------------------------------------------------------------- dry run, errors, the session


def test_dry_run_opens_no_connection_and_shows_each_payload(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeOpenGolfSim() as server:
        status = _run(session, "--dry-run", *SEND_ALL, port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_OK
    assert server.connections == 0 and server.messages == []
    payloads = [json.loads(line) for line in out.splitlines() if line.startswith("  {")]
    assert len(payloads) == SHOTS
    for record_dir, payload in zip(_records(session), payloads, strict=True):
        speed = _current(record_dir)["shot"]["ball_speed_mps"]["value"]
        assert payload["type"] == "shot" and payload["unit"] == "imperial"
        assert payload["shot"]["ballSpeed"] == pytest.approx(speed / 0.44704, rel=1e-12)
    assert "3 would be sent (dry run: no connection)" in out


def test_an_unreachable_server_gives_exit_1_and_no_traceback(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])  # nobody listens on it after the close
    status = _run(session, *SEND_ALL, "--timeout", "0.5", port=port)
    captured = capsys.readouterr()
    assert status == session_send.EXIT_NOT_SENT
    assert "Traceback" not in captured.out + captured.err
    assert "record 0001: send failed: " in captured.out
    # The command does not try again for each record after the connection failed.
    assert "record 0002: not sent: no connection (record 0001)" in captured.out
    assert "record 0003: not sent: no connection (record 0001)" in captured.out
    assert "0 sent, 3 not sent" in captured.out


def test_a_send_changes_nothing_in_the_session_and_takes_no_lock(session: Path) -> None:
    before = _snapshot(session)
    assert LOCK_FILE not in before
    with FakeOpenGolfSim() as server:
        assert _run(session, *SEND_ALL, port=server.port) == session_send.EXIT_OK
        assert len(server.messages) == SHOTS
    assert _snapshot(session) == before


def test_a_send_works_while_an_app_has_the_session_open_but_analyse_does_not_write(
    written: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _copy(written, tmp_path)
    lock = SessionLock.acquire(folder)
    try:
        assert _run(folder, "--analyse", "--dry-run", *SEND_ALL) == session_send.EXIT_SESSION
        captured = capsys.readouterr()
        assert "is in use by another FlopShot app" in captured.err
        assert all(analysis_files(r) == [] for r in _records(folder))
        # Without --analyse the command only reads.
        assert _run(folder, "--dry-run", *SEND_ALL) == session_send.EXIT_NOT_SENT
        assert "no analysis result (give --analyse)" in capsys.readouterr().out
    finally:
        lock.release()


def test_analyse_does_only_the_records_without_a_result(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = {r.name: [p.name for _, p in analysis_files(r)] for r in _records(session)}
    assert _run(session, "--analyse", "--dry-run", *SEND_ALL) == session_send.EXIT_OK
    out = capsys.readouterr().out
    assert "Analysis: each selected shot record has a result." in out
    assert {r.name: [p.name for _, p in analysis_files(r)] for r in _records(session)} == before


def test_bad_arguments_and_a_folder_that_is_not_a_session(
    session: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _run(tmp_path / "nothing") == session_send.EXIT_SESSION
    assert _run(session / names.RECORDS_DIR) == session_send.EXIT_SESSION
    assert _run(session, port=0) == session_send.EXIT_BAD_ARGUMENT
    for bad in (["--records", "3-1"], ["--spin-if-none", "-5"], ["--timeout", "0"]):
        with pytest.raises(SystemExit) as stop:
            _run(session, *bad)
        assert stop.value.code == session_send.EXIT_BAD_ARGUMENT
    assert _run(session, "--records", "2,9", "--dry-run", *SEND_ALL) == 1
    assert "Not in the session: 9." in capsys.readouterr().out


def test_the_help_says_that_the_send_is_an_explicit_action_not_the_live_output() -> None:
    text = session_send.build_parser().format_help()
    assert "explicit action of the user, not the live output" in " ".join(text.split())


def test_the_command_is_in_the_project_file_and_installed() -> None:
    project = tomllib.loads((HOST / "pyproject.toml").read_text(encoding="utf-8"))
    script = "flopshot.output.session_send:main"
    assert project["project"]["scripts"]["flopshot-opengolfsim-send"] == script
    from importlib.metadata import entry_points

    scripts = {e.name: e.value for e in entry_points(group="console_scripts")}
    assert scripts.get("flopshot-opengolfsim-send") == script


# ---------------------------------------------------------------- the review corrections


def _set_shot_json(record_dir: Path, **fields: Any) -> None:
    """Change top-level fields of ``shot.json``."""
    path = record_dir / names.SHOT_JSON
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(fields)
    path.write_text(json.dumps(data), encoding="utf-8")


def _set_result(record_dir: Path, **fields: Any) -> None:
    """Change top-level fields of the current result file of the record (a test only)."""
    run, path = analysis_files(record_dir)[-1]
    data = read_analysis_file(path)
    data.update(fields)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_a_value_that_cannot_be_converted_stops_only_its_record(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = _record(session, 1)
    values = _measured(one)
    values["ball_speed_mps"] = (1e308, "measured")  # finite, but not finite in mph
    _add_result(one, **values)
    with FakeOpenGolfSim() as server:
        status = _run(session, *SEND_ALL, port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_NOT_SENT
    assert "record 0001: not sent: analysis_2.json" in out
    assert "the values cannot be converted for OpenGolfSim (ball_speed_mph must be finite)" in out
    assert len(server.messages) == 2
    assert "record 0002: sent" in out and "record 0003: sent" in out
    assert f"Session {session.name}: 2 sent, 1 not sent, 0 never sent" in out


def test_an_error_in_the_handling_of_one_record_does_not_stop_the_run(
    session: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real_current, real_describe = session_send.current_result, session_send.describe

    def current(record_dir: Path) -> session_send.CurrentResult:
        if record_dir.name.startswith("0001"):
            raise KeyError("a test error while reading")
        return real_current(record_dir)

    def describe(data: dict[str, Any], *args: Any) -> str:
        if data["record"] == 2:
            raise RuntimeError("a test error while describing")
        return real_describe(data, *args)

    monkeypatch.setattr(session_send, "current_result", current)
    monkeypatch.setattr(session_send, "describe", describe)
    with FakeOpenGolfSim() as server:
        status = _run(session, *SEND_ALL, port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_NOT_SENT
    assert "record 0001: not sent: an error in the handling of the record: KeyError" in out
    assert "record 0002: not sent: an error in the handling of the record: RuntimeError" in out
    assert "record 0003: sent" in out and len(server.messages) == 1
    assert f"Session {session.name}: 1 sent, 2 not sent, 0 never sent" in out


def test_the_synthetic_session_has_the_shot_trigger_radar(analysed: Path) -> None:
    for record_dir in _records(analysed):
        data = json.loads((record_dir / names.SHOT_JSON).read_text(encoding="utf-8"))
        assert data["trigger"] == "radar"


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"trigger": "Manual"}, "manual trigger ('Manual'): never sent"),
        ({"trigger": " MANUAL"}, "manual trigger (' MANUAL'): never sent"),
        ({"trigger": "button"}, "unknown trigger 'button' (only radar or mic is a shot trigger)"),
        ({"trigger": "Radar"}, "unknown trigger 'Radar' (only radar or mic is a shot trigger)"),
        ({"trigger": 7}, "unknown trigger 7 (only radar or mic is a shot trigger)"),
        (
            {"trigger": None, "controller_record": None},
            "no trigger in the record (only radar or mic is a shot trigger): never sent",
        ),
    ],
)
def test_a_record_without_a_shot_trigger_is_never_sent(
    session: Path, capsys: pytest.CaptureFixture[str], fields: dict[str, Any], reason: str
) -> None:
    _set_shot_json(_record(session, 2), **fields)
    with FakeOpenGolfSim() as server:
        status = _run(session, *SEND_ALL, port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_OK
    assert f"record 0002: {reason}" in out
    assert len(server.messages) == 2
    assert "2 sent, 0 not sent, 1 never sent" in out


def test_the_trigger_of_the_controller_record_counts_when_shot_json_has_none(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    record_dir = _record(session, 2)
    data = json.loads((record_dir / names.SHOT_JSON).read_text(encoding="utf-8"))
    assert data["controller_record"]["trigger"] == "radar"
    _set_shot_json(record_dir, trigger=None)
    with FakeOpenGolfSim() as server:
        assert _run(session, *SEND_ALL, "--records", "2", port=server.port) == 0
        assert len(server.messages) == 1
    controller = dict(data["controller_record"], trigger="mic")
    _set_shot_json(record_dir, trigger=None, controller_record=controller)
    with FakeOpenGolfSim() as server:
        assert _run(session, *SEND_ALL, "--records", "2", port=server.port) == 0
        assert len(server.messages) == 1
    controller["trigger"] = "manual"
    _set_shot_json(record_dir, trigger=None, controller_record=controller)
    assert _run(session, *SEND_ALL, "--records", "2", "--dry-run") == 0
    assert "record 0002: manual trigger: never sent" in capsys.readouterr().out


def test_the_reason_texts_of_is_eligible_record_are_the_ones_this_command_reads(
    analysed: Path,
) -> None:
    """``session_send`` classes the records by the reason texts of ``is_eligible_record``
    (flopshot.output.integration). A change of a text there must fail here."""
    from flopshot.output.integration import is_eligible_record
    from flopshot.storage.model import Labels, MissedRecord
    from flopshot.storage.reader import read_shot

    base = read_shot(_record(analysed, 2))
    assert base.controller_record is not None

    def changed(**fields: Any) -> object:
        return dataclasses.replace(base, **fields)

    missed = MissedRecord(
        number=9,
        session_id=base.session_id,
        created_utc=base.created_utc,
        app=base.app,
        controller=base.controller,
        clock=None,
        press_utc=base.created_utc,
    )
    passed = {"verdict": "pass"}
    cases = [
        (missed, session_send.REASON_MISSED),
        (object(), session_send.REASON_NOT_SHOT),
        (changed(controller_record=None), session_send.REASON_INCOMPLETE),
        (changed(labels=Labels(false_trigger=True)), session_send.REASON_FALSE_TRIGGER),
        (changed(labels=Labels(bad_capture=True)), session_send.REASON_BAD_CAPTURE),
        (changed(trigger="manual"), session_send.REASON_MANUAL),
        (changed(checks={"verdict": "fail"}), session_send.REASON_CHECKS_FAILED),
        (changed(checks=passed), session_send.REASON_NOT_SEEN),
    ]
    for record, reason in cases:
        assert is_eligible_record(record) == (False, reason)
    assert session_send.REASON_MISSED == "missed record"
    assert session_send.REASON_NOT_SHOT == "not a shot record"
    assert session_send.REASON_INCOMPLETE == "incomplete controller record"
    assert session_send.REASON_FALSE_TRIGGER == "false trigger"
    assert session_send.REASON_BAD_CAPTURE == "bad capture"
    assert session_send.REASON_MANUAL == "manual trigger"
    assert session_send.REASON_CHECKS_FAILED == "capture checks failed"
    assert session_send.REASON_NOT_SEEN == "ball not seen in both cameras"
    assert set(session_send.LIVE_ONLY_REASONS) == {
        "incomplete controller record",
        "capture checks failed",
        "ball not seen in both cameras",
    }


def test_a_refusal_of_opengolfsim_is_told_from_a_connection_that_failed() -> None:
    """The type ``ShotRefused`` tells it, not the ``errno`` and not the text."""

    class Output:
        def __init__(self, error: Exception) -> None:
            self.error = error

        def send_now(self, shot: OpenGolfSimShot) -> None:
            raise self.error

    def send(error: Exception) -> tuple[bool, str, str]:
        shot = OpenGolfSimShot(150.0, 12.5)
        line = session_send.RecordLine(1, session_send.SENT, "the values", shot)
        go_on = session_send._send(cast(OpenGolfSimOutput, Output(error)), line)
        return go_on, line.outcome, line.text

    not_sent = session_send.NOT_SENT
    refused = "OpenGolfSim refused the shot: Bad shot; the values"
    assert send(ShotRefused("Bad shot")) == (True, not_sent, refused)
    # Each other error is a connection that failed: the command does not try the next records.
    for error in (
        ConnectionError("no errno"),
        ConnectionError(10054, "with an errno"),
        ConnectionRefusedError(10061, "refused"),
        ConnectionResetError(),
        TimeoutError("timed out"),
        OSError("other"),
    ):
        assert send(error) == (False, not_sent, f"send failed: {error}; the values")


def test_spin_if_none_accepts_0_to_15000_rpm_only(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert session_send.MAX_SPIN_IF_NONE_RPM == 15000
    for bad in ("1e9", "15000.5", "-1", "nan", "inf", "x"):
        with pytest.raises(SystemExit) as stop:
            _run(session, "--spin-if-none", bad, "--dry-run")
        assert stop.value.code == session_send.EXIT_BAD_ARGUMENT
    assert "from 0 to 15000 rpm" in capsys.readouterr().err
    for good in ("0", "15000"):
        assert _run(session, *SEND_ALL, "--spin-if-none", good, "--dry-run") == 0
    help_text = " ".join(session_send.build_parser().format_help().split())
    assert "0 to 15000 rpm" in help_text


def test_a_large_record_range_builds_no_numbers_and_names_only_a_few(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    start = time.perf_counter()
    status = _run(session, "--records", "2-10000000000", "--dry-run", *SEND_ALL)
    assert time.perf_counter() - start < 10.0
    out = capsys.readouterr().out
    assert status == session_send.EXIT_NOT_SENT
    assert "record 0001" not in out
    assert "record 0002: would send" in out and "record 0003: would send" in out
    assert "Not in the session: 4, 5, 6, 7, 8 and 9999999992 more (9999999997 in all)." in out


def test_an_answer_that_is_not_understood_says_that_the_shot_arrived(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with FakeOpenGolfSim(answer=b"garbage \xff\n") as server:
        status = _run(session, *SEND_ALL, port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_NOT_SENT
    # Each shot arrived: the command does not stop at the first answer.
    assert len(server.messages) == SHOTS
    for number in range(1, SHOTS + 1):
        assert (
            f"record {number:04d}: delivered, but the answer of OpenGolfSim is not understood"
            in out
        )
    assert out.count("Do not send this record again blindly: look in OpenGolfSim first") == 3
    assert f"Session {session.name}: 0 sent, 0 not sent, 0 never sent" in out
    assert "3 delivered with an answer of OpenGolfSim that is not understood" in out


def test_a_refusal_of_one_shot_does_not_stop_the_next_records(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    answer = b'{"status":400,"error":"Unable to parse payload"}\n'
    with FakeOpenGolfSim(answer=answer) as server:
        status = _run(session, *SEND_ALL, port=server.port)
    out = capsys.readouterr().out
    assert status == session_send.EXIT_NOT_SENT
    assert len(server.messages) == SHOTS
    assert out.count("OpenGolfSim refused the shot: Unable to parse payload") == SHOTS
    assert "0 sent, 3 not sent" in out


def test_the_gap_is_kept_between_two_sent_shots(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gap = 0.3
    with FakeOpenGolfSim() as server:
        assert _run(session, *SEND_ALL, "--gap", str(gap), port=server.port) == 0
    times = server.arrivals
    assert len(times) == SHOTS
    for before, after in zip(times, times[1:], strict=False):
        assert gap * 0.9 <= after - before < gap + 2.0
    assert "0.3 s between two shots" in capsys.readouterr().out


def test_the_gap_waits_only_between_two_sends(session: Path) -> None:
    waits: list[float] = []
    rules = session_send.SendRules(allow_estimated=True, missing_hla_as_zero=True)
    session_send.run_send(session, rules=rules, dry_run=True, sleep=waits.append)
    assert waits == []  # no wait in a dry run
    with FakeOpenGolfSim() as server:
        summary = session_send.run_send(session, port=server.port, rules=rules, sleep=waits.append)
    assert summary.count(session_send.SENT) == SHOTS
    # The default gap, before the second and the third shot; no wait after the last.
    assert len(waits) == SHOTS - 1
    assert all(session_send.DEFAULT_GAP_S - 1.0 < w <= session_send.DEFAULT_GAP_S for w in waits)
    assert session_send.DEFAULT_GAP_S == 5.0


def test_the_gap_has_limits(session: Path) -> None:
    for bad in ("-0.1", "61", "nan", "x"):
        with pytest.raises(SystemExit) as stop:
            _run(session, "--gap", bad, "--dry-run")
        assert stop.value.code == session_send.EXIT_BAD_ARGUMENT
    assert _run(session, *SEND_ALL, "--gap", "60", "--dry-run") == 0
    with pytest.raises(ValueError, match="gap"):
        session_send.run_send(session, gap_s=-1.0, dry_run=True)


def test_a_result_of_an_unknown_origin_is_not_sent(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _set_result(_record(session, 1), origin="imported")
    assert _run(session, *SEND_ALL, "--dry-run") == session_send.EXIT_NOT_SENT
    out = capsys.readouterr().out
    assert "record 0001: not sent: analysis.json (origin imported" in out
    assert "the origin 'imported' is not known (known: live, replay, benchmark)" in out


def test_a_partial_result_with_measured_values_names_the_real_reason(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = _record(session, 1)
    _add_result(one, **_measured(one))
    _set_result(one, result="partial")
    assert _run(session, "--records", "1", "--dry-run") == session_send.EXIT_NOT_SENT
    out = capsys.readouterr().out
    assert "the result is partial (give --allow-estimated to send it)" in out
    assert "refused the file" not in out
    assert _run(session, "--records", "1", "--allow-estimated", "--dry-run") == 0


def test_a_spin_axis_with_an_unknown_status_is_not_sent_as_0(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = _record(session, 1)
    _add_result(one, spin_axis_deg=(None, "guessed"))
    assert _run(session, *SEND_ALL, "--records", "1", "--dry-run") == 1
    assert "the spin axis is guessed (only none is sent as 0)" in capsys.readouterr().out


def test_a_value_that_is_not_a_finite_number_names_the_value(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = _record(session, 1)
    _add_result(one, spin_axis_deg=("12", "estimated"))
    assert _run(session, *SEND_ALL, "--records", "1", "--dry-run") == 1
    assert "the spin axis has no valid value ('12')" in capsys.readouterr().out


def test_a_value_out_of_the_plausible_range_is_not_sent_and_the_line_names_it(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = _record(session, 1)
    values = _measured(one)
    values["vla_deg"] = (70.0, "measured")
    _add_result(one, **values)
    assert _run(session, *SEND_ALL, "--records", "1", "--dry-run") == 1
    out = capsys.readouterr().out
    assert "record 0001: not sent: analysis_2.json" in out
    assert "the VLA 70 deg is out of the plausible range (-10 to 60 deg)" in out


def test_a_result_without_a_version_number_does_not_count_and_the_line_tells_it(
    session: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    one = _record(session, 1)
    newer = _add_result(one)  # run 2
    (one / analysis_file_name(2)).write_text(
        json.dumps(dict(newer, analysis_version="1.0.0-dev")), encoding="utf-8"
    )
    assert _run(session, *SEND_ALL, "--records", "1", "--dry-run") == 0
    out = capsys.readouterr().out
    assert "record 0001: would send analysis.json (origin replay" in out
    note = "analysis_2.json does not count: its analysis_version '1.0.0-dev' is not a version"
    assert note in out


def test_the_help_says_that_each_run_sends_each_shot_again() -> None:
    text = " ".join(session_send.build_parser().format_help().split())
    assert "each run sends each selected shot again" in text
    assert "the right value is not measured on OpenGolfSim yet" in text
