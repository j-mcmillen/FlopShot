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
