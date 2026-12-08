/*
 * FlopShot microphone trigger: GPIO18 (MIC_TRIG_N), low when the sound is above the threshold.
 * Specification: software/docs/hardware-interface.md, section 5.1, and controller-link.md section 7.5.
 *
 * GPIO18 stays an input (board_pins_safe() made it one; this module only adds a falling-edge interrupt).
 * The comparator has no hysteresis, so one impact gives many edges.
 *
 * 0.4.0: events and hold-off.
 * - A microphone event is a falling edge that is not blanked. The interrupt handler records the time of each
 *   event in a ring (64 events), also while the sequencer is IDLE. Then it turns its own interrupt off for
 *   MIC_HOLDOFF_US (20 ms, first value). An esp_timer turns it on again, after it clears the edges that came
 *   during the hold-off. Thus one impact gives one event, and the interrupt is off for most of the time.
 * - Blanked edges (during each flash and 1.5 ms after it, blank.h) are counted, not recorded. They do not start
 *   a hold-off.
 * - The interrupt stays off for MIC_START_BLANK_US after mic_init().
 * - Trigger (as in 0.3.0): after mic_enable() the first event is kept as the trigger time and the sequencer gets
 *   a notification. Then the module stops listening until the next mic_enable(). mic_disable() stops listening;
 *   the events continue.
 *
 * Shared state: written by the interrupt handler and by the functions below; protected by a spinlock.
 * The time is raw: the sound delay (343 m/s) is not subtracted. The computer knows the distance.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define MIC_START_BLANK_US   5000000   /* first value: "some seconds after power-on" */
#define MIC_HOLDOFF_US       20000     /* first value (controller-link.md sections 7.5 and 7.9) */

typedef struct {
    bool enabled;            /* listening for a trigger */
    uint32_t edges;          /* interrupts since start-up, blanked ones included */
    uint32_t blanked;        /* edges ignored because of the flash blanking */
    uint32_t events;         /* 0.4.0: events recorded (each one started a hold-off) */
    uint32_t captures;       /* first edges kept as a trigger */
    uint32_t rearm_errors;   /* 0.4.0: the hold-off timer did not start (the interrupt came on again later) */
} mic_stats_t;

esp_err_t mic_init(void);
void mic_set_notify(TaskHandle_t task, uint32_t bit);
/* Forgets the last trigger edge and listens for the next event as a trigger. */
void mic_enable(void);
/* Stops listening for a trigger. The events continue. */
void mic_disable(void);
/* Time of the trigger event since mic_enable(), INT64_MIN if none. */
int64_t mic_edge_us(void);
void mic_get_stats(mic_stats_t *st);
/*
 * 0.4.0: copies the times of the events with from_us <= t < to_us, oldest first, at most max (the newest are
 * kept). Returns the count.
 */
uint32_t mic_events(int64_t from_us, int64_t to_us, int64_t *t_out, uint32_t max);
