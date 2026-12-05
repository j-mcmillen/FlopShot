#!/bin/sh
# render.sh <board> <outprefix>  : front and back views as PNG, plus silkscreen-only views
B=$1; O=$2
kicad-cli pcb export svg --page-size-mode 2 --exclude-drawing-sheet -l F.Cu,F.SilkS,Edge.Cuts -o $O-front.svg $B >/dev/null 2>&1
kicad-cli pcb export svg --page-size-mode 2 --exclude-drawing-sheet --mirror -l B.Cu,B.SilkS,Edge.Cuts -o $O-back.svg $B >/dev/null 2>&1
kicad-cli pcb export svg --page-size-mode 2 --exclude-drawing-sheet --black-and-white -l F.SilkS,F.Mask,Edge.Cuts -o $O-silk-front.svg $B >/dev/null 2>&1
kicad-cli pcb export svg --page-size-mode 2 --exclude-drawing-sheet --black-and-white --mirror -l B.SilkS,B.Mask,Edge.Cuts -o $O-silk-back.svg $B >/dev/null 2>&1
for v in front back silk-front silk-back; do rsvg-convert -w 2400 -b white $O-$v.svg -o $O-$v.png; done
