/*
 * FlopShot: run-time settings, the store and the console commands 'set' and 'get'.
 * settings_logic.c has the table and the pure functions.
 */
#include "settings.h"
#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_console.h"
#include "cmdline.h"
#include "shot.h"
#include "club_logic.h"
#include "radar.h"
#include "strobe.h"
#include "watch_logic.h"
#include "esp_timer.h"

/* Review M2: the longest wait of a watch 'set' for the IDLE state after 'stop'. */
#define SETTINGS_IDLE_WAIT_MS  2500

/* ---------------------------------------------------------------------------------------------------------- */
/* Store and console commands                                                                                 */

static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static settings_t s_cur;

void settings_init(void)
{
    settings_t d;
    settings_defaults(&d);
    portENTER_CRITICAL(&s_mux);
    s_cur = d;
    portEXIT_CRITICAL(&s_mux);
}

void settings_get(settings_t *out)
{
    portENTER_CRITICAL(&s_mux);
    *out = s_cur;
    portEXIT_CRITICAL(&s_mux);
}

const char *settings_set(const char *name, const char *value)
{
    /* 0.5.0, section 8.1: the watch settings (0.11.0: also the radar detector settings, 0.12.0: also the
     * club flash settings) only in IDLE with the strobe disarmed. The console is the only task that starts an arm ('ready', 'arm'), and it also runs this
     * function, so the state cannot change between the check and the store. 0.15.0: only impact_offset_mm can also
     * change while the strobe is armed. A shot can then start between the check and the store: it has the old value or the
     * new one, in one copy for the complete shot (shot.c). */
    bool idle = shot_is_idle();
    bool armed = strobe_is_armed();
    if (settings_check_when(name, idle, armed, shot_is_active()) != NULL && !armed) {
        /* Review M2: after 'stop' the sequencer sends its last records before it is IDLE (a slow link: about
         * 1.6 s). If the only reason is "not IDLE" and the strobe is disarmed, wait for IDLE. Nothing can arm in this
         * time: only the console arms, and the console is here. */
        int64_t end = esp_timer_get_time() + (int64_t)SETTINGS_IDLE_WAIT_MS * 1000;
        while (!shot_is_idle() && esp_timer_get_time() < end) {
            vTaskDelay(pdMS_TO_TICKS(10));
        }
        idle = shot_is_idle();
        armed = strobe_is_armed();
    }
    const char *when = settings_check_when(name, idle, armed, shot_is_active());
    if (when != NULL) {
        return when;
    }
    /* Parse and check on a copy outside the spinlock; store the result inside it. The console is the only writer. */
    settings_t c;
    settings_get(&c);
    const char *why = settings_apply(&c, name, value);
    if (why == NULL) {
        portENTER_CRITICAL(&s_mux);
        s_cur = c;
        portEXIT_CRITICAL(&s_mux);
        if (settings_is_radar_detector(name) || strcmp(name, "club_auto") == 0) {   /* 0.13.0: also club_auto */
            radar_detect_config(&c);   /* 0.11.0: at once, so that the noise floor is ready before the next arm */
        }
    }
    return why;
}

static void print_one(const settings_t *s, size_t k)
{
    char line[200];
    if (settings_line(s, k, line, sizeof(line))) {
        cmd_printf("%s\n", line);
    }
}

/* 0.4.0, controller-link.md section 7.3: 'get' with a request number puts all settings and the ranges in the
 * ack record. Called by the link while it makes the ack line. */
static void get_ack_fields(jsonw_t *w)
{
    settings_t s;
    settings_get(&s);
    jsonw_key(w, "settings");
    settings_json(w, &s);
    jsonw_key(w, "ranges");
    settings_ranges_json(w);
}

static int cmd_get(int argc, char **argv)
{
    settings_t s;
    settings_get(&s);
    int one = -1;
    if (argc > 2) {
        cmd_printf("Refused: Use: get [name].\n");
        return 1;
    }
    if (argc == 2) {
        one = settings_index(argv[1]);
        if (one < 0) {
            cmd_printf("Refused: The setting is not known. Type 'get' for the list.\n");
            return 1;
        }
    }
    if (cmd_request() != 0) {
        /* Section 7.3: the record has the values; the text field stays empty, so the line stays short. The
         * table does not go to the console either: the app reads the record. */
        cmd_ack_fields(get_ack_fields);
        cmd_ack_text_off();
        return 0;
    }
    if (one >= 0) {
        print_one(&s, (size_t)one);
    } else {
        for (size_t k = 0; k < settings_count(); k++) print_one(&s, k);
    }
    return 0;
}

static int cmd_set(int argc, char **argv)
{
    if (argc != 3) {
        cmd_printf("Refused: Use: set <name> <value>.\n");
        return 1;
    }
    const char *why = settings_set(argv[1], argv[2]);
    if (why != NULL) {
        cmd_printf("Refused: %s\n", why);
        return 1;
    }
    settings_t s;
    settings_get(&s);
    print_one(&s, (size_t)settings_index(argv[1]));
    if (strcmp(argv[1], "impact_offset_mm") == 0) {   /* 0.15.0 */
        cmd_printf("The value applies from the next shot.\n");
    } else if (watch_is_watch_setting(argv[1]) || settings_is_club(argv[1])) {   /* 0.12.0: also the club flashes */
        cmd_printf("The value applies from the next arm.\n");
    } else if (settings_is_radar_detector(argv[1])) {   /* 0.11.0, section 12.4 */
        cmd_printf("The value applies now. The radar detector starts again if it uses this value and the value "
                   "changed.\n");
    } else if (strncmp(argv[1], "cal_flash_", strlen("cal_flash_")) == 0) {   /* 0.8.0, section 11.1 */
        cmd_printf("The value applies from the next command 'calframes'.\n");
    } else {
        cmd_printf("The value applies from the next shot.\n");
    }
    /* 0.12.0, section 13.1: the shot does not wait until the end of the club flashes. */
    if (strcmp(argv[1], "club_flash_count") == 0 || strcmp(argv[1], "mic_wait_ms") == 0
        || strcmp(argv[1], "club_auto") == 0 || strcmp(argv[1], "impact_margin_us") == 0
        || strcmp(argv[1], "radar_detector") == 0      /* 0.13.0: also these three */
        || strcmp(argv[1], "impact_offset_mm") == 0) { /* 0.14.0 */
        const char *warning = club_wait_warning(&s);
        if (warning != NULL) cmd_printf("%s\n", warning);
    }
    return 0;
}

void settings_register_commands(void)
{
    const esp_console_cmd_t commands[] = {
        { .command = "get", .help = "get [name]: show the settings of the shot sequence", .func = &cmd_get },
        { .command = "set", .help = "set <name> <value>: change one setting (not kept after a restart)",
          .func = &cmd_set },
    };
    for (size_t k = 0; k < sizeof(commands) / sizeof(commands[0]); k++) {
        ESP_ERROR_CHECK(esp_console_cmd_register(&commands[k]));
    }
}
