"""Eye-safety and bank-supply estimate for a shot flash pattern of the FlopShot strobe (revision J to revision N).

Method of eye_safety_revJ.py: OSRAM AN090, limits of IEC 62471:2006 (IR-A). Same inputs and same worst case.
This file adds the pulse train of one shot, shots that repeat, and the watch flashes between them.
Calculation from datasheet values. Not a measurement and not a certified classification.

Use:  python3 eye_safety_shot_pattern.py [count] [period_us]      (default 7 2000)
"""
import math
import sys

COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 7
PERIOD = (float(sys.argv[2]) if len(sys.argv) > 2 else 2000.0) * 1e-6

# --- inputs, the same as eye_safety_revJ.py ---
N = 12                       # emitters
IE_PER_A_MAX = 0.95          # W/sr at 1 A, the brightest part (typ 0.72 + 30 %, an assumption: no maximum in the datasheet)
IE_PER_A_TYP = 0.72
A_APP = 1.14e-6              # m2, the bare 42 mil chip: the smallest apparent source
Z = math.sqrt(A_APP)
R850 = 10 ** ((700 - 850) / 500)
I_NOM, I_HIGH = 2.46, 2.9    # A per string: typical, worst corner
T_HW = 52e-6                 # s, the longest flash that the hardware lets through
I_AVG_FAULT = 0.30 / 6       # A per string, the failure condition (R2 || R3)
WATCH_RATE = 10.0            # watch flashes per second, firmware limit (rule R11)


def cornea_limit(t):
    return 18000 * t ** -0.75 if t <= 1000 else 100.0


def retina_limit(alpha, t):
    """Retinal thermal limit, W/m2/sr. 10 us to 10 s: 50000/(alpha t^0.25). More than 10 s: 6000/alpha (weak visual stimulus)."""
    return 50000 / (alpha * t ** 0.25) if t <= 10 else 6000 / alpha


def alpha_at(d, t):
    lo = 0.0017 if t <= 0.25 else 0.011
    return min(max(Z / d, lo), 0.1)


def train(count, period, width, t0=0.0):
    return [(t0 + k * period, width) for k in range(count)]


def scenario(width, shot_period, watch, span):
    """Pulse list (start, width) for 'span' seconds. shot_period None: one shot only.
    The watch flashes are put between the shots at 10 per second, each at the hardware limit (52 us).
    The firmware gives no watch flash during a shot or the lock-out, so this is more than the firmware can give."""
    p = []
    if shot_period is None:
        p += train(COUNT, PERIOD, width)
    else:
        t = 0.0
        while t < span:
            p += train(COUNT, PERIOD, width, t)
            t += shot_period
    if watch:
        k = 0
        while k / WATCH_RATE < span:
            p.append((k / WATCH_RATE + 0.05, T_HW))
            k += 1
    p.sort()
    return p


def max_on_time(pulses, t):
    """Largest emitter on-time in a window of length t. The window starts at the start of a pulse."""
    best, j, acc = 0.0, 0, 0.0
    n = len(pulses)
    ends = [s + w for s, w in pulses]
    for i in range(n):
        if i > 0:
            acc -= pulses[i - 1][1]
        if j < i:
            j, acc = i, 0.0
        lim = pulses[i][0] + t
        while j < n and ends[j] <= lim:
            acc += pulses[j][1]
            j += 1
        part = max(0.0, lim - pulses[j][0]) if j < n else 0.0
        best = max(best, acc + min(part, pulses[j][1]) if j < n else acc)
    return min(best, t)


WINDOWS = sorted(set([10 ** (e / 8) for e in range(-40, 25)] + [T_HW, 0.25, 10.0, 1000.0]))


def evaluate(pulses, span, d, ie_peak):
    """Worst ratio to the retina limit and to the cornea limit over all windows from 10 us to 1000 s."""
    l_peak = ie_peak / A_APP * R850
    e_peak = N * ie_peak / d ** 2
    duty = sum(w for _, w in pulses) / span
    worst_r, worst_c = (0.0, 0.0), (0.0, 0.0)
    for t in WINDOWS:
        if t < 1e-5:
            continue
        # Longer than the simulated span: use the mean duty plus one full shot (an upper bound).
        on = max_on_time(pulses, t) if t <= span else min(t, duty * t + COUNT * T_HW)
        r = l_peak * on / t / retina_limit(alpha_at(d, t), t)
        c = e_peak * on / t / cornea_limit(t)
        if r > worst_r[0]:
            worst_r = (r, t)
        if c > worst_c[0]:
            worst_c = (c, t)
    # more than 1000 s for the cornea, more than 10 s for the retina: the mean
    r = l_peak * duty / (6000 / 0.011)
    c = e_peak * duty / 100.0
    return worst_r, worst_c, r, c, duty


def fmt_t(t):
    return '%.0f us' % (t * 1e6) if t < 1e-3 else ('%.1f ms' % (t * 1e3) if t < 1 else '%.0f s' % t)


print('Pattern: %d flashes, %.0f us start to start. R(850 nm) = %.3f, apparent source %.2f mm square'
      % (COUNT, PERIOD * 1e6, R850, Z * 1e3))
IE_WORST = I_HIGH * IE_PER_A_MAX

print('\n=== 1. One shot (worst corner 2.9 A, brightest part) ===')
for width in (12e-6, 24e-6, 40e-6, T_HW):
    t_train = (COUNT - 1) * PERIOD + width
    for d in (0.2, 0.1, 0.077):
        l_peak = IE_WORST / A_APP * R850
        single = l_peak / retina_limit(alpha_at(d, width), width)
        l_avg = l_peak * COUNT * width / t_train
        tr = l_avg / retina_limit(alpha_at(d, t_train), t_train)
        # Extra check, not in IEC 62471:2006: the single-pulse limit of the laser standard for a train, times count^-0.25.
        red = single / COUNT ** -0.25
        e_avg = N * IE_WORST / d ** 2 * COUNT * width / t_train
        print('width %2.0f us, %3.0f mm: retina single flash %.2f%%, train of %s %.2f%%, single flash with count^-0.25 %.2f%%; '
              'cornea, mean of the train %.0f W/m2 of the limit for this time %.1e W/m2 (%.3f%%)'
              % (width * 1e6, d * 1e3, 100 * single, fmt_t(t_train), 100 * tr, 100 * red, e_avg,
                 cornea_limit(t_train), 100 * e_avg / cornea_limit(t_train)))

print('\n=== 2. Shots that repeat, with watch flashes (10 per second, 52 us) between them. Worst corner, brightest part ===')
E_FAULT_100 = N * I_AVG_FAULT * 1.0 / 0.1 ** 2
SPAN = 60.0
for width in (12e-6, T_HW):
    for name, sp in (('one shot each 10 s', 10.0), ('one shot each 1 s', 1.0), ('2 shots each second (lock-out 500 ms)', 0.5),
                     ('10 shots each second (bound: lock-out 0, triggers without a stop)', 0.1)):
        pulses = scenario(width, sp, True, SPAN)
        for d in (0.1, 0.077):
            wr, wc, r_long, c_long, duty = evaluate(pulses, SPAN, d, IE_WORST)
            d100 = 1e3 * math.sqrt(N * IE_WORST * duty / 100.0)
            # Extra check, not in IEC 62471:2006: all pulses in 10 s, single-pulse limit times n^-0.25 (not less than 0.2).
            n10 = sum(1 for s0, _ in pulses if s0 < 10.0)
            single = (IE_WORST / A_APP * R850) / retina_limit(alpha_at(d, T_HW), T_HW)
            rep10 = single / max(n10 ** -0.25, 0.2)
            print('width %2.0f us, %-66s %3.0f mm: retina worst window %.2f%% (%s), retina >10 s %.3f%%, one 52 us flash with n^-0.25 for the %d pulses of 10 s %.1f%%; '
                  'cornea worst window %.3f%% (%s), cornea >1000 s %.2f W/m2 of 100 (%.1f%%; the failure condition gives %.0f W/m2 at this distance, thus %.0f%% of it); 100 W/m2 at %.0f mm'
                  % (width * 1e6, name + ',', d * 1e3, 100 * wr[0], fmt_t(wr[1]), 100 * r_long, n10, 100 * rep10, 100 * wc[0], fmt_t(wc[1]),
                     100 * c_long, 100 * c_long, E_FAULT_100 * (0.1 / d) ** 2, 100 * (100 * c_long) / (E_FAULT_100 * (0.1 / d) ** 2), d100))

print('\n=== 3. Emitter rating (3 A for pulses of 100 us at a duty cycle of 10 %) ===')
for width in (12e-6, 24e-6, 40e-6, T_HW):
    print('width %2.0f us: duty cycle in the shot %.2f%%, pulse %.0f us of 100 us' % (width * 1e6, 100 * width / PERIOD, width * 1e6))

# --- bank supply ---
# String current against the bank voltage: I = I0 - (V0 - V) / R_DYN. R_DYN = 3.7 ohm reproduces the two values of
# hardware/docs/specifications.md, section 3.3 (flash 10 at the minimum time between flashes: 91 % at 12 us, 70 % at 47 us).
V0, R_CHG, R_DYN = 14.5, 34.0, 3.7


def bank(count, period, width, c, i0, v_start=None, v_sup=V0, dt=1e-6):
    """i0 is the string current at V0. v_sup: the voltage that the bank charges to."""
    v, out = (v_sup if v_start is None else v_start), []
    for k in range(count):
        i_first = None
        t = 0.0
        v_before = v
        while t < width:
            i = 6 * max(0.0, i0 - (V0 - v) / R_DYN)
            i_first = i if i_first is None else i_first
            v += (-i + (v_sup - v) / R_CHG) * dt / c
            t += dt
        out.append((v_before, i_first / 6))
        v_end = v_sup - (v_sup - v) * math.exp(-(period - width) / (R_CHG * c))
        v = v_end
    return out, v


print('\n=== 4. Bank supply (2 x 1000 uF, 34 ohm to the supply, bank at %.1f V before the shot) ===' % V0)
o, _ = bank(10, 312e-6, 12e-6, 2000e-6, I_NOM)
o2, _ = bank(10, 347e-6, 47e-6, 2000e-6, I_NOM)
print('check of the model against the specifications: flash 10 at the minimum time: %.0f%% (12 us), %.0f%% (47 us); the specifications give 91%% and 70%%'
      % (100 * o[-1][1] / o[0][1], 100 * o2[-1][1] / o2[0][1]))
for width in (12e-6, 24e-6, 40e-6, T_HW):
    for name, c, i0, vs in (('typical (2000 uF, 2.46 A)', 2000e-6, I_NOM, V0), ('worst (1600 uF, 2.9 A)', 1600e-6, I_HIGH, V0),
                            ('lowest arm voltage 13.0 V (1600 uF)', 1600e-6, I_NOM, 13.0)):
        o, v_after = bank(COUNT, PERIOD, width, c, i0, v_sup=vs)
        tau = R_CHG * c
        t12 = tau * math.log((vs - v_after) / (vs - 12.0)) if v_after < 12.0 else 0.0
        t01 = tau * math.log((vs - v_after) / 0.1) if vs - v_after > 0.1 else 0.0
        print('width %2.0f us, %-36s current of flash %d: %.1f%% of flash 1 (%.2f A); bank before the last flash %.2f V, after it %.2f V; '
              'below 12.0 V for %.0f ms after the shot, 0.1 V from full after %.0f ms'
              % (width * 1e6, name + ':', COUNT, 100 * o[-1][1] / o[0][1], o[-1][1], o[-1][0], v_after, t12 * 1e3, t01 * 1e3))
# steady state with watch flashes of 40 us at 10 per second before the shot
for name, c, i0 in (('typical', 2000e-6, I_NOM), ('worst', 1600e-6, I_HIGH)):
    v = V0
    for _ in range(50):
        _, v = bank(1, 0.1, 40e-6, c, i0, v_start=v)
    o, v_after = bank(COUNT, PERIOD, 12e-6, c, i0, v_start=v)
    print('shot of 12 us flashes after watch flashes (40 us, 10 per second), %s: bank at the start %.2f V, flash 1 %.2f A, flash %d %.2f A, bank after %.2f V'
          % (name, v, o[0][1], COUNT, o[-1][1], v_after))
