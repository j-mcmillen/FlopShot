#!/usr/bin/env python3
"""Build the timing-strobe-board PCB, rev O: footprints from the netlist, placement, outline, and the hand-drawn copper
for the strobe current loop. The rev N script is in archive/rev-N/generator/pcbgen.py.
Usage: python3 pcbgen.py <netlist> <project_dir> <out.kicad_pcb>
The project directory is where GolfSim.pretty lives. empty.kicad_pcb beside this script is the blank board it starts from.
Set KICAD_FOOTPRINT_DIR when KiCad's footprints are not in /usr/share/kicad/footprints.
All coordinates below are millimetres from the board's top-left corner, front view, y down."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbnew
from sexp import parse
from outline import OX, OY as _OY0, W, H, XL, XR, LAYERS, FIRST_YS, tf, turn_of
OY = _OY0 + FIRST_YS           # the tables below are in first-layout table coordinates (see outline.py); Builder.relocate()
                               # moves each block onto the board of the second layout

MM = pcbnew.FromMM
STD = os.environ.get('KICAD_FOOTPRINT_DIR', '/usr/share/kicad/footprints')


def P(x, y):
    return pcbnew.VECTOR2I(MM(OX + x), MM(OY + y))


def find(n, k):
    return [x for x in n if isinstance(x, list) and x and str(x[0]) == k]


def read_netlist(path):
    t = parse(open(path, encoding='utf-8').read())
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


# ================================================================= floorplan (rev O)
# Rules the floorplan follows:
#   1. Controller: the ESP32-S3 development board (DevKitC-1 pin order, rows 25.4 mm apart) lies along the top, its USB
#      sockets at the right edge, its antenna end to the left with nothing tall and no copper fill under the antenna.
#      Rev O: the inner row (J2) carries the rev N signals, which leave downward; the outer row (J3) carries the new
#      signals, which leave upward to the radar ports. No track passes between two socket pins on either layer.
#   2. The two radar ports along the top edge, their fuses and the port 2 clock resistors between them and the outer
#      row; the port 1 clock resistors between the socket rows at their pins.
#   3. Microphone and its trigger at the top left, left of the controller's antenna.
#   4. Cameras A and C on the left edge, B and D on the right edge, mirrored. The 15 V USB-C input at the right edge
#      below the cameras.
#   5. Strobe at the bottom centre: the rev N strobe drawing (emitters, string resistors, buses, switch, sense
#      resistor), bank capacitors further out because the through-hole cans are 16 mm tall, gate driver beside the
#      switch with 0805 parts spaced for hand assembly.
#   6. Flash limiter under the controller's flash and arm pins, in the open (rev N: between the socket rows), with its
#      test points, the SAFE header and the ARMED lamp.
#   7. Rev O beginner rules: at least about 1 mm between courtyards where there is room, values printed beside parts
#      (finish.py), every part on the front.

W1 = 130.0                       # width of the first layout (the tables below)
X0, YB = 65.0, 103.0            # strobe block: centre line and VBANK bus


def S(x, y):
    """The strobe drawing of rev N is kept in its rev J frame. This puts it on the rev O board."""
    return (X0 + 50.0 - x, YB + 7.0 - y)


X_P1, Y_OUT, Y_IN = 73.16, 20.0, 45.4          # controller sockets: pin 1 (antenna end), outer row, inner row


def pinx(n):
    return X_P1 + (n - 1) * 2.54


COLS = [35.0, 41.0, 47.0, 53.0, 59.0, 65.0]   # (rev J frame) one emitter string per column, 6 mm apart
LED_K = 1.3
DY = 7.0
Y_BUS, Y_DA, Y_DB, Y_R, Y_SW = 7.0, 12.5, 19.5, 27.0, 38.5 - DY      # (rev J frame)
X_CLAMP = 70.0                            # (rev J frame) left end of the switched bus (rev O: 45.0 on the board)
X_Q, Y_QPIN = 50.0, 49.64 - DY            # MOSFET: centre line, and the line of its gate and source pins

PADS = {}        # ref: [(pad selector, (x, y)), ...] on this board. A selector is a pad number, or '@NET'.
PLACE = {}       # ref: (x, y, rotation) of the footprint origin
PAIRS = {}       # ref: (cx, cy, first net, second net, vertical): a two-pad part, first net on the left (or top)


def pair(ref, cx, cy, first, second, vertical=False):
    PAIRS[ref] = (cx, cy, first, second, vertical)


# ---------------------------------------------------------------- strobe block, rev N drawing (rev J frame)
J = {}
for i, x in enumerate((COLS[0], COLS[1], COLS[4], COLS[5])):          # bus capacitors, at the outer strings
    J['C%d' % (5 + i)] = [('@/VBANK', (x, Y_BUS)), ('@GND', (x, Y_BUS - 3.12))]
for k, x in enumerate(COLS):
    n = k + 1
    J['D%d' % (10 + 2 * k)] = [('1', (x, Y_DA + LED_K)), ('@/VBANK', (x, Y_DA))]
    J['D%d' % (11 + 2 * k)] = [('1', (x, Y_DB + LED_K)), ('@/STR%d_M' % n, (x, Y_DB))]
    J['R%d' % (10 + k)] = [('@/STR%d_K' % n, (x, Y_R - 2.9625)), ('@/SW', (x, Y_R + 2.9625))]
J['Q1'] = [('@/GATE_Q', (X_Q - 2.28, Y_QPIN)), ('@/ISENSE', (X_Q + 2.28, Y_QPIN))]
J['R23'] = [('@/ISENSE', (55.54, 48.0 - DY)), ('@GND', (61.465, 48.0 - DY))]
for ref, a in J.items():
    PADS[ref] = [(s, S(*p)) for s, p in a]

# bank capacitors: radial, 16 mm tall, so 16 mm from the nearest emitter; positive lead toward the strings
Y_CAP = 95.0
# second layout: 2.5 mm further out than the first layout, so that a 16 mm can does not shade the 45 degree beam edge
X_CAP = 36.0
PADS['C3'] = [('1', (X0 - X_CAP, Y_CAP)), ('2', (X0 - X_CAP - 5.0, Y_CAP))]
PADS['C4'] = [('1', (X0 + X_CAP, Y_CAP)), ('2', (X0 + X_CAP + 5.0, Y_CAP))]
# charging resistors right of the strings, their VBANK ends on one collector at X_COLL
X_COLL = 84.5
pair('R2', 91.0, 94.5, '/VBANK', '+15V')
pair('R3', 91.0, 89.5, '/VBANK', '+15V')
pair('R4', 88.04, 85.6, 'GND', '/VBANK', True)           # bleed resistor, below R3's VBANK pad
pair('R103', X_COLL, 86.0, '/VBANK_SNS', '/VBANK', True)  # top of the bank voltage divider, on the collector
# rev O: the clamp diode D4 and a ceramic C23 sit beside the drain tab, so that the turn-off loop (C23, D4, tab, source,
# sense resistor, plane) stays small on two layers. A VBANK feed runs from the bus up the left side and along the top of
# the switched bus to them.
X_FEED, Y_FEED = 42.4, 76.2
pair('D4', 57.9, 75.8, '/VBANK', '/SW')
pair('C23', 52.8, 73.6, 'GND', '/VBANK', True)
# IR ON lamp between the VBANK feed and the strings (VBANK and SW are both there)
pair('D8', 45.0, 86.0, '/SW', '/IR_LED', True)
pair('R39', 45.0, 90.0, '/IR_LED', '/VBANK', True)
# snubber right of the drain tab
pair('R24', 70.6, 75.0, '/SW', '/SNUB')
pair('C22', 74.8, 75.0, '/SNUB', 'GND')
# gate driver right of the MOSFET (gate pin on the right), spaced for hand assembly
PLACE['U1'] = (76.0, 66.0, 0)
pair('R20', 71.2, 65.0, '/GATE_Q', 'Net-(U1-OUTH)')
pair('R21', 71.2, 68.0, '/GATE_Q', 'Net-(U1-OUTL)')
pair('R22', 71.2, 71.2, '/GATE_Q', 'GND')
pair('C21', 74.9, 62.0, 'GND', '/DRV_VDD', True)
pair('C20', 72.3, 60.4, 'GND', '/DRV_VDD', True)
pair('C103', 80.4, 65.05, '/GATE_DRV', '/GATE_LOGIC')
pair('R34', 79.4, 61.6, 'GND', '/GATE_DRV', True)
pair('D7', 70.5, 56.5, 'GND', '/DRV_VDD')
pair('R101', 77.5, 56.5, '/DRV_VDD', '+15V')
PLACE.update({'TP1': (X_COLL, 99.5, 0), 'TP2': (67.28, 62.4, 0), 'TP3': (45.0, 81.6, 0), 'TP4': (59.6, 72.3, 0),
              'TP24': (48.6, 73.0, 0), 'TP5': (62.0, 62.0, 0), 'TP6': (36.5, 80.0, 0)})

# ---------------------------------------------------------------- controller sockets and the parts at its pins
PLACE['J3'] = (pinx(1), Y_OUT, 90)          # rot 90: pins run to the right from pin 1
PLACE['J2'] = (pinx(1), Y_IN, 90)
pair('C41', pinx(1) + 1.27, 41.4, '+3V3', 'GND')            # supply decoupling between the rows at the supply pins
pair('C40', pinx(1) + 1.27, 37.6, '+3V3', 'GND')
pair('C42', pinx(21) + 1.27, 41.4, '+5V', 'GND')
pair('R104', pinx(16), 41.2, 'GND', '/VBANK_SNS', True)     # bottom of the bank voltage divider, at the ADC pin
pair('C104', pinx(16) + 2.4, 36.6, 'GND', '/VBANK_SNS', True)
# radar port 1 clock and data resistors, between the rows at their controller pins (inner row pins 4 to 7)
pair('R40', pinx(4), 41.2, '/R1_DATA', '/I2S_DIN', True)
pair('R43', pinx(5), 37.4, '/R1_BCLK', '/I2S_BCLK', True)
pair('R44', pinx(6), 41.2, '/R1_WS', '/I2S_WS', True)
pair('R100', pinx(7), 37.4, '/R1_MCLK', '/MCLK_MCU', True)
# radar ports along the top edge (rot 90: odd pins in the lower row, pin 1 at the left)
Y_PORT = 6.0                      # fix of the review: 3 mm higher, room for the print of the fuses
PLACE['J14'] = (66.0, Y_PORT, 90)
PLACE['J15'] = (100.0, Y_PORT, 90)
Y_FUSE = 15.6
# each port's three fuses stand upright directly under the supply pins they feed (pins 1, 3 and 5)
pair('F2', 64.9, 15.7, '/R1_15VF', '+15V', True)
pair('F3', 67.5, 15.7, '/R1_5V', '+5V', True)
pair('F4', 70.1, 15.7, '/R1_3V3', '+3V3', True)
# series resistors of +15V_EXP (fix of the review), beside each header
pair('R63', 58.0, 6.6, '/R1_15V', '/R1_15VF', True)
pair('R64', 91.9, 6.6, '/R2_15V', '/R2_15VF', True)
pair('R65', 78.3, 37.4, '/I2S_DIN', 'GND', True)          # pull-down of GPIO4, always fitted
pair('R66', pinx(19), Y_FUSE, '/R2_DIN_MCU', 'GND', True)  # pull-down of GPIO21, always fitted
pair('R61', pinx(4), Y_FUSE, '+3V3', '/I2C_SDA', True)      # I2C pull-ups at the controller pins
pair('R62', pinx(5), Y_FUSE, '+3V3', '/I2C_SCL', True)
pair('F5', 98.9, 15.7, '/R2_15VF', '+15V', True)
pair('F6', 101.5, 15.7, '/R2_5V', '+5V', True)
pair('F7', 104.1, 15.7, '/R2_3V3', '+3V3', True)
pair('R46', pinx(8), Y_FUSE, '/R2_BCLK', '/R2_BCLK_MCU', True)   # port 2 clock and data resistors at their pins
pair('R47', pinx(9), Y_FUSE, '/R2_WS', '/R2_WS_MCU', True)
pair('R45', pinx(17), Y_FUSE, '/R2_MCLK', '/R2_MCLK_MCU', True)
pair('R48', pinx(18), Y_FUSE, '/R2_DATA', '/R2_DIN_MCU', True)

# ---------------------------------------------------------------- flash limiter, SAFE, ARMED, test points (below the controller)
PLACE['U2'] = (92.0, 57.0, 0)
pair('R30', pinx(12), 49.3, '/FLASH_MCU', '/FLASH_CMD', True)    # under the flash pin
pair('R102', pinx(15), 49.3, '/ARM_MCU', '/ARM', True)           # under the arm pin
pair('R31', 85.0, 52.5, 'GND', '/FLASH_CMD')
pair('R32', 85.0, 55.4, 'GND', '/ARM')
pair('R35', 85.0, 59.6, '+3V3', '/RC2')
pair('C34', 85.0, 62.5, 'GND', '/RC2')
pair('C31', 98.2, 51.2, '+3V3', 'GND')
pair('R33', 98.2, 54.2, '/RC1', '+3V3')
pair('C30', 98.2, 57.1, '/RC1', 'GND')
PLACE['U3'] = (107.4, 55.4, 0)
pair('C32', 107.4, 52.4, '+3V3', 'GND')
PLACE['U4'] = (107.4, 60.8, 0)
pair('C33', 107.9, 64.4, '+3V3', 'GND')
pair('R37', 95.0, 64.8, '/OS1_Q', '/OS1_TP', True)
pair('R38', 99.2, 64.8, '/HOLD', '/HOLD_TP', True)
Y_TP = 69.0
PLACE.update({'TP7': (87.0, Y_TP, 0), 'TP10': (90.5, Y_TP, 0), 'TP8': (94.0, Y_TP, 0), 'TP9': (97.5, Y_TP, 0),
              'TP11': (101.0, Y_TP, 0), 'TP27': (104.5, Y_TP, 0), 'TP25': (83.5, 68.5, 0)})     # fix of the review: 3.5 mm apart, room for the numbers
PLACE['J10'] = (89.0, 73.6, 90)            # SAFE: pins run right from pin 1 (ARM)
pair('R36', 99.4, 74.2, '/ARM', '/ARM_LED')
pair('D5', 99.4, 77.4, 'GND', '/ARM_LED')
# sync output and debug header. Second layout: a new arrangement in one row above the radar ports, between the microphone
# block and the radar fuses. These numbers are board coordinates of the second layout less FIRST_YS (block SYNC: no move).
PLACE['J13'] = (109.5, 74.0 - FIRST_YS, 0)
PLACE['U15'] = (122.5, 74.5 - FIRST_YS, 0)
pair('C105', 127.0, 74.5 - FIRST_YS, '+5V', 'GND', True)
pair('R107', 131.0, 74.5 - FIRST_YS, '/SYNC_DRV', '/SYNC_OUT')
PLACE['J12'] = (85.0, 75.0 - FIRST_YS, 90)       # debug header: left of the sync output, outside the radar boxes

# ---------------------------------------------------------------- cameras: A and C left edge, B and D right edge, mirrored
X_CAM = 7.2
PLACE['J4'] = (X_CAM, 53.0, 270)           # pins run down from pin 1; the opening faces the left edge
PLACE['J7'] = (X_CAM, 66.0, 270)
PLACE['J5'] = (W1 - X_CAM, 59.0, 90)        # pins run up from pin 1; the opening faces the right edge
PLACE['J8'] = (W1 - X_CAM, 72.0, 90)
for (jy, fs, st, lk, ser, up, tpf, tps, pd, side) in (
        (53.0, 'A', 'A', 'R51', 'R54', 'R111', 'TP12', 'TP13', None, -1), (66.0, 'C', 'C', 'R53', 'R57', 'R113', 'TP28', 'TP30', 'R59', -1),
        (59.0, 'B', 'B', 'R52', 'R56', 'R112', 'TP22', 'TP14', None, 1), (72.0, 'D', 'D', 'R55', 'R58', 'R114', 'TP29', 'TP31', 'R60', 1)):
    ys = jy + 4.0 * (-side)                 # strobe pin (pin 3): left side runs down from pin 1, right side runs up
    if side < 0:
        x1, x2, x3 = 12.6, 16.6, 20.8
        PLACE[tpf] = (x1, jy, 0)
        pair(lk, x2 + 0.4, jy, '/FSIN_%s' % fs, '/FSIN_%s_CMD' % fs)
        pair(ser, x1 + 0.4, ys, '/STROBE_%s' % st, '/STB_%s' % st)
        pair(up, x1 + 0.4, ys + 2.9, '/STROBE_%s' % st, '+3V3')
        PLACE[tps] = (x2 + 1.2, ys, 0)
        if pd:
            pair(pd, x3 + 1.6, jy + 1.9, '/FSIN_%s_CMD' % fs, 'GND', True)
    else:
        x1, x2, x3 = W1 - 12.6, W1 - 16.6, W1 - 20.8
        PLACE[tpf] = (x1, jy, 0)
        pair(lk, x2 - 0.4, jy, '/FSIN_%s_CMD' % fs, '/FSIN_%s' % fs)
        pair(ser, x1 - 0.4, ys, '/STB_%s' % st, '/STROBE_%s' % st)
        pair(up, x1 - 0.4, ys - 2.9, '+3V3', '/STROBE_%s' % st)
        PLACE[tps] = (x2 - 1.2, ys, 0)
        if pd:
            pair(pd, x3 - 1.6, jy - 1.9, '/FSIN_%s_CMD' % fs, 'GND', True)

# ---------------------------------------------------------------- 15 V USB-C input, left edge below the cameras
Y_PD = 91.0
PLACE['J1'] = (3.45, Y_PD, 270)            # the footprint's PCB edge line on the board edge, opening to the left
PLACE['U10'] = (16.6, Y_PD + 1.0, 180)     # CC and VBUS pins face the receptacle
pair('C9', 21.9, 95.4, '/VBUS', 'GND', True)
pair('R7', 11.2, 96.4, '/PD_CFG', 'GND', True)
pair('C10', 11.2, 86.4, '/VBUS', 'GND', True)
pair('F1', 13.0, 101.5, '/VBUS', '/VIN_F')
pair('D1', 20.2, 102.0, '/VIN_F', '+15V')
pair('D2', 20.2, 106.4, 'GND', '+15V')
pair('C1', 26.0, 105.0, '+15V', 'GND', True)
pair('C2', 29.2, 104.0, '+15V', 'GND', True)          # second layout: upright, clear of U3
pair('R1', 12.0, 81.0, '+15V', '/LED_Z')
pair('D6', 17.6, 81.0, '/LED_Z', '/LED_A')
pair('D3', 22.8, 81.0, '/LED_A', 'GND')

# ---------------------------------------------------------------- microphone and trigger, top left
PLACE['MK1'] = (7.0, 27.0, 0)
for ref, x, y, a, b in (('R77', 13.0, 17.6, '+3V3', '/MIC_VDD'), ('C74', 13.0, 21.0, '/MIC_VDD', 'GND'), ('C75', 13.0, 24.4, '/MIC_VDD', 'GND'),
                        ('R78', 13.0, 27.8, '/MIC_VDD', '/MIC_OUT'), ('C76', 13.0, 31.2, '/MIC_OUT', '/MIC_AP'),
                        ('R87', 19.4, 31.2, '/MIC_VB', '/MIC_AP'), ('R79', 19.4, 17.6, '+3V3', '/MIC_VB'), ('R82', 19.4, 21.0, '/MIC_VB', 'GND'),
                        ('C79', 19.4, 24.4, '/MIC_VB', 'GND'), ('C78', 25.8, 17.6, '+3V3', 'GND'),
                        ('R83', 32.2, 21.0, '/MIC_AN', '/MIC_AMP'), ('C80', 32.2, 24.4, '/MIC_AN', '/MIC_AMP'), ('C77', 32.2, 27.8, '/MIC_AN', '/MIC_AG'),
                        ('R84', 38.6, 21.0, '/MIC_AG', 'GND'), ('R85', 38.6, 24.4, '/MIC_AG', '/MIC_GM'), ('R86', 38.6, 27.8, '/MIC_AG', '/MIC_GH')):
    pair(ref, x, y, a, b)
PLACE['U11'] = (25.8, 26.0, 0)
PLACE['J9'] = (44.6, 21.0, 0)                 # gain header: pins run down from pin 1
PLACE['J6'] = (4.6, 36.0, 0)                  # microphone source: pins run down from pin 1
for ref, x, y, a, b in (('R70', 11.6, 37.4, '/MIC_SIG', '/MIC_IN'), ('R71', 11.6, 40.8, '+3V3', '/MIC_IN'), ('R72', 11.6, 44.2, '/MIC_IN', 'GND'),
                        ('C70', 18.0, 37.4, '/MIC_IN', 'GND'), ('R73', 24.4, 37.4, '+3V3', '/MIC_VH'), ('R75', 24.4, 40.8, '/MIC_VH', '/MIC_VT'),
                        ('R74', 24.4, 44.2, '/MIC_VL', 'GND'), ('C71', 30.8, 37.4, '/MIC_VH', 'GND'), ('C72', 30.8, 40.8, '/MIC_VL', 'GND'),
                        ('R76', 45.6, 36.0, '+3V3', '/MIC_CMP_N'), ('R41', 45.6, 39.4, '/MIC_CMP_N', '/MIC_TRIG_N'), ('C73', 45.6, 42.8, '+5V', 'GND')):
    pair(ref, x, y, a, b)
PLACE['U9'] = (38.4, 39.6, 0)
PLACE['RV1'] = (22.4, 48.0, 0)
PLACE.update({'TP15': (18.0, 41.2, 0), 'TP16': (50.6, 39.4, 0), 'TP23': (52.0, 44.0, 0), 'TP26': (34.0, 46.6, 0)})

# ---------------------------------------------------------------- mounting holes and fiducials: board coordinates of the second layout
NEW = {'H1': (27.3, 5.0, 0), 'H2': (W - 27.3, 5.0, 0), 'H3': (4.5, H - 4.5, 0), 'H4': (W - 4.5, H - 4.5, 0),
       'FID1': (3.0, 30.5, 0), 'FID2': (147.5, 31.0, 0), 'FID3': (72.0, 97.0, 0)}

# ---------------------------------------------------------------- blocks of the second layout (outline.BLOCKS)
_B = {
    'MAIN': ['C3', 'C4', 'C5', 'C6', 'C7', 'C8', 'Q1', 'R23', 'D4', 'C23', 'D8', 'R39', 'R24', 'C22', 'U1', 'R20', 'R21',
             'R22', 'C20', 'C21', 'C103', 'R34', 'D7', 'R101', 'R2', 'R3', 'R4', 'R103', 'TP1', 'TP2', 'TP3', 'TP4', 'TP5', 'TP6', 'TP24',
             'U2', 'U3', 'U4', 'R31', 'R32', 'R35', 'C34', 'C31', 'R33', 'C30', 'C32', 'C33', 'R37', 'R38', 'TP7', 'TP8', 'TP9',
             'TP10', 'TP11', 'TP27', 'TP25', 'J10', 'R36', 'D5'] + ['D%d' % i for i in range(10, 22)] + ['R%d' % i for i in range(10, 16)],
    'CTRL': ['J2', 'J3', 'C40', 'C41', 'C42', 'R104', 'C104', 'R40', 'R43', 'R44', 'R100', 'R65', 'R61', 'R62', 'R45', 'R46', 'R47',
             'R48', 'R66', 'R30', 'R102'],
    'RADAR': ['J14', 'J15', 'F2', 'F3', 'F4', 'F5', 'F6', 'F7', 'R63', 'R64'],
    'MIC': ['MK1', 'J6', 'J9', 'U11', 'U9', 'RV1', 'R70', 'R71', 'R72', 'R73', 'R74', 'R75', 'R76', 'R77', 'R78', 'R79', 'R82', 'R83',
            'R84', 'R85', 'R86', 'R87', 'C70', 'C71', 'C72', 'C73', 'C74', 'C75', 'C76', 'C77', 'C78', 'C79', 'C80', 'TP15', 'TP16',
            'TP23', 'TP26', 'R41'],
    'CAMA': ['J4', 'TP12', 'R51', 'R54', 'R111', 'TP13'], 'CAMC': ['J7', 'TP28', 'R53', 'R57', 'R113', 'TP30', 'R59'],
    'CAMB': ['J5', 'TP22', 'R52', 'R56', 'R112', 'TP14'], 'CAMD': ['J8', 'TP29', 'R55', 'R58', 'R114', 'TP31', 'R60'],
    'PD': ['J1', 'U10', 'C9', 'R7', 'C10', 'F1', 'D1', 'D2', 'C1', 'C2', 'R1', 'D6', 'D3'],
    'SYNC': ['U15', 'C105', 'R107', 'J13', 'J12'],
    'NEW': list(NEW),
}
BLOCK_OF = {r: b for b, refs in _B.items() for r in refs}
SYNC_AT = {}     # ref -> (x, y, turn) in board coordinates, for parts placed one by one after the move
# second layout: short hand-drawn tracks at the flash limiter U2, in board coordinates. The supply pin 16 to C31, pins 10
# and 11 (tied high) together, and the timing net RC1 from pin 15 to R33 and C30. Without them the router cannot reach
# pin 16 and pin 15 together (the controller pins moved 10 mm to the left of the limiter in this layout).
NEW_TRACKS = [('+3V3', (45.53, 57.44), (44.2, 57.44), 0.3), ('+3V3', (44.2, 57.44), (44.2, 58.8), 0.3),
              ('+3V3', (44.2, 58.8), (42.84, 58.8), 0.3), ('+3V3', (45.53, 49.82), (45.53, 51.09), 0.3),
              ('/RC1', (45.53, 56.18), (42.82, 56.18), 0.3), ('/RC1', (42.82, 52.9), (42.82, 56.18), 0.3)]
# fix of the review of the second layout: the gate driver's input /GATE_DRV (after the flash limiter and C103), its
# supply /DRV_VDD and the local part of /GATE_LOGIC are drawn by hand, the same copper as the routed first layout
# (3b9abde) moved with the block. /GATE_DRV is then about 5 mm long and nothing else passes between C103 and R34.
# The branch of /GATE_LOGIC to the sync driver U15 is left to the router.
def _chain(net, w, pts):
    return [(net, a, b, w) for a, b in zip(pts, pts[1:])]
NEW_TRACKS += _chain('/GATE_DRV', 0.25, [(60.6, 47.4), (61.1, 47.0), (61.1, 45.5), (60.64, 44.95), (61.1, 45.1), (62.4, 45.1), (62.86, 44.95)])
NEW_TRACKS += _chain('/DRV_VDD', 0.5, [(65.14, 44.95), (65.5, 45.0), (65.5, 46.7), (65.1, 46.96), (65.5, 47.3), (66.4, 47.3),
                                       (66.4, 53.8), (67.7, 53.8), (67.85, 53.5)])
NEW_TRACKS += _chain('/DRV_VDD', 0.5, [(66.4, 47.8), (66.9, 48.3), (67.3, 48.3), (67.7, 48.56)])
NEW_TRACKS += _chain('/DRV_VDD', 0.5, [(66.4, 53.8), (64.4, 53.8), (64.05, 53.5)])
NEW_TRACKS += _chain('/GATE_LOGIC', 0.25, [(58.56, 44.95), (58.1, 45.5), (48.9, 45.5)])
NEW_TRACKS += _chain('/GATE_LOGIC', 0.25, [(49.5, 41.0), (48.9, 41.6), (48.9, 47.8), (48.3, 48.4), (46.3, 48.4), (45.53, 48.56)])
NEW_TRACKS += _chain('/GATE_LOGIC', 0.25, [(45.53, 48.56), (44.7, 48.4), (44.7, 48.0), (44.1, 47.4), (32.8, 47.4), (32.5, 47.7),
                                           (32.5, 47.8), (32.2, 48.1), (32.0, 48.1), (31.46, 48.25)])

HAND_TRACKS = []
HAND_VIAS = []
# the PD controller's exposed pad is its only ground: two vias in it to the back plane
HAND_VIAS += [('GND', 16.6, Y_PD + 0.1, 0.6, 0.3), ('GND', 16.6, Y_PD + 1.9, 0.6, 0.3)]
# fix of the review: a second ground via at the gate driver's ground pins (pin 4, pin 5)
HAND_TRACKS += [('GND', (77.14, 66.95), (78.7, 66.95), 0.4), ('GND', (77.14, 66.0), (77.14, 66.95), 0.4)]
HAND_VIAS += [('GND', 78.7, 66.95, 0.6, 0.3)]
# gate drive: the three gate resistors' GATE_Q pads on one track, then across to the gate pin, and the gate test point
HAND_TRACKS += [('/GATE_Q', (70.2, 65.0), (70.2, 71.2), 0.5)]
# IR ON lamp: SW down from the end of the switched bus (past TP3), VBANK across from the feed
HAND_TRACKS += [('/SW', (45.0, 85.0), (45.0, 78.5), 0.4), ('/VBANK', (45.0, 91.0), (X_FEED, 91.0), 0.4), ('/IR_LED', (45.0, 87.0), (45.0, 89.0), 0.25)]
# VBANK feed to C23 and the clamp diode, and the diode's SW pad onto the drain tab
HAND_TRACKS += [('/VBANK', (X_FEED, YB), (X_FEED, Y_FEED), 1.5), ('/VBANK', (X_FEED, Y_FEED), (55.9, Y_FEED), 1.5),
                ('/VBANK', (55.9, Y_FEED), (55.9, 75.8), 1.5), ('/VBANK', (52.8, 75.16), (52.8, Y_FEED), 1.0),
                ('/SW', (59.9, 75.8), (62.6, 75.8), 1.5)]
HAND_VIAS += [('GND', 51.0, 72.04, 0.8, 0.4), ('GND', 54.6, 72.04, 0.8, 0.4), ('GND', 77.3, 75.0, 0.8, 0.4)]
HAND_TRACKS += [('GND', (52.8, 72.04), (51.0, 72.04), 0.8), ('GND', (52.8, 72.04), (54.6, 72.04), 0.8), ('GND', (75.8, 75.0), (77.3, 75.0), 0.8)]
# VBANK collector of the charging resistors, bleed resistor and divider
HAND_TRACKS += [('/VBANK', (X_COLL, YB), (X_COLL, 87.0), 1.0), ('/VBANK', (88.04, 89.5), (88.04, 86.6), 0.5)]
for y in (94.5, 89.5):
    HAND_TRACKS.append(('/VBANK', (91.0 - 2.96, y), (X_COLL, y), 1.0))


class Builder:
    def __init__(self, netlist, projdir, template):
        self.comps, self.pins = read_netlist(netlist)
        self.projdir = projdir
        self.board = pcbnew.LoadBoard(template)
        self.board.SetCopperLayerCount(LAYERS)          # rev O: two layers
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
        if fp is None:
            raise SystemExit('footprint not found: %s' % c['fp'])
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

    def sel(self, fp, s):
        pads = [p for p in fp.Pads() if (p.GetNetname() == s[1:] if s.startswith('@') else p.GetNumber() == s)]
        if not pads:
            raise KeyError('%s has no pad %s' % (fp.GetReference(), s))
        return pads

    def place_xy(self, ref, x, y, rot):
        fp = self.load(ref)
        fp.SetPosition(P(x, y))
        fp.SetOrientationDegrees(rot)

    def place_pair(self, ref, cx, cy, first, second, vertical):
        """A two-pad part centred at (cx, cy), the pad on net 'first' on the left (or on top when vertical)."""
        fp = self.load(ref)
        want = (0, -1) if vertical else (-1, 0)
        for rot in (0, 90, 180, 270):
            fp.SetOrientationDegrees(rot)
            fp.SetPosition(P(0, 0))
            a = self.sel(fp, '@' + first)[0].GetPosition()
            b = self.sel(fp, '@' + second)[0].GetPosition()
            dx, dy = a.x - b.x, a.y - b.y
            if (dx < 0 and abs(dy) < 1000) if want == (-1, 0) else (dy < 0 and abs(dx) < 1000):
                mx, my = (a.x + b.x) // 2, (a.y + b.y) // 2
                fp.SetPosition(pcbnew.VECTOR2I(MM(OX) + MM(OX + cx) - mx, MM(OY) + MM(OY + cy) - my))
                return
        raise ValueError('%s: no rotation puts %s %s of %s' % (ref, first, 'above' if vertical else 'left', second))

    def place_pads(self, ref, anchors):
        """Find the rotation and position that put the named pads on their targets."""
        fp = self.load(ref)
        best = None
        for rot in (0, 90, 180, 270):
            fp.SetOrientationDegrees(rot)
            fp.SetPosition(P(0, 0))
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
        return [(pcbnew.ToMM(p.GetPosition().x) - OX, pcbnew.ToMM(p.GetPosition().y) - OY) for p in self.sel(self.fps[ref], s)]

    def led_copper(self, ref, anode_net):
        """Join the outer anode pad to the centre (thermal) pad, both pad 2. Pads are horizontal strips."""
        ks = self.jpad(ref, '1')[0]
        an = sorted(self.jpad(ref, '2'), key=lambda q: abs(q[1] - ks[1]))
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

    def gnd_vias(self, spots, w=0.8):
        for (sx, sy), (x, y) in spots:
            self.track('GND', [(sx, sy), (x, y)], w)
            self.via('GND', x, y)

    # The emitter copper is written in the rev J frame, as in rev N; these put it on this board.
    def jpad(self, ref, s):
        return [self._inv(q) for q in self.padpos(ref, s)]

    @staticmethod
    def _inv(q):
        return (X0 + 50.0 - q[0], YB + 7.0 - q[1])

    def jtrack(self, net, pts, w, **kw):
        self.track(net, [S(*q) for q in pts], w, **kw)

    def power_loop(self):
        # VBANK: one bus across the bottom from bank capacitor to bank capacitor, a drop to each string
        c3, c4 = self.padpos('C3', '1')[0], self.padpos('C4', '1')[0]
        self.track('/VBANK', [c3, (c3[0], YB), (c4[0], YB), c4], 2.5)
        for k, x in enumerate(COLS):
            n = k + 1
            da, db, r = 'D%d' % (10 + 2 * k), 'D%d' % (11 + 2 * k), 'R%d' % (10 + k)
            ka, ca, oa = self.led_copper(da, '/VBANK')
            self.jtrack('/VBANK', [(x, Y_BUS), oa], 2.0)
            kb, cb, ob = self.led_copper(db, '/STR%d_M' % n)
            self.fan('/STR%d_M' % n, ka, ob)
            self.fan('/STR%d_K' % n, kb, self.jpad(r, '@/STR%d_K' % n)[0])
            self.jtrack('/SW', [self.jpad(r, '@/SW')[0], (x, Y_SW)], 1.5)
        # SW: one bus at the ends of the string resistors; the clamp diode drops onto its end; the MOSFET tab hangs off its middle
        self.jtrack('/SW', [(COLS[0], Y_SW), (X_CLAMP, Y_SW)], 2.5)
        tab = self.jpad('Q1', '@/SW')
        ty = sum(q[1] for q in tab) / len(tab)
        for dx in (-1.6, 1.6):
            self.jtrack('/SW', [(X_Q + dx, Y_SW), (X_Q + dx, ty)], 2.5)
        # ISENSE: MOSFET source straight across to the sense resistor
        sx, sy = self.jpad('Q1', '@/ISENSE')[0]
        rx, ry = self.jpad('R23', '@/ISENSE')[0]
        self.jtrack('/ISENSE', [(sx, 49.1 - DY), (rx, 49.1 - DY)], 2.2)
        # ground returns straight into the back plane: sense resistor, bus capacitors (the bank capacitors are through-hole)
        gx, gy = self.padpos('R23', '@GND')[0]
        self.gnd_vias([((gx, gy + dy), (gx - 1.85, gy + dy)) for dy in (-1.1, 0.0, 1.1)])
        for ref in ('C5', 'C6', 'C7', 'C8'):
            gx, gy = self.padpos(ref, '@GND')[0]
            self.gnd_vias([((gx, gy), (gx + 1.75, gy)), ((gx, gy), (gx - 1.75, gy))])
        for ref in ('C3', 'C4'):                          # stitching beside each bank capacitor's ground lead
            gx, gy = self.padpos(ref, '2')[0]
            out = -1 if ref == 'C3' else 1
            self.gnd_vias([((gx, gy), (gx + out * 2.4, gy)), ((gx, gy), (gx, gy - 2.4)), ((gx, gy), (gx, gy + 2.4))])
        # gate: the resistors' common track across to the gate pin, and the gate test point straight above the pin
        g = self.padpos('Q1', '@/GATE_Q')[0]
        self.track('/GATE_Q', [(70.2, g[1]), g], 0.5)
        tp = self.padpos('TP2', '1')[0]
        self.track('/GATE_Q', [tp, (g[0], g[1])], 0.4)
        for net, a, b, w in HAND_TRACKS:
            self.track(net, [a, b], w)
        for net, x, y, dia, drill in HAND_VIAS:
            self.via(net, x, y, dia, drill)

    def outline(self):
        pts = [(XL, 0.0), (XR, 0.0), (XR, H), (XL, H), (XL, 0.0)]
        for a, b in zip(pts, pts[1:]):
            s = pcbnew.PCB_SHAPE(self.board)
            s.SetShape(pcbnew.SHAPE_T_SEGMENT)
            s.SetStart(pcbnew.VECTOR2I(MM(OX + a[0]), MM(_OY0 + a[1]))); s.SetEnd(pcbnew.VECTOR2I(MM(OX + b[0]), MM(_OY0 + b[1])))
            s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(MM(0.1))
            self.board.Add(s)

    def build(self):
        missing = sorted(set(self.comps) - set(BLOCK_OF))
        if missing:
            raise SystemExit('no block for: ' + ' '.join(missing))
        for ref, (x, y, rot) in PLACE.items():
            self.place_xy(ref, x, y, rot)
        for ref, anchors in PADS.items():
            self.place_pads(ref, anchors)
        for ref, (cx, cy, a, b, v) in PAIRS.items():
            self.place_pair(ref, cx, cy, a, b, v)
        for ref in ('J14', 'J15'):                      # fix of the review: 1.1 mm holes for the box header pins
            for pad in self.fps[ref].Pads():
                pad.SetDrillSize(pcbnew.VECTOR2I(MM(1.1), MM(1.1)))
                pad.SetSize(pcbnew.VECTOR2I(MM(1.8), MM(1.8)))
        missing = sorted(set(self.comps) - set(self.fps) - set(NEW))
        if missing:
            raise SystemExit('not placed: ' + ' '.join(missing))
        for ref, fp in self.fps.items():
            r = fp.Reference()
            r.SetTextSize(pcbnew.VECTOR2I(MM(1.0), MM(1.0))); r.SetTextThickness(MM(0.15))
            fp.Value().SetVisible(False)
        self.power_loop()
        self.relocate()
        self.outline()
        for net, (x1, y1), (x2, y2), w in NEW_TRACKS:
            t = pcbnew.PCB_TRACK(self.board)
            t.SetStart(pcbnew.VECTOR2I(MM(OX + x1), MM(_OY0 + y1))); t.SetEnd(pcbnew.VECTOR2I(MM(OX + x2), MM(_OY0 + y2)))
            t.SetWidth(MM(w)); t.SetLayer(pcbnew.F_Cu); t.SetNet(self.net(net)); t.SetLocked(True)
            self.board.Add(t)
        for ref, (x, y, rot) in NEW.items():
            fp = self.load(ref)
            fp.SetPosition(pcbnew.VECTOR2I(MM(OX + x), MM(_OY0 + y)))
            fp.SetOrientationDegrees(rot)
        return self.board

    def relocate(self):
        """Second layout: move each block of the first layout onto this board as one rigid piece (outline.BLOCKS)."""
        def mv(block, p):
            x, y = tf(block, pcbnew.ToMM(p.x) - OX, pcbnew.ToMM(p.y) - _OY0)
            return pcbnew.VECTOR2I(MM(OX + x), MM(_OY0 + y))
        for ref, fp in self.fps.items():
            blk = BLOCK_OF[ref]
            if ref in SYNC_AT:
                x, y, rot = SYNC_AT[ref]
                fp.SetPosition(pcbnew.VECTOR2I(MM(OX + x), MM(_OY0 + y)))
                fp.SetOrientationDegrees(rot)
                continue
            fp.SetPosition(mv(blk, fp.GetPosition()))
            fp.SetOrientationDegrees(fp.GetOrientationDegrees() + turn_of(blk))

        pd_vias = [(16.6, Y_PD + 0.1 + FIRST_YS), (16.6, Y_PD + 1.9 + FIRST_YS)]

        def block_at(p):        # hand-drawn copper: the two vias in the USB-C input's PD controller pad, else the strobe block
            x, y = pcbnew.ToMM(p.x) - OX, pcbnew.ToMM(p.y) - _OY0
            return 'PD' if any(abs(x - u) < 0.05 and abs(y - v) < 0.05 for u, v in pd_vias) else 'MAIN'
        for t in self.board.GetTracks():
            if t.Type() == pcbnew.PCB_VIA_T:
                t.SetPosition(mv(block_at(t.GetPosition()), t.GetPosition()))
            else:
                blk = block_at(t.GetStart())
                s, e = mv(blk, t.GetStart()), mv(blk, t.GetEnd())
                t.SetStart(s); t.SetEnd(e)


if __name__ == '__main__':
    netlist, projdir, out = sys.argv[1:4]
    b = Builder(netlist, projdir, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'empty.kicad_pcb'))
    board = b.build()
    pcbnew.SaveBoard(out, board)
    print('footprints', len(b.fps), 'nets', len(b.nets), 'tracks', len(board.GetTracks()))
