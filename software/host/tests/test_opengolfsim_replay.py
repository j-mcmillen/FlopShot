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

import hashlib
import json
import shutil
import socket
import subprocess
import sys
import threading
import tomllib
from pathlib import Path
from typing import Any

import pytest

from flopshot.analysis import cli as analysis_cli
from flopshot.output import session_send
from flopshot.output.integration import MPS_PER_MPH
from flopshot.storage import names
from flopshot.storage.lock import LOCK_FILE, SessionLock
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
    OpenGolfSim does, and answers each shot line."""

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(8)
        self._sock.settimeout(0.1)
        self.port = int(self._sock.getsockname()[1])
        self.messages: list[dict[str, Any]] = []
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
                    self.messages.append(json.loads(line.decode("utf-8")))
                conn.sendall(b'{"Code":200,"Message":"Shot received"}\n')
            except OSError:
                return


# ---------------------------------------------------------------- the session


@pytest.fixture(scope="module")
def written(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The synthetic session without analysis results."""
    root = tmp_path_factory.mktemp("ogs-written")
    spec = full_swing_session(seed=31, shots=SHOTS, scale=0.25, distance_m=0.6, name="ogs")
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
    args = [str(folder), *extra]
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
        assert sent["spinSpeed"] == pytest.approx(truth["spin_rate_rpm"], rel=0.25)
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


def test_the_command_module_does_not_import_qt() -> None:
    code = (
        "import sys\n"
        "import flopshot.output.session_send\n"
        "flopshot.output.session_send.build_parser().parse_args(['x', '--records', '1-3'])\n"
        "bad = [m for m in sys.modules if m.startswith(('PySide', 'PyQt', 'shiboken'))]\n"
        "assert not bad, bad\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_the_command_is_in_the_project_file_and_installed() -> None:
    project = tomllib.loads((HOST / "pyproject.toml").read_text(encoding="utf-8"))
    script = "flopshot.output.session_send:main"
    assert project["project"]["scripts"]["flopshot-opengolfsim-send"] == script
    from importlib.metadata import entry_points

    scripts = {e.name: e.value for e in entry_points(group="console_scripts")}
    assert scripts.get("flopshot-opengolfsim-send") == script
