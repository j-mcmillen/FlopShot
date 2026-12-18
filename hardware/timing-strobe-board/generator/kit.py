#!/usr/bin/env python3
"""kit.py <board.net> <lcsc_prices.csv> <out.csv> : the kit parts list of rev O (no assembly service).
One line for each part to buy: references, quantity for one board, LCSC number, stock and price as read on the date in
the prices file, the minimum order quantity at LCSC (the first step of the price ladder) and the cost of the line.
The optional sections are named, so a builder can leave them out. Prints the totals."""
import sys, os, csv, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexp import parse

OPTIONAL = {'Cameras C and D': ('J7', 'J8', 'R53', 'R55', 'R57', 'R58', 'R59', 'R60', 'R113', 'R114'),
            'Radar port 1': ('J14', 'F2', 'F3', 'F4', 'R40', 'R43', 'R44', 'R100'),
            'Radar port 2': ('J15', 'F5', 'F6', 'F7', 'R45', 'R46', 'R47', 'R48'),
            'Radar ports (either)': ('R61', 'R62'),
            'Sync output': ('U15', 'C105', 'R107', 'J13')}
SECTION = {r: s for s, refs in OPTIONAL.items() for r in refs}
THT = ('PinSocket', 'PinHeader', 'JST_PH', 'IDC', 'CP_Radial', 'Potentiometer', 'Electret')
# parts that are not on the board but are in the kit (shunts, cable housings): (description, qty, LCSC, MPN)
EXTRA = [('Jumper shunt 2.54 mm (J6 INT, J9 gain, J10 SAFE)', 3, 'C100114', 'shunt 2.54 mm'),
         ('JST PH 4-pin housing for a camera cable (one for each camera port you use)', 2, 'C594806', 'PHR-4-M'),
         ('JST PH crimp contact (4 for each housing)', 8, 'C111515', 'SPH-002T-P0.5S')]


def f(n, k):
    return [x for x in n if isinstance(x, list) and x and str(x[0]) == k]


def key(ref):
    m = re.match(r'([A-Z]+)(\d+)', ref)
    return (m.group(1), int(m.group(2)))


def ladder(s):
    out = []
    for m in re.finditer(r'(\d+): ([0-9.]+)', s):
        out.append((int(m.group(1)), float(m.group(2))))
    return out


netf, pricef, outf = sys.argv[1:4]
prices = {r['LCSC']: r for r in csv.DictReader(open(pricef, encoding='utf-8'))}
t = parse(open(netf, encoding='utf-8').read())
lines = {}
for c in f(f(t, 'components')[0], 'comp'):
    ref = str(f(c, 'ref')[0][1])
    if ref.startswith(('TP', 'H')):
        continue
    props = {str(f(p, 'name')[0][1]): (str(f(p, 'value')[0][1]) if f(p, 'value') else '') for p in f(c, 'property')}
    fp = str(f(c, 'footprint')[0][1]).split(':')[-1]
    lcsc = props.get('LCSC', '')
    k = (lcsc or (str(f(c, 'value')[0][1]) + '|' + fp), '')
    ln = lines.setdefault(k, dict(refs=[], value=str(f(c, 'value')[0][1]), fp=fp, lcsc=lcsc, mpn=props.get('MPN', '')))
    ln['refs'].append(ref)
rows = []
tot_all = tot_core = 0.0
for (k, sec), ln in sorted(lines.items(), key=lambda kv: (kv[0][1] != '', key(sorted(kv[1]['refs'], key=key)[0]))):
    refs = sorted(ln['refs'], key=key)
    qty = len(refs)
    if ln['lcsc'] in ('C2337',):          # header pins are cut from one 1 x 40 strip
        qty = 1
    p = prices.get(ln['lcsc'])
    lad = ladder(p['Price ladder (quantity: USD each)']) if p else []
    moq, unit = (lad[0] if lad else (0, 0.0))
    buy = max(qty, moq)
    cost = buy * unit
    tot_all += cost
    ncore = sum(1 for r in refs if r not in SECTION) if ln['lcsc'] != 'C2337' else 1
    if ncore:
        tot_core += max(ncore, moq) * unit
    opt = {}
    for r in refs:
        if r in SECTION:
            opt.setdefault(SECTION[r], []).append(r)
    core_refs = [r for r in refs if r not in SECTION]
    sec = '; '.join('%s: %s' % (n, ' '.join(v)) for n, v in sorted(opt.items())) if opt else 'no'
    rows.append([' '.join(refs), len(refs), ln['value'], ln['fp'], 'through-hole' if any(x in ln['fp'] for x in THT) else 'surface-mount',
                 sec, ln['lcsc'], ln['mpn'] or (p['MPN'] if p else ''), p['Stock'] if p else '', '%.4f' % unit if p else '',
                 moq if p else '', buy if p else '', '%.2f' % cost if p else '', p['Read on'] if p else ''])
for desc, qty, lcsc, mpn in EXTRA:
    p = prices.get(lcsc)
    lad = ladder(p['Price ladder (quantity: USD each)']) if p else []
    moq, unit = (lad[0] if lad else (0, 0.0))
    buy = max(qty, moq)
    tot_all += buy * unit; tot_core += buy * unit
    rows.append(['(kit) ' + desc, qty, '', '', '', 'no', lcsc, mpn, p['Stock'] if p else '', '%.4f' % unit, moq, buy, '%.2f' % (buy * unit), p['Read on'] if p else ''])
with open(outf, 'w', newline='', encoding='utf-8') as fh:
    w = csv.writer(fh)
    w.writerow(['References', 'Qty per board', 'Value', 'Footprint', 'Mounting', 'Optional sections (parts of this line that you can leave out)', 'LCSC', 'MPN',
                'LCSC stock', 'Unit price USD (first price step)', 'LCSC minimum order', 'Order qty', 'Line cost USD', 'Price read on'])
    w.writerows(rows)
missing = [r[0] for r in rows if not r[6]]
print('%d lines; kit cost (LCSC minimum quantities, one kit): all sections $%.2f, without the optional sections $%.2f' % (len(rows), tot_all, tot_core))
print('lines without an LCSC number:', missing)
print('lines with no stock:', [r[0] for r in rows if r[8] in ('0', 0)])
