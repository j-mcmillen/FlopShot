"""The analysis with the two flash patterns of the study (issue #190; vision-design.md sections
5.1 and 9.10): the profile ``study`` (8 flashes, 1750 us apart) and the profile ``study-7`` (7
flashes, 2000 us apart). The choice of the pattern is open until the measurements with the
board.

The records are single records of the milestone sessions (the sets ``full-*``, 20 shots of each
set, full size): the same shot, rig, geometry and flash pattern as the record of the milestone
(``flopshot.synth.sets.build.jobs`` with ``count=20``), in a session of one record. Only the
test reads ``truth.json``.

- A ball image that the edge of the image cuts: the position is marked with
  ``radius_contradiction`` or it is accurate (no new rule, section 9.10).
- KNOWN FACT, NOT A TARGET: slow wedges (below 20 m/s) give one merged circle with the 8-flash
  pattern and no two-camera result. The test records the behaviour of today on the two
  profiles. A change of the detector that separates the images makes it fail: then change the
  test and section 9.10.
"""

from __future__ import annotations

from dataclasses import replace
from functools import cache
from pathlib import Path

import numpy as np
import pytest

from flopshot.analysis import analyse_record, record_input
from flopshot.benchmark.interface import two_cameras
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.session import write_session
from flopshot.synth.sets.build import jobs
from flopshot.synth.truth import read_truth

#: The shots per session of the milestone (vision-design.md section 9.10).
MILESTONE_COUNT = 20


@cache
def _analysed(profile: str, set_name: str, distance_m: float, number: int, root: Path):
    """The analysis result and the truth of record ``number`` (1 to 20) of the milestone session
    of ``set_name``, written alone into ``root``."""
    (job,) = jobs(
        sets=[set_name], profiles=[profile], distances=[distance_m], size="full",
        count=MILESTONE_COUNT,
    )  # fmt: skip
    spec = job.spec()
    spec = replace(spec, items=(spec.items[number - 1],))
    folder = root / f"{profile}-{set_name}-{distance_m}-{number}"
    folder.mkdir(parents=True, exist_ok=True)
    written = write_session(spec, folder)
    session = read_session(written.folder)
    ref = session.records[0]
    record = read_shot(ref.path, load_images=True)
    inp = record_input(session, ref.path, record, SyntheticCalibrationProvider())
    return analyse_record(inp), read_truth(ref.path), inp


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("flash-patterns")


_DISC = np.random.default_rng(0).uniform(-1.0, 1.0, (40000, 2))
_DISC = _DISC[np.hypot(_DISC[:, 0], _DISC[:, 1]) <= 1.0]


def cut_fraction(x: float, y: float, r: float, width: int, height: int) -> float:
    """The part of the area of the circle (x, y, r) that is outside the image (0 to 1)."""
    px, py = x + r * _DISC[:, 0], y + r * _DISC[:, 1]
    inside = (px >= -0.5) & (px <= width - 0.5) & (py >= -0.5) & (py <= height - 0.5)
    return float(1.0 - inside.mean())


def _cut_positions(result, truth, inp) -> list[tuple[float, float, bool]]:
    """(cut part, error in mm, marked) of each moving stereo position with a ball image that
    the edge of the image cuts. The cut part is the largest of the two cameras."""
    flashes = {f["flash"]: f for f in truth["flashes"]}
    cams = inp.camera_calibration.cameras
    out = []
    for p in result.positions.moving:
        f = flashes[p.flash]
        cut = max(
            cut_fraction(
                f["cameras"][c]["x"], f["cameras"][c]["y"], f["cameras"][c]["r"],
                cams[c].width_px, cams[c].height_px,
            )
            for c in ("a", "b")
        )  # fmt: skip
        if cut > 0.0:
            err = 1000.0 * float(np.linalg.norm(p.p_unit_m - np.asarray(f["p_unit_m"])))
            out.append((cut, err, bool(p.radius_contradiction)))
    return out


#: Records of the milestone at 0.5 m with ball images that the edge cuts (measured on 12
#: December 2026, issue #190): (profile, set, record, the largest cut part). The record alone
#: has other image noise than in its session of 20 records. Thus near a cut of 60 % the result
#: can change: study-7 driver 18 (cut 59 %) was marked with an error of 6.9 mm in the session
#: and is accurate (0.11 mm, not marked) alone. The rule "marked or accurate" holds for both.
CUT_CASES = [
    ("study", "full-driver", 14, 0.65),  # 68 %: marked, 7.5 mm
    ("study", "full-driver", 16, 0.60),  # 61 %: not marked, 0.12 mm
    ("study-7", "full-driver", 18, 0.55),  # 59 %: see above
    ("study-7", "full-driver", 13, 0.35),  # 38 %: not marked, 0.04 mm
]

#: A position that is not marked must be accurate: the largest error of the whole (not cut)
#: positions of the milestone records is 0.27 mm.
ACCURATE_MM = 0.5


@pytest.mark.parametrize(("profile", "set_name", "number", "cut_min"), CUT_CASES)
def test_a_ball_image_that_the_edge_cuts_is_marked_or_accurate(
    root, profile, set_name, number, cut_min
):
    """Section 9.10: no rule for a cut ball image. A position with a ball image cut by more than
    about half can be 3 mm to 12 mm off; it is then marked ``radius_contradiction`` and the
    quality step gives no ``measured`` value from it. A position that is not marked is
    accurate."""
    result, truth, inp = _analysed(profile, set_name, 0.5, number, root)
    cuts = _cut_positions(result, truth, inp)
    print(
        f"\n{profile} 0.5 m {set_name} {number}: cut positions "
        + ", ".join(f"cut {100 * c:.0f} % error {e:.2f} mm marked {m}" for c, e, m in cuts)
    )
    assert max((c for c, _, _ in cuts), default=0.0) >= cut_min
    for cut, err, marked in cuts:
        assert marked or err < ACCURATE_MM, (cut, err)
    if any(m for _, _, m in cuts):
        values = result.quality.values
        assert all(values[k].status != "measured" for k in ("ball_speed_mps", "vla_deg"))


#: KNOWN FACT, NOT A TARGET (vision-design.md section 9.10). The slow wedges of the milestone
#: (records 8, 12 and 19 of ``full-wedges``: 19.0, 17.6 and 19.7 m/s) at 0.5 m: the records
#: without a two-camera result on 12 December 2026. With 8 flashes 1750 us apart (``study``)
#: the three fail; with 7 flashes 2000 us apart (``study-7``) only record 12 fails. In each
#: of these records ball images of the slow ball overlap: the detector gives merged circles
#: (the test asserts at least one). The rest is not the same in each record: the count of
#: merged circles, the moving images and the reasons (for example ``study`` record 12 has no
#: moving image, ``study`` record 8 has ``unused-on-path``, ``study-7`` record 12 has
#: ``no-line`` and ``no-launch``); the printed line gives them.
SLOW_WEDGES = (8, 12, 19)
NO_TWO_CAMERA_RESULT = {"study": {8, 12, 19}, "study-7": {12}}
KNOWN_FACT = (
    "known fact changed: update the test text, NO_TWO_CAMERA_RESULT and vision-design.md "
    "section 9.10 (the slow wedges)"
)


@pytest.mark.parametrize("profile", ["study", "study-7"])
def test_known_fact_the_slow_wedges_without_a_two_camera_result(root, profile):
    failed = set()
    for number in SLOW_WEDGES:
        result, truth, _ = _analysed(profile, "full-wedges", 0.5, number, root)
        merged = {d.camera: sum(b.merged for b in d.balls) for d in result.detections}
        moving = {c: len(v) for c, v in result.association.moving.items()}
        print(
            f"\n{profile} 0.5 m wedges {number} ({truth['shot']['ball_speed_mps']:.1f} m/s): "
            f"two cameras {two_cameras(result)}, merged circles {merged}, moving images "
            f"{moving}, reasons {result.association.reasons}"
        )
        if not two_cameras(result):
            failed.add(number)
            # One camera or none: no measured horizontal launch angle (section 5, fact 3).
            assert result.quality.values["hla_deg"].status != "measured"
            # The merge: the detector gives at least one merged circle.
            merged_circles = sum(merged.values())
            assert merged_circles >= 1, f"{KNOWN_FACT}: record {number}, no merged circle"
    assert failed == NO_TWO_CAMERA_RESULT[profile], KNOWN_FACT
