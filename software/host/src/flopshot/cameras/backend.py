"""The selection of the camera layer: one function for each program that opens a camera (#603).

Decision of the owner, 30 December 2026: the stream mode uses the Media Foundation reader
(mf_layer.py), the trigger mode uses DirectShow (opencv_layer.py).

- ``auto`` (default): stream mode uses the reader if its compiled library is there, else DirectShow,
  with one message that tells why.
- ``mf``: the reader, or an error if the library is not there.
- ``dshow``: always DirectShow.

This selects the layer before a camera opens. If the open of the reader then fails, the app does NOT
change to DirectShow: the user must see the fault.

The user selects with ``--camera-backend``, or with the key ``cameras/backend`` of the preference
store (as the rotation, rotation.py). The programs read the store at the start of a session.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

# No OpenCV import here: the parsers of the programs use this module before
# ``prepare_environment``.
from flopshot.cameras.capture_source import SourceFactory
from flopshot.cameras.interface import CameraError, CameraLayer, CameraMode

if TYPE_CHECKING:
    from flopshot.cameras.rotation import Store

log = logging.getLogger(__name__)

BACKENDS: tuple[str, ...] = ("auto", "mf", "dshow")
DEFAULT_BACKEND = "auto"
STORE_KEY = "cameras/backend"
#: The help of ``--camera-backend`` in each program.
OPTION_HELP = (
    "how the app reads the cameras in stream mode. auto: the Media Foundation reader of the app, "
    "or DirectShow if its compiled library is not there. mf: only the reader. dshow: only "
    "DirectShow. The trigger mode always uses DirectShow (default: the value that is stored on "
    "this computer, else auto)"
)


class CameraBackendError(CameraError):
    """The selected backend cannot be used. The text is for the user."""


def check_backend(value: object) -> str:
    text = str(value).strip().casefold()
    if text not in BACKENDS:
        raise ValueError(f"the camera backend must be auto, mf or dshow, not {value!r}")
    return text


def load_backend(store: Store | None) -> str:
    """The stored backend. ``auto`` if there is none or if it is damaged."""
    raw = None if store is None else store.value(STORE_KEY)
    if raw is None or raw == "":
        return DEFAULT_BACKEND
    try:
        return check_backend(raw)
    except ValueError:
        log.warning("the stored camera backend is damaged (%r): auto is used", raw)
        return DEFAULT_BACKEND


def save_backend(store: Store | None, backend: str) -> None:
    if store is None:
        return
    store.setValue(STORE_KEY, check_backend(backend))
    store.sync()


def reader_library() -> tuple[SourceFactory | None, str]:
    """The compiled reader (capture_lib.py), or None and the reason. The tests replace this
    function: they never open a camera."""
    try:
        from flopshot.cameras import capture_lib  # type: ignore[attr-defined, unused-ignore]
    except ImportError as exc:
        return None, f"the reader is not in this installation ({exc})"
    state = capture_lib.library_state()
    return (capture_lib.open_source if state.available else None), state.text


def make_layers(
    locators: Mapping[Any, Callable[[], Any]],
    mode: CameraMode,
    *,
    backend: str = DEFAULT_BACKEND,
    stream_focus: str | None = None,
    rotations: Mapping[Any, int] | None = None,
    tell: Callable[[str], None] | None = None,
) -> dict[Any, CameraLayer]:
    """The layer of each camera of ``locators`` for ``mode``. Opens no camera. ``tell`` gets at
    most one message: the cameras do not use the backend that the user expects. Raises
    ``CameraBackendError`` for ``mf`` without the library."""
    backend = check_backend(backend)
    rotations = rotations or {}
    note = ""
    factory: SourceFactory | None = None
    if mode == "stream" and backend != "dshow":
        factory, reason = reader_library()
        if factory is None and backend == "mf":
            raise CameraBackendError(
                f"The camera backend mf cannot be used: {reason}. Use the backend auto or dshow."
            )
        if factory is None and sys.platform == "win32":  # other systems never have the reader
            note = (
                f"The cameras use DirectShow: {reason}. DirectShow needs more processor time and "
                "loses frames more easily."
            )
    elif mode == "trigger" and backend == "mf":
        note = (
            "The camera backend mf is for the stream mode only: the trigger mode uses DirectShow."
        )
    if note:
        log.warning("%s", note)
        if tell is not None:
            tell(note)
    if factory is not None:
        from flopshot.cameras.mf_layer import MfCameraLayer, MfConfig

        return {
            c: MfCameraLayer(
                locate,
                MfConfig(stream_focus=stream_focus, rotation=rotations.get(c, 0)),
                source_factory=factory,
            )
            for c, locate in locators.items()
        }
    from flopshot.cameras.opencv_layer import OpenCvCameraLayer, OpenCvConfig

    return {
        c: OpenCvCameraLayer(
            locate,
            OpenCvConfig.for_mode(mode, stream_focus=stream_focus, rotation=rotations.get(c, 0)),
        )
        for c, locate in locators.items()
    }
