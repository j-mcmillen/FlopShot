"""The hit state of the main window (ui/hit_state.py, issue #554): a pure function. Each state,
each NOT READY reason and the sequence of the states."""

from __future__ import annotations

import dataclasses
from dataclasses import replace
from typing import Any

import pytest

from flopshot.cameras.rotation import zone_rotation_text
from flopshot.core import core, health, watch_light
from flopshot.core import outputs as out
from flopshot.core import tee as core_tee
from flopshot.core.analysis import REASON_SESSION_CALIBRATION_OLD_CAMERA
from flopshot.core.calibration import NOT_SEEN_TEXT
from flopshot.dataset.shotdata import no_shot_data, shot_data_from_shot
from flopshot.ui import fake, style
from flopshot.ui import hit_state as hs
from flopshot.ui import tee_status as ts
from flopshot.ui.hit_state import HitInputs, HitKind, LastResult, ShotInWork, hit_state
from flopshot.ui.main_window import ZONE_MESSAGE
from flopshot.ui.page_names import page_names
from flopshot.ui.shot_entry import LIVE_OFF_TEXT
from flopshot.ui.status import calibration_text

S = 1_000_000_000
NOW = 1000 * S

LINK = out.LinkStatus(0, True, True, "connected")
LOST = out.LinkStatus(0, False, False, f"{core.DISCONNECT_TEXT} (the port is gone)")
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
            {"link_status": LOST, "arm": IDLE},
            HitKind.NOT_CONNECTED,
            "NOT CONNECTED",
            "The controller is disconn",
            None,
        ),
        (
            {"link_status": replace(LOST, no_answer=True), "arm": IDLE},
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
        ({"calibration": FIXTURE}, hs.FIXTURE_ARMED_TEXT),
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
        ({"tee": fake.tee_event("stale", gate="closed")}, "Wait for the watch frames."),
        ({"tee": fake.tee_event("stale", gate=None)}, "Wait for the watch frames."),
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
            "Use the page Settings",
        ),
        ("The setup preview is open.", "Leave that page."),
        ("The free disk space is less than 2 GB.", "Make free space on the disk."),
    ],
)
def test_a_reason_why_the_app_cannot_arm_keeps_its_text_and_has_an_action(
    reason: str, next_action: str
) -> None:
    state = hit_state(inputs(arm=cannot_arm(reason)))
    assert state.kind is HitKind.NOT_READY
    assert state.action.startswith(page_names(reason))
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


def test_a_start_failure_that_stops_the_shots() -> None:
    """Review of pull request 563, finding 4: each part without which a hit gives no shot. The
    radar alone too (owner decision of 29 December 2026): a shot of the microphone fails the
    required check ``radar_data``."""
    for part in ("sequencer", "strobe", "adc", "camera", "radar"):
        link = replace(LINK, failed=(part, "dump"))
        for changes in ({}, {"arm": IDLE}, {"tee": None}):
            for cal in (CAL, NO_CAL):
                i = inputs(link_status=link, calibration=cal, live_calibration=None, **changes)
                state = hit_state(i)
                assert state.kind is HitKind.NOT_READY, (part, changes)
                assert health.PART_TEXTS[part] in state.action
                assert "Disconnect the controller from its power" in state.action
                # Nobody goes to the unit while the strobe is armed.
                assert state.action.startswith("Push Stop (Esc) first.") is (i.arm is ARMED)
                assert hs.NO_CALIBRATION_ACTION not in state.text
    # The doubt about the arm state stays the first condition.
    link = replace(LINK, failed=("strobe",))
    assert hit_state(inputs(link_status=link, arm=MAYBE)).action == hs.DOUBT_TEXT


def test_the_other_start_failures_do_not_stop_the_shots() -> None:
    """The microphone alone: the radar starts a shot. The dump: only the data of a missed shot."""
    for failed in (("mic",), ("dump",), ("mic", "dump")):
        assert hit_state(inputs(link_status=replace(LINK, failed=failed))).kind is HitKind.READY
    state = hit_state(inputs(link_status=replace(LINK, failed=("mic", "radar"))))
    assert state.kind is HitKind.NOT_READY
    assert health.PART_TEXTS["mic"] in state.action and health.PART_TEXTS["radar"] in state.action


def test_the_text_of_a_link_that_the_app_does_not_open_again() -> None:
    """Review of pull request 563, finding 7: a refused protocol version."""
    refused = (
        "The controller has protocol version 1 (firmware 0.3.0). This app needs protocol version "
        "2 or later. Load the firmware again (firmware 0.4.0 or later). The app does not use the "
        "port until you tell it to try again."
    )
    state = hit_state(inputs(link_status=replace(LOST, text=refused), arm=IDLE))
    assert (state.kind, state.action) == (HitKind.NOT_CONNECTED, refused)
    assert state.detail == "Push Connect to try again."
    # The usual texts of the core: the app tries again by itself.
    for text in (
        core.DISCONNECT_TEXT,
        core.NO_ANSWER_TEXT,
        core.RECONNECT_TEXT,
        core.TAKE_BACK_TEXT,
        "",
    ):
        state = hit_state(inputs(link_status=replace(LOST, text=text), arm=IDLE))
        assert state.action.startswith("The controller is disconnected. Examine"), text
        assert state.detail == "The app tries to connect again."


def test_a_lost_link_while_the_strobe_can_be_armed_keeps_the_user_away() -> None:
    """Review of pull request 563, finding 9."""
    away = "Keep away from the emitters until the end of the arm time."
    for arm in (ARMED, MAYBE, replace(ARMED, state="stopped"), replace(ARMED, state="bench")):
        for link in (LOST, replace(LOST, no_answer=True), replace(LOST, text="Refused.")):
            assert hit_state(inputs(arm=arm, link_status=link)).action.startswith(away)
    for arm in (IDLE, None):
        assert away not in hit_state(inputs(arm=arm, link_status=LOST)).text


def test_the_instruction_of_a_closed_fault_comes_before_the_calibration() -> None:
    """Review of pull request 563, finding 8."""
    changes: dict[str, Any] = {
        "calibration": NO_CAL,
        "live_calibration": None,
        "after_fault": hs.AFTER_POWER_OFF_TEXT,
    }
    blocked = cannot_arm("The setup preview is open.")
    for arm in (IDLE, blocked, None):
        state = hit_state(inputs(arm=arm, **changes))
        assert (state.kind, state.action) == (HitKind.NOT_READY, hs.AFTER_POWER_OFF_TEXT)
    assert hit_state(inputs(arm=blocked, **changes)).detail == (
        "The page with the pictures is open. Leave that page."
    )


# ---------------------------------------------------------------- the result


def test_the_values_of_a_result() -> None:
    data = shot_data(ball_speed_mps=56.0, vla_deg=17.8, hla_deg=-1.6)
    state = hit_state(inputs(result=LastResult(42, NOW, data)))
    speed = data.value("ball_speed_mps").text
    side = data.value("hla_deg").text.split()[1]
    assert state.word == "RESULT #0042"
    assert state.action == f"Ball speed {speed} mph   Launch 17.8 deg   1.6 deg {side}"
    assert state.colour == style.RESULT


def values(**found: tuple[float, str, float | None]) -> Any:
    """The shot data of ``key=(value, status, confidence)``."""
    return shot_data_from_shot(
        {k: {"value": v, "status": s, "confidence": c} for k, (v, s, c) in found.items()}, "ok"
    )


def test_a_result_tells_which_values_are_estimated_or_have_a_low_confidence() -> None:
    """Review of pull request 563, finding 3: a word, not only a colour."""
    mixed = values(
        ball_speed_mps=(56.0, "measured", 0.9),
        vla_deg=(17.8, "estimated", 0.9),
        hla_deg=(1.6, "measured", 0.5),
    )
    assert hit_state(inputs(result=LastResult(42, NOW, mixed))).action == (
        "Ball speed 125.3 mph   Launch 17.8 deg (estimated)   1.6 deg R (low confidence)"
    )
    same = {
        "ball_speed_mps": (56.0, "estimated", 0.5),
        "vla_deg": (17.8, "estimated", 0.5),
        "hla_deg": (1.6, "estimated", 0.5),
    }
    assert hs.values_text(values(**same)) == (
        "Estimated, low confidence: ball speed 125.3 mph   launch 17.8 deg   1.6 deg R"
    )
    assert hs.values_text(values(hla_deg=(1.6, "estimated", None))) == (
        "Direction 1.6 deg R (estimated)"
    )
    club = values(club_speed_mps=(38.0, "estimated", 0.9))
    assert hs.values_text(club) == "Club speed 85.0 mph (estimated)"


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
        (NO_CAL, None, "There is no camera calibration.", hs.MARK_NOMINAL),
        (NO_CAL, "nominal", "There is no camera calibration.", hs.MARK_NOMINAL),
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
            hs.MARK_NOMINAL,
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


def test_the_app_waits_for_the_second_camera() -> None:
    """Review of pull request 563, finding 11a: this is not a missing calibration."""
    waits = replace(
        CAL,
        session_calibration_id=None,
        status=None,
        camera_waiting=True,
        camera_optics="provisional",
    )
    text = calibration_text(waits)[2].split("\n")[0]
    assert text.startswith("The app waits for the second camera")
    for mode in (None, "nominal", "no_session"):
        live = None if mode is None else out.LiveCalibrationStatus(0, mode)
        state = hit_state(inputs(calibration=waits, live_calibration=live, arm=IDLE))
        assert state.kind is HitKind.NOT_CALIBRATED and state.button is None
        assert state.action == f"{text} Connect the second camera."
        # Until then the app does not use the calibration: no ball values.
        armed = hit_state(inputs(calibration=waits, live_calibration=live))
        assert armed.mark == (hs.MARK_NO_HLA if mode == "no_session" else hs.MARK_NOMINAL)
        assert "There is no session calibration" not in state.text


def test_a_session_calibration_with_an_old_camera_calibration_has_a_mark() -> None:
    """Review of pull request 563, finding 11b: the text of the core, in each state."""
    text = (
        "The session calibration was made with another camera calibration: do the session "
        "calibration again."
    )
    live = out.LiveCalibrationStatus(0, "full", REASON_SESSION_CALIBRATION_OLD_CAMERA, text)
    kinds = []
    for changes in ({}, {"arm": IDLE}, {"tee": None}):
        state = hit_state(inputs(live_calibration=live, **changes))
        kinds.append(state.kind)
        assert state.mark == text
    assert kinds == [HitKind.READY, HitKind.NOT_READY, HitKind.ARMED_NOT_WATCHED]


def test_not_calibrated_offers_the_key_r_only_when_it_arms() -> None:
    changes: dict[str, Any] = {"calibration": NO_CAL, "live_calibration": None}
    no_values = "Push R to hit without it: the shot gives no ball values."
    assert hit_state(inputs(arm=IDLE, **changes)).detail == no_values
    nominal = {**changes, "live_calibration": out.LiveCalibrationStatus(0, "nominal")}
    assert hit_state(inputs(arm=IDLE, **nominal)).detail == no_values
    # Without the session calibration only, the shot has its ball speed.
    session = {"calibration": CAL, "live_calibration": out.LiveCalibrationStatus(0, "no_session")}
    assert hit_state(inputs(arm=IDLE, **session)).detail == "Push R to hit without it."
    blocked = hit_state(inputs(arm=cannot_arm("The setup preview is open."), **changes))
    assert blocked.detail == "The page with the pictures is open. Leave that page."
    fixture = replace(NO_CAL, session_cal_active=True)
    state = hit_state(inputs(arm=IDLE, calibration=fixture, live_calibration=None))
    assert state.detail == hs.FIXTURE_TEXT


def test_nobody_goes_to_the_fixture_while_the_strobe_is_in_use() -> None:
    """The text "Remove the fixture" shows only when the strobe is not armed and nothing arms it."""
    fields = {f.name: getattr(ARMED, f.name) for f in dataclasses.fields(ARMED)}
    armed_step = out.ArmState(**fields, step="session_calibration")
    waits = out.WatchLightEvent(1, "waiting", ("session_calibration",), "text")
    in_use = [
        {"arm": armed_step},
        {"arm": ARMED, "calibration": replace(FIXTURE, frames_running=True)},
        {"arm": IDLE, "light": waits},
        {"arm": armed_step, "light": replace(waits, state="on")},
    ]
    for changes in in_use:
        state = hit_state(inputs(**{"calibration": FIXTURE} | changes))
        assert (state.kind, state.action) == (HitKind.NOT_READY, hs.SESSION_LIGHT_TEXT)
        assert "Remove" not in state.action + state.detail
    after = hit_state(inputs(calibration=FIXTURE, arm=IDLE, light=replace(waits, state="off")))
    assert (after.action, after.detail) == (hs.FIXTURE_TEXT, hs.FIXTURE_DETAIL)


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
    assert third.action.startswith("The page with the pictures is open.")


def test_a_gate_that_the_core_does_not_know_gives_no_ready() -> None:
    """Review of pull request 563, finding 1. The tee indicator shows TEE READY then."""
    text = "The app does not know the state of the ball gate. Wait."
    for state in ("placed", "stale", "no_ball"):
        for gate in ("open", "closed"):
            tee = replace(fake.tee_event(state, gate=gate), gate_known=False)
            shown = hit_state(inputs(tee=tee))
            assert (shown.kind, shown.action) == (HitKind.NOT_READY, text), (state, gate)
    # The watcher sent stop: this is more important than the gate.
    fault = fake.tee_event(None, flash_ok=False, reason="Watch flash not seen")
    shown = hit_state(inputs(tee=replace(fault, gate_known=False)))
    assert shown.action == "Watch flash not seen. Push R to arm again."


def test_an_open_gate_without_a_tee_image_tells_that_a_trigger_starts_a_shot() -> None:
    """Review of pull request 563, finding 2 (the cause in the core is issue #567)."""
    stale = fake.tee_event("stale", gate="open")
    state = hit_state(inputs(tee=stale))
    assert (state.kind, state.word) == (HitKind.ARMED_NOT_WATCHED, "NO TEE IMAGE")
    assert state.action == "The ball gate is open: a trigger starts a shot."
    assert state.colour == style.NOT_WATCHED
    for arm in (IDLE, MAYBE, replace(ARMED, unconfirmed=True), replace(ARMED, arm_end_ns=NOW)):
        assert hit_state(inputs(tee=stale, arm=arm)).kind is HitKind.NOT_READY
    for other in (
        fake.tee_event("stale", gate="closed"),
        fake.tee_event("stale", gate=None),
        replace(stale, gate_known=False),
    ):
        shown = hit_state(inputs(tee=other))
        assert shown.kind is HitKind.NOT_READY and hs.STALE_OPEN_TEXT not in shown.text


@pytest.mark.parametrize("gate", ["closed", None])
def test_only_an_open_gate_gives_ready(gate: str | None) -> None:
    assert hit_state(inputs(tee=fake.tee_event("placed", gate=gate))).kind is HitKind.NOT_READY


# ---------------------------------------------------------------- the setup light (issue #613)

#: Each input of the tee that changes the state while the strobe is armed.
TEES: dict[str, Any] = {
    "no event": None,
    "off": fake.tee_event(None, enabled=False),
    "off, gate open": fake.tee_event(None, enabled=False, gate="open"),
    "off, gate closed": fake.tee_event(None, enabled=False, gate="closed"),
    "no zone": fake.tee_event("off"),
    "no status": fake.tee_event(None),
    "no status, gate open": fake.tee_event(None, gate="open"),
    "stale": fake.tee_event("stale"),
    "stale, gate open": fake.tee_event("stale", gate="open"),
    "stale, no gate": fake.tee_event("stale", gate=None),
    "no ball": fake.tee_event("no_ball"),
    "several": fake.tee_event("several"),
    "moving": fake.tee_event("moving"),
    "dark": fake.tee_event("dark"),
    "placed": fake.tee_event("placed"),
    "placed, no gate": fake.tee_event("placed", gate=None),
    "open": OPEN,
    "open, not known": replace(OPEN, gate_known=False),
    "flash fault": fake.tee_event("dark", flash_ok=False, reason="Watch flash not seen."),
}


def light(state: str) -> Any:
    users = () if state == "off" else ("preview",)
    return out.WatchLightEvent(NOW, state, users, "text")  # type: ignore[arg-type]


@pytest.mark.parametrize("name", TEES)
@pytest.mark.parametrize("calibration", [CAL, NO_CAL])
def test_an_arm_for_the_light_never_tells_that_a_trigger_starts_a_shot(
    name: str, calibration: Any
) -> None:
    """Also in the short time between the arm and the event "on" (review finding 5)."""
    for state in ("waiting", "on"):
        shown = hit_state(inputs(tee=TEES[name], light=light(state), calibration=calibration))
        assert shown.kind is HitKind.NOT_READY, (state, shown)
        assert "starts a shot" not in shown.text and "Hit the ball" not in shown.text
        if state == "waiting":  # the gate is possibly open: no promise
            assert "no shot" not in shown.text.lower()
        if name != "flash fault":
            assert "light" in shown.action.lower() and shown.mark == ""


def test_the_doubt_about_the_arm_comes_before_the_light() -> None:
    for state in ("waiting", "on"):
        assert hit_state(inputs(arm=MAYBE, light=light(state))).action == hs.DOUBT_TEXT


#: The states without the light, as they were before issue #613 (calculated with the module of
#: ``main`` of that time): armed, with a calibration. The word, and the start of the action.
WITHOUT_THE_LIGHT = {
    "no event": "TEE NOT WATCHED: A trigger starts a shot.",
    "off": "TEE NOT WATCHED: A trigger starts a shot.",
    "off, gate open": "TEE NOT WATCHED: A trigger starts a shot.",
    "off, gate closed": "TEE NOT WATCHED: A trigger starts a shot.",
    "no zone": "TEE NOT WATCHED: A trigger starts a shot.",
    "no status": "NOT READY: Wait for the watch frames.",
    "no status, gate open": "TEE READY: Hit the ball.",
    "stale": "NOT READY: Wait for the watch frames.",
    "stale, gate open": "NO TEE IMAGE: The ball gate is open: a trigger starts a shot.",
    "stale, no gate": "NOT READY: Wait for the watch frames.",
    "no ball": "NOT READY: Put a ball on the tee.",
    "several": "NOT READY: More than one ball near the tee.",
    "moving": "NOT READY: Keep the ball still.",
    "dark": "NOT READY: No usable image of the tee zone.",
    "placed": "NOT READY: The ball is on the tee.",
    "placed, no gate": "NOT READY: The ball is on the tee.",
    "open": "TEE READY: Hit the ball.",
    "open, not known": "NOT READY: The app does not know the state of the ball gate.",
    "flash fault": "NOT READY: Watch flash not seen.",
}


def test_without_the_light_the_states_are_those_of_before() -> None:
    for name, tee in TEES.items():
        for lamp in (None, light("off")):
            shown = hit_state(inputs(tee=tee, light=lamp))
            assert f"{shown.word}: {shown.action}".startswith(WITHOUT_THE_LIGHT[name]), shown


def test_page_names_has_only_the_names_that_the_core_still_uses() -> None:
    """Issue #639: the core names the pages. Only the texts of ``core/arm.py`` and of
    ``core/watch_light.py`` still name the setup preview."""
    close = watch_light.BLOCKED.format(
        name="The setup preview", close=watch_light._CLOSE["preview"]
    )
    shown = page_names(close)
    assert shown.startswith("The page with the pictures asked for the light")
    assert "or leave that page. Then push Ready (R)." in shown
    assert (
        page_names(watch_light._NOT_THERE["preview"]) == "The page with the pictures is not open."
    )
    refused = f"No light for {watch_light._NAMES['preview']}: a reason"
    assert page_names(refused) == "No light for the page with the pictures: a reason"


@pytest.mark.parametrize(
    "text",
    [
        core_tee.KEPT_ZONES_TEXT,
        core_tee.KEPT_CAMERA_UNKNOWN_TEXT,
        core_tee.KEPT_ZONE_SIZE_TEXT,
        core_tee.KEPT_ZONE_UNKNOWN_TEXT,
        zone_rotation_text("a", 0, 180),
        NOT_SEEN_TEXT,
    ],
)
def test_the_texts_of_the_core_name_the_page(text: str) -> None:
    """The log file has the text that the page shows."""
    assert page_names(text) == text
    assert "page Tee zones" in text or "page Session calibration" in text


@pytest.mark.parametrize(
    "text",
    [
        core_tee.KEPT_CAMERA_UNKNOWN_TEXT.format(camera="B"),
        core_tee.KEPT_ZONE_SIZE_TEXT.format(camera="B", saved="1 x 1", now="2 x 2"),
        core_tee.KEPT_ZONE_UNKNOWN_TEXT.format(camera="B"),
        zone_rotation_text("b", 0, 180),
    ],
)
def test_the_page_finds_the_camera_in_a_text_of_the_core_about_its_zone(text: str) -> None:
    """The main window keeps these texts for the step "Tee zones" of the page Setup."""
    found = ZONE_MESSAGE.search(text)
    assert found is not None and (found[1] or found[2]) == "B"


def test_the_page_of_the_light_has_its_own_words_for_the_reason_of_the_core() -> None:
    refused = "The app does not arm the strobe: The setup preview is open."
    assert hs.page_words(refused, None) == refused
    for title in ("Camera pictures", "Tee zones"):
        text = hs.page_words(refused, hs.LightPage(title))
        assert "setup preview" not in text and f"The page {title} is open" in text
        assert f"Ask for the light again, or leave {title}." in text
    # Without the light (the pictures with a lamp) there is no light to ask for.
    text = hs.page_words(refused, hs.LightPage("Tee zones", looking=True))
    assert text.endswith("The page Tee zones is open. End the pictures, or leave Tee zones.")
    free = "The free disk space is less than 2 GB."
    assert hs.page_words(free, hs.LightPage("Tee zones")) == free
    page = hs.LightPage("Tee zones", looking=True)
    state = hit_state(inputs(arm=cannot_arm("The setup preview is open."), light_page=page))
    assert state.action == "End the pictures, or leave Tee zones."
    # A moment after the page is left, the core still blocks the arm: no old window is named.
    state = hit_state(inputs(arm=cannot_arm("The setup preview is open.")))
    assert "preview" not in state.text
