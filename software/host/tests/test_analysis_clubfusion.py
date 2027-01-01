"""The club speed of the shot from the images and the radar (vision-design.md section 8.6.2)."""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from flopshot.analysis.clubfusion import fuse_club
from flopshot.analysis.quality import result_word, shot_value, with_club
from flopshot.analysis.result import club_speed_sources
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import SHOT_KEYS, Quality, RadarValues

S = AnalysisSettings()


def _club(speed=None, sigma=None, method="stereo", reason=None):
    return SimpleNamespace(
        club_speed_mps=speed,
        club_speed_sigma_mps=sigma,
        method="none" if speed is None else method,
        reason=reason,
        text="text of the club step",
        club_images={"a": 1, "b": 0},
        images_before={"a": 1, "b": 0},
        images_used={},
        n_rejected={},
        positions=(),
    )


def _radar(speed=None, sigma=None):
    return RadarValues(speed, sigma, None, None)


def _quality():
    values = {k: shot_value(k, None, None, None) for k in SHOT_KEYS}
    return Quality(result=result_word(values), flags=(), examined=(), values=values)


def _value(club, radar, **changes):
    args = {"scale_known": True, "nominal_lens": False, **changes}
    q = with_club(_quality(), club, radar=radar, settings=S, **args)
    return q.values["club_speed_mps"], q


def test_two_speeds_that_agree_give_the_weighted_mean() -> None:
    f = fuse_club(_club(20.0, 0.4), _radar(21.0, 1.2), S)
    assert f.rule == "merged" and f.method == "fusion"
    # The weights are 1 / sigma^2: 9 to 1.
    assert f.images.weight == pytest.approx(0.9) and f.radar.weight == pytest.approx(0.1)
    assert f.speed_mps == pytest.approx(20.1)
    assert f.sigma_mps == pytest.approx(1.0 / math.sqrt(1 / 0.16 + 1 / 1.44))
    assert f.sigma_mps < 0.4
    assert f.difference == pytest.approx(-1.0 / 21.0)


def test_a_difference_of_more_than_one_uncertainty_makes_the_uncertainty_larger() -> None:
    f = fuse_club(_club(20.0, 0.4), _radar(22.0, 1.2), S)
    assert f.rule == "merged" and abs(f.z) > 1.5
    assert f.sigma_mps == pytest.approx(abs(f.z) / math.sqrt(1 / 0.16 + 1 / 1.44))


@pytest.mark.parametrize("sign", [1, -1])
def test_speeds_that_disagree_give_no_mean(sign: int) -> None:
    f = fuse_club(_club(20.0, 0.3), _radar(20.0 + sign * 5.0, 1.2), S)
    assert f.rule == "disagree" and f.method == "stereo"
    assert f.speed_mps == 20.0 and f.sigma_mps == pytest.approx(2.5)
    assert f.images.weight == 1.0 and f.radar.weight == 0.0
    # The radar stays if its uncertainty is the smaller one.
    f = fuse_club(_club(20.0, 2.0), _radar(28.0, 1.5), S)
    assert f.rule == "disagree" and f.method == "radar" and f.speed_mps == 28.0


def test_a_difference_of_2_to_3_uncertainties_is_a_disagreement() -> None:
    # The limit of z is 2 (club_fusion_z_max), not the 3 of the ball speed.
    f = fuse_club(_club(20.0, 0.4), _radar(23.3, 1.2), S)
    assert 2.3 < abs(f.z) < 2.9
    assert f.rule == "disagree" and f.speed_mps == 20.0
    assert f.sigma_mps == pytest.approx(1.65)


def test_a_small_difference_is_no_disagreement() -> None:
    # 4 % is less than radar_difference_min, also with very small uncertainties.
    f = fuse_club(_club(20.8, 0.01), _radar(20.0, 0.01), S)
    assert f.rule == "merged" and f.speed_mps == pytest.approx(20.4)
    assert f.sigma_mps == pytest.approx(0.4, rel=0.01)


def test_one_source_or_no_source() -> None:
    f = fuse_club(_club(20.0, 0.4), _radar(), S)
    assert (f.rule, f.speed_mps, f.sigma_mps, f.method) == ("images", 20.0, 0.4, "stereo")
    f = fuse_club(_club(), _radar(20.0, 1.2), S)
    assert (f.rule, f.speed_mps, f.sigma_mps, f.method) == ("radar", 20.0, 1.2, "radar")
    for club, radar in ((_club(), _radar()), (None, None), (_club(), None)):
        assert fuse_club(club, radar, S).rule == "none"


@pytest.mark.parametrize("bad", [math.nan, math.inf, 0.0, -1.0, None, True])
def test_a_bad_number_is_no_source(bad: object) -> None:
    for radar in (_radar(bad, 1.0), _radar(20.0, bad)):
        assert fuse_club(_club(20.0, 0.4), radar, S).rule == "images"
    for club in (_club(20.0, bad), _club(bad, 1.0, "stereo") if bad is not None else _club()):
        assert fuse_club(club, _radar(20.0, 1.0), S).rule == "radar"


def test_the_status_of_the_club_speed() -> None:
    v, _ = _value(_club(20.0, 0.25), _radar(20.5, 1.2))
    assert (v.status, v.method) == ("measured", "fusion")
    # Only the radar: estimated, with the wider limit, and the result of the shot is "partial".
    v, q = _value(_club(reason="few_club_images"), _radar(20.0, 1.3))
    assert (v.status, v.method, v.value) == ("estimated", "radar", 20.0)
    assert q.result == "partial"
    assert "club_speed_from_radar" in {c.name for c in q.causes}
    # Above 10 %: no value. The same uncertainty of the images alone: no value above 6 %.
    assert _value(_club(), _radar(20.0, 2.1))[0].status == "none"
    assert _value(_club(20.0, 1.3), _radar())[0].status == "none"
    # A disagreement: estimated, and the large uncertainty does not remove the value.
    v, q = _value(_club(20.0, 0.25), _radar(30.0, 1.8))
    assert (v.status, v.value, v.uncertainty) == ("estimated", 20.0, pytest.approx(5.0))
    assert v.confidence == 0.5
    assert "radar_disagrees" in {c.name for c in q.causes}
    # The limits of the images stay for a mean.
    v, _ = _value(_club(20.0, 0.25), _radar(20.5, 1.2), scale_known=False)
    assert v.status == "estimated"


def test_the_source_that_stays_in_a_disagreement_must_pass_its_own_limit() -> None:
    # The images: 7 % is above their limit of 6 %. Alone they give no value, and a radar that
    # disagrees does not make them better.
    club, radar = _club(20.0, 1.4), _radar(30.0, 2.22)
    f = fuse_club(club, radar, S)
    assert f.rule == "disagree" and f.uses_images and not f.uses_radar
    v, q = _value(club, radar)
    assert (v.status, v.value, v.uncertainty, v.confidence) == ("none", None, None, None)
    assert q.result == "failed"
    assert "radar_disagrees" in {c.name for c in q.causes}
    # 5 % passes, and the larger uncertainty (25 %) has no upper limit.
    v, _ = _value(_club(20.0, 1.0), radar)
    assert (v.status, v.value, v.uncertainty) == ("estimated", 20.0, pytest.approx(5.0))
    # The radar: its limit is 10 %.
    v, _ = _value(_club(20.0, 2.0), _radar(30.0, 2.7))
    assert (v.status, v.value, v.method) == ("estimated", 30.0, "radar")
    assert _value(_club(20.0, 2.2), _radar(32.0, 3.3))[0].status == "none"


def test_the_sources_in_the_file() -> None:
    obj = club_speed_sources(fuse_club(_club(20.0, 0.4), _radar(21.0, 1.2), S))
    assert obj == {
        "rule": "merged",
        "images": {"value": 20.0, "uncertainty": 0.4, "weight": 0.9, "method": "stereo"},
        "radar": {"value": 21.0, "uncertainty": 1.2, "weight": 0.1, "method": "radar"},
        "difference": -0.0476,
        "z": -0.79,
    }
    assert club_speed_sources(None) is None
    assert club_speed_sources(fuse_club(None, None, S))["images"] is None
