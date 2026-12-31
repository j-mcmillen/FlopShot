"""The identity of each camera in the camera calibration (issue #422; calibration.md section
10.1): the result file, capture.json, the three rules of the check, the core and the analysis.
No hardware: test cameras and synthetic values."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from flopshot.calibration import cli
from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.capture import (
    PictureFolder,
    capture_devices,
    capture_info,
    read_capture_info,
)
from flopshot.calibration.devices import compare_devices
from flopshot.calibration.result import (
    CalibrationFileError,
    CalibrationMismatch,
    CalibrationResult,
    Optics,
    identifier,
    read_calibration,
    write_calibration,
)
from flopshot.calibration.solve import calibrate
from flopshot.calibration.store import (
    RealCalibrationProvider,
    calibration_root_for,
    record_devices,
    save_camera_calibration,
)
from flopshot.cameras.identity import CameraIdentity
from flopshot.cameras.interface import DeviceIdentity
from flopshot.cameras.test_layer import TestCameraLayer
from flopshot.storage.model import CameraDevice
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.camera import stereo_rig


def serial(value: str) -> CameraIdentity:
    return CameraIdentity("usb-serial", value, "USB Camera")


def port(value: str) -> CameraIdentity:
    return CameraIdentity("usb-path", value, "USB Camera")


SERIALS = {"a": serial("SN-A"), "b": serial("SN-B")}
PORTS = {"a": port("USB(1)"), "b": port("USB(2)")}


def exchanged(devices):
    return {"a": devices["b"], "b": devices["a"]}


def exact(devices=None) -> CalibrationResult:
    return exact_result(
        synthetic_camera_calibration(stereo_rig(0.25), calibration_id="truth"), devices=devices
    )


def codes(check) -> list[tuple[str, str | None]]:
    return [(w.code, w.camera) for w in check.warnings]


# ---------------------------------------------------------------------------- the file


@pytest.mark.parametrize("devices", [SERIALS, PORTS, {"a": SERIALS["a"], "b": None}])
def test_the_file_keeps_the_identity_of_each_camera(tmp_path: Path, devices) -> None:
    res = exact(devices)
    path = write_calibration(res, tmp_path / "cal.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["format_version"] == 1
    assert data["devices"]["a"] == devices["a"].json()
    back = read_calibration(path)
    assert back.devices == devices
    assert back.with_identifier().calibration_id == res.calibration_id
    # The identity is a part of the content: other cameras give another identifier.
    assert exact(exchanged(devices)).calibration_id != res.calibration_id


def test_an_old_file_is_read_verifies_and_gives_a_warning(tmp_path: Path) -> None:
    doc = exact().document()
    assert "devices" not in doc  # the content of a file from before issue #422
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"calibration_id": identifier(doc), **doc}), encoding="utf-8")
    old = read_calibration(path)
    assert old.devices is None
    # The store writes it again: the same identifier.
    kept = save_camera_calibration(old, tmp_path / "store")
    assert kept.stem == old.calibration_id == identifier(doc)
    assert "devices" not in json.loads(kept.read_text(encoding="utf-8"))
    check = old.check_devices(SERIALS)
    assert check.problem is None
    assert codes(check) == [("no_identity_in_calibration", None)]
    assert "camera A and camera B" in check.warnings[0].text
    assert old.camera_calibration(devices=SERIALS).calibration_id == old.calibration_id


@pytest.mark.parametrize(
    "devices",
    [
        [],
        {"a": None},
        {"a": None, "b": None, "c": None},
        {"a": {"kind": "other", "value": "x", "name": ""}, "b": None},
        {"a": "SN-A", "b": None},
    ],
)
def test_a_file_with_a_bad_identity_is_refused(devices) -> None:
    doc = {**exact(SERIALS).document(), "devices": devices}
    with pytest.raises(CalibrationFileError, match="devices"):
        CalibrationResult.from_json({"calibration_id": identifier(doc), **doc})


# ---------------------------------------------------------------------------- the rules


def test_the_same_cameras_give_no_warning() -> None:
    for devices in (SERIALS, PORTS):
        check = compare_devices(devices, devices)
        assert check.problem is None and check.warnings == ()
    # The case of the letters and the name do not count.
    assert compare_devices(SERIALS, {"a": CameraIdentity("usb-serial", "sn-a")}).warnings == ()


@pytest.mark.parametrize("devices", [SERIALS, PORTS])
def test_exchanged_cameras_are_a_mismatch_that_names_the_cause(devices) -> None:
    """The case of issue #422: camera A and camera B changed places."""
    res = exact(devices)
    with pytest.raises(CalibrationMismatch, match="camera A and camera B are exchanged") as exc:
        res.camera_calibration({"a": 0, "b": 0}, devices=exchanged(devices))
    text = str(exc.value)
    # What to do (the connection page is the usual place, and only the start shows it).
    assert "lose the app, start it again" in text and "connection page" in text
    assert "--camera-a" in text and "calibration again" in text


def test_another_serial_number_is_a_mismatch() -> None:
    check = compare_devices(SERIALS, {"a": SERIALS["a"], "b": serial("SN-C")})
    assert check.problem is not None
    assert "camera B is another device" in check.problem
    assert "SN-B" in check.problem and "SN-C" in check.problem
    # Only one camera connected, and it was the other camera: the message names it.
    check = compare_devices(SERIALS, {"a": SERIALS["b"]})
    assert check.problem is not None
    assert "camera A is the device that was camera B" in check.problem


def test_another_usb_path_is_a_warning_with_the_two_possibilities() -> None:
    check = compare_devices(PORTS, {"a": PORTS["a"], "b": port("USB(3)")})
    assert check.problem is None
    assert codes(check) == [("other_usb_port", "b")]
    text = check.warnings[0].text
    assert "same camera on another USB port" in text and "another camera" in text
    # Camera A is on the port of camera B, and camera B is on a new port: not exchanged.
    check = compare_devices(PORTS, {"a": PORTS["b"], "b": port("USB(3)")})
    assert check.problem is None
    assert codes(check) == [("usb_port_of_other_camera", "a"), ("other_usb_port", "b")]


def test_the_text_for_usb_ports_tells_only_the_ports_and_the_two_remedies() -> None:
    """A USB path is the port, not the camera: the text does not name a device."""
    text = compare_devices(PORTS, exchanged(PORTS)).problem
    assert text is not None
    assert "camera A is on the USB port that camera B had" in text
    assert "camera B is on the USB port that camera A had" in text
    assert "is the device that was" not in text
    assert "Put the USB cables back" in text and "connection page" in text
    # A serial number is the camera: the text names the device, and no cable.
    text = compare_devices(SERIALS, exchanged(SERIALS)).problem
    assert text is not None
    assert "camera A is the device that was camera B" in text
    assert "USB port" not in text and "cables" not in text
    # One camera of each kind: each camera with its own words.
    mixed = {"a": SERIALS["a"], "b": PORTS["b"]}
    text = compare_devices(mixed, exchanged(mixed)).problem
    assert text is not None
    assert "camera A is on the USB port that camera B had" in text
    assert "camera B is the device that was camera A" in text
    # The warning for one camera on the port of the other camera.
    (warning,) = compare_devices(PORTS, {"a": PORTS["b"]}).warnings
    assert "put the USB cables back" in warning.text and "connection page" in warning.text


P1, P2, P3, P9 = (port(f"USB({n})") for n in (1, 2, 3, 9))
SA, SB = SERIALS["a"], SERIALS["b"]


@pytest.mark.parametrize(
    ("stored", "present", "problem"),
    [
        # The three cases of the review of #448.
        ((P1, SB), {"a": SB, "b": P9}, "camera A is the device that was camera B"),
        ((P1, SB), {"a": SB}, "camera A is the device that was camera B"),
        ((SA, None), {"a": P3, "b": SA}, "camera B is the device that was camera A"),
        # Camera B first, and the two cameras exchanged.
        ((SA, P2), {"b": SA}, "camera B is the device that was camera A"),
        ((SA, P2), {"a": P2, "b": SA}, "are exchanged"),
        ((None, SB), {"a": SB, "b": None}, "camera A is the device that was camera B"),
    ],
)
def test_a_serial_number_of_the_other_camera_is_always_a_mismatch(stored, present, problem) -> None:
    """A serial number stays with its camera, also when this camera had a USB path or no
    identity at the calibration."""
    check = compare_devices(dict(zip("ab", stored, strict=True)), present)
    assert check.problem is not None and problem in check.problem
    assert "--camera-a" in check.problem


@pytest.mark.parametrize(
    ("stored", "present", "expected"),
    [
        # A path of the other camera: the port of the other camera, for each kind of identity.
        ((SA, P2), {"a": P2}, [("usb_port_of_other_camera", "a")]),
        (
            (SA, P2),
            {"a": P2, "b": P9},
            [("usb_port_of_other_camera", "a"), ("other_usb_port", "b")],
        ),
        (
            (None, P2),
            {"a": P2},
            [("no_identity_in_calibration", "a"), ("usb_port_of_other_camera", "a")],
        ),
        # Control cases: nothing tells that the cameras changed places.
        ((P1, SB), {"a": P1, "b": SB}, []),
        ((SA, P2), {"a": P9, "b": P2}, [("identity_not_comparable", "a")]),
        ((P1, SB), {"a": serial("SN-C"), "b": SB}, [("identity_not_comparable", "a")]),
        ((SA, None), {"a": SA, "b": SB}, [("no_identity_in_calibration", "b")]),
        ((None, None), {"a": SB, "b": SA}, [("no_identity_in_calibration", None)]),
        # Equal identities of the two cameras (the test cameras).
        ((P1, P1), {"a": P1, "b": P1}, []),
        ((SA, SA), {"a": SA}, [("same_serial", None)]),
    ],
)
def test_a_usb_port_of_the_other_camera_and_the_control_cases(stored, present, expected) -> None:
    check = compare_devices(dict(zip("ab", stored, strict=True)), present)
    assert check.problem is None and codes(check) == expected


def test_an_identity_that_cannot_be_checked_is_a_warning() -> None:
    check = compare_devices(SERIALS, {"a": None, "b": SERIALS["b"]})
    assert check.problem is None and codes(check) == [("no_identity_of_camera", "a")]
    # A serial number and a path: not known if it is another device.
    check = compare_devices(SERIALS, {"a": PORTS["a"], "b": SERIALS["b"]})
    assert check.problem is None and codes(check) == [("identity_not_comparable", "a")]
    # Camera B has an identity in the file, camera A has none.
    check = compare_devices({"a": None, "b": SERIALS["b"]}, SERIALS)
    assert check.problem is None and codes(check) == [("no_identity_in_calibration", "a")]


def test_equal_identities_of_the_two_cameras_are_not_exchanged() -> None:
    layers = {c: TestCameraLayer() for c in ("a", "b")}
    from flopshot.cameras.identity import camera_identity

    same = {c: camera_identity(layer.identity()) for c, layer in layers.items()}
    assert same["a"] is not None and same["a"] == same["b"]
    check = compare_devices(same, same)
    assert check.problem is None and check.warnings == ()
    # Two real cameras with one serial number: accepted, but the app tells the limit.
    twins = {"a": serial("0001"), "b": serial("0001")}
    check = compare_devices(twins, twins)
    assert check.problem is None and codes(check) == [("same_serial", None)]


# ---------------------------------------------------------------------------- capture and solve


def test_capture_json_keeps_the_identity(tmp_path: Path) -> None:
    info = capture_info(DEFAULT_BOARD, {"a": 0, "b": 0}, Optics(), devices=PORTS)
    PictureFolder(tmp_path / "new", info)
    assert capture_devices(read_capture_info(tmp_path / "new")) == PORTS
    # An old capture.json and a folder without it: not known.
    PictureFolder(tmp_path / "old", capture_info(DEFAULT_BOARD, {"a": 0, "b": 0}, Optics()))
    for folder in (tmp_path / "old", tmp_path):
        assert capture_devices(read_capture_info(folder)) == {"a": None, "b": None}
    path = tmp_path / "new" / "capture.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["devices"]["b"] = {"kind": "x"}
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="devices, camera B"):
        read_capture_info(tmp_path / "new")


def test_the_calculation_warns_about_a_missing_identity() -> None:
    def reasons(devices):
        res = calibrate([], DEFAULT_BOARD, devices=devices)
        return res, [r for r in res.reasons if r.code == "no_camera_identity"]

    res, found = reasons(SERIALS)
    assert res.devices == SERIALS and found == []
    res, (reason,) = reasons({"a": None, "b": None})
    assert res.devices == {"a": None, "b": None}
    assert reason.level == "warning" and reason.camera is None
    res, (reason,) = reasons({"a": SERIALS["a"], "b": None})
    assert reason.camera == "b" and "camera B" in reason.text


class _Grey:
    description = "grey"

    def image(self, index, t_ns=0):
        img = np.full((80, 128), 90 + index % 5, np.uint8)
        return img, "png-gray8", 128, 80


def test_the_capture_command_records_the_identity(tmp_path: Path, capsys) -> None:
    layers = {
        "a": TestCameraLayer(_Grey(), identity=DeviceIdentity("Cam", "USB(1)", "SN-A")),
        "b": TestCameraLayer(_Grey(), identity=DeviceIdentity("Cam", "USB(2)", None)),
    }
    folder = tmp_path / "pics"
    args = ["capture", str(folder), "--rotation-a", "0", "--rotation-b", "0"]
    cli.main([*args, "--seconds", "1", "--no-solve"], layers=layers)
    capsys.readouterr()
    assert json.loads((folder / "capture.json").read_text(encoding="utf-8"))["devices"] == {
        "a": {"kind": "usb-serial", "value": "SN-A", "name": "Cam"},
        "b": {"kind": "usb-path", "value": "USB(2)", "name": "Cam"},
    }


def test_the_window_copies_the_identity_from_capture_json(tmp_path: Path) -> None:
    """The calculation of the page Camera calibration (not the command): the result file has the
    identity of capture.json. The grey pictures give a refused result, which is written too."""
    from flopshot.ui.calibration_files import solve_picture_folder

    grey = np.full((400, 640), 90, np.uint8)
    for name, devices in (("known", SERIALS), ("old", None)):
        info = capture_info(DEFAULT_BOARD, {"a": 0, "b": 0}, Optics(), devices=devices)
        folder = PictureFolder(tmp_path / name, info)
        for k in range(2):
            folder.write_picture(f"p{k}", {"a": grey, "b": grey}, {"a": 0, "b": 0})
        solve = solve_picture_folder(tmp_path / name, calibration_root=tmp_path / "store")
        assert read_calibration(solve.file).devices == (devices or {"a": None, "b": None})
        missing = [x for x in solve.result.reasons if x.code == "no_camera_identity"]
        assert len(missing) == (0 if devices else 1)


def test_the_report_shows_the_identity() -> None:
    text = cli.report_text(exact({"a": SERIALS["a"], "b": None}))
    assert "camera A: serial number SN-A" in text and "camera B: no identity" in text


# ---------------------------------------------------------------------------- the analysis


def _record(devices):
    settings = {c: {"rotation": 0} for c in ("a", "b")}
    cams = {c: SimpleNamespace(device=d, frames=[]) for c, d in devices.items()}
    return SimpleNamespace(camera_settings=settings, cameras=cams)


def test_the_analysis_refuses_a_record_of_exchanged_cameras(tmp_path: Path, caplog) -> None:
    res = exact(SERIALS)
    save_camera_calibration(res, tmp_path)
    provider = RealCalibrationProvider(tmp_path)
    good = {c: CameraDevice("Cam", "USB(1)", f"SN-{c.upper()}") for c in ("a", "b")}
    assert record_devices(_record(good)) == {
        c: CameraIdentity("usb-serial", f"SN-{c.upper()}", "Cam") for c in ("a", "b")
    }
    assert provider._camera_calibration(res.calibration_id, _record(good)) is not None
    assert not caplog.records
    with pytest.raises(CalibrationMismatch, match="are exchanged"):
        provider._camera_calibration(res.calibration_id, _record(exchanged(good)))
    # A record without the identity: used, with one warning in the log for each camera.
    empty = _record({c: CameraDevice(None, None, None) for c in ("a", "b")})
    for _ in range(2):
        assert provider._camera_calibration(res.calibration_id, empty) is not None
    assert len([r for r in caplog.records if "cannot check" in r.getMessage()]) == 2


def test_a_camera_with_frames_and_no_device_is_a_camera_without_identity(
    tmp_path: Path, caplog
) -> None:
    """A camera that gave frames is compared: its identity is not known. A camera without
    frames and without a device is not in the record."""
    record = _record({"a": None, "b": None})
    record.cameras["a"].frames = [SimpleNamespace(width=None, height=None)]
    assert record_devices(record) == {"a": None}
    res = exact(SERIALS)
    save_camera_calibration(res, tmp_path)
    provider = RealCalibrationProvider(tmp_path)
    assert provider._camera_calibration(res.calibration_id, record) is not None
    (text,) = [x.getMessage() for x in caplog.records if "camera calibration" in x.getMessage()]
    assert "camera A reports no serial number and no USB path" in text


# ---------------------------------------------------------------------------- the core


def _connect(rig, camera: str, identity: CameraIdentity | None) -> None:
    from flopshot.cameras.service import CameraEvent

    is_serial = identity is not None and identity.kind == "usb-serial"
    value = None if identity is None else identity.value
    device = {"name": "Cam", "path": None if is_serial else value}
    device["serial"] = value if is_serial else None
    detail = {"device": device, "settings": {"rotation": 0}}
    rig.core.handle(CameraEvent(camera, "connected", 5, f"Camera {camera} is connected.", detail))


def _rig(tmp_path: Path, res: CalibrationResult):
    import core_rig

    save_camera_calibration(res, calibration_root_for(tmp_path / "rig"))
    return core_rig.Rig(tmp_path / "rig")


def _session_json(rig) -> dict:
    rig.writer.flush()
    return json.loads((rig.session.folder / "session.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("devices", [SERIALS, PORTS])
def test_the_core_does_not_use_the_calibration_of_exchanged_cameras(
    tmp_path: Path, devices
) -> None:
    from flopshot.core import outputs as out
    from flopshot.ui.status import calibration_text

    rig = _rig(tmp_path, exact(devices))
    _connect(rig, "a", devices["b"])
    _connect(rig, "b", devices["a"])
    manager = rig.core.calibration
    assert manager.camera_calibration is None
    assert "camera A and camera B are exchanged" in manager.camera_problem
    assert any("are exchanged" in m for m in rig.messages("warning"))
    event = rig.of(out.CalibrationStatusEvent)[-1]
    assert calibration_text(event)[0] == "Cam cal problem"
    assert "are exchanged" in calibration_text(event)[2]
    # Not linked, also not after the connect of the first camera only.
    assert "calibration_id" not in _session_json(rig)


def test_the_core_uses_the_calibration_with_a_warning_for_another_port(tmp_path: Path) -> None:
    res = exact(PORTS)
    rig = _rig(tmp_path, res)
    _connect(rig, "a", PORTS["a"])
    _connect(rig, "b", port("USB(3)"))
    rig.core._write_session_cameras()  # the same cameras again: no second warning
    assert rig.core.calibration.camera_problem is None
    assert _session_json(rig)["calibration_id"] == res.calibration_id
    (warning,) = [m for m in rig.messages("warning") if "camera calibration" in m]
    assert "another USB port" in warning


def test_the_core_links_after_the_second_camera_when_the_first_is_on_the_other_port(
    tmp_path: Path,
) -> None:
    res = exact(PORTS)
    rig = _rig(tmp_path, res)
    _connect(rig, "a", PORTS["b"])
    assert "calibration_id" not in _session_json(rig)
    _connect(rig, "b", port("USB(3)"))
    assert _session_json(rig)["calibration_id"] == res.calibration_id


def test_the_core_links_after_the_second_camera_also_for_two_kinds_of_identity(
    tmp_path: Path,
) -> None:
    """Review of #448: camera A had a serial number, camera B a USB path. Camera A is on the
    port of camera B, and then camera B is the device of camera A."""
    rig = _rig(tmp_path, exact({"a": SA, "b": P2}))
    _connect(rig, "a", P2)
    assert "calibration_id" not in _session_json(rig)
    _connect(rig, "b", SA)
    assert "calibration_id" not in _session_json(rig)
    assert "are exchanged" in rig.core.calibration.camera_problem


def test_the_texts_while_the_app_waits_for_the_second_camera(tmp_path: Path) -> None:
    """Only one camera, on the port of the other camera: the session is not linked, thus no
    text says that the calibration is used or active."""
    from flopshot.core import outputs as out
    from flopshot.ui.status import calibration_text

    def texts() -> tuple[list[str], str]:
        found = [m for m in rig.messages("warning") if "camera calibration" in m]
        return found, calibration_text(rig.of(out.CalibrationStatusEvent)[-1])[2]

    waits = "waits for the second camera before it uses the calibration"
    res = exact(PORTS)
    rig = _rig(tmp_path, res)
    _connect(rig, "a", PORTS["b"])
    (warning,), tip = texts()
    for text in (warning, tip):
        assert waits in text and "is used" not in text and "active" not in text
        assert "the analysis uses it" not in text
    assert "camera A is on the USB port that camera B had" in warning
    # The same state again: no second warning. The window makes it active again: the same.
    rig.core._write_session_cameras()
    rig.core.calibration.reload_camera_calibration()
    assert texts() == ([warning], tip)
    # The second camera connects: the calibration is used, and the warnings say it.
    _connect(rig, "b", port("USB(3)"))
    assert _session_json(rig)["calibration_id"] == res.calibration_id
    (_, port_of_other, other_port), tip = texts()
    assert "is used, but camera A is on the USB port that camera B had" in port_of_other
    assert "is used, but camera B" in other_port
    assert waits not in tip and "active" in tip


def _disconnect(rig, camera: str) -> None:
    from flopshot.cameras.service import CameraEvent

    rig.core.handle(CameraEvent(camera, "disconnected", 6, f"Camera {camera} is gone.", {}))


def _connect_again(rig, devices) -> None:
    for c in ("a", "b"):
        _disconnect(rig, c)
    for c in ("a", "b"):
        _connect(rig, c, devices[c])


def _session_calibration(rig) -> bool:
    """The command of a session calibration with two frames. True: it started."""
    from flopshot.core import commands as cmd

    models = rig.core.calibration.camera_result.cameras
    a, b = (np.zeros((models[c].height_px, models[c].width_px), np.uint8) for c in "ab")
    rig.core.handle(cmd.RunSessionCalibration(frames_a=(a,), frames_b=(b,)))
    return rig.core.calibration.session_cal_active


@pytest.mark.parametrize("devices", [SERIALS, PORTS, {"a": SA, "b": P2}])
def test_the_core_finds_cameras_that_change_places_during_a_session(
    tmp_path: Path, devices
) -> None:
    """Review of #448: correct devices connect, and after a disconnect they come back
    exchanged (the two USB cables changed places)."""
    from flopshot.core import outputs as out
    from flopshot.ui.status import calibration_text

    res = exact(devices)
    rig = _rig(tmp_path, res)
    for c in ("a", "b"):
        _connect(rig, c, devices[c])
    first = _session_json(rig)
    assert first["calibration_id"] == res.calibration_id
    _connect_again(rig, exchanged(devices))
    manager = rig.core.calibration
    assert manager.camera_calibration is None and "are exchanged" in manager.camera_problem
    assert calibration_text(rig.of(out.CalibrationStatusEvent)[-1])[0] == "Cam cal problem"
    # The session was linked before: the link stays, and the warning says so.
    assert "the link stays" in [m for m in rig.messages("warning") if "are exchanged" in m][-1]
    # session.json keeps the link and the identity of the first connect.
    assert _session_json(rig)["cameras"] == first["cameras"]
    assert _session_json(rig)["calibration_id"] == res.calibration_id
    # No session calibration, and the gate is not locked.
    assert not _session_calibration(rig)
    assert "Session calibration not started" in rig.messages("warning")[-1]
    # The correct devices again: the calibration is used again, and a session calibration runs.
    _connect_again(rig, devices)
    assert manager.camera_problem is None and manager.camera_calibration is not None
    assert _session_calibration(rig)


@pytest.mark.parametrize("devices", [SERIALS, PORTS, {"a": SA, "b": P2}])
def test_the_core_uses_the_calibration_when_exchanged_cameras_come_back_correct(
    tmp_path: Path, devices
) -> None:
    from flopshot.core import outputs as out
    from flopshot.ui.status import calibration_text

    res = exact(devices)
    rig = _rig(tmp_path, res)
    for c in ("a", "b"):
        _connect(rig, c, exchanged(devices)[c])
    assert "calibration_id" not in _session_json(rig)
    assert not _session_calibration(rig)
    warnings = rig.messages("warning")
    _connect_again(rig, devices)
    # No warning about a camera that is not connected any more.
    assert rig.messages("warning") == warnings
    assert rig.core.calibration.camera_problem is None
    assert _session_json(rig)["calibration_id"] == res.calibration_id
    assert calibration_text(rig.of(out.CalibrationStatusEvent)[-1])[0].startswith("No sess cal")
    assert _session_calibration(rig)
    # The record of the session calibration has the cameras that took its frames.
    record = rig.writer.items[-1]
    assert [record.cameras[c].device for c in "ab"] == [
        CameraDevice(
            "Cam",
            devices[c].value if devices[c].kind == "usb-path" else None,
            devices[c].value if devices[c].kind == "usb-serial" else None,
        )
        for c in "ab"
    ]


def test_the_same_cameras_that_connect_again_give_no_new_check(tmp_path: Path) -> None:
    """A short disconnect: no warning, no new status, also with equal identities."""
    from flopshot.core import outputs as out

    for n, devices in enumerate((SERIALS, {"a": P1, "b": P1}, {"a": None, "b": None})):
        rig = _rig(tmp_path / str(n), exact(devices))
        for c in ("a", "b"):
            _connect(rig, c, devices[c])
        before = rig.messages("warning"), len(rig.of(out.CalibrationStatusEvent))
        _connect_again(rig, devices)
        assert (rig.messages("warning"), len(rig.of(out.CalibrationStatusEvent))) == before
        assert rig.core.calibration.frame_devices().keys() == {"a", "b"}


def test_the_check_with_the_image_size_also_compares_the_cameras(tmp_path: Path) -> None:
    """``checked_camera_calibration`` (the last check of a session calibration, with the image
    size) compares the identity itself."""
    rig = _rig(tmp_path, exact(SERIALS))
    for c in ("a", "b"):
        _connect(rig, c, SERIALS[c])
    manager = rig.core.calibration
    models = manager.camera_result.cameras
    sizes = {c: (models[c].width_px, models[c].height_px) for c in ("a", "b")}
    assert manager.checked_camera_calibration(sizes) is not None
    _connect_again(rig, exchanged(SERIALS))
    with pytest.raises(CalibrationMismatch, match="are exchanged"):
        manager.checked_camera_calibration(sizes)


def test_a_calibration_that_the_window_makes_active_gives_the_device_warnings(
    tmp_path: Path,
) -> None:
    """The cameras are connected already, thus no connect event gives the warning later."""
    rig = _rig(tmp_path, exact(SERIALS))
    for c in ("a", "b"):
        _connect(rig, c, SERIALS[c])
    assert not [m for m in rig.messages("warning") if "camera calibration" in m]
    other = exact({"a": SA, "b": P2})
    save_camera_calibration(other, calibration_root_for(tmp_path / "rig"))
    rig.core.calibration.reload_camera_calibration()
    (warning,) = [m for m in rig.messages("warning") if "camera calibration" in m]
    assert f"{other.calibration_id} is used, but camera B reports the serial number" in warning


def test_the_core_accepts_an_old_calibration_with_one_warning(tmp_path: Path) -> None:
    res = exact()
    rig = _rig(tmp_path, res)
    rig.core.calibration.warn_at_start()
    for c in ("a", "b"):
        _connect(rig, c, SERIALS[c])
    assert _session_json(rig)["calibration_id"] == res.calibration_id
    (warning,) = [m for m in rig.messages("warning") if "camera calibration" in m]
    assert "has no identity of camera A and camera B" in warning
