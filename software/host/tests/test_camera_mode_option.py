"""The camera mode option of the real cameras (``--camera-mode trigger|stream``) in
``flopshot`` and ``flopshot-record``: trigger mode gives the watch frames of the tee watcher
on the real cameras (after the camera probe, issue #26). The default stays stream."""

from __future__ import annotations

from typing import Any

import pytest

import flopshot.ui.app as ui_app
from flopshot.__main__ import build_parser, ignored_options, main
from flopshot.core.app import SessionParams
from flopshot.runner import cli


class _Layer:
    def __init__(self, locator: Any, config: Any = None) -> None:
        self.locator = locator
        self.config = config


@pytest.fixture
def fake_layer(monkeypatch: pytest.MonkeyPatch) -> None:
    """The DirectShow layer, without the compiled reader of this computer (issue #603)."""
    import flopshot.cameras.opencv_layer as opencv_layer
    from flopshot.cameras import backend

    monkeypatch.setattr(backend, "reader_library", lambda: (None, "a test"))

    monkeypatch.setattr(opencv_layer, "OpenCvCameraLayer", _Layer)


class _Store:
    """A preference store of the test (never the real settings file of the app)."""

    def __init__(self, values: dict[str, Any] | None = None) -> None:
        self.values = dict(values or {})

    def value(self, key: str, defaultValue: Any = None) -> Any:  # noqa: N803 (Qt name)
        return self.values.get(key, defaultValue)


@pytest.fixture(autouse=True)
def no_real_store(monkeypatch: pytest.MonkeyPatch) -> _Store:
    """flopshot-record reads the stored rotation: an empty store of the test."""
    store = _Store()
    monkeypatch.setattr(cli, "rotation_store", lambda: store)
    return store


def test_flopshot_option_default_and_trigger(monkeypatch: pytest.MonkeyPatch) -> None:
    assert build_parser().parse_args(["--port", "COM5"]).camera_mode == "stream"
    args = build_parser().parse_args(["--port", "COM5", "--camera-mode", "trigger"])
    assert args.camera_mode == "trigger"
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--port", "COM5", "--camera-mode", "fast"])
    got: list[ui_app.AppOptions] = []
    monkeypatch.setattr(ui_app, "run_app", lambda options: got.append(options) or 0)
    assert main(["--port", "COM5", "--camera-mode", "trigger"]) == 0
    assert got[-1].camera_mode == "trigger"
    sim = build_parser().parse_args(["--sim", "--camera-mode", "trigger"])
    assert any("--camera-mode" in text for text in ignored_options(sim))


@pytest.mark.usefixtures("fake_layer")
def test_real_cameras_use_the_mode() -> None:
    stream = ui_app.real_cameras(ui_app.AppOptions(port="COM5"))
    assert {c: s.mode for c, s in stream.items()} == {"a": "stream", "b": "stream"}
    trigger = ui_app.real_cameras(ui_app.AppOptions(port="COM5", camera_mode="trigger"))
    assert {c: s.mode for c, s in trigger.items()} == {"a": "trigger", "b": "trigger"}
    assert ui_app.real_cameras(ui_app.AppOptions(port="COM5", no_cameras=True)) == {}
    with pytest.raises(ValueError):
        ui_app.real_cameras(ui_app.AppOptions(port="COM5", camera_mode="fast"))


@pytest.mark.usefixtures("fake_layer")
def test_flopshot_record_option() -> None:
    args = cli.build_parser().parse_args(["--port", "COM5"])
    assert args.camera_mode == "stream"
    assert {s.mode for s in cli._cameras_real(args).values()} == {"stream"}
    args = cli.build_parser().parse_args(["--port", "COM5", "--camera-mode", "trigger"])
    assert {s.mode for s in cli._cameras_real(args).values()} == {"trigger"}


def _asked(cameras: Any) -> set[tuple[str, int, int, float, int]]:
    configs = [c.layer.config for c in cameras.values()]
    return {(c.fourcc, c.width, c.height, c.fps, c.read_ahead) for c in configs}


@pytest.mark.usefixtures("fake_layer")
def test_the_mode_gives_the_format_and_the_frame_rate(monkeypatch: pytest.MonkeyPatch) -> None:
    """Issue #532: with the format of the trigger mode, a camera in stream mode gives 10 frames
    each second, and a shot has 2 frames."""
    from flopshot.cameras.opencv_layer import STREAM_READ_AHEAD
    from flopshot.ui import connection_page

    stream = {("MJPG", 1280, 800, 60.0, STREAM_READ_AHEAD)}
    trigger = {("YUY2", 1280, 800, 10.0, 0)}
    options = ui_app.AppOptions(port="COM5")
    assert _asked(ui_app.real_cameras(options)) == stream
    options = ui_app.AppOptions(port="COM5", camera_mode="trigger")
    assert _asked(ui_app.real_cameras(options)) == trigger
    args = cli.build_parser().parse_args(["--port", "COM5"])
    assert _asked(cli._cameras_real(args)) == stream
    args = cli.build_parser().parse_args(["--port", "COM5", "--camera-mode", "trigger"])
    assert _asked(cli._cameras_real(args)) == trigger
    # The live images of the connection page: always in stream mode.
    monkeypatch.setattr(connection_page, "make_locators", lambda *_: {"a": None, "b": None})
    source = connection_page.RealCameras()
    layers = source.layers(None)  # type: ignore[arg-type]
    assert {(v.config.fourcc, v.config.fps) for v in layers.values()} == {("MJPG", 60.0)}  # type: ignore[attr-defined]


def test_flopshot_option_camera_stream_focus(monkeypatch: pytest.MonkeyPatch) -> None:
    assert build_parser().parse_args(["--port", "COM5"]).camera_stream_focus is None
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--port", "COM5", "--camera-stream-focus", "on"])
    got: list[ui_app.AppOptions] = []
    monkeypatch.setattr(ui_app, "run_app", lambda options: got.append(options) or 0)
    assert main(["--port", "COM5", "--camera-stream-focus", "manual"]) == 0
    assert got[-1].camera_stream_focus == "manual"
    sim = build_parser().parse_args(["--sim", "--camera-stream-focus", "auto"])
    assert any("--camera-stream-focus" in text for text in ignored_options(sim))


@pytest.mark.usefixtures("fake_layer")
def test_real_cameras_get_the_stream_focus_and_the_rotation() -> None:
    options = ui_app.AppOptions(port="COM5", camera_stream_focus="manual")
    cameras = ui_app.real_cameras(options, {"a": 180})
    assert cameras["a"].layer.config.rotation == 180
    assert cameras["b"].layer.config.rotation == 0
    assert {c.layer.config.stream_focus for c in cameras.values()} == {"manual"}
    default = ui_app.real_cameras(ui_app.AppOptions(port="COM5"))
    assert {c.layer.config.rotation for c in default.values()} == {0}
    assert {c.layer.config.stream_focus for c in default.values()} == {None}


@pytest.mark.usefixtures("fake_layer")
def test_flopshot_record_rotation_and_stream_focus_options() -> None:
    args = cli.build_parser().parse_args(["--port", "COM5"])
    cameras = cli._cameras_real(args)
    assert {c.layer.config.rotation for c in cameras.values()} == {0}
    args = cli.build_parser().parse_args(
        ["--port", "COM5", "--rotation-a", "180", "--camera-stream-focus", "manual"]
    )
    cameras = cli._cameras_real(args)
    assert (cameras["a"].layer.config.rotation, cameras["b"].layer.config.rotation) == (180, 0)
    assert cameras["a"].layer.config.stream_focus == "manual"
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["--port", "COM5", "--rotation-b", "90"])


@pytest.mark.usefixtures("fake_layer")
def test_flopshot_record_uses_the_stored_rotation_as_the_default(
    no_real_store: _Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review F7: without --rotation-a/-b, the rotation that the capture app stored."""
    no_real_store.values = {"cameras/a/rotation": "180", "cameras/b/rotation": 180}
    args = cli.build_parser().parse_args(["--port", "COM5"])
    assert (args.rotation_a, args.rotation_b) == (None, None)
    cameras = cli._cameras_real(args)
    assert (cameras["a"].layer.config.rotation, cameras["b"].layer.config.rotation) == (180, 180)
    # The option wins over the stored value.
    args = cli.build_parser().parse_args(["--port", "COM5", "--rotation-b", "0"])
    assert cli.rotations_of(args) == {"a": 180, "b": 0}
    # A store that cannot be read: 0.
    monkeypatch.setattr(cli, "rotation_store", lambda: 1 / 0)
    assert cli.rotations_of(cli.build_parser().parse_args(["--port", "COM5"])) == {"a": 0, "b": 0}
    help_text = cli.build_parser().format_help()
    assert "stored on this computer" in " ".join(help_text.split())


def test_the_app_factory_reads_the_rotations_at_each_session_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import flopshot.core.app as core_app
    import flopshot.link.transport as transport

    class Store:
        def __init__(self) -> None:
            self.values: dict[str, Any] = {"cameras/a/rotation": "180"}

        def value(self, key: str, defaultValue: Any = None) -> Any:  # noqa: N803 (Qt name)
            return self.values.get(key, defaultValue)

    got: list[dict[str, int] | None] = []
    monkeypatch.setattr(
        ui_app, "real_cameras", lambda options, rotations=None: got.append(rotations)
    )
    monkeypatch.setattr(transport, "TcpTransport", lambda host, port: None)
    monkeypatch.setattr(core_app, "CaptureApp", lambda *args, **kwargs: None)
    store = Store()
    factory, _ = ui_app.make_factory(ui_app.AppOptions(tcp="127.0.0.1:7878"), store)
    factory(SessionParams("s"), [])
    store.values["cameras/b/rotation"] = 180  # changed in the Cameras tab during the session
    factory(SessionParams("s"), [])
    assert got == [{"a": 180, "b": 0}, {"a": 180, "b": 180}]


def test_the_help_tells_that_the_watch_flashes_operate_in_the_two_modes() -> None:
    """Issue #527: stream mode has watch flashes too."""
    text = " ".join(build_parser().format_help().split())
    assert "stream mode has none" not in text
    assert "The watch flashes of the tee watcher operate in the two modes" in text
