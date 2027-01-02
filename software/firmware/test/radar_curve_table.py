"""Makes main/radar_curve_table.h from session records (issue #546).

The table is the mean radar curve of a swing: the mean slice (radar_curve.h) against the time before
the pass and against speed / speed of the club. It has no recording and no data of one shot.

    python radar_curve_table.py --out ../main/radar_curve_table.h [--min-hz 1050] <session folder> [...]

The records of a session are in <session folder>/records/*_shot (shot.json, radar.npy); numpy is
necessary. Only shots with a radar start and with a prediction of the impact (club_auto) count:
the others are bench tests. The script only reads the records. It does not read truth.json.

--min-hz: the detection that detector v1 gives with this radar_min_hz, in place of that of the record.
It is possible for the records with 300 ms or more of radar data before the trigger and with a
microphone edge, also if the microphone started the shot (a slow chip that the radar missed). The
detection is the first one in the last 250 ms before the edge; without one, the shot does not count.
The other records keep their detection. The detector is the C code of the firmware: the replay of the
radar test bench runs it, and it needs a C compiler (CC, or gcc). A record starts in the middle of the
noise floor of the controller, thus a detection can differ by one block from that of the controller.

Method (software/docs/radar-detector-bench.md, section 11):
 1. The zero of each shot: with windows of 10 ms, the balance of the approaching and the receding
    power (3 to 25 m/s) changes its sign. This is the reference of the pass time. It is not causal.
 2. The slices of the shot, for each millisecond from 110 ms before the zero to 12 ms after it.
 3. The speed scale: the largest mean speed (4 to 24 m/s) before the zero, from the power above
    the lower limit of the slices. The time is the last 45 ms for 12 m/s, and longer for a slower
    swing, with the time scale of step 4 (issue #625: with a fixed time and with the lower limit in
    the mean, a chip of 5 m/s got 13.7 m/s, the mean of the empty bands).
 4. The slices of all shots on one grid: speed / speed of the shot, and time x (speed / 12)^1.25.
    The mean of them is the curve.
 5. The curve for each reference speed at the bands of the C code, as RANK numbers for each row: the
    main directions of all rows. The C code multiplies 10 numbers in place of 72.
 6. The reference speeds above SLOW_MAX are a MODEL (issue #690): no record is so fast. Each shot is played
    faster (faster()), so that its speed is the reference speed, and the curve is the mean of these
    copies, at the bands of the C code. It contains the effect of the window of 10 ms and of the end of
    the bands at 30.25 m/s on a fast swing. The time scale goes on with the exponent 1: the time of a
    copy is 1 / speed.
"""

# ruff: noqa: E501 (long lines of text in the output)
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

FS = 48000
HZ_PER_MPS = 161.0
WINDOW = 480
# The grid of the C code. The bands: +/-(BAND_MIN + k x BAND_STEP), N_POS approaching, N_NEG receding.
BAND_MIN, BAND_STEP, N_POS, N_NEG = 1.75, 0.75, 39, 33
SPEEDS = np.array([*range(4, 20), 21, 23, 25.5, 28, 31, 34], float)
SLOW_MAX = 16.0  # the largest reference speed of the recorded swings; the others are a model (step 6)
REF_MPS, EXPONENT = 12.0, 1.25
TAU_MIN, TAU_STEP, N_TAU = -12.0, 2.0, 62
RANK = 10
LOG_MIN = -2.5
U = np.arange(-2.6, 3.01, 0.08)
TAU_FINE = np.arange(TAU_MIN, TAU_MIN + TAU_STEP * N_TAU + 0.5, 1.0)
MIN_SHOTS = 3
#: The time before the pass that has the largest speed (step 3), ms at REF_MPS: from the first value
#: to the second one.
SPEED_MS = (45.0, 9.0)
#: --min-hz: the records with this time before the trigger (ms), and the detections that count.
LONG_PRE_MS, DETECTION_MS = 300, 250
HOST_SRC = Path(__file__).resolve().parents[2] / "host" / "src"


def time_scale(mps):
    """Time before the pass x this = the time of the row."""
    slow = np.minimum(mps, SLOW_MAX)
    return (slow / REF_MPS) ** EXPONENT * (mps / slow)


def bands():
    v = BAND_MIN + BAND_STEP * np.arange(N_POS)
    return np.concatenate([v, -v[:N_NEG]])


def detect_us(rec, block_us, iq, min_hz):
    """The detection of v1 with another radar_min_hz (the text of --min-hz), or None. The blocks have
    the phase that they had on the controller; block_us: the start of one of them."""
    if str(HOST_SRC) not in sys.path:
        sys.path.insert(0, str(HOST_SRC))
    from flopshot.radarbench.replay import Replayer, Run

    s, first = rec["settings"], rec["radar"]["first_us"]
    replayer = Replayer()
    v1 = replayer.detector("v1")
    names = {"max_hz": "radar_max_hz", "dir_ratio": "radar_dir_ratio"}
    names |= {"direction": "radar_direction", "track_hz": "radar_track_hz"}
    extra = {"min_hz": min_hz} | {k: s[name] for k, name in names.items()}
    phase = round((block_us - first) * 0.048) % replayer.block_frames
    run = Run(v1, v1.params(s["radar_threshold"], s["radar_blocks"], extra), phase)
    found = replayer.run(iq, [run], first_us=first)[0].detection_us
    found = found[(found < rec["mic_us"]) & (found > rec["mic_us"] - DETECTION_MS * 1000)]
    return round(found[0]) if len(found) else None


def load_session(folder: Path, min_hz: float | None = None):
    """The shots of a session. Times are ms after the end of the block of the detection."""
    shots = []
    for path in sorted(Path(folder).glob("records/*_shot")):
        text = (path / "shot.json").read_text(encoding="utf-8")
        whole = json.loads(text)
        rec = whole.get("controller_record") or {}
        t0 = rec.get("radar_us")
        iq = None
        pre_ms = (rec.get("settings") or {}).get("radar_pre_ms", 0)
        if min_hz is not None and rec.get("mic_us") and pre_ms >= LONG_PRE_MS:
            iq = np.load(path / "radar.npy").astype(np.int32)
            t0 = detect_us(rec, whole["radar"]["det_first_us"], iq, min_hz)
            if t0 is None:
                print(f"{path.name[-9:-5]}: no detection with radar_min_hz {min_hz:g}")
                continue
        elif rec.get("trigger") != "radar" or not t0 or not rec.get("impact_pred_us"):
            continue
        ms = lambda us, t0=t0: None if us is None else (us - t0) / 1000.0  # noqa: E731
        launch = None
        for name in sorted(path.glob("analysis*.json")):
            times = json.loads(name.read_text(encoding="utf-8")).get("times") or {}
            launch = ms(times.get("launch_us"))
        shots.append(
            {
                "name": path.name[-9:-5],
                "iq": np.load(path / "radar.npy").astype(np.int32) if iq is None else iq,
                "first_us": rec["radar"]["first_us"],
                "det_us": t0,
                "first_ms": ms(rec["radar"]["first_us"]),
                "mic": ms(rec.get("mic_us")),
                "launch": launch,
                "fw": ms(rec.get("impact_pred_us")),
                "fw_mps": rec.get("club_speed_mps"),
                "flash_us": sorted(
                    [*(rec.get("club_flash_us") or []), *(rec.get("flash_us") or [])]
                ),
            }
        )
    return shots


def repaired(shot):
    """Q + jI. A straight line from 0.05 ms before to 0.35 ms after the start of each flash."""
    z = shot["iq"][:, 0].astype(float) + 1j * shot["iq"][:, 1]
    for us in shot["flash_us"]:
        t = (us - shot["first_us"]) / 1000.0
        a, b = int((t - 0.05) * FS / 1000), int((t + 0.35) * FS / 1000)
        if a > 1 and b < len(z) - 1:
            z[a:b] = z[a - 1] + (z[b] - z[a - 1]) * (np.arange(a, b) - a + 1) / (b - a + 1)
    return z


def faster(z, factor):
    """The complex samples with the time divided by the factor, at the same sample rate (ideal
    low-pass). This is the signal of the same movement at a speed that is the factor higher."""
    n = int(len(z) // factor)
    spectrum = np.fft.fft(z[: round(n * factor)])
    keep = np.concatenate([spectrum[: (n + 1) // 2], spectrum[len(spectrum) - n // 2 :]])
    return np.fft.ifft(keep) * n / len(spectrum)


def powers(z, ends, mps):
    """The power of each band for windows with these ends (samples). A window out of the data: nan."""
    n = np.arange(WINDOW) / FS
    e = np.exp(2j * np.pi * HZ_PER_MPS * np.outer(mps, n)) * np.hanning(WINDOW)
    out = np.full((len(ends), len(mps)), np.nan)
    for k, b in enumerate(ends):
        if b >= WINDOW and b <= len(z):
            g = z[b - WINDOW : b]
            out[k] = np.abs(e @ (g - g.mean())) ** 2
    return out


def ends_of(shot, t_ms):
    return np.round((np.asarray(t_ms) - shot["first_ms"]) * FS / 1000).astype(int)


def slices(z, ends, mps):
    p = powers(z, ends, mps)
    return np.clip(np.log10(p / p.max(axis=1, keepdims=True) + 1e-9), LOG_MIN, 0.0)


def find_zero(shot):
    """The time of the pass: the reference. None: not found. The raw samples, as the first study."""
    z = shot["iq"][:, 0].astype(float) + 1j * shot["iq"][:, 1]
    tc = np.arange(20.0, 160.0)
    mps = np.concatenate([np.arange(3.0, 25.01, 0.25), -np.arange(3.0, 25.01, 0.25)])
    p = powers(z, ends_of(shot, tc) + WINDOW // 2, mps)
    n = len(mps) // 2
    up, down = p[:, :n].sum(axis=1), p[:, n:].sum(axis=1)
    b = np.convolve((up - down) / (up + down), np.ones(5) / 5, "same")
    for i in range(3, len(tc) - 3):
        after = b[i + 1 : i + 12]
        after = after[~np.isnan(after)]
        if b[i] >= 0 > b[i + 1] and len(after) and after.mean() < -0.3:
            return tc[i] + b[i] / (b[i] - b[i + 1])
    return None


def shot_speed(shot, zero, z, mps):
    """Step 3. The time depends on the speed, thus some passes are necessary."""
    band = (mps >= 4) & (mps <= 24)
    speed = 9.0
    for _ in range(6):
        first, last = (t * (REF_MPS / speed) ** EXPONENT for t in SPEED_MS)
        s = slices(z, ends_of(shot, np.arange(zero - first, zero - last, 2.5)), mps)[:, band]
        p = 10**s - 10**LOG_MIN
        total = p.sum(axis=1)
        ok = total > 0.05  # else there is only noise, or no data
        speed = ((p * mps[band]).sum(axis=1)[ok] / total[ok]).max()
    return speed


def one_curve(shot, zero):
    """Steps 2 to 4 for one shot: the time grid x the grid of speed / speed of the shot."""
    z, mps = repaired(shot), np.sort(bands())
    speed = shot_speed(shot, zero, z, mps)
    s = slices(z, ends_of(shot, zero - TAU_FINE), mps)
    nan = {"left": np.nan, "right": np.nan}
    t = np.array([np.interp(U * speed, mps, row, **nan) for row in s])
    scaled = TAU_FINE * (speed / REF_MPS) ** EXPONENT
    return np.array([np.interp(TAU_FINE, scaled, col, **nan) for col in t.T]).T


def fast_rows(known, mps):
    """Step 6: the rows of a reference speed above SLOW_MAX. known: for each shot the samples, the
    time of the pass from the first sample (ms) and the speed."""
    tau = np.arange(N_TAU) * TAU_STEP + TAU_MIN
    stack = []
    for z, zero, speed in known:
        factor = mps / speed
        ends = np.round((zero / factor - tau / time_scale(mps)) * FS / 1000).astype(int)
        stack.append(slices(faster(z, factor), ends, bands()))
    stack = np.array(stack)
    count = (~np.isnan(stack)).sum(axis=0)
    mean = np.nansum(stack, axis=0) / np.maximum(count, 1)
    mean[count < MIN_SHOTS] = np.nan
    return mean


def make_table(shots):
    """The arrays of the header, and the number of the shots in it."""
    pairs = [(s, z) for s in shots if (z := find_zero(s)) is not None]
    curves = [one_curve(s, z) for s, z in pairs]
    if len(curves) < MIN_SHOTS:
        raise SystemExit("not enough shots with a pass time")
    stack = np.array(curves)
    count = (~np.isnan(stack)).sum(axis=0)
    mean = np.nansum(stack, axis=0) / np.maximum(count, 1)
    mean[count < MIN_SHOTS] = np.nan
    mean = mean[(np.arange(N_TAU) * TAU_STEP).astype(int)]
    mps = bands()
    known = []
    for s, zero in pairs:
        z = repaired(s)
        known.append((z, zero - s["first_ms"], shot_speed(s, zero, z, np.sort(mps))))
    rows = np.array(
        [
            fast_rows(known, v)
            if v > SLOW_MAX
            else [np.interp(mps / v, U, row) for row in mean]
            for v in SPEEDS
        ]
    )
    known = ~np.isnan(rows)
    mid = np.where(known, rows, 0).sum(axis=2) / np.maximum(known.sum(axis=2), 1)
    rows = np.where(known, rows - mid[:, :, None], 0.0)
    flat = rows.reshape(-1, len(mps))
    _, vec = np.linalg.eigh(flat.T @ flat)
    basis = vec[:, ::-1][:, :RANK]
    basis = basis * np.sign(basis[np.abs(basis).argmax(axis=0), np.arange(RANK)])
    return (
        basis,
        np.concatenate([rows @ basis, (rows**2).sum(axis=2)[:, :, None]], axis=2),
        len(curves),
    )


def header(shots) -> str:
    basis, rows, n = make_table(shots)
    num = lambda x: f"{x:.5g}" + ("" if any(c in f"{x:.5g}" for c in ".e") else ".0") + "f"  # noqa: E731
    line = lambda v: "{" + ", ".join(num(x) for x in v) + "}"  # noqa: E731
    out = [
        "/* Made by software/firmware/test/radar_curve_table.py. Do not change it by hand.",
        f" * The mean radar curve of {n} shots (issue #546). See radar_curve.h. */",
        "#pragma once",
        f"#define RCT_SHOTS      {n}",
        f"#define RCT_BAND_MIN   {num(BAND_MIN)}     /* m/s: the first band of the two sides */",
        f"#define RCT_BAND_STEP  {num(BAND_STEP)}",
        f"#define RCT_N_POS      {N_POS}        /* approaching bands */",
        f"#define RCT_N_NEG      {N_NEG}        /* receding bands, after the approaching bands */",
        f"#define RCT_N_SPEED    {len(SPEEDS)}        /* reference speeds */",
        f"#define RCT_SPEED_MIN  {num(SPEEDS[0])}      /* m/s */",
        f"#define RCT_SPEED_MAX  {num(SPEEDS[-1])}",
        f"#define RCT_N_TAU      {N_TAU}        /* rows: time before the pass at {REF_MPS:g} m/s */",
        f"#define RCT_TAU_MIN    ({num(TAU_MIN)})   /* ms */",
        f"#define RCT_TAU_STEP   {num(TAU_STEP)}",
        f"#define RCT_RANK       {RANK}",
        "",
        f"/* m/s. Above {SLOW_MAX:g} m/s: a model, recorded swings played faster (issue #690). */",
        f"RCT_ATTR static const float rct_speed[RCT_N_SPEED] = {line(SPEEDS)};",
        f"/* Time before the pass x this = time of the row: (reference speed / {REF_MPS:g})^{EXPONENT:g} up to {SLOW_MAX:g} m/s, then",
        " * in proportion to the speed. */",
        f"RCT_ATTR static const float rct_scale[RCT_N_SPEED] = "
        f"{line(time_scale(SPEEDS))};",
        "/* A slice (mean removed) x this = its RCT_RANK numbers. */",
        "RCT_ATTR static const float rct_basis[RCT_N_POS + RCT_N_NEG][RCT_RANK] = {",
        *(f"    {line(r)}," for r in basis),
        "};",
        "/* The numbers of each row of the model, and last the sum of the squares of the row. */",
        "RCT_ATTR static const float rct_row[RCT_N_SPEED][RCT_N_TAU][RCT_RANK + 1] = {",
    ]
    for v, block in zip(SPEEDS, rows, strict=True):
        out += [f"    {{ /* {v:g} m/s */", *(f"        {line(r)}," for r in block), "    },"]
    return "\n".join([*out, "};", ""])


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("sessions", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--min-hz", type=float, help="see above")
    args = ap.parse_args()
    shots = [s for folder in args.sessions for s in load_session(folder, args.min_hz)]
    args.out.write_text(header(shots), encoding="utf-8", newline="\n")
    print(f"{args.out.name}: {len(shots)} shots")


if __name__ == "__main__":
    main()
