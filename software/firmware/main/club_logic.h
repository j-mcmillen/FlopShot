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
 *
 * 0.14.0 (issue #546, radar-impact-prediction.md, controller-link.md section 15): with club_auto 2 the times come from the
 * radar curve. The radar gives estimates of the time at which the club passes the radar. club_curve() uses each new one
 * until the ball flashes start:
 * - Predicted impact = pass time + impact_offset_mm / speed. A good estimate can come only 8 ms to 16 ms before it.
 * - The club flashes that are not given yet move with it. Their times are one, two, three ... periods before the predicted
 *   impact, thus the last one is one period before it. Only the times that are not in the past count: with too little
 *   time, fewer club flashes come. The ball flashes always have priority.
 * - club_edge_early(): a microphone edge earlier than mic_early_us before the predicted impact does not start the ball
 *   flashes. shot.c counts it and listens again, so that the next edge can start them.
 *   0.16.0 (issue #690): this applies only while the fit confirms the prediction (CLUB_CURVE_STALE_US), and not if the
 *   estimate is at the end of the table (CLUB_CURVE_FAST_CMPS).
 * - impact_offset_mm can be negative (0.16.0): the club hits the ball before it passes the radar.
 * - With no estimate until the end of the wait (CLUB_CURVE_WAIT_US), the settings of 0.12.0 apply. An estimate that comes
 *   later still replaces them, if the ball flashes did not start.
 * - An estimate can be temporary. If its predicted start is after mic_wait_ms, the shot does not end before the end of
 *   mic_wait_ms: a later estimate can still give a start in time.
 * - 0.15.0 (issue #625): between the predicted impact and the predicted start (impact_margin_us), the shot only waits for
 *   the microphone edge. New estimates still move the predicted start, but no club flash comes any more: it could come at
 *   the same time as the edge, and the ball flashes would then wait 420 us (R3).
 * - club_ball_start() freezes the estimate. The record (club_record()) thus has the estimate that the ball flashes used.
 *   The app learns impact_offset_mm from it. The estimates after the pass are later by 0.2 ms to 1.9 ms (mean of each
 *   recorded session): a distance from them would move the predicted start of the next shots before the impact.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "radar_curve.h"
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

/* 0.14.0: with club_auto 2, the longest wait for the first estimate after the detection (first value). It is long: with a
 * short wait, ball_predict_us (62 ms) would start the ball flashes of a slow swing before its estimate comes. A microphone
 * edge in this time starts the ball flashes. 0.15.0: 140 ms (0.14.0: 100 ms), because with radar_min_hz 1050 the impact
 * of the 49 recorded swings is 49 ms to 140 ms after the detection. The first estimate came 10 ms or 15 ms after it. */
#define CLUB_CURVE_WAIT_US   140000
/* 0.14.0: the latest pass time after the detection and the lowest speed of the curve fit (radar-impact-prediction.md
 * section 2). mic_wait_ms must hold the latest impact: 160 ms + impact_offset_mm / (3.68 m/s) + impact_margin_us. */
#define CLUB_CURVE_PASS_MAX_MS  160
#define CLUB_CURVE_CMPS_MIN     368      /* cm/s. The assertion compares it with the constants of the fit */
/* 0.16.0 (issue #690): an estimate with this speed or more is at the end of the fit: the swing is possibly faster, and the
 * prediction then possibly late. The record tells it (club_fast), and each microphone edge starts the ball flashes. */
#define CLUB_CURVE_FAST_CMPS    3127     /* cm/s. The assertion compares it with the constants of the fit */
/* 0.16.0 (issue #690): a prediction with no new estimate for this time does not refuse an edge (first value). The fit gives
 * an estimate each 5 ms. When it gives none, the curve does not agree with the swing any more: in the model of a fast
 * swing, the first estimates were those of a slow swing, tens of milliseconds too late, and then none came. */
#define CLUB_CURVE_STALE_US     8000
/* 0.16.0: the ball flashes started before the window of such a prediction. The club was faster than the estimate. The row of
 * the flash table is then for this distance / the time from the detection to the start (first value, a low one: the fast
 * swings of the model have 1000 mm to 1900 mm in the speed scale of the radar). The record then has club_fast. */
#define CLUB_FAST_PATH_MM       1000
_Static_assert(CLUB_CURVE_FAST_CMPS == RC_SPEED_RATIO_PCT * RC_SPEED_MAX_MPS - 1, "the highest speed of the fit changed");
_Static_assert(CLUB_CURVE_CMPS_MIN == RC_EST_MIN_CMPS,
               "the lowest speed of the fit changed: change this number, CLUB_TEXT_CURVE_WAIT and the documents");
_Static_assert((float)CLUB_CURVE_PASS_MAX_MS >= RC_T0_MAX_MS && RC_END_MS >= RC_T0_MAX_MS + RC_AFTER_PASS_MS,
               "the latest pass time of the fit changed: change these numbers, CLUB_TEXT_CURVE_WAIT and the documents");
#define CLUB_TEXT_CURVE_WAIT "Warning: mic_wait_ms is less than 160 ms plus impact_offset_mm / 3.68 plus impact_margin_us. With club_auto 2, the impact of a slow swing or the predicted start can come later than mic_wait_ms, and the shot then has no ball flash."
/* 0.14.0: after a microphone edge that came too early, the microphone listens again after this time (first value). One
 * sound gives many edges: without it, each of them counts. The 20 ms of MIC_HOLDOFF_US would hide the impact. */
#define CLUB_EARLY_HOLDOFF_US   2000

/* A line in the answer of 'set club_flash_count' and 'set mic_wait_ms' (club_wait_warning()). 0.13.0: also of 'set
 * club_auto', 'set impact_margin_us' and 'set radar_detector'. 0.14.0: also of 'set impact_offset_mm'. */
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
    /* 0.14.0 */
    bool curve;             /* club_auto 2. The curve gives the times if impact_us is also not INT64_MIN */
    uint32_t mic_early_us;
    bool may_predict;       /* ball_predict_us is not 0: an estimate can give a predicted start */
    int64_t pass_us;        /* the pass time of the estimate in use, INT64_MIN: none. speed_mps and impact_us go with it */
    bool ball_started;      /* club_ball_start(): the estimate does not change any more */
    /* 0.15.0 */
    bool impact_passed;     /* a predicted impact is in the past: no more club flashes, also if a later estimate moves it */
    /* 0.16.0 */
    int64_t est_us;         /* the time at which the estimate in use came */
    uint32_t flash_count;   /* the setting: the largest number of ball flashes */
    bool fast;              /* the estimate in use has the highest speed of the fit: the swing is possibly faster than the table */
} club_plan_t;

typedef enum {
    CLUB_WAIT,   /* wait until *until_us, or until a notification arrives; then ask again */
    CLUB_FLASH,  /* give one club flash now */
    CLUB_BALL,   /* the microphone edge came: give the ball flashes (club_ball_us()) */
    CLUB_PREDICTED,   /* no edge until the predicted time: give the ball flashes (club_ball_us()) */
    CLUB_END,    /* no edge: the shot has no ball flashes (club_end_text()) */
    CLUB_STOP,   /* 'stop': no more flashes */
} club_act_t;

/* 0.13.0: true if the club speed gives the times: club_auto is 1 and radar_detector is 1 (v1). 0.14.0: also with
 * club_auto 2. */
bool club_auto_applies(const settings_t *s);
/* 0.14.0: true if the radar curve gives the times: club_auto is 2 and radar_detector is 1 (v1). */
bool club_curve_applies(const settings_t *s);

/* True if a shot with this trigger waits for the microphone edge (or the predicted time) before its ball flashes: the radar
 * started it, and club_flash_count is 1 or more. 0.13.0: with club_auto_applies(), also with club_flash_count 0. */
bool club_applies(const settings_t *s, trig_source_t trigger);

/* True if a shot with no microphone edge gets the predicted ball flashes: ball_predict_us is not 0, and it is not later
 * than mic_wait_ms. */
bool club_predicts(const settings_t *s);

/* CLUB_TEXT_SHORT_WAIT if mic_wait_ms ends before the end of the last club flash and club_predicts() is false. Else, or
 * with club_flash_count 0: NULL. 0.13.0: with club_auto_applies(), also with club_flash_count 0: CLUB_TEXT_AUTO_WAIT if
 * mic_wait_ms is less than CLUB_AUTO_WAIT_MS plus impact_margin_us. 0.14.0: with club_curve_applies(), the limit and the
 * text are those of CLUB_TEXT_CURVE_WAIT. */
const char *club_wait_warning(const settings_t *s);

/* The schedule. t_radar_us: the radar detection. earliest_us: now, or with camera_sync strobe the time after the two
 * shutters opened plus flash_delay_us. */
void club_begin(club_plan_t *p, const settings_t *s, int64_t t_radar_us, int64_t earliest_us);

/*
 * The next step at now_us. stop: the command 'stop' came. edge, edge_us: the first microphone edge came at this time.
 * An edge has priority over a club flash. An edge at the predicted time counts, a later edge does not. With no
 * predicted time, the same is true for deadline_us. 0.14.0: an edge with club_edge_early() never counts.
 */
club_act_t club_next(const club_plan_t *p, int64_t now_us, bool stop, bool edge, int64_t edge_us, int64_t *until_us);

/*
 * 0.13.0: the club speed is known, or its wait ended (now_us is speed_until_us or later). mps: the value of
 * radar_club_speed(), 0: none. Call it one time, while speed_wait is true and no microphone edge came. It sets the times
 * (the text above). 0.14.0: with club_auto 2, only at the end of the wait, with mps 0.
 */
void club_speed(club_plan_t *p, const settings_t *s, float mps, int64_t now_us);

/*
 * 0.14.0: a new estimate of the radar curve: the club passes the radar at pass_us with the radar speed mps. Call it for
 * each new estimate until the ball flashes start, also after the end of the wait. It moves the predicted impact, the start
 * of the ball flashes if no edge came, and the club flashes that are not given. A speed that is not a positive number or
 * that has no row in the flash table changes nothing. A predicted start in the past starts the ball flashes at the next
 * club_next(). now_us: the time of the call. 0.15.0: if the predicted impact before this call is not later than now_us, no
 * more club flashes come. After club_ball_start() it changes nothing.
 */
void club_curve(club_plan_t *p, const settings_t *s, int64_t pass_us, float mps, int64_t now_us);

/* 0.14.0: true if the curve gave a predicted impact and the edge is earlier than mic_early_us before it. 0.16.0: false if
 * the last estimate is older than CLUB_CURVE_STALE_US before the edge, or at the end of the table. */
bool club_edge_early(const club_plan_t *p, int64_t edge_us);

/* After a club flash: start_us is the start in the record of the strobe module. */
void club_flash_given(club_plan_t *p, int64_t start_us);
/* After a refusal of the strobe module: no more club flashes. The microphone edge still starts the ball flashes. */
void club_flash_refused(club_plan_t *p);

/* The start of the ball flashes: now, but 400 us (R3) and the margin after the last club flash. */
int64_t club_ball_us(const club_plan_t *p, int64_t now_us);
/* After CLUB_BALL or CLUB_PREDICTED: club_ball_us(), and from now on club_curve() changes nothing. */
int64_t club_ball_start(club_plan_t *p, int64_t now_us);
/*
 * The values of the plan for the record: club_speed_mps, impact_pred_us, and the count and the period of the ball flashes if
 * there is a predicted impact. 0.14.0: also club_pass_us. With club_auto 2, the three values are of one estimate: the one
 * that the ball flashes used, or the last one if there were no ball flashes.
 */
void club_record(const club_plan_t *p, shot_record_t *r);
/* The reason for CLUB_END. */
const char *club_end_text(const club_plan_t *p);
