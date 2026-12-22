"""Rough lens and stereo calibration from the pairs of lens_capture_gui.py.

Run: python lens_calibrate.py <folder with pairNN_cam0.png / pairNN_cam1.png>
Writes calibration.json in the folder and prints the values.
"""

from __future__ import annotations

import glob
import json
import os
import sys

import cv2
import numpy as np

W, H = 1280, 800
SQUARE = 0.0239
BOARD = cv2.aruco.CharucoBoard(
    (9, 7), SQUARE, SQUARE * 0.75, cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
)
DET = cv2.aruco.CharucoDetector(BOARD)
OBJ = BOARD.getChessboardCorners()
FLAGS = cv2.CALIB_FIX_K3


def detect(path):
    g = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    c, ids, _, _ = DET.detectBoard(g)
    if ids is None:
        return {}
    return {int(i): p for i, p in zip(ids.ravel(), c.reshape(-1, 2))}


def mono(views):
    """views: list of dict id -> point. Two passes: the second without the corners > 3 x RMS."""
    first = None
    for _ in range(2):
        obj = [np.array([OBJ[i] for i in sorted(v)], np.float32) for v in views]
        img = [np.array([v[i] for i in sorted(v)], np.float32) for v in views]
        rms, K, D, rv, tv = cv2.calibrateCamera(obj, img, (W, H), None, None, flags=FLAGS)
        removed = 0
        new = []
        for v, o, r, t in zip(views, obj, rv, tv):
            proj = cv2.projectPoints(o, r, t, K, D)[0].reshape(-1, 2)
            keep = {}
            for i, p in zip(sorted(v), proj):
                if np.linalg.norm(p - v[i]) <= 3 * rms:
                    keep[i] = v[i]
                else:
                    removed += 1
            new.append(keep)
        if first is None:
            first = rms
        if removed == 0:
            break
        views = new
    obj = [np.array([OBJ[i] for i in sorted(v)], np.float32) for v in views]
    img = [np.array([v[i] for i in sorted(v)], np.float32) for v in views]
    rms, K, D, _, _ = cv2.calibrateCamera(obj, img, (W, H), None, None, flags=FLAGS)
    return K, D.ravel(), rms, first, views


def corner_shift(K, D):
    out = []
    for u, v in ((0, 0), (W - 1, 0), (0, H - 1), (W - 1, H - 1)):
        n = cv2.undistortPoints(np.array([[[u, v]]], np.float64), K, D).reshape(2)
        pin = np.array([K[0, 0] * n[0] + K[0, 2], K[1, 1] * n[1] + K[1, 2]])
        out.append(float(np.linalg.norm(pin - (u, v))))
    return out


def stereo(v0, v1, K0, D0, K1, D1, skip=None):
    obj, i0, i1 = [], [], []
    for n, (a, b) in enumerate(zip(v0, v1)):
        if n == skip:
            continue
        ids = sorted(set(a) & set(b))
        if len(ids) < 8:
            continue
        obj.append(np.array([OBJ[i] for i in ids], np.float32))
        i0.append(np.array([a[i] for i in ids], np.float32))
        i1.append(np.array([b[i] for i in ids], np.float32))
    rms, *_, R, T, _, _ = cv2.stereoCalibrate(
        obj, i0, i1, K0, D0, K1, D1, (W, H), flags=cv2.CALIB_FIX_INTRINSIC
    )
    return rms, R, T.ravel(), len(obj)


def main() -> int:
    folder = sys.argv[1]
    n = len(glob.glob(os.path.join(folder, "pair*_cam0.png")))
    v0 = [detect(os.path.join(folder, f"pair{i:02d}_cam0.png")) for i in range(1, n + 1)]
    v1 = [detect(os.path.join(folder, f"pair{i:02d}_cam1.png")) for i in range(1, n + 1)]
    print("pairs", n, "corners A", [len(v) for v in v0], "B", [len(v) for v in v1])
    res = {}
    cams = []
    for name, views in (("a", v0), ("b", v1)):
        K, D, rms, first, kept = mono([v for v in views if len(v) >= 8])
        cams.append((K, D))
        if len(kept) == len(views):
            views[:] = kept  # the stereo fit uses the corners without the outliers
        cs = corner_shift(K, D)
        print(
            f"camera {name.upper()}: fx {K[0, 0]:.2f} fy {K[1, 1]:.2f} cx {K[0, 2]:.2f} cy {K[1, 2]:.2f} "
            f"k1 {D[0]:.4f} k2 {D[1]:.4f} p1 {D[2]:.5f} p2 {D[3]:.5f} rms {rms:.3f} px (first pass {first:.3f}) "
            f"corner shift {[round(c) for c in cs]} px"
        )
        res[name] = {
            "fx": K[0, 0],
            "fy": K[1, 1],
            "cx": K[0, 2],
            "cy": K[1, 2],
            "dist": D.tolist(),
            "rms_px": rms,
        }
    (K0, D0), (K1, D1) = cams
    rms, R, T, used = stereo(v0, v1, K0, D0, K1, D1)
    Rb, tb = R.T, -R.T @ T  # p_a = Rb p_b + tb
    base = float(np.linalg.norm(T))
    loo = [np.linalg.norm(stereo(v0, v1, K0, D0, K1, D1, skip=k)[2]) for k in range(n)]
    conv = float(np.degrees(np.arccos(np.clip(Rb[2, 2], -1, 1))))
    # turn of each camera toward the other, relative to the perpendicular of the baseline
    bx = tb / np.linalg.norm(tb)
    turn_a = float(np.degrees(np.arcsin(bx[2])))
    turn_b = float(np.degrees(np.arcsin(-(Rb[:, 2] @ bx))))
    print(
        f"stereo: rms {rms:.3f} px, {used} pairs, baseline {base * 1000:.2f} mm (leave-one-out sd {np.std(loo) * 1000:.2f}), "
        f"t_b {np.round(tb * 1000, 2).tolist()} mm, convergence {conv:.2f} deg, turn A {turn_a:.2f} B {turn_b:.2f} deg"
    )
    res["stereo"] = {
        "rms_px": rms,
        "pairs": used,
        "R_a_b": Rb.tolist(),
        "t_a_b_m": tb.tolist(),
        "baseline_m": base,
        "square_m": SQUARE,
    }
    with open(os.path.join(folder, "calibration.json"), "w") as f:
        json.dump(res, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
