"""The "complete when" lines of the critical path (flopshot.triage.conditions, issue #420).

The sessions are model objects made by hand: no file of a session is read.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from flopshot.link.clock import format_utc_us, parse_utc
from flopshot.triage import conditions as cond
from flopshot.triage.model import (
    BALL_FOUND,
    CONDITION_IDS,
    FAIL,
    NOT_KNOWN,
    OUTPUT,
    PASS,
    AnalysisFacts,
    CameraFacts,
    Condition,
    RecordTriage,
    SessionTriage,
    StepResult,
    Times,
    ValueFacts,
)

pytestmark = pytest.mark.light

DOCUMENT = Path(__file__).resolve().parents[3] / "docs" / "critical-path.md"
T0 = parse_utc("2026-12-20T19:00:00.000000Z")

# ---------------------------------------------------------------- the factories


def utc(seconds: float) -> str:
    return format_utc_us(T0 + round(seconds * 1_000_000))


def analysis(**changes: Any) -> AnalysisFacts:
    """A live result with all the values."""
    data: dict[str, Any] = {
        "file": "analysis.json",
        "run": 1,
        "origin": "live",
        "analysis_version": "0.10.0",
        "result": "ok",
        "cameras_used": ("a", "b"),
        "shot": {
            k: ValueFacts(v, 0.1, "measured", "stereo")
            for k, v in (
                ("ball_speed_mps", 60.0),
                ("vla_deg", 14.0),
                ("hla_deg", 1.0),
                ("club_speed_mps", 42.0),
            )
        },
        "radar_ball_difference": 0.02,
        "radar_club_difference": -0.03,
        "mic_difference_us": 120.0,
        "duration_ms": 800.0,
        "examined": ("mic_disagrees", "launch_outside_window"),
        "output_known": True,
    }
    return AnalysisFacts(**(data | changes))


def values(**status: str) -> dict[str, ValueFacts]:
    """The shot data of ``analysis()`` with another status for some keys."""
    shot = dict(analysis().shot)
    for key, s in status.items():
        shot[key] = ValueFacts() if s == "none" else replace(shot[key], status=s)
    return shot


def camera(name: str, ball: int | None = 4, club: int | None = 3, rest: bool = True) -> CameraFacts:
    circle = (300.0, 400.0, 40.0) if rest else None
    return CameraFacts(
        name, "ok", frames_ok=1, ball_images=ball, club_images=club, rest_circle=circle
    )


#: The times of a complete set.
TIMES = Times(
    radar_us=1000,
    mic_us=6000,
    mic_impact_us=5000.0,
    detection_lead_us=4000.0,
    flash_us=(6500, 8000),
)


def late(lead_us: float) -> Times:
    """The times of a complete set, with another lead of the detection."""
    return replace(TIMES, detection_lead_us=lead_us)


def ball_found(fields: dict[str, Any]) -> StepResult:
    """The step "ball found" as ``records`` gives it for these facts."""
    a, cams = fields["analysis"], fields["cameras"].values()
    if fields.get("bad_capture"):
        state = FAIL
    elif len(cams) < 2 or any(c.frames_ok == 0 for c in cams):
        state = NOT_KNOWN
    elif a is None:
        state = PASS if fields["real_shot"] else FAIL
    else:
        state = FAIL if any(c.ball_images is not None and c.ball_images < 2 for c in cams) else PASS
    return StepResult(BALL_FOUND, state)


def shot(number: int, **changes: Any) -> RecordTriage:
    """A good shot: a complete set with a good live result."""
    data: dict[str, Any] = {
        "number": number,
        "kind": "shot",
        "folder": f"{number:04d}_shot",
        "created_utc": utc(20 * number),
        "trigger": "radar",
        "verdict": "pass",
        "attempt": True,
        "real_shot": True,
        "controller_record": True,
        "radar_status": "ok",
        "checks": {"detection_before_impact": True},
        "cameras": {"a": camera("a"), "b": camera("b")},
        "times": TIMES,
        "analysis": analysis(),
    }
    data |= changes
    data.setdefault("steps", (ball_found(data),))
    return RecordTriage(**data)


def missed(number: int) -> RecordTriage:
    return RecordTriage(number, "missed", f"{number:04d}_missed", utc(20 * number), attempt=True)


def unreadable(number: int) -> RecordTriage:
    return RecordTriage(number, "shot", f"{number:04d}_shot", readable=False, read_error="bad")


def lost(number: int, **changes: Any) -> RecordTriage:
    """The controller record is lost: the trigger and the times are not known."""
    fields: dict[str, Any] = {"trigger": None, "verdict": "fail", "attempt": False}
    fields |= {"controller_record": False, "times": Times(), "analysis": None}
    return shot(number, **(fields | changes))


def false_trigger(number: int, seconds: float | None, trigger: str = "mic") -> RecordTriage:
    created = None if seconds is None else utc(seconds)
    return shot(
        number,
        trigger=trigger,
        attempt=False,
        false_trigger=True,
        real_shot=False,
        created_utc=created,
        analysis=None,
    )


def shots(count: int, bad: dict[int, RecordTriage] | None = None) -> list[RecordTriage]:
    """The records 1 to ``count``: good shots, with the records of ``bad`` in their place."""
    return [(bad or {}).get(n, shot(n)) for n in range(1, count + 1)]


def session(
    records: Sequence[RecordTriage] = (),
    events: Sequence[dict[str, Any]] = (),
    name: str = "s1",
    **changes: Any,
) -> SessionTriage:
    data = {"start_utc": utc(0), "records": tuple(records), "events": tuple(events)}
    return SessionTriage(name, name, f"id-{name}", **(data | changes))


def one(cid: str, s: SessionTriage) -> Condition:
    return dict(zip(CONDITION_IDS, cond.evaluate(s), strict=True))[cid]


def one_set(cid: str, *sessions: SessionTriage) -> Condition:
    return dict(zip(CONDITION_IDS, cond.evaluate_set(sessions), strict=True))[cid]


def state_event(at: float, /, state: str = "ready", **record: Any) -> dict[str, Any]:
    fields = {"mode": "normal", "seconds": 600} if state == "ready" else {"reason": "stop"}
    return {
        "utc": utc(at),
        "type": "state",
        "record": {"t": "state", "state": state} | fields | record,
    }


def armed(minutes: float, start: float = 0.0, **record: Any) -> list[dict[str, Any]]:
    """The events of an armed time with an extension each 5 minutes, then ``idle``."""
    end = start + minutes * 60
    out = []
    t = start
    while t < end:
        out.append(state_event(t, **record))
        t += 300
    return [*out, state_event(end, "idle")]


# ---------------------------------------------------------------- the document


def document_bullets() -> dict[int, list[str]]:
    """The "complete when" bullets of the stages 3, 4 and 5."""
    text = DOCUMENT.read_text(encoding="utf-8")
    out: dict[int, list[str]] = {}
    for stage in (3, 4, 5):
        section = re.search(rf"^## \d+\. Stage {stage}:.*?(?=^## )", text, re.M | re.S)
        assert section, f"no section of stage {stage}"
        part = re.search(r"^### Complete when\n(.*?)(?=^#|\Z)", section[0], re.M | re.S)
        assert part, f"no 'Complete when' in stage {stage}"
        lines = [ln for ln in part[1].splitlines() if ln.strip()]
        assert all(ln.startswith("- ") for ln in lines), "a line that is not a bullet"
        out[stage] = [ln[2:] for ln in lines]
    return out


def test_lines_are_the_document() -> None:
    copies: dict[int, list[str]] = {3: [], 4: [], 5: []}
    for cid in CONDITION_IDS:
        copies[int(cid[0])].append(cond.LINES[cid])
    assert copies == document_bullets()
    assert tuple(cond.LINES) == CONDITION_IDS


@pytest.mark.parametrize("s", [session(), session(shots(3)), session(shots(3), synthetic=True)])
def test_one_condition_for_each_id(s: SessionTriage) -> None:
    for result in (cond.evaluate(s), cond.evaluate_set([s]), cond.evaluate_set([s, s])):
        assert tuple(c.id for c in result) == CONDITION_IDS
        for c in result:
            assert c.stage == int(c.id[0])
            assert c.line == cond.LINES[c.id]
            assert c.state in (PASS, FAIL, NOT_KNOWN)
            assert c.text


def test_an_empty_session_and_an_empty_set() -> None:
    states = {c.id: c.state for c in cond.evaluate(session())}
    assert states.pop("3.8") == FAIL  # the count is known: 0 of 200
    assert set(states.values()) == {NOT_KNOWN}
    assert {c.state for c in cond.evaluate_set([])} == {NOT_KNOWN}


# ---------------------------------------------------------------- 3.1


def test_31_100_in_a_row() -> None:
    c = one("3.1", session(shots(100)))
    assert (c.state, c.value, c.records) == (PASS, "100 of 100", ())


def test_31_99_are_not_sufficient_and_not_a_fail() -> None:
    c = one("3.1", session(shots(99)))
    assert (c.state, c.value) == (NOT_KNOWN, "99 of 100")
    assert "the data has 99" in c.text


@pytest.mark.parametrize(
    "bad",
    [
        missed(40),
        shot(40, real_shot=False, analysis=None),
        shot(40, bad_capture=True),
    ],
)
def test_31_a_broken_row(bad: RecordTriage) -> None:
    c = one("3.1", session(shots(100, {40: bad})))
    assert (c.state, c.value, c.records) == (FAIL, "60 of 100", (40,))
    # Fewer than 100 attempts: the row is broken too.
    assert one("3.1", session(shots(50, {40: bad}))).state == FAIL


def test_31_a_good_row_anywhere_in_the_session() -> None:
    assert one("3.1", session(shots(130, {110: missed(110)}))).state == PASS
    assert one("3.1", session(shots(130, {30: missed(30)}))).state == PASS
    assert one("3.1", session(shots(130, {31: missed(31)}))).state == FAIL


def test_31_the_microphone_can_start_the_shot() -> None:
    assert one("3.1", session(shots(100, {5: shot(5, trigger="mic")}))).state == PASS


def test_31_a_record_that_is_not_an_attempt_does_not_end_the_row() -> None:
    manual = shot(7, trigger="manual", attempt=False, real_shot=False)
    records = shots(102, {7: manual, 9: false_trigger(9, 180)})
    assert one("3.1", session(records)).state == PASS


def test_31_an_unreadable_record_is_not_known() -> None:
    c = one("3.1", session(shots(100, {50: unreadable(50)})))
    assert c.state == NOT_KNOWN
    assert "1 record not known" in c.text
    assert one("3.1", session(shots(100, {50: unreadable(50), 60: missed(60)}))).state == FAIL


def test_31_uses_the_evidence_of_the_step_ball_found() -> None:
    """The capture check is only for a record without an analysis result."""
    # The simple check fails, but the analysis measured the shot from the two cameras.
    slow = {n: shot(n, real_shot=False) for n in range(1, 101)}
    assert one("3.1", session(shots(100, slow))).state == PASS
    # The check passes, but the analysis found no ball image.
    none = {"a": camera("a", 0, 0, False), "b": camera("b", 0, 0, False)}
    c = one("3.1", session([shot(n, cameras=none) for n in range(1, 101)]))
    assert (c.state, c.value) == (FAIL, "0 of 100")
    # An analysis that stopped examined no image: the check counts.
    stopped = analysis(result="failed", examined=(), shot={})
    records = {5: shot(5, analysis=stopped), 6: shot(6, analysis=stopped, real_shot=False)}
    assert one("3.1", session(shots(100, records))).records == (6,)
    # A camera without a frame is bad, also if the step is then not known.
    no_frame = {"a": camera("a"), "b": CameraFacts("b", "missing")}
    c = one("3.1", session(shots(100, {7: shot(7, cameras=no_frame, real_shot=False)})))
    assert (c.state, c.records) == (FAIL, (7,))


def test_31_a_record_without_checks_is_not_known() -> None:
    for a in (None, analysis()):
        bare = shot(50, checks={}, real_shot=False, verdict=None, analysis=a)
        c = one("3.1", session(shots(100, {50: bare})))
        assert (c.state, c.value, c.records) == (NOT_KNOWN, "50 of 100", ())
        assert "1 record not known: no capture checks" in c.text


@pytest.mark.parametrize(("cid", "row"), [("3.1", 60), ("3.2", 90), ("4.1", 90)])
def test_a_lost_controller_record_is_possibly_an_attempt(cid: str, row: int) -> None:
    """100 good shots with 10 lost records between them: not a pass, and not a fail."""
    c = one(cid, session(shots(110, {n: lost(n) for n in range(41, 51)})))
    assert (c.state, c.value) == (NOT_KNOWN, f"{row} of 100")
    assert "10 records not known: its trigger is not known (a lost controller record)" in c.text
    # A pass beside them stays.
    assert one(cid, session(shots(101, {1: lost(1)}))).state == PASS
    # A false-trigger report tells that it was no shot.
    c = one(cid, session(shots(101, {50: lost(50, false_trigger=True)})))
    assert c.state == PASS and "not known" not in c.text


# ---------------------------------------------------------------- 3.2


def incomplete(numbers: Sequence[int]) -> dict[int, RecordTriage]:
    """Alternately the second trigger and a failed verdict: 3.1 stays good."""
    return {
        n: shot(n, trigger="mic") if k % 2 else shot(n, verdict="fail")
        for k, n in enumerate(numbers)
    }


def test_32_95_and_94() -> None:
    c = one("3.2", session(shots(100, incomplete(range(1, 6)))))
    assert (c.state, c.value, c.records) == (PASS, "95 of 100", ())
    c = one("3.2", session(shots(100, incomplete(range(1, 7)))))
    assert (c.state, c.value, c.records) == (FAIL, "94 of 100", (1, 2, 3, 4, 5, 6))


def test_32_fewer_than_100() -> None:
    c = one("3.2", session(shots(20, incomplete(range(1, 6)))))
    assert (c.state, c.value) == (NOT_KNOWN, "15 of 20")
    assert one("3.2", session(shots(20, incomplete(range(1, 7))))).state == FAIL


def test_32_uses_the_100_shots_of_31() -> None:
    # 1 to 100: a row of 3.1 with 90 complete sets. 101: missed. 102 to 200: all complete.
    records = shots(200, incomplete(range(1, 11)) | {101: missed(101)})
    s = session(records)
    assert one("3.1", s).state == PASS
    c = one("3.2", s)
    assert (c.state, c.value) == (FAIL, "90 of 100")
    # Without a row of 3.1, the best window counts, and the text tells it.
    c = one("3.2", session(shots(100, {50: missed(50)})))
    assert (c.state, c.value) == (PASS, "99 of 100")
    assert "do not satisfy line 3.1" in c.text


@pytest.mark.parametrize("missing", ["radar_us", "mic_us", "flash_us"])
def test_32_a_complete_set_needs_the_times(missing: str) -> None:
    times = replace(TIMES, **{missing: () if missing == "flash_us" else None})
    c = one("3.2", session([shot(n, times=times) for n in range(1, 101)]))
    assert (c.state, c.value) == (FAIL, "0 of 100")
    assert "The count of the app gives 100 complete sets of these 100" in c.text
    assert "does not examine the times" in c.text
    five = {n: shot(n, times=times) for n in range(1, 6)}
    assert one("3.2", session(shots(100, five))).state == PASS
    assert one("3.2", session(shots(100, five | {6: shot(6, times=times)}))).state == FAIL


# ---------------------------------------------------------------- 3.3


def test_33_pass_fail_and_not_known() -> None:
    assert one("3.3", session(shots(5))).state == PASS
    failed = {"detection_before_impact": False}
    c = one("3.3", session(shots(5, {2: shot(2, times=late(0.0), checks=failed)})))
    assert (c.state, c.records) == (FAIL, (2,))
    # Without a microphone time, the record is not a complete set. The text tells it.
    no_mic = shot(2, times=replace(TIMES, mic_us=None, detection_lead_us=None), checks=failed)
    c = one("3.3", session(shots(5, {2: no_mic})))
    assert (c.state, c.records) == (PASS, ())
    assert c.value.startswith("4 of 4")
    assert "1 record with the verdict pass did not count: a time is missing." in c.text
    c = one("3.3", session([no_mic]))
    assert (c.state, "a time is missing" in c.text) == (NOT_KNOWN, True)


def test_33_examines_complete_sets_only() -> None:
    records = shots(3, {1: shot(1, verdict="fail", times=late(-10.0))})
    assert one("3.3", session(records)).state == PASS
    assert one("3.3", session([shot(1, trigger="mic")])).state == NOT_KNOWN


# ---------------------------------------------------------------- 3.4, 3.5, 3.6


def cameras(a: CameraFacts, b: CameraFacts) -> dict[str, CameraFacts]:
    return {"a": a, "b": b}


def test_34() -> None:
    assert (
        one("3.4", session([shot(1, cameras=cameras(camera("a", 4, 2), camera("b")))])).state
        == PASS
    )
    bad = shot(2, cameras=cameras(camera("a"), camera("b", 4, 1)))
    c = one("3.4", session([shot(1), bad]))
    assert (c.state, c.records) == (FAIL, (2,))
    assert "before the impact" in c.text
    assert one("3.4", session([shot(1), shot(2, analysis=None)])).state == NOT_KNOWN


@pytest.mark.parametrize(
    ("ball", "rest", "state"),
    [
        (3, True, PASS),
        (2, True, FAIL),  # the ball at rest and one image after the impact
        (3, False, PASS),
        (2, False, NOT_KNOWN),  # one of them is possibly the ball at rest
        (1, False, FAIL),
        (None, False, NOT_KNOWN),
    ],
)
def test_35(ball: int | None, rest: bool, state: str) -> None:
    cams = cameras(camera("a", ball, rest=rest), camera("b", 5, rest=rest))
    assert one("3.5", session([shot(1, cameras=cams)])).state == state


def test_35_one_camera_does_not_show_the_ball_at_rest() -> None:
    # The analysis found the ball at rest in camera B: the 2 images of camera A are after it.
    cams = cameras(camera("a", 2, rest=False), camera("b", 5))
    assert one("3.5", session([shot(1, cameras=cams)])).state == PASS


def test_34_35_an_analysis_that_stopped_gives_no_counts() -> None:
    stopped = analysis(result="failed", error="ValueError", examined=(), shot={})
    cams = cameras(camera("a", 0, 0, rest=False), camera("b", 0, 0, rest=False))
    r = shot(1, analysis=stopped, cameras=cams)
    assert one("3.4", session([r])).state == NOT_KNOWN
    assert one("3.5", session([r])).state == NOT_KNOWN
    # A failed result that examined its flags has true counts.
    r = replace(r, analysis=analysis(result="failed", shot={}))
    assert one("3.4", session([r])).state == FAIL
    assert one("3.5", session([r])).state == FAIL


def test_36_is_never_known() -> None:
    assert one("3.6", session(shots(100))).state == NOT_KNOWN


# ---------------------------------------------------------------- 3.7


CLEAN = "min without a false trigger"


def test_37_29_and_30_minutes() -> None:
    c = one("3.7", session(events=armed(30)))
    assert (c.state, c.value) == (PASS, f"30.0 {CLEAN}, 0 false triggers")
    c = one("3.7", session(events=armed(29)))
    assert (c.state, c.value) == (NOT_KNOWN, f"29.0 {CLEAN}, 0 false triggers")
    c = one("3.7", session(events=armed(29.999)))
    assert (c.state, c.value) == (NOT_KNOWN, f"29.9 {CLEAN}, 0 false triggers")


def test_37_two_armed_times_are_added() -> None:
    assert one("3.7", session(events=[*armed(15), *armed(15, 2000)])).state == PASS


def test_37_a_clean_time_anywhere_in_the_session() -> None:
    # 2 hours, one false trigger at the start: the time after it is clean.
    c = one("3.7", session([false_trigger(1, 10)], armed(120)))
    assert (c.state, c.value, c.records) == (PASS, f"119.8 {CLEAN}, 1 false trigger", ())
    assert "ready for a trigger for 120.0 minutes" in c.text and "119.8 minutes." in c.text
    # 50 minutes with a false trigger in the middle: no clean 30 minutes.
    c = one("3.7", session([false_trigger(1, 25 * 60)], armed(50)))
    assert (c.state, c.value, c.records) == (FAIL, f"25.0 {CLEAN}, 1 false trigger", (1,))
    # Less than 30 minutes in total: not known.
    assert one("3.7", session([false_trigger(1, 60)], armed(5))).state == NOT_KNOWN


def test_37_the_clean_time_is_added_between_the_false_triggers() -> None:
    # Two armed times of 20 minutes with a false trigger in the first one, at 5 minutes.
    events = [*armed(20), *armed(20, 3000)]
    assert one("3.7", session([false_trigger(1, 300)], events)).state == PASS
    c = one("3.7", session([false_trigger(1, 300), false_trigger(2, 3600)], events))
    assert (c.state, c.records) == (FAIL, (1, 2))
    # The trigger was some seconds before the record was complete: this time does not count.
    records = [false_trigger(1, 30 * 60 + cond.RECORD_DELAY_S - 1)]
    assert one("3.7", session(records, armed(31))).state == FAIL
    records = [false_trigger(1, 30 * 60 + cond.RECORD_DELAY_S)]
    assert one("3.7", session(records, armed(31))).state == PASS


def test_37_a_false_trigger_outside_the_armed_time() -> None:
    c = one("3.7", session([false_trigger(1, 40 * 60 + 60)], armed(40)))
    assert c.state == PASS
    assert "1 false trigger outside this time" in c.text


def test_37_the_record_is_complete_after_the_trigger() -> None:
    # The shot closes the ball gate; the record is complete 2 s later.
    events = [state_event(0, gate="open"), state_event(100, gate="closed")]
    assert ", 1 false trigger" in one("3.7", session([false_trigger(1, 102)], events)).value
    assert ", 0 false triggers" in one("3.7", session([false_trigger(1, 110)], events)).value


def test_37_a_manual_trigger_is_not_a_false_trigger() -> None:
    assert one("3.7", session([false_trigger(1, 60, "manual")], armed(40))).state == PASS


def test_37_a_false_trigger_without_a_time_is_not_known() -> None:
    assert one("3.7", session([false_trigger(1, None)], armed(40))).state == NOT_KNOWN
    assert one("3.7", session([unreadable(1)], armed(40))).state == NOT_KNOWN


@pytest.mark.parametrize("record", [{"gate": "closed"}, {"mode": "bench"}])
def test_37_no_trigger_can_start_a_shot(record: dict[str, Any]) -> None:
    c = one("3.7", session(events=armed(40, **record)))
    assert (c.state, c.value) == (NOT_KNOWN, f"0.0 {CLEAN}, 0 false triggers")


def test_37_the_ready_time_ends_without_an_idle_event() -> None:
    # The arm time ends after `seconds`, also if the idle record was lost.
    late = {"utc": utc(7200), "type": "session_end"}
    assert one("3.7", session(events=[state_event(0), late])).value.startswith("10.0 min")
    for end in (
        {"utc": utc(120), "type": "fault", "record": {}},
        {"utc": utc(120), "type": "controller", "event": "disconnect"},
    ):
        c = one("3.7", session(events=[state_event(0), end, late]))
        assert c.value.startswith("2.0 min")
    # The file stops (the app stopped): up to the last event.
    record = {"utc": utc(60), "type": "record", "record": 1}
    assert one("3.7", session(events=[state_event(0), record])).value.startswith("1.0 min")


def test_37_a_restart_of_the_app_ends_the_time_at_the_last_event() -> None:
    """The app stopped at a time that nobody knows, and started again 2 hours later."""
    start = {"utc": utc(7200), "type": "session_start", "resume": True}
    for ready in (state_event(0), state_event(0, seconds=None)):
        assert one("3.7", session(events=[ready, start])).value.startswith("0.0 min")
        record = {"utc": utc(120), "type": "record", "record": 1}
        assert one("3.7", session(events=[ready, record, start])).value.startswith("2.0 min")


#: A whole number that a float cannot have.
HUGE = pytest.param(10**400, id="huge")


@pytest.mark.parametrize("seconds", [float("inf"), float("nan"), 1e308, HUGE, "600", True], ids=str)
def test_37_a_number_that_is_not_possible(seconds: Any) -> None:
    """The length of the arm time is then not known: up to the next event."""
    end = {"utc": utc(1200), "type": "session_end"}
    c = one("3.7", session(events=[state_event(0, seconds=seconds), end]))
    assert (c.state, c.value) == (NOT_KNOWN, f"20.0 {CLEAN}, 0 false triggers")


def test_37_without_state_events() -> None:
    c = one("3.7", session([false_trigger(1, 60)], [{"utc": utc(0), "type": "session_start"}]))
    assert c.state == NOT_KNOWN
    assert "no state events" in c.text


def test_37_damaged_events() -> None:
    events = [
        {"type": "state"},
        {"utc": "x", "type": "state", "record": {"state": "ready"}},
        {"utc": utc(0), "type": "state", "record": None},
    ]
    assert one("3.7", session(events=events)).state == NOT_KNOWN


# ---------------------------------------------------------------- 3.8


def test_38_199_and_200() -> None:
    assert one("3.8", session(shots(200))).state == PASS
    c = one("3.8", session(shots(199)))
    assert (c.state, c.value) == (FAIL, "199 of 200")


def test_38_what_does_not_count() -> None:
    others = {
        1: missed(1),
        2: false_trigger(2, 40),
        3: shot(3, trigger="manual", attempt=False),
        4: shot(4, bad_capture=True),
    }
    assert one("3.8", session(shots(203, others))).value == "199 of 200"
    assert one("3.8", session(shots(200, {1: unreadable(1)}))).state == NOT_KNOWN
    assert one("3.8", session(shots(200, {1: lost(1)}))).state == NOT_KNOWN
    assert one("3.8", session(shots(200, {1: lost(1, cameras={})}))).state == FAIL


def test_38_a_shot_without_the_frames_of_the_two_cameras_does_not_count() -> None:
    bare = {"verdict": "fail", "real_shot": False, "analysis": None}
    c = one("3.8", session([shot(n, cameras={}, **bare) for n in range(1, 201)]))
    assert (c.state, c.value) == (FAIL, "0 of 200")
    assert "200 recorded shots without the frames of the two cameras" in c.text
    for b in (CameraFacts("b", "missing"), CameraFacts("b", "ok", frames_expected=2, frames_ok=1)):
        records = shots(200, {9: shot(9, cameras={"a": camera("a"), "b": b}, **bare)})
        assert one("3.8", session(records)).value == "199 of 200"


# ---------------------------------------------------------------- 4.1

NO_CLUB = analysis(shot=values(club_speed_mps="none"))


def without_data(count: int, a: AnalysisFacts | None = NO_CLUB) -> dict[int, RecordTriage]:
    return {n: shot(n, analysis=a) for n in range(1, count + 1)}


def test_41_95_and_94() -> None:
    c = one("4.1", session(shots(100, without_data(5))))
    assert (c.state, c.value) == (PASS, "95 of 100")
    c = one("4.1", session(shots(100, without_data(6))))
    assert (c.state, c.value, c.records) == (FAIL, "94 of 100", (1, 2, 3, 4, 5, 6))


def test_41_fewer_than_100() -> None:
    assert one("4.1", session(shots(99))).state == NOT_KNOWN
    assert one("4.1", session(shots(30, without_data(6)))).state == FAIL


def test_41_records_without_a_result_are_not_judged() -> None:
    assert one("4.1", session(shots(100, without_data(5, None)))).state == PASS
    c = one("4.1", session(shots(100, without_data(6, None))))
    assert (c.state, c.records) == (NOT_KNOWN, ())
    assert "6 records not known: no analysis result" in c.text


@pytest.mark.parametrize(
    ("status", "state"),
    [
        ({"ball_speed_mps": "estimated"}, FAIL),
        ({"vla_deg": "estimated"}, FAIL),
        ({"hla_deg": "none"}, FAIL),
        ({"club_speed_mps": "none"}, FAIL),
        ({"club_speed_mps": "estimated"}, PASS),
        ({"spin_rate_rpm": "none"}, PASS),
    ],
)
def test_41_the_status_of_the_values(status: dict[str, str], state: str) -> None:
    a = analysis(shot=values(**status))
    assert one("4.1", session(shots(100, without_data(6, a)))).state == state


def test_41_missed_and_bad_captures_are_not_recorded_shots() -> None:
    others = {n: missed(n) for n in range(1, 10)} | {10: shot(10, bad_capture=True, analysis=None)}
    assert one("4.1", session(shots(110, others))).state == PASS


# ---------------------------------------------------------------- 4.2


@pytest.mark.parametrize(
    ("changes", "state"),
    [
        ({}, PASS),
        # The flags change the ball speed to "estimated": the shot must still count here.
        ({"flags": ("mic_disagrees",), "shot": values(ball_speed_mps="estimated")}, FAIL),
        ({"flags": ("launch_outside_window",)}, FAIL),
        ({"flags": ("saturated",)}, PASS),
        ({"mic_difference_us": None}, NOT_KNOWN),
        ({"examined": ()}, NOT_KNOWN),
        ({"shot": values(ball_speed_mps="none")}, PASS),  # not one of "these shots"
    ],
)
def test_42(changes: dict[str, Any], state: str) -> None:
    c = one("4.2", session([shot(1), shot(2, analysis=analysis(**changes))]))
    assert c.state == state
    assert c.records == ((2,) if state == FAIL else ())


def test_42_the_detection() -> None:
    after = shot(2, times=late(-5.0), checks={})
    assert one("4.2", session([shot(1), after])).state == FAIL
    mic = shot(2, trigger="mic", times=Times(mic_us=5), checks={})
    assert one("4.2", session([shot(1), mic])).state == NOT_KNOWN


def test_42_without_results() -> None:
    assert one("4.2", session([shot(1, analysis=None)])).state == NOT_KNOWN


# ---------------------------------------------------------------- 4.3 to 4.6


@pytest.mark.parametrize(
    ("cid", "key"), [("4.3", "radar_club_difference"), ("4.4", "radar_ball_difference")]
)
def test_43_44(cid: str, key: str) -> None:
    def state(*differences: float | None) -> Condition:
        records = [shot(n, analysis=analysis(**{key: d})) for n, d in enumerate(differences, 1)]
        return one(cid, session(records))

    c = state(0.02, -0.10, 0.10)
    assert (c.state, c.value) == (PASS, "3 of 3 (largest difference 10.00 %)")
    c = state(0.02, -0.1001)
    assert (c.state, c.records) == (FAIL, (2,))
    assert "10.01 %" in c.value
    c = state(0.02, None)
    assert c.state == PASS
    assert "1 recorded shot without the two values" in c.text
    assert state(None, float("nan")).state == NOT_KNOWN


def test_45_is_never_known() -> None:
    c = one("4.5", session(shots(100)))
    assert c.state == NOT_KNOWN
    assert "scale check" in c.text


def test_46() -> None:
    def state(**changes: Any) -> Condition:
        return one("4.6", session([shot(1), shot(2, analysis=analysis(**changes))]))

    c = state(duration_ms=1999.0)
    assert (c.state, c.value) == (PASS, "2 of 2 (longest 1999 ms)")
    assert "time of the analysis only" in c.text
    c = state(duration_ms=2000.0)
    assert (c.state, c.records) == (FAIL, (2,))
    # A replay is not a live shot, and a failed result gives no shot data.
    assert state(duration_ms=9000.0, origin="replay").value.startswith("1 of 1")
    assert state(duration_ms=9000.0, result="failed").value.startswith("1 of 1")
    replay = shot(1, analysis=analysis(origin="replay"))
    assert one("4.6", session([replay])).state == NOT_KNOWN


# ---------------------------------------------------------------- 5.1, 5.2


def test_51_is_never_a_pass() -> None:
    refused = shot(2, analysis=analysis(output_error="no spin: select a club"))
    replay = shot(3, analysis=analysis(origin="replay"))
    not_applied = shot(4, analysis=analysis(output_known=False))
    c = one("5.1", session([shot(1), refused, replay, not_applied, shot(5, analysis=None)]))
    assert (c.state, c.value) == (NOT_KNOWN, "1 of 5 accepted by the output")
    assert "No file tells" in c.text


def test_52_is_never_a_pass() -> None:
    c = one("5.2", session(shots(60)))
    assert (c.state, c.value) == (NOT_KNOWN, "50 of 50 accepted by the output")


@pytest.mark.parametrize("bad", [missed(30), shot(30, analysis=analysis(result="failed"))])
def test_52_a_shot_that_did_not_show(bad: RecordTriage) -> None:
    c = one("5.2", session(shots(60, {30: bad})))
    assert (c.state, c.records) == (FAIL, (30,))
    assert c.value.startswith("30 of 50")
    assert one("5.2", session(shots(10, {5: replace(bad, number=5)}))).state == FAIL
    # 50 attempts after it.
    assert one("5.2", session(shots(80, {30: bad}))).state == NOT_KNOWN
    assert one("5.2", session(shots(79, {30: bad}))).state == FAIL


def test_52_a_refused_result_is_not_a_fail() -> None:
    refused = shot(30, analysis=analysis(output_error="no spin: select a club"))
    c = one("5.2", session(shots(60, {30: refused})))
    assert (c.state, c.value) == (NOT_KNOWN, "30 of 50 accepted by the output")
    assert "refuses 1 live result" in c.text


def test_51_and_52_a_record_that_the_output_refuses() -> None:
    """The output accepts the values, but not the record: only the step "output" tells it."""
    refused = shot(30, steps=(StepResult(OUTPUT, FAIL, "The output does not send the record."),))
    assert refused.analysis is not None and refused.analysis.output_error is None
    s = session(shots(60, {30: refused}))
    assert one("5.1", s).value == "59 of 60 accepted by the output"
    c = one("5.2", s)
    assert (c.state, c.value) == (NOT_KNOWN, "30 of 50 accepted by the output")
    assert "refuses 1 live result" in c.text


# ---------------------------------------------------------------- the records, synthetic


def test_the_limit_of_the_records() -> None:
    n = cond.RECORDS_LIMIT + 5
    s = session([shot(k, times=late(-1.0)) for k in range(1, n + 1)])
    c = one("3.3", s)
    assert c.records == tuple(range(1, cond.RECORDS_LIMIT + 1))
    assert f"the first {cond.RECORDS_LIMIT} of {n} records" in c.text


def test_a_synthetic_session_says_so() -> None:
    real = cond.evaluate(session(shots(100)))
    synthetic = cond.evaluate(session(shots(100), synthetic=True))
    for r, s in zip(real, synthetic, strict=True):
        assert s.state == r.state
        assert s.text == f"{cond.SYNTHETIC_TEXT} {r.text}"
        assert s.value == (f"{r.value} (synthetic)" if r.value else "")


# ---------------------------------------------------------------- a set


def test_set_counts_all_the_sessions() -> None:
    a, b = session(shots(120), name="a"), session(shots(80), name="b", start_utc=utc(9000))
    assert one("3.8", a).state == FAIL
    assert one_set("3.8", a, b).state == PASS
    # 60 and 60 recorded shots: together more than 100.
    a, b = session(shots(60), name="a"), session(shots(60), name="b", start_utc=utc(9000))
    assert one("4.1", a).state == NOT_KNOWN
    c = one_set("4.1", b, a)
    assert (c.state, c.value) == (PASS, "100 of 100")
    assert "from a record 21 to b record 60" in c.text


def test_set_uses_the_best_session_for_a_row() -> None:
    a, b = session(shots(60), name="a"), session(shots(70), name="b")
    c = one_set("3.1", a, b)
    assert (c.state, c.value) == (NOT_KNOWN, "70 of 100")
    assert "best session of 2: b" in c.text
    broken = session(shots(50, {9: missed(9)}), name="c")
    assert one_set("3.1", broken, session(shots(100), name="d")).state == PASS


def test_set_uses_the_best_session_for_the_quiet_time() -> None:
    a, b = session(events=armed(20), name="a"), session(events=armed(20), name="b")
    assert one_set("3.7", a, b).state == NOT_KNOWN
    bad = session([false_trigger(1, 25 * 60)], armed(50), name="c")
    assert one_set("3.7", bad, bad).state == FAIL
    assert one_set("3.7", bad, session(events=armed(31), name="d")).state == PASS


def test_set_is_a_fail_only_if_no_session_can_satisfy_the_line() -> None:
    """Session A fails with a row of 99. Session B has a smaller row, but it is not known."""
    a = session(shots(199, {100: missed(100)}), name="a")
    b = session(shots(121, {61: unreadable(61)}), name="b")
    assert (one("3.1", a).state, one("3.1", b).state) == (FAIL, NOT_KNOWN)
    for sessions in ((a, b), (b, a)):
        c = one_set("3.1", *sessions)
        assert (c.state, c.value) == (NOT_KNOWN, "60 of 100")
        assert "best session of 2: b" in c.text
    assert one_set("3.1", a, a).state == FAIL
    # 4.1 uses the records of all the sessions, but it is a row of 100 too.
    a, b = session(shots(20, without_data(6)), name="a"), session(shots(20), name="b")
    assert (one("4.1", a).state, one("4.1", b).state) == (FAIL, NOT_KNOWN)
    c = one_set("4.1", a, b)
    assert (c.state, c.value) == (NOT_KNOWN, "34 of 40")
    assert "A session alone can still satisfy the line: b." in c.text
    assert one_set("4.1", a, a).state == FAIL
    quiet = session(events=armed(20), name="d")
    bad = session([false_trigger(1, 25 * 60)], armed(50), name="c")
    assert one_set("3.7", bad, quiet).state == NOT_KNOWN


def test_set_names_the_session_of_a_bad_record() -> None:
    times = late(-1.0)
    a = session(shots(3), name="a")
    b = session(shots(3, {2: shot(2, times=times), 3: shot(3, times=times)}), name="b")
    c = one_set("3.3", a, b)
    assert (c.state, c.records) == (FAIL, ())
    assert "Records: b: 2, 3." in c.text


def test_set_does_not_mix_synthetic_and_real_shots() -> None:
    real = session(shots(50), name="a")
    synthetic = session(shots(200), name="b", synthetic=True)
    c = one_set("3.8", real, synthetic)
    assert (c.state, c.value) == (FAIL, "50 of 200")
    assert "1 synthetic session of the set did not count" in c.text
    c = one_set("3.8", synthetic, synthetic)
    assert (c.state, c.value) == (PASS, "400 of 200 (synthetic)")
    assert c.text.startswith(cond.SYNTHETIC_TEXT)
