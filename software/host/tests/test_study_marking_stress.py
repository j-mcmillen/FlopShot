"""The stress set of the saturated marked ball (``flopshot.synth.study.marking.stress``, issue
#302): the names of the frames in the ``--images`` folder and the circles that ``compare`` finds
(review of pull request #312, finding F3). No render and no detector: fast."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from flopshot.synth.study.marking import fragment
from flopshot.synth.study.marking import stress as S


def _fake_set(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """``stress.frames`` without the render: each frame is filled with the strobe factor. Returns
    the list of the strobe factors of the renders."""
    made: list[float] = []

    def render(unit, di, seed, albedo, oi, rot, strobe=S.STROBE_FACTOR):  # type: ignore[no-untyped-def]
        made.append(strobe)
        return {cam: np.full((4, 4), strobe) for cam in ("a", "b")}

    monkeypatch.setattr(S, "render", render)
    monkeypatch.setattr(fragment, "make_unit", lambda d: SimpleNamespace(distance_m=d))
    monkeypatch.setattr(fragment, "random_rotations", lambda rng, n: [None] * n)
    return made


def _values(strobe: float, folder: Path) -> set[float]:
    out = S.frames([7], 1, [0.08], [0.5], strobe, False, folder)
    return {float(image[0, 0]) for _, _, image in out}


def test_a_run_with_another_strobe_does_not_read_the_frames_of_the_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    made = _fake_set(monkeypatch)
    assert _values(2.5, tmp_path) == {2.5}
    # The first version of the module read the frames of the strobe 2.5 here.
    assert _values(4.0, tmp_path) == {4.0}
    assert made == [2.5, 4.0]
    # The second run of each strobe reads its own frames: no render.
    assert _values(2.5, tmp_path) == {2.5}
    assert _values(4.0, tmp_path) == {4.0}
    assert made == [2.5, 4.0]
    # The frames of the default strobe keep the names of the first version.
    names = sorted(p.name for p in tmp_path.glob("*.npy"))
    assert names == [
        "0.5_0.08_7_0_a.npy",
        "0.5_0.08_7_0_a_strobe4.npy",
        "0.5_0.08_7_0_b.npy",
        "0.5_0.08_7_0_b_strobe4.npy",
    ]


def _circle(x: float, err: float, scene: str = "rest", image: int = -1, r: float = 58.0) -> dict:
    return {
        "x": x,
        "y": 0.0,
        "r": r,
        "centre_sigma_px": 0.2,
        "refined": True,
        "merged": True,
        "saturated_fraction": 0.8,
        "truth_scene": scene,
        "truth_image": image,
        "truth_r_px": r,
        "centre_err_px": err,
        "radius_err_px": 0.0,
    }


def test_compare_finds_each_circle_that_matches_no_truth_image_inside_the_limit() -> None:
    # The case of the review: the correct circle of the ball at rest and a second circle 16.2 px
    # from it (the nearest circle of the ball at rest was correct, thus the first version of
    # ``compare`` did not see the second one).
    frame = {
        "circles": [
            _circle(0.0, 0.09),
            _circle(16.2, 16.2),
            _circle(100.0, 0.30, "flight", 0),
            _circle(200.0, 1.5, "flight", 1),
            _circle(300.0, 0.26 * 58.0, "flight", 2),
        ]
    }
    faults = S.circle_faults(frame)
    assert [(what, c["x"]) for what, c in faults] == [
        ("extra", 16.2),
        ("limit", 200.0),
        ("false", 300.0),
    ]
    assert fragment.MATCH_FRACTION == 0.25


def test_compare_counts_the_circles_and_tells_which_are_new() -> None:
    def frame(circles: list[dict]) -> dict:
        return {
            "distance_m": 0.5,
            "albedo": "0.08",
            "seed": 8,
            "orientation": 5,
            "camera": "b",
            "scene": S.FRAME,
            "image": -1,
            "circles": circles,
        }

    old = [frame([_circle(0.0, 0.09)])]
    new = [frame([_circle(0.0, 0.09), _circle(16.2, 16.2)])]
    lines: list[str] = []
    counts = S.compare_circles(old, new, lines.append)
    assert counts["circles"] == 2
    assert counts["extra"] == 1 and counts["extra_new"] == 1
    assert counts["false"] == counts["limit"] == 0
    assert "NOT in the first" in lines[-1]
    counts = S.compare_circles(new, new, lines.append)
    assert counts["extra"] == 1 and counts["extra_new"] == 0
