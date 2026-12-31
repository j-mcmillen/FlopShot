/*
 * FlopShot radar: runs the curve fit of main/radar_curve.c on the samples of one shot, on a computer (issue #546). It is
 * the C part of radar_curve_replay.py (software/docs/radar-detector-bench.md, section 11). It is not a part of the
 * firmware.
 *
 * Standard input, little-endian: replay_head_t; n_flash x int64 (starts of the flashes, microseconds from sample 0);
 * n_frames x int32[2] (Q, I). Block k has the frames phase + k x 240 to phase + k x 240 + 239.
 * Standard output: one line for each block of the comparison: milliseconds from the end of the block of the detection to
 * the end of this block, valid, pass_ms, speed_mps, score.
 */
#include "radar_curve.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

typedef struct {
    uint32_t magic;       /* "FSCV" */
    uint32_t n_frames, n_flash, phase;
    uint32_t det_block;   /* the block that completes the detection */
    float direction;
} replay_head_t;

static void get(void *to, size_t size, size_t count)
{
    if (fread(to, size, count, stdin) != count) {
        fprintf(stderr, "radar_curve_replay: the request is too short\n");
        exit(1);
    }
}

int main(void)
{
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
#endif
    replay_head_t h;
    get(&h, sizeof(h), 1);
    if (h.magic != 0x56435346u || h.n_frames > 10000000u || h.n_flash > 1000u || h.phase >= RADAR_BLOCK_FRAMES) {
        fprintf(stderr, "radar_curve_replay: the request has a wrong format\n");
        return 1;
    }
    int64_t *flash = calloc(h.n_flash + 1, sizeof(int64_t));
    int32_t *q = calloc(h.n_frames + 1, sizeof(int32_t)), *i = calloc(h.n_frames + 1, sizeof(int32_t));
    static radar_curve_t c;
    if (flash == NULL || q == NULL || i == NULL) {
        return 1;
    }
    get(flash, sizeof(int64_t), h.n_flash);
    for (uint32_t k = 0; k < h.n_frames; k++) {
        int32_t frame[2];
        get(frame, sizeof(frame), 1);
        q[k] = frame[0];
        i[k] = frame[1];
    }
    memset(&c, 0xA5, sizeof(c));
    radar_curve_init(&c);
    for (uint32_t b = 0; h.phase + (b + 1) * RADAR_BLOCK_FRAMES <= h.n_frames; b++) {
        const uint32_t f0 = h.phase + b * RADAR_BLOCK_FRAMES;
        const int64_t t0 = (int64_t)f0 * 125 / 6;
        int32_t near[RC_FLASHES_MAX];
        size_t n = 0;
        for (uint32_t k = 0; k < h.n_flash && n < RC_FLASHES_MAX; k++) {
            /* The controller knows only the flashes that started before the end of the block. */
            if (flash[k] >= t0 - RADAR_BLOCK_US - RC_REPAIR_AFTER_US && flash[k] < t0 + RADAR_BLOCK_US) {
                near[n++] = (int32_t)(flash[k] - t0);
            }
        }
        const bool on = radar_curve_running(&c);
        radar_curve_est_t e;
        radar_curve_block(&c, &q[f0], &i[f0], h.direction, near, n, &e);
        if (on) {
            printf("%d %d %.4f %.4f %.4f\n", (int)(b - h.det_block) * 5, e.valid ? 1 : 0, (double)e.pass_ms,
                   (double)e.speed_mps, (double)e.score);
        }
        if (b == h.det_block) {
            radar_curve_start(&c);
        }
    }
    free(i);
    free(q);
    free(flash);
    return 0;
}
