# FlopShot hardware bill of materials

Applies to: timing and strobe board, revision O (design of 17 December 2026) in section 0, and revision N (ordered on 6 December 2026) in sections 2 to 6.

## 0. Revision O

Revision O is a design. No board of revision O exists. Revision O has no assembly service: you buy the bare board, a stencil and a kit of parts, and you assemble the board by hand ([the assembly guide](assembly-guide-rev-O.md)).

| File | Contents |
| --- | --- |
| `timing-strobe-board/fab/rev-O/kit-parts-list.csv` | The kit: one line for each LCSC part number, with the quantity for one board, the stock, and the order quantity, unit price and line cost for 1, 2 and 5 boards at the price step of that quantity (prices read on 17 and 18 December 2026) |
| `timing-strobe-board/docs/bom.csv` | All parts of revision O, grouped by value and footprint, with notes for each part |
| `radar-daughterboard-klc2/fab/kit-parts-list.csv`, `radar-daughterboard-klc2/docs/bom.csv` | The K-LC2 radar daughterboard (issue #314, a design): its kit and its parts. The K-LC2 module is not at LCSC. Cost in [its README](../radar-daughterboard-klc2/README.md), section "Parts and cost". |

- Parts to buy for one board: 147 surface-mount and 13 through-hole, and one strip of 40 header pins (cut for J6, J9, J10, J12). The test points, the mounting holes and the fiducial marks are not parts.
- The kit also has 3 shunts, 4 JST PH housings with 16 contacts (one cable plug for each camera port) and 4 keyed IDC sockets (two for each radar ribbon cable). The 14-way ribbon cable (1.27 mm) is not on LCSC: buy it from another distributor.
- Kit cost (LCSC price at the price step of the ordered quantity, without shipping): 1 board $53.74 (without the optional sections $48.82); 2 boards $71.90 ($66.66); 5 boards $124.75 ($116.53). The board README gives the full cost table.
- Every part has an LCSC part number. Low stock on the read date: MK1 (125 pieces), U2 (388), U4 (180). Read the stock again before you order.
- R21 is C25301 (2.2 ohm, 5 %, in stock). The 1 % part C17521 had no stock on 17 December 2026. Any 0805 resistor of 2.2 ohm is correct.
- U2 (SN74LV123A, TI) has no second source in SOIC-16 at LCSC (18 December 2026). Nexperia's 74LV123 has a different timing constant (K about 0.45 against 0.90 to 1.10): with it, the flash limit and the hold-off are wrong. Do not use another part without a new calculation of R33, R35, C30 and C34.
- Parts that you must buy with care in revision O, in addition to the list in section 4:
  - **Flash limiter U2 (SN74LV123A, SOIC-16), R33 (4.53 kilohm 1 %), R35 (34.0 kilohm 1 %), C30 and C34 (10 nF C0G 1 %).** These parts set the hardware limits of the strobe. Do not use other values or tolerances.
  - **Bank capacitors C3 and C4.** 1000 uF, 25 V or more, radial, 10 mm diameter, 5 mm pitch, low ESR, 16 mm tall. A taller capacitor shades the beam of the emitters.
  - **Microphone MK1.** Electret capsule, 6 mm, two PCB pins approximately 2 mm apart, sensitivity approximately -42 dB.
  - **USB-C receptacle J1.** GCT USB4135-GF-A (power only, 6 contacts). The footprint is for this part.
  - **Radar port headers J14, J15.** 2 x 7 shrouded box header, vertical, 2.54 mm. Make sure that the part is vertical and shrouded before you order.
  - **R63, R64.** 4.7 ohm, 1 W, 2512. They limit the current of a short circuit on a radar port.

| References | Quantity | Value | Footprint | Mounting | Optional sections | LCSC | Note |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C1 C5 C6 C7 C8 C23 | 6 | 10uF 50V | C_1206_3216Metric_Pad1.33x1.80mm_HandSolder | surface-mount | no | C77092 |  |
| C2 C21 C31 C32 C33 C41 C71 C72 C73 C75 C78 C104 C105 | 13 | 100nF 50V | C_0805_2012Metric_Pad1.18x1.45mm_HandSolder | surface-mount | Sync output: C105 | C49678 |  |
| C3 C4 | 2 | 1000uF 25V | CP_Radial_D10.0mm_P5.00mm | through-hole | no | C48935382 |  |
| C9 C10 C20 C77 C79 | 5 | 1uF 50V | C_0805_2012Metric_Pad1.18x1.45mm_HandSolder | surface-mount | no | C28323 |  |
| C22 | 1 | 1nF 50V | C_0805_2012Metric_Pad1.18x1.45mm_HandSolder | surface-mount | no | C46653 |  |
| C30 C34 C76 | 3 | 10nF C0G 1% | C_0805_2012Metric_Pad1.18x1.45mm_HandSolder | surface-mount | no | C441760 |  |
| C40 C42 | 2 | 10uF 25V | C_0805_2012Metric_Pad1.18x1.45mm_HandSolder | surface-mount | no | C15850 |  |
| C70 C80 | 2 | 100pF | C_0805_2012Metric_Pad1.18x1.45mm_HandSolder | surface-mount | no | C1790 |  |
| C74 | 1 | 47uF 10V | C_1206_3216Metric_Pad1.33x1.80mm_HandSolder | surface-mount | no | C96123 |  |
| C103 | 1 | 22nF | C_0805_2012Metric_Pad1.18x1.45mm_HandSolder | surface-mount | no | C1729 |  |
| D1 D4 | 2 | SS34 | D_SMA | surface-mount | no | C8678 |  |
| D2 | 1 | SMAJ20A | D_SMA | surface-mount | no | C115250 |  |
| D3 | 1 | Yellow | LED_0805_2012Metric_Pad1.15x1.40mm_HandSolder | surface-mount | no | C2296 |  |
| D5 D8 | 2 | Red | LED_0805_2012Metric_Pad1.15x1.40mm_HandSolder | surface-mount | no | C84256 |  |
| D6 | 1 | BZT52C11 | D_SOD-123 | surface-mount | no | C19077409 |  |
| D7 | 1 | BZT52C12 | D_SOD-123 | surface-mount | no | C19077410 |  |
| D10 D11 D12 D13 D14 D15 D16 D17 D18 D19 D20 D21 | 12 | JNJ3838 850nm | LED_JNJ_3838_3P | surface-mount | no | C19185848 |  |
| F1 | 1 | 0.75A hold | Fuse_1812_4532Metric_Pad1.30x3.40mm_HandSolder | surface-mount | no | C883145 |  |
| F2 F5 | 2 | 0.2A hold | Fuse_1206_3216Metric_Pad1.42x1.75mm_HandSolder | surface-mount | Radar port 1: F2; Radar port 2: F5 | C883117 |  |
| F3 F4 F6 F7 | 4 | 0.1A hold | Fuse_0805_2012Metric_Pad1.15x1.40mm_HandSolder | surface-mount | Radar port 1: F3 F4; Radar port 2: F6 F7 | C70054 |  |
| J1 | 1 | USB-C PD in | USB_C_Receptacle_GCT_USB4135-GF-A_6P_TopMnt_Horizontal | surface-mount | no | C5438410 |  |
| J2 J3 | 2 | 1 x 22 female socket strip, 2.54 mm | PinSocket_1x22_P2.54mm_Vertical | through-hole | no | C7499337 |  |
| J4 J5 J7 J8 | 4 | JST PH 4-pin, side entry, through-hole | JST_PH_S4B-PH-K_1x04_P2.00mm_Horizontal | through-hole | Cameras C and D: J7 J8 | C157926 |  |
| J6 J9 J10 J12 | 1 | 1 x 40 male header strip, 2.54 mm: cut J6 (4 pins), J9 (3), J10 (3), J12 (6) |  | through-hole | no | C2337 |  |
| J13 | 1 | JST PH 4-pin, top entry, through-hole | JST_PH_B4B-PH-K_1x04_P2.00mm_Vertical | through-hole | Sync output: J13 | C131334 |  |
| J14 J15 | 2 | 2 x 7 shrouded box header, 2.54 mm, vertical | IDC-Header_2x07_P2.54mm_Vertical | through-hole | Radar port 1: J14; Radar port 2: J15 | C132432 |  |
| MK1 | 1 | Electret 6mm | Electret_D6.0mm_P2.00mm_THT | through-hole | no | C233942 | low stock: 125 on 2026-12-17 |
| Q1 | 1 | AOD4184A | TO-252-2 | surface-mount | no | C99124 |  |
| R1 R39 R54 R56 R57 R58 R75 R77 R86 | 9 | 1k | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | Cameras C and D: R57 R58 | C17513 |  |
| R2 R3 | 2 | 68R 2W | R_2512_6332Metric | surface-mount | no | C7468384 |  |
| R4 R61 R62 R76 R111 R112 R113 R114 | 8 | 4.7k | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | Cameras C and D: R113 R114; Radar ports (either): R61 R62 | C17673 |  |
| R7 | 1 | 56k 1% | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C17756 |  |
| R10 R11 R12 R13 R14 R15 | 6 | 3R 2W | R_2512_6332Metric | surface-mount | no | C42415570 |  |
| R20 | 1 | 4.7R | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C17675 |  |
| R21 | 1 | 2.2R | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C25301 |  |
| R22 R31 R32 R34 R37 R38 R70 R73 R74 | 9 | 10k | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C17414 |  |
| R23 | 1 | 10mR 1% | R_2512_6332Metric | surface-mount | no | C2903468 |  |
| R24 | 1 | 10R | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C17415 |  |
| R30 R40 R48 | 3 | 100R | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | Radar port 1: R40; Radar port 2: R48 | C17408 |  |
| R33 | 1 | 4.53k 1% | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C228867 |  |
| R35 | 1 | 34.0k 1% | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C273957 |  |
| R36 R78 | 2 | 2.2k | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C17520 |  |
| R41 R102 R107 | 3 | 470R | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | Sync output: R107 | C17710 |  |
| R43 R44 R45 R46 R47 R100 | 6 | 47R | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | Radar port 1: R43 R44 R100; Radar port 2: R45 R46 R47 | C17714 |  |
| R51 R52 R53 R55 | 4 | 0R | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | Cameras C and D: R53 R55 | C17477 |  |
| R59 R60 R65 R66 R71 R72 R79 R82 R83 R103 | 10 | 100k | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C17407 |  |
| R63 R64 | 2 | 4.7R 1W | R_2512_6332Metric | surface-mount | Radar port 1: R63; Radar port 2: R64 | C474195 |  |
| R84 | 1 | 24k | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C17575 |  |
| R85 | 1 | 5.6k | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C4382 |  |
| R87 | 1 | 47k | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C17713 |  |
| R101 | 1 | 1k | R_1206_3216Metric_Pad1.30x1.75mm_HandSolder | surface-mount | no | C4410 |  |
| R104 | 1 | 15k | R_0805_2012Metric_Pad1.20x1.40mm_HandSolder | surface-mount | no | C17475 |  |
| RV1 | 1 | 20k | Potentiometer_Bourns_3296W_Vertical | through-hole | no | C118936 |  |
| U1 | 1 | UCC27511A | SOT-23-6 | surface-mount | no | C2676982 |  |
| U2 | 1 | SN74LV123A | SOIC-16_3.9x9.9mm_P1.27mm | surface-mount | no | C134010 | low stock: 388 on 2026-12-17 |
| U3 | 1 | 74LVC1G10 | SOT-23-6 | surface-mount | no | C403721 |  |
| U4 | 1 | 74LVC1G02 | SOT-23-5 | surface-mount | no | C16360 | low stock: 180 on 2026-12-17 |
| U9 | 1 | LM393 | SOIC-8_3.9x4.9mm_P1.27mm | surface-mount | no | C7955 |  |
| U10 | 1 | CH224A | ESSOP-10-1EP_3.9x4.9mm_P1mm_EP2.1x3.3mm | surface-mount | no | C42459160 |  |
| U11 | 1 | LMV321 | SOT-23-5 | surface-mount | no | C7972 |  |
| U15 | 1 | 74AHCT1G125 | SOT-23-5 | surface-mount | Sync output: U15 | C7484 |  |
| Jumper shunt 2.54 mm (J6 INT, J9 gain, J10 SAFE) | 3 | | | | no | C100114 |  |
| JST PH 4-pin housing for a camera cable (one for each camera port: 4) | 4 | | | | no | C111514 |  |
| JST PH crimp contact (4 for each housing) | 16 | | | | no | C111515 |  |
| 2 x 7 IDC socket with key for a radar ribbon cable (one for each radar port; the cable needs two) | 4 | | | | Radar ports: 2 for each port | C5274610 |  |

The sections below are for revision N.

## 1. About this document

This document gives the parts of the timing and strobe board.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

## 2. Source files

A script makes the parts list from the schematic.
Do not change the lists by hand. Change the schematic and make the lists again.

The paths start at the folder `hardware/`.

| File | Contents |
| --- | --- |
| `timing-strobe-board/archive/rev-N/bom-rev-N.csv` | All parts of revision N, with notes for each part (`docs/bom.csv` is now the list of revision O) |
| `timing-strobe-board/fab/rev-N/jlcpcb-bom.csv` | Parts that the assembler installs, in the JLCPCB format |
| `timing-strobe-board/fab/rev-N/jlcpcb-cpl.csv` | Position and rotation of the parts that the assembler installs |
| `timing-strobe-board/fab/rev-N/fit-by-hand.csv` | Parts that you install by hand |

## 3. Summary

| Group | Lines | Parts |
| --- | --- | --- |
| Parts that the assembler installs (surface-mount, front side) | 75 | 169 |
| Parts that you install by hand (through-hole connectors and the radar module) | 8 | 8 |
| Positions that stay empty (options) | 0 | 0 |
| Total | 83 | 177 |

The file `jlcpcb-bom.csv` has one line for each JLCPCB part number: 55 lines for the 169 parts. Some lines of this document use the same part number.

The column "JLCPCB part" gives the part number in the JLCPCB parts library.
The column "Installed by" shows who installs the part.

## 4. Parts that you must buy with care

- **Emitters (D10 to D21).** Use the JNJ-3838JID0113B90/42mil (JLCPCB C19185848). On 5 December 2026, JLCPCB had 1,030 in stock. One board needs 12. Other parts in the 3838 package can have one junction and less radiation. Do not use them.
- **String resistors (R10 to R15).** Use 3.0 ohm in the 2512 size (JLCPCB C42415570). A resistor with a smaller value increases the flash current to more than the maximum of the emitter.
- **Radar module (A1).** The RFbeam K-LC2 is not in the JLCPCB parts library. Buy it from a distributor and install it by hand.
- **PD controller (U10).** Use the CH224A (JLCPCB C42459160). The CH224K has the same pins but needs different resistors.
- **Capacitor C76.** This capacitor must be the C0G type. Other ceramic types change vibration into a signal at the microphone.
- **Controller board.** The ESP32-S3 development board is not in the parts list. It installs in the sockets J2 and J3.
- **Sockets J2 and J3.** Each socket is a strip of 22 positions with a 2.54 mm pitch. No JLCPCB part number is selected for them. Strips of 22 positions are not common. You can cut strips of 40 positions.
- **Header J6.** A pin header with 4 positions and a 2.54 mm pitch. No JLCPCB part number is selected for it.
- **Shunts.** The shunts for J6, J9 and J10 are not in the parts list. Use standard 2.54 mm shunts.
- **Stock.** Read the stock of each part in the parts step of the JLCPCB order. On 6 December 2026, JLCPCB had stock of each part. The gate driver U1 (C2676982) had 22 pieces. The camera connectors J4 and J5 (C265102) had 90 to 140 pieces. Do not accept an order without a part. The stock number of LCSC is not the stock of JLCPCB.
- **Resistor R7.** This resistor sets the voltage of the power supply to 15 V. Do not use a different value. The datasheet of the CH224A does not give the voltage without this resistor.
- **Resistors R2 and R3.** These resistors set the continuous current of the emitters in a failure. Do not use a smaller value. [The safety document](../../docs/safety.md) gives the hazard.

Buy the emitters, the MOSFET and the gate driver from an authorized distributor or from the assembler.
These parts set the output and the safety limits of the strobe.

## 5. Parts of the system that are not on the board

[The bill of materials of the system](../../docs/system-bom.md) gives these parts.

## 6. Parts list of the board

| References | Quantity | Value | Footprint | Manufacturer part | JLCPCB part | Installed by |
| --- | --- | --- | --- | --- | --- | --- |
| A1 | 1 | K-LC2 | RFbeam_K-LC2_THT | K-LC2-RFB-00D | - | By hand |
| C1 | 1 | 10uF 50V | C_1206_3216Metric | CL31A106KBHNNNE | C13585 | Assembler |
| C2 C21 C100 | 3 | 100nF 50V | C_0603_1608Metric | CC0603KRX7R9BB104 | C14663 | Assembler |
| C3 C4 | 2 | 1000uF 25V | CP_Elec_10x10.5 | EEEFT1E102UP | C401766 | Assembler |
| C5 C6 C7 C8 | 4 | 10uF 50V | C_1206_3216Metric | CL31A106KBHNNNE | C13585 | Assembler |
| C9 C10 C74 C77 C79 C81 C84 C85 C88 C89 | 10 | 1uF 50V | C_0603_1608Metric | CL10A105KB8NNNC | C15849 | Assembler |
| C20 | 1 | 1uF 50V | C_0805_2012Metric | CL21B105KBFNNNE | C28323 | Assembler |
| C22 | 1 | 1nF 50V | C_0603_1608Metric | CL10B102KB8NNNC | C1588 | Assembler |
| C30 C34 | 2 | 10nF C0G | C_0603_1608Metric | 0603N103J500CT | C2894187 | Assembler |
| C31 C32 C33 C35 C41 C71 C72 C73 C75 C78 C90 C92 C93 C95 C97 C102 C104 C105 | 18 | 100nF | C_0603_1608Metric | CC0603KRX7R9BB104 | C14663 | Assembler |
| C40 C42 C91 C94 C96 C98 C101 | 7 | 10uF 25V | C_0805_2012Metric | CL21A106KAYNNNE | C15850 | Assembler |
| C70 C80 C82 C86 | 4 | 100pF | C_0603_1608Metric | CL10C101JB8NNNC | C14858 | Assembler |
| C76 | 1 | 10nF C0G | C_0603_1608Metric | 0603N103J500CT | C2894187 | Assembler |
| C83 C87 | 2 | 10uF 25V | C_0805_2012Metric | CL21A106KAYNNNE | C15850 | Assembler |
| C99 | 1 | 10uF 50V | C_1206_3216Metric | CL31A106KBHNNNE | C13585 | Assembler |
| C103 | 1 | 22nF | C_0603_1608Metric | CL10B223KB8NNNC | C21122 | Assembler |
| C106 C107 | 2 | 100pF | C_0603_1608Metric | CL10C101JB8NNNC | C14858 | Assembler |
| C108 | 1 | 100pF | C_0603_1608Metric | CL10C101JB8NNNC | C14858 | Assembler |
| D1 | 1 | SS34 | D_SMA | SS34 | C8678 | Assembler |
| D2 | 1 | SMAJ20A | D_SMA | SMAJ20A | C115250 | Assembler |
| D3 | 1 | Yellow | LED_0603_1608Metric | NCD0603Y2 | C89811 | Assembler |
| D4 | 1 | SS34 | D_SMA | SS34 | C8678 | Assembler |
| D5 | 1 | Red | LED_0603_1608Metric | KT-0603R | C2286 | Assembler |
| D6 | 1 | BZT52C11 | D_SOD-123 | BZT52C11 | C19077409 | Assembler |
| D7 | 1 | BZT52C12 | D_SOD-123 | BZT52C12 | C19077410 | Assembler |
| D8 | 1 | Red | LED_0603_1608Metric | KT-0603R | C2286 | Assembler |
| D10 D11 D12 D13 D14 D15 D16 D17 D18 D19 D20 D21 | 12 | JNJ3838 850nm | LED_JNJ_3838_3P | JNJ-3838JID0113B90/42mil/845-860nm | C19185848 | Assembler |
| F1 | 1 | 0.5A hold | Fuse_1812_4532Metric | BSMD1812-050-30V | C883141 | Assembler |
| J1 | 1 | USB-C PD in | USB_C_Receptacle_GCT_USB4110 | USB4110-GF-A | C5143397 | Assembler |
| J2 | 1 | S3 board, inner row | PinSocket_1x22_P2.54mm_Vertical | - | - | By hand |
| J3 | 1 | S3 board, outer row | PinSocket_1x22_P2.54mm_Vertical | - | - | By hand |
| J4 | 1 | Camera A | JST_PH_S4B-PH-SM4-TB_1x04-1MP_P2.00mm_Horizontal | S4B-PH-SM4-TB(LF)(SN) | C265102 | Assembler |
| J5 | 1 | Camera B | JST_PH_S4B-PH-SM4-TB_1x04-1MP_P2.00mm_Horizontal | S4B-PH-SM4-TB(LF)(SN) | C265102 | Assembler |
| J6 | 1 | Mic source | PinHeader_1x04_P2.54mm_Vertical | - | - | By hand |
| J9 | 1 | Mic gain | PinHeader_1x03_P2.54mm_Vertical | - | C49257 | By hand |
| J10 | 1 | SAFE | PinHeader_1x03_P2.54mm_Vertical | - | C49257 | By hand |
| J12 | 1 | Debug | PinHeader_1x06_P2.54mm_Vertical | - | C492405 | By hand |
| J13 | 1 | Sync | JST_PH_B4B-PH-K_1x04_P2.00mm_Vertical | B4B-PH-K-S(LF)(SN) | C131334 | By hand |
| MK1 | 1 | ZTS6117 | ZillTek_ZTS6117_2.75x1.85mm | ZTS6117 | C481300 | Assembler |
| Q1 | 1 | AOD4184A | TO-252-2 | AOD4184A | C99124 | Assembler |
| R1 R36 R75 R77 R86 R90 R94 | 7 | 1k | R_0603_1608Metric | 0603WAF1001T5E | C21190 | Assembler |
| R2 R3 R98 | 3 | 68R 2W | R_2512_6332Metric | FRP2512F68R0TS | C7468384 | Assembler |
| R4 R33 R76 | 3 | 4.7k | R_0603_1608Metric | 0603WAF4701T5E | C23162 | Assembler |
| R5 | 1 | 0R | R_1206_3216Metric | 1206W4F0000T5E | C17888 | Assembler |
| R6 | 1 | 0R | R_0603_1608Metric | 0603WAF0000T5E | C21189 | Assembler |
| R7 | 1 | 56k 1% | R_0603_1608Metric | 0603WAF5602T5E | C23206 | Assembler |
| R10 R11 R12 R13 R14 R15 | 6 | 3R 2W | R_2512_6332Metric | MFCR2512F3R00Q9R | C42415570 | Assembler |
| R20 | 1 | 4.7R | R_0603_1608Metric | 0603WAF470KT5E | C23164 | Assembler |
| R21 | 1 | 2.2R | R_0603_1608Metric | 0603WAF220KT5E | C22939 | Assembler |
| R22 R31 R32 R34 R70 R73 R74 R88 R92 | 9 | 10k | R_0603_1608Metric | 0603WAF1002T5E | C25804 | Assembler |
| R23 | 1 | 10mR 1% | R_2512_6332Metric | HoJLR2512-3W-10mR-1% | C2903468 | Assembler |
| R24 | 1 | 10R | R_0805_2012Metric | 0805W8F100JT5E | C17415 | Assembler |
| R30 R91 R95 R100 | 4 | 100R | R_0603_1608Metric | 0603WAF1000T5E | C22775 | Assembler |
| R35 | 1 | 30k | R_0603_1608Metric | 0603WAF3002T5E | C22984 | Assembler |
| R37 | 1 | 10k | R_0603_1608Metric | 0603WAF1002T5E | C25804 | Assembler |
| R38 | 1 | 10k | R_0603_1608Metric | 0603WAF1002T5E | C25804 | Assembler |
| R39 | 1 | 1k | R_0603_1608Metric | 0603WAF1001T5E | C21190 | Assembler |
| R40 | 1 | 100R | R_0603_1608Metric | 0603WAF1000T5E | C22775 | Assembler |
| R41 | 1 | 470R | R_0603_1608Metric | 0603WAF4700T5E | C23179 | Assembler |
| R42 | 1 | 0R | R_0603_1608Metric | 0603WAF0000T5E | C21189 | Assembler |
| R51 R52 | 2 | 0R | R_0603_1608Metric | 0603WAF0000T5E | C21189 | Assembler |
| R54 R56 | 2 | 1k | R_0603_1608Metric | 0603WAF1001T5E | C21190 | Assembler |
| R71 R72 R79 R82 R83 R89 R93 R96 R97 R103 | 10 | 100k | R_0603_1608Metric | 0603WAF1003T5E | C25803 | Assembler |
| R84 | 1 | 24k | R_0603_1608Metric | 0603WAF2402T5E | C23352 | Assembler |
| R85 | 1 | 5.6k | R_0603_1608Metric | 0603WAF5601T5E | C23189 | Assembler |
| R87 | 1 | 47k | R_0603_1608Metric | 0603WAF4702T5E | C25819 | Assembler |
| R101 | 1 | 1k | R_1206_3216Metric | 1206W4F1001T5E | C4410 | Assembler |
| R102 | 1 | 470R | R_0603_1608Metric | 0603WAF4700T5E | C23179 | Assembler |
| R104 | 1 | 15k | R_0603_1608Metric | 0603WAF1502T5E | C22809 | Assembler |
| R107 | 1 | 470R | R_0603_1608Metric | 0603WAF4700T5E | C23179 | Assembler |
| R111 R112 | 2 | 4.7k | R_0603_1608Metric | 0603WAF4701T5E | C23162 | Assembler |
| RV1 | 1 | 20k | Potentiometer_Bourns_TC33X_Vertical | TC33X-2-203E | C720648 | Assembler |
| U1 | 1 | UCC27511A | SOT-23-6 | UCC27511ADBVR | C2676982 | Assembler |
| U2 U5 | 2 | 74LVC1G123 | VSSOP-8_2.3x2mm_P0.5mm | SN74LVC1G123DCUR | C352969 | Assembler |
| U3 | 1 | 74LVC1G10 | SOT-23-6 | SN74LVC1G10DBVR | C403721 | Assembler |
| U4 | 1 | 74LVC1G02 | SOT-23-5 | SN74LVC1G02DBVR | C16360 | Assembler |
| U9 | 1 | LM393 | SOIC-8_3.9x4.9mm_P1.27mm | LM393DR2G | C7955 | Assembler |
| U10 | 1 | CH224A | ESSOP-10-1EP_3.9x4.9mm_P1mm_EP2.1x3.3mm | CH224A | C42459160 | Assembler |
| U11 | 1 | LMV321 | SOT-23-5 | LMV321IDBVR | C7972 | Assembler |
| U12 | 1 | MCP6022 | SOIC-8_3.9x4.9mm_P1.27mm | MCP6022T-I/SN | C57639 | Assembler |
| U13 | 1 | PCM1808 | TSSOP-14_4.4x5mm_P0.65mm | PCM1808PWR | C55513 | Assembler |
| U14 | 1 | 78M05 | TO-252-2 | L78M05ABDT-TR | C58069 | Assembler |
| U15 | 1 | 74AHCT1G125 | SOT-23-5 | SN74AHCT1G125DBVR | C7484 | Assembler |
