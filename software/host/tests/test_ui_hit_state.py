"""The hit state of the main window (ui/hit_state.py, issue #554): a pure function. Each state,
each NOT READY reason and the sequence of the states."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from flopshot.core import outputs as out
from flopshot.dataset.shotdata import no_shot_data, shot_data_from_shot
from flopshot.ui import fake, style
from flopshot.ui import hit_state as hs
from flopshot.ui import tee_status as ts
from flopshot.ui.hit_state import HitInputs, HitKind, LastResult, ShotInWork, hit_state
from flopshot.ui.shot_data_row import LIVE_OFF_TEXT

S = 1_000_000_000
NOW = 1000 * S

LINK = out.LinkStatus(0, True, True, "connected")
LOST = out.LinkStatus(0, False, False, "disconnected")
CAMERAS = {c: out.CameraStatus(0, c, True, "trigger", "ok") for c in ("a", "b")}
CAMERA_A_LOST = out.CameraStatus(0, "a", False, None, "disconnected")
CAL = out.CalibrationStatusEvent(0, "cam-1", False, "cal-1", "ok")
NO_CAL = out.CalibrationStatusEvent(0, None, False, None, None)
FIXTURE = replace(CAL, session_cal_active=True)
IDLE = fake.ArmState(0, False, "idle", can_arm=True)
ARMED = fake.ArmState(0, True, "armed", "armed", NOW + 100 * S, NOW + 2000 * S, True, "", 120)
MAYBE = fake.ArmState(0, False, "not armed (not confirmed)", can_arm=True, unconfirmed=True)
OPEN = fake.tee_event("placed", gate="open")
RESULT = LastResult(42, NOW, no_shot_data("no ball image"))


def inputs(**changes: Any) -> HitInputs:
    """Armed, calibrated, a still ball and an open ball gate: "TEE READY"."""
    base = HitInputs(
        NOW, "running", LINK, CAMERAS, ARMED, OPEN, CAL, out.LiveCalibrationStatus(0, "full")
    )
    return replace(base, **changes)


def cannot_arm(reason: str) -> Any:
    return replace(IDLE, can_arm=False, reason=reason)


def shot_data(**angles: float) -> Any:
    return shot_data_from_shot(
        {
            k: {"value": v, "status": "measured", "confidence": 0.9, "method": "stereo"}
            for k, v in angles.items()
        },
        "ok",
    )


# ---------------------------------------------------------------- each state


def test_ready_has_the_text_of_the_tee_indicator_and_one_action() -> None:
    state = hit_state(inputs())
    assert (state.kind, state.word, state.action) == (HitKind.READY, "TEE READY", "Hit the ball.")
    assert (state.colour, state.symbol, state.button, state.mark) == (style.PASS, "check", None, "")


@pytest.mark.parametrize(
    ("changes", "kind", "word", "action", "button"),
    [
        ({"fault": "Strobe on time"}, HitKind.FAULT, "FAULT", "Strobe on time.", None),
        (
            {"arm": fake.ArmState(0, False, "strobe fault", "fault")},
            HitKind.FAULT,
            "FAULT",
            "Strobe fault.",
            None,
        ),
        (
            {"session": "none"},
            HitKind.NOT_CONNECTED,
            "NOT CONNECTED",
            "There is no session. Start a session.",
            "start_session",
        ),
        (
            {"session": "starting"},
            HitKind.NOT_CONNECTED,
            "NOT CONNECTED",
            "The session starts.",
            None,
        ),
        ({"session": "ending"}, HitKind.NOT_CONNECTED, "NOT CONNECTED", "The session ends.", None),
        ({"link_status": None}, HitKind.NOT_CONNECTED, "NOT CONNECTED", "The app connects", None),
        (
            {"link_status": out.LinkStatus(0, True, False, "hello")},
            HitKind.NOT_CONNECTED,
            "NOT CONNECTED",
            "The app connects",
            None,
        ),
        (
            {"link_status": LOST},
            HitKind.NOT_CONNECTED,
            "NOT CONNECTED",
            "The controller is disconn",
            None,
        ),
        (
            {"link_status": replace(LOST, no_answer=True)},
            HitKind.NOT_CONNECTED,
            "NOT CONNECTED",
            "The controller does not answer.",
            None,
        ),
        (
            {"link_status": replace(LOST, released=True)},
            HitKind.NOT_CONNECTED,
            "NOT CONNECTED",
            "A firmware update uses the controller.",
            None,
        ),
        (
            {"cameras": {**CAMERAS, "a": CAMERA_A_LOST}},
            HitKind.NOT_CONNECTED,
            "NOT CONNECTED",
            "Camera A is disconnected. Examine its USB cable. Then push Connect.",
            None,
        ),
        (
            {"cameras": {"a": CAMERA_A_LOST, "b": replace(CAMERA_A_LOST, camera="b")}},
            HitKind.NOT_CONNECTED,
            "NOT CONNECTED",
            "Camera A and camera B are disconnected.",
            None,
        ),
        ({"shot": ShotInWork(42, NOW)}, HitKind.SHOT, "SHOT #0042", "Receiving the data...", None),
        (
            {"shot": ShotInWork(42, NOW, "analysis")},
            HitKind.SHOT,
            "SHOT #0042",
            "Calculating the shot data...",
            None,
        ),
        (
            {"shot": ShotInWork(42, NOW, "missed")},
            HitKind.SHOT,
            "SHOT #0042",
            "Missed shot: receiving the data...",
            None,
        ),
        ({"result": RESULT}, HitKind.RESULT, "RESULT #0042", "NO RESULT: no ball image.", None),
        (
            {"arm": IDLE, "calibration": NO_CAL, "live_calibration": None},
            HitKind.NOT_CALIBRATED,
            "NOT CALIBRATED",
            "There is no camera calibration. Calibrate first.",
            "calibration",
        ),
        ({"arm": IDLE}, HitKind.NOT_READY, "NOT READY", "Push R to arm the strobe.", None),
        (
            {"tee": None},
            HitKind.ARMED_NOT_WATCHED,
            "TEE NOT WATCHED",
            "A trigger starts a shot. The app does not know if a ball is on the tee.",
            "tee_zones",
        ),
        (
            {"tee": fake.tee_event("off", gate=None)},
            HitKind.ARMED_NOT_WATCHED,
            "TEE NOT WATCHED",
            "A trigger starts a shot.",
            "tee_zones",
        ),
    ],
)
def test_the_states(
    changes: dict, kind: HitKind, word: str, action: str, button: str | None
) -> None:
    state = hit_state(inputs(**changes))
    assert (state.kind, state.word, state.button) == (kind, word, button)
    assert state.action.startswith(action)


def test_cameras_without_a_status_do_not_block() -> None:
    """A session with no cameras gives no CameraStatus."""
    assert hit_state(inputs(cameras={"a": None, "b": None})).kind is HitKind.READY


def test_a_power_off_fault_shows_the_instruction_first() -> None:
    state = hit_state(inputs(fault="Emitter on", fault_power_off=True))
    assert state.action.startswith("DISCONNECT THE POWER SUPPLY NOW.")
    assert state.detail == "Emitter on."


# ---------------------------------------------------------------- NOT READY


@pytest.mark.parametrize(
    ("changes", "action"),
    [
        ({"arm": None}, "Wait for the arm state of the controller."),
        ({"arm": MAYBE}, hs.DOUBT_TEXT),
        ({"arm": replace(ARMED, unconfirmed=True)}, hs.DOUBT_TEXT),
        ({"arm": replace(ARMED, state="stopped")}, hs.STOP_SENT_TEXT),
        ({"calibration": FIXTURE}, hs.FIXTURE_TEXT),
        ({"calibration": FIXTURE, "arm": IDLE}, hs.FIXTURE_TEXT),
        ({"arm": replace(ARMED, state="bench")}, hs.BENCH_TEXT),
        ({"arm": replace(ARMED, arm_end_ns=NOW)}, hs.TIME_END_TEXT),
        ({"arm": IDLE, "after_fault": "Restart the app."}, "Restart the app."),
        ({"arm": IDLE, "not_sent": "not armed: no answer"}, "Not armed: no answer."),
        ({"tee": fake.tee_event("no_ball")}, "Put a ball on the tee."),
        (
            {"tee": fake.tee_event("outside", hint="Move the ball 12 mm left")},
            "Move the ball 12 mm left.",
        ),
        ({"tee": fake.tee_event("several")}, "More than one ball near the tee. Leave one ball."),
        ({"tee": fake.tee_event("moving")}, "Keep the ball still."),
        ({"tee": fake.tee_event("dark")}, "No usable image of the tee zone."),
        ({"tee": fake.tee_event(None)}, "Wait for the watch frames."),
        ({"tee": fake.tee_event("stale", gate="open")}, "Wait for the watch frames."),
        (
            {"tee": fake.tee_event("placed", gate="closed")},
            "The ball is on the tee. Wait until the ball gate is open.",
        ),
        (
            {"tee": fake.tee_event(None, flash_ok=False, reason="Watch flash not seen")},
            "Watch flash not seen. Push R to arm again.",
        ),
    ],
)
def test_the_reasons_of_not_ready(changes: dict, action: str) -> None:
    state = hit_state(inputs(**changes))
    assert (state.kind, state.word, state.action) == (HitKind.NOT_READY, "NOT READY", action)


@pytest.mark.parametrize(
    ("reason", "next_action"),
    [
        ("No session: the session ends.", "Wait."),
        ("No controller link in this session.", "End the session."),
        ("A fault occurred. Close the fault window first.", "Close the fault window first."),
        ("The controller port is released for the firmware update.", "Wait until"),
        ("The controller is not connected.", "Examine the USB cable"),
        (
            "The controller has protocol version 1. Load firmware 0.4.0 or later.",
            "Use the tab Firmware",
        ),
        ("The setup preview is open.", "Close the setup preview."),
        ("The free disk space is less than 2 GB.", "Make free space on the disk."),
    ],
)
def test_a_reason_why_the_app_cannot_arm_keeps_its_text_and_has_an_action(
    reason: str, next_action: str
) -> None:
    state = hit_state(inputs(arm=cannot_arm(reason)))
    assert state.kind is HitKind.NOT_READY
    assert state.action.startswith(reason)
    assert next_action in state.action


@pytest.mark.parametrize(
    "arm",
    [
        MAYBE,
        replace(ARMED, unconfirmed=True),
        replace(ARMED, state="stopped"),
        replace(MAYBE, state="stopped"),
        IDLE,
        None,
        cannot_arm("The controller is not connected."),
        replace(ARMED, state="bench"),
    ],
)
@pytest.mark.parametrize("session", ["none", "running", "ending"])
@pytest.mark.parametrize("link", [LINK, LOST])
def test_no_state_tells_that_the_strobe_is_not_armed(arm: Any, session: str, link: Any) -> None:
    """The safety block tells the arm state. Without a confirmed arm, no state tells to hit."""
    state = hit_state(inputs(arm=arm, session=session, link_status=link))
    assert "not armed" not in state.text.lower()
    assert "disarmed" not in state.text.lower()
    assert state.kind in (HitKind.NOT_CONNECTED, HitKind.NOT_READY)


# ---------------------------------------------------------------- the result


def test_the_values_of_a_result() -> None:
    data = shot_data(ball_speed_mps=56.0, vla_deg=17.8, hla_deg=-1.6)
    state = hit_state(inputs(result=LastResult(42, NOW, data)))
    speed = data.value("ball_speed_mps").text
    side = data.value("hla_deg").text.split()[1]
    assert state.word == "RESULT #0042"
    assert state.action == f"Ball speed {speed} mph   Launch 17.8 deg   1.6 deg {side}"
    assert state.colour == style.RESULT


def test_a_failed_check_gives_the_reason_and_what_to_do() -> None:
    result = replace(RESULT, failed_check=("frame_b", "No frame from camera B."))
    state = hit_state(inputs(result=result))
    assert state.action == "NO RESULT: No frame from camera B."
    assert state.detail == "Examine camera B and its cable. Hit again."
    assert state.colour == style.FAIL


def test_a_session_without_the_live_analysis_is_no_alarm() -> None:
    state = hit_state(inputs(result=replace(RESULT, data=no_shot_data(LIVE_OFF_TEXT))))
    assert (state.action, state.colour) == (f"NO RESULT: {LIVE_OFF_TEXT}.", style.NEUTRAL)


def test_a_missed_shot() -> None:
    state = hit_state(inputs(result=replace(RESULT, data=None)))
    assert (state.kind, state.word, state.colour) == (HitKind.RESULT, "MISSED", style.MISSED)
    assert state.action == "#0042: a missed-shot record has no analysis."


def test_a_result_ends_after_its_time() -> None:
    end = NOW + int(hs.RESULT_S * S)
    assert hit_state(inputs(result=RESULT, now_ns=end - 1)).kind is HitKind.RESULT
    assert hit_state(inputs(result=RESULT, now_ns=end)).kind is HitKind.READY


def test_a_shot_without_an_event_does_not_stay() -> None:
    end = NOW + int(hs.SHOT_WAIT_S * S)
    assert hit_state(inputs(shot=ShotInWork(1, NOW), now_ns=end)).kind is HitKind.SHOT
    assert hit_state(inputs(shot=ShotInWork(1, NOW), now_ns=end + 1)).kind is HitKind.READY


def test_a_ball_on_the_tee_ends_the_result() -> None:
    shown = replace(RESULT, tee_text=ts.GATE_OPEN_TEXT)
    assert hs.follow_tee(shown, ts.GATE_OPEN_TEXT) is shown
    away = hs.follow_tee(shown, ts.NO_IMAGE_TEXT)
    assert away is not None
    away = hs.follow_tee(away, ts.NO_BALL_TEXT)
    assert away is not None and away.tee_text == ts.NO_BALL_TEXT
    assert hs.follow_tee(away, ts.STILL_TEXT) is None
    assert hs.follow_tee(None, ts.STILL_TEXT) is None


def test_the_first_required_check_that_failed() -> None:
    rows = [
        {"name": "x", "pass": False, "required": False, "text": "no"},
        {"name": "frame_a", "pass": True, "required": True, "text": "ok"},
        {"name": "frame_b", "pass": False, "required": True, "text": "No frame from camera B."},
    ]
    assert hs.first_failed_check({"results": rows}) == ("frame_b", "No frame from camera B.")
    assert hs.first_failed_check(None) is None


# ---------------------------------------------------------------- the calibration


@pytest.mark.parametrize(
    ("cal", "live", "missing", "mark"),
    [
        (None, None, "", ""),
        (CAL, None, "", ""),
        (NO_CAL, "synthetic", "", ""),
        (NO_CAL, None, "There is no camera calibration.", hs.MARK_NO_HLA),
        (NO_CAL, "nominal", "There is no camera calibration.", hs.MARK_NO_HLA),
        (CAL, "no_session", "There is no session calibration.", hs.MARK_NO_HLA),
        (replace(CAL, status="fail"), None, "The session calibration failed.", hs.MARK_NO_HLA),
        (
            replace(CAL, session_calibration_id=None, status=None),
            None,
            "There is no session calibration.",
            hs.MARK_NO_HLA,
        ),
        (
            replace(CAL, camera_problem="rotation"),
            None,
            "The camera calibration cannot be used.",
            hs.MARK_NO_HLA,
        ),
        (
            replace(CAL, movement="moved"),
            "full",
            "The unit moved after the session calibration.",
            hs.MARK_MOVED,
        ),
    ],
)
def test_the_missing_calibration(cal: Any, live: str | None, missing: str, mark: str) -> None:
    status = None if live is None else out.LiveCalibrationStatus(0, live)
    assert hs.missing_calibration(cal, status) == (missing, mark)
    armed = hit_state(inputs(calibration=cal, live_calibration=status))
    assert (armed.kind, armed.mark) == (HitKind.READY, mark)
    idle = hit_state(inputs(calibration=cal, live_calibration=status, arm=IDLE))
    assert idle.kind == (HitKind.NOT_CALIBRATED if missing else HitKind.NOT_READY)


def test_not_calibrated_offers_the_key_r_only_when_it_arms() -> None:
    changes: dict[str, Any] = {"calibration": NO_CAL, "live_calibration": None}
    assert hit_state(inputs(arm=IDLE, **changes)).detail == "Push R to hit without it."
    blocked = hit_state(inputs(arm=cannot_arm("The setup preview is open."), **changes))
    assert blocked.detail == "The setup preview is open. Close the setup preview."
    fixture = replace(NO_CAL, session_cal_active=True)
    state = hit_state(inputs(arm=IDLE, calibration=fixture, live_calibration=None))
    assert state.detail == hs.FIXTURE_TEXT


# ---------------------------------------------------------------- the sequence


def test_the_sequence_of_the_states() -> None:
    """All the conditions at one time; then the first one goes away, and the next one shows."""
    everything: dict[str, Any] = {
        "fault": "Strobe on time",
        "link_status": LOST,
        "shot": ShotInWork(43, NOW),
        "result": RESULT,
        "calibration": NO_CAL,
        "live_calibration": None,
        "arm": IDLE,
        "tee": None,
    }
    steps: list[tuple[HitKind, dict[str, Any]]] = [
        (HitKind.FAULT, {}),
        (HitKind.NOT_CONNECTED, {"fault": None}),
        (HitKind.SHOT, {"link_status": LINK}),
        (HitKind.RESULT, {"shot": None}),
        (HitKind.NOT_CALIBRATED, {"result": None}),
        (HitKind.NOT_READY, {"calibration": CAL}),
        (HitKind.ARMED_NOT_WATCHED, {"arm": ARMED}),
        (HitKind.READY, {"tee": OPEN}),
    ]
    for kind, change in steps:
        everything.update(change)
        assert hit_state(inputs(**everything)).kind == kind


def test_the_sequence_in_not_ready() -> None:
    """The doubt about the arm is first, then the fixture, then the arm, then the tee."""
    no_ball = fake.tee_event("no_ball")
    blocked = cannot_arm("The setup preview is open.")
    first = hit_state(inputs(arm=MAYBE, calibration=FIXTURE, tee=no_ball))
    second = hit_state(inputs(arm=blocked, calibration=FIXTURE, tee=no_ball))
    third = hit_state(inputs(arm=blocked, tee=no_ball))
    last = hit_state(inputs(tee=no_ball))
    assert [first.action, second.action, last.action] == [
        hs.DOUBT_TEXT,
        hs.FIXTURE_TEXT,
        "Put a ball on the tee.",
    ]
    assert third.action.startswith("The setup preview is open.")


@pytest.mark.parametrize("gate", ["closed", None])
def test_only_an_open_gate_gives_ready(gate: str | None) -> None:
    assert hit_state(inputs(tee=fake.tee_event("placed", gate=gate))).kind is HitKind.NOT_READY
