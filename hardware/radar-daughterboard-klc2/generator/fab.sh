#!/bin/sh
# fab.sh : fabrication files of the committed board, into ../fab/ (two layers, no assembly service).
# Gerbers and drill files for the bare board and the front stencil (F_Paste), the kit parts list with LCSC numbers,
# a placement aid (positions of the surface-mount parts), and ../docs/bom.csv. Run sch.sh first (out/board.net).
PY=${PYTHON:-python3}
cd "$(dirname "$0")"
N=radar-daughterboard-klc2; D=../fab
rm -rf ../fab/gerbers; rm -f ../fab/kit-parts-list.csv ../fab/placement-smd-front.csv ../fab/radar-daughterboard-klc2-gerbers.zip
mkdir -p $D/gerbers                  # fab/README.txt is kept
cp ../$N.kicad_pcb $D/$N.kicad_pcb
kicad-cli pcb export gerbers -l F.Cu,B.Cu,F.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts -o $D/gerbers/ $D/$N.kicad_pcb 2>&1 | tail -1
kicad-cli pcb export drill --format excellon --excellon-separate-th --excellon-units mm -o $D/gerbers/ $D/$N.kicad_pcb 2>&1 | tail -1
kicad-cli pcb export pos --format csv --units mm --side front --smd-only -o $D/placement-smd-front.csv $D/$N.kicad_pcb 2>&1 | tail -1
rm -f $D/gerbers/*.gbrjob $D/$N.kicad_pcb $D/*.kicad_prl
# positions from the upper-left corner of the board, y down (kicad-cli gives page coordinates with y up)
$PY -c "
import csv, sys
sys.path.insert(0, '.')
from outline import OX, OY
rows = list(csv.reader(open('$D/placement-smd-front.csv')))
out = [['Ref', 'Val', 'Package', 'X from left edge mm', 'Y from top edge mm (down)', 'Rotation deg (counter-clockwise)', 'Side']]
for r in rows[1:]:
    out.append([r[0], r[1], r[2], '%.2f' % (float(r[3]) - OX), '%.2f' % (-float(r[4]) - OY), r[5], r[6]])
csv.writer(open('$D/placement-smd-front.csv', 'w', newline='')).writerows(out)
"
(cd $D/gerbers && $PY -c "import zipfile, os; z = zipfile.ZipFile('../$N-gerbers.zip', 'w', zipfile.ZIP_DEFLATED); [z.write(f) for f in sorted(os.listdir('.'))]")
$PY bom.py out/board.net ../docs/bom.csv
$PY kit.py out/board.net lcsc_prices.csv $D/kit-parts-list.csv
ls $D/gerbers | wc -l; ls $D
