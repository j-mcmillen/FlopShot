"""FlopShot K-LC2 radar daughterboard for the timing and strobe board rev O (issue #314). Run: python design.py <outdir>

The circuit is the radar chain of rev N (archive/rev-N of the main board, blocks K and L), adapted to the radar expansion
port (hardware/docs/radar-expansion-header.md): K-LC2 module, MCP6022 amplifier (gain 101, about 16 Hz to 16 kHz), PCM1808
converter (I2S slave, Q = left, I = right), 5 V regulator from +15V_EXP. Beginner assembly: 0805 and larger, leaded ICs,
through-hole connector, all parts on the front."""
import sys, json, os
from schgen import Schematic
from sexp import Sym as S

PROJECT = 'radar-daughterboard-klc2'
s = Schematic(PROJECT, 'FlopShot radar daughterboard: K-LC2', 'A', 'A3')
s.date = '2026-12-18'
s.comment = 'For the radar ports of the timing and strobe board rev O. Not built, not measured. Reviewed once (18 Dec 2026).'
POWER = ('GND', '+3V3', '+5VA')

FP = dict(
    r0805='Resistor_SMD:R_0805_2012Metric_Pad1.20x1.40mm_HandSolder', r2512='Resistor_SMD:R_2512_6332Metric', c0805='Capacitor_SMD:C_0805_2012Metric_Pad1.18x1.45mm_HandSolder',
    c1206='Capacitor_SMD:C_1206_3216Metric_Pad1.33x1.80mm_HandSolder', soic8='Package_SO:SOIC-8_3.9x4.9mm_P1.27mm',
    tssop14='Package_SO:TSSOP-14_4.4x5mm_P0.65mm', dpak='Package_TO_SOT_SMD:TO-252-2', klc2='GolfSim:RFbeam_K-LC2_THT',
    idc14='Connector_IDC:IDC-Header_2x07_P2.54mm_Vertical', led0805='LED_SMD:LED_0805_2012Metric_Pad1.15x1.40mm_HandSolder',
    tp='TestPoint:TestPoint_Pad_D1.5mm', tpg='TestPoint:TestPoint_THTPad_D2.0mm_Drill1.0mm', hole='MountingHole:MountingHole_3.2mm_M3')
TXT = dict(ref_at=(2.54, -1.27), val_at=(2.54, 1.27))
VTXT = dict(ref_at=(5.08, -1.27), val_at=(6.35, 1.52))
OPT = 'Optional section (identification memory). '


def conn(pin, net, stub=2.54):
    if net is None:
        s.nc(pin)
    elif net in POWER:
        s.pwr(pin, net, stub)
    else:
        s.net(pin, net, stub)


def part2(kind, ref, val, x, y, fp, **kw):
    lib = {'R': 'Device:R', 'C': 'Device:C'}[kind]
    k = dict(TXT); k.update(kw)
    return s.place(lib, ref, val, x, y, footprint=fp, **k)


def R(ref, val, x, y, top, bot, fp=FP['r0805'], **kw):
    p = part2('R', ref, val, x, y, fp, **kw)
    conn(p.pin(1), top); conn(p.pin(2), bot)
    return p


def C(ref, val, x, y, top, bot, fp=FP['c0805'], **kw):
    p = part2('C', ref, val, x, y, fp, **kw)
    conn(p.pin(1), top); conn(p.pin(2), bot)
    return p


def TP(ref, net, x, y, fp=FP['tp']):
    p = s.place('Connector:TestPoint', ref, net, x, y, rot=90, footprint=fp, in_bom=False, hide_value=True, ref_at=(-8.6, 0))
    conn(p.pin(1), net)
    return p


def title(text, ox, oy, w, h, sub=None):
    s.box(ox - 5.08, oy - 7.62, ox + w, oy + h)
    s.text(text, ox, oy, 2.5, bold=True)
    if sub:
        s.text(sub, ox, oy + 5.08, 1.5)


def flag(net, x, y):
    """A power flag on a net label: the net comes from the port connector (a passive pin), so no part drives it."""
    s.power_symbol('PWR_FLAG', x, y)
    if net in POWER:
        s.wire((x, y), (x, y + 2.54))
        s.power_symbol(net, x, y + 2.54, 0, 1 if net == 'GND' else -1)
    else:
        s.wire((x, y), (x, y + 2.54))
        s.label(net, x, y + 2.54, 0, 1)


# ------------------------------------------------------------------ A: port connector and supply
ox, oy = 25.4, 30.48
title('A. Radar port connector and 5 V supply', ox, oy, 132.08, 106.68,
      'J1 is the same 2 x 7 box header as RADAR 1 / RADAR 2 (J14, J15) of the main board. Straight ribbon cable: pin n to pin n.')
s.text('Pinout (radar-expansion-header.md, section 5): 1 +15V_EXP, 2 GND, 3 GND, 4 +5V (not used here), 5 +3V3, 6 GND, 7 MCLK,', ox, oy + 8.89, 1.27)
s.text('8 GND, 9 BCLK, 10 WS, 11 DATA (to the main board), 12 GND, 13 SDA, 14 SCL. Key slot on the side of the odd pins.', ox, oy + 11.43, 1.27)
j1 = s.place('Connector_Generic:Conn_02x07_Odd_Even', 'J1', 'RADAR PORT', ox + 25.4, oy + 45.72, footprint=FP['idc14'],
             fields={'MPN': 'B-3000S14P-0110', 'Notes': '2 x 7 shrouded box header, 2.54 mm, vertical, through-hole, key slot. The same part as J14/J15 of the main board (LCSC C132432). Holes 1.1 mm.'})
PORT = {1: '+15V_EXP', 2: 'GND', 3: 'GND', 4: None, 5: '+3V3', 6: 'GND', 7: 'MCLK', 8: 'GND', 9: 'BCLK', 10: 'WS', 11: 'DATA',
        12: 'GND', 13: 'SDA', 14: 'SCL'}
for k, net in PORT.items():
    conn(j1.pin(k), net, 5.08)
s.text('Pin 4 (+5V of the main board) is not used: the analog supply comes from +15V_EXP (port document, section 5.2).', ox, oy + 63.5, 1.27)
u1 = s.place('Regulator_Linear:MC78M05_TO252', 'U1', 'L78M05', ox + 91.44, oy + 35.56, footprint=FP['dpak'],
             fields={'MPN': 'L78M05ABDT-TR', 'Notes': '5 V, 0.5 A, input up to 35 V. Tab = GND: solder it to the ground copper (heat path).'})
conn(u1.pin(1), 'U1_IN'); conn(u1.pin(3), '+5VA'); conn(u1.pin(2), 'GND')
C('C1', '10uF 50V', ox + 60.96, oy + 55.88, '+15V_EXP', 'GND', FP['c1206'],
  fields={'Notes': 'X5R, 50 V. With C2 the only capacitance on +15V_EXP: 10.1 uF, the port allows 22 uF at most.'})
C('C2', '100nF 50V', ox + 76.2, oy + 55.88, 'U1_IN', 'GND', fields={'Notes': 'At U1 pin 1 (after R14). Counts towards the 22 uF of +15V_EXP.'})
R('R14', '0R', ox + 68.58, oy + 22.86, '+15V_EXP', 'U1_IN', FP['r2512'],
  fields={'Notes': '2512 position in series with the regulator input. Fitted: 0 ohm. 68 ohm 2 W can be fitted to take heat off U1; then the board needs a 15 V charger (README, section Supply).'})
C('C3', '10uF 25V', ox + 99.06, oy + 55.88, '+5VA', 'GND', fields={'Notes': 'At U1 output.'})
C('C4', '100nF', ox + 114.3, oy + 55.88, '+5VA', 'GND', fields={'Notes': 'At U1 output.'})
R('R13', '2.2k', ox + 127.0, oy + 50.8, '+5VA', 'LED_A')
d1 = s.place('Device:LED', 'D1', 'Yellow', ox + 127.0, oy + 66.04, rot=90, footprint=FP['led0805'],
             fields={'Notes': '5 V present. About 1.4 mA.'}, **VTXT)
conn(d1.pin(2), 'LED_A'); conn(d1.pin(1), 'GND')
s.text('R14 fitted with 0 ohm: the board works from 9, 12, 15 and 20 V chargers. U1 dissipates (Vin - 5 V) x current: 0.49 W typical,', ox, oy + 83.82, 1.27)
s.text('0.78 W maximum at 15 V. With 68 ohm 2 W in R14 (as rev N R98): U1 0.30 W, R14 up to 0.50 W, but a 15 V charger is necessary.', ox, oy + 86.36, 1.27)
s.text('Its tab is ground: the heat goes into the ground copper of both layers. Calculation in the README.', ox, oy + 88.9, 1.27)
for i, net in enumerate(('+15V_EXP', 'GND', '+3V3', 'U1_IN')):
    flag(net, ox + 5.08 + i * 15.24, oy + 96.52)

# ------------------------------------------------------------------ B: module and amplifier
ox, oy = 172.72, 30.48
title('B. K-LC2 module and two-channel amplifier (rev N circuit)', ox, oy, 218.44, 106.68,
      'U2: gain 101 for each channel, about 16 Hz to 16 kHz, outputs centred on RAD_VB (2.5 V). Q = first amplifier, I = second.')
s.text('A1 soldered by hand, back cover on the board, antenna face away from the board. 80 degree beam parallel to the pin row (horizontal on the bar).', ox, oy + 8.89, 1.27)
s.text('C7 to C9 (100 pF C0G) shunt radio pickup at the module pins. R11 (0 ohm) is the one point where RAD_REF meets ground: at the module ground pin.', ox, oy + 11.43, 1.27)
a1 = s.place('GolfSim:K-LC2', 'A1', 'K-LC2', ox + 20.32, oy + 55.88, footprint=FP['klc2'],
             fields={'MPN': 'K-LC2-RFB-00D', 'Notes': 'RFbeam 24 GHz radar module, not at LCSC (Digi-Key, Mouser). Solder by hand, last. Static sensitive (250 V HBM).'})
conn(a1.pin(2), '+5VA'); conn(a1.pin(4), 'GND'); conn(a1.pin(3), 'RAD_I'); conn(a1.pin(1), 'RAD_Q'); conn(a1.pin(5), 'RAD_VCO')
C('C5', '10uF 25V', ox + 2.54, oy + 88.9, '+5VA', 'GND', fields={'Notes': 'At the module supply pin.'})
C('C6', '100nF', ox + 15.24, oy + 88.9, '+5VA', 'GND', fields={'Notes': 'At the module supply pin.'})
C('C7', '100pF C0G', ox + 27.94, oy + 88.9, 'RAD_Q', 'GND', fields={'Notes': 'C0G, at the module pin (rev N C107).'})
C('C8', '100pF C0G', ox + 43.18, oy + 88.9, 'RAD_I', 'GND', fields={'Notes': 'C0G, at the module pin (rev N C106).'})
C('C9', '100pF C0G', ox + 58.42, oy + 88.9, 'RAD_VCO', 'GND', fields={'Notes': 'C0G, at the module pin. The VCO pin has no other connection (rev N C108).'})
R('R11', '0R', ox + 76.2, oy + 88.9, 'RAD_REF', 'GND', fields={'Notes': 'The one point where RAD_REF (return of the two gain legs) meets ground. At the module ground pin (rev N R42).'})
R('R9', '100k', ox + 45.72, oy + 25.4, '+5VA', 'RAD_VB')
R('R10', '100k', ox + 45.72, oy + 45.72, 'RAD_VB', 'GND')
C('C10', '1uF 50V', ox + 45.72, oy + 66.04, 'RAD_VB', 'GND')
# channel Q: first amplifier, converter left input; channel I: second amplifier, converter right input (as rev N)
CH = (('Q', 35.56, ('C11', 'R1', 'R2', 'C12', 'R3', 'C13', 'R4', 'C14'), 'ADC_L', (3, 2, 1)),
      ('I', 76.2, ('C15', 'R5', 'R6', 'C16', 'R7', 'C17', 'R8', 'C18'), 'ADC_R', (5, 6, 7)))
for k, (ch, y, refs, adc, (pp, pn, po)) in enumerate(CH):
    n = 'RAD_' + ch
    cin, rb, rf, cf, rg, cg, rs, cc = refs
    C(cin, '1uF 50V', ox + 66.04, oy + y - 10.16, n, n + 'P', fields={'Notes': 'AC coupling: the module output has up to 200 mV offset. With %s: 16 Hz high-pass.' % rb})
    R(rb, '10k', ox + 78.74, oy + y - 10.16, 'RAD_VB', n + 'P')
    u = s.place('Amplifier_Operational:MCP6022', 'U2', 'MCP6022', ox + 104.14, oy + y, unit=k + 1, footprint=FP['soic8'],
                fields={'MPN': 'MCP6022T-I/SN'})
    conn(u.pin(pp), n + 'P'); conn(u.pin(pn), n + 'N'); conn(u.pin(po), n + 'A')
    R(rf, '100k', ox + 127.0, oy + y, n + 'A', n + 'N', fields={'Notes': 'Gain 1 + 100k / 1k = 101.'})
    C(cf, '100pF C0G', ox + 139.7, oy + y, n + 'A', n + 'N', fields={'Notes': 'With %s: 16 kHz low-pass.' % rf})
    R(rg, '1k', ox + 152.4, oy + y, n + 'N', n + 'G')
    C(cg, '10uF 25V', ox + 165.1, oy + y, n + 'G', 'RAD_REF', fields={'Notes': 'Gain leg, 16 Hz with %s. Returns to RAD_REF, which meets ground only at R11.' % rg})
    R(rs, '100R', ox + 182.88, oy + y, n + 'A', n + 'S')
    C(cc, '1uF 50V', ox + 195.58, oy + y, n + 'S', adc, fields={'Notes': 'Coupling into the converter input (60 kohm, centred on VCC / 2): 2.7 Hz.'})
u2p = s.place('Amplifier_Operational:MCP6022', 'U2', 'MCP6022', ox + 208.28, oy + 58.42, unit=3, footprint=FP['soic8'], fields={'MPN': 'MCP6022T-I/SN'})
conn(u2p.pin(8), '+5VA'); conn(u2p.pin(4), 'GND')
C('C19', '100nF', ox + 195.58, oy + 99.06, '+5VA', 'GND', fields={'Notes': 'At U2 pin 8.'})

# ------------------------------------------------------------------ C: converter
ox, oy = 172.72, 157.48
title('C. Stereo converter on the port I2S lines', ox, oy, 142.24, 86.36,
      'U3 is an I2S slave (MD0 = MD1 = FMT = low): MCLK 12.288 MHz, BCLK 3.072 MHz, WS 48 kHz from the controller.')
s.text('Left = Q, right = I, 24-bit I2S: what the present firmware reads on RADAR 1 (GPIO4 to GPIO7, radar.c). No firmware change.', ox, oy + 8.89, 1.27)
s.text('VCC (analog) from +5VA, VDD (digital and interface) from +3V3 of the port. AGND and DGND join under the package (PCM1808 datasheet 10.1.2).', ox, oy + 11.43, 1.27)
u3 = s.place('GolfSim:PCM1808', 'U3', 'PCM1808', ox + 50.8, oy + 43.18, footprint=FP['tssop14'],
             fields={'MPN': 'PCM1808PWR', 'Notes': 'TSSOP-14, 0.65 mm pitch: the one fine-pitch part (accepted exception, as rev N). Paste and hot plate.'})
conn(u3.pin(13), 'ADC_L'); conn(u3.pin(14), 'ADC_R')
conn(u3.pin(6), 'MCLK'); conn(u3.pin(8), 'BCLK'); conn(u3.pin(7), 'WS')
conn(u3.pin(10), 'GND', 12.7); conn(u3.pin(11), 'GND', 20.32); conn(u3.pin(12), 'GND', 27.94)
conn(u3.pin(9), 'ADC_DOUT'); conn(u3.pin(1), 'ADC_VREF')
conn(u3.pin(3), '+5VA'); conn(u3.pin(4), '+3V3', 7.62); conn(u3.pin(2), 'GND'); conn(u3.pin(5), 'GND', 7.62)
R('R12', '47R', ox + 88.9, oy + 38.1, 'ADC_DOUT', 'DATA', rot=0,
  fields={'Notes': 'Series resistor at the converter data output, as the port document asks (22 to 100 ohm). Source termination of the cable.'})
for i, (ref, val, net, fp, note) in enumerate((('C20', '100nF', 'ADC_VREF', FP['c0805'], 'At U3 pin 1.'), ('C21', '10uF 25V', 'ADC_VREF', FP['c0805'], 'At U3 pin 1 (datasheet: 10 uF).'),
                                               ('C22', '100nF', '+5VA', FP['c0805'], 'At U3 pin 3.'), ('C23', '10uF 25V', '+5VA', FP['c0805'], 'At U3 pin 3.'),
                                               ('C24', '100nF', '+3V3', FP['c0805'], 'At U3 pin 4.'), ('C25', '10uF 25V', '+3V3', FP['c0805'], 'At U3 pin 4.'))):
    C(ref, val, ox + 15.24 + i * 20.32, oy + 78.74, net, 'GND', fp, fields={'Notes': note})

# ------------------------------------------------------------------ D: identification memory (optional)
ox, oy = 330.2, 157.48
title('D. Identification memory (optional)', ox, oy, 60.96, 83.82, 'Port document 7.6: 24C02 type, 0x50 to 0x57.')
s.text('E0 = E1 = E2 = low: address 0x50. Pull-ups are on the main board.', ox, oy + 8.89, 1.0)
s.text('Fit U4 on one K-LC2 board of a system only.', ox, oy + 11.43, 1.0)
u4 = s.place('Memory_EEPROM:M24C02-WMN', 'U4', 'M24C02', ox + 27.94, oy + 45.72, footprint=FP['soic8'],
             fields={'MPN': 'M24C02-WMN6TP', 'Notes': OPT + 'I2C 0x50. Without it, the board does not use pins 13 and 14.'})
for n in (1, 2, 3):
    conn(u4.pin(n), 'GND', 5.08)
conn(u4.pin(4), 'GND'); conn(u4.pin(8), '+3V3'); conn(u4.pin(5), 'SDA'); conn(u4.pin(6), 'SCL'); conn(u4.pin(7), 'GND')
C('C26', '100nF', ox + 10.16, oy + 71.12, '+3V3', 'GND', fields={'Notes': OPT + 'At U4 pin 8.'})

# ------------------------------------------------------------------ E: test points and mechanical
ox, oy = 25.4, 157.48
title('E. Test points and mounting', ox, oy, 132.08, 83.82, 'M3 holes for the camera bar. Fiducials for the stencil.')
for i, (ref, net) in enumerate((('TP1', '+15V_EXP'), ('TP2', '+5VA'), ('TP3', '+3V3'), ('TP4', 'RAD_QA'), ('TP5', 'RAD_IA'))):
    TP(ref, net, ox + 20.32, oy + 22.86 + i * 7.62)
TP('TP6', 'GND', ox + 20.32, oy + 60.96, FP['tpg'])
for i in range(3):
    s.place('Mechanical:MountingHole', 'H%d' % (i + 1), 'M3', ox + 60.96 + i * 15.24, oy + 30.48, footprint=FP['hole'], in_bom=False)
    s.place('Mechanical:Fiducial', 'FID%d' % (i + 1), 'Fiducial', ox + 60.96 + i * 15.24, oy + 50.8, footprint='Fiducial:Fiducial_1mm_Mask2mm', in_bom=False)
s.text('TP1 +15V_EXP, TP2 +5VA (4.75 to 5.25 V), TP3 +3V3, TP4 / TP5 amplifier outputs Q / I (about 2.5 V DC), TP6 ground post.', ox, oy + 76.2, 1.27)

# ------------------------------------------------------------------ LCSC numbers (kit list; no assembly service)
LCSC_BY_VALUE = {
    ('0R', '0805'): ('C17477', '0805W8F0000T5E'), ('47R', '0805'): ('C17714', '0805W8F470JT5E'), ('100R', '0805'): ('C17408', '0805W8F1000T5E'),
    ('1k', '0805'): ('C17513', '0805W8F1001T5E'), ('2.2k', '0805'): ('C17520', '0805W8F2201T5E'), ('10k', '0805'): ('C17414', '0805W8F1002T5E'),
    ('100k', '0805'): ('C17407', '0805W8F1003T5E'), ('100nF', '0805'): ('C49678', 'CC0805KRX7R9BB104'),
    ('100nF 50V', '0805'): ('C49678', 'CC0805KRX7R9BB104'), ('1uF 50V', '0805'): ('C28323', 'CL21B105KBFNNNE'),
    ('10uF 25V', '0805'): ('C15850', 'CL21A106KAYNNNE'), ('100pF C0G', '0805'): ('C1790', 'CL21C101JBANNNC'),
    ('10uF 50V', '1206'): ('C77092', 'GRM31CR61H106KA12L'),
}
LCSC_BY_REF = {'J1': ('C132432', 'B-3000S14P-0110'), 'U1': ('C58069', 'L78M05ABDT-TR'), 'U2': ('C57639', 'MCP6022T-I/SN'),
               'U3': ('C55513', 'PCM1808PWR'), 'U4': ('C7562', 'M24C02-WMN6TP'), 'D1': ('C2296', 'KT-0805Y'), 'R14': ('C25469', '25121WJ0000T4E')}


def _lcsc_pass():
    n = 0
    for sym in s.items:
        if not (isinstance(sym, list) and sym and str(sym[0]) == 'symbol'):
            continue
        props = {str(p[1]): p for p in sym if isinstance(p, list) and p and str(p[0]) == 'property'}
        if 'Reference' not in props or str(props['Reference'][2]).startswith('#'):
            continue
        ref, val, fp = str(props['Reference'][2]), str(props['Value'][2]), str(props['Footprint'][2])
        nm = fp.split(':')[-1]; size = nm.split('_')[1] if '_' in nm else nm
        pick = LCSC_BY_REF.get(ref) or (LCSC_BY_VALUE.get((val, size)) if ref[0] in 'RC' else None)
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
