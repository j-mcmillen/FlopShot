"""Board outline of the current revision (rev O), shared by pcbgen.py, route.py, finish.py, pcbcheck.py and measure.py.
All coordinates in the scripts are millimetres from the board's top-left corner, front view, y down."""
REV = 'O'
OX, OY = 100.0, 100.0          # board origin on the KiCad page
W, H = 130.0, 110.0            # rev O: 130 x 110 mm (owner's limit: 190 x 190 mm, for a 200 x 200 mm hot plate)
XL, XR = 0.0, W                # left and right board edges
LAYERS = 2                     # rev O: two copper layers (front, back)
