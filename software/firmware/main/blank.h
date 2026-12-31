/*
 * FlopShot: blanking of the triggers during the flashes.
 *
 * Specification: software/docs/hardware-interface.md, section 5.1 (microphone) and section 6 (radar):
 * ignore the trigger from the start of each flash to approximately 1.5 ms after it.
 *
 * Every caller of strobe_flash(), strobe_watch_flash(), strobe_cal_flash() (0.8.0), strobe_hold_test() and
 * strobe_flash_test() calls blank_begin() immediately before and blank_end_after_strobe() immediately after.
 *
 * Radar detector (as 0.5.0): one window from blank_begin() to the end of the last flash plus BLANK_AFTER_FLASH_US.
 * The window is open-ended while the flash call runs. blank_overlaps() gives it.
 *
 * Microphone (0.6.0, issue #162): blank_mic_key() gives it. The rules are in blank_logic.h.
 * - blank_begin(after_us, false): the whole form, as the radar window but with the time after_us (the setting
 *   mic_blank_after_us) and without the merge of BLANK_MERGE_US. The watch flash, the hold test, the flash test and
 *   the console command 'flash' use it.
 * - blank_begin(after_us, true): the per-flash form for the flashes of a shot and of a calibration frame (0.8.0).
 *   strobe_flash() calls blank_seq_start() immediately before the RMT starts. From then on, the microphone is
 *   blanked only near each flash. Until then (the wait for the mutex of the strobe module), and if strobe_flash()
 *   refuses, the microphone is blanked as in the whole form.
 * 0.6.1: the setting mic_blank. blank_begin(false, ...) opens the radar window only: the microphone is not blanked
 * by this flash call (a blank of a call before it stays until its end). If the call overlaps a call with mic_blank 1,
 * the first blank_end_after_strobe() of the two calls ends that blank (blank_mic_end_call() in blank_logic.h).
 * The 1.5 ms are FIRST VALUES. Measure the false signals on the first board (hardware-interface.md, section 7).
 *
 * Owner of the state: this module. Protection: one spinlock (portMUX), so blank_overlaps() and blank_mic_key() are
 * safe in an interrupt handler on either core.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "blank_logic.h"

/* Time after the end of a flash sequence during which the radar detector is blanked (first value, measure it). */
#define BLANK_AFTER_FLASH_US   1500
/* Two radar windows closer than this are merged, so a reader that is late cannot miss the first window. */
#define BLANK_MERGE_US         20000

/*
 * Opens a window that starts now and has no end. mic_on: the setting mic_blank (0.6.1); false: the window is for the
 * radar detector only, and mic_after_us and per_flash have no effect. mic_after_us: the setting mic_blank_after_us
 * (the time after each flash for the microphone). per_flash: true for the flashes of a shot (strobe_flash() from
 * the sequencer).
 * Preconditions: none.
 */
void blank_begin(bool mic_on, uint32_t mic_after_us, bool per_flash);

/*
 * 0.6.0: called by strobe_flash() under the mutex of the strobe module, after all its checks, immediately before
 * the transmission. It reads the time (the earliest start of the first flash) and sets the per-flash form of the
 * microphone window. It has no effect if the window was not opened with per_flash true, or if no window is open.
 * It does not change the radar window. ISR-safe lock (spinlock), no wait.
 */
void blank_seq_start(uint32_t count, uint32_t width_us, uint32_t period_us);

/*
 * Closes the window at the end of the last strobe sequence plus the time after it. The end comes from
 * strobe_last_sequence(). If no flash was given (the call was refused), the window ends now.
 * Preconditions: blank_begin() was called before the flash call.
 */
void blank_end_after_strobe(void);

/* True if the interval [t0_us, t1_us] (esp_timer microseconds) overlaps the radar blanking window. ISR-safe. */
bool blank_overlaps(int64_t t0_us, int64_t t1_us);

/*
 * 0.6.0: the microphone decision for an edge at t_us (blank_mic_check()). *gen gets the number of the window
 * (it increases at each blank_begin()), so that the caller can find the first edge of each interval.
 * Returns BLANK_MIC_NO if the edge is not blanked. ISR-safe, O(1).
 */
uint32_t blank_mic_key(int64_t t_us, uint32_t *gen);

/*
 * 0.14.0 (issue #546): the starts of the flashes in [from_us, to_us), relative to base_us, in increasing sequence, at most
 * max. For the reader task of the radar. It has no race for a flash of strobe_flash() and strobe_cal_flash():
 * blank_seq_start() writes the planned starts BEFORE the transmission starts, so a caller that asks after to_us knows
 * each flash that started before to_us. The first start is the earliest one, 10 us to 50 us (200 us at most) before
 * the real one (blank_logic.h). Each other flash (the watch flash, the tests of the strobe) is known at its
 * blank_end_after_strobe(), some hundreds of microseconds after it: ask again for the block before. The setting
 * mic_blank has no effect. Not for an interrupt handler.
 */
size_t blank_flash_starts(int64_t from_us, int64_t to_us, int64_t base_us, int32_t *out, size_t max);

/* 0.6.0: per-flash windows whose start estimate came more than BLANK_SLACK_US after the anchor (blank_logic.h). */
uint32_t blank_late_count(void);
