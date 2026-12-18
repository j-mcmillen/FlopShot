#!/bin/sh
# sch.sh : schematic -> netlist -> checks -> PDF, for the current revision. Prints a short summary.
# PYTHON runs the plain scripts. Set KICAD_SYMBOL_DIR when KiCad's symbols are not in /usr/share/kicad/symbols.
PY=${PYTHON:-python3}
cd "$(dirname "$0")"
$PY design.py out | tail -2
cp ../GolfSim.kicad_sym ../sym-lib-table ../fp-lib-table out/ && rm -rf out/GolfSim.pretty && cp -r ../GolfSim.pretty out/
kicad-cli sch export netlist --format kicadsexpr -o out/board.net out/timing-strobe-board.kicad_sch >/dev/null
$PY verify.py out | tail -4
cp out/timing-strobe-board.kicad_sch ..
kicad-cli sch erc --severity-all -o out/erc.rpt ../timing-strobe-board.kicad_sch | head -1
kicad-cli sch export pdf -o ../docs/timing-strobe-board-schematic.pdf ../timing-strobe-board.kicad_sch >/dev/null
