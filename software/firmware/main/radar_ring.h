/*
 * FlopShot radar: the ring buffer of 5 ms blocks and its readers. Pure code: no hardware access, no lock, no
 * allocation. radar.c owns the ring (one writer: the reader task) and calls these functions.
 * test/run_host_tests.sh tests them on a computer, also with a writer that overwrites blocks during a read.
 *
 * The ring counter 'head' is the number of blocks written since start-up (32 bits); the writer stores block h
 * in slot h % n_blocks and then publishes head = h + 1. A reader uses only blocks that are at least 'margin'
 * blocks away from the writer, and checks the head again after the copy: a block idx is intact while
 * head - idx < n_blocks. KNOWN LIMIT: the 32-bit counter wraps after 248 days without a restart; 3200 does not
 * divide 2^32, so the slot of a block is then not correct for 16 s. Restart the controller before 248 days.
 *
 * Sample numbers: each block has the running sample count of its first sample (n_first). n_first only grows.
 * Lost blocks and a restart of the clocks leave gaps in n_first; the samples of a gap are "missing" (0).
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "radar_dsp.h"

typedef struct {
    int64_t t_us;                      /* time of the first sample (filter delay subtracted) */
    uint64_t n_first;                  /* running sample count of the first sample */
    int32_t q[RADAR_BLOCK_FRAMES];
    int32_t i[RADAR_BLOCK_FRAMES];
    float det;                         /* 0.4.0: detector value, power / noise floor (radar_det_value) */
} radar_block_t;

typedef struct {
    const radar_block_t *blocks;       /* n_blocks slots */
    unsigned n_blocks;
    unsigned margin;                   /* blocks that a reader keeps away from the writer */
    unsigned (*head)(void *ctx);       /* reads the published head (acquire) */
    void *ctx;
} radar_ring_t;

/* A planned span of samples for a reader that copies in steps (the dump). */
typedef struct {
    unsigned h_end;       /* ring counter at radar_span_open(): blocks at or after it are not read */
    unsigned cursor;      /* ring counter of the next block to read */
    uint64_t n_from;      /* running sample count of the first sample of the span */
    uint32_t n;           /* samples per channel; 0 if the ring has no data in the window */
    int64_t first_us;     /* time of the first sample (filter delay subtracted); INT64_MIN if n is 0 */
    uint32_t missing;     /* samples of the span that the ring does not hold (they are 0 in the data) */
} radar_span_t;

/* Floor division of a signed time difference to samples at 48 kHz: n = floor(dt_us x 6 / 125). */
int64_t rring_us_to_samples_floor(int64_t dt_us);

/*
 * The samples with times in [from_us, to_us), at most len_max, copied into q and i (0 for missing samples).
 * Also the detector value and start time of each block that is fully inside the samples (at most det_max).
 * Returns false (and *n = 0) if the ring is empty, the window starts before the first sample, or the writer
 * overwrote a block during the copy.
 */
bool rring_copy_window(const radar_ring_t *r, int64_t from_us, int64_t to_us, uint32_t len_max, int32_t *q,
                       int32_t *i, uint32_t *n, int64_t *first_us, uint32_t *missing, float *det, int64_t *det_t,
                       uint32_t det_max, uint32_t *det_n);

/*
 * Plans a span of [from_us, to_us), at most n_max samples, for rring_span_read(). A window that starts before
 * the first sample since start-up starts at that sample. Copies the detector values like rring_copy_window()
 * (det can be NULL). Returns false if the writer overwrote a block during the plan (then sp->n is 0).
 */
bool rring_span_open(const radar_ring_t *r, int64_t from_us, int64_t to_us, uint32_t n_max, radar_span_t *sp,
                     float *det, int64_t *det_t, uint32_t det_max, uint32_t *det_n);

/*
 * Copies samples [offset, offset + cnt) of the span into q and i (0 for missing samples). Call it with offsets
 * that do not decrease. Returns false if the writer overwrote, or came too near to, a block of the range.
 */
bool rring_span_read(const radar_ring_t *r, radar_span_t *sp, uint32_t offset, uint32_t cnt, int32_t *q,
                     int32_t *i);
