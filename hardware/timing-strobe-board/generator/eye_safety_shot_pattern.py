"""Eye-safety and bank-supply estimate for a shot flash pattern of the FlopShot strobe (revision J to revision N).

Method of eye_safety_revJ.py: OSRAM AN090, limits of IEC 62471:2006 (IR-A). Same inputs and same worst case.
This file adds the pulse train of one shot, shots that repeat, and the watch flashes between them.
Calculation from datasheet values. Not a measurement and not a certified classification.

Use:  python3 eye_safety_shot_pattern.py [count] [period_us]      (default 7 2000)

The calibration frames of the session calibration (rule R14 of the firmware, docs/safety.md section 2.5):
      python3 eye_safety_shot_pattern.py cal [count] [width_us] [period_us] [frames] [frame_period_ms] [window_max] [window_s]
      (default 8 40 1500 8 250 16 60; the calculation takes approximately 1 minute)
One calibration frame is one sequence of 'count' flashes. One command gives 'frames' frames, 'frame_period_ms' apart.
A maximum of 'window_max' frames start in each 'window_s' seconds.

The longest time below 12.0 V for all the patterns that the firmware permits (docs/safety.md section 2.5, the low-voltage fault):
      python3 eye_safety_shot_pattern.py cal scan [step_us]      (default 10; approximately 30 seconds)
"""
import bisect
import math
import sys

CAL = len(sys.argv) > 1 and sys.argv[1] == 'cal'
# COUNT, PERIOD: the pattern of one shot. With 'cal': the default shot of the firmware (8 flashes, 1750 us apart).
SHOT_ARGS = ['8', '1750'] if CAL else sys.argv[1:]
COUNT = int(SHOT_ARGS[0]) if len(SHOT_ARGS) > 0 else 7
PERIOD = (float(SHOT_ARGS[1]) if len(SHOT_ARGS) > 1 else 2000.0) * 1e-6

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

IE_WORST = I_HIGH * IE_PER_A_MAX
E_FAULT_100 = N * I_AVG_FAULT * 1.0 / 0.1 ** 2     # W/m2 at 100 mm in the failure condition


# --- calibration frames (rule R14) ---
GAP_MIN = 400e-6             # s, the shortest time from the end of a flash to the start of the next (rule R3)


def cal_starts(frame_period, window_max, window_s, span):
    """The densest frame starts that rule R14 permits: each frame starts as early as the two limits permit.
    window_max None: rule R14 (b) fails, thus the frames never stop."""
    out = []
    t = 0.0
    while t < span:
        out.append(t)
        t += frame_period
        if window_max is not None and len(out) >= window_max:
            t = max(t, out[-window_max] + window_s)
    return out


def cal_scenario(count, period, width, starts, span, shot, watch):
    """Pulse list (start, width): the calibration frames, the shots and 10 watch flashes per second (each at 52 us).
    shot: (flashes in one shot, time from flash to flash, time from shot to shot), or None.
    The firmware gives no shot and no watch flash during calibration frames. This list has them also during the frames, thus for
    a given rate of the shots it is more than the firmware can give. But the firmware does not limit the rate of the shots to
    one each 10 s: the lock-out can be 0 to 5000 ms (500 ms is the default). Part C2b gives the results for more shots.
    The board has one switch, thus two flashes cannot be on at the same time: a shot or a watch flash that is at the same
    time as another sequence is moved to 400 us after the end of that sequence. No flash is removed."""
    def seq_len(n, per, w):
        return (n - 1) * per + w

    p, busy = [], []
    for t0 in starts:
        p += train(count, period, width, t0)
        busy.append((t0, t0 + seq_len(count, period, width)))

    def place(times, n, per, w):
        for t in times:
            length = seq_len(n, per, w)
            while True:
                k = bisect.bisect_right(busy, (t + length + GAP_MIN, 0.0)) - 1    # the last sequence that starts before our end
                if k >= 0 and busy[k][1] + GAP_MIN > t + 1e-9:
                    t = busy[k][1] + GAP_MIN
                else:
                    break
            p.extend(train(n, per, w, t))
            bisect.insort(busy, (t, t + length))

    if shot:
        place([shot[2] * k for k in range(int(math.ceil(span / shot[2] - 1e-9)))], shot[0], shot[1], width)
    if watch:
        place([k / WATCH_RATE + 0.05 for k in range(int(round(span * WATCH_RATE)))], 1, 0.0, T_HW)
    p.sort()
    return p


def mean_ratios(on, t, d):
    """The mean over the time t with the emitters on for the time 'on': cornea W/m2, part of the cornea limit, part of the retina limit."""
    e = N * IE_WORST / d ** 2 * on / t
    return e, e / cornea_limit(t), IE_WORST / A_APP * R850 * on / t / retina_limit(alpha_at(d, t), t)


def cal_bank(count, period, width, frames, frame_period, c, i0, v_sup):
    """The bank during the frames of one command. For each frame: (V before, A of flash 1, V before the last flash, A of the last flash,
    V at the end of the last flash). Also the longest time without a stop below 12.0 V and the time until 0.1 V from full."""
    tau = R_CHG * c
    out, v = [], v_sup
    low = low_max = 0.0

    def recharge(v0, dur):
        """Charge for 'dur'. Counts the time below 12.0 V."""
        nonlocal low, low_max
        v1 = v_sup - (v_sup - v0) * math.exp(-dur / tau)
        if v0 < 12.0:
            cross = tau * math.log((v_sup - v0) / (v_sup - 12.0))
            low += min(dur, cross)
            low_max = max(low_max, low)
            if cross < dur:
                low = 0.0
        else:
            low = 0.0
        return v1

    for k in range(frames):
        first = None
        for m in range(count):
            o, v_next = bank(1, period, width, c, i0, v_start=v, v_sup=v_sup)
            first = o[0] if first is None else first
            # bank() gives the voltage after the charge time that follows the flash. Go back to the end of the flash.
            v_end = v_sup - (v_sup - v_next) * math.exp((period - width) / tau)
            if v_end < 12.0:
                low += width          # the full flash time (an upper bound)
            last = o[0]
            v = recharge(v_end, period - width) if m < count - 1 else v_end
        out.append((first[0], first[1], last[0], last[1], v_end))
        v = recharge(v_end, frame_period - ((count - 1) * period + width) if k < frames - 1 else 100 * tau)
    return out, low_max, tau * math.log((v_sup - v_end) / 0.1)


def longest_low(count, period, width, frame_period, frames, c, v_sup, flash):
    """The longest time without a stop below 12.0 V (s). flash: (a, b), the voltage after a flash is a * V + b.
    The same model as cal_bank(), but faster. A flash that ends below 12.0 V counts with its full time."""
    tau = R_CHG * c
    a, b = flash
    x_in = math.exp(-(period - width) / tau)
    gap = frame_period - ((count - 1) * period + width)
    x_gap = math.exp(-gap / tau)
    v, low, best = v_sup, 0.0, 0.0
    for k in range(frames):
        for m in range(count):
            v = a * v + b
            last = m == count - 1
            if v < 12.0:
                low += width
                dur = (100 * tau if k == frames - 1 else gap) if last else period - width
                cross = tau * math.log((v_sup - v) / (v_sup - 12.0))
                low += min(dur, cross)
                best = max(best, low)
                if cross < dur:
                    low = 0.0
            else:
                low = 0.0
            v = v_sup - (v_sup - v) * (x_gap if last else x_in)
    return best


def cal_scan(step):
    """All the patterns that rules R2, R3, R4 and R14 (a) permit, with the longest flash: a shorter flash takes less charge, thus the
    voltage is higher at each time. 16 frames without a stop: rule R14 (b) does not permit more in 60 s. If the flashes of one frame do not
    fit in the frame period, the next frame starts 400 us after the last flash (the firmware makes one frame for each command then).
    The step count of bank() makes a flash of 40 us 41 us long and a flash of 52 us 53 us long: the voltage is a little too low."""
    print('=== Longest time without a stop below 12.0 V for a bank that charges to 13.0 V only (the lowest arm voltage). '
          '1 to 16 flashes in each frame, all periods in steps of %d us, 16 frames ===' % step)
    print('The low-voltage fault of the firmware needs more than 1000 ms.')
    for w in (40e-6, T_HW):
        for i0 in (I_NOM, I_HIGH):
            for c in (1600e-6, 2000e-6):
                # The model of the current is linear in the voltage, thus two flashes give the result of one flash for each voltage.
                v1, v2 = bank(1, w, w, c, i0, v_start=13.0, v_sup=13.0)[1], bank(1, w, w, c, i0, v_start=8.0, v_sup=13.0)[1]
                a = (v1 - v2) / 5.0
                flash = (a, v1 - 13.0 * a)
                for frame_period in (0.25, 0.255):
                    best, fault = (0.0, 0, 0.0), []
                    for count in range(1, 17):
                        p_us = int(round(w * 1e6)) + 400
                        while p_us <= 100000 and (count - 1) * p_us * 1e-6 + w <= 0.5:
                            total = (count - 1) * p_us * 1e-6 + w
                            low = longest_low(count, p_us * 1e-6, w, max(frame_period, total + GAP_MIN), 16, c, 13.0, flash)
                            best = max(best, (low, count, p_us))
                            if low > 1.0:
                                fault.append((count, p_us))
                            if count == 1:
                                break
                            p_us += step
                    print('width %2.0f us%s, %.2f A, %.0f uF, frames %.0f ms apart: %.0f ms (%d flashes, %d us apart); %s'
                          % (w * 1e6, ' (the firmware limit)' if w < 41e-6 else ' (a fault of the firmware limit)', i0, c * 1e6,
                             frame_period * 1e3, best[0] * 1e3, best[1], best[2],
                             'more than 1000 ms: none' if not fault else 'more than 1000 ms: %d patterns, %d to %d flashes, %d to %d us apart'
                             % (len(fault), min(f[0] for f in fault), max(f[0] for f in fault), min(f[1] for f in fault), max(f[1] for f in fault))))


def positive(text, name, kind):
    """A value of the command line that must be a number of more than 0."""
    try:
        value = kind(text)
    except ValueError:
        value = 0
    if not 0 < value < math.inf:
        sys.exit('%s must be a %s of more than 0, not "%s".' % (name, 'whole number' if kind is int else 'number', text))
    return value


def calibration(args):
    if args and args[0] == 'scan':
        cal_scan(positive(args[1] if len(args) > 1 else '10', 'The step (us)', int))
        return
    d_args = ['8', '40', '1500', '8', '250', '16', '60']
    a = args + d_args[len(args):]
    count = positive(a[0], 'The number of flashes in one frame', int)
    width = positive(a[1], 'The width of a flash (us)', float) * 1e-6
    period = positive(a[2], 'The period of the flashes (us)', float) * 1e-6
    frames = positive(a[3], 'The number of frames of one command', int)
    frame_period = positive(a[4], 'The time from frame to frame (ms)', float) * 1e-3
    window_max = positive(a[5], 'The maximum number of frames in the window', int)
    window_s = positive(a[6], 'The time of the window (s)', float)
    if period < T_HW + 300e-6:
        sys.exit('The period must be 352 us or more (the hardware limit: a flash of 52 us, then 300 us without a flash).')
    if frame_period < (count - 1) * period + T_HW + GAP_MIN:
        sys.exit('The flashes of one frame do not fit in the time from frame to frame.')
    print('Calibration frame: %d flashes of %.0f us, %.0f us start to start. One command: %d frames, %.0f ms apart. '
          'Maximum %d frames in each %.0f s. R(850 nm) = %.3f, apparent source %.2f mm square'
          % (count, width * 1e6, period * 1e6, frames, frame_period * 1e3, window_max, window_s, R850, Z * 1e3))
    total = (count - 1) * period + width
    if not (1 <= count <= 16 and 0.99e-6 <= width <= 40.01e-6 and period > width + GAP_MIN - 1e-9 and total <= 0.5
            and 1 <= frames <= 8 and frame_period >= 0.25 and window_max <= 16 and window_s >= 60):
        print('NOTE: this pattern is outside the limits of the firmware (rules R2, R3, R4 and R14).')
    distances = (0.1, 0.077)
    l_peak = IE_WORST / A_APP * R850
    largest = dict.fromkeys(distances, 0.0)

    print('\n=== C1. One frame, one command and one window (worst corner 2.9 A, brightest part), calibration flashes only ===')
    for w in (width, T_HW):
        t_frame = (count - 1) * period + w
        t_cmd = (frames - 1) * frame_period + t_frame
        t_dense = (window_max - 1) * frame_period + t_frame        # the shortest time for the frames of one window
        for d in distances:
            single = l_peak / retina_limit(alpha_at(d, w), w)
            single_c = N * IE_WORST / d ** 2 / cornea_limit(w)
            ef, cf, rf = mean_ratios(count * w, t_frame, d)
            ec, cc, rc = mean_ratios(frames * count * w, t_cmd, d)
            ed, cd, rd = mean_ratios(window_max * count * w, t_dense, d)
            ew, cw, rw = mean_ratios(window_max * count * w, window_s, d)
            print('width %2.0f us, %3.0f mm: retina one flash %.2f%%, cornea one flash %.3f%%; one frame of %s: retina %.2f%%, cornea %.0f W/m2 (%.3f%%), '
                  'one flash with count^-0.25 %.2f%%; one command, %d frames in %.2f s: retina %.2f%%, cornea %.2f W/m2 (%.3f%%); '
                  '%d frames in the shortest time, %.2f s: retina %.3f%%, cornea %.2f W/m2 (%.3f%%); '
                  '%d frames as a mean of %.0f s: retina %.3f%%, cornea %.2f W/m2 (%.3f%%)'
                  % (w * 1e6, d * 1e3, 100 * single, 100 * single_c, fmt_t(t_frame), 100 * rf, ef, 100 * cf, 100 * single * count ** 0.25,
                     frames, t_cmd, 100 * rc, ec, 100 * cc, window_max, t_dense, 100 * rd, ed, 100 * cd, window_max, window_s, 100 * rw, ew, 100 * cw))

    # The pulse list is longer than the longest interval (1000 s), thus each interval uses the real list and not a mean.
    span = window_s * math.ceil(1060.0 / window_s)
    limit_starts, fault_starts = cal_starts(frame_period, window_max, window_s, span), cal_starts(frame_period, None, None, span)
    for title, starts in (('C2. The densest frames that rule R14 permits', limit_starts),
                          ('C3. Bound for a firmware fault: frames without a stop, %.1f per second (rule R14 (b) fails)' % (1 / frame_period),
                           fault_starts)):
        fault = title.startswith('C3')
        print('\n=== %s, with 10 watch flashes per second (52 us) and one shot each 10 s (%d flashes). Worst corner, brightest part ==='
              % (title, COUNT))
        for w in (width, T_HW):
            pulses = cal_scenario(count, period, w, starts, span, (COUNT, PERIOD, 10.0), True)
            for d in distances:
                wr, wc, _, c_long, duty = evaluate(pulses, span, d, IE_WORST)
                # Not the value of evaluate(), which uses 11 mrad at each distance: at 77 mm the source is 14 mrad.
                r_long = l_peak * duty / retina_limit(alpha_at(d, 1000.0), 1000.0)
                n10 = sum(1 for s0, _ in pulses if s0 < 10.0)
                rep10 = l_peak / retina_limit(alpha_at(d, T_HW), T_HW) / max(n10 ** -0.25, 0.2)
                e_fault = E_FAULT_100 * (0.1 / d) ** 2
                print('width %2.0f us, %3.0f mm: retina worst window %.2f%% (%s), retina >10 s %.3f%%, one 52 us flash with n^-0.25 for the %d pulses of 10 s %.1f%%; '
                      'cornea worst window %.3f%% (%s), cornea >1000 s %.2f W/m2 of 100 (the failure condition gives %.0f W/m2 at this distance, thus %.1f%% of it); 100 W/m2 at %.1f mm'
                      % (w * 1e6, d * 1e3, 100 * wr[0], fmt_t(wr[1]), 100 * r_long, n10, 100 * rep10, 100 * wc[0], fmt_t(wc[1]),
                         100 * c_long, e_fault, 100 * 100 * c_long / e_fault, 1e3 * math.sqrt(N * IE_WORST * duty / 100.0)))
                if not fault:
                    largest[d] = max(largest[d], wr[0], wc[0], r_long, c_long)
    print('largest result of the limits of IEC 62471:2006 in C2 (one shot each 10 s): %s'
          % ', '.join('%.2f%% at %.0f mm' % (100 * largest[d], d * 1e3) for d in distances))

    print('\n=== C2b. More shots, with 10 watch flashes per second. Each flash 52 us, worst corner, brightest part. '
          'The firmware does not limit the shots to one each 10 s ===')
    s8, s16 = (COUNT, PERIOD), (16, 440e-6)
    for title, starts, shot in (
            ('limit of R14, one shot of 8 each 10 s', limit_starts, s8 + (10.0,)),
            ('limit of R14, 2 shots of 8 each second (the default lock-out)', limit_starts, s8 + (0.5,)),
            ('limit of R14, 2 shots of 16 each second', limit_starts, s16 + (0.5,)),
            ('limit of R14, 10 shots of 8 each second (bound: lock-out 0)', limit_starts, s8 + (0.1,)),
            ('limit of R14, 10 shots of 16 each second (bound: lock-out 0)', limit_starts, s16 + (0.1,)),
            ('frames without a stop, 2 shots of 8 each second', fault_starts, s8 + (0.5,)),
            ('frames without a stop, 10 shots of 16 each second', fault_starts, s16 + (0.1,))):
        pulses = cal_scenario(count, period, T_HW, starts, span, shot, True)
        for d in distances:
            wr, wc, _, c_long, duty = evaluate(pulses, span, d, IE_WORST)
            r_long = l_peak * duty / retina_limit(alpha_at(d, 1000.0), 1000.0)
            n10 = sum(1 for s0, _ in pulses if s0 < 10.0)
            rep10 = l_peak / retina_limit(alpha_at(d, T_HW), T_HW) / max(n10 ** -0.25, 0.2)
            d100 = 1e3 * math.sqrt(N * IE_WORST * duty / 100.0)
            print('%-62s %3.0f mm: cornea >1000 s %.2f W/m2 of 100 (%.1f%% of the failure condition), cornea worst window %.2f%% (%s); 100 W/m2 at %.1f mm; '
                  'retina worst window %.2f%% (%s), retina >10 s %.3f%%, one flash with n^-0.25 for the %d pulses of 10 s %.1f%%; largest result %.1f%%%s'
                  % (title + ',', d * 1e3, 100 * c_long, 100 * 100 * c_long / (E_FAULT_100 * (0.1 / d) ** 2), 100 * wc[0], fmt_t(wc[1]), d100,
                     100 * wr[0], fmt_t(wr[1]), 100 * r_long, n10, 100 * rep10, 100 * max(wr[0], wc[0], r_long, c_long),
                     '' if c_long < 1 and d100 < 77.0 else '. NOTE: THE DISTANCE OF 77 MM IS NOT SUFFICIENT FOR THIS CASE'))

    print('\n=== C4. Emitter rating (3 A for pulses of 100 us at a duty cycle of 10 %) ===')
    for w in (width, T_HW):
        print('width %2.0f us, period %.0f us: duty cycle in the sequence %.1f%% (%s); 10%% or less needs a period of %.0f us or more'
              % (w * 1e6, period * 1e6, 100 * w / period, 'inside the rating' if w / period <= 0.1 else 'OUTSIDE THE RATING', w / 0.1 * 1e6))

    print('\n=== C5. Bank supply for one command (34 ohm to the supply, bank full before the first frame) ===')
    print('A time below 12.0 V of more than approximately 100 ms is sensitive to the step of the model and to a small change of the period: '
          'it is not an exact value. The command "cal scan" examines all the patterns.')
    for w in (width, T_HW):
        for name, c, i0, vs in (('typical (2000 uF, 2.46 A)', 2000e-6, I_NOM, V0), ('worst (1600 uF, 2.9 A)', 1600e-6, I_HIGH, V0),
                                ('lowest arm voltage 13.0 V (1600 uF)', 1600e-6, I_NOM, 13.0)):
            o, low, t01 = cal_bank(count, period, w, frames, frame_period, c, i0, vs)
            f, z = o[0], o[-1]
            print('width %2.0f us, %-36s frame 1: flash 1 %.2f A, flash %d %.2f A (%.0f%% of flash 1), bank after it %.2f V; '
                  'frame %d: bank before %.2f V, flash 1 %.2f A, flash %d %.2f A, bank after it %.2f V; '
                  'longest time below 12.0 V %.0f ms (the fault needs more than 1000 ms), 0.1 V from full %.0f ms after a frame'
                  % (w * 1e6, name + ':', f[1], count, f[3], 100 * f[3] / f[1], f[4],
                     frames, z[0], z[1], count, z[3], z[4], low * 1e3, t01 * 1e3))


if CAL:
    calibration(sys.argv[2:])
    sys.exit()

print('Pattern: %d flashes, %.0f us start to start. R(850 nm) = %.3f, apparent source %.2f mm square'
      % (COUNT, PERIOD * 1e6, R850, Z * 1e3))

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
