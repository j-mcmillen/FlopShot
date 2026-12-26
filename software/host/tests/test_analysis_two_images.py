"""Issue #415: a shot with only two visible moving ball images never gives a ball speed that is
wrong by the ratio of two flash spacings (vision-design.md sections 8.4 and 10.1).

The time between two images comes only from their flash numbers. The shots come from
``two_image_rig.py``: perfect observations of the synthetic truth, and one rendered record of the
shot of the issue. Each goes through ``analyse_record`` and through the rule of the values of the
OpenGolfSim output (``decide_shot``). The test compares with the truth; the analysis does not
read it.

``CASES`` gives each case with the wrong ball speed of analysis 0.10.1 (before the correction),
without other evidence, with the radar ball speed and with the impact time of the microphone.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from two_image_rig import (
    CORRECT_ERROR_MAX,
    SPEED_MPS,
    Case,
    KeepTwo,
    Outcome,
    analyse_case,
    outcome,
    rendered_input,
    with_microphone,
    with_radar,
)

from flopshot.analysis.types import FLASH_SPACING_REASON, AnalysisInput
from flopshot.synth.sets.build import launch_us

EVIDENCE = ("nothing", "radar", "microphone")

#: Ball speed of analysis 0.10.1 / true ball speed, status, confidence; ``None``: the result was
#: correct, or there was no ball speed.
Wrong = tuple[float, str, float] | None
CASES: list[tuple[Case, tuple[Wrong, Wrong, Wrong]]] = [
    (
        Case((2, 7), "a", "touching-saturated", 0.1),
        ((2.50, "estimated", 0.50), (2.50, "estimated", 0.35), None),
    ),
    (
        Case((2, 7), "ab", "touching-saturated", 0.1),
        ((2.50, "measured", 0.81), (2.50, "estimated", 0.57), (2.50, "measured", 0.81)),
    ),
    (
        Case((2, 7), "ab", "touching", 0.5),
        ((2.50, "measured", 0.90), (2.50, "estimated", 0.63), (2.50, "measured", 0.90)),
    ),
    (
        Case((2, 4), "a", "touching-saturated", 0.5),
        ((2.00, "estimated", 0.46), (2.00, "estimated", 0.32), (2.00, "estimated", 0.23)),
    ),
    (
        Case((2, 4), "ab", "touching-saturated", 0.5),
        ((2.00, "measured", 0.81), (2.00, "estimated", 0.57), (2.00, "estimated", 0.41)),
    ),
    (Case((2, 7), "ab", "apart", 0.9), ((2.50, "measured", 0.90), (2.50, "estimated", 0.63), None)),
    (
        Case((3, 5), "a", "saturated", 0.5),
        ((2.00, "estimated", 0.56), (2.00, "estimated", 0.39), (2.00, "estimated", 0.28)),
    ),
    (
        Case((3, 5), "ab", "saturated", 0.5),
        ((2.00, "measured", 0.90), (2.00, "estimated", 0.63), (2.00, "estimated", 0.45)),
    ),
    (
        Case((3, 6), "ab", "saturated", 0.5),
        ((1.50, "measured", 0.90), (1.50, "estimated", 0.63), (1.50, "estimated", 0.45)),
    ),
    (
        Case((4, 6), "ab", "apart", 0.5),
        ((2.00, "measured", 0.90), (2.00, "estimated", 0.63), (2.00, "measured", 0.90)),
    ),
    (
        Case((4, 6), "ab", "one-region", 0.5),
        ((2.00, "measured", 0.90), (2.00, "estimated", 0.63), (2.00, "measured", 0.90)),
    ),
    (
        Case((5, 7), "a", "one-region", 0.5),
        ((2.00, "estimated", 0.46), (2.00, "estimated", 0.32), None),
    ),
    (
        Case((5, 7), "a", "apart", 0.5),
        ((2.00, "estimated", 0.46), (2.00, "estimated", 0.32), (2.00, "estimated", 0.46)),
    ),
    (
        Case((5, 7), "ab", "apart", 0.5),
        ((2.00, "measured", 0.90), (2.00, "estimated", 0.63), (2.00, "measured", 0.90)),
    ),
    (Case((2, 3), "ab", "touching-saturated", 0.5), (None, None, None)),
    (Case((3, 4), "a", "saturated", 0.5), (None, None, None)),
    (Case((3, 4), "ab", "saturated", 0.5), (None, None, None)),
    (Case((3, 4), "a", "apart", 0.5), (None, None, None)),
    (Case((3, 4), "ab", "one-region", 0.5), (None, None, None)),
    (Case((6, 7), "ab", "apart", 0.5), (None, None, None)),
]


def _params() -> list:
    """The cases with each evidence, and if the case was wrong before the correction (the
    values of ``CASES``, analysis 0.10.1)."""
    out = []
    for case, wrong in CASES:
        for evidence, w in zip(EVIDENCE, wrong, strict=True):
            out.append(pytest.param(case, evidence, w is not None, id=f"{case.id}-{evidence}"))
    return out


def _analyse(case: Case, evidence: str) -> Outcome:
    return analyse_case(case, radar=evidence == "radar", microphone=evidence == "microphone")


def _correct_or_none(o: Outcome, truth_mps: float) -> None:
    """The ball speed is correct, or it has the status ``none`` and the shot is not sent."""
    if o.given:
        assert o.error(truth_mps) < CORRECT_ERROR_MAX, (o.speed_mps, o.status, o.confidence)
    else:
        assert not o.decision.sent


def _spacing_flagged(o: Outcome) -> None:
    """No ball speed because of the flash spacing: the result tells the reason."""
    assert not o.given
    assert FLASH_SPACING_REASON in o.reasons
    assert o.ambiguous
    assert "few_ball_images" in o.flags


# ---------------------------------------------------------------- the observations


@pytest.mark.parametrize(("case", "evidence", "was_wrong"), _params())
def test_the_ball_speed_is_correct_or_none(case: Case, evidence: str, was_wrong: bool) -> None:
    o = _analyse(case, evidence)
    _correct_or_none(o, case.speed_mps)
    if was_wrong and not o.given:
        _spacing_flagged(o)


@pytest.mark.parametrize("evidence", EVIDENCE)
@pytest.mark.parametrize(
    "case",
    [
        # 8 flashes: the ball at rest gets the light of 6 or 5 flashes, no image is lost.
        Case((6, 7), "a", "apart", 0.9, before=6),
        Case((6, 7), "ab", "apart", 0.9, before=6),
        # The image of the flash 5 is lost: the brightness gives 5 or 6 flashes at rest.
        Case((6, 7), "ab", "apart", 0.5, before=5),
        # The firmware default pattern: 3 flashes, 1 before the launch.
        Case((1, 2), "a", "apart", 0.9, before=1, profile="default"),
        Case((1, 2), "ab", "apart", 0.9, before=1, profile="default"),
    ],
    ids=lambda c: f"{c.profile}-{c.before}-{c.id}",
)
def test_the_last_two_flashes_with_an_independent_count_keep_the_ball_speed(
    case: Case, evidence: str
) -> None:
    """The ball at rest is not merged and not saturated: its brightness gives the number of the
    flashes before the launch. The two images are those of the last two flashes of the frame.
    No other flash spacing agrees with that count, thus the ball speed stays."""
    o = _analyse(case, evidence)
    assert o.given
    assert o.error(case.speed_mps) < CORRECT_ERROR_MAX
    assert o.decision.sent
    assert FLASH_SPACING_REASON not in o.reasons


def test_a_radar_that_excludes_each_flash_spacing_gives_no_ball_speed() -> None:
    """The fit gives 53.6 m/s for 22.85 m/s. It contradicts the radar, and the radar also excludes
    each other possible flash spacing. The wrong ball speed must not stay because no other spacing
    is left (it was ``estimated`` and sent)."""
    case = Case((2, 4), "a", "touching", 0.33, 2, "study-7", 22.85)
    o = _analyse(case, "radar")
    checks = o.result.fit.checks
    assert o.ratio is not None and o.ratio > 2.0
    assert checks.radar_contradiction is True and checks.spacing_alternatives == 0
    _correct_or_none(o, case.speed_mps)
    _spacing_flagged(o)
    assert "radar_disagrees" in o.flags
    (few,) = [f for f in o.result.quality.flags if f.name == "few_ball_images"]
    assert "contradicts the radar" in few.text
    # Without the radar the other spacings are possible: no ball speed too.
    _spacing_flagged(_analyse(case, "nothing"))


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="not a part of issue #415: the ball at rest is taken as a moving image (3 positions)",
)
@pytest.mark.parametrize("cameras", ["a", "ab"])
def test_a_merged_ball_at_rest_is_not_a_third_moving_image(cameras: str) -> None:
    """The images of the flashes 2 and 3, and a merged ball at rest that is not saturated and not
    much brighter than the first image. The associate step gives the flash numbers 4, 5 and 7 to
    the three images: the fit has 3 positions, thus the examination of the flash spacing of 2
    positions does not see it. Analysis 0.10.1: 0.50 of the true ball speed, ``estimated``,
    confidence 0.48 (camera A) and 0.89 (two cameras), reason ``launch-at-flash``, sent."""
    _correct_or_none(analyse_case(Case((2, 3), cameras, "touching", 0.5)), SPEED_MPS)


# ---------------------------------------------------------------- the rendered record


@pytest.fixture(scope="module")
def rendered(tmp_path_factory: pytest.TempPathFactory) -> tuple[AnalysisInput, KeepTwo]:
    return rendered_input(tmp_path_factory.mktemp("two-images"))


def _rendered(rendered: tuple[AnalysisInput, KeepTwo], evidence: str) -> Outcome:
    inp, detector = rendered
    if evidence == "radar":
        inp = with_radar(inp, SPEED_MPS)
    elif evidence == "microphone":
        inp = with_microphone(inp, launch_us(0))
    o = outcome(inp, detector, SPEED_MPS)
    # The detector finds the ball at rest and the two images.
    assert detector.not_found["a"] == 0
    return o


@pytest.mark.parametrize("evidence", EVIDENCE)
def test_the_ball_speed_of_the_rendered_shot_of_the_issue_is_correct_or_none(
    rendered, evidence: str
) -> None:
    o = _rendered(rendered, evidence)
    _correct_or_none(o, SPEED_MPS)
    if evidence == "nothing" and not o.given:
        _spacing_flagged(o)


def _flash_numbers(o: Outcome) -> dict[str, list[int | None]]:
    a = o.result.association
    return {c: [b.flash for b in a.moving[c]] for c in ("a", "b")}


def test_the_sound_delay_changes_the_rendered_shot_only_with_the_hint(rendered) -> None:
    """Issue #335: ``record_input`` gives the sound delay of the session calibration. By default
    the result is that of no sound delay. With the setting ``mic_hint`` the associate step gets
    the impact time and gives other flash numbers; the result has no wrong ball speed."""
    inp, detector = rendered
    assert inp.sound_delay_us == pytest.approx(0.7 / 343.0 * 1e6, abs=0.01)
    assert inp.settings.mic_hint is False
    hint = replace(inp.settings, mic_hint=True)
    nothing = outcome(replace(inp, sound_delay_us=None), detector, SPEED_MPS)
    off = outcome(inp, detector, SPEED_MPS)
    on = outcome(replace(inp, settings=hint), detector, SPEED_MPS)
    _spacing_flagged(off)
    assert _flash_numbers(off) == _flash_numbers(nothing) != _flash_numbers(on)
    assert (off.reasons, off.flags, off.ratio) == (nothing.reasons, nothing.flags, nothing.ratio)
    assert off.result.fit.checks.mic_launch_z is None
    _correct_or_none(on, SPEED_MPS)
