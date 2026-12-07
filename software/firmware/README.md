# Controller firmware

This folder contains the firmware of the ESP32-S3 controller board.
It is an ESP-IDF project. The ESP-IDF version is 5.5.

Read [the hardware interface document](../docs/hardware-interface.md) before you change the firmware.

## Status

The firmware is version 0.3.0. It operates the strobe, the cameras, the microphone trigger and the radar for one shot. It sends the record of each shot to the computer.

**Nobody has run this version on hardware.** The build has no errors and no warnings. No person did a test of the strobe functions, the camera functions, the radar or the link on a board.

- It sets the flash command (GPIO8) and ARM (GPIO9) to low before all other work.
- It reports the chip, the flash size, the PSRAM size and the reset reason.
- It gives a console on the USB port of the ESP32-S3.
- It arms the strobe, gives flashes, and monitors the bank voltage while ARM is high.
- It has the hold test and the flash test for the first power procedure.
- It has a loop-back self test for a controller board without the timing and strobe board.
- It runs the shot sequence: trigger, cameras, flashes, record (section "The shot sequence").
- It receives the radar data continuously and keeps the last 3 seconds in the PSRAM.
- It sends machine records to the computer on the console port. [The controller link document](../docs/controller-link.md) gives the records.
- It does not start Wi-Fi or Bluetooth.

The radar detection (version 0) is a **placeholder**. It finds more signal power than usual. It does not find a club. Do not use it to decide that the club detection operates.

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
| `ready [seconds]` | Normal arm, then the sequencer waits for a trigger. The default time is 30 s. The maximum time is 600 s. |
| `ready bench [seconds]` | Bench arm, then the sequencer waits for a trigger. The rules of `arm bench` are applicable. |
| `stop` | Sets the flash command to low, then ARM to low. The sequencer goes to IDLE. This command always operates. |
| `trig` | Manual trigger. Only in READY. |
| `shot` | Shows the state of the sequencer and the last shot record |
| `radar` | Shows the radar statistics and the microphone statistics |
| `radar restart` | Stops the radar clocks for 20 ms and starts them again. Do this after the radar supply changes. |
| `set <name> <value>` | Changes one setting. The section "Settings" gives the names. |
| `get [name]` | Shows the settings, or one setting, with the range |
| `help` | Shows the commands |

If the firmware refuses a command, it shows the reason.

While the sequencer is not IDLE, the firmware refuses `arm`, `flash`, `hold`, `flashtest` and `selftest`. Type `stop` first. The command `disarm` always operates. After `disarm`, the sequencer goes to IDLE in less than 50 ms.

The command `info` also sends the `hello` record to the computer.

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

Version 0.3.0 adds two functions to the strobe module: `strobe_is_armed()` and `strobe_last_sequence()`. They only read the state. They take the mutex. The monitor also sends each fault to the computer as a `fault` record. No other file writes or configures GPIO8 or GPIO9.

If the firmware finds a low bank voltage for more than 1 s, a failure possibly keeps the emitters on. Disconnect the power supply immediately. Keep away from the emitters. Restart the controller before you arm again.

## Settings

The settings are not kept after a restart. After each start-up the default values apply.
A changed setting applies from the next shot. A change of a radar setting or a microphone setting applies in READY within 50 ms.

Values with "first value" are estimates. Measure them on the first board, then change them.

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `flash_count` | 3 | 1 to 16 | - | Flashes for each shot |
| `flash_width_us` | 12 | 1 to 40 | us | Time of each flash |
| `flash_period_us` | 1500 | 401 to 100000 | us | Start of one flash to the start of the next flash. It must be the width plus 400 us or more. (count - 1) x period + width must be 500000 us or less. |
| `flash_delay_us` | 200 (first value) | 0 to 20000 | us | From "the two shutters are open" to the first flash (`camera_sync strobe`) |
| `camera_sync` | `strobe` | `strobe` or `delay` | - | `strobe`: wait for the shutter signals. `delay`: wait `camera_delay_us` after the camera trigger. Do not wait for the shutter signals. |
| `camera_delay_us` | 2000 (first value) | 0 to 100000 | us | From the camera trigger to the first flash (`camera_sync delay`) |
| `shutter_timeout_us` | 20000 (first value) | 1000 to 500000 | us | Maximum wait for the two shutters, from the camera trigger |
| `shutter_open_level` | 0 | 0 or 1 | - | Level of GPIO15 and GPIO16 while the shutter is open. Nobody measured it. |
| `trigger_high_us` | 1000 (first value) | 10 to 100000 | us | Time that the camera trigger pins stay high |
| `radar_enable` | 1 | 0 or 1 | - | 1: a radar detection starts a shot |
| `radar_threshold` | 6.0 (first value) | 1.5 to 1000.0 | - | Block power divided by the noise floor |
| `radar_blocks` | 3 (first value) | 1 to 40 | - | Consecutive 5 ms blocks above the threshold |
| `mic_enable` | 1 | 0 or 1 | - | 1: the microphone starts a shot |
| `mic_wait_ms` | 50 (first value) | 0 to 1000 | ms | After a radar start: maximum wait for the microphone |
| `radar_pre_ms` | 50 | 0 to 500 | ms | Radar data before the trigger |
| `radar_post_ms` | 100 | 0 to 1000 | ms | Radar data after the trigger |
| `lockout_ms` | 500 (first value) | 0 to 5000 | ms | After a shot, the firmware ignores the triggers for this time |

The strobe module checks the flash values again before each flash. The settings cannot hold a flash sequence that the strobe module refuses.

## The shot sequence

The file `main/shot.c` has the sequencer. It is one task on processor core 1. It arms and flashes only through the strobe module.

| State | What occurs | Time-out |
| --- | --- | --- |
| IDLE | ARM is low. The detectors are off. | None |
| READY | The strobe is armed. The radar detector and the microphone trigger listen. | The arm time (600 s maximum). Then IDLE. |
| TRIGGERED | The first trigger starts the shot. The two camera trigger pins go high with one register write. | None |
| WAIT_SHUTTER | `camera_sync strobe`: the firmware waits until the two shutters are open | `shutter_timeout_us` (20 ms). Then no flash. |
| FLASH | The firmware waits `flash_delay_us` after the later shutter opened (or `camera_delay_us` after the camera trigger). Then it gives the flashes. | The sequence is 500 ms or less |
| COLLECT | The firmware waits for the microphone (after a radar start), the close edges and the radar data | `mic_wait_ms` (50 ms); close edges: `shutter_timeout_us` from the camera trigger, or the last flash, plus 5 ms; radar data: `radar_post_ms` plus 300 ms |
| SEND | The firmware sends the records to the computer | Each line waits a maximum of 200 ms for the link |
| LOCKOUT | The firmware ignores and counts all triggers | `lockout_ms` (500 ms). Then READY. |

- The first trigger is the radar detection. The second trigger is the microphone (GPIO18 low). It starts the shot if the radar did not find the club. The command `trig` is a manual trigger.
- If the radar started the shot, the microphone stays on. Its time is the time of the impact.
- Each shot has one start only. The firmware ignores a second trigger during a shot or during the lock-out. It counts the ignored triggers.
- The firmware ignores the microphone and the radar detection from the start of each flash to 1.5 ms after it (first value). It also ignores them for 5 s after start-up (microphone) and 5 s after the radar clocks start (radar).
- The firmware records the radar data, also during the flashes.
- After the arm time, the strobe module disarms. The sequencer goes to IDLE and tells the computer.
- The command `stop` disarms immediately and the sequencer goes to IDLE. If a shot is in progress, the record shows `aborted`.
- After each shot, the firmware does a check: all flashes must be between the open edge and the close edge of the two cameras. The flag `flashes_in_exposure` gives the result.

### Timing

These parts have hardware timing. They have no jitter from the software:

- The time and the length of each flash (RMT, 0.1 us).
- The time of each shutter edge (MCPWM capture group 1, 12.5 ns). The relation to the `esp_timer` clock has an error of some microseconds.
- The two camera triggers rise at the same time (one write to the output register).
- The radar samples (the sample clock and `esp_timer` use the same crystal).

These parts have jitter from the interrupts and the task changes. The firmware records the real times, so the computer can see the jitter:

- Microphone edge to camera trigger: estimate 10 us to 50 us.
- Radar detection to camera trigger: estimate 10 us to 50 us. The detection itself is late by up to one 5 ms block, plus the time to read the block.
- Shutter open to first flash: `flash_delay_us` plus an estimate of 20 us to 100 us.
- The end of the camera trigger pulse: estimate up to 100 us late (esp_timer task).

Nobody measured these values.

## Bench procedure with nothing attached

This procedure runs the full sequence on a controller board without the timing and strobe board, the cameras and the radar.

1. Connect GPIO10 to a GND pin with a jumper wire. The firmware then reads an empty bank.
2. Optional: connect GPIO18 to a 3V3 pin. Without the board, GPIO18 has no connection and can start false shots. Or do the command `set mic_enable 0`.
3. Optional: connect GPIO15 and GPIO16 to a 3V3 pin. The board has pull-up resistors on these pins. Without them, the pins can show false shutter edges.
4. Optional: do the command `set radar_enable 0`. Without the radar, GPIO4 has no connection and the detector can start false shots.
5. Do the command `set camera_sync delay`. Without cameras, no shutter signal comes.
6. Do the command `ready bench 60`. The firmware tells you that the lower limit of 13.0 V is not applicable.
7. Wait 5 s or more after start-up.
8. Do the command `trig`.
9. Read the message "Shot 1". Do the command `shot`.

Result: a complete record goes to the computer. `shutter_a_seen` and `shutter_b_seen` are `false`. `flashes_in_exposure` is `false`. The radar data are zeros or noise. The flash command (GPIO8) gives 3 pulses of 12 us. Examine them with a logic analyser.

The steps 2 to 4 are not in the brief of the lead. The brief gives only GPIO10, `ready bench 60`, `set camera_sync delay` and `trig`. Those four steps also give a record, but false triggers can occur before the `trig` command.

## Known limits

- Nobody has run this version on hardware.
- The radar detection (version 0) is a placeholder. Its threshold and block count are first values.
- All times marked "first value" are estimates. Measure them on the first board.
- The camera trigger delay is not known. The firmware cannot use it.
- The level of the shutter signal is not known. It is the setting `shutter_open_level`.
- The microphone time is raw. The computer must subtract the sound delay (343 m/s).
- The microphone is blanked during the flashes. If the impact sound arrives during a flash or less than 1.5 ms after it, the firmware records a later edge or no edge.
- The radar clocks start again with `radar restart` only. The firmware cannot find a change of the radar supply.
- The I2S channel order (left = Q) agrees with the hardware interface document. Nobody examined it on a board.
- The link drops a record line if the computer does not read the port. The firmware does not repeat records.
- The settings are not kept after a restart.
- After a panic or a watchdog reset, the shutdown handler does not operate. The pins keep their levels until the reset is complete. After the reset, the resistors on the board hold ARM low.
- The monitor can report a fault late. The maximum delay is the length of a running sequence (0.5 s maximum) plus 50 ms.
- The time of the first flash that the firmware records is late by the interrupt latency.

## Build

1. Install ESP-IDF 5.5 for the ESP32-S3.
2. Go to this folder.
3. Do the command `idf.py set-target esp32s3`.
4. Do the command `idf.py build`.
5. Do the command `idf.py merge-bin -o flopshot-0.3.0-esp32s3.bin`. This makes one file in the folder `build/`.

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
| `main/blank.h`, `main/blank.c` | The time window around each flash in which the triggers are ignored |
| `main/settings.h`, `main/settings.c` | Settings of the shot sequence, commands `set` and `get` |
| `main/radar.h`, `main/radar.c` | I2S reception from the radar converter, ring buffer, detection, `radar restart` |
| `main/radar_dsp.h`, `main/radar_dsp.c` | Radar block calculations (detection version 0). These functions do not use the hardware. |
| `main/mic.h`, `main/mic.c` | Microphone trigger (GPIO18) |
| `main/camera.h`, `main/camera.c` | Camera triggers (GPIO17, GPIO11) and shutter signals (GPIO15, GPIO16) |
| `main/shot.h`, `main/shot.c` | Shot sequencer, commands `ready`, `stop`, `trig`, `shot`, `radar` |
| `main/shot_logic.h`, `main/shot_logic.c` | Check of the flashes against the exposures. These functions do not use the hardware. |
| `main/shot_record.h` | The record of one shot |
| `main/link.h`, `main/link.c` | Records to the computer ([controller link](../docs/controller-link.md)) |
| `main/jsonw.h`, `main/jsonw.c` | JSON writer and base64 encoder. These functions do not use the hardware. |
| `main/main.c` | Report and console |
| `sdkconfig.defaults` | Settings of the project |

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../../docs/safety.md) BEFORE YOU OPERATE FIRMWARE THAT CONTROLS THE STROBE.**
