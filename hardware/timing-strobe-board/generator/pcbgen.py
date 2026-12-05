#!/usr/bin/env python3
"""Build the timing-strobe-board PCB (rev K): footprints from the netlist, placement,
outline, and the hand-drawn copper for the strobe current loop.
Usage: python3 pcbgen.py <netlist> <project_dir> <out.kicad_pcb>
The project directory is where GolfSim.pretty lives. empty.kicad_pcb beside this script is the blank board it starts from.
All coordinates below are millimetres from the board's top-left corner, front view."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from sexp import parse

OX, OY = 100.0, 100.0          # board origin on the KiCad page
W, H = 100.0, 110.0            # board size
MM = pcbnew.FromMM
STD = '/usr/share/kicad/footprints'


def P(x, y):
    return pcbnew.VECTOR2I(MM(OX + x), MM(OY + y))


def find(n, k):
    return [x for x in n if isinstance(x, list) and x and str(x[0]) == k]


def read_netlist(path):
    t = parse(open(path).read())
    comps = {}
    for c in find(find(t, 'components')[0], 'comp'):
        ref = str(find(c, 'ref')[0][1])
        comps[ref] = dict(value=str(find(c, 'value')[0][1]), fp=str(find(c, 'footprint')[0][1]),
                          uuid=str(find(c, 'tstamps')[0][1]))
    pins = {}
    for n in find(find(t, 'nets')[0], 'net'):
        name = str(find(n, 'name')[0][1])
        for x in find(n, 'node'):
            pins[(str(find(x, 'ref')[0][1]), str(find(x, 'pin')[0][1]))] = name
    return comps, pins


# ================================================================= floorplan (rev K)
# Rules the floorplan follows:
#   1. Controller: an ESP32-S3 development board (DevKitC-1 pin order, 2 x 22 pins, rows 25.4 mm apart) lies along the
#      top edge with its two USB sockets at the right edge. The row of pins that faces into the board carries every
#      signal; each signal leaves that row beside the block that uses it. The outer row is ground only.
#   2. Radar chain in the top-left corner, all in one place: module, amplifier and regulator under its pins, converter
#      beside the amplifier and under the controller's I2S pins. It is the corner furthest from the strobe switch.
#   3. Cables: both USB sockets of the controller and the 15 V input are on the right edge. Both camera connectors are on
#      the side edges at one height.
#   4. Strobe: the rev J strobe block, turned 180 degrees as one piece. The pulse current stays in the bottom 51 mm:
#      bank capacitors in the bottom corners, bus across the bottom, six strings rising from it, switched bus above
#      the links, MOSFET in the centre directly above that bus.
#   5. Flash limiter under the controller's flash and arm pins; its output runs down the centre to the gate driver.
#   6. Microphone on the left under the radar chain; headers a person uses in the centre.
#   7. The controller and the bank capacitors stay 10 mm or more from the radar module.
#   8. On the front, the area of each analog block and of the MOSFET carries only that block's own nets (route.py).
#
# Groups keep the arrangement they had in rev J. Each table below is in rev J coordinates; a transform puts the group
# in its place on this board. Every transform moves by a multiple of 0.1 mm, so a group keeps its place on the router's grid.
def S(x, y):                                   # strobe block: the rev J drawing turned 180 degrees
    return (W - x, H - y)

Y_CAM, X_CAM = 79.5, 8.85                      # camera connectors: centre line (both), contact row distance from each side edge
def T_cam(x, y):  return (x, y + (Y_CAM - 36.0))
def T_rad(x, y):  return (100.0 - x, 93.1 - y)           # radar module, amplifier, regulator: turned 180 degrees into the top-left corner
def T_adc(x, y):  return (108.5 - x, 111.3 - y)        # converter: turned 180 degrees, its I2S end up under the controller pins
def T_lim(x, y):  return (x + 32.7, y - 19.1)           # flash limiter: its inputs under the controller's flash pin
def T_mic(x, y):  return (x, y - 1.9)
Y_PD = 61.0                                   # centre line of the USB-C power receptacle on the right edge
def T_pd(x, y):   return (y, Y_PD - (x - 15.0))          # quarter turn: the rev J bottom edge becomes the right edge
def T_cmp(x, y):  return (x - 2.0, y - 34.0)

X_P1, Y_IN, Y_OUT = 44.12, 27.9, 2.5           # controller: pin 1 (antenna end), inner row, outer row
def pinx(n):                                   # x of socket pin n (1 = antenna end, 22 = USB end, 2.54 mm from the right edge)
    return X_P1 + (n - 1) * 2.54
G = {4: 4, 5: 5, 6: 6, 7: 7, 15: 8, 16: 9, 17: 10, 18: 11, 8: 12, 9: 15, 10: 16, 11: 17, 12: 18, 13: 19, 14: 20}   # GPIO -> inner row pin

COLS = [35.0, 41.0, 47.0, 53.0, 59.0, 65.0]   # (rev J frame) one emitter string per column, 6 mm apart, centred on the board
LINKS = ['JP1', 'JP2', 'JP3', 'JP4', 'JP9', 'JP10']   # the link of each string
LED_K = 1.3                               # cathode pad centre to the emitter centre (JNJ 3838 land pattern)
Y_BUS, Y_DA, Y_DB, Y_R, Y_LINK, Y_SW = 7.0, 12.5, 19.5, 27.0, 34.0, 38.5      # (rev J frame)
X_BUS0, X_BUS1 = 24.4, 75.6               # VBANK bus runs between the two bank capacitors
X_CLAMP = 69.6                            # VBANK branch to the clamp diode, beside the last string
X_COLL = 30.5                             # VBANK collector from the two charging resistors to the bus
X_Q, Y_QPIN = 50.0, 49.64                 # MOSFET: centre line, and the line of its gate and source pins
X_RAD, Y_RAD = 73.2, 66.2                 # (rev J frame) corner of the radar module; its pin row is 1.27 mm inside this edge

PITCH = {'r': 1.65, 'c': 1.55, 'c0805': 1.9, 'c1206': 2.95, 'r2512': 5.925, 'r1206': 2.925, 'sod123': 3.3, 'r0805': 1.825}
PADS = {}        # ref: [(pad selector, (x, y)), ...] on this board. A selector is a pad number, or '@NET'.
PLACE = {}       # ref: (x, y, rotation)


def two(ref, cx, cy, first, second, kind='r', vertical=False, into=None):
    """A two-pad part centred at (cx, cy): 'first' net on the left pad (or the top pad when vertical)."""
    d = PITCH[kind] / 2
    a, b = ((cx, cy - d), (cx, cy + d)) if vertical else ((cx - d, cy), (cx + d, cy))
    (PADS if into is None else into)[ref] = [('@' + first, a), ('@' + second, b)]


def take(table, T):
    """Put a group drawn in rev J coordinates on this board."""
    for ref, a in table.items():
        PADS[ref] = ('at', T(*a[1])) if a[0] == 'at' else [(s, T(*p)) for s, p in a]


T_MIC = {
    'MK1':  [('1', (9.485, 60.28)), ('3', (7.555, 61.33))],
    'U11':  [('1', (14.01, 61.498)), ('4', (15.91, 59.222))],
    'JP5':  [('1', (15.925, 57.5)), ('2', (14.275, 57.5))],
    'J9':   [('1', (15.8, 54.9)), ('3', (20.88, 54.9))],
    'J6':   [('1', (5, 55)), ('3', (5, 60.08))],
    'U9':   [('1', (28.025, 54.095)), ('5', (32.975, 57.905))],
    'RV1':  [('1', (28.7, 48)), ('2', (31.95, 49))],
    'C73':  [('1', (29.725, 52.3)), ('2', (31.275, 52.3))],
    'TP15': ('at', (26.5, 61.6)),
    'TP16': ('at', (32.9, 63.1)),
    'C74':  [('1', (10.925, 61.81)), ('2', (12.475, 61.81))],
    'C75':  [('1', (9.375, 63.2)), ('2', (7.825, 63.2))],
    'C76':  [('1', (10.925, 60.28)), ('2', (12.475, 60.28))],
    'C77':  [('1', (20.52, 61.135)), ('2', (20.52, 59.585))],
    'C78':  [('1', (12.475, 58.75)), ('2', (10.925, 58.75))],
    'C79':  [('1', (17.215, 63.22)), ('2', (18.765, 63.22))],
    'C80':  [('1', (18.99, 59.585)), ('2', (18.99, 61.135))],
    'R77':  [('1', (12.625, 63.34)), ('2', (10.975, 63.34))],
    'R79':  [('1', (23.58, 60.175)), ('2', (23.58, 61.825))],
    'R82':  [('1', (21.845, 63.22)), ('2', (20.195, 63.22))],
    'R83':  [('1', (17.46, 59.535)), ('2', (17.46, 61.185))],
    'R84':  [('1', (22.05, 59.535)), ('2', (22.05, 61.185))],
    'R85':  [('1', (18.955, 57.5)), ('2', (17.305, 57.5))],
    'R86':  [('1', (21.985, 57.5)), ('2', (20.335, 57.5))],
    'R87':  [('1', (15.785, 63.22)), ('2', (14.135, 63.22))],
    'R70':  [('1', (23.375, 52.6)), ('2', (25.025, 52.6))],
    'R71':  [('1', (23.375, 50.2)), ('2', (25.025, 50.2))],
    'R72':  [('1', (23.375, 55)), ('2', (25.025, 55))],
    'R73':  [('1', (35.775, 50.2)), ('2', (37.425, 50.2))],
    'R74':  [('1', (35.775, 55)), ('2', (37.425, 55))],
    'R75':  [('1', (35.775, 52.6)), ('2', (37.425, 52.6))],
    'R76':  [('1', (29.675, 60.4)), ('2', (31.325, 60.4))],
    'C70':  [('1', (23.425, 57.4)), ('2', (24.975, 57.4))],
    'C71':  [('1', (35.825, 57.4)), ('2', (37.375, 57.4))],
    'C72':  [('1', (35.825, 59.8)), ('2', (37.375, 59.8))],
}
T_LIM = {
    'U2':   [('1', (43.5, 54.8)), ('5', (46.6, 56.3))],
    'C31':  [('1', (44.275, 52.8)), ('2', (45.825, 52.8))],
    'U3':   [('1', (52.062, 58.05)), ('4', (54.338, 59.95))],
    'C32':  [('1', (52.425, 61.8)), ('2', (53.975, 61.8))],
    'U4':   [('1', (56.463, 59.95)), ('4', (58.738, 61.85))],
    'C33':  [('1', (56.825, 57.8)), ('2', (58.375, 57.8))],
    'U5':   [('1', (44.5, 61.8)), ('5', (47.6, 63.3))],
    'C35':  [('1', (41.225, 65.1)), ('2', (42.775, 65.1))],
    'R32':  [('1', (40.075, 57.7)), ('2', (41.725, 57.7))],
    'R36':  [('1', (46.85, 67.1)), ('2', (45.2, 67.1))],          # rev K: the ARMED lamp is at the corner of the group, its name beside it
    'D5':   [('1', (43.288, 67.1)), ('2', (41.712, 67.1))],
    'R30':  [('1', (40.075, 55.4)), ('2', (41.725, 55.4))],
    'R31':  [('1', (41.3, 53.1)), ('2', (39.65, 53.1))],
    'R33':  [('1', (49.2, 53.65)), ('2', (49.2, 55.3))],
    'C30':  [('1', (51.2, 55.3)), ('2', (52.75, 55.3))],
    'R35':  [('1', (50.2, 60.65)), ('2', (50.2, 62.3))],
    'C34':  [('1', (50.2, 64.2)), ('2', (50.2, 65.75))],
}
T_AMP = {
    'U12':  [('1', (69.425, 53.495)), ('5', (74.375, 57.305))],
    'C90':  [('1', (74.075, 51.8)), ('2', (72.525, 51.8))],
    'R89':  [('1', (67.3, 53.325)), ('2', (67.3, 54.975))],
    'C82':  [('1', (65.7, 53.375)), ('2', (65.7, 54.925))],
    'R90':  [('1', (64.1, 54.975)), ('2', (64.1, 56.625))],
    'C83':  [('1', (64.1, 58.6)), ('2', (62.2, 58.6))],
    'C81':  [('1', (67.3, 58.575)), ('2', (67.3, 57.025))],
    'R88':  [('1', (65.7, 58.625)), ('2', (65.7, 56.975))],
    'R91':  [('1', (67.325, 51.6)), ('2', (65.675, 51.6))],
    'C84':  [('1', (64.075, 51.6)), ('2', (62.525, 51.6))],
    'R93':  [('1', (76.5, 54.575)), ('2', (76.5, 56.225))],
    'C86':  [('1', (78.1, 54.625)), ('2', (78.1, 56.175))],
    'R94':  [('1', (79.7, 56.225)), ('2', (79.7, 57.875))],
    'C87':  [('1', (79.7, 59.8)), ('2', (81.6, 59.8))],
    'C85':  [('1', (76.5, 59.775)), ('2', (76.5, 58.225))],
    'R92':  [('1', (78.1, 59.825)), ('2', (78.1, 58.175))],
    'R95':  [('1', (76.475, 52.8)), ('2', (78.125, 52.8))],
    'C88':  [('1', (78.075, 51.2)), ('2', (76.525, 51.2))],
    'R96':  [('1', (71.225, 60)), ('2', (69.575, 60))],
    'R97':  [('1', (68.125, 61.7)), ('2', (66.475, 61.7))],
    'C89':  [('1', (69.575, 61.7)), ('2', (71.125, 61.7))],
}
T_ADC = {
    'U13':  [('1', (48.537, 71.15)), ('8', (54.262, 75.05))],
    'JP6':  [('1', (56.875, 75.8)), ('2', (58.525, 75.8))],
    'C93':  [('1', (46.175, 69.6)), ('2', (44.625, 69.6))],
    'C94':  [('1', (42.65, 69.35)), ('2', (40.75, 69.35))],
    'C95':  [('1', (46.175, 71.6)), ('2', (44.625, 71.6))],
    'C96':  [('1', (42.65, 71.6)), ('2', (40.75, 71.6))],
    'C97':  [('1', (46.175, 73.2)), ('2', (44.625, 73.2))],
    'C98':  [('1', (42.65, 73.65)), ('2', (40.75, 73.65))],
}
T_REG = {
    'U14':  [('1', (88.56, 54.12)), ('3', (88.56, 58.68))],
    'R98':  [('1', (95.062, 50.6)), ('2', (89.137, 50.6))],
    'C99':  [('1', (84.7, 52.925)), ('2', (84.7, 55.875))],
    'C100': [('1', (85.875, 50.2)), ('2', (84.325, 50.2))],
    'C101': [('1', (88.65, 61.6)), ('2', (90.55, 61.6))],
    'C102': [('1', (92.725, 61.5)), ('2', (94.275, 61.5))],
}
T_PD = {
    'J1':   [('A1', (11.8, 92.645)), ('A12', (18.2, 92.645))],
    'U10':  [('1', (17.75, 82.338)), ('6', (13.75, 87.662))],
    'C10':  [('1', (11.2, 88.625)), ('2', (11.2, 90.175))],
    'R6':   [('1', (21.025, 90.4)), ('2', (19.375, 90.4))],
    'R7':   [('1', (19.675, 88.5)), ('2', (21.325, 88.5))],
    'C9':   [('1', (19.725, 84.8)), ('2', (21.275, 84.8))],
    'R5':   [('1', (22.925, 82.3)), ('2', (20, 82.3))],
    'F1':   [('1', (12.862, 78.9)), ('2', (17.137, 78.9))],
    'C1':   [('1', (5.5, 81.487)), ('2', (5.5, 84.438))],
    'C2':   [('1', (8.3, 82.225)), ('2', (8.3, 83.775))],
    'R1':   [('1', (20.7, 79.225)), ('2', (20.7, 77.575))],
    'D6':   [('1', (20.7, 75.55)), ('2', (20.7, 72.25))],
    'D3':   [('1', (20.7, 68.713)), ('2', (20.7, 70.288))],
    'D1':   [('1', (10, 74.7)), ('2', (14, 74.7))],
    'D2':   [('1', (10, 70.3)), ('2', (14, 70.3))],
    'JP7':  [('1', (10.8, 80.925)), ('2', (10.8, 79.275))],
}
T_CAMA = {
    'U6':   [('1', (17.138, 34.95)), ('4', (14.862, 33.05))],
    'C50':  [('1', (15.225, 31)), ('2', (16.775, 31))],
    'R51':  [('1', (12.975, 37.6)), ('2', (14.625, 37.6))],
    'R53':  [('1', (15.175, 40)), ('2', (16.825, 40))],
    'R109': [('1', (23.175, 34)), ('2', (24.825, 34))],
    'R111': [('1', (23.175, 36)), ('2', (24.825, 36))],
    'TP12': ('at', (20, 35.5)),
}
T_CAMB = {
    'U7':   [('1', (82.563, 32.85)), ('4', (84.837, 34.75))],
    'C51':  [('1', (82.925, 31)), ('2', (84.475, 31))],
    'R52':  [('1', (82.375, 36.8)), ('2', (84.025, 36.8))],
    'R55':  [('1', (82.375, 39.2)), ('2', (84.025, 39.2))],
    'R110': [('1', (85.975, 37)), ('2', (87.625, 37))],
    'R112': [('1', (87.625, 39.2)), ('2', (85.975, 39.2))],
    'TP22': ('at', (80, 34.8)),
}

# ---------------------------------------------------------------- strobe block (rev J frame): bank, strings, clamp, switch, driver
J = {}
J['C3'] = [('@/VBANK', (X_BUS0, Y_BUS)), ('@GND', (X_BUS0 - 8.4, Y_BUS))]
J['C4'] = [('@/VBANK', (X_BUS1, Y_BUS)), ('@GND', (X_BUS1 + 8.4, Y_BUS))]
J['R2'] = [('@/VBANK', (26.9625, 15.5)), ('@+15V', (21.0375, 15.5))]
J['R3'] = [('@/VBANK', (26.9625, 20.5)), ('@+15V', (21.0375, 20.5))]
two('R4', 26.1375, 24.3, 'GND', '/VBANK', into=J)                     # bleed resistor, beside R3's VBANK pad
two('R103', X_COLL, 23.6, '/VBANK', '/VBANK_SNS', 'r', vertical=True, into=J)   # top of the bank voltage divider
J['D4'] = [('@/VBANK', (X_CLAMP, 28.0)), ('@/SW', (X_CLAMP, 32.0))]
for i, x in enumerate((COLS[0], COLS[1], COLS[4], COLS[5])):          # bus capacitors, at the outer strings
    J['C%d' % (5 + i)] = [('@/VBANK', (x, Y_BUS)), ('@GND', (x, Y_BUS - 2.96))]
for k, x in enumerate(COLS):
    n = k + 1
    J['D%d' % (10 + 2 * k)] = [('1', (x, Y_DA + LED_K)), ('@/VBANK', (x, Y_DA))]
    J['D%d' % (11 + 2 * k)] = [('1', (x, Y_DB + LED_K)), ('@/STR%d_M' % n, (x, Y_DB))]
    J['R%d' % (10 + k)] = [('@/STR%d_K' % n, (x, Y_R - 2.9625)), ('@/STR%d_R' % n, (x, Y_R + 2.9625))]
    J[LINKS[k]] = [('@/STR%d_R' % n, (x, Y_LINK - 1.4625)), ('@/SW', (x, Y_LINK + 1.4625))]
# MOSFET with its tab against the switched bus: gate and source pins on the far side
J['Q1'] = [('@/GATE_Q', (X_Q - 2.28, Y_QPIN)), ('@/ISENSE', (X_Q + 2.28, Y_QPIN))]
J['R23'] = [('@/ISENSE', (55.54, 48.0)), ('@GND', (61.465, 48.0))]            # sense resistor, beside the source pin
two('R24', 56.6, 41.9, '/SW', '/SNUB', 'r0805', into=J)               # snubber, beside the tab
two('C22', 60.0, 41.9, '/SNUB', 'GND', 'c', into=J)
# driver beside the MOSFET, outputs facing it; decoupling at its supply pin; input parts on its far side
J['U1'] = [('1', (42.24, 44.95)), ('4', (39.96, 43.05))]
two('R21', 44.95, 42.9, 'Net-(U1-OUTL)', '/GATE_Q', into=J)
two('R20', 44.95, 44.6, 'Net-(U1-OUTH)', '/GATE_Q', into=J)
two('R22', 44.0, 48.4, 'GND', '/GATE_Q', into=J)
two('C21', 41.1, 46.7, 'GND', '/DRV_VDD', 'c', into=J)
two('C20', 37.2, 46.7, 'GND', '/DRV_VDD', 'c0805', into=J)
two('C103', 37.4, 44.9, '/GATE_LOGIC', '/GATE_DRV', 'c', into=J)
two('R34', 37.4, 43.2, 'GND', '/GATE_DRV', into=J)
two('D7', 30.5, 38.2, 'GND', '/DRV_VDD', 'sod123', into=J)             # supply clamp and its dropper, clear of the 15 V input
two('R101', 30.5, 40.7, '+15V', '/DRV_VDD', 'r1206', into=J)
take(J, S)
for ref, (x, y) in {'TP1': (X_COLL, 10.8), 'TP2': (44.6, 40.8), 'TP3': (56.0, 44.3), 'TP4': (59.6, 44.3), 'TP24': (63.6, 43.4),
                    'TH1': (10.5, 10.5), 'TH2': (90.5, 9.6), 'H3': (96.0, 4.0), 'H4': (4.0, 4.0), 'TP23': (88.0, 45.2)}.items():
    PLACE[ref] = S(x, y) + (0,)        # VBANK, GATE_Q, SW, ISENSE, ground posts, tooling holes, bottom mounting holes

# ---------------------------------------------------------------- cameras: mirrored about the centre line, same height
CAM = {'J4': [('1', (X_CAM, 33.0)), ('4', (X_CAM, 39.0))], 'J5': [('1', (W - X_CAM, 39.0)), ('4', (W - X_CAM, 33.0))]}
CAM.update(T_CAMA); CAM.update(T_CAMB)
take(CAM, T_cam)

# ---------------------------------------------------------------- side radar: module, amplifier, regulator (top-left corner)
RAD = {'A1': [('1', (X_RAD + 7.42, Y_RAD + 1.27)), ('5', (X_RAD + 17.58, Y_RAD + 1.27))]}
two('C92', 84.6, 63.85, '/RAD_5V', 'GND', 'c', into=RAD)             # at the supply pin, between the regulator and the module
two('C91', 88.0, 63.85, '/RAD_5V', 'GND', 'c0805', into=RAD)
RAD.update(T_AMP); RAD.update(T_REG)
take(RAD, T_rad)
# test points: each beside the pad it probes, so its track does not cross the two input tracks from the module
PLACE.update({'TP18': (4.2, 29.3, 0), 'TP19': (19.2, 38.9, 0), 'TP20': (40.3, 37.0, 0)})   # RAD_5V, amplifier outputs I and Q
take(T_ADC, T_adc)
take(T_MIC, T_mic)
take(T_LIM, T_lim)
take(T_PD, T_pd)

# ---------------------------------------------------------------- controller sockets and the parts at its pins
PADS['J2'] = [('1', (pinx(1), Y_IN)), ('22', (pinx(22), Y_IN))]      # inner row: every signal
PADS['J3'] = [('1', (pinx(1), Y_OUT)), ('22', (pinx(22), Y_OUT))]    # outer row: ground only
two('C41', pinx(1) + 1.27, 21.9, '+3V3', 'GND', 'c')                 # supply decoupling, between the rows at the supply pins (the pin names are printed between these parts and the socket)
two('C40', pinx(1) + 1.27, 19.8, '+3V3', 'GND', 'c0805')
two('C42', pinx(21) + 1.27, 21.9, '+5V', 'GND', 'c0805')
two('R104', pinx(G[10]), 21.0, 'GND', '/VBANK_SNS', 'r', vertical=True)        # bottom of the bank voltage divider, at the ADC pin
two('C104', pinx(G[10]) + 1.7, 21.0, 'GND', '/VBANK_SNS', 'c', vertical=True)
PADS['J8'] = [('1', (pinx(1), 32.5)), ('6', (pinx(6), 32.5))]        # RADAR (external converter): each pin under its controller pin
two('R100', pinx(G[7]) + 0.1, 32.0, '/MCLK_MCU', '/I2S_MCLK', 'r', vertical=True)    # converter clock series resistor, under the clock pin
two('R50', pinx(G[17]) - 0.825, 31.2, 'GND', '/FSIN_CMD')            # camera trigger pull-down, at the controller pin
two('R102', pinx(G[9]) + 0.825, 31.2, '/ARM_MCU', '/ARM')            # ARM series resistor, at the controller pin
PADS['J12'] = [('1', (pinx(17), 32.5)), ('6', (pinx(22), 32.5))]     # DEBUG: pins 2 to 4 under GPIO12 to 14
PADS['J10'] = [('1', (91.9, 50.3)), ('3', (96.98, 50.3))]            # SAFE, at the end of the test point row
# flash limiter test points in a row under the limiter, then ARM and +15V
PLACE.update({'TP7': (74.0, 50.4, 0), 'TP8': (76.9, 50.4, 0), 'TP9': (79.8, 50.4, 0), 'TP10': (82.7, 50.4, 0),
              'TP11': (85.6, 50.4, 0), 'TP17': (88.5, 50.4, 0)})

# ---------------------------------------------------------------- centre: camera strobe comparator, gate and sync connectors
CMP = {'U8': [('1', (63.825, 83.295)), ('5', (68.775, 87.105))]}
two('R57', 64.5, 79.9, '+3V3', '/STB_REF', into=CMP)                 # threshold divider
two('R58', 67.8, 79.9, '/STB_REF', 'GND', into=CMP)
two('C52', 63.9, 81.6, 'GND', '/STB_REF', 'c', into=CMP)
two('C53', 68.4, 81.6, 'GND', '+5V', 'c', into=CMP)                  # supply decoupling, at pin 8
two('R54', 64.3, 88.8, '/STROBE_A', '/STB_A_IN', into=CMP)           # input series resistors
two('R56', 68.3, 88.8, '/STB_B_IN', '/STROBE_B', into=CMP)
two('R59', 64.3, 90.6, '/STB_A', '+3V3', into=CMP)                   # output pull-ups
two('R60', 68.3, 90.6, '/STB_B', '+3V3', into=CMP)
take(CMP, T_cmp)
PLACE.update({'TP13': (59.0, 46.6, 0), 'TP14': (59.0, 49.6, 0)})     # STB_A, STB_B
PADS['J7'] = [('1', (41.5, 44.2)), ('3', (41.5, 49.28))]             # GATE
two('R80', 44.6, 48.5, '/GATE_RAW', '/GATE_IN', 'r', vertical=True)
two('R81', 46.3, 48.5, '+3V3', '/GATE_IN', 'r', vertical=True)
# sync output: the buffer and its series resistor sit on the path of the gate signal from the limiter to the driver
PADS['J13'] = [('1', (48.0, 54.5)), ('4', (42.0, 54.5))]
PADS['U15'] = [('1', (57.14, 53.95)), ('4', (54.86, 52.05))]
two('R107', 52.1, 52.05, '/SYNC_OUT', '/SYNC_DRV')
two('R108', 51.6, 50.2, '/SYNC_OUT', 'GND')
two('C105', 54.3, 55.9, '+5V', 'GND', 'c')
two('JP8', 43.0, 57.6, '/SYNC_5V', '+5V')

# ---------------------------------------------------------------- ground posts, tooling hole, top mounting holes
PLACE.update({'TP5': (39.9, 32.6, 0), 'TP6': (76.0, 70.5, 0), 'TP25': (47.0, 44.8, 0), 'TP26': (58.0, 57.4, 0),
              'TH3': (31.85, 12.5, 0), 'H1': (31.85, 5.0, 0), 'H2': (96.2, 41.9, 0)})

HAND_TRACKS = []
HAND_VIAS = []
for T, tracks, vias in (
        (T_mic, [('GND', (12.475, 61.81), (13.38, 61.81), 0.25), ('GND', (14.58, 64.98), (14.58, 66.6), 0.25),
                 ('GND', (14.96, 64.6), (14.58, 64.98), 0.25), ('GND', (13.38, 64.6), (14.96, 64.6), 0.25),
                 ('GND', (14.96, 61.498), (14.96, 64.6), 0.25), ('GND', (13.38, 61.81), (13.38, 64.6), 0.25)],
         [('GND', 14.58, 66.3, 0.6, 0.3)]),
        (T_adc, [('/RAD_5V', (46.175, 70.6), (46.175, 71.6), 0.4), ('/RAD_5V', (42.65, 71.6), (42.65, 70.6), 0.4),
                 ('/RAD_5V', (42.65, 70.6), (46.175, 70.6), 0.4)], []),
        (T_pd, [('/CC1', (13.75, 92.645), (13.75, 87.662), 0.25), ('/CC2', (16.75, 91.3), (14.75, 89.3), 0.25),
                ('/CC2', (16.75, 92.645), (16.75, 91.3), 0.25), ('/CC2', (14.75, 89.3), (14.75, 87.662), 0.25)],
         [('GND', 14.85, 85, 0.6, 0.3), ('GND', 16.65, 85, 0.6, 0.3)])):
    HAND_TRACKS += [(net, T(*a), T(*b), w) for net, a, b, w in tracks]
    HAND_VIAS += [(net,) + T(x, y) + (dia, drill) for net, x, y, dia, drill in vias]


class Builder:
    def __init__(self, netlist, projdir, template):
        self.comps, self.pins = read_netlist(netlist)
        self.projdir = projdir
        self.board = pcbnew.LoadBoard(template)
        self.board.SetCopperLayerCount(4)          # rev G: front, ground plane, ground plane, back
        self.board.GetDesignSettings().SetBoardThickness(pcbnew.FromMM(1.6))
        self.nets = {}
        self.fps = {}

    def net(self, name):
        if name not in self.nets:
            ni = pcbnew.NETINFO_ITEM(self.board, name)
            self.board.Add(ni)
            self.nets[name] = ni
        return self.nets[name]

    def load(self, ref):
        c = self.comps[ref]
        lib, name = c['fp'].split(':')
        path = os.path.join(self.projdir, lib + '.pretty') if lib == 'GolfSim' else os.path.join(STD, lib + '.pretty')
        fp = pcbnew.FootprintLoad(path, name)
        fp.SetFPID(pcbnew.LIB_ID(lib, name))
        fp.SetReference(ref)
        fp.SetValue(c['value'])
        fp.SetPath(pcbnew.KIID_PATH('/' + c['uuid']))
        self.board.Add(fp)
        for pad in fp.Pads():
            nm = self.pins.get((ref, pad.GetNumber()))
            if nm:
                pad.SetNet(self.net(nm))
        self.fps[ref] = fp
        return fp

    def sel(self, fp, s, near=None):
        pads = [p for p in fp.Pads() if (p.GetNetname() == s[1:] if s.startswith('@') else p.GetNumber() == s)]
        if not pads:
            raise KeyError('%s has no pad %s' % (fp.GetReference(), s))
        return pads

    def place_xy(self, ref, x, y, rot, side):
        fp = self.load(ref)
        fp.SetPosition(P(x, y))
        if side == 'B':
            fp.Flip(P(x, y), False)
        fp.SetOrientationDegrees(rot)

    def place_pads(self, ref, side, anchors):
        """Find the rotation and position that put the named pads on their targets."""
        fp = self.load(ref)
        fp.SetPosition(P(0, 0))
        if side == 'B':
            fp.Flip(P(0, 0), False)
        best = None
        for rot in (0, 90, 180, 270):
            fp.SetOrientationDegrees(rot)
            fp.SetPosition(P(0, 0))
            # try every candidate pad for the first anchor (several pads can share a number or a net)
            for p0 in self.sel(fp, anchors[0][0]):
                dx = MM(OX + anchors[0][1][0]) - p0.GetPosition().x
                dy = MM(OY + anchors[0][1][1]) - p0.GetPosition().y
                err = 0
                for s, (tx, ty) in anchors[1:]:
                    err += min(abs(p.GetPosition().x + dx - MM(OX + tx)) + abs(p.GetPosition().y + dy - MM(OY + ty))
                               for p in self.sel(fp, s))
                if best is None or err < best[0]:
                    best = (err, rot, dx, dy)
        err, rot, dx, dy = best
        if err > MM(0.3):
            raise ValueError('%s: cannot satisfy pad anchors (error %.3f mm)' % (ref, pcbnew.ToMM(err)))
        fp.SetOrientationDegrees(rot)
        fp.SetPosition(pcbnew.VECTOR2I(MM(OX) + dx, MM(OY) + dy))
        if err > MM(0.02) and len(anchors) == 2:
            # the anchors were a little further apart or closer than the pads: split the difference
            s2, (tx, ty) = anchors[1]
            p = min(self.sel(fp, s2), key=lambda q: abs(q.GetPosition().x - MM(OX + tx)) + abs(q.GetPosition().y - MM(OY + ty)))
            ex, ey = MM(OX + tx) - p.GetPosition().x, MM(OY + ty) - p.GetPosition().y
            fp.SetPosition(pcbnew.VECTOR2I(MM(OX) + dx + ex // 2, MM(OY) + dy + ey // 2))

    # ------------------------------------------------------------ copper
    def track(self, net, pts, w, layer=pcbnew.F_Cu, lock=True):
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            t = pcbnew.PCB_TRACK(self.board)
            t.SetStart(P(x1, y1)); t.SetEnd(P(x2, y2)); t.SetWidth(MM(w)); t.SetLayer(layer)
            t.SetNet(self.net(net)); t.SetLocked(lock)
            self.board.Add(t)

    def via(self, net, x, y, dia=0.8, drill=0.4):
        v = pcbnew.PCB_VIA(self.board)
        v.SetPosition(P(x, y)); v.SetWidth(MM(dia)); v.SetDrill(MM(drill))
        v.SetViaType(pcbnew.VIATYPE_THROUGH); v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        v.SetNet(self.net(net)); v.SetLocked(True)
        self.board.Add(v)

    def padpos(self, ref, s):
        out = []
        for p in self.sel(self.fps[ref], s):
            out.append((pcbnew.ToMM(p.GetPosition().x) - OX, pcbnew.ToMM(p.GetPosition().y) - OY))
        return out

    def led_copper(self, ref, anode_net):
        """Join the outer anode pad to the centre (thermal) pad, both pad 2. Pads are horizontal strips."""
        ks = self.jpad(ref, '1')[0]
        an = sorted(self.jpad(ref, '2'), key=lambda q: abs(q[1] - ks[1]))   # centre first, outer second
        centre, outer = an[0], an[1]
        for o in (-0.9, 0.0, 0.9):
            self.jtrack(anode_net, [(outer[0] + o, outer[1]), (centre[0] + o, centre[1])], 0.6)
        return ks, centre, outer

    def fan(self, net, k, to):
        """Three thin tracks down out of a cathode pad that meet at one point, then a wide track onward."""
        m = (k[0], k[1] + 1.6)
        self.jtrack(net, [k, m], 0.5)
        for o in (-0.9, 0.9):
            self.jtrack(net, [(k[0] + o, k[1]), (k[0] + o, k[1] + 0.7), m], 0.5)
        self.jtrack(net, [m, to], 1.5)

    def gnd_vias(self, start, spots, w=0.8):
        for (sx, sy), (x, y) in spots:
            self.jtrack('GND', [(sx, sy), (x, y)], w)
            self.jvia('GND', x, y)

    # The strobe copper below is written in the rev J frame; these three put it on this board.
    def jpad(self, ref, s):
        return [S(*q) for q in self.padpos(ref, s)]

    def jtrack(self, net, pts, w, **kw):
        self.track(net, [S(*q) for q in pts], w, **kw)

    def jvia(self, net, x, y):
        self.via(net, *S(x, y))

    def power_loop(self):
        # VBANK: one bus across the top between the bank capacitors, a drop to each string
        self.jtrack('/VBANK', [(X_BUS0, Y_BUS), (X_BUS1, Y_BUS)], 2.5)
        self.jtrack('/VBANK', [(X_CLAMP, Y_BUS), self.jpad('D4', '@/VBANK')[0]], 1.5)
        # charging resistors: one collector up to the bus; the divider hangs on its end, the bleed resistor under R3
        for ref in ('R2', 'R3'):
            x, y = self.jpad(ref, '@/VBANK')[0]
            self.jtrack('/VBANK', [(x, y), (X_COLL, y)], 1.0)
        self.jtrack('/VBANK', [(X_COLL, Y_BUS), self.jpad('R103', '@/VBANK')[0]], 1.0)
        self.jtrack('/VBANK', [self.jpad('R3', '@/VBANK')[0], self.jpad('R4', '@/VBANK')[0]], 0.5)
        for k, x in enumerate(COLS):
            n = k + 1
            da, db, r, jp = 'D%d' % (10 + 2 * k), 'D%d' % (11 + 2 * k), 'R%d' % (10 + k), LINKS[k]
            ka, ca, oa = self.led_copper(da, '/VBANK')
            self.jtrack('/VBANK', [(x, Y_BUS), oa], 2.0)
            kb, cb, ob = self.led_copper(db, '/STR%d_M' % n)
            self.fan('/STR%d_M' % n, ka, ob)
            self.fan('/STR%d_K' % n, kb, self.jpad(r, '@/STR%d_K' % n)[0])
            self.jtrack('/STR%d_R' % n, [self.jpad(r, '@/STR%d_R' % n)[0], self.jpad(jp, '@/STR%d_R' % n)[0]], 1.5)
            self.jtrack('/SW', [self.jpad(jp, '@/SW')[0], (x, Y_SW)], 1.5)
        # SW: one bus under the links; the clamp diode drops onto its right end; the MOSFET tab hangs under its middle
        self.jtrack('/SW', [(COLS[0], Y_SW), (X_CLAMP, Y_SW)], 2.5)
        self.jtrack('/SW', [self.jpad('D4', '@/SW')[0], (X_CLAMP, Y_SW)], 1.5)
        tab = self.jpad('Q1', '@/SW')
        ty = sum(q[1] for q in tab) / len(tab)
        for dx in (-1.6, 1.6):
            self.jtrack('/SW', [(X_Q + dx, Y_SW), (X_Q + dx, ty)], 2.5)
        # ISENSE: MOSFET source straight across to the sense resistor
        sx, sy = self.jpad('Q1', '@/ISENSE')[0]
        rx, ry = self.jpad('R23', '@/ISENSE')[0]
        self.jtrack('/ISENSE', [(sx, 49.1), (rx, 49.1)], 1.0)
        # ground returns straight into the planes: sense resistor, bank capacitors, bus capacitors
        gx, gy = self.jpad('R23', '@GND')[0]
        self.gnd_vias(None, [((gx, gy + dy), (gx + 1.85, gy + dy)) for dy in (-1.1, 0.0, 1.1)])
        gx, gy = self.jpad('C3', '@GND')[0]
        self.gnd_vias(None, [((gx, gy - 1.0), (gx - 3.3, gy - 1.0)), ((gx, gy + 1.0), (gx - 3.3, gy + 1.0)),
                             ((gx - 1.2, gy), (gx - 1.2, gy + 3.0)), ((gx + 1.0, gy), (gx + 1.0, gy + 3.0))])
        gx, gy = self.jpad('C4', '@GND')[0]
        self.gnd_vias(None, [((gx, gy - 1.0), (gx + 3.3, gy - 1.0)), ((gx, gy + 1.0), (gx + 3.3, gy + 1.0)),
                             ((gx + 1.2, gy), (gx + 1.2, gy + 3.0)), ((gx - 1.0, gy), (gx - 1.0, gy + 3.0))])
        for ref in ('C5', 'C6', 'C7', 'C8'):
            gx, gy = self.jpad(ref, '@GND')[0]
            self.gnd_vias(None, [((gx, gy), (gx + 1.75, gy))])
        # gate drive: from the two gate resistors straight down the left side of the MOSFET to its gate pin, no vias
        g = self.jpad('Q1', '@/GATE_Q')[0]
        r21, r20, r22 = (self.jpad(r, '@/GATE_Q')[0] for r in ('R21', 'R20', 'R22'))
        self.jtrack('/GATE_Q', [r21, r20, (r20[0], g[1]), g], 0.5)
        self.jtrack('/GATE_Q', [r22, (r20[0], r22[1])], 0.5)
        tp = self.jpad('TP2', '1')[0]
        self.jtrack('/GATE_Q', [tp, (r21[0], tp[1] + (r21[0] - tp[0])), r21], 0.4)
        # radar module supply: from the capacitor beside the regulator to the module's supply pin on the back,
        # under the two input tracks that run across the front here
        c = self.padpos('C92', '@/RAD_5V')[0]
        pin = self.padpos('A1', '@/RAD_5V')[0]
        vx = c[0] + (1.25 if pin[0] > c[0] else -1.25)
        self.track('/RAD_5V', [c, (vx, c[1])], 0.4)
        self.via('/RAD_5V', vx, c[1], 0.6, 0.3)
        sy = 1 if pin[1] > c[1] else -1
        self.track('/RAD_5V', [(vx, c[1]), (pin[0], c[1] + sy * abs(pin[0] - vx)), pin], 0.5, layer=pcbnew.B_Cu)
        # the amplifier's bias divider sits between the two input tracks: its supply also crosses under them on the back
        # and comes up beside the divider, so no routed track has to cross an input track on the front
        r96 = self.padpos('R96', '@/RAD_5V')[0]
        bx = r96[0] - 1.4
        self.track('/RAD_5V', [(vx, c[1]), (bx, c[1])], 0.5, layer=pcbnew.B_Cu)
        self.via('/RAD_5V', bx, c[1], 0.6, 0.3)
        self.track('/RAD_5V', [(bx, c[1]), (bx, r96[1]), r96], 0.4)
        # Copper that travels with a group (see HAND_TRACKS): the USB-C configuration channel tracks (contacts too
        # fine for the router's grid), the converter's 5 V link, the microphone amplifier's fenced-in ground pin,
        # and the two ground vias under the PD controller's exposed pad.
        for net, a, b, w in HAND_TRACKS:
            self.track(net, [a, b], w)
        for net, x, y, dia, drill in HAND_VIAS:
            self.via(net, x, y, dia, drill)

    def outline(self):
        pts = [(0, 0), (W, 0), (W, H), (0, H), (0, 0)]
        for a, b in zip(pts, pts[1:]):
            s = pcbnew.PCB_SHAPE(self.board)
            s.SetShape(pcbnew.SHAPE_T_SEGMENT); s.SetStart(P(*a)); s.SetEnd(P(*b))
            s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(MM(0.1))
            self.board.Add(s)

    def text(self, s, x, y, size=1.0, layer=pcbnew.F_SilkS):
        t = pcbnew.PCB_TEXT(self.board)
        t.SetText(s); t.SetPosition(P(x, y)); t.SetLayer(layer)
        t.SetTextSize(pcbnew.VECTOR2I(MM(size), MM(size))); t.SetTextThickness(MM(size * 0.15))
        if layer == pcbnew.B_SilkS:
            t.SetMirrored(True)
        self.board.Add(t)

    def build(self):
        for ref, (x, y, rot) in PLACE.items():
            self.place_xy(ref, x, y, rot, 'F')
        for ref, anchors in PADS.items():
            if anchors[0] == 'at':
                self.place_xy(ref, anchors[1][0], anchors[1][1], 0, 'F')
            else:
                self.place_pads(ref, 'F', anchors)
        # the camera connectors must open toward the board edge: their mounting pads sit at the opening
        for ref, outward in (('J4', -1), ('J5', 1)):
            mp = self.padpos(ref, 'MP')[0][0]
            sig = self.padpos(ref, '1')[0][0]
            if (mp - sig) * outward < 0:
                raise SystemExit('%s faces inward: swap its pad 1 and pad 4 anchors' % ref)
        missing = sorted(set(self.comps) - set(self.fps))
        if missing:
            raise SystemExit('not placed: ' + ' '.join(missing))
        # small reference text, and net names beside the test points
        for ref, fp in self.fps.items():
            r = fp.Reference()
            r.SetTextSize(pcbnew.VECTOR2I(MM(0.8), MM(0.8))); r.SetTextThickness(MM(0.12))
            fp.Value().SetVisible(False)
        self.outline()
        self.power_loop()
        return self.board


if __name__ == '__main__':
    netlist, projdir, out = sys.argv[1:4]
    b = Builder(netlist, projdir, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'empty.kicad_pcb'))
    board = b.build()
    pcbnew.SaveBoard(out, board)
    print('footprints', len(b.fps), 'nets', len(b.nets), 'tracks', len(board.GetTracks()))

