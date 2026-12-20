#!/bin/sh
# sch.sh : schematic -> netlist -> checks -> PDF for the K-LC2 radar daughterboard. Prints a short summary.
# PYTHON runs the plain scripts. Set KICAD_SYMBOL_DIR when KiCad's symbols are not in /usr/share/kicad/symbols.
PY=${PYTHON:-python3}
cd "$(dirname "$0")"
N=radar-daughterboard-klc2
$PY design.py out | tail -2
cp ../GolfSim.kicad_sym ../sym-lib-table ../fp-lib-table out/ && rm -rf out/GolfSim.pretty && cp -r ../GolfSim.pretty out/
kicad-cli sch export netlist --format kicadsexpr -o out/board.net out/$N.kicad_sch >/dev/null
$PY verify.py out | tail -4
cp out/$N.kicad_sch ..
kicad-cli sch erc --severity-all -o out/erc.rpt ../$N.kicad_sch | tail -2
kicad-cli sch export pdf -o ../docs/$N-schematic.pdf ../$N.kicad_sch >/dev/null
