"""Steps at the start of the app, before the cameras open (camera probe results, issue #26).

- ``OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0`` must be in the environment before OpenCV
  opens a Media Foundation camera; it makes the open faster. Set it before ``cv2`` is
  imported if possible: this module does not import ``cv2`` at the top.
- The first OpenCV call of a process takes approximately 300 ms. ``warm_up_opencv`` does it
  once at the start, so the first shot does not wait for it.
"""

from __future__ import annotations

import os
import time

HW_TRANSFORMS_VARIABLE = "OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS"

_warm_up_s: float | None = None


def set_opencv_environment() -> None:
    """Set the variable (the user's value wins if it is set already)."""
    os.environ.setdefault(HW_TRANSFORMS_VARIABLE, "0")


def warm_up_opencv() -> float:
    """Do the first OpenCV calls once in the process (the ball check and the PNG encoder).

    Returns the seconds of the first warm-up; later calls do nothing.
    """
    global _warm_up_s
    if _warm_up_s is not None:
        return _warm_up_s
    set_opencv_environment()
    t0 = time.perf_counter()
    import cv2
    import numpy as np

    from flopshot.core.ballfind import find_balls

    image = np.zeros((64, 64), dtype=np.uint8)
    cv2.circle(image, (32, 32), 6, 255, -1)
    find_balls(image)
    cv2.imencode(".png", image)
    _warm_up_s = time.perf_counter() - t0
    return _warm_up_s
