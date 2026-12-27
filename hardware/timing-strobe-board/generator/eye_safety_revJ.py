"""Eye-safety estimate for the FlopShot strobe, method of OSRAM AN090 (IEC 62471:2006, IR-A).
Calculation from datasheet values. Not a measurement and not a certified classification."""
import math
import sys
N = 12                      # emitters (rev J)
IE_PER_A_TYP, IE_PER_A_MAX = 0.72, 0.95   # W/sr at 1 A (JNJ-3838JID0113B90/42mil: typ 720 mW/sr; the datasheet gives no maximum, 0.95 is an assumption, typ + 30 %)
A_APP = float(sys.argv[1]) * 1e-6 if len(sys.argv) > 1 else 1.14e-6   # m2 apparent source area. Default: the bare 42 mil chip (1.07 mm square), the smallest it can be; the dome makes it look larger
Z = math.sqrt(A_APP)        # m, apparent source side
R850 = 10 ** ((700 - 850) / 500)          # retinal weighting at 850 nm
T_FLASH = 52e-6             # s, longest flash the hardware lets through (47 us nominal)
I_NOM, I_HIGH, I_ABS = 2.46, 2.9, 3.0     # A per string: typical, worst corner, emitter absolute maximum
DUTY_BURST = 52 / (52 + 300)              # hardware limit: one flash, then 300 us hold-off
I_AVG_FAULT = 0.30 / 6      # A per string if the switch stays on or retriggers for ever: R2||R3 = 34 ohm limits the total to 0.3 A
def cornea_limit(t): return 18000 * t ** -0.75 if t <= 1000 else 100.0
def retina_limit(alpha, t): return 50000 / (alpha * t ** 0.25)       # 10 us .. 10 s
def alpha_at(d, t):
    a = Z / d
    lo = 0.0017 if t <= 0.25 else 0.011
    return min(max(a, lo), 0.1)
print('R(850 nm) = %.3f, apparent source %.2f mm square' % (R850, Z * 1e3))
for d in (0.2, 0.1):
    print('\n=== viewing distance %.0f mm ===' % (d * 1e3))
    for name, I in (('typical 2.46 A, typical part', I_NOM * IE_PER_A_TYP), ('worst corner 2.9 A, brightest part', I_HIGH * IE_PER_A_MAX), ('emitter rating 3 A, brightest part', I_ABS * IE_PER_A_MAX)):
        L = I / A_APP * R850; a = alpha_at(d, T_FLASH); lim = retina_limit(a, T_FLASH)
        E = N * I / d ** 2
        print('single flash, %-36s Ie %.2f W/sr  retina %.2e of %.2e (%.1f%%, margin %.0fx)  cornea %.0f W/m2 of %.1e' % (name, I, L, lim, 100 * L / lim, lim / L, E, cornea_limit(T_FLASH)))
    Ipk = I_ABS * IE_PER_A_MAX
    # worst burst: retrigger as fast as the hardware allows until the bank is empty (about 10 ms)
    for t in (0.010, 0.25):
        duty = DUTY_BURST if t <= 0.010 else None
        Iavg = Ipk * DUTY_BURST if t <= 0.010 else max(I_AVG_FAULT * 1.0, 0.0)   # after the bank empties only the recharge current is left (1.0 W/sr per A at low current, generous)
        L = Iavg / A_APP * R850; a = alpha_at(d, t); lim = retina_limit(a, t)
        print('burst averaged over %5.0f ms: Ie avg %.3f W/sr  retina %.2e of %.2e (%.2f%%, margin %.0fx)' % (t * 1e3, Iavg, L, lim, 100 * L / lim, lim / L))
    # for ever (fault or firmware out of control): recharge-limited
    Iavg = I_AVG_FAULT * 1.0
    L = Iavg / A_APP * R850; lim = 6000 / 0.011
    E = N * Iavg / d ** 2
    print('stuck on or retriggering for ever: Ie avg %.3f W/sr each  retina (weak stimulus, >10 s) %.2e of %.2e (%.1f%%, margin %.0fx)  cornea %.1f W/m2 of 100 (%.0f%%)' % (Iavg, L, lim, 100 * L / lim, lim / L, E, E))
    # normal use: 10 flashes a shot, one shot every 5 s
    duty = 10 * T_FLASH / 5.0
    Iavg = I_HIGH * IE_PER_A_MAX * duty
    print('normal use (10 flashes per shot, a shot every 5 s): duty %.1e, cornea %.3f W/m2 of 100, retina (>10 s) %.2e of %.2e' % (duty, N * Iavg / d ** 2, Iavg / A_APP * R850, 6000 / 0.011))
Iavg = I_AVG_FAULT * 1.0
print('\nfault case: distance at which the 12 emitters give 100 W/m2 at the eye: %.0f mm' % (1e3 * math.sqrt(N * Iavg / 100)))
for d in (0.05, 0.03):
    E = N * Iavg / d ** 2
    print('fault case at %.0f mm: %.0f W/m2 (point-source formula, overestimates this close); allowed for %.0f s' % (d * 1e3, E, (18000 / E) ** (1 / 0.75)))
# energy bound of one bank dump
C, V0 = 2000e-6, 14.5
Eel = 0.5 * C * V0 ** 2
print('\nbank energy %.2f J; if half reaches the emitters at 46%% efficiency: %.3f J of light, about %.2f J/m2 on axis at 200 mm; cornea limit for a 10 ms exposure %.0f J/m2' % (Eel, Eel * 0.5 * 0.46, Eel * 0.5 * 0.46 / (1.36 / 0.77) / 0.04, 18000 * 0.010 ** 0.25))
# watch flashes (firmware 0.5.0, rule R11): one flash for each lit watch frame, at most 10 per second. Worst case:
# each flash at the hardware limit (52 us), worst corner current (2.9 A), brightest part. 40 per second for comparison.
E_FAULT_100 = N * I_AVG_FAULT * 1.0 / 0.1 ** 2
for rate in (9.5, 10, 40):   # 9.5: the app setting (watch_hz 19, watch_flash_div 2)
    duty = rate * T_FLASH
    Iavg = I_HIGH * IE_PER_A_MAX * duty
    E = N * Iavg / 0.1 ** 2
    L = Iavg / A_APP * R850
    print('watch flashes %4.1f per second (52 us, 2.9 A, brightest part): duty %.1e, cornea at 100 mm %.1f W/m2 of 100 (%.1f%%, %.0f%% of the failure case), 100 W/m2 at %.0f mm; retina (>10 s) %.2e of %.2e (%.2f%%)' % (rate, duty, E, E, 100 * E / E_FAULT_100, 1e3 * math.sqrt(N * Iavg / 100), L, 6000 / 0.011, 100 * L / (6000 / 0.011)))

# --- shot flashes at the limit of rule R15 (firmware 0.10.0, issue #506; docs/safety.md section 2.6) ---
# Rule R15: 32 shot flashes or less in each interval of 500 ms (16 for the club, 16 for the ball). Rule R11: watch flashes
# 100 ms or more apart. Rule R14: calibration frames of 16 flashes, 250 ms or more apart, 16 frames in each 60 s.
# The method does not select one pattern. For each time interval t it takes the largest number of flashes that the rules
# permit in t, all kinds together: more than the firmware can give. Each flash is at the hardware limit (52 us), 2.9 A, brightest part.
T_MIN_PERIOD = 440e-6       # s, the shortest time from flash to flash (R3: 40 us + 400 us)
R15_MAX, R15_WINDOW = 32, 0.5
IE_WORST = I_HIGH * IE_PER_A_MAX


def most(period, t):
    """The largest number of events 'period' apart (or more) in an interval of length t, both ends included."""
    return int(math.floor(t / period + 1e-9)) + 1


def flashes_in(t, shot, watch, cal):
    """shot, watch: True or False. cal: None, 'R14' (the limit of the firmware) or 'fault' (4 frames per second without a stop)."""
    n = R15_MAX * most(R15_WINDOW, t) if shot else 0
    n += most(0.1, t) if watch else 0
    if cal:
        frames = most(0.25, t)
        n += 16 * (min(frames, 16 * most(60.0, t)) if cal == 'R14' else frames)
    return min(n, most(T_MIN_PERIOD, t))


def retina_limit_all(d, t):
    """retina_limit() to 10 s; more than 10 s: the limit for a weak visual stimulus."""
    return retina_limit(alpha_at(d, t), t) if t <= 10 else 6000 / alpha_at(d, t)


# The number of flashes increases only at these times, so the largest result is at one of them (or at 10 us to 52 us: one flash).
STEPS = sorted(set([1e-5, T_FLASH] + [k * T_MIN_PERIOD for k in range(1, 1200)] + [k * 0.1 for k in range(1, 10001)]
                   + [k * 0.25 for k in range(1, 4001)] + [k * 60.0 for k in range(1, 17)] + [0.25 + 1e-6, 10 + 1e-6, 1000.0]))


def r15_case(d, shot, watch, cal):
    """The largest part of the retina limit and of the cornea limit in all intervals from 10 us to 1000 s, and the mean of a long exposure."""
    worst_r, worst_c = (0.0, 0.0), (0.0, 0.0)
    for t in STEPS:
        on = min(t, flashes_in(t, shot, watch, cal) * T_FLASH)
        worst_r = max(worst_r, (IE_WORST / A_APP * R850 * on / t / retina_limit_all(d, t), t))
        worst_c = max(worst_c, (N * IE_WORST / d ** 2 * on / t / cornea_limit(t), t))
    rate = (R15_MAX / R15_WINDOW if shot else 0) + (10 if watch else 0) + {None: 0, 'R14': 16 * 16 / 60.0, 'fault': 64.0}[cal]
    return worst_r, worst_c, N * IE_WORST * rate * T_FLASH / d ** 2, rate


print('\n=== rule R15: one shot of 32 flashes, each 52 us, 2.9 A, brightest part ===')
for d in (0.1, 0.077):
    for name, count, span in (('32 flashes 440 us apart', 32, 31 * T_MIN_PERIOD), ('32 flashes 1750 us apart', 32, 31 * 1750e-6), ('32 flashes in 500 ms', 32, 0.5)):
        t = span + T_FLASH
        E, L = N * IE_WORST / d ** 2 * count * T_FLASH / t, IE_WORST / A_APP * R850 * count * T_FLASH / t
        one = IE_WORST / A_APP * R850 / retina_limit(alpha_at(d, T_FLASH), T_FLASH)
        print('%3.0f mm, %-24s retina one flash %.1f%%, all together %.2f%%; cornea all together %.3f%%; laser standard check (32^-0.25) %.1f%%'
              % (d * 1e3, name, 100 * one, 100 * L / retina_limit(alpha_at(d, t), t), 100 * E / cornea_limit(t), 100 * one * 32 ** 0.25))
print('\n=== rule R15: shots at the limit without a stop (32 flashes in each 500 ms), all intervals from 10 us to 1000 s and a long exposure ===')
for name, case in (('shots', (True, False, None)), ('shots, watch flashes', (True, True, None)),
                   ('shots, watch flashes, calibration frames (R14)', (True, True, 'R14')),
                   ('shots, watch flashes, 4 calibration frames per second (fault)', (True, True, 'fault'))):
    for d in (0.1, 0.077):
        r, c, E, rate = r15_case(d, *case)
        print('%3.0f mm, %-62s %5.1f flashes/s, cornea long exposure %.1f W/m2 of 100 (%.0f%% of the failure case), 100 W/m2 at %.0f mm; largest cornea %.1f%% (%.3g s), largest retina %.1f%% (%.3g s)'
              % (d * 1e3, name, rate, E, 100 * E / (N * I_AVG_FAULT / d ** 2), 1e3 * d * math.sqrt(E / 100), 100 * c[0], c[1], 100 * r[0], r[1]))

# --- the bank for 32 flashes (issue #506) ---
# The bank: C3 and C4, 1000 uF each. Charge through R2 and R3 (68 ohm each, in parallel). String current: the model of
# eye_safety_shot_pattern.py, I = I0 - (14.5 V - V) / 3.7 ohm, 6 strings, I0 = 2.46 A (typical) or 2.9 A (worst corner).
C_BANK, R_CHARGE, R_DYN, V_REF = 2 * 1000e-6, 68.0 / 2, 3.7, 14.5
# Measured on the bench, 27 December 2026 (issue #506), rev N, bank 14.8 V: decrease 5 ms after one flash.
MEASURED = ((40, 0.285), (12, 0.115), (5, 0.054))


def one_flash(v, width, c, i0):
    """The bank voltage after one flash (the recharge during the flash is small and is not used)."""
    k = 6 / (R_DYN * c)
    v0 = V_REF - i0 * R_DYN          # the voltage at which the model gives no current
    return v0 + (v - v0) * math.exp(-k * width) if v > v0 else v


def charge(v, dt, c, v_sup):
    return v_sup - (v_sup - v) * math.exp(-dt / (R_CHARGE * c))


def bank_run(starts, width, c, i0, v_sup, drop=None):
    """(the lowest voltage, the total time below 13.0 V or None if the bank charges to 13.0 V only, the longest time below 12.0 V). drop: the measured decrease of one
    flash (V), used for each flash: no decrease of the current, thus the voltage is too low (an upper limit of the decrease)."""
    v, low, below13, below12, run12 = v_sup, v_sup, 0.0, 0.0, 0.0
    tau = R_CHARGE * c
    for k, s in enumerate(starts):
        v = one_flash(v, width, c, i0) if drop is None else v - drop
        low = min(low, v)
        dt = starts[k + 1] - s - width if k + 1 < len(starts) else 10.0
        for limit in (13.0, 12.0):
            if v_sup <= limit:
                below13 = None
                continue
            cross = tau * math.log((v_sup - v) / (v_sup - limit)) if v < limit else 0.0
            if limit == 13.0:
                below13 += min(cross, dt)
            else:
                run12 = run12 + min(cross, dt) if cross else 0.0
                below12 = max(below12, run12)
                run12 = 0.0 if cross < dt else run12
        v = charge(v, dt, c, v_sup)
    return low, below13, below12


print('\n=== the bank: one flash, bank 14.8 V, 5 ms after the flash (the time of the measurement) ===')
for w, got in MEASURED:
    v = one_flash(14.8, w * 1e-6, C_BANK, I_NOM)
    print('%2d us: calculated %3.0f mV (%3.0f mV immediately after the flash), measured %3.0f mV' % (w, 1e3 * (14.8 - charge(v, 5e-3, C_BANK, 14.8)), 1e3 * (14.8 - v), 1e3 * got))


def two(gap, period):
    """16 club flashes 'gap' apart, then 16 ball flashes 'period' apart."""
    club = [k * gap for k in range(16)]
    return club + [club[-1] + gap + k * period for k in range(16)]


PATTERNS = (('32 flashes 440 us apart', two(440e-6, 440e-6)), ('32 flashes 1750 us apart', two(1750e-6, 1750e-6)),
            ('16 flashes 4 ms apart, then 16 flashes 1.75 ms apart', two(4e-3, 1.75e-3)),
            ('32 flashes 16.1 ms apart (500 ms)', two(16.1e-3, 16.1e-3)),
            ('shots without a stop at rule R15 (128 flashes, 15.7 ms apart)', [k * 15.7e-3 for k in range(128)]))
for v_sup in (14.8, 13.0):
    print('\n=== the bank: 32 flashes, bank 14.8 V at the start ===' if v_sup == 14.8 else '\n=== the bank: 32 flashes, bank 13.0 V at the start (the lowest arm voltage) and a supply that gives no more ===')
    for w, drop in ((40, 0.285), (12, 0.115), (5, 0.054)):
        for name, starts in PATTERNS:
            typ = bank_run(starts, w * 1e-6, C_BANK, I_NOM, v_sup)
            bad = bank_run(starts, w * 1e-6, 0.8 * C_BANK, I_HIGH, v_sup)
            # The measured decrease has 5 ms of recharge in it: divide by exp(-5 ms / tau) for the decrease at the flash.
            real = bank_run(starts, w * 1e-6, C_BANK, I_NOM, v_sup, drop=drop * math.exp(5e-3 / (R_CHARGE * C_BANK)))
            print('%2d us, %-61s lowest %.1f V (worst case %.1f V; with the measured decrease for each flash %.1f V); %sbelow 12.0 V %.0f ms (worst case %.0f ms)'
                  % (w, name, typ[0], bad[0], real[0], '' if typ[1] is None else 'below 13.0 V %.0f ms (worst case %.0f ms), ' % (1e3 * typ[1], 1e3 * bad[1]), 1e3 * typ[2], 1e3 * bad[2]))

# --- shots at the limit of rule R15 without a stop, and the low-voltage fault (rule R8: less than 12.0 V for more than 1 s) ---
# 256 flashes, 15.7 ms apart (4 s). The bank does not always charge to 14.8 V: a normal arm is permitted from 13.0 V (R6).
# The mean charge current gives the mean voltage, so a larger bank does not increase it. A larger bank only makes the
# changes around the mean smaller. Thus its voltage can stay below 12.0 V between the flashes: 1600 uF is not the worst case here.
print('\n=== the bank: shots at the limit of rule R15 without a stop, 40 us, 15.7 ms apart, 4 s ===')
ENDLESS = [k * 15.7e-3 for k in range(256)]
for v_sup in (13.0, 13.2, 14.8):
    for c in (0.8 * C_BANK, C_BANK, 1.2 * C_BANK):
        for i0 in (I_NOM, I_HIGH):
            low, _, below12 = bank_run(ENDLESS, 40e-6, c, i0, v_sup)
            print('bank charges to %.1f V, %4.0f uF, %.2f A: lowest %.2f V, longest time below 12.0 V %4.0f ms%s'
                  % (v_sup, 1e6 * c, i0, low, 1e3 * below12, ' (R8: low-voltage fault)' if below12 > 1 else ''))

# --- the shortest span of 32 flashes of 40 us, equal spacing, that stays above 13.0 V (bank 14.8 V at the start) ---
print('\n=== the bank: the span of 32 flashes of 40 us, equal spacing, that stays above 13.0 V ===')
for name, c, i0 in (('nominal bank, 2.46 A', C_BANK, I_NOM), ('worst case, 1600 uF, 2.9 A', 0.8 * C_BANK, I_HIGH)):
    # A scan in steps of 1 ms, from the first flash to the last flash.
    span = next(ms for ms in range(14, 500) if bank_run([k * ms * 1e-3 / 31 for k in range(32)], 40e-6, c, i0, 14.8)[0] >= 13.0)
    print('%-28s %d ms or more' % (name, span))

# --- the bench command 'flashtest' (it does not count for rule R15) ---
# One flashtest holds the lock of the strobe module for more than 5 ms (FLASH_TEST_DELAY_US), so the rate is below 200 per second.
print("\n=== 'flashtest' without a stop (bound: 200 per second), each flash 52 us, 2.9 A, brightest part: cornea, long exposure ===")
for name, rate in (("'flashtest' only", 200.0), ("'flashtest' and shots at the limit of rule R15", 200.0 + R15_MAX / R15_WINDOW)):
    for d in (0.1, 0.077):
        E = N * IE_WORST * rate * T_FLASH / d ** 2
        print('%3.0f mm, %-47s %.1f W/m2 of 100 (%.0f%% of the failure case)' % (d * 1e3, name, E, 100 * E / (N * I_AVG_FAULT / d ** 2)))
