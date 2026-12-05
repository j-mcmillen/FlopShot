# FlopShot hardware interface for the software

Applies to: timing and strobe board, revision J. Revision J has the same pins as revision G and revision H. The radar channels changed: see the radar section.

## 1. About this document

This document gives the rules that the controller firmware must obey.
The rules come from the design of the timing and strobe board.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

[The hardware specifications](../../hardware/docs/specifications.md) are the source for the pins and the values.
If this document and the hardware specifications are different, the hardware specifications are correct.

## 2. Status

No firmware exists at this time.
No board exists at this time.
No person made a test of the rules in this document.

Section 6 gives the values that come from the design review of revision F.
The reviewers took these values from datasheets. Examine them again before you use them.

## 3. Controller pins

The controller is an ESP32-C3 SuperMini.

| Pin | Signal | Direction | Function |
| --- | --- | --- | --- |
| GPIO0 | GPIO0 | Input | Optical gate (digital) or bank voltage (analog). The shunt on J11 selects the function. |
| GPIO1 | I2S_WS | Output | Word clock to the radar converter |
| GPIO2 | MCLK_MCU | Output | Master clock to the radar converter, 12.288 MHz |
| GPIO3 | MIC_TRIG_N | Input | Impact trigger from the microphone. Low when the sound is above the threshold. |
| GPIO4 | FLASH_MCU | Output | Flash command. High commands a flash. |
| GPIO5 | FSIN_CMD | Output | Trigger command to the two cameras |
| GPIO6 | STB_A | Input | Strobe signal from camera A. High when the camera signal is above 0.9 V. |
| GPIO7 | STB_B | Input | Strobe signal from camera B. High when the camera signal is above 0.9 V. |
| GPIO8 | IO8 | Free | Debug header J12 pin 3 |
| GPIO9 | IO9 | Free | Debug header J12 pin 4 |
| GPIO10 | ARM_MCU | Output | ARM. High lets the strobe flash. |
| GPIO20 | I2S_DIN | Input | Data from the radar converter |
| GPIO21 | I2S_BCLK | Output | Bit clock to the radar converter |

## 4. Rules for the strobe

The hardware makes the flash signal from four signals:
the flash command, the 47 microsecond limit, ARM and the hold-off.

- Set ARM to high only when the flash command is low. If ARM goes high while the flash command is high, the strobe flashes one time.
- Set the flash command to high to start a flash. Set it to low to stop the flash.
- The hardware stops the flash after approximately 47 microseconds if the flash command stays high.
- The hardware ignores a flash command for approximately 300 microseconds after each flash.
- Keep a minimum of 400 microseconds between the end of one flash and the start of the subsequent flash.
- Set ARM to low when the system does not wait for a shot.
- A shunt on J10 pins 1-2 (SAFE) holds ARM low. The firmware cannot change this.
- A resistor holds ARM low during reset. Do not use a pull-up on GPIO10.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. KEEP THE SHUNT ON J10 PINS 1-2 UNTIL THE FIRMWARE IS CORRECT.**

## 5. Rules for the other signals

### 5.1 Microphone trigger (GPIO3)

- The comparator has no hysteresis. The signal can change many times for one impact.
- Use the first change to low. Then ignore the pin until the shot is complete.
- The microphone gets the sound after a delay. Sound moves 343 metres in one second.
- Subtract this delay when you calculate the time of the impact.

### 5.2 Cameras (GPIO5, GPIO6, GPIO7)

- GPIO5 gives the trigger command to the two cameras at the same time.
- The trigger output to the camera has the same level as GPIO5, at 5 V logic.
- The delay between the trigger and the exposure of the camera is not known at this time.
- The polarity of the camera strobe output is not known at this time.
- Measure these two items on the first board before you write the camera timing.

### 5.3 GPIO0

- With the shunt on J11 pins 1-2, GPIO0 is the optical gate input. A 10 kilohm resistor pulls the signal up to 3.3 V.
- With the shunt on J11 pins 2-3, GPIO0 measures the bank voltage. The voltage at the pin is 0.130 times the bank voltage.
- A bank voltage of 15 V gives 1.95 V at the pin.

### 5.4 Pins with a function at reset

- GPIO2 must be high at reset. A resistor on the board pulls it up.
- GPIO8 and GPIO9 are strapping pins of the ESP32-C3. Be careful when you connect a device to J12.
- GPIO20 and GPIO21 are the default UART pins of the ESP32-C3. The board uses them for the radar converter.
- Use the USB port of the SuperMini for the console. Do not use the UART.

## 6. Rules for the radar converter

These values come from the design review of revision F.

- The controller is the I2S master. It receives data only.
- The converter needs a master clock of 256 times the sample rate. For 48 kHz, the master clock is 12.288 MHz.
- The ESP32-C3 can make 12.288 MHz from its 160 MHz clock. The divider is 13 + 1/48.
- Use 32-bit slots. The bit clock is then the master clock divided by 4.
- Start the bit clock and the word clock immediately after the master clock.
- The first data is correct approximately 187 milliseconds after the clocks start.
- The converter adds a filter delay of approximately 363 microseconds. Subtract it from the time of the radar data.
- Start the clocks again after the radar supply changes. The radar supply comes from the USB-C power input.
- Channel Q is the left channel. Channel I is the right channel. This is different from revision H and before.

## 7. Items that are open

- Make sure that you can load firmware through USB when JP6 is installed. The converter is connected to the UART receive pin.
- Measure the camera trigger delay and the camera strobe signal.
- Define the messages between the controller firmware and the computer software.
