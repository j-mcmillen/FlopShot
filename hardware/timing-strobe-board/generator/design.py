"""FlopShot timing and strobe board, rev K. Run: python3 design.py <outdir>"""
import sys, json, os
from schgen import Schematic

PROJECT = 'timing-strobe-board'
s = Schematic(PROJECT, 'FlopShot launch monitor: timing and strobe board', 'K', 'A1')
POWER = ('GND', '+3V3', '+5V', '+15V')

FP = dict(
    r0603='Resistor_SMD:R_0603_1608Metric', r0805='Resistor_SMD:R_0805_2012Metric', r2512='Resistor_SMD:R_2512_6332Metric',
    c0603='Capacitor_SMD:C_0603_1608Metric', c0805='Capacitor_SMD:C_0805_2012Metric', c1206='Capacitor_SMD:C_1206_3216Metric',
    cp10='Capacitor_SMD:CP_Elec_10x10.5', cp63='Capacitor_SMD:CP_Elec_6.3x7.7',
    sot236='Package_TO_SOT_SMD:SOT-23-6', sot235='Package_TO_SOT_SMD:SOT-23-5', vssop8='Package_SO:VSSOP-8_2.3x2mm_P0.5mm',
    soic8='Package_SO:SOIC-8_3.9x4.9mm_P1.27mm', dpak='Package_TO_SOT_SMD:TO-252-2', sma='Diode_SMD:D_SMA',
    f1812='Fuse:Fuse_1812_4532Metric', r1206='Resistor_SMD:R_1206_3216Metric', sod123='Diode_SMD:D_SOD-123',
    usbc='Connector_USB:USB_C_Receptacle_GCT_USB4110', mic='GolfSim:ZillTek_ZTS6117_2.75x1.85mm', klc2='GolfSim:RFbeam_K-LC2_THT', tssop14='Package_SO:TSSOP-14_4.4x5mm_P0.65mm', essop10='GolfSim:ESSOP-10-1EP_3.9x4.9mm_P1mm_EP2.1x3.3mm', led0603='LED_SMD:LED_0603_1608Metric',
    ph4='Connector_JST:JST_PH_S4B-PH-SM4-TB_1x04-1MP_P2.00mm_Horizontal', ph4v='Connector_JST:JST_PH_B4B-PH-K_1x04_P2.00mm_Vertical', sock22='Connector_PinSocket_2.54mm:PinSocket_1x22_P2.54mm_Vertical',
    link='Resistor_SMD:R_1206_3216Metric', h3='Connector_PinHeader_2.54mm:PinHeader_1x03_P2.54mm_Vertical',
    h6='Connector_PinHeader_2.54mm:PinHeader_1x06_P2.54mm_Vertical', jack='Connector_BarrelJack:BarrelJack_Horizontal',
    trim='Potentiometer_SMD:Potentiometer_Bourns_TC33X_Vertical', tp='TestPoint:TestPoint_Pad_D1.5mm',
    tpg='TestPoint:TestPoint_THTPad_D2.0mm_Drill1.0mm', tool='GolfSim:ToolingHole_1.152mm',
    hole='MountingHole:MountingHole_3.2mm_M3')
TXT = dict(ref_at=(2.54, -1.27), val_at=(2.54, 1.27))          # text to the right of a vertical two-pin part
VTXT = dict(ref_at=(5.08, -1.27), val_at=(6.35, 1.52))         # same, for parts drawn rotated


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
    lib = {'R': 'Device:R', 'C': 'Device:C', 'CP': 'Device:C_Polarized'}[kind]
    k = dict(TXT); k.update(kw)
    return s.place(lib, ref, val, x, y, footprint=fp, **k)


def vp(kind, ref, val, x, y, top, bot, fp, **kw):
    """Vertical two-pin part, pin 1 on top, each end on its own stub."""
    p = part2(kind, ref, val, x, y, fp, **kw)
    conn(p.pin(1), top); conn(p.pin(2), bot)
    return p


def R(ref, val, x, y, top, bot, fp=FP['r0603'], **kw):
    return vp('R', ref, val, x, y, top, bot, fp, **kw)


def C(ref, val, x, y, top, bot, fp=FP['c0603'], **kw):
    return vp('C', ref, val, x, y, top, bot, fp, **kw)


def CP(ref, val, x, y, top, bot, fp, **kw):
    return vp('CP', ref, val, x, y, top, bot, fp, **kw)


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

# ------------------------------------------------------------------ A: power input
ox, oy = X1, Y1
title('A. USB-C PD input, 15 V', ox, oy, W1, H, 'U10 asks the charger for 15 V. Fuse, back-feed diode, TVS. This port powers the strobe only.')
j1 = s.place('Connector:USB_C_Receptacle_USB2.0_16P', 'J1', 'USB-C PD in', ox + 12.7, oy + 45.72, footprint=FP['usbc'],
             fields={'MPN': 'USB4110-GF-A', 'Notes': 'GCT, 16 pin, all surface mount, two locating pegs. Power only: D+, D- and SBU are not used.'})
conn(j1.pin('A4'), 'VBUS', 5.08)
for n in ('A9', 'B4', 'B9'):
    s.mark(j1.pin(n), 'VBUS')
conn(j1.pin('A5'), 'CC1', 5.08); conn(j1.pin('B5'), 'CC2', 5.08)
for n in ('A6', 'A7', 'B6', 'B7', 'A8', 'B8'):
    s.nc(j1.pin(n))
conn(j1.pin('A1'), 'GND')
for n in ('A12', 'B1', 'B12'):
    s.mark(j1.pin(n), 'GND')
conn(j1.pin('S1'), 'GND')
f1 = s.place('Device:Polyfuse', 'F1', '0.5A hold', ox + 48.26, oy + 15.24, rot=90, footprint=FP['f1812'],
             fields={'Notes': 'Resettable fuse, 0.5 A hold, rated 24 V or more, 1812'})
conn(f1.pin(1), 'VBUS'); conn(f1.pin(2), 'VIN_F')
d1 = s.place('Diode:SS34', 'D1', 'SS34', ox + 78.74, oy + 15.24, rot=180, footprint=FP['sma'],
             fields={'MPN': 'SS34', 'Notes': 'Stops the capacitor bank feeding back into the USB port'})
conn(d1.pin(2), 'VIN_F'); conn(d1.pin(1), '+15V', 5.08)
u10 = s.place('GolfSim:CH224K', 'U10', 'CH224A', ox + 66.04, oy + 45.72, footprint=FP['essop10'],
              fields={'MPN': 'CH224A', 'Notes': 'USB PD sink controller. Pad 11 is the exposed pad and the only ground. CH224A replaces the CH224K (same footprint): R5 and R6 are 0 ohm links for it. For a CH224K fit R5 = 1k, R6 = 10k and JP7.'})
conn(u10.pin(8), 'PD_VSENSE'); conn(u10.pin(7), 'CC2'); conn(u10.pin(6), 'CC1')
conn(u10.pin(1), 'PD_VDD'); conn(u10.pin(9), 'PD_CFG'); conn(u10.pin(11), 'GND')
for n in (2, 3, 10):
    s.nc(u10.pin(n))
conn(u10.pin(4), 'PD_DP'); conn(u10.pin(5), 'PD_DM')
R('R5', '0R', ox + 99.06, oy + 27.94, 'VBUS', 'PD_VDD', FP['r1206'], fields={'Notes': 'Link for the CH224A, whose supply pin takes VBUS directly. Fit 1k for a CH224K.'})
C('C9', '1uF 50V', ox + 114.3, oy + 27.94, 'PD_VDD', 'GND')
R('R6', '0R', ox + 99.06, oy + 58.42, 'VBUS', 'PD_VSENSE', fields={'Notes': 'Link for the CH224A. Fit 10k for a CH224K.'})
R('R7', '56k 1%', ox + 114.3, oy + 58.42, 'PD_CFG', 'GND', fields={'Notes': 'Sets the request: 6.8k = 9 V, 24k = 12 V, 56k = 15 V, not fitted = 20 V'})
s.text('J1 CC1 goes to U10 pin 6 and CC2 to pin 7, crossed on', ox + 31.75, oy + 69.85, 1.27)
s.text('purpose: the two CC pins do the same job, and this', ox + 31.75, oy + 72.39, 1.27)
s.text('keeps the tracks from crossing on the board.', ox + 31.75, oy + 74.93, 1.27)
s.text('Never run without R7: U10 would then ask for 20 V.', ox + 31.75, oy + 78.74, 1.27)
d2 = s.place('Diode:SMAJ16A', 'D2', 'SMAJ16A', ox + 30.48, oy + 93.98, rot=270, footprint=FP['sma'], fields={'MPN': 'SMAJ16A'}, **VTXT)
conn(d2.pin(1), '+15V'); conn(d2.pin(2), 'GND')
C('C1', '10uF 50V', ox + 45.72, oy + 93.98, '+15V', 'GND', FP['c1206'], fields={'Notes': 'X5R, 50 V part. Kept small on purpose: USB PD limits the capacitance a sink may put on VBUS.'})
C('C2', '100nF 50V', ox + 63.5, oy + 93.98, '+15V', 'GND')
C('C10', '1uF 50V', ox + 76.2, oy + 93.98, 'VBUS', 'GND')
R('R1', '1k', ox + 91.44, oy + 93.98, '+15V', 'LED_Z')
d6 = s.place('Diode:BZT52Bxx', 'D6', 'BZT52C11', ox + 101.6, oy + 93.98, rot=270, footprint=FP['sod123'],
             fields={'MPN': 'BZT52C11', 'Notes': '11 V zener: D3 lights only when the rail is near 15 V'}, ref_at=(3.81, -1.27), val_at=(6.6, 1.52))
conn(d6.pin(1), 'LED_Z'); conn(d6.pin(2), 'LED_A')
d3 = s.place('Device:LED', 'D3', 'Yellow', ox + 116.84, oy + 93.98, rot=90, footprint=FP['led0603'],
             fields={'MPN': 'NCD0603Y2', 'Notes': '15 V present. Yellow, about 2 V forward drop: a 3 V green or white part would raise the turn-on point.'}, ref_at=(3.81, -1.27), val_at=(5.3, 1.52))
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
R('R2', '68R 2W', ox + 10.16, oy + 27.94, '+15V', 'VBANK', FP['r2512'])
R('R3', '68R 2W', ox + 30.48, oy + 27.94, '+15V', 'VBANK', FP['r2512'])
CP('C3', '1000uF 25V', ox + 53.34, oy + 27.94, 'VBANK', 'GND', FP['cp10'], fields={'Notes': 'Surface-mount can, 10 mm diameter, 10.5 mm tall, low ESR'})
CP('C4', '1000uF 25V', ox + 78.74, oy + 27.94, 'VBANK', 'GND', FP['cp10'], fields={'Notes': 'Surface-mount can, 10 mm diameter, 10.5 mm tall, low ESR'})
TP('TP1', 'VBANK', ox + 109.22, oy + 27.94)
for i in range(4):
    C('C%d' % (5 + i), '10uF 50V', ox + 10.16 + i * 22.86, oy + 73.66, 'VBANK', 'GND', FP['c1206'],
      fields={'Notes': 'X5R, 50 V part. Place at the emitter strings and Q1.'})
R('R4', '4.7k', ox + 104.14, oy + 73.66, 'VBANK', 'GND')
s.text('R4 bleeds the bank to near zero about 30 s after power-off.', ox, oy + 101.6, 1.27)

# ------------------------------------------------------------------ C: emitter strings
ox, oy = X2, Y1
title('C. Emitter strings', ox, oy, W2, H, '6 strings of 2 x JNJ 3838 emitter. Remove a link to switch a string off. 3R gives about 2.4 A per string.')
STRING_LINKS = ('JP1', 'JP2', 'JP3', 'JP4', 'JP9', 'JP10')  # JP5 to JP8 are used elsewhere
for k in range(6):
    y = oy + 17.78 + k * 15.24
    x0 = ox + 33.02
    led = dict(footprint='GolfSim:LED_JNJ_3838_3P', fields={'MPN': 'JNJ-3838JID0113B90/42mil/845-860nm', 'Notes': 'Rated 1 A continuous, 3 A pulsed (100 us, 10 % duty); driven at about 2.4 A. Pad 1 cathode (JNJ pad 3), pad 2 anode (JNJ pads 1 and 2). The centre pad is ANODE, not ground. Use within 24 h of opening the bag; one reflow only. Confirm polarity on a real part before assembly.'},
               ref_at=(0, -3.6), val_at=(0, 4.4))
    da = s.place('Device:LED', 'D%d' % (10 + 2 * k), 'JNJ3838 850nm', x0, y, rot=180, **led)
    db = s.place('Device:LED', 'D%d' % (11 + 2 * k), 'JNJ3838 850nm', x0 + 22.86, y, rot=180, **led)
    rs = s.place('Device:R', 'R%d' % (10 + k), '3R 2W', x0 + 48.26, y, rot=90, footprint=FP['r2512'],
                 fields={'MPN': 'MFCR2512F3R00Q9R', 'Notes': 'Sets the flash current: about 2.4 A. Metal alloy, not wirewound.'}, ref_at=(0, -3.0), val_at=(0, 3.6))
    jp = s.place('Jumper:Jumper_2_Bridged', STRING_LINKS[k], '0R', x0 + 76.2, y, footprint=FP['link'],
                 fields={'Notes': 'String %d link: 0 ohm 1206. Remove to switch the string off.' % (1 + k)})
    conn(da.pin(2), 'VBANK', 5.08)
    link(da.pin(1), db.pin(2), 'STR%d_M' % (k + 1))
    link(db.pin(1), rs.pin(1), 'STR%d_K' % (k + 1))
    link(rs.pin(2), jp.pin(1), 'STR%d_R' % (k + 1))
    conn(jp.pin(2), 'SW', 5.08)

# ------------------------------------------------------------------ D: switch and gate driver
ox, oy = X2, Y2
title('D. Strobe switch', ox, oy, W2, H, 'Q1 switches all enabled strings. R23 reads total current: 10 mV per amp at TP4.')
C('C20', '1uF 50V', ox + 7.62, oy + 38.1, 'DRV_VDD', 'GND', FP['c0805'])
C('C21', '100nF 50V', ox + 25.4, oy + 38.1, 'DRV_VDD', 'GND')
u1 = s.place('Driver_FET:UCC27511ADBV', 'U1', 'UCC27511A', ox + 63.5, oy + 40.64, footprint=FP['sot236'], fields={'MPN': 'UCC27511ADBVR'})
conn(u1.pin(1), 'DRV_VDD'); conn(u1.pin(4), 'GND'); conn(u1.pin(6), 'GATE_DRV'); conn(u1.pin(5), 'GND', 7.62)
r20 = s.place('Device:R', 'R20', '4.7R', ox + 83.82, oy + 38.1, rot=90, footprint=FP['r0603'], ref_at=(-1.5, -5.4), val_at=(-1.5, -2.9))
r21 = s.place('Device:R', 'R21', '2.2R', ox + 83.82, oy + 43.18, rot=90, footprint=FP['r0603'], ref_at=(-1.5, 3.4), val_at=(-1.5, 5.9))
link(u1.pin(2), r20.pin(1), 'GATE_ON', lab=False); link(u1.pin(3), r21.pin(1), 'GATE_OFF', lab=False)
conn(r20.pin(2), 'GATE_Q', 5.08); conn(r21.pin(2), 'GATE_Q', 5.08)
q1 = s.place('Device:Q_NMOS_GDS', 'Q1', 'AOD4184A', ox + 124.46, oy + 40.64, footprint=FP['dpak'], fields={'MPN': 'AOD4184A'})
conn(q1.pin(1), 'GATE_Q'); conn(q1.pin(2), 'SW'); conn(q1.pin(3), 'ISENSE')
d4 = s.place('Diode:SS34', 'D4', 'SS34', ox + 142.24, oy + 20.32, rot=180, footprint=FP['sma'], fields={'MPN': 'SS34'})
conn(d4.pin(2), 'SW'); conn(d4.pin(1), 'VBANK')
R('R22', '10k', ox + 99.06, oy + 73.66, 'GATE_Q', 'GND')
R('R23', '10mR 1%', ox + 116.84, oy + 73.66, 'ISENSE', 'GND', FP['r2512'], fields={'Notes': 'Current sense, low inductance'})
vchain(ox + 142.24, oy + 60.96, [('R', 'R24', '10R', FP['r0805'], dict(dnp=True)), ('C', 'C22', '1nF 50V', FP['c0603'], dict(dnp=True))],
       ['SW', 'SNUB', 'GND'])
for i, (ref, net) in enumerate((('TP2', 'GATE_Q'), ('TP3', 'SW'), ('TP4', 'ISENSE'), ('TP5', 'GND'), ('TP6', 'GND'))):
    TP(ref, net, ox + 10.16, oy + 63.5 + i * 7.62)
s.text('R24 and C22 are an optional snubber, not fitted. Fit them only if the SW node rings on the scope.', ox, oy + 101.6, 1.27)

# ------------------------------------------------------------------ E: hardware flash limiter
ox, oy = X3, Y1
title('E. Flash limiter (hardware, independent of firmware)', ox, oy, W3, H,
      'U2 caps every flash near 47 us. U5 blocks the next flash for about 300 us. ARM low clears U2 and forces the gate off.')
R('R30', '100R', ox + 5.08, oy + 27.94, 'FLASH_MCU', 'FLASH_CMD')
R('R31', '10k', ox + 17.78, oy + 27.94, 'FLASH_CMD', 'GND')
R('R32', '10k', ox + 30.48, oy + 27.94, 'ARM', 'GND')
vchain(ox + 45.72, oy + 22.86, [('R', 'R33', '4.7k', FP['r0603'], {}), ('C', 'C30', '10nF C0G', FP['c0603'], {})], ['+3V3', 'RC1', 'GND'])
u2 = s.place('74xGxx:74LVC1G123', 'U2', '74LVC1G123', ox + 93.98, oy + 30.48, unit=1, footprint=FP['vssop8'], fields={'MPN': 'SN74LVC1G123DCUR'})
conn(u2.pin(1), 'GND', 7.62); conn(u2.pin(2), 'FLASH_CMD'); conn(u2.pin(3), 'ARM'); conn(u2.pin(6), 'GND', 7.62)
conn(u2.pin(7), 'RC1'); conn(u2.pin(5), 'OS1_Q')
u3 = s.place('74xGxx:74LVC1G10', 'U3', '74LVC1G10', ox + 149.86, oy + 30.48, footprint=FP['sot236'], fields={'MPN': 'SN74LVC1G10DBVR'})
conn(u3.pin(6), 'FLASH_CMD'); conn(u3.pin(1), 'OS1_Q'); conn(u3.pin(3), 'ARM'); conn(u3.pin(4), 'NX')
conn(u3.pin(5), '+3V3'); conn(u3.pin(2), 'GND')
u4 = s.place('74xGxx:74LVC1G02', 'U4', '74LVC1G02', ox + 195.58, oy + 30.48, footprint=FP['sot235'], fields={'MPN': 'SN74LVC1G02DBVR'})
conn(u4.pin(1), 'NX'); conn(u4.pin(2), 'HOLD'); conn(u4.pin(4), 'GATE_LOGIC'); conn(u4.pin(5), '+3V3'); conn(u4.pin(3), 'GND')
C('C31', '100nF', ox + 5.08, oy + 78.74, '+3V3', 'GND')
u2p = s.place('74xGxx:74LVC1G123', 'U2', '74LVC1G123', ox + 22.86, oy + 78.74, unit=2, footprint=FP['vssop8'], fields={'MPN': 'SN74LVC1G123DCUR'})
conn(u2p.pin(8), '+3V3'); conn(u2p.pin(4), 'GND')
vchain(ox + 45.72, oy + 68.58, [('R', 'R35', '30k', FP['r0603'], {}), ('C', 'C34', '10nF C0G', FP['c0603'], {})], ['+3V3', 'RC2', 'GND'])
u5 = s.place('74xGxx:74LVC1G123', 'U5', '74LVC1G123', ox + 93.98, oy + 76.2, unit=1, footprint=FP['vssop8'], fields={'MPN': 'SN74LVC1G123DCUR'})
conn(u5.pin(1), 'GATE_LOGIC'); conn(u5.pin(2), '+3V3', 7.62); conn(u5.pin(3), '+3V3'); conn(u5.pin(6), 'GND', 7.62)
conn(u5.pin(7), 'RC2'); conn(u5.pin(5), 'HOLD')
C('C35', '100nF', ox + 124.46, oy + 78.74, '+3V3', 'GND')
u5p = s.place('74xGxx:74LVC1G123', 'U5', '74LVC1G123', ox + 142.24, oy + 78.74, unit=2, footprint=FP['vssop8'], fields={'MPN': 'SN74LVC1G123DCUR'})
conn(u5p.pin(8), '+3V3'); conn(u5p.pin(4), 'GND')
C('C32', '100nF', ox + 160.02, oy + 78.74, '+3V3', 'GND')
C('C33', '100nF', ox + 175.26, oy + 78.74, '+3V3', 'GND')
r36 = part2('R', 'R36', '1k', ox + 190.5, oy + 68.58, FP['r0603'])
conn(r36.pin(1), 'ARM')
d5 = s.place('Device:LED', 'D5', 'Red', ox + 190.5, oy + 83.82, rot=90, footprint=FP['led0603'], **VTXT)
link(r36.pin(2), d5.pin(2), 'ARM_LED'); conn(d5.pin(1), 'GND')
R('R34', '10k', ox + 218.44, oy + 88.9, 'GATE_DRV', 'GND')
for i, (ref, net) in enumerate((('TP7', 'FLASH_CMD'), ('TP8', 'OS1_Q'), ('TP9', 'HOLD'), ('TP10', 'GATE_LOGIC'), ('TP11', 'ARM'))):
    TP(ref, net, ox + 215.9, oy + 43.18 + i * 6.35)
s.text('GATE_LOGIC = FLASH_CMD and OS1_Q and ARM and not HOLD. C31, C35, C32 and C33 decouple U2, U5, U3 and U4.', ox, oy + 106.68, 1.27)

# ------------------------------------------------------------------ F: controller
ox, oy = X1, Y3
title('F. Controller: ESP32-S3 board on two 1x22 sockets', ox, oy, W1, H,
      'DevKitC-1 pin order, WROOM-1 N16R8 module, rows 25.4 mm apart. Pin 1 of each socket is at the antenna end.')
s.text('J2 is the row that faces into the board. J3 is the row at the top edge; none of its GPIO is used.', ox, oy + 16.51, 1.27)
# rev K: every signal is on the inner row. Not used: the boot pins (GPIO0, 3, 45, 46), the USB pins (GPIO19, 20),
# the PSRAM pins (GPIO35 to 37), the LED pins (GPIO38, 48) and the UART0 pins (TX, RX).
# FLASH, ARM and the camera trigger are on pins that can only glitch low at power-up; GPIO18, which can glitch high, is an input.
# The pin order follows the board: each signal leaves the socket beside the block that uses it.
J2_PINS = (('3V3', '+3V3'), ('3V3', '+3V3'), ('RST', None), ('GPIO4  I2S data in', 'I2S_DIN'), ('GPIO5  I2S bit clock', 'I2S_BCLK'),
           ('GPIO6  I2S word clock', 'I2S_WS'), ('GPIO7  converter clock', 'MCLK_MCU'), ('GPIO15 camera A strobe', 'STB_A'),
           ('GPIO16 camera B strobe', 'STB_B'), ('GPIO17 camera trigger', 'FSIN_CMD'), ('GPIO18 microphone trigger', 'MIC_TRIG_N'),
           ('GPIO8  flash', 'FLASH_MCU'), ('GPIO3  boot pin, unused', None), ('GPIO46 boot pin, unused', None), ('GPIO9  arm', 'ARM_MCU'),
           ('GPIO10 bank voltage (ADC1)', 'VBANK_SNS'), ('GPIO11 optical gate', 'GATE_IN'), ('GPIO12 debug', 'IO12'), ('GPIO13 debug', 'IO13'),
           ('GPIO14 debug', 'IO14'), ('5V', '+5V'), ('G', 'GND'))
J3_PINS = ('G', 'TX', 'RX', 'GPIO1', 'GPIO2', 'GPIO42', 'GPIO41', 'GPIO40', 'GPIO39', 'GPIO38 (LED on some boards)', 'GPIO37 (PSRAM)',
           'GPIO36 (PSRAM)', 'GPIO35 (PSRAM)', 'GPIO0 (boot)', 'GPIO45 (boot)', 'GPIO48 (LED on some boards)', 'GPIO47', 'GPIO21',
           'GPIO20 (USB)', 'GPIO19 (USB)', 'G', 'G')
j2 = s.place('Connector:Conn_01x22_Socket', 'J2', 'S3 board, inner row', ox + 40.64, oy + 50.8, footprint=FP['sock22'])
for i, (name, net) in enumerate(J2_PINS):
    conn(j2.pin(i + 1), net, {0: 5.08, 1: 12.7, 20: 5.08, 21: 12.7}.get(i, 2.54))
    s.text(name, ox + 44.45, oy + 25.9 + i * 2.54, 1.0)
j3 = s.place('Connector:Conn_01x22_Socket', 'J3', 'S3 board, outer row', ox + 104.14, oy + 50.8, footprint=FP['sock22'])
for i, name in enumerate(J3_PINS):
    conn(j3.pin(i + 1), 'GND' if name == 'G' else None, {0: 5.08, 20: 5.08, 21: 12.7}.get(i, 2.54))
    s.text(name, ox + 107.95, oy + 25.9 + i * 2.54, 1.0)
C('C40', '10uF 25V', ox + 12.7, oy + 96.52, '+3V3', 'GND', FP['c0805'])
C('C41', '100nF', ox + 33.02, oy + 96.52, '+3V3', 'GND')
C('C42', '10uF 25V', ox + 50.8, oy + 96.52, '+5V', 'GND', FP['c0805'])
s.text('Logic runs from the 3V3 pin of the S3 board.', ox + 60.96, oy + 93.98, 1.27)
s.text('5 V comes from its USB ports.', ox + 60.96, oy + 97.79, 1.27)

# ------------------------------------------------------------------ G: camera interface
ox, oy = X3, Y2
title('G. Camera trigger out and strobe in', ox, oy, W3, H,
      'FSIN is driven at 5 V (camera accepts 3.3 to 5 V). STROBE level is unknown, so it is squared up at a 0.9 V threshold.')
R('R50', '10k', ox + 5.08, oy + 30.48, 'FSIN_CMD', 'GND')
C('C50', '100nF', ox + 5.08, oy + 76.2, '+5V', 'GND')
C('C51', '100nF', ox + 20.32, oy + 55.88, '+5V', 'GND')
for k, (uref, rref, jref, name, y) in enumerate((('U6', 'R51', 'J4', 'A', oy + 33.02), ('U7', 'R52', 'J5', 'B', oy + 81.28))):
    u = s.place('74xGxx:74AHCT1G125', uref, '74AHCT1G125', ox + 48.26, y, footprint=FP['sot235'], fields={'MPN': 'SN74AHCT1G125DBVR'},
                ref_at=(3.81, -6.35), val_at=(3.81, 7.62))
    conn(u.pin(2), 'FSIN_CMD'); conn(u.pin(1), 'GND', 5.08); conn(u.pin(5), '+5V'); conn(u.pin(3), 'GND')
    r = s.place('Device:R', rref, '1k', ox + 71.12, y, rot=90, footprint=FP['r0603'], ref_at=(0, -3.0), val_at=(0, 3.6))
    link(u.pin(4), r.pin(1), 'FSIN_%s_DRV' % name, lab=False)
    conn(r.pin(2), 'FSIN_%s' % name, 5.08)
    j = s.place('Connector:Conn_01x04_Pin', jref, 'Camera %s' % name, ox + 99.06, y, footprint=FP['ph4'], fields={'MPN': 'S4B-PH-SM4-TB(LF)(SN)'})
    conn(j.pin(1), 'FSIN_%s' % name); conn(j.pin(2), 'GND', 15.24); conn(j.pin(3), 'STROBE_%s' % name); conn(j.pin(4), 'GND', 15.24)
    R('R%d' % (53 + 2 * k), '100k', ox + 134.62, y, 'STROBE_%s' % name, 'GND')
    R('R%d' % (54 + 2 * k), '10k', ox + 147.32, y, 'STROBE_%s' % name, 'STB_%s_IN' % name)
    cu = s.place('Comparator:LM393', 'U8', 'LM393', ox + 177.8, y, unit=k + 1, footprint=FP['soic8'], fields={'MPN': 'LM393DR2G'})
    plus, minus, out = (3, 2, 1) if k == 0 else (5, 6, 7)
    conn(cu.pin(plus), 'STB_%s_IN' % name); conn(cu.pin(minus), 'STB_REF'); conn(cu.pin(out), 'STB_%s' % name)
    R('R%d' % (59 + k), '4.7k', ox + 200.66, y - 2.54, '+3V3', 'STB_%s' % name)
vchain(ox + 218.44, oy + 22.86, [('R', 'R57', '27k', FP['r0603'], {}), ('R', 'R58', '10k', FP['r0603'], {})], ['+3V3', 'STB_REF', 'GND'])
C('C52', '100nF', ox + 218.44, oy + 71.12, 'STB_REF', 'GND')
C('C53', '100nF', ox + 127.0, oy + 58.42, '+5V', 'GND')
u8p = s.place('Comparator:LM393', 'U8', 'LM393', ox + 111.76, oy + 58.42, unit=3, footprint=FP['soic8'], fields={'MPN': 'LM393DR2G'})
conn(u8p.pin(8), '+5V'); conn(u8p.pin(4), 'GND')
for i, (ref, net) in enumerate((('TP12', 'FSIN_A'), ('TP13', 'STB_A'), ('TP14', 'STB_B'))):
    TP(ref, net, ox + 162.56, oy + 50.8 + i * 7.62)
s.text('J4, J5: 1 = FSIN+, 2 = FSIN- (GND), 3 = STROBE+, 4 = STROBE- (GND). STB_x is high while that camera shutter is open.', ox, oy + 106.68, 1.27)

# ------------------------------------------------------------------ H: microphone trigger
ox, oy = X2, Y3
title('H. Microphone impact trigger', ox, oy, W2, H,
      'Window comparator: MIC_TRIG_N goes low when the signal leaves the band around mid-rail. RV1 sets the band.')
j6 = s.place('Connector:Conn_01x03_Pin', 'J6', 'Mic module', ox + 5.08, oy + 30.48, footprint=FP['h3'])
conn(j6.pin(1), '+3V3', 5.08); conn(j6.pin(2), 'GND', 15.24); conn(j6.pin(3), 'MIC_SIG')
R('R70', '10k', ox + 40.64, oy + 43.18, 'MIC_SIG', 'MIC_IN')
vchain(ox + 55.88, oy + 25.4, [('R', 'R71', '100k', FP['r0603'], {}), ('R', 'R72', '100k', FP['r0603'], {})], ['+3V3', 'MIC_IN', 'GND'])
C('C70', '100pF', ox + 55.88, oy + 68.58, 'MIC_IN', 'GND')
r73 = part2('R', 'R73', '10k', ox + 78.74, oy + 22.86, FP['r0603'])
r75 = part2('R', 'R75', '1k', ox + 78.74, oy + 38.1, FP['r0603'])
rv = s.place('Device:R_Potentiometer_Trim', 'RV1', '20k', ox + 78.74, oy + 53.34, footprint=FP['trim'], fields={'MPN': 'TC33X-2-203E'},
             ref_at=(-8.9, -1.27), val_at=(-8.9, 1.27))
r74 = part2('R', 'R74', '10k', ox + 78.74, oy + 68.58, FP['r0603'])
conn(r73.pin(1), '+3V3'); link(r73.pin(2), r75.pin(1), 'MIC_VH'); link(r75.pin(2), rv.pin(1), 'MIC_VT')
link(rv.pin(3), r74.pin(1), 'MIC_VL'); conn(rv.pin(2), 'MIC_VL'); conn(r74.pin(2), 'GND')
C('C71', '100nF', ox + 99.06, oy + 27.94, 'MIC_VH', 'GND')
C('C72', '100nF', ox + 99.06, oy + 68.58, 'MIC_VL', 'GND')
ua = s.place('Comparator:LM393', 'U9', 'LM393', ox + 127.0, oy + 30.48, unit=1, footprint=FP['soic8'], fields={'MPN': 'LM393DR2G'})
conn(ua.pin(3), 'MIC_VH'); conn(ua.pin(2), 'MIC_IN'); conn(ua.pin(1), 'MIC_TRIG_N')
ub = s.place('Comparator:LM393', 'U9', 'LM393', ox + 127.0, oy + 53.34, unit=2, footprint=FP['soic8'], fields={'MPN': 'LM393DR2G'})
conn(ub.pin(5), 'MIC_IN'); conn(ub.pin(6), 'MIC_VL'); conn(ub.pin(7), 'MIC_TRIG_N')
R('R76', '4.7k', ox + 152.4, oy + 22.86, '+3V3', 'MIC_TRIG_N')
TP('TP15', 'MIC_IN', ox + 111.76, oy + 78.74)
TP('TP16', 'MIC_TRIG_N', ox + 111.76, oy + 86.36)
C('C73', '100nF', ox + 134.62, oy + 83.82, '+5V', 'GND')
u9p = s.place('Comparator:LM393', 'U9', 'LM393', ox + 147.32, oy + 83.82, unit=3, footprint=FP['soic8'], fields={'MPN': 'LM393DR2G'})
conn(u9p.pin(8), '+5V'); conn(u9p.pin(4), 'GND')
s.text('J6: 1 = 3V3, 2 = GND, 3 = audio out of a MAX4466-type module powered from 3V3. Remove JP5 (block J) before using J6.', ox, oy + 106.68, 1.27)

# ------------------------------------------------------------------ I: expansion and mechanical
ox, oy = X3, Y3
title('I. Expansion and mounting', ox, oy, 106.68, 86.36, 'Optical gate input, radar ADC port (I2S), mounting holes.')
j7 = s.place('Connector:Conn_01x03_Pin', 'J7', 'Optical gate', ox + 5.08, oy + 30.48, footprint=FP['h3'])
conn(j7.pin(1), '+3V3', 5.08); conn(j7.pin(2), 'GND', 15.24); conn(j7.pin(3), 'GATE_RAW')
R('R80', '1k', ox + 43.18, oy + 43.18, 'GATE_RAW', 'GATE_IN')
R('R81', '10k', ox + 58.42, oy + 43.18, '+3V3', 'GATE_IN')
j8 = s.place('Connector:Conn_01x06_Pin', 'J8', 'Radar ADC', ox + 71.12, oy + 33.02, footprint=FP['h6'])
for i, net in enumerate(('+5V', '+3V3', 'GND', 'I2S_DIN', 'I2S_BCLK', 'I2S_WS')):
    conn(j8.pin(i + 1), net, {0: 5.08, 1: 12.7, 2: 20.32}.get(i, 2.54))
for i in range(4):
    s.place('Mechanical:MountingHole', 'H%d' % (i + 1), 'M3', ox + 10.16 + i * 15.24, oy + 62.23, footprint=FP['hole'], in_bom=False)
s.text('J8: 1 = 5V, 2 = 3V3, 3 = GND, 4 = DIN (GPIO4), 5 = BCLK (GPIO5), 6 = WS (GPIO6). Each pin is under its controller pin.', ox, oy + 71.12, 1.27)
s.text('J7: 1 = 3V3, 2 = GND, 3 = gate signal, pulled up to 3V3 (GPIO11).', ox, oy + 76.2, 1.27)

# ------------------------------------------------------------------ J: onboard microphone
ox, oy = X3 + 116.84, Y3
title('J. Onboard microphone', ox, oy, 124.46, 86.36, 'Top-port MEMS microphone and amplifier for the impact trigger.')
s.text('MK1 hears from the front of the board. U11: high-pass about 340 Hz, low-pass about 16 kHz.', ox, oy + 8.89, 1.27)
s.text('J9 gain shunt: none = about 5, pins 1-2 = about 23, pins 2-3 = about 105.', ox, oy + 11.43, 1.27)
mk = s.place('GolfSim:ZTS6117', 'MK1', 'ZTS6117', ox + 12.7, oy + 35.56, footprint=FP['mic'],
             fields={'MPN': 'ZTS6117',
                     'Notes': 'ZillTek analog MEMS microphone, top port, -42 dBV/Pa, overload point 130 dB SPL. Supply 1.5 to 3.6 V. JLCPCB C481300.'})
conn(mk.pin(4), 'MIC_VDD'); conn(mk.pin(2), 'GND'); conn(mk.pin(3), 'GND')
conn(mk.pin(1), 'MIC_OUT')
C('C76', '10nF C0G', ox + 35.56, oy + 35.56, 'MIC_OUT', 'MIC_AP',
  fields={'Notes': 'C0G/NP0 only: the microphone maker asks for no class 2 ceramic in the signal path.'})
vchain(ox + 48.26, oy + 25.4, [('R', 'R79', '100k', FP['r0603'], {}), ('R', 'R82', '100k', FP['r0603'], {})], ['+3V3', 'MIC_VB', 'GND'])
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
jp5 = s.place('Jumper:Jumper_2_Bridged', 'JP5', '0R', ox + 27.94, oy + 55.88, footprint=FP['r0603'],
              fields={'Notes': 'Onboard microphone link: 0 ohm 0603. Remove to use a microphone module on J6.'})
conn(jp5.pin(1), 'MIC_AMP'); conn(jp5.pin(2), 'MIC_SIG')
r77 = R('R77', '1k', ox + 10.16, oy + 71.12, '+3V3', 'MIC_VDD')
p = r77.pin(2)
s.power_symbol('PWR_FLAG', p.x - 5.08, p.y + 2.54)
s.wire((p.x, p.y + 2.54), (p.x - 5.08, p.y + 2.54))
C('C74', '1uF 50V', ox + 22.86, oy + 71.12, 'MIC_VDD', 'GND')
C('C75', '100nF', ox + 35.56, oy + 71.12, 'MIC_VDD', 'GND')
C('C78', '100nF', ox + 48.26, oy + 71.12, '+3V3', 'GND')
C('C79', '1uF 50V', ox + 60.96, oy + 71.12, 'MIC_VB', 'GND')
C('C77', '1uF 50V', ox + 73.66, oy + 71.12, 'MIC_AN', 'MIC_AG')
R('R84', '24k', ox + 86.36, oy + 71.12, 'MIC_AG', 'GND')
R('R85', '5.6k', ox + 99.06, oy + 71.12, 'MIC_AG', 'MIC_GM')
R('R86', '1k', ox + 111.76, oy + 71.12, 'MIC_AG', 'MIC_GH')

# ------------------------------------------------------------------ K: side radar, module and amplifiers
X4 = X3 + W3 + 12.7
ox, oy = X4, Y1
title('K. Side radar: module and amplifiers', ox, oy, W3, H,
      'K-LC2 24 GHz Doppler module looking across the ball. Sees the swing coming, and motion towards or away from the board.')
s.text('A1 is soldered in by hand, antenna facing out, pin row at the top. It is static sensitive (250 V). VCO pin stays open.', ox, oy + 8.89, 1.27)
s.text('U12: gain 101 per channel, about 16 Hz to 16 kHz, outputs centred on RAD_VB (2.5 V).', ox, oy + 11.43, 1.27)
a1 = s.place('GolfSim:K-LC2', 'A1', 'K-LC2', ox + 20.32, oy + 55.88, footprint=FP['klc2'], dnp=True,
             fields={'MPN': 'K-LC2-RFB-00D', 'Notes': 'RFbeam 24 GHz radar module. Not fitted by the assembler: solder by hand, cover against the board. Mouser 62-K-LC2.'})
conn(a1.pin(2), 'RAD_5V'); conn(a1.pin(4), 'GND'); conn(a1.pin(3), 'RAD_I'); conn(a1.pin(1), 'RAD_Q'); s.nc(a1.pin(5))
vchain(ox + 45.72, oy + 25.4, [('R', 'R96', '100k', FP['r0603'], {}), ('R', 'R97', '100k', FP['r0603'], {})], ['RAD_5V', 'RAD_VB', 'GND'])
C('C89', '1uF 50V', ox + 45.72, oy + 83.82, 'RAD_VB', 'GND')
C('C91', '10uF 25V', ox + 12.7, oy + 91.44, 'RAD_5V', 'GND', FP['c0805'])
C('C92', '100nF', ox + 27.94, oy + 91.44, 'RAD_5V', 'GND')
# rev J: channel Q uses the first amplifier and the converter's left input, channel I the second and the right input.
# The module's Q pin is the left one and I the right one, so the two input tracks reach the amplifier without crossing.
for k, (ch, y, c0, r0) in enumerate((('Q', 35.56, 81, 88), ('I', 81.28, 85, 92))):
    n = 'RAD_' + ch
    C('C%d' % c0, '1uF 50V', ox + 66.04, oy + y, n, n + 'P')
    R('R%d' % r0, '10k', ox + 78.74, oy + y, 'RAD_VB', n + 'P')
    u = s.place('Amplifier_Operational:MCP6022', 'U12', 'MCP6022', ox + 104.14, oy + y, unit=k + 1, footprint=FP['soic8'],
                fields={'MPN': 'MCP6022T-I/SN'})
    conn(u.pin(3 if k == 0 else 5), n + 'P'); conn(u.pin(2 if k == 0 else 6), n + 'N'); conn(u.pin(1 if k == 0 else 7), n + 'A')
    R('R%d' % (r0 + 1), '100k', ox + 127.0, oy + y, n + 'A', n + 'N')
    C('C%d' % (c0 + 1), '100pF', ox + 139.7, oy + y, n + 'A', n + 'N')
    R('R%d' % (r0 + 2), '1k', ox + 152.4, oy + y, n + 'N', n + 'G')
    C('C%d' % (c0 + 2), '10uF 25V', ox + 165.1, oy + y, n + 'G', 'GND', FP['c0805'])
    R('R%d' % (r0 + 3), '100R', ox + 182.88, oy + y, n + 'A', n + 'S')
    C('C%d' % (c0 + 3), '1uF 50V', ox + 195.58, oy + y, n + 'S', 'ADC_L' if k == 0 else 'ADC_R')
u12p = s.place('Amplifier_Operational:MCP6022', 'U12', 'MCP6022', ox + 215.9, oy + 58.42, unit=3, footprint=FP['soic8'],
               fields={'MPN': 'MCP6022T-I/SN'})
conn(u12p.pin(8), 'RAD_5V'); conn(u12p.pin(4), 'GND')
C('C90', '100nF', ox + 203.2, oy + 58.42, 'RAD_5V', 'GND')

# ------------------------------------------------------------------ L: side radar, converter and supply
ox, oy = X4, Y2
title('L. Side radar: converter and supply', ox, oy, W3, H,
      'Stereo ADC on the I2S pins, and a 5 V supply for the radar taken from the 15 V rail.')
s.text('R98 takes about 4 V and its heat off the regulator. Remove R98 to switch the whole radar section off.', ox, oy + 8.89, 1.27)
s.text('U13 is an I2S slave: clock 256 x sample rate from GPIO7 (12.288 MHz at 48 kHz). Remove JP6 to free the DIN pin for J8.', ox, oy + 11.43, 1.27)
r98 = R('R98', '68R 2W', ox + 12.7, oy + 35.56, '+15V', 'RAD_VIN', FP['r2512'])
p = r98.pin(2)
s.power_symbol('PWR_FLAG', p.x - 5.08, p.y + 2.54)
s.wire((p.x, p.y + 2.54), (p.x - 5.08, p.y + 2.54))
u14 = s.place('Regulator_Linear:MC78M05_TO252', 'U14', '78M05', ox + 40.64, oy + 35.56, footprint=FP['dpak'],
              fields={'MPN': 'L78M05ABDT-TR'})
conn(u14.pin(1), 'RAD_VIN'); conn(u14.pin(3), 'RAD_5V'); conn(u14.pin(2), 'GND')
C('C99', '10uF 50V', ox + 12.7, oy + 83.82, 'RAD_VIN', 'GND', FP['c1206'])
C('C100', '100nF 50V', ox + 27.94, oy + 83.82, 'RAD_VIN', 'GND')
C('C101', '10uF 25V', ox + 43.18, oy + 83.82, 'RAD_5V', 'GND', FP['c0805'])
C('C102', '100nF', ox + 58.42, oy + 83.82, 'RAD_5V', 'GND')
u13 = s.place('GolfSim:PCM1808', 'U13', 'PCM1808', ox + 127.0, oy + 45.72, footprint=FP['tssop14'],
              fields={'MPN': 'PCM1808PWR'})
conn(u13.pin(13), 'ADC_L'); conn(u13.pin(14), 'ADC_R')
conn(u13.pin(6), 'I2S_MCLK'); conn(u13.pin(8), 'I2S_BCLK'); conn(u13.pin(7), 'I2S_WS')
conn(u13.pin(10), 'GND', 12.7); conn(u13.pin(11), 'GND', 20.32); conn(u13.pin(12), 'GND', 27.94)
conn(u13.pin(9), 'ADC_DOUT'); conn(u13.pin(1), 'ADC_VREF')
conn(u13.pin(3), 'RAD_5V'); conn(u13.pin(4), '+3V3', 7.62); conn(u13.pin(2), 'GND'); conn(u13.pin(5), 'GND', 7.62)
for i, (ref, val, net, fp) in enumerate((('C93', '100nF', 'ADC_VREF', FP['c0603']), ('C94', '10uF 25V', 'ADC_VREF', FP['c0805']),
                                         ('C95', '100nF', 'RAD_5V', FP['c0603']), ('C96', '10uF 25V', 'RAD_5V', FP['c0805']),
                                         ('C97', '100nF', '+3V3', FP['c0603']), ('C98', '10uF 25V', '+3V3', FP['c0805']))):
    C(ref, val, ox + 78.74 + i * 15.24, oy + 91.44, net, 'GND', fp)
jp6 = s.place('Jumper:Jumper_2_Bridged', 'JP6', '0R', ox + 177.8, oy + 45.72, footprint=FP['r0603'],
              fields={'Notes': 'Radar ADC data link: 0 ohm 0603. Remove to use the DIN pin of J8 for an external converter.'})
conn(jp6.pin(1), 'ADC_DOUT'); conn(jp6.pin(2), 'I2S_DIN')
R('R100', '100R', ox + 190.5, oy + 78.74, 'MCLK_MCU', 'I2S_MCLK')

# ------------------------------------------------------------------ M: safety, development and sync (rev G)
ox, oy = X4, Y3
title('M. Safety, development access and sync (new in rev G)', ox, oy, W3, H,
      'Parts added after the rev F design review. Each joins the rest of the sheet by net name.')
s.text('C103 AC-couples the gate driver input: a stuck logic level turns the gate off after about 0.25 ms. A 0 ohm link in its place restores DC drive.', ox, oy + 8.89, 1.27)
s.text('R101 and D7 hold the gate driver supply at 12 V even if the charger delivers 20 V.   J10: shunt on 1-2 = SAFE (strobe disarmed), park it on 2-3 to run.', ox, oy + 11.43, 1.27)
s.text('GPIO10 reads the bank voltage (x 0.130).   J12: 1 = 3V3, 2 = GPIO12, 3 = GPIO13, 4 = GPIO14, 5 = GND, 6 = GND.  HOLD is on TP9; NX is probed at U3 pin 4.', ox, oy + 13.97, 1.27)
s.text('J13: 1 = SYNC_OUT (the real flash, 5 V through 470R), 2 = GND, 3 = trigger in (to GPIO11 through R80), 4 = 5 V if JP8 is fitted.', ox, oy + 16.51, 1.27)
NF = 'Not fitted. '
y1 = oy + 33.02
C('C103', '22nF', ox + 7.62, y1, 'GATE_LOGIC', 'GATE_DRV', fields={'Notes': 'X7R 50 V. AC coupling into the gate driver; with R34 (10k) the time constant is 220 us.'})
R('R101', '1k', ox + 25.4, y1, '+15V', 'DRV_VDD', FP['r1206'], fields={'Notes': 'Drops the rail to the 12 V clamp D7. 1206 for the 20 V fault case.'})
d7 = s.place('Diode:BZT52Bxx', 'D7', 'BZT52C12', ox + 43.18, y1, rot=270, footprint=FP['sod123'], fields={'MPN': 'BZT52C12', 'Notes': '12 V clamp on the gate driver supply.'})
conn(d7.pin(1), 'DRV_VDD'); conn(d7.pin(2), 'GND')
R('R102', '1k', ox + 60.96, y1, 'ARM_MCU', 'ARM', fields={'Notes': 'Lets the SAFE shunt hold ARM low against the controller pin.'})
jp7 = s.place('Jumper:Jumper_2_Bridged', 'JP7', '0R', ox + 86.36, y1, footprint=FP['r0603'], dnp=True,
              fields={'Notes': NF + 'Joins DP to DM at U10. Fit only if U10 is a CH224K (WCH datasheet 5.5).'})
conn(jp7.pin(1), 'PD_DP'); conn(jp7.pin(2), 'PD_DM')
R('R103', '100k', ox + 106.68, y1, 'VBANK', 'VBANK_SNS')
R('R104', '15k', ox + 124.46, y1, 'VBANK_SNS', 'GND')
C('C104', '100nF', ox + 142.24, y1, 'VBANK_SNS', 'GND')
R('R107', '470R', ox + 190.5, y1, 'SYNC_DRV', 'SYNC_OUT')
R('R108', '1k', ox + 208.28, y1, 'SYNC_OUT', 'GND', dnp=True, fields={'Notes': NF + 'Fit to divide SYNC_OUT down: 1k gives 3.4 V.'})
y2 = oy + 71.12
R('R109', '2k', ox + 7.62, y2, 'FSIN_A', 'GND', dnp=True, fields={'Notes': NF + 'With R51 (1k) sets the camera A trigger level: 2k gives 3.3 V, 560R gives 1.8 V.'})
R('R110', '2k', ox + 25.4, y2, 'FSIN_B', 'GND', dnp=True, fields={'Notes': NF + 'With R52 (1k) sets the camera B trigger level: 2k gives 3.3 V, 560R gives 1.8 V.'})
R('R111', '10k', ox + 43.18, y2, '+3V3', 'STROBE_A', dnp=True, fields={'Notes': NF + 'Pull-up for an open-drain camera STROBE output.'})
R('R112', '10k', ox + 60.96, y2, '+3V3', 'STROBE_B', dnp=True, fields={'Notes': NF + 'Pull-up for an open-drain camera STROBE output.'})
jp8 = s.place('Jumper:Jumper_2_Bridged', 'JP8', '0R', ox + 86.36, y2, footprint=FP['r0603'], dnp=True,
              fields={'Notes': NF + 'Puts 5 V on pin 4 of the sync connector.'})
conn(jp8.pin(1), '+5V'); conn(jp8.pin(2), 'SYNC_5V')
C('C105', '100nF', ox + 109.22, y2, '+5V', 'GND')
u15 = s.place('74xGxx:74AHCT1G125', 'U15', '74AHCT1G125', ox + 147.32, y2, footprint=FP['sot235'], fields={'MPN': 'SN74AHCT1G125DBVR'},
              ref_at=(3.81, -6.35), val_at=(3.81, 7.62))
conn(u15.pin(2), 'GATE_LOGIC'); conn(u15.pin(1), 'GND', 5.08); conn(u15.pin(5), '+5V'); conn(u15.pin(3), 'GND'); conn(u15.pin(4), 'SYNC_DRV')
j10 = s.place('Connector:Conn_01x03_Pin', 'J10', 'SAFE', ox + 172.72, y2 - 2.54, footprint=FP['h3'])
conn(j10.pin(1), 'ARM'); conn(j10.pin(2), 'GND', 10.16); s.nc(j10.pin(3))
j12 = s.place('Connector:Conn_01x06_Pin', 'J12', 'Debug', ox + 208.28, y2 - 7.62, footprint=FP['h6'])
for i, net in enumerate(('+3V3', 'IO12', 'IO13', 'IO14', 'GND', 'GND')):
    conn(j12.pin(i + 1), net, {0: 5.08, 4: 5.08, 5: 12.7}.get(i, 2.54))
j13 = s.place('Connector:Conn_01x04_Pin', 'J13', 'Sync', ox + 7.62, oy + 99.06, footprint=FP['ph4v'], fields={'MPN': 'B4B-PH-K-S(LF)(SN)', 'Notes': 'JST PH, top entry, through-hole. Same cable family as the camera connectors.'})
conn(j13.pin(1), 'SYNC_OUT'); conn(j13.pin(2), 'GND', 15.24); conn(j13.pin(3), 'GATE_RAW'); conn(j13.pin(4), 'SYNC_5V', 10.16)
for i, (ref, net) in enumerate((('TP17', '+15V'), ('TP18', 'RAD_5V'), ('TP19', 'RAD_IA'), ('TP20', 'RAD_QA'), ('TP22', 'FSIN_B'))):
    TP(ref, net, ox + 53.34 + (i % 3) * 27.94, oy + 96.52 + (i // 3) * 7.62)
for i in range(4):
    g = s.place('Connector:TestPoint', 'TP%d' % (23 + i), 'GND', ox + 127.0 + i * 22.86, oy + 104.14, rot=90, footprint=FP['tpg'], in_bom=False,
                hide_value=True, ref_at=(-8.6, 0))
    conn(g.pin(1), 'GND')
for i in range(3):
    s.place('Mechanical:MountingHole', 'TH%d' % (i + 1), 'Tooling', ox + 213.36 + i * 6.35, oy + 101.6, footprint=FP['tool'], in_bom=False)

from sexp import Sym as S

# ---- JLCPCB part numbers.
# Every part below is on JLCPCB's "Basic & Promotional Extended" list (checked 4 Dec 2026), so it carries no
# feeder loading fee on Economic assembly. MK1, U10 and J1 are ordinary extended parts whose numbers are known.
JLC_BY_VALUE = {
    ('100nF', FP['c0603']): ('C14663', 'CC0603KRX7R9BB104'), ('100nF 50V', FP['c0603']): ('C14663', 'CC0603KRX7R9BB104'),
    ('10uF 50V', FP['c1206']): ('C13585', 'CL31A106KBHNNNE'), ('1uF 50V', FP['c0603']): ('C15849', 'CL10A105KB8NNNC'),
    ('1uF 50V', FP['c0805']): ('C28323', 'CL21B105KBFNNNE'), ('10uF 25V', FP['c0805']): ('C15850', 'CL21A106KAYNNNE'),
    ('100pF', FP['c0603']): ('C14858', 'CL10C101JB8NNNC'), ('22nF', FP['c0603']): ('C21122', 'CL10B223KB8NNNC'),
    ('15k', FP['r0603']): ('C22809', '0603WAF1502T5E'), ('470R', FP['r0603']): ('C23179', '0603WAF4700T5E'),
    ('0R', FP['r0603']): ('C21189', '0603WAF0000T5E'), ('1k', FP['r0603']): ('C21190', '0603WAF1001T5E'),
    ('4.7k', FP['r0603']): ('C23162', '0603WAF4701T5E'), ('10k', FP['r0603']): ('C25804', '0603WAF1002T5E'),
    ('56k 1%', FP['r0603']): ('C23206', '0603WAF5602T5E'), ('4.7R', FP['r0603']): ('C23164', '0603WAF470KT5E'),
    ('2.2R', FP['r0603']): ('C22939', '0603WAF220KT5E'), ('100R', FP['r0603']): ('C22775', '0603WAF1000T5E'),
    ('100k', FP['r0603']): ('C25803', '0603WAF1003T5E'), ('30k', FP['r0603']): ('C22984', '0603WAF3002T5E'),
    ('27k', FP['r0603']): ('C22967', '0603WAF2702T5E'), ('24k', FP['r0603']): ('C23352', '0603WAF2402T5E'),
    ('5.6k', FP['r0603']): ('C23189', '0603WAF5601T5E'), ('47k', FP['r0603']): ('C25819', '0603WAF4702T5E'),
    ('0R', FP['r1206']): ('C17888', '1206W4F0000T5E'), ('1k', FP['r1206']): ('C4410', '1206W4F1001T5E'),
}
JLC_BY_REF = {
    'D1': ('C8678', None), 'D4': ('C8678', None), 'D2': ('C41376405', None), 'D6': ('C19077409', None), 'D7': ('C19077410', None),
    'D3': ('C89811', None), 'D5': ('C2286', 'KT-0603R'), 'U8': ('C7955', None), 'U9': ('C7955', None),
    'U11': ('C7972', None), 'U14': ('C58069', None), 'MK1': ('C481300', None), 'U10': ('C42459160', None),
    'J1': ('C5143397', None),
    # ordinary extended parts, numbers proposed in the rev F design review
    'C3': ('C401766', 'EEEFT1E102UP'), 'C4': ('C401766', 'EEEFT1E102UP'),
    'C30': ('C2894187', '0603N103J500CT'), 'C34': ('C2894187', '0603N103J500CT'), 'C76': ('C2894187', '0603N103J500CT'),
    'R2': ('C7468384', 'FRP2512F68R0TS'), 'R3': ('C7468384', 'FRP2512F68R0TS'), 'R98': ('C7468384', 'FRP2512F68R0TS'),
    'R10': ('C42415570', 'MFCR2512F3R00Q9R'), 'R11': ('C42415570', 'MFCR2512F3R00Q9R'), 'R12': ('C42415570', 'MFCR2512F3R00Q9R'),
    'R13': ('C42415570', 'MFCR2512F3R00Q9R'), 'R14': ('C42415570', 'MFCR2512F3R00Q9R'), 'R15': ('C42415570', 'MFCR2512F3R00Q9R'), 'R23': ('C2903468', 'HoJLR2512-3W-10mR-1%'), 'F1': ('C883141', 'BSMD1812-050-30V'),
    'J6': ('C49257', None), 'J7': ('C49257', None), 'J9': ('C49257', None),
    'J10': ('C49257', None), 'J8': ('C492405', None), 'J12': ('C492405', None),
    'J4': ('C265102', None), 'J5': ('C265102', None), 'J13': ('C131334', None), 'Q1': ('C99124', None), 'RV1': ('C720648', None),
    'U1': ('C2676982', None), 'U2': ('C352969', None), 'U5': ('C352969', None), 'U3': ('C403721', None), 'U4': ('C16360', None),
    'U6': ('C7484', None), 'U7': ('C7484', None), 'U15': ('C7484', None), 'U12': ('C57639', None), 'U13': ('C55513', None),
}
for _k in range(10, 22):
    JLC_BY_REF['D%d' % _k] = ('C19185848', None)


def _jlc_pass():
    n = 0
    for sym in s.items:
        if not (isinstance(sym, list) and sym and str(sym[0]) == 'symbol'):
            continue
        props = {str(p[1]): p for p in sym if isinstance(p, list) and p and str(p[0]) == 'property'}
        if 'Reference' not in props or any(isinstance(d, list) and str(d[0]) == 'dnp' and str(d[1]) == 'yes' for d in sym):
            continue
        ref, val, fp = str(props['Reference'][2]), str(props['Value'][2]), str(props['Footprint'][2])
        pick = JLC_BY_REF.get(ref) or (JLC_BY_VALUE.get((val, fp)) if ref[0] in 'RC' or ref.startswith('JP') else None)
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


# Power flag for the gate driver supply. DRV_VDD is fed through R101 and clamped by D7, so no power output pin drives it and
# KiCad's Electrical Rules Checker reported U1 pin 1 as not driven (KiCad 10.0.8, 6 December 2026). The flag is placed last,
# so that no other item of the schematic gets a new identifier and the board stays in step with the schematic.
_p = d7.pin(1)
s.wire((_p.x, _p.y - 2.54), (_p.x - 5.08, _p.y - 2.54))
s.power_symbol('PWR_FLAG', _p.x - 5.08, _p.y - 2.54)

print('JLCPCB part numbers on', _jlc_pass(), 'symbols')

if __name__ == '__main__':
    out = sys.argv[1] if len(sys.argv) > 1 else 'out'
    os.makedirs(out, exist_ok=True)
    s.write(os.path.join(out, PROJECT + '.kicad_sch'))
    json.dump({'%s.%s' % k: v for k, v in s.expected.items()}, open(os.path.join(out, 'expected_nets.json'), 'w'), indent=1)
    print('symbols', sum(1 for it in s.items if str(it[0]) == 'symbol'), 'expected pins', len(s.expected))
