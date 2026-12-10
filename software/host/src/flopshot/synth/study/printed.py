"""The printed numbers of the Vision 1 documents, calculated again (study only).

Each check gives the document, the section, the item, the printed value, the number of
decimals of the printed value, and the value that the study calculates. A check agrees when
the calculated value, rounded to the printed decimals, is the printed value. The study does
not change a document: it reports each check that does not agree.

``kind``: ``"check"`` for the calculation that the document tells (or that reproduces the
printed value); ``"comparison"`` for a different calculation of the same value (for example the
fit with weights of section 8.4 against the unweighted fit of the printed "exact model"). A
comparison is not expected to agree.

Sources: ``flopshot.analysis.errors`` (vision-design.md section 9), ``montecarlo.linear_sigmas``
(the exact linear model of two parallel cameras, section 9.1 and 9.3) and ``fixture`` (the
model of calibration-fixture-spec.md appendix A).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from flopshot.analysis import errors as E
from flopshot.synth.flight import launch_velocity_target
from flopshot.synth.study import fixture as fx
from flopshot.synth.study.arrangement import Arrangement, _place
from flopshot.synth.study.montecarlo import linear_sigmas

VD = "vision-design.md"
FS = "calibration-fixture-spec.md"
DT = 0.0015


@dataclass(frozen=True, slots=True)
class Check:
    document: str
    section: str
    item: str
    printed: float
    decimals: int
    calculated: float
    kind: str = "check"

    @property
    def agrees(self) -> bool:
        """The calculated value rounds to the printed value (a tie counts as agreement)."""
        return abs(self.calculated - self.printed) <= 0.5 * 10.0**-self.decimals + 1e-9


def _deg(x: float) -> float:
    return math.degrees(x)


def doc_parallel_model(
    b: float,
    d: float,
    v: float,
    offset_m: float,
    *,
    vla_deg: float = 12.0,
    n: int = 3,
    dt: float = DT,
    sigma_c: float = 0.25,
    weighted: bool,
) -> tuple[float, float, float]:
    """The exact linear model of vision-design.md section 9.1 and 9.3: two parallel cameras,
    ``n`` images; the middle image is ``offset_m`` to the side of the centre of the baseline,
    at the perpendicular distance ``d`` from the baseline, at the height of the cameras."""
    vt = launch_velocity_target(v, vla_deg, 0.0)
    t_mid = 0.003
    ts = t_mid + (np.arange(n) - (n - 1) / 2.0) * dt
    x_mid = vt[0] * t_mid
    arr = Arrangement(b, "parallel", height_m=0.03 + vt[2] * t_mid)
    x_c = x_mid - offset_m
    x_a = x_c - b / 2.0
    d_a = math.sqrt(x_a * x_a + d * d + arr.height_m**2)
    p = _place(arr, d_a, x_c)
    return linear_sigmas(p, ts, vt, sigma_c, weighted=weighted)


def printed_checks() -> list[Check]:
    c: list[Check] = []

    def add(
        doc: str, sec: str, item: str, printed: float, dec: int, calc: float, kind: str = "check"
    ) -> None:
        c.append(Check(doc, sec, item, printed, dec, float(calc), kind))

    # 9.2
    for d, vals in (
        (0.5, (0.038, 0.094, 0.19)),
        (0.6, (0.045, 0.11, 0.23)),
        (0.7, (0.052, 0.13, 0.26)),
    ):
        for sc, pv in zip((0.1, 0.25, 0.5), vals, strict=True):
            dec = len(str(pv).split(".")[1])
            add(
                VD,
                "9.2",
                f"sigma_l mm, D={d}, sigma_c={sc}",
                pv,
                dec,
                1e3 * E.sigma_lateral_m(d, sc),
            )
    # 9.3 first-order table
    rows93 = {
        (0.5, 3): (0.044, 0.07, 0.13, 0.04, 0.07),
        (0.5, 2): (0.088, 0.15, 0.25, 0.08, 0.14),
        (0.7, 3): (0.062, 0.10, 0.18, 0.06, 0.10),
        (0.7, 2): (0.124, 0.21, 0.35, 0.12, 0.20),
    }
    for (d, n), (sv, s60, s35, a60, a35) in rows93.items():
        s = E.sigma_slope(E.sigma_lateral_m(d, 0.25), DT, n)
        add(VD, "9.3", f"sigma_v m/s, D={d}, N={n}", sv, 3, s)
        add(VD, "9.3", f"speed % at 60, D={d}, N={n}", s60, 2, 100 * s / 60)
        add(VD, "9.3", f"speed % at 35, D={d}, N={n}", s35, 2, 100 * s / 35)
        add(VD, "9.3", f"sigma_vla deg at 60, D={d}, N={n}", a60, 2, _deg(s / 60))
        add(VD, "9.3", f"sigma_vla deg at 35, D={d}, N={n}", a35, 2, _deg(s / 35))
    s = E.sigma_slope(E.sigma_lateral_m(0.7, 0.5), DT, 2)
    add(VD, "9.3", "speed %, 0.5 px, N=2, 0.7 m, 35 m/s", 0.71, 2, 100 * s / 35)
    add(VD, "9.3", "VLA deg, 0.5 px, N=2, 0.7 m, 35 m/s", 0.41, 2, _deg(s / 35))
    # 9.3 exact model (parallel cameras, centred and 0.1 m to the side)
    exact = {
        (0.5, 0.1): ((0.11, 0.15), (0.13, 0.22)),
        (0.5, 0.2): ((0.07, 0.09), (0.10, 0.13)),
        (0.5, 0.3): ((0.06, 0.07), (0.10, 0.11)),
        (0.7, 0.1): ((0.15, 0.21), (0.18, 0.30)),
        (0.7, 0.2): ((0.10, 0.12), (0.14, 0.19)),
        (0.7, 0.3): ((0.09, 0.10), (0.13, 0.16)),
    }
    for (d, b), pair in exact.items():
        for v, (p_c, p_s) in zip((60, 35), pair, strict=True):
            for off, pv, tag in ((0.0, p_c, "centred"), (0.1, p_s, "0.1 m to the side")):
                for weighted, model in ((False, "unweighted fit"), (True, "weighted fit")):
                    val = doc_parallel_model(b, d, v, off, weighted=weighted)[0]
                    add(
                        VD,
                        "9.3",
                        f"exact model speed %, D={d}, b={b}, {v} m/s, {tag}, {model}",
                        pv,
                        2,
                        val,
                        "comparison" if weighted else "check",
                    )
    # 9.1: HLA within 2 % of the first order, VLA about 30 % less (exact model)
    for b in (0.1, 0.2, 0.3):
        for weighted, model in ((False, "unweighted fit"), (True, "weighted fit")):
            s_, a_, h_ = doc_parallel_model(b, 0.6, 60, 0.0, vla_deg=0.0, weighted=weighted)
            fo = E.sigma_hla_fit_deg(0.6, b, 0.25, DT, 3, 60)
            add(
                VD,
                "9.1",
                f"exact/first-order HLA (1.00 within 2 %), D=0.6, b={b}, 60 m/s, {model}",
                1.0,
                2,
                h_ / fo,
                "comparison" if weighted else "check",
            )
    s_, a_, h_ = doc_parallel_model(0.2, 0.6, 60, 0.0, vla_deg=0.0, weighted=True)
    fv = _deg(E.sigma_slope(E.sigma_lateral_m(0.6, 0.25), DT, 3) / 60)
    add(VD, "9.1", "exact/first-order VLA (approximately 0.7)", 0.7, 1, a_ / fv)
    # 9.4 table (the printed values agree with the exact gamma form)
    t94 = {
        (0.1, 0.5): ((0.12, 0.21), (0.06, 0.10), (0.04, 0.07)),
        (0.1, 0.7): ((0.23, 0.40), (0.12, 0.20), (0.08, 0.14)),
        (0.25, 0.5): ((0.30, 0.51), (0.15, 0.26), (0.10, 0.18)),
        (0.25, 0.7): ((0.59, 1.01), (0.30, 0.51), (0.20, 0.34)),
        (0.5, 0.5): ((0.60, 1.03), (0.30, 0.52), (0.21, 0.36)),
        (0.5, 0.7): ((1.17, 2.01), (0.59, 1.01), (0.40, 0.68)),
    }
    for (sc, d), cells in t94.items():
        for b, (p60, p35) in zip((0.1, 0.2, 0.3), cells, strict=True):
            for v, pv in ((60, p60), (35, p35)):
                for ex, form in ((False, "parallel approximation"), (True, "exact gamma")):
                    val = E.sigma_hla_fit_deg(d, b, sc, DT, 3, v, exact_gamma=ex)
                    add(
                        VD,
                        "9.4",
                        f"sigma_hla deg, sigma_c={sc}, D={d}, b={b}, {v} m/s, {form}",
                        pv,
                        2,
                        val,
                        "check" if ex else "comparison",
                    )
    bud = E.hla_fit_budget_deg()
    add(VD, "9.4", "fit budget deg", 0.23, 2, bud)
    add(VD, "9.4", "fit budget rad", 0.0040, 4, math.radians(bud))
    dmax = {
        0.1: ((0.69, 0.53), (0.98, 0.75), (1.20, 0.92)),
        0.25: ((0.44, 0.33), (0.62, 0.47), (0.76, 0.58)),
        0.5: ((0.31, 0.24), (0.44, 0.33), (0.54, 0.41)),
    }
    for sc, cells in dmax.items():
        for b, (p60, p35) in zip((0.1, 0.2, 0.3), cells, strict=True):
            for v, pv in ((60, p60), (35, p35)):
                add(
                    VD,
                    "9.4",
                    f"D_max m, sigma_c={sc}, b={b}, {v} m/s",
                    pv,
                    2,
                    E.d_max_m(bud, b, sc, DT, v),
                )
    for d, (p60, p35) in ((0.7, (0.98, 0.57)), (0.5, (1.92, 1.12))):
        add(
            VD,
            "9.4",
            f"centre error / b at {d} m, 60 m/s",
            p60,
            2,
            E.centre_error_max_px(bud, d, 1.0, DT, 60),
        )
        add(
            VD,
            "9.4",
            f"centre error / b at {d} m, 35 m/s",
            p35,
            2,
            E.centre_error_max_px(bud, d, 1.0, DT, 35),
        )
    add(VD, "9.4", "N=6 against N=3", 2.96, 2, math.sqrt(E.s_n(6) / E.s_n(3)))
    add(VD, "9.4", "6 images at 60 m/s, 1500 us, m", 0.45, 2, 5 * DT * 60)
    # 9.5
    for d, (r, sz, scale, h60, h35) in {
        0.5: (57, 2.2, 0.25, 0.99, 1.70),
        0.6: (47, 3.2, 0.30, 1.42, 2.44),
        0.7: (41, 4.3, 0.36, 1.94, 3.32),
    }.items():
        szm = E.sigma_depth_radius_m(d, 0.25)
        svz = E.sigma_slope(szm, DT, 3)
        add(VD, "9.5", f"r px at {d}", r, 0, E.ball_radius_px(d))
        add(VD, "9.5", f"sigma_Z mm at {d}", sz, 1, 1e3 * szm)
        add(VD, "9.5", f"speed scale % at {d}", scale, 2, 100 * E.speed_scale_error_radius(d, 0.25))
        add(VD, "9.5", f"sigma_hla deg at {d}, 60 m/s", h60, 2, _deg(E.sigma_hla_rad(svz, 60)))
        add(VD, "9.5", f"sigma_hla deg at {d}, 35 m/s", h35, 2, _deg(E.sigma_hla_rad(svz, 35)))
    # 9.6
    for d, off, pv in ((0.5, 320, 0.58), (0.5, 640, 1.17), (0.7, 320, 0.30), (0.7, 640, 0.60)):
        add(
            VD,
            "9.6",
            f"sphere image offset px, {off} px from the centre, {d} m",
            pv,
            2,
            E.sphere_offset_px(off, d),
        )
    add(
        VD,
        "5, 9.6",
        "movement in one flash px at 0.5 m",
        1.9,
        1,
        E.motion_during_flash_px(60, 12, 0.5),
    )
    add(
        VD,
        "5, 9.6",
        "movement in one flash px at 0.7 m",
        1.4,
        1,
        E.motion_during_flash_px(60, 12, 0.7),
    )
    # 9.7
    t97 = {
        (0.5, 0.1): (0.10, 0.11, 0.32, 0.53),
        (0.5, 0.2): (0.10, 0.11, 0.18, 0.28),
        (0.5, 0.3): (0.10, 0.11, 0.14, 0.20),
        (0.7, 0.1): (0.11, 0.12, 0.61, 1.03),
        (0.7, 0.2): (0.11, 0.12, 0.32, 0.52),
        (0.7, 0.3): (0.11, 0.12, 0.22, 0.36),
    }
    for (d, b), (v60, v35, h60, h35) in t97.items():
        for v, pv_v, pv_h in ((60, v60, h60), (35, v35, h35)):
            vfit = _deg(E.sigma_slope(E.sigma_lateral_m(d, 0.25), DT, 3) / v)
            add(
                VD,
                "9.7",
                f"VLA deg, D={d}, b={b}, {v} m/s, first-order formulas (as the text tells)",
                pv_v,
                2,
                E.vla_sigma_total_deg(vfit, 0.1),
            )
            vex = doc_parallel_model(b, d, v, 0.0, weighted=False)[1]
            add(
                VD,
                "9.7",
                f"VLA deg, D={d}, b={b}, {v} m/s, exact model of two cameras",
                pv_v,
                2,
                E.vla_sigma_total_deg(vex, 0.1),
                "comparison",
            )
            hfit = E.sigma_hla_fit_deg(d, b, 0.25, DT, 3, v, 12.0)
            add(
                VD,
                "9.7",
                f"HLA deg, D={d}, b={b}, {v} m/s, first-order formulas",
                pv_h,
                2,
                E.hla_sigma_total_deg(hfit, 0.1, 0.1, 12.0),
            )
    # 9.8
    sl = E.sigma_lateral_m(0.6, 0.25)
    sv = E.sigma_slope(sl, DT, 3)
    g = E.gamma_rad(0.2, 0.6)
    sz = E.sigma_depth_m(sl, g)
    svz = E.sigma_slope(sz, DT, 3)
    te = math.atan(0.088 / 0.6)
    sp = E.sigma_speed_with_depth(sv, svz, te)
    vf = _deg(sv / 60)
    hf = _deg(E.sigma_hla_rad(svz, 60, math.radians(12)))
    for item, pv, dec, val in (
        ("sigma_l mm", 0.1125, 4, 1e3 * sl),
        ("sigma_v m/s", 0.053, 3, sv),
        ("gamma deg", 18.9, 1, _deg(g)),
        ("sigma_Z mm", 0.484, 3, 1e3 * sz),
        ("sigma_vZ m/s", 0.228, 3, svz),
        ("span of 3 images m", 0.176, 3, 2 * DT * 60 * math.cos(math.radians(12))),
        ("sin theta_e", 0.145, 3, math.sin(te)),
        ("sigma_speed m/s", 0.063, 3, sp),
        ("sigma_speed %", 0.10, 2, 100 * sp / 60),
        (
            "exact model speed m/s, unweighted fit",
            0.050,
            3,
            0.6 * doc_parallel_model(0.2, 0.6, 60, 0.0, weighted=False)[0],
        ),
        (
            "exact model speed m/s, weighted fit (comparison)",
            0.050,
            3,
            0.6 * doc_parallel_model(0.2, 0.6, 60, 0.0, weighted=True)[0],
        ),
        ("VLA fit deg", 0.051, 3, vf),
        ("VLA with level deg", 0.11, 2, E.vla_sigma_total_deg(vf, 0.1)),
        ("HLA fit deg", 0.22, 2, hf),
        ("HLA with aim and tilt deg", 0.245, 3, E.hla_sigma_total_deg(hf, 0.1, 0.1, 12)),
    ):
        add(VD, "9.8", item, pv, dec, val, "comparison" if "(comparison)" in item else "check")
    sz1 = E.sigma_depth_m(sl, E.gamma_rad(0.1, 0.6))
    hf1 = _deg(E.sigma_hla_rad(E.sigma_slope(sz1, DT, 3), 60, math.radians(12)))
    add(VD, "9.8", "HLA with b=0.1 m deg", 0.45, 2, E.hla_sigma_total_deg(hf1, 0.1, 0.1, 12))
    # 9.9 (1.0 m)
    for b, (p60, p35) in ((0.1, (1.20, 2.05)), (0.2, (0.60, 1.03)), (0.3, (0.40, 0.69))):
        for v, pv in ((60, p60), (35, p35)):
            add(
                VD,
                "9.9",
                f"sigma_hla at 1.0 m, b={b}, {v} m/s (exact gamma)",
                pv,
                2,
                E.sigma_hla_fit_deg(1.0, b, 0.25, DT, 3, v, exact_gamma=True),
            )
    add(
        VD,
        "9.9",
        "centre error / b at 1.0 m, 60 m/s",
        0.48,
        2,
        E.centre_error_max_px(bud, 1.0, 1.0, DT, 60),
    )
    add(
        VD,
        "9.9",
        "centre error / b at 1.0 m, 35 m/s",
        0.28,
        2,
        E.centre_error_max_px(bud, 1.0, 1.0, DT, 35),
    )
    sz10 = E.sigma_depth_radius_m(1.0, 0.25)
    add(VD, "9.9", "one camera sigma_Z mm at 1.0 m", 8.8, 1, 1e3 * sz10)
    for v, pv in ((60, 4.0), (35, 6.8)):
        add(
            VD,
            "9.9",
            f"one camera sigma_hla at 1.0 m, {v} m/s",
            pv,
            1,
            _deg(E.sigma_hla_rad(E.sigma_slope(sz10, DT, 3), v)),
        )
    add(
        VD,
        "9.9",
        "6 flashes at 2000 us, b=0.2, 0.5 px, 60 m/s, 1.0 m",
        0.30,
        2,
        E.sigma_hla_fit_deg(1.0, 0.2, 0.5, 0.002, 6, 60),
    )
    # 14.1
    for b, v, pv in ((0.2, 60, 0.62), (0.2, 35, 0.47), (0.3, 60, 0.76), (0.3, 35, 0.58)):
        add(
            VD,
            "14.1",
            f"largest distance m, b={b}, {v} m/s, 0.25 px",
            pv,
            2,
            E.d_max_m(bud, b, 0.25, DT, v),
        )
    # 8.7.1 and 11.2
    add(
        VD,
        "8.7.1",
        "spin rate sigma, 2 images, 2 deg, 1500 us (RPM)",
        314,
        0,
        E.sigma_spin_rate_rpm(2.0, DT, 2),
    )
    add(VD, "8.7.1", "spin rate sigma, 3 images (RPM)", 157, 0, E.sigma_spin_rate_rpm(2.0, DT, 3))
    for dt, pv in ((0.0015, 20000), (0.002, 15000), (0.0025, 12000)):
        add(VD, "8.7.1", f"spin limit RPM at {dt * 1e6:.0f} us", pv, 0, E.spin_limit_rpm(dt))
    add(VD, "11.2", "ball_r_min_px at 0.6 m", 36, 0, 0.75 * E.ball_radius_px(0.6))
    add(VD, "11.2", "ball_r_max_px at 0.6 m", 62, 0, 1.3 * E.ball_radius_px(0.6))
    # Fixture specification 5.3 and 5.4
    for d, (lat, dep, tilt, turn) in {
        0.5: (0.038, 0.265, 0.023, 0.165),
        0.6: (0.045, 0.382, 0.028, 0.238),
        0.7: (0.052, 0.520, 0.033, 0.324),
    }.items():
        slat = E.sigma_lateral_m(d, 0.1)
        sdep = E.sigma_depth_parallel_m(d, 0.1, 0.1)
        add(FS, "5.3", f"sigma_lat mm at {d}", lat, 3, 1e3 * slat)
        add(FS, "5.3", f"sigma_depth mm at {d}", dep, 3, 1e3 * sdep)
        add(FS, "5.3", f"tilt B1-B2 deg at {d}", tilt, 3, _deg(math.sqrt(2) * slat / 0.13))
        add(FS, "5.3", f"turn B1-B2 deg at {d}", turn, 3, _deg(math.sqrt(2) * sdep / 0.13))
    t54 = {
        0.5: (0.029, 0.017, 0.024, 0.034, 0.030, 0.15, 0.037),
        0.6: (0.034, 0.020, 0.029, 0.039, 0.035, 0.21, 0.045),
        0.7: (0.038, 0.023, 0.034, 0.045, 0.041, 0.28, 0.052),
    }
    for d, vals in t54.items():
        rig, geom = fx.spec_placement(d, 0.1)
        a = fx.fixture_accuracy(rig, geom)
        calc = (
            0.1 * a.turn_z_deg,
            0.1 * a.tilt_y_deg,
            0.1 * a.tilt_x_deg,
            0.1 * a.aim_deg,
            0.1 * a.level_deg,
            0.1 * a.distance_mm,
            100 * 0.1 * a.scale,
        )
        names = (
            "turn Z deg",
            "tilt Y deg",
            "tilt X deg",
            "aim deg",
            "level deg",
            "distance mm",
            "scale %",
        )
        for nm, pv, cv in zip(names, vals, calc, strict=True):
            add(
                FS,
                "5.4",
                f"{nm} at {d} m, 0.1 px, b=100 mm",
                pv,
                2 if nm == "distance mm" else 3,
                cv,
            )
    for b, pv in ((0.06, 0.136), (0.1, 0.192), (0.15, 0.227)):
        rig, geom = fx.spec_placement(0.7, b)
        add(
            FS,
            "5.4",
            f"FX-1 px at 0.7 m, b={b * 1000:.0f} mm",
            pv,
            3,
            fx.fixture_accuracy(rig, geom).fx1_px(),
        )
    return c
