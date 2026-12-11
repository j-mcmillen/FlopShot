"""Tests for OpenGolfSim capture integration (issue #59)."""

from __future__ import annotations

import contextlib
import json
import socket
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from conftest import EXAMPLE
from core_rig import Rig, ball_image
from integration_rig import Events, SimSetup, session_folder

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.core.config import CoreConfig
from flopshot.link.protocol import dumps_record
from flopshot.link.transport import TcpTransport
from flopshot.output import (
    MPS_PER_MPH,
    OpenGolfSimBridge,
    OpenGolfSimConfig,
    OpenGolfSimOutput,
    OpenGolfSimShot,
    OpenGolfSimSnapshot,
    ShotResult,
    is_eligible_record,
    load_live_analysis_result,
    shot_result_from_analysis,
)
from flopshot.runner import cli as runner_cli
from flopshot.sim import settings as sim_settings
from flopshot.sim.records import ShotRun, shot_records
from flopshot.storage.model import (
    AppInfo,
    ControllerInfo,
    Labels,
    MissedRecord,
    RadarInfo,
    ShotRecord,
)
from flopshot.storage.reader import read_shot
from flopshot.storage.writer import WriteResult, WriteState


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _passing_checks(*, ball_a: bool = True, ball_b: bool = True) -> dict[str, Any]:
    return {
        "version": 1,
        "verdict": "pass",
        "results": [
            {"name": "frame_a", "pass": True, "required": True, "value": None, "text": "ok"},
            {"name": "frame_b", "pass": True, "required": True, "value": None, "text": "ok"},
            {"name": "ball_seen_a", "pass": ball_a, "required": False, "value": 3, "text": "ok"},
            {"name": "ball_seen_b", "pass": ball_b, "required": False, "value": 3, "text": "ok"},
        ],
    }


def _shot_record(
    number: int = 1,
    *,
    trigger: str = "radar",
    verdict: str = "pass",
    false_trigger: bool = False,
    bad_capture: bool = False,
    ball_a: bool = True,
    ball_b: bool = True,
    lost_controller: bool = False,
) -> ShotRecord:
    checks = _passing_checks(ball_a=ball_a, ball_b=ball_b)
    checks["verdict"] = verdict
    return ShotRecord(
        number=number,
        session_id="sess-1",
        created_utc="2026-12-20T19:30:35.000000Z",
        app=AppInfo("0.1.0"),
        controller=ControllerInfo("0.4.0", 2, 1, 1, number),
        trigger=trigger,
        clock=None,
        controller_record=None
        if lost_controller
        else {"t": "shot", "id": number, "trigger": trigger},
        checks=checks,
        labels=Labels(false_trigger=false_trigger, bad_capture=bad_capture),
        radar=RadarInfo(status="ok"),
    )


class _StubServer:
    """Persistent + per-shot TCP receiver mimicking live OpenGolfSim behavior."""

    def __init__(self, *, send_result: bool = True) -> None:
        self.port = free_port()
        self.send_result = send_result
        self.messages: list[dict[str, Any]] = []
        self.raw_chunks: list[bytes] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", self.port))
        self._sock.listen(4)
        self._sock.settimeout(0.1)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._conns: list[threading.Thread] = []

    def start(self) -> _StubServer:
        self._thread.start()
        return self

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle_conn, args=(conn,), daemon=True)
            self._conns.append(t)
            t.start()

    def _handle_conn(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(0.1)
            buf = b""
            while not self._stop.is_set():
                try:
                    chunk = conn.recv(4096)
                except TimeoutError:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                with self._lock:
                    self.raw_chunks.append(chunk)
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    text = raw.decode("utf-8", errors="replace").strip()
                    if not text:
                        continue
                    try:
                        obj = json.loads(text)
                    except json.JSONDecodeError:
                        conn.sendall(b'{"status":400,"error":"Unable to parse payload"}\n')
                        continue
                    with self._lock:
                        self.messages.append(obj)
                    if obj.get("type") == "shot":
                        echo = {"type": "shot", "shot": obj["shot"]}
                        conn.sendall(
                            (json.dumps(echo, separators=(",", ":")) + "\n").encode("utf-8")
                        )
                        if self.send_result:
                            res = {
                                "type": "result",
                                "data": {
                                    "result": {
                                        "carry": 212.2,
                                        "total": 230.6,
                                        "roll": 18.4,
                                        "apex": 24.2,
                                        "lateral": 0.0,
                                    }
                                },
                            }
                            conn.sendall(
                                (json.dumps(res, separators=(",", ":")) + "\n").encode("utf-8")
                            )

    def shots(self) -> list[dict[str, Any]]:
        with self._lock:
            return [m for m in self.messages if m.get("type") == "shot"]

    def device_messages(self) -> list[dict[str, Any]]:
        with self._lock:
            return [m for m in self.messages if m.get("type") == "device"]

    def wait_shots(self, count: int, timeout_s: float = 5.0) -> list[dict[str, Any]]:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            found = self.shots()
            if len(found) >= count:
                return found
            time.sleep(0.02)
        pytest.fail(f"expected {count} shots, got {len(self.shots())}")

    def close(self) -> None:
        self._stop.set()
        with contextlib.suppress(OSError):
            self._sock.close()
        self._thread.join(2.0)
        for t in self._conns:
            t.join(1.0)


# ------------------------------------------------------------------ ShotResult & analysis.json


def test_shot_result_conversion_and_validation() -> None:
    res = ShotResult(
        ball_speed_mps=np.float32(67.056),  # 150.0 mph
        vla_deg=12.5,
        hla_deg=-2.5,
        spin_rate_rpm=0.0,
        spin_axis_deg=0.0,
        club_speed_mps=44.704,
    )
    ogs = res.to_opengolfsim()
    assert ogs.ball_speed_mph == pytest.approx(67.056 / MPS_PER_MPH, rel=1e-5)
    assert ogs.vertical_launch_angle_deg == 12.5
    assert ogs.horizontal_launch_angle_deg == -2.5
    assert "clubSpeed" not in ogs.to_payload()["shot"]  # type: ignore[operator]

    with pytest.raises(ValueError, match="negative"):
        ShotResult(ball_speed_mps=-1.0, vla_deg=12.0)
    with pytest.raises(ValueError, match="negative"):
        ShotResult(ball_speed_mps=50.0, vla_deg=12.0, club_speed_mps=-0.1)


def test_example_analysis_json_parsing_and_filters() -> None:
    example_path = EXAMPLE / "records" / "0001_shot" / "analysis.json"
    data = json.loads(example_path.read_text(encoding="utf-8"))

    result = shot_result_from_analysis(data)
    assert result is not None
    assert result.ball_speed_mps == pytest.approx(52.3)
    assert result.vla_deg == pytest.approx(17.8)
    assert result.hla_deg == pytest.approx(-1.6)
    assert result.spin_rate_rpm == pytest.approx(7100.0)
    assert result.spin_axis_deg == 0.0  # status == "none" -> 0.0
    assert result.club_speed_mps == pytest.approx(38.1)
    assert result.record_number == 1
    assert result.analysis_file == "analysis.json"

    # Non-live origin must be rejected by default (shot-record-format.md §12.9).
    for origin in ("replay", "benchmark"):
        other = {**data, "origin": origin}
        assert shot_result_from_analysis(other) is None

    # Estimated ball_speed_mps rejected unless allow_estimated=True.
    est = json.loads(json.dumps(data))
    est["shot"]["ball_speed_mps"]["status"] = "estimated"
    assert shot_result_from_analysis(est) is None
    assert shot_result_from_analysis(est, allow_estimated=True) is not None

    # Failed result rejected.
    failed = {**data, "result": "failed"}
    assert shot_result_from_analysis(failed) is None


def test_load_live_analysis_result_handles_missing_and_corrupt(tmp_path: Path) -> None:
    assert load_live_analysis_result(tmp_path) is None
    (tmp_path / "analysis.json").write_text("{not json", encoding="utf-8")
    assert load_live_analysis_result(tmp_path) is None


# ------------------------------------------------------------------ eligibility & queue cap


def test_record_eligibility_rules() -> None:
    assert is_eligible_record(_shot_record())[0] is True
    assert is_eligible_record(_shot_record(trigger="mic"))[0] is True
    assert is_eligible_record(_shot_record(trigger="manual")) == (False, "manual trigger")
    assert is_eligible_record(_shot_record(trigger="manual"), allow_manual=True)[0] is True
    assert is_eligible_record(_shot_record(false_trigger=True)) == (False, "false trigger")
    assert is_eligible_record(_shot_record(bad_capture=True)) == (False, "bad capture")
    assert is_eligible_record(_shot_record(verdict="fail")) == (False, "capture checks failed")
    assert is_eligible_record(_shot_record(ball_a=False)) == (
        False,
        "ball not seen in both cameras",
    )
    assert is_eligible_record(_shot_record(lost_controller=True)) == (
        False,
        "incomplete controller record",
    )
    assert is_eligible_record(
        MissedRecord(
            number=2,
            session_id="s",
            created_utc="2026-12-20T19:30:35.000000Z",
            app=AppInfo("0.1.0"),
            controller=ControllerInfo("0.4.0", 2, 1, 1),
            clock=None,
            press_utc="2026-12-20T19:30:35.000000Z",
            status="ok",
        )
    ) == (
        False,
        "missed record",
    )


def test_queue_cap_drops_oldest_when_full(monkeypatch: pytest.MonkeyPatch) -> None:
    statuses: list[str] = []
    started = threading.Event()
    release = threading.Event()
    sent: list[float] = []

    out_client = OpenGolfSimOutput("127.0.0.1", free_port(), max_queue=2, on_status=statuses.append)

    def slow_send(shot: OpenGolfSimShot) -> dict[str, object]:
        sent.append(shot.ball_speed_mph)
        started.set()
        release.wait(2.0)
        return {"status": 200, "message": "ok"}

    monkeypatch.setattr(out_client, "_send_now", slow_send)
    out_client.submit(OpenGolfSimShot(100.0, 12.0))
    assert started.wait(2.0)
    out_client.submit(OpenGolfSimShot(110.0, 12.0))
    out_client.submit(OpenGolfSimShot(120.0, 12.0))
    out_client.submit(OpenGolfSimShot(130.0, 12.0))  # drops 110.0
    release.set()
    assert out_client.flush(2.0) is True
    assert out_client.close() is True
    assert sent == [100.0, 120.0, 130.0]
    assert any("dropped oldest queued shot" in s for s in statuses)


# ------------------------------------------------------------------ persistent mode


def test_persistent_mode_sends_device_ready_spaces_writes_and_reads_events() -> None:
    server = _StubServer().start()
    statuses: list[str] = []
    events: list[dict[str, object]] = []
    client = OpenGolfSimOutput(
        "127.0.0.1",
        server.port,
        timeout_s=1.0,
        persistent=True,
        on_status=statuses.append,
        on_event=events.append,
    )
    try:
        client.start()
        client.submit(OpenGolfSimShot(150.0, 12.5, -2.5, 0.0, 0.0))
        client.set_device_status("busy")
        client.set_device_status("ready")
        client.submit(OpenGolfSimShot(155.0, 13.0, 1.0, 2500.0, 0.0))
        assert client.flush(5.0) is True
        shots = server.wait_shots(2)
        assert len(shots) == 2
        assert server.device_messages()[0] == {"type": "device", "status": "ready"}
        deadline = time.monotonic() + 2.0
        while not any(e.get("type") == "result" for e in events) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert any(e.get("type") == "result" for e in events)
        assert "connected" in statuses
        assert any(s == "sent: shot echoed" for s in statuses)
    finally:
        assert client.close() is True
        server.close()


def test_the_bridge_gives_one_message_for_each_change_of_the_connection_state() -> None:
    """Review of #171: a server that accepts and closes gave about 15000 messages in 5 s."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(50)
    listener.settimeout(0.05)
    port = int(listener.getsockname()[1])
    stop = threading.Event()
    accepts = [0]

    def accept_and_close() -> None:
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            accepts[0] += 1
            conn.close()

    thread = threading.Thread(target=accept_and_close, daemon=True)
    thread.start()
    snaps: list[OpenGolfSimSnapshot] = []
    msgs: list[tuple[str, str]] = []
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=port, timeout_s=0.5),
        on_status=snaps.append,
        on_message=lambda lvl, txt: msgs.append((lvl, txt)),
    )
    try:
        time.sleep(2.5)
    finally:
        bridge.close()
        stop.set()
        thread.join(2.0)
        listener.close()
    # The default back-off: connects at about 0, 2 and maybe 6 s.
    assert 1 <= accepts[0] <= 3
    assert len(msgs) <= 2 * accepts[0]
    assert len(snaps) <= 2 * accepts[0] + 4
    warnings = [txt for lvl, txt in msgs if lvl == "warning"]
    assert all(txt.startswith("OpenGolfSim disconnected") for txt in warnings)


class _SilentServer:
    """Accepts connections, reads, never answers; counts the connections that the client
    closed."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(64)
        self.sock.settimeout(0.05)
        self.port = int(self.sock.getsockname()[1])
        self.accepts = 0
        self.ended = 0
        self.shot_lines = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with self._lock:
                self.accepts += 1
            threading.Thread(target=self._read, args=(conn,), daemon=True).start()

    def _read(self, conn: socket.socket) -> None:
        conn.settimeout(0.05)
        with conn:
            while not self._stop.is_set():
                try:
                    chunk = conn.recv(4096)
                except TimeoutError:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                with self._lock:
                    self.shot_lines += chunk.count(b'"type":"shot"')
        with self._lock:
            self.ended += 1

    def open_connections(self) -> int:
        with self._lock:
            return self.accepts - self.ended

    def close(self) -> None:
        self._stop.set()
        self._thread.join(2.0)
        self.sock.close()


def _wait(predicate: Any, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


def _ogs_threads() -> int:
    return sum(1 for t in threading.enumerate() if t.name == "flopshot-opengolfsim")


def test_configure_returns_at_once_while_the_worker_waits_for_an_answer() -> None:
    """Review of #171: configure(disabled) blocked the core thread for 1.82 s."""
    server = _SilentServer()
    config = OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=2.0)
    bridge = OpenGolfSimBridge(config)
    try:
        assert _wait(lambda: bridge.snapshot().connected, 2.0)
        assert bridge.send_test_shot(OpenGolfSimShot(140.0, 11.0)) is True
        assert _wait(lambda: server.shot_lines == 1, 2.0)  # the worker waits up to 2 s now
        started = time.monotonic()
        bridge.configure(OpenGolfSimConfig(enabled=False, host="127.0.0.1", port=server.port))
        assert time.monotonic() - started < 0.1
        assert bridge.snapshot().state == "disabled"
        # The retired worker ends by itself and its connection closes; its late statuses do
        # not change the state of the bridge.
        assert _wait(lambda: _ogs_threads() == 0, 2.0)
        assert _wait(lambda: server.open_connections() == 0, 2.0)
        assert bridge.snapshot().state == "disabled"
    finally:
        bridge.close()
        server.close()


def test_thirty_toggles_leave_no_thread_and_no_connection() -> None:
    server = _SilentServer()
    on = OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=0.5)
    off = OpenGolfSimConfig(enabled=False, host="127.0.0.1", port=server.port, timeout_s=0.5)
    before = threading.active_count()
    bridge = OpenGolfSimBridge(off)
    try:
        started = time.monotonic()
        for _ in range(30):
            bridge.configure(on)
            bridge.configure(off)
        assert time.monotonic() - started < 0.5
        assert _wait(lambda: _ogs_threads() == 0, 3.0)
        assert _wait(lambda: server.open_connections() == 0, 3.0)
        # The reader threads of the fake server end with their connections.
        assert _wait(lambda: threading.active_count() == before, 3.0)
    finally:
        bridge.close()
        server.close()


def test_close_at_the_app_end_waits_at_most_a_short_time() -> None:
    server = _SilentServer()
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=10.0)
    )
    try:
        assert _wait(lambda: bridge.snapshot().connected, 2.0)
        bridge.send_test_shot(OpenGolfSimShot(140.0, 11.0))
        assert _wait(lambda: server.shot_lines == 1, 2.0)  # the worker waits up to 10 s now
        started = time.monotonic()
        assert bridge.close() is True
        assert time.monotonic() - started < 0.5
        assert bridge.snapshot().state == "closed"
    finally:
        server.close()


def test_the_time_out_of_the_configuration_has_an_upper_limit() -> None:
    assert OpenGolfSimConfig(timeout_s=10.0).timeout_s == 10.0
    with pytest.raises(ValueError, match="timeout_s must not be more than 10 s"):
        OpenGolfSimConfig(timeout_s=10.5)


# ------------------------------------------------------------------ Core & CaptureApp integration


def test_consumer_standalone_on_core_rig(tmp_path: Path) -> None:
    server = _StubServer().start()
    snaps: list[OpenGolfSimSnapshot] = []
    msgs: list[tuple[str, str]] = []
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=1.0),
        analyzer=lambda rec: ShotResult(
            ball_speed_mps=67.056, vla_deg=12.5, record_number=rec.number
        ),
        on_status=snaps.append,
        on_message=lambda lvl, txt: msgs.append((lvl, txt)),
    )
    try:
        rig = Rig(tmp_path)
        rig.core._consumers.append(bridge)
        rig.ready()
        # 1) Eligible radar shot with ball frames -> sent
        rig.frame("a", 5.0 + 0.035, image=ball_image())
        rig.frame("b", 5.0 + 0.035, image=ball_image())
        rig.feed(rig.lines(1, 5.0), at_s=5.2)

        # 2) Manual shot -> skipped
        manual_run = ShotRun(
            2,
            "manual",
            6_000_000,
            6_000_000,
            None,
            0,
            sim_settings.default_settings(),
            14_000,
        )
        manual_lines = [
            dumps_record(r)
            for r in shot_records(
                manual_run,
                rig.radar,
                now_us=6_200_000,
                aborted=False,
                cameras=True,
                ignored_triggers=0,
            )
        ]
        rig.frame("a", 6.0 + 0.035, image=ball_image())
        rig.frame("b", 6.0 + 0.035, image=ball_image())
        rig.feed(manual_lines, at_s=6.2)

        # 3) Missed shot -> skipped
        rig.core.handle(cmd.MissedShot(t_ns=7_000_000_000))
        rig.run_jobs()

        shots = server.wait_shots(1)
        assert len(shots) == 1
        assert shots[0]["shot"]["ballSpeed"] == pytest.approx(67.056 / MPS_PER_MPH)
        assert bridge.flush(2.0) is True
        assert any(lvl == "info" and "record 1" in txt for lvl, txt in msgs)
        assert snaps[-1].last_sent_record == 1
    finally:
        bridge.close()
        server.close()


def test_core_managed_opengolfsim_and_analysis_file_delivery(tmp_path: Path) -> None:
    server = _StubServer().start()
    rig = Rig(tmp_path)
    try:
        rig.core.handle(
            cmd.SetOpenGolfSim(
                OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=1.0)
            )
        )
        rig.ready()
        rig.frame("a", 5.0 + 0.035, image=ball_image())
        rig.frame("b", 5.0 + 0.035, image=ball_image())
        rig.feed(rig.lines(1, 5.0), at_s=5.2)
        assert len(rig.writer.records) == 1
        rec = rig.writer.records[0]
        assert isinstance(rec, ShotRecord)

        # Simulate analysis.json written into the completed record folder.
        rec_dir = rig.session.records_dir / "0001_shot"
        rec_dir.mkdir(parents=True, exist_ok=True)
        example_analysis = (EXAMPLE / "records" / "0001_shot" / "analysis.json").read_text(
            encoding="utf-8"
        )
        (rec_dir / "analysis.json").write_text(example_analysis, encoding="utf-8")

        rig.core.handle(
            WriteResult(
                kind="shot",
                number=1,
                ok=True,
                path=rec_dir,
                error=None,
                seconds=0.05,
                verdict="pass",
                state=WriteState.WRITTEN,
            )
        )
        shots = server.wait_shots(1)
        assert shots[0]["shot"]["ballSpeed"] == pytest.approx(52.3 / MPS_PER_MPH)

        # Duplicate WriteResult must not double-send the same record.
        assert rig.core.opengolfsim is not None
        assert rig.core.opengolfsim.on_analysis_written(rec, rec_dir) is False
        assert rig.core.opengolfsim.flush(2.0) is True
        assert len(server.shots()) == 1

        # TeeEvent updates device status on persistent socket.
        rig.core.emit(
            out.TeeEvent(rig.clock.now_ns(), True, "", None, "closed", False, False, None)
        )
        deadline = time.monotonic() + 2.0
        while (
            not any(m.get("status") == "busy" for m in server.device_messages())
            and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        assert any(m["status"] == "busy" for m in server.device_messages())

        rig.core.emit(out.TeeEvent(rig.clock.now_ns(), True, "", None, "open", False, False, None))
        deadline = time.monotonic() + 2.0
        while (
            sum(1 for m in server.device_messages() if m.get("status") == "ready") < 2
            and time.monotonic() < deadline
        ):
            time.sleep(0.02)
        assert sum(1 for m in server.device_messages() if m.get("status") == "ready") >= 2

        # TestOpenGolfSim sends a test shot without creating a record.
        before_count = len(rig.writer.records)
        rig.core.handle(cmd.TestOpenGolfSim(OpenGolfSimShot(140.0, 11.0)))
        server.wait_shots(2)
        assert len(rig.writer.records) == before_count
        assert rig.of(out.OpenGolfSimStatus)
    finally:
        rig.core.end_session()
        server.close()


def test_capture_app_consumer_and_output_failure_isolation(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    closed_port = free_port()
    events = Events()
    app = CaptureApp(
        SessionParams(
            "ogs-fail", tmp_path, players=["Justin"], club="7i", ball="normal", player="Justin"
        ),
        TcpTransport("127.0.0.1", sim_setup.server.port),
        sim_setup.cameras,  # type: ignore[arg-type]
        config=CoreConfig(),
        listeners=[events],
        link_options={"reconnect_s": 0.2},
        opengolfsim=OpenGolfSimConfig(
            enabled=True, host="127.0.0.1", port=closed_port, timeout_s=0.1
        ),
        shot_analyzer=lambda rec: ShotResult(
            ball_speed_mps=65.0, vla_deg=12.0, record_number=rec.number
        ),
    )
    app.start()
    try:
        events.wait(out.LinkStatus, pred=lambda e: e.ready)
        events.wait(out.ArmState, pred=lambda e: e.state != "stopped" and not e.unconfirmed)
        events.wait(out.CameraStatus, 2, pred=lambda e: e.connected)
        sim_setup.server.controller.test_ready()
        assert sim_setup.server.controller.inject_shot() is True
        events.wait(out.RecordWritten, pred=lambda e: e.number == 1 and e.ok)
        # Output reports failure visibly, while the shot record is saved cleanly.
        events.wait(
            out.OpenGolfSimStatus,
            pred=lambda e: e.state == "error" and e.last_error is not None,
        )
    finally:
        info = app.end()

    assert info is not None
    assert info.counts.shots == 1
    assert app.end_errors == []
    rec = read_shot(session_folder(tmp_path) / "records" / "0001_shot")
    assert rec.checks["verdict"] == "pass"
    assert not [t.name for t in threading.enumerate() if t.is_alive() and "opengolfsim" in t.name]


def test_capture_app_direct_consumer_sends_to_receiver(tmp_path: Path, sim_setup: SimSetup) -> None:
    server = _StubServer().start()
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=1.0),
        analyzer=lambda rec: ShotResult(
            ball_speed_mps=55.0, vla_deg=14.0, record_number=rec.number
        ),
    )
    events = Events()
    app = CaptureApp(
        SessionParams(
            "ogs-ok", tmp_path, players=["Justin"], club="7i", ball="normal", player="Justin"
        ),
        TcpTransport("127.0.0.1", sim_setup.server.port),
        sim_setup.cameras,  # type: ignore[arg-type]
        config=CoreConfig(),
        consumers=[bridge],
        listeners=[events],
        link_options={"reconnect_s": 0.2},
    )
    app.start()
    try:
        events.wait(out.LinkStatus, pred=lambda e: e.ready)
        events.wait(out.ArmState, pred=lambda e: e.state != "stopped" and not e.unconfirmed)
        events.wait(out.CameraStatus, 2, pred=lambda e: e.connected)
        sim_setup.server.controller.test_ready()
        assert sim_setup.server.controller.inject_shot() is True
        events.wait(out.RecordWritten, pred=lambda e: e.number == 1 and e.ok)
        shots = server.wait_shots(1)
        assert shots[0]["shot"]["ballSpeed"] == pytest.approx(55.0 / MPS_PER_MPH)
        assert bridge.flush(2.0) is True
    finally:
        app.end()
        bridge.close()
        server.close()


def test_runner_cli_opengolfsim_flags_and_describe() -> None:
    args = runner_cli.build_parser().parse_args(
        ["--sim", "--opengolfsim", "--opengolfsim-host", "127.0.0.1", "--opengolfsim-port", "3112"]
    )
    assert args.opengolfsim is True
    assert args.opengolfsim_host == "127.0.0.1"
    assert args.opengolfsim_port == 3112

    text = runner_cli.describe(
        out.OpenGolfSimStatus(1, True, True, "127.0.0.1", 3111, "sent", "OpenGolfSim: sent.")
    )
    assert text == "ogs     OpenGolfSim: sent."
