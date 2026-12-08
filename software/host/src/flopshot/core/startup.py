"""Steps at the start of the app, before the first shot (camera probe results, issue #26).

- The OpenCV environment (``OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0``) is set by
  ``flopshot.cameras.prepare_environment()``. The entry point of a program calls it first,
  before anything imports ``cv2`` (this module does not import ``cv2`` at the top).
- The first OpenCV call of a process takes approximately 300 ms. ``warm_up_opencv`` does it
  once at the start, so the first shot does not wait for it.
"""

from __future__ import annotations

import time

from flopshot.cameras import prepare_environment

_warm_up_s: float | None = None


def warm_up_opencv() -> float:
    """Do the first OpenCV calls once in the process (the ball check and the PNG encoder).

    Returns the seconds of the first warm-up; later calls do nothing.
    """
    global _warm_up_s
    if _warm_up_s is not None:
        return _warm_up_s
    prepare_environment()  # no effect if cv2 is loaded already; the entry point calls it first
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
