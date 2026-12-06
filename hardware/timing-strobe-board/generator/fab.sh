#!/bin/sh
# fab.sh <rev letter> : fabrication files for the finished board, into out/fab<rev>/
R=$1; D=out/fab$R; N=timing-strobe-board-rev$R
rm -rf $D; mkdir -p $D/gerbers
cp pcb/final.kicad_pcb $D/$N.kicad_pcb
kicad-cli pcb export gerbers -l F.Cu,In1.Cu,In2.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts -o $D/gerbers/ $D/$N.kicad_pcb 2>&1 | tail -1
kicad-cli pcb export drill --format excellon --excellon-separate-th --excellon-units mm -o $D/gerbers/ $D/$N.kicad_pcb 2>&1 | tail -1
kicad-cli pcb export pos --format csv --units mm --side both -o $D/pos-all.csv $D/$N.kicad_pcb 2>&1 | tail -1
rm -f $D/gerbers/*.gbrjob $D/$N.kicad_pcb
(cd $D/gerbers && zip -q ../$N-gerbers.zip *)
python3 bom.py out/board.net out/bom.csv
python3 jlcfab.py out/bom.csv pcb/final.kicad_pcb $D/pos-all.csv $D
ls $D/gerbers | wc -l; ls $D
