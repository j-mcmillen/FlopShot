/*
 * FlopShot: run-time settings, pure part (no hardware, no lock). The table gives the name, the range, the unit
 * and the default of each value. settings.c has the store and the console commands.
 * test/run_host_tests.sh tests this file on a computer.
 */
#include "settings.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <stddef.h>
#include <math.h>
#include "strobe_logic.h"
#include "watch_logic.h"
#include "blank_logic.h"
#include "club_logic.h"

typedef enum { T_U32, T_I32, T_FLOAT, T_SYNC } stype_t;

typedef struct {
    const char *name;
    stype_t type;
    size_t off;
    uint32_t min, max;     /* T_U32; T_I32: the two values as int32_t */
    float fmin, fmax;      /* T_FLOAT */
    const char *unit;
    const char *help;
} sdesc_t;

#define U32(n, lo, hi, unit, help)  { #n, T_U32, offsetof(settings_t, n), lo, hi, 0, 0, unit, help }
#define I32(n, lo, hi, unit, help) \
    { #n, T_I32, offsetof(settings_t, n), (uint32_t)(lo), (uint32_t)(hi), 0, 0, unit, help }

/* The help texts of flash_period_us and watch_flash_div in DESC name these limits as literal numbers. A change of a
 * limit stops the build here: change the text with it. */
_Static_assert(STROBE_GAP_MIN_US == 400, "DESC flash_period_us: the help names width + 400 us");
_Static_assert(STROBE_SEQUENCE_MAX_US == 500000, "DESC flash_period_us: the help names 500000 us");
_Static_assert(WATCH_LIT_SPACING_MIN_US == 101000, "DESC watch_flash_div: the help names 101000 us");
_Static_assert(STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US == 420,
               "DESC club_flash_period_us and settings_check: the texts name 420 us");
_Static_assert(RADAR_BAND_MIN_HZ == 200, "DESC radar_max_hz and settings_check: the texts name 200 Hz");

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
      "power / noise floor; v0: the block, v1: approaching side of the band (first value)" },
    U32(radar_blocks, 1, 40, "", "consecutive 5 ms blocks above the threshold (first value)"),
    U32(mic_enable, 0, 1, "", "1: the microphone starts a shot"),
    U32(mic_wait_ms, 0, 1000, "ms", "after a radar start: longest wait for the microphone"),
    U32(radar_pre_ms, 0, RADAR_PRE_MS_MAX, "ms", "radar samples before the trigger"),
    U32(radar_post_ms, 0, RADAR_POST_MS_MAX, "ms", "radar samples after the trigger"),
    U32(lockout_ms, 0, 5000, "ms", "after a shot, triggers are ignored"),   /* ARM stays high in the lock-out: keep it short (R5) */
    /* 0.4.0, controller-link.md section 7.4 (R5): 'ready auto' is refused if the last user extension is older. */
    U32(auto_limit_s, 0, STROBE_AUTO_LIMIT_MAX_S, "s", "ready auto: refused after this time from the last user key; "
        "0: off"),
    /* 0.5.0, controller-link.md section 8.1 (R11, R12, R13). Only in IDLE (settings_check_when). */
    U32(watch_hz, 0, WATCH_HZ_MAX, "Hz", "watch frames per second; 0: none"),
    U32(watch_flash_div, 0, WATCH_DIV_MAX, "", "a watch flash on every Nth watch frame; 0: none; "
        "watch_flash_div x 1000000 / watch_hz >= 101000 us"),
    U32(watch_flash_width_us, STROBE_WIDTH_MIN_US, STROBE_WIDTH_MAX_US, "us", "time of one watch flash"),
    U32(ball_gate, 0, 1, "", "1: in a normal arm, a trigger starts a shot only while the ball gate is open"),
    U32(ball_hold_s, WATCH_HOLD_MIN_S, WATCH_HOLD_MAX_S, "s", "the ball gate closes after this time"),
    /* 0.6.0, controller-link.md section 9.1 (issue #162): the microphone blank after each flash. First value. */
    U32(mic_blank_after_us, 0, BLANK_MIC_AFTER_MAX_US, "us", "microphone ignored after each flash (first value)"),
    /* 0.6.1, controller-link.md section 9.5: the microphone blank on or off. */
    U32(mic_blank, 0, 1, "", "1: the microphone is ignored near each flash; 0: not ignored"),
    /* 0.8.0, controller-link.md section 11.1 (issue #132, R14): the same limits as the flashes of a shot. */
    U32(cal_flash_count, 1, STROBE_COUNT_MAX, "", "flashes per calibration frame"),
    U32(cal_flash_width_us, STROBE_WIDTH_MIN_US, STROBE_WIDTH_MAX_US, "us", "time of one calibration flash"),
    U32(cal_flash_period_us, STROBE_WIDTH_MIN_US + STROBE_GAP_MIN_US, STROBE_PERIOD_MAX_US, "us",
        "start to start, calibration flashes; the rules of flash_period_us"),
    /* 0.11.0, controller-link.md section 12.4 (issue #413). Only in IDLE (settings_check_when). The ranges of the
     * parameters of v1 are those of its descriptor (radar_det_v1.c). */
    U32(radar_detector, 0, 1, "", "club detector: 0: v0 (block power), 1: v1 (speed band and direction)"),
    U32(radar_min_hz, 200, 5000, "Hz", "v1: low limit of the speed band; 161 Hz is 1 m/s (first value)"),
    U32(radar_max_hz, 1000, 23800, "Hz", "v1: high limit of the speed band; at least radar_min_hz + 200 Hz (first value)"),
    { "radar_dir_ratio", T_FLOAT, offsetof(settings_t, radar_dir_ratio), 0, 0, 0.0f, 100.0f, "",
      "v1: approaching power / receding power (first value)" },
    I32(radar_direction, -1, 1, "", "v1: sign of the frequency of a club that comes nearer; 0: the two sides"),
    U32(radar_track_hz, 0, 10000, "Hz", "v1: largest step of the peak between two blocks; 0: off"),
    /* 0.12.0, controller-link.md section 13.1 (issue #504). Only in IDLE (settings_check_when). First values. */
    U32(club_flash_count, 0, STROBE_COUNT_MAX, "", "club flashes after a radar start, before the impact; 0: off"),
    U32(club_flash_period_us, STROBE_WIDTH_MIN_US + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US, STROBE_PERIOD_MAX_US, "us",
        "start to start, club flashes; at least flash_width_us + 420 us"),
    U32(club_delay_us, 0, 200000, "us", "radar detection to the first club flash (first value)"),
    U32(ball_predict_us, 0, STROBE_SEQUENCE_MAX_US, "us",
        "radar detection to the ball flashes if no microphone edge came; 0: off (first value)"),
    /* 0.13.0, controller-link.md section 14.1 (issue #286). Only in IDLE (settings_check_when). */
    U32(club_auto, 0, 2, "", "1: the club speed gives the times of the flashes, 2: the radar curve (detector v1)"),
    U32(impact_margin_us, 0, 50000, "us", "with club_auto 1: predicted impact to the ball flashes if no microphone edge came"),
    /* 0.14.0, controller-link.md section 15.1 (issue #546). Only in IDLE (settings_check_when). 0.15.0: impact_offset_mm
     * also between two shots (section 16.1). */
    I32(impact_offset_mm, IMPACT_OFFSET_MIN_MM, IMPACT_OFFSET_MAX_MM, "mm",   /* 0.16.0: also negative (issue #690) */
        "with club_auto 2: from the pass at the radar to the impact, in the radar speed scale; negative: impact first"),
    U32(mic_early_us, 0, 50000, "us",
        "with club_auto 2: a microphone edge earlier than this before the predicted impact starts nothing"),
};
#define N_DESC (sizeof(DESC) / sizeof(DESC[0]))

void settings_defaults(settings_t *s)
{
    *s = (settings_t){
        .flash_count = 8,                /* owner decision of 12 December 2026: the pattern of the first tests */
        .flash_width_us = 12,
        .flash_period_us = 1750,         /* docs/safety.md section 2.4 has the exposure calculation of this pattern */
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
        .mic_wait_ms = 200,              /* 0.15.0 (issue #625; before: 50): club_auto 2 needs 178.6 ms or more with
                                          * the values below, club_wait_warning() */
        .radar_pre_ms = 50,
        .radar_post_ms = 100,
        .lockout_ms = 500,               /* first value */
        .auto_limit_s = 3600,            /* owner decision (controller-link.md section 7.4) */
        .watch_hz = 0,                   /* 0.5.0: the defaults switch the feature off (0.4.0 behaviour) */
        .watch_flash_div = 0,
        .watch_flash_width_us = 12,
        .ball_gate = 0,
        .ball_hold_s = 120,
        .mic_blank_after_us = BLANK_MIC_AFTER_DEFAULT_US,   /* 0.6.1: 0 (0.6.0: 1500 us, the value of 0.5.0) */
        .mic_blank = 0,                  /* 0.6.1, owner decision of 12 December 2026: off until a measurement on
                                            the board shows that a flash disturbs the microphone */
        .cal_flash_count = 8,            /* 0.8.0, owner decision of 24 December 2026 (issue #132) */
        .cal_flash_width_us = 40,        /* docs/safety.md section 2.5 has the exposure calculation of this pattern */
        .cal_flash_period_us = 1500,
        .radar_detector = 1,             /* 0.11.0 (issue #413): v0 detects the backswing (bench, 27 December 2026) */
        .radar_min_hz = 1050,            /* 0.15.0 (issue #625; before: 1500): slow chips. The table of radar_curve.h is
                                          * for the detections with this value */
        .radar_max_hz = 10000,           /* first value */
        .radar_dir_ratio = 2.0f,         /* first value */
        .radar_direction = -1,           /* measured on the rev N board on 27 December 2026 */
        .radar_track_hz = 0,
        .club_flash_count = 4,           /* 0.15.0 (before: 0), a decision of the owner (issue #625). It needs a predicted
                                          * start: club_auto 2, or a mic_wait_ms that contains ball_predict_us */
        .club_flash_period_us = 5000,    /* first value: 16 flashes are from 30 ms to 105 ms after the detection. The
                                          * shot waits for the edge only until mic_wait_ms. */
        .club_delay_us = 30000,          /* first value */
        .ball_predict_us = 62000,        /* first value: the median of the measured times to the microphone edge. With
                                          * club_auto 1 or 2: only for a shot with no speed or no estimate */
        .club_auto = 2,                  /* 0.15.0 (before: 0), a decision of the owner (issue #625) */
        .impact_margin_us = 5000,        /* 0.15.0 (before: 0), a decision of the owner (issue #625): the microphone
                                          * corrects the start until this time after the predicted impact */
        .impact_offset_mm = 50,          /* 0.14.0 (issue #546), first value: the normal position of the unit */
        .mic_early_us = 7000,            /* 0.14.0, first value */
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

bool settings_parse_i32(const char *text, int32_t min, int32_t max, int32_t *out)
{
    if (text == NULL) {
        return false;
    }
    bool negative = text[0] == '-';
    uint32_t digits;
    if (!settings_parse_u32(negative ? text + 1 : text, 0, 999999999u, &digits)) {
        return false;
    }
    int32_t v = negative ? -(int32_t)digits : (int32_t)digits;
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
        } else if (d->type == T_I32) {
            int32_t v;
            memcpy(&v, base, sizeof(v));
            if (v < (int32_t)d->min || v > (int32_t)d->max) return "A setting is outside its range.";
        } else if (d->type == T_FLOAT) {
            float v;
            memcpy(&v, base, sizeof(v));
            if (!isfinite(v) || v < d->fmin || v > d->fmax) return "A setting is outside its range.";
        } else if (s->camera_sync != CAMERA_SYNC_STROBE && s->camera_sync != CAMERA_SYNC_DELAY) {
            return "camera_sync must be strobe or delay.";
        }
    }
    /* 0.5.0, section 8.1 (R11): at most 10 watch flashes per second. The strobe module enforces R11 again. */
    const char *why = watch_check_rate(s->watch_hz, s->watch_flash_div);
    if (why != NULL) {
        return why;
    }
    /* The strobe module checks the same again before each flash (R2, R3, R4). */
    why = strobe_check_sequence(s->flash_count, s->flash_width_us, s->flash_period_us);
    if (why != NULL) {
        return why;
    }
    /* 0.11.0: a band with no bin of v1 never detects a club. */
    if (s->radar_max_hz < s->radar_min_hz + RADAR_BAND_MIN_HZ) {
        return "radar_max_hz must be radar_min_hz plus 200 Hz or more.";
    }
    /* 0.12.0: the club flashes as one pattern, the same check (R2, R3, R4). Each club flash is a sequence of one flash,
     * and the strobe module checks each of them again. With club_flash_count 0 the period must still be correct.
     * The next club flash comes CLUB_GAP_MARGIN_US after the gap of R3 or later: a shorter period is not possible. */
    if (s->club_flash_period_us < s->flash_width_us + STROBE_GAP_MIN_US + CLUB_GAP_MARGIN_US) {
        return "club_flash_period_us must be flash_width_us plus 420 us or more.";
    }
    why = strobe_check_sequence(s->club_flash_count > 0 ? s->club_flash_count : 1, s->flash_width_us,
                                s->club_flash_period_us);
    if (why != NULL) {
        return why;
    }
    /* 0.8.0: the calibration flashes, the same check (R2, R3, R4). The strobe module checks them again (R14). */
    return strobe_check_sequence(s->cal_flash_count, s->cal_flash_width_us, s->cal_flash_period_us);
}

const char *settings_check_when(const char *name, bool seq_idle, bool strobe_armed, bool shot_active)
{
    /* 0.15.0: each shot takes one copy of the settings at its start, so a new distance is only for the next shot. The
     * refusal during a shot makes this clear for the person or the app that sends it. */
    if (name != NULL && strcmp(name, "impact_offset_mm") == 0) {
        return shot_active ? OFFSET_SETTING_REFUSAL : NULL;
    }
    if (name != NULL && watch_is_watch_setting(name) && (!seq_idle || strobe_armed)) {
        return WATCH_SETTING_REFUSAL;
    }
    if (settings_is_radar_detector(name) && (!seq_idle || strobe_armed)) {
        return RADAR_SETTING_REFUSAL;
    }
    if (settings_is_club(name) && (!seq_idle || strobe_armed)) {
        return CLUB_SETTING_REFUSAL;
    }
    return NULL;
}

bool settings_is_club(const char *name)
{
    static const char *const CLUB_NAMES[] = {
        "club_flash_count", "club_flash_period_us", "club_delay_us", "ball_predict_us", "club_auto",
        "impact_margin_us", "impact_offset_mm", "mic_early_us",
    };
    for (size_t k = 0; name != NULL && k < sizeof(CLUB_NAMES) / sizeof(CLUB_NAMES[0]); k++) {
        if (strcmp(CLUB_NAMES[k], name) == 0) {
            return true;
        }
    }
    return false;
}

bool settings_is_radar_detector(const char *name)
{
    static const char *const RADAR_NAMES[] = {
        "radar_detector", "radar_min_hz", "radar_max_hz", "radar_dir_ratio", "radar_direction", "radar_track_hz",
    };
    for (size_t k = 0; name != NULL && k < sizeof(RADAR_NAMES) / sizeof(RADAR_NAMES[0]); k++) {
        if (strcmp(RADAR_NAMES[k], name) == 0) {
            return true;
        }
    }
    return false;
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
    } else if (d->type == T_I32) {
        int32_t v;
        if (!settings_parse_i32(value, (int32_t)d->min, (int32_t)d->max, &v)) {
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
    } else if (d->type == T_I32) {
        int32_t v;
        memcpy(&v, base, sizeof(v));
        snprintf(buf, len, "%d", (int)v);
    } else if (d->type == T_FLOAT) {
        float v;
        memcpy(&v, base, sizeof(v));
        snprintf(buf, len, "%.2f", (double)v);
    } else {
        snprintf(buf, len, "%s", s->camera_sync == CAMERA_SYNC_DELAY ? "delay" : "strobe");
    }
    return true;
}

size_t settings_count(void)
{
    return N_DESC;
}

const char *settings_name(size_t k)
{
    return k < N_DESC ? DESC[k].name : NULL;
}

bool settings_line(const settings_t *s, size_t k, char *buf, size_t len)
{
    if (k >= N_DESC || len == 0) {
        return false;
    }
    const sdesc_t *d = &DESC[k];
    char v[24];
    settings_format(s, d->name, v, sizeof(v));
    if (d->type == T_U32) {
        snprintf(buf, len, "%-20s %-8s %-3s (%u to %u) %s", d->name, v, d->unit, (unsigned)d->min, (unsigned)d->max,
                 d->help);
    } else if (d->type == T_I32) {
        snprintf(buf, len, "%-20s %-8s %-3s (%d to %d) %s", d->name, v, d->unit, (int)(int32_t)d->min,
                 (int)(int32_t)d->max, d->help);
    } else if (d->type == T_FLOAT) {
        snprintf(buf, len, "%-20s %-8s %-3s (%.1f to %.1f) %s", d->name, v, d->unit, (double)d->fmin,
                 (double)d->fmax, d->help);
    } else {
        snprintf(buf, len, "%-20s %-8s %-3s (strobe or delay) %s", d->name, v, d->unit, d->help);
    }
    return true;
}

int settings_index(const char *name)
{
    for (size_t k = 0; k < N_DESC; k++) {
        if (strcmp(DESC[k].name, name) == 0) {
            return (int)k;
        }
    }
    return -1;
}

void settings_json(jsonw_t *w, const settings_t *s)
{
    jsonw_begin_obj(w);
    for (size_t k = 0; k < N_DESC; k++) {
        const sdesc_t *d = &DESC[k];
        const uint8_t *base = (const uint8_t *)s + d->off;
        jsonw_key(w, d->name);
        if (d->type == T_U32) {
            uint32_t v;
            memcpy(&v, base, sizeof(v));
            jsonw_u32(w, v);
        } else if (d->type == T_I32) {
            int32_t v;
            memcpy(&v, base, sizeof(v));
            jsonw_i64(w, v);
        } else if (d->type == T_FLOAT) {
            float v;
            memcpy(&v, base, sizeof(v));
            jsonw_fixed2(w, v);
        } else {
            jsonw_str(w, s->camera_sync == CAMERA_SYNC_DELAY ? "delay" : "strobe");
        }
    }
    jsonw_end_obj(w);
}

void settings_ranges_json(jsonw_t *w)
{
    jsonw_begin_obj(w);
    for (size_t k = 0; k < N_DESC; k++) {
        const sdesc_t *d = &DESC[k];
        jsonw_key(w, d->name);
        jsonw_begin_arr(w);
        if (d->type == T_U32) {
            jsonw_u32(w, d->min);
            jsonw_u32(w, d->max);
        } else if (d->type == T_I32) {
            jsonw_i64(w, (int32_t)d->min);
            jsonw_i64(w, (int32_t)d->max);
        } else if (d->type == T_FLOAT) {
            jsonw_fixed2(w, d->fmin);
            jsonw_fixed2(w, d->fmax);
        } else {
            jsonw_str(w, "strobe");
            jsonw_str(w, "delay");
        }
        jsonw_end_arr(w);
    }
    jsonw_end_obj(w);
}
