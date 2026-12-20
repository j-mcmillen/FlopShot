#!/usr/bin/env python3
"""loop_estimate.py : rough inductance of the strobe current loop, rev N (four layers) against rev O (two layers).
A calculation from geometry, not a measurement. Each conductor of the loop is a microstrip over the nearest ground
plane: rev N's front copper is 0.21 mm above the first inner plane (JLCPCB 4-layer 1.6 mm stack-up, 7628 prepreg);
rev O's front copper is 1.6 mm above the back plane. The ground return runs in the plane under the conductor.
Microstrip inductance per length: L' = Z0 * sqrt(eps_eff) / c, with Hammerstad's formulas for Z0 and eps_eff.
The front ground fill beside the conductors lowers the real value of both boards; it is left out, so both are high.
Usage: python3 loop_estimate.py"""
import math

C0, ER = 299792458.0, 4.4


def microstrip(w, h, er=ER):
    u = w / h
    e_eff = (er + 1) / 2 + (er - 1) / 2 * (1 + 12 / u) ** -0.5
    if u <= 1:
        z0 = 60 / math.sqrt(e_eff) * math.log(8 / u + u / 4)
    else:
        z0 = 120 * math.pi / (math.sqrt(e_eff) * (u + 1.393 + 0.667 * math.log(u + 1.444)))
    return z0, e_eff, z0 * math.sqrt(e_eff) / C0 * 1e-3 * 1e9      # nH per mm


# Path of the flash current (same drawing on both boards): (name, width mm, length mm, parallel copies)
PATH = [('VBANK drop and emitter pads, each string', 2.0, 8.0, 6),
        ('emitter to emitter and to the string resistor (fans), each string', 1.5, 10.0, 6),
        ('string resistor to the switched bus, each string', 1.5, 4.0, 6),
        ('switched bus, centre to the MOSFET tab (average half length)', 2.5, 9.0, 1),
        ('MOSFET tab and source to the sense resistor', 2.2, 8.0, 1)]
# The commutation loop at turn-off: ceramic -> clamp diode D4 -> switched node -> MOSFET -> sense resistor -> plane.
# Rev N: D4 at the far end of the switched bus, fed from the VBANK bus. Rev O: D4 and C23 beside the drain tab.
COMMUTATION = {'N': [('VBANK bus from the outer bus capacitor to the clamp diode branch', 2.5, 6.0, 1),
                     ('clamp diode branch and diode', 1.5, 16.0, 1),
                     ('switched bus from the diode to the MOSFET tab', 2.5, 20.0, 1),
                     ('MOSFET tab and source to the sense resistor', 2.2, 8.0, 1)],
               'O': [('C23 to the diode D4 (VBANK feed)', 1.5, 4.0, 1),
                     ('diode D4 and its link to the drain tab', 1.5, 6.0, 1),
                     ('MOSFET tab and source to the sense resistor', 2.2, 8.0, 1),
                     ('sense resistor to its ground vias, plane back to C23', 1.5, 4.0, 1)]}
VIA_NH = {'N': 0.2, 'O': 1.2}            # ground vias of the sense resistor (3 in parallel): rough, per board thickness to the plane

for title, paths in (('Flash current loop', {'N': PATH, 'O': PATH}), ('Commutation loop (turn-off of Q1)', COMMUTATION)):
    print('==', title)
    tot = {}
    for rev, h in (('N', 0.2104), ('O', 1.6)):
        s = 0.0
        for name, w, l, n in paths[rev]:
            z0, ee, lp = microstrip(w, h)
            s += lp * l / n
        s += VIA_NH[rev]
        tot[rev] = s
        print('  rev %s (h = %.2f mm): about %.1f nH' % (rev, h, s))
    print('  ratio O/N: %.1f' % (tot['O'] / tot['N']))
    if title.startswith('Flash'):
        r_loop = 3.0 / 6 + 0.1                   # string resistors in parallel, sense resistor, copper (ohm)
        for rev in 'NO':
            print('  rev %s current rise time constant L/R: %.0f ns (flash 1 to 40 us)' % (rev, tot[rev] / r_loop))
    else:
        didt = 15.0 / 25e-9                      # 15 A switched off in about 25 ns (estimate for UCC27511A, 2.2 ohm, AOD4184A)
        for rev in 'NO':
            v = tot[rev] * 1e-9 * didt
            print('  rev %s overshoot L di/dt: about %.1f V; drain peak about %.0f V against the 40 V rating' % (rev, v, 15.4 + 0.5 + v))
