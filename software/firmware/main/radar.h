/*
 * FlopShot radar: I2S reception from the PCM1808 converter, ring buffer in PSRAM, detection v0 (a placeholder).
 * Specification: software/docs/hardware-interface.md, section 6.
 *
 * Pins (owned by this module after radar_init()): MCLK GPIO7 (12.288 MHz), BCLK GPIO5, WS GPIO6, DIN GPIO4.
 * GPIO4 is always an input. I2S0, master, RX only, standard Philips format, 48 kHz, stereo, 32-bit slots.
 * LEFT = Q, RIGHT = I. The 24-bit sample is in the upper 24 bits of the slot.
 *
 * Tasks and protection
 * - The reader task (core 0) is the only writer of the ring buffer, the sample count and the time model.
 *   It publishes each block with an atomic block counter (release/acquire). A reader of the ring
 *   (radar_copy_window(), only the sequencer) checks the counter after the copy to find an overwrite.
 * - Detector settings, detection result and statistics: one spinlock (s_mux).
 *
 * Times: every block has the esp_timer time of its first sample and the running sample count of that sample.
 * The time comes from a model t = offset + n x 125/6 us. The offset is the smallest (read time - n x 125/6)
 * seen since the last start of the clocks: the sample clock and esp_timer come from the same crystal. The
 * 363 us filter delay of the converter is subtracted, so the time is the time of the signal at the input.
 */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "radar_dsp.h"

#define RADAR_RING_BLOCKS      600      /* 3 s in PSRAM (the brief asks for 2 s or more) */
#define RADAR_START_BLANK_US   5000000  /* detector blanked for 5 s after the clocks start (first value) */
#define RADAR_WINDOW_MAX_MS    1500     /* radar_pre_ms (500 max) + radar_post_ms (1000 max) */
#define RADAR_WINDOW_MAX       (RADAR_WINDOW_MAX_MS * (RADAR_FS_HZ / 1000) + 2 * RADAR_BLOCK_FRAMES)

typedef struct {
    bool running;             /* the I2S channel is enabled and the reader task runs */
    bool psram_ok;
    float rms_q;              /* last block, full scale = 1.0 */
    float rms_i;
    float floor;              /* noise floor (power) */
    float power;              /* last block power */
    uint32_t detections;      /* since start-up, armed or not */
    uint32_t blocks;          /* blocks received */
    uint32_t dropped;         /* DMA buffers lost (the reader was late) */
    uint32_t read_errors;     /* read time-outs and short reads */
    int64_t clocks_start_us;
    bool detect_armed;
} radar_stats_t;

/* Allocates the ring (PSRAM, one time), starts I2S and the reader task. If it fails, the radar is off. */
esp_err_t radar_init(void);

/* The task to notify with 'bit' (eSetBits) at a detection while armed. */
void radar_set_notify(TaskHandle_t task, uint32_t bit);

/* Arms the detector for one detection; then it disarms itself. */
void radar_detect_arm(float threshold, uint32_t blocks);
void radar_detect_disarm(void);
/* Changes the threshold and the block count without a change of the armed state. */
void radar_detect_params(float threshold, uint32_t blocks);
/* Time of the last detection while armed (end of the last block), INT64_MIN if none since the last arm. */
int64_t radar_detection_us(void);

/* Stops and starts the clocks again (MCLK, then BCLK and WS). Use it after the radar supply changes. */
const char *radar_restart(void);

void radar_get_stats(radar_stats_t *st);

/* End time of the newest block, INT64_MIN if none. */
int64_t radar_newest_end_us(void);

/*
 * Copies the samples with times in [from_us, to_us) into the window buffer of this module (PSRAM).
 * *q and *i point to that buffer: they stay valid until the next call. Samples that were not received are 0
 * and are counted in *missing. Returns false if no data exists or if the ring was overwritten during the copy.
 * Preconditions: only one task calls it (the sequencer).
 */
bool radar_copy_window(int64_t from_us, int64_t to_us, const int32_t **q, const int32_t **i,
                       uint32_t *n, int64_t *first_us, uint32_t *missing);
