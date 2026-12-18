"""Board outline of the current revision (rev O), shared by pcbgen.py, route.py, finish.py, pcbcheck.py and measure.py.
All coordinates in the scripts are millimetres from the board's top-left corner, front view, y down."""
REV = 'O'
OX, OY = 100.0, 100.0          # board origin on the KiCad page
W, H = 130.0, 114.0            # rev O: 130 x 114 mm (owner's limit: 190 x 190 mm, for a 200 x 200 mm hot plate)
YS = 4.0                       # rev O fix of the review: 4 mm added at the top for the print; pcbgen.py's tables keep their numbers
                               # and are moved down by YS (route.py and finish.py use board coordinates, top edge = 0)
XL, XR = 0.0, W                # left and right board edges
LAYERS = 2                     # rev O: two copper layers (front, back)
