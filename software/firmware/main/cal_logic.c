/*
 * FlopShot 0.8.0: the command 'calframes' and the schedule of the calibration frames, pure part. See cal_logic.h.
 */
#include "cal_logic.h"
#include <stdio.h>

_Static_assert(CAL_FRAMES_MAX == 8, "cal_check_request: the text names a number from 1 to 8");
_Static_assert(STROBE_CAL_WINDOW_MAX == 16 && STROBE_CAL_WINDOW_US == 60000000,
               "cal_check_request: the texts name 16 in each 60 s");
_Static_assert(CAL_FRAME_LATE_MAX_US == 62500, "CAL_TEXT_LATE names 62500 us");

const char *cal_check_request(bool seq_idle, bool seq_ready, strobe_mode_t mode, uint32_t ball_gate,
                              watch_gate_t gate, bool cal_running, uint32_t frames, uint32_t used_in_window)
{
    static char text[96];
    if (frames < 1 || frames > CAL_FRAMES_MAX) {
        return "The number of calibration frames must be a whole number from 1 to 8.";
    }
    if (seq_idle) {
        return "The sequencer is IDLE. A calibration frame is only in a normal arm.";
    }
    if (mode == STROBE_MODE_BENCH) {
        return "A bench arm has no calibration frames.";
    }
    if (mode != STROBE_MODE_NORMAL) {
        return "The arm mode of the session is not known.";
    }
    if (ball_gate != 1) {
        return "The ball gate is off (ball_gate 0). A calibration frame needs the closed ball gate.";
    }
    if (gate == WATCH_GATE_OPEN) {
        return "The ball gate is open. A calibration frame needs the closed ball gate.";
    }
    if (!seq_ready) {
        return "A shot or the lock-out is in progress.";
    }
    if (gate != WATCH_GATE_CLOSED) {
        return CAL_TEXT_NOT_READY;   /* only some microseconds after 'ready': the sequencer did not close the gate yet */
    }
    if (cal_running) {
        return CAL_TEXT_RUNNING;
    }
    uint32_t left = used_in_window < STROBE_CAL_WINDOW_MAX ? STROBE_CAL_WINDOW_MAX - used_in_window : 0;
    if (left == 0) {
        return "No more calibration frames are permitted in this 60 s (16 in each 60 s).";
    }
    if (frames > left) {
        snprintf(text, sizeof(text), "Only %u more calibration frames are permitted in this 60 s (16 in each 60 s).",
                 (unsigned)left);
        return text;
    }
    return NULL;
}

int64_t cal_start_us(int64_t earliest_us, bool have_last, int64_t last_camera_us)
{
    if (have_last && last_camera_us + (int64_t)CAL_FRAME_PERIOD_US > earliest_us) {
        return last_camera_us + (int64_t)CAL_FRAME_PERIOD_US;
    }
    return earliest_us;
}

int64_t cal_frame_due_us(int64_t start_us, uint32_t k)
{
    return start_us + (int64_t)k * (int64_t)CAL_FRAME_PERIOD_US;
}

bool cal_frame_too_late(int64_t due_us, int64_t now_us)
{
    return now_us - due_us > (int64_t)CAL_FRAME_LATE_MAX_US;
}
