"""The constant differences of a session against the reference device (issue #693; dataset-export.md
section 10.6). The records are made with known offsets, a known scatter and wrong shots."""

from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

import pytest
from dataset_rig import add_analysis, add_reference, add_shot, make_session, value_object
from test_reference_comparison import run

from flopshot.dataset import reference_offsets as off
from flopshot.dataset.reference_comparison import OFFSETS_CSV, REPORT_HTML, session_shots
from flopshot.dataset.shotdata import KEY_NAMES, MPS_PER_MPH
from flopshot.storage.reader import read_session

AIM, LEVEL, FACTOR = -6.0, 0.8, 0.985


def made_session(
    root: Path,
    *,
    shots: int = 14,
    wrong: tuple[int, ...] = (),
    sign: float = 1.0,
    bounced: tuple[int, ...] = (),
    seed: int = 3,
) -> Path:
    """Full swings with the offsets ``AIM``, ``LEVEL`` and ``FACTOR`` and the scatter of one shot of
    0.6 and 0.3 degrees and 0.8 %. ``wrong``: these records have very different FlopShot values.
    ``sign``: of the launch direction that the device shows."""
    rng = random.Random(seed)
    folder = make_session(root / "data", "net")
    for n in range(1, shots + 1):
        speed, vla, hla = rng.uniform(80, 150), rng.uniform(10, 25), rng.uniform(-6, 6)
        own = [
            speed * MPS_PER_MPH * FACTOR * (1 + rng.gauss(0, 0.008)),
            vla + LEVEL + rng.gauss(0, 0.3),
            hla + AIM + rng.gauss(0, 0.6),
        ]
        if n in wrong or n in bounced:
            own = [own[0] * 0.6, own[1] + 15.0, own[2] - 25.0]
        values: dict[str, Any] = {key: value_object(None) for key in KEY_NAMES}
        # As the real records: the ball speed and the HLA are estimated (fixture not measured).
        values["ball_speed_mps"] = value_object(own[0], "estimated")
        values["vla_deg"] = value_object(own[1])
        values["hla_deg"] = value_object(own[2], "estimated")
        record = add_shot(folder, n)
        nothing = {"radar_club_difference": None, "radar_ball_difference": None}
        more: dict[str, Any] = {"comparison": nothing}
        if n in bounced:
            flag = {"name": "ball_bounced", "keys": ["ball_speed_mps"], "value": None, "text": "b"}
            more["quality"] = {"examined": True, "flags": [flag]}
        add_analysis(record, result="partial", shot=values, **more)
        add_reference(
            record,
            ball_speed=round(speed, 1),
            launch_angle=round(vla, 1),
            launch_direction=(round(abs(hla), 1), "R" if sign * hla >= 0 else "L"),
        )
    return folder


def rows(folder: Path) -> dict[str, off.OffsetRow]:
    found = off.session_offsets(session_shots(read_session(folder)))
    return {r.quantity: r for r in found}


def assert_found(row: off.OffsetRow, truth: float, limit: float) -> None:
    assert row.value is not None and row.uncertainty is not None
    assert row.low is not None and row.high is not None
    assert abs(row.value - truth) < 3.5 * row.uncertainty
    assert row.uncertainty < limit
    assert row.low < row.value < row.high and row.differs


def test_the_known_offsets_are_found_with_wrong_shots(tmp_path: Path) -> None:
    """Three of 14 shots are wrong: the mean of all the shots would be wrong by 5 degrees."""
    found = rows(made_session(tmp_path, wrong=(2, 7, 11)))
    for quantity, truth, limit in (
        (off.HLA_OFFSET, AIM, 0.3),
        (off.VLA_OFFSET, LEVEL, 0.15),
        (off.SPEED_FACTOR, FACTOR, 0.005),
    ):
        row = found[quantity]
        assert_found(row, truth, limit)
        assert (row.shots, row.used, row.wrong_records) == (14, 11, "2 7 11")
        assert not row.opposite
    assert found[off.HLA_OFFSET].estimated == 11 and found[off.VLA_OFFSET].estimated == 0


def test_the_stated_uncertainty_is_correct() -> None:
    """The limits of 95 % contain the true value in approximately 95 % of many sessions."""
    rng = random.Random(1)
    inside, ratios, runs = 0, [], 2000
    for _ in range(runs):
        fit = off.fit_constant([rng.gauss(2.0, 1.0) for _ in range(10)], 0.5)
        assert fit is not None
        inside += abs(fit.mean - 2.0) <= fit.half_width
        ratios.append((fit.mean - 2.0) / fit.sigma)
    assert 0.92 < inside / runs < 0.97
    assert 0.9 < math.sqrt(sum(r * r for r in ratios) / runs) < 1.4  # Student: 1.13 without step 2


def test_shots_that_cannot_count(tmp_path: Path) -> None:
    """A shot after a bounce does not count, and it is not named as a wrong shot."""
    found = rows(made_session(tmp_path, bounced=(1, 2, 3)))[off.HLA_OFFSET]
    assert (found.shots, found.used, found.wrong_records) == (11, 11, "")


def test_few_shots_give_no_result(tmp_path: Path) -> None:
    found = rows(made_session(tmp_path, shots=4))
    assert [r.value for r in found.values()] == [None] * 3
    assert "no result (4 shots" in off.line(found[off.HLA_OFFSET])


def test_a_wrong_sign_of_the_device_is_told(tmp_path: Path) -> None:
    found = rows(made_session(tmp_path, sign=-1.0))
    assert found[off.HLA_OFFSET].opposite and not found[off.VLA_OFFSET].opposite
    assert "WARNING" in off.line(found[off.HLA_OFFSET])


@pytest.mark.parametrize("wrong", [(4,), (2, 7, 11)])
def test_wrong_shots_do_not_hide_a_wrong_sign(tmp_path: Path, wrong: tuple[int, ...]) -> None:
    """A correlation of all the shots (-0.20 and -0.16 here) does not find this."""
    found = rows(made_session(tmp_path, sign=-1.0, wrong=wrong, seed=4))
    assert found[off.HLA_OFFSET].opposite and not found[off.VLA_OFFSET].opposite
    assert "WARNING" in off.line(found[off.HLA_OFFSET])


@pytest.mark.parametrize("wrong", [0, 1, 3])
@pytest.mark.parametrize("span", [3.0, 6.0])
def test_how_frequently_the_sign_warning_is_correct(span: float, wrong: int) -> None:
    """Many sessions of 14 shots, scatter of 0.6 degrees, wrong shots at -25 degrees: the warning
    comes for opposite signs, and not for equal signs."""
    rng = random.Random(5)
    told = {1.0: 0, -1.0: 0}
    runs = 400
    for _ in range(runs):
        true = [rng.uniform(-span, span) for _ in range(14)]
        own = [v + AIM + rng.gauss(0, 0.6) - (25.0 if n < wrong else 0) for n, v in enumerate(true)]
        for sign in told:
            told[sign] += off.opposite_signs(own, [sign * v for v in true])
    assert told[-1.0] >= 0.95 * runs and told[1.0] <= 0.01 * runs


def test_the_floor_keeps_good_shots_that_agree_by_chance() -> None:
    """Without the floor, the MAD of these values is 0 and the two last ones do not count."""
    fit = off.fit_constant([1.0, 1.0, 1.0, 1.0, 1.4, 0.7], 0.5)
    assert fit is not None and all(fit.used)


@pytest.mark.parametrize("dof", [30, 31, 60, 120])
def test_student_t(dof: int) -> None:
    table = {30: 2.042, 31: 2.040, 60: 2.000, 120: 1.980}
    assert off.student_t95(dof) == pytest.approx(table[dof], abs=0.003)


def test_the_report_has_the_offsets(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = made_session(tmp_path, wrong=(5,))
    out = run(tmp_path / "out", folder)
    lines = (out / OFFSETS_CSV).read_text("utf-8-sig").splitlines()
    assert lines[0] == ",".join(off.OFFSET_COLUMNS) and len(lines) == 4
    assert lines[1].startswith(f"{folder.name},no,hla_offset_deg,14,13,13,-")
    page = (out / REPORT_HTML).read_text("utf-8")
    assert "Constant differences of each session" in page
    assert "device is not a true value" in page
    printed = capsys.readouterr().out
    assert "Aim: horizontal launch angle: -" in printed and "left out: record 5" in printed
