"""The analysis with the two flash patterns of the study (issue #190; vision-design.md sections
5.1 and 9.10): the profile ``study`` (8 flashes, 1750 us apart) and the profile ``study-7`` (7
flashes, 2000 us apart). The choice of the pattern is open until the measurements with the
board.

The records are single records of the milestone sessions (the sets ``full-*``, 20 shots of each
set, full size): the same shot, rig, geometry and flash pattern as the record of the milestone
(``flopshot.synth.sets.build.jobs`` with ``count=20``), in a session of one record. Only the
test reads ``truth.json``.

- A ball image that the edge of the image cuts gives no position or an accurate one (section 9.10).
- KNOWN FACT, NOT A TARGET: slow wedges (below 20 m/s) give one merged circle with the 8-flash
  pattern and no two-camera result. The test records the behaviour of today on the two
  profiles. A change of the detector that separates the images makes it fail: then change the
  test and section 9.10.
"""

from __future__ import annotations

import math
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


def _cut_positions(result, truth, inp) -> list[tuple[float, float]]:
    """(cut part, error in mm) of each stereo position of the fit. The cut part is that of the
    truth, the largest of the two cameras. One picture with all the flashes can leave the flash of
    the first image open: the numbers of all the images can then be shifted by the same number."""
    flashes = {f["flash"]: f for f in truth["flashes"]}
    cams = inp.camera_calibration.cameras
    places = [p for p in result.positions.moving if p.method == "stereo"]

    def errors(shift: int) -> list[float]:
        true = [flashes.get(p.flash + shift) for p in places]
        return [
            math.inf
            if f is None
            else 1000.0 * float(np.linalg.norm(p.p_unit_m - np.asarray(f["p_unit_m"])))
            for p, f in zip(places, true, strict=True)
        ]

    shift = min(range(-7, 8), key=lambda k: max(errors(k)))
    out = []
    for p, err in zip(places, errors(shift), strict=True):
        images = flashes[p.flash + shift]["cameras"]
        cut = max(
            cut_fraction(
                images[c]["x"], images[c]["y"], images[c]["r"], cams[c].width_px, cams[c].height_px
            )
            for c in ("a", "b")
        )
        out.append((cut, err))
    return out


#: Records of the milestone at 0.5 m with ball images that the edge cuts: (profile, set, record).
#: The largest cut part is 68 %, 61 %, 59 % and 38 %. The detector gives a circle for these images
#: (issue #241). The flight fit does not use an image with too little of its edge: it then gives no
#: position.
CUT_CASES = [
    ("study", "full-driver", 14),
    ("study", "full-driver", 16),
    ("study-7", "full-driver", 18),
    ("study-7", "full-driver", 13),
]

#: The largest error of a position. Measured with the flight fit on 31 December 2026: 0.51 mm,
#: 0.41 mm, 0.47 mm and 0.56 mm for the four records. The steps before analysis 0.19.0 gave 0.27 mm
#: or less, with a limit of 0.5 mm: the limit here shows a further loss.
ACCURATE_MM = 0.6


@pytest.mark.parametrize(("profile", "set_name", "number"), CUT_CASES)
def test_the_positions_with_images_at_the_edge_are_accurate(root, profile, set_name, number):
    """Sections 7.3 (step 6b) and 9.10: a ball image that the edge of the image cuts gives no
    position or an accurate one.

    The error is almost the same for each flash: it changes the speed by less than 0.3 %."""
    result, truth, inp = _analysed(profile, set_name, 0.5, number, root)
    cuts = _cut_positions(result, truth, inp)
    print(
        f"\n{profile} 0.5 m {set_name} {number}: positions "
        + ", ".join(f"cut {100 * c:.0f} % error {e:.2f} mm" for c, e in cuts)
    )
    assert result.fit.status == "ok" and len(cuts) >= 2
    assert all(cut == 0.0 for cut, _ in cuts)  # the fit does not use an image that is cut
    assert max(err for _, err in cuts) < ACCURATE_MM


#: KNOWN FACT, NOT A TARGET (vision-design.md section 9.10). The slow wedges of the milestone
#: (records 8, 12 and 19 of ``full-wedges``: 19.0, 17.6 and 19.7 m/s) at 0.5 m. On 12 December
#: 2026, with detector 1.4.0, the ball images of the slow ball overlapped and the detector gave
#: merged circles only: the three records had no two-camera result with 8 flashes 1750 us
#: apart (``study``), and record 12 had none with 7 flashes 2000 us apart (``study-7``). Since
#: detector 1.5.0 (the fit of ball images that overlap, issue #100) each of the three records
#: gives a two-camera result with the two patterns. The printed line gives the merged
#: circles, the moving images and the reasons of each record.
SLOW_WEDGES = (8, 12, 19)
NO_TWO_CAMERA_RESULT: dict[str, set[int]] = {"study": set(), "study-7": set()}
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
            f"{moving}, reason {result.fit.reason}"
        )
        if not two_cameras(result):
            failed.add(number)
            # One camera or none: no measured horizontal launch angle (section 5, fact 3).
            assert result.quality.values["hla_deg"].status != "measured"
            # The merge: the detector gives at least one merged circle.
            merged_circles = sum(merged.values())
            assert merged_circles >= 1, f"{KNOWN_FACT}: record {number}, no merged circle"
    assert failed == NO_TWO_CAMERA_RESULT[profile], KNOWN_FACT
