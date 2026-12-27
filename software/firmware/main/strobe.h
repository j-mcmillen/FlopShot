/*
 * FlopShot strobe control: ARM (GPIO9), flash command (GPIO8), bank voltage monitor, test functions.
 *
 * Specification: software/docs/hardware-interface.md, sections 4, 4.1, 5.3 and 5.4.
 * Rules R1 to R10: /home/claude/fw/briefs/strobe-0.2.0.md and README.md ("Strobe rules in the firmware").
 *
 * All functions except strobe_init() are safe to call from more than one task: one mutex protects the state.
 * Functions that can refuse return NULL on success, otherwise one plain sentence that gives the reason.
 * The strings are constant; do not free them.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#include "strobe_logic.h"

/* Times of one flash sequence, for a later version that sends them to the computer. */
typedef struct {
    uint32_t count;
    uint32_t width_us;
    uint32_t period_us;
    int64_t first_start_us;                 /* esp_timer time of the start of the first flash (estimate, see strobe.c) */
    uint32_t start_offset_us[STROBE_COUNT_MAX];   /* start of each flash relative to the first flash */
} strobe_record_t;

typedef struct {
    strobe_mode_t mode;
    int bank_mv;          /* the recorded voltage */
    int low_limit_mv;     /* -1: no low-voltage check */
    uint32_t seconds;
} strobe_arm_info_t;

typedef struct {
    uint32_t width_us;
    int before_mv;                /* bank voltage, mean of many samples, immediately before the flash */
    int after_mv;                 /* bank voltage, mean of many samples, starting about 5 ms after the flash */
    int32_t after_start_us;       /* time from the end of the flash to the start of the second measurement */
    int32_t after_window_us;      /* duration of the second measurement */
} strobe_flash_test_t;

typedef struct {
    uint32_t count;
    uint32_t width_us;
    uint32_t period_us;
    uint32_t rises;                            /* rising edges seen on GPIO12 */
    uint32_t falls;                            /* falling edges seen on GPIO12 */
    uint32_t width_ns[STROBE_COUNT_MAX];       /* measured high time of each pulse */
    uint32_t gap_ns[STROBE_COUNT_MAX];         /* measured low time after each pulse (count - 1 values) */
    bool pass;
} strobe_selftest_t;

typedef struct {
    const char *state;          /* "disarmed", "armed", "self test", "fault" */
    strobe_mode_t mode;
    uint32_t seconds_left;
    uint32_t since_user_s;      /* 0.4.0: armed only, seconds since the last user extension or the arm start */
    int bank_mv;                /* -1 if the measurement failed */
    int recorded_mv;            /* bench arm only, else -1 */
    int low_limit_mv;           /* -1: no low-voltage check */
    uint32_t flashes;           /* flash commands given while armed, since start-up */
    uint32_t shot_used;         /* 0.10.0, R15: flashes of strobe_flash() that started in the last 500 ms */
    const char *last_fault;
    bool fault_latched;         /* true: restart the controller before the next arm */
} strobe_status_t;

/*
 * Prepares the strobe module: shutdown handler, RMT pulse output on GPIO8, MCPWM capture on GPIO12, monitor task.
 * Preconditions: call one time, from app_main, after board_pins_safe() and board_adc_init().
 * If it fails, the flash command and ARM are low and the module refuses all arm requests.
 */
esp_err_t strobe_init(void);

/*
 * Normal arm (mode NORMAL, R6) or bench arm (mode BENCH, R7) for 'seconds' (R5).
 * Preconditions: the module is disarmed and has no latched fault. info can be NULL.
 * ARM goes high only after the flash command reads back low (R1).
 */
const char *strobe_arm(strobe_mode_t mode, uint32_t seconds, strobe_arm_info_t *info);

/* Sets the flash command low, then ARM low (R5, R9). Preconditions: none. Always succeeds. */
void strobe_disarm(void);

/*
 * Sends count flashes of width_us, start to start period_us, in one RMT transmission. Blocks until the
 * sequence is sent. Preconditions: armed (R4); parameters as strobe_check_sequence(); at least 400 us since the
 * end of the last flash (R3). rec can be NULL.
 * 0.10.0, R15 (issue #506): the flashes of this function are 32 or less in each interval of 500 ms. The decision is
 * strobe_check_shot_flash() (strobe_logic.c), made under the mutex. A sequence that would break R15 is refused as a
 * whole, with no flash. The start times stay through a disarm, 'stop', a fault, the end of the arm time and a new arm:
 * only a restart of the controller clears them. Watch flashes, calibration flashes, the hold test, the flash test and
 * the self test do not count.
 */
const char *strobe_flash(uint32_t count, uint32_t width_us, uint32_t period_us, strobe_record_t *rec);

/*
 * Hold test: the flash command high for 1 ms, one time. The hardware must end the flash after about 47 us.
 * Preconditions: bench arm with a recorded bank voltage below 2.0 V, and the bank still below 2.0 V now.
 */
const char *strobe_hold_test(void);

/*
 * Flash test: bank voltage before one flash of width_us and again about 5 ms after it.
 * Preconditions: armed (normal or bench); width 1 us to 40 us; 400 us since the last flash. res must not be NULL.
 */
const char *strobe_flash_test(uint32_t width_us, strobe_flash_test_t *res);

/*
 * Loop-back self test: GPIO8 jumpered to GPIO12. Sends a sequence on GPIO8 with ARM low and measures it on GPIO12.
 * Preconditions: disarmed, no latched fault; parameters as strobe_check_sequence(). res must not be NULL.
 * Arming is locked out while the test runs. GPIO12 is an input with no pull afterwards.
 */
const char *strobe_selftest(uint32_t count, uint32_t width_us, uint32_t period_us, strobe_selftest_t *res);

/*
 * Added in 0.3.0 for the shot sequencer.
 *
 * strobe_is_armed(): true if the module is armed and the arm time has not ended. It does not measure and it does
 * not change the state (the monitor task disarms at the end of the arm time). Takes the mutex.
 *
 * strobe_last_sequence(): the esp_timer times of the start of the first pulse and the end of the last pulse of
 * the last transmission of any kind (flash, hold test, flash test, self test). Estimates: they come from the
 * end-of-transmission interrupt, so they are late by the interrupt latency. Returns false if no transmission
 * occurred since start-up. Takes the mutex, so it waits for a running sequence. Used for the blanking (blank.c).
 */
bool strobe_is_armed(void);
bool strobe_last_sequence(int64_t *start_us, int64_t *end_us);

/*
 * Added in 0.4.0 (controller link protocol version 2, section 7.4). The only function of 0.4.0 that changes the
 * state of the strobe. It does not touch a pin.
 *
 * strobe_extend(): extension of the arm time of a running normal arm. user = true: user extension
 * ('ready [seconds]'; 0.7.0: also 'ready extend [seconds]'); user = false: automatic extension
 * ('ready auto [seconds]'). The rules are in
 * strobe_check_extend() (strobe_logic.h). If they permit the extension, the end of the arm time becomes
 * now + seconds (1 s to 600 s, R5), and a user extension also records the time as the last user extension.
 * The bank monitor and all other rules continue unchanged. It never arms: a disarmed strobe stays disarmed.
 * Takes the mutex, so it waits for a running flash sequence (500 ms maximum).
 * An automatic extension ends at the latest auto_limit_s after the last user extension
 * (strobe_extend_deadline_us()). *granted_s (may be NULL) gets the arm time that remains, in whole seconds, rounded up
 * (strobe_granted_s()).
 * Returns NULL on success, otherwise the reason.
 */
const char *strobe_extend(uint32_t seconds, bool user, uint32_t auto_limit_s, uint32_t *granted_s);

/*
 * Added in 0.5.0 (controller-link.md section 8.2, rule R11). The only new function of 0.5.0 that can flash.
 *
 * strobe_watch_flash(): one watch flash of width_us for one watch frame of the sequencer. The decision is
 * strobe_check_watch_flash() (strobe_logic.c), made under the mutex with the state of this module: armed, normal
 * arm only (never bench arm), no sequence running (the mutex), width 1 us to 40 us, 400 us or more after the end
 * of the last flash of any kind (R3), and 100 ms or more after the start of the last watch flash (R11). The
 * module enforces these rules itself; the settings are not the protection. The pulse comes from the RMT, as every other flash.
 * Blocks until the pulse is sent (some tens of microseconds). rec can be NULL; else it gets count 1, the width and
 * the estimated start (as strobe_flash()). The caller blanks the triggers (blank.h), as for every flash.
 * Returns NULL on success, otherwise the reason.
 */
const char *strobe_watch_flash(uint32_t width_us, strobe_record_t *rec);

/*
 * Added in 0.8.0 (controller-link.md section 11.2, rule R14). The only new function of 0.8.0 that can flash.
 *
 * strobe_cal_flash(): the calibration flashes of one calibration frame: count flashes of width_us, start to start
 * period_us, in one RMT transmission, as strobe_flash(). The decision is strobe_check_cal_flash() (strobe_logic.c),
 * made under the mutex with the state of this module: armed, normal arm only (never bench arm), R2, R3 and R4 as
 * each flash sequence, 250 ms or more after the start of the last calibration sequence, and at most 16 calibration
 * sequences in each 60 s. The module enforces these rules itself; the settings, the command and the sequencer are
 * not the protection. The start times stay through a disarm, 'stop', a fault, the end of the arm time and a new
 * arm: only a restart of the controller clears them. The function never arms and never changes the arm time.
 * Blocks until the sequence is sent. rec can be NULL. The caller blanks the triggers (blank.h).
 * Returns NULL on success, otherwise the reason.
 *
 * strobe_cal_used(): the number of calibration sequences that started in the last 60 s. Read-only. Takes the mutex.
 */
const char *strobe_cal_flash(uint32_t count, uint32_t width_us, uint32_t period_us, strobe_record_t *rec);
uint32_t strobe_cal_used(void);

/*
 * Added in 0.4.0, read-only.
 *
 * strobe_fault_count(): the number of faults that the monitor reported since start-up (each of them disarmed the
 * strobe and went to the computer as a 'fault' record). No lock: one aligned 32-bit read.
 *
 * strobe_fault_text(): copies the message of the last fault that the monitor reported into buf ("" if none).
 * Takes the mutex.
 */
uint32_t strobe_fault_count(void);
void strobe_fault_text(char *buf, size_t len);

/* Gives the state of the module and a new bank voltage measurement. Preconditions: st must not be NULL. */
void strobe_get_status(strobe_status_t *st);

/* Name of a mode for messages. */
const char *strobe_mode_name(strobe_mode_t mode);
