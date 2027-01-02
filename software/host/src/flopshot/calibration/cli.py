"""The command ``flopshot-calibrate`` (task V3-T1, issue #75; software/docs/calibration.md).

Subcommands:

- ``board``: write the calibration board (PNG, SVG at the exact scale, JSON numbers).
- ``solve FOLDER``: calculate the calibration from a folder of pictures
  (``<name>_a.png`` / ``<name>_b.png``, ``flopshot.calibration.capture``) and write
  ``camera_calibration_<calibration_id>.json``.
- ``capture FOLDER``: take the pictures with the two cameras (stream mode, YUY2, 10 frames each
  second), with the guidance in the console, then calculate.

Exit status: 0 for a result "ok" or "warning", 3 for a refused result, 1 for an error of the
input (a file, a folder, a camera), 2 for a bad argument (argparse and the checks of the
arguments), 130 after Ctrl+C (as the other commands of the repo). The calibration is
"provisional" unless ``--optics final`` with ``--filters-installed`` and ``--focus-locked``.
With ``--store``, ``solve`` and ``capture`` also keep a result that is not refused in the
calibration store of the app (``flopshot.calibration.store``) and make it the active camera
calibration (``--no-activate``: not active).

This module imports no OpenCV code at its start: ``main`` calls ``prepare_environment`` first.
"""

from __future__ import annotations

import argparse
import math
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

CAMS = ("a", "b")
OPTICS_RULE = (
    "--optics final needs --filters-installed and --focus-locked: a calibration is final only "
    "with the infrared filters installed and the focus locked"
)

EXIT_OK = 0
#: An error of the input: a file, a folder or a camera.
EXIT_ERROR = 1
#: A bad argument (the value of argparse).
EXIT_USAGE = 2
#: The calculation refused the calibration.
EXIT_REFUSED = 3
#: Ctrl+C (as ``flopshot-analyse`` and ``flopshot-camera-probe``).
EXIT_INTERRUPTED = 130

#: The time without a frame from a camera after which the capture stops (``--no-frame-seconds``).
NO_FRAME_SECONDS = 10.0


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number") from None
    if value <= 0:
        raise argparse.ArgumentTypeError(f"{text} is not more than 0")
    return value


def _positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError(f"{text} is not more than 0")
    return value


def _not_negative_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not (math.isfinite(value) and value >= 0):
        raise argparse.ArgumentTypeError(f"{text} is less than 0")
    return value


def _board_options(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("board (default: the board of the tool, or the board of the folder)")
    g.add_argument("--board", type=Path, help="board.json of the board command")
    g.add_argument("--cols", type=int, help="squares across")
    g.add_argument("--rows", type=int, help="squares down")
    g.add_argument("--square-mm", type=float, help="side of a square (mm), as measured")
    g.add_argument("--marker-mm", type=float, help="side of a marker (mm), as measured")
    g.add_argument("--dictionary", help="ArUco dictionary, for example DICT_4X4_50")
    g.add_argument(
        "--legacy",
        choices=("yes", "no"),
        help="legacy pattern of OpenCV (boards of OpenCV before 4.6 with an even number of rows)",
    )
    g.add_argument("--margin-mm", type=float, help="white border around the squares (mm)")


def _optics_options(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("optics")
    g.add_argument(
        "--optics",
        choices=("provisional", "final"),
        default="provisional",
        help="the state of the optics (default provisional). " + OPTICS_RULE,
    )
    g.add_argument("--filters-installed", action="store_true", help="the IR filters are in")
    g.add_argument("--focus-locked", action="store_true", help="the focus of the lenses is locked")
    g.add_argument("--optics-note", default="", help="a note on the optics (lens, filter)")


def _solve_options(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("calculation")
    g.add_argument(
        "--distortion-model",
        choices=("radial3", "radial2"),
        default="radial3",
        help="radial3: k1, k2, p1, p2, k3 (default); radial2: k3 = 0",
    )
    g.add_argument(
        "--baseline-mm",
        type=float,
        default=250.0,
        help="the mechanical distance between the cameras (mm) for the scale check (default "
        "250; 0: no check)",
    )
    g.add_argument(
        "--camera-height-mm",
        type=_positive_float,
        help="the height of the cameras above the mat (mm): the coverage rule then asks only for "
        "the parts of the image that a board on the mat can reach (40 to 500; default: all parts)",
    )
    g.add_argument(
        "--exclude",
        action="append",
        default=[],
        help="a picture name to leave out (repeat); an unknown name is an error",
    )
    g.add_argument(
        "--no-uncertainty",
        action="store_true",
        help="do not calculate the uncertainty (faster; gives a warning)",
    )
    g.add_argument(
        "--out",
        type=Path,
        help="the calibration file, or a folder (default: the folder of the pictures; the file "
        "name is camera_calibration_<calibration_id>.json)",
    )
    g.add_argument(
        "--store",
        action="store_true",
        help="also keep the result in the calibration store of the app and make it the active "
        "camera calibration (not a refused result)",
    )
    g.add_argument(
        "--store-root",
        type=Path,
        help="the folder of the calibration store (default: the store of the app)",
    )
    g.add_argument(
        "--no-activate",
        action="store_true",
        help="with --store: keep the result in the store, but do not make it active",
    )


def _rotation_options(p: argparse.ArgumentParser, default_text: str) -> None:
    for c in CAMS:
        p.add_argument(
            f"--rotation-{c}",
            type=int,
            choices=(0, 180),
            default=None,
            help=f"rotation of the frames of camera {c.upper()} (0 or 180; {default_text})",
        )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="flopshot-calibrate",
        description="Camera calibration of FlopShot with a ChArUco board (software/docs/"
        "calibration.md). Exit status: 0 ok or warning, 3 refused, 1 error of the input, "
        "2 bad argument, 130 Ctrl+C.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    b = sub.add_parser("board", help="write the calibration board (PNG, SVG, JSON)")
    b.add_argument("--out", type=Path, default=Path("."), help="folder (default: here)")
    b.add_argument(
        "--px-per-mm",
        type=_positive_float,
        default=10.0,
        help="PNG resolution in pixels for each mm (default 10, 1 to 20)",
    )
    b.add_argument(
        "--grip-mm",
        type=_not_negative_float,
        default=0.0,
        help="a white area of this width (mm) at the left and at the right of the board, to "
        "hold it (default 0)",
    )
    b.add_argument(
        "--bed-mm",
        type=_positive_float,
        nargs=2,
        metavar=("WIDTH", "DEPTH"),
        default=None,
        help="the print bed (mm) for the size check (default 220 220)",
    )
    b.add_argument("--no-label", action="store_true", help="no label with the board numbers")
    _board_options(b)

    s = sub.add_parser("solve", help="calculate the calibration from a folder of pictures")
    s.add_argument("folder", type=Path)
    _board_options(s)
    _rotation_options(s, "default: capture.json of the folder, else 0")
    _optics_options(s)
    _solve_options(s)

    c = sub.add_parser("capture", help="take the pictures with the cameras, then calculate")
    c.add_argument("folder", type=Path, help="a new or empty folder for the pictures")
    c.add_argument("--camera-a", help="camera A: USB serial number or device path")
    c.add_argument("--camera-b", help="camera B: USB serial number or device path")
    c.add_argument(
        "--camera-stream-focus",
        choices=("auto", "manual"),
        help="the flag of the UVC control Focus for the stream mode (unknown camera models only)",
    )
    _rotation_options(c, "default: the stored rotation of the capture app, else 0")
    c.add_argument(
        "--max-pictures",
        type=_positive_int,
        default=40,
        help="stop after N pictures (default 40)",
    )
    c.add_argument("--seconds", type=_positive_float, help="stop after S seconds")
    c.add_argument(
        "--no-frame-seconds",
        type=_positive_float,
        default=NO_FRAME_SECONDS,
        help=f"stop with an error when a camera gives no frame for S seconds (default "
        f"{NO_FRAME_SECONDS:g})",
    )
    c.add_argument(
        "--continue-after-enough",
        action="store_true",
        help="do not stop when the guidance says that the pictures are enough",
    )
    c.add_argument("--no-solve", action="store_true", help="take the pictures only")
    _board_options(c)
    _optics_options(c)
    _solve_options(c)
    return p


# ---------------------------------------------------------------------------- helpers


def board_from_args(args: argparse.Namespace, base: Any = None) -> Any:
    """The board: ``--board`` file, else ``base`` (the board of the folder), else the default;
    then each given option replaces its value."""
    from dataclasses import replace

    from flopshot.calibration.board import DEFAULT_BOARD, read_board

    spec = read_board(args.board) if args.board else (base or DEFAULT_BOARD)
    changes: dict[str, Any] = {}
    for name, key, scale in (
        ("cols", "cols", None),
        ("rows", "rows", None),
        ("square_mm", "square_m", 1e-3),
        ("marker_mm", "marker_m", 1e-3),
        ("margin_mm", "margin_m", 1e-3),
        ("dictionary", "dictionary", None),
    ):
        value = getattr(args, name, None)
        if value is not None:
            changes[key] = value * scale if scale else value
    if getattr(args, "legacy", None) is not None:
        changes["legacy"] = args.legacy == "yes"
    return replace(spec, **changes) if changes else spec


def optics_from_args(args: argparse.Namespace, parser: argparse.ArgumentParser) -> Any:
    from flopshot.calibration.result import Optics

    if args.optics == "final" and not (args.filters_installed and args.focus_locked):
        parser.error(OPTICS_RULE)
    note = args.optics_note
    if args.optics == "provisional" and not note:
        parts = []
        parts.append("filters installed" if args.filters_installed else "no IR filters")
        parts.append("focus locked" if args.focus_locked else "focus not locked")
        note = ", ".join(parts)
    return Optics(args.optics, note)


def settings_from_args(args: argparse.Namespace) -> Any:
    from flopshot.calibration.solve import CalibrationSettings

    baseline = args.baseline_mm / 1000.0 if args.baseline_mm and args.baseline_mm > 0 else None
    return CalibrationSettings(
        distortion_model=args.distortion_model,
        mechanical_baseline_m=baseline,
        camera_height_m=args.camera_height_mm / 1000.0 if args.camera_height_mm else None,
    )


def _num(value: float, fmt: str) -> str:
    return "-" if value is None or not math.isfinite(value) else format(value, fmt)


#: The fields of the result file that ``report_text`` shows in its own lines. Any other field
#: with numbers (for example a quality number that a later version adds) is shown by
#: ``_extra_lines``, without a change of this module.
_TOP_SHOWN = {
    "format",
    "format_version",
    "tool",
    "created_utc",
    "status",
    "reasons",
    "optics",
    "rotation",
    "board",
    "distortion_model",
    "cameras",
    "stereo",
    "budget_sigma",
    "pictures",
    "settings",
    "capture",
    "devices",
}
_LENS_SHOWN = {
    "fx_px",
    "fy_px",
    "cx_px",
    "cy_px",
    "dist",
    "width_px",
    "height_px",
    "rms_px",
    "max_px",
    "rms_inner_px",
    "rms_outer_px",
    "sigma",
    "views",
    "coverage",
    "coverage_fraction",
}
_STEREO_SHOWN = {
    "R_unit_cam_b",
    "t_unit_cam_b",
    "baseline_m",
    "toe_deg",
    "pitch_deg",
    "roll_deg",
    "rms_px",
    "epipolar_rms_px",
    "epipolar_max_px",
    "pairs",
    "sigma",
}
_BUDGET_SHOWN = {"speed_pct", "vla_deg", "hla_deg"}


def _value_text(value: Any) -> str | None:
    """A short text of a number, a text, a list of a few numbers or an object of such values;
    None for other values."""
    if isinstance(value, bool) or value is None:
        return None if value is None else str(value).lower()
    if isinstance(value, int | float):
        return _num(float(value), ".4g")
    if isinstance(value, str):
        return value if len(value) <= 80 else None
    if isinstance(value, list | tuple):
        if 0 < len(value) <= 6 and all(isinstance(v, int | float) for v in value):
            return "[" + ", ".join(_num(float(v), ".4g") for v in value) + "]"
        return None
    if isinstance(value, Mapping):
        parts = []
        for k, v in value.items():
            text = _value_text(v)
            if text is not None and not isinstance(v, Mapping):
                parts.append(f"{k} {text}")
        return ", ".join(parts) if parts else None
    return None


def _extra_lines(prefix: str, doc: Mapping[str, Any], shown: set[str]) -> list[str]:
    lines = []
    for key in sorted(doc):
        if key in shown:
            continue
        text = _value_text(doc[key])
        if text is not None:
            lines.append(f"{prefix}{key.replace('_', ' ')}: {text}")
    return lines


def report_text(result: Any) -> str:
    """The result in plain text for the console. Each reason with its code; each quality
    number of the result file, also the numbers that this module does not know by name."""
    from flopshot.calibration.devices import device_text

    doc = result.json()
    lines = [f"calibration {doc['calibration_id']}: {result.status.upper()}"]
    lines.append(
        f"board {result.board.cols} x {result.board.rows} squares of "
        f"{result.board.square_m * 1000:g} mm, {result.board.dictionary}; distortion model "
        f"{result.distortion_model}; optics {result.optics.state}"
        + (f" ({result.optics.note})" if result.optics.note else "")
    )
    lines.append(
        "rotation " + ", ".join(f"{c.upper()} {v}" for c, v in sorted(result.rotation.items()))
    )
    devices = result.devices or {}
    lines += [f"camera {c.upper()}: {device_text(devices.get(c))}" for c in CAMS]
    for cam, lens in sorted(result.cameras.items()):
        s = lens.sigma
        lines.append(
            f"camera {cam.upper()}: fx {lens.fx_px:.2f} (+-{_num(s.get('fx_px'), '.2f')}) "
            f"fy {lens.fy_px:.2f} cx {lens.cx_px:.2f} (+-{_num(s.get('cx_px'), '.2f')}) "
            f"cy {lens.cy_px:.2f} (+-{_num(s.get('cy_px'), '.2f')}) px"
        )
        lines.append("          dist " + " ".join(f"{v:+.5f}" for v in lens.dist))
        lines.append(
            f"          error RMS {lens.rms_px:.3f} px, max {lens.max_px:.3f} px (centre "
            f"{_num(lens.rms_inner_px, '.3f')}, edge {_num(lens.rms_outer_px, '.3f')}); "
            f"{lens.views} pictures, coverage {lens.coverage_fraction * 100:.0f} %"
        )
        lens_doc = doc.get("cameras", {}).get(cam, {})
        lines += _extra_lines("          ", lens_doc, _LENS_SHOWN)
    st = result.stereo
    if st is not None:
        a = st.angles_deg
        sig = st.sigma or {}
        lines.append(
            f"camera B: baseline {st.baseline_m * 1000:.2f} mm "
            f"(+-{_num(sig.get('baseline_mm'), '.3f')}), toe {a['toe_deg']:.3f}, pitch "
            f"{a['pitch_deg']:.3f}, roll {a['roll_deg']:.3f} degrees "
            f"(+-{_num(sig.get('rotation_deg'), '.3f')}); {st.pairs} pairs"
        )
        lines.append(
            f"          stereo RMS {st.rms_px:.3f} px, epipolar RMS {st.epipolar_rms_px:.3f} px, "
            f"max {st.epipolar_max_px:.3f} px"
        )
        lines += _extra_lines("          ", doc.get("stereo") or {}, _STEREO_SHOWN)
    if result.budget_sigma:
        b = result.budget_sigma
        lines.append(
            "effect on the shots (2 standard deviations): speed "
            f"{_num(2 * b.get('speed_pct', math.nan), '.3f')} %, VLA "
            f"{_num(2 * b.get('vla_deg', math.nan), '.3f')} deg, HLA "
            f"{_num(2 * b.get('hla_deg', math.nan), '.3f')} deg"
        )
        lines += _extra_lines("          (one standard deviation) ", b, _BUDGET_SHOWN)
    lines += _extra_lines("", doc, _TOP_SHOWN | {"calibration_id"})
    for key in ("board_shape", "wrong_corners"):
        text = _value_text((doc.get("capture") or {}).get(key))
        if text is not None:
            lines.append(f"{key.replace('_', ' ')}: {text}")
    for r in result.reasons:
        where = f", picture {r.picture}" if r.picture else ""
        where += f", camera {r.camera.upper()}" if r.camera else ""
        lines.append(
            f"{'REFUSED' if r.level == 'refuse' else 'warning'}: {r.text} [{r.code}{where}]"
        )
    return "\n".join(lines)


def _error(text: str) -> None:
    print(f"ERROR {text}", file=sys.stderr, flush=True)


def no_frames_text(cameras: list[str], seconds: float | None) -> str:
    """The probable causes when a camera gives no frames (review finding U7 of #201)."""
    names = " and ".join(f"camera {c.upper()}" for c in cameras) or "the cameras"
    when = f"for {seconds:g} s" if seconds is not None else "during the capture"
    return "\n".join(
        [
            f"{names} gave no frames {when}. Probable causes:",
            "- another program uses the camera: close the capture app (flopshot-record, the "
            "app) and any other camera program;",
            "- the two cameras are on one USB host controller: 1280 x 800 uncompressed (YUY2) "
            "on the two cameras needs two USB host controllers; connect the cameras to ports "
            "of two different controllers;",
            "- the camera is not connected, or --camera-a / --camera-b is wrong.",
            "Run flopshot-camera-probe to examine the cameras.",
        ]
    )


# ---------------------------------------------------------------------------- commands


def cmd_board(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    from flopshot.calibration.board import (
        DEFAULT_BED_MM,
        board_problems,
        board_text_line,
        write_board,
    )

    spec = board_from_args(args)
    bed = tuple(args.bed_mm) if args.bed_mm else DEFAULT_BED_MM
    errors, warnings = board_problems(
        spec,
        grip_m=args.grip_mm / 1000.0,
        label=not args.no_label,
        bed_mm=bed,  # type: ignore[arg-type]
        px_per_mm=args.px_per_mm,
    )
    if errors:
        parser.error("the tool cannot use this board: " + "; ".join(errors))
    if args.out.exists() and not args.out.is_dir():
        parser.error(f"{args.out} is a file: give a folder")
    paths = write_board(
        spec, args.out, px_per_mm=args.px_per_mm, grip_mm=args.grip_mm, label=not args.no_label
    )
    print(board_text_line(spec))
    for w in warnings:
        print(f"warning: {w}")
    for kind, path in paths.items():
        print(f"{kind}: {path}")
    print(
        "Only the SVG has an exact scale (1 unit = 1 mm). Print the SVG (or the PDF of it) at "
        "100 % scale, or use it as the shape of the black parts for the 3D printer. The PNG has "
        f"its resolution ({args.px_per_mm:g} pixels for each mm) in the file, but some programs "
        "ignore it. Then measure a row of squares with calipers and give the measured square "
        "size (--square-mm, --marker-mm) to the solve command."
    )
    return EXIT_OK


def _solve_and_write(
    images: list[Any],
    spec: Any,
    *,
    rotation: Mapping[str, int],
    optics: Any,
    args: argparse.Namespace,
    out: Path,
    capture: Mapping[str, Any],
    devices: Mapping[str, Any],
) -> int:
    from flopshot.calibration.result import write_calibration
    from flopshot.calibration.solve import calibrate_images

    if not images:
        _error("no pictures (file names <name>_a.png and <name>_b.png)")
        return EXIT_ERROR
    names = {name for name, _ in images}
    unknown = sorted(set(args.exclude) - names)
    if unknown:
        _error(
            "--exclude: no picture with the name "
            + ", ".join(unknown)
            + f" (the names are like {sorted(names)[0]})"
        )
        return EXIT_USAGE
    result = calibrate_images(
        images,
        spec,
        rotation=rotation,
        optics=optics,
        settings=settings_from_args(args),
        exclude=args.exclude,
        capture=capture,
        devices=devices,
        jackknife=not args.no_uncertainty,
    )
    path = write_calibration(result, out, name_by_identifier=True)
    print(report_text(result.with_identifier()))
    print(f"file: {path}")
    if result.refused:
        print("The calibration is REFUSED: the analysis does not use it.")
        if args.store:
            print("The calibration store is not changed.")
        return EXIT_REFUSED
    if args.store:
        from flopshot.calibration.store import save_camera_calibration

        stored = save_camera_calibration(result, args.store_root, active=not args.no_activate)
        print(
            f"store: {stored}"
            + ("" if args.no_activate else " (the active camera calibration of the app)")
        )
    return EXIT_OK


def _read_pictures(folder: Path) -> list[Any]:
    from flopshot.calibration.capture import read_folder

    notes: list[str] = []
    images = read_folder(folder, notes=notes)
    for note in notes:
        print(f"note: {note}", flush=True)
    return images


def cmd_solve(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    from flopshot.calibration.board import BoardSpec
    from flopshot.calibration.capture import capture_devices, read_capture_info

    folder: Path = args.folder
    if not folder.is_dir():
        parser.error(f"{folder} is not a folder")
    info = read_capture_info(folder)  # ValueError: exit 1 with the text (main)
    base = BoardSpec.from_json(info["board"]) if "board" in info else None
    spec = board_from_args(args, base)
    stored_rotation = info.get("rotation", {})
    rotation = {
        c: int(
            getattr(args, f"rotation_{c}")
            if getattr(args, f"rotation_{c}") is not None
            else stored_rotation.get(c, 0)
        )
        for c in CAMS
    }
    optics = optics_from_args(args, parser)
    images = _read_pictures(folder)
    capture = {
        k: info[k] for k in ("camera_mode", "camera_settings", "note", "created_utc") if k in info
    }
    capture["folder_pictures"] = len(images)
    return _solve_and_write(
        images,
        spec,
        rotation=rotation,
        optics=optics,
        args=args,
        out=args.out or folder,
        capture=capture,
        devices=capture_devices(info),
    )


def real_layers(args: argparse.Namespace, rotations: Mapping[str, int]) -> dict[str, Any]:
    """The OpenCV camera layers of the two cameras: stream mode, YUY2, 1280 x 800, 10 frames
    each second (``flopshot.calibration.capture`` module text). Not the camera backend of the
    app (cameras/backend.py): its reader gives JPEG frames, and this command needs frames without
    the losses of JPEG. Never used by the tests."""
    from flopshot.cameras.assignment import CameraSelection, make_locators
    from flopshot.cameras.opencv_layer import OpenCvCameraLayer, OpenCvConfig

    locators = make_locators(CameraSelection(args.camera_a, args.camera_b))
    return {
        c: OpenCvCameraLayer(
            locators[c],
            OpenCvConfig(
                fourcc="YUY2",
                width=1280,
                height=800,
                fps=10.0,
                stream_focus=args.camera_stream_focus,
                rotation=int(rotations[c]),
            ),
        )
        for c in CAMS
    }


def capture_rotations(args: argparse.Namespace) -> dict[str, int]:
    """The rotation options, else the stored rotation of the capture app (as the runner)."""
    from flopshot.runner.cli import rotations_of

    return rotations_of(args)


def cmd_capture(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
    layers: Mapping[str, Any] | None,
    stop: threading.Event | None,
) -> int:
    from flopshot.calibration.capture import (
        CaptureSession,
        PictureFolder,
        capture_devices,
        capture_info,
        read_capture_info,
        run_capture,
    )
    from flopshot.cameras.identity import camera_identity
    from flopshot.cameras.service import CameraService, ServiceConfig

    folder: Path = args.folder
    if folder.exists() and not folder.is_dir():
        parser.error(f"{folder} is a file: give a new folder")
    if folder.exists() and any(folder.iterdir()):
        parser.error(f"{folder} is not empty: give a new folder")
    spec = board_from_args(args)
    optics = optics_from_args(args, parser)
    rotations = capture_rotations(args)
    if layers is None:
        layers = real_layers(args, rotations)
    for c in CAMS:
        print(f"camera {c.upper()}: rotation {rotations[c]} degrees", flush=True)
    events: list[Any] = []
    lock = threading.Lock()

    def sink(item: Any) -> None:
        kind = getattr(item, "kind", None)
        if kind is not None:
            with lock:
                events.append(item)

    services = {
        c: CameraService(c, layers[c], sink, ServiceConfig(mode="stream"))  # type: ignore[arg-type]
        for c in CAMS
    }
    for svc in services.values():
        svc.start()
    silent: list[str] = []
    try:
        session = CaptureSession(spec, None, settings=settings_from_args(args))
        last = {"line": ""}

        def on_step(step: Any) -> None:
            with lock:
                pending = list(events)
                events.clear()
            for e in pending:
                print(f"camera {e.camera.upper()}: {e.kind} {e.text}", flush=True)
            if step.taken is not None:
                cams = "+".join(c.upper() for c in sorted(step.taken.detections))
                print(f"picture {step.taken.name} ({cams})", flush=True)
                print(step.guidance.text(), flush=True)
            elif step.check is not None and not step.check.useful:
                print("; ".join(step.check.messages), flush=True)
            line = "  ".join(f"{c.upper()}: {t}" for c, t in sorted(step.state.items()))
            if line != last["line"]:
                last["line"] = line
                print(line, flush=True)

        # The folder needs the camera settings and the identities: open it after the first frames.
        folder_holder: dict[str, PictureFolder] = {}

        def latest_of(c: str) -> Any:
            def get() -> Any:
                frame = services[c].latest()
                if (
                    frame is not None
                    and "f" not in folder_holder
                    and all(s.latest() is not None for s in services.values())
                ):
                    folder_holder["f"] = PictureFolder(
                        folder,
                        capture_info(
                            spec,
                            rotations,
                            optics,
                            {k: s.settings() for k, s in services.items()},
                            devices={k: camera_identity(s.identity()) for k, s in services.items()},
                        ),
                    )
                    session.folder = folder_holder["f"]
                return frame

            return get

        print(
            "Hold the board still for each picture; move it between the pictures. Ctrl+C to stop.",
            flush=True,
        )
        try:
            end = run_capture(
                {c: latest_of(c) for c in CAMS},
                session,
                max_pictures=args.max_pictures,
                timeout_s=args.seconds,
                stop_when_enough=not args.continue_after_enough,
                on_step=on_step,
                should_stop=(stop.is_set if stop is not None else None),
                no_frame_s=args.no_frame_seconds,
                silent=silent,
            )
        except KeyboardInterrupt:
            end = "stopped"
    finally:
        for svc in services.values():
            svc.stop()
    print(f"capture ended ({end}): {len(session.pictures)} pictures in {folder}", flush=True)
    if end == "no_frames":
        _error(no_frames_text(silent, args.no_frame_seconds))
        return EXIT_ERROR
    if "f" not in folder_holder:
        no_frame = [c for c in CAMS if services[c].latest() is None]
        _error(no_frames_text(no_frame, None))
        return EXIT_ERROR
    if args.no_solve:
        return EXIT_OK
    info = read_capture_info(folder)
    capture = {k: info[k] for k in ("camera_mode", "camera_settings", "created_utc") if k in info}
    return _solve_and_write(
        _read_pictures(folder),
        spec,
        rotation=rotations,
        optics=optics,
        args=args,
        out=args.out or folder,
        capture=capture,
        devices=capture_devices(info),
    )


def main(
    argv: list[str] | None = None,
    *,
    layers: Mapping[str, Any] | None = None,
    stop: threading.Event | None = None,
) -> int:
    """The entry point. ``layers``: camera layers for the tests (fakes), else the real cameras
    (capture only). ``stop``: an event that ends the capture (tests)."""
    from flopshot.cameras import prepare_environment

    prepare_environment()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "board":
            return cmd_board(args, parser)
        if args.command == "solve":
            return cmd_solve(args, parser)
        return cmd_capture(args, parser, layers, stop)
    except KeyboardInterrupt:
        # The result file is written only after the calculation (atomic): no partial file.
        print(
            "flopshot-calibrate: stopped (Ctrl+C). No calibration file is written.",
            file=sys.stderr,
            flush=True,
        )
        return EXIT_INTERRUPTED
    except (ValueError, OSError) as exc:
        _error(str(exc))
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
