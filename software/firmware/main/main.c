/*
 * FlopShot controller firmware: bring-up build.
 *
 * This build does not operate the strobe, the cameras or the radar.
 * It puts the board pins in their safe condition, reports the controller board, and gives a console.
 */
#include <stdio.h>
#include <string.h>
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

#define FW_NAME    "FlopShot bring-up"
#define FW_VERSION "0.1.0"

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
    printf("Strobe         FLASH low, ARM low. This build cannot command a flash.\n");
}

static int cmd_info(int argc, char **argv)
{
    print_report();
    return 0;
}

static int cmd_pins(int argc, char **argv)
{
    board_print_pins();
    return 0;
}

static int cmd_bank(int argc, char **argv)
{
    int mv = 0;
    esp_err_t err = board_read_vbank_pin_mv(&mv);
    if (err != ESP_OK) {
        printf("The measurement failed (error 0x%x).\n", err);
        return 1;
    }
    printf("GPIO10: %d mV. Bank voltage: %.2f V.\n", mv, (mv / 1000.0f) / VBANK_DIVIDER);
    printf("Without the timing and strobe board, this pin has no connection and the value has no meaning.\n");
    return 0;
}

static void register_commands(void)
{
    const esp_console_cmd_t commands[] = {
        { .command = "info", .help = "Report the controller board and the firmware", .func = &cmd_info },
        { .command = "pins", .help = "Show the level of each board pin", .func = &cmd_pins },
        { .command = "bank", .help = "Measure the bank voltage pin (GPIO10)", .func = &cmd_bank },
    };
    for (size_t i = 0; i < sizeof(commands) / sizeof(commands[0]); i++) {
        ESP_ERROR_CHECK(esp_console_cmd_register(&commands[i]));
    }
    ESP_ERROR_CHECK(esp_console_register_help_command());
}

void app_main(void)
{
    /* Safety first: the flash command and ARM go low before all other work. */
    board_pins_safe();

    print_report();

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
