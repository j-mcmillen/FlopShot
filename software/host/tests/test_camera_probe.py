"""Camera probe with a fake camera backend: statistics, frames, modes, controls, trigger, report."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest
from fake_camera import (  # fast_empty_reads: an autouse fixture
    REAL_EMPTY_READ_MIN_S,
    FakeControls,
    FakeDevice,
    FakeWorld,
    fast_empty_reads,  # noqa: F401
)

from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.models import CAMERA_MODELS, FocusMeaning, flag_name
from flopshot.cameras.opencv_capture import fourcc_code, fourcc_text
from flopshot.cameras.probe import controls as ctl
from flopshot.cameras.probe import focus, measure, report, runner, trigger
from flopshot.cameras.probe.frames import analyse, jpeg_components, mean_level
from flopshot.cameras.probe.measure import OpenCamera, apply_mode, measure_mode
from flopshot.cameras.probe.modes import (
    DATASHEET_MODES,
    PRIORITY_MODES,
    Mode,
    compare_with_datasheet,
    plan_modes,
)
from flopshot.cameras.probe.report import RESULTS_FILE, SUMMARY_FILE
from flopshot.cameras.probe.stats import device_time_stats, interval_stats
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL
from flopshot.cameras.windows.mf import NativeMode


@pytest.fixture
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """Short times for the tests."""
    monkeypatch.setattr(measure, "WARMUP_S", 0.02)
    monkeypatch.setattr(ctl, "SETTLE_S", 0.02)
    monkeypatch.setattr(ctl, "LEVEL_S", 0.1)
    monkeypatch.setattr(trigger, "BEFORE_S", 0.15)
    monkeypatch.setattr(trigger, "WATCH_S", 0.4)
    monkeypatch.setattr(trigger, "QUIET_S", 0.15)
    monkeypatch.setattr(trigger, "RESUME_S", 2.0)


@pytest.fixture
def quick_msmf_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same CAP_MSMF BGR frames from the fake, made in less CPU time.

    FakeCapture._msmf_frame makes a BGR frame with np.dstack: about 6 ms for 1280x800. Then
    the fake gives at most about 150 fps, and on a busy computer less than 108 fps (90 % of
    120 fps): the verdict of the 120 fps mode becomes "slow". np.full gives the same frame
    in about 2 ms (the CAP_DSHOW frames of the fake). The fixture checks that the two
    frames are equal; the other output formats keep the code of the fake.
    """
    from fake_camera import FakeCapture

    real = FakeCapture._msmf_frame
    bgr_outputs = {fourcc_code("BGR3"), fourcc_code("RGB3")}

    def quick(self: FakeCapture, level: int, marker: int) -> np.ndarray:
        if not self.convert or self.output not in bgr_outputs:
            return real(self, level, marker)
        frame = np.full((self.height, self.width, 3), level, dtype=np.uint8)
        frame[0, 0, :] = marker
        return frame

    check = FakeCapture(FakeDevice("check"), msmf=True)
    check.width, check.height = 8, 5
    assert np.array_equal(quick(check, 7, 3), real(check, 7, 3))
    monkeypatch.setattr(FakeCapture, "_msmf_frame", quick)


# The two camera models of models.py. Each fake camera gives frames only with the stream flag
# of its model: the old code (stream mode = Focus Auto for each camera) fails the 0C45:636D
# cases.
MODELS = ["32E4:9281", "0C45:636D"]


def fake_of(model: str, **kwargs: object) -> tuple[FakeDevice, FocusMeaning]:
    vid, pid = model.split(":")
    meaning = CAMERA_MODELS[(vid, pid)].meaning()
    if model == "0C45:636D":
        return FakeDevice.model_0c45(**kwargs), meaning  # type: ignore[arg-type]
    return FakeDevice("a", **kwargs), meaning  # type: ignore[arg-type]


# ----- statistics --------------------------------------------------------------------------


def test_interval_stats_rate_jitter_and_gaps() -> None:
    period = 10_000_000  # 10 ms: 100 fps
    times = [i * period for i in range(101)]
    del times[50:52]  # two lost frames: one gap of 30 ms
    stats = interval_stats(times)
    assert stats["frames"] == 99
    assert stats["interval_ms_median"] == pytest.approx(10.0)
    assert stats["interval_ms_max"] == pytest.approx(30.0)
    assert stats["gaps"] == 1 and stats["estimated_lost"] == 2
    assert stats["fps"] == pytest.approx(98 / 1.0)
    assert stats["fps_from_median"] == pytest.approx(100.0)
    assert stats["jitter_ms"] > 0


def test_interval_stats_without_jitter_and_too_few_frames() -> None:
    stats = interval_stats([i * 8_333_333 for i in range(121)])
    assert stats["fps"] == pytest.approx(120.0, rel=1e-4)
    assert stats["jitter_ms"] == pytest.approx(0.0, abs=1e-3)
    assert stats["gaps"] == 0
    assert interval_stats([5]) == {"frames": 1, "fps": None}


def test_device_time_stats() -> None:
    arrival = [1_000_000_000 + i * 10_000_000 for i in range(20)]
    assert device_time_stats(arrival, [None] * 20) is None
    device = [1000.0 - 25.0 + i * 10.0 for i in range(20)]  # 25 ms before the arrival
    stats = device_time_stats(arrival, device)
    assert stats is not None and stats["usable"]
    assert stats["offset_ms_mean"] == pytest.approx(25.0)
    assert stats["fps"] == pytest.approx(100.0)
    backwards = device_time_stats(arrival[:3], [5.0, 4.0, 6.0])
    assert backwards is not None and backwards["usable"] is False


# ----- frames ------------------------------------------------------------------------------


def test_analyse_bgr_grey_and_colour() -> None:
    grey = np.random.default_rng(1).integers(0, 255, (40, 64), dtype=np.uint8)
    info, out = analyse(np.dstack([grey] * 3), 64, 40)
    assert info["kind"] == "bgr-grey" and info["max_channel_difference"] == 0
    assert info["channels"] == 3 and info["size_matches"] is True
    assert out is not None and np.array_equal(out, grey)
    colour = np.dstack([grey, grey // 2, grey])
    info, out = analyse(colour, 64, 40)
    assert info["kind"] == "bgr-colour" and out is not None and out.shape == (40, 64)


def test_analyse_grey_yuyv_and_raw() -> None:
    y = np.full((40, 64), 77, dtype=np.uint8)
    info, out = analyse(y, 64, 40)
    assert info["kind"] == "grey" and out is y
    packed = np.dstack([y, np.full_like(y, 128)])
    info, out = analyse(packed, 64, 40)
    assert info["kind"] == "yuy2" and info["chroma_mean_abs"] == 0
    assert out is not None and np.array_equal(out, y)
    raw = packed.reshape(1, -1)
    info, out = analyse(raw, 64, 40)
    assert info["kind"] == "yuy2-raw" and out is not None and out.shape == (40, 64)
    info, out = analyse(np.zeros((1, 17), np.uint8), 64, 40)
    assert info["kind"] == "raw-unknown" and out is None
    assert analyse(None)[0] == {"kind": "empty"}
    assert mean_level(y) == pytest.approx(77.0)


def test_analyse_raw_jpeg_counts_components() -> None:
    grey = np.random.default_rng(2).integers(0, 255, (48, 64), dtype=np.uint8)
    ok, data = cv2.imencode(".jpg", grey)
    assert ok
    info, out = analyse(data.reshape(1, -1), 64, 48)
    assert info["kind"] == "jpeg" and info["jpeg_components"] == 1
    assert out is not None and out.shape == (48, 64)
    ok, colour = cv2.imencode(".jpg", np.dstack([grey] * 3))
    assert jpeg_components(colour.tobytes()) == 3
    assert jpeg_components(b"\x00\x01") is None


# ----- modes -------------------------------------------------------------------------------


def test_fourcc_helpers() -> None:
    assert fourcc_code("MJPG") == cv2.VideoWriter.fourcc(*"MJPG")
    assert fourcc_text(fourcc_code("YUY2")) == "YUY2"
    assert fourcc_text(0) == "0x00000000"
    with pytest.raises(ValueError):
        fourcc_code("MJPEG")


def test_mode_table_from_datasheet() -> None:
    plan = plan_modes(None)
    assert plan[: len(PRIORITY_MODES)] == list(PRIORITY_MODES)
    assert plan[0].label == "1280x800 MJPG 120 fps" and plan[0].priority
    keys = [m.key for m in plan]
    assert len(keys) == len(set(keys))
    # One entry for each (format, size) of the datasheet, at the highest rate.
    sizes = {(m.fourcc, m.width, m.height) for m in plan}
    assert sizes == set(DATASHEET_MODES)
    extra = [m for m in plan if not m.priority]
    assert all(m.fps == max(DATASHEET_MODES[(m.fourcc, m.width, m.height)]) for m in extra)


def _native(fmt: str, w: int, h: int, fps: int) -> NativeMode:
    return NativeMode(0, 0, fmt, w, h, fps, 1)


def test_mode_table_from_camera_list() -> None:
    reported = [
        _native("MJPG", 1280, 800, 120),
        _native("MJPG", 1280, 800, 30),
        _native("YUY2", 1280, 800, 10),
        _native("NV12", 640, 400, 30),
    ]
    plan = plan_modes(reported)
    extra = [m for m in plan if not m.priority]
    assert [(m.fourcc, m.width, m.height, m.fps, m.source) for m in extra] == [
        ("NV12", 640, 400, 30, "camera")
    ]
    diff = compare_with_datasheet(reported)
    assert "1280x800 MJPG at 10, 15 fps" in diff["in_datasheet_not_reported"]
    assert diff["reported_not_in_datasheet"] == ["640x400 NV12 at 30 fps"]


# ----- measurement -------------------------------------------------------------------------


def test_apply_mode_order_depends_on_backend() -> None:
    world = FakeWorld({"DSHOW": {0: FakeDevice("a")}, "MSMF": {0: FakeDevice("b")}})
    mode = PRIORITY_MODES[0]
    dshow = [s["property"] for s in apply_mode(world.open(0, cv2.CAP_DSHOW), "DSHOW", mode)]
    msmf = [s["property"] for s in apply_mode(world.open(0, cv2.CAP_MSMF), "MSMF", mode)]
    assert dshow == ["fps", "frame_width", "frame_height", "fourcc"]
    assert msmf == ["fourcc", "frame_width", "frame_height", "fps"]


def test_measure_mode_rate_and_verdict(fast: None) -> None:
    device = FakeDevice("a", speedup=1.0)
    world = FakeWorld({"DSHOW": {0: device}})
    result, grey = measure_mode(world.open, 0, "DSHOW", Mode("MJPG", 64, 40, 100, "test"), 0.5)
    assert result["verdict"] == "ok"
    assert result["stats"]["fps"] == pytest.approx(100, rel=0.15)
    assert result["frame"]["kind"] == "bgr-grey" and result["frame"]["size_matches"]
    assert result["readback"]["fourcc"] == "MJPG"
    assert grey is not None and grey.shape == (40, 64)
    assert result["close"] == {"released": True}
    # The fake gives YUY2 above 640x480 at 10 fps only: the 20 fps request is slow.
    slow, _ = measure_mode(world.open, 0, "DSHOW", Mode("YUY2", 1280, 800, 20, "seller"), 0.5)
    assert slow["verdict"] == "slow"
    missing, _ = measure_mode(world.open, 3, "DSHOW", PRIORITY_MODES[0], 0.2)
    assert missing["error"] == "the camera did not open"


def test_fake_msmf_selects_the_native_mode_by_size_then_rate() -> None:
    world = FakeWorld({"MSMF": {0: FakeDevice("a")}})
    cap = world.open(0, cv2.CAP_MSMF)
    steps = apply_mode(cap, "MSMF", Mode("YUY2", 1280, 800, 20, "seller"))
    assert [s["ok"] for s in steps] == [False, True, True, True]  # FOURCC YUY2 refused
    # Same size: MJPG at 15 fps is nearer to 20 fps than YUY2 at 10 fps.
    assert (cap.width, cap.height, cap.fps) == (1280, 800, 15.0)
    assert fourcc_text(cap.get(cv2.CAP_PROP_FOURCC)) == "0x00000014"  # RGB24 output
    assert cap.set(cv2.CAP_PROP_FOURCC, fourcc_code("GREY")) is True


def test_format_experiments_use_the_msmf_output_fourccs(fast: None) -> None:
    experiments = {name: (prop, value) for name, prop, value in measure.FORMAT_EXPERIMENTS}
    assert experiments["format_grey"] == (cv2.CAP_PROP_FORMAT, 1497715271)
    assert experiments["format_yuyv"] == (cv2.CAP_PROP_FORMAT, 1448695129)
    assert experiments["negative_control_-1"] == (cv2.CAP_PROP_FORMAT, -1)
    world = FakeWorld({"MSMF": {0: FakeDevice("a")}, "DSHOW": {0: FakeDevice("b")}})
    mode = Mode("MJPG", 64, 40, 30, "test")
    msmf = {
        name: measure.format_experiment(world.open, 0, "MSMF", mode, name, prop, value)
        for name, prop, value in measure.FORMAT_EXPERIMENTS
    }
    assert msmf["default"]["frame"]["kind"] == "bgr-grey"
    assert msmf["convert_rgb_0"]["frame"]["kind"] == "jpeg"
    assert msmf["format_grey"]["set_ok"] is True
    assert msmf["format_grey"]["frame"]["kind"] == "grey"
    assert msmf["format_yuyv"]["set_ok"] is True
    assert msmf["format_yuyv"]["frame"]["kind"] == "yuy2"
    assert msmf["negative_control_-1"]["set_ok"] is False
    dshow = measure.format_experiment(
        world.open, 0, "DSHOW", mode, "format_grey", *experiments["format_grey"]
    )
    assert dshow["set_ok"] is False


@pytest.mark.parametrize(
    ("native", "kind", "fourcc"),
    [
        (None, "jpeg", "MJPG"),  # the datasheet list: MJPG first, so MJPG wins the tie
        ([("YUY2", 1280, 800, 10.0), ("MJPG", 1280, 800, 10.0)], "yuy2-raw", "YUY2"),
    ],
)
def test_measure_mode_msmf_records_the_native_format(
    fast: None, native: list | None, kind: str, fourcc: str
) -> None:
    device = FakeDevice("a", speedup=10.0, native=native)
    world = FakeWorld({"MSMF": {0: device}, "DSHOW": {0: device}})
    mode = Mode("YUY2", 1280, 800, 10, "datasheet")
    result, _ = measure_mode(world.open, 0, "MSMF", mode, 0.2)
    assert result["verdict"] == "ok"
    assert result["native_kind"] == kind
    assert result["native"]["fourcc"] == fourcc and result["native"]["set_ok"] is True
    line = report._mode_line(result)
    assert line.strip().startswith(f"1280x800 YUY2 10 fps -> native {kind} ({fourcc})")
    dshow, _ = measure_mode(world.open, 0, "DSHOW", mode, 0.2)
    assert "native_kind" not in dshow and "native" not in report._mode_line(dshow)


def test_measure_mode_msmf_without_frames_skips_the_native_check(
    fast: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fake_camera import FakeCapture

    monkeypatch.setattr(FakeCapture, "read", lambda self: (False, None))
    world = FakeWorld({"MSMF": {0: FakeDevice("a")}})
    result, _ = measure_mode(world.open, 0, "MSMF", PRIORITY_MODES[0], 0.2)
    assert result["verdict"] == "no-frames" and result["native_kind"] is None
    assert "not checked" in result["native"]["error"]
    assert world.captures[0].convert is True  # CONVERT_RGB not changed


# ----- controls ----------------------------------------------------------------------------


def test_evaluate_levels() -> None:
    assert ctl.evaluate_levels([(-10, 5.0), (-8, 20.0), (-6, 80.0)])["verdict"] == "works"
    assert ctl.evaluate_levels([(-10, 40.0), (-8, 40.5), (-6, 41.0)])["verdict"] == "no change"
    assert ctl.evaluate_levels([(-10, 1.0), (-8, 1.5), (-6, 2.0)])["verdict"] == "too dark to judge"
    assert ctl.evaluate_levels([(-10, 255.0), (-6, 255.0)])["verdict"] == "saturated"
    assert ctl.evaluate_levels([(-10, 50.0), (-8, 10.0), (-6, 90.0)])["verdict"] == "not monotonic"
    assert ctl.evaluate_levels([(-10, None)])["verdict"] == "not enough data"
    assert ctl.evaluate_levels([(-10, 20.0), (-8, 80.0), (-6, 255.0)])["verdict"] == "works"


def test_choose_settings() -> None:
    assert ctl.choose_exposures(-13, -1) == [-10, -8, -6]
    assert ctl.choose_exposures(-7, -1) == [-7, -6]
    assert ctl.choose_exposures(None, None) == [-10, -8, -6]
    assert ctl.choose_exposures(1, 5000) == [101, 501, 2001]
    assert ctl.choose_gains(0, 100) == [0, 50, 100]
    assert ctl.choose_gains(None, None) == list(ctl.DEFAULT_GAINS)


def test_exposure_and_gain_change_the_brightness(fast: None) -> None:
    device = FakeDevice("a", speedup=5.0)
    world = FakeWorld({"DSHOW": {0: device}})
    controls = FakeControls(device)
    before = controls.read_all()
    with OpenCamera(world.open, 0, "DSHOW") as cam:
        apply_mode(cam.cap, "DSHOW", Mode("MJPG", 64, 40, 100, "test"))
        result = ctl.exposure_gain_test(cam, "DSHOW", controls, before, (64, 40))
    assert result["manual_exposure_set"] is True
    assert result["exposure_check"]["verdict"] == "works"
    assert result["gain_check"]["verdict"] == "works"
    first = result["exposure"][0]
    assert first["readback"]["device"] == {"value": -10, "flags": FLAG_MANUAL, "auto": False}
    assert first["exposure_s_if_log2"] == pytest.approx(2.0**-10)
    device.exposure_works = False
    with OpenCamera(world.open, 0, "DSHOW") as cam:
        apply_mode(cam.cap, "DSHOW", Mode("MJPG", 64, 40, 100, "test"))
        result = ctl.exposure_gain_test(cam, "DSHOW", controls, before, (64, 40))
    assert result["exposure_check"]["verdict"] == "no change"


@pytest.mark.parametrize("model", MODELS)
def test_restore_device_sets_changed_controls_back_and_focus_to_the_stream_flag(
    model: str,
) -> None:
    device, meaning = fake_of(model)
    controls = FakeControls(device)
    device.controls["focus"][1] = meaning.trigger_flag  # the camera starts in trigger mode
    before = controls.read_all()
    controls.set("exposure", -11, FLAG_MANUAL)
    controls.set("gain", 90, FLAG_MANUAL)
    actions = ctl.restore_device(controls, before, meaning)
    assert {a["control"] for a in actions} == {"exposure", "gain", "focus"}
    assert all(a["ok"] for a in actions)
    assert device.state()["exposure"] == (-6, FLAG_AUTO)  # the exposure flag keeps its meaning
    assert device.state()["gain"] == (10, FLAG_MANUAL)
    assert device.state()["focus"] == (1, meaning.stream_flag)
    assert not device.trigger_mode
    assert device.state()["low_light_compensation"] == (1, FLAG_MANUAL)  # never set
    assert ctl.restore_device(controls, before, meaning) == []


def test_restore_device_of_an_unknown_model_gives_focus_its_first_flags() -> None:
    device = FakeDevice.model_0c45()
    controls = FakeControls(device)
    before = controls.read_all()  # Focus Manual: the stream mode of this camera
    device.controls["focus"][1] = FLAG_AUTO
    actions = ctl.restore_device(controls, before, None)
    assert actions == [{"control": "focus", "value": 1, "flags": FLAG_MANUAL, "ok": True}]
    assert not device.trigger_mode


@pytest.mark.parametrize("model", MODELS)
def test_restore_device_sets_the_stream_flag_if_the_first_reading_failed(model: str) -> None:
    from flopshot.cameras.windows.dshow import ControlState

    device, meaning = fake_of(model)
    stream, trigger_flag = meaning.stream_flag, meaning.trigger_flag
    controls = FakeControls(device)
    before = controls.read_all()
    before["focus"] = ControlState("focus", "fake", default=1, error="Get failed")
    device.controls["focus"][1] = trigger_flag  # trigger mode
    actions = ctl.restore_device(controls, before, meaning)
    assert actions == [{"control": "focus", "value": 1, "flags": stream, "ok": True}]
    assert not device.trigger_mode
    assert ctl.restore_device(controls, before, meaning) == []  # stream mode now

    # Also if the reading now fails: the default of the recorded state gives the value.
    class NoReadAll(FakeControls):
        def read_all(self) -> dict:
            raise OSError("read failed")

    device.controls["focus"][1] = trigger_flag
    actions = ctl.restore_device(NoReadAll(device), before, meaning)
    assert actions[-1]["control"] == "focus" and actions[-1]["ok"] is True
    assert not device.trigger_mode
    # No recorded focus at all: the value comes from Get.
    device.controls["focus"][1] = trigger_flag
    del before["focus"]
    actions = ctl.restore_device(NoReadAll(device), before, meaning)
    assert actions[-1] == {"control": "focus", "value": 1, "flags": stream, "ok": True}
    assert not device.trigger_mode


@pytest.mark.parametrize("model", MODELS)
def test_ensure_stream_mode(model: str) -> None:
    device, meaning = fake_of(model)
    controls = FakeControls(device)
    assert ctl.ensure_stream_mode(controls, meaning) is None
    device.controls["focus"][1] = meaning.trigger_flag
    assert ctl.ensure_stream_mode(controls, meaning) is not None
    assert not device.trigger_mode
    assert device.controls["focus"][1] == meaning.stream_flag


def test_mapping_check_finds_the_device_of_the_index() -> None:
    a, b = FakeDevice("a"), FakeDevice("b")
    world = FakeWorld({"MSMF": {0: b, 1: a}})
    all_controls = {"camera0": FakeControls(a), "camera1": FakeControls(b)}
    good = ctl.mapping_check(world.open(1, cv2.CAP_MSMF), "camera0", all_controls, (-64, 64, 1))
    assert good["verified"] is True and good["changed"] == ["camera0"]
    wrong = ctl.mapping_check(world.open(0, cv2.CAP_MSMF), "camera0", all_controls, (-64, 64, 1))
    assert wrong["verified"] is False and wrong["changed"] == ["camera1"]
    assert a.state()["brightness"] == b.state()["brightness"] == (0, FLAG_MANUAL)


# ----- trigger mode ------------------------------------------------------------------------


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("backend", ["DSHOW", "MSMF"])
@pytest.mark.parametrize("with_controls", [True, False])
def test_trigger_check_frames_stop_and_come_back(
    fast: None, backend: str, model: str, with_controls: bool
) -> None:
    # The 0C45:636D fake gives an empty frame each 0.1 s in trigger mode (CAP_DSHOW): such a
    # frame is not a frame of the camera.
    device, meaning = fake_of(model, trigger_wait_s=0.1)
    world = FakeWorld({backend: {0: device}})
    controls = FakeControls(device) if with_controls else None
    with OpenCamera(world.open, 0, backend) as cam:
        apply_mode(cam.cap, backend, Mode("MJPG", 64, 40, 60, "test"))
        result = trigger.trigger_check(cam, backend, controls, meaning)
    assert result["frames_stopped"] is True
    assert "trigger_mode_confirmed" not in result  # only the stop of the frames is measured
    assert result["frames_stopped_note"] == trigger.FRAMES_STOPPED_NOTE
    # The device call first (it stopped the frames of the real cameras), else OpenCV.
    method = result["attempts"][0]["method"]
    assert method.startswith("device") if with_controls else method == f"OpenCV {backend}"
    assert result["frames_stopped_with"] == [method] and len(result["attempts"]) == 1
    if with_controls:
        after_set = result["attempts"][0]["focus_after_set"]["device"]
        assert after_set["stream"] is False and after_set["flags"] == meaning.trigger_flag
    if model == "0C45:636D" and backend == "DSHOW":
        assert result["attempts"][0]["watch"]["empty_frames"] >= 2
    assert result["stream_resumed"] is True
    assert device.state()["focus"] == (1, meaning.stream_flag)


def test_trigger_check_of_an_unknown_model_is_not_done(fast: None) -> None:
    device = FakeDevice.model_0c45()
    world = FakeWorld({"DSHOW": {0: device}})
    with OpenCamera(world.open, 0, "DSHOW") as cam:
        result = trigger.trigger_check(cam, "DSHOW", FakeControls(device), None)
    assert "not known" in result["error"] and "attempts" not in result
    assert device.state()["focus"] == (1, FLAG_MANUAL) and not device.trigger_mode


class IgnoredFocusControls(FakeControls):
    """The device call of Focus changes nothing (the frames go on)."""

    def set(self, name: str, value: int, flags: int) -> None:
        if name != "focus":
            super().set(name, value, flags)


@pytest.mark.parametrize("model", MODELS)
def test_trigger_check_uses_opencv_if_the_device_call_does_not_stop_the_frames(
    fast: None, model: str
) -> None:
    device, meaning = fake_of(model)
    world = FakeWorld({"DSHOW": {0: device}})
    with OpenCamera(world.open, 0, "DSHOW") as cam:
        result = trigger.trigger_check(cam, "DSHOW", IgnoredFocusControls(device), meaning)
    methods = [a["method"] for a in result["attempts"]]
    assert methods[0].startswith("device") and methods[1] == "OpenCV DSHOW"
    assert result["attempts"][0]["watch"]["stopped"] is False
    assert result["frames_stopped_with"] == ["OpenCV DSHOW"] and result["frames_stopped"]
    assert not device.trigger_mode and result["stream_resumed"] is True


@pytest.mark.parametrize("model", MODELS)
def test_trigger_check_reports_frames_that_do_not_stop(fast: None, model: str) -> None:
    """As the 0C45:636D cameras in MJPG 1280x800 at 120 fps: Focus reads back the trigger
    flag, but the frames go on."""
    device, meaning = fake_of(model)
    device.streams_in_trigger = True
    world = FakeWorld({"DSHOW": {0: device}})
    with OpenCamera(world.open, 0, "DSHOW") as cam:
        result = trigger.trigger_check(cam, "DSHOW", FakeControls(device), meaning)
    assert result["frames_stopped"] is False and result["frames_stopped_with"] == []
    assert len(result["attempts"]) == 2
    assert all(a["focus_after_set"]["device"]["stream"] is False for a in result["attempts"])
    assert device.state()["focus"] == (1, meaning.stream_flag)
    text = "\n".join(report._backend_lines("DSHOW", {"index": 0, "trigger": result}))
    assert "frames stopped with the trigger flag: no" in text
    assert trigger.FRAMES_STOPPED_NOTE in text


class FocusFailsOnce(FakeControls):
    """The first Set of Focus changes the flag, then raises (a driver error)."""

    failed = False

    def set(self, name: str, value: int, flags: int) -> None:
        super().set(name, value, flags)
        if name == "focus" and not self.failed:
            self.failed = True
            raise RuntimeError("driver error")


@pytest.mark.parametrize("model", MODELS)
def test_trigger_check_restores_stream_mode_after_an_error(fast: None, model: str) -> None:
    device, meaning = fake_of(model)
    world = FakeWorld({"DSHOW": {0: device}})
    with OpenCamera(world.open, 0, "DSHOW") as cam:
        # The switch happens, then the call fails.
        result = trigger.trigger_check(cam, "DSHOW", FocusFailsOnce(device), meaning)
    assert "driver error" in result["error"]
    assert not device.trigger_mode
    assert device.state()["focus"] == (1, meaning.stream_flag)


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("with_controls", [True, False])
def test_trigger_check_restores_stream_mode_on_interrupt(
    fast: None, monkeypatch: pytest.MonkeyPatch, with_controls: bool, model: str
) -> None:
    device, meaning = fake_of(model)
    world = FakeWorld({"MSMF": {0: device}})
    real_watch = trigger.watch
    calls = []

    def watch_then_stop(*args: object, **kwargs: object) -> dict:
        calls.append(device.trigger_mode)
        if len(calls) == 1:
            return real_watch(*args, **kwargs)  # type: ignore[arg-type]
        raise KeyboardInterrupt  # Ctrl+C while the camera is in trigger mode

    monkeypatch.setattr(trigger, "watch", watch_then_stop)
    controls = FakeControls(device) if with_controls else None
    with OpenCamera(world.open, 0, "MSMF") as cam, pytest.raises(KeyboardInterrupt):
        trigger.trigger_check(cam, "MSMF", controls, meaning)
    assert calls == [False, True]
    assert not device.trigger_mode


@pytest.mark.parametrize("model", MODELS)
def test_trigger_check_needs_frames_first(fast: None, model: str) -> None:
    device, meaning = fake_of(model)
    device.controls["focus"][1] = meaning.trigger_flag  # no frames
    world = FakeWorld({"DSHOW": {0: device}})
    with OpenCamera(world.open, 0, "DSHOW") as cam:
        result = trigger.trigger_check(cam, "DSHOW", FakeControls(device), meaning)
        device.controls["focus"][1] = meaning.stream_flag  # let the waiting read finish
    assert "check not done" in result["error"]
    assert "attempts" not in result


# ----- the meaning of the Focus flag by measurement (unknown camera model) -----------------


@pytest.mark.parametrize("model", MODELS)
def test_focus_measurement_finds_the_stream_flag(fast: None, model: str) -> None:
    device, expected = fake_of(model, trigger_wait_s=0.1)
    world = FakeWorld({"DSHOW": {0: device}})
    meaning, result = focus.measure_focus_meaning(
        world.open, 0, "DSHOW", Mode("MJPG", 64, 40, 60, "test"), FakeControls(device), 0.5, 0.05
    )
    assert meaning is not None and meaning.source == "measured"
    assert (meaning.stream_flag, meaning.trigger_flag) == (
        expected.stream_flag,
        expected.trigger_flag,
    )
    assert meaning.trigger_proven is False
    assert "only Focus" in result["reason"]
    # The camera ends in the stream mode that the measurement found.
    assert device.state()["focus"] == (1, expected.stream_flag) and not device.trigger_mode
    flags = {step["flag"]: step["watch"] for step in result["flags"]}
    assert flags[flag_name(expected.trigger_flag)]["frames"] < focus.MIN_FRAMES


def test_focus_measurement_without_device_access(fast: None) -> None:
    device = FakeDevice.model_0c45(trigger_wait_s=0.1)
    world = FakeWorld({"DSHOW": {0: device}})
    meaning, _ = focus.measure_focus_meaning(
        world.open, 0, "DSHOW", Mode("MJPG", 64, 40, 60, "test"), None, 0.5, 0.05
    )
    assert meaning is not None and meaning.stream_flag == FLAG_MANUAL
    assert not device.trigger_mode


@pytest.mark.parametrize("first", [FLAG_AUTO, FLAG_MANUAL])
def test_focus_measurement_without_device_access_puts_the_first_flag_back_after_ctrl_c(
    fast: None, monkeypatch: pytest.MonkeyPatch, first: int
) -> None:
    """Before the review fix (F3): without device access the first flag was not known, and
    an interrupt in the Auto step left a 0C45:636D-like camera in Focus Auto (no frames)."""
    device = FakeDevice.model_0c45(trigger_wait_s=0.1)
    device.controls["focus"][1] = first
    world = FakeWorld({"DSHOW": {0: device}})
    real_watch = focus.watch
    calls: list[int] = []

    def watch_then_stop(*args: object, **kwargs: object) -> dict:
        calls.append(device.controls["focus"][1])
        if len(calls) == 2:  # the measurement of the Auto step (after its settle time)
            raise KeyboardInterrupt
        return real_watch(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(focus, "watch", watch_then_stop)
    with pytest.raises(KeyboardInterrupt):
        focus.measure_focus_meaning(
            world.open, 0, "DSHOW", Mode("MJPG", 64, 40, 60, "test"), None, 0.3, 0.05
        )
    assert calls[-1] == FLAG_AUTO  # interrupted in the Auto step
    assert device.controls["focus"][1] == first


def test_focus_measurement_without_device_access_and_without_the_flag_is_not_done(
    fast: None,
) -> None:
    """CAP_MSMF get() gives the default, not the flag: the probe could not put it back."""
    device = FakeDevice.model_0c45(trigger_wait_s=0.1)
    world = FakeWorld({"MSMF": {0: device}})
    meaning, result = focus.measure_focus_meaning(
        world.open, 0, "MSMF", Mode("MJPG", 64, 40, 60, "test"), None, 0.3, 0.05
    )
    assert meaning is None and "cannot be read" in result["error"]
    assert "flags" not in result  # no flag was changed
    assert device.controls["focus"][1] == FLAG_MANUAL


def test_focus_measurement_of_a_dark_camera_finds_the_stream_flag(fast: None) -> None:
    """Before the review fix (F1): dark frames (all pixels 0, fast) counted as empty frames,
    and the measurement gave "no flag gives frames"."""
    device = FakeDevice.model_0c45(trigger_wait_s=0.1, dark=True)
    world = FakeWorld({"DSHOW": {0: device}})
    meaning, result = focus.measure_focus_meaning(
        world.open, 0, "DSHOW", Mode("MJPG", 64, 40, 60, "test"), FakeControls(device), 0.4, 0.05
    )
    assert meaning is not None and meaning.stream_flag == FLAG_MANUAL, result


def test_focus_measurement_without_a_result_restores_the_first_flags(fast: None) -> None:
    device = FakeDevice.model_0c45(trigger_wait_s=0.1)
    device.stream_flag = FLAG_AUTO | FLAG_MANUAL  # frames with both flags: no trigger mode
    world = FakeWorld({"DSHOW": {0: device}})
    meaning, result = focus.measure_focus_meaning(
        world.open, 0, "DSHOW", Mode("MJPG", 64, 40, 60, "test"), FakeControls(device), 0.4, 0.05
    )
    assert meaning is None and "both flags give frames" in result["reason"]
    assert device.state()["focus"] == (1, FLAG_MANUAL)  # the first flag


# ----- empty reads and dark frames in the mode measurement (review of PR #200, F1 and F4) --


def test_the_mode_measurement_does_not_count_empty_frames(fast: None) -> None:
    """Before the fix: "slow, 4.9 fps, level 0" for a camera that sent nothing."""
    device = FakeDevice.model_0c45(trigger_wait_s=0.1)
    device.controls["focus"][1] = FLAG_AUTO  # no frames, empty reads only
    world = FakeWorld({"DSHOW": {0: device}})
    result, _ = measure_mode(world.open, 0, "DSHOW", Mode("MJPG", 64, 40, 60, "test"), 0.3)
    device.controls["focus"][1] = FLAG_MANUAL
    assert result["verdict"] == "no-frames"
    assert result["empty_frames"] >= measure.MAX_CONSECUTIVE_FAILURES
    assert result["read_failures"] == 0 and result["stalled"] is True
    line = report._mode_line(result)
    assert "no-frames" in line and f"empty frames {result['empty_frames']}" in line


def test_the_mode_measurement_counts_dark_frames(fast: None) -> None:
    device = FakeDevice.model_0c45(trigger_wait_s=0.1, dark=True)
    world = FakeWorld({"DSHOW": {0: device}})
    result, grey = measure_mode(world.open, 0, "DSHOW", Mode("MJPG", 64, 40, 60, "test"), 0.3)
    assert result["verdict"] == "ok" and result["empty_frames"] == 0
    assert result["mean_level"] == 0.0 and grey is not None


def test_the_empty_read_rule_needs_all_pixels_0_and_a_long_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from flopshot.cameras.probe import reader as reader_module
    from flopshot.cameras.probe.reader import FrameEvent, is_empty_read

    monkeypatch.setattr(reader_module, "EMPTY_READ_MIN_S", REAL_EMPTY_READ_MIN_S)
    zero = np.zeros((4, 4, 3), dtype=np.uint8)
    seconds = REAL_EMPTY_READ_MIN_S
    slow = int(1.0 * 1e9)  # the read time limit of DirectShow: 999.3 to 1001.2 ms measured
    fast_read = int(0.1 * 1e9)  # a real frame at 10 fps
    assert is_empty_read(FrameEvent(True, zero, 0, None, read_ns=slow))
    assert not is_empty_read(FrameEvent(True, zero, 0, None, read_ns=fast_read))  # dark frame
    assert not is_empty_read(FrameEvent(True, zero + 1, 0, None, read_ns=slow))
    assert not is_empty_read(FrameEvent(True, zero, 0, None, read_ns=None))
    assert not is_empty_read(FrameEvent(False, None, 0, None, read_ns=slow))
    assert 0.6 < seconds < 0.999  # longest real read about 0.6 s, shortest empty read 0.999 s


def test_the_reader_measures_the_duration_of_each_read() -> None:
    device = FakeDevice.model_0c45(trigger_wait_s=0.15)
    device.controls["focus"][1] = FLAG_AUTO
    world = FakeWorld({"DSHOW": {0: device}})
    with OpenCamera(world.open, 0, "DSHOW") as cam:
        assert cam.reader is not None
        event = cam.reader.read(2.0)
        device.controls["focus"][1] = FLAG_MANUAL
    assert event is not None and event.read_ns is not None
    assert event.read_ns >= 0.15e9


# ----- two cameras: the largest mode together (full probe run 3, G1) -----------------------


def _dual_result(mode: Mode, fps: dict[str, float | None]) -> dict:
    cameras = {
        label: ({"stats": {"fps": f}} if f else {"error": "the camera did not open"})
        for label, f in fps.items()
    }
    values = list(fps.values())
    return {
        "backend": "DSHOW",
        "mode": mode.to_dict(),
        "cameras": cameras,
        "total_fps": sum(f for f in values if f),
        "all_give_frames": all(values),
    }


def test_the_largest_mode_with_frames_from_both_cameras() -> None:
    """As measured on one USB controller: only MJPG 640x400 gives frames from both."""
    from flopshot.cameras.probe import dual

    results = [
        _dual_result(m, {"camera0": 120.0, "camera1": None})
        for m in runner.DUAL_MODES
        if (m.width, m.height, m.fourcc) != (640, 400, "MJPG")
    ]
    results.append(
        _dual_result(Mode("MJPG", 640, 400, 120, "dual"), {"camera0": 121.5, "camera1": 120.9})
    )
    largest = dual.largest_together(results, "DSHOW")
    assert largest is not None and largest["mode"] == "640x400 MJPG 120 fps"
    assert largest["fps"] == {"camera0": 121.5, "camera1": 120.9}
    same = {"camera0": "PCIROOT(0)#USBROOT(0)", "camera1": "PCIROOT(0)#USBROOT(0)"}
    text = " ".join(dual.together_text(results, "DSHOW", same))
    assert "largest mode with frames from both cameras: 640x400 MJPG 120 fps" in text
    assert "camera0 121.5 fps, camera1 120.9 fps" in text
    assert "1280x800 is not possible with both cameras at the same time" in text
    assert "Both cameras are on the same USB host controller" in text
    assert "separate USB host controllers" in text
    assert dual.largest_together(results[:-1], "DSHOW") is None


# ----- the whole probe and its files -------------------------------------------------------


def _camera(number: int, msmf: int, dshow: int, usb: str = "32E4&PID_9281") -> CameraDevice:
    return CameraDevice(
        number=number,
        name="USB Camera",
        instance_id=f"USB\\VID_{usb}&MI_00\\7&{number}&0&0000",
        msmf_index=msmf,
        dshow_index=dshow,
    )


NATIVE = [
    _native("MJPG", 1280, 800, 120),
    _native("YUY2", 1280, 800, 10),
    _native("MJPG", 640, 400, 120),
    _native("YUY2", 640, 400, 30),
    _native("MJPG", 320, 240, 120),
]


def _config(
    tmp_path: Path, world: FakeWorld, devices: dict[str, FakeDevice], usb: str = "32E4&PID_9281"
) -> runner.ProbeConfig:
    cams = [_camera(0, msmf=1, dshow=0, usb=usb), _camera(1, msmf=0, dshow=1, usb=usb)]
    return runner.ProbeConfig(
        out_dir=tmp_path / "out",
        devices=cams,
        enumeration={"method": "test", "errors": []},
        backends=["MSMF", "DSHOW"],
        seconds=0.15,
        opener=world.open,
        controls_for=lambda d: FakeControls(devices[d.label]),
        native_modes_for=lambda d: NATIVE,
        log=lambda _text: None,
    )


def one_mode_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """One mode, no output format tests and no tests with two cameras: for the tests whose
    failure comes in the control tests. The mode and format measurements come before it;
    a test that needs the tests with two cameras (after it) sets DUAL_MODES again."""
    monkeypatch.setattr(runner, "plan_modes", lambda _native: [PRIORITY_MODES[0]])
    monkeypatch.setattr(runner, "FORMAT_TEST_MODES", ())
    monkeypatch.setattr(runner, "DUAL_MODES", ())


def test_probe_end_to_end_with_fake_cameras(
    fast: None, quick_msmf_frames: None, tmp_path: Path
) -> None:
    a, b = FakeDevice("a", speedup=10), FakeDevice("b", speedup=10)
    world = FakeWorld({"MSMF": {1: a, 0: b}, "DSHOW": {0: a, 1: b}})
    start = {"a": a.state(), "b": b.state()}
    config = _config(tmp_path, world, {"camera0": a, "camera1": b})
    results = runner.run_probe(config)

    assert results["status"] == "complete", results["errors"]
    assert a.state() == start["a"] and b.state() == start["b"]
    for cam in results["cameras"]:
        assert cam["controls_after"]["focus"]["auto"] is True
        for backend in ("MSMF", "DSHOW"):
            b_res = cam["backends"][backend]
            assert b_res["errors"] == []
            assert b_res["mapping"]["verified"] is True
            assert len(b_res["modes"]) == len(PRIORITY_MODES) + 1
            assert b_res["modes"][0]["verdict"] == "ok"
            assert b_res["control_test_mode"] == PRIORITY_MODES[0].label
            assert b_res["exposure_gain"]["exposure_check"]["verdict"] == "works"
            assert b_res["trigger"]["frames_stopped"] is True
            assert b_res["trigger"]["stream_resumed"] is True
            assert len(b_res["formats"]) == 10
    assert len(results["dual"]) == 2 * len(runner.DUAL_MODES)
    for dual in results["dual"]:
        assert set(dual["cameras"]) == {"camera0", "camera1"}
        assert all(c["stats"]["fps"] for c in dual["cameras"].values())
        assert dual["all_give_frames"] is True
    # The fakes have no USB bandwidth limit: the largest mode is the first 1280x800 mode.
    for backend in ("MSMF", "DSHOW"):
        largest = results["dual_largest"][backend]
        assert (largest["width"], largest["height"]) == (1280, 800)
        assert set(largest["fps"]) == {"camera0", "camera1"}

    out = tmp_path / "out"
    saved = json.loads((out / RESULTS_FILE).read_text(encoding="utf-8"))
    assert saved["format"] == "flopshot-camera-probe" and saved["status"] == "complete"
    assert saved["format_version"] == 3
    summary = (out / SUMMARY_FILE).read_text(encoding="utf-8")
    assert "camera0" in summary
    assert "frames stopped with the trigger flag: yes" in summary
    assert "largest mode with frames from both cameras: 1280x800" in summary
    assert "1280x800 is not possible" not in summary
    # CAP_MSMF: every mode records the native format; the fake sends MJPG for each size.
    for cam in results["cameras"]:
        assert {m["native_kind"] for m in cam["backends"]["MSMF"]["modes"]} == {"jpeg"}
        assert all("native" not in m for m in cam["backends"]["DSHOW"]["modes"])
    assert measure.MSMF_SELECTION_NOTE in summary
    # CAP_MSMF get() gives the default of a control: its readings are labelled.
    for cam in results["cameras"]:
        msmf, dshow = cam["backends"]["MSMF"], cam["backends"]["DSHOW"]
        assert msmf["exposure_gain"]["opencv_readback_note"] == ctl.MSMF_GET_NOTE
        first = msmf["exposure_gain"]["exposure"][0]["readback"]
        assert first["opencv"] == -6.0 and first["opencv_meaningful"] is False  # the default
        assert first["device"]["value"] == -10
        assert msmf["controls"]["opencv_get_meaningful"] is False
        assert msmf["trigger"]["focus_before"]["opencv_meaningful"] is False
        assert "opencv_readback_note" not in dshow["exposure_gain"]
        assert dshow["exposure_gain"]["exposure"][0]["readback"]["opencv_meaningful"] is True
        assert dshow["controls"]["opencv_get_meaningful"] is True
        assert dshow["trigger"]["focus_before"]["opencv_meaningful"] is True
    assert ctl.MSMF_GET_NOTE in summary and "(default, not meaningful)" in summary
    assert "1280x800 YUY2 10 fps -> native jpeg (MJPG)" in summary
    assert "Two cameras at the same time" in summary
    pngs = sorted(out.glob("*.png"))
    assert len(pngs) == 2 * len(PRIORITY_MODES) == len(results["files"])
    image = cv2.imread(str(pngs[0]), cv2.IMREAD_UNCHANGED)
    assert image is not None and image.ndim == 2 and image.dtype == np.uint8


@pytest.mark.parametrize(
    ("usb", "source"), [("0C45&PID_636D", "model"), ("1234&PID_5678", "measured")]
)
def test_probe_with_cameras_that_stream_with_focus_manual(
    fast: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, usb: str, source: str
) -> None:
    """Cameras like the 0C45:636D: frames only with Focus Manual, empty frames with Auto.

    The old probe set Focus Auto at its start: it measured no frames and no trigger mode.
    """
    a = FakeDevice.model_0c45(speedup=10, trigger_wait_s=0.1)
    b = FakeDevice.model_0c45(speedup=10, trigger_wait_s=0.1)
    world = FakeWorld({"DSHOW": {0: a, 1: b}})
    monkeypatch.setattr(runner, "plan_modes", lambda _native: [PRIORITY_MODES[0]])
    monkeypatch.setattr(runner, "FORMAT_TEST_MODES", ())
    monkeypatch.setattr(runner, "DUAL_MODES", ())
    monkeypatch.setattr(focus, "FLAG_WATCH_S", 0.5)
    monkeypatch.setattr(focus, "SETTLE_S", 0.05)
    start = {"a": a.state(), "b": b.state()}
    config = _config(tmp_path, world, {"camera0": a, "camera1": b}, usb=usb)
    config.backends = ["DSHOW"]
    results = runner.run_probe(config)

    assert results["status"] == "complete", results["errors"]
    assert a.state() == start["a"] and b.state() == start["b"]
    assert not a.trigger_mode and not b.trigger_mode
    for cam in results["cameras"]:
        assert cam["focus_meaning"]["stream"] == "Manual"
        assert cam["focus_meaning"]["trigger"] == "Auto"
        assert cam["focus_meaning"]["source"] == source
        assert cam["focus_meaning"]["trigger_proven"] is False
        assert ("focus_measurement" in cam) is (source == "measured")
        dshow = cam["backends"]["DSHOW"]
        assert dshow["errors"] == []
        assert dshow["modes"][0]["verdict"] == "ok"
        assert dshow["trigger"]["frames_stopped"] is True
        assert dshow["trigger"]["stream_resumed"] is True
        assert cam["controls_after"]["focus"]["flags"] == FLAG_MANUAL
    for label in ("camera0", "camera1"):
        assert results["final_restore"][label]["focus_stream"] is True
        assert results["final_restore"][label]["focus_flag"] == "Manual"
    summary = (tmp_path / "out" / SUMMARY_FILE).read_text(encoding="utf-8")
    assert "Focus flag: stream mode = Manual, trigger mode = Auto" in summary
    assert "frames stopped with the trigger flag: yes" in summary
    assert "from the measured" not in summary
    expected_source = "the table of the camera models" if source == "model" else "the measurement"
    assert f"(stream flag: Focus Manual, from {expected_source}" in summary
    assert runner.ROTATION_NOTE in summary


def test_probe_restores_controls_after_a_failure(
    fast: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = FakeDevice("a"), FakeDevice("b")
    world = FakeWorld({"MSMF": {1: a, 0: b}, "DSHOW": {0: a, 1: b}})
    start = {"a": a.state(), "b": b.state()}

    def broken_test(cam: OpenCamera, *args: object, **kwargs: object) -> dict:
        cam.cap.set(cv2.CAP_PROP_EXPOSURE, -12)
        cam.cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)  # left in trigger mode
        raise RuntimeError("test failure")

    monkeypatch.setattr(ctl, "exposure_gain_test", broken_test)
    # The tests with two cameras come after the failure and change the exposure: only the
    # final restore sets it back. Thus one dual mode stays.
    dual = runner.DUAL_MODES[:1]
    one_mode_only(monkeypatch)
    monkeypatch.setattr(runner, "DUAL_MODES", dual)
    config = _config(tmp_path, world, {"camera0": a, "camera1": b})
    config.backends = ["DSHOW"]
    results = runner.run_probe(config)
    assert results["status"] == "complete"
    assert len(results["dual"]) == 1
    for cam in results["cameras"]:
        assert any("test failure" in e for e in cam["backends"]["DSHOW"]["errors"])
    assert a.state() == start["a"] and b.state() == start["b"]
    assert (tmp_path / "out" / SUMMARY_FILE).is_file()


def test_probe_interrupted_sets_the_cameras_back_and_keeps_the_results(
    fast: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import signal

    a, b = FakeDevice("a"), FakeDevice("b")
    world = FakeWorld({"MSMF": {1: a, 0: b}, "DSHOW": {0: a, 1: b}})
    start = {"a": a.state(), "b": b.state()}

    def interrupted_test(cam: OpenCamera, *args: object, **kwargs: object) -> dict:
        cam.cap.set(cv2.CAP_PROP_EXPOSURE, -12)
        cam.cap.set(cv2.CAP_PROP_AUTOFOCUS, 0)  # trigger mode
        b.set("focus", 1, FLAG_MANUAL)  # the other camera too
        raise KeyboardInterrupt  # Ctrl+C

    monkeypatch.setattr(ctl, "exposure_gain_test", interrupted_test)
    one_mode_only(monkeypatch)
    seen: dict[str, object] = {}
    real_final_restore = runner.Probe.final_restore

    def final_restore(self: runner.Probe, devices: list[CameraDevice]) -> dict:
        seen["sigint"] = signal.getsignal(signal.SIGINT)
        seen["saved"] = json.loads((tmp_path / "out" / RESULTS_FILE).read_text(encoding="utf-8"))
        return real_final_restore(self, devices)

    monkeypatch.setattr(runner.Probe, "final_restore", final_restore)
    config = _config(tmp_path, world, {"camera0": a, "camera1": b})
    config.backends = ["DSHOW"]
    handler = signal.getsignal(signal.SIGINT)
    with pytest.raises(KeyboardInterrupt):
        runner.run_probe(config)

    # results.json was written before the final restore, and Ctrl+C was ignored during it.
    assert seen["sigint"] == signal.SIG_IGN
    assert signal.getsignal(signal.SIGINT) is handler
    saved_first = seen["saved"]
    assert isinstance(saved_first, dict) and saved_first["status"] == "interrupted"
    assert "final_restore" not in saved_first
    # Both cameras are back in stream mode (focus auto); camera0 has its first settings.
    assert a.state() == start["a"]
    assert not a.trigger_mode and not b.trigger_mode
    out = tmp_path / "out"
    saved = json.loads((out / RESULTS_FILE).read_text(encoding="utf-8"))
    assert saved["status"] == "interrupted"
    assert saved["final_restore"]["camera0"]["focus_stream"] is True
    assert saved["final_restore"]["camera1"]["focus_stream"] is True
    assert "Result: interrupted" in (out / SUMMARY_FILE).read_text(encoding="utf-8")


def test_probe_writes_the_results_after_each_camera(
    fast: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = FakeDevice("a"), FakeDevice("b")
    world = FakeWorld({"MSMF": {1: a, 0: b}, "DSHOW": {0: a, 1: b}})
    saved: list[dict] = []
    real_run_camera = runner.Probe.run_camera

    def run_camera(self: runner.Probe, device: CameraDevice) -> dict:
        path = tmp_path / "out" / RESULTS_FILE
        if path.exists():
            saved.append(json.loads(path.read_text(encoding="utf-8")))
        return real_run_camera(self, device)

    def run_dual(self: runner.Probe, devices: list[CameraDevice]) -> list:
        saved.append(json.loads((tmp_path / "out" / RESULTS_FILE).read_text(encoding="utf-8")))
        return []

    monkeypatch.setattr(runner.Probe, "run_camera", run_camera)
    monkeypatch.setattr(runner.Probe, "run_dual", run_dual)
    monkeypatch.setattr(runner, "plan_modes", lambda _native: [PRIORITY_MODES[0]])
    monkeypatch.setattr(runner, "FORMAT_TEST_MODES", ())
    config = _config(tmp_path, world, {"camera0": a, "camera1": b})
    config.backends = ["DSHOW"]
    runner.run_probe(config)
    assert [len(s["cameras"]) for s in saved] == [1, 2]
    assert all(s["status"] == "running" for s in saved)
    assert saved[0]["cameras"][0]["label"] == "camera0"


def test_final_restore_goes_on_after_a_second_ctrl_c(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = FakeDevice("a"), FakeDevice("b")
    world = FakeWorld({"MSMF": {1: a, 0: b}, "DSHOW": {0: a, 1: b}})
    config = _config(tmp_path, world, {"camera0": a, "camera1": b})
    probe = runner.Probe(config)
    for device in config.devices:
        probe.controls[device.label] = config.controls_for(device)
        probe.meanings[device.label] = CAMERA_MODELS[("32E4", "9281")].meaning()
    probe.before = {"camera0": FakeControls(a).read_all(), "camera1": FakeControls(b).read_all()}
    b.set("focus", 1, FLAG_MANUAL)
    real_restore = runner.Probe.restore_camera

    def restore(self: runner.Probe, device: CameraDevice, *args: object) -> list:
        if device.label == "camera0":
            raise KeyboardInterrupt
        return real_restore(self, device, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(runner.Probe, "restore_camera", restore)
    out = probe.final_restore(config.devices)
    assert out["camera0"] == {"error": "KeyboardInterrupt: "}
    assert out["camera1"]["focus_stream"] is True and not b.trigger_mode


def test_opencv_only_restore_uses_dshow_first_then_the_next_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = FakeDevice("a")
    world = FakeWorld({"MSMF": {1: a}, "DSHOW": {0: a}})
    config = _config(tmp_path, world, {"camera0": a})
    probe = runner.Probe(config)  # no device controls: OpenCV only
    probe.meanings["camera0"] = CAMERA_MODELS[("32E4", "9281")].meaning()
    camera = config.devices[0]

    def trigger_mode_and_manual_exposure() -> None:
        a.set("exposure", -10, FLAG_MANUAL)
        a.set("focus", 1, FLAG_MANUAL)

    trigger_mode_and_manual_exposure()
    actions = probe.restore_opencv(camera)
    assert {x["backend"] for x in actions} == {"DSHOW"} and all(x["ok"] for x in actions)
    assert a.state()["exposure"] == (-10, FLAG_AUTO) and a.state()["focus"] == (1, FLAG_AUTO)

    # CAP_DSHOW gives False: the probe goes on to CAP_MSMF. MSMF writes the value 1.
    from fake_camera import FakeCapture

    real_set = FakeCapture._set

    def dshow_refuses_auto_exposure(self: FakeCapture, prop: int, value: float) -> bool:
        if prop == cv2.CAP_PROP_AUTO_EXPOSURE:
            return False
        return real_set(self, prop, value)

    monkeypatch.setattr(FakeCapture, "_set", dshow_refuses_auto_exposure)
    a.controls["exposure"][3] = 5  # the value 1 is in the range
    trigger_mode_and_manual_exposure()
    actions = probe.restore_opencv(camera)
    assert [x["backend"] for x in actions] == ["DSHOW", "DSHOW", "MSMF", "MSMF"]
    assert actions[0]["ok"] is False and actions[2]["ok"] is True
    assert a.state()["exposure"] == (1, FLAG_AUTO) and a.state()["focus"] == (1, FLAG_AUTO)

    # Without a DSHOW device, MSMF cannot write the exposure value 1 out of the range.
    a.controls["exposure"][3] = -1
    world.by_api[cv2.CAP_DSHOW] = {}
    trigger_mode_and_manual_exposure()
    actions = probe.restore_opencv(camera)
    assert actions[0] == {"backend": "DSHOW", "error": "the camera did not open"}
    assert actions[1]["backend"] == "MSMF" and actions[1]["ok"] is False
    assert "no backend restored" in actions[-1]["error"]
    assert not a.trigger_mode


# ----- command line --------------------------------------------------------------------------


def test_cli_selection_and_arguments() -> None:
    from flopshot.cameras.probe import cli

    usb = _camera(0, msmf=0, dshow=1)
    virtual = CameraDevice(number=1, name="OBS Virtual Camera", dshow_index=0)
    assert cli.select([usb, virtual], None) == [usb]
    assert cli.select([virtual], None) == [virtual]
    assert cli.select([usb, virtual], [1]) == [virtual]
    with pytest.raises(SystemExit):
        cli.select([usb], [4])
    args = cli.parse_args(
        ["--camera", "0", "--camera", "1", "--seconds", "2", "--backend", "DSHOW"]
    )
    assert args.camera == [0, 1] and args.seconds == 2.0 and args.backend == ["DSHOW"]
    with pytest.raises(SystemExit):
        cli.parse_args(["--seconds", "0"])


def test_the_default_backend_is_dshow_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Owner decision (11 December 2026): DirectShow only by default; MSMF stays selectable."""
    from flopshot.cameras import opencv_capture
    from flopshot.cameras.probe import cli

    monkeypatch.setattr(opencv_capture.sys, "platform", "win32")
    assert opencv_capture.default_backends() == ["DSHOW"]
    assert opencv_capture.default_backend() == "DSHOW"
    assert cli.parse_args([]).backend is None  # the probe then uses default_backends()
    assert cli.parse_args(["--backend", "MSMF"]).backend == ["MSMF"]
    monkeypatch.setattr(opencv_capture.sys, "platform", "linux")
    assert opencv_capture.default_backends() == ["ANY"]


def test_camera_packages_do_not_import_qt() -> None:
    import subprocess
    import sys

    code = (
        "import sys, flopshot.cameras.probe.cli, flopshot.cameras.probe.runner;"
        "import flopshot.cameras.devices, flopshot.cameras.windows.mf;"
        "print([m for m in sys.modules if m.startswith(('PySide6', 'pyqtgraph'))])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
