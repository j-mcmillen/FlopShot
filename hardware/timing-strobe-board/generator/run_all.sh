#!/bin/sh
# run_all.sh : netlist -> placed board -> routed -> finished -> checks, for rev O (second layout). Prints a short summary.
# KPYTHON runs the scripts that need KiCad's Python module (pcbnew); on Linux this is python3.
# Set KICAD_FOOTPRINT_DIR when KiCad's footprints are not in /usr/share/kicad/footprints.
export PYTHONHASHSEED=0
KPY=${KPYTHON:-python3}
cd "$(dirname "$0")"
mkdir -p pcb
$KPY pcbgen.py out/board.net .. pcb/placed.kicad_pcb | tail -1
$KPY pcbcheck.py pcb/placed.kicad_pcb | tail -4
$KPY route.py pcb/placed.kicad_pcb pcb/routed.kicad_pcb > out/route.log 2>&1; grep -v "assert" out/route.log | tail -2
$KPY dangle.py pcb/routed.kicad_pcb pcb/routed.kicad_pcb | tail -2
$KPY finish.py pcb/routed.kicad_pcb pcb/final.kicad_pcb out/board.net > out/finish.log 2>&1 || { grep -A20 "CHECK FAILED" out/finish.log; exit 1; }
grep -c "PRINT" out/finish.log; grep "^labels\|^pin list" out/finish.log
$KPY fields.py out/board.net pcb/final.kicad_pcb | tail -1
cp ../timing-strobe-board.kicad_dru pcb/final.kicad_dru
$KPY projset.py pcb/final.kicad_pro ../timing-strobe-board.kicad_pro >/dev/null 2>&1
kicad-cli pcb drc --severity-all --refill-zones --save-board -o out/drc.rpt pcb/final.kicad_pcb | tail -1    # rev O: the board is saved with KiCad's own fill
kicad-cli pcb drc --severity-all -o out/drc-norefill.rpt pcb/final.kicad_pcb | tail -1
grep -E "Found" out/drc-norefill.rpt | head -1
grep -E "Found|unconnected" out/drc.rpt | head -4
$KPY compare.py out/board.net pcb/final.kicad_pcb | tail -1
$KPY shading.py pcb/final.kicad_pcb | tail -1      # second layout: no part shades the emitters inside 45 degrees
$KPY netcheck.py pcb/final.kicad_pcb | tail -1     # review of the second layout: gate drive, antenna area, back chains
