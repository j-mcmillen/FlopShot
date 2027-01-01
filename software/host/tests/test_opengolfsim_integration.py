"""Tests for OpenGolfSim capture integration (issue #59)."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import socket
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import Rig, ball_image
from helpers import EXAMPLE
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
    session_send,
    shot_result_from_analysis,
    shotvalues,
)
from flopshot.output.integration import (
    capture_check_note,
    failed_capture_checks,
    live_reason,
    practice_swing_reason,
)
from flopshot.output.opengolfsim import MIN_MESSAGE_GAP_S, SendKind, SendResult
from flopshot.output.sendstate import DeviceDecision
from flopshot.output.shotvalues import ValueRules, decide_shot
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


def _checks(*, radar: bool = True, ball_a: bool = True, ball_b: bool = True) -> dict[str, Any]:
    return {
        "version": 1,
        "verdict": "pass" if radar else "fail",
        "results": [
            {"name": "frame_a", "pass": True, "required": True, "value": None, "text": "ok"},
            {"name": "frame_b", "pass": True, "required": True, "value": None, "text": "ok"},
            {"name": "radar_data", "pass": radar, "required": True, "value": 16, "text": "ok"},
            {"name": "ball_seen_a", "pass": ball_a, "required": False, "value": 3, "text": "ok"},
            {"name": "ball_seen_b", "pass": ball_b, "required": False, "value": 3, "text": "ok"},
        ],
    }


def _shot_record(
    number: int = 1,
    *,
    trigger: str = "radar",
    radar: bool = True,
    false_trigger: bool = False,
    bad_capture: bool = False,
    ball_a: bool = True,
    ball_b: bool = True,
    lost_controller: bool = False,
) -> ShotRecord:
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
        checks=_checks(radar=radar, ball_a=ball_a, ball_b=ball_b),
        labels=Labels(false_trigger=false_trigger, bad_capture=bad_capture),
        radar=RadarInfo(status="ok"),
    )


class _StubServer:
    """Persistent + per-shot TCP receiver mimicking live OpenGolfSim behavior."""

    def __init__(self, *, send_result: bool = True) -> None:
        self.port = free_port()
        self.send_result = send_result
        self.messages: list[dict[str, Any]] = []
        #: The arrival time (time.monotonic) of each message, in the order of ``messages``.
        self.times: list[float] = []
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
                        self.times.append(time.monotonic())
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

    # The HLA of the example is "estimated": it goes only with estimated values allowed (review
    # of #171; before, an estimated HLA went also when they were not allowed).
    assert shot_result_from_analysis(data) is None
    result = shot_result_from_analysis(data, allow_estimated=True)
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


# ------------------------------------------------------------------ the rule of the values


def _analysis(
    origin: str = "live", result: str = "ok", **values: tuple[Any, str] | tuple[Any, str, str]
) -> dict[str, Any]:
    """The example analysis.json with other values: each keyword is a shot data key with
    ``(value, status)`` or ``(value, status, method)``. The base has the values of the typical
    shot of Vision 4: ball speed, VLA and HLA measured, the spin of the model, no spin axis."""
    data = json.loads((EXAMPLE / "records" / "0001_shot" / "analysis.json").read_text("utf-8"))
    data["origin"] = origin
    data["result"] = result
    shot = data["shot"]
    base: dict[str, tuple[Any, ...]] = {
        "ball_speed_mps": (60.0, "measured", "stereo"),
        "vla_deg": (14.0, "measured", "stereo"),
        "hla_deg": (2.0, "measured", "stereo"),
        "spin_rate_rpm": (6500.0, "estimated", "model"),
        "spin_axis_deg": (None, "none", None),
    }
    base.update(values)
    for key, item in base.items():
        value, status = item[0], item[1]
        method = item[2] if len(item) > 2 else ("none" if status == "none" else "stereo")
        shot[key] = {
            "value": value,
            "uncertainty": None,
            "status": status,
            "confidence": None,
            "method": method,
        }
    return data


LIVE = OpenGolfSimConfig().value_rules()
STRICT = OpenGolfSimConfig(allow_estimated=False).value_rules()


def test_the_defaults_of_the_live_output_are_the_decisions_of_the_owner() -> None:
    config = OpenGolfSimConfig()
    assert config.allow_estimated is True  # most shots are estimated today
    assert config.hla_if_none == shotvalues.HLA_IF_NONE_ZERO
    assert config.spin_if_none == shotvalues.DEFAULT_SPIN_IF_NONE == "refuse"
    with pytest.raises(ValueError, match="spin_if_none"):
        OpenGolfSimConfig(spin_if_none="guess")
    with pytest.raises(ValueError, match="spin_default_rpm"):
        OpenGolfSimConfig(spin_default_rpm=20_000.0)


def test_the_typical_shot_goes_with_the_model_spin_named_and_the_axis_0() -> None:
    for rules in (LIVE, STRICT):
        decision = decide_shot(_analysis(), rules)
        assert decision.result is not None
        assert decision.result.spin_rate_rpm == 6500.0
        assert decision.result.spin_axis_deg == 0.0
        assert decision.notes == (shotvalues.NOTE_SPIN_MODEL,)
        assert "model" in shotvalues.NOTE_SPIN_MODEL
        assert decision.debug_notes == (shotvalues.NOTE_AXIS_ZERO,)


def test_an_hla_without_value_is_sent_as_0_with_a_note() -> None:
    decision = decide_shot(_analysis(hla_deg=(None, "none")), LIVE)
    assert decision.result is not None and decision.result.hla_deg == 0.0
    assert "direction not measured: sent as 0" in decision.notes
    assert "direction not measured: sent as 0" in decision.result.notes
    refused = decide_shot(
        _analysis(hla_deg=(None, "none")), ValueRules(hla_if_none=shotvalues.HLA_IF_NONE_REFUSE)
    )
    assert refused.result is None and refused.refusal == shotvalues.REFUSE_HLA_NONE


def test_a_spin_without_value_follows_the_spin_policy() -> None:
    data = _analysis(spin_rate_rpm=(None, "none"))
    refused = decide_shot(data, LIVE)
    assert refused.result is None and refused.refusal == shotvalues.REFUSE_SPIN_NONE
    assert live_reason(refused) == "the spin rate is none: no spin: select a club"
    default = decide_shot(data, OpenGolfSimConfig(spin_if_none="default").value_rules())
    assert default.result is not None
    assert default.result.spin_rate_rpm == shotvalues.DEFAULT_SPIN_RPM
    assert default.notes == ("no spin rate: sent the default 3000 rpm",)
    zero = decide_shot(data, OpenGolfSimConfig(spin_if_none="zero").value_rules())
    assert zero.result is not None and zero.result.spin_rate_rpm == 0.0
    assert zero.notes == (shotvalues.NOTE_SPIN_ZERO,)
    # A default of 0 (``--spin-if-none 0``) does not say "sent the default 0 rpm".
    default_zero = decide_shot(
        data, ValueRules(spin_if_none=shotvalues.SPIN_IF_NONE_DEFAULT, spin_default_rpm=0.0)
    )
    assert default_zero.result is not None and default_zero.result.spin_rate_rpm == 0.0
    assert default_zero.notes == (shotvalues.NOTE_SPIN_ZERO,)


@pytest.mark.parametrize(
    ("values", "name"),
    [
        ({"ball_speed_mps": (60.0, "estimated", "radius")}, "ball speed"),
        ({"vla_deg": (14.0, "estimated", "radius")}, "VLA"),
        ({"hla_deg": (8.0, "estimated", "radius")}, "HLA"),
        # A spin method that is not "model" or "pattern" (issue #308: only these two are sent
        # with the switch off).
        ({"spin_rate_rpm": (6500.0, "estimated", "radar")}, "spin rate"),
        ({"spin_rate_rpm": (6500.0, "estimated", None)}, "spin rate"),
    ],
)
def test_an_estimated_value_goes_only_with_the_switch_on(
    values: dict[str, tuple[Any, ...]], name: str
) -> None:
    data = _analysis(**values)  # type: ignore[arg-type]
    refused = decide_shot(data, STRICT)
    assert refused.result is None
    assert refused.reason == f"the {name} is estimated"
    assert live_reason(refused).endswith("(allow estimated values to send it)")
    assert decide_shot(data, LIVE).result is not None


def test_an_estimated_pattern_spin_goes_in_both_positions_with_a_note() -> None:
    # Issue #308 (owner decision of 18 December 2026): the spin measured from a marked ball
    # with the status estimated is sent as the model spin, with a note that names it.
    data = _analysis(
        spin_rate_rpm=(3100.0, "estimated", "pattern"), spin_axis_deg=(-4.0, "estimated", "pattern")
    )
    for rules in (LIVE, STRICT):
        decision = decide_shot(data, rules)
        assert decision.result is not None, decision.reason
        assert decision.result.spin_rate_rpm == 3100.0
        assert decision.result.spin_axis_deg == -4.0
        assert decision.notes == (shotvalues.NOTE_SPIN_PATTERN,)
        assert decision.result.notes == (shotvalues.NOTE_SPIN_PATTERN,)
        assert "pattern" in shotvalues.NOTE_SPIN_PATTERN
        assert decision.debug_notes == ()
    # A measured pattern spin has no note.
    measured = _analysis(
        spin_rate_rpm=(3100.0, "measured", "pattern"), spin_axis_deg=(-4.0, "measured", "pattern")
    )
    assert decide_shot(measured, STRICT).notes == ()


def test_the_plausible_range_still_refuses_an_estimated_pattern_spin() -> None:
    # Issue #308: the ranges do not change. A measured spin axis of more than 45 degrees is
    # refused, also with the switch off.
    data = _analysis(
        spin_rate_rpm=(3100.0, "estimated", "pattern"), spin_axis_deg=(50.0, "estimated", "pattern")
    )
    for rules in (LIVE, STRICT):
        decision = decide_shot(data, rules)
        assert decision.result is None and decision.refusal == shotvalues.REFUSE_RANGE
        assert decision.reason is not None and decision.reason.startswith("the spin axis 50 deg")
    high = _analysis(spin_rate_rpm=(16_000.0, "estimated", "pattern"))
    assert decide_shot(high, STRICT).refusal == shotvalues.REFUSE_RANGE


@pytest.mark.parametrize(
    ("values", "text"),
    [
        ({"ball_speed_mps": (5000.0, "measured")}, "the ball speed 5000 m/s"),
        ({"ball_speed_mps": (100.5, "measured")}, "the ball speed 100.5 m/s"),
        ({"ball_speed_mps": (0.0, "measured")}, "the ball speed 0 m/s"),
        ({"vla_deg": (-80.0, "measured")}, "the VLA -80 deg"),
        ({"vla_deg": (61.0, "measured")}, "the VLA 61 deg"),
        ({"hla_deg": (170.0, "measured")}, "the HLA 170 deg"),
        ({"spin_rate_rpm": (1e7, "estimated", "model")}, "the spin rate 1e+07 rpm"),
        ({"spin_axis_deg": (50.0, "estimated")}, "the spin axis 50 deg"),
    ],
)
def test_a_value_out_of_its_plausible_range_is_not_sent_and_the_reason_names_it(
    values: dict[str, tuple[Any, ...]], text: str
) -> None:
    decision = decide_shot(_analysis(**values), LIVE)  # type: ignore[arg-type]
    assert decision.result is None and decision.refusal == shotvalues.REFUSE_RANGE
    assert decision.reason is not None and decision.reason.startswith(text)
    assert "out of the plausible range" in decision.reason


def test_the_limits_of_the_ranges_are_sent() -> None:
    edge = _analysis(
        ball_speed_mps=(100.0, "measured"),
        vla_deg=(60.0, "measured"),
        hla_deg=(-45.0, "measured"),
        spin_rate_rpm=(15_000.0, "estimated", "model"),
        spin_axis_deg=(45.0, "estimated"),
    )
    assert decide_shot(edge, LIVE).result is not None
    assert shotvalues.MAX_SPIN_RPM == session_send.MAX_SPIN_IF_NONE_RPM


def _bridge_with_messages(
    server_port: int, **config: Any
) -> tuple[OpenGolfSimBridge, list[OpenGolfSimSnapshot], list[tuple[str, str]]]:
    snaps: list[OpenGolfSimSnapshot] = []
    msgs: list[tuple[str, str]] = []
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(
            enabled=True, host="127.0.0.1", port=server_port, timeout_s=1.0, **config
        ),
        on_status=snaps.append,
        on_message=lambda lvl, txt: msgs.append((lvl, txt)),
    )
    return bridge, snaps, msgs


def test_a_shot_refused_for_its_values_gives_one_visible_reason(tmp_path: Path) -> None:
    server = _StubServer().start()
    bridge, snaps, msgs = _bridge_with_messages(server.port)
    try:
        folder = tmp_path / "0001_shot"
        folder.mkdir()
        (folder / "analysis.json").write_text(
            json.dumps(_analysis(spin_rate_rpm=(None, "none"))), encoding="utf-8"
        )
        assert bridge.on_analysis_written(_shot_record(1), folder) is False
        assert bridge.on_analysis_written(_shot_record(1), folder) is False  # reported once
        text = "OpenGolfSim record 1 not sent: the spin rate is none: no spin: select a club."
        assert msgs.count(("warning", text)) == 1
        assert bridge.snapshot().last_refusal == text
        assert bridge.snapshot().state == "skipped"
        assert snaps[-1].text == text
        assert server.shots() == []
    finally:
        bridge.close()
        server.close()


def test_a_shot_with_an_hla_sent_as_0_carries_the_note_in_the_status_and_the_message(
    tmp_path: Path,
) -> None:
    server = _StubServer().start()
    bridge, _snaps, msgs = _bridge_with_messages(server.port)
    try:
        folder = tmp_path / "0002_shot"
        folder.mkdir()
        (folder / "analysis.json").write_text(
            json.dumps(_analysis(hla_deg=(None, "none"))), encoding="utf-8"
        )
        assert bridge.on_analysis_written(_shot_record(2), folder) is True
        shots = server.wait_shots(1)
        assert shots[0]["shot"]["horizontalLaunchAngle"] == 0.0
        assert bridge.flush(2.0) is True
        assert _wait(lambda: bridge.snapshot().last_sent_record == 2, 2.0)
        snap = bridge.snapshot()
        assert "direction not measured: sent as 0" in snap.text
        assert "direction not measured: sent as 0" in snap.notes
        assert any(
            lvl == "info" and "record 2" in txt and "direction not measured: sent as 0" in txt
            for lvl, txt in msgs
        )
    finally:
        bridge.close()
        server.close()


def test_last_sent_shot_carries_the_payload_that_went_for_a_record_and_for_the_test_shot(
    tmp_path: Path,
) -> None:
    server = _StubServer().start()
    bridge, _snaps, _msgs = _bridge_with_messages(
        server.port, spin_if_none="default", spin_default_rpm=3200.0
    )
    try:
        folder = tmp_path / "0007_shot"
        folder.mkdir()
        (folder / "analysis.json").write_text(
            json.dumps(_analysis(hla_deg=(None, "none"), spin_rate_rpm=(None, "none"))),
            encoding="utf-8",
        )
        assert bridge.on_analysis_written(_shot_record(7), folder) is True
        (wire,) = server.wait_shots(1)
        assert _wait(lambda: bridge.snapshot().last_sent_shot is not None, 2.0)
        sent = bridge.snapshot().last_sent_shot
        assert sent is not None and sent.sent and sent.record == 7 and not sent.is_test_shot
        # The values are those of the payload on the wire, with the substituted values.
        assert sent.shot.to_payload()["shot"] == wire["shot"]
        assert sent.shot.horizontal_launch_angle_deg == 0.0
        assert sent.shot.spin_speed_rpm == 3200.0
        assert sent.shot.ball_speed_mph == pytest.approx(60.0 / MPS_PER_MPH)
        assert sent.ball_speed_mps == pytest.approx(60.0)
        assert sent.notes == (
            "direction not measured: sent as 0",
            "no spin rate: sent the default 3200 rpm",
        )
        assert sent.outcome == "sent: shot echoed"
        assert bridge.snapshot().last_test_shot is None  # a record is not a test shot

        test_shot = OpenGolfSimShot(150.0, 12.5, 0.0, 2500.0, 0.0)
        assert bridge.send_test_shot(test_shot) is True
        server.wait_shots(2)
        assert _wait(lambda: bridge.snapshot().last_sent_shot.record is None, 2.0)  # type: ignore[union-attr]
        snap = bridge.snapshot()
        assert snap.last_sent_shot is not None and snap.last_sent_shot.is_test_shot
        assert snap.last_sent_shot.shot == test_shot
        assert snap.last_sent_shot.notes == ()  # the notes of the record do not go with it
        assert snap.last_sent_shot.test_number == 1
        assert snap.last_test_shot == snap.last_sent_shot
        assert snap.last_sent_record == 7
    finally:
        bridge.close()
        server.close()


def test_a_test_shot_that_is_not_sent_gives_its_reason_and_no_last_sent_shot() -> None:
    bridge, _snaps, _msgs = _bridge_with_messages(free_port(), persistent=False)
    try:
        assert bridge.send_test_shot(OpenGolfSimShot(150.0, 12.5, 0.0, 2500.0, 0.0)) is True
        assert _wait(lambda: bridge.snapshot().last_test_shot is not None, 5.0)
        snap = bridge.snapshot()
        assert snap.last_test_shot is not None and not snap.last_test_shot.sent
        assert snap.last_test_shot.outcome.startswith("send failed (not sent)")
        assert snap.last_test_shot.test_number == 1
        assert snap.last_sent_shot is None
    finally:
        bridge.close()


@pytest.mark.parametrize(
    ("result", "level", "message", "state", "connected"),
    [
        (
            SendResult(SendKind.SENT, "sent: shot echoed", "shot echoed"),
            "info",
            "OpenGolfSim: sent: shot echoed.",
            "sent",
            True,
        ),
        # A refusal: the connection stays, whatever the text of OpenGolfSim says.
        (
            SendResult(SendKind.REFUSED, "send failed: Bad shot (not sent), output closed"),
            "warning",
            "OpenGolfSim: send failed: Bad shot (not sent), output closed.",
            "error",
            True,
        ),
        # A refusal is not a sent shot, also when its text starts with "sent".
        (
            SendResult(SendKind.REFUSED, "sent shot refused"),
            "warning",
            "OpenGolfSim: sent shot refused.",
            "error",
            True,
        ),
        (
            SendResult(SendKind.FAILED, "send failed: OpenGolfSim returned invalid JSON"),
            "warning",
            "OpenGolfSim: send failed: OpenGolfSim returned invalid JSON.",
            "error",
            True,
        ),
        (
            SendResult(SendKind.NOT_SENT, "send failed (not sent): timed out"),
            "warning",
            "OpenGolfSim: send failed (not sent): timed out.",
            "error",
            False,
        ),
        (
            SendResult(SendKind.CLOSED, "send failed (not sent): output closed"),
            "info",
            "OpenGolfSim: send failed (not sent): output closed.",
            "error",
            False,
        ),
        (
            SendResult(SendKind.DROPPED, "send warning: queue full, dropped oldest queued shot"),
            "warning",
            "OpenGolfSim: send warning: queue full, dropped oldest queued shot (not sent).",
            "connected",
            True,
        ),
    ],
    ids=lambda value: value.kind.value if isinstance(value, SendResult) else None,
)
def test_the_bridge_reads_the_kind_of_the_result(
    result: SendResult, level: str, message: str, state: str, connected: bool
) -> None:
    msgs: list[tuple[str, str]] = []
    outputs = _FakeOutputs()
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, port=free_port()),
        on_message=lambda lvl, text: msgs.append((lvl, text)),
        output_factory=outputs,
    )
    try:
        outputs.fake.report("connected")
        assert bridge.send_test_shot(OpenGolfSimShot(150.0, 12.5)) is True
        outputs.fake.deliver(result)
        snap = bridge.snapshot()
        assert msgs[-1] == (level, message)
        assert (snap.state, snap.connected) == (state, connected)
        assert snap.text == message
        assert snap.last_error == (message if state == "error" else None)
        assert snap.last_test_shot is not None and snap.last_test_shot.result == result
        assert snap.last_sent_shot == (snap.last_test_shot if result.sent else None)
    finally:
        bridge.close()


def _write_analysis(folder: Path, **values: Any) -> Path:
    folder.mkdir()
    (folder / "analysis.json").write_text(json.dumps(_analysis(**values)), encoding="utf-8")
    return folder


def test_a_failed_capture_check_does_not_stop_a_shot_and_the_texts_name_it(tmp_path: Path) -> None:
    """Issue #432: the result of the analysis is the gate, not the verdict of the checks."""
    server = _StubServer().start()
    bridge, _snaps, msgs = _bridge_with_messages(server.port)
    record = _shot_record(1, radar=False, ball_b=False)
    note = "capture check failed: radar_data, ball_seen_b"
    try:
        bridge(record)  # the record comes before its analysis.json: nothing is told yet
        assert [m for m in msgs if "record 1" in m[1]] == []
        folder = _write_analysis(tmp_path / "0001_shot", hla_deg=(None, "none"))
        assert bridge.on_analysis_written(record, folder) is True
        server.wait_shots(1)
        assert _wait(lambda: bridge.snapshot().last_sent_record == 1, 2.0)
        snap = bridge.snapshot()
        sent = snap.last_sent_shot
        assert sent is not None
        # The notes of the rule of the values come first, then the note of the checks.
        assert "direction not measured: sent as 0" in sent.notes[:-1]
        assert sent.notes[-1] == note
        assert snap.notes == sent.notes
        assert snap.text.endswith(f"; {note}.")
        assert ("info", snap.text) in msgs

        # Not sent for its values: the text has the reason and the failed checks.
        folder = _write_analysis(tmp_path / "0002_shot", ball_speed_mps=(None, "none"))
        assert bridge.on_analysis_written(_shot_record(2, ball_a=False), folder) is False
        text = (
            "OpenGolfSim record 2 not sent: the ball speed is none; "
            "capture check failed: ball_seen_a."
        )
        assert ("warning", text) in msgs
        assert bridge.snapshot().last_refusal == text
        assert len(server.shots()) == 1
    finally:
        bridge.close()
        server.close()


def test_the_names_of_the_failed_capture_checks() -> None:
    assert failed_capture_checks(_shot_record()) == ()
    assert capture_check_note(_shot_record()) is None
    failed = _shot_record(radar=False, ball_a=False)
    assert failed_capture_checks(failed) == ("radar_data", "ball_seen_a")
    assert capture_check_note(failed) == "capture check failed: radar_data, ball_seen_a"


FAILED_A = {"name": "a", "pass": False}


@pytest.mark.parametrize(
    ("checks", "names", "note"),
    [
        (None, (), None),
        (5, (), None),
        ("x", (), None),
        ([], (), None),
        ({}, (), None),
        ({"results": 5}, (), None),
        ({"results": {"a": 1}}, (), None),
        ({"results": (FAILED_A,)}, (), None),
        ({"results": [{"pass": False}]}, (), None),
        ({"results": [{"name": None, "pass": False}]}, (), None),
        ({"results": [{"name": ["x"], "pass": False}]}, (), None),
        ({"results": [{"name": "a"}]}, ("a",), "capture check failed: a"),
        ({"results": [{"name": "a", "pass": 1}]}, ("a",), "capture check failed: a"),
        ({"results": [FAILED_A] * 2}, ("a",), "capture check failed: a"),
        ({"verdict": "fail"}, (), "capture verdict: fail"),
        ({"verdict": "fail", "results": []}, (), "capture verdict: fail"),
        ({"verdict": "fail", "results": [{"pass": False}]}, (), "capture verdict: fail"),
        ({"verdict": "fail", "results": [FAILED_A]}, ("a",), "capture check failed: a"),
        ({"verdict": "pass", "results": []}, (), None),
        (
            {"results": [None, 3, {"name": "b", "pass": False}]},
            ("b",),
            "capture check failed: b",
        ),
    ],
)
def test_malformed_checks_give_no_exception_and_no_false_name(
    checks: Any, names: tuple[str, ...], note: str | None
) -> None:
    record = dataclasses.replace(_shot_record(), checks=checks)
    assert failed_capture_checks(record) == names
    assert capture_check_note(record) == note
    practice_swing_reason(record, decide_shot(_flagged("one_camera"), LIVE))  # no exception


# ------------------------------------------------------------------ the practice swing

BALL_KEYS = ["ball_speed_mps", "vla_deg", "hla_deg"]


def _flagged(*names: str, keys: Any = BALL_KEYS, **values: Any) -> dict[str, Any]:
    """A live analysis result with the quality flags ``names`` (format, section 12.6)."""
    data = _analysis(**values)
    data["quality"]["flags"] = [{"name": n, "keys": keys, "value": 2, "text": n} for n in names]
    return data


def _swing_text(number: int, flags: str) -> str:
    return (
        f"OpenGolfSim record {number} not sent: practice swing: the ball did not move "
        f"(no ball image in camera A or B; analysis flags: {flags}); "
        "capture check failed: ball_seen_a, ball_seen_b."
    )


@pytest.mark.parametrize("path", ["analysis.json", "analyzer"])
def test_a_swing_without_a_moved_ball_is_not_sent_and_told(tmp_path: Path, path: str) -> None:
    """Owner decision of 25 December 2026: a shot is sent only if the ball moves."""
    server = _StubServer().start()
    results: dict[int, dict[str, Any]] = {}
    msgs: list[tuple[str, str]] = []
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=1.0),
        analyzer=(lambda rec: results[rec.number]) if path == "analyzer" else None,
        on_message=lambda lvl, txt: msgs.append((lvl, txt)),
    )

    def told(data: dict[str, Any], number: int, **checks: bool) -> tuple[str, str]:
        """Give the record to the bridge; its one message."""
        record = _shot_record(number, **checks)
        if path == "analyzer":
            results[number] = data
            bridge(record)
        else:
            folder = tmp_path / f"{number:04d}_shot"
            folder.mkdir()
            (folder / "analysis.json").write_text(json.dumps(data), encoding="utf-8")
            bridge.on_analysis_written(record, folder)
        prefix = f"OpenGolfSim record {number}"
        assert _wait(lambda: any(m[1].startswith(prefix) for m in msgs), 3.0)
        (message,) = [m for m in msgs if m[1].startswith(prefix)]
        return message

    no_ball = {"ball_a": False, "ball_b": False}
    try:
        both = _flagged("one_camera", "few_ball_images", "club_overlap")
        text = _swing_text(1, "one_camera, few_ball_images")
        assert told(both, 1, **no_ball) == ("warning", text)
        assert bridge.snapshot().last_refusal == text
        assert told(_flagged("few_ball_images"), 2, **no_ball) == (
            "warning",
            _swing_text(2, "few_ball_images"),
        )
        # Issue #627: a path that does not agree with its ball images is no moved ball either.
        disagree = _flagged("ball_images_disagree")
        assert told(disagree, 7, **no_ball) == ("warning", _swing_text(7, "ball_images_disagree"))
        # A refusal of the rule of the values keeps its reason.
        no_speed = _flagged("one_camera", ball_speed_mps=(None, "none"))
        assert told(no_speed, 3, **no_ball)[1] == (
            "OpenGolfSim record 3 not sent: the ball speed is none; "
            "capture check failed: ball_seen_a, ball_seen_b."
        )
        assert server.shots() == []

        # One camera saw the ball in flight: sent.
        level, text = told(both, 4, ball_b=False)
        assert level == "info" and "record 4: sent" in text
        # The two checks fail, but the result has none of the flags: sent with the note.
        level, text = told(_flagged("club_overlap"), 5, **no_ball)
        assert level == "info" and "record 5: sent" in text
        assert text.endswith("; capture check failed: ball_seen_a, ball_seen_b.")
        # A lost radar record alone never stops a shot.
        level, text = told(both, 6, radar=False)
        assert level == "info" and "record 6: sent" in text
        assert text.endswith("; capture check failed: radar_data.")
        assert len(server.wait_shots(3)) == 3
    finally:
        bridge.close()
        server.close()


def test_the_practice_swing_rule_reads_the_checks_and_the_flags_of_the_ball() -> None:
    swing = _shot_record(ball_a=False, ball_b=False)
    decision = decide_shot(_flagged("one_camera"), LIVE)
    assert decision.ball_flags == ("one_camera",)
    assert practice_swing_reason(swing, decision) is not None
    # A check that is not in the list did not pass; a record without the list has no
    # information about the ball.
    for results in ([], [{"name": "radar_data", "pass": True}]):
        record = dataclasses.replace(swing, checks={"verdict": "pass", "results": results})
        assert practice_swing_reason(record, decision) is not None
    for checks in ({}, {"verdict": "fail"}, {"results": None}):
        record = dataclasses.replace(swing, checks=checks)
        assert practice_swing_reason(record, decision) is None
    # ``one_camera`` of the club points only does not tell about the ball.
    club = decide_shot(_flagged("one_camera", keys=["club_speed_mps"]), LIVE)
    assert club.ball_flags == () and practice_swing_reason(swing, club) is None
    # Damaged flags give no exception; a flag without usable keys counts.
    assert decide_shot(_flagged("one_camera", keys=None), LIVE).ball_flags == ("one_camera",)
    for quality in (None, [], {}, {"flags": 3}, {"flags": [None, "one_camera", {"name": 1}]}):
        assert decide_shot({**_analysis(), "quality": quality}, LIVE).ball_flags == ()


def test_a_shot_result_object_of_an_analyzer_has_no_flags_and_is_sent() -> None:
    server = _StubServer().start()
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=1.0),
        analyzer=lambda rec: ShotResult(ball_speed_mps=50.0, vla_deg=12.0),
    )
    try:
        bridge(_shot_record(1, ball_a=False, ball_b=False))
        assert len(server.wait_shots(1)) == 1
    finally:
        bridge.close()
        server.close()


def test_a_record_without_analysis_and_a_failed_check_are_told_but_a_label_is_quiet(
    tmp_path: Path,
) -> None:
    bridge, _snaps, msgs = _bridge_with_messages(free_port())
    try:
        assert bridge.on_analysis_written(_shot_record(3), tmp_path) is False
        assert (
            "info",
            "OpenGolfSim record 3 not sent: no live analysis result (analysis.json).",
        ) in msgs
        # The failed checks come after the reason, for each refusal that the user sees.
        assert bridge.on_analysis_written(_shot_record(4, radar=False), tmp_path) is False
        assert (
            "info",
            "OpenGolfSim record 4 not sent: no live analysis result (analysis.json); "
            "capture check failed: radar_data.",
        ) in msgs
        bridge(_shot_record(7, lost_controller=True, radar=False, ball_a=False))
        assert (
            "warning",
            "OpenGolfSim record 7 not sent: incomplete controller record; "
            "capture check failed: radar_data, ball_seen_a.",
        ) in msgs
        before = len(msgs)
        bridge(_shot_record(5, false_trigger=True, radar=False))
        bridge(_shot_record(6, trigger="manual"))
        assert bridge.on_analysis_written(_shot_record(5, false_trigger=True), tmp_path) is False
        assert [m for m in msgs[before:] if "not sent" in m[1]] == []
    finally:
        bridge.close()


def test_an_analyzer_result_out_of_range_is_not_sent_and_told() -> None:
    msgs: list[tuple[str, str]] = []
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=free_port(), timeout_s=0.5),
        analyzer=lambda rec: ShotResult(ball_speed_mps=5000.0, vla_deg=12.0),
        on_message=lambda lvl, txt: msgs.append((lvl, txt)),
    )
    try:
        bridge(_shot_record(7))
        assert any(
            "record 7 not sent: the ball speed 5000 m/s is out of the plausible range" in txt
            for _, txt in msgs
        )
    finally:
        bridge.close()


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
    # The capture checks are not a gate (issue #432).
    assert is_eligible_record(_shot_record(radar=False)) == (True, "")
    assert is_eligible_record(_shot_record(ball_a=False, ball_b=False)) == (True, "")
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
    # The spacing of the writes is measured where it is decided: at the client, around each
    # write (the reader thread of the fake server can be late under CPU load).
    writes: list[tuple[float, float, bytes]] = []
    real_write = client._write_line

    def timed_write(sock: socket.socket, data: bytes) -> None:
        start = time.monotonic()
        real_write(sock, data)
        writes.append((start, time.monotonic(), bytes(data)))

    client._write_line = timed_write  # type: ignore[method-assign]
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
        # The spacing of the writes (section 2: two messages in one read buffer give an
        # error): each write is one message, and the time from the end of one write to the
        # start of the next is at least MIN_MESSAGE_GAP_S (a margin of 2 ms for the clock).
        assert len(writes) >= 3  # device ready, shot, ..., shot
        assert all(data.count(b"\n") == 1 and data.endswith(b"\n") for _, _, data in writes)
        gaps = [b[0] - a[1] for a, b in zip(writes, writes[1:], strict=False)]
        assert min(gaps) >= MIN_MESSAGE_GAP_S - 0.002, gaps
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
        #: The ball speed (mph) of each shot line, in the order of arrival.
        self.speeds: list[float] = []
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
        buf = b""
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
                buf += chunk
                with self._lock:
                    self.shot_lines += chunk.count(b'"type":"shot"')
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        obj = json.loads(raw)
                        if obj.get("type") == "shot":
                            self.speeds.append(float(obj["shot"]["ballSpeed"]))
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
    server = _SilentServer()  # never answers: a call that waits on the network takes 10 s
    on = OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=10.0)
    off = OpenGolfSimConfig(enabled=False, host="127.0.0.1", port=server.port, timeout_s=10.0)
    before = threading.active_count()
    bridge = OpenGolfSimBridge(off)
    try:
        durations: list[float] = []
        for _ in range(30):
            for config in (on, off):
                started = time.monotonic()
                bridge.configure(config)
                durations.append(time.monotonic() - started)
            if len(durations) == 2:
                # One shot waits for its answer (up to 10 s) while the output is turned off.
                bridge.configure(on)
                assert _wait(lambda: bridge.snapshot().connected, 3.0)
                assert bridge.send_test_shot(OpenGolfSimShot(140.0, 11.0)) is True
                assert _wait(lambda: server.shot_lines == 1, 3.0)
                started = time.monotonic()
                bridge.configure(off)
                durations.append(time.monotonic() - started)
        # No single call waits on the network (a generous bound for a loaded machine).
        assert max(durations) < 3.0, max(durations)
        assert _wait(lambda: _ogs_threads() == 0, 3.0)
        assert _wait(lambda: server.open_connections() == 0, 3.0)
        # The reader threads of the fake server end with their connections.
        assert _wait(lambda: threading.active_count() == before, 3.0)
    finally:
        bridge.close()
        server.close()


def _record_of_speed(speed_mph: float) -> int:
    """The record number of a shot of the tests below (ball speed 60 m/s + the number)."""
    return round(speed_mph * MPS_PER_MPH - 60.0)


def test_each_record_gets_one_true_outcome_when_the_queue_overflows_during_a_shot() -> None:
    """Review of #180 (F1): record 1 in flight, the queue full: the output dropped record 2,
    the bridge reported "record 2: sent (no acknowledgement)" and never showed record 1."""
    server = _SilentServer()  # never answers
    msgs: list[tuple[str, str]] = []
    config = OpenGolfSimConfig(
        enabled=True, host="127.0.0.1", port=server.port, timeout_s=0.8, max_queue=2
    )
    bridge = OpenGolfSimBridge(config, on_message=lambda lvl, txt: msgs.append((lvl, txt)))
    try:
        assert _wait(lambda: bridge.snapshot().connected, 3.0)
        assert bridge._submit_result(ShotResult(61.0, 12.0), 1) is True
        assert _wait(lambda: server.shot_lines == 1, 3.0)  # record 1 waits for its answer
        for number in range(2, 6):  # 2 and 3 are dropped (the queue holds 2 shots)
            assert bridge._submit_result(ShotResult(60.0 + number, 12.0), number) is True
        assert bridge.flush(15.0) is True
        with server._lock:
            received = {_record_of_speed(speed) for speed in server.speeds}
    finally:
        bridge.close()
        server.close()
    outcomes: dict[int, list[str]] = {}
    for _, text in msgs:
        if text.startswith("OpenGolfSim record "):
            number_text, outcome = text.removeprefix("OpenGolfSim record ").split(": ", 1)
            outcomes.setdefault(int(number_text), []).append(outcome)
    assert sorted(outcomes) == [1, 2, 3, 4, 5]
    assert all(len(texts) == 1 for texts in outcomes.values()), outcomes
    reported_sent = {n for n, texts in outcomes.items() if texts[0].startswith("sent")}
    assert all("(not sent)" in outcomes[n][0] for n in set(outcomes) - reported_sent), outcomes
    # The outcome of each record equals what the server received.
    assert reported_sent == received == {1, 4, 5}
    assert outcomes[2][0].startswith("send warning: queue full")


def test_two_threads_that_configure_together_leave_one_output() -> None:
    """Review of #180 (F3): the old output was taken out before the new one was assigned; two
    configure calls at once (a slow retire forces the thread switch) left an output running."""

    class SlowRetire(OpenGolfSimOutput):
        def close(self, timeout_s: float | None = None) -> bool:
            if timeout_s == 0.0:  # the retire by configure
                time.sleep(0.3)
            return super().close(timeout_s)

    s1 = _SilentServer()
    s2 = _SilentServer()
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=s1.port),
        output_factory=SlowRetire,
    )
    try:
        assert _wait(lambda: bridge.snapshot().connected, 3.0)
        first = OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=s2.port)
        second = OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=s1.port, timeout_s=3.0)
        t1 = threading.Thread(target=bridge.configure, args=(first,))
        t1.start()
        time.sleep(0.1)  # t1 is in the slow retire now
        t2 = threading.Thread(target=bridge.configure, args=(second,))
        t2.start()
        t1.join(5.0)
        t2.join(5.0)
        assert bridge.config == second
        output = bridge._output
        assert output is not None
        assert (output.port, output.timeout_s) == (s1.port, 3.0)
        assert _wait(lambda: _ogs_threads() == 1, 3.0)
        assert _wait(lambda: s2.open_connections() == 0, 3.0)
    finally:
        bridge.close()
    assert _wait(lambda: _ogs_threads() == 0, 3.0)
    s1.close()
    s2.close()


def test_turning_the_output_off_during_the_spacing_wait_sends_no_shot() -> None:
    """Review of #180 (F4): the worker took the shot, waited for the spacing and wrote it after
    "off". The shot is reported as not sent."""
    server = _SilentServer()
    msgs: list[tuple[str, str]] = []
    in_wait = threading.Event()
    release = threading.Event()

    def factory(*args: Any, **kwargs: Any) -> OpenGolfSimOutput:
        output = OpenGolfSimOutput(*args, **kwargs)
        real_send_shot = output._send_persistent_shot
        real_space = output._space_write
        shot_phase = threading.Event()

        def send_shot(*a: Any) -> float:
            shot_phase.set()
            return real_send_shot(*a)

        def held_space(last_write_t: float) -> None:
            if shot_phase.is_set():
                in_wait.set()
                release.wait(5.0)
            real_space(last_write_t)

        output._send_persistent_shot = send_shot  # type: ignore[method-assign]
        output._space_write = held_space  # type: ignore[method-assign]
        return output

    on = OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=1.0)
    bridge = OpenGolfSimBridge(
        on, output_factory=factory, on_message=lambda lvl, txt: msgs.append((lvl, txt))
    )
    try:
        assert _wait(lambda: bridge.snapshot().connected, 3.0)
        assert bridge._submit_result(ShotResult(61.0, 12.0), 1) is True
        assert in_wait.wait(3.0)
        bridge.configure(OpenGolfSimConfig(enabled=False, host="127.0.0.1", port=server.port))
        release.set()
        assert _wait(lambda: _ogs_threads() == 0, 3.0)
        time.sleep(0.3)  # the time for bytes to arrive at the server
        assert server.shot_lines == 0
        assert ("info", "OpenGolfSim record 1: send failed (not sent): output closed.") in msgs
        assert bridge.snapshot().state == "disabled"
    finally:
        release.set()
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


class _FakeOutput(OpenGolfSimOutput):
    """An output without a worker thread and without a socket. The test controls its
    ``close`` (``_FakeOutputs``); a submitted shot gets no outcome from it."""

    def __init__(self, control: _FakeOutputs, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._control = control
        self._report = kwargs["on_status"]
        self.tokens: list[object] = []

    def deliver(self, result: SendResult) -> None:
        """The result of the oldest submitted shot, as the worker gives it."""
        assert self.on_shot_status is not None
        self.on_shot_status(self.tokens.pop(0), result)

    def report(self, text: str) -> None:
        """A connection status of the output, as its worker gives it."""
        self._report(text)

    def start(self) -> None:
        pass

    def submit(self, shot: OpenGolfSimShot, *, token: object = None) -> object:
        self.tokens.append(token)
        return token

    def flush(self, timeout_s: float = 2.0) -> bool:
        return True

    def close(self, timeout_s: float | None = None) -> bool:
        control = self._control
        if timeout_s == 0.0:  # the retire by configure
            return True
        control.in_close.set()
        if control.hold:
            control.release.wait(30.0)
        if control.close_error is not None:
            raise control.close_error
        return control.close_result


class _FakeOutputs:
    """An output factory for a bridge. The first output is a ``_FakeOutput``. Each later
    output is a real one: a fault that starts an output shows as a second output and as a
    connection to its port.

    ``hold``: ``close`` of the fake output waits for ``release`` (the bridge stays in its
    close). ``close_error``: ``close`` raises it. ``close_result``: the result of ``close``."""

    def __init__(
        self,
        *,
        hold: bool = False,
        close_error: Exception | None = None,
        close_result: bool = True,
    ) -> None:
        self.hold = hold
        self.close_error = close_error
        self.close_result = close_result
        self.in_close = threading.Event()
        self.release = threading.Event()
        self.made: list[OpenGolfSimOutput] = []

    def __call__(self, *args: Any, **kwargs: Any) -> OpenGolfSimOutput:
        output = (
            OpenGolfSimOutput(*args, **kwargs) if self.made else _FakeOutput(self, *args, **kwargs)
        )
        self.made.append(output)
        return output

    @property
    def fake(self) -> _FakeOutput:
        first = self.made[0]
        assert isinstance(first, _FakeOutput)
        return first

    def stop_real_outputs(self) -> None:
        """Stop each real output that a fault started (the end of a test)."""
        self.release.set()
        for output in self.made[1:]:
            output.close(2.0)


def _fake_bridge(
    outputs: _FakeOutputs,
) -> tuple[OpenGolfSimBridge, list[OpenGolfSimSnapshot], list[tuple[str, str]]]:
    """A bridge on a fake output: no thread and no connection."""
    snaps: list[OpenGolfSimSnapshot] = []
    msgs: list[tuple[str, str]] = []
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=free_port()),
        output_factory=outputs,
        on_status=snaps.append,
        on_message=lambda lvl, txt: msgs.append((lvl, txt)),
    )
    return bridge, snaps, msgs


def _no_outcome_line(record: int, wait_s: str = "0.5") -> str:
    return (
        f"OpenGolfSim record {record}: no outcome: the send did not end before the output "
        f"closed ({wait_s} s). FlopShot does not know if OpenGolfSim got this shot."
    )


def test_configure_during_the_close_starts_no_output() -> None:
    """Review of #257 (R2): ``close`` waits for the worker without the lock. A ``configure``
    from another thread during this wait started a new output, and ``close`` did not stop
    it. The close is held here in its wait: the test does not depend on the speed."""
    new = _SilentServer()  # a new output would connect to it
    outputs = _FakeOutputs(hold=True)
    bridge, snaps, _msgs = _fake_bridge(outputs)
    old_config = bridge.config
    new_config = OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=new.port)
    closer = threading.Thread(target=bridge.close)
    closer.start()
    try:
        assert outputs.in_close.wait(30.0)  # the bridge is in its close now
        configurer = threading.Thread(target=bridge.configure, args=(new_config,))
        configurer.start()
        configurer.join(30.0)
        assert not configurer.is_alive()
        assert bridge.config == old_config  # the call did nothing
        bridge._start_output(new_config)  # the start of an output does nothing too
        assert len(outputs.made) == 1
        outputs.release.set()
        closer.join(30.0)
        assert not closer.is_alive()
        # After the close: the same.
        bridge.configure(new_config)
        bridge._start_output(new_config)
        assert len(outputs.made) == 1
        assert bridge.config == old_config
        assert bridge._output is None
        assert bridge.snapshot().state == "closed"
        assert snaps[-1].state == "closed"
        assert new.accepts == 0
    finally:
        outputs.stop_real_outputs()
        closer.join(30.0)
        new.close()


def test_a_connection_status_of_the_output_during_the_close_is_ignored() -> None:
    """Review of #257 (R6.1): a worker that stops gives connection statuses. The bridge
    ignores them during the close: the one status of the close is the last status."""
    outputs = _FakeOutputs(hold=True)
    bridge, snaps, msgs = _fake_bridge(outputs)
    closer = threading.Thread(target=bridge.close)
    closer.start()
    try:
        assert outputs.in_close.wait(30.0)
        before = len(snaps)
        outputs.fake.report("disconnected: the connection closed")
        outputs.fake.report("connected")
        outputs.fake.report("closed")
        assert len(snaps) == before
        assert msgs == []
    finally:
        outputs.release.set()
        closer.join(30.0)
    assert not closer.is_alive()
    assert [s.state for s in snaps[before:]] == ["closed"]
    assert not snaps[-1].connected
    assert msgs == []
    outputs.fake.report("connected")  # after the close: ignored too
    assert len(snaps) == before + 1


def test_the_last_status_has_the_no_outcome_line_as_its_last_error() -> None:
    """Review of #257 (R5, R6.2): a shot without an outcome at the close gives one warning.
    The line tells that the outcome is not known, and the last status has it as its last
    error."""
    outputs = _FakeOutputs(close_result=False)  # the worker did not end in time
    bridge, snaps, msgs = _fake_bridge(outputs)
    assert bridge._submit_result(ShotResult(61.0, 12.0), 7) is True
    assert len(outputs.fake.tokens) == 1
    assert bridge.close() is False
    assert msgs == [("warning", _no_outcome_line(7))]
    assert snaps[-1].state == "closed"
    assert snaps[-1].last_error == _no_outcome_line(7)


def test_a_test_shot_without_an_outcome_at_the_close_has_the_kind_failed() -> None:
    """The shot is possibly in OpenGolfSim: the kind is not ``NOT_SENT``."""
    outputs = _FakeOutputs(close_result=False)  # the worker did not end in time
    bridge, snaps, _msgs = _fake_bridge(outputs)
    assert bridge.send_test_shot(OpenGolfSimShot(150.0, 12.5)) is True
    assert bridge.close() is False
    last = snaps[-1].last_test_shot
    assert last is not None
    assert last.result == SendResult(
        SendKind.FAILED, "no outcome: the send did not end before the output closed (0.5 s)"
    )
    assert snaps[-1].last_sent_shot is None


def test_the_bridge_is_closed_also_when_the_stop_of_the_output_raises() -> None:
    """Review of #257 (S1): an exception of the stop left the bridge in its close for ever.
    The bridge ends closed, the fault is a warning, and each shot gets its one line."""
    outputs = _FakeOutputs(close_error=RuntimeError("the stop failed"))
    bridge, snaps, msgs = _fake_bridge(outputs)
    assert bridge._submit_result(ShotResult(61.0, 12.0), 3) is True
    assert bridge.close() is False  # the exception does not go to the caller
    assert msgs == [
        ("warning", "OpenGolfSim output did not stop: the stop failed."),
        ("warning", _no_outcome_line(3)),
    ]
    assert snaps[-1].state == "closed"
    assert snaps[-1].last_error == _no_outcome_line(3)
    assert bridge.snapshot().state == "closed"
    assert bridge._output is None
    # The bridge is closed: a second close and a late status do nothing.
    count = len(snaps)
    assert bridge.close() is True
    outputs.fake.report("connected")
    assert len(snaps) == count
    assert len(msgs) == 2
    assert len(outputs.made) == 1

    # Without a shot: the fault of the stop is the last error.
    outputs = _FakeOutputs(close_error=RuntimeError("the stop failed"))
    bridge, snaps, msgs = _fake_bridge(outputs)
    assert bridge.close() is False
    assert msgs == [("warning", "OpenGolfSim output did not stop: the stop failed.")]
    assert snaps[-1].state == "closed"
    assert snaps[-1].last_error == "OpenGolfSim output did not stop: the stop failed."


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
    rig.core.handle(cmd.SetMode("opengolfsim"))  # the output needs this mode (#140)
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

        # The device status goes out on the persistent socket: "busy" at the start (no status
        # is known), then each change.
        assert server.device_messages()[0]["status"] == "busy"
        for status in ("ready", "busy"):
            rig.core.opengolfsim.set_device_status(DeviceDecision(status, "a reason", 10))
            assert _wait(
                lambda status=status: server.device_messages()[-1]["status"] == status, 5.0
            )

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
            "ogs-fail",
            tmp_path,
            players=["Jordan"],
            club="7i",
            ball="normal",
            player="Jordan",
            mode="opengolfsim",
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
            "ogs-ok", tmp_path, players=["Jordan"], club="7i", ball="normal", player="Jordan"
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


def test_a_shot_with_a_lost_radar_record_is_sent_and_the_message_names_the_check(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    """Issue #432, with the simulated controller: the link loses one ``radar`` line."""
    sim_setup.server.faults.drop_nth = {"radar": {3}}
    server = _StubServer().start()
    events = Events()
    app = CaptureApp(
        SessionParams(
            "ogs-radar",
            tmp_path,
            players=["Jordan"],
            club="7i",
            ball="normal",
            player="Jordan",
            mode="opengolfsim",
        ),
        TcpTransport("127.0.0.1", sim_setup.server.port),
        sim_setup.cameras,  # type: ignore[arg-type]
        config=CoreConfig(),
        listeners=[events],
        link_options={"reconnect_s": 0.2},
        opengolfsim=OpenGolfSimConfig(
            enabled=True, host="127.0.0.1", port=server.port, timeout_s=1.0
        ),
        shot_analyzer=lambda rec: ShotResult(
            ball_speed_mps=55.0, vla_deg=14.0, record_number=rec.number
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
        assert len(server.wait_shots(1)) == 1
        (status, *_) = events.wait(
            out.OpenGolfSimStatus, pred=lambda e: e.last_sent_shot is not None
        )
        assert status.last_sent_shot.record == 1
        assert "capture check failed: radar_data" in status.last_sent_shot.notes
        events.wait(
            out.Message,
            pred=lambda e: (
                e.source == "opengolfsim"
                and e.text.startswith("OpenGolfSim record 1: sent")
                and "capture check failed: radar_data" in e.text
            ),
        )
    finally:
        app.end()
        server.close()
    rec = read_shot(session_folder(tmp_path) / "records" / "0001_shot")
    assert rec.radar.status == "incomplete"
    assert rec.checks["verdict"] == "fail"  # the verdict of the dataset does not change
    assert failed_capture_checks(rec) == ("radar_data",)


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


@pytest.mark.parametrize(
    "bad",
    [["--opengolfsim-port", "0"], ["--opengolfsim-port", "70000"], ["--opengolfsim-host", " "]],
)
def test_runner_cli_gives_an_argument_error_for_a_bad_opengolfsim_endpoint(
    bad: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """Review of #171: a bad host or port gave a ValueError traceback."""
    with pytest.raises(SystemExit) as stop:
        runner_cli.main(["--sim", "--opengolfsim", *bad])
    assert stop.value.code == 2
    assert "--opengolfsim-host/--opengolfsim-port" in capsys.readouterr().err


def test_runner_cli_help_tells_that_the_live_output_sends_the_live_analysis_result() -> None:
    text = " ".join(runner_cli.build_parser().format_help().split())
    assert "It sends the live analysis result of each shot (analysis.json, origin live)" in text
    # The help text can break the option name at its hyphens: compare without spaces.
    assert "With--no-live-analysisnothingissent" in text.replace(" ", "")


# ---------------------------------------------------------------- no camera calibration


def _no_camera_calibration(form: str) -> dict[str, Any]:
    """A result with values, as an analysis before 0.19.0 wrote it without a camera calibration."""
    data = _analysis()
    if form == "flag":
        data["quality"]["flags"] = [
            {"name": "no_camera_calibration", "keys": ["ball_speed_mps"], "value": None, "text": ""}
        ]
    else:  # a file without the flags
        data["calibration_id"] = None
        data["quality"]["flags"] = []
    return data


@pytest.mark.parametrize("form", ["flag", "null-id"])
def test_no_option_sends_a_result_without_a_camera_calibration(form: str) -> None:
    """Owner decision of 31 December 2026 (issue #627)."""
    data = _no_camera_calibration(form)
    assert decide_shot(_analysis(), LIVE).sent
    for estimated in (False, True):
        for hla in (shotvalues.HLA_IF_NONE_ZERO, shotvalues.HLA_IF_NONE_REFUSE):
            for spin in shotvalues.SPIN_IF_NONE_POLICIES:
                config = OpenGolfSimConfig(
                    allow_estimated=estimated, hla_if_none=hla, spin_if_none=spin
                )
                decision = decide_shot(data, config.value_rules())
                assert not decision.sent and decision.result is None
                assert decision.refusal == shotvalues.REFUSE_NO_CALIBRATION
                assert decision.reason == shotvalues.REASON_NO_CAMERA_CALIBRATION
