"""The two copies of the lens distortion agree (issue #375, item 27 of issue #346).

The generator of the synthetic images (``flopshot.synth.camera.CameraModel``) and the analysis
(``flopshot.analysis.geometry``) each have their own copy of the distortion of OpenCV and of its
inverse. This is on purpose (a decision of the owner): the generator is the independent truth for
the tests of the analysis, thus neither imports the other. This test compares the copies.

The points: a grid over the image and ``MARGIN`` of the image size out of it on each side, for
each lens that the project uses and for focal lengths from ``FOCAL_RANGE_PX``.
"""

from __future__ import annotations

import ast
import inspect

import numpy as np
import pytest

from flopshot.analysis import geometry
from flopshot.analysis.calibration import CameraModel as AnalysisModel
from flopshot.analysis.default_lens import DEFAULT_LENS
from flopshot.synth import camera as synth_camera
from flopshot.synth.camcal import LENS_A, LENS_B
from flopshot.synth.camera import CameraModel
from flopshot.synth.measured import MEASURED_CAMERA_A, MEASURED_CAMERA_B

#: The tolerance in normalised coordinates: approximately 1e-11 px. The values are 2 or less, and
#: one operation of float64 has a relative error of 1.1e-16. The forward function has
#: approximately 20 operations, and the Newton iterations of the inverse stop at a step of 1e-15.
#: Thus 1e-14 permits only the rounding of a different order of the operations. (Measured: the
#: copies are equal bit for bit, and the forward of the inverse is wrong by 3.4e-16 or less.)
TOLERANCE = 1e-14
#: The inverse of the forward: the error of the distorted point, divided by the smallest slope of
#: the distortion on the grid (more than 0.1).
TOLERANCE_BACK = 1e-13
MARGIN = 0.1
#: From 25 % less than the nominal lens (1333.3 px) to more than the longest lens of the tests.
FOCAL_RANGE_PX = (1000.0, 1333.3, 1420.0)

LENSES = {
    "nominal": CameraModel(),
    "measured_a": MEASURED_CAMERA_A,
    "measured_b": MEASURED_CAMERA_B,
    "calibration_a": LENS_A,
    "calibration_b": LENS_B,
    # The coefficients of the lenses of other tests, and a pincushion lens (k1 > 0).
    "strong_k3": CameraModel(dist=(-0.25, 0.10, 0.001, -0.0005, -0.02)),
    "weak": CameraModel(dist=(-0.08, 0.02, 0.001, -0.0005, 0.003)),
    "pincushion": CameraModel(dist=(0.10, 0.05, 0.001, 0.001, 0.01)),
}


def _lenses() -> list[tuple[str, CameraModel]]:
    out = list(LENSES.items())
    for name, lens in LENSES.items():
        out += [
            (f"{name}-{f:.0f}", CameraModel(f, f, lens.cx_px, lens.cy_px, lens.dist))
            for f in FOCAL_RANGE_PX
        ]
    return out


def _analysis_model(m: CameraModel) -> AnalysisModel:
    return AnalysisModel(
        fx_px=m.fx_px,
        fy_px=m.fy_px,
        cx_px=m.cx_px,
        cy_px=m.cy_px,
        dist=m.dist,
        width_px=m.width_px,
        height_px=m.height_px,
    )


def _grid(m: CameraModel) -> tuple[np.ndarray, np.ndarray]:
    """The grid of image points as normalised (distorted) coordinates. The corners of the image
    and the principal point are in it."""
    w, h = m.width_px, m.height_px
    x = np.linspace(-0.5 - MARGIN * w, w - 0.5 + MARGIN * w, 121)
    y = np.linspace(-0.5 - MARGIN * h, h - 0.5 + MARGIN * h, 97)
    x, y = np.append(x, m.cx_px), np.append(y, m.cy_px)
    xs, ys = (a.ravel() for a in np.meshgrid(x, y))
    return (xs - m.cx_px) / m.fx_px, (ys - m.cy_px) / m.fy_px


def _largest(p: tuple[np.ndarray, np.ndarray], q: tuple[np.ndarray, np.ndarray]) -> float:
    d = np.abs(np.stack(p) - np.stack(q))
    assert np.all(np.isfinite(d))
    return float(d.max())


@pytest.mark.parametrize(("name", "lens"), _lenses(), ids=[n for n, _ in _lenses()])
def test_the_two_copies_of_the_distortion_agree(name: str, lens: CameraModel) -> None:
    model = _analysis_model(lens)
    xd, yd = _grid(lens)
    und_synth = lens.undistort(xd, yd)
    und_analysis = geometry.undistort(model, xd, yd)
    assert _largest(und_synth, und_analysis) <= TOLERANCE
    # The forward function at the undistorted points of the same grid: it gives the grid back.
    fwd_synth = lens.distort(*und_synth)
    fwd_analysis = geometry.distort(model, *und_synth)
    assert _largest(fwd_synth, fwd_analysis) <= TOLERANCE
    assert _largest(fwd_synth, (xd, yd)) <= TOLERANCE
    assert _largest(fwd_analysis, (xd, yd)) <= TOLERANCE
    # Each inverse gives back the point of the forward function of the other copy.
    assert _largest(lens.undistort(*fwd_analysis), und_synth) <= TOLERANCE_BACK
    assert _largest(geometry.undistort(model, *fwd_synth), und_analysis) <= TOLERANCE_BACK


def test_the_default_lens_is_in_the_range_of_the_comparison() -> None:
    for cam, lens in (("a", MEASURED_CAMERA_A), ("b", MEASURED_CAMERA_B)):
        assert DEFAULT_LENS[cam] == _analysis_model(lens)


def test_the_two_copies_are_independent() -> None:
    """Neither copy imports the other: a fault in one of them cannot hide in the two."""
    for module, other in ((geometry, "flopshot.synth"), (synth_camera, "flopshot.analysis")):
        for node in ast.walk(ast.parse(inspect.getsource(module))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [f"{node.module}.{a.name}" for a in node.names]
            assert not [n for n in names if n == other or n.startswith(other + ".")]
