"""Capture of 20 picture pairs of the calibration board for the lens calibration.

Run:  python lens_capture_gui.py <output folder>
The window shows the two cameras and one instruction. Hold the board still: the tool saves the
pair by itself and the window becomes GREEN. Then move the board to the next position.
Keys: space = save now, b = go back one pair, q or Esc = quit.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

W, H = 1280, 800
SQUARE = 0.0239  # the measured square of the print
BOARD = cv2.aruco.CharucoBoard(
    (9, 7), SQUARE, SQUARE * 0.75, cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
)
DET = cv2.aruco.CharucoDetector(BOARD)
MIN_CORNERS = 16
POSES = [
    "Board in the CENTRE, flat to the cameras",
    "CENTRE, top edge leaned AWAY from the cameras (about 25 degrees)",
    "CENTRE, top edge leaned TOWARD the cameras",
    "CENTRE, LEFT edge turned away (about 25 degrees)",
    "CENTRE, RIGHT edge turned away",
    "Move the board to the LEFT side of the pictures, flat",
    "LEFT side, turned a little toward the centre",
    "Move the board to the RIGHT side of the pictures, flat",
    "RIGHT side, turned a little toward the centre",
    "Lift the board to the TOP of the pictures",
    "TOP LEFT corner of the pictures",
    "TOP RIGHT corner of the pictures",
    "Lower the board to the BOTTOM of the pictures",
    "BOTTOM LEFT corner of the pictures",
    "BOTTOM RIGHT corner of the pictures",
    "CENTRE, 10 cm NEARER to the cameras",
    "NEARER, and leaned (any direction)",
    "CENTRE, 10 to 15 cm FARTHER from the cameras",
    "FARTHER, and turned (any direction)",
    "CENTRE, board ROTATED like a clock hand by about 20 degrees",
]


class Reader(threading.Thread):
    def __init__(self, index: int) -> None:
        super().__init__(daemon=True)
        self.cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        self.cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, W)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, H)
        self.frame = None
        self.stop = False

    def run(self) -> None:
        while not self.stop:
            ok, f = self.cap.read()
            if not ok or f is None:
                time.sleep(0.02)
                continue
            g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) if f.ndim == 3 else f
            self.frame = cv2.rotate(g, cv2.ROTATE_180)
        self.cap.release()


def corners(gray):
    c, ids, _, _ = DET.detectBoard(gray)
    if ids is None or len(ids) < 4:
        return {}
    return {int(i): p for i, p in zip(ids.ravel(), c.reshape(-1, 2))}


def moved(a: dict, b: dict) -> float:
    common = set(a) & set(b)
    if len(common) < 4:
        return 1e9
    return float(np.mean([np.linalg.norm(a[k] - b[k]) for k in common]))


def text(img, s, org, scale=0.8, col=(255, 255, 255), thick=2):
    cv2.putText(img, s, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), thick + 3, cv2.LINE_AA)
    cv2.putText(img, s, org, cv2.FONT_HERSHEY_SIMPLEX, scale, col, thick, cv2.LINE_AA)


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    readers = [Reader(0), Reader(1)]
    for r in readers:
        r.start()
    win = "FlopShot lens calibration capture"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(win, 1280, 560)
    saved = 0
    last_saved: list[dict] | None = None
    prev: list[dict] | None = None
    still_since = None
    green_until = 0.0
    need_move = False
    try:
        while True:
            frames = [r.frame for r in readers]
            canvas = np.zeros((560, 1280, 3), np.uint8)
            now = time.time()
            if any(f is None for f in frames):
                text(canvas, "Waiting for the two cameras...", (40, 280))
                cv2.imshow(win, canvas)
                if cv2.waitKey(50) & 0xFF in (ord("q"), 27):
                    break
                continue
            det = [corners(f) for f in frames]
            for k, (f, d) in enumerate(zip(frames, det)):
                v = cv2.cvtColor(
                    cv2.resize(f, (640, 400), interpolation=cv2.INTER_AREA), cv2.COLOR_GRAY2BGR
                )
                for p in d.values():
                    cv2.circle(v, (int(p[0] / 2), int(p[1] / 2)), 3, (0, 255, 0), -1)
                ok = len(d) >= MIN_CORNERS
                text(
                    v,
                    f"{'A' if k == 0 else 'B'}: {len(d)} of 48 corners",
                    (10, 28),
                    0.7,
                    (0, 220, 0) if ok else (0, 0, 255),
                )
                canvas[:400, 640 * k : 640 * k + 640] = v
            done = saved >= len(POSES)
            both = all(len(d) >= MIN_CORNERS for d in det)
            status, col = "", (255, 255, 255)
            save_now = False
            if done:
                status, col = "ALL 20 PAIRS SAVED. Press q to close.", (0, 220, 0)
            elif not both:
                status, col = "The board must be in BOTH pictures", (0, 0, 255)
                still_since = None
            else:
                step = max(moved(det[k], prev[k]) for k in range(2)) if prev else 1e9
                if need_move:
                    if last_saved and min(moved(det[k], last_saved[k]) for k in range(2)) > 25:
                        need_move = False
                    status, col = "Saved. MOVE the board to the next position", (0, 200, 255)
                    still_since = None
                elif step < 1.5:
                    still_since = still_since or now
                    left = 0.8 - (now - still_since)
                    status = f"HOLD STILL... {max(left, 0):.1f} s"
                    save_now = left <= 0
                else:
                    still_since = None
                    status = "Hold the board still in this position"
            prev = det
            key = cv2.waitKey(20) & 0xFF
            if key in (ord("q"), 27) or cv2.getWindowProperty(win, cv2.WND_PROP_VISIBLE) < 1:
                break
            if key == ord("b") and saved > 0:
                saved -= 1
                need_move = False
            if key == ord(" ") and both and not done:
                save_now = True
            if save_now and not done:
                saved += 1
                for k, f in enumerate(frames):
                    cv2.imwrite(str(out / f"pair{saved:02d}_cam{k}.png"), f)
                print(f"saved pair {saved}: {len(det[0])} and {len(det[1])} corners", flush=True)
                last_saved, need_move, still_since = det, True, None
                green_until = now + 1.0
            if now < green_until:
                canvas[:] = (0, 170, 0)
                text(canvas, f"SAVED {saved} of {len(POSES)}", (380, 250), 2.0, (255, 255, 255), 4)
                text(canvas, "now move the board", (440, 330), 1.0)
            else:
                idx = min(saved, len(POSES) - 1)
                if not done:
                    text(
                        canvas,
                        f"Pair {saved + 1} of {len(POSES)}:",
                        (20, 440),
                        0.8,
                        (200, 200, 200),
                    )
                    text(canvas, POSES[idx], (20, 480), 0.9, (255, 255, 255))
                text(canvas, status, (20, 530), 1.0, col, 2)
            cv2.imshow(win, canvas)
    finally:
        for r in readers:
            r.stop = True
        for r in readers:
            r.join(timeout=2)
        cv2.destroyAllWindows()
        print(f"closed with {saved} pairs in {out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
