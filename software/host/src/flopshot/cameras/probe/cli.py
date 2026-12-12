"""Command line of the camera probe: flopshot-camera-probe."""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from flopshot.cameras import HW_TRANSFORMS_VARIABLE, prepare_environment


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="flopshot-camera-probe",
        description="Measure what the cameras can do with OpenCV on this computer (issue #26).",
    )
    parser.add_argument("--list", action="store_true", help="list the cameras and stop")
    parser.add_argument(
        "--camera",
        type=int,
        action="append",
        metavar="N",
        help="probe camera N of the list only (repeat for more cameras)",
    )
    parser.add_argument(
        "--seconds", type=float, default=3.0, help="measurement time for each mode (default 3)"
    )
    parser.add_argument("--out", type=Path, help="output folder (default: camera-probe_<time>)")
    parser.add_argument(
        "--backend",
        action="append",
        choices=["MSMF", "DSHOW", "ANY"],
        help=(
            "OpenCV backend to probe (repeat for more; default DSHOW on Windows, ANY on other "
            "systems; MSMF only if you give it)"
        ),
    )
    parser.add_argument(
        "--msmf-hw-transforms",
        action="store_true",
        help=f"keep the OpenCV default for {HW_TRANSFORMS_VARIABLE} (the probe sets 0)",
    )
    parser.add_argument(
        "--no-device-access",
        action="store_true",
        help="use OpenCV only for the controls (no DirectShow access to the device)",
    )
    args = parser.parse_args(argv)
    if args.seconds <= 0:
        parser.error("--seconds must be more than 0")
    return args


def discover(opener: Any, backends: list[str]) -> tuple[list[Any], dict[str, Any]]:
    """The cameras and the raw enumeration data."""
    from flopshot.cameras import devices as dev
    from flopshot.cameras.opencv_capture import BACKENDS
    from flopshot.cameras.windows import com, dshow, mf, pnp

    report: dict[str, Any] = {"errors": []}
    if not com.is_available():
        count = 0
        for index in range(5):
            cap = opener(index, BACKENDS[backends[0]])
            ok = cap.isOpened()
            cap.release()
            if not ok:
                break
            count += 1
        report["method"] = f"opened OpenCV indices with {backends[0]}: {count}"
        return dev.fallback_devices(count), report
    ds_list = mf_list = None
    pnp_list: list[dict[str, Any]] = []
    try:
        ds_list = dshow.list_devices()
    except Exception as exc:
        report["errors"].append(f"DirectShow: {type(exc).__name__}: {exc}")
    try:
        mf_list = mf.list_devices()
    except Exception as exc:
        report["errors"].append(f"Media Foundation: {type(exc).__name__}: {exc}")
    try:
        pnp_list = pnp.list_cameras()
    except Exception as exc:
        report["errors"].append(f"PnP (PowerShell): {type(exc).__name__}: {exc}")
    report["dshow"] = None if ds_list is None else [asdict(d) for d in ds_list]
    report["msmf"] = None if mf_list is None else [asdict(d) for d in mf_list]
    report["pnp"] = pnp_list
    if ds_list is None and mf_list is None:
        report["method"] = "fallback: no enumeration"
        return dev.fallback_devices(2), report
    report["method"] = "DirectShow and Media Foundation enumeration, joined by USB instance path"
    devices = dev.merge(
        [(d.index, d.name, d.device_path) for d in ds_list or []],
        [(d.index, d.name, d.symbolic_link) for d in mf_list or []],
        pnp_list,
    )
    return devices, report


def select(devices: list[Any], numbers: list[int] | None) -> list[Any]:
    """The cameras to probe: the numbers of --camera, else all USB cameras (else all)."""
    if numbers:
        chosen = [d for d in devices if d.number in numbers]
        missing = sorted(set(numbers) - {d.number for d in chosen})
        if missing:
            raise SystemExit(f"no camera with the number {missing}: use --list")
        return chosen
    usb = [d for d in devices if d.is_usb]
    return usb or devices


def print_devices(devices: list[Any]) -> None:
    if not devices:
        print("No camera found.")
    for d in devices:
        kind, value = d.identity
        print(f"{d.number}: {d.name!r}  MSMF index {d.msmf_index}  DSHOW index {d.dshow_index}")
        print(f"   {kind}: {value}")
        if d.usb_port or d.usb_controller:
            print(f"   USB port {d.usb_port}  controller {d.usb_controller}")
        for note in d.notes:
            print(f"   note: {note}")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.msmf_hw_transforms:
        # Before the first import of cv2 (below): OpenCV reads its own copy of the
        # environment when it loads. Without it, CAP_MSMF can take many seconds to open.
        prepare_environment()

    from flopshot.cameras.opencv_capture import default_backends, open_capture
    from flopshot.cameras.probe import runner
    from flopshot.cameras.windows import com, dshow, mf

    backends = args.backend or default_backends()
    devices, enumeration = discover(open_capture, backends)
    if args.list:
        print_devices(devices)
        for err in enumeration["errors"]:
            print(f"enumeration error: {err}")
        return 0
    chosen = select(devices, args.camera)
    if not chosen:
        print("No camera found. Connect the cameras and try again.")
        return 1
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.out or Path.cwd() / f"camera-probe_{stamp}"

    device_access = com.is_available() and not args.no_device_access

    def controls_for(device: Any) -> Any:
        return dshow.DirectShowControls(device.dshow_path) if device.dshow_path else None

    def native_modes_for(device: Any) -> Any:
        return mf.native_modes(device.msmf_link) if device.msmf_link else None

    config = runner.ProbeConfig(
        out_dir=out_dir,
        devices=chosen,
        enumeration=enumeration,
        backends=backends,
        seconds=args.seconds,
        arguments={
            "camera": args.camera,
            "seconds": args.seconds,
            "backends": backends,
            "device_access": device_access,
            HW_TRANSFORMS_VARIABLE: os.environ.get(HW_TRANSFORMS_VARIABLE),
        },
        controls_for=controls_for if device_access else (lambda _d: None),
        native_modes_for=native_modes_for if com.is_available() else (lambda _d: None),
        environment=runner.environment_info(),
    )
    print(f"FlopShot camera probe: {len(chosen)} camera(s), output folder {out_dir}")
    print_devices(chosen)
    try:
        results = runner.run_probe(config)
    except KeyboardInterrupt:
        print(f"\nStopped. The partial results and the final restore are in {out_dir}")
        return 130
    print(f"\nDone ({results['status']}, {results['duration_s']} s). Send this folder back:")
    print(f"  {out_dir}")
    return 0 if results["status"] == "complete" else 1


if __name__ == "__main__":
    sys.exit(main())
