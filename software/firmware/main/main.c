/*
 * FlopShot controller firmware 0.3.0: the capture pipeline.
 *
 * This build puts the board pins in their safe condition, reports the controller board, gives a console,
 * operates the strobe (strobe.c), and runs the shot sequence (shot.c): radar and microphone triggers, the
 * camera triggers and shutter signals, the flashes, and the records to the computer (link.c).
 * It never starts Wi-Fi or Bluetooth (the radar module is approximately 10 mm from the antenna).
 * Nobody has run this version on hardware.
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
#include "board.h"
#include "strobe.h"
#include "blank.h"
#include "settings.h"
#include "link.h"
#include "camera.h"
#include "mic.h"
#include "radar.h"
#include "shot.h"

#define FW_NAME    "FlopShot firmware"
#define FW_VERSION "0.3.0"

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

static void print_report(void)
{
    esp_chip_info_t chip;
    esp_chip_info(&chip);
    uint32_t flash_bytes = 0;
    esp_err_t flash_err = esp_flash_get_physical_size(NULL, &flash_bytes);
    size_t psram_bytes = esp_psram_is_initialized() ? esp_psram_get_size() : 0;
    uint8_t mac[6] = { 0 };
    esp_read_mac(mac, ESP_MAC_WIFI_STA);

    printf("\n%s %s\n", FW_NAME, FW_VERSION);
    printf("ESP-IDF        %s\n", esp_get_idf_version());
    printf("Chip           %s, revision %d.%d, %d cores\n",
           chip.model == CHIP_ESP32S3 ? "ESP32-S3" : "NOT an ESP32-S3", chip.revision / 100, chip.revision % 100, chip.cores);
    if (flash_err == ESP_OK) {
        printf("Flash          %" PRIu32 " MB %s\n", flash_bytes / (1024 * 1024),
               flash_bytes == 16u * 1024 * 1024 ? "(as the design assumes: N16)" : "(the design assumes 16 MB)");
    } else {
        printf("Flash          size not read (error 0x%x)\n", flash_err);
    }
    if (psram_bytes) {
        printf("PSRAM          %u MB, octal %s\n", (unsigned)(psram_bytes / (1024 * 1024)),
               psram_bytes == 8u * 1024 * 1024 ? "(as the design assumes: R8)" : "(the design assumes 8 MB)");
    } else {
        printf("PSRAM          no octal PSRAM found (the design assumes the N16R8 module)\n");
    }
    printf("MAC address    %02x:%02x:%02x:%02x:%02x:%02x\n", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    printf("Reset reason   %s\n", reset_reason_text(esp_reset_reason()));
    printf("Free memory    %u kB internal, %u kB PSRAM\n",
           (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024), (unsigned)(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024));
    printf("Up time        %lld s\n", (long long)(esp_timer_get_time() / 1000000));
    printf("Console        USB Serial/JTAG (the USB port of the ESP32-S3)\n");
    strobe_status_t st;
    strobe_get_status(&st);
    printf("Strobe         %s. Type 'status' for the details.\n", st.state);
    printf("Sequencer      %s. Type 'shot' for the details.\n", shot_is_idle() ? "IDLE" : "active");
}

static int refused(const char *why);

static int cmd_info(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'info' has no arguments.");
    print_report();
    link_hello(FW_VERSION);   /* the computer can ask for the hello record again */
    return 0;
}

static int cmd_pins(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'pins' has no arguments.");
    board_print_pins();
    return 0;
}

/* ---- Argument parsing: digits only, no sign, no spaces, no other characters. Garbage is rejected. ---- */

static bool parse_u32(const char *text, uint32_t min, uint32_t max, uint32_t *out)
{
    if (text == NULL || text[0] == '\0' || strlen(text) > 9) {
        return false;
    }
    uint32_t v = 0;
    for (const char *p = text; *p != '\0'; p++) {
        if (*p < '0' || *p > '9') {
            return false;
        }
        v = v * 10 + (uint32_t)(*p - '0');
    }
    if (v < min || v > max) {
        return false;
    }
    *out = v;
    return true;
}

static void print_volts(const char *label, int mv)
{
    if (mv < 0) {
        printf("%s not available\n", label);
    } else {
        printf("%s %d.%02d V\n", label, mv / 1000, (mv % 1000) / 10);
    }
}

static int refused(const char *why)
{
    printf("Refused: %s\n", why);
    return 1;
}

static int cmd_bank(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'bank' has no arguments.");
    int mv = 0;
    esp_err_t err = board_vbank_pin_mv_mean(64, &mv);
    if (err != ESP_OK) {
        printf("The measurement failed (error 0x%x).\n", err);
        return 1;
    }
    int bank_mv = strobe_bank_mv_from_pin_mv(mv);
    printf("GPIO10: %d mV. Bank voltage: %d.%02d V.\n", mv, bank_mv / 1000, (bank_mv % 1000) / 10);
    printf("Without the timing and strobe board, this pin has no connection and the value has no meaning.\n");
    return 0;
}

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
    if (argc == next + 1 && !parse_u32(argv[next], STROBE_ARM_MIN_S, STROBE_ARM_MAX_S, &seconds)) {
        return refused("The arm time must be a whole number of seconds from 1 to 600.");
    }
    if (!shot_is_idle()) return refused("The sequencer is not IDLE. Type 'stop' first.");
    strobe_arm_info_t info;
    const char *why = strobe_arm(mode, seconds, &info);
    if (why != NULL) return refused(why);
    printf("ARMED (%s arm) for %u s. Type 'disarm' to stop.\n", strobe_mode_name(mode), (unsigned)seconds);
    print_volts("Bank voltage at arm:", info.bank_mv);
    if (mode == STROBE_MODE_BENCH) {
        printf("BENCH ARM: THE LOWER LIMIT OF 13.0 V IS NOT APPLICABLE. The bank voltage window is not enforced.\n");
        printf("The upper limit of 15.8 V is applicable.\n");
        if (info.low_limit_mv < 0) {
            printf("The bank is empty (below 2.0 V at arm). There is NO low-voltage check in this arm.\n");
        } else {
            print_volts("Low-voltage fault limit (recorded voltage minus 1.0 V or 15 %, the larger):", info.low_limit_mv);
        }
    } else {
        printf("Low-voltage fault limit: 12.00 V for more than 1 s.\n");
    }
    return 0;
}

static int cmd_disarm(int argc, char **argv)
{
    strobe_disarm();   /* R5: disarm always succeeds, also with wrong arguments */
    printf("Disarmed. The flash command and ARM are low.\n");
    if (argc != 1) printf("The command 'disarm' has no arguments. The arguments were ignored.\n");
    return 0;
}

static int cmd_flash(int argc, char **argv)
{
    uint32_t count = 1, width = 12, period = 1000;
    if (argc > 4) return refused("Too many arguments. Use: flash [count] [width_us] [period_us].");
    if (argc > 1 && !parse_u32(argv[1], 1, STROBE_COUNT_MAX, &count)) {
        return refused("The count must be a whole number from 1 to 16.");
    }
    if (argc > 2 && !parse_u32(argv[2], STROBE_WIDTH_MIN_US, STROBE_WIDTH_MAX_US, &width)) {
        return refused("The width must be a whole number of microseconds from 1 to 40.");
    }
    if (argc > 3 && !parse_u32(argv[3], 1, STROBE_PERIOD_MAX_US, &period)) {
        return refused("The period must be a whole number of microseconds from 1 to 100000.");
    }
    if (!shot_is_idle()) return refused("The sequencer is not IDLE. Type 'stop' first.");
    static strobe_record_t rec;
    blank_begin();   /* the triggers ignore each flash (blank.h) */
    const char *why = strobe_flash(count, width, period, &rec);
    blank_end_after_strobe();
    if (why != NULL) return refused(why);
    printf("Sent %u flash(es) of %u us, period %u us.\n", (unsigned)count, (unsigned)width, (unsigned)period);
    printf("First flash at esp_timer %lld us (estimate).\n", (long long)rec.first_start_us);
    return 0;
}

static int cmd_hold(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'hold' has no arguments.");
    if (!shot_is_idle()) return refused("The sequencer is not IDLE. Type 'stop' first.");
    blank_begin();
    const char *why = strobe_hold_test();
    blank_end_after_strobe();
    if (why != NULL) return refused(why);
    printf("The flash command was high for 1 ms, one time.\n");
    printf("Examine the logic analyser. The hardware must end the flash after approximately 47 us.\n");
    return 0;
}

static int cmd_flashtest(int argc, char **argv)
{
    uint32_t width = STROBE_WIDTH_MAX_US;
    if (argc > 2) return refused("Too many arguments. Use: flashtest [width_us].");
    if (argc == 2 && !parse_u32(argv[1], STROBE_WIDTH_MIN_US, STROBE_WIDTH_MAX_US, &width)) {
        return refused("The width must be a whole number of microseconds from 1 to 40.");
    }
    if (!shot_is_idle()) return refused("The sequencer is not IDLE. Type 'stop' first.");
    strobe_flash_test_t res;
    blank_begin();
    const char *why = strobe_flash_test(width, &res);
    blank_end_after_strobe();
    if (why != NULL) return refused(why);
    int diff = res.before_mv - res.after_mv;
    printf("One flash of %u us.\n", (unsigned)width);
    print_volts("Bank voltage before the flash:", res.before_mv);
    printf("Bank voltage after the flash:  %d.%02d V (measured from %ld us to %ld us after the flash)\n",
           res.after_mv / 1000, (res.after_mv % 1000) / 10, (long)res.after_start_us,
           (long)(res.after_start_us + res.after_window_us));
    printf("Decrease: %d mV. A flash of 15 A for 47 us gives approximately 320 mV (calculated);\n", diff);
    printf("for %u us expect approximately %u mV.\n", (unsigned)width, (unsigned)(320 * width / 47));
    return 0;
}

static int cmd_selftest(int argc, char **argv)
{
    uint32_t count = 4, width = 12, period = 1000;
    if (argc > 4) return refused("Too many arguments. Use: selftest [count] [width_us] [period_us].");
    if (argc > 1 && !parse_u32(argv[1], 1, STROBE_COUNT_MAX, &count)) {
        return refused("The count must be a whole number from 1 to 16.");
    }
    if (argc > 2 && !parse_u32(argv[2], STROBE_WIDTH_MIN_US, STROBE_WIDTH_MAX_US, &width)) {
        return refused("The width must be a whole number of microseconds from 1 to 40.");
    }
    if (argc > 3 && !parse_u32(argv[3], 1, STROBE_PERIOD_MAX_US, &period)) {
        return refused("The period must be a whole number of microseconds from 1 to 100000.");
    }
    if (!shot_is_idle()) return refused("The sequencer is not IDLE. Type 'stop' first.");
    static strobe_selftest_t res;
    const char *why = strobe_selftest(count, width, period, &res);
    if (why != NULL) return refused(why);
    printf("Loop-back test: GPIO8 to GPIO12. ARM was low.\n");
    printf("Edges on GPIO12: %u rising, %u falling (expected %u each).\n",
           (unsigned)res.rises, (unsigned)res.falls, (unsigned)count);
    if (res.rises == 0 && res.falls == 0) {
        printf("FAIL: No edges arrived. The jumper from GPIO8 to GPIO12 is probably missing.\n");
        return 1;
    }
    uint32_t pairs = count;
    if (res.rises < pairs) pairs = res.rises;
    if (res.falls < pairs) pairs = res.falls;
    printf("pulse  width cmd   width meas     gap cmd     gap meas\n");
    for (uint32_t i = 0; i < pairs; i++) {
        printf("%5u  %6u us  %8.2f us", (unsigned)(i + 1), (unsigned)width, res.width_ns[i] / 1000.0);
        if (i + 1 < pairs) {
            printf("  %7u us  %8.2f us", (unsigned)(period - width), res.gap_ns[i] / 1000.0);
        }
        printf("\n");
    }
    printf("%s (tolerance +/- 1 us, and the number of edges must agree).\n", res.pass ? "PASS" : "FAIL");
    return res.pass ? 0 : 1;
}

static int cmd_status(int argc, char **argv)
{
    if (argc != 1) return refused("The command 'status' has no arguments.");
    strobe_status_t st;
    strobe_get_status(&st);
    printf("State          %s\n", st.state);
    printf("Mode           %s\n", strobe_mode_name(st.mode));
    printf("Seconds left   %u\n", (unsigned)st.seconds_left);
    print_volts("Bank voltage  ", st.bank_mv);
    if (st.recorded_mv >= 0) print_volts("Recorded       ", st.recorded_mv);
    if (strcmp(st.state, "armed") == 0) {
        if (st.low_limit_mv >= 0) print_volts("Low limit     ", st.low_limit_mv);
        else printf("Low limit      none (bench arm, empty bank)\n");
    }
    printf("Flashes sent   %u\n", (unsigned)st.flashes);
    printf("Last fault     %s\n", st.last_fault);
    if (st.fault_latched) printf("A fault is latched. Restart the controller before you arm again.\n");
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
    };
    for (size_t i = 0; i < sizeof(commands) / sizeof(commands[0]); i++) {
        ESP_ERROR_CHECK(esp_console_cmd_register(&commands[i]));
    }
    settings_register_commands();
    shot_register_commands();
    ESP_ERROR_CHECK(esp_console_register_help_command());
}

void app_main(void)
{
    /* Safety first: the flash command and ARM go low before all other work (R9, R10). */
    board_pins_safe();
    esp_err_t adc_err = board_adc_init();
    esp_err_t link_err = link_init();      /* before strobe_init(): the monitor task can report faults */
    esp_err_t strobe_err = strobe_init();
    settings_init();
    esp_err_t cam_err = camera_init();
    esp_err_t mic_err = mic_init();
    esp_err_t radar_err = radar_init();
    esp_err_t shot_err = shot_init();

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
    link_hello(FW_VERSION);

    esp_console_repl_t *repl = NULL;
    esp_console_repl_config_t repl_config = ESP_CONSOLE_REPL_CONFIG_DEFAULT();
    repl_config.prompt = "flopshot> ";
    repl_config.max_cmdline_length = 128;
    esp_console_dev_usb_serial_jtag_config_t hw_config = ESP_CONSOLE_DEV_USB_SERIAL_JTAG_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_console_new_repl_usb_serial_jtag(&hw_config, &repl_config, &repl));
    register_commands();
    printf("\nType 'help' for the commands.\n");
    ESP_ERROR_CHECK(esp_console_start_repl(repl));
}
