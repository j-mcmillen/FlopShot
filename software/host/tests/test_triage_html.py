"""The HTML report of the triage (issue #420, ``flopshot.triage.html``).

The tests make the ``Report`` objects by hand and examine the page with ``html.parser``.
"""

from __future__ import annotations

import math
import re
from dataclasses import replace
from html.parser import HTMLParser
from typing import Any

import pytest

from flopshot.triage.html import DEFAULT_TITLE, MARKS_NOTE, report_html
from flopshot.triage.model import (
    CONDITION_IDS,
    FAIL,
    NOT_KNOWN,
    PASS,
    STATE_TEXT,
    STATES,
    STEP_TITLES,
    STEPS,
    AnalysisFacts,
    CameraFacts,
    Cause,
    Condition,
    RecordTriage,
    Report,
    SessionReport,
    SessionTriage,
    StepResult,
    Thumb,
    Times,
    ValueFacts,
)
from flopshot.triage.thumbs import KIND_TEXT

pytestmark = pytest.mark.light

URI = "data:image/jpeg;base64,/9j/4AAQ"
VOID = {"meta", "img", "br", "link", "input", "hr"}
#: A text that breaks a page without the escape.
BAD = "<script>alert('x')</script>\"><img src=x onerror=alert(1)>&amp;"


# ---------------------------------------------------------------- the parser


class Page(HTMLParser):
    """Reads a page and fails if the tags are not closed in the correct sequence."""

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.open: list[tuple[str, str | None]] = []
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.ids: list[str] = []
        self.links: list[str] = []
        self.words: list[str] = []
        #: The text in each element with an id.
        self.by_id: dict[str, list[str]] = {}
        self.feed(text)
        self.close()
        assert self.open == []
        assert len(self.ids) == len(set(self.ids)), "an id is in the page two times"

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        assert len(values) == len(attrs)
        self.tags.append((tag, values))
        name = values.get("id")
        if name is not None:
            self.ids.append(name)
            self.by_id[name] = []
        if tag == "a":
            self.links.append(str(values["href"]))
        if tag not in VOID:
            self.open.append((tag, name))

    def handle_endtag(self, tag: str) -> None:
        assert self.open and self.open[-1][0] == tag, f"</{tag}> closes {self.open[-1:]}"
        self.open.pop()

    def handle_data(self, data: str) -> None:
        if any(tag == "style" for tag, _ in self.open):
            return
        self.words.append(data)
        for _, name in self.open:
            if name is not None:
                self.by_id[name].append(data)

    def text(self, name: str | None = None) -> str:
        return " ".join(" ".join(self.words if name is None else self.by_id[name]).split())

    def count(self, tag: str) -> int:
        return sum(t == tag for t, _ in self.tags)


def _page(report: Report, **kwargs: Any) -> Page:
    """The page, with the rules that apply to each page."""
    text = report_html(report, **kwargs)
    assert text.startswith("<!DOCTYPE html>")
    assert not re.search(r"https?://|\bfile:|@import|url\(", text)
    text.encode("utf-8")
    page = Page(text)
    assert ("html", {"lang": "en"}) in page.tags
    assert page.count("title") == 1 and page.count("h1") == 1
    assert {"script", "link", "iframe", "object"}.isdisjoint(t for t, _ in page.tags)
    for tag, attrs in page.tags:
        assert not any(name.startswith("on") for name in attrs), attrs
        if "src" in attrs:
            assert tag == "img" and str(attrs["src"]).startswith("data:image/")
            assert attrs["alt"]
        if tag == "th":
            assert attrs["scope"] in ("col", "row")
    for link in page.links:
        assert link.startswith("#") and link[1:] in page.ids, link
    return page


# ---------------------------------------------------------------- the factories


def _steps(**states: str) -> tuple[StepResult, ...]:
    return tuple(StepResult(s, states.get(s, PASS), f"why {s}") for s in STEPS)


def _cause(step: str, code: str, text: str = "", severity: str = "fail") -> Cause:
    return Cause(step, severity, code, text or f"text of {code}", "checks")


def _analysis(**changes: Any) -> AnalysisFacts:
    fields: dict[str, Any] = {
        "file": "analysis_2.json",
        "run": 2,
        "origin": "live",
        "analysis_version": "1.9.0",
        "result": "ok",
        "cameras_used": ("a", "b"),
        "shot": {
            "ball_speed_mps": ValueFacts(52.3, 0.2, "measured", "stereo"),
            "hla_deg": ValueFacts(-1.6, 0.62, "estimated", "stereo"),
        },
        "radar": {"ball_speed_mps": ValueFacts(51.6, 0.9, "measured", "radar")},
        "radar_ball_difference": 0.0136,
        "impact_us": 1_003_500.0,
        "launch_us": 1_003_700.0,
        "mic_difference_us": -40.0,
        "duration_ms": 812.0,
        "output_known": True,
    }
    return AnalysisFacts(**(fields | changes))


def _record(number: int, first_failed: str | None = None, **changes: Any) -> RecordTriage:
    """A shot record. ``first_failed``: that step fails, with one cause ``c:<step>``."""
    fields: dict[str, Any] = {
        "number": number,
        "kind": "shot",
        "folder": f"{number:04d}_shot",
        "created_utc": "2026-12-20T19:30:05.000000Z",
        "trigger": "radar",
        "club": "7i",
        "ball": "marked",
        "controller_record": True,
        "cameras": {"a": CameraFacts("a", "ok", 1, 1, ("cam_a_0.png",), (1, 2), 6, 2)},
        "times": Times(
            998_300, 1_005_200, 1_003_540.0, 5_240.0, (999_900,), (1_000_000, 1_001_750)
        ),
        "analysis": _analysis(),
        "steps": _steps(),
    }
    if first_failed is not None:
        fields["steps"] = _steps(**{first_failed: FAIL})
        fields["first_failed"] = first_failed
        fields["causes"] = (_cause(first_failed, f"c:{first_failed}"),)
    return RecordTriage(**(fields | changes))


def _missed(number: int) -> RecordTriage:
    return RecordTriage(
        number,
        "missed",
        f"{number:04d}_missed",
        steps=_steps(trigger=FAIL, **dict.fromkeys(STEPS[1:], NOT_KNOWN)),
        first_failed="trigger",
        causes=(_cause("trigger", "missed", "No sensor started this shot."),),
    )


def _unreadable(number: int) -> RecordTriage:
    return RecordTriage(
        number,
        "shot",
        f"{number:04d}_shot",
        readable=False,
        read_error="shot.json: not JSON",
        steps=_steps(**dict.fromkeys(STEPS, NOT_KNOWN)),
    )


def _session(*records: RecordTriage, **changes: Any) -> SessionTriage:
    fields: dict[str, Any] = {
        "folder": "2026-12-20_193005_first",
        "name": "First day",
        "session_id": "id-1",
        "start_utc": "2026-12-20T19:30:05Z",
        "records": records,
    }
    return SessionTriage(**(fields | changes))


def _conditions(*records: int) -> tuple[Condition, ...]:
    return tuple(
        Condition(i, int(i[0]), f"line {i}", STATES[k % 3], f"value {i}", f"why {i}", records)
        for k, i in enumerate(CONDITION_IDS)
    )


def _report(*sessions: SessionReport, **changes: Any) -> Report:
    fields: dict[str, Any] = {
        "created_utc": "2026-12-24T10:00:00Z",
        "command": "flopshot-triage first",
    }
    return Report(sessions, **(fields | changes))


def _one(*records: RecordTriage, **changes: Any) -> Page:
    return _page(_report(SessionReport(_session(*records, **changes))))


def _rows(page: Page, text: str) -> str:
    """The part of the text of the page from ``text``."""
    words = page.text()
    assert text in words
    return words[words.index(text) :]


# ---------------------------------------------------------------- the head and the sessions


def test_the_head_and_the_facts_of_the_session() -> None:
    session = _session(
        _record(1), mic_distance_m=0.3, partial=2, notes=("Record 9 is bad.",), synthetic=True
    )
    page = _page(_report(SessionReport(session)))
    text = page.text()
    assert text.startswith(DEFAULT_TITLE)
    for part in (
        "Made 2026-12-24T10:00:00Z",
        "flopshot-triage first",
        "First day (synthetic)",
        "id id-1",
        "start 2026-12-20T19:30:05Z",
        "microphone distance 0.3 m",
        "2 records not complete (.partial)",
        "Record 9 is bad.",
        "no proof that a stage is complete",
    ):
        assert part in text
    assert "no proof" not in _one(_record(1)).text()
    assert _page(_report(SessionReport(session)), title="A <b>").text().startswith("A <b> A <b>")


def test_an_empty_report_and_a_session_without_records() -> None:
    assert "The report has no session." in _page(Report(())).text()
    text = _one().text()
    assert "This session has no records." in text
    assert "The conditions were not examined." in text


def test_a_folder_shows_only_its_name() -> None:
    for folder in ("/home/somebody/data/first", "C:\\Users\\somebody\\first\\"):
        text = _one(_record(1), folder=folder).text()
        assert "Folder first;" in text and "somebody" not in text


def test_two_sessions_have_the_table_of_the_set() -> None:
    a = SessionReport(_session(_record(1, "fit"), _record(2, "fit")), _conditions(1))
    b = SessionReport(_session(_record(1), name="Second", synthetic=True), _conditions(1))
    page = _page(_report(a, b, set_conditions=_conditions()))
    assert {"s1", "s2", "s1-r1", "s1-r2", "s2-r1"} <= set(page.ids)
    text = page.text()
    assert "Conditions of stages 3, 4 and 5 for all the sessions" in text
    assert "The set contains a synthetic session." in text
    assert "Fit (2)" in text
    # Two steps with the same count: the table names the two.
    both = SessionReport(_session(_record(1, "fit"), _record(2, "frames"), _record(3)))
    assert "Frames (1), Fit (1)" in _page(_report(both, b)).text()
    # One session: no table of the set.
    assert "for all the sessions" not in _page(_report(a, set_conditions=_conditions())).text()


# ---------------------------------------------------------------- the summary


@pytest.mark.parametrize("step", STEPS)
def test_each_first_failed_step_is_in_the_record_and_in_the_summary(step: str) -> None:
    page = _one(_record(1), _record(7, step))
    title = STEP_TITLES[step]
    record = page.text("s1-r7")
    assert record.startswith(f"Record 7 (shot): first failed step: {title}")
    assert record.count("✗ fail first failed step") == 1
    assert f"text of c:{step}" in record
    assert f"{title} 1 50 % 7" in _rows(page, "Where the records fail")
    assert "All steps pass 1 50 % 1" in page.text()
    assert "Not all" not in page.text()


def test_the_summary_counts_the_records_without_a_known_step() -> None:
    unknown = _record(3, steps=_steps(fit=NOT_KNOWN), analysis=None)
    page = _one(_record(1), _missed(2), unknown, _unreadable(4))
    assert "No step fails, but not all are known 2 50 % 3 4" in page.text()
    assert "Trigger 1 25 % 2" in page.text()


def test_the_causes_are_ranked() -> None:
    more = (_cause("fit", "c:fit"), _cause("output", "c:output"), _cause("output", "c:output"))
    records = [
        _record(1, "exposure", causes=(_cause("exposure", "c:exposure"), *more)),
        _record(2, "exposure", causes=(_cause("exposure", "c:exposure"), more[1])),
        _record(3, "fit", causes=(_cause("fit", "c:fit"), _cause("fit", "w", severity="warning"))),
        _record(4, "exposure"),
    ]
    page = _one(*records)
    table = _rows(page, "Causes over the session").split("Conditions of stages")[0]
    codes = re.findall(r"(\d+) (\d+) \w+ text of (c:\w+|w)", table)
    # The records, the records with the cause at the first failed step, the code. A record that
    # has a code two times counts one time. A warning is not in this table.
    assert codes == [("3", "3", "c:exposure"), ("2", "1", "c:fit"), ("2", "0", "c:output")]
    assert "c:exposure 1 2 4" in table


def test_a_frequent_effect_comes_after_the_causes() -> None:
    """The output refuses the two records because of another fault: it is not the first cause."""
    effect = _cause("output", "c:output")
    records = [
        _record(1, "exposure", causes=(_cause("exposure", "c:exposure"), effect)),
        _record(2, "fit", causes=(_cause("fit", "c:fit"), effect)),
    ]
    table = _rows(_one(*records), "Causes over the session").split("Conditions of stages")[0]
    assert re.findall(r"text of (c:\w+)", table) == ["c:exposure", "c:fit", "c:output"]


@pytest.mark.parametrize("code", ["output:record", "output:practice_swing"])
def test_the_output_accepts_the_values_but_not_the_record(code: str) -> None:
    cause = replace(_cause("output", code), text="The output does not send the record.")
    text = _one(_record(1, "output", causes=(cause,))).text()
    assert "accepts the values. The output does not send the record." in text


# ---------------------------------------------------------------- the conditions


def test_each_condition_has_its_state_as_text() -> None:
    page = _page(_report(SessionReport(_session(_record(1), _record(2)), _conditions(2, 99))))
    text = _rows(page, "Conditions of stages")
    for stage in (3, 4, 5):
        assert f"Stage {stage}" in text
    for c in _conditions():
        sign = {PASS: "✓", FAIL: "✗", NOT_KNOWN: "?"}[c.state]
        # Record 99 is not in the session: a text, not a link (``_page`` examines the links).
        assert f"{c.id} {sign} {STATE_TEXT[c.state]} {c.line} {c.value} {c.text} 2 99" in text
    assert page.links.count("#s1-r2") == 1 + len(CONDITION_IDS)


# ---------------------------------------------------------------- the records


def test_the_values_and_the_times_of_a_record() -> None:
    record = _record(
        1,
        "exposure",
        checks={"frame_a": True, "flashes_in_exposure": False, "new_check": False},
        check_texts={"flashes_in_exposure": "Flash 8 is late."},
        causes=(
            _cause("fit", "flag:few", severity="warning"),
            _cause("exposure", "check:flashes_in_exposure"),
        ),
        analysis=_analysis(notes=("analysis_3.json: not JSON",), flags=("few",)),
    )
    text = _one(record).text("s1-r1")
    for part in (
        "trigger radar; made 2026-12-20T19:30:05.000000Z; club 7i; ball marked",
        "Ball speed (m/s) 52.30 ± 0.20 (measured, stereo) 51.60 ± 0.90 (measured) 1.4 %",
        "-1.60 ± 0.62 (estimated, stereo)",
        "ms from the first flash",
        "Club detection (radar) -1.70",
        "Flashes 0.00 to 1.75",
        "Microphone 5.20",
        "Impact, from the microphone 3.54",
        "Impact, from the images 3.50",
        "Launch 3.70",
        "Club detection 5.24 ms before the impact.",
        "analysis_2.json : result ok, run 2, origin live, analysis version 1.9.0, duration 812 ms",
        "OpenGolfSim output: accepts the values.",
        "analysis_3.json: not JSON",
        "Quality flags: few.",
        "flashes_in_exposure : Flash 8 is late.",
        "new_check : no text",
        "6 ball images in the analysis",
    ):
        assert part in text, part
    assert "Spin rate" not in text
    # The failure is before the warning.
    assert text.index("text of check:flashes") < text.index("text of flag:few")


@pytest.mark.parametrize(
    ("times", "reference"),
    [
        (Times(10, 20, None, None, (30,), (40,)), "the first flash"),
        (Times(10, 20, None, None, (30,)), "the first camera trigger"),
        (Times(10, 20), "the club detection"),
        (Times(None, 20), "the microphone time"),
    ],
)
def test_the_reference_of_the_times(times: Times, reference: str) -> None:
    assert f"ms from {reference}" in _one(_record(1, times=times)).text()


def test_a_record_without_an_analysis_and_without_times() -> None:
    text = _one(_record(1, analysis=None, times=Times(), cameras={})).text("s1-r1")
    assert "No analysis result file of this record can be used." in text
    assert "No time is known." in text
    assert "No images of this record in the report." in text


def test_a_failed_analysis_and_an_output_that_refuses() -> None:
    a = _analysis(result="failed", error="No ball.", shot={}, radar={}, output_error="no speed")
    text = _one(_record(1, "fit", analysis=a)).text("s1-r1")
    assert "Error of the analysis: No ball." in text and "No ball.." not in text
    assert "The analysis result has no value." in text
    assert "refuses the result: no speed." in text
    text = _one(_record(1, analysis=_analysis(output_known=False))).text("s1-r1")
    assert "the rule of the output was not applied" in text


def test_a_missed_record_and_a_record_that_cannot_be_read() -> None:
    page = _one(_missed(1), _unreadable(2))
    assert "Record 1 (missed shot): first failed step: Trigger" in page.text("s1-r1")
    assert "No sensor started this shot." in page.text("s1-r1")
    text = page.text("s1-r2")
    assert "the record cannot be read" in text and "shot.json: not JSON" in text
    assert "1 cannot be read" in page.text()


def test_only_a_record_with_all_steps_good_is_folded() -> None:
    page = _one(_record(1), _record(2, "fit"), _record(3, steps=_steps(fit=NOT_KNOWN)))
    tags = {a["id"]: t for t, a in page.tags if "id" in a}
    assert (tags["s1-r1"], tags["s1-r2"], tags["s1-r3"]) == ("details", "article", "article")


def test_a_record_with_a_problem_of_an_image_file_is_not_folded() -> None:
    warning = _cause("frames", "frame_file:a", "The file is not an image.", "warning")
    other = _cause("trigger", "mic_trigger", severity="warning")
    page = _one(_record(1, causes=(warning,)), _record(2, causes=(other,)))
    tags = {a["id"]: t for t, a in page.tags if "id" in a}
    assert (tags["s1-r1"], tags["s1-r2"]) == ("article", "details")
    text = page.text("s1-r1")
    assert text.startswith("Record 1 (shot): all steps pass, but an image file has a problem")
    assert "The file is not an image." in text


def test_a_record_without_its_radar_file_is_not_folded() -> None:
    radar = _cause("frames", "radar_file", "radar.npy is not in the record folder.", "warning")
    image = _cause("frames", "frame_file:a", "The file is not an image.", "warning")
    page = _one(_record(1, causes=(radar,)), _record(2, causes=(image, radar)), _record(3))
    tags = {a["id"]: t for t, a in page.tags if "id" in a}
    assert (tags["s1-r1"], tags["s1-r2"], tags["s1-r3"]) == ("article", "article", "details")
    text = page.text("s1-r1")
    assert text.startswith("Record 1 (shot): all steps pass, but the radar file is missing")
    assert "radar.npy is not in the record folder." in text
    assert "but an image file has a problem and the radar file is missing" in page.text("s1-r2")


def test_two_records_with_the_same_number() -> None:
    thumbs = {4: (Thumb("a", 0, "cam_a_0.png", URI, 320, 200, 0.25),)}
    session = _session(_record(4, "fit"), _missed(4))
    page = _page(_report(SessionReport(session, _conditions(4), thumbs)))
    assert {"s1-r4", "s1-r4-2"} <= set(page.ids)
    assert "#s1-r4-2" in page.links
    assert page.count("img") == 1


def test_the_images() -> None:
    thumbs = (
        Thumb("a", 0, "cam_a_0.png", URI, 320, 200, 0.25, (), "Six balls.", 61.7, 0.046),
        Thumb("b", 0, "cam_b_0.png", "", 0, 0, 0.0, (), "The image file is missing."),
        Thumb("b", 1, "cam_b_1.png", "https" + "://example.org/x.jpg", 1, 1, 1.0),
    )
    page = _page(_report(SessionReport(_session(_record(1, "fit")), (), {1: thumbs})))
    images = [a for t, a in page.tags if t == "img"]
    assert images == [
        {"src": URI, "width": "320", "height": "200", "alt": "Camera A, frame 0. Six balls."}
    ]
    text = page.text("s1-r1")
    assert "Mean level 62 of 255, 4.6 % saturated." in text
    assert text.count("No image") == 2 and "The image file is missing." in text
    # The legend of the marks is one time in the report.
    assert page.text().count("circle with a cross") == 1


class _Folded(HTMLParser):
    """The text that a print shows: not the part of ``<details>`` after its summary."""

    def __init__(self, text: str) -> None:
        super().__init__(convert_charrefs=True)
        self.depth, self.words = 0, ""
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.depth += tag == "details"

    def handle_endtag(self, tag: str) -> None:
        self.depth -= tag == "details"

    def handle_data(self, data: str) -> None:
        self.words += data if self.depth == 0 else ""


def test_the_source_of_the_marks_is_not_in_a_folded_part() -> None:
    thumbs = {1: (Thumb("a", 0, "cam_a_0.png", URI, 320, 200, 0.25),)}
    session = _session(_record(1, "fit"))
    text = _Folded(report_html(_report(SessionReport(session, (), thumbs)))).words
    assert MARKS_NOTE in text and "new run of the detector" in MARKS_NOTE
    assert text.index(MARKS_NOTE) < text.index("Record 1 (shot)")
    for kind in KIND_TEXT.values():
        assert kind in text
    # Without images there are no marks to explain.
    assert MARKS_NOTE not in report_html(_report(SessionReport(session)))


def test_a_long_word_does_not_make_the_page_wider() -> None:
    html = report_html(_report())
    root = html[html.index(".viz-root { background") :]
    assert "overflow-wrap: break-word" in root[: root.index("}")]


# ---------------------------------------------------------------- the texts of the files


def test_each_text_of_a_file_is_escaped() -> None:
    record = _record(
        1,
        "fit",
        created_utc=BAD,
        folder=BAD,
        trigger=BAD,
        verdict=BAD,
        club=BAD,
        ball=BAD,
        radar_status=BAD,
        checks={BAD: False},
        check_texts={BAD: BAD},
        cameras={BAD: CameraFacts(BAD, BAD, text=BAD)},
        steps=tuple(StepResult(s, FAIL, BAD) for s in STEPS),
        causes=(Cause("fit", "fail", BAD, BAD, BAD), Cause(BAD, BAD, BAD, BAD, BAD)),
        analysis=_analysis(
            file=BAD,
            origin=BAD,
            analysis_version=BAD,
            result=BAD,
            error=BAD,
            cameras_used=(BAD,),
            shot={"ball_speed_mps": ValueFacts(1.0, None, BAD, BAD)},
            calibration_id=BAD,
            session_calibration_id=BAD,
            flags=(BAD,),
            notes=(BAD,),
            output_error=BAD,
        ),
    )
    session = _session(
        record,
        replace(_unreadable(2), read_error=BAD),
        folder=BAD,
        name=BAD,
        session_id=BAD,
        start_utc=BAD,
        end_utc=BAD,
        notes=(BAD,),
    )
    conditions = (Condition(BAD, 3, BAD, BAD, BAD, BAD, (1,)),)
    thumbs = {1: (Thumb("a", 0, BAD, URI, 1, 1, 1.0, (), BAD), Thumb(BAD, 0, BAD, BAD, 1, 1, 1.0))}
    report = _report(
        SessionReport(session, conditions, thumbs),
        SessionReport(session),
        set_conditions=conditions,
        created_utc=BAD,
        command=BAD,
    )
    page = _page(report, title=BAD)  # no script element, no event attribute
    assert "<script" not in report_html(report, title=BAD)
    assert page.text().count("<script>alert('x')</script>") > 40


def test_characters_that_a_page_cannot_have() -> None:
    text = _one(_record(1, club="7i\x00\x1b\ud800", ball="7 fer é")).text()
    assert "club 7i\ufffd\ufffd\ufffd;" in text and "ball 7 fer é" in text


def test_a_number_that_is_not_finite() -> None:
    a = _analysis(radar_ball_difference=math.nan, duration_ms=math.inf, impact_us=math.nan)
    text = _one(_record(1, analysis=a)).text("s1-r1")
    assert "nan" not in text and "inf" not in text


def test_a_number_that_is_too_large() -> None:
    """A whole number of 401 digits: a float cannot have it."""
    huge = 10**400
    times = Times(huge, huge, None, None, (huge,), (1, huge))
    a = _analysis(run=huge, duration_ms=huge)
    text = _one(_record(1, times=times, analysis=a)).text("s1-r1")
    assert "Flashes 0.00 to -" in text and "Microphone -" in text


def test_the_same_report_gives_the_same_page() -> None:
    def make() -> str:
        session = _session(_record(1), _record(2, "fit"), _missed(3), _unreadable(4))
        return report_html(_report(SessionReport(session, _conditions(2))))

    assert make() == make()
