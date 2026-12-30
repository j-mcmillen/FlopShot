"""The selection of the camera layer: ``--camera-backend`` and the stored value (issue #603).

No test opens a camera or uses the compiled reader of this computer."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

import pytest

import flopshot.ui.app as ui_app
from flopshot.__main__ import build_parser, ignored_options
from flopshot.cameras import backend
from flopshot.cameras.mf_layer import MfCameraLayer
from flopshot.cameras.opencv_layer import OpenCvCameraLayer
from flopshot.runner import cli
from flopshot.ui.connection_page import RealCameras

LOCATORS: dict[str, Any] = {"a": lambda: None, "b": lambda: None}
REASON = "nobody built the reader"


class Store:
    def __init__(self, **values: Any) -> None:
        self.values = {k.replace("__", "/"): v for k, v in values.items()}

    def value(self, key: str, defaultValue: Any = None) -> Any:  # noqa: N803 (Qt name)
        return self.values.get(key, defaultValue)

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802 (Qt name)
        self.values[key] = value

    def sync(self) -> None:
        pass


def no_source(*_args: Any) -> Any:
    raise AssertionError("a test opened a camera")


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backend, "reader_library", lambda: (no_source, "the reader"))


@pytest.fixture
def no_library(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backend, "reader_library", lambda: (None, REASON))
    monkeypatch.setattr(backend.sys, "platform", "win32")


def kinds(layers: dict[Any, Any]) -> set[type]:
    return {type(layer) for layer in layers.values()}


@pytest.mark.usefixtures("library")
def test_the_stream_mode_uses_the_reader_and_the_trigger_mode_directshow() -> None:
    told: list[str] = []
    make = backend.make_layers
    layers = make(LOCATORS, "stream", rotations={"a": 180}, stream_focus="manual", tell=told.append)
    assert kinds(layers) == {MfCameraLayer}
    config: Any = layers["a"].config  # type: ignore[attr-defined]
    assert (config.rotation, config.stream_focus, config.fps) == (180, "manual", 120.0)
    assert layers["b"].config.rotation == 0  # type: ignore[attr-defined]
    assert kinds(make(LOCATORS, "stream", backend="mf", tell=told.append)) == {MfCameraLayer}
    assert kinds(make(LOCATORS, "stream", backend="dshow", tell=told.append)) == {OpenCvCameraLayer}
    assert kinds(make(LOCATORS, "trigger", tell=told.append)) == {OpenCvCameraLayer}
    assert told == []
    trigger = make(LOCATORS, "trigger", backend="mf", tell=told.append)
    assert kinds(trigger) == {OpenCvCameraLayer}
    assert trigger["a"].config.fourcc == "YUY2"  # type: ignore[attr-defined]
    assert len(told) == 1 and "stream mode only" in told[0]


@pytest.mark.usefixtures("no_library")
def test_without_the_library_auto_tells_why_and_mf_is_an_error() -> None:
    told: list[str] = []
    layers = backend.make_layers(LOCATORS, "stream", tell=told.append)
    assert kinds(layers) == {OpenCvCameraLayer}
    assert len(told) == 1 and REASON in told[0]
    with pytest.raises(backend.CameraBackendError, match=REASON):
        backend.make_layers(LOCATORS, "stream", backend="mf")
    with pytest.raises(ValueError, match="auto, mf or dshow"):
        backend.make_layers(LOCATORS, "stream", backend="msmf")


def test_a_missing_module_or_a_library_that_is_not_there(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "flopshot.cameras.capture_lib", None)
    monkeypatch.delattr("flopshot.cameras.capture_lib", raising=False)
    factory, reason = backend.reader_library()
    assert factory is None and "not in this installation" in reason


def test_the_stored_backend() -> None:
    store = Store()
    assert backend.load_backend(None) == backend.load_backend(store) == "auto"
    backend.save_backend(store, "DShow")
    assert store.values == {"cameras/backend": "dshow"}
    assert backend.load_backend(store) == "dshow"
    assert backend.load_backend(Store(cameras__backend="old")) == "auto"
    with pytest.raises(ValueError):
        backend.save_backend(store, "old")


@pytest.mark.usefixtures("library")
def test_the_option_has_priority_over_the_store_in_each_program(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(cameras__backend="dshow")
    monkeypatch.setattr(cli, "rotation_store", lambda: store)
    parse = cli.build_parser().parse_args
    stored = cli._cameras_real(parse(["--port", "COM5"]))
    given = cli._cameras_real(parse(["--port", "COM5", "--camera-backend", "auto"]))
    assert kinds({c: s.layer for c, s in stored.items()}) == {OpenCvCameraLayer}
    assert kinds({c: s.layer for c, s in given.items()}) == {MfCameraLayer}
    options = ui_app.AppOptions(port="COM5")
    assert ui_app.with_stored_backend(options, store).camera_backend == "dshow"
    options = ui_app.AppOptions(port="COM5", camera_backend="mf")
    assert ui_app.with_stored_backend(options, store).camera_backend == "mf"
    assert kinds({c: s.layer for c, s in ui_app.real_cameras(options).items()}) == {MfCameraLayer}
    args = build_parser().parse_args(["--sim", "--camera-backend", "mf"])
    assert any("--camera-backend" in text for text in ignored_options(args))


@pytest.mark.usefixtures("library")
def test_the_live_images_use_the_backend_of_the_session(monkeypatch: pytest.MonkeyPatch) -> None:
    from flopshot.ui import connection_page

    monkeypatch.setattr(connection_page, "make_locators", lambda *_: LOCATORS)
    assert kinds(RealCameras().layers(None)) == {MfCameraLayer}  # type: ignore[arg-type]
    assert kinds(RealCameras(None, "dshow").layers(None)) == {OpenCvCameraLayer}  # type: ignore[arg-type]


@pytest.mark.usefixtures("no_library")
def test_the_message_goes_to_the_session_and_mf_stops_flopshot_record(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "rotation_store", Store)
    cameras = ui_app.real_cameras(ui_app.AppOptions(port="COM5"))
    assert all(REASON in setup.note for setup in cameras.values())
    # The program stops before it opens the port.
    assert cli.main(["--port", "COM5", "--camera-backend", "mf"]) == 1
    assert REASON in capsys.readouterr().out


def test_the_parsers_do_not_load_opencv() -> None:
    code = (
        "import sys; from flopshot.runner.cli import build_parser as a; "
        "from flopshot.__main__ import build_parser as b; a(); b(); sys.exit('cv2' in sys.modules)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
