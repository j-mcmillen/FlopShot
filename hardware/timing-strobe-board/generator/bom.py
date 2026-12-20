#!/usr/bin/env python3
"""Bill of materials from the KiCad netlist. Usage: python3 bom.py <board.net> <bom.csv>"""
import sys, csv, re, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexp import parse


def find(n, k):
    return [x for x in n if isinstance(x, list) and x and str(x[0]) == k]


def key(ref):
    m = re.match(r'([A-Z]+)(\d+)', ref)
    return (m.group(1), int(m.group(2)))


t = parse(open(sys.argv[1]).read())
groups = {}
for c in find(find(t, 'components')[0], 'comp'):
    ref = str(find(c, 'ref')[0][1])
    if ref.startswith(('TP', 'TH', 'H', 'NT', 'FID')):
        continue
    props = {str(find(p, 'name')[0][1]): (str(find(p, 'value')[0][1]) if find(p, 'value') else '') for p in find(c, 'property')}
    fp = str(find(c, 'footprint')[0][1]).split(':')[-1]
    k = (str(find(c, 'value')[0][1]), fp, props.get('MPN', ''), props.get('LCSC', ''), 'no' if 'dnp' in props else 'yes', props.get('Notes', ''))
    groups.setdefault(k, []).append(ref)
rows = sorted(((sorted(refs, key=key), k) for k, refs in groups.items()), key=lambda r: key(r[0][0]))
with open(sys.argv[2], 'w', newline='') as f:
    w = csv.writer(f)
    w.writerow(['References', 'Qty', 'Value', 'Footprint', 'MPN', 'LCSC', 'Fit', 'Notes'])
    for refs, (val, fp, mpn, lcsc, fit, notes) in rows:
        w.writerow([' '.join(refs), len(refs), val, fp, mpn, lcsc, fit, notes])
print(len(rows), 'BOM lines,', sum(len(r[0]) for r in rows), 'parts')
