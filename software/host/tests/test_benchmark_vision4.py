"""The benchmark of Vision 4 (task V4-T7, issue #89; vision-design.md section 12.5.2).

- The two readings of "inside the targets", the one-camera rule and the causes of a shot.
- The check of the targets of the two parts (``ci``: rules 1 to 3; ``full``: the "Complete
  when"), with shots made by hand.
- The tables of the report (by set, ball speed, tee position) and the CSV file of the shots.
- ``shot_of`` with the rows of ``benchmark.compare``.
- Issue #231: the column ``ambiguous_reasons`` of ``shots.csv`` (and a file without it), the
  class of the reasons of a shot, the table "the flash count is a cause" and rule 3 of the
  check of the ``full`` part.
- Issue #416: the scene sets (the sets with the objects of a real swing) and the profiles of each
  set in the plan, the check, the command and the report; the time of each shot.
- The command on a small run (``--size ci``, one shot for each session, two processes): the data
  tables, the report made again from the tables, the check.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from flopshot.analysis.types import StatusCause
from flopshot.benchmark import vision4
from flopshot.benchmark import vision4_cli as cli
from flopshot.benchmark.compare import RecordOutcome, compare_record
from flopshot.benchmark.interface import (
    BallPositions,
    Quality,
    QualityFlag,
    Result,
    ShotValue,
    ambiguous_reasons,
)
from flopshot.benchmark.vision4 import (
    ALL_FULL,
    KEYS,
    MILESTONE_SETS,
    Shot,
    Value,
    cause_names,
    cell_rows,
    check,
    count_cause_rows,
    image_cause_rows,
    markdown,
    part_counts,
    profiles_of,
    read_shots_csv,
    shot_of,
    shots_csv,
    speed_rows,
    status_rows,
    tee_rows,
)


def _shot(
    *,
    profile: str = "study",
    d: float = 0.5,
    set_name: str = "full-driver",
    record: int = 1,
    two: bool = True,
    cameras: str | None = None,
    status: str = "measured",
    errors: tuple[float, float, float] = (0.1, 0.05, 0.05),
    speed: float = 55.0,
    tee: tuple[float, float] = (0.0, 0.0),
    causes: str = "",
    flags: str = "",
    sigma: float = 0.01,
    reasons: str | None = "",
    ms: int | None = None,
) -> Shot:
    truths = {"ball_speed_mps": speed, "vla_deg": 12.0, "hla_deg": 1.0}
    values = {
        k: Value(truths[k], truths[k] + 0.0, sigma, status, e)
        for k, e in zip(KEYS, errors, strict=True)
    }
    return Shot(
        profile=profile,
        distance_m=d,
        set_name=set_name,
        session=f"s-{set_name}-{profile}-{d}",
        record=record,
        club="DR",
        seed=7,
        tee_x_m=tee[0],
        tee_y_m=tee[1],
        cameras=("a+b" if two else "a") if cameras is None else cameras,
        two_cameras=two,
        result="ok",
        flags=flags,
        causes=causes,
        analysis_error="",
        values=values,
        reasons=reasons,
        analysis_ms=ms,
    )


# ---------------------------------------------------------------- readings and causes


def test_the_two_readings_and_the_one_camera_rule() -> None:
    good = _shot()
    assert good.all_a and good.all_b and good.cause() == ""
    est = _shot(status="estimated", causes="few_ball_images")
    assert est.all_a and not est.all_b
    assert est.cause() == "estimated: few_ball_images"
    # A flag that only lowers the confidence is not a cause when the result gives causes.
    est = _shot(status="estimated", causes="few_ball_images", flags="few_ball_images saturated")
    assert est.cause() == "estimated: few_ball_images"
    assert _shot(status="estimated", flags="rival").cause() == "estimated: rival"
    # A result from one camera does not count in either reading, also with measured values.
    one = _shot(two=False)
    assert not one.all_a and not one.all_b and one.cause() == "one camera"
    none = _shot(two=False, cameras="")
    assert none.source == "no result" and none.cause() == "no result"
    # "No result" comes from the result and the values, not only from cameras_used: a failed
    # result that names one camera and has no values (review of pull request #229, F5).
    failed = replace(_shot(two=False), result="failed", values={k: Value() for k in KEYS})
    assert failed.source == "no result" and failed.cause() == "no result"
    novalue = replace(_shot(two=False), values={k: Value() for k in KEYS})
    assert novalue.source == "no result"
    # The limits: the error must be less than the limit (1 % and 0.5 degrees).
    edge = _shot(errors=(1.0, 0.0, 0.0))
    assert not edge.inside_a("ball_speed_mps") and edge.inside_a("vla_deg")
    assert edge.measured_outside("ball_speed_mps") and edge.cause() == "outside the limit"
    assert not _shot(errors=(0.0, -0.5, 0.0)).all_a
    assert _shot(errors=(-0.99, -0.49, 0.49)).all_b
    # An estimated value outside its limit is not a fault of rule 1.
    assert not _shot(status="estimated", errors=(2.0, 0.0, 0.0)).measured_outside("ball_speed_mps")


def test_the_cause_names_an_uncertainty_above_the_measured_limit() -> None:
    # HLA uncertainty 0.3 degrees: more than the measured limit 0.25 degrees (section 10.2).
    s = _shot(status="estimated", sigma=0.3)
    # The speed limit is 0.5 % of the value: 0.3 m/s of 55 m/s is 0.55 %.
    assert s.sigma_names() == "sigma_speed sigma_VLA sigma_HLA"
    assert s.cause() == "estimated: sigma_speed sigma_VLA sigma_HLA"
    assert _shot(status="estimated", sigma=0.26, speed=60.0).sigma_names() == "sigma_VLA sigma_HLA"
    assert _shot(status="estimated", sigma=0.01).cause() == "estimated, no cause given"


def test_the_cause_names_only_the_causes_of_the_three_values() -> None:
    # Issue #231: ``few_ball_images`` can limit the launch time only (the values do not depend
    # on the flash numbers). It is then not a cause of a value of the report.
    from types import SimpleNamespace

    from flopshot.analysis.types import StatusCause
    from flopshot.benchmark.vision4 import cause_names

    def result(*causes):
        return SimpleNamespace(quality=SimpleNamespace(causes=causes))

    launch = StatusCause("few_ball_images", ("launch_us",), "estimated", "")
    ball = StatusCause(
        "few_ball_images", ("ball_speed_mps", "vla_deg", "launch_us"), "estimated", ""
    )
    hla = StatusCause("one_camera", ("hla_deg",), "estimated", "")
    assert cause_names(result(launch)) == ""
    assert cause_names(result(launch, hla)) == "one_camera"
    assert cause_names(result(ball, hla)) == "few_ball_images one_camera"


def test_the_causes_are_only_the_causes_of_the_three_ball_values() -> None:
    # F6 of the review of pull request #229: a cause of the club speed is not a cause of a
    # ball value. In a CSV file of an earlier run: by the names that only the club has.
    s = _shot(status="estimated", causes="few_ball_images few_club_images")
    assert s.cause() == "estimated: few_ball_images"
    assert _shot(status="estimated", causes="club_no_ball_at_rest").cause() == (
        "estimated, no cause given"
    )
    # From a result: by the keys of each cause.
    causes = (
        StatusCause("few_ball_images", ("ball_speed_mps", "vla_deg", "hla_deg"), "estimated"),
        StatusCause("one_camera", ("club_speed_mps",), "estimated"),
        StatusCause("radar_disagrees", ("ball_speed_mps", "launch_us"), "estimated"),
        StatusCause("few_club_images", ("club_speed_mps",), "none"),
    )
    result = SimpleNamespace(quality=SimpleNamespace(causes=causes))
    assert cause_names(result) == "few_ball_images radar_disagrees"


def _no_speed(**kw) -> Shot:
    """A shot of the two cameras whose flash spacing is ambiguous (issue #415): no ball speed,
    correct ``measured`` angles."""
    s = _shot(**({"causes": "spacing_ambiguous", "reasons": "spacing"} | kw))
    truth = s.value("ball_speed_mps").truth
    return replace(s, values={**s.values, "ball_speed_mps": Value(truth=truth)})


def test_a_shot_of_the_two_cameras_without_a_ball_speed_names_the_value_and_the_causes() -> None:
    s = _no_speed()
    assert s.source == "two cameras" and s.inside_b("vla_deg") and s.inside_b("hla_deg")
    assert not s.all_a and not s.all_b
    assert s.cause() == "no ball speed: spacing_ambiguous"
    two = _no_speed(causes="spacing_ambiguous few_ball_images few_club_images")
    assert two.cause() == "no ball speed: spacing_ambiguous few_ball_images"
    assert _no_speed(causes="", reasons="").cause() == "no ball speed"
    # Each value that is not there has its name; without the three values: "no value".
    angles = replace(s, values={"ball_speed_mps": s.value("ball_speed_mps")})
    assert replace(angles, causes="").cause() == "no value"
    assert angles.cause() == "no value: spacing_ambiguous"
    vla = replace(s, values={**s.values, "vla_deg": Value()}, causes="one")
    assert vla.cause() == "no ball speed, VLA: one"


def test_the_report_shows_the_shots_without_a_ball_speed() -> None:
    shots = [
        _shot(set_name="full-irons"),
        _no_speed(set_name="full-irons", record=2),
        _no_speed(set_name="two-images"),
        _no_speed(set_name="two-images", record=2),
    ]
    assert vision4.cause_rows(shots) == [("study", 0.5, "no ball speed: spacing_ambiguous", 1)]
    assert vision4.scene_cause_rows(shots) == [
        ("study", 0.5, "two-images", "no ball speed: spacing_ambiguous", 2)
    ]
    rows = {r.group: r for r in cell_rows(shots)}
    irons, two = rows["full-irons"], rows["two-images"]
    assert (irons.two_cameras, irons.inside_a, irons.inside_b) == (2, 1, 1)
    assert (two.two_cameras, two.no_result, two.inside_a, two.inside_b) == (2, 0, 0, 0)
    assert two.inside_b_key == {"ball_speed_mps": 0, "vla_deg": 2, "hla_deg": 2}
    parts = _sections(markdown(shots, {"part": "ci"}, data_folder="data"))
    assert "| `study` | 0.5 m | no ball speed: spacing_ambiguous | 1 |" in parts["6"]
    assert "| `study` | 0.5 m | `two-images` | no ball speed: spacing_ambiguous | 2 |" in parts["7"]
    # The legend: the text, the cause with its reason, and the reason ``spacing``.
    assert '"no ball speed: <names>" (also "no VLA", "no HLA"): a result from the two' in parts["6"]
    assert "whose flash spacing is ambiguous gives no ball speed" in parts["6"]
    assert "the reason `spacing` of the fit" in parts["6"]


# ---------------------------------------------------------------- the check


@pytest.fixture
def two_scene_sets(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plan with the scene sets ``club-cover`` and ``two-images`` only, each at ``PROFILES``:
    the numbers of a test do not change when the plan gets one more scene set."""
    scene = ("club-cover", "two-images")
    monkeypatch.setattr(vision4, "SCENE_SETS", scene)
    monkeypatch.setattr(vision4, "SET_PROFILES", {})
    others = {"ci": MILESTONE_SETS, "full": MILESTONE_SETS + vision4.DIFFICULT_SETS}
    parts = {n: replace(p, sets=others[n] + scene) for n, p in vision4.PARTS.items()}
    monkeypatch.setattr(vision4, "PARTS", parts)


def _scene_shots(part: str = "ci", **kw) -> list[Shot]:
    """The shots of the scene sets of a part, at the profiles of each set."""
    return [
        _shot(profile=profile, d=d, set_name=name, record=i + 1, **kw)
        for name in vision4.SCENE_SETS
        for profile in profiles_of(name)
        for d in (0.5, 0.7)
        for i in range(part_counts(part)[name])
    ]


def _ci_shots(bad_a: int = 0, bad_b: int = 0) -> list[Shot]:
    """All the shots of the part ``ci``: the 48 shots of the sets of full swings first."""
    out = []
    for profile in ("study", "study-7"):
        for d in (0.5, 0.7):
            for name in MILESTONE_SETS:
                for rec in (1, 2):
                    out.append(_shot(profile=profile, d=d, set_name=name, record=rec))
    assert len(out) == 48
    for i in range(bad_a):
        out[i] = replace(out[i], two_cameras=False, cameras="a")
    for i in range(bad_a, bad_a + bad_b):
        out[i] = replace(
            out[i], values={k: replace(v, status="estimated") for k, v in out[i].values.items()}
        )
    return out + _scene_shots()


def test_the_check_of_the_small_part(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vision4, "CI_MEASURED_MIN", 40)
    lines = check(_ci_shots(), "ci")
    assert [line.rule for line in lines] == ["0", "1", "2", "3"] and all(line.ok for line in lines)
    assert lines[0].text == "the shots of the part: 68 of 68"
    # Rule 2: "95 of 100" of 48 shots is 46: 2 shots outside pass, 3 fail.
    assert check(_ci_shots(bad_a=2), "ci")[2].ok
    lines = check(_ci_shots(bad_a=3), "ci")
    assert not lines[2].ok and "45 of 48" in lines[2].text and "46 required" in lines[2].text
    # Rule 3: reading (b) must be CI_MEASURED_MIN or more.
    assert check(_ci_shots(bad_b=8), "ci")[3].ok
    lines = check(_ci_shots(bad_b=9), "ci")
    assert lines[2].ok and not lines[3].ok and "39 of 48" in lines[3].text
    # Rule 1: one measured value outside its limit fails, whatever the counts.
    shots = _ci_shots()
    shots[5] = replace(
        shots[5], values={**shots[5].values, "hla_deg": Value(1.0, 1.6, 0.1, "measured", 0.6)}
    )
    lines = check(shots, "ci")
    assert not lines[1].ok and "HLA" in lines[1].text and lines[2].ok
    # No shots: the check fails.
    assert not all(line.ok for line in check([], "ci"))
    with pytest.raises(ValueError):
        check(shots, "other")


def test_the_check_requires_each_set_profile_distance_and_shot_of_the_part() -> None:
    # F8 of the review of pull request #229.
    shots = _ci_shots()
    # The distance of a shot comes from its truth: a rounding error of the floating point
    # numbers is not a missing cell.
    near = [replace(s, distance_m=s.distance_m + 1e-12) for s in shots]
    assert all(line.ok for line in check(near, "ci")[:3])
    # A missing set: rule 0 fails, and rule 2 counts the 48 shots of the part.
    no_wedges = [s for s in shots if s.set_name != "full-wedges"]
    lines = check(no_wedges, "ci")
    assert not lines[0].ok and "full-wedges: 0 of 2 shots" in lines[0].text
    assert "40 of 48" in lines[2].text and "46 required" in lines[2].text
    # A missing shot.
    lines = check(shots[1:], "ci")
    assert not lines[0].ok and "67 of 68" in lines[0].text and "1 of 2 shots" in lines[0].text
    # A missing profile.
    assert not check([s for s in shots if s.profile == "study"], "ci")[0].ok
    # A shot that is not in the part (another set).
    extra = [*shots, _shot(set_name="difficult-glare")]
    lines = check(extra, "ci")
    assert not lines[0].ok and "not in the part" in lines[0].text


def test_only_rule_0_counts_the_scene_sets() -> None:
    # Issue #416: bad numbers of the scene sets are a result of the report, not a fault of the
    # other rules. Measured values outside the limits, and no result at all:
    for part, shots in (("ci", _ci_shots()), ("full", _full_shots())):
        good = [s for s in shots if s.set_name not in vision4.SCENE_SETS]
        for bad in (
            _scene_shots(part, errors=(9.0, 3.0, 3.0)),
            _scene_shots(part, two=False, cameras="", status="none"),
            _scene_shots(part, status="estimated", causes="few_ball_images", reasons="rival"),
        ):
            lines = check([*good, *bad], part)
            assert [x.text for x in lines] == [x.text for x in check(shots, part)]
            assert all(x.ok for x in lines)
        # Good scene sets do not replace shots of the sets of full swings.
        lines = check([*_scene_shots(part)], part)
        assert not any(x.ok for x in lines if x.rule in "0123")
        # Rule 0 needs each shot of the scene sets.
        lines = check(good, part)
        assert [x.rule for x in lines if not x.ok] == ["0"]
        assert "study 0.50 m club-cover: 0 of" in lines[0].text


@pytest.mark.usefixtures("two_scene_sets")
def test_a_set_has_its_own_profiles_in_the_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    # Issue #416: a scene set can use other profiles than ``PROFILES``.
    monkeypatch.setattr(vision4, "SET_PROFILES", {"club-cover": ("measured",)})
    assert profiles_of("club-cover") == ("measured",)
    assert profiles_of("two-images") == profiles_of("full-driver") == ("study", "study-7")
    shots = _ci_shots()
    assert {s.profile for s in shots if s.set_name == "club-cover"} == {"measured"}
    lines = check(shots, "ci")
    assert all(x.ok for x in lines) and lines[0].text == "the shots of the part: 60 of 60"
    # The set at a profile of the other sets is not in the part; its own profile is missing.
    moved = [replace(s, profile="study") if s.profile == "measured" else s for s in shots]
    line = check(moved, "ci")[0]
    assert not line.ok
    assert "measured 0.50 m club-cover: 0 of 2 shots" in line.text
    assert "study 0.50 m club-cover: not in the part" in line.text
    # The jobs of the command: ``--profile`` limits the profiles of each set.
    sets = ["full-driver", "club-cover"]
    own = {"full-driver": ["study", "study-7"], "club-cover": ["measured"]}
    assert cli.plan_profiles(sets, None) == own
    assert cli.plan_profiles(sets, ["study-7", "measured"]) == {
        "full-driver": ["study-7"],
        "club-cover": ["measured"],
    }
    assert cli.plan_profiles(sets, ["study"]) == {"full-driver": ["study"]}
    assert cli.plan_profiles(sets, ["default"]) == {}
    # A measurement by hand with a profile that the plan does not use.
    assert cli.plan_profiles(sets, ["measured"], True) == {s: ["measured"] for s in sets}
    # The order of the report: the profiles of ``PROFILES`` first.
    assert vision4.profile_order(["measured", "study-7", "default", "study"]) == [
        "study",
        "study-7",
        "default",
        "measured",
    ]


def _full_shots(bad: dict[tuple[str, float, str], int] | None = None) -> list[Shot]:
    """All the shots of the part ``full``; ``bad``: the number of ``estimated`` shots of a set,
    profile and distance."""
    bad = bad or {}
    out = []
    for profile in vision4.profile_order(p for n in part_counts("full") for p in profiles_of(n)):
        for d in (0.5, 0.7):
            for name, n in part_counts("full").items():
                if profile not in profiles_of(name):
                    continue
                k = bad.get((profile, d, name), 0)
                out += [
                    _shot(
                        profile=profile,
                        d=d,
                        set_name=name,
                        record=i + 1,
                        status="estimated" if i < k else "measured",
                    )
                    for i in range(n)
                ]
    return out


def test_the_check_of_the_full_run_is_the_complete_when() -> None:
    lines = check(_full_shots({("study", 0.7, "full-irons"): 5}), "full")
    # Rule 0, rule 1, one line of rule 2 for each of the 24 cells and one line of rule 3 for
    # each of the 12 cells at 0.5 m.
    assert [line.rule for line in lines] == ["0", "1"] + ["2"] * 24 + ["3"] * 12 + ["4"] * 12
    assert all(line.ok for line in lines)
    assert lines[0].text == "the shots of the part: 4000 of 4000"
    irons = next(line for line in lines if "study 0.70 m full-irons" in line.text)
    assert "reading (b) 95 of 100, 95 required (reading (a) 100)" in irons.text
    lines = check(_full_shots({("study", 0.7, "full-irons"): 6}), "full")
    assert [line.text for line in lines if not line.ok] == [
        "study 0.70 m full-irons: reading (b) 94 of 100, 95 required (reading (a) 100)"
    ]
    # A difficult set is reported, not checked by rule 2.
    assert all(
        line.ok for line in check(_full_shots({("study", 0.5, "difficult-out"): 50}), "full")
    )
    # A missing cell fails rule 0 and its line of rule 2.
    shots = [
        s
        for s in _full_shots()
        if not (s.profile == "study-7" and s.distance_m == 0.5 and s.set_name == "tee-offset")
    ]
    lines = check(shots, "full")
    assert not lines[0].ok and "study-7 0.50 m tee-offset: 0 of 100 shots" in lines[0].text
    assert [line.text for line in lines[2:] if not line.ok] == [
        "study-7 0.50 m tee-offset: reading (b) 0 of 100, 95 required (reading (a) 0)",
        "study-7 0.50 m tee-offset: no shots",
    ]


# ---------------------------------------------------------------- the flash count (issue #231)


def _failed(reasons: str | None, **kw) -> Shot:
    """A shot of the two cameras with correct ``estimated`` values and the cause
    ``few_ball_images``."""
    return _shot(status="estimated", causes="few_ball_images", reasons=reasons, **kw)


def test_the_class_of_the_reasons_of_a_failed_shot() -> None:
    # The owner decision of 13 December 2026 (issue #231): only ``rival`` alone is "the flash
    # count is a cause".
    assert _failed("rival").reason_class() == "rival" and _failed("rival").count_cause
    for reasons, name in (
        ("rival unused-on-path", "unused-on-path"),
        ("unused-on-path", "unused-on-path"),
        ("unused-on-path launch-at-flash", "unused-on-path"),
        ("rival launch-at-flash", "launch-at-flash"),
        ("launch-at-flash", "launch-at-flash"),
        ("rival no-line", "other"),
        ("search-limit", "other"),
        ("", "other"),
        (None, "not known"),
    ):
        s = _failed(reasons)
        assert s.reason_class() == name and not s.count_cause, reasons
    # Issue #415: ``spacing`` of the fit is not removed, thus only ``rival`` alone is counted.
    for reasons, name in (("rival", "rival"), ("rival spacing", "other"), ("spacing", "other")):
        s = _no_speed(causes="spacing_ambiguous few_ball_images", reasons=reasons)
        assert s.reason_class() == name and s.count_cause == (name == "rival"), reasons
    assert _no_speed().reason_class() == ""
    # A shot that is inside by reading (b), a shot of one camera, and a failed shot with
    # another cause only (the rival assignments agree: ``few_ball_images`` is not a cause of
    # the three values) are not in the count.
    assert _shot(reasons="rival", causes="few_ball_images").reason_class() == ""
    assert _failed("rival", two=False).reason_class() == ""
    other = _shot(status="estimated", causes="radius_contradiction", reasons="rival")
    assert other.reason_class() == "" and not other.count_cause
    # A shot outside the limits with the cause counts as a shot with estimated values.
    assert _failed("rival", errors=(2.0, 0.05, 0.05)).count_cause


def _with_reasons(cell: tuple[str, float, str], reasons: list[str | None]) -> list[Shot]:
    """All the shots of the part ``full``; the first shots of ``cell`` are failed shots with
    these reasons."""
    out = []
    for s in _full_shots():
        if (s.profile, s.distance_m, s.set_name) == cell and s.record <= len(reasons):
            s = _failed(
                reasons[s.record - 1], profile=s.profile, d=s.distance_m, set_name=s.set_name,
                record=s.record,
            )  # fmt: skip
        out.append(s)
    return out


def test_the_table_of_the_flash_count_as_a_cause() -> None:
    cell = ("study-7", 0.5, "full-wedges")
    shots = _with_reasons(
        cell,
        ["rival", "rival", "rival unused-on-path", "launch-at-flash", "rival launch-at-flash"]
        + ["no-line"],
    )
    rows = count_cause_rows(shots)
    # One row for each of the 24 cells of the sets of full swings; no difficult set.
    assert len(rows) == 24 and {r.set_name for r in rows} == set(MILESTONE_SETS)
    row = next(r for r in rows if (r.profile, r.distance_m, r.set_name) == cell)
    assert (row.shots, row.few_ball_images, row.rival, row.allowed) == (100, 6, 2, 2)
    assert (row.unused_on_path, row.launch_at_flash, row.other, row.not_known) == (1, 2, 1, 0)
    assert all(r.few_ball_images == 0 for r in rows if r is not row)
    text = markdown(shots, {"part": "full"}, data_folder="data")
    assert (
        "| Profile | D | Set | Shots | Failed, `few_ball_images` | `rival` only | "
        "`unused-on-path` | `launch-at-flash` | Other | Reasons not known | Rule |"
    ) in text
    assert "| `study-7` | 0.5 m | `full-wedges` | 100 | 6 | 2 | 1 | 2 | 1 | 0 | pass |" in text
    # A row at 0.7 m is in the table and not in the rule.
    assert "| `study-7` | 0.7 m | `full-wedges` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |" in text
    assert "has no column `ambiguous_reasons`" not in text


def test_the_check_of_the_flash_count_of_the_full_run() -> None:
    cell = ("study", 0.5, "full-wedges")
    name = "study 0.50 m full-wedges"
    # 2 of 100 shots pass, 3 of 100 fail (the "Complete when" of issue #231). The cell stays
    # inside rule 2 (95 of 100).
    lines = check(_with_reasons(cell, ["rival", "rival"]), "full")
    assert all(line.ok for line in lines)
    line = next(x for x in lines if x.rule == "3" and name in x.text)
    assert line.text == f"{name}: the flash count is a cause in 2 of 100 shots, 2 permitted"
    lines = check(_with_reasons(cell, ["rival", "rival", "rival"]), "full")
    assert [x.text for x in lines if not x.ok] == [
        f"{name}: the flash count is a cause in 3 of 100 shots, 2 permitted"
    ]
    # The other reasons are not in the count: 5 such shots pass rule 3.
    lines = check(
        _with_reasons(
            cell,
            ["rival unused-on-path", "unused-on-path", "rival launch-at-flash", "launch-at-flash"]
            + ["rival no-line"],
        ),
        "full",
    )
    assert all(line.ok for line in lines)
    # The rule is for 0.5 m: 3 such shots in a cell at 0.7 m do not fail it.
    # (Rule 4 of issue #241 counts them at 0.7 m.)
    lines = check(_with_reasons(("study", 0.7, "full-wedges"), ["rival"] * 3), "full")
    assert all(line.ok for line in lines if line.rule != "4") and not any(
        "0.70 m" in x.text for x in lines if x.rule == "3"
    )
    assert [x.rule for x in lines if not x.ok] == ["4"]
    # One number of shots for "2 of 100" in the check and in the table (review of pull request
    # #264, F2): a cell with 40 shots permits 0, and the text gives the real count.
    cut = [
        s
        for s in _with_reasons(cell, ["rival", "rival"])
        if (s.profile, s.distance_m, s.set_name) != cell or s.record <= 40
    ]
    lines = check(cut, "full")
    line = next(x for x in lines if x.rule == "3" and name in x.text)
    assert not line.ok
    assert line.text == f"{name}: the flash count is a cause in 2 of 40 shots, 0 permitted"
    assert not lines[0].ok  # rule 0: the cell is not complete
    report = markdown(cut, {"part": "full"}, data_folder="data")
    assert "| `study` | 0.5 m | `full-wedges` | 40 | 2 | 2 | 0 | 0 | 0 | 0 | fail |" in report
    assert (
        'The flash count as a cause (issue #231, section 6): 11 of 12 rows at 0.5 m obey "2 of '
        '100 or fewer" (the largest count of a row: 2).'
    ) in report
    # The ``ci`` part has no rule for the flash count (2 shots for each cell).
    assert "3" in [x.rule for x in check(_ci_shots(), "ci")]  # its rule 3 is reading (b)
    assert not any("flash count" in x.text for x in check(_ci_shots(), "ci"))


def _with_causes(cell: tuple[str, float, str], causes: list[str], **kw) -> list[Shot]:
    """All the shots of the part ``full``; the first shots of ``cell`` are shots of the two
    cameras with correct ``estimated`` values and these causes."""
    out = []
    for s in _full_shots():
        if (s.profile, s.distance_m, s.set_name) == cell and s.record <= len(causes):
            s = _shot(
                status="estimated", causes=causes[s.record - 1], profile=s.profile,
                d=s.distance_m, set_name=s.set_name, record=s.record, **kw,
            )  # fmt: skip
        out.append(s)
    return out


def test_the_table_and_the_check_of_the_image_causes_of_the_full_run() -> None:
    # Issue #241: radius_contradiction and few_ball_images together, 2 of 100 or fewer in each
    # cell at 0.7 m.
    cell = ("study-7", 0.7, "full-driver")
    name = "study-7 0.70 m full-driver"
    two = ["radius_contradiction", "few_ball_images radius_contradiction"]
    shots = _with_causes(cell, two)
    row = next(r for r in image_cause_rows(shots) if (r.profile, r.distance_m, r.set_name) == cell)
    assert (row.shots, row.radius_contradiction, row.few_ball_images, row.both) == (100, 1, 0, 1)
    assert (row.total, row.allowed) == (2, 2)
    lines = check(shots, "full")
    assert all(line.ok for line in lines)
    line = next(x for x in lines if x.rule == "4" and name in x.text)
    assert line.text == (
        f"{name}: radius_contradiction or few_ball_images is a cause in 2 of 100 shots, 2 permitted"
    )
    text = markdown(shots, {"part": "full"}, data_folder="data")
    assert "| `study-7` | 0.7 m | `full-driver` | 100 | 1 | 0 | 1 | 2 | pass |" in text
    assert "| `study-7` | 0.5 m | `full-driver` | 100 | 0 | 0 | 0 | 0 | - |" in text
    # 3 of 100 fail.
    lines = check(_with_causes(cell, [*two, "few_ball_images"]), "full")
    assert [x.text for x in lines if not x.ok] == [
        f"{name}: radius_contradiction or few_ball_images is a cause in 3 of 100 shots, 2 permitted"
    ]
    # Another cause (the uncertainty, calibration_scale_not_known) is not in the count, a shot
    # of one camera is not in the count, and a shot inside by reading (b) is not in the count.
    lines = check(_with_causes(cell, ["calibration_scale_not_known"] * 5), "full")
    assert all(x.ok for x in lines if x.rule == "4")
    one = _with_causes(cell, ["few_ball_images"] * 5, two=False)
    assert all(x.ok for x in check(one, "full") if x.rule == "4")
    inside = _shot(causes="radius_contradiction")
    assert inside.all_b and not inside.image_cause
    # The rule is for 0.7 m: 3 such shots in a cell at 0.5 m do not fail it (with the reason
    # ``unused-on-path`` they are not in rule 3).
    at_05 = _with_causes(
        ("study", 0.5, "full-driver"), ["few_ball_images"] * 3, reasons="unused-on-path"
    )
    lines = check(at_05, "full")
    assert all(line.ok for line in lines)
    assert not any("0.50 m" in x.text for x in lines if x.rule == "4")
    # The part ``ci`` has no such rule.
    assert not any("radius_contradiction" in x.text for x in check(_ci_shots(), "ci"))


def test_a_file_without_the_reasons_can_be_read_and_does_not_pass_the_rule() -> None:
    cell = ("study", 0.5, "full-irons")
    shots = _with_reasons(cell, ["rival unused-on-path"])
    text = shots_csv(shots)
    header = text.splitlines()[0].split(",")
    # The new column is the last one: the columns of a file of before keep their places.
    assert header[-1] == "ambiguous_reasons" and header[-2] == "inside_b"
    assert read_shots_csv(text) == shots
    # A file of before issue #231: the same text without the last column.
    old = "\n".join(line.rsplit(",", 1)[0] for line in text.splitlines()) + "\n"
    assert "ambiguous_reasons" not in old
    back = read_shots_csv(old)
    assert len(back) == len(shots) and all(s.reasons is None for s in back)
    assert [replace(s, reasons="") for s in back] == [replace(s, reasons="") for s in shots]
    # Written again, it is the same file: the column is not invented.
    assert shots_csv(back) == old
    # The table and the check tell that the reasons are not known; the other rules and the
    # cells without such a shot do not change.
    row = next(r for r in count_cause_rows(back) if (r.profile, r.distance_m, r.set_name) == cell)
    assert (row.few_ball_images, row.not_known, row.rival) == (1, 1, 0)
    lines = check(back, "full")
    bad = [x for x in lines if not x.ok]
    assert len(bad) == 1 and bad[0].rule == "3" and "study 0.50 m full-irons" in bad[0].text
    assert "the file has no column ambiguous_reasons" in bad[0].text
    report = markdown(back, {"part": "full"}, data_folder="data")
    assert "The data table has no column `ambiguous_reasons`" in report
    assert "| `study` | 0.5 m | `full-irons` | 100 | 1 | 0 | 0 | 0 | 0 | 1 | not known |" in report
    assert (
        'The flash count as a cause (issue #231, section 6): 11 of 12 rows at 0.5 m obey "2 of '
        '100 or fewer"; rows with reasons that are not known: 1.'
    ) in report


def test_a_file_with_the_column_and_a_short_row_is_refused() -> None:
    # Review of pull request #264, F3: the header has the column, a row does not have the
    # field. Read as "not known", it would be written again as "no reason".
    shots = _with_reasons(("study", 0.5, "full-irons"), ["rival"])[:4]
    rows = shots_csv(shots).splitlines()
    assert read_shots_csv("\n".join(rows) + "\n") == shots
    rows[2] = rows[2].rsplit(",", 1)[0]
    with pytest.raises(ValueError, match="line 3: the row is shorter than the header"):
        read_shots_csv("\n".join(rows) + "\n")
    # A row with an empty field is "no reason", and a file without the column is read.
    assert rows[3].endswith(",")
    old = "\n".join(r.rsplit(",", 1)[0] for r in shots_csv(shots).splitlines()) + "\n"
    assert [s.reasons for s in read_shots_csv(old)] == [None] * 4


# ---------------------------------------------------------------- tables


def test_the_check_of_error_over_uncertainty_of_the_measured_ball_speeds() -> None:
    # Review of pull request #236, F1: value minus truth over the uncertainty, both in m/s (not
    # the error column, which is in percent). Only measured speeds from the two cameras.
    def speed(value: float, sigma: float, **kw) -> Shot:
        s = _shot(sigma=sigma, **kw)
        v = s.values["ball_speed_mps"]
        values = dict(s.values)
        values["ball_speed_mps"] = replace(v, value=value)
        return replace(s, values=values)

    shots = [
        speed(55.0 + 0.02, 0.01, record=1),  # z 2
        speed(55.0 - 0.04, 0.01, record=2),  # z -4
        speed(55.0 + 0.5, 0.01, record=3, status="estimated"),
        speed(55.0 + 0.5, 0.01, record=4, two=False),
    ]
    assert shots[0].speed_z == pytest.approx(2.0)
    assert shots[1].speed_z == pytest.approx(-4.0)
    assert shots[2].speed_z is None and shots[3].speed_z is None
    row = {(r.profile, r.group): r for r in cell_rows(shots)}[("study", "full-driver")]
    assert (row.speed_z_n, row.speed_z_above_3) == (2, 1)
    assert row.speed_z_rms == pytest.approx(math.sqrt(10.0))
    header, line = vision4.cells_csv([row]).splitlines()[:2]
    cols = dict(zip(header.split(","), line.split(","), strict=True))
    assert (cols["speed_z_n"], cols["speed_z_above_3"]) == ("2", "1")
    assert float(cols["speed_z_rms"]) == pytest.approx(3.16, abs=0.01)


def test_the_table_of_each_set_and_of_all_the_full_swings() -> None:
    shots = [
        _shot(set_name="full-driver", record=1),
        _shot(set_name="full-driver", record=2, two=False),
        _shot(set_name="full-driver", record=3, two=False, cameras=""),
        _shot(set_name="tee-offset", record=1, status="estimated"),
        _shot(set_name="difficult-glare", record=1),
        _shot(profile="study-7", set_name="full-driver", record=1),
    ]
    rows = {(r.profile, r.group): r for r in cell_rows(shots)}
    drv = rows[("study", "full-driver")]
    assert (drv.shots, drv.two_cameras, drv.one_camera, drv.no_result) == (3, 1, 1, 1)
    assert (drv.inside_a, drv.inside_b, drv.required, drv.verdict_b) == (1, 1, 3, "fail")
    full = rows[("study", ALL_FULL)]
    assert (full.shots, full.inside_a, full.inside_b) == (4, 2, 1) and full.milestone
    assert not rows[("study", "difficult-glare")].milestone
    order = [(r.profile, r.group) for r in cell_rows(shots)]
    assert order[:4] == [
        ("study", "full-driver"),
        ("study", "tee-offset"),
        ("study", "difficult-glare"),
        ("study", ALL_FULL),
    ]
    assert order[-1] == ("study-7", ALL_FULL)
    st = {(r.profile, r.key): r for r in status_rows(shots)}
    assert (st[("study", "vla_deg")].measured, st[("study", "vla_deg")].estimated) == (3, 1)
    assert st[("study", "vla_deg")].measured_one_camera == 2


def test_the_bins_of_the_ball_speed_and_of_the_tee_position() -> None:
    shots = [
        _shot(speed=25.0, errors=(0.2, 0.0, 0.0)),
        _shot(speed=45.0, errors=(0.4, 0.0, 0.0), record=2),
        _shot(speed=49.9, errors=(-0.8, 0.0, 0.0), record=3),
        _shot(speed=75.0, record=4, two=False, errors=(5.0, 0.0, 0.0)),
        _shot(set_name="tee-offset", tee=(-0.07, 0.04), record=1),
        _shot(set_name="tee-offset", tee=(0.09, -0.04), record=2),
    ]
    rows = {r.group: r for r in speed_rows(shots)}
    assert rows["0 to 30 m/s"].shots == 1
    b = rows["40 to 50 m/s"]
    assert b.shots == 2 and b.max_abs["ball_speed_mps"] == pytest.approx(0.8)
    # A one-camera value is not in the errors of its bin.
    top = rows["70 m/s or more"]
    assert (top.shots, top.two_cameras, top.max_abs["ball_speed_mps"]) == (1, 0, None)
    x = {r.group: r.shots for r in tee_rows(shots, "x")}
    assert x == {"below -40 mm": 1, "70 mm or more": 1}
    y = {r.group: r.shots for r in tee_rows(shots, "y")}
    assert y == {"below -25 mm": 1, "25 mm or more": 1}


def test_the_csv_file_of_the_shots_gives_the_same_shots() -> None:
    shots = [
        _shot(),
        _shot(
            two=False,
            causes="few_ball_images",
            flags="rival",
            errors=(0.123456, -0.2, 0.3),
            reasons="rival launch-at-flash",
        ),
        _shot(cameras="", two=False),
    ]
    shots[2] = replace(shots[2], values={k: Value() for k in KEYS}, tee_x_m=None)
    text = shots_csv(shots)
    back = read_shots_csv(text)
    assert shots_csv(back) == text and back == shots
    assert back[1].causes == "few_ball_images" and back[1].flags == "rival"
    assert back[0].reasons == "" and back[1].reasons == "rival launch-at-flash"
    assert back[1].value("ball_speed_mps").error == pytest.approx(0.123456)
    assert back[2].value("vla_deg") == Value() and back[2].tee_x_m is None
    assert [s.all_a for s in back] == [s.all_a for s in shots]


def test_the_time_of_a_shot_is_the_last_column_of_the_csv_file() -> None:
    # Issue #416, the interface with the command ``compare``.
    shots = [_shot(ms=812, reasons="rival"), _shot(record=2, ms=None), _shot(record=3, ms=0)]
    text = shots_csv(shots)
    lines = text.splitlines()
    assert lines[0].endswith(",inside_a,inside_b,ambiguous_reasons,analysis_ms")
    assert lines[0].split(",") == list(vision4.SHOT_COLUMNS)
    assert lines[1].endswith(",yes,yes,rival,812")
    # An empty field is a time that is not known; 0 is a time.
    assert lines[2].endswith(",yes,yes,,") and lines[3].endswith(",yes,yes,,0")
    assert read_shots_csv(text) == shots and shots_csv(read_shots_csv(text)) == text
    # A file of before: the same text without the column. It is read, and written again the same.
    old = "\n".join(line.rsplit(",", 1)[0] for line in lines) + "\n"
    back = read_shots_csv(old)
    assert back == [replace(s, analysis_ms=None) for s in shots] and shots_csv(back) == old
    # A row that is shorter than the header is refused; a time that is not a number also.
    with pytest.raises(ValueError, match="line 2: the row is shorter than the header"):
        read_shots_csv("\n".join([lines[0], lines[1].rsplit(",", 1)[0]]) + "\n")
    with pytest.raises(ValueError):
        read_shots_csv("\n".join([lines[0], lines[1] + "x"]) + "\n")


def test_the_markdown_report_has_the_run_and_the_tables() -> None:
    shots = _ci_shots(bad_a=1)
    meta = {
        "part": "ci",
        "versions": [
            {
                "analysis_version": "9.9.9",
                "settings_version": "8.8.8",
                "detector": "classic",
                "detector_version": "1.0",
                "shots": 48,
            }
        ],
        "commit": "abc123",
        "created_utc": "2026-12-12T00:00:00Z",
        "profiles": ["study", "study-7"],
        "distances_m": [0.5, 0.7],
        "sets": {"full-driver": {"seed": 72001, "session_seeds": [1, 2]}},
        "time_s": {"wall": 10.0, "render": 5.0, "analysis": 5.0},
        "jobs": 2,
        "image_size": "1280 x 800",
        "command": "flopshot-benchmark-v4 run --part ci",
    }
    text = markdown(shots, meta, data_folder="vision-benchmark-vision-4")
    assert text == markdown(shots, meta, data_folder="vision-benchmark-vision-4")
    # The row "Note" is in the report only for a run with a note (``run --note``).
    assert "| Note |" not in text
    noted = markdown(shots, {**meta, "note": "sessions of Linux"}, data_folder="x")
    assert "| Note | sessions of Linux |" in noted
    for part in (
        "# Vision 4 benchmark",
        "analysis 9.9.9, settings 8.8.8, detector classic 1.0",
        "`abc123`",
        "`full-driver` 72001 (sessions 1, 2)",
        "## 2. Result against the targets",
        "## 4. Error against the ball speed",
        "## 5. Error against the tee position",
        "## 6. Why shots are not inside",
        "| `study` | 0.5 m | **all full swings** | 12 | 11 | 1 | 0 | 11 | 11 |",
        "| `study` | 0.5 m | one camera | 1 |",
        "| Sessions | not given |",
        "(analysis 5 s; render 5 s; the analysis",
        "| Profile | D | Only cause | With an estimated value | Flag |",
        "The flash count as a cause (issue #231).",
        "| `study` | 0.5 m | `full-driver` | 2 | 0 | 0 | 0 | 0 | 0 | 0 | pass |",
        '**Result:** reading (b) obeys "95 of 100" in 23 of 24 rows of the "Complete when" '
        "(reading (a): 23 of 24). Shots with a `measured` value outside its limit: 0.",
        'The flash count as a cause (issue #231, section 6): 12 of 12 rows at 0.5 m obey "2 of '
        '100 or fewer" (the largest count of a row: 0).',
    ):
        assert part in text, part


def _sections(text: str) -> dict[str, str]:
    """The text of each section of a report, by its number ("0": the part before section 1)."""
    head, *rest = text.split("\n## ")
    return {"0": head, **{part.split(".", 1)[0]: part for part in rest}}


@pytest.mark.usefixtures("two_scene_sets")
def test_the_report_gives_the_scene_sets_in_their_own_section() -> None:
    # Issue #416: bad numbers of the scene sets are named and do not change the other sections.
    good = [
        replace(s, analysis_ms=1000) for s in _ci_shots() if s.set_name not in vision4.SCENE_SETS
    ]
    bad = _scene_shots(errors=(2.5, 0.1, -0.75), ms=2600, flags="club_overlap")
    bad[0] = _shot(set_name="club-cover", two=False, cameras="", ms=2000)
    bad[1] = _shot(set_name="club-cover", record=2, status="estimated", causes="one", ms=None)
    version = {
        "analysis_version": "9.9.9",
        "settings_version": "8.8.8",
        "detector": "classic",
        "detector_version": "1.0",
        "shots": 64,
    }
    meta = {
        "part": "ci",
        "versions": [version],
        "profiles": ["study", "study-7"],
        "sets": {"club-cover": {"seed": 72108, "session_seeds": [1], "profiles": ["measured"]}},
        "computer": {"cpu_count": 4, "processor": "A processor"},
        "jobs": 2,
    }
    text = markdown([*good, *bad], meta, data_folder="data")
    parts = _sections(text)
    assert list(parts) == [str(i) for i in range(9)]
    # The versions are above the first section, and the computer is in the table of the run.
    assert "analysis 9.9.9, settings 8.8.8, detector classic 1.0 (64 shots)" in parts["0"]
    assert "| Computer | A processor, 4 logical processors |" in parts["1"]
    assert "`club-cover` 72108 (profiles `measured`; sessions 1)" in parts["1"]
    # Sections 2 to 6 are those of a report without the scene sets, but for one line of text.
    other = _sections(markdown(good, meta, data_folder="data"))
    line = (
        "**The sets with the objects of a real swing** (section 7; not in the result above): 16 "
        "shots, reading (a) 1, reading (b) 0. Shots with a `measured` value outside its limit: "
        "14.\n\n"
    )
    assert line in parts["2"] and parts["2"].replace(line, "") == other["2"]
    assert all(parts[n] == other[n] for n in "3456")
    assert "value outside its limit: 0." in parts["2"]
    # Section 7: the result, the status, the causes, and each measured value outside its limit.
    s7 = parts["7"]
    assert "- `club-cover`: The club head; camera A 0.20 m behind the reference point" in s7
    assert "| `study` | 0.5 m | `club-cover` | 2 | 1 | 0 | 1 | 1 | 0 | 0 / 0 / 0 | 0 |" in s7
    assert "| `study` | 0.7 m | `club-cover` | 2 | 2 | 0 | 0 | 0 | 0 | 0 / 2 / 0 | 2 |" in s7
    assert "| `study` | 0.7 m | `club-cover` | HLA | 2 | 0 | 0 | 0 | 0.750 |" in s7
    assert "| `study` | 0.5 m | `club-cover` | no result | 1 |" in s7
    assert "| `study` | 0.7 m | `club-cover` | outside the limit | 2 |" in s7
    assert "28 values of 14 shots" in s7
    assert (
        "| `study` | 0.7 m | `club-cover` | 1 | DR | HLA | 1.000° | 1.000° | 0.010° | -0.750° | "
        "0.5° | club_overlap |"
    ) in s7
    assert s7.count("| club_overlap |") == 28
    # Section 8: the time of each set, also of the sets without objects.
    s8 = parts["8"]
    assert "with 2 processes" in s8
    assert "| `study` | 0.5 m | `full-driver` | 2 | 2 | 1.00 | 1.00 | 1.00 | 0 |" in s8
    assert "| `study` | 0.5 m | **all full swings** | 12 | 12 | 1.00 | 1.00 | 1.00 | 0 |" in s8
    assert "| `study` | 0.5 m | `club-cover` | 2 | 1 | 2.00 | 2.00 | 2.00 | 0 |" in s8
    assert "| `study-7` | 0.7 m | `two-images` | 2 | 2 | 2.60 | 2.60 | 2.60 | 2 |" in s8
    # The lines of the command.
    assert vision4.scene_lines([*good, *bad])[1] == (
        "study 0.50 m two-images: reading (a) 0, reading (b) 0 of 2; one camera 0, no result 0; "
        "shots with a measured value outside its limit 2"
    )


def test_the_median_and_the_percentile_of_the_times() -> None:
    shots = [_shot(record=i + 1, ms=100 * (i + 1)) for i in range(21)]
    shots += [_shot(record=30, ms=9000, set_name="difficult-out")]
    rows = {r.group: r for r in vision4.time_rows(shots)}
    assert list(rows) == ["full-driver", "difficult-out", ALL_FULL]
    r = rows[ALL_FULL]
    assert (r.shots, r.known, r.median_ms, r.above_budget) == (21, 21, 1100.0, 1)
    assert r.p95_ms == pytest.approx(2000.0) and r.max_ms == 2100.0


@pytest.mark.usefixtures("two_scene_sets")
def test_the_report_of_a_table_of_before_the_scene_sets_and_the_times() -> None:
    # Issue #416: a file of before has no scene sets, no time, no computer.
    shots = [s for s in _full_shots() if s.set_name not in vision4.SCENE_SETS]
    back = read_shots_csv(shots_csv(shots))
    sets = {s.set_name: {"seed": 1, "session_seeds": [1]} for s in shots}
    text = markdown(back, {"part": "full", "sets": sets}, data_folder="data")
    parts = _sections(text)
    assert "The run has no shot of these sets." in parts["7"]
    assert "Not known: the data table has no column `analysis_ms`." in parts["8"]
    assert "| Computer | not known |" in parts["1"]
    assert "This run does not have the sets `club-cover`, `two-images`. |" in parts["1"]
    assert "**The sets with the objects" not in parts["2"]


def test_the_result_line_counts_each_shot_outside_one_time() -> None:
    shots = _ci_shots()
    shots[0] = replace(shots[0], values=_shot(errors=(2.0, 0.0, 0.0)).values)
    text = markdown(shots, {"part": "ci"}, data_folder="data")
    # The row "all full swings" has the same shot again.
    assert "Shots with a `measured` value outside its limit: 1. `measured` ball" in text


# ---------------------------------------------------------------- shot_of


def test_shot_of_takes_the_rows_of_compare() -> None:
    truth = {
        "shot": {"ball_speed_mps": 50.0, "vla_deg": 10.0, "hla_deg": -2.0},
        "geometry": {"distance_m": 0.7},
        "ball_at_rest": {"position_fixture_m": [0.03, -0.01, 0.02]},
    }
    values = {
        "ball_speed_mps": ShotValue("ball_speed_mps", 50.25, 0.1, "measured", 1.0, "stereo"),
        "vla_deg": ShotValue("vla_deg", 10.1, 0.1, "estimated", 1.0, "stereo"),
    }
    result = Result(
        quality=Quality(values=values, result="partial", flags=(QualityFlag("rival"),)),
        analysis_version="1",
        settings_version="1",
        detector="x",
        detector_version="1",
        positions=BallPositions(method="stereo"),
        ambiguous_reasons=("rival", "unused-on-path"),
    )
    o = RecordOutcome("full-irons-study", "sess", "id", 3, "7i", 0.7, truth, result)
    s = shot_of(o, compare_record(o), profile="study", set_name="full-irons", seed=11)
    assert (s.set_name, s.profile, s.record, s.seed, s.distance_m) == (
        "full-irons",
        "study",
        3,
        11,
        0.7,
    )
    assert (s.tee_x_m, s.tee_y_m) == (0.03, -0.01)
    assert s.two_cameras and s.cameras == "a+b" and s.flags == "rival" and s.result == "partial"
    assert s.value("ball_speed_mps").error == pytest.approx(0.5)
    assert s.value("vla_deg").status == "estimated"
    assert s.value("hla_deg") == Value(-2.0, None, None, "none", None)
    assert s.inside_a("ball_speed_mps") and not s.inside_a("hla_deg")
    # Issue #231: the reasons of the associate step come from the result.
    assert s.reasons == "rival unused-on-path"
    assert (
        shot_of(
            replace(o, result=replace(result, ambiguous_reasons=())),
            compare_record(o),
            profile="study",
            set_name="full-irons",
            seed=11,
        ).reasons
        == ""
    )


def test_shot_of_gives_no_reason_for_a_shot_with_an_analysis_error() -> None:
    # Review of pull request #264, F5: a shot without a result has "" (no reason), not None
    # (not known): the file has no form for "not known" in one row, and the shot is in no
    # class of the count. With None, a file of such shots only would lose the column.
    truth = {"shot": {"ball_speed_mps": 50.0, "vla_deg": 10.0, "hla_deg": -2.0}}
    o = RecordOutcome("full-irons-study", "sess", "id", 3, "7i", 0.5, truth, None, "boom")
    s = shot_of(o, compare_record(o), profile="study", set_name="full-irons", seed=11)
    assert s.analysis_error == "boom" and s.reasons == "" and s.reason_class() == ""
    text = shots_csv([s])
    assert text.splitlines()[0].endswith(",inside_b,ambiguous_reasons")
    assert read_shots_csv(text) == [s]


def test_the_reasons_of_a_result_of_an_odd_form() -> None:
    # Review of pull request #264, F4 and F5: only a tuple, a list, a set or a frozenset of
    # texts gives names.
    def of(value: object) -> tuple[str, ...]:
        return ambiguous_reasons(SimpleNamespace(ambiguous_reasons=value))

    assert of(("rival", "unused-on-path")) == ("rival", "unused-on-path")
    assert of(["rival"]) == ("rival",)
    assert of({"rival", "no-line"}) == ("no-line", "rival")
    assert of(frozenset({"rival"})) == ("rival",)
    assert of(()) == () and ambiguous_reasons(None) == () and ambiguous_reasons(object()) == ()
    # One text is not a sequence of names: not ("r", "i", "v", "a", "l").
    assert of("rival") == ()
    for odd in (7, 1.5, b"rival", {"rival": 1}, (None, 1), ("rival", 1), lambda: ("rival",)):
        assert of(odd) == (), odd
    # A name with white space cannot become two names in the CSV field; an empty name is
    # dropped.
    assert of(("rival", "no line", " a\tb ", "", "  ")) == ("rival", "no_line", "a_b")
    truth = {"shot": {"ball_speed_mps": 50.0, "vla_deg": 10.0, "hla_deg": -2.0}}
    result = SimpleNamespace(ambiguous_reasons=("rival", "launch at flash"))
    o = RecordOutcome("full-irons-study", "sess", "id", 3, "7i", 0.5, truth, result)
    s = shot_of(o, compare_record(o), profile="study", set_name="full-irons", seed=11)
    assert s.reasons == "rival launch_at_flash" and read_shots_csv(shots_csv([s])) == [s]
    # A value of an odd form does not stop the job of the session.
    o = replace(o, result=SimpleNamespace(ambiguous_reasons=7))
    assert (
        shot_of(o, compare_record(o), profile="study", set_name="full-irons", seed=11).reasons == ""
    )


# ---------------------------------------------------------------- the command


def test_the_command_runs_writes_the_tables_and_makes_the_report_again(tmp_path: Path) -> None:
    work, data, doc = tmp_path / "work", tmp_path / "data", tmp_path / "docs" / "v4.md"
    argv = [
        "run",
        "--work",
        str(work),
        "--data",
        str(data),
        "--doc",
        str(doc),
        "--size",
        "ci",
        "--set",
        "full-driver",
        "--count",
        "1",
        "--profile",
        "study",
        "--distance",
        "0.5,0.7",
        "--jobs",
        "2",
        "--note",
        "a test  run",
    ]
    assert cli.main(argv) == 0
    assert json.loads((data / "run.json").read_text(encoding="utf-8"))["note"] == "a test run"
    assert "| Note | a test run |" in doc.read_text(encoding="utf-8")
    shots = read_shots_csv((data / "shots.csv").read_text(encoding="utf-8"))
    assert [(s.distance_m, s.set_name, s.record) for s in shots] == [
        (0.5, "full-driver", 1),
        (0.7, "full-driver", 1),
    ]
    # Issue #231: the real analysis gives the reasons of the associate step (no reason: "").
    header = (data / "shots.csv").read_text(encoding="utf-8").splitlines()[0]
    assert header.endswith(",inside_b,ambiguous_reasons,analysis_ms")
    assert all(s.reasons is not None for s in shots)
    # Issue #416: the time of the analysis of each shot, and the computer of the run.
    assert all(s.analysis_ms is not None and s.analysis_ms > 0 for s in shots)
    meta = json.loads((data / "run.json").read_text(encoding="utf-8"))
    assert meta["part"] == "ci" and meta["image_size"] == "320 x 200"
    assert (meta["complete"], meta["sessions_done"], meta["sessions_total"]) == (True, 2, 2)
    assert meta["time_s"]["render"] == meta["time_s"]["render_in_run"] > 0
    assert meta["sets"]["full-driver"]["seed"] == 72001
    assert meta["sets"]["full-driver"]["profiles"] == ["study"]
    assert meta["computer"]["cpu_count"] == os.cpu_count()
    assert isinstance(meta["computer"]["processor"], str)
    assert sum(s.analysis_ms or 0 for s in shots) <= meta["time_s"]["analysis"] * 1000 + 100
    assert len(meta["sets"]["full-driver"]["session_seeds"]) == 2
    assert meta["versions"] and meta["versions"][0]["shots"] == 2
    assert (data / "cells.csv").read_text(encoding="utf-8").startswith("profile,distance_m,set")
    first = doc.read_text(encoding="utf-8")
    assert "[`../data/`](../data/)" in first
    # The report again from the tables: the same bytes.
    doc.unlink()
    assert cli.main(["report", "--data", str(data), "--doc", str(doc)]) == 0
    assert doc.read_text(encoding="utf-8") == first
    # The index has the sessions: a second run does not make them again.
    index = json.loads((work / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert len(index) == 2
    stamp = {k: v["folder"] for k, v in index.items()}
    assert cli.main([*argv[:-2], "--jobs", "1"]) == 0
    index = json.loads((work / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert {k: v["folder"] for k, v in index.items()} == stamp
    again = read_shots_csv((data / "shots.csv").read_text(encoding="utf-8"))
    # The same shots; the times are of the new run.
    assert [replace(s, analysis_ms=None) for s in again] == [
        replace(s, analysis_ms=None) for s in shots
    ]
    # The render time of the run that made the sessions stays in the report (F10).
    again = json.loads((data / "run.json").read_text(encoding="utf-8"))["time_s"]
    assert again["render_in_run"] == 0
    assert again["render"] == pytest.approx(meta["time_s"]["render"], abs=0.2)
    # The check command reads the part of run.json; the code only gives 0 or 1.
    assert cli.main(["check", "--data", str(data)]) in (0, 1)


def _small_run(tmp_path: Path, *, sets: str, count: int, jobs: int) -> list[str]:
    return [
        "run",
        "--work",
        str(tmp_path / "work"),
        "--data",
        str(tmp_path / "data"),
        "--size",
        "ci",
        "--set",
        sets,
        "--count",
        str(count),
        "--profile",
        "study",
        "--distance",
        "0.5,0.7",
        "--jobs",
        str(jobs),
    ]


@pytest.mark.usefixtures("two_scene_sets")
def test_the_command_runs_each_set_at_its_profiles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Issue #416. No render: the sessions are made by hand.
    monkeypatch.setattr(vision4, "SET_PROFILES", {"two-images": ("measured",)})
    calls = []

    def one_session(work, set_name, profile, d, count, size, old=None) -> dict:
        calls.append((profile, set_name, d))
        shots = [_shot(profile=profile, d=d, set_name=set_name, record=i + 1) for i in range(count)]
        return {
            "key": f"{profile}/{set_name}/{d}",
            "entry": None,
            "set": set_name,
            "set_seed": 1,
            "session_seed": 2,
            "shots": shots,
            "versions": [],
            "render_s": 0.0,
            "made_s": 0.0,
            "analysis_s": 0.0,
        }

    monkeypatch.setattr(cli, "one_session", one_session)
    data = tmp_path / "data"
    base = ["run", "--work", str(tmp_path / "work"), "--data", str(data)]

    def meta() -> dict:
        return json.loads((data / "run.json").read_text(encoding="utf-8"))

    # The part, with no option: each set at its profiles, and the check passes.
    assert cli.main([*base, "--part", "ci", "--check"]) == 0
    assert "PASS rule 0: the shots of the part: 60 of 60" in capsys.readouterr().out
    assert len(calls) == len(set(calls)) == 30
    assert {p for p, s, _ in calls if s == "two-images"} == {"measured"}
    assert [p for p, _, _ in calls] == ["study"] * 14 + ["study-7"] * 14 + ["measured"] * 2
    assert meta()["profiles"] == ["study", "study-7", "measured"]
    assert meta()["sets"]["two-images"]["profiles"] == ["measured"]
    assert meta()["sets"]["club-cover"]["profiles"] == ["study", "study-7"]
    assert "--profile" not in meta()["command"]
    # ``--profile`` limits the profiles; a set with no profile left is not run, and the
    # command tells it.
    calls.clear()
    argv = [*base, "--set", "full-driver,two-images", "--distance", "0.5"]
    assert cli.main([*argv, "--profile", "study"]) == 0
    assert calls == [("study", "full-driver", 0.5)]
    assert "for the set: two-images" in capsys.readouterr().err
    assert list(meta()["sets"]) == ["full-driver"] and "--profile study " in meta()["command"]
    calls.clear()
    assert cli.main([*argv, "--profile", "default"]) == 2 and not calls
    # ``--any-profile``: each set at the given profiles.
    assert cli.main([*argv, "--profile", "default", "--any-profile"]) == 0
    assert calls == [("default", "full-driver", 0.5), ("default", "two-images", 0.5)]
    assert "--profile default --any-profile " in meta()["command"]
    assert cli.main([*argv, "--any-profile"]) == 2


def test_a_run_with_more_processes_does_not_open_the_index_in_the_processes(
    tmp_path: Path,
) -> None:
    # F1 of the review of pull request #229: on Windows the main process could not replace
    # sets.json while a process of the pool read it ([WinError 5]). Now only the main process
    # reads the index (one time) and writes it.
    argv = _small_run(tmp_path, sets="full-driver,full-wedges", count=1, jobs=3)
    assert cli.main(argv) == 0
    shots = read_shots_csv((tmp_path / "data" / "shots.csv").read_text(encoding="utf-8"))
    assert len(shots) == 4
    index = json.loads((tmp_path / "work" / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert len(index) == 4
    # A session in a process does not read the index: a broken index file does not stop it.
    (tmp_path / "work" / "sets.json").write_text("not JSON", encoding="utf-8")
    key, entry = next(iter(index.items()))
    r = cli.one_session(
        str(tmp_path / "work"),
        entry["set"],
        "study",
        entry["distance_m"],
        1,
        "ci",
        entry,
    )
    assert r["key"] == key and r["entry"] is None and r["render_s"] == 0
    assert r["made_s"] == entry["seconds"] and len(r["shots"]) == 1


def test_the_index_gives_a_session_again_only_with_the_same_count_and_spec(
    tmp_path: Path,
) -> None:
    # F2 of the review of pull request #229.
    assert cli.main(_small_run(tmp_path, sets="full-driver", count=1, jobs=1)) == 0
    work = tmp_path / "work"
    first = json.loads((work / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert all(e["count"] == 1 for e in first.values())
    # Another count: new sessions, in other folders; the sessions of count 1 stay.
    assert cli.main(_small_run(tmp_path, sets="full-driver", count=2, jobs=1)) == 0
    shots = read_shots_csv((tmp_path / "data" / "shots.csv").read_text(encoding="utf-8"))
    assert len(shots) == 4
    second = json.loads((work / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert all(e["count"] == 2 for e in second.values())
    assert all((work / e["folder"]).is_dir() for e in first.values())
    assert {e["folder"] for e in first.values()}.isdisjoint(e["folder"] for e in second.values())
    # usable_entry: the size, the count and the spec hash must agree.
    job = cli._job("full-driver", "study", 0.5, 2, "ci")
    entry = second[job.key]
    assert cli.usable_entry(work, job, entry) == entry
    assert cli.usable_entry(work, job, {**entry, "count": 1}) is None
    assert cli.usable_entry(work, job, {**entry, "size": "full"}) is None
    assert cli.usable_entry(work, job, {**entry, "spec": "0" * 64}) is None
    assert cli.usable_entry(work, job, {**entry, "folder": "missing"}) is None


def test_a_stopped_run_keeps_the_tables_of_its_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # F4 of the review of pull request #229: the tables are written after each session.
    real = cli.one_session
    calls = []

    def stop_at_the_second(*args: object) -> dict:
        calls.append(args)
        if len(calls) == 2:
            raise OSError("stopped")
        return real(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(cli, "one_session", stop_at_the_second)
    assert cli.main(_small_run(tmp_path, sets="full-driver", count=1, jobs=1)) == 1
    data = tmp_path / "data"
    assert len(read_shots_csv((data / "shots.csv").read_text(encoding="utf-8"))) == 1
    meta = json.loads((data / "run.json").read_text(encoding="utf-8"))
    assert (meta["complete"], meta["sessions_done"], meta["sessions_total"]) == (False, 1, 2)


def test_the_command_refuses_bad_arguments(tmp_path: Path) -> None:
    base = ["run", "--work", str(tmp_path / "w"), "--data", str(tmp_path / "d")]
    assert cli.main([*base, "--set", "no-such-set"]) == 2
    assert cli.main([*base, "--profile", "nothing"]) == 2
    assert cli.main([*base, "--jobs", "0"]) == 2
    assert cli.main(["check", "--data", str(tmp_path / "missing")]) == 1
