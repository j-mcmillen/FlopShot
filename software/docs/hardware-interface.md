# FlopShot hardware interface for the software

Applies to: timing and strobe board, revision L, revision M, revision N and revision O. Revisions L, M and N have the same circuit and the same pins. Revision O keeps every pin of revision N and adds pins (section 3.1). All four have two camera trigger pins for cameras A and B, strobe signals with the opposite level, and no optical gate input. Do not use the pins of revision J or revision K.

## 1. About this document

This document gives the rules that the controller firmware must obey.
The rules come from the design of the timing and strobe board.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

[The hardware specifications](../../hardware/docs/specifications.md) are the source for the pins and the values.
If this document and the hardware specifications are different, the hardware specifications are correct.

## 2. Status

The controller firmware exists at version 0.13.0 (27 December 2026). The file [the firmware README](../firmware/README.md) gives its status. The strobe, the camera, the microphone and the radar functions operated on a board of revision N (26 to 29 December 2026).
A board of revision N exists. The owner uses it since 26 December 2026 with two cameras of the type 0C45:636D (issue #37). The firmware is for revision N.
Revision O is a design only (17 December 2026). No board of revision O exists. The firmware has no function for the new pins of revision O.
No person made a complete test of the rules in this document. The bench measurements of issues #37, #502, #503 and #506 examined some values. The owner told on 30 December 2026 that the test of the hardware limit of the flash time passed, with a longest pulse of 52 microseconds or less; the exact value is not recorded (issue #37). The radiation is not measured.

Ten independent reviewers examined revision M on 6 December 2026. Some rules in section 4 and section 5 come from that design review. They show "(design review of revision M)".
Three independent reviewers examined revision N on 6 December 2026. One rule in section 6 comes from that review.

Section 6 gives the values that come from the design review of revision F.
The reviewers took these values from datasheets. Examine them again before you use them.

## 3. Controller pins

The controller is an ESP32-S3 development board with the pin sequence of the ESP32-S3-DevKitC-1.
The module on the board is an ESP32-S3-WROOM-1 with 16 MB of flash memory and 8 MB of PSRAM. The bring-up firmware confirmed these two values on the owner's controller board on 6 December 2026.

| Pin | Signal | Direction | Function |
| --- | --- | --- | --- |
| GPIO4 | I2S_DIN | Input | Data from the radar converter. Revision O: DATA of the radar port RADAR 1 (J14), through 100 ohm (R40), with 100 kilohm to ground (R65) at the pin. |
| GPIO5 | I2S_BCLK | Output | Bit clock to the radar converter. Revision O: BCLK of RADAR 1, through 47 ohm (R43). |
| GPIO6 | I2S_WS | Output | Word clock to the radar converter. Revision O: WS of RADAR 1, through 47 ohm (R44). |
| GPIO7 | MCLK_MCU | Output | Master clock to the radar converter, 12.288 MHz. Revision O: MCLK of RADAR 1, through 47 ohm (R100; 100 ohm in revision N). |
| GPIO8 | FLASH_MCU | Output | Flash command. High commands a flash. |
| GPIO9 | ARM_MCU | Output | ARM. High lets the strobe flash. |
| GPIO10 | VBANK_SNS | Analog input | Bank voltage. ADC1 channel 9. |
| GPIO11 | FSIN_B_CMD | Output | Trigger to camera B. High starts an image. |
| GPIO12 | IO12 | Free | Debug header J12 pin 2 |
| GPIO13 | IO13 | Free | Debug header J12 pin 3 |
| GPIO14 | IO14 | Free | Debug header J12 pin 4 |
| GPIO15 | STB_A | Input | Strobe signal from camera A. Low while the shutter is open. |
| GPIO16 | STB_B | Input | Strobe signal from camera B. Low while the shutter is open. |
| GPIO17 | FSIN_A_CMD | Output | Trigger to camera A. High starts an image. |
| GPIO18 | MIC_TRIG_N | Input | Impact trigger from the microphone. Low when the sound is above the threshold. |

In revision O the pins above have the same function. In revision O the radar converter is not on the main board. It is on a daughterboard on the radar port RADAR 1 ([the radar expansion ports](../../hardware/docs/radar-expansion-header.md)). A K-LC2 daughterboard with a PCM1808 converter on RADAR 1 uses the same pins and the same I2S0 setup as the converter of revision N.

- Revision O with no radar daughterboard: set the firmware setting `radar_enable` to 0. Its default is 1. R65 holds GPIO4 low, so the converter data is zero, but the setting tells the firmware that no radar is present.
- Pinout of the two radar ports in revision O (J14, J15): 1 +15V_EXP, 2 GND, 3 GND, 4 +5V, 5 +3V3, 6 GND, 7 MCLK, 8 GND, 9 BCLK, 10 WS, 11 DATA, 12 GND, 13 SDA, 14 SCL.
- A firmware for a radar on RADAR 2 must ignore the radar data until the bank voltage shows the 15 V supply: +15V_EXP is approximately 4.5 V before the charger gives 15 V.
- K-LC2 daughterboard on RADAR 1: its converter (PCM1808) gets its digital supply from +3V3 of the port before its analog supply (+15V_EXP). After the 15 V supply is present, give the console command `radar restart` once: the clock halt resets the converter. See section 5.2.4 of [the radar expansion ports](../../hardware/docs/radar-expansion-header.md).

### 3.1 Pins that revision O adds

These pins have no connection in revision N. The present firmware does not use them. A firmware for revision O must obey the rules in the right column.

| Pin | Signal | Direction | Function in revision O | Rule |
| --- | --- | --- | --- | --- |
| GPIO3 | FSIN_C_CMD | Output | Trigger to camera C (optional section). High starts an image. | Strapping pin (JTAG source, used only with a burnt eFuse). R59 (100 kilohm) holds it low at reset. Keep it low when the camera is idle. |
| GPIO46 | FSIN_D_CMD | Output | Trigger to camera D (optional section). High starts an image. | Strapping pin (boot mode, with GPIO0). It must be low at reset for the download mode. R60 (100 kilohm) holds it low. Never drive it high before the firmware runs. |
| GPIO42 | STB_C | Input | Strobe signal from camera C. Low while the shutter is open. | Same rules as STB_A (section 5.2). The board has the pull-up. |
| GPIO41 | STB_D | Input | Strobe signal from camera D. Low while the shutter is open. | Same rules as STB_A. |
| GPIO47 | R2_MCLK_MCU | Output | Master clock of the radar port RADAR 2 (I2S1), through 47 ohm | |
| GPIO40 | R2_BCLK_MCU | Output | Bit clock of RADAR 2 (I2S1), through 47 ohm | |
| GPIO39 | R2_WS_MCU | Output | Word clock of RADAR 2 (I2S1), through 47 ohm | |
| GPIO21 | R2_DIN_MCU | Input | Data from RADAR 2 (I2S1), through 100 ohm, with 100 kilohm to ground (R66) | Always an input. |
| GPIO1 | I2C_SDA | Input and output, open drain | I2C data for the two radar ports. Pull-up 4.7 kilohm on the board (R61). | Clear the bus before the first use: nine clock pulses, then a stop condition. GPIO1 and GPIO2 have a low pulse at power-on. |
| GPIO2 | I2C_SCL | Output, open drain | I2C clock for the two radar ports. Pull-up 4.7 kilohm (R62). | As GPIO1. |

- GPIO3 is in the first output register, with GPIO17 and GPIO11. GPIO46 is in the second output register (GPIO32 and higher). One register write can thus set cameras A, B and C at the same time, but not camera D. This is a rule for a later firmware.
- A daughterboard on RADAR 2 needs I2S1. For four channels (K-LC7) the converter must use TDM mode on one data line with a frame of 128 BCLK periods or less (ESP-IDF limit for the ESP32-S3: 4 slots of 32 bits, 8 of 16 bits). The PCM186x (256-BCLK frame) does not fit. Two K-LC2/K-LC7 boards at the same time are not proven: [the radar expansion ports](../../hardware/docs/radar-expansion-header.md), section 8, gives the candidates and the bench test that the firmware issue must do first.
- I2C addresses of the optional identification memories of the daughterboards: 0x50 = K-LC2 board, 0x51 reserved for the K-LC7 board, 0x52 to 0x57 reserved (section 7.6 of [the radar expansion ports](../../hardware/docs/radar-expansion-header.md)). The present firmware does not read them.

Revisions L, M and N do not use these pins. Do not configure them as outputs on these revisions. Revision O uses some of them (section 3.1 and the right column).

| Pins | Why the board does not use them |
| --- | --- |
| GPIO0, GPIO45 | Strapping pins. They select the boot mode and the flash voltage at reset. |
| GPIO3, GPIO46 | Strapping pins. Not used in revisions L, M and N. Revision O uses them for the triggers of cameras C and D (section 3.1). |
| GPIO19, GPIO20 | USB data lines of the controller |
| GPIO35, GPIO36, GPIO37 | Connected to the PSRAM in the module |
| GPIO38, GPIO48 | One of them operates the RGB LED on the controller board. The pin is different between board versions (Espressif: GPIO48 on version 1.0, GPIO38 on version 1.1). The pin sheet of the seller shows the LED adjacent to GPIO47 and GPIO48. Revision O uses GPIO47 (section 3.1): if a controller board has its LED on GPIO47, the LED shows random colours while RADAR 2 operates. |
| GPIO43 (TX), GPIO44 (RX) | UART console through the second USB socket |
| GPIO1, GPIO2, GPIO21, GPIO39 to GPIO42, GPIO47 | Revisions L, M and N: free, no connection on the board. Revision O: section 3.1. |

## 4. Rules for the strobe

The hardware makes the flash signal from four signals:
the flash command, the 47 microsecond limit, ARM and the hold-off.

- Set ARM to high only when the flash command is low. If ARM goes high while the flash command is high, the strobe flashes one time.
- Set the flash command to high to start a flash. Set it to low to stop the flash.
- The hardware stops the flash after approximately 47 microseconds if the flash command stays high (revision O: 40.0 to 50.8 microseconds, calculated over all tolerances).
- The hardware ignores a flash command for approximately 300 microseconds after each flash (revision O: 299.9 to 381.5 microseconds, calculated).
- Keep a minimum of 400 microseconds between the end of one flash and the start of the subsequent flash.
- The firmware permits a flash time of 1 microsecond to 40 microseconds, a maximum of 16 flashes in one sequence, and a maximum sequence time of 500 milliseconds.
- Firmware 0.10.0 permits a maximum of 32 shot flashes in each interval of 500 milliseconds (rule R15, [the firmware README](../firmware/README.md), section "Strobe rules in the firmware"). This is sufficient for one sequence for the club and one sequence for the ball, 16 flashes each. The strobe module counts the flashes itself. A disarm or a new arm does not clear the count. A sequence that would break the rule gives no flash. The watch flashes and the calibration flashes have their own limits (rules R11 and R14) and do not count.
- Firmware 0.5.0 also gives watch flashes while it waits for a ball ([controller link](controller-link.md) section 8, rule R11). A watch flash is one flash of 1 microsecond to 40 microseconds for one watch frame. The firmware gives watch flashes only in a normal arm. The start of one watch flash to the start of the next is a minimum of 100 milliseconds (10 watch flashes per second at most). The rule of 400 microseconds also applies.
- Firmware 0.8.0 also gives calibration flashes for the session calibration ([controller link](controller-link.md) section 11, rule R14). One calibration frame has one sequence of 1 to 16 flashes. The firmware gives them only in a normal arm. The start of one sequence to the start of the next is a minimum of 250 milliseconds. A maximum of 16 sequences is permitted in each 60 seconds.
- ARM has a time limit: 30 seconds as standard, 600 seconds as a maximum. Then the firmware sets ARM to low.
- In a normal arm session, the firmware can extend the time limit (firmware 0.4.0, [controller link](controller-link.md) section 7.4). Each extension sets a new end time of 1 second to 600 seconds from the extension. An automatic extension is permitted only if 1 second or more remains to `auto_limit_s` after the last extension by the user (3600 seconds as standard). The end time of an automatic extension is never later than `auto_limit_s` after the last user extension. A bench arm has no extension. An extension never sets ARM to high.
- Set ARM to low when the system does not wait for a shot. ARM stays high between two shots of one session, for the lock-out time (a maximum of 5 seconds).
- A shunt on J10 pins 1-2 (SAFE) holds ARM low. The firmware cannot change this.
- A resistor holds ARM low during reset. Do not use a pull-up on GPIO9.
- Set the flash command to low before each change of ARM to high. This is the same rule as the first rule. Two reviewers found that an incorrect sequence gives one flash (design review of revision M).
- Measure the bank voltage before you set ARM to high. Set ARM to high only if the bank voltage is between 13.0 V and 15.8 V (design review of revision M). Section 4.1 gives the one exception: bench arm. Above 15.8 V the flash current can be more than the maximum of the emitters.
- Do not give flashes continuously. Give only the flashes that one shot needs, the watch flashes of rule R11 (10 per second at most) and the calibration flashes of rule R14. Flashes without a stop at the maximum rate give almost the same radiation as a switch that stays on. Watch flashes at 10 per second give approximately 3 % of the radiation of a switch that stays on ([the safety document](../../docs/safety.md), section 2.3).
- Revision N has a red lamp ("IR ON") that comes on while the emitters have current. The firmware cannot read this lamp. Use the bank voltage.
- Monitor the bank voltage while ARM is high and no flash is in progress. If the bank voltage is less than 12 V for more than 1 second, a failure possibly keeps the emitters on. Set ARM to low. Tell the user to disconnect the USB-C power supply and to keep away from the emitters (design review of revision M).
- The firmware cannot stop the emitters if the switch has a short circuit. Only the removal of the USB-C power supply stops them.

**WARNING: IF A FAILURE KEEPS THE EMITTERS ON, THE RADIATION CAN BE DANGEROUS TO THE EYES AT A DISTANCE OF LESS THAN 77 MM. THE FIRMWARE MUST REPORT A LOW BANK VOLTAGE TO THE USER IMMEDIATELY.**

### 4.1 Bench arm

The procedures for the first power need ARM high when the bank voltage is less than 13.0 V.
Examples are the check of the flash limiter with no USB-C power supply, and the first flashes at 6 V.
The firmware has a second arm function for these procedures. Its name is bench arm.

- Bench arm is a different command from the normal arm. The operator must select it each time.
- Bench arm is permitted at a bank voltage of 15.8 V or less. Above 15.8 V, no arm function is permitted.
- When bench arm starts, the firmware tells the operator that the lower limit of 13.0 V is not applicable.
- The firmware records the bank voltage when bench arm starts.
- If the recorded voltage is 2.0 V or more, the firmware monitors the bank voltage while ARM is high and no flash is in progress. If the bank voltage is less than the recorded voltage by more than 1.0 V or by more than 15 % (use the larger value) for more than 1 second, a failure possibly keeps the emitters on. The firmware sets ARM to low. It tells the user to disconnect the power supply and to keep away from the emitters.
- If the recorded voltage is less than 2.0 V, the bank is empty and the strobe cannot flash. The firmware does not monitor a decrease of the voltage.
- If the bank voltage is more than 15.8 V at any time, the firmware sets ARM to low.
- If you connect a power supply or change its voltage, set ARM to low first. Then start bench arm again. The firmware then records the new voltage.
- The time limit and all the other rules of section 4 are applicable.
- The test that holds the flash command high for 1 millisecond is permitted only in bench arm, and only if the recorded bank voltage is less than 2.0 V.

The reason for the rule of 1.0 V or 15 %: with a power supply of 12 V to 15 V, a switch that stays on decreases the bank voltage to approximately 6 V. With a power supply of 6 V, the current through a switch that stays on is very small.
No person measured these values on a board.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. KEEP THE SHUNT ON J10 PINS 1-2 UNTIL THE FIRMWARE IS CORRECT.**

## 5. Rules for the other signals

### 5.1 Microphone trigger (GPIO18)

- The comparator has no hysteresis. The signal can change many times for one impact.
- Use the first change to low. Then ignore the pin until the shot is complete.
- Ignore the pin during each flash and for a short time after it. Ignore it for some seconds after power-on. A flash can cause a false trigger: the microphone can sense the light, and the flash current moves the ground voltage (design review of revision M). Measure this on the first board.
- GPIO18 must always be an input. Do not configure it as an output. Revision N has a 470 ohm resistor (R41) between the comparator and this pin as a protection.
- The microphone gets the sound after a delay. Sound moves 343 metres in one second.
- The firmware sends the time of the first edge without a correction. The computer software subtracts the sound delay, because it has the distance between the ball and the microphone.
- With a start from the radar, the sound of the impact can come during a flash or in the 1.5 milliseconds after it. With the setting `mic_blank` 1, the firmware ignores the pin near each flash. The time of the microphone in the record is then late, or the record has no time. With `mic_blank` 0 (the default from firmware 0.6.1), the firmware does not ignore the pin. Measure on the first board if a flash causes false edges. If it does not, decrease this time.
- Firmware 0.6.0 ignores the pin only near each flash of a shot: from 20 microseconds before the planned start of each flash to 200 microseconds plus the flash width plus the setting `mic_blank_after_us` after it. Between the flashes, the firmware accepts the edges. The default of `mic_blank_after_us` is 1500 microseconds. Firmware 0.6.1 has the setting `mic_blank`: its default is 0, and then the firmware does not ignore the pin (owner decision of 12 December 2026: measure on the first board if a flash disturbs the microphone; controller link, section 9.5). With `mic_blank` 1 the rule above applies, and the default of `mic_blank_after_us` is 0. The shot record shows the first ignored edge (`mic_blank_us`). Thus the computer knows when the time of the microphone is possibly late. The [controller link document](controller-link.md), section 9, gives the rules. These values are first values. No person measured them.

### 5.2 Cameras (GPIO17, GPIO11, GPIO15, GPIO16)

- GPIO17 is the trigger of camera A. GPIO11 is the trigger of camera B.
- Each pin supplies the current for the LED of an optocoupler in the camera. The current is approximately 9 mA.
- Set the drive strength of GPIO17 and GPIO11 to the maximum. One of the two pins has half the drive strength after reset (design review of revision M).
- The camera makes an image when its trigger pin goes from low to high.
- To trigger the two cameras at the same time, set the two pins with one write to the output register.
- Keep the two pins low when the cameras are idle.
- The camera uses the external trigger only in its trigger mode. The software on the computer sets this mode with the flag (Auto or Manual) of the UVC control "Focus". The meaning of the flag depends on the camera model (host software, `flopshot/cameras/models.py`): for the U20CAM-9281M (USB 32E4:9281) the trigger mode is Focus Manual (camera datasheet, section 3.1); for the 0C45:636D cameras it is Focus Auto (measured on 11 December 2026: Focus Auto stops the frames; on 27 December 2026 a trigger signal gave one picture, issue #502).
- Set the exposure of the camera manually. It must contain all the flashes of a shot: `flash_delay_us` + (`flash_count` - 1) x `flash_period_us` + `flash_width_us` or more, plus a margin for the delay of the first flash (estimate 20 us to 100 us). With the defaults of firmware 0.6.1 (8 flashes, 1750 us apart, 12 us, `flash_delay_us` 200 us) this is 12 462 us or more ([the controller link](controller-link.md), section 9.5).
- The delay between the trigger and the exposure was measured on 27 December 2026 with the 0C45:636D cameras (issue #502). One trigger opens the shutter three times: 0.79, 9.08 and 17.37 milliseconds after the trigger (1280 x 800, approximately 120 frames each second). The camera sends one picture, from the second opening. For this reason, the owner selected the stream mode. The delay of the U20CAM-9281M with USB 32E4:9281 is not measured.
- GPIO15 and GPIO16 are the strobe signals of camera A and camera B. Each signal is low while the shutter of that camera is open.
- The signal is high when the shutter is closed and when no camera is connected. The board has the pull-up resistors. Do not use the internal pull-up or pull-down of the pins.
- No person measured the level of the strobe signal with an oscilloscope. The firmware has the setting `shutter_open_level` for it (default 0). With real cameras, the times of the changes are correct, but the firmware sometimes records the wrong direction (issue #503).
- Use the change from high to low as the time when the shutter opens. This change is fast (a few microseconds).
- The change from low to high comes late when the shutter closes (some tens of microseconds). Do not use it for accurate timing.
- The strobe signal does not start a flash. The firmware gives the flash command while the two signals are low.
- The firmware has the setting `camera_sync delay`. With this setting, the firmware gives the flashes after a fixed time and does not use the two signals. Use it only for tests with no camera and for cameras in the stream mode (issue #502). Do not use it for cameras in the trigger mode. The firmware cannot do the check of the next item with this setting ([the controller link](controller-link.md), section 13.3).
- After each shot, make sure that all flashes were between the high-to-low change and the low-to-high change of the two cameras.

### 5.3 Bank voltage (GPIO10)

- GPIO10 measures the bank voltage. The voltage at the pin is 0.130 times the bank voltage.
- A bank voltage of 15 V gives 1.95 V at the pin.
- Section 4 gives the limits of the bank voltage for ARM.
- Write a test function that measures the bank voltage immediately before one flash and 5 milliseconds after it, and reports the difference. The owner uses this value to estimate the flash current, because no oscilloscope is available. One flash of 15 A decreases the bank voltage by approximately 0.32 V (calculated).
- Measured on 27 December 2026 (revision N, bank at 14.8 V, issue #506): one flash of 40 microseconds decreased the bank voltage by 285 mV, one of 12 microseconds by 115 mV and one of 5 microseconds by 54 mV. The calculation gives 279 mV, 85 mV and 35 mV for 5 milliseconds after the flash ([the safety document](../../docs/safety.md), section 2.6).
- Many flashes that are near together decrease the bank voltage below 13.0 V: the bank charges slowly between them. 32 flashes of 40 microseconds, 1750 microseconds apart, decrease it from 14.8 V to approximately 10.3 V (calculated). A normal arm is then refused until the bank is above 13.0 V again (approximately 0.1 second). The low-voltage fault needs less than 12 V for more than 1 second, thus one shot does not cause it.
- Use the mean of many ADC samples for each of the two values. The filter at GPIO10 has a time constant of 1.3 milliseconds. The bank charges again with a time constant of approximately 70 milliseconds.
- Write a test function that holds the flash command high for 1 millisecond. The owner uses it to make sure that the hardware stops the flash. This function is permitted only in bench arm with an empty bank (section 4.1).

### 5.4 Pins at power-on

- The data from Espressif shows a short low level on GPIO1 to GPIO17 at power-on. This does not start a flash.
- The same data shows a short high level on GPIO18 at power-on. For this reason, GPIO18 is an input on this board.
- The flash command, ARM and the two camera triggers are on pins that can only go low at power-on.
- Use the USB sockets of the controller board to load the firmware and for the console.

## 6. Rules for the radar converter

Revisions L, M and N have the radar converter (PCM1808) on the board. In revision O the radar circuit is on a daughterboard. A K-LC2 daughterboard with a PCM1808 on RADAR 1 uses the same pins and the same rules. The rules about the antenna distance and the radar supply then apply to the daughterboard.

These values come from the design review of revision F.

- The controller is the I2S master. It receives data only.
- The converter needs a master clock of 256 times the sample rate. For 48 kHz, the master clock is 12.288 MHz.
- The ESP32-S3 can make 12.288 MHz from its 160 MHz clock. The divider is 13 + 1/48.
- Use 32-bit slots. The bit clock is then the master clock divided by 4.
- Start the bit clock and the word clock immediately after the master clock.
- The first data is correct approximately 187 milliseconds after the clocks start.
- The converter adds a filter delay of approximately 363 microseconds. Subtract it from the time of the radar data.
- Start the clocks again after the radar supply changes. The radar supply comes from the USB-C power input.
- Channel Q is the left channel. Channel I is the right channel. This is the same as revision J.

These rules come from the design review of revision M:

- GPIO4 must always be an input. The data output of the converter connects to this pin through 100 ohm (R40, revision N and revision O).
- The 100 ohm resistor is not a full protection. If the firmware makes GPIO4 an output, the current is 13 mA to 23 mA. The limit of the converter is 10 mA (design review of revision N).
- Ignore the radar data from the start of each flash to approximately 1.5 milliseconds after the flash. The flash current can cause a false signal. Measured on the board of revision N: the signal is disturbed for approximately 0.25 ms (issue #516), thus the analysis on the computer ignores only 0.3 ms ([vision design](vision-design.md), section 8.10). The club detection in the firmware ignores this data. The record for the computer contains all the data and the time of each flash. The computer software must ignore the data near each flash.
- Ignore the radar data for some seconds after power-on.
- Keep the radio of the controller off (Wi-Fi and Bluetooth) while the radar operates. The antenna of the controller is approximately 10 mm from the radar module. Use the USB connection for the data.
- The radar does not measure the speed of the club directly, because the club moves across the beam. The frequency of the signal changes during the swing. Calculate the speed from a fit to this change of frequency, not from the largest value in a spectrum.

## 7. Items that are open

- The controller board has two versions with the same pin sequence. Read the label adjacent to each USB socket.
- The owner's controller board has no labels at the USB sockets. On that board, with the two sockets toward you, the left socket is the USB port of the ESP32-S3 (Windows shows "USB JTAG/serial debug unit"). The right socket is the UART port. The owner found this on 6 December 2026.
  - Version with a CH343P bridge: the USB port of the ESP32-S3 is the socket on the side of GPIO14. On revision N this is the lower of the two sockets on the right edge of the board. On revision O (second layout) it is the upper of the two sockets on the left edge. The other socket is the UART port.
  - Version with a CP2102 bridge: the two sockets are in the opposite positions.
- The pin sequence in section 3 agrees with the pin sheet of the seller. Before you install a controller board on the timing and strobe board, read its pin labels again.
- Measure the camera trigger delay of each new camera model. Section 5.2 gives the values of the 0C45:636D cameras.
- Measure the false signals that a flash causes in the microphone trigger and in the radar data. Then set the times in section 5.1 and section 6. For the microphone: if a flash causes false edges, set the firmware setting `mic_blank` to 1 (firmware 0.6.1) and set `mic_blank_after_us` (firmware 0.6.0). Also measure the time from the command to the start of the first flash of a shot (the firmware uses a margin of 200 microseconds).
- Find why the firmware sometimes records the wrong direction of a change of the camera strobe signal (issue #503).
- The messages between the controller firmware and the computer software are in [the controller link document](controller-link.md) (protocol version 9 with firmware 0.13.0). The capture app in `software/host` uses them. The tests of the app use the simulated controller only. The link check tool of the app ran on 12 December 2026 with the controller board alone and firmware 0.6.0 (the controller link document, section 1). The owner operated the app with a board of revision N on 29 December 2026 and recorded 13 real chip shots (firmware 0.13.0, issue #546).
