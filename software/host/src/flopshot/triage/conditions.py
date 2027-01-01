"""The "complete when" lines of the critical path, stages 3, 4 and 5 (issue #420).

``evaluate`` examines one session and ``evaluate_set`` a set of sessions. The module reads only
the model (``flopshot.triage.model``): it opens no file. ``software/docs/triage-report.md``
(section 6) has the same rules for the user: change the two together.

General rules
-------------

- Three states. A record is good, bad or not known for a line. ``FAIL`` needs a bad record that
  the data shows. If the data to judge a line does not exist, the state is ``NOT_KNOWN``, and the
  text tells which data is missing.
- An attempt: ``RecordTriage.attempt`` (the rule of ``flopshot.core.counts``). A shot record that
  cannot be read, or whose trigger is not known (a lost controller record), is possibly an
  attempt: it is a record that is not known. Thus it is in the row and prevents a certain pass
  across it. A record with the false-trigger report is no attempt, also without its trigger.
- A complete set: an attempt with the trigger "radar", the verdict "pass" and the known times of
  the club detection, the impact (microphone) and the flashes, as line 3.2 of the document
  tells. The first-trigger count of ``flopshot.core.counts`` does not examine the times.
- A recorded shot: a shot record that is an attempt, without the bad-capture report (the user
  said that such a record is not usable, shot record format section 5.2).
- "N of 100" (3.1, 3.2, 4.1): any 100 consecutive attempts (or recorded shots) of the data can
  satisfy the line, not only the newest: the report is about a session that is complete, and the
  shots after the good row do not remove it. The app counts back from the newest, because it
  shows a session that continues. ``PASS``: one window of 100 has the target. ``FAIL``: no window
  can have the target, also if each record that is not known were good. With fewer than 100, the
  records that do not exist are not known: ``FAIL`` only if there are already more bad records
  than the target permits (1 for "100 of 100", 6 for "95 of 100"), else ``NOT_KNOWN``.
- "Each ..." (3.3, 3.4, 3.5, 4.2, 4.3, 4.4, 4.6): one bad record is a ``FAIL``. ``PASS``: all
  the records are good. Else ``NOT_KNOWN``. 4.3, 4.4 and 4.6 examine only the records that have
  the value.
- ``Condition.records``: the bad records of a ``FAIL``, at most ``RECORDS_LIMIT``. Empty for a set
  (the text names the sessions and the records).
- A synthetic session: the lines are about real shots. The rules are the same (this examines the
  software), but the value ends with "(synthetic)" and the text starts with ``SYNTHETIC_TEXT``.
- A set: if it has a real session, the synthetic sessions do not count. 3.1, 3.2, 3.7, 5.1 and 5.2
  use the best session: a ``PASS``, else a ``NOT_KNOWN`` (that session can still satisfy the
  line), else a ``FAIL``, and of these the largest count. Thus the set is a ``FAIL`` only if each
  session is a ``FAIL``. The other lines use the records of all the sessions, in the sequence of
  the start times. 4.1 is also a row of 100: if all the records together are a ``FAIL``, but a
  session alone is not, the state is ``NOT_KNOWN``.

The lines
---------

- 3.1: the evidence of the step "ball found" (``records``), so that the two agree. With an
  analysis result: good if the step passes, bad if it fails or if a camera gave no frame, else
  not known. Without one (or with an analysis that stopped): good if ``real_shot`` (the capture
  checks). Bad: a missed-shot record and a bad-capture report. A record without checks is not
  known.
- 3.2: good: a complete set. "These 100 shots" are the 100 of line 3.1: if a window satisfies 3.1,
  only such windows count. The text also gives the count by the rule of the app (trigger and
  verdict): the verdict does not examine the impact time (``core.checks.CHECKS``:
  ``impact_time`` is not required), but the line asks for it.
- 3.3: ``times.detection_lead_us`` more than 0, or the check ``detection_before_impact`` passes.
  A check that fails without a value has no impact time (``check_detection_before_impact``): not
  known, not bad.
- 3.4: ``club_images`` 2 or more in each camera. The count is of all the club images of the
  detector (shot record format section 12.6), not only of the images before the impact.
- 3.5: ``ball_images`` after the impact 2 or more in each camera. The ball at rest counts as one
  image (section 12.6): with a ``rest_circle`` it is subtracted. If no camera has a circle, the
  analysis did not find the ball at rest, and one of the images is possibly before the impact:
  then 2 images are not known and 3 are good.
- 3.4 and 3.5: a failed result that examined no flag is the object of an analysis that stopped
  (``analysis.result.failed_json``). Its counts of 0 are not a measurement: not known.
- 3.6: always ``NOT_KNOWN``: no file has the blur. ``analysis.errors.motion_during_flash_px``
  is a prediction.
- 3.7: the examined time is the time in which a trigger could start a shot, from the ``state``
  events (controller link sections 4.2, 7.8 and 8.5): ``ready`` in a normal arm with the ball
  gate not closed (a closed gate starts no shot, rule R12). It ends at the next ``state`` or
  ``fault`` event, at a change of the link, at the start or the end of the session, and at the
  latest after ``seconds``. All the times of a session are added: one arm is 600 s at most
  without a key of the user. A false trigger is a record with the false-trigger report, not from
  a manual trigger. ``created_utc`` is the time when the record was complete, thus a record
  belongs to the time up to ``RECORD_DELAY_S`` before it. A false trigger outside the examined
  time does not count; the text tells it. ``PASS``: a ready time of 30 minutes (added in the
  same way) without a false trigger in it exists at any place of the session. ``FAIL``: the
  ready time is 30 minutes or more in total, and no such clean time exists. Else ``NOT_KNOWN``.
  A clean time ends ``RECORD_DELAY_S`` before ``created_utc`` of a false trigger, and the next one
  starts at ``created_utc``. At a new ``session_start`` (the app started again), the ready time
  ends at the last event before it: the app was possibly stopped after that event. A ``seconds``
  that is not a finite number is not known.
- 3.8: the recorded shots that have the frames of the two cameras. The count is known, thus fewer
  than 200 is a ``FAIL``.
- 4.1: good: ball speed and the two launch angles with the status "measured" (only a measured
  value counts for the targets, section 12.4) and a club speed with a value. Without an analysis
  result: not known.
- 4.2: "these shots" are the recorded shots with a ball speed of any status: the flags of a
  disagreement change the ball speed to "estimated" (vision design section 10.1), thus with
  only the shots of 4.1 the line could not fail. Bad: the flag ``mic_disagrees`` (or
  ``launch_outside_window``, in a file of an analysis before 0.19.0), or a club detection that is
  not before the impact. Good: the flag ``mic_disagrees`` was examined, ``mic_difference_us``
  exists and the detection is before the impact.
- 4.3 and 4.4: the size of ``radar_club_difference`` / ``radar_ball_difference`` is 0.10 or
  less (section 12.7).
- 4.5: always ``NOT_KNOWN``: a person examines it.
- 4.6: ``duration_ms`` less than 2000 for the live results with shot data. ``duration_ms`` is
  only a part of the time to the shot data (capture app design section 7.1).
- 5.1 and 5.2: no file tells what was sent (section 12.2, issue #425): no ``PASS``. The value
  counts the live results that the output accepts, of the records that it accepts (a record with
  a bad-capture report and a practice swing are not sent: ``integration.is_eligible_record`` and
  ``integration.practice_swing_reason``, the step "output"). A failed capture check alone does
  not stop the send.
  5.2 is a ``FAIL`` if no 50 attempts in a row are possible without a shot that certainly did not
  show: a missed-shot record, or a live result "failed" (it is never sent, OpenGolfSim output
  document section 4.1). A result that the output
  refuses for another cause is not known: it depends on the output settings of the app.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from flopshot.core.config import FRAME_WAIT_S, SHOT_END_TIMEOUT_S
from flopshot.core.counts import ATTEMPT_TRIGGERS, WINDOW
from flopshot.link.clock import parse_utc
from flopshot.storage import events as ev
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
)

#: The "complete when" lines of docs/critical-path.md (a test compares them with the document).
LINES: Mapping[str, str] = {
    "3.1": "100 of 100 consecutive shots (first target) give images of the ball from the two "
    "cameras. The first trigger or the second trigger can start the shot.",
    "3.2": "95 of these 100 shots (first target) start from the first trigger and give a complete "
    "set. A complete set has the images from the two cameras, the radar data and the times of "
    "the club detection, the impact and the flashes.",
    "3.3": "In each complete set, the club detection occurs before the impact.",
    "3.4": "Each complete set shows the club a minimum of 2 times (first target) before the "
    "impact in each camera.",
    "3.5": "Each complete set shows the ball a minimum of 2 times (first target) after the impact "
    "in each camera.",
    "3.6": "The images of the ball are sharp. The blur of the ball is less than 2 pixels (first "
    "target).",
    "3.7": "No trigger occurs without a shot in 30 minutes (first target) of normal sounds in the "
    "room.",
    "3.8": "A set of recorded shots is saved for stage 4: a minimum of 200 shots (first target).",
    "4.1": "The software gives the shot data of the ball and the speed of the club for 95 of 100 "
    "recorded shots (first target).",
    "4.2": "The times of the club detection, the impact and the images agree for each of these "
    "shots.",
    "4.3": "The speed of the club from the images and from the side radar agree in 10 percent "
    "(first target).",
    "4.4": "The speed of the ball from the images and from the side radar agree in 10 percent "
    "(first target).",
    "4.5": "The launch angles have no second source. Examine them with the scale check and with "
    "the flight that the simulator software shows.",
    "4.6": "The software gives the shot data for a live shot in less than 2 seconds (first "
    "target).",
    "5.1": "A real shot shows in OpenGolfSim with no manual step.",
    "5.2": "50 consecutive shots (first target) show in OpenGolfSim with no failure of the "
    "software.",
}

#: The targets of the lines ("first target" in the document).
COMPLETE_TARGET = 95  # 3.2, of WINDOW attempts
IMAGES_MIN = 2  # 3.4 and 3.5, in each camera
QUIET_TIME_S = 30 * 60  # 3.7
SAVED_SHOTS_MIN = 200  # 3.8
SHOT_DATA_TARGET = 95  # 4.1, of WINDOW recorded shots
RADAR_DIFFERENCE_MAX = 0.10  # 4.3 and 4.4
LIVE_TIME_MAX_MS = 2000  # 4.6: less than this
OUTPUT_ROW = 50  # 5.2

#: The most records that ``Condition.records`` (or the text of a set) names.
RECORDS_LIMIT = 20
#: The longest usual time from a trigger to ``created_utc`` of its record: the wait for the
#: ``shot_end`` record and then the wait for a missing frame (capture app design section 7).
RECORD_DELAY_S = SHOT_END_TIMEOUT_S + FRAME_WAIT_S

SYNTHETIC_TEXT = "Synthetic session: this is not a result of real shots."
BALL_KEYS = ("ball_speed_mps", "vla_deg", "hla_deg")
CLUB_KEY = "club_speed_mps"
#: ``launch_outside_window``: only in a file of an analysis before 0.19.0 (issue #627).
TIME_FLAGS = ("mic_disagrees", "launch_outside_window")
CAMERAS = ("a", "b")

#: Good (true), bad (false) or not known (None).
Judgement = bool | None


@dataclass(frozen=True, slots=True)
class _Item:
    """One record with its session and its judgement for one line."""

    session: SessionTriage
    record: RecordTriage
    ok: Judgement


@dataclass(frozen=True, slots=True)
class _Outcome:
    """The result of one line. ``score``: selects the best session of a set."""

    state: str
    value: str
    text: str
    bad: tuple[_Item, ...] = ()
    score: float = 0.0


def evaluate(session: SessionTriage) -> tuple[Condition, ...]:
    """One ``Condition`` for each line of ``CONDITION_IDS``, for one session."""
    out: list[Condition] = []
    for cid in CONDITION_IDS:
        o = _outcome(cid, (session,))
        bad = o.bad if o.state == FAIL else ()
        out.append(
            _condition(
                cid,
                o,
                synthetic=session.synthetic,
                records=tuple(i.record.number for i in bad[:RECORDS_LIMIT]),
                extra=_more(len(bad)),
            )
        )
    return tuple(out)


def evaluate_set(sessions: Sequence[SessionTriage]) -> tuple[Condition, ...]:
    """The same lines for a set of sessions (see the module text)."""
    if not sessions:
        none = _Outcome(NOT_KNOWN, "", "The set has no session.")
        return tuple(_condition(cid, none) for cid in CONDITION_IDS)
    real = [s for s in sessions if not s.synthetic]
    used = sorted(real or sessions, key=lambda s: (s.start_utc is None, s.start_utc or ""))
    left_out = len(sessions) - len(used)
    out: list[Condition] = []
    for cid in CONDITION_IDS:
        extra: list[str] = []
        if cid in _ONE_SESSION:
            results = [(s, _outcome(cid, (s,))) for s in used]
            best, o = max(
                results, key=lambda r: (r[1].state == PASS, r[1].state != FAIL, r[1].score)
            )
            if len(used) > 1:
                extra.append(f"This is the best session of {len(used)}: {_name(best)}.")
        else:
            o = _outcome(cid, used)
            if cid == "4.1" and o.state == FAIL:
                open_ = [s for s in used if _outcome(cid, (s,)).state != FAIL]
                if open_:
                    o = replace(o, state=NOT_KNOWN)
                    extra.append(f"A session alone can still satisfy the line: {_name(open_[0])}.")
        if o.state == FAIL and o.bad:
            extra.append(f"Records: {_by_session(o.bad[:RECORDS_LIMIT])}.")
            extra.append(_more(len(o.bad)))
        if left_out:
            extra.append(f"{_n(left_out, 'synthetic session')} of the set did not count.")
        out.append(_condition(cid, o, synthetic=not real, extra=_join(extra)))
    return tuple(out)


def _condition(
    cid: str,
    o: _Outcome,
    *,
    synthetic: bool = False,
    records: tuple[int, ...] = (),
    extra: str = "",
) -> Condition:
    value = f"{o.value} (synthetic)" if synthetic and o.value else o.value
    text = _join([SYNTHETIC_TEXT if synthetic else "", o.text, extra])
    return Condition(cid, int(cid[0]), LINES[cid], o.state, value, text, records)


# ---------------------------------------------------------------- texts


def _join(parts: Iterable[str]) -> str:
    return " ".join(p for p in parts if p)


def _n(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _more(count: int) -> str:
    if count <= RECORDS_LIMIT:
        return ""
    return f"The report names the first {RECORDS_LIMIT} of {count} records."


def _name(s: SessionTriage) -> str:
    return s.folder or s.name or s.session_id


def _by_session(items: Sequence[_Item]) -> str:
    groups: dict[str, list[str]] = {}
    for i in items:
        groups.setdefault(_name(i.session), []).append(str(i.record.number))
    return "; ".join(f"{name}: {', '.join(numbers)}" for name, numbers in groups.items())


# ---------------------------------------------------------------- which records


def _unreadable_shot(r: RecordTriage) -> bool:
    return not r.readable and r.kind == "shot"


def _unknown_trigger(r: RecordTriage) -> bool:
    """A shot record that does not tell its trigger, for example a lost controller record."""
    known = r.trigger == "manual" or r.trigger in ATTEMPT_TRIGGERS
    return r.kind == "shot" and r.readable and not known and not r.false_trigger


def _possible(r: RecordTriage) -> bool:
    """The record is possibly an attempt, but the data does not tell it."""
    return _unreadable_shot(r) or _unknown_trigger(r)


def _attempts(sessions: Sequence[SessionTriage]) -> list[tuple[SessionTriage, RecordTriage]]:
    """The attempts, and the shot records that are possibly attempts."""
    return [(s, r) for s in sessions for r in s.records if r.attempt or _possible(r)]


def _recorded(sessions: Sequence[SessionTriage]) -> list[tuple[SessionTriage, RecordTriage]]:
    """The recorded shots, and the shot records that are possibly recorded shots."""
    return [(s, r) for s, r in _attempts(sessions) if r.kind == "shot" and not r.bad_capture]


def _counts_in_the_app(r: RecordTriage) -> bool:
    """The first-trigger count of ``flopshot.core.counts``."""
    return r.kind == "shot" and r.attempt and r.trigger == "radar" and r.verdict == "pass"


def _is_complete(r: RecordTriage) -> bool:
    t = r.times
    times = t.radar_us is not None and t.mic_us is not None and bool(t.flash_us)
    return _counts_in_the_app(r) and times


def _judged(
    pairs: Iterable[tuple[SessionTriage, RecordTriage]],
    rule: Callable[[RecordTriage], Judgement],
) -> list[_Item]:
    return [_Item(s, r, None if _possible(r) else rule(r)) for s, r in pairs]


# ---------------------------------------------------------------- windows and rows


def _window(
    items: Sequence[_Item], size: int, target: int, starts: Sequence[int] | None = None
) -> tuple[str, Sequence[_Item]]:
    """The state for "``target`` of ``size`` consecutive", and the best window.

    ``starts``: the windows that can count (all if ``None``). The best window has the most good
    records, then the fewest bad records, then it is the newest.
    """
    if len(items) < size:
        bad = sum(i.ok is False for i in items)
        return (FAIL if bad > size - target else NOT_KNOWN), items
    windows = [items[k : k + size] for k in (starts or range(len(items) - size + 1))]

    def good_bad(w: Sequence[_Item]) -> tuple[int, int]:
        return sum(i.ok is True for i in w), -sum(i.ok is False for i in w)

    best = max(reversed(windows), key=good_bad)
    if good_bad(best)[0] >= target:
        return PASS, best
    possible = any(size + good_bad(w)[1] >= target for w in windows)
    return (NOT_KNOWN if possible else FAIL), best


def _longest_row(flags: Iterable[Judgement]) -> int:
    """The largest number of good records in a row."""
    best = row = 0
    for ok in flags:
        row = row + 1 if ok is True else 0
        best = max(best, row)
    return best


def _bad(items: Iterable[_Item]) -> tuple[_Item, ...]:
    return tuple(i for i in items if i.ok is False)


def _unknown_text(items: Iterable[_Item], why: str) -> str:
    """The number of the records that are not known, for each reason. ``why``: the reason of the
    records that the rule of the line does not know."""
    records = [i.record for i in items if i.ok is None]
    unreadable = sum(_unreadable_shot(r) for r in records)
    trigger = sum(_unknown_trigger(r) for r in records)
    counts = (
        (unreadable, "the record cannot be read"),
        (trigger, "its trigger is not known (a lost controller record), possibly an attempt"),
        (len(records) - unreadable - trigger, why),
    )
    return _join(f"{_n(n, 'record')} not known: {text}." for n, text in counts if n)


def _range_text(window: Sequence[_Item], word: str) -> str:
    if not window:
        return ""
    first, last = window[0], window[-1]
    if first.session is last.session:
        return f"Examined: {len(window)} {word}, records {first.record.number} to " + (
            f"{last.record.number}."
        )
    return (
        f"Examined: {len(window)} {word}, from {_name(first.session)} record "
        f"{first.record.number} to {_name(last.session)} record {last.record.number}."
    )


def _few_text(count: int, size: int, word: str) -> str:
    return f"The line needs {size} {word}; the data has {count}." if count < size else ""


def _each(
    items: Sequence[_Item],
    *,
    what: str,
    nothing: str,
    unknown: str,
    good_text: str,
    bad_text: str,
    limit: str = "",
    detail: str = "",
) -> _Outcome:
    """The state for "each record ..."."""
    if not items:
        return _Outcome(NOT_KNOWN, "", _join([nothing, limit]))
    good = sum(i.ok is True for i in items)
    bad = _bad(items)
    if bad:
        state, text = FAIL, f"{len(bad)} of {len(items)} {what}: {bad_text}."
    elif good == len(items):
        state, text = PASS, f"All {len(items)} {what}: {good_text}."
    else:
        state, text = NOT_KNOWN, f"{good} of {len(items)} {what}: {good_text}."
    small = ""
    if state == PASS and len(items) < WINDOW:
        small = f"The target of the stage is a set of {WINDOW} shots."
    value = _join([f"{good} of {len(items)}", detail])
    text = _join([text, _unknown_text(items, unknown), small, limit])
    return _Outcome(state, value, text, bad)


# ---------------------------------------------------------------- stage 3


NO_BALL_DATA = "no capture checks, or no data of the ball images"


def _has_frames(facts: CameraFacts | None) -> bool:
    """Each expected frame of the camera arrived, and there is one or more."""
    return facts is not None and facts.frames_ok >= max(1, facts.frames_expected or 1)


def _ball_images_ok(r: RecordTriage) -> Judgement:
    if r.kind != "shot" or r.bad_capture:
        return False
    if not r.checks:
        return None
    if r.analysis is None or not _counts_known(r.analysis):
        return r.real_shot
    state = r.step(BALL_FOUND).state
    if state == NOT_KNOWN:
        facts = (r.cameras.get(c) for c in CAMERAS)
        return False if any(f is None or f.frames_ok == 0 for f in facts) else None
    return state == PASS


def _c31(sessions: Sequence[SessionTriage]) -> _Outcome:
    items = _judged(_attempts(sessions), _ball_images_ok)
    if not items:
        return _Outcome(NOT_KNOWN, "", "The data has no attempt (no shot of the radar or mic).")
    state, window = _window(items, WINDOW, WINDOW)
    row = _longest_row(i.ok for i in items)
    texts = [f"The longest row with the ball in the two cameras: {row} of {len(items)} attempts."]
    bad = _bad(window)
    if state == FAIL:
        texts.append(
            f"{_n(len(bad), 'attempt')} ended a row (no ball in the two cameras, a missed shot or "
            "a bad-capture report)."
        )
    texts.append(_few_text(len(items), WINDOW, "attempts in a row"))
    texts.append(_unknown_text(items, NO_BALL_DATA))
    partial = sum(s.partial for s in sessions)
    if partial:
        texts.append(f"{_n(partial, 'record folder')} not complete (.partial): not examined.")
    return _Outcome(state, f"{min(row, WINDOW)} of {WINDOW}", _join(texts), bad, row)


def _c32(sessions: Sequence[SessionTriage]) -> _Outcome:
    pairs = _attempts(sessions)
    items = _judged(pairs, _is_complete)
    if not items:
        return _Outcome(NOT_KNOWN, "", "The data has no attempt (no shot of the radar or mic).")
    images = _judged(pairs, _ball_images_ok)
    starts = [
        k
        for k in range(len(images) - WINDOW + 1)
        if all(i.ok is True for i in images[k : k + WINDOW])
    ]
    state, window = _window(items, WINDOW, COMPLETE_TARGET, starts or None)
    good = [i for i in window if i.ok is True]
    app = sum(_counts_in_the_app(i.record) for i in window)
    texts = [
        f"{len(good)} of {len(window)} attempts started from the radar and gave a complete set "
        f"(target {COMPLETE_TARGET} of {WINDOW}).",
        f"The count of the app gives {_n(app, 'complete set')} of these {len(window)}: it does "
        "not examine the times of the club detection, the impact and the flashes.",
        _range_text(window, "attempts"),
        _few_text(len(items), WINDOW, "attempts in a row"),
        _unknown_text(window, ""),
    ]
    if len(items) >= WINDOW and not starts:
        texts.append("These attempts do not satisfy line 3.1.")
    return _Outcome(state, f"{len(good)} of {len(window)}", _join(texts), _bad(window), len(good))


def _complete(
    sessions: Sequence[SessionTriage], rule: Callable[[RecordTriage], Judgement]
) -> list[_Item]:
    return _judged(((s, r) for s in sessions for r in s.records if _is_complete(r)), rule)


NO_COMPLETE = "The data has no complete set."


def _detection_ok(r: RecordTriage) -> Judgement:
    lead = r.times.detection_lead_us
    if lead is not None and math.isfinite(lead):
        return lead > 0
    return True if r.checks.get("detection_before_impact") is True else None


def _c33(sessions: Sequence[SessionTriage]) -> _Outcome:
    items = _complete(sessions, _detection_ok)
    app = sum(_counts_in_the_app(r) for s in sessions for r in s.records)
    left_out = app - len(items)
    leads = [
        v for i in items if (v := i.record.times.detection_lead_us) is not None and math.isfinite(v)
    ]
    return _each(
        items,
        what="complete sets",
        nothing=NO_COMPLETE,
        unknown="no microphone time, thus no impact time",
        good_text="the club detection is before the impact",
        bad_text="the club detection is not before the impact",
        limit=f"{_n(left_out, 'record')} with the verdict pass did not count: a time is missing."
        if left_out
        else "",
        detail=f"(shortest lead {min(leads) / 1000:.1f} ms)" if leads else "",
    )


def _counts_known(a: AnalysisFacts) -> bool:
    """False for the result of an analysis that stopped (``failed_json``: each count is 0)."""
    return a.result != "failed" or bool(a.examined)


def _all(judgements: Iterable[Judgement]) -> Judgement:
    js = list(judgements)
    if False in js:
        return False
    return None if None in js else True


def _club_ok(r: RecordTriage) -> Judgement:
    if r.analysis is None or not _counts_known(r.analysis):
        return None

    def camera(name: str) -> Judgement:
        facts = r.cameras.get(name)
        n = None if facts is None else facts.club_images
        return None if n is None else n >= IMAGES_MIN

    return _all(camera(c) for c in CAMERAS)


def _ball_after_ok(r: RecordTriage) -> Judgement:
    if r.analysis is None or not _counts_known(r.analysis):
        return None
    rest_found = any(c.rest_circle is not None for c in r.cameras.values())

    def camera(name: str) -> Judgement:
        facts = r.cameras.get(name)
        if facts is None or facts.ball_images is None:
            return None
        n = facts.ball_images
        if facts.rest_circle is not None:
            return n - 1 >= IMAGES_MIN
        if not rest_found and n == IMAGES_MIN:
            return None  # one of the images is possibly the ball at rest
        return n >= IMAGES_MIN

    return _all(camera(c) for c in CAMERAS)


NO_COUNTS = "no analysis result with the counts of the images"


def _c34(sessions: Sequence[SessionTriage]) -> _Outcome:
    return _each(
        _complete(sessions, _club_ok),
        what="complete sets",
        nothing=NO_COMPLETE,
        unknown=NO_COUNTS,
        good_text=f"the detector found {IMAGES_MIN} club images or more in each camera",
        bad_text=f"the detector found fewer than {IMAGES_MIN} club images in a camera",
        limit="Limit: the count does not tell if an image is before the impact.",
    )


def _c35(sessions: Sequence[SessionTriage]) -> _Outcome:
    return _each(
        _complete(sessions, _ball_after_ok),
        what="complete sets",
        nothing=NO_COMPLETE,
        unknown=f"{NO_COUNTS}, or 2 images of which one is possibly the ball at rest",
        good_text=f"the detector found {IMAGES_MIN} ball images or more after the impact in each "
        "camera",
        bad_text=f"the detector found fewer than {IMAGES_MIN} ball images after the impact in a "
        "camera",
        limit="Limit: the count is of the detector, which can find a wrong object or miss a ball.",
    )


def _c36(_sessions: Sequence[SessionTriage]) -> _Outcome:
    return _Outcome(
        NOT_KNOWN,
        "",
        "No file has the blur of the ball: the software calculates only a prediction of it. "
        "Examine the images: the edge of the ball must be sharp in less than 2 pixels.",
    )


def _utc_us(text: object) -> int | None:
    if not isinstance(text, str):
        return None
    try:
        return parse_utc(text)
    except ValueError:
        return None


def _finite(v: object) -> float | None:
    """A number of an event as a finite float that can be calculated with, else ``None``."""
    if isinstance(v, bool) or not isinstance(v, int | float):
        return None
    try:
        number = float(v)
    except OverflowError:  # a whole number with more than 308 digits
        return None
    return number if math.isfinite(number * 1_000_000) else None


#: The events that end the time in which the controller was ready.
_READY_ENDS = frozenset({ev.STATE, ev.FAULT, ev.CONTROLLER, ev.SESSION_START, ev.SESSION_END})


def _ready_times(session: SessionTriage) -> list[tuple[int, int]] | None:
    """The times (UTC microseconds) in which a trigger could start a shot. ``None``: the session
    has no ``state`` event."""
    out: list[tuple[int, int]] = []
    seen = False
    start: int | None = None  # the start of the ready time that is open
    limit: int | None = None  # its end by the arm time
    last: int | None = None  # the last known time of the event file

    def close(t: int | None) -> None:
        nonlocal start, limit
        if start is not None and t is not None:
            end = t if limit is None else min(t, limit)
            if end > start:
                out.append((start, end))
        start = limit = None

    for event in session.events:
        t = _utc_us(event.get("utc"))
        type_ = event.get("type")
        if type_ in _READY_ENDS:
            # A start: nobody knows how long the app operated after the last event before it.
            close(last if t is None or type_ == ev.SESSION_START else t)
        if t is not None:
            last = t
        if type_ != ev.STATE:
            continue
        seen = True
        record = event.get("record")
        if t is None or not isinstance(record, Mapping):
            continue
        ready = record.get("state") == "ready" and record.get("mode") != "bench"
        if ready and record.get("gate") != "closed":
            start = t
            seconds = _finite(record.get("seconds"))
            if seconds is not None:
                limit = t + round(seconds * 1_000_000)
    close(last)  # the file has no end of the session: up to the last event
    return out if seen else None


def _clean_us(times: Sequence[tuple[int, int]], false_us: Iterable[int]) -> int:
    """The longest ready time without a false trigger in it, in microseconds. ``false_us``: the
    times when the records of the false triggers were complete. The trigger was at most
    ``RECORD_DELAY_S`` before that time: this part does not count."""
    best = 0
    start: float = -math.inf
    for t in [*sorted(false_us), None]:
        end = math.inf if t is None else t - RECORD_DELAY_S * 1_000_000
        best = max(best, sum(int(max(0, min(b, end) - max(a, start))) for a, b in times))
        if t is not None:
            start = t
    return best


def _minutes(us: int) -> str:
    """Rounded down: 29.99 minutes must not show as 30.0."""
    return f"{us // 6_000_000 / 10:.1f}"


def _c37(sessions: Sequence[SessionTriage]) -> _Outcome:
    limit = (
        "Limits: the files do not tell if the room had normal sounds, and the tool knows a false "
        "trigger only from its report."
    )
    ready_us = clean_us = 0
    seen = False
    inside: list[_Item] = []
    outside = unknown = 0
    for s in sessions:
        times = _ready_times(s)
        seen = seen or times is not None
        times = times or []
        ready_us += sum(b - a for a, b in times)
        false_us: list[int] = []
        for r in s.records:
            if _unreadable_shot(r):
                unknown += 1
            if not r.false_trigger or r.trigger == "manual":
                continue
            t = _utc_us(r.created_utc)
            if t is None:
                unknown += 1
            elif any(a <= t <= b + RECORD_DELAY_S * 1_000_000 for a, b in times):
                inside.append(_Item(s, r, False))
                false_us.append(t)
            else:
                outside += 1
        clean_us = max(clean_us, _clean_us(times, false_us))
    if not seen:
        text = "The session has no state events: the time in which the unit was armed is not known."
        if outside:
            text += f" {_n(outside, 'record')} with the false-trigger report."
        return _Outcome(NOT_KNOWN, "", _join([text, limit]))
    count = _n(len(inside), "false trigger")
    texts = [
        f"The unit was ready for a trigger for {_minutes(ready_us)} minutes in total (with the "
        f"ball gate not closed), with {count}. The longest ready time without a false trigger: "
        f"{_minutes(clean_us)} minutes."
    ]
    target = QUIET_TIME_S * 1_000_000
    if clean_us >= target:
        state = NOT_KNOWN if unknown else PASS
    else:
        state = FAIL if ready_us >= target else NOT_KNOWN
        texts.append(f"The line needs {QUIET_TIME_S // 60} minutes without a false trigger.")
    if unknown:
        texts.append(f"{_n(unknown, 'record')} without a known report or time.")
    if outside:
        texts.append(f"{_n(outside, 'false trigger')} outside this time did not count.")
    value = f"{_minutes(clean_us)} min without a false trigger, {count}"
    return _Outcome(state, value, _join([*texts, limit]), tuple(inside), clean_us / 60e6)


def _c38(sessions: Sequence[SessionTriage]) -> _Outcome:
    pairs = _recorded(sessions)
    shots = [r for _, r in pairs if not _possible(r)]
    saved = [r for r in shots if all(_has_frames(r.cameras.get(c)) for c in CAMERAS)]
    # Possibly recorded shots: the ones that certainly have no frames cannot count.
    unreadable = sum(_unreadable_shot(r) for _, r in pairs)
    trigger = sum(
        _unknown_trigger(r) and all(_has_frames(r.cameras.get(c)) for c in CAMERAS)
        for _, r in pairs
    )
    n = len(saved)
    if n >= SAVED_SHOTS_MIN:
        state = PASS
    else:
        state = NOT_KNOWN if n + unreadable + trigger >= SAVED_SHOTS_MIN else FAIL
    texts = [
        f"{_n(n, 'recorded shot')} with the frames of the two cameras (radar or microphone "
        f"trigger, no false-trigger and no bad-capture report); "
        f"{sum(_ball_images_ok(r) is True for r in saved)} of them with the ball in the two "
        "cameras."
    ]
    if len(shots) > n:
        texts.append(
            f"{_n(len(shots) - n, 'recorded shot')} without the frames of the two cameras did "
            "not count."
        )
    if state == FAIL:
        texts.append("Other sessions that are not in this report do not count.")
    if unreadable:
        texts.append(f"{_n(unreadable, 'record')} not known: the record cannot be read.")
    if trigger:
        texts.append(f"{_n(trigger, 'record')} not known: the trigger is not known.")
    return _Outcome(state, f"{n} of {SAVED_SHOTS_MIN}", _join(texts))


# ---------------------------------------------------------------- stage 4


def _has_value(a: AnalysisFacts, key: str, *, measured: bool = False) -> bool:
    v = a.shot.get(key)
    if v is None or v.value is None or not math.isfinite(v.value):
        return False
    return v.status == "measured" if measured else v.status in ("measured", "estimated")


def _shot_data_ok(r: RecordTriage) -> Judgement:
    a = r.analysis
    if a is None:
        return None
    return all(_has_value(a, k, measured=True) for k in BALL_KEYS) and _has_value(a, CLUB_KEY)


def _c41(sessions: Sequence[SessionTriage]) -> _Outcome:
    items = _judged(_recorded(sessions), _shot_data_ok)
    if not items:
        return _Outcome(NOT_KNOWN, "", "The data has no recorded shot.")
    state, window = _window(items, WINDOW, SHOT_DATA_TARGET)
    good = sum(i.ok is True for i in window)
    texts = [
        f"{good} of {len(window)} recorded shots have a measured ball speed, two measured launch "
        f"angles and a club speed (target {SHOT_DATA_TARGET} of {WINDOW}).",
        _range_text(window, "recorded shots"),
        _few_text(len(items), WINDOW, "recorded shots"),
        _unknown_text(window, "no analysis result"),
    ]
    return _Outcome(state, f"{good} of {len(window)}", _join(texts), _bad(window), good)


def _times_ok(r: RecordTriage) -> Judgement:
    a = r.analysis
    if a is None:
        return None
    detection = _detection_ok(r)
    if detection is False or any(f in a.flags for f in TIME_FLAGS):
        return False
    # The analysis can examine the flag ``mic_disagrees`` without a microphone time: then the
    # flag does not apply, but the times were not compared.
    compared = a.mic_difference_us is not None and TIME_FLAGS[0] in a.examined
    return True if compared and detection else None


def _c42(sessions: Sequence[SessionTriage]) -> _Outcome:
    pairs = [
        (s, r)
        for s, r in _recorded(sessions)
        if r.analysis is not None and _has_value(r.analysis, BALL_KEYS[0])
    ]
    items = _judged(pairs, _times_ok)
    differences = [
        abs(r.analysis.mic_difference_us)
        for _, r in pairs
        if r.analysis is not None and r.analysis.mic_difference_us is not None
    ]
    return _each(
        items,
        what="shots with a ball speed",
        nothing="No recorded shot has an analysis result with a ball speed.",
        unknown="a time of the detection, of the microphone or of the images is missing",
        good_text="the detection is before the impact, and the times of the images agree with the "
        "microphone and with the flashes",
        bad_text="the detection is not before the impact, or the analysis found times that do not "
        "agree (mic_disagrees, launch_outside_window)",
        detail=f"(largest microphone difference {max(differences):.0f} us)" if differences else "",
    )


def _radar(
    sessions: Sequence[SessionTriage], what: str, get: Callable[[AnalysisFacts], float | None]
) -> _Outcome:
    values: list[tuple[SessionTriage, RecordTriage, float]] = []
    recorded = _recorded(sessions)
    for s, r in recorded:
        v = None if r.analysis is None else get(r.analysis)
        if v is not None and math.isfinite(v):
            values.append((s, r, abs(v)))
    missing = len(recorded) - len(values)
    return _each(
        [_Item(s, r, v <= RADAR_DIFFERENCE_MAX) for s, r, v in values],
        what=f"shots with the {what} speed of the images and of the radar",
        nothing=f"No recorded shot has the {what} speed of the images and of the side radar. The "
        "simulated radar gives no speed.",
        unknown="",
        good_text="the difference is 10 percent or less",
        bad_text="the difference is more than 10 percent",
        limit=f"{_n(missing, 'recorded shot')} without the two values did not count."
        if values and missing
        else "",
        detail=f"(largest difference {max(v for *_, v in values) * 100:.2f} %)" if values else "",
    )


def _c43(sessions: Sequence[SessionTriage]) -> _Outcome:
    return _radar(sessions, "club", lambda a: a.radar_club_difference)


def _c44(sessions: Sequence[SessionTriage]) -> _Outcome:
    return _radar(sessions, "ball", lambda a: a.radar_ball_difference)


def _c45(_sessions: Sequence[SessionTriage]) -> _Outcome:
    return _Outcome(
        NOT_KNOWN,
        "",
        "The launch angles have no second source, thus the tool cannot examine them. A person "
        "examines two things: the scale check of the session calibration, and the flight that "
        "OpenGolfSim shows (its direction and its height must agree with the real shot).",
    )


def _c46(sessions: Sequence[SessionTriage]) -> _Outcome:
    times: list[tuple[SessionTriage, RecordTriage, float]] = []
    for s, r in _recorded(sessions):
        a = r.analysis
        if a is None or a.origin != "live" or a.result == "failed" or a.duration_ms is None:
            continue
        if math.isfinite(a.duration_ms):
            times.append((s, r, a.duration_ms))
    return _each(
        [_Item(s, r, v < LIVE_TIME_MAX_MS) for s, r, v in times],
        what="live results",
        nothing="No recorded shot has a live analysis result with shot data and a time (a newer "
        "result of the replay tool hides the live result).",
        unknown="",
        good_text="the analysis took less than 2 seconds",
        bad_text="the analysis took 2 seconds or more",
        limit="Limit: this is the time of the analysis only, not the time from the shot to the "
        "output.",
        detail=f"(longest {max(v for *_, v in times):.0f} ms)" if times else "",
    )


# ---------------------------------------------------------------- stage 5


NO_SEND_RECORD = "No file tells what was sent to OpenGolfSim or what it showed (issue #425)."


def _refused(a: AnalysisFacts, r: RecordTriage) -> bool:
    """The output refuses the result, or the record with values that it accepts (for example
    of a practice swing): only the step "output" has the second one."""
    return a.output_error is not None or r.step(OUTPUT).state == FAIL


def _accepted(r: RecordTriage) -> bool:
    """The record has a live result that the OpenGolfSim output accepts."""
    a = r.analysis
    return (
        a is not None
        and a.origin == "live"
        and a.result != "failed"
        and a.output_known
        and not _refused(a, r)
    )


def _not_shown(r: RecordTriage) -> Judgement:
    """Bad: the shot certainly did not show in OpenGolfSim. It is never good: see the module
    text."""
    if r.kind == "missed":
        return False
    a = r.analysis
    return False if a is not None and a.origin == "live" and a.result == "failed" else None


def _c51(sessions: Sequence[SessionTriage]) -> _Outcome:
    attempts = [r for _, r in _attempts(sessions) if not _unknown_trigger(r)]
    if not attempts:
        return _Outcome(NOT_KNOWN, "", _join([NO_SEND_RECORD, "The data has no attempt."]))
    n = sum(_accepted(r) for r in attempts)
    text = (
        f"{n} of {len(attempts)} attempts have a live analysis result that the output accepts. "
        "A person must see that a shot shows in OpenGolfSim with no manual step."
    )
    value = f"{n} of {len(attempts)} accepted by the output"
    return _Outcome(NOT_KNOWN, value, _join([NO_SEND_RECORD, text]), score=n)


def _c52(sessions: Sequence[SessionTriage]) -> _Outcome:
    items = _judged(_attempts(sessions), _not_shown)
    if not items:
        return _Outcome(NOT_KNOWN, "", _join([NO_SEND_RECORD, "The data has no attempt."]))
    state, window = _window(items, OUTPUT_ROW, OUTPUT_ROW)
    row = _longest_row(_accepted(i.record) for i in items)
    bad = _bad(window)
    texts = [
        NO_SEND_RECORD,
        f"The longest row of attempts with a live analysis result that the output accepts: {row} "
        f"of {len(items)} attempts.",
    ]
    if state == FAIL:
        texts.append(
            f"No {OUTPUT_ROW} attempts in a row are possible: {_n(len(bad), 'attempt')} certainly "
            "did not show (a missed shot, or a live analysis that failed)."
        )
    texts.append(_few_text(len(items), OUTPUT_ROW, "attempts in a row"))
    trigger = sum(_unknown_trigger(i.record) for i in items)
    if trigger:
        texts.append(f"{_n(trigger, 'record')} with a trigger that is not known in the row.")
    refused = sum(
        r.analysis is not None and r.analysis.origin == "live" and _refused(r.analysis, r)
        for r in (i.record for i in items)
    )
    if refused:
        texts.append(
            f"The output refuses {_n(refused, 'live result')} with the rule of this report; the "
            "settings of the app can be different."
        )
    value = f"{min(row, OUTPUT_ROW)} of {OUTPUT_ROW} accepted by the output"
    return _Outcome(state, value, _join(texts), bad, row)


# ---------------------------------------------------------------- the table


_RULES: dict[str, Callable[[Sequence[SessionTriage]], _Outcome]] = {
    "3.1": _c31,
    "3.2": _c32,
    "3.3": _c33,
    "3.4": _c34,
    "3.5": _c35,
    "3.6": _c36,
    "3.7": _c37,
    "3.8": _c38,
    "4.1": _c41,
    "4.2": _c42,
    "4.3": _c43,
    "4.4": _c44,
    "4.5": _c45,
    "4.6": _c46,
    "5.1": _c51,
    "5.2": _c52,
}
#: The lines about shots in a row or about one test: a set uses its best session.
_ONE_SESSION = frozenset({"3.1", "3.2", "3.7", "5.1", "5.2"})


def _outcome(cid: str, sessions: Sequence[SessionTriage]) -> _Outcome:
    return _RULES[cid](sessions)
