"""Camera models: the meaning of the UVC control Focus on each camera model (issue #26).

The FlopShot cameras select the stream mode or the trigger mode with the flag of the UVC
control "Focus" (Auto or Manual). The meaning of the flag is a property of the camera
model. This module is the only place that gives it. The model is the USB VID:PID.

| VID:PID | Model | Stream mode | Trigger mode | Source |
| --- | --- | --- | --- | --- |
| 32E4:9281 | Innomaker U20CAM-9281M | Auto | Manual | datasheet revision 1.0, section 3.1 |
| 0C45:636D | "USB Camera" of the owner | Manual | Auto | measured, 11 December 2026 |

The 0C45:636D cameras (measured with OpenCV CAP_DSHOW, 1280x800 MJPG, on two cameras):
Focus Manual gives a live picture (about 30 frames each second at 30 fps). Focus Auto
gives no frames: each read waits for the read time limit of DirectShow (1 s) and gives an
empty frame (all pixels 0). That "Auto is the trigger mode" is a conclusion from "no
frames". It is not proven with a trigger signal.

A camera of an unknown model: this module does not guess. The camera probe measures the
meaning (probe/focus.py), and the capture layer refuses the camera with a text that names
the VID:PID, unless a setting gives the meaning (`stream_focus`). The setting applies only
to a camera of an unknown model: for a known model a setting that differs from the table
is refused before the camera opens (`StreamFocusConflict`), and an equal setting changes
nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL

StreamFocus = Literal["auto", "manual"]
STREAM_FOCUS_VALUES: tuple[str, ...] = ("auto", "manual")

FLAG_NAMES: dict[int, str] = {FLAG_AUTO: "Auto", FLAG_MANUAL: "Manual"}

VidPid = tuple[str, str]


def flag_name(flag: int | None) -> str:
    """'Auto', 'Manual', or the number of an unexpected flag value."""
    if flag is None:
        return "not known"
    return FLAG_NAMES.get(flag, f"flags {flag}")


def other_flag(flag: int) -> int:
    return FLAG_MANUAL if flag == FLAG_AUTO else FLAG_AUTO


@dataclass(frozen=True)
class FocusMeaning:
    """Which flag of the Focus control gives the stream mode and which the trigger mode.

    source: "model" (the table of this module), "setting" (the user gave it) or
    "measured" (the camera probe found it).
    """

    stream_flag: int
    trigger_flag: int
    source: str
    trigger_proven: bool = False
    note: str = ""

    def __post_init__(self) -> None:
        if {self.stream_flag, self.trigger_flag} != {FLAG_AUTO, FLAG_MANUAL}:
            raise ValueError("the stream flag and the trigger flag must be Auto and Manual")

    def is_stream(self, flags: int | None) -> bool | None:
        """True if the flags show the stream mode. None if the flags are not known.

        Each value that is not the stream flag counts as "not stream": then the software
        sets the stream mode again. Thus an unexpected value never stays.
        """
        if flags is None:
            return None
        return bool(flags & self.stream_flag) and not flags & self.trigger_flag

    @property
    def stream_focus(self) -> StreamFocus:
        return "auto" if self.stream_flag == FLAG_AUTO else "manual"

    def to_dict(self) -> dict[str, Any]:
        return {
            "stream": flag_name(self.stream_flag),
            "trigger": flag_name(self.trigger_flag),
            "source": self.source,
            "trigger_proven": self.trigger_proven,
            "note": self.note,
        }

    def text(self) -> str:
        proven = "" if self.trigger_proven else " (trigger mode not proven with a trigger signal)"
        source = SOURCE_TEXTS.get(self.source, self.source)
        return (
            f"stream mode = Focus {flag_name(self.stream_flag)}, trigger mode = Focus "
            f"{flag_name(self.trigger_flag)}, from {source}{proven}"
        )


SOURCE_TEXTS: dict[str, str] = {
    "model": "the table of the camera models",
    "setting": "the setting",
    "measured": "the measurement of the probe",
}


def meaning_from_stream_focus(value: str, source: str = "setting") -> FocusMeaning:
    """The meaning from a setting: "auto" or "manual" is the flag of the stream mode."""
    text = value.strip().casefold()
    if text not in STREAM_FOCUS_VALUES:
        raise ValueError(f"stream focus must be 'auto' or 'manual', not {value!r}")
    stream = FLAG_AUTO if text == "auto" else FLAG_MANUAL
    return FocusMeaning(stream, other_flag(stream), source)


@dataclass(frozen=True)
class UsbCameraModel:
    vid_pid: VidPid
    name: str
    stream_flag: int
    trigger_flag: int
    trigger_proven: bool
    notes: str

    @property
    def usb_id(self) -> str:
        return f"{self.vid_pid[0]}:{self.vid_pid[1]}"

    def meaning(self) -> FocusMeaning:
        return FocusMeaning(
            self.stream_flag,
            self.trigger_flag,
            "model",
            self.trigger_proven,
            f"{self.usb_id} {self.name}: {self.notes}",
        )


CAMERA_MODELS: dict[VidPid, UsbCameraModel] = {
    ("32E4", "9281"): UsbCameraModel(
        ("32E4", "9281"),
        "Innomaker U20CAM-9281M",
        stream_flag=FLAG_AUTO,
        trigger_flag=FLAG_MANUAL,
        trigger_proven=False,
        notes=(
            "datasheet revision 1.0, section 3.1: clear the Auto box of Focus for the trigger "
            "mode; Auto (the default) is the stream mode. Not measured on a camera."
        ),
    ),
    ("0C45", "636D"): UsbCameraModel(
        ("0C45", "636D"),
        'USB Camera (name "USB Camera", the cameras of the owner)',
        stream_flag=FLAG_MANUAL,
        trigger_flag=FLAG_AUTO,
        trigger_proven=False,
        notes=(
            "measured 11 December 2026 with OpenCV CAP_DSHOW on two cameras: Focus Manual gives "
            "a live picture, Focus Auto gives no frames. Trigger mode not proven with a trigger "
            "signal: Auto = trigger mode is a conclusion from 'no frames'."
        ),
    ),
}


def usb_id_text(vid_pid: VidPid | None) -> str:
    return "not known" if vid_pid is None else f"{vid_pid[0]}:{vid_pid[1]}"


def model_for(vid_pid: VidPid | None) -> UsbCameraModel | None:
    if vid_pid is None:
        return None
    return CAMERA_MODELS.get((vid_pid[0].upper(), vid_pid[1].upper()))


class StreamFocusConflict(ValueError):
    """The setting stream_focus differs from the table for a known camera model."""


def focus_meaning_for(
    vid_pid: VidPid | None, stream_focus: str | None = None
) -> FocusMeaning | None:
    """The meaning of the Focus flag: the table for a known model, else the setting.

    The setting (stream_focus) applies to a camera of an unknown model only. For a known
    model a setting that differs from the table raises StreamFocusConflict (a wrong value
    would leave the camera in its no-frames mode); an equal setting gives the table meaning.
    None for an unknown model without a setting: do not guess.
    """
    if stream_focus is not None:
        meaning = meaning_from_stream_focus(stream_focus)  # raises ValueError for a bad value
    model = model_for(vid_pid)
    if model is not None:
        if stream_focus is not None and model.stream_flag != meaning.stream_flag:
            raise StreamFocusConflict(conflict_text(model, stream_focus))
        return model.meaning()
    return meaning if stream_focus is not None else None


def conflict_text(model: UsbCameraModel, stream_focus: str) -> str:
    return (
        f"The setting --camera-stream-focus {stream_focus.strip().casefold()} differs from the "
        f"table of the camera models for the model {model.usb_id} ({model.name}): its stream "
        f"mode is Focus {flag_name(model.stream_flag)}. The setting applies only to a camera "
        "of a model that the app does not know. Remove the setting (or give "
        f"{'auto' if model.stream_flag == FLAG_AUTO else 'manual'}). The camera was not opened."
    )


def unknown_model_text(vid_pid: VidPid | None, name: str | None = None) -> str:
    """The text when the meaning of the Focus flag is not known."""
    what = f"{name!r} " if name else ""
    return (
        f"The camera {what}(USB VID:PID {usb_id_text(vid_pid)}) is not a known camera model: "
        "the software does not know which flag of the UVC control Focus (Auto or Manual) gives "
        "the stream mode. It does not guess. Run flopshot-camera-probe to measure it, then "
        "give it with the option --camera-stream-focus auto or manual (or add the model to "
        "flopshot/cameras/models.py)."
    )


__all__ = [
    "CAMERA_MODELS",
    "UsbCameraModel",
    "FocusMeaning",
    "SOURCE_TEXTS",
    "STREAM_FOCUS_VALUES",
    "StreamFocusConflict",
    "conflict_text",
    "flag_name",
    "focus_meaning_for",
    "meaning_from_stream_focus",
    "model_for",
    "other_flag",
    "unknown_model_text",
    "usb_id_text",
]
