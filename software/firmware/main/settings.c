/*
 * FlopShot: run-time settings. The table gives the name, the range, the unit and the default of each value.
 * The first part of this file is pure (no hardware, no lock). The second part is the store and the commands.
 */
#include "settings.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stddef.h>
#include <math.h>
#include "freertos/FreeRTOS.h"
#include "esp_console.h"
#include "strobe_logic.h"

typedef enum { T_U32, T_FLOAT, T_SYNC } stype_t;

typedef struct {
    const char *name;
    stype_t type;
    size_t off;
    uint32_t min, max;     /* T_U32 */
    float fmin, fmax;      /* T_FLOAT */
    const char *unit;
    const char *help;
} sdesc_t;

#define U32(n, lo, hi, unit, help)  { #n, T_U32, offsetof(settings_t, n), lo, hi, 0, 0, unit, help }

/*
 * Ranges. The strobe values agree with strobe_logic.h (R2 to R4); settings_check() also calls
 * strobe_check_sequence(), so the settings never accept a sequence that the strobe module refuses.
 * The other ranges are FIRST VALUES chosen to keep the radar window inside the ring buffer (radar.h) and the
 * waits short. Change them after measurements.
 */
static const sdesc_t DESC[] = {
    U32(flash_count, 1, STROBE_COUNT_MAX, "", "flashes per shot"),
    U32(flash_width_us, STROBE_WIDTH_MIN_US, STROBE_WIDTH_MAX_US, "us", "flash width"),
    U32(flash_period_us, STROBE_WIDTH_MIN_US + STROBE_GAP_MIN_US, STROBE_PERIOD_MAX_US, "us",
        "start to start; at least width + 400 us; (count - 1) x period + width <= 500000 us"),
    U32(flash_delay_us, 0, 20000, "us", "both shutters open to the first flash (camera_sync strobe)"),
    { "camera_sync", T_SYNC, offsetof(settings_t, camera_sync), 0, 1, 0, 0, "",
      "strobe: wait for the shutter signals; delay: wait camera_delay_us" },
    U32(camera_delay_us, 0, 100000, "us", "camera trigger to the first flash (camera_sync delay)"),
    U32(shutter_timeout_us, 1000, 500000, "us", "longest wait for the two shutters"),
    U32(shutter_open_level, 0, 1, "", "level of GPIO15/GPIO16 while the shutter is open (not measured)"),
    U32(trigger_high_us, 10, 100000, "us", "camera trigger high time"),
    U32(radar_enable, 0, 1, "", "1: the radar detection starts a shot"),
    { "radar_threshold", T_FLOAT, offsetof(settings_t, radar_threshold), 0, 0, 1.5f, 1000.0f, "",
      "block power / noise floor (first value)" },
    U32(radar_blocks, 1, 40, "", "consecutive 5 ms blocks above the threshold (first value)"),
    U32(mic_enable, 0, 1, "", "1: the microphone starts a shot"),
    U32(mic_wait_ms, 0, 1000, "ms", "after a radar start: longest wait for the microphone"),
    U32(radar_pre_ms, 0, 500, "ms", "radar samples before the trigger"),
    U32(radar_post_ms, 0, 1000, "ms", "radar samples after the trigger"),
    U32(lockout_ms, 0, 5000, "ms", "after a shot, triggers are ignored")   /* ARM stays high in the lock-out: keep it short (R5) */,
};
#define N_DESC (sizeof(DESC) / sizeof(DESC[0]))

void settings_defaults(settings_t *s)
{
    *s = (settings_t){
        .flash_count = 3,
        .flash_width_us = 12,
        .flash_period_us = 1500,
        .flash_delay_us = 200,           /* first value */
        .camera_sync = CAMERA_SYNC_STROBE,
        .camera_delay_us = 2000,         /* first value: the camera trigger delay is not known */
        .shutter_timeout_us = 20000,     /* first value */
        .shutter_open_level = 0,         /* hardware-interface.md 5.2: low while open; not measured */
        .trigger_high_us = 1000,         /* first value */
        .radar_enable = 1,
        .radar_threshold = 6.0f,         /* first value */
        .radar_blocks = 3,               /* first value */
        .mic_enable = 1,
        .mic_wait_ms = 50,               /* first value */
        .radar_pre_ms = 50,
        .radar_post_ms = 100,
        .lockout_ms = 500,               /* first value */
    };
}

static const sdesc_t *find(const char *name)
{
    for (size_t k = 0; k < N_DESC; k++) {
        if (strcmp(DESC[k].name, name) == 0) {
            return &DESC[k];
        }
    }
    return NULL;
}

bool settings_parse_u32(const char *text, uint32_t min, uint32_t max, uint32_t *out)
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

/* Digits, one optional '.', more digits. No sign, no exponent. */
static bool parse_float(const char *text, float min, float max, float *out)
{
    if (text == NULL || text[0] == '\0' || strlen(text) > 12) {
        return false;
    }
    int dots = 0, digits = 0;
    for (const char *p = text; *p != '\0'; p++) {
        if (*p == '.') {
            dots++;
        } else if (*p >= '0' && *p <= '9') {
            digits++;
        } else {
            return false;
        }
    }
    if (dots > 1 || digits == 0) {
        return false;
    }
    float v = strtof(text, NULL);
    if (!isfinite(v) || v < min || v > max) {
        return false;
    }
    *out = v;
    return true;
}

const char *settings_check(const settings_t *s)
{
    for (size_t k = 0; k < N_DESC; k++) {
        const sdesc_t *d = &DESC[k];
        const uint8_t *base = (const uint8_t *)s + d->off;
        if (d->type == T_U32) {
            uint32_t v;
            memcpy(&v, base, sizeof(v));
            if (v < d->min || v > d->max) return "A setting is outside its range.";
        } else if (d->type == T_FLOAT) {
            float v;
            memcpy(&v, base, sizeof(v));
            if (!isfinite(v) || v < d->fmin || v > d->fmax) return "A setting is outside its range.";
        } else if (s->camera_sync != CAMERA_SYNC_STROBE && s->camera_sync != CAMERA_SYNC_DELAY) {
            return "camera_sync must be strobe or delay.";
        }
    }
    /* The strobe module checks the same again before each flash (R2, R3, R4). */
    return strobe_check_sequence(s->flash_count, s->flash_width_us, s->flash_period_us);
}

const char *settings_apply(settings_t *s, const char *name, const char *value)
{
    const sdesc_t *d = find(name);
    if (d == NULL) {
        return "The setting is not known. Type 'get' for the list.";
    }
    settings_t c = *s;
    uint8_t *base = (uint8_t *)&c + d->off;
    if (d->type == T_U32) {
        uint32_t v;
        if (!settings_parse_u32(value, d->min, d->max, &v)) {
            return "The value must be a whole number in the range that 'get' shows.";
        }
        memcpy(base, &v, sizeof(v));
    } else if (d->type == T_FLOAT) {
        float v;
        if (!parse_float(value, d->fmin, d->fmax, &v)) {
            return "The value must be a decimal number in the range that 'get' shows.";
        }
        memcpy(base, &v, sizeof(v));
    } else {
        if (strcmp(value, "strobe") == 0) c.camera_sync = CAMERA_SYNC_STROBE;
        else if (strcmp(value, "delay") == 0) c.camera_sync = CAMERA_SYNC_DELAY;
        else return "camera_sync must be strobe or delay.";
    }
    const char *why = settings_check(&c);
    if (why != NULL) {
        return why;
    }
    *s = c;
    return NULL;
}

bool settings_format(const settings_t *s, const char *name, char *buf, unsigned len)
{
    const sdesc_t *d = find(name);
    if (d == NULL) {
        return false;
    }
    const uint8_t *base = (const uint8_t *)s + d->off;
    if (d->type == T_U32) {
        uint32_t v;
        memcpy(&v, base, sizeof(v));
        snprintf(buf, len, "%u", (unsigned)v);
    } else if (d->type == T_FLOAT) {
        float v;
        memcpy(&v, base, sizeof(v));
        snprintf(buf, len, "%.2f", (double)v);
    } else {
        snprintf(buf, len, "%s", s->camera_sync == CAMERA_SYNC_DELAY ? "delay" : "strobe");
    }
    return true;
}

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
    /* Parse and check on a copy outside the spinlock; store the result inside it. The console is the only writer. */
    settings_t c;
    settings_get(&c);
    const char *why = settings_apply(&c, name, value);
    if (why == NULL) {
        portENTER_CRITICAL(&s_mux);
        s_cur = c;
        portEXIT_CRITICAL(&s_mux);
    }
    return why;
}

static void print_one(const settings_t *s, const sdesc_t *d)
{
    char v[24];
    settings_format(s, d->name, v, sizeof(v));
    if (d->type == T_U32) {
        printf("%-19s %-8s %-3s (%u to %u) %s\n", d->name, v, d->unit, (unsigned)d->min, (unsigned)d->max, d->help);
    } else if (d->type == T_FLOAT) {
        printf("%-19s %-8s %-3s (%.1f to %.1f) %s\n", d->name, v, d->unit, (double)d->fmin, (double)d->fmax, d->help);
    } else {
        printf("%-19s %-8s %-3s (strobe or delay) %s\n", d->name, v, d->unit, d->help);
    }
}

static int cmd_get(int argc, char **argv)
{
    settings_t s;
    settings_get(&s);
    if (argc == 1) {
        for (size_t k = 0; k < N_DESC; k++) print_one(&s, &DESC[k]);
        return 0;
    }
    if (argc != 2) {
        printf("Refused: Use: get [name].\n");
        return 1;
    }
    const sdesc_t *d = find(argv[1]);
    if (d == NULL) {
        printf("Refused: The setting is not known. Type 'get' for the list.\n");
        return 1;
    }
    print_one(&s, d);
    return 0;
}

static int cmd_set(int argc, char **argv)
{
    if (argc != 3) {
        printf("Refused: Use: set <name> <value>.\n");
        return 1;
    }
    const char *why = settings_set(argv[1], argv[2]);
    if (why != NULL) {
        printf("Refused: %s\n", why);
        return 1;
    }
    settings_t s;
    settings_get(&s);
    print_one(&s, find(argv[1]));
    printf("The value applies from the next shot.\n");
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
