/*
 * FlopShot radar: I2S reception from the PCM1808 converter, ring buffer in PSRAM, club detection.
 * Specification: software/docs/hardware-interface.md, section 6.
 *
 * Pins (owned by this module after radar_init()): MCLK GPIO7 (12.288 MHz), BCLK GPIO5, WS GPIO6, DIN GPIO4.
 * GPIO4 is always an input. I2S0, master, RX only, standard Philips format, 48 kHz, stereo, 32-bit slots.
 * LEFT = Q, RIGHT = I. The 24-bit sample is in the upper 24 bits of the slot.
 *
 * Tasks and protection
 * - The reader task (core 0) is the only writer of the ring buffer, the sample count and the time model.
 *   It publishes each block with an atomic block counter (release/acquire). A reader of the ring checks the
 *   counter after the copy to find an overwrite. Readers: radar_copy_window() (only the sequencer) and
 *   radar_span_open() / radar_span_read() (only the dump task, 0.4.0).
 * - 0.4.0: each block also holds its detector value (power / noise floor, controller-link.md section 7.5).
 * - 0.11.0 (issue #413): the settings select the detector (radar_run.h): v0 (radar_dsp.h) or v1 (radar_det_v1.h).
 *   The detector value of a block is the value of the selected detector. It is 0 for a blanked block (a flash, the
 *   start of the clocks). The reader task owns the detector and its state; the settings go through s_mux.
 * - Detector settings, detection result and statistics: one spinlock (s_mux).
 *
 * Times: every block has the esp_timer time of its first sample and the running sample count of that sample.
 * The time comes from a model t = offset + n x 125/6 us. The offset is the smallest (read time - n x 125/6)
 * seen since the last start of the clocks: the sample clock and esp_timer come from the same crystal. The
 * 363 us filter delay of the converter is subtracted, so the time is the time of the signal at the input.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "radar_dsp.h"
#include "radar_ring.h"
#include "radar_run.h"
#include "settings.h"      /* RADAR_PRE_MS_MAX, RADAR_POST_MS_MAX */

#define RADAR_RING_BLOCKS      3200     /* 16 s in PSRAM (controller-link.md section 7.5) */
#define RADAR_RING_S           16       /* the field ring_s of the hello record */
#define RADAR_START_BLANK_US   5000000  /* detector blanked for 5 s after the clocks start (first value) */
#define RADAR_WINDOW_MAX_MS    1500     /* radar_pre_ms (500 max) + radar_post_ms (1000 max) */
_Static_assert(RADAR_PRE_MS_MAX + RADAR_POST_MS_MAX <= RADAR_WINDOW_MAX_MS,
               "the radar window buffer must hold radar_pre_ms and radar_post_ms at their maximum (settings.h)");
#define RADAR_WINDOW_MAX       (RADAR_WINDOW_MAX_MS * (RADAR_FS_HZ / 1000) + 2 * RADAR_BLOCK_FRAMES)
/* Most detector values of one shot window: the blocks that are fully inside it. */
#define RADAR_WINDOW_DET_MAX   (RADAR_WINDOW_MAX / RADAR_BLOCK_FRAMES + 1)

_Static_assert((int64_t)RADAR_RING_BLOCKS * RADAR_BLOCK_US == (int64_t)RADAR_RING_S * 1000000,
               "ring_s must agree with the ring length");

typedef struct {
    bool running;             /* the I2S channel is enabled and the reader task runs */
    bool psram_ok;
    float rms_q;              /* last block, full scale = 1.0 */
    float rms_i;
    float power;              /* last block power */
    const char *detector;     /* 0.11.0: the name of the detector of the last block, NULL before the first block */
    float det_value;          /* its value for the last block (radar_det_result_t) */
    float det_freq_hz;        /* its frequency for the last block, with the sign; 0: none */
    radar_step_time_t step;   /* the time of its steps, from its last start; 0.13.0: with the club speed */
    uint32_t detections;      /* since start-up, armed or not */
    uint32_t blocks;          /* blocks received */
    uint32_t dropped;         /* DMA buffers lost (the reader was late) */
    uint32_t read_errors;     /* read time-outs and short reads */
    int64_t clocks_start_us;
    bool detect_armed;
} radar_stats_t;

/* Allocates the ring (PSRAM, one time), starts I2S and the reader task. If it fails, the radar is off. */
esp_err_t radar_init(void);

/* The task to notify with 'bit' (eSetBits) at a detection while armed. 0.13.0: with 'speed_bit' at the end of a
 * measurement of the club speed (radar_club_speed()). 0.14.0: also after each estimate of radar_club_curve(). */
void radar_set_notify(TaskHandle_t task, uint32_t bit, uint32_t speed_bit);

/* Arms the detector for one detection; then it disarms itself. */
void radar_detect_arm(float threshold, uint32_t blocks);
void radar_detect_disarm(void);
/* Changes the threshold and the block count without a change of the armed state. */
void radar_detect_params(float threshold, uint32_t blocks);
/* 0.11.0: selects the detector and gives it its parameters (the settings radar_...). If the detector or a parameter
 * of v1 changes, the reader task starts the detector again before the next block. 0.13.0: also club_auto, which does not
 * start it again. Do not call it while armed. */
void radar_detect_config(const settings_t *s);
/* Time of the last detection while armed (end of the last block), INT64_MIN if none since the last arm. */
int64_t radar_detection_us(void);

/*
 * 0.13.0 (issue #286): the club speed after the last detection while armed. The reader task measures it with club_auto 1
 * and detector v1 (radar_measure_block()); the value is ready approximately 31 ms after the detection. Return: false
 * while the measurement runs, then true. *mps: the speed, or 0: no value (also with no measurement).
 */
bool radar_club_speed(float *mps);

/*
 * 0.14.0 (issue #546): with club_auto 2 and detector v1, the last estimate of the pass time of the club since the detection
 * that started the shot (radar_curve.h). pass_us: esp_timer time. speed_mps: the scale of radar_club_speed(). *seq
 * increases by 1 with each new estimate and never starts again. The first estimate comes 10 ms after the detection, then
 * one comes for each block of 5 ms until 10 ms after the pass. The reader task notifies 'speed_bit' of
 * radar_set_notify() after each of them. Return: false if there is no estimate; then the three values are 0 (*seq keeps
 * its value). radar_detect_arm() removes the estimate: read it before the next arm.
 */
bool radar_club_curve(int64_t *pass_us, float *speed_mps, uint32_t *seq);

/* Stops and starts the clocks again (MCLK, then BCLK and WS). Use it after the radar supply changes. */
const char *radar_restart(void);

void radar_get_stats(radar_stats_t *st);

/* 0.11.0: bytes of the stack of the reader task that were never used, 0 if the task does not run. It scans the stack
 * and is slow: only for the command 'radar'. */
uint32_t radar_stack_free(void);

/* End time of the newest block, INT64_MIN if none. */
int64_t radar_newest_end_us(void);

/*
 * Copies the samples with times in [from_us, to_us) into the window buffer of this module (PSRAM).
 * *q and *i point to that buffer: they stay valid until the next call. Samples that were not received are 0
 * and are counted in *missing. Returns false if no data exists or if the ring was overwritten during the copy.
 * 0.4.0: also copies the detector value and the start time of each block that is fully inside the window
 * (controller-link.md section 7.7) into det[] and det_t[] (at most det_max), oldest first; *det_n is the count.
 * Preconditions: only one task calls it (the sequencer).
 */
bool radar_copy_window(int64_t from_us, int64_t to_us, const int32_t **q, const int32_t **i,
                       uint32_t *n, int64_t *first_us, uint32_t *missing,
                       float *det, int64_t *det_t, uint32_t det_max, uint32_t *det_n);

/*
 * 0.4.0: reader for the missed-shot dump (controller-link.md section 7.6). The dump sends up to 10 s of data
 * from the ring, chunk by chunk, while the reader task writes new blocks. Only the dump task uses these.
 * radar_span_t is in radar_ring.h.
 */
/*
 * Plans the span of [from_us, to_us), at most n_max samples. A window that starts before the first sample since
 * start-up starts at that sample. Also copies the detector values of the blocks that are fully inside the span
 * (det, det_t, at most det_max; *det_n is the count). Returns false if no ring exists or if the ring was
 * overwritten during the plan (then sp->n is 0).
 */
bool radar_span_open(int64_t from_us, int64_t to_us, uint32_t n_max, radar_span_t *sp,
                     float *det, int64_t *det_t, uint32_t det_max, uint32_t *det_n);

/*
 * Copies samples [offset, offset + cnt) of the span into q and i (0 for missing samples). The reads must come in
 * order (offset increases). Returns false if new data overwrote a block of the range before or during the copy.
 */
bool radar_span_read(radar_span_t *sp, uint32_t offset, uint32_t cnt, int32_t *q, int32_t *i);

/* Bytes of PSRAM that this module allocated (ring and window buffers), 0 if none. */
size_t radar_psram_bytes(void);
