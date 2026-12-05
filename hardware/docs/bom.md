# FlopShot hardware bill of materials

Applies to: timing and strobe board, revision J (5 December 2026).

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
| `timing-strobe-board/docs/bom.csv` | All parts, with notes for each part |
| `timing-strobe-board/fab/rev-J/jlcpcb-bom.csv` | Parts that the assembler installs, in the JLCPCB format |
| `timing-strobe-board/fab/rev-J/jlcpcb-cpl.csv` | Position and rotation of the parts that the assembler installs |
| `timing-strobe-board/fab/rev-J/fit-by-hand.csv` | Parts that you install by hand |

## 3. Summary

| Group | Lines | Parts |
| --- | --- | --- |
| Parts that the assembler installs (surface-mount, front side) | 69 | 180 |
| Parts that you install by hand (through-hole connectors and the radar module) | 11 | 11 |
| Positions that stay empty (options) | 10 | 11 |
| Total | 90 | 202 |

The column "JLCPCB part" gives the part number in the JLCPCB parts library.
The column "Installed by" shows who installs the part.

## 4. Parts that you must buy with care

- **Emitters (D10 to D21).** Use the JNJ-3838JID0113B90/42mil (JLCPCB C19185848). On 5 December 2026, JLCPCB had 1,030 in stock. One board needs 12. Other parts in the 3838 package can have one junction and less radiation. Do not use them.
- **String resistors (R10 to R15).** Use 3.0 ohm in the 2512 size (JLCPCB C42415570). A resistor with a smaller value increases the flash current to more than the maximum of the emitter.
- **Radar module (A1).** The RFbeam K-LC2 is not in the JLCPCB parts library. Buy it from a distributor and install it by hand.
- **PD controller (U10).** Use the CH224A (JLCPCB C42459160). The CH224K has the same pins but needs different resistors.
- **Capacitor C76.** This capacitor must be the C0G type. Other ceramic types change vibration into a signal at the microphone.
- **ESP32-C3 SuperMini.** The module is not in the parts list. It installs in the sockets J2 and J3.
- **Shunts.** The shunts for J9, J10 and J11 are not in the parts list. Use standard 2.54 mm shunts.

Buy the emitters, the MOSFET and the gate driver from an authorized distributor or from the assembler.
These parts set the output and the safety limits of the strobe.

## 5. Parts of the system that are not on the board

[The system overview](../../docs/system-overview.md) gives these parts.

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
| C22 | 1 | 1nF 50V | C_0603_1608Metric | - | - | Not installed |
| C30 C34 | 2 | 10nF C0G | C_0603_1608Metric | 0603N103J500CT | C2894187 | Assembler |
| C31 C32 C33 C35 C41 C50 C51 C52 C53 C71 C72 C73 C75 C78 C90 C92 C93 C95 C97 C102 C104 C105 | 22 | 100nF | C_0603_1608Metric | CC0603KRX7R9BB104 | C14663 | Assembler |
| C40 C42 C83 C87 C91 C94 C96 C98 C101 | 9 | 10uF 25V | C_0805_2012Metric | CL21A106KAYNNNE | C15850 | Assembler |
| C70 C80 C82 C86 | 4 | 100pF | C_0603_1608Metric | CL10C101JB8NNNC | C14858 | Assembler |
| C76 | 1 | 10nF C0G | C_0603_1608Metric | 0603N103J500CT | C2894187 | Assembler |
| C99 | 1 | 10uF 50V | C_1206_3216Metric | CL31A106KBHNNNE | C13585 | Assembler |
| C103 | 1 | 22nF | C_0603_1608Metric | CL10B223KB8NNNC | C21122 | Assembler |
| D1 | 1 | SS34 | D_SMA | SS34 | C8678 | Assembler |
| D2 | 1 | SMAJ16A | D_SMA | SMAJ16A | C41376405 | Assembler |
| D3 | 1 | Yellow | LED_0603_1608Metric | NCD0603Y2 | C89811 | Assembler |
| D4 | 1 | SS34 | D_SMA | SS34 | C8678 | Assembler |
| D5 | 1 | Red | LED_0603_1608Metric | KT-0603R | C2286 | Assembler |
| D6 | 1 | BZT52C11 | D_SOD-123 | BZT52C11 | C19077409 | Assembler |
| D7 | 1 | BZT52C12 | D_SOD-123 | BZT52C12 | C19077410 | Assembler |
| D10 D11 D12 D13 D14 D15 D16 D17 D18 D19 D20 D21 | 12 | JNJ3838 850nm | LED_JNJ_3838_3P | JNJ-3838JID0113B90/42mil/845-860nm | C19185848 | Assembler |
| F1 | 1 | 0.5A hold | Fuse_1812_4532Metric | BSMD1812-050-30V | C883141 | Assembler |
| J1 | 1 | USB-C PD in | USB_C_Receptacle_GCT_USB4110 | USB4110-GF-A | C5143397 | Assembler |
| J2 | 1 | SuperMini left | PinSocket_1x08_P2.54mm_Vertical | - | C27438 | By hand |
| J3 | 1 | SuperMini right | PinSocket_1x08_P2.54mm_Vertical | - | C27438 | By hand |
| J4 | 1 | Camera A | JST_PH_S4B-PH-SM4-TB_1x04-1MP_P2.00mm_Horizontal | S4B-PH-SM4-TB(LF)(SN) | C265102 | Assembler |
| J5 | 1 | Camera B | JST_PH_S4B-PH-SM4-TB_1x04-1MP_P2.00mm_Horizontal | S4B-PH-SM4-TB(LF)(SN) | C265102 | Assembler |
| J6 | 1 | Mic module | PinHeader_1x03_P2.54mm_Vertical | - | C49257 | By hand |
| J7 | 1 | Optical gate | PinHeader_1x03_P2.54mm_Vertical | - | C49257 | By hand |
| J8 | 1 | Radar ADC | PinHeader_1x06_P2.54mm_Vertical | - | C492405 | By hand |
| J9 | 1 | Mic gain | PinHeader_1x03_P2.54mm_Vertical | - | C49257 | By hand |
| J10 | 1 | SAFE | PinHeader_1x03_P2.54mm_Vertical | - | C49257 | By hand |
| J11 | 1 | GPIO0 select | PinHeader_1x03_P2.54mm_Vertical | - | C49257 | By hand |
| J12 | 1 | Debug | PinHeader_1x06_P2.54mm_Vertical | - | C492405 | By hand |
| J13 | 1 | Sync | JST_PH_B4B-PH-K_1x04_P2.00mm_Vertical | B4B-PH-K-S(LF)(SN) | C131334 | By hand |
| JP1 | 1 | 0R | R_1206_3216Metric | 1206W4F0000T5E | C17888 | Assembler |
| JP2 | 1 | 0R | R_1206_3216Metric | 1206W4F0000T5E | C17888 | Assembler |
| JP3 | 1 | 0R | R_1206_3216Metric | 1206W4F0000T5E | C17888 | Assembler |
| JP4 | 1 | 0R | R_1206_3216Metric | 1206W4F0000T5E | C17888 | Assembler |
| JP5 | 1 | 0R | R_0603_1608Metric | 0603WAF0000T5E | C21189 | Assembler |
| JP6 | 1 | 0R | R_0603_1608Metric | 0603WAF0000T5E | C21189 | Assembler |
| JP7 | 1 | 0R | R_0603_1608Metric | - | - | Not installed |
| JP8 | 1 | 0R | R_0603_1608Metric | - | - | Not installed |
| JP9 | 1 | 0R | R_1206_3216Metric | 1206W4F0000T5E | C17888 | Assembler |
| JP10 | 1 | 0R | R_1206_3216Metric | 1206W4F0000T5E | C17888 | Assembler |
| MK1 | 1 | ZTS6117 | ZillTek_ZTS6117_2.75x1.85mm | ZTS6117 | C481300 | Assembler |
| Q1 | 1 | AOD4184A | TO-252-2 | AOD4184A | C99124 | Assembler |
| R1 R36 R51 R52 R75 R77 R80 R86 R90 R94 | 10 | 1k | R_0603_1608Metric | 0603WAF1001T5E | C21190 | Assembler |
| R2 R3 R98 | 3 | 68R 2W | R_2512_6332Metric | FRP2512F68R0TS | C7468384 | Assembler |
| R4 R33 R59 R60 R76 | 5 | 4.7k | R_0603_1608Metric | 0603WAF4701T5E | C23162 | Assembler |
| R5 | 1 | 0R | R_1206_3216Metric | 1206W4F0000T5E | C17888 | Assembler |
| R6 | 1 | 0R | R_0603_1608Metric | 0603WAF0000T5E | C21189 | Assembler |
| R7 | 1 | 56k 1% | R_0603_1608Metric | 0603WAF5602T5E | C23206 | Assembler |
| R10 R11 R12 R13 R14 R15 | 6 | 3R 2W | R_2512_6332Metric | MFCR2512F3R00Q9R | C42415570 | Assembler |
| R20 | 1 | 4.7R | R_0603_1608Metric | 0603WAF470KT5E | C23164 | Assembler |
| R21 | 1 | 2.2R | R_0603_1608Metric | 0603WAF220KT5E | C22939 | Assembler |
| R22 R31 R32 R34 R50 R54 R56 R58 R70 R73 R74 R81 R88 R92 R99 | 15 | 10k | R_0603_1608Metric | 0603WAF1002T5E | C25804 | Assembler |
| R23 | 1 | 10mR 1% | R_2512_6332Metric | HoJLR2512-3W-10mR-1% | C2903468 | Assembler |
| R24 | 1 | 10R | R_0805_2012Metric | - | - | Not installed |
| R30 R91 R95 R100 | 4 | 100R | R_0603_1608Metric | 0603WAF1000T5E | C22775 | Assembler |
| R35 | 1 | 30k | R_0603_1608Metric | 0603WAF3002T5E | C22984 | Assembler |
| R53 R55 R71 R72 R79 R82 R83 R89 R93 R96 R97 R103 | 12 | 100k | R_0603_1608Metric | 0603WAF1003T5E | C25803 | Assembler |
| R57 | 1 | 27k | R_0603_1608Metric | 0603WAF2702T5E | C22967 | Assembler |
| R84 | 1 | 24k | R_0603_1608Metric | 0603WAF2402T5E | C23352 | Assembler |
| R85 | 1 | 5.6k | R_0603_1608Metric | 0603WAF5601T5E | C23189 | Assembler |
| R87 | 1 | 47k | R_0603_1608Metric | 0603WAF4702T5E | C25819 | Assembler |
| R101 | 1 | 1k | R_1206_3216Metric | 1206W4F1001T5E | C4410 | Assembler |
| R102 | 1 | 1k | R_0603_1608Metric | 0603WAF1001T5E | C21190 | Assembler |
| R104 | 1 | 15k | R_0603_1608Metric | 0603WAF1502T5E | C22809 | Assembler |
| R105 | 1 | 4.7k | R_0603_1608Metric | - | - | Not installed |
| R106 | 1 | 4.7k | R_0603_1608Metric | - | - | Not installed |
| R107 | 1 | 470R | R_0603_1608Metric | 0603WAF4700T5E | C23179 | Assembler |
| R108 | 1 | 1k | R_0603_1608Metric | - | - | Not installed |
| R109 | 1 | 2k | R_0603_1608Metric | - | - | Not installed |
| R110 | 1 | 2k | R_0603_1608Metric | - | - | Not installed |
| R111 R112 | 2 | 10k | R_0603_1608Metric | - | - | Not installed |
| RV1 | 1 | 20k | Potentiometer_Bourns_TC33X_Vertical | TC33X-2-203E | C720648 | Assembler |
| U1 | 1 | UCC27511A | SOT-23-6 | UCC27511ADBVR | C2676982 | Assembler |
| U2 U5 | 2 | 74LVC1G123 | VSSOP-8_2.3x2mm_P0.5mm | SN74LVC1G123DCUR | C352969 | Assembler |
| U3 | 1 | 74LVC1G10 | SOT-23-6 | SN74LVC1G10DBVR | C403721 | Assembler |
| U4 | 1 | 74LVC1G02 | SOT-23-5 | SN74LVC1G02DBVR | C16360 | Assembler |
| U6 U7 U15 | 3 | 74AHCT1G125 | SOT-23-5 | SN74AHCT1G125DBVR | C7484 | Assembler |
| U8 U9 | 2 | LM393 | SOIC-8_3.9x4.9mm_P1.27mm | LM393DR2G | C7955 | Assembler |
| U10 | 1 | CH224A | ESSOP-10-1EP_3.9x4.9mm_P1mm_EP2.1x3.3mm | CH224A | C42459160 | Assembler |
| U11 | 1 | LMV321 | SOT-23-5 | LMV321IDBVR | C7972 | Assembler |
| U12 | 1 | MCP6022 | SOIC-8_3.9x4.9mm_P1.27mm | MCP6022T-I/SN | C57639 | Assembler |
| U13 | 1 | PCM1808 | TSSOP-14_4.4x5mm_P0.65mm | PCM1808PWR | C55513 | Assembler |
| U14 | 1 | 78M05 | TO-252-2 | L78M05ABDT-TR | C58069 | Assembler |
