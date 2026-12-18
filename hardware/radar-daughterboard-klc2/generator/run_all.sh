#!/bin/sh
# run_all.sh : netlist -> placed board -> routed -> finished -> project board -> checks. Prints a short summary.
# Run sch.sh first (it writes out/board.net). KPYTHON runs the scripts that need KiCad's Python module (pcbnew).
# Set KICAD_FOOTPRINT_DIR when KiCad's footprints are not in /usr/share/kicad/footprints. On Windows: . ./env.sh first.
export PYTHONHASHSEED=0
KPY=${KPYTHON:-python3}
N=radar-daughterboard-klc2
cd "$(dirname "$0")"
mkdir -p pcb
"$KPY" pcbgen.py out/board.net .. pcb/placed.kicad_pcb | tail -1
"$KPY" court.py pcb/placed.kicad_pcb | tail -1
"$KPY" route.py pcb/placed.kicad_pcb pcb/routed.kicad_pcb > out/route.log 2>&1; tail -1 out/route.log
"$KPY" dangle.py pcb/routed.kicad_pcb pcb/r2.kicad_pcb | tail -2
"$KPY" finish.py pcb/r2.kicad_pcb pcb/final.kicad_pcb > out/finish.log 2>&1; grep -c "PRINT" out/finish.log; grep "^labels" out/finish.log
"$KPY" fields.py out/board.net pcb/final.kicad_pcb | tail -1
cp pcb/final.kicad_pcb ../$N.kicad_pcb
cp ../../timing-strobe-board/timing-strobe-board.kicad_dru ../$N.kicad_dru
"$KPY" projset.py ../$N.kicad_pro >/dev/null 2>&1
# the board is saved with KiCad's own zone fill; then checked again as saved, without a refill
kicad-cli pcb drc --severity-all --refill-zones --save-board --schematic-parity -o out/drc.rpt ../$N.kicad_pcb | tail -1
kicad-cli pcb drc --severity-all --schematic-parity -o out/drc-norefill.rpt ../$N.kicad_pcb | tail -1
grep -E "Found" out/drc.rpt; grep -E "Found" out/drc-norefill.rpt
"$KPY" compare.py out/board.net ../$N.kicad_pcb | tail -1
