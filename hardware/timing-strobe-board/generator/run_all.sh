#!/bin/sh
# run_all.sh : placed board -> routed -> finished -> checks. Prints a short summary.
export PYTHONHASHSEED=0
cd "$(dirname "$0")"
python3 pcbgen.py out/board.net pcb pcb/placed.kicad_pcb | tail -1
python3 pcbcheck.py pcb/placed.kicad_pcb | tail -4
python3 route.py pcb/placed.kicad_pcb pcb/routed.kicad_pcb > out/route.log 2>&1; tail -1 out/route.log
python3 dangle.py pcb/routed.kicad_pcb pcb/routed.kicad_pcb | tail -1
python3 finish.py pcb/routed.kicad_pcb pcb/final.kicad_pcb > out/finish.log 2>&1; tail -4 out/finish.log | cut -c1-400; grep -c "PRINT" out/finish.log
python3 projset.py pcb/final.kicad_pro pcb/final.kicad_pro >/dev/null 2>&1
python3 drc.py pcb/final.kicad_pcb | tail -2
python3 compare.py out/board.net pcb/final.kicad_pcb | tail -1
