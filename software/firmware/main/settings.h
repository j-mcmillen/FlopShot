/*
 * FlopShot: run-time settings of the shot sequence. Not persistent: the defaults apply after each start-up.
 *
 * Owner: this module. Protection: one spinlock (portMUX). Readers take a copy with settings_get().
 * The sequencer takes a copy at each trigger, so a change applies from the next shot.
 *
 * Values marked "first value" are guesses. Measure them on the first board.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "jsonw.h"

typedef enum { CAMERA_SYNC_STROBE = 0, CAMERA_SYNC_DELAY = 1 } camera_sync_t;

typedef struct {
    uint32_t flash_count;         /* flashes per shot */
    uint32_t flash_width_us;
    uint32_t flash_period_us;     /* start to start */
    uint32_t flash_delay_us;      /* from "both shutters open" (strobe) to the first flash */
    camera_sync_t camera_sync;    /* strobe: wait for the shutter signals; delay: wait camera_delay_us */
    uint32_t camera_delay_us;     /* camera_sync = delay: from the camera trigger to the first flash */
    uint32_t shutter_timeout_us;  /* camera_sync = strobe: longest wait for the two shutters */
    uint32_t shutter_open_level;  /* level of GPIO15/GPIO16 while the shutter is open */
    uint32_t trigger_high_us;     /* time the camera trigger pins stay high */
    uint32_t radar_enable;        /* 1: the radar detection can start a shot */
    float radar_threshold;        /* block power / noise floor */
    uint32_t radar_blocks;        /* consecutive blocks above the threshold */
    uint32_t mic_enable;          /* 1: the microphone can start a shot */
    uint32_t mic_wait_ms;         /* after a radar start: longest wait for the microphone */
    uint32_t radar_pre_ms;        /* radar samples sent before the trigger */
    uint32_t radar_post_ms;       /* radar samples sent after the trigger */
    uint32_t lockout_ms;          /* after a shot: triggers are ignored */
    uint32_t auto_limit_s;        /* 0.4.0: 'ready auto' is refused this long after the last user extension */
} settings_t;

/* Pure functions (no hardware, no lock): settings_logic.c. */
void settings_defaults(settings_t *s);
/* Checks every value and the combinations. Returns NULL or the reason. */
const char *settings_check(const settings_t *s);
/* Changes one setting in *s from text. On a refusal *s does not change. Returns NULL or the reason. */
const char *settings_apply(settings_t *s, const char *name, const char *value);
/* Writes "value" of one setting. Returns false if the name is not known. */
bool settings_format(const settings_t *s, const char *name, char *buf, unsigned len);
/* Digits only, no sign, at most 9 digits, min <= value <= max. */
bool settings_parse_u32(const char *text, uint32_t min, uint32_t max, uint32_t *out);
/* Number of settings, and the name of setting k (NULL if k is too large). */
size_t settings_count(void);
const char *settings_name(size_t k);
/* Index of a setting, or -1 if the name is not known. */
int settings_index(const char *name);
/* One line for persons: name, value, unit, range, help. Returns false if k is too large. */
bool settings_line(const settings_t *s, size_t k, char *buf, size_t len);
/*
 * 0.4.0, controller-link.md section 7.3: all settings as one JSON object value, and the range of each setting as
 * one JSON object value ([minimum, maximum], or the list of the permitted values). The caller writes the key.
 */
void settings_json(jsonw_t *w, const settings_t *s);
void settings_ranges_json(jsonw_t *w);
/* Upper limits of the two JSON values in characters. test/run_host_tests.sh checks them with the worst values. */
#define SETTINGS_JSON_MAX         600u
#define SETTINGS_RANGES_JSON_MAX  800u

/* Run-time store. */
void settings_init(void);
void settings_get(settings_t *out);
const char *settings_set(const char *name, const char *value);
/* Console commands 'set' and 'get'. */
void settings_register_commands(void);
