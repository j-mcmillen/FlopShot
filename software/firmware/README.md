# Controller firmware

This folder contains the firmware of the ESP32-S3 controller board.
It is an ESP-IDF project. The ESP-IDF version is 5.5.

Read [the hardware interface document](../docs/hardware-interface.md) before you change the firmware.

## Status

The firmware is a bring-up build (version 0.1.0).
It does not operate the strobe, the cameras or the radar.

- It sets the flash command (GPIO8) and ARM (GPIO9) to low before all other work. This build cannot command a flash.
- It reports the chip, the flash size, the PSRAM size and the reset reason.
- It gives a console on the USB port of the ESP32-S3.

The owner loaded this build on the controller board on 6 December 2026. The command `info` reported an ESP32-S3 (revision 0.2), 16 MB of flash and 8 MB of octal PSRAM. This is the N16R8 module that the board design assumes.

## Console commands

| Command | Function |
| --- | --- |
| `info` | Reports the controller board and the firmware |
| `pins` | Shows the level of each board pin |
| `bank` | Measures the bank voltage pin (GPIO10). The value has no meaning without the timing and strobe board. |
| `help` | Shows the commands |

## Build

1. Install ESP-IDF 5.5 for the ESP32-S3.
2. Go to this folder.
3. Do the command `idf.py set-target esp32s3`.
4. Do the command `idf.py build`.
5. Do the command `idf.py merge-bin -o flopshot-bringup-0.1.0-esp32s3.bin`. This makes one file in the folder `build/`.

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
| `main/main.c` | Report and console |
| `sdkconfig.defaults` | Settings of the project |

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../../docs/safety.md) BEFORE YOU OPERATE FIRMWARE THAT CONTROLS THE STROBE.**
