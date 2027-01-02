"""The states of the steps of the page Setup (issue #593): ``ui/setup_steps.py``, no window."""

from __future__ import annotations

import itertools
from dataclasses import replace
from typing import Any

import pytest

from flopshot.core import outputs as out
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import fake, style
from flopshot.ui import opengolfsim_settings as ogs
from flopshot.ui import setup_steps as ss
from flopshot.ui.hit_state import HitInputs, HitKind, hit_state
from flopshot.ui.setup_steps import (
    NECESSARY,
    OutputView,
    SetupInputs,
    Step,
    StepKey,
    StepState,
    first_open_step,
    setup_mark,
    setup_steps,
)
from flopshot.ui.tee_settings import NEXT_ARM_TEXT

DONE, TO_DO, OPTIONAL = StepState.DONE, StepState.TO_DO, StepState.OPTIONAL
PROBLEM, NOT_KNOWN = StepState.PROBLEM, StepState.NOT_KNOWN

LINK = out.LinkStatus(1, True, True, "ready", {"fw": "0.7.0", "proto": 6}, "COM5")
CAMERAS = {c: out.CameraStatus(1, c, True, "trigger", "open") for c in ("a", "b")}
CONFIG = TeeWatchConfig(
    zones={"a": TeeZone(640.0, 400.0, 80.0), "b": TeeZone(600.0, 300.0, 70.0)},
    rotations={"a": 180, "b": 180},
    image_sizes={"a": (1280, 800), "b": (1280, 800)},
)
ONLY_A = replace(CONFIG, zones={"a": CONFIG.zones["a"]})
NO_ZONES = replace(CONFIG, zones={})
CAL = out.CalibrationStatusEvent(1, "cam-1", False, "ses-1", "ok", 0.6, camera_optics="final")
NO_CAL = out.CalibrationStatusEvent(1, None, False, None, None)


def tee(
    config: TeeWatchConfig | None = CONFIG,
    *,
    saved: TeeWatchConfig | None = None,
    enabled: bool = True,
    on: bool = True,
    kept: bool = False,
    reason: str = "",
    flash_ok: bool | None = True,
) -> Any:
    event = fake.tee_event(
        config=config, enabled=enabled, config_enabled=on, reason=reason, flash_ok=flash_ok
    )
    return replace(event, saved_config=saved or config, kept=kept)


MIXED = "The tee watcher needs the cameras with a zone in one mode (all trigger or all stream)."
NO_ZONE_REASON = "No tee zone: set a zone on the page Tee zones."
NO_ZONE_TEXT = "No tee zone: set a zone on the page Tee zones."  # as the user reads it


def quiet(event: Any) -> Any:
    """An event without a watch run: not armed, or armed without the tee watcher."""
    return replace(event, status=None, gate=None, watch=False, lit=False, flash_ok=None)


#: Events of the real core, as (not armed, armed): test_ui_setup_page.py compares them with it.
#: Camera A in trigger mode and camera B in stream mode, with zones.
MIXED_MODES = (quiet(tee(reason=MIXED)), quiet(tee(reason=MIXED, enabled=False)))
#: Kept zones that the core refuses: no zone is in use.
REFUSED_ZONES = tuple(
    quiet(tee(NO_ZONES, saved=CONFIG, kept=True, enabled=enabled, reason=NO_ZONE_REASON))
    for enabled in (True, False)
)
#: The link was lost while the strobe was armed: the core keeps the values of the arm.
LINK_LOST = replace(tee(reason="The controller is not connected."), gate_known=False)
NO_LINK = out.LinkStatus(2, False, False, "port lost")


def live(mode: str, text: str = "", code: str = "") -> Any:
    return out.LiveCalibrationStatus(1, mode, code, text)


ALL_DONE = SetupInputs("running", LINK, CAMERAS, calibration=CAL, tee=tee())


def step(key: StepKey, inputs: SetupInputs) -> Step:
    steps = setup_steps(inputs)
    assert [s.key for s in steps] == list(StepKey) and [s.number for s in steps] == [*range(1, 9)]
    return steps[list(StepKey).index(key)]


def test_the_sequence_and_the_necessary_steps() -> None:
    assert [ss.TITLES[key] for key in StepKey] == [
        "Connection",
        "Camera pictures",
        "Focus of the lenses",
        "Camera calibration",
        "Tee zones",
        "Tee watcher",
        "Session calibration",
        "OpenGolfSim",
    ]
    assert [list(StepKey).index(k) + 1 for k in StepKey if k in NECESSARY] == [1, 4, 5, 6, 7]


@pytest.mark.parametrize("session", ["none", "starting", "ending"])
def test_nothing_is_done_without_a_session(session: str) -> None:
    """Also with old events: the app does not know the state of a session that does not run."""
    for step_ in setup_steps(replace(ALL_DONE, session=session)):
        assert step_.state in (NOT_KNOWN, OPTIONAL), step_
    first = step(StepKey.CONNECTION, replace(ALL_DONE, session=session))
    assert (first.action == "start_session") == (session == "none")


def test_nothing_is_done_without_an_event() -> None:
    for step_ in setup_steps(SetupInputs("running")):
        assert step_.state in (NOT_KNOWN, OPTIONAL), step_


def lost(camera: str) -> dict[str, Any]:
    return {**CAMERAS, camera: out.CameraStatus(1, camera, False, None, "the camera is lost")}


@pytest.mark.parametrize(
    ("changes", "state", "text", "action"),
    [
        ({}, DONE, "Controller COM5, firmware 0.7.0. Camera A trigger mode.", "connection"),
        ({"link_status": None}, NOT_KNOWN, "connects to the controller", "connection"),
        (
            {"link_status": out.LinkStatus(1, True, False, "opening")},
            NOT_KNOWN,
            "connects to the controller",
            "connection",
        ),
        (
            {"link_status": out.LinkStatus(1, False, False, "port lost")},
            PROBLEM,
            "Port lost. To change the port or the cameras, start the app again.",
            "reconnect:controller",
        ),
        (
            {"link_status": out.LinkStatus(1, False, False, "x", released=True)},
            NOT_KNOWN,
            "firmware update",
            "connection",
        ),
        ({"link_status": replace(LINK, failed=("radar",))}, PROBLEM, "radar", "connection"),
        ({"cameras": lost("a")}, PROBLEM, "Camera A: The camera is lost.", "reconnect:a"),
        ({"cameras": lost("b")}, PROBLEM, "Camera B: The camera is lost.", "reconnect:b"),
        ({"cameras": {"a": CAMERAS["a"]}}, NOT_KNOWN, "No state of camera B", "connection"),
    ],
)
def test_connection(changes: dict[str, Any], state: StepState, text: str, action: str) -> None:
    got = step(StepKey.CONNECTION, replace(ALL_DONE, **changes))
    assert got.state is state and text in got.text and got.action == action and got.button


def test_the_lost_controller_comes_before_a_lost_camera() -> None:
    link = out.LinkStatus(1, False, False, "port lost")
    got = step(StepKey.CONNECTION, replace(ALL_DONE, link_status=link, cameras=lost("a")))
    assert got.action == "reconnect:controller"


def test_camera_pictures_gives_the_values_and_never_counts() -> None:
    inputs = replace(
        ALL_DONE,
        camera_settings={"a": {"rotation": 180, "exposure": -6.0}, "b": {"rotation": 0}},
        rotations={"a": 180, "b": 90},
    )
    got = step(StepKey.PICTURES, inputs)
    assert got.state is OPTIONAL and got.action == "pictures"
    assert got.text == (
        "Camera A: rotation 180 degrees, exposure -6. "
        "Camera B: rotation 0 degrees (90 from the next session)."
    )
    without = step(StepKey.PICTURES, SetupInputs(rotations={"a": 180, "b": 0}))
    assert without.text.endswith("Camera B: rotation 0 degrees. The exposure is not known.")


def test_the_focus_is_optional_or_done_in_this_session() -> None:
    got = step(StepKey.FOCUS, ALL_DONE)
    assert (got.state, got.text, got.action) == (OPTIONAL, ss.FOCUS_TEXT, "focus")
    done = replace(ALL_DONE, focus_done=True)
    assert (step(StepKey.FOCUS, done).state, step(StepKey.FOCUS, done).text) == (
        DONE,
        ss.FOCUS_DONE_TEXT,
    )
    assert step(StepKey.FOCUS, replace(done, session="none")).state is OPTIONAL


@pytest.mark.parametrize(
    ("cal", "mode", "state", "text"),
    [
        (CAL, None, DONE, "Calibration cam-1, final."),
        (replace(CAL, camera_optics="provisional"), None, DONE, "cam-1, provisional."),
        (NO_CAL, None, TO_DO, ss.NO_CAMERA_CALIBRATION_TEXT),
        (replace(CAL, camera_problem="other rotation"), None, PROBLEM, "Other rotation."),
        (
            replace(CAL, camera_waiting=True, session_calibration_id=None),
            None,
            NOT_KNOWN,
            "waits for the second camera",
        ),
        (CAL, live("nominal", "the file is damaged"), PROBLEM, "The file is damaged."),
        (NO_CAL, live("synthetic"), DONE, ss.SYNTHETIC_TEXT),
        (None, None, NOT_KNOWN, ss.WAIT_TEXT),
    ],
)
def test_camera_calibration(cal: Any, mode: Any, state: StepState, text: str) -> None:
    got = step(StepKey.CAMERA_CALIBRATION, replace(ALL_DONE, calibration=cal, live=mode))
    assert got.state is state and text in got.text and got.action == "camera_calibration"


WAITS = "The kept tee zone of camera B is used from the next arm."
SIZE = "The kept tee zone of camera B is for 1280 x 800 images. The zone is not used."


@pytest.mark.parametrize(
    ("event", "texts", "state", "text"),
    [
        (tee(), {}, DONE, "Camera A and camera B."),
        (tee(ONLY_A), {}, DONE, "Camera A only. Camera B has no tee zone."),
        (tee(kept=True), {}, DONE, ss.KEPT_TEXT),
        (tee(NO_ZONES), {}, TO_DO, ss.NO_ZONES_TEXT),
        (tee(ONLY_A, saved=CONFIG), {"b": SIZE}, PROBLEM, SIZE),
        (tee(ONLY_A, saved=CONFIG), {}, PROBLEM, "the tee zone of camera B"),
        (tee(ONLY_A, saved=CONFIG), {"b": WAITS}, TO_DO, WAITS),
        (
            tee(NO_ZONES, saved=ONLY_A, reason="The kept tee zone of camera A is not used: x."),
            {},
            PROBLEM,
            "The kept tee zone of camera A is not used: x.",
        ),
        (tee(None, enabled=False, on=False), {}, TO_DO, ss.NO_ZONES_TEXT),
        (tee(None), {}, NOT_KNOWN, ss.WAIT_TEXT),
        (None, {}, NOT_KNOWN, ss.WAIT_TEXT),
        (MIXED_MODES[0], {}, DONE, "Camera A and camera B."),
        (REFUSED_ZONES[0], {"a": SIZE, "b": SIZE}, PROBLEM, SIZE),
    ],
)
def test_tee_zones(event: Any, texts: dict[str, str], state: StepState, text: str) -> None:
    got = step(StepKey.TEE_ZONES, replace(ALL_DONE, tee=event, zone_texts=texts))
    assert got.state is state and text in got.text and got.action == "tee_zones"
    kept = event is not None and event.kept and state is DONE
    assert got.state_word == ("done, check it" if kept else state.value)


def test_a_text_about_a_zone_that_is_in_use_again_does_not_show() -> None:
    got = step(StepKey.TEE_ZONES, replace(ALL_DONE, zone_texts={"b": SIZE}))
    assert got.state is DONE and SIZE not in got.text


def test_zones_of_an_earlier_session_that_the_core_does_not_have() -> None:
    got = step(StepKey.TEE_ZONES, replace(ALL_DONE, tee=tee(NO_ZONES), earlier_zones=True))
    assert got.state is TO_DO and got.text == ss.EARLIER_ZONES_TEXT


@pytest.mark.parametrize(
    ("event", "state", "text", "action"),
    [
        (tee(), DONE, "On, with watch flashes, still time 1 s.", "tee_off"),
        (tee(replace(CONFIG, lit=False)), DONE, "On, without watch flashes", "tee_off"),
        (tee(enabled=False, on=False), TO_DO, ss.WATCHER_OFF_TEXT, "tee_on"),
        (tee(NO_ZONES, enabled=False, on=False), TO_DO, ss.ZONES_FIRST_TEXT, "tee_on"),
        (
            tee(enabled=False, reason="old firmware"),
            PROBLEM,
            "It cannot operate. Old firmware.",
            "tee_off",
        ),
        (tee(NO_ZONES, enabled=False, reason="No tee zone"), TO_DO, "No tee zone.", "tee_off"),
        (tee(flash_ok=False, reason="no watch flash"), PROBLEM, "No watch flash.", "tee_off"),
        (None, NOT_KNOWN, ss.WAIT_TEXT, ""),
        (MIXED_MODES[0], PROBLEM, f"It cannot operate. {MIXED}", "tee_off"),
        (MIXED_MODES[1], PROBLEM, f"It cannot operate. {MIXED}", "tee_off"),
        (
            REFUSED_ZONES[0],
            TO_DO,
            f"It cannot operate. {NO_ZONE_TEXT}",
            "tee_off",
        ),
        (
            REFUSED_ZONES[1],
            TO_DO,
            f"It cannot operate. {NO_ZONE_TEXT}",
            "tee_off",
        ),
        (tee(NO_ZONES), TO_DO, ss.ZONES_FIRST_TEXT, "tee_off"),
        (tee(None), NOT_KNOWN, ss.WAIT_TEXT, ""),
    ],
)
def test_tee_watcher(event: Any, state: StepState, text: str, action: str) -> None:
    got = step(StepKey.TEE_WATCHER, replace(ALL_DONE, tee=event))
    assert got.state is state and text in got.text and got.action == action
    assert NEXT_ARM_TEXT not in got.text
    if got.action:
        later = step(StepKey.TEE_WATCHER, replace(ALL_DONE, tee=event, waits_for_arm=True))
        assert later.text.endswith(NEXT_ARM_TEXT)


@pytest.mark.parametrize(
    "link",
    [
        None,
        NO_LINK,
        out.LinkStatus(2, True, False, "opening"),
        out.LinkStatus(2, False, False, "x", released=True),
    ],
)
@pytest.mark.parametrize("event", [tee(), LINK_LOST, tee(NO_ZONES, enabled=False, on=False)])
def test_the_tee_steps_are_not_known_without_the_controller(link: Any, event: Any) -> None:
    """The last event of the core is old then: it is not a state of now."""
    inputs = replace(ALL_DONE, link_status=link, tee=event)
    for key in (StepKey.TEE_ZONES, StepKey.TEE_WATCHER):
        got = step(key, inputs)
        assert got.state is NOT_KNOWN and "controller" in got.text, got
    text = mark(inputs)[0]
    assert text == ("1 problem" if link is NO_LINK else "3 not known")


def test_the_tee_watcher_that_waits_for_the_next_arm_is_no_problem() -> None:
    """The user switched it on while the strobe was armed without it (event of the real core)."""
    event = quiet(tee(enabled=False, reason="The tee watcher is off."))
    got = step(StepKey.TEE_WATCHER, replace(ALL_DONE, tee=event, waits_for_arm=True))
    assert got.state is TO_DO and got.text.endswith(NEXT_ARM_TEXT)
    assert "watcher is off" not in got.text and "cannot" not in got.text


def test_all_steps_done_never_shows_when_the_hit_state_tells_that_it_is_not() -> None:
    """Each combination of these events, not armed and armed, against the hit state."""
    tees = [
        (quiet(tee()), tee()),
        (quiet(tee(ONLY_A)), tee(ONLY_A)),
        MIXED_MODES,
        REFUSED_ZONES,
        (LINK_LOST, LINK_LOST),
        (quiet(tee(NO_ZONES)), quiet(tee(NO_ZONES, enabled=False, reason=NO_ZONE_REASON))),
        (quiet(tee(enabled=False, on=False)), quiet(tee(enabled=False, on=False))),
        (None, None),
    ]
    links = [LINK, None, NO_LINK, out.LinkStatus(2, True, False, "opening")]
    cals = [
        CAL,
        NO_CAL,
        None,
        replace(CAL, movement="moved"),
        replace(CAL, status="fail"),
        replace(CAL, camera_problem="x"),
        replace(CAL, session_calibration_id=None, status=None),
    ]
    lives = [None, live("full"), live("nominal", "x"), live("no_session", "x"), live("synthetic")]
    idle = out.ArmState(1, False, "Not armed.", "idle", None, None, True, "")
    armed = out.ArmState(1, True, "Armed.", "armed", 10**12, 10**12, True, "")
    never = (HitKind.NOT_CONNECTED, HitKind.NOT_CALIBRATED, HitKind.ARMED_NOT_WATCHED)
    done = 0
    for link, cameras, cal, mode, events in itertools.product(
        links, [CAMERAS, lost("a")], cals, lives, tees
    ):
        for shown in events:
            inputs = SetupInputs("running", link, cameras, calibration=cal, live=mode, tee=shown)
            if not mark(inputs)[0].endswith("all steps done"):
                continue
            done += 1
            for arm, event in zip((idle, armed), events, strict=True):
                state = hit_state(HitInputs(1, "running", link, cameras, arm, event, cal, mode))
                assert state.kind not in never and not state.mark, (inputs, state)
    assert done >= 4


@pytest.mark.parametrize(
    ("cal", "mode", "state", "text"),
    [
        (CAL, None, DONE, "Cal ok 0.60 m."),
        (CAL, live("full"), DONE, "Cal ok 0.60 m."),
        (
            replace(CAL, status="warning", reasons=("the level is not sure",)),
            None,
            DONE,
            "Cal warn 0.60 m. The level is not sure.",
        ),
        (
            replace(CAL, session_calibration_id=None, status=None),
            None,
            TO_DO,
            ss.SESSION_CALIBRATION_TEXT,
        ),
        (NO_CAL, None, TO_DO, ss.CAMERA_FIRST_TEXT),
        (replace(CAL, movement="moved"), None, PROBLEM, "UNIT MOVED"),
        (replace(CAL, session_cal_active=True, movement="moved"), None, TO_DO, ss.FIXTURE_TEXT),
        (NO_CAL, live("synthetic"), DONE, ss.SYNTHETIC_TEXT),
        (replace(NO_CAL, session_cal_active=True), live("synthetic"), TO_DO, ss.FIXTURE_TEXT),
        (replace(CAL, status="fail", reasons=("no fixture",)), None, PROBLEM, "No fixture."),
        (
            CAL,
            live("full", "Do it again", "session_calibration_old_camera"),
            TO_DO,
            "Do it again.",
        ),
        (CAL, live("no_session", "not usable"), TO_DO, "Not usable."),
        (None, None, NOT_KNOWN, ss.WAIT_TEXT),
    ],
)
def test_session_calibration(cal: Any, mode: Any, state: StepState, text: str) -> None:
    got = step(StepKey.SESSION_CALIBRATION, replace(ALL_DONE, calibration=cal, live=mode))
    assert got.state is state and text in got.text and got.action == "session_calibration"


@pytest.mark.parametrize(
    ("view", "state", "text", "button"),
    [
        (OutputView(), OPTIONAL, "Not connected. The address is 127.0.0.1:3111.", "Connect"),
        (OutputView(capture_mode=True), OPTIONAL, ss.CAPTURE_TEXT, "Connect"),
        (OutputView(True, ogs.CONNECTING), OPTIONAL, "Connecting", "Disconnect"),
        (
            OutputView(True, ogs.CONNECTED, "192.0.2.7", 4242),
            DONE,
            "Connected to OpenGolfSim at 192.0.2.7:4242.",
            "Disconnect",
        ),
        (OutputView(True, ogs.DISCONNECTED, reason="refused"), PROBLEM, "refused", "Disconnect"),
        (OutputView(True, ogs.NO_SESSION), OPTIONAL, "at the start of the session", "Disconnect"),
    ],
)
def test_opengolfsim(view: OutputView, state: StepState, text: str, button: str) -> None:
    got = step(StepKey.OPENGOLFSIM, replace(ALL_DONE, output=view))
    assert got.state is state and text in got.text and got.button == button


# ---------------------------------------------------------------- the mark of the tab


def mark(inputs: SetupInputs) -> tuple[str, str]:
    got = setup_mark(inputs.session, setup_steps(inputs))
    return got.text, got.colour


def test_the_mark_counts_only_the_necessary_steps() -> None:
    done = ("\N{CHECK MARK} all steps done", style.OK)
    assert mark(ALL_DONE) == done and first_open_step(setup_steps(ALL_DONE)) is None
    # A problem of an optional step does not count.
    assert mark(replace(ALL_DONE, output=OutputView(True, ogs.DISCONNECTED))) == done
    no_session_cal = replace(CAL, session_calibration_id=None, status=None)
    assert mark(replace(ALL_DONE, calibration=no_session_cal)) == ("1 to do", style.MISSED)
    first = replace(ALL_DONE, calibration=NO_CAL, tee=tee(NO_ZONES, enabled=False, on=False))
    assert mark(first) == ("4 to do", style.MISSED)
    opened = first_open_step(setup_steps(first))
    assert opened is not None and opened.key is StepKey.CAMERA_CALIBRATION
    assert mark(replace(ALL_DONE, cameras=lost("a"))) == ("1 problem", style.FAIL)
    assert mark(replace(first, cameras=lost("a"))) == ("1 problem, 4 to do", style.FAIL)


def test_the_mark_never_tells_done_when_a_step_is_not_known() -> None:
    assert mark(replace(ALL_DONE, tee=None)) == ("2 not known", style.NEUTRAL)
    assert mark(SetupInputs()) == ("no session", style.NEUTRAL)
    assert mark(replace(ALL_DONE, session="ending"))[0] == "wait"


def test_no_action_arms_stops_or_triggers() -> None:
    """Each action that a step can have (the main window has a function for each of them)."""
    actions = {
        "start_session",
        "connection",
        "pictures",
        "focus",
        "camera_calibration",
        "session_calibration",
        "tee_zones",
        "tee_on",
        "tee_off",
        "output",
        "reconnect:controller",
        "reconnect:a",
        "reconnect:b",
        "",
    }
    for inputs in (SetupInputs(), ALL_DONE, replace(ALL_DONE, cameras=lost("a"))):
        assert {s.action for s in setup_steps(inputs)} <= actions


def test_the_session_calibration_tells_the_number_of_the_ball_pictures() -> None:
    """Issue #683: the text of the core shows after the result, and only after a good one."""
    text = "Ball pictures (iron, 54 m/s, 17 degrees): A 2, B 1 of 8."
    event = replace(tee(), ball_pictures=(("chip", "The chip."), ("iron", text)))
    inputs = replace(ALL_DONE, tee=event)
    got = step(StepKey.SESSION_CALIBRATION, inputs)
    assert got.state is DONE and got.text == f"Cal ok 0.60 m. {text}"
    # The numbers come before the reasons of a warning: a small window cuts the end.
    warning = replace(CAL, status="warning", reasons=("the level is not sure",))
    got = step(StepKey.SESSION_CALIBRATION, replace(inputs, calibration=warning))
    assert got.state is DONE and got.text == f"Cal warn 0.60 m. {text} The level is not sure."
    moved = replace(inputs, calibration=replace(CAL, movement="moved"))
    assert text not in step(StepKey.SESSION_CALIBRATION, moved).text
    bare = step(StepKey.SESSION_CALIBRATION, replace(ALL_DONE, tee=tee()))
    assert bare.text == "Cal ok 0.60 m." and not bare.details
    # The second button tells the shot type and selects the next one.
    assert got.details == ss.NEXT_SHOT and got.details_text == "Shot: iron"
    chip = step(StepKey.SESSION_CALIBRATION, replace(inputs, shot_type="chip"))
    assert chip.text == "Cal ok 0.60 m. The chip." and chip.details_text == "Shot: chip"


def test_the_shot_types_go_round() -> None:
    names = ["chip", "wedge", "iron", "driver", "chip"]
    assert [ss.next_shot_type(n) for n in names[:4]] == names[1:]
    assert ss.next_shot_type("another") == "iron"
