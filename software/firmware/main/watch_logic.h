/*
 * FlopShot 0.5.0: the ball gate (rule R12) and the watch frames (rule R13), pure part.
 * Specification: software/docs/controller-link.md, section 8 (protocol version 3), and the firmware README,
 * "Strobe rules in the firmware".
 *
 * No hardware access, no lock, no allocation. test/run_host_tests.sh tests these functions on a computer.
 * The sequencer (shot.c) keeps one watch_gate_state_t under a spinlock and calls these functions with it.
 * The watch flash itself (rule R11) is decided by strobe_check_watch_flash() in strobe_logic.c.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "strobe_logic.h"
#include "settings.h"

/* R11 with slack (contract section 7): if both are above 0, watch_flash_div x period_us must be 101000 us or more,
 * so that the lit frames are more than 100 ms apart (exactly 10 per second is refused). */
#define WATCH_LIT_SPACING_MIN_US  101000u
/* Contract section 7: a watch flash is never later than this after its planned time; else no flash ('late'). */
#define WATCH_FLASH_LATE_MAX_US   200u
/* R11: the margin over 100 ms from the start of the last watch flash (the start estimate is late by some us). */
#define WATCH_FLASH_MARGIN_US     50u
/* Contract section 7: a frame that would be triggered more than period_us / WATCH_LATE_DIV late is skipped. */
#define WATCH_LATE_DIV            4u
#define WATCH_HZ_MAX            20u
#define WATCH_DIV_MAX           20u
#define WATCH_HOLD_MIN_S        10u
#define WATCH_HOLD_MAX_S        600u
/* 'ball present': the console waits this long more than the end of the last watch frame (task switches). */
#define WATCH_BALL_MARGIN_MS    50u

/* The ball gate. NONE: no gate in this arm (bench arm, ball_gate 0, or IDLE). */
typedef enum { WATCH_GATE_NONE = 0, WATCH_GATE_CLOSED, WATCH_GATE_OPEN } watch_gate_t;

typedef struct {
    watch_gate_t gate;
    int64_t open_us;      /* OPEN: the time when the gate opened */
    int64_t until_us;     /* OPEN: open_us + ball_hold_s (the gate closes at this time) */
    uint32_t gated;       /* triggers that the gate blocked since start-up */
} watch_gate_state_t;

/* The JSON value of the field 'gate': null (NONE), "closed" or "open". NULL means null. */
const char *watch_gate_name(watch_gate_t g);

/*
 * R12: the gate at the start of an arm session (the sequencer goes from IDLE to READY).
 * Normal arm with ball_gate 1: CLOSED. Bench arm, or ball_gate 0: NONE (no gate: the triggers act as in 0.4.0).
 */
void watch_gate_start(watch_gate_state_t *g, strobe_mode_t mode, uint32_t ball_gate);

/*
 * R12: closes the gate (the start of a shot, 'ball absent', the end of ball_hold_s). Returns true if it was open.
 * NONE stays NONE.
 */
bool watch_gate_close(watch_gate_state_t *g);

/* R12: the end of the arm session (the end of the arm time, 'stop', 'disarm', a fault, a restart): NONE. */
void watch_gate_end(watch_gate_state_t *g);

/* Opens the gate at now_us for hold_s seconds. Only from CLOSED (the caller checked watch_ball_present()). */
void watch_gate_open(watch_gate_state_t *g, int64_t now_us, uint32_t hold_s);

/* True if the gate is open and ball_hold_s has passed at now_us: the gate must close. */
bool watch_gate_hold_over(const watch_gate_state_t *g, int64_t now_us);

typedef enum { WATCH_TRIG_SHOT = 0, WATCH_TRIG_GATED } watch_trig_t;

/*
 * R12: the decision for one trigger (radar, microphone or 'trig') with the event time t_event_us.
 * NONE: SHOT (no gate, as in 0.4.0). OPEN: SHOT if open_us <= t_event_us < until_us, else GATED.
 * CLOSED: GATED. A GATED trigger is counted in g->gated (the caller records its time and source).
 */
watch_trig_t watch_trigger(watch_gate_state_t *g, int64_t t_event_us);

/*
 * R13: the watch frames run only while all of these are true: normal arm, the sequencer is READY (not a shot,
 * not the lock-out), ball_gate 1, the gate is closed, watch_hz above 0.
 */
bool watch_frames_run(strobe_mode_t mode, bool seq_ready, uint32_t ball_gate, watch_gate_t gate,
                      uint32_t watch_hz);

typedef enum { WATCH_BALL_OPEN = 0, WATCH_BALL_ALREADY, WATCH_BALL_REFUSE } watch_ball_t;

/*
 * Section 8.4: the decision for 'ball present'. seq_idle: the sequencer is IDLE. seq_ready: it is READY (not a
 * shot, not the lock-out). mode: the arm mode of the session. For WATCH_BALL_REFUSE, *why is the reason;
 * otherwise *why is NULL. Preconditions: why is not NULL.
 */
watch_ball_t watch_ball_present(bool seq_idle, bool seq_ready, strobe_mode_t mode, uint32_t ball_gate,
                                watch_gate_t gate, const char **why);

/* Section 8.3: period_us = 1000000 / watch_hz (an integer). 0 if watch_hz is 0. */
uint32_t watch_period_us(uint32_t hz);

/* Section 8.3: the trigger time of frame idx: start_us + idx x period_us. */
int64_t watch_frame_due_us(int64_t start_us, uint32_t period_us, int64_t idx);

/*
 * Section 8.3 and contract section 7: the index of the next frame after frame 'after' (-1 before frame 0). A frame
 * that is late by more than a quarter period (period_us / WATCH_LATE_DIV) at now_us is skipped: the result is the
 * first index above 'after' whose trigger time is now_us - period_us / 4 or later. The frames are never caught up;
 * the index counts by the schedule. Thus round((frame time - start_us) / period_us) gives the right index with a
 * margin of a quarter period for the clock error of the app.
 */
int64_t watch_next_index(int64_t start_us, uint32_t period_us, int64_t after, int64_t now_us);

/* True if a frame with the trigger time due_us is late by more than period_us / 4 at now_us (skip it). */
bool watch_frame_too_late(int64_t due_us, uint32_t period_us, int64_t now_us);

/* Section 8.3: frame idx gets a watch flash if flash_div > 0 and idx mod flash_div = 0. */
bool watch_frame_lit(int64_t idx, uint32_t flash_div);

/*
 * Section 8.1 and contract section 7: the rate rule. If both values are above 0, watch_flash_div x period_us
 * (period_us = 1000000 / watch_hz) must be WATCH_LIT_SPACING_MIN_US (101000 us) or more. Returns NULL or the reason.
 */
const char *watch_check_rate(uint32_t watch_hz, uint32_t flash_div);

/*
 * Section 8.1: the five settings of section 8.1 change only while the sequencer is IDLE and the strobe is
 * disarmed. Returns true if name is one of them.
 */
bool watch_is_watch_setting(const char *name);

/*
 * Recheck R1: the time to arm the radar detector again after a gated radar trigger. The hold-off applies only while
 * the gate is closed (a person moves at the tee): returns now_us + holdoff_us. With the gate open (a trigger from
 * before the opening, served late) or without a gate: returns now_us (at once, as 0.4.0).
 */
int64_t watch_radar_rearm_us(watch_gate_t gate, int64_t now_us, uint32_t holdoff_us);

/* The reason of the refusal (section 8.1). */
#define WATCH_SETTING_REFUSAL  "change the watch settings while the strobe is disarmed."

/*
 * Section 8.4: the longest time that 'ball present' waits for the end of the last watch frame, in milliseconds:
 * trigger_high_us + shutter_timeout_us, plus the time to a flash (flash_delay_us or camera_delay_us) and its
 * width, plus WATCH_BALL_MARGIN_MS for the task switches. Rounded up.
 */
uint32_t watch_ball_wait_ms(const settings_t *s);

/*
 * R11 and contract section 7: the time of the watch flash of a lit frame. nominal_us: the planned time from the
 * camera timing (both shutters open + flash_delay_us, or the camera trigger + camera_delay_us). If a watch flash
 * started at last_start_us (have_last true), R11 needs the start at last_start_us + 100 ms + WATCH_FLASH_MARGIN_US
 * or later. If that is more than WATCH_FLASH_LATE_MAX_US (200 us) after nominal_us, the frame gets no flash:
 * returns false (the caller counts it as 'late'). Else returns true and *at_us is the later of the two times.
 * The flash never moves more than 200 us, so a lit frame is never lit outside its own slot, and nothing drifts.
 */
bool watch_flash_plan(int64_t nominal_us, bool have_last, int64_t last_start_us, int64_t *at_us);
