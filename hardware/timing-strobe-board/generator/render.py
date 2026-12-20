#!/usr/bin/env python3
"""render.py <board.kicad_pcb> <out-prefix> : pictures of the finished board with kicad-cli's 3D renderer (rev O).
  <prefix>-front.png, <prefix>-back.png       : with the parts (3D models of KiCad's library)
  <prefix>-bare-front.png, <prefix>-bare-back.png : the bare board (copper under the mask, pads, print), no parts
Run with KiCad's Python (it uses pcbnew to make the bare copy). kicad-cli must be on the PATH."""
import sys, os, subprocess, tempfile
import pcbnew

src, prefix = sys.argv[1:3]
W, Hh = 3000, 2000          # second layout: 150 x 100 mm


def render(board, side, out):
    subprocess.run(['kicad-cli', 'pcb', 'render', '--side', side, '--width', str(W), '--height', str(Hh), '--quality', 'high',
                    '--background', 'opaque', '-o', out, board], check=True, capture_output=True)


render(src, 'top', prefix + '-front.png')
render(src, 'bottom', prefix + '-back.png')
with tempfile.TemporaryDirectory() as tmp:
    b = pcbnew.LoadBoard(src)
    for fp in b.GetFootprints():
        fp.Models().clear()
    bare = os.path.join(tmp, 'bare.kicad_pcb')
    pcbnew.SaveBoard(bare, b)
    render(bare, 'top', prefix + '-bare-front.png')
    render(bare, 'bottom', prefix + '-bare-back.png')
print('rendered', prefix)
