#!/usr/bin/env python3
"""Picture of the finished board as it would look made: green solder mask, white print, tinned pads.
Usage: python3 mock.py <board.kicad_pcb> <out-prefix>   ->  <out-prefix>-front.png, <out-prefix>-back.png"""
import subprocess, sys, os, tempfile
import numpy as np
from PIL import Image

W = 2400


def layer(board, name, mirror, tmp):
    svg = os.path.join(tmp, name.replace('.', '_') + '.svg')
    png = svg[:-4] + '.png'
    cmd = ['kicad-cli', 'pcb', 'export', 'svg', '--page-size-mode', '2', '--exclude-drawing-sheet', '--black-and-white',
           '-l', name + ',Edge.Cuts', '-o', svg, board]
    if mirror:
        cmd.insert(4, '--mirror')
    subprocess.run(cmd, check=True, capture_output=True)
    subprocess.run(['rsvg-convert', '-w', str(W), '-b', 'white', svg, '-o', png], check=True)
    return np.asarray(Image.open(png).convert('L'), dtype=np.float32) / 255.0


def side(board, s, out):
    with tempfile.TemporaryDirectory() as tmp:
        cu, mask, silk = (1 - layer(board, s + n, s == 'B', tmp) for n in ('.Cu', '.Mask', '.SilkS'))
        edge = 1 - layer(board, 'Edge.Cuts', s == 'B', tmp)
    cu, mask, silk = (np.clip(a - edge, 0, 1) for a in (cu, mask, silk))
    img = np.empty(cu.shape + (3,), dtype=np.float32)
    img[:] = (0.05, 0.30, 0.16)                                  # bare board under mask
    def mix(a, colour):
        img[:] = img * (1 - a[..., None]) + np.array(colour, dtype=np.float32) * a[..., None]
    mix(cu, (0.09, 0.42, 0.23))                                  # copper under mask
    mix(silk * (1 - mask), (0.96, 0.96, 0.94))                   # print
    mix(mask * cu, (0.80, 0.80, 0.78))                           # tinned pads
    mix(mask * (1 - cu), (0.62, 0.55, 0.36))                     # bare laminate in mask openings
    Image.fromarray((img * 255).astype(np.uint8)).save(out)


if __name__ == '__main__':
    side(sys.argv[1], 'F', sys.argv[2] + '-front.png')
    side(sys.argv[1], 'B', sys.argv[2] + '-back.png')
