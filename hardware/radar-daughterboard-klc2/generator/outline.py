"""Board outline of the K-LC2 radar daughterboard, shared by pcbgen.py, route.py, finish.py and fab.sh.
All coordinates in the scripts are millimetres from the board's top-left corner, front view, y down."""
REV = 'A'
OX, OY = 100.0, 100.0          # board origin on the KiCad page
W, H = 76.0, 62.0              # inside JLCPCB's 100 x 100 mm price tier
YS = 0.0                       # (the main board's scripts use a shift here; this board has none)
XL, XR = 0.0, W
LAYERS = 2
