"""jlcfab.py <bom.csv> <board.kicad_pcb> <pos.csv from kicad-cli> <outdir> : the two files JLCPCB's assembly order asks for,
for the surface-mount parts that are fitted, and a list of everything left to fit by hand.
Rotations: KiCad and JLCPCB draw some packages a quarter or half turn apart. ROT holds the usual corrections; the
placement preview on JLCPCB's order page is the check that counts."""
import sys, csv, re, pcbnew
bomf, brdf, posf, out = sys.argv[1:5]
# The JNJ 3838 emitter: JLCPCB's footprint for C19185848 has its three pads side by side, pad 1 (anode, beside the "+" mark)
# on the left and pad 3 (cathode) on the right. The footprint here has the pads one above the other with the cathode on top.
# A quarter turn counter-clockwise puts JLCPCB's pad 3 on the cathode land. Checked against JLCPCB's part page on
# 6 December 2026; not yet checked in the placement preview.
ROT = [(r'^SOT-23', 180), (r'^SOIC-', 270), (r'^TSSOP-', 270), (r'^VSSOP-', 270), (r'^ESSOP-', 270), (r'^CP_Elec_', 180),
       (r'^LED_JNJ_3838', 90)]
b = pcbnew.LoadBoard(brdf)
smd = {fp.GetReference() for fp in b.GetFootprints() if fp.GetAttributes() & pcbnew.FP_SMD}
rows = list(csv.DictReader(open(bomf)))
pos = {r['Ref']: r for r in csv.DictReader(open(posf))}
fit, hand = [], []
for r in rows:
    refs = r['References'].split()
    if r['Fit'] != 'yes':
        if r['References'].startswith('A1'): hand.append((r, refs, 'radar module, not stocked by JLCPCB'))
        continue
    s = [x for x in refs if x in smd]; t = [x for x in refs if x not in smd]
    if s and r['LCSC']: fit.append((r, s))
    elif s: hand.append((r, s, 'no JLCPCB part number'))
    if t and r['Value'] != 'Tooling': hand.append((r, t, 'through-hole'))
with open(out + '/jlcpcb-bom.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['Comment', 'Designator', 'Footprint', 'JLCPCB Part #'])
    for r, s in fit: w.writerow([r['Value'] + (' ' + r['MPN'] if r['MPN'] else ''), ','.join(s), r['Footprint'], r['LCSC']])
n = 0
with open(out + '/jlcpcb-cpl.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['Designator', 'Mid X', 'Mid Y', 'Layer', 'Rotation'])
    for r, s in fit:
        for ref in s:
            p = pos[ref]; rot = float(p['Rot'])
            for pat, d in ROT:
                if re.match(pat, p['Package']): rot = (rot + d) % 360
            w.writerow([ref, '%.4fmm' % float(p['PosX']), '%.4fmm' % float(p['PosY']), 'Top', '%g' % rot]); n += 1
with open(out + '/fit-by-hand.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['References', 'Qty', 'Value', 'Footprint', 'MPN', 'LCSC', 'Why'])
    for r, s, why in hand: w.writerow([' '.join(s), len(s), r['Value'], r['Footprint'], r['MPN'], r['LCSC'], why])
joints = 0
for fp in b.GetFootprints():
    if fp.GetReference() in {x for _, s in fit for x in s}: joints += len([p for p in fp.Pads() if p.GetNumber()])
basic = None
print('assembled by JLCPCB: %d part types, %d parts, about %d solder joints; by hand: %d lines, %d parts' % (
    len(fit), n, joints, len(hand), sum(len(s) for _, s, _ in hand)))
