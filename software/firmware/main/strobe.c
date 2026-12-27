/*
 * FlopShot strobe control.
 *
 * This is safety-related code. A fault that keeps the emitters on is an eye hazard.
 * The hardware has its own limiter (about 47 us per flash, about 300 us hold-off, ARM gate), but this module
 * must be correct on its own. Each rule R1 to R11, R14 and R15 (README.md, "Strobe rules in the firmware") is marked
 * where it is enforced (R11, the watch flash, since 0.5.0; R14, the calibration flashes, since 0.8.0; R15, the shot
 * flashes, since 0.10.0).
 *
 * Structure
 * - One mutex (s_lock) protects all state. Every public function takes it. A flash sequence holds it from start
 *   to end, so the monitor never measures during a flash (R8: "no flash in progress").
 * - arm_pin_set() is the only function that changes ARM (GPIO9).
 * - go_safe_locked() is the end of every disarm and every error path: flash command low, then ARM low (R9).
 * - The monitor task checks the arm time limit (R5) and the bank voltage (R8) every 50 ms.
 * - 0.4.0: strobe_extend() sets a new end of the arm time (R5, controller-link.md section 7.4). It changes
 *   s_deadline_us and s_last_user_us only, under the mutex, and never a pin.
 * - 0.5.0: strobe_watch_flash() gives one watch flash (R11, controller-link.md section 8.2). It is the only new
 *   function that can flash. The decision is strobe_check_watch_flash() (strobe_logic.c), under the mutex.
 * - 0.8.0: strobe_cal_flash() gives the flashes of one calibration frame (R14, controller-link.md section 11.2). It
 *   is the only new function that can flash. The decision is strobe_check_cal_flash() (strobe_logic.c), under the
 *   mutex. The start times of R14 are never cleared: a disarm and a new arm do not give a new budget.
 * - 0.10.0: strobe_flash() gives 32 flashes or less in each interval of 500 ms (R15). No new function can flash. The
 *   decision is strobe_check_shot_flash() (strobe_logic.c), under the mutex. The start times of R15 are never cleared:
 *   a disarm and a new arm do not give a new budget.
 * - The pulses come from the RMT peripheral (hardware timing), not from software delays (R2, R3).
 *
 * R10: how GPIO8 stays low outside a commanded pulse
 *  1. At reset, GPIO8 is an input. The pin can only go low at power-on (hardware-interface.md, section 5.4).
 *  2. app_main() calls board_pins_safe() first: the GPIO output register of GPIO8 is set to 0, then the output
 *     is enabled. GPIO8 now drives low. ARM is driven low the same way. Input is also enabled on GPIO8, so the
 *     firmware can read the pad back (R1).
 *  3. strobe_init() registers the shutdown handler, then calls arm_pin_set(false) (ARM stays low during all of
 *     the initialisation), then rmt_new_tx_channel() with init_level 0 and invert_out 0. In ESP-IDF 5.5.6 that
 *     function (a) resets the RMT peripheral when it enables its bus clock (rmt_acquire_group_handle), so the
 *     RMT output signal is 0; (b) resets the channel; (c) sets the idle level of the channel to 0 with the idle
 *     level output enabled (rmt_ll_tx_fix_idle_level); and only then (d) connects the RMT signal to GPIO8
 *     through the GPIO matrix (esp_rom_gpio_connect_out_signal). At the moment of (d) the pin changes from the
 *     GPIO output register (0) to the RMT idle level (0). It does not go high.
 *  4. rmt_enable() does not change the pin (it only changes the driver state; no DMA is used).
 *  5. Between rmt_enable() and the first rmt_transmit() the channel is idle and its output is the idle level 0.
 *     The firmware reads GPIO8 back after each step and refuses to start if it is not low.
 *  6. Every rmt_transmit() uses eot_level 0, so after the last symbol the output returns to 0. The first half of
 *     every pulse symbol is the pulse; there is no other high level in any symbol.
 *  7. The firmware never deletes the RMT channel (rmt_del_channel would leave GPIO8 as a floating input).
 *     If the pin must leave the RMT (an error path, the shutdown handler), flash_pin_to_gpio_low() sets the GPIO
 *     output register to 0 first and then routes GPIO8 back to it. Thus the pin goes from "RMT, low or high"
 *     to "GPIO, low", never to high.
 */
#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_attr.h"
#include "esp_log.h"
#include "driver/gpio.h"
#include "driver/rmt_tx.h"
#include "driver/mcpwm_cap.h"
#include "board.h"
#include "strobe.h"
#include "link.h"
#include "blank.h"

static const char *TAG = "strobe";

#define RMT_RESOLUTION_HZ   (STROBE_TICKS_PER_US * 1000000u)
/*
 * RMT memory for the TX channel: all four 48-symbol TX blocks of the ESP32-S3 (192 symbols). Every accepted
 * sequence (500 ms or less) needs at most STROBE_SYMBOLS_MAX symbols, and with the end marker it fits completely
 * in this memory. The driver writes all of it before the start, so the hardware never needs a refill during a
 * sequence and cannot replay old symbols (R4).
 */
#define RMT_MEM_SYMBOLS     192
#define HOLD_TICKS          (1000u * STROBE_TICKS_PER_US)  /* hold test: 1 ms */
#define TAIL_US             (STROBE_TAIL_TICKS / STROBE_TICKS_PER_US)
#define TX_MARGIN_MS        100     /* time-out margin for a transmission, in addition to its duration */
#define MONITOR_PERIOD_MS   50
#define MONITOR_SAMPLES     16
#define ARM_SAMPLES         64
#define TEST_SAMPLES        64
#define FLASH_TEST_DELAY_US 5000
#define SELFTEST_TOL_NS     1000    /* +/- 1 us */
#define MONITOR_STACK       3072

_Static_assert(STROBE_SYMBOLS_MAX + 1 <= RMT_MEM_SYMBOLS,
               "the worst accepted sequence and its end marker must fit in the RMT memory: no refill");
_Static_assert(HOLD_TICKS <= STROBE_HALF_MAX_TICKS, "the hold pulse must fit in one RMT half");
_Static_assert(STROBE_WIDTH_MAX_US * STROBE_TICKS_PER_US <= STROBE_HALF_MAX_TICKS, "a pulse must fit in one half");

typedef enum { ST_DISARMED, ST_ARMED, ST_SELFTEST, ST_FAULT } state_t;

/* State. All of it is protected by s_lock, except where a comment says otherwise. */
static SemaphoreHandle_t s_lock;
static StaticSemaphore_t s_lock_buf;
static state_t s_state = ST_FAULT;          /* FAULT until strobe_init() succeeds */
static strobe_mode_t s_mode = STROBE_MODE_NONE;
static int64_t s_deadline_us;               /* R5: end of the arm time */
static int64_t s_last_user_us;              /* R5, 0.4.0: last user extension, or the start of the arm */
static int s_recorded_mv = -1;              /* bank voltage at the start of the arm */
static int s_low_limit_mv = -1;             /* R8: -1 = no low-voltage check */
static int64_t s_low_since_us;              /* R8: 0 = the bank is not below the limit */
static int s_last_bank_mv = -1;
static bool s_any_pulse;                    /* R3: true after the first pulse */
static int64_t s_last_end_us;               /* R3: end of the last pulse of any kind */
static uint32_t s_flashes;
static const char *s_last_fault = "none";
static bool s_seq_valid;                    /* 0.3.0: times of the last transmission (strobe_last_sequence) */
static int64_t s_seq_start_us;
static int64_t s_seq_end_us;
static char s_fault_msg[320];               /* 0.4.0: the last message that the monitor reported as a fault */
static volatile uint32_t s_fault_count;     /* 0.4.0: written with s_lock held; read without it */
static bool s_any_watch;                    /* R11, 0.5.0: true after the first watch flash */
static int64_t s_last_watch_us;             /* R11, 0.5.0: start of the last watch flash (estimate, never early) */
/* R14, 0.8.0: the start times of the last calibration sequences (estimates, never early), the newest last. Nothing
 * clears them: not a disarm, not a fault, not an arm. Only a restart of the controller does. */
static int64_t s_cal_start_us[STROBE_CAL_WINDOW_MAX];
static uint32_t s_cal_n;
/* R15, 0.10.0: the start times of the last flashes of strobe_flash() (estimates, never early), the newest last. As the
 * times of R14, only a restart of the controller clears them. */
static int64_t s_shot_start_us[STROBE_SHOT_WINDOW_MAX];
static uint32_t s_shot_n;
static const char *s_log_what;              /* review F2: an error to log after s_lock is released, or NULL */
static esp_err_t s_log_err;

/* Pulse output. s_rmt_on_pin is also written by the shutdown handler (without the lock). */
static rmt_channel_handle_t s_tx;
static rmt_encoder_handle_t s_copy;
static volatile bool s_rmt_on_pin;
static rmt_symbol_word_t s_symbols[STROBE_SYMBOLS_MAX];
static SemaphoreHandle_t s_tx_done;
static StaticSemaphore_t s_tx_done_buf;
static volatile int64_t s_tx_done_us;       /* written in the RMT interrupt */

/* Loop-back capture on GPIO12: one MCPWM capture channel for rising edges, one for falling edges. */
static mcpwm_cap_timer_handle_t s_cap_timer;
static mcpwm_cap_channel_handle_t s_cap_rise_ch;
static mcpwm_cap_channel_handle_t s_cap_fall_ch;
static uint32_t s_cap_res_hz;
static volatile uint32_t s_cap_rise[STROBE_COUNT_MAX];
static volatile uint32_t s_cap_fall[STROBE_COUNT_MAX];
static volatile uint32_t s_n_rise;
static volatile uint32_t s_n_fall;

static StaticTask_t s_monitor_tcb;
static StackType_t s_monitor_stack[MONITOR_STACK];

const char *strobe_mode_name(strobe_mode_t mode)
{
    switch (mode) {
    case STROBE_MODE_NORMAL: return "normal";
    case STROBE_MODE_BENCH:  return "bench";
    default:                 return "none";
    }
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Pins                                                                                                       */

/*
 * R9, R10: puts GPIO8 on the GPIO output register, low, and disconnects the RMT from the pin.
 * The output register is set to 0 before the pin is routed to it, so the pin never goes high here.
 * Preconditions: none. Safe without the lock (shutdown handler, error paths).
 */
static void flash_pin_to_gpio_low(void)
{
    gpio_set_level(PIN_FLASH, 0);
    /* gpio_set_direction() routes GPIO8 to the GPIO output register (0) in the GPIO matrix, with output and
     * input (read-back) enabled. */
    gpio_set_direction(PIN_FLASH, GPIO_MODE_INPUT_OUTPUT);
    s_rmt_on_pin = false;
}

/*
 * The only function that changes ARM (GPIO9).
 * high = true (R1): the flash command is low first, then it is read back, then ARM goes high. If GPIO8 does not
 *   read low, ARM stays low and the function returns false. Never the other order.
 *   While the RMT drives GPIO8, the RMT idle level (0) drives the pin low. The caller holds s_lock, and every
 *   transmission ends before the lock is released, so no transmission is in progress here. gpio_set_level()
 *   also sets the GPIO output register to 0: that is the level of the pin if it ever leaves the RMT.
 * high = false (R9): the flash command low, then ARM low. If GPIO8 does not read low, the pin is taken from the
 *   RMT and driven low by the GPIO before ARM goes low. Always succeeds.
 * Preconditions: s_lock held, or called from the shutdown handler; no RMT transmission in progress.
 */
static bool arm_pin_set(bool high)
{
    gpio_set_level(PIN_FLASH, 0);
    if (high) {
        if (gpio_get_level(PIN_FLASH) != 0) {
            gpio_set_level(PIN_ARM, 0);
            return false;
        }
        gpio_set_level(PIN_ARM, 1);
        return true;
    }
    if (gpio_get_level(PIN_FLASH) != 0) {
        flash_pin_to_gpio_low();
    }
    gpio_set_level(PIN_ARM, 0);
    return true;
}

/* R9: software restart. Flash command low (independent of the RMT), then ARM low. No lock: it must not block. */
static void strobe_shutdown(void)
{
    flash_pin_to_gpio_low();
    arm_pin_set(false);
}

/*
 * End of every disarm and of every error path (R5, R9). Flash command low, then ARM low.
 * fault: text for "last fault", or NULL. latch: true = refuse every arm until restart.
 * If GPIO8 had to be taken from the RMT, the fault is always latched (the pulse output is gone).
 * Preconditions: s_lock held.
 */
static void go_safe_locked(const char *fault, bool latch)
{
    arm_pin_set(false);
    if (!s_rmt_on_pin) {
        latch = true;
    }
    s_mode = STROBE_MODE_NONE;
    s_recorded_mv = -1;
    s_low_limit_mv = -1;
    s_low_since_us = 0;
    if (fault != NULL) {
        s_last_fault = fault;
    }
    if (latch) {
        s_state = ST_FAULT;
    } else if (s_state != ST_FAULT) {
        s_state = ST_DISARMED;
    }
}

/*
 * Review F2: no log output while s_lock is held. A log line needs the stdout stream, and a link line can hold
 * it for up to 500 ms (link.c). With s_lock held, that wait would delay the safe state of an error path and every
 * strobe_disarm(). The error paths make the pins safe first and keep the text here; unlock() writes it after the
 * lock is released. Only the first error until then is kept. Preconditions: s_lock held.
 */
static void log_later_locked(const char *what, esp_err_t err)
{
    if (s_log_what == NULL) {
        s_log_what = what;
        s_log_err = err;
    }
}

/* Releases s_lock, then writes the error that log_later_locked() kept, if any. Preconditions: s_lock held. */
static void unlock(void)
{
    const char *what = s_log_what;
    esp_err_t err = s_log_err;
    s_log_what = NULL;
    xSemaphoreGive(s_lock);
    if (what != NULL) {
        ESP_LOGE(TAG, "%s: %s", what, esp_err_to_name(err));
    }
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Pulse output (RMT TX on GPIO8)                                                                             */

static bool IRAM_ATTR tx_done_cb(rmt_channel_handle_t channel, const rmt_tx_done_event_data_t *edata, void *ctx)
{
    s_tx_done_us = esp_timer_get_time();
    BaseType_t woken = pdFALSE;
    xSemaphoreGiveFromISR(s_tx_done, &woken);
    return woken == pdTRUE;
}

/* R10: initialisation order. See the comment at the top of this file. Preconditions: s_lock held. */
static esp_err_t pulse_output_init(void)
{
    arm_pin_set(false);   /* ARM low during all of the initialisation */
    if (gpio_get_level(PIN_FLASH) != 0) {
        log_later_locked("GPIO8 does not read low before the RMT takes it", ESP_ERR_INVALID_STATE);
        return ESP_ERR_INVALID_STATE;
    }
    rmt_tx_channel_config_t cfg = {
        .gpio_num = PIN_FLASH,
        .clk_src = RMT_CLK_SRC_DEFAULT,     /* APB 80 MHz on the ESP32-S3: divider 8 gives exactly 10 MHz */
        .resolution_hz = RMT_RESOLUTION_HZ,
        .mem_block_symbols = RMT_MEM_SYMBOLS,
        .trans_queue_depth = 1,
        .flags = { .invert_out = 0, .with_dma = 0, .init_level = 0 },
    };
    esp_err_t err = rmt_new_tx_channel(&cfg, &s_tx);
    if (err != ESP_OK) {
        return err;
    }
    s_rmt_on_pin = true;
    gpio_input_enable(PIN_FLASH);   /* only the input enable bit: keeps the read-back path for R1 */
    if (gpio_get_level(PIN_FLASH) != 0) {
        log_later_locked("GPIO8 does not read low after the RMT took it", ESP_ERR_INVALID_STATE);
        return ESP_ERR_INVALID_STATE;
    }
    rmt_copy_encoder_config_t enc_cfg = {};   /* the copy encoder has no settings */
    err = rmt_new_copy_encoder(&enc_cfg, &s_copy);
    if (err != ESP_OK) {
        return err;
    }
    rmt_tx_event_callbacks_t cbs = { .on_trans_done = tx_done_cb };
    err = rmt_tx_register_event_callbacks(s_tx, &cbs, NULL);
    if (err != ESP_OK) {
        return err;
    }
    err = rmt_enable(s_tx);
    if (err != ESP_OK) {
        return err;
    }
    if (gpio_get_level(PIN_FLASH) != 0) {
        log_later_locked("GPIO8 does not read low after rmt_enable", ESP_ERR_INVALID_STATE);
        return ESP_ERR_INVALID_STATE;
    }
    return ESP_OK;
}

/*
 * Error in the pulse output: flash command low through the GPIO (independent of the RMT), then ARM low,
 * then the RMT is stopped. The fault is latched. Preconditions: s_lock held.
 */
static void pulse_output_failed_locked(const char *fault)
{
    flash_pin_to_gpio_low();
    go_safe_locked(fault, true);
    (void)rmt_disable(s_tx);
}

/*
 * Sends s_symbols[0..n-1] and blocks until the RMT reports the end, with a time-out.
 * duration_us: the time from the first symbol to the end of the last one.
 * Preconditions: s_lock held; every check of the caller is done; n >= 1.
 */
static const char *transmit_locked(size_t n, uint32_t duration_us)
{
    if (!s_rmt_on_pin) {
        go_safe_locked(NULL, true);
        return "The flash output is not available, so restart the controller.";
    }
    (void)xSemaphoreTake(s_tx_done, 0);   /* clear an old event */
    s_tx_done_us = 0;
    rmt_transmit_config_t cfg = { .loop_count = 0, .flags = { .eot_level = 0 } };   /* R10: low at the end */
    esp_err_t err = rmt_transmit(s_tx, s_copy, s_symbols, n * sizeof(s_symbols[0]), &cfg);
    if (err == ESP_OK) {
        TickType_t wait = pdMS_TO_TICKS(duration_us / 1000 + TX_MARGIN_MS);
        if (xSemaphoreTake(s_tx_done, wait) != pdTRUE) {
            err = ESP_ERR_TIMEOUT;
        }
    }
    if (err == ESP_OK) {
        err = rmt_tx_wait_all_done(s_tx, TX_MARGIN_MS);   /* gives the transaction back to the driver */
    }
    if (err == ESP_OK && gpio_get_level(PIN_FLASH) != 0) {
        err = ESP_ERR_INVALID_STATE;   /* R10: the pin must be low after the sequence */
    }
    if (err != ESP_OK) {
        pulse_output_failed_locked("The pulse generator failed.");   /* R9: the pins first */
        log_later_locked("transmission failed", err);                /* review F2: logged by unlock() */
        return "The pulse generator failed. The flash command and ARM are low. Restart the controller.";
    }
    /* R3: the interrupt comes after the end of the tail, so this time is at or after the end of the pulse. */
    s_any_pulse = true;
    s_last_end_us = s_tx_done_us;
    s_seq_valid = true;                                   /* 0.3.0: for the blanking of the triggers */
    s_seq_start_us = s_tx_done_us - (int64_t)duration_us;
    s_seq_end_us = s_tx_done_us - TAIL_US;
    return NULL;
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Checks shared by the commands. Preconditions: s_lock held.                                                 */

static const char *check_armed_locked(void)
{
    if (s_state == ST_FAULT) {
        return "A fault is latched, so restart the controller.";
    }
    if (s_state != ST_ARMED) {
        return "The strobe is not armed.";   /* R4 */
    }
    if (esp_timer_get_time() >= s_deadline_us) {
        go_safe_locked(NULL, false);   /* R5 */
        return "The arm time ended, so the strobe is now disarmed.";
    }
    return NULL;
}

/* The texts of check_gap_locked(), monitor_step_locked() and strobe_hold_test() name these limits as literal
 * numbers. A change of a limit stops the build here: change the text with it. */
_Static_assert(STROBE_GAP_MIN_US == 400, "check_gap_locked: the text names 400 us");
_Static_assert(STROBE_BANK_MAX_MV == 15800, "monitor_step_locked: the texts name 15.8 V");
_Static_assert(STROBE_LOW_FAULT_TIME_US == 1000000, "monitor_step_locked: the text names more than 1 s");
_Static_assert(STROBE_BANK_EMPTY_MV == 2000, "strobe_hold_test: the texts name 2.0 V");

/* The refusal texts of strobe_logic.c name these limits as literal numbers. strobe_logic.c is safety logic and does
 * not change for this check, thus the asserts are here (this file includes strobe_logic.h and is in each build).
 * A change of a limit stops the build here: change the text in strobe_logic.c with it. The lower limit 1 of the
 * count ("from 1 to 16") has no constant: the code uses the literal 1. */
_Static_assert(STROBE_COUNT_MAX == 16, "strobe_check_sequence: the text names a count from 1 to 16");
_Static_assert(STROBE_WIDTH_MIN_US == 1 && STROBE_WIDTH_MAX_US == 40,
               "strobe_check_sequence, strobe_check_watch_flash: the texts name a width from 1 us to 40 us");
_Static_assert(STROBE_GAP_MIN_US == 400,
               "strobe_check_sequence, strobe_check_watch_flash: the texts name 400 us");
_Static_assert(STROBE_PERIOD_MAX_US == 100000, "strobe_check_sequence: the text names 100000 us");
_Static_assert(STROBE_SEQUENCE_MAX_US == 500000, "strobe_check_sequence: the text names 500 ms and 500000 us");
_Static_assert(STROBE_ARM_MIN_S == 1 && STROBE_ARM_MAX_S == 600,
               "strobe_check_arm_time: the text names 1 s to 600 s; strobe_check_extend: the text names 1 s");
_Static_assert(STROBE_AUTO_LIMIT_MAX_S == 3600, "strobe_check_extend: the text names 3600 s");
_Static_assert(STROBE_WATCH_PERIOD_MIN_US == 100000, "strobe_check_watch_flash: the text names 100 ms");
_Static_assert(STROBE_CAL_PERIOD_MIN_US == 250000, "strobe_check_cal_flash: the text names 250 ms");
_Static_assert(STROBE_CAL_WINDOW_MAX == 16 && STROBE_CAL_WINDOW_US == 60000000,
               "strobe_check_cal_flash: the text names 16 calibration frames in 60 s");
_Static_assert(STROBE_BANK_MAX_MV == 15800 && STROBE_BANK_NORMAL_MIN_MV == 13000,
               "strobe_check_arm: the texts name 15.8 V and 13.0 V");

/* The texts of cmd_hold(), cmd_flashtest() and cmd_selftest() in main.c name these values of this file. */
_Static_assert(HOLD_TICKS == 1000u * STROBE_TICKS_PER_US, "main.c: the texts of 'hold' name 1 ms");
_Static_assert(FLASH_TEST_DELAY_US == 5000, "main.c: the help of 'flashtest' names 5 ms");
_Static_assert(SELFTEST_TOL_NS == 1000, "main.c: the text of 'selftest' names +/- 1 us");

/* R3: at least 400 us from the end of the last pulse of any kind to the start of the next. */
static const char *check_gap_locked(void)
{
    if (s_any_pulse && esp_timer_get_time() - s_last_end_us < STROBE_GAP_MIN_US) {
        return "Less than 400 us passed since the end of the last flash.";
    }
    return NULL;
}

static const char *measure_bank_locked(int samples, int *bank_mv)
{
    int pin_mv = 0;
    if (board_vbank_pin_mv_mean(samples, &pin_mv) != ESP_OK) {
        return "The bank voltage measurement failed.";
    }
    *bank_mv = strobe_bank_mv_from_pin_mv(pin_mv);
    s_last_bank_mv = *bank_mv;
    return NULL;
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Monitor (R5, R8)                                                                                           */

/*
 * Returns true if msg holds a message for the user. *fault is true if the message reports a fault (it then also
 * goes to the computer as a link record). Preconditions: s_lock held.
 */
static bool monitor_step_locked(char *msg, size_t len, bool *fault)
{
    *fault = true;
    if (s_state != ST_ARMED) {
        return false;
    }
    int64_t now = esp_timer_get_time();
    if (now >= s_deadline_us) {
        go_safe_locked(NULL, false);   /* R5 */
        snprintf(msg, len, "The arm time ended. The strobe is disarmed.");
        *fault = false;
        return true;
    }
    int bank_mv = 0;
    if (measure_bank_locked(MONITOR_SAMPLES, &bank_mv) != NULL) {
        go_safe_locked("The bank voltage measurement failed while armed.", false);
        snprintf(msg, len, "The bank voltage measurement failed. The strobe is disarmed.");
        return true;
    }
    /* R8, every mode: above 15.8 V at any time. */
    if (bank_mv > STROBE_BANK_MAX_MV) {
        go_safe_locked("The bank voltage was above 15.8 V while armed.", false);
        snprintf(msg, len, "FAULT: The bank voltage is %d.%02d V, above 15.8 V. The strobe is disarmed. "
                 "Disconnect the power supply and examine it.", bank_mv / 1000, (bank_mv % 1000) / 10);
        return true;
    }
    /* R8: normal arm below 12.0 V, or bench arm below the relative limit, for more than 1 s. */
    if (s_low_limit_mv >= 0 && bank_mv < s_low_limit_mv) {
        if (s_low_since_us == 0) {
            s_low_since_us = now;
        } else if (now - s_low_since_us > STROBE_LOW_FAULT_TIME_US) {
            int limit = s_low_limit_mv;
            go_safe_locked("The bank voltage stayed low while armed: a failure possibly keeps the emitters on.", true);
            snprintf(msg, len,
                     "FAULT: The bank voltage stayed below %d.%02d V for more than 1 s (now %d.%02d V).\n"
                     "A failure possibly keeps the emitters on. The strobe is disarmed.\n"
                     "DISCONNECT THE USB-C POWER SUPPLY (OR THE BENCH SUPPLY) NOW. KEEP AWAY FROM THE EMITTERS.\n"
                     "Restart the controller before you arm again.",
                     limit / 1000, (limit % 1000) / 10, bank_mv / 1000, (bank_mv % 1000) / 10);
            return true;
        }
    } else {
        s_low_since_us = 0;
    }
    return false;
}

static void monitor_task(void *arg)
{
    static char msg[sizeof(s_fault_msg)];
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(MONITOR_PERIOD_MS));
        xSemaphoreTake(s_lock, portMAX_DELAY);
        bool fault = false;
        bool report = monitor_step_locked(msg, sizeof(msg), &fault);
        if (report && fault) {
            /* 0.4.0: the sequencer and the dump read these (strobe_fault_count, strobe_fault_text). */
            memcpy(s_fault_msg, msg, sizeof(s_fault_msg));
            s_fault_msg[sizeof(s_fault_msg) - 1] = '\0';
            s_fault_count = s_fault_count + 1;
        }
        unlock();
        if (report) {
            printf("\n%s\n", msg);   /* printed after the lock is released: a slow console cannot block a disarm */
            if (fault) {
                link_fault(msg);     /* 0.3.0: also to the computer. Bounded wait, see link.h. */
            }
        }
    }
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Loop-back capture (MCPWM capture on GPIO12)                                                                */

static bool IRAM_ATTR cap_rise_cb(mcpwm_cap_channel_handle_t ch, const mcpwm_capture_event_data_t *e, void *ctx)
{
    uint32_t n = s_n_rise;
    if (n < STROBE_COUNT_MAX) {
        s_cap_rise[n] = e->cap_value;
    }
    s_n_rise = n + 1;
    return false;
}

static bool IRAM_ATTR cap_fall_cb(mcpwm_cap_channel_handle_t ch, const mcpwm_capture_event_data_t *e, void *ctx)
{
    uint32_t n = s_n_fall;
    if (n < STROBE_COUNT_MAX) {
        s_cap_fall[n] = e->cap_value;
    }
    s_n_fall = n + 1;
    return false;
}

/*
 * Two capture channels on GPIO12, one per edge, so a 1 us pulse cannot overwrite a value before the interrupt
 * reads it. Made one time here (no allocation later). GPIO12 is an input with no pull.
 */
static esp_err_t capture_init(void)
{
    mcpwm_capture_timer_config_t tcfg = { .group_id = 0, .clk_src = MCPWM_CAPTURE_CLK_SRC_DEFAULT };
    esp_err_t err = mcpwm_new_capture_timer(&tcfg, &s_cap_timer);
    if (err == ESP_OK) err = mcpwm_capture_timer_get_resolution(s_cap_timer, &s_cap_res_hz);
    mcpwm_capture_channel_config_t ccfg = { .gpio_num = PIN_DEBUG_12, .prescale = 1,
                                            .flags = { .pos_edge = 1, .neg_edge = 0, .pull_up = 0, .pull_down = 0 } };
    if (err == ESP_OK) err = mcpwm_new_capture_channel(s_cap_timer, &ccfg, &s_cap_rise_ch);
    ccfg.flags.pos_edge = 0;
    ccfg.flags.neg_edge = 1;
    if (err == ESP_OK) err = mcpwm_new_capture_channel(s_cap_timer, &ccfg, &s_cap_fall_ch);
    mcpwm_capture_event_callbacks_t rise_cbs = { .on_cap = cap_rise_cb };
    mcpwm_capture_event_callbacks_t fall_cbs = { .on_cap = cap_fall_cb };
    if (err == ESP_OK) err = mcpwm_capture_channel_register_event_callbacks(s_cap_rise_ch, &rise_cbs, NULL);
    if (err == ESP_OK) err = mcpwm_capture_channel_register_event_callbacks(s_cap_fall_ch, &fall_cbs, NULL);
    if (err == ESP_OK && s_cap_res_hz == 0) err = ESP_ERR_INVALID_STATE;
    gpio_set_direction(PIN_DEBUG_12, GPIO_MODE_INPUT);
    gpio_set_pull_mode(PIN_DEBUG_12, GPIO_FLOATING);
    return err;
}

static esp_err_t capture_start(void)
{
    s_n_rise = 0;
    s_n_fall = 0;
    esp_err_t err = mcpwm_capture_timer_enable(s_cap_timer);
    if (err == ESP_OK) err = mcpwm_capture_channel_enable(s_cap_rise_ch);
    if (err == ESP_OK) err = mcpwm_capture_channel_enable(s_cap_fall_ch);
    if (err == ESP_OK) err = mcpwm_capture_timer_start(s_cap_timer);
    return err;
}

/* Stops the capture. Ignores the errors of the parts that did not start. GPIO12: input, no pull. */
static void capture_stop(void)
{
    (void)mcpwm_capture_timer_stop(s_cap_timer);
    (void)mcpwm_capture_channel_disable(s_cap_rise_ch);
    (void)mcpwm_capture_channel_disable(s_cap_fall_ch);
    (void)mcpwm_capture_timer_disable(s_cap_timer);
    gpio_set_direction(PIN_DEBUG_12, GPIO_MODE_INPUT);
    gpio_set_pull_mode(PIN_DEBUG_12, GPIO_FLOATING);
}

static uint32_t cap_ticks_to_ns(uint32_t ticks)
{
    return (uint32_t)((uint64_t)ticks * 1000000000ull / s_cap_res_hz);
}

static bool within_tolerance(uint32_t measured_ns, uint32_t commanded_ns)
{
    uint32_t diff = measured_ns > commanded_ns ? measured_ns - commanded_ns : commanded_ns - measured_ns;
    return diff <= SELFTEST_TOL_NS;
}

/* ---------------------------------------------------------------------------------------------------------- */
/* Public functions                                                                                           */

esp_err_t strobe_init(void)
{
    if (s_lock != NULL) {
        return ESP_ERR_INVALID_STATE;
    }
    s_lock = xSemaphoreCreateMutexStatic(&s_lock_buf);
    s_tx_done = xSemaphoreCreateBinaryStatic(&s_tx_done_buf);
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_state = ST_FAULT;
    /* R9: the shutdown handler first, so a software restart during the rest of the start-up is covered. */
    esp_err_t err = esp_register_shutdown_handler(strobe_shutdown);
    if (err == ESP_OK) err = pulse_output_init();   /* R10 */
    if (err == ESP_OK) err = capture_init();
    if (err == ESP_OK) {
        TaskHandle_t t = xTaskCreateStatic(monitor_task, "strobe_mon", MONITOR_STACK, NULL, 5,
                                           s_monitor_stack, &s_monitor_tcb);
        if (t == NULL) err = ESP_FAIL;
    }
    if (err == ESP_OK) {
        s_state = ST_DISARMED;
        s_last_fault = "none";
    } else {
        flash_pin_to_gpio_low();   /* R9, R10: also if rmt_new_tx_channel() left GPIO8 as an input */
        go_safe_locked("The strobe module did not start.", true);
    }
    unlock();   /* review F2: the log of pulse_output_init() after the lock */
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "start-up failed: %s", esp_err_to_name(err));
    }
    return err;
}

const char *strobe_arm(strobe_mode_t mode, uint32_t seconds, strobe_arm_info_t *info)
{
    if (s_lock == NULL) {
        return "The strobe module did not start.";
    }
    if (mode != STROBE_MODE_NORMAL && mode != STROBE_MODE_BENCH) {
        return "The arm mode is not known.";
    }
    const char *why = strobe_check_arm_time(seconds);   /* R5 */
    if (why != NULL) {
        return why;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (s_state == ST_FAULT) {
        why = "A fault is latched, so restart the controller before you arm again.";
    } else if (s_state == ST_ARMED) {
        why = "The strobe is already armed, so disarm it first.";
    } else if (s_state != ST_DISARMED) {
        why = "The self test is running, so arming is locked out.";
    }
    int bank_mv = 0;
    if (why == NULL) {
        why = measure_bank_locked(ARM_SAMPLES, &bank_mv);
    }
    if (why == NULL) {
        why = strobe_check_arm(mode, bank_mv);   /* R6 (normal), R7 (bench), 15.8 V in every mode */
    }
    if (why == NULL) {
        if (!arm_pin_set(true)) {   /* R1 */
            go_safe_locked("The flash command did not read back low before arming.", true);
            why = "The flash command did not read back low, so arming is refused.";
        } else {
            s_state = ST_ARMED;
            s_mode = mode;
            int64_t now = esp_timer_get_time();
            s_deadline_us = now + (int64_t)seconds * 1000000;   /* R5 */
            s_last_user_us = now;   /* 0.4.0, section 7.4: the start of the session counts as a user extension */
            s_recorded_mv = bank_mv;                                           /* R7: recorded voltage */
            s_low_limit_mv = strobe_low_limit_mv(mode, bank_mv);              /* R8 */
            s_low_since_us = 0;
            if (info != NULL) {
                info->mode = mode;
                info->bank_mv = bank_mv;
                info->low_limit_mv = s_low_limit_mv;
                info->seconds = seconds;
            }
        }
    }
    unlock();
    return why;
}

void strobe_disarm(void)
{
    if (s_lock == NULL) {
        arm_pin_set(false);   /* before strobe_init(): board_pins_safe() has GPIO8 on the GPIO, low */
        return;
    }
    /* Waits at most for a running sequence (at most 500 ms plus the 100 ms time-out margin). Then always succeeds. */
    xSemaphoreTake(s_lock, portMAX_DELAY);
    go_safe_locked(NULL, false);   /* R5, R9 */
    unlock();
}

const char *strobe_flash(uint32_t count, uint32_t width_us, uint32_t period_us, strobe_record_t *rec)
{
    if (s_lock == NULL) {
        return "The strobe module did not start.";
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    const char *why = check_armed_locked();                            /* R4, R5 */
    if (why == NULL) why = strobe_check_sequence(count, width_us, period_us);   /* R2, R3, R4 */
    if (why == NULL) why = check_gap_locked();                         /* R3 */
    if (why == NULL) {
        /* R15, 0.10.0: the time is read before the build and the transmission, so the flashes start at the times of
         * this decision or later. */
        why = strobe_check_shot_flash(count, period_us, esp_timer_get_time(), s_shot_start_us, s_shot_n);
    }
    size_t n = 0;
    if (why == NULL) {
        n = strobe_build_sequence(count, width_us, period_us, s_symbols, STROBE_SYMBOLS_MAX);
        if (n == 0) why = "The flash sequence could not be built.";
    }
    uint32_t duration_us = 0;
    if (why == NULL) {
        duration_us = strobe_sequence_duration_us(count, width_us, period_us);
        /* 0.6.0 (issue #162): the earliest start of the first flash for the per-flash blank of the microphone
         * (blank_logic.h). It only reads the time and sets the blank plan. It does not change a rule or a pin. */
        blank_seq_start(count, width_us, period_us);
        why = transmit_locked(n, duration_us);
    }
    if (why == NULL) {
        s_flashes += count;
        /* R15: the start estimate comes from the end interrupt, so it is late by the interrupt latency, never early.
         * Thus the 500 ms of the next decision is at least 500 ms of real time. */
        s_shot_n = strobe_shot_record(s_shot_start_us, s_shot_n, count, period_us, s_tx_done_us - duration_us);
        if (rec != NULL) {
            rec->count = count;
            rec->width_us = width_us;
            rec->period_us = period_us;
            /* Estimate: the end-of-transmission interrupt time minus the programmed duration. It is late by the
             * interrupt latency (some microseconds). The offsets come from the RMT clock and are exact to it. */
            rec->first_start_us = s_tx_done_us - duration_us;
            for (uint32_t i = 0; i < STROBE_COUNT_MAX; i++) {
                rec->start_offset_us[i] = i < count ? i * period_us : 0;
            }
        }
    }
    unlock();
    return why;
}

const char *strobe_watch_flash(uint32_t width_us, strobe_record_t *rec)
{
    if (s_lock == NULL) {
        return "The strobe module did not start.";
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    const char *why = check_armed_locked();   /* R4, R5: also disarms at the end of the arm time */
    if (why == NULL) {
        /* R11: the decision with the state of this module. The time is read immediately before the build and the
         * transmission, so the flash starts at this time or some microseconds later (never earlier). */
        int64_t now = esp_timer_get_time();
        /* seq_running is false: every transmission holds s_lock from its start to its end, so none is in progress
         * while this function holds it. The mutex is the protection (one flash at a time). */
        why = strobe_check_watch_flash(s_state == ST_ARMED, s_mode, false, width_us, now, s_any_pulse,
                                       s_last_end_us, s_any_watch, s_last_watch_us);
    }
    size_t n = 0;
    if (why == NULL) {
        /* One pulse (R2: the builder cannot make a pulse longer than 40 us). The period has no effect for one
         * pulse; width + 400 us is the shortest period that strobe_check_sequence() accepts. */
        n = strobe_build_sequence(1, width_us, width_us + STROBE_GAP_MIN_US, s_symbols, STROBE_SYMBOLS_MAX);
        if (n == 0) why = "The watch flash could not be built.";
    }
    uint32_t duration_us = width_us + TAIL_US;
    if (why == NULL) {
        why = transmit_locked(n, duration_us);
    }
    if (why == NULL) {
        s_flashes += 1;
        /* R11: the start estimate comes from the end interrupt, so it is late by the interrupt latency, never
         * early. Thus the 100 ms of the next decision is at least 100 ms of real time. */
        s_any_watch = true;
        s_last_watch_us = s_tx_done_us - duration_us;
        if (rec != NULL) {
            memset(rec, 0, sizeof(*rec));
            rec->count = 1;
            rec->width_us = width_us;
            rec->period_us = 0;
            rec->first_start_us = s_last_watch_us;
        }
    }
    unlock();
    return why;
}

const char *strobe_cal_flash(uint32_t count, uint32_t width_us, uint32_t period_us, strobe_record_t *rec)
{
    if (s_lock == NULL) {
        return "The strobe module did not start.";
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    const char *why = check_armed_locked();   /* R4, R5: also disarms at the end of the arm time */
    if (why == NULL) {
        /* R14, R2, R3, R4: the decision with the state of this module. The time is read before the build and the
         * transmission, so the first flash starts at this time or later. seq_running is false: every transmission
         * holds s_lock from its start to its end (as strobe_watch_flash()). */
        int64_t now = esp_timer_get_time();
        why = strobe_check_cal_flash(s_state == ST_ARMED, s_mode, false, count, width_us, period_us, now,
                                     s_any_pulse, s_last_end_us, s_cal_start_us, s_cal_n);
    }
    size_t n = 0;
    if (why == NULL) {
        n = strobe_build_sequence(count, width_us, period_us, s_symbols, STROBE_SYMBOLS_MAX);
        if (n == 0) why = "The flash sequence could not be built.";
    }
    uint32_t duration_us = 0;
    if (why == NULL) {
        duration_us = strobe_sequence_duration_us(count, width_us, period_us);
        blank_seq_start(count, width_us, period_us);   /* as strobe_flash(): only the blank plan of the microphone */
        why = transmit_locked(n, duration_us);         /* a failure latches a fault: no arm until a restart */
    }
    if (why == NULL) {
        s_flashes += count;
        /* R14: the start estimate comes from the end interrupt, so it is late by the interrupt latency, never early.
         * Thus the 250 ms and the 60 s of the next decision are at least these times of real time. */
        int64_t start_us = s_tx_done_us - duration_us;
        if (s_cal_n == STROBE_CAL_WINDOW_MAX) {
            memmove(&s_cal_start_us[0], &s_cal_start_us[1], (STROBE_CAL_WINDOW_MAX - 1) * sizeof(s_cal_start_us[0]));
            s_cal_n--;
        }
        s_cal_start_us[s_cal_n++] = start_us;
        if (rec != NULL) {
            rec->count = count;
            rec->width_us = width_us;
            rec->period_us = period_us;
            rec->first_start_us = start_us;
            for (uint32_t i = 0; i < STROBE_COUNT_MAX; i++) {
                rec->start_offset_us[i] = i < count ? i * period_us : 0;
            }
        }
    }
    unlock();
    return why;
}

uint32_t strobe_cal_used(void)
{
    if (s_lock == NULL) {
        return 0;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    uint32_t used = strobe_cal_in_window(s_cal_start_us, s_cal_n, esp_timer_get_time());
    unlock();
    return used;
}

const char *strobe_hold_test(void)
{
    if (s_lock == NULL) {
        return "The strobe module did not start.";
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    const char *why = check_armed_locked();
    /* Section 4.1: only in bench arm, only with a recorded bank voltage below 2.0 V. */
    if (why == NULL && s_mode != STROBE_MODE_BENCH) {
        why = "The hold test is permitted only in bench arm.";
    }
    if (why == NULL && s_recorded_mv >= STROBE_BANK_EMPTY_MV) {
        why = "The hold test is permitted only if the bank voltage was below 2.0 V at bench arm.";
    }
    /* Also the bank voltage now: a supply connected after the arm makes the bank no longer empty. */
    int bank_mv = 0;
    if (why == NULL) why = measure_bank_locked(TEST_SAMPLES, &bank_mv);
    if (why == NULL && bank_mv >= STROBE_BANK_EMPTY_MV) {
        why = "The bank voltage is now 2.0 V or more, so the hold test is not permitted.";
    }
    if (why == NULL) why = check_gap_locked();   /* R3 */
    if (why == NULL) {
        /* R2 exception: the only pulse longer than 40 us. It is built here, not by strobe_build_sequence(). */
        s_symbols[0] = (rmt_symbol_word_t){ .level0 = 1, .duration0 = HOLD_TICKS,
                                            .level1 = 0, .duration1 = STROBE_TAIL_TICKS };
        why = transmit_locked(1, 1000 + TAIL_US);
    }
    if (why == NULL) {
        s_flashes += 1;
    }
    unlock();
    return why;
}

const char *strobe_flash_test(uint32_t width_us, strobe_flash_test_t *res)
{
    if (s_lock == NULL) {
        return "The strobe module did not start.";
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    const char *why = check_armed_locked();
    if (why == NULL) why = strobe_check_sequence(1, width_us, width_us + STROBE_GAP_MIN_US);   /* R2 */
    if (why == NULL) why = check_gap_locked();                                                 /* R3 */
    int before_mv = 0;
    if (why == NULL) why = measure_bank_locked(TEST_SAMPLES, &before_mv);   /* immediately before */
    size_t n = 0;
    if (why == NULL) {
        n = strobe_build_sequence(1, width_us, width_us + STROBE_GAP_MIN_US, s_symbols, STROBE_SYMBOLS_MAX);
        if (n == 0) why = "The flash could not be built.";
    }
    if (why == NULL) why = transmit_locked(n, width_us + TAIL_US);
    if (why == NULL) {
        s_flashes += 1;
        int64_t flash_end = s_tx_done_us - TAIL_US;
        int64_t target = flash_end + FLASH_TEST_DELAY_US;
        while (esp_timer_get_time() < target) {
            vTaskDelay(1);   /* 1 ms ticks: the second measurement starts 5 ms to about 6 ms after the flash */
        }
        int64_t t0 = esp_timer_get_time();
        int after_mv = 0;
        why = measure_bank_locked(TEST_SAMPLES, &after_mv);
        int64_t t1 = esp_timer_get_time();
        if (why == NULL) {
            res->width_us = width_us;
            res->before_mv = before_mv;
            res->after_mv = after_mv;
            res->after_start_us = (int32_t)(t0 - flash_end);
            res->after_window_us = (int32_t)(t1 - t0);
        }
    }
    unlock();
    return why;
}

const char *strobe_selftest(uint32_t count, uint32_t width_us, uint32_t period_us, strobe_selftest_t *res)
{
    if (s_lock == NULL) {
        return "The strobe module did not start.";
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    const char *why = NULL;
    if (s_state == ST_FAULT) {
        why = "A fault is latched, so restart the controller.";
    } else if (s_state != ST_DISARMED) {
        why = "The self test is permitted only while the strobe is disarmed.";
    }
    if (why == NULL) why = strobe_check_sequence(count, width_us, period_us);
    if (why == NULL && gpio_get_level(PIN_ARM) != 0) {
        go_safe_locked("ARM did not read back low before the self test.", true);
        why = "ARM did not read back low, so the self test is refused.";
    }
    if (why == NULL) why = check_gap_locked();
    size_t n = 0;
    if (why == NULL) {
        n = strobe_build_sequence(count, width_us, period_us, s_symbols, STROBE_SYMBOLS_MAX);
        if (n == 0) why = "The test sequence could not be built.";
    }
    if (why == NULL) {
        s_state = ST_SELFTEST;   /* arming is locked out (the lock is also held for the whole test) */
        if (capture_start() != ESP_OK) {
            why = "The capture on GPIO12 did not start.";
        } else {
            why = transmit_locked(n, strobe_sequence_duration_us(count, width_us, period_us));
            vTaskDelay(pdMS_TO_TICKS(2));   /* let the last capture interrupts finish */
        }
        capture_stop();   /* GPIO12: input, no pull */
        if (s_state == ST_SELFTEST) {
            s_state = ST_DISARMED;
        }
    }
    if (why == NULL) {
        memset(res, 0, sizeof(*res));
        res->count = count;
        res->width_us = width_us;
        res->period_us = period_us;
        res->rises = s_n_rise;
        res->falls = s_n_fall;
        bool pass = (res->rises == count && res->falls == count);
        uint32_t pairs = count;
        if (res->rises < pairs) pairs = res->rises;
        if (res->falls < pairs) pairs = res->falls;
        for (uint32_t i = 0; i < pairs; i++) {
            res->width_ns[i] = cap_ticks_to_ns(s_cap_fall[i] - s_cap_rise[i]);
            pass = pass && within_tolerance(res->width_ns[i], width_us * 1000);
            if (i + 1 < pairs) {
                res->gap_ns[i] = cap_ticks_to_ns(s_cap_rise[i + 1] - s_cap_fall[i]);
                pass = pass && within_tolerance(res->gap_ns[i], (period_us - width_us) * 1000);
            }
        }
        res->pass = pass;
    }
    unlock();
    return why;
}

const char *strobe_extend(uint32_t seconds, bool user, uint32_t auto_limit_s, uint32_t *granted_s)
{
    if (granted_s != NULL) {
        *granted_s = 0;
    }
    if (s_lock == NULL) {
        return "The strobe module did not start.";
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    int64_t now = esp_timer_get_time();
    bool armed = (s_state == ST_ARMED) && now < s_deadline_us;
    const char *why = strobe_check_extend(armed, s_mode, user, seconds, now, s_last_user_us, auto_limit_s);
    if (why == NULL) {
        /* R5: only the end of the arm time changes, to at most 600 s from now. No pin, no other state. If the
         * arm time already ended, 'armed' is false and the monitor disarms within MONITOR_PERIOD_MS. */
        s_deadline_us = strobe_extend_deadline_us(user, seconds, now, s_last_user_us, auto_limit_s);
        if (user) {
            s_last_user_us = now;
        }
        if (granted_s != NULL) {
            *granted_s = strobe_granted_s(s_deadline_us - now);   /* rounded up (review F6) */
        }
    }
    unlock();
    return why;
}

uint32_t strobe_fault_count(void)
{
    return s_fault_count;
}

void strobe_fault_text(char *buf, size_t len)
{
    if (len == 0) {
        return;
    }
    buf[0] = '\0';
    if (s_lock == NULL) {
        return;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    snprintf(buf, len, "%s", s_fault_msg);
    unlock();
}

bool strobe_is_armed(void)
{
    if (s_lock == NULL) {
        return false;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    bool armed = (s_state == ST_ARMED) && esp_timer_get_time() < s_deadline_us;
    unlock();
    return armed;
}

bool strobe_last_sequence(int64_t *start_us, int64_t *end_us)
{
    if (s_lock == NULL) {
        return false;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    bool valid = s_seq_valid;
    *start_us = s_seq_start_us;
    *end_us = s_seq_end_us;
    unlock();
    return valid;
}

void strobe_get_status(strobe_status_t *st)
{
    memset(st, 0, sizeof(*st));
    if (s_lock == NULL) {
        st->state = "not started";
        st->bank_mv = -1;
        st->recorded_mv = -1;
        st->low_limit_mv = -1;
        st->last_fault = "The strobe module did not start.";
        st->fault_latched = true;
        return;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    switch (s_state) {
    case ST_DISARMED: st->state = "disarmed"; break;
    case ST_ARMED:    st->state = "armed"; break;
    case ST_SELFTEST: st->state = "self test"; break;
    default:          st->state = "fault"; break;
    }
    st->mode = s_mode;
    if (s_state == ST_ARMED) {
        int64_t now = esp_timer_get_time();
        int64_t left = s_deadline_us - now;
        st->seconds_left = left > 0 ? (uint32_t)((left + 999999) / 1000000) : 0;
        st->since_user_s = now > s_last_user_us ? (uint32_t)((now - s_last_user_us) / 1000000) : 0;
    }
    int bank_mv = -1;
    if (measure_bank_locked(MONITOR_SAMPLES, &bank_mv) != NULL) {
        bank_mv = -1;
    }
    st->bank_mv = bank_mv;
    st->recorded_mv = (s_state == ST_ARMED) ? s_recorded_mv : -1;
    st->low_limit_mv = s_low_limit_mv;
    st->flashes = s_flashes;
    st->shot_used = strobe_shot_in_window(s_shot_start_us, s_shot_n, esp_timer_get_time());   /* R15, 0.10.0 */
    st->last_fault = s_last_fault;
    st->fault_latched = (s_state == ST_FAULT);
    unlock();
}
