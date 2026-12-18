"""FlopShot timing and strobe board, rev O. Run: python3 design.py <outdir>

Rev O (issue #313): hand assembly by a beginner (0805 and larger, leaded packages, through-hole connectors), two
copper layers, four camera ports, two radar ports (radar circuits on daughterboards). The rev N script is in
archive/rev-N/generator/design.py."""
import sys, json, os
from schgen import Schematic

PROJECT = 'timing-strobe-board'
s = Schematic(PROJECT, 'FlopShot launch monitor: timing and strobe board', 'O', 'A1')
s.comment = 'Rev O: hand assembly, two layers, four camera ports, two radar ports. Not yet built.'
POWER = ('GND', '+3V3', '+5V', '+15V')

# Rev O: 0805 hand-solder land patterns for small passives (beginner rule: 0805 or larger), leaded ICs,
# through-hole connectors.
FP = dict(
    r0805='Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', r1206='Resistor_SMD:R_1206_3216Metric_Pad1.30x1.75mm_HandSolder',
    r2512='Resistor_SMD:R_2512_6332Metric', c0805='Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder',
    c1206='Capacitor_SMD:C_1206_3216Metric_Pad1.33x1.80mm_HandSolder', cp10='Capacitor_THT:CP_Radial_D10.0mm_P5.00mm',
    sot236='Package_TO_SOT_SMD:SOT-23-6', sot235='Package_TO_SOT_SMD:SOT-23-5', soic16='Package_SO:SOIC-16_3.9x9.9mm_P1.27mm',
    soic8='Package_SO:SOIC-8_3.9x4.9mm_P1.27mm', dpak='Package_TO_SOT_SMD:TO-252-2', sma='Diode_SMD:D_SMA',
    f1812='Fuse:Fuse_1812_4532Metric_Pad1.30x3.40mm_HandSolder', f1206='Fuse:Fuse_1206_3216Metric_Pad1.42x1.75mm_HandSolder',
    f0805='Fuse:Fuse_0805_2012Metric_Pad1.15x1.40mm_HandSolder', sod123='Diode_SMD:D_SOD-123',
    usbc='Connector_USB:USB_C_Receptacle_GCT_USB4135-GF-A_6P_TopMnt_Horizontal', mic='GolfSim:Electret_D6.0mm_P2.00mm_THT',
    essop10='GolfSim:ESSOP-10-1EP_3.9x4.9mm_P1mm_EP2.1x3.3mm', led0805='LED_SMD:LED_0805_2012Metric_Pad1.15x1.40mm_HandSolder',
    ph4='Connector_JST:JST_PH_S4B-PH-K_1x04_P2.00mm_Horizontal', ph4v='Connector_JST:JST_PH_B4B-PH-K_1x04_P2.00mm_Vertical',
    sock22='Connector_PinSocket_2.54mm:PinSocket_1x22_P2.54mm_Vertical', idc14='Connector_IDC:IDC-Header_2x07_P2.54mm_Vertical',
    h3='Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical', h6='Connector_PinHeader_2.54mm:PinHeader_1x06_P2.54mm_Vertical',
    h4='Connector_PinHeader_2.54mm:PinHeader_1x04_P2.54mm_Vertical',
    trim='Potentiometer_THT:Potentiometer_Bourns_3296W_Vertical', tp='TestPoint:TestPoint_Pad_D1.5mm',
    tpg='TestPoint:TestPoint_THTPad_D2.0mm_Drill1.0mm', hole='MountingHole:MountingHole_3.2mm_M3')
TXT = dict(ref_at=(2.54, -1.27), val_at=(2.54, 1.27))          # text to the right of a vertical two-pin part
VTXT = dict(ref_at=(5.08, -1.27), val_at=(6.35, 1.52))         # same, for parts drawn rotated
OPT = 'Optional section '                                      # prefix of the Notes of a part that can stay unfitted


def conn(pin, net, stub=2.54):
    if net is None:
        s.nc(pin)
    elif net in POWER:
        s.pwr(pin, net, stub)
    else:
        s.net(pin, net, stub)


def link(pa, pb, name, lab=True):
    if pa.y == pb.y or pa.x == pb.x:
        s.wire((pa.x, pa.y), (pb.x, pb.y))
        mx, my = (pa.x + pb.x) / 2, (pa.y + pb.y) / 2
    else:
        s.wire((pa.x, pa.y), (pb.x, pa.y), (pb.x, pb.y))
        mx, my = (pa.x + pb.x) / 2, pa.y
    if lab:
        s.label(name, round(mx, 2), round(my, 2), 1, 0)
    else:
        name = '~' + name
    s.mark(pa, name); s.mark(pb, name)


def part2(kind, ref, val, x, y, fp, **kw):
    lib = {'R': 'Device:R', 'C': 'Device:C', 'CP': 'Device:C_Polarized', 'F': 'Device:Polyfuse'}[kind]
    k = dict(TXT); k.update(kw)
    return s.place(lib, ref, val, x, y, footprint=fp, **k)


def vp(kind, ref, val, x, y, top, bot, fp, **kw):
    """Vertical two-pin part, pin 1 on top, each end on its own stub."""
    p = part2(kind, ref, val, x, y, fp, **kw)
    conn(p.pin(1), top); conn(p.pin(2), bot)
    return p


def R(ref, val, x, y, top, bot, fp=FP['r0805'], **kw):
    return vp('R', ref, val, x, y, top, bot, fp, **kw)


def C(ref, val, x, y, top, bot, fp=FP['c0805'], **kw):
    return vp('C', ref, val, x, y, top, bot, fp, **kw)


def CP(ref, val, x, y, top, bot, fp, **kw):
    return vp('CP', ref, val, x, y, top, bot, fp, **kw)


def PTC(ref, val, x, y, top, bot, fp, **kw):
    return vp('F', ref, val, x, y, top, bot, fp, **kw)


def vchain(x, y, parts, nets, pitch=15.24):
    """Vertical chain of two-pin parts joined by labelled wires. nets = top, joints..., bottom."""
    placed = [part2(kind, ref, val, x, y + i * pitch, fp, **kw) for i, (kind, ref, val, fp, kw) in enumerate(parts)]
    conn(placed[0].pin(1), nets[0])
    for a, b, n in zip(placed, placed[1:], nets[1:-1]):
        link(a.pin(2), b.pin(1), n)
    conn(placed[-1].pin(2), nets[-1])
    return placed


def TP(ref, net, x, y):
    """Test point drawn on its side so the net name reads horizontally."""
    p = s.place('Connector:TestPoint', ref, net, x, y, rot=90, footprint=FP['tp'], in_bom=False, hide_value=True,
                ref_at=(-8.6, 0))
    conn(p.pin(1), net)
    return p


def title(text, ox, oy, w, h, sub=None):
    s.box(ox - 5.08, oy - 7.62, ox + w, oy + h)
    s.text(text, ox, oy, 2.5, bold=True)
    if sub:
        s.text(sub, ox, oy + 5.08, 1.5)


W1, W2, W3, H = 129.54, 162.56, 233.68, 111.76
X1, X2, X3 = 25.4, 165.1, 337.82
Y1, Y2, Y3 = 30.48, 157.48, 284.48
X4 = X3 + W3 + 12.7

# ------------------------------------------------------------------ A: power input
ox, oy = X1, Y1
title('A. USB-C PD input, 15 V', ox, oy, W1, H, 'U10 asks the charger for 15 V. Fuse, back-feed diode, TVS. This port powers the strobe and +15V_EXP.')
j1 = s.place('Connector:USB_C_Receptacle_PowerOnly_6P', 'J1', 'USB-C PD in', ox + 12.7, oy + 45.72, footprint=FP['usbc'],
             fields={'MPN': 'USB4135-GF-A', 'Notes': 'Rev O: GCT power-only USB-C receptacle, 6 contacts, all surface mount. Rev N had the 16-contact USB4110.'})
conn(j1.pin('A9'), 'VBUS', 5.08)
s.mark(j1.pin('B9'), 'VBUS')
conn(j1.pin('A5'), 'CC1', 5.08); conn(j1.pin('B5'), 'CC2', 5.08)
conn(j1.pin('A12'), 'GND')
s.mark(j1.pin('B12'), 'GND')
conn(j1.pin('SH'), 'GND')
f1 = s.place('Device:Polyfuse', 'F1', '0.75A hold', ox + 48.26, oy + 15.24, rot=90, footprint=FP['f1812'],
             fields={'MPN': 'BSMD1812-075-24V', 'Notes': 'Rev O: resettable fuse, 0.75 A hold, 24 V, 1812 (rev N: 0.5 A). The two radar ports can take up to 0.3 A from +15V.'})
conn(f1.pin(1), 'VBUS'); conn(f1.pin(2), 'VIN_F')
d1 = s.place('Diode:SS34', 'D1', 'SS34', ox + 78.74, oy + 15.24, rot=180, footprint=FP['sma'],
             fields={'MPN': 'SS34', 'Notes': 'Stops the capacitor bank feeding back into the USB port'})
conn(d1.pin(2), 'VIN_F'); conn(d1.pin(1), '+15V', 5.08)
u10 = s.place('GolfSim:CH224K', 'U10', 'CH224A', ox + 66.04, oy + 45.72, footprint=FP['essop10'],
              fields={'MPN': 'CH224A', 'Notes': 'USB PD sink controller. Pad 11 is the exposed pad and the only ground: solder it with paste on the hot plate. Rev O: VDD and VBUS pins go straight to VBUS (rev N had two 0 ohm links).'})
conn(u10.pin(8), 'VBUS'); conn(u10.pin(7), 'CC2'); conn(u10.pin(6), 'CC1')
conn(u10.pin(1), 'VBUS'); conn(u10.pin(9), 'PD_CFG'); conn(u10.pin(11), 'GND')
for n in (2, 3, 10):
    s.nc(u10.pin(n))
s.nc(u10.pin(4)); s.nc(u10.pin(5))        # data pins: open (the request goes over the CC lines)
C('C9', '1uF 50V', ox + 114.3, oy + 27.94, 'VBUS', 'GND', fields={'Notes': 'At U10 pin 1.'})
R('R7', '56k 1%', ox + 114.3, oy + 58.42, 'PD_CFG', 'GND', fields={'Notes': 'Sets the request: 6.8k = 9 V, 24k = 12 V, 56k = 15 V, 120k = 20 V. The datasheet gives no value for an open pin: do not leave R7 out.'})
s.text('J1 CC1 goes to U10 pin 6 and CC2 to pin 7. The two CC pins do the same job.', ox + 31.75, oy + 69.85, 1.27)
s.text('Never run without R7: U10 could then ask for 20 V.', ox + 31.75, oy + 72.39, 1.27)
d2 = s.place('Diode:SMAJ20A', 'D2', 'SMAJ20A', ox + 30.48, oy + 93.98, rot=270, footprint=FP['sma'], fields={'MPN': 'SMAJ20A', 'Notes': '20 V stand-off, so a 20 V source does not make it conduct.'}, **VTXT)
conn(d2.pin(1), '+15V'); conn(d2.pin(2), 'GND')
C('C1', '10uF 50V', ox + 45.72, oy + 93.98, '+15V', 'GND', FP['c1206'], fields={'Notes': 'X5R, 50 V part. Kept small on purpose: USB PD limits the capacitance a sink may put on VBUS.'})
C('C2', '100nF 50V', ox + 63.5, oy + 93.98, '+15V', 'GND')
C('C10', '1uF 50V', ox + 76.2, oy + 93.98, 'VBUS', 'GND')
R('R1', '1k', ox + 91.44, oy + 93.98, '+15V', 'LED_Z')
d6 = s.place('Diode:BZT52Bxx', 'D6', 'BZT52C11', ox + 101.6, oy + 93.98, rot=270, footprint=FP['sod123'],
             fields={'MPN': 'BZT52C11', 'Notes': '11 V zener: D3 lights only when the rail is near 15 V'}, ref_at=(3.81, -1.27), val_at=(6.6, 1.52))
conn(d6.pin(1), 'LED_Z'); conn(d6.pin(2), 'LED_A')
d3 = s.place('Device:LED', 'D3', 'Yellow', ox + 116.84, oy + 93.98, rot=90, footprint=FP['led0805'],
             fields={'Notes': '15 V present. Yellow, about 2 V forward drop: a 3 V green or white part would raise the turn-on point.'}, ref_at=(3.81, -1.27), val_at=(5.3, 1.52))
conn(d3.pin(2), 'LED_A'); conn(d3.pin(1), 'GND')
s.text('D3 lights when the charger has granted 15 V (rail above about 13.5 V).', ox + 31.75, oy + 110.49, 1.27)
for i, rail in enumerate(('+15V', '+5V', '+3V3', 'GND')):
    x = ox + 2.54 + (i % 2) * 12.7
    y = oy + 87.63 + (i // 2) * 13.97
    if rail == 'GND':
        s.power_symbol('PWR_FLAG', x, y)
        s.wire((x, y), (x, y + 2.54)); s.power_symbol('GND', x, y + 2.54)
    else:
        s.power_symbol(rail, x, y)
        s.wire((x, y), (x, y + 5.08), (x + 5.08, y + 5.08)); s.power_symbol('PWR_FLAG', x + 5.08, y + 5.08)

# ------------------------------------------------------------------ B: capacitor bank
ox, oy = X1, Y2
title('B. Capacitor bank', ox, oy, W1, H, 'R2 and R3 recharge the bank and hold average emitter current near 0.3 A if anything sticks on.')
R('R2', '68R 2W', ox + 10.16, oy + 27.94, '+15V', 'VBANK', FP['r2512'], fields={'Notes': 'Do not lower this value: it sets the eye-safety distance of the fault case.'})
R('R3', '68R 2W', ox + 30.48, oy + 27.94, '+15V', 'VBANK', FP['r2512'], fields={'Notes': 'Do not lower this value: it sets the eye-safety distance of the fault case.'})
for ref, x in (('C3', 53.34), ('C4', 78.74)):
    CP(ref, '1000uF 25V', ox + x, oy + 27.94, 'VBANK', 'GND', FP['cp10'],
       fields={'Notes': 'Rev O: radial through-hole, 10 mm diameter, 16 mm tall, 5 mm lead pitch, low ESR, 105 C. Long lead (+) into the square pad.'})
TP('TP1', 'VBANK', ox + 109.22, oy + 27.94)
for i in range(4):
    C('C%d' % (5 + i), '10uF 50V', ox + 10.16 + i * 22.86, oy + 73.66, 'VBANK', 'GND', FP['c1206'],
      fields={'Notes': 'X5R, 50 V part. Place at the emitter strings and at Q1.'})
R('R4', '4.7k', ox + 104.14, oy + 73.66, 'VBANK', 'GND')
s.text('R4 bleeds the bank to near zero about 30 s after power-off.', ox, oy + 101.6, 1.27)

# ------------------------------------------------------------------ C: emitter strings
ox, oy = X2, Y1
title('C. Emitter strings', ox, oy, W2, H, '6 strings of 2 x JNJ 3838 emitter. 3R gives about 2.4 A per string. Set the brightness with the flash length.')
for k in range(6):
    y = oy + 17.78 + k * 15.24
    x0 = ox + 33.02
    led = dict(footprint='GolfSim:LED_JNJ_3838_3P', fields={'MPN': 'JNJ-3838JID0113B90/42mil/845-860nm', 'Notes': 'Rated 1 A continuous, 3 A pulsed (100 us, 10 % duty); driven at about 2.4 A. Pad 1 cathode (JNJ pad 3), pad 2 anode (JNJ pads 1 and 2). The centre pad is ANODE, not ground. Reflow on the hot plate (245 C for 10 s at most, one reflow only).'},
               ref_at=(0, -3.6), val_at=(0, 4.4))
    da = s.place('Device:LED', 'D%d' % (10 + 2 * k), 'JNJ3838 850nm', x0, y, rot=180, **led)
    db = s.place('Device:LED', 'D%d' % (11 + 2 * k), 'JNJ3838 850nm', x0 + 22.86, y, rot=180, **led)
    rs = s.place('Device:R', 'R%d' % (10 + k), '3R 2W', x0 + 48.26, y, rot=90, footprint=FP['r2512'],
                 fields={'MPN': 'MFCR2512F3R00Q9R', 'Notes': 'Sets the flash current: about 2.4 A. Metal alloy, not wirewound.'}, ref_at=(0, -3.0), val_at=(0, 3.6))
    conn(da.pin(2), 'VBANK', 5.08)
    link(da.pin(1), db.pin(2), 'STR%d_M' % (k + 1))
    link(db.pin(1), rs.pin(1), 'STR%d_K' % (k + 1))
    conn(rs.pin(2), 'SW', 5.08)

# ------------------------------------------------------------------ D: switch and gate driver
ox, oy = X2, Y2
title('D. Strobe switch', ox, oy, W2, H, 'Q1 switches all six strings. R23 reads total current: 10 mV per amp at TP4.')
C('C20', '1uF 50V', ox + 7.62, oy + 38.1, 'DRV_VDD', 'GND')
C('C21', '100nF 50V', ox + 25.4, oy + 38.1, 'DRV_VDD', 'GND')
u1 = s.place('Driver_FET:UCC27511ADBV', 'U1', 'UCC27511A', ox + 63.5, oy + 40.64, footprint=FP['sot236'], fields={'MPN': 'UCC27511ADBVR'})
conn(u1.pin(1), 'DRV_VDD'); conn(u1.pin(4), 'GND'); conn(u1.pin(6), 'GATE_DRV'); conn(u1.pin(5), 'GND', 7.62)
r20 = s.place('Device:R', 'R20', '4.7R', ox + 83.82, oy + 38.1, rot=90, footprint=FP['r0805'], ref_at=(-1.5, -5.4), val_at=(-1.5, -2.9))
r21 = s.place('Device:R', 'R21', '2.2R', ox + 83.82, oy + 43.18, rot=90, footprint=FP['r0805'], ref_at=(-1.5, 3.4), val_at=(-1.5, 5.9))
link(u1.pin(2), r20.pin(1), 'GATE_ON', lab=False); link(u1.pin(3), r21.pin(1), 'GATE_OFF', lab=False)
conn(r20.pin(2), 'GATE_Q', 5.08); conn(r21.pin(2), 'GATE_Q', 5.08)
q1 = s.place('GolfSim:Q_NMOS_GDS', 'Q1', 'AOD4184A', ox + 124.46, oy + 40.64, footprint=FP['dpak'], fields={'MPN': 'AOD4184A', 'Notes': '40 V, TO-252. Gate pin 1, source pin 3, drain = tab (pin 2).'})
conn(q1.pin(1), 'GATE_Q'); conn(q1.pin(2), 'SW'); conn(q1.pin(3), 'ISENSE')
d4 = s.place('Diode:SS34', 'D4', 'SS34', ox + 142.24, oy + 20.32, rot=180, footprint=FP['sma'], fields={'MPN': 'SS34', 'Notes': 'Clamp diode from the switched bus to the bank. Rev O: beside the drain tab of Q1, with C23.'})
conn(d4.pin(2), 'SW'); conn(d4.pin(1), 'VBANK')
R('R22', '10k', ox + 99.06, oy + 73.66, 'GATE_Q', 'GND')
C('C23', '10uF 50V', ox + 134.62, oy + 86.36, 'VBANK', 'GND', FP['c1206'], fields={'Notes': 'Rev O: at the clamp diode D4 and Q1. With D4 beside the drain tab it keeps the turn-off loop small on a two-layer board.'})
R('R23', '10mR 1%', ox + 116.84, oy + 73.66, 'ISENSE', 'GND', FP['r2512'], fields={'Notes': 'Current sense, low inductance'})
vchain(ox + 142.24, oy + 60.96, [('R', 'R24', '10R', FP['r0805'], {}), ('C', 'C22', '1nF 50V', FP['c0805'], {})],
       ['SW', 'SNUB', 'GND'])
for i, (ref, net) in enumerate((('TP2', 'GATE_Q'), ('TP3', 'SW'), ('TP4', 'ISENSE'), ('TP5', 'GND'), ('TP6', 'GND'))):
    TP(ref, net, ox + 10.16, oy + 63.5 + i * 7.62)
s.text('R24 and C22 are a snubber on the SW node. Their values are not measured.', ox, oy + 101.6, 1.27)

# ------------------------------------------------------------------ E: hardware flash limiter
ox, oy = X3, Y1
title('E. Flash limiter (hardware, independent of firmware)', ox, oy, W3, H,
      'U2A caps every flash at 40 to 51 us. U2B blocks the next flash for 300 to 382 us. ARM low clears U2A and forces the gate off.')
R('R30', '100R', ox + 5.08, oy + 27.94, 'FLASH_MCU', 'FLASH_CMD')
R('R31', '10k', ox + 17.78, oy + 27.94, 'FLASH_CMD', 'GND')
R('R32', '10k', ox + 30.48, oy + 27.94, 'ARM', 'GND', fields={'Notes': 'Holds ARM low through reset and boot.'})
vchain(ox + 45.72, oy + 22.86, [('R', 'R33', '4.53k 1%', FP['r0805'], {'fields': {'Notes': 'Rev O: flash limit with C30 and the SN74LV123A: 40.0 / 45.3 / 50.8 us (min / nominal / max, calculated).'}}),
                                ('C', 'C30', '10nF C0G 1%', FP['c0805'], {'fields': {'Notes': 'C0G/NP0, 1 %. Timing part.'}})], ['+3V3', 'RC1', 'GND'])
u2 = s.place('74xx:74HC123', 'U2', 'SN74LV123A', ox + 93.98, oy + 35.56, unit=1, footprint=FP['soic16'],
             fields={'MPN': 'SN74LV123ADR', 'Notes': 'Rev O: dual retriggerable one-shot in SOIC-16, replaces two 74LVC1G123. tw = K x R x C, K = 0.90 to 1.10 at 3.3 V for C >= 1 nF (TI SCLS393Q). The symbol is the 74HC123 symbol: same pinout.'})
conn(u2.pin(1), 'GND', 7.62); conn(u2.pin(2), 'FLASH_CMD'); conn(u2.pin(3), 'ARM'); conn(u2.pin(14), 'GND', 7.62)
conn(u2.pin(15), 'RC1'); conn(u2.pin(13), 'OS1_Q'); s.nc(u2.pin(4))
u3 = s.place('74xGxx:74LVC1G10', 'U3', '74LVC1G10', ox + 149.86, oy + 30.48, footprint=FP['sot236'], fields={'MPN': 'SN74LVC1G10DBVR'})
conn(u3.pin(6), 'FLASH_CMD'); conn(u3.pin(1), 'OS1_Q'); conn(u3.pin(3), 'ARM'); conn(u3.pin(4), 'NX')
conn(u3.pin(5), '+3V3'); conn(u3.pin(2), 'GND')
u4 = s.place('74xGxx:74LVC1G02', 'U4', '74LVC1G02', ox + 195.58, oy + 30.48, footprint=FP['sot235'], fields={'MPN': 'SN74LVC1G02DBVR'})
conn(u4.pin(1), 'NX'); conn(u4.pin(2), 'HOLD'); conn(u4.pin(4), 'GATE_LOGIC'); conn(u4.pin(5), '+3V3'); conn(u4.pin(3), 'GND')
C('C31', '100nF', ox + 5.08, oy + 81.28, '+3V3', 'GND', fields={'Notes': 'At U2 pin 16.'})
u2p = s.place('74xx:74HC123', 'U2', 'SN74LV123A', ox + 22.86, oy + 81.28, unit=3, footprint=FP['soic16'], fields={'MPN': 'SN74LV123ADR'})
conn(u2p.pin(16), '+3V3'); conn(u2p.pin(8), 'GND')
vchain(ox + 45.72, oy + 68.58, [('R', 'R35', '34.0k 1%', FP['r0805'], {'fields': {'Notes': 'Rev O: hold-off with C34: 299.9 / 340 / 381.5 us (min / nominal / max, calculated).'}}),
                                ('C', 'C34', '10nF C0G 1%', FP['c0805'], {'fields': {'Notes': 'C0G/NP0, 1 %. Timing part.'}})], ['+3V3', 'RC2', 'GND'])
u2b = s.place('74xx:74HC123', 'U2', 'SN74LV123A', ox + 93.98, oy + 81.28, unit=2, footprint=FP['soic16'], fields={'MPN': 'SN74LV123ADR'})
conn(u2b.pin(9), 'GATE_LOGIC'); conn(u2b.pin(10), '+3V3', 7.62); conn(u2b.pin(11), '+3V3'); conn(u2b.pin(6), 'GND', 7.62)
conn(u2b.pin(7), 'RC2'); conn(u2b.pin(5), 'HOLD'); s.nc(u2b.pin(12))
C('C32', '100nF', ox + 160.02, oy + 78.74, '+3V3', 'GND', fields={'Notes': 'At U3.'})
C('C33', '100nF', ox + 175.26, oy + 78.74, '+3V3', 'GND', fields={'Notes': 'At U4.'})
r36 = part2('R', 'R36', '2.2k', ox + 190.5, oy + 68.58, FP['r0805'], fields={'Notes': 'Rev O: 2.2k (rev N: 1k). ARM reaches about 2.9 V (calculated), more margin at the clear input of U2; lamp current about 0.5 mA.'})
conn(r36.pin(1), 'ARM')
d5 = s.place('Device:LED', 'D5', 'Red', ox + 190.5, oy + 83.82, rot=90, footprint=FP['led0805'], fields={'Notes': 'ARMED lamp.'}, **VTXT)
link(r36.pin(2), d5.pin(2), 'ARM_LED'); conn(d5.pin(1), 'GND')
R('R34', '10k', ox + 218.44, oy + 88.9, 'GATE_DRV', 'GND')
for i, (ref, net) in enumerate((('TP7', 'FLASH_CMD'), ('TP8', 'OS1_TP'), ('TP9', 'HOLD_TP'), ('TP10', 'GATE_LOGIC'), ('TP11', 'ARM'))):
    TP(ref, net, ox + 215.9, oy + 43.18 + i * 6.35)
s.text('GATE_LOGIC = FLASH_CMD and OS1_Q and ARM and not HOLD. U2A = flash one-shot, U2B = hold-off one-shot. C31, C32 and C33 decouple U2, U3 and U4. TP8 and TP9 read OS1_Q and HOLD through 10k (R37, R38, block M).', ox, oy + 106.68, 1.27)

# ------------------------------------------------------------------ F: controller
ox, oy = X1, Y3
title('F. Controller: ESP32-S3 board on two 1x22 sockets', ox, oy, W1, H,
      'DevKitC-1 pin order, WROOM-1 N16R8 module, rows 25.4 mm apart. Pin 1 of each socket is at the antenna end.')
s.text('J2 is the row that faces into the board. J3 is the outer row. Rev O: J3 carries signals (cameras C and D, radar port 2, I2C).', ox, oy + 16.51, 1.27)
# Every rev N pin keeps its job. New in rev O: GPIO3 and GPIO46 (camera C and D triggers, both low or floating at reset),
# GPIO41 and GPIO42 (camera C and D strobe inputs), GPIO47, GPIO40, GPIO39, GPIO21 (radar port 2 on I2S1), GPIO1, GPIO2 (I2C).
# Not used: GPIO0, GPIO45 (strapping), GPIO19, GPIO20 (USB), GPIO35 to GPIO37 (octal PSRAM), GPIO38, GPIO48 (RGB LED),
# TX and RX (UART0 to the USB bridge).
J2_PINS = (('3V3', '+3V3'), ('3V3', '+3V3'), ('RST', None), ('GPIO4  radar 1 data in', 'I2S_DIN'), ('GPIO5  radar 1 bit clock', 'I2S_BCLK'),
           ('GPIO6  radar 1 word clock', 'I2S_WS'), ('GPIO7  radar 1 master clock', 'MCLK_MCU'), ('GPIO15 camera A strobe', 'STB_A'),
           ('GPIO16 camera B strobe', 'STB_B'), ('GPIO17 camera A trigger', 'FSIN_A_CMD'), ('GPIO18 microphone trigger', 'MIC_TRIG_N'),
           ('GPIO8  flash', 'FLASH_MCU'), ('GPIO3  camera C trigger', 'FSIN_C_CMD'), ('GPIO46 camera D trigger', 'FSIN_D_CMD'), ('GPIO9  arm', 'ARM_MCU'),
           ('GPIO10 bank voltage (ADC1)', 'VBANK_SNS'), ('GPIO11 camera B trigger', 'FSIN_B_CMD'), ('GPIO12 debug', 'IO12'), ('GPIO13 debug', 'IO13'),
           ('GPIO14 debug', 'IO14'), ('5V', '+5V'), ('G', 'GND'))
J3_PINS = (('G', 'GND'), ('TX', None), ('RX', None), ('GPIO1  I2C SDA', 'I2C_SDA'), ('GPIO2  I2C SCL', 'I2C_SCL'),
           ('GPIO42 camera C strobe', 'STB_C'), ('GPIO41 camera D strobe', 'STB_D'), ('GPIO40 radar 2 bit clock', 'R2_BCLK_MCU'),
           ('GPIO39 radar 2 word clock', 'R2_WS_MCU'), ('GPIO38 (LED on some boards)', None), ('GPIO37 (PSRAM)', None),
           ('GPIO36 (PSRAM)', None), ('GPIO35 (PSRAM)', None), ('GPIO0 (boot)', None), ('GPIO45 (boot)', None),
           ('GPIO48 (LED on some boards)', None), ('GPIO47 radar 2 master clock', 'R2_MCLK_MCU'), ('GPIO21 radar 2 data in', 'R2_DIN_MCU'),
           ('GPIO20 (USB)', None), ('GPIO19 (USB)', None), ('G', 'GND'), ('G', 'GND'))
j2 = s.place('Connector:Conn_01x22_Socket', 'J2', 'S3 board, inner row', ox + 40.64, oy + 50.8, footprint=FP['sock22'])
for i, (name, net) in enumerate(J2_PINS):
    conn(j2.pin(i + 1), net, {0: 5.08, 1: 12.7, 20: 5.08, 21: 12.7}.get(i, 2.54))
    s.text(name, ox + 44.45, oy + 25.9 + i * 2.54, 1.0)
j3 = s.place('Connector:Conn_01x22_Socket', 'J3', 'S3 board, outer row', ox + 104.14, oy + 50.8, footprint=FP['sock22'])
for i, (name, net) in enumerate(J3_PINS):
    conn(j3.pin(i + 1), net, {0: 5.08, 20: 5.08, 21: 12.7}.get(i, 2.54))
    s.text(name, ox + 107.95, oy + 25.9 + i * 2.54, 1.0)
C('C40', '10uF 25V', ox + 12.7, oy + 96.52, '+3V3', 'GND')
C('C41', '100nF', ox + 33.02, oy + 96.52, '+3V3', 'GND')
C('C42', '10uF 25V', ox + 50.8, oy + 96.52, '+5V', 'GND')
s.text('Logic runs from the 3V3 pin of the S3 board.', ox + 60.96, oy + 93.98, 1.27)
s.text('5 V comes from its USB ports.', ox + 60.96, oy + 97.79, 1.27)

# ------------------------------------------------------------------ G: camera interface A and B
CAM_NOTE_LINK = '0 ohm link from the controller pin to the camera trigger. To decrease the trigger current, put a resistor in the trigger wire of the camera cable, or (rev O, assembled by hand) fit a resistor in place of this link.'


def camera(name, link_ref, jref, up_ref, ser_ref, pd_ref, ox, y, optional):
    opt = (OPT + '(cameras C and D). ') if optional else ''
    r = s.place('Device:R', link_ref, '0R', ox + 71.12, y, rot=90, footprint=FP['r0805'], ref_at=(0, -3.0), val_at=(0, 3.6),
                fields={'Notes': opt + CAM_NOTE_LINK})
    conn(r.pin(1), 'FSIN_%s_CMD' % name, 5.08)
    conn(r.pin(2), 'FSIN_%s' % name, 5.08)
    j = s.place('Connector:Conn_01x04_Pin', jref, 'Camera %s' % name, ox + 99.06, y, footprint=FP['ph4'],
                fields={'MPN': 'S4B-PH-K-S(LF)(SN)', 'Notes': opt + 'JST PH, side entry, through-hole. 1 = FSIN+, 2 = GND, 3 = STROBE+, 4 = GND (same as rev N).'})
    conn(j.pin(1), 'FSIN_%s' % name); conn(j.pin(2), 'GND', 15.24); conn(j.pin(3), 'STROBE_%s' % name); conn(j.pin(4), 'GND', 15.24)
    R(up_ref, '4.7k', ox + 134.62, y, '+3V3', 'STROBE_%s' % name,
      fields={'Notes': opt + 'Pull-up for the camera strobe output, which is an optocoupler switch to ground (about 0.7 mA).'})
    R(ser_ref, '1k', ox + 147.32, y, 'STROBE_%s' % name, 'STB_%s' % name,
      fields={'Notes': opt + 'Series resistor between the camera cable and the controller pin.'})
    if pd_ref:
        R(pd_ref, '100k', ox + 54.61, y + 10.16, 'FSIN_%s_CMD' % name, 'GND',
          fields={'Notes': 'Always fitted (also without cameras C and D): holds the strapping pin low while the controller pin floats at reset.'})


ox, oy = X3, Y2
title('G. Camera trigger out and strobe in: cameras A and B', ox, oy, W3, H,
      'Each controller pin drives the trigger LED of one camera (200 ohm on the camera, about 10 mA at 3.3 V). The camera strobe output is a switch to ground: a pull-up makes it a logic signal.')
camera('A', 'R51', 'J4', 'R111', 'R54', None, ox, oy + 33.02, False)
camera('B', 'R52', 'J5', 'R112', 'R56', None, ox, oy + 81.28, False)
for i, (ref, net) in enumerate((('TP12', 'FSIN_A'), ('TP13', 'STB_A'), ('TP14', 'STB_B'), ('TP22', 'FSIN_B'))):
    TP(ref, net, ox + 162.56, oy + 50.8 + i * 7.62)
s.text('J4, J5, J7, J8: 1 = FSIN+, 2 = FSIN- (GND), 3 = STROBE+, 4 = STROBE- (GND). The camera has two 2-pin headers; a plus sign is printed beside each.', ox, oy + 106.68, 1.27)
s.text('Trigger: GPIO17 = camera A, GPIO11 = camera B, GPIO3 = camera C, GPIO46 = camera D, active high, 3.3 V. The camera input is an optocoupler LED.', ox, oy + 110.49, 1.27)
s.text('Strobe: STB_A (GPIO15), STB_B (GPIO16), STB_C (GPIO42), STB_D (GPIO41) are low while that camera shutter is open, high when it is closed or no camera is connected.', ox, oy + 114.3, 1.27)

# ------------------------------------------------------------------ L: camera interface C and D (optional)
ox, oy = X4, Y2
title('L. Cameras C and D (optional section)', ox, oy, W3, H,
      'The same circuit as cameras A and B. R59 and R60 hold the trigger lines low at reset (GPIO3 floats, GPIO46 has a weak pull-down).')
camera('C', 'R53', 'J7', 'R113', 'R57', 'R59', ox, oy + 33.02, True)
camera('D', 'R55', 'J8', 'R114', 'R58', 'R60', ox, oy + 76.2, True)
for i, (ref, net) in enumerate((('TP28', 'FSIN_C'), ('TP30', 'STB_C'), ('TP29', 'FSIN_D'), ('TP31', 'STB_D'))):
    TP(ref, net, ox + 172.72, oy + 22.86 + i * 7.62)

# ------------------------------------------------------------------ H: microphone trigger
ox, oy = X2, Y3
title('H. Microphone impact trigger', ox, oy, W2, H,
      'Window comparator: MIC_TRIG_N goes low when the signal leaves the band around mid-rail. RV1 sets the band.')
j6 = s.place('Connector:Conn_01x04_Pin', 'J6', 'Mic source', ox + 5.08, oy + 30.48, footprint=FP['h4'],
             fields={'Notes': 'One 2.54 mm shunt on pins 2-3 connects the onboard microphone. For a microphone module: take the shunt off and connect the module to pin 1 (3.3 V), pin 2 (signal) and pin 4 (ground).'})
conn(j6.pin(1), '+3V3', 5.08); conn(j6.pin(2), 'MIC_SIG'); conn(j6.pin(3), 'MIC_AMP'); conn(j6.pin(4), 'GND', 15.24)
R('R70', '10k', ox + 40.64, oy + 43.18, 'MIC_SIG', 'MIC_IN')
vchain(ox + 55.88, oy + 25.4, [('R', 'R71', '100k', FP['r0805'], {}), ('R', 'R72', '100k', FP['r0805'], {})], ['+3V3', 'MIC_IN', 'GND'])
C('C70', '100pF', ox + 55.88, oy + 68.58, 'MIC_IN', 'GND')
r73 = part2('R', 'R73', '10k', ox + 78.74, oy + 22.86, FP['r0805'])
r75 = part2('R', 'R75', '1k', ox + 78.74, oy + 38.1, FP['r0805'])
rv = s.place('Device:R_Potentiometer_Trim', 'RV1', '20k', ox + 78.74, oy + 53.34, footprint=FP['trim'],
             fields={'MPN': '3296W-1-203', 'Notes': 'Rev O: multi-turn cermet trimmer, through-hole, pins in line (rev N: TC33X surface mount).'},
             ref_at=(-8.9, -1.27), val_at=(-8.9, 1.27))
r74 = part2('R', 'R74', '10k', ox + 78.74, oy + 68.58, FP['r0805'])
conn(r73.pin(1), '+3V3'); link(r73.pin(2), r75.pin(1), 'MIC_VH'); link(r75.pin(2), rv.pin(1), 'MIC_VT')
link(rv.pin(3), r74.pin(1), 'MIC_VL'); conn(rv.pin(2), 'MIC_VL'); conn(r74.pin(2), 'GND')
C('C71', '100nF', ox + 99.06, oy + 27.94, 'MIC_VH', 'GND')
C('C72', '100nF', ox + 99.06, oy + 68.58, 'MIC_VL', 'GND')
ua = s.place('Comparator:LM393', 'U9', 'LM393', ox + 127.0, oy + 30.48, unit=1, footprint=FP['soic8'], fields={'MPN': 'LM393DR2G'})
conn(ua.pin(3), 'MIC_VH'); conn(ua.pin(2), 'MIC_IN'); conn(ua.pin(1), 'MIC_CMP_N')
ub = s.place('Comparator:LM393', 'U9', 'LM393', ox + 127.0, oy + 53.34, unit=2, footprint=FP['soic8'], fields={'MPN': 'LM393DR2G'})
conn(ub.pin(5), 'MIC_IN'); conn(ub.pin(6), 'MIC_VL'); conn(ub.pin(7), 'MIC_CMP_N')
R('R76', '4.7k', ox + 152.4, oy + 22.86, '+3V3', 'MIC_CMP_N')
TP('TP15', 'MIC_IN', ox + 111.76, oy + 78.74)
TP('TP16', 'MIC_TRIG_N', ox + 111.76, oy + 86.36)
C('C73', '100nF', ox + 134.62, oy + 83.82, '+5V', 'GND')
u9p = s.place('Comparator:LM393', 'U9', 'LM393', ox + 147.32, oy + 83.82, unit=3, footprint=FP['soic8'], fields={'MPN': 'LM393DR2G'})
conn(u9p.pin(8), '+5V'); conn(u9p.pin(4), 'GND')
R('R41', '470R', ox + 152.4, oy + 45.72, 'MIC_CMP_N', 'MIC_TRIG_N', fields={'Notes': 'Between the comparator outputs and GPIO18, in case firmware ever drives the pin.'})
s.text('J6: 1 = 3V3, 2 = signal to the comparator, 3 = onboard microphone, 4 = GND. Shunt on 2-3 = onboard microphone. Module (MAX4466 type): shunt off, wire to 1, 2 and 4.', ox, oy + 106.68, 1.27)

# ------------------------------------------------------------------ I: mounting
ox, oy = X3, Y3
title('I. Mounting', ox, oy, 106.68, 86.36, 'Mounting holes, M3.')
for i in range(4):
    s.place('Mechanical:MountingHole', 'H%d' % (i + 1), 'M3', ox + 10.16 + i * 15.24, oy + 62.23, footprint=FP['hole'], in_bom=False)
for i in range(3):         # rev O: marks for the alignment of the stencil (and of a camera, if a builder uses one)
    s.place('Mechanical:Fiducial', 'FID%d' % (i + 1), 'Fiducial', ox + 10.16 + i * 15.24, oy + 76.2, footprint='Fiducial:Fiducial_1mm_Mask2mm', in_bom=False)

# ------------------------------------------------------------------ J: onboard microphone
ox, oy = X3 + 116.84, Y3
title('J. Onboard microphone', ox, oy, 124.46, 86.36, 'Electret capsule and amplifier for the impact trigger.')
s.text('MK1 hears from the front of the board. U11: high-pass about 320 Hz, low-pass about 16 kHz.', ox, oy + 8.89, 1.27)
s.text('J9 gain shunt: none = about 5, pins 1-2 = about 23, pins 2-3 = about 105.', ox, oy + 11.43, 1.27)
mk = s.place('Device:Microphone_Condenser', 'MK1', 'Electret 6mm', ox + 12.7, oy + 35.56, footprint=FP['mic'],
             fields={'MPN': 'GMI6050P-42db', 'Notes': 'Rev O: electret capsule, 6 mm, two PCB pins, about -42 dBV/Pa (rev N: ZTS6117 MEMS). Pin 1 (minus) is the case: square pad.'})
conn(mk.pin(1), 'GND'); conn(mk.pin(2), 'MIC_OUT')
R('R78', '2.2k', ox + 22.86, oy + 22.86, 'MIC_VDD', 'MIC_OUT', fields={'Notes': 'Rev O: bias resistor of the electret capsule (its data sheet load is 2.2k).'})
C('C76', '10nF C0G 1%', ox + 35.56, oy + 35.56, 'MIC_OUT', 'MIC_AP',
  fields={'Notes': 'C0G/NP0: no class 2 ceramic in the signal path (it turns vibration into signal). With R87 and R78 the high-pass is about 320 Hz.'})
vchain(ox + 48.26, oy + 25.4, [('R', 'R79', '100k', FP['r0805'], {}), ('R', 'R82', '100k', FP['r0805'], {})], ['+3V3', 'MIC_VB', 'GND'])
R('R87', '47k', ox + 60.96, oy + 35.56, 'MIC_VB', 'MIC_AP')
u11 = s.place('Amplifier_Operational:LMV321', 'U11', 'LMV321', ox + 86.36, oy + 35.56, footprint=FP['sot235'],
              fields={'MPN': 'LMV321IDBVR'})
conn(u11.pin(1), 'MIC_AP'); conn(u11.pin(3), 'MIC_AN'); conn(u11.pin(4), 'MIC_AMP')
conn(u11.pin(5), '+3V3'); conn(u11.pin(2), 'GND')
R('R83', '100k', ox + 116.84, oy + 30.48, 'MIC_AMP', 'MIC_AN')
C('C80', '100pF', ox + 106.68, oy + 30.48, 'MIC_AMP', 'MIC_AN')
j9 = s.place('Connector:Conn_01x03_Pin', 'J9', 'Mic gain', ox + 91.44, oy + 53.34, footprint=FP['h3'],
             fields={'Notes': 'Gain select, one 2.54 mm shunt: none = about 5, pins 1-2 = about 23, pins 2-3 = about 105.'})
conn(j9.pin(1), 'MIC_GM'); conn(j9.pin(2), 'GND', 12.7); conn(j9.pin(3), 'MIC_GH')
r77 = R('R77', '1k', ox + 10.16, oy + 71.12, '+3V3', 'MIC_VDD', fields={'Notes': 'Rev O: 1k with C74 47 uF, a supply filter at about 3.4 Hz. The capsule gets about 1.7 V at its 0.5 mA maximum current, more at its usual current.'})
p = r77.pin(2)
s.power_symbol('PWR_FLAG', p.x - 5.08, p.y + 2.54)
s.wire((p.x, p.y + 2.54), (p.x - 5.08, p.y + 2.54))
C('C74', '47uF 10V', ox + 22.86, oy + 71.12, 'MIC_VDD', 'GND', FP['c1206'], fields={'Notes': 'Rev O: 47 uF X5R 1206 (rev N: 1 uF). With R77 a filter at about 3.4 Hz.'})
C('C75', '100nF', ox + 35.56, oy + 71.12, 'MIC_VDD', 'GND')
C('C78', '100nF', ox + 48.26, oy + 71.12, '+3V3', 'GND')
C('C79', '1uF 50V', ox + 60.96, oy + 71.12, 'MIC_VB', 'GND')
C('C77', '1uF 50V', ox + 73.66, oy + 71.12, 'MIC_AN', 'MIC_AG')
R('R84', '24k', ox + 86.36, oy + 71.12, 'MIC_AG', 'GND')
R('R85', '5.6k', ox + 99.06, oy + 71.12, 'MIC_AG', 'MIC_GM')
R('R86', '1k', ox + 111.76, oy + 71.12, 'MIC_AG', 'MIC_GH')

# ------------------------------------------------------------------ K: radar ports (optional sections)
ox, oy = X4, Y1
title('K. Radar expansion ports (optional sections)', ox, oy, W3, H,
      'Radar circuits are on daughterboards. Each port: own fused supplies, own clocks with series resistors at the controller pins. See hardware/docs/radar-expansion-header.md.')
s.text('RADAR 1 (J14) = I2S0 on GPIO4 to GPIO7 (the rev N radar pins). RADAR 2 (J15) = I2S1 on GPIO47, GPIO40, GPIO39, GPIO21. I2C on GPIO1 (SDA), GPIO2 (SCL) for both.', ox, oy + 8.89, 1.27)
s.text('Pinout of both: 1 +15V_EXP, 2 GND, 3 GND, 4 +5V, 5 +3V3, 6 GND, 7 MCLK, 8 GND, 9 BCLK, 10 WS, 11 DATA (in), 12 GND, 13 SDA, 14 SCL.', ox, oy + 11.43, 1.27)
PORTS = (('1', 'J14', ('F2', 'F3', 'F4'), ('R100', 'R43', 'R44', 'R40'), ('MCLK_MCU', 'I2S_BCLK', 'I2S_WS', 'I2S_DIN'), 0.0),
         ('2', 'J15', ('F5', 'F6', 'F7'), ('R45', 'R46', 'R47', 'R48'), ('R2_MCLK_MCU', 'R2_BCLK_MCU', 'R2_WS_MCU', 'R2_DIN_MCU'), 116.84))
for n, jref, fuses, rs_, mcu, dx in PORTS:
    opt = OPT + '(radar port %s). ' % n
    px = ox + dx
    j = s.place('Connector_Generic:Conn_02x07_Odd_Even', jref, 'RADAR %s' % n, px + 76.2, oy + 63.5, footprint=FP['idc14'],
                fields={'Notes': opt + '2 x 7 shrouded box header, 2.54 mm, vertical, through-hole. Key slot toward the board edge.'})
    pre = 'R%s_' % n
    # fix of the review: no supply pin is one pitch from a different supply pin
    nets = {1: pre + '15V', 2: 'GND', 3: 'GND', 4: pre + '5V', 5: pre + '3V3', 6: 'GND', 7: pre + 'MCLK', 8: 'GND', 9: pre + 'BCLK',
            10: pre + 'WS', 11: pre + 'DATA', 12: 'GND', 13: 'I2C_SDA', 14: 'I2C_SCL'}
    for k, net in nets.items():
        conn(j.pin(k), net, 5.08)
    R(('R63', 'R64')[int(n) - 1], '4.7R 1W', px + 10.16, oy + 50.8, pre + '15VF', pre + '15V', FP['r2512'],
      fields={'Notes': opt + 'Limits the current into the capacitors of a daughterboard and the current of a short circuit until the fuse trips (calculation in radar-expansion-header.md).'})
    PTC(fuses[0], '0.2A hold', px + 10.16, oy + 30.48, '+15V', pre + '15VF', FP['f1206'],
        fields={'MPN': 'BSMD1206-020-24V', 'Notes': opt + 'Resettable fuse, 0.2 A hold, 0.46 A trip, 24 V. Design current 150 mA.'})
    PTC(fuses[1], '0.1A hold', px + 25.4, oy + 30.48, '+5V', pre + '5V', FP['f0805'],
        fields={'MPN': 'SMD0805-010', 'Notes': opt + 'Resettable fuse, 0.1 A hold, 0.3 A trip. Design current 50 mA.'})
    PTC(fuses[2], '0.1A hold', px + 40.64, oy + 30.48, '+3V3', pre + '3V3', FP['f0805'],
        fields={'MPN': 'SMD0805-010', 'Notes': opt + 'Resettable fuse, 0.1 A hold, 0.3 A trip. Design current 50 mA.'})
    for i, (ref, a, b, val, note) in enumerate(((rs_[0], mcu[0], pre + 'MCLK', '47R', 'Series resistor at the clock pin.'),
                                                (rs_[1], mcu[1], pre + 'BCLK', '47R', 'Series resistor at the clock pin.'),
                                                (rs_[2], mcu[2], pre + 'WS', '47R', 'Series resistor at the clock pin.'),
                                                (rs_[3], pre + 'DATA', mcu[3], '100R', 'Protects the controller pin if both sides drive DATA.'))):
        R(ref, val, px + 10.16 + i * 15.24, oy + 78.74, a, b, fields={'Notes': opt + note})
for ref, net, x in (('R65', 'I2S_DIN', 30.48), ('R66', 'R2_DIN_MCU', 45.72)):
    R(ref, '100k', ox + x, oy + 96.52, net, 'GND',
      fields={'Notes': 'Always fitted: holds the data input of the controller low when no radar board is connected (the firmware can start a shot from noise on a floating pin).'})
for ref, net in (('R61', 'I2C_SDA'), ('R62', 'I2C_SCL')):
    R(ref, '4.7k', ox + 200.66 + (ref == 'R62') * 15.24, oy + 96.52, '+3V3', net,
      fields={'Notes': OPT + '(radar ports). I2C pull-up for both ports. Leave out if GPIO1 and GPIO2 are used as analog inputs.'})

# ------------------------------------------------------------------ M: safety, development and sync
ox, oy = X4, Y3
title('M. Safety, development access and sync', ox, oy, W3, H,
      'Each part joins the rest of the sheet by net name.')
s.text('C103 AC-couples the gate driver input: a stuck logic level turns the gate off after about 0.25 ms.', ox, oy + 8.89, 1.27)
s.text('R101 and D7 hold the gate driver supply at 12 V even if the charger delivers 20 V.   J10: shunt on 1-2 = SAFE (strobe disarmed), park it on 2-3 to run.', ox, oy + 11.43, 1.27)
s.text('GPIO10 reads the bank voltage (x 0.130).   J12: 1 = 3V3, 2 = GPIO12, 3 = GPIO13, 4 = GPIO14, 5 = GND, 6 = GND.  HOLD is on TP9; NX is probed at U3 pin 4.', ox, oy + 13.97, 1.27)
s.text('J13 (optional section, sync): 1 = SYNC_OUT (the real flash, 5 V through 470R), 2 = GND, 3 and 4 = not connected.', ox, oy + 16.51, 1.27)
y1 = oy + 33.02
C('C103', '22nF', ox + 7.62, y1, 'GATE_LOGIC', 'GATE_DRV', fields={'Notes': 'X7R 50 V. AC coupling into the gate driver; with R34 (10k) the time constant is 220 us.'})
R('R101', '1k', ox + 25.4, y1, '+15V', 'DRV_VDD', FP['r1206'], fields={'Notes': 'Drops the rail to the 12 V clamp D7. 1206 for the 20 V fault case.'})
d7 = s.place('Diode:BZT52Bxx', 'D7', 'BZT52C12', ox + 43.18, y1, rot=270, footprint=FP['sod123'], fields={'MPN': 'BZT52C12', 'Notes': '12 V clamp on the gate driver supply.'})
conn(d7.pin(1), 'DRV_VDD'); conn(d7.pin(2), 'GND')
R('R102', '470R', ox + 60.96, y1, 'ARM_MCU', 'ARM', fields={'Notes': 'Lets the SAFE shunt hold ARM low against the controller pin.'})
R('R103', '100k', ox + 106.68, y1, 'VBANK', 'VBANK_SNS')
R('R104', '15k', ox + 124.46, y1, 'VBANK_SNS', 'GND')
C('C104', '100nF', ox + 142.24, y1, 'VBANK_SNS', 'GND')
R('R107', '470R', ox + 190.5, y1, 'SYNC_DRV', 'SYNC_OUT', fields={'Notes': OPT + '(sync output).'})
y3 = oy + 50.8
R('R37', '10k', ox + 7.62, y3, 'OS1_Q', 'OS1_TP', fields={'Notes': 'TP8 reads OS1_Q through this, so nothing that touches the test pad or its track can hold the one-shot output.'})
R('R38', '10k', ox + 25.4, y3, 'HOLD', 'HOLD_TP', fields={'Notes': 'TP9 reads HOLD through this.'})
r39 = part2('R', 'R39', '1k', ox + 78.74, y1, FP['r0805'], fields={'Notes': 'With D8, a visible lamp across the emitter strings.'})
conn(r39.pin(1), 'VBANK')
d8 = s.place('Device:LED', 'D8', 'Red', ox + 78.74, y1 + 15.24, rot=90, footprint=FP['led0805'],
             fields={'Notes': 'IR ON: lit while the switched bus is held low, which is when the emitters are lit. A 47 us flash is too short to see; steady light means a fault.'}, **VTXT)
link(r39.pin(2), d8.pin(2), 'IR_LED'); conn(d8.pin(1), 'SW')
y2 = oy + 71.12
C('C105', '100nF', ox + 109.22, y2, '+5V', 'GND', fields={'Notes': OPT + '(sync output).'})
u15 = s.place('74xGxx:74AHCT1G125', 'U15', '74AHCT1G125', ox + 147.32, y2, footprint=FP['sot235'], fields={'MPN': 'SN74AHCT1G125DBVR', 'Notes': OPT + '(sync output).'},
              ref_at=(3.81, -6.35), val_at=(3.81, 7.62))
conn(u15.pin(2), 'GATE_LOGIC'); conn(u15.pin(1), 'GND', 5.08); conn(u15.pin(5), '+5V'); conn(u15.pin(3), 'GND'); conn(u15.pin(4), 'SYNC_DRV')
j10 = s.place('Connector:Conn_01x03_Pin', 'J10', 'SAFE', ox + 172.72, y2 - 2.54, footprint=FP['h3'],
              fields={'Notes': 'Shunt on pins 1-2 = SAFE: ARM held at ground, no flash can be commanded. Park the shunt on pins 2-3 to run.'})
conn(j10.pin(1), 'ARM'); conn(j10.pin(2), 'GND', 10.16); s.nc(j10.pin(3))
j12 = s.place('Connector:Conn_01x06_Pin', 'J12', 'Debug', ox + 208.28, y2 - 7.62, footprint=FP['h6'])
for i, net in enumerate(('+3V3', 'IO12', 'IO13', 'IO14', 'GND', 'GND')):
    conn(j12.pin(i + 1), net, {0: 5.08, 4: 5.08, 5: 12.7}.get(i, 2.54))
j13 = s.place('Connector:Conn_01x04_Pin', 'J13', 'Sync', ox + 7.62, oy + 99.06, footprint=FP['ph4v'],
              fields={'MPN': 'B4B-PH-K-S(LF)(SN)', 'Notes': OPT + '(sync output). JST PH, top entry, through-hole.'})
conn(j13.pin(1), 'SYNC_OUT'); conn(j13.pin(2), 'GND', 15.24); s.nc(j13.pin(3)); s.nc(j13.pin(4))
TP('TP27', 'ARM_MCU', ox + 53.34, oy + 96.52)
for i in range(4):
    g = s.place('Connector:TestPoint', 'TP%d' % (23 + i), 'GND', ox + 127.0 + i * 22.86, oy + 104.14, rot=90, footprint=FP['tpg'], in_bom=False,
                hide_value=True, ref_at=(-8.6, 0))
    conn(g.pin(1), 'GND')

# Power flag for the gate driver supply. DRV_VDD is fed through R101 and clamped by D7, so no power output pin drives it.
_p = d7.pin(1)
s.wire((_p.x, _p.y - 2.54), (_p.x - 5.08, _p.y - 2.54))
s.power_symbol('PWR_FLAG', _p.x - 5.08, _p.y - 2.54)

from sexp import Sym as S
from parts import LCSC_BY_VALUE, LCSC_BY_REF


def _lcsc_pass():
    """Write the LCSC part number of each part into a hidden LCSC field (rev O: the kit list, no assembly service)."""
    n = 0
    for sym in s.items:
        if not (isinstance(sym, list) and sym and str(sym[0]) == 'symbol'):
            continue
        props = {str(p[1]): p for p in sym if isinstance(p, list) and p and str(p[0]) == 'property'}
        if 'Reference' not in props or str(props['Reference'][2]).startswith('#'):
            continue
        ref, val, fp = str(props['Reference'][2]), str(props['Value'][2]), str(props['Footprint'][2])
        pick = LCSC_BY_REF.get(ref) or (LCSC_BY_VALUE.get((val, fp.split(':')[-1].split('_')[1] if '_' in fp else fp)) if ref[0] in 'RC' else None)
        if not pick:
            continue
        where = len(sym) - 1 - sum(1 for q in sym if isinstance(q, list) and q and str(q[0]) in ('pin', 'instances'))
        at = props['Footprint'][3]
        new = [('LCSC', pick[0])] + ([('MPN', pick[1])] if pick[1] and 'MPN' not in props else [])
        for name, value in new:
            where += 1
            sym.insert(where, [S('property'), name, value, list(at), [S('effects'), [S('font'), [S('size'), 1.27, 1.27]], S('hide')]])
        n += 1
    return n


print('LCSC part numbers on', _lcsc_pass(), 'symbols')

if __name__ == '__main__':
    out = sys.argv[1] if len(sys.argv) > 1 else 'out'
    os.makedirs(out, exist_ok=True)
    s.write(os.path.join(out, PROJECT + '.kicad_sch'))
    json.dump({'%s.%s' % k: v for k, v in s.expected.items()}, open(os.path.join(out, 'expected_nets.json'), 'w'), indent=1)
    print('symbols', sum(1 for it in s.items if str(it[0]) == 'symbol'), 'expected pins', len(s.expected))
