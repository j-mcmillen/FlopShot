#!/usr/bin/env python3
"""Build the timing-strobe-board PCB (rev J): footprints from the netlist, placement,
outline, and the hand-drawn copper for the strobe current loop.
Usage: python3 pcbgen.py <netlist> <project_dir> <out.kicad_pcb>
The project directory is where GolfSim.pretty lives. empty.kicad_pcb beside this script is the blank board it starts from.
All coordinates below are millimetres from the board's top-left corner, front view."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from sexp import parse

OX, OY = 100.0, 100.0          # board origin on the KiCad page
W, H = 100.0, 100.0            # board size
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


# ================================================================= floorplan (rev J, placed again from the start)
# Rules the floorplan follows:
#   1. Cables: both camera connectors on the side edges at one height; both USB sockets (controller and 15 V input)
#      on the bottom edge. Nothing with a cable sits beside the emitters.
#   2. Strobe: the pulse current stays in the top 51 mm. Bank capacitors in the top corners, bus across the top,
#      six strings hanging from it, switched bus under the links, MOSFET in the centre directly under that bus.
#   3. Control runs straight up the centre: controller (bottom) -> converter -> flash limiter -> gate driver -> MOSFET.
#   4. Radar chain on the right, all in one place: module, amplifier above its pins, regulator beside its supply pin.
#      It is the corner furthest from the MOSFET that still has room for the 25 mm module.
#   5. Microphone on the left, 15 V input bottom left, headers a person uses at the bottom, beside the controller.
#   6. The controller on its sockets and the bank capacitors stay 10 mm or more from the radar module. Two pin headers
#      are nearer (SAFE 8 mm, DEBUG 4 mm); they stand about 3 mm above the antenna face, far outside its beam.
#   7. On the front, the area of each analog block and of the MOSFET carries only that block's own nets (route.py).
COLS = [35.0, 41.0, 47.0, 53.0, 59.0, 65.0]   # one emitter string per column, 6 mm apart, centred on the board
LINKS = ['JP1', 'JP2', 'JP3', 'JP4', 'JP9', 'JP10']   # the link of each string
LED_K = 1.3                               # cathode pad centre to the emitter centre (JNJ 3838 land pattern)
Y_BUS, Y_DA, Y_DB, Y_R, Y_LINK, Y_SW = 7.0, 12.5, 19.5, 27.0, 34.0, 38.5
X_BUS0, X_BUS1 = 24.4, 75.6               # VBANK bus runs between the two bank capacitors
X_CLAMP = 69.6                            # VBANK branch down to the clamp diode, beside the last string
X_COLL = 30.5                             # VBANK collector from the two charging resistors up to the bus
X_Q, Y_QPIN = 50.0, 49.64                 # MOSFET: centre line, and the line of its gate and source pins
SM_CX, SM_ROW = 50.0, 15.24               # SuperMini centre line and row spacing (datasheet: 15.24 mm)
SM_CY = H - 11.26                         # the module's USB end is level with the bottom edge, so its socket stands proud of the board
Y_CAM, X_CAM = 36.0, 8.85                 # camera connectors: centre line (both), contact row distance from each side edge
X_RAD, Y_RAD = 73.2, 66.2                 # top-left corner of the radar module; its pin row is 1.27 mm below this edge
X_PD = 15.0                               # centre line of the USB-C power receptacle on the bottom edge

# ref: (x, y, rotation)
PLACE = {
    # --- strobe ---
    'TP1': (X_COLL, 10.8, 0),                                         # VBANK, on the collector
    'TP2': (44.6, 40.8, 0), 'TP3': (56.0, 44.3, 0), 'TP4': (59.6, 44.3, 0),      # GATE_Q, SW, ISENSE
    'TP24': (63.6, 43.4, 0),                                          # ground post beside the switch
    # --- flash limiter test points, in a row above the radar amplifier ---
    'TP7': (67.2, 46.8, 0), 'TP8': (70.2, 46.8, 0), 'TP9': (73.2, 46.8, 0), 'TP10': (76.2, 46.8, 0),
    'TP11': (68.5, 73.2, 0),                                          # ARM, beside the SAFE header
    'TP20': (64.0, 64.6, 0), 'TP19': (67.0, 64.6, 0),                # radar amplifier outputs: Q (left half), I (right half)
    'TP18': (70.0, 64.6, 0),                                          # RAD_5V
    'TP13': (66.0, 93.6, 0), 'TP14': (69.2, 93.6, 0),                # STB_A, STB_B
    'TP17': (27.0, 78.6, 0),                                          # +15V
    'TP21': (36.6, 82.4, 0),                                          # MCLK_MCU
    'TP5': (26.0, 71.0, 0), 'TP6': (10.0, 45.5, 0),                  # ground
    'TP23': (88.0, 45.2, 0), 'TP25': (68.0, 77.5, 0), 'TP26': (36.5, 96.8, 0),   # ground posts
    'TH1': (10.5, 10.5, 0), 'TH2': (90.5, 9.6, 0), 'TH3': (31.5, 96.9, 0),
    'H1': (4.0, 4.0, 0), 'H2': (96.0, 4.0, 0), 'H3': (4.0, 96.0, 0), 'H4': (96.0, 96.0, 0),
}

# Parts placed by where named pads must land: ref: [(pad selector, (x, y)), ...]
# A selector is a pad number, or '@NET' for the pad on that net. ('at', (x, y)) places a one-pad part.
# The tables below marked "moved" keep the arrangement each group had in rev H; the group as a whole has a new place.
PADS = {
    # --- onboard microphone, its amplifier and the trigger comparator ---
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
    # --- flash limiter logic ---
    'U2':   [('1', (43.5, 54.8)), ('5', (46.6, 56.3))],
    'C31':  [('1', (44.275, 52.8)), ('2', (45.825, 52.8))],
    'U3':   [('1', (52.062, 58.05)), ('4', (54.338, 59.95))],
    'C32':  [('1', (52.425, 61.8)), ('2', (53.975, 61.8))],
    'U4':   [('1', (56.463, 59.95)), ('4', (58.738, 61.85))],
    'C33':  [('1', (56.825, 57.8)), ('2', (58.375, 57.8))],
    'U5':   [('1', (44.5, 61.8)), ('5', (47.6, 63.3))],
    'C35':  [('1', (41.225, 65.1)), ('2', (42.775, 65.1))],
    'R32':  [('1', (40.075, 57.7)), ('2', (41.725, 57.7))],
    'R36':  [('1', (41.675, 67.1)), ('2', (43.325, 67.1))],
    'D5':   [('1', (45.412, 67.1)), ('2', (46.988, 67.1))],
    'R30':  [('1', (40.075, 55.4)), ('2', (41.725, 55.4))],
    'R31':  [('1', (41.3, 53.1)), ('2', (39.65, 53.1))],
    'R33':  [('1', (49.2, 53.65)), ('2', (49.2, 55.3))],
    'C30':  [('1', (51.2, 55.3)), ('2', (52.75, 55.3))],
    'R35':  [('1', (50.2, 60.65)), ('2', (50.2, 62.3))],
    'C34':  [('1', (50.2, 64.2)), ('2', (50.2, 65.75))],
    # --- controller sockets and the parts at its pins ---
    'J2':   [('1', (57.62, 97.63)), ('8', (57.62, 79.85))],
    'J3':   [('1', (42.38, 97.63)), ('8', (42.38, 79.85))],
    'C40':  [('1', (39.4, 91.89)), ('2', (39.4, 89.99))],
    'C41':  [('1', (39.4, 95.065)), ('2', (39.4, 93.515))],
    'C42':  [('1', (39.4, 98.59)), ('2', (39.4, 96.69))],
    'R99':  [('1', (39.2, 80.715)), ('2', (39.2, 82.365))],
    'R100': [('1', (39.2, 84.115)), ('2', (39.2, 85.765))],
    # --- radar amplifier ---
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
    # --- radar converter ---
    'U13':  [('1', (48.537, 71.15)), ('8', (54.262, 75.05))],
    'JP6':  [('1', (56.875, 75.8)), ('2', (58.525, 75.8))],
    'C93':  [('1', (46.175, 69.6)), ('2', (44.625, 69.6))],
    'C94':  [('1', (42.65, 69.35)), ('2', (40.75, 69.35))],
    'C95':  [('1', (46.175, 71.6)), ('2', (44.625, 71.6))],
    'C96':  [('1', (42.65, 71.6)), ('2', (40.75, 71.6))],
    'C97':  [('1', (46.175, 73.2)), ('2', (44.625, 73.2))],
    'C98':  [('1', (42.65, 73.65)), ('2', (40.75, 73.65))],
    # --- 5 V regulator for the radar ---
    'U14':  [('1', (88.56, 54.12)), ('3', (88.56, 58.68))],
    'R98':  [('1', (95.062, 50.6)), ('2', (89.137, 50.6))],
    'C99':  [('1', (84.7, 52.925)), ('2', (84.7, 55.875))],
    'C100': [('1', (85.875, 50.2)), ('2', (84.325, 50.2))],
    'C101': [('1', (88.65, 61.6)), ('2', (90.55, 61.6))],
    'C102': [('1', (92.725, 61.5)), ('2', (94.275, 61.5))],
    # --- USB-C power input, turned to face the bottom edge ---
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
    # --- camera A buffer ---
    'U6':   [('1', (17.138, 34.95)), ('4', (14.862, 33.05))],
    'C50':  [('1', (15.225, 31)), ('2', (16.775, 31))],
    'R51':  [('1', (12.975, 37.6)), ('2', (14.625, 37.6))],
    'R53':  [('1', (15.175, 40)), ('2', (16.825, 40))],
    'R109': [('1', (23.175, 34)), ('2', (24.825, 34))],
    'R111': [('1', (23.175, 36)), ('2', (24.825, 36))],
    'TP12': ('at', (20, 35.5)),
    # --- camera B buffer ---
    'U7':   [('1', (82.563, 32.85)), ('4', (84.837, 34.75))],
    'C51':  [('1', (82.925, 31)), ('2', (84.475, 31))],
    'R52':  [('1', (82.375, 36.8)), ('2', (84.025, 36.8))],
    'R55':  [('1', (82.375, 39.2)), ('2', (84.025, 39.2))],
    'R110': [('1', (85.975, 37)), ('2', (87.625, 37))],
    'R112': [('1', (87.625, 39.2)), ('2', (85.975, 39.2))],
    'TP22': ('at', (80, 34.8)),
}
HAND_TRACKS = [
    ('GND', (12.475, 61.81), (13.38, 61.81), 0.25),   # MIC
    ('GND', (14.58, 64.98), (14.58, 66.6), 0.25),   # MIC
    ('GND', (14.96, 64.6), (14.58, 64.98), 0.25),   # MIC
    ('GND', (13.38, 64.6), (14.96, 64.6), 0.25),   # MIC
    ('GND', (14.96, 61.498), (14.96, 64.6), 0.25),   # MIC
    ('GND', (13.38, 61.81), (13.38, 64.6), 0.25),   # MIC
    ('/RAD_5V', (46.175, 70.6), (46.175, 71.6), 0.4),   # ADC
    ('/RAD_5V', (42.65, 71.6), (42.65, 70.6), 0.4),   # ADC
    ('/RAD_5V', (42.65, 70.6), (46.175, 70.6), 0.4),   # ADC
    ('/CC1', (13.75, 92.645), (13.75, 87.662), 0.25),   # PD
    ('/CC2', (16.75, 91.3), (14.75, 89.3), 0.25),   # PD
    ('/CC2', (16.75, 92.645), (16.75, 91.3), 0.25),   # PD
    ('/CC2', (14.75, 89.3), (14.75, 87.662), 0.25),   # PD
]
HAND_VIAS = [
    ('GND', 14.85, 85, 0.6, 0.3),   # PD
    ('GND', 16.65, 85, 0.6, 0.3),   # PD
]

# the microphone amplifier's ground track used to end on a header pin; it now ends in a via
HAND_VIAS.append(('GND', 14.58, 66.3, 0.6, 0.3))

PITCH = {'r': 1.65, 'c': 1.55, 'c0805': 1.9, 'c1206': 2.95, 'r2512': 5.925, 'r1206': 2.925, 'sod123': 3.3, 'r0805': 1.825}


def two(ref, cx, cy, first, second, kind='r', vertical=False):
    """A two-pad part centred at (cx, cy): 'first' net on the left pad (or the top pad when vertical)."""
    d = PITCH[kind] / 2
    a, b = ((cx, cy - d), (cx, cy + d)) if vertical else ((cx - d, cy), (cx + d, cy))
    PADS[ref] = [('@' + first, a), ('@' + second, b)]


# ---------------------------------------------------------------- strobe: bank, strings, clamp
PADS['C3'] = [('@/VBANK', (X_BUS0, Y_BUS)), ('@GND', (X_BUS0 - 8.4, Y_BUS))]
PADS['C4'] = [('@/VBANK', (X_BUS1, Y_BUS)), ('@GND', (X_BUS1 + 8.4, Y_BUS))]
PADS['R2'] = [('@/VBANK', (26.9625, 15.5)), ('@+15V', (21.0375, 15.5))]
PADS['R3'] = [('@/VBANK', (26.9625, 20.5)), ('@+15V', (21.0375, 20.5))]
two('R4', 26.1375, 24.3, 'GND', '/VBANK')                          # bleed resistor, under R3's VBANK pad
two('R103', X_COLL, 23.6, '/VBANK', '/VBANK_SNS', 'r', vertical=True)   # top of the bank voltage divider
PADS['D4'] = [('@/VBANK', (X_CLAMP, 28.0)), ('@/SW', (X_CLAMP, 32.0))]
for i, x in enumerate((COLS[0], COLS[1], COLS[4], COLS[5])):          # bus capacitors, above the outer strings
    PADS['C%d' % (5 + i)] = [('@/VBANK', (x, Y_BUS)), ('@GND', (x, Y_BUS - 2.96))]
for k, x in enumerate(COLS):
    n = k + 1
    PADS['D%d' % (10 + 2 * k)] = [('1', (x, Y_DA + LED_K)), ('@/VBANK', (x, Y_DA))]
    PADS['D%d' % (11 + 2 * k)] = [('1', (x, Y_DB + LED_K)), ('@/STR%d_M' % n, (x, Y_DB))]
    PADS['R%d' % (10 + k)] = [('@/STR%d_K' % n, (x, Y_R - 2.9625)), ('@/STR%d_R' % n, (x, Y_R + 2.9625))]
    PADS[LINKS[k]] = [('@/STR%d_R' % n, (x, Y_LINK - 1.4625)), ('@/SW', (x, Y_LINK + 1.4625))]

# ---------------------------------------------------------------- switch and gate driver (centre, under the switched bus)
# MOSFET with its tab up against the bus and its pins down: gate on the left, source on the right.
PADS['Q1'] = [('@/GATE_Q', (X_Q - 2.28, Y_QPIN)), ('@/ISENSE', (X_Q + 2.28, Y_QPIN))]
PADS['R23'] = [('@/ISENSE', (55.54, 48.0)), ('@GND', (61.465, 48.0))]            # sense resistor, right of the source pin
two('R24', 56.6, 41.9, '/SW', '/SNUB', 'r0805')                     # snubber, right of the tab
two('C22', 60.0, 41.9, '/SNUB', 'GND', 'c')
# driver left of the MOSFET, outputs facing it; decoupling at its supply pin; input parts on its far side
PADS['U1'] = [('1', (42.24, 44.95)), ('4', (39.96, 43.05))]
two('R21', 44.95, 42.9, 'Net-(U1-OUTL)', '/GATE_Q')
two('R20', 44.95, 44.6, 'Net-(U1-OUTH)', '/GATE_Q')
two('R22', 44.0, 48.4, 'GND', '/GATE_Q')
two('C21', 41.1, 46.7, 'GND', '/DRV_VDD', 'c')
two('C20', 37.2, 46.7, 'GND', '/DRV_VDD', 'c0805')
two('C103', 37.4, 44.9, '/GATE_LOGIC', '/GATE_DRV', 'c')
two('R34', 37.4, 43.2, 'GND', '/GATE_DRV')
two('D7', 32.6, 42.2, 'GND', '/DRV_VDD', 'sod123')
two('R101', 32.6, 44.6, '+15V', '/DRV_VDD', 'r1206')

# ---------------------------------------------------------------- cameras: mirrored about the centre line, same height
PADS['J4'] = [('1', (X_CAM, Y_CAM - 3.0)), ('4', (X_CAM, Y_CAM + 3.0))]
PADS['J5'] = [('1', (W - X_CAM, Y_CAM + 3.0)), ('4', (W - X_CAM, Y_CAM - 3.0))]

# ---------------------------------------------------------------- side radar module (right edge) and its supply capacitors
PADS['A1'] = [('1', (X_RAD + 7.42, Y_RAD + 1.27)), ('5', (X_RAD + 17.58, Y_RAD + 1.27))]
two('C92', 84.6, 63.85, '/RAD_5V', 'GND', 'c')                      # above the supply pin, between the regulator and the module
two('C91', 88.0, 63.85, '/RAD_5V', 'GND', 'c0805')

# ---------------------------------------------------------------- headers a person uses, beside the controller
two('R102', 60.4, 82.0, '/ARM', '/ARM_MCU', 'r', vertical=True)     # ARM series resistor, by the controller pin
# camera strobe comparator, beside the controller pins it drives. Its parts stack above and below it, so a channel
# stays open on each side for the tracks that pass between the controller and the top of the board.
PADS['U8'] = [('1', (63.825, 83.295)), ('5', (68.775, 87.105))]
two('R57', 64.5, 79.9, '+3V3', '/STB_REF')                          # threshold divider
two('R58', 67.8, 79.9, '/STB_REF', 'GND')
two('C52', 63.9, 81.6, 'GND', '/STB_REF', 'c')
two('C53', 68.4, 81.6, 'GND', '+5V', 'c')                           # supply decoupling, at pin 8
two('R54', 64.3, 88.8, '/STROBE_A', '/STB_A_IN')                    # input series resistors
two('R56', 68.3, 88.8, '/STB_B_IN', '/STROBE_B')
two('R59', 64.3, 90.6, '/STB_A', '+3V3')                            # output pull-ups
two('R60', 68.3, 90.6, '/STB_B', '+3V3')
two('R50', 61.0, 98.3, '/FSIN_CMD', 'GND')                          # FSIN_CMD pull-down, by the controller pin
PADS['J10'] = [('1', (63.5, 67.9)), ('3', (63.5, 72.98))]           # SAFE
PADS['J12'] = [('1', (66.5, 96.9)), ('6', (79.2, 96.9))]            # DEBUG, along the bottom edge
two('R105', 78.0, 93.6, '+3V3', '/IO8')
two('R106', 81.2, 93.6, '+3V3', '/IO9')
PADS['J11'] = [('1', (35.5, 70.0)), ('3', (35.5, 75.08))]           # IO0 SEL, above the controller's GPIO0 pin
two('C104', 38.6, 71.2, 'GND', '/VBANK_SNS', 'c', vertical=True)    # bottom of the bank voltage divider, at the header
two('R104', 38.6, 74.3, '/VBANK_SNS', 'GND', 'r', vertical=True)
PADS['J7'] = [('1', (30.0, 70.0)), ('3', (30.0, 75.08))]            # GATE
two('R80', 32.75, 70.6, '/GATE_RAW', '/GATE_IN', 'r', vertical=True)
two('R81', 32.75, 73.9, '/GATE_IN', '+3V3', 'r', vertical=True)
PADS['J8'] = [('1', (26.5, 82.0)), ('6', (26.5, 94.7))]             # RADAR (external converter)
# sync output: the buffer and its series resistor sit at the source, beside the flash limiter; only the buffered
# signal travels to the connector
PADS['U15'] = [('1', (37.74, 67.25)), ('4', (35.46, 65.35))]
two('C105', 32.9, 66.3, 'GND', '+5V', 'c')
two('R107', 29.7, 66.3, '/SYNC_OUT', '/SYNC_DRV')
PADS['J13'] = [('1', (32.0, 84.2)), ('4', (32.0, 90.2))]
two('R108', 36.0, 79.6, 'GND', '/SYNC_OUT')
two('JP8', 36.6, 88.6, '/SYNC_5V', '+5V', 'r', vertical=True)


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
        ks = self.padpos(ref, '1')[0]
        an = sorted(self.padpos(ref, '2'), key=lambda q: abs(q[1] - ks[1]))   # centre first, outer second
        centre, outer = an[0], an[1]
        for o in (-0.9, 0.0, 0.9):
            self.track(anode_net, [(outer[0] + o, outer[1]), (centre[0] + o, centre[1])], 0.6)
        return ks, centre, outer

    def fan(self, net, k, to):
        """Three thin tracks down out of a cathode pad that meet at one point, then a wide track onward."""
        m = (k[0], k[1] + 1.6)
        self.track(net, [k, m], 0.5)
        for o in (-0.9, 0.9):
            self.track(net, [(k[0] + o, k[1]), (k[0] + o, k[1] + 0.7), m], 0.5)
        self.track(net, [m, to], 1.5)

    def gnd_vias(self, start, spots, w=0.8):
        for (sx, sy), (x, y) in spots:
            self.track('GND', [(sx, sy), (x, y)], w)
            self.via('GND', x, y)

    def power_loop(self):
        # VBANK: one bus across the top between the bank capacitors, a drop to each string
        self.track('/VBANK', [(X_BUS0, Y_BUS), (X_BUS1, Y_BUS)], 2.5)
        self.track('/VBANK', [(X_CLAMP, Y_BUS), self.padpos('D4', '@/VBANK')[0]], 1.5)
        # charging resistors: one collector up to the bus; the divider hangs on its end, the bleed resistor under R3
        for ref in ('R2', 'R3'):
            x, y = self.padpos(ref, '@/VBANK')[0]
            self.track('/VBANK', [(x, y), (X_COLL, y)], 1.0)
        self.track('/VBANK', [(X_COLL, Y_BUS), self.padpos('R103', '@/VBANK')[0]], 1.0)
        self.track('/VBANK', [self.padpos('R3', '@/VBANK')[0], self.padpos('R4', '@/VBANK')[0]], 0.5)
        for k, x in enumerate(COLS):
            n = k + 1
            da, db, r, jp = 'D%d' % (10 + 2 * k), 'D%d' % (11 + 2 * k), 'R%d' % (10 + k), LINKS[k]
            ka, ca, oa = self.led_copper(da, '/VBANK')
            self.track('/VBANK', [(x, Y_BUS), oa], 2.0)
            kb, cb, ob = self.led_copper(db, '/STR%d_M' % n)
            self.fan('/STR%d_M' % n, ka, ob)
            self.fan('/STR%d_K' % n, kb, self.padpos(r, '@/STR%d_K' % n)[0])
            self.track('/STR%d_R' % n, [self.padpos(r, '@/STR%d_R' % n)[0], self.padpos(jp, '@/STR%d_R' % n)[0]], 1.5)
            self.track('/SW', [self.padpos(jp, '@/SW')[0], (x, Y_SW)], 1.5)
        # SW: one bus under the links; the clamp diode drops onto its right end; the MOSFET tab hangs under its middle
        self.track('/SW', [(COLS[0], Y_SW), (X_CLAMP, Y_SW)], 2.5)
        self.track('/SW', [self.padpos('D4', '@/SW')[0], (X_CLAMP, Y_SW)], 1.5)
        tab = self.padpos('Q1', '@/SW')
        ty = sum(q[1] for q in tab) / len(tab)
        for dx in (-1.6, 1.6):
            self.track('/SW', [(X_Q + dx, Y_SW), (X_Q + dx, ty)], 2.5)
        # ISENSE: MOSFET source straight across to the sense resistor
        sx, sy = self.padpos('Q1', '@/ISENSE')[0]
        rx, ry = self.padpos('R23', '@/ISENSE')[0]
        self.track('/ISENSE', [(sx, 49.1), (rx, 49.1)], 1.0)
        # ground returns straight into the planes: sense resistor, bank capacitors, bus capacitors
        gx, gy = self.padpos('R23', '@GND')[0]
        self.gnd_vias(None, [((gx, gy + dy), (gx + 1.85, gy + dy)) for dy in (-1.1, 0.0, 1.1)])
        gx, gy = self.padpos('C3', '@GND')[0]
        self.gnd_vias(None, [((gx, gy - 1.0), (gx - 3.3, gy - 1.0)), ((gx, gy + 1.0), (gx - 3.3, gy + 1.0)),
                             ((gx - 1.2, gy), (gx - 1.2, gy + 3.0)), ((gx + 1.0, gy), (gx + 1.0, gy + 3.0))])
        gx, gy = self.padpos('C4', '@GND')[0]
        self.gnd_vias(None, [((gx, gy - 1.0), (gx + 3.3, gy - 1.0)), ((gx, gy + 1.0), (gx + 3.3, gy + 1.0)),
                             ((gx + 1.2, gy), (gx + 1.2, gy + 3.0)), ((gx - 1.0, gy), (gx - 1.0, gy + 3.0))])
        for ref in ('C5', 'C6', 'C7', 'C8'):
            gx, gy = self.padpos(ref, '@GND')[0]
            self.gnd_vias(None, [((gx, gy), (gx + 1.75, gy))])
        # gate drive: from the two gate resistors straight down the left side of the MOSFET to its gate pin, no vias
        g = self.padpos('Q1', '@/GATE_Q')[0]
        r21, r20, r22 = (self.padpos(r, '@/GATE_Q')[0] for r in ('R21', 'R20', 'R22'))
        self.track('/GATE_Q', [r21, r20, (r20[0], g[1]), g], 0.5)
        self.track('/GATE_Q', [r22, (r20[0], r22[1])], 0.5)
        tp = self.padpos('TP2', '1')[0]
        self.track('/GATE_Q', [tp, (r21[0], tp[1] + (r21[0] - tp[0])), r21], 0.4)
        # radar module supply: from the capacitor beside the regulator to the module's supply pin on the back,
        # under the two input tracks that run across the front here
        c = self.padpos('C92', '@/RAD_5V')[0]
        pin = self.padpos('A1', '@/RAD_5V')[0]
        vx = c[0] - 1.25
        self.track('/RAD_5V', [c, (vx, c[1])], 0.4)
        self.via('/RAD_5V', vx, c[1], 0.6, 0.3)
        self.track('/RAD_5V', [(vx, c[1]), (pin[0], c[1] + abs(pin[0] - vx)), pin], 0.5, layer=pcbnew.B_Cu)
        # Copper that travels with a moved group (see HAND_TRACKS): the USB-C configuration channel tracks (contacts too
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

