#!/usr/bin/env python3
"""look.py <board> <out-prefix> : bare-board pictures (no 3D models) of the front and the back, for checking by eye."""
import sys, os, subprocess, tempfile
import pcbnew
src, prefix = sys.argv[1:3]
with tempfile.TemporaryDirectory() as tmp:
    b = pcbnew.LoadBoard(src)
    for fp in b.GetFootprints():
        fp.Models().clear()
    bare = os.path.join(tmp, 'bare.kicad_pcb')
    pcbnew.SaveBoard(bare, b)
    for side, n in (('top', 'front'), ('bottom', 'back')):
        subprocess.run(['kicad-cli', 'pcb', 'render', '--side', side, '--width', '1800', '--height', '1560', '--quality', 'high',
                        '-o', '%s-%s.png' % (prefix, n), bare], check=True, capture_output=True)
print('done', prefix)
