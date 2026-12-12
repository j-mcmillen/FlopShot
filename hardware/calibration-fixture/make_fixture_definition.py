#!/usr/bin/env python3
"""Make the fixture definition of a measured calibration fixture.

The tool does the calculation of the calibration fixture specification,
section 12.2, steps 1 to 7. It reads the measured values from a small JSON
input file and writes the fixture definition of section 13.

Run:  python3 make_fixture_definition.py INPUT.json -o OUTPUT.json
      python3 make_fixture_definition.py INPUT.json -o OUTPUT.json --force
                                                     (replaces OUTPUT.json)
      python3 make_fixture_definition.py INPUT.json          (writes to stdout)
      python3 make_fixture_definition.py --self-test
Needs: numpy.

Input file (all lengths in metres; see measurement-input-example.json):
  fixture_id         text, 1 to 64 characters: letters, digits, ".", "_", "-"
  date               ISO 8601 date of the measurement, for example "2026-12-20"
  temperature_degc   number from -20 to 50, or null
  ball_diameter_m    {"B1": D1, "B2": D2, "B3": D3, "B4": D4}
  ball_top_height_m  {"B1": h1, ...}: top of each ball above the surface plate
  pair_span_m        {"B1-B2": s12, ...}: five or six outside spans
  aim_offset_deg     optional number, 0.0 if not measured, -5.0 to 5.0
  notes              optional text
  spirit_level       optional boolean, true if not given (section 10)

The tool applies aim_offset_deg one time: p_fixture = Rz(-theta) . p_measured
(section 12.2, step 6). It stores the positions in the fixture frame.
No later step turns the aim.

The input file must not contain the same key two times in one object.

The tool does not replace an output file that exists, unless you give
--force. It never writes the output over the input file.

Warnings (on stderr; the file is written and the exit status is 0):
  - fit RMS more than 0.06 mm: one value is probably wrong. Measure again.
  - five pairs only: the fit has no redundancy. The RMS cannot show a wrong value.
  - aim_offset_deg more than 2 degrees.

Exit status: 0 = written, 1 = the measurement is not accepted (for example
fit RMS more than 0.15 mm), 2 = the input or the command line is not correct.
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

# --------------------------------------------------------------------------
# PARAMETERS
# --------------------------------------------------------------------------
BALLS = ("B1", "B2", "B3", "B4")
PAIRS = ("B1-B2", "B1-B3", "B1-B4", "B2-B3", "B2-B4", "B3-B4")   # section 13.2
# Design positions of the ball centres, metres (section 5.1)
DESIGN_POSITIONS_M = {
    "B1": (0.0, 0.0, 0.032),
    "B2": (0.13, 0.0, 0.032),
    "B3": (0.035, 0.08, 0.09),
    "B4": (0.095, 0.08, 0.115),
}
FIT_RMS_LIMIT_M = 0.15e-3        # section 12.2, step 5 (first value)
# A measurement with the usual errors of the tools gives an RMS below
# approximately 0.06 mm. A larger RMS (up to the limit) gives a warning:
# one value is probably wrong. The limit of 0.15 mm does not find one wrong
# span of less than approximately 0.7 mm to 1.8 mm.
RMS_WARN_M = 0.00006
FIXTURE_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")    # section 13.2, use with fullmatch
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Limits of the input values. They find a wrong unit (millimetres in
# place of metres) or a typing error. They are not tolerances of the part.
BALL_D_RANGE_M = (0.040, 0.046)          # golf ball: 42.67 mm minimum (section 8.1)
TOP_HEIGHT_RANGE_M = (0.040, 0.200)      # design tops 53.3 mm to 136.3 mm
SPAN_RANGE_M = (0.050, 0.250)            # design spans 107.7 mm to 192.1 mm
TEMPERATURE_RANGE_DEGC = (-20.0, 50.0)   # a value outside: wrong unit or typing error
AIM_OFFSET_WARN_DEG = 2.0                # larger value: print a warning
AIM_OFFSET_MAX_DEG = 5.0                 # larger value: refused (exit status 2)
GN_MAX_ITER = 50
GN_STEP_TOL_M = 1e-12
POSITION_DECIMALS = 7                    # 0.1 micrometre in the output
FORMAT = "flopshot-fixture-definition"
FORMAT_VERSION = 1
DESIGN_NAME = "four-ball-v1"


class InputError(Exception):
    """The input file is not correct (exit status 2)."""


class RejectError(Exception):
    """The measurement is not accepted (exit status 1)."""


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------
def _number(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InputError(f"{name}: must be a finite number, not {value!r}")
    try:
        v = float(value)
    except OverflowError:
        raise InputError(f"{name}: the number is too large") from None
    if not math.isfinite(v):
        raise InputError(f"{name}: must be a finite number, not {value!r}")
    return v


def _no_duplicate_keys(pairs):
    """object_pairs_hook for json: refuse a key that is two times in one object."""
    out = {}
    for k, v in pairs:
        if k in out:
            raise InputError(f"the key {k!r} is two times in one object of the input file")
        out[k] = v
    return out


def load_input(text: str):
    """Read the JSON input text. Raise InputError for a duplicate key or a JSON error."""
    try:
        return json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except json.JSONDecodeError as e:
        raise InputError(f"not a correct JSON file: {e}") from None


def _in_range(value, name: str, rng) -> float:
    v = _number(value, name)
    if not rng[0] <= v <= rng[1]:
        raise InputError(f"{name} = {v!r} m: must be {rng[0]} m to {rng[1]} m. "
                         "Use metres, not millimetres.")
    return v


def validate_fixture_id(fid) -> str:
    if not isinstance(fid, str) or not FIXTURE_ID_RE.fullmatch(fid):
        raise InputError(f"fixture_id {fid!r}: must be 1 to 64 characters, only the letters A-Z and a-z, "
                         "the digits 0-9, '.', '_' and '-' (section 13.2)")
    return fid


def validate(inp: dict) -> dict:
    """Return a clean copy of the input, or raise InputError."""
    if not isinstance(inp, dict):
        raise InputError("the input file must contain one JSON object")
    known = {"fixture_id", "date", "temperature_degc", "ball_diameter_m", "ball_top_height_m",
             "pair_span_m", "aim_offset_deg", "notes", "spirit_level"}
    extra = sorted(set(inp) - known)
    if extra:
        raise InputError(f"unknown fields: {', '.join(extra)}")
    for key in ("fixture_id", "date", "ball_diameter_m", "ball_top_height_m", "pair_span_m"):
        if key not in inp:
            raise InputError(f"field {key!r} is missing")
    out = {"fixture_id": validate_fixture_id(inp["fixture_id"])}

    if not isinstance(inp["date"], str):
        raise InputError("date: must be an ISO 8601 date text, for example \"2026-12-20\"")
    if not DATE_RE.fullmatch(inp["date"]):
        raise InputError(f"date {inp['date']!r}: must be YYYY-MM-DD, for example \"2026-12-20\"")
    try:
        datetime.date.fromisoformat(inp["date"])
    except ValueError as e:
        raise InputError(f"date {inp['date']!r}: not a real date ({e})") from None
    out["date"] = inp["date"]

    t = inp.get("temperature_degc")
    if t is None:
        out["temperature_degc"] = None
    else:
        tv = _number(t, "temperature_degc")
        lo, hi = TEMPERATURE_RANGE_DEGC
        if not lo <= tv <= hi:
            raise InputError(f"temperature_degc = {tv!r}: must be {lo} to {hi} degrees Celsius, or null")
        out["temperature_degc"] = tv

    for key, rng in (("ball_diameter_m", BALL_D_RANGE_M), ("ball_top_height_m", TOP_HEIGHT_RANGE_M)):
        d = inp[key]
        if not isinstance(d, dict) or set(d) != set(BALLS):
            raise InputError(f"{key}: must give exactly the balls {', '.join(BALLS)}")
        out[key] = {b: _in_range(d[b], f"{key}.{b}", rng) for b in BALLS}

    spans = inp["pair_span_m"]
    if not isinstance(spans, dict):
        raise InputError("pair_span_m: must be an object")
    bad = sorted(set(spans) - set(PAIRS))
    if bad:
        raise InputError(f"pair_span_m: unknown pair names {', '.join(bad)}. Use {', '.join(PAIRS)}.")
    if len(spans) < 5:
        raise InputError(f"pair_span_m: {len(spans)} pairs given. Give five or six pairs (section 12.1).")
    out["pair_span_m"] = {p: _in_range(spans[p], f"pair_span_m.{p}", SPAN_RANGE_M) for p in PAIRS if p in spans}

    aim = _number(inp.get("aim_offset_deg", 0.0), "aim_offset_deg")
    if abs(aim) > AIM_OFFSET_MAX_DEG:
        raise InputError(f"aim_offset_deg = {aim!r}: must be from {-AIM_OFFSET_MAX_DEG} to "
                         f"{AIM_OFFSET_MAX_DEG} degrees. A larger value is a wrong measurement or a wrong unit.")
    out["aim_offset_deg"] = aim
    notes = inp.get("notes", "")
    if not isinstance(notes, str):
        raise InputError("notes: must be text")
    out["notes"] = notes
    sl = inp.get("spirit_level", True)
    if not isinstance(sl, bool):
        raise InputError("spirit_level: must be true or false")
    out["spirit_level"] = sl
    return out


# --------------------------------------------------------------------------
# Calculation (section 12.2)
# --------------------------------------------------------------------------
def _positions(u: np.ndarray, z: dict) -> dict:
    """Ball positions from the five unknowns u = (x2, x3, y3, x4, y4)."""
    return {
        "B1": np.array([0.0, 0.0, z["B1"]]),
        "B2": np.array([u[0], 0.0, z["B2"]]),
        "B3": np.array([u[1], u[2], z["B3"]]),
        "B4": np.array([u[3], u[4], z["B4"]]),
    }


# Column of each unknown for each ball: (x column, y column), -1 = fixed
_COLS = {"B1": (-1, -1), "B2": (0, -1), "B3": (1, 2), "B4": (3, 4)}


def _residuals(u, z, dist):
    p = _positions(u, z)
    r = np.zeros(len(dist))
    J = np.zeros((len(dist), 5))
    for k, (pair, d) in enumerate(dist.items()):
        a, b = pair.split("-")
        v = p[a] - p[b]
        n = np.linalg.norm(v)
        r[k] = n - d
        g = v / n                     # derivative of |pa - pb| with respect to pa
        for ball, sgn in ((a, 1.0), (b, -1.0)):
            cx, cy = _COLS[ball]
            if cx >= 0:
                J[k, cx] += sgn * g[0]
            if cy >= 0:
                J[k, cy] += sgn * g[1]
    return r, J


def calculate(m: dict) -> dict:
    """Steps 1 to 7 of section 12.2. m is the output of validate()."""
    D = m["ball_diameter_m"]
    # Step 1: Z of each ball
    z = {b: m["ball_top_height_m"][b] - D[b] / 2 for b in BALLS}
    # Step 2: centre distance of each pair
    dist = {}
    for pair, span in m["pair_span_m"].items():
        a, b = pair.split("-")
        dist[pair] = span - (D[a] + D[b]) / 2
    # Steps 3 and 4: Gauss-Newton fit of x2, x3, y3, x4, y4 from the design positions
    u = np.array([DESIGN_POSITIONS_M["B2"][0], DESIGN_POSITIONS_M["B3"][0], DESIGN_POSITIONS_M["B3"][1],
                  DESIGN_POSITIONS_M["B4"][0], DESIGN_POSITIONS_M["B4"][1]])
    for _ in range(GN_MAX_ITER):
        r, J = _residuals(u, z, dist)
        step, _res, rank, _sv = np.linalg.lstsq(J, -r, rcond=None)
        if rank < 5:
            raise RejectError(f"the pairs {', '.join(dist)} do not give the five unknowns "
                              "(the fit has no unique solution). Measure the missing pair.")
        u = u + step
        if np.max(np.abs(step)) < GN_STEP_TOL_M:
            break
    else:
        raise RejectError("the fit did not converge. Examine the measured values.")
    r, _J = _residuals(u, z, dist)
    # Use the solution with Y > 0 for B3 and B4. A mirror in Y gives the same distances.
    if u[2] < 0 and u[4] < 0:
        u[2], u[4] = -u[2], -u[4]
    if not (u[2] > 0 and u[4] > 0):
        raise RejectError(f"the fit gives B3 and B4 on different sides of the line B1-B2 "
                          f"(Y3 = {u[2]:.6f} m, Y4 = {u[4]:.6f} m). Examine the measured values.")
    # Step 5: RMS of the distance residuals
    rms = float(np.sqrt(np.mean(r ** 2)))
    if rms > FIT_RMS_LIMIT_M:
        raise RejectError(f"fit RMS {rms * 1e3:.3f} mm is more than {FIT_RMS_LIMIT_M * 1e3:.2f} mm "
                          "(section 12.2, step 5). The measurement is not accepted. Measure again.")
    # Step 6: one turn into the fixture frame, p_fixture = Rz(-theta) . p_measured
    th = math.radians(m["aim_offset_deg"])
    rz = np.array([[math.cos(th), math.sin(th), 0.0],
                   [-math.sin(th), math.cos(th), 0.0],
                   [0.0, 0.0, 1.0]])
    p = {b: rz @ v for b, v in _positions(u, z).items()}
    return {"positions": p, "rms": rms,
            "residuals": {pair: float(v) for pair, v in zip(dist, r)}}


def _r(x: float, n: int = POSITION_DECIMALS) -> float:
    v = round(float(x), n)
    return 0.0 if v == 0 else v        # no "-0.0" in the file


def make_definition(inp: dict) -> dict:
    """Validate the input, do the calculation and return the fixture definition (section 13)."""
    m = validate(inp)
    res = calculate(m)
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "fixture_id": m["fixture_id"],
        "design": DESIGN_NAME,
        "spirit_level": m["spirit_level"],
        "ball_names": list(BALLS),
        "design_positions_m": {b: list(v) for b, v in DESIGN_POSITIONS_M.items()},
        "measured_positions_m": {b: [_r(c) for c in res["positions"][b]] for b in BALLS},
        "measurement": {
            "date": m["date"],
            "temperature_degc": m["temperature_degc"],
            "ball_diameter_m": m["ball_diameter_m"],
            "ball_top_height_m": m["ball_top_height_m"],
            "pair_span_m": m["pair_span_m"],
            "fit_rms_m": _r(res["rms"], 9),
        },
        "aim_offset_deg": m["aim_offset_deg"],
        "notes": m["notes"],
    }, res


def warnings_for(d: dict, res: dict) -> list[str]:
    """Warnings for an accepted measurement. The file is still written (exit status 0)."""
    w = []
    rms = res["rms"]
    if rms > RMS_WARN_M:
        w.append(f"fit RMS {rms * 1e3:.3f} mm is more than {RMS_WARN_M * 1e3:.2f} mm. A measurement with the "
                 f"usual errors of the tools gives an RMS below approximately {RMS_WARN_M * 1e3:.2f} mm. "
                 "One value is probably wrong. Measure again.")
    if len(res["residuals"]) == 5:
        w.append("five pairs only: the fit has no redundancy. The RMS cannot show a wrong value. "
                 "Examine each value with care, or measure the sixth pair.")
    if abs(d["aim_offset_deg"]) > AIM_OFFSET_WARN_DEG:
        w.append(f"aim_offset_deg = {d['aim_offset_deg']} is more than {AIM_OFFSET_WARN_DEG} degrees. "
                 "Examine the measurement.")
    return w


def design_definition(fixture_id: str = "fixture-design-unmeasured",
                      notes: str = "Design positions only. The part is not measured.") -> dict:
    """Fixture definition with design positions only (section 13.2)."""
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "fixture_id": validate_fixture_id(fixture_id),
        "design": DESIGN_NAME,
        "spirit_level": True,
        "ball_names": list(BALLS),
        "design_positions_m": {b: list(v) for b, v in DESIGN_POSITIONS_M.items()},
        "measured_positions_m": None,
        "measurement": None,
        "aim_offset_deg": 0.0,
        "notes": notes,
    }


# --------------------------------------------------------------------------
# Self-test
# --------------------------------------------------------------------------
# Expected values: the example of section 13.3
EXAMPLE_MEASURED_M = {
    "B1": (0.0, 0.0, 0.03201),
    "B2": (0.130024, 0.0, 0.032155),
    "B3": (0.035286, 0.080039, 0.089865),
    "B4": (0.095352, 0.079746, 0.115),
}
# Section 13.3 shows the rounded value 0.000001. The tool gives 1.378e-6 m.
EXAMPLE_FIT_RMS_M = 1.378e-6
EXAMPLE_FIT_RMS_TOL_M = 0.01e-6
EXAMPLE_FILE = Path(__file__).resolve().parent / "measurement-input-example.json"


def self_test() -> int:
    fails = 0

    def ok(cond, msg):
        nonlocal fails
        print(("PASS  " if cond else "FAIL  ") + msg)
        if not cond:
            fails += 1

    base = json.loads(EXAMPLE_FILE.read_text(encoding="utf-8"))

    # 1. Example of section 13.3
    d, res = make_definition(base)
    err = max(abs(d["measured_positions_m"][b][i] - EXAMPLE_MEASURED_M[b][i]) for b in BALLS for i in range(3))
    ok(err <= 2e-6, f"example of section 13.3: largest position difference {err * 1e6:.3f} um (limit 2 um)")
    rms = d["measurement"]["fit_rms_m"]
    ok(abs(rms - EXAMPLE_FIT_RMS_M) <= EXAMPLE_FIT_RMS_TOL_M,
       f"example: fit_rms_m = {rms:.4e} m (expected {EXAMPLE_FIT_RMS_M:.3e} +/- {EXAMPLE_FIT_RMS_TOL_M:.0e}; "
       "section 13.3 shows the rounded value 0.000001)")
    ok(d["measured_positions_m"]["B3"][1] > 0 and d["measured_positions_m"]["B4"][1] > 0, "example: Y of B3 and B4 > 0")

    # 2. Five pairs only (each pair removed one time)
    for drop in PAIRS:
        inp = json.loads(json.dumps(base))
        del inp["pair_span_m"][drop]
        try:
            d5, r5 = make_definition(inp)
            e5 = max(abs(d5["measured_positions_m"][b][i] - EXAMPLE_MEASURED_M[b][i])
                     for b in BALLS for i in range(3))
            ok(e5 <= 20e-6, f"five pairs (without {drop}): accepted, largest difference {e5 * 1e6:.2f} um, "
                            f"RMS {r5['rms'] * 1e3:.4f} mm")
        except (InputError, RejectError) as e:
            ok(False, f"five pairs (without {drop}): refused ({e})")

    # 3. RMS above 0.15 mm is refused
    inp = json.loads(json.dumps(base))
    inp["pair_span_m"]["B1-B4"] += 0.0008
    try:
        make_definition(inp)
        ok(False, "span B1-B4 + 0.8 mm: accepted, but must be refused")
    except RejectError as e:
        ok("more than 0.15 mm" in str(e), f"span B1-B4 + 0.8 mm: refused ({e})")

    # 4. Six pairs with a small error: accepted, RMS > 0
    inp = json.loads(json.dumps(base))
    inp["pair_span_m"]["B1-B4"] += 0.0001
    d6, r6 = make_definition(inp)
    ok(0 < r6["rms"] < FIT_RMS_LIMIT_M, f"span B1-B4 + 0.1 mm: accepted, RMS {r6['rms'] * 1e3:.4f} mm")

    # 5. aim_offset_deg turns the positions by Rz(-theta) and keeps B1 at the origin
    for th in (0.5, -1.2):
        inp = json.loads(json.dumps(base))
        inp["aim_offset_deg"] = th
        dt, _ = make_definition(inp)
        t = math.radians(th)
        e_rot = 0.0
        for b in BALLS:
            x, y, z = EXAMPLE_MEASURED_M[b]
            exp = (x * math.cos(t) + y * math.sin(t), -x * math.sin(t) + y * math.cos(t), z)
            e_rot = max(e_rot, max(abs(dt["measured_positions_m"][b][i] - exp[i]) for i in range(3)))
        b1 = dt["measured_positions_m"]["B1"]
        # The sight line is at +theta to B1-B2 in the measured frame. After the turn it must be +X.
        sight_m = np.array([math.cos(t), math.sin(t), 0.0])
        rz = np.array([[math.cos(t), math.sin(t), 0], [-math.sin(t), math.cos(t), 0], [0, 0, 1]])
        sight_f = rz @ sight_m
        ok(e_rot <= 2e-6 and b1[0] == 0.0 and b1[1] == 0.0 and abs(sight_f[1]) < 1e-12 and sight_f[0] > 0,
           f"aim_offset_deg = {th:+.1f}: positions = Rz(-theta) . example (largest difference {e_rot * 1e6:.3f} um), "
           f"B1 = ({b1[0]}, {b1[1]}), sight line -> ({sight_f[0]:.6f}, {sight_f[1]:.1e}), "
           f"aim_offset_deg stored = {dt['aim_offset_deg']}")

    # 6. Bad inputs are refused
    bad_cases = [
        ("fixture_id with a space", "fixture_id", "fixture 01"),
        ("fixture_id with '/'", "fixture_id", "fixture/01"),
        ("fixture_id empty", "fixture_id", ""),
        ("fixture_id of 65 characters", "fixture_id", "a" * 65),
        ("fixture_id not ASCII", "fixture_id", "fixtüre-01"),
        ("date not ISO 8601", "date", "20/12/2026"),
        ("ball diameter in millimetres", "ball_diameter_m", {"B1": 42.68, "B2": 0.04271, "B3": 0.04269, "B4": 0.0427}),
        ("four pairs only", "pair_span_m", {"B1-B2": 0.17272, "B1-B3": 0.14756, "B1-B4": 0.19215, "B2-B3": 0.17949}),
        ("unknown pair name", "pair_span_m", {"B2-B1": 0.17272, "B1-B3": 0.14756, "B1-B4": 0.19215,
                                              "B2-B3": 0.17949, "B2-B4": 0.16281, "B3-B4": 0.10781}),
        ("aim_offset_deg not a number", "aim_offset_deg", "0.5"),
        ("fixture_id with a newline at the end", "fixture_id", "fixture-01\n"),
        ("date without '-' (20261220)", "date", "20261220"),
        ("date as a week date (2026-W51-7)", "date", "2026-W51-7"),
        ("date that does not exist (2026-02-30)", "date", "2026-02-30"),
        ("aim_offset_deg 5.01", "aim_offset_deg", 5.01),
        ("aim_offset_deg -5.01", "aim_offset_deg", -5.01),
        ("aim_offset_deg 180", "aim_offset_deg", 180),
        ("temperature_degc 51", "temperature_degc", 51),
        ("temperature_degc -21", "temperature_degc", -21),
        ("temperature_degc 293.15 (kelvin)", "temperature_degc", 293.15),
        ("temperature_degc too large for a float", "temperature_degc", 10 ** 400),
        ("aim_offset_deg too large for a float", "aim_offset_deg", 10 ** 400),
    ]
    for label, key, value in bad_cases:
        inp = json.loads(json.dumps(base))
        inp[key] = value
        try:
            make_definition(inp)
            ok(False, f"{label}: accepted, but must be refused")
        except InputError as e:
            ok(True, f"{label}: refused ({e})")
    ok(FIXTURE_ID_RE.fullmatch("fixture-01_A.2026-12-20") is not None, "fixture_id 'fixture-01_A.2026-12-20': accepted")
    good_cases = [
        ("aim_offset_deg 5.0", "aim_offset_deg", 5.0),
        ("aim_offset_deg -5.0", "aim_offset_deg", -5.0),
        ("temperature_degc -20", "temperature_degc", -20),
        ("temperature_degc 50", "temperature_degc", 50),
        ("temperature_degc null", "temperature_degc", None),
    ]
    for label, key, value in good_cases:
        inp = json.loads(json.dumps(base))
        inp[key] = value
        try:
            make_definition(inp)
            ok(True, f"{label}: accepted")
        except (InputError, RejectError) as e:
            ok(False, f"{label}: refused ({e}), but must be accepted")
    try:
        load_input('{"fixture_id": "a", "fixture_id": "b"}')
        ok(False, "duplicate key: accepted, but must be refused")
    except InputError as e:
        ok(True, f"duplicate key: refused ({e})")
    try:
        load_input('{"pair_span_m": {"B1-B2": 0.1, "B1-B2": 0.2}}')
        ok(False, "duplicate key in an inner object: accepted, but must be refused")
    except InputError as e:
        ok(True, f"duplicate key in an inner object: refused ({e})")

    # 6b. Warnings (the file is still written)
    d, res = make_definition(base)
    ok(warnings_for(d, res) == [], "example: no warning")
    inp = json.loads(json.dumps(base))
    inp["pair_span_m"]["B1-B4"] += 0.0004
    dw, rw = make_definition(inp)
    w = warnings_for(dw, rw)
    ok(RMS_WARN_M < rw["rms"] <= FIT_RMS_LIMIT_M and any("probably wrong" in x for x in w),
       f"span B1-B4 + 0.4 mm: RMS {rw['rms'] * 1e3:.4f} mm, accepted with the warning: {w}")
    inp = json.loads(json.dumps(base))
    inp["pair_span_m"]["B1-B4"] += 0.0002
    dw, rw = make_definition(inp)
    ok(rw["rms"] <= RMS_WARN_M and warnings_for(dw, rw) == [],
       f"span B1-B4 + 0.2 mm: RMS {rw['rms'] * 1e3:.4f} mm, no warning")
    inp = json.loads(json.dumps(base))
    del inp["pair_span_m"]["B1-B4"]
    dw, rw = make_definition(inp)
    w = warnings_for(dw, rw)
    ok(any("no redundancy" in x for x in w), f"five pairs: warning: {w}")

    # 7. Command line: refused input gives a non-zero exit status and a message
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        inp = json.loads(json.dumps(base))
        inp["pair_span_m"]["B1-B4"] += 0.0008
        p = Path(td) / "bad.json"
        p.write_text(json.dumps(inp), encoding="utf-8")
        out = Path(td) / "out.json"
        cp = subprocess.run([sys.executable, __file__, str(p), "-o", str(out)], capture_output=True, text=True)
        ok(cp.returncode == 1 and not out.exists() and "not accepted" in cp.stderr,
           f"command line, RMS too large: exit {cp.returncode}, no output file, message: {cp.stderr.strip()}")
        cp = subprocess.run([sys.executable, __file__, str(EXAMPLE_FILE), "-o", str(out)], capture_output=True, text=True)
        ok(cp.returncode == 0 and out.exists() and "WARNING" not in cp.stderr,
           f"command line, example: exit {cp.returncode}, output written, no warning")

        def run(*args):
            return subprocess.run([sys.executable, __file__, *map(str, args)], capture_output=True, text=True)

        # output file exists: refused without --force, replaced with --force
        out.write_text("old\n", encoding="utf-8")
        cp = run(EXAMPLE_FILE, "-o", out)
        ok(cp.returncode == 2 and out.read_text(encoding="utf-8") == "old\n" and "--force" in cp.stderr,
           f"command line, output exists: exit {cp.returncode}, file not changed, message: {cp.stderr.strip()}")
        cp = run(EXAMPLE_FILE, "-o", out, "--force")
        ok(cp.returncode == 0 and out.read_text(encoding="utf-8").startswith("{"),
           f"command line, output exists, --force: exit {cp.returncode}, file replaced")
        # output = input: always refused
        same = Path(td) / "same.json"
        same.write_text(EXAMPLE_FILE.read_text(encoding="utf-8"), encoding="utf-8")
        before = same.read_text(encoding="utf-8")
        (Path(td) / "sub").mkdir()
        link = Path(td) / "link.json"
        link.symlink_to(same)
        spellings = (("same path", str(same)), ("path with 'sub/..'", f"{td}/sub/../same.json"),
                     ("symbolic link to the input", str(link)))
        for label, spelling in spellings:
            cp = run(same, "-o", spelling, "--force")
            ok(cp.returncode == 2 and same.read_text(encoding="utf-8") == before and "same file" in cp.stderr,
               f"command line, output = input ({label}), --force: exit {cp.returncode}, input not changed")
        # output is a folder, or in a folder that does not exist
        cp = run(EXAMPLE_FILE, "-o", td, "--force")
        ok(cp.returncode == 2 and "Traceback" not in cp.stderr,
           f"command line, output is a folder: exit {cp.returncode}, message: {cp.stderr.strip()}")
        missing = Path(td) / "no-such-folder" / "out.json"
        cp = run(EXAMPLE_FILE, "-o", missing)
        ok(cp.returncode == 2 and "Traceback" not in cp.stderr and not missing.exists(),
           f"command line, output in a folder that does not exist: exit {cp.returncode}, message: {cp.stderr.strip()}")
        # number too large for a float, written as a JSON integer
        big = Path(td) / "big.json"
        big.write_text(EXAMPLE_FILE.read_text(encoding="utf-8").replace('"temperature_degc": 20.5',
                                                                        '"temperature_degc": 1' + "0" * 400), encoding="utf-8")
        out2 = Path(td) / "out2.json"
        cp = run(big, "-o", out2)
        ok(cp.returncode == 2 and "Traceback" not in cp.stderr and not out2.exists(),
           f"command line, temperature_degc = 1 followed by 400 zeros: exit {cp.returncode}, message: {cp.stderr.strip()}")
        big.write_text(EXAMPLE_FILE.read_text(encoding="utf-8").replace('"B1-B2": 0.17272', '"B1-B2": 1' + "0" * 400),
                       encoding="utf-8")
        cp = run(big, "-o", out2)
        ok(cp.returncode == 2 and "Traceback" not in cp.stderr and not out2.exists(),
           f"command line, span = 1 followed by 400 zeros: exit {cp.returncode}, message: {cp.stderr.strip()}")
        # duplicate key
        dup = Path(td) / "dup.json"
        dup.write_text(EXAMPLE_FILE.read_text(encoding="utf-8").replace(
            '"date": "2026-12-20",', '"date": "2026-12-20", "date": "2026-12-21",'), encoding="utf-8")
        cp = run(dup, "-o", out2)
        ok(cp.returncode == 2 and not out2.exists() and "two times" in cp.stderr,
           f"command line, duplicate key: exit {cp.returncode}, message: {cp.stderr.strip()}")
        # RMS warning: file written, exit status 0
        inp = json.loads(json.dumps(base))
        inp["pair_span_m"]["B1-B4"] += 0.0004
        warn = Path(td) / "warn.json"
        warn.write_text(json.dumps(inp), encoding="utf-8")
        cp = run(warn, "-o", out2)
        ok(cp.returncode == 0 and out2.exists() and "WARNING" in cp.stderr and "probably wrong" in cp.stderr,
           f"command line, span B1-B4 + 0.4 mm: exit {cp.returncode}, output written, warning on stderr")
        # five pairs: warning, file written, exit status 0
        inp = json.loads(json.dumps(base))
        del inp["pair_span_m"]["B1-B4"]
        warn.write_text(json.dumps(inp), encoding="utf-8")
        cp = run(warn, "-o", out2, "--force")
        ok(cp.returncode == 0 and "no redundancy" in cp.stderr,
           f"command line, five pairs: exit {cp.returncode}, warning on stderr")

    print(f"\n{'SELF-TEST PASSED' if fails == 0 else f'{fails} SELF-TEST CHECK(S) FAILED'}")
    return 1 if fails else 0


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Make the fixture definition (section 13) from the measured values "
                                             "(section 12) of the calibration fixture.")
    ap.add_argument("input", nargs="?", help="JSON file with the measured values")
    ap.add_argument("-o", "--output", help="fixture definition file to write (default: standard output)")
    ap.add_argument("--force", action="store_true", help="replace the output file if it exists "
                                                          "(never the input file)")
    ap.add_argument("--self-test", action="store_true", help="run the self-test and stop")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    if not a.input:
        ap.error("give an input file, or --self-test")
    if a.output:
        outp = Path(a.output)
        try:
            same = outp.resolve() == Path(a.input).resolve() or (outp.exists() and outp.samefile(a.input))
        except OSError:
            same = False
        if same:
            print(f"ERROR: the output {a.output} is the same file as the input. Give a different output file.",
                  file=sys.stderr)
            return 2
        if outp.is_dir():
            print(f"ERROR: the output {a.output} is a folder. Give a file name.", file=sys.stderr)
            return 2
        if not outp.parent.is_dir():
            print(f"ERROR: the folder {outp.parent} of the output does not exist.", file=sys.stderr)
            return 2
        if outp.exists() and not a.force:
            print(f"ERROR: the output {a.output} exists. The tool does not replace it. "
                  "Give a new file name, or give --force to replace it.", file=sys.stderr)
            return 2
    try:
        text_in = Path(a.input).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        print(f"ERROR: cannot read {a.input}: {e}", file=sys.stderr)
        return 2
    try:
        inp = load_input(text_in)
        d, res = make_definition(inp)
    except InputError as e:
        print(f"ERROR: input not correct: {e}", file=sys.stderr)
        return 2
    except RejectError as e:
        print(f"ERROR: measurement not accepted: {e}", file=sys.stderr)
        return 1
    text = json.dumps(d, indent=2) + "\n"
    if a.output:
        try:
            Path(a.output).write_text(text, encoding="utf-8")
        except OSError as e:
            print(f"ERROR: cannot write {a.output}: {e}", file=sys.stderr)
            return 2
        print(f"wrote {a.output}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    print(f"fit RMS {res['rms'] * 1e3:.4f} mm over {len(res['residuals'])} pairs; residuals (mm): "
          + ", ".join(f"{k} {v * 1e3:+.4f}" for k, v in res["residuals"].items()), file=sys.stderr)
    for w in warnings_for(d, res):
        print(f"WARNING: {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
