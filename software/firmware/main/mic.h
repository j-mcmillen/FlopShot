/*
 * FlopShot microphone trigger: GPIO18 (MIC_TRIG_N), low when the sound is above the threshold.
 * Specification: software/docs/hardware-interface.md, section 5.1.
 *
 * GPIO18 stays an input (board_pins_safe() made it one; this module only adds a falling-edge interrupt).
 * The comparator has no hysteresis, so one impact gives many edges. After mic_enable(), the interrupt handler
 * keeps the time of the FIRST edge that is not blanked, then turns its own interrupt off. The pin is ignored
 * until the next mic_enable().
 * Blanked: during each flash and 1.5 ms after it (blank.h), and for MIC_START_BLANK_US after mic_init().
 *
 * Shared state: written by the interrupt handler and by mic_enable()/mic_disable(); protected by a spinlock.
 * The time is raw: the sound delay (343 m/s) is not subtracted. The computer knows the distance.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define MIC_START_BLANK_US   5000000   /* first value: "some seconds after power-on" */

typedef struct {
    bool enabled;
    uint32_t edges;          /* interrupts since start-up, blanked ones included */
    uint32_t blanked;        /* edges ignored because of the blanking */
    uint32_t captures;       /* first edges kept */
} mic_stats_t;

esp_err_t mic_init(void);
void mic_set_notify(TaskHandle_t task, uint32_t bit);
/* Forgets the last edge and listens for the next first edge. */
void mic_enable(void);
void mic_disable(void);
/* Time of the first edge since mic_enable(), INT64_MIN if none. */
int64_t mic_edge_us(void);
void mic_get_stats(mic_stats_t *st);
