"""A frame with its own flash list and exposure (calibration frames, watch frames, frames of
the flat target).

The cameras see only the light of the strobe (vision-plan.md section 4.1). Thus the exposure
of a frame changes the image only through the flashes in it: a flash that is outside the
exposure gives no light, and a flash that is partly outside gives light only for its part in
the exposure. ``render_frame`` renders a scene with the flashes in the exposure. The renderer
core does not change (``flopshot.synth.render``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from flopshot.synth.camera import StereoRig
from flopshot.synth.flash import Flash
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import Scene
from flopshot.synth.shot import SynthFrames, render_frames


@dataclass(frozen=True, slots=True)
class Exposure:
    """The time when the shutters of the two cameras are open, in controller microseconds."""

    open_us: int
    close_us: int

    def __post_init__(self) -> None:
        if self.close_us <= self.open_us:
            raise ValueError("the exposure must end after it starts")

    @property
    def length_us(self) -> int:
        return self.close_us - self.open_us


def flashes_in_exposure(flashes: Sequence[Flash], exposure: Exposure | None) -> tuple[Flash, ...]:
    """The flashes (or the parts of flashes) in the exposure. None: all the flashes."""
    if exposure is None:
        return tuple(flashes)
    out = []
    for f in flashes:
        start = max(f.start_us, exposure.open_us)
        end = min(f.end_us, exposure.close_us)
        if end <= start:
            continue
        out.append(
            Flash(f.frame, f.flash, int(start), start + (end - start) / 2.0, int(end - start))
        )
    return tuple(out)


def render_frame(
    scene: Scene,
    rig: StereoRig,
    flashes: Sequence[Flash],
    *,
    exposure: Exposure | None = None,
    seed: int | None,
    settings: RenderSettings | None = None,
    renderer: Renderer | None = None,
) -> SynthFrames:
    """The two frames of one camera trigger with the flashes in ``exposure``. No flash in the
    exposure gives a dark frame (only the noise of the sensor)."""
    lit = flashes_in_exposure(flashes, exposure)
    return render_frames(scene, rig, lit, seed=seed, settings=settings, renderer=renderer)
