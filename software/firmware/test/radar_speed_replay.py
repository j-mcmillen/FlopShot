"""Replays the club speed of main/radar_speed.c on missed-shot dumps of the board (issue #286).

THIS FILE IS A COPY, NOT THE C CODE. The functions v1_*(), speed_*() and impact_ms() are
main/radar_det_v1.c and main/radar_speed.c, written again with single-precision numbers, for a
computer with no C compiler. A change of the C code needs the same change here. The host test
test_speed_golden() in test_host.c has the values that the option --golden of this file prints:
it fails if the C code and this copy do not agree. The last bits can be different on the controller.

    python radar_speed_replay.py <dump.log> [...]     (numpy is necessary)

A dump file has the lines of the controller link; other text before the "@" is ignored. The table
has, for each file: the time of the first detection from the start of the dump, the speed, and the
predicted and the real time from the detection to the first microphone edge. Then it gives the
error with the fixed values of a and b, with a leave-one-out fit, and with no model.

Options: --phases N (N block phases, the default is 1), --no-floor (the speed with no noise
floor), --from-us, --to-us (another window), --golden.
"""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

import numpy as np

F = np.float32
N = 256
BLOCK = 240
FS = 48000
BLOCK_US = 5000
BIN_HZ = F(187.5)
# main/radar_det_v1.c, radar_dsp.h
FLOOR_MIN = F(F(1e-12) / F(N))
FLOOR_BLOCKS, FLOOR_SLOW, WARMUP = 200, 2000, 20
TWO_PI = F(6.28318530718)
# main/radar_speed.h
HZ_PER_MPS = F(161.0)
MIN_MPS, MAX_MPS, FROM_US, TO_US = F(4.0), F(60.0), 10000, 30000
MIN_RATIO, MIN_BLOCKS = F(3.0), 2
IMPACT_A_MS, IMPACT_B, IMPACT_MIN_MS, IMPACT_MAX_MS = F(7.0), F(676.0), F(30.0), F(180.0)


def total(x: np.ndarray) -> np.float32:
    """The sum in the sequence of a C loop, in single precision."""
    return np.cumsum(x, dtype=F)[-1]


def v1_spectrum(q: np.ndarray, i: np.ndarray) -> np.ndarray:
    """spectrum() and radar_v1_fft(): blocks x 240 samples -> blocks x 256 powers."""
    a = TWO_PI * np.arange(N // 2, dtype=F) / F(N)
    tw_re, tw_im = np.cos(a), -np.sin(a)
    window = F(0.5) - F(0.5) * np.cos(TWO_PI * (np.arange(BLOCK, dtype=F) + F(0.5)) / F(BLOCK))
    scale = F(1.0) / (F(N) * total(window * window))
    re, im = np.zeros((len(q), N), F), np.zeros((len(q), N), F)
    w = window * F(1.0 / 8388608.0)
    for x, out in ((q, re), (i, im)):
        mean = x.sum(axis=1, dtype=np.int64).astype(F) / F(BLOCK)
        out[:, :BLOCK] = (x.astype(F) - mean[:, None]) * w
    order = [int(f"{k:08b}"[::-1], 2) for k in range(N)]
    re, im = re[:, order], im[:, order]
    half = 1
    while half < N:
        for j in range(half):
            wr, wi = tw_re[j * (N // (2 * half))], tw_im[j * (N // (2 * half))]
            lo = np.arange(j, N, 2 * half)
            hi = lo + half
            xr = re[:, hi] * wr - im[:, hi] * wi
            xi = re[:, hi] * wi + im[:, hi] * wr
            re[:, hi], im[:, hi] = re[:, lo] - xr, im[:, lo] - xi
            re[:, lo] += xr
            im[:, lo] += xi
        half *= 2
    return (re * re + im * im) * scale


def v1_run(power, threshold=6.0, blocks=3, min_hz=1500.0, max_hz=10000.0, ratio=2.0, direction=-1):
    """v1_step() for each block: the detections, and the floor after each block."""
    lo, hi = int(np.ceil(min_hz / 187.5)), int(np.floor(max_hz / 187.5))
    pos = np.arange(lo, hi + 1)
    neg = N - pos
    near, far = (neg, pos) if direction < 0 else (pos, neg)
    floor, n_floor, run = np.zeros(N, F), 0, 0
    detections, floors = [], np.zeros_like(power)
    for b, p in enumerate(power):
        over = loud = False
        if n_floor >= WARMUP:
            pn, pf = total(p[near]), total(p[far])
            vn, vf = pn / total(floor[near]), pf / total(floor[far])
            loud = bool(vn > F(threshold) or vf > F(threshold))
            over = bool(vn > F(threshold) and pn > F(ratio) * pf)
        weight = F(1.0) / F(FLOOR_SLOW)
        if not loud:
            n_floor = min(n_floor + 1, FLOOR_BLOCKS)
            weight = F(1.0) / F(n_floor)
        floor = np.maximum(floor + (p - floor) * weight, FLOOR_MIN)
        floors[b] = floor
        run = run + 1 if over else 0
        if run >= blocks:
            run = 0
            detections.append(b)
    return detections, floors


def dump_samples(path: Path):
    """The samples Q and I, the time of sample 0 and the microphone edges of a dump."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if "@{" in line:
            rows.append(json.loads(line[line.index("@{") + 1:]))
    head = next(r for r in rows if r["t"] == "dump")
    chunks = sorted((r for r in rows if r["t"] == "dump_radar"), key=lambda r: r["seq"])
    if not chunks or len(chunks) != head["radar"]["chunks"] or head["radar"]["missing"]:
        raise SystemExit(f"{path.name}: the radar data is not complete")

    def samples(name):
        raw = np.frombuffer(b"".join(base64.b64decode(c[name]) for c in chunks), np.uint8)
        b = raw.reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        return np.where(v >= 1 << 23, v - (1 << 24), v)

    return samples("q"), samples("i"), chunks[0]["first_us"], head["mic_us"]


def speed_get(power, floor, from_us=FROM_US, to_us=TO_US, direction=-1, blanked=()):
    """radar_speed_start(), radar_speed_block() for each block, radar_speed_get()."""
    bin_mps = BIN_HZ / HZ_PER_MPS
    s_power = s_floor = s_moment = F(0.0)
    blocks = used = 0
    while (blocks + 1) * BLOCK_US <= to_us:
        if blocks >= len(power):
            return None                                 # the window is not complete
        start_us, p, f = blocks * BLOCK_US, power[blocks], floor[blocks]
        blocks += 1
        if (blocks - 1) in blanked or start_us < from_us:
            continue
        for k in range(1, N // 2):
            mps = F(k) * bin_mps
            if not MIN_MPS <= mps <= MAX_MPS:
                continue
            b = N - k if direction < 0 else k
            s_power += p[b]
            s_floor += f[b]
            s_moment += (p[b] - f[b]) * F(k)
        used += 1
    if used == 0 or used < MIN_BLOCKS:
        return None
    signal = s_power - s_floor
    if not s_power > MIN_RATIO * s_floor or not signal > 0:
        return None
    v = bin_mps * s_moment / signal
    # No value in the first or the last bin of the band: possibly a strong signal outside the band.
    band = [k for k in range(1, N // 2) if MIN_MPS <= F(k) * bin_mps <= MAX_MPS]
    low, high = (F(band[0]) + F(0.5)) * bin_mps, (F(band[-1]) - F(0.5)) * bin_mps
    return v if low < v < high else None


def impact_ms(mps):
    """radar_impact_time(), in ms."""
    if mps is None or not MIN_MPS <= mps <= MAX_MPS:
        return None
    ms = IMPACT_A_MS + IMPACT_B / mps
    return ms if IMPACT_MIN_MS <= ms <= IMPACT_MAX_MS else None


class Lcg:
    """The random numbers of the golden test: speed_random() in test_host.c."""

    def __init__(self, seed):
        self.x = seed

    def next(self):
        self.x = (self.x * 1664525 + 1013904223) & 0xFFFFFFFF
        return self.x >> 16


def golden():
    """The values of test_speed_golden(). The inputs are made in the same way there."""
    r = Lcg(286)
    for case in range(3):
        power, floor = np.zeros((6, N), F), np.full((6, N), F(1e-6), F)
        for b in range(6):
            for k in range(N):
                power[b, k] = F(r.next()) * F(3e-11)
            for d in range(-3, 4):
                power[b, N - (8 + 9 * case + b) + d] += F(4 - abs(d)) * F(1e-5) * F(case + 1)
        print(f"speed, case {case}: {speed_get(power, floor):.7g}")
    # The detector v1 and the speed: noise, then from block 150 a tone that becomes faster.
    n, start = 170 * BLOCK, 150 * BLOCK
    q, i, phase = np.zeros((2, n), np.int32).tolist() + [0.0]
    for k in range(n):
        q[k] = (r.next() & 1023) - 512
        i[k] = (r.next() & 1023) - 512
        if k >= start:
            phase -= 2.0 * np.pi * (1500.0 + 0.4 * (k - start)) / FS
            q[k] += int(np.floor(3000.0 * np.cos(phase) + 0.5))
            i[k] += int(np.floor(3000.0 * np.sin(phase) + 0.5))
    q, i = np.array(q, np.int32), np.array(i, np.int32)
    power = v1_spectrum(q.reshape(-1, BLOCK), i.reshape(-1, BLOCK))
    det, floors = v1_run(power)
    b = det[0]
    lo, hi = N - 53, N - 8
    value = total(power[b][lo:hi + 1][::-1]) / total(floors[b - 1][lo:hi + 1][::-1])
    print(f"v1: detection at block {b}, value {value:.7g}")


def leave_one_out(speed, lead, hit):
    """The error of each row with a fit of a and b on the rows of the other hits."""
    err = np.zeros(len(lead))
    for h in np.unique(hit):
        m = hit != h
        b, a = np.polyfit(1.0 / speed[m], lead[m], 1)
        err[~m] = a + b / speed[~m] - lead[~m]
    return err


def main():
    form = argparse.RawDescriptionHelpFormatter
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=form)
    ap.add_argument("dumps", nargs="*", type=Path)
    ap.add_argument("--phases", type=int, default=1)
    ap.add_argument("--no-floor", action="store_true")
    ap.add_argument("--from-us", type=int, default=FROM_US)
    ap.add_argument("--to-us", type=int, default=TO_US)
    ap.add_argument("--golden", action="store_true")
    args = ap.parse_args()
    if args.golden:
        golden()
        return
    if not args.dumps:
        ap.error("no dump file")
    rows, lost = [], []
    for hit, path in enumerate(args.dumps):
        q, i, t0, mic = dump_samples(path)
        mic = [m for m in mic if m > t0]
        for ph in range(args.phases):
            f0 = ph * BLOCK // args.phases
            n = (len(q) - f0) // BLOCK
            cut = slice(f0, f0 + n * BLOCK)
            power = v1_spectrum(q[cut].reshape(n, BLOCK), i[cut].reshape(n, BLOCK))
            det, floor = v1_run(power)
            if not det or not mic:
                lost.append(f"{path.name} phase {ph}: no detection or no microphone edge")
                continue
            d = det[0]
            fl = np.zeros_like(floor) if args.no_floor else floor
            v = speed_get(power[d + 1:], fl[d + 1:], args.from_us, args.to_us)
            det_us = f0 * 1e6 / FS + (d + 1) * BLOCK_US
            lead = (mic[0] - t0 - det_us) / 1000.0
            if v is None:
                lost.append(f"{path.name} phase {ph}: no speed (real time {lead:.1f} ms)")
                continue
            rows.append((hit, ph, det_us / 1000.0, float(v), impact_ms(v), lead))
    if not rows:
        raise SystemExit("\n".join(["no result", *lost]))
    hit = np.array([r[0] for r in rows])
    speed, lead = np.array([r[3] for r in rows]), np.array([r[5] for r in rows])
    fixed = np.array([np.nan if r[4] is None else r[4] for r in rows], float) - lead
    err = leave_one_out(speed, lead, hit) if len(set(hit)) > 3 else np.full(len(rows), np.nan)
    print("| Hit | Phase | Detection (ms) | Speed (m/s) | Predicted (ms) | Real (ms) | Error (ms) "
          "| Leave-one-out error (ms) |\n| --- | --- | --- | --- | --- | --- | --- | --- |")
    for r, e, o in zip(rows, fixed, err, strict=True):
        if args.phases == 1 or abs(o) > 12:
            name = args.dumps[r[0]].stem
            print(f"| {name} | {r[1]} | {r[2]:.0f} | {r[3]:.1f} | {r[5] + e:.1f} | {r[5]:.1f} "
                  f"| {e:+.1f} | {o:+.1f} |")
    if args.phases > 1:
        print("(only the rows with a leave-one-out error of more than 12 ms)")
    b, a = np.polyfit(1.0 / speed, lead, 1)
    print(f"rows {len(rows)}, hits {len(set(hit))}; speed {speed.min():.1f} to {speed.max():.1f} m/s")
    print(f"correlation {np.corrcoef(speed, lead)[0, 1]:.2f}; fit on all rows: a {a:.1f}, b {b:.0f}")
    mean = lead - lead.mean()
    for name, e in (("a 7, b 676", fixed), ("leave one hit out", err), ("no model (mean)", mean)):
        e = e[~np.isnan(e)]
        if len(e):
            print(f"{name}: rms {np.sqrt((e ** 2).mean()):.1f} ms, largest {abs(e).max():.1f} ms, "
                  f"more than 10 ms: {(abs(e) > 10).sum()} of {len(e)}")
    print("\n".join(lost))


if __name__ == "__main__":
    main()
