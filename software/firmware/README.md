# Controller firmware

This folder contains the firmware of the ESP32-S3 controller board.
It is an ESP-IDF project. The ESP-IDF version is 5.5.

Read [the hardware interface document](../docs/hardware-interface.md) before you change the firmware.

## Status

The firmware is version 0.16.0. Version 0.16.0 is for full swings (issue #690, section "Full swings"): the radar curve has faster reference speeds, a full swing gets ball flashes 1500 us apart, and `impact_offset_mm` can be negative. **It did not run on hardware, and no full swing was ever recorded: the fast part is a model.** Version 0.15.1 changes only the table of the flash periods (section "The times from the club speed", issue #643). **It did not run on hardware.** Version 0.15.0 makes the radar curve of `club_auto` 2 usable for slow chips, and permits `impact_offset_mm` to change between two shots of an arm (section "The times from the radar curve"). It also changes five defaults: the prediction and 4 club flashes are on after each restart ([controller link](../docs/controller-link.md), section 16.5). **Version 0.15.0 did not run on hardware. Its step time is an estimate.** Version 0.14.0 added the value 2 of `club_auto`: the curve of the radar data gives the predicted time of the impact (section "The times from the radar curve"). It also has a CPU clock of 240 MHz. **Version 0.14.0 ran on a rev N board on 30 December 2026: a measurement of the step time of the radar ([test bench](../docs/radar-detector-bench.md), section 11.4), then 14 swings with a radar start and `club_auto` 2 (section 11.6 of the same document).** Version 0.13.0 added the setting `club_auto`: the club speed that the radar measures gives the times of the flashes (section "The times from the club speed"). Its default was 0. Version 0.12.0 added the club flashes: the radar starts them, and the microphone edge starts the ball flashes or, if no edge comes, the predicted time (section "The club flashes"). The club flashes ran on a rev N board with no sound (section "Bench test of the club flashes", "Result"). Version 0.11.0 added the club detector v1 of the radar and the settings that select it (section "The club detector", [controller link](../docs/controller-link.md), section 12.4). Version 0.10.0 added a limit to the strobe module: 32 shot flashes or less in each interval of 500 ms (rule R15, section "Strobe rules in the firmware"). Version 0.9.0 added the health of the controller to the `hello` record: the reason of the last reset and the parts that did not start ([controller link](../docs/controller-link.md), section 12). Version 0.8.0 added the command `calframes`: calibration frames with calibration flashes for the session calibration (rule R14, [controller link](../docs/controller-link.md), section 11). Version 0.7.0 added the command `ready extend`: it extends a normal arm and never starts an arm ([controller link](../docs/controller-link.md), section 10). Version 0.6.1 added the setting `mic_blank` and changed three defaults (section 9.5 of the same document). The other texts of this file about 0.6.0, 0.6.1, 0.7.0, 0.8.0, 0.9.0, 0.10.0, 0.11.0, 0.12.0 and 0.13.0 apply to 0.14.0. It operates the strobe, the cameras, the microphone trigger and the radar for one shot. It sends the record of each shot to the computer. It has protocol version 11 of [the controller link](../docs/controller-link.md) (section 16).

**Version 0.13.0 ran on a rev N board on 28 and 29 December 2026, with two cameras in the stream mode and `camera_sync delay`:** the watch flashes and the calibration frames (issues #527 and #528), shots with a manual trigger (issues #527 and #533), and 13 real chip shots with `club_auto` 1 (issue #546). In 9 of the 13 shots the predicted time started the ball flashes, in 4 the microphone edge. The numbered bench test of version 0.13.0 was not done. **The club flashes of version 0.12.0 ran on a rev N board on 27 December 2026 with no sound (no shot had a microphone edge), and on the same day with six real hits (issue #516).** **The club detector of version 0.11.0 ran on the same board on that day with no flash and no swing: the step time, the free stack, the settings and the `dump` command (section "The club detector"). No swing ran with version 0.11.0. Rule R15 of version 0.10.0 ran on a rev N board on 27 December 2026 (section "Bench test of rule R15", "Result"). The other functions of version 0.11.0 and 0.10.0 have no recorded test on hardware.** Also on 27 December 2026, version 0.9.0 and bench builds from it (0.9.99 and 0.9.98, with detector v1 and no settings for it) ran on a rev N board with the radar, the microphone, the strobe and two cameras: real swings started shots with flashes and images ([the test bench for the club detection](../docs/radar-detector-bench.md), section 8.4). Issue #37 gives the results of version 0.9.0: the bank voltage, the flash test, bursts of 16 flashes, the microphone, the radar, the link check and 7 real hits. **Nobody has run version 0.8.0, 0.7.0 or 0.6.1 on hardware. Version 0.6.0 ran on the controller board alone on 12 December 2026: the start, the console and the link (section "First run on hardware"). Nobody has run the strobe functions, the camera functions, the microphone or the radar of these four versions on hardware. The functions ran later, with version 0.9.0 and later versions.** CI built version 0.13.0 with ESP-IDF 5.5: the build has no errors and no compiler warnings (run 52192007512, 27 December 2026, `flopshot.bin` 0x600c0 bytes). CI built version 0.11.0 with ESP-IDF 5.5.6: the build has no errors and no compiler warnings (run 52165750657, 27 December 2026, `flopshot.bin` 0x5e880 bytes). CI built version 0.10.0 with ESP-IDF 5.5.6: the build has no errors and no compiler warnings (run 52153982332, 27 December 2026, `flopshot.bin` 0x5c220 bytes). CI built version 0.9.0 with ESP-IDF 5.5.6: the build has no errors and no compiler warnings (section "Builds from CI"; run 51787373386, 25 December 2026, `flopshot.bin` 0x5c050 bytes). CI built version 0.8.0 with ESP-IDF 5.5.6: the build has no errors and no compiler warnings (section "Builds from CI"; commit 452dbde, 25 December 2026, `flopshot.bin` 0x5bd10 bytes). The builds of version 0.7.0, 0.6.1, 0.6.0 and 0.5.0 also had no errors and no compiler warnings. The unit tests of the logic pass on a computer (section "Tests on a computer").

- It sets the flash command (GPIO8) and ARM (GPIO9) to low before all other work.
- It reports the chip, the flash size, the PSRAM size and the reset reason.
- It tells the computer in the `hello` record why the last reset occurred and which parts did not start (0.9.0, section "The health in the hello record").
- It gives a console on the USB port of the ESP32-S3.
- It arms the strobe, gives flashes, and monitors the bank voltage while ARM is high.
- It has the hold test and the flash test for the first power procedure.
- It has a loop-back self test for a controller board without the timing and strobe board.
- It runs the shot sequence: trigger, cameras, flashes, record (section "The shot sequence").
- It receives the radar data continuously and keeps the last 16 seconds in the PSRAM, with the detector value of each 5 ms block.
- It records the microphone events and the ignored triggers, also in IDLE.
- It sends machine records to the computer on the console port. [The controller link document](../docs/controller-link.md) gives the records.
- It accepts requests with a number from the capture app and answers each one with an `ack` record (version 2).
- It extends the arm time on request (`ready` while armed, `ready auto`, and `ready extend` from version 0.7.0). The rules are in the firmware (rule R5).
- It sends the data of the last 1 s to 10 s on request (`dump`), while the capture continues.
- It makes watch frames while it waits for a ball: it triggers the two cameras at a fixed rate and gives a short watch flash on some frames (0.5.0, section "The shot sequence").
- It has a ball gate: in a normal arm with `ball_gate` 1, a trigger starts a shot only after the app sends `ball present` (0.5.0, rule R12).
- It makes calibration frames on request (`calframes`): camera triggers with a sequence of calibration flashes each, for the session calibration (0.8.0, rule R14, section "The calibration frames").
- It ignores the microphone only near each flash of a shot, and the shot record shows the first ignored edge (0.6.0, issue #162, section "The shot sequence"). 0.6.1: only with the setting `mic_blank` 1. The default is 0: the firmware does not ignore the microphone.
- It does not start Wi-Fi or Bluetooth.

The radar has two club detectors (section "The club detector"). Detector v1 is the default (0.11.0). Detector v0 is a **placeholder**: it finds more signal power than usual, it does not find a club. Do not use v0 to decide that the club detection operates.

The owner loaded the bring-up build (0.1.0) on the controller board on 6 December 2026. The command `info` reported an ESP32-S3 (revision 0.2), 16 MB of flash and 8 MB of octal PSRAM. This is the N16R8 module that the board design assumes.

### First run on hardware

On 12 December 2026 the CI build of version 0.6.0 (commit 613d659 of `main`) was loaded on the controller board of the owner with `flopshot-firmware-update`. The timing and strobe board was not attached. The computer has Windows 10 (driver `usbser.sys`).

- The firmware starts and sends the `hello` record: `fw` 0.6.0, `proto` 4, `ring_s` 16.
- `flopshot-link-check` with DTR 0 and RTS 0 gave no error. The open of the port did not reset the controller.
- 50 of 50 `clock` requests got an ack. The round trip was 0.76 ms to 1.97 ms (median 1.73 ms).
- `get` gave 24 settings. The ack came in 6.3 ms.
- A dump of 10 s was complete: 942 of 942 radar records, 3 509 946 bytes in 12.0 s (291 kB/s). This is 0.73 s of radar data for each second: the dump is slower than real time.
- A `stop` during the dump got its ack in 42 ms.
- On Windows, a change of RTS alone does not go to the chip: `usbser.sys` sends the RTS state only together with a write of DTR. A program that resets the chip with RTS must write DTR after each change of RTS (esptool does this).
- The build 0.1.0 has the flash size 4 MB in its image header. Its start messages show the warning "Detected size(16384k) larger than the size in the binary image header(4096k)". The image header of 0.6.0 also has 4 MB. The start messages of 0.6.0 were not examined.

These values are from one run on one computer.

## Console commands

| Command | Function |
| --- | --- |
| `info` | Reports the controller board and the firmware |
| `pins` | Shows the level of each board pin |
| `bank` | Measures the bank voltage pin (GPIO10). The value has no meaning without the timing and strobe board. |
| `arm [seconds]` | Normal arm. The bank voltage must be from 13.0 V to 15.8 V. The default time is 30 s. The maximum time is 600 s. |
| `arm bench [seconds]` | Bench arm, for the first power procedure. The bank voltage must be 15.8 V or less. The lower limit of 13.0 V is not applicable. |
| `disarm` | Sets the flash command to low, then ARM to low |
| `flash [count] [width_us] [period_us]` | Gives flashes. The defaults are 1 flash, 12 us and 1000 us. The maximum is 16 flashes, 40 us and 100000 us. The sequence, (count - 1) x period + width, must be 500000 us (500 ms) or less. 0.10.0: rule R15 also applies (32 flashes in each 500 ms). |
| `hold` | Holds the flash command high for 1 ms, one time. Only in bench arm with an empty bank (less than 2.0 V). |
| `flashtest [width_us]` | Measures the bank voltage before one flash and 5 ms after it. The default width is 40 us. |
| `selftest [count] [width_us] [period_us]` | Loop-back test from GPIO8 to GPIO12. Only when the strobe is disarmed. The defaults are 4 pulses, 12 us and 1000 us. The limits are the same as for `flash`. |
| `status` | Shows the state, the arm mode, the seconds that remain, the bank voltage, the number of flashes and the last fault. 0.5.0: also the ball gate and the watch counts. 0.10.0: also the shot flashes of the last 500 ms (rule R15). |
| `ready [seconds]` | In IDLE: normal arm, then the sequencer waits for a trigger. The default time is 30 s. The maximum time is 600 s. In a normal arm session: user extension (section "Extension of the arm time"). |
| `ready bench [seconds]` | Bench arm, then the sequencer waits for a trigger. The rules of `arm bench` are applicable. Only in IDLE. |
| `ready auto [seconds]` | Automatic extension of a normal arm session (section "Extension of the arm time"). Not in IDLE. |
| `ready extend [seconds]` | 0.7.0. User extension of a normal arm session (section "Extension of the arm time"). It never starts an arm: refused in IDLE. The default time and the maximum time are those of `ready [seconds]`. |
| `stop` | Sets the flash command to low, then ARM to low. The sequencer goes to IDLE. This command always operates. |
| `trig` | Manual trigger. Only in READY. 0.5.0: if the ball gate is closed, the trigger is gated (rule R12). |
| `shot` | Shows the state of the sequencer and the last shot record |
| `radar` | Shows the radar statistics and the microphone statistics. 0.6.0: also the line "Microphone blank": the marks of ignored edges, and the flash sequences of a shot with a late start (controller link, section 9.2). |
| `radar restart` | Stops the radar clocks for 20 ms and starts them again. Do this after the radar supply changes. |
| `set <name> <value>` | Changes one setting. The section "Settings" gives the names. |
| `get [name]` | Shows the settings, or one setting, with the range |
| `clock` | Shows the `esp_timer` time. With a request number, the `ack` record has the field `now_us`. |
| `dump [seconds]` | Sends the radar data, the detector values, the microphone events, the ignored triggers, the gated triggers (0.5.0, record `dump_gated`) and the shots of the last 1 s to 10 s (default 10 s) as records. Only one dump at a time. |
| `ball present` | 0.5.0. Only in a normal arm, in READY, with `ball_gate` 1. Stops the watch frames, waits for the end of the last watch frame, then opens the ball gate for `ball_hold_s`. If the gate is already open, nothing changes. Section "The ball gate". |
| `ball absent` | 0.5.0. Closes the ball gate. The watch frames start again. This command always operates. |
| `ball` | 0.5.0. Shows the ball gate, the watch frames and their counts |
| `calframes [frames]` | 0.8.0. Makes 1 to 8 calibration frames (default 1), 255 ms or more apart, each with the calibration flashes of the settings `cal_flash_...`. Only in a normal arm, in READY, with `ball_gate` 1 and the ball gate closed, and only if the limit of rule R14 has room for all the frames. It never arms, never extends the arm time and never opens the gate. Section "The calibration frames". |
| `help` | Shows the commands |

If the firmware refuses a command, it shows the reason.

### Requests with a number

The capture app sends `@<number> <command>`, for example `@17 set flash_count 4`. The number is 1 to 999999. The firmware does the command, then it sends one `ack` record ([controller link](../docs/controller-link.md), section 7.1).

- The firmware does not echo a request line. It shows no prompt after it.
- The answer of the command goes to the console and into the field `text` of the `ack` record (1000 characters maximum, cut with `...`).
- `ok` is `true` if the firmware did the command. A refusal gives `ok` `false` and the text "Refused: ...".
- `get` and `clock` with a request number give an empty `text` and more fields (sections 7.2 and 7.3).
- A line that starts with `@` but has no correct number gives no `ack` record. The console shows the reason.
- A line has a maximum of 127 characters. A longer request gets an `ack` record with `ok` `false`.

The console reads the lines itself (0.4.0). It accepts CR, LF or CR LF at the end of a line, and the backspace key. It has no history and no line editing with the arrow keys. It ignores the arrow keys and the other escape sequences of the terminal (ESC [ ... and ESC O ...). Ctrl-C clears the line.

### Extension of the arm time

These rules are in the firmware ([controller link](../docs/controller-link.md), section 7.4). They do not depend on the app.

| Command | Sequencer state | Result |
| --- | --- | --- |
| `ready [seconds]` | IDLE | Normal arm. This starts an arm session. |
| `ready bench [seconds]` | IDLE | Bench arm. This starts an arm session. |
| `ready [seconds]` | Normal arm (READY, a shot, or the lock-out) | User extension: a new arm time from now |
| `ready auto [seconds]` | Normal arm (READY, a shot, or the lock-out) | Automatic extension: a new arm time from now, but not later than `auto_limit_s` after the last user extension (or the start of the session). Refused if less than 1 s remains to that time. |
| `ready auto [seconds]` | IDLE | Refused |
| `ready extend [seconds]` | Normal arm (READY, a shot, or the lock-out) | 0.7.0. User extension: a new arm time from now |
| `ready extend [seconds]` | IDLE | 0.7.0. Refused. This form never starts an arm. |
| `ready ...` (any) | Bench arm | Refused |
| `ready bench ...` | Normal arm | Refused |

- The new arm time is 1 s to 600 s from the command. It replaces the old end time, also if it is shorter.
- The firmware applies the extension immediately, also during a shot and the lock-out. If a flash sequence runs, the extension waits for its end (500 ms maximum).
- The extension changes only the end of the arm time. It does not set ARM to high. If the strobe is disarmed, the firmware refuses the extension.
- After each extension the firmware sends a `state` record with the new `seconds`.
- `auto_limit_s` 0 stops all automatic extensions.
- 0.7.0: `ready extend` is the form for a key that must not arm. `ready [seconds]` arms if the arm ended before the command arrived. `ready extend` is refused in that condition (after a fault, after `stop` or `disarm`, and at the end of the arm time). In a normal arm the two forms do the same.
- An automatic extension near the limit gives a shorter arm time: it ends `auto_limit_s` after the last user extension. The `state` record gives the arm time that the firmware applied, in whole seconds, rounded up. Thus the strobe never stays armed longer than the `seconds` value. The firmware refuses an automatic extension that would give less than 1 s. Thus the strobe stays armed for a maximum of `auto_limit_s` after the last user key when only automatic extensions follow.
- The command `status` shows the time since the last user extension.

While the sequencer is not IDLE, the firmware refuses `arm`, `flash`, `hold`, `flashtest` and `selftest`. Type `stop` first. The command `disarm` always operates. After `disarm`, the sequencer goes to IDLE in less than 50 ms.

While the sequencer is not IDLE, or while the strobe is armed, the firmware refuses a change of the five watch settings, of the club detector settings and of the club flash settings (section "Settings"). The text for a watch setting is "Refused: change the watch settings while the strobe is disarmed."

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
- R5. Each arm has a time limit (30 s default, 600 s maximum). Then the firmware disarms. The command `disarm` always operates. Version 0.4.0: in a normal arm session, an extension sets a new end time of 1 s to 600 s from the command (section "Extension of the arm time"). An automatic extension is refused when less than 1 s remains to `auto_limit_s` after the last user extension (or the start of the session). The end time of an automatic extension is never later than `auto_limit_s` after the last user extension. A bench arm has no extension. An extension never sets ARM to high. Version 0.7.0: `ready extend` is a user extension only. It never starts an arm: the firmware refuses it in IDLE, in a bench arm and while the strobe is not armed.
- R6. Normal arm needs a bank voltage from 13.0 V to 15.8 V. Above 15.8 V, no arm is permitted.
- R7. Bench arm is a different command. It permits a bank voltage up to 15.8 V. The firmware records the bank voltage at the start.
- R8. While the strobe is armed, the firmware monitors the bank voltage. It disarms above 15.8 V. It disarms and gives a warning if the bank voltage stays low for more than 1 s.
- R9. After each error, at a software restart and at start-up, the flash command goes low and then ARM goes low.
- R10. The flash command is high only during a commanded pulse. This is also true when the pulse generator starts.
- R11. Watch flash (0.5.0). One watch flash for one watch frame. The width is 1 us to 40 us. Only in a normal arm: never in bench arm, never in IDLE. The start of one watch flash to the start of the next is a minimum of 100 ms (10 watch flashes per second at most). R3 (400 us to any flash) also applies. The strobe module enforces R11 itself, with the function `strobe_watch_flash()`. The settings alone are not the protection.
- R12. Ball gate (0.5.0). With `ball_gate` 1, in a normal arm, a radar trigger, a microphone trigger or `trig` starts a shot only while the gate is open. A trigger while the gate is closed does not start a shot. The firmware counts it as gated. The gate opens only with `ball present`. The gate closes at: the start of a shot, `ball absent`, the end of `ball_hold_s`, the end of the arm, `stop`, `disarm`, a fault, a restart. Bench arm has no gate (`ball_gate` does not apply).
- R13. Watch frames (0.5.0). The watch frames run only while all of these conditions are true: normal arm, the sequencer is in READY (not a shot, not the lock-out), `ball_gate` 1, the gate is closed, `watch_hz` is more than 0. The watch frames stop before the gate opens.
- R14. Calibration frames (0.8.0). A calibration frame is one camera trigger with one sequence of calibration flashes. Only in a normal arm: never in bench arm, never when the strobe is not armed. The sequence obeys R2, R3 and R4 (1 to 16 flashes, 1 us to 40 us, 400 us or more between two flashes, 500 ms or less), and R3 to the last flash of any kind before it. (a) The start of one calibration sequence to the start of the next is a minimum of 250 ms. (b) A maximum of 16 calibration sequences start in each 60 s. The strobe module keeps the start times of the last 16 sequences. Only a restart of the controller clears them: `stop`, `disarm`, a fault, the end of the arm time and a new arm do not give a new limit. A calibration sequence never arms, never extends an arm and never changes the arm time. The strobe module enforces R14 itself, with the function `strobe_cal_flash()`. The settings, the command and the sequencer are not the protection.
- R15. Shot flashes (0.10.0, issue #506). The flashes of `strobe_flash()` are 32 or less in each interval of 500 ms: 16 for the club and 16 for the ball. R4 (16 flashes in one sequence) does not change. The strobe module keeps the start times of the last 32 of these flashes. Only a restart of the controller clears them: `stop`, `disarm`, a fault, the end of the arm time and a new arm do not give a new limit. The module refuses a sequence that would break the rule as a whole, with no flash: "More than 32 shot flashes in 500 ms are not permitted. Wait, then try again.". A flash that started 500 ms ago or earlier does not count. R15 counts the flashes of the shots and of the command `flash`. It does not count the watch flashes (R11), the calibration flashes (R14), the hold test, the flash test and the self test. The strobe module enforces R15 itself. The settings and the sequencer are not the protection.

Version 0.3.0 adds two functions to the strobe module: `strobe_is_armed()` and `strobe_last_sequence()`. They only read the state. They take the mutex. The monitor also sends each fault to the computer as a `fault` record. No other file writes or configures GPIO8 or GPIO9, with one exception: at start-up, before the strobe module starts, `board_pins_safe()` in `main/board.c` sets the two pins to low outputs.

Version 0.4.0 adds one function that changes the state: `strobe_extend()`. It sets a new end of the arm time under the rules of section 7.4 of the controller link (the decision is `strobe_check_extend()` in `main/strobe_logic.c`). It does not touch a pin. It also adds read-only functions: `strobe_fault_count()`, `strobe_fault_text()`, and the field `since_user_s` of `strobe_get_status()`. The sequencer arms, extends and flashes only through the strobe module.

Version 0.5.0 adds one function that can flash: `strobe_watch_flash()` (rule R11). It gives one pulse under the mutex, from the RMT, as every other flash. The decision is `strobe_check_watch_flash()` in `main/strobe_logic.c`, a pure function with host tests: armed, normal arm only, no sequence running, width 1 us to 40 us, 400 us after the end of the last flash, 100 ms after the start of the last watch flash. Rules R1 to R10 do not change. No other file writes or configures GPIO8 or GPIO9.

Version 0.8.0 adds one function that can flash: `strobe_cal_flash()` (rule R14). It takes and gives the mutex as `strobe_flash()` and sends the sequence with the same builder and the same transmit function. The decision is `strobe_check_cal_flash()` in `main/strobe_logic.c`, a pure function with host tests. The function `strobe_cal_used()` only reads the number of calibration sequences of the last 60 s. Rules R1 to R13 do not change, and no other function of the strobe module changes. No other file writes or configures GPIO8 or GPIO9.

Version 0.10.0 adds no function that can flash. It adds one check to `strobe_flash()` (rule R15). The decision is `strobe_check_shot_flash()` in `main/strobe_logic.c`, a pure function with host tests. `strobe_shot_record()` in the same file keeps the start times. The form of `strobe_flash()` does not change. Rules R1 to R14, the monitor and the pins do not change. The field `shot_used` of `strobe_get_status()` only reads the number of shot flashes of the last 500 ms.

With the default settings, R15 never refuses a shot: a shot has 8 flashes and the lock-out is 500 ms. With `lockout_ms` 0 or a small value and triggers without a stop, more than 32 flashes in 500 ms are possible. The firmware then refuses the flashes of a shot: the record has no flash, and `flash_error` has the text of R15.

If the firmware finds a low bank voltage for more than 1 s, a failure possibly keeps the emitters on. Disconnect the power supply immediately. Keep away from the emitters. Restart the controller before you arm again.

The lamp IR ON (D8) of revision N comes on while the emitters have current. During the watch frames, the lamp blinks at the rate of the watch flashes (10 times per second or less). This is normal. At 10 flashes per second you can see each blink. A continuous light is not normal: it shows a fault. Disconnect the USB-C power supply immediately ([the safety document](../../docs/safety.md), sections 2.1 and 2.3).

## Settings

The settings are not kept after a restart. After each start-up the default values apply.
A changed setting applies from the next shot. A change of a radar setting or a microphone setting applies in READY within 50 ms. The settings of the club detector (0.11.0) are an exception: they change only in IDLE.

Values with "first value" are estimates. Measure them on the first board, then change them.

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `flash_count` | 8 | 1 to 16 | - | Flashes for each shot. The default pattern (8 flashes, 1750 us apart) is the pattern of the first tests (owner decision of 12 December 2026). [The safety document](../../docs/safety.md), section 2.4, gives its exposure calculation. |
| `flash_width_us` | 12 | 1 to 40 | us | Time of each flash |
| `flash_period_us` | 1750 | 401 to 100000 | us | Start of one flash to the start of the next flash. It must be the width plus 400 us or more. (count - 1) x period + width must be 500000 us or less. |
| `flash_delay_us` | 200 (first value) | 0 to 20000 | us | From "the two shutters are open" to the first flash (`camera_sync strobe`) |
| `camera_sync` | `strobe` | `strobe` or `delay` | - | `strobe`: wait for the shutter signals. `delay`: wait `camera_delay_us` after the camera trigger. Do not wait for the shutter signals. |
| `camera_delay_us` | 2000 (first value) | 0 to 100000 | us | From the camera trigger to the first flash (`camera_sync delay`) |
| `shutter_timeout_us` | 20000 (first value) | 1000 to 500000 | us | Maximum wait for the two shutters, from the camera trigger |
| `shutter_open_level` | 0 | 0 or 1 | - | Level of GPIO15 and GPIO16 while the shutter is open. Nobody measured it. |
| `trigger_high_us` | 1000 (first value) | 10 to 100000 | us | Time that the camera trigger pins stay high |
| `radar_enable` | 1 | 0 or 1 | - | 1: a radar detection starts a shot |
| `radar_threshold` | 6.0 (first value) | 1.5 to 1000.0 | - | The limit for the detector value. The value is a power divided by its noise floor. v0: the power of the block. v1: the power of the approaching side of the speed band. |
| `radar_blocks` | 3 (first value) | 1 to 40 | - | Consecutive 5 ms blocks above the threshold |
| `mic_enable` | 1 | 0 or 1 | - | 1: the microphone starts a shot |
| `mic_wait_ms` | 200 (0.14.0 and before: 50) | 0 to 1000 | ms | After a radar start: maximum wait for the microphone |
| `radar_pre_ms` | 50 | 0 to 500 | ms | Radar data before the trigger |
| `radar_post_ms` | 100 | 0 to 1000 | ms | Radar data after the trigger |
| `lockout_ms` | 500 (first value) | 0 to 5000 | ms | After a shot, the firmware ignores the triggers for this time |
| `auto_limit_s` | 3600 | 0 to 3600 | s | `ready auto` is refused if the last user extension (or the start of the arm session) is more than this time ago. 0 stops all automatic extensions. |
| `watch_hz` | 0 | 0 to 20 | Hz | 0.5.0. Watch frames per second. 0: no watch frames. |
| `watch_flash_div` | 0 | 0 to 20 | - | 0.5.0. A watch flash on every Nth watch frame (frame index 0, N, 2N ...). 0: no watch flashes. |
| `watch_flash_width_us` | 12 | 1 to 40 | us | 0.5.0. Time of one watch flash |
| `ball_gate` | 0 | 0 or 1 | - | 0.5.0. 1: in a normal arm, a trigger starts a shot only while the ball gate is open |
| `ball_hold_s` | 120 | 10 to 600 | s | 0.5.0. The ball gate closes after this time if no shot starts |
| `mic_blank_after_us` | 0 (0.6.0: 1500) | 0 to 20000 | us | 0.6.0. After each flash, the firmware ignores the microphone for this time. It has an effect only with `mic_blank` 1. It does not change the radar. It changes at any time. |
| `mic_blank` | 0 | 0 or 1 | - | 0.6.1. 1: the firmware ignores the microphone near each flash. 0: the firmware does not ignore the microphone (owner decision of 12 December 2026: measure on the first board if a flash disturbs the microphone). It does not change the radar. It changes at any time. |
| `cal_flash_count` | 8 | 1 to 16 | - | 0.8.0. Calibration flashes in one calibration frame |
| `cal_flash_width_us` | 40 | 1 to 40 | us | 0.8.0. Time of one calibration flash |
| `cal_flash_period_us` | 1500 | 401 to 100000 | us | 0.8.0. Start of one calibration flash to the start of the next. The rules of `flash_period_us` apply to the three values. |
| `radar_detector` | 1 | 0 or 1 | - | 0.11.0. The club detector: 0: v0 (block power, a placeholder). 1: v1 (speed band and direction). |
| `radar_min_hz` | 1050 (0.14.0 and before: 1500) | 200 to 5000 | Hz | 0.11.0. v1: low limit of the speed band. 161 Hz is 1 m/s. The radar curve needs 938 to 1125. |
| `radar_max_hz` | 10000 (first value) | 1000 to 23800 | Hz | 0.11.0. v1: high limit of the speed band |
| `radar_dir_ratio` | 2.0 (first value) | 0.0 to 100.0 | - | 0.11.0. v1: the minimum of the approaching power divided by the receding power. 0: no test. |
| `radar_direction` | -1 | -1, 0 or 1 | - | 0.11.0. v1: the sign of the frequency of a club that comes nearer. 0: the two sides. The value -1 is measured with one module and one board (rev N). |
| `radar_track_hz` | 0 | 0 to 10000 | Hz | 0.11.0. v1: the largest step of the peak between two consecutive blocks. 0: off. |
| `club_flash_count` | 4 (before 0.15.0: 0) | 0 to 16 | - | 0.12.0. The largest number of club flashes in a shot that the radar started. 0: off. |
| `club_flash_period_us` | 5000 (first value) | 421 to 100000 | us | 0.12.0. The time between two club flashes, start to start. `flash_width_us` plus 420 us or more. |
| `club_delay_us` | 30000 (first value) | 0 to 200000 | us | 0.12.0. From the radar detection to the first club flash |
| `ball_predict_us` | 62000 (first value) | 0 to 500000 | us | 0.12.0. From the radar detection to the ball flashes of a shot with club flashes, if no microphone edge came. 0: off. No effect if it is later than `mic_wait_ms`. With `club_auto` 1 or 2, only for a shot with no speed or no estimate, but 0 also switches the predicted start off. |
| `club_auto` | 2 (0.14.0 and before: 0) | 0 to 2 | - | 0.13.0. 1: after a radar start with detector v1, the club speed gives the times of the flashes. 2 (0.14.0): the radar curve gives them. 0: the settings give them. |
| `impact_margin_us` | 5000 (0.14.0 and before: 0) | 0 to 50000 | us | 0.13.0. With `club_auto` 1 or 2: from the predicted time of the impact to the ball flashes, if no microphone edge came. |
| `impact_offset_mm` | 50 (first value) | 0 to 400 | mm | 0.14.0. With `club_auto` 2: from the pass at the radar to the impact, in the speed scale of the radar. |
| `mic_early_us` | 7000 (first value) | 0 to 50000 | us | 0.14.0. With `club_auto` 2: a microphone edge earlier than this before the predicted impact starts nothing. |

The three settings `cal_flash_...` (0.8.0) change at any time. They apply from the next command `calframes`: all the frames of one command use the values of the time of the command.

The six settings of the club detector (0.11.0) change only while the sequencer is IDLE and the strobe is disarmed, with the same wait of 2.5 s after `stop` as the watch settings (below). `radar_max_hz` must be `radar_min_hz` plus 200 Hz or more. The firmware refuses a `set` that breaks this rule with the current value of the other setting. After a change that the selected detector uses, the detector starts again: v1 gives no detection for its first 20 blocks (100 ms). A `set` to the present value, or a change of a setting of v1 while v0 is selected, does not start it again.

The settings `club_...` and `ball_predict_us` (0.12.0; `club_auto` and `impact_margin_us` 0.13.0; `impact_offset_mm` and `mic_early_us` 0.14.0) also change only in IDLE, with the same wait. They apply from the next arm. **Exception (0.15.0): `impact_offset_mm` changes also while the strobe is armed, if no shot is in progress. It applies from the next shot.** A shot uses the settings of its start. The club flashes have the width `flash_width_us`, and the rules of `flash_period_us` apply to them, but with 420 us between two flashes. `set club_flash_count` and `set mic_wait_ms` give a warning if `mic_wait_ms` is shorter than the club flashes and `ball_predict_us` gives no ball flashes. 0.13.0: `set club_auto`, `set impact_margin_us` and `set radar_detector` give the same warnings, and with `club_auto` 1 the limit is different (section "The times from the club speed"). 0.14.0: `set impact_offset_mm` also, and with `club_auto` 2 there is one more limit (section "The times from the radar curve").

The five settings of 0.5.0 change only while the sequencer is IDLE and the strobe is disarmed. They apply from the next arm. If `watch_hz` and `watch_flash_div` are both more than 0, `watch_flash_div` x `period_us` (`period_us` = 1000000 / `watch_hz`) must be 101000 us or more. Thus the lit frames are more than 100 ms apart. Exactly 10 watch flashes per second (for example `watch_hz` 20 and `watch_flash_div` 2) is refused. The app uses `watch_hz` 19 and `watch_flash_div` 2 (9.5 watch flashes per second). The firmware refuses a `set` that breaks this rule with the current value of the other setting. Lower the rate first. After `stop`, a `set` of a watch setting waits up to 2.5 s until the sequencer is IDLE (the sequencer sends its last records first). Thus the `ack` of such a `set` can come up to 2.5 s after the command. The console does not read commands during this wait. Nothing can arm in this time. The default values switch the functions off. Firmware 0.5.0 with the default values operates as firmware 0.4.0.

The strobe module checks the flash values again before each flash. The settings cannot hold a flash sequence that the strobe module refuses.

## The club detector

Each 5 ms block of radar data goes through one detector. The setting `radar_detector` selects it. The task that reads the radar data runs the detector and owns its state (`main/radar_run.c`). A change of a setting that the detector uses starts it again at the next block.

- **v0** compares the power of the block with a noise floor. It has no speed and no direction. On the bench, it detected 1206 ms before the impact, from the backswing or the movement before it.
- **v1** calculates a spectrum of 256 points for each block. It compares the power in the band `radar_min_hz` to `radar_max_hz`, on the side of the approaching club, with a noise floor. It also compares the approaching side with the receding side (`radar_dir_ratio`). [The test bench document](../docs/radar-detector-bench.md) gives the method and the results.

`radar_threshold` and `radar_blocks` apply to the two detectors. The detector values of the records `shot_det` and `dump_det` are the values of the selected detector. A block that the firmware ignores (a flash, the first 5 s) has the value 0 (before 0.11.0: the value of v0).

The command `radar` shows the detector, its last value and frequency, the longest and the mean time of a detector step, and the stack of the reader task that was never used. The times start again when the detector starts again. An ignored block does not count.

The time of a step was measured on one board (rev N), one time, on 27 December 2026. v1: 630 us mean and 816 us longest in 999 steps; 699 us mean and 970 us longest after 5144 steps with two `dump 10`. v0: 97 us mean and 117 us longest in 1728 steps. One block is 5000 us. With v1, 3160 bytes of the 4096 bytes of the stack of the reader task were never used, and 3080 bytes after the dumps. The DMA buffers hold 40 ms of data. The time of a detection is the end of the block, but the trigger comes later by the time of the step.

## The shot sequence

The file `main/shot.c` has the sequencer. It is one task on processor core 1. It arms and flashes only through the strobe module.

| State | What occurs | Time-out |
| --- | --- | --- |
| IDLE | ARM is low. The detectors are off. | None |
| READY | The strobe is armed. The radar detector and the microphone trigger listen. 0.5.0: with the ball gate closed, the watch frames run and the triggers are gated (section "The ball gate"). | The arm time (600 s maximum from the arm or from the last extension). Then IDLE. |
| TRIGGERED | The first trigger starts the shot. The two camera trigger pins go high with one register write. | None |
| WAIT_SHUTTER | `camera_sync strobe`: the firmware waits until the two shutters are open | `shutter_timeout_us` (20 ms). Then no flash. |
| FLASH | The firmware waits `flash_delay_us` after the later shutter opened (or `camera_delay_us` after the camera trigger). Then it gives the flashes. 0.12.0: with club flashes, see section "The club flashes". | The sequence is 500 ms or less. With club flashes: `mic_wait_ms` for the edge, then the sequence. |
| COLLECT | The firmware waits for the microphone (after a radar start), the close edges and the radar data | `mic_wait_ms` (50 ms); close edges: `shutter_timeout_us` from the camera trigger, or the last flash, plus 5 ms; radar data: `radar_post_ms` plus 300 ms |
| SEND | The firmware sends the records to the computer | Each line waits a maximum of 600 ms for the link and then a maximum of 200 ms to write |
| LOCKOUT | The firmware ignores and counts all triggers | `lockout_ms` (500 ms). Then READY. |

- The first trigger is the radar detection. The second trigger is the microphone (GPIO18 low). It starts the shot if the radar did not find the club. The command `trig` is a manual trigger.
- If the radar started the shot, the microphone stays on. Its time is the time of the impact.
- Each shot has one start only. The firmware ignores a second trigger during a shot or during the lock-out. It counts the ignored triggers.
- The firmware ignores the microphone and the radar detection from the start of each flash to 1.5 ms after it (first value). 0.6.1: the firmware ignores the microphone only with the setting `mic_blank` 1 (the next two items). With `mic_blank` 0 (the default), it accepts each edge of the microphone, also during the flashes. The radar detection does not change. It also ignores them for 5 s after start-up (microphone) and 5 s after the radar clocks start (radar).
- 0.6.0 (issue #162): for the flashes of a shot, the firmware ignores the microphone only near each flash: from 20 us before the planned start of each flash to 200 us plus `flash_width_us` plus `mic_blank_after_us` after it. The planned start comes from the time immediately before the pulse generator starts. Between these intervals the firmware accepts the edges. The radar detection is ignored for all of the sequence and 1.5 ms after it, as before. For a watch flash, `flash`, `flashtest` and `hold`, the firmware ignores the microphone from the command to the end of the flash plus `mic_blank_after_us`. The values are first values. No person measured them. The rules are in [the controller link](../docs/controller-link.md), section 9.2.
- 0.6.0: an ignored (blanked) edge is never a trigger, never the time of the microphone, and it does not start the hold-off of 20 ms. The firmware records the first blanked edge of each interval as a mark (the list `mic_blank_us` of the `dump` record). For a shot from the radar, the `shot` record has the first blanked edge (`mic_blank_us`) and their number (`mic_blanked`).
- The firmware records the radar data, also during the flashes.
- Microphone events (0.4.0): the firmware records the time of each falling edge on GPIO18 that is not in the flash blanking, also in IDLE. After each event it ignores GPIO18 for 20 ms (first value). It keeps the last 64 events. The first event while the microphone trigger listens starts the shot, as in 0.3.0.
- Ignored triggers (0.4.0): the firmware keeps the time and the source (`radar` or `mic`) of the last 64 triggers that it ignored. An ignored `trig` command is counted, but it is not in this list.
- The `shot` record has the settings of the shot, `camera_trigger_us` and `frame_flash_us`. The `shot_det` records follow the `radar` records ([controller link](../docs/controller-link.md), section 7.7).
- If a fault of the strobe monitor causes the disarm, the `state` record has `fault` `true` and the fault message.
- After the arm time, the strobe module disarms. The sequencer goes to IDLE and tells the computer.
- The command `stop` disarms immediately and the sequencer goes to IDLE. If a shot is in progress, the record shows `aborted`.
- After each shot, the firmware does a check: all flashes must be between the open edge and the close edge of the two cameras. The flag `flashes_in_exposure` gives the result. 0.12.0: the check is for the ball flashes only, and with `camera_sync delay` the record has `null` (not known).

### The club flashes (0.12.0)

The file `main/club_logic.c` has the decisions. [The controller link](../docs/controller-link.md), section 13, gives the complete rules.

- With `club_flash_count` 1 or more, a shot that the radar started gives single club flashes: the first one `club_delay_us` after the radar detection, then one each `club_flash_period_us`.
- The first microphone edge stops the club flashes and starts the ball flashes (`flash_count`, `flash_period_us`) immediately. The firmware keeps 420 us or more after the last club flash.
- If no edge came until `ball_predict_us` after the detection, the club flashes stop and the ball flashes start at that time, with the same gap. The record tells the start in `ball_start`: `"mic"` or `"predicted"`. A later edge does not change the flashes. The record has its time if it comes within `mic_wait_ms`.
- If `ball_predict_us` is 0 or later than `mic_wait_ms`, and no edge comes within `mic_wait_ms` after the detection, the shot has no ball flash. The record tells it in `flash_error`.
- A shot that the microphone or `trig` started has no club flash and does not change.
- Each club flash is one call of `strobe_flash()`. The strobe module examines its rules each time. If it refuses a flash, the record has the reason in `club_flash_error`.
- With a short `lockout_ms`, the club flashes of a shot can use the budget of rule R15 for its ball flashes. In a model with 16 + 16 flashes, 400 ms and 500 ms were sufficient, and 300 ms was not.
- Use the club flashes with cameras in the stream mode and `camera_sync delay`. `camera_sync strobe` is permitted, but for cameras in the trigger mode it is not useful: one exposure usually ends before the ball flashes.
- 0.12.0 to 0.14.0: before you use the club flashes, set `mic_wait_ms` to 150 and `radar_post_ms` to 200. From 0.15.0, the default `mic_wait_ms` is 200, and 4 club flashes are on by default (the impact came 47 ms to 106 ms after the detection on the bench).

### The times from the club speed (0.13.0)

**This function ran on a rev N board on 29 December 2026: 13 real chip shots with `club_flash_count` 4, `mic_wait_ms` 150 and `impact_margin_us` 0 (issue #546).** The radar speed was 8.8 m/s to 13.8 m/s. The predicted time started the ball flashes in 9 shots. In 8 of these, a microphone edge came later: 5 ms to 30 ms after the predicted time. One shot had no edge. No full swing ran. [The controller link](../docs/controller-link.md), section 14, gives the complete rules. [The radar test bench](../docs/radar-detector-bench.md), section 10, gives the method and its limits.

- With `club_auto` 1 and `radar_detector` 1, the reader task of the radar measures the club speed in the 30 ms after the detection that started the shot. `club_speed()` in `main/club_logic.c` then sets the times of the flashes.
- The predicted time of the impact replaces `ball_predict_us` (0 still switches the predicted start off). The last club flash comes one period before the predicted time. A table gives the period of the club flashes and the count and the period of the ball flashes. `flash_count` and `club_flash_count` are the largest numbers.
- `impact_margin_us` makes only the predicted start of the ball flashes later: the predicted time plus the margin. A microphone edge until then starts the ball flashes. If this start is later than `mic_wait_ms`, there is no predicted start. With the default 0, the predicted start came before the microphone edge in 12 of 19 recorded hits (calculated, controller link, section 14.5). The owner selects the value after bench tests.
- No club flash comes before the speed is known, approximately 31 ms after the detection. A microphone edge before it starts the ball flashes with `flash_count` and `flash_period_us`.
- With no speed, or with no valid predicted time, the settings give the times. `impact_pred_us` in the record is then `null`.
- The table uses 1.53 x the radar speed (0.13.0 to 0.15.1: 1.7). The recorded chips gave this factor, with a standard deviation of 9 %. Nobody measured it for a full swing.
- The table of 0.16.0: below 8 m/s 8 ball flashes 8500 us apart, 8 m/s to 10 m/s 7 flashes 4400 us apart, 10 m/s to 25 m/s 8 flashes 3500 us apart, 25 m/s to 30 m/s 8 flashes 2000 us apart, 30 m/s or more 8 flashes 1500 us apart. These are speeds of the club: 30 m/s is 19.6 m/s on the radar.
- The table of 0.15.1 (issue #643; [controller link](../docs/controller-link.md), section 14.2): below 8 m/s 8 ball flashes 8500 us apart, 8 m/s to 10 m/s 7 flashes 4400 us apart, 10 m/s to 25 m/s 8 flashes 3500 us apart, 25 m/s or more 8 flashes 2000 us apart. The reason for 3500 us is a calculation with synthetic shots and a simple model of the bounce ([test bench](../docs/radar-detector-bench.md), section 10.1). No real record has 3500 us.
- Set `mic_wait_ms` to 150 and `radar_post_ms` to 200, as for the club flashes. `set club_auto 1`, `set impact_margin_us` and `set radar_detector 1` give a warning if `mic_wait_ms` is less than 140 ms plus `impact_margin_us`. With a margin of more than 10000, 150 ms is thus too short.

### The times from the radar curve (0.14.0)

**14 swings used this function on hardware, with firmware 0.14.0 on 30 December 2026. The changes of 0.15.0 did not run on hardware.** [The controller link](../docs/controller-link.md), sections 15 and 16, gives the complete rules. [The design](../docs/radar-impact-prediction.md) gives the method.

- With `club_auto` 2 and `radar_detector` 1, the reader task of the radar fits a curve to the radar data after the detection. The curve gives the time of the pass of the club at the radar and the speed. The predicted time of the impact is the pass time plus `impact_offset_mm` / speed: approximately 4 ms with 50 mm and 12 m/s.
- `club_curve()` in `main/club_logic.c` uses each new estimate until the ball flashes start. Then the estimate is frozen: `club_pass_us`, `club_speed_mps` and `impact_pred_us` in the record are of the estimate that the ball flashes used, because the app learns `impact_offset_mm` from them. The club flashes that remain move with the prediction. The last one comes one period before the predicted impact. The estimate can be known only 8 ms to 16 ms before the impact, so frequently fewer club flashes come than `club_flash_count`. The ball flashes always have the priority.
- A microphone edge that comes more than `mic_early_us` before the predicted impact does not start the ball flashes. The record counts it, and the microphone listens again 2 ms later.
- With no estimate, the wait ends 140 ms after the detection (first value; 0.14.0: 100 ms), and the settings give the times. A microphone edge before it starts the ball flashes. `ball_predict_us` starts nothing before the end of the wait.
- A microphone edge from `mic_early_us` before the predicted impact to `impact_margin_us` after it starts the ball flashes. With no such edge, they start at the predicted impact plus the margin.
- Set `mic_wait_ms` to 200 and `radar_post_ms` to 200. The firmware gives a warning if `mic_wait_ms` is less than 160 ms plus `impact_offset_mm` / 3.68 plus `impact_margin_us` (173.6 ms with 50 mm and a margin of 0). 3.68 m/s is the lowest speed of the fit (0.14.0: 6.44 m/s).
- For slow chips, `radar_min_hz` must be 938 to 1125. With 1500, the detector finds them late or not at all. Do not use a lower value ([test bench](../docs/radar-detector-bench.md), section 11.6).
- **Limit of 0.14.0 to 0.15.1: approximately 17 m/s of radar speed.** The fit gave 17.48 m/s at most. Section "Full swings" gives the change of 0.16.0. The records of the bench go only up to 15.3 m/s. Full swings are not tested.

### Full swings (0.16.0)

**No full swing was recorded. The results come from recorded chips that a tool plays faster** ([test bench](../docs/radar-detector-bench.md), section 11.7). [The controller link](../docs/controller-link.md), section 17, gives the rules.

- The fit has reference speeds of 4 m/s to 34 m/s (before: 19). The highest estimate is 31.28 m/s on the radar. With the ratio of the recorded chips (1.53) this is 48 m/s for the club, but the ratio of a full swing is probably smaller: a driver is then beyond the end of the fit. The fit uses samples of 12 kHz: a speed above 33 m/s to 34 m/s is not visible for it (6 kHz is 37.3 m/s, and the filter starts before that).
- **For a full swing, the microphone is the start that you can rely on.** The first estimates of a fast swing are frequently those of a slow swing, and then no estimate comes. Before 0.16.0, such a prediction refused the edge of the impact as too early. Now an edge is refused only while the fit confirms the prediction: the last estimate is 8 ms old or newer, and it is not at the end of the table.
- If the ball flashes start before the window of such a prediction, the time from the detection to the start gives the row of the flash table: 1000 mm / time, in the speed scale of the radar. If this is more than the table has (a start less than 25.5 ms after the detection), the last row applies.
- **The predicted start can come before the impact of a full swing.** A real full downswing is longer than that of a chip, and the fit can then take it for a slow swing with an early pass. The replay of the chips cannot show this. In a model of a reviewer it occurs in a large part of the swings, and 0.16.0 is not better there than 0.15.1. An old prediction that the fit does not confirm any more also still starts the flashes.
- **Settings for full swings: the microphone alone starts the ball flashes.** `club_auto` 0, `ball_predict_us` 0, `flash_period_us` 1500, `flash_count` 8, and for the records `radar_pre_ms` 500. With no microphone edge, the shot then has no ball flash, and the club flashes come at fixed times. [The test bench](../docs/radar-detector-bench.md), section 11.8, gives the settings for full swings, for chips and for a microphone that gives no edge.
- In these two cases the `shot` record has `"club_fast":true`: `club_speed_mps` is too low, and `club_pass_us` is probably not correct. The app does not learn from such a shot. The field does not mark each wrong estimate: switch the learning of the distance off for full swings.
- `impact_offset_mm` can be from -300 to 400. Negative: the club hits the ball before it passes the radar.
- No default changes. A restart gives the same settings as 0.15.1.
- **To go back to 0.15.1:** set `impact_offset_mm` to 0 or more in the unit profile, then write the old firmware. 0.15.1 refuses a negative value.

### The ball gate and the watch frames (0.5.0)

The capture app uses these functions to find the ball on the tee ([controller link](../docs/controller-link.md), section 8). With the default settings they are off.

1. The user presses R. The app sends `ready`. The strobe arms (normal arm). With `ball_gate` 1, the ball gate is closed.
2. The sequencer makes the watch frames (rule R13). Frame i has its camera trigger at `start_us` + i x `period_us`, with `period_us` = 1000000 / `watch_hz`. Both camera trigger pins go high with one register write, for `trigger_high_us`, as for a shot.
3. Frame i gets a watch flash if `watch_flash_div` is more than 0 and i mod `watch_flash_div` is 0. The flash has the timing of a shot: `camera_sync strobe`: `flash_delay_us` after the two shutters are open (if they do not open in `shutter_timeout_us`, no flash, and the count `no_shutter` increases); `camera_sync delay`: `camera_delay_us` after the camera trigger. The flash is one pulse of `watch_flash_width_us` through `strobe_watch_flash()` (rule R11). If rule R11 would move the flash more than 200 us after its planned time, the frame gets no flash and the count `late` increases. A flash that the firmware moves (200 us or less) is in the exposure only if the exposure is long enough: set the exposure of the cameras longer than the delay to the flash + 200 us + `watch_flash_width_us`. The firmware ignores the microphone and the radar for 1.5 ms after each watch flash, as for a shot flash.
4. If the firmware would trigger a frame more than a quarter period (`period_us` / 4) after its time on the schedule, it does not trigger it. It does not trigger the missed frames later. The index i continues to count by the schedule. Thus the app always finds the correct index of a frame from its time.
5. A trigger while the gate is closed is gated: the firmware does not start a shot. It records the time and the source (`radar`, `mic` or `manual`) of the last 64 gated triggers. The microphone then listens again at once. The radar detector listens again after 250 ms (first value), so that a person at the tee gives few gated triggers. This hold-off applies only while the gate is closed: when the gate opens, the radar detector listens at once. The count `gated` is a count of detections.
6. The app finds the ball and sends `ball present`. The sequencer stops the watch frames. It waits for the end of the last frame: the trigger is low, and the two shutters are closed or `shutter_timeout_us` has passed. It sends the `watch` stop record (if the watch frames run) and a `state` record. Then it opens the gate for `ball_hold_s`, but only if no `stop` or `disarm` came. The `ack` comes after the gate opened. The app treats the gate as open only after this `ack` with `ok` `true`.
7. The next trigger starts a shot. The gate closes at the start of the shot. After the lock-out, the watch frames start again.
8. If no shot starts in `ball_hold_s`, the gate closes and the watch frames start again. `ball absent` does the same.

- The sequencer never makes a watch frame while the gate is open. Thus the watch frames do not delay a shot.
- The firmware sends a `watch` tick record each second while the watch frames run. The bank voltage task (low priority) sends it, so a slow link does not delay a frame.
- `stop` and `disarm` stop the watch frames at once. They also operate while `ball present` waits for the last frame: the console reads the port during the wait. A `stop` or `disarm` that arrives in this time disarms at once, and the gate does not open.
- `ball present` waits a maximum of `trigger_high_us` + `shutter_timeout_us` + the time to the flash (`flash_delay_us` or `camera_delay_us`) + `watch_flash_width_us` + 50 ms. With the default settings this is 72 ms. If the last frame does not end in this time, the firmware refuses the command and the gate stays closed.
- Bench arm has no gate and no watch frames.

### The health in the hello record (0.9.0)

`app_main()` starts the parts one after the other. It keeps the result of each start and sends it in the field `failed` of the `hello` record. The field `reset` gives the reason of the last reset. `power_on` does not exclude a problem of the supply voltage: the ESP32-S3 gives the same value for a power cycle, for one type of reset because of a low supply voltage and for the super watchdog. A disturbance of the supply voltage can also give `unknown` ([controller link](../docs/controller-link.md), section 12.1). The firmware sends the record at start-up and after `info`. The console texts do not change. The start sequence, the strobe rules and the arm rules do not change: a failure in `failed` refuses no command that was permitted before.

A name in `failed` tells that the firmware could not start its own driver, timer, task or memory for that part. It does not tell that the part on the cable is good or bad: the radar, the microphone and the cameras give no answer that the start examines. A disconnected radar gives samples that are zeros or noise, and `failed` is empty. The field tells only the result of the start: a part can fail later, and `hello` does not tell it.

If `link` fails, the firmware sends no record and the console does not start. Thus the name `link` never comes in a record. It is in the list only so that the list is complete.

### The calibration frames (0.8.0)

The session calibration of the app needs pictures of a fixture on the mat. One longer flash is not possible: the board stops each flash after 40 us to 52 us. Thus a calibration frame has more than one flash in one exposure ([controller link](../docs/controller-link.md), section 11).

1. The app sends `ready` with `ball_gate` 1. The strobe arms and the ball gate is closed.
2. The app sends `calframes 8`. The console checks the command and answers at once. It does not wait for the frames.
3. The sequencer stops the watch frames (`watch` stop record with `"why":"calibration"`) and sends the `cal` start record.
4. The planned time of frame k is `start_us` + k x 255000 us. The camera trigger comes at this time, or 255000 us after the real camera trigger of the frame before it, the later one (`cal_frame_due_us()`). `start_us` is the latest of three times (`cal_start_us()`): 5 ms after the start record is made, 255 ms after the camera trigger of the last calibration frame of an earlier command, and one watch period after the camera trigger of the last watch frame. The camera trigger and the time of the flashes are those of a shot: `flash_delay_us` after the two shutters are open (`camera_sync strobe`), or `camera_delay_us` after the camera trigger (`camera_sync delay`). The flashes go through `strobe_cal_flash()` (rule R14).
5. After each frame, the sequencer sends a `calframe` record. After the last frame, it sends the `cal` end record. Then the watch frames start again: the first one comes one watch period or more after the camera trigger of the last calibration frame (`cal_watch_start_us()`).

- The triggers are 255 ms or more apart, not 250 ms, because the flashes follow the shutter signals and the strobe module knows the start of a sequence only as an estimate that is never early. The 5 ms are the margin to rule R14 (a) (first value).
- `stop`, `disarm`, a fault and the end of the arm time end the frames: the sequencer examines them in each wait, at least each 50 ms, and `stop` and `disarm` also in the busy wait immediately before a camera trigger. No camera trigger comes after that. The sequencer examines them one more time after the last frame: the `cal` end record then has `complete` `false`, also if each frame got its flashes. A flash sequence that runs is not cut: it ends as the sequence of a shot (10.5 ms with the default settings, 500 ms maximum).
- The ball gate stays closed. A trigger during the frames does not start a shot: it is gated and counted. `ball present` is refused: "Calibration frames are in progress."
- `ready`, `ready auto` and `ready extend` change the end of the arm time, as in READY. `calframes` never changes it.
- A late frame moves the frames after it by the same time. If a frame after frame 0 would be triggered more than 62.5 ms after its due time (first value), the frames end. Frame 0 is never too late: a slow link at the `cal` start record only moves the frames. A delay can occur if the link is slow (a dump) or if the sequence is long.
- If the flashes of a frame would start less than 251 ms after the start of the last sequence (for example, the shutters of the frame before opened late), the sequencer waits until that time, 5 ms at most (`cal_flash_plan()`, first value). `stop` and `disarm` end this wait at once. If 5 ms are not sufficient, the frame gets no flash (`flash_error`: "The calibration flashes would start less than 250 ms after the last calibration frame.") and the next frames come. This is not the protection: the strobe module decides each sequence with rule R14.
- A flash sequence of more than approximately 300 ms makes the next frame too late. Then one command gives one frame only.
- The exposure of the cameras must be longer than `flash_delay_us` + (`cal_flash_count` - 1) x `cal_flash_period_us` + `cal_flash_width_us`: 10 740 us with the default values, plus a margin of 100 us. The flag `flashes_in_exposure` of the `calframe` record gives the result.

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

One measurement exists (firmware 0.9.0, 27 December 2026, cameras in the stream mode, issue #37): the first flash came 0.26 ms after the microphone edge in one real hit, and 0.27 ms to 0.31 ms after the trigger. Nobody measured the other values.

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

Result: a complete record goes to the computer. `shutter_a_seen` and `shutter_b_seen` are `false`. `flashes_in_exposure` is `null` (0.12.0, with `camera_sync delay`; before: `false`). The radar data are zeros or noise. The flash command (GPIO8) gives 8 pulses of 12 us, 1750 us apart (the default pattern of 0.6.1; 0.6.0: 3 pulses, 1500 us apart). Examine them with a logic analyser.

The steps 2 to 4 are not in the brief of the lead. The brief gives only GPIO10, `ready bench 60`, `set camera_sync delay` and `trig`. Those four steps also give a record, but false triggers can occur before the `trig` command.

## The missed-shot dump

The file `main/dump.c` has the command `dump [seconds]` ([controller link](../docs/controller-link.md), section 7.6).

1. The console task checks the command. It records the time of the command, the sequencer state and the settings. It sends the `ack` record.
2. The dump task (low priority) waits until the radar data of the time of the command is in the ring buffer (300 ms maximum).
3. It sends `dump`, the `dump_radar` records (450 samples each, the oldest first), the `dump_det` records (200 values each), the `dump_gated` record (0.5.0) and `dump_end`.

- The sequencer, the radar, the strobe monitor and the console continue during the dump. `stop` and `disarm` operate in the console task, which has a higher priority than the dump task.
- The dump task makes each line in its own buffer. It holds the link lock only to write the line. After each line it waits while other records wait for the lock.
- The firmware refuses a second `dump` until `dump_end`.
- The dump stops with `complete` `false` if: the strobe monitor finds a fault; new radar data overwrites data that the dump did not send; one line takes more than 500 ms to write (first value), or no computer is connected; the link lock stays busy for 2 s.
- The other records (`fault`, `state`, the shot records, `ack`) wait a maximum of 600 ms for the link lock. This is longer than one line of the dump can hold the lock (500 ms). Thus a slow line of the dump does not cause the firmware to drop them. A static assert in `main/dump.c` keeps the two values in this order. A line of the dump that stalls does not cause the next record to drop.
- The lists in the `dump` record have limits, so that the line has less than 4000 characters: `mic_us` 64 (all events of the ring), `ignored` 32 (the newest in the window), `shots` 24 (the newest in the window). The worst line is 3979 characters (host test; 3846 in 0.4.0: the settings of 0.5.0 make it longer).
- 0.6.0: `mic_us` and `mic_blank_us` together have a maximum of 64 entries (one ring). `ignored` has a maximum of 31 entries, because the new setting makes the line longer. The worst line is 3987 characters (host test). 0.6.1: `ignored` has a maximum of 30 entries, because of the setting `mic_blank`. The worst line is 3968 characters (host test). 0.8.0: `ignored` has a maximum of 28 entries, because of the three settings `cal_flash_...`. The worst line is 3978 characters (host test). 0.11.0: `ignored` has a maximum of 24 entries, because of the six settings of the club detector. The worst line is 3968 characters (host test). 0.12.0: a line has less than 5000 characters. `ignored` keeps its maximum of 24 entries. The worst line is 4088 characters (host test). 0.13.0: the worst line is 4141 characters (host test), because of the two new settings.
- A window that starts before the start-up of the controller starts at the first sample.

PSRAM use: ring buffer 3200 blocks of 1944 bytes (6 220 800 bytes), two window buffers (579 840 bytes), dump detector buffers (24 012 bytes). Total 6 824 652 bytes, approximately 6.5 MiB of the 8 MiB. Firmware 0.5.0 does not change the PSRAM use. It uses approximately 3.9 kB more internal RAM (static data: the ring of the gated triggers, the gated triggers of the dump, the receive buffers of the console). Firmware 0.11.0 does not change the PSRAM use. The club detector and its state (`radar_run_t`, static data) use 8232 bytes of internal RAM.

0.5.0: after the `dump_det` records and before `dump_end`, the dump task sends one `dump_gated` record with the gated triggers of the window (all that are in the ring of 64, the oldest first, also an empty list). Its worst line is 2081 characters (host test).

### Bench test of protocol version 2

Do this test only on a controller board without the timing and strobe board. Do the steps 1 to 5 of the procedure above first. Type the lines exactly as shown, with the `@`. The firmware does not echo a line that starts with `@`.

1. Type `@1 clock`. Result: an `ack` record with `"cmd":"clock"`, `"ok":true` and `now_us`.
2. Type `@2 get`. Result: an `ack` record with `settings` and `ranges`. `auto_limit_s` is 3600.
3. Type `@3 ready auto 60`. Result: `"ok":false`. An automatic extension cannot start an arm.
4. Type `@4 dump 2`. Result: an `ack` record, then `dump`, 214 `dump_radar` records, 2 `dump_det` records, one `dump_gated` record (0.5.0) and `dump_end` with `"complete":true`. Without the radar, the samples are zeros or noise. Read `send_ms`.
5. Type `@5 dump 10`, and immediately after it `@6 dump 1`. Result: the second dump is refused (`"ok":false`). `dump_end` of the first dump has `radar_chunks` 1067 if the radar runs. Record `send_ms`: it gives the speed of the link.
6. During a third `dump 10`, type `stop`. Result: the console shows "Disarmed" immediately. The dump continues.
7. Type `ready bench 60`. Then type `@7 ready 60`. Result: `"ok":false`. A bench arm cannot be extended. Type `stop`. Result: a `state` record with `"fault":false`.
8. Type `info`. Result: a `hello` record with `"proto":11` (firmware 0.15.0 to 0.16.0; firmware 0.14.0 gave 10, firmware 0.13.0 gave 9, firmware 0.12.0 gave 8, firmware 0.9.0 to 0.11.0 gave 7, firmware 0.8.0 gave 6, firmware 0.7.0 gave 5, firmware 0.6.0 and 0.6.1 gave 4, firmware 0.5.0 gave 3, firmware 0.4.0 gave 2), `now_us`, `boot` and `"ring_s":16`. Push the reset button and type `info` again. `boot` must have a different value.
9. Optional, for the extension rules: replace the jumper on GPIO10 with a voltage divider from 3V3 (10 kOhm from 3V3 to GPIO10, 12 kOhm from GPIO10 to GND). The firmware then reads a bank voltage of approximately 13.8 V. Type `@8 ready 30`, then `@9 ready auto 60`, then `@10 ready 20`. Each extension gives a `state` record with the new `seconds`. Type `@11 set auto_limit_s 5`, wait 6 s, type `@12 ready auto 30`. Result: `"ok":false`. Type `stop`.
10. Dump during a shot with the largest radar window. Type `set radar_pre_ms 500` and `set radar_post_ms 1000`. Type `ready bench 60`. Type `@13 dump 10`, and immediately after it `trig`. Result: the lines of the shot (`shot`, 160 `radar` records and 2 `shot_det` records if the radar runs, and `shot_end`) and the lines of the dump come in mixed order. No line of the shot is missing: `shot_end` gives the numbers of records. The dump ends with `"complete":true`. If the link is slow, the shot can hold the link for more than 2 s. Then the dump ends with `"complete":false` and the reason "The link was busy for more than 2 s.". This result is permitted. Record `send_ms` and the reason. Type `stop`. Type `set radar_pre_ms 50` and `set radar_post_ms 100` (the default values).

### Bench test of protocol version 3 (0.5.0)

Do this test only on a controller board without the timing and strobe board. The steps 1 to 10 do not arm the strobe. Type the lines exactly as shown, with the `@`.

1. Type `@1 get`. Result: an `ack` record. `settings` has `"watch_hz":0,"watch_flash_div":0,"watch_flash_width_us":12,"ball_gate":0,"ball_hold_s":120`. `ranges` has `"watch_hz":[0,20],"watch_flash_div":[0,20],"watch_flash_width_us":[1,40],"ball_gate":[0,1],"ball_hold_s":[10,600]`.
2. Type `@2 set watch_hz 19`. Result: `"ok":true`. The text ends with "The value applies from the next arm.".
3. Type `@3 set watch_flash_div 1`. Result: `"ok":false`, "Refused: watch_flash_div x 1000000 / watch_hz must be 101000 us or more (rule R11: less than 10 watch flashes per second). Lower the rate first.".
4. Type `@4 set watch_flash_div 2`. Result: `"ok":true`. Then type `@41 set watch_hz 20`. Result: `"ok":false` (exactly 10 watch flashes per second).
5. Type `@5 set ball_gate 1`, then `@6 set ball_hold_s 9`. Result: `"ok":true`, then `"ok":false` (the range is 10 to 600).
6. Type `@7 ball present`. Result: `"ok":false`, "Refused: The sequencer is IDLE. The ball gate is only in a normal arm.".
7. Type `@8 ball absent`. Result: `"ok":true`, "The ball gate was not open.".
8. Type `@9 ball`. Result: `"ok":true`. The text shows "Ball gate none", "Watch frames not running (settings: watch_hz 19, watch_flash_div 2, ball_gate 1)" and the counts.
9. Type `info`. Result: a `hello` record with `"fw":"0.16.0"` and `"proto":11` (firmware 0.5.0 gave `"fw":"0.5.0"` and `"proto":3`).
10. Type `@10 set watch_hz 0`, `@11 set watch_flash_div 0` and `@12 set ball_gate 0`. Result: `"ok":true` for each. The settings are the default values again.

Optional, for the watch frames. Do these steps only on a controller board without the timing and strobe board. Install the voltage divider of step 9 of the test of protocol version 2 (approximately 13.8 V). Do the steps 1 to 5 of the bench procedure with nothing attached. Connect a logic analyser to GPIO8, GPIO17 and GPIO11.

11. Type `set watch_flash_div 2`, `set watch_hz 19`, `set ball_gate 1` and `set ball_hold_s 10`.
12. Type `ready 60`. Result: a `state` record with `"gate":"closed","watch":true`, then a `watch` start record with `"period_us":52631`, then a `watch` tick record each second (`frames` increases by 19, `flashes` by 9 or 10 each second, `late` stays 0). GPIO17 and GPIO11: a pulse of 1 ms each 52.6 ms. GPIO8: a pulse of 12 us each 105.3 ms, 2 ms after every second camera trigger.
13. Type `@13 set watch_hz 5`. Result: `"ok":false`, "Refused: change the watch settings while the strobe is disarmed.".
14. Type `@14 trig`. Result: `"ok":false`, "Refused: The ball gate is closed. The trigger is gated and counted.".
15. Type `@15 ball present`. Result: a `watch` stop record with `"why":"ball present"` and `"gated":1`, a `state` record with `"gate":"open","watch":false`, then the `ack` with "Ball gate open for 10 s.". GPIO8, GPIO17 and GPIO11 stop.
16. Wait 10 s. Result: a `state` record with `"gate":"closed","watch":true`, and a `watch` start record.
17. Type `@16 ball present`, then `trig`. Result: a shot (`shot` record with `"gate":"open"`). After the lock-out: a `state` record with `"gate":"closed","watch":true` and a `watch` start record.
18. Type `@17 trig`, then immediately `@18 dump 2`. Result: `"ok":false` for `trig` (the gate is closed again). Before `dump_end`, a `dump_gated` record has `"gated":[[<time>,"manual"]]`.
19. Type `stop`. Result: a `watch` stop record with `"why":"stop"`, then a `state` record with `"state":"idle"`. Then type `set ball_gate 0`, `set watch_hz 0` and `set watch_flash_div 0`. Each `set` waits until the sequencer is IDLE (2.5 s maximum), so all three operate also when you type them immediately after `stop`.

### Bench test of protocol version 4 (0.6.0 and 0.6.1)

Do this test only on a controller board without the timing and strobe board. Do the steps 1 to 5 of the bench procedure with nothing attached first. This test does not examine the blank intervals: they need flashes and the microphone of the timing and strobe board.

1. Type `@1 get`. Result: an `ack` record. `settings` has `"mic_blank_after_us":0,"mic_blank":0` (0.8.0: the settings `cal_flash_...` follow; 0.6.0: `"mic_blank_after_us":1500`). `ranges` has `"mic_blank_after_us":[0,20000],"mic_blank":[0,1]`.
2. Type `@2 set mic_blank_after_us 20001`. Result: `"ok":false`. Type `@3 set mic_blank_after_us 300`. Result: `"ok":true`.
3. Type `radar`. Result: the line "Microphone blank" shows 0 marks and 0 sequences with a late start.
4. Type `ready bench 60`, then `trig`. Result: a `shot` record with `"mic_blank_us":null,"mic_blanked":0` (0.12.0 and 0.13.0: the fields of the club flashes and of the club speed follow). Type `stop`.
5. Type `@4 dump 2`. Result: the `dump` record has `"mic_blank_us":[]` after `mic_us`.
6. Type `@5 set mic_blank_after_us 0` (the default value of 0.6.1).
7. 0.6.1: type `@6 set mic_blank 2`. Result: `"ok":false`. Type `@7 set mic_blank 1`, then `@8 set mic_blank 0` (the default value). Result: `"ok":true` for each.

On the first board with the timing and strobe board, set the exposure of the cameras to 12 462 us or more (plus a margin of 100 us) for the default pattern of 0.6.1: `flash_delay_us` 200 us + 7 x 1750 us + `flash_width_us` 12 us ([the controller link](../docs/controller-link.md), section 9.5). Each `shot` record must have `flashes_in_exposure` `true`. Measure the false edges that a flash causes on GPIO18. If a flash causes false edges, set `mic_blank` to 1 and set `mic_blank_after_us` ([the hardware interface document](../docs/hardware-interface.md), section 7). After many shots, type `radar`. The number of sequences with a late start must be 0. If it is not 0, increase the margin of 200 us in `main/blank_logic.h`.

### Bench test of protocol version 5 (0.7.0)

Do this test only on a controller board without the timing and strobe board. Do the steps 1 to 5 of the bench procedure with nothing attached first. The steps 1 to 6 do not make a normal arm.

1. Type `@1 ready extend 60`. Result: an `ack` record with `"cmd":"ready"` and `"ok":false`, "Refused: An extend-only command cannot start an arm. Use 'ready [seconds]'.". Type `status`: the strobe is not armed. GPIO9 stays low.
2. Type `@2 ready extend`. Result: the same refusal.
3. Type `@3 ready extend 0`, then `@4 ready extend 601`. Result: `"ok":false` for each, "Refused: The arm time must be a whole number of seconds from 1 to 600.".
4. Type `@5 ready extend 60 60`. Result: `"ok":false`, "Refused: Too many arguments. Use: ready [seconds], ready bench [seconds], ready auto [seconds] or ready extend [seconds].".
5. Type `ready bench 60`, then `@6 ready extend 60`. Result: `"ok":false`, "Refused: A bench arm cannot be extended.".
6. Type `stop`, then immediately `@7 ready extend 60`. Result: `"ok":false`. GPIO9 stays low.

Optional, for a normal arm. Install the voltage divider of step 9 of the test of protocol version 2 (approximately 13.8 V).

7. Type `ready 30`, then `@8 ready extend 60`. Result: a `state` record with `"seconds":60`, then the `ack` with `"ok":true` and "User extension: the strobe stays armed for 60 s from now.".
8. Type `stop`, then immediately `@9 ready extend 60`. Result: `"ok":false`. The text is "Refused: The strobe is not armed." or the text of step 1. No `state` record with `"state":"ready"` comes. GPIO9 stays low.
9. Type `ready 5`. Wait until the arm time ends, then type `@10 ready extend 60`. Result: `"ok":false`, the text of step 1.
10. Type `ready 60`. Remove the voltage divider from GPIO10 (put the jumper to GND back) and wait for the `fault` record. Then type `@11 ready extend 60`. Result: `"ok":false`. GPIO9 stays low.

The steps 11 to 16 also need a normal arm. Keep the voltage divider of step 7 (install it again after step 10; if `status` shows a latched fault, restart the controller). Connect a logic analyser to GPIO8 and GPIO9. For the steps 12 to 15, send the commands with a program: a person is too slow.

11. Type `ready 30`, then `@12 ready extend 60`. Measure GPIO9. Result: GPIO9 goes low 60 s after the extension, not 30 s after the arm.
12. Type `ready 60`. Send `@13 ready extend 60` and immediately after it `@14 stop`. Measure the time from the `stop` line to the low level of GPIO9. Do it again while `dump 10` runs, and again with a program that does not read the port. Result: GPIO9 goes low each time. Write down the times: nobody measured them. The limit from the source code is 1.6 s (controller link, section 10.4).
13. Type `set camera_sync delay`, then `ready 60`. Send `trig` and immediately after it `@15 ready extend 60`. Do it again with the command in the lock-out (500 ms after the shot). Compare GPIO8 with a shot without the command. Result: the same 8 pulses of 12 us, 1750 us apart, and no other pulse. Then type `stop` and `set camera_sync strobe`.
14. Type `ready 60`, then `@16 ready extend 60`. Result: `"ok":true`. Then remove the voltage divider from GPIO10 (put the jumper to GND back). Result: a `fault` record comes and GPIO9 goes low, as without the extension. Install the voltage divider again.
15. Send `ready 5`, and `@17 ready extend 5` in the last 50 ms of the arm time. Do this many times with small changes of the time. Result, each time: an extension with `"ok":true` and GPIO9 stays high, or `"ok":false` and GPIO9 goes low. GPIO9 never goes from low to high after the command.
16. Type `set auto_limit_s 5`, `ready 30` and `@18 ready extend 30`. Wait 6 s, then type `@19 ready auto 30`. Result: `"ok":false`, "Refused: The last user extension is more than auto_limit_s ago. Push a key, or type 'ready [seconds]'.". Type `stop`, then `set auto_limit_s 3600`.

### Bench test of protocol version 6 (0.8.0)

Do this test only on a controller board without the timing and strobe board. Do the steps 1 to 5 of the bench procedure with nothing attached first. The steps 1 to 6 do not make a normal arm.

1. Type `@1 get`. Result: `settings` has `"cal_flash_count":8,"cal_flash_width_us":40,"cal_flash_period_us":1500`. `ranges` has `"cal_flash_count":[1,16],"cal_flash_width_us":[1,40],"cal_flash_period_us":[401,100000]`. From 0.11.0, the settings of the club detector and of the club flashes follow.
2. Type `@2 set cal_flash_width_us 41`, then `@3 set cal_flash_period_us 439`. Result: `"ok":false` for each.
3. Type `@4 calframes`. Result: `"ok":false`, "Refused: The sequencer is IDLE. A calibration frame is only in a normal arm.".
4. Type `@5 calframes 9`. Result: `"ok":false`, "Refused: The number of calibration frames must be a whole number from 1 to 8.".
5. Type `ready bench 60`, then `@6 calframes`. Result: `"ok":false`, "Refused: A bench arm has no calibration frames.". GPIO8 stays low.
6. Type `stop`.

Optional, for the frames. Install the voltage divider of step 9 of the test of protocol version 2 (approximately 13.8 V). Connect a logic analyser to GPIO8, GPIO9, GPIO17 and GPIO11. Set `camera_sync` to `delay`.

7. Type `set ball_gate 1`, then `ready 60`, then `@7 calframes 8`. Result: the `ack` with "Calibration frames: 8, 8 flashes of 40 us, 1500 us apart.", a `cal` start record, 8 `calframe` records and a `cal` end record with `"frames":8,"flashes":64,"complete":true,"reason":null`. GPIO17 and GPIO11: 8 pulses, 255 ms apart (some microseconds more; a late frame moves the frames after it). GPIO8: 8 sequences of 8 pulses. Measure the longest pulse (40 us or less) and the shortest time between the starts of two sequences (250 ms or more). ARM (GPIO9) does not change.
8. Immediately after it, type `@8 calframes 8`, then `@9 calframes`. Result: the `ack` of `@8` with `"ok":true`. `@9` is refused: "Refused: Calibration frames are in progress.". When the frames of `@8` ended, type `@10 calframes`. Result: "Refused: No more calibration frames are permitted in this 60 s (16 in each 60 s).".
9. Type `stop`, then `ready 60`, then `@11 calframes`. Result: the same refusal as `@10`: a new arm does not give a new limit.
10. Wait 60 s after the last sequence of step 8. Type `ready 60`, then `@12 calframes 8`, and `stop` during the frames. Result: no new sequence starts on GPIO8 and no new camera trigger comes on GPIO17 and GPIO11 after `stop`. A sequence that runs goes to its end (10.5 ms with the default pattern, 500 ms at most with the longest permitted sequence), as the sequence of a shot (issue #192). GPIO17 and GPIO11 are low and stay low, also if `stop` came during a frame. A `cal` end record has `"complete":false` and "The command 'stop' was given.". Then a `state` record has `"state":"idle"`.
11. Wait 60 s. Type `ready 10`. Prepare the line `@13 calframes 8`, and send it approximately 9 s after `ready` (the 8 frames take 1.8 s). Result: the frames end at the end of the arm time, thus fewer than 8 `calframe` records come. The `cal` end record has `"complete":false` and "The strobe is disarmed (the arm time ended, or a disarm occurred).". Then a `state` record has `"state":"idle"`. ARM (GPIO9) goes low 10 s after `ready`, or at the end of the sequence that runs at that time. No pulse comes on GPIO8 after ARM is low. If the answer is "Refused: The sequencer is IDLE. A calibration frame is only in a normal arm.", the line came too late: do the step again.
12. The densest pattern. Wait 60 s. Type `set cal_flash_count 16`, `set cal_flash_period_us 440`, `ready 60` and `@14 calframes 8`. Result on GPIO8: 8 sequences of 16 pulses; each pulse 40 us or less; 400 us or more from the end of one pulse to the start of the next; 250 ms or more from the start of one sequence to the start of the next.
13. The end of the arm during a sequence. Wait 60 s. Type `set cal_flash_period_us 33000` (one sequence takes 495 ms) and `ready 60`. Send `@15 calframes`, and `stop` approximately 0.2 s after it. Result: the sequence that runs goes to its end, then ARM (GPIO9) goes low. Measure the time from `stop` to the last pulse and to ARM low: 500 ms or less. No pulse comes after ARM is low. Do it again with `disarm` (type `ready 60` first). Then do it with the end of the arm time: type `ready 5`, and send `@16 calframes` approximately 4.8 s after it. Then type `set cal_flash_period_us 1500` and `set cal_flash_count 8`, and do the step with this pattern: a sequence takes 10.5 ms, thus use `calframes 8` and repeat until a `stop` comes during a sequence (rule R14 permits two such commands in each 60 s).
14. The gate. Wait 60 s. Connect the microphone and the radar, type `set mic_enable 1`, `ready 60` and `@17 calframes 8`. During the frames, type `trig`, make a noise near the microphone and move a hand in the radar beam. Result: no `shot` record. The answer to `trig` is "Refused: The ball gate is closed. The trigger is gated and counted.". Immediately after the `cal` end record, type `ball present`. Result: no shot starts from the old triggers. Type `stop`.
15. The camera triggers around a command. Wait 60 s. Type `set watch_flash_div 2`, `set watch_hz 19`, `ready 60` and `@18 calframes 8`. Measure the times between the camera triggers on GPIO17 and GPIO11 before and after the command. Result: 52.6 ms or more from the last watch trigger to the first calibration trigger, and from the last calibration trigger to the first watch trigger. With the cameras connected, they must give a frame for each trigger. Type `stop`, then `set watch_hz 0`.
16. A latched fault. Type `ready 60`, then remove the voltage divider from GPIO10 (put the jumper to GND back) and wait 2 s. Result: a `fault` record and GPIO9 low. Type `ready 60`, then `@19 calframes`. Result: each is refused, and no pulse comes on GPIO8. Restart the controller.

On the first board with the timing and strobe board: measure the time from the shutter signal to the first calibration flash, the time between the sequences, and the bank voltage after 8 frames. Do it with the default pattern and with 16 flashes, 440 us apart. With 16 flashes, also examine the flash limiter (each light pulse 52 us or less), and make sure that no low-voltage fault occurs. Nobody measured the radiation of the calibration flashes: section 2.5 of the safety document is a calculation. Read [the safety document](../../docs/safety.md), section 2.5, first.

### Bench test of protocol version 7 (0.9.0)

Do this test only on a controller board without the timing and strobe board. It does not arm the strobe.

1. Push the RESET button, open the port and type `info`. Result: a `hello` record that ends with `"reset":"power_on","failed":[]}`. The RESET button of the board pulls the pin EN low, and the ESP32-S3 gives the same reason for it as for a power cycle. This is from the documents of the chip: record the word that comes.
2. Disconnect all USB cables, connect the cable again, open the port and type `info`. Result: `"reset":"power_on"`, and a different `boot` value.
3. Load the firmware again with `flopshot-firmware-update`. Then type `info`. Record the word: `"usb"` or `"power_on"` is expected (esptool resets the chip through the USB port).
4. Type `info` two times. Result: `boot`, `reset` and `failed` do not change.
5. Start the capture app with this controller. Result: no message about a start failure or about the reset. The tab "Firmware" shows the reset reason.
6. Optional, with the radar and the microphone disconnected: push RESET and type `info`. The expected result is `"failed":[]` (section "The health in the hello record").

No step makes a start fail. Nobody has a method for this without a change of the firmware.

### Bench test of rule R15 (0.10.0)

**WARNING: THE STEPS 5 TO 7 GIVE INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../../docs/safety.md), SECTIONS 2 AND 2.6, FIRST. KEEP 100 MM OR MORE BETWEEN THE EMITTERS AND THE EYES.**

The criterion of this test is: 32 flashes are given, flash 33 is refused, and no fault occurs. It is not the criterion of issue #506 ("the bank voltage stays above 13.0 V"): with 40 us, the bank voltage goes below 13.0 V with the patterns that a shot needs (calculated, the safety document, section 2.6). The limit of 13.0 V applies to the start of an arm (rule R6), not to the flashes.

Do the steps 1 to 4 on a controller board without the timing and strobe board, with a bench arm and an empty bank (GPIO10 connected to GND). Connect a logic analyser to GPIO8. Send the commands of one step with a program, less than 100 ms apart: a person is too slow.

1. Type `arm bench 60`. Send `@1 flash 16 12 1750`, then `@2 flash 16 12 1750`. Result: two `ack` records with `"ok":true`, and 32 pulses on GPIO8.
2. Wait 1 s: the 32 flashes of step 1 also count for rule R15. Then send `@3 flash 16 12 1750`, `@4 flash 16 12 1750` and `@5 flash 1`. Result: `@5` has `"ok":false` and "Refused: More than 32 shot flashes in 500 ms are not permitted. Wait, then try again.". GPIO8 has 32 pulses.
3. Wait 1 s. Send the first two commands of step 2, then `disarm`, `arm bench 60` and `flash 1`. Result: `flash 1` is refused. A new arm does not give a new limit.
4. Wait 1 s, then type `status`. Result: "Shot flashes   0 in the last 500 ms (32 at most)".

On the timing and strobe board, with a normal arm:

5. Send `flash 16 12 1750` two times. Measure the bank voltage at TP1 with an oscilloscope, or read it immediately after with `bank`. Compare it with the table of the safety document, section 2.6. Result: no fault.
6. Do step 5 again with 40 us. **The calculated bank voltage goes below 13.0 V in this step** (approximately 10 V). Result: no fault, and the bank is above 13.0 V again after approximately 0.1 s.
7. Wait 1 s between two steps, and compare the light pulses of the first and of the last flash.

Result of 27 December 2026: rev N board, local build of commit c67a8d97 with ESP-IDF 5.5.6, normal arm, bank 14.80 V. A script sent the commands of one step together. The count of the flashes is from `status` ("Flashes sent").

- 2 x 16 flashes of 12 us, 1750 us apart, then `flash 1`: 32 flashes given, flash 33 refused with the text of R15, no fault.
- 16 flashes of 20 us 3500 us apart, then 16 flashes 1750 us apart: 32 flashes given, no fault.
- 2 x 16 flashes of 40 us, 1750 us apart: 32 flashes given, no fault.
- 2 x 16 flashes, then `disarm`, `arm` and `flash 1`: refused. A new arm gives no new limit.
- `status` 1 s later: "0 in the last 500 ms (32 at most)".

The bank voltage from the command `bank`:

| Pattern | First reading (time after the start of the flashes) | 0.25 s | 0.45 s |
| --- | --- | --- | --- |
| 32 x 12 us | 14.20 V (184 ms) | 14.54 V | 14.76 V |
| 32 x 20 us | 13.84 V (204 ms) | 14.50 V | 14.76 V |
| 32 x 40 us | 13.67 V (187 ms) | 14.35 V | 14.77 V |

Not measured: the flash count with a logic analyser, the lowest bank voltage during the flashes (it needs an oscilloscope at TP1), and the light of the first and the last flash (step 7).


### Bench test of the club detector (0.11.0)

Steps 1 to 4 ran on 27 December 2026 (section "The club detector"). Nobody has done steps 5 and 6. Steps 1 to 5 do not arm the strobe.

1. Connect the radar. Wait 6 s after the start-up. Type `radar`. Result: the detector is v1. Record the longest and the mean step time, and the free stack. A step must be much shorter than 5 ms.
2. Type `set radar_detector 0`, then `radar`. Result: the detector is v0, and the step times are shorter. Type `set radar_detector 1`.
3. Type `set radar_max_hz 1600`. Result: refused (the band is less than 200 Hz).
4. Type `dump 10` two times. Result: `complete` is `true`, and `radar` shows 0 dropped blocks and 0 read errors.
5. Move a hand toward the radar and away from it. Type `dump 10`. The detector values must not be all 0.
6. With the strobe set up as [the safety document](../../docs/safety.md) tells, do swings, walks and waggles. Record the time from each detection to the microphone edge. The target is no detection in 20 of 20 movements that are not a swing.

### Bench test of the club flashes (0.12.0)

The strobe flashes in this test: obey [the safety document](../../docs/safety.md). Examine the bank voltage with `status` after each step.

1. With the strobe disarmed, type `set camera_sync delay`, `set mic_wait_ms 150`, `set radar_post_ms 200`, `set flash_count 8` and `set club_flash_count 4`.
2. Type `ready 60`. Move a hand quickly toward the radar and make no sound. Type `shot`. Result: 4 club flashes, the first one 30 ms after the radar detection, then 5 ms apart, and 8 ball flashes from 62 ms after the detection. The command shows "Flashes started by   predicted". If the record has a microphone edge near a club flash, the flash causes a false edge: write it down and stop the test.
3. Do step 2 again 10 times, also with `club_flash_count` 16 (7 club flashes then come before the predicted time). No shot must have a microphone edge. Then type `stop` and `set ball_predict_us 0`, and do step 2 again. Result: all the club flashes, no ball flash, and the text "No microphone edge came within mic_wait_ms." Type `stop` and `set ball_predict_us 62000`.
4. Do step 2 again and make a loud sound (for example hit a ball) while the hand moves. Result: no club flash after the microphone edge, and 8 ball flashes. The command shows "Flashes started by   mic" if the edge came 62 ms after the detection or earlier. Record the time from the edge to the first ball flash. It must be less than 1 ms.
5. Type `trig`. Result: 8 flashes, no club flash.
6. Hit a ball with `club_flash_count` 16 and `flash_count` 16. Result: `club_flash_error` and `flash_error` are `null`. Record the lowest bank voltage with an oscilloscope.
7. Type `stop`, then `set club_flash_count 4` (the default from 0.15.0).

**Result of 27 December 2026.** Rev N board, a local build of commit bbbfcbf9 (firmware 0.12.0 before `ball_predict_us`) with ESP-IDF 5.5.6 (0 warnings). Nobody was in the room, so noise made the radar starts (`radar_threshold` 1.5, `radar_blocks` 1, `radar_dir_ratio` 0). `camera_sync delay`, `mic_wait_ms` 150, microphone on, no sound.

| Test | Result |
| --- | --- |
| `club_flash_count` 4, 4 shots | 4 club flashes in each shot, 30.16 ms to 30.17 ms after the detection, then 5.00 ms apart (largest difference 0.02 ms). No ball flash, and `flash_error` tells that no edge came. |
| `club_flash_count` 16, 3 shots | 16 club flashes in each shot, from 30.17 ms to 105.05 ms. One flash was 0.77 ms late (105.82 ms). `club_flash_error` is `null`. |
| A false microphone edge from a club flash | None (`mic_us` is `null` in the 7 shots) |
| `club_flash_count` 0, a radar start | 8 ball flashes from 3.56 ms, as before |
| `club_flash_count` 0, `trig` | 8 flashes from 2.27 ms, as before |
| The end | Disarmed, no fault, bank 14.76 V |

Not measured: a shot with a microphone edge (the change to the ball flashes and its delay), the predicted ball flashes, images, a real swing, and the lowest bank voltage in a shot with 16 + 16 flashes.

### Bench test of the times from the club speed (0.13.0)

Nobody did this test as a whole. 13 real chip shots of 29 December 2026 give data for step 6 (issue #546): the microphone edge came 2.3 ms before to 30.2 ms after the predicted time (12 shots with an edge). The owner did not select `impact_margin_us` yet. The strobe flashes in this test: obey [the safety document](../../docs/safety.md).

1. With the strobe disarmed, type `set camera_sync delay`, `set mic_wait_ms 150`, `set radar_post_ms 200`, `set flash_count 8`, `set club_flash_count 4` and `set club_auto 1`. Result: no line with "Warning".
2. Type `ready 60`. Swing a club, or move a hand quickly toward the radar, and make no sound. Type `shot`. Result: "Club speed (radar)" and "Predicted impact" are in the text. The club flashes come before the predicted time, the first one 31 ms or more after the radar detection. The first ball flash comes at the predicted time. The period in the line "Flashes" is the period of the table.
3. Compare the predicted time with the formula: 7 + 676 / speed, in ms, from "Radar detection".
4. If a shot has no speed (a movement that is too short), the text has no line "Predicted impact". The first club flash then gives the time at which the speed is known: record its time after the detection. It must be less than 33 ms. A value of 40 ms tells that the radar task gave no answer.
5. Type `radar`. The step time (with the measurement of the club speed) must be less than 5 ms, and no blocks are lost.
6. Hit balls. Record `club_speed_mps`, `impact_pred_us` and `mic_us` of each shot. The difference of the last two is the error of the model. The owner selects `impact_margin_us` from these errors.
7. Type `stop`, `set radar_detector 0`, and do step 2 again. Result: the shot is the same as with `club_auto` 0. Type `stop`, `set radar_detector 1` and `set club_auto 0`.

### Bench test of the times from the radar curve (0.14.0)

Nobody did this test in full: 14 swings ran with 0.14.0 on 30 December 2026. The numbers are for 0.15.0. The camera preparation is the same as in the test above.

1. With the strobe disarmed, type `set camera_sync delay`, `set mic_wait_ms 200`, `set radar_post_ms 200`, `set club_flash_count 4` and `set club_auto 2`. Result: no line with "Warning". Type `set mic_wait_ms 150`. Result: a line with "Warning". Type `set mic_wait_ms 200`. Type `radar` after some swings: the longest step must be less than 5000 us (estimate: 2800 us).
2. Type `selftest`. Result: the measured widths and periods are correct, as with version 0.13.0. The CPU clock changed, and this step makes sure that the pulses did not.
3. Type `ready`, and make a swing with no ball and no sound. Result: `ball_start` is `"predicted"`, `club_pass_us` has a time, and `mic_early_ignored` is 0.
4. Do step 3 again with a sound immediately after the start of the downswing. Result: if the sound came more than `mic_early_us` before the predicted impact and after the first estimate, `mic_early_ignored` is 1 or more, and the ball flashes come at the predicted time.
5. Hit balls. Compare `impact_pred_us` with `mic_us`. The difference gives the correction of `impact_offset_mm`.
6. With the strobe armed and between two shots, type `set impact_offset_mm 60`. Result: "The value applies from the next shot.", and the strobe stays armed. The record of the next shot has 60. Type `set mic_early_us 7000`. Result: a refusal.
7. Type `stop`, `set impact_offset_mm 50`.

## Known limits

- 0.16.0: no full swing was recorded. The fast rows of the radar curve are a model. Nobody measured the step time of the radar with the larger table: an estimate is 3 ms to 3.3 ms of the 5 ms. Read it with the command `radar`. The ball flashes 1500 us apart never ran with a real ball.
- 0.15.1: nobody measured the new table of the flash periods. The row of 8500 us is for less than 4.7 m/s on the radar. With `club_auto` 2 the radar gives 3.68 m/s or more, thus only shots of 3.68 m/s to 4.7 m/s get this row. With `club_auto` 1 it gives 5.24 m/s or more, thus no shot gets it. In a calculation with 53 recorded shots of 30 December 2026, only 1 shot gets the row of 8500 us, 4 get 4400 us, 46 get 3500 us and 2 get 2000 us. The reason for 3500 us is synthetic shots with a simple model of the bounce: a bench session must check it with real chips that bounce. At 25 m/s or more (2000 us), a ball that bounces can still give a wrong speed. At 3500 us, two images of a ball slower than 12.2 m/s overlap (the diameter of the ball is 42.7 mm).
- 0.15.1: with the default settings and `impact_offset_mm` 50, the latest predicted start is 178.6 ms after the radar detection. The rows of 4400 us, 3500 us and 2000 us take 26.4 ms or less: their last flash comes 205 ms or less after the detection, in the window of the app (220 ms). **The row of 8500 us takes 59.5 ms and is not always in the window.** With the latest possible prediction, its last flash comes approximately 234 ms to 238 ms after the detection, and 5 or 6 of the 8 flashes are in the window. The images of the others are not in the record. No recorded swing does this: in the calculation with 53 shots, the latest last flash comes 165 ms after the detection. Thus the window stays 220 ms.
- 0.15.0: with the default `radar_min_hz` of 1050, a fast movement that is not a swing (a waggle) starts a shot more easily than with 1500 (the numbers are below, in "the waggles with 1050 Hz"). The 49 recorded swings had no detection too early. The owner accepts this risk for now (30 December 2026, issue #625): the default stays 1050. Nobody measured it with real waggles: the next live session must have this test.
- 0.15.0: the default `radar_post_ms` is 100: the radar data of the record can end before the impact of a slow swing. The start of the flashes does not need this data. For the radar plot and the ball speed from the radar, set 200.
- 0.15.0: in stream mode, the app keeps the camera frames until 220 ms after the radar detection (150 ms before issue #625). With the table of 0.15.0, the 8 ball flashes take 12.3 ms only for a fast club (14.7 m/s or more on the radar: 1750 us between the flashes). From 7.1 m/s to 14.7 m/s, 7 flashes take 26.4 ms. Below 7.1 m/s, 8 flashes take 59.5 ms (8500 us between them). In a calculation with the 49 recorded swings, the last flash came up to 199.7 ms after the detection, thus all the flashes are in the window. With the default settings, the latest predicted start is 178.6 ms after the detection, thus the last flash of a very slow swing can come up to approximately 238 ms after it. The image of such a flash is not in the record.
- 0.15.0: the default `club_flash_count` is 4 (a decision of the owner, issue #625). A club flash immediately before the microphone edge can delay the start of the ball flashes by up to 0.43 ms (the 12 us of the flash and the gap of 420 us, rule R3). In a calculation, this occurred in 2 of 39 recorded swings: 0.29 ms and 0.19 ms. A shot with no estimate of the radar curve has no club flash. If you set `club_auto` 0, keep `mic_wait_ms` at 62 or more: with less, the 4 club flashes come, but an impact after `mic_wait_ms` gets no ball flash, and no warning tells it. The default `camera_sync` is `strobe`: for cameras in the trigger mode, the exposure can end before the ball flashes of a radar start. Use cameras in the stream mode with `camera_sync delay`.
- 0.15.0: nothing of this version ran on hardware. The longest step of the radar task is an estimate: 2.8 ms, or 3.1 ms with a `dump`; the limit is 5 ms. The results for slow chips are calculations on 7 recorded chips of one person. The first estimates of a slow chip can be tens of milliseconds too early.
- 0.15.0, the waggles with 1050 Hz: in the model of the test bench, 40 cases for each speed, the number of cases with a detection at 1500 Hz / 1050 Hz is 0 / 0 at 5 m/s, 0 / 3 at 6 m/s, 0 / 13 at 7 m/s, 0 / 23 at 8 m/s, 3 / 30 at 9 m/s and 13 / 30 at 10 m/s.
- 0.14.0: the CPU clock of 240 MHz, the optimization `-O2` and the step time of `club_auto` 2 ran on one board. 14 swings used `club_auto` 2. Swings faster than approximately 17 m/s on the radar get a late prediction, and full swings are not tested. `impact_offset_mm`, `mic_early_us`, the wait for the first estimate and the 2 ms before the microphone listens again are first values. An early microphone edge that comes before the first estimate starts the ball flashes, because the window needs a prediction.
- 0.13.0: `club_auto` ran on one board with 13 chip shots only (issue #546). No full swing was measured. The microphone edge came up to 30 ms after the predicted time, so the model is not exact for these swings. The factor between the radar speed and the club speed, the table and the model of the impact time are first values. With `impact_margin_us` 0 the predicted start of the ball flashes is frequently before the microphone edge.
- 0.12.0 to 0.14.0: with the default `mic_wait_ms` (50), a user who sets only `club_flash_count` gets no ball flash for an impact after 50 ms, and no predicted ball flashes. Set `mic_wait_ms` 150.
- 0.12.0: the club flashes ran on one board: 7 shots with no sound (section "Bench test of the club flashes", "Result"), six real hits with images (issue #516), and 13 chip shots with version 0.13.0 (issue #546). In the 7 shots with no sound, the club flashes caused no false edge of the microphone. The time from the microphone edge to the first ball flash is not measured with club flashes. The delay, the period and the predicted time are first values, and they do not follow the speed of the club (with `club_auto` 0): with no sound, the ball flashes can come before the impact or after it.
- 0.11.0 to 0.14.0: with the default settings, a radar start gives no images of the ball, and usually no microphone time. The flashes come immediately after the detection and end after approximately 12.5 ms, and the firmware waits only 50 ms (`mic_wait_ms`) for the microphone. The measured times from the detection to the first microphone edge are 47 ms to 106 ms (issue #413). The edge then comes during the shot or its lock-out, so the microphone cannot start a second shot. For a radar start, use the club flashes (`club_flash_count`, 0.12.0) with `mic_wait_ms` 150 and `radar_post_ms` 200, also with `club_auto` 1 (0.13.0). Or use the microphone start (`radar_enable` 0).
- 0.11.0: the first 20 blocks (100 ms) that the firmware does not ignore after a start of v1 make its noise floor, with no check of their power. A strong movement in this time makes v1 insensitive: in a computer test, the first detection came 1 s to 6 s later. A changed setting of the detector, `radar restart` and the end of the 5 s after the start of the radar clocks can cause this. Do not move in front of the radar at these times.
- 0.11.0: the step time and the free stack are from one measurement with one board, with no flash (section "The club detector"). The settings of v1 are first values, from the short swings of one person with one club. No full swing was measured. The test with 20 movements that are not a swing was not done.
- 0.10.0: rule R15 ran on a rev N board on 27 December 2026 (section "Bench test of rule R15"). The flash count with a logic analyser, the lowest bank voltage and the light of the first and the last flash were not measured. 32 flashes of 40 us that are near together decrease the bank voltage below 13.0 V (calculated, [the safety document](../../docs/safety.md), section 2.6).
- 0.10.0: flashes of 40 us at the limit of rule R15 without a stop can cause the low-voltage fault (rule R8) if the bank charges to approximately 13.0 V only (calculated, section 2.6 of the safety document).
- 0.9.0: `failed` does not find a part that is disconnected (section "The health in the hello record"). Nobody has seen a start failure on a board.
- 0.8.0: the calibration frames ran on a rev N board on 28 December 2026 with version 0.13.0 (issue #527). With the cameras in the stream mode and `camera_sync delay`, `calframes 8` gave 64 of 64 flashes. The bank voltage was 13.75 V to 14.83 V. With `camera_sync strobe` and the cameras in the stream mode, the frames gave no flash: the cameras give no shutter signal. The complete bench test (section "Bench test of protocol version 6") was not done. The 5 ms to the first frame, the 255 ms between the frames, the limit of 62.5 ms for a late frame and the wait of 5 ms at most before a sequence are first values.
- Nobody has run version 0.8.0, 0.7.0 or 0.6.1 on hardware. Only the start, the console and the link of version 0.6.0 ran on hardware (section "First run on hardware"). The section "Status" tells what ran with version 0.9.0 and later versions.
- 0.5.0: the watch frames and the watch flashes ran on a rev N board on 28 December 2026 with version 0.13.0 and the cameras in the stream mode (issue #528). With `camera_sync delay`, the firmware gave 38 watch flashes in 76 frames. With `camera_sync strobe` it gave none. The bench test of protocol version 3 was not done. The jitter of the frame times and the time from `ball present` to the `ack` are not measured.
- 0.5.0: a watch frame that is late by a quarter period or less comes late. The firmware skips a frame that is late by more. Frames are late only if the work of a frame takes longer than one period, for example `shutter_timeout_us` near `period_us`, or a slow link when the sequencer sends a `state` or `watch` record.
- 0.5.0: the sequencer finds the end of the arm time within 50 ms. A trigger in this time with the gate open starts a shot that has no flash (as 0.4.0).
- 0.5.0: at `ball present`, the firmware sends the `watch` stop record and the `state` record, then it opens the gate. A trigger in this short time is gated. The `state` record shows `"gate":"open"` some microseconds before the gate opens. With a slow link (a dump), the two records can take approximately 2.4 s, and the gate opens after them. The app treats the gate as open only after the `ack` of `ball present` with `ok` `true`.
- 0.5.0: while `ball present` waits, the console reads the received lines (512 bytes at most). It finds `stop` and `disarm` only if the line has no other errors. It uses the rules of the line reader: Ctrl-C clears the line, and a line of more than 127 characters is refused. The console runs these lines again after `ball present`, with their `ack` records.
- The speed of the link for long transfers was 291 kB/s and 288 kB/s in two measurements on Windows (section "First run on hardware", issue #37). It can be lower: with the capture app and the watch flashes in operation, two dumps of 10 s stopped at 1032 and 1035 of 1067 records, because new radar data overwrote the data (issue #544). One dump of 7 stopped with no `dump_end` while the cameras sent pictures (issue #505, the cause is not known). 10 s of radar data is approximately 4.0 MB of text. The ring buffer keeps 16 s, so the dump must send it in less than approximately 16 s (250 kB/s). Measure it with `dump 10`: `send_ms` in `dump_end`.
- A request `stop` during a dump got its `ack` in 42 ms (two measurements, section "First run on hardware" and issue #37). The time of a typed `stop` or `disarm` during a dump is not measured. A request (`@N stop`, `@N disarm`) disarms before the firmware writes to the port, so the disarm does not wait for the link. A person who types `stop` or `disarm` can wait for the console output, because the firmware echoes each character. If the computer stops to read the port, this wait is approximately 1 s (one stalled dump line and the `dump_end` line). The firmware runs a typed command before it writes the line end.
- A command that arrives while the console task sends an `ack` record waits for that record: a maximum of 600 ms for the link and 200 ms to write. A command that arrives during an extension of the arm time waits for the `state` record and the `ack` of the extension: a maximum of 1.6 s together. This includes `stop` and `disarm` (controller link, section 10.4).
- An extension waits for a running flash sequence (500 ms maximum). Then its `ack` record can come later than 100 ms.
- The 20 ms hold-off of the microphone is a first value. An impact sound less than 20 ms after another microphone event does not give an event and does not start a shot.
- The microphone records no events in the first 5 s after start-up.
- The output of `help` does not go into the `text` of an `ack` record.
- The `boot` number comes from the hardware random number generator with Wi-Fi and Bluetooth off. ESP-IDF uses the internal 8 MHz oscillator as the noise source in this condition. The number is not certified as random. It is sufficient to find a restart.
- The detector value of a block before the noise floor exists is 0. v0: the first block after a start of the detector. v1: the first 20 blocks that the firmware does not ignore.
- If samples are missing in a window, the times of the detector values after the gap can be wrong (the records give the time of the first block of each chunk only).
- The ring counter has 32 bits. After 248 days without a restart, the slots of the ring are not correct for 16 s. Restart the controller before 248 days.
- The radar detector v0 is a placeholder. The threshold and the block count of the two detectors are first values.
- All times marked "first value" are estimates. Measure them on the first board.
- The camera trigger delay was measured with the 0C45:636D cameras only (27 December 2026, issue #502): in the trigger mode (approximately 120 fps), the shutter opens 0.79 ms, 9.08 ms and 17.37 ms after the trigger, and the picture comes from the second opening. The firmware does not use these values. The owner selected the stream mode.
- The level of the shutter signal is the setting `shutter_open_level`. The firmware sometimes records the wrong direction of a shutter edge (issue #503, firmware 0.9.0, cause not known). With `camera_sync strobe`, a flash can then come too late. `camera_sync delay` does not use the edges for the flashes.
- The microphone time is raw. The computer must subtract the sound delay (343 m/s).
- 0.6.1: with `mic_blank` 0 (the default), the firmware does not ignore the microphone during the flashes. If a flash causes a false edge on GPIO18, this edge can be the microphone time of a shot from the radar. An edge from a watch flash comes while the ball gate is closed: it is a gated trigger and does not start a shot. Nobody measured this. Measure it on the first board (section "Bench test of protocol version 4").
- With `mic_blank` 1 (and in 0.6.0), the microphone is blanked during the flashes. If the impact sound arrives during a flash or less than 1.5 ms after it, the firmware records a later edge or no edge. 0.6.0: the blank is near each flash only (`mic_blank_after_us`), and the `shot` record shows the first blanked edge (`mic_blank_us`). Thus the computer knows when the time is possibly late.
- 0.6.0: the per-flash blank assumes that the first flash starts 200 us or less after the time that the firmware reads immediately before the pulse generator starts (first value, not measured). If the start estimate is later, the firmware counts the sequence (command `radar`, line "Microphone blank"). During such a sequence, an accepted edge between two flashes was possibly a false edge from a flash.
- The radar clocks start again with `radar restart` only. The firmware cannot find a change of the radar supply.
- The I2S channel order (left = Q) agrees with the hardware interface document. Nobody examined it on a board.
- The link drops a record line if the computer does not read the port. The firmware does not repeat records.
- The settings are not kept after a restart.
- After a panic or a watchdog reset, the shutdown handler does not operate. The pins keep their levels until the reset is complete. After the reset, the resistors on the board hold ARM low.
- The monitor can report a fault late. The maximum delay is the length of a running sequence (0.5 s maximum) plus 50 ms.
- The monitor disarms first. Then it writes the fault message to the console and sends the `fault` record. During a slow dump, these two writes can take approximately 1.3 s (500 ms for the console text, 600 ms for the link and 200 ms to write the record). The monitor does not measure in this time. If a person arms again in this time, the first check of the monitor can be up to approximately 1.3 s late. The arm itself measures the bank voltage (rule R6, R7).
- The time of the first flash that the firmware records is late by the interrupt latency.

## Build

1. Install ESP-IDF 5.5 for the ESP32-S3.
2. Go to this folder.
3. Do the command `idf.py set-target esp32s3`.
4. Do the command `idf.py build`.
5. Do the command `idf.py merge-bin -o flopshot-firmware-0.16.0-esp32s3.bin`. This makes one file in the folder `build/`.

The version of the firmware is in one place: the line `#define FW_VERSION "x.y.z"` in `main/main.c`. The `hello` record sends it. `CMakeLists.txt` reads the same line and sets `PROJECT_VER`, so the application description of the image (`esp_app_desc_t`) has the same version. Without this, ESP-IDF takes the version from `git describe` (a commit hash). The capture app compares the two versions after an update. Keep the line in this form: `CMakeLists.txt` and the CI build read it. When `main/main.c` changes, the build configures the project again.

The CI build compiles this and stops if the version of the application description is not `FW_VERSION` (section "Builds from CI").

CI does the same steps on each change (section "Builds from CI"). You do not need ESP-IDF to get the merged file.

## Builds from CI

The workflow `.github/workflows/firmware.yml` builds the firmware on GitHub. It runs for each pull request and each push to `main` that changes this folder or the workflow. You can also start it by hand (Actions, "Controller firmware", "Run workflow").

- The job "Host tests" runs `test/run_host_tests.sh`.
- The job "Build" uses the container `espressif/idf:v5.5.6` (ESP-IDF 5.5.6), fixed by its digest. It does the commands of the section "Build". A warning that names a file of `main/`, `sdkconfig.defaults` or `CMakeLists.txt` stops the job.
- The job "Build" also checks that each option of `sdkconfig.defaults` is in the configuration of the build (`sdkconfig`). If one is not there, the job stops.
- The version comes from `FW_VERSION` in `main/main.c`. Change the version only there.

The job "Build" keeps one artifact for 30 days. Its name is `flopshot-firmware-<version>-esp32s3`. It contains four files:

| File | Contents |
| --- | --- |
| `flopshot-firmware-<version>-esp32s3.bin` | The merged file. Load it at address `0x0` (section "Load the firmware without ESP-IDF"). |
| `flopshot-firmware-<version>-esp32s3.bin.sha256` | The SHA-256 checksum of the merged file |
| `build-info.txt` | The firmware version, the git commit, the ESP-IDF version, the container image and the build date |
| `sdkconfig` | The configuration of the build (`sdkconfig.defaults` and the ESP-IDF default values) |

To get the files: open the run on the page Actions of the repository, then download the artifact at the bottom of the page (you must be signed in to GitHub). The artifact is a zip file. Before you load the merged file, compare its SHA-256 with the `.sha256` file. In PowerShell, in the folder of the files, this command shows `True` if the checksum agrees and `False` if it does not:

```powershell
(Get-FileHash .\flopshot-firmware-0.16.0-esp32s3.bin).Hash -eq (Get-Content .\flopshot-firmware-0.16.0-esp32s3.bin.sha256).Split(' ')[0]
```

Do not load the file if the result is `False`.

To make a release: push the tag `firmware-v<version>` (for example `firmware-v0.6.0`) on a commit of `main`. The version in the tag must be `FW_VERSION`. The job "Release" then builds the firmware again and puts the same four files in a GitHub release with the name of the tag. The release is a prerelease. Its notes start with "NOBODY HAS RUN THIS VERSION ON HARDWARE." When a person has run a version on hardware, the owner removes this sentence from the job "Release" in the workflow.

- If the tagged commit is not on `main`, the job stops and makes no release.
- If the tag and `FW_VERSION` do not agree, the job stops and makes no release.
- A run by hand (also on a tag) makes no release.
- If a release with the name of the tag already exists, the job "Release" fails. Before you run the job again, delete the release on GitHub. Do not delete the tag.

Nobody has done a release yet: this path has no test.

[CHANGELOG.md](CHANGELOG.md) gives the changes of each version.

For a pull request, GitHub builds the merge of the branch into `main`. Then `git_commit` in `build-info.txt` is that merge commit, and `branch_commit` is the last commit of the branch.

The application descriptor of the image (`esp_app_desc_t`) has the project name `flopshot` and the version `FW_VERSION` (section "Build"). The step "Descriptor version must be FW_VERSION" of the job "Build" reads the version from the built image and stops the job if it is not `FW_VERSION`. `build-info.txt` has it as `app_desc_version`. The capture app uses these two fields to recognise a FlopShot firmware file (section "Load the firmware from the capture app").

The first CI build of 0.6.0 (ESP-IDF 5.5.6): the application image is 369 888 bytes, 35 % of the 1 MB application partition. The merged file is 435 424 bytes. Internal RAM (DIRAM): 142 051 bytes of 341 760 bytes are in use (41.6 %).

The first CI build of 0.6.1 (ESP-IDF 5.5.6, 12 December 2026): the application image is 369 953 bytes, 35 % of the 1 MB application partition. The merged file is 435 600 bytes. Internal RAM (DIRAM): 142 059 bytes of 341 760 bytes are in use (41.6 %).

## Tests on a computer

The pure functions have unit tests that do not need ESP-IDF: the arguments of `ready` (0.7.0), the arm extension decision, the ack text, the request parser, the detector values, the chunk counts, the event ring, the readers of the radar ring buffer, the settings as JSON, and the worst-case length of each record line. 0.5.0 adds: the watch flash decision (R11), the ball gate (R12), the watch schedule and R13, the rate rule and the IDLE rule of the watch settings, the `stop` and `disarm` lines during a wait, and the exact text of the new records. 0.6.0 adds: the per-flash blank of the microphone (single flash, 7 and 8 flashes, the boundaries, the gaps, overlapped intervals, a late start, a refused sequence, large timer values, and a comparison with a simple reference), the split of the event ring, the new setting and the new fields. 0.6.1 adds: the setting `mic_blank` (default, range, position in the JSON) and the new defaults. Issue #371 adds: the number parser of the settings and of the console arguments, the ranges of `radar_pre_ms` and `radar_post_ms`, each rule of the line reader of the console (CR LF, backspace, Ctrl-C, the escape sequences and their state across lines, the printable limits 0x20 and 0x7E, the echo of a request, the limit of 127 characters), the scan for `stop` and `disarm` during a wait (also at exactly 127 and 128 characters), and the current behaviour of the lines of issue #340 (backspace and Ctrl-C can change a line into another command).

The run of 21 December 2026 (CI, issue #371, after the corrections of the review): 1300 checks pass.

The run for version 0.7.0 on a computer (24 December 2026, issue #50): 1410 checks pass. The new 110 checks are for `ready extend`: it never arms, in each combination of the sequencer state and the arm mode; the exact refusal texts; the results of the three old forms do not change; a form that is not known is refused.

The run after the review of version 0.7.0 (25 December 2026, issue #50): 1695 checks pass. The new 285 checks are for `strobe_ready_parse()`, which reads the arguments of `ready`: the form, the arm time and the refusal text for each kind of line, and the chain from the text to the decision (a line that starts with `ready extend` never arms).

The run for version 0.8.0 on a computer (25 December 2026, issue #132, after the corrections of the review): 1839 checks pass (1695 of version 0.7.0 after its review, and 144 new). The new 144 checks are for the calibration frames: each refusal of rule R14 and of the command `calframes`, all combinations of the conditions, the limit of 250 ms and of 16 sequences in 60 s, a model that asks for a sequence each 1 ms for 10 minutes, a model of the schedule with frames that are 0 to 60 ms late and shutter times that vary (no refusal; with a fixed schedule or with 250 ms: refusals), the wait before a sequence, frame 0 that is never too late, the distance of the camera triggers around a command to the watch frames, the three settings, and the new records.

The run for version 0.9.0 on a computer (25 December 2026, issue #429, after the corrections of the review): 2415 checks pass. The new checks are for the health in `hello`: the exact text with no failure, with all parts failed, with two parts failed and with a firmware version that is too long (it is cut at 32 characters), and the worst line (232 characters).

The run for version 0.16.0 on a computer (2 January 2027, issue #690, compiled with clang, not gcc): 606905 checks pass, 0 fail, and the JSON check is correct for 95 lines. The new checks are for a negative `impact_offset_mm`, an impact before the pass, an estimate that is old or at the end of the table, the row of 1500 us, a start soon after the detection, the pass times of each reference speed, and a synthetic swing of 23 m/s.

The run for version 0.15.1 on a computer (31 December 2026, issue #643, the table with 4 rows, compiled with clang, not gcc): 601300 checks pass, 0 fail. The CI runs the tests with gcc. The new checks are for the table: each row at the two sides of its limits, 8 ball flashes or fewer and 1500 us or more between them, and a period of the club flashes that is not longer than that of 0.15.0 for each speed.

The run for version 0.15.0 on a computer (30 December 2026, issue #625, only the part of the sequence, the settings and the records): 593723 checks pass. The new checks are for `club_auto` 2: an edge at each time in the margin, an estimate that comes in the margin, slow synthetic swings of 5 m/s and 6 m/s, an input with no signal, the new limits of the warning, and `impact_offset_mm` in each state of the sequencer.

The run for version 0.14.0 on a computer (30 December 2026, issue #546, only the part of the sequence, the settings and the records): 587242 checks pass. Most of them are the checks of the rules for each flash in a model of 20000 shots with random estimates, edges and delays. The other new checks are for `club_auto` 2: an estimate that is known 16 ms to 1 ms before the impact, an estimate that moves earlier than the present time or during the club flashes, a very fast swing, early edges with and with no true edge, `stop`, no estimate, an estimate with a start after `mic_wait_ms`, the frozen estimate of the record, the warning and the two fields of the shot record. The tests of the versions before did not change for `club_auto` 0 and 1, and the new settings have no effect on them.

The run for version 0.13.0 (CI, 27 December 2026, issue #286, after the corrections of the review): 27267 checks pass. The new checks are for the times from the club speed: the setting, the wait for the speed, an edge before it, the predicted impact, the rows of the table, no value, the warning, the limits of the rules R3, R4 and R15 for each width and each speed, the measurement in the reader task with blanked and lost blocks, and the two fields of the shot record. The corrections add: the end of the wait for the speed, `impact_margin_us` with an edge in the margin and with a start later than `mic_wait_ms`, and the 19 recorded hits with the margins 0, 5000 and 11000.

The run for version 0.12.0 (CI, 27 December 2026, issue #504): 24076 checks pass. The new checks are for the club flashes: the settings, the schedule, the microphone edge, the end of the wait, the predicted time, a refusal, the warning for a short `mic_wait_ms`, and a model of 161 shots in sequence with an edge from 0 ms to 160 ms after the detection, for four values of `ball_predict_us` (0, 20 ms, 62 ms and 110 ms; rules R3 and R15).

The run for version 0.11.0 (CI, 27 December 2026, issue #413): 5379 checks pass. The new checks are for the six settings of the club detector (default, range, the band rule, the IDLE rule, the number parser with a sign, the JSON), and for the selection of the detector: the same results as a direct call of each detector, the restart after a change, the blanked blocks and the step times.

The run for version 0.10.0 (CI, 27 December 2026, issue #506): 2535 checks pass. The new checks are for rule R15: 32 flashes are permitted and 33 are refused; the edge at 500 ms (1 us before it: refused); the window that moves with the flashes of the sequence; a sequence is refused as a whole, also if only its first flash or only a flash in its middle breaks the rule; a time that goes back gives no new limit; the list keeps the newest 32 times; and a model with random sequences up to 20000 flashes (a slow count finds never more than 32 real flashes in 500 ms).

The limit texts of the console name the limits as numbers. In `main.c`, `shot.c`, `strobe.c`, `strobe_logic.c` and `cmdline.c`, and in the help texts of the settings table in `settings_logic.c`, each such number that has a constant is made from the constant, or a `_Static_assert` stops the build if the constant changes and the text does not. The asserts are next to the texts, except for `strobe_logic.c` (the asserts are in `strobe.c`, because `strobe_logic.c` is safety logic and does not change for this check; 0.7.0: the assert for the arm time text of `strobe_ready_parse()` is next to that text) and for the texts of `hold`, `flashtest` and `selftest` in `main.c` that name values of `strobe.c` (1 ms, 5 ms, +/- 1 us: the asserts are in `strobe.c`, where the constants are), and for the default 30 s in the help of `ready` in `shot.c` (the assert of `STROBE_ARM_DEFAULT_S` is in `main.c`). The exceptions that stay:

- the lower limit 1 of the flash count ("from 1 to 16" in `strobe_logic.c`) has no constant: the code uses the literal 1;
- the defaults of `flash` and `selftest` in `main.c` ("defaults 1, 12, 1000") are literals in the code, with no constant;
- "the detector is blanked for 5 s" in `shot.c` (`RADAR_START_BLANK_US`) and "consecutive 5 ms blocks" in the help of `radar_blocks` in `settings_logic.c` (`RADAR_BLOCK_US`) have no assert;
- the values of the hardware in the texts of `hold` and `flashtest` (47 us, 15 A, 320 mV) are not limits of the firmware.

The other files are not in this check. `watch_logic.c` names 101000 us: the assert in `settings_logic.c` holds the same constant (`WATCH_LIT_SPACING_MIN_US`).

1. Install gcc (and python3 for the JSON check).
2. Do the command `sh software/firmware/test/run_host_tests.sh`.
3. Read the last lines. All checks must pass.

## Load the firmware without ESP-IDF

If the timing and strobe board is attached, fit the SAFE shunt (J10 pins 1-2) first (the NOTICE in section "Load the firmware from the capture app").

1. Connect the USB port of the ESP32-S3 to the computer. On the owner's controller board, this is the left socket when the two sockets point to you. Windows shows it as "USB JTAG/serial debug unit".
2. Open https://espressif.github.io/esptool-js/ in Chrome or Edge.
3. Connect to the serial port of the board.
4. Set the flash address to `0x0`. Select the merged file. Start the programming.
5. Push the reset button of the board.
6. Open the console of the same page, or a serial terminal program. Push the Enter key. Do the command `info`.

If the page cannot connect: hold the BOOT button, push and release the RESET button, then release the BOOT button. Then connect again.

## Load the firmware from the capture app

The capture app has the command `flopshot-firmware-update` (issue #195). It uses esptool. It does not need ESP-IDF or a web page. [The README of the capture app](../host/README.md), section "Firmware update", gives all the details. The page `Settings` of the capture app also has the section "Firmware" for the same update while a session runs.

1. Close the capture app and all other programs that use the port.
2. Open a terminal in the folder `software/host`.
3. Examine the file: `uv run flopshot-firmware-update <file> --inspect`. The command accepts only the merged file for the address 0x0 with the project name `flopshot` and a correct version.
4. Load it: `uv run flopshot-firmware-update <file> --port COM5`. The command shows the current version and the new version and asks you to confirm.
5. The command refuses the update while the strobe is armed or a session runs. It sends `stop`, writes the file, verifies it, resets the controller and compares the version of the `hello` record with the version of the file.

The command accepts only a merged file with the project name `flopshot` and a version of the form `0.6.0`. Limits of this check: it does not compare the bootloader with a FlopShot bootloader, and the project name is the only identity of the application. A file built before the version came from `FW_VERSION` (its version is the git hash) is refused: load it with the esptool-js page (section "Load the firmware without ESP-IDF").

If no `hello` record arrives, the command does not know the strobe state. It continues (recovery: an empty board, a damaged firmware, a board in the ROM download mode) only if the port is the USB Serial/JTAG port of the ESP32-S3 (USB VID:PID 303A:1001, "USB JTAG/serial debug unit") and the port sends nothing. It then shows a warning and sends no `stop`. It refuses the update in these cases:

- The port sends text but no `hello` record: an old firmware (0.2.0 has no `hello` record) or an unknown program. Fit the SAFE shunt, do the BOOT and RESET steps above and use the esptool-js page.
- The port is silent and it is not 303A:1001, for example the UART connector of the board. Select the port of the connector marked USB, not UART.

If esptool cannot connect, do the BOOT and RESET steps above, then do the command again. esptool resets the chip also after a failed write: then the controller does not start a damaged application and sends no `hello` record. Do the command again.

**NOTICE: The strobe rules of the firmware (section "Strobe rules in the firmware") do not operate while the chip is in reset and in the ROM download mode. In this time, the 10 k pull-down resistors of the timing and strobe board (rev N) hold FLASH_CMD (R31) and ARM (R32) low. This is not measured yet. Until FLASH_CMD and ARM are measured on the real timing and strobe board during the reset into the download mode, the write and the restart, fit the SAFE shunt (J10 pins 1-2) for every firmware update, also with the esptool-js page. Park the shunt again (pins 2-3) after the update.**

The settings are not kept after a restart (section "Settings"): an update loses nothing that a restart does not lose.

## Files

| File | Contents |
| --- | --- |
| `main/board.h`, `main/board.c` | Pins of the timing and strobe board, safe condition of the pins, bank voltage measurement |
| `main/strobe.h`, `main/strobe.c` | Strobe control: arm, flashes, monitor, hold test, flash test, self test |
| `main/strobe_logic.h`, `main/strobe_logic.c` | Parameter checks, the arguments of `ready` (0.7.0), arm decision, extension decision (0.4.0), watch flash decision (R11, 0.5.0), calibration flash decision (R14, 0.8.0), shot flash decision (R15, 0.10.0) and pulse sequence. These functions do not use the hardware. |
| `main/watch_logic.h`, `main/watch_logic.c` | 0.5.0. The ball gate (R12), the watch frames (R13): the gate decision, the schedule, `ball present`, the rate rule. These functions do not use the hardware. |
| `main/blank.h`, `main/blank.c` | The time window around each flash in which the triggers are ignored |
| `main/blank_logic.h`, `main/blank_logic.c` | 0.6.0. The per-flash blank of the microphone: the intervals and the decision for one edge. These functions do not use the hardware. |
| `main/settings.h`, `main/settings.c` | Settings of the shot sequence: the store, commands `set` and `get`, the limits `RADAR_PRE_MS_MAX` and `RADAR_POST_MS_MAX` (`radar.h` asserts them against the radar window buffer) |
| `main/settings_logic.c` | The table of the settings, checks, settings and ranges as JSON, the number parser `settings_parse_u32()` (also for the console arguments). These functions do not use the hardware. |
| `main/radar.h`, `main/radar.c` | I2S reception from the radar converter, ring buffer, detection, `radar restart` |
| `main/club_logic.h`, `main/club_logic.c` | 0.12.0. The decisions of the club flashes: the schedule, the microphone edge, the end of the wait. 0.13.0: also the times from the club speed. 0.14.0: also the times from the radar curve and the window for early microphone edges. 0.15.0: slower swings. These functions do not use the hardware. |
| `main/radar_run.h`, `main/radar_run.c` | 0.11.0. Runs the selected club detector, starts it again after a change, and keeps the step times. 0.13.0: also the measurement of the club speed after a detection. These functions do not use the hardware. |
| `main/radar_detector.h`, `main/radar_detector.c` | The interface of the club detectors, the list of the detectors, and v0 behind the interface. These functions do not use the hardware. |
| `main/radar_det_v1.h`, `main/radar_det_v1.c` | Club detector v1: spectrum, speed band and direction. These functions do not use the hardware. |
| `main/radar_ring.h`, `main/radar_ring.c` | Readers of the ring buffer for a shot and for a dump, with the overwrite check. These functions do not use the hardware. |
| `main/radar_dsp.h`, `main/radar_dsp.c` | Radar block calculations (detection version 0) and the detector value. These functions do not use the hardware. |
| `main/radar_speed.h`, `main/radar_speed.c` | The club speed from the radar, the time to the impact and the flash periods (#286). 0.13.0: the firmware uses them with `club_auto` 1. They do not use the hardware. |
| `main/radar_curve.h`, `main/radar_curve.c`, `main/radar_curve_table.h` | 0.14.0. The time of the pass from the radar curve (#546), with `club_auto` 2. The table is made by `test/radar_curve_table.py`. They do not use the hardware. |
| `main/mic.h`, `main/mic.c` | Microphone trigger (GPIO18), microphone events and the hold-off. 0.14.0: `mic_listen_again()` after an early edge |
| `main/evring.h`, `main/evring.c` | Ring of time-stamped events (microphone events, ignored triggers, shot starts). These functions do not use the hardware. |
| `main/camera.h`, `main/camera.c` | Camera triggers (GPIO17, GPIO11) and shutter signals (GPIO15, GPIO16) |
| `main/cal_logic.h`, `main/cal_logic.c` | 0.8.0. The calibration frames: the decision of the command `calframes` and the schedule. These functions do not use the hardware. |
| `main/shot.h`, `main/shot.c` | Shot sequencer, watch frames and ball gate (0.5.0), calibration frames (0.8.0), commands `ready`, `stop`, `trig`, `shot`, `radar`, `ball`, `calframes` |
| `main/shot_logic.h`, `main/shot_logic.c` | Check of the flashes against the exposures. These functions do not use the hardware. |
| `main/shot_record.h` | The record of one shot |
| `main/link.h`, `main/link.c` | Records to the computer ([controller link](../docs/controller-link.md)): the lock and the writes to the USB port |
| `main/link_fmt.h`, `main/link_fmt.c` | The JSON objects of all records, with the worst-case line lengths. These functions do not use the hardware. |
| `main/jsonw.h`, `main/jsonw.c` | JSON writer and base64 encoder. These functions do not use the hardware. |
| `main/cmdline.h`, `main/cmdline.c` | Console: reads the port, writes the echo, runs the lines, requests with a number, `ack` records, `cmd_printf()`, the wait that finds `stop` and `disarm` |
| `main/cmdreq.h`, `main/cmdreq.c` | Request parser, the text of an `ack` record, the rules of the line reader of the console (`cmdreq_reader_feed()`) and the scan for `stop` and `disarm` during a wait (`cmdreq_scan_byte()`). These functions do not use the hardware. |
| `main/dump.h`, `main/dump.c` | Command `dump` and the dump task |
| `main/main.c` | Report, start-up, commands of the strobe, `clock`; one function for the count, width and period arguments |
| `test/run_host_tests.sh`, `test/test_host.c` | Unit tests of the functions that do not use the hardware (gcc on a computer) |
| `test/radar_replay.c` | The C part of the replay tool of [the radar test bench](../docs/radar-detector-bench.md): it runs the club detectors on recorded data. It is not a part of the firmware. |
| `test/radar_speed_replay.py` | A copy of `main/radar_speed.c` and of detector v1 in Python, for the dumps of the board ([test bench](../docs/radar-detector-bench.md), section 10) |
| `test/radar_curve_table.py` | Makes `main/radar_curve_table.h` from session records ([test bench](../docs/radar-detector-bench.md), section 11) |
| `test/radar_curve_replay.py`, `test/radar_curve_replay.c` | Runs `main/radar_curve.c` on session records (section 11 of the same document) |
| `test/stubs/hal/rmt_types.h` | Replacement of the ESP-IDF header `hal/rmt_types.h` for the unit tests on a computer |
| `CMakeLists.txt`, `main/CMakeLists.txt` | Build files of the ESP-IDF project. `CMakeLists.txt` takes the version from `FW_VERSION` (section "Build"). |
| `sdkconfig.defaults` | Settings of the project |

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../../docs/safety.md) BEFORE YOU OPERATE FIRMWARE THAT CONTROLS THE STROBE.**
