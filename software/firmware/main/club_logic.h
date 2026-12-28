/*
 * FlopShot shot sequencer: the club flashes of a shot (0.12.0, issue #504, controller-link.md section 13).
 * Pure decisions: no hardware access, no lock. shot.c has the waits and the flashes.
 * test/run_host_tests.sh tests this file on a computer.
 *
 * The radar detects the club some tens of milliseconds before the impact. A shot that the radar started gives
 * club_flash_count single flashes, on a schedule from the radar detection. The first microphone edge (the impact)
 * stops the club flashes at once and starts the ball flashes. If no edge came until ball_predict_us after the
 * detection, the ball flashes start at that time (the predicted ball flashes). Each club flash is one call of
 * strobe_flash() with one flash, so the rules R1 to R7 and R15 of the strobe module apply to it. This file is not a
 * protection.
 *
 * 0.13.0 (issue #286, controller-link.md section 14): with club_auto 1 and detector v1, the plan first waits for the club
 * speed (speed_wait): approximately 31 ms after the detection. No club flash comes before it. club_speed() then selects
 * the times:
 * - The predicted time of the impact is radar_impact_time(). It is the start of the ball flashes if no edge came, in
 *   place of ball_predict_us (ball_predict_us 0 still switches this start off). impact_margin_us makes this start later,
 *   so that an edge that comes a short time after the predicted impact still starts the ball flashes.
 * - The periods come from radar_flash_select(), with RADAR_CLUB_RATIO x the speed. flash_count stays the largest number
 *   of ball flashes: a row can give fewer, never more.
 * - The last of the club_flash_count club flashes is one period before the predicted time. If the first one would be in
 *   the past, the club flashes start at once, and fewer of them come before the predicted time. The margin does not
 *   apply to them: no club flash comes at or after the predicted time of the impact.
 * With no speed or no predicted time, all the settings of 0.12.0 apply. An edge before the speed is known starts the ball
 * flashes at once with the settings flash_count and flash_period_us.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "settings.h"
#include "shot_record.h"

/* Time that is added to the gap of R3 after a club flash. The end of the flash in the strobe module is some
 * microseconds later than the estimate in the record, so with no margin R3 could refuse the next flash (first value). */
#define CLUB_GAP_MARGIN_US   20

/* The field 'flash_error' of a shot with club flashes and with no ball flash. */
#define CLUB_TEXT_NO_EDGE    "No microphone edge came within mic_wait_ms. No ball flash was given."
#define CLUB_TEXT_MIC_OFF    "mic_enable is 0, so no microphone edge can start the ball flashes. No ball flash was given."

/* 0.13.0: the longest wait for the club speed after the detection: 30 ms and two blocks (first value). It ends if the
 * radar gives no more blocks; the shot then has no speed. */
#define CLUB_SPEED_WAIT_US   40000
/* 0.13.0: a mic_wait_ms shorter than this plus impact_margin_us gives the warning CLUB_TEXT_AUTO_WAIT. The slowest speed
 * that radar_speed_get() gives (5.24 m/s) has its impact 136 ms after the detection. */
#define CLUB_AUTO_WAIT_MS    140
#define CLUB_TEXT_AUTO_WAIT  "Warning: mic_wait_ms is less than 140 ms plus impact_margin_us. With club_auto 1, the impact of a slow swing or the predicted start can come later than mic_wait_ms, and the shot then has no ball flash."

/* A line in the answer of 'set club_flash_count' and 'set mic_wait_ms' (club_wait_warning()). 0.13.0: also of 'set
 * club_auto', 'set impact_margin_us' and 'set radar_detector'. */
#define CLUB_TEXT_SHORT_WAIT "Warning: mic_wait_ms is shorter than the club flashes. With no microphone edge in this time, a shot has no ball flash."

typedef struct {
    uint32_t count;         /* club flashes to give at most */
    uint32_t width_us;
    uint32_t period_us;     /* start to start */
    bool mic;               /* mic_enable: a microphone edge can come */
    int64_t earliest_us;    /* no flash of the shot before this time */
    int64_t first_us;       /* planned start of the first club flash */
    int64_t deadline_us;    /* the end of mic_wait_ms: no club flash after it, and no edge after it counts */
    bool predict;           /* the ball flashes start at predict_us if no edge came until then */
    int64_t predict_us;     /* only with 'predict'; never after deadline_us */
    uint32_t given;         /* club flashes given */
    int64_t last_end_us;    /* end of the last club flash given */
    bool refused;           /* the strobe module refused a club flash: no more club flashes */
    /* 0.13.0 */
    int64_t t_radar_us;
    bool speed_wait;        /* club_auto: the club speed is not known yet; no club flash and no predicted start */
    int64_t speed_until_us; /* only with speed_wait: the end of the wait */
    float speed_mps;        /* the club speed from the radar, 0: none */
    int64_t impact_us;      /* the predicted time of the impact, without the margin. INT64_MIN: none, the settings give all the times */
    uint32_t ball_count;    /* the ball flashes: flash_count and flash_period_us, or the values of the table */
    uint32_t ball_period_us;
} club_plan_t;

typedef enum {
    CLUB_WAIT,   /* wait until *until_us, or until a notification arrives; then ask again */
    CLUB_FLASH,  /* give one club flash now */
    CLUB_BALL,   /* the microphone edge came: give the ball flashes (club_ball_us()) */
    CLUB_PREDICTED,   /* no edge until the predicted time: give the ball flashes (club_ball_us()) */
    CLUB_END,    /* no edge: the shot has no ball flashes (club_end_text()) */
    CLUB_STOP,   /* 'stop': no more flashes */
} club_act_t;

/* 0.13.0: true if the club speed gives the times: club_auto is 1 and radar_detector is 1 (v1). */
bool club_auto_applies(const settings_t *s);

/* True if a shot with this trigger waits for the microphone edge (or the predicted time) before its ball flashes: the radar
 * started it, and club_flash_count is 1 or more. 0.13.0: with club_auto_applies(), also with club_flash_count 0. */
bool club_applies(const settings_t *s, trig_source_t trigger);

/* True if a shot with no microphone edge gets the predicted ball flashes: ball_predict_us is not 0, and it is not later
 * than mic_wait_ms. */
bool club_predicts(const settings_t *s);

/* CLUB_TEXT_SHORT_WAIT if mic_wait_ms ends before the end of the last club flash and club_predicts() is false. Else, or
 * with club_flash_count 0: NULL. 0.13.0: with club_auto_applies(), also with club_flash_count 0: CLUB_TEXT_AUTO_WAIT if
 * mic_wait_ms is less than CLUB_AUTO_WAIT_MS plus impact_margin_us. */
const char *club_wait_warning(const settings_t *s);

/* The schedule. t_radar_us: the radar detection. earliest_us: now, or with camera_sync strobe the time after the two
 * shutters opened plus flash_delay_us. */
void club_begin(club_plan_t *p, const settings_t *s, int64_t t_radar_us, int64_t earliest_us);

/*
 * The next step at now_us. stop: the command 'stop' came. edge, edge_us: the first microphone edge came at this time.
 * An edge has priority over a club flash. An edge at the predicted time counts, a later edge does not. With no
 * predicted time, the same is true for deadline_us.
 */
club_act_t club_next(const club_plan_t *p, int64_t now_us, bool stop, bool edge, int64_t edge_us, int64_t *until_us);

/*
 * 0.13.0: the club speed is known, or its wait ended (now_us is speed_until_us or later). mps: the value of
 * radar_club_speed(), 0: none. Call it one time, while speed_wait is true and no microphone edge came. It sets the times
 * (the text above).
 */
void club_speed(club_plan_t *p, const settings_t *s, float mps, int64_t now_us);

/* After a club flash: start_us is the start in the record of the strobe module. */
void club_flash_given(club_plan_t *p, int64_t start_us);
/* After a refusal of the strobe module: no more club flashes. The microphone edge still starts the ball flashes. */
void club_flash_refused(club_plan_t *p);

/* The start of the ball flashes: now, but 400 us (R3) and the margin after the last club flash. */
int64_t club_ball_us(const club_plan_t *p, int64_t now_us);
/* The reason for CLUB_END. */
const char *club_end_text(const club_plan_t *p);
