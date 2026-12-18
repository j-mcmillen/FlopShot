"""Small KiCad 7 schematic generator: places library symbols, stubs, labels and power symbols,
and records the intended net of every pin so the result can be checked against KiCad's own netlist."""
import copy, math, uuid, hashlib
from sexp import Sym, parse, dump, find, first
from inspect_syms import get_symbol, pins as sym_pins

S = Sym
_ns = uuid.UUID('6f1d3c2a-0000-4000-8000-00000000abcd')


class Part:
    def __init__(self, sch, lib_id, ref, x, y, rot, unit, pinlist):
        self.sch, self.lib_id, self.ref, self.x, self.y, self.rot, self.unit = sch, lib_id, ref, x, y, rot, unit
        self.pins = {p['num']: p for p in pinlist if p['unit'] in (0, unit)}

    def pin(self, num):
        p = self.pins[str(num)]
        th = math.radians(self.rot)
        rx = p['x'] * math.cos(th) - p['y'] * math.sin(th)
        ry = p['x'] * math.sin(th) + p['y'] * math.cos(th)
        a = math.radians(p['ang'] + 180 + self.rot)
        dx, dy = round(math.cos(a)), -round(math.sin(a))
        return Pin(self, str(num), round(self.x + rx, 4), round(self.y - ry, 4), dx, dy)


class Pin:
    def __init__(self, part, num, x, y, dx, dy):
        self.part, self.num, self.x, self.y, self.dx, self.dy = part, num, x, y, dx, dy

    @property
    def key(self):
        return (self.part.ref, self.num)


class Schematic:
    def __init__(self, project, title, rev, paper='A2'):
        self.project, self.title, self.rev, self.paper = project, title, rev, paper
        self.root_uuid = str(uuid.uuid5(_ns, 'root:' + project))
        self.items, self.libsyms, self.expected = [], {}, {}
        self.n = 0
        self.date = '2026-12-17'
        self.comment = 'Twelve JNJ 3838 emitters in six strings at about 2.4 A. Not yet built.'
        self.pwr_n = 0
        self.unit_refs = {}

    def uid(self):
        self.n += 1
        return str(uuid.uuid5(_ns, '%s:%d' % (self.project, self.n)))

    # ---- library handling
    def libsym(self, lib_id):
        if lib_id not in self.libsyms:
            lib, name = lib_id.split(':')
            s = get_symbol(lib, name)
            s[1] = lib_id
            self.libsyms[lib_id] = s
        return self.libsyms[lib_id]

    # ---- primitives
    def wire(self, *pts):
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            self.items.append([S('wire'), [S('pts'), [S('xy'), a[0], a[1]], [S('xy'), b[0], b[1]]],
                               [S('stroke'), [S('width'), 0], [S('type'), S('default')]], [S('uuid'), S(self.uid())]])

    def junction(self, x, y):
        self.items.append([S('junction'), [S('at'), x, y], [S('diameter'), 0], [S('color'), 0, 0, 0, 0], [S('uuid'), S(self.uid())]])

    def nc(self, pin):
        self.items.append([S('no_connect'), [S('at'), pin.x, pin.y], [S('uuid'), S(self.uid())]])
        self.expected[pin.key] = None

    def text(self, s, x, y, size=1.27, bold=False):
        font = [S('font'), [S('size'), size, size]]
        if bold:
            font.append([S('thickness'), round(size / 5, 3)])
            font.append(S('bold'))
        self.items.append([S('text'), s, [S('at'), x, y, 0], [S('effects'), font, [S('justify'), S('left'), S('bottom')]],
                           [S('uuid'), S(self.uid())]])

    def box(self, x1, y1, x2, y2):
        self.items.append([S('rectangle'), [S('start'), x1, y1], [S('end'), x2, y2],
                           [S('stroke'), [S('width'), 0.15], [S('type'), S('dash')]], [S('fill'), [S('type'), S('none')]],
                           [S('uuid'), S(self.uid())]])

    def label(self, name, x, y, dx=1, dy=0):
        if dx > 0:
            ang, just = 0, ['left', 'bottom']
        elif dx < 0:
            ang, just = 180, ['right', 'bottom']
        elif dy < 0:
            ang, just = 90, ['left', 'bottom']
        else:
            ang, just = 270, ['right', 'bottom']
        self.items.append([S('label'), name, [S('at'), x, y, ang],
                           [S('effects'), [S('font'), [S('size'), 1.27, 1.27]], [S('justify')] + [S(j) for j in just]],
                           [S('uuid'), S(self.uid())]])

    # ---- symbols
    def place(self, lib_id, ref, value, x, y, rot=0, unit=1, footprint='', fields=None, dnp=False, hide_value=False,
              ref_at=None, val_at=None, in_bom=True, val_abs=None):
        ls = self.libsym(lib_id)
        pl = sym_pins(ls)
        part = Part(self, lib_id, ref, x, y, rot, unit, pl)
        key = (ref,)
        if ref not in self.unit_refs:
            self.unit_refs[ref] = str(uuid.uuid5(_ns, self.project + ':part:' + ref))
        props = {p[1]: p for p in find(ls, 'property')}

        def prop_at(name, default):
            p = props.get(name)
            if p is None:
                return default
            at = first(p, 'at')
            return (float(at[1]), float(at[2]))

        def mkprop(name, val, pos, hide=False, ang=0, just=None):
            eff = [S('effects'), [S('font'), [S('size'), 1.27, 1.27]]]
            if just:
                eff.append([S('justify')] + [S(j) for j in just])
            if hide:
                eff.append(S('hide'))
            return [S('property'), name, val, [S('at'), round(pos[0], 3), round(pos[1], 3), ang], eff]

        if rot == 0:
            rp = prop_at('Reference', (2.54, 1.27)); vp = prop_at('Value', (2.54, -1.27))
            rpos = (x + rp[0], y - rp[1]); vpos = (x + vp[0], y - vp[1])

            def just_of(name):
                p = props.get(name)
                e = first(p, 'effects') if p else None
                j = first(e, 'justify') if e else None
                return [str(k) for k in j[1:]] if j else None
            rj, vj, pang = just_of('Reference'), just_of('Value'), 0
            rang = int(float(first(props['Reference'], 'at')[3])) if 'Reference' in props else 0
            vang = int(float(first(props['Value'], 'at')[3])) if 'Value' in props else 0
        else:
            rpos = (x, y - 2.54); vpos = (x, y + 3.81); rj = vj = None
            rang = vang = 90 if rot in (90, 270) else 0
        if ref_at:
            rpos = (x + ref_at[0], y + ref_at[1]); rj = ['left'] if rot == 0 else None
            rang = 90 if rot in (90, 270) else 0
        if val_at:
            vpos = (x + val_at[0], y + val_at[1]); vj = ['left'] if rot == 0 else None
            vang = 90 if rot in (90, 270) else 0
        if val_abs:
            vpos = val_abs; vj = None
        sym = [S('symbol'), [S('lib_id'), lib_id], [S('at'), x, y, rot], [S('unit'), unit],
               [S('in_bom'), S('yes' if in_bom else 'no')], [S('on_board'), S('yes')], [S('dnp'), S('yes' if dnp else 'no')],
               [S('uuid'), S(self.uid())],
               mkprop('Reference', ref, rpos, ang=rang, just=rj, hide=ref.startswith('#')),
               mkprop('Value', value, vpos, ang=vang, just=vj, hide=hide_value),
               mkprop('Footprint', footprint, (x, y), hide=True),
               mkprop('Datasheet', '~', (x, y), hide=True)]
        for k, v in (fields or {}).items():
            sym.append(mkprop(k, v, (x, y), hide=True))
        for p in pl:
            if p['unit'] in (0, unit):
                sym.append([S('pin'), p['num'], [S('uuid'), S(self.uid())]])
        sym.append([S('instances'), [S('project'), self.project,
                                     [S('path'), '/' + self.root_uuid, [S('reference'), ref], [S('unit'), unit]]]])
        self.items.append(sym)
        return part

    # ---- connections
    def net(self, pin, name, stub=2.54, lab=True):
        """Stub wire out of the pin and a net label at its end."""
        ex, ey = round(pin.x + pin.dx * stub, 4), round(pin.y + pin.dy * stub, 4)
        self.wire((pin.x, pin.y), (ex, ey))
        self.label(name, ex, ey, pin.dx, pin.dy)
        self.expected[pin.key] = name

    def mark(self, pin, name):
        self.expected[pin.key] = name

    def pwr(self, pin, name, stub=2.54, side=1):
        """Connect a pin to a power rail: straight stub, then a power symbol turned to point away from the pin."""
        ex, ey = round(pin.x + pin.dx * stub, 4), round(pin.y + pin.dy * stub, 4)
        self.wire((pin.x, pin.y), (ex, ey))
        self.power_symbol(name, ex, ey, pin.dx, pin.dy)
        self.expected[pin.key] = name

    def power_symbol(self, name, x, y, dx=None, dy=None):
        self.pwr_n += 1
        lib_id = 'power:' + name
        ref = '#PWR%03d' % self.pwr_n
        if name == 'PWR_FLAG':
            ref = '#FLG%03d' % self.pwr_n
        if dx is None:
            dx, dy = (0, 1) if name == 'GND' else (0, -1)
        if name == 'GND':
            rot = {(0, 1): 0, (1, 0): 90, (0, -1): 180, (-1, 0): 270}[(dx, dy)]
        else:
            rot = {(0, -1): 0, (-1, 0): 90, (0, 1): 180, (1, 0): 270}[(dx, dy)]
        off = 6.35 if dx == 0 else 8.3
        vpos = (round(x + dx * off, 3), round(y + dy * off + (0 if dx else 0), 3))
        self.place(lib_id, ref, name, x, y, rot=rot, in_bom=False, val_abs=vpos)

    def to_sexp(self):
        import datetime
        root = [S('kicad_sch'), [S('version'), 20230121], [S('generator'), S('eeschema')], [S('uuid'), S(self.root_uuid)],
                [S('paper'), self.paper],
                [S('title_block'), [S('title'), self.title], [S('date'), self.date], [S('rev'), self.rev],
                 [S('comment'), 1, self.comment]],
                [S('lib_symbols')] + [self.libsyms[k] for k in sorted(self.libsyms)]]
        order = {'junction': 0, 'no_connect': 1, 'wire': 2, 'rectangle': 3, 'text': 4, 'label': 5, 'symbol': 6}
        root += sorted(self.items, key=lambda it: order[str(it[0])])
        root.append([S('sheet_instances'), [S('path'), '/', [S('page'), '1']]])
        return root

    def write(self, path):
        open(path, 'w').write(dump(self.to_sexp()) + '\n')
