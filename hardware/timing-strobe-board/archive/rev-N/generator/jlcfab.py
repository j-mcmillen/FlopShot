"""jlcfab.py <bom.csv> <board.kicad_pcb> <pos.csv from kicad-cli> <outdir> : the two files JLCPCB's assembly order asks for,
for the surface-mount parts that are fitted, and a list of everything left to fit by hand.

Rotations and positions (rev N). JLCPCB turns ITS OWN footprint for a part number counter-clockwise by the rotation in the
placement file, and puts ITS footprint's origin at the file's position. Its footprint can be drawn a quarter or half turn from
KiCad's, with its origin somewhere else, and it has several footprints for one package name. So the corrections here are keyed
on the JLCPCB part number, not on the package. Each entry was worked out on 6 December 2026 from JLCPCB's footprint data for
that part number (pad positions and pin names) against the KiCad footprint. Up to rev M the corrections went by package name,
which reversed both bank capacitors and misplaced five other parts.

FIX: part number -> (degrees to add to KiCad's rotation, (x, y) of JLCPCB's origin in the KiCad footprint's own frame, mm,
x to the right and y up, footprint not rotated). CHECKED: polarised or many-pin parts that need no correction.
A part that is in neither table is reported: look up its JLCPCB footprint before trusting its line.
The placement preview on JLCPCB's order page is still the check that counts."""
import sys, csv, re, math, pcbnew
bomf, brdf, posf, out = sys.argv[1:5]
FIX = {
    'C16360': (180, None), 'C7972': (180, None), 'C7484': (180, None),     # U4, U11, U15: SOT-23-5, JLCPCB footprint "-BR"
    'C2676982': (270, None), 'C403721': (270, None),                       # U1, U3: SOT-23-6, JLCPCB footprint "-BL"
    'C352969': (270, None),                                                # U2, U5: VSSOP-8
    'C7955': (270, None), 'C57639': (270, None),                           # U9, U12: SOIC-8
    'C42459160': (270, None),                                              # U10: ESSOP-10
    'C55513': (270, None),                                                 # U13: TSSOP-14
    'C19185848': (90, None),                                               # D10 to D21: JLCPCB's pads run 1, 2, 3 left to right, 3 = cathode
    'C265102': (180, None),                                                # J4, J5: side-entry JST
    'C720648': (270, None),                                                # RV1: trimmer
    'C99124': (0, (-1.89, 0.0)), 'C58069': (0, (-1.89, 0.0)),              # Q1, U14: TO-252, JLCPCB's origin is between the leads and the tab
    'C5143397': (0, (0.0, 1.43)),                                          # J1: USB-C receptacle
}
CHECKED = {'C401766',                    # C3, C4: positive pad at the left in both libraries: no half turn
           'C8678', 'C115250',           # D1, D4, D2: SMA, pad 1 = cathode at the left in both
           'C19077409', 'C19077410',     # D6, D7: SOD-123
           'C89811', 'C2286',            # D3, D5: 0603 lamps (JLCPCB numbers D5's pads the other way; the cathode is on the same side)
           'C481300',                    # MK1: microphone
           'C883141'}                    # F1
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
merged = {}                                  # one line for each JLCPCB part number
for r, s in fit:
    m = merged.setdefault(r['LCSC'], [r['Value'] + (' ' + r['MPN'] if r['MPN'] else ''), [], r['Footprint']])
    m[1] += s
with open(out + '/jlcpcb-bom.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['Comment', 'Designator', 'Footprint', 'JLCPCB Part #'])
    for num, (comment, refs, fpn) in merged.items(): w.writerow([comment, ','.join(refs), fpn, num])
n = 0; unchecked = set()
with open(out + '/jlcpcb-cpl.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['Designator', 'Mid X', 'Mid Y', 'Layer', 'Rotation'])
    for r, s in fit:
        for ref in s:
            p = pos[ref]; krot = float(p['Rot']); x, y = float(p['PosX']), float(p['PosY'])
            add, off = FIX.get(r['LCSC'], (0, None))
            if off:                      # move from KiCad's anchor to JLCPCB's origin
                c, sn = math.cos(math.radians(krot)), math.sin(math.radians(krot))
                x, y = x + off[0] * c - off[1] * sn, y + off[0] * sn + off[1] * c
            npads = len([q for q in b.FindFootprintByReference(ref).Pads() if q.GetNumber()])
            if r['LCSC'] not in FIX and r['LCSC'] not in CHECKED and (npads > 2 or not re.match(r'^(R|C|F)\d', ref)):
                unchecked.add('%s (%s)' % (ref, r['LCSC']))
            w.writerow([ref, '%.4fmm' % x, '%.4fmm' % y, 'Top', '%g' % ((krot + add) % 360)]); n += 1
with open(out + '/fit-by-hand.csv', 'w', newline='') as f:
    w = csv.writer(f); w.writerow(['References', 'Qty', 'Value', 'Footprint', 'MPN', 'LCSC', 'Why'])
    for r, s, why in hand: w.writerow([' '.join(s), len(s), r['Value'], r['Footprint'], r['MPN'], r['LCSC'], why])
joints = 0
for fp in b.GetFootprints():
    if fp.GetReference() in {x for _, s in fit for x in s}: joints += len([p for p in fp.Pads() if p.GetNumber()])
basic = None
print('assembled by JLCPCB: %d part numbers, %d parts, about %d solder joints; by hand: %d lines, %d parts' % (
    len(merged), n, joints, len(hand), sum(len(s) for _, s, _ in hand)))
print('parts with no rotation check on file:', ', '.join(sorted(unchecked)) or 'none')
