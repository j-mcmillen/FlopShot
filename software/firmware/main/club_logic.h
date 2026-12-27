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

/* A line in the answer of 'set club_flash_count' and 'set mic_wait_ms' (club_wait_warning()). */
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
} club_plan_t;

typedef enum {
    CLUB_WAIT,   /* wait until *until_us, or until a notification arrives; then ask again */
    CLUB_FLASH,  /* give one club flash now */
    CLUB_BALL,   /* the microphone edge came: give the ball flashes (club_ball_us()) */
    CLUB_PREDICTED,   /* no edge until the predicted time: give the ball flashes (club_ball_us()) */
    CLUB_END,    /* no edge: the shot has no ball flashes (club_end_text()) */
    CLUB_STOP,   /* 'stop': no more flashes */
} club_act_t;

/* True if a shot with this trigger has club flashes: the radar started it and club_flash_count is 1 or more. */
bool club_applies(const settings_t *s, trig_source_t trigger);

/* True if a shot with no microphone edge gets the predicted ball flashes: ball_predict_us is not 0, and it is not later
 * than mic_wait_ms. */
bool club_predicts(const settings_t *s);

/* CLUB_TEXT_SHORT_WAIT if mic_wait_ms ends before the end of the last club flash and club_predicts() is false. Else, or
 * with club_flash_count 0: NULL. */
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

/* After a club flash: start_us is the start in the record of the strobe module. */
void club_flash_given(club_plan_t *p, int64_t start_us);
/* After a refusal of the strobe module: no more club flashes. The microphone edge still starts the ball flashes. */
void club_flash_refused(club_plan_t *p);

/* The start of the ball flashes: now, but 400 us (R3) and the margin after the last club flash. */
int64_t club_ball_us(const club_plan_t *p, int64_t now_us);
/* The reason for CLUB_END. */
const char *club_end_text(const club_plan_t *p);
