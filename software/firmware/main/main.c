/*
 * FlopShot controller firmware 0.16.0: the capture pipeline with controller link protocol version 11.
 *
 * This build puts the board pins in their safe condition, reports the controller board, gives a console
 * (cmdline.c: requests with a number and ack records), operates the strobe (strobe.c), and runs the shot
 * sequence (shot.c): radar and microphone triggers, the camera triggers and shutter signals, the flashes, and
 * the records to the computer (link.c). It keeps 16 s of radar history and sends it on request (dump.c).
 * 0.5.0 adds the watch frames, the watch flashes (R11) and the ball gate (R12, R13): shot.c, watch_logic.c.
 * 0.6.0 blanks the microphone only near each flash of a shot (issue #162): blank.c, blank_logic.c, mic.c.
 * 0.6.1 adds the setting mic_blank (default 0: the microphone is not blanked) and changes the default flash
 * pattern to 8 flashes, 1750 us apart.
 * 0.7.0 adds 'ready extend': a user extension that never starts an arm (issue #50): shot.c, strobe_logic.c.
 * 0.8.0 adds 'calframes': calibration frames with calibration flashes (R14, issue #132): shot.c, cal_logic.c, strobe.c.
 * 0.9.0 adds the health to the 'hello' record: the reset reason and the parts that did not start (issue #429).
 * 0.10.0 adds the limit of 32 shot flashes in each 500 ms to the strobe module (R15, issue #506): strobe_logic.c, strobe.c.
 * 0.11.0 adds the club detector v1 and the settings that select it (issue #413): radar.c, radar_run.c, radar_det_v1.c.
 * 0.12.0 adds the club flashes before the ball flashes (issue #504): shot.c, club_logic.c.
 * 0.13.0 adds club_auto: the club speed from the radar gives the times of the flashes (issue #286): radar_speed.c,
 * radar_run.c, club_logic.c, shot.c.
 * 0.14.0 adds club_auto 2: the prediction of the impact from the radar curve, and the window for early microphone edges
 * (issue #546): radar_curve.c, club_logic.c, shot.c, mic.c. On hardware, only its step time was measured. The CPU clock is 240 MHz.
 * 0.15.0 improves the trigger (issue #625): the microphone corrects the start in impact_margin_us, slow chips, and
 * impact_offset_mm changes between two shots of an arm. It did not run on hardware.
 * 0.15.1 changes the table of the flash periods (issue #643): radar_speed.c. It did not run on hardware.
 * 0.16.0 is for full swings (issue #690): faster reference speeds in the radar curve, a flash table with 1500 us for a full
 * swing, and a negative impact_offset_mm. No full swing was recorded: the fast part is a model.
 * It never starts Wi-Fi or Bluetooth (the radar module is approximately 10 mm from the antenna).
 * Rule R15 of version 0.10.0 ran on a rev N board on 27 December 2026 (README.md, section "Status").
 */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <inttypes.h>
#include "sdkconfig.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_system.h"
#include "esp_chip_info.h"
#include "esp_flash.h"
#include "esp_psram.h"
#include "esp_mac.h"
#include "esp_idf_version.h"
#include "esp_heap_caps.h"
#include "esp_console.h"
#include "esp_timer.h"
#include "esp_random.h"
#include "board.h"
#include "strobe.h"
#include "blank.h"
#include "settings.h"
#include "link.h"
#include "camera.h"
#include "mic.h"
#include "radar.h"
#include "shot.h"
#include "dump.h"
#include "cmdline.h"
#include "cmdreq.h"

#define FW_NAME    "FlopShot firmware"
#define FW_VERSION "0.16.0"

/* 0.9.0: the parts whose start failed (link_part_bit()). app_main() writes it before it starts the console; after
 * that, only the console task reads it (cmd_info()). */
static uint32_t s_failed_parts;

static const char *reset_reason_text(esp_reset_reason_t reason)
{
    switch (reason) {
    case ESP_RST_POWERON:  return "power-on";
    case ESP_RST_SW:       return "software";
    case ESP_RST_PANIC:    return "panic";
    case ESP_RST_INT_WDT:  return "interrupt watchdog";
    case ESP_RST_TASK_WDT: return "task watchdog";
    case ESP_RST_WDT:      return "watchdog";
    case ESP_RST_BROWNOUT: return "brownout";
    case ESP_RST_USB:      return "USB";
    case ESP_RST_JTAG:     return "JTAG";
    case ESP_RST_EXT:      return "external pin";
    default:               return "other";
    }
}

/* 0.9.0 (controller-link.md section 12): the reset reason as one word for the 'hello' record. */
static const char *reset_reason_word(esp_reset_reason_t reason)
{
    switch (reason) {
    case ESP_RST_POWERON:   return "power_on";
    case ESP_RST_EXT:       return "external";
    case ESP_RST_SW:        return "software";
    case ESP_RST_PANIC:     return "panic";
    case ESP_RST_INT_WDT:   return "int_wdt";
    case ESP_RST_TASK_WDT:  return "task_wdt";
    case ESP_RST_WDT:       return "wdt";
    case ESP_RST_DEEPSLEEP: return "deep_sleep";
    case ESP_RST_BROWNOUT:  return "brownout";
    case ESP_RST_SDIO:      return "sdio";
    case ESP_RST_USB:       return "usb";
    case ESP_RST_JTAG:      return "jtag";
    default:                return "unknown";
    }
}

static void send_hello(void)
{
    link_hello(FW_VERSION, reset_reason_word(esp_reset_reason()), s_failed_parts);
}

static void print_report(void)
{
    esp_chip_info_t chip;
    esp_chip_info(&chip);
    uint32_t flash_bytes = 0;
    esp_err_t flash_err = esp_flash_get_physical_size(NULL, &flash_bytes);
    size_t psram_bytes = esp_psram_is_initialized() ? esp_psram_get_size() : 0;
    uint8_t mac[6] = { 0 };
    esp_read_mac(mac, ESP_MAC_WIFI_STA);

    cmd_printf("\n%s %s\n", FW_NAME, FW_VERSION);
    cmd_printf("ESP-IDF        %s\n", esp_get_idf_version());
    cmd_printf("Chip           %s, revision %d.%d, %d cores\n",
           chip.model == CHIP_ESP32S3 ? "ESP32-S3" : "NOT an ESP32-S3", chip.revision / 100, chip.revision % 100, chip.cores);
    if (flash_err == ESP_OK) {
        cmd_printf("Flash          %" PRIu32 " MB %s\n", flash_bytes / (1024 * 1024),
               flash_bytes == 16u * 1024 * 1024 ? "(as the design assumes: N16)" : "(the design assumes 16 MB)");
    } else {
        cmd_printf("Flash          size not read (error 0x%x)\n", flash_err);
    }
    if (psram_bytes) {
        cmd_printf("PSRAM          %u MB, octal %s\n", (unsigned)(psram_bytes / (1024 * 1024)),
               psram_bytes == 8u * 1024 * 1024 ? "(as the design assumes: R8)" : "(the design assumes 8 MB)");
    } else {
        cmd_printf("PSRAM          no octal PSRAM found (the design assumes the N16R8 module)\n");
    }
    cmd_printf("MAC address    %02x:%02x:%02x:%02x:%02x:%02x\n", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    cmd_printf("Reset reason   %s\n", reset_reason_text(esp_reset_reason()));
    cmd_printf("Free memory    %u kB internal, %u kB PSRAM\n",
           (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024), (unsigned)(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024));
    cmd_printf("Up time        %lld s\n", (long long)(esp_timer_get_time() / 1000000));
    cmd_printf("Console        USB Serial/JTAG (the USB port of the ESP32-S3)\n");
    cmd_printf("Link           protocol %d, boot %u, radar ring %u s, %u kB PSRAM for the radar\n", LINK_PROTO,
               (unsigned)link_boot(), (unsigned)RADAR_RING_S, (unsigned)(radar_psram_bytes() / 1024));
    strobe_status_t st;
    strobe_get_status(&st);
    cmd_printf("Strobe         %s. Type 'status' for the details.\n", st.state);
    cmd_printf("Sequencer      %s. Type 'shot' for the details.\n", shot_is_idle() ? "IDLE" : "active");
}

static int refused(const char *why);

static int cmd_info(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'info' has no arguments.");
    print_report();
    send_hello();   /* the computer can ask for the hello record again */
    return 0;
}

static int cmd_pins(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'pins' has no arguments.");
    board_print_pins();
    return 0;
}

/*
 * ---- Argument parsing: settings_parse_u32() (settings_logic.c): digits only, no sign, no spaces, at most 9
 * digits, min <= value <= max. Garbage is rejected. ----
 */

/*
 * Argument k of argv, if it is there (argc > k): a whole number from min to max into *out. If the argument is not
 * correct, the console gets "Refused: <what> must be a whole number<unit> from <min> to <max>." and the result is
 * false. The text is made from min and max, so it always agrees with the limits. unit: "" or for example
 * " of microseconds".
 */
static bool arg_u32(int argc, char **argv, int k, uint32_t min, uint32_t max, const char *what, const char *unit,
                    uint32_t *out)
{
    if (argc <= k || settings_parse_u32(argv[k], min, max, out)) {
        return true;
    }
    cmd_printf("Refused: %s must be a whole number%s from %u to %u.\n", what, unit, (unsigned)min, (unsigned)max);
    return false;
}

/*
 * The arguments [count] [width_us] [period_us] of 'flash' and 'selftest' (name). An argument that is not there
 * keeps the value of the caller. Returns false after the refusal text.
 */
static bool pulse_args(int argc, char **argv, const char *name, uint32_t *count, uint32_t *width, uint32_t *period)
{
    if (argc > 4) {
        cmd_printf("Refused: Too many arguments. Use: %s [count] [width_us] [period_us].\n", name);
        return false;
    }
    return arg_u32(argc, argv, 1, 1, STROBE_COUNT_MAX, "The count", "", count)
        && arg_u32(argc, argv, 2, STROBE_WIDTH_MIN_US, STROBE_WIDTH_MAX_US, "The width", " of microseconds", width)
        && arg_u32(argc, argv, 3, 1, STROBE_PERIOD_MAX_US, "The period", " of microseconds", period);
}

static void print_volts(const char *label, int mv)
{
    if (mv < 0) {
        cmd_printf("%s not available\n", label);
    } else {
        cmd_printf("%s %d.%02d V\n", label, mv / 1000, (mv % 1000) / 10);
    }
}

static int refused(const char *why)
{
    cmd_printf("Refused: %s\n", why);
    return 1;
}

static int cmd_bank(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'bank' has no arguments.");
    int mv = 0;
    esp_err_t err = board_vbank_pin_mv_mean(64, &mv);
    if (err != ESP_OK) {
        cmd_printf("The measurement failed (error 0x%x).\n", err);
        return 1;
    }
    int bank_mv = strobe_bank_mv_from_pin_mv(mv);
    cmd_printf("GPIO10: %d mV. Bank voltage: %d.%02d V.\n", mv, bank_mv / 1000, (bank_mv % 1000) / 10);
    cmd_printf("Without the timing and strobe board, this pin has no connection and the value has no meaning.\n");
    return 0;
}

/* The texts of cmd_arm() and of the command list name these limits as literal numbers. A change of a limit
 * stops the build here: change the text with it. */
_Static_assert(STROBE_BANK_NORMAL_MIN_MV == 13000, "cmd_arm: the text names 13.0 V");
_Static_assert(STROBE_BANK_MAX_MV == 15800, "cmd_arm: the text names 15.8 V");
_Static_assert(STROBE_BANK_EMPTY_MV == 2000, "cmd_arm: the text names 2.0 V");
_Static_assert(STROBE_BENCH_DROP_MIN_MV == 1000 && STROBE_BENCH_DROP_PERCENT == 15,
               "cmd_arm: the text names 1.0 V or 15 %");
_Static_assert(STROBE_BANK_LOW_FAULT_MV == 12000 && STROBE_LOW_FAULT_TIME_US == 1000000,
               "cmd_arm: the text names 12.00 V for more than 1 s");
_Static_assert(STROBE_ARM_DEFAULT_S == 30 && STROBE_ARM_MAX_S == 600,
               "register_commands: the help of 'arm' names 30 s and 600 s");
_Static_assert(STROBE_SEQUENCE_MAX_US == 500000,
               "register_commands: the help of 'flash' and 'selftest' names 500000 us");
_Static_assert(STROBE_WIDTH_MAX_US == 40, "register_commands: the help of 'flashtest' names the default 40");

static int cmd_arm(int argc, char **argv)
{
    strobe_mode_t mode = STROBE_MODE_NORMAL;
    int next = 1;
    if (argc >= 2 && strcmp(argv[1], "bench") == 0) {
        mode = STROBE_MODE_BENCH;
        next = 2;
    }
    if (argc > next + 1) return refused("Too many arguments. Use: arm [seconds] or arm bench [seconds].");
    uint32_t seconds = STROBE_ARM_DEFAULT_S;
    if (!arg_u32(argc, argv, next, STROBE_ARM_MIN_S, STROBE_ARM_MAX_S, "The arm time", " of seconds", &seconds)) {
        return 1;
    }
    if (!shot_is_idle()) return refused("The sequencer is not IDLE. Type 'stop' first.");
    strobe_arm_info_t info;
    const char *why = strobe_arm(mode, seconds, &info);
    if (why != NULL) return refused(why);
    cmd_printf("ARMED (%s arm) for %u s. Type 'disarm' to stop.\n", strobe_mode_name(mode), (unsigned)seconds);
    print_volts("Bank voltage at arm:", info.bank_mv);
    if (mode == STROBE_MODE_BENCH) {
        cmd_printf("BENCH ARM: THE LOWER LIMIT OF 13.0 V IS NOT APPLICABLE. The bank voltage window is not enforced.\n");
        cmd_printf("The upper limit of 15.8 V is applicable.\n");
        if (info.low_limit_mv < 0) {
            cmd_printf("The bank is empty (below 2.0 V at arm). There is NO low-voltage check in this arm.\n");
        } else {
            print_volts("Low-voltage fault limit (recorded voltage minus 1.0 V or 15 %, the larger):", info.low_limit_mv);
        }
    } else {
        cmd_printf("Low-voltage fault limit: 12.00 V for more than 1 s.\n");
    }
    return 0;
}

static int cmd_disarm(int argc, char **argv)
{
    strobe_disarm();   /* R5: disarm always succeeds, also with wrong arguments */
    shot_on_disarm();  /* 0.5.0, R12: the gate closes, the watch frames stop, the sequencer goes to IDLE */
    cmd_printf("Disarmed. The flash command and ARM are low.\n");
    if (argc != 1) cmd_printf("The command 'disarm' has no arguments. The arguments were ignored.\n");
    return 0;
}

static int cmd_flash(int argc, char **argv)
{
    uint32_t count = 1, width = 12, period = 1000;
    if (!pulse_args(argc, argv, "flash", &count, &width, &period)) return 1;
    if (!shot_is_idle()) return refused("The sequencer is not IDLE. Type 'stop' first.");
    static strobe_record_t rec;
    settings_t s;
    settings_get(&s);
    /* The triggers ignore each flash (blank.h). Whole form: the console task has a low priority, so the time from
     * the anchor to the start of the RMT is not limited (blank_logic.h). */
    blank_begin(s.mic_blank != 0, s.mic_blank_after_us, false);
    const char *why = strobe_flash(count, width, period, &rec);
    blank_end_after_strobe();
    if (why != NULL) return refused(why);
    cmd_printf("Sent %u flash(es) of %u us, period %u us.\n", (unsigned)count, (unsigned)width, (unsigned)period);
    cmd_printf("First flash at esp_timer %lld us (estimate).\n", (long long)rec.first_start_us);
    return 0;
}

static int cmd_hold(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'hold' has no arguments.");
    if (!shot_is_idle()) return refused("The sequencer is not IDLE. Type 'stop' first.");
    settings_t s;
    settings_get(&s);
    blank_begin(s.mic_blank != 0, s.mic_blank_after_us, false);
    const char *why = strobe_hold_test();
    blank_end_after_strobe();
    if (why != NULL) return refused(why);
    cmd_printf("The flash command was high for 1 ms, one time.\n");
    cmd_printf("Examine the logic analyser. The hardware must end the flash after approximately 47 us.\n");
    return 0;
}

static int cmd_flashtest(int argc, char **argv)
{
    uint32_t width = STROBE_WIDTH_MAX_US;
    if (argc > 2) return refused("Too many arguments. Use: flashtest [width_us].");
    if (!arg_u32(argc, argv, 1, STROBE_WIDTH_MIN_US, STROBE_WIDTH_MAX_US, "The width", " of microseconds", &width)) {
        return 1;
    }
    if (!shot_is_idle()) return refused("The sequencer is not IDLE. Type 'stop' first.");
    strobe_flash_test_t res;
    settings_t s;
    settings_get(&s);
    blank_begin(s.mic_blank != 0, s.mic_blank_after_us, false);
    const char *why = strobe_flash_test(width, &res);
    blank_end_after_strobe();
    if (why != NULL) return refused(why);
    int diff = res.before_mv - res.after_mv;
    cmd_printf("One flash of %u us.\n", (unsigned)width);
    print_volts("Bank voltage before the flash:", res.before_mv);
    cmd_printf("Bank voltage after the flash:  %d.%02d V (measured from %ld us to %ld us after the flash)\n",
           res.after_mv / 1000, (res.after_mv % 1000) / 10, (long)res.after_start_us,
           (long)(res.after_start_us + res.after_window_us));
    cmd_printf("Decrease: %d mV. A flash of 15 A for 47 us gives approximately 320 mV (calculated);\n", diff);
    cmd_printf("for %u us expect approximately %u mV.\n", (unsigned)width, (unsigned)(320 * width / 47));
    return 0;
}

static int cmd_selftest(int argc, char **argv)
{
    uint32_t count = 4, width = 12, period = 1000;
    if (!pulse_args(argc, argv, "selftest", &count, &width, &period)) return 1;
    if (!shot_is_idle()) return refused("The sequencer is not IDLE. Type 'stop' first.");
    static strobe_selftest_t res;
    const char *why = strobe_selftest(count, width, period, &res);
    if (why != NULL) return refused(why);
    cmd_printf("Loop-back test: GPIO8 to GPIO12. ARM was low.\n");
    cmd_printf("Edges on GPIO12: %u rising, %u falling (expected %u each).\n",
           (unsigned)res.rises, (unsigned)res.falls, (unsigned)count);
    if (res.rises == 0 && res.falls == 0) {
        cmd_printf("FAIL: No edges arrived. The jumper from GPIO8 to GPIO12 is probably missing.\n");
        return 1;
    }
    uint32_t pairs = count;
    if (res.rises < pairs) pairs = res.rises;
    if (res.falls < pairs) pairs = res.falls;
    cmd_printf("pulse  width cmd   width meas     gap cmd     gap meas\n");
    for (uint32_t i = 0; i < pairs; i++) {
        cmd_printf("%5u  %6u us  %8.2f us", (unsigned)(i + 1), (unsigned)width, res.width_ns[i] / 1000.0);
        if (i + 1 < pairs) {
            cmd_printf("  %7u us  %8.2f us", (unsigned)(period - width), res.gap_ns[i] / 1000.0);
        }
        cmd_printf("\n");
    }
    cmd_printf("%s (tolerance +/- 1 us, and the number of edges must agree).\n", res.pass ? "PASS" : "FAIL");
    return res.pass ? 0 : 1;
}

/* 0.4.0, section 7.2: the time when the firmware makes the ack record. */
static void clock_fields(jsonw_t *w)
{
    jsonw_key(w, "now_us");
    jsonw_i64(w, esp_timer_get_time());
}

static int cmd_clock(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'clock' has no arguments.");
    if (cmd_request() != 0) {
        cmd_ack_fields(clock_fields);
        cmd_ack_text_off();
        return 0;
    }
    cmd_printf("esp_timer %lld us\n", (long long)esp_timer_get_time());
    return 0;
}

static int cmd_status(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'status' has no arguments.");
    strobe_status_t st;
    strobe_get_status(&st);
    cmd_printf("State          %s\n", st.state);
    cmd_printf("Mode           %s\n", strobe_mode_name(st.mode));
    cmd_printf("Seconds left   %u\n", (unsigned)st.seconds_left);
    if (strcmp(st.state, "armed") == 0) {
        cmd_printf("Last user key  %u s ago (ready auto needs less than auto_limit_s)\n", (unsigned)st.since_user_s);
    }
    print_volts("Bank voltage  ", st.bank_mv);
    if (st.recorded_mv >= 0) print_volts("Recorded       ", st.recorded_mv);
    if (strcmp(st.state, "armed") == 0) {
        if (st.low_limit_mv >= 0) print_volts("Low limit     ", st.low_limit_mv);
        else cmd_printf("Low limit      none (bench arm, empty bank)\n");
    }
    cmd_printf("Flashes sent   %u\n", (unsigned)st.flashes);
    cmd_printf("Shot flashes   %u in the last 500 ms (32 at most)\n", (unsigned)st.shot_used);   /* 0.10.0, R15 */
    cmd_printf("Last fault     %s\n", st.last_fault);
    if (st.fault_latched) cmd_printf("A fault is latched. Restart the controller before you arm again.\n");
    shot_print_ball();   /* 0.5.0: the gate and the watch counts */
    return 0;
}

static void register_commands(void)
{
    const esp_console_cmd_t commands[] = {
        { .command = "info", .help = "Report the controller board and the firmware", .func = &cmd_info },
        { .command = "pins", .help = "Show the level of each board pin", .func = &cmd_pins },
        { .command = "bank", .help = "Measure the bank voltage pin (GPIO10)", .func = &cmd_bank },
        { .command = "arm", .help = "arm [seconds] | arm bench [seconds]: arm the strobe (default 30 s, maximum 600 s)",
          .func = &cmd_arm },
        { .command = "disarm", .help = "Set the flash command low, then ARM low", .func = &cmd_disarm },
        { .command = "flash",
          .help = "flash [count] [width_us] [period_us]: defaults 1, 12, 1000; (count-1) x period + width <= 500000 us",
          .func = &cmd_flash },
        { .command = "hold", .help = "Hold test: flash command high for 1 ms (bench arm, empty bank only)",
          .func = &cmd_hold },
        { .command = "flashtest", .help = "flashtest [width_us]: bank voltage before and 5 ms after one flash (default 40)",
          .func = &cmd_flashtest },
        { .command = "selftest",
          .help = "selftest [count] [width_us] [period_us]: loop-back GPIO8 to GPIO12, disarmed only; "
                  "(count-1) x period + width <= 500000 us",
          .func = &cmd_selftest },
        { .command = "status", .help = "State, mode, seconds left, bank voltage, flashes sent, last fault",
          .func = &cmd_status },
        { .command = "clock", .help = "Show the esp_timer time (with a request number: the field now_us)",
          .func = &cmd_clock },
    };
    for (size_t i = 0; i < sizeof(commands) / sizeof(commands[0]); i++) {
        ESP_ERROR_CHECK(esp_console_cmd_register(&commands[i]));
    }
    settings_register_commands();
    shot_register_commands();
    dump_register_command();
    ESP_ERROR_CHECK(esp_console_register_help_command());
}

void app_main(void)
{
    /* Safety first: the flash command and ARM go low before all other work (R9, R10). */
    board_pins_safe();
    esp_err_t adc_err = board_adc_init();
    esp_err_t link_err = link_init();      /* before strobe_init(): the monitor task can report faults */
    /* Section 7.8: a random number for each start-up. Wi-Fi and Bluetooth are off; the entropy comes from the
     * internal 8 MHz oscillator that the bootloader starts for the hardware RNG (ESP-IDF esp_random()). */
    link_set_boot(esp_random());
    esp_err_t strobe_err = strobe_init();
    settings_init();
    esp_err_t cam_err = camera_init();
    esp_err_t mic_err = mic_init();
    esp_err_t radar_err = radar_init();
    esp_err_t shot_err = shot_init();
    esp_err_t dump_err = dump_init();

    print_report();
    if (adc_err != ESP_OK) {
        printf("The bank voltage measurement did not start (error 0x%x). Arming is not possible.\n", adc_err);
    }
    if (strobe_err != ESP_OK) {
        printf("The strobe module did not start (error 0x%x). The flash command and ARM are low.\n", strobe_err);
    }
    if (link_err != ESP_OK) printf("The link did not start (error 0x%x). No records go to the computer.\n", link_err);
    if (cam_err != ESP_OK) printf("The camera module did not start (error 0x%x).\n", cam_err);
    if (mic_err != ESP_OK) printf("The microphone trigger did not start (error 0x%x).\n", mic_err);
    if (radar_err != ESP_OK) printf("The radar did not start (error 0x%x). Shots have no radar data.\n", radar_err);
    if (shot_err != ESP_OK) printf("The shot sequencer did not start (error 0x%x).\n", shot_err);
    if (dump_err != ESP_OK) printf("The dump task did not start (error 0x%x).\n", dump_err);
    s_failed_parts = link_part_bit(LINK_PART_ADC, adc_err != ESP_OK)
                   | link_part_bit(LINK_PART_STROBE, strobe_err != ESP_OK)
                   | link_part_bit(LINK_PART_LINK, link_err != ESP_OK)
                   | link_part_bit(LINK_PART_CAMERA, cam_err != ESP_OK)
                   | link_part_bit(LINK_PART_MIC, mic_err != ESP_OK)
                   | link_part_bit(LINK_PART_RADAR, radar_err != ESP_OK)
                   | link_part_bit(LINK_PART_SEQUENCER, shot_err != ESP_OK)
                   | link_part_bit(LINK_PART_DUMP, dump_err != ESP_OK);
    send_hello();

    /* 0.4.0: own line reader (cmdline.c) in place of the esp_console REPL; the commands stay in esp_console. */
    esp_console_config_t console_config = ESP_CONSOLE_CONFIG_DEFAULT();
    console_config.max_cmdline_length = CMDREQ_LINE_MAX + 1;
    ESP_ERROR_CHECK(esp_console_init(&console_config));
    register_commands();
    printf("\nType 'help' for the commands.\n");
    cmd_set_urgent(shot_urgent);   /* 0.5.0: 'stop' and 'disarm' during 'ball present' (section 8.4) */
    if (link_err == ESP_OK) {
        ESP_ERROR_CHECK(cmdline_start("flopshot> "));
    }
}
