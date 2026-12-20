#!/usr/bin/env python3
"""kit.py <board.net> <lcsc_prices.csv> <out.csv> : the kit parts list of rev O (no assembly service).
One line for each part to buy: references, quantity for one board, LCSC number, stock and price as read on the date in
the prices file, the minimum order quantity at LCSC (the first step of the price ladder) and the cost of the line.
The optional sections are named, so a builder can leave them out. Prints the totals."""
import sys, os, csv, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sexp import parse

OPTIONAL = {'Cameras C and D': ('J7', 'J8', 'R53', 'R55', 'R57', 'R58', 'R113', 'R114'),
            'Radar port 1': ('J14', 'F2', 'F3', 'F4', 'R40', 'R43', 'R44', 'R100', 'R63'),
            'Radar port 2': ('J15', 'F5', 'F6', 'F7', 'R45', 'R46', 'R47', 'R48', 'R64'),
            'Radar ports (either)': ('R61', 'R62'),
            'Sync output': ('U15', 'C105', 'R107', 'J13')}
SECTION = {r: s for s, refs in OPTIONAL.items() for r in refs}
THT = ('PinSocket', 'PinHeader', 'JST_PH', 'IDC', 'CP_Radial', 'Potentiometer', 'Electret')
# parts that are not on the board but are in the kit (shunts, cable housings): (description, qty, LCSC, MPN)
EXTRA = [('Jumper shunt 2.54 mm (J6 INT, J9 gain, J10 SAFE)', 3, 'C100114', 'shunt 2.54 mm', ''),
         ('JST PH 4-pin housing for a camera cable (one for each camera port: 4)', 4, 'C111514', 'PHR-4', ''),
         ('JST PH crimp contact (4 for each housing)', 16, 'C111515', 'SPH-002T-P0.5S', ''),
         ('2 x 7 IDC socket with key for a radar ribbon cable (one for each radar port; the cable needs two)', 4, 'C5274610', 'FC-2.54-14P',
          'Radar ports: 2 for each port')]
# a clearer value for lines whose schematic value is a name, not a part
VALUE = {'C2337': '1 x 40 male header strip, 2.54 mm: cut J6 (4 pins), J9 (3), J10 (3), J12 (6)',
         'C157926': 'JST PH 4-pin, side entry, through-hole', 'C7499337': '1 x 22 female socket strip, 2.54 mm',
         'C132432': '2 x 7 shrouded box header, 2.54 mm, vertical', 'C131334': 'JST PH 4-pin, top entry, through-hole'}
BOARDS = (1, 2, 5)
LOW_STOCK = 500


def price_at(lad, q):
    """Unit price at the price step of the quantity that is ordered (at least the first step)."""
    q = max(q, lad[0][0])
    u = lad[0][1]
    for n, pr in lad:
        if q >= n:
            u = pr
    return q, u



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
    if ref.startswith(('TP', 'H', 'FID')):
        continue
    props = {str(f(p, 'name')[0][1]): (str(f(p, 'value')[0][1]) if f(p, 'value') else '') for p in f(c, 'property')}
    fp = str(f(c, 'footprint')[0][1]).split(':')[-1]
    lcsc = props.get('LCSC', '')
    k = (lcsc or (str(f(c, 'value')[0][1]) + '|' + fp), '')
    ln = lines.setdefault(k, dict(refs=[], value=str(f(c, 'value')[0][1]), fp=fp, lcsc=lcsc, mpn=props.get('MPN', '')))
    ln['refs'].append(ref)
rows = []
tot = {b: [0.0, 0.0] for b in BOARDS}            # boards -> [all sections, without the optional sections]


def add(refs_txt, qty, value, fp, mount, sec, lcsc, mpn, ncore, p):
    lad = ladder(p['Price ladder (quantity: USD each)']) if p else []
    row = [refs_txt, qty, value, fp, mount, sec, lcsc, mpn, p['Stock'] if p else '']
    for b in BOARDS:
        if lad:
            q, u = price_at(lad, qty * b)
            row += [q, '%.4f' % u, '%.2f' % (q * u)]
            tot[b][0] += q * u
            if ncore:
                qc, uc = price_at(lad, ncore * b)
                tot[b][1] += qc * uc
        else:
            row += ['', '', '']
    stock = int(p['Stock']) if p and str(p['Stock']).isdigit() else 0
    note = ''
    if p and stock < LOW_STOCK:
        note = 'low stock: %d on %s' % (stock, p['Read on'])
    row += [p['Read on'] if p else '', note]
    rows.append(row)


for (k, sec), ln in sorted(lines.items(), key=lambda kv: (kv[0][1] != '', key(sorted(kv[1]['refs'], key=key)[0]))):
    refs = sorted(ln['refs'], key=key)
    qty = len(refs)
    if ln['lcsc'] in ('C2337',):          # header pins are cut from one 1 x 40 strip
        qty = 1
    p = prices.get(ln['lcsc'])
    ncore = sum(1 for r in refs if r not in SECTION) if ln['lcsc'] != 'C2337' else 1
    opt = {}
    for r in refs:
        if r in SECTION:
            opt.setdefault(SECTION[r], []).append(r)
    sec = '; '.join('%s: %s' % (n, ' '.join(v)) for n, v in sorted(opt.items())) if opt else 'no'
    fp = '' if ln['lcsc'] == 'C2337' else ln['fp']
    add(' '.join(refs), qty, VALUE.get(ln['lcsc'], ln['value']), fp, 'through-hole' if any(x in ln['fp'] for x in THT) else 'surface-mount',
        sec, ln['lcsc'], ln['mpn'] or (p['MPN'] if p else ''), ncore, p)
for desc, qty, lcsc, mpn, sec in EXTRA:
    add('(kit) ' + desc, qty, '', '', '', sec or 'no', lcsc, mpn, 0 if sec else qty, prices.get(lcsc))
head_row = ['References', 'Qty per board', 'Value', 'Footprint', 'Mounting', 'Optional sections (parts of this line that you can leave out)', 'LCSC', 'MPN', 'LCSC stock']
for b in BOARDS:
    head_row += ['Order qty (%d board%s)' % (b, 's' if b > 1 else ''), 'Unit price USD at that qty (%d)' % b, 'Line cost USD (%d)' % b]
head_row += ['Price read on', 'Note']
with open(outf, 'w', newline='', encoding='utf-8') as fh:
    w = csv.writer(fh)
    w.writerow(head_row)
    w.writerows(rows)
for b in BOARDS:
    print('kit for %d board(s) (LCSC price at the ordered quantity, at least the minimum order): all sections $%.2f, without the optional sections $%.2f; per board $%.2f / $%.2f'
          % (b, tot[b][0], tot[b][1], tot[b][0] / b, tot[b][1] / b))
print('%d lines; lines without an LCSC number: %s' % (len(rows), [r[0] for r in rows if not r[6]]))
print('lines with low or no stock:', [(r[0][:30], r[-1]) for r in rows if r[-1]])
