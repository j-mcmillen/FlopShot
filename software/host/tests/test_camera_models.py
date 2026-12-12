"""The table of the camera models (meaning of the Focus flag) and the rotation of the frames."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
import pytest

from flopshot.cameras import models, rotation
from flopshot.cameras.devices import FLOPSHOT_CAMERA_VID_PIDS, CameraDevice
from flopshot.cameras.payload import PIXELS_UNCHANGED, Converted
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL

# ----- the table of the camera models ------------------------------------------------------


def test_the_table_has_the_two_known_models() -> None:
    old = models.CAMERA_MODELS[("32E4", "9281")]
    new = models.CAMERA_MODELS[("0C45", "636D")]
    assert (old.stream_flag, old.trigger_flag) == (FLAG_AUTO, FLAG_MANUAL)  # datasheet
    assert (new.stream_flag, new.trigger_flag) == (FLAG_MANUAL, FLAG_AUTO)  # measured
    assert new.trigger_proven is False and "not proven" in new.notes.casefold()
    assert set(models.CAMERA_MODELS) == set(FLOPSHOT_CAMERA_VID_PIDS)


def test_the_meaning_of_the_0c45_model() -> None:
    meaning = models.focus_meaning_for(("0c45", "636d"))  # case does not matter
    assert meaning is not None and meaning.source == "model"
    assert meaning.is_stream(FLAG_MANUAL) is True
    assert meaning.is_stream(FLAG_AUTO) is False
    assert meaning.is_stream(FLAG_AUTO | FLAG_MANUAL) is False  # never an unexpected value
    assert meaning.is_stream(None) is None
    assert meaning.stream_focus == "manual"
    assert meaning.to_dict()["stream"] == "Manual"
    assert "not proven" in meaning.text()


def test_an_unknown_model_has_no_meaning() -> None:
    assert models.focus_meaning_for(("1234", "5678")) is None
    assert models.focus_meaning_for(None) is None
    text = models.unknown_model_text(("1234", "5678"), "Cam")
    assert "1234:5678" in text and "does not guess" in text
    assert "--camera-stream-focus" in text and "flopshot-camera-probe" in text


def test_the_setting_gives_the_meaning_and_has_priority() -> None:
    unknown = models.focus_meaning_for(("1234", "5678"), "manual")
    assert unknown is not None and unknown.source == "setting"
    assert unknown.stream_flag == FLAG_MANUAL and unknown.trigger_flag == FLAG_AUTO
    other = models.focus_meaning_for(("0C45", "636D"), "auto")
    assert other is not None and other.stream_flag == FLAG_AUTO
    assert "differs from the table" in other.note
    same = models.focus_meaning_for(("0C45", "636D"), "Manual")
    assert same is not None and same.note == ""
    with pytest.raises(ValueError):
        models.focus_meaning_for(None, "on")


def test_a_meaning_needs_both_flags() -> None:
    with pytest.raises(ValueError):
        models.FocusMeaning(FLAG_AUTO, FLAG_AUTO, "model")


def test_the_device_gives_its_vid_pid() -> None:
    device = CameraDevice(number=0, name="USB Camera", instance_id=r"USB\VID_0C45&PID_636D\SN0001")
    assert device.vid_pid == ("0C45", "636D") and device.is_flopshot_camera
    assert CameraDevice(number=0, name="cam").vid_pid is None


# ----- rotation ----------------------------------------------------------------------------


def grey(width: int = 8, height: int = 4) -> np.ndarray:
    return np.arange(width * height, dtype=np.uint8).reshape(height, width)


def converted(payload: Any, encoding: str = "png-gray8") -> Converted:
    return Converted(payload, encoding, 8, 4, "GREY", PIXELS_UNCHANGED, None)


def test_a_turn_by_180_degrees_is_lossless_and_contiguous() -> None:
    image = grey()
    turned = rotation.rotate_converted(converted(image), 180)
    assert turned.payload[0, 0] == image[-1, -1] and turned.payload[-1, -1] == image[0, 0]
    assert turned.payload.flags["C_CONTIGUOUS"]
    assert np.array_equal(rotation.turn_grey(turned.payload, 180), image)
    assert turned.pixels == PIXELS_UNCHANGED and turned.encoding == "png-gray8"
    same = converted(image)
    assert rotation.rotate_converted(same, 0) is same


def test_a_jpeg_frame_is_decoded_to_grey_for_the_turn() -> None:
    image = np.zeros((4, 8), dtype=np.uint8)
    image[0, 0] = 255
    ok, data = cv2.imencode(".png", image)  # lossless file that imdecode reads as JPEG does
    assert ok
    turned = rotation.rotate_converted(converted(data.tobytes(), "jpeg"), 180)
    assert turned.encoding == "png-gray8" and turned.payload.shape == (4, 8)
    assert turned.payload[-1, -1] == 255
    assert turned.pixels == "JPEG decoded to grey by OpenCV for the rotation"


@pytest.mark.parametrize("bad", [90, -180, "x", None, 1.5])
def test_a_rotation_other_than_0_or_180_is_refused(bad: object) -> None:
    with pytest.raises(ValueError):
        rotation.check_rotation(bad)


class DictStore:
    def __init__(self, values: dict[str, Any] | None = None) -> None:
        self.values = dict(values or {})
        self.synced = 0

    def value(self, key: str, defaultValue: Any = None) -> Any:  # noqa: N803 (Qt name)
        return self.values.get(key, defaultValue)

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802 (Qt name)
        self.values[key] = value

    def sync(self) -> None:
        self.synced += 1


def test_the_rotation_store_saves_and_loads() -> None:
    store = DictStore()
    assert rotation.load_rotations(store) == {"a": 0, "b": 0}
    assert rotation.load_rotations(None) == {"a": 0, "b": 0}
    rotation.save_rotation(store, "a", 180)
    assert store.values == {"cameras/a/rotation": 180} and store.synced == 1
    assert rotation.load_rotations(store) == {"a": 180, "b": 0}
    store.values["cameras/b/rotation"] = "180"  # an INI file gives text
    assert rotation.load_rotation(store, "b") == 180
    with pytest.raises(ValueError):
        rotation.save_rotation(store, "a", 90)


def test_a_damaged_stored_rotation_gives_0() -> None:
    store = DictStore({"cameras/a/rotation": "upside down", "cameras/b/rotation": "90"})
    assert rotation.load_rotations(store) == {"a": 0, "b": 0}
