"""The first check set (capture-app-design.md section 13, shot-record-format.md section 5.6)."""

from __future__ import annotations

import copy
import json
from typing import Any

import cv2
import numpy as np
import pytest
from helpers import EXAMPLE

from flopshot.core import checks as checks_module
from flopshot.core.ballfind import find_balls
from flopshot.core.checks import (
    CHECKS,
    CHECKS_VERSION,
    REQUIRED,
    SPEED_OF_SOUND_M_S,
    ChecksInput,
    FrameInput,
    is_real_shot,
    run_checks,
    verdict,
)
from flopshot.sim.radar import SyntheticRadar, sample_index
from flopshot.sim.records import ShotRun, shot_records
from flopshot.sim.settings import default_settings

RECORD_DIR = EXAMPLE / "records" / "0001_shot"
NAMES = [
    "frame_a",
    "frame_b",
    "flash_count",
    "flashes_in_exposure",
    "radar_data",
    "trigger_source",
    "ball_seen_a",
    "ball_seen_b",
    "impact_time",
    "detection_before_impact",
]
REQUIRED_NAMES = {"frame_a", "frame_b", "flash_count", "flashes_in_exposure", "radar_data"}


# --- test data ---------------------------------------------------------------------------------


def ball_image(positions: list[tuple[int, int]]) -> np.ndarray:
    img = np.full((800, 1280), 6, np.uint8)
    for x, y in positions:
        cv2.circle(img, (x, y), 18, 200, thickness=-1)
    return img


MOVING = ball_image([(500, 430), (580, 418), (660, 406)])
STILL = ball_image([(500, 430)])
EMPTY = ball_image([])


def sim_record(
    trigger: str = "radar",
    *,
    cameras: bool = True,
    aborted: bool = False,
    **settings: Any,
) -> dict[str, Any]:
    """The ``shot`` record of the simulated controller (flopshot.sim.records)."""
    s = default_settings()
    s.update(settings)
    t_us = 41_203_311
    radar_us = t_us if trigger == "radar" else None
    if trigger == "mic":
        mic_us: int | None = t_us
    elif trigger == "radar" and s["mic_enable"]:
        mic_us = t_us + 6_420
    else:
        mic_us = None
    run = ShotRun(1, trigger, t_us, radar_us, mic_us, t_us + 200_000, s, 14_980)
    radar = SyntheticRadar(7)
    radar.add_swing(sample_index(t_us))
    records = shot_records(
        run,
        radar,
        now_us=t_us + (2_000 if aborted else 200_000),
        aborted=aborted,
        cameras=cameras,
        ignored_triggers=0,
    )
    assert records[0]["t"] == "shot"
    return records[0]


def make_input(
    record: dict[str, Any] | None = None,
    *,
    lost: bool = False,
    frames_a: list[FrameInput] | None = None,
    frames_b: list[FrameInput] | None = None,
    radar_status: str = "ok",
    radar_missing: int | None = 0,
    mic_distance_m: float = 0.6,
    chunks: tuple[int | None, int | None] = (16, 16),
) -> ChecksInput:
    if record is None and not lost:
        record = sim_record()
    return ChecksInput(
        controller_record=None if lost else record,
        frames_a=[FrameInput("ok", MOVING)] if frames_a is None else frames_a,
        frames_b=[FrameInput("ok", MOVING)] if frames_b is None else frames_b,
        radar_status=radar_status,
        radar_missing=radar_missing,
        mic_distance_m=mic_distance_m,
        radar_chunks_expected=chunks[0],
        radar_chunks_received=chunks[1],
    )


def type_name(v: object) -> str:
    return type(v).__name__


def result(checks: dict[str, Any] | Any, name: str) -> dict[str, Any]:
    (r,) = [r for r in checks["results"] if r["name"] == name]
    return r


def one(inp: ChecksInput, name: str) -> dict[str, Any]:
    return result(run_checks(inp), name)


# --- structure and the example session ---------------------------------------------------------


def test_names_order_and_required_flags() -> None:
    assert [n for n, _ in CHECKS] == NAMES
    assert {n for n, req in REQUIRED.items() if req} == REQUIRED_NAMES
    checks = run_checks(make_input())
    assert checks["version"] == CHECKS_VERSION == 1
    assert [r["name"] for r in checks["results"]] == NAMES
    for r in checks["results"]:
        assert set(r) == {"name", "pass", "required", "value", "text"}
        assert r["required"] is (r["name"] in REQUIRED_NAMES)
        assert isinstance(r["pass"], bool)
        assert isinstance(r["text"], str) and r["text"].endswith(".")
        assert r["value"] is None or isinstance(r["value"], (int, float, str))


def test_simulator_shot_passes_all_checks() -> None:
    checks = run_checks(make_input())
    assert checks["verdict"] == "pass"
    assert all(r["pass"] for r in checks["results"]), checks
    # The result is JSON (no numpy types).
    assert json.loads(json.dumps(checks)) == checks


def test_example_session_gives_the_example_checks() -> None:
    shot = json.loads((RECORD_DIR / "shot.json").read_text(encoding="utf-8"))
    radar = shot["radar"]
    image_a = cv2.imread(str(RECORD_DIR / "cam_a_0.png"), cv2.IMREAD_GRAYSCALE)
    png_b = (RECORD_DIR / "cam_b_0.png").read_bytes()  # encoded bytes are decoded too
    inp = ChecksInput(
        controller_record=shot["controller_record"],
        frames_a=[FrameInput("ok", image_a)],
        frames_b=[FrameInput("ok", png_b)],
        radar_status=radar["status"],
        radar_missing=radar["missing"],
        mic_distance_m=0.6,
        radar_chunks_expected=radar["chunks_expected"],
        radar_chunks_received=radar["chunks_received"],
    )
    checks = run_checks(inp)
    # The example (made before impact_time and detection_before_impact) has the first 8.
    assert checks["results"][:8] == shot["checks"]["results"]
    assert checks["verdict"] == shot["checks"]["verdict"] == "pass"
    assert result(checks, "impact_time")["value"] == shot["controller_record"]["mic_us"]


# --- verdict and is_real_shot ------------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(REQUIRED_NAMES))
def test_one_failed_required_check_fails_the_verdict(name: str) -> None:
    results = run_checks(make_input())["results"]
    for r in results:
        if r["name"] == name:
            r["pass"] = False
    assert verdict(results) == "fail"


def test_failed_optional_checks_do_not_change_the_verdict() -> None:
    inp = make_input(
        sim_record("manual"),
        frames_a=[FrameInput("ok", EMPTY)],
        frames_b=[FrameInput("ok", STILL)],
    )
    checks = run_checks(inp)
    failed = {r["name"] for r in checks["results"] if not r["pass"]}
    assert failed == {"ball_seen_a", "ball_seen_b", "impact_time", "detection_before_impact"}
    assert checks["verdict"] == "pass"


def test_verdict_of_empty_and_odd_results() -> None:
    full = run_checks(make_input())["results"]
    assert verdict(full) == "pass"
    assert verdict([*full, {"name": "x", "pass": "yes", "required": True}]) == "fail"
    assert verdict([*full, {"name": "x", "pass": False, "required": False}]) == "pass"
    assert verdict([*full, "not a result"]) == "pass"  # type: ignore[list-item]
    assert verdict([*full, {"name": ["x"], "pass": True, "required": False}]) == "pass"


def test_verdict_fails_when_a_required_check_is_missing() -> None:
    assert verdict([]) == "fail"
    full = run_checks(make_input())["results"]
    for name in REQUIRED_NAMES:
        assert verdict([r for r in full if r["name"] != name]) == "fail", name
    # Optional checks can be missing.
    assert verdict([r for r in full if r["name"] in REQUIRED_NAMES]) == "pass"


def test_verdict_uses_the_names_of_the_required_checks() -> None:
    # A required check of CHECKS fails the verdict also if its "required" flag is damaged.
    full = run_checks(make_input())["results"]
    damaged = copy.deepcopy(full)
    for r in damaged:
        if r["name"] == "radar_data":
            r["pass"], r["required"] = False, False
    assert verdict(damaged) == "fail"


def test_is_real_shot() -> None:
    checks = run_checks(make_input())
    assert is_real_shot(checks)
    still = run_checks(make_input(frames_b=[FrameInput("ok", STILL)]))
    assert result(still, "ball_seen_b")["pass"] is False
    assert not is_real_shot(still)
    no_frame = run_checks(make_input(frames_a=[FrameInput("missing")]))
    assert not is_real_shot(no_frame)
    # Required checks do not matter for a real shot, only the four of design section 9.
    bad_radar = run_checks(make_input(radar_status="incomplete"))
    assert bad_radar["verdict"] == "fail"
    assert is_real_shot(bad_radar)


def test_is_real_shot_with_missing_or_damaged_checks() -> None:
    checks = run_checks(make_input())
    short = copy.deepcopy(checks)
    short["results"] = [r for r in short["results"] if r["name"] != "ball_seen_a"]
    assert not is_real_shot(short)
    assert not is_real_shot({})
    assert not is_real_shot({"results": None})
    assert not is_real_shot({"results": ["frame_a"]})


# --- frame_a, frame_b --------------------------------------------------------------------------


def test_frame_pass_and_missing() -> None:
    r = one(make_input(), "frame_a")
    assert r["pass"] and r["text"] == "Camera A gave a frame."
    r = one(make_input(frames_b=[FrameInput("missing")]), "frame_b")
    assert not r["pass"]
    assert r["text"] == "Camera B: frame 0 missing (no frame in the time limit)."


def test_frame_error_and_empty_and_unknown_status() -> None:
    r = one(make_input(frames_a=[FrameInput("error", error="USB transfer failed")]), "frame_a")
    assert not r["pass"] and "USB transfer failed" in r["text"]
    r = one(make_input(frames_a=[FrameInput("error")]), "frame_a")
    assert not r["pass"] and "no reason given" in r["text"]
    r = one(make_input(frames_a=[]), "frame_a")
    assert not r["pass"] and r["text"] == "No frame from camera A."
    r = one(make_input(frames_a=[FrameInput("partial", MOVING)]), "frame_a")  # type: ignore[arg-type]
    assert not r["pass"] and "unknown status" in r["text"]


def test_frame_count_must_agree_with_the_camera_triggers() -> None:
    record = sim_record()
    record["camera_trigger_us"] = [record["camera_us"], record["camera_us"] + 10_000]
    one_frame = make_input(record)
    r = one(one_frame, "frame_a")
    assert not r["pass"] and "1 frame entries for 2 camera triggers" in r["text"]
    two = [FrameInput("ok", MOVING), FrameInput("ok", MOVING)]
    r = one(make_input(record, frames_a=two), "frame_a")
    assert r["pass"] and r["text"] == "Camera A gave 2 frames."
    part = [FrameInput("ok", MOVING), FrameInput("missing")]
    r = one(make_input(record, frames_a=part), "frame_a")
    assert not r["pass"] and "frame 1 missing" in r["text"]


def test_frame_without_controller_record() -> None:
    inp = make_input(lost=True, frames_a=[FrameInput("ok", MOVING), FrameInput("ok", MOVING)])
    assert one(inp, "frame_a")["pass"]
    assert one(inp, "frame_b")["pass"]


def test_protocol_1_record_has_one_camera_trigger() -> None:
    record = sim_record()
    del record["camera_trigger_us"]
    del record["frame_flash_us"]
    assert one(make_input(record), "frame_a")["pass"]
    r = one(make_input(record, frames_a=[FrameInput("ok"), FrameInput("ok")]), "frame_a")
    assert not r["pass"]


# --- flash_count -------------------------------------------------------------------------------


def test_flash_count_pass() -> None:
    r = one(make_input(sim_record(flash_count=5)), "flash_count")
    assert r["pass"] and r["value"] == 5 and r["text"] == "5 flashes of 5."


def test_flash_count_wrong_number() -> None:
    record = sim_record()  # the default of firmware 0.6.1: 8 flashes
    record["flash_us"] = record["flash_us"][:2]
    r = one(make_input(record), "flash_count")
    assert not r["pass"] and r["value"] == 2 and r["text"] == "2 flashes of 8."
    record["flash_us"] = record["flash_us"][:1]
    r = one(make_input(record), "flash_count")
    assert not r["pass"] and r["value"] == 1 and r["text"] == "1 flash of 8."
    r = one(make_input(sim_record(flash_count=1)), "flash_count")
    assert r["pass"] and r["text"] == "1 flash of 1."


def test_flash_count_with_firmware_error() -> None:
    record = sim_record(cameras=False)  # strobe sync, no shutter: the firmware gives no flash
    assert record["flash_error"]
    r = one(make_input(record), "flash_count")
    assert not r["pass"] and r["value"] == 0
    assert r["text"].startswith("0 flashes of 8. Firmware: ")  # the default: 8 flashes
    # flash_error set but the count is right: still a fail.
    record = sim_record()
    record["flash_error"] = "test"
    assert not one(make_input(record), "flash_count")["pass"]


def test_flash_count_aborted_shot() -> None:
    record = sim_record(aborted=True)
    r = one(make_input(record), "flash_count")
    assert not r["pass"]


def test_flash_count_for_more_camera_triggers() -> None:
    record = sim_record()
    record["camera_trigger_us"] = [1, 2]
    assert not one(make_input(record), "flash_count")["pass"]
    record["flash_us"] = record["flash_us"] * 2
    r = one(make_input(record), "flash_count")
    assert r["pass"] and r["text"] == "16 flashes of 16."  # 2 triggers x 8 flashes (the default)


def test_flash_count_without_data() -> None:
    r = one(make_input(lost=True), "flash_count")
    assert not r["pass"] and r["value"] is None and r["text"] == "The controller record is lost."
    record = sim_record()
    del record["flash"]
    r = one(make_input(record), "flash_count")
    assert not r["pass"] and "no flash data" in r["text"]


# --- flashes_in_exposure -----------------------------------------------------------------------


def test_flashes_in_exposure_pass_and_fail() -> None:
    assert one(make_input(), "flashes_in_exposure")["pass"]
    record = sim_record()
    record["flags"]["flashes_in_exposure"] = False
    r = one(make_input(record), "flashes_in_exposure")
    assert not r["pass"]
    assert r["text"] == "Not all flashes were in the exposure of the two cameras."


def test_flashes_in_exposure_gives_the_reason() -> None:
    r = one(make_input(sim_record(cameras=False)), "flashes_in_exposure")
    assert not r["pass"]
    assert "the firmware gave no flash" in r["text"]
    assert "the shutters did not open in time" in r["text"]
    assert "the shutter of camera A was not seen" in r["text"]
    assert "the shutter of camera B was not seen" in r["text"]


def test_flashes_in_exposure_is_not_known_in_the_stream_mode() -> None:
    """Protocol 8 (controller link 13.3): null with ``camera_sync`` ``delay`` is not a failure."""
    record = sim_record()
    record["flags"]["flashes_in_exposure"] = None
    record["camera_sync"] = "delay"
    r = one(make_input(record), "flashes_in_exposure")
    assert r["pass"] and r["text"].startswith("Not examined")
    record["camera_sync"] = "strobe"
    assert not one(make_input(record), "flashes_in_exposure")["pass"]


def test_flashes_in_exposure_without_data() -> None:
    assert not one(make_input(lost=True), "flashes_in_exposure")["pass"]
    record = sim_record()
    del record["flags"]["flashes_in_exposure"]
    r = one(make_input(record), "flashes_in_exposure")
    assert not r["pass"] and "no flashes_in_exposure flag" in r["text"]
    record["flags"] = None
    assert not one(make_input(record), "flashes_in_exposure")["pass"]


# --- radar_data --------------------------------------------------------------------------------


def test_radar_data_pass() -> None:
    r = one(make_input(), "radar_data")
    assert r["pass"] and r["value"] == 16 and r["text"] == "16 of 16 radar records."
    r = one(make_input(chunks=(None, None)), "radar_data")
    assert r["pass"] and r["value"] is None and r["text"] == "All radar records arrived."


def test_radar_data_incomplete() -> None:
    r = one(make_input(radar_status="incomplete", chunks=(16, 14)), "radar_data")
    assert not r["pass"] and r["value"] == 14 and r["text"] == "14 of 16 radar records."
    r = one(make_input(radar_status="incomplete", chunks=(16, 16)), "radar_data")
    assert not r["pass"] and "Some radar data is lost." in r["text"]
    r = one(make_input(radar_status="incomplete", chunks=(None, 3)), "radar_data")
    assert not r["pass"] and r["text"] == "Some radar records are lost."


def test_radar_data_ok_status_with_lost_records_fails() -> None:
    # radar.status "ok", but the counts of the radar records do not agree (review S3).
    r = one(make_input(chunks=(16, 12)), "radar_data")
    assert not r["pass"] and r["value"] == 12 and r["text"] == "12 of 16 radar records."
    r = one(make_input(chunks=(16, 17)), "radar_data")
    assert not r["pass"] and r["value"] == 17
    # Only one count given: the status decides.
    assert one(make_input(chunks=(16, None)), "radar_data")["pass"]
    assert one(make_input(chunks=(None, 12)), "radar_data")["pass"]


def test_radar_data_none_and_unknown_status() -> None:
    r = one(make_input(radar_status="none", chunks=(0, 0)), "radar_data")
    assert not r["pass"] and r["text"] == "The controller sent no radar data."
    r = one(make_input(radar_status="bad"), "radar_data")
    assert not r["pass"] and "Unknown radar status" in r["text"]


def test_radar_data_missing_samples() -> None:
    r = one(make_input(radar_missing=480), "radar_data")
    assert not r["pass"] and r["text"] == "The controller lost 480 radar samples."
    # No value in the input: the value of the controller record is used.
    record = sim_record()
    record["radar"]["missing"] = 7
    r = one(make_input(record, radar_missing=None), "radar_data")
    assert not r["pass"] and "7 radar samples" in r["text"]
    assert one(make_input(sim_record(), radar_missing=None), "radar_data")["pass"]
    r = one(make_input(lost=True, radar_missing=None), "radar_data")
    assert not r["pass"] and "not known" in r["text"]


# --- trigger_source ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("trigger", "text"),
    [
        ("radar", "The radar started the shot."),
        ("mic", "The microphone started the shot."),
        ("manual", "A manual trigger started the shot."),
    ],
)
def test_trigger_source(trigger: str, text: str) -> None:
    r = one(make_input(sim_record(trigger)), "trigger_source")
    assert r == {
        "name": "trigger_source",
        "pass": True,
        "required": False,
        "value": trigger,
        "text": text,
    }


def test_trigger_source_unknown_and_missing() -> None:
    # Design section 13: trigger_source gives the source. It does not fail.
    record = sim_record()
    record["trigger"] = "gpio"
    r = one(make_input(record), "trigger_source")
    assert r["pass"] and r["value"] == "gpio"
    not_known = {
        "name": "trigger_source",
        "pass": True,
        "required": False,
        "value": None,
        "text": "The trigger source is not known.",
    }
    assert one(make_input(lost=True), "trigger_source") == not_known
    record["trigger"] = 5
    assert one(make_input(record), "trigger_source") == not_known
    del record["trigger"]
    assert one(make_input(record), "trigger_source") == not_known


# --- ball_seen_a, ball_seen_b ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("positions", "passes", "text"),
    [
        ([], False, "No bright round object in camera A."),
        ([(500, 430)], False, "1 bright object in camera A: one position only (no moving ball)."),
        ([(500, 430), (580, 418)], True, "2 bright objects in camera A."),
        ([(500, 430), (580, 418), (660, 406)], True, "3 bright objects in camera A."),
    ],
)
def test_ball_seen_counts(positions: list[tuple[int, int]], passes: bool, text: str) -> None:
    r = one(make_input(frames_a=[FrameInput("ok", ball_image(positions))]), "ball_seen_a")
    assert r["pass"] is passes
    assert r["value"] == len(positions)
    assert r["text"] == text
    assert r["required"] is False


def test_ball_seen_jpeg() -> None:
    ok, jpeg = cv2.imencode(".jpg", MOVING, [cv2.IMWRITE_JPEG_QUALITY, 85])
    assert ok
    r = one(make_input(frames_b=[FrameInput("ok", jpeg.tobytes())]), "ball_seen_b")
    assert r["pass"] and r["value"] == 3 and r["text"] == "3 bright objects in camera B."
    r = one(make_input(frames_b=[FrameInput("ok", b"\xff\xd8broken")]), "ball_seen_b")
    assert not r["pass"] and r["value"] is None
    assert r["text"] == "The image of camera B could not be decoded."


def test_ball_seen_noise_image() -> None:
    rng = np.random.default_rng(11)
    noise = rng.integers(0, 256, (800, 1280), dtype=np.uint8)
    r = one(make_input(frames_a=[FrameInput("ok", noise)]), "ball_seen_a")
    assert not r["pass"]


def test_ball_seen_too_many_objects() -> None:
    spots = [(100 + 70 * (k % 15), 100 + 80 * (k // 15)) for k in range(30)]
    r = one(make_input(frames_a=[FrameInput("ok", ball_image(spots))]), "ball_seen_a")
    assert not r["pass"]
    # The search stops after 17 objects: the true number is not known.
    assert r["value"] is None
    assert r["text"] == "More than 16 bright round objects in camera A: this is not the ball."


def test_ball_seen_without_image() -> None:
    r = one(make_input(frames_a=[FrameInput("missing")]), "ball_seen_a")
    assert not r["pass"] and r["value"] is None and r["text"] == "No frame from camera A."
    r = one(make_input(frames_a=[]), "ball_seen_a")
    assert not r["pass"] and r["value"] is None
    r = one(make_input(frames_a=[FrameInput("ok")]), "ball_seen_a")
    assert not r["pass"] and r["text"] == "No image data from camera A."
    wrong = MOVING.astype(np.float32)
    r = one(make_input(frames_a=[FrameInput("ok", wrong)]), "ball_seen_a")
    assert not r["pass"] and "could not be decoded" in r["text"]


@pytest.mark.parametrize("dtype", [np.uint16, np.float32, np.bool_])
def test_ball_seen_unsupported_image_format(dtype: type) -> None:
    wrong = MOVING.astype(dtype)
    r = one(make_input(frames_a=[FrameInput("ok", wrong)]), "ball_seen_a")
    assert not r["pass"] and r["value"] is None
    name = np.dtype(dtype).name
    assert r["text"] == (
        f"The image of camera A could not be decoded: unsupported image format ({name})."
    )


@pytest.mark.parametrize(
    "data",
    [
        np.zeros((0, 5, 3), np.uint8),
        np.zeros((0, 5, 1), np.uint8),
        np.zeros((0, 0), np.uint8),
        np.zeros((10, 10, 4), np.uint8),
        b"",
        b"\xff\xd8\xff" + b"\x00" * 100,
        [[1, 2], [3, 4]],
    ],
    ids=["empty-3ch", "empty-1ch", "empty-2d", "bgra", "no-bytes", "garbage", "list"],
)
def test_ball_seen_damaged_image_data_does_not_raise(data: Any) -> None:
    checks = run_checks(make_input(frames_a=[FrameInput("ok", data)]))
    r = result(checks, "ball_seen_a")
    assert not r["pass"] and r["value"] is None
    assert r["text"].startswith("The image of camera A could not be decoded")


def test_ball_seen_exception_in_the_ball_finder_is_a_frame_that_cannot_be_decoded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(image: np.ndarray) -> Any:
        raise cv2.error("test")

    monkeypatch.setattr(checks_module, "find_balls", broken)
    checks = run_checks(make_input())
    r = result(checks, "ball_seen_a")
    assert not r["pass"] and r["text"] == "The image of camera A could not be decoded."
    # One frame that fails, one frame that is good: the good frame decides.
    calls = {"n": 0}
    real = find_balls

    def first_fails(image: np.ndarray) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise MemoryError("test")
        return real(image)

    monkeypatch.setattr(checks_module, "find_balls", first_fails)
    frames = [FrameInput("ok", MOVING), FrameInput("ok", MOVING)]
    r = one(make_input(frames_a=frames), "ball_seen_a")
    assert r["pass"] and r["value"] == 3 and "(frame 1)" in r["text"]


def test_ball_seen_with_more_frames() -> None:
    # Frame 0 shows the ball before the impact, frame 1 the moving ball (format section 5.7).
    frames = [FrameInput("ok", STILL), FrameInput("ok", MOVING)]
    r = one(make_input(frames_a=frames), "ball_seen_a")
    assert r["pass"] and r["value"] == 3 and r["text"] == "3 bright objects in camera A (frame 1)."
    frames = [FrameInput("missing"), FrameInput("ok", STILL)]
    r = one(make_input(frames_a=frames), "ball_seen_a")
    assert not r["pass"] and r["value"] == 1 and "(frame 1)" in r["text"]


# --- impact_time -------------------------------------------------------------------------------


def test_impact_time() -> None:
    record = sim_record()
    r = one(make_input(record), "impact_time")
    assert r["pass"] and r["value"] == record["mic_us"]
    r = one(make_input(sim_record(mic_enable=0)), "impact_time")
    assert not r["pass"] and r["value"] is None and r["text"] == "No microphone time."
    r = one(make_input(lost=True), "impact_time")
    assert not r["pass"] and r["value"] is None and "lost" in r["text"]
    del record["flags"]["mic_seen"]
    r = one(make_input(record), "impact_time")
    assert not r["pass"] and "no mic_seen flag" in r["text"]


def test_impact_time_blanked_edge() -> None:
    # Controller link 9 (protocol 4): the result does not change, the text tells that the time
    # is possibly late (an earlier edge was in the flash blanking).
    record = sim_record()
    record["mic_blank_us"], record["mic_blanked"] = None, 0  # protocol 4, nothing blanked
    r = one(make_input(record), "impact_time")
    assert r["text"] == "The microphone heard the impact."
    record["mic_blank_us"], record["mic_blanked"] = record["mic_us"] - 300, 4
    r = one(make_input(record), "impact_time")
    assert r["pass"] and r["value"] == record["mic_us"]
    assert r["text"] == (
        "The microphone heard the impact. The flash blanking ignored an earlier edge (4 edges): "
        "the time is possibly late."
    )
    record["mic_us"], record["flags"]["mic_seen"] = None, False
    r = one(make_input(record), "impact_time")
    assert not r["pass"] and r["value"] is None
    assert r["text"].startswith("No microphone time. The flash blanking ignored the edges")
    # Records of protocol 3 and older have no such field: the text does not change.
    record = sim_record()
    assert "mic_blank_us" not in record
    assert one(make_input(record), "impact_time")["text"] == "The microphone heard the impact."


# --- detection_before_impact -------------------------------------------------------------------


def test_detection_before_impact_value_and_sound_delay() -> None:
    record = sim_record()
    lead = record["mic_us"] - record["radar_us"]
    r = one(make_input(record, mic_distance_m=0.0), "detection_before_impact")
    assert r["pass"] and r["value"] == lead
    r = one(make_input(record, mic_distance_m=0.6), "detection_before_impact")
    delay = round(0.6 / SPEED_OF_SOUND_M_S * 1e6)
    assert r["pass"] and abs(r["value"] - (lead - delay)) <= 1
    assert r["text"] == f"The radar detected the shot {r['value'] / 1000:.1f} ms before the impact."


def test_detection_after_impact_fails() -> None:
    record = sim_record()
    record["mic_us"] = record["radar_us"] + 1_000  # 1 ms
    # 0.686 m of sound path is 2 ms: the impact was 1 ms before the radar detection.
    r = one(make_input(record, mic_distance_m=0.686), "detection_before_impact")
    assert not r["pass"] and r["value"] == -1000
    assert r["text"] == "The radar detected the shot 1.0 ms after the impact."
    record["mic_us"] = record["radar_us"]
    r = one(make_input(record, mic_distance_m=0.0), "detection_before_impact")
    assert not r["pass"] and r["value"] == 0


def test_detection_before_impact_without_data() -> None:
    for trigger in ("mic", "manual"):
        r = one(make_input(sim_record(trigger)), "detection_before_impact")
        assert not r["pass"] and r["value"] is None
        assert r["text"] == f"The radar did not start the shot (trigger: {trigger})."
    r = one(make_input(sim_record(mic_enable=0)), "detection_before_impact")
    assert not r["pass"] and r["value"] is None and "No microphone time" in r["text"]
    record = sim_record()
    record["radar_us"] = None
    r = one(make_input(record), "detection_before_impact")
    assert not r["pass"] and "no radar time" in r["text"]
    r = one(make_input(lost=True), "detection_before_impact")
    assert not r["pass"] and r["value"] is None


def test_sound_distance_must_be_valid() -> None:
    for bad in (-0.1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            make_input(mic_distance_m=bad)
    with pytest.raises(ValueError):
        make_input(mic_distance_m=True)  # type: ignore[arg-type]
    make_input(mic_distance_m=0)


# --- lost controller record and missing frames -------------------------------------------------


def test_lost_controller_record() -> None:
    checks = run_checks(make_input(lost=True, radar_status="incomplete", radar_missing=None))
    assert checks["verdict"] == "fail"
    by_name = {r["name"]: r for r in checks["results"]}
    for name in ("flash_count", "flashes_in_exposure", "impact_time"):
        assert by_name[name]["pass"] is False
        assert by_name[name]["value"] is None
        assert "The controller record is lost." in by_name[name]["text"]
    assert by_name["trigger_source"]["pass"] is True
    assert by_name["trigger_source"]["value"] is None
    assert by_name["detection_before_impact"]["pass"] is False
    # The frames and the images are still checked.
    for name in ("frame_a", "frame_b", "ball_seen_a", "ball_seen_b"):
        assert by_name[name]["pass"] is True


def test_missing_frames_of_both_cameras() -> None:
    checks = run_checks(
        make_input(frames_a=[FrameInput("missing")], frames_b=[FrameInput("error", error="x")])
    )
    assert checks["verdict"] == "fail"
    failed = {r["name"] for r in checks["results"] if not r["pass"]}
    assert failed == {"frame_a", "frame_b", "ball_seen_a", "ball_seen_b"}
    assert not is_real_shot(checks)


def test_damaged_controller_record_does_not_raise() -> None:
    damaged: dict[str, Any] = {"t": "shot", "flash": "x", "flags": [], "radar": 3, "trigger": 5}
    checks = run_checks(make_input(damaged, radar_missing=None))
    assert checks["verdict"] == "fail"
    assert json.loads(json.dumps(checks)) == checks


@pytest.mark.parametrize("record", [["t", "shot"], "shot", 5, b"{}"], ids=type_name)
def test_controller_record_that_is_not_a_mapping_is_lost(record: Any) -> None:
    lost = run_checks(make_input(lost=True, radar_missing=None))
    checks = run_checks(make_input(record, radar_missing=None))
    assert checks == lost


def test_run_checks_does_not_raise_when_a_check_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(record: Any) -> Any:
        raise KeyError("test")

    monkeypatch.setattr(checks_module, "check_flash_count", broken)
    checks = run_checks(make_input())
    r = result(checks, "flash_count")
    assert r["pass"] is False and r["required"] is True and r["value"] is None
    assert r["text"] == "The check could not be done (KeyError)."
    assert checks["verdict"] == "fail"
    assert [x["name"] for x in checks["results"]] == NAMES


def test_run_checks_refuses_a_result_with_the_wrong_name(monkeypatch: pytest.MonkeyPatch) -> None:
    def wrong(record: Any) -> Any:
        return {"name": "x", "pass": True, "required": True, "value": None, "text": "x."}

    monkeypatch.setattr(checks_module, "check_flash_count", wrong)
    checks = run_checks(make_input())
    r = result(checks, "flash_count")
    assert r["pass"] is False and r["text"] == "The check could not be done (wrong check name)."
    assert [x["name"] for x in checks["results"]] == NAMES


# --- package rules -----------------------------------------------------------------------------
