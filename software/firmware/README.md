# Controller firmware

This folder contains the firmware of the ESP32-S3 controller board.
It is an ESP-IDF project. The ESP-IDF version is 5.5.

Read [the hardware interface document](../docs/hardware-interface.md) before you change the firmware.

## Status

The firmware is version 0.2.0. It operates the strobe. It does not operate the cameras or the radar.

**Nobody has run this version on hardware.** The build has no errors and no warnings. No person did a test of the strobe functions on a board.

- It sets the flash command (GPIO8) and ARM (GPIO9) to low before all other work.
- It reports the chip, the flash size, the PSRAM size and the reset reason.
- It gives a console on the USB port of the ESP32-S3.
- It arms the strobe, gives flashes, and monitors the bank voltage while ARM is high.
- It has the hold test and the flash test for the first power procedure.
- It has a loop-back self test for a controller board without the timing and strobe board.

The owner loaded the bring-up build (0.1.0) on the controller board on 6 December 2026. The command `info` reported an ESP32-S3 (revision 0.2), 16 MB of flash and 8 MB of octal PSRAM. This is the N16R8 module that the board design assumes.

## Console commands

| Command | Function |
| --- | --- |
| `info` | Reports the controller board and the firmware |
| `pins` | Shows the level of each board pin |
| `bank` | Measures the bank voltage pin (GPIO10). The value has no meaning without the timing and strobe board. |
| `arm [seconds]` | Normal arm. The bank voltage must be from 13.0 V to 15.8 V. The default time is 30 s. The maximum time is 600 s. |
| `arm bench [seconds]` | Bench arm, for the first power procedure. The bank voltage must be 15.8 V or less. The lower limit of 13.0 V is not applicable. |
| `disarm` | Sets the flash command to low, then ARM to low |
| `flash [count] [width_us] [period_us]` | Gives flashes. The defaults are 1 flash, 12 us and 1000 us. The maximum is 16 flashes, 40 us and 100000 us. The sequence, (count - 1) x period + width, must be 500000 us (500 ms) or less. |
| `hold` | Holds the flash command high for 1 ms, one time. Only in bench arm with an empty bank (less than 2.0 V). |
| `flashtest [width_us]` | Measures the bank voltage before one flash and 5 ms after it. The default width is 40 us. |
| `selftest [count] [width_us] [period_us]` | Loop-back test from GPIO8 to GPIO12. Only when the strobe is disarmed. The defaults are 4 pulses, 12 us and 1000 us. The limits are the same as for `flash`. |
| `status` | Shows the state, the arm mode, the seconds that remain, the bank voltage, the number of flashes and the last fault |
| `help` | Shows the commands |

If the firmware refuses a command, it shows the reason.

### Self test

1. Connect GPIO8 to GPIO12 with a jumper wire.
2. If the timing and strobe board is attached, install the shunt on J10 pins 1-2 (SAFE) before you do the self test.
3. Do the command `selftest`.
4. Read the result. Each pulse must agree with the command within 1 us.

If no pulse arrives, the jumper is probably missing.

### Tests on a controller board without the timing and strobe board

On a controller board without the timing and strobe board, GPIO10 has no connection. Thus the bank voltage that the firmware reads has no meaning.

- A reading above 15.8 V can cause the firmware to refuse an arm. It can also cause a disarm.
- In bench arm, the reading can cause a low-voltage fault. The firmware then refuses all arm commands until you restart the controller.
- The firmware refuses the hold test if the reading is 2.0 V or more.

Before you do these tests, connect GPIO10 to a GND pin with a jumper wire. The firmware then reads an empty bank.

## Strobe rules in the firmware

The file `main/strobe.c` enforces these rules. The specification is [the hardware interface document](../docs/hardware-interface.md), sections 4, 4.1 and 5.3.

- R1. ARM goes high only while the flash command is low. The firmware reads the flash command before it sets ARM to high.
- R2. A flash is from 1 us to 40 us. Only the hold test is longer (1 ms).
- R3. The time from the end of one flash to the start of the next flash is a minimum of 400 us.
- R4. The firmware gives flashes only when the strobe is armed. One sequence has a maximum of 16 flashes and a maximum length of 500 ms.
- R5. Each arm has a time limit (30 s default, 600 s maximum). Then the firmware disarms. The command `disarm` always operates.
- R6. Normal arm needs a bank voltage from 13.0 V to 15.8 V. Above 15.8 V, no arm is permitted.
- R7. Bench arm is a different command. It permits a bank voltage up to 15.8 V. The firmware records the bank voltage at the start.
- R8. While the strobe is armed, the firmware monitors the bank voltage. It disarms above 15.8 V. It disarms and gives a warning if the bank voltage stays low for more than 1 s.
- R9. After each error, at a software restart and at start-up, the flash command goes low and then ARM goes low.
- R10. The flash command is high only during a commanded pulse. This is also true when the pulse generator starts.

If the firmware finds a low bank voltage for more than 1 s, a failure possibly keeps the emitters on. Disconnect the power supply immediately. Keep away from the emitters. Restart the controller before you arm again.

## Known limits

- Nobody has run this version on hardware.
- After a panic or a watchdog reset, the shutdown handler does not operate. The pins keep their levels until the reset is complete. After the reset, the resistors on the board hold ARM low.
- The monitor can report a fault late. The maximum delay is the length of a running sequence (0.5 s maximum) plus 50 ms.
- The time of the first flash that the firmware records is late by the interrupt latency.

## Build

1. Install ESP-IDF 5.5 for the ESP32-S3.
2. Go to this folder.
3. Do the command `idf.py set-target esp32s3`.
4. Do the command `idf.py build`.
5. Do the command `idf.py merge-bin -o flopshot-0.2.0-esp32s3.bin`. This makes one file in the folder `build/`.

## Load the firmware without ESP-IDF

1. Connect the USB port of the ESP32-S3 to the computer. On the owner's controller board, this is the left socket when the two sockets point to you. Windows shows it as "USB JTAG/serial debug unit".
2. Open https://espressif.github.io/esptool-js/ in Chrome or Edge.
3. Connect to the serial port of the board.
4. Set the flash address to `0x0`. Select the merged file. Start the programming.
5. Push the reset button of the board.
6. Open the console of the same page, or a serial terminal program. Push the Enter key. Do the command `info`.

If the page cannot connect: hold the BOOT button, push and release the RESET button, then release the BOOT button. Then connect again.

## Files

| File | Contents |
| --- | --- |
| `main/board.h`, `main/board.c` | Pins of the timing and strobe board, safe condition of the pins, bank voltage measurement |
| `main/strobe.h`, `main/strobe.c` | Strobe control: arm, flashes, monitor, hold test, flash test, self test |
| `main/strobe_logic.h`, `main/strobe_logic.c` | Parameter checks, arm decision and pulse sequence. These functions do not use the hardware. |
| `main/main.c` | Report and console |
| `sdkconfig.defaults` | Settings of the project |

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../../docs/safety.md) BEFORE YOU OPERATE FIRMWARE THAT CONTROLS THE STROBE.**
