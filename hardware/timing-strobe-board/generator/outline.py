"""Board outline of the current revision (rev O, second layout), shared by pcbgen.py, route.py, finish.py, pcbcheck.py,
netcheck.py, positions.py, shading.py, twolayer_check.py and fab.sh. All board coordinates in the scripts are
millimetres from the board's top-left corner, front view, y down.

Second layout (owner's decision of 18 December 2026): the board hangs between the cameras the right way up, so the IR
emitters are at the TOP edge, camera ports A and C at the RIGHT edge (camera A side), B and D at the LEFT edge, and the
three USB-C plugs (J1 and the controller board) leave at the LEFT edge. The board is wide and low: 150 x 100 mm.

The placement tables of pcbgen.py (and some areas in route.py and finish.py) keep the numbers of the first rev O layout
('first-layout table coordinates': 4 mm above the first layout's board coordinates, on a 130 x 114 mm board). Each part
belongs to one block, and each block is moved as one rigid piece onto this board by tf(): a turn of 0 or 180 degrees and
a shift. Thus the copper of the strobe loop keeps its exact shape."""
REV = 'O'
OX, OY = 100.0, 100.0          # board origin on the KiCad page
W, H = 150.0, 100.0            # second layout: 150 x 100 mm (owner's limit: 190 x 190 mm, for a 200 x 200 mm hot plate)
XL, XR = 0.0, W                # left and right board edges
LAYERS = 2                     # rev O: two copper layers (front, back)

FIRST_YS = 4.0                 # first layout: its table coordinates are 4 mm above its board coordinates

# block: (turn in degrees, counter-clockwise as KiCad counts it; shift x; shift y), applied to first-layout board coordinates
BLOCKS = {
    'MAIN': (180, 140.0, 114.0),   # strobe, gate driver, flash limiter: emitter rows centred at x 75, 16 mm below the top
    'CTRL': (180, 130.0, 114.0),   # controller sockets and the parts at its pins: USB end at the left edge
    'CAMA': (180, 150.0, 66.5),    # camera A: right edge, top
    'CAMC': (180, 150.0, 95.5),    # camera C: right edge, below camera A
    'CAMB': (180, 130.0, 66.5),    # camera B: left edge, top
    'CAMD': (180, 130.0, 95.5),    # camera D: left edge, below camera B
    'PD':   (0, 0.0, -56.0),       # 15 V USB-C input: left edge, below the cameras, J1 still opens to the left
    'MIC':  (180, 150.3, 87.7),    # microphone and trigger: right side, below camera C
    'RADAR': (180, 197.0, 102.2),  # radar ports: bottom edge, right of the controller's antenna
    'SYNC': (0, 0.0, 0.0),         # sync output and debug header: placed in board coordinates (pcbgen.py), above the radar ports
    'NEW':  (0, 0.0, 0.0),         # parts placed directly in board coordinates (holes, fiducials)
}


def _turn(a, x, y):
    a %= 360
    if a == 0:
        return x, y
    if a == 180:
        return -x, -y
    if a == 90:
        return y, -x
    if a == 270:
        return -y, x
    raise ValueError(a)


def tf(block, x, y):
    """First-layout board coordinates of a point of this block -> board coordinates."""
    a, sx, sy = BLOCKS[block]
    u, v = _turn(a, x, y)
    return u + sx, v + sy


def tft(block, x, y):
    """First-layout table coordinates (pcbgen.py's numbers) -> board coordinates."""
    return tf(block, x, y + FIRST_YS)


def tf_rect(block, r, table=True):
    """A rectangle (x1, y1, x2, y2) of first-layout coordinates -> board coordinates (x1 < x2, y1 < y2)."""
    f = tft if table else tf
    (a, b), (c, d) = f(block, r[0], r[1]), f(block, r[2], r[3])
    return (min(a, c), min(b, d), max(a, c), max(b, d))


def turn_of(block):
    return BLOCKS[block][0]
