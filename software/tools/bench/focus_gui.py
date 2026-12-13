"""Focus tool for the two cameras: live pictures, a focus score on the calibration board.

Run:   python focus_gui.py                (cameras 0 and 1)
       python focus_gui.py --selftest     (no cameras: checks the focus score)
Keys:  r = reset the best values, s = save the two frames, q or Esc = quit.

The score is the steepness of the black/white edges on the board, divided by the contrast.
Thus the brightness of the light changes it only a little. 100 = an edge of one pixel.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np

W, H = 1280, 800
NAMES = {0: "Camera A (SN0001)", 1: "Camera B"}
BOARD = cv2.aruco.CharucoBoard(
    (9, 7), 0.024, 0.018, cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
)
DETECTOR = cv2.aruco.ArucoDetector(BOARD.getDictionary(), cv2.aruco.DetectorParameters())


def focus_score(gray: np.ndarray) -> float | None:
    """0 to approximately 100. None: the area has too little contrast."""
    if gray.size < 400:
        return None
    lo, hi = np.percentile(gray, (5, 95))
    contrast = float(hi - lo)
    if contrast < 12:
        return None
    g = gray.astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy) / 8.0  # grey levels for each pixel
    return float(200.0 * np.percentile(mag, 98) / contrast)


def board_box(gray: np.ndarray) -> tuple[int, int, int, int] | None:
    """The box (x0, y0, x1, y1) around the markers of the board, or None."""
    small = cv2.resize(gray, (W // 2, H // 2), interpolation=cv2.INTER_AREA)
    corners, ids, _ = DETECTOR.detectMarkers(small)
    if ids is None or len(ids) < 3:
        corners, ids, _ = DETECTOR.detectMarkers(gray)
        scale = 1.0
    else:
        scale = 2.0
    if ids is None or len(ids) < 3:
        return None
    pts = np.concatenate([c.reshape(-1, 2) for c in corners]) * scale
    x0, y0 = pts.min(axis=0)
    x1, y1 = pts.max(axis=0)
    return (int(max(0, x0)), int(max(0, y0)), int(min(W, x1)), int(min(H, y1)))


class Reader(threading.Thread):
    """Keeps the newest frame of one camera."""

    def __init__(self, index: int) -> None:
        super().__init__(daemon=True)
        self.index = index
        self.cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, W)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, H)
        self.ok = self.cap.isOpened()
        self.frame: np.ndarray | None = None
        self.count = 0
        self.stop = False

    def run(self) -> None:
        while not self.stop:
            ok, f = self.cap.read()
            if not ok or f is None:
                time.sleep(0.02)
                continue
            g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) if f.ndim == 3 else f
            self.frame = cv2.rotate(g, cv2.ROTATE_180)  # the cameras are upside down
            self.count += 1
        self.cap.release()


class Channel:
    def __init__(self, index: int) -> None:
        self.index = index
        self.box: tuple[int, int, int, int] | None = None
        self.box_age = 99
        self.smooth: float | None = None
        self.best = 0.0
        self.hist: deque[float] = deque(maxlen=300)
        self.zones: list[float | None] = [None] * 9
        self.mean = 0.0
        self.sat = 0.0

    def update(self, gray: np.ndarray, n: int) -> None:
        if n % 6 == 0 or self.box is None:
            b = board_box(gray)
            if b is not None:
                self.box, self.box_age = b, 0
            else:
                self.box_age += 1
                if self.box_age > 5:
                    self.box = None
        x0, y0, x1, y1 = self.roi()
        roi = gray[y0:y1, x0:x1]
        self.mean = float(roi.mean())
        self.sat = float((roi >= 250).mean() * 100)
        s = focus_score(roi)
        if s is None:
            self.smooth = None
            return
        self.smooth = s if self.smooth is None else 0.7 * self.smooth + 0.3 * s
        self.best = max(self.best, self.smooth)
        self.hist.append(self.smooth)
        if n % 3 == 0:
            xs = np.linspace(x0, x1, 4).astype(int)
            ys = np.linspace(y0, y1, 4).astype(int)
            self.zones = [
                focus_score(gray[ys[j] : ys[j + 1], xs[i] : xs[i + 1]])
                for j in range(3)
                for i in range(3)
            ]

    def roi(self) -> tuple[int, int, int, int]:
        if (
            self.box is not None
            and self.box[2] - self.box[0] > 60
            and self.box[3] - self.box[1] > 60
        ):
            return self.box
        return (W // 2 - 200, H // 2 - 150, W // 2 + 200, H // 2 + 150)


def colour(frac: float) -> tuple[int, int, int]:
    if frac >= 0.97:
        return (0, 220, 0)
    if frac >= 0.85:
        return (0, 200, 255)
    return (0, 0, 255)


def text(img, s, org, scale=0.6, col=(255, 255, 255), thick=1):
    cv2.putText(img, s, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), thick + 3, cv2.LINE_AA)
    cv2.putText(img, s, org, cv2.FONT_HERSHEY_SIMPLEX, scale, col, thick, cv2.LINE_AA)


def panel(ch: Channel, gray: np.ndarray | None, fps: float) -> np.ndarray:
    """One column 640 wide: overview 400, 1:1 crop 300, values 170."""
    out = np.zeros((870, 640, 3), np.uint8)
    name = NAMES.get(ch.index, f"Camera {ch.index}")
    if gray is None:
        text(out, f"{name}: NO PICTURE", (20, 200), 0.9, (0, 0, 255), 2)
        return out
    x0, y0, x1, y1 = ch.roi()
    over = cv2.cvtColor(
        cv2.resize(gray, (640, 400), interpolation=cv2.INTER_AREA), cv2.COLOR_GRAY2BGR
    )
    found = ch.box is not None
    cv2.rectangle(
        over, (x0 // 2, y0 // 2), (x1 // 2, y1 // 2), (0, 220, 0) if found else (0, 160, 255), 2
    )
    zmax = max([z for z in ch.zones if z is not None], default=None)
    if zmax:
        xs, ys = np.linspace(x0, x1, 4) / 2, np.linspace(y0, y1, 4) / 2
        for k, z in enumerate(ch.zones):
            if z is None:
                continue
            i, j = k % 3, k // 3
            cx, cy = int((xs[i] + xs[i + 1]) / 2), int((ys[j] + ys[j + 1]) / 2)
            text(over, f"{z:.0f}", (cx - 12, cy + 5), 0.5, colour(z / zmax))
    text(over, name, (10, 24), 0.7, (255, 255, 255), 2)
    text(
        over,
        "board found" if found else "NO BOARD: centre area used",
        (10, 390),
        0.5,
        (0, 220, 0) if found else (0, 160, 255),
    )
    out[:400] = over
    # 1:1 crop at the centre of the area
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    cx, cy = min(max(cx, 320), W - 320), min(max(cy, 150), H - 150)
    out[400:700] = cv2.cvtColor(gray[cy - 150 : cy + 150, cx - 320 : cx + 320], cv2.COLOR_GRAY2BGR)
    text(out, "actual pixels (1:1)", (10, 420), 0.5)
    # values
    y = 700
    if ch.smooth is None:
        text(out, "TOO LITTLE CONTRAST", (20, y + 45), 0.9, (0, 0, 255), 2)
    else:
        frac = ch.smooth / ch.best if ch.best > 0 else 0.0
        col = colour(frac)
        text(out, f"FOCUS {ch.smooth:5.1f}", (15, y + 45), 1.3, col, 3)
        text(out, f"best {ch.best:5.1f}   {100 * frac:3.0f} %", (330, y + 30), 0.7)
        text(out, "AT THE BEST" if frac >= 0.97 else "turn the lens", (330, y + 58), 0.7, col, 2)
        cv2.rectangle(out, (15, y + 70), (625, y + 92), (80, 80, 80), 1)
        cv2.rectangle(out, (16, y + 71), (16 + int(608 * min(frac, 1.0)), y + 91), col, -1)
    if len(ch.hist) > 1:
        h = np.array(ch.hist)
        top = max(ch.best, 1e-6)
        pts = [(15 + int(610 * i / 299), y + 165 - int(60 * v / top)) for i, v in enumerate(h)]
        cv2.polylines(out, [np.array(pts, np.int32)], False, (255, 200, 0), 1, cv2.LINE_AA)
    warn = "  TOO BRIGHT" if ch.sat > 2 else ("  DARK" if ch.mean < 40 else "")
    text(
        out,
        f"brightness {ch.mean:3.0f}  saturated {ch.sat:4.1f} %  {fps:4.1f} fps{warn}",
        (15, y + 112),
        0.5,
        (0, 0, 255) if warn else (200, 200, 200),
    )
    return out


def selftest() -> int:
    """The score must fall when a chequered picture is blurred, and must not depend on the light."""
    tile = np.kron((np.indices((8, 8)).sum(axis=0) % 2), np.ones((40, 40))).astype(np.float32)
    base = cv2.warpAffine(
        tile * 160 + 40,
        cv2.getRotationMatrix2D((160, 160), 7, 1.0),
        (320, 320),
        borderMode=cv2.BORDER_REFLECT,
    )
    rng = np.random.default_rng(1)
    scores = []
    for sigma in (0.4, 0.8, 1.2, 2.0, 3.0, 5.0):
        img = cv2.GaussianBlur(base, (0, 0), sigma) + rng.normal(0, 2, base.shape)
        scores.append(focus_score(np.clip(img, 0, 255).astype(np.uint8)))
        print(f"blur sigma {sigma:3.1f} px: score {scores[-1]:5.1f}")
    dim = np.clip(cv2.GaussianBlur(base, (0, 0), 1.2) * 0.4 + rng.normal(0, 2, base.shape), 0, 255)
    d = focus_score(dim.astype(np.uint8))
    print(f"blur sigma 1.2 px at 40 % of the light: score {d:5.1f} (full light {scores[2]:5.1f})")
    flat = focus_score(np.full((100, 100), 90, np.uint8))
    ok = (
        all(a > b for a, b in zip(scores, scores[1:]))
        and abs(d - scores[2]) < 0.15 * scores[2]
        and flat is None
    )
    print("SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cameras", default="0,1")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--save-dir", default="focus_frames")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    readers = [Reader(int(i)) for i in args.cameras.split(",")]
    for r in readers:
        if not r.ok:
            print(f"camera {r.index}: cannot open")
        r.start()
    chans = [Channel(r.index) for r in readers]
    win = "FlopShot focus  (r = reset best, s = save, q = quit)"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win, 1280, 870)
    n, last, fps = 0, [0] * len(readers), [0.0] * len(readers)
    t_fps = time.time()
    try:
        while True:
            cols = []
            for k, (r, ch) in enumerate(zip(readers, chans)):
                g = r.frame
                if g is not None:
                    ch.update(g, n)
                cols.append(panel(ch, g, fps[k]))
            cv2.imshow(win, np.hstack(cols))
            n += 1
            if time.time() - t_fps >= 1.0:
                dt = time.time() - t_fps
                fps = [(r.count - c) / dt for r, c in zip(readers, last)]
                last, t_fps = [r.count for r in readers], time.time()
            key = cv2.waitKey(30) & 0xFF
            if key in (ord("q"), 27) or cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key == ord("r"):
                for ch in chans:
                    ch.best = 0.0
                    ch.hist.clear()
            if key == ord("s"):
                d = Path(args.save_dir)
                d.mkdir(parents=True, exist_ok=True)
                stamp = time.strftime("%H%M%S")
                for r, ch in zip(readers, chans):
                    if r.frame is not None:
                        cv2.imwrite(
                            str(d / f"focus_{stamp}_cam{r.index}_{ch.smooth or 0:.0f}.png"), r.frame
                        )
                print("saved", stamp, flush=True)
    finally:
        for r in readers:
            r.stop = True
        for r in readers:
            r.join(timeout=2)
        cv2.destroyAllWindows()
        for ch in chans:
            print(f"camera {ch.index}: last {ch.smooth}, best {ch.best:.1f}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
