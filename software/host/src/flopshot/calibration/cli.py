"""CLI entry point ``flopshot-calibrate`` (V3-T1)."""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np

from flopshot.calibration.camera import (
    ChessboardTarget,
    CircleGridTarget,
    TargetSpec,
    calibrate_stereo_cameras,
)
from flopshot.calibration.store import allocate_calibration_id, save_camera_calibration


def _load_pairs_from_dir(directory: Path) -> list[tuple[np.ndarray, np.ndarray]]:
    """Load stereo image pairs matching ``cam_a_<k>.*`` or ``a_<k>.*``."""
    exts = {".png", ".jpg", ".jpeg"}
    files = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in exts)
    by_key: dict[str, dict[str, Path]] = {}
    pat = re.compile(r"^(?:cam_)?([ab])_(.+)$", re.IGNORECASE)
    for f in files:
        m = pat.match(f.stem)
        if not m:
            continue
        cam = m.group(1).lower()
        key = m.group(2)
        by_key.setdefault(key, {})[cam] = f

    pairs: list[tuple[np.ndarray, np.ndarray]] = []
    for key in sorted(by_key):
        entry = by_key[key]
        if "a" in entry and "b" in entry:
            im_a = cv2.imread(str(entry["a"]), cv2.IMREAD_GRAYSCALE)
            im_b = cv2.imread(str(entry["b"]), cv2.IMREAD_GRAYSCALE)
            if isinstance(im_a, np.ndarray) and isinstance(im_b, np.ndarray):
                pairs.append((im_a, im_b))
    return pairs


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="flopshot-calibrate",
        description="Calibrate FlopShot stereo cameras from chessboard or circle-grid pairs.",
    )
    p.add_argument(
        "--input", "-i", type=Path, required=True, help="Directory with cam_a_* / cam_b_* pairs."
    )
    p.add_argument("--target", choices=("chessboard", "circle_grid"), default="chessboard")
    p.add_argument("--cols", type=int, default=8, help="Grid columns (inner corners / dots).")
    p.add_argument("--rows", type=int, default=5, help="Grid rows (inner corners / dots).")
    p.add_argument("--size-mm", type=float, default=25.0, help="Square side or dot spacing in mm.")
    p.add_argument("--asymmetric", action="store_true", help="Asymmetric circle grid.")
    p.add_argument("--id", dest="calibration_id", default=None, help="Explicit calibration ID.")
    p.add_argument("--out-dir", type=Path, default=None, help="Calibration output directory.")
    p.add_argument("--no-activate", action="store_true", help="Do not mark as active calibration.")
    p.add_argument("--force", action="store_true", help="Save even if quality check fails.")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    pairs = _load_pairs_from_dir(args.input)
    if len(pairs) < 3:
        print(
            f"error: found only {len(pairs)} matched stereo pairs in {args.input}; need >= 3",
            file=sys.stderr,
        )
        return 2

    target: TargetSpec
    if args.target == "chessboard":
        target = ChessboardTarget(cols=args.cols, rows=args.rows, square_m=args.size_mm / 1000.0)
    else:
        target = CircleGridTarget(
            cols=args.cols,
            rows=args.rows,
            spacing_m=args.size_mm / 1000.0,
            asymmetric=args.asymmetric,
        )

    cal_id = args.calibration_id or allocate_calibration_id(args.out_dir)
    result = calibrate_stereo_cameras(pairs, target, calibration_id=cal_id)
    if not result.quality_ok and not args.force:
        print(
            f"error: calibration quality rejected ({', '.join(result.quality_reasons)}); "
            f"rms=({result.calibration.rms_px['a']:.3f}, {result.calibration.rms_px['b']:.3f}) px, "
            f"stereo={result.stereo_rms_px:.3f} px",
            file=sys.stderr,
        )
        return 1
    out_path = save_camera_calibration(
        result.calibration,
        args.out_dir,
        active=not args.no_activate,
        created_utc=result.created_utc,
    )
    print(
        f"Saved {result.calibration.calibration_id} -> {out_path} "
        f"(pairs={result.pairs_used}/{result.pairs_total}, "
        f"rms_a={result.calibration.rms_px['a']:.3f} px, "
        f"rms_b={result.calibration.rms_px['b']:.3f} px, "
        f"stereo_rms={result.stereo_rms_px:.3f} px, "
        f"epi_rms={result.epipolar_rms_px:.3f} px, "
        f"baseline={result.baseline_m:.4f} m)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
