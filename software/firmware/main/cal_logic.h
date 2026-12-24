/*
 * FlopShot 0.8.0 (issue #132): the command 'calframes' and the schedule of the calibration frames, pure part.
 * Specification: software/docs/controller-link.md, section 11 (protocol version 6), and the firmware README,
 * "Strobe rules in the firmware" (rule R14).
 *
 * No hardware access, no lock, no allocation. test/run_host_tests.sh tests these functions on a computer.
 * These functions are not the protection: strobe_check_cal_flash() in strobe_logic.c decides each calibration
 * sequence in the strobe module (rule R14).
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "strobe_logic.h"
#include "watch_logic.h"

/* The most calibration frames of one command. */
#define CAL_FRAMES_MAX         8u
/*
 * The camera triggers of one command are this far apart. It is 5 ms more than the 250 ms of R14 (a): the flashes
 * follow the shutter signals (camera_sync strobe), and the strobe module knows the start of the last sequence only as
 * an estimate that is never early. With triggers exactly 250 ms apart, R14 (a) refuses a frame whose shutters open
 * some microseconds earlier than those of the frame before. First value: nobody measured the shutter jitter.
 */
#define CAL_FRAME_PERIOD_US    255000u
/* A calibration frame that is late by more than this is not triggered: the frames end (first value). */
#define CAL_FRAME_LATE_MAX_US  62500u

_Static_assert(CAL_FRAME_PERIOD_US >= STROBE_CAL_PERIOD_MIN_US + 1000u,
               "the calibration frames need a margin of 1000 us or more to R14 (a)");

/* Texts that more than one place uses, or that only shot.c uses (the reasons of the 'cal' end record). */
#define CAL_TEXT_RUNNING    "Calibration frames are in progress."
#define CAL_TEXT_NOT_READY  "The sequencer was not in READY with the closed ball gate."
#define CAL_TEXT_LATE       "A calibration frame was more than 62500 us late."
#define CAL_TEXT_REFUSED    "The strobe module refused the calibration flashes."

/*
 * Section 11.3: the decision for the command 'calframes'. seq_idle: the sequencer is IDLE. seq_ready: it is READY
 * (not a shot, not the lock-out). mode: the arm mode of the session. ball_gate: the setting. gate: the ball gate.
 * cal_running: the frames of a command run, or wait for the sequencer. frames: the frames of this command (0 if the
 * argument is not correct). used_in_window: strobe_cal_used(), the sequences of the last 60 s.
 * Returns NULL if the command is permitted, otherwise the reason. The reason of a full budget has a number: it is in
 * a static buffer that the next call overwrites (one caller: the console task).
 * The function never arms, never extends an arm and never opens the ball gate.
 * Preconditions: none.
 */
const char *cal_check_request(bool seq_idle, bool seq_ready, strobe_mode_t mode, uint32_t ball_gate,
                              watch_gate_t gate, bool cal_running, uint32_t frames, uint32_t used_in_window);

/*
 * Section 11.3: the planned camera trigger of frame 0: earliest_us (now + 5 ms), or CAL_FRAME_PERIOD_US after the
 * camera trigger of the last calibration frame of any earlier command (have_last, last_camera_us), the later one.
 * Thus the first frame of a second command waits, and R14 (a) does not refuse it.
 */
int64_t cal_start_us(int64_t earliest_us, bool have_last, int64_t last_camera_us);

/* Section 11.3: the planned camera trigger of frame k (from 0): start_us + k x CAL_FRAME_PERIOD_US. */
int64_t cal_frame_due_us(int64_t start_us, uint32_t k);

/* True if a frame with the planned time due_us is late by more than CAL_FRAME_LATE_MAX_US at now_us. */
bool cal_frame_too_late(int64_t due_us, int64_t now_us);
