"""The study command of the tee watcher (``flopshot.synth.study.marking.tee_finder``).

The command makes the numbers of capture-app-design.md, 18.4 and 18.5 (issues #300 and #301).
Its command ``rings`` was broken between two commits of pull request #311 and no test showed
it. These tests run the parts that need no render: the argument parser, the ring parts of a
drawn ball, the comparison with the limits, one frame of the time command, and ``dots --part
single`` at one radius. The parts with renders (``rings``, ``dots --part rendered``) take
minutes; they are not run here.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from flopshot.synth.study.marking import tee_finder as T
from flopshot.teewatch import finder as Fi


def test_the_arguments_reach_the_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(T, "run_rings", lambda *a: calls.append(("rings", *a)))
    monkeypatch.setattr(T, "run_time", lambda *a: calls.append(("time", *a)))
    monkeypatch.setattr(T, "run_dots_single", lambda *a: calls.append(("single", *a)))
    monkeypatch.setattr(T, "run_dots_drawn", lambda *a: calls.append(("drawn", *a)))
    monkeypatch.setattr(T, "run_dots_rendered", lambda *a: calls.append(("rendered", *a)))
    assert T.main(["rings"]) == 0
    assert T.main(["rings", "--seeds", "3,8", "--albedo", "0.3", "--count", "2"]) == 0
    assert T.main(["time", "--rounds", "1", "--repeats", "1"]) == 0
    assert T.main(["dots", "--part", "single", "--radii", "18,30", "--insets", "1.0"]) == 0
    assert T.main(["dots", "--part", "drawn", "--count", "5", "--seed", "2"]) == 0
    assert T.main(["dots", "--part", "rendered", "--seeds", "7", "--count", "1"]) == 0
    assert calls == [
        ("rings", list(T.DEFAULT_SEEDS), 0.08, 8),
        ("rings", [3, 8], 0.3, 2),
        ("time", 1, 1),
        ("single", [18.0, 30.0], [1.0]),
        ("drawn", [18.0, 30.0, 40.0, 50.0], 5, 2),
        ("rendered", [7], 1),
    ]


def test_the_ring_of_a_drawn_ball() -> None:
    """A plain drawn ball (R = 30 px, no tee): the first disc passes the ring test with a dark
    ring, as in ``find_spots``."""
    r = 30.0
    img = T.drawn_ball(r, None, tee=False)
    rings = T.scene_rings([img], (0.75 * r, 1.3 * r))
    assert len(rings) == 1
    ring, base = rings[0]
    assert ring.inner == 1.0 and ring.outer == 1.0
    assert Fi.ring_passes(ring, base)
    assert "1/1 frames pass" in T._ring_text(rings)
    assert T._ring_text([]) == "no region"


def test_the_limits_of_the_marked_ball() -> None:
    def view(x: float, y: float, r: float) -> SimpleNamespace:
        return SimpleNamespace(ball=SimpleNamespace(x=x, y=y, r=r))

    dc, dr = T.difference(view(3.0, 4.0, 39.0), view(0.0, 0.0, 40.0))
    assert dc == pytest.approx(5.0) and dr == pytest.approx(-0.025)
    assert T.out_of_limits(1.95, -0.0104)  # seed 8, random-01 (review of #311, finding 1)
    assert T.out_of_limits(0.49, -0.0272)  # seed 3, random-07
    assert not T.out_of_limits(1.5, 0.025)  # the limits themselves pass, as in the tests


def test_one_frame_of_the_time_command() -> None:
    frame = T.tee_frame(0, True)
    assert frame.shape == (T.FRAME_H, T.FRAME_W)
    [ms] = T._time_feed([frame], float(T.BALL_R), 1)
    assert ms > 0.0


def test_one_dot_on_the_lower_outline(capsys: pytest.CaptureFixture[str]) -> None:
    """``dots --part single`` at one radius: the numbers of 18.5 (R = 30 px, the dot centre at
    1.0 R: no angle loses the ball; at 0.95 R: 3 of 29 angles)."""
    assert T.main(["dots", "--part", "single", "--radii", "30", "--insets", "0.95,1.0"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("R 30 px, dot centre at 0.95 R: lost on the tee at 3 of 29 angles")
    assert lines[1].startswith("R 30 px, dot centre at 1 R: lost on the tee at 0 of 29 angles")
    assert all(line.endswith("without the tee 0") for line in lines)
