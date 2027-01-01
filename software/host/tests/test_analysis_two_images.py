"""Issue #415: a shot with only two visible moving ball images never gives a ball speed that is
wrong by the ratio of two flash spacings (vision-design.md section 8.4).

The time between two images comes only from their flash numbers. The pictures have the light of the
flashes with the ball at rest and of two more flashes, but the record tells all the flashes: the
analysis does not know that the other images are lost. The test compares with the truth; the
analysis does not read it.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from stream_split import FlashPictures

from flopshot.analysis import AnalysisResult, analyse_record, record_input
from flopshot.analysis.result import to_json
from flopshot.analysis.types import RadarValues
from flopshot.output.shotvalues import decide_shot
from flopshot.storage.model import AppInfo
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.flight import ShotSpec
from flopshot.synth.objects import BackgroundOptions, SceneOptions, record_spec
from flopshot.synth.objects.player import PlayerOptions
from flopshot.synth.session import SessionSpec, write_session
from flopshot.synth.sets.build import launch_us
from flopshot.synth.sets.profiles import PROFILES, pattern, unit

#: The shot of the issue: a 3-iron, 34.4 m/s, VLA 12 degrees, 0.7 m, the profile ``study`` (8
#: flashes, 1750 us apart: the flashes 0 and 1 at rest, 2 to 7 moving).
SPEED_MPS = 34.4
#: The largest error of a ball speed with the true flash spacing. The smallest factor between two
#: flash spacings of 8 flashes is 7/6.
CORRECT_ERROR_MAX = 0.03
AT_REST = (0, 1)
KEEP = [(2, 7), (2, 4), (3, 5), (3, 6), (4, 6), (5, 7), (2, 3), (3, 4), (6, 7)]
#: The images, the cameras with the images, and the evidence apart from the images.
CASES = [
    *((keep, "ab", "nothing") for keep in KEEP),
    *((keep, "a", "nothing") for keep in ((2, 7), (3, 5), (3, 4))),
    *((keep, "ab", "microphone") for keep in ((3, 5), (4, 6))),
    ((3, 5), "ab", "radar"),
]


@pytest.fixture(scope="module", params=[0.1, 0.5], ids=["touching", "apart"])
def shot(request: Any, tmp_path_factory: pytest.TempPathFactory) -> tuple[Any, FlashPictures]:
    """The input of the shot and the light of each flash (full size, player and background). The
    parameter: the time of the first flash after the launch as a part of the period. With 0.1 its
    ball image touches the ball at rest, as in the issue."""
    prof = PROFILES["study"]
    rig, geometry = unit(prof, 0.7)
    spec = ShotSpec(
        ball_speed_mps=SPEED_MPS,
        vla_deg=12.0,
        hla_deg=0.0,
        launch_us=launch_us(0),
        spin_rate_rpm=4500.0,
    )
    first = 100.0 + request.param * (prof.period_us - 200)
    item = record_spec(
        spec,
        pattern(prof, spec.impact_us, first),
        SceneOptions(player=PlayerOptions(), background=BackgroundOptions()),
        rig=rig,
        geometry=geometry,
        noise=True,
        club="3i",
        player="Synthetic",
    )
    name = f"two-images-{request.param}"
    session_spec = SessionSpec(rig=rig, geometry=geometry, items=(item,), seed=415, name=name)
    folder: Path = write_session(session_spec, tmp_path_factory.mktemp("two-images")).folder
    session = read_session(folder)
    (ref,) = session.records
    record = read_shot(ref.path, load_images=True)
    inp = record_input(session, ref.path, record, SyntheticCalibrationProvider())
    return inp, FlashPictures(session_spec, 0)


def analyse(shot: Any, keep: tuple[int, ...], cameras: str, evidence: str) -> AnalysisResult:
    """The result with the images of the flashes ``keep`` only, in the cameras ``cameras``. The
    other camera sees the ball at rest only."""
    inp, pictures = shot
    seen = {}
    for name, cam in inp.record.cameras.items():
        group = (*AT_REST, *(keep if name in cameras else ()))
        frame = replace(cam.frames[0], image=pictures.image(name, group))
        seen[name] = replace(cam, frames=[frame])
    inp = replace(inp, record=replace(inp.record, cameras=seen))
    if evidence == "radar":
        inp = replace(inp, radar=RadarValues(ball_speed_mps=SPEED_MPS, ball_speed_sigma_mps=1.0))
    elif evidence == "microphone":
        assert inp.sound_delay_us is not None
        inp = replace(inp, settings=replace(inp.settings, mic_hint=True))
    return analyse_record(inp)


def decision(result: AnalysisResult) -> Any:
    app = AppInfo("test")
    obj = to_json(result, 1, "live", record_number=1, session_id="s", created_utc="x", app=app)
    return decide_shot(obj)


def correct_or_none(result: AnalysisResult) -> None:
    """The ball speed is correct, or it has the status ``none`` and the shot is not sent."""
    value = result.quality.values["ball_speed_mps"]
    if value.status == "none":
        assert not decision(result).sent
    else:
        assert value.value == pytest.approx(SPEED_MPS, rel=CORRECT_ERROR_MAX), value


@pytest.mark.parametrize(
    ("keep", "cameras", "evidence"), CASES, ids=[f"{k[0]}+{k[1]}-{c}-{e}" for k, c, e in CASES]
)
def test_the_ball_speed_is_correct_or_none(
    shot: Any, keep: tuple[int, int], cameras: str, evidence: str
) -> None:
    correct_or_none(analyse(shot, keep, cameras, evidence))


def test_all_the_images_give_the_speed(shot: Any) -> None:
    """The check of the rig: with all the flashes the shot has a ball speed that is sent."""
    result = analyse(shot, tuple(range(2, 8)), "ab", "nothing")
    assert result.quality.values["ball_speed_mps"].status != "none"
    correct_or_none(result)
    assert decision(result).sent
