"""Cameras: the camera interface, the OpenCV camera layer and the camera probe.

This package must not import Qt. The design is in software/docs/capture-app-design.md.

This module imports no OpenCV code: an entry point can call prepare_environment() before
anything imports cv2.
"""

from __future__ import annotations

import os
import sys

# With hardware transforms, CAP_MSMF can take many seconds to open a camera.
HW_TRANSFORMS_VARIABLE = "OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS"


def prepare_environment() -> bool:
    """Set the OpenCV environment variables of the app (if not set already).

    Call it at the entry point of a program, before any import of cv2 (also before the
    import of the flopshot.cameras modules that use OpenCV). opencv-python links the C
    runtime statically: its copy of the environment is made when cv2 loads, and later
    changes of os.environ do not reach OpenCV.

    Sets OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0. Returns False if cv2 was already
    loaded: then the value has no effect in this process. Safe to call more than once.
    """
    os.environ.setdefault(HW_TRANSFORMS_VARIABLE, "0")
    return "cv2" not in sys.modules


__all__ = ["HW_TRANSFORMS_VARIABLE", "prepare_environment"]
