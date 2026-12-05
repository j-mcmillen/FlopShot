#!/usr/bin/env python3
"""Build the timing-strobe-board PCB: footprints from the netlist, placement,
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


# ---------------------------------------------------------------- placement
# Everything is on the front. Emitters top centre, controller centred below them.
COLS = [38.0, 44.0, 50.0, 56.0, 62.0]     # one emitter string per column (rev H: five strings, 6 mm apart)
LINKS = ['JP1', 'JP2', 'JP3', 'JP4', 'JP9']   # the link of each string
LED_K = 1.3                               # cathode pad centre to the emitter centre (JNJ 3838 land pattern)
Y_BUS, Y_DA, Y_DB, Y_R, Y_LINK, Y_SW = 7.0, 12.5, 19.5, 27.0, 34.0, 38.5
X_BUS0, X_BUS1 = 28.2, 71.8               # VBANK bus runs between the two bank capacitors
X_CLAMP = 66.6                            # VBANK branch down to the clamp diode
SM_CX, SM_CY, SM_ROW = 50.0, 58.2, 15.24  # SuperMini centre and row spacing (datasheet: 15.24 mm)
Y_USB, X_PD = 30.0, 15.0                  # USB-C receptacle centre line; PD controller centre
X_CAM, Y_CAM = 8.85, 45.0                 # camera connector contact row (from each side edge) and centre line
X_MIC, Y_MIC = 8.52, 60.805               # onboard microphone centre; its sound port is 0.495 mm to the right of that

# ref: (x, y, rotation)
PLACE = {
    # --- USB-C PD input (left edge): parts here are placed by pad, see PADS ---
    # --- capacitor bank ---
    'R4': (33.9, 10.6, 0), 'TP1': (33.6, 21.5, 0),
    # --- switch (right of the emitters) ---
    'Q1': (70.0, 38.5, 180), 'U1': (82.0, 41.3, 0), 'C21': (82.0, 38.5, 0), 'C20': (85.8, 38.6, 0),
    'R22': (78.1, 44.4, 0), 'R24': (62.5, 42.3, 90), 'C22': (62.5, 45.7, 90),
    'TP2': (74.0, 44.2, 0), 'TP3': (58.0, 42.5, 0), 'TP4': (84.5, 35.6, 0), 'TP5': (85.2, 70.6, 0), 'TP6': (20.0, 49.0, 0),
    # --- flash limiter logic (right of the controller) ---
    'U2': (66.05, 55.05, 0), 'C31': (66.05, 52.3, 0),
    'U3': (74.2, 58.5, 0), 'C32': (74.2, 61.3, 0), 'U4': (78.6, 60.4, 0), 'C33': (78.6, 57.3, 0),
    'U5': (67.05, 62.05, 0), 'C35': (63.0, 64.6, 0),
    'R32': (61.9, 57.2, 0), 'R36': (63.5, 66.6, 0), 'D5': (67.2, 66.6, 0),
    'TP7': (62.0, 49.2, 0), 'TP8': (65.0, 49.2, 0), 'TP9': (68.0, 49.2, 0), 'TP10': (71.0, 49.2, 0), 'TP11': (74.0, 49.2, 0),
    # --- controller decoupling, in a column just left of the 5V/3V3 socket pins (nothing sits under the module) ---
    'C42': (39.4, 67.1, 90), 'C41': (39.4, 63.75, 90), 'C40': (39.4, 60.4, 90), 'R50': (61.0, 68.6, 0),
    # --- camera strobe comparator (bottom right) ---
    'U8': (87.0, 63.4, 0), 'R59': (84.8, 67.6, 0), 'R60': (88.0, 67.6, 0), 'C53': (91.0, 67.6, 0),
    'R57': (82.0, 61.7, 90), 'R58': (82.0, 64.75, 90), 'C52': (82.0, 67.8, 90),
    'R54': (84.1, 59.4, 0), 'R56': (87.3, 59.4, 0),
    # --- camera A (left edge) and camera B (right edge) ---
    'U6': (16.0, 43.0, 180), 'C50': (16.0, 40.0, 0), 'R51': (13.8, 46.6, 0), 'R53': (16.0, 49.0, 0),
    'TP12': (20.0, 44.5, 0),
    'U7': (85.5, 50.0, 0), 'C51': (85.5, 47.2, 0), 'R52': (85.0, 53.0, 0), 'R55': (85.0, 55.4, 0),
    'TP13': (74.5, 68.3, 0), 'TP14': (77.5, 68.3, 0),
    # --- microphone trigger (left of the controller) ---
    'U9': (30.5, 56.0, 0), 'RV1': (30.5, 49.0, 0), 'C73': (30.5, 52.3, 0),
    'R71': (24.2, 50.2, 0), 'R70': (24.2, 52.6, 0), 'R72': (24.2, 55.0, 0), 'C70': (24.2, 57.4, 0),
    'R73': (36.6, 50.2, 0), 'R75': (36.6, 52.6, 0), 'R74': (36.6, 55.0, 0), 'C71': (36.6, 57.4, 0), 'C72': (36.6, 59.8, 0),
    'R76': (30.5, 60.4, 0), 'TP16': (32.9, 63.1, 0), 'TP15': (26.5, 61.6, 0),
    # --- expansion ---
    'R80': (36.0, 63.3, 0), 'R81': (36.0, 65.3, 0),
    # --- rev G: sync buffer, new test points, ground posts (through-hole pads), tooling holes ---
    'U15': (92.8, 70.4, 0),
    'TP17': (76.0, 52.1, 0), 'TP18': (60.8, 72.0, 0), 'TP19': (40.3, 78.5, 0), 'TP20': (60.5, 78.0, 0),
    'TP21': (38.4, 47.8, 0), 'TP22': (81.8, 51.0, 0),
    'TP23': (70.9, 46.0, 0), 'TP24': (54.0, 42.6, 0), 'TP25': (61.0, 75.0, 0), 'TP26': (36.5, 70.8, 0),
    'TH1': (10.5, 10.5, 0), 'TH2': (89.5, 13.0, 0), 'TH3': (12.5, 94.5, 0),
    # --- mounting holes ---
    'H1': (4.0, 4.0, 0), 'H2': (96.0, 4.0, 0), 'H3': (4.0, 96.0, 0), 'H4': (96.0, 96.0, 0),
}

# Parts placed by where named pads must land: ref: [(pad selector, (x, y)), ...]
# A selector is a pad number, or '@NET' for the pad on that net.
PADS = {
    'J3': [('1', (SM_CX - SM_ROW / 2, SM_CY + 8.89)), ('8', (SM_CX - SM_ROW / 2, SM_CY - 8.89))],   # 5V row, left
    'J2': [('1', (SM_CX + SM_ROW / 2, SM_CY + 8.89)), ('8', (SM_CX + SM_ROW / 2, SM_CY - 8.89))],   # GPIO5 row, right
    'C3': [('@/VBANK', (X_BUS0, Y_BUS)), ('@GND', (X_BUS0 - 8.4, Y_BUS))],
    'C4': [('@/VBANK', (X_BUS1, Y_BUS)), ('@GND', (X_BUS1 + 8.4, Y_BUS))],
    # USB-C receptacle on the left edge, opening outward. Its front face sits on the board edge (GCT drawing),
    # which puts the contact row 7.355 mm in. CC1 is above the centre line, CC2 below.
    'J1': [('A5', (7.355, Y_USB - 1.25)), ('B5', (7.355, Y_USB + 1.75))],
    # PD controller behind it, CC pins facing the connector: pin 6 level with J1 CC1, pin 7 just below
    'U10': [('6', (X_PD - 2.6625, Y_USB - 1.25)), ('10', (X_PD - 2.6625, Y_USB + 2.75))],
    'C10': [('@/VBUS', (11.4, 26.2)), ('@GND', (9.8, 26.2))],
    'R6': [('@/PD_VSENSE', (9.6, 34.4)), ('@/VBUS', (9.6, 36.0))],
    'R7': [('@/PD_CFG', (11.5, 34.7)), ('@GND', (11.5, 36.3))],
    'C9': [('@/PD_VDD', (15.2, 34.7)), ('@GND', (15.2, 36.3))],
    'R5': [('@/PD_VDD', (17.7, 35.0)), ('@/VBUS', (17.7, 37.925))],
    'F1': [('@/VBUS', (21.1, 27.73)), ('@/VIN_F', (21.1, 32.27))],
    'C1': [('@+15V', (18.5, 20.5)), ('@GND', (15.575, 20.5))],
    'C2': [('@+15V', (17.8, 23.3)), ('@GND', (16.2, 23.3))],
    'R1': [('@+15V', (20.8, 35.7)), ('@/LED_Z', (22.4, 35.7))],
    'D6': [('@/LED_Z', (24.45, 35.7)), ('@/LED_A', (27.75, 35.7))],
    'D3': [('@/LED_A', (29.7, 35.7)), ('@GND', (31.3, 35.7))],
    # the two camera connectors mirror each other about the board's centre line: same height, same distance in
    'J4': [('1', (X_CAM, Y_CAM - 3.0)), ('4', (X_CAM, Y_CAM + 3.0))],
    'J5': [('1', (W - X_CAM, Y_CAM + 3.0)), ('4', (W - X_CAM, Y_CAM - 3.0))],
    'J6': [('1', (5.0, 55.0)), ('3', (5.0, 60.08))],
    'J8': [('1', (9.5, 66.6)), ('6', (22.2, 66.6))],
    'J7': [('1', (26.5, 66.6)), ('3', (31.58, 66.6))],
    'D1': [('@+15V', (25.3, 25.0)), ('@/VIN_F', (25.3, 29.0))],
    'D2': [('@+15V', (29.7, 25.0)), ('@GND', (29.7, 29.0))],
    'R2': [('@/VBANK', (26.9625, 15.5)), ('@+15V', (21.0375, 15.5))],
    'R3': [('@/VBANK', (26.9625, 20.5)), ('@+15V', (21.0375, 20.5))],
    'D4': [('@/VBANK', (X_CLAMP, 28.0)), ('@/SW', (X_CLAMP, 32.0))],
    # Onboard microphone stage, between the EXT MIC header and the trigger comparator.
    # Gain header on top with its two switched resistors under it; the amplifier below, turned so its inputs
    # face down and left towards the microphone and its output faces the feedback parts on the right.
    'J9': [('1', (15.8, 54.9)), ('3', (20.88, 54.9))],
    'JP5': [('@/MIC_SIG', (14.275, 57.5)), ('@/MIC_AMP', (15.925, 57.5))],
    'R85': [('@/MIC_GM', (17.305, 57.5)), ('@/MIC_AG', (18.955, 57.5))],
    'R86': [('@/MIC_GH', (20.335, 57.5)), ('@/MIC_AG', (21.985, 57.5))],
    'U11': [('5', (14.01, 59.2225)), ('1', (14.01, 61.4975))],
    'R83': [('@/MIC_AMP', (17.46, 59.535)), ('@/MIC_AN', (17.46, 61.185))],
    'C80': [('@/MIC_AMP', (18.99, 59.585)), ('@/MIC_AN', (18.99, 61.135))],
    'C77': [('@/MIC_AG', (20.52, 59.585)), ('@/MIC_AN', (20.52, 61.135))],
    'R84': [('@/MIC_AG', (22.05, 59.535)), ('@GND', (22.05, 61.185))],
    'C78': [('@GND', (10.925, 58.75)), ('@+3V3', (12.475, 58.75))],
    # microphone (top port, hears from the front): output and supply pads face right
    'MK1': [('1', (X_MIC + 0.965, Y_MIC - 0.525)), ('4', (X_MIC + 0.965, Y_MIC + 0.525))],
    'C76': [('@/MIC_OUT', (10.925, Y_MIC - 0.525)), ('@/MIC_AP', (12.475, Y_MIC - 0.525))],
    'C74': [('@/MIC_VDD', (10.925, 61.81)), ('@GND', (12.475, 61.81))],
    'R77': [('@/MIC_VDD', (10.975, 63.34)), ('@+3V3', (12.625, 63.34))],
    'C75': [('@GND', (7.825, 63.2)), ('@/MIC_VDD', (9.375, 63.2))],
    # mid-rail bias: filtered by C79, fed to the amplifier input through R87
    'R87': [('@/MIC_AP', (14.135, 63.22)), ('@/MIC_VB', (15.785, 63.22))],
    'C79': [('@/MIC_VB', (17.215, 63.22)), ('@GND', (18.765, 63.22))],
    'R82': [('@GND', (20.195, 63.22)), ('@/MIC_VB', (21.845, 63.22))],
    'R79': [('@+3V3', (23.58, 60.175)), ('@/MIC_VB', (23.58, 61.825))],
    'R23': [('@/ISENSE', (80.0, 35.9625)), ('@GND', (80.0, 30.0375))],
    'R20': [('@/GATE_Q', (77.3, 40.3)), ('@Net-(U1-OUTH)', (78.95, 40.3))],
    'R21': [('@/GATE_Q', (77.3, 42.3)), ('@Net-(U1-OUTL)', (78.95, 42.3))],
    'R30': [('@/FLASH_MCU', (61.075, 54.9)), ('@/FLASH_CMD', (62.725, 54.9))],
    'R31': [('@/FLASH_CMD', (62.3, 52.6)), ('@GND', (60.66, 52.6))],
    'R33': [('@/RC1', (70.2, 54.8)), ('@+3V3', (70.2, 53.16))],
    'C30': [('@/RC1', (72.2, 54.8)), ('@GND', (73.76, 54.8))],
    'R35': [('@/RC2', (71.2, 61.8)), ('@+3V3', (71.2, 60.16))],
    'C34': [('@/RC2', (71.2, 63.7)), ('@GND', (71.2, 65.26))],
}
# ---------------------------------------------------------------- side radar section (bottom strip, y 71 to 99)
# The strip below the controller: radar module on the right, its two amplifiers in the middle (under the path of
# the controller's USB cable, so only low parts go there), converter and 5 V regulator on the left.
PITCH = {'r': 1.65, 'c': 1.55, 'c0805': 1.9, 'c1206': 2.95, 'r2512': 5.925, 'r1206': 2.925, 'sod123': 3.3}


def two(ref, cx, cy, first, second, kind='r', vertical=False):
    """A two-pad part centred at (cx, cy): 'first' net on the left pad (or the top pad when vertical)."""
    d = PITCH[kind] / 2
    a, b = ((cx, cy - d), (cx, cy + d)) if vertical else ((cx - d, cy), (cx + d, cy))
    PADS[ref] = [('@' + first, a), ('@' + second, b)]


X_RAD, Y_RAD = 64.0, 74.0                 # top-left corner of the radar module; its pin row is 1.27 mm below this edge
PADS['A1'] = [('1', (X_RAD + 7.42, Y_RAD + 1.27)), ('5', (X_RAD + 17.58, Y_RAD + 1.27))]
two('C91', 68.6, 71.5, 'GND', '/RAD_5V', 'c0805')
two('C92', 71.9, 71.5, '/RAD_5V', 'GND', 'c')
# amplifier: channel I on the left half of U12, channel Q on the right half, feedback parts beside their pins
PADS['U12'] = [('1', (49.525, 81.095)), ('4', (49.525, 84.905))]
two('C90', 53.4, 79.4, 'GND', '/RAD_5V', 'c')
two('R89', 47.4, 81.75, '/RAD_IA', '/RAD_IN', 'r', True)
two('C82', 45.8, 81.75, '/RAD_IA', '/RAD_IN', 'c', True)
two('R90', 44.2, 83.4, '/RAD_IN', '/RAD_IG', 'r', True)
two('C83', 43.25, 86.2, 'GND', '/RAD_IG', 'c0805')
two('C81', 47.4, 85.4, '/RAD_IP', '/RAD_I', 'c', True)
two('R88', 45.8, 85.4, '/RAD_IP', '/RAD_VB', 'r', True)
two('R91', 46.6, 79.2, '/RAD_IS', '/RAD_IA', 'r')
two('C84', 43.4, 79.2, '/ADC_L', '/RAD_IS', 'c')
two('R93', 56.6, 83.0, '/RAD_QA', '/RAD_QN', 'r', True)
two('C86', 58.2, 83.0, '/RAD_QA', '/RAD_QN', 'c', True)
two('R94', 59.8, 84.65, '/RAD_QN', '/RAD_QG', 'r', True)
two('C87', 60.75, 87.4, '/RAD_QG', 'GND', 'c0805')
two('C85', 56.6, 86.6, '/RAD_QP', '/RAD_Q', 'c', True)
two('R92', 58.2, 86.6, '/RAD_QP', '/RAD_VB', 'r', True)
two('R95', 57.4, 80.4, '/RAD_QA', '/RAD_QS', 'r')
two('C88', 57.4, 78.8, '/ADC_R', '/RAD_QS', 'c')
two('R96', 50.5, 87.6, '/RAD_VB', '/RAD_5V', 'r')
two('R97', 47.4, 89.3, 'GND', '/RAD_VB', 'r')
two('C89', 50.45, 89.3, '/RAD_VB', 'GND', 'c')
# converter, with its supply and reference capacitors on the side its supply pins are on
PADS['U13'] = [('1', (30.1375, 82.05)), ('7', (30.1375, 85.95))]
two('C93', 27.0, 80.5, 'GND', '/ADC_VREF', 'c')       # raised in rev G: leaves a channel under it for the 5 V link
two('C95', 27.0, 82.5, 'GND', '/RAD_5V', 'c')
two('C97', 27.0, 84.1, 'GND', '+3V3', 'c')
two('C94', 23.3, 80.25, 'GND', '/ADC_VREF', 'c0805')
two('C96', 23.3, 82.5, 'GND', '/RAD_5V', 'c0805')
two('C98', 23.3, 84.55, 'GND', '+3V3', 'c0805')
# the clock's series resistor and pull-up sit at the source, beside the controller pin (rev G)
two('R100', 39.2, 54.4, '/MCLK_MCU', '/I2S_MCLK', 'r', vertical=True)
two('R99', 39.2, 51.0, '+3V3', '/MCLK_MCU', 'r', vertical=True)

# ---- rev G additions (positions found with place_new.py, then checked with pcbcheck.py)
# gate driver: AC coupling capacitor and pull-down at its input, 12 V clamp on its supply
two('C103', 85.2, 41.5, '/GATE_DRV', '/GATE_LOGIC', 'c', vertical=True)
two('R34', 82.3, 44.4, 'GND', '/GATE_DRV', 'r')
two('D7', 87.4, 43.4, '/DRV_VDD', 'GND', 'sod123', vertical=True)
two('R101', 79.0, 46.9, '+15V', '/DRV_VDD', 'r1206')
# ARM: series resistor at the controller pin, SAFE header on the right
two('R102', 61.6, 59.6, '/ARM_MCU', '/ARM', 'r')
PADS['J10'] = [('1', (97.0, 65.65)), ('3', (97.0, 70.73))]
# PD controller: DP to DM link position
two('JP7', 19.9, 25.8, '/PD_DP', '/PD_DM', 'r')
# bank voltage sense and the GPIO0 selector
two('R103', 34.5, 25.6, '/VBANK', '/VBANK_SNS', 'r', vertical=True)
two('R104', 33.3, 41.1, 'GND', '/VBANK_SNS', 'r')
two('C104', 36.7, 41.1, '/VBANK_SNS', 'GND', 'c')
PADS['J11'] = [('1', (32.96, 44.0)), ('3', (38.04, 44.0))]
# debug header beside the right edge, with pull-up positions
PADS['J12'] = [('1', (97.0, 76.85)), ('6', (97.0, 89.55))]
two('R105', 93.3, 75.2, '+3V3', '/IO8', 'r')
two('R106', 93.3, 77.0, '+3V3', '/IO9', 'r')
# sync output: buffer, series resistor, level option, connector, 5 V link
PADS['J13'] = [('1', (94.3, 55.0)), ('4', (94.3, 61.0))]
two('R107', 93.6, 66.9, '/SYNC_OUT', '/SYNC_DRV', 'r', vertical=True)
two('R108', 88.1, 69.4, '/SYNC_OUT', 'GND', 'r')
two('C105', 92.8, 73.4, '+5V', 'GND', 'c')
two('JP8', 98.4, 61.4, '/SYNC_5V', '+5V', 'r', vertical=True)
# camera level and pull-up options
two('R109', 24.0, 43.0, '/FSIN_A', 'GND', 'r')
two('R111', 24.0, 45.0, '+3V3', '/STROBE_A', 'r')
two('R110', 88.6, 53.2, '/FSIN_B', 'GND', 'r')
two('R112', 88.6, 55.4, '/STROBE_B', '+3V3', 'r')
two('JP6', 39.3, 86.7, '/ADC_DOUT', '/I2S_DIN', 'r')
# 5 V regulator for the radar, fed from 15 V through R98
PADS['U14'] = [('1', (8.46, 76.72)), ('3', (8.46, 81.28))]
two('R98', 12.0, 73.2, '/RAD_VIN', '+15V', 'r2512')
two('C99', 4.6, 77.0, '/RAD_VIN', 'GND', 'c1206', True)
two('C100', 5.0, 72.8, 'GND', '/RAD_VIN', 'c')
two('C101', 9.5, 84.2, '/RAD_5V', 'GND', 'c0805')
two('C102', 13.4, 84.1, '/RAD_5V', 'GND', 'c')

for i, x in enumerate((41.0, 47.0, 53.0, 59.0)):
    PADS['C%d' % (5 + i)] = [('@/VBANK', (x, Y_BUS)), ('@GND', (x, Y_BUS - 2.96))]
for k, x in enumerate(COLS):
    n = k + 1
    PADS['D%d' % (10 + 2 * k)] = [('1', (x, Y_DA + LED_K)), ('@/VBANK', (x, Y_DA))]
    PADS['D%d' % (11 + 2 * k)] = [('1', (x, Y_DB + LED_K)), ('@/STR%d_M' % n, (x, Y_DB))]
    PADS['R%d' % (10 + k)] = [('@/STR%d_K' % n, (x, Y_R - 2.9625)), ('@/STR%d_R' % n, (x, Y_R + 2.9625))]
    PADS[LINKS[k]] = [('@/STR%d_R' % n, (x, Y_LINK - 1.4625)), ('@/SW', (x, Y_LINK + 1.4625))]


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
        for ref in ('R2', 'R3'):
            x, y = self.padpos(ref, '@/VBANK')[0]
            self.track('/VBANK', [(x, y), (31.5, y)], 1.0)
        self.track('/VBANK', [(33.6, 21.5), (31.5, 21.5), (31.5, Y_BUS)], 1.0)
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
        # SW: one bus under the links, across to the MOSFET tab; clamp diode anode drops onto it
        self.track('/SW', [(COLS[0], Y_SW), (68.74, Y_SW)], 2.5)
        self.track('/SW', [self.padpos('D4', '@/SW')[0], (X_CLAMP, Y_SW)], 1.5)
        # ISENSE: MOSFET source to the sense resistor
        sx, sy = self.padpos('Q1', '@/ISENSE')[0]
        rx, ry = self.padpos('R23', '@/ISENSE')[0]
        self.track('/ISENSE', [(sx, sy), (rx, sy), (rx, ry)], 1.2)
        # rev G: the converter's 5 V bulk capacitor joins its 100 nF through the channel between two ground pads
        ax, ay = self.padpos('C96', '@/RAD_5V')[0]
        bx, by = self.padpos('C95', '@/RAD_5V')[0]
        self.track('/RAD_5V', [(ax, ay), (ax, 81.5), (bx, 81.5), (bx, by)], 0.4)
        # rev G: the sync buffer's enable pin and R108 share one ground via, clear of both pads
        ux, uy = self.padpos('U15', '1')[0]
        rx, ry = self.padpos('R108', '@GND')[0]
        self.gnd_vias(None, [((ux, uy), (90.15, uy))], 0.4)
        self.track('GND', [(rx, ry), (90.15, uy)], 0.4)
        # ground returns straight into the back-side plane
        gx, gy = self.padpos('R23', '@GND')[0]
        self.gnd_vias(None, [((gx + dx, gy), (gx + dx, gy - 1.75)) for dx in (-1.2, 0.0, 1.2)])
        gx, gy = self.padpos('C3', '@GND')[0]
        self.gnd_vias(None, [((gx, gy - 1.0), (gx - 3.3, gy - 1.0)), ((gx, gy + 1.0), (gx - 3.3, gy + 1.0)),
                             ((gx - 1.2, gy), (gx - 1.2, gy + 3.0)), ((gx + 1.0, gy), (gx + 1.0, gy + 3.0))])
        gx, gy = self.padpos('C4', '@GND')[0]
        self.gnd_vias(None, [((gx, gy - 1.0), (gx + 3.3, gy - 1.0)), ((gx, gy + 1.0), (gx + 3.3, gy + 1.0)),
                             ((gx + 1.2, gy), (gx + 1.2, gy + 3.0)), ((gx - 1.0, gy), (gx - 1.0, gy + 3.0))])
        for ref in ('C5', 'C6', 'C7', 'C8'):
            gx, gy = self.padpos(ref, '@GND')[0]
            self.gnd_vias(None, [((gx, gy), (gx + 1.75, gy))])
        # USB-C configuration channel: the contacts are 0.3 mm wide on a 0.5 mm pitch, too fine for the router's grid,
        # so both tracks are drawn here. CC1 runs straight to pin 6; CC2 steps up to pin 7.
        a5, p6 = self.padpos('J1', 'A5')[0], self.padpos('U10', '6')[0]
        self.track('/CC1', [a5, p6], 0.25)
        b5, p7 = self.padpos('J1', 'B5')[0], self.padpos('U10', '7')[0]
        self.track('/CC2', [b5, (8.7, b5[1]), (8.7 + (b5[1] - p7[1]), p7[1]), p7], 0.25)
        # microphone amplifier: its ground pin is boxed in by its own input pins and the bias resistor, so it gets
        # a track of its own, down between that resistor's pads to the ground pin of the RADAR header
        g, j = self.padpos('U11', '2')[0], self.padpos('J8', '3')[0]
        self.track('GND', [g, (g[0], 64.6), (j[0], 64.6 + abs(g[0] - j[0])), j], 0.25)
        # the microphone supply capacitor's ground pad is fenced in the same way: out to the right, then down the
        # gap between the supply resistor and the bias resistor to join that track
        c = self.padpos('C74', '@GND')[0]
        self.track('GND', [c, (13.38, c[1]), (13.38, 64.6), (g[0], 64.6)], 0.25)
        # PD controller: its exposed pad is its only ground, so it gets two vias of its own
        gx, gy = self.padpos('U10', '11')[0]
        for dy in (-0.9, 0.9):
            self.via('GND', gx, gy + dy, 0.6, 0.3)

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
