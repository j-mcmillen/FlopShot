"""The frame, the payload conversion of OpenCV frames, JPEG headers and the test camera layer."""

from __future__ import annotations

import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from flopshot.cameras.interface import CameraDisconnected, CameraError, Frame, RawFrame
from flopshot.cameras.payload import PIXELS_UNCHANGED, from_opencv, jpeg_info
from flopshot.cameras.test_layer import (
    ImageFiles,
    SyntheticImages,
    TestCameraLayer,
    load_image_file,
    make_trigger_hook,
    synthetic_image,
)


def grey_ramp(width: int = 32, height: int = 16) -> np.ndarray:
    return (
        (np.arange(width * height, dtype=np.uint32) % 251).astype(np.uint8).reshape(height, width)
    )


def encode_jpeg(image: np.ndarray) -> bytes:
    ok, data = cv2.imencode(".jpg", image)
    assert ok
    return data.tobytes()


def strip_dht(data: bytes) -> bytes:
    """The same JPEG without its DHT segments (as some UVC cameras send MJPEG)."""
    out = bytearray(data[:2])
    i = 2
    while i < len(data):
        marker = data[i + 1]
        length = int.from_bytes(data[i + 2 : i + 4], "big")
        if marker == 0xDA:
            out += data[i:]
            break
        if marker != 0xC4:
            out += data[i : i + 2 + length]
        i += 2 + length
    return bytes(out)


# ----- frame -------------------------------------------------------------------------------


def test_frame_checks_its_payload() -> None:
    image = grey_ramp()
    frame = Frame("a", 0, 5, image, "png-gray8", 32, 16)
    assert frame.nbytes == 512
    jpeg = Frame("b", 1, 6, encode_jpeg(image), "jpeg", 32, 16)
    assert jpeg.nbytes == len(jpeg.payload)
    with pytest.raises(ValueError):
        Frame("c", 0, 0, image, "png-gray8", 32, 16)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Frame("a", 0, 0, image, "png-gray8", 16, 32)  # wrong size
    with pytest.raises(ValueError):
        Frame("a", 0, 0, image.astype(np.uint16), "png-gray8", 32, 16)
    with pytest.raises(ValueError):
        Frame("a", 0, 0, b"not a jpeg", "jpeg", 32, 16)
    with pytest.raises(ValueError):
        RawFrame(0, image, "png", 32, 16)  # type: ignore[arg-type]
    raw = RawFrame(7, image, "png-gray8", 32, 16)
    made = Frame.from_raw("b", 3, raw)
    assert (made.camera, made.sequence, made.t_ns) == ("b", 3, 7)
    assert made.payload is image


# ----- JPEG header -------------------------------------------------------------------------


def test_jpeg_info_reads_size_components_tables_and_end() -> None:
    data = encode_jpeg(grey_ramp(40, 24))
    info = jpeg_info(data)
    assert info is not None
    assert (info.width, info.height, info.components) == (40, 24, 1)
    assert info.has_huffman_tables
    assert info.end == len(data)
    no_dht = jpeg_info(strip_dht(data))
    assert no_dht is not None and not no_dht.has_huffman_tables
    assert jpeg_info(b"\x89PNG....") is None
    assert jpeg_info(b"\xff\xd8\xff") is None


# ----- OpenCV frames -----------------------------------------------------------------------


def test_raw_yuy2_gives_the_y_plane_unchanged() -> None:
    grey = grey_ramp()
    packed = np.dstack([grey, np.full_like(grey, 128)]).reshape(1, -1)
    out = from_opencv(packed, 32, 16)
    assert out.encoding == "png-gray8" and out.format == "YUY2"
    assert out.pixels == PIXELS_UNCHANGED
    assert np.array_equal(out.payload, grey)
    assert isinstance(out.payload, np.ndarray)
    assert out.payload.flags.owndata and out.payload.flags.c_contiguous


def test_raw_grey_and_nv12() -> None:
    grey = grey_ramp()
    out = from_opencv(grey.reshape(-1), 32, 16)
    assert out.format == "GREY" and np.array_equal(out.payload, grey)
    nv12 = np.concatenate([grey.reshape(-1), np.full(256, 128, dtype=np.uint8)])
    out = from_opencv(nv12.reshape(1, -1), 32, 16)
    assert out.format == "NV12" and np.array_equal(out.payload, grey)


def test_raw_jpeg_is_kept_unchanged() -> None:
    data = encode_jpeg(grey_ramp(40, 24))
    out = from_opencv(np.frombuffer(data, dtype=np.uint8).reshape(1, -1), 1280, 800)
    assert out.encoding == "jpeg" and out.format == "MJPG"
    assert out.payload == data
    assert (out.width, out.height) == (40, 24)  # from the JPEG header
    assert out.note is None


def test_raw_jpeg_padding_is_removed_and_missing_tables_are_noted() -> None:
    data = strip_dht(encode_jpeg(grey_ramp(40, 24)))
    padded = np.frombuffer(data + bytes(100), dtype=np.uint8)
    out = from_opencv(padded, 40, 24)
    assert out.payload == data
    assert out.note is not None and "100 bytes" in out.note and "Huffman" in out.note


def test_converted_frames_are_marked() -> None:
    grey = grey_ramp()
    bgr = np.dstack([grey, grey, grey])
    out = from_opencv(bgr, 32, 16, "YUY2")
    assert np.array_equal(out.payload, grey)
    assert out.format == "YUY2" and "converted from YUY2" in out.pixels
    out = from_opencv(bgr, 32, 16, "MJPG")
    assert "decoded from MJPG" in out.pixels
    colour = bgr.copy()
    colour[:, :, 2] = 255
    out = from_opencv(colour, 32, 16)
    assert out.payload.shape == (16, 32) and "BGR to grey" in out.pixels  # type: ignore[union-attr]
    yuyv = np.dstack([grey, np.full_like(grey, 128)])
    assert np.array_equal(from_opencv(yuyv, 32, 16).payload, grey)
    out = from_opencv(grey, 32, 16, "GREY")
    assert out.pixels == PIXELS_UNCHANGED and out.format == "GREY"


def test_frames_that_cannot_be_understood_raise() -> None:
    with pytest.raises(CameraError):
        from_opencv(np.zeros((16, 32), dtype=np.uint16), 32, 16)
    with pytest.raises(CameraError):
        from_opencv(np.zeros(100, dtype=np.uint8), 32, 16)
    with pytest.raises(CameraError):
        from_opencv(np.zeros((0,), dtype=np.uint8), 32, 16)
    with pytest.raises(CameraError):
        from_opencv(np.frombuffer(b"\xff\xd8\x00\x00garbage", dtype=np.uint8), 32, 16)


# ----- synthetic images and files ----------------------------------------------------------


def test_synthetic_image_has_bright_blobs_at_the_positions() -> None:
    positions = [(100, 80), (300, 200), (500, 120)]
    image = synthetic_image(640, 400, positions, radius=10, background=12, level=240)
    assert image.shape == (400, 640) and image.dtype == np.uint8
    for x, y in positions:
        assert image[y, x] == 240
    assert image[10, 10] == 12
    count, _ = cv2.connectedComponents((image > 128).astype(np.uint8))
    assert count - 1 == 3  # label 0 is the background


def test_synthetic_images_move_and_can_be_jpeg() -> None:
    source = SyntheticImages(320, 200, blobs=lambda i: [(50 + 20 * i, 100)], radius=6)
    first, encoding, width, height = source.image(0)
    second, _, _, _ = source.image(1)
    assert (encoding, width, height) == ("png-gray8", 320, 200)
    assert isinstance(first, np.ndarray) and isinstance(second, np.ndarray)
    assert first[100, 50] > 200 and second[100, 70] > 200 and second[100, 50] < 50
    jpeg = SyntheticImages(320, 200, blobs=[(160, 100)], encoding="jpeg")
    data, encoding, width, height = jpeg.image(0)
    assert encoding == "jpeg" and isinstance(data, bytes)
    info = jpeg_info(data)
    assert info is not None and (info.width, info.height) == (320, 200)
    noisy = SyntheticImages(64, 48, noise=5).image(0)[0]
    assert isinstance(noisy, np.ndarray) and noisy.std() > 0


def test_image_files_png_as_grey_and_jpeg_bytes_unchanged(tmp_path: Path) -> None:
    grey = synthetic_image(64, 48, [(20, 20)], radius=5)
    png = tmp_path / "cam_a_0.png"
    assert cv2.imwrite(str(png), grey)
    jpg = tmp_path / "cam_b_0.jpg"
    jpg.write_bytes(encode_jpeg(grey))
    payload, encoding, width, height = load_image_file(png)
    assert encoding == "png-gray8" and (width, height) == (64, 48)
    assert np.array_equal(payload, grey)
    payload, encoding, width, height = load_image_file(jpg)
    assert encoding == "jpeg" and payload == jpg.read_bytes() and (width, height) == (64, 48)
    source = ImageFiles([png, jpg])
    assert source.image(0)[1] == "png-gray8"
    assert source.image(1)[1] == "jpeg"
    assert source.image(2)[1] == "png-gray8"  # starts again
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    with pytest.raises(CameraError):
        load_image_file(bad)
    with pytest.raises(ValueError):
        ImageFiles([])


def test_layer_with_image_files_in_trigger_mode(tmp_path: Path) -> None:
    jpg = tmp_path / "frame.jpg"
    jpg.write_bytes(encode_jpeg(synthetic_image(64, 48, [(30, 30)])))
    layer = TestCameraLayer(ImageFiles([jpg]), trigger_delay_s=0.0)
    layer.open()
    layer.set_mode("trigger")
    assert layer.read(0.05) is None
    assert layer.trigger()
    raw = layer.read(0.5)
    assert raw is not None and raw.encoding == "jpeg" and raw.payload == jpg.read_bytes()
    assert layer.settings()["format"] == "test-files"


# ----- test layer --------------------------------------------------------------------------


def test_layer_needs_open_and_reports_unplug() -> None:
    layer = TestCameraLayer(SyntheticImages(32, 16))
    with pytest.raises(CameraError):
        layer.read(0.01)
    with pytest.raises(CameraError):
        layer.set_mode("trigger")
    layer.open()
    assert layer.is_alive()
    layer.unplug()
    assert layer.is_alive() is False
    with pytest.raises(CameraDisconnected):
        layer.read(0.01)
    layer.close()
    with pytest.raises(CameraError):
        layer.open()
    layer.plug()
    layer.open()
    assert layer.read(0.5) is not None  # stream mode after an open


def test_unplug_wakes_a_waiting_read() -> None:
    import threading

    layer = TestCameraLayer(SyntheticImages(32, 16))
    layer.open()
    layer.set_mode("trigger")
    errors: list[BaseException] = []

    def reader() -> None:
        try:
            layer.read(5.0)
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=reader)
    start = time.monotonic()
    thread.start()
    time.sleep(0.05)
    layer.unplug()
    thread.join(2.0)
    assert time.monotonic() - start < 1.0
    assert len(errors) == 1 and isinstance(errors[0], CameraDisconnected)


def test_layer_trigger_time_in_the_past_gives_the_frame_at_once() -> None:
    layer = TestCameraLayer(SyntheticImages(32, 16), trigger_delay_s=0.04)
    layer.open()
    layer.set_mode("trigger")
    layer.trigger(time.perf_counter_ns() - 100_000_000)
    start = time.perf_counter()
    assert layer.read(1.0) is not None
    assert time.perf_counter() - start < 0.03


def test_a_mode_change_forgets_the_triggers_in_progress() -> None:
    layer = TestCameraLayer(SyntheticImages(32, 16), trigger_delay_s=0.2)
    layer.open()
    layer.set_mode("trigger")
    assert layer.trigger()
    layer.set_mode("trigger")
    assert layer.read(0.4) is None


# ----- review fixes: payloads ----------------------------------------------------------------


def test_frame_payload_is_read_only() -> None:
    image = grey_ramp()
    frame = Frame("a", 0, 5, image, "png-gray8", 32, 16)
    assert not frame.payload.flags.writeable  # type: ignore[union-attr]
    with pytest.raises(ValueError):
        image[0, 0] = 1


def test_truncated_jpeg_gets_a_note() -> None:
    """Proof of the review: a JPEG without end marker was kept without a mark."""
    data = encode_jpeg(grey_ramp(40, 24))
    cut = np.frombuffer(data[: len(data) // 2], dtype=np.uint8).reshape(1, -1)
    out = from_opencv(cut, 1280, 800)
    assert out.encoding == "jpeg" and out.payload == data[: len(data) // 2]
    assert out.note == "no JPEG end marker: the frame can be incomplete"
    no_dht = strip_dht(data)
    out = from_opencv(np.frombuffer(no_dht[: len(no_dht) - 2], dtype=np.uint8), 40, 24)
    assert out.note is not None and "end marker" in out.note and "Huffman" in out.note


def test_raw_grey_that_starts_like_a_jpeg_uses_the_native_fourcc() -> None:
    """Proof of the review: a GREY frame that starts with 255, 216 was lost."""
    grey = np.full((16, 32), 50, np.uint8)
    grey[0, 0], grey[0, 1] = 0xFF, 0xD8
    out = from_opencv(grey.reshape(1, -1), 32, 16, "GREY")
    assert out.format == "GREY" and np.array_equal(out.payload, grey)
    out = from_opencv(grey.reshape(1, -1), 32, 16, "Y800")
    assert out.format == "Y800"
    with pytest.raises(CameraError):  # no FOURCC: the first bytes decide, as before
        from_opencv(grey.reshape(1, -1), 32, 16)
    data = encode_jpeg(grey_ramp(40, 24))
    out = from_opencv(np.frombuffer(data, dtype=np.uint8), 1280, 800, "MJPG")
    assert out.encoding == "jpeg"


def test_converted_frames_name_the_converter() -> None:
    bgr = np.dstack([grey_ramp()] * 3)
    out = from_opencv(bgr, 32, 16, "YUY2", "DirectShow")
    assert out.pixels == "converted from YUY2 to BGR by DirectShow, green channel"
    out = from_opencv(bgr, 32, 16, "MJPG", "DirectShow")
    assert out.pixels == "decoded from MJPG to BGR by DirectShow, green channel"


# ----- review fixes: test layer --------------------------------------------------------------


class SlowImages(SyntheticImages):
    """Image work of 20 ms (a large JPEG with noise takes about 9 to 13 ms)."""

    def image(self, index: int, t_ns: int = 0) -> tuple:
        time.sleep(0.02)
        return super().image(index, t_ns)


def test_frame_time_is_the_due_time_not_the_end_of_the_image_work() -> None:
    layer = TestCameraLayer(SlowImages(32, 16), trigger_delay_s=0.03)
    layer.open()
    layer.set_mode("trigger")
    for _ in range(3):
        at = time.perf_counter_ns()
        assert layer.trigger(at)
        raw = layer.read(1.0)
        assert raw is not None
        assert raw.t_ns == at + 30_000_000  # before the fix: 20 ms later
    layer.set_mode("stream")
    first = layer.read(1.0)
    second = layer.read(1.0)
    assert first is not None and second is not None
    assert second.t_ns - first.t_ns == round(1e9 / layer.fps)


class FrozenClock:
    def __init__(self) -> None:
        self.t = 10**12

    def __call__(self) -> int:
        return self.t


def test_read_ends_in_real_time_with_a_clock_that_does_not_advance() -> None:
    """scripts/exp_fakeclock.py of the review: read(0.1) did not return in 1 s."""
    clock = FrozenClock()
    layer = TestCameraLayer(SyntheticImages(32, 16), clock=clock)
    layer.open()
    layer.set_mode("trigger")
    start = time.monotonic()
    assert layer.read(0.1) is None
    assert time.monotonic() - start < 0.5
    # The clock advances: the frames are due by that clock.
    assert layer.trigger()  # at the time of the layer clock
    clock.t += 30_000_000
    raw = layer.read(0.1)
    assert raw is not None and raw.t_ns == clock.t


def test_trigger_hook_uses_the_clock_of_the_layers() -> None:
    clock = FrozenClock()
    layers = [TestCameraLayer(SyntheticImages(32, 16), clock=clock, trigger_delay_s=0.0)]
    layers.append(TestCameraLayer(SyntheticImages(32, 16), clock=clock, trigger_delay_s=0.0))
    for layer in layers:
        layer.open()
        layer.set_mode("trigger")
    hook = make_trigger_hook(*layers)
    hook(None)
    for layer in layers:
        raw = layer.read(0.1)
        assert raw is not None and raw.t_ns == clock.t
    with pytest.raises(ValueError):
        make_trigger_hook()


def test_trigger_drop_and_jitter() -> None:
    lossy = TestCameraLayer(SyntheticImages(32, 16), trigger_delay_s=0.0, trigger_drop=1.0)
    lossy.open()
    lossy.set_mode("trigger")
    assert lossy.trigger()  # the camera took it, but the frame is lost
    assert lossy.read(0.05) is None
    assert (lossy.triggers, lossy.dropped_triggers) == (1, 1)
    jitter = TestCameraLayer(
        SyntheticImages(32, 16), trigger_delay_s=0.01, trigger_jitter_s=0.01, seed=3
    )
    jitter.open()
    jitter.set_mode("trigger")
    delays = []
    for _ in range(5):
        at = time.perf_counter_ns() - 100_000_000  # in the past: no wait
        jitter.trigger(at)
        raw = jitter.read(0.5)
        assert raw is not None
        delays.append(raw.t_ns - at)
    assert all(10_000_000 <= d <= 20_000_000 for d in delays)
    assert len(set(delays)) > 1
    assert jitter.settings()["trigger_jitter_s"] == 0.01
    with pytest.raises(ValueError):
        TestCameraLayer(trigger_drop=1.5)


def test_blob_positions_as_a_function_of_the_frame_time() -> None:
    clock = FrozenClock()
    source = SyntheticImages(320, 200, blobs_at=lambda t: [(50 + (t - 10**12) / 1e6, 100)])
    layer = TestCameraLayer(source, clock=clock, trigger_delay_s=0.0)
    layer.open()
    layer.set_mode("trigger")
    clock.t += 40_000_000  # 40 ms later: x = 90
    layer.trigger()
    raw = layer.read(0.1)
    assert raw is not None and isinstance(raw.payload, np.ndarray)
    assert raw.payload[100, 90] > 200 and raw.payload[100, 50] < 50
    with pytest.raises(ValueError):
        SyntheticImages(blobs=[(1, 1)], blobs_at=lambda t: [])


def test_test_layer_settings_have_the_keys_of_the_core() -> None:
    layer = TestCameraLayer(SyntheticImages(32, 16))
    settings = layer.settings()
    assert settings["pixels"] == PIXELS_UNCHANGED
    assert settings["format"] == "test-synthetic" and settings["frame_note"] is None


def test_camera_service_modules_do_not_import_qt() -> None:
    import subprocess
    import sys

    code = (
        "import sys, flopshot.cameras.service, flopshot.cameras.test_layer; "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "sys.exit(1 if [m for m in sys.modules if m.split('.')[0] in qt] else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
