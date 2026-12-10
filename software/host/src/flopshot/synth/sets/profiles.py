"""The camera arrangement and the flash pattern of a shot set: two named profiles.

- ``default``: the rig of the model (vision-frames.md section 14: camera B parallel to camera A,
  0.10 m toward the target), the unit placed with ``place_unit`` (camera A 0.10 m above the mat,
  opposite the reference point), and the firmware default pattern: 3 flashes, 12 us wide,
  1500 us apart (vision-design.md assumption A4). 1 flash before the impact and 2 after it, as
  ``flopshot-synth session``.
- ``study``: the recommendation of camera-geometry-study.md section 3.1: baseline 0.25 m, the
  cameras turned toward each other (axes cross 0.60 m in front of the centre of the baseline),
  the placement of the study (``flopshot.synth.study.arrangement.place``), and 7 flashes,
  2000 us apart, 2 before the impact and 5 after it.

The owner has NOT accepted the recommendation of the study. Thus ``default`` is the default
profile. The safety calculation of the 7-flash pattern is open (camera-geometry-study.md
section 7.3, item O1): this module uses the pattern only for synthetic images.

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
from flopshot.synth.study.arrangement import Arrangement, place


@dataclass(frozen=True, slots=True)
class Profile:
    """A camera arrangement and a flash pattern (see the module text)."""

    name: str
    baseline_m: float
    toed: bool
    count: int
    period_us: int
    before: int
    width_us: int = FLASH_WIDTH_DEFAULT_US
    height_m: float = 0.10
    note: str = ""

    @property
    def after(self) -> int:
        return self.count - self.before

    def json(self) -> dict[str, object]:
        return {
            "baseline_m": self.baseline_m,
            "cameras": "toed" if self.toed else "parallel",
            "height_m": self.height_m,
            "flash_count": self.count,
            "flash_period_us": self.period_us,
            "flash_width_us": self.width_us,
            "flashes_before_impact": self.before,
            "note": self.note,
        }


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
        count=7,
        period_us=2000,
        before=2,
        note="Recommendation of camera-geometry-study.md section 3.1. Not accepted by the "
        "owner. The safety calculation of this flash pattern is open (study section 7.3): "
        "synthetic images only.",
    ),
}
DEFAULT_PROFILE = "default"


def unit(
    profile: Profile, distance_m: float, scale: float = 1.0, along_m: float | None = None
) -> tuple[StereoRig, SessionGeometry]:
    """The rig (image size ``scale`` x 1280 x 800, the same view) and the session geometry."""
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
    launch_us: float,
    first_after_us: float,
    *,
    before: int | None = None,
    after: int | None = None,
) -> FlashPattern:
    """The flashes of the profile around the launch. ``first_after_us``: the image time of the
    first flash after the launch, from the launch. ``before``/``after``: other numbers of
    flashes before and after the impact (None: the profile)."""
    return pattern_around_launch(
        launch_us,
        before=profile.before if before is None else before,
        after=profile.after if after is None else after,
        period_us=profile.period_us,
        width_us=profile.width_us,
        first_after_us=first_after_us,
    )
