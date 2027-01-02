/*
 * FlopShot: the record of one shot. The sequencer (shot.c) writes it; the link (link.c) sends it.
 * All times are esp_timer microseconds since start-up. INT64_MIN means "did not occur".
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "strobe_logic.h"
#include "settings.h"

/* Most shutter edges kept per camera. More edges are counted, not kept. */
#define SHOT_EDGES_MAX   16

typedef enum { TRIG_NONE = 0, TRIG_RADAR, TRIG_MIC, TRIG_MANUAL } trig_source_t;

/* 0.12.0: what started the ball flashes of a shot with club flashes. NONE: no ball flash, or no club flashes. */
typedef enum { BALL_START_NONE = 0, BALL_START_MIC, BALL_START_PREDICTED } ball_start_t;

typedef struct {
    int64_t t_us;
    uint8_t level;      /* the pin level after the edge: 0 or 1 */
} shot_edge_t;

typedef struct {
    shot_edge_t edge[SHOT_EDGES_MAX];
    uint32_t n_kept;
    uint32_t n_total;   /* all edges seen during the capture window */
    int64_t open_us;    /* first change to the open level, or INT64_MIN */
    int64_t close_us;   /* first change back after open_us, or INT64_MIN */
} shot_shutter_t;

typedef struct {
    uint32_t id;
    trig_source_t trigger;
    int64_t t_trigger_us;       /* time of the event that started the shot */
    int64_t t_radar_us;         /* radar detection: end of the last block of the detection */
    int64_t t_mic_us;           /* microphone: first falling edge on GPIO18 (raw, the sound delay is not subtracted) */
    int64_t t_camera_us;        /* camera trigger: immediately before the register write */
    shot_shutter_t shutter[2];  /* 0 = camera A (GPIO15), 1 = camera B (GPIO16) */

    /* Settings used for this shot (copied at the trigger). */
    settings_t set;

    /* Flashes. n_flash = 0 if no flash was given. */
    uint32_t n_flash;
    int64_t flash_us[STROBE_COUNT_MAX]; /* start of each flash (estimate from the RMT end interrupt, see strobe.c) */
    const char *flash_error;            /* NULL, or the reason why no flash was given */

    /* 0.12.0: the club flashes before the impact (club_logic.h). They are not in flash_us. */
    uint32_t n_club;
    int64_t club_flash_us[STROBE_COUNT_MAX];
    const char *club_flash_error;       /* NULL, or the reason why the strobe module refused a club flash */
    ball_start_t ball_start;            /* the microphone edge or the predicted time (ball_predict_us) */

    /* 0.13.0 (issue #286): the values from the club speed (club_auto 1, club_logic.h). */
    float club_speed_mps;               /* the speed that the radar measured, 0: no value */
    int64_t impact_pred_us;             /* the predicted time of the impact, or INT64_MIN: the settings gave the times */
    uint32_t auto_count;                /* the ball flashes that the speed selected, 0: flash_count and flash_period_us */
    uint32_t auto_period_us;
    /* 0.14.0 (issue #546): with club_auto 2, club_pass_us, club_speed_mps and impact_pred_us are of one estimate of the radar
     * curve: the one in use when the ball flashes started, or the last one if there were no ball flashes. */
    bool curve;                         /* the radar started this shot with club_auto 2 and detector v1 */
    int64_t club_pass_us;               /* the pass time of this estimate, or INT64_MIN */
    bool club_fast;                     /* 0.16.0: this estimate has the highest speed of the fit (CLUB_CURVE_FAST_CMPS) */
    uint32_t mic_early;                 /* microphone edges that came too early to start the ball flashes. If no other
                                         * edge came, t_mic_us is the first of them */
    int64_t t_mic_early_us;             /* the first of them, or INT64_MIN */

    int bank_mv;                /* bank voltage before the shot (last measurement in READY), -1 if unknown */
    int64_t bank_t_us;          /* time of that measurement */

    bool flashes_in_exposure;   /* no meaning with camera_sync = delay: shot_exposure_known() */
    bool shutter_timeout;       /* camera_sync = strobe: the two shutters were not open within the time-out */
    bool mic_seen;
    bool aborted;               /* the command 'stop' or a disarm ended the shot early */
    uint32_t ignored_triggers;  /* total since start-up */
    bool gate_open;             /* 0.5.0: the ball gate was open for this shot (false: ball_gate 0 or bench arm) */
    int64_t t_mic_blank_us;     /* 0.6.0: first blanked microphone edge while the shot listened, or INT64_MIN */
    uint32_t mic_blanked;       /* 0.6.0: blanked microphone edges while the shot listened */

    /* Radar window. */
    bool radar_ok;              /* false: no radar data (radar not running, or the window was overwritten) */
    int64_t radar_first_us;     /* time of the first sample (the filter delay is subtracted) */
    uint32_t radar_n;           /* samples per channel */
    uint32_t radar_missing;     /* samples in the window that were not received (zeros in the data) */
} shot_record_t;

const char *shot_trigger_name(trig_source_t t);
/* 0.12.0: "mic", "predicted", or NULL for BALL_START_NONE. */
const char *shot_ball_start_name(ball_start_t b);
