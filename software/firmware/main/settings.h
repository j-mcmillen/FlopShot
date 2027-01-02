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
    float radar_threshold;        /* limit of the detector value: a power / its noise floor */
    uint32_t radar_blocks;        /* consecutive blocks above the threshold */
    uint32_t mic_enable;          /* 1: the microphone can start a shot */
    uint32_t mic_wait_ms;         /* after a radar start: longest wait for the microphone */
    uint32_t radar_pre_ms;        /* radar samples sent before the trigger */
    uint32_t radar_post_ms;       /* radar samples sent after the trigger */
    uint32_t lockout_ms;          /* after a shot: triggers are ignored */
    uint32_t auto_limit_s;        /* 0.4.0: 'ready auto' is refused this long after the last user extension */
    /* 0.5.0 (controller-link.md section 8.1). They change only while the sequencer is IDLE and the strobe is
     * disarmed (settings_set()). The defaults switch the feature off. */
    uint32_t watch_hz;            /* watch frames per second, 0: none */
    uint32_t watch_flash_div;     /* a watch flash on every Nth watch frame, 0: none */
    uint32_t watch_flash_width_us;
    uint32_t ball_gate;           /* 1: in a normal arm, a trigger starts a shot only while the gate is open */
    uint32_t ball_hold_s;         /* the gate closes after this time if no shot starts */
    /* 0.6.0 (controller-link.md section 9.1): the microphone is blanked for this time after each flash. It
     * changes at any time and applies from the next shot (or the next watch flash or test flash). */
    uint32_t mic_blank_after_us;
    /* 0.6.1 (controller-link.md section 9.5): 1: the microphone is blanked near each flash (blank.h). 0: the
     * microphone is not blanked. The radar detector does not use this setting. It changes at any time and applies
     * from the next shot (or the next watch flash or test flash). */
    uint32_t mic_blank;
    /* 0.8.0 (controller-link.md section 11.1): the flashes of one calibration frame. The limits are those of the
     * flashes of a shot. They change at any time and apply from the next command 'calframes'. */
    uint32_t cal_flash_count;
    uint32_t cal_flash_width_us;
    uint32_t cal_flash_period_us; /* start to start */
    /* 0.11.0 (controller-link.md section 12.4, issue #413): the club detector of the radar. They change only while the
     * sequencer is IDLE and the strobe is disarmed (settings_set()). A change starts the detector again. The last
     * five are the parameters of detector v1 (radar_det_v1.h); v0 does not use them. */
    uint32_t radar_detector;      /* 0: v0 (block power), 1: v1 (speed band and direction) */
    uint32_t radar_min_hz;        /* limits of the speed band; 161 Hz is 1 m/s along the line of sight */
    uint32_t radar_max_hz;
    float radar_dir_ratio;        /* the approaching band must have more than this x the receding power */
    int32_t radar_direction;      /* sign of the frequency of a club that comes nearer; 0: the two sides */
    uint32_t radar_track_hz;      /* largest step of the peak between two over-blocks; 0: off */
    /* 0.12.0 (controller-link.md section 13.1, issue #504): the club flashes of a shot that the radar started
     * (club_logic.h). They change only while the sequencer is IDLE and the strobe is disarmed (settings_set()). Their
     * width is flash_width_us. */
    uint32_t club_flash_count;    /* club flashes at most; 0: off, the behaviour of 0.11.0 */
    uint32_t club_flash_period_us; /* start to start */
    uint32_t club_delay_us;       /* from the radar detection to the first club flash */
    uint32_t ball_predict_us;     /* from the radar detection to the ball flashes if no microphone edge came; 0: off */
    /* 0.14.0 (section 15): club_auto 2: the times come from the radar curve (radar_club_curve()).
     * 0.13.0 (controller-link.md section 14.1, issue #286): 1: in a shot that the radar started with detector v1, the club
     * speed gives the times of the club flashes and of the ball flashes (club_logic.h). It changes only in IDLE, as the
     * club flash settings. 0: the behaviour of 0.12.0. */
    uint32_t club_auto;
    /* 0.13.0: from the predicted time of the impact to the predicted start of the ball flashes. Only with a time that the
     * club speed gave: ball_predict_us has no margin. It changes only in IDLE. */
    uint32_t impact_margin_us;
    /* 0.14.0 (radar-impact-prediction.md section 3, issue #546): only with club_auto 2 (the radar curve). mic_early_us
     * changes only in IDLE, as the club flash settings. 0.15.0: impact_offset_mm also between two shots of an arm. */
    int32_t impact_offset_mm;     /* from the pass at the radar to the impact, in the speed scale of the radar. 0.16.0:
                                   * negative: the club hits the ball before it passes the radar */
    uint32_t mic_early_us;        /* a microphone edge earlier than this before the predicted impact does not start the
                                   * ball flashes */
} settings_t;

/* Upper limits of radar_pre_ms and radar_post_ms in the settings table. radar.h asserts that the radar window
 * buffer (RADAR_WINDOW_MAX_MS) holds the two together. */
#define RADAR_PRE_MS_MAX          500u
#define RADAR_POST_MS_MAX         1000u
/* 0.11.0: radar_max_hz - radar_min_hz must be this or more, so that the band has one bin of v1 (187.5 Hz) or more.
 * radar_run.c asserts it. */
#define RADAR_BAND_MIN_HZ         200u
/* 0.11.0: the reason of the refusal of a detector setting outside IDLE. */
#define RADAR_SETTING_REFUSAL     "change the radar detector settings while the strobe is disarmed."
/* 0.12.0: the reason of the refusal of a club flash setting outside IDLE. */
#define CLUB_SETTING_REFUSAL      "change the club flash settings while the strobe is disarmed."
/* 0.15.0: the reason of the refusal of impact_offset_mm during a shot. */
/* 0.16.0 (issue #690): the range of impact_offset_mm. Before: 0 to 400. */
#define IMPACT_OFFSET_MIN_MM      (-300)
#define IMPACT_OFFSET_MAX_MM      400
#define OFFSET_SETTING_REFUSAL    "change impact_offset_mm while no shot is in progress."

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
/* 0.11.0: as settings_parse_u32(), with one optional '-' before the digits. */
bool settings_parse_i32(const char *text, int32_t min, int32_t max, int32_t *out);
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
/* Upper limits of the two JSON values in characters. test/run_host_tests.sh checks them with the worst values.
 * 0.5.0: 625 (was 600) for the five new settings; the dump record keeps less than 4000 characters (link_fmt.c).
 * 0.6.0: 655 (was 625) for mic_blank_after_us; DUMP_IGNORED_MAX is 31 (was 32), so that the dump record keeps
 * less than 4000 characters.
 * 0.6.1: 680 (was 655) for mic_blank; DUMP_IGNORED_MAX is 30 (was 31), for the same reason.
 * 0.8.0: 775 (was 680) for the three calibration settings; DUMP_IGNORED_MAX is 28 (was 30), for the same reason.
 * 0.11.0: 935 (was 775) for the six settings of the radar detector, and 960 (was 800) for their ranges;
 * DUMP_IGNORED_MAX is 24 (was 28), for the same reason.
 * 0.12.0: 1060 (was 935) for the four club flash settings, and 1085 (was 960) for their ranges. LINK_LINE_MAX is
 * 5000 (was 4000), so DUMP_IGNORED_MAX does not change.
 * 0.13.0: 1115 (was 1060) for club_auto and impact_margin_us, and 1105 (was 1085) for their ranges.
 * 0.14.0: 1175 (was 1115) for impact_offset_mm and mic_early_us, and 1165 (was 1105) for their ranges. */
#define SETTINGS_JSON_MAX         1175u
#define SETTINGS_RANGES_JSON_MAX  1165u

/*
 * 0.5.0, section 8.1: the five watch settings change only while the sequencer is IDLE and the strobe is
 * disarmed. Pure: returns NULL if the change of 'name' is permitted, otherwise the reason
 * (WATCH_SETTING_REFUSAL). 0.11.0: the same for the settings of the radar detector (RADAR_SETTING_REFUSAL). 0.12.0:
 * the same for the club flash settings (CLUB_SETTING_REFUSAL). Other settings: always NULL.
 * 0.15.0 (issue #625): impact_offset_mm also changes while the strobe is armed. Only a shot that runs refuses it
 * (OFFSET_SETTING_REFUSAL). shot_active: from the trigger to the last record of the shot (shot_is_active()).
 */
const char *settings_check_when(const char *name, bool seq_idle, bool strobe_armed, bool shot_active);

/* 0.11.0: true if 'name' is one of the six settings of the radar detector (radar_detector to radar_track_hz). */
bool settings_is_radar_detector(const char *name);
/* 0.12.0: true if 'name' is one of the club flash settings (club_flash_count to ball_predict_us, 0.13.0: also
 * club_auto and impact_margin_us, 0.14.0: also impact_offset_mm and mic_early_us). */
bool settings_is_club(const char *name);

/* Run-time store. */
void settings_init(void);
void settings_get(settings_t *out);
/* 0.5.0: refuses a watch setting outside IDLE (settings_check_when()). 0.11.0: also a setting of the radar detector;
 * it gives the new values to the radar module. 0.12.0: also a club flash setting. 0.13.0: it gives club_auto to the radar
 * module. */
const char *settings_set(const char *name, const char *value);
/* Console commands 'set' and 'get'. */
void settings_register_commands(void);
