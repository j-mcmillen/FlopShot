"""measure.py <board> : the layout figures the rev F review measured, so two boards can be compared."""
import sys, math, pcbnew
b = pcbnew.LoadBoard(sys.argv[1]); mm = lambda v: v / 1e6
OX = 100.0
back = {}; nseg = nvia = 0
for t in b.GetTracks():
    if t.Type() == pcbnew.PCB_VIA_T: nvia += 1; continue
    nseg += 1
    if t.GetLayer() == pcbnew.B_Cu:
        back[t.GetNetname()] = back.get(t.GetNetname(), 0) + mm(t.GetLength())
print('segments %d vias %d' % (nseg, nvia))
print('back-side track: %.1f mm on %d nets' % (sum(back.values()), len(back)))
print('  longest:', ', '.join('%s %.0f' % (n, l) for n, l in sorted(back.items(), key=lambda x: -x[1])[:12]))
# vias against surface-mount pads of any net: hole edge to pad edge
pads = []
for fp in b.GetFootprints():
    for p in fp.Pads():
        if p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD:
            bb = p.GetBoundingBox(); pads.append((mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom()), p.GetNetname()))
close = ring = 0; worst = 9
for t in b.GetTracks():
    if t.Type() != pcbnew.PCB_VIA_T: continue
    x, y = mm(t.GetPosition().x), mm(t.GetPosition().y); hr = mm(t.GetDrillValue()) / 2; rr = mm(t.GetWidth(pcbnew.F_Cu) if hasattr(t,'GetFrontWidth') else t.GetWidth()) / 2
    best = 9
    for (x1, y1, x2, y2, n) in pads:
        if n != t.GetNetname(): continue
        dx = max(x1 - x, 0, x - x2); dy = max(y1 - y, 0, y - y2); d = math.hypot(dx, dy)
        best = min(best, d)
    if best - hr < 0.16: close += 1
    if best - rr < 0.0: ring += 1
    worst = min(worst, best - hr)
print('vias with the hole edge under 0.16 mm from a pad of their own net: %d; ring overlapping a pad: %d; closest hole edge %.2f mm' % (close, ring, worst))
# tracks of any net but ground under the USB-C shell
import route as _r
n = 0
for t in b.GetTracks():
    if t.Type() == pcbnew.PCB_VIA_T or t.GetLayer() != pcbnew.F_Cu or t.GetNetname() == 'GND': continue
    s, e = t.GetStart(), t.GetEnd()
    for k in range(11):
        x = mm(s.x + (e.x - s.x) * k / 10) - OX; y = mm(s.y + (e.y - s.y) * k / 10) - OX
        if _r.J1_BODY[0] < x < _r.J1_BODY[2] and _r.J1_BODY[1] < y < _r.J1_BODY[3]: n += 1; print('  under J1:', t.GetNetname(), round(x, 1), round(y, 1)); break
print('non-ground front tracks under the USB-C shell: %d' % n)
# nets that were told to keep out of a block: length of track inside it, by layer
import route as _r
for name, rects in sorted(_r.NET_AVOID.items()):
    tot = {}
    for t in b.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T or t.GetNetname() != name: continue
        s, e = t.GetStart(), t.GetEnd(); L = mm(t.GetLength())
        for k in range(21):
            x = mm(s.x + (e.x - s.x) * k / 20) - OX; y = mm(s.y + (e.y - s.y) * k / 20) - OX
            for (x1, y1, x2, y2) in rects:
                if x1 < x < x2 and y1 < y < y2:
                    key = ('F' if t.GetLayer() == pcbnew.F_Cu else 'B'); tot[key] = tot.get(key, 0) + L / 21
    if tot: print('  %s inside its keep-away block: %s mm' % (name, {k: round(v, 1) for k, v in tot.items()}))
print('keep-away check done')
for name in _r.FRONT_ONLY:
    L = sum(mm(t.GetLength()) for t in b.GetTracks() if t.Type() != pcbnew.PCB_VIA_T and t.GetNetname() == name and t.GetLayer() == pcbnew.B_Cu)
    if L: print('  %s on the back: %.1f mm' % (name, L))
# length of the tracks that matter most for timing and noise
for name in ('/RAD_I', '/RAD_Q', '/I2S_MCLK', '/MCLK_MCU', '/GATE_LOGIC', '/GATE_DRV', '/GATE_Q', '/FSIN_A_CMD', '/FSIN_B_CMD', '/FSIN_A', '/FSIN_B', '/STROBE_A', '/STROBE_B', '/STB_A', '/STB_B', '/ADC_L', '/ADC_R', '/RAD_5V', '/MIC_TRIG_N'):
    L = sum(mm(t.GetLength()) for t in b.GetTracks() if t.Type() != pcbnew.PCB_VIA_T and t.GetNetname() == name)
    nv = sum(1 for t in b.GetTracks() if t.Type() == pcbnew.PCB_VIA_T and t.GetNetname() == name)
    print('  %-12s %6.1f mm, %d vias' % (name, L, nv))
# nets that do not belong to an analog block but run on the front inside its area
for (x1, y1, x2, y2), allowed in _r.FRONT_ZONES:
    tot = {}
    for t in b.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T or t.GetLayer() != pcbnew.F_Cu: continue
        name = t.GetNetname()
        if any(name == a or name.startswith(a) for a in allowed): continue
        s, e = t.GetStart(), t.GetEnd(); L = mm(t.GetLength())
        for k in range(21):
            x = mm(s.x + (e.x - s.x) * k / 20) - OX; y = mm(s.y + (e.y - s.y) * k / 20) - OX
            if x1 < x < x2 and y1 < y < y2: tot[name] = tot.get(name, 0) + L / 21
    print('  foreign front track in zone %s: %s' % ((x1, y1, x2, y2), {k: round(v, 1) for k, v in sorted(tot.items())} or 'none'))
