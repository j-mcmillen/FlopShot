#!/bin/sh
# view.sh <board> <out.png> : placement view (copper, courtyards, fab outlines, references)
kicad-cli pcb export svg --page-size-mode 2 --exclude-drawing-sheet -l F.Cu,F.CrtYd,F.Fab,F.SilkS,Edge.Cuts -o /tmp/view.svg $1 >/dev/null 2>&1
rsvg-convert -w ${3:-1800} -b white /tmp/view.svg -o $2
