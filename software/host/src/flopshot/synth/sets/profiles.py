"""The camera arrangement and the flash pattern of a shot set: five named profiles.

- ``default``: the rig of the model (vision-frames.md section 14: camera B parallel to camera A,
  0.10 m toward the target), the unit placed with ``place_unit`` (camera A 0.10 m above the mat,
  opposite the reference point), and the firmware default pattern until 12 December 2026
  (firmware 0.6.0 and earlier): 3 flashes, 12 us wide, 1500 us apart (vision-design.md
  assumption A4). 1 flash before the impact and 2 after it.
- ``study``: the camera arrangement that the owner decided on 10 December 2026 (baseline
  0.25 m, the cameras turned toward each other: the axes cross 0.60 m in front of the centre of
  the baseline, 11.8 degrees for each camera; camera-geometry-study.md revision 2), the
  placement of the study (``flopshot.synth.study.arrangement.place``), and the flash pattern
  that the study selects (section 7.4): 8 flashes, 1750 us apart, 2 before the impact and 6
  after it.
- ``study-7``: the same arrangement and the alternative pattern of the study: 7 flashes,
  2000 us apart, 2 before the impact and 5 after it.
- ``measured``: the measured unit of the owner (``flopshot.synth.measured``: the lens of each
  camera with its distortion and the measured position of camera B, from the stereo
  calibration of 12 December 2026 with the 850 nm filters; baseline 245.4 mm, the cameras
  turned 11.7 and 10.7 degrees), the placement of the study for this rig
  (``flopshot.synth.study.arrangement.place_rig``), and the flash pattern of ``study``. The
  images have the distortion of the real lenses. The values are only in
  ``flopshot.synth.measured``: a new measurement changes the images of this profile.
- ``measured-7``: the measured unit and the flash pattern of ``study-7``.

The new profiles are added at the end of ``PROFILES``: the seed of a session uses the index
of the profile (``flopshot.synth.sets.build.session_seed``), thus the seeds, the spec hashes
and the images of the profiles before them do not change (owner decision of 13 December 2026,
issue #219).

The owner tests the pattern of 8 flashes first (12 December 2026). Thus ``study`` is the default
profile (``DEFAULT_PROFILE``). The set names and the session names of the profile ``default``
have no profile text (``PLAIN_NAME_PROFILE``): the names of the sessions of the manifest
stay. The two study patterns are in the range of the exposure calculation of docs/safety.md
section 2.4 (8 flashes or fewer, 1500 us or more apart). ``SAFETY_FLASHES_MAX`` and
``SAFETY_PERIOD_MIN_US`` are the limits of that range: a set must not make a pattern outside it.

``unit(profile, distance_m, scale, along_m)`` gives the rig and the session geometry.
``along_m`` (None: the placement of the profile) puts camera A at this position along the
target line (fixture X), for example behind the ball for the club-cover set.
"""

from __future__ import annotations

from dataclasses import dataclass

from flopshot.synth.camera import StereoRig, stereo_rig
from flopshot.synth.cli import scaled_camera
from flopshot.synth.constants import FLASH_WIDTH_DEFAULT_US
from flopshot.synth.flash import FlashPattern, pattern_around_launch
from flopshot.synth.geometry import SessionGeometry, place_unit
from flopshot.synth.measured import MEASURED_BASELINE_M, MEASURED_SOURCE, measured_unit
from flopshot.synth.study.arrangement import Arrangement, place


@dataclass(frozen=True, slots=True)
class Profile:
    """A camera arrangement and a flash pattern (see the module text).

    ``measured``: the cameras are the measured unit of the owner (``flopshot.synth.measured``),
    not the nominal lens in an arrangement of ``baseline_m`` and ``toed``. ``baseline_m`` is
    then the measured baseline (for the reader of the manifest; ``unit`` does not use it)."""

    name: str
    baseline_m: float
    toed: bool
    count: int
    period_us: int
    before: int
    width_us: int = FLASH_WIDTH_DEFAULT_US
    height_m: float = 0.10
    note: str = ""
    measured: bool = False

    @property
    def after(self) -> int:
        return self.count - self.before

    def __post_init__(self) -> None:
        if self.count > SAFETY_FLASHES_MAX or (
            self.count > 1 and self.period_us < SAFETY_PERIOD_MIN_US
        ):
            raise ValueError("the flash pattern is outside the range of docs/safety.md section 2.4")

    def json(self) -> dict[str, object]:
        """The entry of the profile in the manifest. A profile with the nominal lens has no
        entry ``unit``. A measured profile has ``cameras`` and ``unit`` ``measured`` and the
        source of the lens values and of the position of camera B in ``unit_source``."""
        data: dict[str, object] = {
            "baseline_m": self.baseline_m,
            "cameras": "toed" if self.toed else "parallel",
            "height_m": self.height_m,
            "flash_count": self.count,
            "flash_period_us": self.period_us,
            "flash_width_us": self.width_us,
            "flashes_before_impact": self.before,
            "note": self.note,
        }
        if self.measured:
            data["cameras"] = "measured"
            data["unit"] = "measured"
            data["unit_source"] = MEASURED_SOURCE
        return data


#: The range of the exposure calculation of docs/safety.md section 2.4 (owner decision of
#: 10 December 2026): 8 flashes or fewer for each shot, 1500 us or more between two flashes.
SAFETY_FLASHES_MAX = 8
SAFETY_PERIOD_MIN_US = 1500

_STUDY_NOTE = (
    "Camera arrangement of the owner decision of 10 December 2026 (camera-geometry-study.md "
    "revision 2). The flash pattern is in the range of the exposure calculation of "
    "docs/safety.md section 2.4. The owner has not accepted a flash pattern yet."
)
_MEASURED_NOTE = (
    "The measured unit of the owner (flopshot.synth.measured): each camera has its measured "
    "lens with the distortion, camera B is at its measured position, and the placement is that "
    "of the study for this rig. The values are first values: a new measurement changes the "
    "images of this profile."
)

PROFILES: dict[str, Profile] = {
    "default": Profile(
        "default",
        baseline_m=0.10,
        toed=False,
        count=3,
        period_us=1500,
        before=1,
        note="Model default rig; firmware default pattern (vision-design.md assumption A4).",
    ),
    "study": Profile(
        "study",
        baseline_m=0.25,
        toed=True,
        count=8,
        period_us=1750,
        before=2,
        note="The pattern that camera-geometry-study.md section 7.4 selects. " + _STUDY_NOTE,
    ),
    "study-7": Profile(
        "study-7",
        baseline_m=0.25,
        toed=True,
        count=7,
        period_us=2000,
        before=2,
        note="The alternative pattern of camera-geometry-study.md section 7.4. " + _STUDY_NOTE,
    ),
    # New profiles go at the end: the index of a profile is in the seed of its sessions.
    "measured": Profile(
        "measured",
        baseline_m=MEASURED_BASELINE_M,
        toed=True,
        count=8,
        period_us=1750,
        before=2,
        note="The flash pattern of the profile study. " + _MEASURED_NOTE,
        measured=True,
    ),
    "measured-7": Profile(
        "measured-7",
        baseline_m=MEASURED_BASELINE_M,
        toed=True,
        count=7,
        period_us=2000,
        before=2,
        note="The flash pattern of the profile study-7. " + _MEASURED_NOTE,
        measured=True,
    ),
}
#: The profile that ``flopshot-synth sets`` and ``jobs`` use if no profile is given.
DEFAULT_PROFILE = "study"
#: The profile whose set names and session names have no ``-<profile>`` at the end.
PLAIN_NAME_PROFILE = "default"


def unit(
    profile: Profile, distance_m: float, scale: float = 1.0, along_m: float | None = None
) -> tuple[StereoRig, SessionGeometry]:
    """The rig (image size ``scale`` x 1280 x 800, the same view) and the session geometry."""
    if profile.measured:
        return measured_unit(distance_m, scale=scale, height_m=profile.height_m, along_m=along_m)
    camera = scaled_camera(scale)
    if not profile.toed:
        rig = stereo_rig(profile.baseline_m, camera=camera)
        if along_m is None:
            geometry = place_unit(distance_m, height_m=profile.height_m)
        else:
            geometry = place_unit(distance_m, height_m=profile.height_m, along_m=along_m)
        return rig, geometry
    arr = Arrangement(profile.baseline_m, "toed", height_m=profile.height_m)
    centre = None if along_m is None else along_m + profile.baseline_m / 2.0
    p = place(arr, distance_m, view_centre_x_m=centre)
    rig = stereo_rig(
        R_unit_cam_b=p.rig.R_unit_cam_b, t_unit_cam_b=p.rig.t_unit_cam_b, camera=camera
    )
    return rig, p.geometry


def pattern(
    profile: Profile,
    impact_us: float,
    first_after_us: float,
    *,
    before: int | None = None,
    after: int | None = None,
    period_us: int | None = None,
) -> FlashPattern:
    """The flashes of the profile around the impact (``ShotSpec.impact_us``: ``launch_us`` for a
    shot without a contact phase). ``first_after_us``: the image time of the first flash after
    the impact, from the impact. ``before``/``after``: other numbers of flashes before and after
    the impact (None: the profile). ``period_us``: another time between the flashes (None: the
    profile). The pattern must stay in the range of docs/safety.md section 2.4."""
    n_before = profile.before if before is None else before
    n_after = profile.after if after is None else after
    period = profile.period_us if period_us is None else int(period_us)
    if n_before + n_after > SAFETY_FLASHES_MAX or period < SAFETY_PERIOD_MIN_US:
        raise ValueError("the pattern is outside the range of docs/safety.md section 2.4")
    return pattern_around_launch(
        impact_us,
        before=n_before,
        after=n_after,
        period_us=period,
        width_us=profile.width_us,
        first_after_us=first_after_us,
    )
