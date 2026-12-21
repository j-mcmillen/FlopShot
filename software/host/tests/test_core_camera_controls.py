"""The manager of the camera controls (``core/controls.py``) without the core: a small host
that keeps the outputs, and the fake cameras of the core rig."""

from __future__ import annotations

from typing import Any

import pytest
from core_rig import FakeFrames

from flopshot.cameras.interface import CameraId, CameraMode
from flopshot.core import outputs as out
from flopshot.core.controls import CameraControls
from flopshot.sim import settings as sim_settings


class Frames(FakeFrames):
    """The camera service gets the controls, and ``apply`` sets them (as the camera thread)."""

    def __init__(self) -> None:
        super().__init__({"a": "trigger", "b": "trigger"})
        self.error: Exception | None = None

    def set_controls(self, camera: CameraId, controls: dict[str, float]) -> None:
        if self.error is not None:
            raise self.error
        self.control_requests.append((camera, dict(controls)))

    def apply(self, camera: CameraId, controls: dict[str, float]) -> None:
        self.controls[camera].update(controls)
        if "exposure" in controls:
            self.exposure_auto[camera] = False


class Host:
    def __init__(self) -> None:
        self.frames = Frames()
        # The default flash sequence of the simulated controller: the minimum exposure is -6.
        self.controller_settings: dict[str, Any] | None = sim_settings.default_settings()
        self.camera_modes: dict[CameraId, CameraMode] = {"a": "trigger", "b": "trigger"}
        self.events: list[out.CoreEvent] = []
        self.messages: list[tuple[str, str, str]] = []
        self.jsonl: list[tuple[str, str, object, object]] = []
        self.writes = 0

    def now_ns(self) -> int:
        return 1

    def emit(self, event: out.CoreEvent) -> None:
        self.events.append(event)

    def message(self, level: str, source: str, text: str) -> None:
        self.messages.append((level, source, text))

    def info(self, source: str, text: str) -> None:
        self.message("info", source, text)

    def warn(self, source: str, text: str) -> None:
        self.message("warning", source, text)

    def jsonl_camera_setting(self, camera: CameraId, name: str, old: object, new: object) -> None:
        self.jsonl.append((camera, name, old, new))

    def write_camera_settings(self) -> None:
        self.writes += 1

    def texts(self, level: str) -> list[str]:
        return [text for lv, _, text in self.messages if lv == level]


@pytest.fixture
def host() -> Host:
    return Host()


@pytest.fixture
def controls(host: Host) -> CameraControls:
    return CameraControls(host)


def _wanted(controls: CameraControls, camera: CameraId = "a") -> list[dict[str, float]]:
    return [r.wanted for r in controls.pending(camera)]


# ====================================================================== the requests


def test_a_request_waits_for_its_event(host: Host, controls: CameraControls) -> None:
    controls.request("a", {"gain": 2})
    assert _wanted(controls) == [{"gain": 2.0}] and host.jsonl == [] and host.writes == 0
    host.frames.apply("a", {"gain": 2.0})
    controls.on_applied("a", {"controls": {"gain": 2.0}})
    assert controls.pending("a") == ()
    assert host.jsonl == [("a", "gain", 0.0, 2.0)] and host.writes == 1
    settings = controls.settings["a"]
    assert settings is not None and settings["gain"] == 2.0


def test_each_request_has_its_own_number(controls: CameraControls) -> None:
    controls.request("a", {"gain": 1.0})
    controls.request("b", {"gain": 1.0})
    controls.request("a", {"gain": 1.0})
    numbers = [r.number for c in ("a", "b") for r in controls.pending(c)]  # type: ignore[arg-type]
    assert sorted(numbers) == [1, 2, 3]
    # Two equal requests: each event ends one of them, the oldest first.
    controls.on_applied("a", {"controls": {"gain": 1.0}})
    assert [r.number for r in controls.pending("a")] == [3]
    controls.on_applied("a", {"controls": {"gain": 1.0}})
    assert controls.pending("a") == ()
    assert len(controls.pending("b")) == 1  # the other camera does not change


def test_an_event_ends_the_request_with_its_controls(host: Host, controls: CameraControls) -> None:
    """Not the oldest request: the event names the controls."""
    controls.request("a", {"gain": 1.0})
    controls.request("a", {"gain": 2.0})
    controls.on_failed("a", {"what": "controls", "controls": {"gain": 2.0}}, "not set")
    assert _wanted(controls) == [{"gain": 1.0}]
    host.frames.apply("a", {"gain": 1.0})
    controls.on_applied("a", {"controls": {"gain": 1.0}})
    assert controls.pending("a") == () and host.jsonl == [("a", "gain", 0.0, 1.0)]


def test_an_event_of_no_request_removes_no_request(host: Host, controls: CameraControls) -> None:
    """The camera connected between the request and the read of the command: the request is
    done already, and its event comes later. The next request keeps its own event."""
    host.frames.is_connected["a"] = False
    controls.request("a", {"gain": 1.0})
    host.frames.is_connected["a"] = True
    controls.request("a", {"gain": 2.0})
    host.frames.apply("a", {"gain": 1.0})
    controls.on_applied("a", {"controls": {"gain": 1.0}})
    assert _wanted(controls) == [{"gain": 2.0}]
    host.frames.apply("a", {"gain": 2.0})
    controls.on_applied("a", {"controls": {"gain": 2.0}})
    assert controls.pending("a") == ()
    assert host.jsonl[-1] == ("a", "gain", 0.0, 2.0)


def test_an_event_without_controls_ends_the_oldest_request(
    host: Host, controls: CameraControls
) -> None:
    controls.on_applied("a", {})  # no request: only the settings are read
    assert host.jsonl == [] and host.writes == 1
    controls.request("a", {"gain": 1.0})
    controls.request("a", {"gain": 2.0})
    controls.on_failed("a", {"what": "controls"}, "not set")
    assert _wanted(controls) == [{"gain": 2.0}]


def test_the_old_value_is_the_value_of_the_request_before(
    host: Host, controls: CameraControls
) -> None:
    for gain in (1.0, 2.0):
        controls.request("a", {"gain": gain})
    for gain in (1.0, 2.0):
        host.frames.apply("a", {"gain": gain})
        controls.on_applied("a", {"controls": {"gain": gain}})
    assert host.jsonl == [("a", "gain", 0.0, 1.0), ("a", "gain", 1.0, 2.0)]


def test_a_request_of_a_disconnected_camera_is_done_at_once(
    host: Host, controls: CameraControls
) -> None:
    """Issue #338: only this request. The older one waits for the connect."""
    controls.request("a", {"gain": 1.0})
    host.frames.is_connected["a"] = False
    controls.on_disconnected("a")
    controls.request("a", {"exposure": -5.0})
    assert _wanted(controls) == [{"gain": 1.0}]
    assert host.jsonl == [("a", "exposure", -6.0, -5.0)]
    (status,) = host.events
    assert isinstance(status, out.CameraStatus) and "is not connected" in status.text
    settings = controls.settings["a"]
    assert settings is not None and settings["exposure"] == -5.0
    controls.on_tick()  # the old settings of the service do not replace the new ones
    assert controls.settings["a"] == settings

    host.frames.is_connected["a"] = True
    host.frames.apply("a", {"gain": 1.0, "exposure": -5.0})
    controls.request("a", {"gain": 7.0})  # after the connect, before its event
    controls.on_connected("a", None)
    assert _wanted(controls) == [{"gain": 7.0}]
    assert host.jsonl[1:] == [("a", "gain", 0.0, 1.0)]


@pytest.mark.parametrize(
    ("camera", "wanted"), [("c", {"gain": 1.0}), ("a", {}), ("a", {"gain": "x"}), ("a", None)]
)
def test_a_bad_request_sends_nothing(
    host: Host, controls: CameraControls, camera: str, wanted: Any
) -> None:
    controls.request(camera, wanted)
    assert host.frames.control_requests == [] and len(host.texts("error")) == 1
    assert controls.pending("a") == ()


def test_a_request_that_the_service_does_not_take_is_not_kept(
    host: Host, controls: CameraControls
) -> None:
    host.frames.error = ValueError("no camera service")
    controls.request("a", {"gain": 1.0})
    assert controls.pending("a") == () and host.jsonl == []
    assert host.texts("error") == ["camera controls not set: no camera service"]


# ====================================================================== the settings


def test_the_settings_are_written_again_after_the_first_frame(
    host: Host, controls: CameraControls
) -> None:
    controls.first_settings("a", {"gain": 0.0})
    controls.first_settings("b", None)
    assert controls.settings == {"a": {"gain": 0.0}, "b": None}
    host.frames.pixels["a"] = host.frames.pixels["b"] = None
    controls.on_tick()
    assert host.writes == 0
    host.frames.pixels["a"] = "8-bit grey"
    controls.on_tick()
    controls.on_tick()
    settings = controls.settings["a"]
    assert host.writes == 1 and settings is not None and settings["pixels"] == "8-bit grey"


# ====================================================================== the exposure


def test_a_short_exposure_is_raised_one_time(host: Host, controls: CameraControls) -> None:
    host.frames.controls["a"]["exposure"] = -8.0
    controls.check_exposures()
    controls.check_exposures()
    assert host.frames.control_requests == [("a", {"exposure": -6.0})]
    (request,) = controls.pending("a")
    assert request.auto_target == -6
    host.frames.apply("a", {"exposure": -6.0})
    controls.on_applied("a", {"controls": {"exposure": -6.0}})
    assert host.jsonl == [("a", "exposure", -8.0, -6.0)] and host.texts("warning") == []


@pytest.mark.parametrize("failure", ["readback", "event", "send"])
def test_a_failed_tune_is_not_repeated_until_the_camera_connects_again(
    host: Host, controls: CameraControls, failure: str
) -> None:
    host.frames.controls["a"]["exposure"] = -8.0
    if failure == "send":
        host.frames.error = RuntimeError("busy")
    controls.check_exposures()
    if failure == "readback":
        controls.on_applied("a", {"controls": {"exposure": -6.0}})
    elif failure == "event":
        controls.on_failed("a", {"controls": {"exposure": -6.0}, "error": "busy"}, "not set")
    assert len(host.texts("warning")) == 1 and controls.pending("a") == ()
    host.frames.error = None
    host.frames.control_requests.clear()
    controls.check_exposures()
    assert host.frames.control_requests == [] and len(host.texts("warning")) == 1
    controls.on_disconnected("a")
    controls.on_connected("a", None)
    assert host.frames.control_requests == [("a", {"exposure": -6.0})]


def test_a_user_exposure_below_the_minimum_sets_nothing(
    host: Host, controls: CameraControls
) -> None:
    controls.request("a", {"exposure": -7.0, "gain": 3.0})
    assert host.frames.control_requests == [] and controls.pending("a") == ()
    assert "Nothing was set." in host.texts("error")[0]
    (status,) = host.events
    assert isinstance(status, out.CameraStatus) and status.text == host.texts("error")[0]


def test_an_exposure_that_cannot_be_checked_gives_one_warning(
    host: Host, controls: CameraControls
) -> None:
    host.frames.exposure_unit["a"] = "ms"
    controls.check_exposures()
    controls.check_exposures()
    assert len(host.texts("warning")) == 1 and "is not supported" in host.texts("warning")[0]
    assert host.frames.control_requests == []
